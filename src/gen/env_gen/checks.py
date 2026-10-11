"""Deterministic checks a generated environment must pass around the Judge's audit.

They cover what a stochastic audit samples unevenly: the runtime clock contract, and that
invalid input is refused without a crash or a partial write. Before the Judge, each tool is
probed from the default world; after it, each state-changing call the Judge made is replayed
with one argument made invalid, which reaches branches the default world cannot.
"""

import copy
import json
import re
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.tools.world_author import changes
from src.utils.tool_result import is_tool_error

CLOCK_FIELDS = ("current_time", "current_date")
UNKNOWN_ID = "zz_unknown_404"
IMPOSSIBLE_DATE = "2025-02-31"
MAX_REPORTED = 8 # Findings per kind; more add tokens without new information

_READ_VERBS = ("get", "list", "search", "find", "lookup", "view", "describe", "query", "preview", "check")
_WRITE_PHRASES = ("check_in", "check_out") # Read verbs that also start a write tool's name
_DATE_WORDS = {"date", "at", "on", "time", "datetime", "timestamp", "utc", "deadline", "until", "since", "day"}
_DATE_HINTS = re.compile(r"\bdate\b|iso[- ]?8601|yyyy-mm-dd|timestamp", re.IGNORECASE)
_TIME_HINTS = re.compile(r"time|_at$|utc|timestamp|hh:mm", re.IGNORECASE)
# A second clock is named like one; an event date that happens to equal today is not
_CLOCK_NAMES = re.compile(
    r"today|now|as_of(_date|_time)?|(current|business|system|demo|workspace|reference|sim(ulated|ulation)?)_(date|time)",
    re.IGNORECASE,
)
# A baseline crash with one of these messages is the code's own bug, not a guessed argument's (the text omits the exception type)
_CODE_BUGS = re.compile(
    r"has no attribute|name '[^']+' is not defined|unexpected keyword argument|missing \d+ required|not subscriptable|"
    r"not supported between|unsupported operand|offset-naive|not associated with a value|"
    r"not enough values to unpack|object is not callable|object is not iterable"
)


def _parse_clock(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _scalar_fields(obj: dict, path: Tuple[str, ...] = ()) -> Iterable[Tuple[Tuple[str, ...], Any]]:
    """Fields of the main model and of its nested single objects; record collections are skipped."""
    for name, value in obj.items():
        if isinstance(value, dict):
            if not (value and all(isinstance(row, dict) for row in value.values())):
                yield from _scalar_fields(value, path + (name,))
        elif not isinstance(value, list):
            yield path + (name,), value


def _get(obj: Any, path: Tuple[str, ...]) -> Any:
    for name in path:
        obj = obj.get(name) if isinstance(obj, dict) else None
    return obj


def check_clock(manager, env: str) -> List[str]:
    """The runtime advances only `current_time`/`current_date`; a second stored date freezes."""
    state = manager.default_world(env)
    clock_field = next((f for f in CLOCK_FIELDS if _parse_clock(state.get(f))), None)
    if clock_field is None:
        return [] # A tick-based world keeps its own clock; the Code prompt asks for `current_time`
    clock = state[clock_field]
    later = (_parse_clock(clock) + timedelta(days=40)).isoformat().replace("+00:00", "Z")
    client_id = f"{env}-clock"
    try:
        advanced = manager.advance_state(env, state, later)
        manager.get_or_create_client(client_id, copy.deepcopy(advanced))
        loaded = manager.get_config(client_id).get(clock_field)
    except Exception as exc:
        return [f"Advancing the default world's clock to {later} raised {type(exc).__name__}: {exc}"]
    finally:
        manager.close_client(client_id)
    findings = []
    if _parse_clock(loaded) != _parse_clock(later):
        findings.append(
            f"Loading a world whose `{clock_field}` is {later} gives {loaded!r}: the constructor "
            f"overwrites the stored clock. Build the model from the given config unchanged."
        )
    findings += [
        f"Field `{'.'.join(path)}` ({value!r}) repeats the clock but stays fixed when the runtime "
        f"advances `{clock_field}`, so every rule that reads it freezes. Remove it and derive the date "
        f"from `{clock_field}` wherever it is used (or move it in a module-level `advance(state, new_time)` hook)."
        for path, value in _scalar_fields(state)
        if path != (clock_field,) and isinstance(value, str) and _parse_clock(value)
        and _CLOCK_NAMES.fullmatch(path[-1])
        and value[:10] == clock[:10] and _get(advanced, path) == value
    ]
    return findings


def _param_type(spec: dict) -> str:
    kind = spec.get("type")
    if isinstance(kind, list):
        return next((k for k in kind if k != "null"), "string")
    if kind:
        return kind
    return next((o["type"] for o in spec.get("anyOf", []) if o.get("type") not in (None, "null")), "string")


def _is_id(name: str) -> bool:
    return name == "id" or name.endswith(("_id", "_ids"))


def _is_date(name: str, spec: dict) -> bool:
    return bool(_DATE_WORDS & set(name.lower().split("_")) or _DATE_HINTS.search(spec.get("description", "")))


def _singular(name: str) -> str:
    if name.endswith("ies"):
        return name[:-3] + "y"
    if name.endswith(("sses", "xes", "ches", "shes")):
        return name[:-2]
    return name[:-1] if name.endswith("s") else name


def _default_args(properties: dict, required: List[str], state: dict) -> dict:
    """Plausible required arguments from the default world, so a probe gets past the other checks."""
    ids = {
        _singular(name): sorted(rows)
        for name, rows in state.items()
        if isinstance(rows, dict) and rows and all(isinstance(r, dict) for r in rows.values())
    }
    clock = next((state[f] for f in CLOCK_FIELDS if isinstance(state.get(f), str)), "2025-01-01")
    args = {}
    for name in required:
        spec = properties.get(name, {})
        kind = _param_type(spec)
        if spec.get("enum"):
            args[name] = spec["enum"][0]
        elif "default" in spec and spec["default"] is not None:
            args[name] = spec["default"]
        elif kind == "string" and _is_id(name):
            stem = re.sub(r"_ids?$", "", name)
            args[name] = next((rows[0] for s, rows in ids.items() if stem == s or stem.endswith("_" + s)), "1")
        elif kind == "string" and _is_date(name, spec):
            timed = _TIME_HINTS.search(name) or _TIME_HINTS.search(spec.get("description", ""))
            args[name] = clock if timed else clock[:10]
        else:
            args[name] = {"integer": 1, "number": 1.0, "boolean": True, "array": [], "object": {}}.get(kind, "1")
    return args


def _invalid_values(name: str, spec: dict) -> List[Any]:
    kind = _param_type(spec)
    if kind == "string":
        if _is_id(name):
            return [UNKNOWN_ID]
        return [IMPOSSIBLE_DATE, ""] if _is_date(name, spec) else [""]
    if kind in ("integer", "number"):
        return [-1]
    if kind == "array":
        item = _param_type(spec.get("items", {}))
        return [{"object": [{}], "string": [UNKNOWN_ID], "integer": [-1], "number": [-1]}[item]] if item in (
            "object", "string", "integer", "number") else []
    if kind == "object":
        return [{"zz_unknown": "zz_unknown"}]
    return []


def _is_read(short: str) -> bool:
    return short.split("_", 1)[0] in _READ_VERBS and not short.startswith(_WRITE_PHRASES)


def _lazy_reads(manager, env: str, state: dict, ledger: List[Dict[str, Any]]) -> List[str]:
    """Reads replayed on the Judge's final world after time passes; a read that settles overdue work writes."""
    clock_field = next((f for f in CLOCK_FIELDS if _parse_clock(state.get(f))), None)
    if clock_field is None:
        return []
    later = (_parse_clock(state[clock_field]) + timedelta(days=400)).isoformat().replace("+00:00", "Z")
    advanced = manager.advance_state(env, state, later)
    client_id, writes, seen = f"{env}-lazy", [], set()
    try:
        for entry in ledger:
            tool, args = entry.get("tool_name"), entry.get("arguments")
            args = json.loads(args) if isinstance(args, str) and args.strip().startswith("{") else args
            key = json.dumps([tool, args], sort_keys=True, default=str)
            if not isinstance(tool, str) or not isinstance(args, dict) or key in seen or not _is_read(tool.split("_", 1)[-1]):
                continue
            seen.add(key)
            manager.close_client(client_id)
            manager.get_or_create_client(client_id, copy.deepcopy(advanced))
            before = manager.get_config(client_id)
            if manager.call_tool(client_id, tool, args).startswith("Error calling "):
                continue
            after = manager.get_config(client_id)
            if before != after:
                writes.append(f"{tool.split('_', 1)[-1]}({json.dumps(args, ensure_ascii=False)}) changed {_changed_paths(before, after)}")
    finally:
        manager.close_client(client_id)
    if not writes:
        return []
    return [
        "Once time had passed, these read tools changed state on the Judge's final world; a read never "
        "writes, so apply time-driven effects in a module-level `advance(state, new_time)` hook or compute "
        "them into the returned copy: " + "; ".join(writes[:MAX_REPORTED])
    ]


def _render_call(tool: str, name: str, value: Any, base: dict) -> str:
    others = ", other arguments valid" if set(base) - {name} else ""
    return f"{tool.split('_', 1)[-1]}({name}={json.dumps(value, ensure_ascii=False)}{others})"


def _crash_message(result: str) -> str:
    message = " ".join(result.split(": ", 1)[-1].split())
    return message.split(" For further information")[0][:200]


def _changed_paths(before: dict, after: dict) -> str:
    paths = sorted({"/" + "/".join(path) for path in changes(before, after)})
    return ", ".join(paths[:4]) + (f", +{len(paths) - 4} more" if len(paths) > 4 else "")


def _probe(manager, env: str, cases: Iterable[Tuple[dict, str, dict]]) -> List[str]:
    """Each case is (state, tool, valid args); every argument is made invalid once, from that state."""
    properties = {
        schema["function"]["name"]: schema["function"]["parameters"].get("properties", {})
        for schema in manager.filter_tools([env])
    }
    client_id = f"{env}-checks"
    crashes, broken, partial, accepted, writes, seen = [], [], [], [], [], set()

    def fresh(state: dict) -> None:
        manager.close_client(client_id)
        manager.get_or_create_client(client_id, copy.deepcopy(state))

    try:
        for state, tool, base in cases:
            if not manager.validate_config(env, state).startswith("Successfully"):
                continue # A snapshot the schema rejects is the Judge's finding, not a probe's
            fresh(state)
            before = manager.get_config(client_id)
            baseline = manager.call_tool(client_id, tool, base)
            if baseline.startswith("Error calling "):
                # A guessed argument can cause a value error, so only messages that name a code bug are reported
                if _CODE_BUGS.search(baseline):
                    broken.append(f"{tool.split('_', 1)[-1]}({json.dumps(base, ensure_ascii=False)}) raised: {_crash_message(baseline)}")
                continue # Any other crash would be blamed on the probed argument, not the guessed baseline
            after = manager.get_config(client_id)
            short = tool.split("_", 1)[-1]
            if _is_read(short) and before != after:
                writes.append(f"{short}({json.dumps(base, ensure_ascii=False)}) changed {_changed_paths(before, after)}")
            for name, spec in properties.get(tool, {}).items():
                for bad in _invalid_values(name, spec):
                    args = {**base, name: bad}
                    key = json.dumps([tool, args], sort_keys=True)
                    if key in seen:
                        continue
                    seen.add(key)
                    fresh(state)
                    before = manager.get_config(client_id)
                    result = manager.call_tool(client_id, tool, args)
                    after = manager.get_config(client_id)
                    call = _render_call(tool, name, bad, base)
                    if result.startswith("Error calling "):
                        crashes.append(f"{call} raised: {_crash_message(result)}")
                    if before != after and is_tool_error(result):
                        partial.append(f"{call} was refused but changed {_changed_paths(before, after)}")
                    elif bad == IMPOSSIBLE_DATE and before != after and IMPOSSIBLE_DATE in json.dumps(after):
                        accepted.append(f"{call} stored the impossible date {IMPOSSIBLE_DATE}")
    finally:
        manager.close_client(client_id)

    findings = []
    if writes:
        findings.append(
            "These read tools changed state on a successful call; a read never writes, not even a "
            "request counter or a recomputed field, so compute into the returned copy: "
            + "; ".join(writes[:MAX_REPORTED])
        )
    if broken:
        findings.append(
            "These tools crashed on a valid call from the default world, which is a defect in the "
            "implementation (a missing attribute or helper, a wrong signature or type): "
            + "; ".join(broken[:MAX_REPORTED])
        )
    if crashes:
        findings.append(
            "These calls raised an exception instead of returning the API's refusal body; validate "
            "the input and return a refusal: " + "; ".join(crashes[:MAX_REPORTED])
        )
    if partial:
        findings.append(
            "These refused calls changed state; a refusal must leave the complete state unchanged "
            "(no ID counter, clock, record or log write), so validate the whole request before the "
            "first write: " + "; ".join(partial[:MAX_REPORTED])
        )
    if accepted:
        findings.append(
            "These calls accepted an impossible calendar date; parse dates strictly and refuse "
            "invalid ones: " + "; ".join(accepted[:MAX_REPORTED])
        )
    return findings


def probe_default_world(manager, env: str) -> List[str]:
    """Probe every tool from the default world with plausible arguments."""
    state = manager.default_world(env)
    cases = []
    for schema in manager.filter_tools([env]):
        parameters = schema["function"]["parameters"]
        base = _default_args(parameters.get("properties", {}), parameters.get("required", []), state)
        cases.append((state, schema["function"]["name"], base))
    return _probe(manager, env, cases)


def probe_judge_calls(manager, env: str, default_state: dict, ledger: List[Dict[str, Any]]) -> List[str]:
    """Replay the Judge's calls; probe the first state-changing success of each tool from its own pre-state."""
    client_id = f"{env}-replay"
    cases, probed, final = [], set(), None
    try:
        manager.close_client(client_id)
        manager.get_or_create_client(client_id, copy.deepcopy(default_state))
        for entry in ledger:
            tool, args = entry.get("tool_name"), entry.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    continue
            if not isinstance(args, dict):
                continue
            before = manager.get_config(client_id)
            result = manager.call_tool(client_id, tool, args)
            if (tool not in probed and not is_tool_error(result)
                    and manager.get_config(client_id) != before):
                probed.add(tool)
                cases.append((before, tool, args))
        final = manager.get_config(client_id)
    finally:
        manager.close_client(client_id)
    return _probe(manager, env, cases) + (_lazy_reads(manager, env, final, ledger) if final else [])


def check_aliases(manager, env: str) -> List[str]:
    """State is stored under field names, so an alias makes Seed and the tools disagree on a key."""
    module = manager._servers[env]["module"]
    aliased = [
        f"{model.__name__}.{name} (alias `{field.alias}`)"
        for model in getattr(module, "DATABASE_SCHEMA", [])
        for name, field in getattr(model, "model_fields", {}).items()
        if field.alias and field.alias != name
    ]
    if not aliased:
        return []
    return [
        "These state fields declare an alias, but state is stored and authored under the field name, "
        "so a world written with the alias is rejected; rename the field to its key and drop the alias: "
        + "; ".join(aliased[:MAX_REPORTED])
    ]


def run_checks(manager, env: str) -> List[str]:
    """Findings of the pre-Judge checks, as feedback for the CodeAgent."""
    return check_aliases(manager, env) + check_clock(manager, env) + probe_default_world(manager, env)
