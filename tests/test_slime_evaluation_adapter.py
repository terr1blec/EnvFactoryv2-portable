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

    def filter_tools(self, envs, *, exporter_version=2):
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
    assert loaded[0][0] == original["envs"]
    assert (loaded[0][1] != main_thread) == in_thread
    assert len(loaded) == 1
    assert result.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert result.metadata["initial_state"] == original["initial_state"]
    assert result.metadata["tool_calls"] == [[{"name": "test_add", "arguments": '{"amount":1}'}], []]
    from src.utils.trajectory import normalize_trajectory
    assert normalize_trajectory(result.metadata["executed_trajectory"]) == [
        {"call_id": 0, "name": "test_add", "arguments": {"amount": 1}, "result": "added", "ok": True},
        {"call_id": 2, "name": "final_reply", "arguments": None, "result": "done", "ok": True},
    ]
    assert sum(result.loss_mask) == len("adddone")
    assert 0 in result.loss_mask  # Tool observations are excluded from the training loss.
    assert not manager.clients


@pytest.mark.parametrize("version", [None, 1, 2])
def test_rollout_prompt_uses_frozen_task_schema_version(adapter, monkeypatch, tmp_path, version):
    from src.tools.tool_manager import ToolManager

    env_path = tmp_path / "WillowBendFarm.py"
    env_path.write_text(
        "from typing import TypedDict\n"
        "from pydantic import BaseModel, Field\n"
        "from src.utils.decorator import tool\n\n"
        "class HouseCount(TypedDict):\n"
        "    house_id: str\n"
        "    bird_count: int\n\n"
        "class HouseSplit(TypedDict):\n"
        "    house_id: str\n"
        "    tons: float\n\n"
        "class FarmState(BaseModel):\n"
        "    current_time: str = Field(default='2026-07-01T00:00:00Z', description='Clock')\n\n"
        "DATABASE_SCHEMA = [FarmState]\n\n"
        "class WillowBendFarm:\n"
        "    def __init__(self, config: dict):\n"
        "        self.config = FarmState(**config)\n\n"
        "    @tool\n"
        "    def record_chick_placement(self, house_counts: list[HouseCount]) -> dict:\n"
        "        '''Record chick placements.\n\n"
        "        Args:\n"
        "            house_counts: Per-house bird counts.\n"
        "        '''\n"
        "        return {'recorded': len(house_counts)}\n\n"
        "    @tool\n"
        "    def record_feed_receipt(self, house_splits: list[HouseSplit]) -> dict:\n"
        "        '''Record feed receipts.\n\n"
        "        Args:\n"
        "            house_splits: Per-house feed tonnage.\n"
        "        '''\n"
        "        return {'recorded': len(house_splits)}\n\n"
        "TOOL_CLASS = WillowBendFarm\n",
        encoding="utf-8",
    )
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    assert manager.register_server("WillowBendFarm", str(env_path))
    rendered = []

    class CapturingTokenizer(Tokenizer):
        def apply_chat_template(self, messages, *, add_generation_prompt, **kwargs):
            rendered.append(copy.deepcopy(kwargs["tools"]))
            return super().apply_chat_template(messages, add_generation_prompt=add_generation_prompt, **kwargs)

    async def post(*unused, **kwargs):
        return {"text": "done", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in "done"]}}

    parser = Parser(extract_tool_calls=lambda text, tools: [], is_tool_call_attempt=lambda text: False,
                    tool_response_start_token="<tool_response>")
    monkeypatch.setattr(adapter, "GenerateState", lambda args: SimpleNamespace(tokenizer=CapturingTokenizer(), aborted=False))
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda bindings: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    monkeypatch.setattr(adapter, "post", post)
    metadata = {"envs": {"WillowBendFarm": {"path": "frozen/WillowBendFarm.py", "sha256": "a" * 64}},
                "initial_state": {"WillowBendFarm": {}}}
    if version is not None:
        metadata["schema_exporter_version"] = version
    try:
        result = asyncio.run(adapter.generate(args(False), Sample(metadata), {}))
        assert result.status == Sample.Status.COMPLETED
        schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in rendered[0]}
        for tool, argument, fields in [
            ("record_chick_placement", "house_counts", {"house_id", "bird_count"}),
            ("record_feed_receipt", "house_splits", {"house_id", "tons"}),
        ]:
            item = schemas["willowbendfarm_" + tool]["properties"][argument]["items"]
            if version == 2:
                assert set(item["properties"]) == set(item["required"]) == fields
            else:
                assert item == {"type": "object"}
    finally:
        manager.shutdown()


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
    assert sample.metadata["termination_reason"] == "turn_budget"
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
    from src.eval.eval_rollout import eval_sampling_params

    thinking = []
    render = Tokenizer.apply_chat_template

    def observe_template(self, messages, **kwargs):
        if kwargs["add_generation_prompt"]:
            thinking.append(kwargs.get("enable_thinking"))
        return render(self, messages, **kwargs)

    monkeypatch.setattr(Tokenizer, "apply_chat_template", observe_template)
    params = eval_sampling_params(SimpleNamespace(eval_presence_penalty=1.25, eval_repetition_penalty=1.1, eval_min_p=.03))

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
        assert params.items() <= args[1]["sampling_params"].items()
        text = next(responses)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    config = args(False)
    config.max_interaction_turns = 1
    config.max_tool_response_length = 10
    config.eval_max_interaction_turns = 2
    config.eval_max_tool_response_length = 0
    sample = asyncio.run(adapter.generate(config, Sample({}), params, evaluation=True))
    assert sample.status == Sample.Status.COMPLETED
    assert thinking == [True, True]
    assert sample.metadata["messages"][2] == {"role": "tool", "content": documentation}


@pytest.mark.parametrize("evaluation, expected_budgets, expected_status", [
    (True, [256, 256, 256], "COMPLETED"),
    (False, [256, 56], "TRUNCATED"),
])
def test_response_limit_is_per_call_for_eval_and_per_trajectory_for_training(adapter, monkeypatch, evaluation, expected_budgets, expected_status):
    """Evaluation can complete multi-call tasks beyond the training trajectory cap."""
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
    assert sample.effective_response_length == (404 if evaluation else 256)
    assert sample.metadata["termination_reason"] == ("completed" if evaluation else "response_budget")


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
    adapter._mark_failed(sample, "simulated stale retry flag")
    state.aborted = False
    second = asyncio.run(adapter.generate(args(False), sample, {}))
    assert second.status == Sample.Status.COMPLETED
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


@pytest.mark.parametrize("reason, preserve, expected", [
    ("response_budget", True, .95), ("context_budget", True, .95),
    ("turn_budget", True, .95), ("step_budget", True, .95),
    ("generation_limit", True, 0.0), (None, True, 0.0), ("response_budget", False, 0.0),
])
def test_budget_truncation_keeps_executed_partial_without_completion_bonus(adapter, monkeypatch, reason, preserve, expected):
    spec = importlib.util.spec_from_file_location("truncation_reward", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "compute_tool_reward_fcn",
                        lambda *a, **kw: {"score": 1.3, "success": 1.0, "graded": 1.0})
    sample = Sample({"grade_fcn": "state", "rollout_state": {"Test": {}},
                     "executed_trajectory": [], "termination_reason": reason})
    sample.response = "unfinished"
    sample.status = Sample.Status.TRUNCATED
    settings = args(False)
    settings.reward_success_bonus = .3
    settings.reward_preserve_truncated_partial = preserve
    settings.reward_truncation_penalty = .05
    result = asyncio.run(module.reward(settings, sample))
    assert result["score"] == pytest.approx(expected)
    assert result["raw_partial"] == pytest.approx(1.0)
    assert result["raw_success"] == 1
    assert result["success"] == 0
    assert not sample.remove_sample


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
    else:
        assert sample.status == Sample.Status.COMPLETED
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


@pytest.mark.parametrize("disabled_control", [
    None, "reward_format_penalty_per_call", "reward_format_penalty_max", "reward_format_token_weight_max",
])
def test_uncertain_format_alignment_excludes_only_when_feedback_enabled(adapter, monkeypatch, disabled_control):
    from src.tools.tool_parser import get_tool_parser

    text = "<tool_call>bad</tool_call>"
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: Manager())
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)

    async def post(*unused, **kwargs):
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in "different sampled text"]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    if disabled_control:
        setattr(settings, disabled_control, 0)
    sample = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    if disabled_control:
        assert sample.status == Sample.Status.COMPLETED and not sample.remove_sample
        assert sample.train_metadata["malformed_tool_call_spans"] == []
        assert "format_alignment_error" not in sample.metadata
    else:
        assert sample.status == Sample.Status.FAILED and sample.remove_sample
        assert not any(sample.loss_mask)
        assert "decoded text differs" in sample.metadata["format_alignment_error"]


@pytest.mark.parametrize("disabled_control", [
    "reward_format_penalty_per_call", "reward_format_penalty_max", "reward_format_token_weight_max",
])
def test_disabled_format_feedback_reports_zero_nominal_budget(adapter, monkeypatch, disabled_control):
    spec = importlib.util.spec_from_file_location("disabled_format_reward", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "compute_tool_reward_fcn", lambda *args, **kwargs: {"score": .6, "success": 0})
    sample = Sample({"rollout_state": {"Test": {"value": 1}}})
    sample.response = ""
    sample.train_metadata = {"malformed_tool_call_spans": [(0, 1)]}
    settings = args(False)
    setattr(settings, disabled_control, 0)
    result = asyncio.run(module.reward(settings, sample))
    assert result["penalty_format"] == 0
    assert result["score"] == .6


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


@pytest.mark.parametrize("failure", ["initialize", "execute"])
def test_host_tool_failure_masks_rollout_and_closes_open_clients(adapter, monkeypatch, failure):
    manager = Manager()

    def fail(*values):
        raise RuntimeError("host environment unavailable")

    setattr(manager, "get_or_create_client" if failure == "initialize" else "call_tool", fail)
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                    is_tool_call_attempt=lambda text: False,
                    extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')])
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)

    async def post(*unused, **kwargs):
        return {"text": "add", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in "add"]}}

    monkeypatch.setattr(adapter, "post", post)
    sample = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert sample.status == Sample.Status.FAILED and sample.remove_sample
    assert sample.loss_mask == [0, 0, 0]
    assert sample.metadata["executed_trajectory"] == []
    assert sample.metadata["rollout_stats"]["num_generated_tokens"] == 3
    assert "host environment unavailable" in sample.metadata["failure_reason"]
    assert not manager.clients


def test_benchmark_does_not_require_training_format_alignment(adapter, monkeypatch):
    from src.eval import backend
    from src.tools.tool_parser import get_tool_parser

    manager = SimpleNamespace(tool_schemas=[], tools=set(), take_user_turn=lambda metadata: None,
                              close_all=lambda: {"Benchmark": {"value": 1}})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)

    async def post(*unused, **kwargs):
        return {"text": "<tool_call>broken</tool_call>", "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in "engine tokens"]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.reward_validate_tool_schema = True
    sample = asyncio.run(adapter.generate(settings, Sample({"envs": []}), {}, evaluation=True))
    assert sample.status == Sample.Status.COMPLETED and not sample.remove_sample
    assert sample.metadata["rollout_state"] == {"Benchmark": {"value": 1}}
    assert sample.train_metadata["malformed_tool_call_spans"] == []
    assert "format_alignment_error" not in sample.metadata


@pytest.mark.parametrize("name, arguments, expected", [
    ("unknown", "{}", "Unknown function"),
    ("test_add", "not json", "Invalid JSON"),
    ("test_add", "[]", "Error calling test_add"),
    ("test_add", "null", "Error calling test_add"),
    ("test_add", "{}", "native business rejection"),
])
def test_native_policy_tool_errors_remain_observations(adapter, name, arguments, expected):
    from src.tools.tool_manager import ToolManager

    def reject(**arguments):
        raise ValueError("native business rejection")

    manager = object.__new__(ToolManager)
    from src.tools.tool_schema import OpenAIFunctionToolSchema
    manager._servers = {"Test": {}}
    manager._tool_schemas = {"test_add": OpenAIFunctionToolSchema(
        type="function", function={"name": "test_add", "description": "Native business refusal",
                                   "parameters": {"type": "object", "properties": {}}},
    )}
    manager._clients = {"Test-smoke": {"tools": {"add": reject}}}
    try:
        results = adapter.call_tools(manager, [SimpleNamespace(name=name, arguments=arguments)],
                                     {"test_add"}, {"Test": "Test-smoke"}, {}, "smoke")
        assert len(results) == 1 and expected in results[0]
    finally:
        manager.shutdown()


def test_budget_stop_preserves_prior_execution_and_feedback_without_executing_final_batch(adapter, monkeypatch):
    from src.tools.tool_parser import get_tool_parser

    manager = Manager()
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)
    first = "<tool_call><function=test_add><parameter=amount>1</parameter></function></tool_call>"
    unexecuted = "<function=test_add><parameter=amount>10</parameter></function>"
    bad = "<function=></function>"
    last = "<tool_call>" + unexecuted + bad + "</tool_call>"
    outputs = iter([(first, "stop"), (last, "length")])

    async def post(*unused, **kwargs):
        text, finish = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": finish},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.rollout_max_response_len = len(first) + len(last)
    settings.reward_preserve_truncated_partial = True
    settings.reward_truncation_penalty = .05
    sample = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    assert sample.status == Sample.Status.TRUNCATED and not sample.remove_sample
    assert sample.metadata["termination_reason"] == "response_budget"
    assert sample.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert sample.metadata["rollout_stats"]["num_tool_calls"] == 1
    assert sample.metadata["tool_calls"] == [[{"name": "test_add", "arguments": '{"amount": 1}'}]]
    [span] = sample.train_metadata["malformed_tool_call_spans"]
    response_ids = sample.tokens[-sample.response_length:]
    assert "".join(chr(token) for token in response_ids[slice(*span)]) == bad
    assert all(sample.loss_mask[slice(*span)])
    assert not manager.clients

    # Grade the real host-produced world in the real killable reward worker.
    sample.metadata["grade_fcn"] = '''CONSTRAINTS=[]
SUBGOALS=[{"id":"value","description":"Increment value"}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints":[],"subgoals":[{"id":"value","passed":final_state["Test"]["value"]==1,"evidence":{}}]}
'''
    spec = importlib.util.spec_from_file_location("budget_consumer_reward", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = asyncio.run(module.reward(settings, sample))
    assert result["graded"] == 1 and not sample.remove_sample
    assert result["raw_partial"] == pytest.approx(1)
    assert result["raw_score"] == pytest.approx(1.0)
    assert result["score"] == pytest.approx(.95) and result["success"] == 0
    assert result["penalty_format"] == pytest.approx(.05)


@pytest.mark.parametrize("batch_size", [1, 2])
def test_repeated_failed_calls_have_local_spans_without_changing_scalar_reward(adapter, monkeypatch, batch_size):
    from src.tools.tool_parser import get_tool_parser

    class StalledManager(Manager):
        def get_config(self, cid):
            return copy.deepcopy(self.clients[cid])

        def call_tool(self, cid, name, arguments):
            return '{"error": {"code": "PREDECESSOR_MISMATCH", "message": "v1 requires null"}}'

    manager = StalledManager()
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)
    functions = ["<function=test_add><parameter=amount>" + str(i + 1) + "</parameter></function>"
                 for i in range(batch_size)]
    call = "<tool_call>" + "".join(functions) + "</tool_call>"
    outputs = iter([call, call, call, "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.rollout_max_response_len = 2048
    settings.max_interaction_turns = 5
    settings.reward_repetition_penalty_per_call = .02
    sample = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    assert sample.status == Sample.Status.COMPLETED and not sample.remove_sample
    assert sample.train_metadata["malformed_tool_call_spans"] == []
    spans = sample.train_metadata["repetition_tool_call_spans"]
    assert len(spans) == batch_size
    response_ids = sample.tokens[-sample.response_length:]
    assert ["".join(chr(token) for token in response_ids[start:end]) for start, end in spans] == functions
    assert all(start >= sample.response.find(call) + len(call) * 2 for start, end in spans)
    assert all(all(sample.loss_mask[start:end]) for start, end in spans)
    key = "num_repetition_single_calls" if batch_size == 1 else "num_repetition_cycle_calls"
    assert sample.metadata["rollout_stats"][key] == batch_size
    assert len(sample.metadata["executed_trajectory"]) == 7
    assert sample.metadata["executed_trajectory"][-1] == {"role": "assistant", "content": "done"}
    assert not manager.clients

    spec = importlib.util.spec_from_file_location("repetition_reward_under_test", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "compute_tool_reward_fcn", lambda *a, **k: {"score": .5, "success": 0, "graded": 1})
    result = asyncio.run(module.reward(settings, sample))
    assert result["penalty_repetition"] == pytest.approx(.02 * batch_size)
    assert result["score"] == .5 and result["task_score"] == .5 and result["penalty"] == 0


def test_repetition_never_labels_unexecuted_final_budget_call(adapter, monkeypatch):
    from src.tools.tool_parser import get_tool_parser

    class StalledManager(Manager):
        def get_config(self, cid):
            return copy.deepcopy(self.clients[cid])

        def call_tool(self, cid, name, arguments):
            return '{"error": {"code": "INVALID_ARGUMENT"}}'

    manager = StalledManager()
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)
    call = "<tool_call><function=test_add><parameter=amount>1</parameter></function></tool_call>"

    async def post(*unused, **kwargs):
        return {"text": call, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in call]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.max_interaction_turns = 3
    settings.rollout_max_response_len = 1024
    settings.reward_repetition_penalty_per_call = .02
    sample = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    assert sample.status == Sample.Status.TRUNCATED
    assert sample.metadata["termination_reason"] == "turn_budget"
    assert len(sample.metadata["executed_trajectory"]) == 4
    assert sample.train_metadata["repetition_tool_call_spans"] == []


def test_eval_with_repetition_enabled_does_not_snapshot_or_label_tools(adapter, monkeypatch):
    from src.eval import backend
    from src.tools.tool_parser import get_tool_parser

    call = "<tool_call><function=test_add><parameter=amount>1</parameter></function></tool_call>"
    outputs = iter([call, call, call, "done"])
    manager = SimpleNamespace(tool_schemas=[], tools={"test_add"}, take_user_turn=lambda metadata: None,
                              call_tools=lambda *args: ['{"error": {"code": "INVALID_ARGUMENT"}}'],
                              close_all=lambda: {"Test": {"value": 0}})
    monkeypatch.setattr(backend, "create_eval_manager", lambda args, metadata: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", get_tool_parser)

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "post", post)
    settings = args(False)
    settings.reward_repetition_penalty_per_call = .02
    settings.eval_max_response_len = 2048
    sample = asyncio.run(adapter.generate(settings, Sample({"envs": ["Test"]}), {}, evaluation=True))
    assert sample.status == Sample.Status.COMPLETED
    assert sample.train_metadata["repetition_tool_call_spans"] == []


@pytest.mark.parametrize("closing,recorded", [
    ("<think>scratch: ORD-1 $9</think>\n\nORD-1 costs $10.", "ORD-1 costs $10."),
    ("<think>only reasoning</think>\n", None),
    ("<think>ORD-1 costs $10 without a visible answer", None),
    ("ORD-1 costs $10.<think>unclosed private reasoning", "ORD-1 costs $10."),
    ("ORD-1 costs $10.", "ORD-1 costs $10."),
])
def test_completed_rollout_records_the_visible_closing_reply_for_host_grading(adapter, monkeypatch, closing, recorded):
    from src.utils.trajectory import final_reply_text, normalize_trajectory

    manager = Manager()
    outputs = iter(["add", closing])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                    is_tool_call_attempt=lambda text: False,
                    extract_tool_calls=lambda text, tools: [SimpleNamespace(name="test_add", arguments='{"amount":1}')] if text == "add" else [])
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "post", post)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    result = asyncio.run(adapter.generate(args(False), Sample(row()), {}))
    assert result.status == Sample.Status.COMPLETED
    events = normalize_trajectory(result.metadata["executed_trajectory"])
    assert [event["name"] for event in events][0] == "test_add"
    assert final_reply_text(events, None) == recorded


def test_malformed_closing_text_is_not_recorded_as_a_reply(adapter, monkeypatch):
    manager = Manager()

    async def post(*unused, **kwargs):
        text = "<tool_call>broken"
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    parser = Parser(tool_call_end_token="</tool_call>", tool_response_start_token="<tool_response>",
                    is_tool_call_attempt=lambda text: True, extract_tool_calls=lambda text, tools: [])
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "post", post)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    settings = args(False)
    settings.stop_on_malformed_tool_calls = True
    result = asyncio.run(adapter.generate(settings, Sample(row()), {}))
    assert result.status == Sample.Status.COMPLETED
    assert result.metadata["executed_trajectory"] == []


def test_tokenizer_reasoning_policy_is_cached_and_isolated(adapter):
    class ReasoningTokenizer:
        def __init__(self, keep):
            self.keep = keep
            self.probes = 0

        def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
            self.probes += 1
            return "".join(message["content"] for message in messages) if self.keep else "final"

    keep, strip = ReasoningTokenizer(True), ReasoningTokenizer(False)
    content = "<think>private</think>\n\nanswer"
    for _ in range(2):
        assert adapter._strip_reasoning_in_history(keep, content) == content
        assert adapter._strip_reasoning_in_history(strip, content) == "answer"
    assert keep.probes == strip.probes == 1



def test_tokenizer_suffix_fallback_is_cached_and_isolated(adapter):
    class PrefixTokenizer:
        def __init__(self, prefix, separator):
            self.prefix, self.separator = prefix, separator
            self.probes = 0

        def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
            if not add_generation_prompt:
                self.probes += 1
            return self.prefix + "".join(
                f"{message['role']}:{message['content']}<eos>{self.separator}" for message in messages
            ) + ("assistant:" if add_generation_prompt else "")

    first, second = PrefixTokenizer("FIRST", "\n"), PrefixTokenizer("SECOND", "\n\n")
    observations = [{"role": "tool", "content": "result"}]
    for _ in range(2):
        assert adapter._render_new_messages(first, [], observations, [], "<eos>") == "\ntool:result<eos>\nassistant:"
        assert adapter._render_new_messages(second, [], observations, [], "<eos>") == "\n\ntool:result<eos>\n\nassistant:"



def test_observations_append_without_retokenizing_generated_ids(adapter):
    class RecordingTokenizer(Tokenizer):
        def __init__(self):
            self.encoded = []

        def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
            return "TOOLS" + super().apply_chat_template(messages, add_generation_prompt=add_generation_prompt)

        def __call__(self, text, **kwargs):
            self.encoded.append(text)
            return super().__call__(text, **kwargs)

    tokenizer = RecordingTokenizer()
    tools = Manager().filter_tools(["Test"])
    content = "<think>raw reasoning</think>\nadd"
    messages = [{"role": "user", "content": "question"}, {"role": "assistant", "content": content}]
    sample = Sample({})
    sample.tokens = [101, 202, 999999]
    sample.response = content
    sample.response_length = 1
    sample.loss_mask = [1]
    sample.rollout_log_probs = [-0.125]
    observations = [{"role": "tool", "content": "raw result"}]
    truncated = asyncio.run(adapter._append_messages(
        args(False), sample, tokenizer, messages, observations, tools, "<eos>", False, 2, 4096,
    ))
    suffix = "tool:raw result<eos>assistant:"
    assert not truncated
    assert tokenizer.encoded == [suffix]
    assert sample.tokens == [101, 202, 999999] + [ord(char) for char in suffix]
    assert sample.loss_mask == [1] + [0] * len(suffix)
    assert sample.rollout_log_probs == [-0.125] + [0.0] * len(suffix)
    assert sample.response == content + suffix



@pytest.mark.parametrize("content", ["ping", "literal <|endoftext|> token"])
def test_role_delimited_observations_preserve_generated_tensors(adapter, content):
    class RoleTokenizer(Tokenizer):
        eos_token = "<|endoftext|>"

        def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
            if not messages:
                raise ValueError("Cannot render an empty conversation")
            # GLM-5.3-Flash's official text-only role/observation framing has
            # no EOS terminators (revision 46a050bec13002ad29ee795c16e61cf4fa3c4a9c).
            text = "[gMASK]<sop><|system|>Reasoning Effort: Max"
            if tools:
                text += "<|system|><tools>" + str(tools) + "</tools>"
            for index, message in enumerate(messages):
                if message["role"] == "tool":
                    if not index or messages[index - 1]["role"] != "tool":
                        text += "<|observation|>"
                    text += "<tool_response>" + message["content"] + "</tool_response>"
                else:
                    text += "<|" + message["role"] + "|>" + message["content"]
            return text + ("<|assistant|><think>" if add_generation_prompt else "")

    tokenizer = RoleTokenizer()
    messages = [
        {"role": "system", "content": "Literal <|endoftext|> in instructions"},
        {"role": "user", "content": "Literal <|endoftext|> in the query"},
        {"role": "assistant", "content": content},
    ]
    tools = [{"type": "function", "function": {"name": "ping", "description": "Literal <|endoftext|> in schema"}}]
    observations = [{"role": "tool", "content": "result"}]
    suffix = "<|observation|><tool_response>result</tool_response><|assistant|><think>"
    sample = Sample({})
    sample.tokens = [101, 999999]
    sample.response = content
    sample.response_length = 1
    sample.loss_mask = [1]
    sample.rollout_log_probs = [-0.125]
    truncated = asyncio.run(adapter._append_messages(
        args(False), sample, tokenizer, messages, observations, tools, tokenizer.eos_token, False, 2, 4096,
    ))
    assert not truncated
    assert sample.tokens == [101, 999999] + [ord(char) for char in suffix]
    assert sample.response == content + suffix
    assert sample.loss_mask == [1] + [0] * len(suffix)
    assert sample.rollout_log_probs == [-0.125] + [0.0] * len(suffix)
    # The no-history fallback must also omit the system/user probe bytes.
    assert adapter._render_new_messages(tokenizer, [], observations, [], tokenizer.eos_token) == suffix


@pytest.mark.parametrize("mode, error", [
    ("off", None), ("shadow", None), ("apply", None), ("apply", "snapshot_error"),
    ("apply", "call_alignment"), ("apply", "timeout"), ("apply", "final_alignment"),
    ("apply", "readonly_effect"), ("apply", "sibling"), ("apply", "evidence_mismatch"),
    ("shadow", "unbound_grade"), ("shadow", "prerequisite"), ("apply", "prerequisite"),
])
def test_step_feedback_from_real_batch_to_worker_without_mutating_terminal_reward(adapter, monkeypatch, mode, error):
    import subprocess
    from src.rewards import step_credit

    class SnapshotManager(Manager):
        def get_config(self, cid):
            if error == "snapshot_error":
                raise ValueError("unavailable")
            return copy.deepcopy(self.clients[cid])

        def filter_tools(self, *args, **kwargs):
            return [{"type": "function", "function": {"name": name, "parameters": {
                "type": "object", "properties": {"amount": {"type": "integer"}, "draft": {"type": "string"}}}}}
                    for name in ("test_add", "test_scratch")]

        def call_tool(self, cid, name, arguments):
            if name == "test_scratch":
                self.clients[cid]["scratch"] = arguments["amount"]
                if error == "prerequisite":
                    self.clients[cid]["draft"] = "DRAFT-001"
                    return '{"draft":"DRAFT-001"}'
                return "scratch"
            return super().call_tool(cid, name, arguments)

    manager = SnapshotManager()
    operations = [("add", 1), ("add", 2)] if error == "sibling" else [("scratch", 1), ("add", 3)]
    functions = [f"<function=test_{name}><parameter=amount>{n}</parameter></function>" for name, n in operations]
    closing = "done<think>hidden" if error == "final_alignment" else "<think>hidden</think>done<eos>"
    outputs = iter(["<think>scratch</think><tool_call>" + "".join(functions) + "</tool_call>", closing])
    if error == "prerequisite":
        functions[1] = functions[1].replace("</function>", "<parameter=draft>DRAFT-001</parameter></function>")
        outputs = iter([f"<think>step</think><tool_call>{fn}</tool_call>" for fn in functions] + [closing])

    async def post(*args, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "post", post)
    if error == "call_alignment":
        monkeypatch.setattr(adapter, "locate_tool_call_token_spans", lambda *unused: [])
    if error == "timeout":
        def timeout(payload, *, deadline):
            assert deadline > 0
            raise subprocess.TimeoutExpired("grader", 1)

        monkeypatch.setattr(step_credit, "in_worker", timeout)
    md = dict(row(), _step_trace="fake", step_credit={"status": "fake"})
    if error == "readonly_effect":
        md["expected_action_mode"] = "readonly_reply"
    md["grade_fcn"] = '''CONSTRAINTS=[]
SUBGOALS=[{"id":"value","description":"Increment value"}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints":[],"subgoals":[{"id":"value","passed":final_state["Test"]["value"]==3,"evidence":{}}]}
'''
    settings = args(False)
    settings.reward_step_mode = mode
    if error == "prerequisite":
        settings.reward_step_prerequisite_share = .10
    settings.advantage_estimator = "grpo"
    settings.rewards_normalization = True
    settings.rollout_max_response_len = 1024
    sample = asyncio.run(adapter.generate(settings, Sample(md), {}))
    assert not sample.remove_sample and sample.status is Sample.Status.COMPLETED and not manager.clients
    assert "_step_trace" not in sample.metadata and "step_credit" not in sample.metadata
    if mode != "off" and not error:
        assert [sample.response[a:b] for a, b in sample._step_trace.spans] == [*functions, "done"]
    spec = importlib.util.spec_from_file_location("step_reward", ROOT / "src/rollout/slime/reward.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if error in ("evidence_mismatch", "unbound_grade"):
        grade = module.compute_tool_reward_fcn

        def drift(*args, **kwargs):
            result = grade(*args, **kwargs)
            assert len(result["grade_report_sha256"]) == 64
            result["grade_report_sha256"] = None if error == "unbound_grade" else "0" * 64
            return result

        monkeypatch.setattr(module, "compute_tool_reward_fcn", drift)
    outcome = asyncio.run(module.reward(settings, sample))
    assert not hasattr(sample, "_step_trace") and not sample.remove_sample
    assert "grade_report_sha256" not in outcome
    assert outcome["score"] == pytest.approx(1.0) and outcome["success"] == 1
    if mode == "off":
        assert "step_credit" not in sample.metadata
    elif error == "prerequisite":
        detail = sample.metadata["step_credit"]
        assert detail["status"] == "ok" and detail["prerequisite_writes"] == 1
        assert detail["prerequisite_gain"] == pytest.approx(.1)
        if mode == "apply":
            spans = sample.train_metadata["step_credit_spans"]
            assert [sample.response[a:b] for a, b, _ in spans] == functions
            assert [gain for a, b, gain in spans] == pytest.approx([.1, .9])
        else:
            assert "step_credit_spans" not in sample.train_metadata
        return
    elif error == "sibling":
        assert sample.metadata["step_credit"]["status"] == "ok"
        assert sample.metadata["step_credit"]["protected_writes"] == 1
        assert sample.metadata["step_credit"]["active"]
    else:
        assert sample.metadata["step_credit"]["status"] == (error or "ok")
    if mode == "apply" and error in (None, "sibling"):
        spans = sample.train_metadata["step_credit_spans"]
        assert [sample.response[a:b] for a, b, _ in spans] == functions[1:]
        assert [gain for a, b, gain in spans] == [1]
        assert all(all(sample.loss_mask[a:b]) for a, b, _ in spans)
    else:
        assert "step_credit_spans" not in sample.train_metadata


@pytest.mark.parametrize("credit", [None, "step", "logit", "vppo_anchor", "rgcc"])
def test_hierarchical_training_uses_discovery_menu_and_native_execution(adapter, monkeypatch, credit):
    from src.utils.trajectory import normalize_trajectory

    class HierManager(Manager):
        def filter_tools(self, envs, *, exporter_version=2):
            assert envs == ["Test"]
            return [{
                "type": "function",
                "function": {
                    "name": "test_add",
                    "description": "Add an amount.",
                    "parameters": {
                        "type": "object",
                        "properties": {"amount": {"type": "integer"}},
                        "required": ["amount"],
                    },
                },
            }]

        def discovery_groups(self, envs, tools):
            assert envs == ["Test"]
            return {"Test": tools}

    manager = HierManager()
    seen_tools = []

    def extract(text, tools):
        seen_tools.append([tool["function"]["name"] for tool in tools])
        if text == "unlock":
            return [SimpleNamespace(name="unlock_agent_tool",
                                    arguments='{"agent_tool_name": "test_add"}')]
        if text == "add":
            return [SimpleNamespace(
                name="call_agent_tool",
                arguments='{"agent_tool_name": "test_add", "arguments": "{\\"amount\\": 1}"}',
            )]
        return []

    parser = Parser(tool_call_end_token="add", tool_response_start_token="<tool_response>",
                    is_tool_call_attempt=lambda text: False, extract_tool_calls=extract)
    outputs = iter(["unlock", "add", "done"])

    async def post(*unused, **kwargs):
        text = next(outputs)
        return {"text": text, "meta_info": {"finish_reason": {"type": "stop"},
                "output_token_logprobs": [(-0.1, ord(c), None) for c in text]}}

    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    monkeypatch.setattr(adapter, "get_tool_parser", lambda name: parser)
    monkeypatch.setattr(adapter, "post", post)
    sample = Sample({**row(), "tool_protocol": "hierarchical"})
    settings = args()
    if credit:
        sample.metadata["grade_fcn"] = '''CONSTRAINTS=[]
SUBGOALS=[{"id":"value","description":"Increment value"}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints":[],"subgoals":[{"id":"value","passed":final_state["Test"]["value"]==1,"evidence":{}}]}
'''
        if credit == "step":
            settings.reward_step_mode = "shadow"
        else:
            settings.calibrated_gae_mode = "shadow"
            settings.calibrated_gae_model = credit
    sample.prompt = [
        {"role": "system", "content": "Use tools. ### Using Agent Tools"},
        {"role": "user", "content": "Add one"},
    ]
    result = asyncio.run(adapter.generate(settings, sample, {}))

    assert result.status == Sample.Status.COMPLETED
    assert manager.clients == {}
    assert result.metadata["rollout_state"] == {"Test": {"value": 1}}
    assert result.metadata["rollout_stats"]["num_tool_calls"] == 1
    assert all({
        "load_environment_tools", "unlock_agent_tool", "call_agent_tool",
    } == set(names) for names in seen_tools)
    events = normalize_trajectory(result.metadata["executed_trajectory"])
    assert [event["name"] for event in events] == ["test_add", "final_reply"]
    assert events[0]["arguments"] == {"amount": 1}
    assert events[0]["result"] == "added"
    if credit:
        assert not hasattr(result, "_step_trace")
        spec = importlib.util.spec_from_file_location("hier_reward", ROOT / "src/rollout/slime/reward.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        outcome = asyncio.run(module.reward(settings, result))
        assert outcome["success"] == 1 and not result.remove_sample
        assert not hasattr(result, "_rgcc_payload")
        assert not {"step_credit", "_prefix_features", "_rgcc_credit"}.intersection(result.metadata)
        result.metadata["rollout_state"] = {}
        assert asyncio.run(module.reward(settings, result))["score"] == 0 and result.remove_sample
    assert result.metadata["tool_calls"] == [
        [{"name": "unlock_agent_tool", "arguments": '{"agent_tool_name": "test_add"}'}],
        [{"name": "call_agent_tool", "arguments": '{"agent_tool_name": "test_add", "arguments": "{\\"amount\\": 1}"}'}],
        [],
    ]


def test_invalid_tool_protocol_marks_training_sample_failed(adapter, monkeypatch):
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager",
                        lambda envs: pytest.fail("invalid protocol reached environment loading"))
    sample = Sample({**row(), "tool_protocol": "typo"})
    result = asyncio.run(adapter.generate(args(), sample, {}))
    assert result.status == Sample.Status.FAILED
    assert result.remove_sample
    assert "Invalid metadata.tool_protocol" in result.metadata["failure_reason"]
