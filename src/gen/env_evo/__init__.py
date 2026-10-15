"""Independent, optional environment evolution from frozen generation evidence.

EnvEvo owns critique, validation and publication. EnvGen supplies a non-publishing
editor; shared implementations advance only after host checks succeed.
"""
from __future__ import annotations

import asyncio
import base64
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
import difflib
import fcntl
import hashlib
import json
import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from agents import Agent

from src.data.task_bundle import active_attempt
from src.utils.run_metadata import merge_run_metadata
from src.gen import Gen, GenConfig
from src.gen.evidence import last_payload
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.provenance import run_id, utc_now
from .evidence import assessment_crash, build_evidence, cited_tools, environment_context
from .prompts import CRITIQUE_PROMPT
from .validation import baseline_findings, validate_candidate, witness_problem

logger = logging.getLogger(__name__)


MODES = ("publish", "dry_run", "critique_only")
# request_env records a missing ecosystem member for EnvGen and is never built here
ACTIONS = ("repair", "description", "extend", "request_env")
SCOPES = {
    "repair": "Fix the defect inside the existing tools; keep every tool, parameter and the state schema.",
    "description": "Edit only docstrings and type hints; executable behavior must not change.",
    "extend": "Add the read tools the decision requires; keep every existing tool and the state schema. "
              "New tools return existing state and never write it.",
}


def pending_receipt(tool_folder) -> Path:
    """The only EnvEvo file outside task folders; it exists only during publication."""
    return Path(tool_folder).parent / ".pending_publication.json"


@dataclass
class EnvEvoConfig(GenConfig):
    enabled: bool = False
    critique_model: str = "deepseek"
    max_evidence_chars: int = 60000
    allowed_actions: list[str] = field(default_factory=lambda: list(ACTIONS))
    environment_config_path: str = "configs/environment_config_v5.json"
    env_gen_config_path: str = "configs/gen/env_gen.yaml"
    tool_folder: str = "envs/tools"
    sketch_folder: str = "envs/sketches"
    research_folder: str = "envs/research"
    judge_folder: str = "envs/judges"
    # publish edits the shared library; dry_run validates without publishing; critique_only stops at the decision.
    mode: str = "publish"

    def __post_init__(self):
        super().__post_init__()
        if type(self.enabled) is not bool:
            raise ValueError("enabled must be a boolean")
        if type(self.max_evidence_chars) is not int or self.max_evidence_chars < 2000:
            raise ValueError("At least 2000 evidence characters required")
        if not isinstance(self.allowed_actions, list) or not set(self.allowed_actions) <= set(ACTIONS):
            raise ValueError(f"allowed_actions must be a subset of {ACTIONS}")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        for key in ("environment_config_path", "env_gen_config_path", "tool_folder", "sketch_folder",
                    "research_folder", "judge_folder"):
            setattr(self, key, Path(getattr(self, key)))
        library_root = self.tool_folder.resolve().parent
        for key in ("sketch_folder", "judge_folder"):
            if not getattr(self, key).resolve().is_relative_to(library_root):
                raise ValueError(f"{key} must be inside the shared environment library {library_root}")


@dataclass
class EnvEvoContext:
    id: str


@dataclass
class EvolutionDecision:
    action: str
    environment: str | None = None
    reason: str = ""
    evidence: list[dict] = field(default_factory=list)
    required_behavior: list[str] = field(default_factory=list)
    preserve: list[str] = field(default_factory=list)
    regression: dict | None = None


@dataclass
class EvolutionResult:
    outcome: str
    reason: str
    changed_environments: list[str] = field(default_factory=list)
    validation: dict = field(default_factory=dict)
    source_hashes: dict = field(default_factory=dict)
    edit_id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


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


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _atomic_bytes(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with pending.open("wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
        _sync_directory(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def _sync_directory(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def _validation_summary(report: dict) -> dict:
    """Keep execution evidence in the task log, rather than copy it into metadata."""
    return {**{key: report[key] for key in ("passed", "checks", "reference_replays", "reason") if key in report},
            "path": "logs/EnvEvo/validation.json"}


@contextmanager
def _library_lock(tool_folder):
    """One publisher or recovery at a time across processes; the lock is on the library directory itself."""
    root = Path(tool_folder).resolve().parent
    root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        except OSError:
            logger.warning("No file locking on %s; concurrent EnvEvo publishers are unsafe", root)
        yield
    finally:
        os.close(descriptor)


def _restore(receipt: dict, registry_path: Path, tool_folder: Path) -> None:
    prepared = []
    # Validate every restore target and every backup before writing anything.
    for entry in receipt["files"]:
        path = Path(entry["path"]).resolve()
        if path != registry_path.resolve() and not path.is_relative_to(tool_folder.resolve().parent):
            raise ValueError(f"Invalid recovery destination: {path}")
        value = None if entry["before"] is None else base64.b64decode(entry["before"], validate=True)
        if value is not None and _hash(value) != entry["before_sha256"]:
            raise ValueError(f"Recovery bytes do not match their hash: {path}")
        prepared.append((path, value))
    for path, value in prepared:
        if value is None:
            path.unlink(missing_ok=True)
            if path.parent.is_dir():
                _sync_directory(path.parent)
        else:
            _atomic_bytes(path, value)


def recover_pending_publication(environment_config_path, tool_folder="envs/tools") -> bool:
    """Restore a crash-interrupted edit before loading any shared ToolManager."""
    pending = pending_receipt(tool_folder)
    if not pending.is_file():
        return False
    with _library_lock(tool_folder):
        # A live publisher held the lock until its receipt was gone.
        if not pending.is_file():
            return False
        receipt = json.loads(pending.read_text(encoding="utf-8"))
        if receipt.get("version") != 2:
            raise ValueError("Unknown EnvEvo recovery receipt")
        _restore(receipt, Path(environment_config_path), Path(tool_folder))
        if Path(receipt["batch_folder"]).is_dir():
            merge_run_metadata(Path(receipt["batch_folder"]), durable=True, evolution=EvolutionResult(
                "failed", "Interrupted publication was recovered; shared environments restored.",
                edit_id=receipt["edit_id"],
            ).to_dict())
        pending.unlink()
        _sync_directory(pending.parent)
    return True


class EnvEvo(Gen):
    """An independently callable generation stage; disabled instances load no models."""

    def __init__(self, config: EnvEvoConfig, env_gen_config: EnvGenConfig | None = None):
        self.config = config
        self.env_gen_config = env_gen_config
        self._initialized = False

    def _initialize(self):
        if not self._initialized:
            super().__init__(self.config)
            self._initialized = True

    def load_models(self):
        self.critique_model = self._load_model(self.config.critique_model, replay_reasoning=False)

    def load_agents(self):
        self.critique_agent = Agent(
            name="EnvCritiqueAgent", model=self.critique_model,
            model_settings=self.agent_model_settings("critique"), instructions=CRITIQUE_PROMPT,
        )

    def _decision(self, raw, folder: Path, environments: set[str]) -> EvolutionDecision:
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError as exc:
                raise ModelOutputValidationError("Decision must contain valid JSON") from exc
        if isinstance(raw, dict) and set(raw) == {"decision"}:
            raw = raw["decision"]
        if not isinstance(raw, dict):
            raise ModelOutputValidationError("Decision must be one JSON object")
        allowed = set(EvolutionDecision.__dataclass_fields__)
        if set(raw) - allowed or "action" not in raw:
            raise ModelOutputValidationError("Unknown or missing decision fields")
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
        if decision.action == "unchanged":
            decision.environment = None
            return decision
        if decision.action not in self.config.allowed_actions:
            raise ModelOutputValidationError(f"Unsupported action; use one of {self.config.allowed_actions} or unchanged")
        if decision.action == "request_env":
            if (not isinstance(decision.environment, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9]*", decision.environment)
                    or decision.environment in environments):
                raise ModelOutputValidationError("request_env names a new CamelCase environment, not a supplied one")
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
        if decision.action in ("repair", "extend") and not isinstance(decision.regression, dict):
            raise ModelOutputValidationError("Repair and extend require a declarative regression witness")
        return decision

    @retry("critique_agent")
    async def _critique(self, context: EnvEvoContext, folder: Path, packet: dict, environments: dict) -> EvolutionDecision:
        # Every env keeps its tool index; cited envs share the source budget for the code they reach.
        text = json.dumps(packet, ensure_ascii=False)
        cited = {env: len(cited_tools(env, value["source"], text)) for env, value in environments.items()}
        order = sorted(environments, key=lambda name: -cited[name])
        remaining, descriptions = self.config.max_evidence_chars, {}
        for position, env in enumerate(order):
            share = remaining // max(1, sum(cited[name] > 0 for name in order[position:]))
            descriptions[env] = environment_context(env, environments[env]["source"], environments[env]["sketch"],
                                                    text, share)
            remaining = max(0, remaining - len(json.dumps(descriptions[env], ensure_ascii=False)))
        output = await self._run_stage(self.critique_agent, id=context.id, sub_id="EnvCritiqueAgent",
                                       context=context, tags=("decision",), bare_json_tag="decision",
                                       build_prompt=lambda: json.dumps({"evidence": packet,
                                                                      "environments": descriptions}, ensure_ascii=False))
        decision = self._decision(last_payload(output["decision"]), folder, set(descriptions))
        if decision.regression and decision.regression.get("initial_state") == "saved":
            decision.regression["initial_state"] = saved_world(folder)
        if decision.action in ("repair", "extend") and (problem := await asyncio.to_thread(
                witness_problem, folder, decision.environment,
                (folder / "envs" / f"{decision.environment}.py").read_bytes(), decision.regression)):
            raise ModelOutputValidationError(
                f"The regression initial_state is not a valid state of the published environment: {problem}. "
                "Return the decision with a schema-valid initial_state, or {} to use the default worlds.")
        return decision

    def _editor(self, staging: Path, logs: Path) -> EnvGen:
        overrides = {"temp_folder": staging, "research_folder": staging / "research",
                     "sketch_folder": staging / "sketches", "tool_folder": staging / "tools",
                     "judge_folder": staging / "judges", "rejected_folder": staging / "rejected",
                     "environment_config_path": staging / "registry.json", "log_folder": logs}
        config = (replace(self.env_gen_config, **overrides) if self.env_gen_config else
                  Gen.load_config(EnvGenConfig, self.config.env_gen_config_path, **overrides))
        editor = EnvGen.for_revision(config)
        # Keep the independent stage's directory name when logging the reused editor.
        editor.logger.stage = "EnvEvo"
        return editor

    def _publish(self, folder: Path, env: str, before: bytes, entry: dict, baseline_files: dict,
                 candidate, report: dict, reason: str) -> EvolutionResult:
        config = self.config
        registry_path = config.environment_config_path.resolve()
        summary = _validation_summary(report)
        with _library_lock(config.tool_folder):
            # Other environments may be registered meanwhile; only this one's files must be unchanged.
            registry_bytes = registry_path.read_bytes()
            registry = json.loads(registry_bytes)
            source_path = Path(entry["path"]).resolve()
            if (registry.get(env) != entry or not source_path.is_file() or source_path.read_bytes() != before
                    or any((path.read_bytes() if path.is_file() else None) != value
                           for path, value in baseline_files.items())):
                return EvolutionResult("rejected", f"Stale edit: {env} changed in the shared library during revision",
                                       validation=summary)
            edit_id = uuid4().hex
            result = EvolutionResult("published", reason, [env], summary,
                                     {env: {"before": _hash(before), "after": _hash(candidate.source)}}, edit_id)
            registry[env] = {**entry, "code_sha256": _hash(candidate.source), "run_id": run_id(), "admitted_at": utc_now()}
            judge_path = (config.judge_folder / f"{env}.json").resolve()
            # The original admission and its Judge verdict stay; each publish appends its revision
            prior = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
            revision = {**candidate.admission, "trigger_batch": folder.name, "edit_id": edit_id, "validation": summary}
            replacements = {source_path: candidate.source, registry_path: _json_bytes(registry),
                            judge_path: _json_bytes({
                                **prior, "registered": True, "code_sha256": _hash(candidate.source),
                                "validation": summary, "revisions": [*prior.get("revisions", []), revision]})}
            previous = {source_path: before, registry_path: registry_bytes, judge_path: baseline_files[judge_path]}
            files = [{"path": str(path), "before": None if old is None else base64.b64encode(old).decode(),
                      "before_sha256": None if old is None else _hash(old)} for path, old in previous.items()]
            pending = pending_receipt(config.tool_folder)
            if pending.exists():
                raise RuntimeError("Pending publication requires recovery before another edit")
            receipt = {"version": 2, "edit_id": edit_id, "batch_folder": str(folder), "files": files}
            _atomic_bytes(pending, _json_bytes(receipt))
            try:
                for path, value in replacements.items():
                    _atomic_bytes(path, value)
                # Outcome persistence is part of publication, before receipt removal and agent-log writes.
                merge_run_metadata(folder, durable=True, evolution=result.to_dict())
                pending.unlink()
                _sync_directory(pending.parent)
            except BaseException:
                _restore(receipt, registry_path, config.tool_folder)
                pending.unlink(missing_ok=True)
                _sync_directory(pending.parent)
                raise
        return result

    async def gen(self, batch_folder: str | Path) -> EvolutionResult:
        """Callers decide whether evolution is enabled; this always examines the folder."""
        folder = Path(batch_folder).resolve()
        if not folder.is_dir():
            raise ValueError("EnvEvo requires an existing batch folder")
        # Callers pass <batch>/logs/EnvEvo; an offline audit passes its own folder and leaves the batch untouched
        logs = Path(self.config.log_folder)
        logs.mkdir(parents=True, exist_ok=True)
        publish = self.config.mode == "publish"
        result = EvolutionResult("failed", "Environment evolution did not finish.")
        try:
            if publish:
                recover_pending_publication(self.config.environment_config_path, self.config.tool_folder)
            elif pending_receipt(self.config.tool_folder).exists():
                raise RuntimeError("An interrupted publication is pending; recover it before a read-only run")
            if active_attempt(folder):
                raise ValueError("Cannot evolve from an active or interrupted generation attempt")
            # Folders from before run.json existed keep their outcome in status.json only.
            status = json.loads((folder / "status.json").read_text()) if (folder / "status.json").is_file() else {}
            clean = status.get("outcome") == "completed" and all(
                phase.get("qualified") is True for phase in status.get("phases") or []) and not any(
                assessment_crash(trial)
                for path in folder.glob("phase_*/construction.json")
                for run in json.loads(path.read_text()).get("assessments") or []
                for trial in run.get("trials") or [])
            registry_path = self.config.environment_config_path.resolve()
            registry = json.loads(registry_path.read_bytes())
            environments, entries, baseline_metadata = {}, {}, {}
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
                entries[env] = deepcopy(registry[env])
                baseline_metadata[env] = {sketch.resolve(): sketch_bytes, judge: judge.read_bytes() if judge.is_file() else None}
                environments[env] = {"source": snapshot.read_text(), "sketch": json.loads(sketch_bytes)}
            if not environments:
                result = EvolutionResult("unchanged", "No current shared environment has a matching frozen source/sketch.")
            elif clean:
                result = EvolutionResult("unchanged", "The batch completed with every grader qualified; no failure evidence to diagnose.")
            else:
                packet = build_evidence(folder, self.config.max_evidence_chars)
                self._initialize()
                self.logger.task_logs[folder.name] = logs.parent
                context = EnvEvoContext(id=folder.name)
                decision = await self._critique(context, folder, packet, environments)
                _atomic_bytes(logs / "decision.json", _json_bytes(asdict(decision)))
                if decision.action == "unchanged":
                    result = EvolutionResult("unchanged", decision.reason)
                elif decision.action == "request_env":
                    result = EvolutionResult("requested", f"{decision.environment}: {decision.reason}")
                elif self.config.mode == "critique_only":
                    result = EvolutionResult("proposed", f"{decision.action} {decision.environment}: {decision.reason}")
                else:
                    env = decision.environment
                    before = (folder / "envs" / f"{env}.py").read_bytes()
                    sketch = environments[env]["sketch"]
                    judge_path = (self.config.judge_folder / f"{env}.json").resolve()
                    baseline_files = baseline_metadata[env]
                    research = self.config.research_folder / f"{env}.md"
                    report = research.read_text() if research.is_file() else ""
                    prior_admission = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
                    guidelines = prior_admission.get("guidelines") or sketch.get("guidelines") or []
                    if not isinstance(guidelines, list) or not all(isinstance(item, str) for item in guidelines):
                        guidelines = []
                    feedback = SCOPES[decision.action] + "\n" + json.dumps(asdict(decision), ensure_ascii=False)
                    with TemporaryDirectory(prefix="toolagent-envevo-") as temporary:
                        staging = Path(temporary)
                        accepted = await asyncio.to_thread(baseline_findings, folder, env, before, sketch, staging)
                        editor = self._editor(staging, logs)
                        candidate = await editor.revise(env_name=env, source=before, sketch=deepcopy(sketch),
                                                        feedback=feedback, staging_folder=staging,
                                                        research_report=report, guidelines=guidelines,
                                                        accepted_findings=accepted,
                                                        additive=decision.action == "extend")
                        validation = await asyncio.to_thread(validate_candidate, folder, env, before,
                                                             candidate, decision, staging, accepted)
                        _atomic_bytes(logs / "validation.json", _json_bytes(validation))
                        diff = difflib.unified_diff(before.decode().splitlines(True),
                                                   candidate.source.decode().splitlines(True),
                                                   fromfile=f"{env}:before", tofile=f"{env}:candidate")
                        (logs / "revision.diff").write_text("".join(diff), encoding="utf-8")
                        if validation["passed"] and not publish:
                            result = EvolutionResult("would_publish", decision.reason, [env],
                                                     _validation_summary(validation),
                                                     {env: {"before": _hash(before), "after": _hash(candidate.source)}})
                        elif validation["passed"]:
                            result = self._publish(folder, env, before, entries[env], baseline_files, candidate,
                                                   validation, decision.reason)
                        else:
                            result = EvolutionResult("rejected", validation.get("reason", "Candidate validation failed"),
                                                     validation=_validation_summary(validation))
        except (KeyboardInterrupt, asyncio.CancelledError, SystemExit):
            result = EvolutionResult("failed", "Environment evolution interrupted; no unvalidated edit published.")
            raise
        except Exception as exc:
            result = EvolutionResult("failed", f"{type(exc).__name__}: {exc}")
        finally:
            # A published result was saved transactionally by _publish. Persist
            # other outcomes before flushing traces; read-only modes write only their log folder.
            if publish and result.outcome != "published":
                try:
                    merge_run_metadata(folder, evolution=result.to_dict())
                except OSError:
                    logger.exception("Could not record the EnvEvo outcome in %s", folder)
            try:
                _atomic_bytes(logs / "result.json", _json_bytes(result.to_dict()))
            except OSError:
                logger.exception("Could not save EnvEvo result log for %s", folder)
            if self._initialized:
                try:
                    await self.dump_pending_logs("evolution")
                except Exception:
                    logger.exception("Could not flush EnvEvo agent logs for %s", folder)
                finally:
                    self.context_manager.close_session(folder.name)
        return result


__all__ = ["EnvEvo", "EnvEvoConfig", "EnvEvoContext", "EvolutionDecision", "EvolutionResult",
           "pending_receipt", "recover_pending_publication"]
