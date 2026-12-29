#!/usr/bin/env bash
# Convert task folders into a validated, mutually exclusive SFT/RL package.
set -euo pipefail

export PYTHONIOENCODING=utf-8
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    DEFAULT_PYTHON="$PROJECT_DIR/.venv/bin/python"
else
    DEFAULT_PYTHON=python3
fi
# Resolve relative inputs/outputs from the caller's directory, even outside the repo.
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
ARGS=("$@")
HAS_TARGET=0
for ARG in "$@"; do
    case "$ARG" in
        --output-dir|--target-folder|--output_dir|--output-dir=*|--target-folder=*|--output_dir=*) HAS_TARGET=1 ;;
    esac
done
if [[ -n "${OUTPUT_DIR:-}" && "$HAS_TARGET" -eq 0 ]]; then
    ARGS+=(--output-dir "$OUTPUT_DIR")
fi
exec "${PYTHON_BIN:-$DEFAULT_PYTHON}" -m src.data.process_data "${ARGS[@]}"
