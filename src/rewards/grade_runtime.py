"""Generated grader compilation and execution without agent-generation dependencies."""
from __future__ import annotations

import ast
import inspect
import json
import signal
import threading
import traceback
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, cast

from src.rewards.answer_delivery import evaluate_delivery
from src.utils.code import get_namespace
from src.utils.hashing import sha256_json
from src.utils.trajectory import FINAL_REPLY, final_reply_text, normalize_trajectory


GRADE_FILENAME = "<grade>" # Traceback frames in this file are the grade module's own lines
GRADE_TIMEOUT = 10.0 # Same deadline as qualification; a looping grader scores 0 instead of hanging the worker


class _GradeExecutionTimeout(BaseException):
    pass


def enforceable_timeout(seconds: float | None) -> float | None:
    """`seconds` where SIGALRM can interrupt generated code (the POSIX main thread), else None."""
    main = threading.current_thread() is threading.main_thread() and hasattr(signal, "setitimer")
    return seconds if main else None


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
class GradeReport:
    constraints: List[dict] = field(default_factory=list)
    subgoals: List[dict] = field(default_factory=list)
    reward: float = 0.0
    success: bool = False
    error: str = ""
    timed_out: bool = False
    # Host collateral check: {"passed", "evidence"}; empty when the grader has no collateral policy
    collateral: dict = field(default_factory=dict)
    delivery: dict = field(default_factory=dict)
    # Dense RL-ready reward: 0.0 on any constraint/collateral breach; assertion- and delivery-row-granular otherwise
    shaped_reward: float = 0.0

    @property
    def state_success(self) -> bool:
        """Success on tool use and state alone, the outcome Judge labels describe."""
        return (not self.error and bool(self.subgoals)
                and all(item["passed"] for item in [*self.constraints, *self.subgoals])
                and self.collateral.get("passed", True))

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
            "shaped_reward": self.shaped_reward,
            "success": self.success,
            "error": self.error,
            **({"collateral": self.collateral} if self.collateral else {}),
            **({"delivery": self.delivery} if self.delivery else {}),
        }

    def evidence_digest(self) -> str | None:
        """Bind optional per-action credit to the terminal worker's actual evidence."""
        try:
            return sha256_json(self.to_dict(), strict=True)
        except (TypeError, ValueError, OverflowError, RecursionError):
            # Non-JSON evidence must not turn a valid scalar grade into a failure.
            return None


def _grade_definitions(value: object, label: str) -> List[dict]:
    """The executed namespace's check definitions; validate_grade_implementation compares them to the spec."""
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    try:
        return [{"id": item["id"], "description": item["description"]} for item in value]
    except (KeyError, TypeError):
        raise ValueError(f"{label} items must be dictionaries with id and description") from None


def validate_grade_fcn(
    namespace: Dict[str, object],
) -> tuple[List[dict], List[dict], Callable]:
    """Validate and normalize a compiled grade-function namespace."""
    if not isinstance(namespace, dict):
        raise ValueError("grade function namespace must be a dictionary")

    constraints = _grade_definitions(namespace.get("CONSTRAINTS"), "CONSTRAINTS")
    subgoals = _grade_definitions(namespace.get("SUBGOALS"), "SUBGOALS")
    all_ids = [item["id"] for item in constraints + subgoals]
    if not subgoals or len(all_ids) != len(set(all_ids)):
        raise ValueError("SUBGOALS must be non-empty and CONSTRAINTS and SUBGOALS ids globally unique")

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


_HOST_END = "# --- End of host-provided definitions ---"
DELIVERY_NAME = "_gg_delivery"


def delivery_contract(code: str) -> list | None:
    """The host-injected delivery literal, read from source rather than from executed module state."""
    if DELIVERY_NAME not in code or _HOST_END not in code:
        return None
    host = code.partition(_HOST_END)[0]
    for node in ast.parse(host).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == DELIVERY_NAME):
            contract = ast.literal_eval(node.value)
            if not isinstance(contract, list) or not contract:
                raise ValueError(f"{DELIVERY_NAME} must be a nonempty list")
            return contract
    return None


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
            "description": definition["description"], # Evaluation reports each requirement by it
            "passed": by_id[definition["id"]]["passed"],
            # Grader evidence is persisted; dates and other objects become strings
            "evidence": json.loads(json.dumps(by_id[definition["id"]]["evidence"], default=str)),
        }
        results.append(item)
    return results


def assertion_outcomes(item: dict) -> dict:
    evidence = item.get("evidence")
    return {
        k: v["passed"] for k, v in (evidence.items() if isinstance(evidence, dict) else ())
        if not str(k).startswith("_") and isinstance(v, dict) and isinstance(v.get("passed"), bool)
    }


def progress_units(subgoals: list[dict], delivery: dict, *, shaped: bool) -> tuple[float, ...]:
    """Pre-gate unit scores in the grader's declared order. Not a terminal reward."""
    scores = []
    for item in subgoals:
        if item["passed"] or not shaped:
            scores.append(float(item["passed"]))
            continue
        outcomes = assertion_outcomes(item).values()
        # Never grant all assertion credit for an authoritative failure.
        scores.append(sum(outcomes) / len(outcomes) if outcomes and not all(outcomes) else 0.0)
    if delivery:
        evidence = delivery.get("evidence") or {}
        total = evidence.get("total_rows", 0)
        scores.append(evidence.get("matched_rows", 0) / total
                      if shaped and isinstance(total, int) and total > 0 else float(delivery["passed"]))
    return tuple(scores)


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable
    execution_timeout: float | None = None
    source: str = ""
    delivery: list | None = None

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
            reply = final_reply_text(normalized, None)
            if not include_final_reply or self.delivery is not None:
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
            collateral = raw.get("collateral") or {}
            if collateral and not isinstance(collateral.get("passed"), bool):
                raise ValueError("evaluate result collateral.passed must be boolean")
            # An unclaimed added, changed or removed record fails like a violated constraint
            constraints_ok = all(item["passed"] for item in constraints) and collateral.get("passed", True)

            passed = sum(item["passed"] for item in subgoals)
            units = len(subgoals)
            with _execution_deadline(self.execution_timeout):
                delivery = evaluate_delivery(self.delivery, reply) if self.delivery is not None else {}
            if delivery:
                passed += delivery["passed"]
                units += 1
            reward = (passed / units) if constraints_ok and subgoals else 0.0
            success = constraints_ok and bool(subgoals) and passed == units

            # Dense shaped_reward: hard safety fuse on constraints + collateral; granular progress on subgoals + delivery.
            if constraints_ok and subgoals:
                shaped_units = sum(progress_units(subgoals, delivery, shaped=True))
                shaped_reward = round(shaped_units / units, 6)
            else:
                shaped_reward = 0.0

            return GradeReport(
                constraints=constraints,
                subgoals=subgoals,
                reward=reward,
                shaped_reward=shaped_reward,
                success=success,
                collateral=json.loads(json.dumps(collateral, default=str)) if collateral else {},
                delivery=delivery,
            )
        except _GradeExecutionTimeout:
            return GradeReport(
                error=f"TimeoutError: evaluate exceeded {self.execution_timeout}s", timed_out=True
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
        delivery=delivery_contract(code),
    )
