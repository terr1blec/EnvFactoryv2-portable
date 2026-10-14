"""Host helpers injected verbatim into every grade module: standard library only, total, never raise.

Graders call these instead of re-implementing decoding, tool-success detection, record lookup
and state diffs. Private names carry a `_gg_` prefix to avoid collisions.
"""
import datetime as _gg_dt
import json as _gg_json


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


def delta(initial, final, name, env=None):
    """{"added": {id: record}, "removed": {id: record}, "changed": {id: {field: (old, new)}}}."""
    before, after = table(initial, name, env), table(final, name, env)
    changed = {}
    for key in before.keys() & after.keys():
        old, new = before[key], after[key]
        if old == new:
            continue
        if isinstance(old, dict) and isinstance(new, dict):
            changed[key] = {
                field: (old.get(field), new.get(field))
                for field in set(old) | set(new) if old.get(field) != new.get(field)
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
