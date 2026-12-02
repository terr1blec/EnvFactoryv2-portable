# Handoff — 2026-12-02

## Status

The EnvFactoryv2 task/grader generation pipeline is hardened through **P0 + P1 + V2 (Taxonomy & Compaction) + V3 (Pipeline Optimizations)** on `main` (`fork/main`, HEAD `a0cdde4`). All 12 core test suites pass locally (**504 passed, 0 failed** in ~9.8s via `/opt/anaconda3/envs/tool-agent/bin/python -m pytest`).

End-to-end live generation on HPC4 (`deepseek_v41_flash_1017_H100_64card`) is verified with a full **`Qualified 1`** (`grade_trustworthy=True`, `policy_version=14`, 11/11 grading trials) on `task-0233`, and V3 stage-checkpoint resume (`--p1-tiered-routing` + `--p1-audit-mode risk_based`) is live-verified to resume an interrupted candidate into `Qualified 1` in 1.15s with 0 extra LLM calls.

**Current boundary / gap to know before scaling:**
- `scripts/gen/run_gen.py` exposes `--p1-contrastive-family` and sets `QueryGenConfig.contrastive_family_enabled=True`, while `ScenGen` (`src/gen/scen_gen/__init__.py`) currently still invokes `query_gen.gen(context=chain)` for single-task batches. Multi-variant contrastive families (`W1..W8 x M1..M7`) are invoked directly via `QueryGen.gen_contrastive_family(...)` (`src/gen/query_gen/run.py:908`). Wiring `ScenGen` to branch into `gen_contrastive_family` automatically is still pending if batch-level CLI orchestration is desired.
- `slime/` git submodule is uninitialized locally and `sklearn` is not installed in the local conda env.

---

## Last completed

### 1. ProposeAgent Structured Compaction & Cross-Candidate Dossier (`4f82990`, `af63902`, `06d5122`, `b2c851c`)
- **Files**: `src/gen/query_gen/compaction.py`, `src/gen/query_gen/execute.py`, `src/gen/query_gen/propose.py`, `tests/test_propose_compaction.py`.
- **What changed**:
  - `compact_tool_payload()` and `compact_session_tool_outputs()` compress stale tool outputs in sliding batches every 4 interaction steps (preserving KV-cache prefix stability) while recursing 2 levels into nested record dicts (e.g. `envelope`).
  - `ReadOnlyWorldDossier` caches read-only tool observations across candidates in the same turn with `dirty_envs` write-isolation (post-mutation reads are never cached) and prompt guardrails against 0-exploration submission or un-derived literal IDs.
  - `_auto_sync_uncovered_choices()` in `src/gen/query_gen/propose.py` handles versioned keys (`#vN` / `@vN`), 1-to-1 multi-row assertion matching, `supersedes_version: null` auto-unbinding, and 1-to-1 isomorphic cross-env mirrored collections (auto-expanding `assertion["scope"]` across peer environments to stop mirror ping-pong).
- **Verified**: Paired A/B on `task-0233` cut per-candidate Propose tokens by **-31.0%** (`438k -> 302k`) and exploration steps ~30% (`11-14 -> 8-10`) while maintaining 94%-96% KV-cache hit rate (on SiliconFlow Flash).

### 2. Taxonomy (`W1..W8 x M1..M7`), World Scanner & Grader G1/G2/G3 (`caad883`, `06d5122`)
- **Files**: `src/gen/task_family.py`, `src/rewards/answer_delivery.py`, `src/rewards/grade_runtime.py`, `src/gen/grade_gen/bindings.py`, `src/gen/grade_gen/helpers.py`, `src/gen/grade_gen/grade.py`, `tests/test_taxonomy_and_grader_upgrades.py`.
- **What changed**:
  - `src/gen/task_family.py`: 8 Work Primitives (`W1..W8`) x 7 Causal Perturbation Operators (`M1..M7`), deterministic `discover_perturbation_candidates()` world scanner, and `plan_contrastive_family()` planner wired into `QueryGen.gen_contrastive_family()`. Verified schema-valid across 5/5 real saved multi-env worlds (`task-0236`, `task-0021`, `task-0004`, `task-0027`, `task-0031`) with 0 `ToolManager` errors.
  - **Grader G1 (`src/rewards/answer_delivery.py`)**: `number`, `number:<unit>` (including `%`, `pct`, `percent`, markdown table header units), `reason` (single code or synonym list + negation rejection), and `matched_rows / total_rows` evidence.
  - **Grader G2 (`bindings.py`, `helpers.py`, `grade.py`)**: Controlled `any_of` alternative assertion branches (up to 3 total branches per check) with collateral claim isolation to the winning branch only.
  - **Grader G3 (`src/rewards/grade_runtime.py`)**: `GradeReport.shaped_reward` — hard safety fuse `0.0` on any constraint or collateral violation, smooth `[0, 1]` assertion/delivery-row RL reward when safe; binary `success` unchanged.

### 3. Pipeline V3 Optimizations (`f1ac75e`, `a0cdde4`)
- **Files**: `src/utils/mapping.py`, `src/gen/__init__.py`, `src/gen/query_gen/run.py`, `src/gen/query_gen/execute.py`, `src/gen/query_gen/prompts.py`, `src/gen/grade_gen/__init__.py`, `src/gen/grade_gen/evidence.py`, `src/gen/grade_gen/state.py`, `src/gen/grade_gen/prompts.py`, `src/gen/grade_gen/contrast.py`, `src/gen/grade_gen/instructions.py`, `src/gen/grade_gen/bindings.py`, `scripts/gen/run_gen.py`, `tests/test_v3_pipeline_optimizations.py`.
- **What changed**:
  - **Tiered routing & HPC4 profile**: `ProviderProfile.supported_efforts=('none', 'high')` normalizes unsupported efforts (preventing HPC4 HTTP 400 on `medium`); `QueryGenConfig.enable_tiered_routing` (`--p1-tiered-routing`) routes `backward_judge` and `forward_judge` to `effort="none"`.
  - **Stage checkpoint / resume**: `QueryGen.gen(ckpt_path=...)` restores valid in-progress candidates via `_prepare_context()`, skips completed `Design/Propose/Review/Blind`, skips `ContrastAgent` when `cases + input_identity` match, and skips `GradeAgent` when `grade_fcn` is pre-validated.
  - **Agent optimizations**:
    - `BackwardJudge`: deterministic ~1ms fast-path when all checks are `unchanged`-only.
    - `ForwardJudge`: `HOST_VERIFIED` `$from` reference hint.
    - `ContrastAgent`: compact `{"patch": "<id>", "set": {...}, "delete": [...]}` mutation step + trailing-comma JSON recovery + non-thinking syntax retries.
    - `AuditAgent`: `GradeGenConfig.audit_mode` (`"always" | "risk_based" | "off"`, CLI `--p1-audit-mode`).
  - **W1/W4 & `any_of` upstream wiring**: Exempted `answer_facts` subgoals (where empty reply fails `evaluate_delivery`) from `noop` `idle` rejection in `execute.py` and `grade_gen/state.py`; added `any_of` branch support to `clause_binding_problems` and prompts.

### 4. Verification Summary
- **Unit tests (504 passed, 0 failed)**:
  ```bash
  /opt/anaconda3/envs/tool-agent/bin/python -m pytest \
    tests/test_v3_pipeline_optimizations.py \
    tests/test_taxonomy_and_grader_upgrades.py \
    tests/test_propose_compaction.py \
    tests/test_p1_e2e_wiring.py \
    tests/test_p1_task_family.py \
    tests/test_answer_delivery.py \
    tests/test_answer_delivery_authority.py \
    tests/test_reply_obligations.py \
    tests/test_gradegen_qualification_gates.py \
    tests/test_query_gen_construction.py \
    tests/test_query_writing_schedule.py \
    tests/test_world_validation.py
  ```
- **Live HPC4 Flash full run (`task-0233`, pre-V3 `b2c851c`, QueryGen+GradeGen only)**: `Qualified 1`, `grade_trustworthy=True`, 11/11 trials, 2.18M total tokens, 71 requests (Propose 914k / 24 reqs), ~30 min.
- **Live V3 resume test (`a0cdde4`, `risk_based` + `tiered_routing`)**: Resumed interrupted `task-1324` into `Qualified 1` (`audit_skipped_reason="low_risk_full_contrast_coverage"`) in 1.15s with 0 LLM calls.
- **Live V3 full cold-start production run (`scripts/gen/run_gen.py` on `FrostRidgeDeicing`, seed 42, `0d85a86`)**: `valid tasks 1 | qualified graders 1 | grade_trustworthy=True`, **17.0 min total (1022.5s)** including `PlanAgent` + `SeedAgent` (~14.3 min for `QueryGen+GradeGen`), **1.31M total tokens across 46 requests** (-40% tokens vs pre-V3). Verified all V3 optimizations live: Propose compaction (558k / 13 reqs), tiered non-thinking routing (`ForwardJudge` 1 req / 0 reasoning / 8s; `BackwardJudge` 9 reqs / 0 reasoning / 6 contrast checks in 17s), `ContrastAgent` 1-shot using compact `"patch"` steps (54k / 1 req), `GradeAgent` 7/7 trials passed 1-shot after 19.6s retry, `AuditAgent` skipped (`low_risk_full_contrast_coverage`), and independent `phase_0/reward.py` check (`ref=1.0/1.0`, `noop=0.0/0.0`).

---

## Production Launch Recipes (HPC4 DeepSeek-V4.1-Flash)

1. Open SSH tunnel to HPC4 gateway (`10.120.81.43:8787`):
   ```bash
   ssh -N -L 127.0.0.1:18791:10.120.81.43:8787 hpc4
   ```
2. Export environment variables (retrieve `DS_API_KEY` from `/data/user/wangzilin/.config/envfactory-rebuttal/` on `hpc4`; never commit or print keys):
   ```bash
   export PYTHONDONTWRITEBYTECODE=1
   export GEN_MODEL="deepseek-hpc4"
   export GEN_MODEL_FAMILY="Native"
   export HPC4_DEEPSEEK_MODEL="openai/deepseek_v41_flash_1017_H100_64card"
   export HPC4_DEEPSEEK_BASE_URL="http://127.0.0.1:18791/v1"
   export DS_API_KEY="<from hpc4 config>"
   export GEN_MAX_CONCURRENT_REQUESTS="4"
   export GEN_CONNECTION_MAX_RETRIES="3"
   export GEN_MAX_TOKENS_CAP="65536"
   export GEN_EFFORT_CAP="high"
   export GEN_IDLE_TIMEOUT="180"
   export GEN_REQUEST_TIMEOUT="300"
   export LITELLM_LOG="ERROR"
   export OPENAI_AGENTS_DISABLE_TRACING="1"
   ```
3. Run single-task / multi-batch V3 production generation via `scripts/gen/run_gen.py`:
   ```bash
   /opt/anaconda3/envs/tool-agent/bin/python scripts/gen/run_gen.py \
     --ecosystem SaginawValleyCash \
     --num-batches 1 \
     --concurrency 1 \
     --max-phases 1 \
     --seed 42 \
     --no-enable-envs-extension \
     --no-evolve \
     --p1-auto-diff-binding \
     --p1-propose-compaction \
     --p1-tiered-routing \
     --p1-audit-mode risk_based \
     --p1-blind-collision-samples 2 \
     --batch-timeout 2400 \
     --batch-soft-timeout 2100 \
     --save-folder outputs/v3_prod_run
   ```

---

## Next steps

1. **Wire `ScenGen` -> `QueryGen.gen_contrastive_family` (optional)** if batch-level `--p1-contrastive-family` CLI execution through `scripts/gen/run_gen.py` is needed instead of calling `QueryGen.gen_contrastive_family()` directly.
2. **Scale up synthetic task generation & export for RL (GRPO)**: V3 production yield/cost is verified (`1.31M tokens`, `~17 min/batch` on HPC4 Flash); next generate multi-ecosystem batches (`--num-batches N --concurrency C`) and review rollout/reward distributions (`GradeReport.shaped_reward` vs binary `success`) before launching `slime` RL training.

---

## Won't persist

- **Experiment & scratch runs** live outside git in:
  - `/Users/terr1ble/.gemini/antigravity-cli/brain/d25729f7-a083-457d-b4be-0c87bf3d3faa/scratch/` (experiment drivers `exp_hpc4_flash_vs_pro.py`, `hpc4_run_gen_p1.py`, `exp_v2_out/`, `hpc4_p1_prod_out/`, and raw 8-benchmark survey notes `bench_survey_{1..4}_*.md`).
  - `outputs/`, `tasks/`, `log_v5/`, `tmp/` in the repo root (all gitignored).
- **Historical saved worlds (`task-0233`, `task-0236`, etc.)** live in machine-local audit storage: `/Users/terr1ble/.dsh/state/superagent/work/rollout-failure-attribution-c51ccf6fe247/audit/raw/deepseek41`.
- **HPC4 relay credentials** live only on remote host `hpc4` under `/data/user/wangzilin/.config/envfactory-rebuttal/`.

---

## Gotchas

- **HPC4 effort restriction**: The HPC4 gateway rejects `reasoning_effort="medium"` with `HTTP 400`. Always use `GEN_MODEL="deepseek-hpc4"` so `ProviderProfile('deepseek-hpc4').supported_efforts=('none', 'high')` normalizes efforts automatically.
- **HPC4 `GEN_MAX_TOKENS_CAP`**: Do not cap `GEN_MAX_TOKENS_CAP` at `16384` when thinking is enabled (`GEN_EFFORT_CAP="high"`), or `ReviewAgent`/`DesignAgent` reasoning traces will truncate; keep `GEN_MAX_TOKENS_CAP="65536"`.
- **HPC4 model availability & speed (as of 2026-12-02)**:
  - `deepseek_v41_flash_1017_H100_64card` (~180 tok/s, HTTP 200) is the primary workhorse (`deepseek_v41_flash_1017_B200_32card` is HTTP 200 backup). Note server-side KV cache hit rate on HPC4 is currently 0%.
  - `deepseek_v4_pro_high_b200_32` is heavily loaded (~23 tok/s, ~7x slower than Flash).
  - `deepseek_v4_pro_max_*`, `Kimi-K2.6`, `gpt-5.5-*` returned HTTP 502 Bad Gateway.
- **Test layout convention**: Keep all maintained Python test files directly under `tests/` (no nested subdirectories under `tests/`).
- **Task attribute name**: Serialized/compiled grader code on a `Task` object is `task.grade_fcn` (not `task.grade_code`).
