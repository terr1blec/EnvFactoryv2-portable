"""Turn-boundary grading of host snapshots, isolated from terminal reward."""
from __future__ import annotations

import atexit
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import queue
import selectors
import signal
import subprocess
import sys
import threading
import time

from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn, progress_units
from src.rewards.prefix_copy import prefix_grader
from src.utils.hashing import sha256_json
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def extract_turn_prefix_features(grade, initial, final, trajectory, updates, turn_call_counts,
                                 max_turns, *, fast_prefix=True) -> dict:
    """Counts include the last sampled turn, even if truncated after tool execution."""
    try:
        events = normalize_trajectory(trajectory)
        completed = bool(events and events[-1]["name"] == FINAL_REPLY)
        if completed:
            events.pop()
        if (not turn_call_counts or any(type(n) is not int or n < 0 for n in turn_call_counts)
                or sum(turn_call_counts) != len(updates) or len(events) != len(updates)
                or any(e["name"] == FINAL_REPLY or e["result"] is None for e in events)
                or (completed and turn_call_counts[-1])):
            return {"status": "unaligned"}

        prefix = prefix_grader(grade) if fast_prefix else grade
        # Only vppo_anchor consumes initial_potential; isolate empty-prefix errors
        # so graders requiring >=1 tool event still produce valid prefixes for logit/ridge.
        init_rep = prefix.evaluate([], initial, initial)
        if init_rep.error:
            initial_potential = None
        else:
            init_units = progress_units(init_rep.subgoals, {}, shaped=True)
            initial_potential = (sum(init_units) / max(1, len(init_units))
                                 * float(all(c["passed"] for c in init_rep.constraints))
                                 * float(init_rep.collateral.get("passed", True)))
        world = dict(initial)
        opening = sha256_json(initial, strict=True)
        calls = errors = 0
        features = []
        for t, count in enumerate(turn_call_counts):
            for _ in range(count):
                update = updates[calls]
                if update is not None:
                    if (not isinstance(update, (tuple, list)) or len(update) != 2
                            or not isinstance(update[0], str) or update[0] not in initial
                            or not isinstance(update[1], dict)):
                        return {"status": "invalid_update"}
                    world[update[0]] = update[1]
                errors += is_error_tool_response(events[calls]["result"])
                calls += 1
            if t == len(turn_call_counts) - 1:
                break
            report = prefix.evaluate(events[:calls], initial, world)
            if report.error:
                return {"status": "prefix_error"}
            units = progress_units(report.subgoals, {}, shaped=True)
            features.append(dict(
                p_t=sum(units) / max(1, len(units)),
                c_t=float(all(c["passed"] for c in report.constraints)),
                d_t=float(report.collateral.get("passed", True)),
                t_frac=min(1., (t + 1) / max(1, max_turns)),
                err_rate=errors / max(1, calls),
                state_changed=sha256_json(world, strict=True) != opening,
            ))
        if completed and final is not None and sha256_json(world, strict=True) != sha256_json(final, strict=True):
            return {"status": "state_mismatch"}
        signal = any(f["p_t"] > 1e-6 or f["c_t"] < .5 or f["d_t"] < .5 or f["state_changed"]
                     for f in features)
        return dict(status="ok", features=features, has_prefix_signal=signal,
                    initial_potential=(None if initial_potential is None else float(initial_potential)),
                    completed=completed)
    except Exception:
        return {"status": "prefix_error"}


def _exchange(worker, data, deadline):
    # A grader can hang before reading a large request, or partway through
    # a reply. Bound both pipe directions rather than timing out readline().
    reply = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(worker.stdin, selectors.EVENT_WRITE)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError
            try:
                if data:
                    data = data[os.write(worker.stdin.fileno(), data):]
                    if not data:
                        selector.unregister(worker.stdin)
                        selector.register(worker.stdout, selectors.EVENT_READ)
                else:
                    chunk = os.read(worker.stdout.fileno(), 65536)
                    if not chunk:
                        raise BrokenPipeError
                    reply.extend(chunk)
                    if b"\n" in chunk:
                        result = json.loads(reply)
                        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
                            raise ValueError("Invalid credit worker response")
                        return result
            except BlockingIOError:
                continue


class CreditWorkerPool:
    """Each checked-out slot has one exclusive, lazily started subprocess."""

    worker_module: str
    default_timeout: float

    def __init__(self, worker_count=4):
        if type(worker_count) is not int or worker_count < 1:
            raise ValueError("worker_count must be a positive integer")
        self._idle = queue.Queue()
        self._workers = [None] * worker_count
        for slot in range(worker_count):
            self._idle.put(slot)
        self._lock = threading.Lock()
        self._closed = False
        atexit.register(self.close)

    def _start(self, slot):
        with self._lock:
            if self._closed:
                raise RuntimeError("Credit worker pool closed")
            if self._workers[slot] is not None and self._workers[slot].poll() is not None:
                self._stop(slot)
            if self._workers[slot] is None:
                worker = subprocess.Popen(
                    [sys.executable, "-m", self.worker_module, "--worker"],
                    cwd=Path(__file__).resolve().parents[2], env={**os.environ, "PYTHONHASHSEED": "0"},
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                    start_new_session=True,
                )
                self._workers[slot] = worker
                os.set_blocking(worker.stdin.fileno(), False)
                os.set_blocking(worker.stdout.fileno(), False)
            return self._workers[slot]

    def _stop(self, slot):
        worker = self._workers[slot]
        if worker is not None:
            if hasattr(os, "killpg"):
                try:
                    os.killpg(worker.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            worker.kill()
            worker.wait()
            worker.stdin.close()
            worker.stdout.close()
            self._workers[slot] = None

    def run(self, payload, *, deadline=None):
        limit = time.monotonic() + self.default_timeout if deadline is None else deadline
        try:
            slot = self._idle.get(timeout=max(0., limit - time.monotonic()))
        except queue.Empty:
            return {"status": "timeout"}
        try:
            if time.monotonic() >= limit:
                return {"status": "timeout"}
            try:
                data = memoryview((json.dumps(payload, allow_nan=False) + "\n").encode())
            except (ValueError, TypeError):
                return {"status": "invalid_payload"}
            if time.monotonic() >= limit:
                return {"status": "timeout"}
            worker = self._start(slot)
            return _exchange(worker, data, limit)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            with self._lock:
                self._stop(slot)
            # Leave an empty slot: the next checkout respawns without charging
            # process startup to the request that already missed its deadline.
            return {"status": "timeout" if isinstance(exc, TimeoutError) else "worker_error"}
        finally:
            self._idle.put(slot)

    def close(self):
        with self._lock:
            self._closed = True
            for slot in range(len(self._workers)):
                self._stop(slot)
        atexit.unregister(self.close)


class PrefixWorkerPool(CreditWorkerPool):
    worker_module = "src.rewards.prefix_features"
    default_timeout = GRADE_TIMEOUT

    def run(self, payload, *, deadline=None):
        limit = time.monotonic() + GRADE_TIMEOUT
        return super().run(payload, deadline=limit if deadline is None else min(limit, deadline))


def _prefix_request(inputs):
    grade = compile_grade_fcn(inputs.pop("code"), execution_timeout=GRADE_TIMEOUT)
    return extract_turn_prefix_features(grade, **inputs)


def _run_isolated(line, handler, failure):
    """Run one grading request in a copy-on-write forked child so interpreter-wide
    mutations (e.g. decimal context, sys.modules, random state) never leak across jobs.
    """
    if not hasattr(os, "fork"):
        with redirect_stdout(sys.stderr):
            result = handler(json.loads(line))
        return json.dumps(result, allow_nan=False)

    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r_fd)
        try:
            with redirect_stdout(sys.stderr):
                result = handler(json.loads(line))
            payload = json.dumps(result, allow_nan=False).encode()
        except Exception:
            payload = failure.encode()
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(w_fd, view):]
        finally:
            os.close(w_fd)
            os._exit(0)

    os.close(w_fd)
    chunks = []
    wstatus = 0
    try:
        while True:
            chunk = os.read(r_fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(r_fd)
        try:
            _, wstatus = os.waitpid(pid, 0)
        except ChildProcessError:
            pass
    if not chunks or not (os.WIFEXITED(wstatus) and os.WEXITSTATUS(wstatus) == 0):
        # Child crashed abnormally (e.g. os._exit / signal): terminate worker so pool respawns cleanly.
        os._exit(1)
    return b"".join(chunks).decode()


def serve_credit_worker(handler, error_status):
    failure = json.dumps({"status": error_status})
    for line in sys.stdin:
        try:
            response = _run_isolated(line, handler, failure)
        except Exception:
            response = failure
        print(response, flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    serve_credit_worker(_prefix_request, "prefix_error")
