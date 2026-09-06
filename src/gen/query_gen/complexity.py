from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from src.utils.tool_result import is_tool_error


@dataclass(frozen=True)
class TrajectoryComplexity:
    model_steps: int
    tool_calls: int
    effective_tool_calls: int
    rejected_tool_calls: int
    repeated_tool_calls: int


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


def measure_trajectory(trajectory: list[dict]) -> TrajectoryComplexity:
    """Count successful, non-duplicate solver calls in one recorded trajectory."""
    model_steps = sum(1 for step in trajectory if step.get("role") == "assistant")
    tool_calls = effective = rejected = repeated = 0
    seen: set[tuple[str, str, str]] = set()

    for index, step in enumerate(trajectory):
        if step.get("role") != "assistant":
            continue
        calls = step.get("tools") or []
        if not calls:
            continue
        responses = []
        if index + 1 < len(trajectory) and trajectory[index + 1].get("role") == "tool":
            responses = trajectory[index + 1].get("tools") or []
        for offset, call in enumerate(calls):
            tool_calls += 1
            response = responses[offset] if offset < len(responses) else {}
            result = response.get("result", "")
            if is_tool_error(result) or response.get("name") != call.get("name"):
                rejected += 1
                continue
            key = (
                str(call.get("name") or ""),
                canonical_arguments(call.get("arguments")),
                str(result),
            )
            if key in seen:
                repeated += 1
                continue
            seen.add(key)
            effective += 1

    return TrajectoryComplexity(
        model_steps=model_steps,
        tool_calls=tool_calls,
        effective_tool_calls=effective,
        rejected_tool_calls=rejected,
        repeated_tool_calls=repeated,
    )
