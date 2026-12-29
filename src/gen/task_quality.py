"""Read historical quality waivers for independent task evaluation.

This adapter neither scores tasks nor restores the retired Review metadata API.
Missing receipts remain unknown; explicit or inferred waivers remain exclusions.
"""

_QUALITY_ONLY_REASONS = {"naturalness", "lever_leak"}


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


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
