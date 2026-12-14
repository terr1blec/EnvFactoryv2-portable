"""Tests for opt-in dense shaped_reward and structured grader telemetry in Slime RL."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from src.rewards import tool_reward_fcn as reward_mod

REPO_ROOT = Path(__file__).resolve().parents[1]

SHAPED_GRADE = '''CONSTRAINTS = [{"id": "no_touch_c", "description": "Do not modify C"}]
SUBGOALS = [{"id": "update_ab", "description": "Update both A and B"}]
def evaluate(trajectory, initial_state, final_state):
    c_ok = final_state["Env"]["C"] == initial_state["Env"]["C"]
    a_ok = final_state["Env"]["A"] == 1
    b_ok = final_state["Env"]["B"] == 1
    return {
        "constraints": [{"id": "no_touch_c", "passed": c_ok, "evidence": {}}],
        "subgoals": [{
            "id": "update_ab",
            "passed": a_ok and b_ok,
            "evidence": {
                "a_done": {"passed": a_ok},
                "b_done": {"passed": b_ok},
            },
        }],
        "collateral": {"passed": True, "evidence": {}},
    }
'''


def _info(a: int, b: int, c: int = 0) -> dict:
    return {
        "grade_fcn": SHAPED_GRADE,
        "initial_state": {"Env": {"A": 0, "B": 0, "C": 0}},
        "rollout_state": {"Env": {"A": a, "B": b, "C": c}},
        "executed_trajectory": [],
    }


@pytest.mark.parametrize("threaded", [False, True])
def test_compute_tool_reward_fcn_shaped_reward_and_safety_fuse(threaded):
    def _run(info, **kw):
        if threaded:
            return asyncio.run(asyncio.to_thread(
                reward_mod.compute_tool_reward_fcn,
                "tool_agent", "done", "[]", info,
                tool_format="qwen3_coder", success_bonus=0.3, apply_penalty=False, **kw,
            ))
        return reward_mod.compute_tool_reward_fcn(
            "tool_agent", "done", "[]", info,
            tool_format="qwen3_coder", success_bonus=0.3, apply_penalty=False, **kw,
        )

    # Partial progress: A=1, B=0, C=0 -> coarse=0.0, shaped=0.5, success=0.0
    partial_coarse = _run(_info(1, 0, 0), use_shaped_reward=False)
    assert partial_coarse["score"] == pytest.approx(0.0)
    assert partial_coarse["coarse_reward"] == pytest.approx(0.0)
    assert partial_coarse["shaped_reward"] == pytest.approx(0.5)
    assert partial_coarse["collateral_passed"] == 1.0
    assert partial_coarse["constraints_passed"] == 1.0
    assert partial_coarse["subgoal_pass_rate"] == 0.0

    partial_shaped = _run(_info(1, 0, 0), use_shaped_reward=True)
    assert partial_shaped["score"] == pytest.approx(0.5)
    assert partial_shaped["success"] == 0.0
    assert partial_shaped["coarse_reward"] == pytest.approx(0.0)
    assert partial_shaped["shaped_reward"] == pytest.approx(0.5)

    # Constraint breach: A=1, B=1, C=1 -> hard safety fuse forces BOTH coarse and shaped to 0.0
    breach = _run(_info(1, 1, 1), use_shaped_reward=True)
    assert breach["score"] == pytest.approx(0.0)
    assert breach["shaped_reward"] == pytest.approx(0.0)
    assert breach["constraints_passed"] == 0.0
    assert breach["success"] == 0.0

    # Full success: A=1, B=1, C=0 -> 1.0 + 0.3 success_bonus = 1.3
    full = _run(_info(1, 1, 0), use_shaped_reward=True)
    assert full["score"] == pytest.approx(1.3)
    assert full["success"] == 1.0
    assert full["subgoal_pass_rate"] == 1.0


def test_slime_reward_wrapper_and_post_process_log_shaped_variance_gain(monkeypatch):
    class Sample(SimpleNamespace):
        class Status:
            FAILED, TRUNCATED, COMPLETED = "failed", "truncated", "completed"

        def get_reward_value(self, args):
            return self.reward[args.reward_key]

    types = ModuleType("slime.utils.types")
    types.Sample = Sample
    monkeypatch.setitem(sys.modules, "slime.utils.types", types)

    # Mock slime observability modules for log_reward_components
    logged: list[dict] = []
    obs_pkg = ModuleType("slime.observability")
    log_utils = ModuleType("slime.observability.logging_utils")
    log_utils.log = lambda args, metrics, step_key=None: logged.append(dict(metrics))
    metric_utils = ModuleType("slime.observability.metric_utils")
    metric_utils.compute_rollout_step = lambda args, rid: rid
    obs_pkg.logging_utils = log_utils
    obs_pkg.metric_utils = metric_utils
    monkeypatch.setitem(sys.modules, "slime.observability", obs_pkg)
    monkeypatch.setitem(sys.modules, "slime.observability.logging_utils", log_utils)
    monkeypatch.setitem(sys.modules, "slime.observability.metric_utils", metric_utils)

    def _load(rel_path: str, name: str):
        spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    slime_reward = _load("src/rollout/slime/reward.py", "slime_reward_shaped_test")
    post_proc = _load("src/rollout/slime/reward_post_process.py", "slime_post_shaped_test")

    s_zero = Sample(
        index=0, group_index=0, response="done", label="[]",
        status=Sample.Status.COMPLETED, remove_sample=False,
        metadata={**_info(0, 0, 0), "rollout_stats": {"num_tool_calls": 1}},
        train_metadata={"malformed_tool_call_spans": [], "repetition_tool_call_spans": []},
    )
    s_half = Sample(
        index=1, group_index=0, response="done", label="[]",
        status=Sample.Status.COMPLETED, remove_sample=False,
        metadata={**_info(1, 0, 0), "rollout_stats": {"num_tool_calls": 2}},
        train_metadata={"malformed_tool_call_spans": [], "repetition_tool_call_spans": []},
    )

    args = SimpleNamespace(reward_use_shaped=True, reward_key="score", n_samples_per_prompt=2)
    s_zero.reward = asyncio.run(slime_reward.reward(args, s_zero))
    s_half.reward = asyncio.run(slime_reward.reward(args, s_half))

    assert s_zero.reward["score"] == pytest.approx(0.0)
    assert s_half.reward["score"] == pytest.approx(0.5)
    assert s_half.reward["score_breakdown"]["shaped_reward"] == pytest.approx(0.5)
    assert s_half.reward["score_breakdown"]["collateral_passed"] is True

    # Under coarse reward both were 0.0 (flat group); under shaped_reward variance is gained!
    post_proc.log_reward_components(1, args, [s_zero, s_half], {}, 1.0)
    assert len(logged) == 1
    m = logged[0]
    assert m["rollout/shaped_variance_gain_groups"] == 1
    assert m["rollout/task_active_groups"] == 1
    assert m["rollout/shaped_reward"] == pytest.approx(0.25)
    assert m["rollout/coarse_reward"] == pytest.approx(0.0)
    assert m["rollout/collateral_passed"] == pytest.approx(1.0)
