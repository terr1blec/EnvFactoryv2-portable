#!/usr/bin/env bash
# One-off: HF Qwen3.5-4B -> Megatron torch_dist, needed for slime --ref-load.
set -euo pipefail
MODEL_SIZE=${MODEL_SIZE:-4B}
MODEL_PATH=${MODEL_PATH:-/data/user/mxubh/models/Qwen3.5/Qwen3.5-${MODEL_SIZE}}
PROJECT_DIR=$(cd "${PROJECT_DIR:-$(dirname "${BASH_SOURCE[0]}")/../..}" && pwd)
SLIME_DIR=${SLIME_DIR:-$PROJECT_DIR/slime}
MEGATRON_LM_DIR=${MEGATRON_LM_DIR:-/data/user/mxubh/slime_build/Megatron-LM}
export PYTHONPATH="${SLIME_DIR}:${MEGATRON_LM_DIR}:${PROJECT_DIR}"
export HF_HUB_OFFLINE=1
export CUDA_DEVICE_MAX_CONNECTIONS=1
unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
source "${SLIME_DIR}/scripts/models/qwen3.5-${MODEL_SIZE}.sh"
cd "${SLIME_DIR}"
torchrun --nproc-per-node 1 tools/convert_hf_to_torch_dist.py \
    "${MODEL_ARGS[@]}" \
    --hf-checkpoint "${MODEL_PATH}" \
    --save "${MODEL_PATH}_torch_dist"
