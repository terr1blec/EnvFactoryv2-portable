from __future__ import annotations

import ast
import inspect
import signal
import threading
import traceback
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, cast

from src.utils.code import get_namespace
from src.gen.evidence import FINAL_REPLY, normalize_trajectory
from src.gen.task_contract import TaskSpec, check_phrase
from src.gen.grade_gen import helpers


GRADE_FILENAME = "<grade>" # Traceback frames in this file are the grade module's own lines


class _GradeExecutionTimeout(BaseException):
    pass


@contextmanager
def _execution_deadline(seconds: float | None) -> Iterator[None]:
    """Interrupt generated Python on the main thread when a deadline is configured."""
    if seconds is None or seconds <= 0:
        yield
        return
    if (
        threading.current_thread() is not threading.main_thread()
        or not hasattr(signal, "setitimer")
    ):
        raise RuntimeError(
            "grade execution timeout requires a POSIX main-thread runtime"
        )

    def handle_timeout(_signum, _frame) -> None:
        raise _GradeExecutionTimeout

    previous_handler = signal.signal(signal.SIGALRM, handle_timeout)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)
        signal.signal(signal.SIGALRM, previous_handler)


@dataclass
class CheckSpec:
    id: str
    description: str


@dataclass
class GradeSpec:
    constraints: List[CheckSpec] = field(default_factory=list)
    subgoals: List[CheckSpec] = field(default_factory=list)


def grade_spec_from_contract(contract: TaskSpec, evidence: dict) -> GradeSpec:
    """Freeze Design goals as the exact task phrases reviewed by QueryGen."""
    constraints = []
    subgoals = []
    for check in contract.checks:
        spec = CheckSpec(id=check.id, description=check_phrase(evidence[check.id]))
        (constraints if check.kind == "constraint" else subgoals).append(spec)
    result = GradeSpec(constraints=constraints, subgoals=subgoals)
    validate_grade_spec(result)
    return result


@dataclass
class GradeReport:
    constraints: List[dict] = field(default_factory=list)
    subgoals: List[dict] = field(default_factory=list)
    reward: float = 0.0
    success: bool = False
    error: str = ""

    @property
    def failed_constraint_ids(self) -> List[str]:
        return [item["id"] for item in self.constraints if not item["passed"]]

    @property
    def failed_subgoal_ids(self) -> List[str]:
        return [item["id"] for item in self.subgoals if not item["passed"]]

    def to_dict(self) -> dict:
        return {
            "constraints": self.constraints,
            "subgoals": self.subgoals,
            "reward": self.reward,
            "success": self.success,
            "error": self.error,
        }


MAX_SUBGOALS = 8 # Success is an AND over every subgoal; each extra one is another false-negative surface


def validate_grade_spec(spec: GradeSpec) -> None:
    """Validate the flat design-time grade specification."""
    if not isinstance(spec, GradeSpec):
        raise ValueError("grade spec must be a GradeSpec")
    if not isinstance(spec.constraints, list):
        raise ValueError("grade spec constraints must be a list")
    if not isinstance(spec.subgoals, list) or not spec.subgoals:
        raise ValueError("grade spec must define at least one subgoal")
    if len(spec.subgoals) > MAX_SUBGOALS:
        raise ValueError(
            f"grade spec defines {len(spec.subgoals)} subgoals; at most {MAX_SUBGOALS}. "
            "Consolidate outcomes that always succeed or fail together into one check"
        )

    def validate_checks(checks: List[CheckSpec], label: str) -> None:
        for index, check in enumerate(checks):
            if not isinstance(check, CheckSpec):
                raise ValueError(f"{label}[{index}] must be a CheckSpec")
            if not isinstance(check.id, str) or not check.id.strip():
                raise ValueError(f"{label}[{index}].id must be a non-empty string")
            if not isinstance(check.description, str) or not check.description.strip():
                raise ValueError(
                    f"{label}[{index}].description must be a non-empty string"
                )
    validate_checks(spec.constraints, "constraints")
    validate_checks(spec.subgoals, "subgoals")

    ids = [check.id for check in spec.constraints + spec.subgoals]
    if len(ids) != len(set(ids)):
        raise ValueError("grade spec check ids must be globally unique")


def _normalize_grade_definitions(
    value: object,
    label: str,
    *,
    required: bool,
) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    if required and not value:
        raise ValueError(f"{label} must define at least one item")

    allowed = {"id", "description"}
    definitions = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"{label}[{index}] must be a dictionary")
        unsupported = set(item) - allowed
        if unsupported:
            raise ValueError(
                f"{label}[{index}] contains unsupported fields: {sorted(unsupported)}"
            )
        item_id = item.get("id")
        description = item.get("description")
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError(f"{label}[{index}].id must be a non-empty string")
        if not isinstance(description, str) or not description.strip():
            raise ValueError(f"{label}[{index}].description must be a non-empty string")
        definition = {"id": item_id, "description": description}
        definitions.append(definition)

    ids = [item["id"] for item in definitions]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{label} ids must be unique")
    return definitions


def validate_grade_fcn(
    namespace: Dict[str, object],
) -> tuple[List[dict], List[dict], Callable]:
    """Validate and normalize a compiled grade-function namespace."""
    if not isinstance(namespace, dict):
        raise ValueError("grade function namespace must be a dictionary")

    constraints = _normalize_grade_definitions(
        namespace.get("CONSTRAINTS"),
        "CONSTRAINTS",
        required=False,
    )
    subgoals = _normalize_grade_definitions(
        namespace.get("SUBGOALS"),
        "SUBGOALS",
        required=True,
    )

    all_ids = [item["id"] for item in constraints + subgoals]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("CONSTRAINTS and SUBGOALS ids must be globally unique")

    evaluate_fn = namespace.get("evaluate")
    if not callable(evaluate_fn):
        raise ValueError(
            "You must define evaluate(trajectory, initial_state, final_state)"
        )

    signature = inspect.signature(evaluate_fn)
    parameters = list(signature.parameters.values())
    if any(
        parameter.kind not in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
        for parameter in parameters
    ):
        raise ValueError("evaluate must use only positional parameters")
    if len(parameters) != 3:
        raise ValueError(
            "evaluate must accept (trajectory, initial_state, final_state)"
        )

    return constraints, subgoals, cast(Callable, evaluate_fn)


def validate_grade_implementation(spec: GradeSpec, grade_fcn: GradeFCN) -> None:
    """Require executable definitions to preserve the frozen GradeSpec."""
    validate_grade_spec(spec)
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


HELPER_NAMES = ("calls", "table", "delta", "day", "moment", "verdict")
TEXT_MATCHING_MODULES = {"re", "regex", "fnmatch", "difflib"} # Graders compare structured values, never solver prose
_HOST_START = "# --- Host-provided helpers and frozen checks (injected; do not edit) ---"
_HOST_END = "# --- End of host-provided definitions ---"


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


def bind_grade_spec(spec: GradeSpec, code: str) -> str:
    """Prepend the host helpers and canonical frozen-spec definitions to the model's module."""
    validate_grade_spec(spec)
    tree = parse_module(implementation_source(code))
    replaced = {"CONSTRAINTS", "SUBGOALS"}
    imported = {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    } | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    if imported & TEXT_MATCHING_MODULES:
        raise ValueError(
            f"Do not import {', '.join(sorted(imported & TEXT_MATCHING_MODULES))}: grade structured state values "
            "and tool calls with exact comparisons, never patterns in text"
        )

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
        if name in HELPER_NAMES or name.startswith("_gg_")
    )
    if redefined:
        raise ValueError(f"{', '.join(redefined)} is provided by the host; use it instead of defining it")
    tree.body = [node for node in tree.body if not defined_names(node) & replaced]
    future = [
        node for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "__future__"
    ]
    tree.body = [node for node in tree.body if node not in future]
    constraints = [{"id": check.id, "description": check.description} for check in spec.constraints]
    subgoals = [{"id": check.id, "description": check.description} for check in spec.subgoals]
    host = "\n".join([
        _HOST_START,
        inspect.getsource(helpers),
        f"CONSTRAINTS = {constraints!r}",
        f"SUBGOALS = {subgoals!r}",
        _HOST_END,
    ])
    module = ast.unparse(ast.fix_missing_locations(tree)).strip()
    prefix = ast.unparse(ast.Module(body=future, type_ignores=[])).strip()
    return "\n\n".join(part for part in (prefix, host, module) if part) + "\n"


def implementation_source(code: str) -> str:
    """The model-authored part of a bound grade module."""
    if _HOST_END not in code:
        return code
    head, _, tail = code.partition(_HOST_START)
    return (head + tail.partition(_HOST_END)[2]).strip() + "\n"


def _normalize_results(
    value: object,
    definitions: List[dict],
    label: str,
) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"evaluate result {label} must be a list")

    by_id: Dict[str, dict] = {}
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"evaluate result {label}[{index}] must be a dictionary")
        unsupported = set(item) - {"id", "passed", "evidence"}
        if unsupported:
            raise ValueError(
                f"evaluate result {label}[{index}] contains unsupported fields: "
                f"{sorted(unsupported)}"
            )
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise ValueError(f"evaluate result {label}[{index}].id must be a string")
        if item_id in by_id:
            raise ValueError(f"evaluate result {label} ids must be unique")
        if not isinstance(item.get("passed"), bool):
            raise ValueError(f"evaluate result {label}[{index}].passed must be boolean")
        if not isinstance(item.get("evidence"), dict):
            raise ValueError(
                f"evaluate result {label}[{index}].evidence must be a dictionary"
            )
        by_id[item_id] = item

    expected_ids = [item["id"] for item in definitions]
    if set(by_id) != set(expected_ids) or len(by_id) != len(expected_ids):
        raise ValueError(
            f"evaluate result {label} ids must exactly match {label}: "
            f"expected {expected_ids}, got {list(by_id)}"
        )

    results = []
    for definition in definitions:
        item = {
            "id": definition["id"],
            "description": definition["description"],
            "passed": by_id[definition["id"]]["passed"],
            "evidence": by_id[definition["id"]]["evidence"],
        }
        results.append(item)
    return results


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable
    execution_timeout: float | None = None
    source: str = ""

    def evaluate(
        self, trajectory: list[dict], initial_state: dict, final_state: dict | None = None,
        *, include_final_reply: bool = False,
    ) -> GradeReport:
        try:
            # Isolate inputs: generated code must never mutate shared caller state
            trajectory = deepcopy(trajectory)
            initial_state = deepcopy(initial_state)
            final_state = deepcopy(final_state)
            if final_state is None:
                raise ValueError(
                    "initial_state and final_state are required by this grade function"
                )

            # Generation grades tool use only. Independent evaluation can retain the
            # actual closing reply for saved tasks whose grader checks that deliverable.
            normalized = normalize_trajectory(trajectory)
            if not include_final_reply:
                normalized = [event for event in normalized if event["name"] != FINAL_REPLY]
            with _execution_deadline(self.execution_timeout):
                raw = self.evaluate_fn(normalized, initial_state, final_state)
            if not isinstance(raw, dict):
                raise ValueError("evaluate must return a dictionary")
            constraints = _normalize_results(
                raw.get("constraints"),
                self.constraints,
                "CONSTRAINTS",
            )
            subgoals = _normalize_results(
                raw.get("subgoals"),
                self.subgoals,
                "SUBGOALS",
            )
            constraints_ok = all(item["passed"] for item in constraints)

            passed = sum(item["passed"] for item in subgoals)
            reward = (passed / len(subgoals)) if constraints_ok and subgoals else 0.0
            success = constraints_ok and bool(subgoals) and passed == len(subgoals)
            return GradeReport(
                constraints=constraints,
                subgoals=subgoals,
                reward=reward,
                success=success,
            )
        except _GradeExecutionTimeout:
            return GradeReport(
                error=f"TimeoutError: evaluate exceeded {self.execution_timeout}s"
            )
        except (Exception, SystemExit, GeneratorExit) as exc:
            return GradeReport(error=f"{type(exc).__name__}: {exc}{self._location(exc)}")

    def _location(self, exc: BaseException) -> str:
        """Where the grade module raised, as ' (in fn: source line)'; '' when it raised elsewhere."""
        lines = self.source.splitlines()
        host_end = next((index for index, line in enumerate(lines, 1) if line.strip() == _HOST_END), 0)
        # The deepest line of the grader's own code, past the injected helpers
        frames = [
            frame for frame in traceback.extract_tb(exc.__traceback__)
            if frame.filename == GRADE_FILENAME and host_end < frame.lineno <= len(lines)
        ]
        if not frames:
            return ""
        return f" (in {frames[-1].name}: {lines[frames[-1].lineno - 1].strip()})"



def compile_grade_fcn(
    code: str,
    execution_timeout: float | None = None,
) -> GradeFCN:
    """Compile source code after validating its executable grade contract."""
    try:
        with _execution_deadline(execution_timeout):
            namespace = get_namespace(code, filename=GRADE_FILENAME)
    except _GradeExecutionTimeout as exc:
        raise TimeoutError(
            f"grade module execution exceeded {execution_timeout}s"
        ) from exc
    except (SystemExit, GeneratorExit) as exc:
        raise ValueError(
            f"grade module aborted during initialization: {type(exc).__name__}: {exc}"
        ) from exc
    constraints, subgoals, evaluate_fn = validate_grade_fcn(namespace)
    return GradeFCN(
        constraints=constraints,
        subgoals=subgoals,
        evaluate_fn=evaluate_fn,
        execution_timeout=execution_timeout,
        source=code,
    )
