from __future__ import annotations

from datetime import datetime

from src.gen.query_gen.query import State, WORLD_CLOCK_FIELDS
from src.tools.tool_manager import AUTHOR_ENV, CLOCK_ENV, ToolManager
from src.utils.parser import parse_iso_time


class LifecycleRuntime:
    """Move every environment clock between Phases and replay Advance tool calls."""

    def __init__(self, tool_manager: ToolManager):
        self.tool_manager = tool_manager

    @staticmethod
    def _time(value: str) -> datetime | None:
        normalized = parse_iso_time(value)
        return datetime.fromisoformat(normalized) if normalized else None

    @classmethod
    def _compare_times(cls, left: str, right: str) -> int:
        left_value = cls._time(left)
        right_value = cls._time(right)
        if left_value is None or right_value is None:
            raise ValueError(f"Cannot compare invalid ISO times {left!r} and {right!r}.")
        if (left_value.tzinfo is None) != (right_value.tzinfo is None):
            left_value = left_value.replace(tzinfo=None)
            right_value = right_value.replace(tzinfo=None)
        return (left_value > right_value) - (left_value < right_value)

    @classmethod
    def _same_time(cls, actual: str, expected: str) -> bool:
        if cls._time(actual) is None or cls._time(expected) is None:
            return False
        if "T" not in actual.strip():
            return cls._time(actual).date() == cls._time(expected).date()
        return cls._compare_times(actual, expected) == 0

    @classmethod
    def discover_clocks(cls, state: State) -> dict[tuple[str, str], str]:
        """Return parseable top-level lifecycle clocks keyed by environment and field."""
        clocks = {}
        for env, env_state in state.items():
            if not isinstance(env_state, dict):
                continue
            for field in WORLD_CLOCK_FIELDS:
                value = env_state.get(field)
                if isinstance(value, str) and cls._time(value) is not None:
                    clocks[(env, field)] = value
        return clocks

    @classmethod
    def effective_time(cls, scheduled_at: str, state: State) -> str:
        """Return the planned time pushed past any Solver-advanced environment clock."""
        if cls._time(scheduled_at) is None:
            raise ValueError(f"Invalid Event scheduled_at value {scheduled_at!r}.")
        effective_at = scheduled_at
        for current in cls.discover_clocks(state).values():
            if cls._compare_times(current, effective_at) > 0:
                effective_at = current
        return effective_at

    def advance_clocks(self, state: State, new_time: str) -> State:
        """Move every environment to `new_time`; environments without a clock pass through unchanged."""
        return {
            env: self.tool_manager.advance_state(env, env_state, new_time)
            for env, env_state in state.items()
        }

    def apply_boundary(self, state: State, calls: list[dict], effective_at: str) -> State:
        """Replay one Advance: move the clocks, then re-execute its recorded tool calls."""
        candidate = self.advance_clocks(state, effective_at)
        client_ids = {}

        def flush_clients() -> None:
            for env, client_id in client_ids.items():
                candidate[env] = self.tool_manager.close_client(client_id)
            client_ids.clear()

        try:
            for index, call in enumerate(calls):
                if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                    raise ValueError(f"Advance call {index} must carry a tool name and arguments.")
                name = call["name"]
                if self.tool_manager.is_author_tool(name):
                    flush_clients()
                    self.tool_manager.apply_author_upsert(candidate, call.get("arguments", {}))
                    continue
                env = self.tool_manager.resolve_server(name)
                if env in {CLOCK_ENV, AUTHOR_ENV}:
                    continue
                if env not in candidate:
                    raise ValueError(f"Advance call {index} targets {env}, which is absent from the state.")
                if env not in client_ids:
                    client_ids[env] = f"{env}-replay-{id(candidate)}"
                    self.tool_manager.get_or_create_client(client_ids[env], candidate[env])
                self.tool_manager.call_tool(client_ids[env], name, call.get("arguments", {}))
        finally:
            flush_clients()
        return candidate
