from dataclasses import dataclass, field
from typing import Dict, List, Optional

Message = Dict[str, object]
State = Dict[str, dict]


@dataclass
class Attempt:
    trajectory: List[Message] = field(default_factory=list)
    final_state: State = field(default_factory=dict)
    state_diff: str = ""
    termination_reason: str = ""
    judge_decision: bool = False
    grade_score: Optional[float] = None
    grade_success: Optional[bool] = None
    grade_report: Dict[str, object] = field(default_factory=dict)
    agent_judge_teacher_trajectory: List[Message] = field(default_factory=list)
    agent_judge_teacher_decision: Optional[bool] = None
    agent_judge_teacher_evidence: str = ""
    agent_judge_teacher_state_diff: str = ""
    agent_judge_teacher_mutated: bool = False
    agent_judge_teacher_error: str = ""
    agent_judge_teacher_retry_count: int = 0
    agent_judge_teacher_retry_errors: List[str] = field(default_factory=list)


@dataclass
class Task:
    query: str = ""
    goals: str = ""
    answer: str = ""

    evolve_step: int = 0
    mode: str = "propose"

    attempts: List[Attempt] = field(default_factory=list)
    best_attempt: Optional[Attempt] = None
    judge_acc: float = 0.0

    grade_fcn: str = ""
    grade_acc: float = 0.0
    grade_calibration_indices: List[int] = field(default_factory=list)
    grade_heldout_indices: List[int] = field(default_factory=list)
    grade_calibration_consistency: Optional[float] = None
    grade_heldout_consistency: Optional[float] = None

    consistency: float = 0.0  # Held-out judge↔grade agreement when available.

    @property
    def successful_attempts(self) -> List[Attempt]:
        """Attempts the judge decided correct."""
        return [a for a in self.attempts if a.judge_decision]

    @property
    def solvable(self) -> bool:
        """Whether the judge decided any attempt correct."""
        return any(a.judge_decision for a in self.attempts)


@dataclass
class Turn:
    init_state: State = field(default_factory=dict)
    final_state: State = field(default_factory=dict)

    tasks: List[Task] = field(default_factory=list)
    best_task: Optional[Task] = None

    @property
    def current_task(self) -> Optional[Task]:
        """The most recent task."""
        return self.tasks[-1] if self.tasks else None

    @property
    def solvable(self) -> bool:
        """Whether any task is solvable."""
        return self.best_task is not None
