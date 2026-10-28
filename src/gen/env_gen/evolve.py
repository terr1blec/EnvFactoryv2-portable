"""Environment evolution inside EnvGen: critique a saved batch, revise one shared environment, validate, publish.

A failing batch is diagnosed for defects; a batch whose graders all qualified may get a complexity edit.
Revisions reuse EnvGen's CodeAgent and checks and publish through the same library commit as admissions.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
import difflib
import json
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.data.task_bundle import active_attempt
from src.gen.evidence import last_payload
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from src.utils.provenance import run_id, utc_now
from src.utils.query_sample import load_query_sample
from src.utils.run_metadata import merge_run_metadata, read_run_metadata
from .checks import declared_writers
from .evidence import _excerpt, build_evidence, cited_tools, environment_context, reference_evidence, tool_refusals
from .library import atomic_bytes, commit, json_bytes, pending_receipt, recover_pending_publication, sha256_bytes
from .validation import (_baseline_witness_problem, _manager, _witness, baseline_findings, decompose_problem,
                         regression_opening, revision_scope, validate_candidate, witness_spec)

logger = logging.getLogger(__name__)


MODES = ("publish", "dry_run", "critique_only")
# Defect actions answer failure evidence; decompose deepens a batch that fully qualified.
DEFECT_ACTIONS = ("repair", "clarify", "extend", "request")
COMPLEXITY_ACTIONS = ("decompose",)
ACTIONS = DEFECT_ACTIONS + COMPLEXITY_ACTIONS
PRODUCTION_ACTIONS = ACTIONS
MAX_DECOMPOSE_FAILURES = 2 # Per run and frozen source; repair evidence remains eligible
# Actions whose candidate is validated by a fail-before/pass-after witness; decompose derives its own from references
WITNESSED = ("repair", "extend")
SCOPES = {
    "repair": "Change only definitions named by regression.scope; declare new private helpers there too. "
              "Change no other tables or helpers. Keep every tool, parameter and the state schema.",
    "clarify": "Edit docstrings only; keep imports, annotations, schemas and executable behavior unchanged.",
    "extend": "Add the read or write tools the decision requires; keep every existing tool, parameter and the state "
              "schema. A new write tool changes only existing state fields and enforces the same rules, validations "
              "and error envelopes as the existing tools. Keep existing fixtures, constants, import bindings and live "
              "helpers unchanged; add dedicated helpers and new import bindings if needed.",
    "decompose": "Change only the named read tools' results: return the related record's id instead of the embedded "
                 "data, and add the read tool that resolves the id if none exists. The resolver takes that id (plus "
                 "only arguments the decomposed tool already takes) and returns the same record the tool embedded; "
                 "ids that repeat across parents need the parent's id as a resolver argument. Keep every parameter, "
                 "every write tool and the state schema; update the changed tools' docstrings. Leave helpers that "
                 "other tools also call unchanged; write a new helper for these tools if they need one. Follow the "
                 "decision's record/field projections exactly: preserve each result container, record order and "
                 "unmapped field; replace the projected fields with a related id or id-list field per record.",
}


@dataclass
class EvolveContext:
    id: str
    validation_feedback: dict | None = None # A correction answers one action's failed validation
    previous_decision: EvolutionDecision | None = None


@dataclass
class EvolutionDecision:
    action: str
    environment: str | None = None
    reason: str = ""
    evidence: list[dict] = field(default_factory=list)
    required_behavior: list[str] = field(default_factory=list)
    preserve: list[str] = field(default_factory=list)
    regression: dict | None = None
    decompose: dict | None = None # Per-tool record/field projections and the resolver's identity pointer


@dataclass
class EvolutionResult:
    outcome: str
    reason: str
    action: str | None = None
    changed_environments: list[str] = field(default_factory=list)
    validation: dict = field(default_factory=dict)
    source_hashes: dict = field(default_factory=dict)
    edit_id: str | None = None
    actions: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _action_record(result: EvolutionResult, decision: EvolutionDecision, artifact_path: str) -> dict:
    summary = {key: getattr(decision, key) for key in ("action", "environment", "reason", "decompose")}
    summary["regression"] = {"scope": decision.regression.get("scope")} if decision.regression else None
    return {**{key: value for key, value in result.to_dict().items() if key != "actions"},
            "environment": decision.environment, "decision": summary, "artifact_path": artifact_path}


def _aggregate_actions(records: list[dict]) -> EvolutionResult:
    """Keep successful publications even when another action fails."""
    if len(records) == 1:
        return EvolutionResult(**{key: value for key, value in records[0].items()
                                  if key in EvolutionResult.__dataclass_fields__ and key != "actions"},
                               actions=list(records))
    outcome = next(value for value in ("failed", "published", "would_publish", "proposed", "rejected", "unchanged")
                   if any(item["outcome"] == value for item in records))
    changed, hashes = [], {}
    for record in records:
        if record["outcome"] not in ("published", "would_publish"):
            continue
        changed += [env for env in record.get("changed_environments", []) if env not in changed]
        hashes.update(record.get("source_hashes", {}))
    counts = Counter(item["outcome"] for item in records)
    return EvolutionResult(outcome, f"{len(records)} actions: " + ", ".join(f"{n} {key}" for key, n in counts.items()),
                           changed_environments=changed, source_hashes=hashes, actions=list(records))


def _failure(reason: str, records: list[dict]) -> EvolutionResult:
    """A pass that fails after earlier actions keeps their publications."""
    published = [record for record in records if record["outcome"] == "published"]
    kept = _aggregate_actions(published) if published else EvolutionResult("failed", reason)
    return EvolutionResult("failed", reason, changed_environments=kept.changed_environments,
                           source_hashes=kept.source_hashes, actions=list(records))


def _artifact_path(folder: Path, logs: Path) -> str:
    try:
        return str(logs.resolve().relative_to(folder.resolve()))
    except ValueError:
        return str(logs.resolve())


def _save_result(logs: Path, value: dict) -> None:
    try:
        atomic_bytes(logs / "result.json", json_bytes(value))
    except OSError:
        logger.exception("Could not save the evolution result log in %s", logs)


def saved_world(folder: Path) -> dict:
    """The batch's latest saved world: the last phase's next (else final) state, or the seeded opening."""
    path = folder / "lifecycle.json"
    if not path.is_file():
        raise ModelOutputValidationError('This batch has no saved world; use {} or write the initial_state')
    scenario = json.loads(path.read_text(encoding="utf-8"))["scenarios"][-1]
    if not (phases := scenario.get("turns")):
        return scenario["state"]
    states = json.loads((folder / phases[-1] / "state.json").read_text(encoding="utf-8"))
    return states.get("next_state") or states["final_state"]


def clean_batch(folder: Path) -> bool:
    """Completed with every phase's grader qualified; phases the batch's soft deadline skipped do not count."""
    status = json.loads((folder / "status.json").read_text()) if (folder / "status.json").is_file() else {}
    phases = [phase for phase in status.get("phases") or [] if phase.get("skip_code") != "batch_deadline"]
    deadline = status.get("reason_code") == "batch_deadline" and bool(phases)
    return (status.get("outcome") == "completed" or deadline) and all(phase.get("qualified") is True for phase in phases)


def _rejected_attempts(folder: Path, sources: dict[str, bytes]):
    """Read existing rejections once per scan, keeping only the same frozen source."""
    for path in folder.parent.glob("*/run.json"):
        batch = path.parent
        if batch == folder:
            continue
        try:
            metadata = read_run_metadata(batch)
            result = metadata.get("evolution") or {}
            attempts = result.get("actions") or [result]
            for attempt in attempts:
                if attempt.get("outcome") != "rejected":
                    continue
                decision = attempt.get("decision")
                if not isinstance(decision, dict):
                    decision = json.loads((batch / "logs/EnvEvo/decision.json").read_text(encoding="utf-8"))
                env = decision.get("environment")
                if not isinstance(env, str) or env not in sources:
                    continue
                digest = attempt.get("source_hashes", {}).get(env, {}).get("before")
                if (digest != sha256_bytes(sources[env]) if digest else
                        (batch / "envs" / f"{env}.py").read_bytes() != sources[env]):
                    continue
                yield metadata, decision, attempt, path.stat().st_mtime
        except (OSError, ValueError, AttributeError):
            continue


def earlier_rejections(folder: Path, environments, limit: int = 3, *,
                       decision: EvolutionDecision | None = None) -> dict[str, list[str]]:
    """Same-source failures, preferring the selected action and overlapping target bindings."""
    def targets(value):
        if value.get("action") == "decompose":
            tools = (value.get("decompose") or {}).get("tools")
            return set(tools) if isinstance(tools, dict) else set()
        scope = (value.get("regression") or {}).get("scope")
        return {name for name in scope if isinstance(name, str)} if isinstance(scope, list) else set()

    sources = {env: (folder / "envs" / f"{env}.py").read_bytes() for env in environments}
    selected = targets(asdict(decision)) if decision else set()
    found = {}
    for _metadata, prior, result, modified in _rejected_attempts(folder, sources):
        rank = (bool(decision and prior.get("action") == decision.action), bool(selected & targets(prior)), modified)
        text = f"{prior.get('action')}: {str(result.get('reason'))[:400]}"
        found.setdefault(prior["environment"], []).append((rank, text))
    return {env: [text for _, text in sorted(items, reverse=True)[:limit]] for env, items in found.items()}


def decompose_failures(folder: Path, env: str, source: bytes) -> int:
    """Rejected decompositions of this source in this run, from the existing batch records."""
    current_run = read_run_metadata(folder).get("run_id") or run_id()
    return sum(metadata.get("run_id") == current_run and result.get("action") == "decompose"
               for metadata, _decision, result, _modified in _rejected_attempts(folder, {env: source}))


def _validation_summary(report: dict, path: str = "logs/EnvEvo/validation.json") -> dict:
    """Keep execution evidence in the task log, rather than copy it into metadata."""
    return {**{key: report[key] for key in ("passed", "checks", "reference_replays", "failure_stage", "reason")
               if key in report},
            "path": path}


def _witness_problem(folder: Path, env: str, baseline: bytes, regression: dict, action: str) -> str:
    """Check the critique's witness on an isolated frozen world before asking Code to edit."""
    try:
        witness_spec(regression)
        with TemporaryDirectory(prefix="toolagent-witness-") as temporary:
            staging = Path(temporary)
            path = staging / "baseline.py"
            path.write_bytes(baseline)
            manager = _manager(folder, env, path, staging, "witness")
            try:
                opening = regression_opening(manager, regression)
                result = _witness(manager, regression, opening, repair_env=env if action == "repair" else None)
                return _baseline_witness_problem(regression, result, action)
            finally:
                manager.shutdown()
    except Exception as exc:
        return f"The {action} witness cannot be checked on the frozen baseline: {type(exc).__name__}: {exc}"


def parse_decision(raw, folder: Path, environments: set[str], actions: tuple[str, ...], *,
                   previous: EvolutionDecision | None = None) -> EvolutionDecision:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ModelOutputValidationError("Decision must contain valid JSON") from exc
    if isinstance(raw, dict) and set(raw) == {"decision"}:
        raw = raw["decision"]
    if not isinstance(raw, dict):
        raise ModelOutputValidationError("Decision must be one JSON object")
    if set(raw) - set(EvolutionDecision.__dataclass_fields__) or "action" not in raw:
        raise ModelOutputValidationError("Unknown or missing decision fields")
    if (previous is not None and isinstance(raw.get("regression"), dict)
            and "initial_state" not in raw["regression"]):
        raw = {**raw, "regression": {**raw["regression"],
                "initial_state": deepcopy((previous.regression or {}).get("initial_state", {}))}}
    # A lone string is a one-item list
    raw = {**raw, **{key: [raw[key]] for key in ("required_behavior", "preserve") if isinstance(raw.get(key), str)}}
    decision = EvolutionDecision(**raw)
    if not isinstance(decision.action, str):
        raise ModelOutputValidationError("Decision action must be a string")
    if decision.environment is not None and not isinstance(decision.environment, str):
        raise ModelOutputValidationError("Decision environment must be a string or null")
    if not isinstance(decision.reason, str) or not decision.reason.strip():
        raise ModelOutputValidationError("Decision requires a concrete reason")
    if not isinstance(decision.evidence, list):
        raise ModelOutputValidationError("Decision evidence must be a list")
    for values in (decision.required_behavior, decision.preserve):
        if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
            raise ModelOutputValidationError("Behavior/contracts must be lists of nonempty strings")
    if decision.regression is not None and not isinstance(decision.regression, dict):
        raise ModelOutputValidationError("Decision regression must be an object or null")
    if decision.regression is not None and "scope" in decision.regression:
        scope = decision.regression["scope"]
        if not isinstance(scope, list) or not all(isinstance(name, str) and name.strip() for name in scope):
            raise ModelOutputValidationError("Regression scope must be a list of nonempty definition names")
    if decision.action == "unchanged":
        decision.environment = None
        return decision
    if decision.action not in actions:
        raise ModelOutputValidationError(f"Unsupported action; use one of {list(actions)} or unchanged")
    if previous is not None:
        # A correction fixes witness parameters or prerequisites; its target stays fixed.
        prior, corrected = previous.regression or {}, decision.regression or {}
        if any(getattr(decision, key) != getattr(previous, key)
               for key in ("action", "environment", "required_behavior", "preserve", "decompose")):
            raise ModelOutputValidationError("A validation correction must keep the action, environment, required "
                                             "behavior, preserved contracts and decomposition; choose unchanged to withdraw")
        if (corrected.get("assertions") != prior.get("assertions")
                or not set(corrected.get("scope") or []) <= set(prior.get("scope") or [])
                or corrected.get("initial_state") not in (prior.get("initial_state"), "saved")):
            raise ModelOutputValidationError('A validation correction cannot change assertions, expand repair scope, '
                                             'or replace the opening except with "saved"')
    if decision.action == "request":
        if (not isinstance(decision.environment, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9]*", decision.environment)
                or decision.environment in environments):
            raise ModelOutputValidationError("request names a new CamelCase environment, not a supplied one")
    elif decision.environment not in environments:
        raise ModelOutputValidationError("Unsupported environment")
    if not decision.evidence or not decision.required_behavior or not decision.preserve:
        raise ModelOutputValidationError("Edit requires evidence, intended behavior, and preserved contracts")
    for item in decision.evidence:
        if (not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not isinstance(item.get("detail"), str) or not item["detail"].strip()):
            raise ModelOutputValidationError("Evidence requires a batch-relative path and detail")
        try:
            path = (folder / item["path"]).resolve()
        except (OSError, ValueError) as exc:
            raise ModelOutputValidationError("Evidence requires a valid batch-relative path") from exc
        if not path.is_relative_to(folder) or not path.is_file() or "EnvEvo" in path.relative_to(folder).parts:
            raise ModelOutputValidationError("Evidence must reference existing original batch artifacts")
    if decision.action in WITNESSED and not isinstance(decision.regression, dict):
        raise ModelOutputValidationError("Repair and extend require a declarative regression witness")
    if decision.action in WITNESSED:
        try:
            witness_spec(decision.regression)
        except ValueError as exc:
            raise ModelOutputValidationError(str(exc)) from exc
    if decision.action == "repair":
        try:
            revision_scope(decision.environment, (folder / "envs" / f"{decision.environment}.py").read_bytes(), decision)
        except (OSError, ValueError) as exc:
            raise ModelOutputValidationError(str(exc)) from exc
    if decision.action == "decompose":
        spec = decision.decompose
        # Validation re-runs the references' own calls, so the critique writes no witness
        pointer = lambda value: isinstance(value, str) and (not value or value.startswith("/"))
        if (not isinstance(spec, dict) or set(spec) != {"tools", "resolver", "resolver_id"}
                or not isinstance(spec["tools"], dict) or not spec["tools"]
                or not all(isinstance(name, str) and name for name in spec["tools"])
                or not isinstance(spec["resolver"], str) or not spec["resolver"] or spec["resolver"] in spec["tools"]
                or not pointer(spec["resolver_id"])):
            raise ModelOutputValidationError('Decompose requires decompose: {"tools": {"read_tool": '
                                             '{"records": "", "id": "related_id", "fields": {"old_field": "/field"}}}, '
                                             '"resolver": "read_tool_resolving_the_id", "resolver_id": "/id"}')
        for projection in spec["tools"].values():
            if (not isinstance(projection, dict) or set(projection) != {"records", "id", "fields"}
                    or not pointer(projection["records"]) or not isinstance(projection["id"], str)
                    or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", projection["id"])
                    or not isinstance(projection["fields"], dict) or not projection["fields"]
                    or projection["id"] in projection["fields"] or not all(
                        isinstance(field, str) and field and pointer(path) for field, path in projection["fields"].items())):
                raise ModelOutputValidationError("Decompose projection needs a records JSON pointer, a distinct simple "
                                                 "flat id field (not a JSON pointer or a projected old field), "
                                                 "and old field names mapped to resolver JSON pointers")
        decision.regression = None
    return decision



class EnvEvolution:
    """EnvGen's evolution role; instances come from EnvGen.for_evolution()."""

    @retry("critique_agent")
    async def _critique(self, context: EvolveContext, folder: Path, packet: dict, environments: dict,
                        actions: tuple[str, ...], mode: str, *, sub_id: str = "EnvCritiqueAgent") -> list[EvolutionDecision]:
        """Independent decisions, at most one per environment; a correction returns exactly one."""
        # Every env keeps its tool index; cited envs share the source budget for the code they reach.
        text = json.dumps(packet, ensure_ascii=False)
        cited = {env: len(cited_tools(env, value["source"], text)) for env, value in environments.items()}
        order = sorted(environments, key=lambda name: -cited[name])
        remaining, descriptions = self.config.max_evidence_chars, {}
        for position, env in enumerate(order):
            share = remaining // max(1, sum(cited[name] > 0 for name in order[position:]))
            descriptions[env] = environment_context(env, environments[env]["source"], environments[env]["sketch"],
                                                    text, share)
            descriptions[env]["actions"] = list(environments[env].get("actions", actions))
            remaining = max(0, remaining - len(json.dumps(descriptions[env], ensure_ascii=False)))
        rejections = earlier_rejections(folder, set(descriptions))
        limit = 1 if context.previous_decision else self.config.max_evolve_actions
        output = await self._run_stage(self.critique_agent, id=context.id, sub_id=sub_id,
                                       context=context, tags=("decision",), bare_json_tag="decision",
                                       build_prompt=lambda: json.dumps({"mode": mode, "actions": [*actions, "unchanged"],
                                                                      "max_actions": limit,
                                                                      "evidence": packet, "environments": descriptions,
                                                                      **({"validation_feedback": context.validation_feedback}
                                                                         if context.validation_feedback else {}),
                                                                      **({"earlier_rejections": rejections} if rejections else {})},
                                                                     ensure_ascii=False))
        raw = last_payload(output["decision"])
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError as exc:
                raise ModelOutputValidationError("Decision must contain valid JSON") from exc
        # A wrapper object, since a bare list is indistinguishable from a repeated tag
        items = raw["decisions"] if isinstance(raw, dict) and set(raw) == {"decisions"} else [raw]
        if not isinstance(items, list):
            raise ModelOutputValidationError('"decisions" must be a list of decision objects')
        if context.previous_decision is not None and len(items) != 1:
            raise ModelOutputValidationError("A validation correction must return exactly one decision; "
                                             "use unchanged to withdraw")
        if len(items) > limit:
            raise ModelOutputValidationError(f"Return at most {limit} decision(s)")
        decisions = []
        for position, item in enumerate(items):
            try:
                decisions.append(await self._checked_decision(context, folder, environments, actions, item))
            except ModelOutputValidationError as exc:
                raise ModelOutputValidationError(f"Decision {position}: {exc}" if len(items) > 1 else str(exc)) from exc
        targets = [decision.environment for decision in decisions if decision.action != "unchanged"]
        if len(set(targets)) != len(targets):
            raise ModelOutputValidationError("Parallel edits of one environment conflict; return at most one decision "
                                             "per environment, keeping its most important edit")
        return decisions

    async def _checked_decision(self, context: EvolveContext, folder: Path, environments: dict,
                                actions: tuple[str, ...], raw) -> EvolutionDecision:
        decision = parse_decision(raw, folder, set(environments), actions, previous=context.previous_decision)
        available = environments.get(decision.environment, {}).get("actions", actions)
        if decision.action != "unchanged" and decision.action not in available:
            raise ModelOutputValidationError(f"{decision.action} is unavailable for {decision.environment}; "
                                             f"choose one of its allowed actions: {[*available, 'unchanged']}")
        if decision.regression and decision.regression.get("initial_state") == "saved":
            decision.regression["initial_state"] = saved_world(folder)
        if decision.action in WITNESSED:
            before = (folder / "envs" / f"{decision.environment}.py").read_bytes()
            if problem := await asyncio.to_thread(_witness_problem, folder, decision.environment, before,
                                                  decision.regression, decision.action):
                raise ModelOutputValidationError(
                    f"{problem}\nCorrect the declarative witness, not the environment's fixtures or defaults. "
                    'For batch-derived records use initial_state: "saved", or supply their authentic state. '
                    "Keep the repair scope tied to the demonstrated defect; choose unchanged if unsupported.")
        if decision.action == "decompose":
            before = (folder / "envs" / f"{decision.environment}.py").read_bytes()
            writers = declared_writers(environments[decision.environment]["sketch"])
            if not (folder / "lifecycle.json").is_file():
                raise ModelOutputValidationError("No saved reference is available for decomposition")
            try:
                load_query_sample(folder)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ModelOutputValidationError(f"Decomposition cannot be checked on this batch: {exc}") from exc
            if problem := await asyncio.to_thread(decompose_problem, folder, decision.environment, before,
                                                  decision.decompose, writers):
                raise ModelOutputValidationError(
                    f"{problem}\nCorrect the decomposition using the frozen source and saved references; "
                    "include public bypasses in the decomposition or choose unchanged. "
                    "Do not change fixtures or defaults to make it applicable.")
        return decision

    def _publish_revision(self, folder: Path, env: str, before: bytes, entry: dict, baseline_files: dict,
                          candidate, report: dict, decision: EvolutionDecision, *, logs: Path | None = None,
                          previous: list[dict] = (), attempts: list[dict] = ()) -> EvolutionResult:
        config = self.config
        logs = logs or folder / "logs/EnvEvo"
        artifact = _artifact_path(folder, logs)
        summary = _validation_summary(report, f"{artifact}/validation.json")
        source_path = Path(entry["path"]).resolve()
        judge_path = (config.judge_folder / f"{env}.json").resolve()
        history_path = self._evolution_path(env).resolve()
        edit_id = uuid4().hex
        result = EvolutionResult("published", decision.reason, decision.action, [env], summary,
                                 {env: {"before": sha256_bytes(before), "after": sha256_bytes(candidate.source)}}, edit_id)
        # Keep admissions/current validation separate from the append-only publication history.
        # Existing libraries migrate their judge revisions only on a successful publication.
        prior = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
        history = (json.loads(baseline_files[history_path]) if baseline_files[history_path]
                   else {"env_name": env, "revisions": prior.get("revisions", [])})
        revision = {"action": decision.action, "reason": decision.reason,
                    "published_at": utc_now(), "trigger_batch": folder.name, "trigger_batch_path": str(folder),
                    "before_sha256": sha256_bytes(before), "after_sha256": sha256_bytes(candidate.source),
                    "edit_id": edit_id, "run_id": run_id(), "validation": summary, "artifact_path": artifact}
        history = {**history, "env_name": env, "revisions": [*history.get("revisions", []), revision]}
        judge = {**{key: value for key, value in prior.items() if key != "revisions"},
                 "registered": True, "code_sha256": sha256_bytes(candidate.source), "validation": summary}
        run_path = folder / "run.json"
        current = {**_action_record(result, decision, artifact), "attempts": list(attempts)}
        run_record = {**read_run_metadata(folder), "evolution": _aggregate_actions([*previous, current]).to_dict()}

        def stale(registry: dict) -> str:
            # Other environments may be registered meanwhile; only this one's files must be unchanged.
            if (registry.get(env) != entry or not source_path.is_file() or source_path.read_bytes() != before
                    or any((path.read_bytes() if path.is_file() else None) != value
                           for path, value in baseline_files.items())):
                return f"Stale edit: {env} changed in the shared library during revision"
            return ""

        refusal = commit(
            config.tool_folder, config.environment_config_path,
            {source_path: candidate.source, judge_path: json_bytes(judge), history_path: json_bytes(history),
             run_path: json_bytes(run_record)},
            lambda registry: {**registry, env: {**entry, "code_sha256": sha256_bytes(candidate.source),
                                                "run_id": run_id(), "admitted_at": utc_now()}},
            guard=stale, batch_folder=folder, edit_id=edit_id,
        )
        return EvolutionResult("rejected", refusal, decision.action, validation=summary) if refusal else result

    def _evolution_path(self, env: str) -> Path:
        return self.config.tool_folder.parent / "evolution" / f"{env}.json"

    def _decomposed_this_run(self, env: str) -> bool:
        history = self._evolution_path(env)
        if not history.is_file():
            history = self.config.judge_folder / f"{env}.json"
        revisions = json.loads(history.read_text()).get("revisions", []) if history.is_file() else []
        return any(item.get("action") == "decompose" and item.get("run_id") == run_id() for item in revisions)

    def _frozen_environments(self, folder: Path):
        """This batch's environments whose frozen source still equals the shared one."""
        registry = json.loads(self.config.environment_config_path.resolve().read_bytes())
        environments, entries, baseline = {}, {}, {}
        for snapshot in sorted((folder / "envs").glob("*.py")):
            env = snapshot.stem
            if env not in registry or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", env):
                continue
            source = Path(registry[env]["path"])
            sketch = self.config.sketch_folder / f"{env}.json"
            if (source.resolve().parent != self.config.tool_folder.resolve() or not source.is_file()
                    or source.read_bytes() != snapshot.read_bytes() or not sketch.is_file()):
                continue
            sketch_bytes = sketch.read_bytes()
            judge = (self.config.judge_folder / f"{env}.json").resolve()
            history = self._evolution_path(env).resolve()
            entries[env] = deepcopy(registry[env])
            baseline[env] = {sketch.resolve(): sketch_bytes, judge: judge.read_bytes() if judge.is_file() else None,
                             history: history.read_bytes() if history.is_file() else None}
            environments[env] = {"source": snapshot.read_text(), "sketch": json.loads(sketch_bytes)}
        return environments, entries, baseline

    async def _build_requested(self, folder: Path, logs: Path, decision: EvolutionDecision) -> EvolutionResult:
        """A request runs normal EnvGen admission; it never edits the triggering task."""
        from src.gen.env_gen import EnvGen

        env = decision.environment
        registry = json.loads(self.config.environment_config_path.read_text())
        if env in registry:
            entry = registry[env]
            source = Path(entry["path"])
            if not source.is_file() or (entry.get("code_sha256") and
                    sha256_bytes(source.read_bytes()) != entry["code_sha256"]):
                raise ValueError(f"Registered environment {env} has no matching source; repair it before reuse")
            return EvolutionResult("unchanged", f"{env} is already registered; reuse it.", "request", [env])
        guidance = (f"Build ONLY the environment named {env}. A completed generation attempt needs this system.\n"
                    f"Request: {json.dumps(asdict(decision), ensure_ascii=False)}\n"
                    "Preserve the existing environments; implement this as a separate system.")
        plan = folder / "plan.json"
        if plan.is_file():
            guidance += "\nTriggering lifecycle context:\n" + plan.read_text()[:16000]
        config = replace(self.config, evolve=False, expected_name=env, user_guidance=guidance,
                         log_folder=logs / "EnvGen")
        builder = EnvGen(config)
        try:
            admitted = await builder.gen()
        finally:
            if builder.tool_manager is not None:
                builder.tool_manager.shutdown()
        if admitted != env:
            return EvolutionResult("rejected", f"EnvGen did not admit requested environment {env}.", "request")
        entry = json.loads(self.config.environment_config_path.read_text()).get(env)
        if not entry or sha256_bytes(Path(entry["path"]).read_bytes()) != entry.get("code_sha256"):
            raise ValueError(f"EnvGen returned {env} without a matching published source")
        return EvolutionResult("published", decision.reason, "request", [env], {"admitted": True},
                               {env: {"after": entry["code_sha256"]}})

    async def _revise_and_validate(self, folder: Path, logs: Path, decision: EvolutionDecision, environments: dict,
                                   entries: dict, baseline_metadata: dict, *, previous: list[dict] = (),
                                   attempts: list[dict] = (), validation_feedback: dict | None = None,
                                   action_logs: Path | None = None) -> EvolutionResult:
        env = decision.environment
        before = (folder / "envs" / f"{env}.py").read_bytes()
        action_logs = action_logs or logs
        artifact = _artifact_path(folder, action_logs)
        sketch = environments[env]["sketch"]
        baseline_files = baseline_metadata[env]
        judge_path = (self.config.judge_folder / f"{env}.json").resolve()
        research = self.config.research_folder / f"{env}.md"
        prior_admission = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
        guidelines = prior_admission.get("guidelines") or sketch.get("guidelines") or []
        if not isinstance(guidelines, list) or not all(isinstance(item, str) for item in guidelines):
            guidelines = []
        feedback = SCOPES[decision.action] + "\n" + json.dumps(asdict(decision), ensure_ascii=False)
        if rejected := earlier_rejections(folder, {env}, decision=decision).get(env):
            feedback += "\nEarlier revisions of this environment were rejected; avoid their causes:\n" + "\n".join(
                f"- {reason}" for reason in rejected)
        if validation_feedback:
            feedback += ("\nPrevious validation failed. Correct the implementation against the same intended behavior; "
                         "do not weaken the witness or preserved contracts.\n"
                         + json.dumps(validation_feedback, ensure_ascii=False))
        if decision.action == "repair":
            # The original instruction survives scope bounces, unlike the changing candidate source.
            feedback += (
                "\n\n# Frozen Repair Source\n"
                "This is the complete original source, not the current candidate. On a scope bounce, restore "
                "each protected definition in full from here, removing every addition inside it; restoring only "
                "one changed value is insufficient. Keep only the declared repair and private helpers. "
                "Never add fixtures or change defaults to satisfy the witness.\n```python\n"
                + before.decode("utf-8") + "\n```")
        with TemporaryDirectory(prefix="toolagent-envevo-") as temporary:
            staging = Path(temporary)
            accepted = await asyncio.to_thread(baseline_findings, folder, env, before, sketch, staging)
            candidate = await self.revise(env_name=env, source=before, sketch=deepcopy(sketch), feedback=feedback,
                                          staging_folder=staging,
                                          research_report=research.read_text() if research.is_file() else "",
                                          guidelines=guidelines, accepted_findings=accepted,
                                          additive=decision.action in ("extend", "decompose"),
                                          scope=revision_scope(env, before, decision), scope_exact=decision.action == "repair")
            validation = await asyncio.to_thread(validate_candidate, folder, env, before, candidate, decision,
                                                 staging, accepted)
        diff = "".join(difflib.unified_diff(before.decode().splitlines(True), candidate.source.decode().splitlines(True),
                                            fromfile=f"{env}:before", tofile=f"{env}:candidate"))
        # The action folder holds its latest attempt's evidence
        for path in dict.fromkeys((logs, action_logs)):
            atomic_bytes(path / "validation.json", json_bytes(validation))
            (path / "revision.diff").write_text(diff, encoding="utf-8")
        source_hashes = {env: {"before": sha256_bytes(before), "after": sha256_bytes(candidate.source)}}
        if not validation["passed"]:
            return EvolutionResult("rejected", validation.get("reason", "Candidate validation failed"),
                                   decision.action, validation=_validation_summary(validation, f"{artifact}/validation.json"),
                                   source_hashes=source_hashes)
        if self.config.evolve_mode != "publish":
            return EvolutionResult("would_publish", decision.reason, decision.action, [env],
                                   _validation_summary(validation, f"{artifact}/validation.json"), source_hashes)
        current_attempt = {"artifact_path": _artifact_path(folder, logs), "outcome": "published", "reason": decision.reason}
        return self._publish_revision(folder, env, before, entries[env], baseline_files, candidate, validation, decision,
                                      logs=action_logs, previous=previous, attempts=[*attempts, current_attempt])

    async def _run_actions(self, folder: Path, logs: Path, packet: dict, environments: dict, entries: dict,
                           baseline_metadata: dict, actions: tuple[str, ...], mode: str,
                           records: list[dict]) -> EvolutionResult:
        """One critique; its independent decisions run in parallel. ``records`` collects each finished action."""
        try:
            decisions = await self._critique(EvolveContext(folder.name), folder, packet, environments, actions, mode)
        except ModelOutputError as exc: # No valid decision is no edit, not an infrastructure failure
            return EvolutionResult("rejected", f"The critique produced no valid decision: {exc}"[:500])
        atomic_bytes(logs / "decision.json", json_bytes(
            asdict(decisions[0]) if len(decisions) == 1 else [asdict(decision) for decision in decisions]))
        edits = [decision for decision in decisions if decision.action != "unchanged"]
        if not edits:
            return EvolutionResult("unchanged", decisions[0].reason if decisions else "The critique chose no edit.")
        # Commits run synchronously on this event loop, so each one records every action finished before it.
        results = await asyncio.gather(*(
            self._run_action(index, decision, folder, logs, packet, environments, entries, baseline_metadata,
                             actions, mode, records)
            for index, decision in enumerate(edits)), return_exceptions=True)
        records.sort(key=lambda record: record["artifact_path"])
        if error := next((item for item in results if isinstance(item, BaseException)), None):
            raise error
        return _aggregate_actions(records)

    async def _run_action(self, index: int, decision: EvolutionDecision, folder: Path, logs: Path, packet: dict,
                          environments: dict, entries: dict, baseline_metadata: dict, actions: tuple[str, ...],
                          mode: str, records: list[dict]) -> None:
        """Run one decision with bounded corrections of its failed validation."""
        action_logs = logs if self.config.max_evolve_actions == 1 else logs / "actions" / f"{index:03d}"
        artifact = _artifact_path(folder, action_logs)
        attempts, feedback, current = [], None, None
        for attempt in range(self.config.max_evolve_repairs + 1):
            attempt_logs = (action_logs if not self.config.max_evolve_repairs else
                            action_logs / "attempts" / f"{attempt:03d}")
            attempt_logs.mkdir(parents=True, exist_ok=True)
            outcome = None
            if attempt: # The critique may correct the witness; its target stays fixed (parse_decision)
                try:
                    [corrected] = await self._critique(EvolveContext(folder.name, feedback, decision), folder, packet,
                                                       environments, actions, mode, sub_id=f"EnvCritiqueAgent-{index}")
                except (ModelOutputError, ModelOutputValidationError) as exc:
                    outcome = EvolutionResult("rejected", f"The correction produced no valid decision: {exc}"[:500],
                                              decision.action)
                else:
                    if corrected.action == "unchanged":
                        outcome = EvolutionResult("rejected", f"Correction withdrawn: {corrected.reason}", decision.action)
                    else:
                        decision = corrected
            if outcome is None:
                atomic_bytes(attempt_logs / "decision.json", json_bytes(asdict(decision)))
                atomic_bytes(action_logs / "decision.json", json_bytes(asdict(decision)))
                try:
                    if decision.action == "request":
                        outcome = (await self._build_requested(folder, action_logs, decision)
                                   if self.config.evolve_mode == "publish" else EvolutionResult(
                                       "proposed", decision.reason, "request", [decision.environment]))
                    elif self.config.evolve_mode == "critique_only":
                        outcome = EvolutionResult("proposed", f"{decision.environment}: {decision.reason}", decision.action)
                    else:
                        outcome = await self._revise_and_validate(
                            folder, attempt_logs, decision, environments, entries, baseline_metadata,
                            previous=records, attempts=attempts, validation_feedback=feedback, action_logs=action_logs)
                except Exception as exc:
                    logger.exception("Evolution action %d failed for %s", index, folder)
                    outcome = EvolutionResult("failed", f"{type(exc).__name__}: {exc}", decision.action)
                current = outcome # A failed correction keeps the validation rejection it answered
            attempts.append({"artifact_path": _artifact_path(folder, attempt_logs),
                             "outcome": outcome.outcome, "reason": outcome.reason})
            _save_result(attempt_logs, outcome.to_dict())
            # Only a failed validation can be corrected; stale publications and failed builds cannot.
            if (current.outcome != "rejected" or current.validation.get("passed") is not False
                    or attempt == self.config.max_evolve_repairs):
                break
            prior = asdict(decision)
            if prior.get("regression"):
                prior["regression"].pop("initial_state", None) # Inherited by parse_decision; too large to resend
            report, diff = action_logs / "validation.json", action_logs / "revision.diff"
            validation = json.loads(report.read_text()) if report.is_file() else {}
            feedback = {"previous_decision": prior, "reason": current.reason,
                        "validation": {key: validation[key] for key in ("checks", "failure_stage", "reason")
                                       if key in validation},
                        "regression": {name: _excerpt(value, self.config.max_evidence_chars // 6)
                                       for name, value in validation.get("regression", {}).items()},
                        "revision_diff": _excerpt(diff.read_text(), self.config.max_evidence_chars // 6)
                                         if diff.is_file() else ""}
        record = {**_action_record(current, decision, artifact), "attempts": attempts}
        records.append(record)
        _save_result(action_logs, record)
        if self.config.evolve_mode == "publish": # Checkpoint for recovery while other actions still run
            merge_run_metadata(folder, evolution=_aggregate_actions(records).to_dict())

    async def evolve(self, batch_folder: str | Path) -> EvolutionResult:
        """Callers decide whether evolution is enabled; this always examines the folder."""
        folder = Path(batch_folder).resolve()
        if not folder.is_dir():
            raise ValueError("Evolution requires an existing batch folder")
        # run_gen passes <batch>/logs/EnvEvo; a read-only audit passes a subfolder, so the in-run record stays
        logs = Path(self.config.log_folder)
        logs.mkdir(parents=True, exist_ok=True)
        publish = self.config.evolve_mode == "publish"
        result = EvolutionResult("failed", "Environment evolution did not finish.")
        records: list[dict] = []
        try:
            if publish:
                recover_pending_publication(self.config.environment_config_path, self.config.tool_folder)
            elif pending_receipt(self.config.tool_folder).exists():
                raise RuntimeError("An interrupted publication is pending; recover it before a read-only run")
            if active_attempt(folder):
                raise ValueError("Cannot evolve from an active or interrupted generation attempt")
            clean = clean_batch(folder)
            # A clean batch's references may have worked around a tool refusal, so it can show a defect too
            refusals = tool_refusals(folder) if clean else {}
            allowed = (COMPLEXITY_ACTIONS + (("repair", "extend") if refusals else ())) if clean else DEFECT_ACTIONS
            actions = tuple(action for action in allowed if action in self.config.evolve_actions)
            timed_out = read_run_metadata(folder).get("generation_outcome") == "timeout"
            environments, entries, baseline_metadata = self._frozen_environments(folder)
            # One decomposition per environment per run; later failure evidence may still justify a repair.
            done = [env for env in environments if clean and self._decomposed_this_run(env)]
            exhausted = []
            if "decompose" in actions and not timed_out:
                for env, details in environments.items():
                    if publish and env not in done:
                        source = details["source"].encode() if isinstance(details["source"], str) else details["source"]
                        if decompose_failures(folder, env, source) >= MAX_DECOMPOSE_FAILURES:
                            exhausted.append(env)
                    details["actions"] = tuple(action for action in actions
                                               if action != "decompose" or (env not in done and env not in exhausted))
                actions = tuple(action for action in actions if any(action in details["actions"] for details in environments.values()))
            if timed_out:
                result = EvolutionResult("unchanged", "The batch hit its time limit; unfinished work is no environment evidence.")
            elif not environments:
                result = EvolutionResult("unchanged", "No current shared environment has a matching frozen source/sketch.")
            elif not actions:
                result = EvolutionResult("unchanged", f"Already decomposed in this run: {', '.join(done)}."
                                         if done else f"Decomposition rejected twice for this source in this run: {', '.join(exhausted)}."
                                         if exhausted else "The batch completed with every grader qualified; no failure evidence to diagnose."
                                         if clean else "No evolution action is enabled for this batch.")
            else:
                budget = self.config.max_evidence_chars
                if clean:
                    listed = {path: "Env tool refusals and exceptions Propose met building these references:\n" + lines
                              for path, lines in refusals.items()}
                    reserve = min(budget // 6, sum(map(len, listed.values())))
                    packet = reference_evidence(folder, budget - reserve)
                    packet.update((path, text[:reserve // len(listed)]) for path, text in listed.items())
                else:
                    packet = build_evidence(folder, budget)
                text = json.dumps(packet, ensure_ascii=False)
                # Envs published since this batch ran are excluded; evidence about only them has nothing left to edit
                stale = [path.stem for path in (folder / "envs").glob("*.py") if path.stem not in environments
                         and cited_tools(path.stem, path.read_text(), text)]
                cited = [env for env, value in environments.items() if cited_tools(env, value["source"], text)]
                self.logger.task_logs[folder.name], self.logger.stage = logs.parent, logs.name # Agent logs go to logs
                if stale and not cited:
                    result = EvolutionResult("unchanged", f"The evidence cites only {', '.join(stale)}, changed since this batch ran.")
                else:
                    if publish: # Replace an earlier pass's record, so recovery never inherits its actions
                        merge_run_metadata(folder, evolution=result.to_dict())
                    result = await self._run_actions(folder, logs, packet, environments, entries, baseline_metadata,
                                                     actions, "complexity" if clean else "defects", records)
        except (KeyboardInterrupt, asyncio.CancelledError, SystemExit):
            result = _failure("Environment evolution interrupted; no unvalidated edit published.", records)
            raise
        except Exception as exc:
            result = _failure(f"{type(exc).__name__}: {exc}", records)
        finally:
            # A published result was saved transactionally; read-only modes write only their log folder.
            if publish:
                try:
                    merge_run_metadata(folder, evolution=result.to_dict())
                except OSError:
                    logger.exception("Could not record the evolution outcome in %s", folder)
            try:
                atomic_bytes(logs / "result.json", json_bytes(result.to_dict()))
            except OSError:
                logger.exception("Could not save the evolution result log for %s", folder)
            try:
                await self.dump_pending_logs("evolution")
            except Exception:
                logger.exception("Could not flush evolution agent logs for %s", folder)
            finally:
                self.context_manager.close_session(folder.name)
        return result


__all__ = ["ACTIONS", "COMPLEXITY_ACTIONS", "DEFECT_ACTIONS", "PRODUCTION_ACTIONS", "EnvEvolution", "EvolutionDecision", "EvolutionResult",
           "MODES", "clean_batch", "parse_decision", "saved_world"]
