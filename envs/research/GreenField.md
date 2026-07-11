1. **Direction**
   **GreenField** — An agriculture simulation environment that fills the uncovered "agriculture" domain and provides a **mechanics gap**: a persistent-state farm where soil chemistry, crop-rotation history, pest emergence, and seasonal constraints are hidden and must be uncovered through multi-season experimentation, filling the gap between AlchemistsLaboratory (abstract alchemy) and TMDB/GitHubIssues (documented APIs).

2. **Overview**
   The assistant manages a 4-plot family farm through multiple growing seasons. Each plot owns hidden soil chemistry (N, P, K, pH) that evolves with every crop planted and harvested. Crops have hidden traits — nutrient demands, legume N-fixation, pest susceptibility, root depth, and soil-pH preference — that the assistant must infer by planting, observing growth rates, tracking yields, and using diagnostic tools. A shared **water budget** replenishes daily and forces trade-offs across plots. **Pest pressure** builds silently when related crops are planted consecutively, crossing a threshold into visible infestation that reduces yield unless treated. **Soil compaction** increases when the same crop family is repeated and is relieved by fallow or deep-rooted crops. **Market prices** fluctuate seasonally by crop type. The environment rewards multi-step inference: planting a legume after a heavy feeder should boost the next season's N; liming raises pH which unlocks nutrients; fallow restores compaction but costs a season of production.

3. **Entities**

### Farm
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| farm_id | integer | ≥1, auto | 1 | Unique farm identifier |
| season | string | one of "spring","summer","fall","winter" | "spring" | Current growing season |
| year | integer | ≥1 | 1 | Year counter, increments after winter |
| day | integer | 1–28 | 1 | Current day within the season |
| water_budget | integer | 0–20 | 20 | Shared daily irrigation water. Replenishes to 20 each morning. Each watered plot consumes 5. |
| treasury | float | ≥0 | 50.0 | Money from crop sales |
| pest_alert | boolean | | false | True if any plot's pest_pressure ≥ threshold (0.6) |
| weather | string | one of "drought","normal","wet" | "normal" | Set at season start. Affects water consumption and pest growth rate. |

### Plot
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| plot_id | integer | 1–4 | auto | Unique plot identifier |
| status | string | "fallow","tilled","planted" | "fallow" | Current plot preparation state |
| crop_id | string or null | must be a known crop id | null | What is planted, if anything |
| growth_stage | string or null | "seedling","vegetative","flowering","mature","withered",null | null | Growth stage of planted crop |
| days_until_harvest | integer or null | ≥0 | null | Days remaining before the crop is harvestable |
| days_since_planted | integer | ≥0 | 0 | Tracks age of current crop |
| yield_multiplier | float | 0.0–2.0 | 1.0 | Final multiplier applied at harvest. Computed from soil adequacy, rotation bonus/penalty, pest damage, compaction. |
| pest_pressure | float | 0.0–1.0 (visible once ≥ 0.3) | 0.0 | Hidden below 0.3; visible as "low/moderate/severe" at 0.3+, 0.6+, 0.8+. |
| **soil_N** | float | 0–100 | 50 | **Hidden** — current nitrogen level |
| **soil_P** | float | 0–100 | 60 | **Hidden** — current phosphorus level |
| **soil_K** | float | 0–100 | 40 | **Hidden** — current potassium level |
| **soil_pH** | float | 3.0–8.0 | 6.5 | **Hidden** — soil acidity. Affects nutrient availability via a multiplier curve. |
| **compaction** | float | 0.0–1.0 | 0.1 | **Hidden** — increases by 0.1 per harvest of shallow-root crop; decreases by 0.15 per fallow season or deep-root crop. |
| **rotation_history** | list[string] | max 5 entries | [] | **Hidden** — IDs of last 5 harvested crops. Used for rotation bonus/penalty calculations. |
| **prev_pest_host** | string or null | | null | **Hidden** — last harvested crop's pest family; used for pest carry-over. |

### CropCatalogue (reference data, read-only via examine_crop)
| Field | Type | Description |
|---|---|---|
| id | string | Unique crop key, e.g. "wheat" |
| name | string | Display name |
| season | string | Growing season(s) — "spring","summer","fall","spring_summer","summer_fall","spring_summer_fall" |
| growth_days | integer | Days from planting to maturity |
| base_value | float | Base sell price per unit (modified by market fluctuation) |
| **nutrient_demand_N** | integer | **Hidden** — N units consumed per harvest (range 0–80) |
| **nutrient_demand_P** | integer | **Hidden** — P units consumed per harvest (range 0–60) |
| **nutrient_demand_K** | integer | **Hidden** — K units consumed per harvest (range 0–80) |
| **is_legume** | boolean | **Hidden** — if true, fixes N into soil (+15 N after harvest) |
| **pest_family** | string | **Hidden** — "grass","brassica","solanum","legume","cucurbit","root". Consecutive same-family crops accelerate pest pressure. |
| **root_depth** | string | **Hidden** — "shallow","medium","deep". Deep roots reduce compaction; shallow roots increase it. |
| **optimal_pH_min** | float | **Hidden** — minimum optimal pH |
| **optimal_pH_max** | float | **Hidden** — maximum optimal pH |
| **soil_preference** | string | **Hidden** — "acidic","neutral","alkaline" — determines pH bonus/penalty band |

### Market (reference data, updates each season)
| Field | Type | Description |
|---|---|---|
| prices | dict[string, float] | Current buy prices per unit for each crop. Fluctuates ±30% from base_value based on seasonal supply/demand simulation. |

### SoilTestKit (consumable resource)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| remaining_uses | integer | 0–5 | 3 | Each soil_sample call consumes one use. Refills via purchase (costs 20 currency, gives 3 uses). |

4. **Tools**

### examine_farm()
- **Parameters**: none
- **Behavior**: Returns the farm's overall state: current season, day, year, weather, water_budget, treasury, pest_alert flag. Lists each plot with visible fields: plot_id, status, crop_id (or "fallow"), growth_stage (or null), days_until_harvest (or null), yield_multiplier (shown as a percentage with a qualitative label like "excellent" for >1.5, "good" for 1.0–1.5, "average" for 0.7–1.0, "poor" for <0.7). If pest_pressure ≥ 0.3, shows pest status. Shows market prices for all crops.
- **Returns**: A structured farm report dictionary.
- **Failure conditions**: Never fails.

### examine_plot(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: Returns detailed visible state for a single plot: status, crop_id, growth_stage, days_until_harvest, days_since_planted, yield_multiplier with label, pest_pressure if ≥ 0.3 (qualitative). Additionally returns **textual hints** about hidden state drawn from a hint table, e.g. "The soil feels gritty and dry" (low N), "Earthworms are plentiful" (healthy soil), "The ground is hard underfoot" (high compaction), "A slight sour smell rises from the soil" (low pH). The richness of hints depends on how many times the assistant has used examine_plot on this plot (capped at 4 visits).
- **Returns**: A structured plot report with a `hints` text field.
- **Failure conditions**: If plot_id out of range, returns "Plot not found."

### till_plot(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: If plot status is "fallow", changes to "tilled". Resets compaction by -0.05 (minimum 0). Prepares the plot for planting. If already tilled or planted, returns a message saying so, state unchanged.
- **Returns**: Confirmation message + updated plot status.
- **Failure conditions**: If plot is currently planted with a growing crop, returns "Cannot till a planted plot. Wait until after harvest."

### plant_plot(plot_id, crop_id)
- **Parameters**: plot_id (integer, required), crop_id (string, required)
- **Behavior**: Preconditions: plot status must be "tilled". crop_id must be a known crop from the catalogue. The current season must be within the crop's allowed season(s). If all conditions met: sets crop_id, status="planted", growth_stage="seedling", days_since_planted=0, days_until_harvest=crop's growth_days. Consumes 1 water unit from the farm's water_budget automatically (initial watering). Does NOT advance the day.
- **Returns**: Confirmation with crop name, expected harvest day.
- **Failure conditions**: If plot not tilled: "The plot needs tilling before planting." If wrong season: "This crop cannot be planted in {season}." If water_budget ≤ 0: "Not enough water remaining today to plant." If crop_id not known: "Unknown crop."

### water_plot(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: Precondition: plot must be planted (status="planted") and growth_stage not "mature" or "withered". Consumes 5 water from farm's water_budget. Increments the plot's internal watered_today flag (max 1/day). If the crop receives consistent daily watering, it grows on schedule. Missing a day stalls growth.
- **Returns**: Confirmation message.
- **Failure conditions**: If water_budget < 5: "Not enough water remaining." If plot not planted: "Nothing to water here." If crop already mature: "Crop is ready for harvest."

### apply_amendment(plot_id, amendment_type)
- **Parameters**: plot_id (integer, required), amendment_type (string, required — one of: "nitrogen", "phosphorus", "potassium", "lime", "sulfur")
- **Behavior**: Each amendment has effects on hidden soil state:
  - "nitrogen": adds +20 to soil_N (capped at 100). Costs 10 currency.
  - "phosphorus": adds +15 to soil_P (capped at 100). Costs 12 currency.
  - "potassium": adds +20 to soil_K (capped at 100). Costs 10 currency.
  - "lime": adds +0.5 to soil_pH (capped at 8.0). Costs 15 currency.
  - "sulfur": subtracts -0.5 from soil_pH (minimum 3.0). Costs 15 currency.
  The assistant must have sufficient treasury. Can be applied to any plot regardless of planted status.
- **Returns**: Confirmation, e.g. "Applied lime to Plot 2. Soil pH appears more balanced now."
- **Failure conditions**: If insufficient treasury: "Not enough funds. Need {cost} currency." If amendment_type unknown: "Unknown amendment type."

### harvest_plot(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: Precondition: plot must have crop_id set and growth_stage="mature". If not mature, returns "Crop is not ready yet. {n} days remaining." On harvest:
  1. Computes effective yield = yield_multiplier × base_random_factor(0.8–1.2). Yield_multiplier is final composite of: soil nutrient adequacy (how well N/P/K met demand vs. what pH locked), rotation_bonus/penalty, pest_damage (pest_pressure × -0.5), compaction_penalty (compaction × -0.3).
  2. Deducts crop's nutrient demands from soil_N, soil_P, soil_K (modified by pH-availability factor: at optimal pH, 100% of nutrients are available for deduction; at extremes, less is deducted because less was taken up, but yield also suffers).
  3. If crop is legume (hidden), adds +15 to soil_N.
  4. Appends crop_id to rotation_history (max 5).
  5. Updates compaction: +0.1 if root_depth="shallow", -0.05 if "deep".
  6. Adds treasury += yield × market_price[crop_id].
  7. Resets plot: status="fallow", crop_id=null, growth_stage=null, days_until_harvest=null, days_since_planted=0.
  8. Updates pest_pressure for next planting (see Hidden Mechanics).
- **Returns**: Harvest summary: crop, yield quantity, gross earnings, any bonuses/penalties observed (e.g. "Rotation bonus applied!", "Pest damage reduced yield.", "Soil pH limited nutrient uptake.")
- **Failure conditions**: If plot not mature, state unchanged.

### soil_sample(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: Precondition: SoilTestKit.remaining_uses ≥ 1. Decrements uses by 1. Returns **numeric values** for soil_N, soil_P, soil_K, soil_pH, and compaction — all visible for this one call. Also returns rotation_history. This is the only way to get exact numeric soil readings. If uses reach 0, the tool returns "Soil test kit depleted."
- **Returns**: A full soil report for the plot.
- **Failure conditions**: If kit depleted, returns message. Assistant can use `buy_soil_test_kit()` (costs 20 currency, sets uses=3).

### advance_day(count=1)
- **Parameters**: count (integer, default 1, max 7)
- **Behavior**: Advances the farm clock by `count` days. For each day:
  1. **Growth**: For each planted plot, if watered_today flag is true (or false — growth stalls), increment days_since_planted. If days_since_planted ≥ crop's growth_days, set growth_stage="mature". Growth_stage transitions: seedling (0–25%), vegetative (25–50%), flowering (50–75%), mature (75–100%).
  2. **Water budget**: Reset water_budget to 20. Reset watered_today flags to false for all plots.
  3. **Pest evolution**: For each planted plot, if crop's pest_family matches prev_pest_host of same plot, pest_pressure increases by 0.02/day × weather_mult (drought=0.5, normal=1.0, wet=1.3). If mismatch, pest_pressure decays by -0.01/day (min 0).
  4. **Season transition**: If day exceeds 28, wraps to day 1 of next season. If transitioning from winter to spring, increment year. Seasons cycle: spring→summer→fall→winter→spring.
  5. **Winter die-off**: When entering winter, any non-winter-hardy planted crops wither (status="fallow", crop withered message logged). Winter-hardy crops (wheat, rye — a hidden trait) survive and can be harvested in spring.
  6. **Market update**: On the first day of a new season, market prices recalculate (base_value × (1 + random_fluctuation(-0.3, +0.3))).
  7. **Weather roll**: On first day of a new season, weather is set: 20% drought, 50% normal, 30% wet.
- **Returns**: A day-by-day log of notable events: "Day 3: Plot 2 crops have sprouted. Plot 1 showed signs of pest activity." Summary at end.
- **Failure conditions**: If count > 7, returns "Maximum advance is 7 days at once."

### buy_soil_test_kit()
- **Parameters**: none
- **Behavior**: If treasury ≥ 20, deducts 20 and sets SoilTestKit.remaining_uses=3 (adds 3 to current). If already has uses, stacks to max 9.
- **Returns**: Confirmation.
- **Failure conditions**: If treasury < 20: "Not enough funds."

### examine_crop(crop_id)
- **Parameters**: crop_id (string, required)
- **Behavior**: Returns the **visible** portion of the CropCatalogue entry: id, name, season, growth_days, base_value. No hidden fields are exposed. However, the text description includes subtle hints, e.g. "Wheat is a hardy grass grain that thrives in neutral soils" (hints at pest_family="grass" and soil_preference="neutral").
- **Returns**: Crop info card.
- **Failure conditions**: If crop_id unknown: "Crop not found in catalogue."

### sell_crop(crop_id, quantity)
- **Parameters**: crop_id (string, required), quantity (integer, required)
- **Behavior**: Sells from the assistant's stored harvest inventory. Each harvest adds yield to inventory. Adds quantity × market_price[crop_id] to treasury. Removes quantity from inventory.
- **Returns**: Sale confirmation.
- **Failure conditions**: If insufficient inventory: "You only have {n} units of {crop}."

### set_fallow(plot_id)
- **Parameters**: plot_id (integer, required)
- **Behavior**: If status is "tilled" (unplanted), sets to "fallow". If planted, destroys the current crop (no harvest) and sets to fallow. Gives compaction relief: -0.15. Small soil_N recovery: +2.
- **Returns**: Confirmation.
- **Failure conditions**: If already fallow: "Plot is already fallow."

### get_farm_log()
- **Parameters**: none
- **Behavior**: Returns a paginated log of past actions and notable events (capped at 200 entries). Each entry has a day-stamp and description.
- **Returns**: Log entries.
- **Failure conditions**: Never fails.

5. **Hidden Mechanics**

### RULE 1 — The pH Availability Gate
**What is HIDDEN**: Soil pH does not just affect crop preference — it gates how much of the soil's N, P, and K are actually available for plant uptake. Even if soil_N is 80, if pH is 4.5, only ~40% of that N is usable. The assistant only sees the `yield_multiplier` fluctuate and must infer the cause.

**HOW it is DISCOVERED**: The assistant plants the same crop on two plots that, from soil_sample, show identical N/P/K levels but different pH. Plot A (pH 6.5) produces a good yield, while Plot B (pH 4.5) yields poorly. The harvest message will say "Soil pH limited nutrient uptake" only when the pH-availability factor drops below 0.7. The assistant can probe by applying lime to Plot B, retesting with soil_sample, planting the same crop again, and observing yield improve.

**CONSEQUENCE**: The assistant must learn that applying lime (or sulfur) adjusts pH into the optimal band for the crop they want to grow. A crop with optimal_pH_min/max around 6.0–7.0 grown on soil with pH 5.0 will underperform even with abundant N/P/K. Conversely, applying nitrogen fertilizer to a low-pH plot is wasteful — most of it stays locked in the soil. This forces multi-call inference: sample → identify pH issue → apply lime → wait → re-sample → plant → harvest → confirm improvement.

*Grounding: Based on the Truog (1947) pH-nutrient availability chart and OSU Extension EM9061, which document that P availability drops sharply below pH 6.0 and above pH 7.5, and that Al/Mn toxicity at low pH damages roots.*

### RULE 2 — The Rotation Memory
**What is HIDDEN**: Each plot remembers its last 5 harvested crops (rotation_history). Two hidden sub-rules operate:
- **Same-crop penalty**: If the same crop_id appears twice consecutively, at harvest the nutrient depletion is multiplied by 1.15 (15% extra drain), and yield_multiplier gets -0.15.
- **Same-family pest priming**: If the new crop's pest_family matches the prev_pest_host, pest_pressure starts its daily increment immediately. If there is a mismatch, pest_pressure decays.
- **Legume legacy**: If the rotation_history contains a legume within the last 2 entries, the next non-legume crop gets +10 free soil_N (a "nitrogen credit") on the planting day.

**HOW it is DISCOVERED**: The assistant plants wheat (grass family) in Plot 1, harvests it, then plants wheat again in Plot 1. At the second harvest, the yield_multiplier drops and the message says "Monoculture fatigue: yield reduced." On inspecting with soil_sample, the assistant sees soil_N dropped more than expected. Separately, the assistant plants soybeans (legume) in Plot 2, harvests, then plants corn. The corn's harvest message says "Benefiting from legume nitrogen carry-over." The assistant can verify by checking soil_N before and after.

**CONSEQUENCE**: The assistant must plan multi-season rotations. A naive strategy of planting tomatoes (solanum family) every season leads to escalating pest pressure and soil depletion. A 3-season rotation like: legume (soybean) → grass (corn) → brassica (cabbage) → fallow → repeat, yields better. Discovering the rotation_history (via soil_sample) and tracking pest_family across crops is key.

*Grounding: Based on the FS25 Soil Fertilizer mod's rotation tracking (15% extra depletion for same crop two seasons running, legume N carry-over) and the Ostriv three-nutrient system where crops must be rotated to avoid nutrient exhaustion.*

### RULE 3 — The Pest Pressure Cascade
**What is HIDDEN**: Each plot has a hidden pest_pressure (0.0–1.0) that is invisible below 0.3. It increases only when consecutive crops share a pest_family, and the rate depends on weather (wet weather accelerates). Once pressure exceeds 0.6, it becomes visible as "moderate." At 0.8+ it becomes "severe." At harvest, yield_multiplier is reduced by pest_pressure × 0.5. Additionally, when a severely infested plot (≥0.7) is harvested and then replanted with any crop, 0.15 of the pest_pressure carries over to the new planting — the assistant can't fully "reset" by just harvesting.

**HOW it is DISCOVERED**: The assistant plants corn (grass family) for 3 seasons straight in Plot 1. In season 2, pest_pressure appears as "low" (≥0.3). In season 3, it's "moderate" and the harvest yield is notably lower. The assistant then plants corn again in Plot 1. Even though the previous corn was harvested, pest_pressure doesn't start at 0 — it starts at ~0.15 carry-over. By contrast, Plot 2 which alternates corn→soybean→corn never shows pest activity.

**CONSEQUENCE**: The assistant must learn that (a) rotating crop families is essential, not just crop names, (b) wet seasons require more careful rotation, and (c) a fallow season or planting a non-host crop (different pest_family) allows pest_pressure to decay naturally (-0.01/day). There is no "spray pesticide" tool — pest management is purely through rotation, which forces multi-season planning.

*Grounding: Based on PLOS Computational Biology research on host-pathogen dynamics in crop rotations (Bargués-Ribera & Gokhale 2020), and the USDA ERS analysis showing crop rotation as a primary pest management strategy that disrupts pest life cycles.*

### RULE 4 — The Compaction Gradient
**What is HIDDEN**: Soil compaction (0.0–1.0) increases by +0.1 each time a shallow-rooted crop is harvested and decreases by -0.15 each fallow season or when a deep-rooted crop is harvested. Compaction penalizes yield at harvest by compaction × 0.3. High compaction (≥0.6) also subtly reduces water efficiency: watered plots only count as 50% watered for growth purposes.

**HOW it is DISCOVERED**: The assistant plants lettuce (shallow root) in Plot 1 for 4 straight seasons. The hint text from examine_plot gradually shifts: "The soil is loose" → "The ground feels a bit firm" → "The soil is hard-packed." Harvest yields decline. The assistant then sets the plot fallow for a season and notices yield partially recovers. Or the assistant plants sunflower (deep root) and after harvest the hint says "The soil seems aerated."

**CONSEQUENCE**: The assistant must intersperse deep-rooted crops (sunflowers, alfalfa) or fallow periods between runs of shallow-rooted crops (lettuce, wheat). A purely shallow-root rotation degrades the soil over 3+ seasons in a way that fertilizer alone cannot fix.

*Grounding: Based on IntechOpen research on soil compaction from agricultural equipment (Boland et al. 2022), which documents up to 50% yield reduction from long-term compaction, and the role of deep-rooted cover crops and fallow in remediation.*

### RULE 5 — The Hidden Crop Traits
**What is HIDDEN**: The CropCatalogue entries presented via examine_crop() never show nutrient_demand, is_legume, pest_family, root_depth, optimal_pH_min/max, or soil_preference. These must be inferred from behavior. For example:
- A crop whose harvest consistently leaves soil_N higher than before (legume trait) → it's a legume.
- A crop that thrives on acidic soil (blueberries, potatoes optimal_pH_min=4.5–5.5) vs. one that fails there (alfalfa).
- A crop that, when followed by the same-family crop, triggers pest pressure.
- examine_crop() text includes subtle hints: "Soybeans enrich the soil they grow in" → hints at is_legume=true. "Potatoes prefer the earth slightly sour" → hints at pH preference.

**HOW it is DISCOVERED**: By planting a crop, harvesting, soil_sampling before and after, and comparing soil_N/P/K changes. By noting which crops trigger pest warnings when repeated. By observing yield differences across plots with different pH. The assistant builds a mental (or written) catalogue of actual crop behaviors.

**CONSEQUENCE**: The assistant cannot simply read the crop stats and optimize. They must run experiments: plant crop A, measure soil before/after, plant crop B after, compare. This discovery process spans multiple seasons and requires careful note-taking.

*Grounding: Based on real crop science data from the Tri-State Fertilizer Recommendations (Culman et al. 2020) showing per-crop N/P/K removal rates, and the Ostriv/FS25 games where crop nutrient demands must be learned through experimentation.*

6. **Reference Data**

### Crop Catalogue (12 crops)

| id | name | season | growth_days | base_value |
|---|---|---|---|---|
| wheat | Wheat | spring_summer_fall | 7 | 12 |
| corn | Corn | summer | 10 | 18 |
| soybean | Soybean | summer | 9 | 22 |
| tomato | Tomato | summer | 10 | 30 |
| potato | Potato | spring | 8 | 15 |
| lettuce | Lettuce | spring_fall | 4 | 8 |
| cabbage | Cabbage | spring_fall | 7 | 14 |
| sunflower | Sunflower | summer | 9 | 20 |
| alfalfa | Alfalfa | spring_summer_fall | 6 | 10 |
| rye | Rye | fall_winter | 8 | 11 |
| blueberry | Blueberry | summer | 12 | 45 |
| carrot | Carrot | spring_fall | 6 | 9 |

### Hidden Crop Traits (not exposed by tools, used internally)

| id | N_demand | P_demand | K_demand | is_legume | pest_family | root_depth | pH_min | pH_max | soil_preference |
|---|---|---|---|---|---|---|---|---|---|
| wheat | 30 | 20 | 15 | false | grass | shallow | 5.5 | 7.5 | neutral |
| corn | 40 | 25 | 30 | false | grass | medium | 5.5 | 7.0 | neutral |
| soybean | 10 | 15 | 20 | true | legume | medium | 6.0 | 7.0 | neutral |
| tomato | 25 | 20 | 30 | false | solanum | medium | 5.5 | 6.5 | slightly_acidic |
| potato | 20 | 15 | 35 | false | solanum | shallow | 4.5 | 6.0 | acidic |
| lettuce | 15 | 10 | 20 | false | — | shallow | 6.0 | 7.0 | neutral |
| cabbage | 30 | 15 | 25 | false | brassica | shallow | 6.0 | 7.0 | neutral |
| sunflower | 35 | 25 | 40 | false | — | deep | 5.5 | 7.5 | neutral |
| alfalfa | 5 | 10 | 15 | true | legume | deep | 6.0 | 7.5 | neutral |
| rye | 20 | 15 | 10 | false | grass | medium | 5.0 | 7.0 | slightly_acidic |
| blueberry | 10 | 10 | 15 | false | — | shallow | 4.0 | 5.5 | acidic |
| carrot | 15 | 10 | 25 | false | root | deep | 5.5 | 7.0 | neutral |

*Note: "--" for pest_family means the crop has unique pest chemistry and does not prime the plot for any family (acts as a neutral rotation break).*

### Initial Plot States

| Plot | soil_N | soil_P | soil_K | soil_pH | compaction | rotation_history |
|---|---|---|---|---|---|---|
| 1 | 50 | 60 | 40 | 6.5 | 0.1 | [] |
| 2 | 45 | 55 | 45 | 6.2 | 0.15 | [] |
| 3 | 60 | 50 | 35 | 5.8 | 0.08 | [] |
| 4 | 40 | 65 | 50 | 6.8 | 0.12 | [] |

### Market Price Fluctuation Bands (applied to base_value each season)

| Season | Fluctuation range | Notes |
|---|---|---|
| Spring | -10% to +20% | Early crops (lettuce, carrot) at premium; storage crops at discount |
| Summer | -20% to +10% | Peak harvest for most crops drives prices down |
| Fall | -15% to +25% | Late crops premium; summer crops now scarce |
| Winter | +10% to +30% | Most fresh crops scarce; stored crops (potato, rye wheat) available but at premium |

### Weather Effects Parameter Table

| Weather | Water consumption per watering | Pest growth multiplier | Compaction recovery (fallow) |
|---|---|---|---|
| drought | 1.5× (7.5 instead of 5) | 0.5× | -0.10 per fallow season |
| normal | 1.0× (5) | 1.0× | -0.15 per fallow season |
| wet | 0.5× (2.5, rounded up to 3) | 1.3× | -0.20 per fallow season |