import asyncio
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.utils.decorator import retry
from src.utils.diff import unified_text_diff
from src.utils.parser import to_bool
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch,
    write_code, edit_code, read_code,
)
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT, CODE_REVISE_PROMPT,
    AGENT_JUDGE_USER_PROMPT, AGENT_REJUDGE_USER_PROMPT, AGENT_JUDGE_PROMPT,
    SEED_AGENT_PROMPT, SEED_AGENT_USER_PROMPT, SEED_REJECTED_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_agent_judge_instructions,
)
from src.gen.env_gen.state import (
    ChecklistItem, Seed, Verdict,
    expected_checklist_ids, open_checklist_ids, parse_checklist, render_checklist, render_guidelines,
)
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import validate_env_file
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)

_REGISTRY_LOCK = asyncio.Lock()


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
    seed_model: str = "deepseek"
    judge_model: str = "deepseek"
    code_max_tokens: int = 262144
    judge_max_tokens: int = 65536

    # Pipeline Configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_agent_turns: int = 15
    mode: EnvGenMode = EnvGenMode.Real

    # Draft Configuration
    max_tools: int = 30
    max_guidelines: int = 15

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
    judge_user_prompt: str = ""
    judge_round: int = 0
    seed: Optional[Seed] = None

    @property
    def draft_guidelines(self) -> Optional[str]:
        """Render guidelines with [G*], or None if there are none."""
        return render_guidelines(self.guidelines)


class EnvGen(Gen):
    def __init__(self, config: EnvGenConfig):
        self.tool_manager = ToolManager(check_behavior=False)
        super().__init__(config)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.research_model = self._load_model(self.config.research_model)
        self.draft_model = self._load_model(self.config.draft_model, replay_reasoning=False)
        self.code_model = self._load_model(self.config.code_model, replay_reasoning=False)
        self.seed_model = self._load_model(self.config.seed_model, replay_reasoning=False)
        self.judge_model = self._load_model(self.config.judge_model)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.research_agent = Agent(
            name="ResearchAgent",
            model=self.research_model,
            model_settings=self.model_settings,
            instructions=get_research_agent_instructions,
            tools=[search, batch_search, extract, get_sub_domains, read_sketch],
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
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
            model_settings=self.model_settings,
            instructions=SEED_AGENT_PROMPT,
        )
        self.judge_agent = Agent(
            name="JudgeAgent",
            model=self.judge_model,
            model_settings=self._load_model_setting(max_tokens=self.config.judge_max_tokens),
            instructions=get_agent_judge_instructions,
        )

    @retry("seed_agent")
    async def _seed_config(self, context: EnvGenContext, *, sub_id: str) -> Seed:
        """Generate and validate one scenario-grounded initial config; return a fresh Seed."""
        # Prepare session and prompt
        env_name = context.env_name
        agent = self.seed_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            description = context.sketch.get("description") or context.research_report or env_name
            prompt = SEED_AGENT_USER_PROMPT.format(
                env_name=env_name,
                description=description,
                code=context.code,
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the generated config against the env's Pydantic schema
        assert "state" in output_json, "Your final output must include the XML tag <state></state>."
        config = output_json["state"]
        result = self.tool_manager.validate_config(env_name, config)
        assert result.startswith("Successfully"), result
        return Seed(state=config)

    @retry("judge_agent")
    async def _judge_one(self, context: EnvGenContext, *, seed: Seed, sub_id: str) -> Verdict:
        """Run one agent-as-judge pass over the seeded world; return its verdict and feedback."""
        env_name = context.env_name
        agent = self.judge_agent
        client_id = f"{env_name}-{context.id}-judge"

        def call_tool(tc) -> str:
            if client_id not in self.tool_manager._clients:
                self.tool_manager.get_or_create_client(client_id, seed.state)
            return self.tool_manager.call_tool(client_id, tc.name, tc.arguments)

        # Prepare session and prompt
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            prompt = AGENT_JUDGE_USER_PROMPT.format(
                code=context.code,
                state=json.dumps(seed.state, ensure_ascii=False, indent=2),
                description=context.sketch.get("description", ""),
                domain=context.sketch.get("domain", ""),
                guidelines=context.draft_guidelines,
            )
            context.judge_user_prompt = prompt

        # Start the tool agentic loop
        trajectory = [{"role": "user", "content": prompt}]
        output_json: Dict[str, Any] = {}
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
                if prompt is None:
                    break
                step += 1
            else:
                output_json = await self._finalize(
                    trajectory, agent, prompt,
                    session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
        finally:
            self.logger.flush_run(context.id, sub_id)

        # Validate the agent output
        assert "checklist" in output_json, "Your final output must include the XML tag <checklist></checklist>."
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        checklist = output_json["checklist"]
        items = parse_checklist(checklist)
        assert items, "The <checklist> block must contain `[ID] PASS | FAIL | UNTESTED | N/A — evidence` lines."

        # Auto-fill unreported items as UNTESTED instead of rejecting the whole pass
        for item_id in expected_checklist_ids(len(context.guidelines)):
            items.setdefault(item_id, ChecklistItem(item_id, "UNTESTED", "Not reported and tested."))

        # Acceptance requires the reported decision AND an all-PASS/N-A checklist; never trust the tag alone
        reported = to_bool(output_json["decision"])
        derived = all(item.status in ("PASS", "N/A") for item in items.values())
        decision = reported and derived
        if reported != derived:
            self.logger.logger.warning(
                "⚖️ Judge decision mismatch: reported=%s derived=%s (open: %s)",
                reported, derived, ", ".join(open_checklist_ids(items)),
            )

        feedback = ""
        if not decision:
            feedback = output_json.get("feedback", "")
            if reported:  # decision overridden, so no judge feedback exists; synthesize it from open items
                feedback = feedback or "Unresolved checklist items:\n" + render_checklist(
                    {item_id: items[item_id] for item_id in open_checklist_ids(items)}
                )
            assert feedback, "Your final output must include the XML tag <feedback></feedback> when decision is false."

        target = str(output_json.get("target", "code")).strip().lower()
        return Verdict(
            decision=decision,
            feedback=feedback,
            target=target if target == "database" else "code",
            checklist=checklist,
            items=items,
            trajectory=trajectory,
        )

    @retry("research_agent")
    async def research(self, context: EnvGenContext) -> EnvGenState:
        """Analyze current environments, research a direction, and produce a comprehensive report."""
        # Prepare session and prompt
        agent = self.research_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            current_sketches = load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder)
            available_domains = ", ".join(AVAILABLE_DOMAINS)
            prompt = RESEARCH_AGENT_USER_PROMPT.format(
                current_sketches=current_sketches,
                available_domains=available_domains,
                user_guidence=context.config.user_guidance or "None",
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the agent output
        assert "research_report" in output_json, "Your final output must include the XML tag <research_report></research_report>."
        context.research_report = output_json["research_report"]
        return EnvGenState.Drafting

    @retry("draft_agent")
    async def draft(self, context: EnvGenContext) -> EnvGenState:
        """Generate a sketch from the research report."""
        research_report = context.research_report
        if not research_report:
            return EnvGenState.Researching

        # Prepare session and prompt
        agent = self.draft_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            prompt = DRAFT_AGENT_USER_PROMPT.format(research_report=research_report)

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the agent output
        assert "sketch" in output_json, "Your final output must include the XML tag <sketch></sketch>."
        context.sketch = output_json["sketch"]
        context.env_name = context.sketch["name"]

        tools = context.sketch.get("tools") or []
        assert len(tools) <= self.config.max_tools * 1.2, (
            f"Too many tools ({len(tools)} > {self.config.max_tools}). "
            "Keep the coherent core workflow and cut peripheral endpoints (admin variants, bulk mirrors of single-item tools, thin per-field getters). "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )

        guidelines = output_json.get("guidelines", [])
        assert isinstance(guidelines, list) and all(isinstance(g, str) for g in guidelines), (
            "The guidelines must be a valid JSON array."
        )
        assert len(guidelines) <= self.config.max_guidelines * 1.2, (
            f"Too many guidelines ({len(guidelines)} > {self.config.max_guidelines}). "
            "Merge behaviors shared by several tools into one family-level statement and keep only the highest-value rules. "
            "Reissue BOTH the <sketch> and <guidelines> blocks."
        )
        context.guidelines = guidelines
        return EnvGenState.Coding

    @retry("code_agent")
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate or revise the environment code (schema + tool class) from the sketch."""
        # Prepare session and prompt
        agent = self.code_agent
        code_path = self.config.temp_folder / f"{context.env_name}_code.py"
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            prompt = CODE_AGENT_USER_PROMPT.format(
                research_report=context.research_report,
                sketch=json.dumps(context.sketch, ensure_ascii=False, indent=2),
                design_guidelines=context.draft_guidelines,
            )

        # Reset tool-call budget
        context.tool_calls = {}

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the code implementation
        assert code_path.exists(), "You must call `write_code` with the complete implementation."
        env_name = context.env_name
        validate_env_file(env_name, str(code_path))

        new_code = code_path.read_text(encoding="utf-8")
        if new_code != context.code:
            # Register a live server
            self.tool_manager.register_server(env_name, str(code_path))
            context.code = new_code

        return EnvGenState.Judging

    async def judge(self, context: EnvGenContext) -> EnvGenState:
        """Judge the code with the agent-as-judge over a live seeded world."""
        if not context.code:
            return EnvGenState.Coding

        # Build the judge system prompt
        env_name = context.env_name
        tools = self.tool_manager.filter_tools([env_name])
        context.judge_prompt = self.template.build_system(AGENT_JUDGE_PROMPT, tools)

        # Seed the scenario and state
        client_id = f"{env_name}-{context.id}-judge"
        seed = context.seed
        defect = seed.defect if seed else ""
        reseed = (
            seed is None or defect or self.tool_manager.validate_config(env_name, seed.state).startswith("Fail")
        )
        if reseed:
            seed = await self._seed_config(context, sub_id=self.seed_agent.name)
            self.tool_manager.close_client(client_id)
            context.seed = seed

        context.judge_round += 1
        judge_sub_id = f"{self.judge_agent.name}:r{context.judge_round}"

        # Rejudge: carry the prior verdict into a fresh judge session by prompt (world resets to the seed)
        rejudge = seed.verdict is not None and not reseed
        if rejudge:
            diff = unified_text_diff(context.code_prev, context.code) or "No textual change to the implementation this round."
            rejudge_prompt = AGENT_REJUDGE_USER_PROMPT.format(
                domain=context.sketch.get("domain", ""),
                description=context.sketch.get("description", ""),
                code=context.code,
                diff=diff,
                guidelines=context.draft_guidelines,
                state=json.dumps(seed.state, ensure_ascii=False, indent=2),
                checklist=render_checklist(seed.verdict.items) or seed.verdict.checklist,
                feedback=seed.verdict.feedback or "None recorded.",
            )
            self.context_manager.set_prompt(
                id=context.id, sub_id=judge_sub_id, new_prompt=rejudge_prompt,
            )
            context.judge_user_prompt = rejudge_prompt

        # Run the agent-as-judge
        verdict = await self._judge_one(context, seed=seed, sub_id=judge_sub_id)

        # Log PASS-to-FAIL flips: churn from fresh judge eyes rather than the code revision
        prior_items = seed.verdict.items if seed.verdict else {}
        flips = [i for i, item in verdict.items.items() if item.status == "FAIL" and prior_items.get(i) and prior_items[i].status == "PASS"]
        if flips:
            self.logger.logger.warning("🔁 PASS→FAIL churn on: %s", ", ".join(flips))

        seed.full_trajectory.extend(verdict.trajectory)
        seed.verdict = verdict

        # Refresh the judge session every verdict; findings carry forward only via the rejudge prompt
        self.context_manager.close_session(id=context.id, sub_id=judge_sub_id)

        # Judge pass
        if verdict.decision:
            return EnvGenState.Terminated

        # Route to seed agent
        if verdict.target == "database":
            seed.defect = verdict.feedback
            self.context_manager.set_prompt(
                id=context.id,
                sub_id=self.seed_agent.name,
                new_prompt=SEED_REJECTED_PROMPT.format(defect=verdict.feedback),
            )
            return EnvGenState.Judging

        # Route to code agent
        context.code_prev = context.code
        self.tool_manager.close_client(client_id)
        self.context_manager.close_session(id=context.id, sub_id=self.code_agent.name)
        self.context_manager.set_prompt(
            id=context.id,
            sub_id=self.code_agent.name,
            new_prompt=CODE_REVISE_PROMPT.format(
                code=context.code,
                design_guidelines=context.draft_guidelines,
                feedback=verdict.feedback,
            ),
        )
        return EnvGenState.Coding

    async def terminate(self, context: EnvGenContext, success: bool = False) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.env_name or context.id
        report_path = self.config.research_folder / f"{env_name}.md"
        sketch_path = self.config.sketch_folder / f"{env_name}.json"
        tool_path = self.config.tool_folder / f"{env_name}.py"
        judge_path = self.config.judge_folder / f"{env_name}.json"

        # 1. Save artifacts
        if context.research_report and context.env_name:
            report_path.write_text(context.research_report, encoding="utf-8")
            self.logger.logger.info("✅ Research report saved to %s", report_path)
        elif context.research_report:
            # Pipeline died before Draft named the env (context.env_name still empty).
            # Skip writing under research_folder — a report keyed by context.id can never
            # be matched back to an intended env name, so it would just be dead clutter.
            self.logger.logger.warning(
                "⏭️  Dropping research report for run %s: pipeline ended before an env name was assigned",
                context.id,
            )

        if context.sketch:
            sketch_path.write_text(
                json.dumps(context.sketch, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("✅ Sketch saved to %s", sketch_path)

        if context.code:
            tool_path.write_text(context.code, encoding="utf-8")
            self.logger.logger.info("✅ Tool saved to %s", tool_path)

        if context.seed:
            seed = context.seed
            payload = {
                "env_name": env_name,
                "registered": success,
                "guidelines": context.guidelines,
                "scenarios": [
                    {
                        "scenario": seed.scenario,
                        "schema": seed.state,
                        "checklist": seed.verdict.checklist if seed.verdict else "",
                        "checklist_items": [vars(item) for item in seed.verdict.items.values()] if seed.verdict else [],
                        "trajectory": seed.full_trajectory,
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
                    "version": "v2",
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
        except Exception:
            self.logger.logger.exception("❌ Pipeline aborted, saving generated artifacts and logs")
        finally:
            success = state == EnvGenState.Terminated
            await self.terminate(context, success=success)
        return (context.env_name or context.id) if success else None
