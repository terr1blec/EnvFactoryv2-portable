#!/usr/bin/env bash
# Convert EnvGen and QueryGen's agent-as-judge trajectories into tool-use SFT JSONL.
set -euo pipefail
export PYTHONIOENCODING=utf-8

python -m src.data.process_judge_sft \
    --environment-config-path configs/environment_config_v5.json \
    --judges-dir envs/judges \
    --data-dir task \
    --output-path data_v5/sft/judge_sft.jsonl
