1. **Direction**
**CropCycle** — an agricultural crop-rotation management simulation in the uncovered `agriculture` domain, filling the gap for a complex hidden-mechanics world where the agent must infer interdependent soil chemistry, crop rotation penalties, pest buildup, companion planting effects, and fertilizer dynamics across multiple growing cycles through repeated cycles of planting, observing yields, testing soil, and adjusting strategy.

2. **Overview**
The agent manages a small farm with 4 fields across a growing season divided into Spring, Summer, Fall, and Winter cycles. Each field has hidden soil chemistry (Nitrogen, Phosphorus, Potassium, pH, Organic Matter). The agent chooses what crop to plant in each field each Spring, then advances through the season observing yields and qualitative soil reports. The objective is to achieve a target yield across all fields for 3 consecutive years while maintaining soil health above a minimum threshold — without knowing exact nutrient values, pest pressures, or the precise depletion/recovery rates of crops and fertilizers. Hidden mechanics — including crop-specific nutrient extraction, monoculture pest buildup, forecrop-dependent yield bonuses, companion planting adjacency effects, fallow recovery rates, and fertilizer diminishing returns — must be inferred by systematically varying planting decisions, observing yield changes, testing soil, and forming hypotheses over multiple annual cycles.

3. **Entities**

**FarmState**
- *purpose*: Top-level simulation state.
- *fields*: list[Field], list of 4 Field objects, indices 0-3.
- *current_season*: string, one of "spring", "summer", "fall", "winter". Initially "spring".
- *current_year*: integer, 1–15. Starts at 1, increments when season wraps winter→spring.
- *total_years_completed*: integer, number of full years elapsed.
- *weather_pattern*: string, "dry" or "wet", assigned randomly per episode at start. Hidden from agent; affects natural pest mortality and rain leaching rates.
- *consecutive_successful_years*: integer, years where all fields met target yield and avg_soil_health >= threshold.
- *is_active*: boolean, true while episode runs.
- *calls_used*: integer.
- *call_limit*: integer, default 250.

**Field**
- *purpose*: A tillable plot with independent soil chemistry and planting history.
- *field_id*: string, e.g. "field_0" through "field_3".
- *nitrogen*: float, 0.0–100.0, initial 50–70 (randomized per episode). Hidden; only qualitative category observable via test_soil.
- *phosphorus*: float, 0.0–100.0, initial 40–60. Hidden.
- *potassium*: float, 0.0–100.0, initial 40–60. Hidden.
- *ph*: float, 4.0–8.0, initial 5.5–6.5. Hidden; affects nutrient availability (nutrients less available below 5.5 or above 7.5).
- *organic_matter*: float, 1.0–10.0, initial 2.0–4.0. Hidden; increases slowly via fallow/cover crops, buffers pH swings and slows leaching.
- *current_crop*: string or null, the crop planted this season, one of: "wheat", "corn", "soybean", "potato", "sunflower", "alfalfa", "fallow", "cover_crop_clover". Null if unplanted.
- *planted_this_year*: boolean, true if a crop was planted this year.
- *yield*: float, 0.0–100.0, set at harvest (end of summer). Observable.
- *pest_pressure*: float, 0.0–1.0, hidden. Accumulates each year when same crop family is planted; decays during fallow/different crop.
- *weed_pressure*: float, 0.0–1.0, hidden. Increases each year; reduced by certain crops and fallow with tillage.
- *crop_history*: list[string], last 5 crops planted (including "fallow"). Used to compute rotation bonuses/penalties.
- *target_yield*: float, the minimum yield needed for this field to count as successful this year. Depends on crop type. Observable.
- *soil_health_score*: float, 0.0–1.0, computed from N, P, K, pH, OM, pest_pressure, weed_pressure. Not directly observable; only a qualitative category via test_soil.

**CropType** (reference data, not mutable)
- *purpose*: Defines the properties of each plantable crop.
- *name*: string, one of the crop names.
- *family*: string — "cereal" (wheat, corn), "legume" (soybean, alfalfa), "root" (potato), "oilseed" (sunflower), "cover" (cover_crop_clover).
- *n_demand*: float, nitrogen extracted at harvest (0–30).
- *p_demand*: float, phosphorus extracted (0–20).
- *k_demand*: float, potassium extracted (0–25).
- *ph_tolerance*: (float, float), acceptable pH range.
- *base_yield*: float, yield when all conditions perfect (100).
- *pest_host*: boolean, whether this crop hosts the pest that builds up.
- *good_forecrops*: list[string], crops that provide a yield bonus when planted before this one.
- *bad_forecrops*: list[string], crops that incur a yield penalty when planted before this one.
- *companion_bonus*: string or null, the crop that gives a yield bonus when planted in an adjacent field.
- *companion_penalty*: string or null, the crop that gives a yield penalty when adjacent.
- *weed_suppression*: float, 0.0–1.0, how much this crop suppresses weeds (higher = more suppression).
- *n_fixation*: float, nitrogen added to soil per season (only for legumes/cover, 0 for others).

4. **Tools**

**plant_crop(field_id, crop)**
- *parameters*: field_id (string, required), crop (string, required — one of the crop names or "fallow").
- *behavior*: Plants the specified crop in the field for the current year. Can only be called in Spring. If the field already has a crop planted this year, returns "Field [id] already planted with [crop] this season." If season is not Spring, returns "Planting can only be done in Spring." Sets planted_this_year = true. If crop is "fallow", the field is left unplanted, which allows nutrient recovery. If crop is "cover_crop_clover", it's a legume cover crop that fixes nitrogen and suppresses weeds but produces no harvestable yield.
- *return*: Confirmation message: "Planted [crop] in [field_id]." Returns the updated field status as a dict.
- *fails*: Invalid field_id returns "Unknown field." Invalid crop name returns "Unknown crop."

**advance_season(count=1)**
- *parameters*: count (integer, 1–4, default 1).
- *behavior*: Advances the simulation forward by the specified number of seasons. Each season has effects:
  - **Spring→Summer**: Crops grow. Nutrient uptake begins (partial). Weeds grow. Pest population reproduces if host crop present.
  - **Summer→Fall**: Harvest occurs (end of Summer). Yield is computed based on: base_yield × nutrient_availability_factor × ph_factor × rotation_factor × pest_factor × weed_factor × companion_factor. After harvest, nutrients are depleted based on crop's n_demand/p_demand/k_demand. Pest pressure and weed pressure are updated. Crop history is updated.
  - **Fall→Winter**: Soil recovery processes. Fallow fields recover nutrients faster. Rain leaching occurs (more in wet years, less in dry). Organic matter slowly builds.
  - **Winter→Spring**: Year increments. Pest pressure naturally decays (faster in dry/cold winters, slower in wet/mild). Nutrients get a small spring boost from microbial activity. Budget may be implicitly tracked.
  - At any season boundary, if weather is "wet", rain leaching reduces N and K by 5–15%; if "dry", leaching is 0–5%.
- *return*: Dict with: current_season, current_year, events list (e.g., "field_0: harvested 72.3 bushels of wheat", "field_2: pest pressure increased", "field_1: moderate rain leaching"), yield values per field if harvest occurred, any warnings (e.g., "field_3: soil pH is acidic — nutrient availability reduced").
- *fails*: If count < 1 or > 4, returns "Invalid season count. Use 1–4."

**test_soil(field_id)**
- *parameters*: field_id (string, required).
- *behavior*: Returns a qualitative soil analysis report. Does NOT reveal exact numeric values. Uses fuzzy categories:
  - N, P, K: "depleted" (<20), "low" (20–40), "moderate" (40–60), "sufficient" (60–80), "abundant" (80–100)
  - pH: "acidic" (<5.5), "slightly acidic" (5.5–6.5), "neutral" (6.5–7.5), "alkaline" (>7.5)
  - Organic Matter: "poor" (<2), "moderate" (2–5), "rich" (>5)
  - Pest Pressure: "low" (<0.25), "moderate" (0.25–0.5), "high" (0.5–0.75), "severe" (>0.75)
  - Weed Pressure: "low" (<0.25), "moderate" (0.25–0.5), "high" (0.5–0.75), "severe" (>0.75)
  - Also returns last 3 crops planted, rotation_status ("good", "neutral", "poor", "monoculture"), and a text note: e.g., "Soil is acidic — lime recommended to unlock nutrients."
- *return*: Dict with all qualitative fields.
- *fails*: Invalid field_id returns "Unknown field."

**apply_fertilizer(field_id, fertilizer_type, amount)**
- *parameters*: field_id (string, required), fertilizer_type (string, required — one of: "npk_balanced", "nitrogen_only", "phosphorus_only", "potassium_only", "lime", "compost"), amount (string, required — "light", "moderate", "heavy").
- *behavior*: Applies the specified fertilizer to the field. Effects:
  - "npk_balanced": Adds moderate N, P, K. Heavy application has diminishing returns (second heavy application in same year adds only 60% of the first).
  - "nitrogen_only": Adds substantial N. If over-applied (heavy in consecutive seasons), can acidify soil (-0.2 pH).
  - "phosphorus_only": Adds P. P binds tightly to soil and doesn't leach much.
  - "potassium_only": Adds K. K leaches readily, especially in wet weather.
  - "lime": Raises pH by 0.3–0.8 depending on amount. Only effective if pH < 7.0. Has no effect on nutrients directly but unlocks existing nutrients.
  - "compost": Boosts organic matter moderately, adds small amounts of N, P, K. Slow-release.
  - Nutrient addition values: light = +10 to relevant nutrient(s), moderate = +20, heavy = +35. But if soil pH < 5.5 or > 7.5, nutrient uptake from fertilizer is reduced by 40% (hidden mechanic: "lime first, then fertilize").
  - Over-fertilization: if a field receives heavy fertilizer twice or more in a single year, a runoff event may occur (50% chance in wet year, 10% in dry) that reduces nutrients in adjacent fields by 5–10%.
- *return*: Confirmation with qualitative result, e.g., "Applied moderate nitrogen fertilizer to field_0. Soil nitrogen now sufficient."
- *fails*: Invalid field_id, fertilizer_type, or amount returns descriptive error. Cannot be applied during Winter. Cannot be applied if soil is frozen (Winter returns "Fertilizer application not possible in Winter.")

**get_field_history(field_id)**
- *parameters*: field_id (string, required).
- *behavior*: Returns full planting history (last 5 years: year, crop, yield) and any fertilizer applications recorded. No side effects.
- *return*: Dict with history arrays.
- *fails*: Invalid field_id.

**survey_landscape()**
- *parameters*: none.
- *behavior*: Returns a high-level overview of all fields: current crop per field, last yield, qualitative soil summary per field, current season/year. No side effects.
- *return*: Dict with current_state (season, year, weather — but weather is hidden), fields array with summary per field.

**check_goal_progress()**
- *parameters*: none.
- *behavior*: Returns the current goal status: whether each field met its target yield in the most recent harvest, average soil health across fields (qualitative), consecutive_successful_years count, and whether the yearly goal has been achieved. No side effects.
- *return*: Dict.

**declare_success()**
- *parameters*: none.
- *behavior*: Checks win condition: consecutive_successful_years >= 3. If true, returns success message and sets is_active = false. If false, returns "Goal not yet met — need 3 consecutive successful years. Current streak: [N]."
- *fails*: Can only be called at end of year (winter or spring). If called mid-year, returns "Wait until end of year to evaluate."

5. **Hidden Mechanics**

### Rules

**R1 — pH Lock on Nutrient Availability**
- *What is hidden*: Soil pH acts as a gatekeeper: when pH is below 5.5 (acidic) or above 7.5 (alkaline), all fertilizer applications and natural nutrient uptake are only 60% effective. The agent sees "sufficient" nitrogen on a soil test but poor yields, and must infer that pH is blocking availability.
- *How discovered*: The agent plants a crop, fertilizes heavily, tests soil showing "sufficient" nutrients, yet yield is lower than expected. Applying lime raises pH and the next season's yield jumps even without additional fertilizer. The pattern across multiple fields with different pH levels reveals the relationship. test_soil gives a qualitative pH reading ("acidic", "slightly acidic") and a cryptic note "nutrient availability may be limited" when pH is out of range.
- *Consequence*: The agent must learn to prioritize liming before fertilizing. Wasting fertilizer on acidic soil produces marginal gains, leading to budget/resource waste across multiple seasons before the root cause is identified.

**R2 — Crop Rotation Yield Modulation (Forecrop Effects)**
- *What is hidden*: Every crop has a hidden list of "good forecrops" (crops that, when planted in the previous year, boost current yield by 5–15%) and "bad forecrops" (crops that reduce yield by 5–20%). These are not documented anywhere. For example, soybean planted after corn gets a 10% bonus; potato planted after sunflower gets a 15% penalty. The effect is computed from the last 2 years of crop history, not just 1.
- *How discovered*: The agent plants soybean in field_0 after corn → yield is 82 (above baseline). Next year, plants soybean again after soybean → yield drops to 58 (monoculture penalty + bad forecrop). Switch to wheat after soybean → yield 73 (neutral). The agent must systematically vary sequences across fields and compare yields to map out the forecrop preference matrix.
- *Consequence*: Optimal yield requires planning 2–3 years ahead. A hasty planting decision creates ripple effects on future seasons. The agent must maintain diverse crop histories across different fields to compare and contrast.

**R3 — Monoculture Pest Buildup**
- *What is hidden*: Planting the same crop (or same-family crop) in a field for two or more consecutive years causes hidden pest_pressure to accumulate. Pest_pressure grows by +0.15 after second consecutive planting, +0.1 each additional year, up to a cap of 0.9. Pest_pressure multiplies yield penalty: yield *= (1.0 - pest_pressure * 0.5). A single year of a different crop (or fallow) reduces pest_pressure by 0.3. Two years reduces by 0.5 total.
- *How discovered*: The agent plants wheat in field_0 for 3 consecutive years. Year 1 yield = 70. Year 2 yield = 63. Year 3 yield = 47. test_soil shows pest_pressure rising from "low" to "moderate" to "high". Rotating to soybean the next year brings yield back up despite no fertilizer change. The decay pattern (pest drops more after year 1 of rotation than year 2) can be inferred by testing soil after each season.
- *Consequence*: Monoculture is a slow trap — the penalty grows gradually and may not be obvious until year 3 when yield crashes. Recovery takes 1–2 years of rotated crops, so the agent must plan recovery well in advance of the goal deadline.

**R4 — Legume Nitrogen Fixation Carryover**
- *What is hidden*: When a legume (soybean, alfalfa, cover_crop_clover) is planted, it fixes atmospheric nitrogen, adding +10–15 N to the soil by harvest time. However, this fixed nitrogen is only available to the *next* season's crop, not the current one. Additionally, if a non-legume follows a legume, it gets an extra +0.5 N/day boost during the first 3 days of spring (simplified as a one-time +5–8 N bonus at spring start).
- *How discovered*: The agent plants alfalfa in field_0, tests soil N as "moderate" after harvest (it actually increased from planting). Next spring, even without any fertilizer, the field tests as "sufficient" in N. A crop planted after alfalfa yields higher than expected. Meanwhile, same crop after wheat shows lower N. The agent must connect the legume planting → higher next-year N → better yields.
- *Consequence*: Legumes become a natural fertility strategy, but their benefit is delayed by a full season. This rewards forward planning and creates a natural 2-year rhythm (legume → heavy-feeding crop).

**R5 — Companion Planting Adjacency Effect**
- *What is hidden*: Crops in adjacent fields influence each other. Certain pairs receive a yield bonus when planted next to each other (e.g., corn and soybean: +8% to both; potato and sunflower: -10% to potato). The effect is computed at harvest using the adjacency graph of fields (field_0 adjacent to field_1 only; field_1 adjacent to field_0 and field_2; etc.). The effect is symmetric but not always equal magnitude for both crops.
- *How discovered*: The agent plants corn in field_1 and soybean in field_2 one year → both yield higher than expected. Next year, reverses the planting order → same boost. Then plants corn in field_1 and potato in field_2 → corn yield normal, potato yield slightly reduced. Systematically testing all adjacency pairs across fields reveals the hidden compatibility matrix. The effect is also detectable because it only manifests when both adjacent fields are planted (fallow next to a crop gives no bonus/penalty).
- *Consequence*: This forces the agent to consider the *spatial* arrangement of crops, not just the temporal rotation. A locally optimal rotation sequence may be suboptimal if it pairs antagonistic crops in adjacent fields.

### Constraints

**C1 — Fertilizer Diminishing Returns and Burn**
- *Hidden constraint*: Each field has a hidden "fertilizer_saturation" counter that resets at year end. The first fertilizer application in a year is 100% effective. The second is 70% effective. The third is only 40% effective. Additionally, if the total nutrient added exceeds 80 points in a single year AND weather is dry, there is a 25% chance of "fertilizer burn" — yield penalty of -15% that year. If weather is wet, heavy fertilization causes runoff: adjacent fields lose 5–10% of their nutrients.
- *How discovered*: The agent applies heavy fertilizer to a field three times in one year. First application shows good response. Second shows less improvement. Third shows minimal change and the yield is actually lower than expected. Comparing season notes across years, the agent sees that heavy fertilization followed by dry weather triggered a "burn" event. Adjacent fields mysteriously show slight nutrient drops after heavy fertilization of a neighbor.
- *Consequence*: More is not always better. The agent must learn to apply moderate, timely fertilizer rather than dumping it all at once. This creates a resource allocation problem across four fields with a shared implicit budget.

**C2 — Shared Seasonal Labor Constraint**
- *Hidden constraint*: Each season has a hidden "labor_points" pool that starts at 100 and is shared across all fields. Each tool call that modifies a field (plant_crop, apply_fertilizer) consumes labor points (plant = 20, fertilizer = 10 per field). When labor points reach 0 in a season, further operations are refused with the message "No available labor for this season." Labor points reset each Spring.
- *How discovered*: The agent tries to plant all 4 fields and fertilize all 4 in the same Spring. After planting 4 fields (80 labor) and fertilizing 2 fields (20 labor), the third fertilizer call is refused. The pattern cannot be attributed to budget or season — the agent must recognize it's a per-season action budget. Testing reveals that labor resets at Spring (can plant again next year). The exact allocation (20 per plant, 10 per fertilize) must be inferred by observing how many operations succeed before refusal.
- *Consequence*: The agent cannot do everything in one season. Trade-offs must be made: plant all fields but fertilize none, or plant only 3 fields and fertilize them well. This interacts with all other hidden mechanics — for example, choosing between planting a legume (fixes N for next year) vs. applying fertilizer (immediate N boost) when labor is tight.

**C3 — Weather-Dependent Pest Dynamics**
- *Hidden constraint*: Pest pressure decay at winter depends on the hidden weather pattern. In "dry" years, winter pest decay is 0.3 (pests die more in cold/dry). In "wet" years, winter pest decay is only 0.1 (mild/wet winters help pests survive). This means monoculture penalties accumulate faster and decay slower in wet years. The weather pattern is fixed for the entire episode but unknown to the agent.
- *How discovered*: The agent plants the same rotation sequence in two different episodes. In one episode, pest pressure after 2 years of wheat reaches "moderate" (0.35). In another episode, same sequence reaches "high" (0.55). Comparing across episodes reveals the hidden weather variable. Within an episode, the agent can notice that winter always produces the same decay rate — suggesting a persistent hidden parameter rather than random variation. Checking against test_soil notes ("Pest pressure: moderate" → next spring "Pest pressure: low" in dry episodes vs. still "moderate" in wet) across multiple winters confirms the pattern.
- *Consequence*: The agent must adapt strategy to the hidden weather regime. In wet episodes, more aggressive rotation is needed to keep pests in check. In dry episodes, slightly more monoculture is tolerable, but fertilizer burn risk is higher. Since weather is only inferable mid-episode, early mistakes are more costly.

6. **Reference Data**

**Crop Properties Table**

| Crop | Family | N Demand | P Demand | K Demand | pH Min | pH Max | Pest Host | Good Forecrops | Bad Forecrops | Companion Bonus | Companion Penalty | Weed Suppression | N Fixation |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| wheat | cereal | 15 | 8 | 10 | 5.5 | 7.5 | yes | soybean, alfalfa | wheat, corn | — | potato | 0.3 | 0 |
| corn | cereal | 20 | 10 | 15 | 5.5 | 7.5 | yes | soybean, alfalfa | corn | soybean | sunflower | 0.2 | 0 |
| soybean | legume | 5 | 8 | 12 | 5.5 | 7.0 | no | corn, wheat | soybean | corn | — | 0.4 | 12 |
| potato | root | 10 | 12 | 20 | 5.0 | 6.5 | yes | alfalfa, wheat | potato, sunflower | — | sunflower | 0.1 | 0 |
| sunflower | oilseed | 18 | 10 | 15 | 5.5 | 7.0 | yes | corn, potato | sunflower, soybean | — | potato | 0.3 | 0 |
| alfalfa | legume | 3 | 10 | 15 | 5.5 | 7.5 | no | any | alfalfa | potato | — | 0.5 | 15 |
| fallow | — | 0 | 0 | 0 | — | — | no | — | — | — | — | 0.0 | 0 |
| cover_crop_clover | cover | 2 | 3 | 5 | 5.0 | 7.0 | no | any | any | — | — | 0.6 | 10 |

**Map Layout & Adjacency**
- Field adjacency (undirected): field_0 ↔ field_1, field_1 ↔ field_2, field_2 ↔ field_3.
- field_0 and field_3 are not adjacent to each other.

**Initial Soil Ranges (per-episode randomization)**

| Parameter | field_0 | field_1 | field_2 | field_3 |
|---|---|---|---|---|
| N | 50–60 | 55–65 | 45–55 | 50–60 |
| P | 45–55 | 40–50 | 50–60 | 45–55 |
| K | 45–55 | 50–60 | 40–50 | 45–55 |
| pH | 5.8–6.2 | 5.5–6.0 | 6.0–6.5 | 5.8–6.2 |
| OM | 2.5–3.5 | 2.0–3.0 | 3.0–4.0 | 2.5–3.5 |

**Target Yields (per crop, used for goal evaluation)**

| Crop | Target Yield |
|---|---|
| wheat | 65 |
| corn | 75 |
| soybean | 55 |
| potato | 80 |
| sunflower | 60 |
| alfalfa | 50 (as fodder value) |
| cover_crop_clover | N/A (no harvest) |
| fallow | N/A |

**Goal**
Achieve all planted fields meeting their target yield AND average soil health (computed from N, P, K, pH, OM, pest, weed — composite index) >= 0.5 for 3 consecutive years. The agent calls declare_success() at any point after a completed year (winter or spring) when consecutive_successful_years >= 3.

**Yield Computation Formula (hidden from agent, used by advance_season at harvest)**
```
effective_n = N * min(1.0, max(0.4, (pH - 4.0) / 3.0))  # pH scaling
nutrient_factor = min(1.0, effective_n / n_demand, P / p_demand, K / k_demand)
ph_factor = 1.0 if ph_min <= pH <= ph_max else max(0.4, 1.0 - abs(pH - optimal_pH) * 0.15)
rotation_factor = 1.0 + good_forecrop_bonus(-0.05 to +0.15 based on last 2 crops) + monoculture_penalty(-0.25 to 0.0)
pest_factor = max(0.4, 1.0 - pest_pressure * 0.6)
weed_factor = max(0.6, 1.0 - weed_pressure * 0.4)
companion_factor = 1.0 + sum of adjacency bonuses/penalties (typically -0.1 to +0.08)
yield = base_yield * nutrient_factor * ph_factor * rotation_factor * pest_factor * weed_factor * companion_factor
```