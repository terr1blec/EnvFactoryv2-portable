# 8×H200 RL Runbook: Calibrated GAE Multi-Turn Credit Assignment

This runbook lets an agent on an **8×H200** machine with direct HuggingFace/GitHub access run the **4-arm controlled RL experiment** on top of the `Qwen3.5-4B` (or `9B`) `v1.3-opt1-megamix` SFT checkpoint and evaluate on **AutomationBench, τ³-Banking, and Claw-Eval**.

---

## 1. Pull Code & Verified RL Dataset Bundle

```bash
# 1) Clone or update portable repo
git clone https://github.com/terr1blec/EnvFactoryv2-portable.git
cd EnvFactoryv2-portable
git pull

# 2) Download verified RL task bundle (957 fresh RL + 1,423 leak-free zilin + 60 dev + 653 SHA-256 frozen envs)
export RL_DATA_DIR=/workspace/data/envfactory-rl-v1
huggingface-cli download terr1ble/envfactory-rl-v1 \
  --repo-type dataset \
  --local-dir "${RL_DATA_DIR}"

# Fast option if envs/ was skipped or you want to verify extraction:
# tar -xzf "${RL_DATA_DIR}/envs.tar.gz" -C "${RL_DATA_DIR}"

# Verify SHA-256 checksums of all top-level JSONLs
(cd "${RL_DATA_DIR}" && sha256sum -c SHA256SUMS)

# Point EnvFactoryv2 data root to the bundle so relative `envs/*.py` paths resolve directly
export TOOLAGENT_ROOT="${RL_DATA_DIR}"
ln -sfn "${RL_DATA_DIR}/envs" "$(pwd)/envs"
```

### Dataset Splits (`terr1ble/envfactory-rl-v1`)

| File | Rows | Recommended Use |
|---|---:|---|
| `train_fresh_957.jsonl` | 957 | **Primary RL split** (fresh executable envs from `data_2308`, 583 unique envs, 0 overlap with `dev60_locked` or `train_zilin_1423`) |
| `train_zilin_1423.jsonl` | 1,423 | Leak-free EnvFactoryv2 tasks (`all_1490` minus `dev60_locked` IDs & 7 prompt-sharing variants) |
| `train_combined_2380.jsonl` | 2,380 | Disjoint union (`957 + 1,423`) for larger-scale RL after 4-arm comparison |
| `dev60_locked.jsonl` | 60 | Locked held-out in-domain dev split |
| `envs/*.py` (`envs.tar.gz`) | 653 | All frozen Python environments, 100% SHA-256 verified |

---

## 2. Algorithm Overview (Calibrated GAE)

- **No neural Critic, no tree branching, no hand-crafted process reward.**
- On every rollout step, **before dynamic filtering** (`--rollout-all-samples-process-path src.rollout.slime.calibrated_gae.process_all_samples`), a 4-fold prompt-grouped weighted L2 Logistic regressor (~3 ms CPU, 0 GPU VRAM) predicts terminal success probability $V_t \in [0.02, 0.98]$ from 7 prefix grader features:
  `[b_loo, p_t, c_t, d_t, t/T_max, err_rate, p_t * t/T_max]` (with per-fold reward-range normalization when using non-binary scores).
- Per-turn advantages are computed via standard backward GAE($\lambda=0.7$) with $V_0 = b_{-j}$ and $V_T = Y_j$:
  $$A_t = \frac{K-1}{K}(V_t - V_{t-1}) + \lambda A_{t+1}$$
- Read-only / terminal-only / 1-turn / prefix-error trajectories explicitly fall back to **exact Outcome GRPO** (0.0 diff).
- Prefix grading runs in a persistent worker pool (`src/rewards/prefix_features.py`) with per-request `fork()` interpreter isolation (~56 ms P50 per trajectory) and hard timeouts.
- Optional orthogonal **Sqrt Turn Balancing** (`Arm D`) caps single-turn gradient dominance from long `<think>` turns:
  $$w_t = \min\!\left(2.0,\ \frac{\sum_i L_i}{\sqrt{L_t}\sum_i\sqrt{L_i}}\right)$$

---

## 3. Controlled 4-Arm 8×H200 Experiment Plan

Run all 4 arms from the **exact same SFT checkpoint** (e.g., `Qwen3.5-4B` `v1.3-opt1-megamix` E3), same seed, same `train_fresh_957.jsonl`, `MODEL_SIZE=4B`, `TP=2, CP=4`, `64 prompts × 8`, `global_batch_size=256`, `num_rollout=20` (40 optimizer updates per arm).

| Arm | Reward (`--reward-key`) | Config (`--custom-config-path`) | Credit Assignment | Turn Balancing |
|---|---|---|---|---|
| **A (Prod Baseline)** | `score` | `configs/slime/slime_config.yaml` | Outcome GRPO | Off |
| **B (Strict Baseline)** | `success` | `configs/slime/slime_config.yaml` | Outcome GRPO | Off |
| **C (Calibrated GAE)** | `success` | `configs/slime/slime_config_calibrated_gae.yaml` | **Calibrated GAE (Logit, λ=0.7)** | Off |
| **D (GAE + Balance)** | `success` | `configs/slime/slime_config_calibrated_gae_balanced.yaml` | **Calibrated GAE (Logit, λ=0.7)** | **Sqrt (cap=2.0)** |

> `scripts/slime/common.sh` automatically inspects the effective `--custom-config-path` and injects `--rollout-all-samples-process-path src.rollout.slime.calibrated_gae.process_all_samples` whenever `calibrated_gae_mode != "off"`.

### Preflight Check (Run Before Burning GPUs)

```bash
export SLIME_ACTIVATE_SCRIPT=""              # Activate your local Slime conda/venv first
export MEGATRON_LM_DIR=/path/to/Megatron-LM
export MODEL_SIZE=4B
export MODEL_PATH=/path/to/Qwen3.5-4B-SFT-v13-opt1-megamix-E3
export REF_LOAD="${MODEL_PATH}_torch_dist"   # Convert once via scripts/slime/convert_ckpt.sh
export TRAIN_FILE="${RL_DATA_DIR}/train_fresh_957.jsonl"
export TOOLAGENT_ROOT="${RL_DATA_DIR}"       # Auto-defaults to dirname($TRAIN_FILE) where envs/ lives

# Verify Arm C preflight (must print calibrated_gae_mode="apply" and rollout_all_samples_process_path)
TOOLAGENT_PREFLIGHT_ONLY=1 \
  EXPERIMENT_NAME=preflight-arm-c \
  CUSTOM_CONFIG=configs/slime/slime_config_calibrated_gae.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success
```

### Launch Commands

```bash
# Arm A: Production baseline (score + Outcome GRPO)
EXPERIMENT_NAME=rl4b-armA-prod-outcome \
  CUSTOM_CONFIG=configs/slime/slime_config.yaml \
  bash scripts/slime/run_grpo.sh --reward-key score

# Arm B: Strict binary baseline (success + Outcome GRPO)
EXPERIMENT_NAME=rl4b-armB-strict-outcome \
  CUSTOM_CONFIG=configs/slime/slime_config.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success

# Arm C: Strict binary + Calibrated GAE (Logit, lambda=0.7)  [Primary candidate]
EXPERIMENT_NAME=rl4b-armC-strict-calgae \
  CUSTOM_CONFIG=configs/slime/slime_config_calibrated_gae.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success

# Arm D: Arm C + Sqrt Turn Balancing (cap=2.0)  [Independent thinking-bloat ablation]
EXPERIMENT_NAME=rl4b-armD-strict-calgae-sqrt \
  CUSTOM_CONFIG=configs/slime/slime_config_calibrated_gae_balanced.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success
```

---

## 4. What to Monitor & Report

1. **TensorBoard online diagnostics (Arm C / D)**:
   - `rollout/gae_brier_rel_gain_pct` (target `> +5%` over LOO on mixed groups)
   - `rollout/gae_final_turn_neg_count` (must stay `0`)
   - `rollout/gae_active_fraction` & `rollout/gae_fallback_fraction`
   - `rollout/gae_prefix_seconds_p95` (prefix grading overhead)
   - `rollout/success`, `rollout/collateral_passed`, `rollout/constraints_passed`, `rollout/delivery_passed`, `rollout/generated_tokens_p50/p90`
2. **External 3-Benchmark Evaluation** (reuse `docs/PORTABLE_8XH200_RUNBOOK.md` scripts):
   - **AutomationBench** (600 tasks, `schema-v1`): Strict pass, Partial mean, Loop count, Len/Step truncations
   - **τ³-Banking** (97 × 5): Pass^1, Pass@5, Pass^5, **average generated tokens/trial** (check if Arm D reduces the 3.7× thinking bloat!)
   - **Claw-Eval** (`offline_general`, 199 × 3): Pass@3, Strict Pass^3, `context_limit_trials`
3. **Paired comparison**:
   - `A → B`: isolates strict `0/1` reward vs shaped `1.3` score
   - `B → C`: isolates **Calibrated GAE** multi-turn credit assignment gain
   - `C → D`: isolates **Sqrt Turn Balancing** gain on thinking length and multi-turn stability
