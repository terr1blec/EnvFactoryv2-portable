#!/usr/bin/env bash
# Shared paths and Ray packaging for the two ToolAgent training launchers.

die() { echo "$*" >&2; exit 1; }

PROJECT_DIR=$(cd "${PROJECT_DIR:-$(dirname "${BASH_SOURCE[0]}")/../..}" && pwd)
SLIME_DIR=${SLIME_DIR:-$PROJECT_DIR/slime}
MEGATRON_LM_DIR=${MEGATRON_LM_DIR:-/data/user/mxubh/slime_build/Megatron-LM}
MODEL_SIZE=${MODEL_SIZE:-4B}
MODEL_PATH=${MODEL_PATH:-/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}}
REF_LOAD=${REF_LOAD:-${MODEL_PATH}_torch_dist}
train_files=${TRAIN_FILE:-$PROJECT_DIR/data/rl/toolagent_slime_train.jsonl}
custom_config=${CUSTOM_CONFIG:-$PROJECT_DIR/configs/slime/slime_config.yaml}
ckpt_dir=${CKPT_DIR:-$PROJECT_DIR/slime_checkpoints}
PYTHON_BIN=${PYTHON_BIN:-python3}
NNODES=${NNODES:-1}
NGPUS_PER_NODE=${NGPUS_PER_NODE:-8}
MASTER_ADDR=${MASTER_ADDR:-127.0.0.1}
# Keep the benchmark and its Python 3.13 runtime outside Ray's project upload.
AUTOMATIONBENCH_ROOT=${AUTOMATIONBENCH_ROOT:-$(dirname "$PROJECT_DIR")/AutomationBench}
TOOLAGENT_EVAL_PYTHON=${TOOLAGENT_EVAL_PYTHON:-$AUTOMATIONBENCH_ROOT/.venv/bin/python}
export AUTOMATIONBENCH_ROOT TOOLAGENT_EVAL_PYTHON

# These inputs are validated before launching and, for PPO, determine critic paths.
for argument in "$@"; do
    case "$argument" in
        --hf-checkpoint|--hf-checkpoint=*|--ref-load|--ref-load=*|--load|--load=*|--save|--save=*|--prompt-data|--prompt-data=*|--custom-config-path|--custom-config-path=*|--megatron-config-path|--megatron-config-path=*)
            die "Set MODEL_PATH, REF_LOAD, TRAIN_FILE, CUSTOM_CONFIG, MEGATRON_CONFIG or CKPT_DIR/EXPERIMENT_NAME in the environment instead of overriding $argument."
            ;;
    esac
done

for name in SLIME_DIR MEGATRON_LM_DIR MODEL_PATH REF_LOAD train_files custom_config ckpt_dir AUTOMATIONBENCH_ROOT TOOLAGENT_EVAL_PYTHON; do
    case "${!name}" in /*) ;; *) printf -v "$name" '%s/%s' "$PROJECT_DIR" "${!name}" ;; esac
done
[ -f "$SLIME_DIR/train.py" ] || die "Slime submodule missing at $SLIME_DIR."
[ -d "$MEGATRON_LM_DIR" ] || die "Megatron checkout not found at $MEGATRON_LM_DIR."
[ -f "$SLIME_DIR/scripts/models/qwen3.5-${MODEL_SIZE}.sh" ] || die "Missing Slime model definition for $MODEL_SIZE."
[ -d "$MODEL_PATH" ] || die "HF checkpoint not found at $MODEL_PATH."
[ -d "$REF_LOAD" ] || die "Megatron reference checkpoint not found at $REF_LOAD; see scripts/slime/convert_ckpt.sh."
[ -f "$train_files" ] || die "Training dataset not found at $train_files; run scripts/process_data.sh first."
[ -f "$custom_config" ] || die "Custom config not found at $custom_config."
TOOLAGENT_ROOT=$(cd "${TOOLAGENT_ROOT:-$(dirname "$train_files")}" && pwd)
export TOOLAGENT_ROOT

validate_evaluation() {
    "$PYTHON_BIN" - "$custom_config" "$PROJECT_DIR" <<'PY_EVAL'
import os
import subprocess
import sys
from pathlib import Path

import yaml

config = yaml.safe_load(Path(sys.argv[1]).read_text()) or {}
if config.get("eval_dataset", "automationbench") != "automationbench" or config.get("eval_backend"):
    raise SystemExit(0)
root = Path(config.get("eval_automationbench_root") or os.environ["AUTOMATIONBENCH_ROOT"]).resolve()
python = Path(config.get("eval_python") or os.environ["TOOLAGENT_EVAL_PYTHON"]).absolute()
setup = "Run scripts/eval/setup_automationbench.sh, then set AUTOMATIONBENCH_ROOT and TOOLAGENT_EVAL_PYTHON."
if not (root / "automationbench" / "runner.py").is_file():
    raise SystemExit(f"AutomationBench checkout not found at {root}. {setup}")
if not python.is_file() or not os.access(python, os.X_OK):
    raise SystemExit(f"AutomationBench Python runtime not found at {python}. {setup}")
worker = Path(sys.argv[2]) / "src/eval/automationbench/worker.py"
# EOF performs the exact pinned, credential-free, network-disabled worker setup
# without loading tasks or calling a model. It also checks source cleanliness.
result = subprocess.run([str(python), "-I", str(worker), "--root", str(root)],
                        input="", capture_output=True, text=True,
                        timeout=float(config.get("eval_worker_timeout") or 120))
if result.returncode:
    raise SystemExit(f"AutomationBench runtime check failed: {result.stderr.strip()}. {setup}")
PY_EVAL
}

prepare_launch() {
    validate_evaluation
    export PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1
    unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
    # Honor .gitignore, and explicitly exclude generated artifacts below as well.
    unset RAY_RUNTIME_ENV_IGNORE_GITIGNORE
    export TRITON_CACHE_DIR=${TRITON_CACHE_DIR:-${TMPDIR:-/tmp}/toolagent-triton-${USER:-user}-${experiment_name}}
    mkdir -p "$TRITON_CACHE_DIR"
    if command -v module >/dev/null 2>&1; then module load gcc/11.5; fi
    SLIME_PYTHONPATH="${PROJECT_DIR}:${SLIME_DIR}:${MEGATRON_LM_DIR}"
    export PYTHONPATH="${SLIME_PYTHONPATH}:${PYTHONPATH:-}"
}

make_runtime_env() {
    "$PYTHON_BIN" - "$PROJECT_DIR" "$SLIME_PYTHONPATH" "${1:-grpo}" <<'PY'
import json
import os
import sys

root, pythonpath, mode = sys.argv[1:]
env = {
    "PYTHONPATH": pythonpath, "TOOLAGENT_ROOT": os.environ["TOOLAGENT_ROOT"],
    "AUTOMATIONBENCH_ROOT": os.environ["AUTOMATIONBENCH_ROOT"],
    "TOOLAGENT_EVAL_PYTHON": os.environ["TOOLAGENT_EVAL_PYTHON"],
    "BFCL_EVAL_DATA_DIR": root + "/data/bfcl_v3", "CUDA_DEVICE_MAX_CONNECTIONS": "1",
    "NCCL_NVLS_ENABLE": "0", "HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1",
    "TENSORBOARD_DIR": os.environ["TENSORBOARD_DIR"], "LOGGING_LEVEL": "INFO",
    "TRITON_CACHE_DIR": os.environ["TRITON_CACHE_DIR"],
}
if mode == "ppo":
    env.update(SGLANG_ENABLE_LOGITS_PROCESSER_CHUNK="1", SGLANG_LOGITS_PROCESSER_CHUNK_SIZE="1024")
print(json.dumps({"working_dir": root, "excludes": [
    "/.git", "/slime", "/verl", "/data", "/data_v*", "/task", "/tasks", "/artifacts", "/sites",
    "/checkpoints", "/checkpoints_slime", "/slime_checkpoints", "/sft_checkpoints",
    "/tensorboard_log", "/log", "/logs", "/log_rollout", "/log_validation", "/outputs", "/wandb",
    "**/__pycache__", "*.log", "/envs", "/benchmarks",
], "env_vars": env}))
PY
}
