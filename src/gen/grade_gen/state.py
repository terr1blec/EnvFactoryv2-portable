"""Deterministic qualification and source-bound Audit dispositions in the repair bank."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from typing import TYPE_CHECKING, List, Optional, Set

from src.gen.grade_gen.grade import (
    GradeFCN,
    GradeReport,
    compile_grade_fcn,
    implementation_digest,
    implementation_source,
)
from src.gen.grade_gen.prompts import AUDIT_TAG
from src.gen.evidence import last_payload
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory
from src.utils.parser import json_error_context, strip_code_fences
from src.utils.hashing import sha256_json, sha256_text
from src.gen.task_contract import parse_task_spec, parse_tool_calls, quotes_request, validate_evidence

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


# Definite code defects are repaired first; non-target label disputes need independent resolution.
BLOCKING_KINDS = {"evaluation_error", "reproducibility_mismatch", "check_mismatch", "noop_dispute",
                  "noop_mismatch", "collateral_mismatch", "bulk_claim_defect", "hard_violation_leakage",
                  "observer_source_mismatch", "partial_collateral_dispute"}

CONTRAST_PROVENANCE = {"reference", "near_miss", "alternative"}
MAX_AUDIT_CASES = 3 # Base Audit budget per task; each check without a near-miss adds one
MIN_NEGATIVE_CASES = 2 # Minimum verified negative cases for bound qualification when budget allows
QUALIFICATION_POLICY_VERSION = 8 # Legacy unbound qualification is unchanged
BOUND_POLICY_VERSION = 26 # Partial collateral ambiguity blocks scalar qualification without permission evidence

def _same_utc_instant(left: object, right: object) -> bool:
    """True when both values are timezone-aware ISO-8601 strings representing the exact same UTC instant."""
    from src.gen.grade_gen.helpers import _gg_same_instant
    return _gg_same_instant(left, right)


def _contains_normalized(haystack: object, needle: object) -> bool:
    """Match exact substring first, else whitespace-collapsed substring to avoid brittle wrap/indent retries."""
    if not isinstance(haystack, str) or not isinstance(needle, str) or not needle.strip():
        return False
    if needle in haystack:
        return True
    return " ".join(needle.split()) in " ".join(haystack.split())


def development_trials(context: "GradeGenContext") -> list[dict]:
    """Every executed case the grader is judged on: the Contrast packet and the Audit counterexamples."""
    return [
        *({**trial, "id": trial_key(trial, index)} for index, trial in enumerate(context.trials)),
        *context.audit_trials,
        *getattr(context, "retained_trials", []),
    ]


def noop_trial(context: "GradeGenContext") -> dict:
    """The untouched attempt as visible evidence, with its Judge labels."""
    return {
        "id": "noop", "final_state": context.initial_state, "state_diff": "No state changes.",
        "trajectory": [],
        "judge_decision": all(context.noop_check_results.values()),
        "check_results": context.noop_check_results, "judge_evidence": context.noop_evidence,
    }


def verified_negative_count(context: "GradeGenContext") -> int:
    """Count admitted, Judge-verified negative development cases."""
    retained = getattr(context, "retained_trials", [])
    return sum(
        1 for trial in development_trials(context)
        if trial not in retained
        and trial.get("judge_decision") is False
        and trial.get("request_satisfied") is False
    )


def uncovered_checks(context: "GradeGenContext") -> list[str]:
    """Checks without an admitted, Judge-labeled negative aimed at them."""
    covered = {
        check_id
        for trial in development_trials(context)
        if trial.get("judge_decision") is False and trial.get("request_satisfied") is False
        and trial not in getattr(context, "retained_trials", [])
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


def render_fact_spans(address: str, facts: dict, *, source_sha256: str = "") -> str:
    """Address existing decoded quote domains, with optional source-bound copyable handles."""
    blocks = []
    for key, text in facts.items():
        if key not in {"assertions", "opening_sources", "events", "final_state"} or not isinstance(text, str):
            continue
        block = f"{address}/{key} [0:{len(text)}]\n{text}"
        if source_sha256 and "...[truncated " not in text:
            block += "\nevidence_ref=" + render_json({"address": f"{address}/{key}",
                                                      "sha256": sha256_text(text), "grade_fcn_sha256": source_sha256})
        blocks.append(block)
    return "\n".join(blocks)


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
        assert challenge.get("expect") in ("fail", "pass"), (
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


def parse_audit_contract_finding(value: object, *, request: str, check_ids: Optional[List[str]] = None) -> Optional[dict]:
    """An optional request-grounded defect in the frozen contract, not an executed case."""
    payload = parse_json_object(value, f"<{AUDIT_TAG}>")
    if "contract_finding" not in payload:
        return None
    finding = payload["contract_finding"]
    assert isinstance(finding, dict) and {"quote", "problem"} <= set(finding) <= {"quote", "problem", "check_ids"} and all(
        isinstance(finding[key], str) and finding[key].strip() for key in ("quote", "problem")
    ), "Audit.contract_finding needs a nonempty quote and problem, with optional check_ids."
    if check_ids is not None or "check_ids" in finding:
        targets = finding.get("check_ids")
        assert (isinstance(targets, list) and all(isinstance(target, str) and target for target in targets)
                and len(targets) == len(set(targets))
                and (check_ids is None or set(targets) <= set(check_ids))), (
            "Audit.contract_finding.check_ids must list affected frozen checks; use [] only for an uncovered obligation."
        )
    assert quotes_request(finding["quote"], request), (
        "Audit.contract_finding.quote must quote the request's actual words."
    )
    assert not payload.get("challenges"), (
        "Report a contract_finding without challenges; QueryGen must review the contract first."
    )
    return {"quote": finding["quote"].strip(), "problem": finding["problem"].strip(),
            **({"check_ids": list(finding["check_ids"])} if "check_ids" in finding else {})}


def record_contract_finding(context: "GradeGenContext", finding: dict) -> None:
    """Retain a validated binding diagnosis for QueryGen without modifying frozen inputs."""
    assert set(finding.get("check_ids", [])) <= {check.id for check in context.spec.checks}, (
        "Contract findings must reference frozen check ids."
    )
    context.trustworthy = False
    context.validation_findings.append({"kind": "contract_defect", **finding})
    context.grade_feedback = {
        "accepted": False,
        "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding,
                      **({"check_id": check_id} if check_id else {})}
                     for check_id in finding.get("check_ids") or [None]],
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
    """Truncate one oversized display value using compact JSON; short values pass through unchanged."""
    text = value if isinstance(value, str) else render_json(value)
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
                **({"realized_expected_polarity": trial.get("request_satisfied") == (trial["audit_expect"] == "pass")}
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
_MISMATCH_VALUE_LIMIT = 650


def _disputed_ids(findings: list[dict]) -> set[str]:
    named = {finding["check_id"] for finding in findings if finding.get("check_id")}
    return named or {check_id for finding in findings
                     for key in ("failed_constraints", "failed_subgoals", "check_ids")
                     for check_id in finding.get(key, [])}


def _focus_mismatched_rows(expected: object, observed: object, fields: list) -> tuple[object, object]:
    """When large row lists would overflow display limits, surface unmatched rows and differing fields as clean JSON."""
    if not (isinstance(expected, list) and isinstance(observed, list)):
        return expected, observed
    if (len(render_json(expected)) <= _MISMATCH_VALUE_LIMIT
            and len(render_json(observed)) <= _MISMATCH_VALUE_LIMIT):
        return expected, observed
    if not (all(isinstance(row, dict) for row in expected) and all(isinstance(row, dict) for row in observed)):
        return expected, observed
    from src.gen.grade_gen.helpers import _gg_same
    matched_exp: set[int] = set()
    matched_obs: set[int] = set()
    compare_fields = [f for f in fields if isinstance(f, str)]
    for oi, obs_row in enumerate(observed):
        keys = compare_fields or sorted(obs_row)
        for ei, exp_row in enumerate(expected):
            if ei in matched_exp:
                continue
            if all(k in obs_row and k in exp_row and _gg_same(obs_row[k], exp_row[k]) for k in keys):
                matched_exp.add(ei)
                matched_obs.add(oi)
                break
    exp_unmatched = [row for i, row in enumerate(expected) if i not in matched_exp]
    obs_unmatched = [row for i, row in enumerate(observed) if i not in matched_obs]
    # For single unmatched dict pairs, put differing keys first and focus any differing nested list items.
    if len(exp_unmatched) == 1 and len(obs_unmatched) == 1:
        er, orow = dict(exp_unmatched[0]), dict(obs_unmatched[0])
        diff_keys = [k for k in dict.fromkeys([*er, *orow])
                     if k not in er or k not in orow or not _gg_same(er[k], orow[k])]
        if diff_keys:
            for k in diff_keys:
                if (k in er and k in orow and isinstance(er[k], list) and isinstance(orow[k], list)
                        and (len(render_json(er[k])) > _MISMATCH_VALUE_LIMIT or len(render_json(orow[k])) > _MISMATCH_VALUE_LIMIT)):
                    ev_l, ov_l = er[k], orow[k]
                    diff_idx = [i for i in range(max(len(ev_l), len(ov_l)))
                                if i >= len(ev_l) or i >= len(ov_l) or not _gg_same(ev_l[i], ov_l[i])]
                    if diff_idx:
                        er[k] = [ev_l[i] for i in diff_idx if i < len(ev_l)]
                        orow[k] = [ov_l[i] for i in diff_idx if i < len(ov_l)]
            exp_unmatched = [{k: er[k] for k in [*diff_keys, *(k for k in er if k not in diff_keys)] if k in er}]
            obs_unmatched = [{k: orow[k] for k in [*diff_keys, *(k for k in orow if k not in diff_keys)] if k in orow}]
    # Drop identical matched rows when unmatched rows alone already explain the mismatch cleanly under budget.
    if exp_unmatched or obs_unmatched:
        return exp_unmatched, obs_unmatched
    return expected, observed


def mismatch_packet(context: "GradeGenContext", trial_id: str, findings: list[dict]) -> dict:
    """Put failed assertions and their scope before any passing snapshots."""
    report = context.grade_reports.get(trial_id)
    ids = _disputed_ids(findings)
    assertions, sources = [], []
    for check in [*(report.constraints if report else []), *(report.subgoals if report else [])]:
        if check["id"] not in ids:
            continue
        binding = context.evidence.get(check["id"], {}).get("binding", {})
        facts = check.get("evidence", {})
        bound = binding.get("assertions", [])
        failed = [item for item in bound if facts.get(item["id"], {}).get("passed") is False]
        dispositions = {"allowed_variation": truncate_value(binding.get("allowed_variation", ""), 300)}
        for assertion in failed or bound:
            result = facts.get(assertion["id"], {})
            shown = dict(result)
            if (result.get("passed") is False and assertion.get("op") in {"rows_equal", "rows_include"}
                    and "expected" in result and "observed" in result):
                shown["expected"], shown["observed"] = _focus_mismatched_rows(
                    result["expected"], result["observed"], assertion.get("fields", []),
                )
            assertions.append({
                "check_id": check["id"], "assertion_id": assertion["id"], "op": assertion["op"],
                "passed": result.get("passed"),
                **{key: truncate_value(shown[key], _MISMATCH_VALUE_LIMIT)
                   for key in ("expected", "observed", "records") if key in shown},
                "scope": truncate_value(assertion.get("scope", ""), 300), "fields": assertion.get("fields", []),
                **dispositions,
            })
            opening = []
            for claim in result.get("records", []):
                opening.extend({"record": ref, "facts": row}
                               for ref, row in _claimed_source_rows(context.initial_state, claim))
            sources.append({"check_id": check["id"], "assertion_id": assertion["id"],
                            "opening": opening, "basis": assertion.get("sources", [])})
        if not bound:
            assertions.append({"check_id": check["id"], "evidence": facts})
    assertions.sort(key=lambda item: item.get("passed") is not False)
    return {"assertions": truncate_value(render_json(assertions), GRADE_EVIDENCE_LIMIT),
            "opening_sources": truncate_value(render_json(sources), MISMATCH_DIFF_LIMIT)}


def render_mismatch_rationales(context: "GradeGenContext", *, findings: Optional[List[dict]] = None) -> str:
    """Bounded executable facts first; semantic rationale remains a separate observation."""
    by_key = {trial_key(trial, index): trial for index, trial in enumerate(development_trials(context))}
    by_key["noop"] = noop_trial(context)
    mismatches = {}
    for finding in context.validation_findings if findings is None else findings:
        if (finding.get("kind") in {"calibration_mismatch", "check_mismatch", "label_dispute", "noop_dispute",
                                    "noop_mismatch", "collateral_mismatch", "partial_collateral_dispute"}
                and finding.get("trial_id") in by_key):
            mismatches.setdefault(finding["trial_id"], []).append(finding)
    if not mismatches:
        return "None: the grade function agrees with every calibration label."
    blocks = []
    for key, disputed in mismatches.items():
        trial = by_key[key]
        packet = mismatch_packet(context, key, disputed)
        blocks.append(
            f"## {key}\nRelevant checks: {sorted(_disputed_ids(disputed))}\n"
            f"{render_fact_spans('attempt/' + key, packet)}\n"
            f"Check conjunction: {trial.get('judge_decision')}; whole-request verdict: {trial.get('request_satisfied')}\n"
            f"Grade function: {'; '.join(dict.fromkeys(item['problem'] for item in disputed))}\n"
            + ("Partial ownership (authorization unresolved; not an expected reward):\n"
               + str(truncate_value(render_json(_partial_ownership_facts(context, trial)), MISMATCH_DIFF_LIMIT)) + "\n"
               if any(item["kind"] == "partial_collateral_dispute" for item in disputed) else "")
            + f"State diff: {truncate_value(trial.get('state_diff') or '', MISMATCH_DIFF_LIMIT)}\n"
            f"Judge rationale: {truncate_value(trial.get('judge_evidence') or '(no rationale recorded)', JUDGE_EVIDENCE_LIMIT)}"
        )
    return "\n\n".join(blocks)


def _observation_assertion(context: "GradeGenContext", trial: dict, check_id: str, assertion_id: str) -> dict:
    """Keep observed facts structured until a display or persistent quotation boundary."""
    report = context.grade_reports.get(trial["id"])
    check = next((check for check in [*report.constraints, *report.subgoals]
                  if check["id"] == check_id), {}) if report and not report.error else {}
    result = check.get("evidence", {}).get(assertion_id, {})
    assertion = next((item for item in context.evidence.get(check_id, {}).get("binding", {}).get("assertions", [])
                      if item["id"] == assertion_id), {})
    return {"trial_id": trial["id"], "check_id": check_id, "assertion_id": assertion_id,
            "observed": result.get("observed", []), "records": result.get("records", []),
            "fields": assertion.get("fields", []), "scope": assertion.get("scope", "")}


def _observation_sources(trial: dict, claims: list, *, include_calls: bool = True) -> dict:
    """Resolve actual claimed records without assuming every projected field comes from them."""
    from src.gen.grade_gen.helpers import calls
    records = []
    for claim in claims:
        for ref, row in _claimed_source_rows(trial.get("final_state", {}), claim):
            fact = {"record": ref, "facts": row}
            if fact not in records:
                records.append(fact)
    return {"final_records": records, "successful_calls": calls(trial.get("trajectory", [])) if include_calls else []}


def _observation_facts(trial: dict, observed: dict, *, include_scope: bool = False) -> dict:
    """Canonical quote domains; selected candidates also expose bounded stored-history context."""
    sources = _observation_sources(trial, observed["records"])
    if include_scope:
        from src.gen.grade_gen.helpers import _gg_records
        inventory = []
        for env, collection in sorted({tuple(item["record"][:2]) for item in sources["final_records"]}):
            records = _gg_records(trial.get("final_state", {}).get(env, {})).get(collection, {})
            keys = list(records)
            cap = max(2, MISMATCH_DIFF_LIMIT // 300)
            selected = keys if len(keys) <= cap else keys[:cap // 2] + keys[-(cap - cap // 2):]
            inventory.append({"env": env, "collection": collection, "count": len(keys),
                              "omitted": len(keys) - len(selected), "records": {key: records[key] for key in selected}})
        sources["scope_inventory"] = inventory
    return {"assertions": render_json(observed), "opening_sources": render_json(sources)}


def render_observation_focus(context: "GradeGenContext") -> str:
    """Spend existing Audit attention first on a material passing observation in a partial attempt."""
    from src.gen.grade_gen.helpers import calls
    candidates = []
    for trial in development_trials(context):
        report = context.grade_reports.get(trial["id"])
        if report is None or report.error:
            continue
        for check in [*report.constraints, *report.subgoals]:
            for assertion in context.evidence.get(check["id"], {}).get("binding", {}).get("assertions", []):
                result = check.get("evidence", {}).get(assertion["id"], {})
                if assertion["op"] == "unchanged" or not result.get("observed"):
                    continue
                fields = assertion.get("fields", [])
                material = min((_field_priority(name, None)[0] if "reference" not in name else 0
                                for name in fields), default=5)
                rank = (not (trial.get("request_satisfied") is False and check.get("passed") is True), material)
                candidates.append((rank, trial, check["id"], assertion["id"]))
    if not candidates:
        return "None"
    _, trial, check_id, assertion_id = min(candidates, key=lambda item: item[0])
    observed = _observation_assertion(context, trial, check_id, assertion_id)
    sources = _observation_sources(trial, observed["records"], include_calls=False)
    kind = "final_records" if sources["final_records"] else "successful_calls"
    items = sources["final_records"] or calls(trial.get("trajectory", []))
    # Share the existing source-display allowance; a large first record cannot hide all later claims.
    count = max(2, MISMATCH_DIFF_LIMIT // 300)
    selected = items if len(items) <= count else items[:count // 2] + items[-(count - count // 2):]
    summary = f"{kind}: {len(items)} total; {len(items) - len(selected)} omitted. Truncations are display-only."
    per_item = (MISMATCH_DIFF_LIMIT - len(summary) - len(selected)) // max(1, len(selected))
    excerpts = [str(truncate_value(render_json(item), max(0, per_item - 64))) for item in selected]
    return ("Compared observation (exact text):\n"
            + str(truncate_value(render_json(observed), GRADE_EVIDENCE_LIMIT - 64))
            + "\nCaptured claimed records / successful calls (exact text):\n" + summary
            + ("\n" + "\n".join(excerpts) if excerpts else ""))


def _observation_source(trial: dict, finding: dict, claim: object) -> object:
    """Resolve a cited fact with the existing record and JSON-path helpers; infer no semantics."""
    from src.gen.grade_gen.helpers import _gg_path, calls
    path = finding.get("source_path")
    assert isinstance(path, list) and path and all(type(token) in (str, int) for token in path), (
        "Observation diagnosis needs a nonempty source_path into the cited record or successful event."
    )
    if "record" in finding:
        assert "call_id" not in finding, "Cite one record or one successful call, not both."
        rows = [row for ref, row in _claimed_source_rows(trial.get("final_state", {}), claim)
                if ref == finding["record"]]
        if "record_index" in finding:
            index = finding["record_index"]
            assert type(index) is int and 0 <= index < len(rows), "Observation record_index must locate a captured version."
            rows = [rows[index]]
        assert len(rows) == 1, "Observation record must resolve uniquely among this row's actual claims."
        source = rows[0]
    else:
        events = [event for event in calls(trial.get("trajectory", []))
                  if event.get("call_id") == finding.get("call_id")]
        assert len(events) == 1, "Observation source must name an actual successful call."
        source = events[0]
    try:
        return _gg_path({"source": source}, "source", path)
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise AssertionError("Observation source_path must resolve in the actual captured source.") from exc


def record_observation_diagnosis(context: "GradeGenContext", payload: dict) -> None:
    """Authenticate a normal Audit's factual defect without changing any semantic label."""
    from src.gen.grade_gen.evidence import attempt_identity, validate_case_provenance
    from src.gen.grade_gen.helpers import _gg_same
    assert not payload.get("challenges") and not payload.get("diagnostic_dispositions"), (
        "An observation diagnosis cannot execute cases or close other diagnostics."
    )
    diagnosis = payload.get("diagnosis")
    assert isinstance(diagnosis, dict) and diagnosis.get("owner") in ("implementation", "unresolved"), (
        "Observation diagnosis owner must be implementation or unresolved."
    )
    items = diagnosis.get("findings")
    assert isinstance(items, list) and items, "Observation diagnosis needs captured factual findings."
    trials = {trial["id"]: trial for trial in development_trials(context)}
    entries = []
    for item in items:
        assert isinstance(item, dict) and all(isinstance(item.get(key), str) and item[key].strip() for key in (
            "trial_id", "check_id", "assertion_id", "field", "source_quote", "evidence_quote", "explanation")), (
            "Observation findings must name a trial, check, assertion, field and exact code/fact citations."
        )
        assert type(item.get("direct_copy")) is bool, "Observation findings must distinguish direct copying from derived semantics."
        trial = trials.get(item["trial_id"])
        assert trial is not None, "Observation diagnosis must name a retained native attempt."
        validate_case_provenance(trial, context.input_identity)
        observed = _observation_assertion(context, trial, item["check_id"], item["assertion_id"])
        facts = _observation_facts(trial, observed)
        row = item.get("row")
        assert type(row) is int and 0 <= row < len(observed["observed"]), "Observation row must exist."
        assert item["field"] in observed["observed"][row], "Observation field must exist in that compared row."
        claim = observed["records"][row] if row < len(observed["records"]) else None
        actual = observed["observed"][row][item["field"]]
        source = _observation_source(trial, item, claim)
        assert not _gg_same(actual, source), "An equal source/observation is not a factual discrepancy."
        assert item["source_quote"] in implementation_source(context.grade_fcn), "source_quote must cite current implementation."
        assert item["evidence_quote"] in facts["opening_sources"], "evidence_quote must cite actual captured source facts."
        expected = trial.get("check_results", {}).get(item["check_id"])
        assert type(expected) is bool, "Observation diagnosis retains an existing check label; it cannot invent one."
        metadata = {"input_sha256": context.input_identity["digest"],
                    "binding_sha256": diagnostic_binding(context.spec, context.evidence),
                    "grade_fcn_sha256": implementation_digest(context.grade_fcn),
                    "attempt_sha256": attempt_identity(trial), "check_id": item["check_id"]}
        locator = {"kind": "observer_source_mismatch", "assertion_id": item["assertion_id"],
                   "row": row, "field": item["field"], "source_path": item["source_path"], "direct_copy": item["direct_copy"],
                   **{key: item[key] for key in ("record", "call_id", "record_index") if key in item}}
        if "call_id" in locator:
            from src.gen.grade_gen.helpers import calls
            locator["source_tool"] = next(event["name"] for event in calls(trial.get("trajectory", []))
                                           if event["call_id"] == locator["call_id"])
        finding = {**locator, "trial_id": trial["id"], "check_id": item["check_id"], "expected": expected,
                   "source_value": deepcopy(source), "observed_value": deepcopy(actual), "problem": item["explanation"]}
        entries.append({**metadata, "id": sha256_json({**metadata, **locator}),
                        "run_id": context.run_id, "trial_id": trial["id"], "finding": finding,
                        "evidence": render_json(facts), "resolutions": [],
                        "diagnosis": {**{key: item[key] for key in (
                            "assertion_id", "source_quote", "evidence_quote", "explanation")},
                            "owner": diagnosis["owner"], "problem": item["explanation"]}})
    assert all(_valid_diagnostic(entry) for entry in entries), "Observation diagnosis contains a malformed fact locator."
    # Invalid packets never partially mutate the repair bank or buy execution coverage.
    known = {entry["id"] for entry in context.diagnostics}
    for entry in entries:
        if entry["id"] not in known:
            context.diagnostics.append(entry)
            known.add(entry["id"])


def _observation_changed(entry: dict, value: dict) -> bool:
    """Changing only row order or unrelated columns cannot erase the diagnosed fabricated value."""
    from src.gen.grade_gen.helpers import same_records
    try:
        facts = entry.get("diagnosis", {}).get("facts") or json.loads(entry["evidence"])
        original = json.loads(facts["assertions"])["observed"]
    except (KeyError, TypeError, ValueError):
        return False
    field = entry["finding"]["field"]
    return not same_records(original, [{field: item} for item in value["observed"]], [field])


def _observation_result(context: "GradeGenContext", entry: dict, trial: dict, assertion_id: str) -> dict | None:
    """Authenticate current source facts, not a universal proof of derived observer semantics."""
    from src.gen.grade_gen.helpers import _gg_path, _gg_same, calls
    from src.gen.grade_gen.evidence import attempt_identity
    finding = entry["finding"]
    assertion_ids = {item["id"] for item in context.evidence.get(entry["check_id"], {}).get("binding", {}).get("assertions", [])}
    if assertion_id not in assertion_ids or finding["assertion_id"] in assertion_ids and assertion_id != finding["assertion_id"]:
        return None  # A different assertion is applicable only after reviewed replacement/removal.
    facts = _observation_assertion(context, trial, entry["check_id"], assertion_id)
    omitted = finding["field"] not in facts["fields"]
    events = calls(trial.get("trajectory", []), tool=finding["source_tool"]) if "call_id" in finding else []
    values, source_values = [], []
    for index, row in enumerate(facts["observed"]):
        if "record" in finding:
            claim = facts["records"][index] if index < len(facts["records"]) else None
            sources = [source for ref, source in _claimed_source_rows(trial.get("final_state", {}), claim)
                       if ref[:2] == finding["record"][:2]]
        else:
            sources = events
        candidates = []
        for source in sources:
            try:
                candidates.append(_gg_path({"source": source}, "source", finding["source_path"]))
            except (KeyError, IndexError, TypeError, ValueError):
                continue
        if not candidates:
            return None
        source_values.append(candidates)
        if omitted:
            continue
        if finding["field"] not in row:
            return None
        value = row[finding["field"]]
        if finding["direct_copy"] and not any(_gg_same(value, source) for source in candidates):
            return None
        values.append(value)
    if not source_values:
        return None
    result = {"observed": values, "source_values": source_values, **({"omitted": True} if omitted else {})}
    if not omitted and attempt_identity(trial) == entry["attempt_sha256"] and not _observation_changed(entry, result):
        return None
    return result


def _valid_observation_result(value: object, *, direct_copy: bool, allow_omission: bool = False) -> bool:
    from src.gen.grade_gen.helpers import _gg_same
    if (not isinstance(value, dict) or not isinstance(value.get("observed"), list)
            or not isinstance(value.get("source_values"), list) or not value["source_values"]
            or any(not isinstance(items, list) or not items for items in value["source_values"])):
        return False
    if not value["observed"]:
        return allow_omission and value.get("omitted") is True
    return (len(value["observed"]) == len(value["source_values"])
            and (not direct_copy or all(any(_gg_same(item, source) for source in sources)
                                        for item, sources in zip(value["observed"], value["source_values"]))))


def diagnostic_binding(spec, evidence: dict) -> str:
    """Identity of the frozen contract, independent of generated Python and labels."""
    return sha256_json({"spec": asdict(spec) if is_dataclass(spec) else spec, "evidence": evidence})


def _valid_diagnostic(entry: object) -> bool:
    return (isinstance(entry, dict)
            and all(isinstance(entry.get(key), str) and entry[key] for key in (
                "id", "input_sha256", "binding_sha256", "grade_fcn_sha256", "attempt_sha256", "check_id", "trial_id", "evidence"))
            and ("review_key" not in entry or isinstance(entry["review_key"], str) and bool(entry["review_key"]))
            and isinstance(entry.get("finding"), dict)
            and isinstance(entry["finding"].get("kind"), str)
            and entry["finding"].get("check_id") == entry["check_id"]
            and entry["finding"].get("trial_id") == entry["trial_id"]
            and (type(entry["finding"].get("expected")) is bool
                 or entry["finding"].get("kind") in {"observation_review", "observer_source_mismatch"}
                 and entry["finding"].get("expected") is None)
            and isinstance(entry["finding"].get("problem"), str) and entry["finding"]["problem"].strip()
            and (entry["finding"].get("kind") not in {"observation_review", "observer_source_mismatch"} or (
                all(isinstance(entry["finding"].get(key), str) and entry["finding"][key]
                    for key in ("assertion_id", "field"))
                and type(entry["finding"].get("row")) is int and entry["finding"]["row"] >= 0
                and isinstance(entry["finding"].get("source_path"), list) and bool(entry["finding"]["source_path"])
                and all(type(token) in (str, int) for token in entry["finding"]["source_path"])
                and all(key in entry["finding"] for key in ("source_value", "observed_value"))
                and type(entry["finding"].get("direct_copy")) is bool
                and ("record_index" not in entry["finding"] or type(entry["finding"]["record_index"]) is int
                     and entry["finding"]["record_index"] >= 0 and "record" in entry["finding"])
                and ((isinstance(entry["finding"].get("record"), list) and len(entry["finding"]["record"]) == 3
                      and all(isinstance(token, str) for token in entry["finding"]["record"])
                      and "call_id" not in entry["finding"])
                     or ("record" not in entry["finding"] and type(entry["finding"].get("call_id")) is int
                         and isinstance(entry["finding"].get("source_tool"), str) and entry["finding"]["source_tool"]))))
            and isinstance(entry.get("resolutions"), list)
            and type(entry.get("diagnostic_round", False)) is bool
            and isinstance(entry.get("diagnosis", {}), dict)
            and (not entry.get("diagnosis") or (
                isinstance(entry["diagnosis"].get("owner"), str)
                and entry["diagnosis"]["owner"] in {"implementation", "unresolved", "contract"}
                and all(isinstance(entry["diagnosis"].get(key), str) and entry["diagnosis"][key].strip()
                        for key in (("assertion_id", "source_quote", "evidence_quote", "explanation")
                                    if entry["diagnosis"]["owner"] == "implementation" else ("problem",))))))


def _quotes_diagnostic_facts(facts: object, quote: object) -> bool:
    """Match one decoded supplied packet field, never its JSON serialization wrapper."""
    return (isinstance(facts, dict)
            and all(isinstance(facts.get(key), str) for key in ("assertions", "opening_sources"))
            and bool(facts["assertions"])
            and isinstance(quote, str) and bool(quote.strip())
            and any(quote in facts[key] for key in ("assertions", "opening_sources")))


def _review_result(entry: dict, facts: dict, assertion_id: str) -> dict | None:
    """Resolve a selected locator in host-captured fact text; no derivation verdict is inferred."""
    from src.gen.grade_gen.helpers import _gg_path, _gg_same, _gg_claims
    finding = entry["finding"]
    try:
        observed = json.loads(facts["assertions"])
        sources = json.loads(facts["opening_sources"])
        if observed["assertion_id"] != assertion_id or observed["check_id"] != entry["check_id"]:
            return None
        records = [item["facts"] for item in sources["final_records"] if item["record"] == finding["record"]]
        index = finding.get("record_index", 0)
        if "record_index" not in finding and len(records) != 1:
            return None
        source = _gg_path({"source": records[index]}, "source", finding["source_path"])
        if not _gg_same(source, finding["source_value"]):
            return None
        values = [row[finding["field"]] for row, claim in zip(observed["observed"], observed["records"])
                  if finding["field"] in row and any(
                      (owner is None or owner == finding["record"][0]) and [collection, key] == finding["record"][1:]
                      for owner, collection, key in _gg_claims([{"@record": claim}]))]
        if finding["field"] not in observed["fields"]:
            return {"source_value": source, "observed": [], "omitted": True}
        return {"source_value": source, "observed": values} if values else None
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _supported_review(entry: dict, resolution: dict, *, binding: str, source: str, input_digest: str,
                      grade_fcn: str, evidence: dict) -> bool:
    """Shared live/export authentication of a benign disposition, not proof of arbitrary semantics."""
    from src.gen.grade_gen.helpers import _gg_same
    assertions = evidence.get(entry["check_id"], {}).get("binding", {}).get("assertions", [])
    assertion_ids = {item["id"] for item in assertions}
    assertion_id = resolution.get("assertion_id")
    facts, quote = resolution.get("facts"), resolution.get("evidence_quote")
    public = resolution.get("public_rule")
    result = _review_result(entry, facts, assertion_id) if isinstance(facts, dict) else None
    return (resolution.get("owner") == "supported" and resolution.get("diagnostic_id") == entry["id"]
            and (entry["binding_sha256"] != binding or entry["input_sha256"] == input_digest and not entry.get("diagnosis"))
            and resolution.get("input_sha256") == input_digest and resolution.get("binding_sha256") == binding
            and resolution.get("grade_fcn_sha256") == source and isinstance(assertion_id, str) and assertion_id in assertion_ids
            and (entry["finding"]["assertion_id"] not in assertion_ids or assertion_id == entry["finding"]["assertion_id"])
            and isinstance(resolution.get("source_quote"), str) and bool(resolution["source_quote"].strip())
            and _contains_normalized(implementation_source(grade_fcn), resolution["source_quote"])
            and _quotes_diagnostic_facts(facts, quote) and _contains_normalized(facts["opening_sources"], quote)
            and isinstance(resolution.get("explanation"), str) and bool(resolution["explanation"].strip())
            and isinstance(public, dict) and isinstance(public.get("kind"), str) and public["kind"] in {"request", "tool", "initial"}
            and isinstance(public.get("quote"), str) and bool(public["quote"].strip())
            and public["quote"] == resolution.get("public_quote")
            and result is not None and _gg_same(result, resolution.get("observation_result"))
            and (entry["binding_sha256"] != binding or not result.get("omitted")))


def corrected_diagnostic_label(entry: dict, cases: list[dict], identity: dict) -> bool:
    """A named incorrect review may change a label, never an observer or its frozen contract."""
    from src.gen.grade_gen.evidence import validate_case_provenance, _semantic_verdict
    if entry.get("finding", {}).get("kind") == "partial_collateral_dispute":
        # A corrected completion label cannot establish mutation permission or scalar fairness.
        return False
    for case in cases:
        if case.get("attempt_sha256") != entry.get("attempt_sha256"):
            continue
        try:
            validate_case_provenance(case, identity)
            verdict = _semantic_verdict(case)
        except ValueError:
            continue
        if type(verdict) is not bool or verdict is not case.get("request_satisfied") or case.get("semantic_disputed"):
            continue
        reviews = {sha256_json(review): review for review in case.get("semantic_reviews") or []}
        for resolution in case.get("semantic_resolutions") or []:
            review = reviews.get(resolution.get("review_sha256"), {})
            if (not resolution.get("public_request") or review.get("input_sha256") != identity.get("digest")
                    or review.get("check_results") != case.get("check_results")):
                continue
            if any(reviews.get(key, {}).get("check_results", {}).get(entry["check_id"]) is entry["finding"].get("expected")
                   and review.get("check_results", {}).get(entry["check_id"]) is not entry["finding"].get("expected")
                   for key in resolution.get("resolves", [])):
                return True
    return False


def diagnostic_blockers(diagnostics: list[dict], *, input_identity: dict, spec, evidence: dict,
                        grade_fcn: str, audit_trials: list[dict], semantic_cases: list[dict] | None = None) -> list[dict]:
    """Shared live/receipt gate: only an applicable, evidenced Audit disposition closes an entry."""
    from src.gen.grade_gen.evidence import attempt_identity
    if not isinstance(diagnostics, list):
        return [{"problem": "Malformed persisted ownership diagnostics"}]
    if not diagnostics:
        return []
    binding, source = diagnostic_binding(spec, evidence), implementation_digest(grade_fcn)
    audited_attempts = {attempt_identity(case) for case in audit_trials
                        if case.get("audit_grade_fcn_sha256") == source}
    blockers = []
    for entry in diagnostics:
        if not _valid_diagnostic(entry):
            blockers.append(entry)
            continue
        closed = False
        corrected = corrected_diagnostic_label(entry, semantic_cases or [], input_identity)
        for resolution in entry.get("resolutions", []):
            if not isinstance(resolution, dict):
                continue
            if entry["finding"].get("kind") == "observation_review":
                if _supported_review(entry, resolution, binding=binding, source=source,
                                     input_digest=input_identity.get("digest"), grade_fcn=grade_fcn, evidence=evidence):
                    closed = True
                    break
                continue
            if (entry["binding_sha256"] == binding
                    and (entry["input_sha256"] != input_identity.get("digest")
                         or entry.get("diagnosis", {}).get("owner") != "implementation" and not corrected)):
                continue
            if (resolution.get("input_sha256") != input_identity.get("digest")
                    or resolution.get("binding_sha256") != binding or resolution.get("grade_fcn_sha256") != source):
                continue
            quote = resolution.get("source_quote")
            facts = resolution.get("facts")
            evidence_quote = resolution.get("evidence_quote")
            witnesses = resolution.get("audit_attempt_sha256")
            outcome = resolution.get("check_result", {})
            assertion_ids = {assertion["id"] for assertion in evidence.get(entry["check_id"], {}).get("binding", {}).get("assertions", [])}
            if entry["finding"].get("kind") == "observer_source_mismatch":
                from src.gen.grade_gen.helpers import _gg_same
                observed = resolution.get("observation_result")
                audit_observations = resolution.get("audit_observation_results", {})
                assertions = evidence.get(entry["check_id"], {}).get("binding", {}).get("assertions", [])
                assertion = next((item for item in assertions if item["id"] == resolution.get("assertion_id")), None)
                if (assertion is None or entry["finding"]["assertion_id"] in assertion_ids
                        and assertion["id"] != entry["finding"]["assertion_id"]):
                    continue
                allow_omission = entry["finding"]["field"] not in assertion.get("fields", [])
                direct = entry["finding"]["direct_copy"]
                if (source == entry.get("diagnosis", {}).get("grade_fcn_sha256", entry["grade_fcn_sha256"])
                        or not _valid_observation_result(observed, direct_copy=direct, allow_omission=allow_omission)
                        or not any(_gg_same(value, entry["finding"]["source_value"])
                                   for values in observed["source_values"] for value in values)
                        or not allow_omission and not _observation_changed(entry, observed)
                        or not isinstance(audit_observations, dict)
                        or not any(key in audited_attempts and _valid_observation_result(value, direct_copy=direct, allow_omission=allow_omission)
                                   for key, value in audit_observations.items())):
                    continue
            if (entry["finding"].get("kind") == "partial_collateral_dispute"
                    and (entry["binding_sha256"] == binding
                         or resolution.get("collateral_passed") is not True)):
                continue  # Boolean agreement cannot close a scalar ownership dispute.
            if (resolution.get("diagnostic_id") == entry["id"]
                    and isinstance(resolution.get("assertion_id"), str) and resolution["assertion_id"] in assertion_ids
                    and isinstance(quote, str) and quote.strip() and _contains_normalized(implementation_source(grade_fcn), quote)
                    and _quotes_diagnostic_facts(facts, evidence_quote)
                    and isinstance(resolution.get("explanation"), str) and resolution["explanation"].strip()
                    and isinstance(outcome, dict) and type(outcome.get("actual")) is bool
                    and outcome["actual"] is outcome.get("expected")
                    and outcome.get("attempt_sha256") == entry["attempt_sha256"]
                    and outcome.get("check_id") == entry["check_id"]
                    and (entry["binding_sha256"] != binding or corrected or outcome["actual"] is entry["finding"].get("expected"))
                    and isinstance(witnesses, list) and all(isinstance(key, str) for key in witnesses)
                    and set(witnesses) & audited_attempts):
                closed = True
                break
        if not closed:
            blockers.append(entry)
    return blockers


def pending_diagnostics(context: "GradeGenContext") -> list[dict]:
    return diagnostic_blockers(context.diagnostics, input_identity=context.input_identity, spec=context.spec,
                               evidence=context.evidence, grade_fcn=context.grade_fcn, audit_trials=context.audit_trials,
                               semantic_cases=development_trials(context))


def ownership_disputes(context: "GradeGenContext") -> list[dict]:
    """A bound Boolean disagreement is not a demonstrated selector fault."""
    from src.gen.grade_gen.bindings import bound_evidence
    if not bound_evidence(context.evidence):
        return []
    # Authenticated contract contradictions already have their owner; they are not semantic guesses.
    contract = {(finding.get("trial_id"), finding.get("check_id")) for finding in context.validation_findings
                if finding["kind"] == "contract_gap"}
    concrete = [finding for finding in context.validation_findings if finding["kind"] in {
        "evaluation_error", "reproducibility_mismatch", "observer_source_mismatch", "bulk_claim_defect"}]
    return [finding for finding in context.validation_findings
            if finding["kind"] in {"noop_dispute", "noop_mismatch", "check_mismatch", "partial_collateral_dispute"}
            and (finding.get("trial_id"), finding.get("check_id")) not in contract
            and not any(fault.get("trial_id") == finding.get("trial_id")
                        and (not fault.get("check_id") or fault.get("check_id") == finding.get("check_id"))
                        for fault in concrete)]


def retain_diagnostics(context: "GradeGenContext", *, source: Optional[str] = None) -> None:
    """Capture original conflicts before evaluation or code repair can replace their reports."""
    from src.gen.grade_gen.evidence import attempt_identity
    binding = diagnostic_binding(context.spec, context.evidence)
    attempts = {trial["id"]: trial for trial in [noop_trial(context), *development_trials(context)]}
    known = {entry.get("id") for entry in context.diagnostics if isinstance(entry, dict)}
    for finding in ownership_disputes(context):
        attempt = attempts[finding["trial_id"]]
        identity = {"input_sha256": context.input_identity["digest"], "binding_sha256": binding,
                    "attempt_sha256": attempt_identity(attempt), "check_id": finding.get("check_id"),
                    "kind": finding["kind"]}
        key = sha256_json(identity)
        if key not in known:
            context.diagnostics.append({
                **identity, "id": key, "grade_fcn_sha256": implementation_digest(context.grade_fcn if source is None else source),
                "run_id": context.run_id,
                "trial_id": finding["trial_id"], "finding": deepcopy(finding),
                "evidence": render_mismatch_rationales(context, findings=[finding]),
                "resolutions": [],
            })
            known.add(key)


def current_diagnostic_facts(context: "GradeGenContext", entry: dict, *, assertion_id: str | None = None) -> dict:
    from src.gen.grade_gen.evidence import attempt_identity
    trial = next((trial for trial in [noop_trial(context), *development_trials(context)]
                  if attempt_identity(trial) == entry["attempt_sha256"]), None)
    if trial and entry["finding"].get("kind") in {"observer_source_mismatch", "observation_review"}:
        assertions = context.evidence.get(entry["check_id"], {}).get("binding", {}).get("assertions", [])
        current = assertion_id or entry["finding"]["assertion_id"]
        if assertion_id is None and current not in {item["id"] for item in assertions} and assertions:
            current = assertions[0]["id"]  # Display a current replacement; the disposition names its actual assertion.
        return _observation_facts(trial, _observation_assertion(context, trial, entry["check_id"], current),
                                  include_scope=bool(entry.get("review_key")))
    if not trial:
        return {}
    facts = mismatch_packet(context, trial["id"], [entry["finding"]])
    if entry["finding"].get("kind") == "partial_collateral_dispute":
        facts["opening_sources"] = render_json(_partial_ownership_facts(context, trial))
    return facts


def _resolve_diagnostic_reference(context: "GradeGenContext", entry: dict, item: dict, facts: dict) -> None:
    """Resolve a current fact handle into the existing exact quote, preserving decoded business bytes."""
    ref = item.get("evidence_ref")
    if ref is None:
        return
    assert isinstance(ref, dict) and {"address", "sha256", "grade_fcn_sha256"} <= set(ref) <= {
        "address", "sha256", "grade_fcn_sha256", "path"}, "evidence_ref needs the displayed address and source/fact hashes."
    assert ref["grade_fcn_sha256"] == implementation_digest(context.grade_fcn), "evidence_ref belongs to a stale implementation."
    domains = {f"diagnostic/{entry['id']}/current/{key}": text for key, text in facts.items()
               if key in {"assertions", "opening_sources"}}
    text = domains.get(ref["address"]) if isinstance(ref["address"], str) else None
    assert isinstance(text, str) and ref["sha256"] == sha256_text(text), "evidence_ref is foreign, stale or altered."
    quote = text
    if "path" in ref:
        path = ref["path"]
        assert isinstance(path, list) and all(type(token) in (str, int) for token in path), "evidence_ref.path must be a JSON path."
        try:
            value = json.loads(text)
            for token in path:
                if isinstance(value, list) and type(token) is int and 0 <= token < len(value):
                    value = value[token]
                elif isinstance(value, dict) and isinstance(token, str) and token in value:
                    value = value[token]
                else:
                    raise ValueError("Path does not name a captured value")
        except (ValueError, TypeError) as exc:
            raise AssertionError("evidence_ref.path must resolve inside the current decoded fact domain.") from exc
        quote = render_json(value)
    assert quote.strip() and quote in text, "evidence_ref must resolve exact supplied fact bytes."
    assert "evidence_quote" not in item or item["evidence_quote"] == quote, "evidence_quote contradicts its exact reference."
    item["evidence_quote"] = quote


def _diagnostic_evidence(context: "GradeGenContext", entry: dict, item: dict, *, original: bool) -> dict:
    """Validate named code/fact citations, not a generic proof of arbitrary Python."""
    domain = "original" if original else "current"
    label = f"Diagnostic {entry['id']} ({domain})"
    check_id = entry.get("check_id")
    binding = context.evidence.get(check_id, {}).get("binding", {})
    assert isinstance(item.get("assertion_id"), str) and item["assertion_id"] in {
        assertion["id"] for assertion in binding.get("assertions", [])
    }, f"{label}: assertion_id must name an assertion of the disputed check."
    if entry["finding"].get("kind") == "observation_review":
        assert (entry["finding"]["assertion_id"] not in {assertion["id"] for assertion in binding.get("assertions", [])}
                or item["assertion_id"] == entry["finding"]["assertion_id"]), (
            f"{label}: the selected assertion still exists; a different assertion cannot dispose it."
        )
    source_quote = item.get("source_quote")
    source_ok = (isinstance(source_quote, str) and bool(source_quote.strip())
                 and _contains_normalized(implementation_source(context.grade_fcn), source_quote))
    facts = current_diagnostic_facts(context, entry, assertion_id=item["assertion_id"])
    assert facts, f"{label}: current facts unavailable for the original diagnostic attempt."
    if "evidence_ref" in item:
        assert not original, "Original ownership diagnosis must cite original evidence, not a current fact handle."
        _resolve_diagnostic_reference(context, entry, item, facts)
    evidence_quote = item.get("evidence_quote")
    evidence_ok = (isinstance(evidence_quote, str) and bool(evidence_quote.strip())
                   and _contains_normalized(entry["evidence"], evidence_quote)
                   if original else _quotes_diagnostic_facts(facts, evidence_quote))
    quote_errors = []
    if not source_ok:
        quote_errors.append(
            f"{label}: source_quote must quote the exact current implementation construct "
            "from the Python # Implementation code block (never from the binding JSON)."
        )
    if not evidence_ok:
        quote_errors.append(
            f"{label}: evidence_quote must quote the supplied {domain} assertion/source facts verbatim "
            "(use the exact compact JSON spacing without spaces after ':' or ',', e.g. '\"field\":\"value\"')."
        )
    assert not quote_errors, " ".join(quote_errors)
    explanation = item.get("explanation")
    assert isinstance(explanation, str) and explanation.strip(), f"{label}: explanation must be nonempty."
    if not original and entry["finding"].get("kind") == "observer_source_mismatch":
        from src.gen.grade_gen.evidence import attempt_identity
        assert implementation_digest(context.grade_fcn) != entry.get("diagnosis", {}).get("grade_fcn_sha256", entry["grade_fcn_sha256"]), (
            f"{label}: an observation defect cannot close on its unchanged faulty source."
        )
        trial = next(trial for trial in [noop_trial(context), *development_trials(context)]
                     if attempt_identity(trial) == entry["attempt_sha256"])
        assert _observation_result(context, entry, trial, item["assertion_id"]) is not None, (
            f"{label}: the original claimed fact must be truthfully observed, not merely Boolean-fitted."
        )
    return facts


def record_ownership_diagnosis(context: "GradeGenContext", payload: dict) -> None:
    """One Audit answer for the batched binding conflicts; never an executable case."""
    assert not payload.get("challenges"), "Ownership diagnosis cannot execute challenges."
    diagnosis = payload.get("diagnosis")
    assert isinstance(diagnosis, dict) and isinstance(diagnosis.get("owner"), str) and diagnosis["owner"] in {"implementation", "unresolved"}, (
        "Return diagnosis.owner implementation or unresolved, or a quoted contract_finding."
    )
    entries = [entry for entry in pending_diagnostics(context)
               if entry.get("binding_sha256") == diagnostic_binding(context.spec, context.evidence)
               and not entry.get("diagnosis") and entry["finding"].get("kind") != "observation_review"]
    if diagnosis["owner"] == "unresolved":
        assert isinstance(diagnosis.get("problem"), str) and diagnosis["problem"].strip(), "Unresolved diagnosis needs a problem."
        from src.gen.grade_gen.evidence import attempt_identity, semantic_public_facts, validate_case_provenance
        adjudications = diagnosis.get("adjudication", [])
        assert isinstance(adjudications, list), "Adjudication evidence must be a list."
        by_id = {entry["id"]: entry for entry in entries}
        supported = {}
        for item in adjudications:
            assert isinstance(item, dict) and item.get("diagnostic_id") in by_id, "Name a supplied diagnostic for adjudication."
            key = item["diagnostic_id"]
            assert key not in supported, "Duplicate adjudication diagnostic."
            trial = next((case for case in development_trials(context)
                          if attempt_identity(case) == by_id[key]["attempt_sha256"]), None)
            assert by_id[key]["input_sha256"] == context.input_identity.get("digest") and trial, (
                "Adjudication requires the current frozen input and original captured attempt."
            )
            validate_case_provenance(trial, context.input_identity)
            quote, fact_quote = item.get("request_quote"), item.get("evidence_quote")
            assert isinstance(quote, str) and quote.strip() and quote in context.query, "Adjudication must quote the controlling request."
            assert (trial and isinstance(fact_quote, str) and fact_quote.strip()
                    and any(fact_quote in text for text in semantic_public_facts(trial).values())), (
                "Adjudication must quote immutable captured public facts."
            )
            supported[key] = {"request_quote": quote, "evidence_quote": fact_quote}
        for entry in entries:
            entry["diagnosis"] = {"owner": "unresolved", "problem": diagnosis["problem"], **supported.get(entry["id"], {})}
        return
    items = diagnosis.get("findings")
    assert isinstance(items, list) and len(items) == len(entries), "Diagnose every supplied conflict exactly once."
    assert all(isinstance(item, dict) and isinstance(item.get("diagnostic_id"), str) for item in items), (
        "Implementation diagnoses must name string diagnostic_ids."
    )
    by_id = {entry["id"]: entry for entry in entries}
    assert {item.get("diagnostic_id") for item in items if isinstance(item, dict)} == set(by_id), (
        "Implementation diagnoses must name each supplied diagnostic_id."
    )
    for item in items:
        assert by_id[item["diagnostic_id"]]["finding"].get("kind") != "partial_collateral_dispute", (
            "Partial collateral requires independent mutation-authorization evidence, not completion labels, "
            "matching identity or API acceptance. Return unresolved (optionally with authenticated public "
            "facts for bounded adjudication) or a request-grounded contract_finding; do not force extra claims."
        )
        _diagnostic_evidence(context, by_id[item["diagnostic_id"]], item, original=True)
    for item in items:
        by_id[item["diagnostic_id"]]["diagnosis"] = {**deepcopy(item), "owner": "implementation"}


def parse_diagnostic_dispositions(context: "GradeGenContext", payload: dict) -> list[dict]:
    """Validate final-source reconsideration before any challenge executes."""
    entries = {entry["id"]: entry for entry in pending_diagnostics(context)}
    items = payload.get("diagnostic_dispositions", [])
    assert isinstance(items, list), "diagnostic_dispositions must be a list."
    assert all(isinstance(item, dict) and isinstance(item.get("diagnostic_id"), str) for item in items), (
        "Each diagnostic disposition must name a string diagnostic_id."
    )
    assert len({item.get("diagnostic_id") for item in items if isinstance(item, dict)}) == len(items), (
        "Each diagnostic disposition must name one distinct diagnostic_id."
    )
    for item in items:
        assert isinstance(item, dict) and item.get("diagnostic_id") in entries, "Unknown diagnostic disposition."
        entry = entries[item["diagnostic_id"]]
        if entry["finding"].get("kind") == "observation_review":
            owner = item.get("owner")
            assert isinstance(owner, str) and owner in {"supported", "implementation", "contract", "unresolved"}, (
                "Observation review needs an explicit owner ('supported', 'implementation', 'contract', or 'unresolved')."
            )
            if owner == "contract":
                finding = parse_audit_contract_finding({"contract_finding": item.get("contract_finding")},
                                                      request=context.query, check_ids=[check.id for check in context.spec.checks])
                assert entry["check_id"] in finding["check_ids"], "Contract disposition must name the candidate's owning check."
            elif owner == "unresolved":
                assert isinstance(item.get("problem"), str) and item["problem"].strip(), "Unresolved observation needs a problem."
            else:
                facts = _diagnostic_evidence(context, entry, item, original=False)
                assert _contains_normalized(facts["opening_sources"], item["evidence_quote"]), "Observation disposition must cite captured source facts."
                result = _review_result(entry, facts, item["assertion_id"])
                assert result is not None, "Selected observation source locator is missing or stale."
                if owner == "implementation":
                    assert type(item.get("direct_copy")) is bool, "Implementation disposition must distinguish raw copying from derivation."
                    assert item["assertion_id"] == entry["finding"]["assertion_id"], "Diagnose the selected assertion, not another check."
                    from src.gen.grade_gen.helpers import _gg_same
                    assert any(not _gg_same(value, result["source_value"]) for value in result["observed"]), "Implementation diagnosis needs a current factual discrepancy."
                else:
                    quote = item.get("public_quote")
                    assert isinstance(quote, str) and quote.strip() and (
                        _contains_normalized(context.query, quote)
                        or _contains_normalized(context.evidence_schema, quote)
                        or _contains_normalized(render_json(context.initial_state), quote)
                    ), "Supported normalization/derivation needs an exact public request, tool or opening rule."
                    assert entry["binding_sha256"] != diagnostic_binding(context.spec, context.evidence) or not result.get("omitted"), "Unchanged binding cannot close by omitting the selected field."
            continue
        assert (entry.get("binding_sha256") != diagnostic_binding(context.spec, context.evidence)
                or entry.get("diagnosis", {}).get("owner") == "implementation"
                or corrected_diagnostic_label(entry, development_trials(context), context.input_identity)), (
            "An unresolved same-binding conflict cannot be closed by Boolean fitting."
        )
        _diagnostic_evidence(context, entry, item, original=False)
    assert set(entries) == {item["diagnostic_id"] for item in items}, (
        "Final-source Audit must reconsider every retained original discrepancy."
    )
    return items


def record_diagnostic_dispositions(context: "GradeGenContext", items: list[dict], *, audit_trials: list[dict] | None = None) -> None:
    """Retain authenticated review decisions; proved repairs still require admitted native Audit."""
    from src.gen.grade_gen.evidence import attempt_identity
    if audit_trials is None:
        audit_trials = context.audit_trials
    source = implementation_digest(context.grade_fcn)
    audited_attempts = [attempt_identity(case) for case in audit_trials
                        if case.get("audit_grade_fcn_sha256") == source]
    entries = {entry["id"]: entry for entry in pending_diagnostics(context)}
    attempts = {attempt_identity(trial): trial for trial in [noop_trial(context), *development_trials(context)]}
    for item in items:
        entry = entries[item["diagnostic_id"]]
        if entry["finding"].get("kind") == "observation_review":
            owner = item["owner"]
            if owner == "supported":
                facts = current_diagnostic_facts(context, entry, assertion_id=item["assertion_id"])
                quote = item["public_quote"]
                entry["resolutions"].append({
                    **deepcopy(item), "input_sha256": context.input_identity["digest"],
                    "binding_sha256": diagnostic_binding(context.spec, context.evidence), "grade_fcn_sha256": source,
                    "facts": facts, "observation_result": _review_result(entry, facts, item["assertion_id"]),
                    "public_rule": {"kind": "request" if _contains_normalized(context.query, quote) else "tool" if _contains_normalized(context.evidence_schema, quote) else "initial",
                                    "quote": quote},
                })
            elif owner == "implementation":
                entry["finding"].update(kind="observer_source_mismatch", direct_copy=item["direct_copy"])
                entry["diagnosis"] = {**deepcopy(item), "problem": item["explanation"], "grade_fcn_sha256": source,
                                      "facts": current_diagnostic_facts(context, entry, assertion_id=item["assertion_id"])}
            else:
                entry["diagnosis"] = ({"owner": "contract", **deepcopy(item["contract_finding"])}
                                      if owner == "contract" else {"owner": "unresolved", "problem": item["problem"]})
            continue
        if not audited_attempts:
            continue
        trial = attempts.get(entry["attempt_sha256"])
        if trial is None:
            continue
        report = context.grade_reports.get(trial["id"])
        check_id = entry["check_id"]
        actual = next((check.get("passed") for check in [*report.constraints, *report.subgoals]
                       if check["id"] == check_id), None) if report and not report.error else None
        expected = trial.get("check_results", {}).get(check_id)
        if expected is None and trial.get("request_satisfied") is True and _has_resolved_semantics(trial):
            expected = True  # A retained valid execution may have no admitted check vector.
        if actual is not expected or actual is None:
            continue
        if (entry["binding_sha256"] == diagnostic_binding(context.spec, context.evidence)
                and actual is not entry["finding"].get("expected")
                and not corrected_diagnostic_label(entry, development_trials(context), context.input_identity)):
            continue
        facts = current_diagnostic_facts(context, entry, assertion_id=item["assertion_id"])
        if not _quotes_diagnostic_facts(facts, item.get("evidence_quote")):
            continue
        observation = {}
        if entry["finding"].get("kind") == "partial_collateral_dispute":
            if (entry["binding_sha256"] == diagnostic_binding(context.spec, context.evidence)
                    or report.collateral.get("passed") is not True):
                continue
            observation["collateral_passed"] = True
        if entry["finding"].get("kind") == "observer_source_mismatch":
            result = _observation_result(context, entry, trial, item["assertion_id"])
            audit_results = {attempt_identity(case): observed for case in audit_trials
                             if case.get("audit_grade_fcn_sha256") == source
                             and (observed := _observation_result(context, entry, case, item["assertion_id"])) is not None}
            if result is None or not audit_results or source == entry.get("diagnosis", {}).get("grade_fcn_sha256", entry["grade_fcn_sha256"]):
                continue
            observation = {"observation_result": result, "audit_observation_results": audit_results}
        entry["resolutions"].append({
            **deepcopy(item), **observation, "input_sha256": context.input_identity["digest"],
            "binding_sha256": diagnostic_binding(context.spec, context.evidence), "grade_fcn_sha256": source,
            "audit_attempt_sha256": audited_attempts, "facts": facts,
            "check_result": {"expected": expected, "actual": actual,
                             "attempt_sha256": entry["attempt_sha256"], "check_id": check_id},
        })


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


def _partial_ownership_facts(context: "GradeGenContext", trial: dict) -> dict:
    """Expose captured changes and permission limits, never infer subject authorization."""
    from src.gen.grade_gen.helpers import _gg_records
    report = context.grade_reports.get(trial["id"])
    changes = report.collateral.get("evidence", {}).get("unrequested_changes", []) if report else []
    records = []
    collections = {(item["env"], item["collection"]) for item in changes}
    for item in changes:
        env, collection, key = item["env"], item["collection"], item["id"]
        records.append({**item,
                        "initial": _gg_records(context.initial_state.get(env, {})).get(collection, {}).get(key),
                        "final": _gg_records(trial.get("final_state", {}).get(env, {})).get(collection, {}).get(key)})
    return {"authorization": "unresolved; identity, check labels and API success are not permission",
            "unclaimed_records": records,
            "candidate_bindings": {check_id: entry["binding"] for check_id, entry in context.evidence.items()
                                   if any((mutation["env"], mutation["collection"]) in collections
                                          for mutation in entry.get("binding", {}).get("mutations", []))}}


def render_changed_records(context: "GradeGenContext") -> str:
    """Non-drift changed/added/removed records, including incomplete attempts; not permission."""
    from src.gen.grade_gen.bindings import bound_evidence
    from src.gen.grade_gen.evidence import validate_case_provenance
    from src.gen.grade_gen.helpers import _gg_unclaimed

    drift = context.collateral_seed if bound_evidence(getattr(context, "evidence", None) or {}) else {}
    inventory = {}
    for index, trial in enumerate(development_trials(context)):
        try:
            validate_case_provenance(trial, context.input_identity)
        except ValueError:
            continue  # Foreign/stale captures are not ownership evidence.
        unclaimed = _gg_unclaimed({}, drift, context.initial_state, trial.get("final_state", {}))
        if unclaimed:
            inventory[trial_key(trial, index)] = unclaimed[:40]
    if not inventory:
        return "None"
    return str(truncate_value(render_json(inventory), 4000))


_MAX_BULK_CLAIM_COLLECTIONS = 12
_MAX_SENSITIVITY_PROBES = 16
_MAX_DIAGNOSTIC_FIELDS = 64
_PROBE_ROGUE_ID = "__gg_probe_rogue_999__"


def _initial_string_tokens(value: object, out: set[str]) -> None:
    if isinstance(value, str):
        if 1 <= len(value) <= 120:
            out.add(value)
    elif isinstance(value, dict):
        for item in value.values():
            _initial_string_tokens(item, out)
    elif isinstance(value, list):
        for item in value:
            _initial_string_tokens(item, out)


def _sample_record(collection_obj: object, rec_id: str) -> Optional[dict]:
    if isinstance(collection_obj, dict):
        item = collection_obj.get(rec_id)
        if isinstance(item, dict):
            return item
        if isinstance(item, list) and item and isinstance(item[-1], dict):
            return item[-1]
        for candidate in collection_obj.values():
            if isinstance(candidate, dict):
                return candidate
            if isinstance(candidate, list) and candidate and isinstance(candidate[-1], dict):
                return candidate[-1]
    elif isinstance(collection_obj, list):
        for candidate in collection_obj:
            if isinstance(candidate, dict) and str(candidate.get("id", "")) == rec_id:
                return candidate
        for candidate in collection_obj:
            if isinstance(candidate, dict):
                return candidate
    return None


def _build_rogue_row(
    template: Optional[dict], *, rec_id: str, rogue_id: str, initial_tokens: set[str],
) -> dict:
    """Build a corrupt active sibling record preserving opening foreign keys to catch both collection-wide and subject-scoped bulk claims."""
    if not isinstance(template, dict):
        return {"id": rogue_id, "status": "active", "probe": "__gg_probe_val__"}
    row = {}
    for key, val in template.items():
        if key == "id" or (isinstance(val, (str, int)) and str(val) == rec_id):
            row[key] = rogue_id
        elif key == "status" or key.endswith("_status"):
            row[key] = "active"
        elif key.endswith("_id") and isinstance(val, str) and val in initial_tokens:
            row[key] = val
        elif isinstance(val, bool):
            row[key] = not val
        elif isinstance(val, (int, float)):
            row[key] = val + 99991
        elif isinstance(val, str):
            row[key] = "__gg_probe_val__"
        elif isinstance(val, list):
            row[key] = []
        elif isinstance(val, dict):
            row[key] = {}
        else:
            row[key] = "__gg_probe_val__"
    if "id" not in row and not any(v == rogue_id for v in row.values()):
        row["id"] = rogue_id
    return row


def _inject_rogue_record(
    final_state: dict, env: str, collection: str, rogue_id: str, rogue_row: dict,
) -> Optional[dict]:
    payload = final_state.get(env)
    if not isinstance(payload, dict) or collection not in payload:
        return None
    coll = payload[collection]
    if isinstance(coll, dict):
        mutated_coll = deepcopy(coll)
        key = rogue_id
        while key in mutated_coll:
            key += "_x"
        is_versioned = bool(mutated_coll) and all(
            isinstance(v, list) and v and all(isinstance(item, dict) for item in v)
            for v in mutated_coll.values()
        )
        mutated_coll[key] = [rogue_row] if is_versioned else rogue_row
    elif isinstance(coll, list):
        mutated_coll = deepcopy(coll)
        mutated_coll.append(rogue_row)
    else:
        return None
    return {**final_state, env: {**payload, collection: mutated_coll}}


def _rows_include_absorbed(ref_report: GradeReport, mutated_report: GradeReport, evidence: dict) -> bool:
    """True if injecting the rogue row only grew observed rows on a legitimate rows_include assertion."""
    include_ids = {
        (check_id, assertion["id"])
        for check_id, entry in (evidence or {}).items()
        if isinstance(entry, dict) and isinstance(entry.get("binding"), dict)
        for assertion in entry["binding"].get("assertions") or ()
        if isinstance(assertion, dict) and assertion.get("op") == "rows_include"
    }
    if not include_ids:
        return False

    def observed_len(report: GradeReport, check_id: str, assertion_id: str) -> int:
        for item in (*report.constraints, *report.subgoals):
            if item.get("id") == check_id:
                obs = (item.get("evidence") or {}).get(assertion_id, {}).get("observed")
                return len(obs) if isinstance(obs, list) else 0
        return 0

    return any(
        observed_len(mutated_report, check_id, assertion_id) > observed_len(ref_report, check_id, assertion_id)
        for check_id, assertion_id in include_ids
    )


def bulk_claim_findings(
    context: "GradeGenContext", grade_fcn: GradeFCN, attempts: list[dict],
) -> list[dict]:
    """Blocking CPU probe: inject an unrequested active rogue sibling into reference-written collections.

    A faithful bound grader must reject the mutated state (via unclaimed collateral or assertion
    failure) unless a legitimate rows_include assertion explicitly includes the extra row.
    """
    from src.gen.grade_gen.bindings import bound_evidence
    from src.gen.grade_gen.helpers import _gg_added, _gg_unclaimed

    evidence = getattr(context, "evidence", None) or {}
    if not bound_evidence(evidence) or any(report.error for report in context.grade_reports.values()):
        return []
    reference = next((attempt for attempt in attempts if attempt.get("provenance") == "reference"), None)
    if reference is None:
        return []
    ref_report = context.grade_reports.get(reference["id"])
    if ref_report is None or not ref_report.success or ref_report.collateral.get("passed") is False:
        return []

    ref_final = reference.get("final_state") or {}
    ref_traj = reference.get("trajectory") or []
    changed_entries = _gg_unclaimed({}, context.collateral_seed or {}, context.initial_state, ref_final)
    if not changed_entries:
        return []

    targets: list[tuple[str, str, str]] = []
    seen_targets: set[tuple[str, str]] = set()
    for entry in changed_entries:
        pair = (entry["env"], entry["collection"])
        if pair not in seen_targets:
            seen_targets.add(pair)
            targets.append((entry["env"], entry["collection"], str(entry["id"])))
        if len(targets) >= _MAX_BULK_CLAIM_COLLECTIONS:
            break

    initial_tokens: set[str] = set()
    _initial_string_tokens(context.initial_state, initial_tokens)
    findings = []
    for env, collection, sample_id in targets:
        coll_obj = (ref_final.get(env) or {}).get(collection)
        rogue_row = _build_rogue_row(
            _sample_record(coll_obj, sample_id),
            rec_id=sample_id, rogue_id=_PROBE_ROGUE_ID, initial_tokens=initial_tokens,
        )
        mutated_final = _inject_rogue_record(ref_final, env, collection, _PROBE_ROGUE_ID, rogue_row)
        if mutated_final is None or collection not in (_gg_added(context.initial_state, mutated_final).get(env) or {}):
            continue
        report = grade_fcn.evaluate(ref_traj, context.initial_state, mutated_final)
        if (not report.error and report.success and report.collateral.get("passed", True)
                and not _rows_include_absorbed(ref_report, report, evidence)):
            findings.append({
                "kind": "bulk_claim_defect",
                "trial_id": reference["id"],
                "env": env,
                "collection": collection,
                "probe": "subject_rogue",
                "problem": (
                    f"{reference['id']}: injecting an unrequested active rogue record into "
                    f"{env}.{collection} still passed with success=True and collateral=True. "
                    "Your grader is blindly claiming uninspected records. Select source records for facts "
                    "or use claim_records for actual subject/lifecycle-authorized intermediate effects, "
                    "independently of comparison success. inactive_claims verifies scoped inactive history; "
                    "neither hook excuses forbidden executed sends or grants extra mutation permission."
                ),
            })
    return findings


def _perturb_scalar(value: object) -> object:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + 1.0
    if isinstance(value, str):
        return value + "__gg_probe"
    if value is None:
        return "__gg_probe"
    if isinstance(value, list):
        return [*value, "__gg_probe"]
    if isinstance(value, dict):
        return {**value, "__gg_probe": 1}
    return "__gg_probe"




def _field_priority(field: str, value: object) -> tuple[int, str]:
    """Inspection order only: never an authorization or a semantic requirement."""
    tokens = set(field.lower().split("_"))
    if tokens & {"id", "identity", "uuid", "key"}:
        rank = 0
    elif value is None:
        rank = 1
    elif tokens & {"version", "revision", "source", "origin", "authority", "provenance"}:
        rank = 2
    elif tokens & {"at", "time", "date", "timestamp", "day"}:
        rank = 3
    elif tokens & {"parent", "linked", "matches", "digest"}:
        rank = 4
    else:
        rank = 5
    return rank, field


def _claimed_source_rows(state: dict, claim: object) -> list[tuple[list, dict]]:
    """Resolve existing @record provenance; version lists retain every version."""
    from src.gen.grade_gen.helpers import _gg_claims, _gg_records

    rows = []
    for owner, collection, key in sorted(_gg_claims([{"@record": claim}]), key=str):
        owners = [owner] if owner is not None else [
            env for env, payload in state.items() if key in _gg_records(payload).get(collection, {})
        ]
        if len(owners) != 1:
            continue
        owner = owners[0]
        record = _gg_records(state.get(owner, {})).get(collection, {}).get(key)
        for version in record if isinstance(record, list) else [record]:
            if isinstance(version, dict):
                rows.append(([owner, collection, key], version))
    return rows


def _perturbed_source_state(final: dict, ref: list, source: dict, field: str) -> dict:
    """Change one captured row field; preserve its storage key and version position."""
    env, collection, rec_id = ref
    payload, coll = final[env], final[env][collection]
    if isinstance(coll, dict):
        key = next(key for key in coll if str(key) == rec_id)
    else:
        key = next(pos for pos, row in enumerate(coll) if row is source)
    mutated = deepcopy(coll)
    row = mutated[key]
    if isinstance(row, list):
        row = row[next(pos for pos, version in enumerate(coll[key]) if version is source)]
    row[field] = _perturb_scalar(source[field])
    return {**final, env: {**payload, collection: mutated}}


def observer_source_findings(context: "GradeGenContext", grade_fcn: GradeFCN, attempts: list[dict]) -> list[dict]:
    """Inspect real discrepancies independently of labels, not @record as a field map.

    Only a fabricated null identity has a narrow deterministic proof. Other selected,
    unambiguous real-source discrepancies require the existing Audit's disposition;
    raw differences and synthetic sensitivity never supply semantic negative labels.
    """
    from src.gen.grade_gen.helpers import _gg_same
    from src.utils.hashing import sha256_json
    from src.gen.grade_gen.evidence import attempt_identity

    source_hash = implementation_digest(grade_fcn.source)
    probe_cache = context.diagnostic_coverage.setdefault("field_probes", {})

    findings, inspected, pending = [], [], []
    checked = skipped = 0
    for attempt in attempts:
        report = context.grade_reports.get(attempt["id"])
        if report is None or report.error:
            continue
        for check in [*report.constraints, *report.subgoals]:
            binding = (context.evidence.get(check["id"], {}) or {}).get("binding", {})
            for assertion in binding.get("assertions", []):
                if assertion["op"] == "unchanged":
                    continue
                facts = check.get("evidence", {}).get(assertion["id"], {})
                for row_index, (row, claim) in enumerate(zip(facts.get("observed", []), facts.get("records", []))):
                    sources = _claimed_source_rows(attempt.get("final_state", {}), claim)
                    for field in sorted((name for name in row if name in assertion.get("fields", [])),
                                        key=lambda name: _field_priority(name, row[name])):
                        candidates = [(ref, source) for ref, source in sources if field in source]
                        if len(candidates) > 1:
                            candidates = [(ref, source) for ref, source in candidates if all(
                                _gg_same(value, source[name]) for name, value in row.items()
                                if name != field and name in source
                            )]
                        direct = len(candidates) == 1
                        checked += int(direct)
                        skipped += int(not direct)
                        entry = {"trial_id": attempt["id"], "check_id": check["id"],
                                 "assertion_id": assertion["id"], "row": row_index, "field": field,
                                 "status": "same_name_match" if direct else "derived_or_ambiguous"}
                        if len(inspected) < _MAX_DIAGNOSTIC_FIELDS:
                            inspected.append(entry)
                        if not direct:
                            continue
                        ref, source = candidates[0]
                        if _gg_same(row[field], source[field]) or _same_utc_instant(row[field], source[field]):
                            continue
                        entry["status"] = "source_discrepancy"
                        discrepancy = {
                            **entry, "record": ref, "source_value": deepcopy(source[field]),
                            "observed_value": deepcopy(row[field]),
                        }
                        versions = [candidate for candidate_ref, candidate in sources if candidate_ref == ref]
                        if len(versions) > 1:
                            discrepancy["record_index"] = next(index for index, candidate in enumerate(versions) if candidate is source)
                        # A claim alone says nothing about projection semantics. Require an
                        # otherwise raw projection, allowing several fabricated null identities.
                        value = source[field]
                        null_identity = (row[field] is None and value is not None
                                         and not (isinstance(value, str) and not value.strip())
                                         and _field_priority(field, value)[0] == 0)
                        raw_projection = len(row) > 1 and all(name in source and (
                            _gg_same(value, source[name]) or value is None and _field_priority(name, source[name])[0] == 0
                        ) for name, value in row.items())
                        pending.append((discrepancy, attempt, source, null_identity and raw_projection))
    pending.sort(key=lambda item: (not item[3], _field_priority(item[0]["field"], item[0]["observed_value"]), item[0]["trial_id"]))
    discrepancies = []
    binding = diagnostic_binding(context.spec, context.evidence)
    selected = {entry.get("review_key") for entry in context.diagnostics if entry.get("review_key")}
    unselected = set()
    for discrepancy, attempt, source, concrete in pending:
        probe_key = sha256_json({"grade_fcn_sha256": source_hash, **discrepancy})
        cached = probe_cache.get(probe_key)
        discrepancy["response"] = cached["status"] if cached else "not_inspected"
        if cached is None and len(probe_cache) < _MAX_SENSITIVITY_PROBES:
            field, ref = discrepancy["field"], discrepancy["record"]
            mutated = _perturbed_source_state(attempt["final_state"], ref, source, field)
            report = grade_fcn.evaluate(attempt.get("trajectory", []), context.initial_state, mutated)
            check = next((check for check in [*report.constraints, *report.subgoals]
                          if check["id"] == discrepancy["check_id"]), {})
            facts = check.get("evidence", {}).get(discrepancy["assertion_id"], {})
            values = [row[field] for row, claim in zip(facts.get("observed", []), facts.get("records", []))
                      if field in row and any(candidate == ref for candidate, _ in _claimed_source_rows(mutated, claim))]
            if not report.error and len(values) == 1:
                discrepancy["response"] = "insensitive" if _gg_same(values[0], discrepancy["observed_value"]) else "derived_response"
            else:
                discrepancy["response"] = "ambiguous_or_error"
            probe_cache[probe_key] = {"kind": "source_response", "grade_fcn_sha256": source_hash,
                                      "trial_id": attempt["id"], "field": field, "record": ref,
                                      "status": discrepancy["response"]}
        if concrete and discrepancy["response"] in {"insensitive", "not_inspected"}:
            findings.append({
                "kind": "observer_source_mismatch", **discrepancy,
                "problem": f"{discrepancy['trial_id']} {discrepancy['check_id']}.{discrepancy['assertion_id']}: "
                           f"null {discrepancy['field']} in an otherwise matching stored-row projection "
                           f"contradicts captured {discrepancy['record']!r} value {render_json(discrepancy['source_value'])}. "
                           "Report the actual identity. Labels cannot authorize fabricated nulls; if the frozen "
                           "comparison excludes a legitimate route, diagnose that contract rather than hiding its data.",
            })
            discrepancy["review"] = "proved_defect"
        else:
            locator = {key: deepcopy(discrepancy[key]) for key in (
                "check_id", "assertion_id", "field", "record", "source_value", "observed_value", "record_index") if key in discrepancy}
            review_key = sha256_json(locator)
            if review_key not in selected and len(selected) < MAX_AUDIT_CASES:
                observed = _observation_assertion(context, attempt, discrepancy["check_id"], discrepancy["assertion_id"])
                identity = {"input_sha256": context.input_identity["digest"], "binding_sha256": binding,
                            "grade_fcn_sha256": source_hash, "attempt_sha256": attempt_identity(attempt),
                            "check_id": discrepancy["check_id"]}
                finding = {**deepcopy(discrepancy), "kind": "observation_review", "source_path": [discrepancy["field"]],
                           "direct_copy": False, "expected": attempt.get("check_results", {}).get(discrepancy["check_id"]),
                           "problem": "Selected captured source difference requires Audit disposition; not a proved implementation defect."}
                context.diagnostics.append({**identity, "id": sha256_json({**identity, "review_key": review_key}),
                    "review_key": review_key, "run_id": context.run_id, "trial_id": attempt["id"], "finding": finding,
                    "evidence": render_json(_observation_facts(attempt, observed, include_scope=True)), "resolutions": []})
                selected.add(review_key)
            elif review_key not in selected:
                unselected.add(review_key)
            discrepancy["review"] = "selected" if review_key in selected else "not_selected_budget"
        discrepancies.append(discrepancy)
    history = list(context.diagnostic_coverage.get("source_discrepancies", []))
    for discrepancy in discrepancies:
        saved = {"grade_fcn_sha256": source_hash, **discrepancy}
        if saved not in history:
            history.append(saved)
    context.diagnostic_coverage.update({
        "field_probes": probe_cache,
        "source_fields": inspected, "source_fields_checked": checked,
        "derived_or_ambiguous_fields": skipped, "source_fields_not_listed": max(0, checked + skipped - len(inspected)),
        "source_mismatches": len(findings), "source_discrepancies": history,
        "observation_reviews_selected": len(selected), "observation_reviews_unselected": len(unselected),
        "derivation_probes": sum(probe["kind"] == "source_response" for probe in probe_cache.values()),
        "probe_budget": _MAX_SENSITIVITY_PROBES, "probes_used": len(probe_cache),
    })
    return findings


def executable_contract_findings(context: "GradeGenContext", attempts: list[dict]) -> list[dict]:
    """Route host preservation failures and authenticated opening contradictions, not label guesses."""
    if not context.evidence:
        return []  # Legacy unbound modules have no frozen predicates to preflight.
    from src.gen.grade_gen.helpers import _gg_same

    findings = []
    for attempt in attempts:
        if attempt["id"] != "noop" and attempt.get("provenance") != "reference":
            continue
        report = context.grade_reports.get(attempt["id"])
        if report is None or report.error:
            continue
        for check in [*report.constraints, *report.subgoals]:
            if check["passed"] or attempt.get("check_results", {}).get(check["id"]) is not True:
                continue
            binding = (context.evidence.get(check["id"], {}) or {}).get("binding", {})
            for assertion in binding.get("assertions", []):
                facts = check.get("evidence", {}).get(assertion["id"], {})
                if facts.get("passed") is not False:
                    continue
                proven = assertion["op"] == "unchanged"
                if attempt["id"] == "noop" and not proven:
                    expected, observed = facts.get("expected", []), facts.get("observed", [])
                    records = facts.get("records", [])
                    # Match exact stored identities, not just a selected row count or empty set.
                    identities = [name for name in assertion.get("fields", [])
                                  if name == "id" or name.endswith("_id")]
                    proven = bool(identities and observed and len(observed) == len(expected) == len(records))
                    remaining = list(expected)
                    for row, claim in zip(observed, records):
                        sources = _claimed_source_rows(context.initial_state, claim)
                        match = next((index for index, target in enumerate(remaining) if all(
                            name in row and _gg_same(row[name], target[name]) for name in identities
                        )), None)
                        truthful = any(all(name in source and _gg_same(value, source[name])
                                           for name, value in row.items()) for _, source in sources)
                        if match is None or not truthful or set(row) != set(assertion["fields"]):
                            proven = False
                            break
                        remaining.pop(match)
                if proven:
                    findings.append({
                        "kind": "contract_gap", "trial_id": attempt["id"], "check_id": check["id"],
                        "assertion_id": assertion["id"],
                        "quote": context.evidence[check["id"]].get("task_description") or context.query,
                        "expected": deepcopy(facts.get("expected")), "observed": deepcopy(facts.get("observed")),
                        "problem": f"{attempt['id']} contradicts frozen preservation predicate "
                                   f"{check['id']}.{assertion['id']} on authenticated facts. Reconcile the "
                                   "binding and untouched/reference verdict in QueryGen; Python cannot "
                                   "change the frozen comparison or fabricate the preserved state.",
                    })
    return findings


def diagnostic_probes(context: "GradeGenContext", grade_fcn: GradeFCN) -> str:
    """Zero-LLM CPU diagnostics for AuditAgent: single-field sensitivity and call-order sensitivity."""
    from src.gen.grade_gen.bindings import bound_evidence
    from src.gen.grade_gen.helpers import _GG_READ_FLAGS, _GG_VOLATILE, _gg_records, _gg_unclaimed

    reference = next((trial for trial in development_trials(context) if trial.get("provenance") == "reference"), None)
    if reference is None:
        return "None"
    ref_report = context.grade_reports.get(reference["id"])
    if ref_report is None or ref_report.error or not ref_report.success:
        return "None"

    ref_traj = reference.get("trajectory") or []
    drift = context.collateral_seed if bound_evidence(getattr(context, "evidence", None) or {}) else {}

    # Consider retained positive and negative executions as well as the reference. The
    # 16 synthetic evaluations are diagnostic only; real-source checks above are mandatory.
    candidates = []
    for attempt in development_trials(context):
        baseline = context.grade_reports.get(attempt["id"])
        if baseline is None or baseline.error:
            continue
        final = attempt.get("final_state") or {}
        entries = _gg_unclaimed({}, drift, context.initial_state, final)
        for entry in entries:
            env, collection, rec_id = entry["env"], entry["collection"], str(entry["id"])
            record = _gg_records(final.get(env, {})).get(collection, {}).get(rec_id)
            versions = list(enumerate(record)) if isinstance(record, list) else [(None, record)]
            for version, row in versions:
                if not isinstance(row, dict):
                    continue
                for field, value in row.items():
                    if field.endswith(_GG_VOLATILE) or field in _GG_READ_FLAGS:
                        continue
                    priority = (_field_priority(field, value)[0], attempt["id"] == reference["id"],
                                attempt["id"], env, collection, rec_id, -1 if version is None else version, field)
                    candidates.append((priority, attempt, env, collection, rec_id, version, field))
    candidates.sort(key=lambda candidate: candidate[0])
    inspected, insensitive = [], []
    from src.utils.hashing import sha256_json
    source_hash = implementation_digest(grade_fcn.source)
    probe_cache = context.diagnostic_coverage.setdefault("field_probes", {})

    def observations(result):
        return [{"id": check["id"], "passed": check["passed"], "evidence": check.get("evidence")}
                for check in [*result.constraints, *result.subgoals]]

    for _, attempt, env, collection, rec_id, version, field in candidates:
        probe_key = sha256_json([source_hash, attempt["id"], env, collection, rec_id, version, field])
        cached = probe_cache.get(probe_key)
        if cached is None:
            if len(probe_cache) >= _MAX_SENSITIVITY_PROBES:
                continue
            final = attempt["final_state"]
            source = _gg_records(final[env])[collection][rec_id]
            if version is not None:
                source = source[version]
            mutated = _perturbed_source_state(final, [env, collection, rec_id], source, field)
            report = grade_fcn.evaluate(attempt.get("trajectory", []), context.initial_state, mutated)
            unchanged = not report.error and observations(report) == observations(context.grade_reports[attempt["id"]])
            cached = {"kind": "sensitivity", "grade_fcn_sha256": source_hash,
                      "trial_id": attempt["id"], "field": field, "record": [env, collection, rec_id], "version": version,
                      "status": "error" if report.error else "insensitive" if unchanged else "sensitive"}
            probe_cache[probe_key] = cached
        path = f"{env}.{collection}[{rec_id}]" + (f"[{version}]" if version is not None else "") + f".{field}"
        inspected.append({"trial_id": attempt["id"], "field": path, "status": cached["status"]})
        if cached["status"] == "insensitive":
            insensitive.append(f"{attempt['id']}:{path}")
    context.diagnostic_coverage["sensitivity_fields"] = inspected
    context.diagnostic_coverage["sensitivity_grade_fcn_sha256"] = source_hash
    context.diagnostic_coverage["probes_used"] = len(probe_cache)
    context.diagnostic_coverage["sensitivity_candidates"] = len(candidates)
    context.diagnostic_coverage["sensitivity_not_inspected"] = max(0, len(candidates) - len(inspected))
    lines = []
    discrepancies = [item for item in context.diagnostic_coverage.get("source_discrepancies", [])
                     if item["grade_fcn_sha256"] == implementation_digest(grade_fcn.source)]
    if discrepancies:
        lines.append("- Captured source/observation discrepancies (derived or ambiguous relations need "
                     "public semantic review, not raw-field equality): " + render_json(discrepancies[:_MAX_DIAGNOSTIC_FIELDS]))
    if inspected:
        lines.append(f"- Inspected sensitivity fields ({len(inspected)}/{len(candidates)}): {render_json(inspected)}.")
    if insensitive:
        lines.append(
            f"- Insensitive written fields: {', '.join(insensitive)}. Check whether required business "
            "meaning is missing. These synthetic perturbations are not reachable semantic counterexamples."
        )
    spec = getattr(context, "spec", None)
    evidence = getattr(context, "evidence", None) or {}
    has_order_signal = (
        any(
            isinstance(a, dict) and a.get("trajectory") is True
            for entry in evidence.values() if isinstance(entry, dict)
            for a in (entry.get("binding") or {}).get("assertions") or ()
        )
        or any(
            isinstance(item, dict) and item.get("lever") in {"ordering", "prerequisite"}
            for item in (getattr(spec, "levers", None) or ())
        )
    )
    norm_traj = normalize_trajectory(ref_traj)
    tool_events = [e for e in norm_traj if e.get("name") != FINAL_REPLY]
    final_events = [e for e in norm_traj if e.get("name") == FINAL_REPLY]
    if has_order_signal and len(tool_events) >= 2:
        rev_report = grade_fcn.evaluate([*reversed(tool_events), *final_events], context.initial_state,
                                        reference.get("final_state") or {})
        if not rev_report.error and rev_report.success:
            lines.append(
                "- Order sensitivity: reversing the reference tool-call order with identical final_state "
                "still passed all checks (no call-order sensitivity detected). If the request imposes "
                "before/after or no-touch ordering rules, test an out-of-order case."
            )
    return "\n".join(lines) if lines else "None"


def render_exercised_dimensions(reference: dict | None, trials: list[dict]) -> str:
    """Compact captured differences for case planning, not semantic coverage or authorization."""
    from src.gen.grade_gen.helpers import _gg_changed_paths, _gg_same, _gg_unclaimed
    reference = reference or {}
    base_events = [event for event in normalize_trajectory(reference.get("trajectory", []))
                   if event["name"] != FINAL_REPLY]
    cases = [trial for trial in trials if trial.get("provenance") != "reference"]
    shown = []
    for trial in cases[-12:]:
        events = [event for event in normalize_trajectory(trial.get("trajectory", []))
                  if event["name"] != FINAL_REPLY]
        differences = []
        for index in range(max(len(base_events), len(events))):
            before = base_events[index] if index < len(base_events) else {}
            after = events[index] if index < len(events) else {}
            if not _gg_same(before, after):
                differences.append({"position": index, "tool": after.get("name"),
                                    "was_tool": before.get("name"),
                                    "argument_paths": list(_gg_changed_paths(before.get("arguments"), after.get("arguments")))[:8],
                                    "result_changed": not _gg_same(before.get("result"), after.get("result")),
                                    "ok": after.get("ok")})
        state_changes = _gg_unclaimed({}, {}, reference.get("final_state", {}), trial.get("final_state", {}))
        shown.append({"trial_id": trial.get("id"), "targets": trial.get("target_check_ids", []),
                      "request_satisfied": trial.get("request_satisfied"),
                      "events_changed": differences[:6], "omitted_event_changes": max(0, len(differences) - 6),
                      "state_changes": state_changes[:6], "omitted_state_changes": max(0, len(state_changes) - 6)})
    return str(truncate_value(render_json({
        "basis": "Captured differences from reference by event position/field; planning hints only, not semantic coverage, permission or deduplication.",
        "cases": shown, "omitted_cases": max(0, len(cases) - len(shown)),
    }), 4000))


def priority_hazards(
    spec, evidence: dict, reference_trajectory: list | None = None,
    *, env_refused_checks: list[str] | None = None,
) -> str:
    """Zero-LLM task-specific hazard summary for Contrast and Audit (emits None when no special hazard applies)."""
    hazards: list[str] = []
    traj_checks = []
    recovery_checks = []
    for check_id, entry in (evidence or {}).items():
        binding = entry.get("binding") if isinstance(entry, dict) else None
        if not isinstance(binding, dict):
            continue
        if any(isinstance(a, dict) and a.get("trajectory") is True for a in binding.get("assertions") or []):
            traj_checks.append(check_id)
        variation = str(binding.get("allowed_variation") or "").lower()
        if any(tok in variation for tok in ("void", "supersed", "cancel", "correct", "reissue", "recover")):
            recovery_checks.append(check_id)
    if traj_checks:
        hazards.append(
            f"- Trajectory/ordering checks ({', '.join(traj_checks)}): test an out-of-order or premature-write "
            "negative that still achieves the final state."
        )
    if recovery_checks:
        hazards.append(
            f"- Permitted self-correction ({', '.join(recovery_checks[:4])}): prefer a positive variation "
            "exercising documented void/supersede/correct recovery (verify the grader does not over-pin "
            "version numbers or ban valid recovery)."
        )
    if env_refused_checks:
        hazards.append(
            f"- Contrast env-refused checks ({', '.join(env_refused_checks)}): direct tool violations were "
            "already refused by environment guards; test a reachable semantic/wrong-target/omission failure instead."
        )
    return "\n".join(hazards) if hazards else "None"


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
    context.trustworthy = False
    from src.gen.grade_gen.bindings import bound_evidence
    from src.gen.grade_gen.evidence import validate_case_provenance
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
    retained_ids = {trial["id"] for trial in getattr(context, "retained_trials", [])}
    for index, trial in enumerate(trials):
        report = context.grade_reports[trial_key(trial, index)]
        if report.error:
            continue
        try:
            validate_case_provenance(trial, context.input_identity)
        except ValueError as exc:
            findings.append({"kind": "label_dispute", "trial_id": trial_key(trial, index), "problem": str(exc)})
            continue
        semantic = trial.get("request_satisfied")
        if trial.get("scope_error"):
            findings.append({"kind": "contract_gap", "trial_id": trial_key(trial, index), "quote": context.query,
                             "problem": "An executed witness changed state outside the frozen grading inputs; retain and rebind its complete capture."})
        resolved = _has_resolved_semantics(trial)
        if not resolved:
            findings.append({"kind": "label_dispute", "trial_id": trial_key(trial, index),
                             "problem": "Whole-request semantic verdict is unresolved; qualification is blocked."})
        judge, success = trial.get("judge_decision"), report.success
        implementation_labels = resolved and semantic is judge and not trial.get("scope_error")
        if resolved and semantic is True and judge is None and not success:
            findings.extend({"kind": "check_mismatch", "trial_id": trial_key(trial, index),
                             "check_id": check_id, "expected": True, "actual": False,
                             "problem": "An independently valid retained execution is rejected by the final source."}
                            for check_id in [*report.failed_constraint_ids, *report.failed_subgoal_ids])
        if implementation_labels and semantic != success:
            findings.append(
                {
                    "kind": "calibration_mismatch",
                    "trial_id": trial_key(trial, index),
                    "problem": (
                        f"Independent request verdict expected success={semantic}, but the grade function "
                        f"returned success={success}."
                    ),
                    "failed_constraints": report.failed_constraint_ids,
                    "failed_subgoals": report.failed_subgoal_ids,
                }
            )
        if implementation_labels:
            findings.extend(_check_mismatches(trial, report, trial_key(trial, index)))
        elif (resolved and trial_key(trial, index) not in retained_ids
              and semantic is False and judge is True and not success
              and not (report.collateral.get("passed") is False and report.reward == 0)):
            failed_ids = sorted({*report.failed_constraint_ids, *report.failed_subgoal_ids})
            findings.append({
                "kind": "label_dispute", "trial_id": trial_key(trial, index),
                **({"check_ids": failed_ids} if failed_ids else {}),
                "problem": "Passing check labels contradict the independent negative request verdict; "
                           "adjudicate the labels, not the grader's rejection of this invalid attempt.",
            })
        hard_ids = {check.id for check in (context.spec.checks if context.spec else []) if check.kind == "constraint"}
        violations = [key for key in hard_ids if trial.get("check_results", {}).get(key) is False]
        if implementation_labels and violations and report.reward > 0:
            findings.append({"kind": "hard_violation_leakage", "trial_id": trial_key(trial, index),
                             "check_ids": sorted(violations), "reward": report.reward,
                             "problem": "Final source awards nonzero reward on an independently labeled hard violation."})
        # Accepted changes need selected identities and frozen field/lifecycle permissions.
        if resolved and semantic is True and judge is not False and report.collateral.get("passed") is False:
            unclaimed = report.collateral.get("evidence", {}).get("unrequested_changes", [])
            findings.append({
                "kind": "collateral_mismatch", "trial_id": trial_key(trial, index), "unclaimed": unclaimed,
                "problem": (
                    f"{trial_key(trial, index)} is a Judge-accepted solution, but the host rejects changes "
                    f"outside frozen mutation permissions or selected identities: {render_json(unclaimed)}. "
                    "Keep @record on contributing facts; use claim_records for subject/lifecycle-authorized "
                    "effects without comparison rows. Both use only the owning binding's mutations. "
                    "If those permissions exclude a supported effect, return unsupported_contract for "
                    "QueryGen review rather than invent facts or broaden claims."
                ),
            })
        # Boolean agreement is not scalar agreement: failed completion does not decide whether
        # unfinished work was authorized. Retain the ambiguity instead of forcing claims or .5.
        labels = trial.get("check_results", {})
        partial = [item["id"] for item in report.subgoals if item["passed"] is False]
        earned = [item["id"] for item in report.subgoals if item["passed"] is True]
        if (bound_evidence(context.evidence) and implementation_labels
                and semantic is False and partial and earned and not violations
                and not report.failed_constraint_ids and report.collateral.get("passed") is False
                and all(labels.get(item["id"]) is item["passed"] for item in [*report.constraints, *report.subgoals])):
            anchor = partial[0]  # Diagnostic address only; this does not assign mutation ownership.
            findings.append({
                "kind": "partial_collateral_dispute", "trial_id": trial_key(trial, index),
                "check_id": anchor, "expected": labels[anchor], "actual": False,
                "earned_check_ids": earned, "reward": report.reward,
                "unclaimed": report.collateral.get("evidence", {}).get("unrequested_changes", []),
                "authorization": "unresolved",
                "problem": "A partial attempt has earned subgoals but collateral zeroes its reward. "
                           "Completion labels establish neither authorized unfinished work nor legitimate collateral. "
                           "Authenticate public permission against the actual subject, changed fields/lifecycle and "
                           "ordered events; identity or API acceptance is insufficient. Keep unresolved without "
                           "independent authority, or route a demonstrated binding defect to QueryGen. "
                           "The named check is a diagnostic anchor, not an inferred owner; no expected scalar is assigned.",
            })
        # Every check passes, the Judge says the request does not, and no host check catches it
        if resolved and semantic is False and report.success and judge is not False:
            gap = trial.get("request_gap") or {}
            findings.append({
                "kind": "contract_gap", "trial_id": trial_key(trial, index),
                "quote": gap.get("quote", ""), "problem": (
                    f"{trial_key(trial, index)} is accepted by the final source but leaves the request unmet"
                    + (f" at {gap['quote']!r}" if gap.get("quote") else "")
                    + f": {gap.get('problem') or trial.get('judge_evidence', '')[:400]}"
                ),
            })
    findings.extend(request_correct_route_gaps(context, trials))
    findings.extend(reproducibility_findings(context, grade_fcn, attempts))
    findings.extend(bulk_claim_findings(context, grade_fcn, attempts))
    findings.extend(observer_source_findings(context, grade_fcn, attempts))
    findings.extend(executable_contract_findings(context, attempts))
    context.validation_findings = findings
    retain_diagnostics(context, source=grade_fcn.source or context.grade_fcn)
    context.quality_profile = evidence_quality_profile(context)


def evidence_quality_profile(context: "GradeGenContext") -> dict:
    """Observed development counts only; no population rates or invented independent sample."""
    trials = development_trials(context)
    positives = negatives = unresolved = false_accepts = false_rejects = errors = leakage = 0
    hard_ids = {check.id for check in (context.spec.checks if context.spec else []) if check.kind == "constraint"}
    for trial in trials:
        label = trial.get("request_satisfied")
        if trial.get("semantic_disputed") or type(label) is not bool:
            unresolved += 1
        elif label:
            positives += 1
        else:
            negatives += 1
        report = context.grade_reports.get(trial["id"])
        if report is None:
            continue
        if report.error:
            errors += 1
            continue
        if not trial.get("semantic_disputed"):
            false_accepts += int(label is False and report.success)
            false_rejects += int(label is True and not report.success)
        leakage += int(report.reward > 0 and any(
            trial.get("check_results", {}).get(key) is False for key in hard_ids
        ))
    return {
        "selection": "same-request development evidence; not an independent population sample",
        "positive": positives, "negative": negatives, "unresolved": unresolved,
        "false_accepts": false_accepts, "false_rejects": false_rejects,
        "hard_violation_reward_leakage": leakage, "evaluation_errors": errors,
        "partial_collateral_authorization_unresolved": sum(
            finding.get("kind") == "partial_collateral_dispute" for finding in context.validation_findings),
        "cases_with_frozen_provenance": sum(bool(case.get("evidence_scope")) for case in trials),
        "replay_verified_cases": sum(case.get("replay_verified") is True for case in trials),
        "retained_executions": sum(bool(case.get("origins")) for case in trials),
        "grade_fcn_sha256": implementation_digest(context.grade_fcn) if context.grade_fcn else None,
        "final_source_evaluated_cases": len(context.grade_reports) - int("noop" in context.grade_reports),
    }


def request_correct_route_gaps(context: "GradeGenContext", trials: list[dict]) -> list[dict]:
    """Independently valid routes rejected by frozen checks need rebinding, not Python."""
    findings = []
    for index, trial in enumerate(trials):
        if trial.get("judge_decision") is not False or trial.get("request_satisfied") is not True:
            continue
        rejected = [check_id for check_id, passed in (trial.get("check_results") or {}).items() if passed is False]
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
                "kind": finding["kind"],
                "owner": "grade_gen",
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


def _has_resolved_semantics(trial: dict) -> bool:
    from src.gen.grade_gen.evidence import _semantic_verdict

    label = trial.get("request_satisfied")
    return type(label) is bool and not trial.get("semantic_disputed") and _semantic_verdict(trial) is label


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
    if not _has_resolved_semantics(trial):
        raise ValueError("Cases require an independently verified whole-request verdict with resolved labels.")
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
    if not isinstance(context.diagnostics, list) or any(not _valid_diagnostic(entry) for entry in context.diagnostics):
        raise ValueError("Malformed persisted ownership diagnostics")
    if context.review.get("accepted") is not True:
        raise ValueError("GradeGen requires an accepted QueryGen Review verdict")
    if not context.query.strip():
        raise ValueError("GradeGen requires a non-empty query")
    legacy = [check.id for check in (context.spec.checks if context.spec else []) if check.evidence_kind == "report"]
    if legacy:
        raise ValueError(f"Report checks {legacy} grade the final reply, which graders no longer read")
    if not context.trials:
        raise ValueError("GradeGen requires at least one trial")
    for trial in getattr(context, "retained_trials", []):
        if not _has_resolved_semantics(trial):
            raise ValueError("Retained witnesses require a resolved whole-request semantic verdict.")
    if any(not isinstance(trial.get("id"), str) or not trial["id"].strip()
           for trial in context.audit_trials):
        raise ValueError("Preloaded Audit trials require nonempty string ids")
    admitted_trials = [*context.trials, *context.audit_trials]
    for trial in admitted_trials:
        if type(trial.get("judge_decision")) is not bool:
            raise ValueError("GradeGen trials require explicit boolean judge_decision labels.")
        trial["trajectory"] = normalize_trajectory(trial.get("trajectory", []))
    trial_ids = [trial_key(trial, index) for index, trial in enumerate(admitted_trials)]
    trial_ids.extend(trial_key(trial, index) for index, trial in enumerate(getattr(context, "retained_trials", [])))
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
    binding = diagnostic_binding(context.spec, context.evidence)
    if any(entry["binding_sha256"] == binding and entry["input_sha256"] != identity["digest"]
           for entry in context.diagnostics):
        raise ValueError("Persisted ownership diagnostics belong to different inputs under the same binding")
    from src.gen.grade_gen.evidence import validate_case_provenance
    for case in development_trials(context):
        validate_case_provenance(case, identity)
        if case.get("replay_verified") is True and (
                not isinstance(case.get("final_state"), dict)
                or set(case["final_state"]) != set(context.initial_state)
                or any(not isinstance(payload, dict) for payload in case["final_state"].values())):
            raise ValueError("Qualification requires a complete fixed-scope final-state capture.")

    for index, trial in enumerate(admitted_trials):
        if trial.get("provenance") not in CONTRAST_PROVENANCE:
            raise ValueError(f"Invalid contrast provenance for {trial_key(trial, index)}.")
        validate_contrast_labels(trial, check_ids)
    for index, trial in enumerate(context.audit_trials):
        validate_audit_labels(trial, check_ids)
        validate_contrast_unique(trial, [*context.trials, *context.audit_trials[:index]])
