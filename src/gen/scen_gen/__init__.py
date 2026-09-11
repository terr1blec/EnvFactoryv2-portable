import asyncio
import json
import random
import re
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, RunContextWrapper, function_tool, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.lifecycle.runtime import LifecycleRuntime
from src.gen.query_gen.instructions import get_world_agent_instructions
from src.gen.query_gen.query import (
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
from src.tools.tool_manager import ToolManager
from src.utils.agent_tools import search
from src.utils.decorator import retry
from src.utils.parser import parse_iso_time
from src.utils.sketch import load_sketch, load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)

PhaseBinding = Tuple[QueryGenContext, Phase]

_MIN_PERSONA_AGE = 18 # The fleet models adult accounts, enrollments, and employment
_MAX_PERSONA_CHARS = 300
_ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")
_WORD = re.compile(r"[a-z][a-z0-9]+")
_GENERIC_PERSONA_WORDS = frozenset({
    "candidate", "certification", "certified", "environment", "professional",
    "portal", "service", "system", "tool", "user", "workflow",
})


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
    plan_temperature: float = 0.2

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
        if not 0 <= self.plan_temperature <= 2:
            raise ValueError("plan_temperature must satisfy 0 <= plan_temperature <= 2.")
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
            model_settings=replace(
                self.model_settings, temperature=self.config.plan_temperature
            ),
            instructions=get_plan_agent_instructions,
            tools=[search],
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

    async def _run_agent(self, agent: Agent, **kwargs):
        if agent is self.plan_agent:
            # Session history carries the budget across output retries and replanning.
            # A closure per run prevents parallel chains from sharing a search budget.
            session = kwargs.get("session")
            history = await session.get_items() if session else []
            used = any(
                item.get("type") == "function_call" and item.get("name") == "search"
                for item in history
            )

            @function_tool(name_override="search")
            async def plan_search(ctx: RunContextWrapper, query: str) -> str:
                """Optional single search for a naming convention, title, or light background.

                Simulator facts must come from the supplied environment, never web search.
                """
                nonlocal used
                if used:
                    return "Search budget exhausted. Finalize from the supplied capability."
                used = True  # Reserve before awaiting, including parallel tool calls.
                return await search.on_invoke_tool(ctx, json.dumps({"query": query}))

            agent = agent.clone(tools=[plan_search])
        return await super()._run_agent(agent, **kwargs)

    def _load_personas(self) -> List[dict]:
        """Load concise adult-compatible persona seeds from JSONL."""
        rows = []
        for raw in self.config.persona_pool_path.read_text(
            encoding="utf-8"
        ).splitlines():
            if not raw.strip():
                continue
            row = json.loads(raw)
            if not isinstance(row, dict):
                continue
            persona = row.get("persona")
            if not isinstance(persona, str):
                continue
            persona = persona.strip()
            if (
                not persona
                or len(persona) > _MAX_PERSONA_CHARS
                or isinstance(row.get("age"), int)
                and row["age"] < _MIN_PERSONA_AGE
            ):
                continue
            rows.append({**row, "persona": persona})
        return rows

    def _draw_personas(self, n: int) -> List[dict]:
        """Randomly draw persona seeds for open-world planning."""
        rows = self._load_personas()
        return self._rng.sample(rows, min(n, len(rows))) if rows else []

    def _persona_keywords(self, envs: List[str]) -> List[str]:
        """Return sketch-owned matching hints, with a conservative text fallback."""
        phrases = []
        for env in envs:
            sketch = load_sketch(env, self.config.sketch_folder)
            declared = sketch.get("persona_keywords") or []
            if isinstance(declared, list):
                phrases.extend(
                    item.strip().lower()
                    for item in declared
                    if isinstance(item, str) and item.strip()
                )
            if not declared:
                text = f"{sketch.get('domain', '')} {sketch.get('description', '')}"
                phrases.extend(
                    token for token in _WORD.findall(text.lower())
                    if len(token) >= 5 and token not in _GENERIC_PERSONA_WORDS
                )
        return list(dict.fromkeys(phrases))

    @staticmethod
    def _persona_score(persona: str, keywords: List[str]) -> int:
        """Score explicit phrase matches above incidental token overlap."""
        words = _WORD.findall(persona.lower())
        text = " " + " ".join(words) + " "
        tokens = set(words)
        score = 0
        for phrase in keywords:
            phrase_words = _WORD.findall(phrase)
            if not phrase_words:
                continue
            if " " + " ".join(phrase_words) + " " in text:
                score += 100
            else:
                score += len(tokens & set(phrase_words))
        return score

    def _fixed_environment_scopes(self, n: int) -> List[List[str]]:
        """Choose an existing capability before persona selection."""
        anchors = list(self.tool_manager.servers)
        self._rng.shuffle(anchors)
        return [[anchors[index % len(anchors)]] for index in range(n)]

    def _draw_fixed_pairs(self, n: int) -> List[Tuple[dict, List[str]]]:
        """Pair each preselected capability with a matching short persona seed."""
        rows = self._load_personas()
        if not rows:
            return []
        scopes = self._fixed_environment_scopes(n)
        remaining = list(rows)
        pairs = []
        for scope in scopes:
            keywords = self._persona_keywords(scope)
            scored = [
                (self._persona_score(row["persona"], keywords), index, row)
                for index, row in enumerate(remaining)
            ]
            # Sample compatible personas, not only the global argmax (often one row
            # in the entire pool). Prefer full phrases over incidental word overlap.
            candidates = [item for item in scored if item[0] >= 100]
            candidates = candidates or [item for item in scored if item[0] > 0]
            candidates = candidates or scored
            _, index, row = self._rng.choices(
                candidates, weights=[max(1, item[0]) for item in candidates], k=1,
            )[0]
            pairs.append((row, scope))
            remaining.pop(index)
            if not remaining:
                break
        return pairs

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
        assert isinstance(raw_items, list), "Plan phases must be a JSON array."
        for item in raw_items:
            assert isinstance(item, dict), "Every phase must be a JSON object."
            for key in ("id", "objective"):
                assert isinstance(item.get(key), str) and item[key].strip(), f"Phase {key} must be a non-empty string."
            assert isinstance(item.get("event"), dict), "Phase event must be a JSON object."
            for key in ("description", "scheduled_at"):
                assert isinstance(item["event"].get(key), str) and item["event"][key].strip(), f"Event {key} must be a non-empty string."
            envs = item.get("envs", [])
            assert isinstance(envs, list) and all(isinstance(env, str) and env.strip() for env in envs), "Phase envs must be an array of environment names."
            assert len(envs) == len(set(envs)), "Phase envs must not contain duplicates."
            assert isinstance(item.get("gap", ""), str), "Phase gap must be a string."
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
            if not self.config.enable_env_gen and chain.planning_envs:
                outside = sorted(set(item.envs) - set(chain.planning_envs))
                assert not outside, (
                    f"Phase '{item.id}' names environment(s) outside its preselected "
                    f"capability scope: {outside}."
                )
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
            if index and item.envs:
                event_writers = [
                    env for env in item.envs
                    if self.tool_manager.authoring_policy(env).get("advance")
                ]
                assert event_writers, (
                    f"Phase '{item.id}' requires a new external Event, but none of "
                    "its environments declares Advance authoring capability. Merge "
                    "this work into phase 1 or remove it."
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

    @staticmethod
    def _summarize_paths(paths: list) -> str:
        labels = []
        for path in paths:
            label = str(path).strip("/").replace("/*/", " ").replace("/", " ")
            if label:
                labels.append(label)
        return ", ".join(labels) if labels else "none"

    @staticmethod
    def _summarize_default_inventory(default: dict) -> str:
        """Expose compact fixture facts needed to keep Plan openings realizable."""
        items = []
        for key, value in default.items():
            if not isinstance(value, dict):
                continue
            if not value:
                items.append(f"{key}=empty")
                continue
            rows = list(value.values())
            if not all(isinstance(row, dict) for row in rows):
                continue
            details = []
            for field_name in ("status", "verification_status"):
                counts: Dict[str, int] = {}
                for row in rows:
                    if field_name in row:
                        label = str(row[field_name])
                        counts[label] = counts.get(label, 0) + 1
                if counts:
                    rendered = ",".join(
                        f"{label}:{count}" for label, count in sorted(counts.items())
                    )
                    details.append(f"{field_name}[{rendered}]")
            suffix = f" ({'; '.join(details)})" if details else ""
            items.append(f"{key}={len(rows)} rows{suffix}")
        return "; ".join(items) or "no top-level collections"

    def _seeded_rows(self, env_names: Optional[List[str]] = None) -> Dict[str, str]:
        """Summarize fixture timing and authoring capabilities without raw policy JSON."""
        notes = {}
        for env in env_names or self.tool_manager.servers:
            default = self.tool_manager.default_world(env)
            dates: List[str] = []
            _collect_dates(default, dates)
            policy = self.tool_manager.authoring_policy(env)
            notes[env] = (
                f"Clock: {default.get('current_time') or default.get('current_date') or 'none'}. "
                f"Dated state: {min(dates) + '..' + max(dates) if dates else 'none'}. "
                f"Default inventory: {self._summarize_default_inventory(default)}. "
                f"Seed may establish: {self._summarize_paths(policy.get('seed', []))}. "
                f"Later Events may change: {self._summarize_paths(policy.get('advance', []))}. "
                "All other state is authoritative."
            )
        return notes

    def _planning_catalog(self, chain: QueryGenContext) -> str:
        env_names = chain.planning_envs or None
        return load_sketches_from_config(
            self.config.environment_config_path,
            self.config.sketch_folder,
            self._seeded_rows(env_names),
            env_names=env_names,
        )

    @retry("plan_agent")
    async def _plan_scenario(self, chain: QueryGenContext, *, context: ScenGenContext) -> None:
        """Plan the persona's lifecycle: objective, opening narrative, and phase ladder."""
        agent = self.plan_agent

        def build_prompt() -> str:
            return PLAN_AGENT_USER_PROMPT.format(
                persona=chain.persona,
                sketches=self._planning_catalog(chain),
            )

        output_json = await self._run_stage(
            agent, id=chain.id, sub_id=agent.name, context=context,
            tags=("plan",), build_prompt=build_prompt,
        )
        plan = output_json["plan"]
        assert isinstance(plan, dict), "<plan> must contain one JSON object."
        for field_name in ("scenario", "objective", "time", "phases"):
            assert field_name in plan, f"<plan> must include '{field_name}'."
        for field_name in ("scenario", "objective", "time"):
            assert isinstance(plan[field_name], str) and plan[field_name].strip(), f"Plan {field_name} must be a non-empty string."
        start_time = parse_iso_time(plan["time"])
        assert start_time is not None, "<time> must be an ISO 8601 timestamp, e.g. 2026-08-04T09:00:00."
        phases = self._load_phases(chain, plan["phases"])
        objective = str(plan["objective"]).strip()
        assert objective, "<objective> must be one non-empty sentence."
        self._validate_ladder(phases, start_time=start_time)

        narrative = str(plan["scenario"]).strip()
        assert narrative, "<scenario> must be non-empty."
        chain.scenarios.append(Scenario(
            narrative=narrative,
            start_time=start_time,
            objective=objective,
            phases=phases,
        ))
        self._commit_phases(chain, phases)

    async def seed(self, chain: QueryGenContext) -> None:
        """Author the whole opening in one private transaction, then publish together."""
        scenario = chain.current_scenario
        assert scenario is not None, "seed() requires a planned Scenario."
        defaults = {env: self.tool_manager.default_world(env) for env in chain.envs}
        baseline = LifecycleRuntime(self.tool_manager).advance_clocks(defaults, scenario.start_time)
        prompt = SEED_AGENT_USER_PROMPT.format(
            scenario=scenario.narrative, time=scenario.start_time,
            opening_event=scenario.phases[0].event.description,
            ladder=render_ladder(scenario),
            schema=self.tool_manager.get_config_schema(chain.envs, mode="Python"),
        )
        trajectory, state, calls = await self._author_world(
            self.seed_agent, id=chain.id, sub_id=self.seed_agent.name, context=chain,
            system_prompt=SEED_AGENT_PROMPT, prompt=prompt, state=baseline,
            envs=chain.envs, mode="seed", max_steps=self.config.max_interaction_steps,
            probe_envs=scenario.phases[0].envs,
        )
        summary = next(
            (str(step.get("content") or "") for step in reversed(trajectory)
             if step.get("role") == "assistant" and not step.get("tools")), "",
        )
        scenario.state = state
        scenario.seed_notes = {"world": summary}
        scenario.seed_baseline = baseline
        scenario.seed_calls = calls
        scenario.seed_version = 2
        self.logger.logger.info("🌱 Seeded %d environment(s) atomically with %d edit batch(es).", len(chain.envs), len(calls))

    @retry("merge_agent")
    async def _merge_gaps(self, context: ScenGenContext) -> None:
        """Merge near-duplicate environment gaps, rewriting each phase's gap to its merged direction."""
        # Phase ids are unique within one ladder only; the batch keys them by chain as well
        by_id = {f"{chain.id}.{item.id}": item for chain, item in context.misses}

        agent = self.merge_agent

        def build_prompt() -> str:
            directions = "\n".join(
                f"{key} | {item.objective} | {item.gap}" for key, item in by_id.items()
            )
            return MERGE_AGENT_USER_PROMPT.format(gap_directions=directions)

        output_json = await self._run_stage(
            agent, id=context.id, sub_id=agent.name,
            context=context, tags=("merged",), build_prompt=build_prompt,
        )
        merged = output_json["merged"]
        assert isinstance(merged, list), "<merged> must be a JSON array."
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
        self.logger.logger.info("🧬 Merged %d gap(s) into %d.", len(by_id), len(merged))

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
        for chain, reason in blocked:
            self.context_manager.set_prompt(
                chain.id,
                self.plan_agent.name,
                PLAN_REPLAN_USER_PROMPT.format(
                    reason=reason,
                    persona=chain.persona,
                    sketches=self._planning_catalog(chain),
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
                continue
            # Gap phases had no concrete envs at Plan time. Check their actual
            # capabilities now, before spending Seed/QueryGen calls on the chain.
            try:
                self._validate_ladder(
                    chain.current_scenario.phases,
                    start_time=chain.current_scenario.start_time,
                )
            except AssertionError as exc:
                chain.error = f"lifecycle_capability:{exc}"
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
        if self.config.enable_env_gen:
            pairs = [
                (persona, [])
                for persona in self._draw_personas(self.config.num_persona)
            ]
        else:
            pairs = self._draw_fixed_pairs(self.config.num_persona)
        if not pairs:
            self.logger.logger.warning("⚠️ No personas remain in the pool.")
            return []
        active = [
            QueryGenContext(
                config=self.query_gen.config,
                id=uuid4().hex,
                persona=persona["persona"],
                planning_envs=planning_envs,
            )
            for persona, planning_envs in pairs
        ]
        for chain in active:
            if chain.planning_envs:
                self.logger.logger.info(
                    "🔗 Fixed capability %s paired with persona: %s",
                    ", ".join(chain.planning_envs),
                    chain.persona,
                )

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
            # Every nested logger: planning, QueryGen, and GradeGen leftover from an interrupt
            await self.dump_pending_logs()
            await self.query_gen.dump_pending_logs()
            await self.query_gen.grade_gen.dump_pending_logs()
        return chains
