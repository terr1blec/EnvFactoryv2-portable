# 8×H200 RL Runbook: Multi-Turn Credit Assignment (VPPO Anchor / CGAE / RGCC)

This runbook lets an agent on an **8×H200** machine with direct HuggingFace/GitHub access run controlled multi-turn RL comparisons on top of the `Qwen3.5-4B` (or `9B`) `v1.3-opt1-megamix` SFT checkpoint and evaluate on **AutomationBench, τ³-Banking, and Claw-Eval**.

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
| `train_combined_2380.jsonl` | 2,380 | Disjoint union (`957 + 1,423`) for larger-scale RL after selecting the winning credit algorithm |
| `dev60_locked.jsonl` | 60 | Locked held-out in-domain dev split |
| `envs/*.py` (`envs.tar.gz`) | 653 | All frozen Python environments, 100% SHA-256 verified |

---

## 2. Three Multi-Turn Credit Assignment Algorithms (All Plug-and-Play)

All three share the same isolated `os.fork()` + `killpg` worker infrastructure and Slime `--rollout-all-samples-process-path src.rollout.slime.calibrated_gae.process_all_samples` hook (zero Slime submodule edits, zero rollout oversampling selection bias, zero modification to default `slime_config.yaml`):

1. **`VPPO + Outcome Anchor` (`slime_config_vppo_anchor.yaml`, Priority #1)**:
   - Zero fitting, zero Critic. Uses exact verifier potential $\Phi(s_t) = p_t c_t d_t$ (with true opening potential $\Phi_0$):
     $$A_t = \begin{cases} G + \eta\big(\Delta\Phi_t - \overline{\Delta\Phi}_{\text{tool}}\big) & t \in \text{tool turns} \\ G & t \in \text{final reply (anchored)} \end{cases}$$
   - Default $\lambda=0.0, \eta=0.5$. Preserves exact GRPO token-weighted advantage mass, 0% winning delivery sign flip, mixed groups only.
2. **`Calibrated GAE` (`slime_config_calibrated_gae.yaml`, Priority #2)**:
   - Fits 4-fold prompt-grouped weighted L2 Logistic regressor (~3 ms CPU, pre-filter `all_data`) from 7 prefix features `[b_loo, p_t, c_t, d_t, t/T_max, err_rate, p_t*t/T_max]` to predict $V_t \in [0.02, 0.98]$, then applies backward turn GAE($\lambda=0.7$) with $V_0=b_{-j}, V_T=Y$.
   - Explicitly falls back to exact Outcome GRPO (0.0 diff) on read-only / no-signal trajectories.
   - Optional orthogonal Sqrt Turn Balancing (`slime_config_calibrated_gae_balanced.yaml`) available as an independent ablation.
3. **`RGCC` (`slime_config_rgcc.yaml`, Priority #3 — Counterfactual Shapley)**:
   - Replays $m=16$ random turn permutations in isolated `os.fork()` snapshot environments **after** Slime fixes rollout group selection (zero oversampling race bias, flat groups skipped automatically!).
   - Estimates turn Shapley values $\phi_t$ on dense `shaped_reward` (matching terminal `include_final_reply=False` semantics + parity check), then applies token-weighted zero-mean residual over GRPO: $A_t = G + \eta(\phi_t - \bar{\phi})$, $\eta=1.0$, hard timeout `45s` per trajectory with Outcome GRPO fallback.

---

## 3. Recommended Priority Experiment Plan (8×H200)

Run from the **exact same SFT checkpoint** (`Qwen3.5-4B` `v1.3-opt1-megamix` E3), same seed, same `train_fresh_957.jsonl`, `MODEL_SIZE=4B`, `TP=2, CP=4`, `64 prompts × 8`, `global_batch_size=256`, `num_rollout=20` (40 optimizer updates per arm). Keep Turn Balancing off during the primary credit comparison.

| Priority | Arm | Reward (`--reward-key`) | `CUSTOM_CONFIG` | Purpose |
|---:|---|---|---|---|
| **1** | **Arm B (Baseline)** | `success` | `configs/slime/slime_config.yaml` | Fair strict binary Outcome GRPO baseline |
| **2** | **Arm V (VPPO Anchor)** | `success` | `configs/slime/slime_config_vppo_anchor.yaml` | **Primary candidate** ($\lambda=0, \eta=0.5$, zero fitting) |
| **3** | **Arm C (CGAE)** | `success` | `configs/slime/slime_config_calibrated_gae.yaml` | Value-calibrated GAE ($\lambda=0.7$, tests backward credit + late-fail protection) |
| **4** | **Arm R (RGCC)** | `success` | `configs/slime/slime_config_rgcc.yaml` | Counterfactual Shapley residual ($\eta=1.0, m=16$, tests if counterfactual accuracy justifies replay cost) |
| *(opt)* | **Arm A / D** | `score` / `success` | `slime_config.yaml` / `slime_config_calibrated_gae_balanced.yaml` | Production score baseline / Sqrt Turn Balancing ablation |

### Preflight Check (Run Before Burning GPUs)

```bash
export SLIME_ACTIVATE_SCRIPT=""              # Activate your local Slime conda/venv first
export MEGATRON_LM_DIR=/path/to/Megatron-LM
export MODEL_SIZE=4B
export MODEL_PATH=/path/to/Qwen3.5-4B-SFT-v13-opt1-megamix-E3
export REF_LOAD="${MODEL_PATH}_torch_dist"   # Convert once via scripts/slime/convert_ckpt.sh
export TRAIN_FILE="${RL_DATA_DIR}/train_fresh_957.jsonl"
export TOOLAGENT_ROOT="${RL_DATA_DIR}"

# Verify preflight for VPPO Anchor (and similarly for CGAE / RGCC)
TOOLAGENT_PREFLIGHT_ONLY=1 \
  EXPERIMENT_NAME=preflight-arm-v \
  CUSTOM_CONFIG=configs/slime/slime_config_vppo_anchor.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success
```

### Launch Commands

```bash
# Priority 1: Strict Outcome GRPO baseline
EXPERIMENT_NAME=rl4b-armB-strict-outcome \
  CUSTOM_CONFIG=configs/slime/slime_config.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success

# Priority 2: VPPO + Outcome Anchor (eta=0.5, lambda=0.0)
EXPERIMENT_NAME=rl4b-armV-vppo-anchor \
  CUSTOM_CONFIG=configs/slime/slime_config_vppo_anchor.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success

# Priority 3: Calibrated GAE (Logit, lambda=0.7)
EXPERIMENT_NAME=rl4b-armC-strict-calgae \
  CUSTOM_CONFIG=configs/slime/slime_config_calibrated_gae.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success

# Priority 4: RGCC Counterfactual Shapley (eta=1.0, perms=16, deferred post-selection)
EXPERIMENT_NAME=rl4b-armR-rgcc \
  CUSTOM_CONFIG=configs/slime/slime_config_rgcc.yaml \
  bash scripts/slime/run_grpo.sh --reward-key success
```

---

## 4. What to Monitor & Report

1. **TensorBoard online diagnostics**:
   - `rollout/gae_active_fraction`, `rollout/gae_fallback_fraction`, `rollout/gae_final_turn_neg_count` (must stay `0` on VPPO Anchor & CGAE)
   - `rollout/gae_prefix_seconds_p95` (prefix/RGCC replay wall-clock latency), `rollout/gae_rgcc_evals_mean` (Arm R), `rollout/gae_brier_rel_gain_pct` (Arm C)
   - `rollout/success`, `rollout/collateral_passed`, `rollout/constraints_passed`, `rollout/delivery_passed`, `rollout/generated_tokens_p50/p90`
2. **External 3-Benchmark Evaluation** (reuse `docs/PORTABLE_8XH200_RUNBOOK.md` scripts):
   - **AutomationBench** (600 tasks, `schema-v1`): Strict pass, Partial mean, Loop count, Len/Step truncations
   - **τ³-Banking** (97 × 5): Pass^1, Pass@5, Pass^5, **average generated tokens/trial**
   - **Claw-Eval** (`offline_general`, 199 × 3): Pass@3, Strict Pass^3, `context_limit_trials`
   - **Wall-clock GPU hours per arm** (critical for evaluating RGCC cost-efficiency vs VPPO Anchor & CGAE)
