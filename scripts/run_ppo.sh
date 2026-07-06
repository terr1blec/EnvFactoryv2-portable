#!/usr/bin/env bash
# PPO | Qwen3 | vLLM/SGLang

set -xeuo pipefail
unset ROCR_VISIBLE_DEVICES
unset HIP_VISIBLE_DEVICES
export HF_HUB_OFFLINE=1
export CUDA_VISIBLE_DEVICES=0,1,2,3,4,5,6,7
module load gcc/11.5

########################### user-adjustable ###########################
INFER_BACKEND=vllm

PROJECT_DIR="$PWD"
# Pin `import verl` to the vendored submodule and make `import src.*` work in the
# driver AND every Ray worker (reward fn + tool manager live under src/).
export PYTHONPATH="$PROJECT_DIR:$PROJECT_DIR/verl:${PYTHONPATH:-}"

MODEL_PATH=/data/user/mxubh/models/Qwen3/Qwen3-4B
project_name=ToolAgent-4B
experiment_name=${project_name}-RL-ppo

CRITIC_MODEL_PATH=${CRITIC_MODEL_PATH:-$MODEL_PATH}

NNODES=1
NGPUS_PER_NODE=8

train_files=data/rl/toolagent_train.jsonl
val_files=data/rl/toolagent_val.jsonl
env_config=configs/environment_config.json

train_batch_size=256
ppo_mini_batch_size=64
ppo_micro_batch_size_per_gpu=1
max_prompt_length=16384
max_response_length=8192

actor_lr=1e-6
critic_lr=1e-5
kl_coef=0.001
gamma=1.0
lam=1.0

rollout_tp=1
rollout_gpu_mem_util=0.6
rollout_n=1
rollout_temperature=0.7

tool_format=hermes
max_assistant_turns=8
max_tool_response_length=1024

total_epochs=10
save_freq=10
test_freq=5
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

REWARD=(
    reward.custom_reward_function.path=src/tools/tool_reward.py
    reward.custom_reward_function.name=compute_tool_reward
    +reward.custom_reward_function.reward_kwargs.tool_format=${tool_format}
    +reward.custom_reward_function.reward_kwargs.trace_weight=0.5
    +reward.custom_reward_function.reward_kwargs.state_weight=0.5
)

DATA=(
    data.train_files="$train_files"
    data.val_files="$val_files"
    data.train_batch_size=${train_batch_size}
    data.prompt_key=prompt
    data.return_raw_chat=True
    data.max_prompt_length=${max_prompt_length}
    data.max_response_length=${max_response_length}
    data.filter_overlong_prompts=True
    data.truncation='error'
    data.tool_config_path="$env_config"
)

MODEL=(
    actor_rollout_ref.model.path="$MODEL_PATH"
    actor_rollout_ref.model.use_fused_kernels=True
    actor_rollout_ref.model.use_remove_padding=True
    actor_rollout_ref.model.enable_gradient_checkpointing=True
)

ACTOR=(
    actor_rollout_ref.actor.optim.lr=${actor_lr}
    actor_rollout_ref.actor.ppo_mini_batch_size=${ppo_mini_batch_size}
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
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
    actor_rollout_ref.rollout.n=${rollout_n}
    actor_rollout_ref.rollout.temperature=${rollout_temperature}
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=8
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
    critic.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
    critic.model.fsdp_config.param_offload=False
    critic.model.fsdp_config.optimizer_offload=False
)

TRAINER=(
    trainer.critic_warmup=0
    trainer.logger='["console","tensorboard"]'
    trainer.project_name=${project_name}
    trainer.experiment_name=${experiment_name}
    trainer.n_gpus_per_node=${NGPUS_PER_NODE}
    trainer.nnodes=${NNODES}
    trainer.save_freq=${save_freq}
    trainer.test_freq=${test_freq}
    trainer.total_epochs=${total_epochs}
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

# trainer.resume_mode=resume_path \
# trainer.resume_from_path=/data/user/mxubh/verl/checkpoints/... \
# gpu_memory_utilization: 8b: 0.6; 4b: 0.85 1.7b: 0.9
