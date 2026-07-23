#!/usr/bin/env bash
# Convert EnvGen and QueryGen's agent-as-judge trajectories into tool-use SFT JSONL.
set -euo pipefail
export PYTHONIOENCODING=utf-8

python -m src.data.process_judge_sft \
    --environment-config-path configs/environment_config_v1.json \
    --judges-dir envs/judges \
    --data-dir data/queries_llm data/queries_agent \
    --output-path data/sft/judge_sft.jsonl
