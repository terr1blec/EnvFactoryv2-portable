#!/usr/bin/env bash
# Portable (non-Slurm) finalization & native MS-Swift Arrow verification for
# v1.3-opt1-megamix (EnvFactoryv2 B1-B10 + Minrui, original schema + 0-null + recovery).
#
# Prerequisites:
#   1. Extract `v13_opt1_inputs_bundle.tar.gz` at repo root so both exist:
#        outputs/sft_v13_opt1_20261216/inputs/
#        outputs/sft_v12_20261215/split.json
#   2. Download Qwen/Qwen3.5-4B locally (directory basename MUST end with `Qwen3.5-4B`).
#   3. Run inside the `swift-qwen35` conda environment (or set SWIFT_PYTHON).
#
# Example:
#   MODEL_PATH="$PWD/models/Qwen3.5-4B" WORKERS=8 \
#     bash scripts/sft/v13_opt1/finalize_portable.sh
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
WORK_DIR=${WORK_DIR:-$PROJECT_DIR/outputs/sft_v13_opt1_20261216}
MODEL_PATH=${MODEL_PATH:-$PROJECT_DIR/models/Qwen3.5-4B}
WORKERS=${WORKERS:-8}
SWIFT_PYTHON=${SWIFT_PYTHON:-$(command -v python)}

[[ "$MODEL_PATH" == *"Qwen3.5-4B" ]] || {
    echo "ERROR: MODEL_PATH must end with Qwen3.5-4B (got: $MODEL_PATH)" >&2
    exit 2
}
[[ -d "$MODEL_PATH" ]] || { echo "ERROR: Missing MODEL_PATH dir: $MODEL_PATH" >&2; exit 2; }
[[ -d "$WORK_DIR/inputs" ]] || { echo "ERROR: Missing $WORK_DIR/inputs (extract v13_opt1_inputs_bundle.tar.gz first)" >&2; exit 2; }
[[ -f "$PROJECT_DIR/outputs/sft_v12_20261215/split.json" ]] || {
    echo "ERROR: Missing $PROJECT_DIR/outputs/sft_v12_20261215/split.json" >&2
    exit 2
}

DEST="$PROJECT_DIR/data/sft/v13_opt1_megamix_0null"
if [[ -f "$DEST/train_swift.jsonl" && -f "$DEST/acceptance.json" ]]; then
    echo "Already finalized at $DEST; skipping."
    exit 0
fi

mkdir -p "$PROJECT_DIR/data/sft"
cd "$WORK_DIR"

export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export TOKENIZERS_PARALLELISM=false CUDA_VISIBLE_DEVICES=""
export HF_HUB_OFFLINE=1 PYTHONNOUSERSITE=1 HF_DATASETS_DISABLE_PROGRESS_BARS=1

run_parallel() {
    local out_dir=$1
    shift
    rm -rf "$out_dir"
    mkdir -p "$out_dir"
    local pids=()
    for ((r = 0; r < WORKERS; r++)); do
        SLURM_PROCID=$r SLURM_NTASKS=$WORKERS \
            "$SWIFT_PYTHON" -Bu -m scripts.sft.v13_opt1.native "$out_dir" "$MODEL_PATH" "$@" &
        pids+=($!)
    done
    local rc=0
    for pid in "${pids[@]}"; do
        wait "$pid" || rc=1
    done
    return "$rc"
}

if [[ ! -f plan.json ]]; then
    echo "=== [1/4] Measuring all candidate rows with native MS-Swift ($WORKERS workers) ==="
    run_parallel measured inputs
    echo "=== [2/4] Filtering >65536 tokens and assembling seeded mix ==="
    rm -f train_swift.jsonl expected.jsonl
    "$SWIFT_PYTHON" -Bu -m scripts.sft.v13_opt1.release assemble
fi

echo "=== [3/4] Running exhaustive native MS-Swift Arrow parity verification ($WORKERS workers) ==="
run_parallel arrow4 train_swift.jsonl

echo "=== [4/4] Publishing atomically to $DEST ==="
"$SWIFT_PYTHON" -Bu -m scripts.sft.v13_opt1.release publish

echo "=== DONE ==="
"$SWIFT_PYTHON" - "$DEST/acceptance.json" <<'PY'
import json, sys
acc = json.load(open(sys.argv[1]))
print(
    f"RELEASE OK: rows={acc['rows']} tasks={acc['tasks']} "
    f"labels={acc['labels']:,} max_len={acc['max_length']} "
    f"steps_3ep={acc['steps_3epochs']} leak={acc['leak']} null={acc['null']} "
    f"req_nullable_omitted={acc['required_nullable_omitted']} "
    f"phase_0={acc['percent']['phase_0']:.2f}% recovery={acc['percent']['recovery']:.2f}%"
)
PY
