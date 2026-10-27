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


def table(state, name, env=None):
    """{record_id: record} for the named collection of a whole state or of one env's payload."""
    state = state or {}
    # A state maps envs to payloads; a payload maps collections to records
    payloads = [state.get(env)] if env is not None else [state, *state.values()]
    if env is None and name not in state:
        owners = [key for key, payload in state.items() if isinstance(payload, dict) and name in payload]
        if len(owners) > 1:
            raise ValueError(f"table({name!r}) exists in several environments {owners}; pass env=")
    for payload in payloads:
        rows = payload.get(name) if isinstance(payload, dict) else None
        if isinstance(rows, dict):
            return _GGTable((str(key), row) for key, row in rows.items())
        if isinstance(rows, list):
            return _GGTable(
                (str(row.get("id", index)), row)
                for index, row in enumerate(rows) if isinstance(row, dict)
            )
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


def same_records(actual, expected, fields):
    """Exact unordered multiset of record dictionaries projected onto explicit fields.

    Pass lists/tuples of rows, already selected to the requested scope. Extra, missing and
    duplicate rows count; unlisted fields and row order do not. Every selected field must exist.
    Business-specific filtering, normalization and range checks belong in the caller.
    """
    if (not isinstance(fields, (list, tuple)) or not fields
            or any(not isinstance(field, str) or not field for field in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError("same_records fields must be nonempty unique field names")
    if not isinstance(actual, (list, tuple)) or not isinstance(expected, (list, tuple)):
        return False
    if len(actual) != len(expected):
        return False
    projected = []
    for rows in (actual, expected):
        if any(not isinstance(row, dict) or any(field not in row for field in fields) for row in rows):
            return False
        projected.append([{field: row[field] for field in fields} for row in rows])
    remaining = projected[1]
    for row in projected[0]:
        match = next((index for index, candidate in enumerate(remaining) if _gg_same(row, candidate)), None)
        if match is None:
            return False
        remaining.pop(match)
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


def _gg_compare_rows(assertion, actual):
    fields, expected = assertion["fields"], assertion["expected"]
    if not isinstance(actual, list) or any(not isinstance(row, dict) for row in actual):
        raise ValueError("observe must return a list of fact dictionaries")
    # Missing business fields fail the assertion; malformed producer containers are errors.
    if assertion["op"] == "rows_equal":
        passed = same_records(actual, expected, fields)
    elif any(any(field not in row for field in fields) for row in actual):
        passed = False
    else:
        remaining = list(actual)
        passed = True
        for row in expected:
            match = next((index for index, candidate in enumerate(remaining)
                          if same_records([candidate], [row], fields)), None)
            if match is None:
                passed = False
                break
            remaining.pop(match)
    return passed, {
        "expected": expected,
        "observed": [{field: row[field] for field in fields if field in row} for row in actual],
    }


def _gg_evaluate(bindings, observer, trajectory, initial, final, allowed=None):
    results = {}
    for check_id, binding in bindings.items():
        facts, passed = {}, True
        for assertion in binding["assertions"]:
            if assertion["op"] == "unchanged":
                good, evidence = _gg_preserved(assertion, initial, final)
            else:
                # An observation cannot mutate another assertion's inputs or expected facts.
                actual = observer(check_id, assertion["id"], _gg_copy.deepcopy(trajectory),
                                  _gg_copy.deepcopy(initial), _gg_copy.deepcopy(final))
                good, evidence = _gg_compare_rows(assertion, actual)
            facts[assertion["id"]] = {"passed": good, **evidence}
            passed = passed and good
        results[check_id] = (passed, facts)
    out = verdict(results)
    if allowed is not None:
        good, evidence = _gg_collateral(allowed, initial, final)
        out["collateral"] = {"passed": good, "evidence": evidence}
    return out


# Bookkeeping fields an authorized read or write may refresh on any record
_GG_VOLATILE = ("updated_at", "modified_at", "accessed_at", "viewed_at", "last_activity_at", "last_seen_at", "read_at")
_GG_READ_FLAGS = {"read", "is_read", "unread", "seen", "is_seen"} # reading a message may flip these
# Append-only logs any public call may extend; new rows there are never collateral
_GG_LOGS = ("log", "logs", "events", "history", "audit", "audit_entries", "audit_trail", "journal",
            "activity", "notifications", "messages", "trail")
_GG_NEW = "*new" # Allowlist marker: accepted solutions added records to this collection


def _gg_records(payload):
    """{collection: {record_key: record}} for the id-keyed record collections of one env payload."""
    out = {}
    for name, rows in (payload or {}).items() if isinstance(payload, dict) else ():
        if isinstance(rows, dict) and rows and all(isinstance(row, dict) for row in rows.values()):
            out[name] = {str(key): row for key, row in rows.items()}
        elif isinstance(rows, list) and rows and all(isinstance(row, dict) and "id" in row for row in rows):
            out[name] = {str(row["id"]): row for row in rows}
    return out


def _gg_stable(row):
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
    """{env: [collections]} where a final state holds new records, outside append-only logs."""
    added = {}
    for env, payload in (final or {}).items():
        before = _gg_records((initial or {}).get(env))
        for name, rows in _gg_records(payload).items():
            if any(part in _GG_LOGS for part in str(name).lower().split("_")) or str(name).lower() in _GG_LOGS:
                continue
            if set(rows) - set(before.get(name, {})):
                added.setdefault(env, []).append(name)
    return added


def _gg_collateral(allowed, initial, final):
    """Unrequested changes fail the attempt: a field of a pre-existing record that no Judge-accepted
    solution changed (allowlist {env: {collection: {key: [fields]}}}; "*" permits removal), or new
    records in a collection no Judge-accepted solution added to (key "*new").

    Extra new records in a collection accepted solutions also add to are left to the checks,
    because supported routes may split or reissue them.
    """
    unrequested = []
    for env, collections in _gg_touched(initial, final).items():
        for name, records in collections.items():
            permitted = (allowed.get(env) or {}).get(name) or {}
            for key, fields in records.items():
                # Accepted solutions changed only these fields of this record; "*" permits removal
                extra = sorted(set(fields) - set(permitted.get(key) or ()))
                if extra and "*" not in (permitted.get(key) or ()):
                    unrequested.append({"env": env, "collection": name, "id": key, "fields": extra})
    for env, names in _gg_added(initial, final).items():
        unrequested.extend({"env": env, "collection": name, "id": _GG_NEW} for name in names
                           if _GG_NEW not in ((allowed.get(env) or {}).get(name) or {}))
    return not unrequested, {"unrequested_changes": unrequested[:20]}


def delta(initial, final, name, env=None):
    """{"added": {id: record}, "removed": {id: record}, "changed": {id: {field: (old, new)}}}.

    Field-presence changes are retained even for missing versus null: the pair is (None, None).
    """
    before, after = table(initial, name, env), table(final, name, env)
    changed = {}
    for key in before.keys() & after.keys():
        old, new = before[key], after[key]
        if _gg_same(old, new):
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            changed[key] = {
                field: (old.get(field), new.get(field))
                for field in set(old) | set(new)
                if field not in old or field not in new or not _gg_same(old[field], new[field])
            }
        else:
            changed[key] = {"": (old, new)}
    return {
        "added": {key: after[key] for key in after.keys() - before.keys()},
        "removed": {key: before[key] for key in before.keys() - after.keys()},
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
        return {
            "id": definition["id"], "passed": bool(passed),
            "evidence": evidence if isinstance(evidence, dict) else {"value": evidence},
        }
    return {
        "constraints": [item(definition) for definition in CONSTRAINTS],
        "subgoals": [item(definition) for definition in SUBGOALS],
    }
