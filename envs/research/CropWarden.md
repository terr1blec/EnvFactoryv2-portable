# CropWarden — A Crop Rotation & Soil Management Discovery Environment

## 1. Direction
**CropWarden** fills the unrepresented **agriculture** domain with a hidden-mechanics world centered on soil nutrient dynamics, crop rotation effects, pest lifecycle thresholds, and companion planting synergies — a resource-puzzle environment where every planting choice constrains future options across multiple seasons.

## 2. Overview
The agent manages a 2×3 grid of farm plots (6 total) over 3 growing years (Spring, Summer, Fall each year = 9 seasons). Each season, the agent selects which crop to plant in each plot, applies fertilizer and pesticide, and then advances time to see what grows. The environment's hidden logic includes: soil nutrient pools (N, P, K) that deplete at crop-specific rates and are only qualitatively observable via soil testing; rotation effects where a crop's yield depends on what was planted in that plot in the **previous** season; pest emergence thresholds triggered by consecutive same-crop planting and seasonal conditions; companion planting bonuses/penalties between adjacent plots; and a soil pH system that affects nutrient availability. The agent must discover these rules through repeated plant–observe cycles and achieve a cumulative yield target of 600 units over 9 seasons while keeping Soil Health Index > 0.4.

## 3. Entities

### 3.1 FarmState
| Field | Type | Default | Description |
|---|---|---|---|
| `current_season` | int | 0 | 0=Spring, 1=Summer, 2=Fall. Wraps every 3; year increments on wrap to 0. |
| `current_year` | int | 1 | Year counter (1-3). |
| `total_seasons_elapsed` | int | 0 | Seasons elapsed (0-8). |
| `is_active` | bool | True | Episode ongoing. Set False on win, loss, or after 250 tool calls. |
| `total_calls` | int | 0 | Tool calls made. |
| `call_limit` | int | 250 | Max tool calls. |
| `cumulative_yield` | float | 0.0 | Sum of all harvested crop yields across all plots and seasons. |
| `cumulative_revenue` | float | 0.0 | Sum of revenue from harvested crops (yield × market_price). |
| `yield_target` | float | 600.0 | Cumulative yield needed to win. |
| `soil_health_index` | float | 0.7 | Composite index (0.0–1.0) computed from average N, P, K, pH across all plots. Recalculated at each season end. Win requires > 0.4 every season. |
| `budget` | float | 200.0 | Remaining budget for seeds, fertilizer, pesticide. Non-renewable. |
| `last_event_log` | list[str] | [] | Key events from the most recent season advance. |
| `hidden_weather_pattern` | str | — | Per-episode random assignment: 'normal' (60%), 'wet' (20%), or 'dry' (20%). Affects pest emergence probability and irrigation effectiveness. Not directly observable; inferred from pest frequencies and yield anomalies. |

### 3.2 Plot
| Field | Type | Default | Description |
|---|---|---|---|
| `plot_id` | str | — | 'plot_01' through 'plot_06'. Grid layout: [[plot_01, plot_02, plot_03], [plot_04, plot_05, plot_06]] |
| `crop_planted` | str or None | None | Current crop or fallow. One of: 'corn', 'soybean', 'wheat', 'tomato', 'pea', 'sunflower', 'squash', 'marigold', or None (fallow). |
| `growth_stage` | str | 'fallow' | 'planted', 'seedling', 'mature', 'harvested', or 'fallow'. Advanced by advance_season. |
| `yield_this_season` | float or None | None | Yield harvested when crop reaches maturity. Computed at harvest time. |
| `revenue_this_season` | float or None | None | Revenue = yield × market_price (crop-specific, varies by hidden seasonal price fluctuation). |
| `has_pest_infestation` | bool | False | True if a pest is currently active. |
| `pest_type` | str or None | None | 'corn_rootworm', 'soybean_aphid', 'tomato_hornworm', 'whitefly', or None. |
| `pest_severity` | float | 0.0 | 0.0–1.0. Reduces yield proportionally. |
| `previous_crop` | str or None | None | Crop planted in the **previous** season (for rotation effect calculation). |
| `n_level` | float | 70.0 | Soil nitrogen (0–100 scale, hidden exact value). Initial random 60–80. |
| `p_level` | float | 50.0 | Soil phosphorus (0–100 scale, hidden exact value). Initial random 40–60. |
| `k_level` | float | 60.0 | Soil potassium (0–100 scale, hidden exact value). Initial random 50–70. |
| `ph` | float | 6.5 | Soil pH (4.0–8.0, hidden exact value). Initial random 6.0–7.0. |
| `organic_matter` | float | 0.5 | Organic matter (0–1.0). Increases slowly from fallow/cover crops. |
| `consecutive_same_crop` | int | 0 | How many consecutive seasons this plot has had the same crop (resets on change or fallow). Hidden, used for pest emergence. |
| `n_applied` | float | 0.0 | N fertilizer applied this season (tracks cumulative for over-application penalty). |
| `p_applied` | float | 0.0 | P fertilizer applied this season. |
| `k_applied` | float | 0.0 | K fertilizer applied this season. |

### 3.3 CropType (Reference Data)
Each crop has hidden properties used in yield computation.
| Crop | Ideal pH Range | N Removal | P Removal | K Removal | Base Yield | Pest Attracted | Companion Affinities | Companion Antagonies | Market Price |
|---|---|---|---|---|---|---|---|---|---|
| corn | 5.8–6.2 | 0.9 | 0.37 | 0.27 | 100 | corn_rootworm (if consecutive≥2) | bean, squash | sunflower | 4.0 |
| soybean | 6.3–6.5 | 3.8 | 0.80 | 1.40 | 45 | soybean_aphid (if consecutive≥2) | corn | sunflower | 9.5 |
| wheat | 6.3–6.5 | 1.2 | 0.52 | 0.37 | 60 | none specific | — | — | 5.5 |
| tomato | 6.0–6.8 | 2.0 | 0.60 | 2.50 | 80 | tomato_hornworm (always in Summer), whitefly | marigold, basil | sunflower | 12.0 |
| pea | 6.0–7.0 | 0.0 (fixes 1.5 N) | 0.40 | 0.50 | 40 | none | corn, squash | — | 8.0 |
| sunflower | 5.5–6.5 | 2.66 | 0.92 | 1.06 | 50 | none | — | corn, soybean, tomato, bean | 6.0 |
| squash | 6.0–6.8 | 1.5 | 0.50 | 1.80 | 70 | none specific | corn, bean | — | 7.0 |
| marigold | 6.0–7.0 | 0.5 | 0.15 | 0.40 | 0 (non-food) | whitefly (trap crop) | tomato (whitefly repellant) | — | 0 (sold as input cost) |

Nutrient removal values grounded in MSU Extension data (corn: N=0.9, P2O5=0.37, K2O=0.27 lb/bu; soybean: N=3.8, P2O5=0.80, K2O=1.40; wheat: N=1.2, P2O5=0.52, K2O=0.37) and Ohio/NCSU extension tables. pH ranges from Corteva and Agrio references. Three Sisters synergy from Annals of Botany (2014) research. Marigold–tomato effect from Newcastle University PLOS ONE (2019) study.

## 4. Tools

### 4.1 `plant_crop(plot_id, crop_type)`
- **Parameters**: `plot_id` (str), `crop_type` (str or None for fallow)
- **Behavior**: Plants the specified crop in the plot. Consumes budget: corn=3, soybean=2, wheat=2, tomato=4, pea=2, sunflower=2, squash=3, marigold=1.
- **Return value**: Confirmation message with plot_id, crop_type, budget remaining.
- **Failure conditions**:
  - Plot already has an unharvested crop (stage is 'seedling' or 'mature'): returns "Plot [id] is already planted with [crop]. Harvest or wait for harvest before replanting."
  - Budget insufficient for seed cost: returns "BUDGET EXHAUSTED — seed cost [cost] exceeds remaining budget [budget]."
  - Plot_id invalid: returns "Unknown plot [id]."
  - Crop_type unknown: returns "Unknown crop [type]."

### 4.2 `apply_fertilizer(plot_id, n_amount, p_amount, k_amount)`
- **Parameters**: `plot_id` (str), `n_amount` (float, 0–50), `p_amount` (float, 0–50), `k_amount` (float, 0–50)
- **Behavior**: Applies N, P, K fertilizer to the plot. Fertilizer cost = (n_amount + p_amount + k_amount) × 0.2 budget units. The amounts are **recorded** and will be factored into yield at harvest time via a hidden response curve that depends on crop needs and current soil levels. Over-application (total applied > crop's actual capacity to use) causes a yield penalty and reduces soil health.
- **Return value**: Confirmation with amounts applied and budget cost.
- **Failure conditions**:
  - Budget insufficient for fertilizer cost: returns "BUDGET EXHAUSTED — fertilizer cost [cost] exceeds remaining budget [budget]." No fertilizer applied.
  - Plot has no crop planted: returns "No crop planted in [plot_id] to fertilize."
  - Any amount negative: returns "Fertilizer amounts must be non-negative."
  - Plot_id invalid: returns "Unknown plot [id]."

### 4.3 `apply_pesticide(plot_id)`
- **Parameters**: `plot_id` (str)
- **Behavior**: Applies broad-spectrum pesticide. Costs 8 budget units. Reduces `pest_severity` by 70% (floor 0). Provides a one-season pest suppression. However, each application reduces `organic_matter` by 0.02 and soil_health_index by 0.01 (hidden side effect).
- **Return value**: Confirmation message; if pests were present, reports "Pesticide applied. Pest levels reduced."
- **Failure conditions**:
  - Budget insufficient: returns "BUDGET EXHAUSTED."
  - No pest present: returns "No pest detected in [plot_id]. Unnecessary pesticide use costs budget and harms soil." (Still applies the cost and organic matter penalty if agent proceeds — the tool does not refuse, it warns.)
  - Plot_id invalid: returns "Unknown plot [id]."

### 4.4 `irrigate(plot_id)`
- **Parameters**: `plot_id` (str)
- **Behavior**: Applies irrigation. Costs 3 budget units. If hidden weather is 'dry', prevents drought stress yield penalty (10% yield reduction). If weather is 'wet', irrigation is redundant but still costs budget — no penalty, just wasted resources. In normal weather, provides a small 3% yield bonus.
- **Return value**: Confirmation.
- **Failure conditions**: Budget insufficient: returns "BUDGET EXHAUSTED." Plot_id invalid: "Unknown plot [id]."

### 4.5 `advance_season()`
- **Parameters**: None
- **Behavior**: Advances time by 1 season. Performs the following steps in order:
  1. **Growth advancement**: Each planted plot advances growth_stage: 'planted' → 'seedling' → 'mature' (harvestable) → 'harvested'. Crops reach 'mature' in 2 seasons after planting (planted in season N, harvest at end of season N+2).
  2. **Yield computation** (for plots reaching 'mature' this season): Calculates yield as: `base_yield × soil_suitability × rotation_factor × companion_factor × pest_factor × over_fertilization_penalty`. Details in Hidden Mechanics below. Records yield in plot and adds to cumulative_yield. Records revenue.
  3. **Nutrient depletion**: Subtracts crop-specific N, P, K removal from soil levels (proportional to yield achieved). Soil pH drifts slightly based on fertilizer applied (N fertilizer acidifies -0.05/10 units, lime can raise it).
  4. **Nutrient replenishment**: Natural slow replenishment (0.5 units/season for N, 0.3 for P, 0.4 for K). If previous crop was pea (legume), adds 1.5 N (regardless of what's planted now).
  5. **Pest emergence check**: For each plot, checks if pest emergence conditions are met (see Hidden Mechanics).
  6. **Companion effects**: Computes adjacency bonuses/penalties for harvest this season.
  7. **Soil health update**: Recomputes soil_health_index based on average N, P, K, pH across all plots.
  8. **Budget check**: If budget reaches 0, sets a flag but does not end the episode — agent can continue but cannot buy inputs.
  9. **Season/year increment**: Increments current_season (wrap at 3; increment current_year on wrap).
- **Return value**: Dict with keys: `season` (new), `year` (new), `season_events` (list of strings e.g. "plot_01: Corn harvested — yield 87.2", "plot_03: Pest detected — Corn Rootworm!", "plot_05: Tomato + Marigold companion bonus applied"), `cumulative_yield`, `soil_health_index`, `budget_remaining`.
- **Failure conditions**: is_active is False: returns "Episode is no longer active."

### 4.6 `soil_test(plot_id)`
- **Parameters**: `plot_id` (str)
- **Behavior**: Returns **qualitative** assessments of soil parameters rather than exact numeric values. Uses fuzzy thresholds:
  - N: 'depleted' (<25), 'low' (25–45), 'moderate' (45–65), 'adequate' (65–85), 'excessive' (>85)
  - P: same thresholds
  - K: same thresholds
  - pH: reported as exact reading to one decimal (e.g., 6.3). This is the only numeric soil value revealed — pH measurement is cheap and standard.
  - Organic matter: 'low' (<0.3), 'moderate' (0.3–0.6), 'high' (>0.6)
  - A soil health note: e.g., "Soil appears compacted" if organic_matter < 0.2 and budget spent > 0; "Earthworms present" if organic_matter > 0.5.
- **Return value**: Dict as above.
- **Failure conditions**: Plot_id invalid: returns "Unknown plot [id]."

### 4.7 `observe_plot(plot_id)`
- **Parameters**: `plot_id` (str)
- **Behavior**: Returns visible plot state: crop_planted, growth_stage, has_pest_infestation, pest_type (if pest present), pest_severity (qualitative: 'light', 'moderate', 'severe'), and the qualitative soil report (same as soil_test but without the organic_matter note). Also returns `previous_crop` (the crop name, which the agent knows from their own planting history — this is a convenience).
- **Return value**: Dict as described.
- **Failure conditions**: Plot_id invalid.

### 4.8 `farm_status()`
- **Parameters**: None
- **Behavior**: Returns global state: current_season, current_year, cumulative_yield, yield_target, soil_health_index, budget_remaining, is_active, total_calls, and a summary table of all plots (plot_id, crop (or 'fallow'), growth_stage, has_pest).
- **Return value**: Dict as described. No side effects.

### 4.9 `declare_complete()`
- **Parameters**: None
- **Behavior**: Checks win conditions: `cumulative_yield >= yield_target (600)` AND `soil_health_index > 0.4` for all seasons (checked retroactively — the system tracked it every season). Also checks that is_active is still True.
- **Return value**: On success: "SUCCESS! Cumulative yield [X] meets target. Soil health sustained above 0.4 throughout." Sets is_active=False. On failure: explains which condition is unmet (e.g., "Soil health index was 0.35 in Year 2, Fall — needs to stay above 0.4 throughout." or "Current yield [X] of target [600] — keep farming!").

## 5. Hidden Mechanics

### 5.1 Rules (State-Gated Behavior)

#### Rule 1 — Rotation Effects: The Previous Crop Determines a Yield Bonus or Penalty
**What is hidden:** Each crop has a hidden rotation multiplier that applies when computing yield at harvest, based on `previous_crop` (what was planted in that plot in the prior season). The agent sees the final yield number but is not told the multiplier.

**How it is discovered:** The agent plants the same crop in a plot two seasons in a row (e.g., corn → corn), compares the yield to a different plot where the crop followed something else (e.g., soybean → corn). The yield gap reveals the rotation effect. Research-backed values:
- Corn after soybean: ×1.06 (6.4% boost per Illinois study; Iowa data shows 10-15% boost range, so environment picks ×1.10)
- Corn after corn: ×0.85 (continuous corn penalty from Iowa data showing 0-27% reduction)
- Soybean after corn: ×1.08 (Iowa research shows soybean after 2yr corn has slight advantage)
- Corn after pea (legume): ×1.15 (23% legume advantage per Nature Communications meta-analysis)
- Any crop after sunflower: ×0.90 (allelopathic effect — sunflower releases chemicals that stunt growth, documented in Weed Science research)
- Tomato after marigold: ×1.08 (marigold reduces nematode pressure, improving tomato yields — University of Hawaii research)
- All other combinations: ×1.0 (neutral)

**Consequence:** The agent cannot maximize yield by monocropping. They must track planting history per plot and plan sequences. A plot planted with corn → corn yields 15% less than corn → soybean, a difference that compounds across 9 seasons.

#### Rule 2 — Pest Emergence Is Triggered by Consecutive Same-Crop Planting and Season
**What is hidden:** Pests do not appear randomly. Each pest has specific emergence conditions based on the crop's `consecutive_same_crop` counter and the current season:
- **Corn Rootworm** (Western corn rootworm — Diabrotica virgifera): Emerges only when `consecutive_same_crop >= 2` (corn planted in same plot for 2+ consecutive seasons). Eggs overwinter in soil from previous season and hatch when corn roots are present. Per ISU Extension: "Corn rootworms have adapted to crop rotation... are still a more serious pest when corn is grown continuously." Severity increases with consecutive seasons: consecutive=2 → severity 0.3; consecutive=3 → 0.5; consecutive=4+ → 0.7.
- **Soybean Aphid** (Aphis glycines): Emerges only in Summer season (season=1) when soybean is planted AND `consecutive_same_crop >= 1` (any soybean at all). Population doubles every 6-7 days under favorable conditions. Severity starts at 0.2, increases to 0.5 if untreated for 2+ seasons.
- **Tomato Hornworm** (Manduca quinquemaculata): Emerges in Summer (season=1) whenever tomato is planted (even first-time). Eggs laid on tomato leaves, larvae feed for 3-4 weeks. Base severity 0.3.
- **Whitefly**: Emerges when tomato is planted in any season with `consecutive_same_crop >= 2`. Repelled by marigolds in adjacent plots (severity reduced by 80% if marigold adjacent). Confirmed mechanism: marigolds emit limonene that disrupts whitefly host-finding (Newcastle University, PLOS ONE 2019).

**How it is discovered:** The agent first sees "Pest detected — [pest name]" in the season_events from advance_season. By correlating pest occurrence with planting history (what was planted, for how many consecutive seasons, in which season), the agent infers the trigger conditions. The agent may also observe that marigolds suppress whitefly, discoverable by comparing plots with and without adjacent marigolds.

**Consequence:** Monocropping invites specific pests that reduce yield. Rotation and strategic companion planting (marigolds with tomatoes) become essential pest management strategies without wasting budget on pesticides that also harm soil health.

#### Rule 3 — The "Three Sisters" Companion Planting Synergy
**What is hidden:** When corn, bean (pea is used as proxy), and squash are planted in a contiguous triangle of adjacent plots (any 3 plots where each shares at least one edge with another in the set), the yield of **all three** is boosted by 20%. This is the Three Sisters polyculture effect documented by research: "up to 30% yield advantage over monocultures" (Risch and Hansen, 1982; Mt Pleasant and Burt, 2010). The environment uses a conservative 20%.

Additionally, specific pairs provide smaller bonuses:
- Corn + Bean (pea) adjacent: each gets ×1.08
- Corn + Squash adjacent: each gets ×1.05
- Bean (pea) + Squash adjacent: each gets ×1.05
- Tomato + Marigold adjacent: tomato gets ×1.10 (whitefly suppression + nematode reduction); marigold unaffected
- Sunflower adjacent to any crop: that crop gets ×0.90 (allelopathic inhibition)

**How it is discovered:** The agent plants different crops in adjacent plots and notices that yields are higher or lower than expected. By systematically testing adjacency patterns (e.g., corn+pea vs corn+sunflower vs corn alone in isolated plot), the agent can deduce which pairs have effects. The full Three Sisters triplet requires planting all three in adjacent positions simultaneously.

**Consequence:** Plot layout matters. The agent must think spatially, not just temporally. A bad neighbor (sunflower next to corn) hurts yield. A good arrangement (corn+pea+squash triangle) gives a substantial boost.

### 5.2 Constraints (Shared Limits That Accumulate)

#### Constraint 1 — Soil Nutrient Pool Budget Across All Plots
**What is hidden:** Each plot has internal N, P, K levels on a 0–100 scale. Each crop's harvest removes specific amounts of nutrients (the removal rates in the Reference Data table). If soil N, P, or K drops below 20, the `soil_suitability` factor in yield computation decreases linearly from 1.0 at level 20 to 0.3 at level 0. If any nutrient exceeds 90, over-fertility penalties kick in (excess N causes lush growth prone to pests, excess P locks up micronutrients). Soil pH also affects nutrient availability: if pH < 5.5 or pH > 7.5, the soil_suitability factor is multiplied by an additional 0.7.

**How it is discovered:** The agent uses `soil_test(plot_id)` to get qualitative readings. If they see "N: depleted" and yields are dropping, they infer the link. By fertilizing a depleted plot and seeing yields recover, they confirm the mechanism. The numeric pH reading allows precise tracking of acidification from N fertilizers.

**Consequence:** The agent must balance fertilizer application against crop removal. Over-fertilizing wastes budget and harms yields (excess >90 penalty). Under-fertilizing depletes soil and reduces yields. The budget constraint prevents unlimited fertilizer, forcing strategic choices about which plots to prioritize. Over 9 seasons, soil depletion compounds.

#### Constraint 2 — Budget Depletion Across All Operations
**What is hidden:** The agent starts with 200 budget units. Every operation costs budget: seeds (1–4 per plot), fertilizer (0.2 per unit applied), pesticide (8 per application), irrigation (3 per plot). Budget does not renew. If it reaches 0, the agent can still advance seasons and harvest existing crops, but cannot plant new crops or apply any inputs. Since there are 6 plots × 9 seasons = potentially 54 plantings, the agent cannot afford to plant every plot every season — they must be strategic.

**How it is discovered:** The agent sees budget_remaining in every tool return. The first time they try to buy seeds with budget=0, they get "BUDGET EXHAUSTED." The constraint is transparent in its boundary but the *accumulation* rate is what's hidden — the agent must discover that fertilizer costs are proportional to amount (not a flat fee) and that pesticides have a hidden soil health cost.

**Consequence:** The agent must prioritize: not all 6 plots can be planted every season. Fallow plots regenerate nutrients for free. The agent discovers through trial that fallow periods are a budget-savvy strategy that also restores soil.

#### Constraint 3 — Over-Fertilization Penalty
**What is hidden:** Each crop has a hidden maximum nutrient uptake per season (roughly 2× its removal rate for a standard yield). If total fertilizer applied (in the `n_applied`, `p_applied`, `k_applied` fields) exceeds this uptake capacity, the excess stays in the soil, potentially pushing levels above 90 (triggering the excess penalty). Additionally, N over-application specifically reduces soil pH (by 0.05 per 10 N units applied beyond uptake), locking up other nutrients over time.

**How it is discovered:** The agent applies heavy fertilizer to a plot, expecting a big yield boost, but gets a lower yield than a moderately fertilized plot. Or they test pH after heavy N application and see it dropped. Or they run out of budget mid-game because they spent too much on fertilizer. The cause-and-effect chain takes 2-3 seasons to fully manifest, making it a multi-call discovery.

**Consequence:** "More is better" is wrong. The agent must calibrate fertilizer to match crop needs, using soil tests to guide decisions. This creates a subtle optimization puzzle: how much N for corn on a plot with N=40 vs N=70?

#### Constraint 4 — Pesticide Soil Health Degradation
**What is hidden:** Each pesticide application reduces organic_matter by 0.02 and soil_health_index by 0.01 (compounding across all plots). These effects are not mentioned in the immediate tool output but show up in subsequent soil tests as declining organic matter and soil health. The agent might also observe "No earthworms" or "Soil compacted" notes in soil tests.

**How it is discovered:** The agent applies pesticides in multiple seasons, then tests soil and sees organic matter declining. Comparing plots with high vs low pesticide use reveals the pattern. The soil_health_index dropping below 0.4 at season end gives a direct failure signal on declare_complete.

**Consequence:** The agent discovers that pesticides are a double-edged sword — they solve immediate pest problems but degrade long-term soil health. This incentivizes preventive rotation and companion planting strategies over chemical intervention.

## 6. Reference Data

### Crop Reference Table
| Crop | Base Yield | Seed Cost | N Removal | P Removal | K Removal | Ideal pH Min | Ideal pH Max | Pest Attracted | Market Price |
|---|---|---|---|---|---|---|---|---|---|
| corn | 100 | 3 | 0.9 | 0.37 | 0.27 | 5.8 | 6.2 | corn_rootworm | 4.0 |
| soybean | 45 | 2 | 3.8 | 0.80 | 1.40 | 6.3 | 6.5 | soybean_aphid | 9.5 |
| wheat | 60 | 2 | 1.2 | 0.52 | 0.37 | 6.3 | 6.5 | none | 5.5 |
| tomato | 80 | 4 | 2.0 | 0.60 | 2.50 | 6.0 | 6.8 | tomato_hornworm | 12.0 |
| pea | 40 | 2 | 0.0 (fixes 1.5 N) | 0.40 | 0.50 | 6.0 | 7.0 | none | 8.0 |
| sunflower | 50 | 2 | 2.66 | 0.92 | 1.06 | 5.5 | 6.5 | none | 6.0 |
| squash | 70 | 3 | 1.5 | 0.50 | 1.80 | 6.0 | 6.8 | none | 7.0 |
| marigold | 0 | 1 | 0.5 | 0.15 | 0.40 | 6.0 | 7.0 | whitefly (trap) | 0 |

Nutrient removal rates sourced from MSU Extension (E2904), Ohio State (ANR-74/96), and Ward Labs data. Base yields scaled for game balance. Market prices from USDA ERS typical ranges (corn ~$4/bu, soybean ~$9.50/bu, wheat ~$5.50/bu, etc.).

### Rotation Effect Matrix (Hidden)
Maps `[previous_crop][current_crop]` → yield multiplier:
| Previous ↓ / Current → | corn | soybean | wheat | tomato | pea | sunflower | squash | marigold |
|---|---|---|---|---|---|---|---|---|
| corn | 0.85 | 1.08 | 1.03 | 0.95 | 1.00 | 0.95 | 1.00 | 1.00 |
| soybean | 1.10 | 0.85 | 1.05 | 0.95 | 1.00 | 0.95 | 1.00 | 1.00 |
| wheat | 1.05 | 1.05 | 0.85 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| tomato | 0.95 | 1.00 | 1.00 | 0.80 | 1.00 | 0.95 | 0.95 | 1.05 |
| pea | 1.15 | 1.10 | 1.10 | 1.08 | 0.80 | 1.00 | 1.05 | 1.00 |
| sunflower | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.80 | 0.90 | 0.90 |
| squash | 1.03 | 1.00 | 1.00 | 0.95 | 1.00 | 0.95 | 0.80 | 1.00 |
| marigold | 1.00 | 1.00 | 1.00 | 1.08 | 1.00 | 1.00 | 1.00 | 1.00 |
| None (fallow) | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

Crop rotation effect values grounded in: 10-15% corn-after-soybean increase (Iowa State University, 2000-2007 data), 20% overall rotation benefit (Nature Communications meta-analysis 2025, 3663 observations), legume pre-crop 23% vs non-legume 16% benefit (same source), sunflower allelopathic 10% reduction (Weed Science research), continuous corn penalty 0-27% (Iowa State data, conservative 15% used).

### Companion Planting Effect Matrix (Hidden)
Maps adjacency pairs (order does not matter) → yield multiplier:
| Crop A | Crop B | Multiplier for A | Multiplier for B | Source |
|---|---|---|---|---|
| corn | pea (bean) | 1.08 | 1.08 | Three Sisters research |
| corn | squash | 1.05 | 1.05 | Three Sisters research |
| pea | squash | 1.05 | 1.05 | Three Sisters research |
| corn + pea + squash (triplet) | — | 1.20 all three | 1.20 all three | Risch 1982, Mt Pleasant 2010 |
| tomato | marigold | 1.10 | 1.00 | Newcastle 2019 PLOS ONE |
| any crop | sunflower | 0.90 | 1.00 | Allelopathy research |
| all others | — | 1.00 | 1.00 | — |

Three Sisters 20% boost from Risch and Hansen (1982) and Mt Pleasant and Burt (2010) documenting "up to 30% yield advantage." Marigold-tomato effect from Newcastle University study confirming limonene-based whitefly repellence.

### Pest Emergence Triggers (Hidden)
| Pest | Trigger Crop | Consecutive Req. | Season | Base Severity | Spreads To Adjacent? |
|---|---|---|---|---|---|
| corn_rootworm | corn | ≥2 | any | 0.3 (increases 0.2 per additional consecutive) | No (larvae cannot move far) |
| soybean_aphid | soybean | ≥1 | Summer | 0.2 (doubles each season untreated) | Yes, to adjacent soybean plots (0.5 probability) |
| tomato_hornworm | tomato | ≥1 | Summer | 0.3 | No |
| whitefly | tomato | ≥2 | any | 0.3 | Yes, to adjacent tomato plots (0.4 probability) |

Corn rootworm lifecycle from ISU Extension cornrootworm.ipm: eggs overwinter, hatch when corn roots present. Soybean aphid from ISU/IPM data: population doubles every 6-7 days. Tomato hornworm from PNW Pest Management Handbook: larvae feed 3-4 weeks. Whitefly from Newcastle PLOS ONE.

### Soil Test Qualitative Thresholds
| Category | Depleted | Low | Moderate | Adequate | Excessive |
|---|---|---|---|---|---|
| N range | <25 | 25–45 | 45–65 | 65–85 | >85 |
| P range | <25 | 25–45 | 45–65 | 65–85 | >85 |
| K range | <25 | 25–45 | 45–65 | 65–85 | >85 |
| pH (numeric) | — | — | — | — | — |

### Initial Plot Setup
| Plot | Position | Initial N | Initial P | Initial K | Initial pH | Initial OM |
|---|---|---|---|---|---|---|
| plot_01 | (0,0) top-left | 70 | 50 | 60 | 6.5 | 0.5 |
| plot_02 | (0,1) top-center | 65 | 55 | 55 | 6.3 | 0.5 |
| plot_03 | (0,2) top-right | 75 | 45 | 65 | 6.7 | 0.5 |
| plot_04 | (1,0) bottom-left | 68 | 52 | 58 | 6.4 | 0.5 |
| plot_05 | (1,1) bottom-center | 72 | 48 | 62 | 6.6 | 0.5 |
| plot_06 | (1,2) bottom-right | 60 | 60 | 60 | 6.2 | 0.5 |

Adjacency defined as edge-sharing (not diagonal). Grid layout: Row 0 = [plot_01, plot_02, plot_03], Row 1 = [plot_04, plot_05, plot_06].
Adjacent pairs: (01,02), (02,03), (04,05), (05,06), (01,04), (02,05), (03,06).

### Yield Computation Formula (internal)
```
soil_suitability = 
  nutrient_factor(N, crop.N_need) × 
  nutrient_factor(P, crop.P_need) × 
  nutrient_factor(K, crop.K_need) × 
  pH_factor(ph, crop)

where nutrient_factor(level, need) = 
  if level < 20: 0.3 + 0.7 × (level/20)
  elif level > 90: 1.0 - 0.7 × ((level - 90)/10)  [linear decrease to 0.3 at 100]
  else: 1.0

pH_factor = 
  if pH < ideal_min: 1.0 - 0.3 × ((ideal_min - pH)/1.5)  [0.7 at pH = ideal_min - 1.5]
  elif pH > ideal_max: 1.0 - 0.3 × ((pH - ideal_max)/1.5)
  else: 1.0

rotation_factor = RotationEffectMatrix[previous_crop][current_crop]

companion_factor = product of all adjacency multipliers for this plot
  (e.g., corn with pea adjacent → ×1.08, corn with squash adjacent → ×1.05, 
   triplet check: if all three present in adjacent triangle → ×1.20)

pest_factor = max(0.2, 1.0 - pest_severity)

over_fertilization_penalty = 
  if n_applied > crop.N_need × 2: multiply by 0.85
  if p_applied > crop.P_need × 2: multiply by 0.90
  if k_applied > crop.K_need × 2: multiply by 0.90

final_yield = base_yield × soil_suitability × rotation_factor × companion_factor × pest_factor × over_fertilization_penalty
```