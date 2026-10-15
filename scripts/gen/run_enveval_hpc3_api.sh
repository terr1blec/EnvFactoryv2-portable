#!/usr/bin/env bash
# Background API client for the existing HPC3 DS V4 Flash inference service.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"
export PYTHONUNBUFFERED=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
# The internal endpoint needs no authentication; the SDK requires a nonempty key.
export HPC3_DS4_API_KEY=${HPC3_DS4_API_KEY:-local-no-auth}
export TOOLAGENT_ROOT="$ROOT/Evalsystem/evaldata/toolagent_slime_rl_20261014-1"
CONFIG=Evalsystem/configs/slime_20261015_ds4_flash_pass8.yaml
RUN_DIR="$ROOT/Evalsystem/output/runs/ds4_flash_slime_pass8_1015"
LOG_DIR="$ROOT/Evalsystem/output/services/ds4_flash_slime_pass8_1015"
EVAL_PYTHON="$ROOT/.venv-hpc3/bin/python"
mkdir -p "$LOG_DIR"
exec >> "$LOG_DIR/runner.log" 2>&1

finish() {
    result=$?
    trap - EXIT
    printf '%s\n' "$result" > "$LOG_DIR/runner.exit"
    exit "$result"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"$EVAL_PYTHON" - "$LOG_DIR" <<'PY'
import importlib.metadata as metadata
import json
import os
import socket
import sys
import urllib.request
from pathlib import Path

from Evalsystem.core.tasks import load_tasks
from Evalsystem.runtime.backends import APIBackend
from Evalsystem.evaluation.grade import grade_judge

versions = {name: metadata.version(name) for name in
            ('openai', 'openai-agents', 'httpx', 'litellm', 'transformers',
             'pydantic', 'rich', 'PyYAML', 'python-dotenv')}
with urllib.request.urlopen('http://ACD1-8:30000/get_server_info', timeout=30) as response:
    args = json.load(response)
service = {key: args.get(key) for key in
           ('model_path', 'served_model_name', 'context_length', 'max_req_input_len',
            'reasoning_parser', 'tool_call_parser', 'tp_size')}
if service['served_model_name'] != 'DeepSeek-V4-Flash':
    raise RuntimeError(f'Unexpected served model: {service["served_model_name"]}')
record = {'python': sys.version, 'versions': versions, 'host': socket.gethostname(),
          'runner_pid': os.getppid(), 'execution_mode': 'background API client',
          'service': service,
          'evaluator_context_limit': 262144,
          'context_limit_decision': 'Keep the original evaluator configuration; '
                                    'record the existing service limit without changing scores or budgets.'}
Path(sys.argv[1], 'runtime.json').write_text(json.dumps(record, indent=2))
print('HPC3 API runtime:', json.dumps(record), flush=True)
PY

# The same val row 0, one-attempt smoke as the Qwen runner; it is not part of pass@8.
SMOKE_DIR="${RUN_DIR}_smoke"
"$EVAL_PYTHON" -m Evalsystem --config "$CONFIG" \
    --input "$TOOLAGENT_ROOT/toolagent_slime_val.jsonl" \
    --row 0 --samples 1 --judge-mode grade --run-dir "$SMOKE_DIR" --display progress

"$EVAL_PYTHON" - "$SMOKE_DIR" <<'PY'
import json
import sys
from pathlib import Path

attempts = [json.loads(p.read_text())
            for p in (Path(sys.argv[1]) / 'details/attempts').glob('*.json')]
if len(attempts) != 1 or attempts[0]['status'] != 'complete':
    raise RuntimeError('Smoke did not complete one real solver attempt')
attempt = attempts[0]
print('Smoke:', json.dumps({key: attempt.get(key) for key in
                           ('status', 'termination_reason', 'num_tool_calls',
                            'num_rejected_calls', 'usage')}), flush=True)
PY

# All original train + val tasks, eight independent attempts and original Grade.
"$EVAL_PYTHON" -m Evalsystem --config "$CONFIG" --run-dir "$RUN_DIR" --display progress
