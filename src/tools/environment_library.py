"""The shared environment library: one locked, crash-recoverable commit path for admissions and revisions."""
from __future__ import annotations

import base64
import asyncio
from contextlib import ExitStack, contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import threading
from typing import Callable, Optional
from uuid import uuid4

from src.utils.run_metadata import merge_run_metadata, read_run_metadata

_held_libraries = threading.local()

async def settle_commit(function, *args, **kwargs):
    """Finish a started filesystem transaction before propagating cancellation."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
        task.result()
        raise


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def pending_receipt(tool_folder) -> Path:
    """A rollback receipt that exists only during a library commit."""
    return Path(tool_folder).parent / ".pending_publication.json"


def atomic_bytes(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with pending.open("wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
        _sync_directory(path.parent)
    finally:
        pending.unlink(missing_ok=True)


def _sync_directory(folder: Path) -> None:
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def library_lock(tool_folder, *, create=True):
    """Lock the parent directory of a tool folder or ecosystem registry, across processes."""
    root = Path(tool_folder).resolve().parent
    if create:
        root.mkdir(parents=True, exist_ok=True)
    held = getattr(_held_libraries, "roots", ())
    if root in held:
        raise RuntimeError(f"Environment library {root} is already locked by this thread")
    descriptor = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        except OSError as exc:
            raise RuntimeError(f"Could not lock environment library {root}; refusing an unlocked transaction") from exc
        _held_libraries.roots = (*held, root)
        yield
    finally:
        _held_libraries.roots = held
        os.close(descriptor)


def _ecosystem_path(path, registry_path, tool_folder):
    if path is None:
        return None
    target = Path(path).resolve()
    if target.suffix != ".json" or not (target.parent == Path(registry_path).resolve().parent
                                        or target.is_relative_to(Path(tool_folder).resolve().parent)):
        raise ValueError("Ecosystem registry must share the environment registry directory or library root")
    return target


def _recoverable_destination(path, registry_path, library_root, batch_run, ecosystem, interface_doc=None):
    if interface_doc and ecosystem and path == Path(interface_doc).resolve():
        return path.suffix == ".md" and path.stem.casefold() != "interface"
    return path in (registry_path, batch_run, ecosystem) or path.is_relative_to(library_root)


def _restore(receipt: dict, registry_path: Path, tool_folder: Path) -> None:
    prepared = []
    batch_run = ((Path(receipt["batch_folder"]) / "run.json").resolve()
                 if receipt.get("batch_folder") else None)
    ecosystem = _ecosystem_path(receipt.get("ecosystem_registry"), registry_path, tool_folder)
    library_root = tool_folder.resolve().parent
    # Validate every restore target and every backup before writing anything.
    for entry in receipt["files"]:
        path = Path(entry["path"]).resolve()
        if not _recoverable_destination(path, registry_path.resolve(), library_root, batch_run, ecosystem, receipt.get("interface_doc")):
            raise ValueError(f"Invalid recovery destination: {path}")
        value = None if entry["before"] is None else base64.b64decode(entry["before"], validate=True)
        if value is not None and sha256_bytes(value) != entry["before_sha256"]:
            raise ValueError(f"Recovery bytes do not match their hash: {path}")
        prepared.append((path, value))
    for path, value in prepared:
        if value is None:
            path.unlink(missing_ok=True)
            if path.parent.is_dir():
                _sync_directory(path.parent)
        else:
            atomic_bytes(path, value)


def _recover(environment_config_path, tool_folder) -> bool:
    """Restore what a dead committer's receipt records; the caller holds the library lock."""
    pending = pending_receipt(tool_folder)
    if not pending.is_file():
        return False
    receipt = json.loads(pending.read_text(encoding="utf-8"))
    if receipt.get("version") != 2:
        raise ValueError("Unknown library recovery receipt")
    registry_path = Path(receipt.get("environment_registry") or environment_config_path).resolve()
    ecosystem = _ecosystem_path(receipt.get("ecosystem_registry"), registry_path, tool_folder)
    lock = (library_lock(ecosystem) if ecosystem and Path(ecosystem).resolve().parent
            != Path(tool_folder).resolve().parent else nullcontext())
    with lock:
        _restore(receipt, registry_path, Path(tool_folder))
    if receipt.get("batch_folder") and Path(receipt["batch_folder"]).is_dir():
        batch = Path(receipt["batch_folder"])
        # _restore recovered the last complete action's record along with its files.
        previous = read_run_metadata(batch).get("evolution") or {}
        merge_run_metadata(batch, durable=True, evolution={
            **previous,
            "outcome": "failed", "reason": "Interrupted publication was recovered; shared environments restored.",
            "changed_environments": previous.get("changed_environments", []),
            "edit_id": previous.get("edit_id") if previous.get("actions") else receipt["edit_id"],
            "recovered_edit_id": receipt["edit_id"]})
    pending.unlink()
    _sync_directory(pending.parent)
    return True


def recover_pending_publication(environment_config_path, tool_folder="envs/tools") -> bool:
    """Restore a crash-interrupted commit before loading any shared ToolManager."""
    if not pending_receipt(tool_folder).is_file():
        return False
    # A live committer held the lock until its receipt was gone
    with library_lock(tool_folder):
        return _recover(environment_config_path, tool_folder)


def capture_sources(registry_path, registry: dict) -> tuple[dict, dict[str, bytes | OSError]]:
    """Capture mutable registry bindings and committed source bytes before module execution.

    A source's parent is its tool folder, matching ``commit``. Multiple libraries are
    captured one at a time, then the registry is rechecked; never hold a second library
    lock while recovery may need an ecosystem lock. Builtin bindings are immutable and
    are not publication/recovery owners. Call before taking any generation library lock.
    """
    if getattr(_held_libraries, "roots", ()):
        raise RuntimeError("Capture shared sources before taking a library publication lock")
    registry_path = Path(registry_path)
    while True:
        folders = {}
        for name, entry in registry.items():
            folder = None if entry.get("mode") == "builtin" else Path(entry["path"]).resolve().parent
            folders.setdefault(folder, []).append(name)
        sources = {}
        for folder, names in folders.items():
            with ExitStack() as locked:
                if folder is not None:
                    try:
                        locked.enter_context(library_lock(folder, create=False))
                    except OSError as exc:
                        sources.update((name, exc) for name in names)
                        continue
                    _recover(registry_path, folder)
                current = json.loads(registry_path.read_bytes())
                if current != registry:
                    break
                for name in names:
                    try:
                        source = Path(registry[name]["path"]).read_bytes()
                    except OSError as exc:
                        sources[name] = exc
                        continue
                    digest = registry[name].get("code_sha256")
                    if digest and sha256_bytes(source) != digest:
                        raise ValueError(f"Registered environment {name} differs from its published source hash")
                    sources[name] = source
        else:
            current = json.loads(registry_path.read_bytes())
            if current == registry:
                return registry, sources
        registry = current


def commit(
    tool_folder, registry_path, files: dict[Path, bytes], update_registry: Callable[[dict], dict], *,
    guard: Optional[Callable[[dict], str]] = None, batch_folder: Optional[Path] = None,
    edit_id: Optional[str] = None, ecosystem_config_path: Optional[Path] = None, interface_doc: Optional[Path] = None,
) -> str:
    """Write ``files`` and the updated registry together under the library lock; return "" or the guard's refusal.

    ``guard`` sees the current registry under the lock. Include the batch outcome in ``files`` so it
    shares the same rollback receipt as the source, history and admission records.
    """
    tool_folder, registry_path = Path(tool_folder), Path(registry_path).resolve()
    with library_lock(tool_folder):
        # Under the lock a leftover receipt is a dead committer's, so every entry point heals it.
        _recover(registry_path, tool_folder)
        ecosystem_config_path = _ecosystem_path(ecosystem_config_path, registry_path, tool_folder)
        lock = (library_lock(ecosystem_config_path) if ecosystem_config_path is not None
                and Path(ecosystem_config_path).resolve().parent != tool_folder.resolve().parent else nullcontext())
        with lock:
            return _commit_locked(tool_folder, registry_path, files, update_registry,
                                  guard=guard, batch_folder=batch_folder, edit_id=edit_id,
                                  ecosystem_config_path=ecosystem_config_path, interface_doc=interface_doc)


def _commit_locked(tool_folder, registry_path, files, update_registry, *, guard, batch_folder, edit_id,
                   ecosystem_config_path, interface_doc=None):
    registry_bytes = registry_path.read_bytes() if registry_path.is_file() else b"{}"
    try:
        registry = json.loads(registry_bytes)
    except ValueError as exc: # Writing back only this entry would erase the library
        raise ValueError(f"Environment registry {registry_path} is not valid JSON; repair it before committing") from exc
    if not isinstance(registry, dict):
        raise ValueError(f"Environment registry {registry_path} must be a JSON object")
    if guard and (refusal := guard(registry)):
        return refusal
    replacements = {**{Path(path).resolve(): value for path, value in files.items()},
                    registry_path: json_bytes(update_registry(registry))}
    library_root = tool_folder.resolve().parent
    batch_run = (Path(batch_folder) / "run.json").resolve() if batch_folder else None
    for path in replacements:
        if not _recoverable_destination(path, registry_path, library_root, batch_run, ecosystem_config_path, interface_doc):
            raise ValueError(f"Invalid publication destination: {path}")
    previous = {path: (path.read_bytes() if path.is_file() else None) for path in replacements}
    previous[registry_path] = registry_bytes if registry_path.is_file() else None
    pending = pending_receipt(tool_folder)
    if pending.exists():
        raise RuntimeError("A pending publication requires recovery before another commit")
    receipt = {"version": 2, "edit_id": edit_id or uuid4().hex,
               "environment_registry": str(registry_path),
               "batch_folder": str(batch_folder) if batch_folder else None,
               "interface_doc": str(Path(interface_doc).resolve()) if interface_doc else None,
               "ecosystem_registry": str(Path(ecosystem_config_path).resolve()) if ecosystem_config_path else None,
               "files": [{"path": str(path), "before": None if old is None else base64.b64encode(old).decode(),
                          "before_sha256": None if old is None else sha256_bytes(old)}
                         for path, old in previous.items()]}
    atomic_bytes(pending, json_bytes(receipt))
    try:
        for path, value in replacements.items():
            atomic_bytes(path, value)
        pending.unlink()
        _sync_directory(pending.parent)
    except BaseException:
        _restore(receipt, registry_path, tool_folder)
        pending.unlink(missing_ok=True)
        _sync_directory(pending.parent)
        raise
    return ""
