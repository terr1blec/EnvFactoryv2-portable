#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH --ntasks=6
#SBATCH --cpus-per-task=1
#SBATCH --mem=36G
#SBATCH --time=01:30:00
#SBATCH --job-name=v12-replay
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
cd "$HOME/Projects/EnvFactoryv2"
export PYTHONPATH="$D/code" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
mkdir "$D/$1"
srun --kill-on-bad-exit .venv/bin/python -Pu -m scripts.sft.v12.build "$D/locked" "$D/$1" "${@:2}"
