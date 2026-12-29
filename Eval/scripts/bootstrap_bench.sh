#!/usr/bin/env bash
set -euo pipefail
root=${BENCH_EVAL_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
export BENCH_EVAL_ROOT="$root" PYTHONPATH="$root/Eval" PYTHONDONTWRITEBYTECODE=1
export GIT_NO_LAZY_FETCH=1
exec python3 - "$@" <<'PY'
import argparse
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

from lib.config import manifest
from lib.paths import P
from lib.run_meta import lock, verify_repo


def run(path, *args, data=None):
    return subprocess.check_output(["git", "-c", "core.autocrlf=false", "-C", str(path), *map(str, args)], input=data)


def from_archive(repo, target):
    """Recreate the release tree and exact signed upstream commit in a shallow repo."""
    with tarfile.open(repo["tarball"], "r:gz") as archive:
        root = None
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if not parts or parts[0] in ("/", ".", "..") or ".." in parts or ".git" in parts:
                raise ValueError("Unsafe archive path")
            if root is None:
                root = parts[0]
            if parts[0] != root:
                raise ValueError("Archive has multiple roots")
            path = target.joinpath(*parts[1:])
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as src, path.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                path.chmod(0o755 if member.mode & 0o111 else 0o644)
            elif member.issym():
                if Path(member.linkname).is_absolute() or not (path.parent / member.linkname).resolve().is_relative_to(target):
                    raise ValueError("Unexpected external archive link")
                path.symlink_to(member.linkname)
            else:
                raise ValueError("Unexpected archive member")
    run(target, "init", "-q")
    run(target, "add", "--force", "--all")
    tree = run(target, "write-tree").decode().strip()
    obj = repo["archive_commit_object"].encode()
    if obj.splitlines()[0].decode() != "tree " + tree:
        raise ValueError("Tarball does not reproduce the pinned Git tree")
    commit = run(target, "hash-object", "-t", "commit", "-w", "--stdin", data=obj).decode().strip()
    if commit != repo["commit"]:
        raise ValueError("Archive commit object mismatch")
    (target / ".git/shallow").write_text(commit + "\n")
    run(target, "update-ref", "--no-deref", "HEAD", commit)
    run(target, "tag", repo["tag"], commit)


def from_client_files(repo, mirror, target):
    """Make a shallow sparse checkout at the genuine upstream commit, entirely offline."""
    kit = P.eval / "scripts/toolathlon_v1.3"
    run(target, "init", "-q")
    # Like a blobless git clone, retain the complete commit/tree graph at this revision.
    run(target, "config", "remote.origin.promisor", "true")
    run(target, "config", "remote.origin.partialclonefilter", "blob:none")
    run(target, "config", "remote.origin.url", repo["url"])
    run(target, "index-pack", "--stdin", "--promisor", data=(kit / "metadata.pack").read_bytes())
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        work = Path(tmp)
        for name, expected in repo["client_blobs"].items():
            path = work / name
            shutil.copyfile(mirror / name, path)
            digest = run(target, "hash-object", path).decode().strip()
            if digest != expected:
                # Reverse only the recorded site edits. Reject any other changes by blob ID.
                subprocess.run(["git", "apply", "--no-index", "-R", "--include=" + name,
                                str(kit / "mirror.patch")], cwd=work, check=True,
                               env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(work.parent)))
            if run(target, "hash-object", "-w", path).decode().strip() != expected:
                raise ValueError(f"Unexpected v1.3 client blob: {name}")
    (target / ".git/shallow").write_text(repo["commit"] + "\n")
    run(target, "config", "core.sparseCheckout", "true")
    (target / ".git/info/sparse-checkout").write_text("/.gitignore\n/eval_client.py\n/simple_client_ws.py\n")
    run(target, "checkout", "-q", "--detach", repo["commit"])


p = argparse.ArgumentParser(description="Publish verified upstream checkouts atomically")
p.add_argument("repositories", nargs="*")
p.add_argument("--fetch", action="store_true", help="Allow fetching a missing commit from its official URL")
p.add_argument("--mirror", metavar="PATH", type=Path, help="Override the mirror for one repository")
a = p.parse_args()
repos = manifest()
names = a.repositories or [key for key in repos if key != "automationbench-1.5"]
if set(names) - repos.keys() or (a.mirror and len(names) != 1):
    p.error("Unknown repository or ambiguous mirror override")
os.umask(0o022)
with lock(P.runtime / "locks/bootstrap"):
    for key in names:
        repo = repos[key]
        dest = P.bench / repo["subpath"]
        if not dest.exists() and not dest.is_symlink():
            mirror = a.mirror or Path(repo["mirror"])
            with tempfile.TemporaryDirectory(dir=P.runtime) as tmp:
                stage = Path(tmp) / key
                stage.mkdir()
                if mirror.is_dir() and subprocess.run(["git","-C",str(mirror),"cat-file","-e",repo["commit"]+"^{commit}"],
                                                     stderr=subprocess.DEVNULL).returncode == 0:
                    # Fetch objects only; never copy the mirror's index, files, hooks or secrets.
                    run(stage, "init", "-q")
                    run(stage, "fetch", "--quiet", "--depth=1", "--no-tags", str(mirror), repo["commit"])
                    run(stage, "checkout", "--quiet", "--detach", repo["commit"])
                elif repo.get("tarball") and Path(repo["tarball"]).is_file():
                    from_archive(repo, stage)
                elif repo.get("client_blobs") and all((mirror / n).is_file() for n in repo["client_blobs"]):
                    from_client_files(repo, mirror, stage)
                elif a.fetch or (mirror.is_file() and not repo.get("tarball")):
                    run(stage, "init", "-q")
                    if mirror.is_file():
                        run(stage, "fetch", "--quiet", str(mirror), "+refs/*:refs/remotes/bootstrap/*")
                    else:
                        run(stage, "fetch", "--quiet", "--depth=1", repo["url"], repo["commit"])
                    run(stage, "checkout", "--quiet", "--detach", repo["commit"])
                else:
                    raise SystemExit(f"{key}: mirror lacks the pinned Git object. Supply --mirror with a checkout/bundle, or --fetch.")
                run(stage, "config", "remote.origin.url", repo["url"])
                verify_repo(stage, repo["commit"])
                stage.rename(dest)
        print(key, verify_repo(dest, repo["commit"]))
PY
