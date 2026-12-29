import asyncio
import errno
import importlib
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from adapters.automationbench.repeats import expand, metrics
from lib import config
from lib.import_patch import patches, transform
from lib.paths import P
from lib.runner import claw_settings
from orchestrator.collect_scores import collect
from serving import gpu_service, verify_service

spec = importlib.util.spec_from_file_location("patcher", P.eval / "scripts/build_verifiers_context_patch.py")
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)


def test_versioned_catalog_and_scores(tmp_path):
    assert config.manifest()["automationbench"]["commit"].startswith("4a8e106")
    assert config.manifest()["automationbench-1.5"]["commit"] == config.AB15_REVISION
    tasks = [dict(domain=str(d), name=f"{d}.{i}") for d in range(6) for i in range(5)]
    slots = expand(tasks, 5)
    assert [t["index"] for t in slots] == list(range(1, 151))
    assert [t["repeat"] for t in slots] == list(range(1, 6)) * 30
    rows = [dict(t, passed=t["repeat"] <= 2, score=1 if t["repeat"] <= 2 else 0.5) for t in slots]
    assert not metrics(slots, rows[:-1], 5)
    with pytest.raises(ValueError):
        metrics(slots, rows[:-1] + [rows[0]], 5)
    scores = metrics(slots, rows[::-1], 5)
    assert scores["partial_credit_mean"] == 0.7
    assert scores["avg_at_k"] == scores["pass_at_1"] == scores["pass_pow_1"] == 0.4
    assert scores["pass_at_2"] == 0.7 and scores["pass_pow_2"] == 0.1
    assert scores["pass_at_k"] == scores["pass_at_5"] == 1
    assert scores["pass_pow_k"] == scores["pass_pow_5"] == 0
    for key in ("automationbench", config.AB15):
        (tmp_path / key).mkdir()
        (tmp_path / key / "aggregate.json").write_text(json.dumps(dict(scores, full_benchmark_pass_rate=0.4)))
    result = collect(tmp_path)
    assert result["automationbench"]["metrics"] == {"full_benchmark_pass_rate": 0.4}
    assert result[config.AB15]["metrics"]["pass_at_2"] == 0.7
    (tmp_path / "automationbench/aggregate.json").write_text(json.dumps({"upstream_revision": config.AB15_REVISION}))
    with pytest.raises(ValueError, match="release"):
        collect(tmp_path)


def native_module(key, tmp_path, monkeypatch):
    from adapters.automationbench import hooks

    cfg = config.benchmark(key)
    model = dict(model="fixture", checkpoint="/checkpoint")
    invocation = dict(benchmark=cfg, chips=[0, 1], sampling=config.sampling(), model=model,
                      smoke=False, concurrency=cfg["concurrency"])
    monkeypatch.setenv("BENCH_JOB", json.dumps(invocation))
    monkeypatch.setenv("BENCH_SOURCE", str(tmp_path))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(hooks, "install", lambda *a: tmp_path)
    module = importlib.util.spec_from_file_location("native", P.adapters / "automationbench/run_full.py")
    native = importlib.util.module_from_spec(module)
    module.loader.exec_module(native)
    return native


@pytest.mark.parametrize("key,n,k", [("automationbench", 100, 1), (config.AB15, 5, 5)])
def test_native_aggregate(key, n, k, tmp_path, monkeypatch):
    import sysconfig

    native = native_module(key, tmp_path, monkeypatch)
    check = Mock()
    monkeypatch.setattr(native, "verify_repo", check)
    native.CONTEXT_PATCH = tmp_path
    for rel in (patcher.CLIENT, patcher.ENV):
        path = tmp_path / "modified" / rel
        path.parent.mkdir(parents=True)
        path.write_bytes(b"reviewed")
    monkeypatch.setattr(sysconfig, "get_paths", lambda: {"purelib": str(tmp_path / "modified")})
    monkeypatch.setattr(importlib.metadata, "version", lambda _: "0.2.1")

    def dataset(domain):
        return [{"info": json.dumps({"task_name": f"{domain}.{i}"})} for i in range(n)]

    monkeypatch.setitem(sys.modules, "automationbench.domains", SimpleNamespace(get_domain_dataset=dataset))
    manifest = native.catalog()
    rows = [dict(task, passed=True, score=1, native_result="official.json", last_stop_reason=None,
                 context_budget_stopped=False, model_calls=1, executed_tools=1) for task in manifest["tasks"]]
    assert len(rows) == 6 * n * k
    assert native.aggregate(manifest, rows[:-1])["full_benchmark_pass_rate"] is None
    full = native.aggregate(manifest, rows)
    assert full["status"] == "complete" and full["full_benchmark_pass_rate"] == 1
    if key == config.AB15:
        check.assert_called_once_with(P.bench / "automationbench-1.5", config.AB15_REVISION)
        assert full["unique_tasks"] == 30 and full["by_domain"]["sales"]["pass_pow_5"] == 1
        assert "source_registry_repair" not in full
    else:
        assert "avg_at_k" not in full and "repeat" not in rows[0]


@pytest.mark.parametrize("key", ["automationbench", config.AB15])
def test_portable_automationbench_constraints(key, tmp_path):
    from lib.paths import Paths, beneath
    import tempfile

    setup = (P.eval / "scripts/setup_portable_runtime.sh").read_text()
    install = setup[setup.index("def install("):setup.index("with lock(")]
    paths = Paths(tmp_path)
    b = config.benchmark(key)
    (paths.runtime / "envs" / b["environment"]).mkdir(parents=True)
    (paths.runtime / "envs" / b["environment"] / ".portable").touch()
    run = Mock()
    scope = dict(P=paths, scripts=P.eval / "scripts", config=config, Path=Path, os=os, run=run,
                 materialize=Mock(), tempfile=tempfile, beneath=beneath)
    exec(install, scope)
    scope["install"](b)
    cmd, = [call.args for call in run.call_args_list if "verifiers==0.2.1" in call.args]
    constraints = Path("scripts/eval/automationbench-constraints.txt")
    assert cmd[cmd.index("-c") + 1] == paths.root / constraints
    assert "openai-agents==0.19.3" in (P.root / constraints).read_text().splitlines()


def test_claw_overrides(monkeypatch, tmp_path):
    tasks = tmp_path / "custom"
    monkeypatch.setenv("CLAW_TASKS_FILE", str(tasks))
    monkeypatch.setenv("CLAW_TASK_COUNT", "2")
    monkeypatch.setenv("CLAW_SANDBOX_RUNTIME", "docker")
    monkeypatch.setenv("CLAW_REASONING_FIELD", "reasoning_content")
    b = config.benchmark("claw_eval")
    claw_settings(b)
    assert b["task_count"] == 2 and b["assets"] == ["claw/fixtures/tasks"]
    assert b["tasks_file"] == str(tasks) and b["reasoning_field"] == "reasoning_content"
    monkeypatch.setenv("CLAW_SANDBOX_RUNTIME", "unknown")
    with pytest.raises(ValueError):
        claw_settings(config.benchmark("claw_eval"))


def test_patch_receipts_and_stop(tmp_path, monkeypatch):
    installed, output = tmp_path / "site", tmp_path / "modified"
    fixtures = {
        patcher.CLIENT: """class Client:
    async def get_native_response(self):
        return await post_chat_completion_with_routed_experts_sidecar()
""",
        patcher.ENV: """class Env:
    @vf.stop
    async def prompt_too_long(self, state):
        return False
    async def rollout(self):
        if True:
                        state["is_truncated"] = True
""",
    }
    for rel, data in fixtures.items():
        path = installed / rel
        path.parent.mkdir(parents=True)
        path.write_text(data)
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["patch", "--output", str(output)])
    monkeypatch.setattr(patcher.metadata, "version", lambda _: "0.2.1")
    monkeypatch.setattr(patcher.sysconfig, "get_path", lambda _: str(installed))
    patcher.main()
    patcher.main()
    for rel in fixtures:
        assert (installed / rel).read_bytes() == (output / rel).read_bytes()
        assert (installed / rel).read_text() != fixtures[rel]
    scope = {"vf": SimpleNamespace(stop=lambda f=None, **kw: f or (lambda g: g)), "State": dict}
    exec((installed / patcher.ENV).read_text(), scope)
    stop = scope["Env"]().context_budget_exhausted
    state = dict(prompt_too_long=True, is_truncated=True,
                 context_budget=dict(exhausted=True, applied_max_tokens=0, prompt_tokens=262144, context_limit=262144))
    assert asyncio.run(stop(state))
    state["context_budget"]["prompt_tokens"] -= 1
    assert not asyncio.run(stop(state))


def test_versioned_patch():
    changes = patches(P.adapters / "automationbench/hpc4_v1_5.patch")
    assert "automationbench/tools/__init__.py" not in changes
    # Also validate every hunk against the exact checkout where available.
    for root in (P.bench / "automationbench-1.5", Path("/tmp/AutomationBench-1.5")):
        if (root / "automationbench/runner.py").is_file():
            for name, hunks in changes.items():
                text = transform((root / name).read_text(), hunks, name)
                compile(text, name, "exec")
                if name.endswith("/runner.py"):
                    assert text.index("google_drive_find_multiple_files") < text.index("= task_contract_sha256(")
            break


def test_repeat_resume_queue(tmp_path, monkeypatch):
    from adapters.automationbench import worker
    slots = expand([dict(domain="hr", name="hr.test")], 5)
    (tmp_path / "manifest.json").write_text(json.dumps({"tasks": slots}))
    (tmp_path / "aggregate.json").write_text(json.dumps({"tasks": [slots[1]]}))
    monkeypatch.setenv("BENCH_JOB", json.dumps(dict(benchmark={"name": config.AB15}, run_dir=str(tmp_path),
                                                   engine="sglang", concurrency=2, port=30000)))
    calls = []
    monkeypatch.setattr(worker.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    worker.main()
    assert config.read(tmp_path / "manifest.json")["tasks"] == slots
    assert json.loads((tmp_path / "queue/tasks.json").read_text()) == [1, 3, 4, 5]
    assert len(calls) == 4 and all("--rank" not in cmd for cmd in calls)


@pytest.mark.parametrize("chips", ["0", "2,3", "0,1,2,3", "0,1,2,3,4,5,6,7"])
def test_gpu_cli(isolated, chips):
    root, env = isolated
    checkpoint = root / "hf"
    checkpoint.mkdir()
    for i in range(2):
        (checkpoint / f"model-{i}.safetensors").write_bytes(b"123")
    model = root / "model.json"
    subprocess.run([sys.executable, "-S", P.eval / "scripts/make_model_config.py", "--model", "test",
                    "--size", "4B", "--checkpoint", checkpoint, "--chips", chips, "--port", "31111",
                    "--output", model], env=env, check=True)
    m = config.model(model, gpu=True)
    assert m["shards"] == 2 and m["weight_bytes"] == 6
    flags = ["--model-config", model, "--dry-run", "--engine", "sglang", "--repeats", "3",
             "--nonefix", "--toolset", "limited_zapier_drive", "--concurrency", "4", "--smoke"]
    command = [sys.executable, "-S", P.eval / "orchestrator/run_suite_gpu.py", *flags]
    suite = json.loads(subprocess.check_output(command, env=env))
    lane, = suite["lanes"]
    assert [b["name"] for b in lane["benchmarks"]] == list(config.GPU_DEFAULTS)
    new, old, memory, banking, claw = lane["benchmarks"]
    assert new["repeats"] == 3 and "repeats" not in old and new["nonefix"] and old["nonefix"]
    assert "smoke" not in memory and banking["num_trials"] == 5
    assert claw["reasoning_field"] == "reasoning_content" and claw["task_count"] == 139
    runner = [sys.executable, "-S", P.runners / "run_automationbench_v1_5.py", *flags]
    job = json.loads(subprocess.check_output(runner, env=env))
    assert job["dp"] == len(chips.split(",")) and job["concurrency"] == 4
    assert job["benchmark"]["repeats"] == 3 and job["benchmark"]["toolset"] == "limited_zapier_drive"
    for args in (["--lane", "0:30100", "--lane", "0:30300"], ["--lane", "0,1,2:30100"], ["--repeats", "0"]):
        assert subprocess.run(command + args, env=env, capture_output=True).returncode
    assert not (root / "Eval/runtime").exists() and not (root / "Eval/runs").exists()


def test_sglang_opt_in(monkeypatch):
    model = dict(model="fixture", checkpoint="/checkpoint")
    entry = dict(id="fixture", max_model_len=262144)
    client = Mock()
    client.open.side_effect = lambda *a, **kw: BytesIO(json.dumps({"data": [entry]}).encode())
    monkeypatch.setattr(verify_service.urllib.request, "build_opener", lambda *_: client)
    monkeypatch.setattr(verify_service, "vllm_key", lambda: "fixture")
    for root in (None, "fixture"):
        if root:
            entry["root"] = root
        with pytest.raises(ValueError):
            verify_service.verify(model, 31234, 262144, 1, False)
        verify_service.verify(model, 31234, 262144, 1, False, True)
    for changed in (dict(root="/wrong"), dict(id="wrong"), dict(max_model_len=100)):
        entry.update(root="fixture", id="fixture", max_model_len=262144)
        entry.update(changed)
        with pytest.raises(ValueError):
            verify_service.verify(model, 31234, 262144, 1, False, True)


def test_portable_suite_context_reuse_and_resume(isolated, monkeypatch):
    from contextlib import contextmanager
    from lib.paths import Paths
    from lib.results import ARTIFACTS
    from orchestrator import run_suite_gpu as suite

    root, _ = isolated
    (root / "model.safetensors").write_bytes(b"weights")
    model = root / "model.json"
    model.write_text(json.dumps(dict(model="abc", variant="abc", size="4B", chips="0", port=31234,
                                     checkpoint=str(root), shards=1, weight_bytes=7)))
    monkeypatch.setattr(suite, "P", Paths(root))
    monkeypatch.setattr(suite.os, "umask", lambda _: None)
    monkeypatch.setattr(suite, "preflight", lambda _: {})
    monkeypatch.setenv("CLAW_SANDBOX_RUNTIME", "docker")
    events = []

    @contextmanager
    def service(a, lane, context):
        events.append(("start", context))
        try:
            yield
        finally:
            events.append(("stop", context))

    def execute(a, cmd, log):
        path = cmd[cmd.index("--run-dir") + 1]
        offset = suite.P.runtime / "locks/cuda/claw-offset-17000"
        if path.name == "claw_eval":
            with pytest.raises(BlockingIOError), suite.lock(offset, blocking=False):
                pytest.fail("Claw offset was not leased")
        else:
            with suite.lock(offset, blocking=False):
                pass
        assert ("--repeats" in cmd) == (path.name == config.AB15)
        assert ("--num-trials" in cmd) == (path.name == "tau3_banking")
        path.mkdir(exist_ok=True)
        artifact, fields = ARTIFACTS[path.name]
        (path / artifact).write_text(json.dumps({fields[0]: 0.5}))
        (path / "status.json").write_text('{"state":"completed"}')

    monkeypatch.setattr(suite, "service", service)
    monkeypatch.setattr(suite, "run_child", execute)
    args = ["gpu", "--model-config", str(model), "--num-trials", "2"]
    monkeypatch.setattr(sys, "argv", args)
    suite.main()
    assert events == [("start", 262144), ("stop", 262144), ("start", 122880), ("stop", 122880)]
    assert set(config.read(root / "Eval/runs/abc/scores.json")) == set(config.GPU_DEFAULTS)
    events.clear()
    monkeypatch.setattr(sys, "argv", args + ["--resume"])
    suite.main()
    assert not events
    monkeypatch.setattr(sys, "argv", args + ["--resume", "--repeats", "3"])
    with pytest.raises(ValueError, match="incompatible"):
        suite.main()


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_suite_interrupt_stops_runners_then_services_under_lease(isolated, sig):
    from lib.run_meta import lock

    root, env = isolated
    (root / "model.safetensors").write_bytes(b"weights")
    model = root / "model.json"
    model.write_text(json.dumps(dict(model="abc", variant="abc", size="4B", chips="0", port=31234,
                                     checkpoint=str(root), shards=1, weight_bytes=7)))
    (root / "serve_gpu.sh").write_text('touch "$2/instance.txt"\nwhile ! test -f "$2/stop"; do sleep 0.1; done\n')
    (root / "verify_service.py").write_text("")
    (root / "stop_gpu.sh").write_text(f"""set -eu
bash "{P.serving / 'stop_gpu.sh'}" "$@"
"{sys.executable}" - "$2" <<'PY'
import fcntl, sys
from pathlib import Path
instance = Path(sys.argv[1])
port = instance.name.split("-")[1]
assert Path(port + ".terminated").exists()
with Path("Eval/runtime/locks/cuda/port-" + port).open() as lease:
    try:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        Path(port + ".stopped").touch()
    else:
        raise AssertionError("Inference port already released")
PY
""")
    for key in ("claw_eval", "tau3_banking"):
        (root / f"run_{key}.py").write_text("""import signal, sys
from pathlib import Path
port = sys.argv[sys.argv.index("--port") + 1]
def stop(*_):
    Path(port + ".terminated").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
Path(port + ".started").touch()
signal.pause()
""")
    env["PYTHONPATH"] = str(P.eval)
    driver = """from types import SimpleNamespace
from orchestrator import run_suite_gpu as suite
root = suite.P.root
suite.P = SimpleNamespace(runners=root, serving=root, runtime=suite.P.runtime,
                          configs=suite.P.configs, runs=suite.P.runs)
suite.preflight = lambda b: {}
suite.main()
"""
    cmd = [sys.executable, "-c", driver, "--model-config", model, "--benchmarks", "claw_eval,tau3_banking",
           "--lane", "0:31234", "--lane", "1:31235"]
    with subprocess.Popen(cmd, cwd=root, env=env) as proc:
        try:
            for _ in range(200):
                if len(list(root.glob("*.started"))) == 2 or proc.poll() is not None:
                    break
                time.sleep(0.05)
            assert len(list(root.glob("*.started"))) == 2
        finally:
            proc.send_signal(sig)
            assert proc.wait(timeout=20) == 128 + sig
    assert len(list(root.glob("*.stopped"))) == 2
    assert config.read(root / "Eval/runs/abc/suite_status.json")["state"] == "interrupted"
    for resource in ("gpu-0", "gpu-1", "claw-offset-17000"):
        with lock(root / "Eval/runtime/locks/cuda" / resource, blocking=False):
            pass


@pytest.mark.parametrize("count,expected", [(12, 65536), (262140, 4), (262144, 0), (262145, 0), (-1, None)])
def test_exact_budget(count, expected, tmp_path, monkeypatch):
    marker = tmp_path / "tokenization.pending"
    monkeypatch.setenv("BENCH_TOKENIZATION_MARKER", str(marker))
    client = Mock()
    client.with_options.return_value = client
    client.base_url.copy_with.return_value = "http://localhost/tokenize"
    client.post = AsyncMock()
    response = Mock()
    response.json.return_value = {"count": count}
    client.post.return_value = response
    state = {}
    prompt = dict(model="fixture", messages=[dict(role="user", content="hi")], tools=[{}],
                  chat_template_kwargs={"enable_thinking": True})
    body = dict(prompt, max_tokens=65536, _sglang_context_limit=262144, _context_tokenizer_api="vllm")
    call = patcher._bench_eval_budget(client, body, state, None, object, RuntimeError)
    if expected is None:
        with pytest.raises(ValueError):
            asyncio.run(call)
        assert state["context_tokenization_error"] and "context_budget" not in state
        return
    if expected:
        asyncio.run(call)
        assert body == dict(prompt, max_tokens=expected)
    else:
        with pytest.raises(RuntimeError, match="context_budget_exhausted"):
            asyncio.run(call)
    assert not marker.exists()
    assert client.post.call_args.kwargs["body"] == prompt
    assert state["context_budget"] == dict(applied_max_tokens=expected, requested_max_tokens=65536,
                                           exhausted=not expected, context_limit=262144, prompt_tokens=count)


def test_tokenizer_timeout_is_resumable(tmp_path, monkeypatch):
    native = native_module(config.AB15, tmp_path, monkeypatch)
    marker = tmp_path / "tokenization.pending"
    monkeypatch.setenv("BENCH_TOKENIZATION_MARKER", str(marker))
    client = Mock()
    client.with_options.return_value.post = AsyncMock(side_effect=TimeoutError)
    body = dict(max_tokens=65536, _sglang_context_limit=262144, _context_tokenizer_api="sglang")
    state = {}
    with pytest.raises(TimeoutError):
        asyncio.run(patcher._bench_eval_budget(client, body, state, None, object, RuntimeError))
    client.with_options.assert_called_once_with(timeout=60.0, max_retries=0)
    assert state == {"context_tokenization_error": True} and marker.exists()
    child = Mock()
    child.wait.side_effect = subprocess.TimeoutExpired("cli", 3600)
    native.terminate_task = Mock()
    with pytest.raises(RuntimeError, match="context_tokenization_error"):
        native.wait_for_task(child, tmp_path, {})
    native.terminate_task.assert_called_once_with(child)
    assert not (tmp_path / "timeout.json").exists()
    marker.unlink()
    assert native.wait_for_task(child, tmp_path, {}) == 124
    assert config.read(tmp_path / "timeout.json")["score"] == 0


def test_gpu_port_reuses_time_wait_but_rejects_listener(monkeypatch):
    probe, binder = Mock(), Mock()
    sockets = MagicMock()
    sockets.return_value.__enter__.side_effect = [probe, binder, probe]
    monkeypatch.setattr(gpu_service.socket, "socket", sockets)
    probe.connect_ex.side_effect = [errno.ECONNREFUSED, 0]
    gpu_service.check_port(31234)
    probe.connect_ex.assert_called_once_with(("127.0.0.1", 31234))
    binder.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    binder.bind.assert_called_once_with(("127.0.0.1", 31234))
    with pytest.raises(OSError) as exc:
        gpu_service.check_port(31234)
    assert exc.value.errno == errno.EADDRINUSE
    assert sockets.call_count == 3


@pytest.mark.parametrize("engine", ["vllm", "sglang"])
def test_gpu_supervisor(isolated, engine):
    root, env = isolated
    private = root / "Eval/secrets"
    private.mkdir()
    (private / "vllm_api_key").write_text("fixture")
    instance = root / "Eval/runtime/services/test"
    instance.mkdir(parents=True)
    # Fake both engine CLIs, not the supervisor or its process-group signals.
    fake = root / ("vllm" if engine == "vllm" else "sglang/launch_server.py")
    fake.parent.mkdir(exist_ok=True)
    fake.write_text("""#!/usr/bin/env python3
import os, signal, sys
from pathlib import Path
assert os.environ["CUDA_VISIBLE_DEVICES"] == "2,3"
assert "qwen3_coder" in sys.argv and "qwen3" in sys.argv
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
Path("started").touch()
signal.pause()
""")
    fake.chmod(0o700)
    env.update(PATH=str(root) + os.pathsep + env["PATH"], ENGINE=engine)
    # No network needed: replace only the port occupancy check.
    driver = """import runpy, sys
from unittest.mock import patch
sys.argv.pop(0)
with patch("socket.socket.bind"), patch("socket.socket.connect_ex", return_value=1):
    runpy.run_path(sys.argv[0], run_name="__main__")
"""
    proc = subprocess.Popen([sys.executable, "-c", driver, P.serving / "gpu_service.py", "serve",
                             "--instance", instance, "--model-config",
                             P.configs / "models/example_qwen35_4b.json", "--chips", "2,3", "--port", "35001"],
                            cwd=root, env=env)
    try:
        for _ in range(200):
            if (root / "started").exists() or proc.poll() is not None:
                break
            time.sleep(0.05)
        assert (root / "started").exists()
        info = config.read(instance / "instance.txt")
        assert info["pid"] == int((instance / "server.pid").read_text())
        assert info["dp"] == 2 and info["engine"] == engine
    finally:
        subprocess.run(["bash", P.serving / "stop_gpu.sh", "--instance", instance], env=env, check=True, timeout=30)
        assert proc.wait(timeout=5) == 0
    assert not (instance / "server.pid").exists()
