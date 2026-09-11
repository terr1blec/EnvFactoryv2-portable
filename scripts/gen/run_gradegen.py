"""Rerun GradeGen for one task saved in a QueryGen checkpoint."""

import asyncio
import json
import os
import sys
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(ROOT))

from src.gen import Gen  # noqa: E402
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext  # noqa: E402
from src.gen.grade_gen.grade import normalize_trajectory  # noqa: E402
from src.gen.grade_gen.state import (  # noqa: E402
    render_state_diff,
    select_calibration_trials,
    select_evidence_envs,
)
from src.tools.tool_manager import ToolManager  # noqa: E402
from src.tools.tool_template import render_tools  # noqa: E402
from src.gen.task_contract import parse_design_note  # noqa: E402
from src.gen.query_gen.query import load_turn, render_turns  # noqa: E402


# Debug target. Change these constants directly when switching checkpoints/tasks.
# ENV_CONFIG_PATH must match the config generation the checkpoint was produced with.
CKPT_PATH = ROOT / "data/queries_llm/20260813_033127_evo_deepseek_sol_deepseek_id16062028.json"
ENV_CONFIG_PATH = ROOT / "configs/environment_config_v2.json"
GRADE_CONFIG_PATH = ROOT / "configs/gen/grade_gen.yaml"
SCENARIO_INDEX = 0
TURN_INDEX = 0
TASK_INDEX = 1

LOG_FOLDER = ROOT / "log_v3/GradeGenDebug"
RESULT_FOLDER = ROOT / "data_v3/gradegen_debug"


def _checkpoint_task(checkpoint: dict) -> tuple[dict, dict]:
    """Return the selected turn and task from either checkpoint schema."""
    if checkpoint.get("scenarios"):
        scenario = checkpoint["scenarios"][SCENARIO_INDEX]
        turn = scenario["turns"][TURN_INDEX]
    else:
        turn = checkpoint["turns"][TURN_INDEX]
    return turn, turn["tasks"][TASK_INDEX]


def _render_history(checkpoint: dict) -> str:
    """Mirror QueryGen's committed user-visible history for the debug task."""
    scenarios = checkpoint.get("scenarios") or [checkpoint]
    turns = [
        turn
        for scenario in scenarios[:SCENARIO_INDEX + 1]
        for turn in scenario.get("turns", [])
    ]
    if checkpoint.get("scenarios"):
        turns = turns[:sum(
            len(scenario.get("turns", []))
            for scenario in scenarios[:SCENARIO_INDEX]
        ) + TURN_INDEX]
    else:
        turns = turns[:TURN_INDEX]
    return render_turns([load_turn(turn) for turn in turns])


def _required_envs(checkpoint: dict, task: dict) -> list[str]:
    """Recover the covered todos' environments, mirroring the production path."""
    scenario = (
        checkpoint["scenarios"][SCENARIO_INDEX]
        if checkpoint.get("scenarios")
        else checkpoint
    )
    phase_by_id = {
        item.get("id"): item
        for item in scenario.get("phases") or scenario.get("todo_list") or []
    }
    return [
        env
        for phase_id in task.get("covered") or []
        for env in (phase_by_id.get(phase_id) or {}).get("envs", [])
    ]


def _best_attempt_index(task: dict) -> int | None:
    """Find the selected attempt, falling back to the first judged success."""
    attempts = task.get("attempts") or []
    best = task.get("best_attempt")
    if best is not None:
        match = next(
            (index for index, attempt in enumerate(attempts) if attempt == best),
            None,
        )
        if match is not None:
            return match
    return next(
        (
            index
            for index, attempt in enumerate(attempts)
            if (attempt.get("judge") or {}).get("decision")
        ),
        None,
    )


def _build_context(
    checkpoint: dict,
    grade_config: GradeGenConfig,
    tool_manager: ToolManager,
) -> GradeGenContext:
    """Adapt one saved QueryGen task into a fresh GradeGenContext."""
    turn, task = _checkpoint_task(checkpoint)
    attempts = task.get("attempts") or []
    if not attempts:
        raise ValueError("The selected checkpoint task has no attempts")

    trials = [
        {
            "id": f"attempt_{index}",
            "provenance": "learner",
            "trajectory": normalize_trajectory(attempt.get("trajectory", [])),
            "final_state": attempt.get("final_state", {}),
            "state_diff": attempt.get("state_diff", []),
            "judge_decision": bool((attempt.get("judge") or {}).get("decision")),
            "judge_evidence": (attempt.get("judge") or {}).get("evidence", ""),
            "check_results": (attempt.get("judge") or {}).get("check_results", {}),
        }
        for index, attempt in enumerate(attempts)
        if (attempt.get("judge") or {}).get("termination_reason") not in {"error", "missing_verdict"}
    ]
    witness = task.get("witness")
    if task.get("design_note") and witness:
        trials.append({
            "id": "witness",
            "provenance": "witness",
            "trajectory": normalize_trajectory(witness.get("trajectory", [])),
            "final_state": witness.get("final_state", {}),
            "state_diff": witness.get("state_diff", []),
            "judge_decision": bool((witness.get("judge") or {}).get("decision")),
            "judge_evidence": (witness.get("judge") or {}).get("evidence", ""),
            "check_results": (witness.get("judge") or {}).get("check_results", {}),
        })
    best_id = f"attempt_{_best_attempt_index(task)}"
    calibration, heldout = select_calibration_trials(
        trials,
        preferred_positive=next((i for i, trial in enumerate(trials) if trial["id"] == best_id), None),
    )

    note = (
        parse_design_note(task["design_note"], query=task["query"], state=turn["init_state"])
        if task.get("design_note") else None
    )
    available_envs = checkpoint.get("envs") or list((turn.get("init_state") or {}).keys())
    envs = select_evidence_envs(
        available_envs,
        _required_envs(checkpoint, task) + [
            fact["path"][0] for check in (note.checks if note else []) for fact in check.facts
        ],
        [trial["trajectory"] for trial in trials],
        builtin_envs=tool_manager.builtin_servers,
    )
    initial_state = {
        env: turn.get("init_state", {})[env]
        for env in envs
        if env in turn.get("init_state", {})
    }
    for trial in trials:
        trial["final_state"] = {
            env: trial["final_state"][env]
            for env in envs
            if env in trial["final_state"]
        }
        trial["state_diff"] = render_state_diff(
            initial_state,
            trial["final_state"],
        )
    evidence_schema = (
        "# Tools\n"
        + render_tools(tool_manager.filter_tools(envs), mode="compact")
        + "\n\n# State Schema\n"
        + tool_manager.get_config_schema(envs, mode="Python")
    )
    debug_id = f"{checkpoint.get('id', 'checkpoint')}-grade-debug-{uuid4().hex[:8]}"
    return GradeGenContext(
        config=grade_config,
        id=debug_id,
        run_id=f"debug:{SCENARIO_INDEX}:{TURN_INDEX}:{TASK_INDEX}",
        query=task.get("query", ""),
        design_note=note,
        history=_render_history(checkpoint),
        initial_state=initial_state,
        evidence_schema=evidence_schema,
        trials=trials,
        calibration_indices=calibration,
        heldout_indices=heldout,
    )


def _result_payload(context: GradeGenContext, error: str) -> dict:
    """Build the standalone debug artifact."""
    return {
        "source_checkpoint": os.fspath(CKPT_PATH),
        "selection": {
            "scenario": SCENARIO_INDEX,
            "turn": TURN_INDEX,
            "task": TASK_INDEX,
        },
        "id": context.id,
        "query": context.query,
        "design_note": asdict(context.design_note) if context.design_note else None,
        "calibration_indices": context.calibration_indices,
        "heldout_indices": context.heldout_indices,
        "grade_spec": asdict(context.grade_spec) if context.grade_spec else None,
        "grade_fcn": context.grade_fcn,
        "grade_reports": {
            trial_id: report.to_dict()
            for trial_id, report in context.grade_reports.items()
        },
        "metrics": {
            "consistency": context.consistency,
            "separation": context.separation,
        },
        "trustworthy": context.trustworthy,
        "error": error,
    }


async def main() -> None:
    checkpoint = json.loads(CKPT_PATH.read_text(encoding="utf-8"))
    grade_config = Gen.load_config(
        GradeGenConfig,
        GRADE_CONFIG_PATH,
        log_folder=os.fspath(LOG_FOLDER),
    )
    tool_manager = ToolManager(os.fspath(ENV_CONFIG_PATH))
    context = _build_context(checkpoint, grade_config, tool_manager)
    grade_gen = GradeGen(grade_config)

    error = ""
    try:
        await grade_gen.gen(context)
    except Exception:
        error = traceback.format_exc()
        raise
    finally:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        await grade_gen.dump_log(
            context.id,
            "grade_debug",
            f"s{SCENARIO_INDEX}_t{TURN_INDEX}_q{TASK_INDEX}",
        )
        RESULT_FOLDER.mkdir(parents=True, exist_ok=True)
        result_path = RESULT_FOLDER / f"{timestamp}_{context.id}.json"
        result_path.write_text(
            json.dumps(
                _result_payload(context, error),
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        grade_gen.context_manager.close_session(context.id)
        print(f"GradeGen debug result: {result_path}")


if __name__ == "__main__":
    asyncio.run(main())
