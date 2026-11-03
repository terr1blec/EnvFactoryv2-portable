import asyncio
import json
from copy import copy, deepcopy
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, GenContextManager
from src.utils.decorator import ContextOverflowError, ModelOutputError, ModelOutputValidationError, provider_failure_kind, retry
from src.utils.diff import unified_text_diff
from src.utils.hashing import sha256_json, sha256_text
from src.gen.evidence import last_payload
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch, web_tools,
    write_code, edit_code, read_code,
)
from src.gen.env_gen.prompts import (
    CRITIQUE_PROMPT, EDIT_REVIEW_PROMPT, RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT, CODE_REVISE_PROMPT,
    AGENT_JUDGE_USER_PROMPT, AGENT_REJUDGE_USER_PROMPT, AGENT_JUDGE_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_agent_judge_instructions,
)
from src.gen.env_gen.checks import contract_drift, declared_writers, probe_judge_calls, public_contract, run_checks
from src.gen.env_gen.evolve import ACTIONS, MODES, PRODUCTION_ACTIONS, EnvEvolution
from src.gen.env_gen.library import commit, recover_pending_publication, settle_commit
from src.gen.env_gen.validation import out_of_scope
from src.gen.env_gen.state import (
    JudgeEvidenceError, Verdict,
    expected_checklist_ids, render_guidelines,
    validate_judge_output, verdict_artifact,
)
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import ToolValidationError, release_module, validate_env_file
from src.tools.world_author import validate_authoring_compatibility
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.provenance import run_id, utc_now
from src.utils.sketch import load_sketches_from_config
from src.utils.tool_result import is_tool_error
from src.utils.parser import json_error_context, to_JSON, strip_code_fences, truncate

load_dotenv()
set_tracing_disabled(True)

FREE_CHECK_BOUNCES = 2 # Pre-Judge check routes after each Judge verdict that do not count against max_iterations
CODE_NUDGE = (
    "You replied without changing the implementation, and text outside tool calls is discarded. "
    "Call `edit_code` (or `write_code`) now."
)
MIN_REPORT_CHARS = 8000 # Reports that specify every entity and tool ran 15k+ chars; a 5.7k one listed bare names
EVIDENCE_RETRIES = 2 # Judge re-prompts for omitted calls before the gap is charged to the code
CODE_RESTARTS = 2 # Fresh-session restarts per run for a revision stuck on rejected outputs
REASON_CHARS = 500


def _tool_outcome(result: str) -> str:
    """Classify completed behavior as success, not necessarily a positive domain status."""
    if result.startswith("Error calling "):
        return "error"
    if is_tool_error(result):
        return "rejected"
    return "success"


JUDGE_OVERFLOW_NOTE = (
    "\n\n# Evidence you gathered before your context ran out\nYour live audit filled the context, so it ends here. "
    "These are the tool calls you made and their results, in order. Write the complete <results> block from this "
    "evidence alone; do not call tools.\n{evidence}"
)
LEDGER_DIGEST_CHARS = 60000 # About 15k tokens next to the code and the audit prompt
PROMPT_CHARS = 300000 # Audit prompt plus digest that leaves room in a 131k-token context for system prompt and answer


def _ledger_digest(tool_ledger: List[Dict[str, Any]], budget: int = LEDGER_DIGEST_CHARS) -> str:
    """The Judge's calls as compact JSON lines, newest kept when the whole ledger does not fit."""
    lines = [
        json.dumps({"tool": entry["tool_name"], "arguments": entry["arguments"], "outcome": entry["outcome"],
                    "result": truncate(str(entry["result"]), 600)}, ensure_ascii=False, default=str)
        for entry in tool_ledger
    ]
    kept, size = [], 0
    for line in reversed(lines):
        if size + len(line) > budget:
            kept.append(f"... {len(lines) - len(kept)} earlier calls omitted")
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(reversed(kept))


class EnvGenState(Enum):
    Researching = "research"
    Drafting = "draft"
    Coding = "code"
    Judging = "judge"
    Terminated = "terminate"


class EnvGenMode(Enum):
    """
    Mode for environment construction.

    Real: Faithfully reproduce real-world APIs,
    Complex: Design complex APIs with rules, dependencies, and constraints.
    """
    Real = "real"
    Complex = "complex"


# Report section titles and the keyword that marks each one present
REPORT_SECTIONS = {
    EnvGenMode.Real: {
        "Direction": "direction", "Overview": "overview", "Entities": "entities", "Tools": "tools",
        "State & Rules": "rules", "Reference Data": "reference data", "Response Examples": "response examples",
    },
    EnvGenMode.Complex: {
        "Direction": "direction", "Overview": "overview", "Entities": "entities", "Tools": "tools",
        "Hidden Mechanics": "mechanics", "Reference Data": "reference data", "Response Examples": "response examples",
    },
}


@dataclass
class EnvGenConfig(GenConfig):
    agent_names = ("research", "draft", "code", "judge", "critique", "review")

    # Pipeline Configuration
    max_iterations: int = 20
    mode: EnvGenMode = EnvGenMode.Real

    # Draft Configuration
    max_tools: int = 30
    max_guidelines: int = 10

    # Judge Configuration
    max_interaction_steps: int = 100

    # File Management
    ecosystem_config_path: str = "configs/ecosystem_config.json"
    temp_folder: str = "envs/temp"
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    tool_folder: str = "envs/tools"
    judge_folder: str = "envs/judges"
    rejected_folder: str = "envs/rejected"

    # Extra Info
    environment_guidance: Optional[str] = None
    expected_name: Optional[str] = None # Ecosystem builds must not publish a different system

    # Evolution: revise shared envs from saved batches (run_gen calls it after each lifecycle)
    evolve: bool = False
    evolve_actions: List[str] = field(default_factory=lambda: list(PRODUCTION_ACTIONS))
    # publish edits the shared library; dry_run validates without publishing; critique_only stops at the decision.
    evolve_mode: str = "publish"
    max_evolve_actions: int = 3
    max_evolve_repairs: int = 1
    max_evidence_chars: int = 60000
    evolve_review: bool = True # A reviewer judges each validated edit before it publishes

    def __post_init__(self):
        super().__post_init__()
        if self.environment_guidance is not None and not isinstance(self.environment_guidance, str):
            raise ValueError("environment_guidance must be a string or None")
        # These agents need different default completion budgets, including in direct constructors.
        self.agent_settings = {
            **self.agent_settings,
            "code": {"max_tokens": 262144, **self.agent_settings.get("code", {})},
            "judge": {"max_tokens": 65536, **self.agent_settings.get("judge", {})},
        }
        if type(self.evolve) is not bool:
            raise ValueError("evolve must be a boolean")
        if not isinstance(self.evolve_actions, list) or not set(self.evolve_actions) <= set(ACTIONS):
            raise ValueError(f"evolve_actions must be a subset of {ACTIONS}")
        if self.evolve_mode not in MODES:
            raise ValueError(f"evolve_mode must be one of {MODES}")
        if type(self.max_evolve_actions) is not int or self.max_evolve_actions < 1:
            raise ValueError("max_evolve_actions must be a positive integer")
        if type(self.max_evolve_repairs) is not int or self.max_evolve_repairs < 0:
            raise ValueError("max_evolve_repairs must be a nonnegative integer")
        if type(self.evolve_review) is not bool:
            raise ValueError("evolve_review must be a boolean")
        if type(self.max_evidence_chars) is not int or self.max_evidence_chars < 2000:
            raise ValueError("At least 2000 evidence characters required")

        self.temp_folder = Path(self.temp_folder)
        self.ecosystem_config_path = Path(self.ecosystem_config_path)
        self.research_folder = Path(self.research_folder)
        self.sketch_folder = Path(self.sketch_folder)
        self.tool_folder = Path(self.tool_folder)
        self.judge_folder = Path(self.judge_folder)
        self.rejected_folder = Path(self.rejected_folder)
        # A library commit restores only files inside the library, so a folder outside it could never roll back
        library = self.tool_folder.resolve().parent
        for key in ("research_folder", "sketch_folder", "judge_folder"):
            if not getattr(self, key).resolve().is_relative_to(library):
                raise ValueError(f"{key} must be inside the shared environment library {library}")

        self.temp_folder.mkdir(parents=True, exist_ok=True)
        self.research_folder.mkdir(parents=True, exist_ok=True)
        self.sketch_folder.mkdir(parents=True, exist_ok=True)
        self.tool_folder.mkdir(parents=True, exist_ok=True)
        self.judge_folder.mkdir(parents=True, exist_ok=True)
        (self.tool_folder.parent / "evolution").mkdir(parents=True, exist_ok=True)
        self.environment_config_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.environment_config_path.exists():
            self.environment_config_path.write_text("{}", encoding="utf-8")

        self.mode = EnvGenMode(self.mode) if isinstance(self.mode, str) else self.mode


@dataclass
class CandidateRevision:
    """An audited in-memory revision; only evolve() may publish it to the library."""

    env_name: str
    source: bytes
    sketch: dict
    admission: dict


@dataclass
class EnvGenContext:
    """Context during environment generation."""
    config: EnvGenConfig
    id: str
    state: EnvGenState = EnvGenState.Researching

    # Research & Draft
    research_report: str = ""
    sketch: dict = field(default_factory=dict)
    env_name: str = ""
    guidelines: List[str] = field(default_factory=list)

    # Code
    code: str = ""
    code_prev: str = ""
    tool_calls: Dict[str, int] = field(default_factory=dict)
    check_findings: List[str] = field(default_factory=list)
    check_bounces: int = 0 # Pre-Judge check routes since the last verdict, free up to FREE_CHECK_BOUNCES
    code_restarts: int = 0 # Code-stage restarts on a fresh session after exhausted output retries
    iterations: int = 0
    strict_checks: bool = False # Revisions cannot be admitted when a required checker fails
    accepted_findings: List[str] = field(default_factory=list) # A revision's baseline findings do not block it
    frozen_contract: Optional[dict] = None # A revision's public interface, which every candidate keeps
    additive: bool = False # A revision may add tools to its frozen interface
    scope: Optional[set] = None # Existing definitions a revision may change; None allows any
    scope_exact: bool = False # Repairs name exact changed/added bindings, including class qualification
    baseline_code: str = "" # The source a revision started from
    revision_instruction: str = "" # Original revision goal and witness, retained through every correction

    # Judge
    judge_prompt: str = ""
    judge_round: int = 0
    default_state: dict = field(default_factory=dict)
    judge_attempts: List[Dict[str, Any]] = field(default_factory=list)
    verdict: Optional[Verdict] = None
    judge_incomplete: bool = False # The latest judge round was incomplete

    @property
    def code_path(self) -> Path:
        """Scratch file of this run's code; runs that share an env name must not share it."""
        return self.config.temp_folder / f"{self.env_name}.{self.id[:8]}_code.py"

    @property
    def draft_guidelines(self) -> Optional[str]:
        """Render guidelines with [G*], or None if there are none."""
        return render_guidelines(self.guidelines)


class EnvGen(EnvEvolution, Gen):
    revision_only = False # Instances from for_evolution() revise existing sources and publish only through evolve()
    def __init__(self, config: EnvGenConfig, *, revision_only: bool = False):
        self.revision_only = revision_only
        self.tool_manager = None if revision_only else ToolManager(check_determinism=False)
        super().__init__(config)

    @classmethod
    def for_evolution(cls, config: EnvGenConfig) -> "EnvGen":
        """Load only the critique, CodeAgent and edit reviewer; revise() creates its private runtime."""
        return cls(config, revision_only=True)

    def load_models(self):
        """Load models and settings through litellm interface."""
        if self.revision_only:
            self.critique_model = self._load_model(self.config.model_alias("critique"), replay_reasoning=False)
            if self.config.evolve_review:
                self.review_model = self._load_model(self.config.model_alias("review"), replay_reasoning=False)
        else:
            self.research_model = self._load_model(self.config.model_alias("research"))
            self.draft_model = self._load_model(self.config.model_alias("draft"), replay_reasoning=False)
        self.code_model = self._load_model(self.config.model_alias("code"), replay_reasoning=False)
        if not self.revision_only:
            self.judge_model = self._load_model(self.config.model_alias("judge"))

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        if not self.revision_only:
            self.research_agent = Agent(
                name="ResearchAgent",
                model=self.research_model,
                model_settings=self.agent_model_settings("research"),
                instructions=get_research_agent_instructions,
                tools=[*web_tools(search, batch_search, extract, get_sub_domains), read_sketch],
            )
            self.draft_agent = Agent(
                name="DraftAgent",
                model=self.draft_model,
                model_settings=self.agent_model_settings("draft"),
                instructions=get_draft_agent_instructions,
            )
        self.code_agent = Agent(
            name="CodeAgent",
            model=self.code_model,
            model_settings=self.agent_model_settings("code"),
            instructions=CODE_AGENT_PROMPT,
            tools=[write_code, edit_code, read_code],
        )
        if self.revision_only:
            self.critique_agent = Agent(
                name="CritiqueAgent", model=self.critique_model,
                model_settings=self.agent_model_settings("critique"), instructions=CRITIQUE_PROMPT,
            )
            if self.config.evolve_review:
                self.review_agent = Agent(
                    name="ReviewAgent", model=self.review_model,
                    model_settings=self.agent_model_settings("review"), instructions=EDIT_REVIEW_PROMPT,
                )
        if not self.revision_only:
            self.judge_agent = Agent(
                name="JudgeAgent",
                model=self.judge_model,
                model_settings=self.agent_model_settings("judge"),
                instructions=get_agent_judge_instructions,
            )

    def _rejudge_fields(self, context: EnvGenContext) -> Dict[str, str]:
        """Previous results and the revision diff for the rejudge prompt."""
        previous_results = list(context.verdict.items.values())
        return {
            "previous_results": (
                json.dumps(previous_results, ensure_ascii=False, indent=2)
                if previous_results
                else "None recorded."
            ),
            "revision_diff": unified_text_diff(context.code_prev, context.code) or "No textual change.",
        }

    async def _judge_one(
        self, context: EnvGenContext, *, state: dict, sub_id: str, expected_tools: List[str],
    ) -> Verdict:
        """Run one agent-as-judge pass over the default state."""
        agent = self.judge_agent
        client_id = f"{context.env_name}-{context.id}-judge"
        attempts = context.judge_attempts
        attempt_id = f"{sub_id}:a{len(attempts) + 1}"
        tool_ledger: List[Dict[str, Any]] = []
        trajectory: List[Dict[str, Any]] = []
        code_hash = sha256_text(context.code)
        default_state_hash = sha256_json(state, strict=True)
        current_state_hash: Optional[str] = None

        def record_attempt(accepted: bool, error: str) -> None:
            attempt = {
                "attempt_id": attempt_id,
                "accepted": accepted,
                "error": error,
                "code_hash": code_hash,
                "default_state_hash": default_state_hash,
            }
            if not accepted:
                attempt["trajectory"] = trajectory
                attempt["tool_ledger"] = tool_ledger
            attempts.append(attempt)

        def call_tool(tc) -> str:
            nonlocal current_state_hash
            # The world is built lazily from the canonical state on the first call.
            self.tool_manager.get_or_create_client(client_id, state)
            if current_state_hash is None:
                current_state_hash = sha256_json(
                    self.tool_manager.get_config(client_id), strict=True,
                )
            before_hash = current_state_hash
            result = self.tool_manager.call_tool(client_id, tc.name, tc.arguments)
            after = self.tool_manager.get_config(client_id)
            after_hash = sha256_json(after, strict=True)
            current_state_hash = after_hash
            tool_ledger.append({
                "tool_name": tc.name,
                "arguments": tc.arguments,
                "result": result,
                "outcome": _tool_outcome(result),
                "before_state_hash": before_hash,
                "after_state_hash": after_hash,
            })
            return result

        evidence_retries = 0

        def validate_output(output: Dict[str, Any], *, can_retry: bool = True) -> Verdict:
            nonlocal evidence_retries
            try:
                items, decision, feedback = validate_judge_output(
                    output,
                    expected_checklist_ids(len(context.guidelines)),
                    tool_ledger=tool_ledger,
                    expected_tool_names=expected_tools,
                    prior_passed_ids=(
                        {
                            item_id
                            for item_id, item in context.verdict.items.items()
                            if item["decision"] is True
                        }
                        if context.verdict
                        else None
                    ),
                    final=not can_retry,
                )
            except JudgeEvidenceError as exc:
                # Calls the Judge omitted are its own to make; only implementation defects reach the code
                if can_retry and evidence_retries < EVIDENCE_RETRIES and set(exc.failures) - exc.defects:
                    evidence_retries += 1
                    raise
                items = {item_id: dict(item) for item_id, item in exc.items.items()}
                for item_id, message in exc.failures.items():
                    items[item_id] = {
                        "id": item_id,
                        "decision": False,
                        "evidence": f"Controller tool-ledger check: {message}",
                        "feedback": (
                            f"Controller rejected {item_id}: {message} "
                            "Revise the implementation or its observable error contract "
                            "so the evidence requirement is satisfied."
                        ),
                    }
                decision = False
                feedback = "\n".join(
                    f"[{item['id']}] {item['feedback']}"
                    for item in items.values()
                    if item["decision"] is False
                )
            return Verdict(
                decision=decision,
                feedback=feedback,
                items=items,
                trajectory=trajectory,
                tool_ledger=tool_ledger,
                code_hash=code_hash,
                default_state_hash=default_state_hash,
            )

        # Prepare session and prompt
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            fields = dict(
                code=context.code,
                description=context.sketch.get("description", ""),
                domain=context.sketch.get("domain", ""),
                guidelines=context.draft_guidelines,
            )
            if context.verdict is None:
                prompt = AGENT_JUDGE_USER_PROMPT.format(**fields)
            else:
                prompt = AGENT_REJUDGE_USER_PROMPT.format(**fields, **self._rejudge_fields(context))
            prompt = self._with_guidance(prompt)
        trajectory.append({"role": "user", "content": prompt})

        # Run the tool agentic loop
        step = 0
        self.logger.reset_run(context.id, sub_id, agent)
        final_session, overflow, error = session, None, None
        native = getattr(getattr(self, "template", None), "native_tool_calls", False)
        tools = self.tool_manager.filter_tools([context.env_name]) if native else None
        try:
            try:
                while step < self.config.max_interaction_steps:
                    output = await self._run_agent(
                        agent, input=prompt, session=session, context=context, max_turns=self.config.max_sdk_turns,
                        tool_schemas=tools, call_tool=call_tool,
                    )
                    output_json = await self.log(
                        id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                    )
                    reasoning_content = output_json["reasoning_content"]
                    prompt, _ = self._handle_agent_output(
                        trajectory, output if native else output.final_output, reasoning_content, call_tool,
                    )
                    step += 1
                    if prompt is not None:
                        continue
                    try:
                        verdict = validate_output(output_json)
                    except ValueError as e:
                        prompt = (
                            f"Your audit is invalid: {e}. Please check or continue the judge and return a complete correct <results> block. Continue this audit in the current world."
                        )
                        trajectory.append({"role": "user", "content": prompt})
                        continue
                    record_attempt(True, "")
                    return verdict
            except ContextOverflowError as exc:
                overflow = exc
            for _ in range(2): # The final answer gets one correction, or one move to the ledger digest
                if overflow is not None and final_session is session:
                    # The audit outgrew the context: finish on a fresh session from the evidence it gathered
                    self.logger.logger.warning("⚠️  %s overflowed after %d steps (%s); finalizing from its tool ledger", sub_id, step, overflow)
                    final_session = self.context_manager.get_session(id=context.id, sub_id=f"{sub_id}:final")
                    audit = trajectory[0]["content"]
                    budget = min(LEDGER_DIGEST_CHARS, max(10000, PROMPT_CHARS - len(audit)))
                    prompt = audit + JUDGE_OVERFLOW_NOTE.format(evidence=_ledger_digest(tool_ledger, budget))
                try:
                    output_json = await self._finalize(
                        trajectory, agent, prompt,
                        session=final_session, context=context,
                        sub_id=sub_id, max_turns=self.config.max_sdk_turns, aggregate=True,
                    )
                    verdict = validate_output(output_json, can_retry=False)
                except ContextOverflowError as exc:
                    if final_session is not session:
                        error = exc
                        break
                    overflow = error = exc
                except ValueError as exc:
                    error = exc
                    prompt = f"Your audit is invalid: {exc}. Return the complete corrected <results> block; do not call tools."
                else:
                    record_attempt(True, "")
                    return verdict
            # Out of steps or context without a usable audit: that says nothing about the code
            record_attempt(False, f"incomplete audit: {error}")
            return Verdict(
                feedback=(
                    f"The Judge's audit was incomplete: it ran out of steps or context without a usable result ({error}). "
                    "No item is charged to the implementation; keep what works."
                ),
                trajectory=trajectory, tool_ledger=tool_ledger,
                code_hash=code_hash, default_state_hash=default_state_hash, incomplete=True,
            )
        except Exception as exc:
            record_attempt(False, repr(exc))
            raise
        finally:
            self.tool_manager.close_client(client_id)
            if final_session is not session:
                self.context_manager.close_session(id=context.id, sub_id=f"{sub_id}:final")
            self.logger.flush_run(context.id, sub_id)

    @retry("research_agent")
    async def research(self, context: EnvGenContext) -> EnvGenState:
        """Analyze current environments, research a direction, and produce a comprehensive report."""
        agent = self.research_agent

        def build_prompt() -> str:
            current_sketches = load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder)
            available_domains = ", ".join(AVAILABLE_DOMAINS)
            return RESEARCH_AGENT_USER_PROMPT.format(
                current_sketches=current_sketches,
                available_domains=available_domains,
                environment_guidance=context.config.environment_guidance or "None",
            )

        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context,
            tags=("research_report",), build_prompt=build_prompt,
        )
        # The last block is the report; an unclosed prose mention of the tag also parses, so check its body
        report = last_payload(output_json["research_report"])
        sections = REPORT_SECTIONS[context.config.mode]
        text = report.lower() if isinstance(report, str) else ""
        missing = [title for title, keyword in sections.items() if keyword not in text]
        assert len(text) >= MIN_REPORT_CHARS and not missing, (
            "Your output has no complete research report: write the full report, with its numbered sections ("
            + ", ".join(sections) + "), between <research_report> and </research_report>."
            + (f" Missing: {', '.join(missing)}." if text.strip() and missing else "")
            + (" It is too short: give every entity its fields and every tool its parameters, behavior, "
               "return value, and errors." if text.strip() and len(text) < MIN_REPORT_CHARS else "")
        )
        context.research_report = report
        return EnvGenState.Drafting

    @retry("draft_agent")
    async def draft(self, context: EnvGenContext) -> EnvGenState:
        """Generate a sketch from the research report."""
        research_report = context.research_report
        if not research_report:
            return EnvGenState.Researching

        agent = self.draft_agent
        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context, tags=("sketch",),
            build_prompt=lambda: self._with_guidance(
                DRAFT_AGENT_USER_PROMPT.format(research_report=research_report)
            ),
        )

        # Models occasionally wrap the otherwise valid sketch in a JSON string,
        # Markdown fence, or a short explanatory prefix. Normalize those
        # presentation-only variants before applying the structural contract.
        sketch_value = output_json["sketch"] = last_payload(output_json["sketch"])
        if isinstance(sketch_value, str):
            normalized = to_JSON(strip_code_fences(sketch_value))
            # A few providers serialize the object one extra time, producing
            # a JSON string whose contents are themselves JSON.
            if isinstance(normalized, str):
                normalized = to_JSON(strip_code_fences(normalized))
            if isinstance(normalized, dict):
                output_json["sketch"] = normalized

        # Validate the agent output; malformed JSON gets its location so a retry can fix it in place
        if isinstance(output_json["sketch"], str):
            text = strip_code_fences(output_json["sketch"]).strip()
            try:
                json.loads(text, strict=False)
            except json.JSONDecodeError as exc:
                raise AssertionError(
                    f"The <sketch> block must contain valid JSON: {exc.msg} at {json_error_context(text, exc)}. "
                    "Check brackets and braces there, and escape quotes and line breaks inside strings. "
                    "Reissue BOTH the <sketch> and <guidelines> blocks."
                ) from exc
        assert isinstance(output_json["sketch"], dict), "The <sketch> block must contain a JSON object."
        expected_name = getattr(self.config, "expected_name", None)
        if expected_name:
            assert output_json["sketch"].get("name") == expected_name, (
                f"This build must implement exactly {expected_name}; do not rename or replace another system."
            )
        context.sketch = output_json["sketch"]
        context.env_name = context.sketch["name"]

        tools = context.sketch.get("tools") or []
        assert isinstance(tools, list), "The sketch tools must be a JSON array."
        tool_names = [
            tool.get("name")
            for tool in tools
            if isinstance(tool, dict)
        ]
        assert len(tool_names) == len(tools) and all(
            isinstance(name, str) and name.strip()
            for name in tool_names
        ), "Every sketch tool must be an object with a non-empty string name."
        assert len(tool_names) == len(set(tool_names)), "Sketch tool names must be unique."
        assert len(tools) <= self.config.max_tools, (
            f"Too many tools ({len(tools)} > {self.config.max_tools}): remove at least {len(tools) - self.config.max_tools}. "
            "Keep the coherent core workflow and cut peripheral endpoints (admin variants, bulk mirrors of single-item tools, thin per-field getters). "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )

        unmarked = [
            f"{tool['name']} {sorted(body)}" for tool in tools for output in tool.get("outputs") or []
            if isinstance(output, dict) and str(output.get("label", "")).lower().startswith("refus")
            and isinstance(body := output.get("return"), dict) and not is_tool_error(json.dumps(body))
        ]
        assert not unmarked, (
            f"{len(unmarked)} refusal bodies read as successes to the host, e.g. {'; '.join(unmarked[:3])}. "
            "Keep the native fields and add a top-level `\"success\": false` (or an `error` key) to every refusal return. "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )

        guidelines = output_json.get("guidelines", [])
        assert isinstance(guidelines, list) and all(
            isinstance(g, str) and g.strip()
            for g in guidelines
        ), (
            "The guidelines must be a JSON array of non-empty strings."
        )
        assert len(guidelines) == len(set(guidelines)), "Guidelines must be unique."
        assert len(guidelines) <= self.config.max_guidelines, (
            f"Too many guidelines ({len(guidelines)} > {self.config.max_guidelines}). "
            "Merge behaviors shared by several tools into one family-level statement and keep only the highest-value rules. "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )
        context.guidelines = guidelines
        return EnvGenState.Coding

    def _with_guidance(self, prompt: str) -> str:
        """Keep the shared design boundary visible beyond the research summary."""
        guidance = getattr(self.config, "environment_guidance", None)
        return f"# Requested Scope and Ownership\n{guidance}\n\n{prompt}" if guidance else prompt

    @retry("code_agent")
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate or revise the environment code (schema + tool class) from the sketch."""
        agent = self.code_agent
        code_path = context.code_path

        def build_prompt() -> str:
            if getattr(context, "revision_instruction", ""):
                return self._code_revision_prompt(context, self._check_feedback(context.check_findings))
            return self._with_guidance(CODE_AGENT_USER_PROMPT.format(
                research_report=context.research_report,
                sketch=json.dumps(context.sketch, ensure_ascii=False, indent=2),
                design_guidelines=context.draft_guidelines,
            ))

        # Reset tool-call budget
        context.tool_calls = {}
        await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context, build_prompt=build_prompt,
        )

        # Prose without an edit gets one nudge on the same session, not a spent retry
        if not code_path.exists() or code_path.read_text(encoding="utf-8") == context.code:
            nudge = await self._run_agent(
                agent, input=CODE_NUDGE, session=self.context_manager.get_session(id=context.id, sub_id=agent.name),
                context=context, max_turns=self.config.max_sdk_turns,
            )
            await self.log(id=context.id, sub_id=agent.name, agent=agent, output=nudge)

        # Validate the code implementation
        assert code_path.exists(), (
            "You must call `write_code` with the complete implementation. A reply that spends its output "
            "budget on reasoning is cut off before the call completes: plan briefly, then write the code.")
        env_name = context.env_name
        # Retain the candidate in context before validation so bounded repair
        # receives the actual rejected source, not the previous revision.
        candidate_code = code_path.read_text(encoding="utf-8")
        # code_prev remains the last judged revision, not an invalid retry draft.
        # Rejudge's carried evidence must be compared against that exact revision.
        context.code = candidate_code
        # Scope is an AST check, so an out-of-scope edit bounces before it is imported or run
        if context.scope is not None:
            try:
                outside = out_of_scope(
                    context.baseline_code.encode("utf-8"), candidate_code.encode("utf-8"), context.scope,
                    exact=context.scope_exact,
                )
            except SyntaxError as exc:
                raise ModelOutputValidationError(str(exc)) from exc
            if outside:
                finding = (f"This revision may only {self._allowed_revision_scope(context)}; "
                           f"restore the original behavior of: {', '.join(outside[:8])}")
                repeated = context.check_findings == [finding]
                context.check_findings = [finding]
                if repeated:
                    raise RuntimeError(f"The revision kept its scope changes after a bounce: {finding}")
                self.logger.logger.info("🔧 %s changed definitions outside its revision scope", env_name)
                context.check_bounces += 1
                return self._route_code_revision(context, self._check_feedback([finding]), judged=False)
        try:
            checked = validate_env_file(
                env_name,
                str(code_path),
                max_tools=int(self.config.max_tools * 1.2),
            )
            # Only the check: register_server below loads its own copy
            release_module(getattr(checked, "module", None))
        except (ToolValidationError, SyntaxError) as exc:
            raise ModelOutputValidationError(str(exc)) from exc

        # Register every validated candidate (including an unchanged retry),
        # then exercise the real authoring consumer before allowing JudgeAgent
        # to spend a broad runtime audit.
        if not self.tool_manager.register_server(env_name, str(code_path)):
            raise RuntimeError(f"Could not register validated environment {env_name}")
        try:
            validate_authoring_compatibility(self.tool_manager, env_name)
        except (KeyboardInterrupt, asyncio.CancelledError):
            self.tool_manager.unregister_server(env_name)
            raise
        except Exception as exc:
            self.tool_manager.unregister_server(env_name)
            raise ModelOutputValidationError(
                f"Authoring compatibility validation failed for {env_name}: {exc}"
            ) from exc

        # Mechanical defects go back with exact feedback before a Judge audit is spent
        findings = await self._checks(
            run_checks, self.tool_manager, env_name, declared_writers(context.sketch),
            strict=context.strict_checks,
        )
        findings = [finding for finding in findings if finding not in context.accepted_findings]
        drift = [] if context.frozen_contract is None else contract_drift(
            context.frozen_contract, public_contract(self.tool_manager, env_name), additive=context.additive)
        findings += drift
        repeated, context.check_findings = findings == context.check_findings, findings
        if findings and not repeated:
            self.logger.logger.info("🔧 %s failed %d pre-Judge check(s)", env_name, len(findings))
            context.check_bounces += 1
            return self._route_code_revision(context, self._check_feedback(findings), judged=False)
        if drift: # Deterministic, so a Judge cannot clear it; validation would reject the candidate anyway
            raise RuntimeError(f"The revision kept its interface changes after a bounce: {drift[0]}")
        if context.frozen_contract is not None: # A revision is admitted by its caller's witness and replays
            if findings:
                raise RuntimeError(f"The revision repeats its check findings after a bounce: {findings[0]}")
            return EnvGenState.Terminated
        if findings: # The coder could not clear them; a false positive must not end the run without a Judge
            self.logger.logger.warning("⚠️  %s repeats its check findings; judging anyway", env_name)
        return EnvGenState.Judging

    async def _checks(self, check, *args, strict: bool = False) -> List[str]:
        """Run a deterministic check off the event loop; a failure of the check itself is not the code's."""
        try:
            return await asyncio.to_thread(check, *args)
        except Exception:
            if strict:
                raise
            self.logger.logger.exception("⚠️  %s failed; continuing without its findings", check.__name__)
            return []

    @staticmethod
    def _check_feedback(findings: List[str]) -> str:
        return "\n".join(f"[Check] {finding}" for finding in findings)

    @staticmethod
    def _allowed_revision_scope(context: EnvGenContext) -> str:
        if context.scope is None:
            return "make the changes the original revision instruction permits"
        if context.scope_exact:
            return "change or add these exact bindings: " + ", ".join(sorted(context.scope))
        return "add new definitions" + (
            " or change these existing bindings: " + ", ".join(sorted(context.scope)) if context.scope else "")

    def _code_revision_prompt(self, context: EnvGenContext, feedback: str) -> str:
        instruction = getattr(context, "revision_instruction", "")
        if instruction and feedback.strip() == instruction.strip(): # The contract below already carries it
            feedback = "Implement the original revision contract above."
        prompt = CODE_REVISE_PROMPT.format(
            code=context.code, design_guidelines=context.draft_guidelines, feedback=feedback,
        )
        if instruction:
            tools = "New public tools are allowed." if context.additive else "Do not add public tools."
            contract = (
                "# Original Revision Contract\n"
                "Keep this goal and its witness throughout every correction. Preservation of the frozen environment "
                "takes precedence over fresh-environment cleanup rules: do not migrate its existing models, schema, or clocks.\n"
                f"{instruction}\n\n"
                "# Host-Enforced Scope\n"
                f"You may only {self._allowed_revision_scope(context)}. "
                f"Existing tool parameters and the state schema stay fixed. {tools}\n"
            )
            if context.research_report:
                contract += (
                    "\n# Existing Environment Research\n"
                    "Use this saved report as supporting API and domain evidence. The original revision instruction, "
                    "host scope, frozen tool parameters and state schema remain binding.\n"
                    f"{context.research_report}\n"
                )
            diff = unified_text_diff(context.baseline_code, context.code, "frozen baseline", "current candidate")
            if diff:
                contract += (
                    "\n\n# Changes From the Frozen Baseline\n"
                    "The '-' lines are the original source. Use them to restore protected definitions; "
                    "keep only changes permitted by the original instruction and host scope.\n```diff\n"
                    f"{diff}\n```"
                )
            prompt = f"{contract}\n\n{prompt}"
        return self._with_guidance(prompt)

    def _route_code_revision(
        self,
        context: EnvGenContext,
        feedback: str,
        *,
        client_id: Optional[str] = None,
        judged: bool = True,
    ) -> EnvGenState:
        """Send an implementation defect back to CodeAgent."""
        if judged: # The rejudge diff is against the last judged revision
            context.code_prev = context.code
        if client_id is not None:
            self.tool_manager.close_client(client_id)
        self.context_manager.close_session(id=context.id, sub_id=self.code_agent.name)
        self.context_manager.set_prompt(
            id=context.id,
            sub_id=self.code_agent.name,
            new_prompt=self._code_revision_prompt(context, feedback),
        )
        return EnvGenState.Coding

    async def judge(self, context: EnvGenContext) -> EnvGenState:
        """Judge the code against a fresh canonical default world."""
        if not context.code:
            return EnvGenState.Coding

        # Build the judge system prompt
        env_name = context.env_name
        tools = self.tool_manager.filter_tools([env_name])
        context.judge_prompt = self.template.build_system(AGENT_JUDGE_PROMPT, tools)

        # Build the seed with default state
        client_id = f"{env_name}-{context.id}-judge"
        try:
            self.tool_manager.get_or_create_client(client_id, {})
            state = self.tool_manager.close_client(client_id)
            default_state = json.loads(json.dumps(state, ensure_ascii=False, allow_nan=False))
        except (TypeError, ValueError) as e:
            feedback = (
                "The default state TOOL_CLASS({}) is not strict JSON. "
                f"Please fix the schema/default-state error: {e}."
            )
            self.tool_manager.close_client(client_id)
            return self._route_code_revision(context, feedback, judged=False)
        context.judge_round += 1
        judge_sub_id = f"{self.judge_agent.name}:r{context.judge_round}"

        # Judge or Rejudge
        verdict = await self._judge_one(
            context,
            state=default_state,
            sub_id=judge_sub_id,
            expected_tools=[schema["function"]["name"] for schema in tools],
        )

        # Replay the Judge's calls with one argument made invalid, reaching branches the default world cannot
        verdict.check_findings = await self._checks(
            probe_judge_calls, self.tool_manager, env_name, default_state, verdict.tool_ledger,
            declared_writers(context.sketch),
            strict=context.strict_checks,
        )
        if verdict.check_findings:
            verdict.decision = False
            verdict.feedback = "\n".join(
                part for part in (verdict.feedback, self._check_feedback(verdict.check_findings)) if part
            )

        context.default_state = default_state
        context.judge_incomplete = verdict.incomplete
        if verdict.incomplete: # Not a verdict: the last real one stays the rejudge baseline
            self.context_manager.close_session(id=context.id, sub_id=judge_sub_id)
            self.logger.logger.warning("⚠️  %s judge round %d was incomplete", env_name, context.judge_round)
            if not verdict.check_findings:
                return EnvGenState.Judging
            return self._route_code_revision(context, verdict.feedback, client_id=client_id, judged=False)
        context.verdict = verdict
        context.check_bounces = 0 # Each verdict earns the Code stage its free check bounces again

        # Refresh the judge session every verdict; each judge round starts from the current code and default state.
        self.context_manager.close_session(id=context.id, sub_id=judge_sub_id)

        # Judge pass
        if verdict.decision:
            return EnvGenState.Terminated

        return self._route_code_revision(
            context,
            verdict.feedback,
            client_id=client_id,
        )

    async def revise(
        self, *, env_name: str, source: bytes, sketch: dict, feedback: str,
        staging_folder: Path, research_report: str = "",
        guidelines: Optional[List[str]] = None, accepted_findings: Optional[List[str]] = None,
        additive: bool = False, scope: Optional[set] = None, scope_exact: bool = False,
    ) -> CandidateRevision:
        """Revise existing source with the CodeAgent and deterministic checks, publishing nothing.

        Source, tool registrations, sessions and every EnvGen output path belong
        to an isolated worker. Stage logs still go to this generator's configured
        log folder. Admission is returned separately from source, including failed
        and incomplete audits; the caller decides whether to publish a candidate.
        """
        if not isinstance(env_name, str) or not env_name.isidentifier():
            raise ValueError("env_name must be a Python identifier.")
        if not isinstance(source, bytes):
            raise TypeError("source must contain UTF-8 bytes.")
        original_code = source.decode("utf-8")
        if not isinstance(sketch, dict) or sketch.get("name") != env_name:
            raise ValueError("The revision sketch must name the existing environment.")
        if not isinstance(feedback, str) or not feedback.strip():
            raise ValueError("A revision needs actionable feedback.")
        guidelines = [] if guidelines is None else list(guidelines)
        if not all(isinstance(item, str) and item.strip() for item in guidelines):
            raise ValueError("Revision guidelines must be non-empty strings.")

        # Reusing models and agents keeps transport/settings identical to EnvGen,
        # while a private worker prevents a revision from altering its caller.
        worker = copy(self)
        revision_id = uuid4().hex
        staging = Path(staging_folder) / f"revision-{revision_id}"
        worker.config = replace(
            self.config,
            temp_folder=staging / "temp", research_folder=staging / "research",
            sketch_folder=staging / "sketches", tool_folder=staging / "tools",
            judge_folder=staging / "judges", rejected_folder=staging / "rejected",
            environment_config_path=staging / "environment_config.json",
            expected_name=env_name,
        )
        worker.context_manager = GenContextManager()
        worker.tool_manager = ToolManager(check_determinism=False, builtin_config_path="")
        context = EnvGenContext(
            config=worker.config, id=revision_id, env_name=env_name,
            research_report=research_report, sketch=deepcopy(sketch),
            guidelines=guidelines, code=original_code, code_prev=original_code,
            strict_checks=True, accepted_findings=list(accepted_findings or []), additive=additive,
            scope=None if scope is None else set(scope), scope_exact=scope_exact, baseline_code=original_code,
            revision_instruction=feedback,
            state=EnvGenState.Coding,
        )
        error = None
        try:
            context.code_path.write_bytes(source)
            if not worker.tool_manager.register_server(env_name, str(context.code_path)):
                raise RuntimeError(f"Could not load the source being revised: {env_name}")
            context.frozen_contract = public_contract(worker.tool_manager, env_name)
            worker.tool_manager.unregister_server(env_name)
            worker._route_code_revision(context, feedback, judged=False)
            await worker._drive(context)
        except Exception as exc:
            error = exc
            worker.logger.logger.exception("Environment revision was not admitted")
        finally:
            # This path deliberately never invokes terminate(), which publishes
            # successful runs and writes rejected runs to envs/rejected.
            try:
                worker.tool_manager.unregister_server(env_name)
            finally:
                try:
                    context.code_path.unlink(missing_ok=True)
                    await worker.dump_log(context.id, env_name, "revision")
                finally:
                    worker.context_manager.close_session(context.id)

        passed = error is None and context.state == EnvGenState.Terminated
        changed = context.code.encode("utf-8") != source
        admitted = passed and changed
        outcome = "admitted" if admitted else "unchanged" if passed else "aborted" if error else "max_iterations"
        reason = (
            f"{type(error).__name__}: {error}" if error else
            "The candidate did not change the implementation." if passed and not changed else
            "" if admitted else f"ended in state={context.state.value}"
        )
        admission = {
            "env_name": env_name, "admitted": admitted, "registered": False,
            "outcome": outcome, "reason": reason[:REASON_CHARS], "iterations": context.iterations,
            "code_sha256": sha256_text(context.code), "finished_at": utc_now(),
            "check_findings": context.check_findings,
        }
        return CandidateRevision(env_name, context.code.encode("utf-8"), context.sketch, admission)

    async def terminate(
        self, context: EnvGenContext, success: bool = False, outcome: str = "", reason: str = "",
    ) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.env_name or context.id
        run = run_id()
        stem = f"{env_name}.{run}.{context.id[:8]}" # One process builds several envs; the id also names its log
        outcome = outcome or ("admitted" if success else "aborted")
        finished_at = utc_now()

        # 1. Collect artifacts. Only an admitted env publishes; a rejected run keeps its evidence apart
        if success:
            report_path = self.config.research_folder / f"{env_name}.md"
            sketch_path = self.config.sketch_folder / f"{env_name}.json"
            tool_path = self.config.tool_folder / f"{env_name}.py"
            judge_path = self.config.judge_folder / f"{env_name}.json"
        else:
            self.config.rejected_folder.mkdir(parents=True, exist_ok=True)
            report_path = self.config.rejected_folder / f"{stem}.md"
            sketch_path = self.config.rejected_folder / f"{stem}.json"
            tool_path = self.config.rejected_folder / f"{stem}.py"
            judge_path = self.config.rejected_folder / f"{stem}.judge.json"

        files = {}
        if context.research_report and context.env_name:
            files[report_path] = context.research_report.encode("utf-8")
        elif context.research_report:
            # Pipeline died before Draft named the env; a report keyed by context.id can never be matched back
            self.logger.logger.warning(
                "⏭️  Dropping research report for run %s: pipeline ended before an env name was assigned",
                context.id,
            )
        if context.sketch:
            files[sketch_path] = json.dumps(context.sketch, ensure_ascii=False, indent=2).encode("utf-8")
        code_sha256 = sha256_text(context.code) if context.code else ""
        if context.code:
            files[tool_path] = context.code.encode("utf-8")
        if context.env_name:
            payload = {
                "env_name": env_name,
                "registered": success,
                "run_id": run,
                "outcome": outcome,
                "reason": reason,
                "iterations": context.iterations,
                "judge_rounds": context.judge_round,
                "incomplete": context.judge_incomplete,
                "code_sha256": code_sha256,
                "finished_at": finished_at,
                "guidelines": context.guidelines,
                "scenarios": [
                    {
                        "schema": context.default_state,
                        **verdict_artifact(context.verdict),
                        "attempts": context.judge_attempts,
                    }
                ],
            }
            files[judge_path] = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")

        try:
            # 2. An admission commits its files and registry entry together, under the same lock as evolution
            if success:
                entry = {"mode": self.config.mode.value, "version": "v3", "path": tool_path.as_posix(),
                         "code_sha256": code_sha256, "run_id": run, "admitted_at": finished_at}
                refusal = await settle_commit(
                    commit, self.config.tool_folder, self.config.environment_config_path, files,
                    lambda registry: {**registry, env_name: entry},
                    guard=lambda registry: f"Requested environment {env_name} is already registered or its implementation exists"
                    if self.config.expected_name and (
                        any(name.casefold() == env_name.casefold() for name in registry)
                        or tool_path.exists()
                    ) else "")
                if refusal:
                    raise ValueError(refusal)
                self.logger.logger.info("📒 Registered %s in %s", env_name, self.config.environment_config_path)
            else:
                for path, value in files.items():
                    path.write_bytes(value)
                self.logger.logger.info("🗂️  Rejected artifacts saved under %s", self.config.rejected_folder)
            # 3. Clean up temp files; a failed commit keeps the scratch code as its only copy
            context.code_path.unlink(missing_ok=True)
        finally:
            self.tool_manager.unregister_server(env_name)
            # 4. Dump log
            await self.dump_log(context.id, env_name)
            # 5. Close sessions
            self.context_manager.close_session(context.id)

    async def _enter(self, stage, context: EnvGenContext, sub_id: str) -> EnvGenState:
        """Run a stage; a provider failure restarts it once on a fresh session from the saved context.

        A Code stage stuck on rejected outputs restarts the same way: a revision from its last valid code,
        a first implementation by revising its last candidate against the error that rejected it.
        """
        manager = self.context_manager
        pending = list(manager.prompts.get(manager._key(context.id, sub_id), []))
        base_code = context.code
        coding = sub_id == self.code_agent.name
        try:
            return await stage(context)
        except Exception as exc:
            transient = provider_failure_kind(exc) in ("provider", "rate_limit")
            stuck = coding and bool(context.code) and not transient and isinstance(exc, ModelOutputError) and context.code_restarts < CODE_RESTARTS
            if not (transient or stuck):
                raise
            if stuck:
                context.code_restarts += 1
            self.logger.logger.warning("🔌 %s failed with %r; restarting it once on a fresh session", sub_id, exc)
            manager.close_session(context.id, sub_id)
            if pending:
                manager.set_prompt(context.id, sub_id, pending[-1])
            if coding and base_code: # A rejected candidate must not become the base of a revision
                context.code_path.write_text(base_code, encoding="utf-8")
                context.code = base_code
                if stuck and getattr(context, "revision_instruction", ""): # Keep the base revision's open findings with the new error
                    self._route_code_revision(context, "\n".join(filter(None, [
                        self._check_feedback(context.check_findings), str(exc.__cause__ or exc)])), judged=False)
            elif stuck and context.code:
                self._route_code_revision(context, str(exc.__cause__ or exc), judged=False)
            return await stage(context)

    async def _drive(self, context: EnvGenContext) -> None:
        """Run bounded stages, including a final audit of the last written revision."""
        while context.iterations < context.config.max_iterations:
            state = context.state
            self.logger.logger.info(
                "🔄 Iter: %d | State: %s | Mode: %s",
                context.iterations, state.value, context.config.mode.name,
            )
            if state == EnvGenState.Researching:
                context.state = await self._enter(self.research, context, self.research_agent.name)
            elif state == EnvGenState.Drafting:
                context.state = await self._enter(self.draft, context, self.draft_agent.name)
            elif state == EnvGenState.Coding:
                bounces = context.check_bounces
                context.state = await self._enter(self.code, context, self.code_agent.name)
                # Pre-Judge check feedback gets the same free repair routes in both entry points.
                if context.check_bounces > bounces and context.check_bounces <= FREE_CHECK_BOUNCES:
                    continue
            elif state == EnvGenState.Judging:
                context.state = await self._enter(
                    self.judge, context, f"{self.judge_agent.name}:r{context.judge_round + 1}",
                )
            elif state == EnvGenState.Terminated:
                return
            context.iterations += 1
        if context.state == EnvGenState.Judging:
            self.logger.logger.info("⚖️  Budget spent with an unjudged revision; running one last Judge round")
            context.state = await self._enter(
                self.judge, context, f"{self.judge_agent.name}:r{context.judge_round + 1}",
            )

    async def gen(self) -> Optional[str]:
        if self.revision_only:
            raise RuntimeError("A revision-only EnvGen supports revise(), not gen().")
        context = EnvGenContext(config=self.config, id=uuid4().hex)
        error = None
        exhausted = False
        try:
            await self._drive(context)
            exhausted = context.state != EnvGenState.Terminated
            if exhausted:
                self.logger.logger.error(
                    "❌ EnvGen exhausted max_iterations=%d in state=%s; environment was not admitted",
                    context.config.max_iterations, context.state.value,
                )
        except Exception as exc:
            error = exc
            self.logger.logger.exception("❌ Pipeline aborted, saving generated artifacts and logs")
        finally:
            success = context.state == EnvGenState.Terminated
            outcome = "admitted" if success else "max_iterations" if exhausted else "aborted" # Cancelled runs abort too
            if error:
                reason = f"{type(error).__name__}: {error}"
            elif exhausted:
                reason = f"ended in state={context.state.value}" + (f"; last verdict: {context.verdict.feedback}" if context.verdict else "")
            else:
                reason = ""
            reason = reason[:REASON_CHARS]
            await self.terminate(context, success=success, outcome=outcome, reason=reason)
        return (context.env_name or context.id) if success else None
