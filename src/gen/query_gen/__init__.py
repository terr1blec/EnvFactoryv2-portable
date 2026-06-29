"""QueryGen — difficulty-controlled tool-use trajectory synthesis.

QueryGen samples 1..N EnvGen environments, plans a cohesive scenario, seeds each environment
with realistic state, proposes a hard-but-solvable query, then evolves it harder via a
``propose -> solve(pass@k) -> evaluate -> evolve`` loop until it is hard enough (accuracy at or
below ``accept_threshold``) or the evolve budget runs out. A correct attempt is judged against a
ProposeAgent-written reference answer (no environment-state diff). The latest solvable version
is kept; a mutation that becomes unsolvable (accuracy 0) reverts to the previous one. Finally a
FilterAgent selects the best correct trajectory as the gold for training.

The SolveAgent runs a manual ReAct loop over the tool template (it generates ``<tool_call>``
text that is parsed and routed to the ToolManager), so its trajectory stays clean for
downstream training. Only NoUser mode is implemented; the User-mode simulator agents remain as
dormant scaffolding.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Tuple
from uuid import uuid4

import random

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.utils.decorator import retry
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
    PROPOSE_AGENT_PROMPT, PROPOSE_AGENT_USER_PROMPT, EVOLVE_USER_PROMPT,
    SOLVE_AGENT_PROMPT, SOLVE_INTERACTION_RULE,
    EVALUATE_AGENT_PROMPT, EVALUATE_AGENT_USER_PROMPT,
    FILTER_AGENT_PROMPT, FILTER_AGENT_USER_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)

STOP_TOKEN = "###STOP###"


class QueryGenState(Enum):
    Planning = "plan"
    Proposing = "propose"
    Solving = "solve"
    Evolving = "evolve"
    Filtering = "filter"
    Terminated = "terminate"


class QueryGenMode(Enum):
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
class QueryGenContext:
    """Mutable context threaded through a single QueryGen run."""
    config: QueryGenConfig
    id: str
    extra_info: Dict[str, Any] = field(default_factory=dict)


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)
        self.rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.propose_model = self._load_model(self.config.propose_model)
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
        self.propose_agent = Agent(
            name="ProposeAgent",
            model=self.propose_model,
            model_settings=self.model_settings,
            instructions=PROPOSE_AGENT_PROMPT,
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

    def _prepare_solve(self, context: QueryGenContext) -> None:
        """Render the SolveAgent's tool list and system prompt once for the sampled envs."""
        tools = self.tool_manager.filter_tools(context.extra_info["envs"])
        context.extra_info["solve_tools"] = tools
        interaction_rule = SOLVE_INTERACTION_RULE if self.config.mode == QueryGenMode.User else ""
        instruction = SOLVE_AGENT_PROMPT.format(interaction_rule=interaction_rule)
        context.extra_info["solve_system"] = self.template.build_system(instruction, tools)

    def _absorb_query(self, context: QueryGenContext, output_json: dict) -> None:
        """Validate and store a (re-)proposed query, intent, and reference answer."""
        assert "query" in output_json, "Your final output must include the XML tag <query></query>."
        assert "reference_answer" in output_json, "Your final output must include the XML tag <reference_answer></reference_answer>."
        context.extra_info["query"] = output_json["query"]
        context.extra_info["reference_answer"] = output_json["reference_answer"]
        context.extra_info["user_intent"] = output_json.get(
            "user_intent", context.extra_info.get("user_intent", "")
        )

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
        # Sample the in-scope environments once; the choice is stable across retries.
        context.extra_info.setdefault("configs", {})
        if "envs" not in context.extra_info:
            available = self.tool_manager.servers
            if not available:
                raise ValueError("No environments are registered; nothing to sample.")
            envs = sample_environments(
                available, self.config.min_envs, self.config.max_envs,
                strategy=self.config.sample_strategy, rng=self.rng,
            )
            self.logger.logger.info("🎲 Sampled %d environment(s): %s", len(envs), ", ".join(envs))
            context.extra_info["envs"] = envs

        # Plan a cohesive scenario over the sampled environments.
        await self._plan_scenario(context)

        # Seed all sampled environments with scenario-consistent configs (validated per env).
        await self._seed_configs(context)

        # Render the SolveAgent's tools/system prompt for this environment scope.
        self._prepare_solve(context)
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
    async def _seed_configs(self, context: QueryGenContext) -> None:
        """Seed all sampled environments in one call; validate each and regenerate only the invalid."""
        agent = self.schema_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        configs = context.extra_info["configs"]
        pending = [env for env in context.extra_info["envs"] if env not in configs]
        if not pending:
            return

        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            schemas = self.tool_manager.get_config_schema(pending, mode="Python")
            prompt = SCHEMA_AGENT_USER_PROMPT.format(
                scenario=context.extra_info["scenario"], schemas=schemas,
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="schema", agent=agent, output=output)

        # Validate each generated config; commit the valid ones, collect feedback for the rest.
        assert "schemas" in output_json, "Your final output must include the XML tag <schemas></schemas>."
        generated = output_json["schemas"]
        assert isinstance(generated, dict), "The <schemas> content must be a JSON object mapping env name to its config."

        errors = []
        for env in pending:
            config = generated.get(env)
            if config is None:
                errors.append(f"- {env}: missing from your output; please include it.")
                continue
            result = self.tool_manager.validate_config(env, config)
            if result.startswith("Successfully"):
                configs[env] = config
            else:
                errors.append(f"- {env}: {result}")

        # Any remaining errors trigger @retry; only the still-invalid envs are regenerated.
        assert not errors, (
            "Some configs are invalid or missing. Regenerate ONLY these (keep the others as-is):\n"
            + "\n".join(errors)
        )

    @retry("propose_agent")
    async def propose(self, context: QueryGenContext) -> QueryGenState:
        """Design the initial hard-but-solvable query and its reference answer."""
        agent = self.propose_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = PROPOSE_AGENT_USER_PROMPT.format(
                scenario=context.extra_info["scenario"],
                tools=render_tools(context.extra_info["solve_tools"]),
                configs=json.dumps(context.extra_info["configs"], ensure_ascii=False, indent=2),
            )

        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="propose", agent=agent, output=output)

        self._absorb_query(context, output_json)
        return QueryGenState.Solving

    @retry("propose_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Mutate the current query harder (and re-derive its reference answer)."""
        agent = self.propose_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            prompt = EVOLVE_USER_PROMPT.format(
                query=context.extra_info["query"],
                feedback=context.extra_info.get("evolve_feedback", "None"),
            )

        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        sub_id = f"evolve:{context.extra_info['evolve_step'] + 1}"
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        self._absorb_query(context, output_json)
        context.extra_info["evolve_step"] += 1
        return QueryGenState.Solving

    async def solve(self, context: QueryGenContext) -> QueryGenState:
        """Solve the query pass@k, judge each attempt, and route by accuracy."""
        # Solve k times independently, then judge each attempt against the reference answer.
        trajectories = await asyncio.gather(
            *(self._solve_once(context, k) for k in range(self.config.pass_k))
        )
        results = await asyncio.gather(
            *(self._evaluate_once(context, k, traj) for k, traj in enumerate(trajectories))
        )
        decisions = [decision for decision, _ in results]
        feedbacks = [feedback for _, feedback in results]
        correct = [traj for traj, decision in zip(trajectories, decisions) if decision]
        accuracy = sum(decisions) / len(decisions) if decisions else 0.0
        self.logger.logger.info(
            "🎯 Accuracy: %.2f (%d/%d) | evolve_step %d",
            accuracy, len(correct), len(decisions), context.extra_info["evolve_step"],
        )

        current = {
            "query": context.extra_info["query"],
            "user_intent": context.extra_info.get("user_intent", ""),
            "reference_answer": context.extra_info["reference_answer"],
            "accuracy": accuracy,
            "evolve_step": context.extra_info["evolve_step"],
            "correct": correct,
            "trajectories": trajectories,
        }

        # Unsolvable: revert to the last solvable version, or re-propose if there is none.
        if accuracy == 0.0:
            best = context.extra_info.get("best")
            if best is not None:
                self.logger.logger.info("↩️  Mutation unsolvable; reverting to the previous version.")
                context.extra_info["accepted"] = best
                return QueryGenState.Filtering
            self.context_manager.add_prompt(
                self.propose_agent.name, context.id,
                "The previous query was unsolvable by the assistant. Propose a clearly solvable "
                "query grounded in the available tools and seeded state.",
            )
            return QueryGenState.Proposing

        # Solvable → this is now the latest solvable version.
        context.extra_info["best"] = current

        # Accept when hard enough, or when the evolve budget is exhausted.
        if accuracy <= self.config.accept_threshold or context.extra_info["evolve_step"] >= self.config.max_evolve:
            context.extra_info["accepted"] = current
            return QueryGenState.Filtering

        # Too easy and budget remains → evolve harder using the "why it was easy" feedback.
        context.extra_info["evolve_feedback"] = "\n".join(f for f in feedbacks if f) or "None"
        return QueryGenState.Evolving

    async def _solve_once(self, context: QueryGenContext, k: int) -> List[dict]:
        """One independent SolveAgent ReAct rollout over isolated environment clients."""
        agent = self.solve_agent
        sid = f"{context.id}:solve:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        envs = context.extra_info["envs"]
        query = context.extra_info["query"]

        # Spin up an isolated client per environment so attempts never share state.
        client_ids = {}
        for env in envs:
            client_id = f"{env}-{context.id}-{k}"
            self.tool_manager.get_or_create_client(client_id, context.extra_info["configs"][env])
            client_ids[env] = client_id

        trajectory: List[dict] = [{"role": "user", "content": query}]
        prompt = query
        try:
            for _ in range(self.config.max_solve_turns):
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                await self.log(id=context.id, sub_id=f"solve:{k}", agent=agent, output=output)

                text = output.final_output or ""
                tool_calls = self.template.tool_parser.extract_tool_calls(text)

                # No tool call → the assistant has answered; the turn ends (NoUser mode).
                if not tool_calls:
                    trajectory.append({"role": "assistant", "content": text})
                    break

                # Record the tool-call turn, execute each call (routing the namespaced name
                # back to its environment client), and feed the responses back.
                trajectory.append({
                    "role": "tool_call",
                    "content": [{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls],
                })
                responses = []
                for tc in tool_calls:
                    env = next((e for e in envs if tc.name.startswith(e.lower() + "_")), None)
                    if env is None:
                        responses.append(f"Error: unknown tool '{tc.name}'.")
                        continue
                    responses.append(self.tool_manager.call_tool(client_ids[env], tc.name, tc.arguments))
                trajectory.append({"role": "tool_response", "content": responses})
                prompt = self.template.tool_parser.format_tool_responses(responses)
        except Exception as e:
            self.logger.logger.warning("Solve attempt %d failed: %s", k, e)
        finally:
            for client_id in client_ids.values():
                self.tool_manager.close_client(client_id)
            self.context_manager.close_session(sid)

        return trajectory

    async def _evaluate_once(self, context: QueryGenContext, k: int, trajectory: List[dict]) -> Tuple[bool, str]:
        """Judge one solve attempt against the reference answer."""
        agent = self.evaluate_agent
        sid = f"{context.id}:eval:{k}"
        session = self.context_manager.get_session(agent=agent.name, id=sid)
        prompt = EVALUATE_AGENT_USER_PROMPT.format(
            query=context.extra_info["query"],
            reference_answer=context.extra_info["reference_answer"],
            trajectory=self._format_trajectory(trajectory),
        )

        for attempt in range(self.config.max_retries + 1):
            try:
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                output_json = await self.log(id=context.id, sub_id=f"eval:{k}", agent=agent, output=output)
                assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
                return output_json["decision"], output_json.get("feedback", "")
            except Exception as e:
                self.logger.logger.warning("Evaluate attempt %d retry %d: %s", k, attempt, e)
                prompt = f"Error: {e!r}. Please retry and include <decision>true|false</decision>."

        return False, ""

    @retry("filter_agent")
    async def filter(self, context: QueryGenContext) -> QueryGenState:
        """Select the best correct trajectory of the accepted query as the gold."""
        accepted = context.extra_info["accepted"]
        correct = accepted.get("correct", [])

        # Trivial cases: no judgement needed.
        if len(correct) <= 1:
            context.extra_info["gold_trajectory"] = correct[0] if correct else None
            return QueryGenState.Terminated

        agent = self.filter_agent
        session = self.context_manager.get_session(agent=agent.name, id=context.id)
        prompt = self.context_manager.get_prompt(agent=agent.name, id=context.id)
        if prompt is None:
            candidates = "\n\n".join(
                f"## Attempt {i}\n{self._format_trajectory(traj)}" for i, traj in enumerate(correct)
            )
            prompt = FILTER_AGENT_USER_PROMPT.format(
                query=accepted["query"],
                reference_answer=accepted["reference_answer"],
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
        index = index if 0 <= index < len(correct) else 0
        context.extra_info["gold_trajectory"] = correct[index]
        return QueryGenState.Terminated

    async def terminate(self, context: QueryGenContext) -> None:
        """Persist the accepted query sample, dump the run log, and close sessions."""
        # Readable, run-identifying name: timestamp + seed (not the opaque uuid).
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{self.config.seed}"

        # Save the accepted sample (query + gold trajectory) if the run produced one.
        accepted = context.extra_info.get("accepted")
        if accepted is not None:
            sample = {
                "id": context.id,
                "mode": self.config.mode.value,
                "envs": context.extra_info.get("envs", []),
                "scenario": context.extra_info.get("scenario", ""),
                "configs": context.extra_info.get("configs", {}),
                "query": accepted["query"],
                "user_intent": accepted.get("user_intent", ""),
                "reference_answer": accepted["reference_answer"],
                "accuracy": accepted["accuracy"],
                "evolve_step": accepted["evolve_step"],
                "gold_trajectory": context.extra_info.get("gold_trajectory"),
                "all_trajectories": accepted.get("trajectories", []),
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
        context.extra_info["evolve_step"] = 0

        state = QueryGenState.Planning
        try:
            for iteration in range(self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                if state == QueryGenState.Planning:
                    state = await self.plan(context)
                elif state == QueryGenState.Proposing:
                    state = await self.propose(context)
                elif state == QueryGenState.Solving:
                    state = await self.solve(context)
                elif state == QueryGenState.Evolving:
                    state = await self.evolve(context)
                elif state == QueryGenState.Filtering:
                    state = await self.filter(context)
                elif state == QueryGenState.Terminated:
                    break
        except Exception as e:
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs", e)
        finally:
            await self.terminate(context)
