import json
import hashlib
import logging
import random
import re
import traceback
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from dotenv import load_dotenv

from agents import Agent, RunContextWrapper, function_tool, set_tracing_disabled

from src.data.task_bundle import RUN, save_environment_snapshots, save_plan, save_status
from src.utils.hashing import sha256_json
from src.utils.run_metadata import merge_run_metadata
from src.gen import Gen, GenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.task_contract import (
    OPENING_REQUEST_STYLES, REQUEST_STYLES, SITUATION_ARCHETYPES, TASK_FAMILIES,
)
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.instructions import get_world_agent_instructions
from src.gen.query_gen.query import (
    Event,
    Phase,
    Scenario,
    validate_event_plan,
)
from src.gen.eco_gen import EcoGen
from src.gen.eco_gen.registry import (
    load_ecosystems, read_prior_storylines, read_quality_coverage, render_ecosystem,
)
from src.gen.scen_gen.prompts import (
    PLAN_AGENT_PROMPT, PLAN_AGENT_USER_PROMPT, PLAN_PHASE_RULE_MULTI, PLAN_PHASE_RULE_SINGLE,
    PLAN_PHASE_SCHEMA_SCOPED, PLAN_PHASE_SCHEMA_SINGLE, PLAN_SCOPE_GUIDELINE_SCOPED,
    SEED_AGENT_PROMPT, SEED_AGENT_USER_PROMPT,
)
from src.gen.scen_gen.quality import (
    TARGET_POOLS, capability_report, check_semantics_focus, public_tool_contracts,
    render_capabilities, validate_capability_overrides,
)
from src.gen.scen_gen.witness import validate_problem_witness
from src.tools.tool_manager import ToolManager
from src.tools.world_author import (
    apply_edits,
    matches,
    parts,
    materialize_seed_states,
    resolve_pointer,
    validate_authoring_compatibility,
)
from src.utils.decorator import ContextOverflowError, ModelOutputValidationError, retry
from src.utils.agent_tools import search, extract, web_tools
from src.utils.parser import json_error_context, loads_lenient, parse_iso_time, utc_time
from src.utils.sketch import load_sketches_from_config

load_dotenv()
set_tracing_disabled(True)
logger = logging.getLogger(__name__)

# A later phase may not lean on the user's earlier work, which is unknown when the plan is written
# Planner meta only; "a previously filed claim" can be a counterparty's record, so the prompt rule covers that
_PRIOR_WORK = re.compile(r"\b(?:(?:earlier|previous|prior|first)[ -](?:phase|turn)s?|earlier work(?! order))(?![-\w])", re.IGNORECASE)
_TIME_FIELDS = ("_at", "_by", "_date", "_time", "timestamp", "_ts")
_FIX_HINT = " Reply with only a <fix> (see Corrections)."


@function_tool
async def hash_seed_json(json_text: str, ensure_ascii: bool) -> str:
    """Compute SHA-256 of JSON using sorted keys, compact separators and UTF-8.

    Supply the exact content projection named by the environment's invariant and
    its ensure_ascii setting. This only computes a digest; it never edits state.
    """
    canonical = json.dumps(json.loads(json_text), sort_keys=True, separators=(",", ":"),
                           ensure_ascii=ensure_ascii, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@function_tool
async def hash_seed_text(text: str) -> dict:
    """Hash exact UTF-8 text, without JSON quoting, trimming or normalization.

    For a normalized-email digest, pass the normalized email specified by the
    environment invariant. The receipt records exact input bytes' provenance;
    it does not authenticate a source or edit the seed.
    """
    encoded = text.encode("utf-8")
    return {"text": text, "encoding": "utf-8", "byte_size": len(encoded),
            "sha256": hashlib.sha256(encoded).hexdigest()}


def _seed_proposal(value) -> dict:
    """Select the final Seed tag and parse its strict JSON object."""
    if isinstance(value, list) and value:
        value = value[-1]
    if isinstance(value, str):
        try:
            value = loads_lenient(value)
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"<seed> must contain valid JSON: {exc.msg} at {json_error_context(value, exc)}. "
                "Reply with only the complete corrected <seed>; a <fix> can only edit a <seed> that parsed."
            ) from exc
    if not isinstance(value, dict):
        raise ModelOutputValidationError("<seed> must contain one JSON object")
    return value


def _fix_edits(value) -> list:
    """The final <fix> tag as a JSON list of pointer edits."""
    if isinstance(value, list) and value and isinstance(value[-1], list):
        value = value[-1]
    if isinstance(value, str):
        try:
            value = loads_lenient(value)
        except json.JSONDecodeError as exc:
            body = value.strip()
            try: # Edit objects listed without the opening bracket, or without both
                value = loads_lenient(f"[{body.removesuffix(']') if body.startswith('{') else body}]")
            except json.JSONDecodeError:
                raise ValueError(f"<fix> must contain valid JSON: {exc.msg} at {json_error_context(value, exc)}") from exc
    return [value] if isinstance(value, dict) else value


def _epoch(time: str):
    """Unix epoch seconds of an ISO timestamp (naive counts as UTC)."""
    stamp = utc_time(time)
    return int(datetime.fromisoformat(stamp[:-1]).replace(tzinfo=timezone.utc).timestamp()) if stamp else "unknown"


def _manifest_items(value) -> list[dict]:
    """Parse the <manifest> tag; what the host cannot read is dropped, as the manifest only informs Design."""
    # A repeated tag parses into a list whose last item is the final manifest
    if isinstance(value, list) and value and isinstance(value[-1], list):
        value = value[-1]
    if isinstance(value, str):
        try:
            value = loads_lenient(value)
        except json.JSONDecodeError:
            return []
    items = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("claim"), str) or not item["claim"].strip():
            continue
        lists = {key: [p for p in item[key] if isinstance(p, str)] for key in ("paths", "absent") if isinstance(item.get(key), list)}
        if any(lists.values()):
            items.append({"claim": item["claim"].strip(), **{key: v for key, v in lists.items() if v}})
    return items


def _nearest(state: dict, pointer) -> tuple[str, object]:
    """The deepest ancestor of a pointer that resolves, and its value."""
    parts = str(pointer).split("/")
    for depth in range(len(parts) - 1, 0, -1):
        parent = "/".join(parts[:depth])
        try:
            return parent, resolve_pointer(state, parent)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return "", None


def _show(value, field: str, limit: int = 80) -> str:
    """A resolved value for Design, with a UTC date beside epoch seconds in a time-named field."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    if type(value) is int and 10**9 <= value < 4 * 10**9 and field.endswith(_TIME_FIELDS):
        text += f" ({datetime.fromtimestamp(value, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')})"
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _seed_manifest(value, state: dict) -> tuple[list[dict], list[dict]]:
    """Resolve cited paths, not claim semantics/public authority; retain failed citations separately."""
    manifest, dropped = [], []
    for item in _manifest_items(value):
        facts, problems = [], []
        for pointer in item.get("paths", []):
            try:
                facts.append(f"{pointer} = {_show(resolve_pointer(state, pointer), pointer.rsplit("/", 1)[-1])}")
            except (KeyError, IndexError, TypeError, ValueError):
                problems.append(f"{pointer} does not resolve")
        for pointer in item.get("absent", []):
            try:
                found = resolve_pointer(state, pointer)
            except (KeyError, IndexError, TypeError, ValueError):
                # An invalid/ambiguous pointer is not evidence that its record is absent.
                parent, container = _nearest(state, pointer)
                missing = False
                if pointer.startswith("/") and parent.count("/") >= 2:
                    token = parts(pointer)[len(parts(parent))]
                    if isinstance(container, dict):
                        missing = token not in container
                    elif isinstance(container, list):
                        missing = not any(
                            isinstance(row, dict) and any(
                                (key == "id" or key.endswith("_id")) and str(value) == token
                                for key, value in row.items()
                            ) for row in container
                        )
                        try:
                            index = int(token)
                        except ValueError:
                            pass  # A missing nonnumeric row identity is a legitimate absence.
                        else:
                            missing = missing and index >= len(container)
                if missing:
                    facts.append(f"{pointer} = absent")
                else:
                    problems.append(f"{pointer} is invalid, ambiguous, or sits in no existing collection")
                continue
            if found in (None, "", [], {}):
                facts.append(f"{pointer} = {_show(found, pointer.rsplit('/', 1)[-1])}")
            else:
                problems.append(f"{pointer} exists")
        if problems:
            logger.warning("Manifest claim dropped (%s): %s", "; ".join(problems[:3]), item["claim"])
            dropped.append({"claim": item["claim"], "problems": problems})
            continue
        manifest.append({**item, "resolved": facts})
    return manifest, dropped


@dataclass
class ScenGenConfig(GenConfig):
    agent_names = ("plan", "seed")

    # Pipeline configuration
    seed: Optional[int] = None
    max_lifecycle_envs: int = 8 # Distinct-env cap across one lifecycle ladder
    max_ecosystem_envs: int = 16
    max_phases: int = 4
    enable_capability_sampling: bool = False # Explicit canary/rollback; Hard always filters unknowns
    capability_overrides: dict = field(default_factory=dict) # Operator-reviewed, source-hash-pinned
    enable_problem_witness: bool = False
    max_problem_reseeds: int = 0 # Fresh opening only, never a historical world

    # File management
    sketch_folder: str = "envs/sketches"
    ecosystem_config_path: str = "configs/ecosystem_config.json"
    ecosystem_name: Optional[str] = None # Reuse this name; EcoGen owns creation

    def __post_init__(self):
        super().__post_init__()
        for name in ("enable_capability_sampling", "enable_problem_witness"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be a boolean")
        if type(self.max_problem_reseeds) is not int or not 0 <= self.max_problem_reseeds <= 1:
            raise ValueError("max_problem_reseeds must be 0 or 1")
        if self.max_problem_reseeds and not self.enable_problem_witness:
            raise ValueError("max_problem_reseeds requires enable_problem_witness")
        validate_capability_overrides(self.capability_overrides)
        if not 1 <= self.max_phases <= 4:
            raise ValueError(
                "max_phases must satisfy 1 <= max_phases <= 4."
            )
        if self.max_lifecycle_envs < 1:
            raise ValueError("max_lifecycle_envs must be >= 1.")
        if type(self.max_ecosystem_envs) is not int or self.max_ecosystem_envs < 1:
            raise ValueError("max_ecosystem_envs must be a positive integer.")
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


def get_plan_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Plan only within supplied ecosystem capabilities."""
    config = context.context.config
    single = config.max_phases == 1 # A two-phase example made single-phase plans retry
    example_envs = ["EnvName", "AnotherEnv"][:config.max_lifecycle_envs]
    phase_schema = (PLAN_PHASE_SCHEMA_SINGLE if single else PLAN_PHASE_SCHEMA_SCOPED).format(
        opening_envs=json.dumps(example_envs[:1]),
        later_envs=json.dumps(example_envs),
    )
    return PLAN_AGENT_PROMPT.format(
        max_envs=config.max_lifecycle_envs,
        max_phases=config.max_phases,
        phase_rule=PLAN_PHASE_RULE_SINGLE if single else PLAN_PHASE_RULE_MULTI,
        scope_guideline=PLAN_SCOPE_GUIDELINE_SCOPED,
        phase_schema=phase_schema,
        task_families=json.dumps(TASK_FAMILIES, ensure_ascii=False),
        request_styles=json.dumps(REQUEST_STYLES, ensure_ascii=False),
        situation_archetypes=json.dumps(SITUATION_ARCHETYPES, ensure_ascii=False),
    )


def _status_stage(stage: str) -> str:
    return {"planning": "plan", "seeding": "seed"}.get(stage, "query")


class ScenGen(Gen):
    def __init__(
        self,
        config: ScenGenConfig,
        query_gen_config: QueryGenConfig,
        grade_gen_config: GradeGenConfig,
        *,
        batch_folder: Path,
    ):
        self.batch_folder = Path(batch_folder)
        selected_servers = None
        if config.ecosystem_name and config.ecosystem_config_path.exists():
            try:
                spec = load_ecosystems(config.ecosystem_config_path).get(config.ecosystem_name)
                if isinstance(spec, dict) and isinstance(spec.get("environments"), dict):
                    selected_servers = set(spec["environments"])
            except Exception:
                selected_servers = None
        self.tool_manager = ToolManager(str(config.environment_config_path), server_names=selected_servers)
        self._loaded_server_scope = selected_servers
        self.query_gen = QueryGen(query_gen_config, grade_gen_config, tool_manager=self.tool_manager)
        self.query_gen.seed_environments = self._seed_environment_states
        super().__init__(config)
        self.logger.task_logs = self.query_gen.logger.task_logs
        self._rng = random.Random(self.config.seed)
        self.ecosystem = {}
        self.last_batch_summary = {}
        self._stage = "planning"
        self._seed_drafts = {} # sub_id -> last parsed <seed>/<manifest> that a <fix> edits
        self._target_env = None

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.model_alias("plan"))
        self.seed_model = self._load_model(self.config.model_alias("seed"))

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=self.agent_model_settings("plan"),
            instructions=get_plan_agent_instructions,
            tools=web_tools(search, extract, disabled=self.config.disable_web_tools),
        )
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
            model_settings=self.agent_model_settings("seed"),
            instructions=get_world_agent_instructions,
            tools=[hash_seed_json, hash_seed_text],
        )


    def _load_phases(self, chain: QueryGenContext, raw_items: list) -> List[Phase]:
        """Parse a ladder served entirely by its preselected ecosystem scope."""
        assert isinstance(raw_items, list), "Plan phases must be a JSON array."
        phases = []
        for index, item in enumerate(raw_items):
            assert isinstance(item, dict), "Every phase must be a JSON object."
            required = {"at", "event", "situation", "envs"}
            assert required <= set(item) <= required | {"public_input"}, (
                "Every phase needs at, event, situation, envs, and optionally public_input."
            )
            assert isinstance(item["at"], str) and item["at"].strip(), (
                "Phase at must be a non-empty ISO timestamp."
            )
            for name in ("event", "situation"):
                assert isinstance(item[name], str) and item[name].strip(), (
                    f"Phase {name} must be a non-empty string."
                )
            public_input = item.get("public_input", "")
            assert isinstance(public_input, str) and (not public_input or public_input.strip()), (
                "Phase public_input must be empty or the complete non-blank incoming user text."
            )
            envs = item.get("envs", [])
            assert isinstance(envs, list) and all(isinstance(env, str) and env.strip() for env in envs), "Phase envs must be an array of environment names."
            assert len(envs) == len(set(envs)), "Phase envs must not contain duplicates."
            phases.append(Phase(
                id=f"phase_{index + 1}",
                event=Event(
                    description=item["event"].strip(),
                    # Env clocks parse UTC `Z`; an offset written verbatim breaks their date parsers
                    scheduled_at=utc_time(item["at"]) or item["at"].strip(),
                    situation=item["situation"].strip(),
                    public_input=public_input,
                ),
                envs=list(envs),
            ))
        assert phases, "<phases> must contain at least one phase."
        known_envs = set(self.tool_manager.servers)
        for item in phases:
            assert item.envs, (
                f"Phase '{item.id}' must carry a non-empty 'envs' list; "
                "develop missing capabilities separately with EnvGen."
            )
            missing = sorted(set(item.envs) - known_envs)
            assert not missing, f"Phase '{item.id}' names non-existent environment(s) {missing}; only pick names from the given environment descriptions."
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
            if index:
                previous = set(phases[index - 1].envs)
                current = set(item.envs)
                assert previous <= current, (
                    f"Phase '{item.id}' removes environments "
                    f"{sorted(previous - current)}; phase envs must grow monotonically."
                )
                added = current - previous
                assert len(added) <= 1, (
                    f"Phase '{item.id}' introduces {len(added)} environments {sorted(added)}; "
                    "a later phase may introduce at most one new environment, or reuse the existing set."
                )
        for item in phases[1:]:
            claim = _PRIOR_WORK.search(f"{item.event.description} {item.event.situation}")
            assert not claim, (
                f"Phase '{item.id}' leans on the user's earlier work ('{claim.group(0)}'). The earlier "
                "turn's outcome is unknown when you plan: state only what this phase's new event changes."
            )
        union = {env for item in phases for env in item.envs}
        assert len(union) <= self.config.max_lifecycle_envs, (
            f"The ladder uses {len(union)} distinct environments; at most {self.config.max_lifecycle_envs}."
        )
        try:
            validate_event_plan(phases, start_time)
        except ValueError as exc:
            raise AssertionError(str(exc)) from exc

    def _planning_notes(self, env_names: Optional[List[str]]) -> dict:
        """Describe WorldAuthor replacement and explicitly declared keyed-upsert capabilities."""
        notes = {}
        for env in env_names or self.tool_manager.servers:
            policy = self.tool_manager.authoring_policy(env)
            paths = [path for path in policy.get("advance", [])
                     if str(path).strip("/") not in ("", "current_time", "current_date")]
            collections = policy.get("collections") or {}
            scopes = []
            for path in paths:
                if path in collections:
                    scopes.append(f"{path}: keyed upsert of complete new or existing records")
                elif "*" in parts(path):
                    scopes.append(f"{path}: replace existing matching paths/subtrees only")
                else:
                    scopes.append(f"{path}: replace existing non-collection paths/subtrees; no keyed upsert here")
            for path in collections:
                if path not in paths and any(matches(tuple(parts(path)), prefix) for prefix in paths):
                    scopes.append(f"{path}: declared keyed upsert of complete new or existing records")
            notes[env] = (
                "When this environment is new, Seed constructs its complete state. Later external events may use: "
                + ("; ".join(scopes) if scopes else "nothing except runtime clock effects")
                + ". Replace requires an existing target; a broad object replacement may change its permitted "
                  "contents but is not an undeclared keyed upsert. Every edit remains subject to protected "
                  f"paths {policy.get('protected') or []}, schema and domain invariants. "
                  "Do not assume an earlier task created records or reached a status. A producer correction "
                  "does not authorize rewriting an immutable receiver snapshot. Use a permitted producer "
                  "version and public import, or a complete legitimate external wire supplied publicly to "
                  "the user's task. If neither route supplies the required facts, redesign or block the "
                  "phase; private news or a planned document is not a substitute for missing evidence."
            )
        return notes

    def _planning_catalog(self, chain: QueryGenContext) -> str:
        env_names = chain.planning_envs or None
        catalog = load_sketches_from_config(
            self.config.environment_config_path,
            self.config.sketch_folder,
            self._planning_notes(env_names),
            env_names=env_names,
        )
        brief = render_ecosystem(getattr(self, "ecosystem", {}))
        return f"{brief}\n\n{catalog}" if brief else catalog

    def _tool_capabilities(self, env_names: Optional[List[str]]) -> str:
        """Inputs, return contracts and conservative effects; never infer semantics from names."""
        if not env_names:
            return "See the environment capability above; unreviewed capabilities remain unknown."
        return render_capabilities(public_tool_contracts(self.tool_manager, env_names))

    def _target_pool(self) -> str:
        config = getattr(getattr(self, "query_gen", None), "config", None)
        value = getattr(config, "target_pool", "standard_rl")
        return value if value in TARGET_POOLS else "standard_rl"

    def _reserve_quality_target(self, chain: QueryGenContext) -> dict:
        """Reserve before the next await: the runner's lifecycles see each other's plans.

        Opening presentations exclude `follow_up` (no prior conversation exists on phase 0);
        a distinct `followup_presentation` and `archetype` rotate across batches.
        Planned-count damping prevents 0%-yield families from starving achievable families.
        """
        path = self.batch_folder / "plan.json"

        def valid(target):
            return (isinstance(target, dict)
                    and {"family", "presentation"} <= set(target)
                    <= {"family", "presentation", "followup_presentation", "archetype", "target_pool",
                        "capability_sampling", "eligible", "excluded", "unknown", "capability_evidence",
                        "capability_scope", "fallback_reason", "check_semantics_focus", "coverage_source"}
                    and isinstance(target.get("family"), str) and target["family"] in TASK_FAMILIES
                    and isinstance(target.get("presentation"), str) and target["presentation"] in REQUEST_STYLES
                    and ("followup_presentation" not in target
                         or (isinstance(target["followup_presentation"], str)
                             and target["followup_presentation"] in REQUEST_STYLES))
                    and ("archetype" not in target
                         or (isinstance(target["archetype"], str)
                             and target["archetype"] in SITUATION_ARCHETYPES)))

        target = chain.plan.get("quality_target")
        if valid(target):
            if not path.exists():
                save_plan(self.batch_folder, chain.plan)
            return target
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                raise ValueError(f"{path} must contain a JSON object.")
            if not chain.plan:
                chain.plan = saved
            target = saved.get("quality_target")
            if valid(target):
                chain.plan["quality_target"] = dict(target)
                return chain.plan["quality_target"]
        coverage = read_quality_coverage(self.batch_folder.parent, exclude=self.batch_folder)
        effective = coverage["actual"] + coverage["pending"]
        families, presentations = Counter(), Counter()
        planned_families, planned_presentations = Counter(), Counter()
        for (family, presentation), count in effective.items():
            families[family] += count
            presentations[presentation] += count
        for (family, presentation), count in coverage["planned"].items():
            planned_families[family] += count
            planned_presentations[presentation] += count
        # Count recent archetypes and followup presentations from sibling plan.json files so openings and phase 2+ voices rotate.
        archetype_counts = Counter()
        followup_planned = Counter()
        for plan_path in sorted(self.batch_folder.parent.glob("*/plan.json")):
            if plan_path.parent == self.batch_folder:
                continue
            try:
                other_qt = json.loads(plan_path.read_text(encoding="utf-8")).get("quality_target") or {}
            except (OSError, ValueError, AttributeError):
                continue
            arch = other_qt.get("archetype")
            if isinstance(arch, str) and arch in SITUATION_ARCHETYPES:
                archetype_counts[arch] += 1
            fup = other_qt.get("followup_presentation")
            if isinstance(fup, str) and fup in REQUEST_STYLES:
                followup_planned[fup] += 1
        rng = random.Random(f"{self.config.seed}:{self.batch_folder.name}")
        target_pool = self._target_pool()
        sampling = getattr(self.config, "enable_capability_sampling", False) or target_pool == "hard_teacher"
        capabilities = capability_report(
            getattr(self, "tool_manager", None), list(getattr(chain, "planning_envs", None) or []),
            getattr(self.config, "capability_overrides", None),
        )
        eligible = list(capabilities["eligible"]) if sampling else list(TASK_FAMILIES)
        fallback_reason = ""
        if target_pool == "hard_teacher":
            eligible = [name for name in eligible if name != "routine_execution"]
        if not eligible:
            # A routine hint is a safe downgrade, NOT proof that any task is executable.
            eligible = ["routine_execution"]
            fallback_reason = "no_supported_hard_family" if target_pool == "hard_teacher" else "no_supported_family"
        cells = [(family, presentation) for family in eligible for presentation in OPENING_REQUEST_STYLES]
        rng.shuffle(cells)
        family, presentation = min(cells, key=lambda cell: (
            families[cell[0]] + planned_families[cell[0]],
            presentations[cell[1]] + planned_presentations[cell[1]] // 2,
            effective[cell],
            coverage["planned"][cell],
        ))
        archetypes = list(SITUATION_ARCHETYPES)
        rng.shuffle(archetypes)
        archetype = min(archetypes, key=lambda name: archetype_counts[name])
        followup_choices = [style for style in REQUEST_STYLES if style != presentation]
        rng.shuffle(followup_choices)
        followup_presentation = min(followup_choices, key=lambda style: (
            presentations[style] + followup_planned[style],
            followup_planned[style],
        ))
        chain.plan["quality_target"] = {
            "family": family,
            "presentation": presentation,
            "followup_presentation": followup_presentation,
            "archetype": archetype,
            "target_pool": target_pool,
            "capability_sampling": sampling,
            "capability_scope": capabilities["scope"],
            "eligible": capabilities["eligible"],
            "excluded": capabilities["excluded"],
            "unknown": capabilities["unknown"],
            "capability_evidence": capabilities["families"],
            "fallback_reason": fallback_reason,
            "check_semantics_focus": check_semantics_focus(
                family, coverage.get("check_semantics", Counter()), rng,
            ),
            "coverage_source": "review_reported_not_independent_proof",
        }
        save_plan(self.batch_folder, chain.plan)
        return chain.plan["quality_target"]

    @retry("plan_agent")
    async def _plan_scenario(self, chain: QueryGenContext, *, context: ScenGenContext) -> None:
        """Plan the persona, background, and cumulative phase events."""
        agent = self.plan_agent
        quality_target = self._reserve_quality_target(chain)

        def build_prompt() -> str:
            prompt = PLAN_AGENT_USER_PROMPT.format(
                persona=chain.persona,
                sketches=self._planning_catalog(chain),
                capabilities=self._tool_capabilities(chain.planning_envs),
                quality_target=json.dumps(quality_target, ensure_ascii=False),
            )
            target = self._target_env
            if target:
                prompt += (
                    f"\n\nThis lifecycle is scheduled to use {target}. Choose a plausible "
                    "persona with the operator responsibilities for this environment, and "
                    "include it in the first phase's core work. Add complementary supplied systems "
                    "only for necessary information handoffs or coordinated actions; a coherent "
                    "single-environment lifecycle is welcome."
                )
            if prior := read_prior_storylines(self.batch_folder.parent, target or "", self.batch_folder,
                                             include_recent=True, related_envs=chain.planning_envs):
                prompt += (
                    "\n\nRecent planned situations and selected-task examples, including other ecosystems "
                    "and preferring related capabilities (requested hints, Review actuals and grader "
                    "qualification are distinct; none proves independent quality). Seek supported gaps "
                    "in goals and residual decisions, not merely different names or employers, family "
                    "labels or formats. Do not force an unsupported family:\n"
                    + "\n".join(f"- {line}" for line in prior)
                )
            return prompt

        output_json = await self._run_stage(
            agent, id=chain.id, sub_id=agent.name, context=context,
            tags=("plan",), build_prompt=build_prompt,
        )
        plan = output_json["plan"]
        assert isinstance(plan, dict), "<plan> must contain one JSON object."
        assert set(plan) == {"persona", "scenario", "phases"}, (
            "<plan> must contain exactly persona, scenario, and phases."
        )
        for field_name in ("persona", "scenario"):
            assert isinstance(plan[field_name], str) and plan[field_name].strip(), f"Plan {field_name} must be a non-empty string."
        phases = self._load_phases(chain, plan["phases"])
        target = self._target_env
        assert not target or target in phases[0].envs, f"The first phase must use scheduled environment {target}"
        start_time = parse_iso_time(phases[0].event.scheduled_at)
        assert start_time is not None, (
            "The first phase at must be an ISO 8601 timestamp, "
            "e.g. 2026-08-04T09:00:00."
        )
        self._validate_ladder(phases, start_time=start_time)

        chain.plan = deepcopy(plan)
        chain.plan["quality_target"] = dict(quality_target)
        chain.persona = plan["persona"].strip()
        chain.scenarios.append(Scenario(
            narrative=plan["scenario"].strip(),
            start_time=start_time,
            phases=phases,
        ))
        chain.envs = list(phases[-1].envs)
        save_plan(self.query_gen.task_folder(chain), chain.plan)

    @retry("seed_agent")
    async def _seed_environment_states(
        self,
        chain: QueryGenContext,
        envs: List[str],
        phase: Phase,
        effective_at: str,
        existing_state: Optional[dict] = None,
        *,
        sub_id: str,
        problem_feedback: str = "",
    ) -> tuple[dict, dict]:
        """Initialize entering worlds with the workflow's source ownership, not existing receiver edits."""
        scenario = chain.current_scenario
        assert scenario is not None, "Seed requires a planned Scenario."
        assert envs, "Seed requires at least one new environment."
        chain.world_prompt = SEED_AGENT_PROMPT
        drafts = self._seed_drafts
        ecosystem = {key: value for key, value in getattr(self, "ecosystem", {}).items()
                     if key in ("name", "description", "facts", "environments", "workflow")}
        try:
            output = await self._run_stage(
                self.seed_agent, id=chain.id, sub_id=sub_id, context=chain,
                build_prompt=lambda: SEED_AGENT_USER_PROMPT.format(
                    scenario=scenario.narrative, persona=chain.persona,
                    ecosystem=json.dumps(ecosystem, ensure_ascii=False, indent=2) if ecosystem else "None",
                    ladder=json.dumps([{
                        "id": item.id, "at": item.event.scheduled_at, "event": item.event.description,
                        "situation": item.event.situation, "envs": item.envs, "status": item.status,
                    } for item in scenario.phases], ensure_ascii=False, indent=2),
                    time=effective_at, epoch=_epoch(effective_at),
                    opening_event=phase.event.description,
                    situation=phase.event.situation,
                    public_input=phase.event.public_input or "None: this is a persisted world event.",
                    envs=json.dumps(envs, ensure_ascii=False),
                    existing_state=json.dumps(existing_state or {}, ensure_ascii=False, indent=2),
                    invariants=self.tool_manager.seed_context(envs) or "None",
                    schema=self.tool_manager.get_config_schema(envs),
                    public_tools=json.dumps(self.tool_manager.filter_tools(envs), ensure_ascii=False, indent=2),
                    quality_target=json.dumps(chain.plan.get("quality_target", {}), ensure_ascii=False),
                    problem_witness=(
                        "Include optional problem_witness facts for the materialized complication using the manifest extension below. "
                        "The host only verifies cited values and supported isolated public readback, not semantic truth or difficulty."
                        if getattr(self.config, "enable_problem_witness", False) else
                        "Problem witness is disabled for this run; the ordinary manifest format is unchanged."
                    ),
                    problem_feedback=problem_feedback or "None: first materialization attempt.",
                ),
            )
        except ContextOverflowError:
            drafts.pop(sub_id, None) # The restarted session never saw the draft
            raise
        draft = drafts.get(sub_id)
        if "seed" in output:
            proposal = _seed_proposal(output["seed"])
        elif "fix" in output:
            if not draft:
                raise ModelOutputValidationError(
                    "No <seed> of yours has parsed yet, so a <fix> has nothing to edit. "
                    "Reply with only the complete corrected <seed>."
                )
            try:
                proposal = apply_edits(draft["seed"], _fix_edits(output["fix"]))
            except ValueError as exc:
                raise ModelOutputValidationError(
                    f"Your <fix> could not be applied: {exc}. Check each path against your last <seed>. "
                    "Reply with only a corrected <fix> or a complete <seed>."
                ) from exc
        else:
            raise ModelOutputValidationError("Your final output must include exactly one <seed></seed> block")
        manifest = output["manifest"] if "manifest" in output else (draft or {}).get("manifest")
        drafts[sub_id] = {"seed": proposal, "manifest": manifest}
        try:
            state, receipt = materialize_seed_states(self.tool_manager, proposal, envs, effective_at)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise ModelOutputValidationError(f"Complete Seed state is invalid: {exc}." + _FIX_HINT) from exc
        # A later situation may rest on existing environments, which Advance edits after Seed
        opening = {**(existing_state or {}), **state}
        receipt["manifest"], receipt["manifest_dropped"] = _seed_manifest(manifest, opening)
        if getattr(self.config, "enable_problem_witness", False):
            receipt["problem_witness"] = validate_problem_witness(
                self.tool_manager, manifest, opening, list(opening), public_input=phase.event.public_input or "",
            )
        drafts.pop(sub_id, None)
        return state, receipt

    async def seed(self, chain: QueryGenContext) -> None:
        """Generate complete opening states for the first phase."""
        scenario = chain.current_scenario
        assert scenario is not None, "seed() requires a planned Scenario."
        if scenario.state or scenario.turns or chain.current_turn is not None or scenario.seed_receipt:
            raise ValueError("Seed may initialize only a new, unfrozen opening; historical worlds cannot be reseeded")
        envs = list(scenario.phases[0].envs)
        witness_enabled = getattr(self.config, "enable_problem_witness", False)
        limit = getattr(self.config, "max_problem_reseeds", 0) if witness_enabled else 0
        attempts, feedback = [], ""
        for attempt in range(limit + 1):
            kwargs = {"sub_id": f"{self.seed_agent.name}:{scenario.phases[0].id}" + (f":problem{attempt}" if attempt else "")}
            if feedback:
                kwargs["problem_feedback"] = feedback
            state, receipt = await self._seed_environment_states(
                chain, envs, scenario.phases[0], scenario.start_time, **kwargs,
            )
            receipt["state_sha256"] = sha256_json(state)
            if not witness_enabled:
                break
            witness = receipt.get("problem_witness") or {}
            attempts.append({"attempt": attempt, "opening_sha256": receipt["state_sha256"],
                             "witness_status": witness.get("status", "unknown"),
                             "reason_codes": list((witness.get("summary") or {}).get("reason_codes") or [])})
            receipt["problem_seed_attempts"] = deepcopy(attempts)
            # Retain bounded attempt hashes even when the rejected opening is never published.
            if getattr(self, "batch_folder", None) is not None:
                merge_run_metadata(self.batch_folder, problem_seed_attempts=attempts)
            if witness.get("status") != "failed":
                break # Missing/unsafe evidence is unknown/unresolved, never a verified Hard claim.
            if attempt == limit:
                scenario.seed_receipt = receipt
                raise ValueError("Problem witness failed before opening freeze; bounded reseed budget exhausted: "
                                 + ", ".join(attempts[-1]["reason_codes"]))
            feedback = (
                "The preceding NEW opening failed its cited-fact/public-readback check: "
                + json.dumps(witness.get("claims", []), ensure_ascii=False)[:8000]
                + ". Materialize a corrected complete new opening without changing the planned public input, "
                  "dropping mandatory evidence, pre-completing solver work, or touching an existing world. "
                  "This is the only problem reseed. If the request is unsupported, do not fabricate a passing claim."
            )
        scenario.state = state
        scenario.seed_receipt = receipt
        self.logger.logger.info(
            "🌱 Seeded %d complete environment state(s).",
            len(envs),
        )
    def _fail(self, chain: QueryGenContext, stage: str, exc: Exception) -> None:
        """Record and log a failed stage."""
        chain.error = "".join(traceback.format_exception(exc))
        self.logger.logger.warning("⚠️ Chain %s failed at %s: %s", chain.id[:8], stage, exc)
        save_status(self.batch_folder, stage=_status_stage(stage), outcome="failed",
                    reason_code=f"{stage.lower()}_failed", error=chain.error)

    async def _seed_chain(self, chain: QueryGenContext) -> None:
        """Save the validated opening before task construction can spend or lose further work."""
        folder = self.query_gen._task_folders.get(chain.id)
        if folder:
            save_status(folder, stage="seed", outcome="running")
        await self.seed(chain)
        if folder:
            self.query_gen._save_sample(chain, status="generating", outcome="incomplete", error=None)

    async def _run_batch(self, context: ScenGenContext, chain: QueryGenContext) -> None:
        """Plan and execute one isolated lifecycle; never build systems during production."""
        for stage, step in (
            ("planning", lambda: self._plan_scenario(chain, context=context)),
            ("seeding", lambda: self._seed_chain(chain)),
            ("QueryGen", lambda: self.query_gen.gen(context=chain)),
        ):
            self._stage = stage
            try:
                await step()
            except Exception as exc:
                self._fail(chain, stage, exc)
                return

    def _validate_setup(self) -> None:
        """Check actual consumer compatibility before spending production model calls."""
        config = self.config
        self._admitted_envs, self._admission_errors = [], {}
        registry = json.loads(config.environment_config_path.read_text(encoding="utf-8"))
        if not isinstance(registry, dict):
            raise ValueError("Environment registry must be a JSON object.")
        envs = list(registry)
        if getattr(self, "_loaded_server_scope", None):
            envs = [env for env in envs if env in self._loaded_server_scope]
        for env in envs:
            try:
                if env not in self.tool_manager.servers:
                    raise ValueError("Not registered; build this system with run_envgen.py first.")
                recorded_hash = registry[env].get("code_sha256")
                if recorded_hash is not None and recorded_hash != hashlib.sha256(
                    self.tool_manager._servers[env]["source_code"],
                ).hexdigest():
                    raise ValueError("Registered source hash does not match the loaded implementation.")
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
        """Delegate ecosystem selection to EcoGen, then freeze its scope for the batch."""
        self.ecosystem, self._first_target = EcoGen.select(
            registry, self._admitted_envs, max_envs=self.config.max_ecosystem_envs,
            name=self.config.ecosystem_name, rng=self._rng,
            source_hashes={name: hashlib.sha256(entry["source_code"]).hexdigest()
                           for name, entry in getattr(self.tool_manager, "_servers", {}).items()
                           if entry.get("source_code") is not None},
        )

    def _write_batch_summary(self, context: ScenGenContext, chain: Optional[QueryGenContext],
                             batch_error: str | None = None) -> None:
        """Durable accounting includes failures before Seed or QueryGen can log anything."""
        rows = []
        if chain is not None:
            tasks = [turn.best_task for turn in chain.turns if turn.best_task is not None]
            valid = [task for task in tasks if task.validity_status == "valid"]
            # A lifecycle that failed before its plan was accepted has only stage logs
            artifacts = sorted(str(path) for folder in (
                self.config.log_folder, self.query_gen.config.log_folder,
                self.query_gen.grade_gen.config.log_folder,
            ) for path in Path(folder).glob(f"*_id{chain.id[:8]}.json"))
            if chain.id in self.query_gen._task_folders:
                artifacts.append(str(self.query_gen._task_folders[chain.id]))
            rows.append({
                "id": chain.id,
                "stage": self._stage,
                "outcome": chain.outcome or ("failed" if chain.error else "incomplete"),
                "error": chain.error,
                "persona": chain.persona,
                "target_env": self._target_env,
                "envs": chain.envs,
                "phases_done": sum(phase.status == "done" for phase in chain.phases),
                "valid_tasks": len(valid),
                "qualified_graders": sum(task.grade_trustworthy is True for task in valid),
                "artifacts": artifacts,
            })
        self.last_batch_summary = {
            "id": context.id, "error": batch_error,
            "admission_errors": getattr(self, "_admission_errors", {}),
            "chains": rows,
            "lifecycles_completed": sum(row["outcome"] == "succeeded" for row in rows),
            "valid_tasks": sum(row["valid_tasks"] for row in rows),
            "qualified_graders": sum(row["qualified_graders"] for row in rows),
        }
        merge_run_metadata(self.batch_folder, **self.last_batch_summary, batch_id=self.batch_folder.name)
        self.logger.logger.info("📊 Batch summary: %s | valid tasks %d | qualified graders %d",
                                self.batch_folder / RUN, self.last_batch_summary["valid_tasks"],
                                self.last_batch_summary["qualified_graders"])

    async def gen(self) -> List[QueryGenContext]:
        folder = self.batch_folder
        context = ScenGenContext(config=self.config, id=folder.name)
        self.logger.task_logs[context.id] = folder / "logs"
        save_status(folder, stage="plan", outcome="running")
        chain: Optional[QueryGenContext] = None
        batch_error = None
        self._stage = "planning"
        self._seed_drafts = {}
        self._target_env = None
        self.ecosystem = {}
        self._admission_errors = {}
        try:
            # Read the registry before any model work; malformed files are not regeneration requests.
            registry = load_ecosystems(self.config.ecosystem_config_path)
            self._validate_setup()
            await self._prepare_ecosystem(context, registry)
            chain = QueryGenContext(config=self.query_gen.config, id=uuid4().hex,
                                    planning_envs=list(self.ecosystem["environments"]))
            self.query_gen.use_task_folder(chain.id, folder)
            self._target_env = self._first_target
            self._reserve_quality_target(chain)
            # Persist the selected role before model work, including failed/interrupted plans.
            self._write_batch_summary(context, chain)
            # Freeze every ecosystem environment before Plan; later phases are a subset.
            bindings = save_environment_snapshots(folder, self.tool_manager,
                                                  {*chain.planning_envs, *self.tool_manager.builtin_servers})
            merge_run_metadata(folder, environment_bindings=bindings)
            self.logger.logger.info("🗺️ Plan one isolated lifecycle.")
            await self._run_batch(context, chain)
        except BaseException as exc:
            batch_error = f"{type(exc).__name__}: {exc}"
            # KeyboardInterrupt, SystemExit and CancelledError are not Exceptions.
            interrupted = not isinstance(exc, Exception)
            try:
                save_status(folder, stage=_status_stage(self._stage), outcome="interrupted" if interrupted else "failed",
                            reason_code="batch_interrupted" if interrupted else "batch_failed", error=batch_error)
            except Exception:
                self.logger.logger.exception("Could not save batch status; preserving the primary exception.")
            raise
        finally:
            cleanup_error = None
            # Preserve committed prefixes even if orchestration was interrupted.
            if chain is not None and chain.turns and chain.status != "finalized":
                try:
                    await self.query_gen.gen(context=chain, finalize=True)
                except BaseException as exc:
                    finalization_error = f"finalization: {type(exc).__name__}: {exc}"
                    chain.error = (
                        f"{chain.error}\n{finalization_error}"
                        if chain.error else finalization_error
                    )
                    self.logger.logger.exception("⚠️ Finalize failed for chain %s.", chain.id[:8])
                    if not isinstance(exc, Exception):
                        cleanup_error = exc
            for generator in (self, self.query_gen, self.query_gen.grade_gen):
                try:
                    await generator.dump_pending_logs()
                except BaseException as exc:
                    cleanup_error = cleanup_error or exc
                    self.logger.logger.exception("Log cleanup failed; preserving any primary batch exception.")
            try:
                self._write_batch_summary(context, chain, batch_error)
            except BaseException as exc:
                cleanup_error = cleanup_error or exc
                self.logger.logger.exception("Failed to write batch summary.")
            for session_id in (context.id, chain.id) if chain is not None else (context.id,):
                try:
                    self.context_manager.close_session(session_id)
                except BaseException as exc:
                    cleanup_error = cleanup_error or exc
                    self.logger.logger.exception("Failed to close batch session.")
            if cleanup_error is not None and batch_error is None:
                raise cleanup_error
        return [chain] if chain is not None else []
