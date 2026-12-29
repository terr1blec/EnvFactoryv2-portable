"""Slime-compatible adapter; upstream dependencies live only in the worker.

Slime can continue running on Python 3.12 while AutomationBench uses its own
Python 3.13 environment. One persistent subprocess serves isolated task worlds;
the model and its GPU runtime never enter that subprocess.
"""

from __future__ import annotations

import atexit
import copy
import json
import math
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any


from src.eval.automationbench.protocol import DEFAULT_MODE, PUBLIC_DOMAINS, TOOL_MODES, release_for


def _configuration(args) -> dict[str, Any]:
    release = release_for(args)
    root = getattr(args, "eval_automationbench_root", None) or os.environ.get("AUTOMATIONBENCH_ROOT")
    if not root:
        root = Path(__file__).resolve().parents[4] / release.directory
    root = str(Path(root).expanduser().resolve())
    python = getattr(args, "eval_python", None) or os.environ.get("TOOLAGENT_EVAL_PYTHON")
    python = str(Path(python or Path(root) / ".venv" / "bin" / "python").expanduser().absolute())
    domains = getattr(args, "eval_domains", None) or list(PUBLIC_DOMAINS)
    if isinstance(domains, str):
        domains = [part.strip() for part in domains.split(",") if part.strip()]
    domains = list(dict.fromkeys(d for item in domains for d in (PUBLIC_DOMAINS if item == "public" else (item,))))
    unknown = set(domains) - {*PUBLIC_DOMAINS, "simple"}
    if unknown or not domains:
        raise ValueError(f"Invalid AutomationBench domains: {sorted(unknown) if unknown else domains}")
    ratio_value = getattr(args, "eval_ratio", None)
    ratio = float(1.0 if ratio_value is None else ratio_value)
    if not 0 < ratio <= 1:
        raise ValueError("AutomationBench eval_ratio must be in (0, 1]")
    samples = getattr(args, "eval_samples", None)
    if samples is not None:
        samples = int(samples)
        if samples <= 0:
            raise ValueError("AutomationBench eval_samples must be positive when supplied")
    timeout_value = getattr(args, "eval_worker_timeout", None)
    timeout = float(120.0 if timeout_value is None else timeout_value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("AutomationBench eval_worker_timeout must be finite and positive")
    toolset = getattr(args, "eval_tool_mode", None)
    toolset = DEFAULT_MODE if toolset is None else toolset
    if toolset not in TOOL_MODES:
        raise ValueError(f"AutomationBench eval_tool_mode must be one of {sorted(TOOL_MODES)}")
    return {
        "version": release.version,
        "root": root,
        "python": python,
        "mode": toolset,
        "domains": domains,
        "ratio": ratio,
        "samples": samples,
        "seed": int(getattr(args, "eval_seed", None) if getattr(args, "eval_seed", None) is not None else 42),
        "timeout": timeout,
    }


class WorkerError(RuntimeError):
    """An evaluator/runtime failure, never a model failure or a passing task."""


def _utf8(text: str) -> bytes:
    """Encode a request, joining split surrogate pairs from model text and replacing lone ones with U+FFFD."""
    try:
        return text.encode()
    except UnicodeEncodeError:
        return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace").encode()


class _Worker:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._buffer = bytearray()
        self._sequence = 0
        self._closed = False
        self._diagnostics = ""
        self._stderr = tempfile.TemporaryFile(mode="w+b")
        # Do not inherit provider credentials, proxy settings, or PYTHONPATH.
        # The socket audit guard inside the worker provides a second barrier.
        allowed = ("PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "SYSTEMROOT")
        env = {key: os.environ[key] for key in allowed if key in os.environ}
        env.update({
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "AUTOMATIONBENCH_STRICT_ASSERTIONS": "1",
            "TOKENIZERS_PARALLELISM": "false",
        })
        try:
            self._process = subprocess.Popen(
                [config["python"], "-I", "-u", str(Path(__file__).with_name("worker.py")),
                 "--root", config["root"], "--version", config["version"]],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self._stderr,
                env=env,
                bufsize=0,
            )
            os.set_blocking(self._process.stdin.fileno(), False)
        except OSError as exc:
            self._stderr.close()
            raise WorkerError(
                f"Could not start AutomationBench Python runtime {config['python']!r}; "
                "run scripts/eval/setup_automationbench.sh"
            ) from exc
        try:
            self.description = self.request("load", config=config)
        except BaseException:
            self.close()
            raise

    def _failure(self, message: str) -> WorkerError:
        detail = self._diagnostics
        if not self._stderr.closed:
            self._stderr.flush()
            self._stderr.seek(0, os.SEEK_END)
            length = self._stderr.tell()
            self._stderr.seek(max(0, length - 4000))
            detail = self._stderr.read().decode("utf-8", errors="replace").strip()
            self._diagnostics = detail
        return WorkerError(message + (f"\nWorker diagnostics: {detail}" if detail else ""))

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise self._failure(f"AutomationBench worker exceeded {self.config['timeout']:g}s RPC timeout")
        return remaining

    def _write(self, raw: bytes, deadline: float) -> None:
        remaining = memoryview(raw)
        stdin = self._process.stdin
        while remaining:
            if not select.select([], [stdin], [], self._remaining(deadline))[1]:
                continue
            try:
                written = os.write(stdin.fileno(), remaining)
            except BlockingIOError:
                continue
            if not written:
                raise BrokenPipeError("AutomationBench worker input closed")
            remaining = remaining[written:]

    def _readline(self, deadline: float) -> bytes:
        while b"\n" not in self._buffer:
            stdout = self._process.stdout
            if not select.select([stdout], [], [], self._remaining(deadline))[0]:
                continue
            chunk = os.read(stdout.fileno(), 65536)
            if not chunk:
                raise self._failure(f"AutomationBench worker exited (code {self._process.poll()})")
            self._buffer.extend(chunk)
        line, _, tail = self._buffer.partition(b"\n")
        self._buffer = bytearray(tail)
        return bytes(line)

    def request(self, command: str, **payload) -> Any:
        with self._lock:
            if self._closed or self._process.poll() is not None:
                raise self._failure("AutomationBench worker is unavailable; existing task sessions cannot be resumed")
            self._sequence += 1
            request_id = self._sequence
            # Serialize before the fail-closed block: an unsent request cannot have changed any world.
            raw = _utf8(json.dumps({"id": request_id, "command": command, **payload}, ensure_ascii=False)) + b"\n"
            try:
                deadline = time.monotonic() + self.config["timeout"]
                self._write(raw, deadline)
                result = json.loads(self._readline(deadline))
                if result.get("id") != request_id:
                    raise WorkerError("AutomationBench worker returned an out-of-order response")
                if not result.get("ok"):
                    raise WorkerError(f"AutomationBench {command} failed: {result.get('error', 'unknown error')}")
                return result["result"]
            except (BrokenPipeError, OSError, ValueError, WorkerError) as exc:
                # Never retry a mutation: an interrupted call may already have
                # changed the world. All sessions on this worker fail closed.
                error = exc if isinstance(exc, WorkerError) else self._failure(f"AutomationBench RPC failed: {exc}")
                self.close()
                raise error from (exc if exc is not error else None)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=2)
            for pipe in (self._process.stdin, self._process.stdout):
                if pipe is not None:
                    pipe.close()
            self._failure("")  # Preserve diagnostics for other invalidated managers.
            self._stderr.close()


_WORKERS: dict[str, _Worker] = {}
_WORKERS_LOCK = threading.Lock()


def _get_worker(args) -> _Worker:
    config = _configuration(args)
    key = json.dumps(config, sort_keys=True)
    with _WORKERS_LOCK:
        worker = _WORKERS.get(key)
        if worker is None or worker._closed or worker._process.poll() is not None:
            if worker is not None:
                worker.close()
            worker = _Worker(config)
            _WORKERS[key] = worker
        return worker


def close_workers() -> None:
    """Release persistent evaluators, primarily for shutdown and test isolation."""
    with _WORKERS_LOCK:
        for worker in _WORKERS.values():
            worker.close()
        _WORKERS.clear()


atexit.register(close_workers)


def build_eval_rows(args) -> list[tuple[list[dict], dict, dict]]:
    return [
        (row["prompt"], row["label"], row["metadata"])
        for row in copy.deepcopy(_get_worker(args).description["rows"])
    ]


class AutomationBenchManager:
    def __init__(self, args, metadata: dict) -> None:
        self._worker = _get_worker(args)
        self._task = copy.deepcopy(metadata["automationbench"])
        result = self._worker.request("create", task=self._task)
        self._session = result["session"]
        self.tool_schemas = result["tool_schemas"]
        self.tools = {tool["function"]["name"] for tool in self.tool_schemas}
        self._final_state: dict | None = None

    def call_tools(self, tool_calls: list, tools: set[str], session_id: str) -> list[str]:
        if self._final_state is not None:
            raise WorkerError("AutomationBench task session has already been closed")
        calls = []
        for tool_call in tool_calls:
            if isinstance(tool_call, dict):
                function = tool_call.get("function", tool_call)
                name, arguments = function.get("name"), function.get("arguments")
            else:
                name, arguments = tool_call.name, tool_call.arguments
            calls.append({"name": name, "arguments": arguments})
        return self._worker.request("call", session=self._session, calls=calls, allowed_tools=sorted(tools & self.tools))

    def take_user_turn(self, metadata: dict) -> None:
        return None

    def close_all(self) -> dict:
        if self._final_state is None:
            self._final_state = self._worker.request("close", session=self._session)
        return copy.deepcopy(self._final_state)


def create_eval_manager(args, metadata: dict) -> AutomationBenchManager:
    if metadata.get("eval_name") != "automationbench":
        raise ValueError("Expected an AutomationBench evaluation sample")
    return AutomationBenchManager(args, metadata)


def grade_sample(args, sample, **kwargs) -> dict:
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    task = metadata.get("automationbench")
    final_state = metadata.get("rollout_state")
    if not isinstance(task, dict) or not isinstance(final_state, dict):
        raise WorkerError("AutomationBench grading requires the task contract and actual rollout_state")
    return _get_worker(args).request("grade", task=task, final_state=final_state)
