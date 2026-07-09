from dataclasses import dataclass
from typing import Callable, List, Tuple

from src.utils.code import get_namespace


def default_check_gates(trajectory: list[dict], state: dict) -> bool:
    return True

def default_score_points(trajectory: list[dict], state: dict) -> float:
    return 1.0

def _run_gate(fn: Callable, trajectory: list, state: dict) -> bool:
    """Run a gate; any failure counts as the gate not holding."""
    try:
        return bool(fn(trajectory, state))
    except Exception:
        return False

def _run_score(fn: Callable, trajectory: list, state: dict) -> float:
    """Run the points scorer; clamp to [0, 1] and treat any error as 0."""
    try:
        score = float(fn(trajectory, state))
    except Exception:
        return 0.0
    return min(1.0, max(0.0, score))

@dataclass
class GradeFCN:
    """Two-step graded reward: mandatory GATES then partial-credit POINTS."""
    check_gates: Callable = default_check_gates
    score_points: Callable = default_score_points

    def grade(self, trajectory: list[dict], state: dict) -> float:
        """Return 0.0 if any gate fails, else the points score in [0, 1]."""
        if not _run_gate(self.check_gates, trajectory, state):
            return 0.0
        return _run_score(self.score_points, trajectory, state)

def compile_grade_fcn(code: str) -> GradeFCN:
    """Compile grade source and extract its `check_gates` / `score_points`."""
    namespace = get_namespace(code)
    check_gates = namespace.get("check_gates")
    score_points = namespace.get("score_points")
    check_gates = check_gates if callable(check_gates) else None
    score_points = score_points if callable(score_points) else None

    if check_gates is None and score_points is None:
        raise ValueError("You must define at least one of `check_gates(trajectory, state)` or `score_points(trajectory, state)`.")

    fcn = GradeFCN()
    if check_gates is not None:
        fcn.check_gates = check_gates
    if score_points is not None:
        fcn.score_points = score_points
    return fcn

