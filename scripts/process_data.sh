#!/usr/bin/env bash
# Convert phase snapshots under task into RL train/val JSONL.
set -euo pipefail

# UTF-8 so the ✅/⚠️ progress logs print on Windows (cp936/GBK) consoles.
export PYTHONIOENCODING=utf-8

# verl rows (prompt / envs / reward_model / extra_info, values JSON-encoded) and slime rows
# (prompt / label / metadata, values as real objects) in one run: same split, one manifest.json.
# slime's Dataset keeps exactly ONE metadata column, so envs / initial_state / grade_fcn /
# final_state all live inside `metadata` -- that column is what reaches generate() and the reward.
python -m src.data.process_data \
    --raw_data_folder task \
    --rl_output_train_path data_v5/rl/toolagent_train.jsonl \
    --rl_output_val_path data_v5/rl/toolagent_val.jsonl \
    --slime_output_train_path data_v5/rl/toolagent_slime_train.jsonl \
    --slime_output_val_path data_v5/rl/toolagent_slime_val.jsonl \
    --train_val_split_ratio 0.95 \
    --seed 42 \
    --shuffle

# python -m src.data.process_data \
#     --raw_data_folder task \
#     --swift_sft_output_path data_v5/sft/toolagent.jsonl \
#     --seed 42 \
#     --shuffle
