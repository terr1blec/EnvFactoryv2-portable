import hashlib
import uuid
import fcntl
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from lib.config import manifest
from lib.paths import P


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        text=True, stderr=subprocess.PIPE, env=dict(os.environ, GIT_NO_LAZY_FETCH="1")).strip()


def verify_repo(path, expected):
    if path.is_symlink() or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path.resolve():
        raise ValueError(f"Expected an independent checkout at {path}")
    commit = git(path, "rev-parse", "HEAD")
    if commit != expected:
        raise ValueError(f"Wrong upstream commit at {path.name}: {commit}")
    if git(path, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError(f"Dirty upstream checkout: {path.name}")
    return commit


def verify(names=None):
    repos = manifest()
    return {key: verify_repo(P.bench / key, repos[key]["commit"])
            for key in (repos if names is None else names)}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
        except BaseException:
            temp.unlink()
            raise
    temp.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def lock(path, blocking=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield


def implementation(worker, benchmark):
    digest = hashlib.sha256()
    folders = (P.adapters / worker.split(".")[0], P.eval / "lib", P.serving)
    files = [p for folder in folders for p in folder.rglob("*") if p.suffix in (".py", ".sh", ".patch")]
    files.append(P.runners / ("run_" + benchmark + ".py"))
    for path in sorted(files):
        digest.update(str(path.relative_to(P.eval)).encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def record(run, protocol, resume=False):
    path = run / "run_meta.json"
    if path.exists():
        existing = json.loads(path.read_text())
        if not resume or existing["protocol"] != protocol:
            raise ValueError(f"Existing run or incompatible resume at {run}")
        return existing
    if any(child.name not in (".lock", ".suite.lock") for child in run.iterdir()):
        raise ValueError(f"Existing data without a run manifest at {run}")
    meta = {"instance_id": uuid.uuid4().hex, "started_at": now(), "job_id": os.getenv("SLURM_JOB_ID"), "protocol": protocol}
    write_json(path, meta)
    return meta
