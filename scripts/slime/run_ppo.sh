#!/usr/bin/env bash
# PPO | Qwen3.5 (Dense + MoE) | slime + Megatron + SGLang | multi-turn tool agent.

set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

project_name=${PROJECT_NAME:-ToolAgent3.5-${MODEL_SIZE}}
experiment_name=${EXPERIMENT_NAME:-${project_name}-ppo-bf16-128k-32k-40turns-100updates-$(date -u +%Y%m%dT%H%M%SZ)}

# Model parallelism and memory
OFFLOAD_OPTIMIZER=0
case ${MODEL_SIZE} in
    0.8B) TP_SIZE=1; CP_SIZE=4; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=32768; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.80 ;;
    4B)   TP_SIZE=2; CP_SIZE=4; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=32768; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.60; OFFLOAD_OPTIMIZER=1 ;;
    9B)   TP_SIZE=4; CP_SIZE=2; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=65536; ROLLOUT_GPUS_PER_ENGINE=2; MEM_FRACTION=0.55 ;;
    27B)  TP_SIZE=8; CP_SIZE=1; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=131072; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.55; OFFLOAD_OPTIMIZER=1 ;;
    35B-A3B) TP_SIZE=2; CP_SIZE=4; EP_SIZE=8; ETP_SIZE=1; MAX_TOKENS_PER_GPU=32768; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.50; OFFLOAD_OPTIMIZER=1 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

megatron_config=${MEGATRON_CONFIG:-$PROJECT_DIR/configs/slime/megatron_roles.yaml}
case "$megatron_config" in /*) ;; *) megatron_config="$PROJECT_DIR/$megatron_config" ;; esac

# Rollout and batching
rollout_batch_size=64
n_samples_per_prompt=4
num_steps_per_rollout=2
global_batch_size=$((rollout_batch_size * n_samples_per_prompt / num_steps_per_rollout)) # rollouts per optimizer step

# Sequence lengths
max_context_length=131072
max_response_length=32768  # validate_training_settings derives max_prompt_length from these two

# Optimizer
actor_lr=3e-6
actor_lr_warmup_iters=10
weight_decay=0.01
clip_grad=1.0

# PPO objective
gamma=1.0
lambd=1.0
eps_clip=0.2
eps_clip_c=3.0  # Bound high-ratio losses on negative advantages.
value_clip=1.0
entropy_coef=0.0

# KL regularization
kl_coef=0.0
kl_loss_coef=0.01
kl_loss_type=low_var_kl

# Training schedule
num_critic_only_steps=5  # Slime counts critic-only warmup in rollout cycles.
num_rollout=55  # (55 - 5) * 2 = 100 actor optimizer updates; critic gets 110.
save_interval=10
eval_interval=10

# Rollout sampling
rollout_temperature=1.0
rollout_top_p=1.0
rollout_top_k=-1

# Debug dumps
debug_rollout_data_path="$PROJECT_DIR/log_rollout/${experiment_name}/rollout_data/{rollout_id}.pt"
debug_train_data_path=""  # Rollout dumps suffice for routine inspection; avoid full training tensors.
########################### end user-adjustable ###########################

############################### validation ###############################
# Read-only: nothing is created on disk until every check below has passed.

validate_training_settings "$@"
base_save="${ckpt_dir}/${experiment_name}"
model_script="${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"

[ -f "${megatron_config}" ] || die "megatron role config not found at ${megatron_config}"

# Render and validate the critic paths against this launch's resolved settings.
critic_yaml=$("$PYTHON_BIN" - "$megatron_config" "$base_save" "$num_critic_only_steps" "$num_steps_per_rollout" <<'PY_CONFIG'
import sys
from pathlib import Path
import yaml

source, run_dir, critic_only, steps = sys.argv[1:]
base = Path(run_dir).resolve()


def render(value):
    """Substitute __RUN_DIR__ in every string value, as the earlier sed rendering did."""
    if isinstance(value, str):
        return value.replace("__RUN_DIR__", str(base))
    if isinstance(value, list):
        return [render(item) for item in value]
    if isinstance(value, dict):
        return {key: render(item) for key, item in value.items()}
    return value


config = render(yaml.safe_load(Path(source).read_text()) or {})
entries = config.get("megatron")
if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
    raise SystemExit("Megatron config must contain a list of role mappings.")
critics = [entry for entry in entries if entry.get("role") == "critic"]
actors = [entry for entry in entries if entry.get("role") == "actor"]
if len(critics) != 1 or len(actors) > 1:
    raise SystemExit("Megatron config must declare exactly one critic and at most one actor.")
# Slime permits actor overrides too; keep checkpoint ownership in the launcher.
for actor in actors:
    actor_overrides = actor.get("overrides") or actor.get("args") or {}
    if {"save", "load"} & actor_overrides.keys():
        raise SystemExit("Actor checkpoint overrides must use CKPT_DIR/EXPERIMENT_NAME instead of Megatron role overrides.")
overrides = critics[0].get("overrides") or critics[0].get("args") or {}
critics[0]["overrides"] = overrides
for key in ("save", "load"):
    value = str(overrides.get(key, ""))
    path = Path(value)
    if not value or not path.is_absolute() or not path.resolve().is_relative_to(base) or path.resolve() == base:
        raise SystemExit(f"Critic {key} must be an absolute child of {base}; use __RUN_DIR__/critic.")
    overrides[key] = value
warmup_rollouts = (int(overrides.get("lr_warmup_iters", 0)) + int(steps) - 1) // int(steps)
if int(critic_only) <= warmup_rollouts:
    raise SystemExit("num_critic_only_steps must exceed the critic warmup in rollout steps.")
print(yaml.safe_dump(config, sort_keys=False))
PY_CONFIG
)

################################## setup ##################################
prepare_launch

source "${model_script}"

# Timestamped dir per launch, so the config a checkpoint was produced under travels with it; resumes add a dir, never overwrite.
launch_stamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "${base_save}/run_config"
config_dump_dir=$(mktemp -d "${base_save}/run_config/${launch_stamp}.XXXXXX")

# Point slime at the rendered copy validated above.
megatron_config="${config_dump_dir}/megatron_roles.rendered.yaml"
printf '%s\n' "${critic_yaml}" > "${megatron_config}"

################################ arguments ################################
CKPT_ARGS=(
   --hf-checkpoint "${MODEL_PATH}"
   --ref-load "${REF_LOAD}"
   --load "${base_save}"
   --save "${base_save}"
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
   --num-steps-per-rollout ${num_steps_per_rollout}
   --rollout-max-context-len ${max_context_length}
   --rollout-max-prompt-len ${max_prompt_length}
   --rollout-max-response-len ${max_response_length}
   --rollout-temperature ${rollout_temperature}
   --rollout-top-p ${rollout_top_p}
   --rollout-top-k ${rollout_top_k}
   --log-multi-turn
   --balance-data
   --router-policy consistent_hashing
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
   --train-memory-margin-bytes 10737418240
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

PPO_ARGS=(
   --advantage-estimator ppo
   --gamma ${gamma}
   --lambd ${lambd}
   --eps-clip ${eps_clip}
   --eps-clip-c ${eps_clip_c}
   --value-clip ${value_clip}
   --kl-coef ${kl_coef}
   --use-kl-loss
   --kl-loss-coef ${kl_loss_coef}
   --kl-loss-type ${kl_loss_type}
   --entropy-coef ${entropy_coef}
   --num-critic-only-steps ${num_critic_only_steps}
   --custom-advantage-function-path src.rollout.slime.advantage.compute_advantages
   --megatron-config-path "${megatron_config}"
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
   --reward-key score
)

DUMP_ARGS=()
if [ -n "${debug_rollout_data_path}" ]; then
   DUMP_ARGS+=(
      --save-debug-rollout-data "${debug_rollout_data_path}"
   )
fi
if [ -n "${debug_train_data_path}" ]; then
   DUMP_ARGS+=(
      --save-debug-train-data "${debug_train_data_path}"
   )
fi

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
   "${PPO_ARGS[@]}"
   "${OPTIMIZER_ARGS[@]}"
   "${SGLANG_ARGS[@]}"
   "${MISC_ARGS[@]}"
   "${TENSORBOARD_ARGS[@]}"
   "${CUSTOM_ARGS[@]}"
   ${DUMP_ARGS[@]+"${DUMP_ARGS[@]}"}
   "$@"
)

RUNTIME_ENV_JSON=$(make_runtime_env ppo)

############################ config dump ############################
printf '%s\n' "${TRAIN_ARGS[@]}" > "${config_dump_dir}/train_args.txt"
echo "Training arguments dumped to ${config_dump_dir}/train_args.txt"
########################### end config dump ###########################

"$PYTHON_BIN" -m ray.scripts.scripts start --head --node-ip-address "${MASTER_ADDR}" \
    --num-gpus "${NGPUS_PER_NODE}" --disable-usage-stats \
    --dashboard-host=0.0.0.0 --dashboard-port=8265

"$PYTHON_BIN" -m ray.scripts.scripts job submit --address="http://127.0.0.1:8265" \
   --runtime-env-json="${RUNTIME_ENV_JSON}" \
   -- "$PYTHON_BIN" "${SLIME_DIR}/train.py" \
   "${TRAIN_ARGS[@]}"
