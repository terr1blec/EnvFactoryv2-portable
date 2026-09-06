# WearProof — A Foundation Wear-Testing & Claims-Substantiation Laboratory

## 1. Direction
**WearProof** fills a triple gap in the catalogue: (a) a cosmetics/beauty R&D domain (absent today), (b) a *human-subject clinical testing* mechanics kind — half-face paired trials, timed checkpoints, washout, measurement artifacts — and (c) a *claims-substantiation* win condition modeled on EU Reg. 655/2013 "evidential support," with **test-matrix spreadsheet tooling** as a first-class UI. The agent must reverse-engineer hidden ingredient→wear chemistry, run timed 0/2/4/8/12h half-face trials (photos, oil sheets, transfer tests), and compile a validated dataset whose verdicts correctly substantiate or refute each target product's label claims — all under shared budgets.

## 2. Overview
WearProof is a cosmetics claims laboratory. The agent is a claims-validation scientist reviewing three launch foundations (VelvetVeil 12H Matte, SilkCloud Skin Tint, EmberGlow Liquid Foundation) and must deliver a **validated wear dataset** that classifies every target label claim as VERIFIED or REFUTED. The world has four layers:

1. **Product catalog** — 10 searchable foundations with INCI ingredient lists, shade ranges (depth × undertone), finishes, prices, and claim sets. The dictionary's ingredient "functions" are marketing-grade and unreliable; true wear behavior must be inferred from data.
2. **Tester panel & trials** — 10 volunteers of differing skin type/depth/undertone. Each trial is a half-face paired application (product A left, product B right, same face = matched skin), run over a 12-hour day with checkpoints at 0/2/4/8/12h. At each checkpoint the agent may capture a photo (coverage/evenness/shine/shade & oxidation deltas), run an oil-sheet check, and run a transfer test.
3. **Test-matrix spreadsheet** — the agent plans evidence as rows (product × tester × shade × side) × columns (per-checkpoint measurements), edits cells, imports executed trials, and runs a cheap dry-run validator before paying for a full compile.
4. **Dataset compiler** — the terminal tool. It applies hidden claim standards (e.g., "median coverage ≥ 70% at T12 across ≥ 4 valid applications") to the collected data and returns per-claim verdicts plus the standard used, teaching the rubric through iteration.

Core resources: **budget** (money for stipends/consumables/compiles), **product stock** (each application consumes one unit; reorder has lead time), **shared consumables** (oil sheets, transfer papers, photo credits), **booths** (4 concurrent trials/day), and a **global climate chamber** (temperature/humidity/lighting/flash affect every active trial). Hidden mechanics live in the checkpoint protocol, washout contamination, film wear phases, ingredient chemistry, shade oxidation, and the dataset rubric — all spanning many calls and persistent state.

**Win:** dataset status `valid`; every target claim classified (no `INSUFFICIENT`); budget ≥ 0; ≤ 160 tool calls; within the 15-day timeline. **Score:** 100 × (correct verdicts ÷ target claims), where correct = matches the environment's hidden ground truth; +5 bonus if ≤ 10 days used. The brief explicitly tells the agent *not* to massage data to fit marketing — mirroring the EU 655/2013 "truthfulness/evidential support" criteria (EUR-Lex, Commission Regulation (EU) No 655/2013).

## 3. Entities

### 3.1 WearProofState (global singleton)
| field | type | constraints / default | description |
|---|---|---|---|
| `day` | int | starts 1 | current simulated day |
| `hour` | int | starts 8 (08:00) | current hour, 0–23 |
| `budget` | float | starts 3000 | money; non-renewable; spent on stipends, consumables, compiles, orders |
| `is_active` | bool | true | false on win/loss |
| `total_calls` | int | 0 | tool calls so far |
| `call_limit` | int | 160 | loss if exceeded |
| `chamber_temp_c` | float | 22.0 | global chamber temperature (18–30) |
| `chamber_humidity_pct` | float | 50.0 | global RH (20–80) |
| `lighting_mode` | str | 'daylight' | 'daylight' \| 'studio' \| 'warm' — affects photo analysis |
| `flash` | bool | false | global camera flash toggle used by capture_photo default |
| `booths_occupied` | int | 0 | trials currently scheduled/running today |
| `booths_capacity` | int | 4 | max concurrent trials per day |
| `oil_sheets` | int | 100 | shared consumable |
| `transfer_papers` | int | 80 | shared consumable |
| `photo_credits` | int | 80 | shared consumable |
| `target_product_ids` | list[str] | 3 ids | the brief's products |
| `brief_text` | str | fixed | launch-review brief, always visible |
| `pending_orders` | list[Order] | [] | orders with delivery day |
| `event_log` | list[str] | [] | messages from last advance_time / operations |
| `hypothesis_notes` | list[str] | [] | free-text notes |

### 3.2 Product
| field | type | constraints / default | description |
|---|---|---|---|
| `product_id` | str | 'prod_vv' | unique |
| `brand`, `name` | str | | display |
| `format` | str | 'liquid'\|'powder'\|'cream'\|'stick'\|'cushion' | |
| `finish` | str | 'matte'\|'natural'\|'dewy'\|'satin' | |
| `coverage_label` | str | 'sheer'\|'light'\|'medium'\|'full' | visible marketing label |
| `spf` | int | 0–50 | visible |
| `price` | float | | visible |
| `stock_units` | int | 6–10 | consumed 1 per application |
| `ingredient_inci` | list[str] | ordered INCI names | visible; may include obfuscated blends |
| `claim_ids` | list[str] | | visible claim texts |
| **hidden** `wear` | dict | derived from ingredients | see 3.2a |
| **hidden** `true_verdicts` | dict | precomputed | claim_id → hidden ground-truth verdict |

**3.2a hidden `wear` coefficients** (aggregated deterministically from ingredient coefficients — the code agent must compute these once per product at init and store them): `film_strength` (0–1), `sebum_solubility` (0–1), `transfer_resistance` (0–1), `humectant_load` (0–1), `emollient_load` (0–1), `oil_absorption` (0–1), `oxidation_potential` (0–1), `flashback_risk` (0–1), `pill_risk` (0–1), `coverage_level` (0–1). These drive the wear model (§5). They are **never** returned to the agent.

### 3.3 Ingredient (dictionary entry)
| field | type | constraints / default | description |
|---|---|---|---|
| `inci_name` | str | | e.g., 'Dimethicone' |
| `category` | str | visible coarse bucket | 'film former'\|'silicone'\|'absorbent'\|'humectant'\|'emollient'\|'pigment'\|'spf'\|'thickener'\|'preservative'\|'solvent'\|'fragrance' |
| `reported_function` | str | | marketing/INCI-style text; **may be misleading or incomplete** — this is the visible "trap" |
| `notes` | str | | safety/skin-feel notes (cosmetic only) |
| **hidden** `coeff` | dict | | true coefficients: `film_strength, sebum_solubility, transfer_resistance, humectant, emollient, oil_absorption, oxidation_contribution, flashback, pill, comedogenic` (0–1 each) |

Obfuscated blends (e.g., 'Proprietary Film Complex') have **no dictionary entry** — `view_ingredient` returns "No dictionary entry for …" so the agent must treat them as black boxes.

### 3.4 Shade
| field | type | constraints | description |
|---|---|---|---|
| `shade_id` | str | | e.g., 'sh_vv_n2' |
| `product_id` | str | | belongs to one product |
| `name` | str | 'Fair Neutral' etc. | |
| `depth` | str | 'fair'\|'light'\|'medium'\|'tan'\|'deep' | |
| `undertone` | str | 'cool'\|'neutral'\|'warm'\|'olive' | |
| `hex` | str | | reference color |
| **hidden** `pigment_load` | float | 0.3–1.0 | higher in deeper shades; scales oxidation |
| **hidden** `oxidation_multiplier` | float | 0.8–1.3 | per-shade |

### 3.5 Tester
| field | type | constraints | description |
|---|---|---|---|
| `tester_id` | str | 'T01'… | |
| `code`, `age` | | | |
| `skin_type` | str | 'oily'\|'normal'\|'dry'\|'combination' | visible |
| `skin_depth` | str | 5 depths | visible |
| `skin_undertone` | str | 'cool'\|'neutral'\|'warm' | visible |
| `status` | str | 'available'\|'in_trial'\|'resting' | visible |
| `resting_until` | (day,hour)\|None | | visible when resting |
| `stipend` | float | 120 | cost per trial |
| **hidden** `sebum_rate` | float | 0.15–0.95 | drives oil sheets & wear loss |
| **hidden** `oxidation_promoter` | float | 0.2–0.9 | how much their skin accelerates shade shift |
| **hidden** `hydration` | float | 0.3–0.9 | dry skin + high `pill_risk` → creasing |

### 3.6 Trial
| field | type | constraints | description |
|---|---|---|---|
| `trial_id` | str | 'trial_001' | |
| `tester_id` | str | | |
| `start_day`, `start_hour` | int | default hour 8 | |
| `left_product_id`, `left_shade_id`, `right_product_id`, `right_shade_id` | str | | half-face pair |
| `status` | str | 'scheduled'\|'in_progress'\|'completed'\|'aborted' | |
| `applied` | dict | side → bool | application done per side |
| `checkpoints` | dict | hour → Checkpoint | 0,2,4,8,12 |
| **hidden** `contamination_flag` | bool | false | set when scheduled before washout completes |
| `deviation_flag` | bool | false | set when chamber changed mid-trial or off-window measurement taken |
| `washout_start` | (day,hour)\|None | | set on end_trial |

### 3.7 Checkpoint
| field | type | constraints | description |
|---|---|---|---|
| `hour` | int | 0,2,4,8,12 | |
| `status` | str | 'pending'\|'due'\|'measured'\|'missed'\|'flagged' | 'flagged' = measured but invalid |
| `left` / `right` | dict\|None | | each side holds photo / oil / transfer results |
| `deviation_reason` | str\|None | | 'outside window', 'climate changed mid-trial', 'non-standard protocol' |

**Result shapes** (per side, per measurement):
- `photo`: `{coverage_pct (0–100), evenness (0–1), shine (0–1), shade_match_delta (ΔE vs tester skin), oxidation_delta (ΔE vs this side's T0 shade), flashback_flag (bool), flash_used (bool), valid (bool)}`
- `oil_sheet`: `{forehead_mg, nose_mg, chin_mg, total_mg, valid}` (T-zone; per side)
- `transfer`: `{transfer_mg, pressure, duration_s, valid}`

### 3.8 TestMatrix (the spreadsheet)
| field | type | description |
|---|---|---|
| `matrix_id` | str | |
| `name` | str | |
| `rows` | list[MatrixRow] | the spreadsheet's data rows |
| `status` | str | 'draft'\|'in_progress'\|'ready'\|'invalid'\|'validated' |
| `validation_report` | list[str] | last validate/compile diagnostics |

**MatrixRow**: `row_id, product_id, tester_id, shade_id, side ('left'|'right'), trial_id (nullable), checkpoints_planned (list[int]), checkpoints_captured (list[int]), valid (bool), flags (list[str]: 'contamination', 'deviation', 'shade_mismatch', 'imbalance', 'missing_Tx', 'low_n'), notes (str)`.

Spreadsheet render (view_matrix) is rows × columns: `[row, product, brand, tester, skin_type, depth, undertone, shade, side, trial_id, T0_photo, T2_photo, T4_photo, T8_photo, T12_photo, T0_oil, …, T12_transfer, flags]` where each cell is `—` (not planned), `plan`, `done`, or `flag:<reason>`.

### 3.9 Claim
| field | type | description |
|---|---|---|
| `claim_id` | str | |
| `product_id` | str | |
| `claim_text` | str | e.g., "Up to 12 hours of wear" |
| `category` | str | 'long_wear'\|'transfer'\|'oil_control'\|'true_to_shade'\|'coverage'\|'flashback_free' |
| `is_target` | bool | in brief |
| **hidden** `standard` | dict | metric, hour, threshold, min_n, skin_requirement, floor (see §7 Claims table) |

### 3.10 Dataset
| field | type | description |
|---|---|---|
| `dataset_id` | str | |
| `matrix_id` | str | |
| `status` | str | 'draft'\|'valid'\|'invalid' |
| `validation_report` | list[str] | structural issues |
| `claim_verdicts` | list[dict] | per claim: `{claim_id, product_id, claim_text, standard_text, evidence_n, result ('VERIFIED'\|'REFUTED'\|'INSUFFICIENT'), observed_metric}` |
| `stats` | dict | per product: n_applications, per-hour medians for coverage/oil/transfer/oxidation |
| `compiled_at` | (day,hour) | |

### 3.11 Order
`order_id, item_type ('oil_sheets'|'transfer_papers'|'photo_credits'|'product_stock'), product_id (for stock), qty, cost, delivery_day`.

## 4. Tools

### Catalog & knowledge
1. **search_products** — params: `query="" (str)`, `brand, format, finish, coverage, price_max, claim, shade_depth, shade_undertone, contains_ingredient, excludes_ingredient`. Returns list of `{product_id, brand, name, format, finish, coverage_label, spf, price, stock_units, claims[]}`. No side effects. **Fails**: never; empty list if no match. Full-text `query` matches brand/name.
2. **view_product(product_id)** — returns full product: description, `ingredient_inci` (ordered), shade range (`name/depth/undertone/hex`), claims (`text/category/is_target`), price, stock. **Fails**: unknown id → "No product with id …" (state unchanged).
3. **view_ingredient(inci_name)** — returns dictionary entry `{inci_name, category, reported_function, notes}`. **Fails**: no entry → "No dictionary entry for …". Never returns hidden coefficients.
4. **view_tester(tester_id=None)** — no arg: list all testers (code, skin_type/depth/undertone, status, resting_until, past trial count). With id: adds stipend, trial history (dates, products, any flags). **Fails**: unknown id.
5. **view_lab()** — clock, budget, chamber settings, consumables counts, booths `n/max`, active trials (ids, tester, products, next due checkpoint), product stock, pending orders, brief text. No params.
6. **view_trial(trial_id)** — full trial state: status, applied sides, per-checkpoint status + measurements so far + flags, deviation/contamination visible **only as flags once set** (contamination is NOT surfaced here; see R2). **Fails**: unknown id.

### Test matrix (spreadsheet)
7. **create_matrix(name="Wear Test Matrix")** — creates empty matrix, returns `matrix_id`. Always succeeds.
8. **add_matrix_row(matrix_id, product_id, tester_id, shade_id, side, checkpoints=[0,2,4,8,12])** — adds a plan row. Validates existence; **warns** (does not fail) if shade depth ≠ tester depth ("shade mismatch risk"); **warns** if tester `in_trial`; **warns** if checkpoints omit required hours. **Fails**: unknown ids; shade not in product's range ("Product X does not offer shade Y"); duplicate product×tester×side row.
9. **edit_matrix_cell(matrix_id, row_id, column, value)** — sets free-text `notes` or toggles a planned checkpoint. **Fails**: unknown column/row → message; state unchanged.
10. **import_trial_to_matrix(matrix_id, trial_id)** — creates/updates the two rows (left/right) for a **completed** trial from its captured data; fills `checkpoints_captured` and `valid`/`flags`. **Fails**: trial not completed or matrix unknown.
11. **view_matrix(matrix_id)** — renders the spreadsheet (see §3.8) plus a summary: per product `{n_rows, n_valid, captured_checkpoints, missing, imbalance (L vs R counts), flags}`. No side effects.
12. **validate_matrix(matrix_id)** — dry-run structural validation, **cost 10**. Returns current issues list (missing checkpoints, per-product `n_valid` below target, side imbalance, contamination/deviation flags, shade mismatches). Does not reveal claim thresholds. **Fails**: no matrix.

### Trial execution
13. **schedule_trial(tester_id, left_product_id, left_shade_id, right_product_id, right_shade_id, start_day=None, start_hour=8)** — books the next available day (booth + tester) at 08:00. Checks: tester not `in_trial`; booth capacity; stock ≥ 1 per product; both shades exist and **depth == tester.skin_depth** (else refuse: "No matching shade for tester depth"); tester `resting` → **allowed** but returns a warning "Tester is still resting — scheduling anyway" (this is the contamination path). Returns `trial_id, start_day, start_hour`. **Fails**: tester in_trial; no free booth; insufficient stock; shade mismatch; unknown ids. State unchanged on failure. Stock is **not** consumed here (consumed at apply).
14. **apply_product(trial_id, side, amount_mg=15)** — standardized half-face application at trial start (window `start_hour − 1` to `start_hour + 1`). Consumes 1 stock unit of that product. Returns `{side, product, shade, amount_mg, time}`. **Fails**: clock outside start window ("Application window closed"); side already applied; trial not scheduled; product out of stock ("Product X is out of stock — order more, 2-day delivery"); unknown ids. Parameter `amount_mg` 5–30 is a hidden-mechanic lever (see R4 note).
15. **capture_photo(trial_id, hour, flash=None)** — photo capture + image analysis; `flash` defaults to chamber `flash` setting. Consumes 1 photo credit. Returns per-side `photo` result. Marks checkpoint `measured`; sets `valid=False` + `deviation_reason` if off-window or chamber changed mid-trial or contamination active. **Fails**: no photo credits ("Out of photo credits — order more"); checkpoint not due (clock not at that hour); trial not in progress; side(s) not applied.
16. **run_oil_sheet(trial_id, hour, zone='t_zone')** — oil-sheet check; consumes 1 oil sheet. Returns per-side `oil_sheet` result. Same valid/flag logic. **Fails**: no supplies; checkpoint not due; trial not in progress.
17. **run_transfer_test(trial_id, hour, pressure_g_per_cm2=500, duration_s=5)** — transfer test; consumes 1 transfer paper. Returns per-side `transfer` result. **Non-standard pressure** (anything ≠ 500 g/cm²) or duration (≠ 5 s) marks the result `valid=False` with "non-standard protocol" — the claim standard is only computed on standard-protocol data (grounded in the L'Oréal transfer patent's method, US 7258023, which fixes pressure/duration/motion). **Fails**: no supplies; checkpoint not due; trial not in progress.
18. **advance_time(hours)** — advances global clock by `hours` (1–12). Applies checkpoint transitions for all active trials: a checkpoint becomes `due` when `hour == start_hour + h`; if the clock passes it without measurement → `missed` (irreversible). Completes washout (`resting_until` reached → tester `available`). Delivers pending orders. Auto-ends trials 1h after their T12 window (unmeasured checkpoints → missed). Returns new day/hour + event log (checkpoints due/missed, deliveries, status changes). **Fails**: hours out of range; advancing beyond day 15 23:59 → refused with "Timeline exhausted".
19. **end_trial(trial_id)** — ends/aborts a trial; tester → `resting` until end + 24h; returns summary + any flags already set. **Fails**: unknown id; trial already ended.

### Lab operations
20. **set_chamber(temp_c=None, humidity_pct=None, lighting_mode=None, flash=None)** — sets global chamber. Returns new settings. **Warns** if any trial is active: "Changing chamber conditions mid-trial will mark active trials as deviated." (deviation applied retroactively on next measurement/compile). **Fails**: out-of-range values.
21. **order_supplies(item_type, qty, product_id=None)** — order consumables (oil sheets $1 ea, transfer papers $1.5 ea, photo credits $2 ea) delivered next day, or product stock ($30/unit) delivered in 2 days. Deducts budget immediately. **Fails**: unknown item/product; budget insufficient; qty ≤ 0.
22. **compile_dataset(matrix_id)** — **cost 150**. Validates the matrix and generates a Dataset: status + validation_report + per-claim verdicts (with the standard text and observed metric) + stats. Verdicts on target claims are compared to hidden ground truth for scoring only at end-of-episode (not revealed). **Fails**: no matrix; budget < 150; matrix empty.
23. **record_hypothesis(text)** — appends to `hypothesis_notes`. Free. Always succeeds.

## 5. Hidden Mechanics
Every mechanic below spans multiple calls and lives in persistent state. Scenario phrasing per item: **HIDDEN / DISCOVERED / CONSEQUENCE**.

### Rules (lifecycle / state-gated)

**R1 — The checkpoint clock is irreversible.**
- **HIDDEN:** Measurements are only valid at the exact scheduled hour for each checkpoint (0/2/4/8/12h after application). `advance_time` moves one global clock that all trials share; once the clock passes a checkpoint without a measurement, that checkpoint is **permanently missed** — there is no going back. An off-window measurement (e.g., calling `capture_photo(trial, hour=2)` when the clock is at 11:00) *succeeds* but the result is stamped `valid=False, deviation_reason='outside window'`. A trial with a missed or invalid checkpoint can still finish, but its rows are excluded from claim evidence.
- **DISCOVERED:** The agent applies at 08:00, captures T0, calls `advance_time(3)` (jumping 08:00 → 11:00, skipping T2 at 10:00), then calls `capture_photo(hour=2)`. The tool returns numbers but flags them invalid; `view_trial` shows checkpoint 2 `status='missed'`; `validate_matrix` later lists "missing T2 for row X". The probe that reveals it is *any* time-advance that skips a checkpoint, plus the event log "checkpoint T2 for trial_001 was missed."
- **CONSEQUENCE:** A botched trial costs a full tester-day, product stock, and stipend. Because all trials share the clock and run 08:00–20:00, the agent must sequence `advance_time` in 2-hour steps and measure every checkpoint before advancing. This is the primary "ordering" rule: it gates which measurement operations are allowed at any clock time.

**R2 — Washout and the contaminated baseline.**
- **HIDDEN:** After a trial ends, a tester's skin needs ≥ 24h to return to sebum/barrier baseline. `schedule_trial` on a `resting` tester **succeeds** (with a warning) but the new trial silently inherits a contaminated baseline: T0 oil sheets read abnormally **low** (residual film/emollient from yesterday is soaked up instead of fresh sebum), T0 coverage reads slightly **high**, and wear is accelerated all day (yesterday's residues destabilize the new film). The contamination is invisible during the trial — `view_trial` does not surface it — and is only detected by `validate_matrix`/`compile_dataset` ("baseline contamination detected — rows excluded").
- **DISCOVERED:** The agent runs T01 in trial_001 on day 1, ends it, and schedules T01 again for day 2 while `view_tester` shows `status='resting', resting_until=(day1,20:00)`. At T0 the oil sheet returns ~2 mg on both sides when every other clean T0 reads 8–15 mg; by T4 coverage has dropped faster than the same product on similar testers. The confirmation comes at compile: the two rows are flagged and excluded, and the claim's `evidence_n` drops.
- **CONSEQUENCE:** Contaminated rows silently burn budget, stock, and a tester-day while contributing nothing. The agent must read `resting_until` and wait a full day, or distribute trials across the 10-testers. This creates the core scheduling puzzle: with ≤4 booths/day and washout, an agent who over-schedules back-to-back gets a poisoned dataset.

**R3 — Wear phase transitions (the film's hidden lifecycle).**
- **HIDDEN:** Every applied film progresses through hidden phases — `set` (0–2h), `stable` (2–4h), `stressed` (4–8h), `breakdown` (8–12h) — but the *transition times* depend on the product's `film_strength` × `sebum_solubility` × tester oiliness × humidity. The observable signature is in the shape of the wear curve: coverage holds nearly flat, then drops steeply at a phase transition; transfer jumps; oil breakthrough spikes. Products with weak films (high humectant/emollient, low film former) break down early; silicone-resin films (Trimethylsiloxysilicate) hold late. `capture_photo` also reports `evenness`, which collapses when a film "pills" or "creases" at a transition on dry skin (silicone-heavy) or at high humidity (humectant-heavy) — grounded in film-former chemistry (Acrylates Copolymer and MQ resin Trimethylsiloxysilicate deliver high transfer/water resistance; SpecialChem; Vivify Beauty Care) and in sebum-resistance testing of long-wear foundations (Bui, Hasebe & Ebanks, *Physical Characterization of Long Wear Foundations*, L'Oréal USA; contact-angle studies).
- **DISCOVERED:** The agent runs VelvetVeil on an oily tester: coverage 88 → 85 → 82 at T0/T2/T4, then 60 at T8 and 35 at T12 — a breakdown transition between T4 and T8. The same product on a dry tester holds 90 → 88 → 86 → 78 → 70. Comparing the two curves (identical product, different skin) and then comparing products with different ingredient profiles reveals that phase timing is formula×skin-dependent.
- **CONSEQUENCE:** "12-hour wear" is not binary — it depends on surviving the breakdown phase on the skin types that matter. The agent learns to predict which products/shades/skin-type cells will pass a claim before spending budget, and why some claims are true on dry skin but false on oily skin (which is exactly what the oil-control and wear claims encode).

**R4 — Ingredient roles are not what the dictionary says (reverse-engineered chemistry).**
- **HIDDEN:** Each ingredient's true wear coefficients differ from its visible `reported_function`. Examples built into the dictionary: Dimethicone is reported as "skin-conditioning agent" but truly forms a hydrophobic sebum-resistant barrier (wear loss on oily skin is low) while pilling on dry skin; Silica is reported as "texture enhancer" but truly absorbs oil (low oil sheets) and causes flashback under flash; Glycerin is correctly called "humectant" but its moisture draw causes creasing and transfer at RH > 60%; Talc is reported as "colorant carrier" but absorbs oil and flashbacks; "Proprietary Film Complex" has **no dictionary entry** and is secretly a weak starch film former that fails by T8. The `coverage_label` on products is also marketing: "full coverage" may deliver < 80% at T0.
- **DISCOVERED:** The agent runs parallel half-face trials comparing products that differ in one ingredient (e.g., VelvetVeil with Trimethylsiloxysilicate + Acrylates vs EmberGlow with emollients and no film former, on the *same tester* so skin is matched — the entire point of the half-face design, a standard split-face/within-subject design; see ISRCTN17303898 and NCT05089851). The difference in transfer at T4 and coverage at T8 isolates the film-former contribution. `view_ingredient('Proprietary Film Complex')` returns "No dictionary entry" — the black-box signal.
- **CONSEQUENCE:** Ingredient-based prediction lets the agent avoid brute-force testing of every product×skin cell, which is essential because budgets are shared (C1/C2). The dictionary is deliberately a trap: an agent who "reads the manual" and trusts reported functions will mispredict, while an agent who runs paired experiments learns the true map. Application amount is a second hidden lever: `amount_mg` 5 vs 30 changes T0 coverage but 30 mg sharply raises transfer and creasing — the "one layer full coverage" claim standard is defined at the default 15 mg, so non-standard amounts produce non-comparable data.

**R5 — Shade oxidation and undertone drift.**
- **HIDDEN:** Photo analysis at each checkpoint returns `shade_match_delta` (ΔE vs the tester's skin) and `oxidation_delta` (ΔE vs that side's T0 color). Some formulas oxidize — darkening/warming — over hours; the amount scales with `oxidation_potential` × shade `pigment_load` × tester `oxidation_promoter` (oily skin accelerates it), with the largest jump in the first 0–2h drying phase plus continued drift (grounded in: "most perceptible colour shift occurred during the early drying phase," Li et al., *Int J Cosmetic Science* 2026, using ΔE<sub>cmc</sub>; and iron-oxide + sebum oxidation, GlossStreet/mybeautypick). Deeper shades in a range carry more pigment → oxidize more; neutral shades drift warm on oily testers. A shade that matches perfectly at T0 can be visibly off at T8, and the "true-to-shade — no color change" claim can be REFUTED even though the T0 match was perfect.
- **DISCOVERED:** The agent captures T0 and T8 photos of EmberGlow on an oily tester and reads `oxidation_delta` 3.1 ΔE (clearly visible) vs 0.9 ΔE on a dry tester; on VelvetVeil the same probe reads 0.6/0.4. Comparing `deep` vs `fair` shades of the same product shows the pigment-load gradient. The agent can also probe by applying the *same* product in two shades on one tester and watching both deltas.
- **CONSEQUENCE:** Verifying "true-to-shade" requires measuring color over time, not just T0 matching. Wrong-depth shades (shade depth ≠ tester depth) are refused at `schedule_trial`, so the agent must read tester depths; a correct-depth-but-wrong-undertone choice is allowed but shows up as a high T0 `shade_match_delta` (a quality warning), teaching that undertone matters for *matching* but only depth gates eligibility.

### Constraints (shared limits / budgets that narrow later calls)

**C1 — Money, stock, and the cost of evidence.**
- **HIDDEN/partially visible:** Budget 3000 is visible; what is hidden is the *minimum evidence per claim* that must be bought with it (see C3). Each trial costs 120 stipend + ~22 in consumables; each application consumes one stock unit (target products start with 6–10 units; reorder = $30/unit, 2-day lead). Every trial, measurement, order, and compile permanently narrows what remains.
- **DISCOVERED:** `view_lab` shows the running totals; `validate_matrix` reveals how many more applications a claim needs; an attempt to schedule with stock 0 fails with "out of stock — order more (2-day delivery)".
- **CONSEQUENCE:** An inefficient matrix — testing every product on every skin type and every shade, or re-running trials after protocol mistakes — runs out of budget or stock before the required evidence exists. The efficient path exploits half-face pairing (two products per trial, one stipend) and R4 prediction to minimize trials.

**C2 — Shared lab resources: booths, chamber, consumables.**
- **HIDDEN/partially visible:** 4 booths/day cap concurrent trials (counts are visible); **one global climate chamber** — every trial runs under the current temp/RH/lighting, and `set_chamber` mid-trial marks active trials `deviation_flag` (their data is excluded from strict evidence); consumables (100 oil sheets, 80 transfer papers, 80 photo credits) are shared across all trials, and each measurement consumes one (5 of each per full trial). Running a consumable to zero makes the corresponding tool fail with "Out of … — order more (1-day delivery)".
- **DISCOVERED:** `view_lab` shows counts; `set_chamber` warns when active trials exist; the first time a measurement fails for lack of supplies, the agent sees the failure message and the 1-day lead time. The climate effect itself is discovered by running matched trials under different chamber settings (e.g., same product on similar oily testers at RH 35% vs 70%: at 70%, humectant-heavy formulas crease and transfer much more — R4's humidity term).
- **CONSEQUENCE:** The agent must batch trials under one climate (e.g., run all humidity-resistance probes in one 70% RH batch) and budget measurements per trial, because each capture competes with every other trial for the shared consumable pool. Changing climate to accommodate a new trial invalidates the ones already running.

**C3 — The dataset validity rubric (hidden requirements, learned through iteration).**
- **HIDDEN:** `compile_dataset` (and cheap `validate_matrix`) enforce a rubric the manual does not state: (a) per claim, minimum valid applications — ≥4 for wear/transfer/coverage/true-to-shade, ≥3 on **oily** skin for oil-control, ≥4 with **flash on** for flashback-free; (b) every included application must have all 5 checkpoints captured with `valid=True` measurements; (c) **side balance**: for each product, left vs right application counts across testers must differ by ≤ 1 (facial asymmetry neutralization — the split-face rationale from randomized half-face trials); (d) shade depth must equal tester depth (depth mismatch = excluded); (e) no contamination/deviation flags on included rows. Claim thresholds themselves are hidden until compile reveals them ("Claim 'Up to 12 hours of wear' — standard: median coverage ≥ 70% at T12 across ≥ 4 valid applications; observed 63% → REFUTED").
- **DISCOVERED:** The agent runs `validate_matrix` on a plausible matrix and gets diagnostics: "EmberGlow: only 2 valid applications (need ≥4)", "missing T12 for 2 rows", "side imbalance: VelvetVeil 3 left / 1 right", "2 rows flagged: contamination". After compiling once, the returned per-claim standards teach the exact thresholds, so a second, targeted round of evidence can be planned — but each compile costs 150, so iteration must be deliberate. The flashback claim in particular is only verifiable if the agent realized that photo capture *with flash* is required (flashback is a flash-photography artifact caused by silica/talc/SPF filters — Milk Makeup; Lab Muffin).
- **CONSEQUENCE:** This is the endgame puzzle: assemble sufficient, complete, balanced, clean, correctly-protocolled data for every target claim within C1/C2 budgets. Because verdicts are compared to hidden ground truth (precomputed from the deterministic model without noise), under-sampled or sloppy datasets yield wrong or INSUFFICIENT verdicts; complete clean datasets converge to the truth.

## 6. Reference Data

### Products (10; ★ = target in brief)
| id | brand / name | format | finish | coverage | SPF | price | stock | key ingredients (abridged) | claims (target) |
|---|---|---|---|---|---|---|---|---|---|
| prod_vv ★ | Maison Vernis — VelvetVeil 12H Matte | liquid | matte | full | 15 | 42 | 8 | Cyclopentasiloxane, Trimethylsiloxysilicate, Dimethicone, Acrylates Copolymer, Talc, Silica, Nylon-12, C12-15 Alkyl Benzoate, Glycerin, Iron Oxides, TiO₂ | 12h wear; transfer-resistant; oil-control 8h; true-to-shade; **flashback-free** |
| prod_sc ★ | Lumen — SilkCloud Skin Tint | liquid | natural | light-medium | 30 | 34 | 10 | Aqua, Glycerin, Butylene Glycol, TiO₂, ZnO, Dimethicone, C12-15 Alkyl Benzoate, Sodium Hyaluronate, Mica, Iron Oxides, Xanthan Gum | 12h wear; sweat & transfer resistant; no oxidation; **flashback-free** |
| prod_em ★ | Ember & Oak — EmberGlow Liquid | liquid | satin | medium | 0 | 28 | 8 | Aqua, Cyclopentasiloxane, Isopropyl Isostearate, Caprylic/Capric Triglyceride, Glycerin, Kaolin, Mica, Iron Oxides, Phenoxyethanol | 8h wear; oil-control; no color change |
| prod_lm | Lumen — Lumiere Cushion | cushion | dewy | medium | 30 | 36 | 6 | Aqua, Glycerin, Cyclopentasiloxane, TiO₂, Zinc Oxide, Mica, Iron Oxides | — |
| prod_ms | Maison Vernis — MatteSkin Stick | stick | matte | full | 10 | 30 | 6 | Cyclopentasiloxane, Trimethylsiloxysilicate, Dimethicone, Talc, Iron Oxides | — |
| prod_nu | Ember & Oak — NudeGlow Tinted Moisturizer | liquid | dewy | sheer | 20 | 26 | 8 | Aqua, Glycerin, C12-15 Alkyl Benzoate, TiO₂, Mica, Iron Oxides | — |
| prod_po | Lumen — PowderVeil Mineral | powder | natural | light | 15 | 32 | 6 | Talc, Mica, Silica, Nylon-12, Iron Oxides, TiO₂, Zinc Oxide | — |
| prod_du | Maison Vernis — DuoMatte 24H | liquid | matte | full | 10 | 46 | 6 | Cyclopentasiloxane, Trimethylsiloxysilicate, Dimethicone, Acrylates Copolymer, Talc, Isopropyl Isostearate, Iron Oxides | 24h wear (non-target) |
| prod_he | Ember & Oak — Herbal Tint | cream | dewy | sheer | 0 | 24 | 8 | Aqua, Glycerin, Caprylic/Capric Triglyceride, Xanthan Gum, Mica, Iron Oxides | — |
| prod_au | Lumen — Aurea Brightening Base | cushion | satin | light | 50 | 38 | 6 | Aqua, TiO₂, Zinc Oxide, Dimethicone, Glycerin, Mica, Iron Oxides | — |

### Ingredients (18; visible `reported_function` may be misleading)
| INCI | category | reported_function (visible) | hidden role summary |
|---|---|---|---|
| Aqua | solvent | Solvent | inert |
| Cyclopentasiloxane | silicone | Volatile silicone carrier | evaporates; film tightens; sebum-solvent base |
| Dimethicone | silicone | Skin-conditioning agent | hydrophobic barrier; sebum-resistant; pilling on dry skin |
| Trimethylsiloxysilicate | film former | Film former (correct) | MQ resin; highest transfer/water/sebum resistance; holds pigments |
| Acrylates Copolymer | film former | Thickener / film former | flexible water-resistant film; aids wear |
| Talc | absorbent | Colorant carrier, bulking | oil absorption; chalk; flashback |
| Silica | absorbent | Texture enhancer | strong oil absorption; flashback |
| Nylon-12 | absorbent | Skin-feel enhancer | mild oil absorption; soft focus; no flashback |
| Kaolin | absorbent | Opacifying clay | oil absorption; can look chalky on dry |
| Glycerin | humectant | Humectant / moisturizer | moisture draw → crease & transfer at RH > 60% |
| Sodium Hyaluronate | humectant | Hydration booster | strong humectant; same RH weakness |
| Butylene Glycol | humectant | Solvent / humectant | mild humectant |
| C12-15 Alkyl Benzoate | emollient | Skin softener | sebum-soluble → shortens wear on oily skin |
| Isopropyl Isostearate | emollient | Silky ester | strongly sebum-soluble → breaks film on oily |
| Caprylic/Capric Triglyceride | emollient | Plant-derived emollient | moderate sebum-solubility |
| Titanium Dioxide | spf/pigment | UV filter / colorant | flashback; opacity |
| Zinc Oxide | spf | UV filter | flashback; slight oil absorption |
| Iron Oxides | pigment | Colorant | oxidation contribution ∝ load; depth-dependent |
| Mica | pigment | Pearl pigment | flashback; shine |
| Xanthan Gum | thickener | Thickener | inert for wear |
| Phenoxyethanol | preservative | Preservative | inert |
| Parfum | fragrance | Fragrance | inert |
| Proprietary Film Complex | — (no entry) | (none) | hidden: weak starch film former, fails by T8 |

### Shades (18 archetypes; products map to subsets; ★ products ship all 12+)
| depth | cool | neutral | warm | olive |
|---|---|---|---|---|
| fair | Fair Cool #F4C7C3 | Fair Neutral #F2D0C1 | Fair Warm #F5D3A8 | — |
| light | Light Cool #E8B9A8 | Light Neutral #E7C0A6 | Light Warm #E8C394 | Light Olive #E3C5A1 |
| medium | Medium Cool #D9A08B | Medium Neutral #D9A487 | Medium Warm #D9A97C | Medium Olive #CDA07E |
| tan | Tan Cool #C0836E | Tan Neutral #C0886F | Tan Warm #BE8D63 | Tan Olive #B08A68 |
| deep | Deep Cool #8F5A4B | Deep Neutral #905D4C | Deep Warm #8E6245 | Deep Olive #7F5B45 |

`pigment_load` hidden: fair 0.3 → deep 0.9 (monotonic per depth); `oxidation_multiplier` 0.8–1.3 varies per shade.

### Testers (10)
| id | age | skin_type | depth | undertone | hidden sebum_rate | hidden oxidation_promoter |
|---|---|---|---|---|---|---|
| T01 Aisha | 27 | oily | medium | warm | 0.85 | 0.8 |
| T02 Briar | 34 | dry | fair | cool | 0.25 | 0.3 |
| T03 Camille | 41 | normal | light | neutral | 0.45 | 0.5 |
| T04 Dev | 29 | oily | tan | warm | 0.9 | 0.75 |
| T05 Elena | 38 | combination | medium | neutral | 0.6 | 0.6 |
| T06 Farid | 45 | oily | deep | cool | 0.8 | 0.85 |
| T07 Grace | 31 | dry | light | warm | 0.2 | 0.35 |
| T08 Hana | 24 | normal | medium | olive | 0.5 | 0.45 |
| T09 Imani | 36 | oily | deep | warm | 0.88 | 0.9 |
| T10 Jonas | 40 | combination | tan | cool | 0.65 | 0.55 |

Stipend 120 each. Coverage: oily ×4, dry ×2, normal ×2, combination ×2 → oil-control claims (need ≥3 oily apps) are feasible but only with the 4 oily testers, and every one of them must be used wisely.

### Claims (12 templates; hidden `standard` per claim; ★ = target)
| category | claim text | hidden standard |
|---|---|---|
| long_wear | "Up to 12 hours of wear" | median coverage ≥ 70 at T12, n ≥ 4, each app coverage ≥ 50 at T12 |
| long_wear | "Up to 8 hours of wear" | median coverage ≥ 70 at T8, n ≥ 4 |
| long_wear | "24-hour wear" | median coverage ≥ 80 at T8 AND ≥ 70 at T12, n ≥ 4 |
| transfer | "Transfer-resistant" | median transfer_mg ≤ 5 at T4 (standard 500 g/cm², 5 s), n ≥ 4 |
| transfer | "Sweat & transfer resistant" | median transfer_mg ≤ 6 at T8, n ≥ 4 |
| oil_control | "Oil-control for up to 8 hours" | median total oil_mg ≤ 12 at T4 on OILY applications, n_oily ≥ 3 |
| true_to_shade | "True-to-shade — no color change" | median oxidation_delta ≤ 2.0 ΔE at T8, n ≥ 4 |
| true_to_shade | "No oxidation" | median oxidation_delta ≤ 1.5 ΔE at T8, n ≥ 4 |
| coverage | "Full coverage in one layer" | mean coverage ≥ 85 at T0 (default 15 mg), n ≥ 4 |
| coverage | "Buildable coverage" | mean coverage ≥ 60 at T0, n ≥ 4 |
| flashback_free | "Flashback-free in photos" | zero flashback_flag in ≥ 4 flash captures at T0/T2 |
| wear_quality | "No creasing or caking" | median evenness ≥ 0.70 at T8, n ≥ 4 |

Hidden ground truth for each target claim is precomputed at init from the deterministic model (no noise) over the appropriate tester subset — the agent's compiled verdicts are scored against these.

### Wear model shape (for the code agent; deterministic + small noise)
Given product `p`, tester `t`, climate `(temp, RH)`, time `h`, default amount 15 mg:
- oiliness(h) = t.sebum_rate × (1 + 0.15·h/4)
- phase break hour: `break = 4 + 8·film_strength − 4·sebum_solubility·t.sebum_rate − 3·humectant_load·max(0,(RH−60)/10)`
- film_remaining(h): linear decay at rate `k1` in set/stable/stressed, × 2.5 slope after `break` (breakdown); coverage(h) = min(1, amount/12) · coverage_level · film_remaining(h) · (1 ± 3% noise)
- oil_sheet(h) = clamp(oiliness(h) · (1 − oil_absorption) · h/4 + floor, 0, 40) (±8%)
- transfer(h) = (1 − transfer_resistance)·(8 + 14·(1−film_remaining(h))) · (1 + emollient_load·max(0,(RH−55)/25)) (±8%)
- oxidation(h) = oxidation_potential · pigment_load · (0.5 + 0.5·t.oxidation_promoter) · min(1, h/6) + 1.2·drying jump at h=2 (±0.3)
- flashback_flag = flash AND (flashback_risk > 0.35) (silica/talc/TiO₂/ZnO/mica drive it)
- evenness(h): dips at transitions; extra dip if pill_risk·(1−t.hydration) high (dry) or humectant_load·(RH−60)/10 high
- Contamination (R2): at T0, oil reads −60% and coverage +5%; all later film loss × 1.4.

### Protocol constants
Checkpoints 0/2/4/8/12h; application window start_hour ± 1h; measurement window = exact checkpoint hour; default transfer protocol 500 g/cm², 5 s (per US 7258023's method family); default photo flash follows chamber setting; booth capacity 4/day; timeline 15 days; compile fee 150; validate fee 10.

*Key grounding citations:* EU Commission Regulation 655/2013 common criteria (claims must be supported by adequate, verifiable evidence — the model for the brief and rubric); randomized split-face/within-subject designs with left/right randomization (ISRCTN17303898, NCT05089851) — model for half-face trials and the side-balance rule; UV-fluorescence long-wear assessment (Messaraa et al., *Skin Research and Technology* 2021) — model for coverage retention measurement; transfer-resistance measurement with controlled pressure/duration/motion (US Patent 7258023, L'Oréal) — model for the transfer test; foundation colour shift quantified as ΔE with sebum timing, most shift in the early drying phase (Li et al., *Int J Cosmetic Science* 2026) — model for R5; Sebumeter oil quantification (Crowther, *Int J Cosmetic Science* 2016) — model for oil sheets; film-former chemistry of long-wear foundations — Acrylates Copolymer / Trimethylsiloxysilicate MQ resin (SpecialChem; Vivify; Topsilicone) — model for R4; flashback from silica/talc/mica/SPF filters (Milk Makeup; Lab Muffin) — model for the flashback claim; claims-matrix planning tooling (TRI Princeton, 2025) — model for the TestMatrix spreadsheet.