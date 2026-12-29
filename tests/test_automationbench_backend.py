"""Adapter tests; real upstream tests opt in with the isolated runtime paths."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.eval.automationbench import backend, protocol, worker


def test_adapter_import_does_not_import_upstream_or_training_runtime():
    script = "import sys; import src.eval.automationbench.backend; assert not any(n in sys.modules for n in ('automationbench', 'verifiers', 'datasets', 'torch'))"
    subprocess.run([sys.executable, "-c", script], check=True)


@pytest.mark.parametrize("version,revision,count,directory", [
    ("1.5", "e1d85becb7390225abee492e154712c9a2566098", 30, "AutomationBench-1.5"),
    ("1.0", "4a8e1061254004d9dac807054eed33fad7d1ff14", 600, "AutomationBench"),
])
def test_version_pins_and_checkout_rejection(tmp_path, monkeypatch, version, revision, count, directory):
    monkeypatch.delenv("AB_VERSION", raising=False)
    monkeypatch.delenv("AUTOMATIONBENCH_ROOT", raising=False)
    args = SimpleNamespace(eval_automationbench_version=version)
    assert backend._configuration(SimpleNamespace())["version"] == "1.5"
    config = backend._configuration(args)
    assert config["version"] == version and Path(config["root"]).name == directory
    release = protocol.release_for(args)
    assert (release.revision, release.expected_public_tasks) == (revision, count)
    world = tmp_path / "automationbench/schema/world.py"
    world.parent.mkdir(parents=True)
    world.touch()
    monkeypatch.setattr(subprocess, "check_output", lambda cmd, **kwargs: revision if "rev-parse" in cmd else "")
    worker._verify_checkout(tmp_path, release)
    other = protocol.RELEASES["1.0" if version == "1.5" else "1.5"]
    with pytest.raises(RuntimeError, match="revision mismatch"):
        worker._verify_checkout(tmp_path, other)


@pytest.mark.parametrize("version", ["1.0", "1.5"])
@pytest.mark.parametrize("mode", ["limited_zapier", "limited_zapier_drive"])
def test_task_contract_and_isolated_worlds(monkeypatch, version, mode):
    monkeypatch.delenv("AB_VERSION", raising=False)
    events = []

    def google_sheets_get_spreadsheet_by_id():
        pass

    def google_drive_find_multiple_files():
        pass

    sheets, drive = google_sheets_get_spreadsheet_by_id.__name__, google_drive_find_multiple_files.__name__
    tools = [sheets, drive] if mode.endswith("_drive") else [sheets]
    info = {"task_name": "lookup", "zapier_tools": [sheets], "assertions": [{"test": 1}]}

    def contract(**kwargs):
        assert kwargs["info"]["zapier_tools"] == tools
        return hashlib.sha256(json.dumps(kwargs, sort_keys=True).encode()).hexdigest()

    def protect(world, assertions):
        assert assertions == info["assertions"]
        events.append("protected")

    def services(initial, assertions, allowed):
        assert allowed == tools
        events.append("services")
        return ["google_sheets"]

    runtime = dict(
        version=version, ALL_TOOLS=[google_sheets_get_spreadsheet_by_id, google_drive_find_multiple_files],
        get_domain_dataset=lambda d: [dict(example_id=17, prompt=[], info=info)],
        task_contract_sha256=contract, filter_signature=lambda f, skipped: f,
        convert_func_to_tool_def=lambda f: SimpleNamespace(name=f.__name__, description="", parameters={}),
        WorldState=lambda **kw: SimpleNamespace(meta=SimpleNamespace()), strip_none_values=lambda x: x,
        initialize_protected_rows=protect, compute_allowed_services=services,
    )
    server = worker.Server(runtime)
    config = backend._configuration(SimpleNamespace(eval_domains=["hr"], eval_tool_mode=mode,
                                                    eval_automationbench_version=version))
    with pytest.raises(ValueError, match="version"):
        server.load({**config, "version": "other"})
    row, = server.load(config)["rows"]
    task = row["metadata"]["automationbench"]
    assert row["metadata"]["eval_id"] == f"{protocol.RELEASES[version].revision}:hr:lookup"
    assert info["zapier_tools"] == [sheets]
    for original in ([], [sheets, drive]):
        assert protocol.task_info({"zapier_tools": original}, mode)["zapier_tools"] == original
    with pytest.raises(RuntimeError, match="contract"):
        server.create({**task, "task_contract_sha256": "changed"})
    with pytest.raises(RuntimeError, match="protocol"):
        server.create({**task, "protocol": {}})
    for _ in range(5):
        session = server.create(task)
        assert [schema["function"]["name"] for schema in session["tool_schemas"]] == tools
    assert len({id(s["world"]) for s in server.sessions.values()}) == 5
    assert events == (["protected", "services"] if version == "1.5" else ["services"]) * 5


@pytest.mark.parametrize("available", [True, False])
def test_15_api_schema_only_rewrites_fetch_when_supported(monkeypatch, available):
    monkeypatch.delenv("AB_VERSION", raising=False)

    def api_fetch():
        pass

    def api_search():
        pass

    raw = {"properties": {"body": {}}}
    updated = {"properties": {"body": {"anyOf": [{"type": "object"}, {"type": "array"}]}}}
    runtime = dict(
        version="1.5", API_TOOLS=[api_fetch, api_search],
        get_domain_dataset=lambda d: [dict(example_id=1, prompt=[], info={"task_name": "fetch"})],
        task_contract_sha256=lambda **kw: "hash", filter_signature=lambda f, skipped: f,
        convert_func_to_tool_def=lambda f: SimpleNamespace(name=f.__name__, description="", parameters=raw),
    )
    if available:
        runtime["fetch_tool_parameters"] = lambda params: updated if params == raw else pytest.fail()
    server = worker.Server(runtime)
    server.load(backend._configuration(SimpleNamespace(eval_domains=["hr"], eval_tool_mode="api")))
    schemas = {s["function"]["name"]: s["function"]["parameters"] for s in server.schemas}
    assert schemas == {"api_fetch": updated if available else raw, "api_search": raw}


def test_google_ads_guard_ignores_bad_rows_not_the_entire_assertion():
    handlers = {}

    def matcher(world, assertion):
        return any("value" not in assertion or float(c.conversion_value) == assertion["value"]
                   for c in world.google_ads.conversions)

    registry = SimpleNamespace(register=lambda key: lambda fn: handlers.setdefault(key, fn))
    module = SimpleNamespace(AssertionRegistry=registry, google_ads_conversion_sent=matcher)
    protocol.install_conversion_guard(module)
    guarded = handlers["google_ads_conversion_sent"]
    assert module.google_ads_conversion_sent is guarded
    rows = [SimpleNamespace(conversion_value=v) for v in ("bad", [1], "4.5")]
    world = SimpleNamespace(google_ads=SimpleNamespace(conversions=rows))
    assert guarded(world, {"value": 4.5})
    assert not guarded(world, {"value": 0})
    assert len(world.google_ads.conversions) == 3
    rows.pop()
    assert guarded(world, {})
    assert not guarded(world, {"value": 4.5})


def test_real_15_catalog_when_available():
    if os.environ.get("AB_VERSION") != "1.5" or not os.environ.get("TOOLAGENT_EVAL_PYTHON"):
        pytest.skip("Set AB_VERSION=1.5 and the isolated runtime paths for real catalog tests")
    args = SimpleNamespace(eval_automationbench_version="1.5")
    try:
        rows = backend.build_eval_rows(args)
        assert len(rows) == 30
        for _, _, metadata in rows:
            manager = backend.create_eval_manager(args, metadata)
            terminal = manager.close_all()
            assert backend.grade_sample(args, _sample(metadata, terminal))["graded"] == 1
    finally:
        backend.close_workers()


@pytest.mark.parametrize("values", [
    {"eval_ratio": 0}, {"eval_ratio": 1.1}, {"eval_samples": 0},
    {"eval_domains": ["unknown"]}, {"eval_tool_mode": "unknown"}, {"eval_tool_mode": ""},
    {"eval_worker_timeout": 0}, {"eval_worker_timeout": float("nan")},
    {"eval_worker_timeout": float("inf")}, {"eval_automationbench_version": "2.0"},
])
def test_invalid_selection_fails_before_starting_a_worker(values, monkeypatch):
    monkeypatch.delenv("AB_VERSION", raising=False)
    with pytest.raises(ValueError):
        backend._configuration(SimpleNamespace(**values))


def test_worker_timeout_stops_process_and_never_retries(monkeypatch):
    original = subprocess.Popen
    processes = []

    def sleeping_worker(command, **kwargs):
        process = original([sys.executable, "-c", "import time; time.sleep(20)"], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(backend.subprocess, "Popen", sleeping_worker)
    config = backend._configuration(SimpleNamespace(eval_worker_timeout=0.05))
    with pytest.raises(backend.WorkerError, match="RPC timeout"):
        backend._Worker(config)
    assert len(processes) == 1
    assert processes[0].poll() is not None


def test_rpc_deadline_also_covers_a_blocked_large_state_write(monkeypatch):
    original = subprocess.Popen
    processes = []
    script = '''import json,sys,time
request=json.loads(sys.stdin.readline())
print(json.dumps({"id":request["id"],"ok":True,"result":{"rows":[]}}),flush=True)
time.sleep(20)
'''

    def stalled_after_load(command, **kwargs):
        process = original([sys.executable, "-c", script], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(backend.subprocess, "Popen", stalled_after_load)
    worker = backend._Worker(backend._configuration(SimpleNamespace(eval_worker_timeout=0.2)))
    with pytest.raises(backend.WorkerError, match="RPC timeout"):
        worker.request("grade", final_state={"large": "x" * (4 * 1024 * 1024)})
    assert len(processes) == 1
    assert processes[0].poll() is not None
    with pytest.raises(backend.WorkerError, match="unavailable"):
        worker.request("close", session="stale")


def test_invalid_unicode_from_the_model_is_cleaned_without_closing_the_worker(monkeypatch):
    original = subprocess.Popen
    script = '''import json,sys
for line in sys.stdin:
    request=json.loads(line)
    print(json.dumps({"id":request["id"],"ok":True,"result":request}),flush=True)
'''
    monkeypatch.setattr(backend.subprocess, "Popen", lambda command, **kwargs: original([sys.executable, "-c", script], **kwargs))
    worker = backend._Worker(backend._configuration(SimpleNamespace(eval_worker_timeout=5)))
    try:
        # A split surrogate pair is rejoined, a lone one replaced, and the shared worker stays open.
        split, lone = chr(0xD83D) + chr(0xDE00), chr(0xD83D)
        echoed = worker.request("call", calls=[{"name": "send", "arguments": f'{{"text": "hi {split} and {lone}"}}'}])
        assert echoed["calls"][0]["arguments"] == '{"text": "hi ' + chr(0x1F600) + ' and ' + chr(0xFFFD) + '"}'
        assert worker.request("close", session="s")["command"] == "close"
    finally:
        worker.close()


def test_worker_cleans_surrogate_escapes_before_tools_see_them():
    from src.eval.automationbench import worker as runtime
    server = runtime.Server.__new__(runtime.Server)
    server.protocol = {**runtime.PROTOCOL, "tool_mode": "api"}
    server.sessions = {"s": {"world": None, "executed_calls": 0, "allowed_tools": {"echo"}}}
    server.tools = {"echo": lambda text: text}
    calls = [{"name": "echo", "arguments": '{"text": "a\\ud83d\\ude00b\\ud83d"}'}]
    assert server.call("s", calls, ["echo"]) == ["a" + chr(0x1F600) + "b" + chr(0xFFFD)]


def test_raising_assertion_scores_zero_without_failing_the_worker():
    """Upstream verifiers' Rubric scores a raising reward function 0.0; the task stays graded."""
    from src.eval.automationbench import worker as runtime

    def partial_credit(state):
        raise AttributeError("'NoneType' object has no attribute 'email'")

    world = SimpleNamespace(model_dump=lambda mode: {"contacts": []})
    server = runtime.Server.__new__(runtime.Server)
    server.protocol = {**runtime.PROTOCOL, "tool_mode": "api"}
    server.runtime = {"partial_credit": partial_credit,
                      "task_completed_correctly": lambda state: float(state.get("partial_credit", 0.0) == 1.0)}
    task = {"task_key": "sales:1", "task_contract_sha256": "a" * 64}
    server.sessions = {"s": {"world": world, "task": task, "initial": {}, "info": {"assertions": []}, "executed_calls": 1}}
    grade = server.close("s")["native_grade"]
    assert (grade["score"], grade["partial_credit"], grade["graded"]) == (0.0, 0.0, 1)
    assert grade["rubric_errors"] == ["partial_credit: AttributeError: 'NoneType' object has no attribute 'email'"]


@pytest.fixture(scope="module")
def real_args():
    root = os.environ.get("AUTOMATIONBENCH_ROOT")
    python = os.environ.get("TOOLAGENT_EVAL_PYTHON")
    if not root or not python or not Path(root).is_dir() or not Path(python).is_file():
        pytest.skip("Set AUTOMATIONBENCH_ROOT and TOOLAGENT_EVAL_PYTHON for real upstream adapter tests")
    if os.environ.get("AB_VERSION", "1.0") != "1.0":
        pytest.skip("These integration fixtures use the AutomationBench 1.0 catalog")
    args = SimpleNamespace(
        eval_automationbench_version="1.0",
        eval_automationbench_root=root, eval_python=python,
        eval_domains=[*backend.PUBLIC_DOMAINS, "simple"],
        eval_ratio=1.0, eval_seed=42, eval_tool_mode="api",
    )
    yield args
    backend.close_workers()


def _simple_row(args):
    return next(row for row in backend.build_eval_rows(args)
                if row[2]["eval_domain"] == "simple" and row[2]["automationbench"]["example_id"] == 3001)


def _sample(metadata, state):
    return SimpleNamespace(metadata={**copy.deepcopy(metadata), "rollout_state": state})


def test_official_dataset_catalog_and_contracts(real_args):
    rows = backend.build_eval_rows(real_args)
    assert len(rows) == 800
    assert sum(row[2]["eval_scored"] for row in rows) == 600
    counts = {domain: sum(row[2]["eval_domain"] == domain for row in rows) for domain in real_args.eval_domains}
    assert counts == {**dict.fromkeys(backend.PUBLIC_DOMAINS, 100), "simple": 200}
    assert len({row[2]["eval_id"] for row in rows}) == 800
    for prompt, label, metadata in rows:
        assert prompt[0]["role"] == "system"
        assert metadata["automationbench"]["protocol"]["revision"] == protocol.RELEASES["1.0"].revision
        assert len(label["task_contract_sha256"]) == 64
        assert "initial_state" not in metadata and "assertions" not in metadata
    rows[0][2]["automationbench"]["domain"] = "mutated"
    assert backend.build_eval_rows(real_args)[0][2]["automationbench"]["domain"] != "mutated"


def test_real_write_is_graded_from_executed_world_and_sessions_are_isolated(real_args):
    _, _, metadata = _simple_row(real_args)
    changed = backend.create_eval_manager(real_args, metadata)
    untouched = backend.create_eval_manager(real_args, metadata)
    assert changed.tools == {"api_search", "api_fetch", "base64_encode"}
    assert all("world" not in schema["function"]["parameters"]["properties"] for schema in changed.tool_schemas)
    observations = changed.call_tools([
        SimpleNamespace(name="api_fetch", arguments=json.dumps({
            "method": "PATCH", "url": "https://example.salesforce.com/services/data/v61.0/sobjects/Contact/003001",
            "body": json.dumps({"Phone": "+1-555-0101"}),
        })),
    ], changed.tools, "ignored_external_session")
    assert "error" not in json.loads(observations[0])
    changed_state, untouched_state = changed.close_all(), untouched.close_all()
    assert changed_state["executed_calls"] == 1
    assert untouched_state["executed_calls"] == 0
    assert changed.close_all() == changed_state
    solved = backend.grade_sample(real_args, _sample(metadata, changed_state))
    unsolved = backend.grade_sample(real_args, _sample(metadata, untouched_state))
    assert (solved["score"], solved["partial_credit"], solved["graded"]) == (1.0, 1.0, 1)
    assert (unsolved["score"], unsolved["partial_credit"], unsolved["graded"]) == (0.0, 0.0, 1)
    # Attempted calls in a transcript must not be replayed by the grader.
    unsolved_sample = _sample(metadata, untouched_state)
    unsolved_sample.metadata["trajectory"] = [{"role": "assistant", "tools": [{"name": "api_fetch", "arguments": "not executed"}]}]
    assert backend.grade_sample(real_args, unsolved_sample)["score"] == 0


def test_native_grade_survives_upstream_in_place_list_mutation(real_args):
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    results = manager.call_tools([
        SimpleNamespace(name="api_fetch", arguments=json.dumps({
            "method": "PATCH", "url": "https://example.salesforce.com/services/data/v61.0/sobjects/Contact/003001",
            "body": json.dumps({"Phone": "+1-555-0101"}),
        })),
        SimpleNamespace(name="api_fetch", arguments=json.dumps({
            "method": "POST", "url": "https://gmail.googleapis.com/gmail/v1/users/me/messages/msg_3001/modify",
            "body": json.dumps({"addLabelIds": [123]}),
        })),
    ], manager.tools, "native-list-mutation")
    assert all("error" not in json.loads(result) for result in results)
    terminal = manager.close_all()
    # The upstream API accepts this list mutation; do not repair or revalidate
    # its world after the fact. The official task checks the Salesforce phone.
    assert 123 in terminal["world"]["gmail"]["messages"][0]["label_ids"]
    assert terminal["native_grade"]["score"] == 1
    assert terminal["protocol"]["grade_path"] == "native_world_before_serialization"
    result = backend.grade_sample(real_args, _sample(metadata, terminal))
    assert (result["score"], result["partial_credit"], result["graded"]) == (1.0, 1.0, 1)


@pytest.mark.parametrize("changed", ["world", "native_grade"])
def test_terminal_digest_covers_both_world_and_native_grade(real_args, changed):
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    terminal = manager.close_all()
    if changed == "world":
        terminal["world"]["salesforce"]["contacts"][0]["phone"] = "changed after closing"
    else:
        terminal["native_grade"]["score"] = 1
    with pytest.raises(backend.WorkerError, match="digest does not match"):
        backend.grade_sample(real_args, _sample(metadata, terminal))


def test_terminal_grade_must_be_internally_consistent(real_args):
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    terminal = manager.close_all()
    terminal["native_grade"]["score"] = 1
    envelope = {key: value for key, value in terminal.items() if key != "terminal_sha256"}
    terminal["terminal_sha256"] = hashlib.sha256(json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    with pytest.raises(backend.WorkerError, match="invalid native grade"):
        backend.grade_sample(real_args, _sample(metadata, terminal))


def test_service_access_is_scoped(real_args):
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    results = manager.call_tools([
        SimpleNamespace(name="api_fetch", arguments=json.dumps({"method": "GET", "url": "https://api.xero.com/api.xro/2.0/Contacts"})),
    ], manager.tools, "any")
    assert "error" in json.loads(results[0])
    assert "credentials" in results[0].lower()
    state = manager.close_all()
    assert state["world"]["meta"]["allowed_services"] == ["gmail", "salesforce"]


def test_error_observations_match_pinned_upstream_environment(real_args):
    calls = [
        {"name": "unknown", "arguments": "{"},
        {"name": "unknown", "arguments": "{}"},
        {"name": "api_fetch", "arguments": "[]"},
        {"name": "api_fetch", "arguments": "{}"},
        {"name": "base64_encode", "arguments": '{"text": 7}'},
        {"name": "base64_encode", "arguments": '{"text": "hello"}'},
    ]
    # Run the real StatefulToolEnv path under the benchmark's interpreter rather
    # than copying its error formatter into a test-side approximation.
    worker_path = Path(backend.__file__).with_name("worker.py")
    script = f'''
import asyncio, json, runpy
from pathlib import Path
module = runpy.run_path({str(worker_path)!r}, run_name="automationbench_worker_test")
runtime = module["_prepare"](Path({real_args.eval_automationbench_root!r}), "1.0")
from automationbench.runner import AutomationBenchEnv
from automationbench.rubric import create_rubric
from verifiers.types import AssistantMessage, ToolCall
env = AutomationBenchEnv(
    dataset=runtime["get_domain_dataset"]("simple"),
    rubric=create_rubric(), toolset="api",
)
calls = {calls!r}
message = AssistantMessage(tool_calls=[ToolCall(id=str(index), **call) for index, call in enumerate(calls)])
results = asyncio.run(env.env_response([message], {{"world": runtime["WorldState"]()}}))
print(json.dumps([result.content for result in results]))
'''
    native = subprocess.run(
        [real_args.eval_python, "-I", "-c", script], capture_output=True,
        text=True, timeout=120, check=True,
    )
    expected = json.loads(native.stdout)
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    try:
        observed = manager.call_tools([SimpleNamespace(**call) for call in calls], manager.tools, "upstream-errors")
        assert observed == expected
        assert observed[0].startswith("Expecting property name")  # Parse before unknown-tool lookup.
        assert observed[1] == "'unknown'"
        assert observed[2] == "Expected tool arguments to be a dict, got list: []"
        assert observed[-1] == "aGVsbG8="
    finally:
        manager.close_all()


def test_api_discovery_preserves_full_docs_and_regenerates_only_ignored_cache(real_args):
    root = Path(real_args.eval_automationbench_root)
    relative_cache = "automationbench/tools/api/schemas/index.txt"
    # The first search builds a local index. Never remove a tracked source file.
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", relative_cache], capture_output=True, text=True, check=True)
    assert not tracked.stdout.strip()
    subprocess.run(["git", "-C", str(root), "check-ignore", "-q", relative_cache], check=True)
    cache = root / relative_cache
    cache.unlink(missing_ok=True)
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    try:
        observation = manager.call_tools([
            SimpleNamespace(name="api_search", arguments=json.dumps({"query": "gmail messages list", "top_k": 5})),
        ], manager.tools, "discovery-test")[0]
        assert len(observation) > 1024
        result = json.loads(observation)
        assert result["count"] == len(result["results"]) == 5
        for endpoint in result["results"]:
            assert endpoint["url"].startswith("https://")
            assert endpoint["method"] and endpoint["description"]
            assert "parameters" in endpoint and "response" in endpoint
        assert cache.is_file()
        status = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"], capture_output=True, text=True, check=True)
        assert status.stdout.strip() == ""
    finally:
        manager.close_all()


def test_contract_or_terminal_state_mismatch_cannot_be_graded(real_args):
    _, _, metadata = _simple_row(real_args)
    manager = backend.create_eval_manager(real_args, metadata)
    state = manager.close_all()
    state["task_contract_sha256"] = "0" * 64
    with pytest.raises(backend.WorkerError, match="another task/protocol"):
        backend.grade_sample(real_args, _sample(metadata, state))


def test_worker_strips_credentials_simulates_chatgpt_and_blocks_network(real_args):
    worker_path = Path(backend.__file__).with_name("worker.py")
    script = f'''
import json, os, runpy, socket
from pathlib import Path
module = runpy.run_path({str(worker_path)!r}, run_name="automationbench_worker_test")
runtime = module["_prepare"](Path({real_args.eval_automationbench_root!r}), "1.0")
assert "OPENAI_API_KEY" not in os.environ
assert "ANTHROPIC_API_KEY" not in os.environ
from automationbench.tools.zapier.chatgpt.completions import _call_openai
text, usage = _call_openai("offline test")
assert text.startswith("[Simulated response to:")
try:
    socket.socket(socket.AF_INET, socket.SOCK_STREAM)
except module["OfflineViolation"]:
    pass
else:
    raise AssertionError("network socket was allowed")
print(json.dumps({{"offline": True, "simulated": True}}))
'''
    env = {**os.environ, "OPENAI_API_KEY": "test-only-do-not-use", "ANTHROPIC_API_KEY": "test-only-do-not-use"}
    result = subprocess.run([real_args.eval_python, "-I", "-c", script], env=env, capture_output=True, text=True, timeout=120, check=True)
    assert json.loads(result.stdout) == {"offline": True, "simulated": True}


MODES = ("api", "zapier", "limited_zapier")
SIMPLE_TOOLS = {
    "gmail_find_email", "gmail_get_email_by_id", "salesforce_find_records", "salesforce_contact_update",
}


def _mode_args(real_args, mode):
    return SimpleNamespace(**{**vars(real_args), "eval_tool_mode": mode})


def _official_schemas(real_args, mode, domain="simple", example_id=3001):
    """Compare against the real upstream environment after its per-task setup."""
    worker_path = Path(backend.__file__).with_name("worker.py")
    script = f'''
import asyncio, copy, json, runpy
from pathlib import Path
module = runpy.run_path({str(worker_path)!r}, run_name="automationbench_mode_oracle")
runtime = module["_prepare"](Path({real_args.eval_automationbench_root!r}), {real_args.eval_automationbench_version!r})
from automationbench.runner import AutomationBenchEnv
from automationbench.rubric import create_rubric
dataset = runtime["get_domain_dataset"]({domain!r})
row = next(row for row in dataset if row["example_id"] == {example_id!r})
env = AutomationBenchEnv(dataset=dataset, rubric=create_rubric(), toolset={mode!r})
state = asyncio.run(env.setup_state(copy.deepcopy(row)))
print(json.dumps([{{"type": "function", "function": {{
    "name": tool.name, "description": tool.description, "parameters": tool.parameters,
}}}} for tool in state["tool_defs"]]))
'''
    result = subprocess.run(
        [real_args.eval_python, "-I", "-c", script], capture_output=True, text=True, timeout=120, check=True,
    )
    return json.loads(result.stdout)


def test_15_api_fetch_matches_official_environment():
    root = os.environ.get("AUTOMATIONBENCH_ROOT")
    python = os.environ.get("TOOLAGENT_EVAL_PYTHON")
    if os.environ.get("AB_VERSION") != "1.5" or not root or not python:
        pytest.skip("Set AB_VERSION=1.5 and the isolated runtime paths for real schema tests")
    args = SimpleNamespace(eval_automationbench_version="1.5", eval_automationbench_root=root,
                           eval_python=python, eval_tool_mode="api", eval_domains=["sales"])
    try:
        _, _, metadata = backend.build_eval_rows(args)[0]
        expected = _official_schemas(args, "api", "sales", metadata["automationbench"]["example_id"])
        manager = backend.create_eval_manager(args, metadata)
        try:
            assert "api_fetch" in manager.tools
            assert manager.tool_schemas == expected
        finally:
            manager.close_all()
    finally:
        backend.close_workers()


@pytest.mark.parametrize("mode", MODES)
def test_complete_mode_schemas_match_official_environment(real_args, mode):
    expected = _official_schemas(real_args, mode)
    args = _mode_args(real_args, mode)
    _, _, metadata = _simple_row(args)
    manager = backend.create_eval_manager(args, metadata)
    try:
        assert manager.tool_schemas == expected
        assert manager._worker.description["protocol"] == metadata["automationbench"]["protocol"]
        assert metadata["automationbench"]["protocol"]["tool_mode"] == mode
        if mode == "limited_zapier":
            assert manager.tools == SIMPLE_TOOLS
    finally:
        manager.close_all()


def _mode_update(mode):
    arguments = {"id": "003001", "phone": "+1-555-0101"}
    if mode == "api":
        return SimpleNamespace(name="api_fetch", arguments=json.dumps({
            "method": "PATCH",
            "url": "https://example.salesforce.com/services/data/v61.0/sobjects/Contact/003001",
            "body": json.dumps({"Phone": "+1-555-0101"}),
        }))
    if mode == "zapier":
        return SimpleNamespace(name="execute_tool", arguments=json.dumps({
            "tool_name": "salesforce_contact_update", "arguments": json.dumps(arguments),
        }))
    return SimpleNamespace(name="salesforce_contact_update", arguments=json.dumps({**arguments, "title": {}}))


@pytest.mark.parametrize("mode", MODES)
def test_all_modes_execute_native_update_and_grade_isolated_worlds(real_args, mode):
    args = _mode_args(real_args, mode)
    _, _, metadata = _simple_row(args)
    changed = backend.create_eval_manager(args, metadata)
    untouched = backend.create_eval_manager(args, metadata)
    try:
        if mode == "zapier":
            observation = changed.call_tools([
                SimpleNamespace(name="search_tools", arguments=json.dumps({"query": "salesforce_contact_update"})),
            ], changed.tools, "search-first")[0]
            found = next(tool for tool in json.loads(observation) if tool["name"] == "salesforce_contact_update")
            assert "phone" in found["parameters"]["properties"]
        observation = changed.call_tools([_mode_update(mode)], changed.tools, "update")[0]
        assert "error" not in json.loads(observation)
    finally:
        terminal, baseline = changed.close_all(), untouched.close_all()
    assert terminal["world"]["salesforce"]["contacts"][0]["phone"] == "+1-555-0101"
    assert baseline["world"]["salesforce"]["contacts"][0]["phone"] != "+1-555-0101"
    solved = backend.grade_sample(args, _sample(metadata, terminal))
    unsolved = backend.grade_sample(args, _sample(metadata, baseline))
    assert (solved["score"], solved["partial_credit"], solved["graded"]) == (1, 1, 1)
    assert (unsolved["score"], unsolved["partial_credit"], unsolved["graded"]) == (0, 0, 1)


def test_limited_session_rejects_tools_outside_task_even_with_wider_rpc_allowlist(real_args):
    args = _mode_args(real_args, "limited_zapier")
    _, _, metadata = _simple_row(args)
    manager = backend.create_eval_manager(args, metadata)
    forbidden = {
        "name": "salesforce_delete_record",
        "arguments": json.dumps({"object": "Contact", "recordId": "003001"}),
    }
    try:
        assert manager._worker.request(
            "call", session=manager._session, calls=[forbidden],
            allowed_tools=[*manager.tools, forbidden["name"]],
        ) == ["'salesforce_delete_record'"]
        assert manager._worker.request(
            "call", session=manager._session, calls=[vars(_mode_update("limited_zapier"))], allowed_tools=[],
        ) == ["'salesforce_contact_update'"]
    finally:
        terminal = manager.close_all()
    assert terminal["executed_calls"] == 0
    assert [contact["id"] for contact in terminal["world"]["salesforce"]["contacts"]] == ["003001"]
    assert backend.grade_sample(args, _sample(metadata, terminal))["score"] == 0


def test_terminal_state_cannot_cross_tool_modes(real_args):
    api_args = _mode_args(real_args, "api")
    _, _, metadata = _simple_row(api_args)
    terminal = backend.create_eval_manager(api_args, metadata).close_all()
    with pytest.raises(backend.WorkerError, match="protocol"):
        backend.grade_sample(_mode_args(real_args, "limited_zapier"), _sample(metadata, terminal))


@pytest.mark.parametrize("mode", MODES)
def test_full_catalog_worlds_tools_and_native_grades(real_args, mode):
    """Cover every public and diagnostic task, including hr:5007's omitted tool."""
    args = _mode_args(real_args, mode)
    rows = backend.build_eval_rows(args)
    assert len(rows) == 800
    for _, _, metadata in rows:
        manager = backend.create_eval_manager(args, metadata)
        terminal = manager.close_all()
        assert backend.grade_sample(args, _sample(metadata, terminal))["graded"] == 1, metadata["eval_id"]
        if metadata["eval_domain"] == "hr" and metadata["automationbench"]["example_id"] == 5007:
            assert terminal["protocol"]["tool_registry_patch"] == "register_upstream_slack_find_user_by_id_v1"
            if mode == "limited_zapier":
                assert "slack_find_user_by_id" in manager.tools


@pytest.mark.parametrize("mode", ("zapier", "limited_zapier"))
def test_registered_slack_lookup_uses_original_upstream_function(real_args, mode):
    args = _mode_args(real_args, mode)
    metadata = next(row[2] for row in backend.build_eval_rows(args)
                    if row[2]["eval_domain"] == "hr" and row[2]["automationbench"]["example_id"] == 5007)
    manager = backend.create_eval_manager(args, metadata)
    arguments = {"id": "U_LISA"}
    call = {"name": "slack_find_user_by_id", "arguments": json.dumps(arguments)}
    if mode == "zapier":
        found = json.loads(manager.call_tools([{
            "name": "search_tools", "arguments": json.dumps({"query": "slack_find_user_by_id"}),
        }], manager.tools, "search")[0])
        assert any(tool["name"] == "slack_find_user_by_id" for tool in found)
        call = {"name": "execute_tool", "arguments": json.dumps({
            "tool_name": call["name"], "arguments": call["arguments"],
        })}
    try:
        result = json.loads(manager.call_tools([call], manager.tools, "lookup")[0])
        assert result["success"] is True
        assert result["user"]["id"] == "U_LISA"
        assert result["user"]["name"] == "lisa.wang"
    finally:
        manager.close_all()
