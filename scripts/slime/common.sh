#!/usr/bin/env bash
# Shared paths and Ray packaging for the two ToolAgent training launchers.

die() { echo "$*" >&2; exit 1; }

# Set SLIME_ACTIVATE_SCRIPT="" only when supplying a separate runtime explicitly.
SLIME_ACTIVATE_SCRIPT=${SLIME_ACTIVATE_SCRIPT-/data/user/mxubh/slime_build_v2/activate.sh}
if [ -n "$SLIME_ACTIVATE_SCRIPT" ]; then
    [ -f "$SLIME_ACTIVATE_SCRIPT" ] || die "Slime runtime activation script not found: $SLIME_ACTIVATE_SCRIPT."
    source "$SLIME_ACTIVATE_SCRIPT"
fi
if [ -x /data/user/mxubh/slime_build_v2/gcc13/bin/x86_64-conda-linux-gnu-gcc ]; then
    export CC=${CC:-/data/user/mxubh/slime_build_v2/gcc13/bin/x86_64-conda-linux-gnu-gcc}
    export CXX=${CXX:-/data/user/mxubh/slime_build_v2/gcc13/bin/x86_64-conda-linux-gnu-g++}
fi
if [ -n "${CXX:-}" ]; then
    export NVCC_CCBIN=${NVCC_CCBIN:-$CXX}
fi

PROJECT_DIR=$(cd "${PROJECT_DIR:-$(dirname "${BASH_SOURCE[0]}")/../..}" && pwd)
SLIME_DIR=${SLIME_DIR:-$PROJECT_DIR/slime}
MEGATRON_LM_DIR=${MEGATRON_LM_DIR:-/data/user/mxubh/slime_build_v2/Megatron-LM}
MODEL_SIZE=${MODEL_SIZE:-4B}
MODEL_PATH=${MODEL_PATH:-/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}}
REF_LOAD=${REF_LOAD:-${MODEL_PATH}_torch_dist}
train_files=${TRAIN_FILE:-$PROJECT_DIR/data/slime_rl/train.jsonl}
custom_config=${CUSTOM_CONFIG:-$PROJECT_DIR/configs/slime/slime_config.yaml}
ckpt_dir=${CKPT_DIR:-$PROJECT_DIR/slime_checkpoints}
PYTHON_BIN=${PYTHON_BIN:-python3}
NNODES=${NNODES:-1}
NGPUS_PER_NODE=${NGPUS_PER_NODE:-8}
MASTER_ADDR=${MASTER_ADDR:-127.0.0.1}
# These inputs are validated before launching and, for PPO, determine critic paths.
for argument in "$@"; do
    case "$argument" in
        --fp16|--fp16=*) die "ToolAgent training uses BF16 model weights; --fp16 is unsupported." ;;
        --hf-checkpoint|--hf-checkpoint=*|--ref-load|--ref-load=*|--load|--load=*|--save|--save=*|--prompt-data|--prompt-data=*|--custom-config-path|--custom-config-path=*|--megatron-config-path|--megatron-config-path=*|--actor-num-nodes|--actor-num-nodes=*|--actor-num-gpus-per-node|--actor-num-gpus-per-node=*|--num-gpus-per-node|--num-gpus-per-node=*|--rollout-num-gpus|--rollout-num-gpus=*)
            die "Set MODEL_PATH, REF_LOAD, TRAIN_FILE, CUSTOM_CONFIG, MEGATRON_CONFIG, CKPT_DIR/EXPERIMENT_NAME or NNODES/NGPUS_PER_NODE in the environment instead of overriding $argument."
            ;;
    esac
done

for name in SLIME_DIR MEGATRON_LM_DIR MODEL_PATH REF_LOAD train_files custom_config ckpt_dir; do
    case "${!name}" in /*) ;; *) printf -v "$name" '%s/%s' "$PROJECT_DIR" "${!name}" ;; esac
done
[ -f "$SLIME_DIR/train.py" ] || die "Slime submodule missing at $SLIME_DIR."
[ -d "$MEGATRON_LM_DIR" ] || die "Megatron checkout not found at $MEGATRON_LM_DIR."
[ -f "$SLIME_DIR/scripts/models/qwen3.5-${MODEL_SIZE}.sh" ] || die "Missing Slime model definition for $MODEL_SIZE."
[ -d "$MODEL_PATH" ] || die "HF checkpoint not found at $MODEL_PATH."
[ -d "$REF_LOAD" ] || die "Megatron reference checkpoint not found at $REF_LOAD; see scripts/slime/convert_ckpt.sh."
[ -f "$train_files" ] || die "Training dataset not found at $train_files; run scripts/data/process_data.sh first."
[ -f "$custom_config" ] || die "Custom config not found at $custom_config."
TOOLAGENT_ROOT=${TOOLAGENT_ROOT:-$(dirname "$train_files")}
case "$TOOLAGENT_ROOT" in /*) ;; *) TOOLAGENT_ROOT="$PROJECT_DIR/$TOOLAGENT_ROOT" ;; esac
TOOLAGENT_ROOT=$(cd "$TOOLAGENT_ROOT" && pwd)
export TOOLAGENT_ROOT
case "$PYTHON_BIN" in */*) case "$PYTHON_BIN" in /*) ;; *) PYTHON_BIN="$PROJECT_DIR/$PYTHON_BIN" ;; esac ;; esac
PYTHON_BIN=$(command -v "$PYTHON_BIN") || die "Python interpreter not found: $PYTHON_BIN."

# Keep one implementation of benchmark setup and Ray path propagation.
source "$(dirname "${BASH_SOURCE[0]}")/../eval/automationbench_launch.sh"

# Consume the benchmark-only flag before building Slime's argument list.
# Preflight validates AB_VERSION and passes the resolved release to Ray.
split_training_args() {
    SLIME_EXTRA_ARGS=()
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --version)
                shift
                [ -n "${1:-}" ] || die "--version requires an AutomationBench release."
                export AB_VERSION="$1"
                ;;
            --version=) die "--version requires an AutomationBench release." ;;
            --version=*) export AB_VERSION="${1#*=}" ;;
            *) SLIME_EXTRA_ARGS+=("$1") ;;
        esac
        shift
    done
}

# Read the forwarded values used by our preflight. Slime receives these same
# arguments last, so checking only the defaults would validate a different run.
validate_training_settings() {
    PP_SIZE=1
    EP_SIZE=${EP_SIZE:-1}
    ETP_SIZE=${ETP_SIZE:-1}
    local key name value prompt_overridden=0
    while [ "$#" -gt 0 ]; do
        key=${1%%=*}
        case "$key" in
            --tensor-model-parallel-size) name=TP_SIZE ;;
            --context-parallel-size) name=CP_SIZE ;;
            --pipeline-model-parallel-size) name=PP_SIZE ;;
            --expert-model-parallel-size) name=EP_SIZE ;;
            --expert-tensor-parallel-size) name=ETP_SIZE ;;
            --max-tokens-per-gpu) name=MAX_TOKENS_PER_GPU ;;
            --rollout-num-gpus-per-engine) name=ROLLOUT_GPUS_PER_ENGINE ;;
            --rollout-max-context-len) name=max_context_length ;;
            --rollout-max-response-len) name=max_response_length ;;
            --rollout-max-prompt-len) name=max_prompt_length; prompt_overridden=1 ;;
            --rollout-batch-size) name=rollout_batch_size ;;
            --n-samples-per-prompt) name=n_samples_per_prompt ;;
            --n-samples-per-eval-prompt) name=n_samples_per_eval_prompt ;;
            --global-batch-size) name=global_batch_size ;;
            --num-steps-per-rollout) name=num_steps_per_rollout ;;
            --num-critic-only-steps) name=num_critic_only_steps ;;
            *) shift; continue ;;
        esac
        case "$1" in
            *=*) value=${1#*=} ;;
            *) shift; [ "$#" -gt 0 ] || die "$key requires a value."; value=$1 ;;
        esac
        [[ "$value" =~ ^[0-9]+$ ]] || die "$key must be an integer."
        printf -v "$name" '%s' "$((10#$value))"
        shift
    done
    [[ "${n_samples_per_eval_prompt:-1}" =~ ^[1-9][0-9]*$ ]] || die "n_samples_per_eval_prompt must be a positive integer."
    for name in NNODES NGPUS_PER_NODE TP_SIZE CP_SIZE PP_SIZE EP_SIZE ETP_SIZE MAX_TOKENS_PER_GPU ROLLOUT_GPUS_PER_ENGINE max_context_length max_response_length rollout_batch_size n_samples_per_prompt global_batch_size; do
        value=${!name}
        [[ "$value" =~ ^[1-9][0-9]*$ ]] || die "$name must be a positive integer."
    done
    [ $(((NNODES * NGPUS_PER_NODE) % (TP_SIZE * CP_SIZE * PP_SIZE))) -eq 0 ] || die "TP*CP*PP must divide NNODES*NGPUS_PER_NODE."
    [ $(((NNODES * NGPUS_PER_NODE) % (EP_SIZE * ETP_SIZE * PP_SIZE))) -eq 0 ] || die "EP*ETP*PP must divide NNODES*NGPUS_PER_NODE."
    [ $((NGPUS_PER_NODE % ROLLOUT_GPUS_PER_ENGINE)) -eq 0 ] || die "Rollout GPUs per engine must divide NGPUS_PER_NODE."
    [ "$max_context_length" -le $((CP_SIZE * MAX_TOKENS_PER_GPU)) ] || die "max_context_length $max_context_length exceeds CP_SIZE*MAX_TOKENS_PER_GPU = $((CP_SIZE * MAX_TOKENS_PER_GPU))."
    [ "$max_response_length" -lt "$max_context_length" ] || die "max_response_length must leave room for a prompt."
    [ "$prompt_overridden" -eq 1 ] || max_prompt_length=$((max_context_length - max_response_length))
    [ "$max_prompt_length" -gt 0 ] && [ "$max_prompt_length" -lt "$max_context_length" ] || die "max_prompt_length must be positive and smaller than max_context_length."
    if [ "${num_steps_per_rollout:-}" ]; then
        [[ "$num_steps_per_rollout" =~ ^[1-9][0-9]*$ ]] || die "num_steps_per_rollout must be a positive integer."
        [ $((rollout_batch_size * n_samples_per_prompt % num_steps_per_rollout)) -eq 0 ] || die "num_steps_per_rollout must divide rollout_batch_size*n_samples_per_prompt."
        [ "$global_batch_size" -eq $((rollout_batch_size * n_samples_per_prompt / num_steps_per_rollout)) ] || die "global_batch_size must match rollout_batch_size*n_samples_per_prompt/num_steps_per_rollout."
    else
        [ $((rollout_batch_size * n_samples_per_prompt % global_batch_size)) -eq 0 ] || die "global_batch_size must divide rollout_batch_size*n_samples_per_prompt."
    fi
}

validate_evaluation() {
    automationbench_preflight "$custom_config" "$PROJECT_DIR"
}

prepare_launch() {
    validate_evaluation
    export PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1
    unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
    # Honor .gitignore, and explicitly exclude generated artifacts below as well.
    unset RAY_RUNTIME_ENV_IGNORE_GITIGNORE
    export TRITON_CACHE_DIR=${TRITON_CACHE_DIR:-${TMPDIR:-/tmp}/toolagent-triton-${USER:-user}-${experiment_name}}
    mkdir -p "$TRITON_CACHE_DIR"
    SLIME_PYTHONPATH="${PROJECT_DIR}:${SLIME_DIR}:${MEGATRON_LM_DIR}"
    export PYTHONPATH="${SLIME_PYTHONPATH}:${PYTHONPATH:-}"
}

make_runtime_env() {
    local nvlinks
    nvlinks=$(nvidia-smi topo -m 2>/dev/null | grep -c 'NV[0-9]' || true)
    # NVLS speeds collectives on NVLink nodes; export NCCL_NVLS_ENABLE=0 before launching to turn it off.
    export NCCL_NVLS_ENABLE=${NCCL_NVLS_ENABLE:-$(( ${nvlinks:-0} > 0 ? 1 : 0 ))}
    echo "NCCL_NVLS_ENABLE=${NCCL_NVLS_ENABLE} (${nvlinks:-0} NVLink rows in nvidia-smi topo -m)" >&2
    "$PYTHON_BIN" - "$PROJECT_DIR" "$SLIME_PYTHONPATH" "${1:-grpo}" <<'PY' | automationbench_ray_runtime_env
import json
import os
import sys

root, pythonpath, mode = sys.argv[1:]
env = {
    "PYTHONPATH": pythonpath, "TOOLAGENT_ROOT": os.environ["TOOLAGENT_ROOT"],
    "BFCL_EVAL_DATA_DIR": root + "/src/eval/bfcl_v3/assets", "CUDA_DEVICE_MAX_CONNECTIONS": "1",
    "NCCL_NVLS_ENABLE": os.environ["NCCL_NVLS_ENABLE"], "HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1",
    "TENSORBOARD_DIR": os.environ["TENSORBOARD_DIR"], "LOGGING_LEVEL": "INFO",
    "TRITON_CACHE_DIR": os.environ["TRITON_CACHE_DIR"],
}
for name in ("CUDA_HOME", "LD_LIBRARY_PATH", "CPATH", "SSL_CERT_FILE", "TORCH_CUDA_ARCH_LIST", "CC", "CXX", "NVCC_CCBIN"):
    if name in os.environ:
        env[name] = os.environ[name]
if mode == "ppo":
    env.update(SGLANG_ENABLE_LOGITS_PROCESSER_CHUNK="1", SGLANG_LOGITS_PROCESSER_CHUNK_SIZE="1024")
print(json.dumps({"working_dir": root, "excludes": [
    "/.git", "/slime", "/verl", "/data", "/data_v*", "/task", "/tasks", "/tasks_*", "/tasks_recovered", "/tasks-minimal", "/tasks_minimal", "/tasks_new", "/tasks_new_minimal", "/envs_verified", "/envs_*", "/artifacts", "/sites",
    "/checkpoints", "/checkpoints_slime", "/slime_checkpoints", "/sft_checkpoints",
    "/tensorboard_log", "/log", "/logs", "/log_rollout", "/log_validation", "/outputs", "/wandb",
    "**/__pycache__", "*.log", "/envs", "/benchmarks",
], "env_vars": env}))
PY
}

launch_training() {
    local runtime_env_json gae_args argument
    # Slime retains pre-filter groups only when the all-samples hook is set.
    # Do not change the default rollout transport or replace an unrelated hook.
    gae_args=$("$PYTHON_BIN" - "$custom_config" "${TRAIN_ARGS[@]}" <<'PY'
import argparse
import sys
import yaml

parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
parser.add_argument("--custom-config-path", action="append", default=[])
parser.add_argument("--rollout-all-samples-process-path")
parser.add_argument("--group-rm", action="store_true")
cli, _ = parser.parse_known_args(sys.argv[2:])
cfg_path = cli.custom_config_path[-1] if cli.custom_config_path else sys.argv[1]
with open(cfg_path) as stream:
    cfg = yaml.safe_load(stream) or {}
if cfg.get("calibrated_gae_mode", "off") != "off":
    hook = "src.rollout.slime.calibrated_gae.process_all_samples"
    existing = cfg.get("rollout_all_samples_process_path", cli.rollout_all_samples_process_path)
    if existing is None and "rollout_all_samples_process_path" not in cfg:
        print("--rollout-all-samples-process-path")
        print(hook)
    elif existing != hook:
        raise ValueError("Calibrated GAE requires --rollout-all-samples-process-path " + hook)
PY
    ) || return 1
    while IFS= read -r argument; do
        if [ -n "$argument" ]; then
            TRAIN_ARGS+=("$argument")
        fi
    done <<< "$gae_args"
    runtime_env_json=$(make_runtime_env "${1:-grpo}")
    if [ "${TOOLAGENT_PREFLIGHT_ONLY:-0}" = "1" ]; then
        "$PYTHON_BIN" -c '
import json
import os
import sys
os.environ.update(json.loads(sys.argv.pop(1))["env_vars"])
from slime.utils.arguments import parse_args
from slime.ray.training_recovery import training_recovery_enabled
from src.rollout.slime.step_feedback import step_settings
from src.rollout.slime.calibrated_gae import calibrated_gae_settings, credit_extra_settings, turn_balance_settings
args = parse_args()
calibrated_gae_settings(args)
eta, perms, timeout = credit_extra_settings(args)
turn_balance_settings(args)
step_settings(args)
keys = ("load", "prompt_data", "actor_num_gpus_per_node", "tensor_model_parallel_size",
        "context_parallel_size", "rollout_batch_size", "n_samples_per_prompt",
        "global_batch_size", "num_steps_per_rollout", "num_rollout",
        "rollout_max_context_len", "rollout_max_response_len",
        "eval_dataset", "eval_automationbench_version", "eval_tool_mode", "n_samples_per_eval_prompt",
        "eval_temperature", "eval_top_p", "eval_top_k", "eval_min_p", "eval_presence_penalty",
        "eval_repetition_penalty", "eval_max_context_len", "eval_max_response_len", "eval_max_concurrent",
        "eval_max_interaction_turns", "sglang_context_length",
        "max_interaction_turns", "reward_format_penalty_per_call",
        "reward_length_penalty_per_call", "reward_repetition_penalty_per_call",
        "reward_use_shaped", "reward_step_mode", "reward_step_weight", "reward_step_link_share",
        "reward_step_prerequisite_share",
        "calibrated_gae_mode", "calibrated_gae_lambda", "calibrated_gae_model", "calibrated_gae_reg",
        "calibrated_gae_turn_balance", "calibrated_gae_turn_balance_max", "calibrated_gae_worker_count",
        "rollout_all_samples_process_path", "grpo_std_normalization", "use_opd",
        "advantage_estimator", "rewards_normalization", "normalize_advantages",
        "custom_advantage_function_path", "custom_reward_post_process_path", "custom_rm_path", "group_rm",
        "reward_repetition_min_repeats", "reward_validate_tool_schema", "no_save_optim")
values = {key: getattr(args, key, None) for key in keys}
from src.eval.eval_rollout import eval_sampling_params
from src.eval.automationbench.protocol import release_for
eval_sampling_params(args)
values["eval_automationbench_version"] = release_for(args).version
values.update(calibrated_gae_eta=eta, calibrated_gae_rgcc_perms=perms, calibrated_gae_rgcc_timeout=timeout)
values["training_recovery_enabled"] = training_recovery_enabled(args)
print("SLIME_PREFLIGHT " + json.dumps(values))
' "$runtime_env_json" "${TRAIN_ARGS[@]}"
        return
    fi

    local ray_dashboard_port=${TOOLAGENT_RAY_DASHBOARD_PORT:-8265}
    local head_args=() job_args=()
    if [ -n "${TOOLAGENT_RAY_AGENT_PORT:-}" ]; then
        head_args+=(--dashboard-agent-listen-port "$TOOLAGENT_RAY_AGENT_PORT")
    fi
    if [ -n "${TOOLAGENT_RAY_GCS_PORT:-}" ]; then
        head_args+=(--port "$TOOLAGENT_RAY_GCS_PORT")
    fi
    if [ -n "${TOOLAGENT_RAY_CLIENT_PORT:-}" ]; then
        head_args+=(--ray-client-server-port "$TOOLAGENT_RAY_CLIENT_PORT")
    fi
    if [ -n "${TOOLAGENT_RAY_TEMP_DIR:-}" ]; then
        head_args+=(--temp-dir "$TOOLAGENT_RAY_TEMP_DIR")
    fi
    if [ -n "${TOOLAGENT_RAY_SUBMISSION_ID:-}" ]; then
        job_args=(--submission-id "$TOOLAGENT_RAY_SUBMISSION_ID")
    fi
    "$PYTHON_BIN" -m ray.scripts.scripts start --head \
        --node-ip-address "$MASTER_ADDR" --num-gpus "$NGPUS_PER_NODE" \
        --disable-usage-stats --dashboard-host=0.0.0.0 --dashboard-port="$ray_dashboard_port" \
        ${head_args[@]+"${head_args[@]}"}
    if [ -n "${TOOLAGENT_RAY_GCS_PORT:-}" ]; then
        "$PYTHON_BIN" - "$MASTER_ADDR" "$TOOLAGENT_RAY_GCS_PORT" \
            "${TOOLAGENT_RAY_AGENT_WAIT_TIMEOUT:-120}" "${TOOLAGENT_RAY_TEMP_DIR:-}" <<'PY'
import json
import sys
import time
from pathlib import Path

from ray._private import ray_constants
from ray._raylet import GcsClient
from ray.dashboard.consts import DASHBOARD_AGENT_ADDR_NODE_ID_PREFIX

host, port, timeout, private_temp = sys.argv[1:]
timeout = int(timeout)
if timeout <= 0:
    raise ValueError("TOOLAGENT_RAY_AGENT_WAIT_TIMEOUT must be positive")
address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
deadline = time.monotonic() + timeout
waiting_for = "head node registration"
try:
    client = GcsClient(address=address)
    while time.monotonic() < deadline:
        rpc_timeout = max(0.001, min(5, deadline - time.monotonic()))
        head = client.internal_kv_get(ray_constants.KV_HEAD_NODE_ID_KEY,
                                     namespace=ray_constants.KV_NAMESPACE_JOB, timeout=rpc_timeout)
        if head:
            waiting_for = "head job-agent registration"
            key = DASHBOARD_AGENT_ADDR_NODE_ID_PREFIX.encode() + head
            info = client.internal_kv_get(key, namespace=ray_constants.KV_NAMESPACE_DASHBOARD,
                                          timeout=max(0.001, min(5, deadline - time.monotonic())))
            if info:
                ip, http_port, grpc_port = json.loads(info)
                print("RAY_JOB_AGENT_READY", json.dumps({"node_id": head.decode(), "ip": ip,
                      "http_port": http_port, "grpc_port": grpc_port}), flush=True)
                break
        time.sleep(max(0, min(0.5, deadline - time.monotonic())))
    else:
        raise TimeoutError(f"Ray {waiting_for} did not complete within {timeout}s at {address}")
except Exception:
    if private_temp:
        logs = Path(private_temp) / "session_latest" / "logs"
        for name in ("dashboard_agent.log", "dashboard_agent.err", "dashboard.log", "raylet.err"):
            path = logs / name
            if path.is_file():
                try:
                    with path.open("rb") as stream:
                        stream.seek(max(0, path.stat().st_size - (64 << 10)))
                        print(f"RAY_STARTUP_DIAGNOSTIC {path}", flush=True)
                        print(stream.read().decode(errors="replace"), flush=True)
                except OSError as error:
                    print(f"Cannot read {path}: {error}", file=sys.stderr)
    raise
PY
    fi
    "$PYTHON_BIN" -m ray.scripts.scripts job submit --address="http://127.0.0.1:${ray_dashboard_port}" \
        ${job_args[@]+"${job_args[@]}"} --runtime-env-json="$runtime_env_json" \
        -- "$PYTHON_BIN" "$SLIME_DIR/train.py" "${TRAIN_ARGS[@]}"
}
