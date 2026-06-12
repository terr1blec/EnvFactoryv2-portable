import json
import logging
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Dict, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.gen.utils import retry
from src.utils.agent_tools import search, batch_search, extract, get_sub_domains, read_files
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    DB_CODE_AGENT_PROMPT, DB_CODE_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT,
    TEST_AGENT_PROMPT, DB_TEST_AGENT_USER_PROMPT,
    TEST_AGENT_USER_PROMPT, FEEDBACK_REPORT_USER_PROMPT,
    _build_research_agent_prompt, _build_draft_agent_prompt,
)
from src.utils.code import (
    exec_module, validate_schema, validate_syntax as check_python_syntax
)

load_dotenv()
set_tracing_disabled(True)

logger = logging.getLogger(__name__)


class EnvGenState(Enum):
    Starting = "start"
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

    General: Produce environments that faithfully reproduce real-world APIs.
             Research targets authentic API specifications; draft mimics them.

    Complex: Produce environments with additional rules, constraints, and
             edge cases. Research still grounds the design, but draft adds
             deliberate complexity beyond what the real API exposes.
    """
    General = "general"
    Complex = "complex"


@dataclass
class EnvGenConfig(GenConfig):
    # Model Configuration
    research_model: str = "deepseek"
    code_model: str = "deepseek"
    test_model: str = "deepseek"

    # Pipeline Configuration
    max_retries: int = 3
    max_iterations: int = 20
    mode: EnvGenMode = EnvGenMode.General

    # File Management
    research_folder: str = "envs/research"
    sketch_folder: str = "envs/sketches"
    database_folder: str = "envs/schemas"
    tool_folder: str = "envs/tools"

    def __post_init__(self):
        super().__post_init__()
        self.research_folder = Path(self.research_folder)
        self.research_folder.mkdir(parents=True, exist_ok=True)

        self.sketch_folder = Path(self.sketch_folder)
        self.sketch_folder.mkdir(parents=True, exist_ok=True)

        self.database_folder = Path(self.database_folder)
        self.database_folder.mkdir(parents=True, exist_ok=True)

        self.tool_folder = Path(self.tool_folder)
        self.tool_folder.mkdir(parents=True, exist_ok=True)


@dataclass
class EnvGenContext:
    """Context during environment generation."""
    config: EnvGenConfig
    id: str
    env_name: Optional[str] = None  # Name of the environment being generated; set by the draft agent.
    research_report: Optional[str] = None  # Research report from the research agent.


class EnvGen(Gen):
    def __init__(self, config: EnvGenConfig):
        # Store intermediate code per request id
        self._schema_code: Dict[str, str] = {}
        self._tool_code: Dict[str, str] = {}
        super().__init__(config)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        mode = self.config.mode.value

        self.research_agent = Agent(
            name="ResearchAgent",
            model=self.research_model,
            model_settings=self.model_settings,
            instructions=_build_research_agent_prompt(mode),
            tools=[search, batch_search, extract, get_sub_domains, read_files],
        )
        self.draft_agent = Agent(
            name="DraftAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=_build_draft_agent_prompt(mode),
        )
        self.db_code_agent = Agent(
            name="DatabaseCodeAgent",
            model=self.code_model,
            model_settings=self.model_settings,
            instructions=DB_CODE_AGENT_PROMPT,
        )
        self.db_test_agent = Agent(
            name="DatabaseTestAgent",
            model=self.test_model,
            model_settings=self.model_settings,
            instructions=TEST_AGENT_PROMPT,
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
            instructions=TEST_AGENT_PROMPT,
        )

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.research_model = self._load_model(self.config.research_model)
        self.code_model = self._load_model(self.config.code_model)
        self.test_model = self._load_model(self.config.test_model)
        self.model_settings = self._load_model_setting()

    def _load_sketches_by_domain(self) -> str:
        """Render existing environment sketches as a domain-grouped summary."""
        by_domain: dict[str, list[tuple[str, str]]] = {}

        for sketch_file in sorted(self.config.sketch_folder.glob("*.json")):
            try:
                sketch = json.loads(sketch_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                logger.warning("Skipping unreadable sketch %s: %s", sketch_file, e)
                continue

            name = sketch.get("name") or sketch_file.stem
            description = (sketch.get("description") or "").strip()
            domain = sketch.get("domain") or "uncategorized"
            by_domain.setdefault(domain, []).append((name, description))

        if not by_domain:
            return "(No existing environments yet. This is the first environment to be generated.)"

        sections = []
        for domain in sorted(by_domain):
            lines = [f"## Domain: {domain}"]
            for name, description in sorted(by_domain[domain]):
                lines.append(f"- **{name}**: {description}" if description else f"- **{name}**")
            sections.append("\n".join(lines))

        return "\n\n".join(sections)

    def _load_sketch(self, context: EnvGenContext) -> dict:
        """Load the sketch JSON for this request."""
        sketch_path = self.config.sketch_folder / f"{context.env_name}.json"
        return json.loads(sketch_path.read_text(encoding="utf-8"))

    @staticmethod
    def _parse_test_report(output_json: dict) -> dict:
        """Parse the test report from agent output.

        Expected format: dict with 'all_passed', 'errors', etc.
        """
        if "test_report" in output_json:
            return output_json["test_report"]
        # If the agent output the report directly
        if "all_passed" in output_json:
            return output_json
        # Default: assume pass if no report found
        return {"all_passed": True, "errors": [], "test_results": []}

    async def _execute_test_cases(
        self, context: EnvGenContext, code: str, report: dict
    ) -> dict:
        """Execute test cases from the test report against the generated code.

        Returns an updated report with execution results.
        """
        test_results = report.get("test_results", [])
        errors = list(report.get("errors", []))
        passed = 0
        failed = 0

        # First, try to execute the code and load a scenario
        # Use the first test case's scenario data, or generate minimal data
        try:
            namespace = exec_module(code)
        except (SyntaxError, Exception) as e:
            return {
                "all_passed": False,
                "total_tests": 0,
                "passed": 0,
                "failed": 1,
                "errors": [{"tool_name": "module", "error_type": type(e).__name__,
                           "error_message": str(e), "root_cause": "Code execution failed"}],
            }

        # Find environment class
        env_class = None
        for name, obj in namespace.items():
            if isinstance(obj, type) and hasattr(obj, "load_scenario") and name != "BaseModel":
                env_class = obj
                break

        if not env_class:
            return {
                "all_passed": False,
                "total_tests": 0,
                "passed": 0,
                "failed": 1,
                "errors": [{"tool_name": "module", "error_type": "ClassNotFound",
                           "error_message": "No environment class with load_scenario found"}],
            }

        # Build scenario data from test results or use empty
        scenario_data = {}
        for tr in test_results:
            if tr.get("tool_name") == "load_scenario" and "input" in tr:
                scenario_data = tr["input"].get("scenario", {})
                break

        # If no scenario data from test cases, try to build from Scenario_Schema
        if not scenario_data:
            schema = namespace.get("Scenario_Schema", [])
            if schema:
                try:
                    scenario_data = schema[-1]().model_dump()
                except Exception:
                    scenario_data = {}

        # Execute each test case
        for tr in test_results:
            tool_name = tr.get("tool_name", "")
            if tool_name in ("load_scenario", "save_scenario"):
                continue  # Skip — we handle these separately

            test_input = tr.get("input", {})

            try:
                env = env_class()
                env.load_scenario(scenario_data)

                method = getattr(env, tool_name, None)
                if method is None:
                    tr["passed"] = False
                    tr["error"] = f"Method {tool_name} not found"
                    failed += 1
                    errors.append({
                        "tool_name": tool_name,
                        "error_type": "MethodNotFound",
                        "error_message": f"Method {tool_name} not found on {env_class.__name__}",
                    })
                    continue

                result = method(**test_input)
                tr["passed"] = True
                tr["actual"] = result
                passed += 1

            except Exception as e:
                # Check if this was expected to fail
                expected = tr.get("expected", "")
                if "error" in expected.lower() or "exception" in expected.lower():
                    tr["passed"] = True
                    tr["actual"] = f"{type(e).__name__}: {e}"
                    passed += 1
                else:
                    tr["passed"] = False
                    tr["actual"] = f"{type(e).__name__}: {e}"
                    tr["error"] = str(e)
                    failed += 1
                    errors.append({
                        "tool_name": tool_name,
                        "error_type": type(e).__name__,
                        "error_message": str(e),
                        "test_case": tr.get("test_case", ""),
                    })

        # Verify save_scenario round-trip
        try:
            env = env_class()
            env.load_scenario(scenario_data)
            saved = env.save_scenario()
            env2 = env_class()
            env2.load_scenario(saved)
            saved2 = env2.save_scenario()
            if saved != saved2:
                failed += 1
                errors.append({
                    "tool_name": "save_scenario",
                    "error_type": "RoundTripError",
                    "error_message": "save_scenario → load_scenario → save_scenario produced different results",
                })
            else:
                passed += 1
        except Exception as e:
            failed += 1
            errors.append({
                "tool_name": "save_scenario",
                "error_type": type(e).__name__,
                "error_message": str(e),
            })

        total = passed + failed
        return {
            "all_passed": failed == 0,
            "total_tests": total,
            "passed": passed,
            "failed": failed,
            "test_results": test_results,
            "errors": errors,
        }

    def _execute_schema_tests(self, schema_code: str) -> dict:
        """Run deterministic schema checks: module exec, Scenario_Schema validation, round-trip.

        Returns a report dict with 'all_passed' and 'errors'.
        """
        errors: list[dict] = []

        try:
            namespace = exec_module(schema_code)
        except Exception as e:
            errors.append({"tool_name": "module", "error_type": type(e).__name__,
                           "error_message": str(e), "root_cause": "Schema code execution failed"})
            return {"all_passed": False, "errors": errors}

        for msg in validate_schema(namespace):
            errors.append({"tool_name": "Scenario_Schema", "error_type": "ValidationError",
                           "error_message": msg})
        if errors:
            return {"all_passed": False, "errors": errors}

        scenario_model = namespace["Scenario_Schema"][-1]
        try:
            dumped = scenario_model().model_dump()
            reloaded = scenario_model(**dumped)
            assert reloaded.model_dump() == dumped, "Round-trip failed: dump → reload produced different data"
        except Exception as e:
            errors.append({"tool_name": scenario_model.__name__, "error_type": type(e).__name__,
                           "error_message": str(e), "root_cause": "Scenario model round-trip failed"})

        return {"all_passed": len(errors) == 0, "errors": errors}

    async def _route_improvement_report(
        self, context: EnvGenContext, agent: Agent, producer: Agent, report: dict, sub_id: str
    ) -> None:
        """Run the test agent again to turn a failed report into an improvement report,
        then queue it as revision feedback for the producing (code) agent."""
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        report_text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        prompt = FEEDBACK_REPORT_USER_PROMPT.format(report=report_text)

        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        feedback = output_json.get("error_report") if isinstance(output_json, dict) else None
        if not feedback:
            feedback = output.final_output or report_text
        if not isinstance(feedback, str):
            feedback = json.dumps(feedback, ensure_ascii=False, default=str)

        self.context_manager.add_prompt(producer.name, context.id, feedback)

    async def start(self, context: EnvGenContext) -> EnvGenState:
        return EnvGenState.Researching

    @retry('research_agent')
    async def research(self, context: EnvGenContext) -> EnvGenState:
        """Analyze current environments, research a direction, and produce a comprehensive report."""
        agent = self.research_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            current_sketches = self._load_sketches_by_domain()
            mode = self.config.mode.value
            prompt = RESEARCH_AGENT_USER_PROMPT.format(current_sketches=current_sketches, mode=mode)

        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id="research", agent=agent, output=output)

        assert "research_report" in output_json, "Your output must include the XML tag <research_report></research_report>."
        research_report = output_json["research_report"]
        assert isinstance(research_report, str), "The <research_report></research_report> content must be a string."
        assert len(research_report) > 100, "The research report must be comprehensive (at least 100 characters)."

        context.research_report = research_report
        return EnvGenState.Drafting

    @retry('draft_agent')
    async def draft(self, context: EnvGenContext) -> EnvGenState:
        """Generate a sketch from the research report."""
        agent = self.draft_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            research_report = context.research_report
            if not research_report:
                raise ValueError("No research report found. Run research first.")
            mode = self.config.mode.value
            prompt = DRAFT_AGENT_USER_PROMPT.format(research_report=research_report, mode=mode)

        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id="draft", agent=agent, output=output)

        assert "sketch" in output_json, "Your output must include the XML tag <sketch></sketch>."
        sketch = output_json["sketch"]
        assert isinstance(sketch, dict), "The <sketch></sketch> content must be a single valid JSON object."
        assert sketch.get("name"), "The sketch must include a non-empty `name` field."

        context.env_name = sketch["name"]

        report_path = self.config.research_folder / f"{context.env_name}.md"
        report_path.write_text(context.research_report, encoding="utf-8")

        sketch_path = self.config.sketch_folder / f"{context.env_name}.json"
        sketch_path.write_text(json.dumps(sketch, ensure_ascii=False, indent=2), encoding="utf-8")

        return EnvGenState.DBCoding

    @retry('db_code_agent')
    async def db_code(self, context: EnvGenContext) -> EnvGenState:
        """Generate Pydantic database schema from the sketch."""
        # Prepare the session and prompt
        agent = self.db_code_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            sketch = self._load_sketch(context)
            sketch_text = json.dumps(sketch, ensure_ascii=False, indent=2)
            prompt = DB_CODE_AGENT_USER_PROMPT.format(sketch=sketch_text)

        # Run the agent
        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id="db_schema", agent=agent, output=output)

        # Validate output structure
        assert "code" in output_json, "Your output must include the XML tag <code></code>."
        code = output_json["code"]
        check_python_syntax(output_json["code"])

        # Save
        self._schema_code[context.id] = code

        return EnvGenState.DBTesting

    @retry('db_test_agent')
    async def db_test(self, context: EnvGenContext) -> EnvGenState:
        """Generate and execute schema-level tests; on failure route an improvement report to db_code."""
        # Prepare the session and prompt
        agent = self.db_test_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        schema_code = self._schema_code.get(context.id)
        if not schema_code:
            raise ValueError("No schema code found. Run db_code first.")
        if prompt is None:
            prompt = DB_TEST_AGENT_USER_PROMPT.format(schema_code=schema_code)

        # Run the agent to generate test cases
        output = await Runner.run(agent, input=prompt, session=session)
        await self.log(id=context.id, sub_id="db_test", agent=agent, output=output)

        # Validate by executing deterministic schema checks
        report = self._execute_schema_tests(schema_code)
        if report.get("all_passed", False):
            self.context_manager.clear_prompt(self.db_code_agent.name, context.id)
            return EnvGenState.Coding

        # Not passed: run the agent again to produce an improvement report for db_code
        await self._route_improvement_report(
            context, agent, self.db_code_agent, report, sub_id="db_test_feedback"
        )
        return EnvGenState.DBCoding

    @retry('code_agent')
    async def code(self, context: EnvGenContext) -> EnvGenState:
        """Generate the environment class (Section 2) from the sketch and validated schema."""
        agent = self.code_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        sketch = self._load_sketch(context)
        schema_code = self._schema_code.get(context.id, "")
        if prompt is None:
            sketch_text = json.dumps(sketch, ensure_ascii=False, indent=2)
            prompt = CODE_AGENT_USER_PROMPT.format(sketch=sketch_text, schema_code=schema_code)

        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id="code", agent=agent, output=output)

        assert "code" in output_json, "Your output must include the XML tag <code></code>."
        section2_code = output_json["code"]
        check_python_syntax(section2_code)

        full_code = f"{schema_code}\n\n{section2_code}"
        self._tool_code[context.id] = full_code

        return EnvGenState.Testing

    @retry('test_agent')
    async def test(self, context: EnvGenContext) -> EnvGenState:
        """Generate and execute tool tests; on failure route an improvement report to code."""
        agent = self.test_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        full_code = self._tool_code.get(context.id)
        if not full_code:
            raise ValueError("No tool code found. Run code first.")
        if prompt is None:
            sketch_text = json.dumps(self._load_sketch(context), ensure_ascii=False, indent=2)
            prompt = TEST_AGENT_USER_PROMPT.format(full_code=full_code, sketch=sketch_text)

        output = await Runner.run(agent, input=prompt, session=session)
        output_json = await self.log(id=context.id, sub_id="test", agent=agent, output=output)

        report = await self._execute_test_cases(context, full_code, self._parse_test_report(output_json))
        if report.get("all_passed", False):
            self.context_manager.clear_prompt(self.code_agent.name, context.id)

            schema_code = self._schema_code.get(context.id, "")
            schema_path = self.config.database_folder / f"{context.env_name}.py"
            schema_path.write_text(schema_code, encoding="utf-8")

            tool_path = self.config.tool_folder / f"{context.env_name}.py"
            tool_path.write_text(full_code, encoding="utf-8")

            return EnvGenState.Terminated

        await self._route_improvement_report(
            context, agent, self.code_agent, report, sub_id="test_feedback"
        )
        return EnvGenState.Coding

    async def terminate(self, context: EnvGenContext):
        """Save, dump, and close sessions."""
        self._schema_code.pop(context.id, None)
        self._tool_code.pop(context.id, None)
        self.context_manager.close_session(context.id)

    async def gen(self):
        context = EnvGenContext(
            config = self.config,
            id = uuid4().hex,
        )

        state = EnvGenState.Starting
        for _ in range(self.config.max_iterations):
            if state == EnvGenState.Starting:
                state = await self.start(context)
            elif state == EnvGenState.Researching:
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
            elif state == EnvGenState.Terminated:
                await self.terminate(context)
                break
