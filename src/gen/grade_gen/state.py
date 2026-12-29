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
from src.gen.grade_gen.bindings import MAX_VARIATIONS, is_readonly_delivery_subgoal, supported_variations
from src.gen.evidence import FINAL_REPLY, final_reply_text, last_payload, normalize_trajectory
from src.utils.parser import json_error_context, strip_code_fences
from src.gen.task_contract import parse_task_spec, parse_tool_calls, quotes_request, validate_evidence

if TYPE_CHECKING:
    from src.gen.grade_gen import GradeGenContext


# Definite code defects are repaired first; non-target label disputes need independent resolution.
BLOCKING_KINDS = {"evaluation_error", "reproducibility_mismatch", "check_mismatch", "noop_dispute",
                  "noop_mismatch", "collateral_mismatch", "bulk_claim_defect"}

CONTRAST_PROVENANCE = {"reference", "near_miss", "alternative"}
MAX_AUDIT_CASES = 3 # Base Audit budget per task; each check without a near-miss adds one
QUALIFICATION_POLICY_VERSION = 5 # Realized negatives, resolved vectors, admitted final-source Audit, CPU probes
BOUND_POLICY_VERSION = 16 # Advisory routes, host-preservation coverage, scoped claims and aware instants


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
    """Checks lacking aimed negative coverage or a safe host-only preservation exemption."""
    covered = {
        check_id
        for trial in development_trials(context)
        if trial.get("judge_decision") is False and trial.get("request_satisfied") is not True
        for check_id in trial.get("target_check_ids") or []
        if trial.get("check_results", {}).get(check_id) is False
    }
    refused = set(getattr(context, "env_refused_checks", ()))
    for check in context.spec.checks:
        if check.id not in refused:
            continue
        binding = ((getattr(context, "evidence", None) or {}).get(check.id) or {}).get("binding") or {}
        branches = [binding.get("assertions", []), *binding.get("any_of", [])]
        # A public refusal is not negative evidence for an observer. Only deterministic,
        # host-owned preservation with no dynamic/trajectory obligation can waive it.
        if (check.kind == "constraint"
                and context.noop_check_results.get(check.id) is True
                and not binding.get("answer_facts")
                and all(branch and all(a.get("op") == "unchanged" and not a.get("trajectory")
                                       for a in branch) for branch in branches)):
            covered.add(check.id)
    return [check.id for check in context.spec.checks if check.id not in covered]


def _validate_covers(covers, requirements: dict) -> None:
    if not requirements and covers != []:
        raise ValueError("Frozen supported_variations is EMPTY; use covers: [] or omit covers.")
    if (not isinstance(covers, list) or any(not isinstance(target, str) for target in covers)
            or len(covers) != len(set(covers)) or not set(covers) <= set(requirements)):
        raise ValueError("Variation covers must name unique known supported variation targets (check/id).")


def uncovered_variations(context: "GradeGenContext") -> list[str]:
    trials = development_trials(context)
    references = [trial for trial in trials if trial.get("provenance") == "reference"]
    return uncovered_variation_targets(context.spec, context.evidence, references, trials)


def diagnose_uncovered_variation_targets(spec, evidence, references, cases) -> dict[str, list[str]]:
    """Return concrete reasons why each uncovered declared supported_variation was not satisfied."""
    from src.gen.grade_gen.helpers import _gg_touched, _gg_added
    requirements = supported_variations(evidence)
    if not requirements:
        return {}
    check_ids = {check.id for check in spec.checks}
    accepted, covered = [], set()
    diagnostics: dict[str, list[str]] = {target: [] for target in requirements}

    def actions(trial):
        return [json.dumps({key: event.get(key) for key in ("name", "arguments", "result")},
                           sort_keys=True) for event in normalize_trajectory(trial.get("trajectory", []))
                if event.get("name") != FINAL_REPLY]

    for trial in cases:
        if (trial.get("provenance") != "alternative" or trial.get("error")
                or trial.get("judge_decision") is not True or trial.get("request_satisfied") is not True):
            continue
        cid = trial.get("id") or "variation"
        claimed = [t for t in (trial.get("covers") or []) if isinstance(t, str) and t in requirements]
        try:
            validate_contrast_labels(trial, check_ids)
            _validate_covers(trial.get("covers", []), requirements)
        except ValueError as exc:
            for target in claimed:
                diagnostics[target].append(f"{cid} failed label/covers validation: {exc}")
            continue
        try:
            validate_contrast_unique(trial, [*references, *accepted])
        except ValueError:
            dup_of = next((other.get("id", "earlier_case") for other in [*references, *accepted]
                           if _is_duplicate_case(trial, other)), "an earlier admitted case")
            for target in claimed:
                diagnostics[target].append(
                    f"{cid} passed Judge but duplicated {dup_of}; produce a distinct route "
                    "(e.g. a different qualifying entity/option, superseding version, or discarded draft)."
                )
            continue
        executed = actions(trial)
        if not executed or not references:
            continue
        final = trial.get("final_state", {})
        if any(not (_gg_touched(reference.get("final_state", {}), final)
                    or _gg_added(reference.get("final_state", {}), final)) for reference in references):
            for target in claimed:
                diagnostics[target].append(
                    f"{cid} passed Judge but ended with the IDENTICAL stable business final_state as reference "
                    "(an in-place draft update or extra read leaves no distinct final state); "
                    "leave a distinct stable final business record/ID (e.g. discard+new draft, superseding revision, or another qualifying option)."
                )
            continue
        if any(executed == actions(reference) for reference in references):
            for target in claimed:
                diagnostics[target].append(f"{cid} has the same ordered tool/arguments/result trace as reference.")
            continue
        # Sources establish public authority, not which write must differ. Ordering and
        # upstream results can realize a route even when the final call's arguments match.
        accepted.append(trial)
        covered.update(claimed)
    return {target: diagnostics[target] for target in requirements if target not in covered}


def _is_duplicate_case(case: dict, other: dict) -> bool:
    try:
        validate_contrast_unique(case, [other])
        return False
    except ValueError:
        return True


def uncovered_variation_targets(spec, evidence, references, cases) -> list[str]:
    """Only distinct executed, independently accepted whole solutions cover declared routes."""
    return list(diagnose_uncovered_variation_targets(spec, evidence, references, cases))


def audit_count(context: "GradeGenContext") -> int:
    """Count only admitted cases tested against the current implementation."""
    digest = implementation_digest(context.grade_fcn)
    return sum(trial.get("audit_grade_fcn_sha256") == digest for trial in context.audit_trials)


def audit_polarity_counts(context: "GradeGenContext") -> tuple[int, int]:
    """Return (pass_count, fail_count) of admitted cases on the current implementation."""
    digest = implementation_digest(context.grade_fcn)
    final_trials = [trial for trial in context.audit_trials if trial.get("audit_grade_fcn_sha256") == digest]
    passed = sum(trial.get("judge_decision") is True for trial in final_trials)
    failed = sum(trial.get("judge_decision") is False for trial in final_trials)
    return passed, failed


def audited(context: "GradeGenContext") -> bool:
    return audit_count(context) > 0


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


def _strip_trailing_commas_outside_strings(text: str) -> str:
    """Remove trailing commas before `}` or `]` without altering string literals."""
    out = []
    in_string = False
    escaped = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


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
            cleaned = _strip_trailing_commas_outside_strings(text)
            candidates = [cleaned, *(cleaned.rstrip() + tail for tail in ("}", "]}", "}]}")),
                          *(text.rstrip() + tail for tail in ("}", "]}", "}]"))]
            for candidate in candidates:
                try:
                    value, _ = decoder.raw_decode(candidate)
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


def _complete_edit_prefix(value: object) -> dict:
    """Recover only whole JSON edits before a syntax error, never repair a call's arguments."""
    text = unwrap_payload(last_payload(value))
    text = text[text.find("{"):] if "{" in text else ""
    decoder = json.JSONDecoder(strict=False)
    packet = {"near_misses": {}, "variations": []}
    pos = 0

    def token(symbol):
        nonlocal pos
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if not text.startswith(symbol, pos):
            return False
        pos += len(symbol)
        return True

    def read():
        nonlocal pos
        token("")
        result, pos = decoder.raw_decode(text, pos)
        return result

    try:
        if token("{"):
            while True:
                key = read()
                if key not in ("near_misses", "variations") or not token(":"):
                    break
                keyed = key == "near_misses"
                if not token("{" if keyed else "["):
                    break
                end = "}" if keyed else "]"
                while not token(end):
                    if keyed:
                        cid = read()
                        if not isinstance(cid, str) or not token(":"):
                            return packet
                        packet[key][cid] = read()
                    else:
                        packet[key].append(read())
                    if not token(","):
                        if not token(end):
                            return packet
                        break
                if not token(","):
                    break
    except json.JSONDecodeError:
        pass
    return packet


def parse_edits(
    value: object, *, plan: List[dict], check_ids: List[str], tools: Set[str], variations: bool = True,
    supported_variations: dict | None = None, reply_graded_checks: set[str] | frozenset[str] = frozenset(),
) -> dict:
    """Resolve Contrast's near-miss and allowed-variation plan edits against the reference plan."""
    rejected = {}
    try:
        payload = parse_json_object(value, "<edits>")
    except AssertionError as exc:
        if not isinstance(last_payload(value), str):
            raise
        payload = _complete_edit_prefix(value)
        if not any(payload.values()):
            raise
        rejected["packet_tail"] = str(exc)
    by_id = {step["id"]: step for step in plan}
    edits = payload.get("near_misses")
    if not isinstance(edits, dict):
        message = "Your <edits>.near_misses must be an object keyed by check id."
        if not isinstance(payload.get("variations"), list) or not payload["variations"]:
            raise AssertionError(message)
        rejected.update(dict.fromkeys(check_ids, message))
        edits = {}
    unknown = sorted(set(edits) - set(check_ids))
    if unknown:
        message = f"Your <edits>.near_misses names unknown checks: {unknown}. Valid check IDs are: {sorted(check_ids)}."
        if not (set(edits) & set(check_ids) or payload.get("variations")):
            raise AssertionError(message)
        rejected.update({key: message for key in unknown})
    near_misses = {}
    for check_id, edit in edits.items():
        if check_id not in check_ids:
            continue
        try:
            near_misses[check_id] = _resolve_edit(
                edit, by_id, plan, tools, allow_reply_only=check_id in reply_graded_checks,
            )
        except ValueError as exc:
            # An unusable edit is redone once, then left to Audit
            rejected[check_id] = str(exc)
    routes = payload.get("variations", []) if variations else []
    if not isinstance(routes, list) or len(routes) > MAX_VARIATIONS:
        message = f"Your <edits>.variations must be a list of at most {MAX_VARIATIONS} edits."
        if not near_misses:
            raise AssertionError(message)
        rejected["variations"] = message
        routes = []
    resolved = []
    for index, route in enumerate(routes):
        try:
            if not isinstance(route, dict) or not isinstance(route.get("claim"), str) or not route["claim"].strip():
                raise ValueError("needs the allowed_variation claim it realizes")
            covers = route.get("covers", [])
            if isinstance(covers, list) and supported_variations:
                short_counts: dict[str, list[str]] = {}
                for target in supported_variations:
                    if "/" in target:
                        short_counts.setdefault(target.split("/", 1)[1], []).append(target)
                by_short = {k: v[0] for k, v in short_counts.items() if len(v) == 1}
                covers = [
                    by_short[item] if isinstance(item, str) and item not in supported_variations and item in by_short else item
                    for item in covers
                ]
            _validate_covers(covers, supported_variations or {})
            resolved.append({**_resolve_edit({key: route.get(key) for key in ("tool_calls", "reply")},
                                             by_id, plan, tools), "claim": route["claim"].strip(),
                             **({"covers": list(covers)} if "covers" in route else {})})
        except ValueError as exc:
            rejected[f"variation_{index + 1}"] = str(exc)
    return {"near_misses": near_misses, "variations": resolved, "rejected": rejected}


def _resolve_edit(
    edit: object, by_id: dict, plan: List[dict], tools: Set[str], *, allow_reply_only: bool = False,
) -> dict:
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
        if isinstance(step, str):
            call = deepcopy(by_id[step])
        elif isinstance(step, dict) and "patch" in step:
            ref_id = step.get("patch")
            if not isinstance(ref_id, str) or ref_id not in by_id:
                raise ValueError(f"Unknown patch reference call ID {ref_id!r}; use one of {list(by_id)}.")
            extra_keys = set(step) - {"patch", "set", "delete", "id"}
            if extra_keys:
                raise ValueError(f"Unsupported patch step keys {sorted(extra_keys)}; use patch, set, delete, id.")
            call = deepcopy(by_id[ref_id])
            if "id" in step:
                if not isinstance(step["id"], str) or not step["id"].strip():
                    raise ValueError("patch.id must be a nonempty string")
                call["id"] = step["id"]
            args = deepcopy(call.get("arguments") or {})
            if not isinstance(args, dict):
                raise ValueError(f"Cannot patch non-object arguments on {ref_id!r}")
            if "delete" in step:
                if not isinstance(step["delete"], list) or not all(isinstance(k, str) for k in step["delete"]):
                    raise ValueError("patch.delete must be a list of argument names")
                for k in step["delete"]:
                    args.pop(k, None)
            if "set" in step:
                if not isinstance(step["set"], dict):
                    raise ValueError("patch.set must be an object mapping argument names to values")
                args.update(deepcopy(step["set"]))
            call["arguments"] = args
        else:
            call = step
        if not (
            isinstance(call, dict) and set(call) == {"id", "tool", "arguments"}
            and isinstance(call["id"], str) and isinstance(call["tool"], str) and call["tool"] in tools
        ):
            raise ValueError(f"step is neither a reference call id, a patch step, nor a call on a public tool: {step!r}")
        calls.append(call)
    if len({call["id"] for call in calls}) != len(calls):
        raise ValueError("repeats a call id")
    if not allow_reply_only and json.dumps(calls, sort_keys=True) == json.dumps(plan, sort_keys=True):
        raise ValueError("does not change the reference calls; the reply is not graded")
    return {"tool_calls": calls, "reply": reply.strip()}


def _plan_signature(calls) -> str:
    """Ordered plan identity, including dependency edges but not arbitrary call labels."""
    indices = {step["id"]: index for index, step in enumerate(calls)}

    def arguments(value):
        if isinstance(value, dict):
            if set(value) == {"$from"} and isinstance(value["$from"], dict):
                ref = value["$from"]
                return {"$from": {**ref, "call": indices.get(ref.get("call"), ref.get("call"))}}
            return {key: arguments(item) for key, item in value.items()}
        if isinstance(value, list):
            return [arguments(item) for item in value]
        return value

    return json.dumps([{"tool": step["tool"], "arguments": arguments(step["arguments"])}
                       for step in calls], sort_keys=True)


def parse_audit(
    value: object, *, check_ids: List[str], remaining: int,
    plan: List[dict] = (), tools: Set[str] = frozenset(), trials=(),
    reply_graded_checks: set[str] | frozenset[str] = frozenset(),
) -> List[dict]:
    """Parse Audit's executable challenges."""
    tag = AUDIT_TAG
    payload = parse_json_object(value, f"<{tag}>")
    challenges = deepcopy(payload.get("challenges", []))
    assert isinstance(challenges, list) and len(challenges) <= remaining, (
        f"Your <{tag}>.challenges must be a list of at most {remaining} cases."
    )
    seen_plans = {_plan_signature(plan)}
    for trial in trials:
        stored = trial.get("tool_calls")
        if isinstance(stored, list):
            seen_plans.add(_plan_signature(stored))
        # Literal proposals can also be compared with previously resolved executions.
        executed = [{"id": str(index), "tool": event["name"], "arguments": event["arguments"]}
                    for index, event in enumerate(normalize_trajectory(trial.get("trajectory", [])))
                    if event["name"] != FINAL_REPLY]
        seen_plans.add(_plan_signature(executed))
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
                allow_reply_only = challenge["check_id"] in reply_graded_checks
                challenge["edit"] = _resolve_edit(
                    challenge["edit"], {step["id"]: step for step in plan}, plan, tools,
                    allow_reply_only=allow_reply_only,
                )
                calls = challenge["edit"]["tool_calls"]
                # Omitting every call is a valid negative. Nonempty edits share Propose's
                # argument shape and ordered dependency validation, without another parser.
                if calls:
                    challenge["edit"]["tool_calls"] = parse_tool_calls(
                        calls, tool_names=tools, max_steps=len(calls),
                    )
                signature = _plan_signature(challenge["edit"]["tool_calls"])
                if not (allow_reply_only and signature == _plan_signature(plan)):
                    if signature in seen_plans:
                        raise ValueError(
                            "duplicates a development case or another proposed Audit edit; choose a new plan"
                        )
                    seen_plans.add(signature)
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
        cells = [str(row_id), f"{report.reward:.2f}", "T" if report.state_success else "F", *outcomes]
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


def render_changed_records(context: "GradeGenContext") -> str:
    """Complete reference pointers and scope hints; limit only the supplementary positives."""
    from src.gen.grade_gen.bindings import _all_binding_assertions, _named_scope_targets, bound_evidence
    from src.gen.grade_gen.helpers import _gg_unclaimed

    drift = context.collateral_seed if bound_evidence(getattr(context, "evidence", None) or {}) else {}
    inventory, other = {}, {}
    for index, trial in enumerate(development_trials(context)):
        if trial.get("judge_decision") is not True:
            continue
        unclaimed = _gg_unclaimed(set(), drift, context.initial_state, trial.get("final_state", {}))
        if trial.get("provenance") == "reference":
            refs = sorted([row["env"], row["collection"], row["id"]] for row in unclaimed)
            collections = {(env, col) for env, col, _ in refs}
            hints = {}
            for cid, entry in sorted((context.evidence or {}).items()):
                targets = set()
                for assertion in _all_binding_assertions(entry.get("binding") or {}):
                    targets.update(_named_scope_targets(assertion.get("scope"), collections))
                if targets:
                    hints[cid] = sorted(targets)
            inventory[trial_key(trial, index)] = {"records": refs, "candidate_collections_by_check": hints}
        elif unclaimed:
            other[trial_key(trial, index)] = unclaimed[:40]
    if other:
        inventory["other_positives"] = truncate_value(other, 4000)
    return render_json(inventory)


_MAX_BULK_CLAIM_COLLECTIONS = 12
_MAX_SENSITIVITY_PROBES = 16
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
        elif key.endswith(("_id", "_reference", "_code")) and isinstance(val, str) and val in initial_tokens:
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
    from src.gen.grade_gen.bindings import _all_binding_assertions

    include_ids = {
        (check_id, assertion["id"])
        for check_id, entry in (evidence or {}).items()
        if isinstance(entry, dict) and isinstance(entry.get("binding"), dict)
        for assertion in _all_binding_assertions(entry["binding"])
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
    if ref_report is None or not ref_report.state_success or ref_report.collateral.get("passed") is False:
        return []

    ref_final = reference.get("final_state") or {}
    ref_traj = reference.get("trajectory") or []
    changed_entries = _gg_unclaimed(set(), context.collateral_seed or {}, context.initial_state, ref_final)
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
        if (not report.error and report.state_success and report.collateral.get("passed", True)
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
                    "Your grader is blindly claiming uninspected records; claim only records "
                    "selected and substantively verified by each assertion (or use "
                    "inactive_claims(...) for verified voided/superseded drafts)."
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


def diagnostic_probes(context: "GradeGenContext", grade_fcn: GradeFCN) -> str:
    """Zero-LLM CPU diagnostics for AuditAgent: single-field sensitivity and call-order sensitivity."""
    from src.gen.grade_gen.bindings import bound_evidence, effective_unbound_fields, _gg_choices, _waived_matches
    from src.gen.grade_gen.helpers import _GG_READ_FLAGS, _GG_VOLATILE, _gg_records, _gg_unclaimed

    reference = next((trial for trial in development_trials(context) if trial.get("provenance") == "reference"), None)
    if reference is None:
        return "None"
    ref_report = context.grade_reports.get(reference["id"])
    if ref_report is None or ref_report.error or not ref_report.state_success:
        return "None"

    ref_final = reference.get("final_state") or {}
    ref_traj = reference.get("trajectory") or []
    drift = context.collateral_seed if bound_evidence(getattr(context, "evidence", None) or {}) else {}
    unbound = effective_unbound_fields(getattr(context, "evidence", None) or {}, context.initial_state, ref_final)
    changed_entries = _gg_unclaimed(set(), drift, context.initial_state, ref_final)

    # Spend the small probe budget on solver-chosen values first, not on the
    # first record's generated metadata. A waiver can itself be the defect.
    chosen = {(env, name, key, path) for env, name, key, path, _ in
              _gg_choices(context.initial_state, ref_final, normalize_trajectory(ref_traj))}
    _structured_suffixes = ("_code", "_status", "_type", "_id", "_ref", "_date", "_currency", "_unit")
    insensitive: list[str] = []
    targets = []
    for entry in changed_entries:
        env, name, key = entry["env"], entry["collection"], str(entry["id"])
        raw_record = _gg_records(ref_final.get(env)).get(name, {}).get(key)
        is_versioned = isinstance(raw_record, list) and bool(raw_record) and isinstance(raw_record[-1], dict)
        record = raw_record[-1] if is_versioned else raw_record
        if not isinstance(record, dict):
            continue
        raw_fields = entry.get("fields") or sorted(record)
        candidate_fields = list(dict.fromkeys(
            (str(f).split(".", 1)[1] if is_versioned and "." in str(f) else str(f))
            for f in raw_fields
        ))
        for field in candidate_fields:
            if field in ("*", "id") or field.endswith(_GG_VOLATILE) or field in _GG_READ_FLAGS:
                continue
            if field not in record:
                continue
            value = record[field]
            if isinstance(value, (str, int)) and str(value) == key:
                continue
            qualified = f"{env}.{name}.{field}"
            waived = any(_waived_matches(qualified, w) for w in unbound)
            supplied = (env, name, key, field) in chosen
            structured = type(value) in (int, float, bool) or field.endswith(_structured_suffixes)
            if waived and not (supplied and structured):
                continue
            priority = 0 if supplied and structured else 1 if supplied else 2
            targets.append((priority, env, name, key, field, waived, is_versioned))

    # Pre-sort by priority so the highest-priority record of each column takes the
    # non-duplicate slot, then probe distinct (env, collection, field) columns first.
    targets.sort(key=lambda t: (t[0], t[1], t[2], t[4], t[3]))
    seen_fields = set()
    ranked = []
    for target in targets:
        priority, env, name, _, field, _, _ = target
        column = (env, name, field)
        duplicate = column in seen_fields
        seen_fields.add(column)
        ranked.append((duplicate, priority, target))
    ranked.sort(key=lambda item: (item[0], item[1]))

    probes_run = 0
    for _, _, (_, env, collection, rec_id, field, waived, is_versioned) in ranked:
        if probes_run >= _MAX_SENSITIVITY_PROBES:
            break
        payload = ref_final[env]
        mutated_coll = deepcopy(payload[collection])
        target_rec = _gg_records({collection: mutated_coll})[collection][rec_id]
        target = target_rec[-1] if is_versioned else target_rec
        target[field] = _perturb_scalar(target[field])
        mutated_final = {**ref_final, env: {**payload, collection: mutated_coll}}
        probes_run += 1
        report = grade_fcn.evaluate(ref_traj, context.initial_state, mutated_final)
        if not report.error and report.state_success:
            suffix = " (waived solver choice)" if waived else ""
            insensitive.append(f"{env}.{collection}[{rec_id}].{field}{suffix}")

    lines = []
    if insensitive:
        shown = ", ".join(insensitive[:15])
        extra = f" (+{len(insensitive) - 15} more)" if len(insensitive) > 15 else ""
        lines.append(
            f"- Insensitive written fields (mutating these alone on reference still passed): {shown}{extra}. "
            "Check whether any of these carry required business meaning missing from the grader."
        )
    spec = getattr(context, "spec", None)
    evidence = getattr(context, "evidence", None) or {}
    has_order_signal = (
        any(
            isinstance(a, dict) and a.get("trajectory") is True
            for entry in evidence.values() if isinstance(entry, dict)
            for branch in [
                (entry.get("binding") or {}).get("assertions") or (),
                *((entry.get("binding") or {}).get("any_of") or ()),
            ]
            for a in branch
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
        rev_report = grade_fcn.evaluate([*reversed(tool_events), *final_events], context.initial_state, ref_final)
        if not rev_report.error and rev_report.state_success:
            lines.append(
                "- Order sensitivity: reversing the reference tool-call order with identical final_state "
                "still passed all checks (no call-order sensitivity detected). If the request imposes "
                "before/after or no-touch ordering rules, test an out-of-order case."
            )
    if has_order_signal and tool_events:
        empty_report = grade_fcn.evaluate(final_events, context.initial_state, ref_final)
        if not empty_report.error and empty_report.state_success:
            lines.append(
                "- Trajectory ablation: removing all reference tool calls while keeping final_state "
                "still passed all checks. If the request requires prerequisite reads, confirmation "
                "calls, or explicit call order, test a case that skips the required call."
            )
    return "\n".join(lines) if lines else "None"


def priority_hazards(
    spec, evidence: dict, reference_trajectory: list | None = None,
    *, env_refused_checks: list[str] | None = None,
) -> str:
    """Zero-LLM task-specific hazard summary for Contrast and Audit (emits None when no special hazard applies)."""
    from src.gen.grade_gen.bindings import _all_binding_assertions

    hazards: list[str] = []
    traj_checks = []
    recovery_checks = []
    variation_checks = []
    list_field_checks = []
    for check_id, entry in (evidence or {}).items():
        binding = entry.get("binding") if isinstance(entry, dict) else None
        if not isinstance(binding, dict):
            continue
        assertions = [a for a in _all_binding_assertions(binding) if isinstance(a, dict)]
        if any(a.get("trajectory") is True for a in assertions):
            traj_checks.append(check_id)
        variation = str(binding.get("allowed_variation") or "").lower()
        if any(tok in variation for tok in ("void", "supersed", "cancel", "correct", "reissue", "recover")):
            recovery_checks.append(check_id)
        if any(tok in variation for tok in ("split", "separate", "batch", "optional", "may be", "either", "order")):
            variation_checks.append(check_id)
        if any(
            a.get("op") in {"rows_equal", "rows_include"}
            and any(
                isinstance(row, dict) and any(isinstance(v, list) and len(v) >= 2 for v in row.values())
                for row in (a.get("expected") or ())
            )
            for a in assertions
        ):
            list_field_checks.append(check_id)
    if traj_checks:
        hazards.append(
            f"- Trajectory/ordering checks ({', '.join(traj_checks)}): test an out-of-order or premature-write "
            "negative that still achieves the final state."
        )
    if recovery_checks:
        hazards.append(
            f"- Permitted self-correction ({', '.join(recovery_checks[:4])}): test a state-leaving positive "
            "recovery route (e.g., an extra same-ID revision/version or a withdrawn/discarded draft before "
            "the final valid write) and verify BOTH assertions AND closed-world @record collateral accept "
            "it without over-pinning version numbers or selecting withdrawn drafts."
        )
    if variation_checks:
        hazards.append(
            f"- Declared allowed_variation ({', '.join(variation_checks[:4])}): verify that split/optional/"
            "reordered routes promised in allowed_variation pass BOTH assertions AND closed-world @record collateral."
        )
    if list_field_checks:
        hazards.append(
            f"- Nested list fields ({', '.join(list_field_checks[:4])}): check whether reordering an unordered "
            "list argument (e.g. endpoints/refs) is legally valid and accepted rather than over-pinned."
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
    trials = development_trials(context)
    ref_trials = [
        trial for trial in trials
        if trial.get("provenance") == "reference" and trial.get("judge_decision")
    ]
    readonly_reference = bool(ref_trials) and all(
        trial.get("final_state") == context.initial_state for trial in ref_trials
    )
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
                # A read-only delivery subgoal may intentionally reject the no-op
                # in observe() for lacking authoritative reads; its host delivery
                # check independently rejects the empty reply. validate_context
                # already permits that delivery subgoal's no-op label to be True.
                if (expected is True and noop_results.get(check_id) is False
                        and readonly_reference
                        and is_readonly_delivery_subgoal(context.evidence, check_id)):
                    continue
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
        judge, success = trial["judge_decision"], report.state_success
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
            confirmed=getattr(context, "confirmed_label_disputes", ()),
            evidence=context.evidence, initial=context.initial_state,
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
        if judge and trial.get("request_satisfied") is False and report.state_success:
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
    findings.extend(bulk_claim_findings(context, grade_fcn, attempts))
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


def _check_mismatches(trial: dict, report: GradeReport, key: str, *,
                      confirmed: set[tuple[str, str]] | tuple = (),
                      evidence: dict | None = None, initial: dict | None = None) -> list[dict]:
    """Compare the full reward vector; a negative's non-target subgoal label is a dispute, not an order."""
    if report.error:
        return []
    labels = trial.get("check_results", {})
    constraints = {item["id"] for item in report.constraints}
    targets = set(trial.get("target_check_ids") or [])
    actual = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}

    def host_rejects(check_id):
        if (trial.get("judge_decision") is not True or trial.get("request_satisfied") is not True
                or initial is None):
            return False
        from src.gen.grade_gen.helpers import _gg_preserved
        binding = ((evidence or {}).get(check_id) or {}).get("binding") or {}
        branches = [binding.get("assertions", []), *binding.get("any_of", [])]
        # A failing observer in some other branch may still be repairable. Only route
        # to rebinding when frozen host preservation itself excludes EVERY route.
        return all(any(a.get("op") == "unchanged"
                       and not _gg_preserved(a, initial, trial.get("final_state", {}))[0]
                       for a in branch) for branch in branches)

    return [
        {
            "kind": ("contract_gap" if host_rejects(check_id) else
                     "label_dispute" if trial.get("judge_decision") is False
                     and (key, check_id) not in confirmed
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

    comparisons = list(comparisons)
    reply_graded = bool(trial.get("reply_graded")) or any(
        bool(other.get("reply_graded")) for other in comparisons
    )

    def tool_use(case: dict) -> list:
        # Transport call IDs do not change the executed business attempt. A final
        # reply normally does not either, except for host-graded answer_facts.
        return [{key: event[key] for key in ("name", "arguments", "result", "ok")}
                for event in normalize_trajectory(case["trajectory"])
                if event["name"] != FINAL_REPLY or reply_graded]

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
    from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery
    ref_trials = [
        trial for trial in context.trials
        if trial.get("provenance") == "reference" and trial.get("judge_decision")
    ]
    readonly_reference = bool(ref_trials) and all(
        trial.get("final_state") == context.initial_state for trial in ref_trials
    )

    if any(
        context.noop_check_results.get(check.id)
        and not (readonly_reference and is_readonly_delivery_subgoal(context.evidence, check.id))
        for check in context.spec.checks if check.kind == "subgoal"
    ):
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
    contract = contract_from_bindings({check_id: entry["binding"] for check_id, entry in context.evidence.items()
                                       if "binding" in entry})
    if contract:
        for trial in references:
            delivery = evaluate_delivery(contract, final_reply_text(trial["trajectory"], None))
            if not delivery["passed"]:
                raise ValueError("The reference final reply omits requested answer facts: "
                                 + render_json(delivery["evidence"]["missing"]))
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
        if "covers" in trial:
            _validate_covers(trial["covers"], supported_variations(context.evidence))
    for index, trial in enumerate(context.audit_trials):
        validate_audit_labels(trial, check_ids)
        validate_contrast_unique(trial, [*context.trials, *context.audit_trials[:index]])
