#!/usr/bin/env bash
# PPO | Qwen3 & Qwen3.5 | SGLang/vLLM
set -xeuo pipefail

unset ROCR_VISIBLE_DEVICES HIP_VISIBLE_DEVICES
export HF_HUB_OFFLINE=1
export CUDA_VISIBLE_DEVICES=0,1,2,3,4,5,6,7
export TRITON_CACHE_DIR="/tmp/triton_cache_mxubh"
rm -rf "$TRITON_CACHE_DIR"; mkdir -p "$TRITON_CACHE_DIR"

module load gcc/11.5

########################### user-adjustable ###########################
INFER_BACKEND=sglang

PROJECT_DIR="$PWD"
export PYTHONPATH="$PROJECT_DIR:$PROJECT_DIR/verl:${PYTHONPATH:-}"

# model / experiment
MODEL_SIZE=${MODEL_SIZE:-4B}   # 2B, 4B or 9B
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}
CRITIC_MODEL_PATH=${CRITIC_MODEL_PATH:-$MODEL_PATH}
project_name=ToolAgent3.5-${MODEL_SIZE}
experiment_name=${project_name}-RL-ppo
ckpt_dir=/data/user/mxubh/ToolAgent/checkpoints

NNODES=1
NGPUS_PER_NODE=8

# reward path
reward_path=src/rewards/tool_reward_fcn.py
reward_name=compute_tool_reward_fcn

# data
train_files=data/rl/toolagent_train.jsonl
val_files=data/rl/toolagent_val.jsonl
env_config=configs/environment_config_v1.json

# sequence lengths
max_prompt_length=32768
max_response_length=16384

# batching / parallelism
train_batch_size=16
ppo_mini_batch_size=8
use_dynamic_bsz=True
ppo_micro_batch_size_per_gpu=1

# max_token_len_per_gpu * sp_size must be >= max_prompt_length + max_response_length
case ${MODEL_SIZE} in
    2B) sp_size=2; max_token_len_per_gpu=32768; rollout_gpu_mem_util=0.7;  critic_offload=False ;;
    4B) sp_size=2; max_token_len_per_gpu=24576; rollout_gpu_mem_util=0.6;  critic_offload=False ;;
    9B) sp_size=4; max_token_len_per_gpu=12288; rollout_gpu_mem_util=0.45; critic_offload=True  ;;
    *)  echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

# optim
actor_lr=1e-6
critic_lr=1e-5
lr_warmup_ratio=0.0
kl_coef=0.001
gamma=1.0
lam=1.0

# rollout
rollout_tp=1
rollout_n=1
rollout_temperature=0.7
val_temperature=0.7
val_n=1

# multi-turn tool use
tool_format=qwen3_coder
max_assistant_turns=16
max_tool_response_length=1024

# schedule
critic_warmup=5
total_epochs=10
save_freq=-1
test_freq=5
val_before_train=True
########################### end user-adjustable ###########################

ALGORITHM=(
    algorithm.adv_estimator=gae
    algorithm.gamma=${gamma}
    algorithm.lam=${lam}
    algorithm.use_kl_in_reward=True
    algorithm.kl_penalty=low_var_kl
    algorithm.kl_ctrl.type=fixed
    algorithm.kl_ctrl.kl_coef=${kl_coef}
)

DATA=(
    data.train_files="$train_files"
    data.val_files="$val_files"
    data.train_batch_size=${train_batch_size}
    data.prompt_key=prompt
    data.return_raw_chat=True
    data.shuffle=True
    data.max_prompt_length=${max_prompt_length}
    data.max_response_length=${max_response_length}
    data.filter_overlong_prompts=True
    data.truncation=error
    data.tool_config_path="$env_config"
)

REWARD=(
    reward.custom_reward_function.path=${reward_path}
    reward.custom_reward_function.name=${reward_name}
    +reward.custom_reward_function.reward_kwargs.tool_format=${tool_format}
    +reward.custom_reward_function.reward_kwargs.trace_weight=0.5
    +reward.custom_reward_function.reward_kwargs.state_weight=0.5
)

MODEL=(
    actor_rollout_ref.model.path="$MODEL_PATH"
    actor_rollout_ref.model.use_fused_kernels=True
    actor_rollout_ref.model.use_remove_padding=True
    actor_rollout_ref.model.enable_gradient_checkpointing=True
)

ACTOR=(
    actor_rollout_ref.actor.optim.lr=${actor_lr}
    actor_rollout_ref.actor.optim.lr_warmup_steps_ratio=${lr_warmup_ratio}
    actor_rollout_ref.actor.ppo_mini_batch_size=${ppo_mini_batch_size}
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
    actor_rollout_ref.actor.use_dynamic_bsz=${use_dynamic_bsz}
    actor_rollout_ref.actor.ppo_max_token_len_per_gpu=${max_token_len_per_gpu}
    actor_rollout_ref.actor.ulysses_sequence_parallel_size=${sp_size}
    actor_rollout_ref.actor.use_kl_loss=False
    actor_rollout_ref.actor.entropy_coeff=0
    actor_rollout_ref.actor.fsdp_config.param_offload=False
    actor_rollout_ref.actor.fsdp_config.optimizer_offload=False
)

ROLLOUT=(
    actor_rollout_ref.rollout.name=${INFER_BACKEND}
    actor_rollout_ref.rollout.mode=async
    actor_rollout_ref.rollout.tensor_model_parallel_size=${rollout_tp}
    actor_rollout_ref.rollout.gpu_memory_utilization=${rollout_gpu_mem_util}
    actor_rollout_ref.rollout.max_num_batched_tokens=${max_token_len_per_gpu}
    actor_rollout_ref.rollout.n=${rollout_n}
    actor_rollout_ref.rollout.temperature=${rollout_temperature}
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=8
    actor_rollout_ref.rollout.val_kwargs.do_sample=True
    actor_rollout_ref.rollout.val_kwargs.temperature=${val_temperature}
    actor_rollout_ref.rollout.val_kwargs.top_p=0.95
    actor_rollout_ref.rollout.val_kwargs.n=${val_n}
    actor_rollout_ref.rollout.trace.backend=tensorboard
    actor_rollout_ref.rollout.trace.token2text=True
    actor_rollout_ref.rollout.agent.default_agent_loop=tool_agent
    actor_rollout_ref.rollout.multi_turn.format=${tool_format}
    actor_rollout_ref.rollout.multi_turn.max_assistant_turns=${max_assistant_turns}
    actor_rollout_ref.rollout.multi_turn.max_tool_response_length=${max_tool_response_length}
    actor_rollout_ref.rollout.multi_turn.tool_config_path="$env_config"
)

REF=(
    actor_rollout_ref.ref.log_prob_micro_batch_size_per_gpu=8
    actor_rollout_ref.ref.fsdp_config.param_offload=True
)

CRITIC=(
    critic.model.path="$CRITIC_MODEL_PATH"
    critic.model.use_remove_padding=True
    critic.model.enable_gradient_checkpointing=True
    critic.optim.lr=${critic_lr}
    critic.optim.lr_warmup_steps_ratio=${lr_warmup_ratio}
    critic.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
    critic.use_dynamic_bsz=${use_dynamic_bsz}
    critic.ppo_max_token_len_per_gpu=${max_token_len_per_gpu}
    critic.ulysses_sequence_parallel_size=${sp_size}
    critic.fsdp.param_offload=${critic_offload}
    critic.fsdp.optimizer_offload=${critic_offload}
)

TRAINER=(
    trainer.critic_warmup=${critic_warmup}
    trainer.logger='["console","tensorboard"]'
    trainer.project_name=${project_name}
    trainer.experiment_name=${experiment_name}
    trainer.n_gpus_per_node=${NGPUS_PER_NODE}
    trainer.nnodes=${NNODES}
    trainer.save_freq=${save_freq}
    trainer.test_freq=${test_freq}
    trainer.total_epochs=${total_epochs}
    trainer.val_before_train=${val_before_train}
    trainer.log_val_generations=20
    trainer.default_local_dir=${ckpt_dir}/${experiment_name}
    trainer.resume_mode=auto # auto or resume_path
    # trainer.resume_from_path=/data/user/mxubh/verl/checkpoints/...
    trainer.max_actor_ckpt_to_keep=3
    trainer.max_critic_ckpt_to_keep=3
    trainer.validation_data_dir=log_validation/${experiment_name}
    trainer.rollout_data_dir=log_rollout/${experiment_name}
)

python3 -m verl.trainer.main_ppo \
    "${ALGORITHM[@]}" \
    "${REWARD[@]}" \
    "${DATA[@]}" \
    "${MODEL[@]}" \
    "${ACTOR[@]}" \
    "${ROLLOUT[@]}" \
    "${REF[@]}" \
    "${CRITIC[@]}" \
    "${TRAINER[@]}" \
    "$@"
