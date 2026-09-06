from __future__ import annotations

import ast
import inspect
import signal
import threading
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Literal, cast

from src.utils.code import get_namespace
from src.utils.diff import diff_dict


GradeTier = Literal["gate", "core", "secondary"]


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
    tier: GradeTier
    evidence: str
    requires: List[str] = field(default_factory=list)


@dataclass
class GradeSpec:
    constraints: List[CheckSpec] = field(default_factory=list)
    subgoals: List[CheckSpec] = field(default_factory=list)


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


def _validate_requires_graph(
    requires: Dict[str, List[str]],
    label: str,
) -> None:
    """Reject duplicate, self, unknown, or cyclic dependencies."""
    for check_id, dependencies in requires.items():
        if len(dependencies) != len(set(dependencies)):
            raise ValueError(f"{label} '{check_id}' contains duplicate dependencies")
        for dependency in dependencies:
            if dependency == check_id:
                raise ValueError(f"{label} '{check_id}' cannot require itself")
            if dependency not in requires:
                raise ValueError(
                    f"{label} '{check_id}' requires unknown subgoal id "
                    f"'{dependency}'"
                )

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(check_id: str) -> None:
        if check_id in visited:
            return
        if check_id in visiting:
            raise ValueError(f"{label} requires must not contain a cycle")
        visiting.add(check_id)
        for dependency in requires[check_id]:
            visit(dependency)
        visiting.remove(check_id)
        visited.add(check_id)

    for check_id in requires:
        visit(check_id)


def validate_grade_spec(spec: GradeSpec) -> None:
    """Validate the flat design-time grade specification."""
    if not isinstance(spec, GradeSpec):
        raise ValueError("grade spec must be a GradeSpec")
    if not isinstance(spec.constraints, list):
        raise ValueError("grade spec constraints must be a list")
    if not isinstance(spec.subgoals, list) or not spec.subgoals:
        raise ValueError("grade spec must define at least one subgoal")

    def validate_checks(
        checks: List[CheckSpec],
        label: str,
        allowed_tiers: set[str],
    ) -> None:
        for index, check in enumerate(checks):
            if not isinstance(check, CheckSpec):
                raise ValueError(f"{label}[{index}] must be a CheckSpec")
            if not isinstance(check.id, str) or not check.id.strip():
                raise ValueError(f"{label}[{index}].id must be a non-empty string")
            if not isinstance(check.description, str) or not check.description.strip():
                raise ValueError(
                    f"{label}[{index}].description must be a non-empty string"
                )
            if check.tier not in allowed_tiers:
                expected = ", ".join(sorted(allowed_tiers))
                raise ValueError(
                    f"{label}[{index}].tier must be one of: {expected}"
                )
            if not isinstance(check.evidence, str) or not check.evidence.strip():
                raise ValueError(
                    f"{label}[{index}].evidence must be a non-empty string"
                )
            if not isinstance(check.requires, list) or not all(
                isinstance(dependency, str) and dependency.strip()
                for dependency in check.requires
            ):
                raise ValueError(
                    f"{label}[{index}].requires must be a list of subgoal id strings"
                )
            if check.tier == "gate" and check.requires:
                raise ValueError(
                    f"{label}[{index}].requires is not allowed on gate checks"
                )

    validate_checks(spec.constraints, "constraints", {"gate"})
    validate_checks(spec.subgoals, "subgoals", {"core", "secondary"})
    if not any(check.tier == "core" for check in spec.subgoals):
        raise ValueError("grade spec must define at least one core subgoal")

    ids = [check.id for check in spec.constraints + spec.subgoals]
    if len(ids) != len(set(ids)):
        raise ValueError("grade spec check ids must be globally unique")

    _validate_requires_graph(
        {check.id: list(check.requires) for check in spec.subgoals},
        "subgoals",
    )


def _normalize_grade_definitions(
    value: object,
    label: str,
    *,
    required: bool,
    subgoal: bool = False,
) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    if required and not value:
        raise ValueError(f"{label} must define at least one item")

    allowed = {"id", "description"} | ({"tier", "requires"} if subgoal else set())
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
        if subgoal:
            tier = item.get("tier", "core")
            if tier not in ("core", "secondary"):
                raise ValueError(f"{label}[{index}].tier must be 'core' or 'secondary'")
            requires = item.get("requires", [])
            if not isinstance(requires, list) or not all(
                isinstance(dependency, str) and dependency.strip()
                for dependency in requires
            ):
                raise ValueError(
                    f"{label}[{index}].requires must be a list of subgoal id strings"
                )
            definition["tier"] = tier
            definition["requires"] = list(requires)
        definitions.append(definition)

    ids = [item["id"] for item in definitions]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{label} ids must be unique")
    return definitions


def validate_grade_fcn(
    namespace: Dict[str, object],
) -> tuple[List[dict], List[dict], Callable, int]:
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
        subgoal=True,
    )

    all_ids = [item["id"] for item in constraints + subgoals]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("CONSTRAINTS and SUBGOALS ids must be globally unique")

    _validate_requires_graph(
        {item["id"]: item.get("requires", []) for item in subgoals},
        "SUBGOALS",
    )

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
    if len(parameters) not in (2, 3):
        raise ValueError(
            "evaluate must accept either "
            "(trajectory, state) for legacy code or "
            "(trajectory, initial_state, final_state)"
        )

    return constraints, subgoals, cast(Callable, evaluate_fn), len(parameters)


def validate_grade_implementation(spec: GradeSpec, grade_fcn: GradeFCN) -> None:
    """Require executable definitions to preserve the frozen GradeSpec."""
    validate_grade_spec(spec)
    expected_constraints = [
        {"id": check.id, "description": check.description}
        for check in spec.constraints
    ]
    expected_subgoals = [
        {
            "id": check.id,
            "description": check.description,
            "tier": check.tier,
            "requires": list(check.requires),
        }
        for check in spec.subgoals
    ]
    if grade_fcn.constraints != expected_constraints:
        raise ValueError("CONSTRAINTS must exactly match the frozen GradeSpec")
    if grade_fcn.subgoals != expected_subgoals:
        raise ValueError("SUBGOALS must exactly match the frozen GradeSpec")


def bind_grade_spec(spec: GradeSpec, code: str) -> str:
    """Replace model-authored definitions with canonical frozen-spec definitions."""
    validate_grade_spec(spec)
    tree = ast.parse(code)
    definition_names = {"CONSTRAINTS", "SUBGOALS"}

    def assigns_definition(node: ast.stmt) -> bool:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            return any(
                isinstance(target, ast.Name) and target.id in definition_names
                for target in targets
            )
        return False

    tree.body = [node for node in tree.body if not assigns_definition(node)]
    constraints = [
        {"id": check.id, "description": check.description}
        for check in spec.constraints
    ]
    subgoals = [
        {
            "id": check.id,
            "description": check.description,
            "tier": check.tier,
            "requires": list(check.requires),
        }
        for check in spec.subgoals
    ]
    definitions = (
        f"CONSTRAINTS = {constraints!r}\n"
        f"SUBGOALS = {subgoals!r}"
    )
    definition_nodes = ast.parse(definitions).body
    insertion_index = 0
    if (
        tree.body
        and isinstance(tree.body[0], ast.Expr)
        and isinstance(tree.body[0].value, ast.Constant)
        and isinstance(tree.body[0].value.value, str)
    ):
        insertion_index = 1
    while (
        insertion_index < len(tree.body)
        and isinstance(tree.body[insertion_index], ast.ImportFrom)
        and tree.body[insertion_index].module == "__future__"
    ):
        insertion_index += 1
    tree.body[insertion_index:insertion_index] = definition_nodes
    return ast.unparse(ast.fix_missing_locations(tree)).strip() + "\n"


def _effective_passed(
    raw_pass: Dict[str, bool],
    requires: Dict[str, List[str]],
) -> Dict[str, bool]:
    memo: Dict[str, bool] = {}

    def effective(check_id: str, stack: frozenset) -> bool:
        if check_id in memo:
            return memo[check_id]
        if check_id in stack:
            return False
        if not raw_pass.get(check_id, False):
            memo[check_id] = False
            return False
        passed = all(
            effective(dependency, stack | {check_id})
            for dependency in requires.get(check_id, [])
        )
        memo[check_id] = passed
        return passed

    return {
        check_id: effective(check_id, frozenset())
        for check_id in raw_pass
    }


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
        if "tier" in definition:
            item["tier"] = definition["tier"]
        if "requires" in definition:
            item["requires"] = definition["requires"]
        results.append(item)
    return results


def normalize_trajectory(trajectory: list) -> list:
    """Pair tool calls with their results and discard all non-tool content."""
    if trajectory and all(
        isinstance(event, dict)
        and {"call_id", "name", "arguments", "result"} <= set(event)
        and "role" not in event
        for event in trajectory
    ):
        return [
            {
                "call_id": event["call_id"],
                "name": event["name"],
                "arguments": event["arguments"],
                "result": event["result"],
            }
            for event in trajectory
        ]

    normalized = []
    pending: List[int] = []
    next_call_id = 0
    for message in trajectory or []:
        if not isinstance(message, dict):
            continue
        tools = [
            tool
            for tool in (message.get("tools") or [])
            if isinstance(tool, dict)
        ]
        if not tools:
            continue
        if message.get("role") == "assistant":
            for tool in tools:
                normalized.append(
                    {
                        "call_id": next_call_id,
                        "name": tool.get("name", ""),
                        "arguments": tool.get("arguments"),
                        "result": None,
                    }
                )
                pending.append(len(normalized) - 1)
                next_call_id += 2
        elif message.get("role") == "tool":
            for tool in tools:
                name = tool.get("name", "")
                match = next(
                    (
                        index
                        for index in pending
                        if normalized[index]["name"] == name
                    ),
                    None,
                )
                if match is None:
                    normalized.append(
                        {
                            "call_id": next_call_id,
                            "name": name,
                            "arguments": None,
                            "result": tool.get("result"),
                        }
                    )
                    next_call_id += 2
                    continue
                normalized[match]["result"] = tool.get("result")
                pending.remove(match)
    return normalized


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable
    evaluate_arity: int
    execution_timeout: float | None = None

    @staticmethod
    def state_diff(initial_state: dict, final_state: dict) -> List[str]:
        """Return a deterministic structural diff from initial to final state."""
        return diff_dict(initial_state, final_state)

    def evaluate(
        self, trajectory: list[dict], initial_state: dict, final_state: dict | None = None,
    ) -> GradeReport:
        try:
            # Isolate inputs: generated code must never mutate shared caller state
            trajectory = deepcopy(trajectory)
            initial_state = deepcopy(initial_state)
            final_state = deepcopy(final_state)
            if final_state is None:
                if self.evaluate_arity == 3:
                    raise ValueError(
                        "initial_state and final_state are required by this grade function"
                    )
                final_state = initial_state
                initial_state = {}

            normalized = normalize_trajectory(trajectory)
            with _execution_deadline(self.execution_timeout):
                if self.evaluate_arity == 2:
                    raw = self.evaluate_fn(normalized, final_state)
                else:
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

            raw_pass = {item["id"]: bool(item["passed"]) for item in subgoals}
            requires = {
                item["id"]: item.get("requires", [])
                for item in subgoals
            }
            effective = _effective_passed(raw_pass, requires)
            for item in subgoals:
                item["counted"] = effective[item["id"]]

            core = [
                item
                for item in subgoals
                if item.get("tier", "core") == "core"
            ]
            secondary = [
                item
                for item in subgoals
                if item.get("tier", "core") == "secondary"
            ]
            core_pass = sum(effective[item["id"]] for item in core)
            secondary_pass = sum(effective[item["id"]] for item in secondary)

            if not constraints_ok:
                reward = 0.0
            elif core and secondary:
                reward = (
                    0.8 * (core_pass / len(core))
                    + 0.2 * (secondary_pass / len(secondary))
                )
            elif core:
                reward = core_pass / len(core)
            else:
                reward = (
                    secondary_pass / len(secondary)
                    if secondary
                    else 0.0
                )

            success = (
                constraints_ok
                and bool(core)
                and core_pass == len(core)
            )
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
        except Exception as exc:
            return GradeReport(error=f"{type(exc).__name__}: {exc}")



def compile_grade_fcn(
    code: str,
    execution_timeout: float | None = None,
) -> GradeFCN:
    """Compile source code after validating its executable grade contract."""
    try:
        with _execution_deadline(execution_timeout):
            namespace = get_namespace(code)
    except _GradeExecutionTimeout as exc:
        raise TimeoutError(
            f"grade module execution exceeded {execution_timeout}s"
        ) from exc
    constraints, subgoals, evaluate_fn, evaluate_arity = validate_grade_fcn(namespace)
    return GradeFCN(
        constraints=constraints,
        subgoals=subgoals,
        evaluate_fn=evaluate_fn,
        evaluate_arity=evaluate_arity,
        execution_timeout=execution_timeout,
    )
