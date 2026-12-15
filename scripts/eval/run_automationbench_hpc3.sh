#!/usr/bin/env bash
# Run inside an HPC3 GPU allocation. For four 4B replicas use TP_SIZE=1 DP_SIZE=4.
set -euo pipefail

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
: "${MODEL_PATH:?Set MODEL_PATH to the local checkpoint directory}"
SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-$(basename "$MODEL_PATH")}
RUN_DIR=${RUN_DIR:-$PROJECT_DIR/eval_results/automationbench/$SERVED_MODEL_NAME}
SLIME_ACTIVATE_SCRIPT=${SLIME_ACTIVATE_SCRIPT:-/data/user/wangzilin/envs/slime_v2/activate.sh}
AUTOMATIONBENCH_ROOT=${AUTOMATIONBENCH_ROOT:-/data/user/wangzilin/Projects/AutomationBench}
TOOLAGENT_EVAL_PYTHON=${TOOLAGENT_EVAL_PYTHON:-$AUTOMATIONBENCH_ROOT/.venv/bin/python}
PORT=${PORT:-$((30100 + ${SLURM_JOB_ID:-0} % 1000))}
CONTEXT_LENGTH=${CONTEXT_LENGTH:-262144}
export HF_HUB_OFFLINE=1
export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}
export OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-1}
export MKL_NUM_THREADS=${MKL_NUM_THREADS:-1}
export NUMEXPR_NUM_THREADS=${NUMEXPR_NUM_THREADS:-1}
export VECLIB_MAXIMUM_THREADS=${VECLIB_MAXIMUM_THREADS:-1}
export RAYON_NUM_THREADS=${RAYON_NUM_THREADS:-1}
export TOKIO_WORKER_THREADS=${TOKIO_WORKER_THREADS:-1}
export TOKENIZERS_PARALLELISM=${TOKENIZERS_PARALLELISM:-false}

export QWEN_ARGUMENT_PARSER=${QWEN_ARGUMENT_PARSER:-schema-v1}
case $QWEN_ARGUMENT_PARSER in
    schema-v1|schema-v2) server=(python "$PROJECT_DIR/scripts/eval/launch_qwen_sglang.py")
               parser_args=(--qwen-argument-parser "$QWEN_ARGUMENT_PARSER") ;;
    legacy) server=(python -m sglang.launch_server); parser_args=() ;;
    *) echo "Expected QWEN_ARGUMENT_PARSER=schema-v1, schema-v2 or legacy" >&2; exit 2 ;;
esac
unset QWEN_DECODE_COUNTS_PATH
case ${QWEN_DECODE_AUDIT:-0} in
    0) ;;
    1) [[ $QWEN_ARGUMENT_PARSER != legacy ]] || { echo "Decode counters require a schema launcher" >&2; exit 2; }
       export QWEN_DECODE_COUNTS_PATH="$RUN_DIR/decode-counts.jsonl"
       parser_args+=(--decode-audit) ;;
    *) echo "Expected QWEN_DECODE_AUDIT=0 or 1" >&2; exit 2 ;;
esac
server+=(--model-path "$MODEL_PATH" --served-model-name "$SERVED_MODEL_NAME"
    --host 127.0.0.1 --port "$PORT" --dtype bfloat16 --tp-size "${TP_SIZE:-1}" --dp-size "${DP_SIZE:-1}"
    --context-length "$CONTEXT_LENGTH" --mem-fraction-static "${MEM_FRACTION_STATIC:-0.85}"
    --tool-call-parser qwen3_coder --reasoning-parser qwen3 --trust-remote-code)
evaluation=(python "$PROJECT_DIR/scripts/eval/run_automationbench_sglang.py"
    --automationbench-root "$AUTOMATIONBENCH_ROOT" --eval-python "$TOOLAGENT_EVAL_PYTHON"
    --model-path "$MODEL_PATH" --model "$SERVED_MODEL_NAME" --base-url "http://127.0.0.1:$PORT/v1"
    --run-dir "$RUN_DIR" --context-limit "$CONTEXT_LENGTH" --concurrency "${CONCURRENCY:-16}"
    --max-tasks "${MAX_TASKS:-0}" "${parser_args[@]}")

print_cmd() { printf '%q ' "$@"; printf '\n'; }
print_cmd "${server[@]}"
print_cmd "${evaluation[@]}" --probe-server
print_cmd "${evaluation[@]}"
[[ ${DRY_RUN:-0} != 1 ]] || exit 0

ulimit -u 65536 2>/dev/null || ulimit -u "$(ulimit -Hu)" 2>/dev/null || true
source "$SLIME_ACTIVATE_SCRIPT"
"${evaluation[@]}" --prepare-only
export TRITON_CACHE_DIR
TRITON_CACHE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/automationbench-triton.XXXXXXXX")
models="http://127.0.0.1:$PORT/v1/models"
model_info_url="http://127.0.0.1:$PORT/model_info"
python -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",int(sys.argv[1])))' "$PORT"
setsid "${server[@]}" >"$RUN_DIR/sglang-$(date +%s)-$$.log" 2>&1 &
pid=$!
cleanup() {
    kill -TERM -- "-$pid" 2>/dev/null || true
    for ((i=0; i<10; i++)); do
        kill -0 -- "-$pid" 2>/dev/null || break
        sleep 1
    done
    kill -KILL -- "-$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    for ((i=0; i<15; i++)); do
        python -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",int(sys.argv[1])))' "$PORT" 2>/dev/null && break
        sleep 1
    done
    rm -rf -- "$TRITON_CACHE_DIR"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
deadline=$((SECONDS + 1800))
while :; do
    if ! kill -0 "$pid" 2>/dev/null || ((SECONDS >= deadline)); then
        echo "SGLang failed readiness; see server log in $RUN_DIR" >&2
        exit 1
    fi
    if model_info=$(curl --max-time 3 -fsS "$models" 2>/dev/null); then
        kill -0 "$pid" 2>/dev/null || { echo "SGLang exited during readiness" >&2; exit 1; }
        sglang_info=$(curl --max-time 3 -fsS "$model_info_url" 2>/dev/null || true)
        python -c '
import json, os, sys
name, path, sglang_raw = sys.argv[1:]
payload = json.load(sys.stdin)
matches = [m for m in payload.get("data", []) if m.get("id") == name]
if len(matches) != 1 or matches[0].get("root", name) not in (name, path):
    sys.stderr.write(f"Unexpected /v1/models payload: {payload}\n")
    sys.exit(1)
if sglang_raw:
    info = json.loads(sglang_raw)
    served_path = info.get("model_path")
    if served_path and os.path.realpath(served_path) != os.path.realpath(path):
        sys.stderr.write(f"Unexpected /model_info model_path={served_path!r} != {path!r}\n")
        sys.exit(1)
' "$SERVED_MODEL_NAME" "$MODEL_PATH" "$sglang_info" <<<"$model_info" || {
            echo "Unexpected model identity at $models" >&2
            exit 1
        }
        kill -0 "$pid" 2>/dev/null || { echo "SGLang exited during readiness" >&2; exit 1; }
        break
    fi
    sleep 2
done
"${evaluation[@]}" --probe-server
"${evaluation[@]}"
