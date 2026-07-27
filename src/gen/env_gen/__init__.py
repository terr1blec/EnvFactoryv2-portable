import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.utils.decorator import retry
from src.utils.diff import diff_dict
from src.utils.parser import to_bool
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains,
    read_sketch,
    write_code, edit_code, read_code,
    write_test, edit_test,
)
from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_USER_PROMPT,
    DRAFT_AGENT_USER_PROMPT,
    CODE_AGENT_PROMPT, CODE_AGENT_USER_PROMPT, CODE_REVISE_PROMPT,
    BASIC_GUIDELINES,
    VALIDATE_AGENT_USER_PROMPT,
    AGENT_JUDGE_USER_PROMPT, AGENT_JUDGE_RECHECK_PROMPT, AGENT_JUDGE_PROMPT,
    SEED_AGENT_PROMPT, SEED_AGENT_USER_PROMPT, SEED_REJECTED_PROMPT,
)
from src.gen.env_gen.instructions import (
    get_research_agent_instructions,
    get_draft_agent_instructions,
    get_test_agent_instructions,
    get_agent_judge_instructions,
)
from src.gen.env_gen.state import Seed, Verdict, DUMP_STATE_DIFF_TOOL, render_guidelines
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import validate_env_file
from src.utils.mapping import AVAILABLE_DOMAINS
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)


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

    # Pipeline Configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_agent_turns: int = 15
    mode: EnvGenMode = EnvGenMode.Real

    # Judge Configuration
    judge_backend: Literal["test", "agent_as_judge"] = "agent_as_judge"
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
    code_revised: bool = False
    tool_calls: Dict[str, int] = field(default_factory=dict)

    # Judge
    judge_prompt: str = ""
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
        self.draft_model = self._load_model(self.config.draft_model)
        self.code_model = self._load_model(self.config.code_model)
        self.seed_model = self._load_model(self.config.seed_model)
        self.judge_model = self._load_model(self.config.judge_model)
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
            tools=[write_code, edit_code, read_code],
        )
        self.test_agent = Agent(
            name="TestAgent",
            model=self.judge_model,
            model_settings=self.model_settings,
            instructions=get_test_agent_instructions,
            tools=[write_test, edit_test],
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
            model_settings=self.model_settings,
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
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the generated config against the env's Pydantic schema
        assert "state" in output_json, "Your final output must include the XML tag <state></state>."
        config = output_json["state"]
        result = self.tool_manager.validate_config(env_name, config)
        assert result.startswith("Successfully"), result
        return Seed(scenario=output_json.get("scenario", ""), state=config)

    @retry("judge_agent")
    async def _judge_one(self, context: EnvGenContext, *, seed: Seed, sub_id: str) -> Verdict:
        """Run one agent-as-judge pass over the seeded world; return its verdict and feedback."""
        env_name = context.env_name
        agent = self.judge_agent
        client_id = f"{env_name}-{context.id}-judge"

        def call_tool(tc) -> str:
            def get_client() -> str:
                if client_id not in self.tool_manager._clients:
                    self.tool_manager.get_or_create_client(client_id, seed.state)
                    seed.init_state = self.tool_manager.get_config(client_id)
                return client_id

            if tc.name == "reset_state":
                self.tool_manager.close_client(client_id)
                get_client()
                return "The environment state has been reset."
            if tc.name == "dump_state":
                return json.dumps(self.tool_manager.get_config(get_client()), ensure_ascii=False)
            if tc.name == "dump_state_diff":
                get_client()
                changes = diff_dict(seed.init_state or {}, self.tool_manager.get_config(client_id))
                return "\n".join(changes) if changes else "No state changes yet."
            return self.tool_manager.call_tool(get_client(), tc.name, tc.arguments)

        # Prepare session and prompt
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            scenario = seed.scenario.strip() or "None provided — see the Seeded State below for the concrete records."
            prompt = AGENT_JUDGE_USER_PROMPT.format(
                code=context.code, scenario=scenario,
                state=json.dumps(seed.state, ensure_ascii=False, indent=2),
                description=context.sketch.get("description", ""),
                domain=context.sketch.get("domain", ""),
            )

        # Start the tool agentic loop
        trajectory = [{"role": "user", "content": prompt}]
        output_json: Dict[str, Any] = {}
        step = 0
        while step < self.config.max_interaction_steps:
            output = await Runner.run(
                agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
            )
            output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)
            reasoning_content = output_json["reasoning_content"]
            prompt, _ = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
            if prompt is None:
                break
            step += 1
        else:
            output_json = await self._finalize(
                trajectory, agent, prompt,
                session=session, context=context,
                sub_id=sub_id, max_turns=self.config.max_agent_turns,
            )

        # Validate the agent output
        assert "checklist" in output_json, "Your final output must include the XML tag <checklist></checklist>."
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        checklist = output_json["checklist"]
        decision = to_bool(output_json["decision"])
        if not decision:
            assert "feedback" in output_json, "Your final output must include the XML tag <feedback></feedback> when decision is false."

        return Verdict(
            decision=decision,
            feedback=output_json["feedback"] if not decision else "",
            target=output_json.get("target", "code").strip().lower(),
            checklist=checklist,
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
        output = await Runner.run(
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
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the agent output
        assert "sketch" in output_json, "Your final output must include the XML tag <sketch></sketch>."
        context.sketch = output_json["sketch"]
        context.env_name = context.sketch["name"]

        guidelines = output_json.get("guidelines", [])
        assert isinstance(guidelines, list) and all(isinstance(g, str) for g in guidelines), (
            "The guidelines must be a valid JSON array."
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
        output = await Runner.run(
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
            if self.config.judge_backend == "agent_as_judge":
                self.tool_manager.register_server(env_name, str(code_path))
            context.code = new_code
            context.code_revised = True

        return EnvGenState.Judging

    async def judge(self, context: EnvGenContext) -> EnvGenState:
        """Judge the code with the configured backend: test or agent-as-judge."""
        if self.config.judge_backend == "test":
            return await self.test(context)

        if not context.code:
            return EnvGenState.Coding

        # Build the judge system prompt
        env_name = context.env_name
        tools = self.tool_manager.filter_tools([env_name]) + [DUMP_STATE_DIFF_TOOL]
        instruction = AGENT_JUDGE_PROMPT.format(guidelines=context.draft_guidelines)
        context.judge_prompt = self.template.build_system(instruction, tools)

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
            self.context_manager.close_session(id=context.id, sub_id=self.judge_agent.name) # refresh judge session after reseeding

        # Set recheck prompt for agent-as-judge
        recheck = context.code_revised and not reseed
        context.code_revised = False
        if recheck:
            self.context_manager.set_prompt(
                id=context.id, sub_id=self.judge_agent.name,
                new_prompt=AGENT_JUDGE_RECHECK_PROMPT.format(
                    code=context.code, checklist=seed.verdict.checklist if seed.verdict else "None recorded.",
                ),
            )

        # Run the agent-as-judge
        verdict = await self._judge_one(context, seed=seed, sub_id=self.judge_agent.name)
        seed.full_trajectory.extend(verdict.trajectory)
        seed.verdict = verdict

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
        self.context_manager.set_prompt(
            id=context.id,
            sub_id=self.code_agent.name,
            new_prompt=CODE_REVISE_PROMPT.format(
                code=context.code,
                design_guidelines=context.draft_guidelines,
                feedback=verdict.feedback,
            ),
        )
        self.tool_manager.close_client(client_id)
        self.context_manager.close_session(id=context.id, sub_id=self.code_agent.name) # refresh code agent after judge feedback
        return EnvGenState.Coding

    @retry("test_agent")
    async def test(self, context: EnvGenContext) -> EnvGenState:
        """Test the code against each guideline by generating test script."""
        code = context.code
        if not code:
            return EnvGenState.Coding

        # Check prior test script
        test_path = self.config.temp_folder / f"{context.env_name}_test.py"
        test_script = test_path.read_text(encoding="utf-8") if test_path.exists() else None

        # Prepare session and prompt
        agent = self.test_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            guidelines = BASIC_GUIDELINES + context.guidelines
            guidelines_text = "\n".join(f"[G{i}] {item}" for i, item in enumerate(guidelines, 1))
            if test_script:
                test_script_text = (
                    "Here is the prior test script. You may rewrite it with `write_test` or adapt it with `edit_test`.\n"
                    f"```python\n{test_script}\n```"
                )
            else:
                test_script_text = "This is the first validation round. Write a fresh test script with `write_test`."
            prompt = VALIDATE_AGENT_USER_PROMPT.format(
                code=code, test_script=test_script_text, guidelines=guidelines_text,
            )

        # Reset per-round tool-call budgets before running the agent
        context.tool_calls = {}

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the agent output and route feedback back to code agent on failure
        assert "checklist" in output_json, "Your final output must include the XML tag <checklist></checklist>."
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        if not output_json["decision"]:
            assert "feedback" in output_json, "Your final output must include the XML tag <feedback></feedback> when decision is false."
            self.context_manager.set_prompt(id=context.id, sub_id=self.code_agent.name, new_prompt=output_json["feedback"])
            next_state = EnvGenState.Coding
        else:
            next_state = EnvGenState.Terminated

        # Reset so that the next code version is validated fresh
        self.context_manager.close_session(id=context.id, sub_id=agent.name)
        return next_state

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
                        "trajectory": seed.full_trajectory,
                    }
                ],
            }
            judge_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            self.logger.logger.info("✅ Judge artifacts saved to %s", judge_path)

        # 2. On success, register the environment in the config:
        if success:
            config_path = self.config.environment_config_path
            try:
                registry = json.loads(config_path.read_text(encoding="utf-8"))
                if not isinstance(registry, dict):
                    registry = {}
            except (json.JSONDecodeError, OSError):
                registry = {}
            registry[env_name] = {
                "mode": self.config.mode.value,
                "version": "v1",
                "path": tool_path.as_posix(),
            }
            config_path.write_text(
                json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.logger.logger.info("📒 Registered %s in %s", env_name, config_path)

        # 3. Clean up temp files
        self.tool_manager.unregister_server(env_name)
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
            await self.terminate(context, success=(state == EnvGenState.Terminated))
