"""Deterministic checks a generated environment must pass around the Judge's audit.

They cover what a stochastic audit samples unevenly: the runtime clock contract, that no
attribute read misspells a declared field, and that invalid input is refused without a crash or a partial write. Before the Judge, each tool is
probed from the default world; after it, the Judge's writes are replayed and checked for
strict state round-trips, with bounded argument probes from several reached states.
"""

import ast
import copy
import datetime as datetime_module
import difflib
import hashlib
import inspect
import json
import math
import re
from collections import Counter, OrderedDict, defaultdict, deque
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from collections.abc import Mapping
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticSerializationError

from src.gen.evidence import handoff_payload, wire_type_conflict
from src.utils.hashing import sha256_json
from src.gen.env_gen.state import ADVANCE_TIME
from src.tools.world_author import _same_json_value, changes, collection_errors
from src.utils.parser import json_object, truncate
from src.utils.tool_result import is_tool_error

CLOCK_FIELDS = ("current_time", "current_date")
UNKNOWN_ID = "zz_unknown_404"
IMPOSSIBLE_DATE = "2025-02-31"
OUTSIDE_ENUM = "zz_not_listed"
MAX_REPORTED = 8 # Findings per kind; more add tokens without new information
MAX_TOOL_PROBE_STATES = 3 # Argument probes are bounded; every recorded write is still round-trip checked
STATE_ROUND_TRIP_PREFIX = "These successful writes leave a saved state that cannot round-trip through its schema unchanged;"

_READ_VERBS = ("get", "list", "search", "find", "lookup", "view", "describe", "query", "preview", "check", "read", "fetch", "inspect")
_WRITE_PHRASES = ("check_in", "check_out") # Read verbs that also start a write tool's name
# A sketch that says a read-named tool writes (or that it changes nothing) outranks the name
_DECLARES_WRITE = re.compile(
    r"\b(?:assigns?|assess(?:es)?|persists?|writes?|updates?|materiali[sz]es?|transitions?|stores?|saves?|"
    r"creates|allocates|inserts)\b(?![-\w]| access)|\b(?:records|logs|issues) (?:a|an|the|new|one)\b|"
    r"\bsets? [\w.\[\]]+\s*=",
    re.IGNORECASE,
)
# "Requires no write access to incidents" limits a permission; it does not say the tool changes nothing
_DECLARES_READ = re.compile(
    r"\bno (state |side[- ]?effects?|mutations?|writes?)(?! access)|state (is )?unchanged|pure(ly)? (a )?read|read-only|"
    r"never (writes|mutates|modifies|updates)|(does|do) not (write|modify|mutate|change|persist|store|update)|"
    r"leaves? (the )?state unchanged",
    re.IGNORECASE,
)
_DATE_WORDS = {"date", "at", "on", "time", "datetime", "timestamp", "utc", "deadline", "until", "since"}
_NUMERIC_TEXT = re.compile(
    r"\b(?:numeric|float|decimal|(?:a|finite|measured) number|number (?:such as|as (?:text|string)))\b",
    re.IGNORECASE,
)
# A second clock is named like one; an event date that happens to equal today is not
_CLOCK_NAMES = re.compile(
    r"today|now|as_of(_date|_time)?|(current|business|system|demo|workspace|reference|sim(ulated|ulation)?)_(date|time)",
    re.IGNORECASE,
)
# Attribute names of the builtin and stdlib types generated code calls methods on
_STDLIB_ATTRS = set().union(*(dir(t) for t in (
    str, bytes, int, float, bool, list, dict, set, frozenset, tuple, datetime, date, time, timedelta, Decimal,
    BaseModel, Enum, re.Match, re.Pattern, Counter, OrderedDict, defaultdict, deque, datetime_module, json, re,
)))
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


ADVANCE_TIME_SCHEMA = {"type": "function", "function": {
    "name": ADVANCE_TIME,
    "description": "Audit control, not an environment tool: move this world's clock forward to new_time, applying "
                   "the environment's time-driven effects, so deadlines, windows and expiry can be tested live.",
    "parameters": {"type": "object", "properties": {"new_time": {
        "type": "string", "description": "A later ISO 8601 timestamp, e.g. 2026-08-02T09:00:00Z."}},
        "required": ["new_time"]}}}


def advance_clock(manager, client_id: str, env: str, args: Any) -> str:
    """Move a live client's clock through the environment's advance hook; a failing hook reports the failure."""
    current = manager.get_config(client_id)
    clock_field = next((f for f in CLOCK_FIELDS if _parse_clock(current.get(f))), None)
    new_time = args.get("new_time") if isinstance(args, dict) else None
    moment = _parse_clock(new_time)
    if clock_field is None:
        return json.dumps({"error": "This world has no current_time clock to advance."})
    now = _parse_clock(current[clock_field])
    if moment is not None: # Written in the world's own clock format, so its tools never mix naive and aware times
        moment = moment.replace(tzinfo=now.tzinfo) if moment.tzinfo is None or now.tzinfo is None else moment.astimezone(now.tzinfo)
    if moment is None or moment <= now:
        return json.dumps({"error": f"new_time must be an ISO 8601 timestamp after {current[clock_field]}; "
                                    "time never moves backwards."})
    new_time = moment.isoformat()
    if current[clock_field].endswith("Z"):
        new_time = new_time.replace("+00:00", "Z")
    try:
        world = manager.advance_state(env, current, new_time)
    except Exception as exc:
        return f"Error calling {ADVANCE_TIME}: the environment's advance hook raised {type(exc).__name__}: {exc}"
    manager.close_client(client_id)
    try:
        manager.get_or_create_client(client_id, world)
    except Exception as exc:
        manager.get_or_create_client(client_id, current)
        return f"Error calling {ADVANCE_TIME}: the resulting world is invalid: {exc}"
    loaded = manager.get_config(client_id)
    return json.dumps({"success": True, "current_time": next((loaded[f] for f in CLOCK_FIELDS if f in loaded), None)})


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
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    # `time_zone` and `on_behalf_of` are not dates. Calendar-specific prefixes
    # still cover DateSampled/date_of_birth without matching generic time/on/at.
    return bool(normalized.rsplit("_", 1)[-1] in _DATE_WORDS
                or normalized.startswith(("date_", "datetime_", "timestamp_"))
                or _date_format(spec) in {"date", "date-time"})


def _parameter_words(name: str) -> set:
    return set(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower().split("_"))


def _date_format(spec: dict) -> Optional[str]:
    return spec.get("format") or next((
        item.get("format") for item in spec.get("anyOf", []) if item.get("format")
    ), None)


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
            date_format = _date_format(spec)
            timed = date_format == "date-time" or date_format != "date" and bool(
                _parameter_words(name) & {"time", "datetime", "timestamp", "utc", "at"})
            args[name] = clock if timed else clock[:10]
        else:
            args[name] = {"integer": 1, "number": 1.0, "boolean": True, "array": [], "object": {}}.get(kind, "1")
    return args


def _invalid_values(name: str, spec: dict) -> List[Any]:
    kind = _param_type(spec)
    if spec.get("enum"):
        if all(isinstance(value, str) for value in spec["enum"]):
            return [OUTSIDE_ENUM]
        return [min([value for value in spec["enum"] if isinstance(value, int)] or [0]) - 1]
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


def _boundary_values(spec: dict) -> List[Any]:
    """Small positive numeric candidates, filtered by declared schema constraints.

    A controlled refusal remains legal: domain limits need not be in the transport schema.
    These candidates find rounding bugs that negative-only validation probes cannot reach.
    """
    if _param_type(spec) != "number" or spec.get("enum"):
        return []
    values = []
    for value in (0.01, 0.1):
        if isinstance(spec.get("minimum"), (int, float)) and value < spec["minimum"]:
            continue
        if isinstance(spec.get("maximum"), (int, float)) and value > spec["maximum"]:
            continue
        if isinstance(spec.get("exclusiveMinimum"), (int, float)) and value <= spec["exclusiveMinimum"]:
            continue
        if isinstance(spec.get("exclusiveMaximum"), (int, float)) and value >= spec["exclusiveMaximum"]:
            continue
        multiple = spec.get("multipleOf")
        if isinstance(multiple, (int, float)) and multiple > 0 and Decimal(str(value)) % Decimal(str(multiple)):
            continue
        values.append(value)
    return values


def _utc_alias_values(name: str, spec: dict, baseline: Any) -> List[str]:
    """One UTC Z/+00:00 spelling, preserving every fractional digit verbatim."""
    if (not isinstance(baseline, str) or _param_type(spec) != "string" or spec.get("enum")
            or not _is_date(name, spec)):
        return []
    moment = _parse_clock(baseline)
    if moment is None or moment.tzinfo is None or moment.utcoffset() != timedelta(0):
        return []
    if baseline.endswith("Z"):
        return [baseline[:-1] + "+00:00"]
    if baseline.endswith("+00:00"):
        return [baseline[:-6] + "Z"]
    return []


def _nonfinite_values(name: str, spec: dict, baseline: Any) -> List[Any]:
    """Probe numeric text only when its contract and a successful call establish that meaning."""
    if spec.get("enum"):
        return []
    kind = _param_type(spec)
    # NaN and infinity are floating-point values; probing an integer with one
    # would bypass the declared argument type instead of checking numeric bounds.
    if kind not in {"number", "string"}:
        return []
    # An optional numeric parameter may be omitted in the ledger. Its declared
    # type still establishes numeric meaning; text needs stronger evidence.
    if kind != "string":
        return [float("nan"), float("inf"), float("-inf")]
    if (
        not isinstance(baseline, str) or _parameter_words(name) & {"id", "ids", "uid", "code", "reference", "identifier"}
        or _is_date(name, spec) or not _NUMERIC_TEXT.search(spec.get("description", ""))
    ):
        return []
    try:
        if not math.isfinite(float(baseline)):
            return []
    except (TypeError, ValueError, OverflowError):
        return []
    return ["nan", "inf", "1e309"]


def _state_round_trip_problem(manager, env: str, state: dict) -> Optional[str]:
    """Validate the saved representation and invariants, without transition permissions."""
    try:
        snapshot = json.loads(json.dumps(state, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        return f"saved state is not strict JSON: {truncate(str(exc), 500)}"
    try:
        canonical = manager.canonicalize_config(env, copy.deepcopy(snapshot))
    except (ValidationError, PydanticSerializationError) as exc:
        # Preserve the exact offending call as a finding instead of losing the entire audit.
        return f"schema round-trip raised {type(exc).__name__}: {truncate(str(exc).split(' For further information')[0], 500)}"
    # Unexpected checker failures propagate: an unavailable check must not be read as a pass or a proven domain defect.
    if not _same_json_value(canonical, snapshot):
        return f"schema reload changes the saved representation at {_changed_paths(snapshot, canonical)}"
    try:
        manager.validate_state(env, copy.deepcopy(snapshot))
    except (ValueError, AssertionError) as exc:
        return f"state invariant check raised {type(exc).__name__}: {truncate(str(exc), 500)}"
    return None


def _state_findings(problems: Dict[str, str]) -> List[str]:
    if not problems:
        return []
    return [
        STATE_ROUND_TRIP_PREFIX + " "
        "validate the final stored values before committing, including rounding and normalization: "
        + "; ".join(f"{call}: {problem}" for problem, call in list(problems.items())[:MAX_REPORTED])
    ]


def is_read_tool(short: str, effects: Mapping[str, bool] | frozenset = frozenset()) -> bool:
    if isinstance(effects, Mapping) and short in effects:
        return not effects[short]
    # The cached Plaid lookup uses the endpoint's noun-first name; sync and refresh still write.
    return ((short == "accounts_get" or short.split("_", 1)[0] in _READ_VERBS)
            and not short.startswith(_WRITE_PHRASES) and short not in effects)


def declared_effects(sketch: dict) -> Dict[str, bool]:
    """Explicit Draft effects, with prose inference only for legacy read-named writers."""
    effects = {}
    for tool in sketch.get("tools") or []:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            continue
        if isinstance(tool.get("writes"), bool):
            effects[tool["name"]] = tool["writes"]
            continue
        behavior = tool.get("behavior")
        if (isinstance(behavior, str) and is_read_tool(tool["name"])
                and _DECLARES_WRITE.search(behavior) and not _DECLARES_READ.search(behavior)):
            effects[tool["name"]] = True
    return effects


def _lazy_reads(manager, env: str, state: dict, ledger: List[Dict[str, Any]], effects: Mapping[str, bool] | frozenset) -> List[str]:
    """Reads replayed on the Judge's final world after time passes; a read that settles overdue work writes."""
    clock_field = next((f for f in CLOCK_FIELDS if _parse_clock(state.get(f))), None)
    if clock_field is None:
        return []
    later = (_parse_clock(state[clock_field]) + timedelta(days=400)).isoformat().replace("+00:00", "Z")
    try:
        advanced = manager.advance_state(env, state, later)
    except Exception as exc:
        return [f"Advancing the Judge's final world to {later} raised {type(exc).__name__}: {exc}; "
                "`advance` must handle every value the tools themselves write."]
    client_id, writes, seen = f"{env}-lazy", [], set()
    try:
        for entry in ledger:
            tool, args = entry.get("tool_name"), entry.get("arguments")
            args = json_object(args)
            key = json.dumps([tool, args], sort_keys=True, default=str)
            if not isinstance(tool, str) or not isinstance(args, dict) or key in seen or not is_read_tool(tool.split("_", 1)[-1], effects):
                continue
            seen.add(key)
            manager.close_client(client_id)
            manager.get_or_create_client(client_id, copy.deepcopy(advanced))
            before = manager.get_config(client_id)
            manager.call_tool(client_id, tool, args)
            after = manager.get_config(client_id)
            if next(changes(before, after), None) is not None:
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


def _probe(manager, env: str, cases: Iterable[Tuple[dict, str, dict]], effects: Mapping[str, bool] | frozenset = frozenset()) -> List[str]:
    """Each case is (state, tool, valid args); probe invalid, numeric and UTC-alias values."""
    properties = {
        schema["function"]["name"]: schema["function"]["parameters"].get("properties", {})
        for schema in manager.filter_tools([env])
    }
    client_id = f"{env}-checks"
    policy = manager.authoring_policy(env)
    crashes, broken, partial, accepted, writes, seen = [], [], [], [], [], set()
    outside = [] # Values outside a parameter's enum that were accepted
    nonfinite = []
    unkeyed: Dict[str, str] = {} # Policy collection error -> the call whose write produced it
    invalid_states: Dict[str, str] = {}

    def fresh(state: dict) -> None:
        manager.close_client(client_id)
        manager.get_or_create_client(client_id, copy.deepcopy(state))

    try:
        for state, tool, base in cases:
            if not manager.validate_config(env, state).startswith("Successfully"):
                continue # A snapshot the schema rejects is the Judge's finding, not a probe's
            state_key = hashlib.sha256(json.dumps(state, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            fresh(state)
            before = manager.get_config(client_id)
            baseline = manager.call_tool(client_id, tool, base)
            after = manager.get_config(client_id)
            changed = next(changes(before, after), None) is not None
            short = tool.split("_", 1)[-1]
            read_only = is_read_tool(short, effects)
            baseline_rejected = is_tool_error(baseline)
            if changed and baseline_rejected:
                partial.append(f"{short}({json.dumps(base, ensure_ascii=False)}) was refused but changed {_changed_paths(before, after)}")
            if baseline.startswith("Error calling "):
                # A guessed argument can cause a value error, so only messages that name a code bug are reported
                if _CODE_BUGS.search(baseline):
                    broken.append(f"{tool.split('_', 1)[-1]}({json.dumps(base, ensure_ascii=False)}) raised: {_crash_message(baseline)}")
                continue # Any other crash would be blamed on the probed argument, not the guessed baseline
            if read_only and changed and not baseline_rejected:
                writes.append(f"{short}({json.dumps(base, ensure_ascii=False)}) changed {_changed_paths(before, after)}")
            if changed and not baseline_rejected:
                problem = _state_round_trip_problem(manager, env, after)
                if problem:
                    invalid_states.setdefault(problem, f"{short}({json.dumps(base, ensure_ascii=False)})")
                for error in set(collection_errors(policy, after)) - set(collection_errors(policy, before)):
                    unkeyed.setdefault(error, f"{short}({json.dumps(base, ensure_ascii=False)}): {error}")
            successful_write = changed and not baseline_rejected and not read_only
            for name, spec in properties.get(tool, {}).items():
                # Refused calls and read filters do not establish a numeric-write context.
                numeric_bad = (_nonfinite_values(name, spec, base.get(name))
                               if not baseline_rejected and not read_only else [])
                candidates = [(value, False) for value in [*_invalid_values(name, spec), *_boundary_values(spec)]]
                candidates += [(value, True) for value in numeric_bad]
                # Either native acceptance or atomic refusal is legal; only the existing
                # saved-state and refusal checks apply to this equivalent UTC spelling.
                if successful_write:
                    candidates += [(value, False) for value in _utc_alias_values(name, spec, base.get(name))]
                for bad, nonfinite_probe in candidates:
                    args = {**base, name: bad}
                    key = json.dumps([state_key, tool, args], sort_keys=True)
                    if key in seen:
                        continue
                    seen.add(key)
                    fresh(state)
                    before = manager.get_config(client_id)
                    result = manager.call_tool(client_id, tool, args)
                    after = manager.get_config(client_id)
                    changed = next(changes(before, after), None) is not None
                    rejected = is_tool_error(result)
                    call = _render_call(tool, name, bad, base)
                    if result.startswith("Error calling "):
                        crashes.append(f"{call} raised: {_crash_message(result)}")
                    if changed and rejected:
                        partial.append(f"{call} was refused but changed {_changed_paths(before, after)}")
                    elif bad == IMPOSSIBLE_DATE and changed and IMPOSSIBLE_DATE in json.dumps(after):
                        accepted.append(f"{call} stored the impossible date {IMPOSSIBLE_DATE}")
                    if changed and not rejected:
                        if read_only:
                            writes.append(f"{call} changed {_changed_paths(before, after)}")
                        problem = _state_round_trip_problem(manager, env, after)
                        if problem:
                            invalid_states.setdefault(problem, call)
                    if spec.get("enum") and bad not in spec["enum"] and not baseline_rejected and not rejected:
                        outside.append(call)
                    if nonfinite_probe and not rejected and call not in nonfinite:
                        nonfinite.append(call)
    finally:
        manager.close_client(client_id)

    findings = _state_findings(invalid_states)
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
    if outside:
        findings.append(
            "These calls succeeded with a value outside the parameter's declared values; validate the value and "
            "refuse it: " + "; ".join(outside[:MAX_REPORTED])
        )
    if nonfinite:
        findings.append(
            "These numeric writes accepted a non-finite value; reject NaN and infinity, including overflow "
            "and numeric text, before writing or returning a result: " + "; ".join(nonfinite[:MAX_REPORTED])
        )
    if unkeyed:
        findings.append(
            "These calls stored rows that break the AUTHORING_POLICY collections, so Seed and Advance can never "
            "write a valid world: store each row under its key field's value, or declare the key the tools use: "
            + "; ".join(list(unkeyed.values())[:MAX_REPORTED])
        )
    return findings


def probe_default_world(manager, env: str, effects: Mapping[str, bool] | frozenset = frozenset()) -> List[str]:
    """Probe every tool from the default world with plausible arguments."""
    state = manager.default_world(env)
    cases = []
    for schema in manager.filter_tools([env]):
        parameters = schema["function"]["parameters"]
        base = _default_args(parameters.get("properties", {}), parameters.get("required", []), state)
        cases.append((state, schema["function"]["name"], base))
    return _probe(manager, env, cases, effects)


def default_world_coverage(manager, env: str, effects: Mapping[str, bool] | frozenset = frozenset()) -> set[str]:
    """Return read-only public tools that succeed without mutating the default world."""
    if not hasattr(manager, "default_world") or not hasattr(manager, "filter_tools"):
        return set()
    state = manager.default_world(env)
    covered = set()
    client_id = f"{env}-coverage"
    try:
        for schema in manager.filter_tools([env]):
            tool = schema["function"]["name"]
            if not is_read_tool(tool.split("_", 1)[-1], effects):
                continue
            parameters = schema["function"]["parameters"]
            args = _default_args(parameters.get("properties", {}), parameters.get("required", []), state)
            manager.close_client(client_id)
            manager.get_or_create_client(client_id, copy.deepcopy(state))
            before = manager.get_config(client_id)
            result = manager.call_tool(client_id, tool, args)
            after = manager.get_config(client_id)
            if (not result.startswith("Error calling ") and not is_tool_error(result)
                    and next(changes(before, after), None) is None):
                covered.add(tool)
    except Exception:
        return set()
    finally:
        manager.close_client(client_id)
    return covered


def check_producer_output(env: str, contracts, entry: dict, index: int) -> List[str]:
    """Validate a fresh successful producer call against its wire contract."""
    findings = []
    if entry.get("outcome") != "success":
        return findings
    for contract in contracts:
        if contract["producer"] != env or entry["tool_name"] != f"{env.lower()}_{contract['produce_tool']}":
            continue
        try:
            handoff_payload(contract, entry["result"], event=entry)
        except (TypeError, ValueError) as exc:
            findings.append(
                f"Shared producer {entry['tool_name']} tool_ledger[{index}]: {exc} "
                f"Expected payload_path {contract['payload_path']} and exactly wire keys "
                f"{sorted(contract['payload'])}. Keep local audit detail outside the wire."
            )
    return findings


def probe_judge_calls(
    manager, env: str, default_state: dict, ledger: List[Dict[str, Any]], effects: Mapping[str, bool] | frozenset = frozenset(),
    contracts=(),
) -> List[str]:
    """Check every replayed write; probe a few distinct reached states per tool."""
    client_id = f"{env}-replay"
    cases, probed, refused, final = [], defaultdict(set), [], None
    invalid_states: Dict[str, str] = {}
    producer_findings = {index: check_producer_output(env, contracts, entry, index)
                         for index, entry in enumerate(ledger)}
    try:
        manager.close_client(client_id)
        manager.get_or_create_client(client_id, copy.deepcopy(default_state))
        for index, entry in enumerate(ledger):
            tool, args = entry.get("tool_name"), entry.get("arguments")
            args = json_object(args)
            if not isinstance(args, dict):
                continue
            before = manager.get_config(client_id)
            result = (advance_clock(manager, client_id, env, args) if tool == ADVANCE_TIME
                      else manager.call_tool(client_id, tool, args))
            after = manager.get_config(client_id)
            if contracts and not is_tool_error(result):
                replayed = {**entry, "result": result, "outcome": "success",
                            "before_state_hash": sha256_json(before, strict=True),
                            "after_state_hash": sha256_json(after, strict=True)}
                producer_findings[index] = check_producer_output(env, contracts, replayed, index)
            changed = next(changes(before, after), None) is not None
            problem = _state_round_trip_problem(manager, env, after) if changed else None
            short = tool if tool == ADVANCE_TIME else tool.split("_", 1)[-1]
            if changed and is_tool_error(result):
                refused.append(f"{short}({truncate(json.dumps(args, ensure_ascii=False), 200)}) changed {_changed_paths(before, after)}")
                if problem:
                    break # Refused writes can corrupt the world too; preserve the original offending call.
            elif not is_tool_error(result):
                if problem:
                    invalid_states.setdefault(problem, f"{short}({truncate(json.dumps(args, ensure_ascii=False), 200)})")
                    break # A corrupt world cannot provide trustworthy pre-states for later probes.
                if tool == ADVANCE_TIME:
                    continue
                if not changed and is_read_tool(tool.split('_', 1)[-1], effects):
                    continue
                key = hashlib.sha256(json.dumps([before, args], sort_keys=True, ensure_ascii=False).encode()).digest()
                if key not in probed[tool] and len(probed[tool]) < MAX_TOOL_PROBE_STATES:
                    probed[tool].add(key)
                    cases.append((before, tool, args))
        else:
            snapshot = manager.get_config(client_id)
            if manager.validate_config(env, snapshot).startswith("Successfully"):
                final = snapshot
    finally:
        manager.close_client(client_id)
    findings = [finding for group in producer_findings.values() for finding in group]
    findings += _state_findings(invalid_states) + _probe(manager, env, cases, effects)
    findings += _lazy_reads(manager, env, final, ledger, effects) if final else []
    if refused:
        findings.append(
            "These calls from the Judge's audit were refused or crashed but changed state; a refusal must leave "
            "the complete state unchanged, so validate the whole request before the first write: "
            + "; ".join(refused[:MAX_REPORTED])
        )
    return findings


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


def _defined_names(tree: ast.AST) -> Tuple[set, set, set]:
    """Every name the module binds (all roles), the fields declared in its classes, and the imported names."""
    names, members, imported = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imported.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        if isinstance(node, ast.ClassDef):
            members.update(
                stmt.target.id for stmt in node.body if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
            )
    return names | members | imported, members, imported


def check_attributes(manager, env: str) -> List[str]:
    """An attribute read that no class declares but that misspells one that it does would only crash at run time."""
    try:
        return misspelled_attributes(inspect.getsource(manager._servers[env]["module"]))
    except (OSError, TypeError, SyntaxError):
        return []


def misspelled_attributes(source: str) -> List[str]:
    """Findings for attribute reads absent from the module that misspell a declared field."""
    tree = ast.parse(source)
    known, members, imported = _defined_names(tree)
    lines: Dict[str, List[int]] = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and not node.attr.startswith("_")
                and node.attr not in known and node.attr not in _STDLIB_ATTRS
                and not (isinstance(node.value, ast.Name) and node.value.id in imported)):
            lines.setdefault(node.attr, []).append(node.lineno)
    findings = []
    for attr, where in lines.items():
        close = difflib.get_close_matches(attr, members, n=1, cutoff=0.8)
        if close:
            findings.append(
                f"`.{attr}` is read at line {', '.join(map(str, sorted(set(where))[:5]))} but nothing in the file "
                f"defines it; the closest declared field is `{close[0]}`. Rename every misspelled reference."
            )
    return findings[:MAX_REPORTED]


def public_contract(manager, env: str) -> dict:
    """Tool parameter schemas by name and the state schema, without descriptive text."""
    def strip(value):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if key in {"description", "title", "examples"}:
                    continue
                if key in {"properties", "$defs", "definitions", "patternProperties", "dependentSchemas"} and isinstance(item, dict):
                    result[key] = {name: strip(schema) for name, schema in item.items()}
                elif key in {"default", "const", "enum"}:
                    result[key] = copy.deepcopy(item)
                else:
                    result[key] = strip(item)
            return result
        if isinstance(value, list):
            return [strip(item) for item in value]
        return value
    return {"tools": {tool["function"]["name"]: strip(tool["function"]["parameters"]) for tool in manager.filter_tools([env])},
            "state": [strip(model.model_json_schema()) for model in manager._servers[env]["database_schema"]]}


def contract_drift(frozen: dict, current: dict, *, additive: bool = False, schema_delta=()) -> List[str]:
    """A repair's changes to the public interface, as one finding; ``additive`` allows new tools."""
    if schema_delta:
        from src.gen.patch import apply_delta
        frozen = apply_delta(frozen, schema_delta)
    old, new = frozen["tools"], current["tools"]
    changes = [] if additive else [f"added {name}" for name in sorted(set(new) - set(old))]
    changes += [f"removed {name}" for name in sorted(set(old) - set(new))]
    changes += [f"changed parameters of {name}" for name in sorted(set(old) & set(new)) if old[name] != new[name]]
    if frozen["state"] != current["state"]:
        changes.append("changed the state schema")
    if not changes:
        return []
    scope = "may add tools but keeps every existing tool" if additive else "keeps the public interface"
    return [f"A repair {scope} and the state schema exactly; restore this revision's interface changes: "
            + "; ".join(changes[:MAX_REPORTED])]


def check_receiver_examples(manager, env, contracts):
    """Use the SDK-visible schema to check the incoming examples before spending a Judge round."""
    incoming = [edge for edge in contracts if edge["recipient"] == env]
    if not incoming:
        return []
    schemas = {s["function"]["name"]: s["function"]["parameters"] for s in manager.filter_tools([env])}
    findings = []
    for edge in incoming:
        tool = f"{env.lower()}_{edge['receive_tool']}"
        properties = schemas.get(tool, {}).get("properties", {})
        for field, value in edge["payload"].items():
            if wire_type_conflict(value, properties.get(field)):
                findings.append(f"{tool}.{field}: the public parameter schema rejects the example from "
                                f"{edge['producer']}.{edge['produce_tool']}: {str(value)[:350]}. "
                                "Align the receiving annotation with the shared wire, including nested lists and nulls.")
    return findings


def run_checks(manager, env: str, effects: Mapping[str, bool] | frozenset = frozenset()) -> List[str]:
    """Mechanical checks only; surface budgets belong to Draft, never Code admission."""
    return (
        check_aliases(manager, env) + check_attributes(manager, env) + check_clock(manager, env)
        + probe_default_world(manager, env, effects)
    )
