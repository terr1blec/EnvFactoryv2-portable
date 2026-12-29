import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
from importlib.util import find_spec

import pytest

from lib import config
from lib.paths import P
from lib.run_meta import git, lock, record, verify_repo
from lib.secrets import env_file


BASE_MODELS = "/data/user/hxu827/Envfactory/Bench_Eval/Eval/runtime/shared-npu/models-official"
RL_MODELS = ("/data/share/mxubh/models/ToolAgent3.5-4B-SFT-RL/"
             "qwen35_4b_sft447_grpo100_b256_bf16head_tp4_20261207_r3")
VERIFIED_CHECKPOINTS = {
    "qwen35_4b_base": BASE_MODELS + "/Qwen3.5-4B",
    "qwen35_4b_rl_iter24": RL_MODELS + "/iter_0000024",
    "qwen35_4b_rl_iter74": RL_MODELS + "/iter_0000074",
    "qwen35_9b_base": BASE_MODELS + "/Qwen3.5-9B",
    "qwen35_9b_sft_ckpt447": "/data/share/mxubh/models/ToolAgent3.5-9B-SFT/reasoning-action-20261205-speedr4-ckpt447",
}
LANES = ["0,1:34751", "2,3:34761", "4,5:34771", "6,7:34781"]


@pytest.mark.parametrize("variant,model,size,port,chips,shards,weight_bytes", [
    ("qwen35_4b_base", "Qwen3.5-4B", "4B", 34751, "0,1", 2, 9319828096),
    ("qwen35_4b_rl_iter24", "ToolAgent3.5-4B-SFT447-GRPO100-iter_0000024", "4B", 34761, "2,3", 8, 8411551120),
    ("qwen35_4b_rl_iter74", "ToolAgent3.5-4B-SFT447-GRPO100-iter_0000074", "4B", 34771, "4,5", 8, 8411551120),
    ("qwen35_9b_base", "Qwen3.5-9B", "9B", 34781, "6,7", 4, 19306310880),
    ("qwen35_9b_sft_ckpt447", "ToolAgent3.5-9B-SFT-reasoning-action-20261205-speedr4-ckpt447", "9B", 34751, "0,1", 4, 18819721120),
])
def test_verified_model(variant, model, size, port, chips, shards, weight_bytes):
    actual = config.model(P.configs / "models" / (variant + ".json"))
    assert actual == dict(variant=variant, model=model, checkpoint=VERIFIED_CHECKPOINTS[variant], size=size,
                          port=port, chips=chips, shards=shards, weight_bytes=weight_bytes)


def test_manifest_and_profiles():
    repos = config.manifest()
    assert len(repos) == 9 and len(config.BENCHMARKS) == 9
    assert config.AB15 not in config.BENCHMARKS
    configs = [config.benchmark(k) for k in config.ALL_BENCHMARKS]
    assert len(configs) == 10 and {b["repository"] for b in configs} == set(repos)
    assert {p.stem for p in (P.configs / "benchmarks").glob("*.json")} == set(config.ALL_BENCHMARKS)
    for b in configs:
        if b["name"].startswith("bfcl"):
            assert b["repository"] == "bfcl"
            assert b["protocol"]["source_commit"] == repos["bfcl"]["commit"] == "6ea57973c7a6097fd7c5915698c54c17c5b1b6c8"
    m = config.model(P.configs / "models/example_qwen35_4b.json")
    assert m["shards"] == 8 and m["weight_bytes"] > 2**32
    assert config.sampling()["chat_template_kwargs"]["enable_thinking"]
    obj = repos["tau2-bench"]["archive_commit_object"].encode()
    assert hashlib.sha1(b"commit " + str(len(obj)).encode() + b"\0" + obj).hexdigest() == repos["tau2-bench"]["commit"]


def test_no_legacy_or_credentials():
    forbidden = re.compile(r"2026(?:1028|1029|1129|1130|120[1-479])|Toolagent_eval|ToolAgent/tmp|185570|198802|/data/user/"
                           r"|sk-[a-zA-Z0-9_-]{16,}|gh[pousr]_[a-zA-Z0-9]{20,}|AIza[A-Za-z0-9_-]{30,}"
                           r"|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"
                           r"|Bearer [A-Za-z0-9._-]{16,}")
    for directory in (P.eval / "lib", P.configs, P.serving, P.runners, P.adapters, P.eval / "orchestrator"):
        for f in directory.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                contents = f.read_text()
                # These verified checkpoint fields contain the deployment prefix or the training date.
                if f.parent == P.configs / "models" and f.suffix == ".json" and f.stem in VERIFIED_CHECKPOINTS:
                    field = '"checkpoint": ' + json.dumps(VERIFIED_CHECKPOINTS[f.stem])
                    contents = contents.replace(field, '"checkpoint": ""', 1)
                assert not forbidden.search(contents), f


def test_control_uses_stdlib():
    # -S CLI tests also exercise imports without any site-packages on sys.path.
    for base in ["lib", "orchestrator", "runners", "scripts"]:
        for path in (P.eval / base).glob("*.py"):
            tree = ast.parse(path.read_text(), feature_version=(3, 9))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    imports = [node.module]
                elif isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                else:
                    continue
                for m in imports:
                    key = m.split(".")[0]
                    spec = find_spec(key)
                    if key in ("lib", "orchestrator") or spec.origin in ("built-in", "frozen"):
                        continue
                    source = Path(spec.origin)
                    assert source.is_relative_to(Path(sysconfig.get_path("stdlib"))), path
                    assert "site-packages" not in source.parts, path


def test_verify_dirty_clean_wrong_commit(git_repo):
    repo = git_repo({"file": "value"})
    head = git(repo, "rev-parse", "HEAD")
    index = (repo / ".git/index").read_bytes()
    assert verify_repo(repo, head) == head
    assert (repo / ".git/index").read_bytes() == index
    with pytest.raises(ValueError, match="commit"):
        verify_repo(repo, "0" * 40)
    (repo / "file").write_text("changed")
    with pytest.raises(ValueError, match="Dirty"):
        verify_repo(repo, head)
    (repo / "file").write_text("value")
    (repo / "untracked").touch()
    with pytest.raises(ValueError, match="Dirty"):
        verify_repo(repo, head)


def test_resume_and_flock(tmp_path):
    with lock(tmp_path / "lane"):
        with pytest.raises(BlockingIOError):
            with lock(tmp_path / "lane", blocking=False):
                pass
    tmp_path = tmp_path / "run"
    tmp_path.mkdir()
    record(tmp_path, {"port": 1111})
    first = (tmp_path / "run_meta.json").read_bytes()
    record(tmp_path, {"port": 1111}, resume=True)
    assert (tmp_path / "run_meta.json").read_bytes() == first
    with pytest.raises(ValueError, match="incompatible"):
        record(tmp_path, {"port": 2222}, resume=True)


def test_secret_parse_errors_never_echo_value(tmp_path):
    path = tmp_path / "judge.env"
    path.write_text("export FIELD='two words' # comment\nFRAGMENT = value#part # comment\n")
    assert env_file(path) == {"FIELD": "two words", "FRAGMENT": "value#part"}
    path.write_text("export FIELD='sensitive-test-value\n")
    with pytest.raises(ValueError) as err:
        env_file(path)
    assert "sensitive-test-value" not in str(err.value)


@pytest.mark.parametrize("key", config.ALL_BENCHMARKS)
def test_runner_dry_run(key, isolated):
    root, env = isolated
    cmd = [sys.executable, "-S", P.runners / f"run_{key}.py", "--dry-run", "--port", "35401"]
    j = json.loads(subprocess.check_output(cmd, cwd=root, env=env))
    assert j["benchmark"]["name"] == key and j["port"] == 35401
    assert Path(j["command"][0]).is_relative_to(root / "Eval/runtime/envs")
    worker = P.eval.joinpath(*j["command"][-1].split(".")).with_suffix(".py")
    assert worker.is_file() and not (root / "Eval/runs").exists() and not (root / "Eval/runtime").exists()


def test_nonefix_is_opt_in_for_automationbench_only(isolated):
    root, env = isolated
    runner = [sys.executable, "-S", P.runners / "run_automationbench.py", "--dry-run"]
    official = json.loads(subprocess.check_output(runner, cwd=root, env=env))
    diagnostic = json.loads(subprocess.check_output(runner + ["--nonefix"], cwd=root, env=env))
    assert "nonefix" not in official["benchmark"]
    assert diagnostic["benchmark"].pop("nonefix") is True
    assert diagnostic == official
    other = [sys.executable, "-S", P.runners / "run_claw_eval.py", "--dry-run", "--nonefix"]
    rejected = subprocess.run(other, cwd=root, env=env, capture_output=True, text=True)
    assert rejected.returncode == 2 and "unrecognized arguments: --nonefix" in rejected.stderr


def test_banking_trials_and_suite_overrides(isolated, tmp_path):
    root, env = isolated
    runner = [sys.executable, "-S", P.runners / "run_tau3_banking.py", "--dry-run"]
    suite = [sys.executable, "-S", P.eval / "orchestrator/run_suite.py", "--benchmarks", "tau3_banking", "--dry-run"]
    assert json.loads(subprocess.check_output(runner, env=env))["benchmark"]["num_trials"] == 5
    job = json.loads(subprocess.check_output(runner + ["--num-trials", "1"], env=env))
    assert job["benchmark"]["num_trials"] == 1 and not job["smoke"]
    protocol = json.loads(subprocess.check_output(suite + ["--num-trials", "1", "--concurrency", "8"], env=env))
    b, = protocol["lanes"][0]["benchmarks"]
    assert (b["name"], b["num_trials"], b["concurrency"]) == ("tau3_banking", 1, 8)
    mixed = suite + ["--benchmarks", "tau3_banking,bfcl_v4_memory", "--concurrency", "6", "--smoke"]
    banking, memory = json.loads(subprocess.check_output(mixed, env=env))["lanes"][0]["benchmarks"]
    assert banking["smoke"] and banking["concurrency"] == memory["concurrency"] == 6
    assert "smoke" not in memory and "num_trials" not in memory
    for cmd in (runner + ["--num-trials", "0"], suite + ["--num-trials", "-1"], suite + ["--concurrency", "0"]):
        assert subprocess.run(cmd, env=env, capture_output=True).returncode
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(dict(job["benchmark"], num_trials=False)))
    with pytest.raises(ValueError, match="positive"):
        config.benchmark("tau3_banking", path)
    assert not (root / "Eval/runs").exists()


def test_service_checkpoint_symlink(tmp_path, monkeypatch):
    from io import BytesIO
    from unittest.mock import Mock
    from serving import verify_service

    checkpoint = tmp_path / "shared-npu"
    real = tmp_path / "checkpoint"
    real.mkdir()
    checkpoint.symlink_to(real, target_is_directory=True)
    model = {"model": "fixture", "checkpoint": str(checkpoint)}
    entry = dict(id="fixture", root=str(real), max_model_len=262144)
    client = Mock()
    client.open.side_effect = lambda *args, **kw: BytesIO(json.dumps({"data": [entry]}).encode())
    monkeypatch.setattr(verify_service.urllib.request, "build_opener", lambda *_: client)
    monkeypatch.setattr(verify_service, "vllm_key", lambda: "fixture")
    verify_service.verify(model, 34751, 262144, 1, False)
    entry["root"] = str(tmp_path)
    with pytest.raises(ValueError, match="checkpoint"):
        verify_service.verify(model, 34751, 262144, 1, False)
    real.rmdir()
    entry["root"] = str(real)
    with pytest.raises(ValueError, match="checkpoint"):
        verify_service.verify(model, 34751, 262144, 1, False)
    entry["root"] = str(checkpoint)
    verify_service.verify(model, 34751, 262144, 1, False)


def test_suite_multiple_contexts(isolated):
    root, env = isolated
    cmd = [sys.executable, "-S", P.eval / "orchestrator/run_suite.py", "--dry-run",
           "--lane", "0,1:31000", "--lane", "2,3:32000"]
    s = json.loads(subprocess.check_output(cmd, cwd=root, env=env))
    planned = [b for lane in s["lanes"] for b in lane["benchmarks"]]
    assert {b["name"] for b in planned} == set(config.BENCHMARKS)
    assert {b["context"] for b in planned} == {65536, 122880, 262144}
    assert subprocess.run(cmd + ["--lane", "3,4:33000"], env=env, capture_output=True).returncode
    assert not (root / "Eval/runs").exists()


def test_suite_resume_checks_overrides(isolated, monkeypatch):
    from lib.paths import Paths
    from orchestrator import run_suite

    root, _ = isolated
    monkeypatch.setattr(run_suite, "P", Paths(root))
    monkeypatch.setattr(run_suite, "verify", lambda repos: {})
    monkeypatch.setattr(run_suite, "lane_work", lambda *args: None)
    monkeypatch.setattr(run_suite.subprocess, "check_output", lambda *args, **kwargs: "1")
    monkeypatch.setattr(run_suite.os, "umask", lambda _: None)
    args = ["run_suite.py", "--benchmarks", "tau3_banking", "--jobid", "42", "--num-trials", "1", "--concurrency", "6"]
    monkeypatch.setattr(sys, "argv", args)
    run_suite.main()
    monkeypatch.setattr(sys, "argv", args + ["--resume"])
    run_suite.main()
    for changed in (["--num-trials", "2"], ["--concurrency", "8"], ["--smoke"]):
        monkeypatch.setattr(sys, "argv", args + ["--resume", *changed])
        with pytest.raises(ValueError, match="incompatible resume"):
            run_suite.main()


def models_args(lanes):
    paths = [str(P.configs / "models" / (variant + ".json")) for variant in VERIFIED_CHECKPOINTS]
    return ["--models", *paths, "--benchmarks", "tau3_banking", "--run-prefix", "queue", "--allocated-chips", "8",
            "--jobid", "42", "--num-trials", "1", "--concurrency", "8", "--smoke",
            *(value for lane in lanes for value in ("--lane", lane))]


def test_models_dry_run(isolated):
    root, env = isolated
    cmd = [sys.executable, "-S", P.eval / "orchestrator/run_models.py", *models_args(LANES), "--dry-run"]
    protocol = json.loads(subprocess.check_output(cmd, env=env))
    assert list(protocol["models"]) == list(VERIFIED_CHECKPOINTS)
    assert protocol["lanes"] == LANES
    assert protocol["allocated_chips"] == 8 and protocol["benchmarks"] == ["tau3_banking"]
    assert (protocol["num_trials"], protocol["concurrency"], protocol["smoke"]) == (1, 8, True)
    for variant, model in protocol["models"].items():
        assert model == dict(run_id="queue_" + variant, model_config=str(P.configs / "models" / (variant + ".json")))
    for flags in (["--lane", "6,8:31000"], ["--lane", "8,9:34851"], ["--allocated-chips", "7"],
                  ["--run-prefix", "../escape"], ["--num-trials", "0"]):
        assert subprocess.run(cmd + flags, env=env, capture_output=True).returncode
    assert not (root / "Eval/runs").exists()


def test_models_queue_handoff_and_resume(isolated, monkeypatch):
    from threading import Event
    from lib.paths import Paths
    from orchestrator import run_models

    root, _ = isolated
    monkeypatch.setattr(run_models, "P", Paths(root))
    monkeypatch.setattr(run_models.os, "umask", lambda _: None)
    args = ["run_models.py", *models_args(LANES[:2])]
    monkeypatch.setattr(sys, "argv", args)
    variants = list(VERIFIED_CHECKPOINTS)
    third_started, fifth_started = Event(), Event()
    lanes = {}
    cohort = root / "Eval/runs/queue_cohort"

    def mock_suite(cmd, **kwargs):
        def option(flag):
            return cmd[cmd.index(flag) + 1]

        variant = Path(option("--model-config")).stem
        lane = option("--lane")
        run_id = option("--run-id")
        assert cmd[1] == root / "Eval/orchestrator/run_suite.py" and kwargs["check"]
        assert run_id == "queue_" + variant
        assert [option(flag) for flag in ("--jobid", "--allocated-chips", "--num-trials", "--concurrency",
                                          "--benchmarks")] == ["42", "8", "1", "8", "tau3_banking"]
        assert "--smoke" in cmd
        if "--resume" in cmd:
            assert lanes[variant] == lane
        else:
            assert variant not in lanes
            lanes[variant] = lane
            if variant == variants[0]:
                assert third_started.wait(10), "First lane was blocked waiting for the second lane to refill"
            elif variant == variants[1]:
                raise subprocess.CalledProcessError(7, cmd)
            elif variant == variants[2]:
                third_started.set()
                assert fifth_started.wait(10), "Other lane did not drain the queue"
            elif variant == variants[4]:
                fifth_started.set()
        directory = root / "Eval/runs" / run_id / "tau3_banking"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "metrics.json").write_text('{"avg_reward": 0.5}')
        (directory / "status.json").write_text('{"state": "completed"}')

    monkeypatch.setattr(subprocess, "run", mock_suite)
    assert run_models.main() == 1
    assert [lanes[v] for v in variants] == [LANES[i] for i in (0, 1, 1, 0, 0)]
    status = config.read(cohort / "cohort_status.json")
    assert status["state"] == "failed" and "7" in status["models"][variants[1]]["error"]
    scores = config.read(cohort / "cohort_scores.json")
    assert scores.keys() == lanes.keys() and scores[variants[1]] == {}
    for variant in variants:
        assert status["models"][variant]["lane"] == lanes[variant]
        if variant != variants[1]:
            assert status["models"][variant]["state"] == "completed"
            assert scores[variant]["tau3_banking"]["metrics"]["avg_reward"] == 0.5
    markdown = (cohort / "cohort_scores.md").read_text()
    assert all(v in markdown for v in variants) and markdown.count("avg_reward=0.5") == 4
    assert variants[1] + " (failed)" in markdown

    monkeypatch.setattr(sys, "argv", args + ["--resume"])
    assert run_models.main() == 0
    assert config.read(cohort / "cohort_status.json")["state"] == "completed"
    assert all(rows["tau3_banking"]["metrics"] for rows in config.read(cohort / "cohort_scores.json").values())


def test_refuse_output_in_upstream(isolated):
    root, env = isolated
    cmd = [sys.executable, P.runners / "run_vitabench.py", "--dry-run", "--run-dir", root / "Bench/unsafe"]
    assert subprocess.run(cmd, env=env, capture_output=True).returncode
    assert not (root / "Bench/unsafe").exists()


def test_collect_native_scores(isolated):
    root, env = isolated
    from orchestrator.collect_scores import ARTIFACTS
    run = root / "Eval/runs/mock"
    for key, (pattern, fields) in ARTIFACTS.items():
        path = run / key / pattern.replace("*", "example")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({field: 0.0 for field in fields} or {"success_rate": 0.0}))
        (run / key / "status.json").write_text(json.dumps({"state": "completed", "elapsed_seconds": 12.5}))
    subprocess.run([sys.executable, "-S", P.eval / "orchestrator/collect_scores.py", "--run-dir", run], env=env, check=True)
    scores = json.loads((run / "scores.json").read_text())
    assert scores.keys() == set(config.ALL_BENCHMARKS)
    assert all(r["elapsed_seconds"] == 12.5 and r["metrics"] for r in scores.values())
    assert "strict_pass_3_rate=0" in (run / "scores.md").read_text()


@pytest.mark.parametrize("script", sorted(p for p in P.eval.rglob("*.sh") if p.parent.name in ("scripts", "serving")),
                         ids=lambda p: p.name)
def test_shell_syntax(script):
    subprocess.run(["bash", "-n", script], check=True)


def test_lane_reuses_context_and_stops_each_service(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from orchestrator import run_suite
    from lib.paths import Paths
    events = []

    @contextmanager
    def service(args, lane, context, allocated):
        events.append(("start", context))
        try:
            yield
        finally:
            events.append(("stop", context))

    monkeypatch.setattr(run_suite, "P", Paths(tmp_path))
    monkeypatch.setattr(run_suite, "service", service)
    monkeypatch.setattr(run_suite.subprocess, "run", lambda cmd, **kw: events.append(("worker", cmd)))
    group = [dict(name=k, context=c) for k, c in (("tau3_banking", 262144), ("bfcl_v4_memory", 262144),
                                                   ("claw_eval", 122880), ("vitabench", 65536))]
    args = SimpleNamespace(jobid="42", resume=False, model_config=tmp_path / "model.json",
                           concurrency=8, num_trials=1, smoke=True)
    run_suite.lane_work(args, tmp_path, ("0,1", 30001), group, 2)
    assert [kind for kind, _ in events] == ["start", "worker", "worker", "stop", "start", "worker", "stop",
                                             "start", "worker", "stop"]
    assert [n for kind, n in events if kind == "stop"] == [262144, 122880, 65536]
    commands = [cmd for kind, cmd in events if kind == "worker"]
    for b, cmd in zip(group, commands):
        assert cmd[cmd.index("--concurrency") + 1] == "8"
        assert ("--smoke" in cmd) == (b["name"] in config.SMOKE_BENCHMARKS)
        assert ("--num-trials" in cmd) == (b["name"] == "tau3_banking")
    assert commands[0][commands[0].index("--num-trials") + 1] == "1"


def test_offline_environment_check(isolated, git_repo):
    root, env = isolated
    import shutil
    source = git_repo({"README": "fixture"})
    pin = git(source, "rev-parse", "HEAD")
    cfg = root / "Eval/configs"
    cfg.unlink()
    shutil.copytree(P.configs, cfg)
    manifest = root / "Bench/manifest.json"
    data = json.loads(manifest.read_text())
    for key, repo in data["repositories"].items():
        subprocess.run(["git", "clone", "--no-hardlinks", "-q", str(source), str(root / "Bench" / key)], check=True)
        repo["commit"] = pin
    manifest.write_text(json.dumps(data))
    runtime = root / "Eval/runtime"
    private = root / "Eval/secrets"
    private.mkdir()
    for name in config.SECRET_NAMES:
        (private / name).write_text("fixture")
    (private / "judge.env").write_text("EVAL_LLM_API_KEY=private-fixture-value\nEVAL_LLM_BASE_URL=http://localhost\nEVAL_LLM_MODEL=fixture\n")

    def asset(relative):
        path = runtime / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.symlink_to(source / "README")

    for b in (cfg / "benchmarks").glob("*.json"):
        values = json.loads(b.read_text())
        if "protocol" in values:
            values["protocol"]["source_commit"] = pin
            b.write_text(json.dumps(values))
        for item in values["assets"]:
            asset(item)
        python = runtime / "envs" / values["environment"] / "bin/python"
        python.parent.mkdir(parents=True, exist_ok=True)
        if not python.exists():
            python.symlink_to(sys.executable)
    for item in ("shared-npu", "ascend/rootfs/usr/local/Ascend/cann-9.2.0", "ascend/runtime/python312/bin/python",
                 "overlays/claw-eval/src/claw_eval/runner/sandbox_runner.py", "overlays/mcp-atlas/services/scoring/score_claims.py"):
        asset(item)
    route = runtime / "atlas/proxy-route.json"
    assert not route.exists()
    cmd = [sys.executable, "-S", P.eval / "scripts/check_env.py"]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    live = [sys.executable, "-S", "-c", 'from lib import config; from lib.runner import preflight; '
            'preflight(config.benchmark("mcp_atlas"), include_live=True)']
    result = subprocess.run(live, cwd=root / "Eval", env=env, capture_output=True, text=True)
    assert result.returncode and f"Missing runtime inputs: {route}" in result.stderr
    route.write_text("{}")
    result = subprocess.run(live, cwd=root / "Eval", env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    (private / "vita_models.yaml").unlink()
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    assert result.returncode and "vita_models.yaml" in result.stderr
    assert "private-fixture-value" not in result.stdout + result.stderr
