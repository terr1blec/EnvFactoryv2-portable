from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Dict, List, Literal, Optional

from src.gen.task_contract import DesignNote, TaskCheck, TaskPredicate

Message = Dict[str, object]
State = Dict[str, dict]

WORLD_CLOCK_FIELDS = ("current_time", "current_date")


@dataclass
class Event:
    description: str = ""
    scheduled_at: str = ""


@dataclass
class Phase:
    id: str = ""
    event: Event = field(default_factory=Event)

    status: Literal["pending", "done", "skipped"] = "pending"
    skip_reason: str = ""

    envs: List[str] = field(default_factory=list)


@dataclass
class AdvanceRecord:
    target_phase_id: str = ""
    effective_at: str = ""
    calls: List[dict] = field(default_factory=list) # Tool calls that materialized the Event, replayable in order
    envs: List[str] = field(default_factory=list) # Existing environments changed by Advance
    seeded_envs: List[str] = field(default_factory=list) # Complete snapshots live in Turn.next_state
    seeded_state_sha256: Dict[str, str] = field(default_factory=dict)


@dataclass
class Scenario:
    """One planned lifecycle and the complete world state at its opening."""

    narrative: str = ""
    start_time: str = ""
    phases: List[Phase] = field(default_factory=list)
    state: State = field(default_factory=dict)
    seed_receipt: Dict[str, object] = field(default_factory=dict)
    turns: List[Turn] = field(default_factory=list)

    @property
    def end_time(self) -> str:
        """The time reached by the last committed turn."""
        return self.turns[-1].end_time if self.turns else self.start_time

    @property
    def final_state(self) -> State:
        """The state reached by the last committed turn."""
        if not self.turns:
            return self.state
        turn = self.turns[-1]
        return turn.next_state or turn.final_state

    @property
    def pending_phases(self) -> List[Phase]:
        """Phases still waiting to be reached."""
        return [item for item in self.phases if item.status == "pending"]

    def mark_done(self, phase_id: str) -> Phase:
        """Mark the single current Phase done."""
        phase = next(item for item in self.pending_phases if item.id == phase_id)
        phase.status = "done"
        return phase

    def block_pending(self, skip_reason: str) -> Optional[Phase]:
        """An ordered ladder cannot skip a rung: block every pending phase."""
        pending = self.pending_phases
        for item in pending:
            item.status = "skipped"
            item.skip_reason = skip_reason
        return pending[0] if pending else None


@dataclass
class Judge:
    decision: bool = False
    evidence: str = ""
    check_results: Dict[str, bool] = field(default_factory=dict)
    validity: str = "" # valid | defect | unverified; witness and reference audits only

    # Agent-as-Judge
    trajectory: List[Message] = field(default_factory=list)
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
    model_steps: int = 0
    tool_calls: int = 0
    effective_tool_calls: int = 0
    rejected_tool_calls: int = 0
    repeated_tool_calls: int = 0


@dataclass
class Task:
    query: str = ""

    evolve_step: int = 0
    covered: List[str] = field(default_factory=list) # Ids of the phases this task addresses
    design_note: Optional[DesignNote] = None
    witness: Optional[Attempt] = None
    validity_status: str = "pending"
    validity_evidence: str = ""
    # Construction evidence: sketch, decision, cases, qualification, or rejection
    construction: Dict[str, object] = field(default_factory=dict)
    reference: Optional[Attempt] = None # Author-guided proof of existence; never a learner sample

    grade_status: Literal["successful", "failed", "skipped"] = "skipped"
    grade_error: str = ""
    grade_fcn: str = ""
    grade_calibration_indices: List[int] = field(default_factory=list)
    grade_heldout_indices: List[int] = field(default_factory=list)
    grade_spec: Dict[str, object] = field(default_factory=dict)

    grade_trustworthy: Optional[bool] = None # None when skipped; otherwise whether GradeGen succeeded
    difficulty: Literal["", "easy", "medium", "high"] = ""

    @property
    def solvable(self) -> bool:
        """Whether there is a verified solution, independent of learner difficulty."""
        return (
            self.validity_status == "valid" and self.witness is not None
            and self.witness.judge.decision
        )


@dataclass
class Turn:
    start_time: str = ""
    end_time: str = "" # The advance's effective_at; equals start_time on the final turn
    init_state: State = field(default_factory=dict) # Carried state, including the previous advance's world events
    final_state: State = field(default_factory=dict)
    next_state: State = field(default_factory=dict)
    advance: Optional[AdvanceRecord] = None
    assistant_memory: List[dict] = field(default_factory=list)

    tasks: List[Task] = field(default_factory=list)
    best_task: Optional[Task] = None

    @property
    def current_task(self) -> Optional[Task]:
        """The most recent task."""
        return self.tasks[-1] if self.tasks else None


def load_authored_phase(data: dict, index: int) -> Phase:
    """Load model-authored fields without accepting runtime progress injection."""
    return Phase(
        id=f"phase_{index + 1}",
        event=load_event(data.get("event") or {}),
        envs=list(data.get("envs") or []),
    )


def load_phase(data: dict) -> Phase:
    """Load a Phase from a trusted checkpoint."""
    names = {f.name for f in fields(Phase)} - {"event"}
    phase = Phase(**{k: v for k, v in data.items() if k in names})
    phase.event = load_event(data.get("event") or {})
    return phase


def load_event(data: dict) -> Event:
    """Load the authored fields of one scheduled lifecycle event."""
    return Event(
        description=str(data.get("description") or "").strip(),
        scheduled_at=str(data.get("scheduled_at") or "").strip(),
    )


def _load_advance(data: dict) -> AdvanceRecord:
    names = {f.name for f in fields(AdvanceRecord)}
    return AdvanceRecord(**{k: v for k, v in data.items() if k in names})


def _load_judge(data: dict) -> Judge:
    names = {f.name for f in fields(Judge)}
    return Judge(**{k: v for k, v in data.items() if k in names})


def _load_attempt(data: dict) -> Attempt:
    names = {f.name for f in fields(Attempt)} - {"judge"}
    attempt = Attempt(**{k: v for k, v in data.items() if k in names})
    attempt.judge = _load_judge(data.get("judge") or {})
    return attempt


def _load_task(data: dict) -> Task:
    names = {f.name for f in fields(Task)} - {"witness", "reference", "design_note"}
    task = Task(**{k: v for k, v in data.items() if k in names})
    if data.get("design_note"):
        task.design_note = DesignNote(checks=[
            TaskCheck(
                **{
                    **item,
                    "predicates": [
                        TaskPredicate(**predicate)
                        for predicate in item.get("predicates", [])
                    ],
                }
            )
            for item in data["design_note"]["checks"]
        ])
    if data.get("witness"):
        task.witness = _load_attempt(data["witness"])
    if data.get("reference"):
        task.reference = _load_attempt(data["reference"])
    return task


def render_turns(turns: List[Turn]) -> str:
    """Render only the user-visible dialogue from committed turns."""
    blocks = []
    for i, turn in enumerate(turns):
        if not turn.best_task or not turn.best_task.witness:
            continue
        reply = next(
            (
                str(step.get("content") or "")
                for step in reversed(turn.best_task.witness.trajectory)
                if step.get("role") == "assistant" and step.get("content")
            ),
            "",
        )
        blocks.append(
            f"## Turn {i+1}\n"
            f"- [user] {turn.best_task.query}\n"
            f"- [assistant] {reply or 'No final reply.'}"
        )
    return "\n\n".join(blocks) if blocks else "No previous conversation."


def load_turn(data: dict) -> Turn:
    names = {f.name for f in fields(Turn)} - {"tasks", "best_task", "advance"}
    turn = Turn(**{k: v for k, v in data.items() if k in names})
    if data.get("advance") is not None:
        turn.advance = _load_advance(data["advance"])
    raw_tasks = data.get("tasks") or []
    turn.tasks = [_load_task(item) for item in raw_tasks]
    raw_best = data.get("best_task")
    if raw_best:
        turn.best_task = next(
            (task for raw, task in zip(raw_tasks, turn.tasks) if raw == raw_best),
            _load_task(raw_best),
        )
    return turn


def load_scenario(data: dict) -> Scenario:
    """Load the nested lifecycle checkpoint schema."""
    legacy = sorted({"seed_baseline", "seed_calls"} & set(data))
    if legacy:
        raise ValueError(
            "Legacy replay-based Seed checkpoint is not resumable; "
            f"found {', '.join(legacy)}. Regenerate it with a declarative Seed snapshot."
        )
    scenario = Scenario(
        narrative=data.get("narrative", ""),
        start_time=data.get("start_time", ""),
        phases=[load_phase(item) for item in data.get("phases", [])],
        state=data.get("state", {}),
        seed_receipt=data.get("seed_receipt", {}),
        turns=[load_turn(item) for item in data.get("turns", [])],
    )
    validate_scenario_progress(scenario)
    return scenario


def _event_time(value: str, phase_id: str) -> datetime:
    if not isinstance(value, str) or "T" not in value:
        raise ValueError(
            f"Phase {phase_id!r} Event scheduled_at must be a full ISO 8601 timestamp."
        )
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Phase {phase_id!r} has an invalid Event scheduled_at value."
        ) from exc


def compare_times(left: datetime, right: datetime) -> int:
    """Order two lifecycle times; a naive/aware mixture compares on wall-clock values."""
    if (left.tzinfo is None) != (right.tzinfo is None):
        left = left.replace(tzinfo=None)
        right = right.replace(tzinfo=None)
    return (left > right) - (left < right)


def validate_event_plan(phases: List[Phase], start_time: str) -> None:
    """Validate one entry Event per Phase and strictly increasing planned times."""
    if not phases:
        raise ValueError("A lifecycle needs at least one Phase.")
    previous = _event_time(start_time, phases[0].id)
    first = _event_time(phases[0].event.scheduled_at, phases[0].id)
    if compare_times(first, previous) != 0:
        raise ValueError("The first Phase Event must equal the Scenario start_time.")

    for index, phase in enumerate(phases):
        if not phase.event.description:
            raise ValueError(f"Phase {phase.id!r} needs a non-empty Event description.")
        current = _event_time(phase.event.scheduled_at, phase.id)
        if index and compare_times(current, previous) <= 0:
            raise ValueError(
                f"Phase {phase.id!r} Event must be later than the preceding Event."
            )
        previous = current


def validate_scenario_progress(scenario: Scenario) -> None:
    """Fail closed on malformed or partially committed lifecycle checkpoints."""
    if not 1 <= len(scenario.phases) <= 4:
        raise ValueError(
            f"A lifecycle must contain 1-4 phases; got {len(scenario.phases)}."
        )
    phase_ids = [phase.id for phase in scenario.phases]
    if not all(phase_ids) or len(set(phase_ids)) != len(phase_ids):
        raise ValueError("Phase ids must be non-empty and unique.")
    for previous, current in zip(scenario.phases, scenario.phases[1:]):
        if not set(previous.envs) <= set(current.envs):
            raise ValueError("Phase environments must grow monotonically.")
    strict_env_scope = scenario.seed_receipt.get("status") == "seeded"
    if (
        strict_env_scope
        and set(scenario.state) != set(scenario.phases[0].envs)
    ):
        raise ValueError(
            "Opening state environments must match the first phase exactly."
        )
    validate_event_plan(scenario.phases, scenario.start_time)

    statuses = [phase.status for phase in scenario.phases]
    invalid_statuses = sorted(set(statuses) - {"pending", "done", "skipped"})
    if invalid_statuses:
        raise ValueError(f"Invalid phase status values: {invalid_statuses}.")
    done_count = 0
    while done_count < len(statuses) and statuses[done_count] == "done":
        done_count += 1
    if any(status == "done" for status in statuses[done_count:]):
        raise ValueError("Done phases must form a contiguous prefix.")
    if any(status == "pending" for status in statuses[done_count:]) and any(
        status == "skipped" for status in statuses[done_count:]
    ):
        raise ValueError("A skipped lifecycle suffix cannot contain pending phases.")

    if len(scenario.turns) != done_count:
        raise ValueError(
            "Committed turns must correspond one-to-one with the done phase prefix."
        )
    expected_start = scenario.start_time
    for index, turn in enumerate(scenario.turns):
        phase = scenario.phases[index]
        if strict_env_scope and set(turn.init_state) != set(phase.envs):
            raise ValueError(
                f"Turn {index} state environments do not match phase {phase.id!r}."
            )
        start = _event_time(turn.start_time, phase.id)
        if compare_times(start, _event_time(expected_start, phase.id)) != 0:
            raise ValueError(
                f"Turn {index} start_time does not match the lifecycle boundary."
            )
        covered = (turn.best_task.covered if turn.best_task else [])
        if covered != [phase.id]:
            raise ValueError(
                f"Turn {index} must cover exactly phase {phase.id!r}."
            )
        expected_target = (
            scenario.phases[index + 1].id
            if index + 1 < len(scenario.phases)
            else None
        )
        if expected_target is None:
            if turn.advance is not None:
                raise ValueError("The final Turn cannot carry an advance record.")
        elif turn.advance is None:
            if scenario.phases[index + 1].status != "skipped":
                raise ValueError(
                    f"Turn {index} is missing the advance into Phase {expected_target!r}."
                )
        elif (
            turn.advance.target_phase_id != expected_target
            or not turn.advance.effective_at
            or not isinstance(turn.advance.calls, list)
        ):
            raise ValueError(f"Turn {index} carries an invalid advance record.")
        expected_envs = (
            scenario.phases[index + 1].envs
            if turn.advance is not None
            else phase.envs
        )
        if strict_env_scope and set(turn.next_state) != set(expected_envs):
            raise ValueError(
                f"Turn {index} next_state environments do not match its boundary."
            )
        expected_end = turn.advance.effective_at if turn.advance is not None else turn.start_time
        end = _event_time(turn.end_time, phase.id)
        if compare_times(end, _event_time(expected_end, phase.id)) != 0:
            raise ValueError(
                f"Turn {index} end_time does not match its Advance boundary."
            )
        expected_start = turn.end_time


def render_ladder(scenario: Scenario) -> str:
    """Render phase events and progress without pre-authoring task goals."""
    lines = []
    now_marked = False
    for item in scenario.phases:
        event = f"{item.event.scheduled_at}: {item.event.description}"
        if item.status == "done":
            lines.append(f"[done]    {item.id} | {event}")
        elif item.status == "skipped":
            lines.append(f"[skipped] {item.id} | {event}")
        elif not now_marked:
            lines.append(f">> NOW    {item.id} | {event}")
            now_marked = True
        else:
            lines.append(f"[future]  {item.id} | {event}")
    return "\n".join(lines) if lines else "No phases."
