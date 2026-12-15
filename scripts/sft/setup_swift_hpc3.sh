#!/usr/bin/env bash
# Run in the dedicated Python 3.12 conda prefix; see docs/HPC3_ENV_SETUP.md.
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
PROJECT_DIR=$(cd "${PROJECT_DIR:-/data/user/wangzilin/Projects/EnvFactoryv2}" && pwd)
SFT_PREFIX=${SFT_PREFIX:-/data/user/wangzilin/miniconda3/envs/swift-qwen35}
[[ ${CONDA_PREFIX:-} == "$SFT_PREFIX" ]] || die "Activate $SFT_PREFIX first."
export PYTHONNOUSERSITE=1
unset PYTHONPATH
python -c 'import os, sys; assert sys.version_info[:2] == (3,12) and os.path.samefile(sys.prefix, os.environ["CONDA_PREFIX"])'
if ! command -v module >/dev/null && [[ -r /etc/profile.d/modules.sh ]]; then
    source /etc/profile.d/modules.sh
fi
command -v module >/dev/null || die "Initialize the HPC3 environment modules first."
module load cuda/12.8 gcc/11.5

export PIP_INDEX_URL=${PIP_INDEX_URL:-http://harbor.internal.com:8081/repository/pypi-hkust/simple}
export PIP_DEFAULT_TIMEOUT=${PIP_DEFAULT_TIMEOUT:-60}
export PIP_TRUSTED_HOST=${PIP_TRUSTED_HOST:-harbor.internal.com}
export PIP_CONFIG_FILE=/dev/null PIP_DISABLE_PIP_VERSION_CHECK=1
unset PIP_EXTRA_INDEX_URL
TORCH_RAW_BASE_URL=${TORCH_RAW_BASE_URL:-http://harbor.internal.com:8081/repository/pytorch-r2-cu128-raw}
WHEEL_DIR=${WHEEL_DIR:-/data/user/wangzilin/env_wheels}
MS_SWIFT_SRC=${MS_SWIFT_SRC:-}
if [[ -z $MS_SWIFT_SRC ]]; then
    for archive in "$WHEEL_DIR"/ms-swift-*.tar.gz; do
        [[ -f $archive ]] || continue
        if [[ -z $MS_SWIFT_SRC || $archive -nt $MS_SWIFT_SRC ]]; then MS_SWIFT_SRC=$archive; fi
    done
fi
[[ -f $MS_SWIFT_SRC ]] || die "Upload ms-swift-<sha>.tar.gz to $WHEEL_DIR or set MS_SWIFT_SRC."
# An explicitly empty digest opts out for alternate artifacts.
TORCH_WHL_SHA256=${TORCH_WHL_SHA256-7cb4018f4ce68b61fd3ef87dc1c4ca520731c7b5b200e360ad47b612d7844063}
TORCHVISION_WHL_SHA256=${TORCHVISION_WHL_SHA256-cf84eae1d2d12a7d261a7496eca00dd927b71792011b1e84d4162c950eb3201d}
verify_sha256() {
    local file=$1 expected=$2 actual
    [[ -n $expected ]] || return 0
    actual=$(sha256sum < "$file")
    [[ ${actual%% *} == "$expected" ]] || die "SHA256 mismatch: $file"
}
verify_sha256 "$MS_SWIFT_SRC" "${MS_SWIFT_SHA256:-}"
TORCH_VERSION=2.9.1
TORCHVISION_VERSION=0.24.1
CUDA_TAG=cu128
CAUSAL_CONV1D_VERSION=1.6.2.post1
pins=("torch==${TORCH_VERSION}+${CUDA_TAG}" "torchvision==${TORCHVISION_VERSION}+${CUDA_TAG}")
install() { python -m pip install "$@"; }

echo "1. Installing pinned CUDA wheels"
el8_dir=$WHEEL_DIR/built_el8
mkdir -p "$el8_dir"
suffix=cp312-cp312-manylinux_2_28_x86_64.whl
torch_wheels=("$WHEEL_DIR/torch-${TORCH_VERSION}+${CUDA_TAG}-$suffix" "$WHEEL_DIR/torchvision-${TORCHVISION_VERSION}+${CUDA_TAG}-$suffix")
temp_paths=()
cleanup() {
    local path
    for path in "${temp_paths[@]}"; do rm -rf -- "$path"; done
}
trap cleanup EXIT
for whl in "${torch_wheels[@]}"; do
    [[ -f $whl ]] && continue
    name=${whl##*/}
    part=$(mktemp "$whl.XXXXXX")
    temp_paths+=("$part")
    if ! curl -fL "${TORCH_RAW_BASE_URL%/}/${name/+/%2B}" -o "$part"; then
        die "Failed to download $name from $TORCH_RAW_BASE_URL"
    fi
    mv "$part" "$whl"
done
verify_sha256 "${torch_wheels[0]}" "$TORCH_WHL_SHA256"
verify_sha256 "${torch_wheels[1]}" "$TORCHVISION_WHL_SHA256"
install "${torch_wheels[@]}"
pins=(--find-links "$WHEEL_DIR" "${pins[@]}")

echo "2. Installing Swift from $MS_SWIFT_SRC"
install_proxy_dep() {
    local proxy
    for proxy in proxy-aliyun proxy-tsing pypi-hkust; do
        install --index-url "http://harbor.internal.com:8081/repository/$proxy/simple" "$1" && return 0
    done
    die "Could not install $1 from any HPC3 proxy."
}
install_proxy_dep 'uvicorn<0.56'
install_proxy_dep 'httpx2<2.18.1'
install "${pins[@]}" "$MS_SWIFT_SRC" 'uvicorn<0.56' 'httpx2<2.18.1'

echo "3. Installing training dependencies"
install "${pins[@]}" 'deepspeed<0.19' ninja packaging wheel 'qwen_vl_utils>=0.0.14' decord 'flash-linear-attention>=0.4.2' liger-kernel \
    'jsonschema>=4,<5' python-dotenv
echo "4. Installing ABI-matched flash-attn"
if [[ -z ${FLASH_ATTN_WHL:-} ]]; then
    for whl in "$el8_dir"/flash_attn-2.8.3*.whl; do
        [[ -f $whl ]] && { FLASH_ATTN_WHL=$whl; break; }
    done
fi
install_flash() {
    install --force-reinstall --no-deps "$1" && python -c 'import torch, flash_attn, flash_attn_2_cuda'
}
if [[ ! -f ${FLASH_ATTN_WHL:-} ]] || ! install_flash "$FLASH_ATTN_WHL"; then
    echo "Building flash-attn (~45-50 min). Use a Slurm CPU allocation with >=12 CPUs / 96G RAM to avoid login-node cicc OOM."
    build_dir=$(mktemp -d "$el8_dir/.build.XXXXXX")
    temp_paths+=("$build_dir")
    FLASH_ATTENTION_FORCE_BUILD=TRUE FLASH_ATTN_CUDA_ARCHS=${FLASH_ATTN_CUDA_ARCHS:-'80;90'} \
        MAX_JOBS=${MAX_JOBS:-8} NVCC_THREADS=${NVCC_THREADS:-1} \
        python -m pip wheel --no-deps --no-cache-dir --no-build-isolation --no-binary=flash-attn \
        --find-links "$WHEEL_DIR" --wheel-dir "$build_dir" 'flash-attn==2.8.3'
    built=("$build_dir"/flash_attn-2.8.3*.whl)
    [[ ${#built[@]} == 1 && -f ${built[0]} ]] || die "Expected one flash-attn wheel in $build_dir"
    install_flash "${built[0]}"
    FLASH_ATTN_WHL=$el8_dir/${built[0]##*/}
    mv "${built[0]}" "$FLASH_ATTN_WHL"
    rmdir "$build_dir"
fi
echo "5. Checking causal-conv1d on this glibc"
causal="causal-conv1d==$CAUSAL_CONV1D_VERSION"
if ! install --only-binary=:all: --no-deps --find-links "$WHEEL_DIR" "$causal" ||
   ! python -c 'import torch, causal_conv1d_cuda'; then
    nvcc=$(command -v nvcc) || die "CUDA 12.8 nvcc required for causal-conv1d build."
    export CUDA_HOME=$(dirname "$(dirname "$nvcc")")
    export CAUSAL_CONV1D_FORCE_BUILD=TRUE MAX_JOBS=${MAX_JOBS:-4}
    install --no-deps --force-reinstall --no-cache-dir --no-build-isolation --no-binary=causal-conv1d \
        --find-links "$WHEEL_DIR" "$causal"
fi

echo "6. Installing tilelang with torch pinned"
install tilelang "${pins[@]}"
echo "7. Verifying imports and tool-call serialization"
"$CONDA_PREFIX/bin/swift" sft --help >/dev/null
python - <<'PY'
import re
import dotenv, jsonschema
from importlib.metadata import version
import torch, torchvision, transformers, swift, deepspeed
import flash_attn, flash_attn_2_cuda, causal_conv1d, causal_conv1d_cuda
import fla, tilelang, tilelang.language, liger_kernel, qwen_vl_utils, decord
from transformers import Qwen3ForCausalLM, Qwen3_5ForConditionalGeneration
from swift.agent_template.mapping import agent_template_map

assert (torch.__version__, torchvision.__version__) == ("2.9.1+cu128", "0.24.1+cu128")
template = agent_template_map["qwen3_5"]()
call = {"name": "probe", "arguments": {"x": None, "y": "ok", "a": False, "b": True, "s": "None"}}
rendered = template._format_tool_calls([{"role": "tool_call", "content": call}])
assert re.search(r"<parameter=x>\s*null\s*</parameter>", rendered), rendered
assert re.search(r"<parameter=y>\s*ok\s*</parameter>", rendered), rendered
for key, value in (("a", "false"), ("b", "true"), ("s", "None")):
    assert re.search(rf"<parameter={key}>\s*{value}\s*</parameter>", rendered), rendered
print(rendered, "\ntorch:", torch.__version__, "CUDA:", torch.version.cuda,
      "C++11 ABI:", torch._C._GLIBCXX_USE_CXX11_ABI)
for dist in ("liger-kernel", "flash-linear-attention", "qwen-vl-utils", "decord"):
    print(f"{dist}: {version(dist)}")
PY
manifest=$CONDA_PREFIX/env_manifest.freeze.txt
tmp=$(mktemp "$manifest.XXXXXX")
temp_paths+=("$tmp")
{
    repo_sha=$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || cat "$PROJECT_DIR/.envfactory_commit" 2>/dev/null || echo "unknown")
    printf '# EnvFactoryv2 %s\n' "$repo_sha"
    if [[ -f $WHEEL_DIR/ms_swift_main.sha ]]; then
        printf '# ms-swift %s\n' "$(cat "$WHEEL_DIR/ms_swift_main.sha")"
    fi
    sha256sum "$MS_SWIFT_SRC" "${torch_wheels[@]}" "$FLASH_ATTN_WHL" | sed 's/^/# sha256 /'
    python -m pip freeze
} > "$tmp"
mv "$tmp" "$manifest"
echo "Wrote $manifest. GPU execution requires a separate smoke run."
