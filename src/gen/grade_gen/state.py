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
from src.gen.task_contract import parse_design_note

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


IMPLEMENTATION_FINDING_KINDS = {
    "compile_error",
    "contract_error",
    "evaluation_error",
    "noop_mismatch",
}

CONTRAST_PROVENANCE = {
    "witness", "reference", "near_miss", "alternative", "synthetic",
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
            missing = {"id", "description", "evidence"} - set(item)
            assert not missing, f"Your {label} {section}[{index}] is missing {sorted(missing)}."
            checks.append(
                CheckSpec(
                    id=item["id"],
                    description=item["description"],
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
    return payload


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


JUDGE_EVIDENCE_LIMIT = 1200 # Longest judge rationale shown per disputed trial


def render_mismatch_rationales(context: "GradeGenContext") -> str:
    """Show the Judge's own rationale for the calibration trials the grade function contradicts."""
    mismatches = [
        finding for finding in context.validation_findings
        if finding.get("kind") == "calibration_mismatch"
    ]
    if not mismatches:
        return "None: the grade function agrees with every calibration label."
    blocks = []
    by_key = {trial_key(trial, index): trial for index, trial in enumerate(context.trials)}
    for finding in mismatches:
        trial = by_key.get(finding["trial_id"], {})
        evidence = str(trial.get("judge_evidence") or "").strip() or "(no rationale recorded)"
        blocks.append(
            f"## {finding['trial_id']}\n"
            f"Judge verdict: {'correct' if trial.get('judge_decision') else 'incorrect'}\n"
            f"Grade function: {finding['problem']}\n"
            f"Failed constraints: {finding.get('failed_constraints') or 'none'}\n"
            f"Failed subgoals: {finding.get('failed_subgoals') or 'none'}\n"
            f"Judge rationale: {truncate_value(evidence, JUDGE_EVIDENCE_LIMIT)}"
        )
    return "\n\n".join(blocks)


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
    noop_results = {
        item["id"]: bool(item.get("passed"))
        for item in [*noop.constraints, *noop.subgoals]
    }
    for check_id, expected in context.noop_check_results.items():
        if noop_results.get(check_id) is not expected:
            findings.append({
                "kind": "noop_mismatch",
                "trial_id": "noop",
                "check_id": check_id,
                "problem": (
                    f"Untouched-state check {check_id} expected {expected}, "
                    f"grader returned {noop_results.get(check_id)}."
                ),
            })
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
        findings.extend(_check_mismatches(
            context.trials[index], context.grade_reports[trial_key(context.trials[index], index)],
            trial_key(context.trials[index], index),
        ))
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
    if not incorrect_rewards:
        incorrect_rewards = [noop.reward]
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
        findings.extend(_check_mismatches(trial, report, key))

    return findings


def _check_mismatches(trial: dict, report: GradeReport, key: str) -> list[dict]:
    """Per-check agreement for labels independently authored from the generated grader."""
    if (
        trial.get("provenance") == "learner"
        or not trial.get("label_source")
    ):
        return []
    actual = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}
    return [
        {
            "kind": "check_mismatch", "trial_id": key, "check_id": check_id,
            "problem": f"{check_id}: expected {expected}, grader returned {actual.get(check_id)}.",
        }
        for check_id, expected in trial.get("check_results", {}).items()
        if actual.get(check_id) is not expected
    ]


def validate_design_alignment(context: "GradeGenContext", spec: GradeSpec) -> None:
    """Translation may refine evidence, never silently drop or add an obligation."""
    if context.design_note is None:
        return
    expected = {check.id: check.kind for check in context.design_note.checks}
    actual = {
        **{check.id: "constraint" for check in spec.constraints},
        **{check.id: "subgoal" for check in spec.subgoals},
    }
    if actual != expected:
        raise ValueError("GradeSpec must preserve every design check id and kind.")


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


def validate_context(context: "GradeGenContext") -> None:
    """Validate the task inputs and trial partition before any agent runs."""
    if not context.query.strip():
        raise ValueError("GradeGen requires a non-empty query")
    if not context.trials:
        raise ValueError("GradeGen requires at least one trial")
    for trial in context.trials:
        if type(trial.get("judge_decision")) is not bool:
            raise ValueError("GradeGen trials require explicit boolean judge_decision labels.")
        trial["trajectory"] = normalize_trajectory(trial.get("trajectory", []))
    trial_ids = [trial_key(trial, index) for index, trial in enumerate(context.trials)]
    if len(trial_ids) != len(set(trial_ids)) or "noop" in trial_ids:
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
    if True not in outcomes:
        raise ValueError(
            "GradeGen calibration requires at least one judged-correct trial or witness"
        )
    if not context.design_note:
        raise ValueError("Contrast qualification requires a design note.")
    from dataclasses import asdict

    parse_design_note(asdict(context.design_note), query=context.query, state=context.initial_state)
    witnesses = [
        context.trials[index] for index in calibration
        if context.trials[index].get("provenance") == "witness"
        and context.trials[index]["judge_decision"]
    ]
    if not witnesses:
        raise ValueError("Design-note grading requires a successful witness in calibration.")
    for check in context.design_note.checks:
        if not any(trial.get("check_results", {}).get(check.id) is True for trial in witnesses):
            raise ValueError(f"Witness must pass {check.id}.")
    if len(context.trials) > 8:
        raise ValueError("Contrast qualification stores at most eight cases.")
    check_ids = {check.id for check in context.design_note.checks}
    if set(context.noop_check_results) != check_ids:
        raise ValueError("Contrast qualification requires one no-op label for every design check.")
    if any(type(value) is not bool for value in context.noop_check_results.values()):
        raise ValueError("No-op labels must be boolean.")
    identity = context.input_identity
    if (
        not isinstance(identity, dict)
        or identity.get("algorithm") != "sha256"
        or not isinstance(identity.get("digest"), str)
        or len(identity["digest"]) != 64
    ):
        raise ValueError("Contrast qualification requires a checked sha256 input identity.")

    development = [context.trials[index] for index in sorted(calibration)]
    hidden = [context.trials[index] for index in sorted(heldout)]
    required = (
        ("reference", True, development),
        ("witness", True, development),
        ("near_miss", False, development),
        ("alternative", True, hidden),
    )
    for provenance, decision, split in required:
        if not any(
            trial.get("provenance") == provenance
            and trial["judge_decision"] is decision
            for trial in split
        ):
            raise ValueError(
                f"Contrast qualification requires a {provenance} case with "
                f"decision={decision} in the "
                f"{'development' if split is development else 'heldout'} split."
            )
    if not any(
        trial.get("provenance") in {"near_miss", "synthetic"}
        and trial["judge_decision"] is False
        for trial in hidden
    ):
        raise ValueError("Contrast qualification requires a meaningful held-out negative.")

    for trial in context.trials:
        if trial.get("provenance") not in CONTRAST_PROVENANCE:
            raise ValueError(f"Invalid contrast provenance for {trial_key(trial, 0)}.")
        if not isinstance(trial.get("label_source"), str) or not trial["label_source"].strip():
            raise ValueError("Contrast cases require label_source.")
        results = trial.get("check_results")
        if not isinstance(results, dict) or set(results) != check_ids:
            raise ValueError("Contrast cases require complete check_results.")
        if any(type(value) is not bool for value in results.values()):
            raise ValueError("Contrast check_results must be boolean.")
        if all(results.values()) is not trial["judge_decision"]:
            raise ValueError("Contrast decision must equal the conjunction of check_results.")
        targets = trial.get("target_check_ids")
        if (
            not isinstance(targets, list)
            or not targets
            or not set(targets) <= check_ids
        ):
            raise ValueError("Contrast target_check_ids must reference design checks.")
        if (
            trial.get("provenance") in {"near_miss", "alternative", "synthetic"}
            and not isinstance(trial.get("derived_from"), str)
        ):
            raise ValueError("Derived contrast cases require derived_from.")
        if trial["judge_decision"] is False:
            target_set = set(targets)
            if any(results[check_id] is not False for check_id in target_set):
                raise ValueError("A negative contrast must fail every targeted check.")
            if any(
                result is not True
                for check_id, result in results.items()
                if check_id not in target_set
            ):
                raise ValueError("A focused negative must preserve unaffected checks.")
    covered_negative_checks = {
        check_id
        for trial in context.trials
        if trial["judge_decision"] is False
        for check_id in trial["target_check_ids"]
    }
    if covered_negative_checks != check_ids:
        missing = sorted(check_ids - covered_negative_checks)
        raise ValueError(
            f"Contrast qualification lacks negative coverage for checks: {missing}."
        )
