"""Execute reference plans and run the Forward and Backward Judges."""
from __future__ import annotations

import ast
import asyncio
import json
import logging
import re
from copy import deepcopy
from dataclasses import replace
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from agents import Agent

from src.gen.patch import same_json
from src.gen.task_contract import (
    quotes_request,
    render_checks,
    resolve_path,
    validate_check_results,
)
from src.gen.evidence import last_payload, render_state_diff
from src.utils.trajectory import FINAL_REPLY, final_reply_text, normalize_trajectory
from src.utils.tool_result import is_tool_crash, is_tool_error
from src.tools.tool_manager import ToolManager
from src.tools.tool_documentation import render_tools
from src.tools.native_tools import parse_tool_arguments
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, provider_failure_kind, retry
from src.utils.parser import strip_code_fences, truncate
from src.utils.hashing import sha256_json
from src.gen.query_gen.complexity import canonical_arguments, count_tool_calls
from src.gen.query_gen.query import Task, Attempt, render_turns
from src.gen.query_gen.prompts import (
    JUDGE_AGENT_USER_PROMPT,
    CHECK_RESULTS_PROMPT,
    FORWARD_JUDGE_USER_PROMPT,
)

if TYPE_CHECKING:
    from .run import QueryGenContext


WORLD_RESET_NOTE = (
    "The disposable world was reset to the opening state for this retry: changes made by your "
    "earlier tool calls no longer exist. Re-read anything you rely on."
)


def _parse_judge_verdict(output: dict) -> Tuple[bool, str]:
    """Parse the Judge contract without turning malformed output into a false verdict."""
    raw_decision = last_payload(output.get("decision"))
    if isinstance(raw_decision, bool):
        decision = raw_decision
    else:
        assert isinstance(raw_decision, str), (
            "<decision> must be exactly true or false."
        )
        normalized = raw_decision.strip().lower()
        assert normalized in {"true", "false"}, (
            "<decision> must be exactly true or false."
        )
        decision = normalized == "true"

    evidence = last_payload(output.get("evidence"))
    assert isinstance(evidence, str) and evidence.strip(), (
        "<evidence> must be a non-empty string."
    )
    return decision, evidence.strip()


def _parse_request_verdict(
    output: dict, request: str, checks_pass: bool, *, original_request: str = "",
) -> Tuple[Optional[bool], Dict[str, str]]:
    """Require an explicit independent verdict; genuine uncertainty is not an output error."""
    raw = last_payload(output.get("request_satisfied"))
    if isinstance(raw, bool):
        satisfied = raw
    else:
        assert isinstance(raw, str) and raw.strip().lower() in {"true", "false", "unknown"}, (
            "<request_satisfied> is required and must be exactly true, false, or unknown. "
            "Use unknown only when decisive whole-request evidence is unavailable."
        )
        satisfied = {"true": True, "false": False, "unknown": None}[raw.strip().lower()]
    gap: Dict[str, str] = {}
    if satisfied is None and checks_pass:
        gap = {
            "quote": "",
            "problem": "Whole-request completion is unverified: decisive evidence is unavailable.",
        }
    if satisfied is False and checks_pass:
        value = last_payload(output.get("request_gap"))
        if isinstance(value, str):
            try:
                value = json.loads(strip_code_fences(value))
            except (TypeError, ValueError) as exc:
                raise ModelOutputValidationError(
                    "<request_gap> must contain a JSON object with a request quote and concrete problem."
                ) from exc
        if (not isinstance(value, dict) or not isinstance(value.get("quote"), str)
                or not value["quote"].strip()
                or not any(quotes_request(value["quote"], text) for text in (original_request, request) if text)
                or not isinstance(value.get("problem"), str) or not value["problem"].strip()):
            raise ModelOutputValidationError(
                "A check-passing false <request_satisfied> requires <request_gap> with a nonempty "
                "quote from the original or current request and a concrete nonempty problem. Correct the verdict, "
                "not the captured execution; use unknown if decisive evidence is unavailable."
            )
        gap = {"quote": value["quote"].strip(), "problem": value["problem"].strip()}
    return satisfied, gap


def _tool_call_key(name: str, arguments, result: str) -> Tuple[str, str, str]:
    """Return a stable key for detecting an exactly repeated tool call."""
    return name, canonical_arguments(arguments), result


def _call_public_tool(
    tool_manager: ToolManager, clients: Dict[str, str], init_state: Dict[str, dict],
    active: set, prefix: str, name: str, arguments, on_open=None, *, effect: dict | None = None,
) -> str:
    """Execute one ordinary public-tool call on this session's disposable client of the frozen opening.

    Locked and unknown tools are indistinguishable to the caller: the env boundary is a runtime
    rule, not only a schema filter. `clients` maps each opened env to its client id;
    `on_open(env, client_id)` runs once when a client is created.
    """
    try:
        env = tool_manager.resolve_server(name)
    except KeyError:
        return f"Error calling {name}: unknown tool."
    if env not in active:
        return f"Error calling {name}: unknown tool."
    try:
        arguments = parse_tool_arguments(arguments)
    except (TypeError, ValueError) as exc:
        return json.dumps({"error": str(exc)})
    if env not in clients:
        # Registered only once created, so cleanup never meets a client that does not exist
        try:
            tool_manager.get_or_create_client(f"{env}-{prefix}", init_state[env])
        except Exception as exc:
            # A constructor that rejects this world fails the call, not the lifecycle
            return f"Error calling {name}: the {env} environment cannot open this world: {type(exc).__name__}: {exc}"
        clients[env] = f"{env}-{prefix}"
        if on_open is not None:
            on_open(env, clients[env])
    snapshot = getattr(tool_manager, "get_config", None) if effect is not None else None
    before = snapshot(clients[env]) if snapshot is not None else None
    result = tool_manager.call_tool(clients[env], name, arguments)
    if snapshot is not None:
        effect["state_changed"] = before != snapshot(clients[env])
    return result


def _fused_result(repeat_counts: Dict[tuple, int], fuse_limit: int, name: str, arguments, result: str) -> str:
    """The result the model sees: raw, or prefixed with the futility warning once an exact call/result repeats `fuse_limit` times."""
    key = _tool_call_key(name, arguments, result)
    count = repeat_counts[key] = repeat_counts.get(key, 0) + 1
    if count >= fuse_limit:
        # The whole result stays: a re-read after elision must not lose the record it came for
        return (
            f"[Repeated result] This exact {name} call has returned the same result {count} times; "
            "repeating the call cannot add new information. Change approach or report the blocker.\n"
            + result
        )
    return result


def shown_tool_result(result: str, max_len: int) -> str:
    """The head of an oversized result as a model sees it; trajectories keep the whole result."""
    if not max_len or len(result) <= max_len:
        return result
    return (
        result[:max_len] + f"\n[Result truncated: {max_len} of {len(result)} characters shown. "
        "Use filters, paging or a get call for the records you need.]"
    )


BUDGET_HINT_ROUNDS = 4 # Tool rounds left at which a budgeted loop tells the model it must wrap up
_ELIDED_RESULT = "[Earlier result omitted to fit the context; repeat the call if you still need it.]"
_EVICTED_CALLS = "[Earlier tool rounds omitted to fit the context. These calls already ran; do not repeat writes: "
_KEPT_TEXT = 4000 # Characters an old long message keeps: its opening and the tool calls at its end


def _item_size(item) -> int:
    return len(json.dumps(item, ensure_ascii=False, default=str))


def _shrink_texts(value) -> None:
    """Middle-truncate every long `text` field of a stored session item in place."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "text" and isinstance(inner, str):
                value[key] = truncate(inner, _KEPT_TEXT)
            else:
                _shrink_texts(inner)
    elif isinstance(value, list):
        for inner in value:
            _shrink_texts(inner)


async def bound_history(session, pending, budget: int) -> int:
    """Bound old history without consuming the latest evidence or splitting native tool rounds."""
    if not budget:
        return 0
    items = deepcopy(await session.get_items())
    pending_size = len(pending) if isinstance(pending, str) else _item_size(pending)
    excess = pending_size + sum(_item_size(item) for item in items) - budget
    if excess <= 0:
        return 0
    is_result = lambda item: item.get("type") == "function_call_output"
    # A native model response's reasoning/calls and its parallel results are one replay unit.
    # Ends are after complete result batches; the last batch and everything after it stay intact.
    ends = [index + 1 for index, item in enumerate(items)
            if is_result(item) and (index + 1 == len(items) or not is_result(items[index + 1]))]
    latest = ends[-2] if len(ends) > 1 else 0
    protected = lambda index: index >= latest
    changed = set()
    # Only earlier results may be re-read. Never replace a fresh result with an invitation to re-read it.
    for shrink_results in (True, False):
        for index, item in enumerate(items):
            if excess <= 0:
                break
            if item is None or protected(index):
                continue
            before = _item_size(item)
            if shrink_results and is_result(item):
                if isinstance(item.get("output"), str) and len(item["output"]) > len(_ELIDED_RESULT):
                    item["output"] = _ELIDED_RESULT
            elif not shrink_results and item.get("role") != "user" and item.get("type") != "reasoning":
                _shrink_texts(item)
            saved = before - _item_size(item)
            if saved > 0:
                changed.add(index)
            excess -= saved
    # Old reasoning can itself exceed the budget. Evict complete old response/result rounds,
    # rather than deleting their required reasoning or erasing the newest tool results.
    # A short call list remains, so the agent does not repeat writes it no longer sees.
    start, evicted, note_size = 0, [], 0
    for end in ends[:-1]:
        if excess <= 0:
            break
        for index in range(start, end):
            item = items[index]
            if item is not None and item.get("role") not in ("user", "system", "developer"):
                if item.get("type") == "function_call":
                    evicted.append((index, f"{item.get('name')}({truncate(str(item.get('arguments')), 200)})"))
                excess -= _item_size(item)
                items[index] = None
                changed.add(index)
        start = end
        if evicted:
            note = {"role": "user", "content": _EVICTED_CALLS + "; ".join(call for _, call in evicted) + "]"}
            new_note_size = _item_size(note)
            excess += new_note_size - note_size
            note_size = new_note_size
    if evicted:
        items[evicted[0][0]] = note
    if changed:
        await session.clear_session()
        await session.add_items([item for item in items if item is not None])
    if excess > 0:
        logging.getLogger(__name__).warning(
            "History is %d characters (budget %d); keeping the prompt and latest tool round intact",
            budget + excess, budget,
        )
    return len(changed)


def _recorded_calls(trajectory: List[dict]) -> List[Tuple[str, object, str]]:
    """(name, arguments, result as shown) for every call in order; fails when a call lacks its response."""
    calls = []
    for index, step in enumerate(trajectory):
        if step.get("role") != "assistant" or not step.get("tools"):
            continue
        following = trajectory[index + 1] if index + 1 < len(trajectory) else {}
        results = (following.get("tools") or []) if following.get("role") == "tool" else []
        if len(results) != len(step["tools"]):
            raise ValueError(f"step {index} made {len(step['tools'])} calls but recorded {len(results)} results.")
        for call, response in zip(step["tools"], results):
            calls.append((call["name"], call.get("arguments"), response.get("result")))
    return calls


def replay_public_calls(
    tool_manager: ToolManager, init_state: Dict[str, dict], active: List[str], prefix: str,
    trajectory: List[dict], final_state: Dict[str, dict], fuse_limit: int, ignore_results=frozenset(),
    *, outcomes: dict | None = None,
) -> str:
    """Re-execute a recorded public trajectory from the exact opening; return the first divergence, or "".

    ``ignore_results`` names read tools whose results may differ (a decomposed tool); the final state still must match.
    When supplied, ``outcomes`` captures every compared result and the final state, continuing after mismatches.
    It stays empty unless replay completes, so an incomplete replay cannot establish baseline equivalence.
    """
    if outcomes is not None:
        outcomes.clear()
    try:
        calls = _recorded_calls(trajectory)
    except ValueError as exc:
        return f"incomplete call record: {exc}"
    clients: Dict[str, str] = {}
    repeat_counts: Dict[tuple, int] = {}
    replayed = deepcopy(init_state)
    results = [] if outcomes is not None else None
    error = ""
    try:
        for index, (name, arguments, recorded) in enumerate(calls):
            actual = _fused_result(repeat_counts, fuse_limit, name, arguments,
                                   _call_public_tool(tool_manager, clients, init_state, set(active), prefix, name, arguments))
            if results is not None:
                results.append(is_tool_error(actual) if name in ignore_results else actual)
            # A decomposed tool's result may change shape, never between success and error
            if actual != recorded and (name not in ignore_results or is_tool_error(actual) != is_tool_error(recorded)):
                if not error:
                    error = f"call {index} ({name}) returned a different result on replay ({_difference(recorded, actual)})."
                if outcomes is None:
                    return error
    finally:
        for env, client_id in clients.items():
            replayed[env] = tool_manager.close_client(client_id)
    if outcomes is not None:
        outcomes.update(results=results, final_state=replayed)
    if error:
        return error
    if same_json(replayed, final_state):
        return ""
    changed = [f"{env}: {_difference(final_state.get(env), replayed.get(env))}"
               for env in dict.fromkeys([*final_state, *replayed])
               if not same_json(final_state.get(env), replayed.get(env))]
    return f"final state differs on replay ({'; '.join(changed)})."


def _difference(recorded, actual, limit: int = 4) -> str:
    """The top-level keys whose values differ, recorded -> replayed, so a divergence says what changed."""
    before, after = (_decode_tool_result(value) if isinstance(value, str) else value for value in (recorded, actual))
    short = lambda value: json.dumps(value, ensure_ascii=False, default=str)[:120]
    if not (isinstance(before, dict) and isinstance(after, dict)):
        return f"{short(before)} -> {short(after)}"
    keys = [key for key in dict.fromkeys([*before, *after])
            if key not in before or key not in after or not same_json(before[key], after[key])]
    return ", ".join(f"{key}: {short(before.get(key, '<absent>'))} -> {short(after.get(key, '<absent>'))}"
                     for key in keys[:limit]) + (f" and {len(keys) - limit} more" if len(keys) > limit else "")


MAX_LITERAL_RESULT_CHARS = 65536 # Bound AST parsing of non-JSON list responses.


def _decode_tool_result(result: str):
    try:
        return json.loads(result)
    except (json.JSONDecodeError, TypeError):
        pass
    except (ValueError, RecursionError):
        return result
    if (not isinstance(result, str) or len(result) > MAX_LITERAL_RESULT_CHARS
            or not result.lstrip().startswith("[")):
        return result
    try:
        # Some tools return lists rendered by ToolManager with str() instead of JSON.
        decoded = ast.literal_eval(result)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return result

    def json_value(value):
        if isinstance(value, list):
            return all(json_value(item) for item in value)
        if isinstance(value, dict):
            return all(isinstance(key, str) and json_value(item) for key, item in value.items())
        return value is None or type(value) in (str, bool, int, float)

    if not isinstance(decoded, list) or not json_value(decoded):
        return result
    try:
        json.dumps(decoded, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        return result
    return decoded


def _resolve_argument(value, results: dict, label: str):
    if isinstance(value, dict):
        if set(value) == {"$from"}:
            ref = value["$from"]
            try:
                return deepcopy(resolve_path(results[ref["call"]], ref["path"]))
            except (KeyError, ModelOutputValidationError) as exc:
                raise ModelOutputValidationError(
                    f"{label} cannot resolve {ref['call']}{ref['path']!r}: {exc}"
                ) from exc
        return {
            key: _resolve_argument(item, results, f"{label}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _resolve_argument(item, results, f"{label}[{index}]")
            for index, item in enumerate(value)
        ]
    return deepcopy(value)


def unopenable_world(tool_manager: ToolManager, state: Dict[str, dict], envs) -> str:
    """Why a state cannot be reopened as a world (a tool wrote what the state model rejects), or empty."""
    for env in sorted(envs):
        message = tool_manager.validate_config(env, state[env]) if env in state else ""
        if message and not message.startswith("Successfully"):
            return truncate(message.split("For further information")[0].strip(), 400)
    return ""


def execute_calls(
    gen, context: QueryGenContext, query: str, calls: List[dict], reply: str, prefix: str,
) -> Tuple[Attempt, str]:
    """Execute an exact public-tool call plan on a disposable opening state; return it and its error."""
    turn = context.current_turn
    assert turn is not None
    init_state = turn.init_state
    active = set(gen._active_envs(context))
    clients: Dict[str, str] = {}
    results: Dict[str, object] = {}
    final_state = deepcopy(init_state)
    trajectory = [{"role": "user", "content": query}]
    termination_reason = "assistant_final"
    error = ""
    repeat_counts: Dict[tuple, int] = {}
    fuse_limit = gen.config.max_repeated_results

    try:
        for step in calls:
            arguments = _resolve_argument(step["arguments"], results, step["id"])
            effect = {}

            raw_result = _call_public_tool(
                gen.tool_manager,
                clients,
                init_state,
                active,
                prefix,
                step["tool"],
                arguments,
                effect=effect,
            )
            shown_result = _fused_result(
                repeat_counts,
                fuse_limit,
                step["tool"],
                arguments,
                raw_result,
            )
            trajectory.extend([
                {
                    "role": "assistant",
                    "content": "",
                    "tools": [{"name": step["tool"], "arguments": arguments, **effect}],
                },
                {
                    "role": "tool",
                    "content": "",
                    "tools": [{"name": step["tool"], "result": shown_result}],
                },
            ])
            if is_tool_error(raw_result):
                raise ModelOutputValidationError(
                    f"{step['id']} ({step['tool']}) failed: {raw_result}"
                )
            results[step["id"]] = _decode_tool_result(raw_result)
        trajectory.append({"role": "assistant", "content": reply})
    except (ModelOutputValidationError, KeyError, TypeError) as exc:
        termination_reason = "plan_error"
        error = str(exc)
    finally:
        for env, client_id in clients.items():
            final_state[env] = gen.tool_manager.close_client(client_id)

    if not error and (unopenable := unopenable_world(gen.tool_manager, final_state, active)):
        termination_reason = "plan_error"
        error = (
            f"The calls leave a world the environment cannot reopen ({unopenable}). A call pushed a record "
            "outside its valid range; use amounts, targets and order the records support."
        )

    if not error:
        divergence = replay_public_calls(
            gen.tool_manager, init_state, list(active), f"{prefix}:replay",
            trajectory, final_state, fuse_limit,
        )
        if divergence:
            termination_reason = "replay_error"
            error = f"Replay diverged: {divergence}"

    return make_attempt((trajectory, final_state, termination_reason), init_state), error


_CRASH = re.compile(r"\) failed: (Error calling \S+: .*)$", re.S)
CRASH_NOTE = (
    "\nThe tool raised an exception instead of refusing the arguments. If the same call also fails with "
    "valid arguments in your exploration, the tool is broken in this world: plan without it, or reject "
    "with unsupported_transition naming the tool."
)


def crashed_call(task: Task) -> str:
    """The exception text of the plan call that died inside a tool ("Error calling <tool>: ..."), or empty."""
    match = _CRASH.search(task.construction.get("execution", {}).get("error", ""))
    return match.group(1) if match and is_tool_crash(match.group(1)) else ""


def execute_plan(gen, context: QueryGenContext, task: Task) -> Attempt:
    """Execute Propose's exact public-tool plan on a disposable opening state."""
    assert task.spec is not None
    attempt, error = execute_calls(
        gen, context, task.query, task.construction["tool_calls"],
        task.construction["reference_reply"],
        f"{context.id}-plan:{len(context.turns)}:{task.candidate_index}",
    )
    task.construction["execution"] = {
        "termination_reason": attempt.termination_reason,
        "error": error,
    }
    return attempt


def _literal_strings(value) -> List[str]:
    """String leaves of call arguments, skipping $from references."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [] if "$from" in value else [item for child in value.values() for item in _literal_strings(child)]
    if isinstance(value, list):
        return [item for child in value for item in _literal_strings(child)]
    return []


def _underived_by_id(context: QueryGenContext, task: Task) -> Dict[str, str]:
    """Record ids a reference call passes literally that no earlier public evidence exposed, with a description each.

    A deterministic floor under the Forward Judge: ids are the keys of keyed collections in the
    opening state; evidence is the request, the conversation, the tool docs and earlier results.
    """
    assert task.reference is not None and context.current_turn is not None
    ids = {
        key
        for state in context.current_turn.init_state.values() if isinstance(state, dict)
        for rows in state.values()
        if isinstance(rows, dict) and rows and all(isinstance(row, dict) for row in rows.values())
        for key in rows if len(key) >= 4 and any(char.isdigit() or char == ":" for char in key)
    }
    known = "\n".join([task.query, render_turns(context.turns), json.dumps(context.assistant_tools, ensure_ascii=False)])
    results = [
        event["result"] for event in normalize_trajectory(task.reference.trajectory) if event["name"] != FINAL_REPLY
    ]
    problems: Dict[str, str] = {}
    for index, step in enumerate(task.construction["tool_calls"]):
        for value in _literal_strings(step["arguments"]):
            if value in ids and value not in known and value not in problems:
                problems[value] = f"{step['id']} ({step['tool']}) passes {value!r}"
        if index < len(results):
            result = results[index]
            known += "\n" + (result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str))
    return problems


def underived_identifiers(context: QueryGenContext, task: Task) -> List[str]:
    """One description per record id a reference call passes literally without earlier public evidence."""
    return list(_underived_by_id(context, task).values())


def _read_only_result(gen, context: QueryGenContext, call: dict, prefix: str) -> str:
    """The call's result on a disposable opening, or "" when it errors or changes state."""
    init_state = context.current_turn.init_state
    clients: Dict[str, str] = {}
    result = _call_public_tool(
        gen.tool_manager, clients, init_state, set(gen._active_envs(context)), prefix, call["tool"], call["arguments"],
    )
    after = {env: gen.tool_manager.close_client(client_id) for env, client_id in clients.items()}
    for env, state in after.items():
        # Closing an untouched client yields the opening in the normalized form a changed one is compared in
        gen.tool_manager.get_or_create_client(f"{env}-{prefix}:base", init_state[env])
        if state != gen.tool_manager.close_client(f"{env}-{prefix}:base"):
            return ""
    return "" if is_tool_error(result) else result


MAX_READ_DEPTH = 3 # Rounds of prepending reads: a get call may itself need the list call that exposes its id


def insert_missing_reads(gen, context: QueryGenContext, task: Task) -> bool:
    """Prepend the exploration reads that expose each underived id; keep the plan only if that makes it derivable."""
    calls = task.construction["tool_calls"]
    original = (calls, task.reference, task.construction.get("execution"))
    explored = task.construction.get("exploration", {}).get("calls", [])
    prefix = f"{context.id}-reads:{len(context.turns)}:{task.candidate_index}"
    prepended: List[dict] = []
    used: set = set()
    outputs: Dict[int, str] = {}
    problems = _underived_by_id(context, task)
    for _ in range(MAX_READ_DEPTH):
        fresh: List[dict] = []
        covered: set = set()
        for index, call in enumerate(explored):
            if covered >= set(problems):
                break
            if index in used:
                continue
            if index not in outputs:
                outputs[index] = _read_only_result(gen, context, call, prefix)
            result = outputs[index]
            found = {value for value in problems if value in result and value not in _literal_strings(call["arguments"])}
            if found - covered:
                taken = {step["id"] for step in [*calls, *prepended, *fresh]}
                call_id = next(f"read_{n}" for n in range(1, 100) if f"read_{n}" not in taken)
                fresh.append({"id": call_id, **deepcopy(call)})
                used.add(index)
                covered |= found
        # Reads found for the ids a first read passes go before it
        prepended = fresh + prepended
        if not fresh or len(calls) + len(prepended) > gen.config.max_plan_calls:
            break
        task.construction["tool_calls"] = prepended + calls
        task.reference = execute_plan(gen, context, task)
        if task.reference.termination_reason != "assistant_final":
            break
        problems = _underived_by_id(context, task)
        if not problems:
            gen.logger.logger.info(
                "🔧 Derivability | candidate %d | prepended %s", task.candidate_index,
                ", ".join(f"{step['id']} ({step['tool']})" for step in prepended),
            )
            return True
    task.construction["tool_calls"], task.reference, task.construction["execution"] = original
    return False


def replay_attempt(gen, context: QueryGenContext, attempt: Attempt, prefix: str) -> str:
    """Replay any role's attempt from the same frozen opening and tool boundary."""
    return replay_public_calls(
        gen.tool_manager, context.current_turn.init_state, gen._active_envs(context),
        f"{context.id}-{prefix}:replay", attempt.trajectory, attempt.final_state,
        gen.config.max_repeated_results,
    )


def make_attempt(result: tuple, initial_state: dict) -> Attempt:
    trajectory, final_state, termination_reason = result
    return Attempt(
        trajectory=trajectory, final_state=final_state,
        state_diff=render_state_diff(initial_state, final_state),
        termination_reason=termination_reason,
        tool_calls=count_tool_calls(trajectory),
    )


def format_trajectory(gen, trajectory: List[dict]) -> str:
    """Render a complete trajectory with truncation, collapsing identical repeated steps."""
    lines = []
    max_len = gen.config.max_evidence_item_chars
    trajectory = trajectory[1:] if trajectory[0]["role"] == "user" else trajectory
    seen: Dict[tuple, int] = {}
    omitted = 0
    for i, step in enumerate(trajectory):
        role, content, tools = step["role"], step["content"], step.get("tools", [])
        content = truncate(content, max_len)
        tools = "\n".join(
            truncate(
                item if isinstance(item, str) else json.dumps(
                    item, ensure_ascii=False, default=str,
                ),
                max_len,
            )
            for item in tools
        )
        count = seen[(role, content, tools)] = seen.get((role, content, tools), 0) + 1
        if count > 2: # An identical step carries no new information beyond its second occurrence
            omitted += 1
            if count == 3:
                lines.append(f"- {i+1}. [{role}] (identical to an earlier step; further repeats omitted)")
            continue
        lines.append(f"- {i+1}. [{role}] {content}\n{tools}")
    if omitted:
        lines.append(f"- ... {omitted} repeated step(s) omitted in total.")

    return "\n".join(lines)


def render_evidence_history(gen, turns: list) -> str:
    """Render committed trajectories for process-evidence verification."""
    blocks = [
        f"## Turn {index + 1}\n- [user] {turn.best_task.query}\n"
        f"{format_trajectory(gen, turn.best_task.reference.trajectory)}"
        for index, turn in enumerate(turns)
        if turn.best_task and turn.best_task.reference
    ]
    return "\n\n".join(blocks) if blocks else "No previous conversation."


def gate_reason(gen, attempt: Attempt) -> str:
    """Why an attempt cannot be the exported gold, or empty when it can."""
    if attempt.judge.termination_reason in {"error", "missing_verdict"}:
        return "no judge verdict"
    if not attempt.judge.decision:
        return "judged incorrect"
    if attempt.termination_reason != "assistant_final":
        return f"no final reply ({attempt.termination_reason})"
    return ""


async def run_public_tool_loop(
    gen, context: QueryGenContext, agent: Agent, prompt: str, *, sub_id: str,
    shown: Optional[str] = None,
    use_mailbox: bool = False, raise_on_error: bool = False, budget_hint: bool = False,
    reset_note: str = WORLD_RESET_NOTE,
    max_steps: Optional[int] = None,
) -> Tuple[List[dict], Dict[str, dict], str, dict]:
    """Run an agent on disposable public-tool clients of the frozen opening."""
    if use_mailbox:
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        retry_prompt = gen.context_manager.get_prompt(context.id, sub_id)
        if retry_prompt is not None:
            # The session survives a retry but every run opens fresh world clients
            prompt = f"{reset_note}\n\n{retry_prompt}"
    session = gen.context_manager.get_session(id=context.id, sub_id=sub_id)
    init_state = context.current_turn.init_state
    trajectory = [{"role": "user", "content": shown or prompt}]

    clients: Dict[str, str] = {}
    active_envs = set(gen._active_envs(context))
    final_state = deepcopy(init_state)
    interaction_step = 0
    termination_reason = "error"

    gen.logger.reset_run(context.id, sub_id, agent)

    # Stop exactly repeated calls from adding noise.
    repeat_counts: Dict[Tuple[str, str, str], int] = {}
    fuse_limit = gen.config.max_repeated_results
    output_json = {}

    def call_tool(tc) -> str:
        result = _call_public_tool(
            gen.tool_manager, clients, init_state, active_envs, f"{context.id}-{sub_id}", tc.name, tc.arguments,
        )
        return _fused_result(repeat_counts, fuse_limit, tc.name, tc.arguments, result)

    shown_len = gen.config.max_tool_result_chars
    final_agent = agent
    agent = gen._bind_tools(agent, getattr(context, "assistant_tools", []), call_tool)

    async def fit_context(pending) -> None:
        if not gen.config.max_history_chars:
            return
        shrunk = await bound_history(session, pending, gen.config.max_history_chars)
        if shrunk:
            gen.logger.logger.info("✂️ %s: shortened %d earlier items to fit the context", sub_id, shrunk)

    # Start the tool agentic loop
    step_limit = min(gen.config.max_interaction_steps, max_steps) if max_steps is not None else gen.config.max_interaction_steps
    try:
        while interaction_step < step_limit:
            await fit_context(prompt)
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_sdk_turns,
                shown_result=lambda result: shown_tool_result(result, shown_len),
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(
                trajectory, output, reasoning_content,
            )
            interaction_step += 1
            if prompt is None:
                termination_reason = reason
                break
            left = step_limit - interaction_step
            if budget_hint and left <= BUDGET_HINT_ROUNDS:
                hint = f"[{left} tool rounds remain. When they are used up you must give your final reply, so finish exploring now.]"
                if isinstance(prompt, str):
                    prompt += f"\n\n{hint}"
                else:
                    prompt = prompt + [{"role": "user", "content": hint}]
            if max(repeat_counts.values(), default=0) >= 2 * fuse_limit:
                # The warnings went unheeded; force one final reply and stop the attempt
                await fit_context(prompt)
                await gen._finalize(
                    trajectory, final_agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
                )
                termination_reason = "repeated_failure"
                break
        else:
            await fit_context(prompt)
            await gen._finalize(
                trajectory, final_agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
            )
            reply = trajectory[-1].get("content") or ""
            parser = gen.tool_parser
            # Finalization cannot execute calls; discarded calls are not a user reply.
            termination_reason = (
                "assistant_final" if reply.strip()
                and not parser.is_tool_call_attempt(reply)
                else "max_step"
            )
    except Exception as e:
        gen.logger.logger.warning("❌ Attempt %s failed: %s", sub_id, e, exc_info=True)
        if raise_on_error or provider_failure_kind(e):
            raise
    finally:
        for env, client_id in clients.items():
            final_state[env] = gen.tool_manager.close_client(client_id)
        from src.gen.grade_gen.evidence import attempt_identity
        task = getattr(context.current_turn, "current_task", None)
        metadata = {
            "role": final_agent.name, "purpose": sub_id,
            **({"phase_ids": list(task.covered)} if task and task.covered else {}),
            "tool_rounds": sum(1 for message in trajectory if message.get("role") == "assistant" and message.get("tools")),
            "interaction_rounds": interaction_step, "step_limit": step_limit,
            "termination_reason": termination_reason,
            "attempt_sha256": attempt_identity({"trajectory": trajectory, "final_state": final_state}),
        }
        output_json["execution"] = metadata
        gen.logger.flush_run(context.id, sub_id, metadata=metadata)

    return trajectory, final_state, termination_reason, output_json


def _render_candidate_dialogue(trajectory: list, *, max_chars: int = 6000) -> str:
    """Bound duplicated dialogue content while retaining actual message/action positions."""
    messages = [
        {"position": index, "role": message["role"], "content": message.get("content") or "",
         "tools": [tool.get("name", "") for tool in message.get("tools") or [] if isinstance(tool, dict)]}
        for index, message in enumerate(trajectory)
        if isinstance(message, dict) and message.get("role") in {"user", "assistant"}
    ]
    if not messages:
        return "Raw dialogue unavailable; intermediate communication is unverified, not proved absent."
    contents = [message["content"] for message in messages]
    for message in messages:
        message["content"] = ""
    metadata_size = len(json.dumps(messages, ensure_ascii=False, separators=(",", ":")))
    allowance = (max_chars - metadata_size) // len(messages)
    marker = "[truncated; omitted communication is unverified]"
    if allowance < len(marker):
        return (f"Raw dialogue omitted: {len(messages)} messages at positions "
                f"{messages[0]['position']} through {messages[-1]['position']} exceed the evidence bound; "
                "communication and ordering are unverified, not proved absent.")
    for message, content in zip(messages, contents):
        if len(content) > allowance or len(json.dumps(content, ensure_ascii=False)) - 2 > allowance:
            # JSON escapes consume at most six characters per input character. Share space so a
            # long initial request/final reply cannot consume an intervening explanation's budget.
            content = content[:(allowance - len(marker)) // 6] + marker
        message["content"] = content
    return json.dumps(messages, ensure_ascii=False, separators=(",", ":"))


def _render_backward_records(
    initial_state: dict, final_state: dict, *, max_chars: int = 6000,
) -> str:
    """Bound authoritative opening and changed records without consulting construction bindings."""
    from src.gen.grade_gen.helpers import _gg_added, _gg_records, _gg_touched

    changed = {}
    touched = _gg_touched(initial_state, final_state)
    added = _gg_added(initial_state, final_state)
    for env in sorted(set(touched) | set(added)):
        before = _gg_records((initial_state or {}).get(env))
        after = _gg_records((final_state or {}).get(env))
        for collection in sorted(set(touched.get(env, {})) | set(added.get(env, {}))):
            keys = set(touched.get(env, {}).get(collection) or {}) | set(added.get(env, {}).get(collection) or ())
            changed.setdefault(env, {})[collection] = {
                key: {"opening": before.get(collection, {}).get(key, "<absent>"),
                      "final": after.get(collection, {}).get(key, "<absent>")}
                for key in sorted(keys)
            }

    sections = []
    for heading, state, cap in (
        ("Authoritative Opening State (initial_state)", initial_state or {}, max_chars // 2),
        ("Executed Changed Records (opening and final)", changed, max_chars - max_chars // 2),
    ):
        raw = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        if len(raw) > cap:
            raw = raw[:cap] + f"...[truncated {len(raw) - cap} chars; omitted facts are unverified]"
        sections.append(f"# {heading}\n{raw}")
    return "\n\n".join(sections)


@retry("backward_judge_agent", fresh_session=True)
async def judge_backward(
    gen, context: QueryGenContext, *, sub_id: str, task: Task, attempt: Attempt,
    disputed_check_ids: Optional[List[str]] = None,
    contradicted_all_pass: bool = False,
    semantic_adjudication: Optional[dict] = None,
) -> None:
    """Judge one executed attempt independently against the request and public world."""
    from .review import original_request, request_sentences

    authoritative_request = original_request(context, task) or task.query
    if disputed_check_ids:
        unknown = set(disputed_check_ids) - {check.id for check in task.spec.checks}
        if unknown:
            raise ValueError(f"Unknown re-adjudication checks: {sorted(unknown)}")
    # Prepare
    if semantic_adjudication is not None:
        from src.gen.grade_gen.evidence import attempt_identity, input_identity, repair_scope, semantic_public_facts
        captured = {"trajectory": attempt.trajectory, "final_state": attempt.final_state}
        assert semantic_adjudication.get("attempt_sha256") == attempt_identity(captured), "Adjudication attempt changed."
        assert semantic_adjudication.get("scope_sha256") == sha256_json(repair_scope(task, input_identity(gen, context, task))), "Adjudication scope changed."
        assert semantic_adjudication.get("public_facts") == semantic_public_facts(captured), "Adjudication public facts changed."
        prior = semantic_adjudication.get("prior_reviews")
        assert isinstance(prior, dict) and prior and all(sha256_json(value) == key for key, value in prior.items()), "Adjudication must name immutable prior reviews."
    agent = gen.backward_judge_agent
    session = gen.context_manager.get_session(id=context.id, sub_id=sub_id)
    init_state = deepcopy(attempt.final_state)
    prompt = gen.context_manager.get_prompt(id=context.id, sub_id=sub_id)
    if prompt is None:
        normalized_trajectory = normalize_trajectory(attempt.trajectory)
        final_reply = final_reply_text(normalized_trajectory)
        prompt = JUDGE_AGENT_USER_PROMPT.format(
            clock=context.current_time or "unspecified",
            history=render_evidence_history(gen, context.turns),
            query=authoritative_request,
            current_query=task.query if task.query != authoritative_request else "Identical to Original Request.",
            request_clauses="\n".join(
                f"{index}. {sentence}" for index, sentence in enumerate(request_sentences(authoritative_request), 1)
            ),
            spec=json.dumps([
                {"id": check.id, "intent": check.intent} for check in task.spec.checks
            ], ensure_ascii=False, separators=(",", ":")),
            trajectory=json.dumps([
                {"event_index": index, **event} for index, event in enumerate(normalized_trajectory)
            ], ensure_ascii=False, indent=2),
            dialogue=_render_candidate_dialogue(attempt.trajectory),
            final_reply=final_reply or "(missing)",
            verification_contract=CHECK_RESULTS_PROMPT
            + f"The check_results keys are exactly: {json.dumps([check.id for check in task.spec.checks])}\n",
        )
        prompt += (
            "\n# Executed state changes\n" + attempt.state_diff
            + "\nFor state and preservation checks, a claim in the final reply is not proof of a state change. "
              "Judge each check's request-grounded intent and the whole request from actual facts and public rules.\n"
        )
        opening_state = getattr(getattr(context, "current_turn", None), "init_state", None) or {}
        if records_block := _render_backward_records(
            opening_state, attempt.final_state or {},
        ):
            prompt += "\n" + records_block + "\n"
        if disputed_check_ids or contradicted_all_pass:
            prompt += (
                "\n# Partial-credit re-adjudication\n"
                + (json.dumps(disputed_check_ids, ensure_ascii=False) + "\n" if disputed_check_ids else "")
                + "Reconsider these checks from every clause of their unchanged intents and the saved public facts. "
                "Explain each check separately in evidence, including required subject, status, source, "
                "preservation and prerequisite clauses. A correct amount does not establish corrected input facts; "
                "a correctly dated draft does not establish a submitted record. Conversely, do not import another "
                "check's identity or outcome requirement unless this check's own intent requires it. "
                + ("If the attempt fails the whole request, verify carefully whether the unmet obligation "
                   "already falls inside one of the named checks' stated intents — if so, mark that check "
                   "false rather than leaving every check true while request_satisfied is false. "
                   if contradicted_all_pass else "")
                + "Whole-request failure does not make every subgoal false. No prior label, grader result or "
                "binding is supplied as authority; keep a supported label even if the dispute remains unresolved.\n"
            )
        if semantic_adjudication is not None:
            prompt += (
                "\n# Bounded semantic ownership adjudication\n"
                + json.dumps(semantic_adjudication, ensure_ascii=False, separators=(",", ":"))
                + "\nPrior reviews are retained disputed opinions, NEVER authority. Judge independently from the "
                "unchanged request/check intents and captured public facts. No binding or grader answer is supplied. "
                "If one prior review is demonstrably erroneous, optionally add <semantic_resolution> JSON with "
                "attempt_sha256, scope_sha256 (copy supplied identities), resolves (exact prior review hashes), "
                "request_satisfied (your correcting verdict), request_quote, evidence_quote and explanation. "
                "Quote the controlling request exactly; evidence_quote must occur verbatim in one decoded "
                "public_facts string. Identify why the old whole-request or named-check verdict was wrong. "
                "Preserve wrong source identity, omitted required codes and forbidden order as negative. "
                "Public permission is not API reachability: unknown authority remains unresolved; omit the "
                "resolution rather than invent a carve-out. No majority voting, newest-opinion wins or "
                "repeated attempts to obtain a preferred label. All contradictory history stays retained.\n"
            )
    gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)

    trajectory = [{"role": "user", "content": prompt}]
    client_ids = {}
    baselines = {}
    active_envs = set(gen._active_envs(context))
    judge_step = 0
    decision = None
    evidence = ""
    termination_reason = "error"
    gen.logger.reset_run(context.id, sub_id, agent)

    def record_baseline(env: str, client_id: str) -> None:
        baselines[env] = gen.tool_manager.get_config(client_id)

    def call_tool(tc) -> str:
        # The judge verifies with the same tool boundary the reference had
        return _call_public_tool(
            gen.tool_manager, client_ids, init_state, active_envs,
            f"{context.id}-{sub_id}", tc.name, tc.arguments, on_open=record_baseline,
        )

    final_agent = agent
    agent = gen._bind_tools(agent, getattr(context, "assistant_tools", []), call_tool)

    # Start the tool agentic loop
    try:
        while judge_step < gen.config.max_interaction_steps:
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_sdk_turns,
                shown_result=lambda result: shown_tool_result(result, gen.config.max_tool_result_chars),
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(
                trajectory, output, reasoning_content,
            )
            judge_step += 1
            if prompt is None:
                if ("decision" not in output_json) or ("evidence" not in output_json):
                    termination_reason = "missing_verdict"
                    prompt = "Your final output must include the XML tag <decision></decision> and <evidence></evidence>."
                    continue
                termination_reason = reason
                break
        else:
            output_json = await gen._finalize(
                trajectory, final_agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
            )
            termination_reason = "max_step" if "decision" in output_json and "evidence" in output_json else "missing_verdict"
        if termination_reason != "missing_verdict":
            decision, evidence = _parse_judge_verdict(output_json)
    finally:
        mutated = [env for env, client_id in client_ids.items() if gen.tool_manager.close_client(client_id) != baselines.get(env)]
        from src.gen.grade_gen.evidence import attempt_identity
        metadata = {"role": final_agent.name, "purpose": sub_id,
                    **({"phase_ids": list(task.covered)} if task.covered else {}),
                    "tool_rounds": sum(1 for message in trajectory if message.get("role") == "assistant" and message.get("tools")),
                    "interaction_rounds": judge_step, "step_limit": gen.config.max_interaction_steps,
                    "termination_reason": termination_reason,
                    "attempt_sha256": attempt_identity({"trajectory": attempt.trajectory, "final_state": attempt.final_state})}
        gen.logger.flush_run(context.id, sub_id, metadata=metadata)

        attempt.judge.trajectory = trajectory
        # Publish no valid labels until the whole output and read-only verification are accepted.
        attempt.judge.decision = False
        attempt.judge.evidence = evidence
        attempt.judge.termination_reason = "error" if termination_reason == "error" else "missing_verdict"
        attempt.judge.check_results = {}
        attempt.judge.request_satisfied = None
        attempt.judge.request_gap = {}
        attempt.judge.semantic_resolution = {}
    if decision is None:
        raise AssertionError(
            "BackwardJudgeAgent did not produce a valid decision and evidence."
        )
    if mutated:
        # A verdict formed while writing to the state is not a verification: retry on a fresh copy
        gen.logger.logger.warning(
            "⚠️ Judge changed %s while verifying; retrying read-only.",
            ", ".join(mutated),
        )
        raise AssertionError(
            f"Your verification changed the state of {', '.join(mutated)}, so the verdict is discarded. "
            "Verify again on the fresh copy using read-only tools only, then give your verdict."
        )
    check_results = validate_check_results(last_payload(output_json.get("check_results")), task.spec, decision)
    request_satisfied, request_gap = _parse_request_verdict(
        output_json, task.query, decision, original_request=authoritative_request,
    )
    resolution = last_payload(output_json.get("semantic_resolution"))
    if resolution is not None:
        assert semantic_adjudication is not None, "A correction requires a supplied immutable adjudication packet."
        if isinstance(resolution, str):
            try:
                resolution = json.loads(resolution)
            except json.JSONDecodeError as exc:
                raise AssertionError("semantic_resolution must be a JSON object.") from exc
        assert isinstance(resolution, dict), "semantic_resolution must be a JSON object."
        assert resolution.get("request_satisfied") is request_satisfied, "Correction must match the independent verdict."
        # Persist the opinion even when its attempted correction is invalid. Evidence validation
        # in the repair bank rejects the correction without another friendly-label retry.
        attempt.judge.semantic_resolution = deepcopy(resolution)
    attempt.judge.decision = decision
    attempt.judge.check_results = check_results
    attempt.judge.request_satisfied = request_satisfied
    attempt.judge.request_gap = request_gap
    attempt.judge.termination_reason = termination_reason


@retry("forward_judge_agent", fresh_session=True)
async def judge_forward(
    gen,
    context: QueryGenContext,
    task: Task,
    *,
    sub_id: str,
) -> dict:
    """Judge whether the executed plan is derivable from public task evidence."""
    assert task.reference is not None
    output_json = await gen._run_stage(
        gen.forward_judge_agent,
        id=context.id,
        sub_id=sub_id,
        context=context,
        tags=("decision", "evidence"),
        build_prompt=lambda: FORWARD_JUDGE_USER_PROMPT.format(
            clock=context.current_time or "unspecified",
            history=render_turns(context.turns),
            query=task.query,
            tools=render_tools(context.assistant_tools, mode="md"),
            trajectory=json.dumps(
                normalize_trajectory(task.reference.trajectory),
                ensure_ascii=False,
                indent=2,
            ),
            tool_calls=json.dumps(task.construction["tool_calls"], ensure_ascii=False, indent=2),
        ),
    )
    decision, evidence = _parse_judge_verdict(output_json)
    return {"decision": decision, "evidence": evidence}


async def judge_noop(gen, context: QueryGenContext, task: Task, *, sub_id: str) -> Dict[str, bool]:
    """Label every check on an attempt that does nothing; the grader must reproduce these labels."""
    noop = Attempt(
        trajectory=[
            {"role": "user", "content": task.query},
            {"role": "assistant", "content": "No action taken.", "tools": []},
        ],
        final_state=deepcopy(context.current_turn.init_state),
        state_diff=render_state_diff(context.current_turn.init_state, context.current_turn.init_state),
        termination_reason="assistant_final",
    )
    await judge_backward(gen, context, sub_id=sub_id, task=task, attempt=noop)
    task.construction["noop_evidence"] = noop.judge.evidence
    return dict(noop.judge.check_results)


def _raise_unless_unverified(result) -> None:
    """Only provider failures and exhausted output contracts leave a candidate unverified; others are bugs."""
    if isinstance(result, BaseException) and not (provider_failure_kind(result) or isinstance(result, ModelOutputError)):
        raise result


def _quality_finding(item: dict) -> bool:
    """Only explicit nonmaterial Review diagnostics may outlive the repair budget."""
    return item.get("owner") == "propose" and item.get("reason") in {"naturalness", "lever_leak"}


def _reusable_binding_repair_verdicts(
    context: QueryGenContext, task: Task,
) -> Optional[Tuple[dict, dict, dict, str, object]]:
    """Reuse parent's Forward/Backward/Noop verdicts when a binding-only repair changed only evidence."""
    repair = task.construction.get("contract_repair")
    if not isinstance(repair, dict) or type(repair.get("parent")) is not int:
        return None
    turn = getattr(context, "current_turn", None)
    candidates = getattr(turn, "tasks", None) or []
    parent = next(
        (item for item in candidates if item is not task and item.candidate_index == repair["parent"]),
        None,
    )
    if parent is None or parent.reference is None or task.reference is None:
        return None
    if (
        parent.query != task.query
        or parent.spec != task.spec
        or parent.construction.get("tool_calls") != task.construction.get("tool_calls")
        or parent.construction.get("reference_reply") != task.construction.get("reference_reply")
        or parent.reference.final_state != task.reference.final_state
        or parent.reference.trajectory != task.reference.trajectory
    ):
        return None
    judges = parent.construction.get("judges") or {}
    forward = judges.get("forward")
    backward = judges.get("backward")
    noop = parent.construction.get("noop_check_results")
    check_ids = {check.id for check in task.spec.checks}
    if (
        not isinstance(forward, dict) or forward.get("decision") is not True
        or not isinstance(backward, dict) or backward.get("status") != "judged"
        or backward.get("decision") is not True or backward.get("request_satisfied") is not True
        or not isinstance(noop, dict) or set(noop) != check_ids
        or not all(type(value) is bool for value in noop.values())
    ):
        return None
    return (
        deepcopy(forward),
        deepcopy(backward),
        deepcopy(noop),
        str(parent.construction.get("noop_evidence", "")),
        deepcopy(parent.reference.judge),
    )


async def judge_candidate(
    gen,
    context: QueryGenContext,
    task: Task,
) -> dict:
    """Run Review/Forward first; only an otherwise viable candidate pays for Backward and no-op labels.

    A subgoal that doing nothing already satisfies rewards no work: it becomes a preservation constraint,
    or, when no other subgoal is left, the design is routed back to Design.
    """
    from .review import review
    from src.gen.grade_gen.bindings import validate_binding_paths

    assert task.reference is not None and task.spec is not None
    try:
        entries = task.construction.get("evidence", {})
        if any("binding" in entry for entry in entries.values()):
            validate_binding_paths(entries, context.current_turn.init_state)
    except ModelOutputValidationError as exc:
        result = {"accepted": False, "route": "propose", "reason": "defect",
                  "feedback": [{"owner": "propose", "check_id": "binding", "evidence": str(exc)}]}
        task.construction["review"] = result
        return result
    prefix = f"{len(context.turns)}:{task.candidate_index}"
    reused = _reusable_binding_repair_verdicts(context, task)
    review_job = review(
        gen,
        context,
        task,
        sub_id=f"{gen.review_agent.name}:{prefix}",
    )

    async def verdict(job):
        try:
            return await job
        except BaseException as exc:
            _raise_unless_unverified(exc)
            return exc

    if reused is not None:
        reused_forward, reused_backward, reused_noop, reused_noop_evidence, reused_ref_judge = reused
        review_result = await verdict(review_job)
        forward = reused_forward
        backward_error = None
        backward_ran = True
        task.reference.judge = reused_ref_judge
    else:
        forward_job = judge_forward(
            gen,
            context,
            task,
            sub_id=f"{gen.forward_judge_agent.name}:{prefix}",
        )
        jobs = [asyncio.create_task(verdict(job)) for job in (review_job, forward_job)]
        try:
            review_result, forward = await asyncio.gather(*jobs)
        except BaseException:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            raise
        backward_error = None
        backward_ran = (
            isinstance(review_result, dict)
            and (review_result["accepted"] or bool(review_result["feedback"])
                 and all(_quality_finding(item) for item in review_result["feedback"]))
            and isinstance(forward, dict) and forward["decision"]
        )
        if backward_ran:
            try:
                await judge_backward(
                    gen, context, sub_id=f"{gen.backward_judge_agent.name}:{prefix}",
                    task=task, attempt=task.reference,
                )
            except BaseException as exc:
                _raise_unless_unverified(exc)
                backward_error = exc

    review_error = review_result if isinstance(review_result, Exception) else None
    if review_error is not None:
        review_result = {
            "accepted": False,
            "feedback": [{
                "check_id": "tool_calls",
                "problem": f"Review agent error: {review_error}",
                "suggestion": "Review did not finish; no proposal defect was established.",
            }],
        }
    backward = reused_backward if reused is not None else {
        "status": "unverified" if backward_error else "judged" if backward_ran else "skipped",
        "decision": task.reference.judge.decision if backward_ran else None,
        "evidence": task.reference.judge.evidence if backward_ran else "",
        "check_results": dict(task.reference.judge.check_results) if backward_ran else {},
        "request_satisfied": task.reference.judge.request_satisfied if backward_ran else None,
        "request_gap": dict(task.reference.judge.request_gap) if backward_ran else {},
    }
    if isinstance(backward_error, Exception):
        backward["decision"] = False
        backward["evidence"] = (
            backward["evidence"]
            or f"{type(backward_error).__name__}: {backward_error}"
        )
    forward_error = forward if isinstance(forward, Exception) else None
    if forward_error is not None:
        forward = {
            "decision": False,
            "evidence": f"{type(forward_error).__name__}: {forward_error}",
        }
    task.construction["judges"] = {
        "review": review_result,
        "backward": backward,
        "forward": forward,
    }

    findings = []
    if review_error is not None:
        findings.append({
            "judge": "review", "owner": "infrastructure", "check_id": "",
            "evidence": f"{type(review_error).__name__}: {review_error}",
        })
    elif not review_result["accepted"]:
        findings.extend({
            "judge": "review", "owner": item["owner"],
            "check_id": item["check_id"],
            "evidence": item["problem"], "suggestion": item["suggestion"],
            **({"lever": item["lever"]} if "lever" in item else {}),
            **({"reason": item["reason"]} if "reason" in item else {}),
        } for item in review_result["feedback"])
    if isinstance(backward_error, Exception):
        findings.append({
            "judge": "backward", "owner": "infrastructure", "check_id": "",
            "evidence": f"{type(backward_error).__name__}: {backward_error}",
        })
    elif backward["decision"] and not isinstance(task.reference.judge.request_satisfied, bool):
        findings.append({
            "judge": "backward", "owner": "infrastructure", "check_id": "task",
            "evidence": (task.reference.judge.request_gap or {}).get("problem")
                        or "Whole-request completion is unverified despite every frozen check passing.",
        })
    elif backward["decision"] and task.reference.judge.request_satisfied is False:
        gap = task.reference.judge.request_gap or {}
        findings.append({
            "judge": "backward", "owner": "propose", "check_id": "task",
            "evidence": (
                "Every check passes, but the reference leaves the request unmet"
                + (f" at {gap['quote']!r}" if gap.get("quote") else "") + f": {gap.get('problem') or backward['evidence']}"
                + " Complete the request in the reference, and bind that clause to a check assertion "
                  "so a solver who skips it fails."
            ),
        })
    elif backward_ran and not backward["decision"]:
        failed_checks = sorted(
            check_id
            for check_id, passed in backward["check_results"].items()
            if not passed
        )
        findings.append({
            "judge": "backward", "owner": "propose",
            "check_id": ",".join(failed_checks),
            "evidence": backward["evidence"],
        })
    if forward_error is not None:
        findings.append({
            "judge": "forward", "owner": "infrastructure", "check_id": "",
            "evidence": f"{type(forward_error).__name__}: {forward_error}",
        })
    elif not forward["decision"]:
        findings.append({
            "judge": "forward", "owner": "propose", "check_id": "tool_calls",
            "evidence": forward["evidence"],
        })
    if not all(_quality_finding(item) for item in findings):
        noop = None # Material findings block; accepted and quality-only candidates still need full labels
    elif reused is not None:
        noop = reused_noop
        task.construction["noop_evidence"] = reused_noop_evidence
    else:
        try:
            noop = await judge_noop(gen, context, task, sub_id=f"{gen.backward_judge_agent.name}:{prefix}:noop")
        except BaseException as exc:
            _raise_unless_unverified(exc)
            noop = exc
    if noop is None:
        pass
    elif isinstance(noop, Exception):
        findings.append({
            "judge": "noop", "owner": "infrastructure", "check_id": "",
            "evidence": f"{type(noop).__name__}: {noop}",
        })
    else:
        task.construction["noop_check_results"] = noop
        broken = sorted(check.id for check in task.spec.checks if check.kind == "constraint" and noop[check.id] is False)
        if broken:
            findings.append({
                "judge": "noop", "owner": "propose", "check_id": ",".join(broken),
                "evidence": (
                    "The untouched opening is labelled false for these preservation constraints: "
                    + ", ".join(broken) + ". Reconcile their request, frozen bindings and no-op "
                    "rationale; separate required new work from facts that must stay true. The "
                    "label alone does not establish which input is wrong."
                ),
            })
        idle = sorted(check.id for check in task.spec.checks if check.kind == "subgoal" and noop[check.id])
        if idle and len(idle) < sum(check.kind == "subgoal" for check in task.spec.checks):
            # A subgoal the untouched world already meets only has to stay true: relabel it, no redesign
            task.spec = replace(task.spec, checks=[
                replace(check, kind="constraint", evidence_kind="preservation") if check.id in idle else check
                for check in task.spec.checks
            ])
            task.construction["relabeled_preservation"] = idle
            gen.logger.logger.info("🔁 No-op already meets %s; relabeled as preservation", ", ".join(idle))
        elif idle:
            findings.append({
                "judge": "noop", "owner": "design", "check_id": ",".join(idle),
                "evidence": (
                    "Doing nothing already satisfies these subgoals, so they reward no work. Make a "
                    "condition that must merely stay true a constraint, or replace it with an "
                    "outcome the user still needs."
                ),
            })
    owners = {item["owner"] for item in findings}
    route = "design" if "design" in owners else (
        "propose" if "propose" in owners else "infrastructure" if findings else ""
    )
    result = {
        "accepted": not findings,
        # Nonmaterial quality diagnostics remain in raw Review after the bounded repair budget.
        "quality_only": bool(findings) and all(_quality_finding(item) for item in findings),
        "route": route,
        "reason": "unverified" if route == "infrastructure" else "defect" if findings else "",
        "feedback": findings,
    }
    for error in (review_error, backward_error, forward_error, noop):
        if failure_kind := provider_failure_kind(error):
            result["failure_kind"] = failure_kind
            break
    task.construction["review"] = result
    return result


def probe_outcome(probe: dict | None) -> str:
    """Classify a saved solver probe (folders before Oct 16): only a finished attempt is evidence of difficulty."""
    if not probe or "solved" not in probe:
        return "missing"
    if probe["solved"]:
        return "solved"
    return "failed" if probe.get("termination") == "assistant_final" else "inconclusive"
