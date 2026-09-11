import asyncio
import json
import math
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
from src.gen.task_contract import (
    parse_design_note,
    render_design_note,
    validate_check_results,
)
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import normalize_trajectory
from src.gen.grade_gen.state import (
    last_payload,
    render_state_diff,
    select_calibration_trials,
    select_evidence_envs,
)
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from src.utils.parser import truncate
from src.gen.query_gen.instructions import (
    get_judge_agent_instructions,
    get_solve_agent_instructions,
    get_world_agent_instructions,
)
from src.gen.query_gen.complexity import canonical_arguments, measure_trajectory
from src.gen.query_gen.query import (
    AdvanceRecord,
    Phase,
    Scenario,
    Task,
    Turn,
    Attempt,
    load_scenario,
    render_ladder,
    render_turns,
    validate_scenario_progress,
)
from src.gen.query_gen.prompts import (
    ADVANCE_AGENT_PROMPT,
    ADVANCE_AGENT_USER_PROMPT,
    EVOLVE_CONTEXT_USER_PROMPT,
    EVOLVE_PROPOSE_USER_PROMPT,
    EVOLVE_MUTATE_USER_PROMPT,
    EVOLVE_REPAIR_USER_PROMPT,
    PROPOSE_AGENT_PROMPT,
    REPAIR_AGENT_PROMPT,
    MUTATE_AGENT_PROMPT,
    SOLVE_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT, JUDGE_AGENT_USER_PROMPT,
    CHECK_RESULTS_PROMPT,
    WITNESS_AUDIT_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)


class QueryGenState(Enum):
    Proposing = "propose"
    Repairing = "repair"
    Mutating = "mutate"
    Witnessing = "witness"
    Solving = "solve"
    Settling = "settle"
    Terminated = "terminate"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    judge_model: str = "deepseek"
    advance_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3

    # Solve and trajectory hygiene
    pass_k: int = 8
    max_tool_response_len: int = 1024
    max_interaction_steps: int = 50 # Tool rounds per Solve, Judge, or Advance run
    max_repeated_results: int = 3 # Identical call/result triples tolerated before the futility fuse warns; 2x hard-stops the attempt
    max_required_steps: int = 30

    # Difficulty evolution
    max_candidates: int = 3 # Includes the opening proposal; never reset by apparent progress
    difficulty_min: float = 0.25
    difficulty_max: float = 0.75
    mutate_max_tokens: int = 24576

    # File management
    environment_config_path: str = "config/environment_config.json"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()

        positive = {
            "max_interaction_steps": self.max_interaction_steps,
            "pass_k": self.pass_k,
            "max_candidates": self.max_candidates,
            "mutate_max_tokens": self.mutate_max_tokens,
        }
        for name, value in positive.items():
            if value < 1:
                raise ValueError(f"{name} must be positive.")
        if self.max_repeated_results < 1:
            raise ValueError("max_repeated_results must be positive.")
        if not 0 < self.difficulty_min <= self.difficulty_max < 1:
            raise ValueError("Difficulty band must satisfy 0 < difficulty_min <= difficulty_max < 1.")
        first_accepted = math.ceil(self.pass_k * self.difficulty_min)
        last_accepted = math.floor(self.pass_k * self.difficulty_max)
        if first_accepted > last_accepted:
            raise ValueError(
                "Difficulty band contains no attainable judge accuracy for pass_k."
            )
        if not (
            1 <= self.max_required_steps <= self.max_interaction_steps
        ):
            raise ValueError(
                "Step budgets must satisfy "
                "1 <= max_required_steps <= max_interaction_steps."
            )
        self.environment_config_path = Path(self.environment_config_path)
        self.save_folder = Path(self.save_folder)
        self.save_folder.mkdir(parents=True, exist_ok=True)


@dataclass
class QueryGenContext:
    config: QueryGenConfig
    id: str

    # Lifecycle
    status: str = "pending"  # pending -> generating -> finalized
    outcome: Optional[str] = None
    error: Optional[str] = None

    # Scenario chain
    persona: str = ""
    scenarios: List[Scenario] = field(default_factory=list)

    # Envs
    planning_envs: List[str] = field(default_factory=list)
    envs: List[str] = field(default_factory=list)
    assistant_tools: List[dict] = field(default_factory=list)
    assistant_prompt: str = ""
    judge_prompt: str = ""
    world_prompt: str = "" # System prompt of the agent authoring the world (Seed or Advance), with its tools

    # In-progress turn; committed turns belong to their Scenario.
    current_turn: Optional[Turn] = None

    # Memory
    assistant_memory: List = field(default_factory=list)

    @property
    def current_scenario(self) -> Optional[Scenario]:
        return self.scenarios[-1] if self.scenarios else None

    @property
    def turns(self) -> List[Turn]:
        """All committed turns in scenario order."""
        return [turn for scenario in self.scenarios for turn in scenario.turns]

    @property
    def phases(self) -> List[Phase]:
        """All planned phases in scenario order."""
        return [item for scenario in self.scenarios for item in scenario.phases]

    @property
    def init_state(self) -> Dict[str, dict]:
        """The current scenario's opening state."""
        return self.current_scenario.state if self.current_scenario else {}

    @property
    def final_state(self) -> Dict[str, dict]:
        """The latest committed state in the chain."""
        return self.current_scenario.final_state if self.current_scenario else {}

    @property
    def current_time(self) -> str:
        """The current turn's opening time, or the latest scenario time."""
        if self.current_turn is not None:
            return self.current_turn.start_time
        return self.current_scenario.end_time if self.current_scenario else ""

    def start_turn(self) -> Turn:
        """Create or return the in-progress turn for the current scenario."""
        if self.current_turn is not None:
            return self.current_turn
        scenario = self.current_scenario
        assert scenario is not None, "QueryGen requires a current Scenario."
        self.current_turn = Turn(
            start_time=scenario.end_time,
            init_state=deepcopy(scenario.final_state),
        )
        return self.current_turn

    def commit_turn(self) -> Turn:
        """Commit the selected task and its state to the current scenario."""
        turn = self.current_turn
        assert turn is not None, "No current Turn to commit."
        assert turn.best_task and turn.best_task.best_attempt, (
            "A committed Turn requires a selected Task and Attempt."
        )
        turn.final_state = deepcopy(turn.best_task.best_attempt.final_state)
        if not turn.next_state:
            turn.next_state = deepcopy(turn.final_state)
        if not turn.end_time:
            turn.end_time = turn.start_time
        self.current_scenario.turns.append(turn)
        self.current_scenario.mark_done(turn.best_task.covered[0])
        self.current_turn = None
        return turn


def _parse_judge_verdict(output: dict) -> Tuple[bool, str]:
    """Parse the Judge contract without turning malformed output into a false verdict."""
    raw_decision = last_payload(output.get("decision"))
    if isinstance(raw_decision, bool):
        decision = raw_decision
    else:
        assert isinstance(raw_decision, str), (
            "<decision> must be exactly true or false."
        )
        normalized = raw_decision.strip().lower()
        assert normalized in {"true", "false"}, (
            "<decision> must be exactly true or false."
        )
        decision = normalized == "true"

    evidence = last_payload(output.get("evidence"))
    assert isinstance(evidence, str) and evidence.strip(), (
        "<evidence> must be a non-empty string."
    )
    return decision, evidence.strip()


def _tool_call_key(name: str, arguments, result: str) -> Tuple[str, str, str]:
    """Return a stable key for detecting an exactly repeated tool call."""
    return name, canonical_arguments(arguments), result


def _valid_judged_attempts(task: Task) -> List[Tuple[int, Attempt]]:
    """Return attempts with an actual Judge verdict, preserving global indices."""
    invalid_reasons = {"error", "missing_verdict"}
    return [
        (index, attempt)
        for index, attempt in enumerate(task.attempts)
        if attempt.judge.termination_reason not in invalid_reasons
    ]


_JUDGE_MAX_TOKENS = 32768


def _normalized(text: object) -> str:
    """Whitespace-insensitive text for the "changed nothing" checks."""
    return " ".join(str(text).split())


def _check_obligation(check) -> tuple[str, str, str, str]:
    """Conservative obligation signature, excluding quotations and grounding details."""
    return (
        check.kind,
        _normalized(check.outcome),
        _normalized(check.expected),
        _normalized(check.failure),
    )


_STATE_MAX_STR = 120 # Longest string body shown in Evolve prompts
_STATE_MAX_ROWS = 30 # Rows shown per table; the rest are listed by key
_STATE_MAX_NESTED = 200 # Longest inline JSON for a nested field value


def _compact_state(value, depth: int = 0):
    """Prune a state for prompts: long strings and nested field values truncated, big tables cut to their first rows."""
    if isinstance(value, str):
        return truncate(value, _STATE_MAX_STR)
    if depth >= 4 and isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
        return truncate(text, _STATE_MAX_NESTED) if len(text) > _STATE_MAX_NESTED else value
    if isinstance(value, dict):
        items = list(value.items())
        pruned = {key: _compact_state(item, depth + 1) for key, item in items[:_STATE_MAX_ROWS]}
        if len(items) > _STATE_MAX_ROWS:
            pruned["..."] = f"{len(items) - _STATE_MAX_ROWS} more rows: " + ", ".join(
                str(key) for key, _ in items[_STATE_MAX_ROWS:]
            )
        return pruned
    if isinstance(value, list):
        pruned = [_compact_state(item, depth + 1) for item in value[:_STATE_MAX_ROWS]]
        if len(value) > _STATE_MAX_ROWS:
            pruned.append(f"... {len(value) - _STATE_MAX_ROWS} more items")
        return pruned
    return value


def render_state(state: dict) -> str:
    """Render an Environment State for Evolve prompts; citation paths into the shown rows stay valid."""
    return json.dumps(_compact_state(state), ensure_ascii=False, indent=2)


class QueryGen(Gen):
    def __init__(
        self,
        config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
        tool_manager: Optional[ToolManager] = None,
    ):
        self.tool_manager = tool_manager or ToolManager(str(config.environment_config_path))
        super().__init__(config)
        # Lazy import avoids query_gen package initialization cycling through runtime.
        from src.gen.lifecycle import LifecycleRuntime
        self.lifecycle_runtime = LifecycleRuntime(self.tool_manager)
        self.grade_gen = GradeGen(grade_gen_config)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.evolve_model = self._load_model(self.config.evolve_model, replay_reasoning=False)
        self.solve_model = self._load_model(self.config.solve_model)
        self.judge_model = self._load_model(self.config.judge_model)
        self.advance_model = self._load_model(self.config.advance_model, replay_reasoning=False)
        # Verdicts are short (p99 under 10k tokens); the cap bounds a degenerate completion
        self.judge_model_settings = self._load_model_setting(max_tokens=min(self.config.max_tokens, _JUDGE_MAX_TOKENS))
        self.mutate_model_settings = self._load_model_setting(
            max_tokens=min(self.config.max_tokens, self.config.mutate_max_tokens)
        )

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.propose_agent = Agent(
            name="ProposeAgent",
            model=self.evolve_model,
            model_settings=self.model_settings,
            instructions=PROPOSE_AGENT_PROMPT,
        )
        self.repair_agent = Agent(
            name="RepairAgent",
            model=self.evolve_model,
            model_settings=self.model_settings,
            instructions=REPAIR_AGENT_PROMPT,
        )
        self.mutate_agent = Agent(
            name="MutateAgent",
            model=self.evolve_model,
            model_settings=self.mutate_model_settings,
            instructions=MUTATE_AGENT_PROMPT,
        )
        self.solve_agent = Agent(
            name="SolveAgent",
            model=self.solve_model,
            model_settings=self.model_settings,
            instructions=get_solve_agent_instructions,
        )
        self.judge_agent = Agent(
            name="JudgeAgent",
            model=self.judge_model,
            model_settings=self.judge_model_settings,
            instructions=get_judge_agent_instructions,
        )
        self.advance_agent = Agent(
            name="AdvanceAgent",
            model=self.advance_model,
            model_settings=self.model_settings,
            instructions=get_world_agent_instructions,
        )

    def _active_envs(self, context: QueryGenContext) -> List[str]:
        """The envs visible this turn: the monotonically growing union of phases up to the
        current one, so a turn cannot solve ahead with tools it has not earned while earlier
        artifacts stay reachable."""
        scenario = context.current_scenario
        if not scenario or not scenario.phases:
            return context.envs
        boundary = next(
            (i for i, item in enumerate(scenario.phases) if item.status == "pending"),
            len(scenario.phases) - 1,
        )
        unlocked = {env for item in scenario.phases[: boundary + 1] for env in item.envs}
        return [env for env in context.envs if env in unlocked]

    def _prepare_context(self, context: QueryGenContext) -> None:
        """Get assistant tools and system prompt from the currently unlocked environments."""
        tools = self.tool_manager.filter_tools(self._active_envs(context))
        context.assistant_tools = tools
        context.assistant_prompt = self.template.build_system(SOLVE_AGENT_PROMPT, tools)
        context.judge_prompt = self.template.build_system(JUDGE_AGENT_PROMPT, tools)

    def _format_trajectory(self, trajectory: List[dict]) -> str:
        """Render a complete trajectory with truncation, collapsing identical repeated steps."""
        lines = []
        max_len = self.config.max_tool_response_len
        trajectory = trajectory[1:] if trajectory[0]["role"] == "user" else trajectory
        seen: Dict[tuple, int] = {}
        omitted = 0
        for i, step in enumerate(trajectory):
            role, content, tools = step["role"], step["content"], step.get("tools", [])
            content = truncate(content, max_len)
            tools = "\n".join(
                truncate(
                    item if isinstance(item, str) else json.dumps(
                        item, ensure_ascii=False, default=str,
                    ),
                    max_len,
                )
                for item in tools
            )
            count = seen[(role, content, tools)] = seen.get((role, content, tools), 0) + 1
            if count > 2: # An identical step carries no new information beyond its second occurrence
                omitted += 1
                if count == 3:
                    lines.append(f"- {i+1}. [{role}] (identical to an earlier step; further repeats omitted)")
                continue
            lines.append(f"- {i+1}. [{role}] {content}\n{tools}")
        if omitted:
            lines.append(f"- ... {omitted} repeated step(s) omitted in total.")

        return "\n".join(lines)

    def _gate_reason(self, attempt: Attempt) -> str:
        """Why an attempt cannot be the exported gold, or empty when it can."""
        if attempt.judge.termination_reason in {"error", "missing_verdict"}:
            return "no judge verdict"
        if not attempt.judge.decision:
            return "judged incorrect"
        if attempt.termination_reason != "assistant_final":
            return f"no final reply ({attempt.termination_reason})"
        return ""

    def _render_mutation_feedback(self, task: Task) -> str:
        """Expose outcome metrics and every correct attempt's tool sequence without leaking attempt-created facts."""
        rows = []
        for index, attempt in _valid_judged_attempts(task):
            rows.append(
                f"- Attempt {index}: "
                f"judge={'correct' if attempt.judge.decision else 'incorrect'}, "
                f"gate={self._gate_reason(attempt) or 'eligible'}, "
                f"termination={attempt.termination_reason or 'unknown'}, "
                f"steps={attempt.effective_tool_calls}, "
                f"rejected={attempt.rejected_tool_calls}, "
                f"repeated={attempt.repeated_tool_calls}, "
                f"rounds={attempt.model_steps}"
            )
            if attempt.judge.decision:
                names = [
                    call["name"]
                    for step in attempt.trajectory if step.get("role") == "assistant"
                    for call in step.get("tools") or []
                ]
                rows.append("  tools: " + (" -> ".join(names) or "none"))
        return "\n".join(rows) if rows else "No valid judged attempts."

    def _render_turns(self, turns: List[Turn]) -> str:
        return render_turns(turns)

    def _render_evidence_history(self, turns: List[Turn]) -> str:
        """Render full committed trajectories for agents that verify process evidence."""
        blocks = [
            f"## Turn {i+1}\n- [user] {turn.best_task.query}\n"
            f"{self._format_trajectory(turn.best_task.best_attempt.trajectory)}"
            for i, turn in enumerate(turns)
            if turn.best_task and turn.best_task.best_attempt
        ]
        return "\n\n".join(blocks) if blocks else "No previous conversation."

    @retry("propose_agent")
    async def propose(self, context: QueryGenContext) -> QueryGenState:
        """Invent the turn's opening request for the current phase."""
        return await self._evolve(
            context, mode="propose", agent=self.propose_agent,
        )

    async def repair(self, context: QueryGenContext) -> QueryGenState:
        """Re-ground the current unsolvable request without trivializing it."""
        try:
            return await self._repair(context)
        except ModelOutputError as e:
            turn = context.current_turn
            task = turn.current_task
            if task is not None:
                turn.tasks.append(Task(
                    query=task.query,
                    evolve_step=len(turn.tasks),
                    mode="repair",
                    covered=list(task.covered),
                    validity_status="unverified",
                    quality_status="unverified",
                    validity_evidence=str(e),
                ))
            self.logger.logger.warning("⚠️ Repair abandoned, settling the turn: %s", e)
            return QueryGenState.Settling

    @retry("repair_agent")
    async def _repair(self, context: QueryGenContext) -> QueryGenState:
        return await self._evolve(
            context, mode="repair", agent=self.repair_agent,
        )

    async def mutate(self, context: QueryGenContext) -> QueryGenState:
        """Harden the current too-easy request while keeping it solvable."""
        try:
            return await self._mutate(context)
        except ModelOutputError as e:
            # A mutation that never validated leaves the solved parent as the turn's hardest task
            turn = context.current_turn
            parent = turn.best_task
            turn.tasks.append(Task(
                query=parent.query, evolve_step=len(turn.tasks), mode="mutate",
                covered=list(parent.covered), validity_status="unverified",
                quality_status="unverified", validity_evidence=str(e),
            ))
            self.logger.logger.warning("⚠️ Mutation abandoned, settling the turn: %s", e)
            return QueryGenState.Settling

    @retry("mutate_agent", max_retries=1)
    async def _mutate(self, context: QueryGenContext) -> QueryGenState:
        return await self._evolve(
            context, mode="mutate", agent=self.mutate_agent,
        )

    async def _evolve(
        self,
        context: QueryGenContext,
        *,
        mode: str,
        agent: Agent,
    ) -> QueryGenState:
        """Co-author a query and checks against an immutable turn snapshot."""
        turn = context.start_turn()
        if len(turn.tasks) >= self.config.max_candidates:
            return QueryGenState.Settling
        task = turn.best_task if mode == "mutate" else turn.current_task
        if mode == "mutate":
            assert task is not None and task.solvable, "Mutation requires a retained valid parent."
        if mode == "repair":
            assert task is not None and task.validity_status == "defect", (
                "Repair requires a demonstrated authoring defect, not a low pass rate."
            )
        evolve_step = len(turn.tasks)
        if mode == "propose":
            # A new turn may unlock the next phase's environments
            self._prepare_context(context)

        turn_idx = len(context.turns)
        active = set(self._active_envs(context))
        init_state = {
            env: state
            for env, state in turn.init_state.items()
            if env in active
        }
        history = self._render_turns(context.turns)
        pending = context.current_scenario.pending_phases
        assert pending, f"{mode} requires a pending phase."

        def build_prompt() -> str:
            # Locked envs pass through the turn untouched and un-rendered
            shared_context = EVOLVE_CONTEXT_USER_PROMPT.format(
                scenario=context.current_scenario.narrative,
                ladder=render_ladder(context.current_scenario),
                clock=context.current_time or "unspecified",
                event=pending[0].event.description,
                tools=render_tools(context.assistant_tools, mode="md"),
                init_state=render_state(init_state),
                history=history,
                seed_notes=json.dumps(
                    {
                        env: note
                        for env, note in context.current_scenario.seed_notes.items()
                        if env in active or env == "world"
                    },
                    ensure_ascii=False,
                ),
            )
            if mode == "propose":
                return EVOLVE_PROPOSE_USER_PROMPT.format(
                    context=shared_context,
                    max_required_steps=self.config.max_required_steps,
                )
            if mode == "repair":
                return EVOLVE_REPAIR_USER_PROMPT.format(
                    context=shared_context,
                    query=task.query,
                    design_note=render_design_note(task.design_note),
                    defect=task.validity_evidence,
                    max_required_steps=self.config.max_required_steps,
                )
            valid_attempts = _valid_judged_attempts(task)
            return EVOLVE_MUTATE_USER_PROMPT.format(
                context=shared_context,
                query=task.query,
                design_note=render_design_note(task.design_note),
                revisions="\n".join(
                    f"- {item.evolve_step}: {item.query}\n"
                    f"  validity={item.validity_status}, accuracy={item.judge_acc}, "
                    f"checks={render_design_note(item.design_note)}"
                    for item in turn.tasks if item is not task
                ) or "None",
                n_correct=sum(
                    attempt.judge.decision for _, attempt in valid_attempts
                ),
                n_total=len(valid_attempts),
                feedback=self._render_mutation_feedback(task),
                separating=", ".join(task.separating_checks) or "None",
                max_required_steps=self.config.max_required_steps,
            )

        # Each revision gets an independent session; retries reuse that session.
        output_json = await self._run_stage(
            agent,
            id=context.id,
            sub_id=f"{agent.name}:{turn_idx}:{evolve_step}",
            mailbox_sub_id=agent.name,
            context=context,
            tags=(),
            build_prompt=build_prompt,
        )
        covered = [pending[0].id]
        if "blocked" in output_json:
            turn.tasks.append(Task(
                query=task.query if task else "", evolve_step=evolve_step, mode=mode,
                covered=covered, quality_status="blocked",
                validity_evidence=str(output_json["blocked"]),
            ))
            self.logger.logger.info("Authoring blocked: %s", output_json["blocked"])
            return QueryGenState.Settling
        query = output_json.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ModelOutputValidationError(
                "Return <query> and <design_note>, or <blocked>."
            )
        query = query.strip()
        note = parse_design_note(output_json.get("design_note"), query=query, state=init_state)
        if mode in {"mutate", "repair"} and task.design_note:
            before = {check.id: check for check in task.design_note.checks}
            after = {check.id: check for check in note.checks}
            changed = {
                key
                for key in before.keys() & after.keys()
                if _check_obligation(after[key]) != _check_obligation(before[key])
            }
            added = after.keys() - before.keys()
            removed = before.keys() - after.keys()
            if _normalized(query) == _normalized(task.query):
                raise ModelOutputValidationError(
                    f"{mode.title()} must update the query."
                )
            if mode == "mutate":
                if removed or len(changed | added) != 1:
                    raise ModelOutputValidationError(
                        "Mutation must preserve every parent check and add or strengthen exactly one."
                    )
            elif added or len(changed | removed) > 1:
                raise ModelOutputValidationError(
                    "Repair may change or remove at most one defective check and must preserve all others."
                )
        turn.tasks.append(Task(
            query=query,
            evolve_step=evolve_step,
            mode=mode,
            covered=covered,
            design_note=note,
        ))
        return QueryGenState.Witnessing

    def _next_candidate(self, turn: Turn) -> QueryGenState:
        if len(turn.tasks) >= self.config.max_candidates:
            return QueryGenState.Settling
        if turn.current_task.validity_status == "defect":
            return QueryGenState.Repairing
        if turn.best_task is not None:
            return QueryGenState.Mutating if turn.best_task.quality_status == "too_easy" else QueryGenState.Settling
        return QueryGenState.Proposing

    @staticmethod
    def _make_attempt(result: tuple, initial_state: dict) -> Attempt:
        trajectory, final_state, termination_reason = result
        return Attempt(
            trajectory=trajectory, final_state=final_state,
            state_diff=render_state_diff(initial_state, final_state),
            termination_reason=termination_reason,
            **asdict(measure_trajectory(trajectory)),
        )

    async def witness(self, context: QueryGenContext) -> QueryGenState:
        """One independent low-temperature solve, without private note or state in its input."""
        turn = context.current_turn
        task = turn.current_task
        prefix = f"{len(context.turns)}:{task.evolve_step}:witness"
        task.witness = self._make_attempt(
            await self._solve_one(context, -1, sub_id=f"{self.solve_agent.name}:{prefix}", witness=True),
            turn.init_state,
        )
        try:
            await self._judge_one(
                context, -1, sub_id=f"{self.judge_agent.name}:{prefix}",
                attempt=task.witness, witness=True,
            )
        except Exception as exc:
            task.witness.judge.termination_reason = "error"
            task.validity_status = "unverified"
            task.validity_evidence = f"Witness verification failed: {exc}"
        else:
            task.validity_status = task.witness.judge.validity
            task.validity_evidence = task.witness.judge.evidence
            if self._gate_reason(task.witness) and task.validity_status == "valid":
                task.validity_status = "unverified"
        self.logger.logger.info(
            "Witness %s | candidate %d | %s",
            task.validity_status, task.evolve_step, task.validity_evidence,
        )
        if task.validity_status == "valid":
            return QueryGenState.Solving
        task.quality_status = "invalid" if task.validity_status == "defect" else "unverified"
        return self._next_candidate(turn)

    async def solve(self, context: QueryGenContext) -> QueryGenState:
        """Solve the current task k times, judge each attempt, and select a gold attempt if solvable."""
        turn = context.current_turn
        task = turn.current_task
        turn_idx = len(context.turns)
        if task.design_note and task.validity_status != "valid":
            raise ValueError("A design-note task needs a verified witness before sampling.")

        # Solve the task
        results = await asyncio.gather(
            *(self._solve_one(context, k, sub_id=f"{self.solve_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
            for k in range(self.config.pass_k))
        )
        task.attempts = [self._make_attempt(result, turn.init_state) for result in results]

        # Judge every attempt with the dynamic Agent-as-Judge
        judge_results = await asyncio.gather(
            *(self._judge_one(context, k, sub_id=f"{self.judge_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
            for k in range(len(task.attempts))),
            return_exceptions=True,
        )

        # Mark the failed judge
        judge_errors = [(k, r) for k, r in enumerate(judge_results) if isinstance(r, Exception)]
        for k, _ in judge_errors:
            task.attempts[k].judge.termination_reason = "error"
        if judge_errors:
            self.logger.logger.warning(
                "⚠️ %d/%d judge calls failed after retries (first error: %s)", len(judge_errors), len(task.attempts), judge_errors[0][1],
            )

        valid_judgments = _valid_judged_attempts(task)
        if not valid_judgments:
            raise RuntimeError("No JudgeAgent call produced a valid verdict.")
        valid_attempts = [attempt for _, attempt in valid_judgments]
        task.judge_acc = (
            sum(a.judge.decision for a in valid_attempts) / len(valid_attempts)
        )
        self.logger.logger.info(
            "🎯 Judge Accuracy: %.2f (%d/%d) | Evolve Step %d",
            task.judge_acc,
            sum(a.judge.decision for a in valid_attempts),
            len(valid_attempts),
            task.evolve_step,
        )

        self._assess_task_quality(task)
        parent = turn.best_task
        keep = task.best_attempt is not None
        if parent is not None:
            keep = keep and self.config.difficulty_min <= task.judge_acc < parent.judge_acc
            self.logger.logger.info(
                "Parent ratchet | %.2f -> %.2f | retained=%s",
                parent.judge_acc, task.judge_acc, keep,
            )
        if keep:
            turn.best_task = task
        if keep and task.quality_status == "accepted":
            await self._grade_for_commit(context, task)
            return await self._commit_turn(context, turn_idx)

        self.logger.logger.info(
            "Quality %s | candidates %d/%d | separating checks %s",
            task.quality_status, len(turn.tasks), self.config.max_candidates, task.separating_checks,
        )
        return self._next_candidate(turn)

    async def settle(self, context: QueryGenContext) -> QueryGenState:
        """Grade the retained valid parent, including easy/SFT-only continuation."""
        turn = context.current_turn
        selected = turn.best_task
        if selected is not None and selected.best_attempt is not None:
            await self._grade_for_commit(context, selected)
            return await self._commit_turn(context, len(context.turns))

        self.logger.logger.info(
            "No verified solution after %d candidate(s).", len(turn.tasks),
        )
        return self._discard_turn(context, turn.current_task, "quality_gate_exhausted")

    def _assess_task_quality(self, task: Task) -> str:
        """Classify difficulty and pick the cleanest, then shortest, gold among the gate-eligible attempts."""
        eligible = [
            (index, attempt)
            for index, attempt in enumerate(task.attempts)
            if not self._gate_reason(attempt)
        ]
        task.quality_eligible_indices = [index for index, _ in eligible]
        task.best_attempt = None
        if eligible:
            _, task.best_attempt = min(
                eligible,
                key=lambda item: (
                    item[1].rejected_tool_calls + item[1].repeated_tool_calls,
                    item[1].effective_tool_calls,
                    item[1].model_steps,
                    item[0],
                ),
            )

        elif task.validity_status == "valid" and task.witness and not self._gate_reason(task.witness):
            task.best_attempt = task.witness

        task.separating_checks = [
            check.id for check in (task.design_note.checks if task.design_note else [])
            if {attempt.judge.check_results.get(check.id) for _, attempt in _valid_judged_attempts(task)}
            == {True, False}
        ]
        if task.judge_acc < self.config.difficulty_min:
            task.quality_status = "too_hard"
        elif task.judge_acc > self.config.difficulty_max:
            task.quality_status = "too_easy"
        else:
            task.quality_status = "accepted"
        return task.quality_status

    async def _grade_for_commit(
        self,
        context: QueryGenContext,
        task: Task,
    ) -> None:
        """Grade a solvable task and select it for commit regardless of grade trust."""
        task.grade_status = "failed"
        task.grade_error = ""
        task.grade_trustworthy = False
        try:
            await self._grade(context, task)
        except Exception as e:
            task.grade_error = f"{type(e).__name__}: {e}"
            self.logger.logger.warning("⚠️ Grade function generation failed: %s", e)
        else:
            if task.grade_trustworthy is True:
                task.grade_status = "successful"
            else:
                task.grade_error = "GradeGen completed without a trustworthy grader."
        context.current_turn.best_task = task

    async def _advance_after(
        self,
        context: QueryGenContext,
        next_phase: Phase,
        final_state: dict,
        turn_idx: int,
        attempt: int = 0,
    ) -> tuple[dict, AdvanceRecord]:
        """Advance clocks once, then author and validate the external event privately."""
        effective_at = self.lifecycle_runtime.effective_time(
            next_phase.event.scheduled_at,
            final_state,
        )
        base = self.lifecycle_runtime.advance_clocks(final_state, effective_at)
        envs = [env for env in next_phase.envs if env in base]
        agent = self.advance_agent
        prompt = ADVANCE_AGENT_USER_PROMPT.format(
            event_description=next_phase.event.description,
            effective_at=effective_at,
            objective=next_phase.objective,
            scenario=context.current_scenario.narrative,
            history=self._render_turns(context.turns + [context.current_turn]),
            schema=self.tool_manager.get_config_schema(envs, mode="Python") if envs else "(none)",
        )

        _, next_state, calls = await self._author_world(
            agent, id=context.id, sub_id=f"{agent.name}:{turn_idx}" + (f":retry{attempt}" if attempt else ""),
            context=context, system_prompt=ADVANCE_AGENT_PROMPT, prompt=prompt, state=base,
            envs=envs, mode="advance", max_steps=self.config.max_interaction_steps,
            probe_envs=list(dict.fromkeys(self._active_envs(context) + envs)),
        )
        # The record must rebuild the same world from the checkpoint without the agent
        replayed = self.lifecycle_runtime.apply_boundary(final_state, calls, effective_at, version=2, envs=envs)
        if replayed != next_state:
            raise ValueError("Advance replay diverged from the authored state; the environment is not deterministic.")
        return next_state, AdvanceRecord(
            target_phase_id=next_phase.id,
            effective_at=effective_at,
            calls=calls,
            version=2,
            envs=envs,
        )

    async def _commit_turn(self, context: QueryGenContext, turn_idx: int) -> QueryGenState:
        """Atomically commit Solver state and the next Phase's entry Event."""
        turn = context.current_turn
        scenario = context.current_scenario
        phase = scenario.pending_phases[0] if scenario.pending_phases else None
        if phase is None or turn.best_task.covered != [phase.id]:
            return self._discard_turn(
                context,
                turn.best_task,
                "phase_scope_mismatch",
            )
        agent_state = deepcopy(turn.best_task.best_attempt.final_state)
        phase_index = scenario.phases.index(phase)
        next_phase = (
            scenario.phases[phase_index + 1]
            if phase_index + 1 < len(scenario.phases)
            else None
        )
        if next_phase is None:
            next_state = deepcopy(agent_state)
            advance = None
        else:
            next_state = advance = None
            # The turn is already paid for: retry a failed advance once in a fresh session before dropping the ladder
            for attempt in range(2):
                try:
                    next_state, advance = await self._advance_after(
                        context,
                        next_phase,
                        agent_state,
                        turn_idx,
                        attempt=attempt,
                    )
                    break
                except Exception as exc:
                    if attempt:
                        return self._discard_turn(
                            context,
                            turn.best_task,
                            "advance_blocked" if isinstance(exc, WorldBlocked) else "advance_failed",
                            evidence=str(exc),
                        )
                    self.logger.logger.warning("⚠️ Advance failed, retrying once in a fresh session: %s", exc)

        self.logger.logger.info(
            "🏁 Finish evolving with best judge acc %.2f, grade status %s, "
            "grade score %.2f, trustworthy %s",
            turn.best_task.judge_acc,
            turn.best_task.grade_status,
            turn.best_task.grade_acc,
            turn.best_task.grade_trustworthy,
        )
        turn.final_state = agent_state
        turn.next_state = next_state
        turn.advance = advance
        if advance is not None:
            turn.end_time = advance.effective_at
        context.commit_turn()

        # Record the gold attempt's trajectory as assistant memory for the next turn
        gold_task = turn.best_task
        k_gold = "witness" if gold_task.best_attempt is gold_task.witness else next(
            k for k, a in enumerate(gold_task.attempts) if a is gold_task.best_attempt
        )
        gold_sub_id = f"{self.solve_agent.name}:{turn_idx}:{gold_task.evolve_step}:{k_gold}"
        gold_session = self.context_manager.get_session(id=context.id, sub_id=gold_sub_id)
        context.assistant_memory = await gold_session.get_items()

        self.context_manager.close_session(context.id)
        return self._route(context)

    def _validate_checkpoint_replay(self, scenario: Scenario) -> None:
        """Mechanically replay persisted actions and verify the state chain."""
        validate_scenario_progress(scenario)
        current = deepcopy(scenario.state)
        if scenario.seed_version == 2:
            from src.gen.lifecycle.runtime import replay_author_calls
            opening = replay_author_calls(
                self.tool_manager, scenario.seed_baseline, scenario.seed_calls,
                mode="seed", envs=list(scenario.seed_baseline),
            )
            if opening != scenario.state:
                raise ValueError("Seed state does not match deterministic replay")
        elif scenario.seed_version != 1:
            raise ValueError("Unsupported Seed record version")
        for index, turn in enumerate(scenario.turns):
            if turn.init_state != current:
                raise ValueError(
                    f"Turn {index} init_state does not match replayed lifecycle state."
                )
            if turn.advance is None:
                expected_state = deepcopy(turn.final_state)
            else:
                next_phase = scenario.phases[index + 1]
                if turn.advance.version == 2 and set(turn.advance.envs) != set(next_phase.envs):
                    raise ValueError("Advance record scope differs from the next phase")
                expected_time = self.lifecycle_runtime.effective_time(
                    next_phase.event.scheduled_at,
                    turn.final_state,
                )
                if turn.advance.effective_at != expected_time:
                    raise ValueError(
                        f"Turn {index} effective_at does not match replayed clocks."
                    )
                expected_state = self.lifecycle_runtime.apply_boundary(
                    turn.final_state,
                    turn.advance.calls,
                    turn.advance.effective_at,
                    version=turn.advance.version,
                    envs=next_phase.envs,
                )
            if turn.next_state != expected_state:
                raise ValueError(
                    f"Turn {index} next_state does not match deterministic replay."
                )
            current = expected_state

    def _discard_turn(self, context: QueryGenContext, task: Task, reason: str, evidence: str = "") -> QueryGenState:
        """Drop the in-progress turn and block the ladder it got stuck on.

        An ordered ladder cannot skip a rung, so the current phase and every later phase
        are skipped as ladder_blocked and the chain terminates via _route.
        """
        evidence = evidence or next(
            (a.judge.evidence for a in reversed(task.attempts) if a.judge.evidence), ""
        )
        blocked = context.current_scenario.block_pending(
            f"ladder_blocked:{reason}: {truncate(str(evidence), self.config.max_tool_response_len)}",
        )
        self.logger.logger.info(
            "⏭️ Stop evolving without a committed task (%s); ladder blocked at phase: %s",
            reason, blocked.id if blocked else "none",
        )
        context.current_turn = None
        self.context_manager.close_session(context.id)
        return self._route(context)

    async def _solve_one(
        self, context: QueryGenContext, k: int, *, sub_id: str, witness: bool = False,
    ) -> Tuple[List[dict], Dict[str, dict], str]:
        """Solve the task with tool agentic loop."""
        # Prepare
        agent = self.solve_agent
        if witness:
            agent = agent.clone(model_settings=replace(agent.model_settings, temperature=0.0))
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        init_state = context.current_turn.init_state
        query = context.current_turn.current_task.query
        prompt = query
        trajectory = [{"role": "user", "content": query}]

        client_ids = {}
        active_envs = set(self._active_envs(context))
        final_state = deepcopy(init_state)
        solve_step = 0
        termination_reason = "error"

        # Carry the assistant memory
        if context.assistant_memory:
            await session.add_items(context.assistant_memory)

        self.logger.reset_run(context.id, sub_id, agent)

        # Stop exactly repeated calls from adding noise.
        repeat_counts: Dict[Tuple[str, str, str], int] = {}
        fuse_limit = self.config.max_repeated_results

        def call_tool(tc) -> str:
            try:
                env = self.tool_manager.resolve_server(tc.name)
            except KeyError:
                return f"Error calling {tc.name}: unknown tool."
            if env not in active_envs:
                # Locked envs are a runtime boundary, not only a schema filter
                return f"Error calling {tc.name}: unknown tool."
            if env not in client_ids:
                client_ids[env] = f"{env}-{context.id}-{sub_id}"
                self.tool_manager.get_or_create_client(client_ids[env], init_state[env])
            result = self.tool_manager.call_tool(client_ids[env], tc.name, tc.arguments)
            key = _tool_call_key(tc.name, tc.arguments, result)
            count = repeat_counts[key] = repeat_counts.get(key, 0) + 1
            if count >= fuse_limit:
                return (
                    f"[Repeated result] This exact {tc.name} call has returned the same result {count} times; "
                    "repeating the call cannot add new information. Change approach or report the blocker.\n"
                    + truncate(result, 200)
                )
            return result

        # Start the tool agentic loop
        try:
            while solve_step < self.config.max_interaction_steps:
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                reasoning_content = output_json["reasoning_content"]
                prompt, reason = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
                solve_step += 1
                if prompt is None:
                    termination_reason = reason
                    break
                if max(repeat_counts.values(), default=0) >= 2 * fuse_limit:
                    # The warnings went unheeded; force one final reply and stop the attempt
                    await self._finalize(
                        trajectory, agent, prompt, session=session, context=context,
                        sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                    )
                    termination_reason = "repeated_failure"
                    break
            else:
                await self._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
                termination_reason = "max_step"
        except Exception as e:
            self.logger.logger.warning("❌ Solve attempt %d failed: %s", k, e, exc_info=True)
        finally:
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            self.logger.flush_run(context.id, sub_id)

        return trajectory, final_state, termination_reason

    @retry("judge_agent")
    async def _judge_one(
        self, context: QueryGenContext, k: int, *, sub_id: str,
        task: Optional[Task] = None, attempt: Optional[Attempt] = None, witness: bool = False,
    ) -> None:
        """Agent-as-judge the k-th attempt."""
        # Prepare
        agent = self.judge_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        task = task or context.current_turn.current_task
        attempt = attempt if attempt is not None else task.attempts[k]
        init_state = deepcopy(attempt.final_state)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            scenario = context.current_scenario
            phase_index = next(
                (
                    index
                    for index, phase in enumerate(scenario.phases)
                    if phase.id in task.covered
                ),
                0,
            )
            prompt = JUDGE_AGENT_USER_PROMPT.format(
                clock=context.current_time or "unspecified",
                history=self._render_evidence_history(context.turns),
                query=task.query,
                phase_objective=scenario.phases[phase_index].objective,
                future_objectives=", ".join(
                    phase.objective
                    for phase in scenario.phases[phase_index + 1:]
                ) or "None",
                design_note=render_design_note(task.design_note),
                trajectory=(
                    json.dumps(normalize_trajectory(attempt.trajectory), ensure_ascii=False, indent=2)
                    if witness else self._format_trajectory(attempt.trajectory)
                ),
                verification_contract=(
                    WITNESS_AUDIT_PROMPT if witness else CHECK_RESULTS_PROMPT if task.design_note else ""
                ),
            )
        remember_contract = getattr(self.context_manager, "remember_prompt_contract", None)
        if remember_contract:
            remember_contract(context.id, sub_id, prompt)

        trajectory = [{"role": "user", "content": prompt}]
        client_ids = {}
        baselines = {}
        active_envs = set(self._active_envs(context))
        judge_step = 0
        decision = None
        evidence = ""
        termination_reason = "error"
        self.logger.reset_run(context.id, sub_id, agent)

        def call_tool(tc) -> str:
            try:
                env = self.tool_manager.resolve_server(tc.name)
            except KeyError:
                return f"Error calling {tc.name}: unknown tool."
            if env not in active_envs:
                # The judge verifies with the same tool boundary the solver had
                return f"Error calling {tc.name}: unknown tool."
            if env not in client_ids:
                client_ids[env] = f"{env}-{context.id}-{sub_id}"
                self.tool_manager.get_or_create_client(client_ids[env], init_state[env])
                baselines[env] = self.tool_manager.get_config(client_ids[env])
            return self.tool_manager.call_tool(
                client_ids[env],
                tc.name,
                tc.arguments,
            )

        # Start the tool agentic loop
        try:
            while judge_step < self.config.max_interaction_steps:
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                reasoning_content = output_json["reasoning_content"]
                prompt, reason = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
                judge_step += 1
                if prompt is None:
                    if ("decision" not in output_json) or ("evidence" not in output_json):
                        termination_reason = "missing_verdict"
                        prompt = "Your final output must include the XML tag <decision></decision> and <evidence></evidence>."
                        continue
                    termination_reason = reason
                    decision, evidence = _parse_judge_verdict(output_json)
                    break
            else:
                output_json = await self._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
                if ("decision" in output_json) and ("evidence" in output_json):
                    termination_reason = "max_step"
                    decision, evidence = _parse_judge_verdict(output_json)
                else:
                    termination_reason = "missing_verdict"
        finally:
            mutated = [env for env, client_id in client_ids.items() if self.tool_manager.close_client(client_id) != baselines[env]]
            self.logger.flush_run(context.id, sub_id)

            attempt.judge.trajectory = trajectory
            attempt.judge.decision = decision if decision is not None else False
            attempt.judge.evidence = evidence
            attempt.judge.termination_reason = termination_reason
        if decision is None:
            raise AssertionError(
                "JudgeAgent did not produce a valid <decision> and <evidence> verdict."
            )
        if mutated:
            # A verdict formed while writing to the state is not a verification: retry on a fresh copy
            self.logger.logger.warning("⚠️ Judge %d changed %s while verifying; retrying read-only.", k, ", ".join(mutated))
            raise AssertionError(
                f"Your verification changed the state of {', '.join(mutated)}, so the verdict is discarded. "
                "Verify again on the fresh copy using read-only tools only, then give your verdict."
            )
        if task.design_note:
            attempt.judge.check_results = validate_check_results(
                last_payload(output_json.get("check_results")), task.design_note, decision,
            )
        if witness:
            validity = str(last_payload(output_json.get("validity", ""))).strip()
            if validity not in {"valid", "defect", "unverified"}:
                raise ModelOutputValidationError(
                    "Witness audit needs validity: valid, defect, or unverified."
                )
            if validity == "valid" and not decision:
                raise ModelOutputValidationError(
                    "A valid witness must pass every check."
                )
            attempt.judge.validity = validity

    @staticmethod
    def _trial(attempt: Attempt, trial_id: str, provenance: str) -> dict:
        return {
            "id": trial_id,
            "provenance": provenance,
            "trajectory": normalize_trajectory(attempt.trajectory),
            "final_state": deepcopy(attempt.final_state),
            "state_diff": attempt.state_diff,
            "judge_decision": bool(attempt.judge.decision),
            "judge_evidence": attempt.judge.evidence,
            "check_results": dict(attempt.judge.check_results),
        }

    async def _grade(self, context: QueryGenContext, task: Optional[Task] = None) -> None:
        """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
        task = task or context.current_turn.current_task
        judged_attempts = _valid_judged_attempts(task)
        best_idx = next(
            (
                trial_index
                for trial_index, (_, attempt) in enumerate(judged_attempts)
                if attempt is task.best_attempt
            ),
            None,
        )
        trials = [
            self._trial(attempt, f"attempt_{index}", "learner")
            for index, attempt in judged_attempts
        ]
        if task.design_note:
            if task.witness is None or task.validity_status != "valid":
                raise ValueError("Design-note grading requires a verified witness.")
            trials.append(self._trial(task.witness, "witness", "witness"))
        scenario = context.current_scenario
        phase_by_id = {
            item.id: item
            for item in (scenario.phases if scenario else [])
        }
        required_envs = [
            env
            for phase_id in task.covered
            for env in (
                phase_by_id[phase_id].envs
                if phase_id in phase_by_id
                else []
            )
        ]
        if task.design_note:
            required_envs.extend(
                fact["path"][0] for check in task.design_note.checks for fact in check.facts
            )
        task_envs = select_evidence_envs(
            context.envs,
            required_envs,
            [trial["trajectory"] for trial in trials],
            builtin_envs=self.tool_manager.builtin_servers,
        )
        initial_state = {
            env: context.current_turn.init_state[env]
            for env in task_envs
            if env in context.current_turn.init_state
        }
        # Narrowed to the evidence envs, so the diff omits environments the task never touched
        for trial in trials:
            trial["final_state"] = {
                env: trial["final_state"][env]
                for env in task_envs
                if env in trial["final_state"]
            }
            trial["state_diff"] = render_state_diff(
                initial_state,
                trial["final_state"],
            )
        calibration, heldout = select_calibration_trials(
            trials,
            preferred_positive=best_idx,
        )
        task.grade_calibration_indices = calibration
        task.grade_heldout_indices = heldout

        grade_context = GradeGenContext(
            config=self.grade_gen.config,
            id=context.id,
            run_id=f"{len(context.turns)}:{task.evolve_step}",
            query=task.query,
            design_note=task.design_note,
            history=self._render_turns(context.turns),
            initial_state=initial_state,
            evidence_schema=(
                "# Tools\n"
                + render_tools(
                    self.tool_manager.filter_tools(task_envs),
                    mode="compact",
                )
                + "\n\n# State Schema\n"
                + self.tool_manager.get_config_schema(
                    task_envs,
                    mode="Python",
                )
            ),
            trials=trials,
            calibration_indices=calibration,
            heldout_indices=heldout,
        )

        try:
            await self.grade_gen.gen(grade_context)
        finally:
            task.grade_fcn = grade_context.grade_fcn
            task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
            task.grade_trustworthy = grade_context.trustworthy
            if grade_context.trustworthy:
                task.consistency = grade_context.consistency
                reports = [
                    grade_context.grade_reports.get(f"attempt_{index}")
                    for index in range(len(task.attempts))
                ]
                for attempt, report in zip(task.attempts, reports):
                    if report is None:
                        continue
                    attempt.grade_score = report.reward
                    attempt.grade_success = report.success
                    attempt.grade_report = report.to_dict()
                scored = [report.reward for report in reports if report is not None]
                task.grade_acc = sum(scored) / len(scored) if scored else 0.0
            else:
                # Rejected implementations can still leave calibration reports;
                # do not persist those scores on an untrustworthy Grade.
                task.consistency = None
                task.grade_acc = 0.0
            self.grade_gen.context_manager.close_session(context.id)

        self.logger.logger.info(
            "🧮 Grade Score %.2f | Consistency %s | Trustworthy %s",
            task.grade_acc,
            "N/A" if task.consistency is None else f"{task.consistency:.2f}",
            task.grade_trustworthy,
        )

    def _route(self, context: QueryGenContext) -> QueryGenState:
        """Route after finishing the current turn based on the pending phases."""
        if context.current_scenario.pending_phases:
            self.logger.logger.info("➡️ Turn %d done; starting the next turn.", len(context.turns))
            return QueryGenState.Proposing
        return QueryGenState.Terminated

    async def terminate(
        self,
        context: QueryGenContext,
        error: Optional[str] = None,
    ) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        # Dump the log first so the sample below shares its filename
        name = await self.dump_log(context.id, f"evo_{self.config.evolve_model}", f"sol_{self.config.solve_model}")
        await self.grade_gen.dump_pending_logs()

        all_done = bool(context.phases) and all(
            phase.status == "done" for phase in context.phases
        )
        if error is not None:
            outcome = "failed"
        elif all_done:
            outcome = "succeeded"
        elif any(phase.status == "skipped" for phase in context.phases):
            outcome = "blocked"
        else:
            outcome = "incomplete"
        completed = outcome == "succeeded"
        context.outcome = outcome

        # Save the sample
        metrics = {
            "turns": len(context.turns),
            "phases_done": sum(t.status == "done" for t in context.phases),
            "phases_skipped": sum(t.status == "skipped" for t in context.phases),
        }
        sample = {
            "schema_version": 2,
            "id": context.id,
            "status": "finalized",
            "outcome": outcome,
            "completed": completed,
            "error": error,
            "envs": context.envs,
            "persona": context.persona,
            "difficulty_band": [self.config.difficulty_min, self.config.difficulty_max],
            "scenarios": [asdict(scenario) for scenario in context.scenarios],
            "metrics": metrics,
        }
        save_path = self.config.save_folder / name
        save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        self.logger.logger.info("✅ Query sample saved to %s", save_path)
        self.logger.logger.info(
            "📊 Turns %d | Phases done %d, skipped %d",
            metrics["turns"], metrics["phases_done"],
            metrics["phases_skipped"],
        )
        context.status = "finalized"

        # Close session
        self.context_manager.close_session(context.id)

    async def gen(
        self,
        ckpt_path: Optional[str | Path] = None,
        context: Optional[QueryGenContext] = None,
        *,
        finalize: bool = False,
        **overrides,
    ) -> QueryGenContext:
        self._replace_config(**overrides)
        context = context or QueryGenContext(config=self.config, id=uuid4().hex)
        context.status = "generating"
        if not finalize:
            context.error = None
        interrupted: Optional[BaseException] = None
        state = QueryGenState.Terminated

        # Run standalone: restore a checkpoint or take an already-planned context, then finalize
        try:
            if ckpt_path:
                ckpt = json.loads(Path(ckpt_path).read_text(encoding="utf-8"))
                context.envs = ckpt["envs"]
                context.persona = ckpt.get("persona", "")
                context.scenarios = [
                    load_scenario(item) for item in ckpt.get("scenarios", [])
                ]
                for scenario in context.scenarios[:-1]:
                    self._validate_checkpoint_replay(scenario)
                self.logger.logger.info("📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs))
            if not finalize:
                if not context.phases:
                    raise ValueError("QueryGen.gen() requires a checkpoint or an already-planned context.")
                missing = sorted(env for env in context.envs if env not in context.init_state)
                if missing:
                    raise ValueError(
                        "QueryGen requires ScenGen to materialize every environment state; "
                        f"missing: {missing}."
                    )
                self._validate_checkpoint_replay(context.current_scenario)
                self._prepare_context(context)
                handlers = {
                    QueryGenState.Proposing: self.propose,
                    QueryGenState.Repairing: self.repair,
                    QueryGenState.Mutating: self.mutate,
                    QueryGenState.Witnessing: self.witness,
                    QueryGenState.Solving: self.solve,
                    QueryGenState.Settling: self.settle,
                }
                # An already-resolved checkpoint (all phases done or blocked) never re-Proposes
                if context.current_scenario.pending_phases:
                    state = QueryGenState.Proposing
                # A fixed candidate budget bounds every phase, even across apparent improvements.
                while (
                    state != QueryGenState.Terminated
                    and context.current_scenario.pending_phases
                ):
                    self.logger.logger.info(
                        "🔄 Phase %s | State: %s",
                        context.current_scenario.pending_phases[0].id,
                        state.value,
                    )
                    state = await handlers[state](context)
        except (Exception, KeyboardInterrupt, asyncio.CancelledError) as exc:
            context.error = traceback.format_exc()
            self.logger.logger.exception("❌ Pipeline aborted by %s, saving artifacts and logs.", type(exc).__name__)
            interrupted = None if isinstance(exc, Exception) else exc

        await self.terminate(
            context,
            error=context.error,
        )
        if interrupted is not None:
            raise interrupted
        return context
