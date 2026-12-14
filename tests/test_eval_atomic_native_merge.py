"""Deterministic atomic-write race and native pseudo-call boundary regressions."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock

import pytest

from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.runtime.backends import _native_call_attempt


def test_same_target_writers_use_unique_atomic_temporary_files(tmp_path, monkeypatch):
    target = tmp_path / "evidence.json"
    barrier, lock, names = Barrier(2), Lock(), []
    original = Path.replace
    def replace(path, destination):
        if Path(destination) == target:
            with lock:
                names.append(path.name)
            barrier.wait(timeout=5)
        return original(path, destination)
    monkeypatch.setattr(Path, "replace", replace)
    values = [{"writer": 1, "message": "原文"}, {"writer": 2, "message": "literal </think>"}]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, target, value) for value in values]
        for future in futures:
            future.result(timeout=10)
    assert len(names) == len(set(names)) == 2
    assert read(target) in values
    assert sorted(p.name for p in tmp_path.iterdir()) == [target.name]


@pytest.mark.parametrize("content", [
    '<tool_call>{"name":"f","arguments":{}}</tool_call>',
    '<tool_calls><tool_call name="f"/></tool_calls>',
    '<｜DSML｜tool_calls><｜DSML｜invoke name="f"></｜DSML｜invoke></｜DSML｜tool_calls>',
    '<|DSML|invoke name="f"></|DSML|invoke>',
    '  <｜DSML｜calls><｜DSML｜invoke name="f"/></｜DSML｜calls>',
    '<think>reasoning</think>\n<tool_call name="f"/>',
])
def test_leading_visible_native_pseudocall_is_not_a_final_answer(content):
    assert _native_call_attempt(content) is True


@pytest.mark.parametrize("content", [
    '"<tool_call name=\"f\"/>"',
    "'<tool_call name=\"f\"/>'",
    '```xml\n<tool_call name="f"/>\n```',
    '`<tool_call name="f"/>`',
    'An example: <tool_call name="f"/>',
    'The literal </think> is text. <tool_call name="f"/>',
    '</think><tool_call name="f"/>',
    '<think><tool_call name="f"/></think>Actual answer',
    '<think>Unfinished reasoning <tool_call name="f"/>',
    '<think>Reasoning</think>Example <tool_call name="f"/>',
    'Ordinary answer without a call',
    '<tool_calling>not the call tag</tool_calling>',
    '',
])
def test_quoted_fenced_prose_and_reasoning_are_not_native_calls(content):
    assert _native_call_attempt(content) is False
