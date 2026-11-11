"""Strict, compact task assertions; no executable predicates or query language."""
from __future__ import annotations

from copy import deepcopy

from src.gen.task_contract import quotes_request
from src.utils.decorator import ModelOutputValidationError
from src.gen.grade_gen.helpers import _gg_added, _gg_decode, _gg_records, _gg_same, _gg_stable, _gg_touched


OPS = {"rows_equal", "rows_include", "unchanged"}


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


def validate_binding(value, request: str, *, tools: set[str] | None = None) -> dict:
    """Validate authored parameters; Review still owns authority and semantic completeness."""
    _require(isinstance(value, dict) and {"assertions", "allowed_variation"} <= set(value)
             <= {"assertions", "allowed_variation", "unbound_fields"},
             "binding needs exactly assertions and allowed_variation, and optionally unbound_fields.")
    unbound = value.get("unbound_fields", {})
    _require(isinstance(unbound, dict) and all(
        isinstance(key, str) and len(key.split(".")) >= 3 and all(key.split("."))
        and isinstance(reason, str) and reason.strip() for key, reason in unbound.items()),
        'binding.unbound_fields maps "Env.collection.field" to why any value of that field is acceptable.')
    variation = value["allowed_variation"]
    _require(isinstance(variation, str) and bool(variation.strip()),
             "binding.allowed_variation must explain supported alternatives.")
    assertions = value["assertions"]
    _require(isinstance(assertions, list) and bool(assertions),
             "binding needs a non-empty list of assertions.")
    seen = set()
    for item in assertions:
        _require(isinstance(item, dict), "binding assertion must be an object.")
        op = item.get("op")
        _require(isinstance(op, str) and op in OPS, f"binding op must be one of {sorted(OPS)}.")
        required = {"id", "op", "scope", "sources"}
        required |= {"env", "path", "shape", "where", "ignore_fields"} if op == "unchanged" else {"fields", "expected"}
        # Inclusion lets stale and extra rows pass, so new bindings justify it; stored ones may omit it
        if op == "rows_include" and (tools is not None or "extras" in item):
            required |= {"extras"}
        _require(set(item) == required,
                 f"{op} assertion has extra keys {sorted(set(item) - required, key=str)} "
                 f"and missing keys {sorted(required - set(item))}."
                 f" Assertion id: {item.get('id')!r}. Every {op} assertion needs exactly "
                 f"{sorted(required)}; check every assertion in the packet."
                 + (" rows_include needs extras: why extra or leftover rows in this scope are harmless; "
                    "use rows_equal when they are not." if op == "rows_include" else ""))
        if "extras" in required:
            _require(isinstance(item["extras"], str) and bool(item["extras"].strip()),
                     f"{item.get('id')}.extras must say why extra or leftover rows are harmless.")
        aid = item["id"]
        _require(isinstance(aid, str) and aid.isidentifier() and aid.isascii() and not aid.startswith("_")
                 and aid not in seen, "Assertion ids must be unique simple identifiers within each check.")
        seen.add(aid)
        _require(isinstance(item["scope"], str) and bool(item["scope"].strip()),
                 f"{aid}.scope must describe the complete subject/relationship selection.")
        sources = item["sources"]
        _require(isinstance(sources, list) and bool(sources), f"{aid} needs authoritative sources.")
        for source in sources:
            _require(isinstance(source, dict), f"{aid}.source must be an object.")
            kind = source.get("kind")
            if kind == "request":
                _require(set(source) == {"kind", "quote"} and isinstance(source["quote"], str)
                         and quotes_request(source["quote"], request), f"{aid}.source must quote the request.")
            elif kind == "initial":
                _require(set(source) == {"kind", "env", "path", "tool"}
                         and isinstance(source["env"], str) and bool(source["env"]),
                         f"{aid}.initial source needs env, path and public tool.")
                _path(source["path"], f"{aid}.source.path")
                _require(isinstance(source["tool"], str) and bool(source["tool"])
                         and (tools is None or source["tool"] in tools), f"{aid}.source.tool is not public.")
            elif kind == "tool":
                _require(set(source) == {"kind", "tool"} and isinstance(source["tool"], str)
                         and bool(source["tool"]) and (tools is None or source["tool"] in tools),
                         f"{aid}.tool source must identify public tool documentation.")
            else:
                _require(False, f"{aid}.source kind must be request, initial or tool.")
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


def clause_binding_problems(assertions: dict, mandatory_fields: dict, evidence: dict) -> list[str]:
    """Validate Review's compact field ledger, not natural-language entailment.

    A clause names existing assertion projections (including derived event facts). Mandatory
    stored fields point to those projections; an empty disposition explicitly leaves a gap.
    Declaring a field arbitrary anywhere cannot discharge its mandatory clause elsewhere.
    """
    _require(isinstance(assertions, dict), "Review clause assertions must map checks to assertions.")
    problems, frozen_assertions = [], {}
    for check_id, linked in assertions.items():
        _require(isinstance(linked, dict), "Review clause assertions must map assertion ids to fields.")
        frozen = {item["id"]: item for item in evidence.get(check_id, {}).get("binding", {}).get("assertions", [])}
        frozen_assertions[check_id] = frozen
        if not frozen or not linked:
            problems.append(f"Review clause needs an existing check and nonempty assertion ids: {check_id}.")
        for assertion_id, fields in linked.items():
            _require(isinstance(fields, list) and all(isinstance(field, str) and field for field in fields),
                     f"Review.{check_id}/{assertion_id}.fields must be field names.")
            fields[:] = dict.fromkeys(fields)
            assertion = frozen.get(assertion_id)
            if assertion is None:
                problems.append(f"Review must cite {check_id}'s frozen assertion ids, not {assertion_id}.")
                continue
            if not fields:
                problems.append(f"Review.{check_id}/{assertion_id} compares no fields.")
            elif assertion["op"] == "unchanged":
                if set(fields) & set(assertion["ignore_fields"]):
                    problems.append(f"Review.{check_id}/{assertion_id} cites ignored preservation fields.")
            elif not set(fields) <= set(assertion["fields"]):
                problems.append(f"Review.{check_id}/{assertion_id} cites fields absent from its frozen projection.")
    _require(isinstance(mandatory_fields, dict), "Review.mandatory_fields must be a field-disposition object.")
    unbound = {
        field: check_id for check_id, entry in evidence.items()
        for field in entry.get("binding", {}).get("unbound_fields", {})
    }
    environments = {source["env"] for entry in evidence.values()
                    for assertion in entry.get("binding", {}).get("assertions", [])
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
        if disposition:
            check_id, assertion_id, field = disposition
            assertion = frozen_assertions.get(check_id, {}).get(assertion_id)
            if assertion is None or field not in assertions.get(check_id, {}).get(assertion_id, []):
                problems.append(f"Review mandatory field {path} must point to a compared field in this clause's assertions.")
            elif assertion["op"] == "unchanged":
                if parts[:2] != [assertion["env"], str(assertion["path"][0])]:
                    problems.append(f"Review mandatory field {path} points to a different preservation scope.")
                if parts[2] in assertion["ignore_fields"]:
                    problems.append(f"Mandatory field {path} is ignored by {check_id}/{assertion_id}.")
        else:
            problems.append(f"Mandatory field {path} has no compared-field disposition.")
        for waived, check_id in unbound.items():
            if canonical_path == waived or canonical_path.startswith(waived + ".") or waived.startswith(canonical_path + "."):
                problems.append(f"Mandatory field {path} conflicts with {check_id}.unbound_fields[{waived!r}].")
    return problems


def validate_binding_paths(evidence: dict, initial: dict) -> None:
    """Resolve all opening paths and report the complete packet's defects before paid review."""
    errors = []
    for check_id, entry in evidence.items():
        for assertion in entry.get("binding", {}).get("assertions", []):
            references = [source for source in assertion["sources"] if source["kind"] == "initial"]
            if assertion["op"] == "unchanged":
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
            "Invalid opening bindings; correct every listed source or preservation scope:\n"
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
        keys = sorted(value)[:25] if isinstance(value, dict) else f"a list of {len(value)} items" if isinstance(value, list) else type(value).__name__
        return f"{path[:depth]!r} resolves in stored state and holds {keys}; bind to stored fields, not API response fields."
    return ""


def bound_evidence(evidence: dict) -> bool:
    return bool(evidence) and all("binding" in entry for entry in evidence.values())


def resolved_binding_sources(evidence: dict, initial: dict) -> dict:
    """Opening sources and stored preservation field names for Review; no derived readback."""
    from src.gen.grade_gen.helpers import _gg_path
    facts = {}
    for check_id, entry in evidence.items():
        sources = facts[check_id] = []
        for assertion in entry.get("binding", {}).get("assertions", []):
            sources.extend(
                {**source, "value": deepcopy(_gg_path(initial, source["env"], source["path"]))}
                for source in assertion["sources"] if source["kind"] == "initial"
            )
            if assertion["op"] != "unchanged":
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


def _gg_choices(initial, final, trajectory):
    """Stable changed values supplied by public call arguments, not generated bookkeeping."""
    arguments = [(path.rsplit(".", 1)[-1], value)
                 for event in trajectory or []
                 for path, value in _gg_leaves(_gg_decode(event.get("arguments")) or {})]
    written = _gg_touched(initial, final)
    for env, collections in _gg_added(initial, final).items():
        records = _gg_records(final[env])
        for name, keys in collections.items():
            for key in keys:
                written.setdefault(env, {}).setdefault(name, {})[key] = list(_gg_stable(records[name][key]))
    for env, collections in written.items():
        records = _gg_records((final or {}).get(env))
        for name, keys in collections.items():
            for key, fields in keys.items():
                record = records.get(name, {}).get(key)
                if record is None:
                    continue
                stable = _gg_stable(record)
                for field in fields:
                    if field not in stable:
                        continue
                    for path, value in _gg_leaves(stable[field], field):
                        leaf = path.rsplit(".", 1)[-1]
                        if any((arg == leaf or isinstance(value, str) and bool(value))
                               and _gg_same(value, supplied) for arg, supplied in arguments):
                            if isinstance(record, list):
                                path = path.split(".", 1)[1] # Strip only an actual stored version index.
                            yield env, name, key, path, value


def undisposed_choices(evidence: dict, initial: dict, final: dict, trajectory: list) -> list[dict]:
    """Values the reference chose that no assertion compares and no binding declares unbound.

    Chosen identities, nulls and nested business values need disposition too. Generated values
    not supplied by a call, bookkeeping and append-only additions are not choices. This is
    an authoring lint, not runtime proof of observer coverage. Review and executable Audit
    cases own source authority and semantic completeness.
    """
    from src.gen.evidence import normalize_trajectory
    compared, expected, unbound = set(), [], set()
    for entry in evidence.values():
        binding = entry.get("binding") or {}
        unbound.update(binding.get("unbound_fields") or {})
        for assertion in binding.get("assertions", []):
            compared.update(assertion.get("fields") or ())
            expected.extend(value for row in assertion.get("expected") or ()
                            for _, value in _gg_leaves(row))
    choices = []
    for env, name, key, path, value in sorted(
            _gg_choices(initial, final, normalize_trajectory(trajectory)), key=lambda row: row[:4]):
        field = path
        qualified = f"{env}.{name}.{field}"
        if (field.split(".", 1)[0] in compared or field.rsplit(".", 1)[-1] in compared
                or any(qualified == waived or qualified.startswith(waived + ".") for waived in unbound)
                or any(_gg_same(value, item) for item in expected)):
            continue
        choices.append({"field": qualified, "record": key, "value": value})
    return choices
