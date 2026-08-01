# slime environment setup on hpc3 / ACD-Manage-3

Date: 2026-08-01
Target: RL training of Qwen3.5-9B (dense-hybrid, GDN linear-attention) with [slime](https://github.com/THUDM/slime)
Conda env: `slime` at `/data/user/mxubh/anaconda3/envs/slime` (Python 3.12.9)

---

## 1. Cluster findings

### Topology
- `hpc3` (jump host, `ACD-Login-3`) → `ACD-Manage-3`: the only node with outbound internet access. No GPU, no Docker.
- `ACD1-*`: compute nodes, 8× **NVIDIA H100 80GB HBM3** (SM90) each, 96 CPUs, 2TB RAM. **No internet access.** Reached only via SLURM (`srun`/`sbatch`), and jobs must request `--gres=gpu:N` — the cluster does not allow pure-CPU jobs (`每 GPU 对应 CPU 不能超过 12 核`, i.e. max 12 CPUs per requested GPU).
- Shared filesystem: `/data/user/mxubh/` (home dir) is mounted identically on both `ACD-Manage-3` and all `ACD1-*` nodes. `/tmp` is **not** shared — anything written to `/tmp` on the login node is invisible to compute-node jobs.

### The critical constraint: 8GB per-user memory cap on ACD-Manage-3
`ACD-Manage-3` enforces a **hard 8GB memory cgroup** per user (`/sys/fs/cgroup/memory/users/mxubh`, `memory.limit_in_bytes = 8589934592`). This is *not* documented anywhere obvious and is easy to miss — `free -h` on the node reports 1TB total system memory, but any process tree for the user is capped at 8GB regardless.

Real-world impact: a single `nvcc`/`cicc` invocation compiling one flash-attn kernel (e.g. `hdim256_bf16_causal`) can use 5–7GB by itself. Even with `MAX_JOBS=1` (fully serial compilation), individual compilation units OOM-killed (`dmesg`: `Memory cgroup out of memory: Killed process ... (cicc)`).

**Fix used:** all heavy native builds (flash-attn, FA3, apex, transformer_engine_torch, Megatron-LM's C++ ext) run via `sbatch`/`srun` on an `ACD1-*` GPU compute node instead — no memory cap there, 2TB available. Everything else (pure-Python installs, pip metadata resolution) runs directly on `ACD-Manage-3`.

Since compute nodes have zero internet, all sources/wheels/sdists needed for a compute-node build must be **pre-fetched on `ACD-Manage-3` first**:
- git repos cloned to `/data/user/mxubh/slime_build/<name>` (sglang, flash-attention, apex, Megatron-LM, torch_memory_saver, Megatron-Bridge, mbridge, slime)
- pip sdists/wheels pre-downloaded via `pip download --no-deps -d /data/user/mxubh/wheels_cache <pkg>`
- built wheels saved to `/data/user/mxubh/built_wheels/` for reuse (currently just `flash_attn-2.8.3-cp312-cp312-linux_x86_64.whl`)

### Toolchain
- No `cuda/12.9` environment module exists (available: 11.3–13.3 except 12.9/12.7). Used `module load cuda/12.8` + `module load gcc/11.5` for all native builds — this combo is already validated on this cluster (see the user's pre-existing `/data/user/mxubh/build_fa.sh`, `build_cc1d.sh` for the `swift` conda env). Compiling extensions against a CUDA 12.8 toolkit while torch itself is a `+cu129` wheel is fine in practice — only the native-extension build step needs `nvcc`; the actual CUDA runtime at import/run time comes from pip's `nvidia-*-cu12` packages bundled with torch.
- `rust`: needed to build SGLang's own Rust extension (`sglang-grpc`, via `setuptools-rust`). The user's `~/.cargo/bin` had a broken/empty `rustup` shim that silently shadowed the working toolchain (PATH ordering issue) — worked around by prepending the conda env's own `bin/` to `PATH`. Installed **rust 1.97.1** via `conda install -c conda-forge rust=1.97` (the *default* conda-forge rust resolved to an ancient 1.55.0, too old for modern crates like `tokio`/`prost` — had to pin explicitly).
- `protoc`: needed by SGLang's Rust build (`prost-build`) but not installed anywhere. Reused the copy **torch ships internally** at `<env>/lib/python3.12/site-packages/torch/bin/protoc` (libprotoc 3.13.0) via `export PROTOC=...` rather than installing another package.
- Network to `download-r2.pytorch.org` (PyTorch's CDN, distinct from `download.pytorch.org`) is intermittently flaky from `ACD-Manage-3` — several installs needed `--retries 5 --timeout 60` and one manual retry.

---

## 2. Package-by-package install log

### 2.1 Conda env
```bash
conda create -n slime python=3.12 pip -y
```
→ Python **3.12.9**

### 2.2 Torch / SGLang core (cu129)

**Final pinned versions** (see §3 "Version-conflict resolution" for why):
- `torch==2.11.0+cu129`
- `torchvision==0.26.0+cu129` (**not** 0.28.0 — see below)
- `torchaudio==2.11.0+cu129`

Install path:
```bash
pip install torch==2.11.0+cu129 torchvision==0.26.0+cu129 torchaudio==2.11.0+cu129 \
  --index-url https://download.pytorch.org/whl/cu129
```

**SGLang v0.5.15.post1** — built from source (not the plain PyPI wheel), because slime's four required patches (`sglang.patch`, `sglang-top_p.patch`, `sglang-release_hicache.patch`, `sglang-pull_weights.patch`, fetched fresh from `THUDM/slime/main/docker/patch/latest/`) only apply to a git checkout:
```bash
git clone https://github.com/sgl-project/sglang.git
cd sglang && git checkout v0.5.15.post1
# apply the 4 slime patches via `git apply --3way` (all applied cleanly, no conflicts)
pip install -e "python[all]" --extra-index-url https://download.pytorch.org/whl/cu129
```
This pulls in SGLang's own pinned deps, which by default resolve to **cu13** variants (`cuda-toolkit==12.9.1[cu13 flavor]`, `nvidia-*-cu13`, `sglang-kernel` without `+cu129` tag, `sgl-deep-gemm` without `+cu129` tag) — SGLang's `pyproject.toml` defaults to CUDA 13 as of this version. Fixed up afterward (same trick slime's own `build_conda.sh` documents for a prior version bump):
```bash
pip install --force-reinstall --no-deps torch==2.11.0+cu129 torchvision==0.26.0+cu129 torchaudio==2.11.0+cu129 \
  --index-url https://download.pytorch.org/whl/cu129
pip install --force-reinstall --no-deps sglang-kernel==0.4.4 sgl-deep-gemm==0.1.4.post1 \
  --index-url https://docs.sglang.ai/whl/cu129/          # confirmed to exist for these exact pinned versions
# swap nvidia-*-cu13 runtime libs -> nvidia-*-cu12 (cublas, cudnn, cufft, cufile, curand, cusolver,
#   cusparse, cusparselt, nccl, nvjitlink, nvshmem, nvtx) via uninstall + reinstall from cu129 index
pip install cuda-python==12.9
pip install https://github.com/zhuzilin/sgl-router/releases/download/v0.3.2-9daabcd/sglang_router-0.3.2-cp38-abi3-manylinux_2_28_x86_64.whl --force-reinstall
```
**Result:** `sglang_router.__version__` = `0.3.2+slime` (confirms slime's fork).

**IMPORTANT gotcha — `flash-attn-4`:** SGLang's `pyproject.toml` lists `flash-attn-4==4.0.0b15` as a hard dependency. This package shares the Python namespace `flash_attn.cute.*` with our own flash-attn 2.8.3 build and **overwrites those files on install**, corrupting flash-attn 2.8.3's `cute/flash_fwd.py` and `cute/flash_bwd.py` (they end up importing `cutlass.utils.ampere_helpers`, which the `nvidia-cutlass-dsl` PyPI wheel doesn't ship). slime's own Dockerfile explicitly does `pip uninstall -y flash-attn-4 flash_attn_4 || true` for exactly this reason — do the same, then **reinstall flash-attn 2.8.3 with `--force-reinstall`** to restore the clobbered files.

### 2.3 flash-attn / FA3 (built on ACD1 compute node via `sbatch`, `MAX_JOBS=6`, `TORCH_CUDA_ARCH_LIST=9.0`)
```bash
pip install flash-attn==2.8.3 --no-build-isolation --no-deps
# FA3 (Hopper) — TE 2.16's validated attention CP stack needs FA2 + FA3
git clone https://github.com/Dao-AILab/flash-attention.git
cd flash-attention && git checkout 002cce0a1068f8c07dfccb5a1d232b9a3276947c && git submodule update --init
cd hopper && FLASH_ATTENTION_FORCE_BUILD=TRUE pip install . --no-build-isolation --no-deps
```
→ `flash_attn==2.8.3`, `flash_attn_3==3.0.0`

### 2.4 Qwen3.5-required accelerators
Inspected `slime_plugins/models/qwen3_5.py` directly to determine what's actually load-bearing for this model (dense, hybrid full-attention + GatedDeltaNet linear-attention layers):
- **`use_transformer_engine=True` is hardcoded** in `get_qwen3_5_spec()` → TE is required, not optional.
- `Qwen3_5GatedDeltaNet` imports `fla.modules.{FusedRMSNormGated, ShortConvolution}` unconditionally → **flash-linear-attention (fla) is required**.
- GDN backend defaults to `"fla"`; `FlashQLA` is only used if `--qwen-gdn-backend flashqla` is explicitly passed → **skipped as optional** (not installed).
- `tilelang` is used for MoE grouped-GEMM only; Qwen3.5-9B is dense → **skipped as optional** (not installed).

```bash
pip install git+https://github.com/ISEEKYAN/mbridge.git@89eb10887887bc74853f89a4de258c0702932a1c --no-deps
pip install flash-linear-attention==0.4.2
pip install --no-build-isolation "transformer_engine[pytorch]==2.16.1"
```
`transformer_engine[pytorch]` resolves to 3 separate PyPI packages: `transformer_engine` (thin metapackage), `transformer_engine_cu12` (prebuilt wheel), `transformer_engine_torch` (**sdist only, no prebuilt wheel for any platform** — always compiles from source; built on the GPU node).

→ `transformer_engine==2.16.1`, `flash-linear-attention (fla)==0.4.2`, `mbridge==0.15.1`

### 2.5 apex (built on ACD1 compute node)
```bash
git clone https://github.com/NVIDIA/apex.git
cd apex && git checkout 10417aceddd7d5d05d7cbf7b0fc2daad1105f8b4
```
apex's `setup.py` hard-fails if `nvcc`'s CUDA version doesn't *exactly* match `torch.version.cuda` (12.8 toolkit vs torch's 12.9) — patched `check_cuda_torch_binary_vs_bare_metal()` to skip this check (apex's own PR discussion confirms minor-version mismatches are safe: https://github.com/NVIDIA/apex/pull/323#discussion_r287021798).
```bash
NVCC_APPEND_FLAGS="--threads 2" pip install --no-build-isolation --no-deps \
  --config-settings "--build-option=--cpp_ext --cuda_ext --parallel 4" ./apex
```
→ `apex==0.1`

### 2.6 Megatron-LM (built on ACD1 compute node)
```bash
git clone https://github.com/NVIDIA/Megatron-LM.git --recursive
cd Megatron-LM && git checkout 1dcf0dafa884ad52ffb243625717a3471643e087
pip install "setuptools<80.0.0" pybind11 "packaging>=24.2"
pip install -e . --no-build-isolation --no-deps
```
Then applied slime's `megatron.patch` (fetched fresh from `THUDM/slime/main/docker/patch/latest/megatron.patch`) via `git apply --3way` — 21 files patched cleanly, no conflicts.

→ `megatron-core==0.16.0rc0`

### 2.7 Remaining pieces (torch_memory_saver, Megatron-Bridge, nvidia-modelopt)
```bash
pip install git+https://github.com/fzyzcjy/torch_memory_saver.git@a193d9dd1b877d33c64a41cfb3db9f867df2d926 \
  --no-cache-dir --force-reinstall --no-deps        # TMS_CUDA_MAJOR=12
pip install git+https://github.com/radixark/Megatron-Bridge.git@bridge --no-deps --no-build-isolation
pip install "nvidia-modelopt[torch]>=0.37.0" --no-build-isolation
```

### 2.8 slime itself
```bash
git clone https://github.com/THUDM/slime.git   # HEAD at aaf5c209 "[docker] upgrade sglang to v0.5.15.post1"
cd slime
pip install -r requirements.txt      # wandb, ray, accelerate, transformers, etc.
pip install -e . --no-deps
cd slime/backends/megatron_utils/kernels/int4_qat && pip install . --no-build-isolation --no-deps
pip install "numpy==1.26.4" "scipy==1.17.1"    # Megatron requires numpy<2
```

### 2.9 Misc pure-Python fixups discovered during verification
```bash
pip install onnxscript onnx           # needed transitively by megatron.core / mbridge
pip install --force-reinstall --no-cache-dir --no-deps nvidia-cutlass-dsl-libs-base==4.5.2
  # ^ this had been left partially-extracted (only a LICENSE file, no actual code) by an earlier
  #   force-reinstall elsewhere in the dependency chain — clean reinstall fixed it
```

---

## 3. Version-conflict resolution (the hard part)

Two packages have **mutually incompatible** torch ABI requirements on the `cu129` channel, and both matter:

| Package | Requires | Why |
|---|---|---|
| `sgl_kernel` / `sgl-deep-gemm` (SGLang's own compiled CUDA kernels — core to actually running inference/rollouts) | **torch == 2.11.0 exactly** (`sgl-kernel` README states this explicitly) | Prebuilt wheels compiled against torch 2.11.0's C++ ABI |
| `torchvision==0.28.0+cu129` (the version that pairs with torch 2.11 per PyTorch's official compatibility table) | A **newer** torch C++ ABI (`c10::headeronly::Tag` — a symbol that doesn't exist in torch 2.11.0, only appears starting torch 2.13.0) | Confirmed via `nm -D libtorch_cpu.so` — this looks like a genuine upstream PyTorch/torchvision packaging inconsistency on the cu129 release channel |

Since `sgl_kernel` has no source available to rebuild (closed-source-ish prebuilt kernel wheels, no sdist on PyPI) and is essential for actually running SGLang for rollouts, **torch 2.11.0 wins**. The fix for torchvision was to use an **older** torchvision release (**0.26.0+cu129**, nominally paired with torch 2.9) instead of the "correct" 0.28.0 — its ABI expectations predate the `headeronly` refactor and happen to match torch 2.11.0 fine. Verified via a direct `nm`/`c++filt` symbol-table check before committing to this fix.

**Consequence:** every native extension that was first built against a since-abandoned torch 2.13.0 test (flash-attn, FA3, `transformer_engine_torch`, apex, Megatron-LM's C++ ext, torch_memory_saver, int4_qat) had to be **rebuilt from scratch against torch 2.11.0** once the final pin was decided. All rebuilds succeeded; see §2 for final versions.

---

## 4. Final verified stack (import-level, on an ACD1 H100 node)

| Package | Version |
|---|---|
| Python | 3.12.9 |
| torch | 2.11.0+cu129 |
| torchvision | 0.26.0+cu129 |
| torchaudio | 2.11.0+cu129 |
| sglang | 0.5.15.post1 (source, slime's 4 patches applied) |
| sgl_kernel | 0.4.4+cu129 |
| sgl-deep-gemm (import name `deep_gemm`) | 0.1.4.post1+cu129 |
| sglang_router | 0.3.2+slime |
| flash-attn | 2.8.3 |
| flash-attn-3 (Hopper) | 3.0.0 |
| transformer_engine (+ torch backend) | 2.16.1 |
| flash-linear-attention (fla) | 0.4.2 |
| mbridge | 0.15.1 |
| apex | 0.1 |
| megatron-core | 0.16.0rc0 (slime's patch applied) |
| torch_memory_saver | 0.0.9.post1 |
| nvidia-modelopt | 0.45.0 |
| numpy / scipy | 1.26.4 / 1.17.1 |
| slime | installed editable from `/data/user/mxubh/slime_build/slime` |

**Verified working:**
- `import <every package above>` — all clean.
- `from sglang.srt.entrypoints.http_server import app` — the actual SGLang server module — imports cleanly.
- `from megatron.core.transformer.transformer_config import TransformerConfig` (exercises Megatron+TE+apex integration) — clean.
- `torch.cuda.is_available()` → `True`, `torch.cuda.get_device_name(0)` → `NVIDIA H100 80GB HBM3`.

**Explicitly not installed** (documented, optional for a dense Qwen3.5-9B, add later if needed):
- `FlashQLA` — only needed for `--qwen-gdn-backend flashqla` (default is `fla`, already installed).
- `tilelang` — MoE grouped-GEMM only; Qwen3.5-9B is dense.

**Not run/tested** (per instructions): no actual training or multi-GPU job was launched. Everything above is import-level verification only.

---

## 5. Reusable artifacts left on the cluster

- `/data/user/mxubh/slime_build/` — git clones of sglang, flash-attention, apex, Megatron-LM, torch_memory_saver, Megatron-Bridge, mbridge, slime (all at the exact pinned commits above).
- `/data/user/mxubh/wheels_cache/` — pre-downloaded sdists/wheels for offline (no-internet) installs on compute nodes.
- `/data/user/mxubh/built_wheels/flash_attn-2.8.3-cp312-cp312-linux_x86_64.whl` — saved build artifact, reinstall directly with `pip install --force-reinstall --no-deps <path>` instead of recompiling.
- Build/verification scripts and logs: `/data/user/mxubh/slime_step*.sh`, `slime_compute_heavy*.sh`, `slime_rebuild_2110.sh`, `slime_verify.sh`, and their corresponding `*.log` files.
