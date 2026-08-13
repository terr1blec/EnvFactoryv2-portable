from dataclasses import dataclass, field, fields
from typing import Dict, List, Literal, Optional

from src.utils.parser import truncate

Message = Dict[str, object]
State = Dict[str, dict]


@dataclass
class TodoItem:
    id: str = ""
    goal: str = ""

    status: Literal["pending", "done", "skipped"] = "pending"
    skip_reason: str = ""

    matched: Optional[bool] = None
    envs: List[str] = field(default_factory=list)
    gap: str = ""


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
    judge: Judge = field(default_factory=Judge)
    grade_score: Optional[float] = None
    grade_success: Optional[bool] = None
    grade_report: Dict[str, object] = field(default_factory=dict)


@dataclass
class Task:
    query: str = ""
    rubric_draft: str = "" # Draft grading rubric proposed by the EvolveAgent

    evolve_step: int = 0
    mode: str = "propose"
    covered: List[str] = field(default_factory=list) # Ids of the todo items this task addresses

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
    grade_trustworthy: Optional[bool] = None # Whether the kept grade function cleared every gate
    grade_defect_count: Optional[int] = None # Findings against the kept round, for best-round ranking
    grade_prev_vectors: Dict[str, list] = field(default_factory=dict) # Last audited round's per-subgoal outcome vectors
    grade_prev_flagged: List[str] = field(default_factory=list) # Check ids the last audit told the writer to change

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
    init_state: State = field(default_factory=dict) # Carried state, including the previous advance's world events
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


def pending_todos(todo_list: List[TodoItem]) -> List[TodoItem]:
    """The todo items still waiting to be turned into a turn, in list order."""
    return [item for item in todo_list if item.status == "pending"]


def mark_covered_done(todo_list: List[TodoItem], covered: List[str]) -> List[TodoItem]:
    """Mark the given pending todo items done after a turn commits."""
    by_id = {item.id: item for item in pending_todos(todo_list)}
    resolved = [by_id[i] for i in covered if i in by_id]
    for item in resolved:
        item.status = "done"
    return resolved


def skip_pending(todo_list: List[TodoItem], skip_reason: str, ids: Optional[List[str]] = None) -> Optional[TodoItem]:
    """Mark the given pending todo items (or the first one) skipped so the chain can move past them."""
    pending = pending_todos(todo_list)
    if not pending:
        return None
    by_id = {item.id: item for item in pending}
    targets = [by_id[i] for i in (ids or []) if i in by_id] or pending[:1]
    for item in targets:
        item.status = "skipped"
        item.skip_reason = skip_reason
    return targets[0]


def load_todo_item(data: dict) -> TodoItem:
    """Build a TodoItem from a saved checkpoint, ignoring fields the schema no longer carries."""
    names = {f.name for f in fields(TodoItem)}
    return TodoItem(**{k: v for k, v in data.items() if k in names})


def render_todo_status(todo_list: List[TodoItem]) -> str:
    """Render the whole todo list with per-item ids and status."""
    if not todo_list:
        return "No todo items."
    lines = []
    for item in todo_list:
        reason = f" — {item.skip_reason}" if item.status == "skipped" and item.skip_reason else ""
        lines.append(f"- [{item.status}] {item.id}: {item.goal}{reason}")
    return "\n".join(lines)


def render_progress(turns: List[Turn], max_len: int = 1024) -> str:
    """Render a compact per-turn summary of what a chain has accomplished so far."""
    blocks = []
    for i, turn in enumerate(turns):
        attempt = turn.best_task.best_attempt if turn.best_task else None
        reply = next(
            (step["content"] for step in reversed(attempt.trajectory)
             if step.get("role") == "assistant" and step.get("content")),
            "",
        ) if attempt else ""
        highlights = "\n".join((attempt.state_diff if attempt else "").splitlines()[:20])
        blocks.append(
            f"## Turn {i+1}\n"
            f"- Request: {turn.best_task.query if turn.best_task else ''}\n"
            f"- Outcome: {truncate(reply, max_len)}\n"
            f"- State changes:\n{highlights or 'No environment state changed.'}"
        )
    return "\n\n".join(blocks) if blocks else "No turns completed yet."
