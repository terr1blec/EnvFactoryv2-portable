# Handoff — 2026-12-03

## Status

`main` now includes:
- **PR #30 (`a1c3ab4` / `2eef9c8`)**: P0 & P1 audit remediation (stage-checkpoint resume rollback, 4 grader bypass closures, `shaped_reward` monotonicity, P1 data/effort/leakage fixes).
- **PR 1 (`cd0ac24`, `terr1blec/pr1-propose-review`)**: `ProposeAgent` read-only host-diff repair hint + single-turn tool-free binding repair (`allow_tools=False`) + `# Prior Verified Reference Execution` reuse; `ReviewAgent` grouped `value_grounding` (`"rows": "all" | [int, ...]`). Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 2 (`d3ce873`, `terr1blec/pr2-world-design-difficulty`)**: Opt-in `--difficulty-tier standard|hard` world enrichment (`PLAN_HARD_MODE_ADDENDUM`, `SEED_HARD_MODE_ADDENDUM`), multi-check/multi-lever `DesignAgent` structural rubric (`>=3` checks, `>=2` `state` subgoals, `>=2` `WORLD_LEVERS` + `>=1` `REQUEST_LEVERS`), and deterministic `assess_world_difficulty(state)` telemetry. Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.
- **PR 3 (`f48ab9b`, `terr1blec/pr3-evolve-review-resilience`)**: Soft-deadline shield in `evolve.py` / `run.py` (keeps judged parent for `GradeAgent` on `BATCH_SOFT_DEADLINE` timeout without swallowing external `CancelledError`), `ReviewAgent` `# Output` schema fix (`"rows": "all" | [int]`, forbidding `"row": -1`, truncation-aware retry hint), tiered Forward-before-Review fast-fail gate under `enable_tiered_routing=True`, and `assess_world_difficulty` versioned-dict / `#1` / foreign-key `*_id` accuracy fix. Independently audited `APPROVE` by Claude `claude-sonnet-5-5` (including 12 mutation tests).
- **PR 4 (`18d551c` + `bd8ce10`, `terr1blec/pr4-hard-frontload-contrast-retry`)**: Hard-mode default `max_task_evolve=0` (with `--max-task-evolve` CLI override on both `run_scengen` and `--resume`), front-loaded Hard difficulty addenda (cross-env multi-write chains, non-filterable derivation, compact `8-14` core / `3-6` aux `SeedAgent` sizing, and `PROPOSE_HARD_MODE_ADDENDUM` with anti-hand-holding + unique-derivability guardrail), `ProposeAgent` tool-free `max_binding_repairs=4` + actionable `answer_facts.key` hint, and 1-round bounded retry for missing `supported_variations` in `ContrastAgent` (sharing `uncovered_variation_targets` with `GradeGen`). Independently audited `APPROVE` by Claude `claude-sonnet-5-5`.

**Full-repository pytest status (on `main` after PR 1–4):**
- Command: `/opt/anaconda3/envs/tool-agent/bin/python -m pytest tests/ --continue-on-collection-errors -q --tb=no`
- Result: **4727 passed, 2 failed, 46 errors, 26 skipped** (+64 new tests across PR 1–4, **0 regressions relative to baseline `2ff9f5f`**; targeted PR 1–4 + core suite: **426 passed in 9.65s**).
- **Explicit baseline missing-dependency failures (all pre-existing on `2ff9f5f`, 0 introduced)**:
  - `tests/test_slime_evaluation_adapter.py`: 2 failed (uninitialized `slime/` git submodule)
  - `tests/test_slime_launch_config.py`: 45 errors (uninitialized `slime/` git submodule)
  - `tests/test_environment_visualization.py`: 1 collection error (`sklearn` not installed locally)

**Important current boundaries / disclosures:**
- **Stage-checkpoint resume (`f1ac75e`) remains rolled back / disabled.** Any future resume design requires a separate RFC/PR with real `QueryGen` end-to-end tests.
- **`QueryGen.gen_contrastive_family` (`src/gen/query_gen/run.py`)** has **0 callers** in `src/`, `scripts/`, and `tests/`. `--p1-contrastive-family` only records config metadata.
- **`GradeReport.shaped_reward`** is monotonic and never overrides authoritative `item["passed"]`, and is currently **diagnostic/evaluation-only** (not wired into GRPO training). `src/rollout/slime/reward.py` logs `penalized_task_reward`.
- **HPC4 KV-cache hit rate is 0%** on current server deployment; compaction savings on HPC4 come from prompt-token reduction and avoiding context blowups, not server-side prefix caching.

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

### Key Data-Quality Diagnosis (Honest Assessment)
- **Grader & Contract Quality (A+)**: `FrostRidgeDeicing` passed all 9 Contrast + Audit trials (`grade_trustworthy=True`), enforces exact `@record` claims with zero collateral bypass, and produces a clean monotonic partial-score gradient (`0.333` noop -> `1.000` ref).
- **Prompt Realism (A)**: Both `task.md` prompts read like realistic domain work requests with grounded cross-system scenarios and zero raw tool-name/schema leakage.
- **True RL Difficulty Bottleneck (B- — Primary Next Target)**: Even under `--difficulty-tier hard`, non-thinking `BlindSolver` (`deepseek-v4.1-flash`, `effort=none`) still solved **2/2** rollouts on both tasks (`7–8` steps on `FrostRidgeDeicing`, `9–11` steps on `MapleAdvisory` matching `$9,046.65` to the penny). Root causes:
  1. **Low write-tool diversity / shallow dependency depth**: Both tasks only executed **3 write calls** in a **single** target environment (`FrostRidgeDeicing` called `discard_event_draft` 3 times; `MapleAdvisory` ran `discard -> save -> issue` in `ClientBilling` while `ExpenseReview` was read-only).
  2. **Over-helpful request anchors & filter shortcuts**: `MapleAdvisory`'s prompt named `C-0142`, `ENG-2026-0142`, `INV-2026-0141` and hinted `"go by the expense side's current versions"`, while `list_billable_expenses(current_only=True)` + `list_time_entries(approval_status="APPROVED", billing_state="UNBILLED")` collapsed discovery into 2 filter calls.
  3. **Contrast variation qualification gap on rich tasks**: `MapleAdvisory` (6 checks) failed qualification only because `ContrastAgent` didn't produce an executable variation for `stale_draft_retired/repair_then_issue`.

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
   export GEN_MAX_TOKENS_CAP="65536"
   export GEN_EFFORT_CAP="high"
   export GEN_IDLE_TIMEOUT="180"
   export GEN_REQUEST_TIMEOUT="300"
   export LITELLM_LOG="ERROR"
   export OPENAI_AGENTS_DISABLE_TRACING="1"

   .venv/bin/python scripts/gen/run_gen.py \
     --ecosystem FrostRidgeDeicing \
     --num-batches 1 --concurrency 1 --max-phases 1 --seed 105 \
     --no-enable-envs-extension --no-evolve \
     --difficulty-tier hard \
     --p1-propose-compaction --p1-tiered-routing \
     --p1-audit-mode always --p1-blind-collision-samples 2 \
     --batch-timeout 2400 --batch-soft-timeout 1950 \
     --save-folder outputs/prod_hard_run
   ```

---

## Next Steps

1. **Close the true RL difficulty gap (PR 4 candidate)**:
   - Require cross-environment **multi-write** chains (`write_envs >= 2` or `>= 5` substantive writes across `>= 2` distinct write tools) and multi-step arithmetic/policy derivation under `difficulty_tier="hard"`, rather than read-only cross-checks + 3 single-env writes.
   - Use `BlindSolver` pass-rate signal (`consensus_count == num_samples` on `effort=none`) to trigger difficulty escalation or reject trivially solvable tasks before investing in `GradeAgent`.
2. **Improve `ContrastAgent` variation reliability on 5–6 check Hard tasks**: diagnose why `stale_draft_retired/repair_then_issue` lacked an executed variation on `MapleAdvisory` so valid 6-check Hard tasks convert to `qualified=1`.
3. **Run a 4–5 ecosystem Hard-mode batch on HPC4 `tmux`** to measure end-to-end `valid`, `qualified`, and `BlindSolver` pass-rate distributions across ecosystems.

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
- **HPC4 effort & max_tokens**: HPC4 rejects `reasoning_effort="medium"` with `HTTP 400`; keep `GEN_MODEL="deepseek-hpc4"` and `GEN_MAX_TOKENS_CAP="65536"` when `GEN_EFFORT_CAP="high"`.
- **Test layout & remote hygiene**: Keep all maintained test files directly under `tests/` (no nested subdirs). Always target `fork` (`terr1blec/EnvFactoryv2`), never upstream.
