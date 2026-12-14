"""Shell contracts only: never import Swift/torch, install packages, or use GPUs."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts/ms-swift/run_sft.sh"
SETUP = ROOT / "scripts/ms-swift/setup_swift.sh"
LEGACY = "{%- set args_value = args_value | tojson | safe if args_value is mapping or (args_value is sequence and args_value is not string) else args_value | string %}"


@pytest.fixture
def launch(tmp_path):
    # Copy into an isolated checkout to test root discovery from any caller cwd.
    project = tmp_path / 'project with "quotes"'
    scripts = project / "scripts/ms-swift"
    scripts.mkdir(parents=True)
    script = scripts / "run_sft.sh"
    script.write_text(LAUNCHER.read_text())
    model = project / "model with spaces"
    model.mkdir()
    (model / "config.json").write_text('{}\n')
    dataset = project / "data/sft/toolagent.jsonl"
    dataset.parent.mkdir(parents=True)
    dataset.write_text('{"messages": []}\n')
    capture = tmp_path / "calls.jsonl"
    python = tmp_path / "stub python"
    python.write_text("#!/usr/bin/env python3\n" + '''import json, os, sys
args = sys.argv[1:]
record = {"args": args, "cwd": os.getcwd(), "env": dict(os.environ)}
with open(os.environ["STUB_CAPTURE"], "a") as out:
    out.write(json.dumps(record) + "\\n")
if args[:2] == ["-m", "torch.distributed.run"]:
    raise SystemExit(int(os.environ.get("STUB_LIVE_EXIT", "0")))
raise SystemExit("unexpected interpreter invocation: " + repr(args))
''')
    python.chmod(0o755)
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ}
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
    env.update(PYTHON_BIN=str(python), MODEL_PATH="model with spaces", DRY_RUN="1",
               STUB_CAPTURE=str(capture), PYTHONDONTWRITEBYTECODE="1")

    def invoke(**overrides):
        values = {**env, **overrides}
        return subprocess.run(["bash", str(script)], cwd=tmp_path, env=values,
                              capture_output=True, text=True)

    def calls():
        return [json.loads(line) for line in capture.read_text().splitlines()] if capture.exists() else []

    return invoke, calls, env, project


def dry_args(result):
    line = next(line for line in result.stdout.splitlines() if line.startswith("DRY_RUN command:"))
    return shlex.split(line.partition(":")[2])


def option(args, name):
    return args[args.index(name) + 1]


@pytest.mark.parametrize("size, sp, micro, acc, ds", [
    ("2", "2", "4", "4", "zero2"), ("4", "2", "2", "8", "zero2"),
    ("9", "4", "1", "32", "zero3"),
])
def test_original_layout_and_dry_run_without_python_invocation(launch, size, sp, micro, acc, ds):
    invoke, calls, env, project = launch
    before = {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}
    result = invoke(MODEL_SIZE=size)
    assert result.returncode == 0, result.stderr
    assert "GBS=64" in result.stdout
    assert calls() == []  # No training, preparation, template checks, or installs.
    args = dry_args(result)
    assert args[:4] == [env["PYTHON_BIN"], "-m", "torch.distributed.run", "--standalone"]
    assert option(args, "--module") == "swift.cli.sft"
    assert option(args, "--sequence_parallel_size") == sp
    assert option(args, "--per_device_train_batch_size") == micro
    assert option(args, "--gradient_accumulation_steps") == acc
    assert option(args, "--deepspeed") == ds
    assert option(args, "--max_length") == "65536"
    assert option(args, "--truncation_strategy") == "delete"
    assert {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()} == before


def test_sp_one_override_preserves_global_batch(launch):
    result = launch[0](SP="1", ACC="8")
    assert result.returncode == 0, result.stderr
    assert "SP=1 DP=8 micro=1 accumulation=8 GBS=64" in result.stdout
    assert option(dry_args(result), "--sequence_parallel_size") == "1"


def test_positional_arguments_cannot_override_native_configuration(launch):
    _, calls, env, project = launch
    result = subprocess.run(["bash", str(project / "scripts/ms-swift/run_sft.sh"), "--model", "other"],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "not positional arguments" in result.stderr
    assert calls() == []


def test_native_numeric_loss_and_optimizations(launch):
    result = launch[0]()
    assert result.returncode == 0, result.stderr
    args = dry_args(result)
    expected = {
        "--model_type": "qwen3_5", "--load_args": "false", "--lazy_tokenize": "false", "--template": "qwen3_5", "--agent_template": "qwen3_5", "--template_backend": "swift",
        "--preserve_thinking": "true", "--add_non_thinking_prefix": "false",
        "--disable_ignore_empty_think": "true", "--loss_scale": "default",
        "--is_binary_loss_scale": "false", "--use_liger_kernel": "false",
        "--use_logits_to_keep": "false", "--tuner_type": "full", "--freeze_llm": "false",
        "--freeze_vit": "true", "--freeze_aligner": "true", "--padding_free": "true",
        "--attn_impl": "flash_attention_2", "--gradient_checkpointing": "true",
        "--load_from_cache_file": "false", "--torch_dtype": "bfloat16", "--trust_remote_plugins": "false",
    }
    for flag, value in expected.items():
        assert option(args, flag) == value
    assert "--external_plugins" not in args
    assert "--custom_register_path" not in args


def test_all_environment_overrides_and_single_node_live_entry(launch):
    invoke, calls, env, project = launch
    custom_data = project / "training input.jsonl"
    custom_data.write_text('{"messages": []}\n')
    settings = dict(DRY_RUN="0", MODEL_SIZE="2", NGPUS="4", SP="2", MICRO_BATCH_SIZE="2", ACC="8",
                    GBS="32", CUTOFF_LEN="2048", CUDA_VISIBLE_DEVICES="7,5,3,1",
                    TRAIN_FILE=str(custom_data), OUTPUT_DIR="output with spaces", EXPERIMENT_NAME="test",
                    DEEPSPEED="zero3", TRUNCATION_STRATEGY="left", NUM_TRAIN_EPOCHS="2",
                    LEARNING_RATE="2e-5", WARMUP_RATIO="0.1", MAX_GRAD_NORM="0.5", LOGGING_STEPS="2",
                    SAVE_STEPS="7", SAVE_TOTAL_LIMIT="1", DATASET_NUM_PROC="2", DATALOADER_NUM_WORKERS="0",
                    REPORT_TO="none", LOGGING_DIR="log with spaces", HF_HUB_OFFLINE="0",
                    PYTORCH_ALLOC_CONF="test", PYTORCH_CUDA_ALLOC_CONF="other", CELOSS_PARALLEL_SIZE="1024",
                    NNODES="3", NODE_RANK="2", NPROC_PER_NODE="99", RDZV_BACKEND="etcd",
                    RDZV_ENDPOINT="bad:123", RDZV_ID="bad", MASTER_ADDR="bad", MASTER_PORT="bad",
                    PET_RDZV_BACKEND="bad", PET_RDZV_ENDPOINT="bad", PET_RDZV_ID="bad", PET_RDZV_CONF="bad",
                    TORCHELASTIC_RUN_ID="bad", SWIFT_TRUST_REMOTE_PLUGINS="1",
                    RANK="55", LOCAL_RANK="55", WORLD_SIZE="66", PYTHON_EXEC="/wrong/python",
                    PET_NO_PYTHON="1", PET_RUN_PATH="1", PET_MODULE="0")
    result = invoke(**settings)
    assert result.returncode == 0, result.stderr
    train, = calls()
    assert train["args"][:3] == ["-m", "torch.distributed.run", "--standalone"]
    expected = {
        "--nnodes": "1", "--node_rank": "0", "--nproc_per_node": "4", "--module": "swift.cli.sft",
        "--model": "model with spaces", "--dataset": str(custom_data), "--output_dir": "output with spaces",
        "--sequence_parallel_size": "2", "--per_device_train_batch_size": "2",
        "--gradient_accumulation_steps": "8", "--max_length": "2048", "--deepspeed": "zero3",
        "--truncation_strategy": "left", "--num_train_epochs": "2", "--learning_rate": "2e-5",
        "--warmup_ratio": "0.1", "--max_grad_norm": "0.5", "--logging_steps": "2", "--save_steps": "7",
        "--save_total_limit": "1", "--dataset_num_proc": "2", "--dataloader_num_workers": "0",
        "--report_to": "none", "--logging_dir": "log with spaces",
    }
    for flag, value in expected.items():
        assert option(train["args"], flag) == value
    runtime = train["env"]
    assert (runtime["NNODES"], runtime["NODE_RANK"], runtime["NPROC_PER_NODE"]) == ("1", "0", "4")
    assert runtime["CUDA_VISIBLE_DEVICES"] == "7,5,3,1"
    assert runtime["CELOSS_PARALLEL_SIZE"] == "1024"
    assert runtime["SWIFT_TRUST_REMOTE_PLUGINS"] == "0"
    assert runtime["PYTHONDONTWRITEBYTECODE"] == "1"
    assert "PYTHONPATH" not in runtime  # No project imports are needed by native Swift.
    assert option(train["args"], "--trust_remote_plugins") == "false"
    assert runtime["HF_HUB_OFFLINE"] == "0"
    assert runtime["PYTORCH_ALLOC_CONF"] == "test"
    assert runtime["PYTORCH_CUDA_ALLOC_CONF"] == "other"
    for name in ("RDZV_BACKEND", "RDZV_ENDPOINT", "RDZV_ID", "MASTER_ADDR", "MASTER_PORT", "RANK", "LOCAL_RANK", "WORLD_SIZE",
                 "PET_RDZV_BACKEND", "PET_RDZV_ENDPOINT", "PET_RDZV_ID", "PET_RDZV_CONF", "TORCHELASTIC_RUN_ID",
                 "PYTHON_EXEC", "PET_NO_PYTHON", "PET_RUN_PATH", "PET_MODULE"):
        assert name not in runtime
    assert train["cwd"] == str(project)
    assert not (project / "output with spaces").exists()


@pytest.mark.parametrize("overrides, message", [
    ({"MODEL_FAMILY": "qwen3"}, "unsupported MODEL_FAMILY"),
    ({"MODEL_SIZE": "8"}, "unsupported MODEL_SIZE"),
    ({"DRY_RUN": "true"}, "DRY_RUN must be 0 or 1"),
    ({"DRY_RUN": ""}, "DRY_RUN must be 0 or 1"),
    ({"SP": "0"}, "SP must be an integer"),
    ({"GBS": "9999999999999999999999"}, "GBS must be an integer"),
    ({"NGPUS": "0"}, "NGPUS_PER_NODE must be an integer"),
    ({"NGPUS": "08"}, "NGPUS_PER_NODE must be an integer"),
    ({"SP": "3"}, "must be divisible by SP"),
    ({"MICRO_BATCH_SIZE": "-1"}, "MICRO_BATCH_SIZE must be an integer"),
    ({"ACC": "1.5"}, "GRADIENT_ACCUMULATION_STEPS must be an integer"),
    ({"GBS": "32"}, "differs from NGPUS/SP"),
    ({"MAX_LENGTH": "1000000"}, "MAX_LENGTH must be an integer"),
    ({"CUDA_VISIBLE_DEVICES": "0,1"}, "count must equal"),
    ({"CUDA_VISIBLE_DEVICES": "0,1,2,3,4,5,6,6"}, "duplicate GPU ID"),
    ({"CUDA_VISIBLE_DEVICES": "0, 1,2,3,4,5,6,7"}, "distinct numeric GPU IDs"),
    ({"CUDA_VISIBLE_DEVICES": ""}, "distinct numeric GPU IDs"),
    ({"MODEL_PATH": "missing"}, "model directory/config.json not found"),
    ({"TRAIN_FILE": "missing.jsonl"}, "training file missing"),
    ({"PYTHON_BIN": "/nonexistent/python"}, "PYTHON_BIN not found"),
    ({"TRUNCATION_STRATEGY": "truncate"}, "invalid TRUNCATION_STRATEGY"),
    ({"TRUNCATION_STRATEGY": "split"}, "chat SFT supports delete, left, right"),
])
def test_invalid_configuration_fails_before_python_invocation(launch, overrides, message):
    result = launch[0](**overrides)
    assert result.returncode != 0
    assert message in result.stderr
    assert launch[1]() == []


@pytest.mark.parametrize("short, long, value", [
    ("NGPUS", "NGPUS_PER_NODE", "8"), ("SP", "SEQUENCE_PARALLEL_SIZE", "4"),
    ("MICRO_BATCH_SIZE", "PER_DEVICE_TRAIN_BATCH_SIZE", "1"),
    ("ACC", "GRADIENT_ACCUMULATION_STEPS", "32"),
    ("GBS", "GLOBAL_BATCH_SIZE", "64"), ("CUTOFF_LEN", "MAX_LENGTH", "65536"),
    ("TRAIN_FILES", "TRAIN_FILE", "data/sft/toolagent.jsonl"),
])
def test_aliases_accept_agreement_and_reject_conflict(launch, short, long, value):
    invoke, calls, _, _ = launch
    assert invoke(**{short: value, long: value}).returncode == 0
    assert calls() == []
    failed = invoke(**{short: "9", long: value})
    assert failed.returncode != 0
    assert "conflicts with" in failed.stderr
    assert calls() == []


@pytest.mark.parametrize("mode", ["0", "1"], ids=["live-stub", "dry-run"])
@pytest.mark.parametrize("name", ["chat_template.jinja", "tokenizer_config.json", "processor_config.json",
                                  "chat_templates/tool_use.jinja"])
def test_native_launcher_accepts_unpatched_assets_without_preparation(launch, mode, name):
    invoke, calls, _, project = launch
    asset = project / "model with spaces" / name
    asset.parent.mkdir(parents=True, exist_ok=True)
    asset.write_text(json.dumps({"chat_template": LEGACY}) if name.endswith(".json") else LEGACY)
    before = {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()}
    # The isolated checkout contains no preparation or patch modules. The stub
    # rejects every interpreter invocation other than the native training entry.
    result = invoke(DRY_RUN=mode)
    assert result.returncode == 0, result.stderr
    if mode == "1":
        assert calls() == []
        args = dry_args(result)
    else:
        train, = calls()
        args = train["args"]
        assert args[:2] == ["-m", "torch.distributed.run"]
    assert option(args, "--template_backend") == "swift"
    assert {p.relative_to(project): p.read_bytes() for p in project.rglob("*") if p.is_file()} == before


def test_live_entry_preserves_failure_status(launch):
    result = launch[0](DRY_RUN="0", STUB_LIVE_EXIT="31")
    assert result.returncode == 31
    assert len(launch[1]()) == 1


@pytest.mark.parametrize("missing", ["config", "empty_data"])
def test_model_config_and_nonempty_data_are_required(launch, missing):
    invoke, calls, _, project = launch
    if missing == "config":
        # Use a separate empty model directory, not delete any fixture/model file.
        (project / "empty_model").mkdir()
        result = invoke(MODEL_PATH="empty_model")
    else:
        (project / "empty.jsonl").touch()
        result = invoke(TRAIN_FILE="empty.jsonl")
    assert result.returncode != 0
    assert calls() == []


def test_source_scope_release_and_bash_syntax():
    source = LAUNCHER.read_text()
    setup = SETUP.read_text()
    assert "<<" not in source.replace('<<<', '')  # No embedded Python/heredoc.
    for forbidden in ("external_plugins", "toolagent_plugin", "patch_chat_template", "prepare_swift",
                      "pip install", "module load", "rm -", "mkdir", "llamafactory"):
        assert forbidden not in source
    assert '"ms-swift==4.6.2"' in setup
    assert '"transformers>=5.9.0,<5.27.0"' in setup
    assert "pip install ms-swift -U" not in setup
    assert " -U" not in setup
    assert "liger" not in setup.lower()
    assert "vllm" not in setup.lower()
    assert '"$PYTHON_BIN" -m swift.cli.sft --help' in setup
    for script in (LAUNCHER, SETUP):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


def test_hard_train_files_alias_remains_one_quoted_dataset_argument(launch):
    invoke, calls, _, project = launch
    dataset = project / "training data with spaces.jsonl"
    dataset.write_text('{"messages": []}\n')
    result = invoke(TRAIN_FILES=str(dataset))
    assert result.returncode == 0, result.stderr
    assert option(dry_args(result), "--dataset") == str(dataset)
    assert calls() == []
