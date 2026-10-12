"""Adapt verified execution evidence to GradeGen."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen import GradeGenContext
from src.gen.evidence import normalize_trajectory, render_state_diff
from src.gen.grade_gen.state import select_evidence_envs
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.gen.query_gen.query import Task, Attempt, render_ladder, render_turns

if TYPE_CHECKING:
    from src.gen.query_gen.run import QueryGenContext


def _sha256_json(value: object) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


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

    return _sha256_json({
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


def qualification_problem(task: Task | dict, identity: dict | None) -> str:
    """Why a saved qualification no longer covers this task and its current inputs, or ""."""
    value = asdict(task) if is_dataclass(task) else task
    construction = value.get("construction") or {}
    qualification = construction.get("qualification") or {}
    stored = construction.get("input_identity") or {}
    if (value.get("grade_status") != "successful" or value.get("grade_trustworthy") is not True
            or qualification.get("status") != "qualified"):
        return "untrusted"
    if not identity or identity != stored or qualification.get("input_sha256") != identity.get("digest"):
        # Name the drifted components, e.g. tools when an env changed after qualification
        current, saved = (identity or {}).get("component_hashes") or {}, stored.get("component_hashes") or {}
        drifted = sorted(name for name in {*current, *saved} if current.get(name) != saved.get(name))
        return f"identity_mismatch:{','.join(drifted) or 'digest'}"
    grade_fcn = value.get("grade_fcn") or ""
    if (
        not grade_fcn or qualification.get("grade_fcn_sha256") != hashlib.sha256(grade_fcn.encode("utf-8")).hexdigest()
        or not value.get("spec") or qualification.get("contract_sha256") != _sha256_json(value["spec"])
        or qualification.get("evidence_sha256") != qualification_evidence_digest(value)
        or not value.get("grade_spec") or qualification.get("grade_spec_sha256") != _sha256_json(value["grade_spec"])
    ):
        return "hash_mismatch"
    return ""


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
) -> dict:
    """Build the checked identity shared by generation and regrading."""
    implementations = {}
    for env in active_envs:
        info = getattr(tool_manager, "_servers", {}).get(env, {})
        path = Path(str(info.get("path", "")))
        source = info.get("source_code")
        if source is None and path.is_file():
            source = path.read_bytes()
        implementations[env] = {
            "path": info.get("source_path", str(path)),
            "sha256": hashlib.sha256(source).hexdigest() if source is not None else None,
        }
    components = {
        "opening": opening,
        "query": query,
        "spec": asdict(spec) if is_dataclass(spec) else spec,
        "evidence": evidence,
        "tool_calls": tool_calls,
        "history": history,
        "opening_time": opening_time,
        "tools": tool_manager.filter_tools(active_envs),
        "implementations": implementations,
    }
    return {
        "algorithm": "sha256",
        "digest": _sha256_json(components),
        "component_hashes": {
            name: _sha256_json(value) for name, value in components.items()
        },
    }


def input_identity(gen, context: QueryGenContext, task: Task) -> dict:
    """Fingerprint the immutable inputs consumed by grading."""
    active = gen._active_envs(context)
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
    )


def trial(
    attempt: Attempt,
    trial_id: str,
    provenance: str,
    *,
    label_source: str = "judge",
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
        "label_source": label_source,
        "target_check_ids": list(target_check_ids or []),
    }


def positive_trials(task: Task) -> List[dict]:
    """Convert the judged Reference to a grading case."""
    attempt = task.reference
    if attempt is None:
        raise ValueError("A judged reference is required for grading.")
    return [trial(
        attempt, "reference", "reference", label_source="contract_audit",
        target_check_ids=list(attempt.judge.check_results),
    )]


def narrow_evidence(trials: List[dict], init_state: dict, envs: List[str]) -> dict:
    """Scope the opening state and every trial to the evidence envs; return the opening state."""
    initial_state = {env: init_state[env] for env in envs if env in init_state}
    for trial in trials:
        trial["final_state"] = {
            env: trial["final_state"][env] for env in envs if env in trial["final_state"]
        }
        trial["state_diff"] = render_state_diff(initial_state, trial["final_state"])
    return initial_state


def evidence_schema(tool_manager, envs: List[str]) -> str:
    """Tool and state schemas shown to the grading agents."""
    return (
        "# Tools\n" + render_tools(tool_manager.filter_tools(envs), mode="md")
        + "\n\n# State Schema\n" + tool_manager.get_config_schema(envs)
    )


async def run_audit_case(gen, context, task, grade_context, challenge: dict, case_id: str) -> dict:
    """Reuse Contrast's public rollout, replay and independent outcome labels."""
    from src.gen.grade_gen.contrast import execute_contrast_case

    passing = challenge["expect"] == "pass"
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
    )
    # Use the same environment scope as the fixed GradeGen inputs.
    initial = grade_context.initial_state
    case["final_state"] = {env: value for env, value in case["final_state"].items() if env in initial}
    case["state_diff"] = render_state_diff(initial, case["final_state"])
    return case


async def generate_grader(gen, context: QueryGenContext, task: Optional[Task] = None) -> None:
    """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
    task = task or context.current_turn.current_task
    if task.reference is None or task.validity_status != "valid":
        raise ValueError("Contrast grading requires a verified reference.")
    if task.construction.get("failed_case"):
        raise ValueError("Contrast grading requires a complete packet without a failed case.")
    if input_identity(gen, context, task) != task.construction.get("input_identity"):
        raise ValueError("Task inputs changed after contrast evidence was constructed.")
    trials = [
        *positive_trials(task),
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
        config=gen.grade_gen.config,
        id=context.id,
        run_id=f"{len(context.turns)}:{task.candidate_index}" + (
            f":evo-{context.id[:8]}" if getattr(context, "evolution_feedback", "") else ""
        ),
        query=task.query,
        spec=task.spec,
        evidence=deepcopy(task.construction.get("evidence") or {}),
        tool_calls=deepcopy(task.construction.get("tool_calls") or []),
        history=render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario),
        initial_state=initial_state,
        evidence_schema=evidence_schema(gen.tool_manager, task_envs),
        trials=trials,
        noop_check_results=deepcopy(task.construction["noop_check_results"]),
        noop_evidence=task.construction.get("noop_evidence", ""),
        input_identity=deepcopy(task.construction["input_identity"]),
        env_refused_checks=list(task.construction.get("env_refused_checks") or []),
        review=deepcopy(
            (task.construction.get("judges") or {}).get("review") or {}
        ),
    )
    grade_context.audit_case_runner = partial(run_audit_case, gen, context, task, grade_context)

    try:
        await gen.grade_gen.gen(grade_context)
    finally:
        task.grade_fcn = grade_context.grade_fcn
        task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
        task.grade_trustworthy = grade_context.trustworthy
        task.construction["audit_cases"] = deepcopy(grade_context.audit_trials)
        task.construction["audit_rejections"] = deepcopy(grade_context.audit_rejections)
        task.construction["env_refused_checks"] = list(grade_context.env_refused_checks)
        task.construction["cases"] = deepcopy(grade_context.trials[1:])
        task.construction["grade_feedback"] = deepcopy(grade_context.grade_feedback)
        task.construction["grade_validation_findings"] = deepcopy(grade_context.validation_findings)
        task.construction["grade_reports"] = {
            case_id: report.to_dict()
            for case_id, report in grade_context.grade_reports.items()
        }
        reference_report = grade_context.grade_reports.get("reference")
        if reference_report is not None and task.reference is not None:
            task.reference.grade_score = reference_report.reward
            task.reference.grade_success = reference_report.success
            task.reference.grade_report = reference_report.to_dict()
        gen.grade_gen.context_manager.close_session(context.id)

    gen.logger.logger.info(
        "🧮 Grade qualification %s",
        "passed" if task.grade_trustworthy else "failed",
    )
