## 1. Direction

**TheRootSystem** — an agricultural farm management environment for the `agriculture` domain, filling the gap of hidden soil chemistry (NPK, pH, organic matter), cryptic pest lifecycles with invisible early stages, and cumulative multi-season crop-rotation mechanics. No existing environment models persistent soil state that evolves across seasons or pest populations with discoverable degree-day thresholds.

## 2. Overview

The assistant manages a small mixed farm with 4 fields over multiple growing seasons. Each field has a hidden **SoilProfile** (Nitrogen, Phosphorus, Potassium, pH, Organic Matter). The assistant must decide what to plant each season, when to fertilize, lime, scout for pests, and apply pesticides — but the outcomes (yield, soil depletion, pest outbreaks) are governed by latent rules the assistant must infer through systematic experimentation. Legumes fix nitrogen; monoculture builds hidden pest pressure; pests pass through a cryptic egg/larval stage before visible damage appears; nutrient availability is pH-gated; and applying too much of one nutrient can antagonize another. The environment rewards discovery of these interlocking systems and penalizes brute-force guessing through a limited annual operational budget.

## 3. Entities

### 3.1 `Farm`
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `farm_id` | string | fixed | "Oakdale Farm" | Identifies the farm |
| `season` | string | one of "spring", "summer", "autumn", "winter" | "spring" | Current growing season |
| `year` | integer | 1–5 | 1 | Current farm year |
| `fields` | list[Field] | exactly 4 | — | The four fields on the farm |
| `operational_budget` | integer | 0–50 | 50 | Seasonal budget consumed by each operation; resets each season. Depleted by every tool call that counts as an "operation" (plant, fertilize, lime, scout, apply_pesticide, soil_test). Advance_season does not cost budget. When budget reaches 0, all non-harvest operations are refused with "Budget exhausted this season." |
| `total_operations` | integer | — | 0 | Cumulative number of all budget-consuming operations across all seasons |
| `weather` | string | one of "dry", "normal", "wet", "hot", "cold" | varies by season | Current season's weather, which affects pest development rates and soil moisture |
| `seed_inventory` | dict[str, int] | maps crop_name to available seed units | see Reference Data | Seeds available for planting, replenished each year (by an unseen "supplier" — never runs out, but budget restricts planting) |

### 3.2 `Field`
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `field_id` | string | "Field-1" through "Field-4" | — | Unique field identifier |
| `soil_profile` | SoilProfile | — | initialized per field (see Reference Data) | Hidden soil chemistry. Only partially visible via `soil_test()`. |
| `current_crop` | string or null | must be a valid crop name from Crop table | null | Crop currently planted in this field |
| `crop_planted_in_season` | string or null | set when planted | null | Which season the crop was planted |
| `growth_stage` | string | null, "seedling", "vegetative", "flowering", "mature" | null | Growth stage of current crop. Advances with season changes. |
| `planted_year` | integer or null | — | null | Year in which the current crop was planted |
| `yield` | float or null | — | null | Set at harvest; computed from soil fertility, pest damage, rotation history, weather |
| `pest_pressure` | PestPopulation | — | hidden object | Hidden pest population state for this field. |
| `rotation_history` | list[string] | max length 5 (last 5 crops) | empty list | Crops previously planted here in reverse chronological order (most recent first). Appended by `plant_crop()`. |
| `visible_pest_signs` | string | null, "mild", "moderate", "severe" | null | Only populated when pest late-larval stage is reached and scouted; otherwise null |
| `weed_level` | float | 0.0–1.0 | 0.2 | Weed pressure; increases each season crop is grown, decreases with fallow. Affects yield. |
| `compost_applied` | boolean | — | false | Whether compost was applied this season (resets each season) |

### 3.3 `SoilProfile` (Hidden — partially revealed by soil_test())
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `nitrogen` | float | 0–100 | varies per field (40–70) | Available nitrogen in kg/ha. Depleted by non-legume crops at species-specific rates. Partially revealed as a qualitative band by soil_test(). |
| `phosphorus` | float | 0–100 | varies per field (30–60) | Available phosphorus. Partially revealed qualitatively. |
| `potassium` | float | 0–100 | varies per field (30–60) | Available potassium. Partially revealed qualitatively. |
| `ph` | float | 4.5–8.5 | varies per field (5.5–7.5) | Soil pH. Given as an exact numeric value by soil_test(). |
| `organic_matter` | float | 0–10 | varies per field (2.0–4.0) | Organic matter percentage. Partially revealed qualitatively. Depleted by tillage, increased by compost. |

### 3.4 `Crop` (Reference Data — stored in a readonly catalog)
| Field | Type | Description |
|---|---|---|
| `name` | string | e.g., "Corn", "Soybean", "Wheat", "Alfalfa", "Potato" |
| `family` | string | Crop family: "grass/cereal", "legume", "solanaceous", "brassica", "root/tuber" |
| `nitrogen_demand` | string | "very_high", "high", "moderate", "low", "fixes" |
| `phosphorus_demand` | string | "high", "moderate", "low" |
| `potassium_demand` | string | "high", "moderate", "low" |
| `growth_duration` | integer | Seasons to mature (1 or 2) |
| `seasons_plantable` | list[string] | Which seasons this crop can be planted in |
| `description` | string | Qualitative description visible via `inspect_crop()` |

### 3.5 `PestPopulation` (Hidden)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `pest_species` | string | "corn_borer", "aphid", "blight_fungus", "root_weevil" | — | Which pest is present in this field. Species differs by crop family. |
| `egg_count` | integer | 0–5000 | 0 | Cryptic stage — invisible to scout_field() |
| `larval_count` | integer | 0–2000 | 0 | Early larval stage — invisible to scout_field() until count exceeds species-specific threshold |
| `late_larval_count` | integer | 0–1000 | 0 | Late larval stage — visible damage begins; scout_field() reports "mild/moderate/severe" based on this |
| `adult_count` | integer | 0–500 | 0 | Adults — visible as insects if scouted |
| `degree_days_accumulated` | float | — | 0 | Accumulated heat units; drives egg→larva→adult transitions each season change |
| `generation_count` | integer | — | 0 | Number of completed pest generations this season |

### 3.6 `PestSpecies` (Reference Data — stored in a readonly catalog)
| Field | Type | Description |
|---|---|---|
| `name` | string | e.g., "corn_borer", "aphid", "blight_fungus", "root_weevil" |
| `target_families` | list[string] | Which crop families this pest attacks |
| `lower_developmental_threshold` | float | Temperature below which development stops (in °C) |
| `degree_days_egg_hatch` | float | DD required for eggs to hatch into larvae |
| `degree_days_larva_mature` | float | DD required for larvae to reach late stage (visible damage) |
| `degree_days_adult` | float | DD required for late larvae to become adults |
| `visible_threshold` | integer | Late larval count at which scout_field() first detects "mild" signs |
| `info` | string | Qualitative description visible via `inspect_pest()` |

## 4. Tools

### 4.1 `get_farm_status()`
- **Parameters**: none
- **Returns**: A dictionary with: current `season`, `year`, `operational_budget` remaining, `weather`, list of fields and for each: `field_id`, `current_crop` (if any), `growth_stage` (if any), `visible_pest_signs` (if any, else null), and a short qualitative soil description ("appears fertile", "looks depleted", etc.).
- **Behavior**: No side effects. Does not cost budget. Always succeeds.

### 4.2 `inspect_crop(crop_name: string)`
- **Parameters**: `crop_name` — one of the crops in the catalog.
- **Returns**: The crop's visible fields: `family`, `nitrogen_demand` (qualitative band), `phosphorus_demand`, `potassium_demand`, `growth_duration`, `seasons_plantable`, and `description`. Does NOT reveal exact nutrient removal rates.
- **Failure**: If `crop_name` is not in the catalog, returns "Unknown crop species."
- **Budget cost**: 0 (informational).

### 4.3 `inspect_pest(pest_name: string)`
- **Parameters**: `pest_name` — one of the pest species in the catalog.
- **Returns**: The pest's visible fields: `target_families`, `lower_developmental_threshold`, and `info` (qualitative description of its lifecycle). Does NOT reveal `degree_days_egg_hatch`, `degree_days_larva_mature`, `degree_days_adult`, or `visible_threshold`.
- **Failure**: If `pest_name` is not in the catalog, returns "Unknown pest species."
- **Budget cost**: 0 (informational).

### 4.4 `plant_crop(field_id: string, crop_name: string)`
- **Parameters**: `field_id` (e.g., "Field-1"), `crop_name` (e.g., "Corn").
- **Behavior**: If field is already planted (current_crop is not null), returns refusal: "Field is already planted. Harvest before replanting." If crop_name is not plantable in the current season (per the crop's `seasons_plantable`), returns refusal: "[Crop] cannot be planted in [season]." Sets `current_crop`, `crop_planted_in_season`, `growth_stage` = "seedling", `planted_year`. Appends crop_name to `rotation_history`. Seeds are always available (assume supplier stock is infinite). Costs 3 budget.
- **Failure modes**: field already occupied; wrong season; budget insufficient.
- **Returns**: Confirmation message with field, crop, and season.

### 4.5 `harvest(field_id: string)`
- **Parameters**: `field_id`.
- **Behavior**: If field has no crop or crop's `growth_stage` is not "mature", returns: "No mature crop to harvest." Otherwise: computes yield based on:
  1. **Base yield** per crop species (see Reference Data).
  2. **Soil fertility multiplier**: average of N, P, K availabilities (each scaled 0.0–1.0) weighted 0.4, × pH_score (1.0 − |pH − 6.75|/6.75, clamped 0–1) weighted 0.3, × OM_score (OM/10) weighted 0.3.
  3. **Crop rotation legacy multiplier**: if the previous crop in rotation history is from the same family as current crop, apply −15% per consecutive same-family planting (monoculture penalty). If the previous crop is a legume and current is a grass/cereal, apply +15% (nitrogen fixation carryover).
  4. **Pest damage multiplier**: if `visible_pest_signs` is "mild" → ×0.85, "moderate" → ×0.65, "severe" → ×0.40.
  5. **Weed multiplier**: ×(1.0 − weed_level × 0.5).
  6. **Weather multiplier**: if weather conditions are adverse for the crop (e.g., "dry" for rice, "wet" for wheat), ×0.80.
  
  Final yield = base_yield × fertility_mult × rotation_mult × pest_mult × weed_mult × weather_mult. Sets `yield`, clears `current_crop`, `growth_stage`, `crop_planted_in_season`, `planted_year`, resets pest_pressure partially, sets weed_level += 0.1. Costs 2 budget.
- **Failure**: If field is empty or crop not mature.
- **Returns**: Yield amount (in tons) and a qualitative comment on the harvest quality.

### 4.6 `soil_test(field_id: string)`
- **Parameters**: `field_id`.
- **Behavior**: Returns field's soil chemistry. `ph` is given as exact numeric value. N, P, K, and OM are returned as **qualitative bands** (not exact numbers):
  - N: "depleted" (0–25), "low" (26–50), "adequate" (51–75), "rich" (76–100)
  - P: same bands
  - K: same bands
  - OM: "poor" (0–2.5), "moderate" (2.6–5.0), "good" (5.1–7.5), "excellent" (7.6–10.0)
  
  The assistant never gets exact NPK/OM numbers — it must infer them by observing yield responses across seasons and comparing soil tests before/after harvests. Costs 2 budget.
- **Failure**: None (invalid field_id returns "Unknown field").
- **Returns**: Dict with qualitative bands, exact pH.

### 4.7 `apply_lime(field_id: string, amount: string)`
- **Parameters**: `field_id`, `amount` — one of "light", "standard", "heavy".
- **Behavior**: Raises soil pH by different amounts depending on amount: "light" → +0.3, "standard" → +0.6, "heavy" → +1.0. Cannot raise pH above 8.0. If pH is already ≥ 7.8, returns: "Soil pH is already near optimal; additional liming would be wasteful." Applies only if field has no crop or crop is at "seedling" stage (lime before planting or early). Costs 4 budget.
- **Failure**: If pH already ≥ 7.8, or budget insufficient, or crop past seedling stage.
- **Returns**: New pH value (exact).

### 4.8 `apply_fertilizer(field_id: string, fertilizer_type: string, rate: string)`
- **Parameters**: `field_id`, `fertilizer_type` — one of "nitrogen", "phosphorus", "potassium", "compost", `rate` — one of "light", "standard", "heavy".
- **Behavior**: Adds nutrients to soil. Effect depends on rate, and on **current pH** (hidden gate). If pH is below 5.5 or above 7.5, only 50% of the applied nutrient becomes available (the rest is "locked up"). If pH is in the optimal band (5.5–7.5), 100% is available. Applied amounts: "light" → +5, "standard" → +10, "heavy" → +20 for NPK. "Compost" adds +3 N, +2 P, +2 K, and +0.5 OM regardless of pH. Cannot exceed 100 on any nutrient. Costs 3 budget (compost costs 4).
- **Failure**: If budget insufficient. If applied to a field with no crop or crop past "flowering" stage, fertilizer efficiency is halved (late application warning). Returns qualitative confirmation of application and new nutrient bands.
- **Returns**: Qualitative "before and after" description of soil state.

### 4.9 `scout_field(field_id: string)`
- **Parameters**: `field_id`.
- **Behavior**: Checks the field for visible pest signs. Returns:
  - If `late_larval_count` < `visible_threshold` (for the pest species): "No visible pest damage detected."
  - If `late_larval_count` ≥ threshold but < 2× threshold: "Mild pest damage observed on [crop]."
  - If between 2× and 4× threshold: "Moderate pest damage — leaves show [species-appropriate symptom]."
  - If ≥ 4× threshold: "Severe infestation — [specific damage description]."
  - Additionally, if `adult_count` > 50, returns: "Adult [pest_name] observed in the field."
  
  Also returns `weed_level` band ("low", "moderate", "high"). Costs 1 budget.
- **Failure**: None.
- **Returns**: Dict with pest and weed observations.

### 4.10 `apply_pesticide(field_id: string, pesticide_type: string)`
- **Parameters**: `field_id`, `pesticide_type` — one of "insecticide", "fungicide", "herbicide".
- **Behavior**: 
  - "insecticide": Reduces larval and adult pest counts by 80%. Does NOT affect eggs (hidden consequence — eggs are protected inside plant tissue or soil). Only effective if pest is in larval or adult stage.
  - "fungicide": Reduces fungal blight by 90%.
  - "herbicide": Reduces weed_level by 60% (set to max(0, weed_level × 0.4)).
  
  If applied when pest populations are below visible threshold (i.e., pest is in cryptic egg stage only), the pesticide has no visible effect — returns "Applied, but no pests were observed." (This is how the assistant discovers the hidden egg stage.) Costs 5 budget.
- **Failure**: If budget insufficient. If field has no crop.
- **Returns**: Confirmation of application and the resulting pest/weed state (qualitative).

### 4.11 `fallow(field_id: string)`
- **Parameters**: `field_id`.
- **Behavior**: Leaves the field unplanted for the current season. During fallow:
  - Soil N recovers by +5 (natural replenishment, legumes don't apply).
  - Weed_level decreases by 0.1.
  - Organic_matter increases by +0.2 (root decomposition).
  - Pest populations decay by 30% (no host crop).
  
  Sets current_crop = null. Costs 0 budget (fallow is free).
- **Failure**: If field already planted, returns: "Field is currently planted. Harvest first or wait."
- **Returns**: Confirmation of fallow period.

### 4.12 `advance_season()`
- **Parameters**: none.
- **Behavior**: Advances the farm by one season. Cycle: spring → summer → autumn → winter → spring (next year). On each advance:
  1. **Weather roll**: Randomly select weather for the new season from a weighted distribution (e.g., spring: 60% normal, 20% wet, 10% dry, 10% cold).
  2. **Growth stage advancement**: For each planted field, advance growth_stage (seedling → vegetative → flowering → mature). If growth_duration is 2 seasons, some crops need two seasons to mature.
  3. **Pest development**: For each field with a crop from a pest-targeted family, add degree_days based on weather (hot weather adds more DD). Check thresholds: if DD ≥ egg_hatch threshold → eggs → larvae; if DD ≥ larva_mature → larvae → late_larvae; if DD ≥ adult → late_larvae → adults (some adults lay new eggs). Each generation cycle adds eggs.
  4. **Nutrient depletion**: For each field with a crop, deplete N, P, K based on crop-specific rates (hidden).
  5. **Budget reset**: Reset operational_budget to 50.
  6. **Soil changes**: pH drifts −0.05 per season (acidification from rain). If weather is "wet", pH drift is −0.1. If "dry", drift is −0.02.
  
  Increments `total_operations` by 0 (this is not an "operation" per se, but the season counter used for time tracking may advance from other fields).
  
  Returns a narrative summary of the season's events: weather, notable pest developments, crop stage changes, and any alarming observations.
- **Failure**: None.

### 4.13 `record_note(note_text: string)`
- **Parameters**: `note_text` — free text.
- **Behavior**: Appends note to an internal notes list. Not interpreted by the environment. Meta-tool for the assistant. Returns "Note recorded."

## 5. Hidden Mechanics

### 5.1 — Rule: pH-Gated Nutrient Availability

**What is hidden**: When the assistant applies N, P, or K fertilizer, the actual nutrient increase in the soil depends on the current pH. Below pH 5.5 or above pH 7.5, only 50% of the applied nutrient becomes plant-available — the rest is "locked up" in unavailable chemical forms (phosphorus fixed by aluminum in acid soils; micronutrient tie-up in alkaline soils). The assistant knows the exact pH from `soil_test()` but does NOT know the availability threshold.

**How it is discovered**: The assistant applies fertilizer (say, phosphorus at "standard" rate to Field-1, which has pH 5.0). The return message gives a qualitative before/after band. If P was "low" before, it may still read "low" after — the assistant does not see the full numerical increase. The assistant hypothesizes that pH affects uptake and tests by:
- Applying lime to raise pH above 5.5 on Field-1, waiting a season, then re-testing.
- Comparing yield on Field-1 vs Field-2 (which had pH 6.5) after identical fertilization.
- Running an experiment: lime one field, fertilize both identically, harvest and compare yields.

**Consequence**: The assistant learns that liming is not just about fixing acidic soil — it unlocks the value of fertilizer investment. Without proper pH, fertilizer spending is wasted. This creates a multi-step puzzle: test soil → identify low pH → apply lime → wait → fertilize → harvest.

### 5.2 — Rule: Crop Rotation Legacy (Monoculture Penalty & Legume Bonus)

**What is hidden**: When the same crop family is planted consecutively in a field, a hidden "monoculture fatigue" penalty accumulates. Conversely, planting a legume (soybean, alfalfa, beans) before a heavy-feeding grass/cereal (corn, wheat) gives a yield bonus the following season. The assistant sees only the rotation_history list (crop names) but does NOT know the family-based rules or the magnitude of penalties/bonuses.

**How it is discovered**: 
- The assistant plants Corn in Field-1 in Year 1, harvests ~5 tons. Plants Corn again in Year 2, harvests ~4.2 tons. The assistant notices yield decline despite similar soil chemistry and no visible pests. The third consecutive Corn planting yields ~3.5 tons. The assistant hypothesizes a monoculture penalty.
- Alternatively, the assistant plants Soybean (legume) in Field-2, harvests it, then plants Wheat in the next season. The wheat yield shows a noticeable boost (+15%) compared to a control Field-3 where wheat followed wheat.
- By cross-referencing rotation_history with yield outcomes across multiple fields over multiple seasons, the assistant infers the family-based rule.

**Consequence**: The assistant must plan multi-year rotations, not just single-season decisions. The optimal strategy involves alternating families (e.g., legume → cereal → brassica → fallow) rather than planting the highest-value crop every season. This creates a planning horizon spanning multiple years.

### 5.3 — Rule: Cryptic Pest Lifecycle (Degree-Day Development)

**What is hidden**: Pest populations progress through hidden stages (egg → early larva → late larva → adult) driven by accumulated degree-days (DD), which depend on weather. The egg and early larval stages are invisible to `scout_field()`. Only when late larvae reach a species-specific count threshold does visible damage appear — by which point significant yield loss has already occurred. The assistant knows the pest's lower developmental threshold (from `inspect_pest()`) but NOT the DD requirements for each stage or the visible threshold.

**How it is discovered**: 
- The assistant plants Corn in Field-1, scouts it weekly (via `advance_season()` and `scout_field()`). Initially: "No visible pest damage." In mid-season (after a hot summer advancement): "Mild pest damage — leaves show lesions." The assistant applies insecticide. At harvest, yield is still reduced (e.g., ×0.85). The damage occurred before visible signs appeared.
- In a subsequent trial, the assistant applies insecticide *preventively* right after planting (when scout shows no signs) and gets a full yield. This reveals that invisible stages were present.
- By tracking temperature/weather patterns and correlating with when damage appears, the assistant can infer degree-day thresholds. For example: pest appears after "hot" summer but not after "cool" summer. The assistant learns that weather (degree-day accumulation) drives pest development.

**Consequence**: Pest management requires *proactive* rather than reactive action. The assistant must infer the pest lifecycle timing from weather data and apply controls in the cryptic window, not after visible damage appears. This is a classic IPM principle — "spray by the calendar/degree-day, not by symptom" — discovered through trial and error.

### 5.4 — Rule: Egg Protection from Insecticide

**What is hidden**: Insecticides kill larval and adult pests but do NOT kill eggs. Eggs are protected (laid inside plant tissue or under leaf surfaces). After an insecticide application kills all visible larvae/adults, the eggs already present can hatch into a new generation, seemingly "re-infesting" the crop.

**How it is discovered**: The assistant sees visible pest damage at "moderate" level on Field-1, applies insecticide, and `scout_field()` reports: "Pest population greatly reduced. No visible damage." The assistant advances the season. At the next scout: "Mild pest damage detected." The crop was re-infested despite no new external source. The assistant hypothesizes that eggs survived and hatched.

**Consequence**: A single insecticide application is insufficient if eggs were already laid. Effective pest control requires either: (a) multiple timed applications to catch each egg-hatch wave, or (b) applying early in the season before eggs are laid (preventive), or (c) rotating crops to break the pest lifecycle entirely. This drives home the value of an integrated approach rather than relying solely on reactive spraying.

### 5.5 — Constraint: Operational Budget

**What is hidden**: Each season, the assistant has a limited budget of 50 operation points. Every action (plant, fertilize, lime, scout, pesticide, soil test) costs points. `advance_season()` and `harvest()` are cheap or free. The budget resets each season, but early overspending in a season leaves the farm vulnerable mid-season.

**How it is discovered**: The assistant tries to do everything in one season — plant 4 fields, test all soils, fertilize all, lime some, scout weekly — and around operation 10–15 gets: "Budget exhausted this season. No further operations possible." The assistant must then `advance_season()` (which resets budget) but at the cost of time passing and pests developing unchecked.

**Consequence**: This forces prioritization. The assistant cannot simply brute-force by testing every field every season and applying everything. It must decide: Do I test soil in Field-1 this season or save the budget for fertilizer? Do I scout or apply preventive pesticide? This creates genuine trade-offs and rewards the assistant for developing efficient strategies (e.g., testing only when necessary, using rotation instead of fertilizer, scouting strategically).

### 5.6 — Rule: Legume Nitrogen Fixation (Cumulative Soil Benefit)

**What is hidden**: Legume crops (soybean, alfalfa, beans) fix atmospheric nitrogen through root nodule symbiosis. This not only meets their own N needs but leaves residual N in the soil for the next crop. The effect is cumulative — a well-managed legume crop leaves more N than a poorly managed one.

**How it is discovered**: The assistant plants Soybean in Field-1, harvests it, does NOT fertilize, tests soil before and after. The soil test shows N went from "adequate" to "adequate" or "rich" (net gain or no depletion, unlike a non-legume which would show depletion). Then the assistant plants Wheat in the same field and notices the wheat yield is +15% higher than when wheat follows wheat in Field-2. If the assistant had planted a heavy feeder (corn) after the legume, the boost would be even more dramatic.

**Consequence**: The assistant discovers that planting legumes strategically before heavy-feeding crops is a natural, free fertilization strategy. This incentivizes multi-year rotation planning and reduces reliance on purchased fertilizer (saving budget for other needs). It ties together the rotation mechanic and the soil fertility mechanic.

### 5.7 — Rule: Nutrient Antagonism (Potassium Locking Out Magnesium)

**What is hidden**: When potassium (K) levels in soil are very high (above 80), they interfere with the plant's ability to absorb magnesium (Mg), even if Mg is present in the soil. Mg deficiency symptoms can appear despite adequate Mg levels. The environment models this through a yield penalty when K > 80: the yield multiplier for soil fertility is reduced by an additional 10% (hidden Mg antagonism penalty).

**How it is discovered**: The assistant repeatedly applies potassium fertilizer to Field-1 (which starts with K at 55). After 3 heavy applications over 3 seasons (K rises to ~85), the assistant notices that Field-1's yield is declining even though NPK readings look fine and pH is optimal. The assistant tests an adjacent field with similar soil but lower K and gets better yields. The assistant hypothesizes that excessive K causes a problem. The only way to fix it is to stop applying K and let the crop deplete it (or rotate with a K-demanding crop like potato).

**Consequence**: This teaches the assistant that more fertilizer is not always better — there are diminishing returns and even penalties for over-application. The assistant must calibrate inputs carefully rather than maximally applying everything.

## 6. Reference Data

### 6.1 Crops Catalog

| Name | Family | N Demand | P Demand | K Demand | Growth Duration | Plantable Seasons | Base Yield (tons) |
|---|---|---|---|---|---|---|---|
| Corn | grass/cereal | very_high | moderate | moderate | 2 | spring | 5.0 |
| Wheat | grass/cereal | high | low | moderate | 2 | autumn, spring | 3.5 |
| Soybean | legume | fixes | moderate | moderate | 2 | spring, summer | 2.5 |
| Alfalfa | legume | fixes | moderate | high | 3 | spring, summer | 3.0 (hay) |
| Potato | root/tuber | high | high | very_high | 2 | spring | 6.0 |
| Cabbage | brassica | high | moderate | moderate | 2 | spring, autumn | 4.0 |
| Beans | legume | fixes | low | moderate | 1 | spring, summer | 1.5 |
| Oats | grass/cereal | moderate | low | low | 1 | spring | 2.5 |
| Canola | brassica | high | moderate | high | 2 | autumn | 2.0 |
| Clover (cover) | legume | fixes | low | moderate | 1 | spring, autumn | 0 (green manure) |

### 6.2 Pest Species Catalog

| Name | Target Families | Lower Threshold (°C) | Info |
|---|---|---|---|
| corn_borer | grass/cereal | 10 | "A moth whose larvae bore into cereal stalks. Larvae are hidden inside stems." |
| aphid | legume, brassica, solanaceous | 5 | "Small sap-sucking insects that multiply rapidly in warm weather." |
| blight_fungus | solanaceous, legume | 8 | "A fungal pathogen that thrives in wet conditions. Spores spread by rain splash." |
| root_weevil | legume, root/tuber | 7 | "Beetle whose larvae feed on root nodules and underground plant tissue." |

**Hidden values (per pest, not revealed):**

| Pest | DD Egg→Larva | DD Larva→Late | DD Late→Adult | Visible Threshold (late larvae count) |
|---|---|---|---|---|
| corn_borer | 120 | 200 | 350 | 50 |
| aphid | 80 | 140 | 220 | 100 |
| blight_fungus | 100 | 180 | 300 | 30 |
| root_weevil | 150 | 250 | 400 | 40 |

### 6.3 Initial Soil Profiles (Hidden, per Field)

| Field | N | P | K | pH | OM |
|---|---|---|---|---|---|
| Field-1 | 55 | 42 | 48 | 6.2 | 3.0 |
| Field-2 | 62 | 35 | 55 | 5.8 | 2.5 |
| Field-3 | 48 | 55 | 38 | 7.0 | 3.5 |
| Field-4 | 35 | 28 | 60 | 5.2 | 2.0 |

### 6.4 Nutrient Depletion Rates (Hidden, per crop per season)

| Crop | N Drain | P Drain | K Drain |
|---|---|---|---|
| Corn | −12 | −5 | −5 |
| Wheat | −8 | −3 | −4 |
| Soybean | +3 (fixation) | −4 | −4 |
| Alfalfa | +5 (fixation) | −4 | −8 |
| Potato | −10 | −8 | −12 |
| Cabbage | −8 | −4 | −5 |
| Beans | +4 (fixation) | −2 | −3 |
| Oats | −5 | −2 | −2 |
| Canola | −10 | −5 | −8 |
| Clover | +6 (fixation) | −1 | −2 |

### 6.5 Weather Distribution (per season)

| Season | Normal | Wet | Dry | Hot | Cold |
|---|---|---|---|---|---|
| spring | 60% | 20% | 10% | 5% | 5% |
| summer | 40% | 15% | 20% | 20% | 5% |
| autumn | 55% | 25% | 10% | 5% | 5% |
| winter | 50% | 15% | 5% | 0% | 30% |

### 6.6 DD Accumulation by Weather

| Weather | DD Added Per Season |
|---|---|
| hot | +180 |
| normal | +120 |
| wet | +100 |
| dry | +90 |
| cold | +40 |

### 6.7 Pest Starting States (per field, hidden)

All fields start with zero pest populations except:
- Field-3: starts with corn_borer eggs = 200 (cryptic; Field-3 starts empty but if corn is planted there, borer will develop)