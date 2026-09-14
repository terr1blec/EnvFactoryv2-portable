#!/usr/bin/env bash
# Convert QueryGen samples (data/queries) into RL train/val JSONL.
set -euo pipefail

# UTF-8 so the ✅/⚠️ progress logs print on Windows (cp936/GBK) consoles.
export PYTHONIOENCODING=utf-8

# verl rows: prompt / envs / reward_model / extra_info, values JSON-encoded.
python -m src.data.process_data \
    --raw_data_folder data/queries_agent data/queries_llm \
    --environment_config_path configs/environment_config_v4.json \
    --rl_output_train_path data/rl/toolagent_train.jsonl \
    --rl_output_val_path data/rl/toolagent_val.jsonl \
    --train_val_split_ratio 0.95 \
    --seed 42 \
    --shuffle

# slime rows: prompt / label / metadata, values as real objects. slime's Dataset keeps
# exactly ONE metadata column, so envs / initial_state / grade_fcn / final_state all
# live inside `metadata` -- that column is what reaches generate() and the reward.
# Same seed and split ratio as above, so the two backends train on the same partition.
python -m src.data.process_data \
    --raw_data_folder data/queries_agent data/queries_llm \
    --environment_config_path configs/environment_config_v4.json \
    --slime_output_train_path data/rl/toolagent_slime_train.jsonl \
    --slime_output_val_path data/rl/toolagent_slime_val.jsonl \
    --train_val_split_ratio 0.95 \
    --seed 42 \
    --shuffle

# python -m src.data.process_data \
#     --raw_data_folder data/queries_agent data/queries_v1_converted \
#     --swift_sft_output_path data/sft/toolagent.jsonl \
#     --seed 42 \
#     --shuffle
