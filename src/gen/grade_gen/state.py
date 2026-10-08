"""Parsing, deterministic evaluation, and metric helpers for GradeGen."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING, List, Optional, Set

from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
)
from src.gen.grade_gen.prompts import AUDIT_TAG
from src.gen.evidence import FINAL_REPLY, last_payload, normalize_trajectory
from src.utils.parser import json_error_context, strip_code_fences
from src.utils.tool_result import is_tool_error
from src.gen.task_contract import parse_task_spec, parse_tool_calls, validate_evidence

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


# Findings that block acceptance and go to a bounded repair; label disagreements carry expected/actual
BLOCKING_KINDS = {"evaluation_error", "check_mismatch", "noop_dispute", "noop_mismatch"}

CONTRAST_PROVENANCE = {"reference", "near_miss", "alternative"}
MAX_AUDIT_CASES = 3 # Base Audit budget per task; each check without a near-miss adds one


def development_trials(context: "GradeGenContext") -> list[dict]:
    """Visible evidence, including executed audit counterexamples; never heldout cases."""
    return [
        *({**context.trials[index], "id": trial_key(context.trials[index], index)}
          for index in context.calibration_indices),
        *context.audit_trials,
    ]


def noop_trial(context: "GradeGenContext") -> dict:
    """The untouched attempt as visible evidence, with its Judge labels."""
    return {
        "id": "noop", "final_state": context.initial_state, "state_diff": "No state changes.",
        "trajectory": [],
        "judge_decision": all(context.noop_check_results.values()),
        "check_results": context.noop_check_results, "judge_evidence": context.noop_evidence,
    }


def uncovered_checks(context: "GradeGenContext") -> list[str]:
    """Checks without an executed, Judge-labeled negative aimed at them among visible cases."""
    covered = {
        check_id
        for trial in development_trials(context)
        if trial.get("judge_decision") is False
        for check_id in trial.get("target_check_ids") or []
        if trial.get("check_results", {}).get(check_id) is False
    }
    return [check.id for check in context.spec.checks if check.id not in covered]


def audit_cases_used(context: "GradeGenContext") -> int:
    """Executed audit cases, admitted or not, count against the task's budget."""
    return len(context.audit_trials) + len(context.audit_rejections)


def unwrap_payload(value: object) -> str:
    """Last tagged payload as text, without a CDATA wrapper or code fences."""
    text = str(last_payload(value)).strip()
    if text.startswith("<![CDATA[") and text.endswith("]]>"):
        text = text[len("<![CDATA["):-len("]]>")].strip()
    return strip_code_fences(text)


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


def parse_json_object(value: object, label: str) -> dict:
    value = last_payload(value)
    if isinstance(value, str):
        text = unwrap_payload(value)
        text = text[text.find("{"):] if "{" in text else text
        try:
            # Raw newlines inside strings and trailing text after the object are harmless
            value, _ = json.JSONDecoder(strict=False).raw_decode(text)
        except json.JSONDecodeError as exc:
            raise AssertionError(
                f"Your {label} must contain valid JSON: {exc.msg} at {json_error_context(text, exc)}. "
                "Check brackets and braces there, and escape quotes inside strings."
            ) from exc
    assert isinstance(value, dict), f"Your {label} must contain a JSON object."
    return value


def parse_edits(
    value: object, *, plan: List[dict], check_ids: List[str], tools: Set[str],
) -> dict:
    """Resolve Contrast's near-miss plan edits against the reference plan."""
    payload = parse_json_object(value, "<edits>")
    by_id = {step["id"]: step for step in plan}
    edits = payload.get("near_misses")
    assert isinstance(edits, dict), "Your <edits>.near_misses must be an object keyed by check id."
    unknown = sorted(set(edits) - set(check_ids))
    assert not unknown, f"Your <edits>.near_misses names unknown checks: {unknown}."
    near_misses, rejected = {}, {}
    for check_id, edit in edits.items():
        try:
            near_misses[check_id] = _resolve_edit(edit, by_id, plan, tools)
        except ValueError as exc:
            # An unusable edit is redone once, then left to Audit
            rejected[check_id] = str(exc)
    return {"near_misses": near_misses, "rejected": rejected}


def _resolve_edit(edit: object, by_id: dict, plan: List[dict], tools: Set[str]) -> dict:
    if not isinstance(edit, dict) or not isinstance(edit.get("tool_calls"), list):
        raise ValueError("needs a tool_calls list")
    reply = edit.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        raise ValueError("needs a reply")
    calls = []
    for step in edit["tool_calls"]:
        call = deepcopy(by_id[step]) if isinstance(step, str) and step in by_id else step
        if not (
            isinstance(call, dict) and set(call) == {"id", "tool", "arguments"}
            and isinstance(call["id"], str) and isinstance(call["tool"], str) and call["tool"] in tools
        ):
            raise ValueError(f"step is neither a reference call id nor a call on a public tool: {step!r}")
        calls.append(call)
    if len({call["id"] for call in calls}) != len(calls):
        raise ValueError("repeats a call id")
    if calls == plan:
        raise ValueError("does not change the reference calls; the reply is not graded")
    return {"tool_calls": calls, "reply": reply.strip()}


def parse_audit(
    value: object, *, check_ids: List[str], remaining: int,
) -> List[dict]:
    """Parse Audit's executable challenges."""
    tag = AUDIT_TAG
    payload = parse_json_object(value, f"<{tag}>")
    challenges = payload.get("challenges", [])
    assert isinstance(challenges, list) and len(challenges) <= remaining, (
        f"Your <{tag}>.challenges must be a list of at most {remaining} cases."
    )
    for challenge in challenges:
        assert isinstance(challenge, dict) and all(
            isinstance(challenge.get(key), str) and challenge[key].strip()
            for key in ("check_id", "instruction")
        ), f"Your <{tag}>.challenges require a check_id and concrete execution instruction."
        assert challenge.get("expect") in {"fail", "pass"}, (
            f"Your <{tag}>.challenges expect must be \"fail\" or \"pass\"."
        )
        assert challenge["check_id"] in check_ids, (
            f"Your <{tag}>.challenges must reference frozen check ids."
        )
    return challenges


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
    """Tool use only, as evaluate() receives it; truncate oversized tool values for display."""
    rendered = []
    for index, trial in enumerate(development_trials(context)):
        rendered.append(
            {
                "trial_id": trial_key(trial, index),
                **{key: trial[key] for key in ("audit_instruction", "audit_expect") if key in trial},
                "judge_decision": trial.get("judge_decision"),
                "check_results": trial.get("check_results"),
                "judge_evidence": truncate_value(trial.get("judge_evidence", ""), 1200),
                **({"realized_expected_polarity": trial.get("judge_decision") == (trial["audit_expect"] == "pass")}
                   if "audit_expect" in trial else {}),
                "trajectory": [
                    {
                        **event,
                        "arguments": truncate_value(event.get("arguments")),
                        "result": truncate_value(event.get("result")),
                    }
                    for event in trial.get("trajectory", []) if event.get("name") != FINAL_REPLY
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
        trial_key(trial, index): trial
        for index, trial in enumerate(development_trials(context))
    }
    mismatches = {}
    by_key["noop"] = noop_trial(context)
    for finding in context.validation_findings:
        if (
            finding.get("kind") in {"calibration_mismatch", "check_mismatch", "noop_dispute", "noop_mismatch"}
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
        if any(item.get("regression") for item in findings):
            problems += "\nThis revision broke a previously matching result."
        blocks.append(
            f"## {key}\n"
            f"Judge verdict: {'correct' if trial.get('judge_decision') else 'incorrect'}\n"
            f"Grade function: {problems}\n"
            f"Relevant checks: {sorted(relevant_ids)}\n"
            f"Grader evidence: {truncate_value(grade_evidence, GRADE_EVIDENCE_LIMIT)}\n"
            f"State diff: {truncate_value(trial.get('state_diff') or '', MISMATCH_DIFF_LIMIT)}\n"
            f"Judge rationale: {truncate_value(judge_evidence, JUDGE_EVIDENCE_LIMIT)}"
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
            trial_key(trial, index),
            context.grade_reports[trial_key(trial, index)],
        )
        for index, trial in enumerate(development_trials(context))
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
    for index, trial in enumerate(development_trials(context)):
        context.grade_reports[trial_key(trial, index)] = grade_fcn.evaluate(
            trial.get("trajectory", []), context.initial_state, trial.get("final_state", {})
        )

    # Deterministic defects: crashes and untouched-state subgoal outcomes
    findings = []
    noop = context.grade_reports["noop"]
    if noop.error:
        findings.append({"kind": "evaluation_error", "trial_id": "noop", "problem": noop.error})
    else:
        noop_results = {
            item["id"]: bool(item.get("passed"))
            for item in [*noop.constraints, *noop.subgoals]
        }
        constraints = {check.id for check in context.spec.checks if check.kind == "constraint"}
        for check_id, expected in context.noop_check_results.items():
            if noop_results.get(check_id) is not expected:
                findings.append({
                    # Keep semantic disputes distinct from untouched-state subgoal defects.
                    "kind": "noop_dispute" if check_id in constraints else "noop_mismatch",
                    "trial_id": "noop",
                    "check_id": check_id,
                    "expected": expected, "actual": noop_results.get(check_id),
                    "problem": (
                        f"Untouched-state check {check_id} expected {expected}, "
                        f"grader returned {noop_results.get(check_id)}."
                    ),
                })
    for index, trial in enumerate(development_trials(context)):
        key = trial_key(trial, index)
        if context.grade_reports[key].error:
            findings.append(
                {"kind": "evaluation_error", "trial_id": key, "problem": context.grade_reports[key].error}
            )

    # Visible label conflicts are routed to bounded repair; they do not establish which side is right.
    for index, trial in enumerate(development_trials(context)):
        report = context.grade_reports[trial_key(trial, index)]
        if report.error:
            continue
        judge, success = trial["judge_decision"], report.success
        if judge != success:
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
            trial, report, trial_key(trial, index),
        ))
    context.validation_findings = findings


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
            findings.append({"kind": "heldout_error", "trial_id": key, "problem": report.error})
        elif report.success != bool(trial.get("judge_decision")):
            findings.append({
                "kind": "heldout_mismatch",
                "trial_id": key,
                "problem": (
                    "Heldout Judge and grade decisions disagree: "
                    f"judge={bool(trial.get('judge_decision'))}, grade={report.success}."
                ),
            })
        findings.extend(_check_mismatches(trial, report, key))

    return findings


def _check_mismatches(trial: dict, report: GradeReport, key: str) -> list[dict]:
    """Per-check agreement with the Judge: every check of a positive; a negative's targets and constraints.

    A negative is built to break its targets; its other subgoal labels judge a perturbed execution
    and are unreliable, so they are not gated (each check has its own case).
    Constraints stay gated everywhere: one failed constraint zeroes the whole reward.
    """
    if report.error:
        return []
    labels = trial.get("check_results", {})
    constraints = {item["id"] for item in report.constraints}
    if trial.get("judge_decision") is False and trial.get("target_check_ids"):
        labels = {check_id: passed for check_id, passed in labels.items()
                  if check_id in trial["target_check_ids"] or check_id in constraints}
    actual = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}
    return [
        {
            "kind": "check_mismatch", "trial_id": key, "check_id": check_id,
            "expected": expected, "actual": actual.get(check_id),
            "problem": f"{check_id}: expected {expected}, grader returned {actual.get(check_id)}.",
        }
        for check_id, expected in labels.items()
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
                        if key not in {"kind", "problem", "regression"}
                    }
                ),
                "suggestion": (
                    "Your last revision broke this previously correct result: restore it while "
                    "keeping the fix it made." if finding.get("regression") else
                    "Repair the named check without changing the outcome contract."
                ),
            }
            for finding in findings
        ],
    }


def validate_contrast_unique(trial: dict, comparisons) -> None:
    """An audit flag cannot turn identical execution evidence into a held-out case."""
    def tool_use(case: dict) -> list:
        # Graders never see the reply, so a reply-only difference is no new evidence
        return [event for event in normalize_trajectory(case["trajectory"]) if event["name"] != FINAL_REPLY]

    trajectory = tool_use(trial)
    if any(
        trajectory == tool_use(other)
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
    legacy = [check.id for check in (context.spec.checks if context.spec else []) if check.evidence_kind == "report"]
    if legacy:
        raise ValueError(f"Report checks {legacy} grade the final reply, which graders no longer read")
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
    if not context.spec:
        raise ValueError("Contrast qualification requires a task spec.")
    parse_task_spec(asdict(context.spec))
    if any(context.noop_check_results.get(check.id) for check in context.spec.checks if check.kind == "subgoal"):
        raise ValueError("The no-op satisfies a subgoal; the task contract needs revision.")
    context.tool_calls = parse_tool_calls(
        context.tool_calls,
        tool_names={step["tool"] for step in context.tool_calls
                    if isinstance(step, dict) and isinstance(step.get("tool"), str)},
        max_steps=len(context.tool_calls),
    )
    validate_evidence(context.evidence, context.spec, context.query, authoring=False)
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
    # Reference, one near-miss per check and the heldouts with their refreshes (older packets also hold
    # a paraphrase and a heldout negative)
    limit = len(context.spec.checks) + 4 + sum(str(trial.get("id", "")).endswith("_fresh") for trial in context.trials)
    if len(context.trials) > limit:
        raise ValueError(f"Contrast qualification stores at most {limit} cases.")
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
    if not any(trial.get("provenance") == "alternative" and trial["judge_decision"] for trial in hidden):
        raise ValueError(
            "Contrast qualification requires an alternative case with decision=True in the heldout split."
        )
    # Hidden execution provides independence; exact duplicates are still rejected
    for trial in hidden:
        validate_contrast_unique(trial, development)
    for index, trial in enumerate(context.trials):
        if trial.get("provenance") not in CONTRAST_PROVENANCE:
            raise ValueError(f"Invalid contrast provenance for {trial_key(trial, index)}.")
        validate_contrast_labels(trial, check_ids)
