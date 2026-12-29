#!/usr/bin/env bash
# GRPO | Qwen3.5 | slime + Megatron + SGLang | multi-turn tool agent.

set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
split_training_args "$@"
set -- ${SLIME_EXTRA_ARGS[@]+"${SLIME_EXTRA_ARGS[@]}"}

project_name=${PROJECT_NAME:-ToolAgent3.5-${MODEL_SIZE}}
experiment_name=${EXPERIMENT_NAME:-${project_name}-grpo-bf16-$(date -u +%Y%m%dT%H%M%SZ)}

# bsz
rollout_batch_size=64
n_samples_per_prompt=8
global_batch_size=256

# tp & cp size | context & response length
OFFLOAD_OPTIMIZER=0
case ${MODEL_SIZE} in
    0.8B) TP_SIZE=1; CP_SIZE=4; MAX_TOKENS_PER_GPU=32768; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.85 ;;
    2B)   TP_SIZE=2; CP_SIZE=2; MAX_TOKENS_PER_GPU=49152; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.75 ;;
    4B)   TP_SIZE=2; CP_SIZE=4; MAX_TOKENS_PER_GPU=32768; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.75; OFFLOAD_OPTIMIZER=1 ;;
    9B)   TP_SIZE=4; CP_SIZE=2; MAX_TOKENS_PER_GPU=65536; ROLLOUT_GPUS_PER_ENGINE=2; MEM_FRACTION=0.60 ;;
    27B)  TP_SIZE=8; CP_SIZE=1; MAX_TOKENS_PER_GPU=131072; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.60; OFFLOAD_OPTIMIZER=1 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

# Keep CP and its per-rank token budget unchanged on four GPUs.
if (( NGPUS_PER_NODE == 4 )); then
    case ${MODEL_SIZE} in
        4B) TP_SIZE=1 ;;
        9B) TP_SIZE=2; OFFLOAD_OPTIMIZER=1 ;;
    esac
fi

max_context_length=$((CP_SIZE * MAX_TOKENS_PER_GPU))
max_response_length=32768

# training
actor_lr=${ACTOR_LR:-2e-6}
actor_lr_warmup_iters=5
weight_decay=0.01
clip_grad=1.0
kl_loss_coef=0.01

eps_clip=0.2
eps_clip_high=0.2
entropy_coef=0.0

rollout_temperature=1.0
rollout_top_p=0.95
rollout_top_k=20

num_rollout=20  # Bounded comparison: two optimizer updates per rollout at the default batch sizes.
save_interval=10
# 64 prompts * 8 / GBS 256 = 2 optimizer steps per rollout. Every 5 rollouts
# is 10 optimizer steps; use --rollout-batch-size 32 for literally 5 steps.
eval_interval=5

# debug
debug_rollout_data_path="$PROJECT_DIR/log_rollout/${experiment_name}/rollout_data/{rollout_id}.pt"

########################### end user-adjustable ###########################

validate_training_settings "$@"
# Match the effective prompt count, including --rollout-batch-size overrides.
# The filter keeps flat groups when there are no spare candidates.
over_sampling_batch_size=$rollout_batch_size

# Slime only requests/replays truncation masks when rollout_top_p != 1.0.
# Keep rollout_top_k aligned when a caller overrides --rollout-top-p to 1.0.
rollout_top_k=$("$PYTHON_BIN" - "$rollout_top_p" "$rollout_top_k" "$@" <<'PY'
import argparse
import sys

default_top_p, default_top_k, *arguments = sys.argv[1:]
parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
parser.add_argument("--rollout-top-p", type=float, default=argparse.SUPPRESS)
parser.add_argument("--rollout-top-k", type=int, default=argparse.SUPPRESS)
cli, _ = parser.parse_known_args(arguments)
parsed = vars(cli)
top_p = parsed.get("rollout_top_p", float(default_top_p))
top_k_supplied = "rollout_top_k" in parsed
top_k = parsed.get("rollout_top_k", int(default_top_k))
if top_p >= 1.0:
    if top_k_supplied and top_k > 0:
        raise SystemExit(
            f"Unsupported sampling pair: --rollout-top-p {top_p} disables Slime replay "
            f"metadata while --rollout-top-k {top_k} still truncates sampling; "
            "set --rollout-top-k -1 or use --rollout-top-p < 1.0."
        )
    top_k = -1
print(top_k)
PY
)

# Eval uses the shared SGLang server, not Megatron's CP token budget. Slime
# forwards --sglang-context-length to ServerArgs; otherwise use the HF limit.
eval_lengths=$("$PYTHON_BIN" - "$MODEL_PATH" "$MODEL_SIZE" "$custom_config" "$max_context_length" "$max_response_length" "$@" <<'PY'
import argparse
import json
import os
from pathlib import Path
import sys

import yaml

model, size, config, context, response, *arguments = sys.argv[1:]
parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
for name in ("sglang-context-length", "eval-max-context-len", "eval-max-response-len",
             "rollout-max-context-len", "rollout-max-response-len"):
    parser.add_argument("--" + name, type=int, default=argparse.SUPPRESS)
cli, _ = parser.parse_known_args(arguments)
settings = {**vars(cli), **(yaml.safe_load(Path(config).read_text()) or {})}
hf = Path(model) / "config.json"
model_config = json.loads(hf.read_text()) if hf.is_file() else {}
text = model_config.get("text_config") or model_config
limit = settings.get("sglang_context_length") or text.get("max_position_embeddings")
default_context = 262144 if size in ("4B", "9B") and "rollout_max_context_len" not in settings else int(context)
if limit:
    default_context = min(default_context, int(limit))
ctx = int(settings.get("eval_max_context_len", os.getenv("EVAL_MAX_CONTEXT_LENGTH", default_context)))
default_response = int(response) if "rollout_max_response_len" in settings or ctx <= 65536 else 65536
resp = int(settings.get("eval_max_response_len", os.getenv("EVAL_MAX_RESPONSE_LENGTH", default_response)))
if limit and ctx > int(limit):
    raise SystemExit(f"EVAL_MAX_CONTEXT_LENGTH {ctx} exceeds SGLang context limit {limit}")
if not 0 < resp < ctx:
    raise SystemExit("EVAL_MAX_RESPONSE_LENGTH must be positive and leave room in EVAL_MAX_CONTEXT_LENGTH")
print(ctx, resp)
PY
)
read -r eval_max_context_length eval_max_response_length <<< "$eval_lengths"

prepare_launch

source "${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"

DUMP_ARGS=()
if [ -n "${debug_rollout_data_path}" ]; then
   DUMP_ARGS=(
      --save-debug-rollout-data "${debug_rollout_data_path}"
   )
fi

CKPT_ARGS=(
   --hf-checkpoint "${MODEL_PATH}"
   --ref-load "${REF_LOAD}"
   --load "${ckpt_dir}/${experiment_name}"
   --save "${ckpt_dir}/${experiment_name}"
   --save-interval ${save_interval}
)

ROLLOUT_ARGS=(
   --prompt-data "${train_files}"
   --input-key prompt
   --label-key label
   --metadata-key metadata
   --rollout-shuffle
   --num-rollout ${num_rollout}
   --rollout-batch-size ${rollout_batch_size}
   --n-samples-per-prompt ${n_samples_per_prompt}
   --global-batch-size ${global_batch_size}
   --rollout-max-context-len ${max_context_length}
   --rollout-max-prompt-len ${max_prompt_length}
   --rollout-max-response-len ${max_response_length}
   --rollout-temperature ${rollout_temperature}
   --rollout-top-p ${rollout_top_p}
   --rollout-top-k ${rollout_top_k}
   --balance-data
   --router-policy consistent_hashing
   --dynamic-sampling-filter-path src.rollout.slime.reward_post_process.check_reward_nonzero_std
   --over-sampling-batch-size ${over_sampling_batch_size}
)

EVAL_ARGS=(
   --eval-interval ${eval_interval}
   --eval-function-path src.eval.eval_rollout.eval_rollout
   --eval-max-response-len ${eval_max_response_length}
   --eval-max-context-len ${eval_max_context_length}
)

PERF_ARGS=(
   --tensor-model-parallel-size ${TP_SIZE}
   --sequence-parallel
   --pipeline-model-parallel-size ${PP_SIZE}
   --context-parallel-size ${CP_SIZE}
   --expert-model-parallel-size ${EP_SIZE}
   --expert-tensor-parallel-size ${ETP_SIZE}
   --recompute-granularity full
   --recompute-method uniform
   --recompute-num-layers 1
   --use-dynamic-batch-size
   --max-tokens-per-gpu ${MAX_TOKENS_PER_GPU}
   --log-probs-chunk-size 2048
)

OFFLOAD_ARGS=()
if [ "${OFFLOAD_OPTIMIZER}" = "1" ]; then
   OFFLOAD_ARGS=(
      --optimizer-cpu-offload
      --overlap-cpu-optimizer-d2h-h2d
      --use-precision-aware-optimizer
   )
fi

GRPO_ARGS=(
   --advantage-estimator grpo
   --disable-grpo-std-normalization
   --use-kl-loss
   --kl-loss-coef ${kl_loss_coef}
   --kl-loss-type low_var_kl
   --kl-coef 0.0
   --entropy-coef ${entropy_coef}
   --eps-clip ${eps_clip}
   --eps-clip-high ${eps_clip_high}
)

OPTIMIZER_ARGS=(
   --optimizer adam
   --lr "${actor_lr}"
   --lr-warmup-iters ${actor_lr_warmup_iters}
   --lr-decay-style cosine
   --min-lr 0.0
   --weight-decay ${weight_decay}
   --clip-grad ${clip_grad}
   --adam-beta1 0.9
   --adam-beta2 0.98
)

SGLANG_ARGS=(
   --rollout-num-gpus-per-engine ${ROLLOUT_GPUS_PER_ENGINE}
   --sglang-mem-fraction-static ${MEM_FRACTION}
)

MISC_ARGS=(
   --bf16
   --attention-dropout 0.0
   --hidden-dropout 0.0
   --accumulate-allreduce-grads-in-fp32
   --attention-softmax-in-fp32
   --attention-backend flash
)

export TENSORBOARD_DIR="${TENSORBOARD_DIR:-$PROJECT_DIR/tensorboard_log/${project_name}/${experiment_name}}"
TENSORBOARD_ARGS=(
   --use-tensorboard
   --tb-project-name "${project_name}"
   --tb-experiment-name "${experiment_name}"
)

CUSTOM_ARGS=(
   --custom-config-path "${custom_config}"
   --custom-generate-function-path src.rollout.slime.generate.generate
   --custom-rm-path src.rollout.slime.reward.reward
   --custom-reward-post-process-path src.rollout.slime.reward_post_process.post_process_rewards
   --custom-rollout-log-function-path src.rollout.slime.reward_post_process.log_reward_components
   --custom-advantage-function-path src.rollout.slime.advantage.compute_advantages
   --reward-key score
)

TRAIN_ARGS=(
   --actor-num-nodes ${NNODES}
   --actor-num-gpus-per-node ${NGPUS_PER_NODE}
   --num-gpus-per-node ${NGPUS_PER_NODE}
   --colocate
   "${MODEL_ARGS[@]}"
   "${CKPT_ARGS[@]}"
   "${ROLLOUT_ARGS[@]}"
   "${EVAL_ARGS[@]}"
   "${PERF_ARGS[@]}"
   ${OFFLOAD_ARGS[@]+"${OFFLOAD_ARGS[@]}"}
   "${GRPO_ARGS[@]}"
   "${OPTIMIZER_ARGS[@]}"
   "${SGLANG_ARGS[@]}"
   "${MISC_ARGS[@]}"
   "${TENSORBOARD_ARGS[@]}"
   "${CUSTOM_ARGS[@]}"
   ${DUMP_ARGS[@]+"${DUMP_ARGS[@]}"}
   "$@"
)

launch_training grpo
