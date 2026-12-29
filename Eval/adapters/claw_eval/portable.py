"""Stage pinned Claw fixture data separately from pristine source and freeze the cohort."""
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile

import yaml
from huggingface_hub import hf_hub_download

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lib.paths import P, beneath

REVISION = "ca978fd82edb77d52f26f4ccf3f9684a8df84341"


def fixtures(runtime, source):
    target = runtime / "fixtures"
    if target.is_symlink():
        raise ValueError("Refusing linked HPC4 fixtures")
    marker = target / (".portable-" + REVISION)
    if not marker.is_file():
        if target.exists():
            raise ValueError("Unexpected existing fixture project")
        archive = hf_hub_download("claw-eval/Claw-Eval", "data/fixtures.tar.gz",
                                  repo_type="dataset", revision=REVISION)
        with tempfile.TemporaryDirectory(dir=runtime) as scratch:
            tree = Path(scratch) / "archive"
            tree.mkdir()
            with tarfile.open(archive, "r:gz") as data:
                data.extractall(tree, filter="data")
            unpacked = tree / "fixtures" if (tree / "fixtures").is_dir() else tree
            tasks = unpacked / "tasks" if (unpacked / "tasks").is_dir() else unpacked
            # Tracked graders, configs and mock services take precedence over archive data.
            project = Path(scratch) / "project"
            project.mkdir()
            tasks.rename(project / "tasks")
            shutil.copytree(source, project, dirs_exist_ok=True)
            (project / marker.name).touch()
            project.rename(target)
    return target / "tasks"


def cohort(tasks):
    catalog = {p.parent.name: p for p in sorted(tasks.glob("*/task.yaml"))}
    if os.getenv("CLAW_TASKS_FILE"):
        selected = Path(os.environ["CLAW_TASKS_FILE"]).read_text().splitlines()
    else:
        selected = []
        for name, path in catalog.items():
            raw = path.read_text()
            if "general" in (yaml.safe_load(raw).get("tags") or []) and not any(
                    marker in raw for marker in ("SERP_DEV_KEY", "web_search_serp", "serper.dev", "novada")):
                selected.append(name)
    if not selected or len(set(selected)) != len(selected) or set(selected) - catalog.keys():
        raise ValueError("Expected unique known Claw tasks")
    if len(selected) != int(os.getenv("CLAW_TASK_COUNT", len(selected))):
        raise ValueError("Wrong Claw cohort size")
    return selected


if __name__ == "__main__":
    runtime = beneath(P.runtime / "claw", P.runtime)
    runtime.mkdir(exist_ok=True)
    selected = cohort(fixtures(runtime, Path(sys.argv[1])))
    frozen = runtime / "tasks.txt"
    if frozen.is_symlink() or (frozen.exists() and frozen.read_text().splitlines() != selected):
        raise ValueError("Refusing to overwrite a different frozen Claw cohort")
    frozen.write_text("\n".join(selected) + "\n")
    print(f"Portable Claw: export CLAW_TASK_COUNT={len(selected)}")
