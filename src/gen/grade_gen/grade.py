from __future__ import annotations

import ast
import inspect
import json
import signal
import threading
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, cast

from src.utils.code import get_namespace
from src.utils.diff import diff_dict
from src.gen.task_contract import DesignNote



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
    evidence: str


@dataclass
class GradeSpec:
    constraints: List[CheckSpec] = field(default_factory=list)
    subgoals: List[CheckSpec] = field(default_factory=list)


def grade_spec_from_contract(contract: DesignNote) -> GradeSpec:
    """Create the temporary executable adapter without reinterpreting the task contract."""
    constraints = []
    subgoals = []
    for check in contract.checks:
        predicates = "\n".join(
            f"- {predicate.id}: {predicate.assertion} "
            f"[evidence: {predicate.evidence}]"
            for predicate in check.predicates
        )
        spec = CheckSpec(
            id=check.id,
            description=check.outcome,
            evidence=(
                f"Discovery: {check.discovery}\n"
                f"Grounded facts: {json.dumps(check.facts, ensure_ascii=False, sort_keys=True)}\n"
                f"Expected: {check.expected}\nFailure: {check.failure}\n"
                f"Supporting predicates (when provided):\n{predicates}"
            ),
        )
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
            if not isinstance(check.evidence, str) or not check.evidence.strip():
                raise ValueError(
                    f"{label}[{index}].evidence must be a non-empty string"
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
        # Legacy flat graders emitted this no-op field. Read them without
        # rewriting fingerprinted source or restoring dependency scoring.
        if label == "SUBGOALS" and item.get("requires") == []:
            unsupported.discard("requires")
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
        {"id": check.id, "description": check.description}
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


FINAL_REPLY = "final_reply" # Event name of the attempt's closing message to the user


def normalize_trajectory(trajectory: list) -> list:
    """Pair tool calls with their results; of the prose, only the final reply survives, as the last event."""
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
    last = next((message for message in reversed(trajectory or []) if isinstance(message, dict)), None)
    if last and last.get("role") == "assistant" and not last.get("tools") and str(last.get("content") or "").strip():
        normalized.append({
            "call_id": next_call_id, "name": FINAL_REPLY, "arguments": None, "result": str(last["content"]).strip(),
        })
    return normalized


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable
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
                raise ValueError(
                    "initial_state and final_state are required by this grade function"
                )

            normalized = normalize_trajectory(trajectory)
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
        except (SystemExit, GeneratorExit) as exc:
            return GradeReport(error=f"{type(exc).__name__}: {exc}")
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
    )
