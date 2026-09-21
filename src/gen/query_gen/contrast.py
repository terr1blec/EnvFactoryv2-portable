"""Build and repair the bounded contrast case packet."""
from __future__ import annotations

import json
from copy import deepcopy
from typing import TYPE_CHECKING, List, Sequence

from src.gen.grade_gen.state import validate_contrast_labels, validate_contrast_unique
from src.utils.parser import truncate
from src.gen.query_gen.query import Task, Attempt

from . import execute, grade

if TYPE_CHECKING:
    from .run import QueryGenContext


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
    require_distinct: bool = False,
    repair_attempt: int = 0,
    repair_feedback: str = "",
) -> dict:
    """Execute, replay, and independently judge one grader-qualification case."""
    prefix = f"{len(context.turns)}:{task.evolve_step}:case:{case_id}"
    if repair_attempt:
        prefix += f":repair{repair_attempt}"
    # Share the interactive executor; keep case repair policy in this stage.
    attempt = await gen.rollout(
        context, task, mode="contrast", case_id=case_id, provenance=provenance,
        instruction=instruction, contrast_against=contrast_against,
        repair_attempt=repair_attempt, repair_feedback=repair_feedback,
    )
    audited = False
    distinct = None
    try:
        if attempt.termination_reason != "assistant_final":
            raise ValueError(f"{case_id} produced no final reply ({attempt.termination_reason}).")
        divergence = execute.replay_attempt(gen, context, attempt, prefix)
        if divergence:
            raise ValueError(f"{case_id} replay diverged: {divergence}")
        distinct = await execute.judge_attempt(gen, context,
            sub_id=f"{gen.judge_agent.name}:{prefix}",
            task=task,
            attempt=attempt,
            contrast_against=contrast_against,
        )
        if attempt.judge.termination_reason in {"error", "missing_verdict"}:
            raise ValueError(f"{case_id} has no valid Judge verdict.")
        audited = True
        if require_distinct and distinct is not True:
            raise ValueError(f"{case_id} has no independently verified behavioral distinction.")
    except Exception as exc:
        # Same trial shape, separate from the accepted packet. Raw labels stay untouched.
        task.construction["failed_case"] = {
            **grade.trial(attempt, case_id, provenance, label_source="contract_audit",
                          target_check_ids=target_check_ids),
            "judge_decision": attempt.judge.decision if audited else None,
            "label_source": "contract_audit" if audited else "unverified",
            "error": f"{type(exc).__name__}: {exc}",
        }
        if contrast_against:
            task.construction["failed_case"]["distinct"] = distinct
        raise
    trial = grade.trial(attempt,
        case_id,
        provenance,
        label_source="contract_audit",
        target_check_ids=target_check_ids,
    )
    if contrast_against:
        trial["distinct"] = distinct
    return trial


async def build_contrast_cases(gen, context: QueryGenContext, task: Task) -> None:
    """Build the bounded contrast packet without exposing held-out payloads to GradeGen."""
    task.construction["input_identity"] = grade.input_identity(gen, context, task)
    task.construction.pop("failed_case", None)
    task.construction.pop("noop_check_results", None)
    cases = task.construction["cases"] = []
    decision = task.construction["decision"]
    target = decision["check"]
    checks = {check.id: check for check in task.design_note.checks}
    extra_targets = [check_id for check_id in checks if check_id != target]
    heldout_target = extra_targets[0] if extra_targets else target
    if len(extra_targets) > 3:
        raise ValueError(
            "Contrast qualification cannot cover every obligation within its eight-case cap."
        )
    reference_case, witness_case = grade.positive_trials(gen, task)
    check_ids = set(checks)
    for positive in (reference_case, witness_case):
        validate_contrast_labels(positive, check_ids)
        if positive["judge_decision"] is not True:
            raise ValueError(f"{positive['id']} must be a verified positive.")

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
                case = await execute_contrast_case(gen, context,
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
            "Complete every non-target obligation, but deliberately choose the concrete wrong "
            f"outcome ({decision['wrong']}) instead of the correct outcome ({decision['correct']})."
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
                f"Complete every obligation except {check_id}. For that check, realize this "
                f"specific failure while keeping the target decision correct: {checks[check_id].failure}"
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
        target_check_ids=list(task.witness.judge.check_results),
        contrast_against=[
            reference_case,
            witness_case,
        ],
    )
    await add_case(
        expected=False, split="heldout",
        case_id="heldout_negative",
        provenance="near_miss",
        instruction=(
            f"Produce an independently executed incorrect attempt that fails {heldout_target}. "
            f"The check expects: {checks[heldout_target].expected} "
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
        require_distinct=False,
    )

    noop = Attempt(
        trajectory=[
            {"role": "user", "content": task.query},
            {"role": "assistant", "content": "I did not perform the requested work.", "tools": []},
        ],
        final_state=deepcopy(context.current_turn.init_state),
        termination_reason="assistant_final",
    )
    await execute.judge_attempt(gen, context,
        sub_id=f"{gen.judge_agent.name}:{len(context.turns)}:{task.evolve_step}:case:noop",
        task=task,
        attempt=noop,
    )
    if set(noop.judge.check_results) != check_ids:
        raise ValueError("No-op audit lacks complete check-level labels.")

    task.construction["noop_check_results"] = dict(noop.judge.check_results)
