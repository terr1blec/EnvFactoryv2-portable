"""Read private task-quality reports without turning model labels into semantic proof.

These adapters do not score tasks, run solvers or change their contracts. Missing reports
remain unknown; validated references establish only structural consistency of Review claims.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy

from src.gen.task_contract import CHECK_SEMANTIC_DIMENSIONS, DIFFICULTY_LEVERS
from src.utils.decorator import ModelOutputValidationError


_CHOICE_KINDS = {"consumer_selected", "tool_computed", "public_given"}
_QUALITY_ONLY_REASONS = {"naturalness", "lever_leak"}


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _decision_key(value: str) -> str:
    return " ".join(value.casefold().split())


def validate_check_semantics(value: object, check_ids: set[str]) -> list[dict]:
    """Validate optional annotations, not entailment. Unlisted checks remain unassessed."""
    if not isinstance(value, list):
        raise ModelOutputValidationError("Review.quality.check_semantics must be a list when supplied.")
    seen = set()
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"check_id", "dimensions", "evidence"}:
            raise ModelOutputValidationError("Each check_semantics item needs exactly check_id, dimensions and evidence.")
        check_id = item["check_id"]
        if not isinstance(check_id, str) or check_id not in check_ids or check_id in seen:
            raise ModelOutputValidationError("check_semantics check IDs must exist in Design and be unique.")
        dimensions = item["dimensions"]
        if (not isinstance(dimensions, list) or not dimensions
                or any(not isinstance(dimension, str) or dimension not in CHECK_SEMANTIC_DIMENSIONS
                       for dimension in dimensions)
                or len(set(dimensions)) != len(dimensions)):
            raise ModelOutputValidationError(
                "check_semantics dimensions must be a nonempty unique list from "
                + ", ".join(CHECK_SEMANTIC_DIMENSIONS) + "."
            )
        if not _text(item["evidence"]):
            raise ModelOutputValidationError("check_semantics evidence must be nonempty text supporting the owning intent.")
        result.append({"check_id": check_id, "dimensions": list(dimensions), "evidence": item["evidence"].strip()})
        seen.add(check_id)
    return result


def _choices(items: dict, quality: dict) -> tuple[list[dict] | None, str]:
    raw = quality.get("choices")
    if not isinstance(raw, list):
        return None, "unknown"
    levers = items.get("levers")
    leaked_ids = {item["choice_id"] for item in levers if isinstance(item, dict) and _text(item.get("choice_id"))
                  and item.get("leak") is not None
                  and (not isinstance(item["leak"], str) or item["leak"].strip())} if isinstance(levers, list) else set()
    # Exclude every ambiguous ID/decision, rather than accidentally joining the last duplicate.
    # Explicitly leaked decisions cannot earn residual credit through the choices count either.
    ids = Counter(item["id"] for item in raw if isinstance(item, dict) and _text(item.get("id")))
    decisions = Counter(_decision_key(item["decision"]) for item in raw
                        if isinstance(item, dict) and _text(item.get("decision")))
    valid = [item for item in raw if isinstance(item, dict)
             and all(_text(item.get(key)) for key in ("id", "kind", "decision", "evidence"))
             and item["kind"] in _CHOICE_KINDS and item["id"] not in leaked_ids and ids[item["id"]] == 1
             and decisions[_decision_key(item["decision"])] == 1]
    return valid, "reported" if len(valid) == len(raw) else "partial"


def _realized_levers(items: dict, choices: list[dict] | None) -> tuple[list[str] | None, str]:
    raw = items.get("levers")
    if not isinstance(raw, list):
        return None, "unknown"
    by_id = {item["id"]: item for item in choices or []}
    realized, decisions = [], set()
    incomplete, missing_choices, legacy_known = False, False, False
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("lever"), str) or item["lever"] not in DIFFICULTY_LEVERS:
            incomplete = True
            continue
        leak = item.get("leak")
        # Address objects, nonempty quotes and malformed leak values cannot earn residual credit.
        if leak is not None and not isinstance(leak, str):
            incomplete = True
            continue
        if leak and leak.strip():
            continue
        if "choice_id" in item:
            if choices is None:
                missing_choices = True
                continue
            choice_id = item["choice_id"]
            if choice_id == "":
                continue
            choice = by_id.get(choice_id) if isinstance(choice_id, str) else None
            if choice is None or choice["kind"] != "consumer_selected":
                incomplete = True
                continue
        else:
            # Legacy Review stored its decision/evidence directly on each lever.
            choice = item
            if not all(_text(choice.get(key)) for key in ("decision", "evidence")):
                if not all(isinstance(choice.get(key), str) and not choice[key].strip()
                           for key in ("decision", "evidence")):
                    incomplete = True
                continue
            legacy_known = True
        decision = _decision_key(choice["decision"])
        if decision in decisions or item["lever"] in realized:
            incomplete = True
            continue
        decisions.add(decision)
        realized.append(item["lever"])
    if missing_choices and not legacy_known:
        return None, "unknown"
    return realized, "partial" if incomplete or missing_choices else "reported"


def _check_semantics(items: dict, quality: dict) -> tuple[list[dict] | None, str]:
    raw = quality.get("check_semantics")
    checks = items.get("checks")
    if not isinstance(raw, list) or not isinstance(checks, list):
        return None, "unknown"
    check_ids = {item["check_id"] for item in checks if isinstance(item, dict) and _text(item.get("check_id"))}
    if not check_ids:
        return None, "unknown"
    ids = Counter(item["check_id"] for item in raw
                  if isinstance(item, dict) and _text(item.get("check_id")))
    valid = []
    for item in raw:
        if isinstance(item, dict) and _text(item.get("check_id")) and ids[item["check_id"]] == 1:
            try:
                valid.extend(validate_check_semantics([item], check_ids))
            except ModelOutputValidationError:
                pass  # Old/corrupt metadata is unassessed, not a reason to invent semantic coverage.
    complete = len(valid) == len(raw) and {item["check_id"] for item in valid} == check_ids
    return valid, "reported" if complete else "partial"


def review_quality_metrics(items: object) -> dict:
    """Project legacy/compact Review claims for export and private difficulty profiles.

    Counts/lists describe valid reports, never independently verified decisions. ``None``
    means unavailable; an explicit empty list has zero reported claims. ``partial`` warns
    that invalid/duplicate claims were excluded or some checks were not annotated.
    Raw quality (including choices/check_semantics evidence) is retained for audit.
    """
    items = items if isinstance(items, dict) else {}
    raw = items.get("quality")
    quality = deepcopy(raw) if isinstance(raw, dict) else {}
    present = bool(quality)
    choices, choices_status = _choices(items, quality)
    levers, levers_status = _realized_levers(items, choices) if present else (None, "unknown")
    semantics, semantics_status = _check_semantics(items, quality)
    return {
        **quality,
        "source": "review", "calibration": "unmeasured",
        "attribution_status": "review_reported" if present else "unknown",
        "choices_status": choices_status,
        "valid_choices": choices,
        "consumer_selected_count": (sum(item["kind"] == "consumer_selected" for item in choices)
                                    if choices is not None else None),
        "realized_levers": levers, "realized_levers_status": levers_status,
        "check_semantics_status": semantics_status, "valid_check_semantics": semantics,
        "check_dimensions": (sorted({dimension for item in semantics for dimension in item["dimensions"]})
                             if semantics is not None else None),
    }


def quality_acceptance(construction: object) -> dict:
    """Read explicit acceptance or infer a legacy unresolved quality-only waiver.

    A historical accepted Review without an acceptance receipt stays unknown, not passed.
    Only current findings are inspected: earlier repair findings are not inherited verdicts.
    """
    construction = construction if isinstance(construction, dict) else {}
    raw = construction.get("quality_acceptance")
    raw = raw if isinstance(raw, dict) else {}
    reasons = raw.get("reasons")
    reasons_valid = isinstance(reasons, list) and all(_text(reason) for reason in reasons)
    repair_count = raw.get("repair_count")
    explicit_valid = (raw.get("status") in ("passed", "waived") and reasons_valid
                      and type(repair_count) is int and repair_count >= 0 and raw.get("source") == "review")
    # Never erase a declared waiver merely because its ancillary metadata is incomplete.
    if raw.get("status") == "waived":
        return {"status": "waived", "reasons": list(reasons) if reasons_valid else ["quality_waiver"],
                "repair_count": repair_count if type(repair_count) is int and repair_count >= 0 else None,
                "source": "review", "provenance": "explicit" if explicit_valid else "incomplete_explicit"}
    judges = construction.get("judges")
    reviews = [construction.get("review"), judges.get("review") if isinstance(judges, dict) else None]
    for review in reviews:
        if not isinstance(review, dict):
            continue
        findings = review.get("feedback")
        quality_only = isinstance(findings, list) and bool(findings) and all(
            isinstance(item, dict) and item.get("owner") == "propose"
            and isinstance(item.get("reason"), str) and item["reason"] in _QUALITY_ONLY_REASONS
            and item.get("judge", "review") == "review" for item in findings
        )
        if review.get("quality_only") is True or quality_only:
            inferred_reasons = list(dict.fromkeys(
                item["reason"] for item in findings or []
                if isinstance(item, dict) and _text(item.get("reason"))
            )) if isinstance(findings, list) else []
            return {"status": "waived", "reasons": inferred_reasons or ["quality_only"],
                    "repair_count": None, "source": "review", "provenance": "legacy_quality_only"}
    if explicit_valid:
        return {"status": "passed", "reasons": list(reasons), "repair_count": repair_count,
                "source": "review", "provenance": "explicit"}
    return {"status": "unknown", "reasons": [], "repair_count": None, "source": "unknown",
            "provenance": "invalid_metadata" if "quality_acceptance" in construction else "legacy_missing"}
