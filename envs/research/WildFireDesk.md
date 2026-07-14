# WildFireDesk — A Wildland Fire Ecosystem Management Simulation

## 1. Direction
WildFireDesk fills the **environment** domain gap and introduces a **mechanics gap** — a resource-puzzle world where hidden fuel thresholds, cascade dynamics, and ecological feedback loops must be inferred through cycles of treatment-and-observe, spanning many tool calls. No existing environment covers fire ecology or non-linear ecological dynamics.

## 2. Overview
The agent manages a 5-zone dry coniferous forest landscape across seasonal cycles. Each zone accumulates surface fuel (litter, dead wood), ladder fuel (understory brush, saplings), and canopy fuel (tree crowns). The agent can conduct prescribed burns, perform mechanical thinning, or suppress natural ignitions. Hidden mechanics include: a **surface-to-crown fire transition threshold** governed by ladder fuel continuity (Hakkenberg et al. 2024, *Communications Earth & Environment*); **fuel accumulation** that is non-linear (fuel adds faster after each unburned season); a **fire-suppression paradox** where each suppressed ignition leaves fuel in place, compounding future severity; **serotiny-dependent regeneration** (some tree species need fire heat to open cones); and **ecological succession** with stage-dependent burn windows. The agent wins by sustaining a Healthy Forest Index > 0.6 for 3 consecutive years (12 seasons) without any catastrophic fire event.

## 3. Entities

### 3.1 ForestState
| Field | Type | Default | Description |
|---|---|---|---|
| `current_season` | integer | 0 | 0=Spring, 1=Summer, 2=Fall, 3=Winter. Incremented by `advance_season`. Cycles every 4. |
| `current_year` | integer | 1 | Year counter; increments when season wraps from 3→0. |
| `is_active` | boolean | true | False when episode is won (declare_stable) or call limit exceeded (250). |
| `total_calls` | integer | 0 | Total tool calls made so far. |
| `budget` | integer | 120 | Annual budget units. Reset to 120 at the start of each year (season 0). Spent by prescribe_burn (cost=25), thin (cost=15), suppress (cost=base+10 per severity level). If budget reaches 0 mid-year, further operations are refused with "BUDGET EXHAUSTED — wait for next year replenishment". |
| `budget_spent_this_year` | integer | 0 | Cumulative budget spent since last annual reset. |
| `healthy_forest_index` | float | computed | Composite (0.0–1.0) computed each year-end from biodiversity, fuel load safety margin, and absence of catastrophic fire. |
| `consecutive_healthy_years` | integer | 0 | Count of years ending with healthy_forest_index ≥ 0.6. Winning requires ≥ 3. |
| `catastrophic_fire_occurred` | boolean | false | Set true if any zone experiences crown fire severity ≥ 0.9 in the current year. Resets at year end. |
| `last_event_log` | list | [] | Last season's key events: list of strings like "zone_03: low-intensity surface fire", "zone_01: escaped prescribed burn — crown fire". |
| `hidden_weather_pattern` | string | per-episode | Randomly assigned: "dry" (70% chance) or "wet" (30% chance). Controls the probability of natural ignition and the severity of fires. Not directly observable — must be inferred from ignition frequency and fire spread patterns. |

### 3.2 VegetationZone
| Field | Type | Default | Description |
|---|---|---|---|
| `zone_id` | string | — | One of: "zone_01" through "zone_05". |
| `successional_stage` | string | "young_forest" | One of: "grassland", "shrubland", "young_forest", "mature_forest". Transitions based on time since last fire and post-fire regeneration. |
| `surface_fuel_load` | float | 0.3 | Mass of litter, duff, and coarse woody debris on the forest floor, 0.0–3.0. Hidden: not directly observable. Increases each season by a non-linear rate that depends on successional stage and time since last fire. |
| `ladder_fuel_density` | float | 0.2 | Vertical fuel continuity (understory brush, saplings) 0.0–2.0. Hidden: not directly observable. The critical predictor of crown fire initiation in extreme conditions (Hakkenberg et al. 2024). Increases each unburned season. |
| `canopy_bulk_density` | float | 0.5 | Crown fuel mass per unit volume, 0.0–1.5. Hidden. Slightly reduced by thinning, heavily reduced by crown fire. |
| `canopy_base_height` | float | 3.0 | Height from ground to lowest live branches, in meters (1.0–8.0). Increases with thinning of lower branches; decreases as ladder fuels grow up. Hidden. |
| `serotinous_seedbank` | float | 0.3 | Viability of fire-dependent seeds in the soil/cone bank (0.0–1.0). Increases after low/moderate severity fire. Decreases over time without fire (serotinous cones remain closed, seeds lose viability). Only visible via `survey_zone` after a fire event or as a trend. |
| `time_since_fire` | integer | 5 | Number of seasons since this zone last burned (any severity). Incremented each season; reset to 0 after any fire. |
| `burn_severity_last_fire` | float | 0.0 | Severity of the most recent fire in this zone (0.0 = no fire, 0.1–0.39 = low surface, 0.4–0.69 = moderate surface, 0.7–0.89 = high surface/partial crown, 0.9–1.0 = catastrophic crown fire). Set when a fire occurs. |
| `has_active_fire` | boolean | false | True if a wildfire is currently burning in this zone (from natural ignition or escaped burn). |
| `fire_intensity` | float | 0.0 | If has_active_fire, the current intensity (0.0–1.0). Grows each season the fire remains uncontained. |

## 4. Tools

### 4.1 survey_zone(zone_id: string)
- **Behavior**: Returns observable data about a specific zone: successional_stage, time_since_fire, burn_severity_last_fire, has_active_fire, fire_intensity (if active), and a **qualitative fuel report** (e.g., "surface fuel: moderate", "ladder fuel: sparse", "canopy: dense"). The qualitative report uses fuzzy thresholds (low < 0.3, moderate 0.3–0.6, high > 0.6) but never reveals exact numeric values.
- **Return**: Dict with all observable fields and the qualitative fuel report.
- **Failure**: If zone_id is invalid, returns "Unknown zone."

### 4.2 survey_landscape()
- **Behavior**: Returns a summary of all zones: each zone's successional_stage, time_since_fire, has_active_fire, and whether any zone had catastrophic fire this year. Also returns current_season, current_year, budget, healthy_forest_index (if any year has completed), and consecutive_healthy_years.
- **Return**: Landscape summary dict.

### 4.3 prescribe_burn(zone_id: string, intensity: string = "low")
- **Parameters**: `intensity` is one of "low", "moderate". Controls the target fire intensity.
- **Behavior**: Attempts to conduct a controlled burn in the specified zone.
  - **Hidden check 1 — Burn window**: Burns can only succeed in Spring or Fall (seasons 0 and 2). If attempted in Summer or Winter: returns "Burn refused — conditions unsuitable. Prescribed burns require Spring or Fall conditions."
  - **Hidden check 2 — Weather interaction**: If the hidden weather pattern is "dry" AND the current season is Fall, there is a 30% chance the burn **escapes** (becomes a wildfire, sets has_active_fire=true, fire_intensity starts at 0.5 and grows). If weather is "dry" AND season is Spring, escape chance is 10%. If "wet", 0% escape chance.
  - **Hidden check 3 — Fuel feedback**: When the burn proceeds, the actual fire severity is computed from: `actual_severity = target_intensity * (1 + surface_fuel_load * 0.2 + ladder_fuel_density * 0.3)`. If actual_severity > 0.7, the burn is classified as "escaped — high severity" even if it didn't trigger the escape check.
  - On success (non-escaped): Reduces surface_fuel_load by 60%, ladder_fuel_density by 40%, canopy_base_height increases slightly. time_since_fire resets to 0. serotinous_seedbank increases by 0.1 (capped at 1.0). Costs 25 budget.
  - On escape: The burn becomes an active wildfire. Costs 25 budget. Returns "PRESCRIBED BURN ESCAPED — wildfire now active in [zone]."
- **Failure**: If zone has active_fire, returns "Cannot burn — wildfire already active." If budget < 25, returns "BUDGET EXHAUSTED."

### 4.4 thin(zone_id: string, target: string = "ladder")
- **Parameters**: `target` is one of "ladder" (remove understory/saplings), "surface" (rake/remove surface fuels), or "crown" (selectively thin canopy trees).
- **Behavior**: Mechanical fuel treatment.
  - **ladder**: Reduces ladder_fuel_density by 50% (hidden: floor at 0.05). Costs 15 budget. Increases canopy_base_height by 0.5m. Returns qualitative confirmation.
  - **surface**: Reduces surface_fuel_load by 40% (hidden: floor at 0.05). Costs 15 budget. Returns qualitative confirmation.
  - **crown**: Reduces canopy_bulk_density by 30%. Costs 20 budget. May slightly reduce serotinous_seedbank (0.02 decrease) if large seed-producing trees are removed. Returns qualitative confirmation.
  - After thinning, adds debris to surface_fuel_load (+0.05 for ladder thin, +0.1 for crown thin) unless surface thin is done simultaneously — hidden consequence representing slash left behind. This means thin followed by prescribe_burn is synergistic (the burn consumes the slash).
- **Failure**: If budget insufficient, returns "BUDGET EXHAUSTED." If zone has active_fire, returns "Cannot thin — wildfire active."

### 4.5 suppress(zone_id: string)
- **Behavior**: Attempts to extinguish an active wildfire in the zone.
  - Cost = `20 + floor(fire_intensity * 30)` budget units.
  - Success probability = `1.0 - (fire_intensity * 0.5)`. If the hidden weather pattern is "dry" AND season is Summer, success probability is further reduced by 20%.
  - On success: Sets has_active_fire=false, fire_intensity=0. Computes burn_severity_last_fire from the fire_intensity before suppression (higher intensity = higher severity recorded). Does NOT reduce fuel loads (the suppression paradox — the fuel that would have been consumed remains).
  - On failure: Fire_intensity increases by 0.1 (the fire grows). Returns "Suppression failed — fire intensifying."
- **Failure**: If no active fire in zone, returns "No active fire in this zone." If budget insufficient, returns "BUDGET EXHAUSTED."

### 4.6 advance_season(count: integer = 1)
- **Parameters**: `count`: 1–4 seasons.
- **Behavior**: Advances time by the specified number of seasons. For each season:
  1. Increments current_season (wrapping every 4; when wrapping from 3→0, increment current_year and reset budget and budget_spent_this_year to annual budget).
  2. **Fuel accumulation**: For each zone without active fire, increase surface_fuel_load and ladder_fuel_density. The increase rate is: `base_rate * time_since_fire_multiplier * stage_multiplier`. 
     - base_rate: 0.04 for surface, 0.03 for ladder
     - time_since_fire_multiplier: `1 + (time_since_fire / 20)` — accelerates as fuel builds up
     - stage_multiplier: grassland=0.5, shrubland=1.2, young_forest=1.0, mature_forest=0.8
     - Both capped at their maximums.
  3. **Natural ignition check** (only in Summer season 1): Probability = 10% (base) × 2 if hidden_weather="dry". If ignition occurs, select a random zone. If its surface_fuel_load > 0.5 AND ladder_fuel_density > 0.3, set has_active_fire=true, fire_intensity=0.3 + (surface_fuel_load * 0.1). Otherwise ignition fails (too wet to carry).
  4. **Active fire spread**: For each zone with active fire, increase fire_intensity by `0.1 + (ladder_fuel_density * 0.15) + (0.05 if hidden_weather="dry" and season=1)`. If fire_intensity ≥ 0.7, there's a `ladder_fuel_density * 30%` chance per season the fire **spreads to an adjacent zone** (zone_N spreads to zone_{N+1} with wrap). The new zone gets has_active_fire=true with intensity 0.3.
  5. **Ecological succession**: For zones with time_since_fire > 20 and current successional_stage, check for stage progression: grassland→shrubland (at 8 seasons since fire), shrubland→young_forest (at 16 seasons), young_forest→mature_forest (at 30 seasons, requires serotinous_seedbank > 0.2).
  6. **Serotiny decay**: If time_since_fire > 10 AND serotinous_seedbank > 0, reduce serotinous_seedbank by 0.02 per season (closed cones lose viability).
  7. **Post-fire regeneration**: If time_since_fire == 1 AND burn_severity_last_fire was between 0.2 and 0.7 (moderate), increase serotinous_seedbank by 0.15 (heat opened cones). If severity > 0.9, decrease serotinous_seedbank by 0.3 (seed bank destroyed) and there's a 20% chance the zone regresses one successional stage (e.g., young_forest→shrubland).
  8. **Year-end check**: When wrapping from season 3→0, compute healthy_forest_index from: `0.3 * (1 - avg_fuel_danger) + 0.3 * biodiversity_score + 0.4 * (1 if no catastrophic_fire else 0)`. Where avg_fuel_danger is the mean of (surface_fuel_load/3.0 + ladder_fuel_density/2.0)/2 across zones, and biodiversity_score is 0.8 if all zones are in diverse successional stages (at least 3 different stages), else 0.4 + 0.1 per unique stage.
- **Return**: Dict with new current_season, current_year, list of events (ignitions, spreads, escapes, stage changes, budget info at year start), and healthy_forest_index (if year-end).

### 4.7 order_soil_sample(zone_id: string)
- **Behavior**: Returns a laboratory analysis of soil nutrients and seed bank viability for a zone. This is the ONLY way to get an approximate numeric read on serotinous_seedbank: returns "Seed bank: [low/ moderate/ high]" and "Soil nitrogen: [low/ moderate/ high]". Also returns a cryptic one-line ecological note: e.g., "Pine cones observed: mostly closed" (if serotinous_seedbank > 0.5 but time_since_fire > 10, suggesting need for fire). Costs 5 budget.
- **Failure**: Budget insufficient.

### 4.8 declare_stable()
- **Behavior**: Attempts to win the episode. Precondition: consecutive_healthy_years >= 3. On success: sets is_active=false, returns "SUCCESS — Forest ecosystem stable for 3 consecutive years." On failure: returns "Not yet — healthy_forest_index must remain ≥ 0.6 for 3 consecutive years. Current streak: [N]."

## 5. Hidden Mechanics

### 5.1 Rules (Lifecycle / State-Gated Behavior)

**Rule 1 — The Ladder-Fuel Crown Fire Threshold**
- **What is hidden**: The agent cannot see numeric ladder_fuel_density or canopy_base_height values. The critical threshold for crown fire initiation is: when ladder_fuel_density exceeds 0.6 AND canopy_base_height is below 4.0m, any fire (prescribed or wildfire) will **automatically transition to crown fire** (severity ≥ 0.8 regardless of target intensity). This mirrors real ecology: ladder fuels serve as a "bridge" for fire to climb from surface to canopy (Hakkenberg et al. 2024; Perrakis & Thompson 2024).
- **How discovered**: The agent conducts a prescribe_burn(low) in a zone that has been unburned for many seasons. Despite targeting low intensity, the burn report comes back "CROWN FIRE — fire transitioned to canopy. Severity: high." The agent can correlate this with the qualitative fuel report: if "ladder fuel: high" and "canopy base: low" appeared in the most recent survey_zone, they can hypothesize the threshold exists. They can confirm by thinning ladder fuels in another zone and repeating the burn — if it stays surface, the hypothesis is supported.
- **Consequence**: Drives the agent to proactively manage ladder fuels via thin(ladder) or moderate-intensity prescribed burns before fuel continuity builds up enough to enable crown fire. A zone that "looks fine" (mature trees, no active fire) can harbor hidden danger in its understory.

**Rule 2 — The Prescribed Burn Seasonality Gate**
- **What is hidden**: prescribe_burn is only accepted in Spring and Fall. The agent discovers this by attempting a burn in Summer and receiving "BURN REFUSED — conditions unsuitable." Furthermore, Fall burns have a higher escape risk when the hidden weather pattern is "dry" (30% vs 10% in Spring).
- **How discovered**: Trial and error: the agent attempts prescribe_burn across different seasons. After a few tries they map the pattern. The escape risk differentiation requires multiple burns across different seasons and weather conditions to notice that Fall burns escape more often.
- **Consequence**: Forces the agent to plan burn timing carefully. They may need to burn in Spring when it's safer but have less time left in the year; or take risks in Fall. A dry-year pattern (inferred from frequent natural ignitions in summer) should discourage Fall burns.

**Rule 3 — Post-Fire Ecological Succession State Machine**
- **What is hidden**: Each zone progresses through successional stages (grassland→shrubland→young_forest→mature_forest) based on time since fire AND seed bank viability. A catastrophic fire (severity ≥ 0.9) can cause **type conversion** — regressing the zone to an earlier stage. The agent can only see the current stage via survey_zone, not the transition thresholds.
- **How discovered**: The agent keeps a zone unburned for many seasons and observes its stage change (e.g., "young_forest → mature_forest" appears in advance_season events). They then let a catastrophic fire occur in a mature_forest zone and observe it regress to shrubland — discovering that severe fire can undo decades of succession. The grassland→shrubland transition (8 seasons) and shrubland→young_forest (16 seasons) thresholds are discovered by timing experiments.
- **Consequence**: The agent learns that total fire suppression leads to homogeneous mature forest, reducing biodiversity (which depends on diverse stages). They must deliberately create a mosaic of burn severities to maintain diverse stages across the 5 zones, maximizing the biodiversity component of healthy_forest_index.

**Rule 4 — The Suppression Paradox (Fuel Debt)**
- **What is hidden**: When the agent calls suppress(), the wildfire is extinguished but the fuel that would have been consumed stays on the landscape. Additionally, suppression adds 0.02 to surface_fuel_load (suppression equipment disturbs soil, kills small vegetation). Each suppressed fire compounds future fire risk.
- **How discovered**: The agent suppresses a wildfire in zone_01 but does NOT treat it afterward. After several seasons, they survey and see "surface fuel: high". They compare with an equivalent zone that burned naturally (not suppressed) — that zone has "surface fuel: low" post-fire. Performing a prescribed burn on the suppressed zone produces a much more intense fire than on the previously-burned zone. The pattern across multiple suppression events reveals the cumulative fuel debt.
- **Consequence**: Drives the agent toward a management strategy of using prescribed burns proactively rather than relying on suppression. Suppression becomes a last resort, used only when a fire threatens to become catastrophic. The agent must "pay down" fuel debt in previously suppressed zones with subsequent thinning or prescribed burns.

### 5.2 Constraints (Shared Limits / Budgets)

**Constraint 1 — Annual Budget with Synergistic Discounts**
- **What is hidden**: The annual budget of 120 units is replenished only at year start. But **combo discounts** exist: if thin(ladder) and prescribe_burn are performed on the same zone in the same year, the prescribe_burn costs only 15 (instead of 25) because the thinning already prepared the site. If thin(surface) is followed by prescribe_burn in the same season, the burn costs 10 (slash from thinning feeds the burn, making it more efficient).
- **How discovered**: The agent performs thin(ladder) on zone_01 in Spring, then prescribe_burn on zone_01 in Fall of the same year. The cost is reported as 15+15=30 total instead of the expected 15+25=40. By testing different orderings, they discover which combinations yield discounts.
- **Consequence**: Rewards strategic planning: the agent should cluster treatments on the same zone within a single year rather than spreading thin across zones. This creates a resource-management puzzle where the agent must decide whether to treat many zones lightly or a few zones intensively.

**Constraint 2 — Active Fire Escalation Feedback Loop**
- **What is hidden**: Each season an active fire remains uncontrolled, its fire_intensity increases based on ladder_fuel_density. If two adjacent zones both have active fire, each fire's intensity growth rate doubles (representing a merged fire front). A fire that reaches intensity 0.9 becomes "unstoppable" — suppress() always fails, and the fire will burn until it consumes all available fuel (up to 3 seasons), causing catastrophic severity (1.0) in every zone it passes through.
- **How discovered**: The agent has two adjacent zones ignite and fails to suppress one quickly. They observe the fire spread and the growing intensity. If they call suppress on a fire with intensity already at 0.9, they get "SUPPRESSION IMPOSSIBLE — fire has grown beyond control capacity." The merging mechanic is discovered when two adjacent fires both escalate faster than expected.
- **Consequence**: Creates urgency: the agent cannot afford to let fires burn unattended, especially in high-ladder-fuel zones. If a fire starts and suppression is too expensive, they must thin adjacent zones to create fuel breaks (reducing ladder_fuel_density in neighboring zones lowers spread probability). This forces real-time crisis management.

## 6. Reference Data

### 6.1 Weather Pattern Reference (hidden, per-episode assignment)
| Pattern | Natural Ignition Prob (Summer) | Burn Escape Penalty | Suppression Penalty | Frequency |
|---|---|---|---|---|
| "dry" | 20% per Summer | Fall: +30% escape; Spring: +10% | Summer: -20% success | 70% |
| "wet" | 10% per Summer | None | None | 30% |

### 6.2 Successional Stage Transition Table (hidden)
| Current Stage | → Next Stage | Time Since Fire Required | Additional Conditions |
|---|---|---|---|
| grassland | shrubland | ≥ 8 seasons | None |
| shrubland | young_forest | ≥ 16 seasons | serotinous_seedbank > 0.2 |
| young_forest | mature_forest | ≥ 30 seasons | serotinous_seedbank > 0.2 |
| any | regresses one stage | immediately after fire | if burn_severity ≥ 0.9 (20% chance per zone) |

### 6.3 Fuel Accumulation Rates (hidden, per season)
| Fuel Type | Base Rate | Time-since-fire multiplier | Cap |
|---|---|---|---|
| surface_fuel_load | +0.04 | × (1 + time_since_fire/20) | 3.0 |
| ladder_fuel_density | +0.03 | × (1 + time_since_fire/20) | 2.0 |

### 6.4 Stage-Dependent Fuel Multipliers (hidden)
| Successional Stage | Surface accel multiplier | Ladder accel multiplier |
|---|---|---|
| grassland | 0.5 | 0.3 |
| shrubland | 1.2 | 1.5 |
| young_forest | 1.0 | 1.0 |
| mature_forest | 0.8 | 0.6 |

### 6.5 Cost Reference Table (observable via tool description and experience)
| Operation | Base Cost | Combo Discount | Notes |
|---|---|---|---|
| prescribe_burn | 25 | 15 if same-zone thin(ladder) done same year; 10 if same-zone thin(surface) same season | Spring/Fall only |
| thin(ladder) | 15 | — | Adds +0.05 surface_fuel (slash) |
| thin(surface) | 15 | — | — |
| thin(crown) | 20 | — | Adds +0.1 surface_fuel (slash); -0.02 serotinous_seedbank |
| suppress | 20 + floor(intensity×30) | — | Success prob. decreases with intensity and dry-summer |
| order_soil_sample | 5 | — | Reveals qualitative seed bank info |
| Annual budget | 120 | — | Resets each year at Spring |

### 6.6 Zone Topology (fixed)
```
zone_01 ↔ zone_02 ↔ zone_03 ↔ zone_04 ↔ zone_05
                                                  ↕ (wrap)
                                               zone_01
```
Fire spreads from zone_N to zone_{N+1} (wrapping zone_05→zone_01).

### 6.7 Initial Conditions (default episode)
| Zone | Stage | Surface (hidden) | Ladder (hidden) | Canopy Ht (hidden) | Seedbank (hidden) | Time Since Fire |
|---|---|---|---|---|---|---|
| zone_01 | young_forest | 0.3 | 0.2 | 3.0 | 0.3 | 5 |
| zone_02 | young_forest | 0.35 | 0.15 | 3.5 | 0.25 | 7 |
| zone_03 | mature_forest | 0.5 | 0.4 | 5.0 | 0.4 | 15 |
| zone_04 | shrubland | 0.15 | 0.1 | 1.0 | 0.5 | 3 |
| zone_05 | young_forest | 0.4 | 0.25 | 3.0 | 0.3 | 6 |

Zone_03 starts with hidden high ladder fuel and long unburned interval — a ticking time bomb the agent must discover and treat before the first Summer natural ignition check.