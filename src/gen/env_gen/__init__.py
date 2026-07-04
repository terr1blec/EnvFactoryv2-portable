import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.utils.code import get_namespace
from src.utils.decorator import retry
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch, write_code, inspect_code, edit_code, write_test, execute_test,
)
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT,
    PATCH_CODE_AGENT_PROMPT, PATCH_CODE_AGENT_USER_PROMPT,
    BASIC_RUBRICS,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
    TEST_AGENT_PROMPT, TEST_AGENT_USER_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
)
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)


class EnvGenState(Enum):
    Researching = "research"
    Drafting = "draft"
    Coding = "code"
    Evaluating = "evaluate"
    Testing = "test"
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
    code_model: str = "deepseek-pro"
    evaluate_model: str = "deepseek"
    test_model: str = "deepseek"

    # Pipeline Configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_agent_turns: int = 15
    enable_patch_code_agent: bool = False
    mode: EnvGenMode = EnvGenMode.Real

    # File Management
    temp_folder: str = "envs/temp"
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    tool_folder: str = "envs/tools"
    environment_config_path: str = "config/environment_config.json"

    # Extra Info
    research_guidance: str = None
    draft_guidance: str = None

    def __post_init__(self):
        super().__post_init__()

        self.temp_folder = Path(self.temp_folder)
        self.research_folder = Path(self.research_folder)
        self.sketch_folder = Path(self.sketch_folder)
        self.tool_folder = Path(self.tool_folder)
        self.environment_config_path = Path(self.environment_config_path)

        self.temp_folder.mkdir(parents=True, exist_ok=True)
        self.research_folder.mkdir(parents=True, exist_ok=True)
        self.sketch_folder.mkdir(parents=True, exist_ok=True)
        self.tool_folder.mkdir(parents=True, exist_ok=True)
        self.environment_config_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.environment_config_path.exists():
            self.environment_config_path.write_text("{}", encoding="utf-8")

        self.mode = EnvGenMode(self.mode) if isinstance(self.mode, str) else self.mode


@dataclass
class EnvGenContext:
    """Context during environment generation."""
    config: EnvGenConfig
    id: str
    extra_info: Dict[str, Any] = field(default_factory=dict)


class EnvGen(Gen):
    def __init__(self, config: EnvGenConfig):
        super().__init__(config)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.research_model = self._load_model(self.config.research_model)
        self.draft_model = self._load_model(self.config.draft_model)
        self.code_model = self._load_model(self.config.code_model)
        self.evaluate_model = self._load_model(self.config.evaluate_model)
        self.test_model = self._load_model(self.config.test_model)
        self.model_settings = self._load_model_setting()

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
            model_settings=self.model_settings,
            instructions=CODE_AGENT_PROMPT,
            tools=[write_code],
        )
        self.patch_code_agent = Agent(
            name="PatchCodeAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=PATCH_CODE_AGENT_PROMPT,
            tools=[inspect_code, edit_code],
        )
        self.evaluate_agent = Agent(
            name="EvaluateAgent",
            model=self.evaluate_model,
            model_settings=self.model_settings,
            instructions=EVALUATE_AGENT_PROMPT,
        )
        self.test_agent = Agent(
            name="TestAgent",
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=TEST_AGENT_PROMPT,
            tools=[write_test, execute_test],
        )

    @retry("research_agent")
    async def research(self, context: EnvGenContext) -> EnvGenState:
        """Analyze current environments, research a direction, and produce a comprehensive report."""
        # Prepare session and prompt
        agent = self.research_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            current_sketches = load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder)
            available_domains = ", ".join(AVAILABLE_DOMAINS)
            prompt = RESEARCH_AGENT_USER_PROMPT.format(
                current_sketches=current_sketches,
                available_domains=available_domains,
                user_guidence=context.config.research_guidance or "None",
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="research", agent=agent, output=output)

        # Validate the agent output
        assert "research_report" in output_json, "Your final output must include the XML tag <research_report></research_report>."
        research_report = output_json["research_report"]
        context.extra_info["research_report"] = research_report
        return EnvGenState.Drafting

    @retry("draft_agent")
    async def draft(self, context: EnvGenContext) -> EnvGenState:
        """Generate a sketch from the research report."""
        research_report = context.extra_info.get("research_report")
        if not research_report:
            return EnvGenState.Researching

        # Prepare session and prompt
        agent = self.draft_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = DRAFT_AGENT_USER_PROMPT.format(research_report=research_report)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="draft", agent=agent, output=output)

        # Validate the agent output
        assert "sketch" in output_json, "Your final output must include the XML tag <sketch></sketch>."
        sketch = output_json["sketch"]
        env_name = sketch["name"]
        rubrics = output_json.get("rubrics", [])

        context.extra_info["sketch"] = sketch
        context.extra_info["env_name"] = env_name
        context.extra_info["rubrics"] = rubrics
        return EnvGenState.Coding

    def _get_code_prompt(self, context: EnvGenContext, feedback: str | None = None) -> str:
        sketch = json.dumps(context.extra_info["sketch"], ensure_ascii=False, indent=2)
        rubrics = context.extra_info["rubrics"]
        prompt = CODE_AGENT_USER_PROMPT.format(
            sketch=sketch,
            design_guidelines="\n".join(rubrics),
        )
        if feedback:
            prompt += f"\n\n# Latest Feedback\n{feedback.strip()}\n"
        return prompt

    def _validate_code_path(self, code_path: Path) -> str:
        assert code_path.exists(), "You must call `write_code` with the complete implementation."
        code = code_path.read_text(encoding="utf-8")
        namespace = get_namespace(code)
        assert "DATABASE_SCHEMA" in namespace, "Please define `DATABASE_SCHEMA = [Model1, Model2, ...]` in the end of code."
        assert "TOOL_CLASS" in namespace, "Please define `TOOL_CLASS = EnvName` in the end of code."
        errors = ToolManager.validate_server(namespace["TOOL_CLASS"])
        assert not errors, ("Fail to validate the implemented code:\n" + "\n".join(errors))
        return code

    async def _patch_code(self, context: EnvGenContext, code_path: Path, feedback: str) -> None:
        agent = self.patch_code_agent
        before = code_path.read_text(encoding="utf-8")
        self.context_manager.clear_prompt(agent=agent.name, id=context.id)
        self.context_manager.reset_session(agent=agent.name, id=context.id)
        session = self.context_manager.get_session(agent=agent.name, id=context.id)

        sketch = json.dumps(context.extra_info["sketch"], ensure_ascii=False, indent=2)
        rubrics = context.extra_info["rubrics"]
        prompt = PATCH_CODE_AGENT_USER_PROMPT.format(
            sketch=sketch,
            design_guidelines="\n".join(rubrics),
            feedback=feedback.strip(),
        )

        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        await self.log(id=context.id, sub_id="patch_code", agent=agent, output=output)

        after = code_path.read_text(encoding="utf-8")
        assert after != before, "PatchCodeAgent did not modify the implementation."

    @retry("code_agent")
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate the full environment code (schema + tool class) from the sketch."""
        # Prepare session and prompt
        agent = self.code_agent
        code_path = self.config.temp_folder / f"{context.extra_info['env_name']}_code.py"
        feedback = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        self.context_manager.clear_prompt(agent=agent.name, id=context.id)

        if self.config.enable_patch_code_agent and feedback and code_path.exists():
            try:
                await self._patch_code(context, code_path, feedback)
                context.extra_info["code"] = self._validate_code_path(code_path)
                return EnvGenState.Evaluating
            except Exception as e:
                self.logger.logger.warning(
                    "PatchCodeAgent failed; falling back to full CodeAgent regeneration: %r", e
                )
                feedback = (
                    f"{feedback.strip()}\n\n"
                    f"Patch attempt failed, so regenerate the full implementation. Patch error: {repr(e)}"
                )

        self.context_manager.reset_session(agent=agent.name, id=context.id)
        session = self.context_manager.get_session(agent=agent.name, id=context.id)

        prompt = self._get_code_prompt(context, feedback)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        await self.log(id=context.id, sub_id="code", agent=agent, output=output)

        # Validate the code implementation
        context.extra_info["code"] = self._validate_code_path(code_path)
        return EnvGenState.Evaluating

    @retry("evaluate_agent")
    async def evaluate(self, context: EnvGenContext) -> EnvGenState:
        """Evaluate the generated code against rubrics and requirements."""
        code = context.extra_info.get("code")
        if not code:
            return EnvGenState.Coding

        # Prepare session and prompt
        agent = self.evaluate_agent
        self.context_manager.clear_prompt(agent=agent.name, id=context.id)
        self.context_manager.reset_session(agent=agent.name, id=context.id)
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        draft_rubrics = [r for r in context.extra_info.get("rubrics", []) if isinstance(r, str) and r.strip()]
        rubrics = BASIC_RUBRICS + draft_rubrics
        rubrics_text = "\n".join(f"{i}. {item}" for i, item in enumerate(rubrics, 1))
        prompt = EVALUATE_AGENT_USER_PROMPT.format(code=code, rubrics=rubrics_text)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="evaluate", agent=agent, output=output)

        # Validate the agent output and route feedback back to code agent on failure
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        if not output_json["decision"]:
            assert "feedback" in output_json, "Your final output must include the XML tag <feedback></feedback> when decision is false."
            self.context_manager.set_prompt(self.code_agent.name, context.id, output_json["feedback"])
            return EnvGenState.Coding

        return EnvGenState.Testing

    @retry("test_agent")
    async def test(self, context: EnvGenContext) -> EnvGenState:
        """Generate test cases, run them via execute_python, and judge the environment."""
        code = context.extra_info.get("code")
        if not code:
            return EnvGenState.Coding

        # Prepare session and prompt
        agent = self.test_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = TEST_AGENT_USER_PROMPT.format(code=code)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="test", agent=agent, output=output)

        # Validate the agent output and route feedback back to code agent on failure
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        if not output_json["decision"]:
            assert "feedback" in output_json, "Your final output must include the XML tag <feedback></feedback> when decision is false."
            self.context_manager.set_prompt(self.code_agent.name, context.id, output_json["feedback"])
            return EnvGenState.Coding

        return EnvGenState.Terminated

    async def terminate(self, context: EnvGenContext, success: bool = False) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.extra_info.get("env_name") or context.id
        report_path = self.config.research_folder / f"{env_name}.md"
        sketch_path = self.config.sketch_folder / f"{env_name}.json"
        tool_path = self.config.tool_folder / f"{env_name}.py"

        # 1. Save artifacts
        research_report = context.extra_info.get("research_report")
        if research_report:
            report_path.write_text(research_report, encoding="utf-8")
            self.logger.logger.info("✅ Research report saved to %s", report_path)

        sketch = context.extra_info.get("sketch")
        if sketch:
            sketch_path.write_text(
                json.dumps(sketch, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("✅ Sketch saved to %s", sketch_path)

        code = context.extra_info.get("code")
        if code:
            tool_path.write_text(code, encoding="utf-8")
            self.logger.logger.info("✅ Tool saved to %s", tool_path)

        # 2. On success, register the environment in the config: {EnvName: tool_path}
        if success:
            config_path = self.config.environment_config_path
            try:
                registry = json.loads(config_path.read_text(encoding="utf-8"))
                if not isinstance(registry, dict):
                    registry = {}
            except (json.JSONDecodeError, OSError):
                registry = {}
            # Store a POSIX-style path so the registry stays portable across OSes
            # (str(Path) would emit backslashes on Windows).
            registry[env_name] = tool_path.as_posix()
            config_path.write_text(
                json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("📒 Registered %s in %s", env_name, config_path)

        # 3. Clean up temp files
        paths_to_clean = [
            self.config.temp_folder / f"{env_name}_code.py",
            self.config.temp_folder / f"{env_name}_test.py",
        ]
        for path in paths_to_clean:
            path.unlink(missing_ok=True)

        # 4. Dump log
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_filename = f"{timestamp}_{env_name}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        # 5. Close sessions
        self.context_manager.close_session(context.id)

    async def gen(self):
        context = EnvGenContext(config=self.config, id=uuid4().hex)

        state = EnvGenState.Researching
        try:
            for iteration in range(self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                if state == EnvGenState.Researching:
                    state = await self.research(context)
                elif state == EnvGenState.Drafting:
                    state = await self.draft(context)
                elif state == EnvGenState.Coding:
                    state = await self.code(context)
                elif state == EnvGenState.Evaluating:
                    state = await self.evaluate(context)
                elif state == EnvGenState.Testing:
                    state = await self.test(context)
                elif state == EnvGenState.Terminated:
                    break
        except Exception as e:
            self.logger.logger.exception("❌ Pipeline aborted, saving generated artifacts and logs")
        finally:
            await self.terminate(context, success=(state == EnvGenState.Terminated))
