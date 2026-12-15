#!/usr/bin/env bash
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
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
default_sp=$sp
sp=${SEQUENCE_PARALLEL_SIZE:-$default_sp}
PER_DEVICE_TRAIN_BATCH_SIZE=${PER_DEVICE_TRAIN_BATCH_SIZE:-$batch}
for name in NGPUS_PER_NODE sp PER_DEVICE_TRAIN_BATCH_SIZE; do
    [[ ${!name} =~ ^[1-9][0-9]*$ ]] || die "Invalid $name"
done
(( NGPUS_PER_NODE % sp == 0 )) || die "GPU count must be divisible by $sp."
dp=$((NGPUS_PER_NODE / sp))
micro=$((dp * PER_DEVICE_TRAIN_BATCH_SIZE))
# Changing SP alone must not silently change the effective global batch.
if (( sp != default_sp )) && [[ -z ${GLOBAL_BATCH_SIZE:-} ]]; then
    GLOBAL_BATCH_SIZE=$((NGPUS_PER_NODE * batch * accum / default_sp))
fi
if [[ -n ${GLOBAL_BATCH_SIZE:-} ]]; then
    [[ $GLOBAL_BATCH_SIZE =~ ^[1-9][0-9]*$ ]] || die "Invalid GLOBAL_BATCH_SIZE"
    (( GLOBAL_BATCH_SIZE % micro == 0 )) || die "Cannot divide global batch across replicas"
    accum=$((GLOBAL_BATCH_SIZE / micro))
fi
GRADIENT_ACCUMULATION_STEPS=${GRADIENT_ACCUMULATION_STEPS:-$accum}
[[ $GRADIENT_ACCUMULATION_STEPS =~ ^[1-9][0-9]*$ ]] || die "Invalid GRADIENT_ACCUMULATION_STEPS"
effective=$((micro * GRADIENT_ACCUMULATION_STEPS))
[[ -z ${GLOBAL_BATCH_SIZE:-} || $GLOBAL_BATCH_SIZE == "$effective" ]] || die "Unexpected effective GBS: $effective"
printf 'SFT: NGPUS=%s SP=%s DP=%s micro=%s accumulation=%s GBS=%s\n' "$NGPUS_PER_NODE" "$sp" "$dp" \
    "$PER_DEVICE_TRAIN_BATCH_SIZE" "$GRADIENT_ACCUMULATION_STEPS" "$effective" >&2
NUM_TRAIN_EPOCHS=${NUM_TRAIN_EPOCHS:-3}
LEARNING_RATE=${LEARNING_RATE:-1e-5}
WARMUP_RATIO=${WARMUP_RATIO:-0.05}
WEIGHT_DECAY=${WEIGHT_DECAY:-0.1}
SAVE_STRATEGY=${SAVE_STRATEGY:-epoch}
SAVE_STEPS=${SAVE_STEPS:-100}
SAVE_TOTAL_LIMIT=${SAVE_TOTAL_LIMIT:-3}
SAVE_ONLY_MODEL=${SAVE_ONLY_MODEL:-true}
[[ -r $MODEL_PATH/config.json ]] || die "Missing model config: $MODEL_PATH/config.json"
# Positional paths also support multiple datasets and filenames containing spaces.
if (( $# )); then datasets=("$@"); else datasets=("${TRAIN_FILES:?Set TRAIN_FILES or pass dataset paths}"); fi
numeric=${NUMERIC_LOSS_SCALE:-0}
paired_seed=""
[[ $numeric == 0 || $numeric == 1 ]] || die "NUMERIC_LOSS_SCALE must be 0 or 1"
for path in "${datasets[@]}"; do
    [[ -f $path && -r $path ]] || die "Unreadable dataset: $path"
    [[ $path != *.incomplete/* ]] || die "Unverified dataset: $path"
    case ${path##*/} in
        *.incomplete|recovery_staging.jsonl|candidates.jsonl|positions.jsonl|source_holds.jsonl) die "Unverified dataset: $path" ;;
        paired_equal.jsonl|paired_saturated.jsonl)
            [[ ${#datasets[@]} == 1 && $NUM_TRAIN_EPOCHS == 1 && $MODEL_FAMILY == qwen3_5 && $MAX_LENGTH == 65536 \
                && $NGPUS_PER_NODE == 4 && $PER_DEVICE_TRAIN_BATCH_SIZE == 1 && $effective == 32 && $numeric == 0 ]] \
                || die "Paired exposure requires one file, 1 epoch, Qwen3.5, 64k, 4 GPUs, micro 1, GBS 32, binary loss."
            paired_seed=$(python -c 'import hashlib, json, pathlib, sys
p = pathlib.Path(sys.argv[1])
receipt = json.loads(p.with_name("summary.json").read_text())
if "source_only" in receipt.get("review", {}).get("supervision", {}):
    holds = p.with_name("source_holds.jsonl")
    if (not holds.is_file() or hashlib.sha256(holds.read_bytes()).hexdigest() != receipt["sha256"].get(holds.name)):
        raise SystemExit("Missing or changed source holds")
with p.open("rb") as stream:
    if (receipt["world_size"] != 4 or receipt["epochs"] != 1 or receipt["arms"][p.stem]["rows"] % 4
            or hashlib.file_digest(stream, "sha256").hexdigest() != receipt["sha256"][p.name]):
        raise SystemExit("Paired exposure file changed")
if "wave_schedule" in receipt and ("update_schedule" not in receipt or not sys.argv[5] or
        sys.argv[6:8] != ["0", "0"]):
    raise SystemExit("Paired waves are for bounded profiling only, without alignment or capture")
if "update_schedule" in receipt:
    schedule = receipt["update_schedule"]
    if (sys.argv[2:4] != ["4", "2"] or float(sys.argv[4]) != .05
            or (schedule["sp"], schedule["dp"]) != (2, 2)
            or type(schedule["seed"]) is not int or schedule["seed"] != receipt["seed"]):
        raise SystemExit("Update placement requires 4B SP2/DP2, GBS 32 and 5% warmup")
    if sys.argv[5] and int(sys.argv[5]) > (receipt["arms"][p.stem]["rows"] + 31) // 32:
        raise SystemExit("Profile must fit within the verified epoch")
    print(schedule["seed"])' "$path" "$MODEL_SIZE" "$sp" "$WARMUP_RATIO" \
                "${PROFILE_STEPS:-}" "${PROFILE_ALIGN:-0}" "${PROFILE_CAPTURE:-0}")
            ;;
        weighted.jsonl) [[ -f $path.weights.json ]] || die "Missing numeric loss receipt: $path" ;;
    esac
    if [[ -e $path.weights.json ]]; then
        [[ $numeric == 1 ]] || die "Paired ablations require NUMERIC_LOSS_SCALE=1"
        if [[ -e $(dirname "$path")/../pair.json && -z ${REASONING_PAIR:-} ]]; then
            die "Set REASONING_PAIR to the verified pair.json to use the matched denominator."
        fi
        python -c 'import hashlib, json, sys
with open(sys.argv[1], "rb") as f, open(sys.argv[1]+".weights.json") as receipt:
    if hashlib.file_digest(f, "sha256").hexdigest() != json.load(receipt)["sha256"]:
        raise SystemExit("Weighted dataset changed after label verification")' "$path"
    fi
done
extra=(--use_liger_kernel true)
if [[ $numeric == 1 ]]; then
    [[ $MODEL_FAMILY == qwen3_5 ]] || die "Numeric loss preflight only covers Qwen3.5."
    extra=(--use_liger_kernel false --is_binary_loss_scale false)
fi
export PROFILE_ALIGN=${PROFILE_ALIGN:-0}
unset PROFILE_UPDATE_SHA256 PROFILE_LAYOUT PROFILE_EXPECTED_SHA256
unset REASONING_ARM REASONING_PROOF_SHA256
if [[ -n ${REASONING_PAIR:-} ]]; then
    [[ $numeric == 1 && ${#datasets[@]} == 1 && ${datasets[0]##*/} == weighted.jsonl \
        && $MODEL_SIZE == 4 && $NGPUS_PER_NODE == 4 && $sp == 2 && $PER_DEVICE_TRAIN_BATCH_SIZE == 1 \
        && $effective == 32 && $NUM_TRAIN_EPOCHS == 1 && $MAX_LENGTH == 65536 && $WARMUP_RATIO == 0.05 \
        && -z ${PROFILE_STEPS:-} && -z ${PROFILE_SP_ORDER:-} && $PROFILE_ALIGN == 0 && ${PROFILE_CAPTURE:-0} == 0 ]] \
        || die "REASONING_PAIR requires one verified numeric 4B SP2 view, 1 epoch, micro 1, GBS 32, no profile."
    proof=$(CUDA_VISIBLE_DEVICES="" python -c 'import contextlib, sys
from pathlib import Path
from scripts.sft.audit_reasoning_pair import launch
with contextlib.redirect_stdout(sys.stderr):
    result = launch(*map(Path, sys.argv[1:]))
print(*result)' "$REASONING_PAIR" "${datasets[0]}" "$MODEL_PATH")
    read -r REASONING_ARM reasoning_seed REASONING_PROOF_SHA256 <<<"$proof"
    [[ $REASONING_ARM =~ ^(full|half)$ && $reasoning_seed =~ ^[0-9]+$ \
        && $REASONING_PROOF_SHA256 =~ ^[0-9a-f]{64}$ ]] || die "Bad reasoning pair proof"
    export REASONING_PAIR REASONING_ARM REASONING_PROOF_SHA256
    extra+=(--seed "$reasoning_seed" --data_seed "$reasoning_seed" \
            --external_plugins "$script_dir/envfactory_mass.py" --callbacks envfactory_mass)
fi
if [[ -n ${PROFILE_SP_ORDER:-} ]]; then
    [[ ${PROFILE_STEPS:-} =~ ^[1-9][0-9]*$ && ${PROFILE_CAPTURE:-0} == 0 && $numeric == 0 \
        && $NGPUS_PER_NODE == 4 && $MODEL_FAMILY == qwen3_5 && $MODEL_SIZE == 9 \
        && $MAX_LENGTH == 65536 && $sp =~ ^(2|4)$ && $PER_DEVICE_TRAIN_BATCH_SIZE == 1 \
        && $effective == 32 && ${#datasets[@]} == 1 && ${datasets[0]##*/} != paired_*.jsonl ]] \
        || die "PROFILE_SP_ORDER requires bounded 9B SP4/SP2 profiles, micro 1, GBS 32, binary loss, no capture."
    proof=$(CUDA_VISIBLE_DEVICES="" python -c 'import contextlib, sys
from pathlib import Path
from scripts.sft.audit_swift_schedule import profile_topology
with contextlib.redirect_stdout(sys.stderr):
    result = profile_topology(*map(Path, sys.argv[1:4]), *map(int, sys.argv[4:]))
print(*result)' "${datasets[0]}" "$MODEL_PATH" "$PROFILE_SP_ORDER" "$sp" "$PROFILE_STEPS")
    read -r topology_seed PROFILE_UPDATE_SHA256 PROFILE_EXPECTED_SHA256 <<<"$proof"
    [[ $topology_seed =~ ^[0-9]+$ && $PROFILE_UPDATE_SHA256 =~ ^[0-9a-f]{64}$ \
        && $PROFILE_EXPECTED_SHA256 =~ ^[0-9a-f]{64}$ ]] || die "Bad topology proof"
    export PROFILE_LAYOUT=topology PROFILE_UPDATE_SHA256 PROFILE_EXPECTED_SHA256
    extra+=(--seed "$topology_seed" --data_seed "$topology_seed")
fi
if [[ -n $paired_seed ]]; then
    extra+=(--seed "$paired_seed" --data_seed "$paired_seed")
fi
[[ $PROFILE_ALIGN == 0 || $PROFILE_ALIGN == 1 ]] || die "Invalid PROFILE_ALIGN"
if [[ $PROFILE_ALIGN == 1 ]]; then
    [[ -n ${PROFILE_STEPS:-} && $MODEL_FAMILY == qwen3_5 && ( $MODEL_SIZE == 4 || ${PROFILE_LAYOUT:-} == topology ) && $NGPUS_PER_NODE == 4 \
        && $sp == 2 && $PER_DEVICE_TRAIN_BATCH_SIZE == 1 && $effective == 32 && ${PROFILE_CAPTURE:-0} == 0 ]] \
        || die "PROFILE_ALIGN requires bounded SP2/DP2 profiling (9B needs PROFILE_SP_ORDER), micro 1, GBS 32, no capture."
fi
if [[ -n ${PROFILE_STEPS:-} ]]; then
    [[ $PROFILE_STEPS =~ ^[1-9][0-9]*$ ]] || die "Invalid PROFILE_STEPS"
    export PROFILE_STEPS PROFILE_WARMUP=${PROFILE_WARMUP:-10} PROFILE_CAPTURE=${PROFILE_CAPTURE:-0}
    [[ $PROFILE_WARMUP =~ ^(0|[1-9][0-9]*)$ && $PROFILE_WARMUP -lt $PROFILE_STEPS ]] || die "Invalid PROFILE_WARMUP"
    [[ $PROFILE_CAPTURE == 0 || $PROFILE_CAPTURE == 1 ]] || die "Invalid PROFILE_CAPTURE"
    [[ -r $script_dir/envfactory_profile.py ]] || die "Missing profile callback"
    printf 'Profile: steps=%s warmup=%s capture=%s align=%s\n' "$PROFILE_STEPS" "$PROFILE_WARMUP" \
        "$PROFILE_CAPTURE" "$PROFILE_ALIGN" >&2
    SAVE_STRATEGY=no
    extra+=(--max_steps "$PROFILE_STEPS" --external_plugins "$script_dir/envfactory_profile.py" --callbacks envfactory_profile)
fi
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
    "${extra[@]}" --gradient_checkpointing true --deepspeed "$ds" --num_train_epochs "$NUM_TRAIN_EPOCHS"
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
if [[ -n $paired_seed ]]; then
    proof=$(CUDA_VISIBLE_DEVICES="" python -c 'from pathlib import Path
import contextlib, json, sys
from scripts.sft.audit_swift_schedule import paired_order, update_fingerprint
p = Path(sys.argv[1])
with contextlib.redirect_stdout(sys.stderr):
    checked = paired_order(p.parent, int(sys.argv[2]))
if sys.argv[3]:
    layout = "waves" if "wave_schedule" in json.loads(p.with_name("summary.json").read_text()) else "control"
    print(layout, update_fingerprint(p, checked["order"]))' "${datasets[0]}" "$paired_seed" "${PROFILE_STEPS:-}")
    if [[ -n ${PROFILE_STEPS:-} ]]; then
        read -r PROFILE_LAYOUT PROFILE_UPDATE_SHA256 <<<"$proof"
        [[ $PROFILE_LAYOUT =~ ^(control|waves)$ && $PROFILE_UPDATE_SHA256 =~ ^[0-9a-f]{64}$ ]] || die "Bad profile proof"
        export PROFILE_LAYOUT PROFILE_UPDATE_SHA256
    fi
fi
if [[ -n ${PROFILE_STEPS:-} ]]; then
    # For checked layouts bind the exact row multiset of *each update*.
    # Otherwise the paths and complete ordered files must be identical.
    PROFILE_INPUT_SHA256=$(python -c 'import hashlib, os, sys
h = hashlib.sha256()
args = sys.argv[1:]
start, stop = args.index("--dataset")+1, args.index("--load_from_cache_file")
updates = os.getenv("PROFILE_UPDATE_SHA256")
if updates:
    args[start:stop] = [updates]
ignore_values = {"--output_dir", "--logging_dir"}
if os.getenv("PROFILE_LAYOUT") == "topology":
    ignore_values.update({"--sequence_parallel_size", "--gradient_accumulation_steps"})
for i, item in enumerate(args):
    if not i or args[i - 1] not in ignore_values:
        h.update(item.encode() + b"\0")
for path in ([] if updates else args[start:stop]):
    with open(path, "rb") as data:
        h.update(hashlib.file_digest(data, "sha256").digest())
print(h.hexdigest())' "${cmd[@]}")
    export PROFILE_INPUT_SHA256
fi
mkdir -p "$TRITON_CACHE_DIR"
if [[ $MODEL_FAMILY == qwen3_5 && $ds == zero3 && $SAVE_STRATEGY != no ]]; then
    "${cmd[@]}"
    python3 "$PROJECT_DIR/scripts/sft/fix_qwen35_zero3_ckpt.py" --base-model "$MODEL_PATH" "$OUTPUT_DIR"
else
    exec "${cmd[@]}"
fi
