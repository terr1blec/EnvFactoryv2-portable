#!/usr/bin/env bash
# Env setup | native MS-Swift 4.6.2 SFT | Qwen3.5
# Run manually in a dedicated Python 3.12 CUDA environment; the launcher never
# installs dependencies. Requires network, sm_80+, and nvcc for source/JIT builds.
set -euo pipefail
PYTHON_BIN="${PYTHON_BIN:-python}"
TORCH_VERSION=2.9.1
TORCHVISION_VERSION=0.24.1
CUDA_TAG=cu128
FLASH_ATTN_VERSION=2.8.3
CAUSAL_CONV1D_VERSION=1.6.2.post1
TORCH_PIN="torch==${TORCH_VERSION}+${CUDA_TAG}"
step() { echo; echo "=== $* ==="; }

step "1. ms-swift (fixed release) and Qwen3.5 transformers gate"
# 4.6.2 wheel METADATA caps transformers<5.27.0; qwen3_5 model gate is
# >=5.2.0. The native padding_free/SP1 path additionally requires >=5.9.0;
# satisfy that optional SP override too, not an arbitrary/newer version pin.
# No upgrade switch: never silently move the framework to a future release.
"$PYTHON_BIN" -m pip install "ms-swift==4.6.2" "transformers>=5.9.0,<5.27.0"

step "2. torch (pinned)"
# Install after ms-swift. Keep the torch minor/CUDA/ABI compatible with the
# flash-attn wheel; newer torch can force a costly source-build fallback.
"$PYTHON_BIN" -m pip install "$TORCH_PIN" "torchvision==${TORCHVISION_VERSION}+${CUDA_TAG}" \
    --index-url "https://download.pytorch.org/whl/${CUDA_TAG}"

step "3. deepspeed"
# Keep the original <0.19 range; ninja/packaging are source-build dependencies.
"$PYTHON_BIN" -m pip install "deepspeed<0.19" ninja packaging

step "4. Qwen3.5 model dependencies"
# The native multimodal registry checks qwen_vl_utils and decord even for
# text-only SFT. FLA supplies the gated-delta-net packed/SP kernels.
"$PYTHON_BIN" -m pip install "qwen_vl_utils>=0.0.14" decord "flash-linear-attention>=0.4.2"

step "5. flash-attn"
# Wheel matches Python 3.12, CUDA 12, torch 2.9 and C++11 ABI. Source fallback
# needs a CUDA toolkit and substantial RAM; only this manual setup invokes it.
FLASH_ATTN_WHEEL="https://github.com/Dao-AILab/flash-attention/releases/download/v${FLASH_ATTN_VERSION}/flash_attn-${FLASH_ATTN_VERSION}%2Bcu12torch2.9cxx11abiTRUE-cp312-cp312-linux_x86_64.whl"
"$PYTHON_BIN" -m pip install "$FLASH_ATTN_WHEEL" \
    || "$PYTHON_BIN" -m pip install "flash-attn==${FLASH_ATTN_VERSION}" --no-build-isolation
"$PYTHON_BIN" -c "import flash_attn, flash_attn_2_cuda; print('flash-attn', flash_attn.__version__)"

step "6. causal-conv1d"
# Preserve the original prebuilt check/source fallback (e.g. older GLIBC).
"$PYTHON_BIN" -m pip install "causal-conv1d==${CAUSAL_CONV1D_VERSION}"
if ! "$PYTHON_BIN" -c "import causal_conv1d_cuda" 2>/dev/null; then
    echo "prebuilt causal-conv1d is unusable here -- building from source"
    export CUDA_HOME=${CUDA_HOME:-$(dirname "$(dirname "$(command -v nvcc)")")}
    CAUSAL_CONV1D_FORCE_BUILD=TRUE MAX_JOBS=${MAX_JOBS:-4} NVCC_THREADS=${NVCC_THREADS:-1} \
        "$PYTHON_BIN" -m pip install "causal-conv1d==${CAUSAL_CONV1D_VERSION}" \
        --no-build-isolation --no-binary :all: --force-reinstall
fi
"$PYTHON_BIN" -c "import causal_conv1d, causal_conv1d_cuda; print('causal-conv1d', causal_conv1d.__version__)"

step "7. tilelang"
# Preserve the Hopper/Triton gated-delta backward workaround. Avoid [nvcc],
# which pulls CUDA 13 wheels; repeat torch pin to protect the flash-attn ABI.
"$PYTHON_BIN" -m pip install tilelang "$TORCH_PIN"
"$PYTHON_BIN" -c "import tilelang, tilelang.language; print('tilelang', tilelang.__version__)"

step "8. verify"
# Same interpreter as pip and the launcher. No training or GPU allocation here.
"$PYTHON_BIN" -m swift.cli.sft --help > /dev/null
"$PYTHON_BIN" - <<'PY'
from importlib.metadata import version
import torch, torchvision, transformers, deepspeed
import flash_attn, causal_conv1d, fla, tilelang
import flash_attn_2_cuda, causal_conv1d_cuda, qwen_vl_utils, decord  # noqa: F401
from transformers import Qwen3_5ForConditionalGeneration  # noqa: F401
assert version('ms-swift') == '4.6.2', version('ms-swift')
print('torch          ', torch.__version__, '| cuda', torch.version.cuda,
      '| cxx11abi', torch._C._GLIBCXX_USE_CXX11_ABI)
print('torchvision    ', torchvision.__version__)
print('transformers   ', transformers.__version__)
print('ms-swift       ', version('ms-swift'))
print('deepspeed      ', deepspeed.__version__)
print('flash-attn     ', flash_attn.__version__)
print('causal-conv1d  ', causal_conv1d.__version__)
print('flash-lin-attn ', fla.__version__)
print('tilelang       ', tilelang.__version__)
print('Qwen3.5 model class: OK')
PY
echo "ms-swift 4.6.2 installed in ${CONDA_DEFAULT_ENV:-current env}; CUDA/GPU execution remains unverified."
