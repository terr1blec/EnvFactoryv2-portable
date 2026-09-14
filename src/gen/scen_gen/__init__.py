import asyncio
import hashlib
import json
import random
import re
import traceback
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig, WorldBlocked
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
from src.gen.scen_gen.ecosystem import (
    load_ecosystems, register_ecosystem, render_ecosystem, validate_ecosystem,
)
from src.gen.scen_gen.prompts import (
    PLAN_AGENT_USER_PROMPT, PLAN_REPLAN_USER_PROMPT,
    SEED_AGENT_PROMPT, SEED_AGENT_USER_PROMPT,
    ECOSYSTEM_AGENT_PROMPT, ECOSYSTEM_AGENT_USER_PROMPT,
)
from src.tools.tool_manager import ToolManager
from src.tools.world_author import (
    WorldAuthor,
    matches,
    parts,
    validate_authoring_compatibility,
)
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from src.utils.agent_tools import search, extract
from src.utils.parser import parse_iso_time
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)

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


def _seed_proposal(value) -> dict:
    """Select the final Seed tag and parse its strict JSON object."""
    if isinstance(value, list) and value:
        value = value[-1]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"<seed> must contain valid JSON: {exc.msg}"
            ) from exc
    if (
        not isinstance(value, dict)
        or set(value) != {"environments", "summary"}
        or not isinstance(value["environments"], dict)
        or not isinstance(value["summary"], str)
    ):
        raise ModelOutputValidationError(
            "<seed> must contain exactly object environments and string summary"
        )
    return value


@dataclass
class ScenGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    ecosystem_model: str = "deepseek"
    seed_model: str = "deepseek"

    # Pipeline configuration
    seed: Optional[int] = None
    max_retries: int = 3
    max_interaction_steps: int = 30 # Tool rounds SeedAgent may spend building one environment
    num_lifecycles: int = 10
    max_lifecycle_envs: int = 8 # Distinct-env cap across one lifecycle ladder
    max_phases: int = 4
    plan_temperature: float = 0.2

    # File management
    environment_config_path: str = "configs/environment_config.json"
    sketch_folder: str = "envs/sketches"
    ecosystem_config_path: str = "configs/ecosystem_config.json"
    ecosystem_name: Optional[str] = None # Reuse this name, or generate it if absent

    def __post_init__(self):
        super().__post_init__()
        if not 1 <= self.max_phases <= 4:
            raise ValueError(
                "max_phases must satisfy 1 <= max_phases <= 4."
            )
        if not 0 <= self.plan_temperature <= 2:
            raise ValueError("plan_temperature must satisfy 0 <= plan_temperature <= 2.")
        if self.max_lifecycle_envs < 1:
            raise ValueError("max_lifecycle_envs must be >= 1.")
        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.ecosystem_config_path = Path(self.ecosystem_config_path)
        if self.ecosystem_name is not None and (
            not isinstance(self.ecosystem_name, str)
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", self.ecosystem_name)
        ):
            raise ValueError("ecosystem_name must start with a letter and contain only letters, digits, _ or -")


@dataclass
class ScenGenContext:
    """Batch-level context: one per gen() call, shared by every chain in the batch."""
    config: ScenGenConfig
    id: str


class ScenGen(Gen):
    def __init__(
        self,
        config: ScenGenConfig,
        query_gen_config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
    ):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        self.query_gen = QueryGen(query_gen_config, grade_gen_config, tool_manager=self.tool_manager)
        super().__init__(config)
        self._rng = random.Random(self.config.seed)
        self.ecosystem = {}
        self.last_batch_summary = {}
        self._stages = {}

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model, replay_reasoning=False)
        self.ecosystem_model = self._load_model(self.config.ecosystem_model, replay_reasoning=False)
        self.seed_model = self._load_model(self.config.seed_model, replay_reasoning=False)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.ecosystem_agent = Agent(
            name="EcosystemAgent", model=self.ecosystem_model,
            model_settings=self.model_settings, instructions=ECOSYSTEM_AGENT_PROMPT,
            tools=[search, extract],
        )
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=replace(
                self.model_settings, temperature=self.config.plan_temperature
            ),
            instructions=get_plan_agent_instructions,
        )
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
            model_settings=self.model_settings,
            instructions=get_world_agent_instructions,
        )


    def _load_phases(self, chain: QueryGenContext, raw_items: list) -> List[Phase]:
        """Parse a ladder served entirely by its preselected ecosystem scope."""
        assert isinstance(raw_items, list), "Plan phases must be a JSON array."
        for item in raw_items:
            assert isinstance(item, dict), "Every phase must be a JSON object."
            assert set(item) == {"id", "objective", "event", "envs"}, (
                "Every phase must contain exactly id, objective, event, and envs."
            )
            for key in ("id", "objective"):
                assert isinstance(item.get(key), str) and item[key].strip(), f"Phase {key} must be a non-empty string."
            assert isinstance(item.get("event"), dict), "Phase event must be a JSON object."
            assert set(item["event"]) == {"description", "scheduled_at"}, (
                "Phase event must contain exactly description and scheduled_at."
            )
            for key in ("description", "scheduled_at"):
                assert isinstance(item["event"].get(key), str) and item["event"][key].strip(), f"Event {key} must be a non-empty string."
            envs = item.get("envs", [])
            assert isinstance(envs, list) and all(isinstance(env, str) and env.strip() for env in envs), "Phase envs must be an array of environment names."
            assert len(envs) == len(set(envs)), "Phase envs must not contain duplicates."
        phases = [load_authored_phase(item) for item in raw_items]
        assert phases, "<phases> must contain at least one phase."
        known = set()
        for item in phases:
            assert item.id, "Every phase must carry a short, unique snake_case id."
            assert item.id not in known, f"Phase id '{item.id}' is already used; ids must be unique across the whole ladder."
            known.add(item.id)
        known_envs = set(self.tool_manager.servers)
        for item in phases:
            assert item.envs, (
                f"Phase '{item.id}' must carry a non-empty 'envs' list; "
                "develop missing capabilities separately with EnvGen."
            )
            missing = sorted(set(item.envs) - known_envs)
            assert not missing, f"Phase '{item.id}' names non-existent environment(s) {missing}; only pick names from the given environment descriptions."
            if chain.planning_envs:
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
            assert item.envs, (
                f"Phase '{item.id}' must use existing environments; develop missing capabilities separately."
            )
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
        for env in sorted(union):
            default = self.tool_manager.default_world(env)
            for field_name in ("current_time", "current_date"):
                current = default.get(field_name)
                if isinstance(current, str):
                    assert LifecycleRuntime._compare_times(current, start_time) <= 0, (
                        f"Scenario start_time {start_time} precedes {env}'s "
                        f"{field_name} {current}; lifecycle clocks cannot move backward."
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

    @staticmethod
    def _summarize_protected_identity_anchors(default: dict, protected: list) -> str:
        """Expose bounded identities that Seed cannot invent or replace."""
        identity_collections = {
            "accounts", "contacts", "customers", "employees", "members",
            "patients", "people", "persons", "students", "users", "workers",
        }
        protected_roots = {
            parts[0]
            for path in protected
            if len(parts := [part for part in str(path).split("/") if part]) == 1
            and parts[0] in identity_collections
        }
        groups = []
        for collection in sorted(protected_roots):
            rows = default.get(collection)
            if not isinstance(rows, dict):
                continue
            anchors = []
            for key, row in sorted(rows.items(), key=lambda item: str(item[0]))[:24]:
                if not isinstance(row, dict):
                    continue
                identifier = next(
                    (
                        row.get(field)
                        for field in ("employee_id", "user_id", "account_id", "id")
                        if row.get(field) is not None
                    ),
                    key,
                )
                name = next(
                    (
                        row.get(field)
                        for field in ("display_name", "name", "full_name", "user_name", "email")
                        if row.get(field)
                    ),
                    None,
                )
                if name is None:
                    name = " ".join(
                        str(row.get(field, "")).strip()
                        for field in ("first_name", "last_name")
                    ).strip()
                qualifiers = [
                    f"{field}={row[field]}"
                    for field in (
                        "department", "job_title", "employee_type",
                        "status", "account_enabled",
                    )
                    if row.get(field) not in (None, "")
                ]
                rendered = f"{identifier}={name}" if name else str(identifier)
                if qualifiers:
                    rendered += f" ({', '.join(qualifiers)})"
                anchors.append(rendered)
            if anchors:
                suffix = f", +{len(rows) - len(anchors)} more" if len(rows) > len(anchors) else ""
                groups.append(f"{collection}[{', '.join(anchors)}{suffix}]")
        return "; ".join(groups) or "none"

    def _seeded_rows(self, env_names: Optional[List[str]] = None) -> Dict[str, str]:
        """Summarize fixture timing and authoring capabilities without raw policy JSON."""
        notes = {}
        for env in env_names or self.tool_manager.servers:
            default = self.tool_manager.default_world(env)
            dates: List[str] = []
            _collect_dates(default, dates)
            policy = self.tool_manager.authoring_policy(env)
            seed_paths = [
                path for path in policy.get("seed", [])
                if not any(
                    matches(tuple(parts(path)), protected)
                    for protected in policy.get("protected", [])
                )
            ]
            notes[env] = (
                f"Clock: {default.get('current_time') or default.get('current_date') or 'none'}. "
                f"Dated state: {min(dates) + '..' + max(dates) if dates else 'none'}. "
                f"Default inventory: {self._summarize_default_inventory(default)}. "
                f"Protected identity anchors: "
                f"{self._summarize_protected_identity_anchors(default, policy.get('protected', []))}. "
                f"Seed may establish: {self._summarize_paths(seed_paths)}. "
                f"Later Events may change: {self._summarize_paths(policy.get('advance', []))}. "
                "All other state is authoritative."
            )
        return notes

    def _planning_catalog(self, chain: QueryGenContext) -> str:
        env_names = chain.planning_envs or None
        catalog = load_sketches_from_config(
            self.config.environment_config_path,
            self.config.sketch_folder,
            self._seeded_rows(env_names),
            env_names=env_names,
        )
        brief = render_ecosystem(getattr(self, "ecosystem", {}))
        return f"{brief}\n\n{catalog}" if brief else catalog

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
        for field_name in ("persona", "scenario", "objective", "time", "phases"):
            assert field_name in plan, f"<plan> must include '{field_name}'."
        for field_name in ("persona", "scenario", "objective", "time"):
            assert isinstance(plan[field_name], str) and plan[field_name].strip(), f"Plan {field_name} must be a non-empty string."
        start_time = parse_iso_time(plan["time"])
        assert start_time is not None, "<time> must be an ISO 8601 timestamp, e.g. 2026-08-04T09:00:00."
        phases = self._load_phases(chain, plan["phases"])
        objective = str(plan["objective"]).strip()
        assert objective, "<objective> must be one non-empty sentence."
        self._validate_ladder(phases, start_time=start_time)

        narrative = str(plan["scenario"]).strip()
        assert narrative, "<scenario> must be non-empty."
        chain.persona = plan["persona"].strip()
        chain.scenarios.append(Scenario(
            narrative=narrative,
            start_time=start_time,
            objective=objective,
            phases=phases,
        ))
        self._commit_phases(chain, phases)

    def _seed_scope(self, envs: List[str]) -> dict:
        """Render the existing authoring policy as a declarative Seed contract."""
        result = {}
        for env in envs:
            policy = self.tool_manager.authoring_policy(env)
            counter_paths = {
                spec["counter"]
                for spec in policy.get("collections", {}).values()
                if spec.get("counter")
            }
            protected = policy.get("protected", [])
            writable = [
                path for path in policy.get("seed", [])
                if path not in {"/current_time", "/current_date", *counter_paths}
                and not any(
                    path == "/counters" or counter.startswith(path.rstrip("/") + "/")
                    for counter in counter_paths
                )
                and not any(
                    tuple(parts(path)) == tuple(parts(locked))
                    for locked in protected
                )
            ]
            result[env] = {
                "writable_paths": writable,
                "keyed_collections": {
                    path: {"key": spec["key"]}
                    for path, spec in policy.get("collections", {}).items()
                    if path in writable
                },
                "protected_paths": protected,
            }
        return result

    async def seed(self, chain: QueryGenContext) -> None:
        """Generate one declarative opening snapshot, then validate and publish it."""
        scenario = chain.current_scenario
        assert scenario is not None, "seed() requires a planned Scenario."
        defaults = {env: self.tool_manager.default_world(env) for env in chain.envs}
        baseline = LifecycleRuntime(self.tool_manager).advance_clocks(defaults, scenario.start_time)

        scope = self._seed_scope(chain.envs)
        prompt = SEED_AGENT_USER_PROMPT.format(
            scenario=scenario.narrative, persona=chain.persona,
            time=scenario.start_time,
            opening_event=scenario.phases[0].event.description,
            ladder=render_ladder(scenario),
            baseline=json.dumps(baseline, ensure_ascii=False, indent=2),
            scope=json.dumps(scope, ensure_ascii=False, indent=2),
            schema=self.tool_manager.get_config_schema(chain.envs, mode="JSON"),
            public_tools=json.dumps(
                self.tool_manager.filter_tools(chain.envs),
                ensure_ascii=False,
                indent=2,
            ),
        )
        audit_contract = (
            f"# Scenario\n{scenario.narrative}\n\n"
            f"# Persona\n{chain.persona}\n\n"
            f"# Opening Time\n{scenario.start_time}\n\n"
            f"# Opening Event\n{scenario.phases[0].event.description}\n\n"
            f"# Phase Ladder\n{render_ladder(scenario)}"
        )
        candidate_prompt = prompt
        for semantic_attempt in range(2):
            candidate_sub_id = f"{self.seed_agent.name}:{uuid4().hex[:8]}"
            try:
                # Audit passes replace these dynamic instructions, even on rejection.
                chain.world_prompt = SEED_AGENT_PROMPT
                output = await self._run_stage(
                    self.seed_agent,
                    id=chain.id,
                    sub_id=candidate_sub_id,
                    context=chain,
                    build_prompt=lambda: candidate_prompt,
                )
                if "blocked" in output:
                    raise WorldBlocked(str(output["blocked"]).strip() or "no reason given")
                if "seed" not in output:
                    raise ModelOutputValidationError(
                        "Your final output must include <seed></seed> or a specific <blocked> reason"
                    )
                proposal = _seed_proposal(output["seed"])

                author = WorldAuthor(self.tool_manager, baseline, chain.envs, "seed")
                try:
                    receipt = author.materialize_seed(proposal["environments"])
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    raise ModelOutputValidationError(
                        f"Declarative Seed proposal is invalid: {exc}"
                    ) from exc
                await self._verify_authored_world(
                    self.seed_agent,
                    id=chain.id,
                    sub_id=f"{candidate_sub_id}:audit",
                    context=chain,
                    author=author,
                    public_contract=audit_contract,
                    max_steps=self.config.max_interaction_steps,
                    probe_envs=scenario.phases[0].envs,
                )
            except (ModelOutputValidationError, WorldBlocked) as exc:
                if semantic_attempt:
                    if isinstance(exc, WorldBlocked):
                        raise
                    raise ModelOutputError(
                        f"Max output retries reached for {self.seed_agent.name}: {exc}"
                    ) from exc
                self.logger.logger.warning(
                    "⚠️ Seed candidate rejected; correcting once within the same Plan: %s",
                    exc,
                )
                candidate_prompt = (
                    prompt
                    + "\n\n# Rejected candidate audit\n"
                    + str(exc)
                    + "\n\nProduce a new complete Seed projection for the same Plan and timed "
                    "baseline. Repair only this demonstrated opening defect. Do not change the "
                    "persona, Event, phase objectives, or authoring scope. If the defect cannot "
                    "be repaired within that scope, return a specific <blocked> reason. You still "
                    "have no tools: do not inspect, call, or describe tools. Your final response "
                    "must be exactly one <seed> JSON block or one <blocked> text block."
                )
                continue
            finally:
                self.context_manager.clear_prompt_contract(chain.id, candidate_sub_id)
            break
        state = deepcopy(author.state)
        receipt["state_sha256"] = hashlib.sha256(
            json.dumps(
                state,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        scenario.state = state
        scenario.seed_notes = (
            {"world": proposal["summary"].strip()}
            if proposal["summary"].strip() else {}
        )
        scenario.seed_receipt = receipt
        changed = sum(len(paths) for paths in receipt["changed_paths"].values())
        self.logger.logger.info(
            "🌱 Seeded %d environment(s) declaratively with %d changed path(s).",
            len(chain.envs),
            changed,
        )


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
        return [chain for chain in planned if chain.error is None and chain.envs]

    def _survivors(self, chains: List[QueryGenContext], results: list, stage: str) -> List[QueryGenContext]:
        """Keep the chains whose gathered `stage` result is not an exception; record and log the rest."""
        for chain, result in zip(chains, results):
            if isinstance(result, asyncio.CancelledError):
                chain.error = f"{stage} cancelled: {result}"
                raise result
            if isinstance(result, Exception):
                chain.error = (
                    f"{stage} blocked: {result}" if isinstance(result, WorldBlocked)
                    else "".join(traceback.format_exception(result))
                )
                self.logger.logger.warning("⚠️ Chain %s failed at %s: %s", chain.id[:8], stage, result)
        return [chain for chain, result in zip(chains, results) if not isinstance(result, Exception)]

    async def _run_batch(self, context: ScenGenContext, chains: List[QueryGenContext]) -> List[QueryGenContext]:
        """Plan and execute isolated lifecycles; never build systems during production."""
        self._stages = {chain.id: "planning" for chain in chains}
        results = await asyncio.gather(
            *(self._plan_scenario(chain, context=context) for chain in chains),
            return_exceptions=True,
        )
        planned = self._survivors(chains, results, "planning")
        seedable = [chain for chain in planned if chain.error is None and chain.envs]
        self._stages.update({chain.id: "seeding" for chain in seedable})
        seed_results = await asyncio.gather(
            *(self.seed(chain) for chain in seedable), return_exceptions=True,
        )
        ready = self._survivors(seedable, seed_results, "seeding")
        blocked = [(chain, result) for chain, result in zip(seedable, seed_results)
                   if isinstance(result, WorldBlocked)]
        if blocked:
            self._stages.update({chain.id: "re-planning" for chain, _ in blocked})
            replanned = await self._replan(blocked, context=context)
            self._stages.update({chain.id: "seeding" for chain in replanned})
            seed_results = await asyncio.gather(
                *(self.seed(chain) for chain in replanned), return_exceptions=True,
            )
            ready += self._survivors(replanned, seed_results, "seeding")

        self.logger.logger.info("🚀 Handing off %d/%d lifecycle(s) to QueryGen.", len(ready), len(chains))
        self._stages.update({chain.id: "QueryGen" for chain in ready})
        run_results = await asyncio.gather(
            *(self.query_gen.gen(context=chain) for chain in ready), return_exceptions=True,
        )
        self._survivors(ready, run_results, "QueryGen")
        return ready

    def _validate_setup(self) -> None:
        """Check actual consumer compatibility before spending production model calls."""
        config = self.config
        if min(config.num_lifecycles, config.max_retries) < 1:
            raise ValueError("num_lifecycles and max_retries must be >= 1.")
        self._admitted_envs, self._admission_errors = [], {}
        registry = json.loads(config.environment_config_path.read_text(encoding="utf-8"))
        if not isinstance(registry, dict):
            raise ValueError("Environment registry must be a JSON object.")
        envs = list(registry)
        for env in envs:
            try:
                if env not in self.tool_manager.servers:
                    raise ValueError("Not registered; build this system with run_envgen.py first.")
                validate_authoring_compatibility(self.tool_manager, env)
            except Exception as exc:
                # Isolate broken modules, without retrying them as model output.
                self._admission_errors[env] = str(exc)
                self.logger.logger.warning("⚠️ Excluding incompatible environment %s: %s", env, exc)
            else:
                self._admitted_envs.append(env)
        if not self._admitted_envs:
            raise ValueError("No compatible ecosystem environments. Run environment development first.")

    async def _prepare_ecosystem(self, context: ScenGenContext, registry: dict) -> None:
        """Reuse an entire compatible ecosystem, or author one before planning lifecycles."""
        def usable(spec):
            return (len(spec["environments"]) <= self.config.max_lifecycle_envs
                    and set(spec["environments"]) <= set(self._admitted_envs))

        requested = self.config.ecosystem_name
        if requested in registry:
            spec = registry[requested]
            if not usable(spec):
                raise ValueError(
                    f"Ecosystem {requested!r} exceeds max_lifecycle_envs or contains unavailable "
                    "environments. Fix/build its members first; its scope will not be silently reduced."
                )
        elif requested is None and (choices := [s for s in registry.values() if usable(s)]):
            spec = self._rng.choice(choices)
        else:
            spec = await self._generate_ecosystem(context, registry)
            # Persistence failures are infrastructure errors, not model-correctable retries.
            register_ecosystem(self.config.ecosystem_config_path, spec)
            self.ecosystem, self._ecosystem_source = spec, "generated"
            return
        self.ecosystem, self._ecosystem_source = spec, "reused"

    @retry("ecosystem_agent")
    async def _generate_ecosystem(self, context: ScenGenContext, registry: dict) -> dict:
        agent = self.ecosystem_agent

        def build_prompt():
            return ECOSYSTEM_AGENT_USER_PROMPT.format(
                previous=json.dumps(registry, ensure_ascii=False, indent=2),
                requested_name=self.config.ecosystem_name or "Choose a new unique name.",
                max_envs=self.config.max_lifecycle_envs,
                sketches=load_sketches_from_config(
                    self.config.environment_config_path, self.config.sketch_folder,
                    self._seeded_rows(self._admitted_envs), env_names=self._admitted_envs,
                ),
            )

        output = await self._run_stage(
            agent, id=context.id, sub_id=agent.name, context=context,
            tags=("ecosystem",), build_prompt=build_prompt,
        )
        try:
            spec = validate_ecosystem(output["ecosystem"])
        except ValueError as exc:
            raise ModelOutputValidationError(str(exc)) from exc
        assert spec["name"] not in registry, "Choose a unique ecosystem name; existing entries are immutable here."
        assert not self.config.ecosystem_name or spec["name"] == self.config.ecosystem_name, (
            f"Use the requested ecosystem name exactly: {self.config.ecosystem_name}"
        )
        assert len(spec["environments"]) <= self.config.max_lifecycle_envs, "Ecosystem exceeds max_lifecycle_envs."
        unknown = sorted(set(spec["environments"]) - set(self._admitted_envs))
        assert not unknown, f"Choose only supplied compatible environments; unavailable: {unknown}."
        return spec

    def _write_batch_summary(self, context: ScenGenContext, chains: List[QueryGenContext],
                             batch_error: str | None = None) -> None:
        """Durable accounting includes failures before Seed or QueryGen can log anything."""
        rows = []
        for chain in chains:
            tasks = [turn.best_task for turn in chain.turns if turn.best_task is not None]
            valid = [task for task in tasks if task.validity_status == "valid"]
            rows.append({
                "id": chain.id,
                "stage": self._stages.get(chain.id, "pending"),
                "outcome": chain.outcome or ("failed" if chain.error else "incomplete"),
                "error": chain.error,
                "persona": chain.persona,
                "planning_envs": chain.planning_envs,
                "envs": chain.envs,
                "phases_done": sum(phase.status == "done" for phase in chain.phases),
                "phases_planned": len(chain.phases),
                "valid_tasks": len(valid),
                "qualified_graders": sum(task.grade_trustworthy is True for task in valid),
                "artifacts": sorted(str(path) for folder in (
                    self.config.log_folder, self.query_gen.config.log_folder,
                    self.query_gen.grade_gen.config.log_folder,
                    self.query_gen.config.save_folder,
                ) for path in Path(folder).glob(f"*_id{chain.id[:8]}.json")),
            })
        self.last_batch_summary = {
            "id": context.id, "error": batch_error,
            "environment_config_path": str(self.config.environment_config_path),
            "ecosystem_config_path": str(self.config.ecosystem_config_path),
            "ecosystem": getattr(self, "ecosystem", {}),
            "ecosystem_source": getattr(self, "_ecosystem_source", None),
            "admission_errors": getattr(self, "_admission_errors", {}),
            "chains": rows,
            "lifecycles_attempted": len(rows),
            "lifecycles_completed": sum(row["outcome"] == "succeeded" for row in rows),
            "valid_tasks": sum(row["valid_tasks"] for row in rows),
            "qualified_graders": sum(row["qualified_graders"] for row in rows),
        }
        path = self.config.log_folder / f"batch_{context.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.last_batch_summary, ensure_ascii=False, indent=2), encoding="utf-8")
        self.logger.logger.info("📊 Batch summary: %s | valid tasks %d | qualified graders %d",
                                path, self.last_batch_summary["valid_tasks"],
                                self.last_batch_summary["qualified_graders"])

    async def gen(self, **overrides) -> List[QueryGenContext]:
        if ("environment_config_path" in overrides
                and Path(overrides["environment_config_path"]) != self.config.environment_config_path):
            raise ValueError("Construct a new ScenGen to change its loaded environment registry.")
        self._replace_config(**overrides)
        if "seed" in overrides:
            self._rng = random.Random(self.config.seed)
        context = ScenGenContext(config=self.config, id=uuid4().hex)
        active: List[QueryGenContext] = []
        batch_error = None
        self._stages = {}
        self.ecosystem = {}
        self._ecosystem_source = None
        self._admission_errors = {}
        try:
            # Read the registry before any model work; malformed files are not regeneration requests.
            registry = load_ecosystems(self.config.ecosystem_config_path)
            self._validate_setup()
            await self._prepare_ecosystem(context, registry)
            active = [
                QueryGenContext(config=self.query_gen.config, id=uuid4().hex,
                                planning_envs=list(self.ecosystem["environments"]))
                for _ in range(self.config.num_lifecycles)
            ]
            self.logger.logger.info("🗺️ Plan %d isolated lifecycle(s).", len(active))
            await self._run_batch(context, active)
        except BaseException as exc:
            batch_error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            # Preserve committed prefixes even if orchestration was interrupted.
            for chain in active:
                if chain.turns and chain.status != "finalized":
                    try:
                        await self.query_gen.gen(context=chain, finalize=True)
                    except Exception as exc:
                        finalization_error = f"finalization: {type(exc).__name__}: {exc}"
                        chain.error = (
                            f"{chain.error}\n{finalization_error}"
                            if chain.error else finalization_error
                        )
                        self.logger.logger.exception("⚠️ Finalize failed for chain %s.", chain.id[:8])
            try:
                await self.dump_pending_logs()
                await self.query_gen.dump_pending_logs()
                await self.query_gen.grade_gen.dump_pending_logs()
            finally:
                summary_error = None
                try:
                    self._write_batch_summary(context, active, batch_error)
                except Exception as exc:
                    summary_error = exc
                    self.logger.logger.exception("Failed to write batch summary.")
                finally:
                    self.context_manager.close_session(context.id)
                    for chain in active:
                        self.context_manager.close_session(chain.id)
                if summary_error is not None and batch_error is None:
                    raise summary_error
        return active
