"""Replay-grounded Shapley credit for frozen snapshot environments."""
from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
import json
import math
import os
import random
import sys
import uuid

from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.prefix_features import CreditWorkerPool, serve_credit_worker
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def _replay(manager, initial, turns, subset, final_reply):
    world = dict(initial)
    events = []
    clients = {}
    session = uuid.uuid4().hex
    tools = set(manager.tools.keys())
    # ExitStack closes every client even if a different client's teardown fails.
    with ExitStack() as cleanup:
        for t in sorted(subset):
            for name, arguments in turns[t]:
                if name not in tools:
                    result = f"Unknown function '{name}'. Available tools: {sorted(tools)}"
                else:
                    parsed = arguments
                    invalid = None
                    if isinstance(arguments, str):
                        try:
                            parsed = json.loads(arguments)
                        except (json.JSONDecodeError, TypeError) as exc:
                            invalid = f"Invalid JSON in arguments for '{name}': {exc}"
                    if invalid is not None:
                        result = invalid
                    else:
                        env = manager.resolve_server(name)
                        if env not in clients:
                            client = f"{env}-{session}"
                            manager.get_or_create_client(client, initial[env])
                            cleanup.callback(manager.close_client, client)
                            clients[env] = client
                        result = manager.call_tool(clients[env], name, deepcopy(parsed))
                        world[env] = manager.get_config(clients[env])
                events.append(dict(call_id=2 * len(events), name=name, arguments=arguments, result=result))
        if final_reply is not None and len(turns) - 1 in subset:
            events.append(dict(final_reply, call_id=2 * len(events)))
    return events, world


def compute_rgcc_shapley(grade, manager, initial, trajectory, turn_call_counts, *,
                         perms=16, seed=0, expected_success=None, expected_shaped=None) -> dict:
    """Estimate marginal shaped reward over permutations of the actual sampled turns."""
    if not turn_call_counts or len(turn_call_counts) < 2:
        return {"status": "single_turn"}
    if type(perms) is not int or perms < 1:
        raise ValueError("perms must be a positive integer")
    events = normalize_trajectory(trajectory)
    completed = bool(events and events[-1]["name"] == FINAL_REPLY)
    final_reply = events.pop() if completed else None
    if (any(type(n) is not int or n < 0 for n in turn_call_counts)
            or sum(turn_call_counts) != len(events) or (completed and turn_call_counts[-1])
            or any(e["name"] == FINAL_REPLY for e in events)):
        return {"status": "unaligned"}
    turns = []
    offset = 0
    for count in turn_call_counts:
        turns.append([(e["name"], e["arguments"]) for e in events[offset:offset + count]])
        offset += count

    cache = {}

    def value(subset):
        key = frozenset(subset)
        if key not in cache:
            try:
                replay, world = _replay(manager, initial, turns, key, final_reply) if key else ([], initial)
            except Exception:
                cache[key] = (0.0, 0.0, "replay_error")
                return cache[key]
            # Match terminal compute_tool_reward_fcn semantics (include_final_reply=False);
            # explicit delivery graders still score FINAL_REPLY independently.
            report = grade.evaluate(replay, initial, world)
            cache[key] = (float(report.success), float(report.shaped_reward), report.error)
        return cache[key]

    indices = range(len(turns))
    success, full, error = value(indices)
    if error:
        return {"status": "replay_error" if error == "replay_error" else "grader_error"}
    if ((expected_success is not None and not math.isclose(success, expected_success, rel_tol=0, abs_tol=1e-6))
            or (expected_shaped is not None and not math.isclose(full, expected_shaped, rel_tol=0, abs_tol=1e-5))):
        return {"status": "parity_mismatch"}
    _, empty, error = value(())
    if error:
        return {"status": "replay_error" if error == "replay_error" else "grader_error"}
    rng = random.Random(seed)
    phi = [0.] * len(turns)
    for _ in range(perms):
        order = list(indices)
        rng.shuffle(order)
        subset = set()
        previous = empty
        for t in order:
            subset.add(t)
            _, shaped, error = value(subset)
            if error:
                return {"status": "replay_error" if error == "replay_error" else "grader_error"}
            phi[t] += shaped - previous
            previous = shaped
    return dict(status="ok", shapley_shaped=[v / perms for v in phi], evals=len(cache),
                completed=completed, v_empty=empty, v_full=full)


class RGCCWorkerPool(CreditWorkerPool):
    worker_module = "src.rewards.rgcc_credit"
    default_timeout = 45.


def _rgcc_request(inputs):
    root = inputs.pop("toolagent_root", None)
    if root:
        os.environ["TOOLAGENT_ROOT"] = root
    manager = get_snapshot_tool_manager(inputs.pop("envs"))
    grade = compile_grade_fcn(inputs.pop("code"), execution_timeout=GRADE_TIMEOUT)
    return compute_rgcc_shapley(grade, manager, **inputs)


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    if not hasattr(os, "fork"):
        raise RuntimeError("RGCC replay requires fork isolation")
    serve_credit_worker(_rgcc_request, "worker_error")
