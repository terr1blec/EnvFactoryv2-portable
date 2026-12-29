#!/usr/bin/env bash
# Portable full-parameter SFT launcher for Qwen3.5 (4B / 9B) on 4x or 8x H100/H200/A100.
# Zero Slurm / HPC3 assumptions. DRAW requires continuous per-token loss weights.
#
# Usage (4x H200, 4B):
#   MODEL_PATH="$PWD/models/Qwen3.5-4B" \
#   EXPERIMENT_NAME="Qwen3.5-4B-SFT-v13-opt1-megamix" \
#   NGPUS_PER_NODE=4 SEQUENCE_PARALLEL_SIZE=2 GLOBAL_BATCH_SIZE=64 \
#     bash scripts/sft/run_swift_portable.sh data/sft/v13_opt1_megamix_0null/train_swift.jsonl
#
# Usage (4x H200, 9B):
#   MODEL_SIZE=9 MODEL_PATH="$PWD/models/Qwen3.5-9B" \
#   EXPERIMENT_NAME="Qwen3.5-9B-SFT-v13-opt1-megamix" \
#   NGPUS_PER_NODE=4 SEQUENCE_PARALLEL_SIZE=2 GLOBAL_BATCH_SIZE=64 \
#     bash scripts/sft/run_swift_portable.sh data/sft/v13_opt1_megamix_0null/train_swift.jsonl
#
# Optional 8x H200: set NGPUS_PER_NODE=8. With SP=2 and micro=1,
# accumulation falls from 32 to 16, keeping the upstream global batch of 64.
set -euo pipefail
export PS1="${PS1:-}"

DATA_FILE=${1:?Usage: bash scripts/sft/run_swift_portable.sh <train_swift.jsonl>}
[[ -s "$DATA_FILE" ]] || { echo "ERROR: Missing or empty DATA_FILE: $DATA_FILE" >&2; exit 2; }

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
MODEL_SIZE=${MODEL_SIZE:-4}
MODEL_FAMILY=${MODEL_FAMILY:-qwen3_5}
MODEL_PATH=${MODEL_PATH:-$PROJECT_DIR/models/Qwen3.5-${MODEL_SIZE}B}
[[ -d "$MODEL_PATH" ]] || { echo "ERROR: Missing MODEL_PATH: $MODEL_PATH" >&2; exit 2; }

NGPUS_PER_NODE=${NGPUS_PER_NODE:-$(nvidia-smi -L | wc -l | tr -d ' ')}
SEQUENCE_PARALLEL_SIZE=${SEQUENCE_PARALLEL_SIZE:-2}
PER_DEVICE_BATCH_SIZE=${PER_DEVICE_BATCH_SIZE:-1}
GLOBAL_BATCH_SIZE=${GLOBAL_BATCH_SIZE:-64}
if (( NGPUS_PER_NODE % SEQUENCE_PARALLEL_SIZE != 0 )); then
    echo "ERROR: NGPUS_PER_NODE=$NGPUS_PER_NODE not divisible by SEQUENCE_PARALLEL_SIZE=$SEQUENCE_PARALLEL_SIZE" >&2
    exit 2
fi
DP_SIZE=$(( NGPUS_PER_NODE / SEQUENCE_PARALLEL_SIZE ))
if [[ -z "${GRADIENT_ACCUMULATION_STEPS:-}" ]]; then
    if (( GLOBAL_BATCH_SIZE % (DP_SIZE * PER_DEVICE_BATCH_SIZE) != 0 )); then
        echo "ERROR: GLOBAL_BATCH_SIZE=$GLOBAL_BATCH_SIZE not divisible by DP*micro_bs=$((DP_SIZE * PER_DEVICE_BATCH_SIZE))" >&2
        exit 2
    fi
    GRADIENT_ACCUMULATION_STEPS=$(( GLOBAL_BATCH_SIZE / (DP_SIZE * PER_DEVICE_BATCH_SIZE) ))
fi

DEEPSPEED=${DEEPSPEED:-zero2}
USE_LIGER_KERNEL=${USE_LIGER_KERNEL:-false}
NUM_TRAIN_EPOCHS=${NUM_TRAIN_EPOCHS:-3}
LEARNING_RATE=${LEARNING_RATE:-1e-5}
WARMUP_RATIO=${WARMUP_RATIO:-0.05}
MAX_LENGTH=${MAX_LENGTH:-65536}
SAVE_STRATEGY=${SAVE_STRATEGY:-epoch}
SAVE_TOTAL_LIMIT=${SAVE_TOTAL_LIMIT:-3}
EXPERIMENT_NAME=${EXPERIMENT_NAME:-Qwen3.5-${MODEL_SIZE}B-SFT-portable}
OUTPUT_DIR=${OUTPUT_DIR:-$PROJECT_DIR/sft_checkpoints/$EXPERIMENT_NAME}
LOGGING_DIR=${LOGGING_DIR:-$PROJECT_DIR/tensorboard_log/$EXPERIMENT_NAME}
SWIFT_BIN=${SWIFT_BIN:-$(command -v swift)}

export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export PYTORCH_ALLOC_CONF=expandable_segments:True
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}
export TOKENIZERS_PARALLELISM=false
export TRITON_CACHE_DIR=${TRITON_CACHE_DIR:-/tmp/triton_cache_${EXPERIMENT_NAME}_$$}
mkdir -p "$TRITON_CACHE_DIR" "$OUTPUT_DIR" "$LOGGING_DIR"

# If acceptance.json sits next to DATA_FILE, verify hard gates before burning GPU hours.
ACC_FILE="$(dirname "$DATA_FILE")/acceptance.json"
if [[ -f "$ACC_FILE" && "${SKIP_ACCEPTANCE_CHECK:-0}" != "1" ]]; then
    python - "$ACC_FILE" <<'PY'
import json, sys
acc = json.load(open(sys.argv[1]))
assert acc.get("release") is True, f"acceptance release != True: {acc.get('release')}"
for k in ("leak", "null", "over", "dev_overlap"):
    assert acc.get(k, -1) == 0, f"acceptance gate failed: {k}={acc.get(k)}"
print(f"[PREFLIGHT OK] rows={acc.get('rows')} tasks={acc.get('tasks')} labels={acc.get('labels'):,} max_len={acc.get('max_length')}")
PY
fi

cmd=(
    "$SWIFT_BIN" sft
    --model "$MODEL_PATH"
    --dataset "$DATA_FILE"
    --load_from_cache_file "${LOAD_FROM_CACHE_FILE:-false}"
    --lazy_tokenize "${LAZY_TOKENIZE:-false}"
    --tuner_type full
    --torch_dtype bfloat16
    --agent_template qwen3_5
    --loss_scale default
    --is_binary_loss_scale false
    --max_length "$MAX_LENGTH"
    --truncation_strategy delete
    --padding_free true
    --sequence_parallel_size "$SEQUENCE_PARALLEL_SIZE"
    --attn_impl flash_attention_2
    --use_logits_to_keep "${USE_LOGITS_TO_KEEP:-false}"
    --use_liger_kernel "$USE_LIGER_KERNEL"
    --gradient_checkpointing true
    --deepspeed "$DEEPSPEED"
    --num_train_epochs "$NUM_TRAIN_EPOCHS"
    --per_device_train_batch_size "$PER_DEVICE_BATCH_SIZE"
    --gradient_accumulation_steps "$GRADIENT_ACCUMULATION_STEPS"
    --learning_rate "$LEARNING_RATE"
    --lr_scheduler_type cosine
    --warmup_ratio "$WARMUP_RATIO"
    --max_grad_norm 1.0
    --weight_decay 0.1
    --logging_steps 1
    --save_strategy "$SAVE_STRATEGY"
    --save_total_limit "$SAVE_TOTAL_LIMIT"
    --save_only_model true
    --dataset_num_proc "${DATASET_NUM_PROC:-16}"
    --dataloader_num_workers "${DATALOADER_NUM_WORKERS:-4}"
    --output_dir "$OUTPUT_DIR"
    --report_to tensorboard
    --logging_dir "$LOGGING_DIR"
    --load_args false
    --preserve_thinking true
    --add_non_thinking_prefix false
    --disable_ignore_empty_think true
    --freeze_llm false
    --freeze_vit true
    --freeze_aligner true
)

echo "[SFT] model=$MODEL_PATH data=$DATA_FILE gpus=$NGPUS_PER_NODE dp=$DP_SIZE sp=$SEQUENCE_PARALLEL_SIZE grad_accum=$GRADIENT_ACCUMULATION_STEPS global_bs=$((DP_SIZE * PER_DEVICE_BATCH_SIZE * GRADIENT_ACCUMULATION_STEPS)) deepspeed=$DEEPSPEED epochs=$NUM_TRAIN_EPOCHS"
printf '%q ' NPROC_PER_NODE="$NGPUS_PER_NODE" CELOSS_PARALLEL_SIZE=2048 "${cmd[@]}"
printf '\n'
[[ "${DRY_RUN:-0}" != "1" ]] || exit 0

exec env NPROC_PER_NODE="$NGPUS_PER_NODE" CELOSS_PARALLEL_SIZE=2048 "${cmd[@]}"
