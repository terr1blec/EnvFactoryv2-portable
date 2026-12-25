"""Strict, compact task assertions; no executable predicates or query language."""
from __future__ import annotations

from copy import deepcopy
import difflib
import re

from src.gen.task_contract import quotes_request
from src.utils.decorator import ModelOutputValidationError
from src.gen.grade_gen.helpers import _gg_added, _gg_decode, _gg_match_predicate, _gg_records, _gg_same, _gg_stable, _gg_touched


OPS = {"rows_equal", "rows_include", "unchanged"}
MAX_VARIATIONS = 3


def _require(condition, message):
    if not condition:
        raise ModelOutputValidationError(message)


def _path(value, label):
    _require(isinstance(value, list) and bool(value)
             and all(type(token) in (str, int) and (not isinstance(token, str) or token)
                     and (type(token) is not int or token >= 0) for token in value),
             f"{label} must be a nonempty JSON path array.")


def _fields(value, label, *, empty=False):
    _require(isinstance(value, list) and (empty or bool(value))
             and all(isinstance(item, str) and item for item in value)
             and len(value) == len(set(value)), f"{label} needs unique field names.")


def _validate_sources(sources, label: str, request: str, tools: set[str] | None) -> None:
    _require(isinstance(sources, list) and bool(sources), f"{label} needs authoritative sources.")
    for source in sources:
        _require(isinstance(source, dict), f"{label}.source must be an object.")
        kind = source.get("kind")
        if kind == "request":
            _require(set(source) == {"kind", "quote"} and isinstance(source["quote"], str)
                     and quotes_request(source["quote"], request),
                     f"{label}.source must quote the request (got {source.get('quote')!r}).")
        elif kind == "initial":
            _require(set(source) == {"kind", "env", "path", "tool"}
                     and isinstance(source["env"], str) and bool(source["env"]),
                     f"{label}.initial source needs env, path and public tool.")
            _path(source["path"], f"{label}.source.path")
            _require(isinstance(source["tool"], str) and bool(source["tool"])
                     and (tools is None or source["tool"] in tools), f"{label}.source.tool is not public.")
        elif kind == "tool":
            _require(set(source) == {"kind", "tool"} and isinstance(source["tool"], str)
                     and bool(source["tool"]) and (tools is None or source["tool"] in tools),
                     f"{label}.tool source must identify public tool documentation.")
        else:
            _require(False, f"{label}.source kind must be request, initial or tool.")


def supported_variations(evidence: dict) -> dict:
    """Declared routes in their check-local namespace, within the existing positive budget."""
    routes = {f"{check_id}/{route['id']}": route for check_id, entry in evidence.items()
              for route in entry.get("binding", {}).get("supported_variations", [])}
    _require(len(routes) <= MAX_VARIATIONS,
             f"Supported variation requirements exceed the existing {MAX_VARIATIONS}-case allowance; "
             "reduce the declared packet to feasible concrete routes before Contrast.")
    return routes


def validate_binding(value, request: str, *, tools: set[str] | None = None) -> dict:
    """Validate authored parameters; Review still owns authority and semantic completeness."""
    _require(isinstance(value, dict) and {"assertions", "allowed_variation"} <= set(value)
             <= {"assertions", "allowed_variation", "unbound_fields", "answer_facts", "supported_variations", "any_of"},
             "binding needs exactly assertions and allowed_variation, and optionally unbound_fields, "
             "answer_facts, supported_variations and any_of.")
    if "supported_variations" in value:
        routes = value["supported_variations"]
        _require(isinstance(routes, list) and len(routes) <= MAX_VARIATIONS,
                 f"binding.supported_variations must be a list of at most {MAX_VARIATIONS} concrete routes.")
        route_ids = set()
        for route in routes:
            _require(isinstance(route, dict) and set(route) == {"id", "kind", "description", "sources"},
                     "Each supported variation needs exactly id, kind, description and sources.")
            rid = route["id"]
            _require(isinstance(rid, str) and rid.isidentifier() and rid.isascii()
                     and not rid.startswith("_") and rid not in route_ids,
                     "Supported variation ids must be unique simple identifiers within each check.")
            route_ids.add(rid)
            _require(route["kind"] in ("recovery", "representation"),
                     f"{rid}.kind must be recovery or representation.")
            _require(isinstance(route["description"], str) and bool(route["description"].strip()),
                     f"{rid}.description must state a concrete executable difference and its invariants.")
            _validate_sources(route["sources"], rid, request, tools)
    unbound = value.get("unbound_fields", {})
    _require(
        isinstance(unbound, dict),
        'binding.unbound_fields maps "Env.collection.field" (or whole-collection "Env.collection") to why any value is acceptable.',
    )
    for key, reason in unbound.items():
        parts = key.replace("[*]", ".*").split(".") if isinstance(key, str) else []
        _require(len(parts) >= 2 and all(part.strip() for part in parts)
                 and "*" not in parts[0] and "*" not in parts[1]
                 and isinstance(reason, str) and bool(reason.strip()),
                 f'binding.unbound_fields entry {key!r} must map "Env.collection.field" (or "Env.collection") to a non-empty reason.')
    variation = value["allowed_variation"]
    _require(isinstance(variation, str) and bool(variation.strip()),
             "binding.allowed_variation must explain supported alternatives.")
    assertions = value["assertions"]
    _require(isinstance(assertions, list) and bool(assertions),
             "binding needs a non-empty list of assertions.")
    seen = set()

    def _validate_assertion_list(items, label: str) -> None:
        _require(isinstance(items, list) and bool(items), f"{label} must be a non-empty list of assertions.")
        for item in items:
            _require(isinstance(item, dict), "binding assertion must be an object.")
            op = item.get("op")
            _require(isinstance(op, str) and op in OPS, f"binding op must be one of {sorted(OPS)}.")
            required = {"id", "op", "scope", "sources"}
            required |= {"env", "path", "shape", "where", "ignore_fields"} if op == "unchanged" else {"fields", "expected"}
            # Inclusion lets stale and extra rows pass, so new bindings justify it; stored ones may omit it
            if op == "rows_include" and (tools is not None or "extras" in item):
                required |= {"extras"}
            optional = {"modality", "predicates"} | ({"trajectory"} if op != "unchanged" else set())
            modality = item.get("modality", "required")
            _require(
                isinstance(modality, str) and modality == "required",
                f"Unsupported assertion modality {modality!r}; only 'required' is supported.",
            )
            predicates = item.get("predicates", {})
            _require(isinstance(predicates, dict), "predicates must be a dictionary")
            item_fields = item.get("fields", []) if isinstance(item.get("fields"), list) else []
            identity_fields = [
                f for f in item_fields
                if isinstance(f, str) and (f in {"id", "record_id", "key"} or f.endswith("_id"))
            ]
            for field, spec in predicates.items():
                _require(isinstance(field, str) and field in item_fields, "predicate field must be a frozen field")
                _require(
                    field not in {"id", "record_id", "key"},
                    f"predicates cannot be attached to primary identity field {field!r}; use unbound_fields for tool-generated IDs.",
                )
                if field in identity_fields:
                    non_predicated_ids = [f for f in identity_fields if f not in predicates]
                    _require(
                        bool(non_predicated_ids),
                        f"predicates on identity field {field!r} require another non-predicated identity field in fields.",
                    )
                _require(isinstance(spec, dict), "predicate must be an object")
                pop = spec.get("op")
                keys = {"non_empty": {"op"}, "one_of": {"op", "values"}, "numeric_range": {"op", "min", "max"}, "contains_tokens": {"op", "tokens", "case_sensitive"}}
                _require(isinstance(pop, str) and pop in keys, "Unknown predicate op")
                _require(set(spec) <= keys[pop] and keys[pop] - {"case_sensitive"} <= set(spec), "Invalid predicate keys")
                if pop == "one_of":
                    _require(isinstance(spec["values"], list) and bool(spec["values"]), "one_of values must be nonempty")
                if pop == "contains_tokens":
                    _require(isinstance(spec["tokens"], list) and bool(spec["tokens"]) and all(isinstance(t, str) and t.strip() for t in spec["tokens"]), "tokens must be nonempty strings")
                    _require(type(spec.get("case_sensitive", False)) is bool, "case_sensitive must be boolean")
                if pop == "numeric_range":
                    import math
                    _require(all(type(spec[k]) in (int, float) and math.isfinite(spec[k]) for k in ("min", "max")), "range bounds must be finite numbers")
                    _require(spec["min"] <= spec["max"], "range bounds reversed")
            _require(required <= set(item) <= (required | optional),
                     f"{op} assertion has extra keys {sorted(set(item) - (required | optional), key=str)} "
                     f"and missing keys {sorted(required - set(item))}."
                     f" Assertion id: {item.get('id')!r}. Every {op} assertion needs exactly "
                     f"{sorted(required)}"
                     + (f" (optional: {sorted(optional)})" if optional else "")
                     + "; check every assertion in the packet."
                     + (" rows_include needs extras: why extra or leftover rows in this scope are harmless; "
                        "use rows_equal when they are not." if op == "rows_include" else ""))
            if "trajectory" in item:
                _require(type(item["trajectory"]) is bool, f"{item.get('id')}.trajectory must be boolean.")
            if "extras" in required:
                _require(isinstance(item["extras"], str) and bool(item["extras"].strip()),
                         f"{item.get('id')}.extras must say why extra or leftover rows are harmless.")
            aid = item["id"]
            _require(isinstance(aid, str) and aid.isidentifier() and aid.isascii() and not aid.startswith("_")
                     and aid not in seen, "Assertion ids must be unique simple identifiers within each check.")
            seen.add(aid)
            _require(isinstance(item["scope"], str) and bool(item["scope"].strip()),
                     f"{aid}.scope must describe the complete subject/relationship selection.")
            _validate_sources(item["sources"], aid, request, tools)
            if op == "unchanged":
                _require(isinstance(item["env"], str) and bool(item["env"]), f"{aid}.env is required.")
                _path(item["path"], f"{aid}.path")
                _fields(item["ignore_fields"], f"{aid}.ignore_fields", empty=True)
                _require(isinstance(item["where"], dict) and all(isinstance(key, str) and key for key in item["where"]),
                         f"{aid}.where must be field/value equalities; use {{}} for the whole collection.")
                _require(item["shape"] in ("object", "collection"), f"{aid}.shape must be object or collection.")
                _require(item["shape"] == "collection" or not item["where"], "Object preservation cannot use where.")
                _require(not set(item["where"]) & set(item["ignore_fields"]),
                         "Preservation cannot ignore relationship selector fields.")
            else:
                _fields(item["fields"], f"{aid}.fields")
                rows = item["expected"]
                _require(isinstance(rows, list) and (op != "rows_include" or bool(rows)),
                         f"{aid}.expected must be rows; inclusion cannot be vacuous.")
                _require(all(isinstance(row, dict) and set(row) == set(item["fields"]) for row in rows),
                         f"{aid}.expected rows must contain exactly the frozen fields.")
                for row_idx, row in enumerate(rows):
                    for field, spec in predicates.items():
                        _require(
                            _gg_match_predicate(row[field], spec),
                            f"{aid}.expected[{row_idx}].{field}={row[field]!r} does not satisfy its own "
                            f"predicate {spec!r}.",
                        )

    _validate_assertion_list(assertions, "binding.assertions")
    if "any_of" in value:
        alt_branches = value["any_of"]
        _require(isinstance(alt_branches, list) and 1 <= len(alt_branches) <= 2,
                 "binding.any_of must be a list of 1 to 2 alternative assertion lists (at most 3 total branches).")
        for idx, branch in enumerate(alt_branches):
            _validate_assertion_list(branch, f"binding.any_of[{idx}]")
    if "answer_facts" in value:
        _validate_answer_facts(value["answer_facts"], {item["id"]: item for item in assertions}, request)
    # No Python objects, NaN/Infinity, or non-string mapping keys in authored facts.
    import json
    def json_value(value):
        if isinstance(value, dict):
            return all(isinstance(key, str) and json_value(item) for key, item in value.items())
        if isinstance(value, list):
            return all(json_value(item) for item in value)
        return value is None or type(value) in (bool, str, int, float)
    _require(json_value(value), "binding must contain JSON types and string object keys.")
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ModelOutputValidationError(f"binding must contain finite JSON values: {exc}") from exc
    return deepcopy(value)


def _validate_answer_facts(facts, assertions: dict, request: str) -> None:
    from src.rewards.answer_delivery import (contract_from_bindings, contract_problems, expected_value_problem,
                                             field_type)

    _require(isinstance(facts, list) and bool(facts),
             "binding.answer_facts must be a nonempty list; omit it when the request asks to be told nothing.")
    used = set()
    for fact in facts:
        _require(isinstance(fact, dict) and set(fact) == {"assertion", "quote", "key", "fields"},
                 "Each answer_facts item needs exactly assertion, quote, key and fields.")
        target = assertions.get(fact["assertion"]) if isinstance(fact["assertion"], str) else None
        label = f"answer_facts[{fact['assertion']!r}]"
        _require(target is not None and target["op"] in ("rows_equal", "rows_include") and bool(target["expected"]),
                 f"{label} must name a rows_equal or rows_include assertion of this binding with literal "
                 "expected rows; dynamic expected=[] facts cannot be delivered.")
        _require(fact["assertion"] not in used, f"{label} appears twice.")
        used.add(fact["assertion"])
        _require(isinstance(fact["quote"], str) and quotes_request(fact["quote"], request),
                 f"{label}.quote must quote the request words that ask to be told these facts.")
        fields = fact["fields"]
        _require(isinstance(fields, dict) and bool(fields) and set(fields) <= set(target["fields"]),
                 f"{label}.fields must map some of {target['fields']} to answer fact types.")
        for name, kind in fields.items():
            try:
                kind, _ = field_type(kind)
            except ValueError as exc:
                raise ModelOutputValidationError(f"{label}.fields.{name}: {exc}") from exc
            for row in target["expected"]:
                problem = expected_value_problem(kind, row[name])
                _require(problem is None, f"{label}.fields.{name}: {problem}, not {row[name]!r}.")
        key = fact["key"]
        if key is None:
            _require(len(target["expected"]) == 1 and "id" not in fields.values(),
                     f"{label}.key may be null only for a one-row summary without id fields; name the row's "
                     "identifier field as key.")
        else:
            _require(isinstance(key, str) and fields.get(key) == "id",
                     f"{label}.key must be one of its fields typed id. Either add that id field to fields "
                     "with type 'id', or set key to null for a singleton summary without id fields.")
            keys = [str(row[key]).casefold() for row in target["expected"]]
            _require(len(keys) == len(set(keys)), f"{label}.key must identify each expected row uniquely.")
    problems = contract_problems(contract_from_bindings(
        {"binding": {"assertions": list(assertions.values()), "answer_facts": facts}}))
    _require(not problems, "\n".join(problems))


def _all_binding_assertions(binding: dict) -> list[dict]:
    """Return primary assertions plus all alternative any_of branch assertions."""
    if not isinstance(binding, dict):
        return []
    return [
        *binding.get("assertions", []),
        *(item for branch in binding.get("any_of", []) for item in branch),
    ]


def clause_binding_problems(assertions: dict, mandatory_fields: dict, evidence: dict) -> list[str]:
    """Validate Review's compact field ledger, not natural-language entailment.

    A clause names existing assertion projections (including derived event facts). Mandatory
    stored fields point to those projections; an empty disposition explicitly leaves a gap.
    Declaring a field arbitrary anywhere cannot discharge its mandatory clause elsewhere.
    """
    _require(isinstance(assertions, dict), "Review clause assertions must map checks to assertions.")
    problems = []
    branches_by_check = {
        cid: [entry.get("binding", {}).get("assertions", []), *entry.get("binding", {}).get("any_of", [])]
        for cid, entry in evidence.items()
    }
    all_frozen = {
        cid: {item["id"]: item for branch in branches for item in branch}
        for cid, branches in branches_by_check.items()
    }
    for check_id, linked in assertions.items():
        _require(isinstance(linked, dict), "Review clause assertions must map assertion ids to fields.")
        frozen = all_frozen.get(check_id, {})
        if not frozen or not linked:
            problems.append(f"Review clause needs an existing check and nonempty assertion ids: {check_id}.")
        for assertion_id, fields in linked.items():
            _require(isinstance(fields, list) and all(isinstance(field, str) and field for field in fields),
                     f"Review.{check_id}/{assertion_id}.fields must be field names.")
            fields[:] = dict.fromkeys(fields)
            assertion = frozen.get(assertion_id)
            if assertion is None:
                problems.append(
                    f"Review must cite {check_id}'s frozen assertion ids ({sorted(frozen)}), not {assertion_id}."
                )
                continue
            if not fields:
                if assertion["op"] != "unchanged":
                    problems.append(f"Review.{check_id}/{assertion_id} compares no fields.")
            elif assertion["op"] == "unchanged":
                if set(fields) & set(assertion["ignore_fields"]):
                    problems.append(f"Review.{check_id}/{assertion_id} cites ignored preservation fields.")
            elif not set(fields) <= set(assertion["fields"]):
                problems.append(
                    f"Review.{check_id}/{assertion_id} cites fields absent from its frozen projection "
                    f"(available: {assertion['fields']})."
                )
    _require(isinstance(mandatory_fields, dict), "Review.mandatory_fields must be a field-disposition object.")
    unbound = [
        (field, check_id) for check_id, entry in evidence.items()
        for field in entry.get("binding", {}).get("unbound_fields", {})
    ]
    environments = {source["env"] for entry in evidence.values()
                    for branch in [entry.get("binding", {}).get("assertions", []), *entry.get("binding", {}).get("any_of", [])]
                    for assertion in branch
                    for source in [assertion, *assertion.get("sources", [])] if "env" in source}
    for path, disposition in mandatory_fields.items():
        _require(isinstance(path, str), "Review.mandatory_fields keys must be paths.")
        # Review sometimes prefixes the placeholder namespace or indexes a keyed collection.
        parts = path.split(".")
        if len(parts) >= 4 and parts[0] == "Env" and parts[1] in environments:
            parts = parts[1:]
        if len(parts) < 3 or not all(parts):
            problems.append(f"Review mandatory field {path} needs an Env.collection.field path.")
            continue
        parts[1] = parts[1].split("[", 1)[0]
        canonical_path = ".".join(parts)
        _require(isinstance(disposition, list) and (not disposition or len(disposition) == 3)
                 and all(isinstance(part, str) and part for part in disposition),
                 f"Review mandatory field {path} needs [check_id, assertion_id, compared_field] or [].")
        disp_valid = False
        disp_is_join = False
        disp_check_id = None
        if disposition:
            disp_check_id, assertion_id, field = disposition
            assertion = all_frozen.get(disp_check_id, {}).get(assertion_id)
            if assertion is None:
                avail = {cid: sorted(aids) for cid, aids in all_frozen.items() if aids}
                problems.append(
                    f"Review mandatory field {path} must cite a frozen check and assertion id "
                    f"(available: {avail})."
                )
            elif assertion["op"] == "unchanged":
                scope = f"{assertion['env']}.{assertion['path'][0]}"
                if parts[:2] != [assertion["env"], str(assertion["path"][0])]:
                    problems.append(f"Review mandatory field {path} points to a different preservation scope ({scope}).")
                elif parts[2] in assertion["ignore_fields"] or field in assertion["ignore_fields"]:
                    problems.append(f"Mandatory field {path} is ignored by {disp_check_id}/{assertion_id}.")
                else:
                    linked_fields = assertions.setdefault(disp_check_id, {}).setdefault(assertion_id, [])
                    if field not in linked_fields:
                        linked_fields.append(field)
                    disp_valid = True
            elif field not in assertion["fields"]:
                problems.append(
                    f"Review mandatory field {path} cites {field!r} which is not in "
                    f"{disp_check_id}/{assertion_id}'s frozen fields ({assertion['fields']})."
                )
            else:
                linked_fields = assertions.setdefault(disp_check_id, {}).setdefault(assertion_id, [])
                if field not in linked_fields:
                    linked_fields.append(field)
                disp_valid = True
                disp_is_join = assertion.get("expected") == [] or _compared_via_join(parts[-1], {field})
            if disp_valid and len(branches_by_check.get(disp_check_id, ())) > 1:
                # A mandatory field on an any_of check must be enforced by EVERY branch, not just one.
                def _branch_covers(branch_items) -> bool:
                    for item in branch_items:
                        if item.get("op") == "unchanged":
                            if (parts[:2] == [item.get("env"), str((item.get("path") or [""])[0])]
                                    and parts[2] not in item.get("ignore_fields", [])
                                    and field not in item.get("ignore_fields", [])):
                                return True
                        elif field in (item.get("fields") or []):
                            return True
                    return False

                missing_branches = [
                    idx for idx, branch_items in enumerate(branches_by_check[disp_check_id])
                    if not _branch_covers(branch_items)
                ]
                if missing_branches:
                    disp_valid = False
                    problems.append(
                        f"Mandatory field {path} is not enforced across all branches of {disp_check_id} "
                        f"(missing in branch index(es) {missing_branches})."
                    )
        else:
            problems.append(f"Mandatory field {path} has no compared-field disposition.")
        for waived, waived_check_id in unbound:
            # Another check's waiver (sibling row/producer) or a dynamic-join comparison
            # (expected=[] mismatch predicate / derived join field) does not weaken this assertion.
            if disp_valid and (waived_check_id != disp_check_id or disp_is_join):
                continue
            if _waived_matches(canonical_path, waived) or _waived_matches(waived, canonical_path):
                problems.append(f"Mandatory field {path} conflicts with {waived_check_id}.unbound_fields[{waived!r}].")
    return problems


def answer_field_problems(answer_fields: dict, evidence: dict) -> list[str]:
    """Review's inventory of facts a sentence asks to be told, against the frozen answer_facts.

    Each listed field names a frozen row assertion; an inventory entry no answer_facts item
    delivers is a contract gap. Citation mistakes are Review's own ("Review ..." problems).
    """
    _require(isinstance(answer_fields, dict), "Review.answer_fields must map checks to assertions.")
    problems = []
    for check_id, linked in answer_fields.items():
        _require(isinstance(linked, dict) and all(
            isinstance(fields, list) and fields and all(isinstance(field, str) and field for field in fields)
            for fields in linked.values()),
            f"Review.answer_fields.{check_id} must map frozen assertion ids to requested field names.")
        binding = (evidence.get(check_id) or {}).get("binding") or {}
        assertions = {item["id"]: item for item in binding.get("assertions", [])}
        facts = {fact["assertion"]: fact["fields"] for fact in binding.get("answer_facts") or ()}
        for assertion_id, fields in linked.items():
            assertion = assertions.get(assertion_id)
            if assertion is None or assertion["op"] == "unchanged" or not set(fields) <= set(assertion["fields"]):
                problems.append(
                    f"Review.answer_fields.{check_id}/{assertion_id} must cite a frozen row assertion and its "
                    f"compared fields (available: { {key: item.get('fields') for key, item in assertions.items()} })."
                )
                continue
            undelivered = [field for field in fields if field not in facts.get(assertion_id, {})]
            if undelivered:
                problems.append(
                    f"The request asks to be told {check_id}/{assertion_id} fields {undelivered}, but no "
                    "binding.answer_facts item freezes them for the final reply."
                )
    return problems


def validate_binding_paths(evidence: dict, initial: dict) -> None:
    """Resolve all opening paths and report the complete packet's defects before paid review."""
    from src.rewards.answer_delivery import contract_from_bindings, contract_problems
    supported_variations(evidence)
    errors = contract_problems(contract_from_bindings(
        {check_id: entry["binding"] for check_id, entry in evidence.items() if "binding" in entry}))
    for check_id, entry in evidence.items():
        binding = entry.get("binding", {})
        for assertion in [*_all_binding_assertions(binding), *binding.get("supported_variations", [])]:
            references = [source for source in assertion["sources"] if source["kind"] == "initial"]
            if assertion.get("op") == "unchanged":
                references.append(assertion)
            for source in references:
                try:
                    _require(source["env"] in initial,
                             f"Binding environment {source['env']!r} is absent. Available exact keys: "
                             f"{sorted(initial)}. Use the environment key, not its lowercase tool prefix.")
                    from src.gen.grade_gen.helpers import _gg_path
                    try:
                        value = _gg_path(initial, source["env"], source["path"])
                    except (ValueError, KeyError, TypeError, IndexError) as exc:
                        raise ModelOutputValidationError(
                            f"Binding path does not resolve: {source['path']!r}: {exc}. " + _path_hint(initial, source)
                        ) from exc
                    if source is assertion:
                        _require(isinstance(value, (dict, list)), "unchanged needs an object or collection.")
                        from src.gen.grade_gen.helpers import _gg_preserved
                        try:
                            _gg_preserved(assertion, initial, initial)
                        except (ValueError, KeyError, TypeError, IndexError) as exc:
                            raise ModelOutputValidationError(f"Invalid preservation binding: {exc}") from exc
                except ModelOutputValidationError as exc:
                    error = f"{check_id}/{assertion['id']}: {exc}"
                    if error not in errors:
                        errors.append(error)
    if errors:
        raise ModelOutputValidationError(
            "Invalid opening bindings; correct every listed source, preservation scope or answer fact:\n"
            + "\n".join(errors)
        )


def _path_hint(initial: dict, source: dict) -> str:
    """Where a stored path stops resolving and which stored keys exist there; API fields may differ."""
    from src.gen.grade_gen.helpers import _gg_path
    path = list(source["path"])
    for depth in range(len(path) - 1, -1, -1):
        try:
            value = _gg_path(initial, source["env"], path[:depth])
        except (ValueError, KeyError, TypeError, IndexError):
            continue
        if isinstance(value, dict):
            keys = sorted(value)[:25]
            nearest = ""
            if depth < len(path):
                missing = str(path[depth])
                matches = difflib.get_close_matches(missing, [str(k) for k in value], n=3, cutoff=0.45)
                if matches:
                    nearest = f" Nearest keys for {missing!r}: {matches}."
            return (
                f"{path[:depth]!r} resolves in stored state and holds {keys}.{nearest} "
                "Bind to stored fields, not API response fields."
            )
        summary = f"a list of {len(value)} items" if isinstance(value, list) else type(value).__name__
        return f"{path[:depth]!r} resolves in stored state and holds {summary}; bind to stored fields, not API response fields."
    return ""


def bound_evidence(evidence: dict) -> bool:
    return bool(evidence) and all("binding" in entry for entry in evidence.values())


def is_readonly_delivery_subgoal(evidence: dict, check_id: str) -> bool:
    """True when a read-only check covers every non-unchanged assertion with non-trivial answer_facts."""
    from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery

    binding = (evidence.get(check_id) or {}).get("binding") or {}
    facts = binding.get("answer_facts") or []
    if not facts:
        return False
    delivered_aids = {item.get("assertion") for item in facts if isinstance(item, dict)}
    # answer_facts only addresses primary assertions; any_of branches are
    # alternate state routes but the host delivery contract is still checked
    # independently of which branch observe() selected.
    primary = [a for a in binding.get("assertions") or () if isinstance(a, dict)]
    non_unchanged = [a for a in primary if a.get("op") != "unchanged"]
    if not non_unchanged or not all(a.get("id") in delivered_aids for a in non_unchanged):
        return False
    contract = contract_from_bindings({check_id: binding})
    return bool(contract) and not evaluate_delivery(contract, "")["passed"]


def answer_fact_checks(evidence: dict) -> set[str]:
    """Check IDs whose host delivery contract grades the attempt's final reply."""
    checks = set()
    for check_id, entry in (evidence or {}).items():
        if not isinstance(entry, dict):
            continue
        binding = entry.get("binding")
        if isinstance(binding, dict) and isinstance(binding.get("answer_facts"), list) and binding["answer_facts"]:
            checks.add(check_id)
    return checks


def resolved_binding_sources(evidence: dict, initial: dict) -> dict:
    """Opening sources and stored preservation field names for Review; no derived readback."""
    from src.gen.grade_gen.helpers import _gg_path
    facts = {}
    for check_id, entry in evidence.items():
        sources = facts[check_id] = []
        binding = entry.get("binding", {})
        for assertion in [*_all_binding_assertions(binding), *binding.get("supported_variations", [])]:
            sources.extend(
                {**source, "value": deepcopy(_gg_path(initial, source["env"], source["path"]))}
                for source in assertion["sources"] if source["kind"] == "initial"
            )
            if assertion.get("op") != "unchanged":
                continue
            target = _gg_path(initial, assertion["env"], assertion["path"])
            rows = [target] if assertion["shape"] == "object" else (
                list(target.values()) if isinstance(target, dict) else target
            )
            sources.append({
                "kind": "stored_shape", "assertion_id": assertion["id"],
                "env": assertion["env"], "path": deepcopy(assertion["path"]),
                "shape": assertion["shape"],
                "fields": sorted({key for row in rows if isinstance(row, dict) for key in row}),
            })
    return facts


def _gg_leaves(value, path=""):
    """Stored/call values as leaf paths; empty containers remain meaningful values."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _gg_leaves(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _gg_leaves(item, f"{path}.{index}" if path else str(index))
    else:
        yield path, value


_ISO_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T")


def _gg_choices(initial, final, trajectory):
    """Stable changed values supplied by public call arguments, not generated bookkeeping."""
    initial_strings = {
        value for _, value in _gg_leaves(initial or {})
        if isinstance(value, str) and value
    }
    seen_arg_strings: set[str] = set()
    minted_strings: set[str] = set()
    arguments = []
    for event in trajectory or []:
        tool_name = str(event.get("name") or "")
        short_name = tool_name.split("_", 1)[-1]
        # Read arguments are selectors and filters. Only arguments from write-like calls
        # can establish that a value was deliberately supplied for a mutated field.
        is_write_call = not tool_name
        if tool_name:
            from src.gen.env_gen.checks import is_read_tool
            is_write_call = not is_read_tool(short_name)
        if not is_write_call:
            continue
        for path, value in _gg_leaves(_gg_decode(event.get("arguments")) or {}):
            if isinstance(value, str) and value:
                if value in minted_strings:
                    continue
                seen_arg_strings.add(value)
            arguments.append((path.rsplit(".", 1)[-1], value))
        for _, res_val in _gg_leaves(_gg_decode(event.get("result")) or {}):
            if (isinstance(res_val, str) and res_val
                    and res_val not in initial_strings
                    and res_val not in seen_arg_strings
                    and not _ISO_DATETIME_RE.match(res_val)):
                minted_strings.add(res_val)
    written = _gg_touched(initial, final)
    for env, collections in _gg_added(initial, final).items():
        records = _gg_records(final[env])
        for name, keys in collections.items():
            for key in keys:
                written.setdefault(env, {}).setdefault(name, {})[key] = list(_gg_stable(records[name][key]))
    for env, collections in written.items():
        before_records = _gg_records((initial or {}).get(env))
        records = _gg_records((final or {}).get(env))
        for name, keys in collections.items():
            before_col = before_records.get(name, {})
            for key, fields in keys.items():
                record = records.get(name, {}).get(key)
                if record is None:
                    continue
                old_rec = before_col.get(key)
                old_leaves = dict(_gg_leaves(_gg_stable(old_rec))) if old_rec is not None else {}
                stable = _gg_stable(record)
                for field in fields:
                    if field not in stable:
                        continue
                    for path, value in _gg_leaves(stable[field], field):
                        if path in old_leaves and _gg_same(old_leaves[path], value):
                            continue
                        leaf = path.rsplit(".", 1)[-1]
                        is_iso_ts = isinstance(value, str) and bool(_ISO_DATETIME_RE.match(value))
                        if any((arg == leaf or (isinstance(value, str) and bool(value) and not is_iso_ts))
                               and _gg_same(value, supplied) for arg, supplied in arguments):
                            if isinstance(record, list):
                                path = path.split(".", 1)[1] # Strip only an actual stored version index.
                            yield env, name, key, path, value


_JOIN_FIELD_TOKENS = frozenset({
    "same", "match", "matches", "matched", "equal", "equals", "eq", "aligned", "align",
    "parity", "mirrors", "mirror", "agrees", "agree", "agreement", "consistent", "join", "joined",
})
_INTERIOR_INDEX_RE = re.compile(r"\.\d+(?=\.)")


def _waiver_path(path: str, environments) -> str:
    """Strip a placeholder namespace only when a real environment and collection follow."""
    parts = path.replace("[*]", ".*").split(".")
    if len(parts) >= 3 and parts[0] == "Env" and parts[1] in environments and "Env" not in environments:
        parts = parts[1:]
    while len(parts) > 2 and parts[-1] == "*":
        parts.pop()
    return ".".join(parts)


def effective_unbound_fields(evidence: dict, initial: dict, final: dict) -> set[str]:
    """Collection waivers are for additions only. Updates need field-specific waivers."""
    paths = {_waiver_path(path, final or {}) for entry in evidence.values()
             for path in (entry.get("binding") or {}).get("unbound_fields", {})}
    if any(path.count(".") == 1 for path in paths):
        paths.difference_update(f"{env}.{name}" for env, collections in _gg_touched(initial, final).items()
                                for name in collections)
    return paths


def _waived_matches(qualified: str, waived: str) -> bool:
    """Match field prefixes and list selectors without crossing collection boundaries."""
    w = _waiver_path(waived, {qualified.split(".", 1)[0]})
    if "." not in w or w.split(".", 2)[:2] != qualified.split(".", 2)[:2]:
        return False
    if qualified == w or qualified.startswith(w + "."):
        return True
    norm_q = _INTERIOR_INDEX_RE.sub(".*", qualified)
    norm_w = _INTERIOR_INDEX_RE.sub(".*", w)
    if norm_q == norm_w or norm_q.startswith(norm_w + "."):
        return True
    stripped_q = _INTERIOR_INDEX_RE.sub("", qualified)
    return stripped_q == w or stripped_q.startswith(w + ".")


def _compared_via_join(leaf: str, compared: set[str]) -> bool:
    """Whether `compared` contains a derived join field (e.g. `same_config_digest`, `plan_version_matches`)."""
    if len(leaf) < 4:
        return False
    pattern = re.compile(rf"(?:^|_){re.escape(leaf)}(?:_|$)")
    for comp in compared:
        if comp == leaf or not pattern.search(comp):
            continue
        remainder = pattern.sub("_", comp).strip("_")
        tokens = {tok for tok in remainder.split("_") if tok}
        if tokens & _JOIN_FIELD_TOKENS:
            return True
    return False


def _version_base(record_key: str) -> str:
    """Base business key before a version delimiter (`@v2`, `#v2`, `@2`, `:2`, `#2`, or `\\x1f2`)."""
    text = str(record_key)
    for sep in ("@v", "#v", "@", ":", "#", "\x1f"):
        if sep in text:
            head, tail = text.rsplit(sep, 1)
            if tail.isdigit():
                return head
    return text


def _scope_mentions_collection(scope_text: str, env: str, collection: str) -> bool:
    """Whether an assertion's scope prose/JSON explicitly targets `(env, collection)`."""
    if not scope_text or not isinstance(scope_text, str):
        return False
    parts = [part for part in collection.split("_") if part]
    if not parts:
        return False
    pattern = r"[_\s-]+".join(re.escape(part) for part in parts)
    return bool(re.search(rf"(?<![A-Za-z0-9_]){pattern}(?![A-Za-z0-9_])", scope_text, re.IGNORECASE))


def _named_scope_targets(scope_text, collections):
    return {
        (env, col) for env, col in collections
        if _scope_mentions_collection(scope_text, env, col)
        and (env in scope_text or sum(1 for _, c in collections if c == col) == 1)
    }


def stale_unbound_field_conflicts(evidence: dict, initial: dict, final: dict, trajectory: list) -> list[dict]:
    """Find literal row comparisons that contradict a field waiver in the same check."""
    from src.gen.evidence import normalize_trajectory

    mutated_collections = {
        (env, name) for env, name, _, _, _ in _gg_choices(initial, final, normalize_trajectory(trajectory))
    }
    conflicts = []
    for check_id, entry in sorted(evidence.items()):
        binding = entry.get("binding") or {}
        unbound = binding.get("unbound_fields") or {}
        if not unbound:
            continue
        paths = [(key, *parts) for key in sorted(unbound)
                 if len(parts := _waiver_path(key, final or {}).split(".", 2)) == 3]
        waived_scopes = {(env, coll) for _, env, coll, _ in paths}
        assertions = []
        for assertion in _all_binding_assertions(binding):
            op, expected = assertion.get("op"), assertion.get("expected")
            zero_violations = op == "rows_equal" and expected == []
            if op not in ("rows_equal", "rows_include") or (not expected and not zero_violations):
                continue
            sources = {
                (s["env"], s["path"][0]) for s in assertion.get("sources", [])
                if s.get("env") and s.get("path")
            }
            fields = set(assertion.get("fields") or [])
            scopes = _named_scope_targets(assertion.get("scope"), mutated_collections | waived_scopes)
            if not scopes:
                # A direct source can identify the waived collection even without a reference choice there.
                scopes = sources & (mutated_collections | waived_scopes) if mutated_collections else sources
            if not scopes and not any(set(f.split("_")) & _JOIN_FIELD_TOKENS for f in fields):
                scopes = waived_scopes & mutated_collections
            assertions.append((assertion["id"], scopes or sources, fields, zero_violations))

        for key, env, coll, field in paths:
            leaf = field.rsplit(".", 1)[-1]
            for assertion_id, scopes, fields, zero_violations in assertions:
                if zero_violations and (leaf in {"id", "record_id", "key"} or leaf.endswith("_id")):
                    continue
                if scopes and (env, coll) not in scopes:
                    continue
                parent = next((f for f in sorted(fields) if field.startswith(f + ".")), None)
                matched = field if field in fields else (leaf if leaf in fields else parent)
                if matched is not None and not _compared_via_join(leaf, fields):
                    conflicts.append({"check": check_id, "unbound_field": key,
                                      "assertion": assertion_id, "compared_field": matched})
                    break
    return conflicts


def _check_has_row_assertion_for(assertions: list[dict], env: str, collection: str) -> bool:
    """Whether a check also has a rows_equal/rows_include assertion targeting `(env, collection)`."""
    for assertion in assertions:
        if assertion.get("op") not in ("rows_equal", "rows_include"):
            continue
        sources = assertion.get("sources") or []
        if any(s.get("env") == env and (s.get("path") or [None])[0] == collection for s in sources):
            return True
        scope_text = assertion.get("scope") or ""
        if _scope_mentions_collection(scope_text, env, collection) and (
            env in scope_text or any(s.get("env") == env for s in sources)
        ):
            return True
    return False


def unchanged_unbound_field_conflicts(evidence: dict) -> list[dict]:
    """Find same-check waivers for fields a preservation assertion still freezes."""
    conflicts = set()
    for check_id, entry in sorted(evidence.items()):
        binding = entry.get("binding") or {}
        unbound = binding.get("unbound_fields") or {}
        if not unbound:
            continue
        all_assertions = _all_binding_assertions(binding)
        for assertion in all_assertions:
            env, path = assertion.get("env"), assertion.get("path")
            if assertion.get("op") != "unchanged" or not env or not isinstance(path, list) or not path:
                continue
            collection = str(path[0])
            narrowly_scoped = assertion.get("shape") == "object" or bool(assertion.get("where"))
            if narrowly_scoped and _check_has_row_assertion_for(all_assertions, env, collection):
                continue
            ignored = set(assertion.get("ignore_fields") or ())
            for key in sorted(unbound):
                parts = _waiver_path(key, {env}).split(".")
                if len(parts) == 2 and parts == [env, collection]:
                    # ignore_fields contains literal field names, never a wildcard.
                    conflicts.add((check_id, assertion["id"], key, "*"))
                elif len(parts) >= 3 and parts[:2] == [env, collection] and parts[2] not in ignored:
                    conflicts.add((check_id, assertion["id"], key, parts[2]))
    return [
        {"check": check, "assertion": assertion, "unbound_field": key, "field": field}
        for check, assertion, key, field in sorted(conflicts)
    ]


def prune_stale_unbound_fields(evidence: dict, initial: dict, final: dict, trajectory: list) -> list[dict]:
    """Remove redundant same-check waivers without exposing a new undisposed choice."""
    conflicts = stale_unbound_field_conflicts(evidence, initial, final, trajectory)
    removed = []
    for conflict in conflicts:
        binding = evidence[conflict["check"]]["binding"]
        unbound = binding.get("unbound_fields") or {}
        key = conflict["unbound_field"]
        if key not in unbound:
            continue
        removed.append((binding, key, unbound[key]))
        unbound.pop(key)
    if not removed:
        return []
    exposed = undisposed_choices(evidence, initial, final, trajectory)
    if exposed:
        for binding, key, reason in removed:
            binding.setdefault("unbound_fields", {})[key] = reason
        return []
    for binding, _, _ in removed:
        if not binding.get("unbound_fields"):
            binding.pop("unbound_fields", None)
    return conflicts


def _assertion_target_scopes(assertion: dict, binding: dict, mutated_collections: set[tuple[str, str]]) -> list[tuple[str, list]]:
    scope_text = assertion.get("scope") or ""
    scope_targets = [
        (env, [col]) for env, col in sorted(_named_scope_targets(scope_text, mutated_collections))
    ]
    if scope_targets:
        return scope_targets
    scopes = [
        (source["env"], source["path"]) for source in assertion.get("sources", [])
        if source.get("env") and source.get("path")
        and (source["env"], source["path"][0]) in mutated_collections
    ]
    if not scopes and not any(set(f.split("_")) & _JOIN_FIELD_TOKENS
                              for f in assertion.get("fields", [])):
        scopes = [(parts[0], [parts[1]]) for waived in binding.get("unbound_fields", {})
                  if len(parts := waived.split(".", 2)) >= 2
                  and (parts[0], parts[1]) in mutated_collections]
    return scopes


def _choice_covered_by_assertions(
    assertion_scopes: list[tuple[dict, list[tuple[str, list]]]],
    env: str, name: str, key: str, key_base: str, field: str, leaf: str, value,
    col_record_keys: set[str],
) -> bool:
    compared, expected = set(), []
    for assertion, scopes in assertion_scopes:
        if scopes and not any(
            e == env and p[0] == name and (
                len(p) < 2
                or str(p[1]) == str(key)
                or (key_base != str(key) and _version_base(p[1]) == key_base)
            )
            for e, p in scopes
        ):
            continue
        rows = assertion.get("expected") or []
        identity_fields = ("id", "record_id", "key")
        identities = {str(row[f]) for row in rows for f in identity_fields if f in row}
        # Flattened child identities (e.g. changes[].key) need not be parent keys.
        if identities and ("." not in field or identities & col_record_keys):
            rows = [row for row in rows if any(str(row[f]) in (key, key_base) for f in identity_fields if f in row)]
            if not rows:
                continue
        compared.update(assertion.get("fields") or ())
        expected.extend(v for row in rows for _, v in _gg_leaves(row))
    return (
        field.split(".", 1)[0] in compared or leaf in compared
        or _compared_via_join(leaf, compared)
        or any(_gg_same(value, item) for item in expected)
    )


def undisposed_choices(evidence: dict, initial: dict, final: dict, trajectory: list) -> list[dict]:
    """Values the reference chose that no assertion compares and no binding declares unbound.

    Chosen identities, nulls and nested business values need disposition too. Generated values
    not supplied by a call and bookkeeping are not choices. This is
    an authoring lint, not runtime proof of observer coverage. Review and executable Audit
    cases own source authority and semantic completeness.
    """
    from src.gen.evidence import normalize_trajectory
    raw_choices = sorted(
        _gg_choices(initial, final, normalize_trajectory(trajectory)), key=lambda row: row[:4]
    )
    mutated_collections = {(env, name) for env, name, _, _, _ in raw_choices}
    collection_keys: dict[tuple[str, str], set[str]] = {}
    for env, name in mutated_collections:
        col_recs = _gg_records((final or {}).get(env)).get(name, {})
        collection_keys[(env, name)] = set(col_recs) | {_version_base(k) for k in col_recs}
    assertions, any_of_groups = [], []
    unbound = effective_unbound_fields(evidence, initial, final)
    for entry in evidence.values():
        binding = entry.get("binding") or {}
        # Runtime evaluates the primary assertions as branch zero of any_of.
        branches = [
            [(a, _assertion_target_scopes(a, binding, mutated_collections)) for a in branch]
            for branch in [binding.get("assertions"), *(binding.get("any_of") or [])] if branch
        ]
        if len(branches) > 1:
            any_of_groups.append(branches)
        elif branches:
            assertions.extend(branches[0])
    choices = []
    for env, name, key, path, value in raw_choices:
        field = path
        leaf = field.rsplit(".", 1)[-1]
        qualified = f"{env}.{name}.{field}"
        key_base = _version_base(key)
        col_keys = collection_keys.get((env, name), set())
        if any(_waived_matches(qualified, waived) for waived in unbound):
            continue
        if _choice_covered_by_assertions(assertions, env, name, key, key_base, field, leaf, value, col_keys):
            continue
        if any(
            all(
                _choice_covered_by_assertions(branch, env, name, key, key_base, field, leaf, value, col_keys)
                for branch in branches
            )
            for branches in any_of_groups
        ):
            continue
        choices.append({"field": qualified, "record": key, "value": value})
    return choices


def format_undisposed_choices(choices: list[dict], *, limit: int = 24) -> str:
    """Show distinct field paths before spending the diagnostic budget on repeated records."""
    import json
    fields: dict[str, dict[str, object]] = {}
    for item in choices:
        examples = fields.setdefault(item["field"], {})
        if len(examples) < 2:
            examples[item["record"]] = item["value"]
    shown = dict(list(fields.items())[:limit])
    omitted = len(fields) - len(shown)
    return json.dumps(shown, ensure_ascii=False) + (f" (+{omitted} more field paths)" if omitted else "")
