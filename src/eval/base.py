"""Eval manager interface used by the rollout loop (train-side shape: `call_tools`)."""

from __future__ import annotations

from typing import Any, Protocol


class EvalManager(Protocol):
    tool_schemas: list[dict[str, Any]]
    tools: set[str]

    def call_tools(self, tool_calls: list, tools: set[str], session_id: str) -> list[str]:
        """Execute tool calls; blocking, runs on the tool worker pool."""
        ...

    def take_user_turn(self, metadata: dict) -> list[dict] | None:
        """Pop the next scripted user turn, applying pre-turn side effects (e.g. re-adding held-out functions)."""
        ...

    def close_all(self) -> dict[str, Any]:
        """Release environments and return final per-env state."""
        ...
