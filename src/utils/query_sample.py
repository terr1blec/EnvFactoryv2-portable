from copy import deepcopy
import json
from pathlib import Path


def load_query_sample(path: str | Path) -> dict:
    """Read a task, one phase, a generation checkpoint or an existing sample."""
    path = Path(path)
    if path.is_dir():
        path = path / "scenario.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    # The root scenario is only the Plan. Runnable phases own their registries.
    if set(value) == {"persona", "scenario", "phases"}:
        phases = query_sample_paths(path.parent)
        if not phases:
            raise ValueError(f"No committed phases in {path.parent}")
        sample = load_query_sample(phases[-1])
        sample.pop("task_selection", None)
        return sample
    bundled = "environment_bindings" in value
    if "turn" in value and "context" in value:
        sample = deepcopy(value["context"])
        if path.with_name("state.json").is_file():
            states = json.loads(path.with_name("state.json").read_text(encoding="utf-8"))
            sample["scenarios"][-1]["state"] = states["scenario_state"]
        sample["scenarios"][-1]["turns"].append(_bundle_turn(path, value))
        sample["task_selection"] = {"scenario": value["scenario_index"], "turn": value["turn_index"]}
    else:
        sample = value
    for scenario in sample.get("scenarios", []):
        scenario["turns"] = [
            _bundle_turn(path.parent / turn["task_path"] / "scenario.json")
            if "task_path" in turn else turn
            for turn in scenario.get("turns", [])
        ]
    if "environment_bindings" in sample:
        sample.pop("environment_bindings")
    sample.pop("task_collection_path", None)
    sample.pop("task_folder_path", None)
    if bundled:
        sample["environment_config_path"] = str(path.resolve())
    return sample


def _bundle_turn(path: Path, bundle: dict | None = None) -> dict:
    bundle = bundle or json.loads(path.read_text(encoding="utf-8"))
    turn = deepcopy(bundle["turn"])
    if path.with_name("state.json").is_file():
        states = json.loads(path.with_name("state.json").read_text(encoding="utf-8"))
        turn.update({key: states[key] for key in ("init_state", "final_state", "next_state")})
    turn["best_task"]["query"] = path.with_name("task.md").read_bytes().decode("utf-8")
    turn["best_task"]["grade_fcn"] = path.with_name("reward.py").read_bytes().decode("utf-8")
    turn["tasks"] = [
        deepcopy(turn["best_task"]) if candidate == {"selected": True} else candidate
        for candidate in turn.get("tasks", [])
    ]
    return turn


def query_sample_paths(folder: str | Path) -> list[Path]:
    """Discover runnable phases without treating Plans, states or logs as samples."""
    folder = Path(folder)
    catalog = folder if folder.name == "data.json" else folder / "data.json"
    if catalog.is_file():
        return [catalog.parent / task["path"] / "scenario.json"
                for task in json.loads(catalog.read_text(encoding="utf-8"))["tasks"]]
    if folder.is_file():
        if folder.name == "scenario.json" and list(folder.parent.glob("phase_*/scenario.json")):
            return query_sample_paths(folder.parent)
        return [folder]
    phases = sorted(folder.glob("phase_*/scenario.json"))
    if phases:
        return phases
    if (folder / "scenario.json").is_file():
        return [folder / "scenario.json"]
    task_phases = sorted(folder.glob("*/phase_*/scenario.json"))
    if task_phases:
        return task_phases
    return sorted([*folder.glob("*.json"), *folder.glob("*/scenario.json"),
                   *(path for catalog in folder.glob("task-*/data.json")
                     for path in query_sample_paths(catalog))])


def load_environment_registry(path: str | Path) -> dict:
    """Resolve the relative environment files of a task or lifecycle bundle."""
    path = Path(path)
    value = json.loads(path.read_text(encoding="utf-8"))
    if "environment_bindings" not in value:
        return value
    return {
        name: {**info, "path": str((path.parent / info["path"]).resolve())}
        for name, info in value["environment_bindings"].items()
    }


def selected_task_turn(sample: dict, turn: dict) -> bool:
    """A standalone phase includes its history but exports only its own task."""
    selection = sample.get("task_selection")
    return not selection or turn is sample["scenarios"][selection["scenario"]]["turns"][selection["turn"]]


def is_query_sample(sample: object) -> bool:
    """Whether a mapping carries the current nested QueryGen artifact shape."""
    if not isinstance(sample, dict):
        return False
    return any(
        isinstance(scenario, dict) and "turns" in scenario
        for scenario in sample.get("scenarios") or []
    )


def sample_turns(sample: dict) -> list:
    """Return all turns from the current nested scenario schema."""
    return [
        turn
        for scenario in sample.get("scenarios") or []
        for turn in scenario.get("turns") or []
    ]


def sample_narrative(sample: dict) -> str:
    """Return the combined scenario narrative."""
    return "\n\n".join(
        scenario.get("narrative", "")
        for scenario in sample.get("scenarios") or []
        if scenario.get("narrative")
    )


def sample_init_state(sample: dict) -> dict:
    """Return the first scenario's opening state."""
    scenarios = sample.get("scenarios") or []
    return (scenarios[0].get("state") or {}) if scenarios else {}
