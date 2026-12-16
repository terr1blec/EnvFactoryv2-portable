#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH -n 4
#SBATCH -c 1
#SBATCH --mem=48G
#SBATCH --time=00:45:00
#SBATCH --job-name=opt1-arrow
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
V=$D/../sft_v12_20261215
export PYTHONPATH="$D/code:$V/code:$V/deps" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export TOKENIZERS_PARALLELISM=false CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 PYTHONNOUSERSITE=1
export HF_DATASETS_DISABLE_PROGRESS_BARS=1
PY=$HOME/miniconda3/envs/swift-qwen35/bin/python
model=$HOME/Models/Qwen3.5/Qwen3.5-4B
if [[ ! -f plan.json ]]; then
    if [[ ! -d measured ]]; then
        mkdir measured
        srun --kill-on-bad-exit "$PY" -Bu -m scripts.sft.v13_opt1.native measured "$model" inputs
    fi
    "$PY" -Bu -m scripts.sft.v13_opt1.release assemble
fi
mkdir arrow4
srun --kill-on-bad-exit "$PY" -Bu -m scripts.sft.v13_opt1.native arrow4 "$model" train_swift.jsonl
"$PY" -Bu -m scripts.sft.v13_opt1.release publish
