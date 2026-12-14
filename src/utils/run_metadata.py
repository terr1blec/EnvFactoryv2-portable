"""Atomic JSON writes and the shared run.json merge, below both task_bundle and provenance."""
import json
import os
import fcntl
import uuid
from pathlib import Path

RUN = "run.json"


def atomic_write(path: Path, value, *, durable: bool = False, default=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{uuid.uuid4().hex}")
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


def merge_run_metadata(folder: Path, *, durable: bool = False, remove=(), **fields) -> dict:
    """Atomically update a batch's accounting without replacing other modules' fields."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / '.run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = {key: value for key, value in {**read_run_metadata(folder), **fields}.items() if key not in remove}
        atomic_write(folder / RUN, record, durable=durable, default=str)
        return record
