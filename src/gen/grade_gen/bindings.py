"""Strict, compact task assertions; no executable predicates or query language."""
from __future__ import annotations

from copy import deepcopy

from src.gen.task_contract import quotes_request
from src.utils.decorator import ModelOutputValidationError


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


_ID_LIKE = ("id", "_id", "_key", "_ref", "_number", "_no")


def undisposed_choices(evidence: dict, initial: dict, final: dict, trajectory: list) -> list[dict]:
    """Values the reference chose that no assertion compares and no binding declares unbound.

    A choice is a stable field of a record the reference added or changed whose new value one of
    its call arguments supplied under the same name, or as the same text. Generated ids, bookkeeping
    and append-only logs are not choices.
    """
    from src.gen.grade_gen.helpers import _gg_added, _gg_records, _gg_same, _gg_stable, _gg_text, _gg_touched
    pairs, texts = [], set()

    def leaves(value, key=None):
        if isinstance(value, dict):
            for name, item in value.items():
                leaves(item, name)
        elif isinstance(value, list):
            for item in value:
                leaves(item, key)
        elif value is not None:
            pairs.append((key, value))
            if isinstance(value, str) and len(value.strip()) >= 4:
                texts.add(_gg_text(value))

    for step in trajectory:
        for call in step.get("tools", []) if step.get("role") == "assistant" else []:
            leaves(call.get("arguments"))
    compared, expected, unbound = set(), [], set()
    for entry in evidence.values():
        binding = entry.get("binding") or {}
        unbound |= set(binding.get("unbound_fields") or {})
        for assertion in binding.get("assertions", []):
            compared |= set(assertion.get("fields") or ())
            expected += [_gg_text(item) for row in assertion.get("expected") or () for item in row.values()]
    written = {}
    for env, collections in _gg_touched(initial, final).items():
        for name, records in collections.items():
            for key, fields in records.items():
                written.setdefault((env, name, key), set()).update(field for field in fields if field != "*")
    for env, collections in _gg_added(initial, final).items():
        for name, keys in collections.items():
            for key in keys:
                written.setdefault((env, name, key), set()).update(
                    _gg_stable(_gg_records(final[env])[name][key]))
    choices = []
    for (env, name, key), fields in sorted(written.items()):
        record = (_gg_records(final.get(env)).get(name) or {}).get(key)
        if record is None: # A removed record holds no chosen value
            continue
        values = _gg_stable(record) if isinstance(record, list) else record
        for written_field in sorted(fields):
            value = values.get(written_field)
            field = written_field.split(".", 1)[1] if isinstance(record, list) else written_field
            if (field in compared or f"{env}.{name}.{field}" in unbound or field.endswith(_ID_LIKE)
                    or value is None or isinstance(value, (dict, list))):
                continue
            normalized = _gg_text(value)
            chosen = any(arg == field and _gg_same(value, item) for arg, item in pairs) or (
                isinstance(value, str) and normalized in texts)
            if chosen and not any(_gg_same(normalized, item) for item in expected):
                choices.append({"field": f"{env}.{name}.{field}", "record": key, "value": value})
    return choices
