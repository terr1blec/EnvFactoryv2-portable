import asyncio
import json
import random
import re
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.lifecycle.runtime import LifecycleRuntime
from src.gen.query_gen.instructions import get_world_agent_instructions
from src.gen.query_gen.query import (
    WORLD_CLOCK_FIELDS,
    Phase,
    Scenario,
    load_authored_phase,
    render_ladder,
    validate_event_plan,
)
from src.gen.scen_gen.instructions import get_plan_agent_instructions
from src.gen.scen_gen.prompts import (
    PLAN_AGENT_USER_PROMPT, PLAN_REPLAN_USER_PROMPT,
    SEED_AGENT_PROMPT, SEED_AGENT_USER_PROMPT,
    MERGE_AGENT_PROMPT, MERGE_AGENT_USER_PROMPT,
)
from src.tools.tool_manager import AUTHOR_ENV, CLOCK_ENV, ToolManager
from src.utils.agent_tools import search, batch_search, extract, get_sub_domains
from src.utils.decorator import retry
from src.utils.parser import parse_iso_time, truncate
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)

PhaseBinding = Tuple[QueryGenContext, Phase]

_MIN_PERSONA_AGE = 18 # The fleet models adult accounts, enrollments, and employment
_CREATE_PREFIXES = ("add_", "create_", "new_", "register_", "send_", "submit_", "post_")
_NAME_FIELDS = ("name", "display_name", "title", "label", "full_name", "subject", "summary", "email", "code")
_ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _collect_dates(value, out: List[str]) -> None:
    """Collect YYYY-MM-DD prefixes from ISO-like strings in a dumped state."""
    if isinstance(value, str) and _ISO_DATE_PREFIX.match(value):
        out.append(value[:10])
    elif isinstance(value, dict):
        for item in value.values():
            _collect_dates(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect_dates(item, out)


def _read_registry(path: str | Path) -> dict:
    """Read the environment config registry, tolerating a missing or invalid file."""
    try:
        registry = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        registry = {}
    return registry if isinstance(registry, dict) else {}


def _records(env_state: dict) -> dict:
    """An environment state minus its clock fields."""
    return {key: value for key, value in env_state.items() if key not in WORLD_CLOCK_FIELDS}


@dataclass
class ScenGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    seed_model: str = "deepseek"
    merge_model: str = "deepseek"

    # Pipeline configuration
    seed: Optional[int] = None # None draws fresh personas every process
    max_retries: int = 3
    max_interaction_steps: int = 30 # Tool rounds SeedAgent may spend building one environment
    num_persona: int = 10
    enable_env_gen: bool = True
    max_lifecycle_envs: int = 8 # Distinct-env cap across one lifecycle ladder
    max_phases: int = 4

    # File management
    environment_config_path: str = "configs/environment_config.json"
    sketch_folder: str = "envs/sketches"
    persona_pool_path: str = "data/persona/persona.jsonl"

    def __post_init__(self):
        super().__post_init__()
        if not 1 <= self.max_phases <= 4:
            raise ValueError(
                "max_phases must satisfy 1 <= max_phases <= 4."
            )
        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.persona_pool_path = Path(self.persona_pool_path)


@dataclass
class ScenGenContext:
    """Batch-level context: one per gen() call, shared by every chain in the batch."""
    config: ScenGenConfig
    id: str

    phases: List[PhaseBinding] = field(default_factory=list)

    @property
    def misses(self) -> List[PhaseBinding]:
        """The phases PlanAgent could not bind to an existing environment."""
        return [(chain, item) for chain, item in self.phases if not item.envs]


class ScenGen(Gen):
    def __init__(
        self,
        config: ScenGenConfig,
        query_gen_config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
        env_gen_config: EnvGenConfig,
    ):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        self.query_gen = QueryGen(query_gen_config, grade_gen_config, tool_manager=self.tool_manager)
        self.env_gen_config = env_gen_config
        super().__init__(config)
        self._rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model, replay_reasoning=False)
        self.seed_model = self._load_model(self.config.seed_model, replay_reasoning=False)
        self.merge_model = self._load_model(self.config.merge_model, replay_reasoning=False)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=get_plan_agent_instructions,
            tools=[search, batch_search, extract, get_sub_domains],
        )
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
            model_settings=self.model_settings,
            instructions=get_world_agent_instructions,
        )
        self.merge_agent = Agent(
            name="MergeAgent",
            model=self.merge_model,
            model_settings=self.non_think_model_settings,
            instructions=MERGE_AGENT_PROMPT,
        )

    def _draw_personas(self, n: int) -> List[dict]:
        """Randomly draw n personas from the JSONL pool, reproducible when the config seed is set."""
        lines = [
            row
            for row in map(json.loads, filter(str.strip, self.config.persona_pool_path.read_text(encoding="utf-8").splitlines()))
            if not isinstance(row.get("age"), int) or row["age"] >= _MIN_PERSONA_AGE
        ]
        if not lines:
            return []
        return self._rng.sample(lines, min(n, len(lines)))

    def _log_env_stats(self, chains: int, phases: List[PhaseBinding], misses: List[PhaseBinding], gaps: int) -> None:
        """Log the batch's environment plan before EnvGen runs."""
        reused = len(phases) - len(misses)
        gap_rate = len(misses) / len(phases) if phases else 0.0
        self.logger.logger.info(
            "🧭 Envs | plans %d | phases %d | reused %d | missed %d | gap rate %.2f | new envs needed %d",
            chains, len(phases), reused, len(misses), gap_rate, gaps,
        )

    def _load_phases(self, chain: QueryGenContext, raw_items: list) -> List[Phase]:
        """Parse and validate a planned ladder: unique ids, and every phase bound to existing envs (or a gap when EnvGen may still fill one)."""
        phases = [load_authored_phase(item) for item in raw_items]
        assert phases, "<phases> must contain at least one phase."
        known = set()
        for item in phases:
            assert item.id, "Every phase must carry a short, unique snake_case id."
            assert item.id not in known, f"Phase id '{item.id}' is already used; ids must be unique across the whole ladder."
            known.add(item.id)
        known_envs = set(self.tool_manager.servers)
        for item in phases:
            gap = item.gap if isinstance(item.gap, str) else ""
            if self.config.enable_env_gen:
                assert bool(item.envs) != bool(gap.strip()), f"Phase '{item.id}' must carry exactly one of a non-empty 'envs' list (existing environments that serve it) or a non-empty 'gap' direction (the new environment it needs)."
            else:
                assert item.envs and not gap.strip(), f"Phase '{item.id}' must carry a non-empty 'envs' list and no 'gap'; environment generation is disabled, so every phase must be served by existing environments."
            missing = sorted(set(item.envs) - known_envs)
            assert not missing, f"Phase '{item.id}' names non-existent environment(s) {missing}; only pick names from the given environment descriptions."
        return phases

    def _validate_ladder(
        self,
        phases: List[Phase],
        *,
        start_time: str = "",
    ) -> None:
        """Mechanically validate Phase granularity and entry Events."""
        assert 1 <= len(phases) <= self.config.max_phases, (
            "A lifecycle ladder must have "
            f"1-{self.config.max_phases} phases; got {len(phases)}."
        )
        for index, item in enumerate(phases):
            assert item.objective, f"Phase '{item.id}' needs a non-empty objective."
            assert len(item.envs) <= 2, (
                f"Phase '{item.id}' binds {len(item.envs)} environments; at most 2 per phase."
            )
        union = {env for item in phases for env in item.envs}
        assert len(union) <= self.config.max_lifecycle_envs, (
            f"The ladder uses {len(union)} distinct environments; at most {self.config.max_lifecycle_envs}."
        )
        try:
            validate_event_plan(phases, start_time)
        except ValueError as exc:
            raise AssertionError(str(exc)) from exc

    @staticmethod
    def _commit_phases(chain: QueryGenContext, phases: List[Phase]) -> None:
        """Register the current scenario's validated environment bindings."""
        for item in phases:
            for env in item.envs:
                if env not in chain.envs:
                    chain.envs.append(env)

    def _seeded_rows(self) -> Dict[str, str]:
        """One line per environment: clock, dated inventory, tables, and names of tables no user tool can extend."""
        notes = {}
        for env in self.tool_manager.servers:
            try:
                default = self.tool_manager.default_world(env)
                tool_names = [tool["function"]["name"].split("_", 1)[1] for tool in self.tool_manager.filter_tools([env])]
            except Exception as e:
                self.logger.logger.warning("⚠️ Skipping the seeded rows of %s: %s", env, e)
                continue
            clock = default.get("current_time") or default.get("current_date") or ""
            dates: List[str] = []
            _collect_dates(default, dates)
            span = f"{min(dates)}..{max(dates)}" if dates else ""
            header = "Clock default: " + (clock or "none")
            if span:
                header += f"; dated rows {span}"
            header += ". Events must fit one of the record tables below; authoring may upsert one row into any of them."
            parts = []
            for table in self.tool_manager.record_tables(default):
                rows = default[table]
                rows = list(rows.values()) if isinstance(rows, dict) else rows
                singular = table[:-3] + "y" if table.endswith("ies") else table.rstrip("s")
                fixed = not any(name.startswith(_CREATE_PREFIXES) and singular in name for name in tool_names)
                names = dict.fromkeys(next((str(row[key]) for key in _NAME_FIELDS if row.get(key)), "") for row in rows)
                names = [truncate(name, 50) for name in names if name][:12] if fixed else []
                label = f"{table} ({len(rows)}{', fixed for user tools' if fixed else ''})"
                parts.append(f"{label}: {', '.join(names)}" if names else label)
            notes[env] = header + ((" Record tables: " + "; ".join(parts)) if parts else "")
        return notes

    @retry("plan_agent")
    async def _plan_scenario(self, chain: QueryGenContext, *, context: ScenGenContext) -> None:
        """Plan the persona's lifecycle: objective, opening narrative, and phase ladder."""
        agent = self.plan_agent

        def build_prompt() -> str:
            return PLAN_AGENT_USER_PROMPT.format(
                persona=chain.persona,
                sketches=load_sketches_from_config(
                    self.config.environment_config_path, self.config.sketch_folder, self._seeded_rows(),
                ),
            )

        output_json = await self._run_stage(
            agent, id=chain.id, sub_id=agent.name, context=context,
            tags=("scenario", "objective", "time", "phases"),
            build_prompt=build_prompt,
        )
        start_time = parse_iso_time(output_json["time"])
        assert start_time is not None, "<time> must be an ISO 8601 timestamp, e.g. 2026-08-04T09:00:00."
        phases = self._load_phases(chain, output_json["phases"])
        objective = str(output_json["objective"]).strip()
        assert objective, "<objective> must be one non-empty sentence."
        self._validate_ladder(phases, start_time=start_time)

        narrative = str(output_json["scenario"]).strip()
        chain.scenarios.append(Scenario(
            narrative=narrative,
            start_time=start_time,
            objective=objective,
            phases=phases,
        ))
        self._commit_phases(chain, phases)

    async def _seed_one(self, chain: QueryGenContext, env: str) -> None:
        """Build one environment's opening world through its tools, from the built-in default world."""
        scenario = chain.current_scenario
        assert scenario is not None, "SeedAgent requires a planned Scenario."
        agent = self.seed_agent
        default = self.tool_manager.default_world(env)
        # The Opening Event lives in the Phase-1 environments; later-phase environments hold only footprint and history
        opens_now = env in scenario.phases[0].envs
        prompt = SEED_AGENT_USER_PROMPT.format(
            scenario=scenario.narrative,
            time=scenario.start_time,
            opening_event=(
                scenario.phases[0].event.description if opens_now
                else "None. This environment opens in a later phase: add only the footprint and history the Scenario "
                "places here; if it places none, leave the default world unchanged and say so."
            ),
            ladder=render_ladder(scenario),
            current_configs=json.dumps(
                scenario.state, ensure_ascii=False, indent=2,
            ) if scenario.state else "None",
            env_name=env,
            record_tables=", ".join(self.tool_manager.record_tables(default)) or "(none)",
            schema=self.tool_manager.get_config_schema([env], mode="Python"),
        )

        def check(state: dict) -> str:
            if opens_now and _records(state[env]) == _records(default):
                return (
                    "You created no records. The opening world must hold the persona's footprint, the third parties "
                    "the scenario names, and the Opening Event's trace; only the phase objectives are absent. "
                    "Create them through the environment tools or author_upsert_row, or reply "
                    "<blocked>reason</blocked> if the plan's opening presupposes nothing the "
                    "tables can store."
                )
            clock = state[CLOCK_ENV].get("current_time", "")
            if LifecycleRuntime._same_time(clock, scenario.start_time):
                return ""
            # History writes often leave the clock early; jump forward once records exist.
            try:
                early = (
                    not clock
                    or LifecycleRuntime._compare_times(clock, scenario.start_time) < 0
                )
            except ValueError:
                early = True
            if early:
                state[CLOCK_ENV]["current_time"] = scenario.start_time
                state[env] = self.tool_manager.advance_state(env, state[env], scenario.start_time)
                self.logger.logger.info(
                    "⏰ Auto-advanced %s clock from %s to Opening Time %s",
                    env, clock or "unset", scenario.start_time,
                )
                return ""
            return (
                f"The clock is at {clock or 'unset'}; set it to the Opening Time {scenario.start_time} "
                "(after every pre-existing record is created), then reply with your summary."
            )

        _, state, calls = await self._author_world(
            agent, id=chain.id, sub_id=f"{agent.name}:{env}", context=chain,
            system_prompt=SEED_AGENT_PROMPT, prompt=prompt,
            state={env: default, CLOCK_ENV: {}, AUTHOR_ENV: {}},
            envs=[env, CLOCK_ENV, AUTHOR_ENV], check=check, max_steps=self.config.max_interaction_steps,
        )
        scenario.state[env] = state[env]
        authored = sum(1 for call in calls if self.tool_manager.is_author_tool(call.get("name", "")))
        self.logger.logger.info(
            "🌱 Seeded %s with %d tool call(s) (%d author upsert(s)).", env, len(calls), authored,
        )

    async def seed(self, chain: QueryGenContext) -> None:
        """Materialize the lifecycle's opening world exactly once."""
        scenario = chain.current_scenario
        assert scenario is not None, "seed() requires a planned Scenario."
        scenario.state = {}
        for env in chain.envs:
            await self._seed_one(chain, env)

    @retry("merge_agent")
    async def _merge_gaps(self, context: ScenGenContext) -> None:
        """Merge near-duplicate environment gaps, rewriting each phase's gap to its merged direction."""
        gap_phases = [item for _chain, item in context.misses]

        agent = self.merge_agent

        def build_prompt() -> str:
            directions = "\n".join(
                f"{item.id} | {item.objective} | {item.gap}" for item in gap_phases
            )
            return MERGE_AGENT_USER_PROMPT.format(gap_directions=directions)

        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name,
            context=context, tags=("merged",), build_prompt=build_prompt,
        )
        merged = output_json["merged"]
        assert isinstance(merged, list), "<merged> must be a JSON array."
        by_id = {item.id: item for item in gap_phases}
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
            for phase_id in entry["ids"]:
                by_id[phase_id].gap = entry["gap"]
        self.logger.logger.info("🧬 Merged %d gap(s) into %d.", len(gap_phases), len(merged))

    async def _build_gap_envs(self, context: ScenGenContext, chains: int) -> None:
        """Merge the batch's gap directions and build one new environment per distinct gap."""
        all_misses = context.misses

        # 1. Merge the batch's gaps in one cross-domain pass; on failure each miss keeps its own gap
        if all_misses:
            try:
                await self._merge_gaps(context)
            except Exception as e:
                self.logger.logger.error(
                    "❌ Gap merge failed; building one env per raw gap (%d instead of a merged set): %s", len(all_misses), e,
                )

        # 2. Build one new environment per distinct gap using EnvGen
        gap_groups: Dict[str, List[PhaseBinding]] = {}
        for chain, item in all_misses:
            gap_groups.setdefault(item.gap, []).append((chain, item))
        self._log_env_stats(chains, context.phases, all_misses, len(gap_groups))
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
                item.envs.append(env)
                if env not in chain.envs:
                    chain.envs.append(env)

        # Skip every miss no environment resolved so it cannot poison its chain
        for _chain, item in all_misses:
            if not item.envs:
                item.status = "skipped"
                item.skip_reason = "gap_unfilled"
        self.logger.logger.info("🏗️ Built %d/%d new env(s).", created, len(gap_groups))

    def _cut_unfilled_gaps(self, chains: List[QueryGenContext]) -> None:
        """An ordered ladder cannot skip a rung: end each ladder before its first unfilled gap."""
        for chain in chains:
            scenario = chain.current_scenario
            cut = next((i for i, item in enumerate(scenario.phases) if item.skip_reason == "gap_unfilled"), None)
            if cut is None:
                continue
            dropped = [item.id for item in scenario.phases[cut:]]
            scenario.phases = scenario.phases[:cut]
            chain.envs = list(dict.fromkeys(env for item in scenario.phases for env in item.envs))
            if scenario.phases:
                self.logger.logger.warning("⚠️ Chain %s ladder cut before unfilled gap: dropped %s", chain.id[:8], ", ".join(dropped))
            else:
                chain.error = f"lifecycle_gap_unfilled:{dropped[0]}"
                self.logger.logger.warning("⚠️ Chain %s rejected: %s", chain.id[:8], chain.error)

    async def _replan(self, blocked: List[Tuple[QueryGenContext, WorldBlocked]], *, context: ScenGenContext) -> List[QueryGenContext]:
        """Re-plan the chains whose opening world the Seed could not build, with the block reason in the planner's mailbox."""
        chains = [chain for chain, _reason in blocked]
        sketches = load_sketches_from_config(
            self.config.environment_config_path, self.config.sketch_folder, self._seeded_rows(),
        )
        for chain, reason in blocked:
            self.context_manager.set_prompt(
                chain.id,
                self.plan_agent.name,
                PLAN_REPLAN_USER_PROMPT.format(
                    reason=reason, persona=chain.persona, sketches=sketches,
                ),
            )
            chain.scenarios.pop()
            chain.envs.clear()
            chain.error = None
        self.logger.logger.info("♻️ Re-planning %d chain(s) whose opening world was blocked.", len(chains))
        results = await asyncio.gather(
            *(self._plan_scenario(chain, context=context) for chain in chains),
            return_exceptions=True,
        )
        planned = self._survivors(chains, results, "re-planning")
        for chain in planned:
            # EnvGen has already run for this batch: a re-plan must stay within existing environments
            gap = next((item for item in chain.current_scenario.phases if item.gap.strip()), None)
            if gap is not None:
                chain.error = f"replan_gap:{gap.id}"
                self.logger.logger.warning("⚠️ Chain %s rejected: %s", chain.id[:8], chain.error)
        return [chain for chain in planned if chain.error is None and chain.envs]

    def _survivors(self, chains: List[QueryGenContext], results: list, stage: str) -> List[QueryGenContext]:
        """Keep the chains whose gathered `stage` result is not an exception; record and log the rest."""
        for chain, result in zip(chains, results):
            if isinstance(result, Exception):
                chain.error = (
                    f"{stage} blocked: {result}" if isinstance(result, WorldBlocked)
                    else "".join(traceback.format_exception(result))
                )
                self.logger.logger.warning("⚠️ Chain %s failed at %s: %s", chain.id[:8], stage, result)
        return [chain for chain, result in zip(chains, results) if not isinstance(result, Exception)]

    async def _run_batch(self, context: ScenGenContext, chains: List[QueryGenContext]) -> List[QueryGenContext]:
        """Plan, materialize, and execute one lifecycle for each chain."""
        # 1. Plan each chain's lifecycle ladder.
        results = await asyncio.gather(
            *(self._plan_scenario(chain, context=context) for chain in chains),
            return_exceptions=True,
        )
        planned = [
            chain for chain in self._survivors(chains, results, "planning")
            if chain.current_scenario.pending_phases
        ]
        context.phases = [
            (chain, item)
            for chain in planned
            for item in chain.current_scenario.pending_phases
        ]

        # 2. Resolve any environment gaps before state materialization.
        if self.config.enable_env_gen:
            await self._build_gap_envs(context, len(planned))
        else:
            self._log_env_stats(len(planned), context.phases, [], 0)

        self._cut_unfilled_gaps(planned)
        # Generated gap envs count toward the same distinct-env cap.
        for chain in planned:
            if chain.error:
                continue
            union = {env for item in chain.current_scenario.phases for env in item.envs}
            if len(union) > self.config.max_lifecycle_envs:
                chain.error = f"lifecycle_env_overflow:{len(union)}"
                self.logger.logger.warning("⚠️ Chain %s rejected: %s", chain.id[:8], chain.error)
        planned = [chain for chain in planned if chain.error is None]

        # 3. Materialize each lifecycle's opening world; a plan the Seed cannot realize is re-planned once.
        seedable = [
            chain for chain in planned
            if chain.current_scenario.pending_phases and chain.envs
        ]
        seed_results = await asyncio.gather(
            *(self.seed(chain) for chain in seedable),
            return_exceptions=True,
        )
        ready = self._survivors(seedable, seed_results, "seeding")
        blocked = [(chain, result) for chain, result in zip(seedable, seed_results) if isinstance(result, WorldBlocked)]
        if blocked:
            replanned = await self._replan(blocked, context=context)
            seed_results = await asyncio.gather(
                *(self.seed(chain) for chain in replanned),
                return_exceptions=True,
            )
            ready += self._survivors(replanned, seed_results, "seeding")

        # 4. Let QueryGen walk each chain's ladder to completion.
        self.logger.logger.info("🚀 Handing off %d/%d persona chain(s) to QueryGen.", len(ready), len(chains))
        run_results = await asyncio.gather(
            *(self.query_gen.gen(context=chain) for chain in ready),
            return_exceptions=True,
        )
        for chain in self._survivors(ready, run_results, "QueryGen"):
            if chain.error:
                self.logger.logger.warning("⚠️ Chain %s (envs: %s) failed: %s", chain.id[:8], ", ".join(chain.envs), chain.error.splitlines()[-1])
        return ready

    def _validate_setup(self) -> None:
        """Fail fast on a setup the batch could never run with."""
        config = self.config
        if min(config.num_persona, config.max_retries) < 1:
            raise ValueError("❌ Both num_persona and max_retries must be >= 1.")
        if not config.persona_pool_path.exists():
            raise ValueError(f"❌ Persona pool not found: {config.persona_pool_path}.")
        if not config.enable_env_gen and not self.tool_manager.servers:
            raise ValueError("❌ Using enable_env_gen=False requires at least one existing environments.")

    async def gen(self, **overrides) -> List[QueryGenContext]:
        # 1. Validate the setup, then draw N unused personas
        self._replace_config(**overrides)
        self._validate_setup()
        personas = self._draw_personas(self.config.num_persona)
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

        # 2. Run the batch: one planned lifecycle per chain
        context = ScenGenContext(config=self.config, id=uuid4().hex)
        chains: List[QueryGenContext] = []
        # An interrupt mid-batch must still reach the dump in the finally
        try:
            self.logger.logger.info("🗺️ Plan %d Chain(s).", len(active))
            chains = await self._run_batch(context, active)

            # 3. Finalize every chain that ran, keeping whatever turns it managed
            for chain in chains:
                if chain.status != "finalized":
                    try:
                        await self.query_gen.gen(context=chain, finalize=True)
                    except Exception:
                        self.logger.logger.exception("⚠️ Finalize failed for chain %s.", chain.id[:8])
        finally:
            # Both loggers: ScenGen's own planning agents, and whatever QueryGen never terminated
            for id_ in list(self.logger.logs):
                await self.dump_log(id_)
            for id_ in list(self.query_gen.logger.logs):
                await self.query_gen.dump_log(id_)
        return chains
