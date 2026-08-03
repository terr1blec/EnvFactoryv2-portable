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

# tensorboard output root (trainer.logger writes to tensorboard_log/<project>/<experiment>)
# export TENSORBOARD_DIR=/data/user/mxubh/ToolAgent/tensorboard_log

# model / experiment
MODEL_SIZE=${MODEL_SIZE:-4B}   # 2B, 4B or 9B
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}
CRITIC_MODEL_PATH=${CRITIC_MODEL_PATH:-$MODEL_PATH}
project_name=ToolAgent3.5-${MODEL_SIZE}
# Bump the suffix for every new experiment. checkpoints/, log_rollout/, log_validation/ and
# the tensorboard run are ALL keyed on this name -- reusing it makes resume_mode=auto silently
# resume the previous experiment's checkpoint and overwrite its logs (Exp 3, doc Problem 0).
experiment_name=${project_name}-RL-ppo-exp4
ckpt_dir=/data/user/mxubh/ToolAgent/checkpoints

NNODES=1
NGPUS_PER_NODE=8

# reward path
reward_path=src/rewards/tool_reward_fcn.py
reward_name=compute_tool_reward_fcn
reward_num_workers=8             # parallel reward-manager workers (grade_fcn compile/exec), separate from agent_num_workers

# data
train_files=data/rl/toolagent_train.jsonl
val_files=data/rl/toolagent_val.jsonl
environment_config_path=configs/environment_config_v1.json
data_seed=42                    # was unset -> non-reproducible shuffling
filter_prompts_workers=8        # tokenizes every prompt at startup; 1 is single-process

# sequence lengths
max_prompt_length=32768
max_response_length=16384

# batching / parallelism
train_batch_size=32
ppo_mini_batch_size=32

use_dynamic_bsz=True
ppo_micro_batch_size_per_gpu=1  # only consulted when use_dynamic_bsz=False

# FSDP strategy: fsdp (FSDP1) or fsdp2. fsdp2 has lower memory and better offload.
fsdp_strategy=fsdp2

# max_token_len_per_gpu * sp_size must be >= max_prompt_length + max_response_length
# infer_token_len_per_gpu covers forward-only passes (old_log_prob / ref / critic value),
# which store no activations and so tolerate ~2x the training budget.
case ${MODEL_SIZE} in
    2B) sp_size=2; max_token_len_per_gpu=32768; infer_token_len_per_gpu=65536; rollout_gpu_mem_util=0.7;  critic_offload=False ;;
    4B) sp_size=2; max_token_len_per_gpu=24576; infer_token_len_per_gpu=49152; rollout_gpu_mem_util=0.6;  critic_offload=False ;;
    9B) sp_size=4; max_token_len_per_gpu=12288; infer_token_len_per_gpu=24576; rollout_gpu_mem_util=0.45; critic_offload=True  ;;
    *)  echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac

# optim
actor_lr=2e-6
critic_lr=3e-5
lr_warmup_ratio=0.0
lr_scheduler_type=constant      # constant, cosine, linear, ...
weight_decay=0.01
clip_grad=1.0
critic_clip_grad=10.0
kl_coef=0.002
gamma=1.0
lam=1.0                         # 1.0 = Monte-Carlo GAE (verl LLM convention); 0.95 lowers variance

# policy loss
clip_ratio_low=0.2
clip_ratio_high=0.2
cliprange_value=0.5
loss_agg_mode=token-mean        # token-mean | seq-mean-token-sum | seq-mean-token-mean | seq-mean-token-sum-norm
entropy_coeff=0

# rollout correction (verl 0.8.0) -- corrects the SGLang-vs-FSDP logprob mismatch
# that destabilises long multi-turn RL. Requires rollout.calculate_log_probs=True,
# which is wired in automatically below when rollout_is != null.
rollout_is=token                # null | token | sequence
rollout_is_threshold=2.0        # TIS upper bound, or "0.5_5.0" for IcePop bounds
rollout_is_batch_normalize=false # normalize IS weights to mean=1.0 before applying threshold

# rollout
rollout_tp=1
rollout_n=1
rollout_temperature=1.0
rollout_top_p=1.0               # keep at 1.0/-1 so pi_rollout is the true model
rollout_top_k=-1                # distribution -- truncated sampling biases the IS ratios
val_temperature=0.7
val_top_p=0.95
val_top_k=-1
val_n=4
max_model_len=$((max_prompt_length + max_response_length))
max_num_batched_tokens=16384    # vLLM/TRT-LLM only; SGLang ignores it
agent_num_workers=16            # asyncio agent-loop workers driving concurrent rollouts

# multi-turn tool use
tool_format=qwen3_coder
# 16 -> 24 cut at-cap rollouts 37.7% -> 18.3% for +5% step time; 24 still binds. Kept in sync
# with run_grpo.sh so the two arms stay comparable.
max_assistant_turns=32
max_tool_response_length=1024

# schedule
critic_warmup=10
total_epochs=10
save_freq=20
test_freq=5
val_before_train=True
# disable = always start fresh. Second guard alongside the experiment_name bump; `auto` will
# resume any checkpoint left under default_local_dir and silently restore its optimizer/LR
# state over this script's values.
resume_mode=disable             # disable, auto or resume_path
resume_from_path=                # only used when resume_mode=resume_path, e.g. /data/user/mxubh/verl/checkpoints/...
########################### end user-adjustable ###########################

# rollout correction needs the rollout engine to return logprobs
if [[ "${rollout_is}" == "null" ]]; then
    calculate_log_probs=False
else
    calculate_log_probs=True
fi

ALGORITHM=(
    algorithm.adv_estimator=gae
    algorithm.gamma=${gamma}
    algorithm.lam=${lam}
    algorithm.use_kl_in_reward=True
    algorithm.kl_penalty=low_var_kl
    algorithm.kl_ctrl.type=fixed
    algorithm.kl_ctrl.kl_coef=${kl_coef}
    algorithm.rollout_correction.rollout_is=${rollout_is}
    algorithm.rollout_correction.rollout_is_threshold=${rollout_is_threshold}
    algorithm.rollout_correction.rollout_is_batch_normalize=${rollout_is_batch_normalize}
)

DATA=(
    data.train_files="$train_files"
    data.val_files="$val_files"
    data.train_batch_size=${train_batch_size}
    data.prompt_key=prompt
    data.return_raw_chat=True
    data.shuffle=True
    data.seed=${data_seed}
    data.max_prompt_length=${max_prompt_length}
    data.max_response_length=${max_response_length}
    data.filter_overlong_prompts=True
    data.filter_overlong_prompts_workers=${filter_prompts_workers}
    data.truncation=error
    +data.environment_config_path="$environment_config_path"
)

REWARD=(
    reward.custom_reward_function.path=${reward_path}
    reward.custom_reward_function.name=${reward_name}
    reward.num_workers=${reward_num_workers}
    +reward.custom_reward_function.reward_kwargs.tool_format=${tool_format}
    +reward.custom_reward_function.reward_kwargs.trace_weight=0.5
    +reward.custom_reward_function.reward_kwargs.state_weight=0.5
    +reward.custom_reward_function.reward_kwargs.success_bonus=0.3
)

MODEL=(
    actor_rollout_ref.model.path="$MODEL_PATH"
    actor_rollout_ref.model.use_fused_kernels=True
    actor_rollout_ref.model.use_remove_padding=True
    actor_rollout_ref.model.enable_gradient_checkpointing=True
)

ACTOR=(
    actor_rollout_ref.actor.strategy=${fsdp_strategy}
    actor_rollout_ref.actor.optim.lr=${actor_lr}
    actor_rollout_ref.actor.optim.lr_warmup_steps_ratio=${lr_warmup_ratio}
    actor_rollout_ref.actor.optim.lr_scheduler_type=${lr_scheduler_type}
    actor_rollout_ref.actor.optim.weight_decay=${weight_decay}
    actor_rollout_ref.actor.optim.clip_grad=${clip_grad}
    actor_rollout_ref.actor.ppo_mini_batch_size=${ppo_mini_batch_size}
    actor_rollout_ref.actor.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
    actor_rollout_ref.actor.use_dynamic_bsz=${use_dynamic_bsz}
    actor_rollout_ref.actor.ppo_max_token_len_per_gpu=${max_token_len_per_gpu}
    actor_rollout_ref.actor.ulysses_sequence_parallel_size=${sp_size}
    actor_rollout_ref.actor.clip_ratio_low=${clip_ratio_low}
    actor_rollout_ref.actor.clip_ratio_high=${clip_ratio_high}
    actor_rollout_ref.actor.loss_agg_mode=${loss_agg_mode}
    actor_rollout_ref.actor.use_kl_loss=False
    actor_rollout_ref.actor.entropy_coeff=${entropy_coeff}
    actor_rollout_ref.actor.fsdp_config.param_offload=False
    actor_rollout_ref.actor.fsdp_config.optimizer_offload=False
)

ROLLOUT=(
    actor_rollout_ref.rollout.name=${INFER_BACKEND}
    actor_rollout_ref.rollout.mode=async
    actor_rollout_ref.rollout.tensor_model_parallel_size=${rollout_tp}
    actor_rollout_ref.rollout.gpu_memory_utilization=${rollout_gpu_mem_util}
    actor_rollout_ref.rollout.max_model_len=${max_model_len}
    actor_rollout_ref.rollout.max_num_batched_tokens=${max_num_batched_tokens}
    actor_rollout_ref.rollout.n=${rollout_n}
    actor_rollout_ref.rollout.temperature=${rollout_temperature}
    actor_rollout_ref.rollout.top_p=${rollout_top_p}
    actor_rollout_ref.rollout.top_k=${rollout_top_k}
    actor_rollout_ref.rollout.calculate_log_probs=${calculate_log_probs}
    actor_rollout_ref.rollout.log_prob_micro_batch_size_per_gpu=8
    actor_rollout_ref.rollout.log_prob_max_token_len_per_gpu=${infer_token_len_per_gpu}
    actor_rollout_ref.rollout.val_kwargs.do_sample=True
    actor_rollout_ref.rollout.val_kwargs.temperature=${val_temperature}
    actor_rollout_ref.rollout.val_kwargs.top_p=${val_top_p}
    actor_rollout_ref.rollout.val_kwargs.top_k=${val_top_k}
    actor_rollout_ref.rollout.val_kwargs.n=${val_n}
    actor_rollout_ref.rollout.agent.num_workers=${agent_num_workers}
    actor_rollout_ref.rollout.agent.default_agent_loop=tool_agent
    actor_rollout_ref.rollout.multi_turn.enable=True
    actor_rollout_ref.rollout.multi_turn.format=${tool_format}
    actor_rollout_ref.rollout.multi_turn.max_assistant_turns=${max_assistant_turns}
    actor_rollout_ref.rollout.multi_turn.max_tool_response_length=${max_tool_response_length}
    +actor_rollout_ref.rollout.multi_turn.environment_config_path="$environment_config_path"
    actor_rollout_ref.rollout.multi_turn.tokenization_sanity_check_mode=strict
    actor_rollout_ref.rollout.enable_prefix_caching=True
    actor_rollout_ref.rollout.enable_chunked_prefill=True
)

REF=(
    actor_rollout_ref.ref.log_prob_micro_batch_size_per_gpu=8
    actor_rollout_ref.ref.log_prob_max_token_len_per_gpu=${infer_token_len_per_gpu}
    actor_rollout_ref.ref.fsdp_config.param_offload=True
)

CRITIC=(
    critic.strategy=${fsdp_strategy}
    critic.model.path="$CRITIC_MODEL_PATH"
    critic.model.use_remove_padding=True
    critic.model.enable_gradient_checkpointing=True
    critic.optim.lr=${critic_lr}
    critic.optim.lr_warmup_steps_ratio=${lr_warmup_ratio}
    critic.optim.lr_scheduler_type=${lr_scheduler_type}
    critic.optim.weight_decay=${weight_decay}
    critic.optim.clip_grad=${critic_clip_grad}
    critic.cliprange_value=${cliprange_value}
    critic.ppo_micro_batch_size_per_gpu=${ppo_micro_batch_size_per_gpu}
    critic.use_dynamic_bsz=${use_dynamic_bsz}
    critic.ppo_max_token_len_per_gpu=${max_token_len_per_gpu}
    +critic.ppo_infer_max_token_len_per_gpu=${infer_token_len_per_gpu}
    critic.ulysses_sequence_parallel_size=${sp_size}
    critic.fsdp.ulysses_sequence_parallel_size=${sp_size}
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
    trainer.resume_mode=${resume_mode}
    trainer.max_actor_ckpt_to_keep=3
    trainer.max_critic_ckpt_to_keep=3
    trainer.validation_data_dir=log_validation/${experiment_name}
    trainer.rollout_data_dir=log_rollout/${experiment_name}
)

if [[ -n "${resume_from_path}" ]]; then
    TRAINER+=(trainer.resume_from_path="${resume_from_path}")
fi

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
