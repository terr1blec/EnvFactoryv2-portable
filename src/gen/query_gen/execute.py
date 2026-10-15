"""Execute reference plans and run the Forward and Backward Judges."""
from __future__ import annotations

import asyncio
import json
import re
from copy import copy, deepcopy
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple
from uuid import uuid4

from agents import Agent

from src.gen.task_contract import (
    render_checks,
    resolve_path,
    validate_check_results,
)
from src.gen.evidence import FINAL_REPLY, current_time_note, final_reply_text, last_payload, normalize_trajectory, render_state_diff
from src.utils.tool_result import is_tool_crash, is_tool_error
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, provider_failure_kind, retry
from src.utils.parser import truncate
from src.gen.query_gen.complexity import canonical_arguments, measure_trajectory
from src.gen.query_gen.query import Task, Attempt, render_turns
from src.gen.query_gen.prompts import (
    REFERENCE_ASSISTANT_PROMPT,
    JUDGE_AGENT_USER_PROMPT,
    BACKWARD_AUDIT_PROMPT,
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
        tool_manager.get_or_create_client(f"{env}-{prefix}", init_state[env])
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
    """Drop the oldest reasoning, then shrink results and long messages, until the request fits `budget` chars; return items changed."""
    if not budget or not isinstance(pending, str):
        return 0
    items = await session.get_items()
    excess = len(pending) + sum(_item_size(item) for item in items) - budget
    if excess <= 0:
        return 0
    opening = parser.format_tool_responses(["\0"]).split("\0")[0]
    is_result = lambda item: (
        item.get("role") == "user" and isinstance(item.get("content"), str)
        and item["content"].startswith(opening)
    )
    changed = 0
    # Past thinking goes first: DSV4 drops earlier turns' reasoning itself, and it can crowd out the results
    for index, item in enumerate(items):
        if excess <= 0:
            break
        if item.get("type") == "reasoning":
            excess -= _item_size(item)
            items[index] = None
            changed += 1
    items = [item for item in items if item is not None]
    # Results next: a repeated call recovers them, while the agent's own messages are lost
    for shrink_results in (True, False):
        for item in items:
            if excess <= 0:
                break
            before = _item_size(item)
            if shrink_results and is_result(item):
                if _ELIDED_RESULT not in item["content"]:
                    item["content"] = parser.format_tool_responses([_ELIDED_RESULT] * item["content"].count(opening))
            elif not shrink_results and item.get("role") != "user":
                _shrink_texts(item)
            saved = before - _item_size(item)
            changed += saved > 0
            excess -= saved
    if changed:
        await session.clear_session()
        await session.add_items(items)
    return changed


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
    trajectory: List[dict], final_state: Dict[str, dict], fuse_limit: int,
) -> str:
    """Re-execute a recorded public trajectory from the exact opening; return the first divergence, or ""."""
    try:
        calls = _recorded_calls(trajectory)
    except ValueError as exc:
        return f"incomplete call record: {exc}"
    clients: Dict[str, str] = {}
    repeat_counts: Dict[tuple, int] = {}
    replayed = deepcopy(init_state)
    try:
        for index, (name, arguments, recorded) in enumerate(calls):
            actual = _call_public_tool(tool_manager, clients, init_state, set(active), prefix, name, arguments)
            if _fused_result(repeat_counts, fuse_limit, name, arguments, actual) != recorded:
                return f"call {index} ({name}) returned a different result on replay."
    finally:
        for env, client_id in clients.items():
            replayed[env] = tool_manager.close_client(client_id)
    return "" if replayed == final_state else "final state differs on replay."


def _decode_tool_result(result: str):
    try:
        return json.loads(result)
    except (json.JSONDecodeError, TypeError):
        return result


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

            raw_result = _call_public_tool(
                gen.tool_manager,
                clients,
                init_state,
                active,
                prefix,
                step["tool"],
                arguments,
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
        **asdict(measure_trajectory(trajectory)),
    )


def format_trajectory(gen, trajectory: List[dict]) -> str:
    """Render a complete trajectory with truncation, collapsing identical repeated steps."""
    lines = []
    max_len = gen.config.max_tool_response_len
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
) -> Tuple[List[dict], Dict[str, dict], str, dict]:
    """Run an agent on disposable public-tool clients of the frozen opening."""
    if use_mailbox:
        gen.context_manager.remember_prompt_contract(context.id, sub_id, prompt)
        retry_prompt = gen.context_manager.get_prompt(context.id, sub_id)
        if retry_prompt is not None:
            # The session survives a retry but every run opens fresh world clients
            prompt = f"{WORLD_RESET_NOTE}\n\n{retry_prompt}"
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

    shown_len = gen.config.max_shown_tool_response_len

    async def fit_context(pending) -> None:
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
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_agent_turns,
                tool_schemas=getattr(context, "assistant_tools", []), call_tool=call_tool,
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(
                trajectory, output if getattr(getattr(gen, "template", None), "native_tool_calls", False) else output.final_output,
                reasoning_content, call_tool, shown_result=lambda result: shown_tool_result(result, shown_len),
            )
            interaction_step += 1
            if prompt is None:
                termination_reason = reason
                break
            left = gen.config.max_interaction_steps - interaction_step
            if budget_hint and isinstance(prompt, str) and left <= BUDGET_HINT_ROUNDS:
                prompt += f"\n\n[{left} tool rounds remain. When they are used up you must give your final reply, so finish exploring now.]"
            if max(repeat_counts.values(), default=0) >= 2 * fuse_limit:
                # The warnings went unheeded; force one final reply and stop the attempt
                await fit_context(prompt)
                await gen._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=gen.config.max_agent_turns, aggregate=True,
                )
                termination_reason = "repeated_failure"
                break
        else:
            await fit_context(prompt)
            await gen._finalize(
                trajectory, agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_agent_turns, aggregate=True,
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


@retry("backward_judge_agent", fresh_session=True)
async def judge_backward(
    gen, context: QueryGenContext, *, sub_id: str, task: Task, attempt: Attempt,
    route_owner: bool = False, public_audit: bool = False,
) -> None:
    """Judge one explicit attempt against the frozen task contract.

    `route_owner` asks a construction judge to name the owner of a rejected reference.
    """
    # Prepare
    agent = gen.backward_judge_agent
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
        prompt = JUDGE_AGENT_USER_PROMPT.format(
            clock=context.current_time or "unspecified",
            history=render_evidence_history(gen, context.turns),
            query=task.query,
            phase_event="Not supplied for public-outcome audit." if public_audit else scenario.phases[phase_index].event.description,
            future_events=(", ".join(
                (
                    f"{phase.event.scheduled_at}: {phase.event.description}"
                )
                for phase in scenario.phases[phase_index + 1:]
            ) or "None") if not public_audit else "Not supplied for public-outcome audit.",
            spec=render_checks(task.spec, mistakes=False),
            evidence=json.dumps(
                ({check_id: {key: value for key, value in item.items() if key in {"task_description", "basis"}}
                  for check_id, item in (task.construction.get("evidence") or {}).items()}
                 if public_audit else task.construction.get("evidence") or {}),
                ensure_ascii=False,
                indent=2,
            ),
            trajectory=json.dumps(normalized_trajectory, ensure_ascii=False, indent=2),
            final_reply=final_reply or "(missing)",
            verification_contract=(BACKWARD_AUDIT_PROMPT if route_owner else CHECK_RESULTS_PROMPT)
            + f"The check_results keys are exactly: {json.dumps([check.id for check in task.spec.checks])}\n",
        )
        prompt += (
            "\n# Executed state changes\n" + attempt.state_diff
            + "\nFor state and preservation checks, a claim in the final reply is not proof of a state change. "
              "Judge each check's own obligation; record other mistakes under their corresponding checks.\n"
        )
        if public_audit:
            prompt += (
                "\n# Public-outcome audit\nThe supplied checks and basis descriptions are hypotheses, not authority. "
                "Verify each obligation against the public request, earlier conversation, tool documentation and "
                "discoverable records. Do not require a private Design choice, an exact reference value or an "
                "unrequested workflow. If a check rejects a supported alternative, contradicts the request, or "
                "its claimed public basis cannot be verified, reject with owner=design and explain the disputed "
                "obligation. Use owner=propose only for an executed violation of an established public obligation.\n"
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

    # Start the tool agentic loop
    try:
        while judge_step < gen.config.max_interaction_steps:
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_agent_turns,
                tool_schemas=getattr(context, "assistant_tools", []), call_tool=call_tool,
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(
                trajectory, output if getattr(getattr(gen, "template", None), "native_tool_calls", False) else output.final_output,
                reasoning_content, call_tool,
                shown_result=lambda result: shown_tool_result(result, gen.config.max_shown_tool_response_len),
            )
            judge_step += 1
            if prompt is None:
                if ("decision" not in output_json) or ("evidence" not in output_json):
                    termination_reason = "missing_verdict"
                    prompt = "Your final output must include the XML tag <decision></decision> and <evidence></evidence>."
                    continue
                termination_reason = reason
                decision, evidence = _parse_judge_verdict(output_json)
                break
        else:
            output_json = await gen._finalize(
                trajectory, agent, prompt, session=session, context=context,
                sub_id=sub_id, max_turns=gen.config.max_agent_turns, aggregate=True,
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
    if route_owner:
        owner = str(last_payload(output_json.get("owner", ""))).strip().lower()
        if not decision and owner not in {"design", "propose"}:
            raise ModelOutputValidationError(
                "A rejected reference needs <owner>design or propose</owner>."
            )
        attempt.judge.owner = owner if not decision else ""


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


def _error_owner(exc: BaseException) -> str:
    """A provider outage leaves the turn unverified; an exhausted judge contract only costs this candidate."""
    return "infrastructure" if provider_failure_kind(exc) else "propose"


async def judge_candidate(
    gen,
    context: QueryGenContext,
    task: Task,
) -> dict:
    """Run Review and both Judges in parallel, then the no-op labelling for a candidate they pass.

    A subgoal that doing nothing already satisfies rewards no work: it becomes a preservation constraint,
    or, when no other subgoal is left, the design is routed back to Design.
    """
    from .review import review

    assert task.reference is not None and task.spec is not None
    prefix = f"{len(context.turns)}:{task.candidate_index}"
    review_job = review(
        gen,
        context,
        task,
        sub_id=f"{gen.review_agent.name}:{prefix}",
    )
    backward_job = judge_backward(
        gen,
        context,
        sub_id=f"{gen.backward_judge_agent.name}:{prefix}",
        task=task,
        attempt=task.reference,
        route_owner=True,
    )
    forward_job = judge_forward(
        gen,
        context,
        task,
        sub_id=f"{gen.forward_judge_agent.name}:{prefix}",
    )
    review_result, backward_error, forward = await asyncio.gather(
        review_job,
        backward_job,
        forward_job,
        return_exceptions=True,
    )
    for result in (review_result, backward_error, forward):
        _raise_unless_unverified(result)

    review_error = review_result if isinstance(review_result, Exception) else None
    if review_error is not None:
        review_result = {
            "accepted": False,
            "feedback": [{
                "check_id": "tool_calls",
                "problem": f"Review agent error: {review_error}",
                "suggestion": "Repair the proposal or report the infrastructure failure.",
            }],
        }
    backward = {
        "decision": task.reference.judge.decision,
        "evidence": task.reference.judge.evidence,
        "check_results": dict(task.reference.judge.check_results),
        "owner": task.reference.judge.owner,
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
            "judge": "review", "owner": _error_owner(review_error), "check_id": "",
            "evidence": f"{type(review_error).__name__}: {review_error}",
        })
    elif not review_result["accepted"]:
        findings.extend({
            "judge": "review", "owner": item["owner"],
            "check_id": item["check_id"],
            "evidence": item["problem"], "suggestion": item["suggestion"],
            **({"lever": item["lever"]} if "lever" in item else {}),
        } for item in review_result["feedback"])
    if isinstance(backward_error, Exception):
        findings.append({
            "judge": "backward", "owner": _error_owner(backward_error), "check_id": "",
            "evidence": f"{type(backward_error).__name__}: {backward_error}",
        })
    elif not backward["decision"]:
        failed_checks = sorted(
            check_id
            for check_id, passed in backward["check_results"].items()
            if not passed
        )
        findings.append({
            "judge": "backward", "owner": backward["owner"],
            "check_id": ",".join(failed_checks),
            "evidence": backward["evidence"],
        })
    if forward_error is not None:
        findings.append({
            "judge": "forward", "owner": _error_owner(forward_error), "check_id": "",
            "evidence": f"{type(forward_error).__name__}: {forward_error}",
        })
    elif not forward["decision"]:
        findings.append({
            "judge": "forward", "owner": "propose", "check_id": "tool_calls",
            "evidence": forward["evidence"],
        })
    if not all("lever" in item for item in findings):
        noop = None # A rejected candidate needs no labels; only an accepted or leaks-only one reaches GradeGen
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
            "judge": "noop", "owner": _error_owner(noop), "check_id": "",
            "evidence": f"{type(noop).__name__}: {noop}",
        })
    else:
        task.construction["noop_check_results"] = noop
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
        # A leaked lever makes the task easier but not wrong: run.py accepts it once repairs run out
        "leaks_only": bool(findings) and all("lever" in item for item in findings),
        "route": route,
        "reason": "unverified" if route == "infrastructure" else "defect" if findings else "",
        "feedback": findings,
    }
    task.construction["review"] = result
    return result


PROBE_OUTCOMES = ("solved", "failed", "inconclusive", "missing")


@dataclass
class Policy:
    """The measured policy: provider key, chat template, model and sampling, loaded once per job."""
    name: str
    family: str
    template: Any
    model: Any
    settings: Any
    trials: int


def disputed_case(attempt, case_id: str, failed_checks: list) -> dict:
    """A judged pass the grader failed: an alternative path targeting the checks the grader got wrong."""
    from src.gen.grade_gen.evidence import trial
    targets = sorted(set(failed_checks) & set(attempt.judge.check_results)) or sorted(attempt.judge.check_results)
    return trial(attempt, case_id, "alternative", target_check_ids=targets)


ASSESSMENT_OUTCOMES = ("success", "confirmed_failure", "disputed", "unknown")
MIN_RESOLVED_TRIALS = 3  # A band needs this many resolved trials; an unknown trial does not void it


async def assess_task(gen, context: QueryGenContext, task: Task, policy: Policy) -> dict:
    """Measure a frozen qualified task with the policy in its own template; never change its acceptance."""
    from src.gen.grade_gen.evidence import input_identity, qualification_problem
    from src.utils.hashing import sha256_json
    from src.gen.grade_gen.grade import compile_grade_fcn

    planned = policy.trials
    assessment = {"status": "skipped", "band": "unknown", "planned": planned,
                  "resolved": 0, "successes": 0, "trials": []}
    try:
        identity = input_identity(gen, context, task)
        if (not task.solvable or task.reference.termination_reason != "assistant_final"
                or qualification_problem(task, identity)):
            assessment["reason"] = "Task/reference/qualification identity is not trusted."
            return assessment
        grader = compile_grade_fcn(task.grade_fcn, execution_timeout=10.0)
        reference = grader.evaluate(task.reference.trajectory, context.current_turn.init_state, task.reference.final_state)
        if reference.error or not reference.success:
            assessment["reason"] = reference.error or "The qualified reference no longer passes its grader."
            return assessment
        # Same runtime, gate and logger; only the chat format is the policy's.
        solver = copy(gen)
        solver.template = policy.template
        agent = gen.propose_agent.clone(
            name="SolverAgent", model=policy.model, model_settings=policy.settings,
            instructions=policy.template.build_system(REFERENCE_ASSISTANT_PROMPT, context.assistant_tools)
            + current_time_note(context.current_time),
        )
        protocol = {
            "version": 2, "policy": policy.name, "model": str(getattr(policy.model, "model", "unspecified")),
            "model_family": policy.family, "settings": asdict(policy.settings),
            "budgets": {name: getattr(gen.config, name) for name in (
                "max_interaction_steps", "max_agent_turns", "max_repeated_results",
                "max_shown_tool_response_len", "max_history_chars",
            )},
            "tools_sha256": sha256_json(context.assistant_tools),
            "implementations_sha256": (identity.get("component_hashes") or {}).get("implementations"),
        }
        assessment["protocol"] = {**protocol, "digest": sha256_json(protocol)}
        assessment["identity"] = {"input_sha256": identity["digest"],
                                  "grade_fcn_sha256": task.construction["qualification"]["grade_fcn_sha256"]}
        last = (task.construction.get("assessments") or [{}])[-1]
        if (last.get("status") == "complete" and (last.get("protocol") or {}).get("digest") == assessment["protocol"]["digest"]
                and last.get("identity") == assessment["identity"]):
            assessment["reason"] = "A complete assessment with this protocol and identity already exists."
            return assessment
    except Exception as exc:
        assessment["reason"] = f"{type(exc).__name__}: {exc}"[:500]
        return assessment

    prompt = "# Committed Conversation\n" + render_turns(context.turns) + "\n\n# User request\n" + task.query
    prefix = f"{len(context.turns)}:{task.candidate_index}:assessment:{uuid4().hex[:8]}"
    init_state = context.current_turn.init_state

    async def run_trial(index: int) -> dict:
        solver_id = f"SolverAgent:{prefix}:{index}"
        judge_id = f"{gen.backward_judge_agent.name}:{prefix}:{index}"
        trial = {"outcome": "unknown", "trace": solver_id}
        attempt = None
        try:
            # A unique session and disposable runtime ensure repeated assessments never resume a solver.
            result = await run_public_tool_loop(solver, context, agent, prompt, sub_id=solver_id,
                                                shown=task.query, raise_on_error=True)
            attempt = make_attempt(result[:3], init_state)
            trial.update(termination=attempt.termination_reason, calls=attempt.tool_calls,
                         tools=[call["name"] for step in attempt.trajectory if step.get("role") == "assistant"
                                for call in step.get("tools") or []])
            if attempt.termination_reason not in {"assistant_final", "max_step", "repeated_failure"}:
                trial["error"] = "The solver did not complete a clean protocol execution."
                return trial
            crash = next((str(event["result"]) for event in normalize_trajectory(attempt.trajectory)
                          if is_tool_crash(event.get("result", ""))), "")
            if crash:
                trial["crash"] = crash[:300]  # Kept verbatim for EnvEvo
            if error := unopenable_world(gen.tool_manager, attempt.final_state, gen._active_envs(context)):
                trial["error"] = f"Invalid resulting world: {error}"
                return trial
            report = grader.evaluate(attempt.trajectory, init_state, attempt.final_state)
            attempt.grade_score, attempt.grade_success, attempt.grade_report = report.reward, report.success, report.to_dict()
            trial.update(reward=report.reward, success=report.success,
                         failed_checks=sorted(report.failed_constraint_ids + report.failed_subgoal_ids))
            if report.error:
                trial["error"] = report.error
            elif report.success and attempt.termination_reason == "assistant_final":
                trial["outcome"] = "success"  # Graded first: a passing trial that hit a tool crash still counts
            elif crash:
                trial["error"] = f"Tool exception: {crash[:300]}"
            elif attempt.termination_reason in {"max_step", "repeated_failure"}:
                trial["outcome"] = "confirmed_failure"
                trial["evidence"] = "Clean protocol budget exhausted without a complete final response."
            else:
                await judge_backward(gen, context, sub_id=judge_id, task=task, attempt=attempt,
                                     route_owner=True, public_audit=True)
                failed = {check for check, passed in attempt.judge.check_results.items() if not passed}
                trial["outcome"] = (
                    "confirmed_failure" if not attempt.judge.decision and attempt.judge.owner == "propose"
                    and set(trial["failed_checks"]).issubset(failed) else "disputed"
                )
                trial["evidence"] = attempt.judge.evidence
                if trial["outcome"] == "disputed" and attempt.judge.decision:
                    # A judged pass the grader failed: another valid path the repaired grader must pass
                    trial["case"] = disputed_case(attempt, f"assessment_{prefix.rsplit(':', 1)[-1]}_{index}",
                                                  trial["failed_checks"])
        except Exception as exc:
            trial["error"] = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            if attempt is not None:
                gen.logger.add_log(context.id, solver_id, {"assessment_attempt": asdict(attempt)})
            gen.context_manager.close_session(context.id, solver_id)
            gen.context_manager.close_session(context.id, judge_id)
        return trial

    assessment["trials"] = list(await asyncio.gather(*(run_trial(index) for index in range(planned))))
    counts = {name: sum(trial["outcome"] == name for trial in assessment["trials"]) for name in ASSESSMENT_OUTCOMES}
    resolved = counts["success"] + counts["confirmed_failure"]
    enough = resolved >= min(MIN_RESOLVED_TRIALS, planned)
    assessment.update(counts=counts, resolved=resolved, successes=counts["success"],
                      status="complete" if enough else "incomplete")
    if enough:
        assessment["band"] = "easy" if counts["success"] / resolved >= .75 else "mixed" if counts["success"] else "very_hard"
    gen.logger.logger.info("🧪 Qualified assessment | %s | %d/%d solved | %d unresolved",
                           assessment["band"], counts["success"], resolved, planned - resolved)
    return assessment


def probe_outcome(probe: dict | None) -> str:
    """Classify a probe: only a finished attempt is evidence of difficulty."""
    if not probe or "solved" not in probe:
        return "missing"
    if probe["solved"]:
        return "solved"
    return "failed" if probe.get("termination") == "assistant_final" else "inconclusive"


async def solver_probe(gen, context: QueryGenContext, task: Task) -> None:
    """Measure difficulty: one ordinary assistant attempt from the request alone, judged on every check."""
    # The solver reuses the Contrast model with its own `solver` settings
    agent = gen.contrast_agent.clone(
        name="SolverAgent", model_settings=gen.agent_model_settings("solver"),
        instructions=(
            gen.template.build_system(REFERENCE_ASSISTANT_PROMPT, context.assistant_tools)
            + current_time_note(context.current_time)
        ),
    )
    prefix = f"{len(context.turns)}:{task.candidate_index}:solver"
    prompt = "# Committed Conversation\n" + render_turns(context.turns) + "\n\n# User request\n" + task.query
    try:
        result = await run_public_tool_loop(gen, context, agent, prompt, sub_id=f"SolverAgent:{prefix}", shown=task.query)
        attempt = make_attempt(result[:3], context.current_turn.init_state)
        # The reference's exact final state passes every state check without a Judge call
        if (
            attempt.termination_reason == "assistant_final"
            and task.reference is not None
            and all(check.evidence_kind == "state" for check in task.spec.checks)
            and attempt.final_state == task.reference.final_state
        ):
            attempt.judge.decision = True
            attempt.judge.evidence = "Final state identical to the reference."
            attempt.judge.check_results = {check.id: True for check in task.spec.checks}
        else:
            await judge_backward(gen, context, sub_id=f"{gen.backward_judge_agent.name}:{prefix}", task=task, attempt=attempt)
    except Exception as exc:
        # A diagnostic: any failure, provider failures included, must not cost the accepted task
        task.construction["solver_probe"] = {"error": f"{type(exc).__name__}: {exc}"[:500]}
        return
    task.construction["solver_probe"] = {
        "solved": attempt.termination_reason == "assistant_final" and attempt.judge.decision is True,
        "termination": attempt.termination_reason,
        "failed_checks": sorted(check for check, passed in attempt.judge.check_results.items() if not passed),
        "calls": sum(1 for event in normalize_trajectory(attempt.trajectory) if event.get("name") != FINAL_REPLY),
        "evidence": (attempt.judge.evidence or "")[:1500],
    }
    gen.logger.logger.info("🧪 Solver probe | solved %s | failed %s",
                           task.construction["solver_probe"]["solved"], task.construction["solver_probe"]["failed_checks"])
