from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from src.utils.code import get_namespace


def default_check_trajectory(trajectory: list[dict]) -> bool:
    return True

def default_check_state(state: dict) -> bool:
    return True

def run(fn: Callable, arg) -> Tuple[bool, Optional[str]]:
    try:
        return bool(fn(arg)), None
    except Exception as e:
        return False, repr(e)

@dataclass
class RubricFCN:
    """Rubric function with `check_trajectory` and `check_state` to grade an attempt."""
    check_trajectory: Callable = default_check_trajectory
    check_state: Callable = default_check_state

    def check(self, trajectory: list[dict], state: dict) -> bool:
        trajectory_ok, _ = run(self.check_trajectory, trajectory)
        state_ok, _ = run(self.check_state, state)
        return trajectory_ok and state_ok

def compile_rubric_fcn(code: str) -> RubricFCN:
    """Compile rubric source and extract its check functions."""
    namespace = get_namespace(code)
    check_trajectory = namespace.get("check_trajectory")
    check_state = namespace.get("check_state")
    check_trajectory = check_trajectory if callable(check_trajectory) else None
    check_state = check_state if callable(check_state) else None

    if check_trajectory is None and check_state is None:
        raise ValueError(f"You must define at least one of `check_trajectory(trajectory: list[dict])` or `check_state(state: dict)`.")
    
    fcn = RubricFCN()
    if check_trajectory is not None:
        fcn.check_trajectory = check_trajectory
    if check_state is not None:
        fcn.check_state = check_state
    return fcn

def validate_rubric_fcn(rubric_fcn: RubricFCN, attempts: list) -> List[str]:
    """Run the rubric over each attempt, record its verdict on the attempt, and report where it disagrees with the evaluator."""
    issues: List[str] = []
    for i, attempt in enumerate(attempts):
        decision = rubric_fcn.check(attempt.trajectory, attempt.final_state)
        attempt.rubric_fcn_decision = decision
        if decision != attempt.llm_judge_decision:
            verb = "accept" if attempt.llm_judge_decision else "reject"
            label = "correct" if attempt.llm_judge_decision else "incorrect"
            issues.append(f"Attempt {i} was judged {label}, so the rubric must {verb} it, but it returned {decision}.")
    return issues
