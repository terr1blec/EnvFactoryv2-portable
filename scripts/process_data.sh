#!/usr/bin/env bash
# Convert phase snapshots under task into RL train/val JSONL.
set -euo pipefail

# UTF-8 so the ✅/⚠️ progress logs print on Windows (cp936/GBK) consoles.
export PYTHONIOENCODING=utf-8

# slime rows keep everything the rollout needs in `metadata`; --bundle_envs makes the export self-contained (TOOLAGENT_ROOT=data_v5/rl)
python -m src.data.process_data \
    --raw_data_folder task \
    --slime_output_train_path data_v5/rl/toolagent_slime_train.jsonl \
    --slime_output_val_path data_v5/rl/toolagent_slime_val.jsonl \
    --bundle_envs \
    --train_val_split_ratio 0.95 \
    --seed 42 \
    --shuffle

# python -m src.data.process_data \
#     --raw_data_folder task \
#     --swift_sft_output_path data_v5/sft/toolagent.jsonl \
#     --seed 42 \
#     --shuffle
