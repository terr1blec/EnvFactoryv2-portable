from __future__ import annotations

import ast
import inspect
import sys
from copy import deepcopy
from dataclasses import dataclass, field
from typing import List

from src.gen.task_contract import TaskSpec, check_phrase
from src.gen.grade_gen import helpers
from src.rewards.answer_delivery import contract_from_bindings
from src.rewards.grade_runtime import (
    DELIVERY_NAME, GRADE_FILENAME, GradeFCN, GradeReport, _HOST_END, compile_grade_fcn, validate_grade_fcn,
)


@dataclass
class CheckSpec:
    id: str
    description: str
    binding: dict = field(default_factory=dict)


@dataclass
class GradeSpec:
    constraints: List[CheckSpec] = field(default_factory=list)
    subgoals: List[CheckSpec] = field(default_factory=list)


def grade_spec_from_contract(contract: TaskSpec, evidence: dict) -> GradeSpec:
    """Freeze Design goals as the exact task phrases reviewed by QueryGen."""
    constraints = []
    subgoals = []
    for check in contract.checks:
        spec = CheckSpec(id=check.id, description=check_phrase(evidence[check.id]),
                         binding=deepcopy(evidence[check.id].get("binding", {})))
        (constraints if check.kind == "constraint" else subgoals).append(spec)
    result = GradeSpec(constraints=constraints, subgoals=subgoals)
    validate_grade_spec(result)
    return result


MAX_SUBGOALS = 8 # Success is an AND over every subgoal; each extra one is another false-negative surface


def validate_grade_spec(spec: GradeSpec) -> None:
    """Cap the subgoals and require globally unique check ids."""
    if not spec.subgoals:
        raise ValueError("grade spec must define at least one subgoal")
    if len(spec.subgoals) > MAX_SUBGOALS:
        raise ValueError(
            f"grade spec defines {len(spec.subgoals)} subgoals; at most {MAX_SUBGOALS}. "
            "Consolidate outcomes that always succeed or fail together into one check"
        )
    ids = [check.id for check in spec.constraints + spec.subgoals]
    if len(ids) != len(set(ids)):
        raise ValueError("grade spec check ids must be globally unique")


def validate_grade_implementation(spec: GradeSpec, grade_fcn: GradeFCN) -> None:
    """Require executable definitions to preserve the frozen GradeSpec."""
    expected_constraints = [
        {"id": check.id, "description": check.description}
        for check in spec.constraints
    ]
    expected_subgoals = [
        {"id": check.id, "description": check.description}
        for check in spec.subgoals
    ]
    if grade_fcn.constraints != expected_constraints:
        raise ValueError("CONSTRAINTS must exactly match the frozen GradeSpec")
    if grade_fcn.subgoals != expected_subgoals:
        raise ValueError("SUBGOALS must exactly match the frozen GradeSpec")


HELPER_NAMES = ("calls", "table", "same_records", "delta", "day", "moment", "verdict", "inactive_claims", "faithful_mirror_claims")
TEXT_MATCHING_MODULES = {"re", "regex", "fnmatch", "difflib"} # Graders compare structured values, never solver prose
_HOST_START = "# --- Host-provided helpers and frozen checks (injected; do not edit) ---"


def parse_module(source: str) -> ast.Module:
    """Parse a module; a syntax error quotes the failing line and the one before it."""
    try:
        return ast.parse(source)
    except SyntaxError as exc:
        lines, row = source.splitlines(), exc.lineno or 0
        if not 1 <= row <= len(lines):
            raise
        shown = "\n".join(f"{n:>5} | {lines[n - 1]}" for n in range(max(1, row - 1), row + 1))
        raise SyntaxError(f"{exc.msg} at line {row}:\n{shown}") from exc


def bind_grade_spec(spec: GradeSpec, code: str, drift: dict | None = None) -> str:
    """Prepend the host helpers and canonical frozen-spec definitions to the model's module.

    With `drift`, what the envs change merely on opening {env: {collection: {key: [fields]}}}, a
    bound grader also fails any other record an attempt changes that no observed row claims.
    """
    validate_grade_spec(spec)
    tree = parse_module(implementation_source(code))
    bindings = {check.id: check.binding for check in spec.constraints + spec.subgoals if check.binding}
    if bindings and len(bindings) != len(spec.constraints + spec.subgoals):
        raise ValueError("Every check needs a binding in a bound grader")
    replaced = {"CONSTRAINTS", "SUBGOALS"}
    imported = {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    } | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}

    def defined_names(node: ast.stmt) -> set:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return {node.name}
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            return {target.id for target in targets if isinstance(target, ast.Name)}
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return {(alias.asname or alias.name).split(".")[0] for alias in node.names}
        return set()

    redefined = sorted(
        name for name in {name for node in tree.body for name in defined_names(node)}
        if name in HELPER_NAMES or name.startswith(("_gg_", "_GG"))
        or bindings and name == "evaluate"
    )
    if redefined:
        raise ValueError(f"{', '.join(redefined)} is provided by the host; use it instead of defining it")
    disallowed = (imported - sys.stdlib_module_names) | (imported & TEXT_MATCHING_MODULES)
    disallowed.update("." * node.level + (node.module or "") for node in ast.walk(tree)
                      if isinstance(node, ast.ImportFrom) and node.level)
    if disallowed:
        raise ValueError(
            f"disallowed import {', '.join(sorted(disallowed))}; stdlib helpers only. "
            "Grade structured state values and tool calls with exact comparisons, never patterns in text"
        )
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            broad = node.type is None
            if isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}:
                broad = True
            elif isinstance(node.type, ast.Tuple) and any(
                isinstance(item, ast.Name) and item.id in {"Exception", "BaseException"}
                for item in node.type.elts
            ):
                broad = True
            if broad:
                raise ValueError(
                    "Do not use bare `except:` or blanket `except Exception:` in grader code: "
                    "catch only narrow expected parsing exceptions (e.g. `(TypeError, ValueError, KeyError)`)."
                )
    if bindings:
        # This is a producer contract, not a hostile-code sandbox. Reject ordinary rebinding
        # anywhere, including aliases/imports and global assignments inside a helper.
        protected = {*HELPER_NAMES, "CONSTRAINTS", "SUBGOALS", "evaluate"}
        for node in ast.walk(tree):
            frozen = sorted(name for name in defined_names(node)
                            if name in protected or name.startswith(("_gg_", "_GG")))
            if frozen:
                raise ValueError(f"{', '.join(frozen)} is frozen by the host")
            if isinstance(node, ast.Name) and node.id.startswith(("_gg_", "_GG")):
                raise ValueError(f"{node.id} is private host code; observe actual facts instead")
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                if node.id in protected or node.id.startswith(("_gg_", "_GG")):
                    raise ValueError(f"{node.id} is frozen by the host")
        observer = next((node for node in tree.body if isinstance(node, ast.FunctionDef)
                         and node.name == "observe"), None)
        if observer is None or observer.decorator_list or len(observer.args.args) != 5 or (
            observer.args.vararg or observer.args.kwarg or observer.args.kwonlyargs
        ):
            raise ValueError("Define observe(check_id, assertion_id, trajectory, initial_state, final_state)")
        needs_trajectory = any(
            assertion.get("trajectory") is True
            for binding in bindings.values()
            for branch in [binding.get("assertions", []), *binding.get("any_of", [])]
            for assertion in branch
        )
        if needs_trajectory:
            traj_arg = observer.args.args[2].arg
            uses_trajectory = any(
                (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "calls")
                or (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id == traj_arg)
                for node in ast.walk(tree)
            )
            if not uses_trajectory:
                raise ValueError(
                    "At least one bound assertion sets trajectory=true; observe() must inspect "
                    "trajectory / calls(trajectory, ...) to verify call order or tool execution."
                )
        any_of_aids = {
            assertion["id"]
            for binding in bindings.values()
            for branch in binding.get("any_of", [])
            for assertion in branch
            if assertion.get("op") != "unchanged"
        }
        if any_of_aids:
            aid_arg = observer.args.args[1].arg
            dispatches_on_aid = any(
                isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id == aid_arg
                for node in ast.walk(observer)
            )
            if dispatches_on_aid:
                str_constants = {
                    node.value for node in ast.walk(tree)
                    if isinstance(node, ast.Constant) and isinstance(node.value, str)
                }
                missing_aids = sorted(aid for aid in any_of_aids if aid not in str_constants)
                if missing_aids:
                    raise ValueError(
                        f"observe() dispatches on {aid_arg} but does not handle any_of assertion id(s): {missing_aids}"
                    )
    tree.body = [node for node in tree.body if not defined_names(node) & replaced]
    future = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "__future__"
    ]
    tree.body = [node for node in tree.body if node not in future]
    constraints = [{"id": check.id, "description": check.description} for check in spec.constraints]
    subgoals = [{"id": check.id, "description": check.description} for check in spec.subgoals]
    delivery = contract_from_bindings(bindings)
    host = "\n".join([
        _HOST_START,
        inspect.getsource(helpers),
        f"CONSTRAINTS = {constraints!r}",
        f"SUBGOALS = {subgoals!r}",
        *([f"{DELIVERY_NAME} = {delivery!r}"] if delivery else []),
        *([f"_gg_bindings = {bindings!r}",
           f"_gg_drift = {drift!r}",
           "def evaluate(trajectory, initial_state, final_state):\n"
           "    return _gg_evaluate(_gg_bindings, observe, trajectory, initial_state, final_state, _gg_drift)"]
          if bindings else []),
        _HOST_END,
    ])
    module = ast.unparse(ast.fix_missing_locations(tree)).strip()
    prefix = ast.unparse(ast.Module(body=future, type_ignores=[])).strip()
    return "\n\n".join(part for part in (prefix, host, module) if part) + "\n"


def implementation_digest(code: str) -> str:
    """Hash of a bound grader: Audit cases test exactly this module."""
    from src.utils.hashing import sha256_text
    return sha256_text(code)


def implementation_source(code: str) -> str:
    """The model-authored part of a bound grade module."""
    if _HOST_END not in code:
        return code
    head, _, tail = code.partition(_HOST_START)
    return (head + tail.partition(_HOST_END)[2]).strip() + "\n"
