# EnvFactoryv2 Portable SFT Training & AutomationBench Evaluation Runbook (8× H200 / H100)

This runbook is self-contained and designed for an autonomous coding agent on a fresh Linux GPU server (**8× H200 / 8× H100 / 4× H100**) with direct internet access to GitHub and HuggingFace.

> **Important**: Never run `swift sft` and `sglang` in the same Python environment. Keep **3 isolated environments**:
> 1. `swift-qwen35` (Python 3.12): MS-Swift SFT training + native Arrow dataset verification
> 2. `sglang-eval` (Python 3.12): SGLang inference server + AutomationBench harness driver
> 3. `AutomationBench/.venv` (Python 3.13): pinned Zapier AutomationBench (`4a8e1061254004d9dac807054eed33fad7d1ff14`)

---

## 0. Hardware & Prerequisite Check

```bash
nvidia-smi -L
nvcc --version || true
python3 --version
conda --version || uv --version
df -h .
```

Requirements:
- 8× H200 (141GB) or 4×/8× H100 (80GB), CUDA 12.x driver, ≥ 250 GB free disk space.
- `export PS1="${PS1:-}"` in any non-interactive `set -u` script before `conda activate`.

---

## 1. Clone Public Repository

```bash
git clone https://github.com/terr1blec/EnvFactoryv2-portable.git EnvFactoryv2
cd EnvFactoryv2
```

---

## 2. Install the 3 Isolated Environments

### 2.1 SFT Environment (`swift-qwen35`, Python 3.12)

```bash
conda create -n swift-qwen35 python=3.12 -y
source "$(conda info --base)/etc/profile.d/conda.sh"
export PS1="${PS1:-}"
conda activate swift-qwen35
bash scripts/sft/setup_swift.sh
```

> `setup_swift.sh` pins `torch==2.9.1+cu128`, `flash-attn==2.8.3`, `causal-conv1d==1.6.2.post1`, `flash-linear-attention`, `tilelang` (mandatory Hopper `sm_90` backward-pass correctness fix), `liger-kernel`, `deepspeed<0.19`, `qwen_vl_utils`, `decord`, and `ms-swift`.

### 2.2 Evaluation Server Environment (`sglang-eval`, Python 3.12)

```bash
conda create -n sglang-eval python=3.12 -y
conda activate sglang-eval
bash scripts/eval/setup_sglang_eval.sh
```

### 2.3 Pinned AutomationBench Environment (Python 3.13)

Ensure a Python 3.13 binary is available (e.g., `conda create -n py313 python=3.13 -y` or `uv python install 3.13`), then:

```bash
conda create -n py313 python=3.13 -y
EVAL_PYTHON_BIN="$(conda info --base)/envs/py313/bin/python" \
  AUTOMATIONBENCH_ROOT="$PWD/../AutomationBench" \
  bash scripts/eval/setup_automationbench.sh
```

---

## 3. Download Base Models & Public SFT Datasets from HuggingFace

```bash
conda activate swift-qwen35
pip install -q huggingface_hub hf_transfer
export HF_HUB_ENABLE_HF_TRANSFER=1

mkdir -p models downloads

# Base models
hf download Qwen/Qwen3.5-4B --local-dir models/Qwen3.5-4B
# Optional for 9B training:
# hf download Qwen/Qwen3.5-9B --local-dir models/Qwen3.5-9B

# Verified SFT datasets (public HF repo)
hf download terr1ble/envfactory-sft-v13-megamix --repo-type dataset --local-dir downloads/envfactory-sft-v13-megamix

# Verify SHA-256 checksums
(cd downloads/envfactory-sft-v13-megamix && sha256sum -c SHA256SUMS)
```

Contents of `terr1ble/envfactory-sft-v13-megamix`:
- `v13_opt1_inputs_bundle.tar.gz` (~115 MB): Pre-Swift verified **Option ① Mega-Mix** inputs (`9,742` candidate trajectories across `1,834` disjoint tasks: `5,700` EnvFactoryv2 B1–B10 + `4,042` Minrui `multi_teacher_20261205`, preserving original `required nullable` schemas + `strip-all-nullable` `0-null` + `14.26%` masked recovery trajectories, `0` prompt overlap, `0` dev60 overlap).
- `v10_leg_0null_baseline.tar.gz` (~90 MB): Proven **`v1.0-0null`** baseline (`4,175` rows / `811` tasks, scored **`17.33%` (`104/600`)** on AutomationBench `schema-v1`).

---

## 4. Finalize & Verify `v1.3-opt1-megamix` Locally (~60 seconds)

This step runs native MS-Swift `65,536`-token filtering, seeded shuffling (`seed=20261216`), exhaustive Arrow token-parity verification (`leak==0, null==0, over==0`), and atomic publication to `data/sft/v13_opt1_megamix_0null/train_swift.jsonl`:

```bash
conda activate swift-qwen35
tar -xzf downloads/envfactory-sft-v13-megamix/v13_opt1_inputs_bundle.tar.gz
# Optional: also extract the proven 17.33% baseline
tar -xzf downloads/envfactory-sft-v13-megamix/v10_leg_0null_baseline.tar.gz

MODEL_PATH="$PWD/models/Qwen3.5-4B" WORKERS=8 \
  bash scripts/sft/v13_opt1/finalize_portable.sh
```

Verify output prints `RELEASE OK` with `leak=0`, `null=0`, `req_nullable_omitted > 0`, and `data/sft/v13_opt1_megamix_0null/acceptance.json` exists.

---

## 5. Run SFT Training (8× H200)

Exact proven hyperparameters (`global_bs=32`, `SP=2`, `DP=4`, `grad_accum=8`, `lr=1e-5`, cosine warmup `5%`, `3 epochs`, saving `E1/E2/E3`):

### 5.1 Qwen3.5-4B on `v1.3-opt1-megamix` (~4–5 hours on 8× H200)

```bash
conda activate swift-qwen35
MODEL_SIZE=4 \
MODEL_PATH="$PWD/models/Qwen3.5-4B" \
EXPERIMENT_NAME="Qwen3.5-4B-SFT-v13-opt1-megamix" \
NGPUS_PER_NODE=8 \
SEQUENCE_PARALLEL_SIZE=2 \
GLOBAL_BATCH_SIZE=32 \
DEEPSPEED=zero2 \
NUM_TRAIN_EPOCHS=3 \
LEARNING_RATE=1e-5 \
  bash scripts/sft/run_swift_portable.sh data/sft/v13_opt1_megamix_0null/train_swift.jsonl \
  2>&1 | tee logs_sft_4b_v13_opt1.log
```

### 5.2 Qwen3.5-9B on `v1.3-opt1-megamix` (~7–8 hours on 8× H200)

On 8× H200 (141 GB HBM3e per GPU), 9B fits comfortably with `DEEPSPEED=zero2 SEQUENCE_PARALLEL_SIZE=2` (fallback: `DEEPSPEED=zero3 SEQUENCE_PARALLEL_SIZE=4 GRADIENT_ACCUMULATION_STEPS=16` to keep `global_bs=32`):

```bash
conda activate swift-qwen35
MODEL_SIZE=9 \
MODEL_PATH="$PWD/models/Qwen3.5-9B" \
EXPERIMENT_NAME="Qwen3.5-9B-SFT-v13-opt1-megamix" \
NGPUS_PER_NODE=8 \
SEQUENCE_PARALLEL_SIZE=2 \
GLOBAL_BATCH_SIZE=32 \
DEEPSPEED=zero2 \
NUM_TRAIN_EPOCHS=3 \
LEARNING_RATE=1e-5 \
  bash scripts/sft/run_swift_portable.sh data/sft/v13_opt1_megamix_0null/train_swift.jsonl \
  2>&1 | tee logs_sft_9b_v13_opt1.log
```

---

## 6. Run 600-Task AutomationBench Evaluation (`schema-v1`, Zero-Timeout Auto-Retry)

On 8× H200 (`DP_SIZE=8, TP_SIZE=1, CONCURRENCY=128`), full 600-task evaluation takes **~20–25 minutes**.

```bash
conda activate sglang-eval
CKPT=$(ls -dt "$PWD/sft_checkpoints/Qwen3.5-4B-SFT-v13-opt1-megamix"/v*/checkpoint-* | head -n 1)
echo "Evaluating checkpoint: $CKPT"

MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
AUTOMATIONBENCH_ROOT="$PWD/../AutomationBench" \
TP_SIZE=1 \
DP_SIZE=8 \
CONCURRENCY=128 \
QWEN_ARGUMENT_PARSER=schema-v1 \
MAX_RETRY_ROUNDS=2 \
  bash scripts/eval/run_automationbench_portable.sh \
  2>&1 | tee logs_eval_4b_v13_opt1_e3.log
```

> **Tip**: Because `SAVE_STRATEGY=epoch` saves E1, E2, and E3 checkpoints, if E3 drops below E2 or you want the full epoch curve, evaluate the second-latest checkpoint (`E2`) using a different `SERVED_MODEL_NAME` (`...-E2`).

---

## 7. Reference Scoreboard (600-Task `schema-v1`, Timeouts Counted as Fail)

| Model | Data | Strict Pass (/600) | Partial | Len / Step / Loop |
| :--- | :--- | :---: | :---: | :---: |
| `4B-base` | Base | `8.33%` (`50`) | `46.25%` | 57 / 54 / 145 |
| `4B-v0.5-E3` | B1–B4 (`1,420` rows / `345` tasks) | `10.83%` (`65`) | `50.76%` | 103 / 0 / 197 |
| `4B-v0.8-E3` | B1–B6 (`3,085` rows / `600` tasks, `0-null`) | `16.17%` (`97`) | `57.44%` | 25 / 1 / 180 |
| `4B-v1.0-leg-E3` | B1–B7 (`4,175` rows, `3,003` nulls) | `14.00%` (`84`) | `53.59%` | 23 / 1 / 194 |
| **`4B-v1.0-0null-E3`** | **B1–B7 (`4,175` rows, `0-null`, orig schema)** | **`17.33%` (`104`)** | **`58.04%`** | 36 / 0 / 178 |
| `4B-v1.2-optB-E3` | B1–B10a (`4,831` rows, concise schema, 3.8% rec) | `15.83%` (`95`) | `55.40%` | 21 / 0 / 190 |
| `9B-base` | Base | `9.67%` (`58`) | `43.73%` | 48 / 58 / 85 |
| `9B-v0.8-E3` | B1–B6 (`3,085` rows, `0-null`) | `14.83%` (`89`) | `53.59%` | 20 / 3 / 154 |

---

## 8. Troubleshooting Notes

1. **`PS1: unbound variable` on `conda activate`**: Always set `export PS1="${PS1:-}"` before activating conda in non-interactive shells.
2. **Hopper (`H100`/`H200`) `flash-linear-attention` Triton backward error**: `setup_swift.sh` installs `tilelang` specifically to fix `fla-org/flash-linear-attention#640`. Verify `python -c "import tilelang, fla"` before training.
3. **Resuming an interrupted evaluation**: Re-run `run_automationbench_portable.sh` with the **exact same** `RUN_DIR`, `SERVED_MODEL_NAME`, and `MODEL_PATH` — `run_automationbench_sglang.py` automatically skips completed tasks and retries only missing/timed-out tasks.
4. **SGLang port conflict**: Override `PORT=30481`.
