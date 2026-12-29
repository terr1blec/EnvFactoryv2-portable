"""Read-only AutomationBench launcher checks; never start Ray or a model."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts/eval/automationbench_launch.sh"


def run_helper(script, *arguments, env=None, input=None):
    environment = dict(os.environ)
    for name in ("AB_VERSION", "AUTOMATIONBENCH_ROOT", "TOOLAGENT_EVAL_PYTHON"):
        environment.pop(name, None)
    environment.update(PYTHON_BIN=sys.executable)
    environment.update(env or {})
    return subprocess.run(["bash", "-c", 'set -euo pipefail; source "$1"; shift; ' + script,
                           "automationbench-test", str(HELPER), *map(str, arguments)],
                          env=environment, input=input, capture_output=True, text=True)


@pytest.fixture
def benchmark(tmp_path):
    project = tmp_path / 'project with "quotes"'
    (project / "src/eval/automationbench").mkdir(parents=True)
    root = project / "shared benchmark"
    (root / "automationbench").mkdir(parents=True)
    (root / "automationbench/runner.py").touch()
    python = project / "evaluation venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    worker = project / "src/eval/automationbench/worker.py"
    (worker.parent / "backend.py").write_text((ROOT / "src/eval/automationbench/backend.py").read_text())
    worker.write_text('''import json, sys
assert sys.argv[1] == "--root"
for line in sys.stdin:
    request = json.loads(line)
    command = request["command"]
    result = {
        "load": {"rows": [{"metadata": {"automationbench": {"task_key": "hr:5007"}}}]},
        "create": {"session": "s"},
        "close": {"native_grade": {"graded": 1}},
        "grade": {"graded": 1},
    }[command]
    print(json.dumps({"id": request["id"], "ok": True, "result": result}), flush=True)
''')
    config = project / "config.yaml"
    config.write_text("eval_dataset: automationbench\n")
    env = {"AUTOMATIONBENCH_ROOT": str(root), "TOOLAGENT_EVAL_PYTHON": str(python)}
    return project, config, root, python, worker, env


def test_sourcing_has_no_setup_effects():
    result = run_helper('test -z "${AUTOMATIONBENCH_ROOT:-}"; test -z "${TOOLAGENT_EVAL_PYTHON:-}"')
    assert result.returncode == 0, result.stderr
    assert not result.stdout


def test_standalone_preflight_honors_version(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("eval_dataset: bfcl_v3\neval_automationbench_version: '1.5'\n")
    result = subprocess.run(["bash", str(HELPER), "--version", "1.0", "--custom-config-path", str(config)],
                            env={"PATH": os.environ["PATH"], "PYTHON_BIN": sys.executable, "AB_VERSION": "1.5"},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == "export AB_VERSION=1.0"


def test_missing_benchmark_fails_before_following_setup(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("eval_dataset: automationbench\n")
    sentinel = tmp_path / "setup-started"
    result = run_helper('automationbench_preflight "$1" "$2"; touch "$3"', config, tmp_path, sentinel)
    assert result.returncode != 0
    assert "AutomationBench checkout not found" in result.stderr
    assert "setup_automationbench.sh" in result.stderr
    assert not sentinel.exists()


def test_preflight_preserves_venv_path_and_runtime_json(benchmark):
    project, config, root, python, _, env = benchmark
    original = {"working_dir": str(project), "excludes": ["/.git", "/data"],
                "env_vars": {"PYTHONPATH": "unchanged", "NCCL_NVLS_ENABLE": "1"}}
    result = run_helper('automationbench_preflight "$1" "$2"; automationbench_ray_runtime_env',
                        config, project, env=env, input=json.dumps(original))
    assert result.returncode == 0, result.stderr
    runtime = json.loads(result.stdout)
    assert runtime["working_dir"] == original["working_dir"]
    assert runtime["env_vars"] == {**original["env_vars"], **env, "AB_VERSION": "1.5"}
    assert str(python) != str(python.resolve())
    assert runtime["excludes"] == ["/.git", "/data", "/shared benchmark", "/evaluation venv"]


@pytest.mark.parametrize("env,flags,version,directory", [
    ({}, [], "1.5", "AutomationBench-1.5"),
    ({"AB_VERSION": "1.0"}, [], "1.0", "AutomationBench"),
    ({"AB_VERSION": "1.5"}, ["--version", "1.0"], "1.0", "AutomationBench"),
])
def test_release_selection(tmp_path, env, flags, version, directory):
    config = tmp_path / "config.yaml"
    config.write_text("eval_dataset: bfcl_v3\n")
    result = run_helper('automationbench_preflight "$@"; echo "$AB_VERSION:$AUTOMATIONBENCH_ROOT"',
                        config, tmp_path, *flags, env=env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{version}:{tmp_path.parent / directory}"
    setup = HELPER.with_name("setup_automationbench.sh")
    root = tmp_path / directory
    root.mkdir()
    # Simulate a checkout at the wrong revision. Never install or fetch.
    (root / ".git").mkdir()
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\nif [ "$2" != -c ]; then exec "$TEST_PYTHON" "$@"; fi\n')
    git = tmp_path / "git"
    git.write_text('#!/bin/sh\necho wrong-revision\n')
    for binary in (python, git):
        binary.chmod(0o755)
    result = subprocess.run(["bash", str(setup), *flags], capture_output=True, text=True,
                            env={"PATH": f"{tmp_path}:{os.defpath}", **env, "AUTOMATIONBENCH_ROOT": str(root),
                                 "TEST_PYTHON": sys.executable, "EVAL_PYTHON_BIN": str(python)})
    assert result.returncode != 0
    pin = "4a8e1061254004d9dac807054eed33fad7d1ff14" if version == "1.0" else "e1d85becb7390225abee492e154712c9a2566098"
    assert f"checkout must be at {pin}" in result.stderr


@pytest.mark.parametrize("override", ["separate", "equals"])
def test_effective_custom_config_can_skip_automationbench(tmp_path, override):
    default = tmp_path / "default.yaml"
    default.write_text("eval_dataset: automationbench\n")
    custom = tmp_path / "custom.yaml"
    custom.write_text("eval_dataset: bfcl_v3\n")
    arguments = ["--custom-config-path", str(custom)] if override == "separate" else [f"--custom-config-path={custom}"]
    result = run_helper('automationbench_preflight "$@"', default, tmp_path, *arguments)
    assert result.returncode == 0, result.stderr


def test_custom_backend_does_not_require_builtin_runtime(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("eval_dataset: automationbench\neval_backend: example.custom_backend\n")
    result = run_helper('automationbench_preflight "$@"', config, tmp_path)
    assert result.returncode == 0, result.stderr


def test_yaml_runtime_paths_override_environment(benchmark):
    project, config, root, python, _, _ = benchmark
    config.write_text(f"eval_dataset: automationbench\neval_automationbench_root: {json.dumps(str(root))}\neval_python: {json.dumps(str(python))}\n")
    result = run_helper('automationbench_preflight "$@"; printf "%s\\n%s" "$AUTOMATIONBENCH_ROOT" "$TOOLAGENT_EVAL_PYTHON"',
                        config, project, env={"AUTOMATIONBENCH_ROOT": "/missing", "TOOLAGENT_EVAL_PYTHON": "/missing/python"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [str(root), str(python)]


def test_worker_failure_is_reported_before_setup(benchmark):
    project, config, _, _, worker, env = benchmark
    worker.write_text('import sys\nprint("pinned source mismatch", file=sys.stderr)\nraise SystemExit(37)\n')
    result = run_helper('automationbench_preflight "$@"', config, project, env=env)
    assert result.returncode != 0
    assert "AutomationBench runtime check failed" in result.stderr
    assert "pinned source mismatch" in result.stderr


def test_task_creation_failure_is_reported_before_setup(benchmark):
    project, config, _, _, worker, env = benchmark
    worker.write_text('''import json, sys
for line in sys.stdin:
    request = json.loads(line)
    result = {"rows": [{"metadata": {"automationbench": {"task_key": "hr:5007"}}}]}
    print(json.dumps({"id": request["id"], "ok": request["command"] == "load",
                      "result": result, "error": "hr:5007: unknown tool"}), flush=True)
''')
    sentinel = project / "gpu-started"
    result = run_helper('automationbench_preflight "$1" "$2"; touch "$3"',
                        config, project, sentinel, env=env)
    assert result.returncode != 0
    assert "hr:5007: unknown tool" in result.stderr
    assert not sentinel.exists()


@pytest.mark.parametrize("value", [".nan", ".inf", "0", "-1"])
def test_invalid_worker_timeout_fails_preflight(benchmark, value):
    project, config, _, _, _, env = benchmark
    config.write_text(f"eval_dataset: automationbench\neval_worker_timeout: {value}\n")
    result = run_helper('automationbench_preflight "$@"', config, project, env=env)
    assert result.returncode != 0
    assert "eval_worker_timeout must be finite and positive" in result.stderr
