import os
import shlex
import subprocess
from pathlib import Path

import pytest


LAUNCHER = Path(__file__).resolve().parents[1] / "scripts/sft/run_swift_hpc3.sh"


@pytest.mark.parametrize("gpus,overrides", [(4, {}), (8, {}), (8, {
    "SAVE_STRATEGY": "steps", "SAVE_STEPS": "25", "SAVE_TOTAL_LIMIT": "2",
    "SAVE_ONLY_MODEL": "false", "PER_DEVICE_TRAIN_BATCH_SIZE": "2",
    "GRADIENT_ACCUMULATION_STEPS": "8", "NUM_TRAIN_EPOCHS": "4",
    "LEARNING_RATE": "2e-5", "WARMUP_RATIO": "0.1", "WEIGHT_DECAY": "0.2",
}), (4, {"SAVE_STRATEGY": "steps"}), (4, {"MODEL_FAMILY": "qwen3"})])
def test_launcher_dry_run(tmp_path, gpus, overrides):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, status in [("module", 0), ("swift", 1)]:
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\nexit {status}\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    dataset = tmp_path / "train data.jsonl"
    dataset.touch()
    env = {
        "PATH": f"{bin_dir}:{os.defpath}", "USER": "tester", "DRY_RUN": "1",
        "SFT_PREFIX": str(tmp_path), "CONDA_PREFIX": str(tmp_path),
        "MODEL_PATH": str(tmp_path), "PROJECT_DIR": str(tmp_path),
        "NGPUS_PER_NODE": str(gpus), **overrides,
    }
    args = shlex.split(subprocess.check_output(["bash", str(LAUNCHER), str(dataset)], env=env, text=True))
    assert args[:4] == [f"NPROC_PER_NODE={gpus}", "CELOSS_PARALLEL_SIZE=2048", str(bin_dir / "swift"), "sft"]
    expected = {
        "per_device_train_batch_size": "1", "gradient_accumulation_steps": "16",
        "num_train_epochs": "3", "learning_rate": "1e-5", "warmup_ratio": "0.05",
        "weight_decay": "0.1", "save_strategy": "epoch", "save_total_limit": "3",
        "save_only_model": "true", "dataset": str(dataset),
    }
    guards = dict(load_args="false", preserve_thinking="true", add_non_thinking_prefix="false",
                  disable_ignore_empty_think="true", freeze_llm="false", freeze_vit="true", freeze_aligner="true")
    if overrides.get("MODEL_FAMILY") == "qwen3":
        assert all("--" + key not in args for key in guards)
        expected["agent_template"] = "hermes"
    else:
        expected.update(guards, agent_template="qwen3_5")
    if overrides.get("SAVE_STRATEGY") == "steps":
        expected["save_steps"] = "100"
    else:
        assert "--save_steps" not in args
    for option, default in expected.items():
        assert args[args.index("--" + option) + 1] == overrides.get(option.upper(), default)


def test_launcher_model_size_9_dry_run(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, status in [("module", 0), ("swift", 1)]:
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\nexit {status}\n")
        stub.chmod(0o755)
    (tmp_path / "config.json").write_text("{}")
    dataset = tmp_path / "train.jsonl"
    dataset.touch()
    env = {
        "PATH": f"{bin_dir}:{os.defpath}", "USER": "tester", "DRY_RUN": "1",
        "SFT_PREFIX": str(tmp_path), "CONDA_PREFIX": str(tmp_path),
        "MODEL_SIZE": "9", "MODEL_PATH": str(tmp_path), "PROJECT_DIR": str(tmp_path),
        "NGPUS_PER_NODE": "4",
    }
    args = shlex.split(subprocess.check_output(["bash", str(LAUNCHER), str(dataset)], env=env, text=True))
    assert args[args.index("--deepspeed") + 1] == "zero3"
    assert args[args.index("--sequence_parallel_size") + 1] == "4"
    assert args[args.index("--gradient_accumulation_steps") + 1] == "32"
