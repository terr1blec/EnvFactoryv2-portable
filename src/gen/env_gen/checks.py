"""Deterministic checks a generated environment must pass around the Judge's audit.

They cover what a stochastic audit samples unevenly: the runtime clock contract, that no
attribute read misspells a declared field, and that invalid input is refused without a crash or a partial write. Before the Judge, each tool is
probed from the default world; after it, each state-changing call the Judge made is replayed
with one argument made invalid, which reaches branches the default world cannot.
"""

import ast
import copy
import datetime as datetime_module
import difflib
import inspect
import json
import re
from collections import Counter, OrderedDict, defaultdict, deque
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel

from src.tools.world_author import changes, collection_errors
from src.utils.parser import json_object, truncate
from src.utils.tool_result import is_tool_error

CLOCK_FIELDS = ("current_time", "current_date")
UNKNOWN_ID = "zz_unknown_404"
IMPOSSIBLE_DATE = "2025-02-31"
MAX_REPORTED = 8 # Findings per kind; more add tokens without new information

_READ_VERBS = ("get", "list", "search", "find", "lookup", "view", "describe", "query", "preview", "check")
_WRITE_PHRASES = ("check_in", "check_out") # Read verbs that also start a write tool's name
# A sketch that says a read-named tool writes (or that it changes nothing) outranks the name
_DECLARES_WRITE = re.compile(
    r"\b(?:assigns?|assess(?:es)?|persists?|writes?|updates?|materiali[sz]es?|transitions?|stores?|saves?)\b|"
    r"\bsets? [\w.\[\]]+\s*=",
    re.IGNORECASE,
)
_DECLARES_READ = re.compile(
    r"\bno (state |side[- ]?effects?|mutations?|writes?)|state (is )?unchanged|pure(ly)? (a )?read|read-only|"
    r"never (writes|mutates|modifies|updates)|(does|do) not (write|modify|mutate|change|persist|store|update)|"
    r"leaves? (the )?state unchanged",
    re.IGNORECASE,
)
_DATE_WORDS = {"date", "at", "on", "time", "datetime", "timestamp", "utc", "deadline", "until", "since", "day"}
_DATE_HINTS = re.compile(r"\bdate\b|iso[- ]?8601|yyyy-mm-dd|timestamp", re.IGNORECASE)
_TIME_HINTS = re.compile(r"time|_at$|utc|timestamp|hh:mm", re.IGNORECASE)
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


def is_read_tool(short: str, writers: frozenset = frozenset()) -> bool:
    # The cached Plaid lookup uses the endpoint's noun-first name; sync and refresh still write.
    return ((short == "accounts_get" or short.split("_", 1)[0] in _READ_VERBS)
            and not short.startswith(_WRITE_PHRASES) and short not in writers)


def declared_writers(sketch: dict) -> frozenset:
    """Read-named tools whose sketched behavior says they write; the name must not overrule the design."""
    return frozenset(
        tool["name"]
        for tool in sketch.get("tools") or []
        if isinstance(tool, dict) and isinstance(tool.get("name"), str) and isinstance(tool.get("behavior"), str)
        and is_read_tool(tool["name"]) and _DECLARES_WRITE.search(tool["behavior"]) and not _DECLARES_READ.search(tool["behavior"])
    )


def _lazy_reads(manager, env: str, state: dict, ledger: List[Dict[str, Any]], writers: frozenset) -> List[str]:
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
            if not isinstance(tool, str) or not isinstance(args, dict) or key in seen or not is_read_tool(tool.split("_", 1)[-1], writers):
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


def _unrecognized_refusal(result: str) -> bool:
    """A JSON object with a filled error field that the host still cannot tell from a success."""
    if is_tool_error(result):
        return False
    try:
        payload = json.loads(result)
    except (TypeError, ValueError):
        return False
    return isinstance(payload, dict) and any(
        re.match(r"error|exception|fault", str(key), re.IGNORECASE) and value not in (None, "", [], {}, False, 0)
        for key, value in payload.items()
    )


def _probe(manager, env: str, cases: Iterable[Tuple[dict, str, dict]], writers: frozenset = frozenset()) -> List[str]:
    """Each case is (state, tool, valid args); every argument is made invalid once, from that state."""
    properties = {
        schema["function"]["name"]: schema["function"]["parameters"].get("properties", {})
        for schema in manager.filter_tools([env])
    }
    client_id = f"{env}-checks"
    policy = manager.authoring_policy(env)
    crashes, broken, partial, accepted, writes, unrecognized, seen = [], [], [], [], [], {}, set()
    unkeyed: Dict[str, str] = {} # Policy collection error -> the call whose write produced it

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
            if is_read_tool(short, writers) and before != after:
                writes.append(f"{short}({json.dumps(base, ensure_ascii=False)}) changed {_changed_paths(before, after)}")
            if before != after and not is_tool_error(baseline):
                for error in set(collection_errors(policy, after)) - set(collection_errors(policy, before)):
                    unkeyed.setdefault(error, f"{short}({json.dumps(base, ensure_ascii=False)}): {error}")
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
                    if _unrecognized_refusal(result):
                        unrecognized.setdefault(tuple(sorted(json.loads(result))), f"{call} returned {truncate(result, 160)}")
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
    if unkeyed:
        findings.append(
            "These calls stored rows that break the AUTHORING_POLICY collections, so Seed and Advance can never "
            "write a valid world: store each row under its key field's value, or declare the key the tools use: "
            + "; ".join(list(unkeyed.values())[:MAX_REPORTED])
        )
    if unrecognized:
        findings.append(
            "These refusal bodies carry an error field but the host reads them as successes; keep the native "
            "fields and add a top-level `\"success\": false` to every refusal body: "
            + "; ".join(list(unrecognized.values())[:MAX_REPORTED])
        )
    return findings


def probe_default_world(manager, env: str, writers: frozenset = frozenset()) -> List[str]:
    """Probe every tool from the default world with plausible arguments."""
    state = manager.default_world(env)
    cases = []
    for schema in manager.filter_tools([env]):
        parameters = schema["function"]["parameters"]
        base = _default_args(parameters.get("properties", {}), parameters.get("required", []), state)
        cases.append((state, schema["function"]["name"], base))
    return _probe(manager, env, cases, writers)


def probe_judge_calls(
    manager, env: str, default_state: dict, ledger: List[Dict[str, Any]], writers: frozenset = frozenset(),
) -> List[str]:
    """Replay the Judge's calls; probe the first state-changing success of each tool from its own pre-state."""
    client_id = f"{env}-replay"
    cases, probed, refused, final = [], set(), [], None
    try:
        manager.close_client(client_id)
        manager.get_or_create_client(client_id, copy.deepcopy(default_state))
        for entry in ledger:
            tool, args = entry.get("tool_name"), entry.get("arguments")
            args = json_object(args)
            if not isinstance(args, dict):
                continue
            before = manager.get_config(client_id)
            result = manager.call_tool(client_id, tool, args)
            after = manager.get_config(client_id)
            if after != before and is_tool_error(result):
                refused.append(f"{tool.split('_', 1)[-1]}({truncate(json.dumps(args, ensure_ascii=False), 200)}) changed {_changed_paths(before, after)}")
            elif tool not in probed and after != before:
                probed.add(tool)
                cases.append((before, tool, args))
        final = manager.get_config(client_id)
    finally:
        manager.close_client(client_id)
    findings = _probe(manager, env, cases, writers) + (_lazy_reads(manager, env, final, ledger, writers) if final else [])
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
            return {key: strip(item) for key, item in value.items() if key not in {"description", "title", "examples"}}
        if isinstance(value, list):
            return [strip(item) for item in value]
        return value
    return {"tools": {tool["function"]["name"]: strip(tool["function"]["parameters"]) for tool in manager.filter_tools([env])},
            "state": [strip(model.model_json_schema()) for model in manager._servers[env]["database_schema"]]}


def contract_drift(frozen: dict, current: dict, *, additive: bool = False) -> List[str]:
    """A repair's changes to the public interface, as one finding; ``additive`` allows new tools."""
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


def run_checks(manager, env: str, writers: frozenset = frozenset()) -> List[str]:
    """Findings of the pre-Judge checks, as feedback for the CodeAgent."""
    return (
        check_aliases(manager, env) + check_attributes(manager, env) + check_clock(manager, env)
        + probe_default_world(manager, env, writers)
    )
