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
