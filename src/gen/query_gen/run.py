"""Coordinate QueryGen stages, lifecycle progress, and persistence."""
import asyncio
import json
import re
import traceback
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv
from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked, past_soft_deadline
from src.gen.task_contract import TaskSpec
from src.gen.grade_gen import GradeGen, GradeGenConfig
from src.gen.grade_gen.prompts import CONTRAST_AGENT_PROMPT
from src.tools.tool_manager import BUILTIN_ENVS, ToolManager
from src.utils.decorator import ContextOverflowError, ModelOutputError, provider_failure_kind
from src.utils.parser import truncate
from src.utils.query_sample import load_query_sample
from src.gen.query_gen.instructions import (
    get_backward_judge_agent_instructions,
    get_propose_agent_instructions,
    get_world_agent_instructions,
)
from src.gen.query_gen.review import get_review_agent_instructions, immutable_reply_obligations, original_request
from src.gen.query_gen.query import (
    AdvanceRecord,
    Phase,
    Scenario,
    Task,
    Turn,
    load_scenario,
    render_turns,
    validate_scenario_progress,
)
from src.gen.query_gen.prompts import (
    ADVANCE_AGENT_PROMPT,
    ADVANCE_AGENT_USER_PROMPT,
    PROPOSE_AGENT_PROMPT,
    PROPOSE_STORAGE_CONTRACT,
    DESIGN_AGENT_PROMPT,
    JUDGE_AGENT_PROMPT,
    FORWARD_JUDGE_AGENT_PROMPT,
)

from src.gen.grade_gen import contrast, evidence

from . import design, evolve, execute, propose
from .complexity import WORKLOAD_LEVELS
from .difficulty import TARGET_POOLS, quality_acceptance, record_difficulty_profile
from src.gen.task_quality import quality_acceptance as task_quality_acceptance, review_quality_metrics
from .execute import replay_public_calls
from src.gen.grade_gen.evidence import qualification_evidence_digest
from src.gen.grade_gen.state import QUALIFICATION_POLICY_VERSION, BOUND_POLICY_VERSION
from src.gen.grade_gen.bindings import bound_evidence
from src.utils.hashing import sha256_json, sha256_text
from src.utils.run_metadata import atomic_write, merge_run_metadata


load_dotenv()
set_tracing_disabled(True)


@dataclass
class QueryGenConfig(GenConfig):
    agent_names = ("design", "propose", "review", "backward_judge", "forward_judge", "advance", "contrast", "contrast_edit")

    # Execution and trajectory hygiene
    max_evidence_item_chars: int = 2048 # Characters per item in rendered evidence and diagnostics
    max_tool_result_chars: int = 16000 # Characters per live tool result sent to an agent; 0 preserves the full result
    max_history_chars: int = 260000 # Session characters before old results and long messages are shortened (~85k tokens at 3.1 chars/token); 0 disables
    max_interaction_steps: int = 40 # Tool rounds per Judge or Contrast run
    max_propose_steps: int = 24 # Tool rounds per Propose exploration/repair run (prevents runaway 30+ step sessions)
    max_advance_steps: int = 16 # Tool rounds per Advance phase-boundary run (prevents runaway patch loops)
    max_repeated_results: int = 3 # Identical call/result triples tolerated before the futility fuse warns; 2x hard-stops the attempt
    max_plan_calls: int = 28 # Public calls allowed in a Propose reference plan

    # Construction budget
    max_designs: int = 3 # Design drafts per phase; each gets one Propose plus max_repairs repairs
    max_repairs: int = 2 # Propose repairs per Design before it is redesigned

    # Task evolution before GradeGen: each round evolves the last accepted child
    max_task_evolve: int = 2 # Maximum challenge-increase rounds; 0 disables
    task_evolve_levels: tuple = ("easy", "medium", "unassessed") # Eligible workload buckets, not measured difficulty

    # Generation intent only: no inferred solver performance or implicit budget increase.
    target_pool: str = "standard_rl"
    record_difficulty_profile: bool = True

    # File management
    save_folder: str = "tasks"

    def __post_init__(self):
        super().__post_init__()

        positive = {
            "max_interaction_steps": self.max_interaction_steps,
            "max_propose_steps": self.max_propose_steps,
            "max_advance_steps": self.max_advance_steps,
            "max_designs": self.max_designs,
        }
        for name, value in positive.items():
            if value < 1:
                raise ValueError(f"{name} must be positive.")
        if min(self.max_repairs, self.max_evidence_item_chars, self.max_tool_result_chars, self.max_history_chars) < 0:
            raise ValueError("max_repairs and character limits must be non-negative.")
        if self.max_repeated_results < 1:
            raise ValueError("max_repeated_results must be positive.")
        if not 1 <= self.max_plan_calls <= self.max_interaction_steps:
            raise ValueError("Step budgets must satisfy 1 <= max_plan_calls <= max_interaction_steps.")
        if type(self.max_task_evolve) is not int or self.max_task_evolve < 0:
            raise ValueError("max_task_evolve must be a non-negative integer.")
        self.task_evolve_levels = tuple(self.task_evolve_levels)
        if not set(self.task_evolve_levels) <= set(WORKLOAD_LEVELS):
            raise ValueError(f"task_evolve_levels must be drawn from {WORKLOAD_LEVELS}.")
        if self.target_pool not in TARGET_POOLS:
            raise ValueError(f"target_pool must be one of {TARGET_POOLS}.")
        if type(self.record_difficulty_profile) is not bool:
            raise ValueError("record_difficulty_profile must be a boolean.")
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
         "situation": phase["event"].get("situation", ""), "envs": phase["envs"]}
        for phase in scenario["phases"]
    ]}


def _reference_problem(task: Task) -> str:
    """A retained reference dispute invalidates the execution, not only its grader."""
    reference = task.reference
    cases = (task.construction.get("repair_bank") or {}).get("cases") or []
    if not cases:
        return ""  # No retained adjudication supersedes the construction verdict.
    if reference is None:
        return "The current reference execution is missing."
    key = evidence.attempt_identity({"trajectory": reference.trajectory, "final_state": reference.final_state})
    retained = [case for case in cases if evidence.attempt_identity(case) == key]
    if not retained or any(case.get("attempt_sha256") != key for case in retained):
        return "The retained bank has no authenticated current reference capture."
    if any(case.get("semantic_disputed") or case.get("request_satisfied") is not True for case in retained):
        return "The retained reference has a negative or unresolved whole-request verdict."
    if (reference.termination_reason != "assistant_final"
            or reference.judge.termination_reason in {"error", "missing_verdict"}
            or reference.judge.decision is not True or reference.judge.request_satisfied is not True):
        return "The current reference is not independently verified complete."
    return ""


class QueryGen(Gen):
    def __init__(
        self,
        config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
        tool_manager: Optional[ToolManager] = None,
        *,
        batch_folder: Optional[str | Path] = None,
    ):
        self.tool_manager = tool_manager or ToolManager(str(config.environment_config_path))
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
        self.design_model = self._load_model(self.config.model_alias("design"))
        self.propose_model = self._load_model(self.config.model_alias("propose"))
        self.review_model = self._load_model(self.config.model_alias("review"))
        self.backward_judge_model = self._load_model(self.config.model_alias("backward_judge"))
        self.forward_judge_model = self._load_model(self.config.model_alias("forward_judge"))
        self.advance_model = self._load_model(
            self.config.model_alias("advance"),
        )
        # Contrast runs in this gen's public-tool loop, so its spend is logged and reconciled here
        self.contrast_model = self._load_model(self.config.model_alias("contrast"))

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.design_agent = Agent(
            name="DesignAgent",
            model=self.design_model,
            model_settings=self.agent_model_settings("design"),
            instructions=DESIGN_AGENT_PROMPT,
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
        context.propose_prompt = PROPOSE_AGENT_PROMPT + "\n\n" + storage
        context.backward_judge_prompt = JUDGE_AGENT_PROMPT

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
            if task.validity_status != "valid":
                self._discard_turn(context, task, "reference_invalidated", task.validity_evidence)
                return None
            if task.grade_trustworthy is True and task.construction.get("evolution", {}).get("role") == "child":
                task.construction["evolution"]["outcome"] = "qualified_child"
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
        design_origin = len(turn.tasks)
        feedback = ""
        repairs = 0
        designs = self.config.max_designs if fixed else 0
        extra_repaired = False # One extra repair per Design for a failure Propose can fix in place
        blocked = "" # Set when two plans die on the same tool exception, which a third cannot fix
        last_crash = "" # The tool exception the previous plan died on, if any

        # Propose repairs stay within their Design draft, so mechanical failures cannot starve redesign
        while design_spec is not None or designs < self.config.max_designs:
            if design_spec is None:
                designs += 1
                try:
                    design_spec = await design.design(
                        self, context, rejected,
                        sub_id=f"{self.design_agent.name}:{len(context.turns)}:{len(turn.tasks)}",
                    )
                    if isinstance(design_spec, dict):
                        rejection = design_spec["rejection"]
                        task = Task(
                            candidate_index=len(turn.tasks),
                            covered=[context.current_scenario.pending_phases[0].id],
                            construction={"design_disposition": design_spec},
                        )
                        turn.tasks.append(task)
                        self._reject(task, rejection["reason"], rejection["evidence"])
                        self._discard_turn(context, task, "unsupported_public_input", rejection["evidence"])
                        return None
                    design_origin = len(turn.tasks)
                    repairs = 0
                    extra_repaired = False
                except ModelOutputError as exc:
                    pending = context.current_scenario.pending_phases
                    task = Task(
                        candidate_index=len(turn.tasks),
                        covered=[pending[0].id],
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
                construction={"design_origin": design_origin, **({"evolution": {
                    "role": "child",
                    **({"preserved_check_ids": sorted(preserved_evidence)} if preserved_evidence else {}),
                }} if fixed else {})},
            )
            if repairs and (original := original_request(context, turn.tasks[-1])):
                task.construction["original_request"] = original
            if fixed and turn.best_task is not None:
                task.construction["evolution"]["parent"] = turn.best_task.candidate_index
            turn.tasks.append(task)
            fixable = False # A mechanical plan failure or a propose-owned judge finding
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
                )
            except ContextOverflowError as exc:
                # One overlong exploration costs this candidate, never the lifecycle
                proposal = None
                failure = (
                    f"Propose produced no valid packet: {exc} Explore with filtered or paged calls "
                    "and read only the records the plan needs."
                )
                self._reject(task, "unverified", failure)
            except ModelOutputError as exc:
                proposal = None
                failure = f"Propose produced no valid packet: {exc}"
                self._reject(task, "unverified", failure)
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
                else:
                    # Provider failures come back as an infrastructure route, never as an exception
                    review_result = await execute.judge_candidate(self, context, task)
                    if review_result.get("quality_only") and repairs >= self.config.max_repairs:
                        # Keep Review's original findings; style is not task invalidity.
                        review_result["accepted"] = True
                    if review_result["accepted"]:
                        task.validity_status = "valid"
                        task.validity_evidence = (
                            "Reference and no-op outcomes verified; remaining presentation/lever findings "
                            "are retained in Review after the repair allowance."
                            if review_result.get("quality_only") else
                            "Review, Backward Judge, and Forward Judge accepted the executed proposal."
                        )
                        task.construction["quality_acceptance"] = quality_acceptance(review_result, repairs)
                        record_difficulty_profile(self, context, task)
                        turn.best_task = task
                        return task
                    failure = json.dumps(review_result["feedback"], ensure_ascii=False)
                    self._reject(task, review_result["reason"], failure)
                    if review_result["route"] == "design":
                        obligations = immutable_reply_obligations(task, pending[0].event.public_input)
                        if obligations:
                            if not fixed:
                                self._discard_turn(
                                    context, task, "unsupported_public_input",
                                    "Immutable input requires ungraded communication: "
                                    + json.dumps(obligations, ensure_ascii=False),
                                )
                            return None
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
                            context, task, "judge_infrastructure_failure", failure,
                        )
                        return None
                    fixable = True

            # A failed call, a copied id or a judge finding on the plan is fixable in the kept session
            extra = fixable and not extra_repaired and repairs >= self.config.max_repairs
            if repairs < self.config.max_repairs or extra:
                feedback = propose.proposal_feedback(task, failure)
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

    async def _grade_for_commit(self, context: QueryGenContext, task: Task) -> Task:
        """Qualify, then repair bindings or adjudicate labels without changing the request or reference."""
        await self._qualify_grade(context, task)
        task = await self._repair_grade_contract(context, task)
        if problem := _reference_problem(task):
            self._reject(task, "reference_invalidated", problem)
            task.grade_trustworthy = False
            if task.grade_status != "infra_error":
                task.grade_status, task.grade_error = "failed", problem
                task.construction["qualification"] = {"status": "failed", "stage": "reference", "error": problem}
        record_difficulty_profile(self, context, task)
        return task

    async def _repair_grade_contract(self, context: QueryGenContext, task: Task) -> Task:
        """Consume QueryGen-owned findings within the same binding/label repair allowance."""
        previous_rejection = next((
            deepcopy(attempt.construction["rejection"])
            for attempt in reversed(context.current_turn.tasks)
            if attempt.construction.get("contract_repair", {}).get("parent") == task.candidate_index
            and attempt.construction.get("rejection", {}).get("reason") == "defect"
        ), None)
        grade_rounds = 0
        label_rounds = 0
        evidence_parent = task  # Evidence survives even a rejected evolution-binding repair.
        seen_label_disputes = set(task.construction.get("label_adjudication_signatures") or [])
        accepted_best_error = task.grade_error
        stop_reason = ""
        binding_review_retries = 0
        max_binding_review_retries = 1
        while True:
            feedback = task.construction.get("grade_feedback") or {}
            findings = [
                item for item in feedback.get("feedback", [])
                if (item.get("kind") in {"contract_defect", "label_dispute"} and item.get("owner") == "query_gen")
                or evidence.ownership_adjudicable(task, item)
            ]
            if task.grade_trustworthy is True or task.grade_status == "infra_error" or not findings:
                if not task.grade_trustworthy and any(item.get("kind") == "ownership_unresolved" for item in feedback.get("feedback", [])):
                    stop_reason = "ownership_unresolved_without_controlling_public_evidence"
                break
            evolution = task.construction.get("evolution") or {}
            inherited = set(evolution.get("preserved_check_ids", []))
            defective = sorted({item["check_id"] for item in findings
                                if item["kind"] == "contract_defect" and item.get("check_id") in inherited})
            if evolution.get("role") == "child" and defective:
                # Child repair cannot change these predicates. Fallback qualifies and repairs
                # the parent against its own request, opening, and retained executions.
                evolution["outcome"] = "inherited_contract_defect"
                evolution.setdefault("witness", {})["invalidated"] = {"inherited_check_ids": defective}
                break
            label_only = all(item["kind"] in {"label_dispute", "ownership_unresolved"} for item in findings)
            if label_only:
                dispute_sig = sha256_json(sorted(
                    (str(item.get("trial_id") or ""), str(item.get("check_id") or ""),
                     ",".join(sorted(item.get("check_ids") or ()))) for item in findings
                ))
                if label_rounds >= self.config.max_repairs or dispute_sig in seen_label_disputes:
                    stop_reason = ("repeated_label_signature_unresolved" if dispute_sig in seen_label_disputes
                                   else "label_adjudication_budget_exhausted")
                    break
                seen_label_disputes.add(dispute_sig)
                task.construction["label_adjudication_signatures"] = sorted(seen_label_disputes)
            elif grade_rounds >= self.config.max_repairs:
                stop_reason = "contract_repair_budget_exhausted"
                break
            turn = context.current_turn
            candidate = Task(
                query=task.query, candidate_index=len(turn.tasks), covered=list(task.covered),
                spec=deepcopy(task.spec), reference=deepcopy(task.reference),
                construction={
                    "design_origin": task.construction.get("design_origin"),
                    "original_request": original_request(context, task),
                    "tool_calls": deepcopy(task.construction["tool_calls"]),
                    "reference_reply": task.construction["reference_reply"],
                    "label_adjudication_signatures": sorted(seen_label_disputes),
                    "contract_repair": {
                        "parent": task.candidate_index, "round": (label_rounds if label_only else grade_rounds) + 1,
                        "feedback": deepcopy(findings),
                        **({"previous_rejection": deepcopy(previous_rejection)}
                           if previous_rejection else {}),
                    },
                    **({"evolution": deepcopy(task.construction["evolution"])}
                       if "evolution" in task.construction else {}),
                    # Binding-only repair cannot repair a frozen request's style/lever waiver.
                    "quality_acceptance": task_quality_acceptance(task.construction),
                },
            )
            turn.tasks.append(candidate)
            try:
                if label_only:
                    # The accepted inputs did not change: adjudicate saved captures, not another proposal.
                    candidate.construction.update({
                        key: deepcopy(task.construction[key])
                        for key in ("evidence", "noop_check_results", "noop_evidence", "review", "judges",
                                    "execution", "env_refused_checks")
                        if key in task.construction
                    })
                else:
                    packet = await propose.propose(
                        self, context, candidate,
                        binding_only=True,
                        sub_id=f"{self.propose_agent.name}:{len(context.turns)}:{candidate.candidate_index}:binding",
                        preserved_evidence={
                            check_id: deepcopy(task.construction["evidence"][check_id])
                            for check_id in task.construction.get("evolution", {}).get("preserved_check_ids", [])
                        },
                        feedback=propose.proposal_feedback(
                            evidence_parent,
                            "Grade audit found a request-grounded contract defect:\n"
                            + json.dumps(findings, ensure_ascii=False)
                            + ("\nThe previous binding repair was rejected by the candidate judges:\n"
                               + json.dumps(previous_rejection, ensure_ascii=False)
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
                        break
                    if sha256_json(packet["evidence"]) == sha256_json(task.construction["evidence"]):
                        self._reject(candidate, "contract_repair_unchanged", "The audit defect received no binding change.")
                        break
                    candidate.construction["evidence"] = packet["evidence"]
                    reviewed = await execute.judge_candidate(self, context, candidate)
                    # task.query is frozen during binding_only repair; never reject on nonmaterial request style/lever diagnostics.
                    if reviewed.get("quality_only"):
                        reviewed["accepted"] = True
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
                        previous_rejection = deepcopy(candidate.construction["rejection"])
                        has_intent_drift = any(
                            item.get("reason") == "intent_drift" for item in reviewed.get("feedback") or ()
                        )
                        if (
                            reviewed["route"] == "propose"
                            and not has_intent_drift
                            and binding_review_retries < max_binding_review_retries
                        ):
                            binding_review_retries += 1
                            continue
                        grade_rounds += 1
                        binding_review_retries = 0
                        continue
                    if candidate.spec != task.spec:
                        self._reject(candidate, "contract_repair_drift", "A binding repair must preserve every Design check.")
                        break
                if not label_only and candidate.construction["quality_acceptance"]["status"] != "waived":
                    candidate.construction["quality_acceptance"] = quality_acceptance(reviewed, grade_rounds + 1)
                candidate.validity_status = "valid"
                candidate.validity_evidence = (
                    task.validity_evidence if label_only else
                    "Binding repair and reference/no-op outcomes verified; remaining presentation/lever "
                    "findings are retained in Review after the repair allowance."
                    if reviewed.get("quality_only") else
                    "Binding repair accepted by Review, both Judges and the no-op gate."
                )
                await evidence.inherit_repair_bank(self, context, evidence_parent, candidate)
                if problem := _reference_problem(candidate):
                    self._reject(candidate, "reference_invalidated", problem)
                    candidate.grade_status, candidate.grade_trustworthy = "failed", False
                    candidate.grade_error = problem
                    task = candidate  # Do not restore an older positive opinion of this same capture.
                    stop_reason = "reference_invalidated"
                    break
                # Immutable scope was checked above: private rebinding changes no native execution.
                # Re-evaluate every retained witness and require a fresh final-source Audit.
                await self._qualify_grade(context, candidate, reuse_contrast=True)
                if label_only:
                    label_rounds += 1
                else:
                    grade_rounds += 1
                binding_review_retries = 0
                if candidate.grade_trustworthy is True and not evolve.repaired_witness(context, candidate):
                    self._reject(candidate, "evolution_witness_drift", "The repaired bindings no longer preserve the parent's W2 witness.")
                    previous_rejection = deepcopy(candidate.construction["rejection"])
                    evidence_parent = candidate
                    continue
                task = turn.best_task = evidence_parent = candidate
                accepted_best_error = task.grade_error
                previous_rejection = None
            except Exception as exc:
                candidate.construction["contract_repair"]["error"] = f"{type(exc).__name__}: {exc}"
                if failure_kind := provider_failure_kind(exc):
                    task.grade_status = "infra_error"
                    task.grade_error = candidate.construction["contract_repair"]["error"]
                    task.construction["qualification"] = {
                        "status": "infra_error", "stage": "binding",
                        "failure_kind": failure_kind, "error": task.grade_error,
                    }
                self.logger.logger.warning("⚠️ Contract binding repair failed: %s", exc)
                break
        rejected = next((candidate for candidate in reversed(context.current_turn.tasks)
                         if candidate is not task and candidate.construction.get("contract_repair")
                         and (candidate.construction.get("rejection") or candidate.construction["contract_repair"].get("error"))), None)
        if stop_reason or rejected is not None or grade_rounds or label_rounds:
            task.construction["grade_repair_stop"] = {
                "accepted_best_candidate_index": task.candidate_index,
                "accepted_best_error": accepted_best_error,
                "disposition": stop_reason or ("qualified" if task.grade_trustworthy else "rejected_repair"),
                "binding_rounds": grade_rounds, "label_rounds": label_rounds,
                "last_rejected_repair": ({
                    "candidate_index": rejected.candidate_index,
                    "rejection": deepcopy(rejected.construction.get("rejection")),
                    "error": rejected.construction["contract_repair"].get("error", rejected.grade_error),
                } if rejected is not None else None),
            }
        return task

    async def _qualify_grade(self, context: QueryGenContext, task: Task, *, reuse_contrast: bool = False) -> None:
        """Qualify the judged reference, retaining captures after immutable same-request repair."""
        task.grade_status = "failed"
        task.grade_error = ""
        task.grade_trustworthy = False
        stage = "grade" if reuse_contrast else "contrast"
        try:
            if not reuse_contrast:
                await contrast.build_contrast_cases(self, context, task)
            stage = "grade"
            await evidence.generate_grader(self, context, task)
        except Exception as e:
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
        else:
            if task.grade_trustworthy is True:
                task.grade_status = "successful"
                task.construction["qualification"] = {
                    "status": "qualified",
                    "policy_version": (BOUND_POLICY_VERSION if bound_evidence(
                        task.construction.get("evidence", {})) else QUALIFICATION_POLICY_VERSION),
                    "input_sha256": task.construction["input_identity"]["digest"],
                    "contract_sha256": sha256_json(asdict(task.spec)),
                    "evidence_sha256": qualification_evidence_digest(task),
                    "grade_spec_sha256": sha256_json(task.grade_spec),
                    "grade_fcn_sha256": sha256_text(task.grade_fcn),
                }
            else:
                task.grade_error = "GradeGen completed without a trustworthy grader."
                task.construction["qualification"] = {
                    "status": "failed",
                    "error": task.grade_error,
                }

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
            witness = seed_receipt.get("problem_witness")
            if isinstance(witness, dict):
                # This receipt concerns the newly seeded boundary, before Advance may edit
                # existing environments. Retain it privately, never as a later task's proof.
                current = getattr(context, "current_turn", None)
                selected = getattr(current, "best_task", None)
                if selected is not None:
                    selected.construction.setdefault("boundary_quality", {})[next_phase.id] = {
                        "validation_stage": "before_existing_environment_advance",
                        "seed_problem_witness": deepcopy(witness),
                        "seeded_state_sha256": {env: sha256_json(state) for env, state in seeded_states.items()},
                    }
                if witness.get("status") == "failed":
                    # _commit_turn preserves the valid parent and stops the future ladder.
                    # Do not retry/reseed or merge a known-invalid later opening.
                    raise WorldBlocked("New-environment problem witness failed before phase-boundary merge.")
            base.update(deepcopy(seeded_states))

        advance_manifest: list = []
        if getattr(next_phase.event, "public_input", ""):
            summary = ("Public input will be delivered verbatim in the next task request. "
                       "Only lifecycle clocks and any new-environment baselines were materialized; "
                       "no solver work or existing-world author edits were performed.")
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
                envs=existing_envs,
                max_steps=min(self.config.max_interaction_steps, getattr(self.config, "max_advance_steps", 16)),
                manifest_out=advance_manifest,
            )
        else:
            # Clocks already advanced; no other writable business paths need materialization.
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
        """Drop the in-progress turn and block the ladder it got stuck on.

        An ordered ladder cannot skip a rung, so the current phase and every later phase
        are skipped as ladder_blocked and the chain terminates via _route.
        """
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
        context.current_scenario.block_pending(
            f"ladder_blocked:{reason}: {truncate(str(evidence), self.config.max_evidence_item_chars)}",
        )
        self.logger.logger.info(
            "⏭️ Stop evolving without a committed task (%s); ladder blocked at phase: %s",
            reason, blocked.id if blocked else "none",
        )
        context.current_turn = None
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
            "judge_config": {"system_prompt": JUDGE_AGENT_PROMPT, "api_mode": self.config.api_mode},
        }
        if context.plan:
            sample["plan"] = deepcopy(context.plan)
        from src.data.task_bundle import save_task
        save_path = save_task(sample, self.task_folder(context), self.tool_manager)
        coverage = {}
        unassessed = 0
        examples = []
        check_dimensions = Counter()
        check_assessed = check_partial = 0
        for task in committed_tasks:
            review = ((task.construction.get("judges") or {}).get("review") or {}).get("items") or {}
            quality_metrics = review_quality_metrics(review)
            # One selected task contributes at most once per semantic dimension.
            # This is Review-reported coverage, not independent semantic novelty.
            check_dimensions.update(set(quality_metrics.get("check_dimensions") or []))
            check_assessed += quality_metrics.get("check_semantics_status") == "reported"
            check_partial += quality_metrics.get("check_semantics_status") == "partial"
            quality = review.get("quality")
            if not quality:
                unassessed += 1
                continue
            key = (quality["family"], quality["presentation"])
            entry = coverage.setdefault(key, {
                "family": key[0], "presentation": key[1], "count": 0, "qualified": 0,
            })
            entry["count"] += 1
            entry["qualified"] += task.grade_trustworthy is True
            examples.append({
                "family": key[0], "presentation": key[1],
                "goal": truncate(task.spec.goal, 240) if task.spec else "",
                "decisions": [{"decision": truncate(item["decision"], 300),
                               "evidence": truncate(item["evidence"], 300)}
                              for item in quality_metrics.get("valid_choices") or []
                              if item["kind"] == "consumer_selected"][:2],
                "choice_counts": ({kind: sum(item["kind"] == kind for item in quality_metrics["valid_choices"])
                                   for kind in ("consumer_selected", "tool_computed", "public_given")}
                                  if quality_metrics.get("valid_choices") is not None else None),
                "choice_attribution_status": quality_metrics["choices_status"],
                "goal_narrowing": (truncate(quality["goal_narrowing"], 300)
                                   if "goal_narrowing" in quality else None),
                "qualified": task.grade_trustworthy is True,
                "check_semantics_dimensions": quality_metrics.get("check_dimensions"),
            })
        merge_run_metadata(self.task_folder(context), quality={
            "target": context.plan.get("quality_target", {}),
            "actual": list(coverage.values()), "unassessed": unassessed, "examples": examples[-8:],
            "check_semantics": {
                "source": "review_reported", "dimensions": dict(sorted(check_dimensions.items())),
                "assessed_tasks": check_assessed,
                "unassessed_tasks": len(committed_tasks) - check_assessed,
                "partial_tasks": check_partial,
            },
        })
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
        checkpoint_manager = None
        if ckpt is not None:
            registry = Path(ckpt["environment_config_path"])
            if registry.name == "lifecycle.json" or str(registry) != str(self.config.environment_config_path):
                checkpoint_manager = ToolManager(str(registry), require_snapshot_hashes=True)
        context = context or QueryGenContext(config=self.config, id=uuid4().hex)
        batch_folder = self.batch_folder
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
                while context.current_scenario.pending_phases:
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
        except asyncio.CancelledError as exc:
            # A batch time limit or an interrupt, not a pipeline defect: no traceback
            context.error = f"CancelledError: {exc}".rstrip(": ")
            self.logger.logger.warning("⏹️ Pipeline cancelled, saving artifacts and logs.")
            interrupted = exc
            primary_error = exc
        except (Exception, KeyboardInterrupt, SystemExit) as exc:
            context.error = traceback.format_exc()
            self.logger.logger.exception("❌ Pipeline aborted by %s, saving artifacts and logs.", type(exc).__name__)
            interrupted = None if isinstance(exc, Exception) else exc
            primary_error = exc

        try:
            await self.terminate(context, error=context.error)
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
