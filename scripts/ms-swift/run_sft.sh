#!/usr/bin/env bash
# Native MS-Swift 4.6.2 full-LLM SFT; no project plugin or tokenizer mutation.
set -euo pipefail
fail() { printf 'SFT configuration error: %s\n' "$*" >&2; exit 1; }
# Resolve relative model/data/output paths from the checkout, not the caller's cwd.
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
cd -- "$PROJECT_DIR"
PYTHON_BIN="${PYTHON_BIN:-python}"
MODEL_FAMILY="${MODEL_FAMILY:-qwen3_5}"
MODEL_SIZE="${MODEL_SIZE:-9}"
[[ "$MODEL_FAMILY" == qwen3_5 ]] || fail "unsupported MODEL_FAMILY=$MODEL_FAMILY (only qwen3_5)"
case "$MODEL_SIZE" in
    2) default_sp=2; default_micro=4; default_acc=4; default_ds=zero2 ;;
    4) default_sp=2; default_micro=2; default_acc=8; default_ds=zero2 ;;
    9) default_sp=4; default_micro=1; default_acc=32; default_ds=zero3 ;;
    *) fail "unsupported MODEL_SIZE=$MODEL_SIZE (choose 2, 4, 9)" ;;
esac
# Long and short environment aliases must agree if both are supplied.
setting() {
    local name="$1" alias="$2" fallback="$3"
    [[ -z ${!name:-} || -z ${!alias:-} || ${!name} == "${!alias}" ]] || fail "$name conflicts with $alias"
    printf '%s' "${!name:-${!alias:-$fallback}}"
}
NGPUS_PER_NODE="$(setting NGPUS_PER_NODE NGPUS 8)"
SP="$(setting SP SEQUENCE_PARALLEL_SIZE "$default_sp")"
MICRO_BATCH_SIZE="$(setting MICRO_BATCH_SIZE PER_DEVICE_TRAIN_BATCH_SIZE "$default_micro")"
GRADIENT_ACCUMULATION_STEPS="$(setting GRADIENT_ACCUMULATION_STEPS ACC "$default_acc")"
GBS="$(setting GBS GLOBAL_BATCH_SIZE 64)"
MAX_LENGTH="$(setting MAX_LENGTH CUTOFF_LEN 65536)"
DRY_RUN="${DRY_RUN-0}"
[[ "$DRY_RUN" == 0 || "$DRY_RUN" == 1 ]] || fail 'DRY_RUN must be 0 or 1'
[[ $# == 0 ]] || fail 'configure the launcher through environment variables, not positional arguments'
# Bound integers to avoid overflow and reject octal-like/negative/fractional inputs.
for name in NGPUS_PER_NODE SP MICRO_BATCH_SIZE GRADIENT_ACCUMULATION_STEPS GBS MAX_LENGTH; do
    [[ ${!name} =~ ^[1-9][0-9]{0,5}$ ]] || fail "$name must be an integer in 1..999999"
done
(( NGPUS_PER_NODE % SP == 0 )) || fail "NGPUS_PER_NODE=$NGPUS_PER_NODE must be divisible by SP=$SP"
DATA_PARALLEL_SIZE=$((NGPUS_PER_NODE / SP))
EFFECTIVE_GBS=$((DATA_PARALLEL_SIZE * MICRO_BATCH_SIZE * GRADIENT_ACCUMULATION_STEPS))
(( EFFECTIVE_GBS == GBS )) || fail "GBS=$GBS differs from NGPUS/SP * micro * accumulation = $EFFECTIVE_GBS"
if [[ ${CUDA_VISIBLE_DEVICES+x} != x ]]; then
    CUDA_VISIBLE_DEVICES=0
    for ((gpu=1; gpu<NGPUS_PER_NODE; gpu++)); do CUDA_VISIBLE_DEVICES+=",$gpu"; done
fi
[[ "$CUDA_VISIBLE_DEVICES" =~ ^(0|[1-9][0-9]*)(,(0|[1-9][0-9]*))*$ ]] || fail 'CUDA_VISIBLE_DEVICES must list distinct numeric GPU IDs'
IFS=',' read -r -a gpu_ids <<< "$CUDA_VISIBLE_DEVICES"
[[ ${#gpu_ids[@]} == "$NGPUS_PER_NODE" ]] || fail 'CUDA_VISIBLE_DEVICES count must equal NGPUS_PER_NODE'
seen=,
for gpu in "${gpu_ids[@]}"; do
    [[ "$seen" != *",$gpu,"* ]] || fail "duplicate GPU ID: $gpu"
    seen+="$gpu,"
done
MODEL_PATH="${MODEL_PATH:-/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}B}"
# Preserve hard-primary's TRAIN_FILES override as a single JSONL-path alias.
TRAIN_FILE="$(setting TRAIN_FILE TRAIN_FILES data/sft/toolagent.jsonl)"
EXPERIMENT_NAME="${EXPERIMENT_NAME:-Qwen3.5-${MODEL_SIZE}B-SFT}"
OUTPUT_DIR="${OUTPUT_DIR:-/data/user/mxubh/ToolAgent/sft_checkpoints/$EXPERIMENT_NAME}"
[[ -d "$MODEL_PATH" && -r "$MODEL_PATH/config.json" ]] || fail "model directory/config.json not found: $MODEL_PATH"
[[ -f "$TRAIN_FILE" && -r "$TRAIN_FILE" && -s "$TRAIN_FILE" ]] || fail "training file missing, unreadable or empty: $TRAIN_FILE"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || fail "PYTHON_BIN not found: $PYTHON_BIN"
# Explicit filtering: delete drops entire overlength examples; right can destroy final answers.
TRUNCATION_STRATEGY="${TRUNCATION_STRATEGY:-delete}"
case "$TRUNCATION_STRATEGY" in delete|left|right) ;; *) fail 'invalid TRUNCATION_STRATEGY (chat SFT supports delete, left, right)' ;; esac
# Consume exporter JSONL directly. Native Swift rendering does not use saved Jinja.
export PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export PYTORCH_ALLOC_CONF="${PYTORCH_ALLOC_CONF:-expandable_segments:True}"
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
export CELOSS_PARALLEL_SIZE="${CELOSS_PARALLEL_SIZE:-2048}"
# Checkpoint args.json must not restore plugins via an inherited opt-in.
export SWIFT_TRUST_REMOTE_PLUGINS=0
# Ignore inherited multi-node/rendezvous settings; this launcher is single-node only.
export NNODES=1 NODE_RANK=0 NPROC_PER_NODE="$NGPUS_PER_NODE"
unset RDZV_BACKEND RDZV_ENDPOINT RDZV_ID RDZV_CONF TORCHRUN_RDZV_BACKEND TORCHRUN_RDZV_ENDPOINT TORCHRUN_RDZV_ID
unset PET_RDZV_BACKEND PET_RDZV_ENDPOINT PET_RDZV_ID PET_RDZV_CONF TORCHELASTIC_RUN_ID
unset MASTER_ADDR MASTER_PORT RANK LOCAL_RANK WORLD_SIZE LOCAL_WORLD_SIZE GROUP_RANK ROLE_RANK ROLE_WORLD_SIZE
unset PYTHON_EXEC PET_NO_PYTHON PET_RUN_PATH PET_MODULE
# swift.cli.sft is the wheel's SFT entry; unlike swift.cli.main, it does not spawn torchrun.
cmd=("$PYTHON_BIN" -m torch.distributed.run --standalone --nnodes 1 --node_rank 0
    --nproc_per_node "$NGPUS_PER_NODE" --module swift.cli.sft
    --model "$MODEL_PATH" --model_type qwen3_5 --load_args false --dataset "$TRAIN_FILE" --output_dir "$OUTPUT_DIR"
    --template qwen3_5 --agent_template qwen3_5 --template_backend swift --trust_remote_plugins false
    --preserve_thinking true --add_non_thinking_prefix false --disable_ignore_empty_think true
    --loss_scale default --is_binary_loss_scale false --use_liger_kernel false --use_logits_to_keep false
    --tuner_type full --freeze_llm false --freeze_vit true --freeze_aligner true --torch_dtype bfloat16
    --load_from_cache_file false --lazy_tokenize false --max_length "$MAX_LENGTH" --truncation_strategy "$TRUNCATION_STRATEGY"
    --padding_free true --sequence_parallel_size "$SP" --attn_impl flash_attention_2
    --gradient_checkpointing true --deepspeed "${DEEPSPEED:-$default_ds}"
    --num_train_epochs "${NUM_TRAIN_EPOCHS:-3}" --learning_rate "${LEARNING_RATE:-1e-5}"
    --per_device_train_batch_size "$MICRO_BATCH_SIZE" --gradient_accumulation_steps "$GRADIENT_ACCUMULATION_STEPS"
    --lr_scheduler_type cosine --warmup_ratio "${WARMUP_RATIO:-0.05}" --max_grad_norm "${MAX_GRAD_NORM:-1.0}"
    --logging_steps "${LOGGING_STEPS:-1}" --save_steps "${SAVE_STEPS:-100}" --save_total_limit "${SAVE_TOTAL_LIMIT:-3}"
    --save_only_model true --dataset_num_proc "${DATASET_NUM_PROC:-16}" --dataloader_num_workers "${DATALOADER_NUM_WORKERS:-4}"
    --report_to "${REPORT_TO:-tensorboard}" --logging_dir "${LOGGING_DIR:-tensorboard_log/$EXPERIMENT_NAME}")
printf 'SFT: NGPUS=%s SP=%s DP=%s micro=%s accumulation=%s GBS=%s\n' "$NGPUS_PER_NODE" "$SP" "$DATA_PARALLEL_SIZE" "$MICRO_BATCH_SIZE" "$GRADIENT_ACCUMULATION_STEPS" "$GBS"
if [[ "$DRY_RUN" == 1 ]]; then
    printf 'DRY_RUN command:'; printf ' %q' "${cmd[@]}"; printf '\n'
    exit 0
fi
exec "${cmd[@]}"
