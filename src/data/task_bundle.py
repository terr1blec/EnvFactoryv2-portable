"""Persist one lifecycle as a self-contained task folder; layout in src/gen/query_gen/README.md."""
from copy import deepcopy
import json
from pathlib import Path

PLAN = "plan.json"
LIFECYCLE = "lifecycle.json"
DRAFT_REWARD = "reward_draft.py"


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


def save_plan(folder: Path, plan: dict) -> None:
    """The PlanAgent outcome, before Seed or any phase work."""
    _write(Path(folder) / PLAN, plan)


def phase_name(scenario: dict, turn: dict) -> str:
    """A committed turn is stored under the plan phase its task covers."""
    phase_id = turn["best_task"]["covered"][0]
    return f"phase_{next(i for i, phase in enumerate(scenario['phases']) if phase['id'] == phase_id)}"


def save_task(sample: dict, folder: Path, tool_manager) -> Path:
    """Write the environment snapshot, each committed phase, then the lifecycle header."""
    if len(sample["scenarios"]) > 1:
        raise ValueError("A task folder holds one planned scenario.")
    folder = Path(folder)
    if sample.get("plan"):
        save_plan(folder, sample["plan"])

    needed = {*sample["envs"], *tool_manager.builtin_servers}
    for scenario in sample["scenarios"]:
        needed.update(env for phase in scenario["phases"] for env in phase["envs"])
        needed.update(scenario.get("state") or {})
    bindings = {}
    for env, info in tool_manager._servers.items():
        if env not in needed:
            continue
        path = folder / "envs" / f"{env}.py"
        # Earlier phases were generated and graded on this snapshot
        if path.is_file() and path.read_bytes() != info["source_code"]:
            raise ValueError(f"{env} changed within lifecycle {sample['id']}; its snapshot is {path}.")
        if not path.is_file():
            _write(path, info["source_code"])
        bindings[env] = {"path": f"envs/{env}.py", "source_path": info.get("source_path", info["path"])}

    header = {key: deepcopy(value) for key, value in sample.items()
              if key not in {"plan", "environment_config_path", "task_selection"}}
    header["environment_bindings"] = bindings
    for scenario in header["scenarios"]:
        names, previous = [], None
        for turn in scenario["turns"]:
            name = phase_name(scenario, turn)
            _save_phase(folder / name, turn, task_id=sample["id"], previous=previous)
            names.append(previous := name)
        scenario["turns"] = names
    _write(folder / LIFECYCLE, header)
    return folder


def _save_phase(folder: Path, turn: dict, *, task_id: str, previous: str | None) -> None:
    """Runnable material in task.md/reward.py/state.json/task.json, diagnostics in construction.json and reward_draft.py."""
    record = deepcopy(turn)
    states = {key: record.pop(key) for key in ("init_state", "final_state", "next_state")}
    best = record["best_task"]
    selected = best["candidate_index"]
    _write(folder / "task.md", best.pop("query"))
    # Only a qualified grader is a reward; an unqualified one stays a draft for diagnosis
    name, stale = ("reward.py", DRAFT_REWARD) if best.get("grade_trustworthy") is True else (DRAFT_REWARD, "reward.py")
    _write(folder / name, best.pop("grade_fcn"))
    (folder / stale).unlink(missing_ok=True)
    _write(folder / "state.json", states)
    _write(folder / "construction.json", {
        "construction": best.pop("construction"),
        "candidates": [task for task in record.pop("tasks") if task["candidate_index"] != selected],
    })
    _write(folder / "task.json", {"task_id": task_id, "phase": folder.name, "previous_phase": previous, **record})
