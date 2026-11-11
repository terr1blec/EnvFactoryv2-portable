#!/usr/bin/env bash
# Convert EnvGen and QueryGen's agent-as-judge trajectories into tool-use SFT JSONL.
set -euo pipefail
export PYTHONIOENCODING=utf-8
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"
PYTHON_BIN="${PYTHON_BIN:-python}"

"$PYTHON_BIN" -m src.data.process_judge_sft "$@"
