#!/usr/bin/env bash
# Replay one archived 600-task control on the same decoder as the v0.8 jobs.
#SBATCH --partition=zhijiangguo_rent
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=32
#SBATCH --mem=224G
#SBATCH --gres=gpu:4
#SBATCH --time=03:00:00
#SBATCH --output=logs/eval/%x_%j.out
#SBATCH --error=logs/eval/%x_%j.err
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
export PROJECT_DIR="$PWD"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 RAYON_NUM_THREADS=1 TOKIO_WORKER_THREADS=1 TOKENIZERS_PARALLELISM=false
size=${1:?Expected 4 or 9}
case "$size" in
    4) train_job=1061315; PORT=30462 ;;
    9) train_job=1061316; PORT=30464 ;;
    *) exit 2 ;;
esac
model="Qwen3.5-${size}B"
case ${2:?Expected base or e3} in
    base) SERVED_MODEL_NAME="$model-base"
          MODEL_PATH="/data/user/wangzilin/Models/Qwen3.5/$model" ;;
    e3) SERVED_MODEL_NAME="$model-v05-checkpoint-135"
        MODEL_PATH=$(python3 scripts/eval/resolve_swift_checkpoint.py \
            "$PWD/sft_checkpoints/$model-SFT-v05-b1234" \
            "$PWD/logs/sft/sft_${size}b_v05_${train_job}.err" --epochs 3)
        PORT=$((PORT+1)) ;;
    *) exit 2 ;;
esac
export MODEL_PATH SERVED_MODEL_NAME PORT
archive="$PWD/eval_results/automationbench/v05_600t/$SERVED_MODEL_NAME"
python3 - "$archive/manifest.json" "$MODEL_PATH" <<'PY'
import json, sys
from pathlib import Path

manifest = json.loads(Path(sys.argv[1]).read_bytes())
model = Path(sys.argv[2]).resolve(strict=True)
if (len(manifest["tasks"]) != 600 or not (model / "config.json").is_file()
        or model != Path(manifest["protocol"]["model_path"]).resolve(strict=True)):
    raise SystemExit("Archived model or task count mismatch")
PY
export RUN_DIR="$PWD/eval_results/automationbench/v05_600t_schema_v1/$SERVED_MODEL_NAME"
export TP_SIZE=1 DP_SIZE=4 CONTEXT_LENGTH=262144 MEM_FRACTION_STATIC=0.85 CONCURRENCY=64 MAX_TASKS=0
export QWEN_ARGUMENT_PARSER=schema-v1
exec bash scripts/eval/run_automationbench_hpc3.sh
