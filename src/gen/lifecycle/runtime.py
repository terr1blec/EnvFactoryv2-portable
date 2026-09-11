from __future__ import annotations

from datetime import datetime
from copy import deepcopy

from src.gen.query_gen.query import State, WORLD_CLOCK_FIELDS, compare_times
from src.tools.tool_manager import AUTHOR_ENV, CLOCK_ENV, ToolManager
from src.utils.parser import parse_iso_time
from src.tools.world_author import WorldAuthor


def replay_author_calls(manager, state, calls, *, mode, envs):
    """Version 2 records use exactly the live scoped executor; reads never replay."""
    author = WorldAuthor(manager, state, envs, mode)
    for call in calls:
        scope = call.get("envs")
        if (call.get("version") != 2 or call.get("name") != "author_apply_changes"
                or call.get("mode") != mode or not isinstance(scope, list)
                or not all(isinstance(env, str) for env in scope)
                or len(scope) != len(set(scope)) or set(scope) != set(envs)):
            raise ValueError("Invalid version 2 authoring record or scope")
        args = call.get("arguments")
        if not isinstance(args, dict) or set(args) != {"edits"}:
            raise ValueError("Invalid version 2 authoring arguments")
        author.apply(args["edits"])
    author.validate()
    return deepcopy(author.state)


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
        return compare_times(left_value, right_value)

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

    def apply_boundary(self, state: State, calls: list[dict], effective_at: str,
                       *, version: int = 1, envs: list[str] | None = None) -> State:
        """Replay one Advance: move the clocks, then re-execute its recorded tool calls."""
        candidate = self.advance_clocks(state, effective_at)
        if version == 2:
            return replay_author_calls(self.tool_manager, candidate, calls, mode="advance", envs=envs or [])
        if version != 1 or any(isinstance(call, dict) and call.get("version", 1) != 1 for call in calls):
            raise ValueError("Unsupported or mixed authoring record version")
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
                    result = self.tool_manager.apply_author_upsert(candidate, call.get("arguments", {}))
                    if str(result).startswith("Error calling"):
                        raise ValueError(f"Invalid legacy authoring call: {result}")
                    continue
                env = self.tool_manager.resolve_server(name)
                if env in {CLOCK_ENV, AUTHOR_ENV}:
                    continue
                if env not in candidate:
                    raise ValueError(f"Advance call {index} targets {env}, which is absent from the state.")
                if env not in client_ids:
                    client_ids[env] = f"{env}-replay-{id(candidate)}"
                    self.tool_manager.get_or_create_client(client_ids[env], candidate[env])
                result = self.tool_manager.call_tool(client_ids[env], name, call.get("arguments", {}))
                if str(result).startswith("Error calling"):
                    raise ValueError(f"Invalid legacy boundary call: {result}")
        finally:
            flush_clients()
        return candidate
