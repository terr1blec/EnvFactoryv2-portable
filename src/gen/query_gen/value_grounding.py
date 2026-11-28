from __future__ import annotations

from src.utils.decorator import ModelOutputValidationError


CLASSIFICATIONS = {
    "unique_derivation", "multiple_supported", "missing_fact", "missing_rule", "reasoning_disagreement",
}


def frozen_value_targets(evidence: dict, preserved_check_ids=()) -> list[dict]:
    return [
        {"check_id": check_id, "assertion_id": assertion["id"], "row": row, "field": field}
        for check_id, entry in evidence.items() if check_id not in preserved_check_ids
        for assertion in entry.get("binding", {}).get("assertions", [])
        if assertion["op"] in {"rows_equal", "rows_include"}
        for row, _ in enumerate(assertion["expected"])
        for field in assertion["fields"]
    ]


def value_grounding_feedback(items: object, evidence: dict, preserved_check_ids=()) -> list[dict]:
    """Check complete cell coverage, not natural-language entailment or literal occurrence."""
    def require(condition, message):
        if not condition:
            raise ModelOutputValidationError(f"Review.value_grounding {message}")

    require(isinstance(items, list), "must be a list.")
    targets = frozen_value_targets(evidence, preserved_check_ids)
    coordinates = ("check_id", "assertion_id", "row", "field")
    remaining = {tuple(target[key] for key in coordinates) for target in targets}
    feedback = []
    for item in items:
        require(isinstance(item, dict) and set(item) == {
            *coordinates, "classification", "sources", "alternatives", "reason",
        }, "items need cell coordinates, classification, sources, alternatives and reason.")
        require(all(isinstance(item[key], str) for key in ("check_id", "assertion_id", "field"))
                and type(item["row"]) is int, "cell coordinates need string IDs/field and an integer row.")
        coordinate = tuple(item[key] for key in coordinates)
        require(coordinate in remaining, f"unknown or duplicate frozen cell {coordinate!r}.")
        remaining.remove(coordinate)
        classification = item["classification"]
        require(isinstance(classification, str) and classification in CLASSIFICATIONS,
                f"classification must be one of {sorted(CLASSIFICATIONS)}.")
        require(isinstance(item["reason"], str) and bool(item["reason"].strip()), "reason must be nonempty.")
        assertion = next(assertion for assertion in evidence[item["check_id"]]["binding"]["assertions"]
                         if assertion["id"] == item["assertion_id"])
        sources = item["sources"]
        require(isinstance(sources, list) and all(type(index) is int and 0 <= index < len(assertion["sources"])
                                                 for index in sources),
                "sources must index this frozen assertion's public sources (zero-based).")
        require(len(sources) == len(set(sources)), "sources must not repeat indexes.")
        alternatives = item["alternatives"]
        require(isinstance(alternatives, list) and all(isinstance(value, str) and value.strip()
                                                      for value in alternatives),
                "alternatives must list concrete candidate descriptions.")
        if classification in {"unique_derivation", "multiple_supported", "reasoning_disagreement"}:
            require(bool(sources), f"{classification} needs public source citations.")
        if classification == "multiple_supported":
            require(len({value.strip() for value in alternatives}) >= 2, "multiple_supported needs at least two distinct candidates.")
        if classification in {"unique_derivation", "reasoning_disagreement"}:
            require(not alternatives, f"{classification} cannot declare supported competing candidates.")
            continue
        feedback.append({
            "check_id": item["check_id"], "owner": "propose", "category": classification,
            "assertion_id": item["assertion_id"], "row": item["row"], "field": item["field"],
            "problem": f"Frozen value {coordinate!r}: {classification}: {item['reason']}",
            "suggestion": (
                "Supply the missing public fact or selection rule. If the choice belongs to the user, "
                "state their selection criterion in the request, not the computed answer. Otherwise change "
                "the binding to accept every publicly supported candidate; allowed_variation prose alone "
                "cannot override a frozen comparison. Keep multistep derivation from unique public premises. "
                "If essential facts or an authoritative arbiter cannot be made public, return to Design."
            ),
        })
    require(not remaining, f"must cover every frozen cell exactly once; missing {sorted(remaining)!r}.")
    return feedback
