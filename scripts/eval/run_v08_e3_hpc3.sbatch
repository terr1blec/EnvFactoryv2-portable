#!/usr/bin/env bash
# Submit from the project root with --dependency=afterok:<sft_job> and arguments SIZE SFT_JOB.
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

size=${1:?Expected 4 or 9}
train_job=${2:?Expected SFT Slurm job id}
[[ $train_job =~ ^[0-9]+$ ]] || exit 2
case $size in
    4) export PORT=30460 ;;
    9) export PORT=30461 ;;
    *) exit 2 ;;
esac
cd "${SLURM_SUBMIT_DIR:-$PWD}"
export PROJECT_DIR="$PWD"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 RAYON_NUM_THREADS=1 TOKIO_WORKER_THREADS=1 TOKENIZERS_PARALLELISM=false
experiment="$PWD/sft_checkpoints/Qwen3.5-${size}B-SFT-v08-b16-nonull"
log="$PWD/logs/sft/sft_${size}b_v08_${train_job}.err"
MODEL_PATH=$(python3 scripts/eval/resolve_swift_checkpoint.py "$experiment" "$log" --epochs 3)
export MODEL_PATH
export SERVED_MODEL_NAME="Qwen3.5-${size}B-v08-b16-nonull-E3"
export RUN_DIR="$PWD/eval_results/automationbench/v08_600t_schema_v1/$SERVED_MODEL_NAME"
export TP_SIZE=1 DP_SIZE=4 CONTEXT_LENGTH=262144 MEM_FRACTION_STATIC=0.85 CONCURRENCY=64 MAX_TASKS=0
export QWEN_ARGUMENT_PARSER=schema-v1
exec bash scripts/eval/run_automationbench_hpc3.sh
