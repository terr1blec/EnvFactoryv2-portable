"""Adapt verified execution evidence to GradeGen."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen.grade import normalize_trajectory
from src.gen.grade_gen.state import render_state_diff, select_evidence_envs
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.gen.query_gen.query import Task, Attempt, render_ladder

if TYPE_CHECKING:
    from .run import QueryGenContext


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
        "contract_review": construction.get("contract_review"),
        "reference": attempt_payload(value.get("reference")),
        "witness": attempt_payload(value.get("witness")),
        "cases": construction.get("cases"),
        "challenges": construction.get("grade_challenges"),
        "noop_check_results": construction.get("noop_check_results"),
        "calibration_indices": value.get("grade_calibration_indices"),
        "heldout_indices": value.get("grade_heldout_indices"),
    })


def candidate_input_identity(
    tool_manager: ToolManager,
    *,
    opening: dict,
    query: str,
    design_note,
    history: str,
    opening_time: str,
    active_envs: List[str],
) -> dict:
    """Build the checked identity shared by generation and regrading."""
    implementations = {}
    for env in active_envs:
        info = getattr(tool_manager, "_servers", {}).get(env, {})
        path = Path(str(info.get("path", "")))
        implementations[env] = {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        }
    components = {
        "opening": opening,
        "query": query,
        "design_note": asdict(design_note) if is_dataclass(design_note) else design_note,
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
        design_note=task.design_note,
        history=gen._render_turns(context.turns),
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
    trial = {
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
    return trial


def positive_trials(gen, task: Task) -> List[dict]:
    """Convert verified Reference and Witness to fresh grading cases in that order."""
    return [
        trial(attempt,
            name,
            name,
            label_source="contract_audit",
            target_check_ids=list(attempt.judge.check_results),
        )
        for name, attempt in (("reference", task.reference), ("witness", task.witness))
    ]


async def generate_grader(gen, context: QueryGenContext, task: Optional[Task] = None) -> None:
    """Adapt a task (default: the current one) to GradeGen and persist accepted artifacts."""
    task = task or context.current_turn.current_task
    if task.witness is None or task.validity_status != "valid":
        raise ValueError("Contrast grading requires a verified witness.")
    if task.construction.get("failed_case"):
        raise ValueError("Contrast grading requires a complete packet without a failed case.")
    if input_identity(gen, context, task) != task.construction.get("input_identity"):
        raise ValueError("Task inputs changed after contrast evidence was constructed.")
    trials = [
        *positive_trials(gen, task),
        *deepcopy(task.construction.get("cases") or []),
    ]
    trials[0]["split"] = trials[1]["split"] = "development"
    calibration = [
        index for index, trial in enumerate(trials)
        if trial.get("split") == "development"
    ]
    heldout = [
        index for index, trial in enumerate(trials)
        if trial.get("split") == "heldout"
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
    if task.design_note:
        required_envs.extend(
            fact["path"][0] for check in task.design_note.checks for fact in check.facts
        )
    task_envs = select_evidence_envs(
        context.envs,
        required_envs,
        [trial["trajectory"] for trial in trials],
        builtin_envs=gen.tool_manager.builtin_servers,
    )
    initial_state = {
        env: context.current_turn.init_state[env]
        for env in task_envs
        if env in context.current_turn.init_state
    }
    # Narrowed to the evidence envs, so the diff omits environments the task never touched
    for trial in trials:
        trial["final_state"] = {
            env: trial["final_state"][env]
            for env in task_envs
            if env in trial["final_state"]
        }
        trial["state_diff"] = render_state_diff(
            initial_state,
            trial["final_state"],
        )
    task.grade_calibration_indices = calibration
    task.grade_heldout_indices = heldout

    grade_context = GradeGenContext(
        config=gen.grade_gen.config,
        id=context.id,
        run_id=f"{len(context.turns)}:{task.evolve_step}",
        query=task.query,
        design_note=task.design_note,
        history=gen._render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario),
        initial_state=initial_state,
        evidence_schema=(
            "# Tools\n"
            + render_tools(
                gen.tool_manager.filter_tools(task_envs),
                mode="compact",
            )
            + "\n\n# State Schema\n"
            + gen.tool_manager.get_config_schema(
                task_envs,
                mode="Python",
            )
        ),
        trials=trials,
        calibration_indices=calibration,
        heldout_indices=heldout,
        noop_check_results=deepcopy(task.construction["noop_check_results"]),
        input_identity=deepcopy(task.construction["input_identity"]),
        contract_review=deepcopy(task.construction.get("contract_review") or {}),
    )

    try:
        await gen.grade_gen.gen(grade_context)
    finally:
        task.grade_fcn = grade_context.grade_fcn
        task.grade_spec = asdict(grade_context.grade_spec) if grade_context.grade_spec else {}
        task.grade_trustworthy = grade_context.trustworthy
        task.construction["grade_reports"] = {
            case_id: report.to_dict()
            for case_id, report in grade_context.grade_reports.items()
        }
        task.construction["grade_challenges"] = deepcopy(
            grade_context.challenge_reports
        )
        witness_report = grade_context.grade_reports.get("witness")
        if witness_report is not None and task.witness is not None:
            task.witness.grade_score = witness_report.reward
            task.witness.grade_success = witness_report.success
            task.witness.grade_report = witness_report.to_dict()
        gen.grade_gen.context_manager.close_session(context.id)

    gen.logger.logger.info(
        "🧮 Grade qualification %s | difficulty %s",
        "passed" if task.grade_trustworthy else "failed",
        task.difficulty or "unrated",
    )
