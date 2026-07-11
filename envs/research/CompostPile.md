# CompostPile — A Living Composting Ecosystem

## 1. Direction
A resource-transformation and ecosystem-management environment in the **environment/agriculture** domain, filling the **mechanics gap** for systems with **hidden continuous state variables**, **phase-gated operations**, and **cumulative resource budgets** that interact across multiple tool calls — a class of hidden-mechanic world not represented in the existing catalogue.

## 2. Overview
The assistant manages a single composting pile over simulated time. The pile has hidden internal state: a **C:N ratio** (carbon to nitrogen), **moisture content**, **oxygen level**, **microbial population composition**, and **temperature** that evolves according to the pile's conditions. The assistant can add feedstocks (greens and browns), turn the pile, water it, take measurements, and finally assess quality. The goal is to produce mature, high-quality compost safe for plants. The hidden mechanics reward probing: the assistant must discover through trial and error that the C:N ratio must be balanced (25:1–35:1), that turning frequency interacts with temperature phase, that moisture has a narrow optimal band (40–65%), and that the pile must cure after the thermophilic phase before it is safe. Every action changes the hidden state, and each measurement tool reveals only partial information, forcing the assistant to form and test hypotheses across calls.

## 3. Entities

### Pile
The central entity. All state is persistent, and most of it is **hidden** — only partial observables are returned by tools.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `pile_id` | string | Fixed per session | `"pile-001"` | Immutable identifier. |
| `total_mass_kg` | float | >0 | 0.0 | Total wet mass of all material in the pile. |
| `carbon_mass_kg` | float | ≥0 | 0.0 | Total mass of elemental carbon in the pile. |
| `nitrogen_mass_kg` | float | ≥0 | 0.0 | Total mass of elemental nitrogen in the pile. |
| `cn_ratio` | float | Computed | null | Computed as `carbon_mass_kg / nitrogen_mass_kg`. **Hidden** — never directly returned. |
| `moisture_pct` | float | 0–100 | 0.0 | Percentage water by wet mass. **Hidden** — only band estimates via squeeze test. |
| `temperature_c` | float | 0–80 | 20.0 | Core temperature in °C. Partially observable via `measure_temperature()`. |
| `oxygen_level` | float | 0–21 | 21.0 | % oxygen in pore spaces. **Hidden**. Below 5% → anaerobic. |
| `phase` | string | Enum | `"inactive"` | One of: `"inactive"`, `"mesophilic"`, `"thermophilic"`, `"cooling"`, `"curing"`, `"mature"`. Phase transitions are gated by accumulated conditions. |
| `days_elapsed` | int | ≥0 | 0 | Simulated days since pile was first built (first `add_feedstock` call). |
| `days_since_turn` | int | ≥0 | 0 | Days since last turning. Reset to 0 on `turn_pile()`. |
| `total_turns` | int | ≥0 | 0 | Lifetime count of turns. |
| `mesophilic_bacteria_pct` | float | 0–100 | 0.0 | Population share of mesophilic microbes. **Hidden**. |
| `thermophilic_bacteria_pct` | float | 0–100 | 0.0 | Population share of thermophilic microbes. **Hidden**. |
| `fungi_pct` | float | 0–100 | 0.0 | Population share of fungi. **Hidden**. |
| `ammonia_level` | float | 0–100 | 0.0 | Indicator of excess nitrogen volatilization. **Hidden**. Affects smell. |
| `pathogen_level` | float | 0–100 | 100.0 | Pathogen load (weed seeds, harmful microbes). Reduced during thermophilic phase. **Hidden**. |
| `organic_acids_level` | float | 0–100 | 0.0 | Phytotoxic organic acids. High during early stages, consumed later. **Hidden**. |
| `total_n_loss_pct` | float | 0–100 | 0.0 | Cumulative nitrogen lost to ammonia volatilization. **Hidden**. Affects final compost quality. |
| `volume_reduction_pct` | float | 0–75 | 0.0 | How much the pile has shrunk relative to peak volume. Observable indirectly. |

### Feedstock (Reference Data)
Immutable catalog of 12 materials the assistant can add.

| Field | Type | Description |
|---|---|---|
| `name` | string | Display name, e.g. `"vegetable_scraps"`. |
| `category` | string | `"green"` (N-rich) or `"brown"` (C-rich). |
| `cn_ratio` | float | Fixed C:N value for this material. |
| `moisture_pct` | float | Moisture content of this material as-added. |
| `carbon_pct` | float | Carbon content (% of dry mass). |
| `nitrogen_pct` | float | Nitrogen content (% of dry mass). |
| `description` | string | Short flavour text. |

### ObservationLog
Append-only log of measurements taken.

| Field | Type | Description |
|---|---|---|
| `entry_id` | int | Auto-incrementing. |
| `day` | int | `days_elapsed` when recorded. |
| `tool_used` | string | Which tool produced this entry. |
| `observations` | dict | Key-value pairs of what was observed (smell, colour, temperature reading, squeeze result, etc.). |

## 4. Tools

### add_feedstock(feedstock_name, amount_kg)
- **Parameters**: `feedstock_name` (string, required) — one of the 12 known names. `amount_kg` (float, required) — mass in kg to add, min 0.5, max 50.
- **Behavior**: On first call when pile has zero mass, sets initial state. Adds the feedstock's carbon, nitrogen, and moisture mass to the pile's running totals, updates total_mass_kg, and recomputes hidden cn_ratio and moisture_pct. Advances `days_elapsed` by 1. If the pile had already reached `"curing"` or `"mature"` phase, adding new material resets the phase to `"inactive"` (fresh feedstock restarts the process).
- **Return**: A confirmation message describing what was added, the current pile mass, and a qualitative statement about the pile (e.g., "The pile now has a mix of green and brown materials."). Never returns exact C:N or moisture numbers.
- **Failure**: If `feedstock_name` is invalid, returns "Unknown feedstock." State unchanged. If `amount_kg` is out of range, returns "Amount must be between 0.5 and 50 kg." State unchanged.

### turn_pile()
- **Parameters**: None.
- **Behavior**: Resets `days_since_turn` to 0. Increments `total_turns`. Permanently consumes 1 "turn action" from a **hidden turn budget** of 30 (representing labor/energy; see Constraints). Adds oxygen (restores toward 21%). If temperature >65°C, turning cools the pile by 5–10°C (heat dissipation). If temperature is 40–65°C (thermophilic), turning causes moderate cooling (3–5°C) and redistributes moisture. If temperature <40°C and phase is not `"cooling"` or `"curing"`, turning can re-invigorate the pile (slight temperature rise of 2–5°C from re-aeration). If the pile has already exhausted its easily degradable carbon (phase is `"cooling"` or beyond), turning no longer produces a temperature spike — this is a key discovery signal. Moisture decreases by 1–3% (evaporation). Advances `days_elapsed` by 1.
- **Return**: A flavour-text description of what happened: e.g., "Steam rises as you turn the pile, releasing a warm earthy smell. The center feels hot." or "Turning reveals dry pockets. The pile no longer heats up." Includes `days_since_turn` and remaining turn budget (as "energy remaining: X").
- **Failure**: If turn budget is exhausted (30 turns used), returns "You have no more energy for turning. The pile must be managed passively from here." State unchanged. The pile can still be watered and inspected.

### water_pile(amount_liters)
- **Parameters**: `amount_liters` (float, required) — water to add, min 0.5, max 20.
- **Behavior**: Adds moisture to the pile. Each kg of water adds 1L to moisture mass. If moisture >65%, warns of saturation. If moisture >75%, some water drains out (leachate). Advances `days_elapsed` by 1.
- **Return**: A qualitative assessment: e.g., "The pile now feels damp but not soggy." or "Water pools on the surface — the pile is saturated." Never returns exact moisture %.
- **Failure**: If `amount_liters` out of range, returns "Amount must be between 0.5 and 20 liters." State unchanged.

### measure_temperature()
- **Parameters**: None.
- **Behavior**: Probes the core temperature. Does NOT advance time (no day passes). Returns the exact temperature in °C and a category label.
- **Return**: A dict: `{"temperature_c": 55.2, "phase_label": "thermophilic (40-65°C)", "feels": "Hot"}`. Also returns the observation that a logged entry was recorded.
- **Failure**: Never fails. If pile is empty, returns ambient (20°C) and phase "inactive."

### inspect_pile()
- **Parameters**: None.
- **Behavior**: Returns a rich set of **qualitative observations** about the pile's current state. This is the primary discovery tool. Does NOT advance time.
- **Return**: A dict with the following fields (all qualitative — never numeric state):
  - `appearance`: one of `"fresh ingredients visible, layered"`, `"beginning to break down, some pieces recognizable"`, `"mostly dark and crumbly, few recognizable pieces"`, `"dark brown, uniform, crumbly — looks like rich soil"`.
  - `smell`: one of `"earthy, pleasant"`, `"slight ammonia"`, `"strong ammonia"`, `"sour / rotten eggs"`, `"no strong odor"`.
  - `squeeze_test`: result of the standard squeeze test: `"dry and dusty — no drops"` (<40%), `"damp but no drops"` (40–54%), `"moist — one or two drops"` (54–65%, ideal), `"wet — many drops"` (65–70%), `"soggy — streams of water"` (>70%).
  - `volume`: `"full"`, `"slightly reduced"`, `"about half the original"`, `"significantly reduced"`.
  - `visible_organisms`: `"none visible"`, `"some white fungi patches"`, `"tiny bugs and worms present"`, `"fly larvae present"` (indicates problems).
  - Also returns the current phase label as a string.
- **Failure**: Never fails. If pile empty, returns appropriate defaults.

### take_sample()
- **Parameters**: None.
- **Behavior**: The assistant takes a physical sample for later analysis. Limited to **3 total samples per session** (this is a hard constraint — represents lab analysis capacity). Advances `days_elapsed` by 1.
- **Return**: A sample ID string, e.g., `"sample-001"`. No analysis results yet (analysis is a separate step).
- **Failure**: If all 3 samples have been taken, returns "No sample containers remaining." State unchanged.

### analyze_sample(sample_id, analysis_type)
- **Parameters**: `sample_id` (string, required) — from `take_sample()`. `analysis_type` (string, required) — one of `"cn_ratio"`, `"moisture"`, `"ph"`, `"npk"`, `"maturity_panel"`.
- **Behavior**: Consumes the sample (it is used up). Returns **exact numeric data** for the selected analysis type. This is the ONLY way to get precise numbers.
  - `"cn_ratio"`: returns exact C:N ratio value.
  - `"moisture"`: returns exact moisture %.
  - `"ph"`: returns pH value.
  - `"npk"`: returns N%, P₂O₅%, K₂O% (dry weight basis).
  - `"maturity_panel"`: returns C:N ratio, moisture%, pH, germination index (GI%).
- **Return**: Dict with the requested data. Returns an ObservationLog entry was recorded.
- **Failure**: If `sample_id` is invalid or already consumed, returns "Sample not found or already analyzed." State unchanged. If `analysis_type` is invalid, returns "Unknown analysis type."

### seed_germination_test()
- **Parameters**: None.
- **Behavior**: Performs a direct seed germination test on the compost. Plant 20 seeds of a fast-growing species (e.g., radish or cress) in a tray of compost, water, wait 10 days. Advances `days_elapsed` by **10** (a significant time jump). This tool can only be used **once per session** unless the pile is reset. After the 10 days, returns the germination count, root length comparison to control, and a calculated Germination Index (GI). GI >80% indicates mature, non-phytotoxic compost. GI <50% indicates the compost is still phytotoxic.
- **Return**: Dict: `{"seeds_germinated": 18, "control_germination": 20, "avg_root_length_pct_of_control": 85, "germination_index": 76.5, "assessment": "The compost is approaching maturity but may still have mild phytotoxic effects. Allow more curing time."}`.
- **Failure**: If the pile is still in `"inactive"`, `"mesophilic"`, or early `"thermophilic"` phase (temperature >50°C would kill seeds immediately — detected by the environment), returns "The pile is too hot for seeds — they would be cooked." and does NOT advance time. If already used once, returns "A germination test has already been conducted this session."

### finalize_compost()
- **Parameters**: None.
- **Behavior**: The assistant declares the compost finished. The environment performs a final quality assessment based on the accumulated state: C:N ratio (target 10–20:1), maturity phase (must be `"curing"` or `"mature"`), pathogen kill history (did the pile reach ≥55°C for at least 3 cumulative simulated days?), nitrogen retention, germination index if tested, and overall appearance/smell. Returns a detailed Compost Quality Report.
- **Return**: A dict:
  ```json
  {
    "grade": "Excellent / Good / Fair / Poor",
    "cn_ratio_final": 14.5,
    "moisture_final_pct": 48.0,
    "n_pct": 1.8,
    "p2o5_pct": 0.9,
    "k2o_pct": 1.2,
    "pathogen_elimination": true,
    "germination_index": 92.0,
    "phytotoxin_free": true,
    "total_nitrogen_loss_pct": 18.0,
    "curing_days": 28,
    "assessment": "Mature, stable compost suitable for all garden uses. Rich dark colour, earthy smell, excellent structure."
  }
  ```
- **Failure**: If pile is still in `"mesophilic"` or `"thermophilic"` phase (active decomposition), returns "The pile is still actively decomposing. Finalizing now would produce immature compost." If the pile is empty, returns "Nothing to finalize."

### view_pile_history()
- **Parameters**: None.
- **Behavior**: Returns the ObservationLog — every measurement, inspection, and analysis result recorded so far, with timestamps (day numbers). Also returns the total `days_elapsed` and `total_turns`.
- **Return**: List of log entries + summary stats.
- **Failure**: Never fails.

### reset_session()
- **Parameters**: None.
- **Behavior**: Resets all state to defaults. Clears ObservationLog. Restores turn budget to 30. Restores sample count to 3. Returns confirmation.
- **Return**: Confirmation message.

## 5. Hidden Mechanics

### Rules (Lifecycle / Phase-Gated Behavior)

#### R1 — Phase Progression Is Gated by Cumulative Heat-Hours
**What is hidden**: The pile does not progress from `"inactive"` → `"mesophilic"` → `"thermophilic"` → `"cooling"` → `"curing"` → `"mature"` on a fixed timer. It depends on cumulative **heat-hours** (integral of temperature above a baseline over time). The environment tracks a hidden `heat_accumulator`. The pile must spend enough time at elevated temperatures to burn through the available easily-degradable carbon before it can transition to cooling.
**How discovered**: The assistant adds material and checks `inspect_pile()` repeatedly. The phase stays `"inactive"` despite days passing. The assistant adds more greens (nitrogen). Temperature rises to mesophilic (30–40°C) then thermophilic (50–60°C). After several days of high temperature, `inspect_pile()` reports the appearance changing from "fresh ingredients visible, layered" to "beginning to break down." Eventually temperature drops and does not rise again after turning — this is the discovery signal that the pile has entered `"cooling"`.
**Consequence**: The assistant who turns too early (before heat accumulation is sufficient) resets the clock on phase progression, wasting turn budget. The assistant who adds too much brown material (high C:N) may never reach thermophilic temperatures and the pile stays `"inactive"` for a very long time — this is the signal that more nitrogen is needed.

#### R2 — Turning During Active Thermophilic Phase Cools, Turning After Phase Does Not Reheat
**What is hidden**: When the pile is in the `"thermophilic"` phase (40–65°C) with ample degradable carbon, turning briefly cools it by 3–5°C but the temperature recovers within 1 simulated day. After the pile has exhausted its easily-degradable carbon (entered `"cooling"` or `"curing"`), turning no longer produces a reheating response.
**How discovered**: The assistant measures temperature, turns, measures again 1 day later. During the active phase temperature recovers; after exhaustion it does not. The assistant who does not track this pattern may keep turning a cooling pile, wasting turns and drying it out, while the pile was actually ready for curing.
**Consequence**: Wasted turns (the hidden turn budget is finite) and excessive drying. Conversely, the assistant who stops turning when the pile stops reheating has discovered the phase transition and can let the pile cure.

#### R3 — The Pile Must Cure Undisturbed After the Thermophilic Phase
**What is hidden**: After the pile cools below 40°C and enters `"cooling"`, it must spend a minimum hidden number of days (approximately 20 simulated days in `"curing"` phase) before it becomes safe for plants. During this period, turning is not harmful but is unnecessary. The critical hidden metric is the **organic acid level**: during active decomposition, organic acids accumulate (phytotoxic). During curing, mesophilic microbes and fungi consume these acids. Calling `seed_germination_test()` or `finalize_compost()` too early reveals low germination or "immature" assessment.
**How discovered**: The assistant runs `seed_germination_test()` immediately when the pile cools and gets GI <50% with an assessment like "The compost is still phytotoxic — more curing needed." The assistant waits and tests again (but the test consumes 10 days, so there is a cost to testing too early). Alternatively, the assistant inspects: when `appearance` becomes `"dark brown, uniform, crumbly — looks like rich soil"` and `smell` is `"earthy, pleasant"`, the compost is nearing readiness.
**Consequence**: Rushing to use the compost before it cures produces poor-quality output. The assistant must learn patience and use observational cues (appearance, smell) to infer readiness rather than relying on a timer.

#### R4 — Adding New Feedstock Mid-Process Resets Phase Progression
**What is hidden**: If the pile has progressed to `"curing"` or `"mature"` and the assistant adds fresh feedstock, the phase resets to `"inactive"`. The fresh material introduces new easily-degradable carbon and nitrogen, restarting the microbial succession from scratch. All accumulated heat-hours are partially discounted (the new material must decompose).
**How discovered**: The assistant lets a pile mature, then adds vegetable scraps to use up leftovers. After adding, `inspect_pile()` shows "fresh ingredients visible, layered" and `measure_temperature()` shows ambient. The assistant must now re-start the entire process.
**Consequence**: The assistant must batch their feedstock additions strategically: add everything at the start, or manage a continuous-feed system knowing it resets progress. This rewards planning across calls rather than ad-hoc additions.

### Constraints (Shared Limits That Accumulate)

#### C1 — Hidden Turn Budget (30 Turns Total)
**What is hidden**: The assistant has a finite pool of 30 turn actions representing physical labor/energy. Each `turn_pile()` call consumes one unit. The remaining budget is partially observable — `turn_pile()` returns "energy remaining: X" but the initial total of 30 is not disclosed (the assistant must infer the total by depleting it).
**How discovered**: After enough turns, `turn_pile()` returns "You have no more energy for turning. The pile must be managed passively from here." The assistant learns the total by observing when depletion occurs across sessions or by testing the limit.
**Consequence**: The assistant must learn to turn judiciously — not too often (waste) nor too rarely (anaerobic conditions). Each turn early in the process when the pile is cold is a turn that cannot be used later during the critical thermophilic phase. This forces strategic allocation.

#### C2 — Hidden Sample Budget (3 Lab Analyses Total)
**What is hidden**: The assistant can only take 3 physical samples per session for precise (`analyze_sample()`) measurements. This is revealed upfront by `take_sample()` returning "No sample containers remaining" after 3 uses.
**How discovered**: Directly — after 3 samples are taken, further attempts are refused.
**Consequence**: The assistant cannot rely on exact C:N readings for every adjustment. They must use `inspect_pile()` qualitative observations to form hypotheses, then selectively deploy one of the 3 samples to confirm or reject a hypothesis. For example, the assistant suspects the pile is too wet (smell = sour, squeeze test = "many drops"), uses one sample on moisture analysis to get the exact number, then adjusts watering accordingly. This forces hypothesis-driven experimentation rather than brute-force measurement.

#### C3 — Cumulative Nitrogen Loss Budget (Permanent Quality Reduction)
**What is hidden**: Every day the pile has a C:N ratio below 20:1 and temperature above 40°C, a fraction of nitrogen is lost as ammonia gas (NH₃). This lost nitrogen is permanently gone — it cannot be recovered. The hidden `total_n_loss_pct` accumulates over the entire session.
**How discovered**: The assistant runs `analyze_sample(sample_id, "npk")` and sees N% lower than expected for the feedstock mix. By comparing the expected nitrogen (from `add_feedstock` records in the log) against the measured nitrogen at different points, the assistant can infer that nitrogen was lost. The smell cue `"ammonia"` during `inspect_pile()` is an early indicator.
**Consequence**: An assistant who overloads with greens (low C:N) produces a hot, fast pile but permanently loses nitrogen, degrading final compost quality. An assistant who balances the C:N ratio properly minimizes loss. The final `finalize_compost()` report shows `total_nitrogen_loss_pct` — the cumulative consequence of every feedstock and turning decision made across the entire session.

## 6. Reference Data

### Feedstock Catalog (Source: Cornell Composting Chemistry, On-Farm Composting Handbook NRAES-54, USDA NRCS Chapter 2)

| Name | Category | C:N Ratio | Moisture% | Carbon% | Nitrogen% | Description |
|---|---|---|---|---|---|---|
| `vegetable_scraps` | green | 17:1 | 75 | 42 | 2.5 | Kitchen vegetable peelings, cores, trimmings. |
| `grass_clippings` | green | 19:1 | 80 | 44 | 2.3 | Fresh lawn clippings. High moisture, decomposes fast. |
| `coffee_grounds` | green | 20:1 | 60 | 50 | 2.5 | Used coffee grounds. Dark, fine-textured. |
| `fresh_manure` | green | 15:1 | 70 | 40 | 2.7 | Well-aged horse/cow manure (not fresh pet waste). |
| `garden_weeds` | green | 30:1 | 70 | 45 | 1.5 | Fresh pulled weeds without seeds. |
| `seaweed` | green | 19:1 | 80 | 38 | 2.0 | Rinsed seaweed, rich in trace minerals. |
| `dry_leaves` | brown | 55:1 | 20 | 50 | 0.9 | Autumn leaves, dry and crispy. |
| `straw` | brown | 75:1 | 15 | 48 | 0.6 | Wheat or oat straw, golden and hollow-stemmed. |
| `wood_chips` | brown | 400:1 | 20 | 50 | 0.1 | Untreated hardwood chips, slow to decompose. |
| `sawdust` | brown | 325:1 | 15 | 48 | 0.15 | Fine wood dust from untreated lumber. |
| `shredded_paper` | brown | 170:1 | 8 | 45 | 0.3 | Non-glossy, non-colored paper, shredded. |
| `pine_needles` | brown | 80:1 | 25 | 50 | 0.6 | Pine or spruce needles, acidic. |

### Initial Seed Data
When the session begins (before any `add_feedstock` call), the pile is empty. There is no seed state. The assistant must build the pile from scratch.

### Phase Transition Thresholds (for implementation — never exposed)
| Phase | Entry Condition | Exit Condition |
|---|---|---|
| `inactive` | pile has mass but <100 cumulative heat-hours above 20°C | cumulative heat-hours ≥100 |
| `mesophilic` | 10–40°C, heat-hours ≥100 | temperature >40°C sustained for 1+ simulated day |
| `thermophilic` | 40–65°C | easily-degradable carbon <15% of original (heat-hours ≥ ~5000) |
| `cooling` | temperature drops below 40°C and does not rise again after turning | temperature stable <30°C for 3+ days |
| `curing` | temperature stable <30°C, organic acids begin decline | organic_acids_level <15 AND days_in_curing ≥20 |
| `mature` | organic_acids_level <15 AND days_in_curing ≥20 | — |

### Squeeze Test → Moisture% Mapping (Source: LSU AgCenter Extension Pub. 3838-C)
| Squeeze Result Text | Moisture Range |
|---|---|
| `"dry and dusty — no drops"` | <40% |
| `"damp but no drops"` | 40–54% |
| `"moist — one or two drops"` | 54–65% (ideal) |
| `"wet — many drops"` | 65–70% |
| `"soggy — streams of water"` | >70% |

### Temperature Phase Categories
| Category | Temperature Range |
|---|---|
| `"cold"` | 0–10°C |
| `"ambient"` | 10–30°C |
| `"mesophilic"` | 30–40°C |
| `"thermophilic (low)"` | 40–50°C |
| `"thermophilic (optimal)"` | 50–65°C |
| `"overheating (danger)"` | >65°C |

### Final Compost Quality Grading (for `finalize_compost()`)
| Grade | C:N Ratio | Phase | Pathogen Kill | GI (if tested) | Nitrogen Loss | Curing Days |
|---|---|---|---|---|---|---|
| Excellent | 10–15:1 | mature | ≥55°C for ≥3 days | ≥80% | <20% | ≥28 |
| Good | 10–20:1 | curing/mature | ≥55°C for ≥3 days | ≥65% | 20–30% | ≥14 |
| Fair | 15–25:1 | curing | ≥55°C for 1–2 days | ≥50% | 30–40% | ≥7 |
| Poor | >25:1 or <8:1 | any other | never reached 55°C | <50% | >40% | <7 |