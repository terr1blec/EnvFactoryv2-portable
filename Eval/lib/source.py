"""Export only tracked upstream files. Workspaces never share writable inodes with Bench."""
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from lib.config import manifest
from lib.paths import P, beneath
from lib.run_meta import lock, verify_repo


def copy_tracked(source, dest):
    files = subprocess.check_output(["git", "--no-optional-locks", "-C", str(source), "ls-files", "-t", "-z"])
    for raw in files.split(b"\0"):
        if not raw:
            continue
        flag, relative = os.fsdecode(raw).split(" ", 1)
        if flag == "S":  # Upstream paths intentionally absent from a sparse checkout.
            continue
        relative = Path(relative)
        src, target = source / relative, dest / relative
        if src.is_symlink() and (Path(os.readlink(src)).is_absolute() or
                                 not src.resolve().is_relative_to(source.resolve())):
            raise ValueError(f"External upstream symlink: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target, follow_symlinks=False)


def materialize(source, dest, patch=None):
    """Build in a sibling tempdir, publish only after every hunk applies."""
    if dest.resolve().is_relative_to(source.resolve()) or dest.resolve().is_relative_to(P.bench):
        raise ValueError("An export must be outside the upstream checkout")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        tree = Path(scratch) / "source"
        tree.mkdir()
        copy_tracked(source, tree)
        if patch:
            # --no-index alone still observes an enclosing Git worktree's prefix.
            subprocess.run(["git", "apply", "--no-index", "--whitespace=nowarn", str(patch.resolve())],
                           cwd=tree, check=True, env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(tree.parent)))
        tree.rename(dest)


def overlay(repo, adapter):
    commit = manifest()[repo]["commit"]
    verify_repo(P.bench / repo, commit)
    patch = P.adapters / adapter / "hpc4.patch"
    base = beneath(P.runtime / "overlays", P.runtime)
    version = base / ".versions" / (repo + "-" + commit + "-" + hashlib.sha256(patch.read_bytes()).hexdigest())
    target = base / repo
    with lock(base / (repo + ".lock")):
        if not version.is_dir():
            materialize(P.bench / repo, version, patch)
        if target.is_symlink() and target.resolve() == version:
            return version
        if target.exists() and not target.is_symlink():
            raise ValueError(f"Existing unmanaged overlay: {target}")
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            link = Path(tmp) / "current"
            link.symlink_to(version)
            link.replace(target)
    return version


def workspace(run, cfg, instance_id):
    repo = cfg["repository"]
    key = hashlib.sha256((str(run) + ":" + instance_id).encode()).hexdigest()
    dest = beneath(P.runtime / "work" / key / repo, P.runtime)
    if not dest.exists():
        if cfg["name"] in ("mcp_atlas", "claw_eval"):
            source = overlay(repo, cfg["name"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                tree = Path(tmp) / "source"
                shutil.copytree(source, tree, symlinks=True)
                tree.rename(dest)
        else:
            materialize(P.bench / repo, dest)
    return dest
