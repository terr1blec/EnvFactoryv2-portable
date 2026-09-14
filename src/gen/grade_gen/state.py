"""Parsing, deterministic evaluation, and metric helpers for GradeGen."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    normalize_trajectory,
)
from src.gen.grade_gen.prompts import GRADE_AUDIT_TAG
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

MAX_AUDIT_CHALLENGES = 32
MAX_CHALLENGE_MUTATIONS = 4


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


def parse_audit(
    value: object,
    tag: str,
    *,
    check_ids: Optional[List[str]] = None,
    predicate_ids_by_check: Optional[dict[str, List[str]]] = None,
) -> dict:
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
    if check_ids is not None:
        assert all(check_id in check_ids for check_id in feedback_ids), (
            f"Your <{tag}>.feedback must reference frozen check ids."
        )
        assert predicate_ids_by_check is not None and set(predicate_ids_by_check) == set(check_ids), (
            "Challenge validation requires the frozen predicate map for every check."
        )
        challenges = payload.get("challenges")
        assert isinstance(challenges, list), (
            f"Your <{tag}>.challenges must be a list."
        )
        assert len(challenges) <= MAX_AUDIT_CHALLENGES, (
            f"Your <{tag}> may define at most {MAX_AUDIT_CHALLENGES} challenges."
        )
        challenge_ids = []
        challenged_predicates = set()
        for index, challenge in enumerate(challenges):
            assert isinstance(challenge, dict) and set(challenge) == {
                "id", "check_id", "predicate_id", "base_trial_id",
                "mutations", "rationale",
            }, (
                f"Your <{tag}>.challenges[{index}] has invalid fields."
            )
            assert all(
                isinstance(challenge[key], str) and challenge[key].strip()
                for key in ("id", "check_id", "predicate_id", "base_trial_id", "rationale")
            ), (
                f"Your <{tag}>.challenges[{index}] requires non-empty string metadata."
            )
            mutations = challenge["mutations"]
            assert (
                isinstance(mutations, list)
                and 1 <= len(mutations) <= MAX_CHALLENGE_MUTATIONS
            ), (
                f"Your <{tag}>.challenges[{index}].mutations must contain "
                f"1-{MAX_CHALLENGE_MUTATIONS} items."
            )
            for mutation_index, mutation in enumerate(mutations):
                assert isinstance(mutation, dict), (
                    f"Your <{tag}>.challenges[{index}].mutations[{mutation_index}] "
                    "must be an object."
                )
                op = mutation.get("op")
                expected_fields = (
                    {"target", "op", "path"}
                    if op == "remove"
                    else {"target", "op", "path", "value"}
                )
                assert set(mutation) == expected_fields, (
                    f"Your <{tag}>.challenges[{index}].mutations[{mutation_index}] "
                    "has invalid fields."
                )
                assert mutation["target"] in {"trajectory", "final_state"}, (
                    f"Your <{tag}> challenge mutations target trajectory or final_state."
                )
                assert op in {"add", "remove", "replace"}, (
                    f"Your <{tag}> challenge mutation op must be add, remove, or replace."
                )
                assert isinstance(mutation["path"], str) and mutation["path"].startswith("/"), (
                    f"Your <{tag}> challenge mutation path must be a non-root JSON pointer."
                )
            challenge_ids.append(challenge["id"])
            challenged_predicates.add(
                (challenge["check_id"], challenge["predicate_id"])
            )
        assert len(challenge_ids) == len(set(challenge_ids)), (
            f"Your <{tag}> challenge ids must be unique."
        )
        expected_predicates = {
            (check_id, predicate_id)
            for check_id, predicate_ids in predicate_ids_by_check.items()
            for predicate_id in predicate_ids
        }
        assert challenged_predicates.issubset(expected_predicates), (
            f"Your <{tag}> challenges must reference frozen predicates."
        )
        if payload["accepted"]:
            assert challenged_predicates == expected_predicates, (
                f"An accepted <{tag}> must challenge every frozen predicate."
            )
            signatures = [
                json.dumps(challenge["mutations"], sort_keys=True, separators=(",", ":"))
                for challenge in challenges
            ]
            assert len(signatures) == len(set(signatures)), (
                f"An accepted <{tag}> cannot duplicate challenge mutations."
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


def render_challenge_base(context: "GradeGenContext") -> str:
    """Expose one positive development case for bounded audit-time mutations."""
    selected = next(
        (
            (index, context.trials[index])
            for index in context.calibration_indices
            if context.trials[index].get("provenance") == "witness"
            and context.trials[index].get("judge_decision") is True
        ),
        None,
    )
    if selected is None:
        return "No positive witness is available."
    index, trial = selected
    key = trial_key(trial, index)
    report = context.grade_reports[key]
    trajectory = []
    for event in trial.get("trajectory", []):
        trajectory.append({
            "index": len(trajectory),
            "name": event.get("name"),
            "arguments": truncate_value(event.get("arguments"), 600),
            "result": truncate_value(event.get("result"), 600),
        })
    return render_json({
        "trial_id": key,
        "trajectory": trajectory,
        "state_diff": truncate_value(trial.get("state_diff", ""), 12000),
        "grader_results": {
            item["id"]: {
                "passed": item.get("passed"),
                "evidence": truncate_value(item.get("evidence", {}), 2400),
            }
            for item in [*report.constraints, *report.subgoals]
        },
    })


def _pointer_parts(path: str) -> list[str]:
    if not isinstance(path, str) or not path.startswith("/") or path == "/":
        raise ValueError("challenge path must be a non-root JSON pointer")
    return [
        part.replace("~1", "/").replace("~0", "~")
        for part in path[1:].split("/")
    ]


def _relative_challenge_path(target: str, path: str) -> str:
    """Normalize an optional JSON-pointer root matching the selected target."""
    for root in ("trajectory", "final_state"):
        prefix = f"/{root}"
        if path == prefix:
            if root == target:
                raise ValueError("challenge path must not replace the target root")
            raise ValueError(
                f"challenge target {target!r} does not match path root {root!r}"
            )
        if path.startswith(prefix + "/"):
            if root != target:
                raise ValueError(
                    f"challenge target {target!r} does not match path root {root!r}"
                )
            return path[len(prefix):]
    return path


def _apply_challenge_mutation(value: object, mutation: dict) -> None:
    """Apply one bounded JSON-pointer mutation in place."""
    parts = _pointer_parts(mutation["path"])
    parent = value
    for part in parts[:-1]:
        if isinstance(parent, list):
            parent = parent[int(part)]
        elif isinstance(parent, dict):
            parent = parent[part]
        else:
            raise ValueError(f"challenge path crosses a scalar at {part!r}")
    leaf = parts[-1]
    op = mutation["op"]
    if isinstance(parent, list):
        if op == "add":
            if leaf == "-":
                parent.append(deepcopy(mutation["value"]))
            else:
                parent.insert(int(leaf), deepcopy(mutation["value"]))
        elif op == "replace":
            parent[int(leaf)] = deepcopy(mutation["value"])
        else:
            del parent[int(leaf)]
        return
    if not isinstance(parent, dict):
        raise ValueError("challenge path parent must be an object or array")
    if op == "add":
        if leaf in parent:
            raise ValueError(f"challenge add path already exists: {mutation['path']}")
        parent[leaf] = deepcopy(mutation["value"])
    elif op == "replace":
        if leaf not in parent:
            raise ValueError(f"challenge replace path is missing: {mutation['path']}")
        parent[leaf] = deepcopy(mutation["value"])
    else:
        if leaf not in parent:
            raise ValueError(f"challenge remove path is missing: {mutation['path']}")
        del parent[leaf]


def evaluate_audit_challenges(
    context: "GradeGenContext",
    grade_fcn: GradeFCN,
    audit: dict,
) -> List[dict]:
    """Execute accepted predicate falsification challenges against the grader."""
    trials = {
        trial_key(context.trials[index], index): context.trials[index]
        for index in context.calibration_indices
    }
    failures: dict[str, list[dict]] = {}
    invalid_challenges = []
    context.challenge_reports = {}
    predicates_by_check = {
        check.id: [predicate.id for predicate in check.predicates]
        for check in context.design_note.checks
    }
    for challenge in audit.get("challenges", []):
        challenge_id = challenge["id"]
        check_id = challenge["check_id"]
        base = trials.get(challenge["base_trial_id"])
        if base is None or base.get("judge_decision") is not True:
            raise ValueError(
                f"Challenge {challenge_id} must use a judged-correct development trial."
            )
        base_report = context.grade_reports.get(challenge["base_trial_id"])
        if base_report is None or result_value(
            base_report,
            "constraints" if any(
                item["id"] == check_id for item in grade_fcn.constraints
            ) else "subgoals",
            check_id,
        ) is not True:
            raise ValueError(
                f"Challenge {challenge_id} base does not pass {check_id}."
            )
        trajectory = deepcopy(base.get("trajectory", []))
        final_state = deepcopy(base.get("final_state", {}))
        before = (deepcopy(trajectory), deepcopy(final_state))
        for mutation in challenge["mutations"]:
            target = trajectory if mutation["target"] == "trajectory" else final_state
            relative_mutation = {
                **mutation,
                "path": _relative_challenge_path(
                    mutation["target"],
                    mutation["path"],
                ),
            }
            _apply_challenge_mutation(target, relative_mutation)
        if before == (trajectory, final_state):
            raise ValueError(f"Challenge {challenge_id} made no change.")
        report = grade_fcn.evaluate(trajectory, context.initial_state, final_state)
        section = "constraints" if any(
            item["id"] == check_id for item in grade_fcn.constraints
        ) else "subgoals"
        observed = result_value(report, section, check_id)
        owner_result = next(
            (
                item for item in [
                    *report.constraints,
                    *report.subgoals,
                ]
                if item.get("id") == check_id
            ),
            {},
        )
        predicate_results = (
            owner_result.get("evidence", {}).get("predicates")
            if isinstance(owner_result.get("evidence"), dict)
            else None
        )
        expected_ids = set(predicates_by_check[check_id])
        predicate_map_valid = (
            isinstance(predicate_results, dict)
            and set(predicate_results) == expected_ids
            and all(type(value) is bool for value in predicate_results.values())
        )
        target_failed = (
            predicate_map_valid
            and predicate_results[challenge["predicate_id"]] is False
        )
        other_preserved = (
            predicate_map_valid
            and all(
                value is True
                for predicate_id, value in predicate_results.items()
                if predicate_id != challenge["predicate_id"]
            )
        )
        context.challenge_reports[challenge_id] = {
            "check_id": check_id,
            "predicate_id": challenge["predicate_id"],
            "base_trial_id": challenge["base_trial_id"],
            "expected_passed": False,
            "observed_passed": observed,
            "evaluation_error": report.error,
            "predicate_results": deepcopy(predicate_results),
            "isolated": bool(target_failed and other_preserved),
            "mutations": deepcopy(challenge["mutations"]),
            "rationale": challenge["rationale"],
        }
        if not report.error and predicate_map_valid and not other_preserved:
            # Collateral failures do not establish a grader defect. In particular,
            # removing a shared record may correctly falsify several predicates.
            invalid_challenges.append({
                "kind": "challenge_not_isolated",
                "check_id": check_id,
                "challenge_ids": [challenge_id],
                "problem": "Challenge also failed other owner predicates; isolation is unverified.",
            })
            continue
        if (
            report.error
            or observed is not False
            or not target_failed
            or not other_preserved
        ):
            failures.setdefault(check_id, []).append({
                "challenge_id": challenge_id,
                "predicate_id": challenge["predicate_id"],
                "observed_passed": observed,
                "error": report.error,
                "predicate_results": deepcopy(predicate_results),
                "problem": (
                    "missing or malformed evidence.predicates"
                    if not predicate_map_valid
                    else "target predicate still passed"
                    if not target_failed
                    else "challenge also failed other owner predicates"
                ),
            })
    return invalid_challenges + [
        {
            "kind": "challenge_false_pass",
            "check_id": check_id,
            "challenge_ids": [item["challenge_id"] for item in items],
            "problem": (
                f"Executable predicate challenges passed unexpectedly for {check_id}: "
                + ", ".join(item["predicate_id"] for item in items)
            ),
            "results": items,
        }
        for check_id, items in failures.items()
    ]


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
    *,
    tag: str = GRADE_AUDIT_TAG,
) -> None:
    """Reject audit feedback aimed at checks outside the frozen outcome contract."""
    known_checks = {
        check.id
        for check in context.design_note.checks
    }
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
        if any(result is not True for check_id, result in results.items() if check_id not in target_set):
            raise ValueError("A focused negative must preserve unaffected checks.")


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
    if len(context.trials) > 9:
        raise ValueError("Contrast qualification stores at most nine cases.")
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
        ("alternative", True, development),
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
        if trial.get("provenance") in {"near_miss", "synthetic"}
        and trial["judge_decision"] is False
    ]
    if not heldout_negatives:
        raise ValueError("Contrast qualification requires a meaningful held-out negative.")
    if any(trial.get("distinct") is not True for trial in heldout_negatives):
        raise ValueError("Held-out negatives require an independently verified failure boundary.")
    for trial in hidden:
        validate_contrast_unique(trial, development)
    alternatives = [
        trial for trial in hidden
        if trial.get("provenance") == "alternative" and trial["judge_decision"] is True
    ]
    for alternative in alternatives:
        if type(alternative.get("distinct")) is not bool:
            raise ValueError("Held-out alternatives require an explicit distinction audit.")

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
