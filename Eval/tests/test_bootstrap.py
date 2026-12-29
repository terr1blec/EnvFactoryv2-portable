import json
import subprocess

from lib.paths import P
from lib.run_meta import git


def test_bootstrap_uses_git_objects_and_preserves_existing_checkout(isolated, git_repo):
    root, env = isolated
    upstream = git_repo({"tracked": "original"})
    pin = git(upstream, "rev-parse", "HEAD")
    path = root / "Bench/manifest.json"
    data = json.loads(path.read_text())
    data["repositories"]["bfcl"].update(mirror=str(upstream), commit=pin)
    path.write_text(json.dumps(data))
    (upstream / "tracked").write_text("site modification")
    (upstream / "private.env").write_text("private")
    cmd = ["bash", P.eval / "scripts/bootstrap_bench.sh", "bfcl"]
    for _ in range(2):
        subprocess.run(cmd, env=env, check=True)
    clean = root / "Bench/bfcl"
    assert git(clean, "rev-parse", "HEAD") == pin and not git(clean, "status", "--porcelain")
    assert (clean / "tracked").read_text() == "original" and not (clean / "private.env").exists()
    (clean / "tracked").write_text("operator edit")
    result = subprocess.run(cmd, env=env, capture_output=True)
    assert result.returncode and (clean / "tracked").read_text() == "operator edit"
    assert (upstream / "tracked").read_text() == "site modification"
