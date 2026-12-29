import asyncio
import json
import subprocess

import pytest

from src.gen.grade_gen.helpers import _gg_claims, _gg_unclaimed
from src.rewards import tool_reward_fcn as reward


def test_scoped_claims():
    before = {"E": {"items": {"1": {"a": 0, "b": 0}}}}
    after = {"E": {"items": {"1": {"a": 1, "b": 1}}}}
    ref = dict(env="E", collection="items", id="1", fields=["a"], ops=["update"])
    claims = _gg_claims([{"@record": ref}])
    assert _gg_unclaimed(claims, {}, before, after)[0]["fields"] == ["b"]
    assert _gg_unclaimed(claims, {}, before, {"E": {"items": {}}})
    for claim in [("E", "items", "1"), dict(env="E", collection="items", id="1")]:
        assert not _gg_unclaimed(_gg_claims([{"@record": claim}]), {}, before, after)
    claims |= _gg_claims([{"@record": {**ref, "fields": ["b"]}}])
    assert not _gg_unclaimed(claims, {}, before, after)
    assert _gg_unclaimed(set(), {}, {"E": {"items": {}}}, {"E": {"items": {"2": {}}}})[0]["added"] is True
    assert _gg_unclaimed(claims, {}, {"E": {"items": {}}}, {"E": {"items": {"1": {"a": 1}}}})[0]["added"] is True


def test_evidence():
    parse = reward.parse_attempt_evidence
    assert parse({}, "done").provenance == "legacy_reconstructed"
    assert parse({}, "done").completeness == "missing_rollout_state"
    info = dict(executed_trajectory=[], rollout_state={})
    assert parse(info, "done").completeness == "no_op"
    assert parse(info, "done").provenance == "host_executed"
    with pytest.raises(ValueError):
        parse({}, "done", strict_evidence=True)
    assert reward.compute_tool_reward_fcn("x", "done", "[]", strict_evidence=True)["error_category"] == "runtime_error"


def test_empty_rollout_state_does_not_cover_nonempty_opening():
    parse = reward.parse_attempt_evidence
    opening = {"Test": {"value": 0}}
    assert parse({"initial_state": opening, "rollout_state": {}}, "done").completeness == "missing_rollout_state"
    assert parse({
        "initial_state": opening, "rollout_state": {"Test": {"value": 0}}, "executed_trajectory": [],
    }, "done").completeness == "no_op"


def test_seed(monkeypatch):
    monkeypatch.setenv("PYTHONHASHSEED", "12345")
    original = subprocess.run
    def run(args, **kwargs):
        return original([args[0], "-c", "import os,json; print(json.dumps({'seed':os.environ['PYTHONHASHSEED']}))"], **kwargs)
    monkeypatch.setattr(subprocess, "run", run)
    assert reward._grade_in_worker({}) == {"seed": "0"}


@pytest.mark.parametrize("error,category", [(subprocess.TimeoutExpired("worker", 1), "timeout"), (json.JSONDecodeError("bad", "", 0), "worker_error")])
def test_worker_errors(monkeypatch, error, category):
    def fail(payload):
        raise error
    monkeypatch.setattr(reward, "_grade_in_worker", fail)
    result = asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "x", "done", "[]", {"grade_fcn": "bad", "executed_trajectory": [], "rollout_state": {}}))
    assert result["error_category"] == category
    assert result["grader_backend"] == "bound_fcn"


def test_runtime_and_parity():
    code = 'CONSTRAINTS=[]\nSUBGOALS=[{"id":"x","description":"x"}]\ndef evaluate(trajectory, initial_state, final_state):\n return {"constraints":[],"subgoals":[{"id":"x","passed":True,"evidence":{}}]}'
    info = dict(grade_fcn=code, executed_trajectory=[], rollout_state={})
    args = ("x", "done", "[]", info)
    direct = reward.compute_tool_reward_fcn(*args)
    assert direct == asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, *args))
    assert direct["grade_reward"] == 1
    assert direct["length_penalty"] == 0
    info["grade_fcn"] = "bad"
    assert reward.compute_tool_reward_fcn(*args)["error_category"] == "runtime_error"


@pytest.mark.parametrize("rollout_state", [None, {}])
def test_bound_grader_missing_or_empty_rollout_state_is_not_graded(rollout_state):
    code = 'CONSTRAINTS=[]\nSUBGOALS=[{"id":"x","description":"x"}]\ndef evaluate(trajectory, initial_state, final_state):\n return {"constraints":[],"subgoals":[{"id":"x","passed":True,"evidence":{}}]}'
    info = {"grade_fcn": code, "initial_state": {"Test": {"value": 0}}, "executed_trajectory": []}
    if rollout_state is not None:
        info["rollout_state"] = rollout_state
    result = reward.compute_tool_reward_fcn(
        "x", "done", "[]", info,
    )
    assert result["graded"] == 0.0 and result["error_category"] == "missing_rollout_state"


def test_missing_rollout_state_returns_before_spawning_worker(monkeypatch):
    called = []
    monkeypatch.setattr(reward, "_grade_in_worker", lambda payload: called.append(payload))
    result = asyncio.run(asyncio.to_thread(
        reward.compute_tool_reward_fcn,
        "x", "done", "[]",
        {"grade_fcn": "bad", "executed_trajectory": []},
    ))
    assert result["error_category"] == "missing_rollout_state"
    assert called == []
