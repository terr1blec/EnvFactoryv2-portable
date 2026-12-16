#!/usr/bin/env bash
# Set up pinned Sierra tau2-bench v1.0.1 (tau3_banking / banking_knowledge) in an isolated venv.
# Aligned with group Bench_Eval commit cbee656 (fc0055dc4e0a316c3f83133267fbd6faaa770992).
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
TAU2_ROOT=${TAU2_ROOT:-$(dirname "$PROJECT_DIR")/tau2-bench}
TAU2_REPO=${TAU2_REPO:-https://github.com/sierra-research/tau2-bench.git}
TAU2_COMMIT="fc0055dc4e0a316c3f83133267fbd6faaa770992"
TAU3_PYTHON_BIN=${TAU3_PYTHON_BIN:-$(command -v python3)}
VENV_DIR=${VENV_DIR:-$TAU2_ROOT/.venv}

"$TAU3_PYTHON_BIN" -c '
import sys
assert (3, 12) <= sys.version_info[:2] < (3, 14), f"tau2 v1.0.1 requires Python >=3.12,<3.14, got {sys.version}"
'

if [[ ! -d "$TAU2_ROOT/.git" ]]; then
    mkdir -p "$(dirname "$TAU2_ROOT")"
    git clone "$TAU2_REPO" "$TAU2_ROOT"
fi

git -C "$TAU2_ROOT" fetch --tags origin >/dev/null 2>&1 || true
git -C "$TAU2_ROOT" checkout --detach "$TAU2_COMMIT"

ACTUAL_COMMIT=$(git -C "$TAU2_ROOT" rev-parse HEAD)
if [[ "$ACTUAL_COMMIT" != "$TAU2_COMMIT" ]]; then
    echo "ERROR: Expected tau2-bench commit $TAU2_COMMIT, got $ACTUAL_COMMIT" >&2
    exit 1
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    "$TAU3_PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --upgrade pip setuptools wheel
"$VENV_DIR/bin/pip" install -e "$TAU2_ROOT[knowledge]"

TAU2_DATA_DIR="$TAU2_ROOT/data" "$VENV_DIR/bin/python" - <<'PY'
from importlib.metadata import version
import httpx, litellm, openai, rank_bm25
from tau2.domains.banking_knowledge.environment import get_tasks

ver = version("tau2")
tasks = get_tasks()
assert ver == "1.0.1", f"Expected tau2==1.0.1, got {ver}"
assert len(tasks) == 97, f"Expected 97 banking_knowledge tasks, got {len(tasks)}"
print(f"tau3_banking setup OK: tau2={ver}, tasks={len(tasks)}, litellm={version('litellm')}")
PY
