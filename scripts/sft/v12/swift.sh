#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH --ntasks=6
#SBATCH --cpus-per-task=1
#SBATCH --mem=64G
#SBATCH --time=01:00:00
#SBATCH --job-name=v12-swift
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
export PYTHONPATH="$D/code:$D/deps" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export TOKENIZERS_PARALLELISM=false CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1 PYTHONNOUSERSITE=1
export HF_DATASETS_CACHE="$D/$1/cache" HF_DATASETS_DISABLE_PROGRESS_BARS=1
mkdir "$1"
srun --kill-on-bad-exit "$HOME/miniconda3/envs/swift-qwen35/bin/python" -Bu -m scripts.sft.v12.native "$1" "$HOME/Models/Qwen3.5/Qwen3.5-${MODEL_SIZE:-4B}" "${@:2}"
