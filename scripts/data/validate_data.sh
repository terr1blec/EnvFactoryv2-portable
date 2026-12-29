#!/usr/bin/env bash
# Validate an SFT/RL package or one selected JSONL file.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    DEFAULT_PYTHON="$PROJECT_DIR/.venv/bin/python"
else
    DEFAULT_PYTHON=python3
fi
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec "${PYTHON_BIN:-$DEFAULT_PYTHON}" -m src.data.validate_data "$@"
