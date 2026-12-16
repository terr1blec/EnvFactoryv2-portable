#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH --ntasks=8
#SBATCH --cpus-per-task=1
#SBATCH --mem=42G
#SBATCH --time=00:40:00
#SBATCH --job-name=v12-optB
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
cd "$HOME/Projects/EnvFactoryv2"
export PYTHONPATH="$D/code" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
mkdir "$D/optB_full/extra"
srun --kill-on-bad-exit .venv/bin/python -Pu -m scripts.sft.v12.build "$D/optB_full/delta" "$D/optB_full/extra" 1 6 7a 7b 2 4 3 5 8a 8b 9a 9b 10a
