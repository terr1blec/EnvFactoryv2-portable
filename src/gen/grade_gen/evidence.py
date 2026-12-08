"""Persist verified executions and factual dispositions; export shares GradeGen's closure gate."""
from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen import GradeGenContext
from src.gen.evidence import render_state_diff
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory
from src.gen.grade_gen.state import _resolve_edit, diagnostic_blockers, select_evidence_envs
from src.tools.tool_manager import ToolManager
from src.tools.tool_documentation import render_tools
from src.utils.hashing import sha256_json
from src.utils.decorator import provider_failure_kind
from src.gen.query_gen.query import Task, Attempt, render_ladder, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


def qualification_evidence_digest(task: Task | dict) -> str:
    """Hash the reviewed execution evidence without derived grader reports."""
    value = asdict(task) if is_dataclass(task) else task
    construction = value.get("construction") or {}

    def attempt_payload(attempt: dict | None) -> dict | None:
        if not isinstance(attempt, dict):
            return None
        payload = {
            key: attempt.get(key)
            for key in (
                "trajectory",
                "final_state",
                "state_diff",
                "termination_reason",
                "judge",
            )
        }
        if isinstance(payload["judge"], dict) and not payload["judge"].get("semantic_resolution"):
            payload["judge"] = {key: item for key, item in payload["judge"].items() if key != "semantic_resolution"}
        return payload

    return sha256_json({
        "evidence": construction.get("evidence"),
        "tool_calls": construction.get("tool_calls"),
        "judges": construction.get("judges"),
        "reference": attempt_payload(value.get("reference")),
        "cases": construction.get("cases"),
        **({"repair_bank": construction["repair_bank"]} if "repair_bank" in construction else {}),
        **({"audit_cases": construction["audit_cases"]} if "audit_cases" in construction else {}),
        "noop_check_results": construction.get("noop_check_results"),
        **({"noop_evidence": construction["noop_evidence"]} if "noop_evidence" in construction else {}),
        "calibration_indices": value.get("grade_calibration_indices"),
        "heldout_indices": value.get("grade_heldout_indices"),
    })


def qualification_problem(task: dict) -> str | None:
    """Verify persisted identities and live-equivalent diagnostic closure without retagging history."""
    construction = task.get("construction") or {}
    receipt = construction.get("qualification") or {}
    if receipt.get("status") != "qualified":
        return "missing_qualification"
    source = task.get("grade_fcn")
    if not isinstance(source, str) or not source.strip():
        return "missing_grade_fcn"
    for name in ("spec", "grade_spec"):
        if not isinstance(task.get(name), dict) or not task[name]:
            return "missing_" + name
    stored_input = construction.get("input_identity") or {}
    if not isinstance(stored_input, dict) or not stored_input.get("digest"):
        return "missing_input_identity"
    if stored_input.get("algorithm") != "sha256" or stored_input.get("version", 1) not in (1, 2):
        return "invalid_input_identity"
    expected = {
        "grade_fcn_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
        "input_sha256": stored_input["digest"],
    }
    for name, digest in expected.items():
        if not receipt.get(name):
            return "missing_" + name
        if receipt[name] != digest:
            return "stale_" + name
    bank = construction.get("repair_bank") or {}
    if diagnostic_blockers(
        bank.get("diagnostics", []), input_identity=stored_input, spec=task["spec"],
        evidence=construction.get("evidence") or {}, grade_fcn=source,
        audit_trials=construction.get("audit_cases") or [],
        semantic_cases=[*(construction.get("cases") or []), *(construction.get("audit_cases") or []), *(bank.get("cases") or [])],
    ):
        return "unresolved_grade_diagnostic"
    retained = [case for case in bank.get("cases") or [] if case.get("replay_verified") is True]
    for case in retained:
        if case.get("attempt_sha256") != attempt_identity(case) or case.get("evidence_scope") != bank.get("scope"):
            return "stale_repair_evidence"
    for case in [*(construction.get("cases") or []), *(construction.get("audit_cases") or []), *retained]:
        try:
            validate_case_provenance(case, stored_input, bank.get("scope") if case in retained else None)
        except ValueError:
            return "invalid_native_provenance"
        try:
            semantic = _semantic_verdict(case)
        except ValueError:
            return "invalid_semantic_resolution"
        if case.get("semantic_disputed") or type(semantic) is not bool or case.get("request_satisfied") is not semantic:
            return "unresolved_semantic_label"
        if semantic is True and case.get("judge_decision") is False:
            return "overrestrictive_contract"
    return None


def open_drift(tool_manager: ToolManager, opening: dict, envs: List[str], prefix: str) -> dict:
    """Records an environment changes merely by being opened and dumped; reads may cause them."""
    from src.gen.grade_gen.helpers import _GG_NEW, _gg_added, _gg_changed_paths, _gg_records
    dumped = {}
    for env in envs:
        if env not in opening:
            continue
        client_id = f"{env}-{prefix}:open"
        try:
            tool_manager.get_or_create_client(client_id, deepcopy(opening[env]))
            dumped[env] = tool_manager.close_client(client_id)
        except Exception:
            continue # An env that cannot be opened here contributes no allowance
    opened = {env: opening[env] for env in dumped}
    drift = {}
    for env, payload in opened.items():
        before, after = _gg_records(payload), _gg_records(dumped[env])
        for collection, rows in before.items():
            for key, row in rows.items():
                if key not in after.get(collection, {}):
                    fields = ["*"]
                else:
                    fields = sorted({".".join(map(str, path)) for path in _gg_changed_paths(row, after[collection][key])})
                if fields:
                    drift.setdefault(env, {}).setdefault(collection, {})[key] = fields
    for env, collections in _gg_added(opened, dumped).items():
        records = _gg_records(dumped[env])
        for name, keys in collections.items():
            drift.setdefault(env, {}).setdefault(name, {})[_GG_NEW] = {key: deepcopy(records[name][key]) for key in keys}
    return drift


def candidate_input_identity(
    tool_manager: ToolManager,
    *,
    opening: dict,
    query: str,
    spec,
    evidence: dict,
    tool_calls: list,
    history: str,
    opening_time: str,
    active_envs: List[str],
    version: int = 2,
) -> dict:
    """Build the checked identity shared by generation and regrading."""
    if version not in {1, 2}:
        raise ValueError("Unknown candidate input identity version")
    implementations = {}
    for env in active_envs:
        info = getattr(tool_manager, "_servers", {}).get(env, {})
        path = Path(str(info.get("path", "")))
        source = info.get("source_code")
        if source is None and path.is_file():
            source = path.read_bytes()
        digest = hashlib.sha256(source).hexdigest() if source is not None else None
        # Version 1 verifies historical location-sensitive receipts without waiving code checks.
        implementations[env] = {
            "path": info.get("source_path", str(path)), "sha256": digest,
        } if version == 1 else digest
    components = {
        "opening": opening,
        "query": query,
        "spec": asdict(spec) if is_dataclass(spec) else spec,
        "evidence": evidence,
        "tool_calls": tool_calls,
        "history": history,
        "opening_time": opening_time,
        "tools": tool_manager.filter_tools(active_envs),
        "implementations": implementations,
    }
    return {
        **({"version": version} if version != 1 else {}),
        "algorithm": "sha256",
        "digest": sha256_json(components),
        "component_hashes": {
            name: sha256_json(value) for name, value in components.items()
        },
    }


def input_identity(gen, context: QueryGenContext, task: Task) -> dict:
    """Fingerprint the immutable inputs consumed by grading."""
    active = gen._active_envs(context)
    stored = task.construction.get("input_identity") or {}
    return candidate_input_identity(
        gen.tool_manager,
        opening=context.current_turn.init_state,
        query=task.query,
        spec=task.spec,
        evidence=task.construction.get("evidence") or {},
        tool_calls=task.construction.get("tool_calls") or [],
        history=render_turns(context.turns),
        opening_time=context.current_time,
        active_envs=active,
        version=stored.get("version", 1) if stored else 2,
    )


def attempt_identity(case: dict) -> str:
    """Business execution identity, excluding final prose and transport labels."""
    events = [
        {key: event[key] for key in ("name", "arguments", "result", "ok")}
        for event in normalize_trajectory(case.get("trajectory") or [])
        if event["name"] != FINAL_REPLY
    ]
    return sha256_json({"events": events, "final_state": case.get("full_final_state", case.get("final_state"))})


def repair_scope(task: Task, identity: dict) -> dict:
    """Only a binding may change during same-request repair; evolution is not transfer."""
    components = identity.get("component_hashes") or {}
    required = {"opening", "query", "spec", "tool_calls", "history", "opening_time", "tools", "implementations"}
    if not required <= components.keys():
        raise ValueError("Repair evidence requires a complete frozen input identity.")
    return {**{key: components[key] for key in sorted(required)}, "covered": sha256_json(task.covered)}


def stamp_case(task: Task, case: dict, *, replay_verified: bool) -> None:
    """Freeze provenance at execution, before evidence is narrowed for the grader."""
    identity = task.construction.get("input_identity") or {}
    case.update(replay_verified=replay_verified, check_label_identity=identity.get("digest"))
    if identity.get("component_hashes"):
        case["evidence_scope"] = repair_scope(task, identity)
    case["attempt_sha256"] = attempt_identity(case)


def validate_case_provenance(case: dict, identity: dict, scope: dict | None = None) -> None:
    """Check native execution and current adjudication identity, never a producer's coverage claim."""
    if not identity.get("component_hashes") and not any(
            key in case for key in ("replay_verified", "attempt_sha256", "evidence_scope", "check_label_identity")):
        return
    if case.get("replay_verified") is not True:
        raise ValueError("Qualification requires replay-verified native evidence.")
    if case.get("attempt_sha256") != attempt_identity(case):
        raise ValueError("Qualification case execution changed after provenance was frozen.")
    if "full_final_state" in case:
        full, final = case["full_final_state"], case.get("final_state")
        if (not isinstance(full, dict) or not isinstance(final, dict)
                or not final.keys() <= full.keys()
                or any(sha256_json(payload) != sha256_json(full[env]) for env, payload in final.items())):
            raise ValueError("Qualification case projection changed from its frozen native capture.")
    if case.get("check_label_identity") != identity.get("digest"):
        raise ValueError("Qualification case labels belong to different frozen inputs.")
    if (case.get("semantic_reviews") and type(case.get("request_satisfied")) is bool
            and _semantic_review(case) not in case["semantic_reviews"]):
        raise ValueError("Qualification labels do not match a retained independent review of the current inputs.")
    for review in case.get("semantic_reviews") or []:
        origin = review.get("reused_from_sha256")
        if origin:
            source = next((item for item in case["semantic_reviews"] if sha256_json(item) == origin), None)
            if (source is None or source.get("reused_from_sha256")
                    or {k: v for k, v in review.items() if k not in {"input_sha256", "reused_from_sha256"}}
                    != {k: v for k, v in source.items() if k != "input_sha256"}):
                raise ValueError("Qualification labels have an invalid immutable review reuse.")
    components = identity.get("component_hashes") or {}
    if components:
        observed = case.get("evidence_scope")
        required = {"opening", "query", "spec", "tool_calls", "history", "opening_time", "tools", "implementations"}
        if (not isinstance(observed, dict) or not required <= observed.keys()
                or any(observed[key] != components.get(key) for key in required)
                or scope is not None and observed != scope):
            raise ValueError("Qualification case belongs to a different frozen execution scope.")


def _semantic_review(case: dict) -> dict:
    return {"request_satisfied": case.get("request_satisfied"),
            "input_sha256": case.get("check_label_identity"),
            "judge_decision": case.get("judge_decision"),
            "check_results": deepcopy(case.get("check_results") or {}),
            "judge_evidence": case.get("judge_evidence", ""),
            "request_gap": deepcopy(case.get("request_gap") or {}),
            **({"reused_from_sha256": case["reused_from_sha256"]} if case.get("reused_from_sha256") else {})}


def semantic_public_facts(case: dict) -> dict[str, str]:
    """Copyable quote domains authenticated by the immutable execution hash."""
    from src.gen.grade_gen.state import render_json
    events = [{key: event[key] for key in ("name", "arguments", "result", "ok")}
              for event in normalize_trajectory(case.get("trajectory") or []) if event["name"] != FINAL_REPLY]
    return {"events": render_json(events),
            "final_state": render_json(case.get("full_final_state", case.get("final_state")))}


def semantic_adjudication(case: dict) -> dict:
    """Prior opinions are disputes, never authority; no bindings or grader output enter this packet."""
    return {"attempt_sha256": case["attempt_sha256"], "scope_sha256": sha256_json(case["evidence_scope"]),
            "prior_reviews": {sha256_json(item): deepcopy(item) for item in case.get("semantic_reviews") or [_semantic_review(case)]},
            "public_facts": semantic_public_facts(case)}


def _semantic_verdict(case: dict) -> Optional[bool]:
    """Retain every opinion; only named, authenticated corrections may retire a prior verdict."""
    history = case.get("semantic_reviews") or [_semantic_review(case)]
    if not isinstance(history, list) or any(not isinstance(review, dict) for review in history):
        raise ValueError("Semantic reviews must be objects.")
    reviews = {sha256_json(review): review for review in history}
    unknown = {key for key, review in reviews.items() if type(review.get("request_satisfied")) is not bool}
    resolved = set()
    corrected = set()
    correction_reviews = set()
    for resolution in case.get("semantic_resolutions") or []:
        if not isinstance(resolution, dict):
            raise ValueError("Semantic resolution must be an object.")
        review_key = resolution.get("review_sha256")
        review = reviews.get(review_key, {}) if isinstance(review_key, str) else {}
        targets = resolution.get("resolves")
        if (
            case.get("replay_verified") is not True
            or not isinstance(case.get("evidence_scope"), dict) or not case["evidence_scope"]
            or resolution.get("attempt_sha256") != attempt_identity(case)
            or resolution.get("scope_sha256") != sha256_json(case["evidence_scope"])
            or type(review.get("request_satisfied")) is not bool
            or not isinstance(review.get("judge_evidence"), str) or not review["judge_evidence"].strip()
            or not isinstance(review.get("input_sha256"), str) or len(review["input_sha256"]) != 64
            or not isinstance(targets, list) or not targets
            or any(not isinstance(target, str) or target not in reviews or target == review_key for target in targets)
        ):
            raise ValueError("Semantic resolution requires a supported review of the same frozen execution and scope.")
        boolean_targets = {target for target in targets if target not in unknown}
        if boolean_targets:
            request = resolution.get("public_request")
            quote, fact_quote = resolution.get("request_quote"), resolution.get("evidence_quote")
            if (not isinstance(request, str) or sha256_json(request) != case["evidence_scope"].get("query")
                    or not isinstance(quote, str) or not quote.strip() or quote not in request
                    or not isinstance(fact_quote, str) or not fact_quote.strip()
                    or not any(fact_quote in text for text in semantic_public_facts(case).values())
                    or resolution.get("request_satisfied") is not review["request_satisfied"]
                    or not isinstance(resolution.get("explanation"), str) or not resolution["explanation"].strip()
                    or any(reviews[target]["request_satisfied"] is review["request_satisfied"]
                           and reviews[target].get("check_results") == review.get("check_results") for target in boolean_targets)):
                raise ValueError("Semantic resolution requires authenticated controlling request and captured public facts.")
            correction_reviews.add(review_key)
            corrected.update(boolean_targets)
        resolved.update(targets)
    if len(correction_reviews) > 1 or correction_reviews & corrected:
        raise ValueError("Semantic resolution permits one bounded correction, not repeated verdict replacement.")
    verdicts = {review["request_satisfied"] for key, review in reviews.items()
                if key not in corrected and type(review.get("request_satisfied")) is bool}
    return next(iter(verdicts)) if len(verdicts) == 1 and unknown <= resolved else None


def _record_semantic_review(case: dict) -> None:
    """Attach the current adjudication and its evidence-backed resolution of earlier unknowns."""
    review = _semantic_review(case)
    prior = case.setdefault("semantic_reviews", [])
    unknown = [sha256_json(item) for item in prior if type(item.get("request_satisfied")) is not bool]
    if review not in prior:
        prior.append(review)
    if (unknown and type(review["request_satisfied"]) is bool
            and isinstance(review["judge_evidence"], str) and review["judge_evidence"].strip()):
        resolution = {
            "review_sha256": sha256_json(review), "resolves": unknown,
            "attempt_sha256": case["attempt_sha256"], "scope_sha256": sha256_json(case["evidence_scope"]),
        }
        resolutions = case.setdefault("semantic_resolutions", [])
        if resolution not in resolutions:
            resolutions.append(resolution)


def _record_semantic_correction(case: dict, payload: dict, request: str) -> None:
    """Authenticate before persisting; a bad correction never removes contradictory history."""
    if not isinstance(payload, dict):
        raise ValueError("Semantic resolution must be an object.")
    resolution = {**deepcopy(payload), "public_request": request, "review_sha256": sha256_json(_semantic_review(case))}
    probe = {**case, "semantic_resolutions": [*(case.get("semantic_resolutions") or []), resolution]}
    _semantic_verdict(probe)
    case["semantic_resolutions"] = probe["semantic_resolutions"]


def ownership_adjudicable(task: Task, finding: dict) -> bool:
    """Only authenticated current native disputes may enter bounded independent adjudication."""
    if finding.get("kind") != "ownership_unresolved":
        return False
    identity = task.construction.get("input_identity") or {}
    bank = task.construction.get("repair_bank") or {}
    entry = next((item for item in bank.get("diagnostics") or [] if item.get("id") == finding.get("diagnostic_id")), None)
    from src.gen.grade_gen.state import diagnostic_binding
    if (not entry or entry.get("input_sha256") != identity.get("digest")
            or entry.get("binding_sha256") != diagnostic_binding(task.spec, task.construction.get("evidence") or {})
            or finding.get("trial_id") != entry.get("trial_id") or finding.get("check_id") != entry.get("check_id")
            or finding.get("attempt_sha256", entry.get("attempt_sha256")) != entry.get("attempt_sha256")
            or entry.get("finding", {}).get("kind") not in {
                 "check_mismatch", "noop_dispute", "noop_mismatch", "partial_collateral_dispute"}
            or entry.get("diagnosis", {}).get("owner") != "unresolved"):
        return False
    case = next((item for item in bank.get("cases") or [] if item.get("attempt_sha256") == entry.get("attempt_sha256")), None)
    if not case or not task.query.strip() or not case.get("judge_evidence"):
        return False
    diagnosis = entry["diagnosis"]
    quote, fact_quote = diagnosis.get("request_quote"), diagnosis.get("evidence_quote")
    if (not isinstance(quote, str) or not quote.strip() or quote not in task.query
            or not isinstance(fact_quote, str) or not fact_quote.strip()
            or not any(fact_quote in text for text in semantic_public_facts(case).values())):
        return False
    try:
        validate_case_provenance(case, identity, repair_scope(task, identity))
    except ValueError:
        return False
    return bool(case.get("trajectory") or case.get("full_final_state", case.get("final_state")))


def merge_repair_cases(cases: list[dict]) -> list[dict]:
    """Retain all distinct executions and semantic disagreements, not duplicate replies."""
    merged: dict[str, dict] = {}
    used_ids: set[str] = set()
    for raw in cases:
        case = deepcopy(raw)
        key = attempt_identity(case)
        if case.get("attempt_sha256") and case["attempt_sha256"] != key:
            raise ValueError("Repair case execution changed after its identity was frozen.")
        previous = merged.get(key)
        reviews = [*(previous.get("semantic_reviews") or [])] if previous else []
        incoming_reviews = case.get("semantic_reviews") or [_semantic_review(case)]
        newer_review = any(review not in reviews for review in incoming_reviews)
        for review in incoming_reviews:
            if review not in reviews:
                reviews.append(deepcopy(review))
        resolutions = list(previous.get("semantic_resolutions") or []) if previous else []
        for resolution in case.get("semantic_resolutions") or []:
            if resolution not in resolutions:
                resolutions.append(deepcopy(resolution))
        origins = list(previous.get("origins") or []) if previous else []
        for origin in case.get("origins") or [{"id": case.get("id"), "provenance": case.get("provenance"),
                                               "input_sha256": case.get("check_label_identity"),
                                               "audit_grade_fcn_sha256": case.get("audit_grade_fcn_sha256")}]:
            if origin not in origins:
                origins.append(deepcopy(origin))
        if previous:
            if (previous.get("evidence_scope") and case.get("evidence_scope")
                    and previous["evidence_scope"] != case["evidence_scope"]):
                raise ValueError("Repair case scope changed; executions from different worlds cannot be merged.")
            # A repeated older snapshot must not replace labels from a later adjudication.
            if not newer_review:
                for field in ("check_label_identity", "judge_decision", "check_results", "judge_evidence",
                              "request_gap", "reused_from_sha256", "target_check_ids", "termination_reason", "trajectory",
                              "final_state", "full_final_state", "state_diff"):
                    if field in previous:
                        case[field] = deepcopy(previous[field])
            case = {**previous, **case}
            if newer_review and not raw.get("reused_from_sha256"):
                case.pop("reused_from_sha256", None)
            case["id"] = previous["id"]
            case["provenance"] = previous["provenance"]
            case["replay_verified"] = bool(previous.get("replay_verified") or case.get("replay_verified"))
        else:
            base = case.get("id") or "retained"
            case["id"] = base if base not in used_ids else f"{base}_{key[:12]}"
            used_ids.add(case["id"])
        case.update(attempt_sha256=key, semantic_reviews=reviews, origins=origins)
        if resolutions:
            case["semantic_resolutions"] = resolutions
        case["request_satisfied"] = _semantic_verdict(case)
        case["semantic_disputed"] = case["request_satisfied"] is None
        merged[key] = case
    return list(merged.values())


def retain_repair_bank(task: Task) -> dict:
    """Persist judged and rejected executions; operational errors remain separate."""
    bank = deepcopy(task.construction.get("repair_bank") or {"cases": [], "errors": []})
    identity = task.construction.get("input_identity") or {}
    if identity.get("component_hashes"):
        scope = repair_scope(task, identity)
        if bank.get("scope") and bank["scope"] != scope:
            raise ValueError("Repair bank scope changed; evidence cannot be silently transferred.")
        bank["scope"] = scope
    evolution = task.construction.get("evolution") or {}
    witness = evolution.get("witness") or {}
    parent = witness.get("parent_attempt")
    if evolution.get("role") == "child" and isinstance(parent, dict) and not witness.get("W2_error"):
        if (parent.get("termination_reason") != "assistant_final"
                or not isinstance(parent.get("trajectory"), list) or not isinstance(parent.get("final_state"), dict)):
            raise ValueError("Evolution's parent witness requires a complete successful native capture.")
        judged = parent.get("judge") or {}
        if judged.get("termination_reason") != "assistant_final" or judged.get("request_satisfied") is not False:
            raise ValueError("Evolution's parent witness requires an independent child-request negative verdict.")
        case = {"id": "evolution_parent", "provenance": "near_miss",
                "trajectory": normalize_trajectory(parent["trajectory"]), "final_state": deepcopy(parent["final_state"]),
                "state_diff": parent.get("state_diff", ""), "termination_reason": parent["termination_reason"],
                "judge_decision": judged.get("decision"), "check_results": deepcopy(judged.get("check_results") or {}),
                "judge_evidence": judged.get("evidence", ""), "request_satisfied": judged["request_satisfied"],
                "request_gap": deepcopy(judged.get("request_gap") or {}),
                "target_check_ids": list((evolution.get("operator") or {}).get("check_ids") or [])}
        # execute_calls already replayed this plan; store it under the child input, not its parent's scope.
        existing = next((saved for saved in bank["cases"] if attempt_identity(saved) == attempt_identity(case)), None)
        if existing is None:
            stamp_case(task, case, replay_verified=True)
            bank["cases"].append(case)
    cases = list(bank["cases"])
    if task.reference is not None:
        cases.append(reference_trial(task))
    for group in ("cases", "audit_cases", "contrast_repairs", "variation_rejections", "audit_rejections"):
        for entry in task.construction.get(group) or []:
            case = entry.get("case", entry)
            if "trajectory" in case and "final_state" in case:
                cases.append(case)
            if entry.get("error") or entry.get("problem"):
                error = {"group": group, **deepcopy(entry)}
                if error not in bank["errors"]:
                    bank["errors"].append(error)
    bank["cases"] = merge_repair_cases(cases)
    task.construction["repair_bank"] = bank
    return bank


async def inherit_repair_bank(gen, context, previous: Task, candidate: Task) -> None:
    """Re-review saved executions for repaired inputs or disputed labels, never rerun a rollout."""
    from src.gen.query_gen import execute

    bank = deepcopy(retain_repair_bank(previous))
    active_cases = {attempt_identity(case) for case in previous.construction.get("cases") or []}
    active_audits = {attempt_identity(case) for case in previous.construction.get("audit_cases") or []}
    disputes: dict[str, set[str]] = {}
    for finding in (previous.construction.get("grade_feedback") or {}).get("feedback", []):
        if ((finding.get("kind") == "label_dispute" and finding.get("owner") == "query_gen")
                or ownership_adjudicable(previous, finding)):
            checks = disputes.setdefault(finding["trial_id"], set())
            if finding.get("check_id"):
                checks.add(finding["check_id"])
            for check_id in finding.get("check_ids") or ():
                if isinstance(check_id, str) and check_id:
                    checks.add(check_id)
    # Recompute every input, but preserve the predecessor's location-sensitive v1 format.
    candidate.construction["input_identity"] = {
        "version": (previous.construction.get("input_identity") or {}).get("version", 1),
    }
    identity = input_identity(gen, context, candidate)
    if bank.get("scope") != repair_scope(candidate, identity):
        raise ValueError("Same-request repair changed the opening, request, Design, scope or public tools.")
    candidate.construction["input_identity"] = identity
    candidate.construction["repair_bank"] = bank
    reviewed = []
    for case in bank["cases"]:
        if case.get("replay_verified") is not True:
            continue
        if case.get("evidence_scope") != bank["scope"] or attempt_identity(case) != case["attempt_sha256"]:
            raise ValueError("Saved repair case has stale provenance or execution identity.")
        current = deepcopy(case)
        aliases = {current["id"], *(origin.get("id") for origin in current.get("origins", []))}
        disputed_checks = sorted({check for alias in aliases for check in disputes.get(alias, ())})
        inconsistent = current.get("judge_decision") is not current.get("request_satisfied")
        disputed = (current.get("semantic_disputed") or type(current.get("request_satisfied")) is not bool
                    or bool(disputes.keys() & aliases) or inconsistent)
        if disputed:
            attempt = execute.make_attempt(
                (current["trajectory"], current.get("full_final_state", current["final_state"]),
                 current.get("termination_reason", "assistant_final")), context.current_turn.init_state,
            )
            try:
                if current["provenance"] == "reference" and not disputes.keys() & aliases and not current.get("semantic_disputed"):
                    if candidate.reference is None or attempt_identity(reference_trial(candidate)) != current["attempt_sha256"]:
                        raise ValueError("Repair changed its executed reference control.")
                    # judge_candidate already reviewed this control in the existing candidate budget.
                    attempt = deepcopy(candidate.reference)
                else:
                    contradicted = (current.get("judge_decision") is True
                                    and current.get("request_satisfied") is False)
                    await execute.judge_backward(
                        gen, context, sub_id=f"{gen.backward_judge_agent.name}:{len(context.turns)}:"
                        f"{candidate.candidate_index}:retained:{current['attempt_sha256']}",
                        task=candidate, attempt=attempt,
                        **({"disputed_check_ids": disputed_checks} if disputed_checks else {}),
                        **({"contradicted_all_pass": True} if contradicted else {}),
                        semantic_adjudication=semantic_adjudication(current),
                    )
                if attempt.judge.termination_reason in {"error", "missing_verdict"}:
                    raise ValueError("Saved repair case has no valid re-adjudication verdict.")
            except Exception as exc:
                bank["errors"].append({"group": "readjudication", "trial_id": current["id"],
                                       "input_sha256": identity["digest"], "error": f"{type(exc).__name__}: {exc}"})
                current.pop("reused_from_sha256", None)
                current["semantic_disputed"] = True
                current["request_satisfied"] = None
                current["check_label_identity"] = identity["digest"]
                _record_semantic_review(current)
                if provider_failure_kind(exc):
                    bank["cases"] = merge_repair_cases([*bank["cases"], *reviewed, current])
                    raise
            else:
                current.pop("reused_from_sha256", None)
                updated = trial(attempt, current["id"], current["provenance"])
                current.update(updated, check_label_identity=identity["digest"])
                _record_semantic_review(current)
                if correction := getattr(attempt.judge, "semantic_resolution", None):
                    try:
                        _record_semantic_correction(current, correction, candidate.query)
                    except ValueError as exc:
                        bank["errors"].append({"group": "semantic_resolution", "trial_id": current["id"],
                                               "input_sha256": identity["digest"], "error": str(exc),
                                               "resolution": deepcopy(correction)})
                current["target_check_ids"] = sorted(
                    key for key, value in updated["check_results"].items() if value is False
                ) or sorted(updated["check_results"])
                if current["provenance"] == "reference":
                    candidate.reference.judge = deepcopy(attempt.judge)
        elif current.get("check_label_identity") != identity["digest"]:
            # The scope already proves request, intents, world and execution unchanged.
            # Record attributed reuse, never pretend a new independent judgment took place.
            source = _semantic_review(current)
            origin = source.get("reused_from_sha256") or sha256_json(source)
            current.update(check_label_identity=identity["digest"], reused_from_sha256=origin)
            _record_semantic_review(current)
        reviewed.append(current)
    bank["cases"] = merge_repair_cases([*bank["cases"], *reviewed])
    applicable = [case for case in bank["cases"]
                  if case.get("replay_verified") is True and case["provenance"] != "reference"]
    candidate.construction["cases"] = deepcopy([
        case for case in applicable if case["attempt_sha256"] in active_cases - active_audits
    ])
    candidate.construction["audit_cases"] = deepcopy([
        case for case in applicable if case["attempt_sha256"] in active_audits
    ])
    candidate.construction["audit_rejections"] = deepcopy(previous.construction.get("audit_rejections") or [])


def trial(
    attempt: Attempt,
    trial_id: str,
    provenance: str,
    *,
    target_check_ids: Optional[List[str]] = None,
) -> dict:
    return {
        "id": trial_id,
        "provenance": provenance,
        "trajectory": normalize_trajectory(attempt.trajectory),
        "final_state": deepcopy(attempt.final_state),
        "state_diff": attempt.state_diff,
        "termination_reason": attempt.termination_reason,
        "judge_decision": attempt.judge.decision,
        "judge_evidence": attempt.judge.evidence,
        "check_results": dict(attempt.judge.check_results),
        "request_satisfied": attempt.judge.request_satisfied,
        "request_gap": dict(attempt.judge.request_gap),
        "target_check_ids": list(target_check_ids or []),
    }


def reference_trial(task: Task) -> dict:
    """Convert the judged Reference to a grading case."""
    attempt = task.reference
    if attempt is None:
        raise ValueError("A judged reference is required for grading.")
    case = trial(attempt, "reference", "reference", target_check_ids=list(attempt.judge.check_results))
    stamp_case(task, case, replay_verified=True)
    for saved in (task.construction.get("repair_bank") or {}).get("cases") or []:
        if (saved.get("provenance") == "reference" and saved.get("attempt_sha256") == case["attempt_sha256"]
                and saved.get("check_label_identity") == case["check_label_identity"]
                and all(saved.get(key) == case.get(key) for key in (
                    "request_satisfied", "judge_decision", "check_results", "judge_evidence", "request_gap"))):
            return deepcopy(saved)
    return case


def narrow_evidence(trials: List[dict], init_state: dict, envs: List[str]) -> dict:
    """Scope the opening state and every trial to the evidence envs; return the opening state."""
    initial_state = {env: init_state[env] for env in envs if env in init_state}
    for trial in trials:
        if "full_final_state" not in trial:
            trial["full_final_state"] = deepcopy(trial["final_state"])
        full = trial["full_final_state"]
        trial["final_state"] = {env: full[env] for env in envs if env in full}
        trial["state_diff"] = render_state_diff(initial_state, trial["final_state"])
    return initial_state


def evidence_schema(tool_manager, envs: List[str]) -> str:
    """Tool and state schemas shown to the grading agents."""
    return (
        "# Tools\n" + render_tools(tool_manager.filter_tools(envs), mode="md")
        + "\n\n# State Schema\n" + tool_manager.get_config_schema(envs)
    )


async def run_audit_case(gen, context, task, grade_context, challenge: dict, case_id: str) -> dict:
    """Reuse Contrast's public edit/rollout execution, replay and independent labels."""
    from src.gen.grade_gen.contrast import ContrastCaseError, execute_contrast_case

    passing = challenge["expect"] == "pass"
    edit = None
    if "edit" in challenge:
        plan = task.construction["tool_calls"]
        edit = _resolve_edit(
            challenge["edit"], {step["id"]: step for step in plan}, plan,
            {tool["function"]["name"] for tool in context.assistant_tools},
        )
    # An Audit challenge varies the verified baseline
    case = await execute_contrast_case(
        gen, context, task, case_id=case_id,
        provenance="alternative" if passing else "near_miss",
        instruction=challenge["instruction"] + (
            "\nThis is an equivalent correct solution: complete every obligation correctly "
            "and differ from the baseline only as instructed."
            if passing else
            "\nFail only the assigned check, allowing unavoidable dependent outcomes, and keep "
            "other obligations correct."
        ),
        target_check_ids=[challenge["check_id"]],
        baseline=grade_context.trials[0],
        contrast_against=[grade_context.trials[0], *grade_context.audit_trials],
        expected=passing,
        edit=edit,
    )
    # Public execution captures the full opening world. Never discard a changed environment
    # merely because it was absent from the fixed GradeGen inputs: the Judge saw that state,
    # while the grader would not. Harmless reads outside the scope keep their full trajectory.
    initial = grade_context.initial_state
    opening = context.current_turn.init_state
    final = case.get("final_state")
    if not isinstance(final, dict):
        raise ContrastCaseError(f"{case_id} has no complete audit state capture.",
                                {**case, "replay_verified": False})
    missing = sorted(set(opening) - set(final))
    unexpected = sorted(set(final) - set(opening))
    invalid = sorted(env for env in final if not isinstance(final[env], dict))
    if missing or unexpected or invalid:
        raise ContrastCaseError(
            f"{case_id} has an invalid audit state capture: missing={missing}, "
            f"unexpected={unexpected}, non_object={invalid}.", {**case, "replay_verified": False},
        )
    outside_changes = sorted(
        env for env in opening if env not in initial
        and sha256_json(opening[env]) != sha256_json(final[env])
    )
    if outside_changes:
        raise ContrastCaseError(
            f"{case_id} changed environments outside the fixed grader evidence scope: "
            f"{outside_changes}; this case cannot be graded with the current inputs.",
            {**case, "scope_error": True},
        )
    case["full_final_state"] = deepcopy(final)
    case["final_state"] = {env: final[env] for env in initial}
    case["state_diff"] = render_state_diff(initial, case["final_state"])
    return case


async def generate_grader(gen, context: QueryGenContext, task: Optional[Task] = None) -> None:
    """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
    task = task or context.current_turn.current_task
    if task.reference is None or task.validity_status != "valid":
        raise ValueError("Contrast grading requires a verified reference.")
    if input_identity(gen, context, task) != task.construction.get("input_identity"):
        raise ValueError("Task inputs changed after contrast evidence was constructed.")
    bank = retain_repair_bank(task)
    reference = reference_trial(task)
    current = [reference, *(task.construction.get("cases") or [])]
    audit_cases = task.construction.get("audit_cases") or []
    current_keys = {attempt_identity(case) for case in current}
    audit_keys = {attempt_identity(case) for case in audit_cases} - current_keys
    all_cases = merge_repair_cases([*bank["cases"], *current, *audit_cases])
    trials = [case for case in all_cases if case["attempt_sha256"] in current_keys]
    audit_trials = [case for case in all_cases if case["attempt_sha256"] in audit_keys]
    retained_trials = [case for case in all_cases if case.get("replay_verified") is True
                       and case["attempt_sha256"] not in current_keys | audit_keys]
    scenario = context.current_scenario
    phase_by_id = {
        item.id: item
        for item in (scenario.phases if scenario else [])
    }
    required_envs = [
        env
        for phase_id in task.covered
        for env in (
            phase_by_id[phase_id].envs
            if phase_id in phase_by_id
            else []
        )
    ]
    opening = context.current_turn.init_state
    required_envs.extend(
        env for case in [*trials, *audit_trials, *retained_trials]
        for env, state in (case.get("full_final_state", case.get("final_state")) or {}).items()
        if env in opening and sha256_json(opening[env]) != sha256_json(state)
    )
    task_envs = select_evidence_envs(
        context.envs,
        required_envs,
        [case["trajectory"] for case in [*trials, *audit_trials, *retained_trials]],
        builtin_envs=gen.tool_manager.builtin_servers,
    )
    initial_state = narrow_evidence([*trials, *audit_trials, *retained_trials], context.current_turn.init_state, task_envs)
    for case in [*trials, *audit_trials, *retained_trials]:
        if case.get("scope_error"):
            case["scope_error"] = False  # the saved complete capture is now included in the fixed inputs
    grade_context = GradeGenContext(
        id=context.id,
        run_id=f"{len(context.turns)}:{task.candidate_index}",
        query=task.query,
        spec=task.spec,
        evidence=deepcopy(task.construction.get("evidence") or {}),
        history=render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario) + (
            "\n\n# Materialized Boundary\n" + render_materialized_boundary(context, task.covered[0])
            if task.covered else ""
        ),
        initial_state=initial_state,
        evidence_schema=evidence_schema(gen.tool_manager, task_envs),
        trials=trials,
        audit_trials=audit_trials,
        retained_trials=retained_trials,
        diagnostics=deepcopy(bank.get("diagnostics", [])),
        diagnostic_coverage=deepcopy(task.construction.get("grade_diagnostic_coverage") or {}),
        audit_rejections=deepcopy(task.construction.get("audit_rejections") or []),
        noop_check_results=deepcopy(task.construction["noop_check_results"]),
        noop_evidence=task.construction.get("noop_evidence", ""),
        input_identity=deepcopy(task.construction["input_identity"]),
        review={"accepted": task.validity_status == "valid"},
        reference_plan=deepcopy(task.construction["tool_calls"]),
        public_tool_names=[tool["function"]["name"] for tool in context.assistant_tools],
        env_refused_checks=list(task.construction.get("env_refused_checks") or ()),
    )
    grade_context.audit_case_runner = partial(run_audit_case, gen, context, task, grade_context)
    grade_context.collateral_seed = open_drift(
        gen.tool_manager, initial_state, task_envs, f"{context.id}-{grade_context.run_id}",
    )
    task.construction["collateral_seed"] = deepcopy(grade_context.collateral_seed)

    try:
        await gen.grade_gen.gen(grade_context)
    finally:
        task.grade_fcn = grade_context.grade_fcn
        task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
        task.grade_trustworthy = grade_context.trustworthy
        task.construction["audit_cases"] = deepcopy(grade_context.audit_trials)
        task.construction["audit_rejections"] = deepcopy(grade_context.audit_rejections)
        task.construction["cases"] = deepcopy([
            case for case in grade_context.trials if case.get("provenance") != "reference"
        ])
        task.construction["grade_feedback"] = deepcopy(grade_context.grade_feedback)
        task.construction["grade_validation_findings"] = deepcopy(grade_context.validation_findings)
        task.construction["grade_quality_profile"] = deepcopy(grade_context.quality_profile)
        task.construction["grade_diagnostic_coverage"] = deepcopy(grade_context.diagnostic_coverage)
        if grade_context.diagnostics:
            task.construction["repair_bank"]["diagnostics"] = deepcopy(grade_context.diagnostics)
        task.construction["repair_bank"]["cases"] = merge_repair_cases([
            *task.construction["repair_bank"]["cases"], *grade_context.retained_trials,
        ])
        retain_repair_bank(task)
        task.construction["grade_reports"] = {
            case_id: report.to_dict()
            for case_id, report in grade_context.grade_reports.items()
        }
        reference_report = grade_context.grade_reports.get("reference")
        if reference_report is not None and task.reference is not None:
            task.reference.grade_score = reference_report.reward
            task.reference.grade_success = reference_report.success
        gen.grade_gen.context_manager.close_session(context.id)

    gen.logger.logger.info(
        "🧮 Grade qualification %s",
        "passed" if task.grade_trustworthy else "failed",
    )
