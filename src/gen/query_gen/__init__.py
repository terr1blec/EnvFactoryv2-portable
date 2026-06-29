"""QueryGen — difficulty-controlled tool-use trajectory synthesis.

See README.md for the full design. QueryGen samples 1..N EnvGen environments, seeds them
with realistic state, synthesizes a query solvable with their tools, and evolves the query
harder-but-still-solvable via a propose -> solve(pass@k) -> evaluate -> mutate loop.

The control/stop signal lives entirely in the simulator (NoUser: a turn ends when the
SolveAgent stops calling tools; User: a separate EndConversation judge decides), so the
SolveAgent trajectory stays clean for downstream training/eval.
"""

import asyncio
import json
import os
import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.utils.decorator import retry
from src.gen.query_gen.instructions import (
    get_solve_agent_instructions,
    get_user_agent_instructions,
    get_end_conversation_instructions,
)
from src.gen.query_gen.prompts import (
    PLAN_AGENT_PROMPT, PLAN_AGENT_USER_PROMPT,
    SCHEMA_AGENT_PROMPT, SCHEMA_AGENT_USER_PROMPT,
    PROPOSE_AGENT_PROMPT, PROPOSE_AGENT_USER_PROMPT, EVOLVE_USER_PROMPT,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)

STOP_TOKEN = "###STOP###"


class QueryGenState(Enum):
    Planning = "plan"
    Proposing = "propose"
    Solving = "solve"
    Evolving = "evolve"
    Terminated = "terminate"


class QueryGenMode(Enum):
    """Conversation mode.

    NoUser: the SolveAgent runs autonomously; a turn ends when it stops calling tools.
    User:   a simulated user answers the SolveAgent and an EndConversation judge decides
            when the conversation stops. The stop signal lives in the simulator, never in
            the SolveAgent trace.
    """
    NoUser = "no_user"
    User = "user"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    propose_model: str = "deepseek"
    solve_model: str = "deepseek"
    evaluate_model: str = "deepseek"
    user_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_turns: int = 15
    mode: QueryGenMode = QueryGenMode.NoUser

    # Environment sampling
    min_envs: int = 1
    max_envs: int = 4
    seed: int = 42

    # Solve / Evaluate
    pass_k: int = 4
    max_solve_turns: int = 8
    max_interaction_turns: int = 5

    # Difficulty evolution
    max_evolve: int = 3
    target_acc_hi: float = 0.5

    # File management
    environment_config_path: str = "configs/environment_config.json"
    sketch_folder: str = "envs/sketches"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()

        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.save_folder = Path(self.save_folder)
        self.save_folder.mkdir(parents=True, exist_ok=True)

        self.mode = QueryGenMode(self.mode) if isinstance(self.mode, str) else self.mode


@dataclass
class QueryGenContext:
    """Mutable context threaded through a single QueryGen run."""
    config: QueryGenConfig
    id: str
    step: int = 0
    extra_info: Dict[str, Any] = field(default_factory=dict)


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)
        self.rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.solve_model = self._load_model(self.config.solve_model)
        self.evaluate_model = self._load_model(self.config.evaluate_model)
        self.user_model = self._load_model(self.config.user_model)
        self.model_settings = self._load_model_setting()

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=PLAN_AGENT_PROMPT,
        )
        self.schema_agent = Agent(
            name="SchemaAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=SCHEMA_AGENT_PROMPT,
        )
        self.evolve_agent = Agent(
            name="EvolveAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=PROPOSE_AGENT_PROMPT,
        )
        self.user_agent = Agent(
            name="UserAgent",
            model=self.user_model,
            model_settings=self.model_settings,
            instructions=get_user_agent_instructions,
        )
        self.solve_agent = Agent(
            name="SolveAgent",
            model=self.solve_model,
            model_settings=self.model_settings,
            instructions=get_solve_agent_instructions,
        )
        self.evaluate_agent = Agent(
            name="EvaluateAgent",
            model=self.evaluate_model,
            model_settings=self.model_settings,
            instructions=EVALUATE_AGENT_PROMPT,
        )

    def _sample_environments(self) -> List[str]:
        """Randomly sample 1..N registered environments to compose a scenario over."""
        available = self.tool_manager.servers
        if not available:
            raise ValueError("No environments are registered; nothing to sample.")
        hi = min(self.config.max_envs, len(available))
        lo = min(self.config.min_envs, hi)
        k = self.rng.randint(lo, hi)
        envs = self.rng.sample(available, k)
        self.logger.logger.info("🎲 Sampled %d environment(s): %s", k, ", ".join(envs))
        return envs

    def _load_sketch(self, env_name: str) -> Dict[str, Any]:
        """Load a single environment's sketch (name/description/domain) from disk."""
        sketch_path = self.config.sketch_folder / f"{env_name}.json"
        try:
            sketch = json.loads(sketch_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self.logger.logger.warning("Sketch not found for %s at %s", env_name, sketch_path)
            sketch = {}
        sketch.setdefault("name", env_name)
        return sketch

    def _render_environments(self, env_names: List[str]) -> str:
        """Render the sampled environments (name, domain, description) for the PlanAgent."""
        sections = []
        for name in env_names:
            sketch = self._load_sketch(name)
            domain = sketch.get("domain") or "uncategorized"
            description = (sketch.get("description") or "").strip()
            sections.append(f"## {name} (domain: {domain})\n{description}")
        return "\n\n".join(sections)

    async def plan(self, context: QueryGenContext) -> QueryGenState:
        """Sample environments, plan a cohesive scenario, and seed each environment's config."""
        # Sample the in-scope environments once; the choice is stable across retries.
        context.extra_info.setdefault("configs", {})
        if "envs" not in context.extra_info:
            context.extra_info["envs"] = self._sample_environments()

        # Plan a cohesive scenario over the sampled environments.
        await self._plan_scenario(context)

        # Seed each sampled environment with a scenario-consistent config.
        for env in context.extra_info["envs"]:
            if env not in context.extra_info["configs"]:
                await self._seed_config(context, env)

        return QueryGenState.Proposing

    @retry("plan_agent")
    async def _plan_scenario(self, context: QueryGenContext) -> None:
        """Design a real-world scenario that ties the sampled environments together."""
        if "scenario" in context.extra_info:
            return

        # Prepare session and prompt
        agent = self.plan_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            environments = self._render_environments(context.extra_info["envs"])
            prompt = PLAN_AGENT_USER_PROMPT.format(environments=environments)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="plan", agent=agent, output=output)

        # Validate the agent output
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        context.extra_info["scenario"] = output_json["scenario"]

    @retry("schema_agent")
    async def _seed_config(self, context: QueryGenContext, env: str) -> None:
        """Generate and validate a scenario-consistent initial config for one environment."""
        # Prepare session and prompt
        agent = self.schema_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            generated = context.extra_info["configs"]
            prompt = SCHEMA_AGENT_USER_PROMPT.format(
                scenario=context.extra_info["scenario"],
                generated=json.dumps(generated, ensure_ascii=False, indent=2) if generated else "None",
                env_name=env,
                schema=self.tool_manager.get_config_schema(env, mode="Python"),
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id=f"schema:{env}", agent=agent, output=output)

        # Validate the agent output against the environment's Pydantic schema
        assert "schema" in output_json, "Your final output must include the XML tag <schema></schema>."
        config = output_json["schema"]
        result = self.tool_manager.validate_config(env, config)
        assert result.startswith("Successfully"), result
        context.extra_info["configs"][env] = config

    @retry("propose_agent")
    async def propose(self, context: QueryGenContext) -> QueryGenState:
        pass

    @retry("solve_agent")
    async def solve(self, context: QueryGenContext) -> QueryGenState:
        pass

    @retry("evaluate_agent")
    async def propose(self, context: QueryGenContext) -> QueryGenState:
        pass

    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        # Propose

        # Solve

        # Evaluate
        pass

    async def terminate(self, context: QueryGenContext) -> None:
        """Dump the run log and close sessions for this request."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_filename = f"{timestamp}_{context.id}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        self.context_manager.close_session(context.id)

    async def gen(self):
        context = QueryGenContext(
            config = self.config,
            id = uuid4().hex,
        )
        state = QueryGenState.Planning
        try:
            for iteration in range(self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)
                if state == QueryGenState.Planning:
                    state = await self.plan(context)
                elif state == QueryGenState.Proposing:
                    state = await self.propose(context)
                elif state == QueryGenState.Solving:
                    state = await self.solve_and_evaluate(context)
                elif state == QueryGenState.Evolving:
                    state = await self.evolve(context)
                elif state == QueryGenState.Terminated:
                    break
        except Exception as e:
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs", e)
        finally:
            await self.terminate(context)
