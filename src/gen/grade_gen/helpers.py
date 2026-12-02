"""Host helpers injected verbatim into every grade module: standard library only.

Graders call these instead of re-implementing decoding, tool-success detection, record lookup
and state comparisons. Ordinary missing evidence fails; invalid helper configuration raises.
Private names carry a `_gg_` prefix to avoid collisions.
"""
import datetime as _gg_dt
import json as _gg_json
import math as _gg_math
import copy as _gg_copy


def _gg_decode(value):
    if isinstance(value, str):
        try:
            return _gg_json.loads(value)
        except ValueError:
            return value
    return value


def calls(trajectory, tool=None, ok=True):
    """Tool events in order as {call_id, name, arguments, result, ok}; arguments and result decoded.

    tool filters by exact tool name; ok=True keeps only successful calls, ok=None keeps all.
    """
    out = []
    for event in trajectory or []:
        name = event.get("name") or ""
        if tool is not None and name != tool:
            continue
        good = bool(event.get("ok", event.get("result") is not None))
        if ok is not None and good is not ok:
            continue
        args = _gg_decode(event.get("arguments"))
        out.append({
            "call_id": event.get("call_id"), "name": name, "arguments": args if isinstance(args, dict) else {},
            "result": _gg_decode(event.get("result")), "ok": good,
        })
    return out


class _GGTable(dict):
    """Record ids are strings; a lookup by the same id as an int also matches."""

    def __missing__(self, key):
        if isinstance(key, int) and str(key) in self:
            return dict.__getitem__(self, str(key))
        raise KeyError(key)

    def __contains__(self, key):
        return dict.__contains__(self, key) or (isinstance(key, int) and dict.__contains__(self, str(key)))

    def get(self, key, default=None):
        return self[key] if key in self else default


def _gg_keyed(rows):
    """{record_key: row} of one collection: dict keys, else list rows by id (by position when ids are missing or repeat)."""
    if isinstance(rows, dict):
        return {str(key): row for key, row in rows.items() if isinstance(row, dict)}
    if not isinstance(rows, list):
        return {}
    ids = [str(row["id"]) for row in rows if isinstance(row, dict) and "id" in row]
    by_id = len(ids) == len(rows) and len(set(ids)) == len(ids)
    return {(str(row["id"]) if by_id else str(index)): row for index, row in enumerate(rows) if isinstance(row, dict)}


def _gg_claimable(row, ref):
    """A record copy carrying its claim; each stored version of a {id: [versions]} record carries the id's claim."""
    if isinstance(row, dict):
        return {**row, "@record": ref}
    if isinstance(row, list) and row and all(isinstance(item, dict) for item in row):
        return [{**item, "@record": ref} for item in row]
    return row


def table(state, name, env=None):
    """{record_id: record} for the named collection of a whole state or of one env's payload.

    Each record is a copy carrying "@record": [env, collection, record_id]; keep it on observed rows.
    A record stored as a list of versions is that list, each version carrying the record's claim.
    """
    state = state or {}
    # A state maps envs to payloads; a payload maps collections to records
    if env is not None:
        payloads = [(env, state.get(env))]
    else:
        payloads = [(None, state), *((key, payload) for key, payload in state.items())]
        if name not in state:
            owners = [key for key, payload in state.items() if isinstance(payload, dict) and name in payload]
            if len(owners) > 1:
                raise ValueError(f"table({name!r}) exists in several environments {owners}; pass env=")
    for owner, payload in payloads:
        rows = payload.get(name) if isinstance(payload, dict) else None
        if isinstance(rows, (dict, list)):
            keyed = {str(key): row for key, row in rows.items()} if isinstance(rows, dict) else _gg_keyed(rows)
            return _GGTable((key, _gg_claimable(row, [owner, name, key])) for key, row in keyed.items())
    return _GGTable()


def _gg_same(left, right):
    """JSON equality: numbers may differ in representation, but Boolean values are not numbers."""
    if type(left) in (int, float) and type(right) in (int, float):
        return all(type(value) is int or _gg_math.isfinite(value) for value in (left, right)) and left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_gg_same(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_gg_same(a, b) for a, b in zip(left, right))
    return (left is None or type(left) in (bool, str)) and left == right




def _gg_match_predicate(value, spec):
    op = spec.get("op")
    if op == "non_empty":
        if isinstance(value, str):
            return bool(value.strip())
        if type(value) in (int, float):
            return _gg_math.isfinite(value)
        return isinstance(value, (list, dict, tuple)) and bool(value)
    if op == "one_of":
        return any(_gg_same(value, candidate) for candidate in spec["values"])
    if op == "numeric_range":
        return type(value) in (int, float) and _gg_math.isfinite(value) and spec["min"] <= value <= spec["max"]
    if op == "contains_tokens" and isinstance(value, str):
        text = value if spec.get("case_sensitive", False) else value.casefold()
        for token in spec["tokens"]:
            token = token if spec.get("case_sensitive", False) else token.casefold()
            positions = range(len(text) - len(token) + 1)
            if not any(text.startswith(token, i)
                       and (i == 0 or not (text[i-1].isalnum() or text[i-1] == "_"))
                       and (i + len(token) == len(text) or not (text[i+len(token)].isalnum() or text[i+len(token)] == "_"))
                       for i in positions):
                return False
        return True
    return False


def _gg_match_row_with_predicates(observed_row, expected_row, fields, predicates=None):
    predicates = predicates or {}
    return all(field in observed_row and field in expected_row and (
        _gg_match_predicate(observed_row[field], predicates[field]) if field in predicates
        else _gg_same(observed_row[field], expected_row[field])) for field in fields)


def same_records(actual, expected, fields, predicates=None):
    """Unordered multiset of record dictionaries projected onto explicit fields.

    Pass lists/tuples of rows, already selected to the requested scope. Extra, missing and
    duplicate rows count; unlisted fields and row order do not. Every selected field must exist.
    Selected values compare with exact JSON equality; only numeric representation may vary.
    Business-specific filtering and explicitly permitted normalization belong in the caller.
    """
    if (not isinstance(fields, (list, tuple)) or not fields
            or any(not isinstance(field, str) or not field for field in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError("same_records fields must be nonempty unique field names")
    if not isinstance(actual, (list, tuple)) or not isinstance(expected, (list, tuple)):
        return False
    if len(actual) != len(expected):
        return False
    for rows in (actual, expected):
        if any(not isinstance(row, dict) or any(field not in row for field in fields) for row in rows):
            return False
    matched = set()
    for row in actual:
        match = next((index for index, candidate in enumerate(expected)
                      if index not in matched
                      and _gg_match_row_with_predicates(row, candidate, fields, predicates)), None)
        if match is None:
            return False
        matched.add(match)
    return True


def _gg_path(state, env, path):
    value = state[env]
    for token in path:
        if isinstance(value, list) and isinstance(token, str) and token.isdecimal():
            token = int(token)
        if isinstance(value, dict) and isinstance(token, str):
            value = value[token]
        elif isinstance(value, list) and type(token) is int and token >= 0:
            value = value[token]
        else:
            raise ValueError(f"Invalid bound evidence path: {env} {path!r}")
    return value


def _gg_preserved(assertion, initial, final):
    """Compare complete protected objects and membership from BOTH relationship snapshots."""
    before = _gg_path(initial, assertion["env"], assertion["path"])
    where, ignored = assertion["where"], set(assertion["ignore_fields"])
    if ignored & set(where):
        raise ValueError("Cannot ignore protected relationship fields")
    try:
        after = _gg_path(final, assertion["env"], assertion["path"])
    except (KeyError, IndexError):
        if assertion["shape"] != "object":
            raise
        # A deleted object fails preservation; a missing parent capture remains an error.
        _gg_path(final, assertion["env"], assertion["path"][:-1])
        return False, {"expected": before, "observed": None}

    def rows(value):
        if isinstance(value, list):
            if not all(isinstance(row, dict) and "id" in row for row in value):
                raise ValueError("Filtered preservation lists need stable row ids")
            keys = [_gg_json.dumps(row["id"], sort_keys=True) for row in value]
            if len(keys) != len(set(keys)):
                raise ValueError("Filtered preservation row ids must be unique")
            return dict(zip(keys, value))
        if isinstance(value, dict) and all(isinstance(row, dict) for row in value.values()):
            return value
        raise ValueError("Filtered preservation needs a record collection")

    def clean(row):
        if not isinstance(row, dict):
            raise ValueError("Preservation expects structured objects")
        return {key: value for key, value in row.items() if key not in ignored}

    if assertion["shape"] == "object":
        before, after = clean(before), clean(after)
    elif where:
        old, new = rows(before), rows(after)
        selected = {
            key for snapshot in (old, new) for key, row in snapshot.items()
            if all(field in row and _gg_same(row[field], value) for field, value in where.items())
        }
        before = {key: clean(old[key]) for key in selected if key in old}
        after = {key: clean(new[key]) for key in selected if key in new}
    elif ignored:
        def strip(value):
            if isinstance(value, list):
                return [clean(row) for row in value]
            if isinstance(value, dict):
                return {key: clean(row) for key, row in value.items()}
            raise ValueError("Preservation needs objects or collections")
        before, after = strip(before), strip(after)
    return _gg_same(before, after), {"expected": before, "observed": after}


def _gg_compare_rows(assertion, actual, predicates=None):
    predicates = assertion.get("predicates", {}) if predicates is None else predicates
    fields, expected = assertion["fields"], assertion["expected"]
    if not isinstance(actual, list) or any(not isinstance(row, dict) for row in actual):
        raise ValueError("observe must return a list of fact dictionaries")
    # Missing business fields fail the assertion; malformed producer containers are errors.
    if assertion["op"] == "rows_equal":
        passed = same_records(actual, expected, fields, predicates)
    elif any(any(field not in row for field in fields) for row in actual):
        passed = False
    else:
        remaining = list(actual)
        passed = True
        for row in expected:
            match = next((index for index, candidate in enumerate(remaining)
                          if same_records([candidate], [row], fields, predicates)), None)
            if match is None:
                passed = False
                break
            remaining.pop(match)
    return passed, {
        "expected": expected,
        "observed": [{field: row[field] for field in fields if field in row} for row in actual],
    }


def _gg_eval_branch(check_id, assertions, observer, trajectory, initial, final):
    facts, passed, branch_observed = {}, True, []
    for assertion in assertions:
        if assertion["op"] == "unchanged":
            good, evidence = _gg_preserved(assertion, initial, final)
        else:
            # An observation cannot mutate another assertion's inputs or expected facts.
            actual = observer(check_id, assertion["id"], _gg_copy.deepcopy(trajectory),
                              _gg_copy.deepcopy(initial), _gg_copy.deepcopy(final))
            good, evidence = _gg_compare_rows(assertion, actual)
            branch_observed.extend(actual)
        facts[assertion["id"]] = {"passed": good, **evidence}
        passed = passed and good
    return passed, facts, branch_observed


def _gg_evaluate(bindings, observer, trajectory, initial, final, drift=None):
    results, observed = {}, []
    for check_id, binding in bindings.items():
        passed, facts, branch_observed = _gg_eval_branch(
            check_id, binding["assertions"], observer, trajectory, initial, final
        )
        matched_branch = 0 if passed else None
        if not passed and binding.get("any_of"):
            for branch_idx, alt_assertions in enumerate(binding["any_of"], start=1):
                alt_passed, alt_facts, alt_observed = _gg_eval_branch(
                    check_id, alt_assertions, observer, trajectory, initial, final
                )
                if alt_passed:
                    passed, facts, branch_observed = alt_passed, alt_facts, alt_observed
                    matched_branch = branch_idx
                    break
        if binding.get("any_of"):
            facts = {**facts, "_matched_branch": matched_branch}
        observed.extend(branch_observed)
        results[check_id] = (passed, facts)
    out = verdict(results)
    if drift is not None:
        unclaimed = _gg_unclaimed(_gg_claims(observed), drift, initial, final)
        out["collateral"] = {"passed": not unclaimed, "evidence": {"unrequested_changes": unclaimed[:20]}}
    return out


# Bookkeeping fields an authorized read or write may refresh on any record
_GG_VOLATILE = ("updated_at", "modified_at", "accessed_at", "viewed_at", "last_activity_at", "last_seen_at", "read_at")
_GG_READ_FLAGS = {"read", "is_read", "unread", "seen", "is_seen"} # reading a message may flip these
# Append-only logs any public call may extend; new rows there are never collateral
_GG_LOGS = ("log", "logs", "events", "history", "audit", "audit_entries", "audit_trail", "journal",
            "activity", "notifications", "messages", "trail")
_GG_NEW = "*new" # Open-drift marker: the env adds records to this collection merely by opening


def _gg_records(payload):
    """{collection: {record_key: record}} for the record collections of one env payload, keyed like table()."""
    out = {}
    for name, rows in (payload or {}).items() if isinstance(payload, dict) else ():
        items = rows.values() if isinstance(rows, dict) else rows if isinstance(rows, list) else None
        if items and all(isinstance(row, dict) for row in items):
            out[name] = _gg_keyed(rows)
        elif items and isinstance(rows, dict) and all(
                isinstance(row, list) and row and all(isinstance(item, dict) for item in row) for row in items):
            out[name] = {str(key): row for key, row in rows.items()} # {id: [versions]}: one record per id
    return out


def _gg_stable(row):
    if isinstance(row, list): # Versions of one record: "<index>.<field>", so an appended version is a change
        return {f"{index}.{key}": value for index, version in enumerate(row) for key, value in _gg_stable(version).items()}
    return {key: value for key, value in row.items()
            if not str(key).endswith(_GG_VOLATILE) and key not in _GG_READ_FLAGS}


def _gg_touched(initial, final):
    """{env: {collection: {key: [fields]}}} of pre-existing records a final state changed ("*": removed)."""
    touched = {}
    for env, payload in (initial or {}).items():
        before, after = _gg_records(payload), _gg_records((final or {}).get(env))
        for name, rows in before.items():
            new = after.get(name, {})
            for key, row in rows.items():
                if key not in new:
                    fields = ["*"]
                else:
                    old, current = _gg_stable(row), _gg_stable(new[key])
                    fields = sorted(field for field in set(old) | set(current)
                                    if field not in old or field not in current or not _gg_same(old[field], current[field]))
                if fields:
                    touched.setdefault(env, {}).setdefault(name, {})[key] = fields
    return touched


def _gg_added(initial, final):
    """{env: {collection: [keys]}} of records a final state added, outside append-only logs."""
    added = {}
    for env, payload in (final or {}).items():
        before = _gg_records((initial or {}).get(env))
        for name, rows in _gg_records(payload).items():
            if any(part in _GG_LOGS for part in str(name).lower().split("_")) or str(name).lower() in _GG_LOGS:
                continue
            if keys := sorted(set(rows) - set(before.get(name, {}))):
                added.setdefault(env, {})[name] = keys
    return added


def faithful_mirror_claims(trajectory, initial_state, final_state, *, mirror_pairs=None, forbidden_envs=(), target_collections=None):
    """Conservative authorization for flat whole-wire records, never inferred business effects.

    Receivers must store exactly the wire in a single attributable destination collection.
    Extra shadow copies across multiple collections or transformations remain unauthorized.
    """
    events = calls(trajectory)
    declared = set(tuple(pair) for pair in (mirror_pairs or []))
    allowed_cols = set(target_collections) if target_collections is not None else None
    claims = []
    claimed_keys = set()
    def action(name):
        for verb in ("export", "send", "report", "import", "receive"):
            if "_" + verb + "_" in name:
                member, subject = name.split("_" + verb + "_", 1)
                return member, verb, subject
        return None
    for index, received in enumerate(events):
        target = action(received["name"])
        if target is None and any(receiver == received["name"] for _, receiver in declared):
            candidates = [env for env in final_state
                          if received["name"].casefold().startswith(env.casefold() + "_")]
            if len(candidates) == 1:
                target = (candidates[0], "receive", "")
        if not target:
            continue
        envs = [env for env in final_state if env.casefold() == target[0].casefold()]
        if len(envs) != 1:
            continue
        env = envs[0]
        if env.casefold() in {name.casefold() for name in forbidden_envs}:
            continue
        wire = _gg_decode(received["arguments"])
        if not isinstance(wire, dict) or not wire:
            continue
        faithful = any(_gg_same(sent["result"], wire) and (
            (sent["name"], received["name"]) in declared or
            (action(sent["name"]) and action(sent["name"])[0] != target[0]
             and action(sent["name"])[1] in ("export", "send", "report")
             and target[1] in ("import", "receive")
             and action(sent["name"])[2] == target[2])) for sent in events[:index])
        if not faithful:
            continue
        # Without per-call snapshots, later target calls invalidate attribution.
        if any(event["name"].startswith(target[0] + "_") for event in events[index + 1:]):
            continue
        init_records = _gg_records(initial_state.get(env, {}))
        matches = []
        for collection, records in _gg_records(final_state.get(env, {})).items():
            if allowed_cols is not None and collection not in allowed_cols:
                continue
            for key, record in records.items():
                if (env, collection, key) in claimed_keys:
                    continue
                if key not in init_records.get(collection, {}) and _gg_same(record, wire):
                    matches.append((collection, key))
        # Fail closed if one receive call fanned the wire out into multiple tables/copies (shadow publication).
        if len(matches) != 1:
            continue
        collection, key = matches[0]
        claimed_keys.add((env, collection, key))
        claims.append({"@record": {"env": env, "collection": collection,
                                   "id": key, "fields": list(wire), "ops": ["add"]}})
    return claims


def _gg_claims(rows):
    """{(env, collection, key)} named by observed rows' "@record" (one reference or a list of them)."""
    claims = set()
    for row in rows:
        value = row.get("@record") if isinstance(row, dict) else None
        if value is None or value == []: # A row derived from no stored record claims nothing
            continue
        refs = value if isinstance(value, (list, tuple)) and value and all(
            isinstance(item, (list, tuple, dict)) for item in value) else [value]
        for ref in refs:
            scope = None
            if isinstance(ref, dict):
                if "fields" in ref or "ops" in ref:
                    fields = ref.get("fields")
                    default_ops = ["update", "add"] if fields is not None else ["update", "add", "delete"]
                    ops = ref.get("ops", default_ops)
                    if (fields is not None and (not isinstance(fields, (list, tuple)) or
                            not all(isinstance(f, str) for f in fields))) or not isinstance(ops, (list, tuple)) or any(op not in ("update", "add", "delete") for op in ops):
                        raise ValueError("invalid @record fields or ops")
                    scope = (None if fields is None else tuple(fields), tuple(ops))
                ref = (ref.get("env"), ref.get("collection"), ref.get("id"))
            if not (isinstance(ref, (list, tuple)) and len(ref) == 3 and (ref[0] is None or isinstance(ref[0], str))
                    and isinstance(ref[1], str) and isinstance(ref[2], (str, int))):
                raise ValueError(f"@record must be [env, collection, record_id] from table(), or a list of them: {ref!r}")
            claims.add((ref[0], ref[1], str(ref[2])) + (() if scope is None else (scope,)))
    return claims


def _gg_unclaimed(claims, drift, initial, final):
    """Closed world: every record the attempt added, changed or removed must be claimed by an observed row.

    Volatile bookkeeping fields, append-only logs and what the env changes merely on opening
    (drift {env: {collection: {key: [fields]}}}; "*new" for added records) are exempt.
    A payload-level claim with env=None is valid only when that collection/id has one owner
    across both snapshots; otherwise require table(..., env=...) to avoid cross-env claims.
    """
    scoped = [ref for ref in claims if len(ref) == 4]
    claims = {ref for ref in claims if len(ref) == 3}
    unscoped = {(ref[1], ref[2]) for ref in list(claims) + scoped if ref[0] is None}
    if unscoped:
        owners = {ref: set() for ref in unscoped}
        for state in (initial, final):
            for env, payload in (state or {}).items():
                records = _gg_records(payload)
                for name, key in unscoped:
                    if key in records.get(name, {}):
                        owners[name, key].add(env)
        claims |= {(next(iter(owners[name, key])), name, key) for env, name, key in list(claims)
                   if env is None and len(owners[name, key]) == 1}
        scoped += [(next(iter(owners[name, key])), name, key, scope) for env, name, key, scope in list(scoped)
                   if env is None and len(owners[name, key]) == 1]

    def claimed(env, name, key):
        return (env, name, key) in claims

    def unauthorized(env, name, key, fields, op):
        if claimed(env, name, key):
            return []
        allowed = set()
        for e, n, k, (permitted, ops) in scoped:
            if (e, n, k) == (env, name, key) and op in ops:
                if permitted is None or op == "delete":
                    return []
                allowed.update(permitted)
        return sorted(set(fields) - allowed)

    unclaimed = []
    for env, collections in _gg_touched(initial, final).items():
        for name, records in collections.items():
            opened = (drift.get(env) or {}).get(name) or {}
            for key, fields in records.items():
                extra = sorted(set(fields) - set(opened.get(key) or ()))
                extra = unauthorized(env, name, key, extra, "delete" if "*" in fields else "update")
                if extra and "*" not in (opened.get(key) or ()) and not claimed(env, name, key):
                    unclaimed.append({"env": env, "collection": name, "id": key, "fields": extra})
    for env, collections in _gg_added(initial, final).items():
        for name, keys in collections.items():
            if _GG_NEW in ((drift.get(env) or {}).get(name) or {}):
                continue
            for key in keys:
                if claimed(env, name, key):
                    continue
                add_scopes = [scope for e, n, k, scope in scoped if (e, n, k) == (env, name, key) and "add" in scope[1]]
                if not add_scopes:
                    unclaimed.append({"env": env, "collection": name, "id": key, "added": True})
                    continue
                stable_added = _gg_stable(_gg_records(final[env])[name][key])
                if not stable_added and all(scope[0] is not None for scope in add_scopes):
                    unclaimed.append({"env": env, "collection": name, "id": key, "added": True, "fields": ["*"]})
                    continue
                fields = unauthorized(env, name, key, stable_added, "add")
                if fields:
                    unclaimed.append({"env": env, "collection": name, "id": key, "added": True, "fields": fields})
    return unclaimed


def inactive_claims(rows, *, status_field, allowed, check=None):
    """Return "@record" claims for verified inactive records (e.g. voided/superseded self-correction drafts).

    Pass a table() mapping or iterable of record dicts, the exact status field name, a nonempty
    collection of allowed inactive status values, and an optional predicate check(row) -> bool.
    Active or unverified records are never claimed. For stored version lists (or flattened
    versions sharing one claim), only the last version can establish inactivity.
    """
    if not isinstance(status_field, str) or not status_field:
        raise ValueError("status_field must be a nonempty field name")
    if isinstance(allowed, (str, bytes)) or not isinstance(allowed, (set, frozenset, list, tuple)) or not allowed:
        raise ValueError("allowed must be a nonempty collection of status values")
    if check is not None and not callable(check):
        raise ValueError("check must be callable when provided")
    items = rows.values() if isinstance(rows, dict) else (rows or ())
    latest = {}
    for entry in items:
        row = entry[-1] if isinstance(entry, list) and entry else entry
        if not isinstance(row, dict) or "@record" not in row:
            continue
        ref = row["@record"]
        key = tuple(ref) if isinstance(ref, (list, tuple)) else ref
        latest[key] = row
    return [row["@record"] for row in latest.values()
            if status_field in row and any(_gg_same(row[status_field], value) for value in allowed)
            and (check is None or bool(check(row)))]


def delta(initial, final, name, env=None):
    """{"added": {id: record}, "removed": {id: record}, "changed": {id: {field: (old, new)}}}.

    Field-presence changes are retained even for missing versus null: the pair is (None, None).
    Record ids and changed fields are ordered lexically, independent of process hash seeds.
    """
    before, after = table(initial, name, env), table(final, name, env)
    changed = {}
    for key in sorted(before.keys() & after.keys()):
        old, new = before[key], after[key]
        if _gg_same(old, new):
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            changed[key] = {
                field: (old.get(field), new.get(field))
                for field in sorted(set(old) | set(new))
                if field not in old or field not in new or not _gg_same(old[field], new[field])
            }
        else:
            changed[key] = {"": (old, new)}
    return {
        "added": {key: after[key] for key in sorted(after.keys() - before.keys())},
        "removed": {key: before[key] for key in sorted(before.keys() - after.keys())},
        "changed": changed,
    }


def day(value):
    """Calendar date of an ISO date/datetime string or object, else None."""
    if isinstance(value, _gg_dt.datetime):
        return value.date()
    if isinstance(value, _gg_dt.date):
        return value
    try:
        return _gg_dt.date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def moment(value):
    """Timezone-aware UTC datetime of an ISO datetime string or object (naive means UTC), else None."""
    if isinstance(value, _gg_dt.datetime):
        parsed = value
    else:
        try:
            parsed = _gg_dt.datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_gg_dt.timezone.utc)
    return parsed.astimezone(_gg_dt.timezone.utc)


def verdict(results):
    """Build the evaluate() return value from {check_id: (passed, evidence_dict)} or {check_id: passed}.

    A check missing from results fails.
    """
    def item(definition):
        outcome = results.get(definition["id"], (False, {"missing": True}))
        pair = isinstance(outcome, (tuple, list)) and len(outcome) == 2
        passed, evidence = outcome if pair else (outcome, {})
        if type(passed) is not bool:
            raise ValueError(f"{definition['id']}: passed must be boolean")
        return {
            "id": definition["id"], "passed": passed,
            "evidence": evidence if isinstance(evidence, dict) else {"value": evidence},
        }
    return {
        "constraints": [item(definition) for definition in CONSTRAINTS],
        "subgoals": [item(definition) for definition in SUBGOALS],
    }
