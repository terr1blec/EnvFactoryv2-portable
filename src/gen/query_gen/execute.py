"""Run and audit Reference, Witness, and Contrast attempts."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

from agents import Agent

from src.gen.task_contract import render_design_note, validate_check_results
from src.gen.grade_gen.grade import normalize_trajectory
from src.gen.grade_gen.state import last_payload, render_state_diff
from src.tools.tool_manager import ToolManager
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import truncate
from src.gen.query_gen.complexity import canonical_arguments, measure_trajectory
from src.gen.query_gen.query import Task, Attempt
from src.gen.query_gen.prompts import (
    CONTRAST_USER_PROMPT,
    CONTRAST_AGENT_PROMPT,
    REFERENCE_USER_PROMPT,
    SOLVE_AGENT_PROMPT,
    JUDGE_AGENT_USER_PROMPT,
    CHECK_RESULTS_PROMPT,
    DIFFICULTY_AUDIT_PROMPT,
    WITNESS_AUDIT_PROMPT,
)

if TYPE_CHECKING:
    from .run import QueryGenContext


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


def _contrast_brief(case: dict) -> dict:
    """Keep comparison prompts focused on behavior instead of repeating whole states."""
    trajectory = case.get("trajectory", [])
    final_reply = next(
        (
            event.get("result")
            for event in reversed(trajectory)
            if event.get("name") == "final_reply"
        ),
        "",
    )
    return {
        "tool_sequence": [
            event.get("name")
            for event in trajectory
            if isinstance(event, dict)
        ],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
        "final_reply": truncate(str(final_reply or ""), 1200),
    }


def _tool_call_key(name: str, arguments, result: str) -> Tuple[str, str, str]:
    """Return a stable key for detecting an exactly repeated tool call."""
    return name, canonical_arguments(arguments), result


_JUDGE_MAX_TOKENS = 32768


def _call_public_tool(
    tool_manager: ToolManager, clients: Dict[str, str], init_state: Dict[str, dict],
    active: set, prefix: str, name: str, arguments,
) -> str:
    """Execute one ordinary solver call on this session's disposable client of the frozen opening.

    Locked and unknown tools are indistinguishable to the caller: the env boundary is a runtime
    rule, not only a schema filter. `clients` maps each opened env to its client id.
    """
    try:
        env = tool_manager.resolve_server(name)
    except KeyError:
        return f"Error calling {name}: unknown tool."
    if env not in active:
        return f"Error calling {name}: unknown tool."
    if env not in clients:
        clients[env] = f"{env}-{prefix}"
        tool_manager.get_or_create_client(clients[env], init_state[env])
    return tool_manager.call_tool(clients[env], name, arguments)


def _fused_result(repeat_counts: Dict[tuple, int], fuse_limit: int, name: str, arguments, result: str) -> str:
    """The result the model sees: raw, or the futility warning once an exact call/result repeats `fuse_limit` times."""
    key = _tool_call_key(name, arguments, result)
    count = repeat_counts[key] = repeat_counts.get(key, 0) + 1
    if count >= fuse_limit:
        return (
            f"[Repeated result] This exact {name} call has returned the same result {count} times; "
            "repeating the call cannot add new information. Change approach or report the blocker.\n"
            + truncate(result, 200)
        )
    return result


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


async def rollout(
    gen, context: QueryGenContext, task: Task, *, mode: str,
    case_id: str = "", provenance: str = "", instruction: str = "",
    contrast_against: Sequence[dict] = (), repair_attempt: int = 0,
    repair_feedback: str = "",
) -> Attempt:
    """Execute one reference, witness, or contrast; leave auditing/commit to the caller.

    The context supplies the frozen opening, active tools, and committed memory.
    Role-specific inputs and session names match the generation pipeline exactly.
    """
    prefix = f"{len(context.turns)}:{task.evolve_step}"
    agent = gen.solve_agent
    shown = None
    if mode == "reference":
        prefix += ":reference"
        prompt = REFERENCE_USER_PROMPT.format(
            query=task.query,
            decision=json.dumps(task.construction["decision"], ensure_ascii=False, indent=2),
            design_note=render_design_note(task.design_note),
        )
        shown = task.query
    elif mode == "witness":
        prefix += ":witness"
        prompt = task.query
        agent = agent.clone(model_settings=replace(agent.model_settings, temperature=0.0))
    elif mode == "contrast":
        if not case_id or not provenance or not instruction:
            raise ValueError("Contrast requires case_id, provenance, and instruction.")
        prefix += f":case:{case_id}"
        if repair_attempt:
            prefix += f":repair{repair_attempt}"
        prompt = CONTRAST_USER_PROMPT.format(
            query=task.query,
            case_kind=provenance,
            instruction=instruction,
            design_note=render_design_note(task.design_note),
        )
        if repair_feedback:
            prompt += (
                "\n# Previous qualification failure\n"
                f"{repair_feedback}\n"
                "Start again from the frozen opening. Choose a different reachable execution that "
                "satisfies the exact target labels; do not repeat or repair the intended failure.\n"
            )
        if contrast_against:
            prompt += (
                "\n# Development comparison behaviors\n"
                + json.dumps(
                    [_contrast_brief(case) for case in contrast_against],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        # Local clone: never change the ordinary witness role or a shared context prompt.
        agent = gen.solve_agent.clone(instructions=(
            gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
            + f"\n\nCurrent time: {context.current_time or 'unspecified'}"
        ))
        shown = task.query
    else:
        raise ValueError(f"Unknown rollout mode: {mode}")
    result = await run_rollout(gen, context, agent, prompt, sub_id=f"{gen.solve_agent.name}:{prefix}", shown=shown,
    )
    return make_attempt(result, context.current_turn.init_state)


async def execute_reference(gen, context: QueryGenContext, task: Task) -> None:
    """Execute the author-guided reference using the ordinary interactive solver."""
    task.reference = await gen.rollout(context, task, mode="reference")


async def audit_reference(gen, context: QueryGenContext, task: Task) -> Task:
    """Replay and judge the reference before attempting an independent witness."""
    step = task.evolve_step
    prefix = f"{len(context.turns)}:{step}:reference"
    sub_id = f"{gen.solve_agent.name}:{prefix}"
    if task.reference.termination_reason != "assistant_final":
        return gen._reject(task, "unverified", f"no final reply ({task.reference.termination_reason})")
    divergence = replay_attempt(gen, context, task.reference, sub_id)
    if divergence:
        return gen._reject(task, "unverified", f"Replay diverged: {divergence}")
    # The validity audit sees the query-only trajectory: it decides whether every fact was discoverable
    try:
        await judge_attempt(gen, context,
            sub_id=f"{gen.judge_agent.name}:{prefix}",
            task=task,
            attempt=task.reference,
            witness=True,
        )
    except Exception as exc:
        task.reference.judge.termination_reason = "error"
        return gen._reject(task, "unverified", f"Reference audit failed: {exc}")
    if task.reference.judge.validity != "valid":
        return gen._reject(task, task.reference.judge.validity, f"Reference audit: {task.reference.judge.evidence}")
    gen.logger.logger.info("🧷 Reference verified | candidate %d | %s", step, task.construction["decision"]["check"])
    return task


async def execute_witness(gen, context: QueryGenContext) -> bool:
    """Run the independent public-context witness and return whether it may be committed."""
    turn = context.current_turn
    task = turn.current_task
    prefix = f"{len(context.turns)}:{task.evolve_step}:witness"
    task.construction["solve_prompt"] = SOLVE_AGENT_PROMPT
    task.witness = await gen.rollout(context, task, mode="witness")
    try:
        if task.witness.termination_reason != "assistant_final":
            raise ValueError(f"No final reply ({task.witness.termination_reason}).")
        divergence = replay_attempt(gen, context, task.witness, prefix)
        if divergence:
            raise ValueError(f"Witness replay diverged: {divergence}")
        await judge_attempt(gen, context, sub_id=f"{gen.judge_agent.name}:{prefix}",
            attempt=task.witness, witness=True, assess_difficulty=True,
        )
    except Exception as exc:
        task.witness.judge.termination_reason = "error"
        task.validity_status = "unverified"
        task.validity_evidence = f"Witness verification failed: {exc}"
    else:
        task.validity_status = task.witness.judge.validity
        task.validity_evidence = task.witness.judge.evidence
        if gate_reason(gen, task.witness) and task.validity_status == "valid":
            task.validity_status = "unverified"
    gen.logger.logger.info(
        "Witness %s | candidate %d | %s",
        task.validity_status, task.evolve_step, task.validity_evidence,
    )
    return task.validity_status == "valid"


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


def gate_reason(gen, attempt: Attempt) -> str:
    """Why an attempt cannot be the exported gold, or empty when it can."""
    if attempt.judge.termination_reason in {"error", "missing_verdict"}:
        return "no judge verdict"
    if not attempt.judge.decision:
        return "judged incorrect"
    if attempt.termination_reason != "assistant_final":
        return f"no final reply ({attempt.termination_reason})"
    return ""


async def run_rollout(
    gen, context: QueryGenContext, agent: Agent, prompt: str, *, sub_id: str, shown: Optional[str] = None,
) -> Tuple[List[dict], Dict[str, dict], str]:
    """Run one tool agentic loop on disposable clients of the frozen opening.

    `prompt` is the model's first input; `shown` is what the trajectory records as the user's
    message when the input carries private construction context. Assistant memory from
    committed turns is carried, the locked-env boundary is enforced, and exactly repeated
    calls trip a futility fuse.
    """
    session = gen.context_manager.get_session(id=context.id, sub_id=sub_id)
    init_state = context.current_turn.init_state
    trajectory = [{"role": "user", "content": shown or prompt}]

    clients: Dict[str, str] = {}
    active_envs = set(gen._active_envs(context))
    final_state = deepcopy(init_state)
    solve_step = 0
    termination_reason = "error"

    # Carry the assistant memory
    if context.assistant_memory:
        await session.add_items(context.assistant_memory)

    gen.logger.reset_run(context.id, sub_id, agent)

    # Stop exactly repeated calls from adding noise.
    repeat_counts: Dict[Tuple[str, str, str], int] = {}
    fuse_limit = gen.config.max_repeated_results

    def call_tool(tc) -> str:
        result = _call_public_tool(
            gen.tool_manager, clients, init_state, active_envs, f"{context.id}-{sub_id}", tc.name, tc.arguments,
        )
        return _fused_result(repeat_counts, fuse_limit, tc.name, tc.arguments, result)

    # Start the tool agentic loop
    try:
        while solve_step < gen.config.max_interaction_steps:
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_agent_turns,
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
            solve_step += 1
            if prompt is None:
                termination_reason = reason
                break
            if max(repeat_counts.values(), default=0) >= 2 * fuse_limit:
                # The warnings went unheeded; force one final reply and stop the attempt
                await gen._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=gen.config.max_agent_turns, aggregate=True,
                )
                termination_reason = "repeated_failure"
                break
        else:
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
    finally:
        for env, client_id in clients.items():
            final_state[env] = gen.tool_manager.close_client(client_id)
        gen.logger.flush_run(context.id, sub_id)

    return trajectory, final_state, termination_reason


@retry("judge_agent")
async def judge_attempt(
    gen, context: QueryGenContext, *, sub_id: str,
    task: Optional[Task] = None,
    attempt: Optional[Attempt] = None,
    witness: bool = False,
    assess_difficulty: bool = False,
    contrast_against: Sequence[dict] = (),
) -> Optional[bool]:
    """Judge one explicit attempt; fresh witnesses also receive a difficulty tag."""
    # Prepare
    agent = gen.judge_agent
    session = gen.context_manager.get_session(id=context.id, sub_id=sub_id)
    task = task or context.current_turn.current_task
    if attempt is None:
        raise ValueError("Judge requires an explicit attempt.")
    init_state = deepcopy(attempt.final_state)
    prompt = gen.context_manager.get_prompt(id=context.id, sub_id=sub_id)
    if prompt is None:
        scenario = context.current_scenario
        normalized_trajectory = normalize_trajectory(attempt.trajectory)
        final_reply = next(
            (
                event.get("result")
                for event in reversed(normalized_trajectory)
                if event.get("name") == "final_reply"
            ),
            "",
        )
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
            history=gen._render_evidence_history(context.turns),
            query=task.query,
            phase_event=scenario.phases[phase_index].event.description,
            future_events=", ".join(
                (
                    f"{phase.event.scheduled_at}: {phase.event.description}"
                )
                for phase in scenario.phases[phase_index + 1:]
            ) or "None",
            design_note=render_design_note(task.design_note),
            trajectory=json.dumps(normalized_trajectory, ensure_ascii=False, indent=2),
            final_reply=final_reply or "(missing)",
            verification_contract=(
                (
                    WITNESS_AUDIT_PROMPT
                    + (DIFFICULTY_AUDIT_PROMPT if assess_difficulty else "")
                )
                if witness
                else CHECK_RESULTS_PROMPT if task.design_note else ""
            ),
            tool_calls=attempt.tool_calls,
            subgoals=len(task.design_note.checks) if task.design_note else 0,
        )
        if contrast_against:
            # Labels and private author instructions must not influence the comparison audit.
            comparison = [_contrast_brief(case) for case in contrast_against]
            prompt += (
                "\n# Development behaviors (comparison only, not candidate work)\n"
                + json.dumps(comparison, ensure_ascii=False, indent=2)
                + "\nOptionally return <distinct>true or false</distinct> to describe whether this "
                "case tests a different solution or failure boundary. This is diagnostic only; "
                "the same supported path or failure type is allowed. Judge each check from the "
                "candidate's actual work independently of the comparison."
            )
    remember_contract = getattr(gen.context_manager, "remember_prompt_contract", None)
    if remember_contract:
        remember_contract(context.id, sub_id, prompt)

    trajectory = [{"role": "user", "content": prompt}]
    client_ids = {}
    baselines = {}
    active_envs = set(gen._active_envs(context))
    judge_step = 0
    decision = None
    evidence = ""
    termination_reason = "error"
    gen.logger.reset_run(context.id, sub_id, agent)

    def call_tool(tc) -> str:
        try:
            env = gen.tool_manager.resolve_server(tc.name)
        except KeyError:
            return f"Error calling {tc.name}: unknown tool."
        if env not in active_envs:
            # The judge verifies with the same tool boundary the solver had
            return f"Error calling {tc.name}: unknown tool."
        if env not in client_ids:
            client_ids[env] = f"{env}-{context.id}-{sub_id}"
            gen.tool_manager.get_or_create_client(client_ids[env], init_state[env])
            baselines[env] = gen.tool_manager.get_config(client_ids[env])
        return gen.tool_manager.call_tool(
            client_ids[env],
            tc.name,
            tc.arguments,
        )

    # Start the tool agentic loop
    try:
        while judge_step < gen.config.max_interaction_steps:
            output = await gen._run_agent(
                agent, input=prompt, session=session, context=context, max_turns=gen.config.max_agent_turns,
            )
            output_json = await gen.log(
                id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
            )
            reasoning_content = output_json["reasoning_content"]
            prompt, reason = gen._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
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
        mutated = [env for env, client_id in client_ids.items() if gen.tool_manager.close_client(client_id) != baselines[env]]
        gen.logger.flush_run(context.id, sub_id)

        attempt.judge.trajectory = trajectory
        attempt.judge.decision = decision if decision is not None else False
        attempt.judge.evidence = evidence
        attempt.judge.termination_reason = termination_reason
    if decision is None:
        raise AssertionError(
            "JudgeAgent did not produce a valid <decision> and <evidence> verdict."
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
    if task.design_note:
        attempt.judge.check_results = validate_check_results(
            last_payload(output_json.get("check_results")), task.design_note, decision,
        )
    if witness:
        validity = str(last_payload(output_json.get("validity", ""))).strip()
        if validity not in {"valid", "defect", "unverified"}:
            raise ModelOutputValidationError(
                "Witness audit needs validity: valid, defect, or unverified."
            )
        if validity == "valid" and not decision:
            raise ModelOutputValidationError(
                "A valid witness must pass every check."
            )
        attempt.judge.validity = validity
    if assess_difficulty:
        difficulty = str(last_payload(output_json.get("difficulty", ""))).strip().lower()
        task.difficulty = difficulty if difficulty in {"easy", "medium", "high"} else ""
        if not task.difficulty:
            gen.logger.logger.warning(
                "Witness difficulty is missing or invalid; retaining the verified verdict without a rating."
            )
    if contrast_against:
        raw = last_payload(output_json.get("distinct"))
        if isinstance(raw, str):
            raw = raw.strip().lower()
        if type(raw) is bool:
            return raw
        if raw not in ("true", "false"):
            return None
        return raw == "true"
    return None
