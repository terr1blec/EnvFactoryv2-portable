from dataclasses import dataclass, field
from typing import Dict, List, Optional

Message = Dict[str, object]
State = Dict[str, dict]


@dataclass
class Attempt:
    trajectory: List[Message] = field(default_factory=list)
    final_state: State = field(default_factory=dict)
    state_diff: str = ""
    llm_judge_decision: bool = False
    rubric_fcn_decision: Optional[bool] = None


@dataclass
class Task:
    query: str = ""
    goals: str = ""
    answer: str = ""

    evolve_step: int = 0
    mode: str = "propose"

    attempts: List[Attempt] = field(default_factory=list)
    best_attempt: Optional[Attempt] = None
    acc: float = 0.0

    rubric: str = ""
    rubric_acc: float = 0.0

    @property
    def successful_attempts(self) -> List[Attempt]:
        """Attempts the evaluator judged correct."""
        return [a for a in self.attempts if a.llm_judge_decision]

    @property
    def solvable(self) -> bool:
        """Whether the evaluator judged any attempt correct."""
        return any(a.llm_judge_decision for a in self.attempts)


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
