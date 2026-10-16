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


# Fitted on the Oct 15 Evalsystem learner outcomes (docs/2026-10-16/plan/task_evolution_before_gradegen.md §6)
EASY_CALLS, EASY_WRITE_VALUES, HARD_WRITE_VALUES = 5, 6, 21
MANY_CHECKS = 3 # Three or more checks add one point; declared levers made the order worse (Oct 16 implementation plan)
DIFFICULTY_LEVELS = ("easy", "medium", "hard")


def _leaves(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def reference_profile(trajectory: list[dict]) -> dict:
    """The work a reference does: calls, write calls, and the substantive values those writes carry."""
    from src.gen.env_gen.checks import is_read_tool  # env_gen imports query_gen, so import lazily
    from src.utils.parser import json_object

    calls = [call for step in trajectory or [] if step.get("role") == "assistant" for call in step.get("tools") or []]
    writes = [call for call in calls if not is_read_tool(str(call.get("name") or "").split("_", 1)[-1])]
    values = [
        value for call in writes for value in _leaves(json_object(call.get("arguments")) or {})
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and len(str(value)) >= 3
    ]
    return {"calls": len(calls), "writes": len(writes), "write_values": len(values)}


def difficulty_level(profile: dict, checks: int) -> str:
    """Write work (0-2 points) plus one point for many checks: at most 1 is easy, 3 is hard."""
    if profile["calls"] <= EASY_CALLS or profile["write_values"] <= EASY_WRITE_VALUES:
        work = 0
    else:
        work = 2 if profile["write_values"] >= HARD_WRITE_VALUES else 1
    score = work + (checks >= MANY_CHECKS)
    return "easy" if score <= 1 else "hard" if score == 3 else "medium"
