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
    EVOLVE_AGENT_PROMPT, EVOLVE_PROPOSE_USER_PROMPT, EVOLVE_MUTATE_USER_PROMPT, EVOLVE_REPAIR_USER_PROMPT,
    SOLVE_AGENT_PROMPT, SOLVE_INTERACTION_RULE,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
    SELECT_AGENT_PROMPT, SELECT_AGENT_USER_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)

STOP_TOKEN = "###STOP###"


class QueryGenState(Enum):
    Planning = "plan"
    Evolving = "evolve"
    Solving = "solve"
    Selecting = "select"
    Terminated = "terminate"


class QueryGenMode(Enum):
    NoUser = "no_user"
    User = "user"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    seed_model: str = "deepseek"
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    evaluate_model: str = "deepseek"
    select_model: str = "deepseek"
    user_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_agent_turns: int = 15
    max_turns: int = 3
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
class QueryAttempt:
    """One pass_k attempt at a turn's query, together with its judgement."""
    trajectory: List[dict] = field(default_factory=list)
    final_state: Dict[str, dict] = field(default_factory=dict)
    state_diff: str = ""
    decision: bool = False


@dataclass
class QueryTurn:
    init_state: Dict[str, dict] = field(default_factory=dict)

    # Query
    query: str = ""
    goals: str = ""
    answer: str = ""

    # Pass_k attempts
    attempts: List[QueryAttempt] = field(default_factory=list)
    acc: float = 0.0

    # Gold attempt
    gold_trajectory: Optional[List[dict]] = None
    gold_state: Dict[str, dict] = field(default_factory=dict)

    # Evolve Loop
    evolve_step: int = 0
    mode: str = "propose"
    history: List[dict] = field(default_factory=list)

    @property
    def correct(self) -> List[QueryAttempt]:
        """The attempts judged correct."""
        return [a for a in self.attempts if a.decision]


@dataclass
class QueryGenContext:
    config: QueryGenConfig
    id: str

    # Envs
    scenario: str = ""
    envs: List[str] = field(default_factory=list)
    init_state: Dict[str, dict] = field(default_factory=dict)
    assistant_tools: List[dict] = field(default_factory=list)
    assistant_prompt: str = ""

    # Turns
    turns: List[QueryTurn] = field(default_factory=list)
    current_turn: Optional[QueryTurn] = None
    best_turn: Optional[QueryTurn] = None  # Fallback to best_turn if current_turn is unsolveable


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)
        self.rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.seed_model = self._load_model(self.config.seed_model)
        self.evolve_model = self._load_model(self.config.evolve_model)
        self.solve_model = self._load_model(self.config.solve_model)
        self.evaluate_model = self._load_model(self.config.evaluate_model)
        self.select_model = self._load_model(self.config.select_model)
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
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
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
        self.select_agent = Agent(
            name="SelectAgent",
            model=self.select_model,
            model_settings=self.model_settings,
            instructions=SELECT_AGENT_PROMPT,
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

    def _prepare_assistent_context(self, context: QueryGenContext) -> None:
        """Get assistant tools and system prompt."""
        tools = self.tool_manager.filter_tools(context.envs)
        context.assistant_tools = tools
        interaction_rule = SOLVE_INTERACTION_RULE if self.config.mode == QueryGenMode.User else ""
        instruction = SOLVE_AGENT_PROMPT.format(interaction_rule=interaction_rule)
        context.assistant_prompt = self.template.build_system(instruction, tools)

    def _render_environments(self, env_names: List[str]) -> str:
        """Render the sampled environments (name, domain, description) for the PlanAgent."""
        sections = []
        for name in env_names:
            sketch = load_sketch(name, self.config.sketch_folder)
            domain = sketch.get("domain") or "uncategorized"
            description = (sketch.get("description") or "").strip()
            sections.append(f"## {name} (domain: {domain})\n{description}")
        return "\n\n".join(sections)

    def _render_state_diff(self, init_state: Dict[str, dict], final_state: Dict[str, dict]) -> str:
        """Render the diff between the initial and final environment state."""
        blocks = []
        for env in sorted(final_state):
            changes = diff_dict(init_state.get(env, {}), final_state[env])
            if changes:
                blocks.append(f"## {env}\n" + "\n".join(changes))
        return "\n\n".join(blocks) if blocks else "No environment state changed."

    def _format_trajectory(self, trajectory: List[dict]) -> str:
        """Render one trajectory."""
        lines = []
        for step in trajectory:
            role, content = step["role"], step["content"]
            if role in ("tool_call", "tool_response"):
                content = json.dumps(content, ensure_ascii=False)
            lines.append(f"[{role}] {content}")
        return "\n".join(lines)

    def _render_trajectories(self, turn: QueryTurn, max_correct: int = 2, max_failed: int = 2) -> str:
        """Render multiple trajectories."""
        correct = [a for a in turn.attempts if a.decision][:max_correct]
        wrong = [a for a in turn.attempts if not a.decision][:max_failed]
        blocks = [
            f"## Successful Attempt {i}\n{self._format_trajectory(a.trajectory)}"
            for i, a in enumerate(correct)
        ]
        blocks += [
            f"## Failed Attempt {i}\n{self._format_trajectory(a.trajectory)}"
            for i, a in enumerate(wrong)
        ]
        return "\n\n".join(blocks) if blocks else "No trajectories."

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

        # Seed the environment state for each env
        for env in context.envs:
            if env not in context.init_state:
                await self._seed_state(context, env)

        # Render assistant system prompt for convenience
        self._prepare_assistent_context(context)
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
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="plan", agent=agent, output=output)

        # Validate the agent output
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        context.scenario = output_json["scenario"]

    @retry("seed_agent")
    async def _seed_state(self, context: QueryGenContext, env: str) -> None:
        """Generate and validate the initial database state for ONE environment."""
        # Prepare session and prompt
        agent = self.seed_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            seeded = context.init_state
            prompt = SCHEMA_AGENT_USER_PROMPT.format(
                scenario=context.scenario,
                generated=json.dumps(seeded, ensure_ascii=False, indent=2) if seeded else "None",
                env_name=env,
                schema=self.tool_manager.get_config_schema(env, mode="Python"),
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=f"schema:{env}", agent=agent, output=output)

        # Validate the agent output against the environment's Pydantic schema
        assert "schema" in output_json, "Your final output must include the XML tag <schema></schema>."
        env_state = output_json["schema"]
        result = self.tool_manager.validate_config(env, env_state)
        assert result.startswith("Successfully"), result
        context.init_state[env] = env_state

    @retry("evolve_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Propose a fresh query, mutate the current query harder, or repair it toward solvability."""
        # Start a new turn
        if context.current_turn is None:
            last_state = context.turns[-1].gold_state if context.turns else context.init_state
            context.current_turn = QueryTurn(init_state=deepcopy(last_state))
            context.best_turn = None

        # Prepare prompt and session
        agent = self.evolve_agent
        turn = context.current_turn
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            if turn.evolve_step == 0:
                # Propose
                turn.mode = "propose"
                prompt = EVOLVE_PROPOSE_USER_PROMPT.format(
                    scenario=context.scenario,
                    tools=render_tools(context.assistant_tools),
                    init_state=json.dumps(turn.init_state, ensure_ascii=False, indent=2),
                )
            elif len(turn.correct) == 0:
                # Repair
                turn.mode = "repair"
                prompt = EVOLVE_REPAIR_USER_PROMPT.format(
                    query=turn.query,
                    n_total=len(turn.attempts),
                    trajectories=self._render_trajectories(turn, max_failed=3),
                )
            else:
                # Mutate
                turn.mode = "mutate"
                prompt = EVOLVE_MUTATE_USER_PROMPT.format(
                    query=turn.query,
                    n_correct=len(turn.correct),
                    n_total=len(turn.attempts),
                    trajectories=self._render_trajectories(turn),
                )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id="evolve", agent=agent, output=output)

        # Validate the agent output
        assert "goals" in output_json, "Your final output must include the XML tag <goals></goals>."
        assert "query" in output_json, "Your final output must include the XML tag <query></query>."
        assert "answer" in output_json, "Your final output must include the XML tag <answer></answer>."
        turn.goals = output_json["goals"]
        turn.query = output_json["query"]
        turn.answer = output_json["answer"]
        return QueryGenState.Solving

    async def solve(self, context: QueryGenContext) -> QueryGenState:
        """Solve the current turn's query k times independently and judge each attempt."""
        turn = context.current_turn

        # Run the solver and record each attempt
        solutions = await asyncio.gather(
            *(self._solve_one(context, k) for k in range(self.config.pass_k))
        )
        turn.attempts = [
            QueryAttempt(
                trajectory=trajectory,
                final_state=final_state,
                state_diff=self._render_state_diff(turn.init_state, final_state),
            )
            for trajectory, final_state in solutions
        ]

        # Judge each attempt, then write the decisions back onto the attempts
        decisions = await asyncio.gather(
            *(self._evaluate_one(context, k) for k in range(len(turn.attempts)))
        )
        for attempt, decision in zip(turn.attempts, decisions):
            attempt.decision = decision
        turn.acc = sum(decisions) / len(decisions) if decisions else 0.0
        self.logger.logger.info(
            "🎯 Accuracy: %.2f (%d/%d) | evolve_step %d", turn.acc, len(turn.correct), len(decisions), turn.evolve_step,
        )

        # Record this evolve step so the saved sample carries the full accuracy-over-evolution curve.
        turn.history.append({
            "evolve_step": turn.evolve_step,
            "mode": turn.mode,
            "query": turn.query,
            "acc": turn.acc,
            "n_correct": len(turn.correct),
            "n_total": len(decisions),
        })

        # Snapshot the hardest solvable version
        if turn.acc > 0.0 and (context.best_turn is None or turn.acc < context.best_turn.acc):
            context.best_turn = deepcopy(turn)

        # Evolve budget exhausted
        if turn.evolve_step >= self.config.max_evolve:
            if context.best_turn is not None:
                # best_turn is an earlier snapshot; carry the complete evolve history onto it.
                context.best_turn.history = turn.history
                self.logger.logger.info("🏁 Finish evolving with acc %.2f.", context.best_turn.acc)
                context.current_turn = context.best_turn
                return QueryGenState.Selecting
            self.logger.logger.info("🗑️ Finish evolving without a solvable version.")
            return QueryGenState.Terminated


        # Accept
        if turn.acc > 0 and turn.acc <= self.config.accept_threshold:
            return QueryGenState.Selecting

        # Evolve again
        turn.evolve_step += 1
        return QueryGenState.Evolving

    async def _solve_one(self, context: QueryGenContext, k: int) -> Tuple[List[dict], Dict[str, dict]]:
        """Tool Agentic Loop."""
        agent = self.solve_agent
        sid = f"{context.id}:solve:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        init_state = context.current_turn.init_state
        query = context.current_turn.query
        prompt = query
        trajectory = [{"role": "user", "content": query}]
        client_ids = {}
        final_state = {}

        def get_client(env: str) -> str:
            client_id = client_ids.get(env)
            if client_id is None:
                client_id = f"{env}-{context.id}-{k}"
                self.tool_manager.get_or_create_client(client_id, init_state[env])
                client_ids[env] = client_id
            return client_id

        # Start the tool agentic loop
        try:
            for _ in range(self.config.max_solve_turns):
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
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
                        server = self.tool_manager.resolve_server(tc.name)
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
            # close_client returns each client's final state; capture it before discarding.
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            self.context_manager.close_session(sid)

        return trajectory, final_state

    async def _evaluate_one(self, context: QueryGenContext, k: int) -> bool:
        """Judge the k-th solve attempt of the current turn; return whether it succeeded."""
        # Prepare session and prompt
        turn = context.current_turn
        attempt = turn.attempts[k]
        agent = self.evaluate_agent
        sid = f"{context.id}:eval:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        prompt = EVALUATE_AGENT_USER_PROMPT.format(
            scenario=context.scenario,
            query=turn.query,
            answer=turn.answer,
            trajectory=self._format_trajectory(attempt.trajectory),
            state_diff=attempt.state_diff,
        )

        try:
            for retry_idx in range(self.config.max_retries + 1):
                try:
                    output = await Runner.run(
                        agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                    )
                    output_json = await self.log(id=context.id, sub_id=f"eval:{k}", agent=agent, output=output)
                    assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
                    return output_json["decision"]
                except Exception as e:
                    self.logger.logger.warning("Evaluate attempt %d retry %d: %s", k, retry_idx, e)
                    prompt = f"Error: {e!r}. Please retry and include <decision>true|false</decision>."
            return False
        finally:
            self.context_manager.close_session(sid)

    @retry("select_agent")
    async def select(self, context: QueryGenContext) -> QueryGenState:
        """Select the gold attempt."""
        turn = context.current_turn
        correct_idx = [k for k, a in enumerate(turn.attempts) if a.decision]

        if len(correct_idx) == 0:
            gold_k = None
        elif len(correct_idx) == 1:
            gold_k = correct_idx[0]
        else:
            # Prepare prompt and session
            agent = self.select_agent
            session = self.context_manager.get_session(agent=agent.name, id=context.id)
            prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
            if prompt is None:
                candidates = "\n\n".join(
                    f"## Attempt {i}\n{self._format_trajectory(turn.attempts[k].trajectory)}"
                    for i, k in enumerate(correct_idx)
                )
                prompt = SELECT_AGENT_USER_PROMPT.format(
                    query=turn.query,
                    answer=turn.answer,
                    candidates=candidates,
                )

            # Run the agent
            output = await Runner.run(
                agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
            )
            output_json = await self.log(id=context.id, sub_id="select", agent=agent, output=output)

            # Validate the agent output
            assert "selection" in output_json, "Your final output must include the XML tag <selection></selection>."
            selected_idx = int(output_json["selection"])
            gold_k = correct_idx[selected_idx]

        # Record the gold attempt
        if gold_k is not None:
            gold = turn.attempts[gold_k]
            turn.gold_trajectory = gold.trajectory
            turn.gold_state = gold.final_state
        context.turns.append(turn)

        # Close the whole session
        self.context_manager.close_session(context.id)

        # Route to next state
        if len(context.turns) < self.config.max_turns and gold_k:
            self.logger.logger.info("➡️ Turn %d succeed; starting the next turn.", len(context.turns))
            context.current_turn = None
            context.best_turn = None
            return QueryGenState.Evolving
        return QueryGenState.Terminated

    async def terminate(self, context: QueryGenContext, success: bool = False) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{self.config.seed}"

        # Save the sample
        if success:
            sample = {
                "id": context.id,
                "mode": self.config.mode.value,
                "envs": context.envs,
                "scenario": context.scenario,
                "init_state": context.init_state,
                "turns": [asdict(turn) for turn in context.turns],
            }
            save_path = self.config.save_folder / f"{name}.json"
            save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
            self.logger.logger.info("✅ Query sample saved to %s", save_path)

        # Dump log
        log_filename = f"{name}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        # Close session
        self.context_manager.close_session(context.id)

    async def gen(self, ckpt_path: Optional[str | Path] = None):
        context = QueryGenContext(config=self.config, id=uuid4().hex)

        # Resume from checkpoint if provided
        if ckpt_path:
            try:
                ckpt = json.loads(Path(ckpt_path).read_text(encoding="utf-8"))
                context.envs = ckpt["envs"]
                context.scenario = ckpt["scenario"]
                context.init_state = ckpt["init_state"]
                self._prepare_assistent_context(context)
                self.logger.logger.info(
                    "📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs)
                )
                state = QueryGenState.Evolving
            except Exception as e:
                self.logger.logger.error("❌ Failed to resume from checkpoint %s", ckpt_path)
                state = QueryGenState.Planning
        else:
            state = QueryGenState.Planning
        
        # Start the main loop
        try:
            for iteration in range(self.config.max_turns * self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                if state == QueryGenState.Planning:
                    state = await self.plan(context)
                elif state == QueryGenState.Evolving:
                    state = await self.evolve(context)
                elif state == QueryGenState.Solving:
                    state = await self.solve(context)
                elif state == QueryGenState.Selecting:
                    state = await self.select(context)
                elif state == QueryGenState.Terminated:
                    break
        except Exception as e:
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs")
        finally:
            await self.terminate(context, success=(state == QueryGenState.Terminated))
