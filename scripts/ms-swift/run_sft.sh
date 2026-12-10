#!/usr/bin/env bash
# Full SFT | Qwen3 & Qwen3.5 | MS-Swift Agent Format

set -xeuo pipefail

export HF_HUB_OFFLINE=1
export CUDA_VISIBLE_DEVICES=0,1,2,3,4,5,6,7
export PYTORCH_ALLOC_CONF=expandable_segments:True
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export TRITON_CACHE_DIR="/tmp/triton_cache_mxubh"
rm -rf "$TRITON_CACHE_DIR"; mkdir -p "$TRITON_CACHE_DIR"


module load gcc/11.5 # use `module avail` to check available gcc

########################### user-adjustable ###########################
PROJECT_DIR="$PWD"
export PYTHONPATH="$PROJECT_DIR:${PYTHONPATH:-}"

# model
MODEL_SIZE=9 # 2, 4, 9
MODEL_FAMILY=qwen3_5 # qwen3_5 or qwen3
MODEL_PATH=/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}B
project_name=Qwen3.5-${MODEL_SIZE}B
experiment_name=${project_name}-SFT
output_dir=/data/user/mxubh/ToolAgent/sft_checkpoints/${experiment_name}

# dataset
# Per-call masking needs the external plugin below; do not reuse old encoded labels.
train_files="${TRAIN_FILE:-data/sft/toolagent.jsonl}"
max_length=65536
truncation_strategy=right # delete, right, left, split

# training
NGPUS_PER_NODE=8
num_train_epochs=3
learning_rate=1e-5
warmup_ratio=0.05
max_grad_norm=1.0

# effective bsz = 8 / sp * bsz * gradient_accumulation_steps
case ${MODEL_SIZE} in
    2) deepspeed=zero2; sequence_parallel_size=2; per_device_train_batch_size=4; gradient_accumulation_steps=4  ;;
    4) deepspeed=zero2; sequence_parallel_size=2; per_device_train_batch_size=2; gradient_accumulation_steps=8  ;;
    9) deepspeed=zero3; sequence_parallel_size=4; per_device_train_batch_size=1; gradient_accumulation_steps=32 ;;
    *) echo "Unknown MODEL_SIZE: ${MODEL_SIZE}" >&2; exit 1 ;;
esac
#######################################################################

if [[ "$MODEL_FAMILY" == "qwen3_5" ]]; then
    agent_template=qwen3_5
    attn_impl=flash_attention_2
else
    agent_template=hermes
    attn_impl=flash_attn
fi

NPROC_PER_NODE=$NGPUS_PER_NODE \
CELOSS_PARALLEL_SIZE=2048 \
swift sft \
    --model "$MODEL_PATH" \
    --dataset "$train_files" \
    --load_from_cache_file false \
    --tuner_type full \
    --torch_dtype bfloat16 \
    --agent_template "$agent_template" \
    --template_backend swift \
    --add_non_thinking_prefix false \
    --external_plugins "$PROJECT_DIR/src/train/ms-swift/toolagent_plugin.py" \
    --loss_scale default \
    --max_length "$max_length" \
    --truncation_strategy "$truncation_strategy" \
    --padding_free true \
    --sequence_parallel_size "$sequence_parallel_size" \
    --attn_impl "$attn_impl" \
    --use_logits_to_keep false \
    --use_liger_kernel true \
    --gradient_checkpointing true \
    --deepspeed "$deepspeed" \
    --num_train_epochs "$num_train_epochs" \
    --per_device_train_batch_size "$per_device_train_batch_size" \
    --gradient_accumulation_steps "$gradient_accumulation_steps" \
    --learning_rate "$learning_rate" \
    --lr_scheduler_type cosine \
    --warmup_ratio "$warmup_ratio" \
    --max_grad_norm "$max_grad_norm" \
    --logging_steps 1 \
    --save_steps 100 \
    --save_total_limit 3 \
    --save_only_model true \
    --dataset_num_proc 16 \
    --dataloader_num_workers 4 \
    --output_dir "$output_dir" \
    --report_to tensorboard \
    --logging_dir "tensorboard_log/${experiment_name}"
