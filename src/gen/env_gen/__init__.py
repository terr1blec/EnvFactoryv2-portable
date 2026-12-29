import ast
import asyncio
import json
import re
import sys
from copy import copy, deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, RunContextWrapper, set_tracing_disabled

from src.gen import Gen, GenConfig, GenContextManager, cleanup_log_and_session
from src.gen.artifacts import operation_folder
from src.utils.decorator import ContextOverflowError, ModelOutputError, ModelOutputValidationError, provider_failure_kind, retry
from src.utils.diff import unified_text_diff
from src.utils.hashing import sha256_json, sha256_text
from src.gen.evidence import admitted_handoff_payloads, last_payload, scan_handoff_receipts, wire_records, wire_type_conflict, wire_values_equal
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch, web_enabled, web_tools,
    write_code, edit_code, read_code, run_member_case, save_draft_items,
)
from src.gen.env_gen.prompts import (
    CRITIQUE_PROMPT, EDIT_REVIEW_PROMPT, RESEARCH_AGENT_USER_PROMPT, OFFLINE_RESEARCH_NOTE,
    DRAFT_AGENT_USER_PROMPT, DRAFT_REVISE_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT, CODE_REVISE_PROMPT,
    AGENT_JUDGE_USER_PROMPT, AGENT_REJUDGE_USER_PROMPT, AGENT_JUDGE_PROMPT,
)
from src.gen.env_gen.profiles import profile_metadata, render_profile_prompt, simulated_auth
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_agent_judge_instructions,
)
from src.gen.env_gen.checks import (
    ADVANCE_TIME_SCHEMA, STATE_ROUND_TRIP_PREFIX, contract_drift, declared_effects, default_world_coverage,
    probe_judge_calls, public_contract, run_checks, advance_clock, check_producer_output, check_receiver_examples,
)
from src.gen.env_gen.evidence import research_excerpt
from src.gen.env_gen.history import HistoryEvent, history_payload, publication_copy, publish_path, record, source_hashes
from src.gen.env_gen.evolve import ACTIONS, MODES, PRODUCTION_ACTIONS, EnvEvolution
from src.gen.env_gen.library import atomic_bytes, commit, json_bytes, recover_pending_publication, settle_commit
from src.gen.env_gen.validation import out_of_scope, reusable_tool_names
from src.gen.env_gen.state import (
    ADVANCE_TIME, JudgeEvidenceError, Verdict,
    expected_checklist_ids, render_guidelines,
    validate_check_waivers, validate_judge_output, verdict_artifact,
)
from src.gen.query_gen.execute import BUDGET_HINT_ROUNDS, shown_tool_result
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME, ToolManager
from src.tools.tool_parser import ToolCall
from src.tools.tool_validation import ToolValidationError, release_module, validate_env_file
from src.tools.world_author import validate_authoring_compatibility
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.provenance import run_id, utc_now
from src.utils.sketch import load_sketches_from_config
from src.utils.tool_result import is_tool_crash, is_tool_error
from src.utils.parser import json_error_context, json_object, parse_iso_time, to_JSON, strip_code_fences, truncate

load_dotenv()
set_tracing_disabled(True)

FREE_CHECK_BOUNCES = 2 # Pre-Judge check routes after each Judge verdict that do not count against max_iterations
CODE_NUDGE = (
    "You replied without changing the implementation, and text outside tool calls is discarded. "
    "Call `edit_code` (or `write_code`) now."
)
EVIDENCE_RETRIES = 2 # Corrections for missing live evidence before routing or incomplete-audit finalization
CODE_RESTARTS = 2 # Fresh-session restarts per run for a revision stuck on rejected outputs
REASON_CHARS = 500
CRASH_GRACE_ROUNDS = 3 # Judge rounds left after a tool crashes inside its code: report the blocker, not wider coverage
CRASH_NOTE = (
    "[Controller: a tool call crashed inside the implementation. That is a blocker the next revision must fix. "
    "Use at most {left} more tool rounds for checks that do not depend on it, then return the complete "
    "<results> block with the blocker in the affected items.]"
)
JUDGE_RESULT_CHARS = 4000 # A tool result the Judge sees; every later step re-sends it, and its ledger keeps the whole
TOOL_DOCS_NOTE = "Public documentation: see this tool's schema."


def _judge_contract(context) -> str:
    """Business expectations from the sketch and relevant research, separate from the candidate code."""
    sketch = context.sketch
    # Entity fields and examples also carry business promises. A second, smaller
    # schema silently drops those promises and lets the candidate redefine them.
    report = getattr(context, "research_report", "") or ""
    names = [t.get("name", "") for t in sketch.get("tools", []) if isinstance(t, dict)]
    excerpt = research_excerpt(report, names, 6000) if report else ""
    provenance = ("Offline/model-knowledge research; no fresh web verification."
                  if getattr(context, "offline_research", False) else
                  "Saved ResearchAgent output; source retrieval is not certified by this report.")
    return ("Settled Draft contract (candidate schemas and docstrings cannot override it):\n"
            + json.dumps(sketch, ensure_ascii=False)
            + "\n\nSaved supporting research excerpt. " + provenance + "\n"
            + (excerpt or "No research report is available; do not invent external requirements."))


def _published_sketch(sketch: dict, schemas: List[dict]) -> dict:
    """Publish callable names/parameters without rewriting Draft business rules."""
    published = deepcopy(sketch)
    drafted = {tool["name"]: tool for tool in sketch.get("tools", [])}
    prefix = sketch["name"].lower() + "_"
    tools = []
    for schema in schemas:
        function = schema["function"]
        name = function["name"].removeprefix(prefix)
        # 旧草稿可能保存完整的调用名，发布时同样保留它的业务行为和返回示例。
        tool = deepcopy(drafted.get(name) or drafted.get(function["name"]) or
                        {"goal": function.get("description", "").split("\n", 1)[0]})
        tool["name"] = name
        parameters = function.get("parameters", {})
        tool["parameters"] = [
            {**prop, "name": key, "required": key in parameters.get("required", [])}
            for key, prop in parameters.get("properties", {}).items()
        ]
        tools.append(tool)
    published["tools"] = tools
    return published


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


def _without_tool_docstrings(code: str) -> str:
    """The Judge reads each tool's docstring in its schema; the source copy would send it again every step."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    lines = code.split("\n") # The parser's line numbers count only newlines
    spans = [
        (node.body[0].lineno, node.body[0].end_lineno, node.body[0].col_offset)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None
        and any(getattr(d, "id", getattr(d, "attr", None)) == "tool" for d in node.decorator_list)
        and node.body[0].lineno > node.lineno # A docstring on the def line stays
        # AST columns are UTF-8 byte offsets. Keep a line with a following statement intact.
        and not lines[node.body[0].end_lineno - 1].encode("utf-8")[node.body[0].end_col_offset:].strip()
    ]
    for start, end, indent in sorted(spans, reverse=True):
        lines[start - 1:end] = [" " * indent + f'"""{TOOL_DOCS_NOTE}"""']
    return "\n".join(lines)


def _ledger_digest(tool_ledger: List[Dict[str, Any]], budget: int = LEDGER_DIGEST_CHARS) -> str:
    """Complete call evidence for a fresh finalizer; an excerpt cannot certify the whole audit."""
    lines, size = [], 0
    for entry in tool_ledger:
        line = json.dumps({"tool": entry["tool_name"], "arguments": entry["arguments"],
                           "outcome": entry["outcome"], "result": entry["result"],
                           **{key: entry[key] for key in ("before_state_hash", "after_state_hash", "current_time",
                                                         "duplicate_probe") if key in entry}},
                          ensure_ascii=False, default=str)
        size += len(line) + bool(lines)
        if size > budget:
            raise ValueError("The complete Judge tool ledger does not fit the finalization budget; "
                             "omitted calls or truncated results cannot support admission.")
        lines.append(line)
    return "\n".join(lines)


class EnvGenState(Enum):
    Researching = "research"
    Drafting = "draft"
    Coding = "code"
    Judging = "judge"
    Terminated = "terminate"


class ContractConflictError(RuntimeError):
    """A material contract conflict that output retries or Code edits cannot settle."""


def _check_contract_conflict(output: dict, *, final_output: Optional[str] = None) -> None:
    if output and "contract_conflict" in output:
        if final_output is not None and not re.fullmatch(
            r"<contract_conflict>.*?</contract_conflict>",
            strip_code_fences(final_output).strip(), re.DOTALL,
        ):
            return # The direct Code nudge bypasses _run_stage's alternate-tag filtering.
        conflict = last_payload(output["contract_conflict"])
        assert isinstance(conflict, str) and conflict.strip() not in {"", "...", "…"}, (
            "The <contract_conflict> block must explain the conflicting requirements and evidence."
        )
        raise ContractConflictError(conflict.strip())


class EnvGenMode(Enum):
    """
    Mode for environment construction.

    Real: Faithfully reproduce real-world APIs,
    Complex: Design complex APIs with rules, dependencies, and constraints.
    """
    Real = "real"
    Complex = "complex"


# Keep the report handoff compatible across modes; length is not a completeness signal.
REPORT_SECTIONS = {
    EnvGenMode.Real: ("Direction", "Overview", "Entities", "Tools", "State & Rules",
                      "Reference Data", "Response Examples"),
    EnvGenMode.Complex: ("Direction", "Overview", "Entities", "Tools", "Hidden Mechanics",
                         "Reference Data", "Response Examples"),
}


def _missing_research_sections(report: str, titles) -> List[str]:
    """Check section bodies, not prose length or the quality of their business claims."""
    report = unescape(report) # Existing reports sometimes render State &amp; Rules.
    # Accept numbered/bold report headings and Markdown headings, including inline bodies.
    names = "|".join(re.escape(title) for title in dict.fromkeys(
        title for sections in REPORT_SECTIONS.values() for title in sections
    ))
    names += "|State and Rules" # Equivalent heading used by existing reports.
    headings = list(re.finditer(
        rf"^[ \t]*(?:\#{{1,6}}[ \t]+(?:\d+[.)][ \t]+)?|\d+[.)][ \t]+|(?=\*\*))"
        rf"(?:\*\*(?:\d+[.)][ \t]+)?)?(?P<title>{names})\.?(?:\*\*)?(?=[ \t\r\n:—–-]|$)"
        rf"[ \t]*(?::|[—–-])?[ \t]*(?P<body>[^\n]*)",
        report, re.MULTILINE | re.IGNORECASE,
    ))
    present = set()
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(report)
        body = heading["body"] + "\n" + report[heading.end():end]
        body = re.sub(r"</?research_report>|```[^\n]*", "", body).strip(" \t\r\n#*:-")
        if body:
            title = heading["title"].lower()
            present.add("state & rules" if title == "state and rules" else title)
    return [title for title in titles if title.lower() not in present]


@dataclass
class EnvGenConfig(GenConfig):
    agent_names = ("research", "draft", "code", "judge", "grade", "critique", "review")

    # Pipeline Configuration
    max_iterations: int = 20 # Code and Judge stages; research and draft have their own output retries
    mode: EnvGenMode = EnvGenMode.Real
    generation_profile: str | None = None # Explicit opt-in: simulated_auth permits offline synthetic auth

    # Draft Configuration: ceilings on the designed surface, not targets
    max_tools: int = 30
    max_guidelines: int = 8
    max_entities: int = 10

    # Judge Configuration
    max_judge_rounds: int = 4 # Started audits per attempt, including incomplete/provider-failed audits
    max_interaction_steps: int = 80

    # File Management
    log_folder: str | None = None
    report_folder: str | None = None
    ecosystem_config_path: str = "configs/ecosystem_config.json"
    temp_folder: str = "envs_verified/temp"
    research_folder: str = "envs_verified/research"
    sketch_folder: str = "envs_verified/sketches"
    tool_folder: str = "envs_verified/tools"
    judge_folder: str = "envs_verified/judges"
    rejected_folder: str = "envs_verified/rejected"

    # Extra Info
    environment_guidance: Optional[str] = None
    research_guidance: Optional[str] = None # Source targets and questions for Research only
    expected_name: Optional[str] = None # Ecosystem builds must not publish a different system
    expected_initial_time: Optional[str] = None # Ecosystem members start at one shared instant
    handoff_contracts: tuple = () # Shared contracts needing current-audit producer/recipient evidence
    public_operations: dict = field(default_factory=dict) # 本成员须向其他调用者提供的操作和返回路径。
    member_case_limit: int = 2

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
        simulated_auth(self) # Reject unknown profiles before creating directories or loading agents.
        if self.log_folder is None:
            self.log_folder = Path(self.tool_folder).parent / "logs" / "environments"
        self.report_folder = Path(self.report_folder) if self.report_folder is not None else Path(self.tool_folder).parent / "reports"
        super().__post_init__()
        for key in ("environment_guidance", "research_guidance"):
            if getattr(self, key) is not None and not isinstance(getattr(self, key), str):
                raise ValueError(f"{key} must be a string or None")
        if self.expected_initial_time is not None:
            parsed = parse_iso_time(self.expected_initial_time, require_timezone=True) if isinstance(self.expected_initial_time, str) else None
            if parsed is None:
                raise ValueError("expected_initial_time must be a timezone-aware ISO 8601 timestamp")
            self.expected_initial_time = parsed
        if (not isinstance(self.handoff_contracts, (list, tuple))
                or any(not isinstance(contract, dict) for contract in self.handoff_contracts)):
            raise ValueError("handoff_contracts must be a list of shared contract objects")
        self.handoff_contracts = tuple(self.handoff_contracts)
        if type(self.member_case_limit) is not int or not 0 <= self.member_case_limit <= 2:
            raise ValueError("member_case_limit must be 0, 1 or 2")
        # These agents need different default completion budgets, including in direct constructors.
        self.agent_settings = {
            **self.agent_settings,
            "code": {"max_tokens": 262144, **self.agent_settings.get("code", {})},
            "judge": {"effort": "low", "max_tokens": 16384, **self.agent_settings.get("judge", {})},
            "grade": {"max_tokens": 65536, **self.agent_settings.get("grade", {})},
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
        for key in ("max_tools", "max_guidelines", "max_entities", "max_iterations", "max_judge_rounds", "max_interaction_steps"):
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise ValueError(f"{key} must be a positive integer")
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
        for key in ("research_folder", "sketch_folder", "judge_folder", "report_folder"):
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
    """A private checked revision; its caller validates witnesses and publishes."""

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
    offline_research: bool = False # The gateway refused web content; research from the model's own knowledge
    sketch: dict = field(default_factory=dict)
    draft_parts: Optional[dict] = None  # Complete named definitions saved during the initial Draft
    saved_draft: Optional[dict] = None  # Previously validated packet, consumed once by the ordinary Draft checks
    resumed_draft_from: str = ""
    prepared_source: Optional[str] = None  # A scoped correction of a rejected source; still needs full Code checks and Judge
    correction_from: str = ""
    env_name: str = ""
    guidelines: List[str] = field(default_factory=list)
    draft_feedback: str = "" # A Judge-identified contract defect reuses Draft, without repeating Research
    draft_revisions: List[Dict[str, Any]] = field(default_factory=list)

    # Code
    code: str = ""
    code_prev: str = ""
    tool_calls: Dict[str, int] = field(default_factory=dict)
    member_cases_used: int = 0
    check_findings: List[str] = field(default_factory=list)
    check_resolutions: Dict[str, Dict[str, str]] = field(default_factory=dict)
    check_replay_ledgers: List[List[Dict[str, Any]]] = field(default_factory=list)
    check_bounces: int = 0 # Pre-Judge check routes since the last verdict, free up to FREE_CHECK_BOUNCES
    code_restarts: int = 0 # Code-stage restarts on a fresh session after exhausted output retries
    iterations: int = 0
    accepted_findings: List[str] = field(default_factory=list) # A revision's baseline findings do not block it
    frozen_contract: Optional[dict] = None # A revision's public interface, which every candidate keeps
    schema_delta: tuple = () # Exact baseline-bound exceptions supplied by ecosystem repair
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
    history: List[HistoryEvent] = field(default_factory=list)

    @property
    def code_path(self) -> Path:
        """Scratch file of this run's code; runs that share an env name must not share it."""
        return self.config.temp_folder / f"{self.env_name}.{self.id[:8]}_code.py"

    @property
    def draft_guidelines(self) -> Optional[str]:
        """Render guidelines with [G*], or None if there are none."""
        return render_guidelines(self.guidelines)


class EnvGen(EnvEvolution, Gen):
    revision_only = False # Instances from for_evolution() support private revisions for both evolution and repair.
    def __init__(self, config: EnvGenConfig, *, revision_only: bool = False):
        self.revision_only = revision_only
        self.tool_manager = None if revision_only else ToolManager(check_determinism=False)
        super().__init__(config)

    @classmethod
    def for_evolution(cls, config: EnvGenConfig) -> "EnvGen":
        """Load only the critique, CodeAgent and edit reviewer; revise() creates its private runtime."""
        return cls(config, revision_only=True)

    async def grade(self, *, name):
        """Assess an existing environment against fixed LLM rubrics."""
        from .grade import grade
        return await grade(self, name)

    async def repair(self, *, name, dry_run=False):
        """Repair every failed rubric through the evolver's witnessed revision path."""
        from .grade import repair
        return await repair(self, name, dry_run=dry_run)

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
                tools=([read_sketch] if simulated_auth(self.config) else
                       [*web_tools(search, batch_search, extract, get_sub_domains), read_sketch]),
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
            instructions=render_profile_prompt(CODE_AGENT_PROMPT, self.config, "code"),
            tools=[write_code, edit_code, read_code] + (
                [run_member_case] if not self.revision_only and self.config.member_case_limit else []),
        )
        if self.revision_only:
            self.critique_agent = Agent(
                name="CritiqueAgent", model=self.critique_model,
                model_settings=self.agent_model_settings("critique"),
                instructions=render_profile_prompt(CRITIQUE_PROMPT, self.config, "maintenance"),
            )
            if self.config.evolve_review:
                self.review_agent = Agent(
                    name="ReviewAgent", model=self.review_model,
                    model_settings=self.agent_model_settings("review"),
                    instructions=render_profile_prompt(EDIT_REVIEW_PROMPT, self.config, "maintenance"),
                )
        if not self.revision_only:
            self.judge_agent = Agent(
                name="JudgeAgent",
                model=self.judge_model,
                model_settings=self.agent_model_settings("judge"),
                instructions=get_agent_judge_instructions,
            )

    def _replay_prior_judge(self, env_name: str, state: dict, prior_ledger: list, excluded: set) -> tuple[set, str]:
        """Replay previous judge calls on the new code in an isolated client to avoid redundant rejudge turns."""
        if not hasattr(self.tool_manager, "get_or_create_client") or not hasattr(self.tool_manager, "call_tool"):
            return set(), ""
        replay_client = f"{env_name}-rejudge-replay"
        replayed_ok, changed = set(), []
        total, succeeded = 0, 0
        try:
            self.tool_manager.close_client(replay_client)
            self.tool_manager.get_or_create_client(replay_client, deepcopy(state))
            for entry in prior_ledger:
                if not isinstance(entry, dict) or entry.get("duplicate_probe"):
                    continue
                tool = entry.get("tool_name")
                if not isinstance(tool, str) or not tool:
                    continue
                total += 1
                args = deepcopy(entry.get("arguments"))
                if tool == ADVANCE_TIME:
                    result = advance_clock(self.tool_manager, replay_client, env_name, json_object(args))
                else:
                    result = self.tool_manager.call_tool(replay_client, tool, args)
                new_outcome = _tool_outcome(result)
                if new_outcome == "success":
                    succeeded += 1
                    if tool != ADVANCE_TIME and tool not in excluded:
                        replayed_ok.add(tool)
                if new_outcome != entry.get("outcome"):
                    changed.append(f"{tool}: {entry.get('outcome')} -> {new_outcome} ({str(result)[:120]})")
        except Exception:
            return set(), ""
        finally:
            try:
                self.tool_manager.close_client(replay_client)
            except Exception:
                pass
        if not total:
            return set(), ""
        summary = (f"Replayed {total} prior calls on the new code: {succeeded} succeeded "
                   f"(tools: {', '.join(sorted(replayed_ok)) or 'none'}).")
        if changed:
            summary += f" Changed outcomes ({len(changed)}): " + "; ".join(changed[:6])
        else:
            summary += " All replayed call outcomes matched."
        return replayed_ok, summary[:2000]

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
        contracts = getattr(self.config, "handoff_contracts", ())
        receiver_tools = {f"{context.env_name.lower()}_{contract['receive_tool']}"
                          for contract in contracts if contract["recipient"] == context.env_name}
        receiver_schemas = {tool["function"]["name"]: tool["function"].get("parameters", {})
                            for tool in self.tool_manager.filter_tools([context.env_name])} if receiver_tools else {}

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

        def call_tool(tc, *, duplicate_probe: bool = True) -> str:
            nonlocal current_state_hash
            # The world is built lazily from the canonical state on the first call.
            self.tool_manager.get_or_create_client(client_id, state)
            if current_state_hash is None:
                current_state_hash = sha256_json(
                    self.tool_manager.get_config(client_id), strict=True,
                )
            before_hash = current_state_hash
            arguments = deepcopy(tc.arguments)
            if tc.name == ADVANCE_TIME:
                result = advance_clock(self.tool_manager, client_id, context.env_name, json_object(tc.arguments))
            else:
                result = self.tool_manager.call_tool(client_id, tc.name, tc.arguments)
            after = self.tool_manager.get_config(client_id)
            after_hash = sha256_json(after, strict=True)
            current_state_hash = after_hash
            tool_ledger.append({
                "tool_name": tc.name,
                "arguments": arguments,
                "result": result,
                "outcome": _tool_outcome(result),
                "before_state_hash": before_hash,
                "after_state_hash": after_hash,
                "current_time": after.get("current_time"),
            })
            if (duplicate_probe and tc.name in receiver_tools and not is_tool_error(result)
                    and before_hash != after_hash):
                # Finish the exact repeat before the next receipt/write can change its accepting state.
                wire = arguments if isinstance(arguments, str) else json.dumps(arguments)
                call_tool(ToolCall(name=tc.name, arguments=wire), duplicate_probe=False)
                tool_ledger[-1]["duplicate_probe"] = True
            return result

        evidence_retries = 0
        format_corrections = 0
        format_exhausted = False
        needs_evidence = False
        prior_successful_tools = set()
        if context.verdict and context.verdict.items.get("L1", {}).get("decision") is True:
            prior_successful_tools.update(getattr(context.verdict, "successful_tool_names", set()))
            prior_successful_tools.update(
                entry.get("tool_name") for entry in context.verdict.tool_ledger
                if entry.get("outcome") == "success" and entry.get("tool_name") != ADVANCE_TIME
            )
        mixed_l1_tools = set()
        if (context.verdict and context.verdict.items.get("L1", {}).get("decision") is True
                and context.verdict.default_state_hash == default_state_hash
                and context.verdict.code_hash == sha256_text(context.code_prev)):
            mixed_l1_tools = prior_successful_tools & reusable_tool_names(
                context.env_name, context.code_prev, context.code)
        handoff_tools = {
            f"{context.env_name.lower()}_{c['produce_tool']}"
            for c in contracts if c["producer"] == context.env_name
        } | receiver_tools
        pre_verified_reads = (await self._checks(
            default_world_coverage, self.tool_manager, context.env_name, declared_effects(context.sketch),
        )) - handoff_tools
        pre_verified_replayed, replay_summary = set(), ""
        if context.verdict and context.verdict.tool_ledger:
            pre_verified_replayed, replay_summary = await self._checks(
                self._replay_prior_judge, context.env_name, state, context.verdict.tool_ledger, handoff_tools,
            )
        pre_verified_tools = pre_verified_reads | pre_verified_replayed

        def validate_output(output: Dict[str, Any], *, can_retry: bool = True) -> Verdict:
            nonlocal evidence_retries, needs_evidence
            needs_evidence = False
            # Reuse is an explicit source/diff review, never an inference from an omission.
            reused_ids = {
                item.get("id") for item in output.get("results", [])
                if isinstance(item, dict) and item.get("decision") is True
                and isinstance(item.get("id"), str)
                and isinstance(item.get("evidence"), str) and item["evidence"].lstrip().startswith("Reused:")
            } if isinstance(output, dict) and isinstance(output.get("results"), list) else set()
            prior_passed = {item_id for item_id, item in context.verdict.items.items()
                            if item["decision"] is True} if context.verdict else set()
            if reused_ids - prior_passed:
                raise ValueError("Only a previous PASS may use Reused: evidence; freshly verify "
                                 + ", ".join(sorted(reused_ids - prior_passed)) + ".")
            mixed_l1 = any(isinstance(item, dict) and item.get("id") == "L1"
                           and item.get("decision") is True
                           and isinstance(item.get("evidence"), str)
                           and item["evidence"].lstrip().startswith("Fresh+Reused:")
                           for item in (output.get("results") if isinstance(output.get("results"), list) else []))
            if mixed_l1 and "L1" not in prior_passed:
                raise ValueError("Only a previous PASS may supply the Reused part of Fresh+Reused: L1.")
            check_waivers = validate_check_waivers(
                output.get("check_waivers", {}),
                [finding for finding in getattr(context, "check_findings", [])
                 if not finding.startswith(STATE_ROUND_TRIP_PREFIX)],
            )
            missing_evidence = None
            try:
                items, decision, feedback = validate_judge_output(
                    output,
                    expected_checklist_ids(len(context.guidelines)),
                    tool_ledger=tool_ledger,
                    expected_tool_names=expected_tools,
                    prior_passed_ids=reused_ids,
                    prior_successful_tool_names=prior_successful_tools,
                    mixed_l1_tool_names=mixed_l1_tools,
                    pre_verified_tools=pre_verified_tools,
                    final=not can_retry,
                )
            except JudgeEvidenceError as exc:
                # Omitted calls are unassessed, never implementation defects or reusable PASSes.
                omitted = set(exc.failures) - exc.defects
                items = {item_id: dict(item) for item_id, item in exc.items.items() if item_id not in omitted}
                missing_evidence = exc if omitted else None
                for item_id in exc.defects:
                    message = exc.failures[item_id]
                    items[item_id] = {
                        "id": item_id,
                        "decision": False,
                        "evidence": f"Controller tool-ledger check: {message}",
                        "feedback": f"Fix the observed implementation defect: {message}",
                    }
                decision = not any(item["decision"] is False for item in items.values())
                feedback = "\n".join(
                    f"[{item['id']}] {item['feedback']}"
                    for item in items.values()
                    if item["decision"] is False
                )
            produced = {entry["tool_name"] for entry in tool_ledger if entry.get("outcome") == "success"}
            missing, violations = [], []
            checked_receivers = set()
            for contract in contracts:
                if contract["producer"] == context.env_name:
                    produce = f"{context.env_name.lower()}_{contract['produce_tool']}"
                    if produce not in produced:
                        missing.append(f"a fresh successful producing call to {produce}")
                if contract["recipient"] == context.env_name:
                    receive = f"{context.env_name.lower()}_{contract['receive_tool']}"
                    policy = contract.get("duplicate", {"mode": "reject"})
                    identity = (receive, tuple(sorted(contract["payload"])), policy["mode"], tuple(policy.get("receipt_path", ())))
                    if identity in checked_receivers:
                        continue
                    checked_receivers.add(identity)
                    pending = []
                    witnesses, defects = scan_handoff_receipts(
                        tool_ledger, receive, set(contract["payload"]), receiver_schemas.get(receive, {}),
                        duplicate=policy, pending=pending)
                    expected = ("native duplicate refusal" if policy["mode"] == "reject" else
                                f"return of the original receipt identifier at {policy['receipt_path']}")
                    if defects:
                        defect = defects[0]
                        violations.append(
                            f"{receive}: {len(defects)} exact-repeat violation(s); after fresh receipt "
                            f"tool_ledger[{defect['receipt']}], exact repeat tool_ledger[{defect['duplicate']}] "
                            f"returned {truncate(defect['result'], REASON_CHARS)!r} "
                            f"(outcome={defect['outcome']}, changed_state={defect['changed_state']}); "
                            f"the shared handoff requires {expected} without writes."
                        )
                    if not witnesses:
                        if not pending:
                            missing.append(f"a fresh successful receipt via {receive}; then use a nonmutating public lookup "
                                           "to read all wire values (the import response is not readback)")
                        else:
                            # Only the newest few candidates are useful; do not resend the whole ledger.
                            for witness in pending[-3:]:
                                absent = []
                                if witness["read"] is None:
                                    keys = ", ".join(sorted(contract["payload"]))
                                    absent.append(f"a nonmutating public lookup with all received wire values unchanged "
                                                  f"in one returned record ({keys})")
                                if witness["duplicate"] is None:
                                    absent.append(f"{expected} in the original accepting state; "
                                                  "no intervening write or clock change is allowed")
                                missing.append(f"{receive} receipt tool_ledger[{witness['receipt']}] still needs " + "; ".join(absent))
            if violations:
                # The executed implementation violates the wire contract. Preserve an explicit
                # Judge attribution, but do not invent a Draft defect from this observation.
                item = dict(items["S1"])
                item.update(decision=False)
                item["evidence"] += "\nController handoff check: " + "\n".join(violations)
                item["feedback"] = "\n".join(filter(None, [item.get("feedback", ""),
                    "Align the receiving implementation with this handoff's exact-repeat policy. "
                    "Preserve the fresh receipt and public readback. "
                    + "\n".join(violations)]))
                items["S1"] = item
                decision = False
                feedback = "\n".join(f"[{item['id']}] {item['feedback']}"
                                     for item in items.values() if item["decision"] is False)
            if decision and missing_evidence is not None:
                needs_evidence = True
                if can_retry:
                    evidence_retries += 1
                raise missing_evidence
            if decision and missing:
                needs_evidence = True
                # This is missing audit evidence, not an implementation defect. Re-prompt
                # in this world; exhaustion leaves an incomplete audit instead of a Code repair.
                if can_retry:
                    evidence_retries += 1
                raise ValueError("Before PASS, this audit still needs: " + "; ".join(missing)
                                 + ". Valid evidence already gathered in THIS audit remains valid; complete only missing components. "
                                 "Calls from earlier Judge rounds cannot count. Report an observed workflow defect as FAIL; "
                                 "an omitted probe alone is an evidence gap, not an implementation defect.")
            return Verdict(
                decision=decision,
                feedback=feedback,
                items=items,
                trajectory=trajectory,
                tool_ledger=tool_ledger,
                successful_tool_names=prior_successful_tools | {
                    entry["tool_name"] for entry in tool_ledger
                    if entry.get("outcome") == "success" and entry.get("tool_name") != ADVANCE_TIME
                },
                code_hash=code_hash,
                default_state_hash=default_state_hash,
                incomplete=missing_evidence is not None,
                check_waivers=check_waivers if missing_evidence is None else {},
            )

        # Prepare session and prompt
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            fields = dict(
                code=_without_tool_docstrings(context.code),
                description=context.sketch.get("description", ""),
                domain=context.sketch.get("domain", ""),
                guidelines=context.draft_guidelines,
                contract=_judge_contract(context),
            )
            if context.verdict is None:
                prompt = render_profile_prompt(AGENT_JUDGE_USER_PROMPT, self.config, "judge_rubric").format(**fields)
            else:
                prompt = render_profile_prompt(AGENT_REJUDGE_USER_PROMPT, self.config, "judge_rubric").format(
                    **fields, **self._rejudge_fields(context))
            prompt = self._with_guidance(prompt)
            if context.verdict is not None:
                prompt += ("\n\n# L1 Mixed Reuse\nFor Fresh+Reused: L1, only these previously exercised tools "
                           "have unchanged method/helper code and the same opening world: "
                           + (", ".join(sorted(mixed_l1_tools)) or "None")
                           + ". Review their indirect business dependencies before reuse. Every other tool needs a "
                           "fresh successful call; mixed L1 also needs at least one fresh successful public call.")
                if replay_summary:
                    prompt += ("\n\n# Host Replay of Previous Judge Calls (New Code)\n" + replay_summary
                               + "\nFocus live calls on previous FAIL items, changed paths, and any uncovered writes.")
            if pre_verified_reads:
                prompt += ("\n\n# Pre-Verified Read Coverage\nHost checks already verified successful default-world "
                           "reads for: " + ", ".join(sorted(pre_verified_reads))
                           + ". You do not need to call them again solely for L1 coverage unless you need their data.")
        if getattr(context, "check_findings", []):
            prompt += (
                "\n\n# Unresolved Deterministic Findings\n"
                + json.dumps(context.check_findings, ensure_ascii=False, indent=2)
                + "\nA checklist PASS does not clear these findings. For each genuine false positive, "
                "return a <check_waivers> JSON object mapping its EXACT finding string to a nonempty "
                "auditable reason citing the source or observed calls that disprove it. "
                "Omitted findings remain unresolved and block admission. Do not waive a real defect "
                "or a state round-trip failure; request a Code repair instead. "
                "Waivers apply only to this candidate and audit. Omit the block if none are justified."
            )
        if contracts := getattr(self.config, "handoff_contracts", ()):
            requirements = []
            for contract in contracts:
                if contract["producer"] == context.env_name:
                    requirements.append(f"produce via {contract['produce_tool']}")
                if contract["recipient"] == context.env_name:
                    requirement = (f"receive via {contract['receive_tool']} and read every wire value back publicly; "
                                   "the controller immediately probes the exact duplicate and records its native result")
                    if requirement not in requirements:
                        requirements.append(requirement)
            prompt += ("\n\n# Required Current-Audit Handoff Evidence\nBefore PASS, exercise these operations "
                       "successfully in this audit, including after a repair: " + "; ".join(requirements) + ".")
        trajectory.append({"role": "user", "content": prompt})

        # Run the tool agentic loop
        step = 0
        self.logger.reset_run(context.id, sub_id, agent)
        final_session, overflow, error = session, None, None
        native = getattr(getattr(self, "template", None), "native_tool_calls", False)
        tools = self.tool_manager.filter_tools([context.env_name]) + [ADVANCE_TIME_SCHEMA] if native else None
        shown = lambda result: shown_tool_result(result, JUDGE_RESULT_CHARS)
        limit, crashed = self.config.max_interaction_steps, False
        producer_contracts = [contract for contract in getattr(self.config, "handoff_contracts", ())
                              if contract["producer"] == context.env_name]
        checked_outputs = 0
        try:
            try:
                while step < limit:
                    output = await self._run_agent(
                        agent, input=prompt, session=session, context=context, max_turns=self.config.max_sdk_turns,
                        tool_schemas=tools, call_tool=call_tool, shown_result=shown,
                    )
                    output_json = await self.log(
                        id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                    )
                    reasoning_content = output_json["reasoning_content"]
                    prompt, _ = self._handle_agent_output(
                        trajectory, output if native else output.final_output, reasoning_content, call_tool,
                        shown_result=shown,
                    )
                    step += 1
                    # Native calls have finished their batch; text calls were just executed above.
                    # Keep the original results and partial audit, but do not spend another model
                    # request on a deterministic wire defect already witnessed by the controller.
                    findings = []
                    batch_start = checked_outputs
                    for index, entry in enumerate(tool_ledger[checked_outputs:], checked_outputs):
                        findings += check_producer_output(context.env_name, producer_contracts, entry, index)
                    checked_outputs = len(tool_ledger)
                    if findings:
                        record_attempt(False, "incomplete audit: observed producer-wire violation: "
                                       + "; ".join(findings))
                        return Verdict(
                            feedback="The Judge audit stopped after an observed producer-wire violation; "
                                     "the remaining checklist is unassessed.",
                            trajectory=trajectory, tool_ledger=tool_ledger,
                            code_hash=code_hash, default_state_hash=default_state_hash,
                            check_findings=findings, incomplete=True,
                        )
                    left = limit - step
                    hints = [f"Controller duplicate probe tool_ledger[{index}] {entry['tool_name']}: "
                             f"{entry['outcome']}, unchanged={entry['before_state_hash'] == entry['after_state_hash']}. "
                             "Do not repeat it just for coverage; public readback is still required."
                             for index, entry in enumerate(tool_ledger[:checked_outputs])
                             if index >= batch_start and entry.get("duplicate_probe")]
                    if not crashed and any(is_tool_crash(entry["result"]) for entry in tool_ledger):
                        crashed, limit = True, min(limit, step + CRASH_GRACE_ROUNDS)
                        left = limit - step
                        hints.append(CRASH_NOTE.format(left=left))
                    elif left <= BUDGET_HINT_ROUNDS:
                        hints.append(f"[{left} tool rounds remain. Settle the open items now; then return the <results> block.]")
                    if prompt is not None and hints:
                        hint = "\n".join(hints)
                        prompt = f"{prompt}\n\n{hint}" if isinstance(prompt, str) else prompt + [{"role": "user", "content": hint}]
                    if prompt is not None:
                        continue
                    try:
                        verdict = validate_output(output_json)
                    except ValueError as e:
                        if not needs_evidence:
                            format_exhausted = format_corrections >= EVIDENCE_RETRIES
                            if not format_exhausted:
                                format_corrections += 1
                        if format_exhausted or evidence_retries > EVIDENCE_RETRIES:
                            error = e
                            break
                        prompt = (
                            f"Your audit is invalid: {e}. Please check or continue the judge and return a complete correct <results> block. Continue this audit in the current world."
                        )
                        trajectory.append({"role": "user", "content": prompt})
                        continue
                    record_attempt(True, "")
                    return verdict
            except ContextOverflowError as exc:
                overflow = exc
            for final_attempt in range(EVIDENCE_RETRIES + 1):
                if format_exhausted:
                    break
                if overflow is not None and final_session is session:
                    # The audit outgrew the context: finish on a fresh session from the evidence it gathered
                    self.logger.logger.warning("⚠️  %s overflowed after %d steps (%s); finalizing from its tool ledger", sub_id, step, overflow)
                    final_session = self.context_manager.get_session(id=context.id, sub_id=f"{sub_id}:final")
                    audit = trajectory[0]["content"]
                    budget = min(LEDGER_DIGEST_CHARS, max(0, PROMPT_CHARS - len(audit)))
                    try:
                        evidence = _ledger_digest(tool_ledger, budget)
                    except ValueError as exc:
                        error = exc
                        break
                    prompt = audit + JUDGE_OVERFLOW_NOTE.format(evidence=evidence)
                try:
                    needs_evidence = False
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
                    if needs_evidence:
                        if final_attempt >= 1:
                            break
                    elif format_corrections >= EVIDENCE_RETRIES:
                        format_exhausted = True
                        break
                    elif final_attempt == EVIDENCE_RETRIES:
                        break
                    else:
                        format_corrections += 1
                    prompt = f"Your audit is invalid: {exc}. Return the complete corrected <results> block; do not call tools."
                else:
                    record_attempt(True, "")
                    return verdict
            if format_exhausted:
                error = ValueError(f"format-correction budget exhausted: {error}")
            record_attempt(False, f"incomplete audit: {error}")
            return Verdict(
                feedback=(
                    "The Judge's audit was incomplete: "
                    + (f"{error}. " if format_exhausted else
                       f"it ran out of steps or context without a usable result ({error}). ")
                    + "No item is charged to the implementation; keep what works."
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
        """Research a direction and hand source facts and mechanics to Draft."""
        context.offline_research = context.offline_research or simulated_auth(context.config) or not web_enabled()
        # The gateway refused web content once: research from the model's own knowledge of the API
        agent = self.research_agent.clone(tools=[read_sketch]) if context.offline_research else self.research_agent

        def build_prompt() -> str:
            if name := getattr(context.config, "expected_name", None):
                prompt = (f"# Assigned Ecosystem Member\n{name}\n"
                          "Its responsibility and shared workflow are already chosen; skip catalog/gap discovery.\n\n"
                          "# User-Provided Guidance (If Any)\n"
                          + (context.config.environment_guidance or "None"))
            else:
                current_sketches = load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder)
                available_domains = ", ".join(AVAILABLE_DOMAINS)
                prompt = RESEARCH_AGENT_USER_PROMPT.format(
                    current_sketches=current_sketches,
                    available_domains=available_domains,
                    environment_guidance=context.config.environment_guidance or "None",
                )
            guidance = getattr(context.config, "research_guidance", None)
            if guidance:
                prompt += "\n\nResearch guidance (source targets and questions):\n" + guidance
            return prompt

        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context,
            tags=("research_report",), alternative_tag="contract_conflict", build_prompt=build_prompt,
        )
        _check_contract_conflict(output_json)
        # The last block is the report; reject tag mentions and empty headings without rewarding padding.
        report = last_payload(output_json["research_report"])
        sections = REPORT_SECTIONS[context.config.mode]
        missing = _missing_research_sections(report, sections) if isinstance(report, str) else list(sections)
        assert not missing, (
            "Your output has no complete research report: supply substantive content under each section ("
            + ", ".join(sections) + "), between <research_report> and </research_report>."
            + f" Missing or empty: {', '.join(missing)}."
            + " Define shared facts once and refer to them from operations; do not pad the report."
        )
        context.research_report = report
        return EnvGenState.Drafting

    @staticmethod
    def _validate_draft_handoffs(sketch: dict, contracts: tuple, observed=None, operations=None) -> None:
        """Check wire structure and available producer variants before Code."""
        tools = {tool["name"]: tool for tool in sketch["tools"]}
        def shows_path(value, path):
            if not path:
                return True
            head, *rest = path
            if type(head) is int:
                # 用例里的第 N 项只约定元素形状，草稿示例可以只列一项。
                return isinstance(value, list) and any(shows_path(item, rest) for item in value)
            return isinstance(value, dict) and head in value and shows_path(value[head], rest)

        # 一次列齐公开操作的缺项，避免每补一个名字就重跑一轮 Draft。
        gaps = []
        for name, public in (operations or {}).items():
            if name not in tools:
                gaps.append(f"Public operation {name} from the ecosystem interface is missing from Draft.")
                continue
            tool = tools[name]
            missing = set(public["inputs"]) - {p["name"] for p in tool.get("parameters", [])}
            if missing:
                gaps.append(f"Public operation {name} must accept named arguments {sorted(missing)}.")
            examples = [o["return"] for o in tool.get("outputs", []) if isinstance(o, dict) and "return" in o]
            for path in public["returns"]:
                if not any(shows_path(body, path) for body in examples):
                    gaps.append(f"Public operation {name} needs a returned example with path {path}.")
        # Judge 用同样的记录形状比对实值。先拦下明知无法读回收件字段的草稿。
        reads = [output["return"] for tool in tools.values() if tool.get("writes") is False
                 for output in tool.get("outputs", []) if isinstance(output, dict) and "return" in output]
        reads = [body for body in reads if not is_tool_error(json.dumps(body))]
        for edge in contracts:
            if edge["recipient"] != sketch["name"] or "duplicate" not in edge:
                continue
            keys = set(edge["payload"])
            if not any(any(wire_records(body, keys)) for body in reads):
                gaps.append(f"After {edge['receive_tool']}, show a successful nonmutating public read with "
                            f"all original wire fields {sorted(keys)} together in one record. Keep received "
                            "values alongside derived fields, e.g. as a nested source record on the existing getter.")
        assert not gaps, "\n".join(gaps)
        for contract in contracts:
            keys = set(contract["payload"])
            for role, operation in (("producer", "produce_tool"), ("recipient", "receive_tool")):
                if contract[role] != sketch["name"]:
                    continue
                name = contract[operation]
                assert name in tools, f"Shared handoff {role} tool {name!r} is missing from the Draft."
                tool = tools[name]
                if role == "recipient":
                    parameters = {parameter["name"]: parameter for parameter in tool.get("parameters", [])}
                    names = set(parameters)
                    required = {name for name, parameter in parameters.items() if parameter["required"]}
                    assert keys <= names and required <= keys, (
                        f"Shared receiver {name} must accept the wire keys as top-level parameters: "
                        f"missing {sorted(keys - names)}, required outside the wire {sorted(required - keys)}. "
                        "Do not wrap flat wire fields in a payload argument or require extra caller metadata."
                    )
                    receive = f"{sketch['name'].lower()}_{name}"
                    payloads = [("literal", contract["payload"])]
                    payloads.extend(("observed", payload) for payload in (observed or {}).get(receive, []))
                    conflicts = []
                    for origin, payload in payloads:
                        for key, value in payload.items():
                            parameter = parameters.get(key, {})
                            if wire_type_conflict(value, parameter):
                                conflicts.append(
                                    f"Shared receiver {name}.{key} must accept the {origin} wire JSON type "
                                    f"{'null' if value is None else type(value).__name__}; value={value!r}, "
                                    f"status={payload.get('status')!r}; its declared type is "
                                    f"{parameter.get('type')} with nullable={parameter.get('nullable', False)}. "
                                    "Preserve wire types; optional omission does not permit explicit null."
                                )
                    assert not conflicts, "\n".join(dict.fromkeys(conflicts))
                    continue
                examples = []
                for output in tool.get("outputs", []):
                    if not isinstance(output, dict) or "return" not in output:
                        continue
                    body = output["return"]
                    if isinstance(body, str):
                        continue # Do not interpret prose as a structured success sample.
                    if is_tool_error(json.dumps(body)):
                        continue
                    if "no_transfer" in contract and wire_values_equal(body, contract["no_transfer"]):
                        continue
                    projected = body
                    for key in contract["payload_path"]:
                        projected = projected.get(key) if isinstance(projected, dict) else None
                    examples.append(isinstance(projected, dict) and set(projected) == keys)
                assert examples and all(examples), (
                    f"Shared producer {name} needs structured success examples whose declared payload_path "
                    f"{contract['payload_path']} projects exactly the wire keys {sorted(keys)}. "
                    "Every non-refusal object example must preserve that shape; do not add a wrapper, "
                    "drop wire fields or rewrite the shared payload_path."
                )

    @retry("draft_agent")
    async def draft(self, context: EnvGenContext) -> EnvGenState:
        """Generate a sketch from the research report."""
        research_report = context.research_report
        if not research_report:
            return EnvGenState.Researching

        if (not context.sketch and context.saved_draft is None and context.draft_parts is None
                and self._named_hpc4_stage("draft")):
            context.draft_parts = {"entities": {}, "tools": {}}
        agent = self.draft_agent
        if context.draft_parts is not None:
            agent = agent.clone(tools=[save_draft_items])
        feedback = getattr(context, "draft_feedback", "")
        recovered = context.saved_draft
        context.saved_draft = None
        if recovered is not None:
            output_json = recovered
        else:
            output_json = await self._run_stage(
                agent, id=context.id, sub_id=agent.name, context=context, tags=("sketch", "guidelines"),
                alternative_tag="contract_conflict",
                build_prompt=lambda: self._with_guidance(
                    DRAFT_REVISE_USER_PROMPT.format(
                        sketch=json.dumps(context.sketch, ensure_ascii=False),
                        guidelines=json.dumps(context.guidelines, ensure_ascii=False),
                        feedback=feedback, research_report=research_report,
                    ) if feedback else DRAFT_AGENT_USER_PROMPT.format(research_report=research_report)
                ),
            )
        _check_contract_conflict(output_json)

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
        sketch = output_json["sketch"]
        if context.draft_parts is not None:
            for section, saved in context.draft_parts.items():
                if isinstance(items := sketch.get(section), list):
                    missing = [item for item in items if isinstance(item, str) and item not in saved]
                    assert not missing, f"Unsaved {section}: {missing}. Save the definitions or include them in full."
                    sketch[section] = [saved[item] if isinstance(item, str) else item for item in items]
        name = sketch.get("name")
        assert isinstance(name, str) and ENVIRONMENT_NAME.fullmatch(name), (
            "The sketch name must start with a letter and contain only letters and digits (PascalCase)."
        )
        assert name.casefold() not in {reserved.casefold() for reserved in BUILTIN_ENVS}, (
            f"The sketch name {name!r} is reserved for a host-provided environment."
        )
        expected_name = getattr(self.config, "expected_name", None) or (context.env_name if feedback else None)
        if expected_name:
            assert name == expected_name, (
                f"This build must implement exactly {expected_name}; do not rename or replace another system."
            )

        tools = sketch.get("tools")
        assert isinstance(tools, list) and tools, "The sketch tools must be a non-empty JSON array."
        tool_names = [
            tool.get("name")
            for tool in tools
            if isinstance(tool, dict)
        ]
        assert len(tool_names) == len(tools) and all(
            isinstance(name, str) and name.strip()
            for name in tool_names
        ), "Every sketch tool must be an object with a non-empty string name."
        # Draft 可写公开调用名，内部统一存方法名；两种拼法指向同一个工具。
        prefix = name.lower() + "_"
        tools = sketch["tools"] = [{**tool, "name": tool["name"].removeprefix(prefix)} for tool in tools]
        tool_names = [tool["name"] for tool in tools]
        assert all(tool_names) and len(tool_names) == len(set(tool_names)), (
            "Sketch tool names must be unique. List each method once after removing its environment prefix.")
        from src.utils.agent_tools import validate_sketch_tool_entry
        tool_errors = []
        for tool in tools:
            errors = validate_sketch_tool_entry(tool)
            tool_errors.extend(errors)
            if not errors:
                for parameter in tool.get("parameters", []):
                    label = f"{tool['name']}.{parameter['name']}"
                    if "default" in parameter and wire_type_conflict(parameter["default"], parameter):
                        tool_errors.append(
                            f"{label} default must match its declared JSON type and nullable semantics."
                        )
        assert not tool_errors, (
            "Invalid tool schema in <sketch>:\n- " + "\n- ".join(tool_errors)
            + ("\nCall save_draft_items to overwrite the affected tool(s) (or include the corrected tool objects "
               "inline in <sketch>) and reissue BOTH <sketch> and <guidelines>."
               if context.draft_parts is not None else "")
        )
        from .instructions import draft_tool_limit
        tool_limit = draft_tool_limit(self.config, name)
        assert len(tools) <= tool_limit, (
            f"Too many tools ({len(tools)} > {tool_limit}): remove at least {len(tools) - tool_limit}. "
            "Keep the coherent core workflow and cut peripheral endpoints (admin variants, bulk mirrors of single-item tools, thin per-field getters). "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )

        entities = sketch.get("entities", [])
        assert isinstance(entities, list), "The sketch entities must be a JSON array."
        entity_names = [entity.get("name") for entity in entities if isinstance(entity, dict)]
        assert len(entity_names) == len(entities) and all(isinstance(n, str) and n.strip() for n in entity_names), (
            "Every sketch entity must be an object with a non-empty string name."
        )
        assert len(entity_names) == len(set(entity_names)), "Sketch entity names must be unique."
        assert len(entities) <= self.config.max_entities, (
            f"Too many entities ({len(entities)} > {self.config.max_entities}): keep the records the core workflows "
            "act on and fold lookup tables into reference data or fields of their owning entity. "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )

        for tool in tools:
            for example in tool.get("outputs") or []:
                if not isinstance(example, dict) or "return" not in example:
                    continue
                # 工具可以写入，具体的拒绝分支仍须保持原状态。writes 是示例元数据，不进入返回体。
                refused = is_tool_error(json.dumps(example["return"]))
                if "writes" in example:
                    assert type(example["writes"]) is bool, f"{tool['name']}: output writes must be boolean."
                    if example["writes"]:
                        assert tool["writes"] and not refused, (
                            f"{tool['name']}: an output that writes must be a completed business operation. "
                            "A native refusal cannot store a receipt. Reconcile the entity lifecycle with the fixed interface.")
                if (isinstance(example["return"], dict) and str(example.get("label", "")).lower().startswith("refus")
                        and not refused):
                    raise AssertionError(
                        f"{tool['name']} {sorted(example['return'])}: this refusal body reads as success. If the "
                        'request is refused, use its native error envelope or "success": false and leave state '
                        "unchanged. If the operation records a completed "
                        "negative outcome, label it as such and show the record. Preserve the shared interface.")
        contracts = getattr(self.config, "handoff_contracts", ())
        incoming = tuple(contract for contract in contracts if contract["recipient"] == sketch["name"])
        observed = await self._checks(admitted_handoff_payloads, incoming, self.config)
        self._validate_draft_handoffs(sketch, contracts, observed, getattr(self.config, "public_operations", {}))

        guidelines = output_json.get("guidelines")
        assert isinstance(guidelines, list) and guidelines and all(
            isinstance(g, str) and g.strip()
            for g in guidelines
        ), (
            "The <guidelines> block must be a non-empty JSON array of non-empty strings. Reissue BOTH blocks."
        )
        assert len(guidelines) == len(set(guidelines)), "Guidelines must be unique."
        assert len(guidelines) <= self.config.max_guidelines, (
            f"Too many guidelines ({len(guidelines)} > {self.config.max_guidelines}). "
            "Merge behaviors shared by several tools into one family-level statement and keep only the highest-value rules. "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )
        # Only a fully valid Draft may name the environment or make its report
        # eligible for reuse after a later Code/Judge failure.
        if feedback:
            previous = {"sketch": context.sketch, "guidelines": context.guidelines}
            revised = {"sketch": sketch, "guidelines": guidelines}
            assert revised != previous, "The Draft revision must address the reported defect; reissue both blocks."
            revision = {
                "judge_round": context.judge_round, "feedback": feedback,
                "diff": unified_text_diff(
                    json.dumps(previous, ensure_ascii=False, indent=2),
                    json.dumps(revised, ensure_ascii=False, indent=2),
                    "previous Draft", "revised Draft",
                ),
            }
            if not context.draft_revisions:
                revision["original"] = deepcopy(previous)
            context.draft_revisions.append(revision)
            record(context, "draft_revision", {"reason": feedback, "diff": revision["diff"]},
                   before_sketch_sha256=source_hashes(context)["sketch_sha256"],
                   after_sketch_sha256=sha256_json(revised))
        context.sketch = sketch
        context.draft_parts = None
        context.env_name = name
        context.guidelines = guidelines
        if recovered is not None and context.prepared_source is None:
            self.context_manager.set_prompt(context.id, self.code_agent.name, self._short_initial_code_prompt(context))
        if feedback:
            context.draft_feedback = ""
            # A changed contract invalidates old checklist IDs and reusable PASS evidence.
            # It does not earn a new audit or iteration budget.
            context.verdict = None
            context.code_prev = ""
            context.check_findings = []
            context.check_bounces = 0
            context.default_state = {}
            context.judge_incomplete = False
            return self._route_code_revision(context, feedback, judged=False)
        return EnvGenState.Coding

    def _with_guidance(self, prompt: str) -> str:
        """Keep the shared design boundary visible beyond the research summary."""
        guidance = getattr(self.config, "environment_guidance", None)
        return f"# Requested Scope and Ownership\n{guidance}\n\n{prompt}" if guidance else prompt

    def _named_hpc4_stage(self, stage):
        return (getattr(self.config, "expected_name", None) and getattr(self.config, "environment_guidance", None)
                and self.config.model_family == "Native" and self.config.model_alias(stage) == "deepseek-hpc4")

    @retry("code_agent")
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate or revise the environment code (schema + tool class) from the sketch."""
        agent = self.code_agent
        code_path = context.code_path
        if context.prepared_source is not None:
            code_path.write_text(context.prepared_source, encoding="utf-8")
            context.prepared_source = None
            self.logger.logger.info("Checking supplied source correction from %s before fresh Judge", context.correction_from)
            return await self._check_written_code(context)

        def build_prompt() -> str:
            if getattr(context, "revision_instruction", ""):
                return self._code_revision_prompt(context, self._check_feedback(context.check_findings))
            if not context.code and not self.revision_only and self._named_hpc4_stage("code"):
                return self._short_initial_code_prompt(context)
            return self._with_guidance(CODE_AGENT_USER_PROMPT.format(
                research_report=context.research_report,
                sketch=json.dumps(context.sketch, ensure_ascii=False),
                design_guidelines=context.draft_guidelines,
            ))

        # Reset tool-call budget
        context.tool_calls = {}
        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context, build_prompt=build_prompt,
            alternative_tag="contract_conflict",
        )
        _check_contract_conflict(output_json)

        # Prose without an edit gets one nudge on the same session, not a spent retry
        if not code_path.exists() or code_path.read_text(encoding="utf-8") == context.code:
            nudge = await self._run_agent(
                agent, input=CODE_NUDGE, session=self.context_manager.get_session(id=context.id, sub_id=agent.name),
                context=context, max_turns=self.config.max_sdk_turns,
            )
            _check_contract_conflict(await self.log(
                id=context.id, sub_id=agent.name, agent=agent, output=nudge,
            ), final_output=getattr(nudge, "final_output", ""))

        return await self._check_written_code(context)

    async def _check_written_code(self, context: EnvGenContext) -> EnvGenState:
        code_path = context.code_path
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
                # Surface budgets constrain Draft. Code repairs may add a necessary read or recovery path.
                max_tools=None,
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

        expected_time = getattr(self.config, "expected_initial_time", None)
        if expected_time is not None:
            current_time = self.tool_manager.default_world(env_name).get("current_time")
            actual_time = parse_iso_time(current_time, require_timezone=True)
            if actual_time is None or datetime.fromisoformat(actual_time) != datetime.fromisoformat(expected_time):
                self.tool_manager.unregister_server(env_name)
                raise ModelOutputValidationError(
                    f"Default current_time {current_time!r} does not match the ecosystem initial_time {expected_time}. "
                    "Set the default to this shared instant and align opening fixtures and deadlines with it; "
                    "do not advance the world to hide an incompatible default."
                )

        # Mechanical defects go back with exact feedback before a Judge audit is spent
        effects = declared_effects(context.sketch)
        findings = await self._checks(
            run_checks, self.tool_manager, env_name, effects,
        )
        findings += check_receiver_examples(self.tool_manager, env_name, getattr(self.config, "handoff_contracts", ()))
        ledgers = list(getattr(context, "check_replay_ledgers", []))
        if ledger := getattr(getattr(context, "verdict", None), "tool_ledger", None):
            if ledger not in ledgers:
                ledgers.append(ledger)
        for ledger in ledgers:
            findings += await self._checks(
                probe_judge_calls, self.tool_manager, env_name,
                self.tool_manager.default_world(env_name), ledger, effects,
                getattr(self.config, "handoff_contracts", ()),
            )
        findings = list(dict.fromkeys(findings))
        findings = [finding for finding in findings if finding not in context.accepted_findings]
        drift = [] if context.frozen_contract is None else contract_drift(
            context.frozen_contract, public_contract(self.tool_manager, env_name), additive=context.additive,
            schema_delta=context.schema_delta)
        findings += drift
        context.check_resolutions = {
            finding: {"status": "unresolved" if finding in findings else "fixed"}
            for finding in dict.fromkeys([*getattr(context, "check_resolutions", {}), *findings])
        }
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

    async def _checks(self, check, *args) -> List[str]:
        """Run a deterministic check off the event loop; a failure of the check itself is not the code's."""
        try:
            return await asyncio.to_thread(check, *args)
        except Exception as exc:
            raise RuntimeError(
                f"Deterministic check {check.__name__} could not be completed; "
                f"the candidate is unassessed and cannot be admitted: {type(exc).__name__}: {exc}"
            ) from exc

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
        prompt = ("# Original Draft Contract\n"
                  "Preserve these business rules, parameter semantics and output expectations except for the "
                  "original revision instruction and explicit schema exceptions below. Candidate code, docstrings "
                  "and check feedback do not redefine them; report unresolved contradictions.\n"
                  + json.dumps(context.sketch, ensure_ascii=False) + "\n\n" + prompt)
        if instruction:
            tools = ("Only the public tool additions explicitly listed below are allowed." if context.schema_delta else
                     "New public tools are allowed." if context.additive else "Do not add public tools.")
            contract = (
                "# Original Revision Contract\n"
                "Keep this goal and its witness throughout every correction. Preservation of the frozen environment "
                "takes precedence over fresh-environment cleanup rules: do not migrate its existing models, schema, or clocks.\n"
                f"{instruction}\n\n"
                "# Host-Enforced Scope\n"
                f"You may only {self._allowed_revision_scope(context)}. "
                + ("Existing tool parameters and the state schema stay fixed except for these exact JSON deltas: "
                 + json.dumps(context.schema_delta, ensure_ascii=False) + ". " + tools + "\n"
                 if context.schema_delta else f"Existing tool parameters and the state schema stay fixed. {tools}\n")
                + "For a scope bounce, restore every protected definition in full from the "
                "original '-' lines in the baseline diff, including fixtures, not just the value named in the feedback. The Current "
                "Implementation may be a rejected candidate; it is not the frozen baseline. Keep the original witness "
                "and scope: missing witness records require critique correction, never new seed fixtures, changed "
                "defaults outside the explicit exceptions above, or broader repair scope.\n"
            )
            if context.baseline_code == context.code:
                contract += "\n# Frozen Repair Source\nThe Current Implementation below is the unchanged baseline.\n"
            if context.research_report:
                contract += (
                    "\n# Existing Environment Research\n"
                    "Use this saved report as supporting API and domain evidence. The original revision instruction, "
                    "host scope and interface constraints above remain binding.\n"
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
        record(context, "code_revision", {"reason": feedback, "check_resolutions": getattr(context, "check_resolutions", {})},
               source="judge" if judged else "pre_judge")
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
        if context.judge_round >= getattr(self.config, "max_judge_rounds", 4):
            return EnvGenState.Judging # A provider retry must not start an audit beyond the cap.
        if not context.code:
            return EnvGenState.Coding

        # Build the judge system prompt
        env_name = context.env_name
        tools = self.tool_manager.filter_tools([env_name])
        context.judge_prompt = self.template.build_system(
            render_profile_prompt(AGENT_JUDGE_PROMPT, self.config, "judge"), tools + [ADVANCE_TIME_SCHEMA])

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
        # A transport exception can exhaust the final round before it returns a verdict.
        context.judge_incomplete = True
        judge_sub_id = f"{self.judge_agent.name}:r{context.judge_round}"

        # Judge or Rejudge
        try:
            verdict = await self._judge_one(
                context,
                state=default_state,
                sub_id=judge_sub_id,
                expected_tools=[schema["function"]["name"] for schema in tools],
            )
        except BaseException as exc:
            record(context, "judge", {
                "decision": None, "feedback": str(exc), "items": {},
                "check_resolutions": getattr(context, "check_resolutions", {}),
                "attempts": getattr(context, "judge_attempts", []),
            }, default_state=default_state, status="provider_error" if provider_failure_kind(exc) else "error",
                   incomplete=True, error_type=type(exc).__name__)
            raise

        # Replay the Judge's calls with one argument made invalid, reaching branches the default world cannot
        replay_findings = await self._checks(
            probe_judge_calls, self.tool_manager, env_name, default_state, verdict.tool_ledger,
            declared_effects(context.sketch), getattr(self.config, "handoff_contracts", ()),
        )
        if verdict.tool_ledger:
            ledgers = getattr(context, "check_replay_ledgers", [])
            if verdict.tool_ledger not in ledgers:
                context.check_replay_ledgers = [*ledgers, deepcopy(verdict.tool_ledger)]
        current = getattr(context, "check_findings", [])
        pending = [finding for finding, resolution in getattr(context, "check_resolutions", {}).items()
                   if resolution["status"] != "fixed"]
        observed = list(dict.fromkeys([*current, *pending, *verdict.check_findings, *replay_findings]))
        waivers = {} if verdict.incomplete else validate_check_waivers(
            verdict.check_waivers,
            [finding for finding in current if not finding.startswith(STATE_ROUND_TRIP_PREFIX)],
        )
        verdict.check_waivers = waivers
        verdict.check_resolutions = {
            finding: {"status": "fixed" if resolution["status"] == "fixed" else "unresolved"}
            for finding, resolution in getattr(context, "check_resolutions", {}).items()
        }
        for finding in observed:
            verdict.check_resolutions[finding] = (
                {"status": "waived", "reason": waivers[finding]} if finding in waivers
                else {"status": "unresolved"}
            )
        verdict.check_findings = [finding for finding in observed if finding not in waivers]
        context.check_resolutions = deepcopy(verdict.check_resolutions)
        if waivers:
            verdict.feedback = "\n".join(filter(None, [verdict.feedback, *(
                f"[Check waived] {finding}\nReason: {reason}" for finding, reason in waivers.items()
            )]))
        if verdict.check_findings:
            verdict.decision = False
            verdict.feedback = "\n".join(
                part for part in (verdict.feedback, self._check_feedback(verdict.check_findings)) if part
            )

        context.default_state = default_state
        context.judge_incomplete = verdict.incomplete
        record(context, "judge", {**verdict_artifact(verdict), "check_resolutions": verdict.check_resolutions,
                                  "check_waivers": verdict.check_waivers, "attempts": getattr(context, "judge_attempts", [])}, default_state=default_state,
               status="incomplete" if verdict.incomplete else "complete", incomplete=verdict.incomplete)
        if verdict.incomplete:
            self.logger.logger.warning("⚠️  %s judge round %d was incomplete", env_name, context.judge_round)
            if not any(item["decision"] is False for item in verdict.items.values()):
                self.context_manager.close_session(id=context.id, sub_id=judge_sub_id)
                # No concrete item finding: retain the previous audited evidence baseline.
                if not verdict.check_findings:
                    return EnvGenState.Judging
                return self._route_code_revision(context, verdict.feedback, client_id=client_id, judged=False)
            # A partial audit can still prove a defect. Its validated items replace the
            # baseline; omitted PASS claims must not be reusable on the next revision.
        context.verdict = verdict
        context.check_bounces = 0 # Each verdict earns the Code stage its free check bounces again

        # Refresh the judge session every verdict; each judge round starts from the current code and default state.
        self.context_manager.close_session(id=context.id, sub_id=judge_sub_id)

        # Judge pass
        if verdict.decision:
            return EnvGenState.Terminated

        if (any(item.get("target") == "draft" for item in verdict.items.values() if item["decision"] is False)
                and not getattr(context, "revision_instruction", "")
                and getattr(context, "frozen_contract", None) is None
                and getattr(context, "scope", None) is None and not self.revision_only):
            context.draft_feedback = verdict.feedback
            self.context_manager.close_session(id=context.id, sub_id=self.draft_agent.name)
            return EnvGenState.Drafting

        return self._route_code_revision(
            context,
            verdict.feedback,
            client_id=client_id,
        )

    async def revise(
        self, *, env_name: str, source: bytes, sketch: dict, feedback: str,
        staging_folder: Path, research_report: str = "",
        guidelines: Optional[List[str]] = None, accepted_findings: Optional[List[str]] = None,
        additive: bool = False, scope: Optional[set] = None, scope_exact: bool = False, schema_delta=(),
        starting_source: bytes | None = None,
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
        working_code = original_code if starting_source is None else starting_source.decode("utf-8")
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
            report_folder=staging / "reports",
            environment_config_path=staging / "environment_config.json",
            expected_name=env_name,
        )
        worker.context_manager = GenContextManager()
        worker.tool_manager = ToolManager(check_determinism=False, builtin_config_path="")
        context = EnvGenContext(
            config=worker.config, id=revision_id, env_name=env_name,
            research_report=research_report, sketch=deepcopy(sketch),
            guidelines=guidelines, code=working_code, code_prev=working_code,
            accepted_findings=list(accepted_findings or []), additive=additive,
            schema_delta=tuple(deepcopy(schema_delta)),
            scope=None if scope is None else set(scope), scope_exact=scope_exact, baseline_code=original_code,
            revision_instruction=feedback,
            state=EnvGenState.Coding,
        )
        error = None
        revision_sketch = context.sketch
        revision_log = None
        try:
            context.code_path.write_bytes(source)
            if not worker.tool_manager.register_server(env_name, str(context.code_path)):
                raise RuntimeError(f"Could not load the source being revised: {env_name}")
            context.frozen_contract = public_contract(worker.tool_manager, env_name)
            if context.schema_delta:
                from src.gen.patch import apply_delta
                apply_delta(context.frozen_contract, context.schema_delta) # Validate before spending a request
            worker.tool_manager.unregister_server(env_name)
            if starting_source is not None:
                context.code_path.write_bytes(starting_source)
            worker._route_code_revision(context, feedback, judged=False)
            await worker._drive(context)
            if context.state == EnvGenState.Terminated and context.code.encode("utf-8") != source:
                revision_sketch = _published_sketch(context.sketch, worker.tool_manager.filter_tools([env_name]))
        except Exception as exc:
            error = exc
            worker.logger.logger.exception("Environment revision was not admitted")
        finally:
            # This path deliberately never invokes terminate(), which publishes
            # successful runs and writes rejected runs to envs/rejected.
            try:
                worker.tool_manager.unregister_server(env_name)
            finally:
                context.code_path.unlink(missing_ok=True)
                revision_log = await cleanup_log_and_session(worker, context.id, env_name, "revision")

        passed = error is None and context.state == EnvGenState.Terminated
        changed = context.code.encode("utf-8") != source
        admitted = passed and changed
        outcome = ("admitted" if admitted else "unchanged" if passed else "aborted" if error else
                   "judge_round_limit" if context.judge_round >= worker.config.max_judge_rounds else "max_iterations")
        reason = (
            f"{type(error).__name__}: {error}" if error else
            "The candidate did not change the implementation." if passed and not changed else
            "" if admitted else f"ended in state={context.state.value}"
        )
        admission = {
            "env_name": env_name, "admitted": admitted, "registered": False,
            "operation_id": revision_id,
            "outcome": outcome, "reason": reason[:REASON_CHARS], "iterations": context.iterations,
            "code_sha256": sha256_text(context.code), "finished_at": utc_now(),
            "check_findings": context.check_findings,
            "incomplete": bool(error and (provider_failure_kind(error) or isinstance(error, ModelOutputError))),
        }
        if revision_log:
            admission["agent_log"] = str(worker.logger.folder(context.id) / revision_log)
        return CandidateRevision(env_name, context.code.encode("utf-8"), revision_sketch, admission)

    async def terminate(
        self, context: EnvGenContext, success: bool = False, outcome: str = "", reason: str = "",
    ) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.env_name or context.id
        run = run_id()
        stem = f"{env_name}.{run}.{context.id[:8]}" # One process builds several envs; the id also names its log
        outcome = outcome or ("admitted" if success else "aborted")
        finished_at = utc_now()
        report_folder = operation_folder(self.config, "environments", env_name, context.id)
        operation_path = report_folder / "judge.json"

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
        tool_changes = {}
        if context.research_report and context.env_name:
            files[report_path] = context.research_report.encode("utf-8")
        elif context.research_report:
            self.logger.logger.info("Preserving unnamed research in operation %s", context.id)
        if context.sketch:
            sketch = (_published_sketch(context.sketch, self.tool_manager.filter_tools([env_name]))
                      if success else context.sketch)
            if success:
                drafted = {tool["name"] for tool in context.sketch.get("tools", [])}
                published = {tool["name"] for tool in sketch["tools"]}
                tool_changes = {"added": sorted(published - drafted), "removed": sorted(drafted - published)}
                if any(tool_changes.values()):
                    self.logger.logger.info("📒 %s callable catalog changes: %s", env_name, tool_changes)
            files[sketch_path] = json.dumps(sketch, ensure_ascii=False, indent=2).encode("utf-8")
        code_sha256 = sha256_text(context.code) if context.code else ""
        if context.code:
            files[tool_path] = context.code.encode("utf-8")
        if context.env_name:
            payload = {
                **profile_metadata(self.config),
                "env_name": env_name,
                "registered": success,
                "run_id": run,
                "outcome": outcome,
                "reason": reason,
                "iterations": context.iterations,
                "judge_rounds": context.judge_round,
                "member_cases_used": context.member_cases_used,
                "incomplete": context.judge_incomplete,
                "code_sha256": code_sha256,
                "finished_at": finished_at,
                "operation_id": context.id,
                "artifact": publish_path(judge_path),
                "static_grade": {"status": "unassessed", "reason": "not_run"},
                "history": history_payload(context.history),
                "guidelines": context.guidelines,
                # Keep the oracle even when Code added a recovery tool or removed an endpoint.
                "draft_sketch": context.sketch,
                "draft_revisions": context.draft_revisions,
                "tool_catalog_changes": tool_changes,
                "scenarios": [
                    {
                        "schema": context.default_state,
                        **verdict_artifact(context.verdict),
                        "attempts": getattr(context, "judge_attempts", []),
                    }
                ],
            }
            payload = publication_copy(payload)
            files[judge_path] = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")

        # Keep the generation version after a later evolution replaces current files.
        # Rejected files already have unique names, so the report can reference them.
        artifacts = {}
        for label, current, filename in (("source", tool_path, "source.py"), ("sketch", sketch_path, "sketch.json"),
                                         ("research", report_path, "research.md")):
            if current in files:
                destination = report_folder / filename if success else current
                artifacts[label] = str(destination)
                if success:
                    files[destination] = files[current]
        if context.research_report and not context.env_name:
            destination = report_folder / "research.md"
            files[destination] = context.research_report.encode("utf-8")
            artifacts["research"] = str(destination)
        operation = {**(payload if context.env_name else {}), **profile_metadata(self.config),
                     "operation_id": context.id, "run_id": run,
                     "env_name": context.env_name or None, "requested_name": self.config.expected_name,
                     "outcome": outcome, "registered": success, "reason": reason,
                     "artifacts": artifacts, "artifact": str(operation_path), "log_folder": str(self.config.log_folder)}
        if context.resumed_draft_from:
            operation["resumed_draft_from"] = context.resumed_draft_from
        if context.correction_from:
            operation["correction_from"] = context.correction_from
        files[operation_path] = json.dumps(operation, ensure_ascii=False, indent=2, default=str).encode("utf-8")

        artifacts_written = False
        try:
            # 2. An admission commits its files and registry entry together, under the same lock as evolution
            if success:
                entry = {"mode": self.config.mode.value, "version": "v3", "path": tool_path.as_posix(),
                         "code_sha256": code_sha256, "run_id": run, "admitted_at": finished_at}
                refusal = await settle_commit(
                    commit, self.config.tool_folder, self.config.environment_config_path, files,
                    lambda registry: {**registry, env_name: entry},
                    guard=lambda registry: f"Requested environment {env_name} is already registered or its implementation exists"
                    if (
                        any(name.casefold() == env_name.casefold() for name in registry)
                        or tool_path.exists()
                    ) else "")
                if refusal:
                    raise ValueError(refusal)
                self.logger.logger.info("📒 Registered %s in %s", env_name, self.config.environment_config_path)
            elif files:
                for path, value in files.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(value)
                self.logger.logger.info("🗂️  Rejected artifacts saved under %s", self.config.rejected_folder)
            artifacts_written = True
            self.last_report = str(operation_path)
            # 3. Clean up temp files; a failed commit keeps the scratch code as its only copy
            context.code_path.unlink(missing_ok=True)
        finally:
            self.tool_manager.unregister_server(env_name)
            # 4. Dump log
            try:
                log_name = await self.dump_log(context.id, env_name)
                if log_name and artifacts_written:
                    operation["agent_log"] = str(self.config.log_folder / log_name)
                    atomic_bytes(operation_path, json_bytes(operation))
            except Exception:
                # Publication is already settled; a raw-log failure must not hide its durable outcome.
                self.logger.logger.exception("Could not flush or attach EnvGen logs for %s", context.id)
            finally:
                # 5. Close sessions even if the filesystem rejects the log write.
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
            kind = provider_failure_kind(exc)
            if kind == "content" and not self.revision_only and sub_id == self.research_agent.name and not context.offline_research:
                # Web content the gateway refuses would be fetched again; research without it instead
                self.logger.logger.warning("🔌 %s: the gateway refused web content; researching offline", sub_id)
                context.offline_research = True
                manager.close_session(context.id, sub_id)
                return await stage(context)
            transient = kind in ("provider", "rate_limit") # A content rejection refuses the same prompt again
            stuck = coding and bool(context.code) and not transient and isinstance(exc, ModelOutputError) and context.code_restarts < CODE_RESTARTS
            if not (transient or stuck):
                raise
            # The HPC4 relay can return 502 before sending any bytes of a long Draft.
            hpc4_gateway = (kind == "provider" and getattr(exc, "status_code", None) == 502
                            and context.state in (EnvGenState.Drafting, EnvGenState.Coding)
                            and self.config.model_family == "Native"
                            and self.config.model_alias("code" if coding else "draft") == "deepseek-hpc4")
            if hpc4_gateway and context.state == EnvGenState.Drafting and not context.sketch and context.draft_parts is None:
                context.draft_parts = {"entities": {}, "tools": {}}
                self.logger.logger.info("Draft will save complete definitions across shorter model responses")
            if stuck:
                context.code_restarts += 1
            self.logger.logger.warning("🔌 %s failed with %r; restarting it once on a fresh session", sub_id, exc)
            manager.close_session(context.id, sub_id)
            retry_prompt = pending[-1] if pending else ""
            if hpc4_gateway and coding and not base_code and not context.revision_instruction and not self.revision_only:
                retry_prompt = self._short_initial_code_prompt(context, retry_prompt)
                self.logger.logger.info("Code will build the initial module across shorter tool calls")
            if retry_prompt:
                manager.set_prompt(context.id, sub_id, retry_prompt)
            if coding and base_code: # A rejected candidate must not become the base of a revision
                context.code_path.write_text(base_code, encoding="utf-8")
                context.code = base_code
                if stuck and getattr(context, "revision_instruction", ""): # Keep the base revision's open findings with the new error
                    self._route_code_revision(context, "\n".join(filter(None, [
                        self._check_feedback(context.check_findings), str(exc.__cause__ or exc)])), judged=False)
            elif stuck and context.code:
                self._route_code_revision(context, str(exc.__cause__ or exc), judged=False)
            return await stage(context)

    def _short_initial_code_prompt(self, context, prompt=""):
        if not prompt:
            prompt = self._with_guidance(CODE_AGENT_USER_PROMPT.format(
                research_report=context.research_report, sketch=json.dumps(context.sketch, ensure_ascii=False),
                design_guidelines=context.draft_guidelines))
        start = ("A partial module is already on disk. Use read_code to locate an exact insertion point."
                 if context.code_path.is_file() else
                 "Use write_code for a syntactically valid first portion containing state, fixtures and class declarations.")
        header = "\n\n# Writing the initial module in parts\n"
        return (prompt.partition(header)[0] + header + "Submit the implementation over several shorter responses "
                "so each call finishes quickly under high reasoning and avoids gateway timeouts. "
                + start + " Keep write_code compact (~300-450 lines for schema, fixtures, helpers and class skeleton), "
                "then use edit_code to add 3 to 4 tool methods per call within the existing edit budget. "
                "Preserve saved work. Finish only when all declared operations, rules and module exports work.")

    async def _drive(self, context: EnvGenContext) -> None:
        """Run bounded stages, including a final audit of the last written revision."""
        while context.iterations < context.config.max_iterations:
            state = context.state
            if state == EnvGenState.Terminated:
                return
            if context.judge_round >= getattr(context.config, "max_judge_rounds", 4):
                self.logger.logger.warning("Judge round limit reached; environment was not admitted")
                return # No repair or Draft revision can receive another audit.
            self.logger.logger.info(
                "🔄 Iter: %d | State: %s | Mode: %s | Member: %s",
                context.iterations, state.value, context.config.mode.name,
                getattr(context.config, "expected_name", None) or context.env_name or "-",
            )
            if state == EnvGenState.Researching: # Research and draft spend their own output retries, not this budget
                context.state = await self._enter(self.research, context, self.research_agent.name)
                continue
            elif state == EnvGenState.Drafting:
                context.state = await self._enter(self.draft, context, self.draft_agent.name)
                continue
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
            context.iterations += 1
        if context.state == EnvGenState.Judging and context.judge_round < getattr(context.config, "max_judge_rounds", 4):
            self.logger.logger.info("⚖️  Budget spent with an unjudged revision; running one last Judge round")
            context.state = await self._enter(
                self.judge, context, f"{self.judge_agent.name}:r{context.judge_round + 1}",
            )

    def _recover_precode_draft(self, context: EnvGenContext) -> None:
        """Recover a named Draft after a pre-Code outage, or recheck a prepared correction of a rejected member."""
        config = self.config
        if not (self._named_hpc4_stage("code") or self._named_hpc4_stage("draft")):
            return
        name = config.expected_name
        folder = config.report_folder / "environments" / name
        latest = max(folder.glob("*/judge.json"), key=lambda path: path.stat().st_mtime_ns, default=None)
        if latest is None:
            return
        try:
            report = json.loads(latest.read_bytes())
            correction = latest.with_name("source_correction.json")
            if correction.is_file() and report.get("outcome") == "judge_round_limit":
                self._load_named_correction(context, report, correction)
                if context.prepared_source is None:
                    self.logger.logger.warning("Supplied correction at %s did not match this failed source and scope", correction)
                return
            if (report.get("outcome") != "aborted" or report.get("registered") is not False or report.get("requested_name") != name
                    or report.get("env_name") != name or report.get("judge_rounds") != 0 or report.get("code_sha256")
                    or not report.get("reason", "").startswith("BadGatewayError:")):
                return
            origin = Path(report.get("resumed_draft_from") or latest)
            original = json.loads(origin.read_bytes()) if origin != latest else report
            sketch, guidelines = original["draft_sketch"], original["guidelines"]
            if sketch != report["draft_sketch"] or guidelines != report["guidelines"] or sketch["name"] != name:
                return
            research = Path(original["artifacts"]["research"]).read_text()
            if (not research or any("\x80" <= char <= "\x9f" for char in research)
                    or (context.research_report and context.research_report != research)):
                return  # Earlier relay captures may contain misdecoded UTF-8 in the source material.
            trace = json.loads(Path(original["agent_log"]).read_bytes())
            draft_prompt = self._with_guidance(DRAFT_AGENT_USER_PROMPT.format(research_report=research))
            if not any(turn.get("input") == draft_prompt for turn in trace.get("DraftAgent", [])):
                return
            turns = trace.get("ResearchAgent")
            if not turns and original.get("run_id"):
                # EcoGen passes the first attempt's complete study into the next member attempt.
                # That attempt records its own Draft, while the Research turn stays in the first log.
                for sibling in folder.glob("*/judge.json"):
                    if sibling == origin:
                        continue
                    prior = json.loads(sibling.read_bytes())
                    if (prior.get("run_id") != original["run_id"] or prior.get("requested_name") != name
                            or not (agent_log := prior.get("agent_log"))
                            or not (study := prior.get("artifacts", {}).get("research"))
                            or Path(study).read_text() != research):
                        continue
                    try:
                        turns = json.loads(Path(agent_log).read_bytes()).get("ResearchAgent")
                    except FileNotFoundError:
                        continue
                    if turns:
                        break
            if turns:
                turn = turns[-1]
                offline = OFFLINE_RESEARCH_NOTE.strip() in turn["system"]
                expected_system = get_research_agent_instructions(
                    RunContextWrapper(context=replace(context, offline_research=offline)), self.research_agent)
                # The library catalog may have grown; all directed inputs after it must still match.
                research_suffix = RESEARCH_AGENT_USER_PROMPT.split("{current_sketches}", 1)[1].format(
                    available_domains=", ".join(AVAILABLE_DOMAINS), environment_guidance=config.environment_guidance)
                assigned_prompt = (f"# Assigned Ecosystem Member\n{name}\n"
                                   "Its responsibility and shared workflow are already chosen; skip catalog/gap discovery.\n\n"
                                   "# User-Provided Guidance (If Any)\n"
                                   + (config.environment_guidance or "None"))
                if config.research_guidance:
                    guidance = "\n\nResearch guidance (source targets and questions):\n" + config.research_guidance
                    research_suffix += guidance
                    assigned_prompt += guidance
                if (turn["system"] != expected_system
                        or not (turn["input"] == assigned_prompt or turn["input"].endswith(research_suffix))):
                    return
            elif context.research_report == research:
                # 外层显式提供了同一份调研；上面已核对完整 Draft 输入，下面仍走原有草稿校验。
                offline = context.offline_research
            else:
                return
        except (OSError, ValueError, KeyError, IndexError, TypeError, SyntaxError):
            return  # An incomplete historical report cannot seed a fresh attempt.
        context.research_report, context.offline_research = research, offline
        context.saved_draft = {"sketch": sketch, "guidelines": guidelines}
        context.resumed_draft_from = str(origin)
        context.state = EnvGenState.Drafting
        self.logger.logger.info("Revalidating %s's settled Draft from %s after the initial Code gateway failure", name, origin)

    def _load_named_correction(self, context, report, path):
        """Take an explicitly supplied correction of this exact failed attempt into an ordinary fresh admission."""
        config = self.config
        note = json.loads(path.read_bytes())
        name = config.expected_name
        if (report.get("registered") is not False or not report.get("judge_rounds")
                or report.get("requested_name") != name or report.get("env_name") != name
                or note.get("operation_id") != report.get("operation_id") or note.get("environment_guidance") != config.environment_guidance
                or note.get("research_guidance") != config.research_guidance
                or note.get("handoffs") != list(config.handoff_contracts) or note.get("initial_time") != config.expected_initial_time):
            return
        before = Path(report["artifacts"]["source"]).read_bytes()
        after = Path(note["corrected_source"]).read_bytes()
        study = Path(report["artifacts"]["research"]).read_text()
        scope = note.get("changed_definitions")
        if (not isinstance(scope,list) or not scope or not all(isinstance(s,str) and s for s in scope)
                or not note.get("reason") or not isinstance(note.get("offline_research"),bool)
                or before == after or sha256_text(before.decode()) != report.get("code_sha256")
                or out_of_scope(before,after,set(scope),exact=True) or not study
                or (context.research_report and context.research_report != study)
                or not report["draft_sketch"] or report["draft_sketch"].get("name") != name):
            return
        context.research_report, context.offline_research = study, note["offline_research"]
        context.saved_draft = {"sketch":report["draft_sketch"],"guidelines":report["guidelines"]}
        context.prepared_source = after.decode()
        context.correction_from = str(path)
        context.state = EnvGenState.Drafting
        self.logger.logger.info("Revalidating %s's Draft and supplied correction from %s", name, path)

    async def gen(self, research_report: str = "", *, offline_research: bool = False) -> Optional[str]:
        """Build and admit one environment; a report from an earlier attempt skips research.

        Reuse offline provenance with the report. Afterwards `research_report`,
        `offline_research`, `contract_conflict` and `failure_reason` describe the attempt.
        """
        if self.revision_only:
            raise RuntimeError("A revision-only EnvGen supports revise(), not gen().")
        context = EnvGenContext(config=self.config, id=uuid4().hex, research_report=research_report,
                                offline_research=offline_research,
                                state=EnvGenState.Drafting if research_report else EnvGenState.Researching)
        self._recover_precode_draft(context)
        error = None
        exhausted = False
        try:
            await self._drive(context)
            exhausted = context.state != EnvGenState.Terminated
            if exhausted:
                self.logger.logger.error(
                    "❌ EnvGen exhausted its generation budget in state=%s (iterations=%d, judge_rounds=%d); environment was not admitted",
                    context.state.value, context.iterations, context.judge_round,
                )
        except Exception as exc:
            error = exc
            self.logger.logger.exception("❌ Pipeline aborted, saving generated artifacts and logs")
        finally:
            success = context.state == EnvGenState.Terminated
            outcome = ("admitted" if success else "contract_conflict"
                       if isinstance(error, ContractConflictError) else "judge_round_limit"
                       if exhausted and context.judge_round >= getattr(context.config, "max_judge_rounds", 4)
                       else "max_iterations" if exhausted else "aborted") # Cancelled runs abort too
            if error:
                reason = f"{type(error).__name__}: {error}"
            elif exhausted:
                reason = f"ended in state={context.state.value}"
                if context.judge_incomplete and context.judge_attempts:
                    reason += f"; latest audit: {context.judge_attempts[-1].get('error') or 'incomplete'}"
                elif context.verdict:
                    reason += f"; last verdict: {context.verdict.feedback}"
            else:
                reason = ""
            reason = reason[:REASON_CHARS]
            # A transport failure during Draft leaves the completed Research usable.
            interrupted_draft = (context.state == EnvGenState.Drafting and error is not None
                                 and provider_failure_kind(error) in ("provider", "rate_limit")
                                 and bool(context.research_report)
                                 and not _missing_research_sections(context.research_report, REPORT_SECTIONS[context.config.mode]))
            self.research_report = context.research_report if context.sketch or interrupted_draft else ""
            self.offline_research = context.offline_research if self.research_report else False
            self.contract_conflict = isinstance(error, ContractConflictError)
            self.member_cases_used = context.member_cases_used
            self.failure_reason = reason
            active_interrupt = sys.exc_info()[1]
            try:
                await self.terminate(context, success=success, outcome=outcome, reason=reason)
            except BaseException:
                if active_interrupt is None:
                    raise
                self.logger.logger.exception("Termination cleanup failed; preserving primary %s.", type(active_interrupt).__name__)
        return (context.env_name or context.id) if success else None
