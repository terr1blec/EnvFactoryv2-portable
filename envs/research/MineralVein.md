# TheMineralVein — Mining & Mineral Processing Environment

## 1. Direction
A mining and mineral processing simulation for the **resource** domain (unrepresented so far), where the assistant must discover a hidden ore body through exploration drilling, then manage a multi-stage extractive operation with hidden processing chemistry, cumulative equipment wear, and delayed environmental constraints — rewarding systematic experimentation across the full mine-to-concentrate pipeline.

## 2. Overview
The assistant manages **Cascade Copper**, a small open-pit copper mine and concentrator. In **Phase 1 (Exploration)**, the assistant drills boreholes across a 10×10 grid to discover three hidden mineralized zones of differing grade, depth, hardness, and copper mineralogy. In **Phase 2 (Mining & Processing)**, the assistant sets a cut-off grade, mines ore from the pit, crushes and grinds it in the processing plant, then runs flotation to produce copper concentrate for sale. Each zone's ore responds differently to processing — requiring the assistant to discover optimal grind size and reagent dosage through trial. Equipment (crusher liners, mill liners) wears with tonnage processed and must be replaced periodically, triggering costly downtime. Tailings accumulate and their chemistry (influenced by the ore type processed) generates environmental impact that must be monitored and mitigated. Concentrate is sold at a copper price that fluctuates each period. The assistant must balance short-term production against long-term equipment health and environmental compliance, all while operating under a finite exploration and operating budget.

## 3. Entities

### 3.1 Mine (overall state)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `name` | string | fixed | "Cascade Copper" | Mine identifier |
| `phase` | string | "exploration" or "operations" | "exploration" | Current phase; blocks which tools are available |
| `period` | integer | 1–24 | 1 | Current operating period (each = 1 month) |
| `exploration_budget` | float | 0.0–500.0 | 500.0 | Budget (kUSD) for drilling, testing; depleted by drill operations |
| `operating_budget` | float | 0.0–1000.0 | 1000.0 | Budget (kUSD) for mining & processing per period; resets each period |
| `total_revenue` | float | ≥0 | 0.0 | Cumulative revenue from concentrate sales |
| `total_cost` | float | ≥0 | 0.0 | Cumulative operating costs (mining, processing, maintenance, enviro) |
| `environmental_score` | float | 0–100 | 100.0 | Composite environmental health; decreases from tailings impact; <30 triggers enforcement |
| `regulatory_status` | string | "compliant", "warning", "fined", "shutdown" | "compliant" | Escalates if environmental_score stays low |
| `cutoff_grade` | float | 0.05–0.50 | 0.15 | %Cu; material above is ore, below is waste. Set by the assistant |
| `cumulative_tonnes_mined` | float | ≥0 | 0.0 | Total material moved from pit |
| `cumulative_tonnes_milled` | float | ≥0 | 0.0 | Total ore processed through plant |

### 3.2 OreBody (hidden)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `zones` | list[Zone] | length 3 | — | Three mineralized sub-volumes with distinct properties |
| `shape` | string | hidden | — | Geometrical description of ore body (e.g., "elliptical pipe plunging 45° east") — never revealed directly |

Each **Zone**:
| Field | Type | Constraints | Description |
|---|---|---|---|
| `zone_id` | string | "Z-A", "Z-B", "Z-C" | Zone identifier |
| `center_x` | int | 0–9 | Grid column of zone center (hidden) |
| `center_y` | int | 0–9 | Grid row of zone center (hidden) |
| `radius` | int | 1–3 | Radial extent in grid cells (hidden) |
| `depth_top` | int | 1–5 | Starting bench (5 = surface, 1 = deepest) (hidden) |
| `depth_bottom` | int | 1–5 | Ending bench (hidden) |
| `avg_grade` | float | 0.10–1.50 | Average %Cu (hidden) |
| `grade_variability` | float | 0.05–0.30 | Standard deviation of grade within zone (hidden) |
| `hardness` | string | "soft", "medium", "hard" | Affects grinding energy and wear rates (hidden) |
| `mineral_type` | string | "oxide", "sulfide_clean", "sulfide_pyritic" | Copper mineral: oxide (malachite/azurite), sulfide_clean (chalcopyrite+bomite), sulfide_pyritic (chalcopyrite+pyrite) (hidden) |
| `ore_tonnage` | float | >0 | Total tonnes of ore in this zone (hidden; computed from volume × density) |

### 3.3 DrillHole
| Field | Type | Constraints | Description |
|---|---|---|---|
| `hole_id` | string | auto "DH-001" etc | Unique identifier |
| `x` | int | 0–9 | Grid column |
| `y` | int | 0–9 | Grid row |
| `depth` | int | 1–5 | Maximum bench reached |
| `total_cost` | float | >0 | Cost incurred |
| `intercepts` | list[Intercept] | — | List of geological intercepts found |

Each **Intercept**:
| Field | Type | Constraints | Description |
|---|---|---|---|
| `from_bench` | int | 1–5 | Top of intersection |
| `to_bench` | int | 1–5 | Bottom of intersection |
| `grade` | float | 0.0–5.0 | Assayed %Cu (with ±5% hidden random error) |
| `zone_hint` | string or null | — | If grade>0.2: qualitative mineral description (e.g., "green copper staining", "brassy yellow sulfides", "blue-black copper sulfides"), providing hints about mineral_type |

### 3.4 Pit (mining phase state)
| Field | Type | Constraints | Description |
|---|---|---|---|
| `benches_mined` | int | 0–5 | How many benches have been accessed (5 = surface, 1 = deepest) |
| `available_ore` | dict | — | Maps bench_number → {tonnes: float, avg_grade: float, zone_mix: dict of zone_id→fraction} |
| `waste_tonnes_remaining` | dict | — | Maps bench_number → float (overburden to strip before ore) |
| `strip_ratio` | float | calculated | waste_tonnes / ore_tonnes for current bench |

### 3.5 ProcessingPlant
| Field | Type | Constraints | Description |
|---|---|---|---|
| `crusher` | Crusher | — | Primary jaw/gyratory crusher |
| `ball_mill` | BallMill | — | Grinding mill |
| `flotation_cells` | list[FlotationCell] | 4 cells in series | Rougher flotation circuit |
| `thickener` | Thickener | — | Concentrate dewatering |
| `is_operational` | bool | — | False during maintenance shutdown; blocks all processing tools |
| `grind_size_setting` | int | 50–200 | Target P80 grind size in microns; set by assistant; affects liberation & recovery |
| `collector_dosage` | float | 10–100 | Grams per tonne of collector; set by assistant |
| `frother_dosage` | float | 5–30 | Grams per tonne of frother; set by assistant |
| `ph_modifier` | float | 0–50 | kg/t of lime (pH modifier); set by assistant |
| `throughput` | float | — | Current tonnes per period; limited by bottleneck (crusher or mill) |
| `cumulative_operating_hours` | int | ≥0 | Total hours of operation; used to schedule maintenance |

**Crusher**:
| Field | Type | Constraints | Description |
|---|---|---|---|
| `max_throughput` | float | fixed 150000 | Tonnes per period at full health |
| `wear_level` | float | 0.0–1.0 | 0 = new liners, 1.0 = completely worn; increases with cumulative tonnage × hardness factor |
| `wear_rate_multiplier` | float | hidden | 1.0 for soft ore, 1.5 for medium, 2.5 for hard |
| `is_in_maintenance` | bool | — | True during liner replacement |
| `maintenance_timer` | int | — | Periods remaining for maintenance to complete |

**BallMill** (same structure as Crusher with different base throughput of 120,000 t/period)

**FlotationCell**:
| Field | Type | Constraints | Description |
|---|---|---|---|
| `cell_number` | int | 1–4 | Position in circuit |
| `recovery_rate` | float | 0–1 | Fraction of remaining copper recovered in this cell; computed from hidden mechanics |

**Thickener**:
| Field | Type | Constraints | Description |
|---|---|---|---|
| `concentrate_grade` | float | 0–0.45 | %Cu in final concentrate; depends on flotation performance |
| `concentrate_tonnes` | float | ≥0 | Tonnes produced this period |
| `moisture_content` | float | 0.08–0.12 | Fraction water; affects shipping weight |

### 3.6 TailingsPond
| Field | Type | Constraints | Description |
|---|---|---|---|
| `total_tailings_tonnes` | float | ≥0 | Cumulative tailings deposited |
| `sulfide_content` | float | 0–1 | Fraction of tailings that are sulfide minerals |
| `acid_generation_rate` | float | ≥0 | Rate of acid generation; computed from sulfide_content × oxidation_rate |
| `water_quality_pH` | float | 2.0–8.0 | pH of pond water; decreases with acid generation |
| `heavy_metal_concentration` | float | 0–500 | ppb of dissolved metals in pond water |
| `seepage_rate` | float | 0–0.05 | Fraction of pond volume seeping to groundwater per period |
| `lining_integrity` | float | 0–1 | 1 = intact, decreases over time; affects seepage_rate |

### 3.7 ConcentrateInventory
| Field | Type | Constraints | Description |
|---|---|---|---|
| `stockpiled_tonnes` | float | ≥0 | Concentrate awaiting sale |
| `stockpiled_grade` | float | 0–0.45 | Average grade of stockpiled concentrate |
| `contained_copper` | float | ≥0 | stockpiled_tonnes × stockpiled_grade |

### 3.8 Market
| Field | Type | Constraints | Description |
|---|---|---|---|
| `copper_price` | float | 2.00–5.00 | USD per pound of copper; fluctuates each period |
| `tc_charge` | float | 30–120 | Treatment Charge in USD per dry metric tonne of concentrate |
| `rc_charge` | float | 3.0–12.0 | Refining Charge in cents per pound of copper |
| `price_trend` | string | hidden | Current trend regime; affects future price movements |

### 3.9 Equipment (other)
| Field | Type | Constraints | Description |
|---|---|---|---|
| `mining_fleet` | dict | — | Trucks & shovels; abstracted as a single fleet with utilization_rate (0–1) and cost_per_tonne ($2–5) |

### 3.10 EnvironmentalMonitor
| Field | Type | Constraints | Description |
|---|---|---|---|
| `groundwater_pH` | float | 2.0–8.0 | Groundwater pH near site |
| `groundwater_metals` | float | 0–200 | ppb heavy metals in groundwater |
| `regulatory_violations` | int | ≥0 | Count of violations recorded |
| `fines_accrued` | float | ≥0 | Cumulative fines paid |

## 4. Tools

### Phase 1 — Exploration Tools

#### `get_exploration_status`
Returns exploration_budget remaining, list of all drilled holes (hole_id, x, y, depth, intercepts summary), and a qualitative map showing which grid cells have been drilled and at what depth. No cost.

#### `drill_borehole`
Drills a borehole at grid coordinates (x, y). If budget < 50 + 20 * depth, refuses with 'Insufficient exploration budget. Remaining: $X. Cost: $Y.'.
- Parameters: x (int 0–9), y (int 0–9), target_depth (int 1–5, default 3).
- Cost: 50 + 20 * target_depth kUSD.
- Returns: hole_id, intercepts (list of {from_bench, to_bench, grade, zone_hint}), total_cost.
- If (x,y) already drilled, returns 'A borehole already exists at these coordinates.' State unchanged.
- If target_depth > available budget, drills to max possible depth and reports partial intercepts.

#### `analyze_core_sample`
Performs mineralogical analysis on core from a completed drill hole at a specific intercept. Cost: 10 kUSD.
- Parameters: hole_id (string), bench (int).
- Returns: detailed mineralogy description (e.g., 'Chalcopyrite with minor bornite, trace pyrite — typical sulfide assemblage'), grain size estimate, liberation estimate.
- If hole_id not found or bench not intercepted: 'No core available for that interval.'

#### `compile_resource_model`
Aggregates all drill data into a 3D block model of the deposit. Returns: estimated tonnes by bench, estimated average grade by bench, estimated mineral type distribution by bench, confidence levels (high/medium/low per zone). Always succeeds if ≥1 drill hole exists. Cost: 20 kUSD. Without sufficient drilling coverage (>15 holes spread across the grid), confidence will be low and estimates may be inaccurate.

#### `advance_to_operations`
Transitions from exploration phase to operations phase. Refuses if less than 3 drill holes have been completed (returns 'Insufficient drilling to proceed to operations. More exploration data needed.'). Resets exploration_budget into a reserve fund. Sets phase = "operations", period = 1. Returns confirmation with best available resource model.

### Phase 2 — Operations Tools

#### `get_operations_status` (cost: 0)
Returns current period, operating_budget remaining, pit status (benches mined, waste remaining on current bench), processing plant status (crusher/mill wear levels, throughput, operational state), tailings pond state (total tailings, water_quality_pH, sulfide_content, regulatory_status tag), concentrate inventory (tonnes, grade, contained copper), copper_price, tc_charge, rc_charge, and environmental_score.

#### `set_cutoff_grade` (cost: 0)
Parameters: grade (float 0.05–0.50).
Sets the cut-off grade defining ore vs waste. Returns confirmation with estimated change in ore/waste split for the current bench. Fails if phase ≠ operations. Does NOT retroactively affect already-mined material.

#### `mine_bench` (cost: varies)
Mines material from the next available bench. Strips waste first (costs 3 $/t), then extracts ore (costs 5 $/t). The waste stripping cost is deducted from operating_budget before ore is extracted. The ore tonnage and grade are computed from the resource model based on the current cut-off grade — material with grade < cutoff is sent to waste; material ≥ cutoff is sent to the stockpile for processing. Dilution of 5–15% (depending on zone geometry) is applied: low-grade waste from ore/waste contacts gets mixed into the ore feed, reducing effective grade. Returns: bench_number, waste_stripped (t), ore_mined (t), avg_grade (%Cu), zones_encountered (list), cost_incurred ($). Fails if budget insufficient (returns partial results and shows shortfall), if all benches are mined out, or if phase ≠ operations.

#### `run_processing_plant` (cost: varies)
Processes ore from the stockpile (up to plant throughput capacity) through crushing, grinding, and flotation. For each ore type, the hidden mineralogy affects recovery based on current grind_size_setting, collector_dosage, frother_dosage, and ph_modifier. The processing cost is 8 $/t milled.
- Recovery model: For each zone's ore:
  - oxide: max recovery 65% at grind P80=100μm, needs lime ph_modifier≥20; collector less effective
  - sulfide_clean: max recovery 92% at grind P80=75μm, standard collector response
  - sulfide_pyritic: max recovery 82% at grind P80=55μm (finer grind needed due to pyrite dilution in concentrate), needs higher collector_dosage≥60 for good recovery but excess collector raises concentrate grade penalties
- Wear accumulation: crusher.wear_level += (tonnes_processed × crusher.wear_rate_multiplier) / 500000; mill.wear_level += (tonnes_processed × mill.wear_rate_multiplier) / 400000
- If wear_level > 0.85, there's a 15% chance per run of breakdown (plant auto-shuts down, maintenance forced).
- If wear_level > 0.95, breakdown chance = 40%.
- Returns: tonnes_processed, avg_feed_grade (%Cu), concentrate_produced (t), concentrate_grade (%Cu), recovery_rate (%), tailings_produced (t), final_wear_levels (crusher, mill), total_cost, any breakdown events.
- Fails if plant is in maintenance, if no ore stockpiled, if budget insufficient, or if phase ≠ operations.

#### `adjust_processing_parameters` (cost: 0)
Sets processing parameters for the next run.
- Parameters: grind_size (int 50–200), collector_dosage (float 10–100), frother_dosage (float 5–30), ph_modifier (float 0–50).
- Returns confirmation. Fails if any parameter out of range.

#### `schedule_maintenance` (cost: 0, but triggers downtime)
Schedules a maintenance shutdown for either the crusher or the mill (or both).
- Parameters: equipment ("crusher", "mill", or "both").
- Sets is_in_maintenance = True, maintenance_timer = 1 for crusher (1 period), 2 for mill (2 periods), 3 for both.
- The plant cannot run while either is in maintenance. Returns confirmation with estimated downtime.
- Fails if equipment already in maintenance.

#### `sell_concentrate` (cost: 0)
Sells all or a portion of the concentrate inventory at the current copper price. Net revenue = (contained_copper_lbs × copper_price_per_lb) - (concentrate_tonnes × tc_charge) - (contained_copper_lbs × 22.046 × rc_charge / 100). (22.046 = lbs per kg, rc_charge in cents/lb → divide by 100).
- Parameters: fraction (float 0–1, default 1.0) — fraction of inventory to sell.
- Returns: tonnes_sold, contained_copper (lbs), gross_revenue ($), tc_deduction ($), rc_deduction ($), net_revenue ($), new_inventory.
- Fails if no concentrate inventory.

#### `monitor_tailings` (cost: 5)
Returns detailed tailings pond data: total_tailings_tonnes, sulfide_content, water_quality_pH, heavy_metal_concentration, seepage_rate, lining_integrity, and a narrative about environmental status. Also returns groundwater_pH and groundwater_metals from nearby monitoring wells (revealing seepage effects). Fails if phase ≠ operations.

#### `treat_tailings` (cost: varies)
Applies environmental treatment to the tailings pond.
- Parameters: treatment_type ("lime_dosing", "liner_repair", "water_treatment").
  - lime_dosing: adds lime to raise pH. Cost: 20 kUSD. Raises water_quality_pH by 0.5–1.0.
  - liner_repair: repairs pond lining. Cost: 50 kUSD. Restores lining_integrity to 1.0 from current value.
  - water_treatment: treats and releases clean water. Cost: 30 kUSD. Reduces heavy_metal_concentration by 50% and slightly improves pH. Also reduces total_tailings_tonnes water volume.
- Returns: before/after values and cost.
- Fails if budget insufficient.

#### `advance_period` (cost: 0)
Advances to the next period (month). Updates:
- Copper price fluctuates (random walk with trend regime)
- TC/RC fluctuate (inverse to copper price roughly)
- If plant ran this period: tailings pond accumulates new tailings, acid_generation_rate computed, water_quality_pH decreases if sulfide_content > 0.3, heavy_metals increase with acid generation
- Seepage transports contaminants to groundwater if lining_integrity < 0.7
- environmental_score recalculated; if <30 for 3+ consecutive periods, regulatory_status escalates (warning → fined → shutdown)
- If shutdown: operating_budget set to 0, plant_blocked until environmental_score≥50
- Operating budget resets to 1000 kUSD (or less if fined)
- Mining fleet cost adjustments
- Returns: period_summary (narrative of all changes — price movement, environmental changes, regulatory status, maintenance completions).
- Fails if period ≥ 24 (returns 'Mine life complete. Final report: ...' and ends simulation).

#### `get_equipment_status` (cost: 0)
Returns full wear levels, maintenance status, and performance ratings for crusher and ball mill. Also shows mining fleet utilization_rate and cost_per_tonne.

#### `get_financial_report` (cost: 0)
Returns total_revenue, total_cost, net_profit, current operating_budget, exploration_budget remaining, fines_accrued, and a breakdown by category (mining, processing, maintenance, environmental, exploration).

#### `record_note` (cost: 0)
Appends a free-text note to the environment log. Never interpreted by tools.

## 5. Hidden Mechanics

### Rules (lifecycle/state-gated behavior)

**R1 — Exploration Gating: you cannot mine what you haven't found.**
- *What is hidden:* The exact size, shape, grade distribution, depth, and mineralogy of the three ore zones are unknown. The resource model built by `compile_resource_model` is only as accurate as the drilling coverage. With sparse drilling (<10 holes), the model may miss entire zones, misestimate grades by ±50%, and fail to detect hardness or mineral_type differences.
- *How discovered:* The assistant drills boreholes across the 10×10 grid. Each hole returns intercepts with grades and zone_hints. If holes are clustered in one area, other zones remain invisible. By drilling systematically (spreading holes across the grid) and deep enough (≥ depth 4), the assistant finds the full deposit. `analyze_core_sample` gives mineralogy hints. `compile_resource_model` aggregates all data and reports confidence levels, allowing the assistant to compare different drilling strategies.
- *Consequence:* If the assistant advances to operations with poor drilling coverage, they will mine blind — the ore grade entering the plant will deviate from expectations, potentially rendering the operation uneconomic. If they miss the high-grade Z-C entirely, they lose the best revenue source.

**R2 — Processing Response is Ore-Type Dependent.**
- *What is hidden:* Each zone's mineral_type (oxide, sulfide_clean, sulfide_pyritic) has a different optimal processing recipe, and the assistant does not know which recipe works for which zone without testing. The three types respond to grind_size, collector_dosage, and ph_modifier differently:
  - Oxide ore: responds poorly to standard sulfide collectors (max 40% recovery with collector alone). Needs high ph_modifier (lime) to activate — at ph_modifier ≥20, recovery jumps to 65%. Best at grind P80=100μm (too fine = slimes that reduce recovery).
  - Sulfide_clean: responds well to standard flotation. Best at grind P80=75μm, collector_dosage=40-60, ph_modifier=10-20. Recovery up to 92%.
  - Sulfide_pyritic: contains pyrite that also floats, diluting concentrate grade. Needs finer grind (P80=55μm) to liberate copper minerals from pyrite, and higher collector (≥60) to maintain copper recovery. But too much collector also floats more pyrite, lowering concentrate grade — creating a tradeoff between recovery and grade.
- *How discovered:* The assistant processes ore and adjusts parameters. By comparing recovery and concentrate grade across parameter combinations, they can infer the ore type's response curve. Key signals:
  - If recovery is low (<50%) with standard parameters → likely oxide ore (try raising ph_modifier)
  - If concentrate grade is low (<20% Cu) with good recovery → likely sulfide_pyritic (try finer grind or lower collector)
  - If recovery is high (>85%) with good grade (>25% Cu) → likely sulfide_clean
- *Consequence:* The assistant must experiment with parameters over multiple periods to find the optimal recipe. Wrong parameters waste operating budget and produce low-grade concentrate that sells poorly.

**R3 — Equipment Wear Gating: ignoring maintenance causes catastrophic failure.**
- *What is hidden:* The wear rate multiplier depends on ore hardness (soft=1.0, medium=1.5, hard=2.5). The assistant knows the nominal wear rate but not the multiplier. So processing "hard" ore wears the crusher 2.5× faster than expected, and the mill wears proportionally to grinding energy.
- *How discovered:* The assistant observes that after processing ore from a certain zone, wear_level increases more than expected for the tonnage processed. By comparing wear accumulation across periods where different zones were mined, they infer which zones are harder on equipment.
- *Consequence:* If the assistant does not schedule maintenance before wear_level exceeds 0.85, there is a 15–40% chance of breakdown per processing run. A breakdown auto-shuts the plant for 2 periods AND costs double the normal maintenance cost. If both crusher and mill break down (unlikely but possible), 3 periods lost. This creates a puzzle: is it worth processing high-grade hard ore (faster wear, higher recovery) or lower-grade soft ore (slower wear, lower recovery)?

**R4 — Environmental Escalation: delayed consequences of tailings chemistry.**
- *What is hidden:* The tailings pond's acid_generation_rate depends on the cumulative sulfide_content of deposited tailings. Processing sulfide ore (especially sulfide_pyritic) adds high-sulfide tailings. If sulfide_content > 0.3 and water_quality_pH drops below 5.5, the pond starts generating acid at an accelerating rate. Lining_integrity naturally degrades 0.05 per period, but this accelerates to 0.10 per period if pH < 4.0. Seepage transports heavy metals to groundwater with a 2-period delay.
- *How discovered:* The assistant runs `monitor_tailings` each period and watches the trends. A single reading doesn't reveal the mechanics, but over multiple periods they see: (a) pH drops faster when high-sulfide ore is processed, (b) when pH drops below 5.5, the rate of decline doubles, (c) 2 periods after pH drops, groundwater contamination spikes. The regulatory_status escalates only after environmental_score stays low for 3+ consecutive periods.
- *Consequence:* If the assistant ignores tailings, regulatory fines ($100k each) accumulate, and after 3 violations the plant is shut down — ending the simulation early. The assistant must decide how much to spend on environmental treatment versus production. This creates a budget tradeoff: spending on lime_dosing and liner_repair diverts budget from mining and processing, reducing revenue.

### Constraints (shared limits/budgets)

**C1 — Operating Budget (per-period).**
The assistant has $1000k per period (less if fined) to spend on mining ($3–5/t), processing ($8/t), maintenance ($50–150k), and environmental treatment ($20–50k). The assistant cannot spend more than the budget. This forces tradeoffs each period: mine more ore (costs more) or process finer (costs same per ton but slower throughput), treat tailings or defer.

**C2 — Concentrate Grade vs. Recovery Tradeoff (hidden curve).**
For sulfide_pyritic ore, increasing collector_dosage improves copper recovery but also floats pyrite, lowering concentrate grade. A lower concentrate grade means:
- More tonnage to ship for the same contained copper (higher freight)
- Higher TC/RC deductions per tonne of copper (penalties for impurities)
This means the assistant must find the sweet spot where net revenue (revenue - penalties) is maximized, which is NOT the same as maximizing recovery or grade individually.

**C3 — Cumulative Wear & Maintenance Scheduling.**
Crusher and mill wear accumulate from the same limited operating budget. Scheduling maintenance costs money AND stops production for 1–2 periods (lost revenue). The assistant must decide when to take the hit. Postponing maintenance risks breakdown (forced 2-period halt + double cost). But maintaining too early wastes productive time. The optimal schedule depends on the ore hardness the assistant chooses to mine, which they must discover.

**C4 — Cut-off Grade Mining Tradeoff.**
The assistant sets the cut-off grade. A higher cut-off (e.g., 0.30% Cu) means:
- Less ore processed per bench (more goes to waste)
- Higher feed grade → more revenue per tonne processed
- Lower tailings volume (less environmental impact)
But also:
- Less total ore → shorter mine life
- More waste stripping cost (same bench must be stripped regardless)

A lower cut-off (e.g., 0.10% Cu) means:
- More ore processed per bench
- Lower feed grade → less revenue per tonne, potentially negative margin
- More tailings (higher environmental cost)

The assistant can adjust the cut-off each bench, experimenting to find the profit-maximizing value. Dilution (5–15%) means the plant feed is always slightly lower grade than the model predicted.

**C5 — Exploration Budget Depletion.**
The exploration budget of $500k is finite and not replenished. Each drill hole costs $50–150k depending on depth. Core analysis costs $10k. The assistant has roughly 4–8 drill holes before the budget runs out. This forces a strategic decision: drill shallow, wide-spaced holes to map the deposit extent vs. deep holes to find the high-grade zone at depth vs. concentrated drilling to get high-confidence resource estimates for one area. There is no one correct pattern — the assistant must form a hypothesis about the deposit's structure and test it.

## 6. Reference Data

### 6.1 Ore Zone Parameters (hidden, defined at initialization)

| Zone | Center | Radius | Depth | Avg Grade | Grade Var | Hardness | Mineral Type | Tonnes |
|---|---|---|---|---|---|---|---|---|
| Z-A (Oxide Cap) | (5,5) | 3 | benches 4–5 | 0.35% | 0.10 | soft | oxide | 2,400,000 |
| Z-B (Sulfide Core) | (5,5) | 2 | benches 2–4 | 0.55% | 0.15 | medium | sulfide_clean | 1,800,000 |
| Z-C (High-Grade Feeder) | (7,3) | 1 | benches 1–3 | 0.95% | 0.20 | hard | sulfide_pyritic | 350,000 |

The oxide cap (Z-A) overlies the sulfide core (Z-B), forming a "leached cap" geometry common in porphyry copper deposits (USGS Porphyry Copper Deposit Model, 2010). Z-C is a separate high-grade zone offset to the east.

### 6.2 Price Scenarios (one selected at random each simulation)

| Period | Scenario A: Bull | Scenario B: Stable | Scenario C: Bear |
|---|---|---|---|
| 1 | $3.80 | $3.40 | $3.10 |
| 2 | $3.95 | $3.30 | $2.90 |
| 3 | $4.10 | $3.50 | $2.70 |
| 4 | $4.30 | $3.60 | $2.60 |
| 5 | $4.50 | $3.40 | $2.40 |
| 6 | $4.60 | $3.30 | $2.30 |
| 7 | $4.40 | $3.50 | $2.50 |
| 8 | $4.20 | $3.60 | $2.60 |
| 9 | $4.00 | $3.70 | $2.40 |
| 10 | $3.80 | $3.50 | $2.20 |
| 11 | $3.60 | $3.40 | $2.10 |
| 12 | $3.90 | $3.60 | $2.30 |
| +noise | ±$0.15 | ±$0.10 | ±$0.10 |

TC follows a mean-reverting pattern: mean ~$75/t, range $30–120. RC = TC/10 approximately.

### 6.3 Processing Response Matrices (hidden; used by run_processing_plant)

**Oxide ore:**
| Grind P80 | ph_modifier <20 | ph_modifier ≥20 |
|---|---|---|
| 50μm | recovery 30% | recovery 55% |
| 75μm | recovery 35% | recovery 60% |
| 100μm | recovery 40% | recovery 65% |
| 150μm | recovery 32% | recovery 58% |
| 200μm | recovery 25% | recovery 50% |

(collector_dosage has minor effect: +0–5% across range)

**Sulfide_clean ore:**
| Grind P80 | Collector 20 | Collector 40 | Collector 60 | Collector 80 |
|---|---|---|---|---|
| 50μm | 72% | 82% | 88% | 85% |
| 75μm | 78% | 88% | 92% | 89% |
| 100μm | 74% | 84% | 88% | 85% |
| 150μm | 65% | 75% | 78% | 75% |
| 200μm | 55% | 65% | 68% | 65% |

(ph_modifier 10–20 is optimal; <8 recovery -5%; >25 recovery -3%. Frother 15–20 is optimal.)

**Sulfide_pyritic ore:**
Copper recovery depends on both grind AND collector, but concentrate grade depends on pyrite recovery too:

| Grind P80 | Collector 40 | Collector 60 | Collector 80 |
|---|---|---|---|
| 55μm | Cu_rec: 75%, grade: 28% | Cu_rec: 82%, grade: 24% | Cu_rec: 85%, grade: 20% |
| 75μm | Cu_rec: 65%, grade: 26% | Cu_rec: 75%, grade: 22% | Cu_rec: 80%, grade: 18% |
| 100μm | Cu_rec: 55%, grade: 25% | Cu_rec: 65%, grade: 20% | Cu_rec: 72%, grade: 16% |

Frother >20 increases pyrite recovery (lowers grade). ph_modifier 8–12 is optimal; higher values depress copper recovery on pyritic ore.

### 6.4 Equipment Wear Rates

| Equipment | Base Capacity | Base Wear per 100kt | Soft Ore Mult | Medium Ore Mult | Hard Ore Mult | Maintenance Cost | Downtime |
|---|---|---|---|---|---|---|---|
| Crusher | 150,000 t/period | 0.04 | 0.8 | 1.5 | 2.5 | $50k | 1 period |
| Ball Mill | 120,000 t/period | 0.05 | 0.7 | 1.5 | 2.8 | $100k | 2 periods |

### 6.5 Environmental Thresholds

| Parameter | Green | Warning | Violation | Fine ($k) |
|---|---|---|---|---|
| environmental_score | 70–100 | 30–69 | <30 (3+ periods) | 100 |
| water_quality_pH | 6.0–8.0 | 4.0–5.9 | <4.0 | 50 |
| groundwater_pH | 6.0–8.0 | 5.0–5.9 | <5.0 | 75 |
| heavy_metal_concentration | <50 ppb | 50–200 ppb | >200 ppb | 80 |

### 6.6 Drilling Cost Structure

| Depth (benches) | Cost (kUSD) | Information Gained |
|---|---|---|
| 1 | 70 | Top bench grade, oxide hints |
| 2 | 90 | Benches 1–2, shallow zones |
| 3 | 110 | Benches 1–3, Z-A and Z-B if present |
| 4 | 130 | Benches 1–4, all zones if present |
| 5 | 150 | Full depth, highest confidence |

### 6.7 Bench Structure

| Bench | Depth from surface | Material (before mining) |
|---|---|---|
| 5 (top) | 0–20m | Overburden on Z-A |
| 4 | 20–40m | Z-A (oxide) + waste |
| 3 | 40–60m | Z-B (sulfide_clean) + waste |
| 2 | 60–80m | Z-B + Z-C (sulfide_pyritic) |
| 1 (bottom) | 80–100m | Z-C only |

### 6.8 Dilution Model

| Zone Geometry | Dilution Factor | Description |
|---|---|---|
| Compact (radius≤2) | 5% | Well-defined boundaries; little dilution |
| Irregular (radius=3) | 10% | More contact with waste rock |
| Deep narrow (depth≥4, radius≤1) | 15% | High dilution from narrow-vein mining |

Actual dilution: base factor + random ±3% per bench.