#!/usr/bin/env bash
# Portable AutomationBench 600-task evaluator for Qwen3.5 checkpoints using SGLang.
# Zero HPC3/Slurm assumptions. Defaults tuned for 8x H200 (DP_SIZE=8, CONCURRENCY=128).
# Automatically retries timed-out tasks up to MAX_RETRY_ROUNDS so you get clean 600/600 results.
#
# Usage:
#   MODEL_PATH="$PWD/sft_checkpoints/.../checkpoint-XXX" \
#   SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
#   SGLANG_PYTHON="/opt/conda/envs/sglang-eval/bin/python" \
#   AUTOMATIONBENCH_ROOT="$PWD/../AutomationBench" \
#     bash scripts/eval/run_automationbench_portable.sh
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
: "${MODEL_PATH:?Set MODEL_PATH to a local HuggingFace/Swift checkpoint directory}"
[[ -f "$MODEL_PATH/config.json" ]] || { echo "ERROR: Missing $MODEL_PATH/config.json" >&2; exit 2; }

SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-$(basename "$MODEL_PATH")}
RUN_DIR=${RUN_DIR:-$PROJECT_DIR/eval_results/automationbench/$SERVED_MODEL_NAME}
AUTOMATIONBENCH_ROOT=${AUTOMATIONBENCH_ROOT:-$(dirname "$PROJECT_DIR")/AutomationBench}
TOOLAGENT_EVAL_PYTHON=${TOOLAGENT_EVAL_PYTHON:-$AUTOMATIONBENCH_ROOT/.venv/bin/python}
SGLANG_PYTHON=${SGLANG_PYTHON:-$(command -v python)}
SGLANG_ACTIVATE_SCRIPT=${SGLANG_ACTIVATE_SCRIPT:-}

[[ -x "$TOOLAGENT_EVAL_PYTHON" ]] || {
    echo "ERROR: Missing AutomationBench python at $TOOLAGENT_EVAL_PYTHON (run scripts/eval/setup_automationbench.sh)" >&2
    exit 2
}

NGPUS=${NGPUS:-$(nvidia-smi -L | wc -l | tr -d ' ')}
TP_SIZE=${TP_SIZE:-1}
DP_SIZE=${DP_SIZE:-$(( NGPUS / TP_SIZE ))}
CONCURRENCY=${CONCURRENCY:-$(( DP_SIZE * 16 ))}
PORT=${PORT:-30480}
CONTEXT_LENGTH=${CONTEXT_LENGTH:-262144}
MEM_FRACTION_STATIC=${MEM_FRACTION_STATIC:-0.85}
MAX_TASKS=${MAX_TASKS:-0}
MAX_RETRY_ROUNDS=${MAX_RETRY_ROUNDS:-2}
export QWEN_ARGUMENT_PARSER=${QWEN_ARGUMENT_PARSER:-schema-v1}

export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-1}
export OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-1}
export MKL_NUM_THREADS=${MKL_NUM_THREADS:-1}
export NUMEXPR_NUM_THREADS=${NUMEXPR_NUM_THREADS:-1}
export TOKENIZERS_PARALLELISM=false
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"

if [[ -n "$SGLANG_ACTIVATE_SCRIPT" ]]; then
    # shellcheck disable=SC1090
    source "$SGLANG_ACTIVATE_SCRIPT"
    SGLANG_PYTHON=$(command -v python)
fi

case $QWEN_ARGUMENT_PARSER in
    schema-v1|schema-v2)
        server=("$SGLANG_PYTHON" "$PROJECT_DIR/scripts/eval/launch_qwen_sglang.py")
        parser_args=(--qwen-argument-parser "$QWEN_ARGUMENT_PARSER")
        ;;
    legacy)
        server=("$SGLANG_PYTHON" -m sglang.launch_server)
        parser_args=()
        ;;
    *)
        echo "ERROR: Expected QWEN_ARGUMENT_PARSER=schema-v1, schema-v2, or legacy" >&2
        exit 2
        ;;
esac

server+=(
    --model-path "$MODEL_PATH"
    --served-model-name "$SERVED_MODEL_NAME"
    --host 127.0.0.1
    --port "$PORT"
    --dtype bfloat16
    --tp-size "$TP_SIZE"
    --dp-size "$DP_SIZE"
    --context-length "$CONTEXT_LENGTH"
    --mem-fraction-static "$MEM_FRACTION_STATIC"
    --tool-call-parser qwen3_coder
    --reasoning-parser qwen3
    --trust-remote-code
)

evaluation=(
    "$SGLANG_PYTHON" "$PROJECT_DIR/scripts/eval/run_automationbench_sglang.py"
    --automationbench-root "$AUTOMATIONBENCH_ROOT"
    --eval-python "$TOOLAGENT_EVAL_PYTHON"
    --model-path "$MODEL_PATH"
    --model "$SERVED_MODEL_NAME"
    --base-url "http://127.0.0.1:$PORT/v1"
    --run-dir "$RUN_DIR"
    --context-limit "$CONTEXT_LENGTH"
    --concurrency "$CONCURRENCY"
    --max-tasks "$MAX_TASKS"
    "${parser_args[@]}"
)

mkdir -p "$RUN_DIR"
printf '%q ' "${server[@]}"; printf '\n'
printf '%q ' "${evaluation[@]}"; printf '\n'
[[ "${DRY_RUN:-0}" != "1" ]] || exit 0

ulimit -u 65536 2>/dev/null || ulimit -u "$(ulimit -Hu)" 2>/dev/null || true
"${evaluation[@]}" --prepare-only

export TRITON_CACHE_DIR
TRITON_CACHE_DIR=$(mktemp -d "${TMPDIR:-/tmp}/automationbench-triton.XXXXXXXX")
models="http://127.0.0.1:$PORT/v1/models"

"$SGLANG_PYTHON" -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",int(sys.argv[1])))' "$PORT"
setsid "${server[@]}" >"$RUN_DIR/sglang-$(date +%s)-$$.log" 2>&1 &
pid=$!

cleanup() {
    kill -TERM -- "-$pid" 2>/dev/null || true
    for ((i = 0; i < 10; i++)); do
        kill -0 -- "-$pid" 2>/dev/null || break
        sleep 1
    done
    kill -KILL -- "-$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    rm -rf -- "$TRITON_CACHE_DIR"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

deadline=$((SECONDS + 1800))
while :; do
    if ! kill -0 "$pid" 2>/dev/null || ((SECONDS >= deadline)); then
        echo "ERROR: SGLang failed readiness; check logs in $RUN_DIR" >&2
        exit 1
    fi
    if curl --max-time 3 -fsS "$models" >/dev/null 2>&1; then
        break
    fi
    sleep 2
done

"${evaluation[@]}" --probe-server
"${evaluation[@]}"

# Auto-retry timed-out/incomplete tasks while SGLang server is already warm!
for ((round = 1; round <= MAX_RETRY_ROUNDS; round++)); do
    incomplete=$("$SGLANG_PYTHON" - "$RUN_DIR/aggregate.json" <<'PY'
import json, sys
agg = json.load(open(sys.argv[1]))
print(int(agg.get("expected_tasks", 0)) - int(agg.get("completed_tasks", 0)))
PY
)
    if (( incomplete <= 0 )); then
        break
    fi
    echo "=== [Retry round $round/$MAX_RETRY_ROUNDS] $incomplete incomplete/timed-out tasks remaining; resuming ==="
    "${evaluation[@]}"
done

echo "=== FINAL AUTOMATIONBENCH SUMMARY ($SERVED_MODEL_NAME) ==="
"$SGLANG_PYTHON" - "$RUN_DIR/aggregate.json" <<'PY'
import json, sys
agg = json.load(open(sys.argv[1]))
exp = agg["expected_tasks"]; comp = agg["completed_tasks"]; passed = agg["passed_tasks"]
strict_pct = 100.0 * passed / exp
partial_comp = 100.0 * agg["partial_credit_mean"]
partial_strict = partial_comp * comp / exp
print(f"Status        : {agg['status']} ({comp}/{exp} completed, timeouts={agg['timeout_tasks']}, errors={agg['error_tasks']})")
print(f"Strict Pass   : {passed}/{exp} ({strict_pct:.2f}%)")
print(f"Partial Mean  : {partial_strict:.2f}% (strict /600) | {partial_comp:.2f}% (over completed)")
print(f"Diagnostics   : Len={agg['length_stops']} Step={agg['step_limit_stops']} Loop={agg['tasks_with_identical_tool_loop']} Calls={agg['total_model_calls']}")
print("By Domain     :", {k: f"{v['passed']}/{v['completed']}" for k, v in agg["by_domain"].items()})
PY
