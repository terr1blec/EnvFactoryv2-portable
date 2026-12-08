"""Atomic run.json merges and read-only finalization evidence, below task_bundle/provenance."""
import json
import os
from pathlib import Path

RUN = "run.json"


def atomic_write(path: Path, value, *, durable: bool = False, default=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    if isinstance(value, bytes):
        pending.write_bytes(value)
    else:
        pending.write_text(value if isinstance(value, str) else json.dumps(
            value, ensure_ascii=False, indent=2, default=default,
        ), encoding="utf-8")
    if durable:
        with pending.open("rb") as stream:
            os.fsync(stream.fileno())
    pending.replace(path)
    if durable:
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def read_run_metadata(folder: Path) -> dict:
    path = Path(folder) / RUN
    if not path.exists():
        return {}
    previous = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(previous, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return previous


def inspect_run_metadata(folder: Path) -> dict:
    """Report recorded finalization, never infer a live process or finish time from stale JSON.

    A supervisor must establish current activity separately. This read-only view also
    exposes status-only interruption evidence left by a process that never finalized.
    """
    folder = Path(folder)
    if folder.is_file():
        folder = folder.parent
    record = read_run_metadata(folder)
    path = folder / "status.json"
    status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    recorded_outcome, status_outcome = record.get("outcome"), status.get("outcome")
    finished = record.get("finished_at")
    if not record and not status:
        outcome, reason = "unreconciled", "missing_records"
    elif not finished:
        outcome = "interrupted" if status_outcome == "interrupted" else "unreconciled"
        reason = "missing_finalization"
    elif status_outcome not in {
        "completed": {"completed"}, "partial": {"partial", "blocked"},
        "failed": {"failed", "blocked"}, "interrupted": {"interrupted"},
    }.get(recorded_outcome, set()):
        outcome, reason = "unreconciled", "terminal_record_mismatch"
    else:
        outcome, reason = recorded_outcome, status.get("reason_code") or record.get("reason_code", "")
    return {
        "folder": str(folder), "run_id": record.get("run_id"),
        "outcome": outcome, "reason_code": reason,
        "recorded_outcome": recorded_outcome, "status_outcome": status_outcome,
        "started_at": record.get("started_at"), "finished_at": finished,
        "activity": "unverified",  # Neither timestamps nor a saved running label prove liveness.
    }


def merge_run_metadata(folder: Path, *, durable: bool = False, remove=(), **fields) -> dict:
    """Atomically update a batch's accounting without replacing other modules' fields."""
    record = {key: value for key, value in {**read_run_metadata(folder), **fields}.items() if key not in remove}
    atomic_write(Path(folder) / RUN, record, durable=durable, default=str)
    return record
