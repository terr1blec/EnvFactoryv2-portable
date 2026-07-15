# DeepBlue — A Marine Aquarium Ecosystem Simulation

## 1. Direction
DeepBlue fills the gap of a closed aquatic ecosystem with hidden biogeochemical cycles — no existing environment models the multi-step nitrogen cycle, the calcium/alkalinity/magnesium interdependency, or the delayed-cascade failure modes specific to aquarium life support. It adds a new mechanics kind to the catalogue: a **multi-stage biological filter maturation process** that the agent must discover and manage across time.

## 2. Overview
The agent starts with a bare 55-gallon saltwater aquarium (filled, salted, heated). Over 90 simulated days, the agent must establish a stable, healthy reef ecosystem — measurable water parameters within target ranges AND no fish/coral losses for 30 consecutive days. The core challenge is discovering and managing the **hidden nitrogen cycle** (ammonia → nitrite → nitrate via bacterial colonies that take days to establish), the **interdependent Big Three chemistry** (calcium, alkalinity, magnesium are consumed together by corals and must be dosed in balance), and the **delayed-consequence failure modes** (overfeeding triggers an ammonia spike 24 hours later; adding too many fish at once overwhelms immature bacterial colonies; incompatible species fight only after days of cohabitation). All water chemistry values are hidden behind qualitative test kits (e.g., "ammonia: elevated" not "2.4 ppm") — the agent must infer exact thresholds from repeated testing and correlation with observable fish distress.

## 3. Entities

### TankState
Global simulation state.

| Field | Type | Default | Description |
|---|---|---|---|
| `day` | integer | 0 | Current simulation day (0–89). Incremented by `advance_time`. |
| `is_active` | boolean | true | True while episode runs; set false on win, loss (all fish dead or budget depleted) or call limit (250). |
| `total_calls` | integer | 0 | Cumulative tool calls this episode. |
| `budget` | integer | 500 | Budget units. Spent on fish, coral, equipment, supplies, and water changes. |
| `tank_volume_gallons` | integer | 55 | Fixed tank volume. |
| `temperature_f` | float | 78.0 | Water temperature °F. Set by `adjust_temperature`. Drifts ±0.5°F per day toward ambient (76°F). |
| `salinity_ppt` | float | 35.0 | Salinity in parts per thousand. Drifts +0.1/day from evaporation. |
| `consecutive_healthy_days` | integer | 0 | Days with all water params in range AND no deaths. Win requires ≥ 30. |
| `max_healthy_days_target` | integer | 30 | Win condition threshold. |
| `total_deaths` | integer | 0 | Cumulative livestock deaths. Any death resets `consecutive_healthy_days` to 0. |
| `algae_bloom_type` | string | null | Current nuisance algae: null, 'diatoms', 'green_hair', 'cyanobacteria', 'dinoflagellates'. Set by `advance_time` when conditions trigger. |
| `algae_coverage_pct` | float | 0.0 | 0–100. Visible surface coverage. Readable via `inspect_tank`. |
| `disease_active` | boolean | false | True if a disease outbreak (ich/velvet) is ongoing. |
| `disease_type` | string | null | 'ich' or 'velvet' if disease_active. |
| `light_photoperiod_hours` | integer | 8 | Hours of light per day (4–16). Set by `adjust_lighting`. |
| `light_intensity` | string | 'medium' | 'low', 'medium', 'high'. Set by `adjust_lighting`. |
| `last_event_log` | list[string] | [] | Key events from the last `advance_time` call. |

### WaterParameters
Water chemistry state (hidden behind qualitative tests).

| Field | Type | Default | Description |
|---|---|---|---|
| `ammonia_ppm` | float | 0.0 | NH3/NH4 concentration (0.0–10.0). Toxic > 0.5. Produced by fish waste, decaying food, dead organisms. |
| `nitrite_ppm` | float | 0.0 | NO2 concentration (0.0–10.0). Toxic > 1.0. Produced by Nitrosomonas bacteria oxidizing ammonia. |
| `nitrate_ppm` | float | 0.0 | NO3 concentration (0.0–100.0). Low toxicity; > 20 fuels algae blooms. Produced by Nitrospira bacteria oxidizing nitrite. |
| `phosphate_ppm` | float | 0.0 | PO4 concentration (0.0–5.0). > 0.10 fuels algae blooms. Enters via fish food, fish waste. |
| `ph` | float | 8.2 | Acidity (7.6–8.6). Drifts down from CO2 buildup. |
| `alkalinity_dkh` | float | 8.0 | Carbonate hardness (2–16 dKH). Consumed by coral growth and coralline algae. |
| `calcium_ppm` | float | 420 | Ca2+ concentration (200–500). Consumed by coral growth. |
| `magnesium_ppm` | float | 1350 | Mg2+ concentration (1000–1600). Stabilizes calcium and alkalinity; below 1200 causes precipitation. |
| `oxygen_saturation_pct` | float | 95.0 | DO saturation (60–110%). Drops at high temp (>82°F) and high bioload. |

### BacterialColony
The hidden biological filter — the core discovery mechanic.

| Field | Type | Default | Description |
|---|---|---|---|
| `ammonia_oxidizer_population` | float | 0.0 | Nitrosomonas-type bacteria population (0–1000). Grows proportionally to ammonia availability and surface area. Converts ammonia → nitrite. Doubling time ~24 hours in ideal conditions. |
| `nitrite_oxidizer_population` | float | 0.0 | Nitrospira-type bacteria population (0–1000). Grows proportionally to nitrite availability and surface area. Converts nitrite → nitrate. Doubling time ~36 hours (slower than ammonia oxidizers). |
| `biofilm_maturity` | float | 0.0 | Composite maturity (0.0–1.0) of the biological filter. Increases as both bacteria colonize. Affects resilience to shocks. |
| `surface_area_factor` | float | 0.5 | Effective biological surface area multiplier (0.3–2.0). Increased by adding live rock, bio-media, or sand. Default 0.5 for bare glass tank; live rock adds +0.3 per 10 lbs. |

### Fish (array)
Each fish in the aquarium.

| Field | Type | Default | Description |
|---|---|---|---|
| `fish_id` | string | — | Unique identifier: 'clownfish_01', 'tang_01', etc. |
| `species` | string | — | Species key from Reference Data. |
| `size_cm` | float | — | Size in cm. Affects bioload and aggression. |
| `health_status` | string | 'healthy' | 'healthy', 'stressed', 'diseased_ich', 'diseased_velvet', 'dead'. |
| `stress_level` | float | 0.0 | 0.0–1.0. Increased by poor water quality, aggression, temperature swings. At 1.0, fish dies. |
| `days_in_tank` | integer | 0 | Days since introduction. |
| `hunger_level` | float | 0.0 | 0.0–1.0. Increases daily. At 0.7+, fish becomes stressed. At 1.0, fish dies of starvation. |
| `last_fed_day` | integer | — | Day of last feeding. |

### Coral (array)
Each coral colony.

| Field | Type | Default | Description |
|---|---|---|---|
| `coral_id` | string | — | Unique identifier: 'hammer_01', 'zoanthid_01', etc. |
| `species` | string | — | Species key from Reference Data. |
| `health_status` | string | 'healthy' | 'healthy', 'stressed_bleaching', 'stressed_rtn', 'dead'. |
| `growth_pct` | float | 0.0 | 0–100. Growth completion toward visible size increase. |
| `color_quality` | string | 'good' | 'good', 'fading', 'browned', 'bleached'. Reflects nutrient/light balance. |
| `coral_type` | string | — | 'SPS' (small polyp stony), 'LPS' (large polyp stony), 'soft', 'zoanthid'. Affects calcium/alkalinity consumption rate. |

### Invertebrate (array)
Clean-up crew members.

| Field | Type | Default | Description |
|---|---|---|---|
| `invert_id` | string | — | Unique identifier: 'snail_trochus_01', 'hermit_01', etc. |
| `species` | string | — | Species key from Reference Data. |
| `is_alive` | boolean | true | Alive/dead status. |
| `algae_consumption_rate` | float | — | Units of algae coverage consumed per day. |

### Equipment

| Field | Type | Default | Description |
|---|---|---|---|
| `has_protein_skimmer` | boolean | false | If true, reduces DOC (dissolved organic carbon) by 30%/day, slowing nitrate/phosphate buildup. |
| `skimmer_efficiency` | float | 0.0 | 0.0–1.0. Decreases by 0.05/day from clogging; restored to 1.0 by cleaning. |
| `has_heater` | boolean | true | Heater present. |
| `has_filter` | boolean | true | Basic mechanical filter present. |
| `filter_efficiency` | float | 0.8 | 0.0–1.0. Decreases by 0.05/day; cleaned via `clean_filter`. |
| `has_live_rock_lbs` | integer | 0 | Pounds of live rock. Each 10 lbs adds 0.3 surface_area_factor. |
| `has_sand_bed` | boolean | false | If true, provides denitrification (slow nitrate reduction) and adds 0.1 surface_area_factor. |
| `has_quarantine_tank` | boolean | false | If true, new fish can be quarantined to prevent disease introduction. |

## 4. Tools

### `inspect_tank`
Returns a qualitative snapshot of the aquarium.

**Parameters:** none  
**Returns:** dict with day, temperature_f (integer rounded), salinity_ppt (integer rounded), algae_bloom_type, algae_coverage_pct (qualitative band: 'none' 0, 'trace' 1–10, 'light' 11–30, 'moderate' 31–60, 'heavy' 61–100), livestock_counts (fish_count, coral_count, invert_count, total_deaths), consecutive_healthy_days, equipment_status (skimmer present/absent, filter condition band, live rock lbs), and last_event_log.

**Failures:** none.

### `test_water`
Returns qualitative water parameter readings using a "test kit" metaphor.

**Parameters:** none  
**Returns:** dict with each parameter in qualitative bands. Ammonia, nitrite: 'undetectable' (0), 'trace' (0.01–0.25), 'low' (0.26–0.50), 'elevated' (0.51–1.0), 'high' (1.01–3.0), 'dangerous' (>3.0). Nitrate: 'undetectable' (0), 'low' (0.1–5), 'moderate' (6–20), 'high' (21–50), 'very high' (>50). Phosphate: 'undetectable' (<0.02), 'low' (0.02–0.05), 'moderate' (0.06–0.15), 'high' (0.16–0.5), 'very high' (>0.5). Alkalinity: 'very low' (<4), 'low' (4–6), 'moderate' (7–9), 'high' (10–12), 'very high' (>12) dKH. Calcium: 'low' (<350), 'moderate' (350–400), 'good' (401–450), 'high' (451–500), 'very high' (>500) ppm. Magnesium: 'low' (<1150), 'moderate' (1150–1299), 'good' (1300–1400), 'high' (1401–1500), 'very high' (>1500) ppm. pH: numeric rounded to one decimal (e.g., 8.2). Temperature: numeric rounded to integer °F. Salinity: numeric rounded to one decimal ppt.

**Failures:** none.

### `test_water_precise`
Returns semi-quantitative readings at a cost.

**Parameters:** none  
**Cost:** 10 budget  
**Returns:** Same as `test_water` but ammonia, nitrite reported in bands of 0.25 (e.g., '0.50–0.75'), nitrate in bands of 5 (e.g., '15–20'), phosphate in bands of 0.02 (e.g., '0.04–0.06'), calcium in bands of 10 (e.g., '410–420'), alkalinity in bands of 0.5 dKH, magnesium in bands of 25.  
**Failures:** 'BUDGET EXHAUSTED.' if budget < 10.

### `add_fish`
Attempts to introduce a fish to the tank.

**Parameters:**
- `species` (string): Species key from reference data.
- `size` (string, default 'medium'): 'small', 'medium', 'large'.

**Behavior:** Checks budget (deducts cost from reference data). If fish count >= max_stocking_level (computed as floor(surface_area_factor * 4)), refuses: 'Biological filter cannot support more fish — ammonia risk too high.' If `has_quarantine_tank` is false, rolls a hidden disease_introduction_chance (15% for new fish without quarantine; 2% with quarantine). If disease introduced, sets `disease_active` and `disease_type` after a 3–5 day incubation (symptoms appear after `advance_time` calls). Checks species compatibility against all existing fish — if conflict found (e.g., two tangs, or lionfish with small fish), a warning is returned but the fish is added with elevated initial stress (0.3). Adds fish to array with fish_id (species + incrementing counter), health_status='healthy', stress_level=0.1 (0.3 if conflict warned), days_in_tank=0, hunger_level=0.0, last_fed_day=day.

**Returns:** dict with fish_id, species, cost, compatibility_warning (if any).  
**Failures:** 'Unknown species.' if species not in reference data. 'BUDGET EXHAUSTED.' if budget insufficient. 'Tank cannot support more fish — ammonia risk too high.' if at stocking limit.

### `remove_fish`
Removes a fish from the tank (simulates rehoming).

**Parameters:**
- `fish_id` (string): Fish ID to remove.

**Behavior:** Removes fish from array. If fish had disease, reduces disease_active transmission potential. No refund.  
**Returns:** confirmation message.  
**Failures:** 'Fish not found.' if fish_id invalid.

### `add_coral`
Introduces a coral to the tank.

**Parameters:**
- `species` (string): Coral species key from reference data.

**Behavior:** Checks budget. Checks water parameters against coral's hidden tolerance ranges (e.g., SPS corals require alkalinity ≥ 7 dKH, calcium ≥ 400; if not met, warning returned and initial health is 'stressed'). Adds to coral array.  
**Returns:** dict with coral_id, cost, water_quality_warning (if any).  
**Failures:** 'Unknown coral species.' 'BUDGET EXHAUSTED.'

### `add_invert`
Introduces a cleanup crew invertebrate.

**Parameters:**
- `species` (string): Invert species key.

**Behavior:** Checks budget. Adds to invert array. Each invert consumes algae at its consumption_rate per day.  
**Returns:** invert_id and cost.  
**Failures:** 'Unknown invertebrate species.' 'BUDGET EXHAUSTED.'

### `feed_fish`
Feeds the fish.

**Parameters:**
- `amount` (string, default 'normal'): 'light', 'normal', 'heavy'.

**Behavior:** Resets all fish hunger_level to 0.0. Adds nutrients: 'light' → 0.1 ammonia_production, 'normal' → 0.3, 'heavy' → 0.8 (these are processed into actual ammonia via `advance_time`). Heavy feeding also adds 0.02 phosphate. If no fish present, returns warning but still adds nutrients (decaying food).  
**Returns:** confirmation with amount.  
**Failures:** none.

### `change_water`
Performs a partial water change.

**Parameters:**
- `percentage` (integer, default 20): 10, 20, or 30 percent.

**Behavior:** Reduces nitrate by percentage/100 (e.g., 20% change reduces nitrate by 20%), phosphate by percentage/100, and dilutes other toxins proportionally. Replenishes calcium, alkalinity, magnesium by 5% of the deficit from target ranges. Costs: 5 budget per 10% change. Causes temporary fish stress: +0.05 stress per 10% changed (cumulative), decaying at 0.02/day.  
**Returns:** confirmation with cost and qualitative before/after on nitrate.  
**Failures:** 'BUDGET EXHAUSTED.' 'Percentage must be 10, 20, or 30.'

### `adjust_temperature`
Sets heater temperature.

**Parameters:**
- `target_f` (float): Target temperature in °F (72–84).

**Behavior:** Sets tank temperature to target. Rapid changes (>2°F from current) cause fish stress: +0.1 stress per °F change over 2.  
**Returns:** confirmation.  
**Failures:** 'Temperature must be between 72 and 84°F.'

### `adjust_lighting`
Sets light photoperiod and intensity.

**Parameters:**
- `photoperiod_hours` (integer, default 8): 4–16.
- `intensity` (string, default 'medium'): 'low', 'medium', 'high'.

**Behavior:** Updates light settings. The combination of long photoperiod (>10h) + high intensity + elevated nutrients (nitrate > 20 or phosphate > 0.10) triggers algae bloom acceleration on next `advance_time`.  
**Returns:** confirmation.  
**Failures:** 'Photoperiod must be 4–16 hours.' 'Intensity must be low, medium, or high.'

### `add_equipment`
Purchases and installs equipment.

**Parameters:**
- `equipment_type` (string): 'protein_skimmer' (cost 50), 'live_rock_10lbs' (cost 30), 'live_rock_20lbs' (cost 55), 'sand_bed' (cost 25), 'quarantine_tank' (cost 35), 'bio_media' (cost 20).

**Behavior:** Updates equipment state. Live rock increases `surface_area_factor` by 0.3 per 10 lbs (up to max 2.0). Sand bed enables denitrification (reduces nitrate by 1 ppm/day). Bio media adds 0.2 surface_area_factor.  
**Returns:** confirmation with cost.  
**Failures:** 'BUDGET EXHAUSTED.' 'Equipment already installed.' (for skimmer, sand_bed, quarantine_tank, bio_media which can only be added once).

### `clean_equipment`
Cleans filter or protein skimmer.

**Parameters:**
- `item` (string): 'filter' or 'skimmer'.

**Behavior:** Resets filter_efficiency to 0.8 or skimmer_efficiency to 1.0. Costs 0 but uses a "maintenance action" slot (max 1 per day — enforced by environment state tracking).  
**Returns:** confirmation.  
**Failures:** 'Item must be filter or skimmer.' 'Already performed maintenance today.'

### `dose_supplement`
Doses a chemical supplement.

**Parameters:**
- `supplement` (string): 'alkalinity', 'calcium', 'magnesium', 'bacteria_starter'.
- `amount` (string, default 'standard'): 'light', 'standard', 'heavy'.

**Behavior:** Changes water parameters by:
- alkalinity: light +0.5, standard +1.0, heavy +2.0 dKH. Cost: 5, 8, 12.
- calcium: light +10, standard +20, heavy +40 ppm. Cost: 5, 8, 12.
- magnesium: light +15, standard +30, heavy +60 ppm. Cost: 5, 8, 12.
- bacteria_starter: adds 50 to ammonia_oxidizer_population and 30 to nitrite_oxidizer_population. Cost: 15.

If calcium and alkalinity are both dosed on the same day without a 15-minute separation (enforced by checking if either was dosed this day already), there's a risk of precipitation: if alkalinity > 10 AND calcium > 450, they precipitate (alkalinity drops by 2, calcium drops by 40, water turns cloudy for 1 day).

**Returns:** confirmation with before/after qualitative.  
**Failures:** 'BUDGET EXHAUSTED.' 'Unknown supplement.'

### `advance_time`
Advances the simulation by days.

**Parameters:**
- `days` (integer, default 1): 1–7.

**Behavior:** For each day, performs the following in order:

1. **Fish metabolism**: Each live fish produces ammonia based on bioload factor (0.1 for small, 0.2 for medium, 0.4 for large) * hunger_level_multiplier (1.0 if recently fed, 1.5 if hungry > 0.5). Adds to pending ammonia pool.
2. **Uneaten food decay**: If feeding was done this day, any excess food (amount beyond what fish need) decays, adding to ammonia pool. Heavy feeding when few fish = significant excess.
3. **Ammonia processing**: `ammonia_oxidizer_population` processes ammonia into nitrite at rate = population / 100 (capped at current ammonia). Ammonia_oxidizer grows: +population * 0.05 * min(ammonia, 2.0) / 2.0 — growth rate depends on available ammonia.
4. **Nitrite processing**: `nitrite_oxidizer_population` processes nitrite into nitrate at rate = population / 150 (capped at current nitrite). Nitrite_oxidizer grows: +population * 0.03 * min(nitrite, 2.0) / 2.0 — slower growth than ammonia oxidizers.
5. **Bacterial die-off**: If ammonia < 0.1 and no fish present, ammonia_oxidizer shrinks by 10%/day. If nitrite < 0.1, nitrite_oxidizer shrinks by 8%/day.
6. **Coral consumption**: Each SPS coral consumes 0.2 dKH alkalinity and 4 ppm calcium per day. LPS consumes 0.1 dKH and 2 ppm calcium. Soft corals consume trace amounts (0.02 dKH, 0.5 ppm). Magnesium decreases by 0.3 per dKH consumed.
7. **Algae dynamics**: If nitrate > 20 OR phosphate > 0.10, and photoperiod > 8h, algae grows: +coverage = (nitrate/50 + phosphate/0.2) * (photoperiod/12) * (intensity_factor where low=0.5, medium=1.0, high=1.5) * 0.5. Inverts consume algae at their rates. If algae_coverage > 30 and conditions persist, bloom_type transitions: first diatoms (if new tank < 30 days), then green_hair, then cyanobacteria.
8. **Disease progression**: If disease_active, spread chance = 10% per day to healthy fish. Symptomatic fish lose health.
9. **Fish stress updates**: stress increases from poor water (ammonia > 0.2 → +0.1/day, nitrite > 0.5 → +0.05/day), temperature outside 76–80°F (+0.05/day per °F outside range). stress decreases by 0.02/day if all conditions good. If stress ≥ 1.0, fish dies.
10. **Evaporation**: salinity increases by 0.1 ppt/day.
11. **pH drift**: pH drops 0.01/day from CO2 buildup (reversed by water changes or protein skimmer).
12. **Hunger**: Each fish hunger_level += 0.2/day. If ≥ 0.7, stress increases. If ≥ 1.0, fish dies.
13. **Skimmer**: If present, reduces nitrate by 0.5 ppm/day and phosphate by 0.005 ppm/day.
14. **Sand bed**: If present, reduces nitrate by 1.0 ppm/day (denitrification).
15. **Temperature drift**: Tank temp drifts 0.3°F toward ambient (76°F) unless heater compensates (heater maintains within 1°F of setpoint if within 72–84°F range).
16. **Check deaths**: Any fish_death → consecutive_healthy_days resets to 0, total_deaths increments.
17. **Check win condition**: If no deaths today AND all parameters in range (ammonia ≤ 0.25, nitrite ≤ 0.5, nitrate ≤ 20, phosphate ≤ 0.10, temp 76–80°F, salinity 34–36, pH 7.8–8.5, alkalinity 7–11, calcium 380–450, magnesium 1250–1400), consecutive_healthy_days increments. 
18. **Budget**: No passive income. One-time annual subsidy of 100 at day 30 and day 60.

**Returns:** dict with new day, events list (e.g., 'Ammonia spike detected: 1.2 ppm', 'Nitrite rising: 0.8 ppm', 'Clownfish_01 appears stressed', 'Green hair algae spreading on rockwork', 'Water change needed — nitrate at 35 ppm'), deaths (list of fish_ids that died), disease_status_change (if any), and consecutive_healthy_days.

**Failures:** 'Days must be 1–7.' If is_active is false, returns 'Episode is no longer active.'

### `add_live_rock`
Alias/convenience for add_equipment('live_rock_10lbs') and add_equipment('live_rock_20lbs'). Same behavior.

### `declare_success`
Attempts to win the episode.

**Parameters:** none  
**Behavior:** Checks consecutive_healthy_days >= 30 AND day >= 30. If yes, sets is_active=false, returns 'SUCCESS — Reef ecosystem stable for 30 consecutive days.' Otherwise returns why not met.  
**Failures:** none.

## 5. Hidden Mechanics

### Rules

#### R1 — The Nitrogen Cycle (Three-Phase Biological Filter Maturation)
**What is hidden:** The agent starts with a sterile tank — `ammonia_oxidizer_population` and `nitrite_oxidizer_population` are both zero. No bacteria exist. Adding fish produces ammonia (toxic), but there is nothing to process it. Only after 4–7 days does ammonia_oxidizer bacteria begin to colonize (visible only as a qualitative change in test results: ammonia stays 'high' then gradually drops while nitrite appears). Then a further 7–14 days later, nitrite_oxidizer establishes. The agent does not know these populations exist, their growth rates, or that nitrite_oxidizer grows slower than ammonia_oxidizer.

**How it is discovered:** The agent adds fish, tests water daily. Day 1–4: ammonia tests 'elevated' or 'high'. Day 5–8: ammonia drops to 'trace' while nitrite rises to 'elevated' (the first nitrite reading). Day 12–20: nitrite drops to 'trace' and nitrate rises to 'moderate'. The agent must correlate the timeline with their actions. The key clue: adding more fish during the nitrite phase causes ammonia to spike again (the existing bacteria can't handle the load), whereas adding fish after both readings are zero does not.

**Consequence:** Adding too many fish too fast (before cycle completes) causes ammonia to spike to 'dangerous' levels → fish stress → fish death → more ammonia from decay → cascade. The agent must either wait for the cycle to complete, dose bottled bacteria starter (which adds 50/30 to populations), or add live rock (which seeds bacteria via increased surface_area_factor).

#### R2 — Delayed Disease Introduction from Unquarantined Fish
**What is hidden:** Adding fish without a quarantine tank has a 15% chance per fish of introducing ich or velvet. The disease incubates for 3–5 days before symptoms appear (first sign: a fish scratching against rocks, then visible white spots/velvet sheen). The disease then spreads to other fish at 10% per day. The incubation period means the agent cannot connect the symptom to the specific fish that brought it.

**How it is discovered:** The agent adds a fish on day 5. On day 9, a fish shows spots. The agent may treat (raise temperature to 82°F for 10 days speeds up ich lifecycle, or dose medication). If the agent never quarantines and this happens twice, they can infer the correlation. If they install a quarantine tank (cost 35) and use it, the introduction chance drops to 2% — proving the mechanic.

**Consequence:** Untreated disease kills fish. Each death resets consecutive_healthy_days to 0. Treatment requires identifying the disease type from symptoms (ich = white spots like salt grains; velvet = gold/rust dust sheen, rapid breathing) and using the right intervention. Wrong treatment is ineffective.

#### R3 — The Magnesium Threshold for Calcium/Alkalinity Stability
**What is hidden:** When magnesium drops below 1200 ppm (qualitative 'low' band), calcium and alkalinity spontaneously precipitate out of solution as calcium carbonate. The water turns visibly 'cloudy' for 1 day, calcium drops by 40 ppm, alkalinity drops by 2 dKH. This creates a puzzling failure mode: the agent tests calcium and alkalinity, finds them low, doses them, and they keep dropping because the underlying magnesium deficiency is the root cause.

**How it is discovered:** The agent notices that dosing calcium and alkalinity has little lasting effect — they're 'moderate' one day and 'low' the next. A precise water test (cost 10) reveals magnesium is 'low'. Dosing magnesium to bring it > 1250 stabilizes calcium and alkalinity consumption. The chain: corals consume all three → if magnesium isn't dosed, it drops → threshold is crossed → sudden precipitation → agent observes cloudy water and simultaneous drop in both calcium and alkalinity.

**Consequence:** Wasting budget on ineffective calcium/alkalinity dosing, plus harm to corals from parameter instability. Only discovered by testing magnesium specifically.

### Constraints

#### C1 — Cumulative Bioload vs. Bacterial Processing Capacity
**What is hidden:** Each fish has a bioload weight (small=0.3, medium=0.6, large=1.2). The total bioload must not exceed the bacterial colony's processing capacity, which is `(ammonia_oxidizer_population / 100) * surface_area_factor`. If total bioload exceeds capacity, ammonia accumulates faster than it can be processed, even if the cycle appears "complete."

**How it is discovered:** The agent cycles the tank (ammonia→nitrite→nitrate, both zero), adds one fish (fine), adds another (fine), adds a third... and suddenly ammonia spikes to 'low' again. Adding live rock (which increases surface_area_factor) increases capacity without adding more bacteria — a clue that surface area matters. The constraint is cumulative across all fish, so each new addition narrows future capacity.

**Consequence:** The agent cannot stock all desired fish at once. They must either: (a) add live rock or bio-media to increase surface_area_factor, (b) dose bacteria starter to boost populations, or (c) keep bioload low. The constraint persists across the entire episode — it never resets — so early overstocking causes chronic ammonia problems.

#### C2 — Shared Nutrient Budget: Feeding Fuels Both Fish AND Algae
**What is hidden:** Every feeding adds nutrients (ammonia precursors and phosphate) to the water. These nutrients are processed by bacteria into nitrate and phosphate. The same nitrate and phosphate pool is shared between coral health (corals need low but detectable levels) and algae growth (which accelerates when levels exceed thresholds). Overfeeding to "make fish happy" (reduce stress) has the delayed consequence of fueling algae blooms.

**How it is discovered:** The agent feeds 'heavy' for 3–5 days. Initially, fish are healthy. But 5–8 days later (the processing lag), nitrate tests 'high' and phosphate tests 'moderate'. Algae coverage rises from 'trace' to 'light'. If the agent reduces feeding to 'light', after 5–7 days nitrate drops and algae stabilizes. The lag makes the connection non-obvious — the agent sees algae appearing days after they last fed heavily.

**Consequence:** An algae bloom (coverage > 50%) outcompetes corals for light and space, causes coral stress/bleaching, and is difficult to reverse without manual removal via inverts (which cost budget), water changes (which cost budget), or reducing light (which also slows coral growth). The agent must find the Goldilocks feeding level.

## 6. Reference Data

### Fish Species
| Species Key | Name | Size Options | Bioload | Cost | Aggression Group | Tank Min (gal) | Notes |
|---|---|---|---|---|---|---|---|
| `ocellaris_clownfish` | Ocellaris Clownfish | small/medium | 0.6 | 25 | peaceful | 20 | Hardy beginner fish |
| `blue_green_chromis` | Blue Green Chromis | small | 0.3 | 15 | peaceful_school | 30 | Schooling; needs 3+ |
| `yellow_tang` | Yellow Tang | medium/large | 1.2 | 60 | semi_aggressive | 75 | Conflicts with other tangs |
| `firefish` | Firefish | small | 0.3 | 30 | peaceful | 20 | Shy; needs hiding spots |
| `royal_gramma` | Royal Gramma | small | 0.3 | 35 | peaceful | 20 | Territorial with own kind |
| `pajama_cardinal` | Pajama Cardinal | small | 0.3 | 25 | peaceful | 25 | Schooling; needs 2+ |
| `bangaii_cardinal` | Banggai Cardinal | small | 0.3 | 30 | peaceful | 25 | Can be kept in pairs |
| `clown_goby` | Clown Goby | small | 0.3 | 20 | peaceful | 10 | Nano-friendly |
| `neon_goby` | Neon Goby | small | 0.3 | 20 | peaceful | 10 | Cleaner fish |
| `sixline_wrasse` | Sixline Wrasse | small | 0.3 | 35 | semi_aggressive | 30 | Aggressive toward other wrasses |
| `dwarf_angelfish_coral` | Coral Beauty Angelfish | small/medium | 0.6 | 50 | semi_aggressive | 55 | May nip at corals |
| `flame_angelfish` | Flame Angelfish | small/medium | 0.6 | 70 | semi_aggressive | 55 | May nip at LPS corals |
| `lawnmower_blenny` | Lawnmower Blenny | small | 0.3 | 30 | peaceful | 20 | Eats algae |
| `watchman_goby` | Watchman Goby | small | 0.3 | 25 | peaceful | 20 | Pair with pistol shrimp |
| `percula_clownfish` | Percula Clownfish | small/medium | 0.6 | 35 | peaceful | 20 | Similar to ocellaris |
| `foxface_rabbitfish` | Foxface Rabbitfish | medium/large | 1.2 | 55 | peaceful | 70 | Venomous spines; eats algae |
| `kole_tang` | Kole Tang | medium | 0.8 | 65 | semi_aggressive | 70 | Conflicts with other tangs |
| `blue_hippo_tang` | Blue Hippo Tang | medium/large | 1.2 | 80 | semi_aggressive | 100 | Conflicts with other tangs |
| `dragonet_mandarin` | Mandarin Dragonet | small | 0.3 | 40 | peaceful | 30 | Requires established pod population |
| `engineer_goby` | Engineer Goby | medium | 0.6 | 20 | peaceful | 40 | Sand sifter |

### Coral Species
| Species Key | Name | Type | Cost | Alkalinity Consumption | Calcium Consumption | Light Need | Notes |
|---|---|---|---|---|---|---|---|
| `hammer_coral` | Hammer Coral | LPS | 45 | 0.1 | 2 | medium | Moderate difficulty |
| `torch_coral` | Torch Coral | LPS | 50 | 0.1 | 2 | medium | Aggressive sweeper tentacles |
| `frogspawn` | Frogspawn Coral | LPS | 45 | 0.1 | 2 | medium | Similar to hammer |
| `zoanthid` | Zoanthids | zoanthid | 20 | 0.02 | 0.5 | low-medium | Easy beginner coral |
| `mushroom` | Mushroom Coral | soft | 15 | 0.02 | 0.5 | low | Very hardy |
| `kenya_tree` | Kenya Tree Coral | soft | 20 | 0.02 | 0.5 | low-medium | Fast growing, invasive |
| `green_star_polyp` | Green Star Polyps | soft | 20 | 0.02 | 0.5 | medium | Carpeting coral |
| `acropora_staghorn` | Acropora Staghorn | SPS | 65 | 0.2 | 4 | high | Difficult; needs stable params |
| `montipora_cap` | Montipora Caps | SPS | 50 | 0.2 | 4 | high | Plate-growing; moderate SPS |
| `birdnest` | Birdnest Coral | SPS | 55 | 0.2 | 4 | high | Branching SPS |
| `acan` | Acan Lords | LPS | 40 | 0.1 | 2 | low-medium | Fleshy polyp coral |
| `favites` | Favites Brain Coral | LPS | 35 | 0.1 | 2 | medium | Encrusting brain coral |
| `goniopora` | Goniopora | LPS | 60 | 0.15 | 3 | medium | Flower pot coral; difficult |
| `duncanopsammia` | Duncan Coral | LPS | 35 | 0.1 | 2 | medium | Branching; grows well |
| `leptastrea` | Leptastrea | LPS | 30 | 0.1 | 2 | low-medium | Encrusting; very hardy |

### Invertebrate Species (Cleanup Crew)
| Species Key | Name | Cost | Algae Consumption (coverage/day) | Notes |
|---|---|---|---|---|
| `trochus_snail` | Trochus Snail | 8 | 3 | Best all-around algae eater |
| `nerite_snail` | Nerite Snail | 6 | 2 | Eats film algae; won't reproduce in saltwater |
| `astrea_snail` | Astraea Snail | 6 | 2 | Great glass cleaner; can't flip itself |
| `nassarius_snail` | Nassarius Snail | 6 | 1 | Sand bed cleaner; eats detritus |
| `blue_leg_hermit` | Blue Leg Hermit Crab | 5 | 2 | Eats hair algae; may kill snails for shells |
| `scarlet_hermit` | Scarlet Hermit Crab | 8 | 2 | Less aggressive than blue leg |
| `emerald_crab` | Emerald Crab | 12 | 4 | Eats bubble algae specifically |
| `skunk_cleaner_shrimp` | Skunk Cleaner Shrimp | 25 | 0 | Doesn't eat algae; cleans parasites off fish |
| `peppermint_shrimp` | Peppermint Shrimp | 15 | 2 | Eats aiptasia (pest anemones) and some algae |
| `conch` | Fighting Conch | 15 | 2 | Sand sifter; eats algae and detritus |
| `tuxedo_urchin` | Tuxedo Urchin | 20 | 5 | Very effective algae eater; may knock over corals |
| `brittle_star` | Brittle Starfish | 15 | 1 | Eats detritus and leftover food |