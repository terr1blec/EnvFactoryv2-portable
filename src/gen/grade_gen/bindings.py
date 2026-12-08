"""Strict, compact task assertions; no executable predicates or query language."""
from __future__ import annotations

from copy import deepcopy
import difflib
import re

from src.gen.task_contract import quotes_request
from src.utils.decorator import ModelOutputValidationError
from src.gen.grade_gen.helpers import (
    _GG_NEW, _gg_added, _gg_allowed_path, _gg_changed_paths, _gg_decode, _gg_records, _gg_same, _gg_stable, _gg_touched,
)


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


def validate_binding(value, request: str, *, tools: set[str] | None = None, authoring: bool = False) -> dict:
    """Validate authored parameters; historical metadata is retained but never authorizes work."""
    required = {"assertions", "allowed_variation"} | ({"mutations"} if tools is not None else set())
    allowed = {"assertions", "allowed_variation", "mutations"}
    if not authoring and tools is None:
        allowed.add("unbound_fields")  # Inert persisted metadata, not an authoring option.
    _require(isinstance(value, dict) and required <= set(value) <= allowed,
             "binding needs assertions, allowed_variation and explicit mutations (empty for read-only checks); "
             "unbound_fields is not authored. Review verifies mandatory coverage against public evidence.")
    variation = value["allowed_variation"]
    _require(isinstance(variation, str) and bool(variation.strip()),
             "binding.allowed_variation must explain supported alternatives.")
    mutations = value.get("mutations", [])
    _require(isinstance(mutations, list), "binding.mutations must be an explicit list.")
    for mutation in mutations:
        _require(isinstance(mutation, dict) and set(mutation) == {
            "env", "collection", "fields", "create", "delete", "reason"
        }, "Each mutation needs env, collection, fields, create, delete and reason.")
        _require(all(isinstance(mutation[key], str) and mutation[key].strip()
                     for key in ("env", "collection", "reason")),
                 "Mutation scope and its request/public-rule justification must be nonempty.")
        _require(type(mutation["create"]) is bool and type(mutation["delete"]) is bool,
                 "Mutation create/delete permissions must be explicit booleans.")
        paths = mutation["fields"]
        _require(isinstance(paths, list), "Mutation fields must be JSON path arrays.")
        for path in paths:
            _path(path, "mutation.fields")
        _require(len(paths) == len({tuple(path) for path in paths}), "Mutation fields must be unique.")
        _require(bool(paths) or mutation["create"] or mutation["delete"],
                 "Omit a mutation that authorizes no field, creation or deletion.")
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
        optional = {"trajectory", "unordered_fields"} if op != "unchanged" else set()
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
            unordered_fields = item.get("unordered_fields", [])
            _fields(unordered_fields, f"{aid}.unordered_fields", empty=True)
            _require(set(unordered_fields) <= set(item["fields"]),
                     f"{aid}.unordered_fields must be a subset of projected fields.")
            rows = item["expected"]
            _require(isinstance(rows, list) and (op != "rows_include" or bool(rows)),
                     f"{aid}.expected must be rows; inclusion cannot be vacuous.")
            _require(all(isinstance(row, dict) and set(row) == set(item["fields"]) for row in rows),
                     f"{aid}.expected rows must contain exactly the frozen fields.")
            _require(all(isinstance(row[field], list) for row in rows for field in unordered_fields),
                     f"{aid}.unordered_fields must name list-valued expected fields.")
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
    """Validate Review's citations and mandatory-field ledger, not natural-language entailment.

    A clause names existing assertion projections (including derived event facts). Mandatory
    stored fields point to those projections; an empty disposition explicitly leaves a gap.
    Historical waiver metadata has no effect on required comparisons or mutation permissions.
    """
    _require(isinstance(assertions, dict), "Review clause assertions must map checks to assertions.")
    problems = []
    all_frozen = {
        cid: {item["id"]: item for item in entry.get("binding", {}).get("assertions", [])}
        for cid, entry in evidence.items()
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
        _require(isinstance(disposition, list) and (not disposition or len(disposition) == 3)
                 and all(isinstance(part, str) and part for part in disposition),
                 f"Review mandatory field {path} needs [check_id, assertion_id, compared_field] or [].")
        disp_valid = False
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
                    disp_valid = True
            elif field not in assertion["fields"]:
                problems.append(
                    f"Review mandatory field {path} cites {field!r} which is not in "
                    f"{disp_check_id}/{assertion_id}'s frozen fields ({assertion['fields']})."
                )
            else:
                disp_valid = True
            if disp_valid:
                linked_fields = assertions.setdefault(disp_check_id, {}).setdefault(assertion_id, [])
                if field not in linked_fields:
                    linked_fields.append(field)
        else:
            problems.append(f"Mandatory field {path} has no compared-field disposition.")
    return problems


def validate_binding_paths(evidence: dict, initial: dict) -> None:
    """Resolve opening paths and version-list mutation shape before paid review; never rewrite them."""
    errors = []
    records_by_env = {}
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
        for mutation in entry.get("binding", {}).get("mutations", []):
            env = mutation["env"]
            if env not in records_by_env:
                records_by_env[env] = _gg_records(initial.get(env, {}))
            records = records_by_env[env].get(mutation["collection"], {})
            if not records or not all(isinstance(record, list) for record in records.values()):
                continue  # Absent, empty or mixed collections do not establish a version-list shape.
            for path in mutation["fields"]:
                if type(path[0]) is int or path[0] == "*":
                    continue
                errors.append(
                    f"{check_id}/mutations: {mutation['env']}.{mutation['collection']} stores each record "
                    f"as a list of versions, so {path!r} cannot address its fields. Start the record-relative "
                    "path with an integer version-list index or '*' (for example ['*', 'status']); "
                    "the wildcard matches list positions only. Use the actual stored shape, not API field names."
                )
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
                        is_iso_ts = isinstance(value, str) and bool(_ISO_DATETIME_RE.match(value))
                        if any((arg == leaf or (isinstance(value, str) and bool(value) and not is_iso_ts))
                               and _gg_same(value, supplied) for arg, supplied in arguments):
                            if isinstance(record, list):
                                path = path.split(".", 1)[1] # Strip only an actual stored version index.
                            yield env, name, key, path, value


def reference_choices(initial: dict, final: dict, trajectory: list, *, limit: int = 24) -> dict:
    """Bounded call-correlated stored facts for Review, never proof of coverage or permission.

    No comparison-name, equal-value or historical waiver can hide a candidate fact. Large
    values are omitted rather than replaced by a plausible but inexact grading expectation.
    Review must still inspect required public fields absent from this advisory sample.
    """
    from src.utils.trajectory import normalize_trajectory

    choices, omitted = [], 0
    for env, name, key, path, value in sorted(
            _gg_choices(initial, final, normalize_trajectory(trajectory)), key=lambda row: row[:4]):
        if len(choices) >= limit or isinstance(value, str) and len(value) > 512:
            omitted += 1
            continue
        choices.append({"field": f"{env}.{name}.{path}", "record": key, "value": value})
    return {"choices": choices, "omitted": omitted}


def unpermitted_reference_changes(
    evidence: dict, initial: dict, final: dict, drift: dict | None = None,
) -> list[dict]:
    """Check whether every field/create/delete changed by the reference is covered by declared mutations.

    Uses the exact same path-matching semantics as runtime collateral checking (`_gg_unclaimed`),
    aggregated across all checks' declared `binding.mutations` at the (env, collection) level.
    This catches missing automatic side-effect mutation declarations at Propose time without
    replacing per-record @record / claim_records scoping at grading time.
    """
    drift = drift or {}
    by_collection: dict[tuple[str, str], dict] = {}
    for entry in (evidence or {}).values():
        binding = entry.get("binding") if isinstance(entry, dict) else None
        if not isinstance(binding, dict):
            continue
        for mutation in binding.get("mutations") or []:
            if not isinstance(mutation, dict):
                continue
            key = (mutation["env"], mutation["collection"])
            allowed = by_collection.setdefault(key, {"fields": [], "create": False, "delete": False})
            for path in mutation.get("fields") or []:
                if path not in allowed["fields"]:
                    allowed["fields"].append(path)
            allowed["create"] |= bool(mutation.get("create"))
            allowed["delete"] |= bool(mutation.get("delete"))

    unpermitted = []
    for env, payload in (initial or {}).items():
        before, after = _gg_records(payload), _gg_records((final or {}).get(env))
        for name, records in before.items():
            allowed = by_collection.get((env, name), {})
            opened = (drift.get(env) or {}).get(name) or {}
            for rec_id, row in records.items():
                exempt = opened.get(rec_id) or []
                if "*" in exempt:
                    continue
                if rec_id not in after.get(name, {}):
                    if not allowed.get("delete"):
                        unpermitted.append({"env": env, "collection": name, "id": rec_id, "deleted": True})
                    continue
                paths = [
                    path for path in _gg_changed_paths(row, after[name][rec_id])
                    if not _gg_allowed_path(path, allowed.get("fields", []))
                    and ".".join(map(str, path)) not in exempt
                ]
                if paths:
                    unpermitted.append({
                        "env": env, "collection": name, "id": rec_id,
                        "fields": sorted({".".join(map(str, path)) for path in paths}),
                    })
    for env, collections in _gg_added(initial, final).items():
        final_env = _gg_records((final or {}).get(env))
        for name, keys in collections.items():
            allowed = by_collection.get((env, name), {})
            opened_rows = ((drift.get(env) or {}).get(name) or {}).get(_GG_NEW) or {}
            final_rows = final_env.get(name, {})
            for rec_id in keys:
                if not allowed.get("create") and not (
                    isinstance(opened_rows, dict) and rec_id in opened_rows
                    and _gg_same(opened_rows[rec_id], final_rows.get(rec_id))
                ):
                    unpermitted.append({"env": env, "collection": name, "id": rec_id, "added": True})
    return unpermitted


def format_unpermitted_changes(changes: list[dict], *, limit: int = 16) -> str:
    """Compact summary of reference state deltas omitted from binding.mutations."""
    import json
    suffix = f" (+{len(changes) - limit} more)" if len(changes) > limit else ""
    return json.dumps(changes[:limit], ensure_ascii=False) + suffix
