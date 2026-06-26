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
    max_turns: int = 15            # max turns inside a single agent `Runner.run`
    mode: QueryGenMode = QueryGenMode.NoUser

    # Environment sampling
    min_envs: int = 1
    max_envs: int = 4
    seed: int = 42

    # Solve / evaluate
    pass_k: int = 4
    max_solve_turns: int = 8       # ReAct steps per solve attempt
    max_interaction_turns: int = 5  # user<->assistant turns (User mode)

    # Difficulty evolution
    max_evolve: int = 3
    target_acc_hi: float = 0.5     # accept the query when 0 < accuracy <= target_acc_hi

    # Feature flags (User mode)
    enable_user_tools: bool = False
    enable_user_verification: bool = False

    # File management
    environment_config_path: str = None  # defaults to ENV_CONFIG_PATH in .env
    sketch_folder: str = "envs/sketches"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()
        self.mode = QueryGenMode(self.mode) if isinstance(self.mode, str) else self.mode

        if self.environment_config_path is None:
            self.environment_config_path = os.environ.get(
                "ENV_CONFIG_PATH", "config/environment_config.json"
            )
        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)

        self.save_folder = Path(self.save_folder)
        self.save_folder.mkdir(parents=True, exist_ok=True)

        # User tools imply user interaction.
        if self.enable_user_tools:
            self.mode = QueryGenMode.User


@dataclass
class QueryGenContext:
    """Mutable context threaded through a single QueryGen run."""
    config: QueryGenConfig
    id: str
    step: int = 0                  # current evolve step
    extra_info: Dict[str, Any] = field(default_factory=dict)


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        # ToolManager must exist before agents are loaded; Gen.__init__ calls load_*().
        self.tool_manager = ToolManager(str(config.environment_config_path))
        self._rng = random.Random(config.seed)
        super().__init__(config)

    # ------------------------------------------------------------------
    # Model / agent loading
    # ------------------------------------------------------------------

    def load_models(self):
        """Load one model per role through the litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.propose_model = self._load_model(self.config.propose_model)
        self.solve_model = self._load_model(self.config.solve_model)
        self.evaluate_model = self._load_model(self.config.evaluate_model)
        self.user_model = self._load_model(self.config.user_model)
        self.model_settings = self._load_model_setting()

    def load_agents(self):
        """Load and initialize agents using the OpenAI Agent SDK."""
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
        self.propose_agent = Agent(
            name="ProposeAgent",
            model=self.propose_model,
            model_settings=self.model_settings,
            instructions=PROPOSE_AGENT_PROMPT,
        )
        # SolveAgent runs WITHOUT SDK tools — env tools are injected as text and driven
        # by the manual ReAct loop (`_solve_one`).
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
        # User-mode simulator agents.
        self.user_agent = Agent(
            name="UserAgent",
            model=self.user_model,
            model_settings=self.model_settings,
            instructions=get_user_agent_instructions,
        )
        self.end_conversation_agent = Agent(
            name="EndConversation",
            model=self.user_model,
            model_settings=self.model_settings,
            instructions=get_end_conversation_instructions,
        )

    # ------------------------------------------------------------------
    # Deterministic helpers (no agent calls)
    # ------------------------------------------------------------------

    def _load_registry(self) -> Dict[str, str]:
        try:
            return json.loads(self.config.environment_config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _sample_envs(self) -> List[str]:
        """Sample 1..max_envs environment names from the registry."""
        names = list(self._load_registry().keys())
        if not names:
            raise RuntimeError(
                f"No environments registered in {self.config.environment_config_path}."
            )
        hi = min(self.config.max_envs, len(names))
        n = self._rng.randint(self.config.min_envs, hi)
        return self._rng.sample(names, n)

    def _load_sketch(self, env: str) -> dict:
        try:
            return json.loads((self.config.sketch_folder / f"{env}.json").read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _tools_for(self, env: str) -> dict:
        """Return {full_name: schema} for one env."""
        return {
            full: schema for full, schema in self.tool_manager.tools.items()
            if full.split("-")[0] == env
        }

    def _render_env_catalog(self, scope: List[str]) -> str:
        """Human-readable catalog (description + operations) for the PlanAgent."""
        blocks = []
        for env in scope:
            sketch = self._load_sketch(env)
            desc = sketch.get("description", "").strip()
            tool_lines = [
                f"  - {full.split('-', 1)[1]}: {schema.function.description}"
                for full, schema in self._tools_for(env).items()
            ]
            block = f"## {env}\n{desc}\n### Operations\n" + "\n".join(tool_lines)
            blocks.append(block)
        return "\n\n".join(blocks)

    def _render_tools(self, scope: List[str]) -> str:
        """Render in-scope tool schemas as text, under namespaced `Env-tool` names."""
        lines = []
        for full_name, schema in self.tool_manager.tools.items():
            if full_name.split("-")[0] not in scope:
                continue
            fn = schema.function.model_dump(exclude_none=True)
            fn["name"] = full_name  # present the routable, namespaced name to the solver
            lines.append(json.dumps(fn, ensure_ascii=False))
        return "\n".join(lines)

    @staticmethod
    def _render_state(state: Dict[str, Any]) -> str:
        if not state:
            return "None"
        return "\n\n".join(
            f"## {env}\n{json.dumps(s, ensure_ascii=False, indent=2)}" for env, s in state.items()
        )

    @staticmethod
    def _render_trajectory(trajectory: list) -> str:
        lines = []
        for i, step in enumerate(trajectory):
            content = step["content"]
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            lines.append(f"[{i}] {step['role']}: {content}")
        return "\n".join(lines)

    @staticmethod
    def _strip_think(text: str) -> str:
        return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()

    def _seed_clients(self, context: QueryGenContext, suffix: str) -> Dict[str, str]:
        """Create one seeded ToolManager client per in-scope env. Returns env -> client_id."""
        configs = context.extra_info["configs"]
        clients: Dict[str, str] = {}
        for env in context.extra_info["env_scope"]:
            client_id = f"{env}-{context.id}{suffix}"
            self.tool_manager.get_or_create_client(client_id, config=configs.get(env, {}))
            clients[env] = client_id
        return clients

    def _route_tool_call(self, clients: Dict[str, str], tool: dict) -> str:
        """Route a parsed `<tool_call>` to the right seeded client and execute it."""
        if not isinstance(tool, dict) or "name" not in tool:
            return f"Error: malformed tool call (expected an object with 'name'): {tool}"
        name = tool.get("name", "")
        args = tool.get("arguments", {})
        if "-" not in name:
            if len(clients) == 1:
                name = f"{next(iter(clients))}-{name}"
            else:
                return f"Error: ambiguous tool '{name}'; prefix it with '<Env>-'."
        env = name.split("-")[0]
        client_id = clients.get(env)
        if client_id is None:
            return f"Error: environment '{env}' is not in scope."
        return self.tool_manager.call_tool(client_id, name, args)

    # ------------------------------------------------------------------
    # Pipeline states  (Prepare -> Run -> Validate, mirroring EnvGen)
    # ------------------------------------------------------------------

    @retry("plan_agent")
    async def plan(self, context: QueryGenContext) -> QueryGenState:
        """Sample environments, design the scenario, and seed validated per-env configs."""
        if "env_scope" not in context.extra_info:
            context.extra_info["env_scope"] = self._sample_envs()
        scope = context.extra_info["env_scope"]
        self.logger.logger.info("🎲 Env scope: %s", scope)

        agent = self.plan_agent
        session = self.context_manager.get_session(agent.name, context.id)
        prompt = self.context_manager.get_prompt(agent.name, context.id)
        if prompt is None:
            prompt = PLAN_AGENT_USER_PROMPT.format(env_catalog=self._render_env_catalog(scope))

        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="plan", agent=agent, output=output)

        assert "scenario" in output_json, "Your final output must include <scenario></scenario>."
        context.extra_info["scenario"] = output_json["scenario"]

        # Materialize a validated config for every in-scope environment.
        context.extra_info["configs"] = await self.schema(context)
        return QueryGenState.Proposing

    async def schema(self, context: QueryGenContext) -> Dict[str, Any]:
        """Generate and validate one `config` per env (one at a time, with retry)."""
        agent = self.schema_agent
        scenario = context.extra_info["scenario"]
        configs: Dict[str, Any] = {}

        for env in context.extra_info["env_scope"]:
            request_id = f"{context.id}-schema-{env}"
            session = self.context_manager.get_session(agent.name, request_id)
            config_schema = self.tool_manager.get_config_schema(env)  # Python model source by default

            for _ in range(self.config.max_retries + 1):
                prompt = self.context_manager.get_prompt(agent.name, request_id)
                if prompt is None:
                    prompt = SCHEMA_AGENT_USER_PROMPT.format(
                        scenario=scenario,
                        generated=self._render_state(configs),
                        env_name=env,
                        schema=config_schema,
                    )
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
                )
                output_json = await self.log(id=context.id, sub_id=f"schema_{env}", agent=agent, output=output)

                if "schema" not in output_json:
                    self.context_manager.add_prompt(
                        agent.name, request_id, "Your output must include the <schema></schema> XML tag.",
                    )
                    continue
                config = output_json["schema"]
                result = self.tool_manager.validate_config(env, config)
                if not result.startswith("Successfully"):
                    self.context_manager.add_prompt(
                        agent.name, request_id,
                        f"{result}\nFix the config and return a valid <schema>.",
                    )
                    continue
                configs[env] = config
                break
            else:
                raise AssertionError(f"Could not generate a valid config for environment '{env}'.")

        return configs

    @retry("propose_agent")
    async def propose(self, context: QueryGenContext) -> QueryGenState:
        """Generate the initial query, reference solution, and gold state."""
        agent = self.propose_agent
        session = self.context_manager.get_session(agent.name, context.id)
        prompt = self.context_manager.get_prompt(agent.name, context.id)
        if prompt is None:
            prompt = PROPOSE_AGENT_USER_PROMPT.format(
                scenario=context.extra_info["scenario"],
                tools=self._render_tools(context.extra_info["env_scope"]),
                configs=self._render_state(context.extra_info["configs"]),
            )
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id="propose", agent=agent, output=output)

        self._absorb_proposal(context, output_json)
        # Reference-execute to confirm solvability and capture the gold final state.
        context.extra_info["gold_state"] = self._reference_execute(context)
        return QueryGenState.Solving

    @retry("propose_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Mutate the query harder-but-solvable using the latest solve feedback."""
        agent = self.propose_agent
        session = self.context_manager.get_session(agent.name, context.id)
        prompt = self.context_manager.get_prompt(agent.name, context.id)
        if prompt is None:
            prompt = EVOLVE_USER_PROMPT.format(
                query=context.extra_info["query"],
                feedback=context.extra_info.get("solve_feedback", "The task was solved too easily."),
            )
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
        )
        output_json = await self.log(id=context.id, sub_id=f"evolve_{context.step}", agent=agent, output=output)

        self._absorb_proposal(context, output_json)
        context.extra_info["gold_state"] = self._reference_execute(context)
        return QueryGenState.Solving

    def _absorb_proposal(self, context: QueryGenContext, output_json: dict) -> None:
        """Validate and store a (initial or mutated) proposal."""
        assert "query" in output_json, "Your output must include the <query></query> XML tag."
        assert "intended_solution" in output_json, \
            "Your output must include the <intended_solution></intended_solution> XML tag."
        context.extra_info["query"] = output_json["query"]
        context.extra_info["user_intent"] = output_json.get("user_intent", context.extra_info.get("user_intent", ""))
        context.extra_info["intended_solution"] = output_json["intended_solution"]
        context.extra_info["key_fields"] = output_json.get("key_fields", context.extra_info.get("key_fields", ""))

    def _reference_execute(self, context: QueryGenContext) -> Dict[str, Any]:
        """Run the intended solution on a fresh seed; return the gold state or raise."""
        solution = context.extra_info["intended_solution"]
        if not isinstance(solution, list):
            raise AssertionError("intended_solution must be a JSON list of {name, arguments} objects.")

        clients = self._seed_clients(context, suffix="_ref")
        try:
            errors = []
            for i, call in enumerate(solution):
                if not isinstance(call, dict) or "name" not in call:
                    errors.append(f"step {i}: each call must be an object with 'name' and 'arguments'.")
                    continue
                result = self._route_tool_call(clients, call)
                if isinstance(result, str) and result.startswith("Error"):
                    errors.append(f"step {i} ({call.get('name')}): {result}")
            if errors:
                raise AssertionError(
                    "The intended_solution did not run cleanly on the seeded state: "
                    + " | ".join(errors)
                )
            return {env: self.tool_manager.get_config(cid) for env, cid in clients.items()}
        finally:
            for cid in clients.values():
                self.tool_manager.close_client(cid)

    # ------------------------------------------------------------------
    # Solve + evaluate (pass@k)
    # ------------------------------------------------------------------

    async def _solve_one(self, context: QueryGenContext, suffix: str) -> Tuple[list, Dict[str, Any]]:
        """One pass@k attempt: manual ReAct over a freshly-seeded copy of the envs.

        Returns (trajectory, final_state). The SolveAgent never emits control tokens; the
        turn ends when a step has no `<tool_call>` (NoUser) or the EndConversation judge
        stops the conversation (User mode). Each attempt gets its own context copy so the
        per-attempt conversation does not race with sibling attempts.
        """
        ctx = QueryGenContext(
            config=context.config, id=context.id, step=context.step,
            extra_info=dict(context.extra_info),
        )
        ctx.extra_info["solve_tools_text"] = self._render_tools(ctx.extra_info["env_scope"])
        ctx.extra_info["solve_interaction_rule"] = (
            "" if ctx.config.mode == QueryGenMode.NoUser
            else "- If essential information is genuinely missing and not derivable via the "
                 "tools, ask the user for it instead of guessing."
        )

        agent = self.solve_agent
        agent_name = f"{agent.name}{suffix}"
        request_id = f"{context.id}{suffix}"
        session = self.context_manager.get_session(agent_name, request_id)
        clients = self._seed_clients(ctx, suffix)

        query = ctx.extra_info["query"]
        trajectory: list = [{"role": "user", "content": query}]
        prompt = query

        for _ in range(ctx.config.max_solve_turns):
            output = await Runner.run(
                agent, input=prompt, session=session, context=ctx, max_turns=ctx.config.max_turns,
            )
            output_json = await self.log(id=context.id, sub_id=f"solve{suffix}", agent=agent, output=output)
            reasoning = [m["reasoning_content"] for m in self._parse_run_result(output) if "reasoning_content" in m]

            if "tool_call" in output_json:
                tools = output_json["tool_call"]
                tools = tools if isinstance(tools, list) else [tools]
                responses = [self._route_tool_call(clients, t) for t in tools]
                trajectory.append({"role": "tool_call", "content": tools, "reasoning": reasoning})
                trajectory.append({"role": "tool_response", "content": responses})
                prompt = "".join(f"<tool_response>\n{r}\n</tool_response>\n" for r in responses)
                continue

            # Plain message branch — use the RAW text (parse_structured_output drops it).
            message = self._strip_think(output.final_output)
            trajectory.append({"role": "assistant", "content": message, "reasoning": reasoning})
            if ctx.config.mode == QueryGenMode.NoUser:
                break

            user_reply = await self._interact(ctx, trajectory, suffix)
            if user_reply is None:  # the simulator ended the conversation
                break
            trajectory.append({"role": "user", "content": user_reply})
            prompt = user_reply

        final_state = {env: self.tool_manager.close_client(cid) for env, cid in clients.items()}
        self.context_manager.close_session(request_id)
        return trajectory, final_state

    async def _interact(self, context: QueryGenContext, trajectory: list, suffix: str) -> Optional[str]:
        """User-mode turn: return the next user message, or None if the conversation ends."""
        context.extra_info["conversation"] = self._render_trajectory(trajectory)
        latest = trajectory[-1]["content"]

        # 1. The simulator (not the solver) decides whether to stop.
        end_session = self.context_manager.get_session(f"EndConversation{suffix}", f"{context.id}{suffix}")
        end_out = await Runner.run(self.end_conversation_agent, input=latest, session=end_session, context=context)
        await self.log(id=context.id, sub_id=f"end{suffix}", agent=self.end_conversation_agent, output=end_out)
        if STOP_TOKEN in (end_out.final_output or ""):
            return None

        # 2. Otherwise the simulated user replies.
        user_session = self.context_manager.get_session(f"UserAgent{suffix}", f"{context.id}{suffix}")
        user_out = await Runner.run(self.user_agent, input=latest, session=user_session, context=context)
        await self.log(id=context.id, sub_id=f"user{suffix}", agent=self.user_agent, output=user_out)
        return self._strip_think(user_out.final_output)

    async def _evaluate_one(
        self, context: QueryGenContext, trajectory: list, final_state: dict, idx: int,
    ) -> Tuple[bool, str]:
        """Judge a single attempt pass/fail against the gold state."""
        agent = self.evaluate_agent
        request_id = f"{context.id}-eval-{context.step}-{idx}"
        session = self.context_manager.get_session(agent.name, request_id)

        prompt = EVALUATE_AGENT_USER_PROMPT.format(
            query=context.extra_info["query"],
            key_fields=context.extra_info.get("key_fields", "None"),
            gold_state=self._render_state(context.extra_info.get("gold_state", {})),
            trajectory=self._render_trajectory(trajectory),
            final_state=self._render_state(final_state),
        )
        for _ in range(self.config.max_retries + 1):
            output = await Runner.run(
                agent, input=prompt, session=session, context=context, max_turns=self.config.max_turns,
            )
            output_json = await self.log(id=context.id, sub_id=f"evaluate_{context.step}", agent=agent, output=output)
            if "decision" in output_json:
                decision = output_json["decision"]
                passed = decision is True or (isinstance(decision, str) and decision.strip().lower() == "true")
                return passed, output_json.get("feedback", "")
            prompt = "Your output must include the <decision>true/false</decision> XML tag."
        return False, ""

    async def solve_and_evaluate(self, context: QueryGenContext) -> QueryGenState:
        """pass@k solve + evaluate; record accuracy, best query, and difficulty feedback."""
        attempts = await asyncio.gather(
            *[self._solve_one(context, suffix=f"_{context.step}_{k}") for k in range(self.config.pass_k)],
            return_exceptions=True,
        )

        results = []
        for k, attempt in enumerate(attempts):
            if isinstance(attempt, Exception):
                self.logger.logger.warning("⚠️ Solve attempt %d failed: %r", k, attempt)
                continue
            trajectory, final_state = attempt
            passed, feedback = await self._evaluate_one(context, trajectory, final_state, idx=k)
            results.append({"trajectory": trajectory, "passed": passed, "feedback": feedback})

        passes = [r for r in results if r["passed"]]
        accuracy = len(passes) / self.config.pass_k if self.config.pass_k else 0.0
        context.extra_info["accuracy"] = accuracy
        self.logger.logger.info("📊 Step %d | accuracy %.2f (%d/%d)", context.step, accuracy, len(passes), self.config.pass_k)

        # Keep the hardest-yet-solvable query as `best`, and gather difficulty feedback.
        if passes:
            context.extra_info["best"] = {
                "query": context.extra_info["query"],
                "user_intent": context.extra_info.get("user_intent"),
                "intended_solution": context.extra_info.get("intended_solution"),
                "key_fields": context.extra_info.get("key_fields"),
                "gold_state": context.extra_info.get("gold_state"),
                "reference_trajectory": passes[0]["trajectory"],
                "accuracy": accuracy,
                "evolve_steps": context.step,
            }
        feedback_pool = passes if passes else results
        context.extra_info["solve_feedback"] = "\n".join(
            r["feedback"] for r in feedback_pool if r["feedback"]
        ) or "The task was solved too easily."

        # Decide the next state.
        if accuracy == 0:
            return QueryGenState.Terminated                 # too hard / unsolvable → revert to best
        if accuracy <= self.config.target_acc_hi:
            return QueryGenState.Terminated                 # "hard but solvable" sweet spot → accept
        if context.step >= self.config.max_evolve:
            return QueryGenState.Terminated                 # evolve budget exhausted
        context.step += 1
        return QueryGenState.Evolving

    # ------------------------------------------------------------------
    # Termination
    # ------------------------------------------------------------------

    async def terminate(self, context: QueryGenContext) -> None:
        """Persist the best query artifact, dump the run log, and close sessions."""
        best = context.extra_info.get("best")
        if best:
            artifact = {
                "id": context.id,
                "mode": context.config.mode.value,
                "env_scope": context.extra_info.get("env_scope"),
                "scenario": context.extra_info.get("scenario"),
                "configs": context.extra_info.get("configs"),
                **best,
            }
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            save_path = self.config.save_folder / f"{timestamp}_{context.id}.json"
            save_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
            self.logger.logger.info("✅ Query saved to %s", save_path)
        else:
            self.logger.logger.info("🪦 No solvable query produced; nothing to save.")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        await self.logger.dump_log(context.id, f"{timestamp}_{context.id}.json")
        self.context_manager.close_session(context.id)

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    async def gen(self):
        context = QueryGenContext(config=self.config, id=uuid4().hex)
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
