"""Environment evolution inside EnvGen: critique a saved batch, revise one shared environment, validate, publish.

A failing batch is diagnosed for defects; a batch whose graders all qualified may get a complexity edit.
Revisions reuse EnvGen's CodeAgent and checks and publish through the same library commit as admissions.
"""
from __future__ import annotations

import ast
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
from src.gen.artifacts import evolution_artifact, operation_folder
from src.gen.evidence import last_payload
from src.gen.patch import same_json
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from src.utils.provenance import run_id, run_record, utc_now
from src.utils.query_sample import load_query_sample
from src.utils.run_metadata import merge_run_metadata, read_run_metadata
from .checks import declared_effects
from .evidence import (_excerpt, _read, batch_blocks, build_evidence, cited_tools, environment_context, failure_sites,
                       reference_evidence, tool_methods, tool_refusals)
from .library import atomic_bytes, commit, json_bytes, pending_receipt, recover_pending_publication, sha256_bytes
from .consumers import _locks, capture_consumers, merge_consumer_receipts, validate_consumers
from .validation import (_ExecutedLines, _baseline_witness_problem, _manager, _witness, baseline_findings,
                         decompose_problem, regression_opening, revision_scope, scope_reached, validate_candidate,
                         witness_spec)

logger = logging.getLogger(__name__)


MODES = ("publish", "dry_run", "critique_only")
# Defect actions answer failure evidence; decompose deepens a batch that fully qualified.
DEFECT_ACTIONS = ("repair", "clarify", "extend", "request")
COMPLEXITY_ACTIONS = ("decompose",)
ACTIONS = DEFECT_ACTIONS + COMPLEXITY_ACTIONS
PRODUCTION_ACTIONS = ACTIONS
# Who a block is attributed to; unknown keeps uncertainty rather than forcing a guess
BLOCK_ATTRIBUTIONS = ("environment", "design", "seed", "solver", "grader", "infrastructure", "unknown")
MAX_DECOMPOSE_FAILURES = 2 # Per run and baseline source; repair evidence remains eligible
# Actions whose candidate is validated by a fail-before/pass-after witness; decompose derives its own from references
WITNESSED = ("repair", "extend")
SCOPES = {
    "repair": "Change only definitions named by regression.scope; declare new private helpers there too. "
              "Keep every tool, parameter, state schema and authoring permission. A scoped AUTHORING_POLICY "
              "may correct counter_offset (last-issued=0, next-free=1) only with a failing counter-state witness. "
              "Enforce record invariants in validate_authoring when it is in scope.",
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
    block_verdicts: dict = field(default_factory=dict) # Filled by the initial critique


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
    blocks: dict = field(default_factory=dict) # The critique's verdict on each batch block
    artifact_path: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _action_record(result: EvolutionResult, decision: EvolutionDecision, artifact_path: str) -> dict:
    summary = {key: getattr(decision, key) for key in ("action", "environment", "reason", "decompose")}
    summary["regression"] = {"scope": decision.regression.get("scope")} if decision.regression else None
    return {**{key: value for key, value in result.to_dict().items() if key not in ("actions", "blocks")},
            "environment": decision.environment, "decision": summary, "artifact_path": artifact_path}


def _aggregate_actions(records: list[dict]) -> EvolutionResult:
    """Keep successful publications even when another action fails."""
    if len(records) == 1:
        return EvolutionResult(**{key: value for key, value in records[0].items()
                                  if key in EvolutionResult.__dataclass_fields__ and key != "actions"},
                               actions=list(records))
    outcome = next(value for value in ("failed", "incomplete", "published", "would_publish", "proposed", "rejected", "unchanged")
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


def _citation_text(packet: dict, blocks: dict) -> str:
    """The evidence plus each block's untruncated detail, whose tracebacks and messages locate the failing code."""
    return json.dumps(packet, ensure_ascii=False) + "".join("\n" + block["detail"] for block in blocks.values())


def _cites(env: str, source: str, text: str) -> int:
    return len(cited_tools(env, source, text)) + len(failure_sites(env, source, text))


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
    return bool(phases) and (
        status.get("outcome") == "completed" or status.get("reason_code") == "batch_deadline"
    ) and all(phase.get("qualified") is True for phase in phases)


def _rejected_attempts(folder: Path, sources: dict[str, bytes]):
    """Read existing rejections once per scan, keeping only those of the same baseline source."""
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
    """Same-source failures, preferring the selected action and overlapping target bindings.

    ``environments`` maps each environment to its edit baseline; a bare collection uses the frozen copies."""
    def targets(value):
        if value.get("action") == "decompose":
            tools = (value.get("decompose") or {}).get("tools")
            return set(tools) if isinstance(tools, dict) else set()
        scope = (value.get("regression") or {}).get("scope")
        return {name for name in scope if isinstance(name, str)} if isinstance(scope, list) else set()

    sources = (dict(environments) if isinstance(environments, dict) else
               {env: (folder / "envs" / f"{env}.py").read_bytes() for env in environments})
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


def prior_publications(history: bytes | None, limit: int = 3) -> list[str]:
    """The latest published revisions of an environment, so a decision can keep to or knowingly reverse them.

    A revision's non-blocking review notes follow it: they name gaps the published edit left open."""
    try:
        revisions = json.loads(history).get("revisions", []) if history else []
    except (ValueError, AttributeError): # An unreadable history hides the context, not the environment
        logger.warning("Unreadable evolution history; prior publications omitted")
        return []
    return [f"{item.get('published_at', '')} {item.get('action')}: {_excerpt(item.get('reason', ''), 400)}"
            + (f" Open review notes: {_excerpt(' | '.join(item['review_notes']), 400)}" if item.get("review_notes") else "")
            for item in revisions[-limit:]]


def _baseline(folder: Path, environments: dict, env: str) -> bytes:
    """The source an edit starts from: the current shared one, else (bare inputs) the batch's frozen copy."""
    return environments.get(env, {}).get("baseline") or (folder / "envs" / f"{env}.py").read_bytes()


def _validation_summary(report: dict, path: str) -> dict:
    """Keep execution evidence in the task log, rather than copy it into metadata."""
    return {**{key: report[key] for key in ("passed", "checks", "reference_replays", "preservation_replays", "consumers", "failure_stage", "reason")
               if key in report},
            "path": path}


def local_regression(env, regression):
    """Only member-local calls, openings and assertions can replay without the triggering batch."""
    if (not regression or any(not call["tool"].startswith(env.lower() + "_")
            and not (call["tool"] == "author_apply_changes" and regression.get("authoring_member") == env)
            for call in regression["calls"])
            or set(regression.get("initial_state", {})) - {env}):
        return None
    try:
        witness_spec(regression, members=[env])
    except ValueError:
        return None
    return regression


def revision_metadata(env, prior, history_content, *, action, reason, before_sha256, after_sha256,
                      edit_id, report, validation, **context):
    """One append-only publication format for batch evolution and grade-driven repairs."""
    history = json.loads(history_content) if history_content else {"env_name": env, "revisions": prior.get("revisions", [])}
    if not isinstance(history, dict) or not isinstance(history.get("revisions", []), list):
        raise ValueError(f"Invalid evolution history for {env}; repair metadata before publishing")
    revision = {"action": action, "reason": reason, "published_at": utc_now(), "run_id": run_id(),
                "before_sha256": before_sha256, "after_sha256": after_sha256, "edit_id": edit_id,
                "report": str(report), "validation": validation, **context}
    history = {**history, "env_name": env, "revisions": [*history.get("revisions", []), revision]}
    judge = {**{key: value for key, value in prior.items() if key != "revisions"},
             "registered": True, "code_sha256": after_sha256, "validation": validation, "evolution_report": str(report)}
    return history, judge


def _witness_problem(folder: Path, env: str, baseline: bytes, regression: dict, action: str, *,
                     member_overrides=False) -> str:
    """Check the critique's witness on the edit baseline in an isolated world before asking Code to edit."""
    try:
        witness_spec(regression)
        with TemporaryDirectory(prefix="toolagent-witness-") as temporary:
            staging = Path(temporary)
            path = staging / "baseline.py"
            path.write_bytes(baseline)
            manager = _manager(folder, env, path, staging, "witness")
            executed = _ExecutedLines(path)
            try:
                initial = regression.get("initial_state", {})
                if member_overrides and isinstance(initial.get(env), dict):
                    # 新成员用例只写需要覆盖的顶层字段，存下完整开局供以后原样重放。
                    initial[env] = {**manager.default_world(env), **initial[env]}
                opening = regression_opening(manager, regression)
                executed.start()
                result = _witness(manager, regression, opening,
                                  repair_env=env if action == "repair" else None,
                                  extension_env=env if action == "extend" else None)
                executed.stop()
                if problem := _baseline_witness_problem(regression, result, action):
                    return problem
                # A witness that stops before the repair scope fails for another reason and cannot show the defect
                scope = regression.get("scope") if action == "repair" else None
                if scope and not result.get("constructor_error") and not scope_reached(baseline, scope, executed.hits):
                    return (f"The witness never runs the repair scope {scope} on the published "
                            "environment, so its failure is not this defect; its calls returned: "
                            + json.dumps(result["results"], ensure_ascii=False, default=str)[:3000]
                            + ". Fix the prerequisites so a call reaches the scoped code.")
                return ""
            finally:
                executed.stop()
                manager.shutdown()
    except Exception as exc:
        return f"The {action} witness cannot be checked on the edit baseline: {type(exc).__name__}: {exc}"


def _kept_assertions(prior: dict, corrected: dict) -> bool:
    """A correction keeps every assertion's target and expected value; its path may move, its call index only to
    follow the same call past an inserted prerequisite, and preserve assertions (which only add checks) may be appended."""
    before, after = prior.get("assertions") or [], corrected.get("assertions") or []
    calls = (prior.get("calls") or [], corrected.get("calls") or [])

    def fixed(item):
        return {key: value for key, value in item.items() if key not in ("path", "call")} if isinstance(item, dict) else item

    def same_call(old, new):
        if not isinstance(old, dict) or old.get("call") == new.get("call"):
            return True
        indices = old.get("call"), new.get("call")
        return (all(type(index) is int and 0 <= index < len(listed) for index, listed in zip(indices, calls))
                and same_json(calls[0][indices[0]], calls[1][indices[1]]))

    return (isinstance(after, list) and len(after) >= len(before)
            and all(same_json(fixed(old), fixed(new)) and same_call(old, new) for old, new in zip(before, after))
            and all(isinstance(item, dict) and item.get("preserve") is True for item in after[len(before):]))


def parse_review(raw) -> dict:
    """The findings decide: any blocking finding rejects, so a defect the reviewer names cannot publish as a note."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise ModelOutputValidationError("Review must contain valid JSON") from exc
    if not isinstance(raw, dict):
        raise ModelOutputValidationError("Review must be one JSON object")
    findings = raw.get("findings")
    # A blocking finding must cite what it rests on; a note's missing citation never costs an approval
    if (not isinstance(raw.get("reason"), str) or not raw["reason"].strip() or not isinstance(findings, list)
            or not all(isinstance(item, dict) and type(item.get("blocking")) is bool
                       and all(isinstance(item.get(key), str) and item[key].strip()
                               for key in (("claim", "cite") if item["blocking"] else ("claim",)))
                       for item in findings)):
        raise ModelOutputValidationError('Review needs a "reason" and findings of {"claim", "cite", "blocking": true|false}')
    blocking = any(item["blocking"] for item in findings)
    if blocking and raw.get("owner") not in ("critique", "code"):
        raise ModelOutputValidationError('A blocking finding needs "owner": "critique" or "code"')
    return {"verdict": "reject" if blocking else "approve", "owner": raw["owner"] if blocking else None,
            "findings": findings, "reason": raw["reason"]}


def _review_input(decision: EvolutionDecision, environment: dict, packet: dict, validation: dict, diff: str,
                  budget: int, folder: Path) -> dict:
    """The decision against the evidence it cites, the research, the diff, the witness and the behavior diff."""
    shown, regression = asdict(decision), decision.regression or {}
    if shown["regression"] and "initial_state" in shown["regression"]:
        shown["regression"]["initial_state"] = _excerpt(regression["initial_state"], budget // 12)
    cited = list(dict.fromkeys(item["path"] for item in decision.evidence))
    evidence = {}
    for path in cited:
        value = packet.get(path)
        if value is None:
            # Block attribution and decisions can cite original artifacts absent from the bounded packet.
            record, diagnostic = _read(folder / path)
            value = record if record is not None else diagnostic
        evidence[path] = _excerpt(value, budget // 6 // len(cited))
    observed = validation.get("regression") or {}
    witness = [{"assertion": item, "baseline": before, "candidate": after} for item, before, after in zip(
        regression.get("assertions", []), observed.get("baseline", {}).get("observed", []),
        observed.get("candidate", {}).get("observed", []))]
    return {"action": decision.action, "environment": decision.environment, "decision": shown,
            "evidence": evidence,
            # One complete original plus the complete diff avoids duplicating two sources, while retaining
            # unchanged callers, consumers, guards and schema constraints that a diff cannot show.
            "baseline_source": environment["source"], "sketch": environment["sketch"],
            "research": environment.get("research", ""),
            "guidelines": environment.get("guidelines", []),
            "shared_contracts": environment.get("shared_contracts", {}),
            "prior_publications": environment.get("publications", []),
            "diff": diff,
            "validation": {key: validation[key] for key in ("checks", "reference_replays", "baseline_drift", "decomposition", "consumers")
                           if key in validation},
            "witness": _excerpt(witness, budget // 10), "behavior": validation.get("behavior", {})}


def _batch_artifact(folder: Path, relative: str) -> bool:
    try:
        path = (folder / relative).resolve()
    except (OSError, ValueError):
        return False
    return path.is_relative_to(folder) and path.is_file() and not evolution_artifact(path.relative_to(folder))


def parse_decision(raw, folder: Path, environments, actions: tuple[str, ...], *,
                   previous: EvolutionDecision | None = None, scope_may_grow: bool = False, allow_authoring: bool = False) -> EvolutionDecision:
    """``environments`` names the supplied environments; a mapping also gives each one's edit baseline.

    ``scope_may_grow`` lets a correction of a review rejection add the sibling definitions a partial finding names."""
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
    if decision.regression is not None and "authoring_member" in decision.regression:
        if not allow_authoring or decision.action != "repair" or decision.regression["authoring_member"] != decision.environment:
            raise ModelOutputValidationError("Authoring calls require a scoped environment repair diagnosis")
    if decision.regression is not None and "scope" in decision.regression:
        scope = decision.regression["scope"]
        if not isinstance(scope, list) or not all(isinstance(name, str) and name.strip() for name in scope):
            raise ModelOutputValidationError("Regression scope must be a list of nonempty definition names")
    if decision.action == "unchanged":
        decision.environment = None
        decision.evidence = [item for item in decision.evidence if isinstance(item, dict)
                             and isinstance(item.get("path"), str) and _batch_artifact(folder, item["path"])]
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
        added_scope = set(corrected.get("scope") or []) - set(prior.get("scope") or [])
        # 编号约定可能在合法 Seed 触发后才暴露；只允许给原用例追加计数器终态断言。
        original = prior.get("assertions") or []
        assertions = corrected.get("assertions") or []
        extra = assertions[len(original):] if isinstance(assertions, list) else []
        counter_proof = (extra and allow_authoring and decision.action == "repair"
                         and prior.get("authoring_member") == corrected.get("authoring_member") == decision.environment
                         and "AUTHORING_POLICY" in (corrected.get("scope") or []) and added_scope <= {"AUTHORING_POLICY"}
                         and same_json(corrected.get("calls"), prior.get("calls"))
                         and same_json(assertions[:len(original)], original)
                         and all(isinstance(a, dict) and a.get("target") == "state" and type(a.get("equals")) is int
                                 for a in extra))
        if (not (counter_proof or (_kept_assertions(prior, corrected) and (not added_scope or scope_may_grow)))
                or not (corrected.get("initial_state") == "saved"
                        or same_json(corrected.get("initial_state"), prior.get("initial_state")))):
            raise ModelOutputValidationError('A validation correction may move an assertion\'s path, follow its call past an '
                                             'inserted prerequisite, or append preserve assertions, but cannot change '
                                             'other assertion fields, expand repair scope (unless answering a '
                                             'review), or replace the opening except with "saved"')
        # The defect is unchanged, so its diagnosis stays the published reason, not the correction's rationale
        decision.reason = previous.reason
    if decision.action == "request":
        if (not isinstance(decision.environment, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9]*", decision.environment)
                or decision.environment in environments):
            raise ModelOutputValidationError("request names a new CamelCase environment, not a supplied one")
    elif decision.environment not in environments:
        raise ModelOutputValidationError("Unsupported environment")
    if not decision.evidence or not decision.required_behavior or not decision.preserve:
        raise ModelOutputValidationError("Edit requires evidence, intended behavior, and preserved contracts")
    if not all(isinstance(item, dict) and isinstance(item.get("path"), str)
               and isinstance(item.get("detail"), str) and item["detail"].strip() for item in decision.evidence):
        raise ModelOutputValidationError("Evidence requires a batch-relative path and detail")
    # Citations of this prompt's own sections (environments.X.code, blocks.B1) are dropped, not retried:
    # the reviewer reads the source itself, and one batch artifact must still ground the decision.
    decision.evidence = [item for item in decision.evidence if _batch_artifact(folder, item["path"])]
    if not decision.evidence:
        raise ModelOutputValidationError("Evidence must cite at least one existing batch file (such as "
                                         "phase_0/construction.json or logs/QueryGen/<file>.json), not a prompt section")
    if decision.action in WITNESSED and not isinstance(decision.regression, dict):
        raise ModelOutputValidationError("Repair and extend require a declarative regression witness")
    if decision.action in WITNESSED:
        try:
            witness_spec(decision.regression)
        except ValueError as exc:
            raise ModelOutputValidationError(str(exc)) from exc
    if decision.action == "repair":
        try:
            baseline = (environments[decision.environment] if isinstance(environments, dict)
                        else (folder / "envs" / f"{decision.environment}.py").read_bytes())
            revision_scope(decision.environment, baseline, decision)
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
                        actions: tuple[str, ...], mode: str, *, sub_id: str = "CritiqueAgent") -> list[EvolutionDecision]:
        """Independent decisions, at most one per environment; a correction returns exactly one.

        The initial critique also attributes each batch block, kept in ``context.block_verdicts``.
        """
        # Every env keeps its tool index; cited envs share the source budget for the code they reach.
        found = await asyncio.to_thread(batch_blocks, folder) if mode == "defects" else {}
        text = _citation_text(packet, found)
        block_text = _citation_text({}, found)
        cited = {env: _cites(env, value["source"], text) for env, value in environments.items()}
        order = sorted(environments, key=lambda name: -cited[name])
        remaining, descriptions = self.config.max_evidence_chars, {}
        for position, env in enumerate(order):
            share = remaining // max(1, sum(cited[name] > 0 for name in order[position:]))
            sites = failure_sites(env, environments[env]["source"], block_text)
            bindings = list(sites)
            if sites:
                tree, _, methods = tool_methods(env, environments[env]["source"])
                # Use the context helper's recognized class, not the registered environment alias.
                owner = next((node.name for node in tree.body if isinstance(node, ast.ClassDef)
                              and any(method in node.body for method in methods.values())), "")
                bindings += [f"{owner}.{name}" for name in sites if name in methods]
            if context.previous_decision and context.previous_decision.environment == env:
                bindings.extend((context.previous_decision.regression or {}).get("scope") or [])
            descriptions[env] = environment_context(env, environments[env]["source"], environments[env]["sketch"],
                                                    text, share, environments[env].get("research", ""), bindings=bindings)
            descriptions[env]["actions"] = list(environments[env].get("actions", actions))
            descriptions[env]["guidelines"] = environments[env].get("guidelines") or environments[env]["sketch"].get("guidelines", [])
            descriptions[env]["shared_contracts"] = environments[env].get("shared_contracts", {})
            if changed := environments[env].get("changed_since_batch", False):
                descriptions[env]["changed_since_batch"] = True
            if (cited[env] or changed) and environments[env].get("publications"):
                descriptions[env]["prior_publications"] = environments[env]["publications"]
            remaining = max(0, remaining - len(json.dumps(descriptions[env], ensure_ascii=False)))
        rejections = earlier_rejections(folder, {env: _baseline(folder, environments, env) for env in descriptions})
        limit = 1 if context.previous_decision else self.config.max_evolve_actions
        # A correction answers one action's validation and re-judges no block
        blocks = {} if context.previous_decision else {
            key: {**block, "detail": _excerpt(block["detail"], 2400)} for key, block in found.items()}
        output = await self._run_stage(self.critique_agent, id=context.id, sub_id=sub_id,
                                       context=context, tags=("decision",), bare_json_tag="decision",
                                       build_prompt=lambda: json.dumps({"mode": mode, "actions": [*actions, "unchanged"],
                                                                      "max_actions": limit,
                                                                      "evidence": packet, "environments": descriptions,
                                                                      **({"blocks": blocks} if blocks else {}),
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
        wrapped = isinstance(raw, dict) and "decisions" in raw and set(raw) <= {"decisions", "blocks"}
        items, verdicts = (raw["decisions"], raw.get("blocks")) if wrapped else ([raw], None)
        if blocks and verdicts is None and isinstance(items, list): # Block verdicts misplaced inside a decision
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("blocks"), dict):
                    verdicts, items = item["blocks"], [{key: value for key, value in entry.items() if key != "blocks"}
                                                       if isinstance(entry, dict) else entry for entry in items]
                    break
        if blocks: # Coverage only: each block gets an attribution, which says nothing of its correctness
            if not isinstance(verdicts, dict) or set(verdicts) != set(blocks):
                raise ModelOutputValidationError(f'Wrap the decisions with "blocks": one verdict for each of '
                                                 f'{", ".join(blocks)}, no others')
            if bad := [key for key, value in verdicts.items() if not isinstance(value, str)
                       or value.partition(":")[0].strip() not in BLOCK_ATTRIBUTIONS or not value.partition(":")[2].strip()]:
                raise ModelOutputValidationError(f'Block verdicts {", ".join(bad)} must read "<attribution>: <reason>" '
                                                 f'with an attribution in {", ".join(BLOCK_ATTRIBUTIONS)}')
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
                raise ModelOutputValidationError(f"Decision {position}: {exc}; return the other decisions unchanged"
                                                 if len(items) > 1 else str(exc)) from exc
        targets = [decision.environment for decision in decisions if decision.action != "unchanged"]
        if len(set(targets)) != len(targets):
            raise ModelOutputValidationError("Parallel edits of one environment conflict; return at most one decision "
                                             "per environment, keeping its most important edit")
        context.block_verdicts = verdicts if blocks else {}
        return decisions

    async def _checked_decision(self, context: EvolveContext, folder: Path, environments: dict,
                                actions: tuple[str, ...], raw) -> EvolutionDecision:
        review = ((context.validation_feedback or {}).get("validation") or {}).get("failure_stage") == "review"
        decision = parse_decision(raw, folder, {env: _baseline(folder, environments, env) for env in environments},
                                  actions, previous=context.previous_decision, scope_may_grow=review)
        available = environments.get(decision.environment, {}).get("actions", actions)
        if decision.action != "unchanged" and decision.action not in available:
            raise ModelOutputValidationError(f"{decision.action} is unavailable for {decision.environment}; "
                                             f"choose one of its allowed actions: {[*available, 'unchanged']}")
        if decision.regression and decision.regression.get("initial_state") == "saved":
            decision.regression["initial_state"] = saved_world(folder)
        if decision.action in WITNESSED:
            before = _baseline(folder, environments, decision.environment)
            if problem := await asyncio.to_thread(_witness_problem, folder, decision.environment, before,
                                                  decision.regression, decision.action):
                raise ModelOutputValidationError(
                    f"{problem}\nCorrect the declarative witness, not the environment's fixtures or defaults. "
                    'For batch-derived records use initial_state: "saved", or supply their authentic state. '
                    "Keep the repair scope tied to the demonstrated defect; choose unchanged if unsupported.")
        if decision.action == "decompose":
            before = _baseline(folder, environments, decision.environment)
            writers = declared_effects(environments[decision.environment]["sketch"])
            if not (folder / "lifecycle.json").is_file():
                raise ModelOutputValidationError("No saved reference is available for decomposition")
            try:
                load_query_sample(folder)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ModelOutputValidationError(f"Decomposition cannot be checked on this batch: {exc}") from exc
            if problem := await asyncio.to_thread(decompose_problem, folder, decision.environment, before,
                                                  decision.decompose, writers):
                raise ModelOutputValidationError(
                    f"{problem}\nCorrect the decomposition using the baseline source and saved references; "
                    "include public bypasses in the decomposition or choose unchanged. "
                    "Do not change fixtures or defaults to make it applicable.")
        return decision

    async def _review(self, context: EvolveContext, review: dict, *, sub_id: str) -> dict:
        """Load an independently blocking reviewer even when ordinary evolution disables review."""
        if not hasattr(self, "review_agent"):
            from agents import Agent
            from .prompts import EDIT_REVIEW_PROMPT
            from .profiles import render_profile_prompt
            self.review_agent = Agent(name="ReviewAgent",
                model=self._load_model(self.config.model_alias("review"), replay_reasoning=False),
                model_settings=self.agent_model_settings("review"),
                instructions=render_profile_prompt(EDIT_REVIEW_PROMPT, self.config, "maintenance"))
        return await self._review_stage(context, review, sub_id=sub_id)

    @retry("review_agent", fresh_session=True)
    async def _review_stage(self, context: EvolveContext, review: dict, *, sub_id: str) -> dict:
        """Approve or reject one validated edit; a reject names its owner and cited findings."""
        output = await self._run_stage(self.review_agent, id=context.id, sub_id=sub_id, context=context,
                                       tags=("review",), bare_json_tag="review",
                                       build_prompt=lambda: json.dumps(review, ensure_ascii=False))
        return parse_review(last_payload(output["review"]))

    def _publish_revision(self, folder: Path, env: str, before: bytes, entry: dict, baseline_files: dict,
                          candidate, report: dict, decision: EvolutionDecision, *,
                          consumer_snapshot, consumer_validation, logs: Path | None = None,
                          previous: list[dict] = (), attempts: list[dict] = ()) -> EvolutionResult:
        config = self.config
        logs = logs or folder / "logs/EnvEvo"
        artifact = _artifact_path(folder, logs)
        summary = _validation_summary(report, f"{artifact}/validation.json")
        source_path = Path(entry["path"]).resolve()
        sketch_path = (config.sketch_folder / f"{env}.json").resolve()
        judge_path = (config.judge_folder / f"{env}.json").resolve()
        history_path = self._evolution_path(env).resolve()
        edit_id = uuid4().hex
        result = EvolutionResult("published", decision.reason, decision.action, [env], summary,
                                 {env: {"before": sha256_bytes(before), "after": sha256_bytes(candidate.source)}}, edit_id)
        # Keep admissions/current validation separate from the append-only publication history.
        # Existing libraries migrate their judge revisions only on a successful publication.
        prior = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
        report_path = operation_folder(config, "environments", env, edit_id) / "evolve.json"
        notes = [item["claim"] for item in (report.get("review") or {}).get("findings", [])]
        history, judge = revision_metadata(env, prior, baseline_files[history_path],
            action=decision.action, reason=decision.reason, before_sha256=sha256_bytes(before),
            after_sha256=sha256_bytes(candidate.source), edit_id=edit_id, report=report_path, validation=summary,
            trigger_batch=folder.name, trigger_batch_path=str(folder), artifact_path=artifact,
            **({"review_notes": notes} if notes else {}),
            **({"regression": regression} if (regression := local_regression(env, decision.regression)) else {}))
        publication_report = {**result.to_dict(), "operation_id": edit_id, "run_id": run_id(),
                              "batch": str(folder), "artifact_path": artifact, "attempts": list(attempts)}
        run_path = folder / "run.json"
        current = {**_action_record(result, decision, artifact), "attempts": list(attempts)}
        metadata = read_run_metadata(folder)
        run_record = {**metadata, "evolution": {
            **_aggregate_actions([*previous, current]).to_dict(),
            "blocks": (metadata.get("evolution") or {}).get("blocks", {}),
        }}
        files = {source_path: candidate.source, sketch_path: json_bytes(candidate.sketch),
                 judge_path: json_bytes(judge), history_path: json_bytes(history),
                 report_path: json_bytes(publication_report), run_path: json_bytes(run_record)}

        def stale(registry: dict) -> str:
            # Independent writes survive; changed members and verified peers must match the captured version.
            if (registry.get(env) != entry or not source_path.is_file() or source_path.read_bytes() != before
                    or any((path.read_bytes() if path.is_file() else None) != value
                           for path, value in baseline_files.items())):
                return f"Stale edit: {env} changed in the shared library during revision"
            return merge_consumer_receipts(config, consumer_snapshot, consumer_validation, files)

        refusal = commit(
            config.tool_folder, config.environment_config_path,
            files,
            lambda registry: {**registry, env: {**entry, "code_sha256": sha256_bytes(candidate.source),
                                                "run_id": run_id(), "admitted_at": utc_now()}},
            guard=stale, batch_folder=folder, edit_id=edit_id,
            ecosystem_config_path=config.ecosystem_config_path,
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

    def _shared_environments(self, folder: Path):
        with _locks(self.config):
            return self._shared_environments_locked(folder)

    def _shared_environments_locked(self, folder: Path):
        """This batch's shared environments, each with its current shared source as the edit baseline.

        A revision published while the batch ran makes that revision the baseline (``changed_since_batch``);
        excluding the environment instead hid it from half the critiques of a parallel run."""
        registry = json.loads(self.config.environment_config_path.resolve().read_bytes())
        from .grade import shared_contracts
        environments, entries, baseline = {}, {}, {}
        for snapshot in sorted((folder / "envs").glob("*.py")):
            env = snapshot.stem
            if env not in registry or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", env):
                continue
            source = Path(registry[env]["path"])
            sketch = self.config.sketch_folder / f"{env}.json"
            if (source.resolve().parent != self.config.tool_folder.resolve() or not source.is_file()
                    or not sketch.is_file()):
                continue
            current = source.read_bytes()
            if registry[env].get("code_sha256") and sha256_bytes(current) != registry[env]["code_sha256"]:
                raise ValueError(f"Registered environment {env} differs from its published source hash")
            sketch_bytes = sketch.read_bytes()
            judge = (self.config.judge_folder / f"{env}.json").resolve()
            history = self._evolution_path(env).resolve()
            entries[env] = deepcopy(registry[env])
            baseline[env] = {sketch.resolve(): sketch_bytes, judge: judge.read_bytes() if judge.is_file() else None,
                             history: history.read_bytes() if history.is_file() else None}
            research = self.config.research_folder / f"{env}.md"
            baseline[env][research.resolve()] = research.read_bytes() if research.is_file() else None
            environments[env] = {"source": current.decode("utf-8"), "baseline": current, "sketch": json.loads(sketch_bytes),
                                 "research": baseline[env][research.resolve()].decode() if baseline[env][research.resolve()] else "",
                                 "shared_contracts": shared_contracts(self.config, env),
                                 "guidelines": (json.loads(baseline[env][judge]).get("guidelines", [])
                                                if baseline[env][judge] else []),
                                 "publications": prior_publications(baseline[env][history]),
                                 **({"changed_since_batch": True} if current != snapshot.read_bytes() else {})}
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
        config = replace(self.config, evolve=False, expected_name=env,
                         environment_guidance="\n\n".join(filter(None, (self.config.environment_guidance, guidance))),
                         log_folder=self.logger.log_folder / "requests" / env)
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
                                   packet: dict | None = None, resume_review: Path | None = None) -> EvolutionResult:
        env = decision.environment
        before = _baseline(folder, environments, env)
        artifact = _artifact_path(folder, logs)
        sketch = environments[env]["sketch"]
        baseline_files = baseline_metadata[env]
        judge_path = (self.config.judge_folder / f"{env}.json").resolve()
        research = environments[env].get("research", "")
        prior_admission = json.loads(baseline_files[judge_path]) if baseline_files[judge_path] else {}
        guidelines = prior_admission.get("guidelines") or sketch.get("guidelines") or []
        if not isinstance(guidelines, list) or not all(isinstance(item, str) for item in guidelines):
            guidelines = []
        feedback = SCOPES[decision.action] + "\n" + json.dumps(asdict(decision), ensure_ascii=False)
        if environments[env].get("shared_contracts"):
            feedback += "\nFrozen shared business contracts:\n" + json.dumps(
                environments[env]["shared_contracts"], ensure_ascii=False)
        if rejected := earlier_rejections(folder, {env: before}, decision=decision).get(env):
            feedback += "\nEarlier revisions of this environment were rejected; avoid their causes:\n" + "\n".join(
                f"- {reason}" for reason in rejected)
        working_copy = None
        if (decision.action == "repair" and attempts and validation_feedback
                and validation_feedback.get("validation", {}).get("checks", {}).get("runtime") == "passed"):
            last = folder / attempts[-1]["artifact_path"]
            if (last / "candidate.py").is_file() and (last / "baseline.py").read_bytes() == before:
                # 在刚刚实测过的候选上改；冻结的已发布源码仍负责契约、差异、回放和最终发布。
                working_copy = (last / "candidate.py").read_bytes()
                validation_feedback = {k: v for k, v in validation_feedback.items() if k != "revision_diff"}
        if validation_feedback:
            feedback += ("\nPrevious validation failed. Correct the implementation against the same intended behavior; "
                         "do not weaken the witness or preserved contracts.\n"
                         + json.dumps(validation_feedback, ensure_ascii=False))
        history_path = self._evolution_path(env).resolve()
        # Unmigrated libraries still keep published witnesses in the admission record.
        history = (json.loads(baseline_files.get(history_path) or b"null")
                   or {"revisions": prior_admission.get("revisions", [])})
        # Saved-reference reconstruction does not replace published public witnesses.
        regressions = [row["regression"] for row in history.get("revisions", []) if row.get("regression")]
        consumer_snapshot = await asyncio.to_thread(capture_consumers, self.config, [env])
        contracts = environments[env].get("shared_contracts")
        if contracts is not None and consumer_snapshot.dependencies != contracts:
            reason = f"Stale edit: {env}'s shared business contract changed before consumer capture"
            validation = {"passed": False, "failure_stage": "stale", "reason": reason}
            atomic_bytes(logs / "validation.json", json_bytes(validation))
            return EvolutionResult("rejected", reason, decision.action,
                                   validation=_validation_summary(validation, f"{artifact}/validation.json"))
        source_path = Path(entries[env]["path"]).resolve()
        if (consumer_snapshot.entries.get(env) != entries[env] or consumer_snapshot.files.get(source_path) != before
                or any(consumer_snapshot.files.get(path) != content for path, content in baseline_files.items())):
            reason = f"Stale edit: {env} changed before consumer capture"
            validation = {"passed": False, "failure_stage": "stale", "reason": reason}
            atomic_bytes(logs / "validation.json", json_bytes(validation))
            return EvolutionResult("rejected", reason, decision.action,
                                   validation=_validation_summary(validation, f"{artifact}/validation.json"))
        with TemporaryDirectory(prefix="toolagent-envevo-") as temporary:
            staging = Path(temporary)
            accepted = await asyncio.to_thread(baseline_findings, folder, env, before, sketch, staging)
            if resume_review is None:
                candidate = await self.revise(env_name=env, source=before, sketch=deepcopy(sketch), feedback=feedback,
                                              starting_source=working_copy,
                                              staging_folder=staging,
                                              research_report=research,
                                              guidelines=guidelines, accepted_findings=accepted,
                                              additive=decision.action in ("extend", "decompose"),
                                              scope=revision_scope(env, before, decision), scope_exact=decision.action == "repair")
            else:
                from . import CandidateRevision
                prior = json.loads((resume_review / "validation.json").read_bytes())
                if (not self.config.evolve_review or prior.get("failure_stage") != "review"
                        or prior.get("incomplete") is not True or prior.get("review")):
                    raise ValueError("Only an interrupted independent review can resume a saved candidate")
                if (resume_review / "baseline.py").read_bytes() != before:
                    raise ValueError("The published baseline for this saved revision has changed")
                source = (resume_review / "candidate.py").read_bytes()
                admission = json.loads((resume_review / "admission.json").read_bytes())
                if admission.get("env_name") != env or admission.get("code_sha256") != sha256_bytes(source):
                    raise ValueError("The saved candidate does not match its native admission")
                candidate = CandidateRevision(env, source, json.loads((resume_review / "candidate_sketch.json").read_bytes()), admission)
            for filename, value in (("baseline.py", before), ("candidate.py", candidate.source),
                                    ("candidate_sketch.json", json_bytes(candidate.sketch)),
                                    ("admission.json", json_bytes(candidate.admission))):
                atomic_bytes(logs / filename, value)
            validation = await asyncio.to_thread(validate_candidate, folder, env, before, candidate, decision,
                                                 staging, accepted, regressions=regressions)
        diff = "".join(difflib.unified_diff(before.decode().splitlines(True), candidate.source.decode().splitlines(True),
                                            fromfile=f"{env}:before", tofile=f"{env}:candidate"))
        # Keep candidate evidence even if a dependent audit or the independent review cannot finish.
        atomic_bytes(logs / "validation.json", json_bytes(validation))
        atomic_bytes(logs / "revision.diff", diff.encode("utf-8"))
        consumer_validation = None
        if validation["passed"]:
            consumer_validation = await validate_consumers(self, consumer_snapshot,
                {env: {"source": candidate.source, "sketch": candidate.sketch, "admission": candidate.admission}},
                logs / "consumers")
            from src.gen.artifacts import audit_reference
            validation["consumers"] = {"passed": consumer_validation["passed"],
                "reason": consumer_validation["reason"], "members": consumer_validation["members"],
                "scopes": {name: {key: audit_reference(row[key]) for key in ("audit", "regressions") if key in row}
                           for name, row in consumer_validation["consumers"].items()}}
            if not consumer_validation["passed"]:
                validation.update(passed=False, failure_stage="consumers", reason=consumer_validation["reason"],
                                  incomplete=consumer_validation.get("incomplete", False))
        review_required = validation["passed"] and self.config.evolve_review
        if review_required:
            validation.update(passed=False, failure_stage="review", reason="Review did not finish")
        # Persist the candidate evidence before a model/provider failure can discard the private runtime.
        atomic_bytes(logs / "validation.json", json_bytes(validation))
        if review_required:
            # The checks prove the edit meets its own witness; the reviewer judges whether the witness and edit are right
            try:
                review_input = await asyncio.to_thread(_review_input, decision, environments[env], packet or {},
                                                       validation, diff, self.config.max_evidence_chars, folder)
                review_input["guidelines"] = guidelines
                review_input["verified_consumers"] = {name: deepcopy(spec["handoff_validation"])
                                                    for name, spec in consumer_snapshot.consumers.items()}
                review = await self._review(EvolveContext(folder.name), review_input,
                    sub_id=f"ReviewAgent:{_artifact_path(folder, logs)}")
                validation["review"] = review
                if review["verdict"] == "reject":
                    validation["reason"] = f"Review rejected the edit ({review['owner']}): {review['reason']}"
                else:
                    validation["passed"] = True
                    validation.pop("failure_stage")
                    validation.pop("reason")
            except Exception as exc:
                validation["reason"] = f"Review failed: {type(exc).__name__}: {exc}"
                validation["incomplete"] = True
            finally:
                atomic_bytes(logs / "validation.json", json_bytes(validation))
        source_hashes = {env: {"before": sha256_bytes(before), "after": sha256_bytes(candidate.source)}}
        if not validation["passed"]:
            incomplete = validation.get("incomplete")
            return EvolutionResult("incomplete" if incomplete else "rejected",
                                   validation.get("reason", "Candidate validation failed"),
                                   decision.action, validation=_validation_summary(validation, f"{artifact}/validation.json"),
                                   source_hashes=source_hashes)
        if self.config.evolve_mode != "publish":
            def current():
                proposed = {Path(entries[env]["path"]).resolve(): candidate.source,
                            (self.config.sketch_folder / f"{env}.json").resolve(): json_bytes(candidate.sketch)}
                with _locks(self.config):
                    return merge_consumer_receipts(self.config, consumer_snapshot, consumer_validation, proposed)

            if refusal := await asyncio.to_thread(current):
                validation.update(passed=False, failure_stage="stale", reason=refusal)
                atomic_bytes(logs / "validation.json", json_bytes(validation))
                return EvolutionResult("rejected", refusal, decision.action,
                    validation=_validation_summary(validation, f"{artifact}/validation.json"), source_hashes=source_hashes)
            return EvolutionResult("would_publish", decision.reason, decision.action, [env],
                                   _validation_summary(validation, f"{artifact}/validation.json"), source_hashes)
        current_attempt = {"artifact_path": _artifact_path(folder, logs), "outcome": "published", "reason": decision.reason}
        return self._publish_revision(folder, env, before, entries[env], baseline_files, candidate, validation, decision,
                                      logs=logs, previous=previous, attempts=[*attempts, current_attempt],
                                      consumer_snapshot=consumer_snapshot, consumer_validation=consumer_validation)

    async def _run_actions(self, folder: Path, logs: Path, packet: dict, environments: dict, entries: dict,
                           baseline_metadata: dict, actions: tuple[str, ...], mode: str,
                           records: list[dict], *, context: EvolveContext | None = None) -> EvolutionResult:
        """One critique; its independent decisions run in parallel. ``records`` collects each finished action."""
        try:
            context = context or EvolveContext(folder.name)
            decisions = await self._critique(context, folder, packet, environments, actions, mode)
        except ModelOutputError as exc:
            return EvolutionResult("incomplete", f"The critique produced no valid decision: {exc}"[:500])
        atomic_bytes(logs / "decision.json", json_bytes(
            asdict(decisions[0]) if len(decisions) == 1 else [asdict(decision) for decision in decisions]))
        if self.config.evolve_mode == "publish":
            merge_run_metadata(folder, evolution={**(read_run_metadata(folder).get("evolution") or {}),
                                                  "blocks": context.block_verdicts})
        edits = [decision for decision in decisions if decision.action != "unchanged"]
        if not edits: # {"decisions": []} carries its reasoning in the block verdicts
            reason = (decisions[0].reason if decisions else
                      "; ".join(f"{key} {value}" for key, value in context.block_verdicts.items()) or "The critique chose no edit.")
            return EvolutionResult("unchanged", reason, blocks=context.block_verdicts)
        # Commits run synchronously on this event loop, so each one records every action finished before it.
        results = await asyncio.gather(*(
            self._run_action(index, decision, folder, logs, packet, environments, entries, baseline_metadata,
                             actions, mode, records)
            for index, decision in enumerate(edits)), return_exceptions=True)
        records.sort(key=lambda record: record["artifact_path"])
        if error := next((item for item in results if isinstance(item, BaseException)), None):
            raise error
        result = _aggregate_actions(records)
        result.blocks = context.block_verdicts
        return result

    async def _run_action(self, index: int, decision: EvolutionDecision, folder: Path, logs: Path, packet: dict,
                          environments: dict, entries: dict, baseline_metadata: dict, actions: tuple[str, ...],
                          mode: str, records: list[dict], *, correct=None) -> None:
        """Run one decision with bounded corrections of its failed validation.

        ``correct(feedback, decision)`` returns the corrected decision; by default the critique answers."""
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
                    [corrected] = await (correct(feedback, decision) if correct else self._critique(
                        EvolveContext(folder.name, feedback, decision), folder, packet,
                        environments, actions, mode, sub_id=f"CritiqueAgent-{index}"))
                except (ModelOutputError, ModelOutputValidationError) as exc:
                    outcome = EvolutionResult("incomplete", f"The correction produced no valid decision: {exc}"[:500],
                                              decision.action)
                    current = replace(current, outcome="incomplete", reason=outcome.reason)
                else:
                    if corrected.action == "unchanged":
                        atomic_bytes(attempt_logs / "decision.json", json_bytes(asdict(corrected)))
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
                            previous=records, attempts=attempts, validation_feedback=feedback,
                            packet=packet)
                except Exception as exc:
                    logger.exception("Evolution action %d failed for %s", index, folder)
                    outcome = EvolutionResult("failed", f"{type(exc).__name__}: {exc}", decision.action)
                current = outcome # A failed correction keeps the validation rejection it answered
            attempts.append({"artifact_path": _artifact_path(folder, attempt_logs),
                             "outcome": outcome.outcome, "reason": outcome.reason})
            _save_result(attempt_logs, outcome.to_dict())
            # Only a failed validation can be corrected; withdrawals, stale snapshots and failed builds cannot.
            if (outcome is not current or current.outcome != "rejected"
                    or current.validation.get("passed") is not False
                    or current.validation.get("failure_stage") == "stale"
                    or attempt == self.config.max_evolve_repairs):
                break
            prior = asdict(decision)
            if prior.get("regression"):
                prior["regression"].pop("initial_state", None) # Inherited by parse_decision; too large to resend
            report, diff = attempt_logs / "validation.json", attempt_logs / "revision.diff"
            validation = json.loads(report.read_text()) if report.is_file() else {}
            feedback = {"previous_decision": prior, "reason": current.reason,
                        "validation": {key: validation[key] for key in ("checks", "failure_stage", "reason", "review", "owner")
                                       if key in validation},
                        "regression": {name: _excerpt(value, self.config.max_evidence_chars // 6)
                                       for name, value in validation.get("regression", {}).items()},
                        "revision_diff": _excerpt(diff.read_text(), self.config.max_evidence_chars // 6)
                                         if diff.is_file() else ""}
        record = {**_action_record(current, decision, artifact), "attempts": attempts}
        records.append(record)
        _save_result(action_logs, record)
        if self.config.evolve_mode == "publish": # Checkpoint for recovery while other actions still run
            merge_run_metadata(folder, evolution={
                **_aggregate_actions(records).to_dict(),
                "blocks": (read_run_metadata(folder).get("evolution") or {}).get("blocks", {}),
            })

    async def evolve(self, batch_folder: str | Path) -> EvolutionResult:
        """Callers decide whether evolution is enabled; this always examines the folder."""
        folder = Path(batch_folder).resolve()
        if not folder.is_dir():
            raise ValueError("Evolution requires an existing batch folder")
        operation_id = uuid4().hex
        logs = folder / "reports" / "environments" / operation_id
        logs.mkdir(parents=True, exist_ok=True)
        agent_logs = Path(self.config.log_folder) / operation_id
        self.logger.log_folder = agent_logs
        self.logger.task_logs[folder.name], self.logger.stage = agent_logs.parent, agent_logs.name
        atomic_bytes(logs / "operation.json", json_bytes({
            **run_record(), "operation_id": operation_id, "run_id": run_id(), "mode": self.config.evolve_mode,
            "batch": str(folder), "log_folder": str(agent_logs), "started_at": utc_now(),
            "config": asdict(self.config),
        }))
        publish = self.config.evolve_mode == "publish"
        result = EvolutionResult("failed", "Environment evolution did not finish.")
        context = EvolveContext(folder.name)
        records: list[dict] = []
        try:
            if publish:
                recover_pending_publication(self.config.environment_config_path, self.config.tool_folder)
            elif pending_receipt(self.config.tool_folder).exists():
                raise RuntimeError("An interrupted publication is pending; recover it before a read-only run")
            if active_attempt(folder):
                raise ValueError("Cannot evolve from an active or interrupted generation attempt")
            clean = clean_batch(folder)
            # A clean batch's references may have worked around a tool refusal, so it can show a defect too;
            # a failed batch's excerpt rows miss most of them
            refusals = await asyncio.to_thread(tool_refusals, folder)
            allowed = (COMPLEXITY_ACTIONS + (("repair", "extend") if refusals else ())) if clean else DEFECT_ACTIONS
            actions = tuple(action for action in allowed if action in self.config.evolve_actions)
            timed_out = read_run_metadata(folder).get("generation_outcome") == "timeout"
            environments, entries, baseline_metadata = self._shared_environments(folder)
            # One decomposition per environment per run; later failure evidence may still justify a repair.
            done = [env for env in environments if clean and self._decomposed_this_run(env)]
            exhausted = []
            if "decompose" in actions and not timed_out:
                for env, details in environments.items():
                    if publish and env not in done:
                        if decompose_failures(folder, env, details["baseline"]) >= MAX_DECOMPOSE_FAILURES:
                            exhausted.append(env)
                    details["actions"] = tuple(action for action in actions
                                               if action != "decompose" or (env not in done and env not in exhausted))
                actions = tuple(action for action in actions if any(action in details["actions"] for details in environments.values()))
            if timed_out:
                result = EvolutionResult("unchanged", "The batch hit its time limit; unfinished work is no environment evidence.")
            elif not environments:
                result = EvolutionResult("unchanged", "No environment of this batch is a shared environment with a sketch.")
            elif not actions:
                result = EvolutionResult("unchanged", f"Already decomposed in this run: {', '.join(done)}."
                                         if done else f"Decomposition rejected twice for this source in this run: {', '.join(exhausted)}."
                                         if exhausted else "The batch completed with every grader qualified; no failure evidence to diagnose."
                                         if clean else "No evolution action is enabled for this batch.")
            else:
                budget = self.config.max_evidence_chars
                listed = {path: "Env tool refusal evidence from this batch:\n" + lines
                          for path, lines in refusals.items()}
                reserve = min(budget // 6, sum(map(len, listed.values())))
                packet = (reference_evidence if clean else build_evidence)(folder, budget - reserve)
                # Digest excerpts share the reserve; path labels and JSON escaping add envelope overhead.
                packet.update((path, (packet[path] + "\n\n" if path in packet else "") + _excerpt(text, reserve // len(listed)))
                              for path, text in listed.items())
                if publish: # Replace an earlier pass's record, so recovery never inherits its actions
                    merge_run_metadata(folder, evolution=result.to_dict())
                result = await self._run_actions(folder, logs, packet, environments, entries, baseline_metadata,
                                                 actions, "complexity" if clean else "defects", records, context=context)
        except (KeyboardInterrupt, asyncio.CancelledError, SystemExit):
            result = _failure("Environment evolution interrupted; no unvalidated edit published.", records)
            raise
        except Exception as exc:
            result = _failure(f"{type(exc).__name__}: {exc}", records)
        finally:
            result.blocks = context.block_verdicts
            result.artifact_path = _artifact_path(folder, logs)
            # Publication is transactional; read-only modes only add reports and raw logs.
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
