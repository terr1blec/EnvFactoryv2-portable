from __future__ import annotations

from datetime import datetime
from copy import deepcopy

from src.gen.query_gen.query import State, WORLD_CLOCK_FIELDS, compare_times
from src.tools.tool_manager import ToolManager
from src.utils.parser import parse_iso_time
from src.tools.world_author import WorldAuthor


def render_materialized_boundary(context, phase_id: str) -> str:
    """Private boundary provenance for the target phase, shared by task authors and outcome judges."""
    scenario = context.current_scenario
    for turn in reversed(scenario.turns):
        advance = turn.advance
        if advance is not None and advance.target_phase_id == phase_id:
            return (
                f"Boundary into {phase_id} at {advance.effective_at}.\n"
                + (advance.summary or "No boundary author summary was recorded.")
                + "\nThis is private author context, not solver evidence or new user authority. "
                  "Use the materialized records and public readback to resolve differences from "
                  "the planned event; do not repeat an unmaterialized name, value or prior outcome."
            )
    return "No earlier boundary for this phase; Seed materializes its opening."


def replay_author_calls(manager, state, calls, *, mode, envs, world_validation_hook=None):
    """Replay the current scoped authoring records; reads are never persisted."""
    author = WorldAuthor(manager, state, envs, mode)
    for call in calls:
        scope = call.get("envs")
        if (call.get("name") != "author_apply_changes"
                or call.get("mode") != mode or not isinstance(scope, list)
                or not all(isinstance(env, str) for env in scope)
                or len(scope) != len(set(scope)) or set(scope) != set(envs)):
            raise ValueError("Invalid authoring record or scope")
        args = call.get("arguments")
        if not isinstance(args, dict) or set(args) != {"edits"}:
            raise ValueError("Invalid authoring arguments")
        author.apply(args["edits"])
    author.validate()
    if world_validation_hook is not None:
        world_validation_hook(manager, deepcopy(author.state))
    return deepcopy(author.state)


class LifecycleRuntime:
    """Move every environment clock between Phases and replay Advance tool calls."""

    def __init__(self, tool_manager: ToolManager, *, world_validation_hook=None):
        self.tool_manager = tool_manager
        self.world_validation_hook = world_validation_hook
        self.world_validation_receipt = None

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
        result = {
            env: self.tool_manager.advance_state(env, env_state, new_time)
            for env, env_state in state.items()
        }
        if self.world_validation_hook is not None:
            self.world_validation_receipt = self.world_validation_hook(self.tool_manager, deepcopy(result))
        return result

