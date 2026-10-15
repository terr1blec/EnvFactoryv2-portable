"""Host-owned compatibility and declarative before/after regression checks."""
from __future__ import annotations

import ast
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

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


def witness_problem(folder: Path, env: str, baseline: bytes, regression: dict) -> str:
    """Why the critique's regression opening is not a valid state of the published source, or ""."""
    with TemporaryDirectory(prefix="toolagent-witness-") as temporary:
        staging = Path(temporary)
        path = staging / "baseline.py"
        path.write_bytes(baseline)
        manager = _manager(folder, env, path, staging, "witness")
        try:
            regression_opening(manager, regression)
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        finally:
            manager.shutdown()
    return ""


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
    passed = []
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
            passed.append(False)
        else:
            # JSON bool is not the number 1.
            passed.append(json.dumps(actual, sort_keys=True) == json.dumps(item["equals"], sort_keys=True))
    result = {"passed": all(passed) and not world_error, "assertions": passed, "results": results, "opened": opened}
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
            raise ValueError("EnvGen did not admit the candidate")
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
        elif drift := contract_drift(old, new, additive=decision.action == "extend"):
            raise ValueError(drift[0])
        added = sorted(set(new["tools"]) - set(old["tools"]))
        if decision.action == "extend" and (not added or not all(is_read_tool(name.split("_", 1)[-1]) for name in added)):
            raise ValueError("Extension must add read tools only (get_/list_/search_ ...)")
        if before.authoring_policy(env) != after.authoring_policy(env):
            raise ValueError("Repair changes state authoring permissions")
        report["checks"]["interface"] = "passed"
        validate_authoring_compatibility(after, env)
        # Only findings the baseline did not already have block the edit.
        if new := [item for item in run_checks(after, env, declared_writers(candidate.sketch)) if item not in accepted]:
            raise ValueError("; ".join(new))
        report["checks"]["runtime"] = "passed"
        if decision.action in ("repair", "extend"):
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
                                                reference["trajectory"], reference["final_state"], fuse_limit)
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
