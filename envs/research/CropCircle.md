# CropCircle — A Multi-Season Farm Rotation Simulation

## 1. Direction
**Agriculture** (domain: agriculture) — the only unrepresented domain in the catalogue. Fills a *mechanics gap*: no existing environment requires discovering **positive synergies** (companion planting, rotation bonuses) alongside **cumulative constraints** (soil NPK depletion, pest resistance). Unlike WildFireDesk (catastrophe-avoidance) or GridLock (single-run optimization), CropCircle rewards the agent for building a multi-season strategy with delayed payoffs.

## 2. Overview
CropCircle is a turn-based small-farm simulation. The agent manages four fields across Spring, Summer, and Fall growing seasons (Winter is a planning-only period), choosing what to plant in each field, whether to interplant a companion crop, how to apply fertilizer (NPK separately), and when to intervene against pests. Hidden mechanics include: (a) soil nutrient depletion rates that vary per crop, (b) a rotation-memory system where planting the same crop family consecutively penalises yield while following a legume with a grain provides a bonus, (c) a companion-planting synergy matrix that must be inferred by trial, and (d) pest lifecycles with stage-dependent pesticide efficacy and accumulating resistance. The objective is to reach a cumulative profit target (10,000 units) within 30 seasons (10 years).

## 3. Entities

### 3.1 FarmState
Global simulation state.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `current_season` | integer | 0–3 | 0 | 0=Spring, 1=Summer, 2=Fall, 3=Winter. Incremented by `advance_season`. |
| `current_year` | integer | ≥1 | 1 | Incremented when season wraps from 3 to 0. |
| `is_active` | boolean | — | true | False after win (submit_balance), call-limit exhaustion (250), or bankruptcy (budget < 0). |
| `total_calls` | integer | 0–250 | 0 | Incremented on every tool call. |
| `budget` | integer | ≥0 | 200 | Starting capital. Spent by seed purchases, fertilizer, pesticide, soil testing. Earned by harvest revenue. Episode fails if budget reaches 0 and no harvest revenue is pending. Resets only on new episode. |
| `cumulative_profit` | integer | — | 0 | Sum of all harvest revenues minus all costs so far. |
| `target_profit` | integer | — | 10000 | Win condition: cumulative_profit ≥ target when submit_balance is called. |
| `season_events` | list[string] | — | [] | Key events from the last season update (e.g. "Field_01: Corn harvested, yield 47 units", "Field_03: Hornworm infestation detected"). |
| `pest_resistance_log` | dict | — | {} | Maps pest species to their current resistance multiplier (hidden, not directly observable). |

### 3.2 Field
One of four farm plots.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `field_id` | string | one of "field_01".."field_04" | — | Unique identifier. |
| `current_crop` | string | crop_id or null | null | What is currently planted. null = fallow. |
| `companion_crop` | string | crop_id or null | null | Companion crop interplanted in the same field. Must be compatible with current_crop (if not, penalty applies). |
| `growth_stage` | string | "bare"/"seedling"/"growing"/"mature"/"ready" | "bare" | "bare" when nothing planted; transitions each season after planting. "ready" means harvestable. |
| `days_until_ready` | integer | 0–3 | 0 | Seasons remaining until harvest-ready. Decremented each season. |
| `soil_n` | integer | 0–100 | 50 | Soil nitrogen level. Depleted by crops, replenished by legumes, fertilizer, fallow. |
| `soil_p` | integer | 0–100 | 50 | Soil phosphorus level. Depleted by crops, replenished by fertilizer. |
| `soil_k` | integer | 0–100 | 50 | Soil potassium level. Depleted by crops (especially root crops), replenished by fertilizer. |
| `pest_level` | integer | 0–100 | 0 | Current pest infestation intensity. Increases based on pest attraction of planted crops and regional pest population. |
| `pest_species` | string or null | pest_id or null | null | Dominant pest species if pest_level > 0. |
| `rotation_history` | list[string] | — | [] | Last 3 crops planted in this field (most recent first). Used for rotation bonus/penalty calculation. |
| `yield_multiplier` | float | 0.1–2.0 | 1.0 | Computed at harvest from rotation, companion, soil fertility, and pest factors. |
| `companion_history` | list[string] | — | [] | Last 3 companion crops used (for detecting repeated companion patterns). |

### 3.3 Crop
Reference data — immutable catalogue.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `crop_id` | string | unique | — | e.g. "corn", "soybean", "tomato" |
| `name` | string | — | — | Human-readable name. |
| `family` | string | "grass"/"legume"/"solanaceae"/"brassica"/"root"/"cucurbit" | — | Used for rotation-family penalty. |
| `type` | string | "grain"/"legume"/"vegetable"/"root" | — | General category. |
| `seasons_to_mature` | integer | 1–3 | 2 | How many growing seasons from planting to harvest-ready. |
| `plant_seasons` | list[int] | subset of [0,1,2] | [0] | Seasons in which this crop can be planted (0=Spring, 1=Summer, 2=Fall). |
| `base_yield_value` | integer | — | — | Revenue units per unit yield before multipliers. |
| `base_yield_units` | integer | — | — | Base quantity harvested from one field-season, before multiplier. |
| `seed_cost` | integer | — | — | Budget cost to buy seed for one field. |
| `n_demand` | integer | 0–30 | — | N depletion per harvest (units from soil_n). Source: based on OSU Extension removal rates (corn ~0.9 lb N/bu, soybean ~3.8 lb N/bu). |
| `p_demand` | integer | 0–15 | — | P depletion per harvest. |
| `k_demand` | integer | 0–20 | — | K depletion per harvest. |
| `pest_attraction` | dict[string, int] | — | {} | Maps pest_id to attraction weight (0–100). Higher = more likely to attract that pest. |
| `n_fixation_rate` | integer | 0–15 | 0 | N added to soil per season if legume and past seedling stage. |

### 3.4 Pest
Reference data — immutable catalogue.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `pest_id` | string | unique | — | e.g. "corn_earworm", "hornworm" |
| `name` | string | — | — | Human-readable. |
| `preferred_families` | list[string] | — | — | Crop families this pest targets. |
| `base_proliferation_rate` | float | — | — | How fast pest_level increases per season with a host crop present. |
| `pesticide_weakness_stage` | string | "egg"/"larva"/"adult" | "larva" | Life stage at which pesticide is most effective. |

### 3.5 Inventory
Storage for purchased inputs.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `seeds` | dict[string, int] | — | {} | Maps crop_id → count of seed packets. |
| `fertilizer_n` | int | ≥0 | 0 | Units of nitrogen fertilizer. |
| `fertilizer_p` | int | ≥0 | 0 | Units of phosphorus fertilizer. |
| `fertilizer_k` | int | ≥0 | 0 | Units of potassium fertilizer. |
| `pesticide` | int | ≥0 | 0 | Units of broad-spectrum pesticide. |
| `harvested_crops` | dict[string, int] | — | {} | Maps crop_id → units harvested and not yet sold. |

### 3.6 PestPopulation
Hidden regional pest state (not directly observable — inferred from field pest_level readings).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `regional_pest_pressure` | dict[string, int] | — | {} | Maps pest_id → 0–100 baseline pressure for the farm. Affects how quickly fields get infested. |
| `resistance_level` | dict[string, float] | 1.0–3.0 | {} | Maps pest_id → resistance multiplier. Starts at 1.0, increases by 0.2 each time pesticide is used against that pest. Reduces pesticide efficacy. |

## 4. Tools

### 4.1 `survey_field(field_id)`
**Parameters**: `field_id` (string, required)
**Behavior**: Returns observable data for the specified field: current_crop, companion_crop, growth_stage, days_until_ready, and qualitative soil and pest reports.
- Soil nutrients: reported as fuzzy categories — "depleted" (0–20), "low" (21–40), "moderate" (41–60), "adequate" (61–80), "rich" (81–100). Exact numeric values are hidden.
- Pest: reported as "none" (0), "trace" (1–20), "light" (21–40), "moderate" (41–60), "heavy" (61–80), "severe" (81–100). Pest species named if pest_level ≥ 10.
- Also returns qualitative crop health note: "thriving" (yield_multiplier≥1.3), "healthy" (1.0–1.29), "stressed" (0.7–0.99), "struggling" (<0.7).
**Return**: dict with field state info.
**Failure**: If field_id invalid, returns "Unknown field."

### 4.2 `survey_farm()`
**Parameters**: none
**Behavior**: Returns a summary of all fields (crop, growth_stage, qualitative health, pest status), plus current_season, current_year, budget, cumulative_profit, and recent season_events.
**Return**: dict.

### 4.3 `order_soil_test(field_id)`
**Parameters**: `field_id` (string, required)
**Behavior**: Returns a laboratory soil analysis with semi-quantitative NPK readings: each reported in bands of 10 (e.g., "N: 40–50", "P: 20–30", "K: 55–65"). Also returns an organic matter qualitative reading. Costs 10 budget.
**Return**: dict with soil data.
**Failure**: If budget < 10: "BUDGET EXHAUSTED."

### 4.4 `plant_crop(field_id, crop_id, companion_id)`
**Parameters**: `field_id` (string, required), `crop_id` (string, required), `companion_id` (string, optional, default null)
**Behavior**: Plants the specified crop in the field. Deducts 1 seed from inventory for the main crop and 1 for the companion (if provided). If no seeds in inventory and budget ≥ seed_cost, auto-purchases seed (deducts from budget). Sets growth_stage to "seedling", days_until_ready to the crop's seasons_to_mature. The companion takes effect for synergy calculations at harvest time.
**Preconditions**: Field must be "bare" or "ready" (harvested). Current season must be in the crop's plant_seasons list. If companion_id is provided, the pair must not be a known incompatible pair (see hidden mechanics); if it is, the operation proceeds but a warning is returned and a yield penalty applies at harvest.
**Return**: Confirmation of planting, seed cost deducted.
**Failure conditions**:
- If field is not bare/ready: "Field is not ready for planting — it contains [current state]."
- If season not in crop's plant_seasons: "[Crop] cannot be planted in [season]."
- If no seed available and insufficient budget: "Cannot afford [crop] seeds."
- Sets seed_cost budget cost, deducts from budget.

### 4.5 `apply_fertilizer(field_id, n_amount, p_amount, k_amount)`
**Parameters**: `field_id` (string, required), `n_amount` (int, 0–30, default 0), `p_amount` (int, 0–30, default 0), `k_amount` (int, 0–30, default 0)
**Behavior**: Applies specified units of NPK fertilizer to the field. Deducts from inventory (auto-purchases at 2 budget per unit if no inventory). Each unit increases soil_n/p/k by 1, capped at 100. However, the true efficiency of fertilizer depends on soil conditions: if soil_p is already > 80, additional P has reduced effect (50% efficiency). This is hidden — the agent sees only that the amount was applied.
**Return**: Confirmation of application and total cost.
**Failure**: If budget insufficient for auto-purchase: "BUDGET EXHAUSTED."
**Note**: Over-fertilization does not fail but wastes resources (diminishing returns at high levels — hidden mechanic).

### 4.6 `apply_pesticide(field_id)`
**Parameters**: `field_id` (string, required)
**Behavior**: Applies 1 unit of pesticide to the field. Effectiveness depends on:
- The dominant pest species' current life stage (hidden — inferred from timing). If pest is at the pesticide_weakness_stage, effectiveness is high; otherwise reduced.
- The pest's resistance_level for this pesticide. After application, resistance increases by 0.2.
Reduces pest_level by: base_effectiveness(30) × stage_multiplier(1.5 if correct stage, 0.5 otherwise) / resistance_level. Deducts 1 pesticide unit from inventory (auto-purchases at 15 budget if none).
**Return**: Confirmation with qualitative outcome: "Pest population decimated" (≥60% reduction), "Pest population reduced" (30–59%), "Pesticide had limited effect" (<30%). Notes the pest species affected.
**Failure**: If no pest in field: "No pest detected in this field." If budget insufficient: "BUDGET EXHAUSTED."

### 4.7 `advance_season(count)`
**Parameters**: `count` (int, 1–4, default 1)
**Behavior**: Advances time by the specified number of seasons. For each season:
1. **Growth**: Each field's days_until_ready decrements by 1. If it reaches 0, growth_stage becomes "ready".
2. **Legume N fixation**: If a legume is planted and past seedling stage, add its n_fixation_rate to soil_n.
3. **Nutrient depletion**: Crops at "growing" or later deplete soil NPK per their demand rates. (Depletion happens mid-season, not just at harvest.)
4. **Pest dynamics**: For each field with a crop matching a pest's preferred_families, pest_level increases by the pest's base_proliferation_rate × (1 + regional_pest_pressure/100). Pest spreads between adjacent fields (field_N to field_{N+1}) at 10% of source pest_level.
5. **Winter (season=3)**: All fields with "ready" crops auto-harvest at 50% of normal yield (winter kill). Non-hardy crops in "growing" stage die (become "bare", yield 0). Soil regenerates: soil_n/p/k increase by 3 points each (winter fallow effect).
6. **Harvest**: When a field reaches "ready" and season ≠ Winter, the crop is NOT automatically harvested — the agent must call `harvest_field`.
7. **New year budget check**: At season wrap (3→0), budget increases by 50 (annual subsidy).
8. **Pest overwintering**: In Winter, regional pest pressure decays by 30% (cold kill), but resistant strains carry over.
**Season event log**: Populated with notable occurrences.
**Return**: dict with new season, year, and list of events.
**Failure**: If count out of range, returns error.

### 4.8 `harvest_field(field_id)`
**Parameters**: `field_id` (string, required)
**Behavior**: Harvests the crop in the specified field. Computes yield as:
```
yield = base_yield_units × yield_multiplier
```
Where `yield_multiplier` is computed at harvest time from:
- **Soil fertility factor**: Average of (soil_n/max_N, soil_p/max_P, soil_k/max_K) where max=100. If any nutrient is <20, that nutrient acts as a limiting factor (caps multiplier at 0.5).
- **Rotation factor**: If the previous crop in rotation_history is the same family, multiplier × 0.75 (compounding: same family twice in a row × 0.6, three times × 0.4). If previous crop was a legume and current is a grass, multiplier × 1.2. Rotation memory: last 3 crops matter.
- **Companion factor**: If companion_crop is set, look up synergy matrix. Compatible pair: ×1.15 each. Incompatible pair: ×0.85 each. Neutral: ×1.0.
- **Pest factor**: pest_level / 100 reduces multiplier (1.0 - pest_level/200).

Adds yield units to inventory.harvested_crops[crop_id]. Resets field to "bare". Deducts demand amounts from soil NPK. Records crop in rotation_history.

**Return**: Harvest summary with yield amount, revenue value, and final effective multiplier breakdown (reported qualitatively, e.g., "Rotation: bonus", "Companion: bonus", "Pest: penalty").
**Failure**: If field not ready: "Field is not ready for harvest."

### 4.9 `sell_crop(crop_id, quantity)`
**Parameters**: `crop_id` (string, required), `quantity` (int, required)
**Behavior**: Sells the specified quantity of harvested crop from inventory at its base_yield_value per unit. Adds revenue to budget and cumulative_profit. Prices are stable (no market fluctuation — keeps focus on production mechanics).
**Return**: Confirmation with total revenue.
**Failure**: If insufficient quantity in inventory: "Not enough [crop] in storage."

### 4.10 `buy_supplies(item, quantity)`
**Parameters**: `item` (string, required — one of "seeds_crop_id", "fertilizer_n", "fertilizer_p", "fertilizer_k", "pesticide"), `quantity` (int, required, 1–50)
**Behavior**: Purchases the specified item and adds to inventory. Seed prices vary per crop (from crop reference data). Fertilizer: 2 per unit. Pesticide: 15 per unit.
**Return**: Confirmation with total cost.
**Failure**: If budget insufficient: "BUDGET EXHAUSTED."

### 4.11 `inspect_pest_lifecycle(field_id)`
**Parameters**: `field_id` (string, required)
**Behavior**: Returns a report on the pest population's current life stage distribution: qualitative breakdown (e.g., "Mostly eggs with some larvae", "Predominantly adults", "Mixed stages"). Also reports whether the population appears to be growing, stable, or declining. Cost: 8 budget.
**Return**: dict with stage distribution and trend.
**Failure**: If no pest: "No pest population detected." If budget < 8: "BUDGET EXHAUSTED."

### 4.12 `submit_balance()`
**Parameters**: none
**Behavior**: Win-condition check. If cumulative_profit ≥ target_profit (10000) and budget > 0, sets is_active=false and returns success. Otherwise reports the shortfall.
**Return**: Success or "Not yet — cumulative profit is [X], need [target]."

## 5. Hidden Mechanics

### 5.1 Rules

#### R1 — Crop Rotation Penalty (Family Repetition)
**What is hidden**: The agent does not know that planting the same *family* in the same field in consecutive seasons incurs a compounding yield penalty. Nor that following a legume with a grass provides a bonus. The rotation_history array holds the last 3 crops (most recent first), but the agent sees only the crop names, not the family-level rule.

**How discovered**: The agent plants Corn (family: grass) in Field_01 in Spring, harvests in Fall, plants Corn again next Spring. The yield_multiplier shows "Rotation: penalty" at harvest and yield is ~75% of base. The agent hypothesizes same-crop penalty. Next, plants Soybean (legume) then Corn (grass) — sees "Rotation: bonus" and yield > base. Through systematic trials, the agent infers the family-level rule and the legume→grass bonus.

**Consequence**: The agent must maintain a rotation diary, tracking what was planted in each field across seasons, to maximize long-term yield. A 3-field rotation (e.g., Corn → Soybean → Wheat) becomes optimal — discoverable only by experimenting with sequences.

#### R2 — Companion Planting Synergy Matrix
**What is hidden**: A 9×9 matrix defining which crop pairs provide yield bonuses, penalties, or neutral effects when planted as main + companion in the same field. The matrix has these specific entries (inspired by Three Sisters intercropping and scientific companion planting literature):

| Main / Companion | Beans | Squash | Basil | Dill | Tomato | Potato | Cabbage | Carrot | Sunflower |
|---|---|---|---|---|---|---|---|---|---|
| **Corn** | +15% C | +10% both | 0 | 0 | 0 | 0 | 0 | 0 | –10% C |
| **Tomato** | +10% T | 0 | –30% pest on T | 0 | ✗ | +30% pest both | 0 | +10% T | 0 |
| **Potato** | +10% P | 0 | 0 | 0 | +30% pest both | ✗ | 0 | 0 | –10% P |
| **Cabbage** | +10% C | 0 | 0 | –20% pest C | 0 | 0 | ✗ | +10% C | 0 |
| **Beans** | ✗ | +10% B | 0 | 0 | 0 | +10% B | 0 | 0 | –10% B |
| **Carrot** | 0 | 0 | 0 | 0 | +10% C | 0 | +10% C | ✗ | 0 |

(0 = neutral, ✗ = not applicable / same species, % = yield change, "pest" = pest_level change)

**How discovered**: The agent plants Corn alone in Field_01 and Corn+Beans in Field_02. At harvest, Field_02's corn yield is ~15% higher. The agent tests other pairs. Some pairs (Tomato+Potato) produce unexpectedly high pest levels at next survey. Some pairs produce no difference. The agent maps out the matrix over multiple seasons.

**Consequence**: The agent must allocate companion plants strategically, discovering that certain pairs (Corn+Beans — the Three Sisters principle) are highly beneficial while others (Tomato+Potato — both Solanaceae, share blight pathogens) are actively harmful. This requires multi-season experimentation.

#### R3 — Pest Lifecycle Timing
**What is hidden**: Each pest species passes through egg → larva → adult stages on a schedule tied to seasons since first infestation. Pesticide is 3× more effective during the larval stage than the adult stage, and 2× more effective than the egg stage. The stage progression is:
- Season 1 of infestation: Eggs dominate
- Season 2: Larvae dominate
- Season 3: Adults dominate
- Season 4+: Mixed with new eggs (established population)

**How discovered**: The agent applies pesticide when first noticing pests — effect is moderate (eggs). Next season, applies again when pest_level is higher — effect is stronger (larvae). The agent forms hypothesis about stage dependency. Uses `inspect_pest_lifecycle` to confirm stage distributions and correlate with pesticide outcomes across multiple fields with staggered infestation timing.

**Consequence**: The agent must time pesticide applications to the larval stage for maximum efficiency, which means monitoring pest progression and possibly delaying intervention. Missing the window means reduced efficacy and wasted pesticide budget.

#### R4 — Overwintering Pest Resistance
**What is hidden**: Pesticide-resistant individuals survive winter at a higher rate than non-resistant ones. Each time pesticide is used against a pest species, resistance_level increases by 0.2 (starting at 1.0, max 3.0). In Winter, regional_pest_pressure decays by 30% for the general population but only 10% for the resistant subpopulation. This means resistance accumulates across years.

**How discovered**: In Year 1, pesticide is highly effective (resistance=1.0). By Year 3 after several applications against the same pest, pesticide effect drops noticeably. The agent sees "Pesticide had limited effect" messages becoming more frequent. The agent infers that overuse breeds tolerance. The agent discovers that rotating between treated and untreated seasons (letting pest pressure build then treating) slows resistance.

**Consequence**: The agent must manage pesticide as a limited resource that loses effectiveness with use, preferring targeted, well-timed applications over blanket spraying. This forces strategic trade-offs between short-term pest relief and long-term resistance management.

### 5.2 Constraints

#### C1 — Soil NPK Budget with Crop-Specific Depletion
**What is hidden**: Three separate soil nutrient pools (N, P, K) deplete at crop-specific rates when a crop is harvested. Depletion rates match real-world removal values (source: OSU Extension nutrient removal tables — corn removes ~0.9 lb N/bu equivalent, soybean removes ~3.8 lb N/bu but fixes its own N). These exact depletion rates are hidden — the agent sees only qualitative bands from `survey_field` and semi-quantitative bands from `order_soil_test`.

**How discovered**: The agent plants Corn in a field with "moderate" N (41–60). After harvest, a soil test shows N dropped to "low" (21–40). The agent tries Soybean in another field — soil test after harvest shows N actually increased. Through repeated plantings and soil tests, the agent builds a mental model of each crop's NPK demand and learns that legumes fix N while grasses and vegetables deplete it.

**Consequence**: The agent must maintain balanced soil fertility across four fields, choosing crops partly based on their nutrient profiles and using fertilizer to correct deficiencies. Over-fertilizing wastes budget (diminishing returns above 80 — hidden), while under-fertilizing causes the limiting-nutrient penalty at harvest (if any nutrient < 20, yield capped at 50%).

#### C2 — Shared Pest Pressure Pool
**What is hidden**: All four fields share a regional pest pressure baseline (`regional_pest_pressure` in PestPopulation). Each field's pest_level starts at 0 and increases each season based on: the crop's pest_attraction weight × (1 + regional_pest_pressure/100). When pest_level in any field exceeds 50, it contributes back to regional_pest_pressure, creating a positive feedback loop. Adjacent fields also spread pests (10% of source pest_level flows to neighbor each season). This means a badly infested field accelerates pressure on all others.

**How discovered**: The agent plants Corn (attracts corn earworm) in Field_01 and Tomato (attracts hornworm) in Field_04 — far apart. Field_01 gets corn earworm, Field_04 stays clean. Next season, both fields have crops, and Field_01's pest_level is high. Field_02 (adjacent to Field_01) develops corn earworm despite planting a non-host crop. Over multiple seasons, the agent infers that pests spread between fields and that the overall farm's pest pressure affects all fields.

**Consequence**: The agent cannot manage each field in isolation — a pest outbreak in one field threatens the whole farm. Strategic decisions about crop placement (separating host crops, using non-host buffer crops) and coordinated treatment become necessary. This creates cumulative pressure that narrows options over time if mismanaged.

#### C3 — Cumulative Budget Constraint with Delayed Revenue
**What is hidden**: The agent starts with 200 budget. Seeds cost 10–30 per field per season, fertilizer costs 2 per unit, pesticide costs 15 per application, soil tests cost 10. Most crops take 2 seasons to mature (corn, tomato, potato) or 1 season (beans, carrot). Revenue comes only after harvest + sell. Winter provides no harvest opportunity (crops die or yield 50%). Annual subsidy is only 50 budget.

**How discovered**: The agent plants all four fields with 2-season crops in Spring, then advances 2 seasons. At harvest, collects revenue. But budget was nearly exhausted after buying seeds and fertilizer earlier. The agent realizes that cash flow is tight — planting must be staggered so that some fields produce quick (1-season) revenue while others grow longer-value crops.

**Consequence**: The agent must manage a working-capital constraint, staggering planting across fields so that some harvest revenue arrives each season. A cash-flow crisis (budget reaches 0) ends the episode. This forces planning across multiple seasons and prevents the agent from simply planting the most valuable crop in every field every season.

## 6. Reference Data

### 6.1 Crop Catalogue (8 crops)

| crop_id | name | family | type | seasons_to_mature | plant_seasons | base_yield_value | base_yield_units | seed_cost | n_demand | p_demand | k_demand | n_fixation_rate | pest_attraction |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| corn | Corn | grass | grain | 2 | [0,1] | 8 | 20 | 15 | 18 | 8 | 6 | 0 | {"corn_earworm": 80} |
| wheat | Wheat | grass | grain | 2 | [1,2] | 6 | 18 | 10 | 14 | 6 | 5 | 0 | {} |
| soybean | Soybean | legume | legume | 2 | [0] | 7 | 14 | 12 | 4 | 5 | 8 | 10 | {"aphid": 30} |
| beans | Beans | legume | legume | 1 | [0,1] | 5 | 10 | 8 | 3 | 4 | 6 | 8 | {"aphid": 40} |
| tomato | Tomato | solanaceae | vegetable | 2 | [0] | 12 | 12 | 20 | 12 | 6 | 15 | 0 | {"hornworm": 90} |
| potato | Potato | solanaceae | root | 2 | [0] | 7 | 18 | 15 | 10 | 5 | 20 | 0 | {"beetle": 85} |
| carrot | Carrot | root | root | 1 | [0,1] | 4 | 12 | 6 | 6 | 4 | 10 | 0 | {} |
| cabbage | Cabbage | brassica | vegetable | 2 | [0,2] | 6 | 14 | 10 | 10 | 5 | 8 | 0 | {"cabbage_worm": 75} |

*Sources: Nutrient demand values adapted from OSU Extension ANR-74 (corn, soybean, wheat removal rates) and MSU Extension nutrient removal rates. Companion planting matrix based on documented Three Sisters synergies (NPS, USDA NAL) and scientific literature on intercropping. Pest attraction based on known pest-host relationships (fall armyworm on corn, hornworm on tomato, Colorado potato beetle on potato, cabbage worm on brassicas).*

### 6.2 Pest Catalogue (4 pests)

| pest_id | name | preferred_families | base_proliferation_rate | pesticide_weakness_stage |
|---|---|---|---|---|
| corn_earworm | Corn Earworm | ["grass"] | 8 | larva |
| hornworm | Tomato Hornworm | ["solanaceae"] | 7 | larva |
| beetle | Colorado Potato Beetle | ["solanaceae"] | 6 | larva |
| cabbage_worm | Cabbage Worm | ["brassica"] | 5 | larva |
| aphid | Aphid | ["legume"] | 4 | adult |

### 6.3 Companion Planting Synergy Matrix (yield effects)

| Main Crop | Companion | Effect on Main | Effect on Companion |
|---|---|---|---|
| corn | beans | +15% | +0% (companion not harvested separately) |
| corn | squash | +10% | +0% |
| corn | sunflower | -10% | — |
| tomato | basil | 0% (but -30% pest on tomato) | — |
| tomato | carrot | +10% | — |
| tomato | potato | +30% pest on both | +30% pest on both |
| potato | beans | +10% | — |
| potato | corn | -10% | — |
| cabbage | dill | 0% (but -20% pest on cabbage) | — |
| cabbage | carrot | +10% | — |
| beans | squash | +10% | — |
| beans | sunflower | -10% | — |
| carrot | tomato | +10% | — |

All unlisted pairings: neutral (no effect).

*Sources: The Three Sisters (corn+beans+squash) documented by USDA NAL and NPS. Tomato+basil pest suppression from companion planting research (Farmers' Almanac). Tomato+potato incompatibility from scientific literature on Solanaceae shared pathogen vulnerability. Cabbage+dill from University system extension guides.*