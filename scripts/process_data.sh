#!/usr/bin/env bash
# Convert QueryGen samples (data/queries) into verl RL train/val JSONL.
set -euo pipefail

# UTF-8 so the ✅/⚠️ progress logs print on Windows (cp936/GBK) consoles.
export PYTHONIOENCODING=utf-8

# python -m src/data/process_data.py \
#     --raw_data_folder data/queries_v1 \
#     --rl_output_train_path data/rl/toolagent_train_v1.jsonl \
#     --rl_output_val_path data/rl/toolagent_val_v1.jsonl \
#     --train_val_split_ratio 0.95 \
#     --seed 42 \
#     --shuffle


python -m src.data.process_data \
    --raw_data_folder data/queries_agent data/queries_llm \
    --swift_sft_output_path data/sft/toolagent.jsonl \
    --model_family Qwen3 \
    --seed 42 \
    --shuffle
