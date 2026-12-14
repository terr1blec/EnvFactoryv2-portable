"""Generated training graders stay bounded when called from Slime executor threads."""

import asyncio
import importlib.util
import os
import json
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from src.rewards import tool_reward_fcn as reward
from src.rewards.penalty import calculate_penalty, calculate_penalty_components


GRADE = '''CONSTRAINTS = []
SUBGOALS = [{"id": "value", "description": "increment value"}]
def evaluate(trajectory, initial_state, final_state):
    print("grader output is not the result protocol")
    return {"constraints": [], "subgoals": [{"id": "value", "passed": final_state["Test"]["value"] == 1, "evidence": {}}]}
'''


def payload(code=GRADE):
    return {"grade_fcn": code, "initial_state": {"Test": {"value": 0}}, "rollout_state": {"Test": {"value": 1}}, "executed_trajectory": []}


def test_threaded_worker_matches_main_thread_reward_and_is_independent_of_cwd(monkeypatch, tmp_path):
    expected = reward.compute_tool_reward_fcn("tool_agent", "done", "[]", payload(), tool_format="qwen3_coder", success_bonus=0.3)
    monkeypatch.chdir(tmp_path)
    result = asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", "done", "[]", payload(), tool_format="qwen3_coder", success_bonus=0.3))
    assert result == expected
    assert result["graded"] == result["success"] == 1.0
    assert result["score"] == 1.3


def test_length_tolerance_ratio_frees_calls_in_proportion_to_the_reference():
    assert calculate_penalty(20, 15, 0) == pytest.approx(0.15)
    assert calculate_penalty(22, 15, 0, 0.5) == 0.0
    assert calculate_penalty(25, 15, 0, 0.5) == pytest.approx(0.15)
    assert calculate_penalty(5, 2, 0, 0.5) == pytest.approx(0.05)
    assert calculate_penalty(60, 15, 0, 0.5) == 0.5


def test_length_and_format_penalties_have_independent_scales_and_caps():
    assert calculate_penalty_components(
        60, 15, 3, 0.5, length_penalty_per_call=0.0,
        format_penalty_per_call=0.04, format_penalty_max=0.1,
    ) == pytest.approx((0.0, 0.1))
    options = dict(length_penalty_per_call=0.02, length_penalty_max=0.03,
                   format_penalty_per_call=0.04, format_penalty_max=0.07)
    assert calculate_penalty_components(60, 15, 3, 0.5, **options) == pytest.approx((0.03, 0.07))


@pytest.mark.parametrize("value", [-0.1, float("inf"), float("nan")])
def test_penalty_scales_must_be_finite_and_nonnegative(value):
    with pytest.raises(ValueError, match="finite and nonnegative"):
        calculate_penalty_components(10, 2, 1, format_penalty_per_call=value)


@pytest.mark.parametrize("ratio, score", [(0.0, 1.2), (0.5, 1.3)])
def test_threaded_worker_applies_the_length_tolerance_ratio(ratio, score):
    call = "<tool_call><function=test_add><parameter=amount>2</parameter></function></tool_call>"
    ground_truth = json.dumps([{"name": "test_add", "arguments": {"amount": 2}}] * 8)
    arguments = ("tool_agent", call * 12, ground_truth, payload())
    options = dict(tool_format="qwen3_coder", success_bonus=0.3, length_tolerance_ratio=ratio)
    direct = reward.compute_tool_reward_fcn(*arguments, **options)
    threaded = asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, *arguments, **options))
    assert threaded == direct
    assert threaded["score"] == pytest.approx(score)


@pytest.fixture
def slime_reward(monkeypatch):
    class Sample(SimpleNamespace):
        class Status:
            FAILED, TRUNCATED, COMPLETED = "failed", "truncated", "completed"

        def get_reward_value(self, args):
            return self.reward[args.reward_key]

    types = ModuleType("slime.utils.types")
    types.Sample = Sample
    monkeypatch.setitem(sys.modules, "slime.utils.types", types)
    path = Path(__file__).resolve().parents[1] / "src/rollout/slime/reward.py"
    spec = importlib.util.spec_from_file_location("toolagent_reward_wrapper_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, Sample


@pytest.mark.parametrize("code", [GRADE, ""])
@pytest.mark.parametrize("length_rate", [0.0, 0.02])
def test_slime_keeps_split_penalties_out_of_shared_grader_and_rule_rewards(slime_reward, code, length_rate):
    module, Sample = slime_reward
    call = "<tool_call><function=test_add><parameter=amount>2</parameter></function></tool_call>"
    sample = Sample(
        index=0, response=call * 12 + "<tool_call>broken</tool_call>",
        label=json.dumps([{"name": "test_add", "arguments": {"amount": 2}}] * 8),
        status=Sample.Status.COMPLETED, remove_sample=False,
        metadata={**payload(code), "final_state": {"Test": {"value": 1}}, "rollout_stats": {"num_tool_calls": 12}},
        train_metadata={"malformed_tool_call_spans": [(0, 1), (2, 3), (4, 5)]},
    )
    result = asyncio.run(module.reward(SimpleNamespace(
        reward_length_penalty_per_call=length_rate, reward_length_penalty_max=0.03,
    ), sample))
    assert result["task_score"] == pytest.approx(1.3)
    assert result["penalty_format"] == pytest.approx(0.1)
    assert result["penalty"] == result["penalty_length"] == pytest.approx(0.03 if length_rate else 0.0)
    assert result["score"] == pytest.approx(1.27 if length_rate else 1.3)
    assert not sample.remove_sample


@pytest.mark.parametrize("grader_error", [0.0, 1.0])
def test_slime_excludes_all_ungraded_samples_without_losing_failure_diagnostics(slime_reward, monkeypatch, grader_error):
    module, Sample = slime_reward
    captured = {}

    def grade(*args, **kwargs):
        captured.update(kwargs)
        return {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 0.0, "grader_error": grader_error}

    monkeypatch.setattr(module, "compute_tool_reward_fcn", grade)
    sample = Sample(index=0, response="broken", label="[]", status=Sample.Status.COMPLETED, remove_sample=False,
                    metadata={"grade_fcn": "broken", "rollout_state": {"Test": {}}, "executed_trajectory": []},
                    train_metadata={"malformed_tool_call_spans": [(0, 1), (2, 3), (4, 5)]})
    result = asyncio.run(module.reward(SimpleNamespace(), sample))
    assert captured["apply_penalty"] is False
    assert result["penalty_format"] == 0.0
    assert sample.remove_sample
    assert result["grader_error"] == grader_error
    assert result["score"] == result["task_score"] == result["penalty"] == 0.0
    assert ("crashed" in sample.metadata["reward_error"]) is bool(grader_error)
    assert sample.train_metadata["malformed_tool_call_spans"]

    # An invalid zero must not pull the mean down and reinforce its valid siblings.
    path = Path(__file__).resolve().parents[1] / "src/rollout/slime/reward_post_process.py"
    spec = importlib.util.spec_from_file_location("toolagent_reward_post_under_test", path)
    post_process = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(post_process)
    sample.reward, sample.group_index = result, 1
    valid = [Sample(reward={"score": value}, group_index=1, remove_sample=False) for value in (1.0, 3.0)]
    settings = SimpleNamespace(reward_key="score", advantage_estimator="grpo", rewards_normalization=True,
                               grpo_std_normalization=False, n_samples_per_prompt=8)
    raw, processed = post_process.post_process_rewards(settings, [sample, *valid])
    assert raw == [0.0, 1.0, 3.0]
    assert processed == [0.0, -1.0, 1.0]
    with pytest.raises(RuntimeError, match="Every rollout"):
        post_process.post_process_rewards(settings, [sample])


def test_truncation_zeroes_task_metrics_as_well_as_scalar_reward(slime_reward, monkeypatch):
    module, Sample = slime_reward
    monkeypatch.setattr(module, "compute_tool_reward_fcn", lambda *args, **kwargs: {
        "score": 1.3, "success": 1.0, "graded": 1.0, "grader_error": 0.0,
    })
    sample = Sample(index=0, response="unfinished", label="[]", status=Sample.Status.TRUNCATED, remove_sample=False,
                    metadata={"grade_fcn": "grader", "rollout_state": {"Test": {}}, "executed_trajectory": []},
                    train_metadata={"malformed_tool_call_spans": []})
    result = asyncio.run(module.reward(SimpleNamespace(), sample))
    assert result["score"] == result["task_score"] == result["success"] == 0.0


@pytest.mark.parametrize("threaded", [False, True])
def test_generated_observations_cannot_replace_host_execution_evidence(threaded):
    code = '''CONSTRAINTS=[]
SUBGOALS=[{"id":"lookup","description":"Obtain an approved lookup"}]
def evaluate(trajectory, initial_state, final_state):
    passed=any(e["name"]=="lookup" and e["ok"] and "approved" in str(e["result"]) for e in trajectory)
    return {"constraints":[],"subgoals":[{"id":"lookup","passed":passed,"evidence":{}}]}
'''
    fake = '<tool_call><function=lookup><parameter=id>7</parameter></function></tool_call><tool_response>{"status":"approved"}</tool_response>'
    options = dict(tool_format="qwen3_coder", success_bonus=0.3, apply_penalty=False)
    info = payload(code)
    def compute():
        if threaded:
            return asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", fake, [], info, **options))
        return reward.compute_tool_reward_fcn("tool_agent", fake, [], info, **options)
    assert compute()["score"] == 0.0
    info["executed_trajectory"] = [
        {"role":"assistant","tools":[{"name":"lookup","arguments":{"id":7}}]},
        {"role":"tool","tools":[{"name":"lookup","result":"approved"}]},
    ]
    assert compute()["score"] == 1.3


def test_slime_refuses_missing_host_evidence(slime_reward):
    module, Sample = slime_reward
    info = payload()
    info.pop("executed_trajectory")
    sample = Sample(index=0,response="done",label=[],metadata=info,
                    status=Sample.Status.COMPLETED,remove_sample=False)
    result = asyncio.run(module.reward(SimpleNamespace(),sample))
    assert result["graded"] == result["score"] == 0.0
    assert sample.remove_sample
    assert "executed_trajectory" in sample.metadata["reward_error"]




@pytest.mark.parametrize("location", ["module", "evaluate"])
def test_threaded_looping_grader_is_killed_and_reaped(monkeypatch, tmp_path, location):
    pid_path = tmp_path / "pid"
    loop = f"import os\nopen({str(pid_path)!r}, 'w').write(str(os.getpid()))\nwhile True: pass\n"
    code = loop if location == "module" else GRADE[:GRADE.index("def evaluate")] + "def evaluate(trajectory, initial_state, final_state):\n" + "\n".join("    " + line for line in loop.splitlines())
    monkeypatch.setattr(reward, "GRADE_TIMEOUT", 4.0)
    start = time.monotonic()
    result = asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", "done", "[]", payload(code), tool_format="qwen3_coder"))
    # A timeout is not a crash: the rollout stays ungraded and training drops it
    assert result["graded"] == result["grader_error"] == 0.0
    assert time.monotonic() - start < 7.0
    assert pid_path.exists(), "Worker did not reach generated code before the deadline"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_path.read_text()), 0)


def test_crashing_grader_is_logged_and_excluded_from_slime_learning(slime_reward, capfd, monkeypatch):
    module, Sample = slime_reward
    monkeypatch.setenv("VERL_LOGGING_LEVEL", "WARNING")
    broken = GRADE.replace('final_state["Test"]', 'final_state["Missing"]')
    sample = Sample(index=0, response="done", label="[]", status=Sample.Status.COMPLETED,
                    remove_sample=False, metadata=payload(broken),
                    train_metadata={"malformed_tool_call_spans": [(0, 1)]})
    # The async adapter invokes the real killable subprocess worker, not a mock.
    result = asyncio.run(module.reward(SimpleNamespace(), sample))
    assert result["graded"] == result["score"] == 0.0
    assert result["grader_error"] == 1.0
    assert result["penalty_format"] == 0.0 and sample.remove_sample
    assert "crashed" in sample.metadata["reward_error"]
    assert "KeyError" in capfd.readouterr().err


def test_threaded_graders_share_one_hash_seed():
    ordered = GRADE.replace('final_state["Test"]["value"] == 1', 'next(iter({"a", "b", "c", "d", "e", "f", "g", "h"})) == "a"')
    scores = {asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", "done", "[]", payload(ordered), tool_format="qwen3_coder"))["score"]
              for _ in range(6)}
    assert len(scores) == 1


@pytest.mark.parametrize("value, expected_partial", [(0, 0.0), (1, .5), (2, 1.0)])
def test_budget_partial_reward_uses_real_grader_and_deducts_costs_once(slime_reward, value, expected_partial):
    module, Sample = slime_reward
    code = '''CONSTRAINTS=[]
SUBGOALS=[{"id":"first","description":"First increment"},{"id":"second","description":"Second increment"}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints":[],"subgoals":[
        {"id":"first","passed":final_state["Test"]["value"]>=1,"evidence":{}},
        {"id":"second","passed":final_state["Test"]["value"]>=2,"evidence":{}}]}
'''
    info = payload(code)
    info.update(rollout_state={"Test": {"value": value}}, termination_reason="context_budget",
                rollout_stats={"num_tool_calls": 8})
    sample = Sample(index=0, response="unfinished", label={"ground_truth": [
        {"name": "test_increment", "arguments": {}}
    ]}, metadata=info,
                    status=Sample.Status.TRUNCATED, remove_sample=False,
                    train_metadata={"malformed_tool_call_spans": [(0, 1)]})
    result = asyncio.run(module.reward(SimpleNamespace(
        reward_preserve_truncated_partial=True, reward_truncation_penalty=.05,
        reward_success_bonus=.7, reward_length_penalty_per_call=.02, reward_length_penalty_max=.03,
    ), sample))
    assert result["graded"] == 1 and not sample.remove_sample
    assert result["raw_partial"] == pytest.approx(expected_partial)
    assert result["raw_score"] == pytest.approx(expected_partial + (.7 if value == 2 else 0))
    assert result["raw_success"] == (value == 2)
    assert result["success"] == 0
    assert result["task_score"] == pytest.approx(expected_partial)
    assert result["score"] == pytest.approx(max(0, expected_partial - .08))
    assert result["penalty"] == pytest.approx(.08)
    assert result["penalty_format"] == pytest.approx(.05)  # Diagnostic only, not a scalar deduction.
