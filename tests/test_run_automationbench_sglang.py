"""Offline contract tests; no GPU, model, credentials or benchmark install required."""
import asyncio
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import threading
from types import ModuleType
from unittest.mock import Mock

import httpx
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts/eval"
spec = importlib.util.spec_from_file_location("ab_suite", SCRIPTS / "run_automationbench_sglang.py")
ab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ab)


def cli(root):
    return ["--run-dir", str(root), "--model", "qwen", "--model-path", "/models/qwen"]


def test_prepare_manifest(tmp_path, monkeypatch):
    root = tmp_path / "official"
    run = tmp_path / "results"
    monkeypatch.setenv("AUTOMATIONBENCH_ROOT", str(root))
    monkeypatch.delenv("TOOLAGENT_EVAL_PYTHON", raising=False)
    monkeypatch.setenv("AB_MODEL_API_KEY", "secret-protocol-test")
    domains = ab.DOMAINS.split(",")
    catalog = {d: [f"{d}.{i}" for i in range(100)] for d in domains}
    dirty = False

    def output(cmd, **kwargs):
        if "rev-parse" in cmd:
            return ab.PIN
        if "status" in cmd:
            return "?? changed" if dirty else ""
        assert cmd[0] == str(root / ".venv/bin/python")
        assert cmd[-6:] == domains
        return json.dumps(catalog)

    monkeypatch.setattr(subprocess, "check_output", output)
    args = cli(run) + ["--prepare-only"]
    assert ab.main(args) == 0
    m = ab.read(run / "manifest.json")
    p = m["protocol"]
    assert p["domains"] == domains and len(m["tasks"]) == 600
    assert p["verifiers"] == "0.2.1" and p["revision"] == ab.PIN
    assert p["toolset"] == "limited_zapier" and p["max_steps"] == 50 and p["max_tasks"] == 0
    assert (p["context_limit"], p["concurrency"], p["task_timeout"]) == (262144, 8, 1800)
    assert p["extra_body"] == dict(max_tokens=65536, temperature=1, top_p=.95, top_k=20,
                                   min_p=0, presence_penalty=1.5, repetition_penalty=1,
                                   chat_template_kwargs={"enable_thinking": True})
    assert "secret-protocol-test" not in json.dumps(m)
    assert not ab.sampling(ab.arguments(cli(run) + ["--no-enable-thinking"]))["chat_template_kwargs"]["enable_thinking"]
    with pytest.raises(ValueError, match="different manifest"):
        ab.main(args + ["--max-steps", "49"])
    with pytest.raises(ValueError, match="different manifest"):
        ab.main(args + ["--qwen-argument-parser", "schema-v1"])
    dirty = True
    with pytest.raises(ValueError, match="clean AutomationBench"):
        ab.main(args)


def test_interleave():
    catalog = {"sales": ["x", "y", "z"], "hr": ["a"], "support": ["b", "c"]}
    for _ in range(2):
        assert [t["name"] for t in ab.select_tasks(catalog, 5)] == ["x", "a", "b", "y", "c"]


@pytest.mark.parametrize("server_limit,expected_cap", [(-1, 468), (900, 344), (None, None)])
def test_http_hook(tmp_path, server_limit, expected_cap):
    msgs = [{"role": "user", "content": "hello"}]
    caps = []
    base = "http://host:8111/proxy/v1"
    def transport(req):
        body = json.loads(req.content)
        if body == {"unrelated": True}:
            return httpx.Response(204)
        if str(req.url) == "http://host:8111/proxy/tokenize":
            assert "max_tokens" not in body and body["messages"]
            return (httpx.Response(200, json={"count": 300, "max_model_len": server_limit})
                    if server_limit is not None else httpx.Response(404))
        assert req.headers["authorization"] == "Bearer test"
        assert int(req.headers["content-length"]) == len(req.content)
        caps.append(body["max_tokens"])
        msg = {"reasoning_content": "think", "tool_calls": [{"id": str(len(caps)), "function":
               {"name": "lookup", "arguments": '{"x": 1}'}}]}
        return httpx.Response(200, json={"id": str(len(caps)), "choices": [{"message": msg, "finish_reason": "tool_calls"}],
                                         "usage": {"prompt_tokens": 80, "completion_tokens": 20}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            with ab.http_hook(tmp_path, 1024, base, decode_audit=server_limit == 900):
                for other in ("http://host:8112/proxy/v1", "http://host:8111/v1", "http://other:8111/proxy/v1"):
                    assert (await client.post(other + "/chat/completions", json={"unrelated": True})).status_code == 204
                for i in range(2):
                    response = await client.post(base + "/chat/completions",
                        headers={"Authorization": "Bearer test"},
                        json={"messages": msgs, "model": "qwen", "max_tokens": 1024})
                    msgs.extend([{"role": "assistant", **response.json()["choices"][0]["message"]},
                                 {"role": "tool", "content": "found"}])
    asyncio.run(run())
    first, second = map(json.loads, (tmp_path / "model-http.jsonl").read_text().splitlines())
    assert first["request_history_reasoning_msgs"] == 0 and second["request_history_reasoning_msgs"] == 1
    assert not first["seen_identical_tool_calls"] and second["seen_identical_tool_calls"]
    assert second["status_code"] == 200 and second["elapsed_seconds"] >= 0
    assert (second["prompt_tokens"], second["completion_tokens"], second["tool_calls"]) == (80, 20, 1)
    assert second["has_reasoning_content"] and second["reasoning_chars"] == 5
    if server_limit == 900:
        assert first["decode_sha256"] == ab.hashlib.sha256(b"1").hexdigest()
    else:
        assert "decode_sha256" not in first
    assert all(0 < cap < 1024 - 256 for cap in caps)
    if expected_cap is not None:
        assert caps == [expected_cap, expected_cap]


def official(p, task, score):
    passed = score == 1
    return {"meta": {"domains": [task["domain"]], "model": p["model"], "toolset": p["toolset"],
                     "max_steps": p["max_steps"], "total_tasks": 1},
            "summary": {"passed_count": int(passed), "failed_count": int(not passed), "avg_score": score,
                        "pass_rate": int(passed), "aborted_tasks": [], "total_tool_calls": 3},
            "tasks": [{"name": task["name"], "score": score, "passed": passed, "num_tool_calls": 3,
                       "assertion_results": [{"passed": True}, {"passed": passed}],
                       "end_state": {"meta": {}}, "steps": 50, "num_model_calls": 1}]}


def test_receipts_and_resume(tmp_path, monkeypatch):
    a = ab.arguments(cli(tmp_path))
    p = ab.protocol(a)
    tasks = ab.select_tasks({"hr": ["x", "y", "z", "w"]}, 0)
    receipt = {"tasks": tasks, "protocol": p}
    ab.write(tmp_path / "manifest.json", receipt)
    for i, task in enumerate(tasks):
        path = tmp_path / "tasks" / f"{i:04d}" / "attempt-000001"
        path.mkdir(parents=True)
        ab.write(path / "exit.json", {"exit_code": 124 if i == 2 else 0})
        if i == 2:
            ab.write(path / "timeout.json", {"exit_code": 124})
        elif i == 3:
            ab.write(path / "official.json", official(p, tasks[0], 1))
        else:
            data = official(p, task, 1 if i == 0 else .5)
            ab.write(path / "official.json", data)
            for key in ("score", "passed", "end_state", "assertion_results", "num_tool_calls"):
                corrupt = copy.deepcopy(data)
                corrupt["tasks"][0][key] = None
                with pytest.raises((TypeError, ValueError)):
                    ab.validate(corrupt, task, p)
            event = dict(finish_reason="length", status_code=200, request_history_reasoning_msgs=i,
                         has_reasoning_content=not i, seen_identical_tool_calls=bool(i))
            (path / "model-http.jsonl").write_text(json.dumps(event) + "\n")
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kw: pytest.fail("unexpected worker"))
    ab.execute(tmp_path, a, receipt, 1)  # Valid partial credit is a completed attempt.
    assert ab.main(cli(tmp_path) + ["--verify-only"]) == 1
    agg = ab.read(tmp_path / "aggregate.json")
    assert agg["protocol"] == p and agg["status"] == "incomplete"
    assert (agg["expected_tasks"], agg["completed_tasks"], agg["passed_tasks"]) == (4, 2, 1)
    assert agg["full_benchmark_pass_rate"] is None and agg["partial_credit_mean"] == .75
    assert agg["selection_pass_rate"] is None
    assert agg["by_domain"]["hr"] == dict(expected=4, completed=2, passed=1, pass_rate=None)
    expected = dict(length_stops=2, step_limit_stops=2, total_model_calls=2, total_executed_tools=6,
                    timeout_tasks=1, error_tasks=1, tasks_with_identical_tool_loop=1,
                    tasks_with_empty_reasoning=1, total_history_reasoning_turns_sent=1)
    assert {k: agg[k] for k in expected} == expected
    receipt["tasks"] = tasks[:2]
    subset = ab.aggregate(tmp_path, receipt)
    assert subset["selection_pass_rate"] == .5 and subset["full_benchmark_pass_rate"] is None


def test_full_benchmark_rate(tmp_path, monkeypatch):
    p = ab.protocol(ab.arguments(cli(tmp_path)))
    tasks = ab.select_tasks({d: list(map(str, range(100))) for d in p["domains"]}, 0)
    monkeypatch.setattr(ab, "attempts", lambda *_: [tmp_path])
    monkeypatch.setattr(ab, "verified", lambda path, task, p: official(p, task, int(task["name"]) % 2)["tasks"][0])
    result = ab.aggregate(tmp_path, {"tasks": tasks, "protocol": p})
    assert result["selection_pass_rate"] == result["full_benchmark_pass_rate"] == .5


def test_zero_calls_retried_after_gap(tmp_path, monkeypatch):
    a = ab.arguments(cli(tmp_path))
    p, task = ab.protocol(a), {"domain": "hr", "name": "x"}
    data = official(p, task, 1)
    data["tasks"][0]["num_model_calls"] = 0
    for index in (1, 3):
        path = tmp_path / "tasks/0000" / f"attempt-{index:06d}"
        path.mkdir(parents=True)
        ab.write(path / "exit.json", {"exit_code": 0})
        ab.write(path / "official.json", data)
    assert ab.verified(path, task, p) is None
    spawn = Mock(return_value=Mock(wait=Mock(return_value=1)))
    monkeypatch.setattr(subprocess, "Popen", spawn)
    ab.execute(tmp_path, a, {"tasks": [task], "protocol": p}, 0)
    assert spawn.call_args.kwargs["cwd"] == path.with_name("attempt-000004")


@pytest.mark.parametrize("events,ok", [
    ([], False), ([{"status_code": 500}], False),
    ([{"path": "/tokenize", "status_code": 200}], False),
    ([{"status_code": 200}, {"status_code": 503}], False),
    ([{"status_code": 200, "error": "ValueError"}], False),
    ([{"status_code": 503}, {"status_code": 200}], True),
])
def test_http_receipt(tmp_path, events, ok):
    p, task = ab.protocol(ab.arguments(cli(tmp_path))), {"domain": "hr", "name": "x"}
    ab.write(tmp_path / "exit.json", {"exit_code": 0})
    ab.write(tmp_path / "official.json", official(p, task, 1))
    (tmp_path / "model-http.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    assert bool(ab.verified(tmp_path, task, p)) is ok


def test_timeout(tmp_path, monkeypatch):
    a = ab.arguments(cli(tmp_path) + ["--task-timeout", "1"])
    proc = Mock(pid=923)
    proc.wait.side_effect = [subprocess.TimeoutExpired("worker", 1), -15]
    spawn = Mock(return_value=proc)
    signals = []
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    monkeypatch.setattr(ab.time, "sleep", lambda _: None)
    ab.execute(tmp_path, a, {"tasks": [{"domain": "hr", "name": "x"}], "protocol": ab.protocol(a)}, 0)
    assert spawn.call_args.kwargs["start_new_session"]
    assert signals == [(923, ab.signal.SIGTERM), (923, ab.signal.SIGKILL)]
    assert proc.wait.call_count == 2
    path, = ab.attempts(tmp_path, 0)
    assert ab.read(path / "exit.json") == {"exit_code": 124}
    assert ab.read(path / "timeout.json")["seconds"] == 1


@pytest.mark.parametrize("sig", [ab.signal.SIGTERM, ab.signal.SIGINT])
def test_coordinator_signal(tmp_path, monkeypatch, sig):
    args = cli(tmp_path) + ["--concurrency", "1"]
    tasks = ab.select_tasks({"hr": ["running", "queued"]}, 0)
    monkeypatch.setattr(ab, "manifest", lambda a: {"protocol": ab.protocol(a), "tasks": tasks})
    killed = threading.Event()
    signals = []
    def wait(timeout):
        os.kill(os.getpid(), sig)
        assert killed.wait(5)
        return -9
    def killpg(pid, sent):
        signals.append((pid, sent))
        if sent == ab.signal.SIGKILL:
            killed.set()
    spawn = Mock(return_value=Mock(pid=923, wait=wait))
    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(os, "killpg", killpg)
    monkeypatch.setattr(ab.time, "sleep", lambda _: None)
    previous = ab.signal.getsignal(sig)
    assert ab.main(args) == 128 + sig
    spawn.assert_called_once()
    assert signals == [(923, ab.signal.SIGTERM), (923, ab.signal.SIGKILL)]
    assert ab.signal.getsignal(sig) == previous


def test_official_worker_contract(tmp_path, monkeypatch):
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    a = ab.arguments(cli(tmp_path) + ["--run-single-task", "0", "--attempt", str(attempt),
                                     "--api-key", "local-test"])
    receipt = {"tasks": [{"domain": "hr", "name": "hr.lookup"}], "protocol": ab.protocol(a)}
    registry = ModuleType("automationbench.tools")
    users = ModuleType("automationbench.tools.zapier.slack.users")
    def slack_find_user_by_id():
        pass
    users.slack_find_user_by_id = slack_find_user_by_id
    registry.ALL_TOOLS = []
    monkeypatch.setitem(sys.modules, registry.__name__, registry)
    monkeypatch.setitem(sys.modules, users.__name__, users)
    monkeypatch.setattr(ab.importlib.metadata, "version", lambda name: "0.2.1")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setattr(sys, "argv", ["worker"])
    monkeypatch.chdir(tmp_path)
    for key in ("OPENAI_API_KEY", "AB_MODEL_API_KEY", "AUTOMATIONBENCH_STRICT_ASSERTIONS",
                "NO_PROXY", "no_proxy"):
        monkeypatch.setenv(key, "old")
    def official_main(module, run_name):
        assert module == "automationbench.scripts.eval" and run_name == "__main__"
        assert Path.cwd() == attempt and registry.ALL_TOOLS == [slack_find_user_by_id]
        assert os.environ["OPENAI_API_KEY"] == "" and os.environ["AB_MODEL_API_KEY"] == "local-test"
        assert os.environ["AUTOMATIONBENCH_STRICT_ASSERTIONS"] == "1"
        assert "127.0.0.1,localhost" in os.environ["NO_PROXY"]
        args = sys.argv[1:]
        assert "--no-ensure-complete" in args
        args.remove("--no-ensure-complete")
        opts = dict(zip(args[::2], args[1::2], strict=True))
        assert json.loads(opts.pop("--extra-body")) == ab.sampling(a)
        assert opts == {"--model": "qwen", "--base-url": a.base_url, "--api": "chat_completions",
                        "--api-key-var": "AB_MODEL_API_KEY", "--domains": "hr", "--tasks": "hr.lookup",
                        "--toolset": "limited_zapier", "--num-examples": "1", "--max-steps": "50",
                        "--max-concurrent": "1", "--export-json": str(attempt / "official.json")}
    monkeypatch.setattr(ab.runpy, "run_module", official_main)
    ab.worker(a, receipt)
    ab.worker(a, receipt)  # Registration is idempotent.


def test_probe(tmp_path, monkeypatch):
    seen = []
    def reply(req, **kwargs):
        if req.full_url.endswith("/models"):
            return io.BytesIO(b'{"data":[{"id":"qwen"}]}')
        body = json.loads(req.data)
        seen.append(body)
        msg = {"role": "assistant", "reasoning_content": "parsed", "content": "42"}
        if len(seen) == 2:
            msg["tool_calls"] = [{"id": "a", "function": {"name": "lookup", "arguments": "{}"}}]
        if len(seen) == 3:
            assert body["messages"][1]["reasoning_content"] == "parsed"
            assert body["messages"][2]["tool_call_id"] == "a"
        return io.BytesIO(json.dumps({"choices": [{"message": msg}]}).encode())
    monkeypatch.setattr(ab.urllib.request, "urlopen", reply)
    assert ab.main(cli(tmp_path) + ["--probe-server"]) == 0
    assert len(seen) == 3


def test_history_protocol_is_opt_in_and_checks_server_tokens(tmp_path):
    for args in ([], ["--qwen-argument-parser", "schema-v1"]):
        assert "qwen_history" not in ab.protocol(ab.arguments(cli(tmp_path) + args))
    protocol = ab.protocol(ab.arguments(cli(tmp_path) + ["--qwen-argument-parser", "schema-v2"]))
    assert protocol["qwen_history"] == "json-literals-v1"
    literals = {"previous": "null", "on": "true", "off": "false", "id": "0001", "literal": "None"}

    def request(path, body):
        assert body["model"] == "qwen"
        if path == "/tokenize":
            encoded = body["messages"][1]["tool_calls"][0]["function"]["arguments"]
            assert json.loads(encoded)["previous"] is None
            return {"tokens": [42]}
        assert path == "/detokenize" and body["tokens"] == [42] and not body["skip_special_tokens"]
        return {"text": "".join(f"<parameter={k}>\n{v}\n</parameter>" for k, v in literals.items())}

    ab.probe_qwen_history(request, "qwen")
    for k, wrong in {"previous": "None", "on": "True", "id": "1", "literal": "null"}.items():
        prior, literals[k] = literals[k], wrong
        with pytest.raises(ValueError, match="history literals"):
            ab.probe_qwen_history(request, "qwen")
        literals[k] = prior


def test_dry_run(tmp_path):
    env = dict(os.environ, MODEL_PATH="/path with spaces/4B", RUN_DIR=str(tmp_path / "run"),
               TP_SIZE="1", DP_SIZE="4", PORT="31123", MAX_TASKS="3", DRY_RUN="1",
               SLIME_ACTIVATE_SCRIPT="/nonexistent/activate")
    out = subprocess.check_output([SCRIPTS / "run_automationbench_hpc3.sh"], env=env, text=True)
    server, probe, evaluation = map(shlex.split, out.splitlines())
    assert server[:2] == ["python", str(SCRIPTS / "launch_qwen_sglang.py")]
    assert evaluation[evaluation.index("--qwen-argument-parser") + 1] == "schema-v1"
    for flag, value in {"--model-path": env["MODEL_PATH"], "--served-model-name": "4B", "--dp-size": "4",
                        "--tool-call-parser": "qwen3_coder", "--reasoning-parser": "qwen3"}.items():
        assert server[server.index(flag) + 1] == value
    assert probe == evaluation + ["--probe-server"]
    assert evaluation[evaluation.index("--base-url") + 1] == "http://127.0.0.1:31123/v1"
    assert evaluation[evaluation.index("--max-tasks") + 1] == "3"
    assert not (tmp_path / "run").exists()
    del env["PORT"]
    env["SLURM_JOB_ID"] = "12345"
    out = subprocess.check_output([SCRIPTS / "run_automationbench_hpc3.sh"], env=env, text=True)
    assert "--port 30445 " in out and "127.0.0.1:30445/v1" in out
    env["QWEN_ARGUMENT_PARSER"] = "legacy"
    out = subprocess.check_output([SCRIPTS / "run_automationbench_hpc3.sh"], env=env, text=True)
    assert out.startswith("python -m sglang.launch_server ")
    assert "--qwen-argument-parser" not in out
