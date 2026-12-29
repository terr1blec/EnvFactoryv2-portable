#!/usr/bin/env bash
# Install the pinned benchmark in its own Python 3.13 runtime; never change Slime.
set -euo pipefail

PROJECT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
EVAL_PYTHON_BIN=${EVAL_PYTHON_BIN:-python3.13}
release=$("$EVAL_PYTHON_BIN" -I "$PROJECT_DIR/src/eval/automationbench/protocol.py" "$@")
read -r AB_VERSION PIN directory <<< "$release"
AUTOMATIONBENCH_ROOT=${AUTOMATIONBENCH_ROOT:-$(dirname "$PROJECT_DIR")/$directory}
AUTOMATIONBENCH_VENV=${AUTOMATIONBENCH_VENV:-$AUTOMATIONBENCH_ROOT/.venv}

"$EVAL_PYTHON_BIN" -I -c 'import sys; assert (3, 13) <= sys.version_info < (3, 14), "Use Python 3.13 for the pinned evaluation runtime."'
if [ ! -e "$AUTOMATIONBENCH_ROOT" ]; then
    mkdir -p "$(dirname "$AUTOMATIONBENCH_ROOT")"
    git init "$AUTOMATIONBENCH_ROOT"
    git -C "$AUTOMATIONBENCH_ROOT" remote add origin https://github.com/zapier/AutomationBench.git
    git -C "$AUTOMATIONBENCH_ROOT" fetch --depth 1 origin "$PIN"
    git -C "$AUTOMATIONBENCH_ROOT" checkout --detach "$PIN"
fi
[ -d "$AUTOMATIONBENCH_ROOT/.git" ] || { echo "Expected a Git checkout at $AUTOMATIONBENCH_ROOT" >&2; exit 1; }
[ "$(git -C "$AUTOMATIONBENCH_ROOT" rev-parse HEAD)" = "$PIN" ] || {
    echo "Existing AutomationBench checkout must be at $PIN. Choose a new AUTOMATIONBENCH_ROOT to install a separate copy." >&2
    exit 1
}
source_changes=$(git -C "$AUTOMATIONBENCH_ROOT" status --porcelain --untracked-files=all)
[ -z "$source_changes" ] || {
    echo "AutomationBench has source changes, including untracked files; use a clean pinned checkout." >&2
    exit 1
}

if [ ! -x "$AUTOMATIONBENCH_VENV/bin/python" ]; then
    "$EVAL_PYTHON_BIN" -m venv "$AUTOMATIONBENCH_VENV"
fi
eval_python="$AUTOMATIONBENCH_VENV/bin/python"
"$eval_python" -I -c 'import sys; assert (3, 13) <= sys.version_info < (3, 14), "The existing evaluation venv must use Python 3.13."'
# Upstream's uv.lock pins openai-agents, which renders the tool schemas; follow it, not pip's newest.
"$eval_python" -m pip install -c "$PROJECT_DIR/scripts/eval/automationbench-constraints.txt" -e "$AUTOMATIONBENCH_ROOT" 'verifiers==0.2.1'
"$eval_python" -I -c 'import automationbench.runner, datasets; from importlib.metadata import version; assert version("verifiers") == "0.2.1"; print("AutomationBench runtime imports passed.")'
"$eval_python" -m pip freeze > "$AUTOMATIONBENCH_VENV/toolagent-requirements.freeze.txt"

printf '\nEvaluation runtime ready. Use the same shared paths on every Ray node:\n'
printf 'export AB_VERSION=%q\nexport AUTOMATIONBENCH_ROOT=%q\nexport TOOLAGENT_EVAL_PYTHON=%q\n' "$AB_VERSION" "$AUTOMATIONBENCH_ROOT" "$eval_python"
