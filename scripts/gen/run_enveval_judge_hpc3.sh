#!/usr/bin/env bash
# Append LLM judgments to one existing run with the configured worker count.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"
RUN_DIR=$(cd "${1:?Pass an existing Evalsystem run directory}" && pwd)
LOG_DIR="$ROOT/Evalsystem/output/services/$(basename "$RUN_DIR")"
mkdir -p "$LOG_DIR"
exec >> "$LOG_DIR/llm_judge.log" 2>&1
printf '%s\n' "$$" > "$LOG_DIR/llm_judge.pid"
export PYTHONUNBUFFERED=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
# The configured internal service needs no authentication; the SDK requires a key.
export HPC3_JUDGE_API_KEY=${HPC3_JUDGE_API_KEY:-local-no-auth}
finish() {
    result=$?
    trap - EXIT
    printf '%s\n' "$result" > "$LOG_DIR/llm_judge.exit"
    exit "$result"
}
trap finish EXIT
trap 'exit 143' TERM

"$ROOT/.venv-hpc3/bin/python" - "$RUN_DIR" "$LOG_DIR" <<'PY'
import json
import asyncio
import os
import re
import socket
import sys
from pathlib import Path
import yaml
from Evalsystem.run import main

api_file = Path('/data/user/hxu827/Envfactory/api.md')
text = api_file.read_text()
os.environ['HPC3_JUDGE_ENDPOINT'] = re.findall(r'https?://[^\s`"<>]+', text)[0].rstrip('/')
os.environ['HPC3_JUDGE_MODEL'] = re.search(r'^model\s*:\s*(\S+)', text, re.M | re.I).group(1)
config_path = 'Evalsystem/configs/judge_hpc3_ds4.yaml'
concurrency = yaml.safe_load(Path(config_path).read_text())['concurrency']
runtime = {'host': socket.gethostname(), 'api_file': str(api_file),
           'model': os.environ['HPC3_JUDGE_MODEL'], 'run_dir': sys.argv[1],
           'judge_id': 'primary', 'concurrency_per_run': concurrency,
           'planned_concurrency_two_runs': concurrency * 2, 'planned_judgments': 1024}
Path(sys.argv[2], 'llm_judge_runtime.json').write_text(json.dumps(runtime, indent=2) + '\n')
print('LLM Judge runtime:', json.dumps(runtime), flush=True)
asyncio.run(main(['judge', '--run-dir', sys.argv[1], '--judge-mode', 'llm',
      '--judge-id', 'primary', '--judge-config', config_path,
      '--display', 'progress']))
PY
