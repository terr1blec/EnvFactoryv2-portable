from __future__ import annotations

import json

from src.utils.decorator import ModelOutputValidationError


CLASSIFICATIONS = {
    "unique_derivation", "multiple_supported", "missing_fact", "missing_rule", "reasoning_disagreement",
}


def source_handle(check_id: str, assertion_id: str, index: int) -> str:
    from urllib.parse import quote
    return f"{quote(check_id, safe='')}:{quote(assertion_id, safe='')}:s{index}"


def _protocol_error(message):
    error = ModelOutputValidationError(message)
    error.error_kind = "protocol_error"
    error.diagnostics = {"error_kind": "protocol_error", "message": message}
    return error


def _binding_assertions(entry: dict) -> list[dict]:
    binding = entry.get("binding", {}) if isinstance(entry, dict) else {}
    return [
        *binding.get("assertions", []),
        *(item for branch in binding.get("any_of", []) for item in branch),
    ]


def frozen_value_targets(evidence: dict, preserved_check_ids=()) -> list[dict]:
    return [
        {"check_id": check_id, "assertion_id": assertion["id"], "row": row, "field": field}
        for check_id, entry in evidence.items() if check_id not in preserved_check_ids
        for assertion in _binding_assertions(entry)
        if assertion["op"] in {"rows_equal", "rows_include"}
        for row, _ in enumerate(assertion["expected"])
        for field in assertion["fields"]
        if field not in (assertion.get("predicates") or {})
    ]


def grouped_value_targets(evidence: dict, preserved_check_ids=()) -> list[dict]:
    groups = {}
    for cell in frozen_value_targets(evidence, preserved_check_ids):
        key = (cell["check_id"], cell["assertion_id"], cell["field"])
        groups.setdefault(key, []).append(cell["row"])
    return [{"check_id": check, "assertion_id": assertion, "rows": rows, "field": field}
            for (check, assertion, field), rows in groups.items()]


def value_source_catalog(evidence: dict, preserved_check_ids=()) -> list[dict]:
    return [
        {"check_id": check_id, "assertion_id": assertion["id"],
         "sources": [{"index": index, "source": source,
                      "handle": source_handle(check_id, assertion["id"], index)} for index, source in enumerate(assertion["sources"])]}
        for check_id, entry in evidence.items() if check_id not in preserved_check_ids
        for assertion in _binding_assertions(entry)
        if assertion["op"] in {"rows_equal", "rows_include"} and assertion["expected"]
        and any(field not in (assertion.get("predicates") or {}) for field in assertion.get("fields", []))
    ]


def value_grounding_feedback(items: object, evidence: dict, preserved_check_ids=()) -> list[dict]:
    """Check complete cell coverage, not natural-language entailment or literal occurrence."""
    def require(condition, message):
        if not condition:
            raise _protocol_error(f"Review.value_grounding {message}")

    require(isinstance(items, list), "must be a list.")
    columns = {(t["check_id"], t["assertion_id"], t["field"]): t["rows"]
               for t in grouped_value_targets(evidence, preserved_check_ids)}
    remaining = {(c, a, r, f) for (c, a, f), rows in columns.items() for r in rows}
    feedback, cell_errors, invalid_assertions = [], [], set()
    for position, item in enumerate(items):
        base = {"check_id", "assertion_id", "field", "classification", "sources", "alternatives", "reason"}
        require(isinstance(item, dict) and set(item) in (base | {"row"}, base | {"rows"}),
                "items need exactly one of row/rows, IDs, field, classification, sources, alternatives and reason.")
        key = item["check_id"], item["assertion_id"], item["field"]
        require(all(isinstance(x, str) for x in key) and key in columns, "unknown frozen column.")
        rows = [item["row"]] if "row" in item else item["rows"]
        if rows == "all":
            rows = columns[key]
        require(isinstance(rows, list) and rows and all(type(r) is int and r >= 0 for r in rows),
                'rows must be "all" or a non-empty list of 0-based non-negative integers (never negative indexes like -1).')
        for r in rows:
            coordinate = (key[0], key[1], r, key[2])
            require(coordinate in remaining, f"unknown or duplicate frozen cell {coordinate!r}.")
            remaining.remove(coordinate)
        coordinate = (key[0], key[1], rows if "rows" in item else rows[0], key[2])
        classification = item["classification"]
        require(isinstance(classification, str) and classification in CLASSIFICATIONS,
                f"classification must be one of {sorted(CLASSIFICATIONS)}.")
        require(isinstance(item["reason"], str) and bool(item["reason"].strip()), "reason must be nonempty.")
        assertion = next(assertion for assertion in _binding_assertions(evidence[item["check_id"]])
                         if assertion["id"] == item["assertion_id"])
        sources = item["sources"]
        source_count = len(assertion["sources"])
        errors = []
        if not isinstance(sources, list):
            errors.append("sources must be a list of local integer indexes")
        else:
            handles = {source_handle(item["check_id"], item["assertion_id"], i): i for i in range(source_count)}
            resolved = [handles.get(index, -1) if isinstance(index, str) else index for index in sources]
            invalid = [index for index, local in zip(sources, resolved) if type(local) is not int or not 0 <= local < source_count]
            if invalid:
                errors.append(f"sources must index this frozen assertion's public sources (zero-based); invalid {invalid!r}")
            valid = [index for index in resolved if type(index) is int and 0 <= index < source_count]
            if len(valid) != len(set(valid)):
                errors.append("sources must not repeat indexes")
        alternatives = item["alternatives"]
        alternatives_valid = isinstance(alternatives, list) and all(
            isinstance(value, str) and value.strip() for value in alternatives
        )
        if not alternatives_valid:
            errors.append("alternatives must list concrete candidate descriptions")
        elif classification == "multiple_supported" and len({value.strip() for value in alternatives}) < 2:
            errors.append("multiple_supported needs at least two distinct candidates")
        elif classification in {"unique_derivation", "reasoning_disagreement"} and alternatives:
            errors.append(f"{classification} cannot declare supported competing candidates")
        if classification in {"unique_derivation", "multiple_supported", "reasoning_disagreement"} and sources == []:
            errors.append(f"{classification} needs public source citations; its authority claim is unverified")
        if errors:
            cell_errors.append(
                f"item {position} cell {coordinate!r}, supplied sources={sources!r}, "
                f"alternatives={alternatives!r}, allowed local indexes={list(range(source_count))!r}: "
                + "; ".join(errors)
            )
            invalid_assertions.add((item["check_id"], item["assertion_id"]))
            continue
        if classification in {"unique_derivation", "reasoning_disagreement"}:
            continue
        feedback.append({
            "error_kind": "semantic_finding",
            "check_id": item["check_id"], "owner": "propose", "category": classification,
            "assertion_id": item["assertion_id"], "field": item["field"],
            **({"rows": rows} if "rows" in item else {"row": rows[0]}),
            "problem": f"Frozen value {coordinate!r}: {classification}: {item['reason']}",
            "suggestion": (
                "Supply the missing public fact or selection rule. If the choice belongs to the user, "
                "state their selection criterion in the request, not the computed answer. Otherwise change "
                "the binding to accept every publicly supported candidate; allowed_variation prose alone "
                "cannot override a frozen comparison. Keep multistep derivation from unique public premises. "
                "If essential facts or an authoritative arbiter cannot be made public, return to Design."
            ),
        })
    if cell_errors:
        catalogs = [entry for entry in value_source_catalog(evidence, preserved_check_ids)
                    if (entry["check_id"], entry["assertion_id"]) in invalid_assertions]
        raise _protocol_error(
            "Review.value_grounding cell errors (no candidate verdict or content finding established):\n"
            + "\n".join(cell_errors)
            + "\nAllowed assertion-local sources with original definitions: "
            + json.dumps(catalogs, ensure_ascii=False)
            + "\nReassess from public evidence. Do not guess, clamp, drop or fabricate indexes, borrow another "
              "assertion's numbering, or relabel an unsupported claim as unique. multiple_supported requires "
              "cited support for the competing outcomes. Only report missing_fact or missing_rule when the "
              "public evidence establishes that specific defect; an unverified alternative alone does not."
            + (f"\nAlso missing frozen cells: {sorted(remaining)!r}." if remaining else "")
        )
    require(not remaining, f"must cover every frozen cell exactly once; missing {sorted(remaining)!r}.")
    return feedback
