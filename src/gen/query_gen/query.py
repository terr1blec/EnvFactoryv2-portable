from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Dict, List, Literal, Optional

from src.gen.task_contract import TaskSpec, load_task_spec

Message = Dict[str, object]
State = Dict[str, dict]

WORLD_CLOCK_FIELDS = ("current_time", "current_date")


@dataclass
class Event:
    description: str = ""
    scheduled_at: str = ""
    situation: str = "" # Private author account of the phase's complications and undone work
    public_input: str = "" # Literal next-request text, not an already-applied world effect

    def __post_init__(self):
        if not isinstance(self.public_input, str) or (self.public_input and not self.public_input.strip()):
            raise ValueError("Event.public_input must be empty or non-blank public text.")


@dataclass
class Phase:
    id: str = ""
    event: Event = field(default_factory=Event)

    status: Literal["pending", "done", "skipped"] = "pending"
    skip_reason: str = ""

    envs: List[str] = field(default_factory=list)
    goal_kind: Optional[Literal["audit_correct", "retrieve_explain", "conditional_decision", "plan_schedule", "create_build"]] = None
    goal_dependencies: Dict[str, str] = field(default_factory=dict)
    writing_style: Optional[Dict[str, str]] = None


@dataclass
class AdvanceRecord:
    target_phase_id: str = ""
    effective_at: str = ""
    calls: List[dict] = field(default_factory=list) # Tool calls that materialized the Event, replayable in order
    envs: List[str] = field(default_factory=list) # Existing environments changed by Advance
    seeded_envs: List[str] = field(default_factory=list) # Complete snapshots live in Turn.next_state
    seeded_state_sha256: Dict[str, str] = field(default_factory=dict)
    summary: str = "" # Advance's own account, including situation parts it could not materialize
    seed_manifest: List[dict] = field(default_factory=list) # Seed's checked complications in new environments
    advance_manifest: List[dict] = field(default_factory=list) # Advance's checked complications in existing environments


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
    owner: str = "" # Legacy: older construction judges routed a rejected reference; never read
    check_results: Dict[str, bool] = field(default_factory=dict)
    # Whole-request verdict beside the per-check labels; None when not asked
    request_satisfied: Optional[bool] = None
    request_gap: Dict[str, str] = field(default_factory=dict) # {quote, problem} when checks all pass but the request does not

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
    tool_calls: int = 0


@dataclass
class Task:
    query: str = ""

    candidate_index: int = 0
    covered: List[str] = field(default_factory=list) # Ids of the phases this task addresses
    spec: Optional[TaskSpec] = None
    validity_status: str = "pending"
    validity_evidence: str = ""
    # Construction evidence: exploration, tool calls, goal mapping, judges, qualification, or rejection
    construction: Dict[str, object] = field(default_factory=dict)
    reference: Optional[Attempt] = None # Executed and judged Propose plan

    grade_status: Literal["successful", "failed", "skipped", "infra_error"] = "skipped"
    grade_error: str = ""
    grade_fcn: str = ""
    # Retired with the heldout split; kept so qualification digests of resumed older tasks still verify
    grade_calibration_indices: List[int] = field(default_factory=list)
    grade_heldout_indices: List[int] = field(default_factory=list)
    grade_spec: Dict[str, object] = field(default_factory=dict)

    grade_trustworthy: Optional[bool] = None # None when skipped; otherwise whether GradeGen succeeded

    @property
    def solvable(self) -> bool:
        """Whether the public reference completed the reviewed task."""
        return (
            self.validity_status == "valid" and self.reference is not None
            and self.reference.judge.decision
        )


@dataclass
class Turn:
    start_time: str = ""
    end_time: str = "" # The advance's effective_at; equals start_time on the final turn
    init_state: State = field(default_factory=dict) # Carried state, including the previous advance's world events
    final_state: State = field(default_factory=dict)
    next_state: State = field(default_factory=dict)
    advance: Optional[AdvanceRecord] = None

    tasks: List[Task] = field(default_factory=list)
    best_task: Optional[Task] = None

    @property
    def current_task(self) -> Optional[Task]:
        """The most recent task."""
        return self.tasks[-1] if self.tasks else None


ADDED_FIELDS = {"request_satisfied", "request_gap"} # Judge fields older checkpoints lack; defaults apply


def _checkpoint_values(data: dict, model, *, nested: set[str] = frozenset()) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{model.__name__} checkpoint must be an object.")
    expected = {item.name for item in fields(model)}
    if not expected - ADDED_FIELDS <= set(data): # Keys from retired fields are ignored
        raise ValueError(
            f"{model.__name__} checkpoint must contain {sorted(expected - ADDED_FIELDS - set(data))}."
        )
    return {name: data[name] for name in expected - nested if name in data}


def load_phase(data: dict) -> Phase:
    """Load a Phase from a trusted checkpoint."""
    values = _checkpoint_values({"goal_kind": None, "goal_dependencies": {}, "writing_style": None, **data}, Phase, nested={"event"})
    phase = Phase(**values)
    phase.event = load_event(data["event"])
    return phase


def load_event(data: dict) -> Event:
    """Load the authored fields of one scheduled lifecycle event."""
    if not isinstance(data, dict):
        raise ValueError("Event checkpoint must be an object.")
    return Event(**_checkpoint_values({"public_input": "", **data}, Event))


def phase_public_input(scenario: Scenario | None, task: Task | None = None) -> str:
    """A task's covered phase is authoritative, including repairs after it was committed."""
    if scenario is None or not any(phase.event.public_input for phase in scenario.phases):
        return "" # Legacy no-input callers need no new phase identity.
    if task is not None:
        if len(task.covered) != 1:
            raise ValueError("Public input requires exactly one covered phase.")
        phase = next((phase for phase in scenario.phases if phase.id == task.covered[0]), None)
        if phase is None:
            raise ValueError(f"Unknown covered public input phase {task.covered[0]!r}.")
    else:
        phase = next(iter(scenario.pending_phases), None)
    return phase.event.public_input if phase is not None else ""


def _load_advance(data: dict) -> AdvanceRecord:
    # Checkpoints from before the Seed/Advance manifest carry neither field
    return AdvanceRecord(**_checkpoint_values({"seed_manifest": [], "advance_manifest": [], **data}, AdvanceRecord))


def _load_judge(data: dict) -> Judge:
    return Judge(**_checkpoint_values(data, Judge))


def _load_attempt(data: dict) -> Attempt:
    values = _checkpoint_values(data, Attempt, nested={"judge"})
    attempt = Attempt(**values)
    attempt.judge = _load_judge(data["judge"])
    return attempt


def _load_task(data: dict) -> Task:
    values = _checkpoint_values(data, Task, nested={"reference", "spec"})
    task = Task(**values)
    if data["spec"] is not None:
        task.spec = load_task_spec(data["spec"])
    if data["reference"] is not None:
        task.reference = _load_attempt(data["reference"])
    return task


def render_turns(turns: List[Turn]) -> str:
    """Render only the user-visible dialogue from committed turns."""
    blocks = []
    for i, turn in enumerate(turns):
        if not turn.best_task or not turn.best_task.reference:
            continue
        reply = next(
            (
                str(step.get("content") or "")
                for step in reversed(turn.best_task.reference.trajectory)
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
    values = _checkpoint_values(
        data,
        Turn,
        nested={"tasks", "best_task", "advance"},
    )
    turn = Turn(**values)
    if data["advance"] is not None:
        turn.advance = _load_advance(data["advance"])
    raw_tasks = data["tasks"]
    if not isinstance(raw_tasks, list):
        raise ValueError("Turn checkpoint tasks must be a list.")
    turn.tasks = [_load_task(item) for item in raw_tasks]
    indices = [task.candidate_index for task in turn.tasks]
    if any(type(index) is not int or index < 0 for index in indices) or len(set(indices)) != len(indices):
        raise ValueError("Turn checkpoint candidate indices must be unique non-negative integers.")
    raw_best = data["best_task"]
    if raw_best is not None:
        selected = _load_task(raw_best)
        if type(selected.candidate_index) is not int or selected.candidate_index < 0:
            raise ValueError("Turn checkpoint best_task needs a non-negative integer candidate index.")
        turn.best_task = next((task for task in turn.tasks if task.candidate_index == selected.candidate_index), selected)
        if turn.best_task != selected:
            raise ValueError("Turn checkpoint best_task conflicts with its candidate identity.")
    return turn


def load_scenario(data: dict) -> Scenario:
    """Load the nested lifecycle checkpoint schema."""
    values = _checkpoint_values(data, Scenario, nested={"phases", "turns"})
    if not isinstance(data["phases"], list) or not isinstance(data["turns"], list):
        raise ValueError("Scenario checkpoint phases and turns must be lists.")
    scenario = Scenario(
        **values,
        phases=[load_phase(item) for item in data["phases"]],
        turns=[load_turn(item) for item in data["turns"]],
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
        if item.goal_kind is not None:
            lines.append(f"  Supported goal kind: {item.goal_kind}. Work opportunity, not a prescribed task or answer.")
        for env, reason in item.goal_dependencies.items():
            lines.append(f"  Goal depends on {env}: {reason}")
    return "\n".join(lines) if lines else "No phases."
