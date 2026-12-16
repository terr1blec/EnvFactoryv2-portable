#!/usr/bin/env bash
# Portable tau3_banking (tau2 v1.0.1 banking_knowledge, 97 tasks x 5 trials) evaluator using SGLang.
# Zero HPC4/Slurm assumptions. Aligned with group Bench_Eval commit cbee656.
#
# Required env vars:
#   EVAL_LLM_MODEL, EVAL_LLM_BASE_URL, EVAL_LLM_API_KEY
#   MODEL_PATH (unless BASE_URL is supplied for an already-running 262144-context server)
#
# Usage:
#   EVAL_LLM_MODEL="..." EVAL_LLM_BASE_URL="..." EVAL_LLM_API_KEY="..." \
#   MODEL_PATH="$PWD/sft_checkpoints/.../checkpoint-XXX" \
#   SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
#     bash scripts/eval/run_tau3_banking_portable.sh
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
TAU2_ROOT=${TAU2_ROOT:-$(dirname "$PROJECT_DIR")/tau2-bench}
TAU3_PYTHON=${TAU3_PYTHON:-$TAU2_ROOT/.venv/bin/python}
SGLANG_PYTHON=${SGLANG_PYTHON:-$(command -v python)}
SGLANG_ACTIVATE_SCRIPT=${SGLANG_ACTIVATE_SCRIPT:-}

: "${EVAL_LLM_MODEL:?Set EVAL_LLM_MODEL for user simulator and NL assertion judge}"
: "${EVAL_LLM_BASE_URL:?Set EVAL_LLM_BASE_URL for user simulator and NL assertion judge}"
: "${EVAL_LLM_API_KEY:?Set EVAL_LLM_API_KEY for user simulator and NL assertion judge}"

[[ -x "$TAU3_PYTHON" ]] || {
    echo "ERROR: Missing tau3_banking python at $TAU3_PYTHON (run scripts/eval/setup_tau3_banking.sh)" >&2
    exit 2
}

BASE_URL=${BASE_URL:-}
if [[ -z "$BASE_URL" ]]; then
    : "${MODEL_PATH:?Set MODEL_PATH (or BASE_URL for an existing server)}"
    [[ -f "$MODEL_PATH/config.json" ]] || { echo "ERROR: Missing $MODEL_PATH/config.json" >&2; exit 2; }
fi

SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-$(basename "${MODEL_PATH:-tau3-model}")}
SMOKE=${SMOKE:-0}
if [[ "$SMOKE" == "1" ]]; then
    RUN_SUFFIX="_smoke"
else
    RUN_SUFFIX=""
fi
RUN_DIR=${RUN_DIR:-$PROJECT_DIR/eval_results/tau3_banking/${SERVED_MODEL_NAME}${RUN_SUFFIX}}
PORT=${PORT:-30481}
CONTEXT_LENGTH=${CONTEXT_LENGTH:-262144}
NUM_TRIALS=${NUM_TRIALS:-5}
CONCURRENCY=${CONCURRENCY:-8}
MAX_STEPS=${MAX_STEPS:-200}
MEM_FRACTION_STATIC=${MEM_FRACTION_STATIC:-0.85}
EVAL_JUDGE_EXTRA_BODY=${EVAL_JUDGE_EXTRA_BODY:-auto}
# Default to native qwen3_coder (legacy) to match group Bench_Eval serving; override with schema-v1 if desired.
export QWEN_ARGUMENT_PARSER=${QWEN_ARGUMENT_PARSER:-legacy}

export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"
export TOKENIZERS_PARALLELISM=false
export PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}"

if [[ -n "$SGLANG_ACTIVATE_SCRIPT" ]]; then
    # shellcheck disable=SC1090
    source "$SGLANG_ACTIVATE_SCRIPT"
    SGLANG_PYTHON=$(command -v python)
fi

mkdir -p "$RUN_DIR"
SERVER_PID=""
TRITON_DIR=""

cleanup() {
    if [[ -n "$SERVER_PID" ]]; then
        kill -TERM -- "-$SERVER_PID" 2>/dev/null || true
        for ((i = 0; i < 10; i++)); do
            kill -0 -- "-$SERVER_PID" 2>/dev/null || break
            sleep 1
        done
        kill -KILL -- "-$SERVER_PID" 2>/dev/null || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
    if [[ -n "$TRITON_DIR" ]]; then
        rm -rf -- "$TRITON_DIR"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ -z "$BASE_URL" ]]; then
    NGPUS=${NGPUS:-$(nvidia-smi -L | wc -l | tr -d ' ')}
    TP_SIZE=${TP_SIZE:-1}
    DP_SIZE=${DP_SIZE:-$(( NGPUS / TP_SIZE ))}

    case $QWEN_ARGUMENT_PARSER in
        schema-v1|schema-v2)
            server=("$SGLANG_PYTHON" "$PROJECT_DIR/scripts/eval/launch_qwen_sglang.py")
            ;;
        legacy)
            server=("$SGLANG_PYTHON" -m sglang.launch_server)
            ;;
        *)
            echo "ERROR: Expected QWEN_ARGUMENT_PARSER=legacy, schema-v1, or schema-v2" >&2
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
    BASE_URL="http://127.0.0.1:$PORT/v1"
    printf '%q ' "${server[@]}"; printf '\n'
fi

eval_cmd=(
    "$TAU3_PYTHON" "$PROJECT_DIR/scripts/eval/run_tau3_banking_portable.py"
    --tau2-root "$TAU2_ROOT"
    --base-url "$BASE_URL"
    --model "$SERVED_MODEL_NAME"
    --run-dir "$RUN_DIR"
    --concurrency "$CONCURRENCY"
    --num-trials "$NUM_TRIALS"
    --max-steps "$MAX_STEPS"
    --context-limit "$CONTEXT_LENGTH"
    --judge-extra-body "$EVAL_JUDGE_EXTRA_BODY"
)
if [[ "$SMOKE" == "1" ]]; then
    eval_cmd+=(--smoke)
fi

printf '%q ' "${eval_cmd[@]}"; printf '\n'
[[ "${DRY_RUN:-0}" != "1" ]] || exit 0

if [[ -n "${server[*]:-}" ]]; then
    TRITON_DIR=$(mktemp -d "${TMPDIR:-/tmp}/tau3-triton.XXXXXXXX")
    export TRITON_CACHE_DIR="$TRITON_DIR"
    "$SGLANG_PYTHON" -c 'import socket,sys; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",int(sys.argv[1])))' "$PORT"
    setsid "${server[@]}" >"$RUN_DIR/sglang-$(date +%s)-$$.log" 2>&1 &
    SERVER_PID=$!

    deadline=$((SECONDS + 1800))
    while :; do
        if ! kill -0 "$SERVER_PID" 2>/dev/null || ((SECONDS >= deadline)); then
            echo "ERROR: SGLang failed readiness; check logs in $RUN_DIR" >&2
            exit 1
        fi
        if curl --max-time 3 -fsS "${BASE_URL%/v1}/v1/models" >/dev/null 2>&1; then
            break
        fi
        sleep 2
    done
fi

"${eval_cmd[@]}"

echo "=== FINAL TAU3_BANKING SUMMARY ($SERVED_MODEL_NAME) ==="
"$TAU3_PYTHON" - "$RUN_DIR/metrics.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
print(f"Tasks / Sims : {m['total_tasks']} / {m['total_simulations']}")
print(f"Avg Reward   : {100.0 * m['avg_reward']:.2f}%")
for k in range(1, 6):
    key = f"pass_hat_{k}"
    if key in m:
        print(f"Pass^{k}       : {100.0 * m[key]:.2f}%")
print("Terminations :", m.get("terminations", {}))
PY
