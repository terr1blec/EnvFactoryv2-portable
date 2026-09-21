"""Coordinate QueryGen stages, lifecycle progress, and persistence."""
import asyncio
import hashlib
import json
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from dotenv import load_dotenv
from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
from src.gen.task_contract import DecisionSketch
from src.gen.grade_gen import GradeGen, GradeGenConfig
from src.tools.tool_manager import ToolManager
from src.utils.decorator import ModelOutputError
from src.utils.parser import truncate
from src.gen.query_gen.instructions import (
    get_judge_agent_instructions,
    get_solve_agent_instructions,
    get_world_agent_instructions,
)
from src.gen.query_gen.query import (
    AdvanceRecord,
    Phase,
    Scenario,
    Task,
    Turn,
    Attempt,
    load_scenario,
    render_turns,
    validate_scenario_progress,
)
from src.gen.query_gen.prompts import (
    ADVANCE_AGENT_PROMPT,
    ADVANCE_AGENT_USER_PROMPT,
    PROPOSE_AGENT_PROMPT,
    DESIGN_AGENT_PROMPT,
    SOLVE_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT,
)

from . import design, propose, execute, contrast, grade
from .execute import _JUDGE_MAX_TOKENS, replay_public_calls
from .grade import _sha256_json, qualification_evidence_digest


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

    def _render_turns(self, turns: List[Turn]) -> str:
        return render_turns(turns)

    def _render_evidence_history(self, turns: List[Turn]) -> str:
        """Render full committed trajectories for agents that verify process evidence."""
        blocks = [
            f"## Turn {i+1}\n- [user] {turn.best_task.query}\n"
            f"{execute.format_trajectory(self, turn.best_task.witness.trajectory)}"
            for i, turn in enumerate(turns)
            if turn.best_task and turn.best_task.witness
        ]
        return "\n\n".join(blocks) if blocks else "No previous conversation."

    async def design(
        self,
        context: QueryGenContext,
        rejected: Sequence[Tuple[DecisionSketch, str]] = (),
    ) -> DecisionSketch:
        """Design a sketch using the shared generator runtime."""
        return await design.design(self, context, rejected)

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
            proposal = await propose.propose(self, context,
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

        task = await propose.review_contract(self, context, task)
        if task.construction.get("rejection"):
            return task
        await execute.execute_reference(self, context, task)
        return await execute.audit_reference(self, context, task)

    async def rollout(
        self,
        context: QueryGenContext,
        task: Task,
        *,
        mode: str,
        case_id: str = "",
        provenance: str = "",
        instruction: str = "",
        contrast_against: Sequence[dict] = (),
        repair_attempt: int = 0,
        repair_feedback: str = "",
    ) -> Attempt:
        """Run one role without advancing the pipeline or auditing its result."""
        return await execute.rollout(
            self, context, task, mode=mode, case_id=case_id, provenance=provenance,
            instruction=instruction, contrast_against=contrast_against,
            repair_attempt=repair_attempt, repair_feedback=repair_feedback,
        )

    def _reject(self, task: Task, reason: str, evidence: str) -> Task:
        """Record a Stage 2 rejection: a model reason blocks the sketch; `defect`/`unverified` are audit outcomes."""
        task.construction["rejection"] = {"reason": reason, "evidence": evidence}
        task.validity_status = "defect" if reason == "defect" else "unverified"
        task.validity_evidence = f"{reason}: {evidence}"
        self.logger.logger.info("🚫 Rejected | candidate %d | %s", task.evolve_step, task.validity_evidence)
        return task

    async def construct(self, context: QueryGenContext) -> None:
        """Run Design → Propose → Execute → Contrast within the original candidate budget.

        Reference execution is coordinated by _build_reference_task; execute_witness() completes
        Execute. Qualification failures preserve the verified task for SFT.
        """
        turn = context.start_turn()
        rejected: List[Tuple[DecisionSketch, str]] = []
        current_design: Optional[DecisionSketch] = None
        proposal_feedback = ""
        proposal_repairs = 0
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

            # Both execution roles start from the same frozen turn state.
            task = await self._build_reference_task(context, current_design, feedback=proposal_feedback)
            rejection = task.construction.get("rejection")
            if rejection:
                reason, evidence = rejection["reason"], rejection["evidence"]
            elif not await execute.execute_witness(self, context):
                reason, evidence = task.validity_status, task.validity_evidence
            else:
                reason = None
            if reason is not None:
                failure = f"{reason}: {evidence}"
                if reason in {"defect", "unverified"} and proposal_repairs < 1:
                    proposal_feedback = propose.proposal_feedback(task, failure)
                    proposal_repairs += 1
                else:
                    rejected.append((current_design, failure))
                    current_design = None
                    proposal_feedback = ""
                    proposal_repairs = 0
                continue

            try:
                await self._grade_for_commit(context, task)
                # Qualification failures do not invalidate a publicly solved task.
                # Commit it for SFT; RL still requires a verified grade function.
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

        current = turn.current_task
        self._discard_turn(
            context,
            current,
            "construction_budget_exhausted",
            evidence=current.validity_evidence if current else "No candidate produced a valid witness.",
        )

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
            await contrast.build_contrast_cases(self, context, task)
            stage = "grade"
            await grade.generate_grader(self, context, task)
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
            existing_envs=json.dumps(existing_envs, ensure_ascii=False),
            seeded_envs=json.dumps(new_envs, ensure_ascii=False),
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
        sample = self._save_sample(
            context, name=f"in_progress/{context.id}.json",
            status="generating", outcome="incomplete", error=context.error,
        )
        from src.data.process_data import export_query_sample
        export_query_sample(sample, self.config.save_folder.parent, self.tool_manager)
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
                or execute.gate_reason(self, task.witness)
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

    def _save_sample(
        self, context: QueryGenContext, *, name: str, status: str,
        outcome: str, error: Optional[str] = None,
    ) -> dict:
        """Persist a resumable snapshot using the same schema as the final sample."""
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
            "status": status,
            "outcome": outcome,
            "completed": outcome == "succeeded",
            "error": error,
            "environment_config_path": str(self.config.environment_config_path),
            "envs": context.envs,
            "persona": context.persona,
            "scenarios": [asdict(scenario) for scenario in context.scenarios],
            "metrics": metrics,
            "judge_config": {"system_prompt": JUDGE_AGENT_PROMPT},
        }
        save_path = self.config.save_folder / name
        save_path.parent.mkdir(parents=True, exist_ok=True)
        pending = save_path.with_suffix(".tmp")
        pending.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(save_path)
        self.logger.logger.info("✅ Query sample saved to %s", save_path)
        self.logger.logger.info(
            "📊 Turns %d | Phases done %d, skipped %d | Qualified %d, diagnostic %d",
            metrics["turns"], metrics["phases_done"],
            metrics["phases_skipped"],
            metrics["grader_qualified"], metrics["diagnostic_only"],
        )
        return sample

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

        sample = self._save_sample(context, name=name, status="finalized", outcome=outcome, error=error)
        from src.data.process_data import export_query_sample
        export_query_sample(sample, self.config.save_folder.parent, self.tool_manager)
        (self.config.save_folder / "in_progress" / f"{context.id}.json").unlink(missing_ok=True)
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
