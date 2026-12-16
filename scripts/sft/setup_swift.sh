#!/usr/bin/env bash
# Env setup | MS-Swift SFT | Qwen3 & Qwen3.5
#
#   conda create -n swift python=3.12
#   conda activate swift
#   bash scripts/sft/setup_swift.sh
#
# Needs outbound network. Python 3.12 and an NVIDIA GPU of sm_80 or newer are
# assumed. A CUDA toolkit matching CUDA_TAG must be on PATH (`nvcc --version`)
# only if a prebuilt wheel is missing and a source build is triggered.

set -euo pipefail

TORCH_VERSION=2.9.1
TORCHVISION_VERSION=0.24.1
CUDA_TAG=cu128
FLASH_ATTN_VERSION=2.8.3
CAUSAL_CONV1D_VERSION=1.6.2.post1
INSTALL_VLLM=${INSTALL_VLLM:-0}

TORCH_PIN="torch==${TORCH_VERSION}+${CUDA_TAG}"
step() { echo; echo "=== $* ==="; }

step "1. ms-swift"
# Pulls the framework set: transformers, accelerate, trl, peft, datasets,
# tensorboard. It declares no torch, and nothing `swift sft` needs at train
# time -- every step below is what it leaves out.
pip install ms-swift -U

step "2. torch (pinned)"
# Must run after step 1 and must stay pinned. Unpinned, the resolve takes the
# newest torch, and neither flash-attn nor causal-conv1d ships a prebuilt wheel
# past torch2.10 -- both would fall back to a slow source build.
pip install "$TORCH_PIN" "torchvision==${TORCHVISION_VERSION}+${CUDA_TAG}" \
    --index-url "https://download.pytorch.org/whl/${CUDA_TAG}"

step "3. deepspeed"
# For --deepspeed zero3. ms-swift's require_version('deepspeed') is unbounded;
# <0.19 is what its own requirements/install_all.sh pins. ninja/packaging are
# build deps for the source builds below.
pip install "deepspeed<0.19" ninja packaging 'jsonschema>=4,<5' python-dotenv

step "4. Qwen3.5 model dependencies"
# Qwen3.5 is natively multimodal, so ms-swift registers even the dense models
# under MLLMModelType.qwen3_5 with a hard require_version gate on
# qwen_vl_utils and decord -- it fails at model load, not at install.
# flash-linear-attention supplies the gated-delta-net kernels. Qwen3 needs none
# of this.
pip install "qwen_vl_utils>=0.0.14" decord "flash-linear-attention>=0.4.2"

step "5. flash-attn"
# Required by --attn_impl, --padding_free and --sequence_parallel_size.
# The wheel must match the interpreter, torch minor, CUDA major and C++11 ABI;
# a mismatch surfaces as an undefined symbol on import, never at install time.
# The source-build fallback takes ~1h and needs >16 GB RAM free.
FLASH_ATTN_WHEEL="https://github.com/Dao-AILab/flash-attention/releases/download/v${FLASH_ATTN_VERSION}/flash_attn-${FLASH_ATTN_VERSION}%2Bcu12torch2.9cxx11abiTRUE-cp312-cp312-linux_x86_64.whl"
pip install "$FLASH_ATTN_WHEEL" \
    || pip install "flash-attn==${FLASH_ATTN_VERSION}" --no-build-isolation
python -c "import flash_attn, flash_attn_2_cuda; print('flash-attn', flash_attn.__version__)"

step "6. causal-conv1d"
# Qwen3.5's gated delta net. transformers has a torch fallback, so this is a
# speed optimisation rather than a hard requirement. Prebuilt wheels need
# GLIBC 2.32; on older systems the import check fails and we compile instead
# (~8 min). MAX_JOBS/NVCC_THREADS are conservative because nvcc runs one cicc
# per gencode concurrently, each peaking near 4 GB.
pip install "causal-conv1d==${CAUSAL_CONV1D_VERSION}"
if ! python -c "import causal_conv1d_cuda" 2>/dev/null; then
    echo "prebuilt causal-conv1d is unusable here -- building from source"
    export CUDA_HOME=${CUDA_HOME:-$(dirname "$(dirname "$(command -v nvcc)")")}
    CAUSAL_CONV1D_FORCE_BUILD=TRUE MAX_JOBS=${MAX_JOBS:-4} NVCC_THREADS=${NVCC_THREADS:-1} \
        pip install "causal-conv1d==${CAUSAL_CONV1D_VERSION}" \
        --no-build-isolation --no-binary :all: --force-reinstall
fi
python -c "import causal_conv1d, causal_conv1d_cuda; print('causal-conv1d', causal_conv1d.__version__)"

step "7. tilelang"
# Hopper correctness fix, not an optimisation. flash-linear-attention refuses to
# run its gated chunk_bwd_dqkwg backward kernel when Triton >= 3.4.0 meets
# sm_90, because Triton miscompiles it (fla-org/flash-linear-attention#640).
# torch 2.9.1 pins triton 3.5.1, so on H100/H800 the guard always fires -- as a
# RuntimeError at the first backward pass, minutes into training. tilelang
# supplies a correct kernel and fla picks it up once importable.
#
# Repeat the torch pin: tilelang declares a bare `torch` and would otherwise be
# free to move it, invalidating the flash-attn wheel. Skip the [nvcc] extra,
# which pulls CUDA 13 wheels. tilelang JIT-compiles at runtime, so the training
# job also needs nvcc on PATH.
pip install tilelang "$TORCH_PIN"
python -c "import tilelang, tilelang.language; print('tilelang', tilelang.__version__)"

step "8. liger-kernel"
# Optional -- run_swift.sh does not pass --use_liger_kernel.
pip install -U liger-kernel

step "9. vLLM"
# Only for `swift infer` / `swift deploy`, never for `swift sft`. It pins its
# own torch, which would break the flash-attn wheel, so it goes last and stays
# off by default. A separate env is safer.
if [[ "$INSTALL_VLLM" == "1" ]]; then
    pip install -U "vllm>=0.17.0"
fi

step "10. verify"
swift sft --help > /dev/null && echo "✅ ms-swift installed in ${CONDA_DEFAULT_ENV:-current env}"
python - <<'PY'
import torch, torchvision, transformers, swift, deepspeed
import flash_attn, causal_conv1d, fla, tilelang
import flash_attn_2_cuda, causal_conv1d_cuda, qwen_vl_utils, decord  # noqa: F401
from transformers import Qwen3ForCausalLM, Qwen3_5ForConditionalGeneration  # noqa: F401
print('torch          ', torch.__version__, '| cuda', torch.version.cuda,
      '| cxx11abi', torch._C._GLIBCXX_USE_CXX11_ABI)
print('torchvision    ', torchvision.__version__)
print('transformers   ', transformers.__version__)
print('ms-swift       ', swift.__version__)
print('deepspeed      ', deepspeed.__version__)
print('flash-attn     ', flash_attn.__version__)
print('causal-conv1d  ', causal_conv1d.__version__)
print('flash-lin-attn ', fla.__version__)
print('tilelang       ', tilelang.__version__)
print('Qwen3 and Qwen3.5 model classes: OK')
PY
echo
echo "If this ran on a node without a GPU, CUDA itself is still unverified."
echo "On a GPU node, before launching scripts/sft/run_swift.sh:"
echo "    python -c 'import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))'"
