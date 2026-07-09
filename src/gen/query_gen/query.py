from dataclasses import dataclass, field
from typing import Dict, List, Optional

Message = Dict[str, object]
State = Dict[str, dict]


@dataclass
class Attempt:
    trajectory: List[Message] = field(default_factory=list)
    final_state: State = field(default_factory=dict)
    state_diff: str = ""
    judge_decision: bool = False
    grade_score: Optional[float] = None
    agent_judge_teacher_trajectory: List[Message] = field(default_factory=list)
    agent_judge_teacher_decision: Optional[bool] = None
    agent_judge_teacher_evidence: str = ""
    agent_judge_teacher_state_diff: str = ""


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

    consistency: float = 0.0  # Soft judge↔grade agreement in [0, 1]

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
