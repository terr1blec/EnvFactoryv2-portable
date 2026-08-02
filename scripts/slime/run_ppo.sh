#!/usr/bin/env bash
# PPO (actor + critic, GAE) | Qwen3.5 | slime + Megatron + SGLang | multi-turn tool agent
#
# Counterpart of scripts/run_ppo.sh (verl). Same data, same ToolManager, same
# reward; the rollout is driven by src/rollout/slime/generate.py instead of verl's
# ToolAgentLoop.
#
# Run from the ToolAgent repo root:
#     bash scripts/slime/run_ppo.sh
#
# Prerequisites:
#   - git submodule update --init --recursive      (pulls slime/)
#   - Megatron-LM checked out, MEGATRON_LM_DIR pointing at it
#   - the HF checkpoint converted to torch_dist for --ref-load
#
# PPO vs GRPO in slime:
#   --advantage-estimator ppo sets args.use_critic (arguments.py:1853), which
#   allocates a SECOND Megatron group for the critic on the SAME placement group
#   as the actor (placement_group.py:135). Critic GPU count always mirrors the
#   actor's, so there is no --critic-num-* flag. It also forces offload_train=True.
#   Budget roughly 2x the training memory of the GRPO run.
set -xeuo pipefail

# for rerun the task -- slime leaves sglang/ray processes behind on a hard kill
pkill -9 sglang || true
sleep 3
ray stop --force || true
pkill -9 ray || true
pkill -9 python || true
sleep 3
pkill -9 ray || true
pkill -9 python || true

export PYTHONUNBUFFERED=1          # keep ray from buffering worker stdout
export HF_HUB_OFFLINE=1
unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY

export TRITON_CACHE_DIR="/tmp/triton_cache_mxubh"
rm -rf "$TRITON_CACHE_DIR"; mkdir -p "$TRITON_CACHE_DIR"

module load gcc/11.5 || true

########################### user-adjustable ###########################
PROJECT_DIR="$PWD"
SLIME_DIR="${SLIME_DIR:-$PROJECT_DIR/slime}"
MEGATRON_LM_DIR="${MEGATRON_LM_DIR:-/root/Megatron-LM}"

# model / experiment
MODEL_SIZE=${MODEL_SIZE:-4B}          # 0.8B, 4B, 9B or 27B (see slime/scripts/models/)
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}
project_name=ToolAgent3.5-${MODEL_SIZE}
# Bump the suffix for every new experiment: --load/--save and the tensorboard run
# are all keyed on this name, and slime resumes from whatever checkpoint it finds
# under --load (same footgun as verl's resume_mode=auto).
experiment_name=${project_name}-slime-ppo-exp1
ckpt_dir=/data/user/mxubh/ToolAgent/checkpoints_slime

NNODES=${NNODES:-1}
NGPUS_PER_NODE=${NGPUS_PER_NODE:-8}
MASTER_ADDR=${MASTER_ADDR:-127.0.0.1}

# data -- absolute, because these are read straight off the local filesystem and
# not from the ray working_dir snapshot (which excludes data/).
train_files="$PROJECT_DIR/data/rl/toolagent_slime_train.jsonl"
val_files="$PROJECT_DIR/data/rl/toolagent_slime_val.jsonl"

# ToolAgent knobs (environment_config_path / tool_* / reward_*) live here. Values
# in this YAML are setattr'd onto args AFTER argparse, so they win over the CLI.
# The algorithm flags below deliberately do NOT live in it -- see the ORDERING
# TRAP note at the top of the YAML.
custom_config="$PROJECT_DIR/configs/slime/slime_ppo_config.yaml"

# Split actor/critic learning rates. slime otherwise builds the critic args by
# copy.deepcopy(args) (placement_group.py:193), so the critic would inherit --lr.
megatron_config="$PROJECT_DIR/configs/slime/megatron_roles.yaml"

# sequence lengths. rollout_max_response_len is the budget for the WHOLE trajectory
# (verl's data.max_response_length): generate() clamps every turn to whatever is left
# of it, and to the remaining context, whichever binds first.
max_response_length=16384

# batching (verl: train_batch_size=32, rollout_n=1)
rollout_batch_size=32
n_samples_per_prompt=1
global_batch_size=$((rollout_batch_size * n_samples_per_prompt))

# Megatron parallelism. CP is what splits a long sequence across GPUs for the
# dynamic-batch budget, so the trainable context is CP_SIZE * max_tokens_per_gpu
# -- the slime analogue of verl's sp_size * max_token_len_per_gpu.
# The budgets are half the GRPO script's: actor and critic are colocated.
case ${MODEL_SIZE} in
    0.8B) TP_SIZE=1; CP_SIZE=4; MAX_TOKENS_PER_GPU=12288; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.80 ;;
    4B)   TP_SIZE=2; CP_SIZE=4; MAX_TOKENS_PER_GPU=12288; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.70 ;;
    9B)   TP_SIZE=4; CP_SIZE=8; MAX_TOKENS_PER_GPU=6144;  ROLLOUT_GPUS_PER_ENGINE=2; MEM_FRACTION=0.55 ;;
    27B)  TP_SIZE=4; CP_SIZE=8; MAX_TOKENS_PER_GPU=6144;  ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.55 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac
max_context_length=$((CP_SIZE * MAX_TOKENS_PER_GPU))

# optim (verl: actor_lr=2e-6, critic_lr=3e-5). The critic LR lives in
# ${megatron_config}, not here.
actor_lr=2e-6
weight_decay=0.01
clip_grad=1.0

# policy / value loss (verl: cliprange 0.2, cliprange_value 0.5, kl_coef 0.002)
eps_clip=0.2
eps_clip_high=0.2
value_clip=0.5
kl_coef=0.002
entropy_coef=0.0

# GAE (verl: gamma=1.0, lam=1.0)
gamma=1.0
lambd=1.0

# verl trainer.critic_warmup=10. The first N rollout steps train the critic only.
# Rollouts -- and therefore generate() -- still run every step; only the actor
# update is skipped (slime/train.py:61).
num_critic_only_steps=10

# rollout sampling -- keep top_p/top_k neutral so pi_rollout is the true model
# distribution (truncated sampling biases the IS ratios).
rollout_temperature=1.0
rollout_top_p=1.0
rollout_top_k=-1
val_temperature=0.7
val_top_p=0.95
val_n=4

# schedule
num_epoch=10
save_interval=20
eval_interval=5
########################### end user-adjustable ###########################

if [ ! -f "${SLIME_DIR}/train.py" ]; then
    echo "slime submodule missing at ${SLIME_DIR}. Run: git submodule update --init --recursive" >&2
    exit 1
fi

# PYTHONPATH must carry BOTH the ToolAgent root (for src.rollout.slime.*, which
# load_function imports inside the RolloutManager actor) and the slime submodule
# root. The submodule ROOT has no __init__.py, so with only $PROJECT_DIR on the
# path `import slime` resolves to an empty namespace package and
# slime.utils.types fails; the real package is $PROJECT_DIR/slime/slime/.
# Same shape as `$PROJECT_DIR:$PROJECT_DIR/verl` in scripts/run_ppo.sh.
SLIME_PYTHONPATH="${PROJECT_DIR}:${SLIME_DIR}:${MEGATRON_LM_DIR}"
export PYTHONPATH="${SLIME_PYTHONPATH}:${PYTHONPATH:-}"

NVLINK_COUNT=$(nvidia-smi topo -m 2>/dev/null | grep -o 'NV[0-9][0-9]*' | wc -l)
if [ "$NVLINK_COUNT" -gt 0 ]; then HAS_NVLINK=1; else HAS_NVLINK=0; fi
echo "HAS_NVLINK: $HAS_NVLINK (detected $NVLINK_COUNT NVLink references)"

source "${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"

CKPT_ARGS=(
   --hf-checkpoint "${MODEL_PATH}"
   --ref-load "${MODEL_PATH}_torch_dist"
   --load "${ckpt_dir}/${experiment_name}"
   --save "${ckpt_dir}/${experiment_name}"
   --save-interval ${save_interval}
)

# NOTE: no --apply-chat-template. The template is applied inside generate() with
# the per-sample tool schemas resolved from the row's envs, so the dataset has to
# reach the rollout as a raw message list.
#
# The slime rows (convert_to_slime_format in src/data/process_data.py) are keyed
# `label` / `metadata`, not verl's `reward_model` / `extra_info`, and hold their
# values as real objects rather than JSON strings. slime's Dataset keeps exactly one
# metadata column, so envs / initial_state / grade_fcn / final_state all have to live
# inside it -- that column is what reaches both generate() and the reward.
#
# No --dynamic-sampling-filter-path here: with n_samples_per_prompt=1 there is no
# within-group variance, so check_reward_nonzero_std would drop every group.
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
   # long multi-turn rollouts regrow the same prefix every turn; session affinity
   # keeps each sample pinned to the engine that already cached it.
   --router-policy consistent_hashing
)

# Eval also goes through generate(), so the eval file needs the same extra_info
# column -- without initial_state the eval rollout silently runs tool-free.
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
   --max-tokens-per-gpu ${MAX_TOKENS_PER_GPU}
)

# --advantage-estimator ppo MUST be a CLI flag, never a --custom-config-path key:
# use_critic is derived at arguments.py:1853 and the YAML is only applied at
# :1958, so a YAML value would leave use_critic=False and silently drop the critic.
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
   # megatron defaults to dropout 0.1
   --attention-dropout 0.0
   --hidden-dropout 0.0
   --accumulate-allreduce-grads-in-fp32
   --attention-softmax-in-fp32
   --attention-backend flash
)

# slime writes to $TENSORBOARD_DIR/<tb_project_name>/<tb_experiment_name>; the
# root comes from the environment, not a flag.
export TENSORBOARD_DIR="${TENSORBOARD_DIR:-$PROJECT_DIR/tensorboard_log}"
TENSORBOARD_ARGS=(
   --use-tensorboard
   --tb-project-name "${project_name}"
   --tb-experiment-name "${experiment_name}"
)

# The plug points. --reward-key score picks the scalar out of the dict that
# compute_tool_reward_fcn returns; the other keys (success/penalty/graded) stay
# on the sample for logging.
CUSTOM_ARGS=(
   --custom-config-path "${custom_config}"
   --custom-generate-function-path src.rollout.slime.generate.generate
   --custom-rm-path src.rollout.slime.reward.reward
   --reward-key score
)

ray start --head --node-ip-address "${MASTER_ADDR}" \
    --num-gpus "${NGPUS_PER_NODE}" --disable-usage-stats \
    --dashboard-host=0.0.0.0 --dashboard-port=8265

# working_dir is the ToolAgent root so that relative paths inside the custom
# config (environment_config_path) resolve and src/ ships to the workers. The
# heavy directories are excluded -- ray snapshots working_dir wholesale on every
# launch and would otherwise upload the datasets and checkpoints.
RUNTIME_ENV_JSON=$(cat <<EOF_JSON
{
  "working_dir": "${PROJECT_DIR}",
  "excludes": ["/.git", "/slime", "/verl", "/data", "/checkpoints", "/checkpoints_slime",
               "/sft_checkpoints", "/tensorboard_log", "/log", "/logs", "/log_rollout",
               "/log_validation", "/outputs", "/wandb", "**/__pycache__", "*.log",
               "/envs/judges", "/envs/research", "/envs/sketches"],
  "env_vars": {
    "PYTHONPATH": "${SLIME_PYTHONPATH}",
    "CUDA_DEVICE_MAX_CONNECTIONS": "1",
    "NCCL_NVLS_ENABLE": "${HAS_NVLINK}",
    "HF_HUB_OFFLINE": "1",
    "PYTHONUNBUFFERED": "1",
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
   "${PPO_ARGS[@]}" \
   "${OPTIMIZER_ARGS[@]}" \
   "${SGLANG_ARGS[@]}" \
   "${MISC_ARGS[@]}" \
   "${TENSORBOARD_ARGS[@]}" \
   "${CUSTOM_ARGS[@]}" \
   "$@"
