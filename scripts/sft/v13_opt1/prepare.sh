#!/bin/bash
#SBATCH -p zhijiangguo_rent
#SBATCH --gres=none
#SBATCH -n 8
#SBATCH -c 1
#SBATCH --mem=48G
#SBATCH --time=00:35:00
#SBATCH --job-name=opt1-src
set -euo pipefail
umask 077
D=$SLURM_SUBMIT_DIR
cd "$HOME/Projects/EnvFactoryv2"
export PYTHONPATH="$D/code:$PWD/outputs/sft_v12_20261215/code" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 CUDA_VISIBLE_DEVICES=""
srun .venv/bin/python -BPu -m scripts.sft.v13_opt1.prepare "$D/inputs" "$@"
