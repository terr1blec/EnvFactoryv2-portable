"""BFCL v3 multi-turn: data/backend alignment and upstream grading semantics."""

import ast
import copy
import importlib
import inspect
import json
from types import SimpleNamespace

import pytest

from src.eval.bfcl_v3.bfcl_env import BfclEnvironment
from src.eval.bfcl_v3.bfcl_reward import grade_multi_turn
from src.eval.bfcl_v3.checkers.executable_backend_config import CLASS_FILE_PATH_MAPPING
from src.eval.bfcl_v3.data import build_eval_rows


@pytest.fixture(scope="module")
def rows():
    return build_eval_rows(SimpleNamespace(eval_ratio=1.0, eval_samples=None, eval_seed=0))


def _signatures(classes):
    signatures = {}
    for name in classes:
        cls = getattr(importlib.import_module(CLASS_FILE_PATH_MAPPING[name]), name)
        signatures.update({method: inspect.signature(fn) for method, fn in inspect.getmembers(cls, inspect.isfunction)})
    return signatures


def _tool_call(call: str, signatures) -> SimpleNamespace:
    """A ground-truth call as the model would emit it: named JSON arguments."""
    expression = ast.parse(call, mode="eval").body
    name = expression.func.id
    positional = [ast.literal_eval(arg) for arg in expression.args]
    arguments = signatures[name].bind_partial(None, *positional).arguments
    arguments.pop(next(iter(signatures[name].parameters)))  # self
    arguments.update({keyword.arg: ast.literal_eval(keyword.value) for keyword in expression.keywords})
    return SimpleNamespace(name=name, arguments=json.dumps(dict(arguments)))


def _replay(messages, metadata, turns):
    """Drive the live environment with given per-turn calls, as the rollout loop records them."""
    metadata = copy.deepcopy(metadata)
    env = BfclEnvironment(metadata)
    signatures = _signatures(metadata["involved_classes"])
    messages, rounds, observations = copy.deepcopy(messages), [], []
    for index, calls in enumerate(turns):
        if index:
            messages.extend(env.take_user_turn(metadata))
        if calls:
            tool_calls = [_tool_call(call, signatures) for call in calls]
            observations += env.call_tools(tool_calls, env.tools, "session")
            messages.append({"role": "assistant", "content": ""})
            rounds.append([{"name": c.name, "arguments": c.arguments} for c in tool_calls])
        messages.append({"role": "assistant", "content": "done"})
        rounds.append([])
    metadata.update(messages=messages, tool_calls=rounds, rollout_state=env.close_all())
    return metadata, observations


def test_rows_cover_all_four_categories(rows):
    assert len(rows) == 800
    assert {metadata["bfcl_category"] for _, _, metadata in rows} == {
        "multi_turn_base", "multi_turn_miss_func", "multi_turn_miss_param", "multi_turn_long_context"}
    messages, _, metadata = rows[0]
    assert messages[0]["role"] == "user"  # Qwen's FC handler adds no system prompt.
    docs = [doc for class_docs in metadata["bfcl_function_docs_by_class"].values() for doc in class_docs]
    assert docs and all(doc["description"].endswith("Python 3 syntax.") for doc in docs)


def test_ground_truth_replays_without_errors_and_passes(rows):
    """The data and backend come from one upstream revision, so the reference trajectory is clean."""
    failures, errors = [], []
    for messages, _, metadata in rows:
        graded, observations = _replay(messages, metadata, metadata["bfcl_ground_truth_turns"])
        errors += [(metadata["bfcl_entry_id"], o) for o in observations if o.startswith("Error during execution")]
        if grade_multi_turn(graded)["score"] != 1.0:
            failures.append(metadata["bfcl_entry_id"])
    assert errors == []
    assert failures == []


def test_unannounced_call_executes_like_upstream(rows):
    """A held-out function still runs; the grader replays the same call the same way."""
    messages, _, metadata = next(r for r in rows if r[2]["bfcl_category"] == "multi_turn_miss_func")
    env = BfclEnvironment(copy.deepcopy(metadata))
    held_out = next(doc["name"] for docs in metadata["bfcl_holdout_turns"].values() for doc in docs)
    assert held_out not in env.tools
    [result] = env.call_tools([SimpleNamespace(name=held_out, arguments="{}")], env.tools, "session")
    assert "Available tools" not in result
    [result] = env.call_tools([SimpleNamespace(name="no_such_function", arguments="{}")], env.tools, "session")
    assert result == "Error during execution: name 'no_such_function' is not defined"


def test_extra_call_in_an_empty_ground_truth_turn_is_not_penalized(rows):
    """Upstream does not run the irrelevance checker on miss_func/miss_param."""
    for messages, _, metadata in rows:
        gt = metadata["bfcl_ground_truth_turns"]
        if metadata["bfcl_category"] == "multi_turn_miss_func" and "GorillaFileSystem" in metadata["involved_classes"]:
            empty = next((i for i, turn in enumerate(gt) if not turn), None)
            if empty is not None:
                break
    turns = copy.deepcopy(gt)
    turns[empty] = ["pwd()"]
    graded, _ = _replay(messages, metadata, turns)
    assert grade_multi_turn(graded)["score"] == 1.0


def test_rollouts_that_miss_a_user_turn_fail(rows):
    """Upstream's force_terminated rule: missing turns fail; a stop on the last turn is graded as usual."""
    messages, _, metadata = next(r for r in rows if len(r[2]["bfcl_ground_truth_turns"]) > 1 and r[2]["bfcl_ground_truth_turns"][-1])
    gt = metadata["bfcl_ground_truth_turns"]
    unfinished, _ = _replay(messages, metadata, gt[:-1])
    unfinished["bfcl_ground_truth_turns"] = gt
    assert grade_multi_turn(unfinished) == {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 1.0}
    # Stopped right after the last turn's tool results, with no final reply.
    stopped, _ = _replay(messages, metadata, gt)
    stopped["messages"], stopped["tool_calls"] = stopped["messages"][:-1], stopped["tool_calls"][:-1]
    assert grade_multi_turn(stopped)["score"] == 1.0
