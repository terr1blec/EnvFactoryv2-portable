# TheCatalyticCascade — Batch Chemical Reactor Process Environment

## 1. Direction

A **batch chemical reactor** environment in the **resource** domain — filling the empty "resource" domain with hidden reaction kinetics (Arrhenius activation energies), cumulative catalyst deactivation, exothermic runaway thresholds, heat-exchanger fouling dynamics, and inter-batch carryover contamination, all discoverable only through iterative multi-batch experimentation under a diminishing budget.

## 2. Overview

The assistant manages a 100-liter jacketed batch reactor at *Cascade Pharmaceuticals* producing a fictional active pharmaceutical ingredient, **VeraPharm**. Each batch cycle proceeds through discrete phases: charging precursors and solvent, heating to target temperature, controlled feeding of a reactive reagent (exothermic), temperature hold for conversion, cooling, sampling, and analysis. The assistant must design experiments across multiple batches to uncover hidden process parameters — the Arrhenius activation energies of the main and side reactions, the catalyst deactivation rate, the exothermic runaway threshold, the heat-exchanger fouling rate, and batch carryover effects — all while managing a limited budget (200 credits) that funds each operation. Yield and purity are opposing objectives governed by temperature, and optimal production requires balancing these through systematic exploration.

---

## 3. Entities

### 3.1 `Plant`

| Field | Type | Constraints/Default | Description |
|-------|------|-------------------|-------------|
| `plant_id` | str | Fixed `"Cascade-1"` | Facility identifier. |
| `batch_counter` | int | 0–50, starts 0 | Incremented each time a batch is completed. |
| `budget` | float | 0–200, starts 200.0 | Remaining operations budget. Depleted by tool calls; when ≤ 0, all cost-bearing operations are refused. |
| `total_batches_completed` | int | Starts 0 | Cumulative count of successfully completed batches. |
| `total_product_yield` | float | Starts 0.0 | Cumulative kilograms of VeraPharm produced across all completed batches. |
| `feedstock_inventory` | dict | See Reference Data | Maps feedstock_name → remaining_quantity (float). Depleted by charge_reactor. |
| `catalyst_roster` | dict | See Reference Data | Maps catalyst_id → activity (float, 0–1), regeneration_count (int), is_in_reactor (bool). |
| `batch_log` | list[dict] | Starts empty | Chronological history of all batches: each entry holds batch_id, yield_kg, purity_pct, max_temp, feed_rate, hold_time, catalyst_id, conversion_pct, status. |

### 3.2 `Reactor`

| Field | Type | Constraints/Default | Description |
|-------|------|-------------------|-------------|
| `reactor_id` | str | Fixed `"R-101"` | Reactor identifier. |
| `temperature` | float | 20.0–150.0 °C | Current internal temperature. Rises/falls based on jacket and reaction exotherm. Starts at 25.0. |
| `target_temperature` | float or null | 20–150 | Setpoint for jacket controller. Null when no target set. |
| `pressure` | float | 1.0–5.0 bar | Internal pressure; rises with temperature and gas evolution. |
| `contents` | list[dict] | Max working volume 80 L | Each entry: {name: str, amount: float, unit: str}. Populated by charge_reactor, cleared by clean_reactor. |
| `jacket_temp` | float | 10–160 °C | Temperature of the heating/cooling jacket fluid. |
| `jacket_efficiency` | float | 0.0–1.0, hidden | Multiplier on heat transfer. Starts at 1.0. Reduced by fouling. NEVER returned as numeric; only qualitative band. |
| `fouling_level` | float | 0.0–1.0, hidden | Accumulated scale on heat-exchange surfaces. Starts 0.0. Increases per batch. |
| `batch_phase` | str | One of: `idle`, `charging`, `heating`, `feeding`, `holding`, `cooling`, `sampling`, `completed` | Current phase of the batch cycle. |
| `has_uncleaned_residue` | bool | Starts False | True if a previous batch completed and reactor was not deep-cleaned. Triggers carryover mechanics. |
| `residue_profile` | dict or null | Hidden | If has_uncleaned_residue, stores {impurity_A_ppm, unreacted_precursor_A_kg} from the previous batch. |

### 3.3 `Catalyst`

| Field | Type | Constraints/Default | Description |
|-------|------|-------------------|-------------|
| `catalyst_id` | str | e.g., `"C-01"` | Unique identifier. |
| `name` | str | e.g., `"Palladium-ZSM5"` | Display name. |
| `activity` | float | 0.0–1.0, hidden | Catalytic activity level. Starts at 1.0 for C-01. Decreased each batch by a formula depending on temperature and hold time. NEVER returned as numeric; only qualitative band. |
| `total_usage_hours` | float | Starts 0.0 | Cumulative hours this catalyst has been in use across all batches. |
| `regeneration_count` | int | Starts 0 | Number of times regenerated. Each regeneration permanently reduces max achievable activity. |
| `is_in_reactor` | bool | True for C-01 initially | Whether this catalyst is currently loaded in the reactor. Only one catalyst can be in the reactor at a time. |

### 3.4 `ProductBatch`

| Field | Type | Constraints/Default | Description |
|-------|------|-------------------|-------------|
| `batch_id` | str | Auto, e.g., `"B-001"` | Sequential batch identifier. |
| `recipe_snapshot` | dict | Recorded at batch start | What was charged and in what amounts. |
| `max_temperature` | float | °C | Peak temperature reached during the batch. |
| `feed_rate_setting` | str | One of `"slow"`, `"moderate"`, `"fast"` | Rate setting used during feeding. |
| `hold_time_minutes` | int | 10–120 | Actual hold duration. |
| `catalyst_id` | str | Which catalyst was used. |
| `yield_kg` | float | Computed at completion. Visible in analysis. | Kilograms of VeraPharm produced. |
| `purity_pct` | float | 0–100 | Product purity percentage. Visible in analysis. |
| `impurity_A_ppm` | float | ppm | Dimer byproduct; main impurity. Increases with temperature. |
| `impurity_B_ppm` | float | ppm | Fragment byproduct; appears when catalyst activity < 0.4 and at high temperature. |
| `impurity_C_ppm` | float | ppm | Cross-dimer; appears only when carryover from previous batch exists. |
| `conversion_pct` | float | 0–100 | Percentage of Precursor-A converted. |
| `status` | str | One of: `in_progress`, `completed`, `failed`, `runaway` | Batch outcome. |

### 3.5 `AnalysisReport`

| Field | Type | Constraints | Description |
|-------|------|-------------|-------------|
| `report_id` | str | Auto | Unique report identifier. |
| `batch_id` | str | FK to ProductBatch | Which batch this report covers. |
| `yield_kg` | float | — | VeraPharm yield in kg. |
| `purity_pct` | float | 0–100 | Main product purity. |
| `impurity_A_ppm` | float | ppm | Main side-product (dimer). Always included. |
| `impurity_B_ppm` | float | ppm | Fragment impurity. Only in `comprehensive` analysis. |
| `impurity_C_ppm` | float | ppm | Carryover cross-dimer. Only in `comprehensive` analysis. |
| `conversion_pct` | float | 0–100 | Precursor-A conversion rate. |
| `notes` | str | — | Qualitative observations (e.g., "Sample is clear", "Slight discoloration"). |

### 3.6 `Journal`

| Field | Type | Constraints | Description |
|-------|------|-------------|-------------|
| `entries` | list[str] | — | Free-text hypotheses recorded by the assistant. Never interpreted by any tool. |

---

## 4. Tools

### 4.1 `inspect_plant`
- **Parameters**: None
- **Behavior**: Returns plant_id, batch_counter, budget, total_batches_completed, total_product_yield, feedstock_inventory with quantities, catalyst_roster with qualitative activity bands and is_in_reactor status.
- **Failure**: None.
- **Cost**: 0.

### 4.2 `inspect_reactor`
- **Parameters**: None
- **Behavior**: Returns reactor_id, temperature, pressure, jacket_temp, batch_phase, contents list, and **qualitative** jacket_efficiency band only: `"excellent"` (>0.85), `"good"` (0.70–0.85), `"fair"` (0.50–0.70), `"poor"` (0.30–0.50), `"critical"` (<0.30). Does NOT return numeric jacket_efficiency or fouling_level.
- **Failure**: None.
- **Cost**: 0.

### 4.3 `inspect_catalyst`
- **Parameters**: `catalyst_id` (str)
- **Behavior**: Returns catalyst name, **qualitative** activity band only: `"highly active"` (>0.80), `"active"` (0.60–0.80), `"weakening"` (0.40–0.60), `"depleted"` (0.20–0.40), `"spent"` (<0.20). Also returns total_usage_hours, regeneration_count, is_in_reactor. Never returns numeric activity.
- **Failure**: Unknown catalyst_id → `"Unknown catalyst."`
- **Cost**: 0.

### 4.4 `inspect_feedstock`
- **Parameters**: `feedstock_name` (str)
- **Behavior**: Returns name, available_quantity, unit_cost, state (liquid/solid), concentration if applicable, and qualitative description.
- **Failure**: Unknown name → `"Unknown feedstock."`
- **Cost**: 0.

### 4.5 `charge_reactor`
- **Parameters**: `feedstock_name` (str), `amount` (float, 0.1–50.0)
- **Behavior**: If batch_phase is `idle`, transitions to `charging`. Adds feedstock to reactor contents. Reduces feedstock_inventory. Checks total liquid volume ≤ 80 L working limit.
- **Return**: Confirmation `"Added [amount] L/kg of [name]. Reactor contents: [summary]. Total volume: [X] L."`
- **Failure modes**:
  - Phase not `idle` or `charging` → `"Cannot charge during [current_phase] phase."`
  - Insufficient feedstock → `"Only [X] [units] available."`
  - Would exceed 80 L working volume → `"Reactor working volume is 80 L. Cannot add [amount]."`
  - Incompatible mix (solid added to solid-only dry reactor) → `"Cannot charge [feedstock] without sufficient solvent."` (requires Solvent-X ≥ 20L before solids)
- **Cost**: 0 (feedstock unit_cost deducted from budget only at batch completion, not at charge time).

### 4.6 `set_temperature`
- **Parameters**: `target` (float, 20–150), `ramp_rate` (str, one of `"slow"`, `"medium"`, `"fast"`, default `"medium"`)
- **Behavior**: Sets target_temperature. Actual heating/cooling rate is ramp_rate × jacket_efficiency. Medium = 3°C/min nominal. The jacket begins ramping toward target. Temperature changes each simulated minute toward target at the effective rate.
- **Return**: `"Temperature setpoint: [target]°C. Estimated time to reach setpoint: [X] minutes at [effective_rate]°C/min."`
- **Failure modes**:
  - Phase not `heating` or `holding` → `"Cannot set temperature during [current_phase] phase."`
  - Target out of range → `"Temperature must be between 20°C and 150°C."`
  - Ramp rate not one of the three → `"Ramp rate must be 'slow', 'medium', or 'fast'."`
- **Cost**: 1.

### 4.7 `start_feed`
- **Parameters**: `rate` (str, one of `"slow"`=1 L/min, `"moderate"`=2 L/min, `"fast"`=3 L/min, default `"moderate"`)
- **Behavior**: Initiates controlled addition of Reagent-C to the reactor. Exothermic effect: temperature rises at rate = feed_rate × 12°C/(L/min) × (unreacted Precursor-A fraction remaining). The temperature rises continuously during the feed. If temperature exceeds **85°C** at any point, triggers runaway (see Hidden Mechanics). The feed completes when all charged Reagent-C has been added.
- **Return**: First minute: `"Feed started at [rate]. Temperature: [T]°C and rising at [dT/dt]°C/min."` Then simulated minute-by-minute temperature updates until feed completes. If temperature projection is safe: `"Feed complete. [X] L of Reagent-C added. Final temperature: [T]°C."` If runaway: see Rule 3.
- **Failure modes**:
  - Phase not `feeding` → `"Cannot start feed during [current_phase] phase."`
  - Reagent-C not in reactor contents → `"Reagent-C is not charged in the reactor. Use charge_reactor('Reagent-C', ...) first."`
  - Initial projected temperature exceeds 85°C based on current T and rate → issues warning: `"WARNING: Projected temperature [X]°C exceeds safe limit (85°C) based on current conditions. Feed will cause a runaway. Abort or reduce rate."` The tool still proceeds if called, but returns the warning first.
- **Cost**: 2.

### 4.8 `start_hold`
- **Parameters**: `duration` (int, 10–120, default 30)
- **Behavior**: Initiates holding phase. Reactor maintains temperature for the specified duration. Conversion and impurity formation occur during this period based on Arrhenius kinetics at the actual temperature. The temperature controller attempts to hold ±2°C, but oscillation increases as jacket_efficiency decreases.
- **Return**: `"Hold phase initiated. Duration: [duration] minutes at [T]°C. Estimated conversion after hold: [X]%. Hold will complete after advancing phase."`
- **Failure modes**:
  - Phase not `holding` → `"Cannot start hold during [current_phase] phase."`
  - Temperature not within 5°C of target → `"Temperature ([T]°C) is not within 5°C of setpoint ([target]°C). Wait for temperature stabilization."`
- **Cost**: 1.

### 4.9 `advance_phase`
- **Parameters**: None
- **Behavior**: Advances to the next phase in the sequence: `charging → heating → feeding → holding → cooling → sampling`. Checks phase-specific prerequisites:
  - `charging → heating`: must have at least Precursor-A ≥ 10 L and Solvent-X ≥ 20 L.
  - `heating → feeding`: temperature must be within 5°C of target_temperature for at least 5 simulated minutes.
  - `feeding → holding`: feed must be complete (all Reagent-C added).
  - `holding → cooling`: hold duration must have elapsed (simulated minutes passed).
  - `cooling → sampling`: temperature must be below 35°C.
- **Return**: `"Phase advanced from [old] to [new]."` or refusal with reason.
- **Failure modes**: Prerequisite not met → descriptive message. Already at `sampling` → `"Batch is in sampling phase. Use complete_batch() to finalize."`
- **Cost**: 0.

### 4.10 `sample_reactor`
- **Parameters**: None
- **Behavior**: Draws a sample during `sampling` phase. Returns preliminary_assay: rough conversion_pct (accurate to ±5%), and qualitative observation (`"clear"`, `"slightly cloudy"`, `"discolored"`, `"contains precipitate"`). Does NOT give yield, purity, or impurity data.
- **Return**: `"Preliminary assay: conversion ~[X]%. Sample appearance: [observation]."`
- **Failure modes**: Phase not `sampling` → `"Can only sample during the sampling phase."`
- **Cost**: 2.

### 4.11 `complete_batch`
- **Parameters**: None
- **Behavior**: Finalizes the batch. Computes final yield from: conversion_pct × initial_Precursor-A_amount × VeraPharm_molecular_weight_conversion_factor. Conversion_pct is computed from temperature profile (Arrhenius integral over hold period), catalyst activity multiplier, and any runaway penalty. Computes purity from: 100% - impurity_A_ppm/100 - impurity_B_ppm/200 - impurity_C_ppm/100 (capped at 0–100). Sets batch status to `completed`. Records in batch_log. Deducts feedstock costs from budget (sum of all charged feedstock amounts × unit_cost). Decreases catalyst activity by the batch's contribution. If reactor was not deep-cleaned since last batch, sets has_uncleaned_residue and stores residue_profile from this batch's impurity/leftover data. Increments batch_counter. Updates total_product_yield. Increments fouling_level based on batch temperature.
- **Return**: `"Batch [batch_id] completed. Preliminary yield: [X] kg. Run request_analysis() for full quality data."`
- **Failure modes**: Phase not `sampling` → `"Batch must be in sampling phase to complete."` Budget insufficient to pay feedstock costs → `"Insufficient budget to cover feedstock costs ([X] required, [Y] available). Cannot complete batch."` (in this case batch remains in sampling).
- **Cost**: 2.

### 4.12 `request_analysis`
- **Parameters**: `batch_id` (str), `analysis_type` (str, one of `"standard"` or `"comprehensive"`, default `"standard"`)
- **Behavior**: Generates and returns an AnalysisReport for the specified completed batch. Standard analysis returns yield_kg, purity_pct, impurity_A_ppm, conversion_pct, and notes. Comprehensive analysis additionally returns impurity_B_ppm and impurity_C_ppm.
- **Return**: Full AnalysisReport data structure.
- **Failure modes**: `batch_id` not found → `"Unknown batch [batch_id]."` Batch not completed → `"Batch [batch_id] has not been completed yet."` Already analyzed → `"Batch [batch_id] was already analyzed. Report: [returns stored report]."`
- **Cost**: 3 (standard), 5 (comprehensive).

### 4.13 `clean_reactor`
- **Parameters**: `cleaning_level` (str, one of `"light"` or `"deep"`, default `"light"`)
- **Behavior**: Light cleaning: removes all contents, reduces fouling_level by 40% (minimum 0), removes residue (sets has_uncleaned_residue=False), costs 3 budget. Deep cleaning: removes all contents, resets fouling_level to 0, removes residue, costs 6 budget. Both set batch_phase to `idle`.
- **Return**: `"Reactor cleaned ([level]). Jacket efficiency: [qualitative band]. Phase reset to idle."`
- **Failure modes**: Phase not `idle` or `completed` → `"Cannot clean during [phase]. Complete or abort the current batch first."` Budget insufficient → `"Insufficient budget. [level] cleaning costs [cost]."`
- **Cost**: 3 (light), 6 (deep).

### 4.14 `regenerate_catalyst`
- **Parameters**: `catalyst_id` (str)
- **Behavior**: Restores catalyst activity to min(0.9, 0.9 - 0.05 × regeneration_count). Increments regeneration_count. Costs 8 budget. Only works if catalyst is in the reactor or available in roster.
- **Return**: `"Catalyst [id] regenerated. Activity restored to [qualitative band]. Regeneration count: [N]."`
- **Failure modes**: Unknown catalyst_id → `"Unknown catalyst."` Activity already at or above regenerated max → `"Catalyst [id] does not need regeneration (current activity: [band])."` Budget insufficient → `"Insufficient budget. Regeneration costs 8."`
- **Cost**: 8.

### 4.15 `load_catalyst`
- **Parameters**: `catalyst_id` (str)
- **Behavior**: Loads the specified catalyst into the reactor. If another catalyst is already loaded, the old one is stored (activity preserved). Only one catalyst can be in the reactor at a time.
- **Return**: `"Catalyst [id] loaded into reactor. Previous catalyst [old_id] stored."`
- **Failure modes**: Unknown catalyst_id → `"Unknown catalyst."` Catalyst already in reactor → `"Catalyst [id] is already in the reactor."`
- **Cost**: 0.

### 4.16 `get_batch_history`
- **Parameters**: `batch_id` (str, optional; if omitted returns all)
- **Behavior**: Returns summary entries from batch_log for specified batch or all batches. Each entry: batch_id, yield_kg, purity_pct, max_temperature, feed_rate_setting, hold_time_minutes, catalyst_id, conversion_pct, status.
- **Return**: List of batch summary dicts.
- **Failure modes**: Specific batch_id not found → `"Batch [batch_id] not found."`
- **Cost**: 0.

### 4.17 `record_hypothesis`
- **Parameters**: `text` (str)
- **Behavior**: Appends text to Journal. No effect on simulation state.
- **Return**: `"Hypothesis recorded."`
- **Failure**: None.
- **Cost**: 0.

---

## 5. Hidden Mechanics

### Rule 1 — Arrhenius Temperature-Yield Trade-off (Kinetics Discovery)

**HIDDEN**: The main reaction (Precursor-A + Reagent-C → VeraPharm) follows Arrhenius kinetics with activation energy **Ea₁ = 48 kJ/mol** and pre-exponential factor A₁ = 5.2×10⁵ min⁻¹. The primary side reaction (VeraPharm → Impurity-A, a dimer) follows **Ea₂ = 72 kJ/mol** with A₂ = 1.8×10⁷ min⁻¹. Because Ea₂ > Ea₁, the side reaction accelerates *faster* with temperature than the main reaction. At 50°C (323 K), the ratio k₂/k₁ ≈ 0.08 (low impurities). At 95°C (368 K), k₂/k₁ ≈ 0.45 (heavy impurities). Conversion of the main reaction follows integrated first-order kinetics; after 60 min hold at 80°C, conversion ≈ 92%. At 50°C after 60 min, conversion only ≈ 35%.

**HOW DISCOVERED**: The assistant runs batches at different hold temperatures (e.g., 50, 65, 80, 95°C) with identical 30-minute hold times and moderate feed rate, then requests analysis on each. The pattern across batches reveals:
- **At 50°C**: yield≈1.2 kg, purity≈98%, conversion≈35% (slow but clean)
- **At 65°C**: yield≈2.8 kg, purity≈96%, conversion≈78% (sweet spot)
- **At 80°C**: yield≈3.1 kg, purity≈84%, conversion≈92% (faster, but Impurity-A rises to ~1200 ppm)
- **At 95°C**: yield≈2.9 kg, purity≈52%, conversion≈95% (Impurity-A ~3500 ppm, plus Impurity-B may appear)

Plotting ln(conversion) vs. 1/T (in Kelvin) for batches with the same hold time yields a straight line with slope = -Ea₁/R. Plotting ln(impurity_A_ppm) vs. 1/T yields a steeper slope revealing Ea₂. The assistant discovers this by systematically varying temperature and observing the conversion/impurity response.

**CONSEQUENCE**: The assistant must identify the temperature window (roughly 60–80°C) that best balances conversion rate against purity. This requires *at least* 4 batches at different temperatures, each costing ~13–15 budget. Below 60°C, yield is too low to be economical. Above 85°C, purity falls below the 90% acceptance threshold, and the batch may fail quality spec. The discovery is only possible by comparing *multiple* batches — a single batch at any temperature cannot reveal the kinetic relationship.

---

### Rule 2 — Cumulative Catalyst Deactivation (Activity Decay)

**HIDDEN**: Each completed batch reduces catalyst activity by: **Δactivity = -0.03 × (T_avg / 70) × (hold_time / 30)**, where T_avg is the average temperature (°C) during the batch. At 80°C for 60 min: Δactivity = -0.03 × (80/70) × (60/30) = -0.069. Starting from 1.0, after 4 such batches activity ≈ 0.72; after 9 batches ≈ 0.38. Below activity 0.4, conversion drops by up to 40% (multiplier = activity/0.4, capped at 1.0) and Impurity-B begins forming at rate proportional to (0.4 - activity) × T_avg/70. Regeneration restores to max(0.5, 0.9 - 0.05 × regeneration_count) — so first regen restores to 0.85, second to 0.80, etc. After 3 regens, max restored is 0.75.

**HOW DISCOVERED**: The assistant runs successive batches with *identical* temperature and timing settings. Batch 1 yields 92% conversion; batch 5 yields 78%; batch 8 yields 55%. The `inspect_catalyst` output shows the decline: `"highly active"` → `"active"` → `"weakening"` → `"depleted"` → `"spent"`. Plotting conversion vs. batch number reveals a linear decline whose slope reveals the per-batch deactivation rate. Regenerating and seeing yield partially restored (but not to the original 1.0) reveals the permanent degradation effect. Running after 3 regens and seeing max ~0.75 reveals the diminishing ceiling.

**CONSEQUENCE**: The assistant must strategically decide when to regenerate (costs 8 budget, which could otherwise fund ~0.6 of a batch cycle). The permanent degradation means delaying too long reduces absolute yield, but regenerating too early wastes the remaining activity. The diminishing ceiling after each regen means the catalyst has a finite economic life. This interacts with budget: spending on regeneration reduces funds for exploratory batches, forcing prioritization.

---

### Rule 3 — Exothermic Runaway Threshold (Safety Constraint)

**HIDDEN**: The reaction Precursor-A + Reagent-C → VeraPharm is exothermic with ΔH = -180 kJ/mol. During feeding, the instantaneous heat generation rate depends on both the feed rate and the amount of unreacted Precursor-A available: dT/dt(°C/min) = feed_rate_multiplier × 12 × (unreacted_Precursor-A_fraction). Where feed_rate_multiplier = 1.0 (slow), 2.0 (moderate), 3.0 (fast). At the start of feeding, unreacted_fraction = 1.0, so fast feed at 75°C yields dT/dt ≈ 3.0 × 12 × 1.0 = 36°C/min — a spike to >85°C in under 30 seconds. If temperature **exceeds 85°C**, the Arrhenius acceleration dominates: rate doubles per ~10°C rise, generating more heat faster. Once runaway starts, temperature climbs at 8°C/min, reaching 120°C in ~4 minutes. At 120°C, the burst disk ruptures, the batch is **lost** (status: `runaway`), contents are ejected/ruined, and emergency cleanup costs **10 budget** automatically. The reactor phase resets to `idle` after emergency cleanup.

**HOW DISCOVERED**: If the assistant sets fast feed (3 L/min) at a starting temperature above ~70°C, the temperature will spike past 85°C within the first minute. The first-minute `start_feed` return shows: `"Temperature: 72°C ... 78°C ... 86°C ... WARNING: RUNAWAY INITIATED. Temperature accelerating at 8°C/min."` Subsequent temperature updates show 94°C, 102°C, 110°C, 118°C, then `"BURST DISC RUPTURED. Batch lost. Emergency cleanup initiated. 10 budget deducted."` The assistant also receives a warning from `start_feed` if the initial projection exceeds 85°C, but this only fires when the feed is started — the assistant must notice the *rate of change*, not just the final projection.

**CONSEQUENCE**: A runaway destroys the batch (wasting all feedstock invested), costs 10 budget for emergency cleanup, and records a `runaway` status in the batch log (a permanent negative record). The assistant can avoid runaway by: (a) starting feed at lower temperature (<65°C), (b) using slow or moderate feed rate, or (c) stopping the feed early by calling `advance_phase` from feeding to holding if the temperature rise exceeds 3°C in the first minute (this triggers an emergency feed-stop that consumes the remaining Reagent-C but prevents runaway — at the cost of lower conversion). Discovering the safe envelope requires at least one exploratory batch that pushes limits, or careful extrapolation from the first-minute dT/dt observed across multiple batches at different feed rates and starting temperatures.

---

### Rule 4 — Heat Exchanger Fouling & Temperature Control Degradation

**HIDDEN**: Each completed batch increases fouling_level by **0.08 if T_avg > 60°C**, or **0.04 if T_avg ≤ 60°C**. Jacket efficiency = base_eff × (1 - fouling_level) where base_eff = 1.0. At efficiency < 0.5: temperature control during hold oscillates ±8°C (vs. ±2°C normally), causing conversion and purity variability of ±15% between identical recipes. At efficiency < 0.3: the jacket cannot cool the reactor below 45°C, so the cooling phase takes 20+ minutes (and `advance_phase` from cooling to sampling keeps failing until manual intervention). Light cleaning reduces fouling_level by 40% of current; deep cleaning resets to 0.

**HOW DISCOVERED**: After 3–4 batches above 60°C (fouling ≈ 0.24–0.32, efficiency ≈ 0.68–0.76), the assistant notices that `set_temperature` takes longer to reach target and overshoots more. The `inspect_reactor` jacket_efficiency shows `"good"` then `"fair"`. After 6 batches (fouling ≈ 0.48): efficiency ≈ 0.52, shows `"poor"`. During hold, the temperature readout oscillates more than expected. Running `get_batch_history` shows yield and purity varying between batches that used the same settings — the variation correlates with increasing batch_counter. Deep cleaning resets the issue, proving the relationship. The assistant also discovers that a batch at 50°C causes half the fouling increment (0.04 vs 0.08), revealing the temperature dependency.

**CONSEQUENCE**: The assistant must budget cleaning cycles (3 or 6 budget) every 3–5 batches. Delaying cleaning causes unpredictable yield/purity and increases runaway risk (the sluggish jacket can't respond to exotherm, amplifying Rule 3 danger). This creates a 3-way tension with catalyst regeneration (Rule 2) and budget: spend on cleaning, spend on regeneration, or spend on running more exploration batches.

---

### Rule 5 — Inter-Batch Carryover Contamination

**HIDDEN**: When a batch completes and the reactor is **not deep-cleaned** before the next batch (light clean or no clean), 0.5–2% (random ±0.5%) of the previous batch's total mass remains. This residue contains: Impurity-A from the previous batch (at the same ppm concentration as the previous batch's product), and unreacted Precursor-A (at ~5% of the previous batch's initial amount). Two effects manifest:
1. **Autocatalytic impurity seeding**: The residual Impurity-A acts as a seed crystal, accelerating Impurity-A formation in the new batch by **+30%** (the rate constant k₂ is multiplied by 1.3).
2. **Transient temperature spike**: The residual unreacted Precursor-A reacts with fresh Reagent-C immediately at feed start, causing an extra **3–5°C spike** in the first minute of feeding.

Additionally, Impurity-C (a cross-dimer formed from two Impurity-A molecules) appears only when carryover is present, at ~50 ppm per previous-batch Impurity-A ppm/100.

**HOW DISCOVERED**: The assistant runs two batches with identical settings, skipping deep cleaning between them. The second batch shows:
- Higher Impurity-A than expected (e.g., 1500 ppm vs. expected 1100 ppm based on temperature from the first batch).
- `sample_reactor` during the second batch's feeding shows a brief temperature spike (3–5°C) absent in the first batch.
- Comprehensive analysis of the second batch reveals **Impurity-C** (which was absent from the first batch's analysis).
Light cleaning (which reduces residue by ~60% but doesn't eliminate it) produces a milder version of both effects. Deep cleaning eliminates them entirely.

**CONSEQUENCE**: The assistant faces a 3-way trade-off on cleaning: **no clean** (0 budget, best feedstock efficiency, but contaminates next batch), **light clean** (3 budget, reduces carryover ~60%), **deep clean** (6 budget, eliminates carryover). Running consecutive batches of the *same* recipe without cleaning actually gives a small yield boost (+3–5% due to extra Precursor-A) but reduces purity. If the goal is maximum cumulative yield, contamination may be acceptable; if the goal is a final high-purity batch, deep cleaning before it is essential. This is only discoverable by running at least 2–3 consecutive batches with different cleaning strategies and comparing comprehensive analyses.

---

### Constraint — Cumulative Budget Depletion

**VISIBLE (not hidden)**: Budget starts at 200 and is displayed by `inspect_plant`. But its *implications* are discovered through experience. Cost summary:

| Operation | Cost |
|-----------|------|
| set_temperature | 1 |
| start_feed | 2 |
| start_hold | 1 |
| sample_reactor | 2 |
| request_analysis (standard) | 3 |
| request_analysis (comprehensive) | 5 |
| complete_batch | 2 |
| clean_reactor (light) | 3 |
| clean_reactor (deep) | 6 |
| regenerate_catalyst | 8 |
| Emergency cleanup (runaway) | 10 |
| Feedstock costs (at batch completion) | Variable |

A single full exploration batch (charge + set temp + start feed + start hold + advance phases + sample + complete + comprehensive analysis) costs approximately: 0 + 1 + 2 + 1 + 0 + 2 + 2 + 5 = **13 budget** plus feedstock costs (~2–4 budget). With 200 budget, the assistant can run approximately **10–15 full exploration batches** before depletion. Each costly action (comprehensive analysis, regeneration, deep cleaning) reduces the total number of batches possible.

**CONSEQUENCE**: The assistant must strategize: use standard analysis (3 budget) for initial exploration and save comprehensive (5 budget) for confirmation batches. Regenerate judiciously. Clean efficiently. The interaction of all hidden rules under this budget constraint is the core challenge: finding the optimal window for temperature, catalyst lifecycle, cleaning schedule, and carryover management within a finite experimental budget.

---

## 6. Reference Data

### 6.1 Feedstock Catalog

| Name | State | Concentration | Initial Stock | Unit Cost | Notes |
|------|-------|-------------|--------------|-----------|-------|
| Precursor-A | Liquid | 2.5 M | 100 L | 0.5/unit | Clear viscous liquid; primary reactant |
| Solvent-X | Liquid | — | 200 L | 0.2/unit | Inert organic solvent, bp 110°C |
| Reagent-C | Liquid | 1.8 M | 80 L | 0.8/unit | Reactive feed; store under nitrogen |
| Precursor-D (optional) | Solid | — | 5 kg | 2.0/unit | Crystal promoter; improves yield +5% if added |
| Quench-Water | Liquid | — | 500 L | 0.1/unit | Cooling/quench medium |
| Stabilizer-E | Liquid | 0.5 M | 10 L | 3.0/unit | Inhibits Impurity-B at high temp (>80°C) |

### 6.2 Catalyst Roster

| Catalyst ID | Name | Initial Activity | Max Regenerations | Regen Cost | Notes |
|-------------|------|----------------|-------------------|-----------|-------|
| C-01 | Palladium-ZSM5 | 1.00 | 5 (soft limit) | 8 | Loaded in reactor at start. Good selectivity. |
| C-02 | Platinum-Alumina | 0.95 | 3 (soft limit) | 10 | Higher activity retention but more expensive. In storage. |
| C-03 | Nickel-Silica | 0.85 | 6 (soft limit) | 5 | Cheaper but lower initial activity. In storage. |

### 6.3 Target Product Specifications

| Parameter | Acceptable Range | Target Specification |
|-----------|-----------------|---------------------|
| Purity | ≥ 90% | ≥ 95% |
| Yield per batch | ≥ 2.0 kg | ≥ 2.5 kg |
| Impurity-A | ≤ 1500 ppm | ≤ 500 ppm |
| Impurity-B | ≤ 500 ppm | ≤ 100 ppm |
| Impurity-C | ≤ 200 ppm | ≤ 50 ppm |

### 6.4 Simulated Baseline Performance (at optimal conditions: 70°C, moderate feed, 45 min hold, fresh catalyst, clean reactor)

| Metric | Value |
|--------|-------|
| Conversion | 85% |
| Yield | 2.9 kg |
| Purity | 94% |
| Impurity-A | ~600 ppm |
| Impurity-B | ~30 ppm |
| Impurity-C | 0 ppm |

### 6.5 Starting Budget Breakdown (200 credits — suggested allocation for discovery)

| Activity Type | Suggested Budget |
|--------------|-----------------|
| Temperature exploration (4 batches × ~13) | ~52 |
| Feed rate exploration (3 batches × ~13) | ~39 |
| Catalyst deactivation study (5 batches × ~13) | ~65 |
| Cleaning experiments (2 deep + 2 light) | ~18 |
| Catalyst regeneration (1–2) | ~8–16 |
| Contingency / repeats | ~10–28 |