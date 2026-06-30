import asyncio
import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

import random

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.utils.decorator import retry
from src.utils.diff import diff_dict
from src.utils.sample import sample_environments
from src.utils.sketch import load_sketch
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains, read_sketch,
)
from src.gen.query_gen.instructions import (
    get_solve_agent_instructions,
    get_user_agent_instructions,
)
from src.gen.query_gen.prompts import (
    PLAN_AGENT_PROMPT, PLAN_AGENT_USER_PROMPT,
    SCHEMA_AGENT_PROMPT, SCHEMA_AGENT_USER_PROMPT,
    EVOLVE_AGENT_PROMPT, EVOLVE_AGENT_USER_PROMPT,
    SOLVE_AGENT_PROMPT, SOLVE_INTERACTION_RULE,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
    FILTER_AGENT_PROMPT, FILTER_AGENT_USER_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)

STOP_TOKEN = "###STOP###"


class QueryGenState(Enum):
    Planning = "plan"
    Evolving = "evolve"
    Solving = "solve"
    Filtering = "filter"
    Terminated = "terminate"


class QueryGenMode(Enum):
    NoUser = "no_user"
    User = "user"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    evaluate_model: str = "deepseek"
    user_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_turns: int = 15
    mode: QueryGenMode | str = QueryGenMode.NoUser

    # Environment sampling
    sample_strategy: str = "naive"
    min_envs: int = 1
    max_envs: int = 4
    seed: int = 42

    # Solve / Evaluate
    pass_k: int = 8
    max_solve_turns: int = 8
    max_interaction_turns: int = 5

    # Difficulty evolution
    max_evolve: int = 3
    accept_threshold: float = 0.5

    # File management
    environment_config_path: str = "config/environment_config.json"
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
class QueryTurn:
    # Query
    query: str = ""
    goals: str = ""
    answer: str = ""

    # Config
    init_config: Dict[str, dict] = field(default_factory=dict)
    final_config: Dict[str, dict] = field(default_factory=dict)

    # Pass_k Trajectories
    trajectories: List[List[dict]] = field(default_factory=list)
    final_configs: List[Dict[str, dict]] = field(default_factory=list)
    state_diffs: List[str] = field(default_factory=list)
    decisions: List[bool] = field(default_factory=list)

    # Selected Ground Truth
    gts: Optional[List[dict]] = None
    acc: float = 0.0

    # Evolve Loop
    evolve_step: int = 0

    @property
    def correct(self) -> List[List[dict]]:
        """The trajectories of the attempts judged correct."""
        return [t for t, ok in zip(self.trajectories, self.decisions) if ok]


@dataclass
class QueryGenContext:
    """Typed context threaded through a single QueryGen run."""
    config: QueryGenConfig
    id: str

    # Envs
    scenario: str = ""
    envs: List[str] = field(default_factory=list)
    configs: Dict[str, dict] = field(default_factory=dict)
    assistant_tools: List[dict] = field(default_factory=list)
    assistant_prompt: str = ""

    # Turns
    turns: List[QueryTurn] = field(default_factory=list)
    current_turn: Optional[QueryTurn] = None
    best_turn: Optional[QueryTurn] = None # Fallback to best_turn if current_turn is unsolveable


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)
        self.rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.evolve_model = self._load_model(self.config.evolve_model)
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
            tools=[search, batch_search, extract, get_sub_domains, read_sketch],
        )
        self.schema_agent = Agent(
            name="SchemaAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=SCHEMA_AGENT_PROMPT,
        )
        self.evolve_agent = Agent(
            name="EvolveAgent",
            model=self.evolve_model,
            model_settings=self.model_settings,
            instructions=EVOLVE_AGENT_PROMPT,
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
        self.filter_agent = Agent(
            name="FilterAgent",
            model=self.evaluate_model,
            model_settings=self.model_settings,
            instructions=FILTER_AGENT_PROMPT,
        )
        # User-mode simulator agents (scaffolding; unused in NoUser mode).
        self.user_agent = Agent(
            name="UserAgent",
            model=self.user_model,
            model_settings=self.model_settings,
            instructions=get_user_agent_instructions,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _render_environments(self, env_names: List[str]) -> str:
        """Render the sampled environments (name, domain, description) for the PlanAgent."""
        sections = []
        for name in env_names:
            sketch = load_sketch(name, self.config.sketch_folder)
            domain = sketch.get("domain") or "uncategorized"
            description = (sketch.get("description") or "").strip()
            sections.append(f"## {name} (domain: {domain})\n{description}")
        return "\n\n".join(sections)

    def _build_current_task(self, context: QueryGenContext) -> str:
        """Render the '# Current Task' block for evolve agent."""
        turn = context.current_turn
        if turn is None or not turn.query:
            return ("There is no current task. Please design a natural and solvable task based on the scenario and environments.")
        return (f"Current query:\n{turn.query}\n\n"
                "The solver completed this too easily. Revise the request to be substantially "
                "harder while keeping it solvable.")

    def _render_state_diff(self, init_config: Dict[str, dict], final_config: Dict[str, dict]) -> str:
        """Render the diff between initial config and final config."""
        blocks = []
        for env in sorted(final_config):
            changes = diff_dict(init_config.get(env, {}), final_config[env])
            if changes:
                blocks.append(f"## {env}\n" + "\n".join(changes))
        return "\n\n".join(blocks) if blocks else "No environment state changed."

    def _format_trajectory(self, trajectory: List[dict]) -> str:
        """Render a solve trajectory as a labeled, readable transcript."""
        lines = []
        for step in trajectory:
            role, content = step["role"], step["content"]
            if role in ("tool_call", "tool_response"):
                content = json.dumps(content, ensure_ascii=False)
            lines.append(f"[{role}] {content}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # States
    # ------------------------------------------------------------------

    async def plan(self, context: QueryGenContext) -> QueryGenState:
        """Sample environments, plan a cohesive scenario, and seed each environment's config."""
        # Sample environments
        if not context.envs:
            available = self.tool_manager.servers
            if not available:
                raise ValueError("No environments are registered; nothing to sample.")
            envs = sample_environments(
                available, self.config.min_envs, self.config.max_envs,
                strategy=self.config.sample_strategy, rng=self.rng,
            )
            self.logger.logger.info("🎲 Sampled %d environment(s): %s", len(envs), ", ".join(envs))
            context.envs = envs

        # Plan a cohesive scenario
        await self._plan_scenario(context)

        # Seed configs for each envs
        for env in context.envs:
            if env not in context.configs:
                await self._seed_config(context, env)

        # Render assistant system prompt for convenience
        tools = self.tool_manager.filter_tools(context.envs)
        context.assistant_tools = tools
        interaction_rule = SOLVE_INTERACTION_RULE if self.config.mode == QueryGenMode.User else ""
        instruction = SOLVE_AGENT_PROMPT.format(interaction_rule=interaction_rule)
        context.assistant_prompt = self.template.build_system(instruction, tools)
        return QueryGenState.Evolving

    @retry("plan_agent")
    async def _plan_scenario(self, context: QueryGenContext) -> None:
        """Design a real-world scenario that ties the sampled environments together."""
        if context.scenario:
            return

        # Prepare session and prompt
        agent = self.plan_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            environments = self._render_environments(context.envs)
            prompt = PLAN_AGENT_USER_PROMPT.format(environments=environments)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="plan", agent=agent, output=output)

        # Validate the agent output
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        context.scenario = output_json["scenario"]

    @retry("schema_agent")
    async def _seed_config(self, context: QueryGenContext, env: str) -> None:
        """Generate and validate database config for ONE environment."""
        # Prepare session and prompt
        agent = self.schema_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            generated = context.configs
            prompt = SCHEMA_AGENT_USER_PROMPT.format(
                scenario=context.scenario,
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
        context.configs[env] = config

    @retry("evolve_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Propose a new query or revise the previous query."""
        # Prepare prompt and session
        agent = self.evolve_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = EVOLVE_AGENT_USER_PROMPT.format(
                scenario=context.scenario,
                tools=render_tools(context.assistant_tools),
                configs=json.dumps(context.configs, ensure_ascii=False, indent=2),
                current=self._build_current_task(context),
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="evolve", agent=agent, output=output)

        # Validate the agent output
        assert "goals" in output_json, "Your final output must include the XML tag <goals></goals>."
        assert "query" in output_json, "Your final output must include the XML tag <query></query>."
        assert "answer" in output_json, "Your final output must include the XML tag <answer></answer>."

        # Propose a fresh turn, or revise the in-flight candidate harder in place.
        turn = context.current_turn or QueryTurn()
        turn.goals = output_json["goals"]
        turn.query = output_json["query"]
        turn.answer = output_json["answer"]
        context.current_turn = turn
        return QueryGenState.Solving

    async def solve(self, context: QueryGenContext) -> QueryGenState:
        """Solve the current turn's query k times independently and judge each attempt."""
        turn = context.current_turn
        turn.init_config = context.configs

        solved = await asyncio.gather(
            *(self._solve_one(context, k) for k in range(self.config.pass_k))
        )
        trajectories = [trajectory for trajectory, _ in solved]
        final_configs = [final_config for _, final_config in solved]

        # Diff each attempt's final state against the turn's initial config.
        state_diffs = [self._render_state_diff(turn.init_config, fc) for fc in final_configs]

        decisions = await asyncio.gather(
            *(self._evaluate_one(context, k, traj, diff)
              for k, (traj, diff) in enumerate(zip(trajectories, state_diffs)))
        )

        # Record this evolve iteration's pass_k results onto the turn.
        turn.trajectories = trajectories
        turn.final_configs = final_configs
        turn.state_diffs = state_diffs
        turn.decisions = list(decisions)
        turn.acc = sum(decisions) / len(decisions) if decisions else 0.0
        self.logger.logger.info(
            "🎯 Accuracy: %.2f (%d/%d) | evolve_step %d", turn.acc, len(turn.correct), len(decisions), turn.evolve_step,
        )

        # Unsolvable (acc == 0): the task is too hard. Abandon it and fall back to the last
        # solvable version; if none exists yet, abandon this sample entirely.
        if turn.acc == 0.0:
            if context.best_turn is not None:
                self.logger.logger.info("↩️  Task unsolvable; falling back to the previous solvable version.")
                context.current_turn = context.best_turn
                return QueryGenState.Filtering
            self.logger.logger.info("🗑️  Task unsolvable and no solvable fallback exists; abandoning sample.")
            return QueryGenState.Terminated

        # Solvable → snapshot this version as the latest solvable fallback.
        context.best_turn = deepcopy(turn)

        # Accept when hard enough, or when the evolve budget is exhausted.
        if turn.acc <= self.config.accept_threshold or turn.evolve_step >= self.config.max_evolve:
            return QueryGenState.Filtering

        # Too easy and budget remains → evolve the query harder.
        turn.evolve_step += 1
        return QueryGenState.Evolving

    async def _solve_one(self, context: QueryGenContext, k: int) -> Tuple[List[dict], Dict[str, dict]]:
        """Tool Agentic Loop. Returns the trajectory and the final config of each touched env."""
        agent = self.solve_agent
        sid = f"{context.id}:solve:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        configs = context.configs
        query = context.current_turn.query
        prompt = query
        trajectory = [{"role": "user", "content": query}]
        client_ids = {}
        final_config = {}

        def get_client(env: str) -> str:
            client_id = client_ids.get(env)
            if client_id is None:
                client_id = f"{env}-{context.id}-{k}"
                self.tool_manager.get_or_create_client(client_id, configs[env])
                client_ids[env] = client_id
            return client_id

        # Start the tool agentic loop
        try:
            for _ in range(self.config.max_solve_turns):
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                await self.log(id=context.id, sub_id=f"solve:{k}", agent=agent, output=output)
                tool_calls = self.template.tool_parser.extract_tool_calls(output.final_output)

                if tool_calls:
                    trajectory.append({
                        "role": "tool_call",
                        "content": [{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls],
                    })
                    tool_responses = []
                    for tc in tool_calls:
                        server, _ = tc.name.split("_", 1)
                        tool_responses.append(self.tool_manager.call_tool(get_client(server), tc.name, tc.arguments))
                    trajectory.append({
                        "role": "tool_response",
                        "content": tool_responses
                    })
                    prompt = self.template.tool_parser.format_tool_responses(tool_responses)
                else:
                    trajectory.append({
                        "role": "assistant",
                        "content": output.final_output
                    })
                    break
        except Exception as e:
            self.logger.logger.warning("❌ Solve attempt %d failed: %s", k, e)
        finally:
            # close_client returns each client's final config; capture it before discarding.
            for env, client_id in client_ids.items():
                final_config[env] = self.tool_manager.close_client(client_id)
            self.context_manager.close_session(sid)

        return trajectory, final_config

    async def _evaluate_one(self, context: QueryGenContext, k: int, trajectory: List[dict], state_diff: str) -> bool:
        """Judge a single solve attempt; return whether it correctly completed the task."""
        agent = self.evaluate_agent
        sid = f"{context.id}:eval:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        prompt = EVALUATE_AGENT_USER_PROMPT.format(
            scenario=context.scenario,
            query=context.current_turn.query,
            answer=context.current_turn.answer,
            trajectory=self._format_trajectory(trajectory),
            state_diff=state_diff,
        )

        for attempt in range(self.config.max_retries + 1):
            try:
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                output_json = await self.log(id=context.id, sub_id=f"eval:{k}", agent=agent, output=output)
                assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
                return output_json["decision"]
            except Exception as e:
                self.logger.logger.warning("Evaluate attempt %d retry %d: %s", k, attempt, e)
                prompt = f"Error: {e!r}. Please retry and include <decision>true|false</decision>."

        return False

    @retry("filter_agent")
    async def filter(self, context: QueryGenContext) -> QueryGenState:
        """Select the best correct attempt of the current turn as its gold, then lock the turn."""
        turn = context.current_turn
        # Indices (into the pass_k lists) of the attempts judged correct.
        correct_idx = [k for k, ok in enumerate(turn.decisions) if ok]

        def lock(gold_k: Optional[int]) -> QueryGenState:
            """Record the gold attempt's trajectory + end state and append the turn."""
            if gold_k is not None:
                turn.gts = turn.trajectories[gold_k]
                turn.final_config = turn.final_configs[gold_k]
            context.turns.append(turn)
            return QueryGenState.Terminated

        # Trivial cases: no judgement needed.
        if len(correct_idx) <= 1:
            return lock(correct_idx[0] if correct_idx else None)

        agent = self.filter_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            candidates = "\n\n".join(
                f"## Attempt {i}\n{self._format_trajectory(turn.trajectories[k])}"
                for i, k in enumerate(correct_idx)
            )
            prompt = FILTER_AGENT_USER_PROMPT.format(
                query=turn.query,
                answer=turn.answer,
                candidates=candidates,
            )

        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="filter", agent=agent, output=output)

        assert "selection" in output_json, "Your final output must include the XML tag <selection></selection>."
        try:
            index = int(output_json["selection"])
        except (TypeError, ValueError):
            index = 0
        index = index if 0 <= index < len(correct_idx) else 0
        return lock(correct_idx[index])

    async def terminate(self, context: QueryGenContext) -> None:
        """Persist the accepted query sample, dump the run log, and close sessions."""
        # Readable, run-identifying name: timestamp + seed (not the opaque uuid).
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{self.config.seed}"

        # Save the sample (scenario + seeded configs + locked turns) if the run produced one.
        if context.turns:
            sample = {
                "id": context.id,
                "mode": self.config.mode.value,
                "envs": context.envs,
                "scenario": context.scenario,
                "configs": context.configs,
                "turns": [asdict(turn) for turn in context.turns],
            }
            save_path = self.config.save_folder / f"{name}.json"
            save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
            self.logger.logger.info("✅ Query sample saved to %s", save_path)

        # Dump log and close sessions for this request.
        log_filename = f"{name}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)
        self.context_manager.close_session(context.id)

    async def gen(self):
        context = QueryGenContext(
            config=self.config,
            id=uuid4().hex,
        )

        state = QueryGenState.Planning
        try:
            for iteration in range(self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                if state == QueryGenState.Planning:
                    state = await self.plan(context)
                elif state == QueryGenState.Evolving:
                    state = await self.evolve(context)
                elif state == QueryGenState.Solving:
                    state = await self.solve(context)
                elif state == QueryGenState.Filtering:
                    state = await self.filter(context)
                elif state == QueryGenState.Terminated:
                    break
        except Exception as e:
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs", e)
        finally:
            await self.terminate(context)
