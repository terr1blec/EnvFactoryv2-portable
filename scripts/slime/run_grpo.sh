#!/usr/bin/env bash
# GRPO | Qwen3.5 | slime + Megatron + SGLang | multi-turn tool agent.

set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

project_name=${PROJECT_NAME:-ToolAgent3.5-${MODEL_SIZE}}
experiment_name=${EXPERIMENT_NAME:-${project_name}-grpo-bf16-$(date -u +%Y%m%dT%H%M%SZ)}

# bsz
rollout_batch_size=64
n_samples_per_prompt=8
global_batch_size=256
over_sampling_batch_size=80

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

max_context_length=$((CP_SIZE * MAX_TOKENS_PER_GPU))
max_response_length=32768

# training
actor_lr=5e-6
actor_lr_warmup_iters=10
weight_decay=0.01
clip_grad=1.0
kl_loss_coef=0.01

eps_clip=0.2
eps_clip_high=0.2
entropy_coef=0.0

rollout_temperature=1.0
rollout_top_p=1.0
rollout_top_k=-1

num_rollout=20  # Bounded comparison: two optimizer updates per rollout at the default batch sizes.
save_interval=10
eval_interval=5

# debug
debug_rollout_data_path="$PROJECT_DIR/log_rollout/${experiment_name}/rollout_data/{rollout_id}.pt"

########################### end user-adjustable ###########################

validate_training_settings "$@"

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
   --eval-max-response-len ${max_response_length}
   --eval-max-context-len ${max_context_length}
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
   --calculate-per-token-loss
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
   --lr ${actor_lr}
   --lr-warmup-iters ${actor_lr_warmup_iters}
   --lr-decay-style constant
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

export TENSORBOARD_DIR="$PROJECT_DIR/tensorboard_log/${project_name}/${experiment_name}"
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

RUNTIME_ENV_JSON=$(make_runtime_env)

"$PYTHON_BIN" -m ray.scripts.scripts start --head \
   --node-ip-address "${MASTER_ADDR}" \
   --num-gpus "${NGPUS_PER_NODE}" \
   --disable-usage-stats \
   --dashboard-host=0.0.0.0 \
   --dashboard-port=8265

"$PYTHON_BIN" -m ray.scripts.scripts job submit --address="http://127.0.0.1:8265" \
   --runtime-env-json="${RUNTIME_ENV_JSON}" \
   -- "$PYTHON_BIN" "${SLIME_DIR}/train.py" \
   --actor-num-nodes ${NNODES} \
   --actor-num-gpus-per-node ${NGPUS_PER_NODE} \
   --num-gpus-per-node ${NGPUS_PER_NODE} \
   --colocate \
   "${MODEL_ARGS[@]}" \
   "${CKPT_ARGS[@]}" \
   "${ROLLOUT_ARGS[@]}" \
   "${EVAL_ARGS[@]}" \
   "${PERF_ARGS[@]}" \
   ${OFFLOAD_ARGS[@]+"${OFFLOAD_ARGS[@]}"} \
   "${GRPO_ARGS[@]}" \
   "${OPTIMIZER_ARGS[@]}" \
   "${SGLANG_ARGS[@]}" \
   "${MISC_ARGS[@]}" \
   "${TENSORBOARD_ARGS[@]}" \
   "${CUSTOM_ARGS[@]}" \
   ${DUMP_ARGS[@]+"${DUMP_ARGS[@]}"} \
   "$@"
