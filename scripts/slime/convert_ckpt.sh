#!/usr/bin/env bash
# HF Qwen3.5 -> Megatron torch_dist; configure MODEL_SIZE, MODEL_PATH and REF_LOAD.
set -euo pipefail
SLIME_ACTIVATE_SCRIPT=${SLIME_ACTIVATE_SCRIPT-/data/user/mxubh/slime_build_v2/activate.sh}
if [ -n "$SLIME_ACTIVATE_SCRIPT" ]; then
    [ -f "$SLIME_ACTIVATE_SCRIPT" ] || { echo "Slime runtime activation script not found: $SLIME_ACTIVATE_SCRIPT." >&2; exit 1; }
    source "$SLIME_ACTIVATE_SCRIPT"
fi
PYTHON_BIN=${PYTHON_BIN:-python3}
MODEL_SIZE=${MODEL_SIZE:-4B}
MODEL_PATH=${MODEL_PATH:-/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}}
REF_LOAD=${REF_LOAD:-${MODEL_PATH}_torch_dist}
PROJECT_DIR=$(cd "${PROJECT_DIR:-$(dirname "${BASH_SOURCE[0]}")/../..}" && pwd)
SLIME_DIR=${SLIME_DIR:-$PROJECT_DIR/slime}
MEGATRON_LM_DIR=${MEGATRON_LM_DIR:-/data/user/mxubh/slime_build_v2/Megatron-LM}
for name in SLIME_DIR MEGATRON_LM_DIR MODEL_PATH REF_LOAD; do
    case "${!name}" in /*) ;; *) printf -v "$name" '%s/%s' "$PROJECT_DIR" "${!name}" ;; esac
done
case "$PYTHON_BIN" in */*) case "$PYTHON_BIN" in /*) ;; *) PYTHON_BIN="$PROJECT_DIR/$PYTHON_BIN" ;; esac ;; esac
PYTHON_BIN=$(command -v "$PYTHON_BIN") || { echo "Python interpreter not found: $PYTHON_BIN." >&2; exit 1; }
[ -d "$MODEL_PATH" ] || { echo "HF checkpoint not found at $MODEL_PATH." >&2; exit 1; }
[ -f "$SLIME_DIR/tools/convert_hf_to_torch_dist.py" ] || { echo "Slime converter not found at $SLIME_DIR." >&2; exit 1; }
export PYTHONPATH="${SLIME_DIR}:${MEGATRON_LM_DIR}:${PROJECT_DIR}:${PYTHONPATH:-}"
export HF_HUB_OFFLINE=1
export CUDA_DEVICE_MAX_CONNECTIONS=1
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
source "${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"
cd "${SLIME_DIR}"
"$PYTHON_BIN" -m torch.distributed.run --nproc-per-node 1 tools/convert_hf_to_torch_dist.py \
    "${MODEL_ARGS[@]}" \
    --hf-checkpoint "${MODEL_PATH}" \
    --save "${REF_LOAD}"
