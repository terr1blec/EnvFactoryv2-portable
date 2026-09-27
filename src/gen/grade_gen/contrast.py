"""Build and repair the bounded contrast case packet."""
from __future__ import annotations

import json
from copy import deepcopy
from typing import TYPE_CHECKING, List, Sequence

from src.gen.evidence import final_reply_text
from src.gen.grade_gen.state import validate_contrast_labels, validate_contrast_unique
from src.gen.grade_gen.prompts import CONTRAST_AGENT_PROMPT, CONTRAST_USER_PROMPT
from src.utils.parser import truncate
from src.gen.query_gen.query import Task, Attempt, render_turns
from src.gen.task_contract import render_task_spec
from src.gen.query_gen import execute

from . import evidence

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


def _case_brief(case: dict) -> dict:
    trajectory = case.get("trajectory", [])
    return {
        "tool_sequence": [event.get("name") for event in trajectory if isinstance(event, dict)],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
        "final_reply": truncate(str(final_reply_text(trajectory)), 1200),
    }


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       contrast_against=(), repair_attempt=0, repair_feedback="") -> Attempt:
    """Run a GradeGen case through the shared disposable public-tool executor."""
    agent = gen.grade_gen.contrast_agent.clone(instructions=(
        gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
        + f"\n\nCurrent time: {context.current_time or 'unspecified'}"
    ))
    prompt = CONTRAST_USER_PROMPT.format(
        query=task.query, case_kind=provenance, instruction=instruction,
        spec=render_task_spec(task.spec),
    )
    prompt = (
        "# Committed Conversation\n"
        + render_turns(context.turns)
        + "\n\n"
        + prompt
    )
    if repair_feedback:
        prompt += (
            "\n# Previous qualification failure\n" + repair_feedback + "\n"
            "Start again from the frozen opening. Choose a different reachable execution that "
            "satisfies the exact target labels; do not repeat or repair the intended failure.\n"
        )
    if contrast_against:
        prompt += "\n# Development comparison behaviors\n" + json.dumps(
            [_case_brief(case) for case in contrast_against], ensure_ascii=False, indent=2,
        )
    sub_id = f"{agent.name}:{len(context.turns)}:{task.candidate_index}:case:{case_id}"
    if repair_attempt:
        sub_id += f":repair{repair_attempt}"
    trajectory, final_state, reason, _ = await execute.run_public_tool_loop(
        gen, context, agent, prompt, sub_id=sub_id, shown=task.query,
    )
    return execute.make_attempt((trajectory, final_state, reason), context.current_turn.init_state)


async def execute_contrast_case(
    gen,
    context: QueryGenContext,
    task: Task,
    *,
    case_id: str,
    provenance: str,
    instruction: str,
    target_check_ids: List[str],
    contrast_against: Sequence[dict] = (),
    repair_attempt: int = 0,
    repair_feedback: str = "",
) -> dict:
    """Execute, replay, and independently judge one grader-qualification case."""
    prefix = f"{len(context.turns)}:{task.candidate_index}:case:{case_id}"
    if repair_attempt:
        prefix += f":repair{repair_attempt}"
    # Share the interactive executor; keep case repair policy in this stage.
    attempt = await rollout_case(
        gen, context, task, case_id=case_id, provenance=provenance,
        instruction=instruction, contrast_against=contrast_against,
        repair_attempt=repair_attempt, repair_feedback=repair_feedback,
    )
    audited = False
    try:
        if attempt.termination_reason != "assistant_final":
            raise ValueError(f"{case_id} produced no final reply ({attempt.termination_reason}).")
        divergence = execute.replay_attempt(gen, context, attempt, prefix)
        if divergence:
            raise ValueError(f"{case_id} replay diverged: {divergence}")
        await execute.judge_backward(
            gen,
            context,
            sub_id=f"{gen.backward_judge_agent.name}:{prefix}",
            task=task,
            attempt=attempt,
        )
        if attempt.judge.termination_reason in {"error", "missing_verdict"}:
            raise ValueError(f"{case_id} has no valid Judge verdict.")
        audited = True
    except Exception as exc:
        # Same trial shape, separate from the accepted packet. Raw labels stay untouched.
        task.construction["failed_case"] = {
            **evidence.trial(
                attempt,
                case_id,
                provenance,
                label_source="contract_audit",
                target_check_ids=target_check_ids,
            ),
            "judge_decision": attempt.judge.decision if audited else None,
            "label_source": "contract_audit" if audited else "unverified",
            "error": f"{type(exc).__name__}: {exc}",
        }
        raise
    return evidence.trial(
        attempt,
        case_id,
        provenance,
        label_source="contract_audit",
        target_check_ids=target_check_ids,
    )


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the bounded contrast packet without exposing held-out payloads to GradeGen."""
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    task.construction.pop("failed_case", None)
    task.construction.pop("noop_check_results", None)
    cases = task.construction["cases"] = []
    target = next(check.id for check in task.spec.checks if check.kind == "subgoal")
    checks = {check.id: check for check in task.spec.checks}
    extra_targets = [check_id for check_id in checks if check_id != target]
    heldout_target = extra_targets[0] if extra_targets else target
    if len(extra_targets) > 3:
        raise ValueError(
            "Contrast qualification cannot cover every obligation within its eight-case cap."
        )
    (reference_case,) = evidence.positive_trials(task)
    check_ids = set(checks)
    validate_contrast_labels(reference_case, check_ids)
    if reference_case["judge_decision"] is not True:
        raise ValueError("reference must be a verified positive.")

    async def add_case(*, expected: bool, split: str, **kwargs):
        repair_feedback = ""
        for repair_attempt in range(2):
            case = None
            call_kwargs = dict(kwargs)
            if repair_attempt:
                call_kwargs.update(
                    repair_attempt=repair_attempt,
                    repair_feedback=repair_feedback,
                )
            try:
                case = await execute_contrast_case(
                    gen,
                    context,
                    task,
                    **call_kwargs,
                )
                case["split"] = split
                validate_contrast_labels(case, check_ids)
                if case["judge_decision"] is not expected:
                    raise ValueError(
                        f"{case['id']} has judge_decision={case['judge_decision']}; "
                        f"Contrast qualification requires {expected}."
                    )
                validate_contrast_unique(case, kwargs.get("contrast_against", ()))
            except Exception as exc:
                failed = task.construction.get("failed_case")
                if not isinstance(failed, dict) or failed.get("id") != kwargs["case_id"]:
                    failed = {
                        **(case or {}),
                        "id": kwargs["case_id"],
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                else:
                    failed["error"] = f"{type(exc).__name__}: {exc}"
                failed["split"] = split
                task.construction["failed_case"] = failed
                labels = failed.get("check_results")
                retryable = (
                    repair_attempt == 0
                    and isinstance(failed.get("judge_decision"), bool)
                    and isinstance(labels, dict)
                    and set(labels) == check_ids
                )
                if not retryable:
                    raise
                task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                repair_feedback = json.dumps(
                    {
                        "required_overall_decision": expected,
                        "target_check_ids": kwargs["target_check_ids"],
                        "actual_check_results": labels,
                        "judge_evidence": failed.get("judge_evidence", ""),
                        "state_diff": truncate(str(failed.get("state_diff") or ""), 3000),
                        "failure": failed["error"],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                task.construction.pop("failed_case", None)
                continue
            task.construction.pop("failed_case", None)
            if not expected:
                case["target_check_ids"] = [
                    key for key, passed in case["check_results"].items() if not passed
                ]
            cases.append(case)
            return case

    await add_case(
        expected=False, split="development",
        case_id="near_miss",
        provenance="near_miss",
        instruction=(
            "Complete every non-target goal, but make this substantive task error for "
            f"{target}: {task.spec.plausible_mistake}. The task phrase is: "
            f"{task.construction['evidence'][target]['task_description']}"
        ),
        target_check_ids=[target],
    )
    for check_id in extra_targets:
        if any(case["check_results"].get(check_id) is False for case in cases):
            continue
        await add_case(
            expected=False, split="development",
            case_id=f"near_miss_{check_id}",
            provenance="near_miss",
            instruction=(
                f"Complete every goal except {check_id}. Fail its intended outcome while "
                f"keeping the other goals correct: {checks[check_id].intent}. "
                f"The task phrase is: {task.construction['evidence'][check_id]['task_description']}"
            ),
            target_check_ids=[check_id],
        )
    await add_case(
        expected=True, split="heldout",
        case_id="heldout_alternative",
        provenance="alternative",
        instruction=(
            "Complete every obligation correctly in a fresh execution. Use a natural final reply "
            "that reports every requested value, but do not copy the wording of earlier positive "
            "cases. If the world supports only one action path, execute it independently without "
            "artificial extra work."
        ),
        target_check_ids=list(task.reference.judge.check_results),
        contrast_against=[reference_case],
    )
    await add_case(
        expected=False, split="heldout",
        case_id="heldout_negative",
        provenance="near_miss",
        instruction=(
            f"Produce an independently executed incorrect attempt that fails {heldout_target}. "
            f"The task phrase is: {task.construction['evidence'][heldout_target]['task_description']}. "
            "Use a reachable, substantive task error. It may test the same failure type as "
            "a development example; do not manufacture extra side effects to appear different. "
            "Do not copy a development trajectory. Keep other requested work correct where possible."
        ),
        target_check_ids=[heldout_target],
        contrast_against=[
            next(
                case for case in cases
                if heldout_target in case["target_check_ids"]
            )
        ],
    )

    noop = Attempt(
        trajectory=[
            {"role": "user", "content": task.query},
            {"role": "assistant", "content": "I did not perform the requested work.", "tools": []},
        ],
        final_state=deepcopy(context.current_turn.init_state),
        termination_reason="assistant_final",
    )
    await execute.judge_backward(
        gen,
        context,
        sub_id=(
            f"{gen.backward_judge_agent.name}:"
            f"{len(context.turns)}:{task.candidate_index}:case:noop"
        ),
        task=task,
        attempt=noop,
    )
    if set(noop.judge.check_results) != check_ids:
        raise ValueError("No-op audit lacks complete check-level labels.")

    task.construction["noop_check_results"] = dict(noop.judge.check_results)
