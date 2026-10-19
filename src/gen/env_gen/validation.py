"""Host-owned compatibility and declarative before/after regression checks."""
from __future__ import annotations

import ast
from copy import deepcopy
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.gen.env_gen.evidence import reach, tool_methods
from src.gen.env_gen.checks import contract_drift, declared_writers, is_read_tool, public_contract, run_checks
from src.gen.query_gen.execute import replay_public_calls, unopenable_world
from src.tools.tool_manager import AUTHOR_ENV, ToolManager
from src.tools.world_author import read as read_pointer, resolve_pointer, validate_authoring_compatibility
from src.utils.query_sample import load_query_sample
from src.utils.tool_result import is_tool_error

MAX_RESOLVED = 200 # Distinct resolver calls per decomposed call; never silently truncate required recovery


def _behavior_tree(source: bytes) -> str:
    """Executable structure, including imports and annotations, without docstrings."""
    tree = ast.parse(source.decode("utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                value = node.body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    node.body.pop(0)
    return ast.dump(tree, include_attributes=False)


def _name(node) -> str | None:
    """A definition's name; bare string statements such as docstrings are not behavior."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
        return None
    return ast.unparse(getattr(node, "targets", [getattr(node, "target", node)])[0])


def _definitions(source: bytes) -> dict[str, str]:
    """Existing bindings and class headers; repeated bindings must not hide earlier changes."""
    out = {}

    def record(node, prefix=""):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or (alias.name.split(".")[0] if isinstance(node, ast.Import) else alias.name)
                single = deepcopy(node)
                single.names = [alias]
                out.setdefault(prefix + name, []).append(_behavior_tree(ast.unparse(single).encode()))
            return
        if (name := _name(node)) is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            names = {child.id for target in targets for child in ast.walk(target)
                     if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store)}
            for binding in sorted(names or {name}):
                out.setdefault(prefix + binding, []).append(_behavior_tree(ast.unparse(node).encode()))

    for node in ast.parse(source.decode("utf-8")).body:
        if isinstance(node, ast.ClassDef):
            header = deepcopy(node)
            header.body = [ast.Pass()]
            record(header)
            for item in node.body:
                record(item, f"{node.name}.")
        else:
            record(node)
    return {name: "\n".join(parts) for name, parts in out.items()}


def changed_definitions(baseline: bytes, candidate: bytes) -> list[str]:
    """Pre-existing definitions whose behavior the candidate changed; new definitions are not listed."""
    before, after = _definitions(baseline), _definitions(candidate)
    return sorted(name for name, body in before.items() if after.get(name, body) != body or name not in after)


def repair_scope(env: str, baseline: bytes, regression: dict) -> set[str]:
    """Exact declared defect bindings and optional new private helpers; paired witnesses validate behavior."""
    scope = regression.get("scope")
    if (not isinstance(scope, list) or not scope
            or not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?", name)
                       for name in scope) or len(scope) != len(set(scope))):
        raise ValueError("Repair regression.scope must list distinct definitions, e.g. ['AIRPORTS'] or ['Desk.tool']")
    definitions = _definitions(baseline)
    existing = set(scope) & definitions.keys()
    if not existing:
        raise ValueError("Repair scope must name an existing definition with the defect")
    if unsupported := sorted(name for name in set(scope) - definitions.keys() if not name.rsplit(".", 1)[-1].startswith("_")):
        raise ValueError(f"New repair definitions must be private helpers: {', '.join(unsupported)}")
    return set(scope)


def revision_scope(env: str, baseline: bytes, decision) -> set | None:
    """Existing definitions an extend or decompose may change: dead methods, plus what only the decomposed tool reaches."""
    if decision.action == "repair":
        return repair_scope(env, baseline, decision.regression)
    if decision.action not in ("extend", "decompose"):
        return None
    tree, tools, methods = tool_methods(env, baseline.decode("utf-8"))
    # Tools, dunders and other decorated methods are entry points; a method none of them reaches has no behavior
    entries = [name for name, node in methods.items() if name.startswith("__") or node.decorator_list]
    # Dispatch by name (getattr, string literals) hides callees from reach, so it makes nothing dead
    named = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    dynamic = any(isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
                  and getattr(node.args[0], "id", "") == "self" and not isinstance(node.args[1], ast.Constant)
                  for node in ast.walk(tree))
    dead = set() if dynamic else set(methods) - set(reach(tree, methods, entries)) - named
    if decision.action == "extend":
        return dead
    targets = set(decision.decompose["tools"])
    reached = {name: set(reach(tree, methods, [method])) for name, method in tools.items()}
    # A helper other tools also reach changes their results too (evo439 AirCargo changed create_shipment)
    shared = set().union(*(names for tool, names in reached.items() if tool not in targets))
    return dead | set().union(*(reached[tool] for tool in targets if tool in reached)) - shared


def out_of_scope(baseline: bytes, candidate: bytes, scope: set, *, exact: bool = False) -> list[str]:
    """Repair scopes name exact changed/added bindings; additive scopes retain their method-name convention."""
    changed = changed_definitions(baseline, candidate)
    if exact:
        added = _definitions(candidate).keys() - _definitions(baseline).keys()
        return sorted((set(changed) | added) - scope)
    return [name for name in changed if name not in scope and name.rsplit(".", 1)[-1] not in scope]


def _manager(folder: Path, target: str, target_path: Path, staging: Path, label: str) -> ToolManager:
    lifecycle = folder / "lifecycle.json"
    metadata = lifecycle if lifecycle.is_file() else folder / "run.json"
    if not metadata.is_file():
        raise ValueError("The batch has neither lifecycle.json nor run.json environment bindings")
    registry = json.loads(metadata.read_text()).get("environment_bindings", {})
    if target not in registry:
        raise ValueError(f"No frozen binding for {target}")
    bindings = {}
    for name, info in registry.items():
        path = (folder / info["path"]).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():
            raise ValueError(f"Missing or invalid frozen binding for {name}")
        bindings[name] = {**info, "path": str(target_path if name == target else path)}
    path = staging / f"{label}_registry.json"
    path.write_text(json.dumps({"environment_bindings": bindings}))
    manager = ToolManager(str(path), builtin_config_path="")
    if set(manager._servers) != set(bindings):
        raise ValueError("Not all frozen environments loaded")
    return manager


def baseline_findings(folder: Path, env: str, baseline: bytes, sketch: dict, staging: Path) -> list[str]:
    """Findings the published source already has; a repair is not asked to fix them."""
    path = staging / "baseline_checks.py"
    path.write_bytes(baseline)
    manager = _manager(folder, env, path, staging, "baseline_checks")
    try:
        return run_checks(manager, env, declared_writers(sketch))
    finally:
        manager.shutdown()


def regression_opening(manager: ToolManager, regression: dict) -> dict:
    """The witness's opening world: omitted environments use their default world; every state must be valid."""
    initial = regression.get("initial_state", {})
    if not isinstance(initial, dict) or set(initial) - set(manager._servers):
        raise ValueError("Regression initial_state has unknown environments")
    opening = {
        name: manager.canonicalize_config(name, deepcopy(initial[name] if name in initial else manager.default_world(name)))
        for name in manager._servers
    }
    for name, state in opening.items():
        try:
            manager.validate_state(name, deepcopy(state))
        except Exception as exc:
            raise ValueError(f"baseline regression opening is invalid for {name}: {exc}") from exc
    return opening


def witness_problem(folder: Path, env: str, baseline: bytes, regression: dict, action: str) -> str:
    """Feedback when the witness cannot hold on the published source, or "" (checked before any revision)."""
    if action == "repair":
        try:
            repair_scope(env, baseline, regression)
        except ValueError as exc:
            return str(exc)
    with TemporaryDirectory(prefix="toolagent-witness-") as temporary:
        staging = Path(temporary)
        path = staging / "baseline.py"
        path.write_bytes(baseline)
        manager = _manager(folder, env, path, staging, "witness")
        try:
            try:
                opening = regression_opening(manager, regression)
            except Exception as exc:
                return (f"The regression initial_state is not a valid state of the published environment: "
                        f"{type(exc).__name__}: {exc}. Return the decision with a schema-valid initial_state, "
                        "or {} to use the default worlds.")
            # Extend witnesses call tools the baseline lacks; a repair witness runs here already
            if action != "repair":
                return ""
            try:
                result = _witness(manager, regression, opening)
            except Exception as exc:
                return f"The regression witness cannot run on the published environment: {type(exc).__name__}: {exc}"
            if not result["passed"]:
                return ""
            observed = json.dumps([{"assertion": item, "observed": value} for item, value
                                   in zip(regression["assertions"], result["observed"])],
                                  ensure_ascii=False, default=str)[:6000]
            return (f"The repair witness must fail on the published environment, but it passes: {observed}. "
                    "Assert the corrected behavior the published environment lacks, or choose another action.")
        finally:
            manager.shutdown()


def _witness(manager: ToolManager, regression: dict, initial_state: dict) -> dict:
    calls, assertions = regression.get("calls"), regression.get("assertions")
    if not isinstance(calls, list) or not 1 <= len(calls) <= 20:
        raise ValueError("Regression needs 1..20 public calls")
    if not isinstance(assertions, list) or not 1 <= len(assertions) <= 20:
        raise ValueError("Regression needs 1..20 intended assertions")
    state = deepcopy(initial_state)
    clients, results, opened = {}, [], {}
    try:
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("arguments"), dict):
                raise ValueError("Regression call needs a tool and object arguments")
            name = call.get("tool")
            env = manager.resolve_server(name)
            if env == AUTHOR_ENV:
                raise ValueError("Regression may not use Author tools")
            if env not in clients:
                client = f"{env}-evo-{uuid4().hex}"
                manager.get_or_create_client(client, state[env])
                clients[env] = client
                # Constructors may fill empty collections; validate_candidate compares both sides' worlds
                opened[env] = manager.get_config(client)
            raw = manager.call_tool(clients[env], name, deepcopy(call["arguments"]))
            try:
                results.append(json.loads(raw))
            except (TypeError, ValueError):
                results.append(raw)
    finally:
        for env, client in clients.items():
            state[env] = manager.close_client(client)
    world_error = unopenable_world(manager, state, state)
    if not world_error:
        for env in sorted(state):
            try:
                manager.validate_state(env, state[env])
            except Exception as exc:
                world_error = f"{env}: {type(exc).__name__}: {exc}"
                break
    passed, observed = [], []
    for item in assertions:
        if not isinstance(item, dict) or "equals" not in item:
            raise ValueError("Regression assertion needs equals")
        if item.get("target") == "state":
            value = state
        elif item.get("target") == "result":
            index = item.get("call")
            if type(index) is not int or not 0 <= index < len(results):
                raise ValueError("Regression assertion has invalid call index")
            value = results[index]
        else:
            raise ValueError("Regression assertion target must be result or state")
        pointer = item.get("path", "")
        if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
            raise ValueError("Regression assertion requires a JSON pointer")
        try:
            actual = resolve_pointer(value, pointer) if pointer else value
        except (KeyError, IndexError, TypeError, ValueError):
            # An absent key is what "equals": null means for results such as {"error": null}
            passed.append(item["equals"] is None)
            observed.append("<absent>")
        else:
            # JSON bool is not the number 1.
            passed.append(json.dumps(actual, sort_keys=True) == json.dumps(item["equals"], sort_keys=True))
            observed.append(actual)
    result = {"passed": all(passed) and not world_error, "assertions": passed, "observed": observed,
              "results": results, "opened": opened}
    if world_error:
        result["world_error"] = world_error
    return result


def _decode(result):
    try:
        return json.loads(result)
    except (TypeError, ValueError):
        return result


def _values(value) -> set:
    """Nonempty scalar leaves for bypass probes and known arguments; never a recovery proof."""
    if isinstance(value, dict):
        return set().union(*(_values(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_values(item) for item in value))
    return set() if value is None or isinstance(value, bool) or value == "" else {json.dumps(value)}


def _id_named(key: str) -> bool:
    """shipment_id, cargo_line_ids, id, shipmentId; not paid or valid."""
    return key.lower() in ("id", "ids") or key.lower().endswith(("_id", "_ids")) or key.endswith(("Id", "Ids"))


def _distinctive(item: str) -> bool:
    """Values unlikely to coincide across records: free text, codes, amounts; not enums, flags or dates."""
    value = json.loads(item)
    if isinstance(value, str):
        if re.match(r"\d{4}-\d{2}-\d{2}", value):
            return False
        return len(value) >= 12 or (len(value) >= 4 and any(not char.isalpha() for char in value))
    return isinstance(value, float) and not value.is_integer() or abs(value) >= 100


def _anchored(result, anchors: set, lost: set) -> bool:
    """A record that names the decomposed call's subject and still carries a value the decomposition hid."""
    if isinstance(result, list):
        return any(_anchored(item, anchors, lost) for item in result)
    if not isinstance(result, dict):
        return False
    own = {json.dumps(item) for item in result.values() if isinstance(item, (str, int, float)) and not isinstance(item, bool)}
    if own & anchors and _values(result) & lost:
        return True
    return any(_anchored(item, anchors, lost) for item in result.values())


def _read(manager: ToolManager, env: str, state: dict, name: str, arguments: dict):
    client = f"{env}-split-{uuid4().hex}"
    manager.get_or_create_client(client, deepcopy(state[env]))
    try:
        opening = deepcopy(manager.get_config(client))
        result = manager.call_tool(client, name, deepcopy(arguments))
    finally:
        final = manager.close_client(client)
    if json.dumps(opening, sort_keys=True) != json.dumps(final, sort_keys=True):
        raise ValueError(f"Decomposition read {name}({json.dumps(arguments)}) changes state")
    return result


def _recover(manager: ToolManager, env: str, state: dict, name: str, arguments: dict,
             old, new, projection: dict, resolver: str, resolver_id: str, required: list, properties: dict):
    """Reconstruct the exact old result, row by row, using only the declared related-record projection."""
    restored = deepcopy(new)
    pointer = projection["records"]
    try:
        expected, rows = read_pointer(old, pointer), read_pointer(restored, pointer)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        # Usually the edit removed the container instead of replacing fields inside it with the id
        raise ValueError(f"{name} records pointer {json.dumps(pointer)} must name a container both the original and the "
                         f"edited result keep, whose objects gain the id field: missing {exc}") from exc
    if isinstance(expected, dict) and isinstance(rows, dict):
        expected, rows = [expected], [rows]
    if (not isinstance(expected, list) or not isinstance(rows, list) or len(expected) != len(rows)
            or not all(isinstance(row, dict) for row in [*expected, *rows])):
        raise ValueError(f"{name} changes the projected record collection or its multiplicity")
    missing = [param for param in required if param not in arguments] or [
        param for param in properties if param not in arguments and _id_named(param)]
    if len(missing) != 1 or set(required) - set(arguments) - set(missing):
        raise ValueError(f"{resolver} must take an id that {name} now returns, plus only arguments {name} already takes")
    listed = properties[missing[0]].get("type") == "array"
    resolved, known = {}, _values(arguments)
    for original, row in zip(expected, rows):
        if any(field in row for field in projection["fields"]):
            raise ValueError(f"{name} still returns projected fields; nothing moved behind the resolver")
        identity = row.get(projection["id"])
        identities = identity if isinstance(identity, list) else [identity]
        if (not all(type(item) is int or isinstance(item, str) and item for item in identities)
                or any(json.dumps(item) in known for item in identities)):
            raise ValueError(f"{resolver} must take an id that {name} now returns, distinct from its existing arguments")
        records = []
        for item in identities:
            key = json.dumps(item)
            if key not in resolved:
                if len(resolved) >= MAX_RESOLVED:
                    raise ValueError(f"{name} needs more than {MAX_RESOLVED} resolver calls; recovery is incomplete")
                raw = _read(manager, env, state, resolver,
                            {**{param: arguments[param] for param in required if param in arguments},
                             missing[0]: [item] if listed else item})
                if is_tool_error(raw):
                    raise ValueError(f"{resolver} does not reach the record {key} returned by {name}")
                result = _decode(raw)
                try:
                    identity_value = read_pointer(result, resolver_id)
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise ValueError(f"{resolver} result has no resolver_id {json.dumps(resolver_id)} for {key}") from exc
                if json.dumps(identity_value) != key:
                    raise ValueError(f"{resolver} returned the wrong record identity for {key}")
                resolved[key] = result
            records.append(resolved[key])
        for field, pointer in projection["fields"].items():
            if field not in original:
                raise ValueError(f"{name} projection names an absent original field: {field}")
            try:
                values = [read_pointer(record, pointer) for record in records]
                value = values if isinstance(identity, list) else values[0]
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ValueError(f"{resolver} does not reach {field}={json.dumps(original[field])} for {name}") from exc
            if json.dumps(value, sort_keys=True) != json.dumps(original[field], sort_keys=True):
                raise ValueError(f"{resolver} does not reach {field}={json.dumps(original[field])} for {name}; "
                                 "wrong field, type or record")
            row[field] = deepcopy(value)
        if projection["id"] not in original:
            del row[projection["id"]]
    if json.dumps(restored, sort_keys=True) != json.dumps(old, sort_keys=True):
        raise ValueError(f"{name} followed by {resolver} does not reach the same fields and records: "
                         "reconstruction differs in values, types, identity, order or multiplicity")
    return bool(resolved)


def _reference_runs(folder: Path):
    """(opening, final state, trajectory) of every valid saved reference in the batch."""
    if not (folder / "lifecycle.json").is_file():
        return []
    runs = []
    for scenario in load_query_sample(folder)["scenarios"]:
        for turn in scenario["turns"]:
            task = turn.get("best_task") or {}
            reference = task.get("reference") or {}
            if task.get("validity_status") == "valid" and reference.get("trajectory"):
                runs.append((turn["init_state"], reference["final_state"], reference["trajectory"]))
    return runs


def _reference_calls(trajectory: list) -> list[tuple[str, dict]]:
    """Distinct (tool, arguments) the reference called, in order."""
    calls = {}
    for step in trajectory:
        for call in (step.get("tools") or []) if step.get("role") == "assistant" else []:
            arguments = call.get("arguments")
            arguments = _decode(arguments) if isinstance(arguments, str) else arguments
            if isinstance(arguments, dict):
                calls.setdefault(json.dumps([call.get("name"), arguments], sort_keys=True), (call.get("name"), arguments))
    return list(calls.values())


def decompose_problem(folder: Path, env: str, baseline: bytes, spec: dict) -> str:
    """Feedback when the decomposition cannot apply to the published source and this batch, or "" (before revision)."""
    try:
        return _decompose_problem(folder, env, baseline, spec)
    except Exception as exc: # A batch that cannot be checked rejects the decision instead of failing evolution
        return f"The decomposition cannot be checked on this batch: {type(exc).__name__}: {exc}"


def _decompose_problem(folder: Path, env: str, baseline: bytes, spec: dict) -> str:
    with TemporaryDirectory(prefix="toolagent-decompose-") as temporary:
        staging = Path(temporary)
        path = staging / "baseline.py"
        path.write_bytes(baseline)
        manager = _manager(folder, env, path, staging, "decompose")
        try:
            tools = public_contract(manager, env)["tools"]
        finally:
            manager.shutdown()
    reads = sorted(name for name in tools if is_read_tool(name.split("_", 1)[-1]))
    if not set(spec["tools"]) <= set(reads):
        return f"Decompose tools must be existing read tools of {env}: {reads}"
    if spec["resolver"] in tools and spec["resolver"] not in reads:
        return f"The resolver must be a read tool; {spec['resolver']} writes"
    called = sorted({name for _opening, _final, trajectory in _reference_runs(folder)
                     for name, _arguments in _reference_calls(trajectory) if name in reads})
    if not set(spec["tools"]) & set(called):
        return (f"No saved reference in this batch calls {spec['tools']}, so nothing shows what they hand over. "
                f"The references call these read tools of {env}: {called}")
    return ""


def decomposition(before: ToolManager, after: ToolManager, env: str, folder: Path, spec: dict, writers: frozenset) -> dict:
    """Re-run the references' calls to the decomposed tools on their opening and final worlds, before and after.

    Reconstruct each old result under explicit record/field projections, preserving every other field.
    Alternate reads are also probed for distinctive-value bypasses; this is separate from recovery.
    """
    targets, resolver = set(spec["tools"]), spec["resolver"]
    tools = public_contract(after, env)["tools"]
    if resolver not in tools or not is_read_tool(resolver.split("_", 1)[-1], writers):
        raise ValueError(f"The resolver {resolver} must be a read tool of the candidate")
    required = tools[resolver].get("required") or []
    properties = tools[resolver].get("properties") or {}
    # Reads a solver could use instead: any without required arguments, or keyed like the decomposed call
    free = [name for name in tools if name not in targets | {resolver} and is_read_tool(name.split("_", 1)[-1], writers)]
    report, checked = {"calls": 0, "lost": 0}, set()
    for opening, final, trajectory in _reference_runs(folder):
        calls = _reference_calls(trajectory)
        if env not in opening:
            continue
        # A listed shortcut may not occur in the trace. Probe it with the saved target arguments or
        # no arguments, just as bypass checks do, instead of silently exempting it from reconstruction.
        probes = {json.dumps([name, args], sort_keys=True): (name, args) for name, args in calls if name in targets}
        for name in sorted(targets):
            params = tools[name].get("required") or []
            for args in [args for _tool, args in calls] + [{}]:
                if set(params) <= set(args):
                    values = {param: args[param] for param in params}
                    probes.setdefault(json.dumps([name, values], sort_keys=True), (name, values))
        for state in (opening, final):
            for name, arguments in probes.values():
                shown, now = _read(before, env, state, name, arguments), _read(after, env, state, name, arguments)
                if is_tool_error(shown):
                    continue
                if is_tool_error(now):
                    raise ValueError(f"{name}({json.dumps(arguments)}) succeeds before and fails after")
                old, new = _decode(shown), _decode(now)
                lost = _values(old) - _values(new)
                report["calls"] += 1
                if not _recover(after, env, state, name, arguments, old, new, spec["tools"][name], resolver,
                                spec["resolver_id"], required, properties):
                    continue
                checked.add(name)
                report["lost"] += 1
                # The call's subject is its id-like arguments; filters such as status="open" name no record
                anchors = {json.dumps(value) for key, value in arguments.items()
                           if isinstance(value, str) and any(char.isdigit() for char in value)
                           or isinstance(value, int) and not isinstance(value, bool) and _id_named(key)}
                hidden = {item for item in lost if _distinctive(item)}
                others = [(other, args) for other, args in calls if other in free]
                others += [(other, {}) for other in free if not tools[other].get("required")]
                others += [(other, {param: arguments[param] for param in tools[other]["required"]}) for other in free
                           if tools[other].get("required") and set(tools[other]["required"]) <= set(arguments)]
                for other, args in others:
                    result = _decode(_read(after, env, state, other, args))
                    keyed = bool({json.dumps(value) for value in args.values()} & anchors)
                    if hidden and ((keyed and _values(result) & hidden) or _anchored(result, anchors, hidden)):
                        raise ValueError(f"{other}({json.dumps(args)}) still returns {sorted(_values(result) & hidden)[:3]} "
                                         f"for the subject of {name}; a solver skips the new hop. Decompose it too "
                                         "or leave the environment unchanged")
    if targets - checked:
        raise ValueError(f"No demonstrated saved-world decomposition for tools: {sorted(targets - checked)}")
    return report


def validate_candidate(folder: Path, env: str, baseline: bytes, candidate, decision, staging: Path,
                       accepted: list[str]) -> dict:
    """A required incomplete check is a rejection, never an empty pass; ``accepted`` are baseline findings."""
    report = {"passed": False, "checks": {}, "reference_replays": 0, "baseline_findings": list(accepted)}
    managers = []
    try:
        if not candidate.admission.get("admitted"):
            admission = candidate.admission
            raise ValueError(f"EnvGen did not admit the candidate ({admission.get('outcome')}): "
                             f"{admission.get('reason') or '; '.join(admission.get('check_findings') or [])}")
        if candidate.env_name != env or candidate.source == baseline:
            raise ValueError("Candidate has the wrong name or unchanged source")
        ast.parse(candidate.source.decode("utf-8"))
        if decision.action == "clarify" and _behavior_tree(baseline) != _behavior_tree(candidate.source):
            raise ValueError("Clarify may change docstrings only; imports, annotations and executable code must stay unchanged")
        before_path, after_path = staging / "baseline.py", staging / "candidate.py"
        before_path.write_bytes(baseline)
        after_path.write_bytes(candidate.source)
        before = _manager(folder, env, before_path, staging, "baseline")
        managers.append(before)
        after = _manager(folder, env, after_path, staging, "candidate")
        managers.append(after)
        old, new = public_contract(before, env), public_contract(after, env)
        if drift := contract_drift(old, new, additive=decision.action in ("extend", "decompose")):
            raise ValueError(drift[0])
        added = sorted(set(new["tools"]) - set(old["tools"]))
        if decision.action == "extend" and not added:
            raise ValueError("Extension must add at least one tool")
        writers = declared_writers(candidate.sketch)
        # A decomposed tool is an existing read tool whose result changes; only its resolver may be added
        targets = set(decision.decompose["tools"]) if decision.action == "decompose" else set()
        if targets and (not targets <= set(old["tools"]) or not all(
                is_read_tool(name.split("_", 1)[-1], writers) for name in [*targets, *added])):
            raise ValueError("Decompose changes existing read tools and may add read tools only")
        if before.authoring_policy(env) != after.authoring_policy(env):
            raise ValueError("Repair changes state authoring permissions")
        if (scope := revision_scope(env, baseline, decision)) is not None and (
                outside := out_of_scope(baseline, candidate.source, scope, exact=decision.action == "repair")):
            if decision.action == "repair":
                raise ValueError(f"Repair changed definitions outside regression.scope: {', '.join(outside[:5])}")
            raise ValueError(f"{decision.action} changed existing behavior it may not touch: {', '.join(outside[:5])}")
        if decision.action == "repair":
            candidate_definitions = _definitions(candidate.source)
            added_definitions = sorted(candidate_definitions.keys() - _definitions(baseline).keys())
            if missing := sorted(scope - candidate_definitions.keys()):
                raise ValueError(f"Repair scope names missing candidate definitions: {', '.join(missing[:5])}")
            report["repair_scope"] = sorted(scope)
            report["changed_definitions"] = sorted(set(changed_definitions(baseline, candidate.source)) | set(added_definitions))
        report["checks"]["interface"] = "passed"
        validate_authoring_compatibility(after, env)
        # Only findings the baseline did not already have block the edit.
        if new := [item for item in run_checks(after, env, writers) if item not in accepted]:
            raise ValueError("; ".join(new))
        report["checks"]["runtime"] = "passed"
        if decision.action == "decompose":
            report["decomposition"] = decomposition(before, after, env, folder, decision.decompose, writers)
            report["checks"]["regression"] = "passed"
        elif decision.action in ("repair", "extend"):
            # Fill omitted states and schema defaults once, using the frozen baseline.
            # Candidate defaults must not turn an unchanged defect into a passing witness.
            opening = regression_opening(before, decision.regression)
            for name, state in opening.items():
                try:
                    after.validate_state(name, deepcopy(state))
                except Exception as exc:
                    raise ValueError(f"candidate regression opening is invalid for {name}: {exc}") from exc
            before_result = _witness(before, decision.regression, opening)
            after_result = _witness(after, decision.regression, opening)
            if after_result.pop("opened") != before_result.pop("opened"):
                raise ValueError("Candidate constructor changes the regression opening")
            report["regression"] = {"baseline": before_result, "candidate": after_result}
            if before_result["passed"] or not after_result["passed"]:
                raise ValueError(f"{decision.action.capitalize()} witness must fail before and pass after")
            report["checks"]["regression"] = "passed"
        if (folder / "lifecycle.json").is_file():
            sample = load_query_sample(folder)
            metadata = json.loads((folder / "run.json").read_text()) if (folder / "run.json").is_file() else {}
            fuse_limit = metadata.get("configs", {}).get("QueryGenConfig", {}).get("max_repeated_results", 3)
            if type(fuse_limit) is not int or fuse_limit < 1:
                raise ValueError("Saved reference has an invalid replay fuse limit")
            for scenario in sample["scenarios"]:
                for turn in scenario["turns"]:
                    task = turn.get("best_task") or {}
                    reference = task.get("reference") or {}
                    if task.get("validity_status") != "valid" or not reference.get("trajectory"):
                        continue
                    initial = turn["init_state"]
                    error = replay_public_calls(after, initial, list(initial), f"evo-{uuid4().hex}",
                                                reference["trajectory"], reference["final_state"], fuse_limit,
                                                ignore_results=targets)
                    if error:
                        raise ValueError(f"Saved reference changed: {error}")
                    report["reference_replays"] += 1
        report["checks"]["references"] = "passed" if report["reference_replays"] else "skipped"
        report["passed"] = True
    except Exception as exc:
        report["reason"] = f"{type(exc).__name__}: {exc}"
    finally:
        for manager in managers:
            manager.shutdown()
    return report
