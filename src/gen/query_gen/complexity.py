from __future__ import annotations

import json
from typing import Any


def canonical_arguments(value: Any) -> str:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
        return json.dumps(
            parsed,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        return str(value).strip()


def count_tool_calls(trajectory: list[dict]) -> int:
    """Public tool calls the assistant issued in one recorded trajectory."""
    return sum(len(step.get("tools") or []) for step in trajectory if step.get("role") == "assistant")


# Structural workload thresholds only; these buckets do not measure cognitive difficulty.
MIN_WORK_WRITES = 2
MIN_WORK_CAPPED_VALUES = 7
HARD_WRITES = 3
HARD_CAPPED_VALUES = 14
PER_WRITE_VALUE_CAP = 6
MANY_CHECKS = 3
WORKLOAD_LEVELS = ("easy", "medium", "hard", "unassessed")


def leaves(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)
    else:
        yield value


def state_check_count(checks) -> int:
    """Count non-preservation checks; accepts an int or a sequence of TaskCheck/dict objects."""
    if isinstance(checks, int):
        return checks
    count = 0
    for check in checks or ():
        kind = check.get("evidence_kind") if isinstance(check, dict) else getattr(check, "evidence_kind", None)
        if kind != "preservation":
            count += 1
    return count


def reference_profile(trajectory: list[dict]) -> dict:
    """Profile workload from host-observed state changes, never tool names.

    An unchanged state does not prove a pure read: a writer can legitimately do nothing.
    Historical calls without observations remain unknown.
    """
    from src.utils.parser import json_object

    calls = [call for step in trajectory or [] if step.get("role") == "assistant" for call in step.get("tools") or []]
    writes = []
    unknown = observed_noops = 0
    for call in calls:
        changed = call.get("state_changed")
        if changed is True:
            writes.append(call)
        elif changed is False:
            observed_noops += 1
        else:
            unknown += 1
    total_values = 0
    capped_values = 0
    unique_write_tools: set[str] = set()
    write_envs: set[str] = set()
    for call in writes:
        name = str(call.get("name") or "")
        if name:
            unique_write_tools.add(name)
            if "_" in name:
                write_envs.add(name.split("_", 1)[0])
        call_vals = [
            value for value in leaves(json_object(call.get("arguments")) or {})
            if isinstance(value, (str, int, float)) and not isinstance(value, bool) and len(str(value)) >= 3
        ]
        total_values += len(call_vals)
        capped_values += min(len(call_vals), PER_WRITE_VALUE_CAP)
    return {
        "calls": len(calls),
        "writes": len(writes),
        "unknown_effects": unknown,
        "observed_writes": len(writes),
        "observed_noops": observed_noops,
        "source": "structure",
        "calibration": "unmeasured",
        "write_values": total_values,
        "capped_write_values": capped_values,
        "unique_write_tools": len(unique_write_tools),
        "write_envs": len(write_envs),
    }


def workload_level(profile: dict, checks) -> str:
    """Legacy easy/medium/hard structural workload bucket, not measured difficulty.

    Missing effects leave the workload unassessed rather than inventing easy work.
    """
    if profile.get("unknown_effects", 0):
        return "unassessed"
    writes = profile.get("writes", 0)
    capped = profile.get("capped_write_values", profile.get("write_values", 0))
    unique_tools = profile.get("unique_write_tools", writes)
    write_envs = profile.get("write_envs", 1 if writes else 0)
    if writes < MIN_WORK_WRITES or capped < MIN_WORK_CAPPED_VALUES:
        work = 0
    elif writes >= HARD_WRITES and capped >= HARD_CAPPED_VALUES and (
        write_envs >= 2 or unique_tools >= 3 or writes >= 5
    ):
        work = 2
    else:
        work = 1
    score = work + (state_check_count(checks) >= MANY_CHECKS)
    return "easy" if score <= 1 else "hard" if score >= 3 else "medium"
