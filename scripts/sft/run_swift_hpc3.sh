#!/usr/bin/env bash
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
SFT_PREFIX=${SFT_PREFIX:-/data/user/wangzilin/miniconda3/envs/swift-qwen35}
SWIFT_BIN="$SFT_PREFIX/bin/swift"
[[ ${CONDA_PREFIX:-} == "$SFT_PREFIX" ]] || die "Activate $SFT_PREFIX first."
[[ -x $SWIFT_BIN ]] || die "Missing executable: $SWIFT_BIN"
if ! command -v module >/dev/null && [[ -r /etc/profile.d/modules.sh ]]; then
    source /etc/profile.d/modules.sh
fi
command -v module >/dev/null || die "Initialize HPC3 environment modules first."
module load cuda/12.8 gcc/11.5
PROJECT_DIR=$(cd "${PROJECT_DIR:-/data/user/wangzilin/Projects/EnvFactoryv2}" && pwd)
cd "$PROJECT_DIR"
MODEL_SIZE=${MODEL_SIZE:-4}
MODEL_FAMILY=${MODEL_FAMILY:-qwen3_5}
case $MODEL_FAMILY in
    qwen3_5) template=qwen3_5; attn=flash_attention_2 ;;
    qwen3) template=hermes; attn=flash_attn; : "${MODEL_PATH:?Set MODEL_PATH for Qwen3}" ;;
    *) die "Unsupported MODEL_FAMILY: $MODEL_FAMILY" ;;
esac
MODEL_PATH=${MODEL_PATH:-/data/user/wangzilin/Models/Qwen3.5/Qwen3.5-${MODEL_SIZE}B}
EXPERIMENT_NAME=${EXPERIMENT_NAME:-$(basename "$MODEL_PATH")-SFT}
OUTPUT_DIR=${OUTPUT_DIR:-$PROJECT_DIR/sft_checkpoints/$EXPERIMENT_NAME}
TRUNCATION_STRATEGY=${TRUNCATION_STRATEGY:-delete}
MAX_LENGTH=${MAX_LENGTH:-65536}
NGPUS_PER_NODE=${NGPUS_PER_NODE:-8}
case $MODEL_SIZE in
    2) ds=zero2; sp=2; batch=4; accum=4 ;;
    4) ds=zero2; sp=2; batch=1; accum=16 ;;
    9) ds=zero3; sp=4; batch=1; accum=32 ;;
    *) die "MODEL_SIZE must be 2, 4 or 9" ;;
esac
PER_DEVICE_TRAIN_BATCH_SIZE=${PER_DEVICE_TRAIN_BATCH_SIZE:-$batch}
GRADIENT_ACCUMULATION_STEPS=${GRADIENT_ACCUMULATION_STEPS:-$accum}
NUM_TRAIN_EPOCHS=${NUM_TRAIN_EPOCHS:-3}
LEARNING_RATE=${LEARNING_RATE:-1e-5}
WARMUP_RATIO=${WARMUP_RATIO:-0.05}
WEIGHT_DECAY=${WEIGHT_DECAY:-0.1}
SAVE_STRATEGY=${SAVE_STRATEGY:-epoch}
SAVE_STEPS=${SAVE_STEPS:-100}
SAVE_TOTAL_LIMIT=${SAVE_TOTAL_LIMIT:-3}
SAVE_ONLY_MODEL=${SAVE_ONLY_MODEL:-true}
[[ $NGPUS_PER_NODE =~ ^[1-9][0-9]*$ ]] && (( NGPUS_PER_NODE % sp == 0 )) || die "GPU count must be divisible by $sp."
[[ -r $MODEL_PATH/config.json ]] || die "Missing model config: $MODEL_PATH/config.json"
# Positional paths also support multiple datasets and filenames containing spaces.
if (( $# )); then datasets=("$@"); else datasets=("${TRAIN_FILES:?Set TRAIN_FILES or pass dataset paths}"); fi
for path in "${datasets[@]}"; do
    [[ -f $path && -r $path ]] || die "Unreadable dataset: $path"
done
parent=$OUTPUT_DIR
while [[ ! -e $parent && ! -L $parent ]]; do parent=$(dirname "$parent"); done
[[ -d $parent && -w $parent && -x $parent ]] || die "Invalid output directory or parent: $parent"
export HF_HUB_OFFLINE=1 PYTHONNOUSERSITE=1 PYTHONPATH="$PROJECT_DIR"
export PYTORCH_ALLOC_CONF=expandable_segments:True PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export TRITON_CACHE_DIR="/tmp/triton_cache_${USER}_${SLURM_JOB_ID:-local}"
export NPROC_PER_NODE=$NGPUS_PER_NODE CELOSS_PARALLEL_SIZE=2048
cmd=("$SWIFT_BIN" sft --model "$MODEL_PATH" --dataset "${datasets[@]}" --load_from_cache_file true
    --tuner_type full --torch_dtype bfloat16 --agent_template "$template" --loss_scale default
    --max_length "$MAX_LENGTH" --truncation_strategy "$TRUNCATION_STRATEGY" --padding_free true
    --sequence_parallel_size "$sp" --attn_impl "$attn" --use_logits_to_keep false
    --use_liger_kernel true --gradient_checkpointing true --deepspeed "$ds" --num_train_epochs "$NUM_TRAIN_EPOCHS"
    --per_device_train_batch_size "$PER_DEVICE_TRAIN_BATCH_SIZE" --gradient_accumulation_steps "$GRADIENT_ACCUMULATION_STEPS"
    --learning_rate "$LEARNING_RATE" --lr_scheduler_type cosine --warmup_ratio "$WARMUP_RATIO" --max_grad_norm 1.0
    --weight_decay "$WEIGHT_DECAY" --logging_steps 1 --save_strategy "$SAVE_STRATEGY"
    --save_total_limit "$SAVE_TOTAL_LIMIT" --save_only_model "$SAVE_ONLY_MODEL"
    --dataset_num_proc 16 --dataloader_num_workers 4 --output_dir "$OUTPUT_DIR"
    --report_to tensorboard --logging_dir "tensorboard_log/$EXPERIMENT_NAME")
if [[ $MODEL_FAMILY == qwen3_5 ]]; then
    cmd+=(--load_args false --preserve_thinking true --add_non_thinking_prefix false
          --disable_ignore_empty_think true --freeze_llm false --freeze_vit true --freeze_aligner true)
fi
if [[ $SAVE_STRATEGY == steps ]]; then cmd+=(--save_steps "$SAVE_STEPS"); fi
printf 'NPROC_PER_NODE=%q CELOSS_PARALLEL_SIZE=%q ' "$NPROC_PER_NODE" "$CELOSS_PARALLEL_SIZE"
printf '%q ' "${cmd[@]}"; printf '\n'
[[ ${DRY_RUN:-0} != 1 ]] || exit 0
mkdir -p "$TRITON_CACHE_DIR"
if [[ $MODEL_FAMILY == qwen3_5 && $ds == zero3 ]]; then
    "${cmd[@]}"
    python3 "$PROJECT_DIR/scripts/sft/fix_qwen35_zero3_ckpt.py" --base-model "$MODEL_PATH" "$OUTPUT_DIR"
else
    exec "${cmd[@]}"
fi
