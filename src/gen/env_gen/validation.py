"""Host-owned compatibility and declarative before/after regression checks."""
from __future__ import annotations

import ast
from collections.abc import Mapping
from copy import deepcopy
import difflib
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.gen.env_gen.evidence import reach, tool_methods
from src.gen.env_gen.checks import contract_drift, declared_effects, is_read_tool, public_contract, run_checks
from src.gen.patch import at, resolve_arguments, same_json
from src.gen.query_gen.execute import _decode_tool_result, replay_public_calls, unopenable_world
from src.tools.world_author import WorldAuthor
from src.tools.tool_manager import AUTHOR_ENV, ToolManager, _snapshot_sources
from src.tools.tool_parser import DeepSeek_V4ToolParser
from src.tools.world_author import parts, read as read_pointer, resolve_pointer, validate_authoring_compatibility
from src.utils.query_sample import load_query_sample
from src.utils.tool_result import is_tool_error

MAX_RESOLVED = 200 # Distinct resolver calls per decomposed call; never silently truncate required recovery


def reusable_tool_names(env: str, baseline: str, candidate: str) -> set[str]:
    """Conservative L1 reuse candidates; the Judge still reviews indirect business effects.

    Changes outside ordinary tool-class methods (models, defaults, module helpers,
    imports or class attributes) invalidate all coverage. Method/helper changes
    invalidate every public tool that reaches them. Dynamic dispatch fails closed.
    """
    try:
        versions = []
        for source in (baseline, candidate):
            tree, tools, methods = tool_methods(env, source)
            owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                         and any(method in node.body for method in methods.values()))
            definitions = [node for node in owner.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if len(definitions) != len(methods):
                return set() # A property setter or repeated definition can hide an earlier body.
            if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                   and node.func.id in {"getattr", "setattr", "delattr", "vars", "eval", "exec"}
                   for node in ast.walk(tree)):
                return set()
            if any(isinstance(node, ast.Attribute) and (
                    node.attr in {"__dict__", "__getattribute__", "__getattr__"}
                    or node.attr in methods and (not isinstance(node.value, ast.Name)
                                                or node.value.id != "self" or not isinstance(node.ctx, ast.Load)))
                   for node in ast.walk(tree)):
                return set() # Only ordinary self references have an established method/helper graph.
            bodies = {name: ast.dump(node, include_attributes=False) for name, node in methods.items()}
            dependencies = {name: set(reach(tree, methods, [method])) for name, method in tools.items()}
            # Keep construction, magic methods, class attributes and all other module code.
            owner.body = [node for node in owner.body if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                          or node.name.startswith("__")]
            versions.append((ast.dump(tree, include_attributes=False), tools, bodies, dependencies))
        before, after = versions
        if before[0] != after[0]:
            return set()
        return {name for name in before[1].keys() & after[1].keys()
                if before[3][name] == after[3][name]
                and all(before[2].get(method) == after[2].get(method) for method in before[3][name])}
    except (SyntaxError, StopIteration, ValueError, KeyError):
        return set()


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


def validate_scope_bindings(scope, bindings):
    """Do not mistake an existing module binding for a new class helper."""
    existing = set(bindings)
    for name in scope:
        bare = name.rsplit(".", 1)[-1]
        if name not in existing and "." in name and bare in existing:
            raise ValueError(f"Repair scope must use the existing module-level binding {bare!r}, not {name!r}")


def repair_scope(env: str, baseline: bytes, regression: dict) -> set[str]:
    """Exact declared defect bindings and optional new private helpers; paired witnesses validate behavior."""
    scope = regression.get("scope")
    if (not isinstance(scope, list) or not scope
            or not all(isinstance(name, str) and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?", name)
                       for name in scope) or len(scope) != len(set(scope))):
        raise ValueError("Repair regression.scope must list distinct definitions, e.g. ['AIRPORTS'] or ['Desk.tool']")
    definitions = _definitions(baseline)
    validate_scope_bindings(scope, definitions)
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
    # Module lifecycle hooks also call private methods; those methods are not dead or owned by one read tool.
    owner = next((node.name for node in tree.body if isinstance(node, ast.ClassDef)
                  and any(method in node.body for method in methods.values())), "")
    entries = [name for name, node in methods.items() if name.startswith("__") or node.decorator_list]
    hooks = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    hook_reached = set(reach(tree, methods, hooks, owner))
    # Dispatch by name (getattr, string literals) hides callees from reach, so it makes nothing dead
    named = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    dynamic = any(isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
                  and getattr(node.args[0], "id", "") == "self" and not isinstance(node.args[1], ast.Constant)
                  for node in ast.walk(tree))
    dead = set() if dynamic else set(methods) - set(reach(tree, methods, entries, owner)) - hook_reached - named
    if decision.action == "extend":
        return dead
    targets = set(decision.decompose["tools"])
    reached = {name: set(reach(tree, methods, [method])) for name, method in tools.items()}
    # A helper other tools also reach changes their results too (evo439 AirCargo changed create_shipment)
    shared = hook_reached | set().union(*(names for tool, names in reached.items() if tool not in targets))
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
        bindings[name] = {**info, "path": str(path)}
    # Authenticate the originals before an intentional revision substitutes its own source.
    _snapshot_sources(bindings, require_hash=False)
    bindings[target] = {**bindings[target], "path": str(target_path.resolve()),
                        "sha256": hashlib.sha256(target_path.read_bytes()).hexdigest()}
    path = staging / f"{label}_registry.json"
    path.write_text(json.dumps({"environment_bindings": bindings}))
    manager = ToolManager(str(path), builtin_config_path="")
    if set(manager._servers) != set(bindings):
        manager.shutdown()
        raise ValueError("Not all frozen environments loaded")
    return manager


def baseline_findings(folder: Path, env: str, baseline: bytes, sketch: dict, staging: Path) -> list[str]:
    """Findings the published source already has; a repair is not asked to fix them."""
    path = staging / "baseline_checks.py"
    path.write_bytes(baseline)
    manager = _manager(folder, env, path, staging, "baseline_checks")
    try:
        return run_checks(manager, env, declared_effects(sketch))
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


def witness_spec(regression: dict, *, members=None, new_plan=False):
    """Check the declarative shape even when an extension's new calls cannot run yet."""
    calls, assertions = regression.get("calls"), regression.get("assertions")
    if not isinstance(calls, list) or not 1 <= len(calls) <= 20:
        raise ValueError("Regression needs 1..20 public calls")
    if not isinstance(assertions, list) or not 1 <= len(assertions) <= 20:
        raise ValueError("Regression needs 1..20 intended assertions")
    for call in calls:
        if (not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not call["tool"]
                or not isinstance(call.get("arguments"), dict)):
            raise ValueError("Regression call needs a tool and object arguments")
        if call["tool"] == "author_apply_changes":
            env = regression.get("authoring_member")
            edits = call["arguments"].get("edits")
            if (not isinstance(env, str) or (members is not None and env not in members)
                    or call.get("mode") not in ("seed", "advance") or set(call["arguments"]) != {"edits"}
                    or not isinstance(edits, list) or not edits
                    or any(not isinstance(e, dict) or e.get("env") != env for e in edits)):
                raise ValueError(f"Use mode seed or advance and set each authoring edit's env to the bound member {env!r}")
            # 缺少 key 的 upsert 连数据行都没写到，不能用来证明业务规则拒绝了它。
            if new_plan and any(e.get("op") == "upsert" and "key" not in e for e in edits):
                raise ValueError("Authoring upsert needs the declared collection root as path and a separate row key")
    for item in assertions:
        if not isinstance(item, dict) or "equals" not in item:
            raise ValueError("Regression assertion needs equals")
        if "preserve" in item and type(item["preserve"]) is not bool:
            raise ValueError("Regression assertion preserve must be a boolean")
        if item.get("target") not in ("state", "result"):
            raise ValueError("Regression assertion target must be result or state")
        if item["target"] == "result" and (type(item.get("call")) is not int or not 0 <= item["call"] < len(calls)):
            raise ValueError("Regression assertion has invalid call index")
        pointer = item.get("path", "")
        if isinstance(pointer, list):
            if any(not isinstance(k, str) and type(k) is not int for k in pointer):
                raise ValueError("Regression assertion requires literal path keys/indices")
        elif not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
            raise ValueError("Regression assertion requires a path array or legacy JSON pointer")
        if item["target"] == "state" and members is not None:
            root = (pointer[0] if pointer else None) if isinstance(pointer, list) else (
                pointer.split("/")[1].replace("~1", "/").replace("~0", "~") if pointer else None)
            if root not in members:
                raise ValueError(f"Regression state path must start with a known member: {sorted(members)}")


def _baseline_witness_problem(regression: dict, result: dict, action: str) -> str:
    if action == "repair" and result.get("constructor_error"):
        return "" # The validated opening cannot initialize; the candidate must run all assertions.
    observations = [{"assertion": item, "observed": actual} for item, actual
                    in zip(regression["assertions"], result["observed"])]
    # The raw results show why a pointer read "<absent>" (an error envelope, another shape)
    shown = (json.dumps(observations, ensure_ascii=False, default=str)[:6000] + "; the calls returned: "
             + json.dumps(result["results"], ensure_ascii=False, default=str)[:3000])
    if any(item.get("preserve") and not passed for item, passed in zip(regression["assertions"], result["assertions"])):
        return "A preserved assertion already fails on the published environment; use its actual contract: " + shown
    if not result.get("world_error") and all(passed for item, passed in zip(regression["assertions"], result["assertions"])
                                             if not item.get("preserve")):
        return (f"The {action} witness must fail on the published environment in corrected behavior, but it passes: "
                + shown + ". Assert the corrected behavior the published environment lacks, or choose another action.")
    return ""


def _numbers(value):
    """Integral floats as ints, recursively, so a witness compares numbers by value."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_numbers(item) for item in value]
    if isinstance(value, dict):
        return {key: _numbers(item) for key, item in value.items()}
    return value


def _witness(manager: ToolManager, regression: dict, initial_state: dict, *,
             repair_env: str | None = None, extension_env: str | None = None) -> dict:
    witness_spec(regression, members=initial_state)
    calls, assertions = regression.get("calls"), regression.get("assertions")
    state = deepcopy(initial_state)
    clients, results, opened = {}, [], {}
    try:
        for call in calls:
            name = call.get("tool")
            authoring = name == "author_apply_changes"
            # Only the declared extension may exercise a not-yet-registered tool.
            # Ordinary repairs must still demonstrate a failure in an existing tool.
            env = (regression["authoring_member"] if authoring else
                   next((member for member in state if name.startswith(f"{member.lower()}_")), None))
            if env is None:
                raise ValueError(f"No registered tool {name!r} belongs to a bound member")
            if env == AUTHOR_ENV:
                raise ValueError("Regression may not use Author tools")
            if not authoring and env != extension_env:
                if manager.resolve_server(name) != env:
                    raise ValueError(f"Regression tool {name!r} does not belong to the bound member {env!r}")
            if env not in clients:
                client = f"{env}-evo-{uuid4().hex}"
                try:
                    manager.get_or_create_client(client, deepcopy(state[env]))
                except Exception as exc:
                    if env != repair_env:
                        raise
                    return {"passed": False, "assertions": [], "observed": [], "results": results,
                            "opened": opened, "constructor_error": {
                                "environment": env, "type": type(exc).__name__, "message": str(exc)}}
                clients[env] = client
                # Constructors may fill empty collections; validate_candidate compares both sides' worlds
                opened.setdefault(env, manager.get_config(client))
            if authoring:
                state[env] = manager.close_client(clients.pop(env))
                author = WorldAuthor(manager, state, [env], call["mode"])
                edits = resolve_arguments(call["arguments"], results)["edits"]
                try:
                    author.apply(edits)
                    author.validate()
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    results.append({"applied": False, "error": str(exc)})
                else:
                    state[env] = author.state[env]
                    results.append({"applied": True})
                continue
            # Lists come back as str(list), not JSON; a JSON-only decode hides every field behind "<absent>"
            try:
                arguments = resolve_arguments(call["arguments"], results)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise ValueError(f"Call {len(results)} ({name}) could not read the earlier result: {exc}; "
                                 f"last public return: {str(results[-1:])[:450]}") from exc
            results.append(_decode(manager.call_tool(clients[env], name, arguments)))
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
        if item.get("target") == "state":
            value = state
        else:
            value = results[item["call"]]
        pointer = item.get("path", "")
        try:
            actual = at(value, pointer) if isinstance(pointer, list) else resolve_pointer(value, pointer) if pointer else value
        except (KeyError, IndexError, TypeError, ValueError):
            passed.append(False) # Both new paths and legacy pointers require an actual JSON null.
            observed.append("<absent>")
        else:
            # JSON bool is not the number 1, while 590.0 is 590
            passed.append(json.dumps(_numbers(actual), sort_keys=True) == json.dumps(_numbers(item["equals"]), sort_keys=True))
            observed.append(actual)
    result = {"passed": all(passed) and not world_error, "assertions": passed, "observed": observed,
              "results": results, "opened": opened}
    if world_error:
        result["world_error"] = world_error
    return result


def _decode(result):
    return _decode_tool_result(result) if isinstance(result, str) else result


def try_member_case(name, path, source, calls, assertions):
    """在独立的初态运行当前源码，只把公开调用的观测结果交还给作者。"""
    if not 1 <= len(calls) <= 6 or not 1 <= len(assertions) <= 6:
        raise ValueError("Use 1..6 local calls and 1..6 result assertions")
    if any(call.get("tool") == "author_apply_changes" for call in calls) or any(
            check.get("target") != "result" for check in assertions):
        raise ValueError("Use only this member's public calls and result assertions")
    manager = ToolManager(builtin_config_path=None, check_determinism=False)
    try:
        if not manager.register_server(name, str(path), source_code=source):
            raise ValueError("The saved module could not load; check its state model, TOOL_CLASS and public methods")
        public_tools = manager.tools
        for index, step in enumerate(calls):
            if step["tool"] not in public_tools:
                return {"passed": False, "call": index, "tool": step["tool"],
                        "error": "Use the exact public tool name.", "public_tools": list(public_tools)}
        trial = _witness(manager, {"calls": calls, "assertions": assertions}, {name: manager.default_world(name)})
        for check, ok, observed in zip(assertions, trial["assertions"], trial["observed"]):
            if not ok:
                index = check["call"]
                return {"passed": False, "call": index, "tool": calls[index]["tool"], "path": check.get("path", []),
                        "expected": check["equals"], "observed": observed, "returned": trial["results"][index]}
        return {"passed": trial["passed"], "last_public_return": trial["results"][-1],
                **({"world_error": trial["world_error"]} if trial.get("world_error") else {})}
    finally:
        manager.shutdown()


def _values(value) -> set:
    """Nonempty scalar leaves for known arguments; never a recovery proof."""
    if isinstance(value, dict):
        return set().union(*(_values(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_values(item) for item in value))
    return set() if value is None or isinstance(value, bool) or value == "" else {json.dumps(value)}


def _id_named(key: str) -> bool:
    """shipment_id, cargo_line_ids, id, shipmentId; not paid or valid."""
    return key.lower() in ("id", "ids") or key.lower().endswith(("_id", "_ids")) or key.endswith(("Id", "Ids"))


def _scalar(value) -> str | None:
    """JSON of a string or integer that can identify a record; never a bool."""
    return json.dumps(value) if isinstance(value, str) or type(value) is int else None


def _pointer(key: str) -> str:
    return "/" + key.replace("~", "~0").replace("/", "~1")


def _parent_link(values: dict, parents: set) -> bool:
    return any((_id_named(key) and item in parents) or (key, item) in parents
               for key, value in values.items() if (item := _scalar(value)))


def _exposed(result, anchors: set, facts: set, keyed: bool, parents: set, linked: bool) -> set:
    """Same subject and named fact, including flags/nulls; unrelated equal scalar values prove no bypass."""
    if isinstance(result, list):
        return set().union(*(_exposed(item, anchors, facts, keyed, parents, linked) for item in result))
    if not isinstance(result, dict):
        return set()
    # An explicit primary id owns this record's fields; its foreign keys do not
    identities = {item for key in (["id"] if "id" in result else filter(_id_named, result))
                  if (item := _scalar(result[key]))}
    linked = linked or _parent_link(result, parents)
    shown = set()
    if (identities & anchors if identities else keyed) and linked:
        for pointer, expected in facts:
            try:
                value = read_pointer(result, pointer)
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if json.dumps(value, sort_keys=True) == expected:
                shown.add((pointer, expected))
    # Pointers are relative to the identified record, never each arbitrary nested object.
    return shown | set().union(*(_exposed(item, anchors, facts, False, parents, linked) for item in result.values()))


def _projected_rows(result, name: str, projection: dict) -> list[dict]:
    pointer = projection["records"]
    try:
        records = read_pointer(result, pointer)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"{name} records pointer {json.dumps(pointer)} is absent; "
                         f"observed result: {json.dumps(result, ensure_ascii=False)[:2000]}") from exc
    rows = [records] if isinstance(records, dict) else records
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"{name} records pointer {json.dumps(pointer)} must name objects or a list of objects")
    for row in rows:
        if absent := sorted(set(projection["fields"]) - row.keys()):
            raise ValueError(f"{name} projection names absent original fields {absent}; observed keys: {sorted(row)}")
    return rows


def _target_probes(calls: list, tools: dict, targets: set) -> list:
    """The saved calls plus executable argument shapes for other declared shortcuts."""
    probes = {json.dumps([name, args], sort_keys=True): (name, args) for name, args in calls if name in targets}
    for name in sorted(targets):
        params = tools[name].get("required") or []
        for args in [args for _tool, args in calls] + [{}]:
            if set(params) <= set(args):
                values = {param: args[param] for param in params}
                probes.setdefault(json.dumps([name, values], sort_keys=True), (name, values))
    return list(probes.values())


def _bypass(manager, env, state, name, arguments, original, spec, tools, calls, writers=frozenset(), current=None):
    """Check accessible alternate reads for the selected record's specific field/value pairs."""
    projection, resolver_id = spec["tools"][name], spec["resolver_id"]
    base = resolver_id.rsplit("/", 1)[0] # The envelope around one record in the resolver's result
    rows = _projected_rows(original, name, projection)
    current_rows = read_pointer(current, projection["records"]) if current is not None else rows
    current_rows = [current_rows] if isinstance(current_rows, dict) else current_rows
    # A required selector the original result echoes (e.g. file_number) links the parent even without an _id name
    selectors = {(key, _scalar(arguments[key])) for key in tools[name].get("required", [])
                 if isinstance(original, dict) and key in arguments and key in original and not _id_named(key)
                 and _scalar(arguments[key]) and json.dumps(original[key]) == json.dumps(arguments[key])}
    argument_ids = {key: value for key, value in arguments.items() if _id_named(key)}
    subjects = []
    for row, updated in zip(rows, current_rows):
        own = "id" if "id" in row else projection["id"] if projection["id"] in row else None
        identities = ({own: row[own]} if own else {key: value for key, value in argument_ids.items()
                                                   if row.get(key) == value}) or argument_ids
        anchors = {item for value in identities.values() if (item := _scalar(value))}
        parent_ids = argument_ids or {key: value for key, value in row.items()
                                      if _id_named(key) and key != projection["id"] and key not in projection["fields"]}
        parents = ({item for value in parent_ids.values() if (item := _scalar(value))} | selectors) or anchors
        # The parent's own record still showing a projected field under its name (not a nested namesake)
        facts = {(_pointer(field), json.dumps(row[field], sort_keys=True))
                 for field in projection["fields"] if not _id_named(field)}
        if facts and anchors:
            subjects.append((anchors, facts, parents))
        # The related record's fields, bound to its own id rather than a parent's equal value
        identity = updated.get(projection["id"])
        related = identity if isinstance(identity, list) else [identity]
        for field, pointer in projection["fields"].items():
            relative = pointer[len(base):] if base and (pointer == base or pointer.startswith(base + "/")) else pointer
            # Whole embedded records name their own ids before the candidate returns an id list
            listed = isinstance(row[field], list) and (isinstance(identity, list) or (identity is None and not pointer))
            for index, item in enumerate(row[field] if listed else [row[field]]):
                key = related[index] if index < len(related) else None
                try:
                    if key is None and not pointer and isinstance(item, dict):
                        key = read_pointer(item, resolver_id)
                    record = read_pointer(item, base) if base and not pointer else item
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                if relative:
                    shown = {(relative, json.dumps(item, sort_keys=True))}
                elif isinstance(record, dict):
                    shown = {(_pointer(attribute), json.dumps(value, sort_keys=True))
                             for attribute, value in record.items() if not _id_named(attribute)}
                else:
                    shown = set()
                if _scalar(key) and shown:
                    subjects.append(({_scalar(key)}, shown, parents))
    if not subjects:
        return
    free = {other: contract for other, contract in tools.items()
            if other not in {*spec["tools"], spec["resolver"]} and is_read_tool(other.split("_", 1)[-1], writers)}
    probes = {(other, json.dumps(args, sort_keys=True)): args for other, args in calls if other in free}
    for other, contract in free.items():
        required = contract.get("required") or []
        if set(required) <= set(arguments):
            args = {param: arguments[param] for param in required}
            probes.setdefault((other, json.dumps(args, sort_keys=True)), args)
    for (other, _key), args in probes.items():
        result = _decode(_read(manager, env, state, other, args))
        ids = {json.dumps(value) for key, value in args.items() if _id_named(key)}
        for anchors, facts, parents in subjects:
            if shown := _exposed(result, anchors, facts, bool(ids & anchors), parents, _parent_link(args, parents)):
                raise ValueError(f"{other}({json.dumps(args)}) still returns {sorted(shown)[:3]} "
                                 f"for the subject of {name}; a solver skips the new hop. Decompose it too "
                                 "or leave the environment unchanged")


def _resolver_parameter(name: str, arguments: dict, resolver: str, required: list, properties: dict):
    # A required new argument, else an id-named one, else the only optional one (claim_locator)
    missing = ([param for param in required if param not in arguments]
               or [param for param in properties if param not in arguments and _id_named(param)]
               or [param for param in properties if param not in arguments])
    if len(missing) != 1 or set(required) - set(arguments) - set(missing):
        raise ValueError(f"{resolver} must take an id that {name} now returns, plus only arguments {name} already takes")
    kind = properties[missing[0]].get("type")
    return missing[0], kind == "array" or isinstance(kind, list) and set(kind) == {"array", "null"}


def _constructor_fields(source: bytes) -> set:
    """Top-level `self.config.X` fields assigned on the constructor's `self.method()` call path."""
    methods = {node.name: node for cls in ast.parse(source).body if isinstance(cls, ast.ClassDef)
               for node in cls.body if isinstance(node, ast.FunctionDef)}
    todo, seen, fields = ["__init__"], set(), set()
    while todo:
        if (name := todo.pop()) in seen or name not in methods:
            continue
        seen.add(name)
        for node in ast.walk(methods[name]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == "self":
                todo.append(node.func.attr)
            for target in node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]:
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Attribute) \
                        and target.value.attr == "config" and isinstance(target.value.value, ast.Name) \
                        and target.value.value.id == "self":
                    fields.add(target.attr)
    return fields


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
    parameter, listed = _resolver_parameter(name, arguments, resolver, required, properties)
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
                             parameter: [item] if listed else item})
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


def decompose_problem(folder: Path, env: str, baseline: bytes, spec: dict,
                      writers: Mapping[str, bool] | frozenset = frozenset()) -> str:
    """Feedback when the decomposition cannot apply to the published source and this batch, or ""."""
    try:
        return _decompose_problem(folder, env, baseline, spec, writers)
    except Exception as exc: # A batch that cannot be checked rejects the decision instead of failing evolution
        return f"The decomposition cannot be checked on this batch: {type(exc).__name__}: {exc}"


def _decompose_problem(folder: Path, env: str, baseline: bytes, spec: dict,
                       writers: Mapping[str, bool] | frozenset) -> str:
    with TemporaryDirectory(prefix="toolagent-decompose-") as temporary:
        staging = Path(temporary)
        path = staging / "baseline.py"
        path.write_bytes(baseline)
        manager = _manager(folder, env, path, staging, "decompose")
        try:
            tools = public_contract(manager, env)["tools"]
            reads = sorted(name for name in tools if is_read_tool(name.split("_", 1)[-1], writers))
            if not set(spec["tools"]) <= set(reads):
                return f"Decompose tools must be existing read tools of {env}: {reads}"
            if spec["resolver"] in tools and spec["resolver"] not in reads:
                return f"The resolver must be a read tool; {spec['resolver']} writes"
            runs = _reference_runs(folder)
            called = sorted({name for _opening, _final, trajectory in runs
                             for name, _arguments in _reference_calls(trajectory) if name in reads})
            if not set(spec["tools"]) & set(called):
                return (f"No saved reference in this batch calls {spec['tools']}, so nothing shows what they hand over. "
                        f"The references call these read tools of {env}: {called}")
            checked = set()
            for opening, final, trajectory in runs:
                if env not in opening:
                    continue
                calls = _reference_calls(trajectory)
                for state in (opening, final):
                    for name, arguments in _target_probes(calls, tools, set(spec["tools"])):
                        raw = _read(manager, env, state, name, arguments)
                        if is_tool_error(raw):
                            continue
                        old, projection = _decode(raw), spec["tools"][name]
                        rows = _projected_rows(old, name, projection)
                        if not any(row[field] not in ([], {}) for row in rows for field in projection["fields"]):
                            continue
                        checked.add(name)
                        if resolver := tools.get(spec["resolver"]):
                            required, properties = resolver.get("required") or [], resolver.get("properties") or {}
                            _resolver_parameter(name, arguments, spec["resolver"], required, properties)
                            # Only ids the baseline already returns are joined here; new ones are checked on the candidate
                            if all(row.get(projection["id"]) is not None for row in rows):
                                projected = deepcopy(old)
                                for row in _projected_rows(projected, name, projection):
                                    for field in projection["fields"]:
                                        del row[field]
                                _recover(manager, env, state, name, arguments, old, projected, projection,
                                         spec["resolver"], spec["resolver_id"], required, properties)
                        _bypass(manager, env, state, name, arguments, old, spec, tools, calls, writers)
            if missing := set(spec["tools"]) - checked:
                return f"No nonempty saved-world projection for tools: {sorted(missing)}"
            return ""
        finally:
            manager.shutdown()


def decomposition(before: ToolManager, after: ToolManager, env: str, folder: Path, spec: dict,
                  writers: Mapping[str, bool] | frozenset) -> dict:
    """Re-run the references' calls to the decomposed tools on their opening and final worlds, before and after.

    Reconstruct each old result under explicit record/field projections, preserving every other field.
    Alternate reads are also probed for subject-bound selected facts; this is separate from recovery.
    """
    targets, resolver = set(spec["tools"]), spec["resolver"]
    tools = public_contract(after, env)["tools"]
    if resolver not in tools or not is_read_tool(resolver.split("_", 1)[-1], writers):
        raise ValueError(f"The resolver {resolver} must be a read tool of the candidate")
    required = tools[resolver].get("required") or []
    properties = tools[resolver].get("properties") or {}
    report, checked = {"calls": 0, "lost": 0}, set()
    for opening, final, trajectory in _reference_runs(folder):
        calls = _reference_calls(trajectory)
        if env not in opening:
            continue
        for state in (opening, final):
            for name, arguments in _target_probes(calls, tools, targets):
                shown, now = _read(before, env, state, name, arguments), _read(after, env, state, name, arguments)
                if is_tool_error(shown):
                    continue
                if is_tool_error(now):
                    raise ValueError(f"{name}({json.dumps(arguments)}) succeeds before and fails after")
                old, new = _decode(shown), _decode(now)
                report["calls"] += 1
                if not _recover(after, env, state, name, arguments, old, new, spec["tools"][name], resolver,
                                spec["resolver_id"], required, properties):
                    continue
                checked.add(name)
                report["lost"] += 1
                _bypass(after, env, state, name, arguments, old, spec, tools, calls, writers, current=new)
    if targets - checked:
        raise ValueError(f"No demonstrated saved-world decomposition for tools: {sorted(targets - checked)}")
    return report


class _ExecutedLines:
    """Lines of one source file this thread executes while started; the file's own path tells it apart."""

    def __init__(self, path: Path):
        self.path, self.hits, self._previous = str(path.resolve()), set(), None

    def _line(self, frame, event, _arg):
        if event == "line":
            self.hits.add(frame.f_lineno)
        return self._line

    def _call(self, frame, _event, _arg):
        return self._line if frame.f_code.co_filename == self.path else None

    def start(self):
        self._previous = sys.gettrace()
        sys.settrace(self._call)

    def stop(self):
        if sys.gettrace() == self._call:
            sys.settrace(self._previous)


def unexecuted_lines(baseline: bytes, candidate: bytes, hits: set[int], limit: int = 30) -> list[str]:
    """Candidate statements the edit added or changed that no check executed.

    A changed module constant counts as executed once a function line naming it ran.
    """
    old, new = baseline.decode("utf-8").splitlines(), candidate.decode("utf-8").splitlines()
    changed = {line + 1 for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
               if tag in ("replace", "insert") for line in range(j1, j2)}
    tree = ast.parse(candidate.decode("utf-8"))
    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    statements = [node for function in functions for node in ast.walk(function) if isinstance(node, ast.stmt)
                  and node is not function and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))]
    missed = set()
    for line in changed:
        # The innermost statement holding the line; a definition header or docstring is no behavior
        holding = [node for node in statements if node.lineno <= line <= (node.end_lineno or node.lineno)]
        if holding and (unit := max(holding, key=lambda node: node.lineno).lineno) not in hits:
            missed.add(unit)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and changed & set(range(node.lineno, node.end_lineno + 1)):
            names = {child.id for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                     for child in ast.walk(target) if isinstance(child, ast.Name)}
            if not {child.lineno for function in functions for child in ast.walk(function)
                    if isinstance(child, ast.Name) and child.id in names} & hits:
                missed.add(node.lineno)
    return [f"{line}: {new[line - 1].strip()[:160]}" for line in sorted(missed)[:limit]]


def scope_reached(baseline: bytes, scope, hits: set[int]) -> bool:
    """Whether executed lines include a scoped definition's body or a function line naming a scoped binding,
    or a constant derived from one."""
    names, tree = {name.rsplit(".", 1)[-1] for name in scope}, ast.parse(baseline.decode("utf-8"))
    # Constants derived from a scoped one (_VALID_TABLES = frozenset(_REF_DEF)) carry its values into the code
    assignments = [node for node in tree.body if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value]
    while derived := {target.id for node in assignments
                      if {child.id for child in ast.walk(node.value) if isinstance(child, ast.Name)} & names
                      for item in (node.targets if isinstance(node, ast.Assign) else [node.target])
                      for target in ast.walk(item) if isinstance(target, ast.Name)} - names:
        names |= derived
    lines = set()
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = [node.lineno for node in ast.walk(function) if isinstance(node, ast.stmt) and node is not function]
        lines |= set(body) if function.name in names else {
            node.lineno for node in ast.walk(function)
            if (getattr(node, "id", None) or getattr(node, "attr", None)) in names and hasattr(node, "lineno")}
    return bool(lines & hits)


def _recorded_calls(folder: Path, env: str) -> list[tuple[str, dict]]:
    """Distinct calls the batch recorded to env's tools: Propose sessions, construction attempts and references."""
    prefix, calls = env.lower() + "_", {}
    parser = DeepSeek_V4ToolParser()

    def record(name, arguments):
        if isinstance(name, str) and name.startswith(prefix):
            arguments = _decode(arguments) if isinstance(arguments, str) else arguments
            if isinstance(arguments, dict):
                calls.setdefault(json.dumps([name, arguments], sort_keys=True), (name, arguments))

    def walk(value):
        if isinstance(value, dict):
            record(value.get("name"), value.get("arguments"))
            # Text-tool sessions store calls inside assistant output rather than native call dictionaries.
            if isinstance(value.get("assistant"), str):
                for call in parser.extract_tool_calls(value["assistant"]):
                    record(call.name, call.arguments)
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for path in sorted([*folder.glob("logs/QueryGen/*.json"), *folder.glob("phase_*/construction.json"),
                        *folder.glob("phase_*/task.json")]):
        try:
            walk(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, RecursionError):
            continue
    return list(calls.values())


def _openings(manager: ToolManager, folder: Path, env: str) -> list[tuple[str, dict]]:
    """env's default world, seeded openings and saved phase worlds, without repeats."""
    found = [("default", manager.canonicalize_config(env, deepcopy(manager.default_world(env))))]
    try:
        scenarios = json.loads((folder / "lifecycle.json").read_text(encoding="utf-8")).get("scenarios", [])
        found += [(f"scenario_{index}:opening", scenario["state"][env]) for index, scenario in enumerate(scenarios)
                  if isinstance((scenario.get("state") or {}).get(env), dict)]
    except (OSError, ValueError, AttributeError):
        pass
    for path in sorted(folder.glob("phase_*/state.json")):
        try:
            states = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found += [(f"{path.parent.name}:{key}", states[key][env]) for key in ("init_state", "final_state")
                  if isinstance((states.get(key) or {}).get(env), dict)]
    seen, unique = set(), []
    for label, state in found:
        if (digest := json.dumps(state, sort_keys=True, default=str)) not in seen:
            seen.add(digest)
            unique.append((label, state))
    return unique


def _probe(manager: ToolManager, env: str, state: dict, name: str, arguments: dict) -> tuple[str, str]:
    """One call on a fresh copy of a world: its result and the world it leaves, as JSON text."""
    client = f"{env}-probe-{uuid4().hex}"
    try:
        manager.get_or_create_client(client, deepcopy(state))
    except Exception as exc:
        return f"Error opening the world: {type(exc).__name__}: {exc}", ""
    try:
        result = manager.call_tool(client, name, deepcopy(arguments))
    finally:
        final = manager.close_client(client)
    return result, json.dumps(final, sort_keys=True, default=str)


def behavior_diff(before: ToolManager, after: ToolManager, env: str, folder: Path, *,
                  limit: int = 800, shown: int = 6) -> dict:
    """Facts for review, never a verdict: the batch's recorded calls to env, each run alone on every saved world,
    on the baseline and the candidate. Newly accepted calls show loosened guards; the others, collateral changes."""
    calls = _recorded_calls(folder, env)
    groups, probes, worlds = {"newly_accepted": [], "newly_refused": [], "changed": []}, 0, _openings(before, folder, env)
    for name, arguments in calls:
        for label, state in worlds:
            if probes >= limit:
                break
            probes += 1
            old, new = _probe(before, env, state, name, arguments), _probe(after, env, state, name, arguments)
            if old == new:
                continue
            refused = is_tool_error(old[0]), is_tool_error(new[0])
            group = ("newly_accepted" if refused == (True, False) else "newly_refused" if refused == (False, True)
                     else "changed")
            groups[group].append({"call": f"{name}({json.dumps(arguments, ensure_ascii=False)[:300]})", "world": label,
                                  "before": old[0][:300], "after": new[0][:300],
                                  **({"state_changed": True} if old[1] != new[1] else {})})
    return {"probes": probes, "recorded_calls": len(calls),
            **{key: {"count": len(items), "examples": items[:shown]} for key, items in groups.items()}}

def replay_retained_regressions(before, after, regressions, *, report=None):
    """Replay each retained public witness once from its canonical baseline opening."""
    seen = set()
    count = 0
    if report is not None:
        report["preservation_replays"] = count
    for regression in regressions:
        key = json.dumps({k: v for k, v in regression.items() if k != "scope"}, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        opening = regression_opening(before, regression)
        result = _witness(after, regression, opening)
        if not result["passed"]:
            raise ValueError("A previously published public witness regressed: "
                             + json.dumps(result["observed"], ensure_ascii=False)[:2000])
        count += 1
        if report is not None:
            report["preservation_replays"] = count
    return count



def _changed_counter_offsets(before, after):
    """Return the affected counter pointers, or None when any permission or other metadata changed."""
    adjusted = deepcopy(after)
    counters = set()
    for path, old in before.get("collections", {}).items():
        new = adjusted.get("collections", {}).get(path)
        if not isinstance(new, dict) or not old.get("counter"):
            continue
        offsets = old.get("counter_offset", 1), new.get("counter_offset", 1)
        if all(type(value) is int for value in offsets) and set(offsets) == {0, 1}:
            counters.add(tuple(parts(old["counter"])))
            if "counter_offset" in old:
                new["counter_offset"] = old["counter_offset"]
            else:
                new.pop("counter_offset", None)
    return counters if adjusted == before else None


def validate_candidate(folder: Path, env: str, baseline: bytes, candidate, decision, staging: Path,
                       accepted: list[str], *, regressions=()) -> dict:
    """A required incomplete check is a rejection, never an empty pass; ``accepted`` are baseline findings."""
    report = {"passed": False, "checks": {}, "reference_replays": 0, "baseline_findings": list(accepted)}
    managers, stage, executed = [], "admission", None
    try:
        if not candidate.admission.get("admitted"):
            admission = candidate.admission
            report["incomplete"] = bool(admission.get("incomplete"))
            raise ValueError(f"EnvGen did not admit the candidate ({admission.get('outcome')}): "
                             f"{admission.get('reason') or '; '.join(admission.get('check_findings') or [])}")
        stage = "interface"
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
        writers = declared_effects(candidate.sketch)
        # A decomposed tool is an existing read tool whose result changes; only its resolver may be added
        targets = set(decision.decompose["tools"]) if decision.action == "decompose" else set()
        if targets and (not targets <= set(old["tools"]) or not all(
                is_read_tool(name.split("_", 1)[-1], writers) for name in [*targets, *added])):
            raise ValueError("Decompose changes existing read tools and may add read tools only")
        old_policy, new_policy = before.authoring_policy(env), after.authoring_policy(env)
        counters = set()
        if old_policy != new_policy:
            regression = decision.regression or {}
            if decision.action == "repair" and regression.get("authoring_member") == env:
                counters = _changed_counter_offsets(old_policy, new_policy)
            # “上次已发”与“下次可用”只影响编号，读写权限仍须逐项相同。
            if not counters:
                if "validate_authoring" in regression.get("scope", []):
                    report["owner"] = "code"
                raise ValueError("Repair changes state authoring permissions")
            if "AUTHORING_POLICY" not in regression.get("scope", []):
                raise ValueError(f"To repair counter_offset, scope AUTHORING_POLICY and append numeric state assertions for {sorted(counters)}")
        if (scope := revision_scope(env, baseline, decision)) is not None and (
                outside := out_of_scope(baseline, candidate.source, scope, exact=decision.action == "repair")):
            if decision.action == "repair":
                raise ValueError(f"Repair changed definitions outside regression.scope: {', '.join(outside[:5])}")
            raise ValueError(f"{decision.action} changed existing behavior it may not touch: {', '.join(outside[:5])}")
        if decision.action == "repair":
            candidate_definitions, baseline_definitions = _definitions(candidate.source), _definitions(baseline)
            added_definitions = sorted(candidate_definitions.keys() - baseline_definitions.keys())
            # Scoped new private helpers are optional; only an existing scoped definition may not disappear.
            if missing := sorted((scope & baseline_definitions.keys()) - candidate_definitions.keys()):
                raise ValueError(f"Repair removed scoped definitions: {', '.join(missing[:5])}")
            report["repair_scope"] = sorted(scope)
            report["changed_definitions"] = sorted(set(changed_definitions(baseline, candidate.source)) | set(added_definitions))
        report["checks"]["interface"] = "passed"
        stage = "runtime"
        validate_authoring_compatibility(after, env)
        # Only findings the baseline did not already have block the edit.
        if new := [item for item in run_checks(after, env, writers) if item not in accepted]:
            raise ValueError("; ".join(new))
        report["checks"]["runtime"] = "passed"
        stage = "regression"
        # The candidate lines the witness, references and behavior probes run; generic runtime checks do not count
        executed = _ExecutedLines(after_path)
        executed.start()
        if decision.action == "decompose":
            if problem := decompose_problem(folder, env, baseline, decision.decompose, writers):
                raise ValueError(problem)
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
            before_result = _witness(before, decision.regression, opening,
                                     repair_env=env if decision.action == "repair" else None,
                                     extension_env=env if decision.action == "extend" else None)
            after_result = _witness(after, decision.regression, opening)
            before_opened, after_opened = before_result.pop("opened"), after_result.pop("opened")
            # A failed baseline constructor leaves nothing to compare: preserve the input, except fields it assigns (gen460_0057)
            if before_result.get("constructor_error"):
                derived = _constructor_fields(baseline) & set(after_opened.get(env) or {})
                before_opened[env] = {**opening[env], **{key: after_opened[env][key] for key in derived}}
                after_opened = {name: after_opened[name] for name in before_opened}
            if after_opened != before_opened:
                raise ValueError("Candidate constructor changes the regression opening")
            report["regression"] = {"baseline": before_result, "candidate": after_result}
            if problem := _baseline_witness_problem(decision.regression, before_result, decision.action):
                raise ValueError(problem)
            if not after_result["passed"]:
                raise ValueError(f"{decision.action.capitalize()} witness must fail before and pass after")
            if counters:
                # 每个改过的计数器都要在真实 Seed/Advance 后，有旧版失败、新版通过的终态断言。
                corrected = set()
                for assertion, passed_before in zip(decision.regression["assertions"], before_result["assertions"]):
                    if not passed_before and assertion["target"] == "state" and type(assertion["equals"]) is int:
                        path = assertion["path"]
                        corrected.add(tuple(parts(path) if isinstance(path, str) else path))
                applied = any(call["tool"] == "author_apply_changes" and result.get("applied") is True
                              for call, result in zip(decision.regression["calls"], after_result["results"]))
                if not applied or any((env, *path) not in corrected for path in counters):
                    raise ValueError("Repair of counter_offset needs a successful author edit and a fail-before/pass-after state assertion on each counter")
            if decision.action == "extend" and not any(
                    call["tool"] in added and not is_tool_error(json.dumps(result) if not isinstance(result, str) else result)
                    for call, result in zip(decision.regression["calls"], after_result["results"])):
                raise ValueError("Extension witness must successfully exercise an added tool")
            report["checks"]["regression"] = "passed"
        if (folder / "lifecycle.json").is_file():
            sample = load_query_sample(folder)
            metadata = json.loads((folder / "run.json").read_text()) if (folder / "run.json").is_file() else {}
            fuse_limit = metadata.get("configs", {}).get("QueryGenConfig", {}).get("max_repeated_results", 3)
            if type(fuse_limit) is not int or fuse_limit < 1:
                raise ValueError("Saved reference has an invalid replay fuse limit")
            stage = "references"
            for scenario in sample["scenarios"]:
                for turn in scenario["turns"]:
                    task = turn.get("best_task") or {}
                    reference = task.get("reference") or {}
                    if task.get("validity_status") != "valid" or not reference.get("trajectory"):
                        continue
                    initial, trajectory, final = turn["init_state"], reference["trajectory"], reference["final_state"]
                    candidate_outcomes = {}
                    if error := replay_public_calls(after, initial, list(initial), f"evo-{uuid4().hex}", trajectory,
                                                    final, fuse_limit, ignore_results=targets, outcomes=candidate_outcomes):
                        # A stale reference is harmless only when the candidate preserves the baseline's
                        # complete execution, not merely the location of its first mismatch.
                        baseline_outcomes = {}
                        replay_public_calls(before, initial, list(initial), f"evo-baseline-{uuid4().hex}",
                                            trajectory, final, fuse_limit, ignore_results=targets, outcomes=baseline_outcomes)
                        if candidate_outcomes and same_json(candidate_outcomes, baseline_outcomes):
                            report["baseline_drift"] = report.get("baseline_drift", 0) + 1
                            continue
                        raise ValueError(f"Saved reference changed: {error}")
                    report["reference_replays"] += 1
        report["checks"]["references"] = "passed" if report["reference_replays"] else "skipped"
        stage = "preservation"
        count = replay_retained_regressions(before, after, regressions, report=report)
        report["checks"]["preservation"] = "passed" if count else "skipped"
        if decision.action != "clarify":
            try:
                # A witness covers its own opening; the same arguments still need probing on the batch's other worlds.
                report["behavior"] = behavior_diff(before, after, env, folder)
            except Exception as exc: # Facts for review; a probe failure never rejects the edit
                report["behavior"] = {"error": f"{type(exc).__name__}: {exc}"}
            executed.stop()
            report["behavior"]["unexecuted"] = unexecuted_lines(baseline, candidate.source, executed.hits)
        report["passed"] = True
    except Exception as exc:
        report["reason"] = f"{type(exc).__name__}: {exc}"
        report["failure_stage"] = stage
    finally:
        if executed is not None:
            executed.stop()
        for manager in managers:
            manager.shutdown()
    return report
