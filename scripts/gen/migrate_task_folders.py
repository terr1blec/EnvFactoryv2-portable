"""Convert task folders saved by commit 182fda4 (scenario.json + log.json per task) to the current layout.

    python scripts/gen/migrate_task_folders.py task/<task_name> [...]

Each folder is rebuilt beside itself and swapped in only after the new one loads back unchanged.
"""

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.data.task_bundle import save_task  # noqa: E402
from src.tools.tool_manager import ToolManager  # noqa: E402
from src.utils.query_sample import load_query_sample  # noqa: E402


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _old_sample(folder: Path) -> dict:
    """The full lifecycle from the old per-phase bundles; the last phase carries the newest header."""
    phases = sorted(folder.glob("phase_*/scenario.json"), key=lambda path: int(path.parent.name[6:]))
    if not phases:
        raise ValueError(f"{folder} has no saved phases.")
    sample = _read(phases[-1])["context"]
    turns = []
    for path in phases:
        bundle, states = _read(path), _read(path.with_name("state.json"))
        turn = bundle["turn"]
        turn.update({key: states[key] for key in ("init_state", "final_state", "next_state")})
        best = turn["best_task"]
        best["query"] = path.with_name("task.md").read_bytes().decode("utf-8")
        best["grade_fcn"] = path.with_name("reward.py").read_bytes().decode("utf-8")
        turn["tasks"] = [best if task == {"selected": True} else task for task in turn["tasks"]]
        turns.append(turn)
    sample["scenarios"][-1]["turns"] = turns
    sample["scenarios"][-1]["state"] = _read(phases[-1].with_name("state.json"))["scenario_state"]
    sample["plan"] = _read(folder / "scenario.json")
    for key in ("environment_bindings", "task_folder_path", "task_collection_path"):
        sample.pop(key, None)
    return sample


def migrate(folder: Path) -> None:
    sample = _old_sample(folder)
    last = sorted(folder.glob("phase_*/scenario.json"), key=lambda path: int(path.parent.name[6:]))[-1]
    for env in last.parent.glob("envs/*.py"):
        for other in folder.glob(f"phase_*/envs/{env.name}"):
            if other.read_bytes() != env.read_bytes():
                raise ValueError(f"{env.name} differs between phases; migrate {folder} by hand.")
    staged = folder.with_name(folder.name + ".migrating")
    shutil.rmtree(staged, ignore_errors=True)
    manager = ToolManager(str(last), check_determinism=False)
    try:
        save_task(sample, staged, manager)
    finally:
        manager.shutdown()
    for stage, logs in _read(folder / "log.json").items():
        for name, payload in logs.items():
            target = staged / "logs" / stage / re.sub(r"_id[0-9a-f]{8}(?=\.json$)", "", name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(payload, ensure_ascii=True, indent=2), encoding="utf-8")
    loaded = load_query_sample(staged)
    loaded.pop("environment_config_path")
    sample.pop("environment_config_path", None)
    if loaded != sample:
        shutil.rmtree(staged)
        raise ValueError(f"{folder} did not round-trip; left unchanged.")
    shutil.rmtree(folder)
    staged.rename(folder)
    print(f"Migrated {folder}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        migrate(Path(arg))
