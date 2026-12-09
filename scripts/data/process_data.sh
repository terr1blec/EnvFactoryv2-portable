#!/usr/bin/env bash
# Export qualified phases and their frozen environments into a portable RL dataset.
set -euo pipefail

export PYTHONIOENCODING=utf-8
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$PROJECT_DIR"
OUTPUT_DIR="${OUTPUT_DIR:-$PROJECT_DIR/data/slime_rl}"
case "$OUTPUT_DIR" in /*) ;; *) OUTPUT_DIR="$PROJECT_DIR/$OUTPUT_DIR" ;; esac
PYTHON_BIN="${PYTHON_BIN:-python}"
if [ "$#" -eq 0 ]; then
    set -- tasks
fi

# Pass one or more task roots, e.g. bash scripts/data/process_data.sh tasks/ tasks_2/.
# Set OUTPUT_DIR=data/my_rl to choose a different dataset folder.
# Each row names its own frozen files; TOOLAGENT_ROOT=OUTPUT_DIR resolves bundled paths.
# Export saved grade_trustworthy=true phases; no export-time requalification or validation split.
"$PYTHON_BIN" -m src.data.process_data \
    --raw_data_folder "$@" \
    --slime_output_train_path "$OUTPUT_DIR/train.jsonl" \
    --bundle_envs \
    --train_val_split_ratio 1.0 \
    --seed 42 \
    --shuffle
