#!/usr/bin/env bash
# Run a local SGLang solver and the existing EnvEval in one GPU job.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"
export PYTHONUNBUFFERED=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
export QWEN_CHECKPOINT=${QWEN_CHECKPOINT:-/data/002/models/Qwen3.5-35B-A3B}
export QWEN_ENDPOINT=http://127.0.0.1:${SGLANG_PORT:-30000}
CONFIG=${EVAL_CONFIG:-Evalsystem/configs/iter6_qwen35_pass4.yaml}
RUN_DIR=${EVAL_RUN_DIR:-$ROOT/Evalsystem/output/runs/qwen35_iter6_pass4_0930}
LOG_DIR="$ROOT/Evalsystem/output/services/$(basename "$RUN_DIR")"
mkdir -p "$LOG_DIR"
cp "${BASH_SOURCE[0]}" "$LOG_DIR/runner.sh"
exec > >(tee -a "$LOG_DIR/runner.log") 2>&1

server_pid=
finish() {
    result=$?
    trap - EXIT
    if [[ -n "$server_pid" ]]; then
        kill "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
    printf '%s\n' "$result" > "$LOG_DIR/runner.exit"
    exit "$result"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

SGLANG_PYTHON="$ROOT/.venv-sglang-server/bin/python"
"$SGLANG_PYTHON" - "$QWEN_CHECKPOINT" "$LOG_DIR" <<'PY'
import importlib.metadata as metadata
import json
import sys
from pathlib import Path
import torch

model, logs = map(Path, sys.argv[1:])
index = json.loads((model / 'model.safetensors.index.json').read_text())
missing = [s for s in set(index['weight_map'].values()) if not (model / s).is_file()]
if missing:
    raise RuntimeError(f'Missing model shards: {missing}')
if not torch.cuda.is_available():
    raise RuntimeError('This runner must execute inside a GPU job')
versions = {n: metadata.version(n) for n in ('sglang', 'torch', 'transformers')}
devices = [{'name': torch.cuda.get_device_name(i),
            'memory_bytes': torch.cuda.get_device_properties(i).total_memory}
           for i in range(torch.cuda.device_count())]
(logs / 'runtime.json').write_text(json.dumps(
    {'python': sys.version, 'versions': versions, 'cuda': torch.version.cuda,
     'devices': devices, 'model_path': str(model)}, indent=2))
print('GPU runtime:', versions, devices, flush=True)
PY

# Reuse the verified shared Python 3.12 EnvEval environment; workers have no PyPI access.
EVAL_PYTHON="$ROOT/.venv/bin/python"
"$EVAL_PYTHON" - "$ROOT/tmp/ailab1_repro_0930/requirements-local.txt" "$LOG_DIR" <<'PY'
import importlib.metadata as metadata
import json
import sys
from pathlib import Path

versions = {}
for line in Path(sys.argv[1]).read_text().splitlines():
    if not line.strip() or line.startswith('#'):
        continue
    name, expected = line.split('==')
    actual = metadata.version(name)
    if actual != expected:
        raise RuntimeError(f'{name}: installed {actual}, expected {expected}')
    versions[name] = actual
Path(sys.argv[2], 'eval-runtime.json').write_text(json.dumps(
    {'python': sys.version, 'versions': versions}, indent=2))
print('EnvEval shared environment verified', flush=True)
PY
export TRITON_CACHE_DIR=/tmp/toolagent-sglang-triton

"$SGLANG_PYTHON" -m sglang.launch_server \
    --model-path "$QWEN_CHECKPOINT" \
    --host 127.0.0.1 --port "${SGLANG_PORT:-30000}" \
    --dtype bfloat16 --tp-size "${SGLANG_TP_SIZE:-2}" \
    --context-length 262144 --mem-fraction-static 0.85 \
    --max-running-requests 2 --chunked-prefill-size 8192 \
    > "$LOG_DIR/sglang.log" 2>&1 &
server_pid=$!

"$EVAL_PYTHON" - "$QWEN_ENDPOINT" "$QWEN_CHECKPOINT" "$LOG_DIR" "$server_pid" <<'PY'
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

endpoint, model, logs, pid = sys.argv[1:]
deadline = time.monotonic() + 1200
while time.monotonic() < deadline:
    os.kill(int(pid), 0)
    try:
        with urllib.request.urlopen(endpoint + '/health', timeout=5) as response:
            if response.status == 200:
                break
    except (urllib.error.URLError, TimeoutError):
        time.sleep(5)
else:
    raise TimeoutError('SGLang did not become healthy within 20 minutes')
with urllib.request.urlopen(endpoint + '/get_model_info', timeout=30) as response:
    info = json.load(response)
if info['model_path'] != model:
    raise RuntimeError(f'SGLang serves {info["model_path"]!r}, expected {model!r}')
Path(logs, 'model-info.json').write_text(json.dumps(info, indent=2))
print('SGLang ready:', info['model_path'], flush=True)
PY

# A separate one-attempt smoke must finish without infrastructure errors.
SMOKE_DIR="${RUN_DIR}_smoke"
"$EVAL_PYTHON" -m Evalsystem --config "$CONFIG" \
    --input ToolAgent_iter6_20260928/exports/query_6e8e0ab5f79d40db89828e46b1a2bd07_slime_rl.jsonl \
    --row 0 --samples 1 --judge-mode grade --run-dir "$SMOKE_DIR" --display normal

"$EVAL_PYTHON" - "$SMOKE_DIR" <<'PY'
import json
import sys
from pathlib import Path
attempts = [json.loads(p.read_text())
            for p in (Path(sys.argv[1]) / 'details/attempts').glob('*.json')]
if len(attempts) != 1 or attempts[0]['status'] != 'complete':
    raise RuntimeError('Smoke did not complete one real solver attempt')
print('Smoke termination:', attempts[0]['termination_reason'], flush=True)
PY

# Preserve the three original tasks and four samples. API judging runs on an API-connected host.
"$EVAL_PYTHON" -m Evalsystem rollout --config "$CONFIG" --run-dir "$RUN_DIR" --display normal
"$EVAL_PYTHON" -m Evalsystem judge --run-dir "$RUN_DIR" --judge-mode grade --display normal
