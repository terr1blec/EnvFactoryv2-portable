#!/usr/bin/env bash
# Convert QueryGen samples (data/queries) into verl RL train/val JSONL.
set -euo pipefail

# UTF-8 so the ✅/⚠️ progress logs print on Windows (cp936/GBK) consoles.
export PYTHONIOENCODING=utf-8

python src/data/process_data.py \
    --raw_data_folder data/queries_v1 \
    --rl_output_train_path data/rl/toolagent_train_v1.jsonl \
    --rl_output_val_path data/rl/toolagent_val_v1.jsonl \
    --train_val_split_ratio 0.95 \
    --seed 42 \
    --shuffle
