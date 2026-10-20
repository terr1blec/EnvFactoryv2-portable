"""Generated training graders stay bounded when called from Slime executor threads."""

import asyncio
import os
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.rewards import tool_reward_fcn as reward
from src.rewards.penalty import calculate_penalty


GRADE = '''CONSTRAINTS = []
SUBGOALS = [{"id": "value", "description": "increment value"}]
def evaluate(trajectory, initial_state, final_state):
    print("grader output is not the result protocol")
    return {"constraints": [], "subgoals": [{"id": "value", "passed": final_state["Test"]["value"] == 1, "evidence": {}}]}
'''


def payload(code=GRADE):
    return {"grade_fcn": code, "initial_state": {"Test": {"value": 0}}, "rollout_state": {"Test": {"value": 1}}}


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


def test_reward_runtime_does_not_import_generation_or_gpu_dependencies():
    result = subprocess.run(
        [sys.executable, "-c", "import sys,json; import src.rewards.tool_reward_fcn; print(json.dumps([m for m in ('src.gen','agents','litellm','torch') if m in sys.modules]))"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=True,
    )
    assert json.loads(result.stdout) == []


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


def test_threaded_grader_failures_reach_the_worker_log(capfd, monkeypatch):
    monkeypatch.setenv("VERL_LOGGING_LEVEL", "WARNING")
    broken = GRADE.replace('final_state["Test"]', 'final_state["Missing"]')
    result = asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", "done", "[]", payload(broken), tool_format="qwen3_coder"))
    assert result["graded"] == result["score"] == 0.0
    assert result["grader_error"] == 1.0
    assert "KeyError" in capfd.readouterr().err


def test_threaded_graders_share_one_hash_seed():
    ordered = GRADE.replace('final_state["Test"]["value"] == 1', 'next(iter({"a", "b", "c", "d", "e", "f", "g", "h"})) == "a"')
    scores = {asyncio.run(asyncio.to_thread(reward.compute_tool_reward_fcn, "tool_agent", "done", "[]", payload(ordered), tool_format="qwen3_coder"))["score"]
              for _ in range(6)}
    assert len(scores) == 1
