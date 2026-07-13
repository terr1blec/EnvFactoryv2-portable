from dataclasses import dataclass, field
from typing import Callable, Dict, List

from src.utils.code import get_namespace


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


def _validate_definitions(value: object, label: str, *, required: bool) -> List[dict]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list")
    if required and not value:
        raise ValueError(f"{label} must define at least one item")

    definitions = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise ValueError(f"{label}[{index}] must be a dictionary")
        unsupported = set(item) - {"id", "description"}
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
        definitions.append({"id": item_id, "description": description})

    ids = [item["id"] for item in definitions]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{label} ids must be unique")
    return definitions


def _normalize_results(value: object, definitions: List[dict], label: str) -> List[dict]:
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
            raise ValueError(f"evaluate result {label}[{index}].evidence must be a dictionary")
        by_id[item_id] = item

    expected_ids = [item["id"] for item in definitions]
    if set(by_id) != set(expected_ids) or len(by_id) != len(expected_ids):
        raise ValueError(
            f"evaluate result {label} ids must exactly match {label}: "
            f"expected {expected_ids}, got {list(by_id)}"
        )

    return [
        {
            "id": definition["id"],
            "description": definition["description"],
            "passed": by_id[definition["id"]]["passed"],
            "evidence": by_id[definition["id"]]["evidence"],
        }
        for definition in definitions
    ]


@dataclass
class GradeFCN:
    constraints: List[dict]
    subgoals: List[dict]
    evaluate_fn: Callable

    def evaluate(self, trajectory: list[dict], state: dict) -> GradeReport:
        try:
            raw = self.evaluate_fn(trajectory, state)
            if not isinstance(raw, dict):
                raise ValueError("evaluate must return a dictionary")
            constraints = _normalize_results(
                raw.get("constraints"), self.constraints, "CONSTRAINTS"
            )
            subgoals = _normalize_results(
                raw.get("subgoals"), self.subgoals, "SUBGOALS"
            )
            constraints_ok = all(item["passed"] for item in constraints)
            passed_subgoals = sum(item["passed"] for item in subgoals)
            reward = passed_subgoals / len(subgoals) if constraints_ok else 0.0
            success = constraints_ok and passed_subgoals == len(subgoals)
            return GradeReport(
                constraints=constraints,
                subgoals=subgoals,
                reward=reward,
                success=success,
            )
        except Exception as exc:
            return GradeReport(error=f"{type(exc).__name__}: {exc}")

    def grade(self, trajectory: list[dict], state: dict) -> float:
        """Return the scalar RL reward while preserving the legacy API."""
        return self.evaluate(trajectory, state).reward


def compile_grade_fcn(code: str) -> GradeFCN:
    """Compile and validate a structured generated grade function."""
    namespace = get_namespace(code)
    constraints = _validate_definitions(
        namespace.get("CONSTRAINTS"), "CONSTRAINTS", required=False
    )
    subgoals = _validate_definitions(
        namespace.get("SUBGOALS"), "SUBGOALS", required=True
    )
    all_ids = [item["id"] for item in constraints + subgoals]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("CONSTRAINTS and SUBGOALS ids must be globally unique")

    evaluate_fn = namespace.get("evaluate")
    if not callable(evaluate_fn):
        raise ValueError("You must define evaluate(trajectory, state)")
    return GradeFCN(
        constraints=constraints,
        subgoals=subgoals,
        evaluate_fn=evaluate_fn,
    )
