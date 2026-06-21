import ast
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.gen.utils import retry
from src.utils.agent_tools import search, batch_search, extract, get_sub_domains, read_sketch, ddgs_search
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    DB_CODE_AGENT_PROMPT, DB_CODE_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT,
    TEST_AGENT_PROMPT, DB_TEST_AGENT_PROMPT,
    FEEDBACK_REPORT_USER_PROMPT,
    DB_RUBRICS, CODE_RUBRICS,
    RUBRIC_EVALUATION_PROMPT, DB_TEST_CASES_PROMPT, TEST_CASES_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_db_test_agent_instructions, get_test_agent_instructions,
)
from src.utils.code import (
    validate_syntax as check_python_syntax,
    execute_test_cases_from_code,
    load_test_cases_into_schema,
)
from src.utils.parser import parse_structured_output
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_by_domain, load_sketch, validate_sketch

load_dotenv()
set_tracing_disabled(True)


def _assert_config_state(code: str) -> None:
    """Enforce the environment-class state contract on generated Section-2 code.

    The environment class must keep ALL state in a single attribute `self.config`,
    populated in `__init__(self, config=...)` from the main Scenario model. We do
    not generate (or want) `load_scenario` / `save_scenario` methods: loading is
    construction and saving is `self.config.model_dump()`. This check turns that
    convention into an enforced contract — on violation it raises, and the `@retry`
    decorator routes the message back to the code agent as revision feedback.
    """
    tree = ast.parse(code)

    def _assigns_self_config(fn: ast.FunctionDef) -> bool:
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and target.attr == "config"
                        and isinstance(target.value, ast.Name)
                        and target.value.id == "self"
                    ):
                        return True
        return False

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        # Skip Pydantic models — the env class is the non-BaseModel class.
        base_names = {b.id for b in node.bases if isinstance(b, ast.Name)}
        if "BaseModel" in base_names:
            continue

        methods = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
        forbidden = methods & {"load_scenario", "save_scenario"}
        assert not forbidden, (
            f"The environment class must NOT define {sorted(forbidden)}. State enters via "
            "`__init__(self, config=...)` and is serialized by the runtime via "
            "`self.config.model_dump()` — remove these methods."
        )

        init = next(
            (n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"),
            None,
        )
        assert init is not None, (
            f"The environment class `{node.name}` must define "
            "`__init__(self, config: dict | None = None)`."
        )
        param_names = {a.arg for a in init.args.args}
        assert "config" in param_names, (
            f"`{node.name}.__init__` must accept a `config` parameter "
            "(`def __init__(self, config: dict | None = None)`)."
        )
        assert _assigns_self_config(init), (
            f"`{node.name}.__init__` must assign all state to `self.config` "
            "(e.g. `self.config = ScenarioModel(**(config or {}))`). "
            "Do not spread state across separate attributes."
        )
        return  # validated the environment class

    raise AssertionError(
        "No environment class found. Define a non-Pydantic class with "
        "`__init__(self, config: dict | None = None)` that sets `self.config`."
    )


class EnvGenState(Enum):
    Researching = "research"
    Drafting = "draft"
    DBCoding = "db_code"
    DBTesting = "db_test"
    Coding = "code"
    Testing = "test"
    Terminated = "terminate"


class EnvGenMode(Enum):
    """
    Mode for environment generation.

    Real: Produce environments that faithfully reproduce real-world APIs.
          Research proposes 1-3 directions then targets authentic API
          specifications; draft mimics them.

    Complex: Produce environments with additional rules, constraints, and
             edge cases. Research surveys complex benchmarks/references and
             (optionally) real APIs, then draft encodes deliberate, reasonable
             constraints and rules beyond what a real API exposes.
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
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    tool_folder: str = "envs/tools"
    mcp_config_path: str = "configs/mcp_servers.json"

    # Extra Info
    user_guidence: str = None

    def __post_init__(self):
        super().__post_init__()

        self.research_folder = Path(self.research_folder)
        self.sketch_folder = Path(self.sketch_folder)
        self.tool_folder = Path(self.tool_folder)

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
            tools=[search, batch_search, extract, get_sub_domains, read_sketch, ddgs_search],
        )
        self.draft_agent = Agent(
            name="DraftAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=get_draft_agent_instructions,
        )
        self.db_code_agent = Agent(
            name="DBCodeAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=DB_CODE_AGENT_PROMPT,
        )
        self.db_test_agent = Agent(
            name="DBTestAgent",
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=get_db_test_agent_instructions,
        )
        self.code_agent = Agent(
            name="CodeAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=CODE_AGENT_PROMPT,
        )
        self.test_agent = Agent(
            name="TestAgent",
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=get_test_agent_instructions,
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
                user_guidence=context.config.user_guidence or "None",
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
        assert "rubrics" in output_json, "Your output must include the XML tag <rubrics></rubrics>."
        sketch = output_json["sketch"]
        env_name = sketch["name"]
        rubrics = output_json["rubrics"]

        context.extra_info["sketch"] = sketch
        context.extra_info["env_name"] = env_name
        context.extra_info["rubrics"] = rubrics
        # return EnvGenState.DBCoding
        return EnvGenState.Terminated

    @retry('db_code_agent')
    async def db_code(self, context: EnvGenContext) -> EnvGenState:
        """Generate Pydantic database schema from the sketch."""
        # Prepare session and prompt
        agent = self.db_code_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            sketch = context.extra_info["sketch"]
            sketch_text = json.dumps(sketch, ensure_ascii=False, indent=2)
            prompt = DB_CODE_AGENT_USER_PROMPT.format(sketch=sketch_text)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="db_schema", agent=agent, output=output)

        # Validate the agent output
        assert "code" in output_json, "Your output must include the XML tag <code></code>."
        code = output_json["code"]
        check_python_syntax(code)
        context.extra_info["schema_code"] = code
        return EnvGenState.DBTesting

    @retry('db_test_agent')
    async def db_test(self, context: EnvGenContext) -> EnvGenState:
        """Generate and execute schema-level tests; on failure route an improvement report to db_code."""
        schema_code = context.extra_info.get("schema_code")
        if not schema_code:
            return EnvGenState.DBCoding

        agent = self.db_test_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)

        # Step 1: Evaluation against rubrics
        if not context.extra_info.get("schema_code_pass"):
            db_rubrics = "\n".join(DB_RUBRICS)
            if db_rubrics:
                prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
                if prompt is None:
                    prompt = RUBRIC_EVALUATION_PROMPT.format(rubrics=db_rubrics)

                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                output_json = await self.log(id=context.id, sub_id="db_rubric", agent=agent, output=output)
                assert "decision" in output_json, "Your output must include the XML tag <decision></decision>."
                if output_json["decision"] == "False":
                    assert "feedback" in output_json, "Your output must include the XML tag <feedback></feedback> when decision is false."
                    self.context_manager.add_prompt(self.db_code_agent.name, context.id, output_json["feedback"])
                    return EnvGenState.DBCoding
                self.context_manager.clear_prompt(agent.name, context.id)

        context.extra_info["schema_code_pass"] = True

        # Step 2: Test cases generation (only if not already generated)
        test_cases = context.extra_info.get("db_test_cases")
        if test_cases is None:
            prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
            if prompt is None:
                prompt = DB_TEST_CASES_PROMPT

            output = await Runner.run(
                agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
            )
            output_json = await self.log(id=context.id, sub_id="db_test", agent=agent, output=output)
            assert "test_cases" in output_json, "Your output must include the XML tag <test_cases></test_cases>."
            test_cases = output_json["test_cases"]
            assert isinstance(test_cases, list), "The <test_cases></test_cases> content must be a JSON array of test-case objects."
            context.extra_info["db_test_cases"] = test_cases

        # Step 3: Test cases running
        report = load_test_cases_into_schema(test_cases, schema_code)

        # Step 4: Improvement feedback generation
        if report.get("all_passed", False):
            self.context_manager.clear_prompt(self.db_code_agent.name, context.id)
            return EnvGenState.Coding

        # Generate improvement feedback from failed test report
        report_text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        feedback_prompt = FEEDBACK_REPORT_USER_PROMPT.format(report=report_text)

        output = await Runner.run(
            agent, input=feedback_prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="db_test_feedback", agent=agent, output=output)

        feedback = output_json.get("error_report") if isinstance(output_json, dict) else None
        if not feedback:
            feedback = output.final_output or report_text
        if not isinstance(feedback, str):
            feedback = json.dumps(feedback, ensure_ascii=False, default=str)

        self.context_manager.add_prompt(self.db_code_agent.name, context.id, feedback)
        return EnvGenState.DBCoding

    @retry('code_agent')
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate the environment class (Section 2) from the sketch and validated schema."""
        # Prepare session and prompt
        agent = self.code_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        sketch = context.extra_info["sketch"]
        schema_code = context.extra_info.get("schema_code", "")
        if prompt is None:
            sketch_text = json.dumps(sketch, ensure_ascii=False, indent=2)
            prompt = CODE_AGENT_USER_PROMPT.format(sketch=sketch_text, schema_code=schema_code)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="code", agent=agent, output=output)

        # Validate the agent output
        assert "code" in output_json, "Your output must include the XML tag <code></code>."
        code = output_json["code"]
        check_python_syntax(code)
        _assert_config_state(code)

        full_code = f"{schema_code}\n\n{code}"
        context.extra_info["full_code"] = full_code

        return EnvGenState.Testing

    @retry('test_agent')
    async def test(self, context: EnvGenContext) -> EnvGenState:
        """Generate and execute tool tests; on failure route an improvement report to code."""
        agent = self.test_agent
        full_code = context.extra_info.get("full_code")
        if not full_code:
            return EnvGenState.Coding
        session = self.context_manager.get_session(agent=agent.name, id=context.id)

        # Step 1: Evaluation against rubrics
        if not context.extra_info.get("code_pass"):
            basic_rubrics = [r for r in CODE_RUBRICS if isinstance(r, str) and r.strip()]
            draft_rubrics = [r for r in context.extra_info.get("rubrics", []) if isinstance(r, str) and r.strip()]
            rubrics = basic_rubrics + draft_rubrics

            if rubrics:
                prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
                if prompt is None:
                    rubrics_text = "\n".join(f"{i}. {item}" for i, item in enumerate(rubrics, 1))
                    prompt = RUBRIC_EVALUATION_PROMPT.format(rubrics=rubrics_text)

                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                output_json = await self.log(id=context.id, sub_id="rubrics", agent=agent, output=output)

                assert "decision" in output_json, "Your output must include the XML tag <decision></decision>."
                if output_json["decision"] == "False":
                    feedback = output_json.get("feedback", "Rubric requirements not met. Please revise.")
                    if not isinstance(feedback, str):
                        feedback = json.dumps(feedback, ensure_ascii=False, default=str)
                    self.context_manager.add_prompt(self.code_agent.name, context.id, feedback)
                    return EnvGenState.Coding

                self.context_manager.clear_prompt(agent.name, context.id)

            context.extra_info["code_pass"] = True

        # Step 2: Test cases generation (only if not already generated)
        test_code = context.extra_info.get("test_cases")
        if test_code is None:
            prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
            if prompt is None:
                prompt = TEST_CASES_PROMPT

            output = await Runner.run(
                agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
            )
            output_json = await self.log(id=context.id, sub_id="test", agent=agent, output=output)

            assert "test_cases" in output_json, "Your output must include the XML tag <test_cases></test_cases>."
            test_code = output_json["test_cases"]
            context.extra_info["test_cases"] = test_code

        # Step 3: Test cases running
        report = execute_test_cases_from_code(test_code, full_code)

        # Step 4: Improvement feedback generation
        if report.get("all_passed", False):
            self.context_manager.clear_prompt(self.code_agent.name, context.id)
            # Artifacts (including the tool code) are persisted in terminate().
            return EnvGenState.Terminated

        # Generate improvement feedback from failed test report
        report_text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        feedback_prompt = FEEDBACK_REPORT_USER_PROMPT.format(report=report_text)

        output = await Runner.run(
            agent, input=feedback_prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="test_feedback", agent=agent, output=output)

        feedback = output_json.get("error_report") if isinstance(output_json, dict) else None
        if not feedback:
            feedback = output.final_output or report_text
        if not isinstance(feedback, str):
            feedback = json.dumps(feedback, ensure_ascii=False, default=str)

        self.context_manager.add_prompt(self.code_agent.name, context.id, feedback)
        return EnvGenState.Coding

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

        full_code = context.extra_info.get("full_code")
        if full_code:
            tool_path = self.config.tool_folder / f"{env_name}.py"
            tool_path.write_text(full_code, encoding="utf-8")
            self.logger.logger.info("✅ Tool saved to %s", tool_path)

        # 2. Dump log
        log_filename = f"{env_name}_{context.id}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        # 3. Close sessions and drop pending prompts for this request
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
            elif state == EnvGenState.DBCoding:
                state = await self.db_code(context)
            elif state == EnvGenState.DBTesting:
                state = await self.db_test(context)
            elif state == EnvGenState.Coding:
                state = await self.code(context)
            elif state == EnvGenState.Testing:
                state = await self.test(context)

            if state == EnvGenState.Terminated:
                break

        if state == EnvGenState.Terminated:
            await self.terminate(context)
