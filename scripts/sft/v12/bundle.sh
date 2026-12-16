#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH --cpus-per-task=1
#SBATCH --mem=10G
#SBATCH --time=00:40:00
#SBATCH --job-name=v12-bundle
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
cd "$HOME/Projects/EnvFactoryv2"
export PYTHONPATH="$D/code" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
.venv/bin/python -Pu -m scripts.sft.v12.bundle "$D/locked" "$D/$1" "$D/pre"
