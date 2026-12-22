"""Coordinate QueryGen stages, lifecycle progress, and persistence."""
import asyncio
import json
import re
import sys
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv
from agents import Agent, set_tracing_disabled

from src.tools.tool_schema import SCHEMA_EXPORTER_VERSION
from src.gen import Gen, GenConfig, WorldBlocked, past_soft_deadline
from src.gen.task_contract import TaskSpec
from src.gen.grade_gen import GradeGen, GradeGenConfig
from src.gen.grade_gen.prompts import CONTRAST_AGENT_PROMPT
from src.tools.tool_manager import BUILTIN_ENVS, ToolManager
from src.utils.decorator import ContextOverflowError, ModelOutputError, ModelOutputValidationError, provider_failure_kind
from src.utils.parser import truncate
from src.utils.query_sample import load_query_sample
from src.gen.query_gen.instructions import (
    get_backward_judge_agent_instructions,
    get_propose_agent_instructions,
    get_world_agent_instructions,
)
from src.gen.query_gen.review import get_review_agent_instructions
from src.gen.query_gen.query import (
    AdvanceRecord,
    Event,
    Phase,
    Scenario,
    Task,
    Turn,
    load_scenario,
    phase_public_input,
    render_turns,
    validate_scenario_progress,
)
from src.gen.query_gen.prompts import (
    ADVANCE_AGENT_PROMPT,
    ADVANCE_AGENT_USER_PROMPT,
    PROPOSE_AGENT_PROMPT,
    PROPOSE_STORAGE_CONTRACT,
    DESIGN_AGENT_PROMPT,
    DESIGN_HARD_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT,
    FORWARD_JUDGE_AGENT_PROMPT,
)

from src.gen.grade_gen import contrast, evidence

from . import design, evolve, execute, propose
from . import evidence as pending
from .complexity import DIFFICULTY_LEVELS
from .execute import replay_public_calls
from .obstructions import WorldObstruction, extract_obstruction
from src.utils.hashing import sha256_json
from src.utils.telemetry import error_category
from src.utils.run_metadata import atomic_write


load_dotenv()
set_tracing_disabled(True)


_HARD_REJECTION_REASONS = frozenset({
    "unsupported_transition", "scope_contradiction", "inaccessible_evidence", "no_eligible_option",
})


@dataclass
class HardBlock:
    category: str
    design: str
    goal: str
    evidence: str
    first_candidate: int
    last_candidate: int
    count: int = 1
    action: str = "avoid_reexploration"


def _same_repair_spec(parent: Task, candidate: Task) -> bool:
    """Ignore only host-recorded no-op relabels, not edits to the frozen Design obligations."""
    if parent.spec == candidate.spec:
        return True
    relabeled = set(candidate.construction.get("relabeled_preservation") or ())
    noop = candidate.construction.get("noop_check_results") or {}
    if not relabeled or parent.spec is None or candidate.spec is None:
        return False
    original = {check.id: check for check in parent.spec.checks}
    normalized = []
    for check in candidate.spec.checks:
        before = original.get(check.id)
        if (check.id in relabeled and noop.get(check.id) is True and before is not None
                and before.kind == "subgoal" and before.evidence_kind == "state"
                and check.kind == "constraint" and check.evidence_kind == "preservation"):
            check = replace(check, kind=before.kind, evidence_kind=before.evidence_kind)
        normalized.append(check)
    return replace(candidate.spec, checks=normalized) == parent.spec


def _early_route_stop(gen, task: Task, *, category: str, reason: str, count: int,
                      scope: str, action: str) -> None:
    event = {
        "event": "early_route_stop", "category": category, "reason": reason,
        "count": count, "candidate": task.candidate_index,
        "design": sha256_json(asdict(task.spec)), "scope": scope, "action": action,
    }
    task.construction.setdefault("early_route_stops", []).append(event)
    gen.logger.logger.info(json.dumps(event, ensure_ascii=False, sort_keys=True))


@dataclass
class QueryGenConfig(GenConfig):
    agent_names = ("design", "propose", "review", "backward_judge", "forward_judge", "advance", "contrast", "contrast_edit")

    # Execution and trajectory hygiene
    max_evidence_item_chars: int = 2048 # Characters per item in rendered evidence and diagnostics
    max_tool_result_chars: int = 16000 # Characters per live tool result sent to an agent; 0 preserves the full result
    max_history_chars: int = 260000 # Session characters before old results and long messages are shortened (~85k tokens at 3.1 chars/token); 0 disables
    max_interaction_steps: int = 40 # Tool rounds per Propose, Judge, Contrast, or Advance run
    max_repeated_results: int = 3 # Identical call/result triples tolerated before the futility fuse warns; 2x hard-stops the attempt
    max_plan_calls: int = 28 # Public calls allowed in a Propose reference plan

    # Construction budget
    max_designs: int = 3 # Design drafts per phase; each gets one Propose plus max_repairs repairs
    max_repairs: int = 2 # Propose repairs per Design before it is redesigned
    max_contract_repairs: Optional[int] = 1 # Lightweight post-valid binding repair; explicit None uses max_repairs
    max_binding_repairs: int = 5 # Binding/format repairs on an executed proposal before construction gives up

    # Task evolution before GradeGen: each round evolves the last accepted child
    max_task_evolve: Optional[int] = None # Resolved by difficulty tier; 0 disables evolution
    task_evolve_levels: tuple = ("easy", "medium") # Difficulty levels whose parents are evolved

    # P1 pipeline controls (opt-in; default off preserves legacy baseline behavior)
    enable_auto_diff_binding: bool = False
    enable_propose_compaction: bool = False
    enable_tiered_routing: bool = False
    blind_collision_samples: int = 0
    contrastive_family_enabled: bool = False
    contrastive_family_max_variants: int = 3
    contrastive_family_concurrency: int = 2

    # File management
    save_folder: str = "tasks"

    difficulty_tier: str = "standard"

    def __post_init__(self):
        super().__post_init__()
        if self.difficulty_tier not in ("standard", "hard"):
            raise ValueError("difficulty_tier must be standard or hard")

        positive = {
            "max_interaction_steps": self.max_interaction_steps,
            "max_designs": self.max_designs,
        }
        for name, value in positive.items():
            if value < 1:
                raise ValueError(f"{name} must be positive.")
        for name, value in {
            "max_repairs": self.max_repairs,
            "max_binding_repairs": self.max_binding_repairs,
            "max_evidence_item_chars": self.max_evidence_item_chars,
            "max_tool_result_chars": self.max_tool_result_chars,
            "max_history_chars": self.max_history_chars,
        }.items():
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer.")
        if self.max_contract_repairs is not None and (type(self.max_contract_repairs) is not int or self.max_contract_repairs < 0):
            raise ValueError("max_contract_repairs must be a non-negative integer when set.")
        if self.max_repeated_results < 1:
            raise ValueError("max_repeated_results must be positive.")
        if not 1 <= self.max_plan_calls <= self.max_interaction_steps:
            raise ValueError("Step budgets must satisfy 1 <= max_plan_calls <= max_interaction_steps.")
        if self.max_task_evolve is None:
            self.max_task_evolve = 0 if self.difficulty_tier == "hard" else 2
        if type(self.max_task_evolve) is not int or self.max_task_evolve < 0:
            raise ValueError("max_task_evolve must be a non-negative integer.")
        if type(self.enable_auto_diff_binding) is not bool:
            raise ValueError("enable_auto_diff_binding must be a boolean.")
        if type(self.enable_propose_compaction) is not bool:
            raise ValueError("enable_propose_compaction must be a boolean.")
        if type(self.enable_tiered_routing) is not bool:
            raise ValueError("enable_tiered_routing must be a boolean.")
        if type(self.contrastive_family_max_variants) is not int or not 2 <= self.contrastive_family_max_variants <= 5:
            raise ValueError("contrastive_family_max_variants must be an integer between 2 and 5.")
        if type(self.contrastive_family_enabled) is not bool:
            raise ValueError("contrastive_family_enabled must be a boolean.")
        if type(self.contrastive_family_concurrency) is not int:
            raise ValueError("contrastive_family_concurrency must be an integer.")
        self.contrastive_family_concurrency = max(1, self.contrastive_family_concurrency)
        if type(self.blind_collision_samples) is not int or self.blind_collision_samples < 0:
            raise ValueError("blind_collision_samples must be a non-negative integer.")
        if self.enable_tiered_routing:
            self.agent_settings = deepcopy(self.agent_settings)
            for agent_key in ("backward_judge", "forward_judge"):
                merged = dict(self.agent_settings.get(agent_key) or {})
                if agent_key == "forward_judge":
                    merged["effort"] = "low"
                    merged["max_tokens"] = max(65536, merged.get("max_tokens") or 0)
                else:
                    merged["effort"] = "none"
                    merged.setdefault("max_tokens", 16384)
                self.agent_settings[agent_key] = merged
        self.task_evolve_levels = tuple(self.task_evolve_levels)
        if not set(self.task_evolve_levels) <= set(DIFFICULTY_LEVELS):
            raise ValueError(f"task_evolve_levels must be drawn from {DIFFICULTY_LEVELS}.")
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
    plan: dict = field(default_factory=dict) # Original PlanAgent outcome, before Seed or phase progress
    scenarios: List[Scenario] = field(default_factory=list)

    # Envs
    planning_envs: List[str] = field(default_factory=list)
    envs: List[str] = field(default_factory=list)
    assistant_tools: List[dict] = field(default_factory=list)
    propose_prompt: str = ""
    backward_judge_prompt: str = ""
    world_prompt: str = "" # System prompt of the agent authoring the world (Seed or Advance), with its tools

    # In-progress turn; committed turns belong to their Scenario.
    current_turn: Optional[Turn] = None
    qualification_checkpoint: Optional[dict] = None
    family: Optional[dict] = None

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
        assert turn.best_task and turn.best_task.reference, (
            "A committed Turn requires a selected Task and reference."
        )
        turn.final_state = deepcopy(turn.best_task.reference.final_state)
        if not turn.next_state:
            turn.next_state = deepcopy(turn.final_state)
        if not turn.end_time:
            turn.end_time = turn.start_time
        self.current_scenario.turns.append(turn)
        self.current_scenario.mark_done(turn.best_task.covered[0])
        self.current_turn = None
        return turn


def _plan_of(sample: dict) -> dict:
    """A raw sample from before plans were saved: its Plan, rebuilt from the scenario."""
    if not sample.get("scenarios"):
        return {}
    scenario = sample["scenarios"][0]
    return {"persona": sample.get("persona", ""), "scenario": scenario["narrative"], "phases": [
        {"at": phase["event"]["scheduled_at"], "event": phase["event"]["description"],
         "situation": phase["event"].get("situation", ""), "envs": phase["envs"],
         **({"public_input": phase["event"]["public_input"]} if phase["event"].get("public_input") else {})}
        for phase in scenario["phases"]
    ]}


def family_summary(result: dict) -> dict:
    """Serializable snapshot shared by family.json and both batch entry points."""
    rows = []
    for item in result["variants"]:
        context = item["context"]
        row = {key: item[key] for key in ("status", "outcome", "folder", "error", "valid_tasks", "qualified_graders")}
        rows.append({**item["family"], **row, "phases_done":
            sum(p.status == "done" for p in context.phases) if context is not None else 0})
    return {"family_id": result["family"].family_id, "split_group": result["family"].split_group,
            "family_manifest": result["family_manifest"], "valid_tasks": result["valid_tasks"],
            "qualified_graders": result["qualified_graders"], "variants": rows}



def family_outcome(summary: dict) -> tuple[str, str, str]:
    if not summary["valid_tasks"]:
        return "failed", "failed", "no_valid_tasks"
    if any(item["status"] == "skipped_soft_deadline" for item in summary["variants"]):
        return "incomplete", "partial", "soft_deadline"
    if any(not item["valid_tasks"] or item["error"] for item in summary["variants"]):
        return "incomplete", "partial", "partial_family"
    return "succeeded", "completed", ""


class QueryGen(Gen):
    def __init__(
        self,
        config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
        tool_manager: Optional[ToolManager] = None,
        *,
        batch_folder: Optional[str | Path] = None,
    ):
        if grade_gen_config.audit_mode != "always":
            raise ValueError(
                "QueryGen requires grade_gen.audit_mode='always': task qualification needs "
                "an admitted Audit case for the final grader."
            )
        registry = config.environment_config_path
        self.tool_manager = tool_manager or ToolManager(
            str(registry), require_snapshot_hashes=Path(registry).name == "lifecycle.json",
        )
        self.grade_gen_config = grade_gen_config
        super().__init__(config)
        # Lazy import avoids query_gen package initialization cycling through runtime.
        from src.gen.lifecycle import LifecycleRuntime
        self.lifecycle_runtime = LifecycleRuntime(self.tool_manager)
        self.grade_gen = GradeGen(grade_gen_config)
        self.grade_gen._request_gate = self._request_gate # One gate bounds QueryGen and its GradeGen together
        # One id -> logs map for both stages; ScenGen joins it too
        self.grade_gen.logger.task_logs = self.logger.task_logs
        self._task_folders: Dict[str, Path] = {}
        self.batch_folder = Path(batch_folder) if batch_folder is not None else None

    def task_folder(self, context: QueryGenContext) -> Path:
        """Each lifecycle owns one folder, named on first use; its logs are written there."""
        if context.id not in self._task_folders:
            # Name the business systems without exposing a long opaque ID
            topic = "-".join(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).lower()
                             for name in context.envs[:2] or ["unplanned"])
            self.use_task_folder(context.id, self.config.save_folder / (
                f"{topic}_{datetime.now():%Y%m%d}_{context.id[:8]}"
            ))
        return self._task_folders[context.id]

    def use_task_folder(self, context_id: str, folder: Path) -> None:
        self._task_folders[context_id] = Path(folder)
        self.logger.task_logs[context_id] = Path(folder) / "logs"

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.design_model = self._load_model(self.config.model_alias("design"), replay_reasoning=False)
        self.propose_model = self._load_model(self.config.model_alias("propose"), replay_reasoning=False)
        self.review_model = self._load_model(self.config.model_alias("review"), replay_reasoning=False)
        self.backward_judge_model = self._load_model(self.config.model_alias("backward_judge"))
        self.forward_judge_model = self._load_model(self.config.model_alias("forward_judge"))
        self.advance_model = self._load_model(
            self.config.model_alias("advance"), replay_reasoning=False,
        )
        # Contrast runs in this gen's public-tool loop, so its spend is logged and reconciled here
        self.contrast_model = self._load_model(self.config.model_alias("contrast"))

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.design_agent = Agent(
            name="DesignAgent",
            model=self.design_model,
            model_settings=self.agent_model_settings("design"),
            instructions=DESIGN_HARD_AGENT_PROMPT if self.config.difficulty_tier == "hard" else DESIGN_AGENT_PROMPT,
        )
        self.propose_agent = Agent(
            name="ProposeAgent",
            model=self.propose_model,
            model_settings=self.agent_model_settings("propose"),
            instructions=get_propose_agent_instructions,
        )
        self.review_agent = Agent(
            name="ReviewAgent",
            model=self.review_model,
            model_settings=self.agent_model_settings("review"),
            instructions=get_review_agent_instructions,
        )
        self.backward_judge_agent = Agent(
            name="BackwardJudgeAgent",
            model=self.backward_judge_model,
            model_settings=self.agent_model_settings("backward_judge"),
            instructions=get_backward_judge_agent_instructions,
        )
        self.forward_judge_agent = Agent(
            name="ForwardJudgeAgent",
            model=self.forward_judge_model,
            model_settings=self.agent_model_settings("forward_judge"),
            instructions=FORWARD_JUDGE_AGENT_PROMPT,
        )
        self.advance_agent = Agent(
            name="AdvanceAgent",
            model=self.advance_model,
            model_settings=self.agent_model_settings("advance"),
            instructions=get_world_agent_instructions,
        )
        self.contrast_agent = Agent(
            name="ContrastAgent",
            model=self.contrast_model,
            model_settings=self.agent_model_settings("contrast"),
            instructions=CONTRAST_AGENT_PROMPT,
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
        envs = self._active_envs(context)
        builtin = {name.lower() for name in BUILTIN_ENVS | set(getattr(self.tool_manager, "builtin_servers", ()))}
        if any(env.lower() in builtin for env in envs):
            raise ValueError(f"Propose environments must exclude builtin tools: {envs}")
        tools = self.tool_manager.filter_tools(envs)
        context.assistant_tools = tools
        storage = PROPOSE_STORAGE_CONTRACT.format(schema=self.tool_manager.get_config_schema(envs))
        context.propose_prompt = self.template.build_system(PROPOSE_AGENT_PROMPT + "\n\n" + storage, tools)
        context.backward_judge_prompt = self.template.build_system(JUDGE_AGENT_PROMPT, tools)

    def _reject(self, task: Task, reason: str, evidence: str) -> Task:
        """Record a classified proposal or verification rejection."""
        task.construction["rejection"] = {"reason": reason, "evidence": evidence}
        task.validity_status = "unverified" if reason == "unverified" else "defect"
        task.validity_evidence = f"{reason}: {evidence}"
        self.logger.logger.info(
            "🚫 Rejected | candidate %d | %s",
            task.candidate_index,
            task.validity_evidence,
        )
        return task

    async def construct(self, context: QueryGenContext) -> Optional[Task]:
        """Run Design -> Propose -> reference -> Review and two Judges with repair, evolve, then grade and commit."""
        task = await self.construct_task(context)
        if task is not None:
            base = parent = task
            if self.config.max_task_evolve and past_soft_deadline():
                # Past the batch's soft deadline the judged parent is graded as it is
                task.construction.setdefault("evolution", {"role": "parent"})["outcome"] = "skipped_soft_deadline"
                self.logger.logger.info("⏭️ Soft deadline: grading candidate %d without evolution", task.candidate_index)
            elif self.config.max_task_evolve:
                self._save_qualification(context, parent, "contract_accepted")
                task = await evolve.evolve(self, context, task)
            evolved_child = task is not parent
            context.current_turn.best_task = task
            task = await self._grade_for_commit(context, task)
            while evolved_child and task.grade_trustworthy is not True and task.grade_status != "infra_error":
                # Walk the real ancestry: an unqualified intermediate child is not a safe fallback.
                parent_index = task.construction.get("evolution", {}).get("parent")
                parent = next(
                    (item for item in context.current_turn.tasks
                     if item.candidate_index == parent_index and item.candidate_index < task.candidate_index),
                    base,
                )
                parent.construction.setdefault("evolution", {})["outcome"] = "child_not_qualified"
                self.logger.logger.info("🧬 Evolve | child %d not qualified; grading parent %d",
                                        task.candidate_index, parent.candidate_index)
                task = context.current_turn.best_task = parent
                task = await self._grade_for_commit(context, task)
                evolved_child = task.construction.get("evolution", {}).get("role") == "child"
            await self._commit_turn(context, len(context.turns))
        return task

    async def construct_task(
        self, context: QueryGenContext, *, spec: Optional[TaskSpec] = None, start_plan: str = "",
        preserved_evidence: Optional[dict] = None,
    ) -> Optional[Task]:
        """Build a judged candidate without grading, committing, advancing or saving it.

        A given `spec` (an evolved child) skips Design and returns None on failure instead of discarding
        the turn, which still holds its parent; repairs and leak acceptance are a parent's.
        """
        turn = context.start_turn()
        fixed = spec is not None
        rejected: List[Tuple[TaskSpec, str]] = []
        design_spec: Optional[TaskSpec] = spec
        feedback = ""
        repairs = 0
        designs = self.config.max_designs if fixed else 0
        extra_repaired = False # One extra repair per Design for a failure Propose can fix in place
        blocked = "" # Set when two plans die on the same tool exception, which a third cannot fix
        last_crash = "" # The tool exception the previous plan died on, if any
        hard_blocks: dict[tuple[str, str, str], HardBlock] = {}
        world_obstructions: dict[tuple, WorldObstruction] = {}

        def blocked_routes() -> dict:
            if not hard_blocks:
                return {}
            limit = getattr(self.config, "max_evidence_item_chars", 2048)
            return {"blocked_routes": json.dumps({
                "hard_blocks": [
                    {**asdict(block), "evidence": truncate(block.evidence, limit)}
                    for block in hard_blocks.values()
                ],
            }, ensure_ascii=False)}

        # Propose repairs stay within their Design draft, so mechanical failures cannot starve redesign
        while design_spec is not None or designs < self.config.max_designs:
            if fixed and past_soft_deadline():
                return None
            if design_spec is None:
                designs += 1
                try:
                    design_spec = await design.design(
                        self, context, rejected,
                        world_obstructions=tuple(world_obstructions.values()),
                        sub_id=f"{self.design_agent.name}:{len(context.turns)}:{len(turn.tasks)}",
                    )
                    repairs = 0
                    extra_repaired = False
                except (ModelOutputError, ModelOutputValidationError) as exc:
                    pending = context.current_scenario.pending_phases
                    task = Task(
                        candidate_index=len(turn.tasks),
                        covered=[pending[0].id],
                        construction={"schema_exporter_version": SCHEMA_EXPORTER_VERSION},
                    )
                    turn.tasks.append(task)
                    self._reject(task, "unverified", str(exc))
                    continue

            pending = context.current_scenario.pending_phases
            task = Task(
                candidate_index=len(turn.tasks),
                covered=[pending[0].id],
                spec=design_spec,
                # Child rejections test the evolved spec, not the environment: EnvGen evidence skips them
                construction={"evolution": {
                    "role": "child",
                    **({"preserved_check_ids": sorted(preserved_evidence)} if preserved_evidence else {}),
                }} if fixed else {},
            )
            task.construction["schema_exporter_version"] = SCHEMA_EXPORTER_VERSION
            if fixed and turn.best_task is not None:
                task.construction["evolution"]["parent"] = turn.best_task.candidate_index
            turn.tasks.append(task)
            design_digest = sha256_json(asdict(design_spec))
            closed = next((block for block in hard_blocks.values()
                           if block.design == design_digest and block.count >= 2), None)
            if hard_blocks:
                task.construction["hard_blocks"] = [asdict(block) for block in hard_blocks.values()]
            if closed is not None:
                self._reject(task, closed.category, closed.evidence)
                _early_route_stop(
                    self, task, category=closed.category, reason="repeated_hard_block",
                    count=closed.count, scope="exact_design", action="skip_closed_design",
                )
                rejected.append((design_spec, f"{closed.category}: {closed.evidence}"))
                design_spec = None
                continue
            tool_names = {tool["function"]["name"] for tool in context.assistant_tools}
            repeated = next((w for w in world_obstructions.values()
                             if w.matches(design_spec, turn.init_state, tool_names)), None)
            if repeated:
                self._reject(task, repeated.category, repeated.evidence)
                task.construction["world_obstruction"] = repeated.prompt_entry()
                _early_route_stop(self, task, category=repeated.category, reason="repeated_world_obstruction",
                                  count=repeated.count, scope="world_obstruction", action="skip_repeated_obstruction")
                rejected.append((design_spec, f"{repeated.category}: pivot away from {repeated.evidence}"))
                design_spec = None
                continue
            fixable = False # A mechanical plan failure or a propose-owned judge finding
            reuse_reference = False
            failed_draft = None
            try:
                proposal = await propose.propose(
                    self,
                    context,
                    task,
                    sub_id=(
                        f"{self.propose_agent.name}:"
                        f"{len(context.turns)}:{task.candidate_index}"
                    ),
                    feedback=feedback,
                    start_plan=start_plan,
                    preserved_evidence=preserved_evidence,
                    **blocked_routes(),
                )
            except ContextOverflowError as exc:
                # One overlong exploration costs this candidate, never the lifecycle
                proposal = None
                failure = (
                    f"Propose produced no valid packet: {exc} Explore with filtered or paged calls "
                    "and read only the records the plan needs."
                )
                self._reject(task, "unverified", failure)
            except (ModelOutputError, ModelOutputValidationError) as exc:
                proposal = None
                failure = f"Propose produced no valid packet: {exc}"
                self._reject(task, "unverified", failure)
                if isinstance(exc, propose.ProposalValidationError):
                    failed_draft = exc.draft
            except Exception as exc:
                if provider_failure_kind(exc) != "content":
                    raise
                # A gateway content-policy hit on one candidate must not abort the entire lifecycle.
                proposal = None
                failure = f"Propose rejected by gateway content policy: {exc}"
                self._reject(task, "unverified", failure)

            if proposal and "rejection" in proposal:
                rejection = proposal["rejection"]
                failure = f"{rejection['reason']}: {rejection['evidence']}"
                self._reject(
                    task,
                    rejection["reason"],
                    rejection["evidence"],
                )
                if rejection["reason"] in _HARD_REJECTION_REASONS:
                    witness = extract_obstruction(
                        design_spec, rejection, task.construction.get("exploration", {}).get("calls", []),
                        turn.init_state, tool_names,
                    )
                    if witness:
                        previous = world_obstructions.get(witness.invariant_key)
                        if previous:
                            witness = replace(witness, count=previous.count + 1)
                        world_obstructions[witness.invariant_key] = witness
                        task.construction["world_obstruction"] = witness.prompt_entry()
                    identity = (design_digest, rejection["reason"], " ".join(rejection["evidence"].split()))
                    block = hard_blocks.get(identity)
                    if block is None:
                        block = hard_blocks[identity] = HardBlock(
                            category=rejection["reason"], design=design_digest, goal=design_spec.goal,
                            evidence=rejection["evidence"], first_candidate=task.candidate_index,
                            last_candidate=task.candidate_index,
                        )
                    else:
                        block.count += 1
                        block.last_candidate = task.candidate_index
                        block.action = "close_exact_design"
                        _early_route_stop(
                            self, task, category=block.category, reason="repeated_hard_block",
                            count=block.count, scope="exact_design", action=block.action,
                        )
                    task.construction["hard_blocks"] = [asdict(item) for item in hard_blocks.values()]
                rejected.append((design_spec, failure))
                design_spec = None
                feedback = ""
                repairs = 0
                continue

            if proposal is not None:
                task.query = proposal["task"]["request"]
                task.construction.update({
                    "tool_calls": proposal["tool_calls"],
                    "evidence": proposal["evidence"],
                    "reference_reply": proposal["task"]["reference_reply"],
                })
                # Propose retains its successful disposition execution; failed plans still need diagnostics.
                if task.reference is None:
                    task.reference = execute.execute_plan(self, context, task)
                crash = execute.crashed_call(task)
                if crash and crash == last_crash:
                    blocked = f"two plans dying on the same tool exception ({crash[:120]})"
                last_crash = crash
                if task.reference.termination_reason != "assistant_final":
                    failure = (
                        "Plan execution: "
                        + task.construction["execution"]["error"]
                    )
                    self._reject(task, "unverified", failure)
                    failure += execute.CRASH_NOTE if crash else ""
                    fixable = True
                    if blocked:
                        _early_route_stop(
                            self, task, category="world_crash", reason="repeated_world_block",
                            count=2, scope="construction", action="stop_construction",
                        )
                        break
                elif (underived := execute.underived_identifiers(context, task)) and not execute.insert_missing_reads(
                    self, context, task,
                ):
                    # Checked in code so the same plan shape is never both accepted and rejected
                    failure = (
                        "Plan derivability: " + "; ".join(underived) + ". No earlier result in tool_calls, "
                        "the request or the conversation exposes these record ids. Add the list or get call "
                        "that returns each one before its first use and pass the id as a $from reference "
                        "to that result, not as a literal."
                    )
                    self._reject(task, "non_derivable_plan", failure)
                    fixable = True
                elif readonly_violation := execute.readonly_mutation_violation(context, task):
                    self._reject(task, "readonly_variant_mutated_state", readonly_violation)
                    failure = readonly_violation
                    fixable = True
                else:
                    # Provider failures come back as an infrastructure route, never as an exception
                    review_result = await execute.judge_candidate(self, context, task)
                    if review_result["accepted"]:
                        if getattr(self.config, "blind_collision_samples", 0) > 0:
                            collision = await self._run_live_blind_collision(context, task)
                            task.construction["blind_collision"] = asdict(collision)
                            if collision.observability_warning:
                                failure = json.dumps({
                                    "judge": "blind_collision", "owner": "design",
                                    "category": "observability_stall",
                                    "reason": "All blind rollouts stalled with no business state progress while reference mutated state.",
                                }, ensure_ascii=False)
                                self._reject(task, "observability_stall", failure)
                                rejected.append((design_spec, failure))
                                design_spec = None
                                feedback = ""
                                repairs = 0
                                continue
                            if collision.ambiguities:
                                reuse_reference = True
                                failure = json.dumps({
                                    "judge": "blind_collision", "owner": "propose",
                                    "category": "request_ambiguity",
                                    "ambiguities": collision.ambiguities,
                                }, ensure_ascii=False)
                                self._reject(task, "request_ambiguity", failure)
                                fixable = True
                            else:
                                witnesses = collision.valid_alternatives + collision.hard_negatives
                                if witnesses:
                                    task.construction["blind_collision_witnesses"] = witnesses
                                task.validity_status = "valid"
                                task.validity_evidence = (
                                    "Review, Backward Judge, Forward Judge, and Blind Collision "
                                    "accepted the executed proposal."
                                )
                                turn.best_task = task
                                return task
                        else:
                            task.validity_status = "valid"
                            task.validity_evidence = (
                                "Review, Backward Judge, and Forward Judge accepted "
                                "the executed proposal."
                            )
                            turn.best_task = task
                            return task
                    if not review_result["accepted"]:
                        failure = json.dumps(review_result["feedback"], ensure_ascii=False)
                        self._reject(task, review_result["reason"], failure)
                        if review_result["route"] == "design":
                            design_feedback = [
                                item for item in review_result["feedback"]
                                if item["owner"] == "design"
                            ]
                            rejected.append((
                                design_spec,
                                json.dumps(design_feedback, ensure_ascii=False),
                            ))
                            design_spec = None
                            feedback = ""
                            repairs = 0
                            continue
                        if review_result["route"] == "infrastructure":
                            if fixed:
                                return None
                            self._discard_turn(
                                context, task,
                                "judge_output_failure" if review_result.get("failure_kind") == "output"
                                else "judge_infrastructure_failure",
                                failure,
                            )
                            return None
                        fixable = True

                        findings = review_result["feedback"]
                        reuse_reference = bool(findings) and all(
                            item.get("judge") in {"review", "noop"} and item.get("owner") == "propose"
                            and item.get("check_id") != "tool_calls" for item in findings
                        )

            # A failed call, a copied id or a judge finding on the plan is fixable in the kept session
            extra = fixable and not extra_repaired and repairs >= self.config.max_repairs
            if repairs < self.config.max_repairs or extra:
                if failed_draft is not None:
                    feedback = propose.proposal_feedback(task, failure, draft=failed_draft)
                else:
                    feedback = propose.proposal_feedback(task, failure)
                if reuse_reference:
                    keys = sorted(f"{env}.{key}" for env, state in turn.init_state.items()
                                  if isinstance(state, dict) for key in state)
                    feedback += (
                        "\n# Prior Verified Reference Execution (reuse tool_calls unless a tool call itself must change)"
                        "\nExact tool_calls: see the failed proposal above."
                        f"\nState diff: {truncate(task.reference.state_diff, 2000)}"
                        f"\nOpening stored keys: {json.dumps(keys, ensure_ascii=False)}"
                    )
                repairs += 1
                extra_repaired |= extra
                continue

            rejected.append((design_spec, failure))
            design_spec = None
            feedback = ""
            repairs = 0

        if fixed:
            return None
        current = turn.current_task
        self._discard_turn(
            context,
            current,
            "repeated_world_block" if blocked else "construction_budget_exhausted",
            evidence=(
                f"Stopped after {blocked}: {current.validity_evidence}"
                if blocked
                else current.validity_evidence
                if current
                else "No candidate passed Review and both Judges."
            ),
        )
        return None

    async def _run_live_blind_collision(self, context: QueryGenContext, task: Task):
        """Run isolated blind rollouts against the public request before GradeGen."""
        from .blind_collision import ADJUDICATION_RULES, BlindAttempt, build_adjudication_prompt, run_blind_collision
        from src.utils.tool_result import is_tool_error

        hooks = getattr(self, "_blind_collision_hooks", None) or {}
        solver_fn = hooks.get("solver_fn")
        adjudicator_fn = hooks.get("adjudicator_fn")

        if solver_fn is None:
            provider = self.config.model_alias("propose")
            blind_agent = Agent(
                name="BlindSolverAgent",
                instructions=(
                    "You are a careful operations assistant. Inspect the environment through the public tools "
                    "before making changes, strictly follow every requirement and boundary in the user's request, "
                    "and summarize what you did."
                ),
                model=self._load_model(provider, replay_reasoning=False),
                model_settings=self._load_model_setting(effort="none", max_tokens=4096, provider=provider),
            )

            async def solver_fn(sample_index: int, request: str, initial_state: dict) -> BlindAttempt:
                sub_id = f"BlindSolver:{len(context.turns)}:{task.candidate_index}:{sample_index}"
                trajectory, final_state, reason, _ = await execute.run_public_tool_loop(
                    self, context, blind_agent, request, sub_id=sub_id, raise_on_error=False, budget_hint=True,
                )
                errors = sum(
                    1 for step in trajectory if step.get("role") == "assistant"
                    for call in step.get("tools", []) if is_tool_error(call.get("result"))
                )
                reply = trajectory[-1].get("content", "") if trajectory and trajectory[-1].get("role") == "assistant" else ""
                return BlindAttempt(
                    sample_index=sample_index,
                    executed_trajectory=trajectory,
                    final_state=final_state,
                    final_reply=reply,
                    termination_reason=reason,
                    tool_error_count=errors,
                )

        if adjudicator_fn is None:
            provider = self.config.model_alias("review")
            adj_agent = Agent(
                name="BlindAdjudicatorAgent",
                instructions=(
                    "Return ONLY valid JSON with keys classification, reason, target_check_ids. "
                    "Evaluate solely whether the listed state divergences relative to the reference state represent "
                    f"valid_alternative, request_ambiguity, authentic_hard_negative, or unverified. {ADJUDICATION_RULES}"
                ),
                model=self._load_model(provider, replay_reasoning=False),
                model_settings=self._load_model_setting(effort="low", max_tokens=8192, provider=provider),
            )

            async def adjudicator_fn(request: str, diffs, attempt: BlindAttempt, ref_traj):
                prompt = build_adjudication_prompt(request, diffs, attempt)
                result = await self._run_agent(adj_agent, input=prompt, context=context)
                text = (getattr(result, "final_output", None) or "").strip()
                if text.startswith("```"):
                    text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
                start = text.find("{")
                end = text.rfind("}")
                if start != -1 and end != -1 and end >= start:
                    text = text[start:end + 1]
                return json.loads(text)

        report = await run_blind_collision(
            task.query,
            context.current_turn.init_state,
            task.reference.final_state,
            task.reference.trajectory,
            solver_fn=solver_fn,
            adjudicator_fn=adjudicator_fn,
            num_samples=self.config.blind_collision_samples,
            envs=list(self._active_envs(context)),
        )
        witnesses = self._blind_alternatives_to_witnesses(task, report)
        if witnesses:
            task.construction["_blind_external_witnesses"] = witnesses
        negatives = self._blind_hard_negatives_to_edits(task, report)
        if negatives:
            task.construction["_blind_external_negatives"] = negatives
        return report

    @staticmethod
    def _blind_hard_negatives_to_edits(task: Task, report) -> list[dict]:
        """Convert adjudicated blind authentic_hard_negatives into Contrast external negative edits."""
        valid_checks = {c.id for c in (getattr(task, "spec", None).checks or [])} if getattr(task, "spec", None) else set()
        verdict_by_idx = {v.sample_index: v for v in (getattr(report, "verdicts", None) or [])}
        negatives = []
        for neg in (getattr(report, "hard_negatives", None) or []):
            get = neg.get if isinstance(neg, dict) else lambda k, d=None: getattr(neg, k, d)
            sample_idx = get("sample_index", len(negatives))
            calls = []
            for step in (get("executed_trajectory") or []):
                if isinstance(step, dict) and step.get("role") == "assistant":
                    for call in (step.get("tools") or []):
                        name = call.get("name")
                        if name:
                            calls.append({
                                "id": f"blind_neg_{sample_idx}_{len(calls)}",
                                "tool": name,
                                "arguments": deepcopy(call.get("arguments") or {}),
                            })
            if not calls:
                continue
            verdict = verdict_by_idx.get(sample_idx)
            raw_targets = list(get("target_check_ids") or (verdict.target_check_ids if verdict else []) or [])
            targets = [cid for cid in raw_targets if not valid_checks or cid in valid_checks]
            claim = (
                get("reason")
                or (verdict.reason if verdict and verdict.reason else "")
                or "Authentic hard negative discovered by blind rollout."
            )
            negatives.append({
                "claim": claim,
                "target_check_ids": targets,
                "tool_calls": calls,
                "reply": (get("final_reply") or "Completed.").strip() or "Completed.",
            })
        return negatives

    @staticmethod
    def _blind_alternatives_to_witnesses(task: Task, report) -> list[dict]:
        """Convert adjudicated blind valid_alternatives into Contrast external witness edits."""
        from src.gen.grade_gen.bindings import supported_variations as declared_supported_variations
        reqs = declared_supported_variations(task.construction.get("evidence") or {})
        verdict_by_idx = {v.sample_index: v for v in (getattr(report, "verdicts", None) or [])}
        witnesses = []
        for alt in (getattr(report, "valid_alternatives", None) or []):
            get = alt.get if isinstance(alt, dict) else lambda k, d=None: getattr(alt, k, d)
            sample_idx = get("sample_index", len(witnesses))
            calls = []
            for step in (get("executed_trajectory") or []):
                if isinstance(step, dict) and step.get("role") == "assistant":
                    for call in (step.get("tools") or []):
                        name = call.get("name")
                        if name:
                            calls.append({
                                "id": f"blind_{sample_idx}_{len(calls)}",
                                "tool": name,
                                "arguments": deepcopy(call.get("arguments") or {}),
                            })
            if not calls:
                continue
            verdict = verdict_by_idx.get(sample_idx)
            claim = (
                get("reason")
                or (verdict.reason if verdict and verdict.reason else "")
                or "Valid alternative discovered by blind rollout."
            )
            used_tools = {c["tool"] for c in calls}
            target_ids = list(get("target_check_ids") or (verdict.target_check_ids if verdict else []) or [])
            matched_covers = []
            for target, spec in reqs.items():
                check_id = target.split("/", 1)[0]
                req_tools = {s["tool"] for s in spec.get("sources", []) if s.get("kind") == "tool"}
                if check_id in target_ids or (req_tools and req_tools <= used_tools):
                    matched_covers.append(target)
            entry = {
                "claim": claim,
                "tool_calls": calls,
                "reply": (get("final_reply") or "Completed.").strip() or "Completed.",
            }
            if matched_covers:
                entry["covers"] = sorted(set(matched_covers))
            witnesses.append(entry)
        return witnesses

    def _checkpoint_manager(self, ckpt: Optional[dict]) -> Optional[ToolManager]:
        if ckpt is not None:
            registry = Path(ckpt["environment_config_path"])
            if registry.name == "lifecycle.json" or str(registry) != str(self.config.environment_config_path):
                return ToolManager(str(registry), require_snapshot_hashes=True)
        return None

    def _restore_checkpoint(self, context: QueryGenContext, ckpt: dict, checkpoint_manager: Optional[ToolManager]) -> None:
        if checkpoint_manager is not None:
            from src.gen.lifecycle import LifecycleRuntime
            self.tool_manager = checkpoint_manager
            self.lifecycle_runtime = LifecycleRuntime(self.tool_manager)
            self._replace_config(environment_config_path=ckpt["environment_config_path"])
        context.envs = ckpt["envs"]
        context.persona = ckpt.get("persona", "")
        context.plan = ckpt.get("plan") or _plan_of(ckpt)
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

    def _variant_generator(self, context: QueryGenContext, folder: Path):
        # Tool clients are context-keyed; model billing counters and discarded
        # usage reconciliation are not. Give each sibling its own models,
        # loggers and sessions while retaining the batch-wide request limit.
        variant = QueryGen(self.config, self.grade_gen_config, tool_manager=self.tool_manager)
        variant._request_gate = variant.grade_gen._request_gate = self._request_gate
        variant.use_task_folder(context.id, folder)
        if hasattr(self, "_blind_collision_hooks"):
            variant._blind_collision_hooks = self._blind_collision_hooks
        return variant

    async def gen_contrastive_family(
        self,
        context: Optional[QueryGenContext] = None,
        variant_specs=None,
        *,
        ckpt_path: Optional[str | Path] = None,
        base_situation: Optional[str] = None,
        conflict_perturbation=None,
        forbidden_env: Optional[str] = None,
        max_variants: Optional[int] = None,
        family_folder: Optional[str | Path] = None,
    ) -> dict:
        """Build a sibling contrastive TaskFamily from one frozen opening world and generate each variant."""
        from src.gen.task_family import (
            build_contrastive_family,
            default_contrastive_trio,
            freeze_world,
            plan_contrastive_family,
        )

        if context is None:
            if ckpt_path is None:
                raise ValueError("Contrastive family generation requires context or ckpt_path.")
            ckpt = load_query_sample(ckpt_path)
            context = QueryGenContext(config=self.config, id=ckpt["id"])
            self._restore_checkpoint(context, ckpt, self._checkpoint_manager(ckpt))
            if context.current_scenario:
                self._validate_checkpoint_replay(context.current_scenario)
        scenario = context.current_scenario
        if scenario is None:
            raise ValueError("Contrastive family generation requires a seeded scenario.")
        base_phase = scenario.phases[0] if scenario.phases else None
        opening_envs = list(base_phase.envs if base_phase else context.envs)
        situation = base_situation or (base_phase.event.situation if base_phase else scenario.narrative)
        base_world = freeze_world(
            scenario.state,
            opening_envs,
            clock=scenario.start_time,
            world_validation=(scenario.seed_receipt or {}).get("world_validation"),
        )
        if variant_specs is not None:
            specs = variant_specs
        elif conflict_perturbation is not None or forbidden_env is not None:
            specs = default_contrastive_trio(
                situation, conflict_perturbation=conflict_perturbation, forbidden_env=forbidden_env,
            )
        else:
            count = self.config.contrastive_family_max_variants if max_variants is None else max_variants
            specs = plan_contrastive_family(
                base_world, situation, max_variants=count, tool_manager=self.tool_manager,
            )
        family = build_contrastive_family(base_world, specs, tool_manager=self.tool_manager)
        outputs = []
        root = (Path(family_folder) if family_folder is not None else
                self._task_folders.get(context.id) or self.batch_folder or self.task_folder(context))
        manifest = root / "family.json"
        result = {"family": family, "variants": outputs, "family_manifest": str(manifest) if manifest else None,
                  "valid_tasks": 0, "qualified_graders": 0}

        lock = asyncio.Lock()
        semaphore = asyncio.Semaphore(self.config.contrastive_family_concurrency)
        completed = {}

        async def record(index: int, item: dict) -> None:
            async with lock:
                completed[index] = item
                outputs[:] = [completed[i] for i in sorted(completed)]
                result["valid_tasks"] += item["valid_tasks"]
                result["qualified_graders"] += item["qualified_graders"]
                atomic_write(manifest, family_summary(result))

        async def run_variant(v_idx, variant):
            family_meta = {"family_id": family.family_id, "split_group": family.split_group,
                           **variant.model_dump(include={"variant_id", "archetype", "comparison_axis",
                               "expected_action_mode", "work_primitives", "perturbation_operator",
                               "base_world_sha256", "delta_sha256"}, mode="json")}
            item = dict(variant=variant, family=family_meta, context=None, folder=None,
                        error=None, valid_tasks=0, qualified_graders=0)
            if v_idx and past_soft_deadline():
                self.logger.logger.info("⏭️ Soft deadline: stopping contrastive family before variant %s", variant.variant_id)
                await record(v_idx, {**item, "status": "skipped_soft_deadline", "outcome": "skipped_soft_deadline"})
                return
            variant_scenario = Scenario(
                narrative=(
                    f"{scenario.narrative}\n\n"
                    f"Contrastive Variant ({variant.archetype} / {variant.comparison_axis} / {variant.expected_action_mode}):\n"
                    + "\n".join(f"- {item}" for item in variant.constraint_overlay)
                ),
                start_time=scenario.start_time,
                state=deepcopy(variant.variant_world.state),
                phases=[
                    Phase(
                        id=f"phase_0_{variant.variant_id}",
                        envs=list(opening_envs),
                        goal_kind=base_phase.goal_kind if base_phase and variant.expected_action_mode == "mutate" else None,
                        goal_dependencies={k: v for k, v in base_phase.goal_dependencies.items() if k in opening_envs}
                            if base_phase and variant.expected_action_mode not in ("noop_hold", "readonly_reply") else {},
                        writing_style=deepcopy(base_phase.writing_style) if base_phase else None,
                        event=Event(
                            description=(base_phase.event.description if base_phase else "Complete the variant objective."),
                            scheduled_at=scenario.start_time,
                            situation=variant.design_brief,
                            public_input=base_phase.event.public_input if base_phase else "",
                        ),
                    )
                ],
                seed_receipt={
                    **(deepcopy(scenario.seed_receipt) if isinstance(scenario.seed_receipt, dict) else {}),
                    "state_sha256": variant.variant_world.state_sha256,
                    "family_id": family.family_id,
                    "split_group": family.split_group,
                    "variant_id": variant.variant_id,
                    "archetype": variant.archetype,
                    "base_world_sha256": variant.base_world_sha256,
                    "delta_sha256": variant.delta_sha256,
                },
            )
            variant_ctx = QueryGenContext(
                config=context.config,
                id=f"{context.id}__{variant.variant_id}",
                family=deepcopy(family_meta),
                persona=context.persona,
                envs=list(opening_envs),
                planning_envs=list(context.planning_envs or opening_envs),
                plan=deepcopy(context.plan),
                scenarios=[variant_scenario],
            )
            item["context"] = variant_ctx
            generator = None
            try:
                if not variant.variant_id or Path(variant.variant_id).name != variant.variant_id:
                    raise ValueError("variant_id must be a single path component")
                # Standalone siblings share the first eight id characters used by task_folder().
                folder = root / f"variant_{variant.variant_id}"
                folder.mkdir(parents=True, exist_ok=True)
                self.use_task_folder(variant_ctx.id, folder)
                item["folder"] = str(folder)
                generator = self._variant_generator(variant_ctx, folder)
                await generator.gen(context=variant_ctx)
            except Exception as exc:
                variant_ctx.error = f"{type(exc).__name__}: {exc}"
                variant_ctx.status = "finalized"
                variant_ctx.outcome = "failed"
                self.logger.logger.warning("Variant %s failed: %s", variant.variant_id, variant_ctx.error)
            finally:
                active_interrupt = sys.exc_info()[1]
                try:
                    for turn in variant_ctx.turns:
                        for task in turn.tasks:
                            task.construction["family"] = deepcopy(family_meta)
                    if variant_ctx.turns and hasattr(self, "_save_sample"):
                        self._save_sample(variant_ctx, status=variant_ctx.status or "finalized",
                                          outcome=variant_ctx.outcome or "succeeded", error=variant_ctx.error)
                except Exception as exc:
                    variant_ctx.error = f"{type(exc).__name__}: {exc}"
                    variant_ctx.outcome = "failed"
                    self.logger.logger.warning("Saving variant %s failed: %s", variant.variant_id, exc)
                valid = [t.best_task for t in variant_ctx.turns
                         if t.best_task and t.best_task.validity_status == "valid"]
                item.update(valid_tasks=len(valid), qualified_graders=sum(t.grade_trustworthy is True for t in valid))
                try:
                    await record(v_idx, {**item, "status": variant_ctx.status or "finalized",
                            "outcome": variant_ctx.outcome or "incomplete", "error": variant_ctx.error})
                except BaseException:
                    if active_interrupt is None:
                        raise
                    self.logger.logger.exception("Recording variant %s failed; preserving primary %s.",
                                                 variant.variant_id, type(active_interrupt).__name__)
                finally:
                    if generator is not None:
                        generator.context_manager.close_session(variant_ctx.id)

        async def admitted(index, variant):
            async with semaphore:
                await run_variant(index, variant)

        if self.config.contrastive_family_concurrency == 1:
            for index, variant in enumerate(family.variants):
                await admitted(index, variant)
        else:
            jobs = [asyncio.create_task(admitted(i, v)) for i, v in enumerate(family.variants)]
            try:
                await asyncio.gather(*jobs)
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
        return result

    async def _grade_for_commit(self, context: QueryGenContext, task: Task) -> Task:
        """Qualify, then repair contract defects without changing the request or reference."""
        await self._qualify_grade(context, task)
        return await self._repair_grade_contract(context, task)

    async def _repair_grade_contract(self, context: QueryGenContext, task: Task, *, start_round: int = 0) -> Task:
        """Repair diagnosed bindings while preserving the judged request and reference."""
        previous_rejection = next((
            deepcopy(attempt.construction["rejection"])
            for attempt in reversed(context.current_turn.tasks)
            if attempt.construction.get("contract_repair", {}).get("parent") == task.candidate_index
            and attempt.construction.get("rejection", {}).get("reason") == "defect"
        ), None)
        contract_repair_limit = getattr(self.config, "max_contract_repairs", None)
        if contract_repair_limit is None:
            contract_repair_limit = self.config.max_repairs
        for repair in range(start_round, contract_repair_limit):
            feedback = task.construction.get("grade_feedback") or {}
            findings = [
                item for item in feedback.get("feedback", [])
                if item.get("kind") == "contract_defect" and item.get("owner") == "query_gen"
            ]
            if task.grade_trustworthy is True or task.grade_status == "infra_error" or not findings:
                break
            if past_soft_deadline():
                self.logger.logger.info("⏭️ Soft deadline: skipping contract repair round %d for candidate %d",
                                        repair + 1, task.candidate_index)
                break
            turn = context.current_turn
            candidate = Task(
                query=task.query, candidate_index=len(turn.tasks), covered=list(task.covered),
                spec=deepcopy(task.spec), reference=deepcopy(task.reference),
                construction={
                    "schema_exporter_version": SCHEMA_EXPORTER_VERSION,
                    "tool_calls": deepcopy(task.construction["tool_calls"]),
                    "reference_reply": task.construction["reference_reply"],
                    "execution": deepcopy(task.construction.get("execution", {})),
                    "contract_repair": {
                        "parent": task.candidate_index, "round": repair + 1,
                        "feedback": deepcopy(findings),
                        **({"previous_rejection": deepcopy(previous_rejection)}
                           if previous_rejection else {}),
                    },
                    **({"evolution": deepcopy(task.construction["evolution"])}
                       if "evolution" in task.construction else {}),
                },
            )
            turn.tasks.append(candidate)
            try:
                packet = await propose.propose(
                    self, context, candidate,
                    sub_id=f"{self.propose_agent.name}:{len(context.turns)}:{candidate.candidate_index}:binding",
                    preserved_evidence={
                        check_id: deepcopy(task.construction["evidence"][check_id])
                        for check_id in task.construction.get("evolution", {}).get("preserved_check_ids", [])
                    },
                    feedback=propose.proposal_feedback(
                        task,
                        "Grade audit found a request-grounded contract defect:\n"
                        + json.dumps(findings, ensure_ascii=False)
                        + ("\nThe previous binding repair was rejected by the candidate judges:\n"
                           + json.dumps(previous_rejection, ensure_ascii=False)
                           + "\nAddress every finding in both the Grade audit defect and the previous "
                             "candidate-judge rejection while keeping all other valid bindings intact."
                           if previous_rejection else "")
                        + "\nRepair only evidence bindings. Keep task.request, reference_reply and tool_calls "
                          "exactly unchanged. Cover the quoted obligation and its entire relationship scope; "
                          'use executed events (with "trajectory": true on the assertion) for required order '
                          "or no-touch rules. Do not delete an obligation, narrow a scope, "
                          "or require this reference's particular route. Reject if it cannot be observed.",
                    ),
                )
                if "rejection" in packet:
                    rejection = packet["rejection"]
                    self._reject(candidate, rejection["reason"], rejection["evidence"])
                    if rejection["reason"] == "inaccessible_evidence":
                        break
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                if (
                    packet["task"]["request"] != task.query
                    or packet["task"]["reference_reply"] != task.construction["reference_reply"]
                    or sha256_json(packet["tool_calls"]) != sha256_json(task.construction["tool_calls"])
                ):
                    self._reject(candidate, "contract_repair_drift", "A binding repair must preserve the request and reference calls.")
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                if sha256_json(packet["evidence"]) == sha256_json(task.construction["evidence"]):
                    self._reject(candidate, "contract_repair_unchanged", "The audit defect received no binding change.")
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                candidate.construction["evidence"] = packet["evidence"]
                reviewed = await execute.judge_candidate(self, context, candidate)
                if not reviewed["accepted"]:
                    self._reject(candidate, reviewed["reason"], json.dumps(reviewed["feedback"], ensure_ascii=False))
                    if reviewed["route"] == "infrastructure":
                        task.grade_status = "infra_error"
                        task.grade_error = json.dumps(reviewed["feedback"], ensure_ascii=False)
                        task.construction["qualification"] = {
                            "status": "infra_error", "stage": "binding", "error": task.grade_error,
                            **({"failure_kind": reviewed["failure_kind"]} if reviewed.get("failure_kind") else {}),
                        }
                        break
                    if reviewed["route"] == "design":
                        break
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                if not _same_repair_spec(task, candidate):
                    self._reject(candidate, "contract_repair_drift", "A binding repair must preserve every Design check.")
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                candidate.validity_status = "valid"
                candidate.validity_evidence = "Binding repair accepted by Review, Backward Judge and the no-op gate; parent plan reused."
                await self._qualify_grade(context, candidate)
                if candidate.grade_trustworthy is True and not evolve.repaired_witness(context, candidate):
                    self._reject(candidate, "evolution_witness_drift", "The repaired bindings no longer preserve the parent's W2 witness.")
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    continue
                task = turn.best_task = candidate
                previous_rejection = None
            except TimeoutError:
                raise
            except (ModelOutputError, ModelOutputValidationError) as exc:
                candidate.construction["contract_repair"]["error"] = f"{type(exc).__name__}: {exc}"
                self._reject(candidate, "unverified", str(exc))
                previous_rejection = deepcopy(candidate.construction["rejection"])
                self.logger.logger.warning("⚠️ Contract binding repair output failed: %s", exc)
                continue
            except Exception as exc:
                candidate.construction["contract_repair"]["error"] = f"{type(exc).__name__}: {exc}"
                self._reject(candidate, "unverified", candidate.construction["contract_repair"]["error"])
                if failure_kind := provider_failure_kind(exc):
                    task.grade_status = "infra_error"
                    task.grade_error = candidate.construction["contract_repair"]["error"]
                    task.construction["qualification"] = {
                        "status": "infra_error", "stage": "binding",
                        "failure_kind": failure_kind, "error": task.grade_error,
                    }
                self.logger.logger.warning("⚠️ Contract binding repair failed: %s", exc)
                break
        return task

    async def _resume_qualification(self, context: QueryGenContext) -> None:
        self._prepare_context(context)
        turn = context.current_turn
        data = context.qualification_checkpoint["metadata"]
        by_index = {t.candidate_index: t for t in turn.tasks}
        task = by_index[data["candidate"]]
        context.family = task.construction.get("family")
        await self._qualify_grade(context, task, checkpoint=data)
        repair = task.construction.get("contract_repair") or {}
        if repair and task.grade_trustworthy is True and not evolve.repaired_witness(context, task):
            self._reject(task, "evolution_witness_drift", "The repaired bindings no longer preserve the parent's W2 witness.")
            task = by_index[repair["parent"]]
        turn.best_task = task
        task = await self._repair_grade_contract(context, task, start_round=repair.get("round", 0))
        evolution = task.construction.get("evolution") or {}
        if evolution.get("role") == "child" and task.grade_trustworthy is not True and task.grade_status != "infra_error":
            parent = turn.best_task = by_index[evolution["parent"]]
            parent.construction.setdefault("evolution", {})["outcome"] = "child_not_qualified"
            await self._grade_for_commit(context, parent)
        await self._commit_turn(context, len(context.turns))

    def _save_qualification(self, context, task, stage, draft=None):
        if context.family:
            task.construction["family"] = deepcopy(context.family)
        context.qualification_checkpoint = pending.snapshot(self, context, task, stage, draft)
        self._save_sample(context, status="generating", outcome="incomplete")

    async def _qualify_grade(self, context: QueryGenContext, task: Task, *, checkpoint=None) -> None:
        """Finish the pending gates; a snapshot alone is never a qualification."""
        if task.construction.get("qualification", {}).get("status") == "qualified":
            if evidence.input_identity(self, context, task) != task.construction.get("input_identity"):
                raise ValueError("Existing qualified candidate input identity changed")
            if problem := evidence.qualification_problem(asdict(task)):
                raise ValueError(f"Existing qualification is invalid: {problem}")
            return
        task.grade_status = "failed"
        task.grade_error = ""
        task.grade_trustworthy = False
        if checkpoint is None:
            self._save_qualification(context, task, "contract_accepted")
        stage = "contrast"
        try:
            contrast_kwargs = {}
            if blind_witnesses := task.construction.get("_blind_external_witnesses"):
                contrast_kwargs["external_witnesses"] = blind_witnesses
            if blind_negatives := task.construction.get("_blind_external_negatives"):
                contrast_kwargs["external_negatives"] = blind_negatives
            if checkpoint is None or checkpoint["stage"] == "contract_accepted":
                await contrast.build_contrast_cases(self, context, task, **contrast_kwargs)
                self._save_qualification(context, task, "contrast_ready")
            stage = "grade"
            await pending.generate_grader(
                self, context, task, (checkpoint or {}).get("draft"),
                lambda draft: self._save_qualification(context, task, "grade_ready", draft),
            )
            if task.grade_trustworthy is not True:
                raise ValueError("GradeGen completed without a trustworthy grader.")
            task.grade_trustworthy = False
            task.construction["qualification"] = pending.qualified_receipt(task)
            task.grade_trustworthy = True
            task.grade_status = "successful"
        except Exception as e:
            task.grade_trustworthy = False
            if error_category(e) == "timeout":
                raise TimeoutError("Pending qualification interrupted") from e
            infrastructure = provider_failure_kind(e)
            if infrastructure:
                task.grade_status = "infra_error"
            task.grade_error = f"{type(e).__name__}: {e}"
            task.construction["qualification"] = {
                "status": task.grade_status,
                **({"failure_kind": infrastructure} if infrastructure else {}),
                "error": task.grade_error,
                "stage": stage,
            }
            self.logger.logger.warning("⚠️ Grade function generation failed: %s", e)

    def _clock_only(self, env: str) -> bool:
        """Whether every Advance-writable path of `env` is a clock that advance_clocks already sets."""
        hooked = getattr(self.tool_manager._servers[env]["module"], "advance", None) is not None
        return all(
            path in ("/current_time", "/current_date") or hooked and path.rsplit("/", 1)[-1] == "today"
            for path in self.tool_manager.authoring_policy(env).get("advance") or []
        )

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
        seeded_states, seed_receipt = {}, {}
        if new_envs:
            seed_environments = getattr(self, "seed_environments", None)
            if seed_environments is None:
                raise ValueError(
                    "This lifecycle introduces new environments but no Seed provider is attached."
                )
            seeded_states, seed_receipt = await seed_environments(
                context,
                new_envs,
                next_phase,
                effective_at,
                existing_state=base,
                sub_id=f"SeedAgent:{next_phase.id}:{attempt}",
            )
            if set(seeded_states) != set(new_envs):
                raise ValueError("Boundary Seed must return exactly the new environments.")
            base.update(deepcopy(seeded_states))

        advance_manifest: list = []
        if next_phase.event.public_input:
            summary = ("Literal public input will be delivered in the next request. Deterministic lifecycle "
                       "time effects and new-environment baselines were applied; no additional Advance "
                       "author edits or solver calls processed this input.")
            next_state, calls = base, []
        elif existing_envs and not all(self._clock_only(env) for env in existing_envs):
            agent = self.advance_agent
            prompt = ADVANCE_AGENT_USER_PROMPT.format(
                event_description=next_phase.event.description,
                situation=next_phase.event.situation,
                effective_at=effective_at,
                scenario=context.current_scenario.narrative,
                persona=context.persona,
                history=render_turns(context.turns + [context.current_turn]),
                existing_envs=json.dumps(existing_envs, ensure_ascii=False),
                seeded_envs=json.dumps(new_envs, ensure_ascii=False),
                schema=self.tool_manager.get_config_schema(existing_envs),
            )
            summary, next_state, calls = await self._advance_world(
                agent, id=context.id, sub_id=f"{agent.name}:{turn_idx}" + (f":retry{attempt}" if attempt else ""),
                context=context, system_prompt=ADVANCE_AGENT_PROMPT, prompt=prompt,
                state=base,
                envs=existing_envs, max_steps=self.config.max_interaction_steps,
                manifest_out=advance_manifest,
            )
        else:
            summary, next_state, calls = "", base, []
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
            summary=summary,
            seed_manifest=list(seed_receipt.get("manifest") or []),
            advance_manifest=advance_manifest,
            seeded_state_sha256={
                env: sha256_json(state)
                for env, state in seeded_states.items()
            },
        )

    def _persist_selected_turn(
        self,
        context: QueryGenContext,
        *,
        final_state: dict,
        next_state: dict,
        advance: Optional[AdvanceRecord],
        block_reason: str = "",
    ) -> None:
        """Persist the judged reference and its optional next-phase boundary; block_reason skips the rest of the ladder first."""
        turn = context.current_turn
        turn.final_state = final_state
        turn.next_state = next_state
        turn.advance = advance
        turn.end_time = advance.effective_at if advance is not None else turn.start_time

        context.commit_turn()
        context.qualification_checkpoint = None
        if block_reason: # Before the save, so a crash cannot leave a snapshot with an unblocked ladder
            blocked = context.current_scenario.block_pending(block_reason)
            self.logger.logger.info("⏭️ Committed current task; ladder blocked at next phase: %s", blocked.id if blocked else "none")
        self._save_sample(
            context,
            status="generating", outcome="incomplete", error=context.error,
        )
        self.context_manager.close_session(context.id)

    async def _commit_turn(self, context: QueryGenContext, turn_idx: int) -> None:
        """Commit the judged reference, then attach the next Phase's entry Event."""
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
        public_input = phase_public_input(scenario, turn.best_task)
        if public_input and public_input not in turn.best_task.query:
            raise ValueError("Selected request is missing its literal public input.")
        agent_state = deepcopy(turn.best_task.reference.final_state)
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

            def block_ladder(exc: BaseException, reason: str) -> None:
                self._persist_selected_turn(
                    context,
                    final_state=agent_state,
                    next_state=deepcopy(agent_state),
                    advance=None,
                    block_reason=(
                        f"ladder_blocked:{reason}: "
                        f"{truncate(str(exc) or type(exc).__name__, self.config.max_evidence_item_chars)}"
                    ),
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
                    block_ladder(exc, "advance_blocked")
                    return
                except (asyncio.CancelledError, KeyboardInterrupt, SystemExit) as exc:
                    # Keep the completed reference before propagating the interrupted boundary.
                    block_ladder(exc, "advance_interrupted")
                    raise
                except Exception as exc:
                    if attempt:
                        block_ladder(exc, "advance_failed")
                        return
                    self.logger.logger.warning("⚠️ Advance failed, retrying once in a fresh session: %s", exc)

        self.logger.logger.info(
            "🏁 Finish construction | grade status %s | trustworthy %s",
            turn.best_task.grade_status,
            turn.best_task.grade_trustworthy,
        )
        self._persist_selected_turn(
            context,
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
                if sha256_json(canonical) != sha256_json(state):
                    raise ValueError(f"Seed snapshot for {env} is not canonical")
            expected_seed_hash = scenario.seed_receipt.get("state_sha256")
            if not expected_seed_hash:
                raise ValueError("Seed snapshot receipt is missing state_sha256")
            if expected_seed_hash != sha256_json(scenario.state):
                raise ValueError("Seed snapshot hash does not match its receipt")
        for index, turn in enumerate(scenario.turns):
            if turn.init_state != current:
                raise ValueError(
                    f"Turn {index} init_state does not match replayed lifecycle state."
                )
            task = turn.best_task
            if (
                task is None or not task.solvable
                or execute.gate_reason(self, task.reference)
            ):
                raise ValueError(f"Turn {index} requires a valid completed reference.")
            public_input = phase_public_input(scenario, task)
            if public_input and public_input not in task.query:
                raise ValueError(f"Turn {index} request is missing its literal public input.")
            if turn.final_state != task.reference.final_state:
                raise ValueError(f"Turn {index} final_state differs from its reference.")
            active = list(scenario.phases[index].envs)
            divergence = replay_public_calls(
                self.tool_manager, turn.init_state, active,
                f"checkpoint-{uuid4().hex}:{index}", task.reference.trajectory,
                turn.final_state, self.config.max_repeated_results,
            )
            if divergence:
                raise ValueError(f"Turn {index} reference replay diverged: {divergence}")
            if turn.advance is None:
                expected_state = deepcopy(turn.final_state)
            else:
                next_phase = scenario.phases[index + 1]
                if next_phase.event.public_input and (turn.advance.calls or turn.advance.advance_manifest):
                    raise ValueError("Public input boundary cannot carry existing-world author calls or an Advance manifest.")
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
                        != sha256_json(seeded)
                    ):
                        raise ValueError(f"Boundary Seed hash differs for {env}.")
                    canonical = self.tool_manager.canonicalize_config(
                        env,
                        deepcopy(seeded),
                    )
                    if sha256_json(canonical) != sha256_json(seeded):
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
        """Drop a failed turn and preserve retryable phases for a later resume."""
        evidence = evidence or (
            task.reference.judge.evidence if task and task.reference else ""
        )
        blocked = next((phase for phase in context.current_scenario.phases if phase.status == "pending"), None)
        if context.current_turn is not None and blocked is not None:
            phase_index = context.current_scenario.phases.index(blocked)
            diagnostic = asdict(context.current_turn)
            # Keep the complete turn; empty grade fields must not crowd out
            # rejection evidence in EnvEvo's bounded candidate excerpts.
            diagnostic["candidates"] = [
                {key: value for key, value in candidate.items()
                 if key not in {"grade_error", "grade_trustworthy"} or value not in (None, "")}
                for candidate in diagnostic["tasks"]
            ]
            diagnostic.update(
                id=context.id, phase=blocked.id,
                construction={"rejection": {"reason": reason, "evidence": evidence}},
            )
            # Diagnostic-only: no task.json and no entry in the committed turns.
            atomic_write(
                self.task_folder(context) / f"phase_{phase_index}" / "construction.json",
                diagnostic, durable=True, default=str,
            )
        retryable = (
            reason in {"construction_budget_exhausted", "judge_output_failure", "judge_infrastructure_failure"}
            and (not context.current_scenario.turns or context.current_scenario.turns[-1].advance is not None)
        )
        reason_text = truncate(str(evidence), self.config.max_evidence_item_chars)
        if retryable:
            setattr(context, "_stop_after_phase_failure", True)
            self.logger.logger.info("⏸️ Preserve pending phase for resume (%s): %s", reason, blocked.id if blocked else "none")
        else:
            context.current_scenario.block_pending(f"ladder_blocked:{reason}: {reason_text}")
        self.logger.logger.info(
            "⏭️ Stop evolving without a committed task (%s); ladder blocked at phase: %s",
            reason, blocked.id if blocked else "none",
        )
        context.current_turn = None
        context.qualification_checkpoint = None
        self.context_manager.close_session(context.id)

    def _save_sample(
        self, context: QueryGenContext, *, status: str,
        outcome: str, error: Optional[str] = None,
    ) -> None:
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
            "current_turn": asdict(context.current_turn) if context.current_turn else None,
            "metrics": metrics,
            "judge_config": {"system_prompt": JUDGE_AGENT_PROMPT},
        }
        if context.plan:
            sample["plan"] = deepcopy(context.plan)
            if context.plan.get("ecosystem"):
                sample["ecosystem"] = context.plan["ecosystem"]
        if context.qualification_checkpoint:
            # Audit and repairs may have mutated the live task before cancellation.
            # Only persist the frozen pre-gate turn alongside its stage receipt.
            checkpoint = context.qualification_checkpoint
            sample["current_turn"] = checkpoint["turn"]
            sample["qualification_checkpoint"] = {k: v for k, v in checkpoint.items() if k != "turn"}
        from src.data.task_bundle import save_task
        save_path = save_task(sample, self.task_folder(context), self.tool_manager)
        self.logger.logger.info("✅ Task saved to %s", save_path)
        self.logger.logger.info(
            "📊 Turns %d | Phases done %d, skipped %d | Qualified %d, diagnostic %d",
            metrics["turns"], metrics["phases_done"],
            metrics["phases_skipped"],
            metrics["grader_qualified"], metrics["diagnostic_only"],
        )

    async def terminate(
        self,
        context: QueryGenContext,
        error: Optional[str] = None,
    ) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        await self.dump_log(
            context.id,
            f"design_{self.config.model_alias('design')}",
            f"propose_{self.config.model_alias('propose')}",
        )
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
        context.outcome = outcome

        self._save_sample(context, status="finalized", outcome=outcome, error=error)
        context.status = "finalized"

        # Close session
        self.context_manager.close_session(context.id)

    async def gen(
        self,
        ckpt_path: Optional[str | Path] = None,
        context: Optional[QueryGenContext] = None,
        *,
        finalize: bool = False,
    ) -> QueryGenContext:
        # Authenticate frozen sources before adopting or finalizing over the original checkpoint.
        ckpt = load_query_sample(ckpt_path) if ckpt_path else None
        checkpoint_manager = self._checkpoint_manager(ckpt)
        context = context or QueryGenContext(config=self.config, id=uuid4().hex)
        batch_folder = self._task_folders.get(context.id, self.batch_folder)
        if batch_folder is not None:
            self.use_task_folder(context.id, batch_folder)
        context.status = "generating"
        if not finalize:
            context.error = None
        interrupted: Optional[BaseException] = None
        primary_error: Optional[BaseException] = None

        # Run standalone: restore a checkpoint or take an already-planned context, then finalize
        try:
            if ckpt is not None:
                registry = Path(ckpt["environment_config_path"])
                # A whole task resumes in place; a selected phase branches into a new task
                if not ckpt.get("task_selection"):
                    if batch_folder is not None: # The checkpoint id replaces the fresh one registered above
                        self._task_folders.pop(context.id, None)
                        self.logger.task_logs.pop(context.id, None)
                    context.id = ckpt["id"]
                    if registry.name == "lifecycle.json":
                        self.use_task_folder(context.id, registry.parent)
                    elif batch_folder is not None:
                        self.use_task_folder(context.id, batch_folder)
                self._restore_checkpoint(context, ckpt, checkpoint_manager)
                self.logger.logger.info("📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs))
            # Open the folder before any stage logs; ScenGen already opened it at Plan time
            if context.envs:
                self.task_folder(context)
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
                if ckpt and "qualification_checkpoint" in ckpt and not ckpt.get("task_selection"):
                    try:
                        pending.restore(self, context, ckpt["qualification_checkpoint"], ckpt["current_turn"])
                    except (KeyError, ValueError, IndexError, StopIteration, AttributeError, TypeError, AssertionError) as exc:
                        self.logger.logger.warning("Ignoring stale qualification checkpoint: %s", exc)
                        context.current_turn = context.qualification_checkpoint = None
                while context.current_scenario.pending_phases:
                    if ckpt and context.qualification_checkpoint:
                        await self._resume_qualification(context)
                        continue
                    if past_soft_deadline():
                        blocked = context.current_scenario.block_pending(
                            "ladder_blocked:batch_deadline: the batch's soft deadline passed")
                        self.logger.logger.info("⏭️ Soft deadline: no new phase from %s", blocked.id)
                        break
                    self.logger.logger.info(
                        "🔄 Phase %s | TaskSpec construction",
                        context.current_scenario.pending_phases[0].id,
                    )
                    await self.construct(context)
                    if getattr(context, "_stop_after_phase_failure", False):
                        break
        except asyncio.CancelledError as exc:
            # A batch time limit or an interrupt, not a pipeline defect: no traceback
            context.error = f"CancelledError: {exc}".rstrip(": ")
            self.logger.logger.warning("⏹️ Pipeline cancelled, saving artifacts and logs.")
            interrupted = primary_error = exc
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            context.error = traceback.format_exc()
            self.logger.logger.exception("❌ Pipeline aborted by %s, saving artifacts and logs.", type(exc).__name__)
            primary_error = exc
            interrupted = None if isinstance(exc, Exception) else exc

        try:
            await self.terminate(
                context,
                error=context.error,
            )
        except BaseException:
            try:
                self.context_manager.close_session(context.id)
            except Exception:
                self.logger.logger.exception("Could not close the failed finalization session.")
            if primary_error is None:
                raise
            self.logger.logger.exception("Finalization failed; preserving the pipeline's primary exception.")
            raise primary_error
        if interrupted is not None:
            raise interrupted
        return context
