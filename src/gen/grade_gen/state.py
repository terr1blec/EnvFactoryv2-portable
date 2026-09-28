"""Parsing, deterministic evaluation, and metric helpers for GradeGen."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
)
from src.gen.grade_gen.prompts import GRADE_AUDIT_TAG
from src.gen.evidence import FINAL_REPLY, final_reply_text, last_payload, normalize_trajectory
from src.utils.parser import strip_code_fences
from src.utils.tool_result import is_tool_error
from src.gen.task_contract import MAX_CHECKS, parse_task_spec, parse_tool_calls, validate_evidence

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


IMPLEMENTATION_FINDING_KINDS = {
    "compile_error",
    "contract_error",
    "evaluation_error",
    "noop_mismatch",
}

CONTRAST_PROVENANCE = {"reference", "near_miss", "alternative"}


def render_json(value: object) -> str:
    """Serialize a value for prompt display."""
    return json.dumps(value, ensure_ascii=False, indent=2)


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


def parse_audit(
    value: object,
    *,
    check_ids: Optional[List[str]] = None,
) -> dict:
    """Parse and validate a GradeAudit verdict payload."""
    tag = GRADE_AUDIT_TAG
    payload = _parse_json_object(value, f"<{tag}>")
    assert isinstance(payload.get("accepted"), bool), f"Your <{tag}>.accepted must be boolean."
    feedback = payload.get("feedback")
    assert isinstance(feedback, list), f"Your <{tag}>.feedback must be a list."

    required = {"check_id", "problem", "suggestion", "evidence"}
    for index, item in enumerate(feedback):
        assert isinstance(item, dict) and all(
            isinstance(item.get(key), str) for key in required
        ), f"Your <{tag}>.feedback[{index}] must contain string fields: " + ", ".join(sorted(required)) + "."
    feedback_ids = [item["check_id"] for item in feedback]
    assert payload["accepted"] or feedback, (
        f"Your <{tag}> must explain a rejection."
    )
    assert not (payload["accepted"] and feedback), (
        f"Your <{tag}> cannot accept with feedback."
    )
    if check_ids is not None:
        assert all(check_id in check_ids for check_id in feedback_ids), (
            f"Your <{tag}>.feedback must reference frozen check ids."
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


def render_attempts(context: "GradeGenContext") -> str:
    """Keep complete reported answers; truncate oversized tool values for display."""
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
                        "result": (
                            event.get("result") if event.get("name") == FINAL_REPLY
                            else truncate_value(event.get("result"))
                        ),
                    }
                    for event in trial.get("trajectory", [])
                ],
                "state_diff": truncate_state_diff(trial.get("state_diff", [])),
            }
        )
    return render_json(rendered)


JUDGE_EVIDENCE_LIMIT = 1200 # Longest judge rationale shown per disputed trial
GRADE_EVIDENCE_LIMIT = 1600
MISMATCH_DIFF_LIMIT = 2400


def render_mismatch_rationales(context: "GradeGenContext") -> str:
    """Show the Judge's own rationale for the calibration trials the grade function contradicts."""
    by_key = {
        trial_key(context.trials[index], index): context.trials[index]
        for index in context.calibration_indices
    }
    mismatches = {}
    for finding in context.validation_findings:
        if (
            finding.get("kind") in {"calibration_mismatch", "check_mismatch"}
            and finding.get("trial_id") in by_key
        ):
            mismatches.setdefault(finding["trial_id"], []).append(finding)
    if not mismatches:
        return "None: the grade function agrees with every calibration label."
    blocks = []
    for key, findings in mismatches.items():
        trial = by_key[key]
        judge_evidence = str(trial.get("judge_evidence") or "").strip() or "(no rationale recorded)"
        report = context.grade_reports.get(key)
        relevant_ids = {
            check_id for check_id, expected in trial.get("check_results", {}).items()
            if expected is False
        }
        for finding in findings:
            relevant_ids.update(finding.get("failed_constraints", []))
            relevant_ids.update(finding.get("failed_subgoals", []))
            if finding.get("check_id"):
                relevant_ids.add(finding["check_id"])
        grade_evidence = {
            item["id"]: item.get("evidence", {})
            for item in [*(report.constraints if report else []), *(report.subgoals if report else [])]
            if item.get("id") in relevant_ids
        }
        problems = "\n".join(dict.fromkeys(item["problem"] for item in findings))
        final_reply = final_reply_text(trial.get("trajectory", []), "(no final reply)")
        blocks.append(
            f"## {key}\n"
            f"Judge verdict: {'correct' if trial.get('judge_decision') else 'incorrect'}\n"
            f"Grade function: {problems}\n"
            f"Relevant checks: {sorted(relevant_ids)}\n"
            f"Grader evidence: {truncate_value(grade_evidence, GRADE_EVIDENCE_LIMIT)}\n"
            f"State diff: {truncate_value(trial.get('state_diff') or '', MISMATCH_DIFF_LIMIT)}\n"
            f"Judge rationale: {truncate_value(judge_evidence, JUDGE_EVIDENCE_LIMIT)}\n"
            f"Final reply (complete):\n{final_reply}"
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
            outcomes.append(cell)
        cells = [str(row_id), f"{report.reward:.2f}", "T" if report.success else "F", *outcomes]
        lines.append("| " + " | ".join(cells) + " |")

    return "\n".join(lines)


def evaluate_trials(context: "GradeGenContext", grade_fcn: GradeFCN) -> None:
    """Score noop and calibration trials, deriving deterministic findings."""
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


def separation(context: "GradeGenContext") -> Optional[float]:
    """Mean reward gap between judged-correct and judged-incorrect trials, over every scored trial."""
    labeled = [
        (bool(trial.get("judge_decision")), context.grade_reports[key].reward)
        for index, trial in enumerate(context.trials)
        if (key := trial_key(trial, index)) in context.grade_reports
    ]
    correct = [reward for passed, reward in labeled if passed]
    incorrect = [reward for passed, reward in labeled if not passed]
    if not incorrect and "noop" in context.grade_reports:
        incorrect = [context.grade_reports["noop"].reward]
    if not correct or not incorrect:
        return None
    return sum(correct) / len(correct) - sum(incorrect) / len(incorrect)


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
    actual = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}
    return [
        {
            "kind": "check_mismatch", "trial_id": key, "check_id": check_id,
            "problem": f"{check_id}: expected {expected}, grader returned {actual.get(check_id)}.",
        }
        for check_id, expected in trial.get("check_results", {}).items()
        if actual.get(check_id) is not expected
    ]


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
                "suggestion": "Repair the named check without changing the outcome contract.",
            }
            for finding in findings
        ],
    }


def validate_audit_scope(
    context: "GradeGenContext",
    review: dict,
) -> None:
    """Reject audit feedback aimed at checks outside the frozen outcome contract."""
    tag = GRADE_AUDIT_TAG
    known_checks = {check.id for check in context.spec.checks}
    for index, item in enumerate(review.get("feedback", [])):
        assert item.get("check_id") in known_checks, (
            f"Your <{tag}>.feedback[{index}].check_id must be one contract "
            "check id."
        )


def validate_contrast_unique(trial: dict, comparisons) -> None:
    """An audit flag cannot turn identical execution evidence into a held-out case."""
    if any(
        trial["trajectory"] == other["trajectory"]
        and trial.get("final_state") == other.get("final_state")
        for other in comparisons
    ):
        raise ValueError(f"{trial['id']} duplicates a development case.")


def validate_contrast_labels(trial: dict, check_ids: set[str]) -> None:
    """Shared case-local contract for generation and standalone GradeGen admission."""
    results = trial.get("check_results")
    if not isinstance(results, dict) or set(results) != check_ids:
        raise ValueError("Contrast cases require complete check_results.")
    if any(type(value) is not bool for value in results.values()):
        raise ValueError("Contrast check_results must be boolean.")
    if type(trial.get("judge_decision")) is not bool:
        raise ValueError("Contrast cases require a boolean judge_decision.")
    if all(results.values()) is not trial["judge_decision"]:
        raise ValueError("Contrast decision must equal the conjunction of check_results.")
    targets = trial.get("target_check_ids")
    if (
        not isinstance(targets, list)
        or not targets
        or any(not isinstance(target, str) for target in targets)
        or not set(targets) <= check_ids
    ):
        raise ValueError("Contrast target_check_ids must reference design checks.")
    if trial["judge_decision"] is False:
        target_set = set(targets)
        if any(results[check_id] is not False for check_id in target_set):
            raise ValueError("A negative contrast must fail every targeted check.")


def validate_context(context: "GradeGenContext") -> None:
    """Validate the task inputs and trial partition before any agent runs."""
    if context.review.get("accepted") is not True:
        raise ValueError("GradeGen requires an accepted QueryGen Review verdict")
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
            "GradeGen calibration requires a judged-correct reference trial"
        )
    if not context.spec:
        raise ValueError("Contrast qualification requires a task spec.")
    parse_task_spec(asdict(context.spec))
    context.tool_calls = parse_tool_calls(
        context.tool_calls,
        tool_names={step["tool"] for step in context.tool_calls
                    if isinstance(step, dict) and isinstance(step.get("tool"), str)},
        max_steps=len(context.tool_calls),
    )
    validate_evidence(context.evidence, context.spec, context.query, context.tool_calls)
    references = [
        context.trials[index] for index in calibration
        if context.trials[index].get("provenance") == "reference"
        and context.trials[index]["judge_decision"]
    ]
    if not references:
        raise ValueError("Task-spec grading requires a successful reference in calibration.")
    for check in context.spec.checks:
        if not any(trial.get("check_results", {}).get(check.id) is True for trial in references):
            raise ValueError(f"Reference must pass {check.id}.")
    # Reference, one targeted near-miss per check, and the two heldout cases
    if len(context.trials) > MAX_CHECKS + 3:
        raise ValueError(f"Contrast qualification stores at most {MAX_CHECKS + 3} cases.")
    check_ids = {check.id for check in context.spec.checks}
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
    heldout_negatives = [
        trial for trial in hidden
        if trial.get("provenance") in {"near_miss"}
        and trial["judge_decision"] is False
    ]
    if not heldout_negatives:
        raise ValueError("Contrast qualification requires a meaningful held-out negative.")
    # Independence is provided by the hidden execution, not a novel error taxonomy.
    # Exact duplicated evidence is still rejected below.
    for trial in hidden:
        validate_contrast_unique(trial, development)
    for trial in context.trials:
        if trial.get("provenance") not in CONTRAST_PROVENANCE:
            raise ValueError(f"Invalid contrast provenance for {trial_key(trial, 0)}.")
        if not isinstance(trial.get("label_source"), str) or not trial["label_source"].strip():
            raise ValueError("Contrast cases require label_source.")
        validate_contrast_labels(trial, check_ids)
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
