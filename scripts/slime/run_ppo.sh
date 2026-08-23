#!/usr/bin/env bash
# PPO (actor + critic, GAE) | Qwen3.5 (Dense + MoE) | slime + Megatron + SGLang | multi-turn tool agent.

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
export RAY_RUNTIME_ENV_IGNORE_GITIGNORE=1
unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY

export TRITON_CACHE_DIR="/tmp/triton_cache_mxubh"
rm -rf "$TRITON_CACHE_DIR"; mkdir -p "$TRITON_CACHE_DIR"

module load gcc/11.5 || true

########################### user-adjustable ###########################
# 1. Set slime and Megatron-LM dir
PROJECT_DIR="$PWD"
SLIME_DIR="$PROJECT_DIR/slime"
MEGATRON_LM_DIR=/data/user/mxubh/slime_build/Megatron-LM

# 2. Set model size with support for Qwen3.5-0.8B, 4B, 9B, 27B (dense) and 35B-A3B (MoE)
MODEL_SIZE=4B
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}
project_name=ToolAgent3.5-${MODEL_SIZE}
experiment_name=${project_name}-slime-ppo-exp7
ckpt_dir="$PROJECT_DIR/slime_checkpoints"

NNODES=1
NGPUS_PER_NODE=8
MASTER_ADDR=127.0.0.1

# 3. Set train, eval, and config files
train_files="$PROJECT_DIR/data/rl/toolagent_slime_rl.jsonl"
custom_config="$PROJECT_DIR/configs/slime/slime_config.yaml"
megatron_config="$PROJECT_DIR/configs/slime/megatron_roles.yaml"

# 4. Set batch size and rollout n
rollout_batch_size=64
n_samples_per_prompt=4
num_steps_per_rollout=2
global_batch_size=$((rollout_batch_size * n_samples_per_prompt / num_steps_per_rollout)) # rollouts per optimizer step

# 5. Set tp & cp & ep size for different model size
OFFLOAD_OPTIMIZER=0
case ${MODEL_SIZE} in
    0.8B) TP_SIZE=1; CP_SIZE=2; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=24576; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.80 ;;
    4B)   TP_SIZE=2; CP_SIZE=2; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=20480; ROLLOUT_GPUS_PER_ENGINE=1; MEM_FRACTION=0.60 ;;
    9B)   TP_SIZE=4; CP_SIZE=2; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=20480; ROLLOUT_GPUS_PER_ENGINE=2; MEM_FRACTION=0.55 ;;
    27B)  TP_SIZE=8; CP_SIZE=2; EP_SIZE=1; ETP_SIZE=1; MAX_TOKENS_PER_GPU=24576; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.55; OFFLOAD_OPTIMIZER=1 ;;
    35B)  TP_SIZE=2; CP_SIZE=2; EP_SIZE=8; ETP_SIZE=1; MAX_TOKENS_PER_GPU=20480; ROLLOUT_GPUS_PER_ENGINE=4; MEM_FRACTION=0.50; OFFLOAD_OPTIMIZER=1 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

# 6. Set context, response, and prompt length
max_context_length=40960
max_response_length=16384
max_prompt_length=$((max_context_length - max_response_length))

# 7. Set training parameters
actor_lr=3e-6
weight_decay=0.01
clip_grad=1.0

eps_clip=0.2
value_clip=1.0
kl_coef=0.0
kl_loss_coef=0.01
kl_loss_type=low_var_kl
entropy_coef=0.0

gamma=1.0
lambd=1.0

actor_lr_warmup_iters=20
num_critic_only_steps=20

rollout_temperature=1.0
rollout_top_p=1.0
rollout_top_k=-1

num_rollout=80
save_interval=20
eval_interval=10

# 8. Set rollout log for debugging
debug_rollout_data_path="$PROJECT_DIR/log_rollout/${experiment_name}/rollout_data/{rollout_id}.pt"

############################### validation ###############################
# Read-only: nothing is created on disk until every check below has passed.
die() { echo "❌ $*" >&2; exit 1; }

WORLD_SIZE=$((NNODES * NGPUS_PER_NODE))
base_save="${ckpt_dir}/${experiment_name}"
model_script="${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"

# slime submodule must be checked out.
[ -f "${SLIME_DIR}/train.py" ] || die "slime submodule missing at ${SLIME_DIR}; run: git submodule update --init --recursive"
# Model definition script for this MODEL_SIZE must exist.
[ -f "${model_script}" ] || {
   echo "Available MODEL_SIZE values:" >&2
   ls "${SLIME_DIR}/scripts/models/" | grep '^qwen3\.5-' | sed 's/^qwen3\.5-/  /; s/\.sh$//' >&2 || true
   die "no slime model definition for MODEL_SIZE=${MODEL_SIZE} at ${model_script}"
}
# HF checkpoint dir must exist.
[ -d "${MODEL_PATH}" ] || die "HF checkpoint not found at ${MODEL_PATH}"
# torch_dist checkpoint (--ref-load) must exist.
[ -d "${MODEL_PATH}_torch_dist" ] || die "torch_dist checkpoint not found at ${MODEL_PATH}_torch_dist (--ref-load); convert it first, see scripts/slime/convert/"
# Train file must exist.
[ -f "${train_files}" ] || die "train file not found at ${train_files}"
# Custom (tool/reward/eval) config must exist.
[ -f "${custom_config}" ] || die "custom config not found at ${custom_config}"
# Megatron role-override config must exist.
[ -f "${megatron_config}" ] || die "megatron role config not found at ${megatron_config}"

# Megatron needs WORLD_SIZE divisible by TP*CP*PP.
[ $((WORLD_SIZE % (TP_SIZE * CP_SIZE))) -eq 0 ] || die "TP_SIZE*CP_SIZE = $((TP_SIZE * CP_SIZE)) does not divide WORLD_SIZE ${WORLD_SIZE}"
# MoE needs WORLD_SIZE divisible by EP*ETP.
[ $((WORLD_SIZE % (EP_SIZE * ETP_SIZE))) -eq 0 ] || die "EP_SIZE*ETP_SIZE = $((EP_SIZE * ETP_SIZE)) does not divide WORLD_SIZE ${WORLD_SIZE}"
# Each rollout engine must claim whole GPUs.
[ $((NGPUS_PER_NODE % ROLLOUT_GPUS_PER_ENGINE)) -eq 0 ] || die "ROLLOUT_GPUS_PER_ENGINE ${ROLLOUT_GPUS_PER_ENGINE} does not divide NGPUS_PER_NODE ${NGPUS_PER_NODE}"

# CP is the only axis splitting a single sequence, so the longest trajectory must fit CP_SIZE*MAX_TOKENS_PER_GPU or it OOMs mid-run instead of failing here.
[ "${max_context_length}" -le $((CP_SIZE * MAX_TOKENS_PER_GPU)) ] || die "max_context_length ${max_context_length} exceeds CP_SIZE*MAX_TOKENS_PER_GPU = $((CP_SIZE * MAX_TOKENS_PER_GPU))"
# Response length must leave room for a prompt within the context window.
[ "${max_response_length}" -lt "${max_context_length}" ] || die "max_response_length ${max_response_length} leaves no room for a prompt under max_context_length ${max_context_length}"

# global_batch_size is an integer division, so a non-divisible product would silently drop trajectories.
[ $((rollout_batch_size * n_samples_per_prompt % num_steps_per_rollout)) -eq 0 ] || die "num_steps_per_rollout ${num_steps_per_rollout} does not divide rollout_batch_size*n_samples_per_prompt = $((rollout_batch_size * n_samples_per_prompt))"

# Render the critic's __RUN_DIR__ overrides once; setup below writes this same string to disk.
critic_yaml=$(sed "s|__RUN_DIR__|${base_save%/}|g" "${megatron_config}")
for key in save load; do
   critic_path=$(printf '%s\n' "${critic_yaml}" | grep -oP "^\s*${key}:\s*\K\S+" || true)
   # Critic must override save/load, or it deepcopies the actor's and both write the same directory.
   [ -n "${critic_path}" ] || die "megatron_roles.yaml must override the critic's '${key}'"
   # Path must be absolute -- relative paths resolve against the ray worker's ephemeral runtime-env dir.
   case "${critic_path}" in /*) ;; *) die "critic ${key} '${critic_path}' must be absolute" ;; esac
   # Path must not collide with the actor's own save/load directory.
   [ "${critic_path%/}" != "${base_save%/}" ] || die "critic ${key} '${critic_path}' collides with the actor's --${key}"
   # Path must be scoped to this experiment, not a stale name reused from a previous run.
   case "${critic_path}" in *"${experiment_name}"*) ;; *) die "critic ${key} '${critic_path}' does not contain '${experiment_name}'; use the __RUN_DIR__ placeholder" ;; esac
   printf -v "critic_${key}_path" '%s' "${critic_path}"
done

# num_critic_only_steps (rollouts) must outlast the critic's lr warmup (optimizer steps), or the actor unfreezes against an untrained critic and EOS gets suppressed.
critic_warmup=$(printf '%s\n' "${critic_yaml}" | grep -oP '^\s*lr_warmup_iters:\s*\K\S+' || echo 0)
critic_warmup_rollouts=$(( (critic_warmup + num_steps_per_rollout - 1) / num_steps_per_rollout ))
[ "${num_critic_only_steps}" -gt "${critic_warmup_rollouts}" ] || die "num_critic_only_steps (${num_critic_only_steps} rollouts) must exceed the critic's lr warmup (${critic_warmup} iters / ${num_steps_per_rollout} = ${critic_warmup_rollouts} rollouts)"

################################## setup ##################################
SLIME_PYTHONPATH="${PROJECT_DIR}:${SLIME_DIR}:${MEGATRON_LM_DIR}"
export PYTHONPATH="${SLIME_PYTHONPATH}:${PYTHONPATH:-}"

NVLINK_COUNT=$(nvidia-smi topo -m 2>/dev/null | grep -o 'NV[0-9][0-9]*' | wc -l)
if [ "$NVLINK_COUNT" -gt 0 ]; then HAS_NVLINK=1; else HAS_NVLINK=0; fi
echo "HAS_NVLINK: $HAS_NVLINK (detected $NVLINK_COUNT NVLink references)"

# Defines MODEL_ARGS.
source "${model_script}"

# Timestamped dir per launch, so the config a checkpoint was produced under travels with it; resumes add a dir, never overwrite.
launch_stamp="$(date -u +%Y%m%dT%H%M%SZ)"
config_dump_dir="${base_save}/run_config/${launch_stamp}"
mkdir -p "${config_dump_dir}"

# Point slime at the rendered copy (validated above), keeping the source for the dump.
megatron_config_src="${megatron_config}"
megatron_config="${config_dump_dir}/megatron_roles.rendered.yaml"
printf '%s\n' "${critic_yaml}" > "${megatron_config}"

################################ arguments ################################
CKPT_ARGS=(
   --hf-checkpoint "${MODEL_PATH}"
   --ref-load "${MODEL_PATH}_torch_dist"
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
   --pipeline-model-parallel-size 1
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
   --value-clip ${value_clip}
   --kl-coef ${kl_coef}
   --use-kl-loss
   --kl-loss-coef ${kl_loss_coef}
   --kl-loss-type ${kl_loss_type}
   --entropy-coef ${entropy_coef}
   --num-critic-only-steps ${num_critic_only_steps}
   # Decoupled GAE (advantages at args.lambd, critic targets at MC returns) with shift-only centering over DP+CP.
   --custom-advantage-function-path src.rollout.slime.advantage.compute_decoupled_gae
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
   # 0.98, not Megatron's 0.999 -- with clipped critic steps, 0.999 keeps second moments stale for ~1000 steps.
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

DUMP_ARGS=()
if [ -n "${debug_rollout_data_path}" ]; then
   DUMP_ARGS=(
      --save-debug-rollout-data "${debug_rollout_data_path}"
   )
fi

TRAIN_ARGS=(
   --actor-num-nodes ${NNODES}
   --actor-num-gpus-per-node ${NGPUS_PER_NODE}
   --colocate
   "${MODEL_ARGS[@]}"
   "${CKPT_ARGS[@]}"
   "${ROLLOUT_ARGS[@]}"
   "${EVAL_ARGS[@]}"
   "${PERF_ARGS[@]}"
   "${OFFLOAD_ARGS[@]}"
   "${PPO_ARGS[@]}"
   "${OPTIMIZER_ARGS[@]}"
   "${SGLANG_ARGS[@]}"
   "${MISC_ARGS[@]}"
   "${TENSORBOARD_ARGS[@]}"
   "${CUSTOM_ARGS[@]}"
   "${DUMP_ARGS[@]}"
   "$@"
)

RUNTIME_ENV_JSON=$(cat <<EOF_JSON
{
  "working_dir": "${PROJECT_DIR}",
  "excludes": ["/.git", "/slime", "/verl", "/data", "/checkpoints", "/checkpoints_slime", "/slime_checkpoints",
               "/sft_checkpoints", "/tensorboard_log", "/log", "/logs", "/log_rollout",
               "/log_validation", "/outputs", "/wandb", "**/__pycache__", "*.log",
               "/envs/judges", "/envs/research", "/envs/sketches"],
  "env_vars": {
    "PYTHONPATH": "${SLIME_PYTHONPATH}",
    "BFCL_EVAL_DATA_DIR": "${PROJECT_DIR}/data/bfcl_v3",
    "CUDA_DEVICE_MAX_CONNECTIONS": "1",
    "NCCL_NVLS_ENABLE": "0",
    "HF_HUB_OFFLINE": "1",
    "PYTHONUNBUFFERED": "1",
    "TENSORBOARD_DIR": "${TENSORBOARD_DIR}",
    "LOGGING_LEVEL": "INFO",
    "SGLANG_ENABLE_LOGITS_PROCESSER_CHUNK": "1",
    "SGLANG_LOGITS_PROCESSER_CHUNK_SIZE": "1024"
  }
}
EOF_JSON
)

############################ training-config dump ############################
cp "$0" "${config_dump_dir}/run_ppo.sh"
cp "${megatron_config_src}" "${config_dump_dir}/megatron_roles.yaml"
cp "${custom_config}" "${config_dump_dir}/slime_config.yaml"
env_config_rel=$(grep -oP '^\s*environment_config_path:\s*\K\S+' "${custom_config}" || true)
if [ -n "${env_config_rel}" ] && [ -f "${PROJECT_DIR}/${env_config_rel}" ]; then
   cp "${PROJECT_DIR}/${env_config_rel}" "${config_dump_dir}/$(basename "${env_config_rel}")"
fi

printf '%s\n' "${TRAIN_ARGS[@]}" > "${config_dump_dir}/train_args.txt"
{
   echo "#!/usr/bin/env bash"
   echo "# Resolved slime invocation for ${experiment_name} (launched ${launch_stamp})."
   echo "# Reference only: it does not recreate the ray cluster or the runtime env."
   printf 'python3 %q \\\n' "${SLIME_DIR}/train.py"
   printf '   %q \\\n' "${TRAIN_ARGS[@]}"
   echo '   "$@"'
} > "${config_dump_dir}/train_command.sh"
chmod +x "${config_dump_dir}/train_command.sh"

printf '%s\n' "${RUNTIME_ENV_JSON}" > "${config_dump_dir}/ray_runtime_env.json"

git_rev=$(git -C "${PROJECT_DIR}" rev-parse HEAD 2>/dev/null || echo unknown)
git_dirty=$(git -C "${PROJECT_DIR}" status --porcelain 2>/dev/null | head -c 1)
slime_rev=$(git -C "${SLIME_DIR}" rev-parse HEAD 2>/dev/null || echo unknown)
# Record the diff itself -- the working tree is almost always dirty mid-experiment, so the sha alone can't identify what ran.
git -C "${PROJECT_DIR}" diff HEAD > "${config_dump_dir}/repo.diff" 2>/dev/null || true

cat > "${config_dump_dir}/run_meta.json" <<EOF_META
{
  "experiment_name": "${experiment_name}",
  "project_name": "${project_name}",
  "algorithm": "ppo",
  "launched_at_utc": "${launch_stamp}",
  "launched_by": "$(whoami)",
  "launch_host": "$(hostname)",
  "launcher": "$0",
  "code": {
    "toolagent_commit": "${git_rev}",
    "toolagent_dirty": $( [ -n "${git_dirty}" ] && echo true || echo false ),
    "slime_commit": "${slime_rev}",
    "megatron_lm_dir": "${MEGATRON_LM_DIR}"
  },
  "model": {
    "model_size": "${MODEL_SIZE}",
    "hf_checkpoint": "${MODEL_PATH}",
    "ref_load": "${MODEL_PATH}_torch_dist",
    "model_script": "${model_script}"
  },
  "paths": {
    "save": "${base_save}",
    "load": "${base_save}",
    "critic_save": "${critic_save_path}",
    "critic_load": "${critic_load_path}",
    "megatron_config": "${megatron_config}",
    "train_files": "${train_files}",
    "tensorboard_dir": "${TENSORBOARD_DIR}",
    "rollout_dump": "${debug_rollout_data_path}"
  },
  "parallelism": {
    "nnodes": ${NNODES},
    "ngpus_per_node": ${NGPUS_PER_NODE},
    "world_size": ${WORLD_SIZE},
    "tensor_model_parallel_size": ${TP_SIZE},
    "context_parallel_size": ${CP_SIZE},
    "pipeline_model_parallel_size": 1,
    "expert_model_parallel_size": ${EP_SIZE},
    "expert_tensor_parallel_size": ${ETP_SIZE},
    "max_tokens_per_gpu": ${MAX_TOKENS_PER_GPU},
    "rollout_gpus_per_engine": ${ROLLOUT_GPUS_PER_ENGINE},
    "sglang_mem_fraction_static": ${MEM_FRACTION},
    "optimizer_cpu_offload": $( [ "${OFFLOAD_OPTIMIZER}" = "1" ] && echo true || echo false )
  },
  "batching": {
    "rollout_batch_size": ${rollout_batch_size},
    "n_samples_per_prompt": ${n_samples_per_prompt},
    "num_steps_per_rollout": ${num_steps_per_rollout},
    "global_batch_size": ${global_batch_size},
    "num_rollout": ${num_rollout},
    "save_interval": ${save_interval},
    "eval_interval": ${eval_interval}
  },
  "lengths": {
    "max_context_length": ${max_context_length},
    "max_prompt_length": ${max_prompt_length},
    "max_response_length": ${max_response_length}
  },
  "ppo": {
    "actor_lr": ${actor_lr},
    "weight_decay": ${weight_decay},
    "clip_grad": ${clip_grad},
    "actor_lr_warmup_iters": ${actor_lr_warmup_iters},
    "num_critic_only_steps": ${num_critic_only_steps},
    "eps_clip": ${eps_clip},
    "value_clip": ${value_clip},
    "kl_coef": ${kl_coef},
    "kl_loss_coef": ${kl_loss_coef},
    "kl_loss_type": "${kl_loss_type}",
    "entropy_coef": ${entropy_coef},
    "gamma": ${gamma},
    "lambd": ${lambd}
  },
  "sampling": {
    "temperature": ${rollout_temperature},
    "top_p": ${rollout_top_p},
    "top_k": ${rollout_top_k}
  }
}
EOF_META

echo "Training configuration dumped to ${config_dump_dir}"
########################### end training-config dump ###########################

ray start --head --node-ip-address "${MASTER_ADDR}" \
    --num-gpus "${NGPUS_PER_NODE}" --disable-usage-stats \
    --dashboard-host=0.0.0.0 --dashboard-port=8265

ray job submit --address="http://127.0.0.1:8265" \
   --runtime-env-json="${RUNTIME_ENV_JSON}" \
   -- python3 "${SLIME_DIR}/train.py" \
   "${TRAIN_ARGS[@]}"
