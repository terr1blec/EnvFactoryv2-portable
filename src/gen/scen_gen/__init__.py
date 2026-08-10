import asyncio
import json
import random
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import TodoItem, load_todo_item, pending_todos, render_progress, render_todo_status
from src.gen.scen_gen.instructions import get_plan_agent_instructions
from src.gen.scen_gen.prompts import (
    PLAN_AGENT_USER_PROMPT, PLAN_AGENT_SCOPED_USER_PROMPT,
    CONTINUE_AGENT_PROMPT, CONTINUE_AGENT_USER_PROMPT,
    MERGE_AGENT_PROMPT, MERGE_AGENT_USER_PROMPT,
)
from src.utils.agent_tools import search, batch_search, extract, get_sub_domains
from src.utils.decorator import retry
from src.utils.parser import parse_iso_time
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)

Todo = Tuple[QueryGenContext, TodoItem]


def _read_registry(path: str | Path) -> dict:
    """Read the environment config registry, tolerating a missing or invalid file."""
    try:
        registry = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        registry = {}
    return registry if isinstance(registry, dict) else {}


@dataclass
class ScenGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    merge_model: str = "deepseek"
    continue_model: str = "deepseek"

    # Pipeline configuration
    seed: int = 0
    max_retries: int = 3
    max_agent_turns: int = 15
    concurrency: int = 10
    max_rounds: int = 2
    enable_env_gen: bool = True

    # File management
    environment_config_path: str = "configs/environment_config.json"
    sketch_folder: str = "envs/sketches"
    persona_pool_path: str = "data/persona/persona.jsonl"

    def __post_init__(self):
        super().__post_init__()
        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.persona_pool_path = Path(self.persona_pool_path)


@dataclass
class ScenGenContext:
    """Batch-level context: one per gen() call, shared by every chain in the batch."""
    config: ScenGenConfig
    id: str

    round: int = 1
    round_start_turns: Dict[str, int] = field(default_factory=dict) # Chain id -> turns committed at round start

    todos: List[Todo] = field(default_factory=list)

    @property
    def misses(self) -> List[Todo]:
        """The todo items PlanAgent could not bind to an existing environment."""
        return [(chain, item) for chain, item in self.todos if item.matched is False]


class ScenGen(Gen):
    def __init__(self, config: ScenGenConfig, query_gen_config: QueryGenConfig, env_gen_config: EnvGenConfig):
        self.query_gen = QueryGen(query_gen_config)
        self.tool_manager = self.query_gen.tool_manager
        self.env_gen_config = env_gen_config
        super().__init__(config)
        self._rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.merge_model = self._load_model(self.config.merge_model, replay_reasoning=False)
        self.continue_model = self._load_model(self.config.continue_model, replay_reasoning=False)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=get_plan_agent_instructions,
            tools=[search, batch_search, extract, get_sub_domains],
        )
        self.merge_agent = Agent(
            name="MergeAgent",
            model=self.merge_model,
            model_settings=self.non_think_model_settings,
            instructions=MERGE_AGENT_PROMPT,
        )
        self.continue_agent = Agent(
            name="ContinueAgent",
            model=self.continue_model,
            model_settings=self.model_settings,
            instructions=CONTINUE_AGENT_PROMPT,
        )

    def _draw_personas(self, n: int) -> List[dict]:
        """Randomly draw n personas from the JSONL pool, reproducible via the config seed."""
        lines = [
            json.loads(line)
            for line in self.config.persona_pool_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if not lines:
            return []
        return self._rng.sample(lines, min(n, len(lines)))

    def _log_env_stats(self, chains: int, todos: List[Todo], misses: List[Todo], gaps: int) -> None:
        """Log the round's environment plan before EnvGen runs."""
        reused = len(todos) - len(misses)
        gap_rate = len(misses) / len(todos) if todos else 0.0
        self.logger.logger.info(
            "🧭 Envs | plans %d | todos %d | reused %d | missed %d | gap rate %.2f | new envs needed %d",
            chains, len(todos), reused, len(misses), gap_rate, gaps,
        )

    def _load_todo_items(self, chain: QueryGenContext, raw_items: list, *, gaps_open: bool) -> List[TodoItem]:
        """Parse and validate a planned todo list: fresh unique ids, and every item bound to existing envs (or a gap when EnvGen may still fill one)."""
        todo_list = [load_todo_item(item) for item in raw_items]
        assert todo_list, "<todo_list> must contain at least one todo item."
        known = {item.id for item in chain.todo_list}
        for item in todo_list:
            assert item.id, "Every todo item must carry a short, unique snake_case id."
            assert item.id not in known, f"Todo id '{item.id}' is already used; ids must be unique across the whole list."
            known.add(item.id)
        known_envs = set(self.tool_manager.servers)
        for item in todo_list:
            gap = item.gap if isinstance(item.gap, str) else ""
            if gaps_open:
                assert bool(item.envs) != bool(gap.strip()), f"Todo item '{item.id}' must carry exactly one of a non-empty 'envs' list (existing environments that serve it) or a non-empty 'gap' direction (the new environment it needs)."
            else:
                reason = (
                    "new environments are not built when continuing a story"
                    if self.config.enable_env_gen
                    else "environment generation is disabled"
                )
                assert item.envs and not gap.strip(), f"Todo item '{item.id}' must carry a non-empty 'envs' list and no 'gap'; {reason}, so every item must be served by existing environments."
            missing = sorted(set(item.envs) - known_envs)
            assert not missing, f"Todo item '{item.id}' names non-existent environment(s) {missing}; only pick names from the given environment descriptions."
        return todo_list

    @staticmethod
    def _commit_todo_items(chain: QueryGenContext, todo_list: List[TodoItem]) -> None:
        """Append validated todo items to the chain, registering their env bindings."""
        chain.todo_list.extend(todo_list)
        for item in todo_list:
            item.matched = bool(item.envs)
            for env in item.envs:
                if env not in chain.envs:
                    chain.envs.append(env)

    @retry("plan_agent")
    async def _plan_scenario(self, chain: QueryGenContext, *, context: ScenGenContext) -> None:
        """Plan the persona's opening scenario and todo list (round 1 only)."""
        # Prepare session and prompt
        agent = self.plan_agent
        sub_id = f"{agent.name}:{context.round}"
        session = self.context_manager.get_session(id=chain.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=chain.id, sub_id=agent.name)
        if prompt is None:
            template = PLAN_AGENT_USER_PROMPT if self.config.enable_env_gen else PLAN_AGENT_SCOPED_USER_PROMPT
            prompt = template.format(
                persona=chain.persona,
                sketches=load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder),
            )

        # Run the agent; the batch context feeds the dynamic instructions
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=chain.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the agent output
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        assert "start_time" in output_json, "Your final output must include the XML tag <start_time></start_time>."
        assert "todo_list" in output_json, "Your final output must include the XML tag <todo_list></todo_list>."
        start_time = parse_iso_time(output_json["start_time"])
        assert start_time is not None, "The <start_time> must be an ISO 8601 timestamp, e.g. 2026-08-04T09:00:00."
        todo_list = self._load_todo_items(chain, output_json["todo_list"], gaps_open=self.config.enable_env_gen)

        # Commit the opening plan
        chain.scenario = str(output_json["scenario"]).strip()
        self._commit_todo_items(chain, todo_list)
        if not chain.clock:
            chain.clock = start_time

    @retry("continue_agent")
    async def _continue_scenario(self, chain: QueryGenContext, *, context: ScenGenContext) -> None:
        """Advance the world and continue the story in one pass: time moves, consequences land in the env state, and the next phase's todo items follow from them."""
        turn = chain.turns[-1]
        task = turn.best_task
        attempt = task.best_attempt

        # Prepare session and prompt
        agent = self.continue_agent
        sub_id = f"{agent.name}:{context.round}"
        session = self.context_manager.get_session(id=chain.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=chain.id, sub_id=agent.name)
        if prompt is None:
            outcome = next(
                (step["content"] for step in reversed(attempt.trajectory)
                 if step.get("role") == "assistant" and step.get("content")),
                "",
            )
            prompt = CONTINUE_AGENT_USER_PROMPT.format(
                persona=chain.persona,
                scenario=chain.scenario,
                todo_list=render_todo_status(chain.todo_list),
                clock=chain.clock or "unspecified",
                progress=render_progress(chain.turns),
                query=task.query,
                outcome=outcome,
                state_diff=self.query_gen._render_state_diff(turn.init_state, turn.final_state),
                final_state=json.dumps(attempt.final_state, ensure_ascii=False, indent=2),
                sketches=load_sketches_from_config(self.config.environment_config_path, self.config.sketch_folder),
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=chain, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=chain.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the world's move first, so a schema failure retries with the precise complaint
        assert "new_time" in output_json, "Your final output must include the XML tag <new_time></new_time>."
        assert "events" in output_json, "Your final output must include the XML tag <events></events>."
        new_time = parse_iso_time(output_json["new_time"])
        assert new_time is not None, "<new_time> must be an ISO 8601 timestamp, e.g. 2026-08-05T09:30:00."
        events = output_json["events"]
        assert isinstance(events, dict), "<events> must be a JSON object mapping each changed environment to its complete updated config."
        for env, env_state in events.items():
            assert env in turn.final_state, f"Environment '{env}' is not part of this scenario; only {sorted(turn.final_state)} may change."
            result = self.tool_manager.validate_config(env, env_state)
            assert result.startswith("Successfully"), result

        # Then validate the continuation
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        assert "todo_list" in output_json, "Your final output must include the XML tag <todo_list></todo_list>."
        todo_list = self._load_todo_items(chain, output_json["todo_list"], gaps_open=False)

        # Commit at once: the next phase starts from the last turn's final state plus the world's events
        chain.init_state = {**chain.init_state, **turn.final_state, **events}
        chain.clock = new_time
        chain.scenario = f"{chain.scenario}\n\n{str(output_json['scenario']).strip()}".strip()
        self._commit_todo_items(chain, todo_list)
        if events:
            self.logger.logger.info("🌍 World advanced to %s; %d env(s) changed.", new_time, len(events))

    @retry("merge_agent")
    async def _merge_gaps(self, context: ScenGenContext) -> None:
        """Merge near-duplicate environment gaps, rewriting each todo item's gap to its merged direction."""
        todo_items = [item for _chain, item in context.misses]

        # Prepare session and prompt
        agent = self.merge_agent
        sub_id = f"{agent.name}:{context.round}"
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            directions = "\n".join(
                f"{item.id} | {item.goal} | {item.gap}" for item in todo_items
            )
            prompt = MERGE_AGENT_USER_PROMPT.format(gap_directions=directions)

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the agent output
        assert "merged" in output_json, "Your final output must include the XML tag <merged></merged>."
        merged = output_json["merged"]
        assert isinstance(merged, list), "<merged> must be a JSON array."
        by_id = {item.id: item for item in todo_items}
        covered_ids = []
        for entry in merged:
            ids = entry.get("ids")
            assert isinstance(ids, list) and ids, "Every merged entry must carry a non-empty 'ids' list."
            assert entry.get("gap"), "Every merged entry must carry a non-empty 'gap'."
            covered_ids.extend(ids)
        mismatched = sorted(set(covered_ids) ^ set(by_id))
        assert not mismatched, f"The merged entries' ids must together be exactly the input ids; mismatched: {mismatched}."
        assert len(covered_ids) == len(set(covered_ids)), "Every input id must be absorbed by exactly one output entry."

        # Post-process the merged results
        for entry in merged:
            for todo_id in entry["ids"]:
                by_id[todo_id].gap = entry["gap"]
        self.logger.logger.info("🧬 Merged %d gap(s) into %d.", len(todo_items), len(merged))

    async def _build_gap_envs(self, context: ScenGenContext, chains: int) -> None:
        """Merge the round's gap directions and build one new environment per distinct gap."""
        all_misses = context.misses

        # 1. Merge the round's gaps in one cross-domain pass; on failure each miss keeps its own gap
        if all_misses:
            try:
                await self._merge_gaps(context)
            except Exception as e:
                self.logger.logger.error(
                    "❌ Gap merge failed; building one env per raw gap (%d instead of a merged set): %s", len(all_misses), e,
                )

        # 2. Build one new environment per distinct gap using EnvGen
        gap_groups: Dict[str, List[Todo]] = {}
        for chain, item in all_misses:
            gap_groups.setdefault(item.gap, []).append((chain, item))
        self._log_env_stats(chains, context.todos, all_misses, len(gap_groups))
        envs = await asyncio.gather(
            *(EnvGen(self.env_gen_config).gen(user_guidance=gap) for gap in gap_groups), return_exceptions=True
        )
        created = 0
        registry = _read_registry(self.env_gen_config.environment_config_path)
        for (gap, sources), env in zip(gap_groups.items(), envs):
            if isinstance(env, Exception):
                self.logger.logger.warning("⚠️ Env generation failed: %s", env)
                env = None
            entry = registry.get(env)
            if not (env and entry and self.tool_manager.register_server(env, entry["path"])):
                self.logger.logger.warning("⚠️ EnvGen produced no usable env for gap: %s", gap)
                continue
            self.logger.logger.info("🧩 Built %s for gap: %s", env, gap)
            created += 1
            for chain, item in sources:
                item.matched = True
                item.envs.append(env)
                if env not in chain.envs:
                    chain.envs.append(env)

        # Skip every miss no environment resolved so it cannot poison its chain
        for _chain, item in all_misses:
            if not item.matched:
                item.status = "skipped"
                item.skip_reason = "gap_unfilled"
        self.logger.logger.info("🏗️ Built %d/%d new env(s).", created, len(gap_groups))

    async def _run_round(self, context: ScenGenContext, chains: List[QueryGenContext]) -> List[QueryGenContext]:
        """Plan or continue each chain's story, fill any declared gaps, and run one round of it."""
        # 1. Plan a fresh scenario or continue from the previous round.
        fcn = self._plan_scenario if context.round == 1 else self._continue_scenario
        results = await asyncio.gather(
            *(fcn(chain, context=context) for chain in chains), return_exceptions=True
        )
        planned = [chain for chain, r in zip(chains, results) if not isinstance(r, Exception) and pending_todos(chain.todo_list)]
        if len(planned) < len(chains):
            self.logger.logger.warning("⚠️ Dropped %d chain(s) that failed to plan this round.", len(chains) - len(planned))
        context.todos = [(chain, item) for chain in planned for item in pending_todos(chain.todo_list)]

        # 2. Merge the gaps for multi-chain todo items and construct environments using EnvGen.
        if self.config.enable_env_gen and context.round == 1:
            await self._build_gap_envs(context, len(planned))
        else:
            self._log_env_stats(len(planned), context.todos, [], 0)

        # 3. Synthesize tasks using QueryGen.
        ready = [chain for chain in planned if pending_todos(chain.todo_list) and chain.envs]
        if len(ready) < len(planned):
            self.logger.logger.warning("⚠️ Dropped %d chain(s) left without a workable todo item.", len(planned) - len(ready))
        self.logger.logger.info("🚀 Handing off %d persona chain(s) to QueryGen.", len(ready))
        run_results = await asyncio.gather(
            *(self.query_gen.gen(context=chain) for chain in ready), return_exceptions=True
        )
        for chain, result in zip(ready, run_results):
            if isinstance(result, Exception):
                chain.error = "".join(traceback.format_exception(result))
                self.logger.logger.warning("⚠️ Chain %s (envs: %s) failed: %s", chain.id[:8], ", ".join(chain.envs), result)
            elif chain.error:
                self.logger.logger.warning("⚠️ Chain %s (envs: %s) failed: %s", chain.id[:8], ", ".join(chain.envs), chain.error.splitlines()[-1])
        return ready

    def _validate_setup(self) -> None:
        """Fail fast on a setup the batch could never run with."""
        config = self.config
        if min(config.concurrency, config.max_rounds, config.max_retries) < 1:
            raise ValueError("❌ All concurrency, max_rounds, and max_retries must be >= 1.")
        if not config.persona_pool_path.exists():
            raise ValueError(f"❌ Persona pool not found: {config.persona_pool_path}.")
        if not config.enable_env_gen and not self.tool_manager.servers:
            raise ValueError("❌ Using enable_env_gen=False requires at least one existing environments.")

    async def gen(self, **overrides) -> List[QueryGenContext]:
        # 1. Validate the setup, then draw N unused personas
        self._replace_config(**overrides)
        self._validate_setup()
        personas = self._draw_personas(self.config.concurrency)
        if not personas:
            self.logger.logger.warning("⚠️ No personas remain in the pool.")
            return []
        active = [
            QueryGenContext(
                config=self.query_gen.config,
                id=uuid4().hex,
                persona=persona["persona"],
            )
            for persona in personas
        ]

        # 2. Run each full round
        context = ScenGenContext(config=self.config, id=uuid4().hex)
        chains: List[QueryGenContext] = []
        for round_idx in range(1, self.config.max_rounds + 1):
            self.logger.logger.info("🗺️ Round %d | Plan %d Chains.", round_idx, len(active))
            context.round = round_idx
            context.round_start_turns = {chain.id: len(chain.turns) for chain in active}
            ran = await self._run_round(context, active)
            known = {chain.id for chain in chains}
            chains.extend(chain for chain in ran if chain.id not in known)

            # Survivors: error-free, productive this round, and under the turn budget
            active = [
                chain for chain in ran
                if chain.error is None and context.round_start_turns[chain.id] < len(chain.turns) < self.query_gen.config.max_turns
            ]
            if not active:
                break

        # 3. Finalize every chain that ran, keeping whatever turns it managed
        try:
            for chain in chains:
                if chain.status != "completed":
                    try:
                        await self.query_gen.gen(context=chain, finalize=True)
                    except Exception:
                        self.logger.logger.exception("⚠️ Finalize failed for chain %s.", chain.id[:8])
        finally:
            for id_ in list(self.logger.logs):
                await self.dump_log(id_)
        return chains
