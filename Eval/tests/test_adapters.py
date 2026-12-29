import asyncio
import gzip
import importlib
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace, ModuleType
from unittest.mock import Mock

import pytest

from adapters.automationbench import hooks as ab
from adapters.vitabench import hooks as vita
from adapters.bfcl import registry, v3_parallel
from adapters.claw_eval.context_failure import task_with_context_failure
from adapters.claw_eval.finish_claw import collect
from adapters.claw_eval.worker import stage_fixtures
from lib.import_patch import patches, transform
from lib import config
from lib.paths import P
from lib.run_meta import git, verify_repo
from lib.source import materialize


def test_claw_patch_hunk_ranges():
    patch = P.adapters / "claw_eval/hpc4.patch"
    headers = iter(line for line in patch.read_text().splitlines() if line.startswith("@@ "))
    for hunks in patches(patch).values():
        offset = 0
        for start, before, after in hunks:
            header = next(headers)
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", header)
            assert match, header
            assert (int(match[1]), int(match[2] or 1)) == (start + 1, len(before)), header
            assert (int(match[3]), int(match[4] or 1)) == (max(1, start + 1) + offset, len(after)), header
            offset += len(after) - len(before)
    assert next(headers, None) is None


def test_claw_docker_random_port_is_loopback_only():
    hunks = patches(P.adapters / "claw_eval/hpc4.patch")["src/claw_eval/runner/sandbox_runner.py"]
    start = next(after for _, _, after in hunks if any("containers.run(" in line for line in after))
    scope = {}
    exec('class SandboxRunner:\n    def start_container(self, run_id):\n        """Launch.\n' + "".join(start), scope)
    runner = scope["SandboxRunner"]()
    runner._config = SimpleNamespace(runtime="docker", sandbox_port=8080, memory_limit="4g", cpu_limit=2)
    runner._image = "test"
    runner._docker = Mock()
    runner._proxy_env = dict
    runner.start_container("trial")
    assert runner._docker.containers.run.call_args.kwargs["ports"] == {"8080/tcp": ("127.0.0.1", None)}


def test_claw_direct_judge_calls():
    hunks = patches(P.adapters / "claw_eval/hpc4.patch")["src/claw_eval/graders/llm_judge.py"]
    # Complete the pinned __init__ hunk without importing the upstream package.
    init = next(after for _, _, after in hunks if any("self.client = OpenAI(" in line for line in after))
    source = "class LLMJudge:\n    def __init__(self,\n" + "".join(init) + "                root)\n"
    clients = []

    def openai(**kwargs):
        client = Mock()
        clients.append(client.chat.completions.create)
        return client

    scope = {"OpenAI": openai}
    exec(source, scope)
    judge = scope["LLMJudge"](model_id="deepseek", temperature=0.7)
    create = judge.client.chat.completions.create
    extra = {"temperature": 0.9, "top_k": 7, "repetition_penalty": 2.0, "thinking": {"type": "enabled"},
             "chat_template_kwargs": {"enable_thinking": True, "preserve_thinking": True}}
    expected = {"repetition_penalty": 1.0, "thinking": {"type": "disabled"},
                "chat_template_kwargs": {"enable_thinking": False}}
    assert create(model="deepseek", messages=[], max_tokens=8192) is clients[0].return_value
    clients[0].assert_called_once_with(model="deepseek", messages=[], max_tokens=8192,
                                       temperature=0.0, top_p=1.0, presence_penalty=0.0, extra_body=expected)
    create(temperature=1.0, top_p=0.5, presence_penalty=1.5, extra_body=extra, timeout=60)
    clients[0].assert_called_with(temperature=0.0, top_p=1.0, presence_penalty=0.0, timeout=60,
                                 extra_body={**expected, "top_k": 7, "chat_template_kwargs":
                                             {"enable_thinking": False, "preserve_thinking": True}})
    assert extra["chat_template_kwargs"]["enable_thinking"] and extra["temperature"] == 0.9
    gemini = scope["LLMJudge"](model_id="gemini", base_url="https://example.invalid/v1")
    assert gemini.client.chat.completions.create is clients[1]


@pytest.mark.parametrize("count", [2, 3, 4])
def test_claw_context_trials(tmp_path, monkeypatch, count):
    monkeypatch.setenv("CLAW_CONTEXT_LIMIT", "122880")
    traces = tmp_path / "traces"
    traces.mkdir()
    failure = "Error code: 400 maximum context length is 122880 tokens, requested 16384 output tokens"
    for i in range(count):
        start = dict(type="trace_start", trace_id=str(i), timestamp="2026-12-12T01:00:00+08:00", task_id="T076")
        end = dict(type="trace_end", trace_id=str(i), failure_modes=[failure] if i == 0 else [])
        events = [start, end]
        if i == 0:
            assert task_with_context_failure(start, end) == "T076"
            assert task_with_context_failure(start, dict(end, failure_modes=[failure.replace("122880", "262144")])) is None
        else:
            events.append(dict(type="grading_result", passed=True))
        (traces / f"{i}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in events))
    if count == 3:
        assert collect(tmp_path, {"T076"}) == ([[False, True, True]], 1)
    else:
        with pytest.raises(ValueError, match="3 valid trials"):
            collect(tmp_path, {"T076"})


@pytest.mark.parametrize("linked_task", [False, True])
def test_claw_stages_private_grader_and_services(tmp_path, linked_task):
    fixtures = tmp_path / "runtime/fixtures"
    src = tmp_path / "work/claw-eval"
    legacy = tmp_path / "legacy"
    grader = Path("tasks/T001zh_email_triage/grader.py")
    for root in (fixtures, src, legacy):
        (root / "tasks").mkdir(parents=True)
    (legacy / grader.parent).mkdir()
    (legacy / grader).write_text("original")
    (src / grader.parent).mkdir()
    (src / grader).write_text("patched")
    (src / "mock_services").mkdir()
    (legacy / "mock_services").mkdir()
    (fixtures / "mock_services").symlink_to(legacy / "mock_services")
    if linked_task:
        (fixtures / grader.parent).symlink_to(legacy / grader.parent)
    else:
        (fixtures / grader.parent).mkdir()
        (fixtures / grader).symlink_to(legacy / grader)
    blob = legacy / "data.bin"
    blob.write_bytes(b"fixture")
    (fixtures / "data.bin").symlink_to(blob)

    staged = stage_fixtures(fixtures, src)
    assert (staged / "mock_services").readlink() == src / "mock_services"
    assert (fixtures / "mock_services").readlink() == legacy / "mock_services"
    assert (staged / "data.bin").readlink() == blob
    assert not (staged / grader).is_symlink()
    assert (staged / grader).read_text() == "patched"
    assert (fixtures / grader).samefile(legacy / grader)
    assert (legacy / grader).read_text() == "original"


def original(root, adapter, file, prefix, suffix):
    h, = patches(P.adapters / adapter / "hpc4.patch")[file]
    start, old, _ = h
    contents = "\n" * (start - len(prefix.splitlines())) + prefix + "".join(old) + suffix
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents)
    return path


def test_automation_hooks_load_real_hunks(tmp_path, monkeypatch):
    pkg = "automationbench"
    prefix = "def google_ads_conversion_sent(conversions, value):\n    for conv in conversions:\n        if conv is None:\n"
    path = original(tmp_path, pkg, pkg + "/rubric/assertions/google_ads.py", prefix, "    return False\n")
    names = ["slack_get_message_reactions", "slack_get_thread_replies", "slack_find_user_by_email",
             "slack_find_user_by_name", "slack_set_status", "slack_find_user_by_id"]
    tools = original(tmp_path, pkg, pkg + "/tools/__init__.py", "".join(f"{n} = '{n}'\n" for n in names)
                     + "ALL_TOOLS = [\n", "]\n")
    before = [p.read_bytes() for p in (path, tools)]
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    ab.install(tmp_path)
    try:
        check = importlib.import_module(pkg + ".rubric.assertions.google_ads").google_ads_conversion_sent
        assert not check([SimpleNamespace(conversion_value="bad")], 3)
        assert check([SimpleNamespace(conversion_value=[]), SimpleNamespace(conversion_value="3")], 3)
        assert importlib.import_module(pkg + ".tools").ALL_TOOLS.count("slack_find_user_by_id") == 1
        assert [p.read_bytes() for p in (path, tools)] == before
    finally:
        for key in list(sys.modules):
            if key == pkg or key.startswith(pkg + "."):
                del sys.modules[key]


def test_automation_drive_is_opt_in():
    changes = patches(P.adapters / "automationbench/hpc4.patch")
    # Exercise the native setup hunk up to the point where it records the task contract.
    _, _, setup = changes["automationbench/runner.py"][-1]
    source = ("def menu(self, info):\n        state = {}\n        if isinstance(info, str):\n"
              "            info = json.loads(info)\n" + "".join(setup) + "        return info['zapier_tools']\n")
    scope = {"json": json}
    exec(source, scope)
    menu = scope["menu"]
    limited = SimpleNamespace(toolset="limited_zapier")
    drive = SimpleNamespace(toolset="limited_zapier_drive")
    lookup, find = "google_sheets_get_spreadsheet_by_id", "google_drive_find_multiple_files"
    task = {"zapier_tools": [lookup]}
    assert menu(drive, task) == [lookup, find]
    assert menu(limited, task) == [lookup]
    assert menu(drive, json.dumps({"zapier_tools": [lookup, find]})) == [lookup, find]
    assert menu(drive, {"zapier_tools": ["gmail_find_email"]}) == ["gmail_find_email"]


@pytest.mark.parametrize("benchmark", [{}, {"nonefix": False}, {"nonefix": True}])
def test_automation_nonefix(benchmark, tmp_path, monkeypatch):
    import httpx
    from adapters.automationbench import cli

    log = tmp_path / "timing.jsonl"
    monkeypatch.setenv("BENCH_JOB", json.dumps({"benchmark": benchmark}))
    monkeypatch.setenv("BENCH_SOURCE", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["cli", str(log)])
    monkeypatch.setattr(cli, "install", lambda root: None)
    args = {"a": "None", "b": None, "nested": {"c": "None"}, "list": ["None"], "text": "None here"}
    raw = [json.dumps(args), '{"x":"None","y":"None"}', '{"nested":{"z":"None"}}', '["None"]', 'bad None']
    calls = [{"function": {"arguments": value}} for value in raw]
    calls.append({"function": "invalid"})
    body = {"choices": [{"message": {"content": "None", "tool_calls": calls}}]}
    data = json.dumps(body).encode()
    original = httpx.Response(200, content=gzip.compress(data), headers={"Content-Encoding": "gzip", "X-Id": "ok"})
    request = httpx.Request("POST", "http://127.0.0.1/v1/chat/completions")

    async def send(client, req):
        return original

    async def native():
        async with httpx.AsyncClient(trust_env=False) as client:
            assert await client.send(httpx.Request("POST", "http://127.0.0.1/tokenize")) is original
            return await client.send(request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    monkeypatch.setitem(sys.modules, "automationbench.scripts.eval", SimpleNamespace(main=native))
    result = asyncio.run(cli.main())
    token_row, row = map(json.loads, log.read_text().splitlines())
    assert "none_fixed" not in token_row and original.content == data
    if not benchmark.get("nonefix"):
        assert result is original and "none_fixed" not in row
        return
    assert row["none_fixed"] == 3 and result.request is request
    assert result.headers["X-Id"] == "ok" and "content-encoding" not in result.headers
    assert int(result.headers["content-length"]) == len(result.content)
    message = result.json()["choices"][0]["message"]
    assert message["tool_calls"][-1] == calls[-1]
    values = [call["function"]["arguments"] for call in message["tool_calls"][:-1]]
    assert message["content"] == "None" and values[2:] == raw[2:]
    assert json.loads(values[0]) == dict(args, a=None)
    assert json.loads(values[1]) == {"x": None, "y": None}


def test_vita_hooks_execute(tmp_path, monkeypatch):
    patch = P.adapters / "vitabench/hpc4.patch"
    hunks = patches(patch)
    path = original(tmp_path, "vitabench", "src/vita/utils/display.py",
                    "def display(value):\n    if True:\n        def json_serializable(obj):\n            if obj is None:\n                return None\n",
                    "    return json_serializable(value)\n")
    rel = "src/vita/utils/llm_utils.py"
    init, generate = hunks[rel]
    prefix = ("class ToolMessage: pass\ndef format_messages(messages):\n    messages_formatted=[]\n"
              "    for message in messages:\n        if not isinstance(message, ToolMessage):\n"
              "            messages_formatted.append({}\n")
    src = "\n" * (init[0] - len(prefix.splitlines())) + prefix + "".join(init[1])
    src += "                 }\n            )\n    return messages_formatted\n"
    prefix = "def generate():\n    if True:\n        if True:\n            data = {\n"
    src += "\n" * (generate[0] - len(src.splitlines()) - len(prefix.splitlines())) + prefix
    src += "".join(generate[1]) + "                    return response\n                except RuntimeError:\n                    raise\n"
    file = tmp_path / rel
    file.write_text(src)
    monkeypatch.syspath_prepend(str(tmp_path / "src"))
    monkeypatch.setattr(sys, "meta_path", list(sys.meta_path))
    vita.install(tmp_path)
    try:
        disp = importlib.import_module("vita.utils.display")
        assert disp.display([{"AUTHORIZATION": "private"}]) == [{"AUTHORIZATION": "<redacted>"}]
        fmt = importlib.import_module("vita.utils.llm_utils").format_messages
        for key in ["reasoning", "reasoning_content"]:
            assert fmt([SimpleNamespace(raw_data={"message": {key: "text"}})]) == [{key: "text"}]
        assert file.read_text() == src and "<redacted>" not in path.read_text()
    finally:
        for key in list(sys.modules):
            if key == "vita" or key.startswith("vita."):
                del sys.modules[key]


@pytest.fixture
def bfcl_transport(monkeypatch, request):
    class Parent:
        def _parse_query_response_FC(self, response):
            return {}

        def _pre_query_processing_FC(self, data, test_entry):
            return data

    class Completion(dict):
        @classmethod
        def model_validate(cls, data):
            return cls(data)

        def model_dump(self, mode):
            return dict(self)

    modules = {"bfcl_eval.model_handler.api_inference.qwen": {"QwenAPIHandler": Parent},
               "bfcl_eval.model_handler.api_inference.openai_completion": {"OpenAICompletionsHandler": Parent},
               "openai.types.chat": {"ChatCompletion": Completion},
               "httpx": {"Response": object}}
    for name, attrs in modules.items():
        mod = ModuleType(name)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)
    benchmark = config.benchmark(getattr(request, "param", "bfcl_v3"))
    monkeypatch.setenv("BENCH_JOB", json.dumps({"benchmark": benchmark, "chips": [0, 1]}))
    monkeypatch.delenv("BFCL_REPLAY", raising=False)
    monkeypatch.delenv("BFCL_DP_RANK", raising=False)
    monkeypatch.delenv("BFCL_TRACE_DIR", raising=False)
    name = "adapters.bfcl.qwen35_hpc4_handler"
    try:
        yield importlib.import_module(name)
    finally:
        sys.modules.pop(name, None)


@pytest.mark.parametrize(("benchmark", "use_dots"), [("bfcl_v3", False), ("bfcl_v4_memory", True)])
def test_bfcl_registration_and_native_fc(bfcl_transport, monkeypatch, benchmark, use_dots):
    mapping = {}
    supported = []
    monkeypatch.setitem(sys.modules, "bfcl_eval.constants.model_config",
                        SimpleNamespace(MODEL_CONFIG_MAPPING=mapping, ModelConfig=SimpleNamespace))
    monkeypatch.setitem(sys.modules, "bfcl_eval.constants.supported_models", SimpleNamespace(SUPPORTED_MODELS=supported))
    monkeypatch.setenv("BENCH_JOB", json.dumps(dict(benchmark=config.benchmark(benchmark), model={"model": "candidate"}, port=1)))
    monkeypatch.setattr(registry, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(registry, "vllm_key", lambda: "fixture")
    key = registry.install()
    cls = bfcl_transport.Qwen35HPC4Handler
    assert mapping[key].model_handler is cls and mapping[key].model_name == "candidate"
    assert mapping[key].underscore_to_dot is use_dots and key in supported
    msg = SimpleNamespace(content="answer", tool_calls=[], reasoning_content="thinking")
    result = cls._parse_query_response_FC(object(), SimpleNamespace(choices=[SimpleNamespace(message=msg)]))
    assert result["model_responses"] == "answer" and not result["tool_call_ids"]
    assert result["model_responses_message_for_chat_history"]["reasoning"] == "thinking"


@pytest.fixture
def bfcl_query(bfcl_transport):
    handler = bfcl_transport.Qwen35HPC4Handler()
    handler.model_name = "candidate"
    handler.temperature = bfcl_transport.PROTOCOL["temperature"]
    handler.client = Mock()
    handler.client.base_url.copy_with.return_value = "http://localhost/tokenize"
    handler.client.chat.completions.create.return_value = bfcl_transport.ChatCompletion(id="saved")
    data = {"message": [{"role": "user", "content": "hello"}],
            "tools": [{"type": "function", "function": {"name": "lookup"}}]}
    return handler, handler._pre_query_processing_FC(data, {"id": "multi_turn_base_0"})


@pytest.mark.parametrize("bfcl_transport", ["bfcl_v3", "bfcl_v4_memory"], indirect=True)
@pytest.mark.parametrize(("remaining", "with_tools"), [(11, True), (100000, False), (0, True), (-1, False)])
def test_bfcl_prompt_budget(bfcl_query, bfcl_transport, tmp_path, monkeypatch, remaining, with_tools):
    assert bfcl_transport.job()["benchmark"]["clamp_max_tokens_via_tokenize"] is True
    handler, data = bfcl_query
    if not with_tools:
        data["tools"] = []
    monkeypatch.setenv("BFCL_TRACE_DIR", str(tmp_path))
    protocol = bfcl_transport.PROTOCOL
    handler.client.post.return_value.json.return_value = {"count": protocol["total_context"] - remaining}
    create = handler.client.chat.completions.create
    trace = tmp_path / (data["entry_id"] + ".jsonl")
    if remaining <= 0:
        with pytest.raises(ValueError, match="^The fully rendered BFCL prompt fills the model context$"):
            handler._query_FC(data)
        create.assert_not_called()
        assert not trace.exists()
    else:
        handler._query_FC(data)
        create.assert_called_once()
        request = create.call_args.kwargs
        assert request["max_tokens"] == min(protocol["completion_tokens"], remaining)
        assert json.loads(trace.read_text())["request"] == request
    body = dict(model="candidate", messages=data["message"], chat_template_kwargs={"enable_thinking": True})
    if with_tools:
        body["tools"] = data["tools"]
    handler.client.base_url.copy_with.assert_called_once_with(path="/tokenize")
    handler.client.post.assert_called_once_with("http://localhost/tokenize", body=body, cast_to=sys.modules["httpx"].Response)


@pytest.mark.parametrize("bfcl_transport", ["bfcl_v3", "bfcl_v4_memory"], indirect=True)
def test_bfcl_offline_replay(bfcl_query, bfcl_transport, tmp_path, monkeypatch):
    handler, data = bfcl_query
    monkeypatch.setenv("BFCL_TRACE_DIR", str(tmp_path))
    handler.client.post.return_value.json.return_value = {"count": bfcl_transport.PROTOCOL["total_context"] - 5}
    expected = handler._query_FC(data)
    trace = tmp_path / (data["entry_id"] + ".jsonl")
    monkeypatch.setenv("BFCL_REPLAY", str(trace))
    monkeypatch.setenv("BFCL_TRACE_DIR", str(tmp_path / "replayed"))
    handler.client.reset_mock()
    replay = handler._pre_query_processing_FC(data, {"id": data["entry_id"]})
    assert handler._query_FC(replay) == expected
    record = json.loads(trace.read_text())
    assert record["request"]["max_tokens"] == 5
    assert json.loads((tmp_path / "replayed" / trace.name).read_text()) == record
    for changes in ({"max_tokens": 0}, {"max_tokens": bfcl_transport.PROTOCOL["completion_tokens"] + 1},
                    {"max_tokens": True}, {"messages": []}):
        replay["replay"] = [dict(record, request=dict(record["request"], **changes))]
        replay["query_index"] = 0
        with pytest.raises(ValueError, match="Saved BFCL request prefix differs"):
            handler._query_FC(replay)
    handler.client.post.assert_not_called()
    handler.client.chat.completions.create.assert_not_called()


@pytest.mark.parametrize("engine", ["vllm", "sglang"])
def test_bfcl_rank_override(bfcl_query, bfcl_transport, monkeypatch, engine):
    handler, data = bfcl_query
    j = dict(bfcl_transport.job(), chips=[0, 1, 2, 3], tp=2, engine=engine)
    monkeypatch.setenv("BENCH_JOB", json.dumps(j))
    entry = {"id": "multi_turn_base_3"}
    assert handler._pre_query_processing_FC(data, entry).get("dp_rank") == (1 if engine == "vllm" else None)
    monkeypatch.setenv("BFCL_DP_RANK", "3")
    if engine == "vllm":
        with pytest.raises(ValueError, match="BFCL_DP_RANK"):
            handler._pre_query_processing_FC(data, entry)
        monkeypatch.setenv("BFCL_DP_RANK", "0")
    data = handler._pre_query_processing_FC(data, entry)
    handler.client.post.return_value.json.return_value = {"count": 10}
    handler._query_FC(data)
    kwargs = handler.client.chat.completions.create.call_args.kwargs
    if engine == "sglang":
        assert "dp_rank" not in data and "extra_headers" not in kwargs
    else:
        assert kwargs["extra_headers"] == {"X-data-parallel-rank": "0"}


@pytest.mark.parametrize("engine", ["vllm", "sglang"])
def test_bfcl_v3_task_isolation_and_resume(bfcl_transport, tmp_path, monkeypatch, engine):
    catalog = {c: [{"id": f"{c}_{idx}"} for idx in range(200)] for c in v3_parallel.CATEGORIES}
    ids = [entry["id"] for entries in catalog.values() for entry in entries]
    root = tmp_path / "run"
    j = dict(benchmark=config.benchmark("bfcl_v3"), model={"model": "candidate"},
             chips=[0, 1, 2, 3], dp=2, tp=2, engine=engine, smoke=False, concurrency=2, run_dir=str(root))
    monkeypatch.setenv("BFCL_DP_RANK", "3")
    monkeypatch.setenv("BENCH_JOB", json.dumps(j))
    monkeypatch.setattr(v3_parallel, "P", SimpleNamespace(runtime=tmp_path))
    monkeypatch.setattr(v3_parallel, "install", lambda: "candidate-HPC4-FC")
    v3_parallel.write_json(tmp_path / "bfcl/v3-task-ids.json", ids)
    monkeypatch.setitem(sys.modules, "bfcl_eval.utils", SimpleNamespace(load_dataset_entry=catalog.__getitem__))

    terminal = ["multi_turn_long_context_118", "multi_turn_long_context_121"]
    transient = [ids[0], terminal[1]]
    message = bfcl_transport.CONTEXT_FULL_MESSAGE
    errors = {transient[0]: {"result": "Error during inference: timeout"},
              transient[1]: {"result": [], "traceback": "Connection refused"},
              terminal[0]: {"result": "Error during inference", "traceback": f"ValueError: {message}"}}
    pending = set(errors) | {ids[-1]}
    for ident in set(ids) - pending:
        v3_parallel.write_json(root / "tasks" / ident / "row.json", {"id": ident, "result": ["ok"]})

    def write_native(row, result_dir, update_mode):
        assert update_mode is False
        result_dir.mkdir()
        (result_dir / "native_result.json").write_text(json.dumps(row) + "\n")

    native = SimpleNamespace(build_handler=lambda *args: SimpleNamespace(write=write_native),
                             multi_threaded_inference=lambda handler, entry, *args:
                             dict(entry, **errors.get(entry["id"], {"result": ["ok"]})))
    monkeypatch.setitem(sys.modules, "bfcl_eval._llm_response_generation", native)
    generated = []
    evaluated = {}

    def run(cmd, **kwargs):
        if cmd[2] == "adapters.bfcl.v3_parallel":
            ident, attempt = cmd[-2:]
            if engine == "sglang":
                assert "BFCL_DP_RANK" not in kwargs["env"]
            else:
                assert kwargs["env"]["BFCL_DP_RANK"] == str(ids.index(ident) % 2)
            generated.append(ident)
            try:
                status = v3_parallel.native_entry(ident, Path(attempt))
            except RuntimeError:
                status = 1
            return subprocess.CompletedProcess(cmd, status)

        assert cmd[2:4] == ["adapters.bfcl.registry", "evaluate"] and "--partial-eval" not in cmd
        for category in catalog:
            result, = (root / "result").rglob(f"BFCL_v4_{category}_result.json")
            rows = [json.loads(line) for line in result.read_text().splitlines()]
            evaluated[category] = rows
            correct = sum(row["result"] == ["ok"] for row in rows)
            (root / "score").mkdir(exist_ok=True)
            (root / "score" / f"BFCL_v4_{category}_score.json").write_text(
                json.dumps({"accuracy": correct / len(rows), "total_count": len(rows)}))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(v3_parallel, "subprocess", SimpleNamespace(run=run, STDOUT=subprocess.STDOUT))
    with pytest.raises(RuntimeError, match="Failed BFCL tasks") as failure:
        v3_parallel.main()
    assert sorted(generated) == sorted(pending)
    assert not evaluated and not (root / "summary.json").exists()
    for ident in transient:
        assert ident in str(failure.value)
        task = root / "tasks" / ident
        assert not (task / "row.json").exists()
        attempt_row, = task.glob("*/result/native_result.json")
        assert json.loads(attempt_row.read_text()) == dict(id=ident, **errors.pop(ident))
    for ident in (terminal[0], ids[-1]):
        checkpoint = root / "tasks" / ident / "row.json"
        assert json.loads(checkpoint.read_text()) == dict(id=ident, **errors.get(ident, {"result": ["ok"]}))

    generated.clear()
    errors[terminal[1]] = {"result": f"Error during inference: {message}"}
    v3_parallel.main()
    assert sorted(generated) == sorted(transient)
    summary = json.loads((root / "summary.json").read_text())
    assert summary["expected_total"] == 800 and summary["context_exhausted_ids"] == sorted(terminal)
    for category, rows in evaluated.items():
        assert [row["id"] for row in rows] == [row["id"] for row in catalog[category]]
        assert summary["categories"][category]["total_count"] == 200
    assert summary["categories"]["multi_turn_long_context"]["accuracy"] == 198 / 200


@pytest.mark.parametrize("adapter", ["claw_eval", "mcp_atlas"])
def test_full_overlay_applies_only_to_export(adapter, git_repo, tmp_path):
    patch = P.adapters / adapter / "hpc4.patch"
    changes = patches(patch)
    originals = {}
    for relative, hunks in changes.items():
        if hunks[0][0] == -1:
            continue
        lines = []
        for start, before, _ in hunks:
            lines.extend("# fixture\n" for _ in range(start - len(lines)))
            lines.extend(before)
        originals[relative] = "".join(lines)
    repo = git_repo(originals)
    head = git(repo, "rev-parse", "HEAD")
    dest = tmp_path / "overlay"
    materialize(repo, dest, patch)
    for rel, source in originals.items():
        assert (dest / rel).read_text() == transform(source, changes[rel], rel)
        assert (repo / rel).read_text() == source
    assert verify_repo(repo, head) == head
    if adapter == "claw_eval":
        assert 'os.environ["SLURM_JOB_ID"]' in (dest / "src/claw_eval/runner/sandbox_runner.py").read_text()
        assert (dest / "src/claw_eval/context_failure.py").read_bytes() == (patch.parent / "context_failure.py").read_bytes()
    else:
        assert "reasoning:" in (dest / "services/agent-harness/src/mcp-agent/schema.ts").read_text()
