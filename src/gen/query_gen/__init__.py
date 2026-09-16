import asyncio
import hashlib
import json
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field, is_dataclass, replace
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
from src.gen.task_contract import (
    DecisionSketch,
    parse_decision_sketch,
    parse_proposal,
    render_decision_sketch,
    render_design_note,
    validate_check_results,
)
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import normalize_trajectory
from src.gen.grade_gen.state import (
    last_payload,
    render_state_diff,
    select_evidence_envs,
    validate_contrast_labels,
    validate_contrast_unique,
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
    PROPOSE_AGENT_PROMPT,
    PROPOSE_CONTEXT_USER_PROMPT,
    PROPOSE_USER_PROMPT,
    CONTRAST_USER_PROMPT,
    CONTRAST_AGENT_PROMPT,
    REFERENCE_USER_PROMPT,
    DESIGN_AGENT_PROMPT,
    DESIGN_STATE_USER_PROMPT,
    DESIGN_USER_PROMPT,
    SOLVE_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT, JUDGE_AGENT_USER_PROMPT,
    CHECK_RESULTS_PROMPT,
    DIFFICULTY_AUDIT_PROMPT,
    WITNESS_AUDIT_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    judge_model: str = "deepseek"
    advance_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3

    # Execution and trajectory hygiene
    max_tool_response_len: int = 1024
    max_interaction_steps: int = 50 # Tool rounds per Solve, Judge, or Advance run
    max_repeated_results: int = 3 # Identical call/result triples tolerated before the futility fuse warns; 2x hard-stops the attempt
    max_required_steps: int = 30

    # Design / Propose; retain legacy config keys for existing callers and checkpoints.
    max_candidates: int = 3
    sketch_max_tokens: int = 4096
    sketch_hides_state: bool = True
    bind_max_tokens: int = 8192

    # File management
    environment_config_path: str = "configs/environment_config.json"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()

        positive = {
            "max_interaction_steps": self.max_interaction_steps,
            "max_candidates": self.max_candidates,
            "sketch_max_tokens": self.sketch_max_tokens,
            "bind_max_tokens": self.bind_max_tokens,
        }
        for name, value in positive.items():
            if value < 1:
                raise ValueError(f"{name} must be positive.")
        if self.max_repeated_results < 1:
            raise ValueError("max_repeated_results must be positive.")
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
        assert turn.best_task and turn.best_task.witness, (
            "A committed Turn requires a selected Task and witness."
        )
        turn.final_state = deepcopy(turn.best_task.witness.final_state)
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


def _contrast_brief(case: dict) -> dict:
    """Keep comparison prompts focused on behavior instead of repeating whole states."""
    trajectory = case.get("trajectory", [])
    final_reply = next(
        (
            event.get("result")
            for event in reversed(trajectory)
            if event.get("name") == "final_reply"
        ),
        "",
    )
    return {
        "tool_sequence": [
            event.get("name")
            for event in trajectory
            if isinstance(event, dict)
        ],
        "state_diff": truncate(str(case.get("state_diff") or ""), 2000),
        "final_reply": truncate(str(final_reply or ""), 1200),
    }


def _tool_call_key(name: str, arguments, result: str) -> Tuple[str, str, str]:
    """Return a stable key for detecting an exactly repeated tool call."""
    return name, canonical_arguments(arguments), result


_JUDGE_MAX_TOKENS = 32768


def _call_public_tool(
    tool_manager: ToolManager, clients: Dict[str, str], init_state: Dict[str, dict],
    active: set, prefix: str, name: str, arguments,
) -> str:
    """Execute one ordinary solver call on this session's disposable client of the frozen opening.

    Locked and unknown tools are indistinguishable to the caller: the env boundary is a runtime
    rule, not only a schema filter. `clients` maps each opened env to its client id.
    """
    try:
        env = tool_manager.resolve_server(name)
    except KeyError:
        return f"Error calling {name}: unknown tool."
    if env not in active:
        return f"Error calling {name}: unknown tool."
    if env not in clients:
        clients[env] = f"{env}-{prefix}"
        tool_manager.get_or_create_client(clients[env], init_state[env])
    return tool_manager.call_tool(clients[env], name, arguments)


def _fused_result(repeat_counts: Dict[tuple, int], fuse_limit: int, name: str, arguments, result: str) -> str:
    """The result the model sees: raw, or the futility warning once an exact call/result repeats `fuse_limit` times."""
    key = _tool_call_key(name, arguments, result)
    count = repeat_counts[key] = repeat_counts.get(key, 0) + 1
    if count >= fuse_limit:
        return (
            f"[Repeated result] This exact {name} call has returned the same result {count} times; "
            "repeating the call cannot add new information. Change approach or report the blocker.\n"
            + truncate(result, 200)
        )
    return result


def _recorded_calls(trajectory: List[dict]) -> List[Tuple[str, object, str]]:
    """(name, arguments, result as shown) for every call in order; fails when a call lacks its response."""
    calls = []
    for index, step in enumerate(trajectory):
        if step.get("role") != "assistant" or not step.get("tools"):
            continue
        following = trajectory[index + 1] if index + 1 < len(trajectory) else {}
        results = (following.get("tools") or []) if following.get("role") == "tool" else []
        if len(results) != len(step["tools"]):
            raise ValueError(f"step {index} made {len(step['tools'])} calls but recorded {len(results)} results.")
        for call, response in zip(step["tools"], results):
            calls.append((call["name"], call.get("arguments"), response.get("result")))
    return calls


def replay_public_calls(
    tool_manager: ToolManager, init_state: Dict[str, dict], active: List[str], prefix: str,
    trajectory: List[dict], final_state: Dict[str, dict], fuse_limit: int,
) -> str:
    """Re-execute a recorded public trajectory from the exact opening; return the first divergence, or ""."""
    try:
        calls = _recorded_calls(trajectory)
    except ValueError as exc:
        return f"incomplete call record: {exc}"
    clients: Dict[str, str] = {}
    repeat_counts: Dict[tuple, int] = {}
    replayed = deepcopy(init_state)
    try:
        for index, (name, arguments, recorded) in enumerate(calls):
            actual = _call_public_tool(tool_manager, clients, init_state, set(active), prefix, name, arguments)
            if _fused_result(repeat_counts, fuse_limit, name, arguments, actual) != recorded:
                return f"call {index} ({name}) returned a different result on replay."
    finally:
        for env, client_id in clients.items():
            replayed[env] = tool_manager.close_client(client_id)
    return "" if replayed == final_state else "final state differs on replay."


def _sha256_json(value: object) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def qualification_evidence_digest(task: Task | dict) -> str:
    """Hash the reviewed execution evidence without derived grader reports."""
    value = asdict(task) if is_dataclass(task) else task
    construction = value.get("construction") or {}

    def attempt_payload(attempt: dict | None) -> dict | None:
        if not isinstance(attempt, dict):
            return None
        return {
            key: attempt.get(key)
            for key in (
                "trajectory",
                "final_state",
                "state_diff",
                "termination_reason",
                "judge",
            )
        }

    return _sha256_json({
        "contract_review": construction.get("contract_review"),
        "reference": attempt_payload(value.get("reference")),
        "witness": attempt_payload(value.get("witness")),
        "cases": construction.get("cases"),
        "challenges": construction.get("grade_challenges"),
        "noop_check_results": construction.get("noop_check_results"),
        "calibration_indices": value.get("grade_calibration_indices"),
        "heldout_indices": value.get("grade_heldout_indices"),
    })


def candidate_input_identity(
    tool_manager: ToolManager,
    *,
    opening: dict,
    query: str,
    design_note,
    history: str,
    opening_time: str,
    active_envs: List[str],
) -> dict:
    """Build the checked identity shared by generation and regrading."""
    implementations = {}
    for env in active_envs:
        info = getattr(tool_manager, "_servers", {}).get(env, {})
        path = Path(str(info.get("path", "")))
        implementations[env] = {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        }
    components = {
        "opening": opening,
        "query": query,
        "design_note": asdict(design_note) if is_dataclass(design_note) else design_note,
        "history": history,
        "opening_time": opening_time,
        "tools": tool_manager.filter_tools(active_envs),
        "implementations": implementations,
    }
    return {
        "algorithm": "sha256",
        "digest": _sha256_json(components),
        "component_hashes": {
            name: _sha256_json(value) for name, value in components.items()
        },
    }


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
        # Sketch and binding are compact serializations; their ceilings are separate from the solver budget
        self.design_model_settings = self._load_model_setting(
            max_tokens=min(self.config.max_tokens, self.config.sketch_max_tokens)
        )
        self.propose_model_settings = self._load_model_setting(
            max_tokens=min(self.config.max_tokens, self.config.bind_max_tokens)
        )

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.design_agent = Agent(
            name="DesignAgent",
            model=self.evolve_model,
            model_settings=self.design_model_settings,
            instructions=DESIGN_AGENT_PROMPT,
        )
        self.propose_agent = Agent(
            name="ProposeAgent",
            model=self.evolve_model,
            model_settings=self.propose_model_settings,
            instructions=PROPOSE_AGENT_PROMPT,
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
        """Return the current phase's cumulative active environment set."""
        scenario = context.current_scenario
        if not scenario or not scenario.phases:
            return context.envs
        phase = next(
            (item for item in scenario.phases if item.status == "pending"),
            scenario.phases[-1],
        )
        return list(phase.envs)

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

    def _render_turns(self, turns: List[Turn]) -> str:
        return render_turns(turns)

    def _render_evidence_history(self, turns: List[Turn]) -> str:
        """Render full committed trajectories for agents that verify process evidence."""
        blocks = [
            f"## Turn {i+1}\n- [user] {turn.best_task.query}\n"
            f"{self._format_trajectory(turn.best_task.witness.trajectory)}"
            for i, turn in enumerate(turns)
            if turn.best_task and turn.best_task.witness
        ]
        return "\n\n".join(blocks) if blocks else "No previous conversation."

    def _render_context(self, context: QueryGenContext) -> str:
        """The authoring view of the frozen opening; locked envs pass through un-rendered."""
        turn = context.current_turn
        active = set(self._active_envs(context))
        pending = context.current_scenario.pending_phases
        return PROPOSE_CONTEXT_USER_PROMPT.format(
            scenario=context.current_scenario.narrative,
            persona=context.persona,
            ladder=render_ladder(context.current_scenario),
            clock=context.current_time or "unspecified",
            event=pending[0].event.description,
            tools=render_tools(context.assistant_tools, mode="md"),
            init_state=render_state({env: state for env, state in turn.init_state.items() if env in active}),
            history=self._render_turns(context.turns),
        )

    @retry("design_agent", max_retries=1)
    async def design(
        self,
        context: QueryGenContext,
        rejected: Sequence[Tuple[DecisionSketch, str]] = (),
    ) -> DecisionSketch:
        """Design: choose the current phase's decision without binding concrete records.

        The sketch is private construction input; it becomes a task only after Stage 2 binds and
        executes it. `rejected` carries earlier sketches with their classified failure so the
        replacement proposal avoids them. One malformed output is retried in the same session.
        """
        turn = context.start_turn()
        pending = context.current_scenario.pending_phases
        assert pending, "sketch requires a pending phase."
        # A new turn may unlock the next phase's environments
        self._prepare_context(context)
        active = self._active_envs(context)
        agent = self.design_agent

        def build_prompt() -> str:
            state = ""
            if not self.config.sketch_hides_state:
                state = DESIGN_STATE_USER_PROMPT.format(
                    init_state=render_state({
                        env: turn.init_state[env] for env in active if env in turn.init_state
                    }),
                )
            return DESIGN_USER_PROMPT.format(
                scenario=context.current_scenario.narrative,
                persona=context.persona,
                ladder=render_ladder(context.current_scenario),
                clock=context.current_time or "unspecified",
                event=pending[0].event.description,
                tools=render_tools(context.assistant_tools, mode="md"),
                history=self._render_turns(context.turns),
                state=state,
                rejected="\n".join(
                    f"- {reason}\n{render_decision_sketch(item)}" for item, reason in rejected
                ) or "None",
                max_required_steps=self.config.max_required_steps,
            )

        output_json = await self._run_stage(
            agent,
            id=context.id,
            sub_id=f"{agent.name}:{len(context.turns)}:{len(turn.tasks)}",
            mailbox_sub_id=agent.name,
            context=context,
            tags=("sketch",),
            build_prompt=build_prompt,
        )
        sketch = parse_decision_sketch(last_payload(output_json["sketch"]))
        self.logger.logger.info("✏️ Design | %s", sketch.decision)
        return sketch

    async def _build_reference_task(
        self,
        context: QueryGenContext,
        sketch: DecisionSketch,
        *,
        feedback: str = "",
    ) -> Task:
        """Coordinate Propose and the reference part of Execute on one frozen opening.

        Every call consumes one candidate slot and appends a Task. A grounded task carries its
        query, design note, author-proposed decision, and a replayable reference that passed the
        validity audit. A rejected one carries `construction["rejection"]` with the classified
        reason instead. The opening is never edited to rescue a candidate; the fresh witness
        remains the commit gate, and the decision's contrast is verified downstream, not here.
        """
        turn = context.start_turn()
        pending = context.current_scenario.pending_phases
        assert pending, "ground requires a pending phase."
        self._prepare_context(context)
        turn_idx, step = len(context.turns), len(turn.tasks)
        task = Task(
            evolve_step=step, covered=[pending[0].id],
            construction={"sketch": asdict(sketch)},
        )
        turn.tasks.append(task)

        try:
            proposal = await self._propose(
                context,
                sketch,
                sub_id=f"{self.propose_agent.name}:{turn_idx}:{step}",
                feedback=feedback,
            )
        except ModelOutputError as exc:
            return self._reject(task, "unverified", f"Binding produced no valid proposal: {exc}")
        if "rejection" in proposal:
            return self._reject(task, proposal["rejection"]["reason"], proposal["rejection"]["evidence"])
        task.query, task.design_note = proposal["query"], proposal["design_note"]
        task.construction["decision"] = proposal["decision"]

        task = await self._review_contract(context, task)
        if task.construction.get("rejection"):
            return task
        await self._execute_reference(context, task)
        return await self._audit_reference(context, task)

    async def _review_contract(self, context: QueryGenContext, task: Task) -> Task:
        """Finish Propose by reviewing the task criteria before execution."""
        turn = context.current_turn
        active = self._active_envs(context)
        turn_idx, step = len(context.turns), task.evolve_step
        # Review and freeze the authoritative contract before execution evidence can bias it.
        review_context = GradeGenContext(
            config=self.grade_gen.config,
            id=context.id,
            run_id=f"{turn_idx}:{step}",
            query=task.query,
            design_note=task.design_note,
            decision_sketch=deepcopy(task.construction["sketch"]),
            history=self._render_turns(context.turns),
            phase_scope=render_ladder(context.current_scenario),
            initial_state={
                env: turn.init_state[env]
                for env in active
                if env in turn.init_state
            },
            evidence_schema=(
                "# Tools\n"
                + render_tools(
                    self.tool_manager.filter_tools(active),
                    mode="compact",
                )
                + "\n\n# State Schema\n"
                + self.tool_manager.get_config_schema(active, mode="Python")
            ),
        )
        try:
            review = await self.grade_gen.review_contract(review_context)
        except Exception as exc:
            return self._reject(
                task,
                "unverified",
                f"Contract review failed: {type(exc).__name__}: {exc}",
            )
        task.construction["contract_review"] = review
        if not review["accepted"]:
            return self._reject(
                task,
                "defect",
                "Contract review: "
                + json.dumps(review["feedback"], ensure_ascii=False),
            )

        return task

    async def _execute_reference(self, context: QueryGenContext, task: Task) -> None:
        """Execute the author-guided reference using the ordinary interactive solver."""
        turn = context.current_turn
        turn_idx, step = len(context.turns), task.evolve_step
        # The accepted contract is frozen here; execution evidence below never edits it.
        prefix = f"{turn_idx}:{step}:reference"
        sub_id = f"{self.solve_agent.name}:{prefix}"
        brief = REFERENCE_USER_PROMPT.format(
            query=task.query,
            decision=json.dumps(task.construction["decision"], ensure_ascii=False, indent=2),
            design_note=render_design_note(task.design_note),
        )
        task.reference = self._make_attempt(
            await self._run_rollout(context, self.solve_agent, brief, shown=task.query, sub_id=sub_id),
            turn.init_state,
        )

    async def _audit_reference(self, context: QueryGenContext, task: Task) -> Task:
        """Replay and judge the reference before attempting an independent witness."""
        turn = context.current_turn
        active = self._active_envs(context)
        step = task.evolve_step
        prefix = f"{len(context.turns)}:{step}:reference"
        sub_id = f"{self.solve_agent.name}:{prefix}"
        if task.reference.termination_reason != "assistant_final":
            return self._reject(task, "unverified", f"no final reply ({task.reference.termination_reason})")
        divergence = replay_public_calls(
            self.tool_manager, turn.init_state, active, f"{context.id}-{sub_id}:replay",
            task.reference.trajectory, task.reference.final_state, self.config.max_repeated_results,
        )
        if divergence:
            return self._reject(task, "unverified", f"Replay diverged: {divergence}")
        # The validity audit sees the query-only trajectory: it decides whether every fact was discoverable
        try:
            await self._judge_attempt(
                context,
                sub_id=f"{self.judge_agent.name}:{prefix}",
                task=task,
                attempt=task.reference,
                witness=True,
            )
        except Exception as exc:
            task.reference.judge.termination_reason = "error"
            return self._reject(task, "unverified", f"Reference audit failed: {exc}")
        if task.reference.judge.validity != "valid":
            return self._reject(task, task.reference.judge.validity, f"Reference audit: {task.reference.judge.evidence}")
        self.logger.logger.info("🧷 Reference verified | candidate %d | %s", step, task.construction["decision"]["check"])
        return task

    @retry("propose_agent", max_retries=1)
    async def _propose(
        self,
        context: QueryGenContext,
        sketch: DecisionSketch,
        *,
        sub_id: str,
        feedback: str = "",
    ) -> dict:
        """Propose: bind a design to the frozen state, query and task criteria."""
        agent = self.propose_agent
        active = set(self._active_envs(context))
        init_state = {env: state for env, state in context.current_turn.init_state.items() if env in active}
        # Session, mailbox, and retry contract share `sub_id`: one candidate, one binding session
        output_json = await self._run_stage(
            agent,
            id=context.id,
            sub_id=sub_id,
            context=context,
            tags=("proposal",),
            bare_json_tag="proposal",
            build_prompt=lambda: PROPOSE_USER_PROMPT.format(
                context=self._render_context(context),
                sketch=render_decision_sketch(sketch),
                feedback=(
                    "# Prior Binding/Audit Failure\n"
                    f"{feedback}\nCorrect only this demonstrated defect; keep the decision unchanged.\n\n"
                    if feedback else ""
                ),
                max_required_steps=self.config.max_required_steps,
            ),
        )
        return parse_proposal(last_payload(output_json["proposal"]), state=init_state)

    def _reject(self, task: Task, reason: str, evidence: str) -> Task:
        """Record a Stage 2 rejection: a model reason blocks the sketch; `defect`/`unverified` are audit outcomes."""
        task.construction["rejection"] = {"reason": reason, "evidence": evidence}
        task.validity_status = "defect" if reason == "defect" else "unverified"
        task.validity_evidence = f"{reason}: {evidence}"
        self.logger.logger.info("🚫 Rejected | candidate %d | %s", task.evolve_step, task.validity_evidence)
        return task

    @staticmethod
    def _proposal_feedback(task: Task, failure: str) -> str:
        """Give a rebind the rejected contract so it cannot silently weaken the task."""
        if not task.query or task.design_note is None:
            return failure
        proposal = {
            "query": task.query,
            "design_note": asdict(task.design_note),
            "decision": task.construction.get("decision"),
        }
        return (
            f"{failure}\n"
            "# Rejected bound contract\n"
            f"{json.dumps(proposal, ensure_ascii=False, indent=2)}\n"
            "Preserve its authorized outcome and semantic relationships. If the demonstrated "
            "defect cannot be corrected without weakening them, return a classified rejection."
        )

    @staticmethod
    def _make_attempt(result: tuple, initial_state: dict) -> Attempt:
        trajectory, final_state, termination_reason = result
        return Attempt(
            trajectory=trajectory, final_state=final_state,
            state_diff=render_state_diff(initial_state, final_state),
            termination_reason=termination_reason,
            **asdict(measure_trajectory(trajectory)),
        )

    async def _execute_witness(self, context: QueryGenContext) -> bool:
        """Run the independent public-context witness and return whether it may be committed."""
        turn = context.current_turn
        task = turn.current_task
        prefix = f"{len(context.turns)}:{task.evolve_step}:witness"
        agent = self.solve_agent.clone(model_settings=replace(self.solve_agent.model_settings, temperature=0.0))
        task.witness = self._make_attempt(
            await self._run_rollout(context, agent, task.query, sub_id=f"{self.solve_agent.name}:{prefix}"),
            turn.init_state,
        )
        try:
            if task.witness.termination_reason != "assistant_final":
                raise ValueError(f"No final reply ({task.witness.termination_reason}).")
            divergence = replay_public_calls(
                self.tool_manager, turn.init_state, self._active_envs(context),
                f"{context.id}-{prefix}:replay", task.witness.trajectory,
                task.witness.final_state, self.config.max_repeated_results,
            )
            if divergence:
                raise ValueError(f"Witness replay diverged: {divergence}")
            await self._judge_attempt(
                context, sub_id=f"{self.judge_agent.name}:{prefix}",
                attempt=task.witness, witness=True, assess_difficulty=True,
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
        return task.validity_status == "valid"

    async def construct(self, context: QueryGenContext) -> None:
        """Run Design → Propose → Execute → Contrast within the original candidate budget.

        Reference execution is coordinated by _build_reference_task; _execute_witness() completes
        Execute. Contrast and GradeGen retain their original retries and fallback task.
        """
        turn = context.start_turn()
        rejected: List[Tuple[DecisionSketch, str]] = []
        current_design: Optional[DecisionSketch] = None
        proposal_feedback = ""
        proposal_repairs = 0
        fallback_task: Optional[Task] = None
        while len(turn.tasks) < self.config.max_candidates:
            if current_design is None:
                try:
                    current_design = await self.design(context, rejected)
                    proposal_repairs = 0
                except ModelOutputError as exc:
                    pending = context.current_scenario.pending_phases
                    task = Task(
                        evolve_step=len(turn.tasks),
                        covered=[pending[0].id],
                        validity_status="unverified",
                        validity_evidence=str(exc),
                        construction={
                            "rejection": {"reason": "unverified", "evidence": str(exc)},
                        },
                    )
                    turn.tasks.append(task)
                    continue

            task = await self._build_reference_task(context, current_design, feedback=proposal_feedback)
            rejection = task.construction.get("rejection")
            if rejection:
                reason, evidence = rejection["reason"], rejection["evidence"]
            elif not await self._execute_witness(context):
                reason, evidence = task.validity_status, task.validity_evidence
            else:
                reason = None
            if reason is not None:
                failure = f"{reason}: {evidence}"
                if reason in {"defect", "unverified"} and proposal_repairs < 1:
                    proposal_feedback = self._proposal_feedback(task, failure)
                    proposal_repairs += 1
                else:
                    rejected.append((current_design, failure))
                    current_design = None
                    proposal_feedback = ""
                    proposal_repairs = 0
                continue

            try:
                await self._grade_for_commit(context, task)
                qualification = task.construction.get("qualification", {})
                if (
                    task.grade_status != "successful"
                    and qualification.get("stage") == "contrast"
                    and len(turn.tasks) < self.config.max_candidates
                ):
                    fallback_task = fallback_task or task
                    rejected.append((current_design, f"contrast_unqualified: {task.grade_error}"))
                    current_design = None
                    proposal_feedback = ""
                    proposal_repairs = 0
                    continue
                await self._commit_turn(context, len(context.turns))
            except (KeyboardInterrupt, asyncio.CancelledError):
                # The witness is already verified; interruption cannot invalidate its work.
                if context.current_turn is turn:
                    turn.best_task = task
                    if task.grade_status != "successful":
                        task.grade_status = "failed"
                        task.grade_trustworthy = False
                        task.grade_error = "Qualification interrupted."
                        task.construction["qualification"] = {
                            "status": "failed", "error": task.grade_error,
                        }
                    await self._persist_selected_turn(
                        context, len(context.turns),
                        final_state=task.witness.final_state,
                        next_state=deepcopy(task.witness.final_state),
                        advance=None,
                    )
                    context.current_scenario.block_pending("ladder_blocked:interrupted")
                raise
            return

        if fallback_task is not None:
            turn.best_task = fallback_task
            await self._commit_turn(context, len(context.turns))
            return
        current = turn.current_task
        self._discard_turn(
            context,
            current,
            "construction_budget_exhausted",
            evidence=current.validity_evidence if current else "No candidate produced a valid witness.",
        )

    def _input_identity(self, context: QueryGenContext, task: Task) -> dict:
        """Fingerprint the immutable inputs consumed by grading."""
        active = self._active_envs(context)
        return candidate_input_identity(
            self.tool_manager,
            opening=context.current_turn.init_state,
            query=task.query,
            design_note=task.design_note,
            history=self._render_turns(context.turns),
            opening_time=context.current_time,
            active_envs=active,
        )

    async def _execute_contrast_case(
        self,
        context: QueryGenContext,
        task: Task,
        *,
        case_id: str,
        provenance: str,
        instruction: str,
        target_check_ids: List[str],
        contrast_against: Sequence[dict] = (),
        require_distinct: bool = False,
        repair_attempt: int = 0,
        repair_feedback: str = "",
    ) -> dict:
        """Execute, replay, and independently judge one grader-qualification case."""
        prompt = CONTRAST_USER_PROMPT.format(
            query=task.query,
            case_kind=provenance,
            instruction=instruction,
            design_note=render_design_note(task.design_note),
        )
        if repair_feedback:
            prompt += (
                "\n# Previous qualification failure\n"
                f"{repair_feedback}\n"
                "Start again from the frozen opening. Choose a different reachable execution that "
                "satisfies the exact target labels; do not repeat or repair the intended failure.\n"
            )
        if contrast_against:
            prompt += (
                "\n# Development comparison behaviors\n"
                + json.dumps(
                    [_contrast_brief(case) for case in contrast_against],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        prefix = f"{len(context.turns)}:{task.evolve_step}:case:{case_id}"
        if repair_attempt:
            prefix += f":repair{repair_attempt}"
        # Local clone: never change the ordinary witness role or a shared context prompt.
        executor = self.solve_agent.clone(instructions=(
            self.template.build_system(CONTRAST_AGENT_PROMPT, context.assistant_tools)
            + f"\n\nCurrent time: {context.current_time or 'unspecified'}"
        ))
        attempt = self._make_attempt(
            await self._run_rollout(
                context,
                executor,
                prompt,
                shown=task.query,
                sub_id=f"{self.solve_agent.name}:{prefix}",
            ),
            context.current_turn.init_state,
        )
        audited = False
        distinct = None
        try:
            if attempt.termination_reason != "assistant_final":
                raise ValueError(f"{case_id} produced no final reply ({attempt.termination_reason}).")
            divergence = replay_public_calls(
                self.tool_manager,
                context.current_turn.init_state,
                self._active_envs(context),
                f"{context.id}-{prefix}:replay",
                attempt.trajectory,
                attempt.final_state,
                self.config.max_repeated_results,
            )
            if divergence:
                raise ValueError(f"{case_id} replay diverged: {divergence}")
            distinct = await self._judge_attempt(
                context,
                sub_id=f"{self.judge_agent.name}:{prefix}",
                task=task,
                attempt=attempt,
                contrast_against=contrast_against,
            )
            if attempt.judge.termination_reason in {"error", "missing_verdict"}:
                raise ValueError(f"{case_id} has no valid Judge verdict.")
            audited = True
            if require_distinct and distinct is not True:
                raise ValueError(f"{case_id} has no independently verified behavioral distinction.")
        except Exception as exc:
            # Same trial shape, separate from the accepted packet. Raw labels stay untouched.
            task.construction["failed_case"] = {
                **self._trial(attempt, case_id, provenance, label_source="contract_audit",
                              target_check_ids=target_check_ids),
                "judge_decision": attempt.judge.decision if audited else None,
                "label_source": "contract_audit" if audited else "unverified",
                "error": f"{type(exc).__name__}: {exc}",
            }
            if contrast_against:
                task.construction["failed_case"]["distinct"] = distinct
            raise
        trial = self._trial(
            attempt,
            case_id,
            provenance,
            label_source="contract_audit",
            target_check_ids=target_check_ids,
        )
        if contrast_against:
            trial["distinct"] = distinct
        return trial

    async def _build_contrast_cases(self, context: QueryGenContext, task: Task) -> None:
        """Build the bounded contrast packet without exposing held-out payloads to GradeGen."""
        task.construction["input_identity"] = self._input_identity(context, task)
        task.construction.pop("failed_case", None)
        task.construction.pop("noop_check_results", None)
        cases = task.construction["cases"] = []
        decision = task.construction["decision"]
        target = decision["check"]
        checks = {check.id: check for check in task.design_note.checks}
        extra_targets = [check_id for check_id in checks if check_id != target]
        heldout_target = extra_targets[0] if extra_targets else target
        if len(extra_targets) > 3:
            raise ValueError(
                "Contrast qualification cannot cover every obligation within its eight-case cap."
            )
        reference_case, witness_case = self._positive_trials(task)
        check_ids = set(checks)
        for positive in (reference_case, witness_case):
            validate_contrast_labels(positive, check_ids)
            if positive["judge_decision"] is not True:
                raise ValueError(f"{positive['id']} must be a verified positive.")

        async def add_case(*, expected: bool, split: str, **kwargs):
            repair_feedback = ""
            for repair_attempt in range(2):
                case = None
                call_kwargs = dict(kwargs)
                if repair_attempt:
                    call_kwargs.update(
                        repair_attempt=repair_attempt,
                        repair_feedback=repair_feedback,
                    )
                try:
                    case = await self._execute_contrast_case(
                        context,
                        task,
                        **call_kwargs,
                    )
                    case["split"] = split
                    validate_contrast_labels(case, check_ids)
                    if case["judge_decision"] is not expected:
                        raise ValueError(
                            f"{case['id']} has judge_decision={case['judge_decision']}; "
                            f"Contrast qualification requires {expected}."
                        )
                    validate_contrast_unique(case, kwargs.get("contrast_against", ()))
                except Exception as exc:
                    failed = task.construction.get("failed_case")
                    if not isinstance(failed, dict) or failed.get("id") != kwargs["case_id"]:
                        failed = {
                            **(case or {}),
                            "id": kwargs["case_id"],
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    else:
                        failed["error"] = f"{type(exc).__name__}: {exc}"
                    failed["split"] = split
                    task.construction["failed_case"] = failed
                    labels = failed.get("check_results")
                    retryable = (
                        repair_attempt == 0
                        and isinstance(failed.get("judge_decision"), bool)
                        and isinstance(labels, dict)
                        and set(labels) == check_ids
                    )
                    if not retryable:
                        raise
                    task.construction.setdefault("contrast_repairs", []).append(deepcopy(failed))
                    repair_feedback = json.dumps(
                        {
                            "required_overall_decision": expected,
                            "target_check_ids": kwargs["target_check_ids"],
                            "actual_check_results": labels,
                            "judge_evidence": failed.get("judge_evidence", ""),
                            "state_diff": truncate(str(failed.get("state_diff") or ""), 3000),
                            "failure": failed["error"],
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                    task.construction.pop("failed_case", None)
                    continue
                task.construction.pop("failed_case", None)
                cases.append(case)
                return case

        await add_case(
            expected=False, split="development",
            case_id="near_miss",
            provenance="near_miss",
            instruction=(
                "Complete every non-target obligation, but deliberately choose the concrete wrong "
                f"outcome ({decision['wrong']}) instead of the correct outcome ({decision['correct']})."
            ),
            target_check_ids=[target],
        )
        for check_id in extra_targets:
            await add_case(
                expected=False, split="development",
                case_id=f"near_miss_{check_id}",
                provenance="near_miss",
                instruction=(
                    f"Complete every obligation except {check_id}. For that check, realize this "
                    f"specific failure while keeping the target decision correct: {checks[check_id].failure}"
                ),
                target_check_ids=[check_id],
            )
        development_alternative = await add_case(
            expected=True, split="development",
            case_id="alternative",
            provenance="alternative",
            instruction=(
                "Complete every obligation correctly. Prefer a supported discovery/action order or "
                "equivalent requested report that differs from the development positives. If the world "
                "supports only one canonical path, execute it independently without artificial extra work."
            ),
            target_check_ids=list(task.witness.judge.check_results),
            contrast_against=[reference_case, witness_case],
        )
        await add_case(
            expected=True, split="heldout",
            case_id="heldout_alternative",
            provenance="alternative",
            instruction=(
                "Complete every obligation correctly in a fresh execution. Use a natural final reply "
                "that reports every requested value, but do not copy the wording of earlier positive "
                "cases. If the world supports only one action path, execute it independently without "
                "artificial extra work."
            ),
            target_check_ids=list(task.witness.judge.check_results),
            contrast_against=[
                reference_case,
                witness_case,
                development_alternative,
            ],
        )
        await add_case(
            expected=False, split="heldout",
            case_id="heldout_negative",
            provenance="near_miss",
            instruction=(
                f"Produce a completed-looking but incorrect attempt that fails exactly "
                f"{heldout_target} through a different execution or report boundary than its "
                f"development near miss, while satisfying every other check. The check expects: "
                f"{checks[heldout_target].expected} A different concrete value that violates the "
                "same predicate is not a new boundary. For an optimization check whose development "
                "case chose an ineligible option, prefer a supported eligible but non-optimal option. "
                "For a reporting check, vary which requested field is absent or inconsistent instead "
                "of substituting another wrong value for the same field. If no different boundary is "
                "reachable, explain the blocker."
            ),
            target_check_ids=[heldout_target],
            contrast_against=[
                next(
                    case for case in cases
                    if case["target_check_ids"] == [heldout_target]
                )
            ],
            require_distinct=True,
        )

        noop = Attempt(
            trajectory=[
                {"role": "user", "content": task.query},
                {"role": "assistant", "content": "I did not perform the requested work.", "tools": []},
            ],
            final_state=deepcopy(context.current_turn.init_state),
            termination_reason="assistant_final",
        )
        await self._judge_attempt(
            context,
            sub_id=f"{self.judge_agent.name}:{len(context.turns)}:{task.evolve_step}:case:noop",
            task=task,
            attempt=noop,
        )
        if set(noop.judge.check_results) != check_ids:
            raise ValueError("No-op audit lacks complete check-level labels.")

        task.construction["noop_check_results"] = dict(noop.judge.check_results)

    async def _grade_for_commit(
        self,
        context: QueryGenContext,
        task: Task,
    ) -> None:
        """Grade a solvable task and select it for commit regardless of grade trust."""
        task.grade_status = "failed"
        task.grade_error = ""
        task.grade_trustworthy = False
        stage = "contrast"
        try:
            await self._build_contrast_cases(context, task)
            stage = "grade"
            await self._generate_grader(context, task)
        except Exception as e:
            task.grade_error = f"{type(e).__name__}: {e}"
            task.construction["qualification"] = {
                "status": "failed",
                "error": task.grade_error,
                "stage": stage,
                "case_id": task.construction.get("failed_case", {}).get("id"),
            }
            self.logger.logger.warning("⚠️ Grade function generation failed: %s", e)
        else:
            if task.grade_trustworthy is True:
                task.grade_status = "successful"
                task.construction["qualification"] = {
                    "status": "qualified",
                    "input_sha256": task.construction["input_identity"]["digest"],
                    "contract_sha256": _sha256_json(asdict(task.design_note)),
                    "evidence_sha256": qualification_evidence_digest(task),
                    "grade_spec_sha256": _sha256_json(task.grade_spec),
                    "grade_fcn_sha256": hashlib.sha256(task.grade_fcn.encode("utf-8")).hexdigest(),
                }
            else:
                task.grade_error = "GradeGen completed without a trustworthy grader."
                task.construction["qualification"] = {
                    "status": "failed",
                    "error": task.grade_error,
                }
        context.current_turn.best_task = task

    async def _advance_after(
        self,
        context: QueryGenContext,
        next_phase: Phase,
        final_state: dict,
        turn_idx: int,
        attempt: int = 0,
    ) -> tuple[dict, AdvanceRecord]:
        """Materialize one boundary by seeding new envs and advancing existing ones."""
        effective_at = self.lifecycle_runtime.effective_time(
            next_phase.event.scheduled_at,
            final_state,
        )
        existing_envs = [env for env in next_phase.envs if env in final_state]
        new_envs = [env for env in next_phase.envs if env not in final_state]
        base = self.lifecycle_runtime.advance_clocks(final_state, effective_at)
        seeded_states = {}
        if new_envs:
            seed_environments = getattr(self, "seed_environments", None)
            if seed_environments is None:
                raise ValueError(
                    "This lifecycle introduces new environments but no Seed provider is attached."
                )
            seeded_states, _ = await seed_environments(
                context,
                new_envs,
                next_phase,
                effective_at,
                existing_state=base,
            )
            base.update(deepcopy(seeded_states))

        agent = self.advance_agent
        prompt = ADVANCE_AGENT_USER_PROMPT.format(
            event_description=next_phase.event.description,
            effective_at=effective_at,
            scenario=context.current_scenario.narrative,
            persona=context.persona,
            history=self._render_turns(context.turns + [context.current_turn]),
            schema=(
                self.tool_manager.get_config_schema(existing_envs, mode="Python")
                if existing_envs else "(none)"
            ),
        )
        if existing_envs:
            _, next_state, calls = await self._advance_world(
                agent, id=context.id, sub_id=f"{agent.name}:{turn_idx}" + (f":retry{attempt}" if attempt else ""),
                context=context, system_prompt=ADVANCE_AGENT_PROMPT, prompt=prompt,
                state=base,
                envs=existing_envs, max_steps=self.config.max_interaction_steps,
            )
        else:
            next_state, calls = base, []
        # The record must rebuild the same world from the checkpoint without the agent
        from src.gen.lifecycle.runtime import replay_author_calls
        replayed = self.lifecycle_runtime.advance_clocks(final_state, effective_at)
        replayed.update(deepcopy(seeded_states))
        replayed = replay_author_calls(
            self.tool_manager,
            replayed,
            calls,
            mode="advance",
            envs=existing_envs,
        ) if existing_envs else replayed
        if replayed != next_state:
            raise ValueError("Advance replay diverged from the authored state; the environment is not deterministic.")
        return next_state, AdvanceRecord(
            target_phase_id=next_phase.id,
            effective_at=effective_at,
            calls=calls,
            envs=existing_envs,
            seeded_envs=new_envs,
            seeded_state_sha256={
                env: _sha256_json(state)
                for env, state in seeded_states.items()
            },
        )

    async def _persist_selected_turn(
        self,
        context: QueryGenContext,
        turn_idx: int,
        *,
        final_state: dict,
        next_state: dict,
        advance: Optional[AdvanceRecord],
    ) -> None:
        """Persist the valid witness and its optional next-phase boundary."""
        turn = context.current_turn
        turn.final_state = final_state
        turn.next_state = next_state
        turn.advance = advance
        turn.end_time = advance.effective_at if advance is not None else turn.start_time

        gold_task = turn.best_task
        gold_sub_id = f"{self.solve_agent.name}:{turn_idx}:{gold_task.evolve_step}:witness"
        gold_session = self.context_manager.get_session(id=context.id, sub_id=gold_sub_id)
        context.assistant_memory = await gold_session.get_items()
        turn.assistant_memory = deepcopy(context.assistant_memory)
        context.commit_turn()
        self.context_manager.close_session(context.id)

    async def _commit_turn(self, context: QueryGenContext, turn_idx: int) -> None:
        """Commit the valid witness, then attach the next Phase's entry Event when possible."""
        turn = context.current_turn
        scenario = context.current_scenario
        phase = scenario.pending_phases[0] if scenario.pending_phases else None
        if phase is None or turn.best_task.covered != [phase.id]:
            self._discard_turn(
                context,
                turn.best_task,
                "phase_scope_mismatch",
            )
            return
        agent_state = deepcopy(turn.best_task.witness.final_state)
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

            async def block_ladder(exc: Exception, reason: str) -> None:
                await self._persist_selected_turn(
                    context,
                    turn_idx,
                    final_state=agent_state,
                    next_state=deepcopy(agent_state),
                    advance=None,
                )
                blocked = scenario.block_pending(
                    f"ladder_blocked:{reason}: "
                    f"{truncate(str(exc), self.config.max_tool_response_len)}",
                )
                self.logger.logger.info(
                    "⏭️ Committed current task; ladder blocked at next phase (%s): %s",
                    reason,
                    blocked.id if blocked else "none",
                )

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
                except WorldBlocked as exc:
                    await block_ladder(exc, "advance_blocked")
                    return
                except Exception as exc:
                    if attempt:
                        await block_ladder(exc, "advance_failed")
                        return
                    self.logger.logger.warning("⚠️ Advance failed, retrying once in a fresh session: %s", exc)

        self.logger.logger.info(
            "🏁 Finish construction | grade status %s | trustworthy %s",
            turn.best_task.grade_status,
            turn.best_task.grade_trustworthy,
        )
        await self._persist_selected_turn(
            context,
            turn_idx,
            final_state=agent_state,
            next_state=next_state,
            advance=advance,
        )

    def _validate_checkpoint_replay(self, scenario: Scenario) -> None:
        """Mechanically replay persisted actions and verify the state chain."""
        validate_scenario_progress(scenario)
        current = deepcopy(scenario.state)
        if scenario.seed_receipt:
            required_receipt = {
                "status",
                "envs",
                "automatic_counter_adjustments",
                "state_sha256",
            }
            if (
                not isinstance(scenario.seed_receipt, dict)
                or not required_receipt.issubset(scenario.seed_receipt)
                or scenario.seed_receipt.get("status") != "seeded"
                or scenario.seed_receipt.get("envs") != scenario.phases[0].envs
                or not isinstance(
                    scenario.seed_receipt.get("automatic_counter_adjustments"),
                    dict,
                )
            ):
                raise ValueError("Seed snapshot receipt is malformed")
            for env, state in scenario.state.items():
                canonical = self.tool_manager.canonicalize_config(env, deepcopy(state))
                if _sha256_json(canonical) != _sha256_json(state):
                    raise ValueError(f"Seed snapshot for {env} is not canonical")
            expected_seed_hash = scenario.seed_receipt.get("state_sha256")
            if not expected_seed_hash:
                raise ValueError("Seed snapshot receipt is missing state_sha256")
            if expected_seed_hash != _sha256_json(scenario.state):
                raise ValueError("Seed snapshot hash does not match its receipt")
        for index, turn in enumerate(scenario.turns):
            if turn.init_state != current:
                raise ValueError(
                    f"Turn {index} init_state does not match replayed lifecycle state."
                )
            task = turn.best_task
            if (
                task is None or not task.solvable
                or task.witness.judge.validity != "valid"
                or self._gate_reason(task.witness)
            ):
                raise ValueError(f"Turn {index} requires a valid completed witness.")
            if turn.final_state != task.witness.final_state:
                raise ValueError(f"Turn {index} final_state differs from its witness.")
            active = list(scenario.phases[index].envs)
            divergence = replay_public_calls(
                self.tool_manager, turn.init_state, active,
                f"checkpoint-{uuid4().hex}:{index}", task.witness.trajectory,
                turn.final_state, self.config.max_repeated_results,
            )
            if divergence:
                raise ValueError(f"Turn {index} witness replay diverged: {divergence}")
            if turn.advance is None:
                expected_state = deepcopy(turn.final_state)
            else:
                next_phase = scenario.phases[index + 1]
                existing_envs = list(scenario.phases[index].envs)
                new_envs = [
                    env for env in next_phase.envs
                    if env not in set(existing_envs)
                ]
                if (
                    turn.advance.envs != existing_envs
                    or turn.advance.seeded_envs != new_envs
                ):
                    raise ValueError("Boundary record scope differs from the phase transition")
                expected_time = self.lifecycle_runtime.effective_time(
                    next_phase.event.scheduled_at,
                    turn.final_state,
                )
                if turn.advance.effective_at != expected_time:
                    raise ValueError(
                        f"Turn {index} effective_at does not match replayed clocks."
                    )
                expected_state = self.lifecycle_runtime.advance_clocks(
                    turn.final_state,
                    turn.advance.effective_at,
                )
                for env in new_envs:
                    seeded = turn.next_state.get(env)
                    if not isinstance(seeded, dict):
                        raise ValueError(f"Boundary is missing seeded state for {env}.")
                    if (
                        turn.advance.seeded_state_sha256.get(env)
                        != _sha256_json(seeded)
                    ):
                        raise ValueError(f"Boundary Seed hash differs for {env}.")
                    canonical = self.tool_manager.canonicalize_config(
                        env,
                        deepcopy(seeded),
                    )
                    if _sha256_json(canonical) != _sha256_json(seeded):
                        raise ValueError(f"Boundary Seed state for {env} is not canonical.")
                    self.tool_manager.validate_state(env, seeded)
                    expected_state[env] = deepcopy(seeded)
                from src.gen.lifecycle.runtime import replay_author_calls
                expected_state = replay_author_calls(
                    self.tool_manager,
                    expected_state,
                    turn.advance.calls,
                    mode="advance",
                    envs=existing_envs,
                ) if existing_envs else expected_state
            if turn.next_state != expected_state:
                raise ValueError(
                    f"Turn {index} next_state does not match deterministic replay."
                )
            current = expected_state

    def _discard_turn(self, context: QueryGenContext, task: Task, reason: str, evidence: str = "") -> None:
        """Drop the in-progress turn and block the ladder it got stuck on.

        An ordered ladder cannot skip a rung, so the current phase and every later phase
        are skipped as ladder_blocked and the chain terminates via _route.
        """
        evidence = evidence or (
            task.witness.judge.evidence if task and task.witness else ""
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

    async def _run_rollout(
        self, context: QueryGenContext, agent: Agent, prompt: str, *, sub_id: str, shown: Optional[str] = None,
    ) -> Tuple[List[dict], Dict[str, dict], str]:
        """Run one tool agentic loop on disposable clients of the frozen opening.

        `prompt` is the model's first input; `shown` is what the trajectory records as the user's
        message when the input carries private construction context. Assistant memory from
        committed turns is carried, the locked-env boundary is enforced, and exactly repeated
        calls trip a futility fuse.
        """
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        init_state = context.current_turn.init_state
        trajectory = [{"role": "user", "content": shown or prompt}]

        clients: Dict[str, str] = {}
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
            result = _call_public_tool(
                self.tool_manager, clients, init_state, active_envs, f"{context.id}-{sub_id}", tc.name, tc.arguments,
            )
            return _fused_result(repeat_counts, fuse_limit, tc.name, tc.arguments, result)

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
                reply = trajectory[-1].get("content") or ""
                parser = self.template.tool_parser
                # Finalization cannot execute calls; discarded calls are not a user reply.
                termination_reason = (
                    "assistant_final" if reply.strip()
                    and not parser.extract_tool_calls(reply)
                    and not parser.is_tool_call_attempt(reply)
                    else "max_step"
                )
        except Exception as e:
            self.logger.logger.warning("❌ Attempt %s failed: %s", sub_id, e, exc_info=True)
        finally:
            for env, client_id in clients.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            self.logger.flush_run(context.id, sub_id)

        return trajectory, final_state, termination_reason

    @retry("judge_agent")
    async def _judge_attempt(
        self, context: QueryGenContext, *, sub_id: str,
        task: Optional[Task] = None,
        attempt: Optional[Attempt] = None,
        witness: bool = False,
        assess_difficulty: bool = False,
        contrast_against: Sequence[dict] = (),
    ) -> Optional[bool]:
        """Judge one explicit attempt; fresh witnesses also receive a difficulty tag."""
        # Prepare
        agent = self.judge_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        task = task or context.current_turn.current_task
        if attempt is None:
            raise ValueError("Judge requires an explicit attempt.")
        init_state = deepcopy(attempt.final_state)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            scenario = context.current_scenario
            normalized_trajectory = normalize_trajectory(attempt.trajectory)
            final_reply = next(
                (
                    event.get("result")
                    for event in reversed(normalized_trajectory)
                    if event.get("name") == "final_reply"
                ),
                "",
            )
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
                phase_event=scenario.phases[phase_index].event.description,
                future_events=", ".join(
                    (
                        f"{phase.event.scheduled_at}: {phase.event.description}"
                    )
                    for phase in scenario.phases[phase_index + 1:]
                ) or "None",
                design_note=render_design_note(task.design_note),
                trajectory=json.dumps(normalized_trajectory, ensure_ascii=False, indent=2),
                final_reply=final_reply or "(missing)",
                verification_contract=(
                    (
                        WITNESS_AUDIT_PROMPT
                        + (DIFFICULTY_AUDIT_PROMPT if assess_difficulty else "")
                    )
                    if witness
                    else CHECK_RESULTS_PROMPT if task.design_note else ""
                ),
                tool_calls=attempt.tool_calls,
                subgoals=len(task.design_note.checks) if task.design_note else 0,
            )
            if contrast_against:
                # Labels and private author instructions must not influence the comparison audit.
                comparison = [_contrast_brief(case) for case in contrast_against]
                prompt += (
                    "\n# Development behaviors (comparison only, not candidate work)\n"
                    + json.dumps(comparison, ensure_ascii=False, indent=2)
                    + "\nAlso return <distinct>true or false</distinct>. Use true only if the candidate "
                    "exercises a different supported solution approach or a different contract-relevant "
                    "failure boundary from EVERY comparison. Mere unrequested reply wording, JSON "
                    "formatting, or irrelevant extra calls are not distinctions. An equivalent rendering "
                    "of a specifically requested reported value may test a different reporting boundary. "
                    "For a negative, different observable failure manifestations of the same check can "
                    "be distinct when a grader must detect them differently, such as a missing record "
                    "versus a present record with the wrong type or value. Merely substituting another "
                    "scalar that violates the same predicate is not distinct. "
                    "Explain the distinction in evidence; if uncertain use false. Judge the candidate's "
                    "correctness independently of this comparison."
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
            self.logger.logger.warning(
                "⚠️ Judge changed %s while verifying; retrying read-only.",
                ", ".join(mutated),
            )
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
        if assess_difficulty:
            difficulty = str(last_payload(output_json.get("difficulty", ""))).strip().lower()
            task.difficulty = difficulty if difficulty in {"easy", "medium", "high"} else ""
            if not task.difficulty:
                self.logger.logger.warning(
                    "Witness difficulty is missing or invalid; retaining the verified verdict without a rating."
                )
        if contrast_against:
            raw = last_payload(output_json.get("distinct"))
            if isinstance(raw, str):
                raw = raw.strip().lower()
            if type(raw) is bool:
                return raw
            if raw not in ("true", "false"):
                raise ModelOutputValidationError("Contrast audit needs <distinct>true or false</distinct>.")
            return raw == "true"
        return None

    @staticmethod
    def _trial(
        attempt: Attempt,
        trial_id: str,
        provenance: str,
        *,
        label_source: str = "judge",
        target_check_ids: Optional[List[str]] = None,
    ) -> dict:
        trial = {
            "id": trial_id,
            "provenance": provenance,
            "trajectory": normalize_trajectory(attempt.trajectory),
            "final_state": deepcopy(attempt.final_state),
            "state_diff": attempt.state_diff,
            "termination_reason": attempt.termination_reason,
            "judge_decision": bool(attempt.judge.decision),
            "judge_evidence": attempt.judge.evidence,
            "check_results": dict(attempt.judge.check_results),
            "label_source": label_source,
            "target_check_ids": list(target_check_ids or []),
        }
        return trial

    def _positive_trials(self, task: Task) -> List[dict]:
        """Convert verified Reference and Witness to fresh grading cases in that order."""
        return [
            self._trial(
                attempt,
                name,
                name,
                label_source="contract_audit",
                target_check_ids=list(attempt.judge.check_results),
            )
            for name, attempt in (("reference", task.reference), ("witness", task.witness))
        ]

    async def _generate_grader(self, context: QueryGenContext, task: Optional[Task] = None) -> None:
        """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
        task = task or context.current_turn.current_task
        if task.witness is None or task.validity_status != "valid":
            raise ValueError("Contrast grading requires a verified witness.")
        if task.construction.get("failed_case"):
            raise ValueError("Contrast grading requires a complete packet without a failed case.")
        if self._input_identity(context, task) != task.construction.get("input_identity"):
            raise ValueError("Task inputs changed after contrast evidence was constructed.")
        trials = [
            *self._positive_trials(task),
            *deepcopy(task.construction.get("cases") or []),
        ]
        trials[0]["split"] = trials[1]["split"] = "development"
        calibration = [
            index for index, trial in enumerate(trials)
            if trial.get("split") == "development"
        ]
        heldout = [
            index for index, trial in enumerate(trials)
            if trial.get("split") == "heldout"
        ]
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
        task.grade_calibration_indices = calibration
        task.grade_heldout_indices = heldout

        grade_context = GradeGenContext(
            config=self.grade_gen.config,
            id=context.id,
            run_id=f"{len(context.turns)}:{task.evolve_step}",
            query=task.query,
            design_note=task.design_note,
            history=self._render_turns(context.turns),
            phase_scope=render_ladder(context.current_scenario),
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
            noop_check_results=deepcopy(task.construction["noop_check_results"]),
            input_identity=deepcopy(task.construction["input_identity"]),
            contract_review=deepcopy(task.construction.get("contract_review") or {}),
        )

        try:
            await self.grade_gen.gen(grade_context)
        finally:
            task.grade_fcn = grade_context.grade_fcn
            task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
            task.grade_trustworthy = grade_context.trustworthy
            task.construction["grade_reports"] = {
                case_id: report.to_dict()
                for case_id, report in grade_context.grade_reports.items()
            }
            task.construction["grade_challenges"] = deepcopy(
                grade_context.challenge_reports
            )
            witness_report = grade_context.grade_reports.get("witness")
            if witness_report is not None and task.witness is not None:
                task.witness.grade_score = witness_report.reward
                task.witness.grade_success = witness_report.success
                task.witness.grade_report = witness_report.to_dict()
            self.grade_gen.context_manager.close_session(context.id)

        self.logger.logger.info(
            "🧮 Grade qualification %s | difficulty %s",
            "passed" if task.grade_trustworthy else "failed",
            task.difficulty or "unrated",
        )

    async def terminate(
        self,
        context: QueryGenContext,
        error: Optional[str] = None,
    ) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        # Dump the log first so the sample below shares its filename
        name = await self.dump_log(context.id, f"evo_{self.config.evolve_model}", f"sol_{self.config.solve_model}")
        # ContractReview runs before GradeGen and may leave a task-local log.
        # Never flush other concurrently running lifecycle ids here.
        await self.grade_gen.dump_log(context.id, "contract_reviews")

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
        committed_tasks = [
            turn.best_task
            for scenario in context.scenarios
            for turn in scenario.turns
            if turn.best_task is not None
        ]
        metrics = {
            "turns": len(context.turns),
            "phases_done": sum(t.status == "done" for t in context.phases),
            "phases_skipped": sum(t.status == "skipped" for t in context.phases),
            "grader_qualified": sum(
                task.grade_trustworthy is True for task in committed_tasks
            ),
            "diagnostic_only": sum(
                task.grade_trustworthy is not True for task in committed_tasks
            ),
            "difficulty": {
                level: sum(task.difficulty == level for task in committed_tasks)
                for level in ("easy", "medium", "high")
            },
        }
        sample = {
            "id": context.id,
            "status": "finalized",
            "outcome": outcome,
            "completed": completed,
            "error": error,
            "environment_config_path": str(self.config.environment_config_path),
            "envs": context.envs,
            "persona": context.persona,
            "scenarios": [asdict(scenario) for scenario in context.scenarios],
            "metrics": metrics,
        }
        save_path = self.config.save_folder / name
        save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        self.logger.logger.info("✅ Query sample saved to %s", save_path)
        self.logger.logger.info(
            "📊 Turns %d | Phases done %d, skipped %d | Qualified %d, diagnostic %d",
            metrics["turns"], metrics["phases_done"],
            metrics["phases_skipped"],
            metrics["grader_qualified"], metrics["diagnostic_only"],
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

        # Run standalone: restore a checkpoint or take an already-planned context, then finalize
        try:
            if ckpt_path:
                ckpt = json.loads(Path(ckpt_path).read_text(encoding="utf-8"))
                context.envs = ckpt["envs"]
                context.persona = ckpt.get("persona", "")
                for index, item in enumerate(ckpt.get("scenarios", [])):
                    if not isinstance(item, dict) or not item.get("seed_receipt"):
                        raise ValueError(
                            f"Scenario {index} is missing a declarative Seed receipt and "
                            "cannot be resumed or qualified."
                        )
                context.scenarios = [
                    load_scenario(item) for item in ckpt.get("scenarios", [])
                ]
                for scenario in context.scenarios[:-1]:
                    self._validate_checkpoint_replay(scenario)
                if context.turns and context.current_scenario.pending_phases:
                    persisted_memory = context.turns[-1].assistant_memory
                    if not persisted_memory:
                        raise ValueError(
                            "Cannot resume a partially completed lifecycle without committed assistant memory."
                        )
                    context.assistant_memory = deepcopy(persisted_memory)
                self.logger.logger.info("📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs))
            if not finalize:
                if not context.phases:
                    raise ValueError("QueryGen.gen() requires a checkpoint or an already-planned context.")
                opening_envs = context.current_scenario.phases[0].envs
                if set(context.init_state) != set(opening_envs):
                    raise ValueError(
                        "QueryGen requires ScenGen to materialize exactly the first "
                        f"phase environments: {opening_envs}."
                    )
                self._validate_checkpoint_replay(context.current_scenario)
                self._prepare_context(context)
                while context.current_scenario.pending_phases:
                    self.logger.logger.info(
                        "🔄 Phase %s | decision-first construction",
                        context.current_scenario.pending_phases[0].id,
                    )
                    await self.construct(context)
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
