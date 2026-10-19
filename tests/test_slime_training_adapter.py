"""CPU contracts for frozen-tool rollouts; Slime's GPU/router dependencies are stubbed."""

import asyncio
import copy
import importlib.util
import sys
import threading
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Sample:
    class Status(Enum):
        PENDING = "pending"
        COMPLETED = "completed"
        TRUNCATED = "truncated"
        FAILED = "failed"
        ABORTED = "aborted"

    def __init__(self, metadata):
        self.metadata = metadata
        self.prompt = [{"role": "user", "content": "Add one"}]
        self.index = 0
        self.session_id = None
        self.status = self.Status.PENDING
        self.tokens = []
        self.non_generation_time = 0
        self.remove_sample = False

    @property
    def effective_response_length(self):
        return sum(self.loss_mask)

    def append_response_tokens(self, args, *, tokens, trainable, text, log_probs=None, **kwargs):
        self.tokens.extend(tokens)
        self.response += text
        self.response_length += len(tokens)
        self.loss_mask.extend([int(trainable)] * len(tokens))
        self.rollout_log_probs = (self.rollout_log_probs or []) + (log_probs or [0.0] * len(tokens))


class Tokenizer:
    eos_token = "<eos>"

    def apply_chat_template(self, messages, *, add_generation_prompt, **kwargs):
        return "".join(f"{m['role']}:{m['content']}<eos>" for m in messages) + ("assistant:" if add_generation_prompt else "")

    def __call__(self, text, **kwargs):
        return {"input_ids": [ord(c) for c in text]}

    def decode(self, ids):
        return "".join(chr(i) for i in ids)


class Manager:
    def __init__(self):
        self.clients = {}

    def filter_tools(self, envs):
        assert envs == ["Test"]
        return [{"type": "function", "function": {"name": "test_add"}}]

    def resolve_server(self, name):
        return "Test"

    def get_or_create_client(self, cid, state):
        self.clients[cid] = copy.deepcopy(state)

    def call_tool(self, cid, name, arguments):
        self.clients[cid]["value"] += arguments["amount"]
        return "added"

    def close_client(self, cid):
        return self.clients.pop(cid)


@pytest.fixture
def adapter(monkeypatch):
    modules = {}
    for name in ("slime.rollout.sglang_rollout", "slime.utils.http_utils", "slime.observability.trace_utils", "slime.utils.types"):
        modules[name] = ModuleType(name)
    modules["slime.rollout.sglang_rollout"].GenerateState = lambda args: SimpleNamespace(tokenizer=Tokenizer(), aborted=False)
    modules["slime.utils.types"].Sample = Sample

    @contextmanager
    def span(*args, **kwargs):
        yield {}

    modules["slime.observability.trace_utils"].trace_span = span
    modules["slime.observability.trace_utils"].build_sglang_meta_trace_attrs = lambda meta: {}
    modules["slime.utils.http_utils"].post = None
    spec = importlib.util.spec_from_file_location("slime_adapter_under_test", ROOT / "src/rollout/slime/generate.py")
    module = importlib.util.module_from_spec(spec)
    for name, stub in modules.items():
        monkeypatch.setitem(sys.modules, name, stub)
    spec.loader.exec_module(module)
    yield module
    if module._BLOCKING_EXECUTOR is not None:
        module._BLOCKING_EXECUTOR.shutdown(wait=True)


def row():
    return {"envs": {"Test": {"path": "tasks/batch/envs/Test.py", "sha256": "a" * 64}},
            "initial_state": {"Test": {"value": 0}}}


def args(in_thread=True):
    return SimpleNamespace(partial_rollout=False, tool_manager_in_thread=in_thread, tool_max_workers=2,
                           environment_config_path="must-not-be-used.json", rollout_max_context_len=4096,
                           rollout_max_response_len=256, eval_max_context_len=4096, eval_max_response_len=256,
                           sglang_router_ip="unused", sglang_router_port=1)


@pytest.mark.parametrize("in_thread", [False, True])
def test_snapshot_mapping_loads_once_and_rollout_preserves_state_and_action_masks(adapter, monkeypatch, in_thread):
    manager = Manager()
    loaded = []
    main_thread = threading.get_ident()

    def load(envs):
        loaded.append((copy.deepcopy(envs), threading.get_ident()))
        return manager

    outputs = iter(["add", "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    parser = SimpleNamespace(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                             is_tool_call_attempt=lambda text: False,
                             extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text == "add" else [])
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", load)
    monkeypatch.setattr(adapter, "post", post)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    metadata = row()
    original = copy.deepcopy(metadata)
    sample = Sample(metadata)
    result = asyncio.run(adapter.generate(args(in_thread), sample, {}))
    assert result.status == Sample.Status.COMPLETED
    assert loaded[0][0] == original["envs"]
    assert (loaded[0][1] != main_thread) == in_thread
    assert len(loaded) == 1
    assert result.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert result.metadata["initial_state"] == original["initial_state"]
    assert result.metadata["tool_calls"] == [[{"name": "test_add", "arguments": '{"amount":1}'}], []]
    assert sum(result.loss_mask) == len("adddone")
    assert 0 in result.loss_mask  # Tool observations are excluded from the training loss.
    assert not manager.clients


@pytest.mark.parametrize("envs", [None, [], ["Test"], {}])
def test_training_rejects_legacy_or_missing_envs_without_config_fallback(adapter, monkeypatch, envs):
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: pytest.fail("Invalid row reached tool loading"))
    metadata = row()
    metadata["envs"] = envs
    metadata["environment_config_path"] = "legacy-config.json"
    with pytest.raises(AssertionError, match="metadata.envs"):
        asyncio.run(adapter.generate(args(), Sample(metadata), {}))


def test_missing_initial_state_fails_before_snapshot_loading(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: pytest.fail("Invalid state reached tool loading"))
    metadata = row()
    metadata["initial_state"] = {}
    with pytest.raises(AssertionError, match="missing states"):
        asyncio.run(adapter.generate(args(), Sample(metadata), {}))


def test_snapshot_verification_failure_is_masked_from_training(adapter, monkeypatch):
    def rejected(envs):
        raise ValueError("snapshot hash mismatch")

    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", rejected)
    sample = asyncio.run(adapter.generate(args(), Sample(row()), {}))
    assert sample.status == Sample.Status.FAILED
    assert sample.remove_sample
    assert sample.loss_mask == [0]
    assert sample.reward["score"] == 0
    assert "snapshot hash mismatch" in sample.metadata["failure_reason"]


def test_eval_keeps_its_own_manager_and_environment_names(adapter, monkeypatch):
    from src.eval import backend

    closed = []
    manager = SimpleNamespace(tool_schemas=[], tools=set(), take_user_turn=lambda metadata: None,
                              close_all=lambda: closed.append(True) or {"BFCL": {"value": 2}})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: pytest.fail("Eval loaded training tools"))
    parser = SimpleNamespace(extract_tool_calls=lambda text, tools: [], is_tool_call_attempt=lambda text: False,
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)

    async def post(*args, **kwargs):
        return {"text": "done", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "done"]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = Sample({"envs": ["BFCL"], "initial_state": {}})
    result = asyncio.run(adapter.generate(args(False), sample, {}, evaluation=True))
    assert result.status == Sample.Status.COMPLETED
    assert result.metadata["rollout_state"] == {"BFCL": {"value": 2}}
    assert closed == [True]


def test_final_round_does_not_credit_unexecuted_calls(adapter, monkeypatch):
    """A tool trace must describe actions that affected the returned world."""
    from src.eval import backend

    world = {"value": 0}

    def call(tool_calls, tools, session_id):
        world["value"] += 1
        return ["updated"]

    manager = SimpleNamespace(tool_schemas=[], tools={"add"}, call_tools=call,
                              close_all=lambda: dict(world))
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    parser = SimpleNamespace(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="add", arguments="{}")],
                             is_tool_call_attempt=lambda text: False, tool_call_end_token="add",
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)

    async def post(*args, **kwargs):
        return {"text": "add", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "add"]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.eval_max_interaction_turns = 1
    sample = asyncio.run(adapter.generate(config, Sample({}), {}, evaluation=True))
    assert sample.status == Sample.Status.TRUNCATED
    assert sample.metadata["rollout_state"] == {"value": 0}
    assert sample.metadata["tool_calls"] == [[]]
    assert sample.metadata["attempted_tool_calls"] == [[{"name": "add", "arguments": "{}"}]]


def test_eval_closes_environment_when_prompt_does_not_fit(adapter, monkeypatch):
    from src.eval import backend

    closed = []
    manager = SimpleNamespace(tool_schemas=[], tools=set(), close_all=lambda: closed.append(True) or {})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: SimpleNamespace())
    config = args(False)
    config.eval_max_context_len = 1
    sample = asyncio.run(adapter.generate(config, Sample({}), {}, evaluation=True))
    assert sample.status == Sample.Status.FAILED
    assert closed == [True]
    assert "prompt" in sample.metadata["failure_reason"]


def test_evaluation_budgets_preserve_full_tool_documentation(adapter, monkeypatch):
    from src.eval import backend

    documentation = "endpoint " * 200
    manager = SimpleNamespace(tool_schemas=[], tools={"search"}, call_tools=lambda *args: [documentation],
                              take_user_turn=lambda metadata: None, close_all=lambda: {})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    parser = SimpleNamespace(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="search", arguments="{}")] if text == "search" else [],
                             is_tool_call_attempt=lambda text: False, tool_call_end_token="search",
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    responses = iter(["search", "done"])

    async def post(*args, **kwargs):
        text = next(responses)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.max_interaction_turns = 1
    config.max_tool_response_length = 10
    config.eval_max_interaction_turns = 2
    config.eval_max_tool_response_length = 0
    sample = asyncio.run(adapter.generate(config, Sample({}), {}, evaluation=True))
    assert sample.status == Sample.Status.COMPLETED
    assert sample.metadata["messages"][2] == {"role": "tool", "content": documentation}


def test_cancellation_during_eval_initialization_closes_the_created_manager(adapter, monkeypatch):
    from src.eval import backend

    started, release, finished = (threading.Event() for _ in range(3))
    closed = []
    manager = SimpleNamespace(close_all=lambda: closed.append(True) or {})

    def initialize(*unused):
        started.set()
        assert release.wait(5)
        finished.set()
        return manager

    monkeypatch.setattr(backend, "create_eval_manager", initialize)

    async def scenario():
        task = asyncio.create_task(adapter.generate(args(), Sample({}), {}, evaluation=True))
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(finished.wait, 5)

    asyncio.run(scenario())
    assert closed == [True]


def test_cancellation_waits_for_tool_mutation_before_closing_environment(adapter, monkeypatch):
    from src.eval import backend

    started, release = threading.Event(), threading.Event()
    events = []

    def call(*unused):
        started.set()
        assert release.wait(5)
        events.append("mutation finished")
        return ["updated"]

    manager = SimpleNamespace(tool_schemas=[], tools={"add"}, call_tools=call,
                              close_all=lambda: events.append("closed") or {})
    monkeypatch.setattr(backend, "create_eval_manager", lambda *unused: manager)
    parser = SimpleNamespace(extract_tool_calls=lambda *unused: [SimpleNamespace(name="add", arguments="{}")],
                             is_tool_call_attempt=lambda text: False, tool_call_end_token="add",
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)

    async def post(*unused, **kwargs):
        return {"text": "add", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "add"]}}

    monkeypatch.setattr(adapter, "post", post)

    async def scenario():
        task = asyncio.create_task(adapter.generate(args(), Sample({}), {}, evaluation=True))
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        # Let cleanup run on the free executor thread before releasing the
        # mutation, if cancellation incorrectly starts cleanup too early.
        await asyncio.get_running_loop().run_in_executor(adapter._blocking_executor(2), lambda: None)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert events == ["mutation finished", "closed"]
