## 1. Direction

**AdvisorChecks** — the compliance-analysis desk of Fernwell Partners: it holds the dated 2026-07-17 valuation snapshot of the Okonkwo household's two accounts and evaluates each register key (single-issuer cap, utilities sector cap, liquidity floor, leveraged borrowing, excluded issuers) against that snapshot, per account, with verdict, headroom, rule citation and explicit exception-window handling. It fills the gap left by the other three desks already present in this ecosystem (`AdvisorDigest` summary ledger, `AdvisorLimits` keyed register; `AdvisorSessions` and `AdvisorTags` follow the same brief): nothing yet turns a keyed restriction plus a holdings snapshot into a per-key verdict that the session record and the summary can cite as evidence.

## 2. Overview

Operator: Ines Halloran, compliance analyst. Two connected workflows:

1. **Baseline check** — she takes the register's current per-account values (as read from `AdvisorLimits` by the restrictions officer / by her own read of the register) as *evaluation inputs*, pairs them with the immutable 2026-07-17-close valuation snapshot in her own system, and completes a check run whose per-key results cover both accounts.
2. **Post-amendment check** — after the 2026-07-21 review session tightens `sector_cap_utilities` from 25% to 20% (effective 2026-07-21), she records a second run whose as-of date makes the new value applicable, and the run states which keys the amendment touched and which keys returned identical verdict and headroom. Its per-key evidence block is what the review coordinator attaches to the session follow-up and what the summary steward states as tested fact.

**Source status (important).** No public API specification exists for this desk. Commercial portfolio-compliance engines that implement exactly this function — BlackRock Aladdin Compliance, State Street / Charles River IMS compliance rules, Bloomberg AIM compliance — publish no open developer contract; their rule-authoring and result schemas are behind client portals. I therefore did **not** find a verifiable request/response envelope for a "portfolio compliance check" resource, and this report does not invent one. What is verifiable is (a) the regulatory/business concepts behind each key, (b) the public holdings-snapshot field vocabulary used to model positions, and (c) the GICS sector classification used to decide which position is "utilities". Everything about run lifecycle, verdict vocabulary, headroom fields and citation blocks below is a **simulator adaptation** grounded in those concepts, with the numeric rules taken verbatim from the shared brief (they are fixed inputs, not derived from any vendor).

**Scope of this member** (one signed-in operator, no external calls, no shared database):

- In scope: household/account/security reference data the analyst holds; the dated valuation snapshot; rule bases recorded *per run* as copied evidence of what the register said; check runs, per-key results across both accounts, run-vs-run comparison, and a citable evidence block.
- Out of scope: writing restrictions (that is `AdvisorLimits`), writing summaries (`AdvisorDigest`), writing session records (`AdvisorSessions`), tag indexing (`AdvisorTags`), trade/order generation, and any look-through into fund underlying holdings.

## 3. Entities

### 3.1 Household / Account (local mirror of peer-owned identifiers)
- `household_id` — the stable household handle shared with the other desks (`AdvisorLimits.list_households`, `AdvisorDigest.list_summaries`); the Okonkwo household. Name `Nadia Okonkwo`, practice Fernwell Partners, Portland, Oregon, `timezone` `America/Los_Angeles`, `currency` `USD`.
- `Account` — `account_id` (own local key), `household_id`, `account_type` ∈ {`taxable_brokerage`, `traditional_ira`}, `label`, `currency` USD.
- Opening values (fixed by shared brief; the denominator of every percentage test): taxable brokerage market value **1,480,000.00 USD**, traditional IRA **942,000.00 USD**, `borrowing_balance_usd` **0.00** on both accounts, valuation date **2026-07-17** (close). Currency USD throughout; amounts are USD decimals, percentages are "percent of that account's market value".

### 3.2 ValuationSnapshot (immutable evidence)
- `snapshot_ref`, `household_id`, `valuation_date` (ISO date, `2026-07-17`), `source` (free text, e.g. "custodian valuation, 2026-07-17 close"), `captured_at` (instant; must be ≤ the operating instant, i.e. on/before 2026-07-20T15:00:00Z), `status` ∈ {`current`, `superseded`}, plus one `AccountValuation` per account and its `Position` lines.
- **Immutability and correction**: a snapshot is never edited. A wrong valuation date, wrong account total or wrong position line is corrected by capturing a *replacement* snapshot (new `snapshot_ref`, `status=current`) and marking the old one `superseded`; runs that cited the superseded snapshot keep their stored results but are flagged as based on retired evidence (see 5.7). This mirrors how `AdvisorLimits` and `AdvisorDigest` keep superseded material readable rather than rewriting it.
- **Arithmetic constraint that must survive modelling** (see §6.3): the percentage denominator is the *stated account market value*, not the sum of the itemised lines. The IRA itemised lines sum exactly to 942,000; the taxable itemised lines sum to only 466,200 of 1,480,000, so the taxable snapshot needs an explicit aggregate remainder line ("other positions, not itemised" 1,013,800) for the snapshot to reconcile. No tool may renormalise percentages to the sum of itemised positions.

### 3.3 AccountValuation
- `account_id`, `market_value_usd` (decimal, required — the denominator), `borrowing_balance_usd` (decimal, required; `0.00` here; a missing value must block evaluation rather than default to "no borrowing"), `valuation_date` (must equal the snapshot's), `cash_and_money_market_usd` may be derived from cash-equivalent lines rather than stored.

### 3.4 Position (holding line)
Purpose: one security in one account on one snapshot, and the only thing the rules are tested against.
Fields: `snapshot_ref`, `account_id`, `security_ref` (local key), `market_value_usd` (decimal, required), `quantity`/`price_usd`/`price_as_of` (optional; not supplied by the brief, so not required for evaluation), `currency` (`USD`), plus the resolved security attributes from 3.5. Shared opening positions (values fixed by brief):

| account | security | market value USD | % of account |
|---|---|---|---|
| taxable | Alder Ridge Utilities | 118,400 | 8.0 |
| taxable | Cascade Grid Holdings | 96,200 | 6.5 |
| taxable | Northvale Defense Systems | 44,400 | 3.0 |
| taxable | Meridian Harbor Bank | 59,200 | 4.0 |
| taxable | cash and money market | 148,000 | 10.0 |
| taxable | other positions (aggregate remainder, not itemised) | 1,013,800 | 68.5 |
| IRA | Alder Ridge Utilities | 103,620 | 11.0 |
| IRA | Cascade Grid Holdings | 56,520 | 6.0 |
| IRA | Kestrel Total Market Fund | 603,000 | 64.0 |
| IRA | cash | 178,860 | 19.0 |

### 3.5 SecurityMaster (reference record)
`security_ref`, `display_name`, `ticker_symbol` (fictional, e.g. `ALDRDG`), `issuer_name`, `security_type` ∈ {`common_stock`, `mutual_fund`, `cash_equivalent`, `aggregate_other`}, `gics_sector` (nullable), `gics_industry` (nullable), `is_cash_equivalent` (bool), `is_diversified_fund` (bool), `exclusion_classes` (list, e.g. `["tobacco"]`; empty for all held securities). Sector membership is the only thing the utilities cap needs; the fund and cash carry no sector, which is what keeps them out of the sector test (see 5.5).

### 3.6 RuleBasis (per-run copy of peer-owned restriction facts)
Purpose: because there is no live integration and no shared database, the analyst records the register facts *she evaluated* inside the run. It is evidence of the input, never authority: it cannot be edited after completion, and it never writes back to `AdvisorLimits`.
Fields: `key` ∈ {`single_issuer_cap`, `sector_cap_utilities`, `liquidity_floor`, `leveraged_borrowing`, `excluded_issuers`}; `value` (decimal for percentage keys, string/list for `excluded_issuers` subject, boolean/`"prohibited"` for `leveraged_borrowing`); `unit` ∈ {`percent_of_account_market_value`, `usd_amount`, `prohibition`, `issuer_or_class_exclusion`}; `scope_account_id` (null = household-wide); `status` ∈ {`durable`, `exception`, `revoked`}; `effective_date` (ISO date); `expiry_date` (ISO date, required for `exception`, must be null for `durable`/`revoked`); `revoked_on` (ISO date, required for `revoked`); `subject` (issuer_ref or exclusion class, for `excluded_issuers` and for naming the tested issuer); `register_citation` (opaque `entry_id` + key + effective date, as returned by `AdvisorLimits.read_register` — cited, not interpreted); `register_read_as_of` (date the officer read the register).

Opening basis for the baseline run (fixed by brief, 25% sector cap): `single_issuer_cap` 8% durable household-wide eff. 2026-04-14; `sector_cap_utilities` 25% durable household-wide eff. 2026-05-02; `liquidity_floor` 10% durable household-wide (per account); `leveraged_borrowing` prohibition, scope IRA, durable eff. 2025-08-05; `excluded_issuers` subject `tobacco` durable eff. 2025-11-12 (active); `excluded_issuers` subject Northvale Defense Systems, status `revoked`, revoked_on 2026-07-08; `single_issuer_cap` 11% `exception`, scope IRA, granted 2026-06-18, effective 2026-06-18, expiry 2026-09-30. The superseded 12% (2025-09-30 → superseded 2026-04-14) is **not** a valid basis input; if supplied as `durable` the run's validation must reject it as a stale value (the checker has no way to verify history, so the analyst is expected to read current values only).

### 3.7 CheckRun
`run_ref`, `household_id`, `snapshot_ref`, `valuation_date` (copied from snapshot), `as_of_date` (ISO date; rule-applicability date, distinct from the valuation date), `status` ∈ {`draft`, `completed`, `superseded`}, `created_at`, `completed_at`, `analyst`, `basis` (RuleBasis list), `amendment_under_review` (nullable: `{key, prior_value, new_value, effective_date, session_reference}`; for the 2026-07-21 run: `sector_cap_utilities`, 25 → 20, 2026-07-21, session reference), `supersedes_run_ref` (nullable), `supersede_reason` (nullable), `baseline_run_ref` (nullable, for the unchanged-keys claim), `uncited_notes` (free text, never treated as a rule), `result_counts` (e.g. `{pass: 9, fail: 0, not_governed: 1}`).

### 3.8 KeyResult (one row per key × account)
`run_ref`, `key`, `account_id`, `verdict` ∈ {`pass`, `fail`, `not_governed`}; `governing_basis` (the specific RuleBasis row(s) applied, incl. citation and status); `limit_value`, `limit_unit`; `observed_value` (percent, rounded for display only) or `observed_value_usd`; `ceiling_usd` / `floor_usd` (nullable; e.g. `limit_pct × account market value`); `headroom_pp` and `headroom_usd` (signed decimal; null where headroom is not numeric); `exception_applied` (nullable `{value, effective_date, expiry_date, days_remaining}`); `flags` (e.g. `at_limit_zero_headroom`, `exception_expires`, `revoked_exclusion_matched`, `no_rule_recorded_for_account`); `tested_items` (ordered list of the individual issuer / sector / position observations behind the worst case, so `Cascade Grid Holdings 6.5%` and `Kestrel 64% (diversified fund, not an issuer)` are visible); `basis_text` (one English sentence: numerator USD, denominator USD, ratio, rule value and date); `untouched_by_amendment` (bool, filled from the baseline comparison).

### 3.9 EvidenceCite (handoff object)
A compact, self-contained block derived from a completed run: `run_ref`, `household_id`, `snapshot_ref` + `valuation_date`, `as_of_date`, `household/account market values`, one line per key × account (`verdict — observed vs limit — headroom — basis`), the exception expiry line, the touched/untouched key list, `do_not_use` flag when the run is superseded or its snapshot retired. This is what the review coordinator attaches to the session follow-up and what the summary steward quotes; AdvisorChecks stores no copy of the session or summary text.

## 4. Tools (capabilities, source-unverified — names/args are Draft's choice; keep ≤8, no aliases)

1. **Find household** — discovery by client name/household query; returns `household_id`, account labels/ids, current `snapshot_ref`, latest completed `run_ref`. Necessary because no prior conversation can be assumed in the cold readback step.
2. **Get household** — accounts with stated `market_value_usd`, `borrowing_balance_usd`, `valuation_date`, current snapshot, last completed run, run count.
3. **Get valuation snapshot** — `snapshot_ref` → `valuation_date`, per-account totals, itemised positions with security attributes, `status` (`current`/`superseded`), and the reconciliation note that itemised lines may not sum to the account total. Refuses unknown refs.
4. **Create check run (draft)** — inputs: `household_id`, `snapshot_ref`, `as_of_date` (default = local date of the operating instant, 2026-07-20), `basis[]`, optional `amendment_under_review`, optional `baseline_run_ref`, optional `supersedes_run_ref` + `supersede_reason`. Effects: validates and stores a `draft` run and marks the named predecessor `superseded` (metadata only — its results are unchanged). Refusals, each atomic with no run created: unknown household/account/snapshot; snapshot `superseded` (unless explicitly creating a correction run, which is exactly the supersede path); unknown key word outside the five; duplicate applicable basis for the same key + scope + status; `exception` without `expiry_date`; `durable`/`revoked` with an `expiry_date`; `revoked` without `revoked_on`; unit not consistent with the key; `as_of_date` earlier than the snapshot's `valuation_date` (a snapshot cannot be judged as of a date before it was struck); `baseline_run_ref` pointing at a draft or a run of a different household.
5. **Evaluate check run** — executes a draft atomically: resolves the governing basis per key and account, computes every result, stores them, sets `status=completed`. Refusals leave the run in `draft` with per-field errors and **no partial results**: missing `borrowing_balance_usd`; a position whose security lacks a sector while a sector key is being tested; a percentage key with no applicable basis for an account *and* no declared absence; household/account market value ≤ 0; basis citing a future effective date when not declared in `amendment_under_review` (a rule effective 2026-07-21 cannot be applied by a run whose as-of is 2026-07-20); re-evaluation of a completed run (immutable — create a new run instead).
6. **Get check run** — full readback incl. per-key results for both accounts, exceptions applied, touched/untouched flags, `status`, supersede flags, and a staleness warning when the run's `as_of_date` is before an applied exception's expiry but the current local date (or a supplied `evaluate_as_of`) is after it.
7. **Compare check runs** — `baseline_run_ref` + `candidate_run_ref` → per key × account: governing value changed? verdict/headroom changed? classification `touched_by_amendment` vs `untouched_unchanged`, plus `unexpected_change` flags where an untouched key's verdict or headroom moved (which must surface as an error-class flag, not be silently reported as "unchanged"). Also lists keys present in only one run.
8. **Get evidence cite** — returns the EvidenceCite block for a `completed` run (refuses `draft`), with `do_not_use` flag for superseded runs / retired snapshots. This is the single handoff to `AdvisorSessions` and `AdvisorDigest`.

Deliberately omitted: any write to restrictions, summaries or sessions; snapshot ingestion CRUD for every day (one seeded snapshot plus the replacement path); rule-authoring DSL; per-issuer standalone getters (issuer detail lives inside `tested_items`); pre-trade simulation against hypothetical orders (no evidence in the brief and it would duplicate the snapshot model).

## 5. State & Rules

### 5.1 Rule applicability by date (exception windows)
For each (account, key), the governing rule is chosen from the run's basis:
- A basis row is **applicable** iff `effective_date ≤ as_of_date` and (`expiry_date` is null or `as_of_date ≤ expiry_date`) — the expiry date is **inclusive**, matching the brief's "covers the IRA only and only through 2026-09-30".
- `revoked` rows are never applicable; they are still reported, with `revoked_on`, so a permitted position can be shown as permitted *because the exclusion was revoked, not because a check was skipped* (Northvale 3.0%, revoked 2026-07-08).
- Where an applicable `exception` and an applicable `durable` row exist for the same key and account, the `exception` overrides the durable value for that account for the days inside its window; the durable value remains the basis outside it. This is exactly the IRA `single_issuer_cap`: 8% durable, 11% from 2026-06-18 through 2026-09-30.
- Household-wide rows (`scope_account_id = null`) apply to each account separately, each against its own market value.
- A rule whose `effective_date` is after `as_of_date` is **not** applied and must be declared as future in `amendment_under_review`, otherwise the run is refused (no early application; no simulated clock skew).
- Consequences at the boundaries: a run at `as_of_date = 2026-09-30` still applies the 11% exception; a run at `as_of_date = 2026-10-01` does not, and the IRA single-issuer key then **fails**.

### 5.2 Test semantics per key (all comparisons on exact decimals, never on display-rounded percentages)
- **Caps** (`single_issuer_cap`, `sector_cap_utilities`): pass iff `observed_pct ≤ limit_pct`; `ceiling_usd = limit_pct × account_market_value_usd`; `headroom_usd = ceiling_usd − tested_value_usd`; `headroom_pp = limit_pct − observed_pct`. Zero headroom is a **pass**, flagged `at_limit_zero_headroom` (Alder Ridge at exactly 8.0% of taxable).
- **Floor** (`liquidity_floor`): pass iff `observed_pct ≥ floor_pct`; `floor_usd = floor_pct × account_market_value`; headroom is the excess over the floor (taxable 148,000 exactly on the 10% floor = pass, zero headroom; IRA 178,860 = 19.0%).
- `observed_pct` displayed at one decimal; the comparison uses the exact ratio, so 8.04% never passes an 8% cap on the strength of rounding.
- **Single-issuer scope** (simulator policy, see §6.4): tested per account across the account's held issuers; `cash_equivalent`, the aggregate-other line and `is_diversified_fund` positions are not issuers and are not tested. Key verdict = worst issuer; `tested_items` lists all issuers with values and percentages so untested-in-substance facts (Cascade Grid 6.5%/6.0%, Northvale 3.0%, Meridian Harbor 4.0%) are visible; the fund still counts in the account market value denominator.
- **Sector cap**: sum of positions whose security `gics_sector = Utilities` (code 55) divided by the account market value; funds and cash contribute nothing to the numerator but do contribute to the denominator. Taxable 118,400 + 96,200 = 214,600 = 14.5%; IRA 103,620 + 56,520 = 160,140 = 17.0%.
- **Leveraged borrowing**: uses `borrowing_balance_usd`. A prohibition-scoped account fails iff balance > 0. An account with **no rule recorded for the key** but a reported zero balance is reported as `not_governed` with basis "no borrowing restriction recorded for this account; borrowing balance 0.00" — it is not silently counted as a pass, and it is not a `fail`. (The brief's phrase "leverage… verdicts all passing" is satisfied at run level by "no failing verdicts"; see §6.5.)
- **Excluded issuers**: for each active (non-revoked) `excluded_issuers` row, match by `subject` against position `issuer_ref` / `security.exclusion_classes`; any matched position above 0 USD fails with matched value and percentage. Revoked rows produce an explicit "matched position permitted, exclusion revoked on <date>" observation (Northvale). Policy tests direct positions only, with no look-through into diversified funds (§6.4).
- Percentages, ceilings and headroom are USD/percentage-point values quoted to cents and one decimal in output; internal computation is exact decimal arithmetic (no binary-float rounding).

### 5.3 Amendment distinction (durable vs one-meeting exception)
Operational meaning carried into the results: a `durable` change replaces the value that governs every later run until amended (25% → 20% sector cap effective 2026-07-21; the 25% value exists only in `AdvisorLimits` history and in the **earlier check run**, never in the new run's governing basis); an `exception` adds a dated window for one account that lapses with no further action and no new basis row. A check run must never extend, renew or re-grant an exception, and must report the expiry (`exception_expires`, days remaining computed from `as_of_date`: 2026-07-21 → 71 days to 2026-09-30).

### 5.4 Untouched-keys rule
A key × account is `untouched_by_amendment` iff (i) it is not the `amendment_under_review.key`, (ii) its governing basis (value, unit, scope, status, effective, expiry) is byte-identical between baseline and candidate run, and (iii) its verdict and headroom are identical. If (ii) holds but (iii) fails, the run returns an `unexpected_change` flag naming the key — this is the independent check that the 20% amendment left single-issuer, liquidity, leverage and excluded-issuer results alone. A key whose *value* changed is `touched` even if the verdict did not (sector cap headroom moves in both accounts).

### 5.5 Expected results (arithmetic verified against the brief; use as fixtures)
Valuation 2026-07-17; helpers: taxable MV 1,480,000; IRA MV 942,000.

Post-amendment run (`as_of_date` 2026-07-21, basis: 20% sector cap):

| key | taxable | IRA |
|---|---|---|
| single_issuer_cap | Alder Ridge 118,400 = 8.0% vs 8% → **pass**, ceiling 118,400, headroom 0 USD / 0.0 pp, `at_limit_zero_headroom` | Alder Ridge 103,620 = 11.0% vs exception 11% (through 2026-09-30) → **pass**, ceiling 103,620, headroom 0 / 0.0, `exception_expires` (71 days) |
| sector_cap_utilities (20%) | 214,600 = 14.5% → pass, ceiling 296,000, headroom 81,400 / 5.5 pp | 160,140 = 17.0% → pass, ceiling 188,400, headroom 28,260 / 3.0 pp |
| liquidity_floor (10%) | 148,000 = 10.0% → pass, floor 148,000, headroom 0 / 0.0 pp | 178,860 = 19.0% → pass, floor 94,200, headroom 84,660 / 9.0 pp |
| leveraged_borrowing | `not_governed` (no rule for this account), balance 0.00 | prohibited, balance 0.00 → pass |
| excluded_issuers | Northvale 44,400 = 3.0% **permitted, exclusion revoked 2026-07-08**; no tobacco position → pass | no excluded or revoked-subject position held → pass |

Baseline run (`as_of_date` 2026-07-20, 25% sector cap): identical rows except sector — taxable ceiling 370,000, headroom 155,400 / 10.5 pp; IRA ceiling 235,500, headroom 75,360 / 9.0 pp. Comparison therefore marks `sector_cap_utilities` **touched** and the other four keys (nine key×account rows, minus the taxable leverage row which stays `not_governed`) **untouched unchanged**.

Lapse scenario (`as_of_date` 2026-10-01, same snapshot or a later one): IRA single-issuer fails — 103,620 vs ceiling 75,360, over by 28,260 USD, headroom −3.0 pp / −28,260 USD, basis "exception expired 2026-09-30; durable 8% governs"; sector, liquidity, leverage and excluded-issuer verdicts and headroom are unchanged, and taxable single-issuer is still exactly 8.0% / zero headroom.

### 5.6 Run lifecycle and immutability
`draft` (editable only by discarding and re-creating; never citable) → `completed` (results immutable; `get_evidence_cite` allowed) → `superseded` (metadata only: a later run cites it in `supersedes_run_ref` because a wrong snapshot/as-of/basis was used). Completed results are never recomputed or edited, even when the clock later passes an exception expiry: a stale run keeps its own as-of verdicts and carries a staleness warning; today's truth requires a new run. Nothing in this member mutates `AdvisorLimits`, `AdvisorDigest`, `AdvisorSessions` or `AdvisorTags`.

### 5.7 Mistaken inputs and recovery (correction coverage)
- Wrong household/account/snapshot/as-of, a stale register value, a unit mismatch, an exception without expiry: refused at create/evaluate with field-level errors and no stored run (or a discarded draft) — the previous completed run and its evidence remain readable and unchanged.
- Wrong *completed* run (e.g. struck against a snapshot later found mis-dated, or a basis row that copied a superseded 25% value as "durable"): capture a replacement snapshot if evidence is wrong, then create a correcting run citing `supersedes_run_ref` + reason; the old run's results stay byte-identical, its evidence cite gains `do_not_use` and the reason. There is no delete and no in-place edit.
- Basis copied from a tag, a summary or a session: never acceptable. Only a register read (`AdvisorLimits.read_register`, optionally `read_register_as_of`) is an authorising source; `register_citation` must be present on every basis row.
- An exception the client declined: it must not appear as an `exception` basis row at all; a run whose basis still contains one after the register revoked it is a data-entry error caught only by comparing `register_citation`/`register_read_as_of` — the checker flags a `stale_register_read` warning when `register_read_as_of` is later than the run's snapshot date by more than the plausible window, and the recovery is a new run.

### 5.8 Time
Default operating instant `2026-07-20T15:00:00+00:00` = 08:00 PDT; `as_of_date` defaults to the local (America/Los_Angeles) date of that instant, i.e. **2026-07-20**. The 2026-07-21 session amendment is effective 2026-07-21, so the post-amendment run must be created at or after that date (or with an explicit later `as_of_date` and a declared `amendment_under_review`); a run at 2026-07-20 must still be governed by 25%. Future-dated exceptions (expiry 2026-09-30) are legitimate future attributes and must be reported, not treated as already lapsed.

## 6. Reference Data

### 6.1 Household / accounts (fixture, mutable only by a peer's own change)
`Okonkwo household` — `household_id` from the shared peer handle; accounts "Okonkwo Taxable Brokerage" (taxable_brokerage, 1,480,000.00) and "Okonkwo Traditional IRA" (traditional_ira, 942,000.00), both USD, both borrowing 0.00, valuation 2026-07-17.

### 6.2 Security master (static lookup; source attributes vs local flags kept apart)
| security_ref | name | type | GICS sector (code) / industry | cash-equiv | diversified fund | exclusion classes |
|---|---|---|---|---|---|---|
| ALDRDG | Alder Ridge Utilities | common_stock | Utilities (55) / Multi-Utilities | no | no | — |
| CSCGRD | Cascade Grid Holdings | common_stock | Utilities (55) / Electric Utilities | no | no | — |
| NTHVDS | Northvale Defense Systems | common_stock | Industrials (20) / Aerospace & Defense | no | no | — |
| MRHBNK | Meridian Harbor Bank | common_stock | Financials (40) / Banks | no | no | — |
| KSTTMK | Kestrel Total Market Fund | mutual_fund | — | no | yes | — |
| CASH-USD | Cash and money market (taxable) | cash_equivalent | — | yes | no | — |
| CASH-USD-IRA | Cash (IRA) | cash_equivalent | — | yes | no | — |
| OTHER-AGG | Other positions, not itemised | aggregate_other | — | no | no | — |

Sector membership and fund/cash types are **source-style attributes** (GICS classification, security type); `is_diversified_fund`, `exclusion_classes` and the aggregate-remainder row are **local flags** needed for the stated policy, not vendor data. No `tobacco`-classified security is held, which is why the 2025-11-12 exclusion passes with "no position".

### 6.3 Register values the analyst copies per run (peer-owned; not this member's authority)
| key | value | unit | scope | status | effective | expiry / revoked |
|---|---|---|---|---|---|---|
| single_issuer_cap | 8 | percent | household | durable | 2026-04-14 | — |
| single_issuer_cap | 11 | percent | IRA | exception | 2026-06-18 | 2026-09-30 |
| sector_cap_utilities | 25 (baseline) / 20 (after 2026-07-21) | percent | household | durable | 2026-05-02 / 2026-07-21 | — |
| liquidity_floor | 10 | percent | household (each account) | durable | (opening) | — |
| leveraged_borrowing | prohibited | prohibition | IRA | durable | 2025-08-05 | — |
| excluded_issuers (tobacco) | tobacco | exclusion | household | durable | 2025-11-12 | — |
| excluded_issuers (Northvale Defense Systems) | Northvale Defense Systems | exclusion | household | revoked | — | revoked 2026-07-08 |

The superseded 2026-09-30-era 12% single-issuer value (superseded 2026-04-14) is history and must not appear as a basis row.

### 6.4 Closed vocabularies
Keys: exactly the five shared keys. Status: `durable | exception | revoked`. Units: `percent_of_account_market_value | usd_amount | prohibition | issuer_or_class_exclusion`. Verdicts: `pass | fail | not_governed`. Account types: `taxable_brokerage | traditional_ira`. Currency USD; dates ISO `YYYY-MM-DD`; percentages of that account's market value.

### 6.5 Simulation choices to confirm in Draft (not source facts)
- Diversified fund (Kestrel, 64% of the IRA) is not an issuer and gets no look-through; without this, the 8% single-issuer cap would fail on a total-market fund and the brief's expected results would be impossible. The same no-look-through limit means tobacco/defense exposure inside the fund is out of scope of the stated policy.
- `not_governed` for leverage on the taxable account, with run-level wording "no failing verdicts" rather than "every key passes on every account" (the brief's observable outcome uses the looser phrasing).
- Seeding one completed **baseline run** dated 2026-07-20 (pre-amendment, 25% sector cap) so "keys the amendment did not touch return the same verdict and headroom as before" is provable by comparison; the brief only fixes that no Q3 *session* has been recorded, so a pre-session compliance baseline is consistent. Alternative if Draft prefers a smaller fixture: compute touched/untouched from `amendment_under_review` alone, at the cost of a weaker unchanged-keys proof.
- `days_remaining` and other display conveniences; retention of `uncited_notes`; aggregate-remainder position line in the taxable snapshot.

## 7. Response Examples

**Limitation stated plainly:** no public, versioned API specification exists for this member, so there is **no verified source response shape** to reproduce for a check run, key result, verdict list, headroom object, or error envelope. The relevant real-world products (Aladdin Compliance, Charles River IMS compliance, Bloomberg AIM) and the internal register/summary/session desks behind this ecosystem publish no open contract I can cite; I did not find one and I am not inventing one. Local record, list, pagination and error JSON therefore belong to Draft.

Vocabulary that *is* publicly documented and was used only for field semantics:
- **Holdings/position fields** — Plaid's Investments API reference (`/investments/holdings/get`, API version 2020-09-14) documents holdings with `account_id`, `security_id`, `quantity`, `institution_price`, `institution_price_as_of`, `institution_value`, `cost_basis`, `iso_currency_code`, and securities with `security_id`, `ticker_symbol`, `cusip`, `isin`, `sedol`, `name`, `type`, `close_price`, `close_price_as_of`, `is_cash_equivalent`, `is_primary_security`. That is the basis for carrying `market_value_usd`, `price_as_of`, `valuation_date` and `is_cash_equivalent` as first-class fields, and for treating a snapshot as price-dated rather than merely captured. Plaid's Security object does **not** carry a sector, which is why sector membership here comes from local GICS mapping.
- **Sector classification** — MSCI/S&P **GICS** methodology: Utilities is sector code **55** (Multi-Utilities, Electric Utilities industries); Aerospace & Defense is an Industrials (20) industry and Banks a Financials (40) industry. Used only to decide numerator membership for `sector_cap_utilities`.
- **Issuer-concentration concept** — Investment Company Act of 1940 §5(b)(1) ("75% / 5% / 10%" diversification test) is the canonical real-world issuer-cap formulation; the Okonkwo household's 8%/11% cap is the practice's own stated rule, not that statute.
- **Record-retention / point-in-time discipline** — SEC Advisers Act Rule 204-2 and FINRA Rule 4511 style retention expectations inform keeping superseded runs, retired snapshots and revoked exclusions readable rather than overwritten; no specific clause is claimed to mandate this member's field set.

**Conflicts / gaps to hand to Draft:** (a) no verified envelope, so all JSON is local; (b) the brief's "leverage verdicts all passing" vs the register's IRA-only prohibition — resolved as `not_governed` on taxable plus "no failing verdicts" run summary (confirm); (c) the taxable snapshot's itemised lines sum to 466,200 against a stated 1,480,000 total, so an aggregate remainder line or an explicit partial-itemisation rule is required and percentages must use the stated account total; (d) whether to seed the 2026-07-20 baseline run; (e) `expiry_date` inclusivity on 2026-09-30 (treated as inclusive per the brief's "only through 2026-09-30") and that exceptions must never be applied or renewed by this member.