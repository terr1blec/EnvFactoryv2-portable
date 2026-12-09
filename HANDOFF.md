# Handoff — 2026-12-03

## Status

`main` now includes:
- **PR #30 (`a1c3ab4` / `2eef9c8`)**: P0 & P1 audit remediation (stage-checkpoint resume rollback, 4 grader bypass closures, `shaped_reward` monotonicity, P1 data/effort/leakage fixes).
- **PR 1 (`cd0ac24`, `terr1blec/pr1-propose-review`)**: `ProposeAgent` read-only host-diff repair hint + single-turn tool-free binding repair (`allow_tools=False`) + `# Prior Verified Reference Execution` reuse; `ReviewAgent` grouped `value_grounding` (`"rows": "all" | [int, ...]`). Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 2 (`d3ce873`, `terr1blec/pr2-world-design-difficulty`)**: Opt-in `--difficulty-tier standard|hard` world enrichment (`PLAN_HARD_MODE_ADDENDUM`, `SEED_HARD_MODE_ADDENDUM`), multi-check/multi-lever `DesignAgent` structural rubric (`>=3` checks, `>=2` `state` subgoals, `>=2` `WORLD_LEVERS` + `>=1` `REQUEST_LEVERS`), and deterministic `assess_world_difficulty(state)` telemetry. Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 3 (`f48ab9b`, `terr1blec/pr3-evolve-review-resilience`)**: Soft-deadline shield in `evolve.py` / `run.py` (keeps judged parent for `GradeAgent` on `BATCH_SOFT_DEADLINE` timeout without swallowing external `CancelledError`), `ReviewAgent` `# Output` schema fix (`"rows": "all" | [int]`, forbidding `"row": -1`, truncation-aware retry hint), tiered Forward-before-Review fast-fail gate under `enable_tiered_routing=True`, and `assess_world_difficulty` versioned-dict / `#1` / foreign-key `*_id` accuracy fix. Independently audited `APPROVE` by Claude `claude-sonnet-5-5` (including 12 mutation tests).
- **PR 4 (`18d551c` + `bd8ce10`, `terr1blec/pr4-hard-frontload-contrast-retry`)**: Hard-mode default `max_task_evolve=0` (with `--max-task-evolve` CLI override on both `run_scengen` and `--resume`), front-loaded Hard difficulty addenda (cross-env multi-write chains, non-filterable derivation, compact `8-14` core / `3-6` aux `SeedAgent` sizing, and `PROPOSE_HARD_MODE_ADDENDUM` with anti-hand-holding + unique-derivability guardrail), `ProposeAgent` tool-free `max_binding_repairs=4` + actionable `answer_facts.key` hint, and 1-round bounded retry for missing `supported_variations` in `ContrastAgent` (sharing `uncovered_variation_targets` with `GradeGen`). Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 5 (`1af9cc4`, `terr1blec/pr5-grade-label-adjudication`)**: Fail-closed independent high-effort (`effort="high"`, full `config.max_tokens`, neutral non-leading `ADJUDICATION_NOTE`, zero grader leakage) `BackwardJudge` adjudication for contested non-target subgoal `label_dispute`s across both Contrast (`trials[1:]`) and Audit (`audit_trials`) negative trials, bounded to 1 adjudication per trial, with strict fail-closed validation (negative decision preserved, no target/constraint flips, serving effort-cap guard) and confirmed-dispute promotion to blocking `check_mismatch` for `GradeAgent` repair. Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 6 (`ad6e274`, `terr1blec/pr6-timeout-and-contrastive-family`)**: Scoped timeout tuning (`--batch-timeout auto` scaling for Standard/Hard single tasks & 2–5 variant contrastive families, automatic soft-deadline derivation with 20% headroom clamped to `[300s, 900s]` when `--batch-timeout >= 300s`, `BATCH_SOFT_DEADLINE` ContextVar reset hygiene, `--resume` timeout parity, `run.json` `timeouts` recording, soft-deadline guard on `_repair_grade_contract` and between family variants) + end-to-end `QueryGen.gen_contrastive_family` wiring in both `ScenGen` and `--resume` (fixing `_save_sample` signature, `opening_envs`, `root_folder`, `goal_kind` mismatch on non-mutate variants, per-variant fault isolation, atomic incremental `family.json`, and `--p1-contrastive-family-variants 2..5`). Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 7 (`c2b8623` + `8f3cd0a`, `terr1blec/pr7-propose-yield-forward-judge`)**: Read-only `diagnose_delivery_missing()` in `answer_delivery.py` (0 semantic changes to `evaluate_delivery`, verified via 6,000-case fuzz) + actionable `require_reference_delivery` error reporting exact `expected`, `type`, `key_field`, `reason`, and competing `observed` values; universal `ForwardJudge` protection under `--p1-tiered-routing` (`effort="low", max_tokens>=32768` across all tiers, eliminating `effort="none"` self-contradictory `decision=false` kills while keeping `BackwardJudge` fast at `effort="none"` + PR 5 adjudication); Hard-mode tool-free `max_binding_repairs=6`; and versioned-correction anti-pinning guidance in `PROPOSE_HARD_MODE_ADDENDUM`.
- **PR 8 (`c78028f` + `cebbcdc`, `terr1blec/pr8-stale-unbound-guard`)**: Pure deterministic `stale_unbound_field_conflicts()` check in `src/gen/grade_gen/bindings.py` wired into `ProposeAgent._require_disposed_choices()` (`src/gen/query_gen/propose.py`), catching same-check stale `unbound_fields` keys (exact, leaf, and compared-parent prefix such as `charge_refs.version` vs `charge_refs`) BEFORE leaving `ProposeAgent`; raised tool-free `max_binding_repairs=6` across all tiers (`standard` + `hard`).
  - Live verified on HPC4 (`outputs/pr8_family_live_20261203_1638`): first qualified Contrastive Family run (`rc=0 | valid_tasks=1 | qualified_graders=1`, Variant 1 `variant_baseline_execute` passed 9 trials + full `AuditAgent` -> `trustworthy=True`, atomically persisted `family.json` + variant bundle).
- **PR 9 (`381eda4`, `terr1blec/pr9-auto-prune-and-sources`)**: Auto-prunes deterministic same-check stale `unbound_fields` via `prune_stale_unbound_fields()` inside `_require_disposed_choices()` **before** `undisposed_choices()` (0 wasted LLM repair turns, strictly tighter contract, never leaks uncovered choices) + explicit assertion-local `sources` completeness guidance in `PROPOSE_AGENT_PROMPT` (targeting the 7/10 `missing_fact` Review rejections in `prod10_hard_20261203_1925`).
  - Targeted PR 1–9 + qualification/delivery/tiered-routing suite: **407 passed**.
  - Live verified on HPC4 (`outputs/prod4_pr9_20261204_0037`, `MAX_PARALLEL=2`, `GEN_MAX_TOKENS_CAP=98304`): jumped `GradeGen` reach rate from **30% (3/10)** in `prod10_hard` to **75% (3/4)** (`CedarWorks 307`, `MapleAdvisory 301`, `OcotilloDam 308`), cut `CedarWorks` wall time in half (`3648s -> 1891s`, `valid=1`, 6 checks, 8 writes), eliminated `missing_fact` on `MapleAdvisory` & `OcotilloDam`, and exposed the exact 4 remaining latency/contract bottlenecks fixed in PR 10 + PR 11.
- **PR 10 (`e6ca518`, `terr1blec/pr10-review-headroom-unchanged-guard`)**: Raised `configs/gen/query_gen.yaml` `review.max_tokens: 65536 -> 98304` (eliminating 5-minute 65k Review truncations), added deterministic `unchanged_unbound_field_conflicts()` in `src/gen/grade_gen/bindings.py` + `src/gen/query_gen/propose.py` (catching same-check `unchanged(ignore_fields)` vs `unbound_fields` self-contradictions before Review/GradeGen), and added explicit `@record` multi-claim list guidance (`[row_a["@record"], row_b["@record"]]`, never `.append(...)`) in `src/gen/grade_gen/prompts.py`. Targeted suite: **414 passed**.
- **PR 11 (`ce178e5`, `terr1blec/pr11-contract-repair-and-headroom`)**: Made `_repair_grade_contract` tool-free (`allow_tools=False` from attempt 0 in `src/gen/query_gen/propose.py` with read-only host state diff + in-loop drift guard, saving ~2 min / 300k tokens and eliminating `contract_repair_drift`), extended `_auto_unpin_generated_ids` and `PROPOSE_HARD_MODE_ADDENDUM` to cover `prior_version` alongside `version`/`previous_version`/`revision`, raised `configs/gen/grade_gen.yaml` `audit.max_tokens: 65536 -> 98304`, and added valid check IDs to `src/gen/grade_gen/state.py` `parse_edits` unknown-check error. Targeted suite: **453 passed**.
  - Live verified on HPC4 (`outputs/prod6_pr11_20261204_0300`, `MAX_PARALLEL=2`, `GEN_MAX_TOKENS_CAP=98304`, 6 ecosystems, `10116.7s`, `30.95M` tokens): **`valid=2/6 | qual=2/6` (100% valid -> qualified conversion!)**. On direct same-seed A/B vs `prod4_pr9`, **`MapleAdvisory (301)`** jumped from `3650s timeout (0/0, 4.63M tok)` to **`2706.9s | valid=1, qual=1, trustworthy=True | 3.14M tok (-32%) | 5 checks / 7 writes (5 tools) / 3 Audit cases`**, and **`CedarWorks (307)`** jumped from `valid=1, qual=0` to **`2811.8s | valid=1, qual=1, trustworthy=True | 4.27M tok | 6 checks / 12 writes (6 tools) / 4 Audit cases`**, with 0 `bulk_claim_defect`, 0 `contract_repair_drift`, and 0 `ReviewAgent` 65k truncations (`FoundryWorks` hit 68.8k and `ColdBrookTimber` hit 83.3k cleanly).
- **PR 12 (`b8b8714`, `terr1blec/pr12-blind-adjudicator-and-forward-headroom`)**: Upgraded `BlindAdjudicatorAgent` (`src/gen/query_gen/run.py`, `src/gen/query_gen/blind_collision.py`) from `effort="none", max_tokens=1024` to `effort="low", max_tokens=8192` with explicit `ADJUDICATION_RULES` (sequential tool-allocated ID swaps from creation order are `valid_alternative`, never `request_ambiguity`; `reference_value` vs `blind_value` direction clarified); raised `forward_judge.max_tokens` from `32768 -> 65536` in `configs/gen/query_gen.yaml` and tiered routing (`src/gen/query_gen/run.py`) after `FrostRidgeDeicing` hit 32k `<think>` truncation twice; extended `stale_unbound_field_conflicts()` (`src/gen/grade_gen/bindings.py`) to prune non-ID business fields compared by `rows_equal(..., expected=[])` zero-violation assertions while preserving ID-column exemptions. Targeted suite: **352 passed**.
  - Live verified on HPC4 (`outputs/prod6_pr12_20261204_1135`, `MAX_PARALLEL=2`, `GEN_MAX_TOKENS_CAP=98304`, 6 ecosystems, `10436.7s`, `32.96M` tokens): **`FoundryWorks (302)`** jumped from `3650s timeout (7.18M tok, BlindAdjudicator false request_ambiguity)` to **`2587.2s | valid=1, qual=1, trustworthy=True | 3.82M tok (-47%) | 5 checks / 9 writes (6 tools) / 3 Audit cases`**; **`OcotilloDam (308)`** reached `valid=1, qual=0` (`3147.6s, 6 checks, 12 writes`); **`FrostRidgeDeicing (303)`** & **`SkagitSeed (309)`** both cleared `ForwardJudge/Review/Contrast` and missed `3600s` inside final `GradeAgent/AuditAgent`; **`AirCapitalMRO (305)`** exposed our over-aggressive `Propose` session compaction (`min_chars=1200`, `keep_recent_outputs=4`) blinding `ProposeAgent`.
- **PR 13 (`45bf06a`, `terr1blec/pr13-compaction-design-feasibility-and-timeout`)**: Fixed the over-aggressive `Propose` compaction bug (`src/gen/query_gen/execute.py`, `src/gen/query_gen/compaction.py`: `keep_recent_outputs=12, min_chars=8000, trigger_total_chars=120000`; `_top_level_keys` + clear host-summary `_hint`; `ReadOnlyWorldDossier` `2400/10000` + anti-false-`inaccessible_evidence` rule); fixed `render_opening_inventory` to include `dict[id, list[dict]]` versioned-list collections and added record-independent `render_opening_schema_summary` (field names + quantitative aggregate `sum`/`[min..max]`, zero IDs) in `src/gen/query_gen/design.py` plus grounding guidance in `src/gen/query_gen/prompts.py`; added consumed initial `ISSUE` draft anti-pinning (`PROPOSE_HARD_MODE_ADDENDUM`) and 5-arg `trajectory=true` `observe` signature reminder (`src/gen/grade_gen/prompts.py`); raised single-task Hard `--batch-timeout auto` from `3600s` to `4800s` (soft `3900s`) in `scripts/gen/run_gen.py`. Targeted suite: **259 passed**.
  - Live verified on HPC4 (`outputs/prod6_pr13_20261204_1438`, `MAX_PARALLEL=2`, `GEN_MAX_TOKENS_CAP=98304`, 6 ecosystems, `11742.1s`, `33.22M` tokens): **`valid=3/6 (50%) | qual=3/6 (50%) | valid->qual=100%`**. Three previously 0-yield ecosystems flipped to `qual=1`: **`AirCapitalMRO (305)`** (`3652.5s | 5.45M | 6 checks / 10 writes (5 tools) / 3 envs / 106 rec / 934L reward.py`), **`SkagitSeed (309)`** (`2389.6s (-34%) | 2.59M (-67%) | 5 checks / 3 writes / 3 envs / 63 rec / 788L reward.py`), and **`BrookhavenBackflow (304)`** (`3245.8s (-11%) | 4.98M (-26%) | 5 checks / 13 writes (7 tools) / 3 envs / 164 rec / 1,017L reward.py / BlindSolver 0/2`). Total certified Hard corpus: **10 tasks across 8 ecosystems** (all 10 exported cleanly via `src.data.process_data --bundle_envs`, `grade reward = 1.00`, `0 excluded phases`).
- **PR 14 (`6806337`, `terr1blec/pr14-review-unbound-attribution-and-stale-scope`)**: Fixed `ColdBrookTimber #310` Candidate 7 false-rejection root cause (`ReviewAgent` misreading minified single-line JSON and attributing `compliant_loads_released.unbound_fields` to `blocked_loads_held` which had none) by rendering an explicit `# Per-Check Unbound Fields Summary` in `get_review_agent_instructions` (`src/gen/query_gen/review.py`), clarifying per-check scoping in `REVIEW_AGENT_PROMPT`, and adding deterministic `_unbound_citation_errors` in `parse_review` so misattributed waiver citations retry `ReviewAgent` instead of falsely rejecting `Propose` (missing-field defects still block); fixed `stale_unbound_field_conflicts` (`src/gen/grade_gen/bindings.py`) to scan `_all_binding_assertions(binding)` (`any_of`) and include `waived_scopes` in `_named_scope_targets`; added ordering-prerequisite `"trajectory": true` guidance in `PROPOSE_HARD_MODE_ADDENDUM`. Targeted & related suites: **865 passed** (17 new tests).
  - Live verified on HPC4 (`outputs/pr14_coldbrook310_20261204_1859`): **`ColdBrookTimber (310)`** (previously 0/4 timeouts) passed on its first run: **`3418.3s (-29%) | valid=1, qual=1, trustworthy=True | 6.02M (-14%) | 3 envs / 114 rec / 6 checks / 19 writes / 4 tools / 847L reward.py / BlindSolver 0/2`**; bringing total certified Hard corpus to **11 tasks across 9 ecosystems**.
- **PR 15 (`949c1cd`, `terr1blec/pr15-contrast-grade-p0`)**: Closed Rollout-audit P0 grader blind spots and Contrast/Grade mechanical retries without weakening any gate: removed authored business `"messages"` from `_GG_LOGS` passive-log collateral exemption (`src/gen/grade_gen/helpers.py`, bumping `BOUND_POLICY_VERSION = 15`); strengthened Propose/Review/Grade/EnvGen prompts for requested reason/note fields (`hold_reason`), cross-system substantive payload joins, exact recipient sets (`rows_equal`), and export-vs-import tool documentation; rendered frozen `supported_variations` enum explicitly in `CONTRAST_EDIT_USER_PROMPT` (with empty-set `covers: []` enforcement) and added `_complete_edit_prefix` localized JSON recovery in `src/gen/grade_gen/state.py` + `contrast.py` to preserve valid edits on partial syntax errors; upgraded Grade changed-record provenance index (`render_changed_records`), reference missing-`@record` preflight pointers, and non-stdlib/text-matching import preflight (`src/gen/grade_gen/grade.py`).
- **PR 16 (`4429a90`, `terr1blec/pr16-propose-patch-witness`)**: Added host-held packet `<proposal_patch>` typed repair (`apply_proposal_patch` with `base_sha256` verification and `freeze_plan=True` protection on `contract_repair`, preserving full `<proposal>` compatibility and running the complete validation chain) in `src/gen/query_gen/propose.py` + `prompts.py`; added concrete witness-based `WorldObstruction` extraction and cross-redesign dedup (`src/gen/query_gen/obstructions.py`, `design.py`, `run.py`) that routes repeated world contradictions away from rephrased dead ends while never blocking genuinely distinct goals on the same world.
- **PR 17 (`b90132f`, `terr1blec/pr17-checkpoint-parallel-family`)**: Added atomic immutable pending-qualification checkpoints (`src/gen/query_gen/evidence.py`, `run.py`) across `contract_accepted`, `contrast_ready`, and `grade_ready` stages with full provenance hash verification (`world_sha256`, `input_identity`, `request`, `tool_calls`, `evidence`, `schema_exporter_version`, `blind_collision_samples`, `difficulty_tier`, `phase_sha256`) and mandatory fresh independent `AuditAgent` execution on resume before `qualified_receipt()`; added bounded parallel `Contrastive Family` execution (`contrastive_family_concurrency: int = 2` in `QueryGenConfig`), eliminating shared `self.batch_folder` / model-counter races via isolated per-variant `QueryGen` instances (`_variant_generator`), deterministic variant ordering, and lock-serialized `family.json` writes.

**Full-repository pytest status (on `main` after PR 1–8):**
- Targeted PR 1–8 + qualification/delivery/tiered-routing suite: **404 passed in 13.13s**.
- Full repository (with pinned `slime` submodule + `sklearn` verified in PR 8 worktree): **4867 passed, 0 failed, 0 errors, 26 skipped** (**0 regressions relative to baseline `2ff9f5f`**; without local `slime`/`sklearn`, same 3 pre-existing missing-dependency files).
- **Explicit baseline missing-dependency failures (all pre-existing on `2ff9f5f`, 0 introduced)**:
  - `tests/test_slime_evaluation_adapter.py`: 2 failed (uninitialized `slime/` git submodule)
  - `tests/test_slime_launch_config.py`: 45 errors (uninitialized `slime/` git submodule)
  - `tests/test_environment_visualization.py`: 1 collection error (`sklearn` not installed locally)

**Important current boundaries / disclosures:**
- **Pending-qualification checkpoint resume (PR 17)**: Replaced the rolled-back `f1ac75e` design with immutable provenance-verified stage snapshots (`contract_accepted` / `contrast_ready` / `grade_ready`) in `src/gen/query_gen/evidence.py`, requiring fresh independent `AuditAgent` execution on resume before `qualified_receipt()`.
- **`QueryGen.gen_contrastive_family` (`src/gen/query_gen/run.py`)** is now wired end-to-end in both `ScenGen` (`--p1-contrastive-family`) and `--resume` (`run_querygen`, always minting a fresh folder so the source checkpoint stays immutable).
- **`GradeReport.shaped_reward`** is monotonic and never overrides authoritative `item["passed"]`, and is currently **diagnostic/evaluation-only** (not wired into GRPO training). `src/rollout/slime/reward.py` logs `penalized_task_reward`.
- **HPC4 KV-cache reporting (`http://10.120.81.43:8787/v1`)**: Direct probe verified the LAN relay response `usage` JSON omits `prompt_tokens_details.cached_tokens` / `prompt_cache_hit_tokens`, which causes client logs to print `Cache Hit Rate 0%` (not proof that the inference server lacks prefix caching).
- **`Qwen3.5-4B` Hard-10 Difficulty Calibration (Running on `hpc4` `npu1-43`, Slurm `201654` + `201655`)**: Exported all 10 certified Hard tasks into `/data/user/wangzilin/envfactory-calibration/hard10_v2/data/{train,shard0,shard1}.jsonl` with PR #30 `src/rewards/` + `src/rollout/slime/reward.py` overlay, switched `serve_hf_ascend.py` from `attn_implementation="eager"` (which OOMed at 17–20 GiB on long prompts) to `attn_implementation="sdpa"` + `torch.npu.empty_cache()`, running 2 parallel 1-NPU shards (`K=2`, `max_interaction_turns=32`, `max_response_len=16384`).

---

## Live HPC4 Real-Trajectory Verification (PR 1 + PR 2 + PR 3)

Tested directly on `hpc4` (`tmux` session, LAN `http://10.120.81.43:8787/v1`, model `openai/deepseek_v41_flash_1017_H100_64card`, `--difficulty-tier hard --p1-propose-compaction --p1-tiered-routing --p1-audit-mode always --p1-blind-collision-samples 2 --batch-timeout 2400 --batch-soft-timeout 1950`):

| Ecosystem (Seed) | Run / Version | Elapsed | Outcome (`valid/qual`) | Total Tokens | `ReviewAgent` Tokens (`Reasoning`) | World / Task Complexity |
|---|---|---:|---:|---:|---:|---|
| `FrostRidgeDeicing` (105) | PR 1+2 (`outputs/pr1_pr2_live_20261202_2101`) | 2440.6s (timeout) | `0 / 0` | 4.34M | 353k (`143k`) | 45 rec, `shared=0` (metric bug); candidate 0 lost during unbounded evolve |
| `FrostRidgeDeicing` (105) | **PR 1+2+3 (`outputs/pr3_live_20261202_2348`)** | **1483.3s (24.7m)** | **`1 / 1` (`trustworthy=True`)** | **2.03M (-53%)** | **79k (`40k`, -72%)** | `28 rec`, `3 envs`, `shared=7`, `3 checks (2 subgoals + 1 constraint)`, `4 levers`; `reward.py` replay: ref=`1.0`, noop=`0.333` |
| `FrostRidgeDeicing` (105) | **PR 1–4 (`outputs/pr4_v2_live_20261203_0225`)** | **1944.0s (32.4m)** | **`1 / 0`** *(valid Hard task)* | **2.15M** | **70k (`31k`, 1-shot)** | `28 rec`, `shared=4`, `5 checks (3 subgoals + 2 constraints)`, **9 writes / 3 tools / 2 envs (`LakeEffectDeicing` + `FrostRidgeAirport`)**, **`BlindSolver` Pass@1 = 1/2 (50%!)**; `AuditAgent` caught 2 subtle edge cases (`UTC` vs `EST` & re-import) |
| `MapleAdvisory` (102) | Baseline (`outputs/prod_batch_20261202_162215`) | 2406.4s (timeout) | `0 / 0` | 2.53M | 314k (`145k`) | Timed out before phase commit |
| `MapleAdvisory` (102) | PR 1+2 (`outputs/pr1_pr2_live_20261202_2101`) | 2440.5s (timeout) | `0 / 0` | 3.64M | 472k (`220k`) | `235 rec`, `shared=24`; Review burned 4 retries (`"row": -1` + 65k truncation) |
| `MapleAdvisory` (102) | PR 1+2+3 (`outputs/pr3_live_20261202_2348`) | 2185.0s (36.4m) | `1 / 0` *(valid Hard task)* | 3.66M | 161k (`93k`, -58%) | `193 rec`, `max_col=27`, `versioned=2`, `shared=32`, `6 checks (4 subgoals + 2 constraints)`, `4 levers`; saved cleanly by PR 3 `soft_deadline_kept_parent`; `qual=0` due to 1 missing Contrast variation |
| `MapleAdvisory` (102) | **PR 1–4 (`outputs/pr4_v2_live_20261203_0225`)** | **1501.6s (25.0m, -31%)** | **`1 / 0`** *(valid Hard task)* | **2.57M (-30%)** | **64k (`24.8k`, -73%, 1-shot!)** | `97 rec`, `versioned=4`, `shared=18`, `4 checks`, **6 writes / 6 distinct tools / 2 envs (`ExpenseReview` + `ClientBilling`)**, `ContrastAgent` passed 1-shot; `GradeGen` safely flagged non-target subgoal adjudication |

### 5-Ecosystem Hard-Mode Production Sweep (`outputs/prod5_hard_20261203_0303`, `main` `f3131f3`, `H100_64card`)

Ran 5 verified multi-env ecosystems (`MAX_PARALLEL=2`, `--difficulty-tier hard --batch-timeout 2400 --batch-soft-timeout 1950`, total wall-clock `7236.2s`, `23.2M` tokens):

| Ecosystem (Seed) | Elapsed | `valid / qual` | Tokens | World (`envs / rec / shared`) | Write Complexity (`writes / tools / write_envs`) | Key Outcome & Bottleneck |
|---|---:|---:|---:|---|---|---|
| `BrookhavenBackflow` (204) | 2349.9s (39.2m) | **`1 / 0`** | 4.74M | `3 / 119 / 39` | **12 writes / 8 tools / 2 envs** (`brookhavenwatercc`, `tricountybackflow`) | **6 checks**, `BlindSolver` 0/2 exact match (sample 2 spammed 24 writes); `AuditAgent` caught pinned `version=1` excluding documented correction route |
| `FoundryWorks` (205) | 2426.4s (40.4m) | **`1 / 0`** | 4.38M | `3 / 68 / 15` | **13 writes / 8 tools / 3 envs** (`safetydesk`, `shopoffice`, `vendorgate`) | **6 checks**, `BlindSolver` 0/2 exact match; hit `Grade qualification needs QueryGen label adjudication for non-target subgoals` after 3 Audit rounds |
| `MapleAdvisory` (202) | 2457.7s (timeout) | `0 / 0` | 5.27M | `4 / 89 / 9` | Reached `BlindSolver` (12 writes across **4 envs**: Treasury + AP + Billing + Close) | Genuine `$15k` cap vs `>60d` Hard task; broke `BlindSolver`, hit `request_ambiguity` 40s before 2400s timeout |
| `FrostRidgeDeicing` (201) | 2457.5s (timeout) | `0 / 0` | 3.87M | `3 / 140 / 49` | Reached `BlindSolver` (6–12 writes across Wastewater + Airport) | `SeedAgent` burned 10m on 2x 65k truncations in 3-env world, leaving too little runway before 2400s |
| `AirCapitalMRO` (203) | 2453.9s (timeout) | `0 / 0` | 4.97M | `3 / 91 / 7` | Stuck in `ProposeAgent` (70 reqs) | Repeated `ProposeAgent` repair cycles before 2400s |

### Key Data-Quality Diagnosis (Honest Assessment After 7 Live PR 4 Hard Runs)
- **True RL Difficulty Is Now Solved (A)**: Across the 4 valid PR 4 Hard tasks, write complexity jumped from `3 writes / 1 env` (PR 3) to **6–13 writes across 3–8 distinct write tools and 2–3 environments**, and non-thinking `BlindSolver` (`deepseek-v4.1-flash`, `effort=none`) dropped from `100%` pass rate down to **`~25%–50%`**, entering the GRPO high-variance sweet spot with zero late-stage rewrite loops.
- **Grader & Contract Quality (A+)**: `ContrastAgent` passed **4/4 (100%)** on the first shot in PR 4 (`Outcome contract accepted`); `AuditAgent` caught genuine subtle grader bugs (`UTC`/`EST` canonicalization, pinned `version=1`).
- **Two Exact Remaining Bottlenecks Blocking High `qual` Yield (Next PR 5 Targets)**:
  1. **`non-target subgoal adjudication` (`2/4` of valid PR 4 Hard tasks: `MapleAdvisory 102`, `FoundryWorks 205`)**: Under `--p1-tiered-routing`, `BackwardJudgeAgent` runs at `effort="none"`. On complex 6-check / 12-write tasks, non-thinking `BackwardJudge` occasionally mislabels a non-target subgoal on a Contrast/Audit trial, causing a mismatch with `GradeAgent`'s deterministic `observe()` and failing qualification instead of re-adjudicating the single contested trial with `effort="high"`.
  2. **40-minute `batch-timeout` is tight for 3-env 12-write Hard tasks**: `BrookhavenBackflow` (39.2m) and `FoundryWorks` (40.4m) barely finished, while `MapleAdvisory 202` and `FrostRidgeDeicing 201` both reached `BlindSolver` just minutes before 2400s. Increasing `--batch-timeout 3600 --batch-soft-timeout 3000` for Hard batches (plus enabling server-side prefix cache on HPC4 when available) will recover those near-finish Hard tasks.

### PR 5 + PR 6 Live HPC4 Verification (`H100_64card`, 2026-12-03)

- **PR 5 Live Adjudication Replay on Saved PR 4 `label_dispute` Failure (`MapleAdvisory_102`, `outputs/pr5_replay_20261203_132501` & `outputs/pr5_replay_20261203_1411*`)**:
  - Previously failed with `qual=0` (`ValueError: Grade qualification needs QueryGen label adjudication for non-target subgoals`).
  - Reproduced **2/2 times** on live `deepseek_v41_flash_1017_H100_64card`: PR 5 triggered `⚖️ Adjudicating 1 non-target subgoal label dispute(s) with high-effort BackwardJudge`, resolved the noisy non-target subgoal independently in **22–27s** (`1430–1545` reasoning tokens), bypassed wasted `GradeAgent` rewrites, passed full `AuditAgent` adversarial challenges, and achieved **`✅ Grade function accepted over 10–11 trials | 🧮 Grade qualification passed` (`qual=0 -> qual=1`)**.
- **PR 6 End-to-End Contrastive Family & Auto Timeout (`outputs/pr6_family_live_20261203_1311`)**:
  - Ran real CLI `run_gen.py --resume <MapleAdvisory_102> --p1-contrastive-family --p1-contrastive-family-variants 2 --batch-timeout auto`.
  - Verified `--batch-timeout auto` resolved to `batch_timeout=4200.0s, batch_soft_timeout=3360.0s` (recorded in `run.json`), minted a fresh non-destructive output folder, planned `baseline_execute` + `partial_write_scope` (`M4_write_scope_restriction`), cleanly skipped variant 2 with `skipped_soft_deadline` after soft timeout, and atomically persisted `family.json` before hard timeout.
- **PR 7 Live End-to-End Hard-Mode Verification (`FoundryWorks seed=205`, `outputs/pr7_hard_FoundryWorks_20261203_1516`)**:
  - Full fresh run (`Plan -> Seed -> Design -> Propose -> ForwardJudge(effort=low) -> Review -> BackwardJudge -> BlindSolver -> Contrast -> GradeGen -> AuditAgent`) with `--difficulty-tier hard --batch-timeout auto` (`3600s / soft 2880s`): **`rc=0 | valid=1 | qual=1 | trustworthy=True | 2557.5s (42.6m)`**!
  - `ForwardJudge(effort=low)` verified cleanly (`Reasoning: 9198`), `ContrastAgent` passed 1-shot, `GradeGen` passed 1-shot + 3 adversarial `AuditAgent` cases, `reward.py` (799 lines) replayed `ref=(reward=1.0, success=True, shaped=1.0)` vs `noop=(reward=0.0, success=False, shaped=0.5)`. World: 2 envs (`ShopOffice`, `SafetyDesk`), 61 records, 13 cross-env shared keys, 5 checks (3 subgoals + 2 constraints), 5 writes.
  - Meanwhile `pr7_family_live_20261203_1516` confirmed **0 `reference_reply` blind-guess failures** and exposed `ForwardJudge(effort=none)` self-contradicting in `standard` mode too (`"Decision should be true... Final: true." -> decision=false`), immediately fixed in `8f3cd0a`.

---

## Safe Production Launch Recipe (Directly on HPC4 `tmux` — Recommended)

Running directly on `hpc4` inside `tmux` avoids local Mac sleep / EasyConnect VPN drops completely:

1. Remote repo & clean Python 3.13.9 venv on `hpc4`:
   - Repo: `/data/user/wangzilin/Projects/EnvFactoryv2`
   - Venv: `/data/user/wangzilin/Projects/EnvFactoryv2/.venv` (built with `/data/anaconda3/bin/python3 -m venv .venv`, `pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt` — avoids Python 3.11 PEP-701 syntax errors and `torch_npu` bloat).
2. Launch inside detached `tmux` talking directly to HPC4 LAN endpoint `http://10.120.81.43:8787/v1` (load `DS_API_KEY` at runtime from `/data/user/wangzilin/.config/envfactory-rebuttal/user-relay-v41-nonthinking.json`; never echo/log/commit keys):
   ```bash
   export PYTHONDONTWRITEBYTECODE=1
   export LITELLM_LOCAL_MODEL_COST_MAP=True
   export GEN_MODEL="deepseek-hpc4"
   export GEN_MODEL_FAMILY="Native"
   export HPC4_DEEPSEEK_MODEL="openai/deepseek_v41_flash_1017_H100_64card"
   export HPC4_DEEPSEEK_BASE_URL="http://10.120.81.43:8787/v1"
   export GEN_MAX_CONCURRENT_REQUESTS="4"
   export GEN_CONNECTION_MAX_RETRIES="5"
   export GEN_MAX_TOKENS_CAP="98304"
   export GEN_EFFORT_CAP="high"
   export GEN_IDLE_TIMEOUT="180"
   export GEN_REQUEST_TIMEOUT="300"
   export LITELLM_LOG="ERROR"
   export OPENAI_AGENTS_DISABLE_TRACING="1"

   # Single Hard task (--batch-timeout auto -> 3600s / soft 2880s):
   .venv/bin/python scripts/gen/run_gen.py \
     --ecosystem FoundryWorks \
     --num-batches 1 --concurrency 1 --max-phases 1 --seed 205 \
     --no-enable-envs-extension --no-evolve \
     --difficulty-tier hard \
     --p1-propose-compaction --p1-tiered-routing \
     --p1-audit-mode always --p1-blind-collision-samples 2 \
     --batch-timeout auto \
     --save-folder outputs/prod_hard_run

   # Or mint a 2-variant contrastive sibling family from a fresh or --resume world:
   .venv/bin/python scripts/gen/run_gen.py \
     --ecosystem MapleAdvisory \
     --num-batches 1 --concurrency 1 --max-phases 1 --seed 102 \
     --no-enable-envs-extension --no-evolve \
     --difficulty-tier hard \
     --p1-propose-compaction --p1-tiered-routing \
     --p1-audit-mode always --p1-blind-collision-samples 2 \
     --p1-contrastive-family --p1-contrastive-family-variants 2 \
     --batch-timeout auto \
     --save-folder outputs/prod_hard_family
   ```

---

## Next Steps

1. **Post-PR-10+11 Multi-ecosystem Hard-mode production batch on HPC4** (`MAX_PARALLEL=2`, `GEN_MAX_TOKENS_CAP=98304`, `--batch-timeout auto`) to verify sustained `valid=1, qual=1` yield jump after PR 10 + PR 11.
2. **Small-model (`Qwen3.5-4B`) difficulty & shaped-reward calibration** once a GPU/NPU card is released on `hpc4` (local weights already at `/data/user/zyu346/model/Qwen3.5-4B` and `/data/share/mxubh/models/Qwen3.5/Qwen3.5-4B`).
3. **Further multi-variant Contrastive Family batches** (`--p1-contrastive-family --p1-contrastive-family-variants 2 --p1-blind-collision-samples 2 --batch-timeout auto`) on newly qualified Hard worlds.

---

## Won't Persist

- **Experiment & scratch runs** live outside git in `/Users/terr1ble/.gemini/antigravity-cli/brain/d25729f7-a083-457d-b4be-0c87bf3d3faa/scratch/` and gitignored repo dirs (`outputs/`, `tasks/`, `log_v5/`, `tmp/`).
- **HPC4 relay credentials** live only on remote host `hpc4` under `/data/user/wangzilin/.config/envfactory-rebuttal/`.

---

## Gotchas

- **Docker EasyConnect (`hpc-easyconnect`) SOCKS5 recovery**: After `docker restart hpc-easyconnect`, `tun0` comes up (`10.21.0.x`), but `danted` starts before `tun0` exists and fails with `SOCKS error 4` until reloaded:
  `docker exec hpc-easyconnect sh -c 'killall danted 2>/dev/null || true; sleep 1; /usr/sbin/danted -D -f /run/danted.conf'`.
- **HPC4 Python version**: `src/gen/scen_gen/__init__.py` uses Python 3.12+ PEP-701 f-string syntax. Use `/data/anaconda3/bin/python3` (Python 3.13.9) on `hpc4`, NOT `EnvFactoryRebuttal/envs/eval` (Python 3.11 + `torch_npu`).
- **HPC4 `LITELLM_LOCAL_MODEL_COST_MAP=True`**: Required on `hpc4` so `import litellm` doesn't hang trying to fetch model cost JSON from GitHub.
- **HPC4 effort & max_tokens**: HPC4 rejects `reasoning_effort="medium"` with `HTTP 400`; keep `GEN_MODEL="deepseek-hpc4"` and `GEN_MAX_TOKENS_CAP="98304"` when `GEN_EFFORT_CAP="high"` (matching `review.max_tokens=98304` and `audit.max_tokens=98304`).
- **Test layout & remote hygiene**: Keep all maintained test files directly under `tests/` (no nested subdirs). Always target `fork` (`terr1blec/EnvFactoryv2`), never upstream.

---

## Training Data & Reward Review (Pilot SFT — 2026-12-06)

- **Data version / paths**:
  - Source: stratified 20-task pilot sampled from `prod800_48eco_20261205_hardfam3{,b}` (`exports/hard_only_qualified_tasks_and_trajectories.jsonl`, 120 pure Hard tasks across 43 ecosystems at 2026-12-06 13:12 CST), exported via `src.data.process_data` (`20/20` rows, `0` excluded, `57` frozen env files bundled).
  - Teacher rollouts: `DS-V4.1-Flash (thinking)` (`deepseek_v41_flash_1017_B200_32card`, `K=2`, `Slurm 206582` on `hpc4`) → `outputs/sft_pilot_20261206/sft_export/sft_pilot_swift.jsonl` (MS-Swift Agent SFT format matching `scripts/sft/run_swift.sh`).
  - Local offline HTML viewers (`--sample 0`, full 26-rollout pilot snapshot, NOT yet reviewed by human user):
    - `reports/sft_pilot_20261206/sft_pilot_viewer.html` (14/14 verified `reward=1.0` SFT rows across 8 ecosystems & 6 behavioral variants)
    - `reports/sft_pilot_20261206/all_attempts_reward_viewer.html` (26/26 pass+fail rollouts across 14 tasks; Pass@1 = 53.85%, Pass@2 = 57.14%)
- **Reviewer & Sampling**: Automated + agent semantic inspection of all 14 passing SFT trajectories (376 tool calls) and failed/partial attempts from all 26 completed pilot rollouts (`Slurm 206582`); **awaiting user review & sign-off before any SFT training launch**.
- **Findings**:
  1. **Format & Schema (`PASS`)**: `0` format errors, `0` schema errors across `376/376` tool calls, `0` unparseable JSON `tool_response`, `0` label/grader leakage (`grade_fcn`/`reward.py`/`TaskSpec`/`check_results`), `0` rows missing `<think>` blocks, `0` duplicate tool-call paths across `rep=0`/`rep=1`.
  2. **Length Cap Catch (`ACTIONABLE`)**: `avg ~46.0k`, `max ~89.4k` est. tokens; **2 / 14 rows exceed `scripts/sft/run_swift.sh`'s `max_length=65536`**. Before real SFT training, switch `truncation_strategy` from `right` to `delete` (or filter `<= 65536` / raise `max_length` to `98304`) so right-truncation never chops off final writes/replies!
  3. **Recommended SFT Cleanliness Filter (`ACTIONABLE`)**: `NewYorkSLA rep=1` passed `reward=1.0` but had `9` tool-error responses (`50` calls vs `32` calls / `1` error in `rep=0`). Before full-scale SFT export, add a cleanliness filter (e.g., cap `err_tool_resps <= 3` or prefer cleanest trajectory / mask errored `tool_call` turns with `loss=False`).
  4. **Collateral Reward Verification (`SOUND`)**: Inspected `rew=0.0, col=0` cases (`task01 MemberRoster`: overwritten 4 unrequested `ReminderDesk.member_roster_facts`; `task06 MemberDesk`: added unrequested `RateBoard.quotes[QT-0005]`). Both were genuine unrequested writes caught by `reward.py`'s collateral guard (recommend user spot-checking `task06` in `all_attempts_reward_viewer.html` to confirm `QT-0005` wasn't a legitimate retry quote).
- **Decision / Scope**: Pilot audit only — **no SFT training launched**. Full-scale SFT export will re-audit after adding the errored-tool-call cleanliness filter and collecting the full target Hard task pool.
- **Productionization Update (2026-12-07)**:
  - Implemented official MS-Swift Agent SFT builder [`scripts/sft/build_teacher_sft.py`](scripts/sft/build_teacher_sft.py) (`export-slime`, checkpoint-resumable `rollout`, `build-sft`) + safe `TRUNCATION_STRATEGY:-delete` default in [`scripts/sft/run_swift.sh`](scripts/sft/run_swift.sh) + unit tests [`tests/test_build_teacher_sft.py`](tests/test_build_teacher_sft.py).
  - Re-verified on the 26-rollout pilot dataset on `hpc4` with the exact HuggingFace **Qwen3.5-4B** tokenizer (`/data/user/zyu346/model/Qwen3.5-4B`): `14` passing → dropped `1` noisy (`err_tool_resps=9`), routed `2` long rows (`max=79,412 > 65,536`) into `sft_swift_extended.jsonl` (`<=98,304`), masked `1/233` errored `tool_call` with `loss=False`, yielding **`11` clean `<=65536` SFT rows** (`min=17,974`, `p50=35,784`, `p90=44,898`, `max=46,284`, `avg=33,820` exact Qwen3.5 tokens; `0` format/schema/leak errors).
  - **Track 1 Contract-Repair Fix**: Post-fix forensic audit of 60 non-outage `Valid -> Qualified` losses revealed `28/35` (`80%`) `contract_review` failures terminated after Round 1 because `configs/gen/query_gen.yaml` set `max_repairs: 1`, leaving `_repair_grade_contract()`'s `previous_rejection` feedback loop dead code. Added `max_contract_repairs: Optional[int] = None` in `src/gen/query_gen/run.py` and set `max_contract_repairs: 2` in `configs/gen/query_gen.yaml` (zero gate weakening; `257 passed`).
  - **Track 2 Slime RL Shaped Reward, Structured Telemetry, Leakage-Free Splitting & Hard Pool Auditor (2026-12-07)**:
    - Wired opt-in dense `shaped_reward` (`use_shaped_reward` / `reward_use_shaped: false` default in `configs/slime/slime_config.yaml`, preserving the hard constraint/collateral safety fuse) + structured grader diagnostics (`coarse_reward`, `shaped_reward`, `collateral_passed`, `constraints_passed`, `subgoal_pass_rate`, `delivery_passed`) + live `rollout/shaped_variance_gain_groups` metric across `src/rewards/tool_reward_fcn.py`, `src/rollout/slime/reward.py`, and `src/rollout/slime/reward_post_process.py` (`tests/test_slime_shaped_reward.py`).
    - Added family-grouped & ecosystem-grouped leakage-free train/val splitting (`--val-ratio`, `--split-by {family,ecosystem}`) + official `bundle_environments` + `manifest.json` generation to `scripts/sft/build_teacher_sft.py export-slime`.
    - Added `scripts/analysis/audit_hard_pool.py` and audited the live `127`-task Pure Hard pool on `hpc4`: **`45/48` ecosystems** (only `ProjectOffice`, `ResearchLibrary`, `SurveyOffice` remaining), **`0` cross-family near-duplicates**, `avg 21.49` tool calls / `11.06` distinct tools / `5.32` checks; on the 26-rollout `DS-V4.1-Flash` pilot, `5/12` failures (`41.7%`) were collateral breaches (confirming why live `rollout/collateral_passed` telemetry is essential for RL).

---

## SFT v0.5 Merged Batch 1–4 Data Review & HPC3 Training Prep (2026-12-10)

- **Data version / paths**:
  - Merged snapshot: `hpc4:/data/user/wangzilin/Projects/EnvFactoryv2/outputs/sft_v05_b1234_20261209/sft_v05_b1234_64k_groupmasked.jsonl` → synced to `hpc3:/data/user/wangzilin/Projects/EnvFactoryv2/data/sft/sft_v05_b1234_64k.jsonl` (`SHA256: 346ec4e0830d12801d0ee2ee8fe5e724ce0fa135e7af434fbc94076082b9e4a6`).
  - Composition (`1,420` rows `<= 65,536`, shuffled `seed=42`, `345` unique tasks, `max_per_task=6`, `73` multi-phase rows, weighted avg `~38.2k` tokens / `54.3M` input tokens per epoch): `batch1_k8` (`578`) + `batch2_snap` (`319`) + `batch3_k8` (`336`) + `batch4_snap` (`187`).
- **Reviewer & Sampling**:
  - User explicitly opted out of manual HTML review ("我没空人工审阅了，你拿 codex 审阅一下吧") and delegated pre-training audit to **Codex (`gpt-6.2-astra`)** + live `ms-swift 4.7` encoding verification on `hpc3`.
  - Audited corpus-wide summary (`merged_summary.json`, `1,420` rows, `34,268` tool calls, `0` duplicates, `0` query overlap with `hard229_val.jsonl`, `0` mid-turn visible narration leaks) plus a **19-row stratified sample** (`codex_review_sample.jsonl` covering shortest/median/longest, multi-phase, and `loss=False` rows across all 4 batches).
- **Findings & Fixes Applied**:
  1. **Parallel `tool_call` group loss leak (`FIXED`)**: Codex identified (and live `ms-swift 4.7` encoding on `hpc3` confirmed on sample #2) that `swift/template/base.py:_preprocess_tool_call` collapses consecutive `tool_call` messages into one assistant span using only the first call's `loss` flag, leaking supervision onto errored sibling calls in mixed batches. Fixed `scripts/sft/build_teacher_sft.py` + `scripts/sft/clean_shared_sft.py` (`42 passed`) and applied group masking across `sft_v05_b1234_64k.jsonl` (`110` mixed groups / `406` calls newly masked; `2,344/34,268` calls masked total; `<think>` supervision on partial-error turns preserved).
  2. **HPC3 4x H100 training settings (`FIXED`)**: Updated `scripts/sft/run_swift_hpc3.sh` so `MODEL_SIZE=4` uses `batch=1, accum=16` (preserving `eff_bsz=32` on 4 GPUs / `64` on 8 GPUs while halving peak 64k BF16 logits VRAM from ~30 GiB/rank to ~15 GiB/rank), switched default checkpointing from `--save_steps 100` to `--save_strategy epoch --save_total_limit 3` (saving Epoch 1/2/3 across ~135 total steps), and explicitly pinned `--weight_decay 0.1`.
  3. **Known retained boundary**: All `1,420` rows are intentionally retained for the v0.5 baseline per user approval ("全量保留一下"), including `212` `meta_gaming`-flagged rows (~15%) and `469` rows with single `<think> > 12k` chars (~33%), to serve as an unfiltered baseline for future ablations.
- **Decision / Scope**: User approved launching `Qwen3.5-4B` and `Qwen3.5-9B` SFT on `wangzilin@hpc3` (`ACD1-27`, `4x H100 80GB`) after post-fix `ms-swift 4.7` zero-leak re-verification.



