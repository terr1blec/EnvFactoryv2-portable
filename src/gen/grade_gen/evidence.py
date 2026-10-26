"""Adapt verified execution evidence to GradeGen."""
from __future__ import annotations

import hashlib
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
from src.utils.hashing import sha256_json, sha256_text
from src.gen.query_gen.query import Task, Attempt, render_ladder, render_turns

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


def qualification_problem(task: Task | dict, identity: dict | None, *, opening: dict | None = None) -> str:
    """Check saved qualification integrity without expiring older audit policies."""
    value = asdict(task) if is_dataclass(task) else task
    construction = value.get("construction") or {}
    qualification = construction.get("qualification") or {}
    stored = construction.get("input_identity") or {}
    if (value.get("grade_status") != "successful" or value.get("grade_trustworthy") is not True
            or qualification.get("status") != "qualified"):
        return "untrusted"
    policy_version = qualification.get("policy_version")
    bound_policy = type(policy_version) is int and policy_version >= 5
    if bound_policy:
        from src.gen.grade_gen.bindings import bound_evidence, validate_binding
        from src.gen.grade_gen.grade import GradeSpec, CheckSpec, bind_grade_spec
        entries = construction.get("evidence") or {}
        try:
            if not bound_evidence(entries):
                return "binding_missing"
            for entry in entries.values():
                validate_binding(entry["binding"], value.get("query", ""))
            saved_spec = value.get("grade_spec") or {}
            bound_spec = GradeSpec(**{
                key: [CheckSpec(**check) for check in saved_spec.get(key, [])]
                for key in ("constraints", "subgoals")
            })
            if {check.id: check.binding for check in bound_spec.constraints + bound_spec.subgoals} != {
                key: entry["binding"] for key, entry in entries.items()
            } or bind_grade_spec(bound_spec, value.get("grade_fcn", "")) != value.get("grade_fcn"):
                return "binding_mismatch"
        except (ValueError, TypeError, KeyError, AttributeError, SyntaxError):
            return "binding_mismatch"
    # Policy 6 retains its historical selection gate; policy 7 additionally requires scope.
    if bound_policy and policy_version >= 6:
        from src.gen.grade_gen.state import (
            audit_coverage, selection_negative, validate_audit_labels,
        )
        cases = construction.get("audit_cases")
        if not isinstance(cases, list) or not isinstance(opening, dict):
            return "selection_audit_missing"
        try:
            if policy_version >= 7:
                constraint_ids = {check.id for check in bound_spec.constraints}
                check_ids = constraint_ids | {check.id for check in bound_spec.subgoals}
                for case in cases:
                    validate_audit_labels(case, check_ids, constraint_ids)
                # Reference captures the fixed GradeGen environment scope, not the full world.
                scope = set((value.get("reference") or {}).get("final_state") or opening)
                verified, missing_scope = audit_coverage(GradeGenContext(
                    id="saved-qualification", grade_fcn=value.get("grade_fcn", ""),
                    grade_spec=bound_spec, initial_state={env: opening[env] for env in scope}, audit_trials=cases,
                ))
            else:
                verified = any(
                    selection_negative(case)
                    and case.get("audit_grade_fcn_sha256") == qualification.get("grade_fcn_sha256")
                    and isinstance(case.get("final_state"), dict)
                    and set(case["final_state"]) <= set(opening)
                    and sha256_json(case["final_state"]) != sha256_json(
                        {env: opening[env] for env in case["final_state"]})
                    for case in cases
                )
            if not verified:
                return "selection_audit_missing"
            if policy_version >= 7 and missing_scope:
                return "scope_audit_missing"
        except (AttributeError, KeyError, TypeError, ValueError):
            return "selection_audit_missing"
    if not identity or identity != stored or qualification.get("input_sha256") != identity.get("digest"):
        # Name the drifted components, e.g. tools when an env changed after qualification
        current, saved = (identity or {}).get("component_hashes") or {}, stored.get("component_hashes") or {}
        drifted = sorted(name for name in {*current, *saved} if current.get(name) != saved.get(name))
        return f"identity_mismatch:{','.join(drifted) or 'digest'}"
    grade_fcn = value.get("grade_fcn") or ""
    if (
        not grade_fcn or qualification.get("grade_fcn_sha256") != sha256_text(grade_fcn)
        or not value.get("spec") or qualification.get("contract_sha256") != sha256_json(value["spec"])
        or qualification.get("evidence_sha256") != qualification_evidence_digest(value)
        or not value.get("grade_spec") or qualification.get("grade_spec_sha256") != sha256_json(value["grade_spec"])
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
    version: int = 2,
) -> dict:
    """Build the checked identity shared by generation and regrading."""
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
        "tools": tool_manager.filter_tools(active_envs),
        "implementations": implementations,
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


def reference_trial(task: Task) -> dict:
    """Convert the judged Reference to a grading case."""
    attempt = task.reference
    if attempt is None:
        raise ValueError("A judged reference is required for grading.")
    return trial(
        attempt, "reference", "reference", label_source="contract_audit",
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
        phase_scope=render_ladder(context.current_scenario),
        initial_state=initial_state,
        evidence_schema=evidence_schema(gen.tool_manager, task_envs),
        trials=trials,
        noop_check_results=deepcopy(task.construction["noop_check_results"]),
        noop_evidence=task.construction.get("noop_evidence", ""),
        input_identity=deepcopy(task.construction["input_identity"]),
        review={"accepted": task.validity_status == "valid"},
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
        gen.grade_gen.context_manager.close_session(context.id)

    gen.logger.logger.info(
        "🧮 Grade qualification %s",
        "passed" if task.grade_trustworthy else "failed",
    )
