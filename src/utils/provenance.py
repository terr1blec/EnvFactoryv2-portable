"""Run provenance: one record per process, shared by every Gen that saves artifacts."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import signal
import stat
import subprocess
import sys
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from src.utils.data_root import ROOT, data_root
from src.utils import telemetry
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.run_metadata import RUN, atomic_write, merge_run_metadata, read_run_metadata

logger = logging.getLogger(__name__)

RUN_FOLDER = ROOT / "log_v5" / "runs"
_ENV_PREFIXES = (
    "GEN_", "SCENGEN_", "ENVGEN_", "QUERYGEN_", "GRADEGEN_", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL",
    "ENVIRONMENT_CONFIG", "ECOSYSTEM_", "TOOLAGENT_", "VLLM_MODEL", "VLLM_BASE_URL",
)
_SECRET = re.compile(r"(KEY|_TOKEN|SECRET|PASSWORD|AUTH)$", re.IGNORECASE) # GEN_MAX_TOKENS_CAP is not a secret
_SECRET_FLAG = re.compile(r"(api[-_]?key|secret|password|passwd|auth|access[-_]?token|bearer)", re.IGNORECASE)
_RECORDS: dict[tuple[str, str], dict] = {} # Isolate stages and destinations within this process
_INVOCATION = ("stage", "configs", "models", "telemetry", "outcome", "generation_outcome", "error_type",
               "error_message", "finished_at", "reason_code", "stage_elapsed_seconds")

SOURCE_SCHEME = "git-worktree-v1"
REQUIRE_CLEAN = "GEN_REQUIRE_CLEAN_WORKTREE"
# Gitignored files are never listed; these data folders are excluded even when force-added
_DATA_PATHSPECS = tuple(f":(exclude,glob){folder}/**" for folder in (
    "data", "data_v*", "tasks", "task", "tasks_recovered", "outputs", "log", "log_*", "tmp", "temp"))
_SECRET_FILE = re.compile(rb"(^\.env|\.(pem|key)$)")
_ZERO_MODE = "000000"
_MAX_NESTING = 8 # Submodule levels fingerprinted before the state is recorded unknown
_GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
_STARTUP: dict | None = None # Source state that this process's generation entry already checked


class DirtyWorktreeError(RuntimeError):
    """GEN_REQUIRE_CLEAN_WORKTREE=1 rejected a run whose source differs from its commit."""


def _git_bytes(root: Path, *args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60,
                            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    if result.returncode:
        raise RuntimeError(f"git {args[0]} exited {result.returncode}: {result.stderr.decode(errors='replace').strip()[:200]}")
    return result.stdout


def _require_clean() -> bool:
    return os.environ.get(REQUIRE_CLEAN, "").strip().lower() in {"1", "true", "yes", "on"}


def _excluded(root: Path) -> list[str]:
    excluded = list(_DATA_PATHSPECS)
    try:
        folder = data_root().relative_to(root.resolve())
    except ValueError: # TOOLAGENT_ROOT outside the checkout
        return excluded
    return [*excluded, f":(exclude,literal){folder.as_posix()}"] if folder.parts else excluded


def _raw_changes(root: Path, *args: str, excluded: list[str]) -> dict[bytes, tuple[str, str, str]]:
    """Path -> (status, new mode, new blob id) from `git diff --raw -z`; -z keeps quoted or newline paths intact.

    `--ignore-submodules=none` keeps `diff.ignoreSubmodules` or `.gitmodules` `ignore=` from hiding a dirty submodule.
    """
    parts = _git_bytes(root, "diff", *args, "--raw", "-z", "--no-renames", "--no-abbrev", "--no-ext-diff",
                       "--ignore-submodules=none", "--", *excluded).split(b"\0")
    changes = {}
    for meta, path in zip(parts[0::2], parts[1::2]):
        _, mode, _, blob, status = meta.decode().lstrip(":").split(" ")
        changes[path] = status[0], mode, blob
    return changes


def _nested_excluded(excluded: list[str], path: bytes) -> list[str]:
    """The parent's exclusions that fall inside nested repository `path`, relative to it.

    Exclusions are anchored at the parent root, so one outside `path` cannot match inside it.
    """
    prefix = os.fsdecode(path.rstrip(b"/")) + "/"
    nested = []
    for spec in excluded:
        magic, _, pattern = spec.rpartition(")")
        if pattern.startswith(prefix):
            nested.append(f"{magic}){pattern[len(prefix):]}")
    return nested


def _not_own_repository(repo: Path) -> str | None:
    """None when `repo` is the top level of its own Git repository, else the `unknown:` reason.

    A plain folder (an uninitialized submodule's copy) resolves to the parent repository instead.
    """
    if any(os.environ.get(name) for name in _GIT_LOCATION_ENV): # Would point git at another repository
        return "unknown:git-environment"
    try:
        top = _git_bytes(repo, "rev-parse", "--show-toplevel").rstrip(b"\n")
    except Exception as exc:
        return f"unknown:{type(exc).__name__}"
    return None if os.path.realpath(top) == os.fsencode(os.path.realpath(repo)) else "unknown:not-a-repository"


def _unverified_gitlinks(root: Path, excluded: list[str], reported, seen: tuple[str, ...]) -> dict[bytes, tuple[str, str, str]]:
    """Tracked submodules whose folder holds files but is not its own repository, e.g. a plain copy.

    Git reports nothing for them and their files are not the parent's, so their state is unknown.
    An empty folder (an uninitialized submodule) runs no source and stays pinned.
    """
    unverified = {}
    for line in _git_bytes(root, "ls-files", "--stage", "-z", "--", *excluded).split(b"\0"):
        meta, _, path = line.partition(b"\t")
        if not meta.startswith(b"160000 ") or path in reported:
            continue
        folder = os.path.join(os.fsencode(root), path)
        try:
            with os.scandir(folder) as children:
                populated = any(True for _ in children)
        except FileNotFoundError:
            continue
        except OSError as exc:
            unverified[path] = "X", "head", f"unknown:{type(exc).__name__}"
            continue
        if populated:
            token = _nested_token(Path(os.fsdecode(folder)), _nested_excluded(excluded, path), seen)
            if token.startswith("unknown:"):
                unverified[path] = "X", "head", token
    return unverified


def _nested_token(repo: Path, excluded: list[str], seen: tuple[str, ...]) -> str:
    """Checked-out commit of a submodule or nested repository, plus a digest of its own dirty source.

    Anything that cannot be read as that repository's own state is `unknown:`, never a made-up hash.
    """
    real = os.path.realpath(repo)
    if real in seen or len(seen) > _MAX_NESTING:
        return "unknown:nesting"
    if problem := _not_own_repository(repo):
        return problem
    try:
        head = _git_bytes(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        entries = _source_entries(repo, excluded, (*seen, real))
        if _git_bytes(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip() != head:
            return "unknown:moved"
    except Exception as exc:
        return f"unknown:{type(exc).__name__}"
    if _unknown_paths(entries):
        return "unknown:nested"
    return f"gitlink:{head}" + (f":{_entries_digest(entries)}" if entries else "")


def _worktree_token(root: Path, path: bytes, mode: str, excluded: list[str], seen: tuple[str, ...]) -> str:
    """Mode and sha256 of what the run would execute, read without following symlinks."""
    full = os.path.join(os.fsencode(root), path.rstrip(b"/"))
    try:
        if mode == _ZERO_MODE:
            return "absent"
        if mode == "160000" or path.endswith(b"/"): # Submodule or nested repository
            return _nested_token(Path(os.fsdecode(full)), _nested_excluded(excluded, path), seen)
        if mode == "120000":
            return f"{mode}:{hashlib.sha256(os.readlink(full)).hexdigest()}"
        digest = hashlib.sha256()
        with open(full, "rb") as file:
            for chunk in iter(lambda: file.read(1 << 20), b""):
                digest.update(chunk)
        return f"{mode}:{digest.hexdigest()}"
    except Exception as exc: # Raced away or unreadable: still a change, never a clean tree
        return f"unknown:{type(exc).__name__}"


def _untracked_mode(root: Path, path: bytes) -> str:
    try:
        info = os.lstat(os.path.join(os.fsencode(root), path.rstrip(b"/")))
    except OSError:
        return _ZERO_MODE
    return "120000" if stat.S_ISLNK(info.st_mode) else "100755" if info.st_mode & 0o111 else "100644"


def source_state(root: Path | None = None) -> dict:
    """Commit and source worktree state of a run; never the diff body.

    `diff_sha256` hashes, per changed path in sorted byte order, the index entry (mode and blob, or
    unchanged from HEAD) and the worktree entry (mode and content sha256, or unchanged from the
    index). Two staged patches with the same worktree differ; untracked contents count by bytes.
    A submodule or nested repository counts by its checked-out commit and, recursively, its own
    dirty source. Unknown state (no git, no HEAD, timeout) is recorded and never blocks; a path
    that is dirty but unreadable leaves the tree dirty with `diff_sha256` None and status unknown.
    A tracked submodule folder holding a plain copy is change `X`: `diff_sha256` None and, unless
    another path is dirty, `worktree_clean` None.
    """
    root = Path(root or ROOT)
    excluded = _excluded(root)
    policy = {"scheme": SOURCE_SCHEME, "require_clean": _require_clean(), "excluded": excluded}
    commit = None
    try:
        commit = _git_bytes(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        entries = _source_entries(root, excluded, (os.path.realpath(root),))
    except Exception as exc:
        return {"commit": commit, "worktree_clean": None, "dirty_files": None, "diff_sha256": None,
                "source_provenance": {"status": "unknown", **policy,
                                      "reason": telemetry.redact(f"{type(exc).__name__}: {exc}")[:300]}}
    changes = {_display(path): entries[path][0] for path in sorted(entries)}
    dirty = [path for path, status in changes.items() if status != "X"]
    state = {"commit": commit, "worktree_clean": False if dirty else None if changes else True, "dirty_files": dirty,
             "diff_sha256": _entries_digest(entries) if entries else "",
             "source_provenance": {"status": "known", **policy, "changes": changes}}
    if unknown := _unknown_paths(entries): # Changed or unverifiable, but its content cannot be fingerprinted
        state["diff_sha256"] = None
        state["source_provenance"].update(status="unknown", reason=telemetry.redact(
            "Unreadable source state: " + ", ".join(f"{_display(path)} ({entries[path][2]})" for path in unknown[:5]))[:300])
    return state


def _source_entries(root: Path, excluded: list[str], seen: tuple[str, ...]) -> dict[bytes, tuple[str, str, str]]:
    """Path -> (status, index entry, worktree entry) for every changed or untracked source path of `root`."""
    staged = _raw_changes(root, "--cached", "HEAD", excluded=excluded)
    unstaged = _raw_changes(root, excluded=excluded)
    untracked = [path for path in _git_bytes(root, "ls-files", "--others", "--exclude-standard", "-z",
                                             "--", *excluded).split(b"\0")
                 if path and not _SECRET_FILE.search(os.path.basename(path.rstrip(b"/")))]
    entries = {}
    for path in {*staged, *unstaged}:
        index = f"{staged[path][1]}:{staged[path][2]}" if path in staged else "head"
        worktree = _worktree_token(root, path, unstaged[path][1], excluded, seen) if path in unstaged else "index"
        entries[path] = (staged.get(path) or unstaged[path])[0], index, worktree
    for path in untracked:
        entries[path] = "?", "absent", _worktree_token(root, path, _untracked_mode(root, path), excluded, seen)
    return {**entries, **_unverified_gitlinks(root, excluded, entries, seen)}


def _entries_digest(entries: dict[bytes, tuple[str, str, str]]) -> str:
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(b"\0".join([path, *(field.encode() for field in entries[path])]) + b"\0")
    return digest.hexdigest()


def _unknown_paths(entries: dict[bytes, tuple[str, str, str]]) -> list[bytes]:
    return [path for path in sorted(entries) if entries[path][2].startswith("unknown:")]


def _display(path: bytes) -> str:
    return path.decode("utf-8", "backslashreplace")


def _redacted_argv(argv: list[str]) -> list[str]:
    """argv without URL paths or the values of secret-named flags."""
    kept, hide_next = [], False
    for arg in argv:
        flag, equals, value = arg.partition("=")
        if hide_next:
            kept.append("[redacted]")
        elif equals and flag.startswith("-") and _SECRET_FLAG.search(flag):
            kept.append(f"{flag}=[redacted]")
        else:
            kept.append(telemetry.redact(arg))
        hide_next = arg.startswith("-") and not equals and bool(_SECRET_FLAG.search(arg))
    return kept


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@lru_cache(maxsize=1)
def run_record() -> dict:
    """GEN_RUN_ID lets the EnvGen, EcosystemGen and run_gen processes of one batch share an id.

    Source fields describe process start; each `recorded` invocation captures its own.
    """
    return {
        "run_id": os.environ.get("GEN_RUN_ID") or f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}",
        "started_at": utc_now(),
        "argv": _redacted_argv(sys.argv),
        **source_state(),
        "env": {
            key: telemetry.redact(value) for key, value in sorted(os.environ.items())
            if key.startswith(_ENV_PREFIXES) and not _SECRET.search(key)
        },
    }


def run_id() -> str:
    return run_record()["run_id"]


def save_run_record(stage: str, folder: Path | str = RUN_FOLDER, *, record_path: Path | None = None,
                    **extra) -> Path:
    """Write `<run_id>.<stage>.json`, or merge into a batch's run.json; call again with `finished_at`/outcome to update it."""
    path = Path(record_path) if record_path is not None else Path(folder) / f"{run_id()}.{stage}.json"
    if record_path is not None and path.name != RUN:
        raise ValueError("Batch provenance record_path must name run.json.")
    key = (str(path.resolve()), stage)
    fresh = key not in _RECORDS
    # A record starts when first saved: a pool's later batches do not inherit the process start
    record = _RECORDS[key] = {**run_record(), **_RECORDS.get(key, {"started_at": utc_now()}), "stage": stage, **extra}
    if record_path is None:
        atomic_write(path, record, default=str)
        return path
    previous = read_run_metadata(path.parent)
    attempts = previous.get("attempts", [])
    if fresh and previous.get("started_at"):
        # A resume keeps the earlier invocation's provenance instead of overwriting it
        attempts = [*attempts, {k: previous[k] for k in (*run_record(), *_INVOCATION) if k in previous}]
    # A running invocation carries no outcome, error or finish time from an earlier one
    merge_run_metadata(path.parent, remove=[k for k in _INVOCATION if k not in record],
                       **({"attempts": attempts} if attempts else {}), **record)
    return path


def config_models(*configs) -> dict:
    """Each model alias the configs use, with the model id it resolves to in the environment."""
    return {
        alias: os.environ.get(PROVIDER_MAPPING[alias][0], alias) if alias in PROVIDER_MAPPING else alias
        for config in configs
        for alias in {config.model, *(setting["model"] for setting in config.agent_settings.values() if "model" in setting)}
    }


def _rejection(source: dict) -> DirtyWorktreeError | None:
    """Only a known dirty tree under GEN_REQUIRE_CLEAN_WORKTREE rejects; unknown state proceeds."""
    if source["worktree_clean"] is False and source["source_provenance"]["require_clean"]:
        return DirtyWorktreeError(f"{REQUIRE_CLEAN}=1 and {len(source['dirty_files'])} source file(s) differ from "
                                  f"{source['commit']}: {', '.join(source['dirty_files'][:5])}")
    return None


def _rejected(error: DirtyWorktreeError) -> dict:
    return {"outcome": "rejected", "error_type": type(error).__name__,
            "error_message": telemetry.redact(str(error))[:500], "finished_at": utc_now()}


def generation_startup(stage: str) -> dict:
    """Check the source once at a generation CLI entry, before any batch folder, generator or model.

    A rejection is saved as `<run_id>.<stage>.json` under RUN_FOLDER. After a passing check, later
    `recorded` stages of this process still snapshot their source but do not reject again.
    """
    global _STARTUP
    source = source_state()
    if error := _rejection(source):
        try:
            save_run_record(stage, RUN_FOLDER, **source, **_rejected(error))
        except Exception:
            logger.exception("Run record %s was not saved", stage)
        raise error
    _STARTUP = source
    return source


def terminate(signum, _frame):
    raise SystemExit(128 + signum) # scancel and timeout send SIGTERM; exit through the record's finally


@contextmanager
def recorded(stage: str, *configs, record_path: Path | None = None, **extra):
    """Write the run record now and again at exit with finished_at, the summary and any error type."""
    def save(**fields) -> None:
        try:
            save_run_record(stage, record_path=record_path, **fields)
        except Exception:
            logger.exception("Run record %s was not saved", stage)

    try:
        described = {"configs": {type(c).__name__: asdict(c) for c in configs}, "models": config_models(*configs),
                     "telemetry": {"schema": telemetry.SCHEMA, "log_bucket": telemetry.BUCKET}}
    except Exception:
        logger.exception("Run record %s could not describe its configs", stage)
        described = {}
    source = source_state()
    if _STARTUP is not None: # The entry already checked; this process's own publications never reject
        source["source_provenance"]["startup"] = {key: _STARTUP[key] for key in ("commit", "worktree_clean", "diff_sha256")}
    elif error := _rejection(source):
        save(**described, **source, **extra, **_rejected(error))
        raise error
    save(**described, **source, **extra)
    try:
        previous = signal.signal(signal.SIGTERM, terminate)
    except ValueError: # Not the main thread
        previous = None
    summary = {}
    try:
        yield summary
        summary.setdefault("outcome", "completed")
    except BaseException as exc:
        summary.setdefault("outcome", "interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)) else "failed")
        summary.update(error_type=type(exc).__name__, error_message=telemetry.redact(str(exc))[:500])
        raise
    finally:
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
        save(finished_at=utc_now(), **summary)
