"""Run provenance: one record per process, shared by every Gen that saves artifacts."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import signal
import subprocess
import sys
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from src.utils.data_root import ROOT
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
_INVOCATION = ("stage", "configs", "models", "telemetry", "outcome", "generation_outcome", "error_type", "error_message", "finished_at")


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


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
    """GEN_RUN_ID lets the EnvGen, EcosystemGen and run_gen processes of one batch share an id."""
    diff = _git("diff", "HEAD") or ""
    return {
        "run_id": os.environ.get("GEN_RUN_ID") or f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}",
        "started_at": utc_now(),
        "argv": _redacted_argv(sys.argv),
        "commit": _git("rev-parse", "HEAD"), # None outside a git checkout
        "dirty_files": (_git("diff", "--name-only", "HEAD") or "").splitlines(),
        "diff_sha256": hashlib.sha256(diff.encode()).hexdigest() if diff else "",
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
    save(**described, **extra)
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
