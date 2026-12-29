"""Execute reference plans and run the Forward and Backward Judges."""
from __future__ import annotations

import ast
import json
import re
from copy import deepcopy
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple

from agents import Agent
from jsonschema import Draft202012Validator

from src.gen.patch import same_json
from src.gen.task_contract import (
    quotes_request,
    render_checks,
    resolve_path,
    validate_check_results,
)
from src.gen.evidence import FINAL_REPLY, final_reply_text, last_payload, normalize_trajectory, render_state_diff
from src.utils.tool_result import is_tool_crash, is_tool_error
from src.tools.tool_manager import ToolManager
from src.tools.argument_schema import reference_schema_error
from src.tools.tool_template import render_tools
from src.tools.tool_parser import ResponsesToolParser
from src.utils.decorator import ContextOverflowError, ModelOutputError, ModelOutputValidationError, provider_failure_kind, retry
from src.utils.hashing import sha256_json
from src.utils.parser import strip_code_fences, truncate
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


def _parse_request_verdict(output: dict, request: str, checks_pass: bool) -> Tuple[Optional[bool], Dict[str, str]]:
    """Keep whole-request completion independent; unknown evidence never triggers another retry."""
    raw = last_payload(output.get("request_satisfied"))
    satisfied = raw if isinstance(raw, bool) else (
        {"true": True, "false": False}.get(raw.strip().lower()) if isinstance(raw, str) else None
    )
    gap: Dict[str, str] = {}
    if satisfied is None and checks_pass:
        gap = {
            "quote": "",
            "problem": "Whole-request completion is unverified: request_satisfied is missing, unknown or malformed.",
        }
    if satisfied is False and checks_pass:
        value = last_payload(output.get("request_gap"))
        try:
            value = json.loads(strip_code_fences(str(value))) if not isinstance(value, dict) else value
        except (TypeError, ValueError):
            value = {"problem": str(value or "")}
        if not isinstance(value, dict): # A bare JSON string, number or list is the problem text
            value = {"problem": "" if value is None else str(value)}
        quote = str(value.get("quote") or "").strip()
        gap = {
            # A gap must point at the request's own words; an unquoted one is kept only as a problem
            "quote": quote if quote and quotes_request(quote, request) else "",
            "problem": str(value.get("problem") or "").strip(),
        }
    return satisfied, gap


def _tool_call_key(name: str, arguments, result: str) -> Tuple[str, str, str]:
    """Return a stable key for detecting an exactly repeated tool call."""
    return name, canonical_arguments(arguments), result


def _call_public_tool(
    tool_manager: ToolManager, clients: Dict[str, str], init_state: Dict[str, dict],
    active: set, prefix: str, name: str, arguments, on_open=None,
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
    return tool_manager.call_tool(clients[env], name, arguments)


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


async def bound_history(session, parser, pending, budget: int) -> int:
    """Bound old history without consuming the latest evidence or splitting native tool rounds."""
    if not budget:
        return 0
    items = deepcopy(await session.get_items())
    pending_size = len(pending) if isinstance(pending, str) else _item_size(pending)
    excess = pending_size + sum(_item_size(item) for item in items) - budget
    if excess <= 0:
        return 0
    native = isinstance(parser, ResponsesToolParser)
    opening = "" if native else parser.format_tool_responses(["\0"]).split("\0")[0]
    is_result = lambda item: (
        item.get("type") == "function_call_output" if native else
        item.get("role") == "user" and isinstance(item.get("content"), str)
        and item["content"].startswith(opening)
    )
    # A native model response's reasoning/calls and its parallel results are one replay unit.
    # Ends are after complete result batches; the last batch and everything after it stay intact.
    ends = [index + 1 for index, item in enumerate(items)
            if is_result(item) and (index + 1 == len(items) or not is_result(items[index + 1]))]
    latest = ends[-2] if len(ends) > 1 else 0
    tail_start = ends[-1] if ends else 0
    newest_result = max((index for index, item in enumerate(items) if is_result(item)), default=-1)
    protected = lambda index: (latest <= index < tail_start if ends else False) if native else index == newest_result
    changed = set()
    # Template transports do not replay these reasoning items as part of their tool protocol.
    for index, item in enumerate(items):
        if excess <= 0:
            break
        if not native and item.get("type") == "reasoning":
            excess -= _item_size(item)
            items[index] = None
            changed.add(index)
    # Only earlier results may be re-read. Never replace a fresh result with an invitation to re-read it.
    for shrink_results in (True, False):
        for index, item in enumerate(items):
            if excess <= 0:
                break
            if item is None or protected(index):
                continue
            before = _item_size(item)
            if shrink_results and is_result(item):
                if native and isinstance(item.get("output"), str) and len(item["output"]) > len(_ELIDED_RESULT):
                    item["output"] = _ELIDED_RESULT
                elif not native and _ELIDED_RESULT not in item["content"]:
                    item["content"] = parser.format_tool_responses([_ELIDED_RESULT] * item["content"].count(opening))
            elif not shrink_results and item.get("role") != "user" and item.get("type") != "reasoning":
                if item.get("role") == "assistant" and isinstance(item.get("content"), str):
                    item["content"] = truncate(item["content"], _KEPT_TEXT)
                _shrink_texts(item)
            saved = before - _item_size(item)
            if saved > 0:
                changed.add(index)
            excess -= saved
    # Old reasoning can itself exceed the budget. Evict complete old response/result rounds,
    # rather than deleting their required reasoning or erasing the newest tool results.
    # A short call list remains, so the agent does not repeat writes it no longer sees.
    start, evicted, note_size = 0, [], 0
    if native:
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
    # Post-exploration validation retries (after the latest tool batch) have no tool-round
    # pairing to preserve; evict superseded retry turns oldest-first before failing closed,
    # keeping index 0 (opening contract) and the latest tool batch intact.
    if native and excess > 0:
        # Never evict a reasoning item paired with a kept function_call in the tail.
        last_fc = max(
            (i for i in range(tail_start, len(items))
             if items[i] is not None and items[i].get("type") == "function_call"),
            default=-1,
        )
        paired_reasoning = {
            i for i in range(tail_start, last_fc)
            if items[i] is not None and items[i].get("type") == "reasoning"
        } if last_fc >= 0 else set()
        retry_start = max(tail_start, 1)
        retry_end = len(items) if pending else max(retry_start, len(items) - 1)
        for index in range(retry_start, retry_end):
            if excess <= 0:
                break
            if index in paired_reasoning:
                continue
            item = items[index]
            if (item is not None and item.get("role") not in ("system", "developer")
                    and item.get("type") not in ("function_call", "function_call_output")):
                excess -= _item_size(item)
                items[index] = None
                changed.add(index)
    if excess > 0:
        raise ContextOverflowError(
            f"History is {budget + excess} characters (budget {budget}); cannot fit the prompt and latest tool round."
        )
    if changed:
        await session.clear_session()
        await session.add_items([item for item in items if item is not None])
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
    if not error and not same_json(replayed, final_state):
        changed = [f"{env}: {_difference(final_state.get(env), replayed.get(env))}"
                   for env in dict.fromkeys([*final_state, *replayed])
                   if not same_json(final_state.get(env), replayed.get(env))]
        error = f"final state differs on replay ({'; '.join(changed)})."
    # Publish only after cleanup and all comparison/diagnostic work have succeeded.
    if outcomes is not None:
        outcomes.update(results=results, final_state=replayed)
    return error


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
                    f"$from resolution failed at {label}: cannot resolve {ref['call']}{ref['path']!r}: {exc}"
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


def is_readonly_variant(context: QueryGenContext) -> bool:
    """Explicit family modes take precedence over scheduled hard retrieval openings."""
    family = getattr(context, "family", None)
    if family:
        return family.get("expected_action_mode") == "readonly_reply"
    if getattr(getattr(context, "config", None), "difficulty_tier", None) != "hard":
        return False
    scenario = getattr(context, "current_scenario", None)
    return bool(scenario and not scenario.turns and scenario.pending_phases
                and scenario.pending_phases[0].goal_kind == "retrieve_explain")


def _is_write_tool_call(
    tool_name: str,
    assistant_tools: Optional[Sequence[dict]] = None,
    env_names: Optional[Sequence[str]] = None,
) -> bool:
    """Return True when tool_name is a write/mutating tool per canonical naming or explicit read-only doc."""
    from src.gen.env_gen.checks import _DECLARES_READ, _DECLARES_WRITE, is_read_tool

    name = str(tool_name or "").strip()
    if not name:
        return False

    short = ""
    lowered = name.lower()
    for env in sorted((env_names or ()), key=len, reverse=True):
        prefix = f"{env.lower()}_"
        if lowered.startswith(prefix):
            short = name[len(prefix):]
            break
    if not short:
        if is_read_tool(name):
            return False
        short = name.split("_", 1)[-1] if "_" in name else name

    # Canonical read-verb tools (get_*, list_*, etc.) are treated as reads here so prose mentioning
    # other write tools (e.g. "catalogs that every write tool enforces") never causes a false positive;
    # any read-named tool that actually mutates state at runtime is still caught by step snapshots.
    if is_read_tool(short):
        return False

    description = ""
    for entry in assistant_tools or ():
        if not isinstance(entry, dict):
            continue
        fn = entry.get("function") if isinstance(entry.get("function"), dict) else entry
        if fn.get("name") == name:
            description = str(fn.get("description") or "")
            break
    if description and _DECLARES_READ.search(description) and not _DECLARES_WRITE.search(description):
        return False
    return True


def _planned_or_executed_calls(task: Task) -> List[Tuple[str, str]]:
    """Return (step_id, tool_name) pairs from tool_calls or fallback trajectory."""
    planned = (task.construction or {}).get("tool_calls") or []
    if planned:
        return [
            (str(step.get("id") or f"step_{idx + 1}"), str(step.get("tool") or ""))
            for idx, step in enumerate(planned)
            if isinstance(step, dict) and step.get("tool")
        ]
    out: List[Tuple[str, str]] = []
    if task.reference is not None:
        idx = 0
        for turn in task.reference.trajectory or ():
            if turn.get("role") != "assistant":
                continue
            for call in turn.get("tools") or ():
                if isinstance(call, dict) and call.get("name"):
                    idx += 1
                    out.append((f"call_{idx}", str(call["name"])))
    return out


def readonly_mutation_violation(context: QueryGenContext, task: Task) -> str:
    """Return a concrete violation message if a readonly_reply variant mutated state or called a write tool."""
    if not is_readonly_variant(context):
        return ""
    turn = getattr(context, "current_turn", None)
    exec_meta = (task.construction or {}).get("execution") or {}
    mutated_steps = list(exec_meta.get("mutated_steps") or [])
    mutated_envs: list[str] = []
    if exec_meta.get("readonly_checked"):
        mutated_envs = list(exec_meta.get("mutated_envs") or [])
    elif task.reference is not None and turn is not None and task.reference.final_state != turn.init_state:
        init_s = turn.init_state if isinstance(turn.init_state, dict) else {}
        final_s = task.reference.final_state if isinstance(task.reference.final_state, dict) else {}
        mutated_envs = sorted(env for env in set(init_s) | set(final_s) if final_s.get(env) != init_s.get(env))

    init_s = turn.init_state if (turn is not None and isinstance(turn.init_state, dict)) else {}
    env_names = list(init_s.keys())
    assistant_tools = getattr(context, "assistant_tools", None)
    write_calls = [
        f"{step_id} ({tool_name})"
        for step_id, tool_name in _planned_or_executed_calls(task)
        if _is_write_tool_call(tool_name, assistant_tools=assistant_tools, env_names=env_names)
    ]

    if not mutated_steps and not mutated_envs and not write_calls:
        return ""
    details = []
    if mutated_steps:
        details.append("mutating calls: " + ", ".join(mutated_steps[:8]))
    if write_calls:
        details.append("write-capable tool calls: " + ", ".join(write_calls[:8]))
    if mutated_envs:
        details.append("changed envs: " + ", ".join(mutated_envs))
    return (
        "Read-only variant violation (expected_action_mode='readonly_reply'): the reference plan "
        f"violated zero-write isolation ({'; '.join(details)}). A readonly_synthesis_audit variant must "
        "perform zero state mutations, call only read-only tools, and deliver all requested facts via answer_facts."
    )


def execute_calls(
    gen, context: QueryGenContext, query: str, calls: List[dict], reply: str, prefix: str,
    *, mutated_steps: Optional[List[str]] = None, readonly_report: Optional[Dict[str, Any]] = None,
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
    want_readonly_tracking = mutated_steps is not None or readonly_report is not None
    track_step_mutations = want_readonly_tracking and hasattr(gen.tool_manager, "get_config")
    initial_open_snapshots: Dict[str, object] = {}
    env_snapshots: Dict[str, object] = {}
    recorded_step_mutations: List[str] = []
    schemas = {tool["function"]["name"]: tool["function"].get("parameters")
               for tool in getattr(context, "assistant_tools", ())}

    try:
        for step in calls:
            arguments = _resolve_argument(step["arguments"], results, step["id"])
            schema = schemas.get(step["tool"])
            if schema is not None:
                violation = next(Draft202012Validator(schema).iter_errors(arguments), None)
                if violation is not None:
                    raise ModelOutputValidationError(
                        f"{step['id']} ({step['tool']}) arguments violate exported tool schema "
                        f"at {violation.json_path}: {violation.message}"
                    )
            step_env = None
            if track_step_mutations:
                try:
                    step_env = gen.tool_manager.resolve_server(step["tool"])
                except KeyError:
                    step_env = None
                if step_env and step_env not in initial_open_snapshots and step_env in clients:
                    snap = deepcopy(gen.tool_manager.get_config(clients[step_env]))
                    initial_open_snapshots[step_env] = snap
                    env_snapshots[step_env] = deepcopy(snap)

            def _record_initial_snap(opened_env: str, opened_cid: str) -> None:
                if track_step_mutations and opened_env not in initial_open_snapshots:
                    snap = deepcopy(gen.tool_manager.get_config(opened_cid))
                    initial_open_snapshots[opened_env] = snap
                    env_snapshots[opened_env] = deepcopy(snap)

            raw_result = _call_public_tool(
                gen.tool_manager,
                clients,
                init_state,
                active,
                prefix,
                step["tool"],
                arguments,
                on_open=_record_initial_snap if track_step_mutations else None,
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
                    "tools": [{"name": step["tool"], "arguments": arguments}],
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
            if track_step_mutations and step_env and step_env in clients:
                after_snap = gen.tool_manager.get_config(clients[step_env])
                if after_snap != env_snapshots.get(step_env):
                    entry = f"{step['id']} ({step['tool']} -> {step_env})"
                    recorded_step_mutations.append(entry)
                    if mutated_steps is not None:
                        mutated_steps.append(entry)
                    env_snapshots[step_env] = deepcopy(after_snap)
            results[step["id"]] = _decode_tool_result(raw_result)
        trajectory.append({"role": "assistant", "content": reply})
    except (ModelOutputValidationError, KeyError, TypeError) as exc:
        termination_reason = "plan_error"
        error = str(exc)
    finally:
        for env, client_id in clients.items():
            final_state[env] = gen.tool_manager.close_client(client_id)
        if readonly_report is not None:
            readonly_report["checked"] = bool(track_step_mutations)
            readonly_report["mutated_steps"] = list(recorded_step_mutations)
            readonly_report["mutated_envs"] = sorted(
                env for env in (set(init_state) | set(final_state))
                if final_state.get(env) != (
                    initial_open_snapshots[env] if env in initial_open_snapshots else init_state.get(env)
                )
            )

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
    readonly = is_readonly_variant(context)
    readonly_report: Optional[Dict[str, Any]] = {} if readonly else None
    if readonly:
        attempt, error = execute_calls(
            gen, context, task.query, task.construction["tool_calls"],
            task.construction["reference_reply"],
            f"{context.id}-plan:{len(context.turns)}:{task.candidate_index}",
            readonly_report=readonly_report,
        )
    else:
        attempt, error = execute_calls(
            gen, context, task.query, task.construction["tool_calls"],
            task.construction["reference_reply"],
            f"{context.id}-plan:{len(context.turns)}:{task.candidate_index}",
        )
    if not error and (error := reference_schema_error(attempt.trajectory, getattr(context, "assistant_tools", ()))):
        attempt.termination_reason = "plan_error"
    task.construction["execution"] = {
        "termination_reason": attempt.termination_reason,
        "error": error,
        **(
            {
                "readonly_checked": bool(readonly_report.get("checked")),
                **({"mutated_steps": list(readonly_report["mutated_steps"])} if readonly_report.get("mutated_steps") else {}),
                **({"mutated_envs": list(readonly_report["mutated_envs"])} if readonly_report.get("mutated_envs") else {}),
            }
            if readonly_report
            else {}
        ),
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
    compact_session: bool = False,
    allow_tools: bool = True,
    readonly_dossier=None,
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
    dirty_envs: set[str] = set()

    def call_tool(tc) -> str:
        before_sha = None
        env_name = None
        if readonly_dossier is not None:
            try:
                env_name = gen.tool_manager.resolve_server(tc.name)
                if env_name not in dirty_envs:
                    if env_name in clients:
                        before_sha = sha256_json(gen.tool_manager.get_config(clients[env_name]))
                    elif env_name in init_state:
                        before_sha = sha256_json(init_state[env_name])
            except Exception:
                env_name = None
        result = _call_public_tool(
            gen.tool_manager, clients, init_state, active_envs, f"{context.id}-{sub_id}", tc.name, tc.arguments,
        )
        if readonly_dossier is not None and env_name is not None and env_name not in dirty_envs and env_name in clients and before_sha is not None:
            try:
                after_sha = sha256_json(gen.tool_manager.get_config(clients[env_name]))
                state_changed = after_sha != before_sha
                if state_changed:
                    dirty_envs.add(env_name)
                readonly_dossier.record_if_readonly(tc.name, tc.arguments, result, state_changed=state_changed)
            except Exception:
                pass
        return _fused_result(repeat_counts, fuse_limit, tc.name, tc.arguments, result)

    shown_len = gen.config.max_tool_result_chars

    async def fit_context(pending) -> None:
        if compact_session and interaction_step >= 4 and interaction_step % 4 == 0:
            from .compaction import compact_session_tool_outputs
            compacted = await compact_session_tool_outputs(
                session, keep_recent_outputs=12, min_chars=8000, trigger_total_chars=120000,
            )
            if compacted:
                gen.logger.logger.info("🗜️ %s: structured-compacted %d earlier tool outputs", sub_id, compacted)
        if not gen.config.max_history_chars:
            return
        shrunk = await bound_history(session, gen.template.tool_parser, pending, gen.config.max_history_chars)
        if shrunk:
            gen.logger.logger.info("✂️ %s: shortened %d earlier items to fit the context", sub_id, shrunk)

    # Start the tool agentic loop
    try:
        while interaction_step < gen.config.max_interaction_steps:
            await fit_context(prompt)
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context,
                max_turns=gen.config.max_sdk_turns if allow_tools else 1,
                tool_schemas=getattr(context, "assistant_tools", []) if allow_tools else [],
                call_tool=call_tool if allow_tools else None,
                shown_result=lambda result: shown_tool_result(result, shown_len),
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            if not allow_tools:
                # Do not dispatch even a textual tool call from a non-native model.
                reply = output.final_output or ""
                trajectory.append({"role": "assistant", "content": reply,
                                   "reasoning_content": reasoning_content})
                parser = gen.template.tool_parser
                termination_reason = ("assistant_final" if reply.strip() and not parser.extract_tool_calls(reply)
                                      and not parser.is_tool_call_attempt(reply) else "max_step")
                break
            prompt, reason = gen._handle_agent_output(
                trajectory, output if getattr(getattr(gen, "template", None), "native_tool_calls", False) else output.final_output,
                reasoning_content, call_tool, shown_result=lambda result: shown_tool_result(result, shown_len),
            )
            interaction_step += 1
            if prompt is None:
                termination_reason = reason
                break
            left = gen.config.max_interaction_steps - interaction_step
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
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
                )
                termination_reason = "repeated_failure"
                break
        else:
            await fit_context(prompt)
            await gen._finalize(
                trajectory, agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
            )
            reply = trajectory[-1].get("content") or ""
            parser = gen.template.tool_parser
            # Finalization cannot execute calls; discarded calls are not a user reply.
            termination_reason = (
                "assistant_final" if reply.strip()
                and not parser.extract_tool_calls(reply)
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
        gen.logger.flush_run(context.id, sub_id)

    return trajectory, final_state, termination_reason, output_json


def _render_backward_records(
    evidence: dict, initial_state: dict, final_state: dict, *, max_chars: int = 6000,
) -> str:
    """Compact full post-execution records for changed/added entries plus resolved opening sources."""
    from src.gen.grade_gen.bindings import resolved_binding_sources
    from src.gen.grade_gen.helpers import _gg_added, _gg_records, _gg_touched

    changed: dict[str, dict[str, dict[str, object]]] = {}
    touched = _gg_touched(initial_state, final_state)
    added = _gg_added(initial_state, final_state)
    all_envs = sorted(set(touched) | set(added))
    for env in all_envs:
        records = _gg_records((final_state or {}).get(env))
        collections = sorted(set(touched.get(env, {})) | set(added.get(env, {})))
        for coll in collections:
            keys = sorted(set((touched.get(env, {}).get(coll) or {})) | set(added.get(env, {}).get(coll) or ()))
            coll_records = records.get(coll, {})
            for key in keys[:20]:
                if key in coll_records:
                    changed.setdefault(env, {}).setdefault(coll, {})[key] = coll_records[key]
                else:
                    changed.setdefault(env, {}).setdefault(coll, {})[key] = "<removed>"

    sources = {}
    if initial_state and any(isinstance(entry, dict) and "binding" in entry for entry in (evidence or {}).values()):
        try:
            sources = resolved_binding_sources(evidence, initial_state)
        except Exception:
            sources = {}

    sections = []
    if changed:
        raw_changed = json.dumps(changed, ensure_ascii=False, separators=(",", ":"))
        if len(raw_changed) > max_chars:
            raw_changed = raw_changed[:max_chars] + f"...[truncated {len(raw_changed) - max_chars} chars]"
        sections.append("# Changed & Referenced Full Records (final_state)\n" + raw_changed)
    if sources:
        raw_sources = json.dumps(sources, ensure_ascii=False, separators=(",", ":"))
        source_cap = max(1500, max_chars // 2)
        if len(raw_sources) > source_cap:
            raw_sources = raw_sources[:source_cap] + f"...[truncated {len(raw_sources) - source_cap} chars]"
        sections.append("# Resolved Opening Sources (initial_state)\n" + raw_sources)
    return "\n\n".join(sections)


def _deterministic_unchanged_verdicts(
    evidence: dict, initial_state: dict, final_state: dict,
) -> Dict[str, bool]:
    """Deterministically evaluate checks whose binding consists solely of `unchanged` assertions."""
    from src.gen.grade_gen.helpers import _gg_preserved

    if not initial_state or not final_state:
        return {}
    verdicts: Dict[str, bool] = {}
    for check_id, entry in (evidence or {}).items():
        if not isinstance(entry, dict):
            continue
        binding = entry.get("binding") or {}
        assertions = binding.get("assertions") or []
        if (
            not assertions
            or binding.get("any_of")
            or binding.get("answer_facts")
            or any(a.get("op") != "unchanged" for a in assertions)
        ):
            continue
        try:
            verdicts[check_id] = all(
                bool(_gg_preserved(a, initial_state, final_state)[0]) for a in assertions
            )
        except Exception:
            continue
    return verdicts


@retry("backward_judge_agent", fresh_session=True)
async def judge_backward(
    gen, context: QueryGenContext, *, sub_id: str, task: Task, attempt: Attempt,
    effort_override: Optional[str] = None, adjudication_note: str = "",
) -> None:
    """Judge one explicit attempt against the frozen task contract."""
    opening_state = getattr(getattr(context, "current_turn", None), "init_state", None) or {}
    det_verdicts = _deterministic_unchanged_verdicts(
        task.construction.get("evidence") or {}, opening_state, attempt.final_state or {},
    )
    all_check_ids = [check.id for check in task.spec.checks]

    # Prepare
    agent = gen.backward_judge_agent
    if effort_override is not None:
        settings = gen._load_model_setting(
            effort=effort_override, max_tokens=gen.config.max_tokens,
            provider=gen.config.model_alias("backward_judge"),
        )
        # Serving caps can silently lower the requested effort. Such a verdict
        # must not be counted as independent high-effort adjudication.
        if adjudication_note and effort_override == "high":
            body = getattr(settings, "extra_body", None) or {}
            effective = getattr(getattr(settings, "reasoning", None), "effort", None)
            if (effective in ("none", "low", "medium") or body.get("reasoning_effort") in ("none", "low", "medium")
                    or body.get("enable_thinking") is False):
                raise ValueError("BackwardJudge settings cannot provide high-effort adjudication.")
        agent = agent.clone(model_settings=settings)
    session = gen.context_manager.get_session(id=context.id, sub_id=sub_id)
    init_state = deepcopy(attempt.final_state)
    prompt = gen.context_manager.get_prompt(id=context.id, sub_id=sub_id)
    if prompt is None:
        scenario = context.current_scenario
        normalized_trajectory = normalize_trajectory(attempt.trajectory)
        final_reply = final_reply_text(normalized_trajectory)
        phase_index = next(
            (
                index
                for index, phase in enumerate(scenario.phases)
                if phase.id in task.covered
            ),
            0,
        )
        from src.gen.lifecycle.runtime import render_materialized_boundary
        prompt = JUDGE_AGENT_USER_PROMPT.format(
            clock=context.current_time or "unspecified",
            history=render_evidence_history(gen, context.turns),
            query=task.query,
            phase_event=scenario.phases[phase_index].event.description,
            boundary=render_materialized_boundary(context, scenario.phases[phase_index].id),
            future_events=", ".join(
                f"{phase.event.scheduled_at}: {phase.event.description}"
                for phase in scenario.phases[phase_index + 1:]
            ) or "None",
            spec=render_checks(task.spec, mistakes=False),
            evidence=json.dumps(task.construction.get("evidence") or {}, ensure_ascii=False, indent=2),
            trajectory=json.dumps(normalized_trajectory, ensure_ascii=False, indent=2),
            final_reply=final_reply or "(missing)",
            verification_contract=CHECK_RESULTS_PROMPT
            + f"The check_results keys are exactly: {json.dumps(all_check_ids)}\n",
        )
        prompt += (
            "\n# Executed state changes\n" + attempt.state_diff
            + "\nFor state and preservation checks, a claim in the final reply is not proof of a state change. "
              "Judge each check against its entire frozen scope and relationships, even when another check also fails.\n"
        )
        if det_verdicts:
            prompt += (
                "\n# Host-Verified Preservation Checks (exact initial vs final state)\n"
                + json.dumps(det_verdicts, ensure_ascii=False, sort_keys=True)
                + "\nNo read-only tool calls are needed to re-verify these exact unchanged checks.\n"
            )
        if records_block := _render_backward_records(
            task.construction.get("evidence") or {}, opening_state, attempt.final_state or {},
        ):
            prompt += "\n" + records_block + "\n"
        if adjudication_note:
            prompt += "\n" + adjudication_note.strip() + "\n"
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

    # Start the tool agentic loop
    try:
        while judge_step < gen.config.max_interaction_steps:
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_sdk_turns,
                tool_schemas=getattr(context, "assistant_tools", []), call_tool=call_tool,
                shown_result=lambda result: shown_tool_result(result, gen.config.max_tool_result_chars),
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(
                trajectory, output if getattr(getattr(gen, "template", None), "native_tool_calls", False) else output.final_output,
                reasoning_content, call_tool,
                shown_result=lambda result: shown_tool_result(result, gen.config.max_tool_result_chars),
            )
            judge_step += 1
            if prompt is None:
                if ("decision" not in output_json) or ("evidence" not in output_json):
                    termination_reason = "missing_verdict"
                    prompt = (
                        "Your final output must include separate top-level XML tags <evidence>...</evidence> "
                        "and <decision>...</decision> (close </evidence> BEFORE opening <check_results> or <decision>; "
                        "do not nest tags inside <evidence>)."
                    )
                    continue
                termination_reason = reason
                decision, evidence = _parse_judge_verdict(output_json)
                break
        else:
            output_json = await gen._finalize(
                trajectory, agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_sdk_turns, aggregate=True,
            )
            if ("decision" in output_json) and ("evidence" in output_json):
                termination_reason = "max_step"
                decision, evidence = _parse_judge_verdict(output_json)
            else:
                termination_reason = "missing_verdict"
    finally:
        mutated = [env for env, client_id in client_ids.items() if gen.tool_manager.close_client(client_id) != baselines.get(env)]
        gen.logger.flush_run(context.id, sub_id)

        attempt.judge.trajectory = trajectory
        attempt.judge.decision = decision if decision is not None else False
        attempt.judge.evidence = evidence
        attempt.judge.termination_reason = termination_reason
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
    attempt.judge.check_results = validate_check_results(
        last_payload(output_json.get("check_results")), task.spec, decision,
    )
    attempt.judge.request_satisfied, attempt.judge.request_gap = _parse_request_verdict(
        output_json, task.query, decision,
    )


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
    from_verified = [
        step["id"] for step in (task.construction.get("tool_calls") or [])
        if isinstance(step, dict) and '"$from"' in json.dumps(step.get("arguments") or {})
    ]
    from_note = (
        f"\n\n# Host-Verified $from References\n"
        f"Static plan derivability already verified all `$from` references on calls {from_verified}; "
        f"focus on non-`$from` literal arguments and business-rule derivations."
        if from_verified else ""
    )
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
        ) + from_note,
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


def require_reference_delivery(evidence: dict, trajectory: list) -> None:
    """Raise when an executed reference reply omits answer facts its bindings froze."""
    from src.rewards.answer_delivery import contract_from_bindings, diagnose_delivery_missing, evaluate_delivery

    contract = contract_from_bindings({
        check_id: entry["binding"] for check_id, entry in evidence.items() if "binding" in entry
    })
    if not contract:
        return
    reply = final_reply_text(normalize_trajectory(trajectory), None)
    delivery = evaluate_delivery(contract, reply)
    if not delivery["passed"]:
        diagnostics = diagnose_delivery_missing(contract, reply)
        raise ModelOutputValidationError(
            "reference_reply does not state the requested answer facts the host grades: "
            + json.dumps(diagnostics or delivery["evidence"]["missing"], ensure_ascii=False)
            + " State each expected value with its required type/format in that row's own line/scope "
              "(amounts with currency symbol/code; instants with date, time and zone), and do NOT include "
              "other same-type values in that same scope (or anywhere in reference_reply when key_field is null) "
              "— or correct answer_facts if the request does not ask for that fact."
        )


def _reuse_parent_forward(context: QueryGenContext, task: Task) -> dict | None:
    """Only a byte-identical plan/reply on the verified parent's exact execution can skip Forward."""
    repair = task.construction.get("contract_repair") or {}
    if "parent" not in repair:
        return None
    siblings = getattr(getattr(context, "current_turn", None), "tasks", ())
    parent = next((item for item in siblings if item is not task and item.candidate_index == repair["parent"]), None)
    if (parent is None or parent.validity_status != "valid" or parent.reference is None
            or task.reference is None or parent.query != task.query
            or any(parent.construction.get(key) != task.construction.get(key)
                   for key in ("tool_calls", "reference_reply"))
            or parent.reference.trajectory != task.reference.trajectory
            or parent.reference.final_state != task.reference.final_state
            or parent.reference.termination_reason != "assistant_final"
            or task.reference.termination_reason != "assistant_final"):
        return None
    return {"status": "reused", "decision": True,
            "evidence": f"Unchanged request, reply and executed plan from verified candidate {parent.candidate_index}."}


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
        require_reference_delivery(entries, task.reference.trajectory)
    except ModelOutputValidationError as exc:
        result = {"accepted": False, "route": "propose", "reason": "defect",
                  "content_status": "defect", "verification_status": "partial",
                  "feedback": [{"owner": "propose", "check_id": "binding", "evidence": str(exc)}]}
        task.construction["review"] = result
        return result
    prefix = f"{len(context.turns)}:{task.candidate_index}"

    def review_job():
        return review(gen, context, task, sub_id=f"{gen.review_agent.name}:{prefix}")

    def forward_job():
        return judge_forward(gen, context, task, sub_id=f"{gen.forward_judge_agent.name}:{prefix}")

    async def verdict(job):
        try:
            return await job
        except BaseException as exc:
            _raise_unless_unverified(exc)
            return exc

    review_result = await verdict(review_job())
    review_viable = (
        isinstance(review_result, dict)
        and review_result["accepted"] is True
    )
    forward = {"status": "skipped", "decision": None, "evidence": "Review did not pass."}
    if review_viable:
        forward = _reuse_parent_forward(context, task)
        if forward is None:
            forward = await verdict(forward_job())
    backward_error = None
    backward_ran = review_viable and isinstance(forward, dict) and forward["decision"] is True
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
    backward = {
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
            **{key: item[key] for key in ("category", "quote") if key in item},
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
    elif forward["decision"] is False:
        findings.append({
            "judge": "forward", "owner": "propose", "check_id": "tool_calls",
            "evidence": forward["evidence"],
        })
    if findings:
        noop = None # A rejected candidate needs no no-op labels.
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
        evidence_map = task.construction.get("evidence") or {}
        current_turn = getattr(context, "current_turn", None)
        exec_meta = (task.construction or {}).get("execution") or {}
        readonly_violation = readonly_mutation_violation(context, task)
        readonly_reference = (
            task.reference is not None
            and current_turn is not None
            and not readonly_violation
            and (
                (
                    exec_meta.get("readonly_checked")
                    and not exec_meta.get("mutated_steps")
                    and not exec_meta.get("mutated_envs")
                )
                or task.reference.final_state == current_turn.init_state
            )
        )

        from src.gen.grade_gen.bindings import is_readonly_delivery_subgoal
        if readonly_violation:
            findings.append({
                "judge": "noop", "owner": "design", "check_id": "task",
                "evidence": readonly_violation,
            })

        idle = sorted(
            check.id for check in task.spec.checks
            if check.kind == "subgoal" and noop[check.id]
            and not (readonly_reference and is_readonly_delivery_subgoal(evidence_map, check.id))
        )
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
        "content_status": "defect" if owners - {"infrastructure"} else "unknown" if findings else "passed",
        "verification_status": "unverified" if "infrastructure" in owners else "complete" if not findings else "partial",
        "route": route,
        "reason": "unverified" if route == "infrastructure" else "defect" if findings else "",
        "feedback": findings,
    }
    verification_errors = (review_error, backward_error, forward_error, noop)
    for error in verification_errors:
        if failure_kind := provider_failure_kind(error):
            result["failure_kind"] = failure_kind
            break
    else:
        if any(isinstance(error, ModelOutputError) for error in verification_errors):
            # Exhausted output/reasoning budgets are not provider/network outages.
            # Keep the candidate unverified; only its diagnostic category changes.
            result["failure_kind"] = "output"
    task.construction["review"] = result
    return result


def probe_outcome(probe: dict | None) -> str:
    """Classify a saved solver probe (folders before Oct 16): only a finished attempt is evidence of difficulty."""
    if not probe or "solved" not in probe:
        return "missing"
    if probe["solved"]:
        return "solved"
    return "failed" if probe.get("termination") == "assistant_final" else "inconclusive"
