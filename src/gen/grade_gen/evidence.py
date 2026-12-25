"""Adapt verified execution evidence to GradeGen."""
from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from dataclasses import asdict, dataclass, field, is_dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen import GradeGenContext
from src.gen.evidence import normalize_trajectory, render_state_diff
from src.gen.grade_gen.bindings import answer_fact_checks
from src.gen.grade_gen.state import _resolve_edit, select_evidence_envs, trial_key
from src.tools.tool_manager import ToolManager
from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_schema import (LEGACY_SCHEMA_EXPORTER_VERSION, SCHEMA_EXPORTER_VERSION,
                                   validate_schema_exporter_version)
from src.tools.tool_template import render_tools
from src.utils.hashing import sha256_json
from src.utils.decorator import ModelOutputError, provider_failure_kind
from src.gen.query_gen.query import Task, Attempt, render_ladder, render_turns
from src.gen.lifecycle.runtime import render_materialized_boundary

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


def qualification_evidence_digest(task: Task | dict) -> str:
    """Hash the reviewed execution evidence without derived grader reports."""
    value = asdict(task) if is_dataclass(task) else task
    construction = value.get("construction") or {}

    def attempt_payload(attempt: dict | None) -> dict | None:
        if not isinstance(attempt, dict):
            return None
        return {
            key: attempt.get(key)
            for key in (
                "trajectory",
                "final_state",
                "state_diff",
                "termination_reason",
                "judge",
            )
        }

    return sha256_json({
        "evidence": construction.get("evidence"),
        "tool_calls": construction.get("tool_calls"),
        "judges": construction.get("judges"),
        "reference": attempt_payload(value.get("reference")),
        "cases": construction.get("cases"),
        **({"audit_cases": construction["audit_cases"]} if "audit_cases" in construction else {}),
        "noop_check_results": construction.get("noop_check_results"),
        **({"noop_evidence": construction["noop_evidence"]} if "noop_evidence" in construction else {}),
        "calibration_indices": value.get("grade_calibration_indices"),
        "heldout_indices": value.get("grade_heldout_indices"),
    })


EVIDENCE_PROTOCOLS = {1: qualification_evidence_digest}
EVIDENCE_PROTOCOL_VERSION = 1
LEGACY_EVIDENCE_PROTOCOL_VERSION = 1
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class QualificationProblem:
    """Why a saved receipt cannot admit its task; `code` is the stable reason string."""
    code: str
    category: str
    details: dict = field(default_factory=dict)

    def diagnostic(self) -> dict:
        return {"category": self.category, "code": self.code, **self.details}


def _missing(component: str) -> QualificationProblem:
    return QualificationProblem("missing_" + component, "receipt_missing", {"component": component})


def qualification_diagnosis(task: dict) -> QualificationProblem | None:
    """Verify a saved receipt against its persisted grader, contract and evidence."""
    try:
        task_schema_exporter_version(task)
    except ValueError:
        return QualificationProblem("invalid_schema_exporter_version", "unsupported_protocol_version",
                                    {"component": "schema_exporter_version"})
    construction = task.get("construction") or {}
    declared = "evidence_protocol_version" in construction
    protocol = construction.get("evidence_protocol_version", LEGACY_EVIDENCE_PROTOCOL_VERSION)
    if type(protocol) is not int or protocol not in EVIDENCE_PROTOCOLS:
        return QualificationProblem("unsupported_evidence_protocol_version", "unsupported_protocol_version",
                                    {"component": "evidence_protocol_version", "evidence_protocol_version": protocol})
    receipt = construction.get("qualification") or {}
    if receipt.get("status") != "qualified":
        return _missing("qualification")
    source = task.get("grade_fcn")
    if not isinstance(source, str) or not source.strip():
        return _missing("grade_fcn")
    for name in ("spec", "grade_spec"):
        if not isinstance(task.get(name), dict) or not task[name]:
            return _missing(name)
    stored_input = construction.get("input_identity") or {}
    if not isinstance(stored_input, dict) or not stored_input.get("digest"):
        return _missing("input_identity")
    if stored_input.get("algorithm") != "sha256" or stored_input.get("version", 1) not in (1, 2):
        return QualificationProblem("invalid_input_identity", "receipt_incompatible", {"component": "input_identity"})
    expected = {
        "grade_fcn_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": EVIDENCE_PROTOCOLS[protocol](task),
        "input_sha256": stored_input["digest"],
    }
    for name, digest in expected.items():
        stored = receipt.get(name)
        if not stored:
            return _missing(name)
        if name != "evidence_sha256":
            if stored != digest:
                return QualificationProblem("stale_" + name, "receipt_stale", {"component": name})
        elif not declared:
            if stored != digest:
                return QualificationProblem("stale_evidence_sha256", "legacy_evidence_mismatch", {
                    "component": name, "evidence_protocol_version": None, "cause": "unknown"})
        elif not isinstance(stored, str) or not _SHA256.fullmatch(stored):
            return QualificationProblem("incompatible_evidence_sha256", "receipt_incompatible", {
                "component": name, "evidence_protocol_version": protocol})
        elif stored != digest:
            return QualificationProblem("stale_evidence_sha256", "evidence_content_drift", {
                "component": name, "evidence_protocol_version": protocol})
    for group in ("cases", "audit_cases"):
        for trial in construction.get(group) or []:
            if trial.get("request_satisfied") is True and trial.get("judge_decision") is False:
                return QualificationProblem("overrestrictive_contract", "contract_rejected",
                                            {"component": group, "case_id": trial.get("id")})
    return None


def qualification_problem(task: dict) -> str | None:
    """The stable reason string of `qualification_diagnosis`, or None when the receipt is current."""
    problem = qualification_diagnosis(task)
    return problem.code if problem else None


def open_drift(tool_manager: ToolManager, opening: dict, envs: List[str], prefix: str) -> dict:
    """Records an environment changes merely by being opened and dumped; reads may cause them."""
    from src.gen.grade_gen.helpers import _GG_NEW, _gg_added, _gg_touched
    dumped = {}
    for env in envs:
        if env not in opening:
            continue
        client_id = f"{env}-{prefix}:open"
        try:
            tool_manager.get_or_create_client(client_id, deepcopy(opening[env]))
            dumped[env] = tool_manager.close_client(client_id)
        except Exception:
            continue # An env that cannot be opened here contributes no allowance
    opened = {env: opening[env] for env in dumped}
    drift = _gg_touched(opened, dumped)
    for env, collections in _gg_added(opened, dumped).items():
        for name in collections: # Records created on opening get fresh keys each time
            drift.setdefault(env, {}).setdefault(name, {})[_GG_NEW] = ["*"]
    return drift


def candidate_input_identity(
    tool_manager: ToolManager,
    *,
    opening: dict,
    query: str,
    spec,
    evidence: dict,
    tool_calls: list,
    history: str,
    opening_time: str,
    active_envs: List[str],
    version: int = 2,
    exporter_version: int = LEGACY_SCHEMA_EXPORTER_VERSION,
) -> dict:
    """Build the checked identity shared by generation and regrading."""
    exporter_version = validate_schema_exporter_version(exporter_version)
    if version not in {1, 2}:
        raise ValueError("Unknown candidate input identity version")
    implementations = {}
    for env in active_envs:
        info = getattr(tool_manager, "_servers", {}).get(env, {})
        path = Path(str(info.get("path", "")))
        source = info.get("source_code")
        if source is None and path.is_file():
            source = path.read_bytes()
        digest = hashlib.sha256(source).hexdigest() if source is not None else None
        # Version 1 verifies historical location-sensitive receipts without waiving code checks.
        implementations[env] = {
            "path": info.get("source_path", str(path)), "sha256": digest,
        } if version == 1 else digest
    components = {
        "opening": opening,
        "query": query,
        "spec": asdict(spec) if is_dataclass(spec) else spec,
        "evidence": evidence,
        "tool_calls": tool_calls,
        "history": history,
        "opening_time": opening_time,
        "tools": tool_manager.filter_tools(active_envs, exporter_version=exporter_version),
        "implementations": implementations,
        **({"schema_exporter_version": exporter_version}
           if exporter_version != LEGACY_SCHEMA_EXPORTER_VERSION else {}),
    }
    return {
        **({"version": version} if version != 1 else {}),
        "algorithm": "sha256",
        "digest": sha256_json(components),
        "component_hashes": {
            name: sha256_json(value) for name, value in components.items()
        },
    }


def input_identity(gen, context: QueryGenContext, task: Task) -> dict:
    """Fingerprint the immutable inputs consumed by grading."""
    active = gen._active_envs(context)
    stored = task.construction.get("input_identity") or {}
    return candidate_input_identity(
        gen.tool_manager,
        opening=context.current_turn.init_state,
        query=task.query,
        spec=task.spec,
        evidence=task.construction.get("evidence") or {},
        tool_calls=task.construction.get("tool_calls") or [],
        history=render_turns(context.turns),
        opening_time=context.current_time,
        active_envs=active,
        version=stored.get("version", 1) if stored else 2,
        exporter_version=task_schema_exporter_version(task),
    )


def trial(
    attempt: Attempt,
    trial_id: str,
    provenance: str,
    *,
    target_check_ids: Optional[List[str]] = None,
) -> dict:
    return {
        "id": trial_id,
        "provenance": provenance,
        "trajectory": normalize_trajectory(attempt.trajectory),
        "final_state": deepcopy(attempt.final_state),
        "state_diff": attempt.state_diff,
        "termination_reason": attempt.termination_reason,
        "judge_decision": bool(attempt.judge.decision),
        "judge_evidence": attempt.judge.evidence,
        "check_results": dict(attempt.judge.check_results),
        "request_satisfied": attempt.judge.request_satisfied,
        "request_gap": dict(attempt.judge.request_gap),
        "target_check_ids": list(target_check_ids or []),
    }


def reference_trial(task: Task) -> dict:
    """Convert the judged Reference to a grading case."""
    attempt = task.reference
    if attempt is None:
        raise ValueError("A judged reference is required for grading.")
    return trial(
        attempt, "reference", "reference",
        target_check_ids=list(attempt.judge.check_results),
    )


def narrow_evidence(trials: List[dict], init_state: dict, envs: List[str]) -> dict:
    """Scope the opening state and every trial to the evidence envs; return the opening state."""
    initial_state = {env: init_state[env] for env in envs if env in init_state}
    for trial in trials:
        trial["final_state"] = {
            env: trial["final_state"][env] for env in envs if env in trial["final_state"]
        }
        trial["state_diff"] = render_state_diff(initial_state, trial["final_state"])
    return initial_state


def evidence_schema(tool_manager, envs: List[str], *, exporter_version=SCHEMA_EXPORTER_VERSION) -> str:
    """Tool and state schemas shown to the grading agents."""
    return (
        "# Tools\n" + render_tools(tool_manager.filter_tools(envs, exporter_version=exporter_version),
                                  mode="md", exporter_version=exporter_version)
        + "\n\n# State Schema\n" + tool_manager.get_config_schema(envs)
    )


async def run_audit_case(gen, context, task, grade_context, challenge: dict, case_id: str) -> dict:
    """Reuse Contrast's public edit/rollout execution, replay and independent labels."""
    from src.gen.grade_gen.contrast import execute_contrast_case

    passing = challenge["expect"] == "pass"
    edit = None
    if "edit" in challenge:
        plan = task.construction["tool_calls"]
        edit = _resolve_edit(
            challenge["edit"], {step["id"]: step for step in plan}, plan,
            {tool["function"]["name"] for tool in context.assistant_tools},
            allow_reply_only=challenge["check_id"] in answer_fact_checks(
                task.construction.get("evidence", {})
            ),
        )
    # An Audit challenge varies the verified baseline
    case = await execute_contrast_case(
        gen, context, task, case_id=case_id,
        provenance="alternative" if passing else "near_miss",
        instruction=challenge["instruction"] + (
            "\nThis is an equivalent correct solution: complete every obligation correctly "
            "and differ from the baseline only as instructed."
            if passing else
            "\nFail only the assigned check, allowing unavoidable dependent outcomes, and keep "
            "other obligations correct."
        ),
        target_check_ids=[challenge["check_id"]],
        baseline=grade_context.trials[0],
        contrast_against=[grade_context.trials[0], *grade_context.audit_trials],
        expected=passing,
        edit=edit,
    )
    # Public execution captures the full opening world. Never discard a changed environment
    # merely because it was absent from the fixed GradeGen inputs: the Judge saw that state,
    # while the grader would not. Harmless reads outside the scope keep their full trajectory.
    initial = grade_context.initial_state
    opening = context.current_turn.init_state
    final = case.get("final_state")
    if not isinstance(final, dict):
        raise ValueError(f"{case_id} has no complete audit state capture.")
    missing = sorted(set(opening) - set(final))
    unexpected = sorted(set(final) - set(opening))
    invalid = sorted(env for env in final if not isinstance(final[env], dict))
    if missing or unexpected or invalid:
        raise ValueError(
            f"{case_id} has an invalid audit state capture: missing={missing}, "
            f"unexpected={unexpected}, non_object={invalid}."
        )
    outside_changes = sorted(
        env for env in opening if env not in initial
        and sha256_json(opening[env]) != sha256_json(final[env])
    )
    if outside_changes:
        raise ValueError(
            f"{case_id} changed environments outside the fixed grader evidence scope: "
            f"{outside_changes}; this case cannot be graded with the current inputs."
        )
    case["final_state"] = {env: final[env] for env in initial}
    case["state_diff"] = render_state_diff(initial, case["final_state"])
    return case


ADJUDICATION_NOTE = (
    "Label Adjudication Mode: Evaluate EACH check independently and strictly against its OWN frozen "
    "binding assertions, compared fields, and scope. Do NOT propagate another check's failure onto "
    "an unrelated check whose own frozen assertions all hold, and do NOT excuse a check whose own "
    "frozen assertions fail."
)


async def adjudicate_trial_labels(gen, context, task, grade_context, findings: list[dict]) -> dict:
    """Independently rejudge a disputed negative, without exposing its labels or grader output."""
    from src.gen.query_gen import execute

    disputes = {}
    for finding in findings:
        if finding.get("kind") == "label_dispute":
            disputes.setdefault(finding["trial_id"], set()).add(finding["check_id"])
    trials = {trial_key(t, i): t for i, t in enumerate(grade_context.trials[1:], 1)}
    trials.update((t["id"], t) for t in grade_context.audit_trials)
    all_check_ids = {c.id for c in task.spec.checks}
    constraints = {c.id for c in task.spec.checks if c.kind == "constraint"}
    opening = getattr(getattr(context, "current_turn", None), "init_state", None) or {}
    updated, confirmed = [], []
    for key, disputed in sorted(disputes.items()):
        if key in grade_context.adjudicated_trial_ids:
            continue
        grade_context.adjudicated_trial_ids.add(key)
        trial = trials.get(key)
        if trial is None or trial.get("judge_decision") is not False or trial.get("provenance") == "reference":
            continue
        targets = set(trial.get("target_check_ids") or [])
        if not disputed <= (all_check_ids - targets - constraints):
            continue
        attempt = Attempt(
            trajectory=deepcopy(trial.get("trajectory") or []),
            final_state={**opening, **(trial.get("final_state") or {})},
            state_diff=trial.get("state_diff", ""), termination_reason="assistant_final",
        )
        sub_id = f"{gen.backward_judge_agent.name}:{len(context.turns)}:{task.candidate_index}:adjudicate:{key}"
        gen.context_manager.close_session(context.id, sub_id)
        try:
            await execute.judge_backward(
                gen, context, sub_id=sub_id, task=task, attempt=attempt,
                effort_override="high", adjudication_note=ADJUDICATION_NOTE,
            )
        except (ModelOutputError, ValueError) as exc:
            if provider_failure_kind(exc):
                raise
            trial["label_adjudication"] = {
                "status": "error", "error": str(exc)[:300], "disputed_checks": sorted(disputed),
            }
            continue
        finally:
            gen.context_manager.close_session(context.id, sub_id)

        labels = dict(attempt.judge.check_results or {})
        previous = dict(trial.get("check_results") or {})
        record = trial["label_adjudication"] = {
            "previous_check_results": previous, "adjudicated_check_results": labels,
            "disputed_checks": sorted(disputed), "adjudicated_effort": "high",
        }
        if (attempt.judge.decision is not False or set(labels) != all_check_ids
                or not all(type(v) is bool for v in labels.values())
                or any(labels[c] is not False for c in targets if previous.get(c) is False)
                or any(labels[c] is not previous.get(c) for c in constraints)):
            record["status"] = "rejected_invalid"
            continue

        changed, unchanged = [], []
        for cid in sorted(disputed):
            if labels[cid] != previous.get(cid):
                trial["check_results"][cid] = labels[cid]
                updated.append((key, cid))
                changed.append(cid)
            else:
                grade_context.confirmed_label_disputes.add((key, cid))
                confirmed.append((key, cid))
                unchanged.append(cid)
        record.update(
            status="mixed" if changed and unchanged else ("resolved" if changed else "confirmed_mismatch"),
            updated_checks=changed, confirmed_checks=unchanged,
        )
        if attempt.judge.evidence:
            prior = trial.get("judge_evidence") or ""
            trial["judge_evidence"] = (prior + "\nAdjudication: " + attempt.judge.evidence[:500]).strip()
    return {"updated": updated, "confirmed": confirmed}


async def generate_grader(gen, context: QueryGenContext, task: Optional[Task] = None) -> None:
    """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
    task = task or context.current_turn.current_task
    task.construction.pop("evidence_protocol_version", None)
    if task.reference is None or task.validity_status != "valid":
        raise ValueError("Contrast grading requires a verified reference.")
    if input_identity(gen, context, task) != task.construction.get("input_identity"):
        raise ValueError("Task inputs changed after contrast evidence was constructed.")
    trials = [
        reference_trial(task),
        *deepcopy(task.construction.get("cases") or []),
    ]
    scenario = context.current_scenario
    phase_by_id = {
        item.id: item
        for item in (scenario.phases if scenario else [])
    }
    required_envs = [
        env
        for phase_id in task.covered
        for env in (
            phase_by_id[phase_id].envs
            if phase_id in phase_by_id
            else []
        )
    ]
    task_envs = select_evidence_envs(
        context.envs,
        required_envs,
        [trial["trajectory"] for trial in trials],
        builtin_envs=gen.tool_manager.builtin_servers,
    )
    initial_state = narrow_evidence(trials, context.current_turn.init_state, task_envs)
    grade_context = GradeGenContext(
        id=context.id,
        run_id=f"{len(context.turns)}:{task.candidate_index}",
        query=task.query,
        spec=task.spec,
        evidence=deepcopy(task.construction.get("evidence") or {}),
        history=render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario) + (
            "\n\n# Materialized Boundary\n" + render_materialized_boundary(context, task.covered[0])
            if task.covered else ""
        ),
        initial_state=initial_state,
        evidence_schema=evidence_schema(gen.tool_manager, task_envs,
                                        exporter_version=task_schema_exporter_version(task)),
        trials=trials,
        noop_check_results=deepcopy(task.construction["noop_check_results"]),
        noop_evidence=task.construction.get("noop_evidence", ""),
        input_identity=deepcopy(task.construction["input_identity"]),
        review={"accepted": task.validity_status == "valid"},
        reference_plan=deepcopy(task.construction["tool_calls"]),
        public_tool_names=[tool["function"]["name"] for tool in context.assistant_tools],
        env_refused_checks=list(task.construction.get("env_refused_checks") or ()),
        blind_collision=deepcopy(task.construction.get("blind_collision") or {}),
    )
    grade_context.audit_case_runner = partial(run_audit_case, gen, context, task, grade_context)
    grade_context.label_adjudicator = partial(adjudicate_trial_labels, gen, context, task, grade_context)
    grade_context.collateral_seed = open_drift(
        gen.tool_manager, initial_state, task_envs, f"{context.id}-{grade_context.run_id}",
    )
    task.construction["collateral_seed"] = deepcopy(grade_context.collateral_seed)

    try:
        await gen.grade_gen.gen(grade_context)
    finally:
        task.grade_fcn = grade_context.grade_fcn
        task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
        task.grade_trustworthy = grade_context.trustworthy
        task.construction["audit_cases"] = deepcopy(grade_context.audit_trials)
        task.construction["audit_rejections"] = deepcopy(grade_context.audit_rejections)
        task.construction["cases"] = deepcopy(grade_context.trials[1:])
        task.construction["grade_feedback"] = deepcopy(grade_context.grade_feedback)
        task.construction["grade_validation_findings"] = deepcopy(grade_context.validation_findings)
        if grade_context.audit_skipped_reason:
            task.construction["audit_skipped_reason"] = grade_context.audit_skipped_reason
        task.construction["grade_reports"] = {
            case_id: report.to_dict()
            for case_id, report in grade_context.grade_reports.items()
        }
        reference_report = grade_context.grade_reports.get("reference")
        if reference_report is not None and task.reference is not None:
            task.reference.grade_score = reference_report.reward
            task.reference.grade_success = reference_report.success
        gen.grade_gen.context_manager.close_session(context.id)
    if task.grade_trustworthy is True:
        task.construction["evidence_protocol_version"] = EVIDENCE_PROTOCOL_VERSION

    gen.logger.logger.info(
        "🧮 Grade qualification %s",
        "passed" if task.grade_trustworthy else "failed",
    )
