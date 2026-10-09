import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.diff import unified_text_diff
from src.gen.evidence import last_payload
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch, web_tools,
    write_code, edit_code, read_code,
)
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT, CODE_REVISE_PROMPT,
    AGENT_JUDGE_USER_PROMPT, AGENT_REJUDGE_USER_PROMPT, AGENT_JUDGE_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_agent_judge_instructions,
)
from src.gen.env_gen.state import (
    JudgeEvidenceError, Verdict,
    expected_checklist_ids, render_guidelines,
    validate_judge_output, verdict_artifact,
)
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import ToolValidationError, validate_env_file
from src.tools.world_author import validate_authoring_compatibility
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_from_config
from src.utils.tool_result import is_tool_error
from src.utils.parser import to_JSON, strip_code_fences

load_dotenv()
set_tracing_disabled(True)

_REGISTRY_LOCK = asyncio.Lock()
MIN_REPORT_CHARS = 2000 # A real report specifies every entity and tool; stalling prose is shorter


def _json_hash(value: dict) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _tool_outcome(result: str) -> str:
    """Classify completed behavior as success, not necessarily a positive domain status."""
    if result.startswith("Error calling "):
        return "error"
    if is_tool_error(result):
        return "rejected"
    return "success"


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


@dataclass
class EnvGenConfig(GenConfig):
    # Model Configuration
    research_model: str = "deepseek"
    draft_model: str = "deepseek"
    code_model: str = "deepseek"
    judge_model: str = "deepseek"
    code_max_tokens: int = 262144
    judge_max_tokens: int = 65536

    # Pipeline Configuration
    max_iterations: int = 20
    mode: EnvGenMode = EnvGenMode.Real

    # Draft Configuration
    max_tools: int = 30
    max_guidelines: int = 10

    # Judge Configuration
    max_interaction_steps: int = 100

    # File Management
    temp_folder: str = "envs/temp"
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    tool_folder: str = "envs/tools"
    judge_folder: str = "envs/judges"
    environment_config_path: str = "configs/environment_config.json"

    # Extra Info
    user_guidance: Optional[str] = None
    expected_name: Optional[str] = None # Ecosystem builds must not publish a different system

    def __post_init__(self):
        super().__post_init__()

        self.temp_folder = Path(self.temp_folder)
        self.research_folder = Path(self.research_folder)
        self.sketch_folder = Path(self.sketch_folder)
        self.tool_folder = Path(self.tool_folder)
        self.judge_folder = Path(self.judge_folder)
        self.environment_config_path = Path(self.environment_config_path)

        self.temp_folder.mkdir(parents=True, exist_ok=True)
        self.research_folder.mkdir(parents=True, exist_ok=True)
        self.sketch_folder.mkdir(parents=True, exist_ok=True)
        self.tool_folder.mkdir(parents=True, exist_ok=True)
        self.judge_folder.mkdir(parents=True, exist_ok=True)
        self.environment_config_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.environment_config_path.exists():
            self.environment_config_path.write_text("{}", encoding="utf-8")

        self.mode = EnvGenMode(self.mode) if isinstance(self.mode, str) else self.mode


@dataclass
class EnvGenContext:
    """Context during environment generation."""
    config: EnvGenConfig
    id: str

    # Research & Draft
    research_report: str = ""
    sketch: dict = field(default_factory=dict)
    env_name: str = ""
    guidelines: List[str] = field(default_factory=list)

    # Code
    code: str = ""
    code_prev: str = ""
    tool_calls: Dict[str, int] = field(default_factory=dict)

    # Judge
    judge_prompt: str = ""
    judge_round: int = 0
    default_state: dict = field(default_factory=dict)
    judge_attempts: List[Dict[str, Any]] = field(default_factory=list)
    verdict: Optional[Verdict] = None

    @property
    def draft_guidelines(self) -> Optional[str]:
        """Render guidelines with [G*], or None if there are none."""
        return render_guidelines(self.guidelines)


class EnvGen(Gen):
    def __init__(self, config: EnvGenConfig):
        self.tool_manager = ToolManager(check_determinism=False)
        super().__init__(config)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.research_model = self._load_model(self.config.research_model)
        self.draft_model = self._load_model(self.config.draft_model, replay_reasoning=False)
        self.code_model = self._load_model(self.config.code_model, replay_reasoning=False)
        self.judge_model = self._load_model(self.config.judge_model)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.research_agent = Agent(
            name="ResearchAgent",
            model=self.research_model,
            model_settings=self.model_settings,
            instructions=get_research_agent_instructions,
            tools=[*web_tools(search, batch_search, extract, get_sub_domains), read_sketch],
        )
        self.draft_agent = Agent(
            name="DraftAgent",
            model=self.draft_model,
            model_settings=self.model_settings,
            instructions=get_draft_agent_instructions,
        )
        self.code_agent = Agent(
            name="CodeAgent",
            model=self.code_model,
            model_settings=self._load_model_setting(max_tokens=self.config.code_max_tokens),
            instructions=CODE_AGENT_PROMPT,
            tools=[write_code, edit_code, read_code],
        )
        self.judge_agent = Agent(
            name="JudgeAgent",
            model=self.judge_model,
            model_settings=self._load_model_setting(max_tokens=self.config.judge_max_tokens),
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
        code_hash = hashlib.sha256(context.code.encode("utf-8")).hexdigest()
        default_state_hash = _json_hash(state)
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
                current_state_hash = _json_hash(
                    self.tool_manager.get_config(client_id)
                )
            before_hash = current_state_hash
            result = self.tool_manager.call_tool(client_id, tc.name, tc.arguments)
            after = self.tool_manager.get_config(client_id)
            after_hash = _json_hash(after)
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

        def validate_output(output: Dict[str, Any]) -> Verdict:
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
                )
            except JudgeEvidenceError as exc:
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
                    f"[{item_id}] {items[item_id]['feedback']}"
                    for item_id in exc.failures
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
        trajectory.append({"role": "user", "content": prompt})

        # Run the tool agentic loop
        step = 0
        self.logger.reset_run(context.id, sub_id, agent)
        try:
            while step < self.config.max_interaction_steps:
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                reasoning_content = output_json["reasoning_content"]
                prompt, _ = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
                step += 1
                if prompt:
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
            else:
                output_json = await self._finalize(
                    trajectory, agent, prompt,
                    session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
                verdict = validate_output(output_json)
                record_attempt(True, "")
                return verdict
        except Exception as exc:
            record_attempt(False, repr(exc))
            raise
        finally:
            self.tool_manager.close_client(client_id)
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
                user_guidence=context.config.user_guidance or "None",
            )

        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context,
            tags=("research_report",), build_prompt=build_prompt,
        )
        # The last block is the report; an unclosed prose mention of the tag also parses, so check its body
        report = last_payload(output_json["research_report"])
        assert (isinstance(report, str) and len(report) >= MIN_REPORT_CHARS
                and all(section in report.lower() for section in ("entities", "tools"))), (
            "Your output has no research report: write the full report, with its numbered sections (Direction, "
            "Overview, Entities, Tools, State & Rules, Reference Data, Response Examples), between "
            "<research_report> and </research_report>."
        )
        context.research_report = report
        return EnvGenState.Drafting

    @retry("draft_agent", fresh_session=True)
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

        # Validate the agent output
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
            f"Too many tools ({len(tools)} > {self.config.max_tools}). "
            "Keep the coherent core workflow and cut peripheral endpoints (admin variants, bulk mirrors of single-item tools, thin per-field getters). "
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
        guidance = getattr(self.config, "user_guidance", None)
        return f"# Requested Scope and Ownership\n{guidance}\n\n{prompt}" if guidance else prompt

    @retry("code_agent")
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate or revise the environment code (schema + tool class) from the sketch."""
        agent = self.code_agent
        code_path = self.config.temp_folder / f"{context.env_name}_code.py"

        def build_prompt() -> str:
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

        # Validate the code implementation
        assert code_path.exists(), "You must call `write_code` with the complete implementation."
        env_name = context.env_name
        # Retain the candidate in context before validation so bounded repair
        # receives the actual rejected source, not the previous revision.
        candidate_code = code_path.read_text(encoding="utf-8")
        # code_prev remains the last judged revision, not an invalid retry draft.
        # Rejudge's carried evidence must be compared against that exact revision.
        context.code = candidate_code
        try:
            validate_env_file(
                env_name,
                str(code_path),
                max_tools=int(self.config.max_tools * 1.2),
            )
        except (ToolValidationError, SyntaxError) as exc:
            # Code validation is model-correctable only when the validator has
            # concrete contract feedback. Import/filesystem failures remain
            # outside the retry path.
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

        return EnvGenState.Judging

    def _route_code_revision(
        self,
        context: EnvGenContext,
        feedback: str,
        *,
        client_id: Optional[str] = None,
    ) -> EnvGenState:
        """Send an implementation defect back to CodeAgent."""
        context.code_prev = context.code
        if client_id is not None:
            self.tool_manager.close_client(client_id)
        self.context_manager.close_session(id=context.id, sub_id=self.code_agent.name)
        self.context_manager.set_prompt(
            id=context.id,
            sub_id=self.code_agent.name,
            new_prompt=self._with_guidance(CODE_REVISE_PROMPT.format(
                code=context.code,
                design_guidelines=context.draft_guidelines,
                feedback=feedback,
            )),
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
            return self._route_code_revision(context, feedback)
        context.judge_round += 1
        judge_sub_id = f"{self.judge_agent.name}:r{context.judge_round}"

        # Judge or Rejudge
        verdict = await self._judge_one(
            context,
            state=default_state,
            sub_id=judge_sub_id,
            expected_tools=[schema["function"]["name"] for schema in tools],
        )

        context.default_state = default_state
        context.verdict = verdict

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

    async def terminate(self, context: EnvGenContext, success: bool = False) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.env_name or context.id
        report_path = self.config.research_folder / f"{env_name}.md"
        sketch_path = self.config.sketch_folder / f"{env_name}.json"
        tool_path = self.config.tool_folder / f"{env_name}.py"
        judge_path = self.config.judge_folder / f"{env_name}.json"

        # 1. Save artifacts. A rejected run never overwrites the bundle a registered name may already point to
        publish = success or not tool_path.exists()
        if not publish:
            self.logger.logger.warning("⏭️  Rejected %s keeps the existing artifacts at %s", env_name, tool_path)

        if context.research_report and context.env_name and publish:
            report_path.write_text(context.research_report, encoding="utf-8")
            self.logger.logger.info("✅ Research report saved to %s", report_path)
        elif context.research_report and not context.env_name:
            # Pipeline died before Draft named the env (context.env_name still empty).
            # Skip writing under research_folder — a report keyed by context.id can never
            # be matched back to an intended env name, so it would just be dead clutter.
            self.logger.logger.warning(
                "⏭️  Dropping research report for run %s: pipeline ended before an env name was assigned",
                context.id,
            )

        if context.sketch and publish:
            sketch_path.write_text(
                json.dumps(context.sketch, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("✅ Sketch saved to %s", sketch_path)

        if context.code and publish:
            tool_path.write_text(context.code, encoding="utf-8")
            self.logger.logger.info("✅ Tool saved to %s", tool_path)
        elif context.code and not success:
            diagnostic_path = self.config.research_folder / (
                f"{env_name}.rejected.{context.id}.py"
            )
            diagnostic_path.write_text(context.code, encoding="utf-8")
            self.logger.logger.info("🧪 Rejected tool candidate saved to %s", diagnostic_path)

        if (context.verdict or context.default_state) and publish:
            payload = {
                "env_name": env_name,
                "registered": success,
                "guidelines": context.guidelines,
                "scenarios": [
                    {
                        "schema": context.default_state,
                        **verdict_artifact(context.verdict),
                        "attempts": context.judge_attempts,
                    }
                ],
            }
            judge_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            self.logger.logger.info("✅ Judge artifacts saved to %s", judge_path)

        # 2. On success, register the environment in the config with lock
        if success:
            config_path = self.config.environment_config_path
            async with _REGISTRY_LOCK:
                try:
                    registry = json.loads(config_path.read_text(encoding="utf-8"))
                    if not isinstance(registry, dict):
                        registry = {}
                except (json.JSONDecodeError, OSError):
                    registry = {}
                registry[env_name] = {
                    "mode": self.config.mode.value,
                    "version": "v3",
                    "path": tool_path.as_posix(),
                }
                config_path.write_text(
                    json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            self.logger.logger.info("📒 Registered %s in %s", env_name, config_path)

        # 3. Clean up temp files
        self.tool_manager.unregister_server(env_name)
        (self.config.temp_folder / f"{env_name}_code.py").unlink(missing_ok=True)

        # 4. Dump log
        await self.dump_log(context.id, env_name)

        # 5. Close sessions
        self.context_manager.close_session(context.id)

    async def gen(self, **overrides) -> Optional[str]:
        context = EnvGenContext(config=self._replace_config(**overrides), id=uuid4().hex)

        state = EnvGenState.Researching
        try:
            for iteration in range(self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s | Mode: %s", iteration, state.value, context.config.mode.name)

                if state == EnvGenState.Researching:
                    state = await self.research(context)
                elif state == EnvGenState.Drafting:
                    state = await self.draft(context)
                elif state == EnvGenState.Coding:
                    state = await self.code(context)
                elif state == EnvGenState.Judging:
                    state = await self.judge(context)
                elif state == EnvGenState.Terminated:
                    break
            else:
                # Reaching the iteration ceiling is a distinct pipeline outcome
                # from a Judge rejection or an exception. Record it explicitly so
                # the final run log explains why no environment was registered.
                self.logger.logger.error(
                    "❌ EnvGen exhausted max_iterations=%d in state=%s; environment was not admitted",
                    self.config.max_iterations,
                    state.value,
                )
        except Exception:
            self.logger.logger.exception("❌ Pipeline aborted, saving generated artifacts and logs")
        finally:
            success = state == EnvGenState.Terminated
            await self.terminate(context, success=success)
        return (context.env_name or context.id) if success else None
