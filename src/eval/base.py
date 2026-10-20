"""Eval manager interface used by the rollout loop (train-side shape: `call_tools`)."""

from __future__ import annotations

from typing import Any, Awaitable, Protocol


EvalRow = tuple[list[dict], dict, dict]


class EvalBackend(Protocol):
    """A benchmark module supplies these three functions; no registry subclass needed."""

    def build_eval_rows(self, args: Any) -> list[EvalRow]: ...

    def create_eval_manager(self, args: Any, metadata: dict) -> "EvalManager": ...

    def grade_sample(self, args: Any, sample: Any, **kwargs: Any) -> dict | Awaitable[dict]: ...


class EvalManager(Protocol):
    tool_schemas: list[dict[str, Any]]
    tools: set[str]
    # Optional `max_steps_per_user_turn: int`: executing more steps in one user turn ends the rollout.

    def call_tools(self, tool_calls: list, tools: set[str], session_id: str) -> list[str]:
        """Execute tool calls; blocking, runs on the tool worker pool."""
        ...

    def take_user_turn(self, metadata: dict) -> list[dict] | None:
        """Pop the next scripted user turn, applying pre-turn side effects (e.g. re-adding held-out functions)."""
        ...

    def close_all(self) -> dict[str, Any]:
        """Release environments and return final per-env state."""
        ...
