# EnvFactoryv2 on HPC3

Use a fresh Bash shell for each runtime. Never install eval, vLLM, or Slime packages into the Swift prefix: a torch upgrade can leave a binary extension installed but unloadable.

| Runtime | Interpreter / location | Isolation boundary |
| --- | --- | --- |
| SFT: ms-swift + Qwen3.5 | Python 3.12, `miniconda3/envs/swift-qwen35` | torch 2.9.1+cu128 and its flash-attn wheel must agree on CUDA, torch and C++ ABI. |
| RL: Slime + Megatron-LM + SGLang | Packed Python 3.12, `envs/slime_v2/conda` | Restore together with its own sources and compiled dependencies. Do not independently upgrade torch or SGLang. |
| Eval: AutomationBench | Python 3.13, `Projects/AutomationBench/.venv` | RL calls this interpreter as a subprocess. Do not activate its venv inside RL. |

### Storage and scheduling

```text
/data/user/wangzilin/
  Projects/EnvFactoryv2/          project; slime/ is a pinned submodule
  Projects/AutomationBench/      sibling Git checkout; .venv/ for eval
  miniconda3/envs/swift-qwen35/   SFT prefix and env_manifest.freeze.txt
  envs/slime_v2/                 conda/, Megatron-LM/, sglang/, activate.sh, env_manifest.freeze.txt
  env_wheels/                    uploaded source archives and ABI-specific wheels
  Models/Qwen3.5/                existing model weights
/data/user/wangzilin/Models/Qwen3.5/Qwen3.5-{2B,4B,9B,27B,35B-A3B}
/data/share/mx2cx/{slime.tar.gz,slime-build-src.tgz}
```

Login: `ssh wangzilin@hpc3` (`ACD-Login-3`, Rocky Linux 8.10, glibc 2.28). Use `--partition=zhijiangguo_rent` for builds and GPU work: node `ACD1-27` has 8x NVIDIA H100 80GB HBM3, 96 CPUs and 2 TB RAM. The `zhijiangguo_rent` group cannot use `debug` (Slurm: `User's group not permitted to use this partition`). Use the public `acd_u` partition only if permitted. Available modules include CUDA 12.8, GCC 11.5/13.3, NCCL 2.25, Apptainer 1.4.5, Singularity 4.4.1 and uv 0.11.6. Weight availability does not imply launcher support: SFT presets cover 2B/4B/9B.

### Stage offline inputs

The login node cannot fetch GitHub/PyPI directly. On a **connected machine**, package a clean ms-swift commit and record its SHA alongside the archive. To reproduce the verified install, use the commit in the receipts below. The setup probes the [upstream serializer](https://github.com/modelscope/ms-swift/blob/main/swift/agent_template/qwen3_coder.py) in the installed copy rather than trusting its version string.

```bash
git clone https://github.com/modelscope/ms-swift.git
git -C ms-swift checkout --detach 891c0a6b9faec28395e88b010984e68884cfccc2
sha=$(git -C ms-swift rev-parse HEAD)
git -C ms-swift archive --format=tar.gz --prefix="ms-swift-$sha/" "$sha" > "ms-swift-$sha.tar.gz"
printf '%s\n' "$sha" > ms_swift_main.sha
shasum -a 256 "ms-swift-$sha.tar.gz"
rsync -av "ms-swift-$sha.tar.gz" ms_swift_main.sha wangzilin@hpc3:/data/user/wangzilin/env_wheels/
```

Also stage the project **with its initialized Slime submodule and Git metadata**. For eval, clone on the connected machine, then transfer the checkout including `.git` (not a macOS venv) to a new/empty destination:

```bash
git clone https://github.com/zapier/AutomationBench.git
git -C AutomationBench checkout --detach 4a8e1061254004d9dac807054eed33fad7d1ff14
rsync -a --exclude=.venv AutomationBench/ wangzilin@hpc3:/data/user/wangzilin/Projects/AutomationBench/
```

### SFT setup

Start a Slurm CPU job before running setup. The upstream GitHub flash-attn 2.8.3 cp312 torch2.9 wheel requires `GLIBC_2.32` and cannot import on HPC3's glibc 2.28. Build it once on a compute node, not the login node (risk of `cicc` OOM). This interactive example requests zero GPUs:

```bash
srun --partition=zhijiangguo_rent --nodes=1 --ntasks=1 --cpus-per-task=12 --mem=96G --time=02:00:00 --pty bash -l
```

Inside that allocation, use these shell-local mirror settings (repeat in the eval setup shell). Do not change global conda/pip configuration:

```bash
cd /data/user/wangzilin/Projects/EnvFactoryv2
source /data/user/wangzilin/miniconda3/etc/profile.d/conda.sh
nexus=http://harbor.internal.com:8081/repository
channels=(--override-channels -c "$nexus/conda-hkust/main" -c "$nexus/conda-cloud")
export PIP_INDEX_URL="$nexus/pypi-hkust/simple" PIP_TRUSTED_HOST=harbor.internal.com
export PIP_CONFIG_FILE=/dev/null
unset PIP_EXTRA_INDEX_URL
prefix=/data/user/wangzilin/miniconda3/envs/swift-qwen35
test -x "$prefix/bin/python" || conda create -y -p "$prefix" "${channels[@]}" python=3.12 pip
conda activate "$prefix"
bash scripts/sft/setup_swift_hpc3.sh
```

Setup installs the exact cp312 manylinux_2_28 x86_64 torch/torchvision cu128 wheels from `WHEEL_DIR` first. Missing files are downloaded directly from `TORCH_RAW_BASE_URL` (default `http://harbor.internal.com:8081/repository/pytorch-r2-cu128-raw`, filenames with `%2Bcu128`). Do not use the `pytorch-cu128-raw` HTML index: its links redirect to external `download-r2.pytorch.org`, which times out on HPC3. Later pip steps keep the pair pinned with local `--find-links`.

`pypi-hkust` returned 404 for `uvicorn==0.56.0` and `httpx2==2.18.1`. Setup preinstalls `uvicorn<0.56` and `httpx2<2.18.1`, trying `proxy-aliyun`, `proxy-tsing`, then `pypi-hkust` for each. Aliyun worked; Tsing transiently reported `Remote Auto Blocked`. Keep `pypi-hkust` as the Swift install index for `modelscope-hub>=0.7.3`. The pip timeout defaults to 60 seconds.

Setup tries `FLASH_ATTN_WHL` or the first matching wheel in `/data/user/wangzilin/env_wheels/built_el8/`. If missing or unloadable, it builds flash-attn 2.8.3 from source, verifies the CUDA extension imports, and caches the wheel there. Build defaults: `FLASH_ATTN_CUDA_ARCHS='80;90'`, `MAX_JOBS=8`, `NVCC_THREADS=1` (~48 min in the verified job). Set `FLASH_ATTN_CUDA_ARCHS=90` before the first build for H100-only use. If causal-conv1d cannot load, setup builds its pinned sdist locally. For causal-conv1d 1.6.2.post1, `MAX_JOBS` (default 4) limits parallel build jobs; its setup.py hardcodes nvcc `--threads 4` and its own `-gencode` architecture flags.

Setup checks the torch and torchvision wheels against the SHA256 receipts below before pip runs. For a separately staged Swift tarball, set `MS_SWIFT_SHA256` to its trusted digest to enable the same check.

For replay, set `MS_SWIFT_SRC` explicitly and keep `ms_swift_main.sha` paired with that archive; otherwise the newest matching tarball **by modification time** wins. The manifest includes the project revision, staged Swift SHA when present, and hashes of the Swift archive, torch pair and installed flash-attn wheel. Retain the working prefix or resolved distributions too: unpinned Nexus dependencies can change.

### Eval setup

In a fresh shell, repeat the `cd`, conda initialization, `channels` and pip mirror settings above. Use an existing Python 3.13 or provision a separate bootstrap interpreter from Nexus:

```bash
eval_base=/data/user/wangzilin/miniconda3/envs/automationbench-py313
test -x "$eval_base/bin/python" || conda create -y -p "$eval_base" "${channels[@]}" python=3.13 pip
export AUTOMATIONBENCH_ROOT=/data/user/wangzilin/Projects/AutomationBench
export TOOLAGENT_EVAL_PYTHON="$AUTOMATIONBENCH_ROOT/.venv/bin/python"
test -d "$AUTOMATIONBENCH_ROOT/.git" && EVAL_PYTHON_BIN="$eval_base/bin/python" bash scripts/eval/setup_automationbench.sh
"$TOOLAGENT_EVAL_PYTHON" -I -c 'import automationbench.runner, datasets; print("eval imports OK")'
```

The installer checks the exact commit and clean worktree, applies the project's constraints, and freezes the venv. If a dependency is absent from Nexus, stage a compatible distribution and set `PIP_FIND_LINKS` to the wheel directory.

### RL setup and conversion

Start from a fresh Bash shell, outside both SFT and eval. These exports are also the inputs for the RL batch template below:

```bash
export PROJECT_DIR=/data/user/wangzilin/Projects/EnvFactoryv2
cd "$PROJECT_DIR"
export SLIME_ENV_ROOT=/data/user/wangzilin/envs/slime_v2
export SLIME_ACTIVATE_SCRIPT="$SLIME_ENV_ROOT/activate.sh"
export MODEL_SIZE=4B MODEL_PATH=/data/user/wangzilin/Models/Qwen3.5/Qwen3.5-4B
export REF_LOAD=/data/user/wangzilin/Models/converted/Qwen3.5-4B_torch_dist
export TRAIN_FILE="$PROJECT_DIR/data/slime_rl/train.jsonl"
export AUTOMATIONBENCH_ROOT=/data/user/wangzilin/Projects/AutomationBench
export TOOLAGENT_EVAL_PYTHON="$AUTOMATIONBENCH_ROOT/.venv/bin/python"
bash scripts/slime/setup_slime_hpc3.sh
```

Setup checks Slime at `269f46ad083118c0e1fb75398fb6c7d844febdef`, restores archives once, and smoke-imports on reruns. Never move the relocated conda prefix. Changed archives or an unmanaged/partially extracted directory require a **fresh root**, not an in-place overwrite. For interactive use, `source "$SLIME_ACTIVATE_SCRIPT"`; conversion and GRPO source it themselves.

Prepare the real RL dataset and its referenced task assets first (see `scripts/process_data.sh`). In a GPU allocation with the exports above, convert once into a **new, writable** destination outside the base weights; reuse only a known-complete conversion for the identical model:

```bash
(
set -e
mkdir -p "$(dirname "$REF_LOAD")"
test ! -e "$REF_LOAD" && test ! -L "$REF_LOAD" || { echo "Destination already exists: $REF_LOAD" >&2; exit 1; }
REF_LOAD_TMP=$(mktemp -d "${REF_LOAD}.tmp.XXXXXX")
trap 'rm -rf -- "$REF_LOAD_TMP"' EXIT
REF_LOAD="$REF_LOAD_TMP" bash scripts/slime/convert_ckpt.sh
test ! -e "$REF_LOAD"
mv -Tn -- "$REF_LOAD_TMP" "$REF_LOAD"
test ! -e "$REF_LOAD_TMP"  # mv -n can skip a concurrent destination without error.
TOOLAGENT_PREFLIGHT_ONLY=1 bash scripts/slime/run_grpo.sh
)
```

### Slurm launches

Submit from the project root. Both templates request GPUs on `zhijiangguo_rent` and stop after preflight by default. The gates do not train or prove a backward pass. For an approved training run, set an appropriate wall time and export `RUN_TRAINING=1` before submission. Slurm writes stdout/stderr to `slurm-<jobid>.out` by default.

**SFT** (set `TRAIN_FILES` to an existing JSONL; positional paths are supported for multiple files):

```bash
export TRAIN_FILES="$PWD/data/sft/toolagent.jsonl"
sbatch <<'JOB'
#!/usr/bin/env bash
#SBATCH --partition=zhijiangguo_rent
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:8
#SBATCH --time=00:30:00
set -eo pipefail
cd /data/user/wangzilin/Projects/EnvFactoryv2
source /data/user/wangzilin/miniconda3/etc/profile.d/conda.sh
conda activate /data/user/wangzilin/miniconda3/envs/swift-qwen35
export MODEL_SIZE=4
nvidia-smi -L
DRY_RUN=1 bash scripts/sft/run_swift_hpc3.sh
if [[ ${RUN_TRAINING:-0} == 1 ]]; then DRY_RUN=0 bash scripts/sft/run_swift_hpc3.sh; fi
JOB
```

**RL** (submit from the shell with the RL exports above, after conversion and eval setup):

```bash
sbatch <<'JOB'
#!/usr/bin/env bash
#SBATCH --partition=zhijiangguo_rent
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --gres=gpu:8
#SBATCH --time=00:30:00
set -euo pipefail
cd "${PROJECT_DIR:?Set the RL exports before submission}"
: "${SLIME_ACTIVATE_SCRIPT:?}" "${MODEL_PATH:?}" "${REF_LOAD:?}" "${TRAIN_FILE:?}"
nvidia-smi -L
TOOLAGENT_PREFLIGHT_ONLY=1 bash scripts/slime/run_grpo.sh
if [[ ${RUN_TRAINING:-0} == 1 ]]; then TOOLAGENT_PREFLIGHT_ONLY=0 bash scripts/slime/run_grpo.sh; fi
JOB
```

### Verified Receipts (HPC3)

**2026-12-09/10: SFT, RL, and AutomationBench eval environments are installed and verified on HPC3 (`ACD1-27`).** Both SFT (`swift-qwen35`) and RL (`slime_v2`) passed 1-GPU H100 CUDA forward+backward smoke tests; `Qwen3.5-4B` 4x H100 SFT (`1061315`) is verified running; AutomationBench Python 3.13 `.venv` (`1061606`) passed imports and 600-task `--prepare-only` manifest validation. Megatron checkpoint conversion and RL multi-GPU rollout remain pending.

| Evidence | Receipt |
| --- | --- |
| Hosts / OS | ACD-Login-3 + ACD1-27; Rocky Linux 8.10 (glibc 2.28). ACD1-27: `zhijiangguo_rent`, 8x NVIDIA H100 80GB HBM3 (`81559 MiB`, compute capability `9.0`, driver `610.43.02`), 96 CPUs, 2 TB RAM. |
| Toolchain / build | cuda/12.8 (nvcc V12.8.61); gcc/11.5 (11.5.0, SFT); gcc/13.3 (13.3.0, RL). Slurm CPU job `1057059` on ACD1-27: 12 CPUs, 96G RAM, 0 GPU; ~48 min for flash-attn 2.8.3 targeting sm_80 + sm_90. |
| Project / Swift | EnvFactoryv2 `b4b91b842615a2c4004e3b4412dba2b8fb018fa4` (base env staged at `b2a09b91163285f4279c54bb952f3d006966d383`); ms-swift `891c0a6b9faec28395e88b010984e68884cfccc2` (4.7.0.dev0). |
| RL / Eval revisions | slime submodule `269f46ad083118c0e1fb75398fb6c7d844febdef`; packed Megatron-LM `1dcf0dafa884ad52ffb243625717a3471643e087`; packed sglang `0b3bb0cbe31873994c9f989fddfe2f87ca839fdd`; AutomationBench `4a8e1061254004d9dac807054eed33fad7d1ff14` (clean worktree at `/data/user/wangzilin/Projects/AutomationBench`). |
| SFT manifest | swift-qwen35, Python 3.12.9, C++11 ABI=True; `/data/user/wangzilin/miniconda3/envs/swift-qwen35/env_manifest.freeze.txt` (192 lines). |
| SFT packages | torch 2.9.1+cu128, torchvision 0.24.1+cu128, triton 3.5.1, transformers 5.24.1, ms-swift 4.7.0.dev0, deepspeed 0.18.9, flash-attn 2.8.3 (EL8 built), causal-conv1d 1.6.2.post1 (EL8 built), flash-linear-attention 0.6.1, tilelang 0.1.16, liger-kernel 0.8.6, qwen-vl-utils 0.0.14, decord 0.6.0. |
| SFT checks passed | CPU/imports + qwen3_5 null probe + position-exact zero-leak `loss=False` encoding verification on `ms-swift 4.7`; 1-GPU H100 kernel smoke (`1060149`); 4x H100 `Qwen3.5-4B` full SFT (`1061315`, `COMPLETED 0:0`, `2h07m`, `zero2, sp=2`, ~60.9 GiB/GPU) and `Qwen3.5-9B` full SFT (`1061316`, `COMPLETED 0:0`, `2h40m`, `zero3, sp=4`, ~61.0 GiB/GPU). |
| Known HPC3 quirks (fixed in scripts) | (1) **`ms-swift 4.7` + `DeepSpeed ZeRO-3` double-prefix save bug on `Qwen3.5-9B`**: saves all 426 language-model tensors as `model.language_model.model.language_model.*` instead of `model.language_model.*`. Fixed automatically post-training in `scripts/sft/run_swift_hpc3.sh` via `scripts/sft/fix_qwen35_zero3_ckpt.py` (stdlib-only header rewrite, zero-copy raw tensor bytes, `--base-model` key-set verification). (2) **High-concurrency eval `ulimit -u 2048` thread exhaustion**: compute nodes default to soft `ulimit -u 2048` (`hard=100000`), and uncapped OpenBLAS/OMP pools spawn ~50 threads per Python eval worker. Fixed in `scripts/eval/run_automationbench_hpc3.sh` (`ulimit -u 65536` + `OMP/OPENBLAS/MKL/NUMEXPR/RAYON/TOKIO_*_THREADS=1`). |
| Eval manifest & checks | `/data/user/wangzilin/Projects/AutomationBench/.venv` (Python 3.13, `automation-bench==1.0.6`, `verifiers==0.2.1`, installed in Slurm `1061606`, `COMPLETED 0:0`, `4m02s`, using offline staged wheels `/data/user/wangzilin/env_wheels/ab_wheels_313`); `EVAL_AB_IMPORTS_OK 0.2.1`, `scripts/eval/run_automationbench_hpc3.sh` `DRY_RUN=1` and 600-task `--prepare-only` passed (`LIVE_PREPARE_ONLY_OK`). |
| RL manifest | slime_v2, Python 3.12.12; `/data/user/wangzilin/envs/slime_v2/env_manifest.freeze.txt` (319 lines). |
| RL packages | torch 2.11.0+cu129, torchvision 0.26.0+cu129, triton 3.7.1, ray 2.56.1, sglang 0.5.15.post1, megatron.core 0.16.0rc0, transformer_engine 2.16.1, transformers 5.12.1. |
| RL checks passed | `setup_slime_hpc3.sh`: SHA256 verification, unpack, relocation, `activate.sh`, stale editable cleanup, `hpc3-sglang.pth`, manifest, and Ray-worker `PYTHONPATH` resolution check. **1-GPU H100 smoke** (Slurm `1060201`, ACD1-27, `COMPLETED 0:0`, `3m20s`): bfloat16 CUDA forward+backward + `sglang`/`megatron.core`/`transformer_engine` under Ray-worker `PYTHONPATH` passed (`RL_GPU_SMOKE_OK`). |
| RL pending | Megatron `convert_ckpt.sh`, `TOOLAGENT_PREFLIGHT_ONLY=1 bash scripts/slime/run_grpo.sh`, and multi-GPU rollout/training smoke. |

| Verified artifact | SHA256 |
| --- | --- |
| `ms-swift-891c0a6b9fae.tar.gz` | `4bfe43bd2ab79cec3d898ba55e432fb95442e51c99aea2acf9821c7abf62481c` |
| `torch-2.9.1+cu128-cp312-cp312-manylinux_2_28_x86_64.whl` | `7cb4018f4ce68b61fd3ef87dc1c4ca520731c7b5b200e360ad47b612d7844063` |
| `torchvision-0.24.1+cu128-cp312-cp312-manylinux_2_28_x86_64.whl` | `cf84eae1d2d12a7d261a7496eca00dd927b71792011b1e84d4162c950eb3201d` |
| `built_el8/flash_attn-2.8.3-cp312-cp312-linux_x86_64.whl` | `a99a09eed4c9a4632e2cdd4a20d26e0103108a51b098de732cc9a2e005207466` |
| `/data/share/mx2cx/slime.tar.gz` | `7cf1de6c61dac0d1d964e3fa717ce97e07a0feb0023357fc21078139264ddbd8` |
| `/data/share/mx2cx/slime-build-src.tgz` | `4be755426ed9b27de33ccda47eb593d226d1c1208c241408c0d60f4b40468827` |
