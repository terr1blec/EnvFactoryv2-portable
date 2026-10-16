"""Host-owned compatibility and declarative before/after regression checks."""
from __future__ import annotations

import ast
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.gen.env_gen.evidence import reach, tool_methods
from src.gen.env_gen.checks import contract_drift, declared_writers, is_read_tool, public_contract, run_checks
from src.gen.query_gen.execute import replay_public_calls, unopenable_world
from src.tools.tool_manager import AUTHOR_ENV, ToolManager
from src.tools.world_author import resolve_pointer, validate_authoring_compatibility
from src.utils.query_sample import load_query_sample


def _behavior_tree(source: bytes) -> str:
    """The source without imports, docstrings and parameter or return annotations."""
    tree = ast.parse(source.decode("utf-8"))
    tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                value = node.body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    node.body.pop(0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.returns = None
        if isinstance(node, ast.arg):
            node.annotation = None
    return ast.dump(tree, include_attributes=False)


def _name(node) -> str | None:
    """A definition's name; bare string statements such as docstrings are not behavior."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
        return None
    return ast.unparse(getattr(node, "targets", [getattr(node, "target", node)])[0])


def _definitions(source: bytes) -> dict[str, str]:
    """Behavior of each module-level function, class member and constant, without docstrings or annotations."""
    out = {}
    for node in ast.parse(source.decode("utf-8")).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or (name := _name(node)) is None:
            continue
        items = [(f"{name}.{_name(item)}", item) for item in node.body if _name(item)] if isinstance(node, ast.ClassDef) else [(name, node)]
        out.update((key, _behavior_tree(ast.unparse(item).encode())) for key, item in items)
    return out


def changed_definitions(baseline: bytes, candidate: bytes) -> list[str]:
    """Pre-existing definitions whose behavior the candidate changed; new definitions are not listed."""
    before, after = _definitions(baseline), _definitions(candidate)
    return sorted(name for name, body in before.items() if after.get(name, body) != body or name not in after)


def revision_scope(env: str, baseline: bytes, decision) -> set | None:
    """Existing definitions an extend or decompose may change: dead methods, plus what only the decomposed tool reaches."""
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
    targets = {call.get("tool") for call in (decision.regression or {}).get("calls") or [] if isinstance(call, dict)}
    reached = {name: set(reach(tree, methods, [method])) for name, method in tools.items()}
    # A helper other tools also reach changes their results too (evo439 AirCargo changed create_shipment)
    shared = set().union(*(names for tool, names in reached.items() if tool not in targets))
    return dead | set().union(*(reached[tool] for tool in targets if tool in reached)) - shared


def out_of_scope(baseline: bytes, candidate: bytes, scope: set) -> list[str]:
    """Changed existing definitions outside ``scope``; new definitions are always allowed."""
    return [name for name in changed_definitions(baseline, candidate) if name.rsplit(".", 1)[-1] not in scope]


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
            # Extend witnesses call tools the baseline lacks; repair and decompose run here already
            if action not in ("repair", "decompose"):
                return ""
            try:
                result = _witness(manager, regression, opening)
            except Exception as exc:
                return f"The regression witness cannot run on the published environment: {type(exc).__name__}: {exc}"
            if result["passed"] == (action == "decompose"):
                return ""
            observed = json.dumps([{"assertion": item, "passed": ok, "observed": value} for item, ok, value
                                   in zip(regression["assertions"], result["assertions"], result["observed"])],
                                  ensure_ascii=False, default=str)[:6000]
            expected = "pass" if action == "decompose" else "fail"
            return (f"The {action} witness must {expected} on the published environment, but it does not. "
                    f"Its assertions on the published environment: {observed}. Correct the calls, pointers or "
                    "values so the witness states the published behavior exactly, or choose another action.")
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
        if decision.action == "description" and _behavior_tree(baseline) != _behavior_tree(candidate.source):
            raise ValueError("Description edit changes more than docstrings and type hints")
        before_path, after_path = staging / "baseline.py", staging / "candidate.py"
        before_path.write_bytes(baseline)
        after_path.write_bytes(candidate.source)
        before = _manager(folder, env, before_path, staging, "baseline")
        managers.append(before)
        after = _manager(folder, env, after_path, staging, "candidate")
        managers.append(after)
        old, new = public_contract(before, env), public_contract(after, env)
        if decision.action == "description":
            # Type hints may refine parameter schemas; tools and the state schema stay
            if set(old["tools"]) != set(new["tools"]) or old["state"] != new["state"]:
                raise ValueError("Description edit adds or removes tools or changes the state schema")
        elif drift := contract_drift(old, new, additive=decision.action in ("extend", "decompose")):
            raise ValueError(drift[0])
        added = sorted(set(new["tools"]) - set(old["tools"]))
        if decision.action == "extend" and not added:
            raise ValueError("Extension must add at least one read tool")
        if not all(is_read_tool(name.split("_", 1)[-1]) for name in added):
            raise ValueError("Added tools must be read tools only (get_/list_/search_ ...)")
        # A decomposed tool is an existing read tool whose result changes; the witness calls name it
        targets = set()
        if decision.action == "decompose":
            targets = {call.get("tool") for call in decision.regression.get("calls") or [] if isinstance(call, dict)}
            writers = declared_writers(candidate.sketch)
            if not targets or not targets <= set(old["tools"]) or not all(
                    is_read_tool(name.split("_", 1)[-1], writers) for name in targets):
                raise ValueError("Decompose witness calls must name existing read tools only")
        if (scope := revision_scope(env, baseline, decision)) is not None and (
                outside := out_of_scope(baseline, candidate.source, scope)):
            raise ValueError(f"{decision.action} changed existing behavior it may not touch: {', '.join(outside[:5])}")
        if before.authoring_policy(env) != after.authoring_policy(env):
            raise ValueError("Repair changes state authoring permissions")
        report["checks"]["interface"] = "passed"
        validate_authoring_compatibility(after, env)
        # Only findings the baseline did not already have block the edit.
        if new := [item for item in run_checks(after, env, declared_writers(candidate.sketch)) if item not in accepted]:
            raise ValueError("; ".join(new))
        report["checks"]["runtime"] = "passed"
        if decision.action in ("repair", "extend", "decompose"):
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
            if decision.action == "decompose":
                # The shortcut held before and is gone after; the chain still reaches the value
                chain = _witness(after, decision.regression["chain"], opening)
                chain.pop("opened")
                report["regression"]["chain"] = chain
                if not before_result["passed"] or after_result["passed"]:
                    raise ValueError("Decompose witness must pass on the baseline and fail on the candidate")
                # Every value the shortcut lost is one the chain asserts and reaches
                lost = {json.dumps(item["equals"], sort_keys=True) for item, ok
                        in zip(decision.regression["assertions"], after_result["assertions"]) if not ok}
                reached = {json.dumps(item["equals"], sort_keys=True) for item, ok
                           in zip(decision.regression["chain"]["assertions"], chain["assertions"]) if ok}
                if not chain["passed"] or not lost <= reached:
                    raise ValueError("Decompose chain must reach the same value on the candidate")
            elif before_result["passed"] or not after_result["passed"]:
                raise ValueError("Repair witness must fail before and pass after")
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
