# Handoff — 2026-12-02

## Status

Branch `fix/audit-p0-remediation` remediates the P0 and P1 findings from the independent 6-way audit of `2ff9f5f..0d85a86` and is ready for PR review before merging to `main`.

**Full-repository pytest status (on `fix/audit-p0-remediation`, excluding no non-baseline suites):**
- Command: `/opt/anaconda3/envs/tool-agent/bin/python -m pytest tests/ --continue-on-collection-errors -q --tb=no`
- Result: **4663 passed, 2 failed, 46 errors, 26 skipped** — **0 regressions relative to baseline `2ff9f5f`**.
- **Explicit baseline missing-dependency failures (all pre-existing on `2ff9f5f`, 0 introduced by this diff)**:
  - `tests/test_slime_evaluation_adapter.py`: 2 failed (uninitialized `slime/` git submodule)
  - `tests/test_slime_launch_config.py`: 45 errors (uninitialized `slime/` git submodule)
  - `tests/test_environment_visualization.py`: 1 collection error (`sklearn` not installed locally)

**Important current boundaries / disclosures:**
- **Stage-checkpoint resume (`f1ac75e`) is rolled back / disabled.** Earlier claims of "resuming in 1.15s with 0 LLM calls" were causally an artifact of a confirmed bug: loading a checkpoint interrupted inside `AuditAgent` and skipping both `validate_grade_implementation` and `AuditAgent`. Any future resume design requires a separate RFC/PR with real `QueryGen` (non-`SimpleNamespace`) end-to-end tests that kill resume-removal mutants.
- **`QueryGen.gen_contrastive_family` (`src/gen/query_gen/run.py`)** is a public method with **0 callers** in `src/`, `scripts/`, and `tests/` (world scanning was only verified via out-of-repo scratch scripts). The CLI flag `--p1-contrastive-family` only records config metadata; `ScenGen` still runs single tasks via `query_gen.gen(...)`.
- **`GradeReport.shaped_reward`** is fixed to be monotonic and never override authoritative `item["passed"]`, and is currently **diagnostic/evaluation-only** (not wired into GRPO training). `src/rollout/slime/reward.py` logs `penalized_task_reward` (reward minus length/truncation penalty) to avoid naming ambiguity.
- **Compaction / KV-cache measurements**: Earlier `-31%` token / `94-96%` KV-cache figures were n=1 measurements on SiliconFlow Flash (non-thinking) stored in out-of-repo scratch logs; HPC4 currently has **0% server-side KV cache hit rate**, so those figures must not be cited as HPC4 production gains.

---

## Last completed (`fix/audit-p0-remediation`)

### 1. Resume Rollback & Full-Suite Zero Regression (#1, #22, #23, #24, #27)
- Removed `resumed_task` in `src/gen/query_gen/run.py:construct()`, removed in-progress `current_turn` restore in `run.py:gen()`, removed `can_resume_contrast` (`run.py`) and `can_resume_grade` (`src/gen/grade_gen/evidence.py`), removed all write-only `stage_checkpoint` markers, and removed the `GradeGen` shortcut in `src/gen/grade_gen/__init__.py` that skipped `bind_implementation` and `validate_grade_implementation`.
- Restored `tests/test_task_evolution.py` to **68 passed, 0 failed** (including conditional `external_witnesses`/`external_negatives` forwarding in `_qualify_grade`).
- Added `contrast_complete` marker in `src/gen/grade_gen/contrast.py` and stopped broad blind hard-negatives from cancelling per-check authored near-miss retries.
- Fixed `scripts/gen/run_gen.py:run_querygen` (`--resume`) to propagate `enable_propose_compaction`, `enable_tiered_routing`, and `audit_mode` consistently with `run_scengen`.

### 2. Closed 4 Grader Full-Score Bypasses + Fixed `shaped_reward` (#2, #3, #4, #5, #6)
- **`any_of` validation (#2)**:
  - `src/gen/grade_gen/bindings.py`: `validate_binding_paths` and `resolved_binding_sources` now validate/resolve all `any_of` branches; `clause_binding_problems` requires mandatory fields on an `any_of` check to be enforced across **every** branch (no single-branch discharge).
  - `src/gen/query_gen/value_grounding.py`: `frozen_value_targets`, `value_source_catalog`, and `value_grounding_feedback` cover all `any_of` branches.
  - `src/gen/grade_gen/grade.py`: `bind_grade_spec` statically rejects `observe()` functions that dispatch on `assertion_id` while omitting an `any_of` branch ID.
  - `src/gen/grade_gen/state.py`: `has_order_signal` and `priority_hazards` inspect `any_of` branches.
- **`predicates` identity guard (#3)**:
  - `src/gen/grade_gen/bindings.py`: rejects `predicates` on bare primary identity keys (`id`, `record_id`, `key`) and rejects predicates on `*_id` fields unless another non-predicated identity field remains frozen in `fields`.
  - `src/gen/grade_gen/__init__.py`: `_audit_required()` includes `predicates`, `unbound_fields`, `rows_include`, `supported_variations`, and `trajectory=True`.
- **`shaped_reward` monotonicity (#4)**:
  - `src/rewards/grade_runtime.py`: passed subgoals always score `1.0`; failed subgoals only receive sub-assertion partial credit when evidence agrees with a failed conjunctive check (`not all(assertion_outcomes)`), never overriding `item["passed"]` or inverting XOR graders.
  - `src/rollout/slime/reward.py`: renamed `shaped_task_reward` -> `penalized_task_reward`.
- **No-op + `answer_facts` fuse (#5)**:
  - `src/gen/grade_gen/state.py` & `src/gen/query_gen/execute.py`: exempts no-op-satisfied subgoals **only** when the reference itself makes zero state mutations (`final_state == initial_state`) and every non-`unchanged` assertion on the check is covered by non-trivial `answer_facts`. Mutating write tasks with broken bindings are always rejected.
- **`modality` fail-closed (#6)**:
  - `src/gen/grade_gen/bindings.py`: rejects `"forbidden"`, `"optional"`, and `"unresolved"` until implemented; only `"required"` is accepted.

### 3. P1 Data-Quality, Authorization, `effort_cap`, and Family Anti-Leakage Fixes (#7, #9, #10, #11, #12, #13, #14, #15, #25, #26, #28, #31)
- **Auto-diff / auto-sync (`src/gen/query_gen/propose.py`, #7, #31, #32)**:
  - `_pinned_generated_id_problems` and `_auto_unpin_generated_ids` now catch bare `id`/`record_id`/`key`, `op=="update"`, and nested generated IDs; `_pinned_generated_id_problems` runs **after** `_auto_sync_uncovered_choices`.
  - `_match_rows_to_records` removed the unconditional 1-to-1 shortcut; single-row auto-sync verifies exact record match before updating; nested leaf paths (`"." in attr`) are skipped instead of pinning parent dicts/lists; broken cross-env mirror scope prose widening removed; record-level `tool_generated` vs `call_arg` tracking prevents cross-unbinding mixed collections; integer check `type(val) is int and val == 1` avoids `True == 1`.
- **Predicates, claims, mirrors (`src/gen/grade_gen/helpers.py`, #11, #12, #13)**:
  - `_gg_match_predicate("non_empty")` accepts finite `int`/`float` (rejects `bool`, `None`, `NaN`/`Inf`).
  - Field-scoped `@record` defaults `ops` to `["update", "add"]` (never implicit `"delete"`) and rejects empty `{}` adds under field-scoped claims.
  - `faithful_mirror_claims` grants `ops=["add"]` only and fails closed if a single receive fans out across multiple collections/tables.
- **Other P1s**:
  - `src/gen/query_gen/execute.py` (#14): removed non-equivalent `BackwardJudge` early-return fast-path that forged `request_satisfied`/`request_gap`.
  - `src/gen/__init__.py` & `src/gen/rubrics.py` (#25): `supported_efforts` normalization now respects `effort_cap` ceiling (never escalates above cap); `rubrics.py` forwards `provider` when an agent overrides `model`.
  - `src/gen/query_gen/blind_collision.py` (#26): excludes `solver_error` from `observability_stall` and recognizes `'max_step'` (singular).
  - `src/rewards/answer_delivery.py` (#10): broadened `reason` clause-level denial detection, added accounting parentheses handling and scientific-notation lookahead for `number`, and flagged partially overlapping multi-row `reason` synonym sets in `contract_problems`.
  - `src/gen/query_gen/compaction.py` (#9): hard truncation always emits valid JSON with `_hint`.
  - `src/gen/grade_gen/state.py` (#15): trailing-comma cleaner ignores commas inside JSON string literals.
  - `src/data/process_data.py` & `src/gen/query_gen/run.py` (#28): `_family_records` descends into `"family"` and `"seed_receipt"`, and `gen_contrastive_family` persists `family_id`/`split_group` into `seed_receipt` and re-saves after attaching `construction["family"]`.
- **Regression tests**: added `tests/test_audit_p0_p1_regressions.py` (18 tests covering every P0/P1 item above, including real `validate_binding -> bind_grade_spec -> compile_grade_fcn -> evaluate` and non-degenerate 20-family union-find split verification).

---

## Safe Production Launch Recipe (HPC4 DeepSeek-V4.1-Flash)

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
3. Run production generation with **default `audit_mode=always`** (keep `AuditAgent` active; do not enable `--p1-auto-diff-binding` or `--p1-audit-mode risk_based` in default production runs until audited on multi-batch yields):
   ```bash
   /opt/anaconda3/envs/tool-agent/bin/python scripts/gen/run_gen.py \
     --ecosystem FrostRidgeDeicing \
     --num-batches 1 \
     --concurrency 1 \
     --max-phases 1 \
     --seed 42 \
     --no-enable-envs-extension \
     --no-evolve \
     --p1-propose-compaction \
     --p1-tiered-routing \
     --p1-blind-collision-samples 2 \
     --batch-timeout 2400 \
     --batch-soft-timeout 2100 \
     --save-folder outputs/prod_run
   ```

---

## Next steps

1. **PR review & merge of `fix/audit-p0-remediation`**: re-run audit/mutation checks on this branch and merge via PR rather than direct pushes to `main`.
2. **Add orchestration-layer coverage & mutation gate in CI**: expand tests exercising `QueryGen.construct()` / `run.py` feature-flag wiring so deleting any flag's wiring fails CI.
3. **Clean up remaining P2 items** (separate PRs): `world_validation` unused `parent_dates` / shadow-only gates (#30), `consumption_ledger` idempotency keys (#16), and deciding whether to wire `ScenGen` -> `gen_contrastive_family` or remove `--p1-contrastive-family`.

---

## Won't persist

- **Experiment & scratch runs** live outside git in `/Users/terr1ble/.gemini/antigravity-cli/brain/d25729f7-a083-457d-b4be-0c87bf3d3faa/scratch/` and gitignored repo dirs (`outputs/`, `tasks/`, `log_v5/`, `tmp/`).
- **Historical saved worlds** live in `/Users/terr1ble/.dsh/state/superagent/work/rollout-failure-attribution-c51ccf6fe247/audit/raw/deepseek41`.
- **HPC4 relay credentials** live only on remote host `hpc4` under `/data/user/wangzilin/.config/envfactory-rebuttal/`.

---

## Gotchas

- **HPC4 effort restriction**: HPC4 rejects `reasoning_effort="medium"` with `HTTP 400`. Use `GEN_MODEL="deepseek-hpc4"` (`ProviderProfile.supported_efforts=('none', 'high')`); with `effort_cap="low"` it caps down to non-thinking (`none`) rather than escalating to `high`.
- **HPC4 `GEN_MAX_TOKENS_CAP`**: Keep `GEN_MAX_TOKENS_CAP="65536"` when `GEN_EFFORT_CAP="high"`, otherwise thinking traces truncate.
- **Test layout convention**: Keep all maintained Python test files directly under `tests/` (no nested subdirectories).
- **Task attribute name**: Compiled grader code on `Task` is `task.grade_fcn` (not `task.grade_code`).
