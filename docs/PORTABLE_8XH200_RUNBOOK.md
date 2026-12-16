# EnvFactoryv2 Portable SFT Training & 3-Benchmark Evaluation Runbook (8× H200 / H100)

This runbook is self-contained and designed for an autonomous coding agent on a fresh Linux GPU server (**8× H200 / 8× H100 / 4× H100**) with direct internet access to GitHub/HuggingFace, an OpenAI-compatible Judge LLM API key, and Docker (or Apptainer) sandbox support.

> **Important**: Never install `ms-swift`, `sglang`, `AutomationBench`, `tau2-bench`, and `claw-eval` into the same Python environment. Keep **isolated environments**:
> 1. `swift-qwen35` (Python 3.12): MS-Swift SFT training + native Arrow dataset verification
> 2. `sglang-eval` (Python 3.12): SGLang inference server + AutomationBench driver
> 3. `../AutomationBench/.venv` (Python 3.13): pinned Zapier AutomationBench (`4a8e1061254004d9dac807054eed33fad7d1ff14`)
> 4. `../tau2-bench/.venv` (Python 3.12): pinned Sierra `tau2-bench` `v1.0.1` (`fc0055dc4e0a316c3f83133267fbd6faaa770992`)
> 5. `../claw-eval/.venv` (Python 3.12): pinned `claw-eval` (`5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7`) + `Bench_Eval` protocol patch (`cbee656`)

---

## 0. Hardware & Prerequisite Check

```bash
nvidia-smi -L
nvcc --version || true
python3 --version
conda --version || uv --version
docker info >/dev/null 2>&1 && echo "Docker OK" || echo "Docker unavailable (use Apptainer if running Claw-Eval)"
df -h .
```

Requirements:
- 8× H200 (141 GB) or 4×/8× H100 (80 GB), CUDA 12.x driver, ≥ 250 GB free disk space.
- `export PS1="${PS1:-}"` in any non-interactive `set -u` script before `conda activate`.
- For `tau3_banking` and `claw_eval`, export Judge / User-Simulator credentials (never commit keys):
  ```bash
  export EVAL_LLM_MODEL="<your-judge-model-id>"
  export EVAL_LLM_BASE_URL="<your-openai-compat-base-url>"   # e.g. https://.../v1
  export EVAL_LLM_API_KEY="<your-judge-api-key>"
  ```

---

## 1. Clone Public Repository

```bash
git clone https://github.com/terr1blec/EnvFactoryv2-portable.git EnvFactoryv2
cd EnvFactoryv2
```

---

## 2. Install Isolated Environments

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

### 2.3 Benchmark 1: Pinned AutomationBench (Python 3.13)

```bash
conda create -n py313 python=3.13 -y
EVAL_PYTHON_BIN="$(conda info --base)/envs/py313/bin/python" \
  AUTOMATIONBENCH_ROOT="$PWD/../AutomationBench" \
  bash scripts/eval/setup_automationbench.sh
```

### 2.4 Benchmark 2: Pinned `tau3_banking` (`tau2-bench` v1.0.1, Python 3.12)

No Docker/sandbox required. Installs `tau2==1.0.1[knowledge]` (`rank-bm25`, `openai`, `litellm`, `httpx`) and verifies all 97 `banking_knowledge` tasks:

```bash
TAU3_PYTHON_BIN="$(conda info --base)/envs/sglang-eval/bin/python" \
  TAU2_ROOT="$PWD/../tau2-bench" \
  bash scripts/eval/setup_tau3_banking.sh
```

### 2.5 Benchmark 3: Pinned `claw_eval` + Fixtures + Sandbox (Python 3.12 + Docker/Apptainer)

Clones `claw-eval` at `5680b8b11ff2ee5dd2b07b89086a29a5c5c984d7`, applies the exact group `Bench_Eval` alignment patch (`scripts/eval/claw_eval_hpc4.patch` + SGLang context-overflow & judge-gateway compatibility), downloads `data/fixtures.tar.gz` (~2.88 GB from HuggingFace `claw-eval/Claw-Eval`), and builds the Docker sandbox image `claw-eval-agent:latest`:

```bash
CLAW_PYTHON_BIN="$(conda info --base)/envs/sglang-eval/bin/python" \
  CLAW_EVAL_ROOT="$PWD/../claw-eval" \
  DOCKER_REGISTRY=docker.io \
  bash scripts/eval/setup_claw_eval.sh
```

> **Apptainer alternative**: If running without Docker daemon, pass `SANDBOX_RUNTIME=apptainer SKIP_DOCKER_BUILD=1` during setup and `SANDBOX_RUNTIME=apptainer SANDBOX_IMAGE=/path/to/claw-eval.sif` when running.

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

## 6. Run the 3-Benchmark Evaluation Suite (Aligned with Group `Bench_Eval` `cbee656`)

All three benchmarks share the exact group student sampling protocol:
`temperature=1.0, top_p=0.95, top_k=20, min_p=0.0, presence_penalty=1.5, repetition_penalty=1.0, enable_thinking=True`.

| Benchmark | Context | Serving Parser (`QWEN_ARGUMENT_PARSER`) | Trials / Tasks | Needs Judge Key? | Needs Sandbox? |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AutomationBench** | `262144` | `schema-v1` (or `legacy` for exact group `Bench_Eval`) | `1 × 600` | No | No |
| **`tau3_banking`** | `262144` | `legacy` (native `qwen3_coder`, exact group `Bench_Eval`) | `5 × 97` | Yes (`EVAL_LLM_*`) | No |
| **`claw_eval`** | **`122880`** | `legacy` (native `qwen3_coder`, exact group `Bench_Eval`) | `3 × cohort` (`max_tokens=16384`) | Yes (`EVAL_LLM_*`) | Yes (Docker/Apptainer) |

> **Tip**: Always run `SMOKE=1` first for `tau3_banking` (3 tasks, ~2 min) and `claw_eval` (1 task, ~2 min) to verify your Judge API key and Docker sandbox before launching full runs!

### 6.1 AutomationBench (600 Tasks, ~20–25 min on 8× H200)

```bash
conda activate sglang-eval
CKPT=$(ls -dt "$PWD/sft_checkpoints/Qwen3.5-4B-SFT-v13-opt1-megamix"/v*/checkpoint-* | head -n 1)
echo "Evaluating checkpoint: $CKPT"

MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
AUTOMATIONBENCH_ROOT="$PWD/../AutomationBench" \
TP_SIZE=1 DP_SIZE=8 CONCURRENCY=128 \
QWEN_ARGUMENT_PARSER=schema-v1 \
MAX_RETRY_ROUNDS=2 \
  bash scripts/eval/run_automationbench_portable.sh \
  2>&1 | tee logs_eval_ab_4b_v13_opt1_e3.log
```

> Set `QWEN_ARGUMENT_PARSER=legacy` (with a separate `SERVED_MODEL_NAME=...-legacy`) if you also want the exact unpatched `qwen3_coder` score matching HPC4 `Bench_Eval` default.

### 6.2 `tau3_banking` (97 Tasks × 5 Trials = 485 Sims, `context=262144`)

First run a 3-task smoke test (verifies `db_check`, `action_checks`, and `nl_assertions` + Judge API):

```bash
conda activate sglang-eval
export EVAL_LLM_MODEL="..." EVAL_LLM_BASE_URL="..." EVAL_LLM_API_KEY="..."

SMOKE=1 MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
TAU2_ROOT="$PWD/../tau2-bench" \
TP_SIZE=1 DP_SIZE=8 CONCURRENCY=8 \
  bash scripts/eval/run_tau3_banking_portable.sh
```

Then run the full 97-task × 5-trial evaluation:

```bash
MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
TAU2_ROOT="$PWD/../tau2-bench" \
TP_SIZE=1 DP_SIZE=8 CONCURRENCY=8 NUM_TRIALS=5 \
  bash scripts/eval/run_tau3_banking_portable.sh \
  2>&1 | tee logs_eval_tau3_4b_v13_opt1_e3.log
```

> Outputs: `eval_results/tau3_banking/<SERVED_MODEL_NAME>/{protocol.json,results.json,metrics.json}` (`avg_reward`, `pass_hat_1`..`pass_hat_5`). Supports automatic resume on re-run with the same `RUN_DIR`.

### 6.3 `claw_eval` (`context=122880`, `max_tokens=16384`, `trials=3`, Docker/Apptainer Sandbox)

First run a 1-task smoke test (`T001zh_email_triage`, 1 trial — verifies Docker sandbox, mock FastAPI services, patched `T001zh` grader, and Judge API):

```bash
conda activate sglang-eval
export EVAL_LLM_MODEL="..." EVAL_LLM_BASE_URL="..." EVAL_LLM_API_KEY="..."

SMOKE=1 MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
CLAW_EVAL_ROOT="$PWD/../claw-eval" \
TP_SIZE=1 DP_SIZE=8 CONCURRENCY=4 \
SANDBOX_RUNTIME=docker SANDBOX_IMAGE=claw-eval-agent:latest \
  bash scripts/eval/run_claw_eval_portable.sh
```

Then run the full evaluation (`CLAW_TASK_MODE=offline_general` excludes tasks needing `SERP_DEV_KEY` unless `SERP_DEV_KEY` is exported; pass `CLAW_TASK_LIST=/path/to/tasks.txt` to pin an exact custom cohort such as the group's 139-task list, or `CLAW_TASK_MODE=all` to run all offline tasks):

```bash
MODEL_PATH="$CKPT" \
SERVED_MODEL_NAME="Qwen3.5-4B-v13-opt1-megamix-E3" \
CLAW_EVAL_ROOT="$PWD/../claw-eval" \
TP_SIZE=1 DP_SIZE=8 CONCURRENCY=16 TRIALS=3 \
CONTEXT_LENGTH=122880 MAX_TOKENS=16384 \
SANDBOX_RUNTIME=docker SANDBOX_IMAGE=claw-eval-agent:latest \
CLAW_TASK_MODE=offline_general \
MAX_RETRY_ROUNDS=2 \
  bash scripts/eval/run_claw_eval_portable.sh \
  2>&1 | tee logs_eval_claw_4b_v13_opt1_e3.log
```

> Outputs: `eval_results/claw_eval/<SERVED_MODEL_NAME>/{protocol.json,config.yaml,tasks.txt,traces/,summary.json}` (`pass_at_3_rate`, `strict_pass_3_rate`, `context_limit_trials`). Official rates are published only when every task completes all 3 valid trials (nonzero exit otherwise). Notice `CLAW_REASONING_FIELD` defaults to `reasoning_content` (required for SGLang multi-turn thinking replay; use `reasoning` only if pointing `BASE_URL` at vLLM 0.30 / OpenRouter). Ensure host `ffmpeg` is installed if running multimodal/media tasks. For exact apples-to-apples comparison with the group's frozen 139-task HPC4 Claw-Eval score, pass `CLAW_TASK_LIST=/path/to/tasks.txt`.

---

## 7. Reference Scoreboard (600-Task AutomationBench `schema-v1`, Timeouts Counted as Fail)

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
3. **Judge API `HTTP 400` on `extra_body`**: Both `run_tau3_banking_portable.py` and `run_claw_eval_portable.py` default to `EVAL_JUDGE_EXTRA_BODY=auto`, which runs a 1-token preflight check against `EVAL_LLM_BASE_URL` — keeping exact `Bench_Eval` non-thinking `extra_body` when accepted and falling back cleanly to standard OpenAI parameters on strict gateways.
4. **Resuming interrupted evaluations**: Re-run any of the three `run_*_portable.sh` scripts with the **exact same** `RUN_DIR`, `SERVED_MODEL_NAME`, and `MODEL_PATH`; all three auto-resume completed tasks/trials.
5. **SGLang port conflict**: Override `PORT=30485` (defaults: AutomationBench `30480`, `tau3_banking` `30481`, `claw_eval` `30482`).
