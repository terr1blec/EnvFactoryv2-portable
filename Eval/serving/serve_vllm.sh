#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${BENCH_EVAL_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
export BENCH_EVAL_ROOT="$root" PYTHONPATH="$root/Eval" PYTHONDONTWRITEBYTECODE=1
job=${SLURM_JOB_ID:-} inside=0
while (($#)); do
    case "$1" in
        --jobid) job=$2; shift 2 ;;
        --model-config) config=$2; shift 2 ;;
        --chips) chips=$2; shift 2 ;;
        --port) port=$2; shift 2 ;;
        --context) context=$2; shift 2 ;;
        --instance) instance=$2; shift 2 ;;
        --allocated-chips) allocated=$2; shift 2 ;;
        --inside) inside=1; shift ;;
        *) echo "Unknown service option: $1" >&2; exit 2 ;;
    esac
done
[[ "$job" =~ ^[0-9]+$ && "$context" =~ ^(262144|122880|65536)$ ]]
mapfile -t fields < <(python3 - "$config" "$chips" "$instance" "$port" <<'PY'
from pathlib import Path
import sys
from lib.config import model, chips, positive
from lib.paths import P, beneath
m = model(sys.argv[1])
ids = chips(sys.argv[2])
positive(int(sys.argv[4]), 65435)
print(beneath(Path(sys.argv[3]), P.runtime / "services"))
print(m["model"])
print(m["checkpoint"])
print(len(ids))
print(max(ids) + 1)
PY
)
[[ ${#fields[@]} == 5 ]]
instance=${fields[0]} model=${fields[1]} checkpoint=${fields[2]} dp=${fields[3]}
if (( !inside )); then
    allocated=${allocated:-${fields[4]}}
    [[ $allocated =~ ^[0-9]+$ ]] && (( allocated >= fields[4] ))
    mkdir -p "$instance"
    [[ ! -e "$instance/instance.txt" ]] || { echo "Use a fresh service instance directory" >&2; exit 1; }
    exec srun --jobid="$job" --overlap --exact -N1 -n1 -c"$((dp * 8))" --gres="npu:$allocated" \
        --job-name="be-$port" bash "$0" --inside --jobid "$job" --chips "$chips" --port "$port" \
        --context "$context" --instance "$instance" --model-config "$config"
fi
[[ "$job" == "$SLURM_JOB_ID" && "$SLURM_STEP_ID" =~ ^[0-9]+$ ]]
cd "$instance"
printf '%s.%s %s %s %s\n' "$job" "$SLURM_STEP_ID" "$(hostname -s)" "$chips" "$port" > instance.tmp
mv instance.tmp instance.txt
export VLLM_RPC_BASE_PATH
VLLM_RPC_BASE_PATH=$(mktemp -d "/tmp/vllm-${job}-${port}-XXXXXX")
export TMPDIR="$VLLM_RPC_BASE_PATH"
img=$root/Eval/runtime/ascend/rootfs
cann=$img/usr/local/Ascend/cann-9.2.0
pyenv=$root/Eval/runtime/ascend/runtime/python312
export PATH="$pyenv/bin:$cann/bin:$cann/tools/ccec_compiler/bin:$PATH"
export PYTHONPATH="$img/vllm-workspace/vllm-ascend:$img/vllm-workspace/vllm:$img/usr/local/python3.12.13/lib/python3.12/site-packages:$cann/python/site-packages:$cann/opp/built-in/op_impl/ai_core/tbe"
export LD_LIBRARY_PATH="/usr/local/Ascend/driver/lib64/driver:/usr/local/Ascend/driver/lib64/common:$cann/lib64:$cann/lib64/plugin/opskernel:$cann/lib64/plugin/nnengine:$cann/opp/built-in/op_impl/ai_core/tbe/op_tiling/lib/linux/aarch64:$pyenv/lib"
export ASCEND_HOME_PATH="$cann" ASCEND_TOOLKIT_HOME="$cann" ASCEND_OPP_PATH="$cann/opp" ASCEND_AICPU_PATH="$cann" TOOLCHAIN_HOME="$cann/toolkit"
export CMAKE_PREFIX_PATH="$cann/lib64/cmake:$cann/toolkit/tools/tikicpulib/lib/cmake"
# PYTHONPATH does not execute the image's .pth startup hook. Register the
# bundled FLA vendor before torch_npu initializes CANN's operator registry.
export ASCEND_CUSTOM_OPP_PATH="$img/usr/local/python3.12.13/lib/python3.12/site-packages/fla_npu/opp/vendors/fla_npu_transformer"
export ATB_HOME_PATH="$img/usr/local/Ascend/nnal/atb/latest/atb/cxx_abi_1"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$ATB_HOME_PATH/lib"
export ASCEND_GLOBAL_LOG_LEVEL=3
export ASCEND_PROCESS_LOG_PATH="$instance/ascend-logs"
export ASCEND_WORK_PATH="$instance/ascend-work"
export TRITON_CACHE_DIR="$instance/triton-cache"
export VLLM_CACHE_ROOT="$instance/vllm-cache"
export HF_HOME="$instance/hf-cache"
export XDG_CACHE_HOME="$instance/cache"
export PYTHONPYCACHEPREFIX="$instance/pycache"
mkdir -p "$ASCEND_PROCESS_LOG_PATH" "$ASCEND_WORK_PATH" "$TRITON_CACHE_DIR" "$VLLM_CACHE_ROOT"
export OMP_NUM_THREADS=4 DP_SIZE="$dp"
export VLLM_API_KEY
VLLM_API_KEY=$(cat "$root/Eval/secrets/vllm_api_key")
[[ -n "$VLLM_API_KEY" ]]
python "$root/Eval/serving/devices.py" before "$chips"
export ASCEND_RT_VISIBLE_DEVICES="$chips"
python "$root/Eval/serving/devices.py" after "$chips"
python - <<'PY'
import importlib.metadata as metadata
import os, torch, torch_npu
ranks = int(os.environ['DP_SIZE'])
print("runtime", metadata.version("vllm"), metadata.version("vllm-ascend"))
assert metadata.version("vllm").split("+")[0] == "0.30.0"
assert metadata.version("vllm-ascend").startswith("0.30.")
print("device_count", torch.npu.device_count(), flush=True)
assert torch.npu.device_count() == ranks
for rank in range(ranks):
    x = torch.ones((16, 16), device=f"npu:{rank}", dtype=torch.bfloat16)
    assert (x @ x)[0, 0].item() == 16
    print(f"BF16 device {rank} passed", flush=True)
PY
exec python -m vllm.entrypoints.cli.main serve "$checkpoint" \
 --host 127.0.0.1 --port "$port" --served-model-name "$model" \
 --dtype bfloat16 --tensor-parallel-size 1 --data-parallel-size "$dp" \
 --data-parallel-address 127.0.0.1 --data-parallel-rpc-port "$((port + 100))" \
 --max-model-len "$context" --max-num-seqs "48" --max-num-batched-tokens "8192" \
 --gpu-memory-utilization 0.85 --enable-auto-tool-choice --tool-call-parser qwen3_coder \
 --reasoning-parser qwen3 --generation-config vllm --trust-remote-code --enable-prefix-caching --enable-chunked-prefill
