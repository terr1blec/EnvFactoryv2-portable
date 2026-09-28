"""Build the bounded contrast case packet that qualifies a grader."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from typing import TYPE_CHECKING, List, Sequence

from src.gen.evidence import final_reply_text
from src.gen.grade_gen.prompts import CONTRAST_AGENT_PROMPT, CONTRAST_USER_PROMPT
from src.gen.grade_gen.state import validate_contrast_labels, validate_contrast_unique
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Task, render_turns
from src.gen.task_contract import render_task_spec
from src.utils.parser import truncate

from . import evidence

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


MAX_CASE_REPAIRS = 1 # A case whose judged labels miss its target is re-run once with that outcome


class ContrastCaseError(ValueError):
    """A case that was not admitted, carrying the trial it produced for diagnosis."""

    def __init__(self, message: str, case: dict):
        super().__init__(message)
        self.case = case


def _case_brief(case: dict) -> dict:
    trajectory = case.get("trajectory", [])
    return {
        "tool_sequence": [event.get("name") for event in trajectory if isinstance(event, dict)],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
        "final_reply": truncate(str(final_reply_text(trajectory)), 1200),
    }


async def rollout_case(gen, context, task, *, case_id, provenance, instruction,
                       contrast_against=(), repair_feedback="") -> Attempt:
    """Run one case on disposable public-tool clients; a repair continues the case's session."""
    agent = gen.grade_gen.contrast_agent.clone(instructions=(
        gen.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
        + f"\n\nCurrent time: {context.current_time or 'unspecified'}"
    ))
    if repair_feedback:
        # The session already holds the brief and the failed attempt; only the world restarts
        prompt = (
            f"{execute.WORLD_RESET_NOTE}\n\n# Previous qualification failure\n{repair_feedback}\n"
            "Choose a different reachable execution that satisfies the exact target labels; "
            "do not repeat or repair the intended failure."
        )
    else:
        prompt = (
            "# Committed Conversation\n" + render_turns(context.turns) + "\n\n"
            + CONTRAST_USER_PROMPT.format(
                query=task.query, case_kind=provenance, instruction=instruction,
                spec=render_task_spec(task.spec),
            )
        )
        if contrast_against:
            prompt += "\n# Development comparison behaviors\n" + json.dumps(
                [_case_brief(case) for case in contrast_against], ensure_ascii=False, indent=2,
            )
    sub_id = f"{agent.name}:{len(context.turns)}:{task.candidate_index}:case:{case_id}"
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
    attempt = await rollout_case(
        gen, context, task, case_id=case_id, provenance=provenance,
        instruction=instruction, contrast_against=contrast_against,
        repair_feedback=repair_feedback,
    )
    try:
        if attempt.termination_reason != "assistant_final":
            raise ValueError(f"{case_id} produced no final reply ({attempt.termination_reason}).")
        divergence = execute.replay_attempt(gen, context, attempt, prefix)
        if divergence:
            raise ValueError(f"{case_id} replay diverged: {divergence}")
        await execute.judge_backward(
            gen, context, sub_id=f"{gen.backward_judge_agent.name}:{prefix}",
            task=task, attempt=attempt,
        )
        if attempt.judge.termination_reason in {"error", "missing_verdict"}:
            raise ValueError(f"{case_id} has no valid Judge verdict.")
    except Exception as exc:
        # Without a verdict the labels are unverified, so the case cannot be repaired
        unverified = evidence.trial(
            attempt, case_id, provenance, label_source="unverified",
            target_check_ids=target_check_ids,
        )
        raise ContrastCaseError(
            f"{type(exc).__name__}: {exc}", {**unverified, "judge_decision": None},
        ) from exc
    return evidence.trial(
        attempt, case_id, provenance, label_source="contract_audit",
        target_check_ids=target_check_ids,
    )


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the contrast packet: one targeted near-miss per check, two heldout cases, no-op labels.

    A negative counts as coverage only for the check it targets, so every check is calibrated by a
    case aimed at it. Cases run concurrently on their own sessions and worlds; the heldout negative
    waits only for the development case it is contrasted with.
    """
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    for key in ("cases", "failed_case", "noop_check_results", "contrast_repairs"):
        task.construction.pop(key, None)
    checks = {check.id: check for check in task.spec.checks}
    check_ids = set(checks)
    target = next(check.id for check in task.spec.checks if check.kind == "subgoal")
    order = [target, *(check_id for check_id in checks if check_id != target)]
    heldout_target = order[1] if len(order) > 1 else target
    (reference_case,) = evidence.positive_trials(task)
    validate_contrast_labels(reference_case, check_ids)
    if reference_case["judge_decision"] is not True:
        raise ValueError("reference must be a verified positive.")

    def phrase(check_id: str) -> str:
        return task.construction["evidence"][check_id]["task_description"]

    async def add_case(*, expected: bool, split: str, case_id: str, target_check_ids: List[str],
                       **kwargs) -> dict:
        repair_feedback = ""
        for repair_attempt in range(MAX_CASE_REPAIRS + 1):
            case = None
            try:
                case = await execute_contrast_case(
                    gen, context, task, case_id=case_id, target_check_ids=target_check_ids,
                    repair_attempt=repair_attempt, repair_feedback=repair_feedback, **kwargs,
                )
                case["split"] = split
                validate_contrast_labels(case, check_ids)
                if case["judge_decision"] is not expected:
                    raise ValueError(
                        f"{case_id} has judge_decision={case['judge_decision']}; "
                        f"Contrast qualification requires {expected}."
                    )
                validate_contrast_unique(case, kwargs.get("contrast_against", ()))
                return case
            except Exception as exc:
                produced = exc.case if isinstance(exc, ContrastCaseError) else case or {}
                failed = {**produced, "id": case_id, "split": split, "error": f"{type(exc).__name__}: {exc}"}
                labels = failed.get("check_results")
                retryable = (
                    repair_attempt < MAX_CASE_REPAIRS
                    and isinstance(failed.get("judge_decision"), bool)
                    and isinstance(labels, dict) and set(labels) == check_ids
                )
                if not retryable:
                    task.construction.setdefault("failed_case", failed)
                    raise
                task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                repair_feedback = json.dumps({
                    "required_overall_decision": expected,
                    "target_check_ids": target_check_ids,
                    "actual_check_results": labels,
                    "judge_evidence": failed.get("judge_evidence", ""),
                    "state_diff": truncate(str(failed.get("state_diff") or ""), 3000),
                    "failure": failed["error"],
                }, ensure_ascii=False, indent=2)

    def near_miss(check_id: str):
        if check_id == target:
            case_id = "near_miss"
            instruction = (
                "Complete every non-target goal, but make this substantive task error for "
                f"{target}: {task.spec.plausible_mistake}. The task phrase is: {phrase(target)}"
            )
        else:
            case_id = f"near_miss_{check_id}"
            instruction = (
                f"Complete every goal except {check_id}. Fail its intended outcome while "
                f"keeping the other goals correct: {checks[check_id].intent}. "
                f"The task phrase is: {phrase(check_id)}"
            )
        return add_case(
            expected=False, split="development", case_id=case_id, provenance="near_miss",
            instruction=instruction, target_check_ids=[check_id],
        )

    async def heldout_negative(counterpart: asyncio.Task) -> dict:
        return await add_case(
            expected=False, split="heldout", case_id="heldout_negative", provenance="near_miss",
            instruction=(
                f"Produce an independently executed incorrect attempt that fails {heldout_target}. "
                f"The task phrase is: {phrase(heldout_target)}. "
                "Use a reachable, substantive task error. It may test the same failure type as "
                "a development example; do not manufacture extra side effects to appear different. "
                "Do not copy a development trajectory. Keep other requested work correct where possible."
            ),
            target_check_ids=[heldout_target],
            contrast_against=[await counterpart],
        )

    async def noop_labels() -> dict:
        noop = Attempt(
            trajectory=[
                {"role": "user", "content": task.query},
                {"role": "assistant", "content": "I did not perform the requested work.", "tools": []},
            ],
            final_state=deepcopy(context.current_turn.init_state),
            termination_reason="assistant_final",
        )
        await execute.judge_backward(
            gen, context,
            sub_id=f"{gen.backward_judge_agent.name}:{len(context.turns)}:{task.candidate_index}:case:noop",
            task=task, attempt=noop,
        )
        if set(noop.judge.check_results) != check_ids:
            raise ValueError("No-op audit lacks complete check-level labels.")
        return dict(noop.judge.check_results)

    near_misses = [asyncio.ensure_future(near_miss(check_id)) for check_id in order]
    alternative = asyncio.ensure_future(add_case(
        expected=True, split="heldout", case_id="heldout_alternative", provenance="alternative",
        instruction=(
            "Complete every obligation correctly in a fresh execution. Use a natural final reply "
            "that reports every requested value, but do not copy the wording of earlier positive "
            "cases. If the world supports only one action path, execute it independently without "
            "artificial extra work."
        ),
        target_check_ids=list(task.reference.judge.check_results),
        contrast_against=[reference_case],
    ))
    negative = asyncio.ensure_future(heldout_negative(near_misses[order.index(heldout_target)]))
    noop = asyncio.ensure_future(noop_labels())
    jobs = [*near_misses, alternative, negative]
    try:
        await asyncio.gather(*jobs, noop)
    except BaseException:
        # The first failure decides the packet; stop the rest before surfacing it
        for job in (*jobs, noop):
            job.cancel()
        await asyncio.gather(*jobs, noop, return_exceptions=True)
        raise
    finally:
        # Admitted cases stay visible for diagnosis even when the packet is incomplete
        task.construction["cases"] = [
            job.result() for job in jobs
            if job.done() and not job.cancelled() and job.exception() is None
        ]
    task.construction["noop_check_results"] = noop.result()
