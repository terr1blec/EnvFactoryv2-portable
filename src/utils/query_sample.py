from copy import deepcopy
import json
from pathlib import Path

from src.data.task_bundle import DRAFT_REWARD, LIFECYCLE, PLAN, RUN, STATUS

_BATCH_METADATA = {PLAN, RUN, STATUS}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_query_sample(path: str | Path, *, require_diagnostics: bool = True) -> dict:
    """Read a task folder, phase or raw sample; evaluation may omit diagnostics."""
    path = Path(path)
    if path.is_file() and path.name in _BATCH_METADATA:
        raise ValueError(f"{path} is batch metadata, not a generated task or sample.")
    if path.is_file() and path.name in {LIFECYCLE, "task.json"}:
        path = path.parent
    if path.is_file():
        return _read(path)
    if (path / LIFECYCLE).is_file():
        return _load_task(path, require_diagnostics=require_diagnostics)
    if (path.parent / LIFECYCLE).is_file():
        return _load_task(path.parent, phase=path.name, require_diagnostics=require_diagnostics)
    raise ValueError(f"{path} is not a generated task, phase or sample.")


def _load_task(folder: Path, phase: str | None = None, *, require_diagnostics: bool = True) -> dict:
    """The whole lifecycle, or the lifecycle as it stood when `phase` committed."""
    sample = _read(folder / LIFECYCLE)
    sample.pop("environment_bindings")
    if (folder / PLAN).is_file():
        sample["plan"] = _read(folder / PLAN)
    # The task's own registry, so tools resolve to its environment snapshot
    sample["environment_config_path"] = str((folder / LIFECYCLE).resolve())
    for si, scenario in enumerate(sample["scenarios"]):
        names = scenario["turns"]
        if phase is not None:
            if phase in names:
                names = names[:names.index(phase) + 1]
                sample["current_turn"] = None
                sample["task_selection"] = {"scenario": si, "turn": len(names) - 1}
                for later in scenario["phases"][int(phase.removeprefix("phase_")) + 1:]:
                    if later["status"] == "done":
                        later["status"] = "pending"
            elif "task_selection" in sample:
                names = []
        scenario["turns"] = [_load_phase(folder / name, require_diagnostics=require_diagnostics) for name in names]
    if phase is not None and "task_selection" not in sample:
        raise ValueError(f"{phase} is not a committed phase of {folder}.")
    return sample


def _load_phase(folder: Path, *, require_diagnostics: bool = True) -> dict:
    turn = _read(folder / "task.json")
    turn["phase"] = folder.name  # The canonical folder, not a copied candidate's phase label.
    for key in ("task_id", "previous_phase"):
        turn.pop(key)
    turn.update(_read(folder / "state.json"))
    diagnostics_path = folder / "construction.json"
    diagnostics = (_read(diagnostics_path) if require_diagnostics or diagnostics_path.exists()
                   else {"construction": {}, "candidates": []})
    best = turn["best_task"]
    # Bytes, so the request and grader keep their exact line endings
    best["query"] = (folder / "task.md").read_bytes().decode("utf-8")
    reward = folder / "reward.py"
    best["grade_fcn_is_draft"] = not reward.is_file()
    best["grade_fcn"] = (reward if reward.is_file() else folder / DRAFT_REWARD).read_bytes().decode("utf-8")
    best["construction"] = diagnostics["construction"]
    turn["tasks"] = sorted([*diagnostics["candidates"], deepcopy(best)],
                           key=lambda task: task["candidate_index"])
    return turn


def query_sample_paths(folder: str | Path) -> list[Path]:
    """Each lifecycle once: task folders under a root, or raw sample JSON files."""
    folder = Path(folder)
    if folder.is_file():
        return [] if folder.name in _BATCH_METADATA else [folder]
    if (folder / LIFECYCLE).is_file() or (folder.parent / LIFECYCLE).is_file():
        return [folder]
    if any((folder / name).is_file() for name in _BATCH_METADATA):  # Failed or planned without committed tasks
        return []
    return sorted([*(path.parent for path in folder.glob(f"*/{LIFECYCLE}")), *folder.glob("*.json")])


def load_environment_registry(path: str | Path) -> dict:
    """Resolve a task's `lifecycle.json` bindings to its environment snapshot."""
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
