#!/usr/bin/env bash
# Portable Claw-Eval evaluator using SGLang (context=122880, max_tokens=16384, trials=3).
# Zero HPC4/Slurm assumptions. Aligned with group Bench_Eval commit cbee656.
#
# Required env vars:
#   EVAL_LLM_MODEL, EVAL_LLM_BASE_URL, EVAL_LLM_API_KEY
#   MODEL_PATH (unless BASE_URL is supplied for an already-running 122880-context server)
#
# Usage:
#   EVAL_LLM_MODEL="..." EVAL_LLM_BASE_URL="..." EVAL_LLM_API_KEY="..." \
#   MODEL_PATH="$PWD/sft_checkpoints/.../checkpoint-XXX" \
#   SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
#     bash scripts/eval/run_claw_eval_portable.sh
set -euo pipefail
export PS1="${PS1:-}"

PROJECT_DIR=${PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}
CLAW_EVAL_ROOT=${CLAW_EVAL_ROOT:-$(dirname "$PROJECT_DIR")/claw-eval}
CLAW_PYTHON=${CLAW_PYTHON:-$CLAW_EVAL_ROOT/.venv/bin/python}
SGLANG_PYTHON=${SGLANG_PYTHON:-$(command -v python)}
SGLANG_ACTIVATE_SCRIPT=${SGLANG_ACTIVATE_SCRIPT:-}

: "${EVAL_LLM_MODEL:?Set EVAL_LLM_MODEL for Claw-Eval judge and simulated user}"
: "${EVAL_LLM_BASE_URL:?Set EVAL_LLM_BASE_URL for Claw-Eval judge and simulated user}"
: "${EVAL_LLM_API_KEY:?Set EVAL_LLM_API_KEY for Claw-Eval judge and simulated user}"

[[ -x "$CLAW_PYTHON" ]] || {
    echo "ERROR: Missing claw_eval python at $CLAW_PYTHON (run scripts/eval/setup_claw_eval.sh)" >&2
    exit 2
}

BASE_URL=${BASE_URL:-}
if [[ -z "$BASE_URL" ]]; then
    : "${MODEL_PATH:?Set MODEL_PATH (or BASE_URL for an existing 122880-context server)}"
    [[ -f "$MODEL_PATH/config.json" ]] || { echo "ERROR: Missing $MODEL_PATH/config.json" >&2; exit 2; }
fi

SERVED_MODEL_NAME=${SERVED_MODEL_NAME:-$(basename "${MODEL_PATH:-claw-model}")}
SMOKE=${SMOKE:-0}
if [[ "$SMOKE" == "1" ]]; then
    RUN_SUFFIX="_smoke"
else
    RUN_SUFFIX=""
fi
RUN_DIR=${RUN_DIR:-$PROJECT_DIR/eval_results/claw_eval/${SERVED_MODEL_NAME}${RUN_SUFFIX}}
PORT=${PORT:-30482}
# Group Bench_Eval pins Claw-Eval context to 122880 tokens and max_tokens to 16384!
CONTEXT_LENGTH=${CONTEXT_LENGTH:-122880}
MAX_TOKENS=${MAX_TOKENS:-16384}
TRIALS=${TRIALS:-3}
SMOKE_TRIALS=${SMOKE_TRIALS:-1}
CONCURRENCY=${CONCURRENCY:-16}
PORT_OFFSET=${PORT_OFFSET:-17000}
MEM_FRACTION_STATIC=${MEM_FRACTION_STATIC:-0.85}
SANDBOX_RUNTIME=${SANDBOX_RUNTIME:-docker}
SANDBOX_IMAGE=${SANDBOX_IMAGE:-claw-eval-agent:latest}
APPTAINER_CONFIG=${APPTAINER_CONFIG:-}
CLAW_TASK_LIST=${CLAW_TASK_LIST:-}
CLAW_TASK_MODE=${CLAW_TASK_MODE:-offline_general}
CLAW_TASK_TAG=${CLAW_TASK_TAG:-}
CLAW_REASONING_FIELD=${CLAW_REASONING_FIELD:-reasoning_content}
EVAL_JUDGE_EXTRA_BODY=${EVAL_JUDGE_EXTRA_BODY:-auto}
MAX_RETRY_ROUNDS=${MAX_RETRY_ROUNDS:-2}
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
    "$CLAW_PYTHON" "$PROJECT_DIR/scripts/eval/run_claw_eval_portable.py"
    --claw-root "$CLAW_EVAL_ROOT"
    --base-url "$BASE_URL"
    --model "$SERVED_MODEL_NAME"
    --model-path "${MODEL_PATH:-}"
    --qwen-argument-parser "$QWEN_ARGUMENT_PARSER"
    --run-dir "$RUN_DIR"
    --context-limit "$CONTEXT_LENGTH"
    --max-tokens "$MAX_TOKENS"
    --trials "$TRIALS"
    --smoke-trials "$SMOKE_TRIALS"
    --concurrency "$CONCURRENCY"
    --port-offset "$PORT_OFFSET"
    --reasoning-field "$CLAW_REASONING_FIELD"
    --sandbox-runtime "$SANDBOX_RUNTIME"
    --sandbox-image "$SANDBOX_IMAGE"
    --task-mode "$CLAW_TASK_MODE"
    --judge-extra-body "$EVAL_JUDGE_EXTRA_BODY"
)
[[ -n "$APPTAINER_CONFIG" ]] && eval_cmd+=(--apptainer-config "$APPTAINER_CONFIG")
[[ -n "$CLAW_TASK_LIST" ]] && eval_cmd+=(--task-list "$CLAW_TASK_LIST")
[[ -n "$CLAW_TASK_TAG" ]] && eval_cmd+=(--tag "$CLAW_TASK_TAG")
[[ "$SMOKE" == "1" ]] && eval_cmd+=(--smoke)

printf '%q ' "${eval_cmd[@]}"; printf '\n'
[[ "${DRY_RUN:-0}" != "1" ]] || exit 0

if [[ -n "${server[*]:-}" ]]; then
    TRITON_DIR=$(mktemp -d "${TMPDIR:-/tmp}/claw-triton.XXXXXXXX")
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

# Auto-resume missing trials while the warm SGLang server is still running.
for ((round = 1; round <= MAX_RETRY_ROUNDS; round++)); do
    missing=$("$CLAW_PYTHON" - "$RUN_DIR/summary.json" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
print(int(s.get("missing_tasks_count", 0)))
PY
)
    if (( missing <= 0 )); then
        break
    fi
    echo "=== [Claw-Eval retry round $round/$MAX_RETRY_ROUNDS] $missing tasks still missing trials; resuming ==="
    "${eval_cmd[@]}"
done

echo "=== FINAL CLAW_EVAL SUMMARY ($SERVED_MODEL_NAME) ==="
"$CLAW_PYTHON" - "$RUN_DIR/summary.json" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
k = s["expected_trials_per_task"]
print(f"Cohort       : {s['completed_tasks']}/{s['tasks']} complete tasks (complete={s['complete']}, missing={s['missing_tasks_count']}, batch_rc={s.get('batch_exit_code')})")
if s["complete"]:
    print(f"Pass@{k}       : {s[f'pass_at_{k}']}/{s['tasks']} ({100.0 * s[f'pass_at_{k}_rate']:.2f}%)")
    print(f"Strict Pass^{k}: {s[f'strict_pass_{k}']}/{s['tasks']} ({100.0 * s[f'strict_pass_{k}_rate']:.2f}%)")
else:
    print(f"ERROR        : Incomplete Claw-Eval run ({s['missing_tasks_count']} tasks missing {k} valid trials); refusing to publish official rates.")
    print(f"Missing head : {s.get('missing_tasks_sample', [])[:8]}")
    sys.exit(1)
print(f"Ctx Failures : {s['context_limit_trials']}")
PY
