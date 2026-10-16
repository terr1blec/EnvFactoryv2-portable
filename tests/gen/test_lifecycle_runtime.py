from copy import deepcopy

import pytest

from src.gen.lifecycle.runtime import LifecycleRuntime, replay_author_calls


class FakeToolManager:
    """Minimal current authoring manager."""

    @staticmethod
    def advance_state(_env, state, new_time):
        result = deepcopy(state)
        if isinstance(result.get("current_time"), str):
            result["current_time"] = new_time
        if isinstance(result.get("current_date"), str):
            result["current_date"] = new_time.split("T", 1)[0]
        return result

    @staticmethod
    def authoring_policy(_env):
        return {
            "seed": [],
            "advance": ["/status"],
            "protected": [],
            "collections": {},
        }

    @staticmethod
    def canonicalize_config(_env, state):
        return state

    @staticmethod
    def validate_authoring(*_args):
        return None


def _state():
    return {
        "Apps": {"current_time": "2027-03-10T09:00:00-04:00", "notes": {}},
        "Dates": {"current_date": "2027-03-10", "status": "pending"},
        "Plain": {"records": []},
    }


def test_advance_clocks_moves_every_clock_and_passes_clockless_envs_through():
    runtime = LifecycleRuntime(FakeToolManager())

    moved = runtime.advance_clocks(_state(), "2027-03-12T09:00:00-04:00")

    assert moved["Apps"]["current_time"] == "2027-03-12T09:00:00-04:00"
    assert moved["Dates"]["current_date"] == "2027-03-12"
    assert moved["Plain"] == {"records": []}


def test_replay_after_moving_the_clocks():
    runtime = LifecycleRuntime(FakeToolManager())
    before = _state()

    result = replay_author_calls(
        runtime.tool_manager, runtime.advance_clocks(before, "2027-03-12T09:00:00-04:00"),
        [{
            "name": "author_apply_changes",
            "mode": "advance",
            "envs": ["Dates"],
            "arguments": {"edits": [{
                "env": "Dates",
                "op": "replace",
                "path": "/status",
                "value": "documents_requested",
            }]},
        }],
        mode="advance",
        envs=["Dates"],
    )

    assert before == _state()
    assert result["Dates"] == {
        "current_date": "2027-03-12",
        "status": "documents_requested",
    }


def test_replay_rejects_malformed_or_foreign_calls():
    runtime = LifecycleRuntime(FakeToolManager())

    with pytest.raises(ValueError, match="Invalid authoring record"):
        replay_author_calls(
            runtime.tool_manager, _state(), [{"arguments": {}}], mode="advance", envs=["Dates"],
        )
    with pytest.raises(ValueError, match="Invalid authoring record"):
        replay_author_calls(
            runtime.tool_manager, _state(),
            [{"name": "author_apply_changes", "mode": "advance", "envs": ["Mail"]}],
            mode="advance", envs=["Dates"],
        )


def test_effective_time_follows_the_latest_solver_clock():
    runtime = LifecycleRuntime(FakeToolManager())
    state = _state()
    state["Apps"]["current_time"] = "2027-03-14T10:30:00-04:00"

    assert runtime.effective_time("2027-03-12T09:00:00-04:00", state) == "2027-03-14T10:30:00-04:00"
    assert runtime.effective_time("2027-03-12T09:00:00-04:00", _state()) == "2027-03-12T09:00:00-04:00"
    with pytest.raises(ValueError, match="scheduled_at"):
        runtime.effective_time("soon", _state())
