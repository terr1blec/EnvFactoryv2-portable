#!/usr/bin/env bash
# PPO (actor + critic, GAE) | Qwen3.5 | slime + Megatron + SGLang | multi-turn tool agent.

set -xeuo pipefail

# slime leaves sglang/ray processes behind on a hard kill.
pkill -9 sglang || true
sleep 3
ray stop --force || true
pkill -9 ray || true
pkill -9 python || true
sleep 3
pkill -9 ray || true
pkill -9 python || true

export PYTHONUNBUFFERED=1
export HF_HUB_OFFLINE=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY

export TRITON_CACHE_DIR="/tmp/triton_cache_mxubh"
rm -rf "$TRITON_CACHE_DIR"; mkdir -p "$TRITON_CACHE_DIR"

module load gcc/11.5 || true

########################### user-adjustable ###########################
PROJECT_DIR="$PWD"
SLIME_DIR="$PROJECT_DIR/slime"
MEGATRON_LM_DIR=/data/user/mxubh/slime_build/Megatron-LM

MODEL_SIZE=4B          # 0.8B, 4B, 9B or 27B (see slime/scripts/models/)
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}
project_name=ToolAgent3.5-${MODEL_SIZE}
experiment_name=${project_name}-slime-ppo-exp1
ckpt_dir=/data/user/mxubh/ToolAgent/slime_checkpoints

NNODES=1
NGPUS_PER_NODE=8
MASTER_ADDR=127.0.0.1

# files
train_files="$PROJECT_DIR/data/rl/toolagent_slime_train.jsonl"
val_files="$PROJECT_DIR/data/rl/toolagent_slime_val.jsonl"
custom_config="$PROJECT_DIR/configs/slime/slime_config.yaml"

# Split actor/critic LRs: slime builds the critic args by deepcopy, so it would inherit --lr.
megatron_config="$PROJECT_DIR/configs/slime/megatron_roles.yaml"

# bsz
rollout_batch_size=128
n_samples_per_prompt=1
global_batch_size=64

# tp & cp size | context & response length
OFFLOAD_OPTIMIZER=0
case ${MODEL_SIZE} in
    0.8B) TP_SIZE=1; CP_SIZE=2; MAX_TOKENS_PER_GPU=24576; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.80 ;;
    4B)   TP_SIZE=2; CP_SIZE=2; MAX_TOKENS_PER_GPU=20480; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.70 ;;
    9B)   TP_SIZE=4; CP_SIZE=2; MAX_TOKENS_PER_GPU=20480; ROLLOUT_GPUS_PER_ENGINE=2; MEM_FRACTION=0.55 ;;
    27B)  TP_SIZE=8; CP_SIZE=2; MAX_TOKENS_PER_GPU=24576; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.55; OFFLOAD_OPTIMIZER=1 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

max_context_length=40960
max_response_length=12288

# training
actor_lr=2e-6
weight_decay=0.01
clip_grad=1.0

eps_clip=0.2
eps_clip_high=0.2
value_clip=0.5
kl_coef=0.002
entropy_coef=0.0

gamma=1.0
lambd=1.0

# Critic warmup: rollouts still run every step, only the actor update is skipped.
num_critic_only_steps=10

rollout_temperature=1.0
rollout_top_p=1.0
rollout_top_k=-1
val_temperature=0.7
val_top_p=0.95
val_n=4

num_epoch=3
save_interval=20
eval_interval=5

# debug
debug_rollout_data_path="$PROJECT_DIR/log_rollout/${experiment_name}/rollout_data/{rollout_id}.pt"
########################### end user-adjustable ###########################

if [ ! -f "${SLIME_DIR}/train.py" ]; then
    echo "slime submodule missing at ${SLIME_DIR}. Run: git submodule update --init --recursive" >&2
    exit 1
fi

if [ "${max_context_length}" -gt $((CP_SIZE * MAX_TOKENS_PER_GPU)) ]; then
    echo "max_context_length ${max_context_length} exceeds CP_SIZE * MAX_TOKENS_PER_GPU = $((CP_SIZE * MAX_TOKENS_PER_GPU))" >&2
    exit 1
fi

SLIME_PYTHONPATH="${PROJECT_DIR}:${SLIME_DIR}:${MEGATRON_LM_DIR}"
export PYTHONPATH="${SLIME_PYTHONPATH}:${PYTHONPATH:-}"

NVLINK_COUNT=$(nvidia-smi topo -m 2>/dev/null | grep -o 'NV[0-9][0-9]*' | wc -l)
if [ "$NVLINK_COUNT" -gt 0 ]; then HAS_NVLINK=1; else HAS_NVLINK=0; fi
echo "HAS_NVLINK: $HAS_NVLINK (detected $NVLINK_COUNT NVLink references)"

source "${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"

DUMP_ARGS=()
if [ -n "${debug_rollout_data_path}" ]; then
   DUMP_ARGS=(
      --save-debug-rollout-data "${debug_rollout_data_path}"
   )
fi

CKPT_ARGS=(
   --hf-checkpoint "${MODEL_PATH}"
   --ref-load "${MODEL_PATH}_torch_dist"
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
   --num-epoch ${num_epoch}
   --rollout-batch-size ${rollout_batch_size}
   --n-samples-per-prompt ${n_samples_per_prompt}
   --global-batch-size ${global_batch_size}
   --rollout-max-context-len ${max_context_length}
   --rollout-max-response-len ${max_response_length}
   --rollout-temperature ${rollout_temperature}
   --rollout-top-p ${rollout_top_p}
   --rollout-top-k ${rollout_top_k}
   --balance-data
   --router-policy consistent_hashing
)

EVAL_ARGS=(
   --eval-interval ${eval_interval}
   --eval-prompt-data toolagent-val "${val_files}"
   --n-samples-per-eval-prompt ${val_n}
   --eval-max-response-len ${max_response_length}
   --eval-max-context-len ${max_context_length}
   --eval-temperature ${val_temperature}
   --eval-top-p ${val_top_p}
)

PERF_ARGS=(
   --tensor-model-parallel-size ${TP_SIZE}
   --sequence-parallel
   --pipeline-model-parallel-size 1
   --context-parallel-size ${CP_SIZE}
   --expert-model-parallel-size 1
   --expert-tensor-parallel-size 1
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

# --advantage-estimator ppo must stay a CLI flag: use_critic is derived before the
# custom config is applied, so a YAML value would silently drop the critic.
PPO_ARGS=(
   --advantage-estimator ppo
   --gamma ${gamma}
   --lambd ${lambd}
   --eps-clip ${eps_clip}
   --eps-clip-high ${eps_clip_high}
   --value-clip ${value_clip}
   --kl-coef ${kl_coef}
   --entropy-coef ${entropy_coef}
   --num-critic-only-steps ${num_critic_only_steps}
   --megatron-config-path "${megatron_config}"
)

OPTIMIZER_ARGS=(
   --optimizer adam
   --lr ${actor_lr}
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
   --reward-key score
)

ray start --head --node-ip-address "${MASTER_ADDR}" \
    --num-gpus "${NGPUS_PER_NODE}" --disable-usage-stats \
    --dashboard-host=0.0.0.0 --dashboard-port=8265

RUNTIME_ENV_JSON=$(cat <<EOF_JSON
{
  "working_dir": "${PROJECT_DIR}",
  "excludes": ["/.git", "/slime", "/verl", "/data", "/checkpoints", "/checkpoints_slime", "/slime_checkpoints",
               "/sft_checkpoints", "/tensorboard_log", "/log", "/logs", "/log_rollout",
               "/log_validation", "/outputs", "/wandb", "**/__pycache__", "*.log",
               "/envs/judges", "/envs/research", "/envs/sketches"],
  "env_vars": {
    "PYTHONPATH": "${SLIME_PYTHONPATH}",
    "CUDA_DEVICE_MAX_CONNECTIONS": "1",
    "NCCL_NVLS_ENABLE": "${HAS_NVLINK}",
    "HF_HUB_OFFLINE": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    "TENSORBOARD_DIR": "${TENSORBOARD_DIR}",
    "LOGGING_LEVEL": "INFO"
  }
}
EOF_JSON
)

ray job submit --address="http://127.0.0.1:8265" \
   --runtime-env-json="${RUNTIME_ENV_JSON}" \
   -- python3 "${SLIME_DIR}/train.py" \
   --actor-num-nodes ${NNODES} \
   --actor-num-gpus-per-node ${NGPUS_PER_NODE} \
   --colocate \
   "${MODEL_ARGS[@]}" \
   "${CKPT_ARGS[@]}" \
   "${ROLLOUT_ARGS[@]}" \
   "${EVAL_ARGS[@]}" \
   "${PERF_ARGS[@]}" \
   "${OFFLOAD_ARGS[@]}" \
   "${PPO_ARGS[@]}" \
   "${OPTIMIZER_ARGS[@]}" \
   "${SGLANG_ARGS[@]}" \
   "${MISC_ARGS[@]}" \
   "${TENSORBOARD_ARGS[@]}" \
   "${CUSTOM_ARGS[@]}" \
   "${DUMP_ARGS[@]}" \
   "$@"
