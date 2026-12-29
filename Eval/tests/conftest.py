import os
from pathlib import Path
import subprocess
import sys

import pytest

EVAL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL))


@pytest.fixture
def git_repo(tmp_path):
    path = tmp_path / "source"
    path.mkdir()

    def init(files):
        for name, data in files.items():
            dest = path / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(data)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        subprocess.run(["git", "-C", str(path), "add", "."], check=True)
        subprocess.run(["git", "-C", str(path), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "fixture"], check=True)
        return path
    return init


@pytest.fixture
def isolated(tmp_path):
    root = tmp_path / "Bench_Eval"
    (root / "Bench").mkdir(parents=True)
    (root / "Eval").mkdir()
    (root / "Bench/manifest.json").write_bytes((EVAL.parent / "Bench/manifest.json").read_bytes())
    for name in ("configs", "adapters", "runners", "lib", "serving", "orchestrator"):
        (root / "Eval" / name).symlink_to(EVAL / name)
    return root, dict(os.environ, BENCH_EVAL_ROOT=str(root), PYTHONDONTWRITEBYTECODE="1")
