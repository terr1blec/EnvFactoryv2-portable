"""Parsing, deterministic evaluation, and metric helpers for GradeGen."""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen.grade import (
    CheckSpec,
    GradeFCN,
    GradeReport,
    GradeSpec,
    normalize_trajectory,
    validate_grade_spec,
)
from src.gen.grade_gen.prompts import GRADE_AUDIT_TAG, SPEC_DESIGN_TAG
from src.utils.parser import strip_code_fences
from src.utils.tool_result import is_tool_error

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


IMPLEMENTATION_FINDING_KINDS = {
    "compile_error",
    "contract_error",
    "evaluation_error",
    "noop_reward",
}


def render_json(value: object) -> str:
    """Serialize a value for prompt display."""
    return json.dumps(value, ensure_ascii=False, indent=2)


def last_payload(value: object) -> object:
    """Return the final payload when a tag was emitted multiple times."""
    return value[-1] if isinstance(value, list) and value else value


def trial_key(trial: dict, index: int) -> str:
    """Stable trial id, defaulting to the trial position."""
    return trial.get("id", f"attempt_{index}")


def select_calibration_trials(
    trials: List[dict],
    *,
    preferred_positive: Optional[int] = None,
) -> tuple[List[int], List[int]]:
    """Select up to two trials per judge outcome and hold out the remainder."""
    positive = [
        index for index, trial in enumerate(trials)
        if trial.get("judge_decision")
    ]
    negative = [
        index for index, trial in enumerate(trials)
        if not trial.get("judge_decision")
    ]
    if not positive or not negative:
        raise ValueError(
            "GradeGen calibration requires at least one judged-correct "
            "and one judged-incorrect trial"
        )
    if preferred_positive in positive:
        positive.remove(preferred_positive)
        positive.insert(0, preferred_positive)

    calibration = [*positive[:2], *negative[:2]]
    selected = set(calibration)
    heldout = [
        index for index in range(len(trials))
        if index not in selected
    ]
    return calibration, heldout


def select_evidence_envs(
    available_envs: List[str],
    required_envs: List[str],
    trajectories: List[list],
    builtin_envs: List[str] = (),
) -> List[str]:
    """Select task-bound environments, falling back to the available set."""
    selected = set(required_envs)
    prefixes = {
        env: f"{env.lower()}_"
        for env in [*available_envs, *builtin_envs]
    }
    for trajectory in trajectories:
        for event in trajectory:
            result = event.get("result")
            # A failed call has no state effect and must not widen the evidence scope
            if is_tool_error(result):
                continue
            name = str(event.get("name", "")).lower()
            selected.update(
                env for env, prefix in prefixes.items()
                if name.startswith(prefix)
            )
    ordered = [
        *available_envs,
        *(env for env in builtin_envs if env not in available_envs),
    ]
    scoped = [env for env in ordered if env in selected]
    return scoped or list(available_envs)


def _parse_json_object(value: object, label: str) -> dict:
    value = last_payload(value)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("<![CDATA[") and text.endswith("]]>"):
            text = text[len("<![CDATA["):-len("]]>")].strip()
        text = strip_code_fences(text)
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"Your {label} must contain valid JSON: {exc}.") from exc
    assert isinstance(value, dict), f"Your {label} must contain a JSON object."
    return value


def parse_grade_spec(value: object) -> GradeSpec:
    """Parse and validate a designed GradeSpec payload."""
    label = f"<{SPEC_DESIGN_TAG}>"
    payload = _parse_json_object(value, label)

    def parse_checks(raw: object, section: str) -> List[CheckSpec]:
        assert isinstance(raw, list), f"Your {label} {section} must be a list."
        checks = []
        for index, item in enumerate(raw):
            assert isinstance(item, dict), f"Your {label} {section}[{index}] must be an object."
            missing = {"id", "description", "tier", "evidence"} - set(item)
            assert not missing, f"Your {label} {section}[{index}] is missing {sorted(missing)}."
            checks.append(
                CheckSpec(
                    id=item["id"],
                    description=item["description"],
                    tier=item["tier"],
                    evidence=item["evidence"],
                    requires=item.get("requires", []),
                )
            )
        return checks

    spec = GradeSpec(
        constraints=parse_checks(payload.get("constraints"), "constraints"),
        subgoals=parse_checks(payload.get("subgoals"), "subgoals"),
    )
    try:
        validate_grade_spec(spec)
    except ValueError as exc:
        raise AssertionError(f"Your {label} is invalid: {exc}.") from exc
    return spec


def parse_audit(value: object, tag: str) -> dict:
    """Parse and validate an audit verdict payload."""
    payload = _parse_json_object(value, f"<{tag}>")
    assert isinstance(payload.get("accepted"), bool), f"Your <{tag}>.accepted must be boolean."
    feedback = payload.get("feedback")
    assert isinstance(feedback, list), f"Your <{tag}>.feedback must be a list."

    required = {"check_id", "problem", "suggestion"}
    if tag == GRADE_AUDIT_TAG:
        required.add("evidence")
    for index, item in enumerate(feedback):
        assert isinstance(item, dict) and all(
            isinstance(item.get(key), str) for key in required
        ), f"Your <{tag}>.feedback[{index}] must contain string fields: " + ", ".join(sorted(required)) + "."
    feedback_ids = [item["check_id"] for item in feedback]
    assert len(feedback_ids) == len(set(feedback_ids)), (
        f"Your <{tag}>.feedback must contain at most one item per check_id."
    )
    assert payload["accepted"] or feedback, (
        f"Your <{tag}> must explain a rejection."
    )
    assert not (payload["accepted"] and feedback), (
        f"Your <{tag}> cannot accept with feedback."
    )
    if tag == GRADE_AUDIT_TAG:
        review = payload.get("review")
        assert isinstance(review, list) and review, (
            f"Your <{tag}>.review must list a verdict for every GradeSpec check."
        )
        for index, item in enumerate(review):
            assert isinstance(item, dict) and isinstance(item.get("check_id"), str) \
                and item.get("status") in {"pass", "reject"} \
                and isinstance(item.get("basis"), str), (
                f"Your <{tag}>.review[{index}] must contain check_id, "
                'status "pass" or "reject", and basis strings.'
            )
        review_ids = [item["check_id"] for item in review]
        assert len(review_ids) == len(set(review_ids)), (
            f"Your <{tag}>.review must contain each check_id exactly once."
        )
        rejected = {item["check_id"] for item in review if item["status"] == "reject"}
        assert payload["accepted"] == (not rejected), (
            f"Your <{tag}>.accepted must be true exactly when every review status is pass."
        )
        assert rejected == set(feedback_ids), (
            f"Your <{tag}> rejected review items and feedback items must name the "
            "same check ids."
        )
    return payload


def balanced_consistency(pairs: List[tuple[bool, bool]]) -> Optional[float]:
    """Judge/grade agreement averaged over the judged-correct and judged-incorrect classes."""
    correct = [grade == judge for judge, grade in pairs if judge]
    incorrect = [grade == judge for judge, grade in pairs if not judge]
    parts = [sum(values) / len(values) for values in (correct, incorrect) if values]
    return sum(parts) / len(parts) if parts else None


def result_value(
    report: GradeReport, section: str, check_id: str, key: str = "passed",
) -> Optional[bool]:
    """One check's recorded value in a report, or None when unavailable."""
    return next(
        (
            bool(item[key])
            for item in getattr(report, section)
            if item.get("id") == check_id and key in item
        ),
        None,
    )


ATTEMPT_VALUE_LIMIT = 2000


def truncate_value(value: object, limit: int = ATTEMPT_VALUE_LIMIT) -> object:
    """Truncate one oversized display value; short values pass through unchanged."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return value
    return text[:limit] + f"...[truncated {len(text) - limit} chars]"


def truncate_state_diff(state_diff: object) -> object:
    """Truncate a state diff whether it arrives as one rendered string or a list of lines."""
    if isinstance(state_diff, list):
        return [truncate_value(item) for item in state_diff]
    return truncate_value(state_diff)


def render_state_diff(initial_state: dict, final_state: dict) -> str:
    """Render a deterministic per-environment state diff."""
    blocks = []
    for env in sorted(final_state):
        changes = GradeFCN.state_diff(
            initial_state.get(env, {}),
            final_state[env],
        )
        if changes:
            blocks.append(f"## {env}\n" + "\n".join(changes))
    return "\n\n".join(blocks) if blocks else "No environment state changed."


def render_attempts(context: "GradeGenContext") -> str:
    """Render the calibration attempts with oversized values truncated for display."""
    rendered = []
    for index in context.calibration_indices:
        trial = context.trials[index]
        rendered.append(
            {
                "trial_id": trial_key(trial, index),
                "trajectory": [
                    {
                        **event,
                        "arguments": truncate_value(event.get("arguments")),
                        "result": truncate_value(event.get("result")),
                    }
                    for event in trial.get("trajectory", [])
                ],
                "state_diff": truncate_state_diff(trial.get("state_diff", [])),
            }
        )
    return render_json(rendered)


def render_outcomes(context: "GradeGenContext", grade_fcn: GradeFCN) -> str:
    """Render the per-check outcome table over noop and calibration attempts."""
    check_ids = [
        *(item["id"] for item in grade_fcn.constraints),
        *(item["id"] for item in grade_fcn.subgoals),
    ]
    constraint_ids = {item["id"] for item in grade_fcn.constraints}
    headers = ["Trial", "Reward", "Success", *check_ids]
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]

    rows = [("noop", context.grade_reports["noop"])]
    rows.extend(
        (
            trial_key(context.trials[index], index),
            context.grade_reports[trial_key(context.trials[index], index)],
        )
        for index in context.calibration_indices
    )
    for row_id, report in rows:
        outcomes = []
        for check_id in check_ids:
            section = "constraints" if check_id in constraint_ids else "subgoals"
            value = result_value(report, section, check_id)
            cell = "T" if value else ("F" if value is False else "?")
            # A dependency-zeroed subgoal shows T→F: predicate passed, counted as failed
            if value and section == "subgoals":
                counted = result_value(report, section, check_id, key="counted")
                if counted is False:
                    cell = "T→F"
            outcomes.append(cell)
        cells = [str(row_id), f"{report.reward:.2f}", "T" if report.success else "F", *outcomes]
        lines.append("| " + " | ".join(cells) + " |")

    return "\n".join(lines)


def evaluate_trials(context: "GradeGenContext", grade_fcn: GradeFCN) -> None:
    """Score noop and calibration trials, deriving deterministic findings and metrics."""
    context.grade_reports = {
        "noop": grade_fcn.evaluate([], context.initial_state, context.initial_state)
    }
    for index in context.calibration_indices:
        trial = context.trials[index]
        context.grade_reports[trial_key(trial, index)] = grade_fcn.evaluate(
            trial.get("trajectory", []), context.initial_state, trial.get("final_state", {})
        )

    # Deterministic defects: crashes, noop reward, and checks no positive trial passes
    findings = []
    noop = context.grade_reports["noop"]
    if noop.error:
        findings.append({"kind": "evaluation_error", "trial_id": "noop", "problem": noop.error})
    noop_passes = [item["id"] for item in noop.subgoals if item.get("passed")]
    if noop.reward > 0 or noop_passes:
        findings.append(
            {
                "kind": "noop_reward",
                "trial_id": "noop",
                "check_ids": noop_passes,
                "problem": "The untouched initial state earns subgoal credit.",
            }
        )
    for index in context.calibration_indices:
        key = trial_key(context.trials[index], index)
        if context.grade_reports[key].error:
            findings.append(
                {"kind": "evaluation_error", "trial_id": key, "problem": context.grade_reports[key].error}
            )

    # Calibration label conflicts: repairable only when the audit names a code defect
    pairs = [
        (
            bool(context.trials[index].get("judge_decision")),
            context.grade_reports[trial_key(context.trials[index], index)].success,
        )
        for index in context.calibration_indices
    ]
    context.consistency = None
    for index, (judge, success) in zip(context.calibration_indices, pairs):
        if judge != success:
            trial = context.trials[index]
            report = context.grade_reports[trial_key(trial, index)]
            findings.append(
                {
                    "kind": "calibration_mismatch",
                    "trial_id": trial_key(trial, index),
                    "problem": (
                        f"Judge expected success={judge}, but the grade function "
                        f"returned success={success}."
                    ),
                    "failed_constraints": report.failed_constraint_ids,
                    "failed_subgoals": report.failed_subgoal_ids,
                }
            )
    context.validation_findings = findings

    correct_rewards = [
        context.grade_reports[trial_key(context.trials[index], index)].reward
        for index in context.calibration_indices
        if context.trials[index].get("judge_decision")
    ]
    incorrect_rewards = [
        context.grade_reports[trial_key(context.trials[index], index)].reward
        for index in context.calibration_indices
        if not context.trials[index].get("judge_decision")
    ]
    context.separation = (
        sum(correct_rewards) / len(correct_rewards) - sum(incorrect_rewards) / len(incorrect_rewards)
        if correct_rewards and incorrect_rewards
        else math.nan
    )


def evaluate_heldout(context: "GradeGenContext", grade_fcn: GradeFCN) -> List[dict]:
    """Score hidden trials once and reject every judge/grade mismatch."""
    findings = []
    for index in context.heldout_indices:
        trial = context.trials[index]
        key = trial_key(trial, index)
        report = grade_fcn.evaluate(
            trial.get("trajectory", []), context.initial_state, trial.get("final_state", {})
        )
        context.grade_reports[key] = report
        if report.error:
            findings.append({"trial_id": key, "problem": report.error})
        elif report.success != bool(trial.get("judge_decision")):
            findings.append({
                "trial_id": key,
                "problem": (
                    "Heldout Judge and grade decisions disagree: "
                    f"judge={bool(trial.get('judge_decision'))}, grade={report.success}."
                ),
            })

    all_pairs = [
        (bool(trial.get("judge_decision")), context.grade_reports[trial_key(trial, index)].success)
        for index, trial in enumerate(context.trials)
    ]
    context.consistency = balanced_consistency(all_pairs)
    return findings


def implementation_feedback(findings: List[dict]) -> dict:
    """Convert deterministic code findings into implementation repair feedback."""
    return {
        "accepted": False,
        "feedback": [
            {
                "check_id": finding.get("check_id", ""),
                "problem": finding["problem"],
                "evidence": render_json(
                    {
                        key: value
                        for key, value in finding.items()
                        if key not in {"kind", "problem"}
                    }
                ),
                "suggestion": "Repair the named check without changing GradeSpec.",
            }
            for finding in findings
        ],
    }


def validate_audit_scope(context: "GradeGenContext", review: dict) -> None:
    """Reject audit feedback aimed at checks outside the frozen GradeSpec."""
    known_checks = {
        check.id
        for check in [
            *context.grade_spec.constraints,
            *context.grade_spec.subgoals,
        ]
    }
    for index, item in enumerate(review.get("feedback", [])):
        assert item.get("check_id") in known_checks, (
            f"Your <{GRADE_AUDIT_TAG}>.feedback[{index}].check_id must be one GradeSpec "
            "check id."
        )
    reviewed = {item.get("check_id") for item in review.get("review", [])}
    assert reviewed == known_checks, (
        f"Your <{GRADE_AUDIT_TAG}>.review must cover every GradeSpec check id exactly once."
    )


def validate_context(context: "GradeGenContext") -> None:
    """Validate the task inputs and trial partition before any agent runs."""
    if not context.query.strip():
        raise ValueError("GradeGen requires a non-empty query")
    if not context.trials:
        raise ValueError("GradeGen requires at least one trial")
    for trial in context.trials:
        trial["trajectory"] = normalize_trajectory(trial.get("trajectory", []))
    trial_ids = [trial_key(trial, index) for index, trial in enumerate(context.trials)]
    if len(trial_ids) != len(set(trial_ids)):
        raise ValueError("GradeGen trial ids must be unique")
    indices = set(range(len(context.trials)))
    calibration = set(context.calibration_indices)
    heldout = set(context.heldout_indices)
    if not calibration <= indices or not heldout <= indices:
        raise ValueError("GradeGen trial indices are out of range")
    if calibration & heldout:
        raise ValueError("Calibration and heldout trials must be disjoint")
    if not calibration:
        context.calibration_indices = sorted(indices - heldout)
        calibration = set(context.calibration_indices)
    if not calibration:
        raise ValueError("GradeGen requires at least one calibration trial")
    if calibration | heldout != indices:
        raise ValueError("Calibration and heldout indices must cover every trial")
    outcomes = {
        bool(context.trials[index].get("judge_decision"))
        for index in calibration
    }
    if outcomes != {False, True}:
        raise ValueError(
            "GradeGen calibration requires at least one judged-correct "
            "and one judged-incorrect trial"
        )
