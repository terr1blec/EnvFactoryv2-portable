"""Read-only launcher configuration checks: never start Ray, SGLang or training."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMMON = ROOT / "scripts/slime/common.sh"


@pytest.fixture
def launch_env(tmp_path):
    project = tmp_path / 'project with "quotes"'
    project.mkdir()
    for path in ("slime/scripts/models", "megatron", "model", "model_torch_dist", "bundle", "configs"):
        (project / path).mkdir(parents=True, exist_ok=True)
    for path in ("slime/train.py", "slime/scripts/models/qwen3.5-4B.sh", "bundle/train.jsonl", "configs/slime.yaml"):
        (project / path).touch()
    env = dict(os.environ)
    env.pop("TOOLAGENT_ROOT", None)
    env.pop("AUTOMATIONBENCH_ROOT", None)
    env.pop("TOOLAGENT_EVAL_PYTHON", None)
    env.update(PROJECT_DIR=str(project), MEGATRON_LM_DIR="megatron", MODEL_SIZE="4B", MODEL_PATH="model",
               TRAIN_FILE="bundle/train.jsonl", CUSTOM_CONFIG="configs/slime.yaml", PYTHON_BIN=sys.executable)
    return env, project


@pytest.mark.parametrize("mode", ["grpo", "ppo"])
def test_runtime_json_uses_bundle_root_and_excludes_generated_artifacts(launch_env, mode):
    env, project = launch_env
    # Only read path settings and render JSON. prepare_launch is deliberately not called.
    shell = '''set -euo pipefail
source "$1"
SLIME_PYTHONPATH="$PROJECT_DIR:$SLIME_DIR:$MEGATRON_LM_DIR"
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard" TRITON_CACHE_DIR="$PROJECT_DIR/cache"
make_runtime_env "$2"
'''
    result = subprocess.run(["bash", "-c", shell, "config-test", str(COMMON), mode],
                            env=env, capture_output=True, text=True, check=True)
    runtime = json.loads(result.stdout)
    assert runtime["working_dir"] == str(project)
    assert runtime["env_vars"]["TOOLAGENT_ROOT"] == str(project / "bundle")
    assert runtime["env_vars"]["AUTOMATIONBENCH_ROOT"] == str(project.parent / "AutomationBench")
    assert runtime["env_vars"]["TOOLAGENT_EVAL_PYTHON"] == str(project.parent / "AutomationBench/.venv/bin/python")
    assert {"/task", "/tasks", "/data_v*", "/artifacts", "/data", "/envs", "/benchmarks"} <= set(runtime["excludes"])
    assert runtime["env_vars"]["PYTHONPATH"] == f"{project}:{project}/slime:{project}/megatron"
    assert ("SGLANG_ENABLE_LOGITS_PROCESSER_CHUNK" in runtime["env_vars"]) == (mode == "ppo")
    assert not (project / "cache").exists()
    assert not (project / "tensorboard").exists()


def test_explicit_shared_bundle_root_is_preserved(launch_env, tmp_path):
    env, project = launch_env
    env["TOOLAGENT_ROOT"] = str(tmp_path)
    result = subprocess.run(["bash", "-c", 'set -eu; source "$1"; printf "%s" "$TOOLAGENT_ROOT"',
                             "config-test", str(COMMON)], env=env, capture_output=True, text=True, check=True)
    assert result.stdout == str(tmp_path)


def test_missing_bundle_fails_before_any_setup(launch_env):
    env, project = launch_env
    env["TRAIN_FILE"] = "missing/train.jsonl"
    result = subprocess.run(["bash", "-c", 'set -eu; source "$1"', "config-test", str(COMMON)],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "Training dataset not found" in result.stderr
    assert not (project / "slime_checkpoints").exists()


def test_missing_automationbench_fails_before_launch_setup(launch_env):
    env, project = launch_env
    (project / "configs/slime.yaml").write_text("eval_dataset: automationbench\n")
    result = subprocess.run(["bash", "-c", 'set -eu; source "$1"; prepare_launch',
                             "config-test", str(COMMON)], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "AutomationBench checkout not found" in result.stderr
    assert "setup_automationbench.sh" in result.stderr
    assert not (project / "cache").exists()


def test_other_benchmarks_do_not_require_automationbench_runtime(launch_env):
    env, project = launch_env
    (project / "configs/slime.yaml").write_text("eval_dataset: bfcl_v3\n")
    subprocess.run(["bash", "-c", 'set -eu; source "$1"; validate_evaluation',
                    "config-test", str(COMMON)], env=env, capture_output=True, text=True, check=True)


def test_shared_benchmark_paths_are_forwarded_to_ray(launch_env, tmp_path):
    env, _ = launch_env
    env.update(AUTOMATIONBENCH_ROOT=str(tmp_path / "benchmark with spaces"),
               TOOLAGENT_EVAL_PYTHON=str(tmp_path / "evaluation venv/bin/python"))
    shell = '''set -eu
source "$1"
SLIME_PYTHONPATH="$PROJECT_DIR:$SLIME_DIR:$MEGATRON_LM_DIR"
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard" TRITON_CACHE_DIR="$PROJECT_DIR/cache"
make_runtime_env
'''
    result = subprocess.run(["bash", "-c", shell, "config-test", str(COMMON)],
                            env=env, capture_output=True, text=True, check=True)
    runtime_env = json.loads(result.stdout)["env_vars"]
    for name in ("AUTOMATIONBENCH_ROOT", "TOOLAGENT_EVAL_PYTHON"):
        assert runtime_env[name] == env[name]


@pytest.mark.parametrize("argument", ["--prompt-data=other.jsonl", "--save", "--hf-checkpoint", "--megatron-config-path=other.yaml"])
def test_path_overrides_cannot_bypass_preflight(launch_env, argument):
    env, _ = launch_env
    result = subprocess.run(["bash", "-c", 'set -eu; source "$1"', "config-test", str(COMMON), argument],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "in the environment instead" in result.stderr


def test_launchers_have_valid_shell_syntax():
    for path in [*(ROOT / "scripts/slime").glob("*.sh"), *(ROOT / "scripts/eval").glob("*.sh")]:
        subprocess.run(["bash", "-n", str(path)], check=True, capture_output=True, text=True)
