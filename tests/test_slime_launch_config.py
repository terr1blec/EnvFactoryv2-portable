"""Read-only launcher configuration checks: never start Ray, SGLang or training."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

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
    (project / "slime/scripts/models/qwen3.5-4B.sh").write_text((ROOT / "slime/scripts/models/qwen3.5-4B.sh").read_text())
    env = {name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ}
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
    assert runtime["env_vars"]["AB_VERSION"] == "1.5"
    assert runtime["env_vars"]["AUTOMATIONBENCH_ROOT"] == str(project.parent / "AutomationBench-1.5")
    assert runtime["env_vars"]["TOOLAGENT_EVAL_PYTHON"] == str(project.parent / "AutomationBench-1.5/.venv/bin/python")
    assert {"/task", "/tasks", "/data_v*", "/artifacts", "/data", "/envs", "/benchmarks",
            "/tasks_*", "/tasks_minimal", "/tasks_new", "/tasks_new_minimal", "/envs_verified", "/envs_*"} <= set(runtime["excludes"])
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


def test_default_training_dataset_is_portable_bundle(launch_env):
    env, project = launch_env
    env.pop("TRAIN_FILE")
    dataset = project / "data/slime_rl/train.jsonl"
    dataset.parent.mkdir(parents=True)
    dataset.touch()
    result = subprocess.run(
        ["bash", "-c", 'set -eu; source "$1"; printf "%s\\n%s" "$train_files" "$TOOLAGENT_ROOT"',
         "config-test", str(COMMON)],
        env=env, capture_output=True, text=True, check=True,
    )
    assert result.stdout.splitlines() == [str(dataset), str(dataset.parent)]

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


def _fake_gcs(env, project, state):
    """Exercise the real readiness script against a local GCS stand-in, never Ray."""
    modules = project / "fake_gcs"
    for package in ("ray", "ray/_private", "ray/dashboard"):
        directory = modules / package
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "__init__.py").touch()
    (modules / "ray/_private/ray_constants.py").write_text(
        "KV_HEAD_NODE_ID_KEY=b'head'\nKV_NAMESPACE_JOB=b'job'\nKV_NAMESPACE_DASHBOARD=b'dashboard'\n")
    (modules / "ray/dashboard/consts.py").write_text("DASHBOARD_AGENT_ADDR_NODE_ID_PREFIX='agent:'\n")
    (modules / "ray/_raylet.py").write_text('''import json, os
class GcsClient:
    def __init__(self, address):
        print('TEST_GCS_ADDRESS=' + address, flush=True)
    def internal_kv_get(self, key, *, namespace, timeout):
        assert timeout > 0
        if os.environ['FAKE_GCS_STATE'] == 'rpc_error':
            raise RuntimeError('review-gcs-unavailable')
        if key == b'head':
            assert namespace == b'job'
            return b'review-head'
        assert key == b'agent:review-head' and namespace == b'dashboard'
        if os.environ['FAKE_GCS_STATE'] == 'missing_agent':
            return None
        return json.dumps(['127.0.0.1', 60397, 60398]).encode()
''')
    env.update(PYTHONPATH=str(modules), FAKE_GCS_STATE=state,
               TOOLAGENT_RAY_GCS_PORT="60396", TOOLAGENT_RAY_DASHBOARD_PORT="60395",
               TOOLAGENT_RAY_AGENT_PORT="60397", TOOLAGENT_RAY_CLIENT_PORT="60394",
               TOOLAGENT_RAY_TEMP_DIR=str(project / "private ray"), TOOLAGENT_RAY_AGENT_WAIT_TIMEOUT="1")


@pytest.mark.parametrize("name", ["run_grpo.sh", "run_ppo.sh"])
def test_private_ray_ports_wait_for_agent_before_submission(fake_ray_launch, name):
    launch, env, project = fake_ray_launch
    _fake_gcs(env, project, "ready")
    env["MASTER_ADDR"] = "::1"
    result, calls = launch(name)
    assert result.returncode == 0, result.stderr
    assert [call[0] for call in calls] == ["start", "job"]
    assert _option(calls[0], "--port") == "60396"
    assert _option(calls[0], "--dashboard-port") == "60395"
    assert _option(calls[0], "--dashboard-agent-listen-port") == "60397"
    assert _option(calls[0], "--ray-client-server-port") == "60394"
    assert _option(calls[0], "--temp-dir") == env["TOOLAGENT_RAY_TEMP_DIR"]
    assert _option(calls[1], "--address") == "http://127.0.0.1:60395"
    assert "TEST_GCS_ADDRESS=[::1]:60396" in result.stdout
    assert "RAY_JOB_AGENT_READY" in result.stdout


@pytest.mark.parametrize("state,error", [
    ("missing_agent", "head job-agent registration did not complete"),
    ("rpc_error", "review-gcs-unavailable"),
])
def test_missing_private_ray_agent_fails_closed_with_private_diagnostics(fake_ray_launch, state, error):
    launch, env, project = fake_ray_launch
    _fake_gcs(env, project, state)
    logs = Path(env["TOOLAGENT_RAY_TEMP_DIR"]) / "session_latest/logs"
    logs.mkdir(parents=True)
    (logs / "dashboard_agent.err").write_text("review-private-agent-failure\n")
    result, calls = launch("run_grpo.sh")
    assert result.returncode != 0
    assert error in result.stderr
    assert [call[0] for call in calls] == ["start"]
    assert "review-private-agent-failure" in result.stdout


def _option(arguments, name):
    for index in range(len(arguments) - 1, -1, -1):
        if arguments[index] == name:
            return arguments[index + 1]
        if arguments[index].startswith(name + "="):
            return arguments[index].split("=", 1)[1]
    raise AssertionError(f"Missing {name} in {arguments}")


def test_default_bench_eval_config_preserves_training():
    cfg = yaml.safe_load((ROOT / "configs/slime/slime_config.yaml").read_text())
    assert dict(eval_dataset="automationbench", eval_automationbench_version="1.5",
                eval_tool_mode="limited_zapier", n_samples_per_eval_prompt=5,
                eval_temperature=1., eval_top_p=.95, eval_top_k=20, eval_min_p=0.,
                eval_presence_penalty=1.5, eval_repetition_penalty=1.,
                eval_max_interaction_turns=50, eval_max_concurrent=64,
                reward_success_bonus=0., reward_use_shaped=True, reward_step_mode="off",
                reward_preserve_truncated_partial=False, reward_truncation_penalty=.05,
                reward_length_penalty_per_call=0., reward_format_penalty_per_call=.05,
                reward_repetition_penalty_per_call=.02, reward_repetition_min_repeats=3,
                reward_format_penalty_max=.1, reward_repetition_penalty_max=.1,
                reward_format_token_weight_max=1., reward_repetition_token_weight_max=1.).items() <= cfg.items()


@pytest.mark.parametrize("key,value", [
    ("eval_automationbench_version", "1.1"), ("eval_min_p", -1), ("eval_presence_penalty", 3),
    ("eval_repetition_penalty", 0), ("n_samples_per_eval_prompt", 1.2), ("n_samples_per_eval_prompt", 0),
])
def test_eval_config_is_validated_before_ray(fake_ray_launch, key, value):
    launch, _, project = fake_ray_launch
    (project / "configs/slime.yaml").write_text(yaml.safe_dump({key: value}))
    result, calls = launch("run_grpo.sh")
    assert result.returncode != 0 and not calls
    assert key in result.stderr


@pytest.mark.parametrize("launcher", ["run_grpo.sh", "run_ppo.sh"])
@pytest.mark.parametrize("version_env,flags,expected", [
    ({}, [], "1.0"),
    ({"AB_VERSION": "1.5"}, [], "1.5"),
    ({"AB_VERSION": "1.5"}, ["--version", "1.0"], "1.0"),
    ({"AB_VERSION": "1.0"}, ["--version=1.5"], "1.5"),
])
def test_training_release_reaches_ray_without_leaking_flags(fake_ray_launch, launcher, version_env, flags, expected):
    launch, env, project = fake_ray_launch
    env.update(version_env)
    (project / "configs/slime.yaml").write_text("eval_dataset: bfcl_v3\neval_automationbench_version: '1.0'\n")
    result, calls = launch(launcher, *flags, "--eval-interval", "17")
    assert result.returncode == 0, result.stderr
    submit = calls[-1]
    runtime = json.loads(_option(submit, "--runtime-env-json"))["env_vars"]
    assert runtime["AB_VERSION"] == expected
    directory = "AutomationBench" if expected == "1.0" else "AutomationBench-1.5"
    assert runtime["AUTOMATIONBENCH_ROOT"] == str(project.parent / directory)
    assert submit[-2:] == ["--eval-interval", "17"]
    assert not any(arg.split("=")[0] == "--version" for arg in submit)


@pytest.mark.parametrize("size,env,cli,context,response", [
    ("4B", {}, [], 262144, 65536),
    ("9B", {}, [], 262144, 65536),
    ("4B", {}, ["--sglang-context-length=131072"], 131072, 65536),
    ("4B", {"EVAL_MAX_CONTEXT_LENGTH": "64000", "EVAL_MAX_RESPONSE_LENGTH": "12000"}, [], 64000, 12000),
])
def test_grpo_eval_limits(fake_ray_launch, size, env, cli, context, response):
    launch, environment, project = fake_ray_launch
    environment.update(MODEL_SIZE=size, **env)
    (project / f"slime/scripts/models/qwen3.5-{size}.sh").touch()
    result, calls = launch("run_grpo.sh", *cli)
    assert result.returncode == 0, result.stderr
    assert _option(calls[-1], "--eval-interval") == "5"
    assert _option(calls[-1], "--eval-max-context-len") == str(context)
    assert _option(calls[-1], "--eval-max-response-len") == str(response)
    assert _option(calls[-1], "--rollout-max-context-len") == "131072"


@pytest.mark.parametrize("launcher", ["run_grpo.sh", "run_ppo.sh"])
@pytest.mark.parametrize("gpus", [4, 8])
@pytest.mark.parametrize("size,cp,tokens,engine", [
    ("4B", 4, 32768, 1),
    ("9B", 2, 65536, 2),
])
def test_dense_launch_topology_and_recipe(fake_ray_launch, launcher, gpus, size, cp, tokens, engine):
    launch, env, project = fake_ray_launch
    env.update(NGPUS_PER_NODE=str(gpus), MODEL_SIZE=size)
    script = Path(f"slime/scripts/models/qwen3.5-{size}.sh")
    (project / script).write_text((ROOT / script).read_text())
    result, calls = launch(launcher)
    assert result.returncode == 0, result.stderr
    start, submit = calls
    assert _option(start, "--num-gpus") == str(gpus)
    assert _option(submit, "--actor-num-gpus-per-node") == str(gpus)
    assert _option(submit, "--num-gpus-per-node") == str(gpus)
    assert _option(submit, "--context-parallel-size") == str(cp)
    assert int(_option(submit, "--tensor-model-parallel-size")) * cp == gpus
    assert _option(submit, "--max-tokens-per-gpu") == str(tokens)
    assert _option(submit, "--rollout-num-gpus-per-engine") == str(engine)
    grpo = launcher == "run_grpo.sh"
    fractions = ("0.75", "0.60") if grpo or gpus == 4 else ("0.60", "0.55")
    assert _option(submit, "--sglang-mem-fraction-static") == fractions[0 if size == "4B" else 1]
    assert ("--optimizer-cpu-offload" in submit) == (gpus == 4 or size == "4B")
    assert _option(submit, "--rollout-max-context-len") == "131072"
    assert _option(submit, "--rollout-max-response-len") == "32768"
    assert _option(submit, "--rollout-batch-size") == "64"
    assert _option(submit, "--n-samples-per-prompt") == ("8" if grpo else "4")
    assert _option(submit, "--global-batch-size") == ("256" if grpo else "128")
    assert ("--calculate-per-token-loss" in submit) == (not grpo)
    assert "--use-dynamic-batch-size" in submit
    assert _option(submit, "--lr") == ("2e-6" if grpo else "3e-6")
    assert _option(submit, "--lr-decay-style") == ("cosine" if grpo else "constant")
    assert _option(submit, "--lr-warmup-iters") == ("5" if grpo else "10")
    if grpo:
        assert _option(submit, "--min-lr") == "0.0"
        assert "--lr-decay-iters" not in submit  # Slime derives the horizon from the batch sizes.
        assert _option(submit, "--num-rollout") == "20"
        assert _option(submit, "--over-sampling-batch-size") == "64"
        assert _option(submit, "--rollout-temperature") == "1.0"
        assert _option(submit, "--rollout-top-p") == "0.95"
        assert _option(submit, "--rollout-top-k") == "20"
        assert "--disable-grpo-std-normalization" in submit
    assert _option(submit, "--kl-loss-coef") == "0.01"
    assert _option(submit, "--eval-interval") == ("5" if grpo else "10")
    assert _option(submit, "--eval-max-context-len") == ("262144" if grpo else "131072")
    assert _option(submit, "--eval-max-response-len") == ("65536" if grpo else "32768")


def test_grpo_overrides_keep_candidate_count_aligned(fake_ray_launch):
    launch, env, project = fake_ray_launch
    env.update(ACTOR_LR="1.5e-6", TRAIN_FILE="bundle/train_clean.jsonl")
    (project / env["TRAIN_FILE"]).touch()
    result, calls = launch("run_grpo.sh", "--rollout-batch-size=32")
    assert result.returncode == 0, result.stderr
    _, submit = calls
    assert _option(submit, "--prompt-data") == str(project / env["TRAIN_FILE"])
    assert _option(submit, "--lr") == "1.5e-6"
    assert _option(submit, "--rollout-batch-size") == _option(submit, "--over-sampling-batch-size") == "32"


def test_grpo_top_p_one_aligns_top_k_when_unspecified(fake_ray_launch):
    launch, _, _ = fake_ray_launch
    result, calls = launch("run_grpo.sh", "--rollout-top-p", "1.0")
    assert result.returncode == 0, result.stderr
    _, submit = calls
    assert _option(submit, "--rollout-top-p") == "1.0"
    assert _option(submit, "--rollout-top-k") == "-1"


def test_grpo_top_p_one_rejects_explicit_positive_top_k(fake_ray_launch):
    launch, _, _ = fake_ray_launch
    bad, bad_calls = launch("run_grpo.sh", "--rollout-top-p=1.0", "--rollout-top-k=20")
    assert bad.returncode != 0 and not bad_calls
    assert "disables Slime replay" in bad.stderr


def test_context_limit_from_hf_config(fake_ray_launch):
    launch, env, project = fake_ray_launch
    (project / "model/config.json").write_text('{"text_config": {"max_position_embeddings": 131072}}')
    env.update(EVAL_MAX_CONTEXT_LENGTH="262144")
    result, calls = launch("run_grpo.sh")
    assert result.returncode != 0 and not calls
    assert "exceeds SGLang context limit" in result.stderr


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
def test_launch_preserves_experiment_agent_port_submission_and_tensorboard(fake_ray_launch, name):
    launch, env, project = fake_ray_launch
    env.update(TOOLAGENT_RAY_AGENT_PORT="60397", TOOLAGENT_RAY_SUBMISSION_ID="test-restart",
               TENSORBOARD_DIR=str(project / "experiment/tensorboard"))
    result, calls = launch(name)
    assert result.returncode == 0, result.stderr
    assert _option(calls[0], "--dashboard-agent-listen-port") == "60397"
    assert _option(calls[1], "--submission-id") == "test-restart"
    runtime = json.loads(_option(calls[1], "--runtime-env-json"))
    assert runtime["env_vars"]["TENSORBOARD_DIR"] == env["TENSORBOARD_DIR"]




@pytest.mark.parametrize("name,arguments,expected", [
    ("run_grpo.sh", ["--version"], "--version requires"),
    ("run_ppo.sh", ["--version=1.1"], "eval_automationbench_version"),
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
    (worker.parent / "backend.py").write_text((ROOT / "src/eval/automationbench/backend.py").read_text())
    worker.write_text('''import json, sys
for line in sys.stdin:
    request = json.loads(line)
    print(json.dumps({"id": request["id"], "ok": True, "result": {"rows": []}}), flush=True)
''')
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
