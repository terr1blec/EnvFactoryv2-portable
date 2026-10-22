"""CPU contracts for tool-agent training and evaluation; Slime's GPU/router dependencies are stubbed."""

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
        self.response_length = 0
        self.non_generation_time = 0
        self.remove_sample = False
        self.group_index = None
        self.label = "[]"

    def get_reward_value(self, args):
        return self.reward[args.reward_key]

    @property
    def effective_response_length(self):
        return sum(self.loss_mask)

    def append_response_tokens(self, args, *, tokens, trainable, text, log_probs=None, **kwargs):
        self.tokens.extend(tokens)
        self.response += text
        self.response_length += len(tokens)
        self.loss_mask.extend([int(trainable)] * len(tokens))
        self.rollout_log_probs = (self.rollout_log_probs or []) + (log_probs or [0.0] * len(tokens))


class Parser(SimpleNamespace):
    def malformed_call_spans(self, text, tools=None):
        return []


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

    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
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
    assert result.metadata["stop_reason"] == "completed"
    assert result.metadata["generation_limits"] == {
        "max_context_len": 4096, "max_response_len": 256, "max_interaction_turns": 16,
        "max_tool_response_length": 0, "max_new_tokens": 256,
    }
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
    assert sample.metadata["stop_reason"] == "failed"
    assert "snapshot hash mismatch" in sample.metadata["failure_reason"]


def test_eval_keeps_its_own_manager_and_environment_names(adapter, monkeypatch):
    from src.eval import backend

    closed = []
    manager = SimpleNamespace(tool_schemas=[], tools=set(), take_user_turn=lambda metadata: None,
                              close_all=lambda: closed.append(True) or {"BFCL": {"value": 2}})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: pytest.fail("Eval loaded training tools"))
    parser = Parser(extract_tool_calls=lambda text, tools: [], is_tool_call_attempt=lambda text: False,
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
    parser = Parser(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="add", arguments="{}")],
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
    assert sample.metadata["stop_reason"] == "turn_limit"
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
    parser = Parser(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="search", arguments="{}")] if text == "search" else [],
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


@pytest.mark.parametrize("evaluation, expected_budgets, expected_status", [
    (True, [256, 56], "TRUNCATED"),
    (False, [256, 56], "TRUNCATED"),
])
def test_response_limit_bounds_total_generated_tokens(adapter, monkeypatch, evaluation, expected_budgets, expected_status):
    """Training and evaluation share one generated-token budget across turns."""
    from src.eval import backend

    manager = SimpleNamespace(tool_schemas=[], tools={"test_add"}, call_tools=lambda *args: ["ok"],
                              take_user_turn=lambda metadata: None, close_all=lambda: {})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    parser = Parser(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text.startswith("s") else [],
                             is_tool_call_attempt=lambda text: False, tool_call_end_token="search",
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    responses = iter(["s" * 200, "s" * 200, "done"])
    budgets = []

    async def post(*args, **kwargs):
        budgets.append(args[1]["sampling_params"]["max_new_tokens"])
        text = next(responses)
        clipped = len(text) > budgets[-1]
        text = text[:budgets[-1]]
        return {"text": text, "meta_info": {"finish_reason": {"type": "length" if clipped else "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.max_interaction_turns = config.eval_max_interaction_turns = 4
    sample = asyncio.run(adapter.generate(config, Sample(row()), {}, evaluation=evaluation))
    assert budgets == expected_budgets
    assert sample.status == getattr(Sample.Status, expected_status)
    assert sample.effective_response_length == 256
    assert sample.metadata["stop_reason"] == "response_limit"


@pytest.mark.parametrize("context_limit,request_limit,reason", [
    (64, None, "context_limit"), (4096, 12, "request_token_limit"),
])
def test_engine_length_stop_identifies_the_limiting_budget(adapter, monkeypatch, context_limit, request_limit, reason):
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: SimpleNamespace())
    requests = []

    async def post(*args, **kwargs):
        budget = args[1]["sampling_params"]["max_new_tokens"]
        requests.append(budget)
        text = "x" * budget
        return {"text": text, "meta_info": {"finish_reason": {"type": "length"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.rollout_max_context_len = context_limit
    params = {} if request_limit is None else {"max_new_tokens": request_limit}
    sample = asyncio.run(adapter.generate(config, Sample(row()), params))
    assert sample.status == Sample.Status.TRUNCATED
    assert sample.metadata["stop_reason"] == reason
    assert sample.effective_response_length == requests[0]
    assert sample.metadata["generation_limits"]["max_new_tokens"] == (request_limit or 256)


def test_tool_observation_context_overflow_has_a_distinct_stop_reason(adapter, monkeypatch):
    manager = Manager()
    manager.call_tool = lambda *args: "x" * 200
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: Parser(
        extract_tool_calls=lambda *args: [SimpleNamespace(name="test_add", arguments='{"amount":1}')],
        is_tool_call_attempt=lambda text: False, tool_call_end_token="add", tool_response_start_token="<tool_response>"))

    async def post(*args, **kwargs):
        return {"text": "add", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "add"]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.rollout_max_context_len = 128
    sample = asyncio.run(adapter.generate(config, Sample(row()), {}))
    assert sample.status == Sample.Status.TRUNCATED
    assert sample.metadata["stop_reason"] == "context_limit"
    assert sample.effective_response_length == 3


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
    parser = Parser(extract_tool_calls=lambda *unused: [SimpleNamespace(name="add", arguments="{}")],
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


def test_failed_placeholder_has_valid_top_p_replay(adapter):
    sample = adapter._mark_failed(Sample({}), "loader failed")
    assert sample.rollout_top_p_token_ids == []
    assert sample.rollout_top_p_token_offsets == [0, 0]
    assert len(sample.loss_mask) == len(sample.rollout_log_probs) == sample.response_length


def test_environment_close_failure_excludes_the_policy_example(adapter, monkeypatch):
    manager = Manager()

    def close(cid):
        manager.clients.pop(cid)
        raise RuntimeError("state export failed")

    manager.close_client = close
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                             is_tool_call_attempt=lambda text: False,
                             extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text == "add" else [])
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    outputs = iter(["add", "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert sample.status == Sample.Status.FAILED
    assert sample.remove_sample and not any(sample.loss_mask)
    assert "state export failed" in sample.metadata["failure_reason"]


def test_aborted_rollout_restarts_with_all_original_user_turns(adapter, monkeypatch):
    state = SimpleNamespace(tokenizer=Tokenizer(), aborted=False)
    monkeypatch.setattr(adapter, "GenerateState", lambda args: state)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    parser = Parser(tool_response_start_token="<tool_response>",
                             extract_tool_calls=lambda *unused: [], is_tool_call_attempt=lambda text: False)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    finishes = iter(["stop", "abort", "stop", "stop"])

    async def post(*unused, **kwargs):
        finish = next(finishes)
        state.aborted = finish == "abort"
        return {"text": "done", "meta_info": {"finish_reason": {"type": finish},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "done"]}}

    monkeypatch.setattr(adapter, "post", post)
    metadata = row()
    metadata["user_turns"] = [[{"role": "user", "content": "Add one"}], [{"role": "user", "content": "Add another"}]]
    original = copy.deepcopy(metadata)
    sample = Sample(metadata)
    first = asyncio.run(adapter.generate(args(False), sample, {}))
    assert first.status == Sample.Status.ABORTED
    assert first.metadata["stop_reason"] == "aborted"
    adapter._mark_failed(sample, "simulated stale retry flag")
    state.aborted = False
    second = asyncio.run(adapter.generate(args(False), sample, {}))
    assert second.status == Sample.Status.COMPLETED
    assert second.metadata["stop_reason"] == "completed"
    assert not second.remove_sample and second.reward is None
    assert second.metadata["user_turns"] == original["user_turns"]
    assert [message["content"] for message in second.metadata["messages"] if message["role"] == "user"] == ["Add one", "Add another"]
    assert "failure_reason" not in second.metadata


@pytest.mark.parametrize("failure", ["abort", "missing_logprobs"])
def test_unexpected_sglang_failures_are_masked_with_numeric_rewards(adapter, monkeypatch, failure):
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: SimpleNamespace())

    async def post(*unused, **kwargs):
        meta = {"finish_reason": {"type": "abort" if failure == "abort" else "stop"}}
        return {"text": "", "meta_info": meta}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert sample.status == Sample.Status.FAILED
    assert sample.remove_sample
    assert sample.reward["score"] == 0.0
    assert sample.loss_mask == [0]


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_middle_truncation_keeps_exact_character_budget(adapter, limit):
    text = adapter._truncate("abcdefghij", limit, "middle")
    assert len(text.replace("...(truncated)...", "")) == limit


def test_adapter_uses_the_pinned_slime_sample_contract(adapter, monkeypatch):
    """Load the real dataclass and append implementation, stubbing only tensor decoding."""
    torch = ModuleType("torch")
    torch.Tensor, torch.dtype, torch.Size = object, object, tuple
    torch.is_tensor = lambda value: False
    misc = ModuleType("slime.utils.misc")
    misc.decode_int32_meta_array = lambda *args: None
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "slime.utils.misc", misc)
    tensor = ModuleType("slime.data.tensor")
    tensor.TensorRef = type("TensorRef", (), {})
    monkeypatch.setitem(sys.modules, "slime.data", ModuleType("slime.data"))
    monkeypatch.setitem(sys.modules, "slime.data.tensor", tensor)
    spec = importlib.util.spec_from_file_location("pinned_slime_types_under_test", ROOT / "slime/slime/utils/types.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(adapter, "Sample", module.Sample)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                             is_tool_call_attempt=lambda text: False,
                             extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text == "add" else [])
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    outputs = iter(["add", "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = module.Sample(index=1, metadata=row(), prompt=[{"role": "user", "content": "Add one"}])
    result = asyncio.run(adapter.generate(args(False), sample, {}))
    assert result.status == module.Sample.Status.COMPLETED
    assert result.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert result.effective_response_length == 7
    result._validate_response_metadata_lengths()
    assert len(result.tokens) > result.response_length


def test_failed_training_grader_is_excluded_from_policy_updates(adapter, monkeypatch):
    spec = importlib.util.spec_from_file_location("slime_reward_under_test", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "compute_tool_reward_fcn", lambda *args, **kwargs: dict(adapter.DEFAULT_REWARD))
    sample = Sample({"grade_fcn": "broken", "rollout_state": {"Test": {}}})
    sample.response = "done"
    sample.status = Sample.Status.COMPLETED
    result = asyncio.run(module.reward(args(False), sample))
    assert result["graded"] == 0
    assert sample.remove_sample and "grader" in sample.metadata["reward_error"]


def test_crashing_training_grader_preserves_diagnostics_and_excludes_sample(adapter, monkeypatch):
    spec = importlib.util.spec_from_file_location("slime_reward_under_test", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    crashed = {**adapter.DEFAULT_REWARD, "grader_error": 1.0}
    monkeypatch.setattr(module, "compute_tool_reward_fcn", lambda *args, **kwargs: dict(crashed))
    sample = Sample({"grade_fcn": "raises", "rollout_state": {"Test": {}}})
    sample.response = "done"
    sample.status = Sample.Status.COMPLETED
    result = asyncio.run(module.reward(args(False), sample))
    assert result["score"] == 0.0 and result["grader_error"] == 1.0
    assert sample.remove_sample and "crashed" in sample.metadata["reward_error"]


def test_normalization_keeps_partial_prompt_groups_separate_and_ignores_failures(adapter):
    spec = importlib.util.spec_from_file_location("slime_reward_post_under_test", ROOT / "src/rollout/slime/reward_post_process.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    samples = []
    for group, value, removed in [(1, 1.0, False), (2, 100.0, False), (1, 3.0, False), (2, 0.0, True)]:
        sample = Sample({})
        sample.group_index, sample.reward, sample.remove_sample = group, {"score": value}, removed
        samples.append(sample)
    settings = SimpleNamespace(reward_key="score", advantage_estimator="grpo", rewards_normalization=True,
                               grpo_std_normalization=False, n_samples_per_prompt=8, rollout_batch_size=8)
    raw, processed = module.post_process_rewards(settings, samples)
    assert raw == [1.0, 100.0, 3.0, 0.0]
    assert processed == [-1.0, 0.0, 1.0, 0.0]


def test_rollout_logging_reports_stop_reasons_separately_from_task_rewards(adapter, monkeypatch):
    logging_module = ModuleType("slime.observability.logging_utils")
    metric_module = ModuleType("slime.observability.metric_utils")
    captured = {}
    logging_module.log = lambda args, metrics, **kwargs: captured.update(metrics)
    metric_module.compute_rollout_step = lambda args, rollout_id: rollout_id
    monkeypatch.setitem(sys.modules, logging_module.__name__, logging_module)
    monkeypatch.setitem(sys.modules, metric_module.__name__, metric_module)
    observability = ModuleType("slime.observability")
    observability.logging_utils = logging_module
    monkeypatch.setitem(sys.modules, observability.__name__, observability)
    spec = importlib.util.spec_from_file_location("slime_reward_log_under_test", ROOT / "src/rollout/slime/reward_post_process.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    samples = [Sample({"stop_reason": reason}) for reason in ("completed", "response_limit", "context_limit", "turn_limit")]
    for sample in samples:
        sample.reward = {"score": 1.0}
    module.log_reward_components(3, SimpleNamespace(), samples, {}, 1.0)
    assert captured["rollout/score"] == 1.0
    for reason in ("completed", "response_limit", "context_limit", "turn_limit"):
        assert captured[f"rollout/stop_reason/{reason}"] == 0.25
    assert captured["rollout/stop_reason/failed"] == 0.0
    assert sum(value for key, value in captured.items() if key.startswith("rollout/stop_reason/")) == 1.0


def test_uniform_groups_can_fill_the_batch_without_reward_failure_variance(adapter, monkeypatch):
    spec = importlib.util.spec_from_file_location("slime_reward_post_under_test", ROOT / "src/rollout/slime/reward_post_process.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    filter_spec = importlib.util.spec_from_file_location("pinned_slime_filters_under_test", ROOT / "slime/slime/rollout/filter_hub/base_types.py")
    filters = importlib.util.module_from_spec(filter_spec)
    monkeypatch.setitem(sys.modules, filter_spec.name, filters)
    filter_spec.loader.exec_module(filters)
    monkeypatch.setitem(sys.modules, "slime.rollout.filter_hub.base_types", filters)
    samples = [Sample({}) for _ in range(3)]
    for sample in samples:
        sample.reward = {"score": 1.0}
    samples[-1].reward, samples[-1].remove_sample = {"score": 0.0}, True
    output = module.check_reward_nonzero_std(SimpleNamespace(reward_key="score"), samples)
    assert not output.keep and output.keep_when_insufficient
    assert not filters.should_drop_dynamic_filter_output(output, remaining_batch_size=8, target_data_size=8)
    assert filters.should_drop_dynamic_filter_output(output, remaining_batch_size=9, target_data_size=8)


def test_all_failed_training_batch_stops_before_a_masked_update(adapter):
    spec = importlib.util.spec_from_file_location("slime_reward_post_under_test", ROOT / "src/rollout/slime/reward_post_process.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sample = Sample({})
    sample.remove_sample, sample.reward = True, {"score": 0.0}
    with pytest.raises(RuntimeError, match="Every rollout"):
        module.post_process_rewards(SimpleNamespace(reward_key="score"), [sample])


@pytest.mark.parametrize("finish", ["stop", "length"])
def test_malformed_call_spans_select_only_sampled_call_tokens(adapter, monkeypatch, finish):
    from src.tools.tool_parser import get_tool_parser

    text = "<think>use the tool</think><tool_call><function=></function></tool_call>"
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)

    async def post(*args, **kwargs):
        return {"text": text, "meta_info": {"finish_reason": {"type": finish},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert not sample.remove_sample
    spans = sample.train_metadata["malformed_tool_call_spans"]
    if finish == "length":
        assert sample.status == Sample.Status.TRUNCATED
        assert spans == []
    else:
        assert sample.status == Sample.Status.COMPLETED
        assert sample.metadata["stop_reason"] == "malformed_tool_call"
        assert spans
        assert all(start >= text.index("<tool_call>") and end <= len(text) for start, end in spans)
        assert all(all(sample.loss_mask[start:end]) for start, end in spans)


def test_malformed_spans_after_tool_observations_use_response_token_offsets(adapter, monkeypatch):
    from src.tools.tool_parser import get_tool_parser

    manager = Manager()
    call = manager.call_tool
    observation = "Example, not assistant output: <tool_call><function=></function></tool_call>"

    def call_with_observation(*values):
        call(*values)
        return observation

    manager.call_tool = call_with_observation
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)
    good = "<tool_call><function=test_add><parameter=amount>1</parameter></function></tool_call>"
    bad = "<function=></function>"
    outputs = iter([good, f"<think>done</think><tool_call>{bad}</tool_call>"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert sample.status == Sample.Status.COMPLETED
    [span] = sample.train_metadata["malformed_tool_call_spans"]
    begin, end = span
    response_ids = sample.tokens[-sample.response_length:]
    assert response_ids[begin:end] == [ord(c) for c in bad]
    assert begin > sample.response.index(observation) + len(observation)
    assert all(sample.loss_mask[begin:end])
    assert not any(sample.loss_mask[len(good):sample.response.index("<think>")])


def test_uncertain_format_alignment_excludes_the_sample(adapter, monkeypatch):
    from src.tools.tool_parser import get_tool_parser

    text = "<tool_call>bad</tool_call>"
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)

    async def post(*unused, **kwargs):
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in "different sampled text"]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert sample.status == Sample.Status.FAILED and sample.remove_sample
    assert not any(sample.loss_mask)
    assert "decoded text differs" in sample.metadata["format_alignment_error"]


def test_format_only_groups_are_kept_even_when_task_rewards_are_equal(adapter, monkeypatch):
    hub = ModuleType("slime.rollout.filter_hub.base_types")
    hub.DynamicFilterOutput = lambda **kwargs: SimpleNamespace(**kwargs)
    monkeypatch.setitem(sys.modules, hub.__name__, hub)
    spec = importlib.util.spec_from_file_location("format_filter_test", ROOT / "src/rollout/slime/reward_post_process.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    samples = [Sample({}), Sample({})]
    for sample in samples:
        sample.reward = {"score": 0.0}
        sample.train_metadata = {"malformed_tool_call_spans": []}
    samples[0].train_metadata["malformed_tool_call_spans"] = [(0, 1)]
    settings = SimpleNamespace(reward_key="score")
    assert module.check_reward_nonzero_std(settings, samples).keep
    samples[0].remove_sample = True
    assert not module.check_reward_nonzero_std(settings, samples).keep


@pytest.mark.parametrize("context_limit, expected_status", [(4096, Sample.Status.COMPLETED), (1000, Sample.Status.TRUNCATED)])
def test_training_preserves_full_observations_within_the_token_context_budget(adapter, monkeypatch, context_limit, expected_status):
    documentation = "record details " * 200
    manager = Manager()
    original_call = manager.call_tool

    def call(cid, name, arguments):
        original_call(cid, name, arguments)
        return documentation

    manager.call_tool = call
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                             is_tool_call_attempt=lambda text: False,
                             extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text == "add" else [])
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    outputs = iter(["add", "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.rollout_max_context_len = context_limit
    sample = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    assert sample.status == expected_status
    assert sample.metadata["messages"][2]["content"] == documentation
    assert sample.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert len(sample.tokens) <= context_limit
    if expected_status == Sample.Status.COMPLETED:
        assert documentation in sample.response
    else:
        assert len(sample.tokens) == context_limit


@pytest.mark.parametrize("limit, user_turns, status", [(2, 1, "TRUNCATED"), (3, 2, "COMPLETED")])
def test_per_user_turn_step_limit_ends_the_rollout(adapter, monkeypatch, limit, user_turns, status):
    """BFCL force-quits an entry once one user turn executes more than its step limit; later turns never run."""
    from src.eval import backend

    executed = []
    turns = [[{"role": "user", "content": "next"}]]
    manager = SimpleNamespace(tool_schemas=[], tools={"step"}, max_steps_per_user_turn=limit,
                              call_tools=lambda *args: executed.append(1) or ["ok"],
                              take_user_turn=lambda metadata: turns.pop(0) if turns else None,
                              close_all=lambda: {})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    parser = Parser(extract_tool_calls=lambda text, tools: [SimpleNamespace(name="step", arguments="{}")] if text == "step" else [],
                             is_tool_call_attempt=lambda text: False, tool_call_end_token="step",
                             tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    # Three steps in the first user turn, then a reply, then the second turn's reply.
    responses = iter(["step", "step", "step", "done", "done"])

    async def post(*args, **kwargs):
        text = next(responses)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.eval_max_interaction_turns = 10
    sample = asyncio.run(adapter.generate(config, Sample({}), {}, evaluation=True))
    assert len(executed) == 3
    assert sum(message["role"] == "user" for message in sample.metadata["messages"]) == user_turns
    assert sample.status == getattr(Sample.Status, status)
