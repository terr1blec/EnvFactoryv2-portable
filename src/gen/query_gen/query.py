from dataclasses import dataclass, field
from typing import Dict, List, Optional

Message = Dict[str, object]
State = Dict[str, dict]


@dataclass
class Judge:
    mode: str = ""
    decision: bool = False
    evidence: str = ""

    # Agent-as-Judge
    trajectory: List[Message] = field(default_factory=list)
    state_diff: str = ""
    termination_reason: str = "" # assistant_final | missing_verdict | max_step | error


@dataclass
class Attempt:
    trajectory: List[Message] = field(default_factory=list)
    final_state: State = field(default_factory=dict)
    state_diff: str = ""
    termination_reason: str = ""
    plan_nudged: bool = False # Whether the plan-mode agent had to be nudged into executing
    judge: Judge = field(default_factory=Judge)
    grade_score: Optional[float] = None
    grade_success: Optional[bool] = None
    grade_report: Dict[str, object] = field(default_factory=dict)


@dataclass
class Task:
    query: str = ""
    goals: str = ""
    answer: str = ""
    rubric_draft: str = "" # Draft grading rubric proposed by the EvolveAgent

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

    consistency: Optional[float] = None  # Agreement between judge and grade.
    separation: Optional[float] = None # Sepration between judge-correct group and judge-incorrect group
    grade_suspicions: List[str] = field(default_factory=list) # Why the kept grade function is still distrusted

    @property
    def successful_attempts(self) -> List[Attempt]:
        """Attempts the judge decided correct."""
        return [a for a in self.attempts if a.judge.decision]

    @property
    def solvable(self) -> bool:
        """Whether the judge decided any attempt correct."""
        return any(a.judge.decision for a in self.attempts)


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
