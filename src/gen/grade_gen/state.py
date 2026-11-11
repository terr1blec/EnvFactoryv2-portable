"""Parsing, deterministic evaluation, and metric helpers for GradeGen."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING, List, Optional, Set

from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    compile_grade_fcn,
    implementation_digest,
)
from src.gen.grade_gen.prompts import AUDIT_TAG
from src.gen.evidence import FINAL_REPLY, last_payload, normalize_trajectory
from src.utils.parser import json_error_context, strip_code_fences
from src.gen.task_contract import parse_task_spec, parse_tool_calls, quotes_request, validate_evidence

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


# Definite code defects are repaired first; non-target label disputes need independent resolution.
BLOCKING_KINDS = {"evaluation_error", "reproducibility_mismatch", "check_mismatch", "noop_dispute",
                  "noop_mismatch", "collateral_mismatch"}

CONTRAST_PROVENANCE = {"reference", "near_miss", "alternative"}
MAX_AUDIT_CASES = 3 # Base Audit budget per task; each check without a near-miss adds one
QUALIFICATION_POLICY_VERSION = 4 # Realized negatives, resolved vectors, and admitted final-source Audit
BOUND_POLICY_VERSION = 11 # Exact/keyed comparisons, full-request checks, bounded CPU reproducibility


def development_trials(context: "GradeGenContext") -> list[dict]:
    """Every executed case the grader is judged on: the Contrast packet and the Audit counterexamples."""
    return [
        *({**trial, "id": trial_key(trial, index)} for index, trial in enumerate(context.trials)),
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
    """Checks without an admitted, Judge-labeled negative aimed at them."""
    covered = {
        check_id
        for trial in development_trials(context)
        if trial.get("judge_decision") is False and trial.get("request_satisfied") is not True
        for check_id in trial.get("target_check_ids") or []
        if trial.get("check_results", {}).get(check_id) is False
    }
    return [check.id for check in context.spec.checks if check.id not in covered]


def audited(context: "GradeGenContext") -> bool:
    """An admitted Audit case has tested the current implementation."""
    digest = implementation_digest(context.grade_fcn)
    return any(trial.get("audit_grade_fcn_sha256") == digest for trial in context.audit_trials)


def audit_cases_used(context: "GradeGenContext") -> int:
    """Executed audit cases, admitted or not, count against the task's budget."""
    return len(context.audit_trials) + len(context.audit_rejections)


def unwrap_payload(value: object) -> str:
    """Last tagged payload as text, without a CDATA wrapper or code fences."""
    text = str(last_payload(value)).strip()
    if text.startswith("<![CDATA[") and text.endswith("]]>"):
        text = text[len("<![CDATA["):-len("]]>")].strip()
    text = strip_code_fences(text)
    if text.endswith("```") and text.count("```") % 2:
        text = text[:-3].rstrip() # The fence opened before the tag and closes where the unclosed tag ended
    return text


def render_json(value: object) -> str:
    """Serialize a value for prompt display."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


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
            # Executed errors may retain mutations; include their environment evidence too.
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
        decoder = json.JSONDecoder(strict=False)
        try:
            # Raw newlines inside strings and trailing text after the object are harmless
            value, _ = decoder.raw_decode(text)
        except json.JSONDecodeError as exc:
            for tail in ("}", "]}", "}]}"):
                try:
                    # A packet that only lost its closing brackets is still the packet
                    value, _ = decoder.raw_decode(text.rstrip() + tail)
                    break
                except json.JSONDecodeError:
                    continue
            else:
                raise AssertionError(
                    f"Your {label} must contain valid JSON: {exc.msg} at {json_error_context(text, exc)}. "
                    "Check brackets and braces there, and escape quotes inside strings."
                ) from exc
    assert isinstance(value, dict), f"Your {label} must contain a JSON object."
    return value


MAX_VARIATIONS = 3 # Executed positives per task, one per allowed_variation route


def parse_edits(
    value: object, *, plan: List[dict], check_ids: List[str], tools: Set[str], variations: bool = True,
) -> dict:
    """Resolve Contrast's near-miss and allowed-variation plan edits against the reference plan."""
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
    routes = payload.get("variations", []) if variations else []
    assert isinstance(routes, list) and len(routes) <= MAX_VARIATIONS, (
        f"Your <edits>.variations must be a list of at most {MAX_VARIATIONS} edits."
    )
    resolved = []
    for index, route in enumerate(routes):
        try:
            if not isinstance(route, dict) or not isinstance(route.get("claim"), str) or not route["claim"].strip():
                raise ValueError("needs the allowed_variation claim it realizes")
            resolved.append({**_resolve_edit({key: route.get(key) for key in ("tool_calls", "reply")},
                                             by_id, plan, tools), "claim": route["claim"].strip()})
        except ValueError as exc:
            rejected[f"variation_{index + 1}"] = str(exc) # Variations are not redone
    return {"near_misses": near_misses, "variations": resolved, "rejected": rejected}


def _resolve_edit(edit: object, by_id: dict, plan: List[dict], tools: Set[str]) -> dict:
    if not isinstance(edit, dict) or not isinstance(edit.get("tool_calls"), list):
        raise ValueError("needs a tool_calls list")
    reply = edit.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        raise ValueError("needs a reply")
    calls = []
    for step in edit["tool_calls"]:
        if isinstance(step, str) and step not in by_id:
            raise ValueError(f"Unknown reference call ID {step!r}; use one of {list(by_id)}. "
                             "call_id and trajectory_refs numbers are display indexes, not plan IDs.")
        call = deepcopy(by_id[step]) if isinstance(step, str) and step in by_id else step
        if not (
            isinstance(call, dict) and set(call) == {"id", "tool", "arguments"}
            and isinstance(call["id"], str) and isinstance(call["tool"], str) and call["tool"] in tools
        ):
            raise ValueError(f"step is neither a reference call id nor a call on a public tool: {step!r}")
        calls.append(call)
    if len({call["id"] for call in calls}) != len(calls):
        raise ValueError("repeats a call id")
    if json.dumps(calls, sort_keys=True) == json.dumps(plan, sort_keys=True):
        raise ValueError("does not change the reference calls; the reply is not graded")
    return {"tool_calls": calls, "reply": reply.strip()}


def parse_audit(
    value: object, *, check_ids: List[str], remaining: int,
    plan: List[dict] = (), tools: Set[str] = frozenset(),
) -> List[dict]:
    """Parse Audit's executable challenges."""
    tag = AUDIT_TAG
    payload = parse_json_object(value, f"<{tag}>")
    challenges = deepcopy(payload.get("challenges", []))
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
        if "edit" in challenge:
            try:
                challenge["edit"] = _resolve_edit(
                    challenge["edit"], {step["id"]: step for step in plan}, plan, tools,
                )
                calls = challenge["edit"]["tool_calls"]
                # Omitting every call is a valid negative. Nonempty edits share Propose's
                # argument shape and ordered dependency validation, without another parser.
                if calls:
                    challenge["edit"]["tool_calls"] = parse_tool_calls(
                        calls, tool_names=tools, max_steps=len(calls),
                    )
            except ValueError as exc:
                raise AssertionError(f"Your <{tag}> edit for {challenge['check_id']}: {exc}") from exc
    return challenges


def parse_audit_contract_finding(value: object, *, request: str) -> Optional[dict]:
    """An optional request-grounded defect in the frozen contract, not an executed case."""
    payload = parse_json_object(value, f"<{AUDIT_TAG}>")
    if "contract_finding" not in payload:
        return None
    finding = payload["contract_finding"]
    assert isinstance(finding, dict) and set(finding) == {"quote", "problem"} and all(
        isinstance(finding[key], str) and finding[key].strip() for key in ("quote", "problem")
    ), "Audit.contract_finding needs exactly a nonempty quote and problem."
    assert quotes_request(finding["quote"], request), (
        "Audit.contract_finding.quote must quote the request's actual words."
    )
    assert not payload.get("challenges"), (
        "Report a contract_finding without challenges; QueryGen must review the contract first."
    )
    return {key: value.strip() for key, value in finding.items()}


def record_contract_finding(context: "GradeGenContext", finding: dict) -> None:
    """Retain a validated binding diagnosis for QueryGen without modifying frozen inputs."""
    context.trustworthy = False
    context.validation_findings.append({"kind": "contract_defect", **finding})
    context.grade_feedback = {
        "accepted": False,
        "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding}],
    }


def result_value(report: GradeReport, section: str, check_id: str) -> Optional[bool]:
    """One check's recorded value in a report, or None when unavailable."""
    return next(
        (
            bool(item["passed"])
            for item in getattr(report, section)
            if item.get("id") == check_id and "passed" in item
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


def factor_attempts(attempts: list[dict]) -> dict:
    """Share identical displayed events; references retain every occurrence in order."""
    events, indices, factored = [], {}, []
    for attempt in attempts:
        refs = []
        for event in attempt["trajectory"]:
            key = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if key not in indices:
                indices[key] = len(events)
                events.append(event)
            refs.append(indices[key])
        factored.append({
            **{key: value for key, value in attempt.items() if key != "trajectory"},
            "trajectory_refs": refs,
        })
    return {"events": events, "attempts": factored}


def render_attempts(context: "GradeGenContext", *, trials: Optional[List[dict]] = None) -> str:
    """Tool use only, as evaluate() receives it; truncate oversized tool values for display."""
    rendered = []
    for index, trial in enumerate(development_trials(context) if trials is None else trials):
        rendered.append(
            {
                "trial_id": trial_key(trial, index),
                **{key: trial[key] for key in ("audit_instruction", "audit_expect") if key in trial},
                **({"request_satisfied": trial["request_satisfied"]} if trial.get("request_satisfied") is not None else {}),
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
                "state_diff": truncate_value(trial.get("state_diff", "")),
            }
        )
    return render_json(factor_attempts(rendered))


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
            finding.get("kind") in {"calibration_mismatch", "check_mismatch", "label_dispute", "noop_dispute",
                                    "noop_mismatch", "collateral_mismatch"}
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


def _runtime_outcome(report: GradeReport) -> dict:
    """Compare reward-bearing results, not incidental diagnostic text or cache contents."""
    return {
        "constraints": {item["id"]: item["passed"] for item in report.constraints},
        "subgoals": {item["id"]: item["passed"] for item in report.subgoals},
        "collateral": report.collateral.get("passed", True),
        "reward": report.reward,
        "success": report.success,
    }


def reproducibility_findings(
    context: "GradeGenContext", grade_fcn: GradeFCN, attempts: list[dict],
) -> list[dict]:
    """Bounded offline probes on existing evidence; no rollout worker or new cases.

    Repeat each admitted input, interleave reference/negative/reference, then replay
    the same inputs in one fresh module. Keep the first reports as the label evidence.
    """
    findings = []
    # A baseline crash/timeout already refuses qualification; do not rerun broken code.
    if any(report.error for report in context.grade_reports.values()):
        return findings

    def compare(attempt: dict, module: GradeFCN, probe: str) -> None:
        key = attempt["id"]
        baseline = context.grade_reports[key]
        report = module.evaluate(
            attempt.get("trajectory", []), context.initial_state, attempt.get("final_state", {}),
        )
        if report.error:
            findings.append({"kind": "evaluation_error", "trial_id": key, "probe": probe,
                             "problem": report.error})
        elif _runtime_outcome(report) != _runtime_outcome(baseline):
            findings.append({
                "kind": "reproducibility_mismatch", "trial_id": key, "probe": probe,
                "expected": _runtime_outcome(baseline), "actual": _runtime_outcome(report),
                "problem": f"{key}: reward vector changes under {probe}; observations must depend only on the input.",
            })

    for attempt in attempts:
        for _ in range(2):
            compare(attempt, grade_fcn, "repeated input")
            if findings:
                return findings
    reference = next((attempt for attempt in attempts if attempt.get("provenance") == "reference"), None)
    negative = next((attempt for attempt in attempts if attempt.get("judge_decision") is False
                     and attempt["id"] != "noop"), attempts[0])
    if reference:
        for attempt in (reference, negative, reference):
            compare(attempt, grade_fcn, "reference-negative-reference")
            if findings:
                return findings
    try:
        fresh = compile_grade_fcn(grade_fcn.source, execution_timeout=grade_fcn.execution_timeout)
    except Exception as exc:
        findings.append({"kind": "evaluation_error", "trial_id": "fresh_compile",
                         "problem": f"Fresh compilation failed: {type(exc).__name__}: {exc}"})
    else:
        for attempt in attempts:
            compare(attempt, fresh, "fresh compile parity")
            if findings:
                return findings
    return findings



def evaluate_trials(context: "GradeGenContext", grade_fcn: GradeFCN) -> None:
    """Score noop and calibration trials, deriving deterministic findings."""
    trials = development_trials(context)
    attempts = [noop_trial(context), *trials]
    context.grade_reports = {
        attempt["id"]: grade_fcn.evaluate(
            attempt.get("trajectory", []), context.initial_state, attempt.get("final_state", {}),
        )
        for attempt in attempts
    }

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
    for index, trial in enumerate(trials):
        key = trial_key(trial, index)
        if context.grade_reports[key].error:
            findings.append(
                {"kind": "evaluation_error", "trial_id": key, "problem": context.grade_reports[key].error}
            )

    # Visible label conflicts are routed to bounded repair; they do not establish which side is right.
    for index, trial in enumerate(trials):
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
        # An accepted solution's own changes must be claimed by the rows that observe them
        if judge and trial.get("request_satisfied") is not False and report.collateral.get("passed") is False:
            unclaimed = report.collateral.get("evidence", {}).get("unrequested_changes", [])
            findings.append({
                "kind": "collateral_mismatch", "trial_id": trial_key(trial, index), "unclaimed": unclaimed,
                "problem": (
                    f"{trial_key(trial, index)} is a Judge-accepted solution, but the host fails it because no "
                    f"observed row claims these changed records: {render_json(unclaimed)}. A check whose scope "
                    "covers a record must return it with its \"@record\"; a record no check covers is a contract gap."
                ),
            })
        # Every check passes, the Judge says the request does not, and no host check catches it
        if judge and trial.get("request_satisfied") is False and report.success:
            gap = trial.get("request_gap") or {}
            findings.append({
                "kind": "contract_gap", "trial_id": trial_key(trial, index),
                "quote": gap.get("quote", ""), "problem": (
                    f"{trial_key(trial, index)} passes every check but leaves the request unmet"
                    + (f" at {gap['quote']!r}" if gap.get("quote") else "")
                    + f": {gap.get('problem') or trial.get('judge_evidence', '')[:400]}"
                ),
            })
    findings.extend(request_correct_route_gaps(context, trials))
    findings.extend(reproducibility_findings(context, grade_fcn, attempts))
    context.validation_findings = findings


def request_correct_route_gaps(context: "GradeGenContext", trials: list[dict]) -> list[dict]:
    """Independently valid routes rejected by frozen checks need rebinding, not Python."""
    findings = []
    for index, trial in enumerate(trials):
        if trial.get("judge_decision") is not False or trial.get("request_satisfied") is not True:
            continue
        rejected = [check_id for check_id, passed in trial["check_results"].items() if passed is False]
        key = trial_key(trial, index)
        findings.append({
            "kind": "contract_gap", "trial_id": key, "check_ids": rejected, "quote": context.query,
            "problem": (
                f"{key} completes the request, but frozen checks {rejected} "
                f"exclude its supported route: {trial.get('judge_evidence', '')[:400]}"
            ),
        })
    return findings


def _check_mismatches(trial: dict, report: GradeReport, key: str) -> list[dict]:
    """Compare the full reward vector; a negative's non-target subgoal label is a dispute, not an order."""
    if report.error:
        return []
    labels = trial.get("check_results", {})
    constraints = {item["id"] for item in report.constraints}
    targets = set(trial.get("target_check_ids") or [])
    actual = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}
    return [
        {
            "kind": ("label_dispute" if trial.get("judge_decision") is False
                     and check_id not in targets and check_id not in constraints else "check_mismatch"),
            "trial_id": key, "check_id": check_id,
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
                        if key not in {"kind", "problem"}
                    }
                ),
                "suggestion": "Repair the named check without changing the outcome contract.",
            }
            for finding in findings
        ],
    }


def validate_contrast_unique(trial: dict, comparisons) -> None:
    """A new case must differ from earlier ones in tool use or final state."""
    from src.gen.grade_gen.helpers import _gg_same

    def tool_use(case: dict) -> list:
        # Transport call IDs and final replies do not change the executed business attempt.
        return [{key: event[key] for key in ("name", "arguments", "result", "ok")}
                for event in normalize_trajectory(case["trajectory"]) if event["name"] != FINAL_REPLY]

    trajectory = tool_use(trial)
    if any(
        _gg_same(trajectory, tool_use(other))
        and _gg_same(trial.get("final_state"), other.get("final_state"))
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
    if trial["judge_decision"] is True and type(trial.get("request_satisfied")) is not bool:
        raise ValueError("Check-passing cases require an independently verified whole-request verdict.")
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


def validate_audit_labels(trial: dict, check_ids: set[str]) -> None:
    """Shared admission contract for new and preloaded Audit cases."""
    if not isinstance(trial, dict):
        raise ValueError("Audit cases must be objects.")
    validate_contrast_labels(trial, check_ids)


def validate_context(context: "GradeGenContext") -> None:
    """Validate the task inputs and trials before any agent runs."""
    if context.review.get("accepted") is not True:
        raise ValueError("GradeGen requires an accepted QueryGen Review verdict")
    if not context.query.strip():
        raise ValueError("GradeGen requires a non-empty query")
    legacy = [check.id for check in (context.spec.checks if context.spec else []) if check.evidence_kind == "report"]
    if legacy:
        raise ValueError(f"Report checks {legacy} grade the final reply, which graders no longer read")
    if not context.trials:
        raise ValueError("GradeGen requires at least one trial")
    if any(not isinstance(trial.get("id"), str) or not trial["id"].strip()
           for trial in context.audit_trials):
        raise ValueError("Preloaded Audit trials require nonempty string ids")
    admitted_trials = [*context.trials, *context.audit_trials]
    for trial in admitted_trials:
        if type(trial.get("judge_decision")) is not bool:
            raise ValueError("GradeGen trials require explicit boolean judge_decision labels.")
        trial["trajectory"] = normalize_trajectory(trial.get("trajectory", []))
    trial_ids = [trial_key(trial, index) for index, trial in enumerate(admitted_trials)]
    if len(trial_ids) != len(set(trial_ids)) or "noop" in trial_ids:
        raise ValueError("GradeGen trial ids must be unique")
    if not context.spec:
        raise ValueError("Contrast qualification requires a task spec.")
    parse_task_spec(asdict(context.spec))
    if any(context.noop_check_results.get(check.id) for check in context.spec.checks if check.kind == "subgoal"):
        raise ValueError("The no-op satisfies a subgoal; the task contract needs revision.")
    if any(context.noop_check_results.get(check.id) is False for check in context.spec.checks if check.kind == "constraint"):
        raise ValueError("The no-op fails a preservation constraint; reconcile its binding and label in QueryGen.")
    validate_evidence(context.evidence, context.spec, context.query, authoring=False)
    from src.gen.grade_gen.bindings import validate_binding_paths
    validate_binding_paths(context.evidence, context.initial_state)
    references = [
        trial for trial in context.trials if trial.get("provenance") == "reference" and trial["judge_decision"]
    ]
    if not references:
        raise ValueError("Task-spec grading requires a successful reference.")
    for check in context.spec.checks:
        if not any(trial.get("check_results", {}).get(check.id) is True for trial in references):
            raise ValueError(f"Reference must pass {check.id}.")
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

    for index, trial in enumerate(admitted_trials):
        if trial.get("provenance") not in CONTRAST_PROVENANCE:
            raise ValueError(f"Invalid contrast provenance for {trial_key(trial, index)}.")
        validate_contrast_labels(trial, check_ids)
    for index, trial in enumerate(context.audit_trials):
        validate_audit_labels(trial, check_ids)
        validate_contrast_unique(trial, [*context.trials, *context.audit_trials[:index]])
