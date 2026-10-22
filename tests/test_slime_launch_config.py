"""Read-only launcher configuration checks: never start Ray, SGLang or training."""

import json
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.rewards.qualification import training_row_digest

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
    (project / "configs/slime.yaml").write_text("eval_dataset: bfcl_v3\n")
    for relative in ("rewards/qualification.py", "utils/hashing.py"):
        target = project / "src" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / "src" / relative).read_bytes())
    source = project / "bundle/environment.py"
    source.write_text("# Frozen test environment; never executed.\n")
    grade = "# Test grader; never executed.\n"
    row = {"metadata": {
        "grade_fcn": grade,
        "qualification": {"status": "qualified", "policy_version": 4, "input_sha256": "0" * 64,
                          "grade_fcn_sha256": hashlib.sha256(grade.encode()).hexdigest()},
        "envs": {"Test": {"path": "environment.py", "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}},
    }}
    row["metadata"]["export_sha256"] = training_row_digest(row)
    (project / "bundle/train.jsonl").write_text(json.dumps(row) + "\n")
    (project / "slime/scripts/models/qwen3.5-4B.sh").write_text((ROOT / "slime/scripts/models/qwen3.5-4B.sh").read_text())
    env = {name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ}
    env.pop("TOOLAGENT_ROOT", None)
    env.pop("AUTOMATIONBENCH_ROOT", None)
    env.pop("TOOLAGENT_EVAL_PYTHON", None)
    env.update(PROJECT_DIR=str(project), MEGATRON_LM_DIR="megatron", MODEL_SIZE="4B", MODEL_PATH="model",
               TRAIN_FILE="bundle/train.jsonl", CUSTOM_CONFIG="configs/slime.yaml", PYTHON_BIN=sys.executable,
               SLIME_ACTIVATE_SCRIPT="")
    return env, project


@pytest.mark.parametrize("mode", ["grpo", "ppo"])
def test_runtime_json_uses_bundle_root_and_excludes_generated_artifacts(launch_env, mode):
    env, project = launch_env
    # Only read path settings and render JSON. prepare_launch is deliberately not called.
    shell = '''set -euo pipefail
source "$1"
validate_evaluation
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
validate_evaluation
SLIME_PYTHONPATH="$PROJECT_DIR:$SLIME_DIR:$MEGATRON_LM_DIR"
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard" TRITON_CACHE_DIR="$PROJECT_DIR/cache"
make_runtime_env
'''
    result = subprocess.run(["bash", "-c", shell, "config-test", str(COMMON)],
                            env=env, capture_output=True, text=True, check=True)
    runtime_env = json.loads(result.stdout)["env_vars"]
    for name in ("AUTOMATIONBENCH_ROOT", "TOOLAGENT_EVAL_PYTHON"):
        assert runtime_env[name] == env[name]


@pytest.mark.parametrize("mode", ["grpo", "ppo"])
@pytest.mark.parametrize("topology, override, expected", [
    ("GPU0 X NV18", None, "1"),
    ("GPU0 X PIX", None, "0"),
    (None, None, "0"),
    ("GPU0 X NV18", "0", "0"),
])
def test_nvls_follows_nvlink_unless_overridden(launch_env, tmp_path, mode, topology, override, expected):
    env, _ = launch_env
    tools = tmp_path / "bin"
    tools.mkdir()
    # A stand-in nvidia-smi keeps the result independent of the test machine's GPUs; None means it fails.
    (tools / "nvidia-smi").write_text("#!/bin/sh\n" + (f"echo '{topology}'\n" if topology else "exit 127\n"))
    (tools / "nvidia-smi").chmod(0o755)
    env["PATH"] = f"{tools}:{env['PATH']}"
    if override is not None:
        env["NCCL_NVLS_ENABLE"] = override
    shell = '''set -euo pipefail
source "$1"
validate_evaluation
SLIME_PYTHONPATH="$PROJECT_DIR:$SLIME_DIR:$MEGATRON_LM_DIR"
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard" TRITON_CACHE_DIR="$PROJECT_DIR/cache"
make_runtime_env "$2"
'''
    result = subprocess.run(["bash", "-c", shell, "config-test", str(COMMON), mode],
                            env=env, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["env_vars"]["NCCL_NVLS_ENABLE"] == expected


@pytest.mark.parametrize("argument", ["--prompt-data=other.jsonl", "--save", "--hf-checkpoint", "--megatron-config-path=other.yaml", "--actor-num-gpus-per-node=4", "--num-gpus-per-node", "--rollout-num-gpus=16"])
def test_path_overrides_cannot_bypass_preflight(launch_env, argument):
    env, _ = launch_env
    result = subprocess.run(["bash", "-c", 'set -eu; source "$1"', "config-test", str(COMMON), argument],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "in the environment instead" in result.stderr


def test_launchers_have_valid_shell_syntax():
    for path in [*(ROOT / "scripts/slime").glob("*.sh"), *(ROOT / "scripts/eval").glob("*.sh")]:
        subprocess.run(["bash", "-n", str(path)], check=True, capture_output=True, text=True)


@pytest.fixture
def fake_ray_launch(launch_env, tmp_path):
    """Capture complete launcher commands without importing Ray, torch, or Slime."""
    env, project = launch_env
    binary_dir = tmp_path / "bin"
    binary_dir.mkdir()
    capture = tmp_path / "ray.jsonl"
    python = binary_dir / "python"
    python.write_text(f"#!{sys.executable}\n" + "import json, os, sys\n"
                      "if sys.argv[1:3] == ['-m', 'ray.scripts.scripts']:\n"
                      "    with open(os.environ['RAY_CAPTURE'], 'a') as f: f.write(json.dumps(sys.argv[3:]) + '\\n')\n"
                      f"else: os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])\n")
    python.chmod(0o755)
    (project / "configs/megatron.yaml").write_text(
        "megatron:\n  - role: actor\n    overrides: {}\n  - role: critic\n"
        "    overrides:\n      save: __RUN_DIR__/critic\n      load: __RUN_DIR__/critic\n"
        "      lr_warmup_iters: 4\n")
    env.update(PATH=f"{binary_dir}:{env['PATH']}", RAY_CAPTURE=str(capture),
               TRITON_CACHE_DIR=str(tmp_path / "cache"), MEGATRON_CONFIG="configs/megatron.yaml",
               EXPERIMENT_NAME="launcher-test", NGPUS_PER_NODE="8", PYTHON_BIN=str(python))

    def launch(name, *arguments):
        result = subprocess.run(["bash", str(ROOT / "scripts/slime" / name), *arguments], env=env,
                                capture_output=True, text=True)
        calls = [json.loads(line) for line in capture.read_text().splitlines()] if capture.exists() else []
        return result, calls
    return launch, env, project


def _option(arguments, name):
    for index in range(len(arguments) - 1, -1, -1):
        if arguments[index] == name:
            return arguments[index + 1]
        if arguments[index].startswith(name + "="):
            return arguments[index].split("=", 1)[1]
    raise AssertionError(f"Missing {name} in {arguments}")


@pytest.mark.parametrize("name", ["run_grpo.sh", "run_ppo.sh"])
def test_stale_training_export_is_rejected_before_ray_or_cache_setup(fake_ray_launch, name):
    launch, env, project = fake_ray_launch
    dataset = project / "bundle/train.jsonl"
    row = json.loads(dataset.read_text())
    row["metadata"]["qualification"].pop("policy_version")
    dataset.write_text(json.dumps(row) + "\n")
    result, calls = launch(name)
    assert result.returncode != 0
    assert "unsupported successful qualification policy" in result.stderr
    assert "scripts/process_data.sh" in result.stderr
    assert not calls and not Path(env["TRITON_CACHE_DIR"]).exists()


@pytest.mark.parametrize("name", ["run_grpo.sh", "run_ppo.sh"])
def test_complete_launch_uses_effective_lengths_shared_paths_and_gpu_count(fake_ray_launch, name):
    launch, env, project = fake_ray_launch
    result, calls = launch(name, "--rollout-max-context-len=32768", "--rollout-max-response-len", "8192")
    assert result.returncode == 0, result.stderr
    assert [call[:1] for call in calls] == [["start"], ["job"]]
    assert _option(calls[0], "--num-gpus") == "8"
    submit = calls[1]
    args = submit[submit.index("--") + 3:]
    assert _option(args, "--actor-num-gpus-per-node") == "8"
    assert _option(args, "--num-gpus-per-node") == "8"
    assert _option(args, "--rollout-max-prompt-len") == "24576"
    assert _option(args, "--eval-max-context-len") == "32768"
    assert _option(args, "--eval-max-response-len") == "8192"
    runtime = json.loads(_option(submit, "--runtime-env-json"))
    assert runtime["env_vars"]["TOOLAGENT_ROOT"] == str(project / "bundle")
    if name == "run_ppo.sh":
        import yaml
        roles = yaml.safe_load(Path(_option(args, "--megatron-config-path")).read_text())
        actor_save = _option(args, "--save")
        assert roles["megatron"][1]["overrides"]["save"] == actor_save + "/critic"
        assert roles["megatron"][1]["overrides"]["load"] == actor_save + "/critic"
    else:
        assert _option(args, "--dynamic-sampling-filter-path") == "src.rollout.slime.reward_post_process.check_reward_nonzero_std"


@pytest.mark.parametrize("name", ["run_grpo.sh", "run_ppo.sh"])
def test_default_launch_uses_128k_context_16k_output_and_mixed_precision(fake_ray_launch, name):
    launch, _, _ = fake_ray_launch
    result, calls = launch(name)
    assert result.returncode == 0, result.stderr
    args = calls[1][calls[1].index("--") + 3:]
    for option in ("--rollout-max-context-len", "--eval-max-context-len"):
        assert _option(args, option) == "131072"
    for option in ("--rollout-max-response-len", "--eval-max-response-len"):
        assert _option(args, option) == "16384"
    assert _option(args, "--rollout-max-prompt-len") == "114688"
    assert _option(args, "--context-parallel-size") == "4"
    assert _option(args, "--max-tokens-per-gpu") == "32768"
    assert "--bf16" in args and "--fp32-lm-head" in args
    assert _option(args, "--custom-advantage-function-path") == "src.rollout.slime.advantage.compute_advantages"
    if name == "run_grpo.sh":
        for option, expected in {
            "--lr": "5e-6", "--lr-warmup-iters": "10", "--num-rollout": "20",
            "--save-interval": "10", "--eval-interval": "5",
            "--rollout-batch-size": "64", "--n-samples-per-prompt": "8", "--global-batch-size": "256",
            "--kl-loss-coef": "0.01", "--clip-grad": "1.0", "--eps-clip": "0.2", "--eps-clip-high": "0.2",
            "--rollout-temperature": "1.0", "--rollout-top-p": "1.0", "--entropy-coef": "0.0",
        }.items():
            assert args.count(option) == 1
            assert _option(args, option) == expected
        assert "--num-epoch" not in args
        assert "--disable-grpo-std-normalization" in args


@pytest.mark.parametrize("name,arguments,expected", [
    ("run_grpo.sh", ["--tensor-model-parallel-size", "8"], "TP*CP*PP"),
    ("run_grpo.sh", ["--rollout-max-context-len=131073"], "exceeds CP_SIZE"),
    ("run_ppo.sh", ["--num-critic-only-steps=1"], "critic warmup"),
    ("run_ppo.sh", ["--num-steps-per-rollout=3"], "must divide"),
    ("run_ppo.sh", ["--num-steps-per-rollout=4"], "global_batch_size must match"),
    ("run_ppo.sh", ["--rollout-max-prompt-len=131072"], "max_prompt_length"),
    ("run_grpo.sh", ["--fp16"], "BF16"),
])
def test_invalid_forwarded_settings_fail_before_ray_or_disk_setup(fake_ray_launch, name, arguments, expected):
    launch, env, project = fake_ray_launch
    result, calls = launch(name, *arguments)
    assert result.returncode != 0
    assert expected in result.stderr
    assert calls == []
    assert not Path(env["TRITON_CACHE_DIR"]).exists()
    assert not (project / "slime_checkpoints").exists()


def test_benchmark_yaml_paths_propagate_and_are_excluded_from_ray_upload(launch_env):
    env, project = launch_env
    benchmark = project / "my benchmark"
    (benchmark / "automationbench").mkdir(parents=True)
    (benchmark / "automationbench/runner.py").touch()
    python = project / "eval venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    worker = project / "src/eval/automationbench/worker.py"
    worker.parent.mkdir(parents=True)
    worker.write_text("import sys\nassert not sys.stdin.read()\n")
    (project / "configs/slime.yaml").write_text(
        "eval_dataset: automationbench\n"
        f"eval_automationbench_root: {json.dumps(str(benchmark))}\n"
        f"eval_python: {json.dumps(str(python))}\n")
    shell = """set -euo pipefail
source "$1"
validate_evaluation
SLIME_PYTHONPATH="$PROJECT_DIR:$SLIME_DIR:$MEGATRON_LM_DIR"
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard" TRITON_CACHE_DIR="$PROJECT_DIR/cache"
make_runtime_env
"""
    result = subprocess.run(["bash", "-c", shell, "test", str(COMMON)], env=env,
                            capture_output=True, text=True, check=True)
    runtime = json.loads(result.stdout)
    assert runtime["env_vars"]["AUTOMATIONBENCH_ROOT"] == str(benchmark)
    assert runtime["env_vars"]["TOOLAGENT_EVAL_PYTHON"] == str(python)
    assert {"/my benchmark", "/eval venv"} <= set(runtime["excludes"])


@pytest.mark.parametrize("timeout", ["0", "-1", ".nan", ".inf"])
def test_shared_preflight_keeps_invalid_timeout_guard(launch_env, timeout):
    env, project = launch_env
    benchmark = project / "benchmark"
    (benchmark / "automationbench").mkdir(parents=True)
    (benchmark / "automationbench/runner.py").touch()
    (project / "configs/slime.yaml").write_text(
        "eval_dataset: automationbench\n"
        f"eval_worker_timeout: {timeout}\n")
    env.update(AUTOMATIONBENCH_ROOT=str(benchmark), TOOLAGENT_EVAL_PYTHON=sys.executable)
    result = subprocess.run(["bash", "-c", 'set -euo pipefail; source "$1"; validate_evaluation',
                             "test", str(COMMON)], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "eval_worker_timeout must be finite and positive" in result.stderr


def test_checkpoint_conversion_uses_project_relative_paths_and_reference_destination(launch_env, tmp_path):
    env, project = launch_env
    (project / "slime/tools").mkdir()
    (project / "slime/tools/convert_hf_to_torch_dist.py").touch()
    binary_dir = tmp_path / "converter-bin"
    binary_dir.mkdir()
    capture = tmp_path / "converter.json"
    python = binary_dir / "python"
    python.write_text(f"#!{sys.executable}\n" + "import json, os, sys\n"
                     "assert sys.argv[1:3] == ['-m', 'torch.distributed.run']\n"
                     "with open(os.environ['CONVERSION_CAPTURE'], 'w') as f: json.dump({'args': sys.argv[3:], 'cwd': os.getcwd()}, f)\n")
    python.chmod(0o755)
    env.update(REF_LOAD="reference output", CONVERSION_CAPTURE=str(capture), PYTHON_BIN=str(python))
    result = subprocess.run(["bash", str(ROOT / "scripts/slime/convert_ckpt.sh")], env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    command = json.loads(capture.read_text())
    assert command["cwd"] == str(project / "slime")
    assert _option(command["args"], "--hf-checkpoint") == str(project / "model")
    assert _option(command["args"], "--save") == str(project / "reference output")


@pytest.mark.parametrize("role_override,expected", [
    ("megatron:\n  - role: actor\n    overrides:\n      save: /tmp/shared-checkpoint\n"
     "  - role: critic\n    overrides:\n      save: __RUN_DIR__/critic\n      load: __RUN_DIR__/critic\n", "Actor checkpoint overrides"),
    ("megatron:\n  - role: critic\n    overrides:\n      save: __RUN_DIR__\n      load: __RUN_DIR__/critic\n", "absolute child"),
    ("megatron:\n  - role: critic\n    overrides:\n      save: __RUN_DIR__/../other-run/critic\n      load: __RUN_DIR__/critic\n", "absolute child"),
])
def test_ppo_checkpoint_roles_cannot_overwrite_actor_or_other_runs(fake_ray_launch, role_override, expected):
    launch, _, project = fake_ray_launch
    (project / "configs/megatron.yaml").write_text(role_override)
    result, calls = launch("run_ppo.sh")
    assert result.returncode != 0
    assert expected in result.stderr
    assert calls == []
    assert not (project / "slime_checkpoints").exists()


def test_runtime_activation_keeps_compiler_and_library_settings(launch_env, tmp_path):
    env, _ = launch_env
    activation = tmp_path / "activate.sh"
    activation.write_text("export CC=test-gcc CXX=test-g++ CUDA_HOME=/test/cuda\nexport LD_LIBRARY_PATH=/test/lib CPATH=/test/include\n")
    env["SLIME_ACTIVATE_SCRIPT"] = str(activation)
    shell = '''set -euo pipefail
module() { echo unexpected-module-load >&2; return 1; }
source "$1"
experiment_name=test TRITON_CACHE_DIR="$PROJECT_DIR/cache"
prepare_launch
export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard"
make_runtime_env
'''
    result = subprocess.run(["bash", "-c", shell, "config-test", str(COMMON)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "unexpected-module-load" not in result.stderr
    runtime = json.loads(result.stdout)["env_vars"]
    assert runtime["CC"] == "test-gcc"
    assert runtime["CXX"] == "test-g++"
    assert runtime["CUDA_HOME"] == "/test/cuda"
    assert runtime["LD_LIBRARY_PATH"] == "/test/lib"
    assert runtime["CPATH"] == "/test/include"


def test_missing_runtime_activation_fails_before_launch(launch_env):
    env, project = launch_env
    env["SLIME_ACTIVATE_SCRIPT"] = str(project / "missing-runtime.sh")
    result = subprocess.run(["bash", "-c", 'set -euo pipefail; source "$1"', "config-test", str(COMMON)],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "runtime activation script not found" in result.stderr
    assert not (project / "slime_checkpoints").exists()


def test_ppo_render_substitutes_every_run_dir_placeholder(fake_ray_launch):
    import yaml

    launch, _, project = fake_ray_launch
    (project / "configs/megatron.yaml").write_text(
        "megatron:\n  - role: critic\n    overrides:\n      save: __RUN_DIR__/critic\n      load: __RUN_DIR__/critic\n"
        "      tensorboard_dir: __RUN_DIR__/critic_tb\n      lr_warmup_iters: 4\n")
    result, calls = launch("run_ppo.sh")
    assert result.returncode == 0, result.stderr
    args = calls[1][calls[1].index("--") + 3:]
    critic = yaml.safe_load(Path(_option(args, "--megatron-config-path")).read_text())["megatron"][0]["overrides"]
    assert critic["tensorboard_dir"] == _option(args, "--save") + "/critic_tb"
