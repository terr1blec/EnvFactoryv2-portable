# EnvGen Pipeline Audit — 2026-07-11

Audit of two freshly-generated environments (**GreenField**, complex mode; **StripePayments**,
real mode) plus a cost/efficiency analysis of the EnvGen pipeline. Analysis only — no pipeline
code was changed. Findings were produced by three parallel auditors and the load/determinism/
registration claims below were re-verified directly against the code and the run logs.

Artifacts audited:
- `envs/research/{GreenField,StripePayments}.md`, `envs/sketches/*.json`, `envs/tools/*.py`
- `log/EnvGen/20260711_122014_GreenField.json`, `log/EnvGen/20260711_122352_StripePayments.json`
- Orchestrator `src/gen/env_gen/__init__.py`, retry `src/utils/decorator.py`

---

## 1. Bottom line

The pipeline is **still problematic**, and neither new env is ship-quality. Every failure traces
to one component — the **ValidateAgent** — which is simultaneously (a) unreliable on the semantic
checks that matter, (b) responsible for ~71% of token cost, and (c) carrying a bug that silently
ships broken envs. The earlier determinism/load hardening held: both envs load, instantiate,
round-trip, and are deterministic (the static gate works). The remaining gaps are **semantic
validation** and **cost**, which turn out to be the same problem.

**Immediate risk:** `StripePayments` was force-shipped by a `MaxTurnsExceeded` retry and is now a
**live registered environment** in `configs/environment_config_v1.json` (`mode: real`) despite a
broken core payment path. Consider unregistering/regenerating it before it's used for rollouts.

---

## 2. GreenField (complex) — verdict: MINOR-ISSUES

Loads, instantiates `TOOL_CLASS({})`, round-trips, deterministic (RNG seeded from state via
`_rand` at `GreenField.py:208-217`), solvable from `config={}`, no dead-lock. Ships two **major**
exploit-resistance defects that undercut complex-mode integrity:

| # | Sev | Issue | Evidence |
|---|-----|-------|----------|
| G1 | **major** | **Free numeric-gradient oracle.** `_yield_label` returns `f"{value:.1f} (good)"` — the exact composite `yield_multiplier` to 0.1 — surfaced by the free/unlimited `examine_farm` and `examine_plot`. Enables hill-climbing (apply lime → re-examine free → read exact delta), bypassing the intended paid `soil_sample`/harvest discovery loop. Sketch intended a *qualitative* label. | `GreenField.py:497-506`, exposed at `:473`, `:542` |
| G2 | **major** | **Double revenue.** `harvest_plot` credits `treasury += revenue` *and* adds the yield to `inventory`; `sell_crop` then credits `treasury` again for that same produce. A naive plant→harvest→sell loop maximizes treasury without engaging hidden mechanics. Spec-inherited from the sketch (harvest both pays and stocks inventory). | harvest `:760-761` + `:835`; sell `:1095-1096` |
| G3 | minor | **Premature maturity.** `_determine_growth_stage` returns `"mature"` at `progress >= 0.75`; `harvest_plot` gates only on `"mature"`, so crops are harvestable at ~75% of `growth_days` while `days_until_harvest` still shows >0. Cosmetic/short-season. | `:368-380` |
| G4 | minor | **Free log leaks mechanic events.** `get_farm_log` (free/unlimited) surfaces mechanic-revealing entries, e.g. "benefits from legume nitrogen carry-over," softening the intended inference cost. `withered` growth stage is declared but unreachable (winter die-off sets `status="fallow"` directly). | `:1148-1158`, `:617`, `:981-994` |

Positives: hidden crop traits are genuinely protected — `examine_crop` returns only public fields;
traits live in module-level `CROP_CATALOGUE`, absent from `config.model_dump()`.

**ValidateAgent verdict on GreenField:** single iteration, `<decision>true</decision>`, ~30 items
all PASS — and it **affirmatively mis-certified the two defects above.** On G1 it wrote
"yield_multiplier is a qualitative string label … *not numeric* … no free gradient oracle," quoting
a string that literally contains the number. G2 was missed entirely (it treated harvest-credit +
inventory-sell as the intended flow). It correctly flagged only the harmless unreachable-`withered`
discrepancy.

---

## 3. StripePayments (real) — verdict: NON-CONVERGENT-AND-BROKEN

Loads and instantiates cleanly (29 tools register; determinism + config round-trip verified — the
V1 attempt-count round-trip fix via `confirmation_attempts_map` at `:318` is correct). But it **never
genuinely converged** and ships a functional regression.

| # | Sev | Issue | Evidence |
|---|-----|-------|----------|
| S1 | **high** | **One-time payments completely broken.** A fresh PaymentMethod has `customer=None` by design (`:785`), but confirm rejects any `pm.customer is None` as "detached." So `create_payment_intent(confirm=True, payment_method=<fresh pm>)` — the report's flagship "create + confirm in one call" — always fails. Only customer+attach+PI-with-customer works. | `:541-545` |
| S2 | **high** | **Attempt counter increments before PM validation**, so PM-validation errors auto-cancel the PI. Counter bumped at `:524` before PM checks at `:535-553`; 3 wrong-customer/detached/missing PM calls drive the PI to `canceled` on the 4th. Real Stripe never cancels a PI over rejected-PM validation errors. | `:524-532` |
| S3 | med | **Fabricated "auto-cancel after 3 confirmations."** Genuine card declines cancel the PI after `MAX_CONFIRMATION_ATTEMPTS=3`; real Stripe leaves a declined PI in `requires_payment_method` indefinitely and retryable. The **research report invented** this rule; the code hardcodes 3 and raises `402` while setting `canceled`. | `:75`, `:525-532` |
| S4 | med | **Dispute tools lack state preconditions.** `close_dispute` sets `status="lost"` unconditionally; `update_dispute(submit=True)` then resurrects it `lost → under_review`. Sketch documents a `400`; none enforced. | `:1704-1716`, `:1643-1648` |
| S5 | low | Dispute default status mismatch: report/sketch `warning_needs_response` vs model/code `needs_response`. | `:275`, `:1583` |
| S6 | low | Large parts of documented state machines unreachable: PI `requires_confirmation`/`processing` (confirmation_method hardcoded `"automatic"` at `:929`, not a param); dispute `won`/`prevented`/`warning_*`. | `:929` |
| S7 | low | `capture_charge`, `update_dispute`, `close_dispute` don't advance `current_time`, breaking the T1 "every call advances the clock" invariant. | `:1343`, `:1613`, `:1704` |

### Why it never converged (the important part)

Not oscillation, not one unfixed defect — the ValidateAgent was **making real progress** each round
(6 issues → 1 → 2, different feedback each time). The fatal cause is that the **final validation ran
out of its 25-turn budget**, compounded by an over-correction the truncated check never caught:

- The 29-tool / 6-entity / large-state-machine surface is too big to test in one 25-turn agent
  budget. The 4th ValidateAgent invocation burned turns debugging its *own* test scaffolding, then
  hit `MaxTurnsExceeded`.
- The shipped regression (S1) came from the CodeAgent applying **iter-2 feedback verbatim**: *"add a
  check: `if pm.customer is None: raise ValueError('…detached…')` — regardless of whether the PI has
  a customer."* That fix for a narrow detached-PM edge case now rejects every never-attached PM.
- Because the follow-up validation MaxTurns'd and was rubber-stamped (see §4), the regression shipped
  unvalidated.

---

## 4. Systemic pipeline problems

### P1 — LLM semantic checks are unreliable, even affirmatively wrong

The adversarial checklist (X1–X4 for complex) *exists* and still rubber-stamped a live gradient
oracle (G1) and a double-pay bug (G2). Prompt-level adversarial instructions alone are not catching
exploit surface — the model will read a number-containing string and assert it is "not numeric."

### P2 — `MaxTurnsExceeded` → retry → rubber-stamp ships broken envs (VERIFIED)

`validate()` is wrapped by `@retry("validate_agent")` (`src/utils/decorator.py:17-49`). Trace:

1. `Runner.run(..., max_turns=self.config.max_agent_turns)` at `__init__.py:264` raises
   `MaxTurnsExceeded` **before** `close_session` at `__init__.py:280` — so the validate session
   keeps its poisoned 25-turn transcript.
2. `@retry`'s `except Exception` (`decorator.py:39-46`) sets the validate agent's own prompt to
   `"⚠️ Error attempt: MaxTurnsExceeded(...). Please retry...\n"` and loops.
3. The retry re-enters `validate()`: `get_prompt(...)` now returns that error string (not `None`), so
   the **full checklist prompt is not rebuilt** (`__init__.py:257`); the agent resumes the poisoned
   session with only "please retry" and emits `<decision>true</decision>` in ~5 steps.
4. `output_json["decision"]` is truthy → `next_state = Terminated` (`:276-277`) →
   `terminate(success=True)` → **env registered** (`:308-325`).

Confirmed end-to-end: the terminal log shows `📒 Registered StripePayments`, and the env is present
in `configs/environment_config_v1.json`. This path silently ships and registers a **never-validated**
env whenever validation exceeds the turn budget. *(One auditor claimed StripePayments was "never
registered" — that is incorrect; ground truth is the terminal log + config.)*

### P3 — Cost is dominated by the same agent

From the StripePayments run (`log/EnvGen/20260711_122352_StripePayments.json`), total ≈ **2.99M
prompt + 218K completion tokens**:

| Agent | Prompt tokens | Share |
|-------|--------------:|------:|
| ValidateAgent (4 invocations, 21/13/11/5 steps) | 2,129,579 | **71.3%** |
| CodeAgent (4) | 508,650 | 17.0% |
| ResearchAgent (1, 7 steps) | 337,920 | 11.3% |
| DraftAgent (1) | 9,802 | 0.3% |

Drivers:
- **Quadratic re-send.** The OpenAI Agents SDK re-sends the full running conversation each turn. In
  validate inv0, the stable prefix (system 1,954 + code+guidelines ≈ 17,660 ≈ **19.6K tok**) is
  re-billed on all 21 steps ≈ **412K tok ≈ 55% of that one invocation**. New per-step content
  (a ~3K test script + ~150 reasoning tok) is tiny by comparison.
- **Full checklist every cycle.** `validate()` closes its session each accepted cycle (`:280`) and
  rebuilds the entire ~20-item checklist; a one-line code fix triggers a full 11–21-step re-audit.
- **CodeAgent session never reset** → its prompt climbs 68K → 111K → 147K → 182K across cycles.
- **Non-convergence tax.** GreenField converged on the first validate (5 steps) → whole run ≈ 1.17M
  tok. StripePayments ran 4 Code↔Validate cycles → ≈ 3.2M tok for a **broken, non-accepted** result
  (~3× cost, zero usable output). Failed `Runner.run` attempts (the MaxTurns one) are not logged, so
  the true total is an undercount.
- **Research is a secondary sink**: `extract` returns up to ~12.5K tok/call, re-sent every step
  (research per-step prompt 48K–68K).

---

## 5. Recommended fixes (correctness + cost overlap heavily)

Ranked by impact ÷ effort. The correctness-critical items and the biggest cost levers are largely
the same edits.

| # | Fix | Where | Fixes | Effort | Risk |
|---|-----|-------|-------|--------|------|
| 1 | **Treat `MaxTurnsExceeded` as a hard fail, not a retry.** Catch it in `validate()` (or special-case it in `@retry`) → `decision=false` + feedback "validation incomplete," route to Code or abort. Never resume the poisoned session; never terminate as success. | `__init__.py:264-281`, `decorator.py:36-46` | P2 (ships-broken bug) + hidden re-run cost | Low | Low |
| 2 | **Non-LLM smoke harness at the code gate** (plan's Fix B): runtime importlib load, `validate_server`, `TOOL_CLASS({})`, config round-trip, init/no-arg determinism — before the LLM runs. | new `src/gen/env_gen/smoke.py`; gate in `code()` | Removes 6–8 mechanical items + write/execute turns from every validate; more reliable than LLM | Med | Low |
| 3 | **Cap validate tool budget + lower `max_agent_turns` (25→~10)**; force one comprehensive test script then ≤2–3 executes. Inv0 did 10 `write_test` + 10 `execute_test` despite "keep scripts few." | `__init__.py:264-266`, `run_envgen.py:26`, validate prompt workflow | The quadratic step-count driver | Low | Med |
| 4 | **Incremental re-validation.** On cycles 2+, re-check only previously-FAILED items + a cheap regression smoke, not the full ~20-item checklist. | `__init__.py:256-261/280`, `prompts.py` Mandatory Checklist | Single biggest token lever (~−1.0–1.3M/run) | Med | Med |
| 5 | **Reset CodeAgent session each cycle** (feedback already passed explicitly via `set_prompt`). | `code()` `__init__.py:214-243` | Stops 68K→182K climb (~−375K/run) | Low | Med |
| 6 | **Dedicated adversarial exploit pass** — a separate focused step: "reach the objective *without* the mechanic / find a free gradient / read the answer from `model_dump()`." | validate flow / prompts | P1 (GreenField-class mis-certification) | Med | Med |
| 7 | **Cap/trim research tool outputs** (`extract` re-sent every step); drop raw tool outputs from history after the report is written. | `agent_tools.py extract`, research re-feed | ~−150–250K/run | Low | Low–Med |
| 8 | **Fix `@retry` for long agents / add structured-output validation.** On MaxTurns, reset session before any retry; missing `<checklist>`/`<decision>` tags currently trigger a full re-run. | `decorator.py:36-46`, `__init__.py` validate | Removes hidden unlogged full-agent re-runs + reformat retries | Low | Low |
| 9 | **Verify prefix (prompt) caching** for the stable system+code block. DeepSeek auto-caches identical prefixes; confirm LiteLLM passes it through. Latency win regardless (~29 min run). | model/settings | Mostly latency + non-DeepSeek cost | Low | Low |

**Fastest high-value cluster:** #1 + #2 + #3 (all low/med, stop shipping broken envs and cut the
step-count driver), then #4 for the biggest single token cut.

---

## 6. Relation to the existing plan (`docs/EnvGen_pipeline_fix_plan.md`)

The plan already covers the smoke harness (Fix B ≈ #2), correct runtime-aligned code-gate (Fix A),
mode-aware adversarial validate prompts (Fix C ≈ #6), and stronger guidelines (Fix D). This audit
**adds two things the plan does not**:
- **P2 / fix #1** — the `MaxTurnsExceeded` rubber-stamp bug (net-new; the scariest because it's
  silent and already registered a broken env).
- **The cost workstream** (#3–#5, #7–#9) — explicitly out of scope in the plan but now first-class.

And it provides **evidence that adversarial *prompts alone* are insufficient** (X1–X4 existed and
still passed G1/G2), motivating the dedicated adversarial pass (#6) over prompt tweaks.

---

## 7. Corrections / caveats

- StripePayments **is** registered (verified in config); the "never registered" claim from one
  auditor is wrong.
- G2 (double revenue) and S3 (fabricated auto-cancel) are partly **upstream** defects: G2 is baked
  into the sketch, S3 into the research report — fixing them fully requires Draft/Research hardening,
  not just a CodeAgent patch.
- Token totals exclude failed `Runner.run` attempts (not logged), so real cost is somewhat higher
  than the numbers above.
