"""Rerun GradeGen for one task saved in a QueryGen checkpoint."""

import asyncio
import json
import os
import sys
import traceback
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, os.fspath(ROOT))

from src.gen import Gen  # noqa: E402
from src.data.process_data import unlocked_envs  # noqa: E402
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext  # noqa: E402
from src.gen.grade_gen.grade import normalize_trajectory  # noqa: E402
from src.gen.grade_gen.state import (  # noqa: E402
    render_state_diff,
    select_evidence_envs,
)
from src.tools.tool_manager import ToolManager  # noqa: E402
from src.tools.tool_template import render_tools  # noqa: E402
from src.gen.task_contract import parse_design_note  # noqa: E402
from src.gen.query_gen import candidate_input_identity  # noqa: E402
from src.gen.query_gen.query import load_turn, render_turns  # noqa: E402


# Debug target. Environment variables override these defaults.
CKPT_PATH = Path(os.getenv(
    "GRADEGEN_CKPT_PATH",
    ROOT / "data/queries_llm/20260813_033127_evo_deepseek_sol_deepseek_id16062028.json",
))
ENV_CONFIG_PATH = Path(os.getenv(
    "ENVIRONMENT_CONFIG_PATH",
    ROOT / "configs/environment_config_v4.json",
))
GRADE_CONFIG_PATH = ROOT / "configs/gen/grade_gen.yaml"
SCENARIO_INDEX = int(os.getenv("GRADEGEN_SCENARIO_INDEX", "0"))
TURN_INDEX = int(os.getenv("GRADEGEN_TURN_INDEX", "0"))
TASK_INDEX = int(os.getenv("GRADEGEN_TASK_INDEX", "1"))

LOG_FOLDER = ROOT / "log_v3/GradeGenDebug"
RESULT_FOLDER = ROOT / "data_v3/gradegen_debug"


def _checkpoint_task(checkpoint: dict) -> tuple[dict, dict]:
    """Return the selected turn and task from the current checkpoint shape."""
    scenario = checkpoint["scenarios"][SCENARIO_INDEX]
    turn = scenario["turns"][TURN_INDEX]
    return turn, turn["tasks"][TASK_INDEX]


def _render_history(checkpoint: dict) -> str:
    """Mirror QueryGen's committed user-visible history for the debug task."""
    scenarios = checkpoint["scenarios"]
    turns = [
        turn
        for scenario in scenarios[:SCENARIO_INDEX + 1]
        for turn in scenario.get("turns", [])
    ]
    turns = turns[:sum(
        len(scenario.get("turns", []))
        for scenario in scenarios[:SCENARIO_INDEX]
    ) + TURN_INDEX]
    return render_turns([load_turn(turn) for turn in turns])


def _required_envs(checkpoint: dict, task: dict) -> list[str]:
    """Recover the covered phases' environments, mirroring the production path."""
    scenario = checkpoint["scenarios"][SCENARIO_INDEX]
    phase_by_id = {
        item.get("id"): item
        for item in scenario["phases"]
    }
    return [
        env
        for phase_id in task.get("covered") or []
        for env in (phase_by_id.get(phase_id) or {}).get("envs", [])
    ]


def _build_context(
    checkpoint: dict,
    grade_config: GradeGenConfig,
    tool_manager: ToolManager,
) -> GradeGenContext:
    """Adapt one saved QueryGen task into a fresh GradeGenContext."""
    turn, task = _checkpoint_task(checkpoint)
    construction = task.get("construction") or {}

    def canonical_case(attempt: dict, case_id: str, provenance: str) -> dict:
        judge = attempt.get("judge") or {}
        return {
            "id": case_id,
            "provenance": provenance,
            "trajectory": normalize_trajectory(attempt.get("trajectory", [])),
            "final_state": deepcopy(attempt.get("final_state", {})),
            "state_diff": attempt.get("state_diff", ""),
            "termination_reason": attempt.get("termination_reason", ""),
            "judge_decision": bool(judge.get("decision")),
            "judge_evidence": judge.get("evidence", ""),
            "check_results": deepcopy(judge.get("check_results", {})),
            "label_source": "contract_audit",
            "target_check_ids": list((judge.get("check_results") or {}).keys()),
            "split": "development",
        }

    reference = task.get("reference")
    witness = task.get("witness")
    if not isinstance(reference, dict) or not isinstance(witness, dict):
        raise ValueError("GradeGen requires canonical reference and witness attempts")
    trials = [
        canonical_case(reference, "reference", "reference"),
        canonical_case(witness, "witness", "witness"),
        *deepcopy(construction.get("cases") or []),
    ]
    calibration = [
        index for index, trial in enumerate(trials)
        if trial.get("split") == "development"
    ]
    heldout = [
        index for index, trial in enumerate(trials)
        if trial.get("split") == "heldout"
    ]

    note = (
        parse_design_note(task["design_note"], query=task["query"], state=turn["init_state"])
        if task.get("design_note") else None
    )
    history = _render_history(checkpoint)
    available_envs = checkpoint.get("envs") or list((turn.get("init_state") or {}).keys())
    scenario = checkpoint["scenarios"][SCENARIO_INDEX]
    unlocked = set(unlocked_envs(
        scenario["phases"],
        turn,
        turn.get("init_state") or {},
    ))
    active_envs = [env for env in available_envs if env in unlocked]
    expected_identity = construction.get("input_identity") or {}
    actual_identity = candidate_input_identity(
        tool_manager,
        opening=turn.get("init_state") or {},
        query=task.get("query", ""),
        design_note=note,
        history=history,
        opening_time=turn.get("start_time", ""),
        active_envs=active_envs,
    )
    if actual_identity.get("digest") != expected_identity.get("digest"):
        raise ValueError("The saved contrast evidence does not match the current task inputs.")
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
        history=history,
        initial_state=initial_state,
        evidence_schema=evidence_schema,
        trials=trials,
        calibration_indices=calibration,
        heldout_indices=heldout,
        noop_check_results=deepcopy(construction.get("noop_check_results") or {}),
        input_identity=deepcopy(construction.get("input_identity") or {}),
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
        "input_identity": context.input_identity,
        "separation": context.separation,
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
