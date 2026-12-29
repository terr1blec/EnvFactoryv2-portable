"""Tests for opt-in dense shaped_reward and structured grader telemetry in Slime RL."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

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

    bound = _run(_info(1, 0), use_shaped_reward=True, include_grade_digest=True)
    swapped = _run(_info(0, 1), use_shaped_reward=True, include_grade_digest=True)
    first, second = (r.pop("grade_report_sha256") for r in (bound, swapped))
    assert first != second and len(first) == len(second) == 64
    assert bound == swapped == partial_shaped

    non_json = _info(1, 0)
    non_json["grade_fcn"] = SHAPED_GRADE.replace('{"passed": a_ok}', '{"passed": a_ok, "observed": float("nan")}')
    unbound = _run(non_json, use_shaped_reward=True, include_grade_digest=True)
    assert unbound.pop("grade_report_sha256") is None
    assert unbound == partial_shaped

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


@pytest.fixture
def hooks(monkeypatch):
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
    return Sample, slime_reward, post_proc, logged


@pytest.mark.parametrize("reason", ["response_budget", "context_budget", "turn_budget", "step_budget"])
@pytest.mark.parametrize("b,partial", [(0, .5), (1, 1.)])
def test_default_truncation_zeroes_even_successful_state(hooks, reason, b, partial):
    Sample, module, _, _ = hooks
    args = SimpleNamespace(**yaml.safe_load((REPO_ROOT / "configs/slime/slime_config.yaml").read_text()))
    sample = Sample(
        index=0, group_index=0, response="unfinished", label="[]",
        status=Sample.Status.TRUNCATED, remove_sample=False,
        metadata=dict(_info(1, b), termination_reason=reason),
        train_metadata={"malformed_tool_call_spans": [(0, 1)], "repetition_tool_call_spans": [(2, 3)]},
    )
    reward = asyncio.run(module.reward(args, sample))
    assert not sample.remove_sample
    assert reward["raw_partial"] == pytest.approx(partial)
    assert reward["raw_success"] == b
    assert reward["score"] == reward["task_score"] == reward["success"] == 0
    assert reward["penalty_truncation"] == 0
    assert reward["penalty_format"] == .05
    assert reward["penalty_repetition"] == .02


def test_slime_reward_wrapper_and_post_process_log_shaped_variance_gain(hooks):
    Sample, slime_reward, post_proc, logged = hooks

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

    s_half.metadata["step_credit"] = dict(status="ok", active=True, relative_l1=.02, seconds=1,
                                          worker_seconds=.8, queue_seconds=.15)
    s_zero.metadata["step_credit"] = dict(status="zero", seconds=.01)
    s_half.effective_response_length, s_zero.effective_response_length = 88, 60
    s_half.response_length, s_zero.response_length = 120, 90
    post_proc.log_reward_components(2, args, [s_zero, s_half], {}, 1.0)
    m = logged[-1]
    assert m["rollout/step_active_group_fraction"] == 1
    assert m["rollout/step_active_given_nonflat"] == 1
    assert m["rollout/step_seconds_p95"] == 1
    assert m["rollout/step_worker_seconds_ok"] == .8
    assert m["rollout/step_queue_seconds_ok_p95"] == .15
    assert m["rollout/step_eligible"] == 1 and m["rollout/step_fallback_eligible"] == 0
    assert m["rollout/step_relative_l1_nonflat"] == pytest.approx(.01)
    assert m["rollout/generated_tokens_p95"] == 88
    assert "rollout/generated_tokens_per_success" not in m
    s_zero.reward = s_half.reward
    post_proc.log_reward_components(3, args, [s_zero, s_half], {}, 1.0)
    assert logged[-1]["rollout/step_active_groups"] == 0
    s_half.metadata["step_credit"] = dict(status="timeout", seconds=10)
    post_proc.log_reward_components(4, args, [s_zero, s_half], {}, 1.0)
    assert logged[-1]["rollout/step_fallback"] == .5
    assert logged[-1]["rollout/step_fallback_eligible"] == 1
    s_zero.metadata["step_credit"] = dict(status="readonly_effect", seconds=.01)
    s_half.metadata["step_credit"] = dict(status="evidence_mismatch", seconds=.2)
    post_proc.log_reward_components(5, args, [s_zero, s_half], {}, 1.0)
    assert logged[-1]["rollout/step_status_evidence_mismatch"] == 1
    assert logged[-1]["rollout/step_eligible"] == 1
    assert "rollout/step_active_given_nonflat" not in logged[-1]


def group_args(**options):
    return SimpleNamespace(**dict(dict(
        group_rm=True, reward_use_shaped=True, reward_key="score", n_samples_per_prompt=2,
        advantage_estimator="grpo", rewards_normalization=True, grpo_std_normalization=False,
        reward_step_mode="apply", custom_rm_path="src.rollout.slime.reward.reward",
        custom_reward_post_process_path="src.rollout.slime.reward_post_process.post_process_rewards",
        custom_advantage_function_path="src.rollout.slime.advantage.compute_advantages",
    ), **options))


def sample_pair(cls):
    return [cls(index=i, group_index=0, status=cls.Status.COMPLETED, response="done", label="[{}]",
                metadata=dict(_info(1, 0), rollout_stats={"num_tool_calls": 1 + 3 * i}),
                train_metadata={"step_credit_spans": ["stale"]}, remove_sample=False, reward=None,
                _step_trace=SimpleNamespace(error=None, spans=[], blocked=[], updates=[], link_context=None))
            for i in range(2)]


@pytest.mark.parametrize("mode", ["shadow", "apply"])
def test_flat_group_avoids_only_zero_effect_workers(hooks, monkeypatch, mode):
    from src.rewards import step_credit
    Sample, module, post, logged = hooks
    monkeypatch.setattr(step_credit, "in_worker", lambda *a, **kw: pytest.fail("unexpected worker"))
    args = group_args(reward_step_mode=mode)
    samples = sample_pair(Sample)
    samples[0].train_metadata["malformed_tool_call_spans"] = [(0, 1)]
    result = asyncio.run(module.reward(args, samples))
    for s, reward in zip(samples, result, strict=True):
        assert reward["score"] == .5 and "grade_report_sha256" not in reward
        assert s.metadata["step_credit"]["status"] == "flat_group"
        assert not hasattr(s, "_step_trace") and "step_credit_spans" not in s.train_metadata
        s.reward = reward
    assert samples[0].train_metadata["malformed_tool_call_spans"] == [(0, 1)]
    assert post.post_process_rewards(args, samples) == ([.5, .5], [0., 0.])
    post.log_reward_components(0, args, samples, {}, 1.)
    assert logged[-1]["rollout/step_status_flat_group"] == 2
    assert logged[-1]["rollout/step_eligible"] == logged[-1]["rollout/step_fallback"] == 0
    samples[0].reward["score"] -= 1e-10
    with pytest.raises(ValueError, match="nonzero advantage"):
        post.post_process_rewards(args, samples)
    with pytest.raises(ValueError, match="retained"):
        asyncio.run(module.reward(args, samples))


@pytest.mark.parametrize("case", ["penalty", "truncated", "removed", "mixed", "short", "custom", "zero"])
def test_group_skip_uses_exact_centered_post_penalty_scores(hooks, monkeypatch, case):
    from src.rewards import step_credit
    Sample, module, post, _ = hooks
    count = []

    def worker(payload, **kwargs):
        count.append(payload["expected"]["grade_report_sha256"])
        return {"status": "no_final"}

    monkeypatch.setattr(step_credit, "in_worker", worker)
    args = group_args()
    samples = sample_pair(Sample)
    if case == "penalty":
        args.reward_length_penalty_per_call = 1e-10
    elif case == "truncated":
        samples[1].status = Sample.Status.TRUNCATED
    elif case == "removed":
        samples[1].remove_sample = True
    elif case == "mixed":
        samples[1].group_index = 1
    elif case == "short":
        args.n_samples_per_prompt = 4
    elif case == "custom":
        args.custom_reward_post_process_path = "external.center"
    elif case == "zero":
        for s in samples:
            s.metadata = _info(0, 0)
    outcomes = asyncio.run(module.reward(args, samples))
    for s, r in zip(samples, outcomes, strict=True):
        s.reward = r
    assert len(count) == {"removed": 0, "truncated": 1, "zero": 0}.get(case, 2)
    assert all(len(d) == 64 for d in count)
    assert all(not hasattr(s, "_step_trace") for s in samples)
    _, centered = post.post_process_rewards(args, samples)
    if case == "penalty":
        assert 0 < centered[0] < 1e-6
    if case == "removed":
        assert samples[0].metadata["step_credit"]["status"] == "flat_group"
    if case == "zero":
        assert all(s.metadata["step_credit"]["status"] == "zero" for s in samples)


def test_group_rejects_partial_rollouts_and_nested_samples(hooks):
    Sample, module, _, _ = hooks
    with pytest.raises(TypeError, match="flat list"):
        asyncio.run(module.reward(group_args(), [sample_pair(Sample)]))
    with pytest.raises(ValueError, match="partial rollout"):
        asyncio.run(module.reward(group_args(partial_rollout=True), sample_pair(Sample)))
    mixed = sample_pair(Sample)
    mixed[1].custom_rm_path = "external.grade"
    with pytest.raises(ValueError, match="sample-specific"):
        asyncio.run(module.reward(group_args(), mixed))
