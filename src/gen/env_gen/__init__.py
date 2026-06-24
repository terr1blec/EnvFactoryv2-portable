import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.utils.code import get_namespace
from src.utils.decorator import retry
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch, read_file, write_file,
    execute_python_file,
)
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT,
    CODE_RUBRICS,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
    TEST_AGENT_PROMPT, TEST_AGENT_USER_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
)
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_by_domain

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
    code_model: str = "mimo-pro"
    test_model: str = "mimo"

    # Pipeline Configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_turns: int = 15
    mode: EnvGenMode = EnvGenMode.Real

    # File Management
    temp_folder: str = "envs/temp"
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    tool_folder: str = "envs/tools"
    mcp_config_path: str = "configs/mcp_servers.json"

    # Extra Info
    research_guidance: str = None
    draft_guidance: str = None

    def __post_init__(self):
        super().__post_init__()

        self.temp_folder = Path(self.temp_folder)
        self.research_folder = Path(self.research_folder)
        self.sketch_folder = Path(self.sketch_folder)
        self.tool_folder = Path(self.tool_folder)

        self.temp_folder.mkdir(parents=True, exist_ok=True)
        self.research_folder.mkdir(parents=True, exist_ok=True)
        self.sketch_folder.mkdir(parents=True, exist_ok=True)
        self.tool_folder.mkdir(parents=True, exist_ok=True)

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
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=get_draft_agent_instructions,
        )
        self.code_agent = Agent(
            name="CodeAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=CODE_AGENT_PROMPT,
            tools=[read_file, write_file, execute_python_file],
        )
        self.evaluate_agent = Agent(
            name="EvaluateAgent",
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=EVALUATE_AGENT_PROMPT,
        )
        self.test_agent = Agent(
            name="TestAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=TEST_AGENT_PROMPT,
            tools=[read_file, write_file, execute_python_file],
        )

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.research_model = self._load_model(self.config.research_model)
        self.code_model = self._load_model(self.config.code_model)
        self.test_model = self._load_model(self.config.test_model)
        self.model_settings = self._load_model_setting()

    @retry('research_agent')
    async def research(self, context: EnvGenContext) -> EnvGenState:
        """Analyze current environments, research a direction, and produce a comprehensive report."""
        # Prepare session and prompt
        agent = self.research_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            current_sketches = load_sketches_by_domain(self.config.sketch_folder)
            available_domains = ", ".join(AVAILABLE_DOMAINS)
            prompt = RESEARCH_AGENT_USER_PROMPT.format(
                current_sketches=current_sketches,
                available_domains=available_domains,
                user_guidence=context.config.research_guidance or "None",
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="research", agent=agent, output=output)

        # Validate the agent output
        assert "research_report" in output_json, "Your output must include the XML tag <research_report></research_report>."
        research_report = output_json["research_report"]
        context.extra_info["research_report"] = research_report
        return EnvGenState.Drafting

    @retry('draft_agent')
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
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="draft", agent=agent, output=output)

        # Validate the agent output
        assert "sketch" in output_json, "Your output must include the XML tag <sketch></sketch>."
        sketch = output_json["sketch"]
        env_name = sketch["name"]
        rubrics = output_json.get("rubrics", [])

        context.extra_info["sketch"] = sketch
        context.extra_info["env_name"] = env_name
        context.extra_info["rubrics"] = rubrics
        return EnvGenState.Coding

    @retry('code_agent')
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate the full environment code (schema + tool class) from the sketch."""
        # Prepare session and prompt
        agent = self.code_agent
        code_path = self.config.temp_folder / f"{context.extra_info['env_name']}.py"
        debug_path = self.config.temp_folder / f"{context.extra_info['env_name']}_debug.py"
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            sketch = json.dumps(context.extra_info["sketch"], ensure_ascii=False, indent=2)
            rubrics = context.extra_info["rubrics"]
            prompt = CODE_AGENT_USER_PROMPT.format(
                sketch = sketch,
                design_guidelines = "\n".join(rubrics),
                code_path = code_path,
                debug_path = debug_path,
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        await self.log(id=context.id, sub_id="code", agent=agent, output=output)

        # Read the implementation from disk (the temp file is the source of truth)
        assert code_path.exists(), f"You must write the implementation to {code_path}."
        code = code_path.read_text(encoding="utf-8")
        namespace = get_namespace(code)
        assert "DATABASE_SCHEMA" in namespace, "Please define `DATABASE_SCHEMA = [Model1, Model2, ...]` in the end of code."
        assert "TOOL_CLASS" in namespace, "Please define `TOOL_CLASS = EnvName` in the end of code."
        context.extra_info["code"] = code
        return EnvGenState.Evaluating

    @retry('evaluate_agent')
    async def evaluate(self, context: EnvGenContext) -> EnvGenState:
        """Evaluate the generated code against rubrics and requirements."""
        code = context.extra_info.get("code")
        if not code:
            return EnvGenState.Coding

        agent = self.evaluate_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            draft_rubrics = [r for r in context.extra_info.get("rubrics", []) if isinstance(r, str) and r.strip()]
            rubrics = CODE_RUBRICS + draft_rubrics
            rubrics_text = "\n".join(f"{i}. {item}" for i, item in enumerate(rubrics, 1))
            prompt = EVALUATE_AGENT_USER_PROMPT.format(code=code, rubrics=rubrics_text)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="evaluate", agent=agent, output=output)

        # Validate the agent output and route feedback back to code agent on failure
        assert "decision" in output_json, "Your output must include the XML tag <decision></decision>."
        if not output_json["decision"]:
            assert "feedback" in output_json, "Your output must include the XML tag <feedback></feedback> when decision is false."
            self.context_manager.add_prompt(self.code_agent.name, context.id, output_json["feedback"])
            return EnvGenState.Coding

        return EnvGenState.Testing

    @retry('test_agent')
    async def test(self, context: EnvGenContext) -> EnvGenState:
        """Generate test cases, run them via execute_python, and judge the environment."""
        code = context.extra_info.get("code")
        if not code:
            return EnvGenState.Coding

        # Prepare session and prompt
        agent = self.test_agent
        code_path = self.config.temp_folder / f"{context.extra_info['env_name']}.py"
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = TEST_AGENT_USER_PROMPT.format(code_path=code_path)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="test", agent=agent, output=output)

        # Validate the agent output and route feedback back to code agent on failure
        assert "decision" in output_json, "Your output must include the XML tag <decision></decision>."
        if not output_json["decision"]:
            assert "feedback" in output_json, "Your output must include the XML tag <feedback></feedback> when decision is false."
            self.context_manager.add_prompt(self.code_agent.name, context.id, output_json["feedback"])
            return EnvGenState.Coding

        return EnvGenState.Terminated

    async def terminate(self, context: EnvGenContext) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        env_name = context.extra_info["env_name"]

        # 1. Save artifacts
        research_report = context.extra_info.get("research_report")
        if research_report:
            report_path = self.config.research_folder / f"{env_name}.md"
            report_path.write_text(research_report, encoding="utf-8")
            self.logger.logger.info("✅ Research report saved to %s", report_path)

        sketch = context.extra_info.get("sketch")
        if sketch:
            sketch_path = self.config.sketch_folder / f"{env_name}.json"
            sketch_path.write_text(
                json.dumps(sketch, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("✅ Sketch saved to %s", sketch_path)

        code = context.extra_info.get("code")
        if code:
            tool_path = self.config.tool_folder / f"{env_name}.py"
            tool_path.write_text(code, encoding="utf-8")
            self.logger.logger.info("✅ Tool saved to %s", tool_path)

        # 2. Clean up the debug driver written by the code agent
        debug_path = self.config.temp_folder / f"{env_name}_debug.py"
        debug_path.unlink(missing_ok=True)

        # 3. Dump log
        log_filename = f"{env_name}_{context.id}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        # 4. Close sessions and drop pending prompts for this request
        self.context_manager.close_session(context.id)

    async def gen(self):
        context = EnvGenContext(
            config = self.config,
            id = uuid4().hex,
        )

        state = EnvGenState.Researching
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

            if state == EnvGenState.Terminated:
                break

        if state == EnvGenState.Terminated:
            await self.terminate(context)

