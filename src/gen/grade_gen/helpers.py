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


def _gg_tz_instant(value):
    """Parse an explicit timezone-aware ISO-8601 instant string to UTC datetime, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if (len(text) < 20 or text[4] != "-" or text[7] != "-"
            or text[10] not in ("T", " ") or text[13] != ":" or text[16] != ":"):
        return None
    if not (text.endswith("Z") or text[-6] in ("+", "-") or text[-5] in ("+", "-")):
        return None
    try:
        parsed = _gg_dt.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(_gg_dt.timezone.utc)


def _gg_same_instant(left, right):
    """True when both values are timezone-aware ISO-8601 strings representing the exact same UTC instant."""
    ma, mb = _gg_tz_instant(left), _gg_tz_instant(right)
    return ma is not None and mb is not None and ma == mb


def _gg_same(left, right):
    """JSON equality: numbers may differ in representation, but Boolean values are not numbers."""
    if type(left) in (int, float) and type(right) in (int, float):
        return all(type(value) is int or _gg_math.isfinite(value) for value in (left, right)) and left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _gg_same(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _gg_same(a, b) for a, b in zip(left, right)
        )
    if type(left) is str:
        return left == right
    return (left is None or type(left) is bool) and left == right


def _gg_same_members(left, right):
    """Compare one list's multiset membership; nested payloads retain their ordering."""
    if not isinstance(left, list) or not isinstance(right, list) or len(left) != len(right):
        return False
    matched = set()
    for item in left:
        match = next((index for index, candidate in enumerate(right)
                      if index not in matched and _gg_same(item, candidate)), None)
        if match is None:
            return False
        matched.add(match)
    return True


def same_records(actual, expected, fields, *, unordered_fields=()):
    """Unordered multiset of record dictionaries projected onto explicit fields.

    Pass lists/tuples of rows, already selected to the requested scope. Extra, missing and
    duplicate rows count; unlisted fields and row order do not. Every selected field must exist.
    Selected values compare with exact JSON equality; only numeric representation may vary.
    Only list-valued fields explicitly named in unordered_fields compare as multisets; all lists
    inside their members remain ordered. Business-specific filtering and explicitly permitted
    normalization (including clock instants) belong in the caller.
    """
    if (not isinstance(fields, (list, tuple)) or not fields
            or any(not isinstance(field, str) or not field for field in fields)
            or len(set(fields)) != len(fields)):
        raise ValueError("same_records fields must be nonempty unique field names")
    if (not isinstance(unordered_fields, (list, tuple))
            or any(not isinstance(field, str) or not field for field in unordered_fields)
            or len(set(unordered_fields)) != len(unordered_fields)
            or not set(unordered_fields) <= set(fields)):
        raise ValueError("same_records unordered_fields must be unique projected field names")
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
                      and all(_gg_same_members(row[field], candidate[field]) if field in unordered_fields
                              else _gg_same(row[field], candidate[field])
                              for field in fields)), None)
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


def _gg_compare_rows(assertion, actual):
    fields, expected = assertion["fields"], assertion["expected"]
    unordered_fields = assertion.get("unordered_fields", ())
    if not isinstance(actual, list) or any(not isinstance(row, dict) for row in actual):
        raise ValueError("observe must return a list of fact dictionaries")
    # Missing business fields fail the assertion; malformed producer containers are errors.
    if assertion["op"] == "rows_equal":
        passed = same_records(actual, expected, fields, unordered_fields=unordered_fields)
    elif any(any(field not in row for field in fields) for row in actual):
        passed = False
    else:
        remaining = list(actual)
        passed = True
        for row in expected:
            match = next((index for index, candidate in enumerate(remaining)
                          if same_records([candidate], [row], fields, unordered_fields=unordered_fields)), None)
            if match is None:
                passed = False
                break
            remaining.pop(match)
    return passed, {
        "expected": expected,
        "observed": [{field: row[field] for field in fields if field in row} for row in actual],
        # Producer-selected identities, not authenticated field provenance or write permission.
        "records": [row.get("@record") for row in actual],
    }


def _gg_evaluate(bindings, observer, trajectory, initial, final, drift=None, claim_records=None):
    results, permissions = {}, {}
    for check_id, binding in bindings.items():
        facts, passed, claims = {}, True, set()
        if claim_records is not None:
            refs = claim_records(check_id, _gg_copy.deepcopy(trajectory),
                                 _gg_copy.deepcopy(initial), _gg_copy.deepcopy(final))
            if not isinstance(refs, list):
                raise ValueError("claim_records must return a list of record references")
            claims.update(_gg_claim_refs(refs))
        for assertion in binding["assertions"]:
            if assertion["op"] == "unchanged":
                good, evidence = _gg_preserved(assertion, initial, final)
            else:
                # An observation cannot mutate another assertion's inputs or expected facts.
                actual = observer(check_id, assertion["id"], _gg_copy.deepcopy(trajectory),
                                  _gg_copy.deepcopy(initial), _gg_copy.deepcopy(final))
                good, evidence = _gg_compare_rows(assertion, actual)
                claims.update(_gg_claims(actual))
            facts[assertion["id"]] = {"passed": good, **evidence}
            passed = passed and good
        _gg_authorize(permissions, binding, claims, initial, final)
        results[check_id] = (passed, facts)
    out = verdict(results)
    if drift is not None:
        unclaimed = _gg_unclaimed(permissions, drift, initial, final)
        out["collateral"] = {"passed": not unclaimed, "evidence": {"unrequested_changes": unclaimed[:20]}}
    return out


# Choice-lint/diagnostic heuristics only; these names grant no runtime write permission.
_GG_VOLATILE = ("updated_at", "modified_at", "accessed_at", "viewed_at", "last_activity_at", "last_seen_at", "read_at")
_GG_READ_FLAGS = {"read", "is_read", "unread", "seen", "is_seen"}
_GG_NEW = "*new" # Exact captured rows added merely by opening; never collection-wide permission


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
                    old, current = _gg_record_fields(row), _gg_record_fields(new[key])
                    fields = sorted(field for field in set(old) | set(current)
                                    if field not in old or field not in current or not _gg_same(old[field], current[field]))
                if fields:
                    touched.setdefault(env, {}).setdefault(name, {})[key] = fields
    return touched


def _gg_added(initial, final):
    """{env: {collection: [keys]}} of all records added, including logs/history."""
    added = {}
    for env, payload in (final or {}).items():
        before = _gg_records((initial or {}).get(env))
        for name, rows in _gg_records(payload).items():
            if keys := sorted(set(rows) - set(before.get(name, {}))):
                added.setdefault(env, {})[name] = keys
    return added


def _gg_claim_refs(refs):
    for ref in refs:
        if not (isinstance(ref, (list, tuple)) and len(ref) == 3 and (ref[0] is None or isinstance(ref[0], str))
                and isinstance(ref[1], str) and type(ref[2]) in (str, int)):
            raise ValueError(f"@record must be [env, collection, record_id] from table(): {ref!r}")
        yield ref[0], ref[1], str(ref[2])


def _gg_claims(rows):
    """{(env, collection, key)} named by observed rows' "@record" (one reference or a list of them)."""
    claims = set()
    for row in rows:
        value = row.get("@record") if isinstance(row, dict) else None
        if value is None or value == []: # A row derived from no stored record claims nothing
            continue
        refs = value if isinstance(value, (list, tuple)) and value and all(
            isinstance(item, (list, tuple)) for item in value) else [value]
        claims.update(_gg_claim_refs(refs))
    return claims


def _gg_record_fields(row):
    """Top-level stored fields, including bookkeeping, flattened for version lists."""
    if isinstance(row, list):
        return {f"{index}.{key}": value for index, version in enumerate(row) for key, value in version.items()}
    return row


def _gg_authorize(permissions, binding, claims, initial, final):
    """Actual selected identities select records; only the frozen binding grants write permissions."""
    mutations = binding.get("mutations", [])
    if not claims or not mutations:
        return
    records = {}

    def exists(env, name, key):
        # Index each encountered environment once per check, not once per selected record.
        if env not in records:
            records[env] = (_gg_records((initial or {}).get(env)), _gg_records((final or {}).get(env)))
        return any(key in snapshot.get(name, {}) for snapshot in records[env])

    for owner, name, key in claims:
        if owner is None:
            owners = {env for state in (initial, final) for env in state or {} if exists(env, name, key)}
            if len(owners) != 1:
                continue
            owner = next(iter(owners))
        elif not exists(owner, name, key):
            continue
        for mutation in mutations:
            if (mutation["env"], mutation["collection"]) != (owner, name):
                continue
            allowed = permissions.setdefault((owner, name, key), {"fields": [], "create": False, "delete": False})
            for path in mutation["fields"]:
                if path not in allowed["fields"]:
                    allowed["fields"].append(path)
            allowed["create"] |= mutation["create"]
            allowed["delete"] |= mutation["delete"]


def _gg_leaf_paths(value, path=()):
    if isinstance(value, (dict, list)) and value:
        for key, child in (value.items() if isinstance(value, dict) else enumerate(value)):
            yield from _gg_leaf_paths(child, (*path, key))
    else:
        yield path


def _gg_changed_paths(before, after, path=()):
    """Changed JSON paths; replacing a container is not permission to change its parent."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            if key not in before or key not in after:
                child = after[key] if key in after else before[key]
                yield (*path, key) # Child permission cannot authorize creating/deleting its containing object.
                yield from _gg_leaf_paths(child, (*path, key))
            else:
                yield from _gg_changed_paths(before[key], after[key], (*path, key))
    elif isinstance(before, list) and isinstance(after, list):
        if path and len(before) != len(after):
            yield path # Individual child fields cannot authorize changing their parent membership.
        for index in range(max(len(before), len(after))):
            if index >= len(before) or index >= len(after):
                yield from _gg_leaf_paths(after[index] if index < len(after) else before[index], (*path, index))
            else:
                yield from _gg_changed_paths(before[index], after[index], (*path, index))
    elif not _gg_same(before, after):
        yield path


def _gg_allowed_path(path, fields):
    return any(len(field) <= len(path) and all(
        (type(actual) is int if token == "*" else type(token) is type(actual) and token == actual)
        for token, actual in zip(field, path)) for field in fields)


def _gg_unclaimed(permissions, drift, initial, final):
    """Closed world: every changed path, creation and deletion needs frozen authorization.

    Only observed opening drift is exempt; logs, read flags and timestamps are not.
    Record identities without a field/lifecycle permission never authorize changes.
    """
    unclaimed = []
    for env, payload in (initial or {}).items():
        before, after = _gg_records(payload), _gg_records((final or {}).get(env))
        for name, records in before.items():
            opened = (drift.get(env) or {}).get(name) or {}
            for key, row in records.items():
                allowed = permissions.get((env, name, key), {})
                exempt = opened.get(key) or []
                if "*" in exempt:
                    continue
                if key not in after.get(name, {}):
                    if not allowed.get("delete"):
                        unclaimed.append({"env": env, "collection": name, "id": key, "fields": ["*"]})
                    continue
                paths = [path for path in _gg_changed_paths(row, after[name][key])
                         if not _gg_allowed_path(path, allowed.get("fields", []))
                         and ".".join(map(str, path)) not in exempt]
                if paths:
                    unclaimed.append({"env": env, "collection": name, "id": key,
                                      "fields": sorted({".".join(map(str, path)) for path in paths})})
    for env, collections in _gg_added(initial, final).items():
        for name, keys in collections.items():
            opened_rows = ((drift.get(env) or {}).get(name) or {}).get(_GG_NEW) or {}
            final_rows = _gg_records(final[env]).get(name, {})
            unclaimed.extend({"env": env, "collection": name, "id": key, "added": True}
                             for key in keys if not permissions.get((env, name, key), {}).get("create")
                             and not (isinstance(opened_rows, dict) and key in opened_rows
                                      and _gg_same(opened_rows[key], final_rows[key])))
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


def instant(value):
    """Canonical UTC ISO string of moment(value), preserving microseconds, else None."""
    parsed = moment(value)
    return parsed.isoformat() if parsed is not None else None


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
