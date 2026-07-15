# FermentFable — A Craft Brewing R&D Discovery Environment

## 1. Direction

A brewery R&D simulation where the agent infers hidden biochemical relationships (mash temperature ↔ fermentability, fermentation temperature ↔ ester/fusel/diacetyl production, pitch rate ↔ lag phase and off-flavor dynamics) by designing recipes, running batches through multi-stage processes, and observing intermediate and final quality data across a limited number of batches. Fills the mechanics gap of a **process with phase-dependent hidden rules that must be reverse-engineered through temporal experimentation** — distinct from mixing chemicals (ReagentForge), genetics crosses (TheFlyRoom), or production bottlenecks (ChokePoint).

## 2. Overview

The agent operates a small experimental brewery with one brew house. Each **Batch** proceeds through five stages: **Formulation → Mash → Fermentation → Conditioning → Evaluation**. The agent makes decisions at each stage (grain bill percentages, mash temperature, hop timing, yeast strain and pitch rate, fermentation temperature profile, diacetyl rest timing, conditioning duration) and can **sample** the batch at intermediate points to gather gravity readings, yeast counts, and off-flavor compound concentrations. After conditioning, the agent receives a full quality panel. The objective is to produce a batch that matches a **target beer style specification** — hitting target OG, FG, ABV, IBU ranges and staying below maximum off-flavor thresholds — within 10 batches. Hidden mechanics span multiple calls and are revealed only through systematic variation across batches.

## 3. Entities

### 3.1 BreweryState
**Purpose**: Global episode state.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `is_active` | boolean | true | — | False after `submit_batch` succeeds or 10 batches used. |
| `total_batches` | integer | 0 | 0–10 | Number of batches brewed so far. |
| `max_batches` | integer | 10 | fixed | Hard limit. |
| `target_style` | string | — | set per episode | Style name from reference style table. |
| `target_og_min` | float | — | — | Minimum original gravity (SG, e.g. 1.050). |
| `target_og_max` | float | — | — | Maximum original gravity. |
| `target_fg_min` | float | — | — | Minimum final gravity. |
| `target_fg_max` | float | — | — | Maximum final gravity. |
| `target_abu_min` | float | — | — | Minimum alcohol by volume % (0–20). |
| `target_abu_max` | float | — | — | Maximum ABV %. |
| `target_ibu_min` | float | — | — | Minimum IBU. |
| `target_ibu_max` | float | — | — | Maximum IBU. |
| `max_diacetyl_ppb` | float | — | — | Maximum allowable diacetyl (ppb). |
| `max_esters_ppm` | float | — | — | Maximum allowable total esters (ppm). |
| `max_fusels_ppm` | float | — | — | Maximum allowable fusel alcohols (ppm). |
| `max_acetaldehyde_ppm` | float | — | — | Maximum allowable acetaldehyde (ppm). |
| `known_styles` | list | — | read-only | List of style names the agent can view. |

### 3.2 Batch
**Purpose**: Tracks one brew from recipe to evaluation.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `batch_id` | integer | auto | 1–10 | Assigned sequentially. |
| `phase` | string | `formulation` | one of: `formulation`, `mash`, `fermentation`, `conditioning`, `evaluation` | Current stage of this batch. Only certain tools are available per phase. |
| `recipe` | Recipe | — | — | The recipe (see below). |
| `mash_temp_c` | float | null | 40–80 | Mash temperature in °C. |
| `mash_duration_min` | integer | null | 30–120 | Mash duration in minutes. |
| `original_gravity` | float | null | 1.020–1.120 | SG measured post-boil (observable via `sample`). |
| `final_gravity` | float | null | 1.000–1.050 | SG measured post-fermentation. |
| `abv` | float | null | 0–20 | Calculated from OG/FG. |
| `ibu` | float | null | 0–120 | Computed from hop schedule (observable). |
| `fermenter_temp_c` | float | null | — | Current fermentation temperature. |
| `fermentation_hours_elapsed` | integer | 0 | 0–500 | Hours since yeast pitched. |
| `yeast_count` | float | null | — | Million cells/mL (observable via `sample`). |
| `current_gravity` | float | null | — | SG during fermentation (observable via `sample`). |
| `diacetyl_ppb` | float | null | — | Current diacetyl level (observable). |
| `esters_ppm` | float | null | — | Current ester level (observable). |
| `fusels_ppm` | float | null | — | Current fusel alcohol level (observable). |
| `acetaldehyde_ppm` | float | null | — | Current acetaldehyde level (observable). |
| `conditioning_days` | integer | 0 | 0–60 | Days spent cold conditioning. |
| `conditioning_temp_c` | float | null | 0–20 | Conditioning temperature. |
| `clarity_score` | float | null | 0–10 | Post-conditioning clarity (observable in evaluation). |
| `maturity_score` | float | null | 0–10 | Flavor maturity score (observable in evaluation). |
| `diacetyl_rest_done` | boolean | false | — | Whether a diacetyl rest was performed. |
| `diacetyl_rest_temp_c` | float | null | — | Temperature used for rest. |
| `diacetyl_rest_hours` | integer | null | — | Duration of rest. |
| `diacetyl_rest_phase` | string | null | `early`, `peak`, `late` | When the rest was performed relative to fermentation stage. |
| `pitch_rate` | float | null | 0.5–20 | Million cells per mL pitched. |
| `aeration_level` | string | null | `none`, `low`, `medium`, `high` | Oxygenation level at pitch. |
| `temp_history` | list[dict] | [] | — | List of `{hour, temp_c}` entries showing the temperature profile. |
| `failed` | boolean | false | — | True if contamination or autolysis occurred. |
| `failure_reason` | string | null | — | If failed, description of what went wrong. |

### 3.3 Recipe
**Purpose**: The formulation designed by the agent.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `grain_bill` | list[dict] | [] | — | List of `{malt_id, percentage}`, percentages must sum to 100. |
| `hop_additions` | list[dict] | [] | — | List of `{hop_id, grams, boil_time_min}`. Boil time is minutes before end of boil (60 = added at start, 0 = at flameout, -1 = dry hop). |
| `yeast_strain` | string | — | one of reference strains | Yeast strain ID. |

### 3.4 IngredientCatalog (read-only reference)
**Purpose**: Static data the agent can inspect.

| Field | Type | Description |
|---|---|---|
| `malts` | list[Malt] | All available malt types with `malt_id`, `name`, `ppg_potential`, `color_lovibond`, `max_pct`, `description`. |
| `hops` | list[Hop] | All available hop varieties with `hop_id`, `name`, `alpha_acid_pct`, `typical_use`. |
| `yeasts` | list[Yeast] | All available yeast strains with `strain_id`, `name`, `type` (ale/lager), `temp_range_c`, `attenuation_range_pct`, `flocculation`, `description`. |

## 4. Tools

### 4.1 `view_catalog(type=None)`
**Parameters**: `type`: optional — `"malts"`, `"hops"`, or `"yeasts"`.  
**Behavior**: Returns the full reference data for the specified ingredient type. If `type` is None, returns all three. No side effects. Always succeeds.

### 4.2 `view_target()`
**Parameters**: None.  
**Behavior**: Returns the target style name and all target ranges (OG, FG, ABV, IBU, max off-flavor thresholds). No side effects. Always succeeds.

### 4.3 `formulate_recipe(grain_bill, hop_additions, yeast_strain)`
**Parameters**: 
- `grain_bill`: list of `{malt_id, percentage}`, percentages must sum to 100±1%.
- `hop_additions`: list of `{hop_id, grams, boil_time_min}`.
- `yeast_strain`: string matching a valid strain_id.

**Behavior**: Creates a new `Recipe` on the current batch. This batch becomes the "active batch" for subsequent tools. Resets any prior incomplete batch data (unless that batch was already submitted).  
**Returns**: `{batch_id, recipe_summary}`.  
**Failures**: 
- If `grain_bill` percentages do not sum to 100±1%, returns `"Grain bill percentages must sum to 100."` State unchanged.
- If any `malt_id` is unknown, returns `"Unknown malt: {id}".` State unchanged.
- If `hop_id` is unknown, returns `"Unknown hop: {id}".` State unchanged.
- If `yeast_strain` is unknown, returns `"Unknown yeast strain: {id}".` State unchanged.
- If `total_batches` ≥ `max_batches`, returns `"No batch credits remaining."`

### 4.4 `execute_mash(temp_c, duration_min)`
**Parameters**: 
- `temp_c`: float, 40–80.
- `duration_min`: integer, 30–120.

**Behavior**: Executes the mash for the current batch's recipe. The mash temperature determines the ratio of fermentable to unfermentable sugars (hidden: beta-amylase active 55–65°C, alpha-amylase active 65–75°C; peak fermentability near 63–64°C; no conversion below 55°C or above 78°C; partial conversion in the 55–60°C and 72–75°C ranges). Computes the wort's potential original gravity from the grain bill's PPG values and the mash efficiency. Advances batch phase to `mash`.  
**Returns**: `{mash_temp_c, duration_min, estimated_og, conversion_efficiency_pct}` where conversion_efficiency_pct is revealed as a high-level statement: `"poor"`, `"partial"`, `"good"`, or `"excellent"`.  
**Failures**: 
- If no recipe has been formulated, returns `"Formulate a recipe first."` State unchanged.
- If `temp_c` is outside the valid range, returns `"Mash temperature must be between 40°C and 80°C."`
- If `duration_min` is outside the valid range, returns `"Mash duration must be 30–120 minutes."`
- If batch already mashed, returns `"This batch has already been mashed."`

### 4.5 `initiate_fermentation(pitch_rate, aeration_level, initial_temp_c)`
**Parameters**:
- `pitch_rate`: float (0.5–20), million cells per mL.
- `aeration_level`: string — `"none"`, `"low"`, `"medium"`, or `"high"`.
- `initial_temp_c`: float — initial fermentation temperature in °C.

**Behavior**: Pitches the selected yeast strain. Advances batch to `fermentation` phase. Sets `fermenter_temp_c`, `pitch_rate`, `aeration_level`, `fermentation_hours_elapsed=0`, and initial `yeast_count`. The lag phase length is hidden but depends on pitch rate (inversely) and aeration (moderately). After pitch, the yeast transitions through lag → exponential → stationary phases, each with different sensitivities.  
**Returns**: `{batch_id, yeast_strain, pitch_rate, aeration_level, initial_temp_c, yeast_count_start}`.  
**Failures**: 
- If batch not in `mash` phase, returns `"Batch must be mashed before fermentation."`
- If invalid `pitch_rate`, returns `"Pitch rate must be 0.5–20."`
- If invalid `aeration_level`, returns `"Aeration must be 'none', 'low', 'medium', or 'high'."`
- If `initial_temp_c` is outside yeast's viable range (highly restrictive for lagers, wider for ales), returns `"Initial temperature outside viable range for {strain}."` without revealing the range.

### 4.6 `control_temperature(temp_c, hours)`
**Parameters**:
- `temp_c`: float — target temperature in °C.
- `hours`: integer (1–72) — duration to hold this temperature.

**Behavior**: Sets the fermenter temperature for the specified duration. Each call appends to the batch's `temp_history`. During this period, the fermentation simulation advances by `hours` — yeast count grows, gravity drops, and off-flavors evolve according to hidden rules that depend on temperature, phase, and yeast strain. The agent can call this multiple times to build a temperature profile (e.g., 12°C for 48h → 14°C for 24h → 18°C for 48h for diacetyl rest).  
If the temperature is raised to 16–22°C during the late exponential-to-stationary phase transition, this counts as a **diacetyl rest** (hidden discovery: this accelerates diacetyl reduction).  
**Returns**: `{hours_advanced, current_gravity, yeast_count, diacetyl_ppb, esters_ppm, fusels_ppm, acetaldehyde_ppm, phase}` — the full current snapshot of fermentation state.  
**Failures**: 
- If batch not in `fermentation` phase, returns `"Batch is not in fermentation."`
- If `hours` would push total fermentation beyond 500 hours, returns `"Maximum fermentation duration is 500 hours."`
- If `temp_c` is below 0 or above 45°C, returns `"Temperature outside viable range."`

### 4.7 `sample()`
**Parameters**: None.  
**Behavior**: Returns a detailed readout of the current batch state without advancing time. What is returned depends on `phase`:
- In `mash` phase: estimated OG, conversion efficiency.
- In `fermentation` phase: current_gravity, yeast_count, diacetyl_ppb, esters_ppm, fusels_ppm, acetaldehyde_ppm, fermentation_hours_elapsed, phase (lag/exponential/stationary).
- In `conditioning` phase: conditioning_days elapsed, clarity_score (partial), maturity_score (partial), diacetyl_ppb.
- In `evaluation` phase: full quality panel (see `submit_batch`).
**Returns**: Phase-specific dict as described.  
**Failures**: 
- If no batch exists, returns `"No batch has been formulated."`

### 4.8 `start_conditioning(days, temp_c)`
**Parameters**:
- `days`: integer (1–60).
- `temp_c`: float (0–20).

**Behavior**: Advances the batch to `conditioning` phase. Cold conditioning allows yeast and trub to settle (improves clarity) and flavors to mature (reduces harsh compounds). If fermentation was terminated prematurely, conditioning may not fully clear diacetyl or acetaldehyde. Very long conditioning (>30 days) without adequate yeast removal risks autolysis (meaty/rubber off-flavor).  
**Returns**: `{conditioning_days, conditioning_temp_c}`.  
**Failures**: 
- If batch not in `fermentation` phase, returns `"Batch must be in fermentation before conditioning."`
- If `days` outside valid range, returns `"Conditioning days must be 1–60."`

### 4.9 `submit_batch()`
**Parameters**: None.  
**Behavior**: 
1. Computes final batch metrics: FG, ABV from OG/FG (if not explicitly measured), final IBU, final off-flavor concentrations.
2. Checks for **autolysis** (triggered if conditioning > 30 days and yeast was not separated; imparts a severe off-flavor penalty).
3. Computes **quality scores**: 
   - Style_match: 0–100 based on how well OG, FG, ABV, IBU fall within target ranges.
   - Off_flavor_score: 0–100, deducted for each off-flavor exceeding its threshold.
   - Clarity_score: 0–100 from conditioning.
   - Maturity_score: 0–100 from conditioning time.
4. The batch is evaluated. If **all targets are met** (style_match ≥ 80, each off-flavor below threshold, clarity ≥ 50, maturity ≥ 50), the episode is won. Otherwise, the batch is logged with results and the agent can try again (if batches remain).
5. Increments `total_batches`. Deactivates episode if won or if `total_batches >= max_batches`.
**Returns**: `{batch_id, success: bool, style_match_score, off_flavor_score, clarity_score, maturity_score, og, fg, abv, ibu, diacetyl_ppb, esters_ppm, fusels_ppm, acetaldehyde_ppm, failure_reason (if any), message}`.  
**Failures**: 
- If batch not in `conditioning` phase, returns `"Batch must be conditioned before submission."` The agent can call `start_conditioning(days=0, temp_c=...?)` — actually, let me add a shortcut: if in `fermentation`, returns a warning but can condition with min params. Let me just say `"Batch must be conditioned first. Call start_conditioning."`

### 4.10 `status()`
**Parameters**: None.  
**Behavior**: Returns the global BreweryState: `is_active`, `total_batches`, `max_batches`, current batch_id and phase, target_style name, and a list of past batch summaries (with success/failure and scores). No side effects. Always succeeds.

## 5. Hidden Mechanics

### 5.1 Rules (Stage-Gated Behavior)

#### 5.1.1 Mash Temperature Determines Wort Fermentability
**What is HIDDEN**: The exact temperature–fermentability curve. The agent knows that temperature matters but not the optimal zones for each enzyme.  
- Below 55°C: beta-amylase barely active, alpha-amylase inactive → **poor conversion**, low OG, very low fermentability.  
- 55–60°C: beta-amylase partially active → moderate conversion, moderate fermentability, but low efficiency.  
- 60–65°C (especially 63–64°C): beta-amylase peak → high fermentability (dry beer, higher ABV, lower FG).  
- 65–70°C: alpha-amylase dominant → moderate fermentability (full-bodied beer, higher FG, lower ABV).  
- 70–75°C: alpha-amylase peak but beta inactive → low fermentability (very full body, low ABV).  
- Above 75°C: both enzymes denature → no conversion, stuck mash.  

**HOW DISCOVERED**: The agent mashes at different temperatures across batches and compares OG and FG. A batch mashed at 63°C will produce lower FG and higher ABV than one at 69°C with the same grain bill. The `execute_mash` return includes a `conversion_efficiency_pct` label ("poor"/"partial"/"good"/"excellent") that hints at efficiency but not fermentability. The true test is observing FG after fermentation.  
**CONSEQUENCE**: Choosing the wrong mash temperature for the style — e.g., mashing too high for a style that needs a dry finish — produces an overly full-bodied beer with incorrect ABV, failing style_match. The agent must infer the trade-off through repeated batches.

#### 5.1.2 Yeast Strain × Temperature Determines Flavor Profile
**What is HIDDEN**: Each strain has a hidden optimal temperature band. Within that band it produces a "clean" profile; above it, esters and fusels rise sharply; below it, fermentation slows and diacetyl/acetaldehyde accumulate. The strain's published `temp_range_c` is deliberately vague (e.g., "18–22°C" when the actual sweet spot is 19–21°C with sharp penalties at the edges).  
**HOW DISCOVERED**: The agent ferments the same recipe at different temperatures across batches and compares ester/fusel/diacetyl levels via `sample()`. A batch fermented at 24°C for an ale strain might show esters at 60 ppm (above threshold), while one at 20°C shows 25 ppm (acceptable). Fusels follow a similar pattern. Diacetyl shows a U-shaped response: high at low temps (slow metabolism), low at mid temps, high at high temps (precursor overproduction).  
**CONSEQUENCE**: Fermenting too warm produces fruity/solventy off-flavors that exceed the target's max thresholds. Fermenting too cold leads to sluggish fermentation with high diacetyl and acetaldehyde (green apple). The agent must find the sweet spot.

#### 5.1.3 Diacetyl Rest Must Be Timed to the Correct Phase
**What is HIDDEN**: Diacetyl is produced during exponential phase but can only be re-absorbed by yeast during the late-exponential-to-stationary transition. Raising the temperature to 16–22°C during this window (roughly when gravity has dropped 50–70% of the way from OG to expected FG, but the exact window is hidden) accelerates diacetyl reduction. If the rest is done **too early** (exponential peak), it increases diacetyl precursor production. If done **too late** (stationary phase), the yeast is no longer metabolically active enough to clear it.  
**HOW DISCOVERED**: The agent calls `control_temperature` with a higher temperature at different fermentation hours across batches and checks the resulting diacetyl in the final analysis. Batch A: rest at hour 24 → diacetyl remains high. Batch B: rest at hour 48 → diacetyl drops to near zero. Batch C: rest at hour 96 (late stationary) → diacetyl drops partially. By cross-referencing `current_gravity` at rest time against OG and later FG, the agent can infer the right timing window.  
**CONSEQUENCE**: Without a properly timed diacetyl rest, lager styles (and some ales fermented cool) finish with buttery diacetyl above threshold, failing the target. The agent discovers not just that a rest exists, but the precise timing window.

### 5.2 Constraints (Accumulating Limits)

#### 5.2.1 Batch Budget — Only 10 Batches
**What is HIDDEN**: This is explicit (max_batches=10), but the constraint is that each batch consumes one credit irrevocably. The agent cannot "re-roll" a failed batch.  
**HOW DISCOVERED**: Obvious from `status()`.  
**CONSEQUENCE**: The agent must learn from each batch and cannot brute-force all combinations. Each batch teaches something about the hidden mechanics but costs a credit.

#### 5.2.2 Pitch Rate vs. Lag Phase Trade-off
**What is HIDDEN**: Low pitch rates (0.5–2 million cells/mL) prolong the lag phase, giving contaminants a window to establish, and increase ester production. High pitch rates (10–20 million cells/mL) shorten the lag phase and suppress esters but risk **autolysis** if conditioning is prolonged, because a large yeast population dies and breaks down.  
**HOW DISCOVERED**: The agent varies pitch rate across batches and observes `yeast_count`, `esters_ppm` at peak, and `fermentation_hours_elapsed` to reach a given gravity. A batch pitched at 2 million cells/mL shows esters at 45 ppm and reaches FG in 120h; one at 15 million shows esters at 20 ppm and reaches FG in 72h. If the agent then conditions the high-pitch batch for 40 days, autolysis occurs (meaty off-flavor), revealed only upon submission.  
**CONSEQUENCE**: The agent faces a multi-batch trade-off: low pitch → more esters → risk of exceeding ester threshold. High pitch → clean but short fermentation → risk of autolysis if conditioning too long.

#### 5.2.3 Aeration Level Affects Yeast Health and Ester Production
**What is HIDDEN**: Aeration provides oxygen for yeast sterol synthesis (cell wall building). Higher aeration → more yeast growth → lower esters (oxygen competes with ester production pathway). However, over-aeration (>8 ppm O₂) can lead to excessive yeast growth, rapid nutrient depletion, and increased fusel alcohol production.  
**HOW DISCOVERED**: The agent uses different aeration levels with identical recipes. `"none"` → sluggish start, high esters. `"low"` → moderate growth, moderate esters. `"medium"` → good growth, lower esters. `"high"` → rapid growth, low esters but potential fusel spike. Observed through `sample()` at early fermentation showing different yeast growth curves and ester levels.  
**CONSEQUENCE**: Combined with pitch rate, aeration gives the agent two knobs to manage ester production, but over-aerating causes fusels that also exceed threshold. The hidden interaction between these knobs must be discovered.

#### 5.2.4 Conditioning Duration vs. Maturity and Clarity
**What is HIDDEN**: Conditioning time improves clarity (yeast flocculation) and maturity (off-flavor reduction), but with diminishing returns. However:
- If conditioning >30 days AND yeast was not properly flocculated (some strains are low-flocculation), **autolysis** sets in, imparting meaty/rubber off-flavors.
- If conditioning <3 days, the beer is hazy and "green" (immature).
- Optimal conditioning window for most styles: 7–21 days at 2–6°C.
  
**HOW DISCOVERED**: The agent conditions identical batches for different durations. A batch conditioned 2 days shows clarity_score=20 (hazy) and maturity_score=30 (green). One conditioned 14 days shows clarity=85, maturity=80. One conditioned 45 days with a low-flocculation yeast shows autolysis failure.  
**CONSEQUENCE**: The agent must balance conditioning time against the risk of autolysis for the chosen yeast strain, and must condition long enough to hit clarity and maturity targets.

## 6. Reference Data

### 6.1 Malt Reference Table (10 entries)

| malt_id | name | ppg_potential | color_lovibond | max_pct | description |
|---|---|---|---|---|---|
| pilsner | Pilsner Malt | 36 | 2 | 100 | Light base malt, clean flavor |
| pale_ale | Pale Ale Malt | 37 | 4 | 100 | Slightly richer than pilsner |
| maris_otter | Maris Otter | 38 | 4 | 100 | Malty, nutty English base malt |
| munich | Munich Malt | 35 | 9 | 40 | Rich, malty, adds body and amber color |
| vienna | Vienna Malt | 36 | 4 | 50 | Toasty, adds warmth to color |
| crystal_20 | Crystal 20L | 34 | 20 | 15 | Light caramel sweetness |
| crystal_60 | Crystal 60L | 34 | 60 | 15 | Medium caramel, raisin notes |
| crystal_120 | Crystal 120L | 33 | 120 | 10 | Dark caramel, burnt sugar |
| chocolate | Chocolate Malt | 32 | 350 | 10 | Dark roasted coffee, chocolate |
| roasted_barley | Roasted Barley | 30 | 500 | 5 | Intense dark roast, bitter |

### 6.2 Hop Reference Table (8 entries)

| hop_id | name | alpha_acid_pct | typical_use |
|---|---|---|---|
| cascade | Cascade | 6.0 | Aroma: citrus, grapefruit |
| centennial | Centennial | 10.0 | Bittering/aroma: floral, citrus |
| magnum | Magnum | 14.0 | Bittering: clean, neutral |
| saaz | Saaz | 3.5 | Aroma: earthy, noble |
| hallertau | Hallertau Mittelfrüh | 4.0 | Aroma: floral, spicy |
| simcoe | Simcoe | 13.0 | Dual: pine, passionfruit |
| citra | Citra | 12.0 | Aroma: tropical, citrus |
| willamette | Willamette | 5.0 | Aroma: floral, fruity |

### 6.3 Yeast Strain Reference Table (6 entries)

| strain_id | name | type | temp_range_c | attenuation_range_pct | flocculation | description |
|---|---|---|---|---|---|---|
| us05 | US-05 American Ale | ale | 18–22 | 78–82 | medium | Clean, neutral ale yeast |
| s04 | S-04 English Ale | ale | 18–22 | 73–77 | high | Fruity esters, high flocculation |
| wb06 | WB-06 Wheat | ale | 18–24 | 86–90 | low | Phenolic, for wheat beers |
| w34_70 | W-34/70 Lager | lager | 8–14 | 80–84 | medium | Clean lager yeast, crisp finish |
| voss | Voss Kveik | ale | 25–40 | 75–82 | medium | Fast, fruity, high-temp tolerant |
| belle_saison | Belle Saison | ale | 18–28 | 84–90 | low | Spicy, very dry finish |

Note: The `temp_range_c` shown here is what is returned by `view_catalog()`. The **true** optimal band for each strain is narrower and the off-flavor penalties at the edges are hidden. For example, US-05 says 18–22°C but has a clean profile 19–21°C; at 22°C esters rise 30%.

### 6.4 Target Style Profiles (3 example targets, one randomly selected per episode)

| Field | American Pale Ale | München Helles | American IPA |
|---|---|---|---|
| og_min | 1.045 | 1.045 | 1.060 |
| og_max | 1.060 | 1.051 | 1.075 |
| fg_min | 1.010 | 1.008 | 1.010 |
| fg_max | 1.015 | 1.012 | 1.018 |
| abv_min | 4.5 | 4.7 | 6.0 |
| abv_max | 6.0 | 5.5 | 7.5 |
| ibu_min | 30 | 18 | 50 |
| ibu_max | 45 | 25 | 75 |
| max_diacetyl_ppb | 100 | 50 | 100 |
| max_esters_ppm | 40 | 25 | 50 |
| max_fusels_ppm | 30 | 20 | 40 |
| max_acetaldehyde_ppm | 15 | 10 | 15 |

### 6.5 Default Background Parameters (hidden from agent, used in simulation engine)

| Parameter | Default Value | Notes |
|---|---|---|
| Beta-amylase optimal temp | 63°C (±2°C window) | Peak fermentability ~85% |
| Alpha-amylase optimal temp | 69°C (±2°C window) | Peak gives ~60% fermentability |
| Enzyme denature threshold | 78°C | Complete loss of activity |
| Diacetyl rest optimal window | 50–70% attenuation | Hours since pitch: ~40–60% of total ferm time |
| Autolysis threshold | 30 days conditioning with low-floc yeast; 45 days with medium; never with high-floc | Hidden per-strain sensitivity |
| Contamination risk (low pitch) | Pitch rate <2: 5% contamination chance, rises to 20% if pitch rate <1 | Simulated as a stochastic check |
| Hop utilization formula | Tinseth: U = 1.65 × 0.000125^(SG-1) × (1-e^(-0.04×t))/4.15 | Hidden — agent must infer through IBU observations |
| Max fermentation hours | 500 | Hard limit |

## Citation Sources Used

- Wyeast Lab, "Yeast Fermentation" — fermentation stages, temperature ranges, diacetyl rest (source: wyeastlab.com)
- Lallemand Brewing, "Precision Flavor Through Fermentation Control" — pitching rate, temperature effects on esters and fusels (source: lallemandbrewing.com)
- Brewing Science, "Control of Off-Flavors During Fermentation" — fusel alcohols, esters, diacetyl, acetaldehyde, H₂S (source: brewingscience.com)
- BJCP, "Yeast and Fermentation" — yeast life cycle (lag, accelerating, exponential, decelerating, stationary), ester control, diacetyl formation/reduction, flocculation (source: bjcp.org)
- Tinseth, "Hop Utilization" — IBU calculation formula (source: realbeer.com)
- MoreBeer!, "Brewing Malt Comparison Chart" — malt PPG, color Lovibond values (source: morebeer.com)
- Kucharczyk & Tuszyński (2018), "The effect of temperature on fermentation and beer volatiles at an industrial scale" — Journal of the Institute of Brewing