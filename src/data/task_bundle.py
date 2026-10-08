"""Persist one planned task with phase snapshots and a generation checkpoint."""
from copy import deepcopy
import json
import os
from pathlib import Path


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    if isinstance(value, bytes):
        pending.write_bytes(value)
    else:
        pending.write_text(value if isinstance(value, str) else json.dumps(
            value, ensure_ascii=False, indent=2,
        ), encoding="utf-8")
    pending.replace(path)


def collect_logs(context_id: str, loggers: dict) -> dict:
    """Keep complete stage records, including results not yet dumped to disk."""
    result = {}
    for stage, logger in loggers.items():
        records = {
            path.name: json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(logger.log_folder.glob(f"*_id{context_id[:8]}*.json"))
        }
        records.update({
            run_id: deepcopy(log)
            for run_id, log in logger.logs.items()
            if run_id == context_id or run_id.startswith(context_id + ":")
        })
        result[stage] = records
    return result


def save_task_bundle(sample: dict, folder: Path, tool_manager, logs: dict,
                     checkpoint_path: Path) -> Path:
    """Separate the Plan, phase states, runnable material and full stage logs."""
    from src.data.process_data import _trajectory_to_messages

    folder = Path(folder)
    checkpoint_path = Path(checkpoint_path)
    index = deepcopy(sample)
    index["task_folder_path"] = os.path.relpath(folder.resolve(), checkpoint_path.parent.resolve())
    index["environment_bindings"] = {
        env: {"path": str(Path(info["path"]).resolve()),
              "source_path": info.get("source_path", info["path"])}
        for env, info in tool_manager._servers.items()
        if env in sample["envs"] or env in tool_manager._builtin_servers
    }
    if len(sample["scenarios"]) > 1:
        raise ValueError("A task folder belongs to one PlanAgent scenario.")
    plan = _scenario_plan(sample, logs)
    if plan:
        index["plan"] = deepcopy(plan)
    _write(folder / "scenario.json", plan)
    _write(folder / "log.json", logs)
    domain = sample.get("domain") or (sample["envs"][0] if sample["envs"] else "unassigned")
    history = []
    for si, scenario in enumerate(sample["scenarios"]):
        scenario_id = f"{sample['id']}_s{si}"
        previous_phase_id = None
        for ti, turn in enumerate(scenario["turns"]):
            task = turn.get("best_task")
            if task is None:
                continue
            phase = next((pi for pi, item in enumerate(scenario["phases"])
                          if item["id"] in task.get("covered", [])), ti)
            name = f"phase_{phase}"
            task_folder = folder / name
            bindings = {}
            needed_envs = set(turn["init_state"]) | set(turn["next_state"]) | set(tool_manager.builtin_servers)
            for env, info in tool_manager._servers.items():
                if env not in needed_envs:
                    continue
                relative = f"envs/{env}.py"
                _write(task_folder / relative, info["source_code"])
                bindings[env] = {
                    "path": relative,
                    "source_path": info.get("source_path", info["path"]),
                }
                index["environment_bindings"][env] = {
                    **bindings[env], "path": os.path.relpath(
                        (task_folder / relative).resolve(), checkpoint_path.parent.resolve()),
                }
            stored_turn = deepcopy(turn)
            states = {key: stored_turn.pop(key) for key in ("init_state", "final_state", "next_state")}
            states["scenario_state"] = deepcopy(scenario["state"])
            query = stored_turn["best_task"].pop("query")
            reward = stored_turn["best_task"].pop("grade_fcn")
            stored_turn["tasks"] = [
                {"selected": True} if candidate == task else candidate
                for candidate in stored_turn.get("tasks", [])
            ]
            # Preserve the original fields/trajectories; only their locations change.
            prefix = deepcopy(sample)
            if plan:
                prefix["plan"] = deepcopy(plan)
            prefix["scenarios"] = prefix["scenarios"][:si + 1]
            prefix["scenarios"][-1]["turns"] = prefix["scenarios"][-1]["turns"][:ti]
            prefix["scenarios"][-1].pop("state")
            # Earlier phases are already in this task; do not duplicate their
            # states, scoring code and private construction records here.
            prefix["scenarios"][-1]["turns"] = [
                {"task_path": f"../phase_{pi}"} for pi in range(ti)
            ]
            for later_phase in prefix["scenarios"][-1]["phases"][phase + 1:]:
                if later_phase["status"] == "done":
                    later_phase["status"] = "pending"
            prefix["current_turn"] = None
            bundle = {
                "sample_id": sample["id"], "scenario_index": si, "turn_index": ti,
                "task_id": sample["id"], "domain": domain, "scenario_id": scenario_id,
                "phase": phase, "phase_id": name, "previous_phase_id": previous_phase_id,
                "environment_bindings": bindings,
                "history": deepcopy(history),
                "context": prefix,
                "turn": stored_turn,
            }
            _write(task_folder / "task.md", query)
            _write(task_folder / "reward.py", reward)
            _write(task_folder / "scenario.json", bundle)
            _write(task_folder / "state.json", states)
            index["scenarios"][si]["turns"][ti] = {"task_path": os.path.relpath(
                task_folder.resolve(), checkpoint_path.parent.resolve())}
            previous_phase_id = name
            history.extend(_trajectory_to_messages((task.get("reference") or {}).get("trajectory") or []))
    _write(checkpoint_path, index)
    return checkpoint_path


def save_task_logs(folder: Path, sample_id: str, logs: dict) -> None:
    """Refresh stage logs after upstream ScenGen has settled its final usage."""
    if Path(folder).exists():
        _write(Path(folder) / "log.json", logs)


def _scenario_plan(sample: dict, logs: dict) -> dict:
    """Keep the exact Plan output; existing samples can recover it from logs."""
    if sample.get("plan"):
        return deepcopy(sample["plan"])
    from src.utils.parser import parse_structured_output
    for stage_log in logs.get("ScenGen", {}).values():
        if not isinstance(stage_log, dict):
            continue
        for record in reversed(stage_log.get("PlanAgent", [])):
            output = record.get("output")
            parsed = parse_structured_output(output) if isinstance(output, str) else output
            if isinstance(parsed, dict) and isinstance(parsed.get("plan"), dict):
                return parsed["plan"]
    if not sample["scenarios"]:
        return {}
    scenario = sample["scenarios"][0]
    return {
        "persona": sample.get("persona", ""), "scenario": scenario["narrative"],
        "phases": [{"at": phase["event"]["scheduled_at"],
                    "event": phase["event"]["description"],
                    "situation": phase["event"]["situation"], "envs": phase["envs"]}
                   for phase in scenario["phases"]],
    }
