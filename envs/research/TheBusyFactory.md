# TheBusyFactory — Manufacturing Plant Operations Simulation

## 1. Direction
A factory floor simulation in the **business** domain where the assistant manages a small paint/coatings manufacturing plant. It fills the gap for an **operations management** environment with hidden degradation dynamics, sequence-dependent relationships, and defect propagation — three mechanic types absent from both TheHiddenWatershed (spatial hydrology, delayed cascades) and AlchemicalCrucible (static principle values, transmutation rules).

## 2. Overview
The assistant manages a 4-station production line (Mixer → Press → Kiln → Inspector) that produces three color-pigment products (Alpine, Cobalt, Onyx). Each station has a machine with hidden wear, and changeover times between products follow a hidden sequence-dependent matrix. Quality defects propagate downstream — a flaw introduced at the Mixer may not surface until final QC. The assistant schedules production runs, monitors quality, performs maintenance, and manages a limited supply of raw materials. The objective is to fulfill customer orders on time while maintaining product quality and machine health, uncovering the factory's hidden dynamics through systematic probing.

## 3. Entities

### 3.1 Factory
| Field | Type | Default | Description |
|---|---|---|---|
| name | string | "Alpine Coatings Plant" | Factory name. |
| current_day | integer | 1 | Advances by 1 for each `run_batch` or `set_product` call. |
| current_product | string | "Alpine" | The product currently being produced on the line. |
| total_revenue | float | 0.0 | Accumulated revenue from completed orders. |
| total_operating_cost | float | 0.0 | Accumulated costs from materials, maintenance, defects, and downtime. |
| reputation | integer | 100 | 0–100. Drops by 5 per late order, by 2 per defective batch above 10% defect rate. Recovers by 1 per 3 on-time perfect orders. Visible only via `get_factory_report()`. |

### 3.2 Station
| Field | Type | Default | Description |
|---|---|---|---|
| name | string | — | One of: "Mixer", "Press", "Kiln", "Inspector" |
| position | integer | — | 1–4, the order in the production line. |
| machine | Machine | — | The Machine object at this station. |
| is_online | boolean | true | Whether the station is operational. False if machine has failed (wear ≥ 100). |

### 3.3 Machine
| Field | Type | Default | Description |
|---|---|---|---|
| name | string | — | e.g., "Mixer-01", "Press-02" |
| wear | integer | 0 | 0–100. HIDDEN — never returned directly. Effects become observable indirectly. |
| max_wear_before_failure | integer | 100 | When wear reaches this, machine fails (is_operational = false). HIDDEN. |
| wear_accumulated_this_run | integer | 0 | Wear added during the current batch. Reset on maintenance. HIDDEN. |
| speed_setting | string | "normal" | One of: "normal", "high", "max". Set via `set_speed()`. |
| days_since_maintenance | integer | 0 | Count of `run_batch` calls since last maintenance at this station. |
| is_operational | boolean | true | False when wear ≥ 100. Must be repaired. |

### 3.4 Product
| Field | Type | Default | Description |
|---|---|---|---|
| name | string | — | "Alpine" (light), "Cobalt" (medium), "Onyx" (dark) |
| color_family | string | — | "light", "medium", "dark". HIDDEN — never returned. |
| complexity | string | — | "low", "medium", "high". Returned by `inspect_product()`. |
| base_output_rate | integer | — | Units per batch: Alpine=50, Cobalt=40, Onyx=30. Visible. |
| material_cost_per_unit | float | — | Alpine=8.0, Cobalt=12.0, Onyx=18.0. Visible. |

### 3.5 Order
| Field | Type | Default | Description |
|---|---|---|---|
| order_id | integer | auto | Unique ID. |
| product_name | string | — | "Alpine", "Cobalt", or "Onyx" |
| quantity | integer | — | Number of units requested. |
| deadline_day | integer | — | Day by which the order must be completed. |
| is_rush | boolean | false | If true, the order was accepted with rush priority. |
| status | string | "pending" | One of: "pending", "in_production", "completed", "delayed", "failed" |
| customer | string | — | One of 6 customer names from reference data. |
| price_per_unit | float | — | Varies by customer and product. |
| completed_day | integer | null | Day the order was completed. |
| defect_rate | float | null | Final defect rate for this order's batch (0.0–1.0). Populated on completion. |

### 3.6 Inventory
| Field | Type | Default | Description |
|---|---|---|---|
| raw_materials | dict | {pigment: 500, binder: 500, solvent: 500} | All stations draw from shared raw materials. Each batch consumes material proportional to quantity × product complexity. |
| max_capacity | integer | 1000 | Per-material storage cap. |

### 3.7 ProductionLog
| Field | Type | Default | Description |
|---|---|---|---|
| entries | list[dict] | [] | Each entry records: day, action type ("changeover", "production_run", "maintenance", "failure", "order_completed"), details dict. Visible via `view_production_log()`. |

## 4. Tools

### 4.1 `inspect_factory()`
**Parameters**: none  
**Behavior**: Returns a summary of the factory state: current day, current product, pending/completed orders count, total revenue and cost, inventory levels of raw materials, and the last 5 production log entries.  
**Return**: Dictionary with all the above fields.  
**Failure conditions**: None. Always succeeds.

### 4.2 `inspect_station(station_name)`
**Parameters**: `station_name` (string)  
**Behavior**: Returns the station's visible state: machine name, speed setting, is_operational, days_since_maintenance, and a qualitative wear description ("seems in good shape" for wear 0–30, "showing some signs of use" for 31–60, "appears worn" for 61–85, "sounds rough / may need attention soon" for 86–99, "machine has failed / requires repair" for 100+). Also returns the current work-in-progress volume if the station is processing.  
**Return**: Dictionary.  
**Failure conditions**: If station_name is not one of "Mixer", "Press", "Kiln", "Inspector", returns "Unknown station."

### 4.3 `inspect_product(product_name)`
**Parameters**: `product_name` (string)  
**Behavior**: Returns the product's description, complexity ("low", "medium", "high"), base_output_rate, material_cost_per_unit, and a qualitative note about what it's used for. Does NOT return color_family.  
**Return**: Dictionary.  
**Failure conditions**: Unknown product name returns "Unknown product."

### 4.4 `set_product(product_name)`
**Parameters**: `product_name` (string)  
**Behavior**: Initiates a changeover from the current product to the new product. The changeover takes a number of hours that depends on BOTH the current product AND the target product (sequence-dependent). During the changeover:
- current_day advances by the changeover duration rounded up to the nearest whole day.
- A log entry is added.
- The hidden changeover matrix determines the duration (see Hidden Mechanics §5.1).
- If the previous batch was interrupted by a rush order and not yet cleaned up, the changeover adds extra duration and wear (see Hidden Mechanics §5.4).  
**Return**: Confirmation message with the changeover duration in hours and the new current_day.  
**Failure conditions**: If product_name is the same as current_product, returns "Already set to [product]. No change needed." and no day advances. If machine at Mixer station has failed (wear ≥ 100), returns "Cannot change product — the Mixer is down. Perform maintenance first."

### 4.5 `run_batch(quantity)`
**Parameters**: `quantity` (integer, 1–200)  
**Behavior**: Runs a production batch of the current product. For each unit produced, the batch passes through all 4 stations in sequence:
1. **Mixer**: Consumes raw materials. Introduces base defects based on machine wear at this station.
2. **Press**: May amplify defects from Mixer. Introduces own defects based on wear.
3. **Kiln**: May amplify defects from Press. Introduces own defects based on wear.
4. **Inspector**: Final QC. Detects some defects (not all — see §5.3). Reports detected defects as the batch's defect count.

After the batch: each station's machine wear increases based on speed_setting (normal: +0.5 per 10 units, high: +1.0 per 10 units, max: +2.0 per 10 units). Days_since_maintenance increments by 1 for each station. Current_day advances by 1. Raw materials are consumed: (quantity × product complexity multiplier: Alpine=1, Cobalt=1.5, Onyx=2) units per material.

If any machine's wear reaches or exceeds 100 during the batch, that machine fails mid-batch. Production stops immediately. Units already processed through that station are kept; units not yet processed are lost. The machine must be repaired (via perform_maintenance with scope="repair") before production resumes.

**Return**: Dictionary with: total_units_produced, units_passed_qc, units_defective (detected), defect_rate, revenue_earned (units_passed_qc × price_per_unit), operating_cost (materials + defect write-off cost), materials_consumed, any machine incidents.  
**Failure conditions**: If any station's machine is not operational, returns "[Station] is down. Repair it first." If insufficient raw materials, returns "Insufficient raw materials. Current stock: [values]." If quantity < 1 or > 200, returns "Quantity must be between 1 and 200."

### 4.6 `check_intermediate_quality(station_name)`
**Parameters**: `station_name` (string)  
**Behavior**: Runs an intermediate quality probe on work-in-progress at the specified station. Returns the defect percentage detected at that station's stage — i.e., the proportion of units that are already defective or will become defective. This reveals defects that originated at this station OR were inherited from upstream stations. The Inspector station variant is equivalent to final QC.  
**Return**: Dictionary with: station name, defect_rate (float 0.0–1.0), qualitative_assessment ("excellent", "good", "acceptable", "concerning", "poor"), and notes on what types of defects are observed (e.g., "color inconsistency detected", "surface imperfections visible").  
**Failure conditions**: If station_name is invalid, returns "Unknown station." If the line hasn't had a production run yet, returns "No work-in-progress to inspect."

### 4.7 `perform_maintenance(station_name, scope)`
**Parameters**: `station_name` (string), `scope` (string: "basic", "full", or "repair")  
**Behavior**: Performs maintenance on the machine at the named station.
- **basic**: Reduces wear by 15 points, resets days_since_maintenance to 0. Costs $200. Takes 0 days (done during off-hours).
- **full**: Reduces wear to 0, resets days_since_maintenance to 0. Costs $500. Takes 0 days.
- **repair**: Only available when machine is not operational (wear ≥ 100). Sets wear to 30, sets is_operational to true, resets days_since_maintenance to 0. Costs $800. Takes 1 day (current_day advances by 1).

If wear is 0 at the time of basic or full maintenance, returns "Maintenance completed, but the machine was already in excellent condition. Consider whether this was necessary."

**Return**: Confirmation with new wear qualitative description, cost deducted, and any day advancement.  
**Failure conditions**: If scope is "repair" and the machine is still operational, returns "Machine is still running. Use 'basic' or 'full' for preventive maintenance." If station_name is invalid, returns "Unknown station."

### 4.8 `set_speed(station_name, speed)`
**Parameters**: `station_name` (string), `speed` (string: "normal", "high", "max")  
**Behavior**: Sets the machine's speed. Higher speeds increase output per day but accelerate wear and increase defect probability. Speed changes take effect on the NEXT `run_batch` call, not the current one.  
**Return**: Confirmation message with the new speed setting.  
**Failure conditions**: If speed is not one of "normal", "high", "max", returns "Speed must be one of: normal, high, max." If station_name is invalid, returns "Unknown station."

### 4.9 `schedule_order(product_name, quantity, is_rush)`
**Parameters**: `product_name` (string), `quantity` (integer, 1–200), `is_rush` (boolean, default false)  
**Behavior**: Books a new customer order. The order is added to the pending queue. If `is_rush` is true, the order is flagged and will be prioritized (it will be produced next, even if another product is currently running).  
**Return**: Dictionary with order_id, requested product, quantity, deadline_day (current_day + 5 for normal, current_day + 2 for rush), and status ("pending").  
**Failure conditions**: If product_name is invalid, returns "Unknown product." If quantity is out of range, returns "Quantity must be between 1 and 200."

### 4.10 `view_orders(status_filter)`
**Parameters**: `status_filter` (string, optional: "pending", "in_production", "completed", "delayed", "failed", or omit for all)  
**Behavior**: Returns all orders matching the filter, sorted by deadline (earliest first). Each entry shows order_id, product, quantity, deadline, customer, status, is_rush, and completed_day if applicable.  
**Return**: List of order dictionaries.  
**Failure conditions**: None.

### 4.11 `view_production_log()`
**Parameters**: none  
**Behavior**: Returns the full production history as a chronological list. Each entry includes: day, action type, and action-specific details (changeover: from_product→to_product + duration; production_run: product, quantity, defect_rate; maintenance: station, scope, cost; failure: station, day of failure; order_completed: order_id, product, quantity, defect_rate).  
**Return**: List of log entries.  
**Failure conditions**: None.

### 4.12 `get_factory_report()`
**Parameters**: none  
**Behavior**: Returns a qualitative performance summary: overall_rating ("thriving", "healthy", "stable", "struggling", "at_risk"), reputation (integer), total_revenue, total_operating_cost, net_profit, on_time_delivery_rate (percentage of orders completed by deadline), average_defect_rate (across all completed orders), pending_orders_count, and any active warnings (e.g., "Machine wear elevated on Press", "Inventory low on pigment").  
**Return**: Dictionary.  
**Failure conditions**: None.

## 5. Hidden Mechanics

### 5.1 Sequence-Dependent Changeover Matrix

**What is HIDDEN**: The changeover duration between products is not a simple per-product value. It depends on the ORDER — specifically, on the color_family (light/medium/dark) of the product currently on the line versus the target product. The matrix is:

| From \ To | Alpine (light) | Cobalt (medium) | Onyx (dark) |
|---|---|---|---|
| Alpine (light) | 0 hr | 1 hr | 2 hr |
| Cobalt (medium) | 3 hr | 0 hr | 1 hr |
| Onyx (dark) | 6 hr | 3 hr | 0 hr |

This mirrors real-world paint color sequencing (source: [User Solutions on sequence-dependent setups](https://usersolutions.com/blog/sequence-dependent-setup-times)): dark colors contaminate light colors, requiring a full system purge, while light-to-dark transitions need only a quick rinse.

**How it is DISCOVERED**: The assistant calls `set_product()` to switch products and sees the reported changeover time. Changing from Cobalt to Alpine returns "Changeover will take 3 hours." Changing from Onyx to Alpine returns "Changeover will take 6 hours." By systematically trying all 6 transitions and recording the durations, the assistant builds the matrix.

**Downstream CONSEQUENCE**: A poorly sequenced production schedule (e.g., Onyx → Alpine → Onyx → Alpine) wastes 9+ days on changeovers. A well-sequenced schedule (all light before medium before dark, or dark→medium→light once) wastes 3–4 days. The choice directly affects whether orders are completed on time and whether the factory turns a profit.

### 5.2 Machine Wear Accumulation and Speed-Degradation Feedback Loop

**What is HIDDEN**: Each machine has a numeric wear value (0–100) that is NEVER returned directly. Only qualitative descriptions are given via `inspect_station()`. The wear system has three hidden properties:
1. **Wear rate is speed-dependent**: At "normal" speed, wear accumulates at +0.5 per 10 units. At "high": +1.0 per 10 units. At "max": +2.0 per 10 units.
2. **Wear increases the station's internal defect rate**: Each station adds defects to the batch at a rate of (wear / 200) per station. So at wear=40, the station adds 20% defect probability to each unit passing through.
3. **Wear accumulates silently and is not evenly distributed**: The Mixer tends to wear fastest (pigment abrasion), followed by the Press, then the Kiln. The Inspector has minimal wear accumulation (0.1 per 10 units).

**How it is DISCOVERED**: The assistant notices defect rates creeping up over successive batches at the same station. They call `inspect_station()` and see the qualitative description shift from "good shape" to "showing signs of use" to "appears worn." They perform `perform_maintenance(station, "basic")` and observe the defect rate drop on the next batch. By setting speed to "max" and running several batches, they observe accelerated degradation.

**Downstream CONSEQUENCE**: If the assistant ignores wear and runs continuously at "max" speed, the machine will eventually fail (wear ≥ 100), stopping production for a day and costing $800 to repair. If they over-maintain (doing "full" maintenance every few batches), operating costs eat into profits. The optimal strategy — doing "basic" maintenance when qualitative descriptions hit "worn" — requires the assistant to recognize the hidden wear curve.

### 5.3 Defect Propagation and Latent Defects

**What is HIDDEN**: Defects do not only appear where they originate. The propagation rules are:
- **Mixer defects (color consistency, pigment dispersion)**: NOT detectable at the Mixer station itself via `check_intermediate_quality()`. They only become detectable at the Inspector (Station 4). This means the Mixer may appear to have a 0% defect rate when inspected, yet final QC shows defects.
- **Press defects (shape, dimensional accuracy)**: Detectable at the Press (40% chance of detection) and fully detectable at the Inspector (100%).
- **Kiln defects (curing, surface finish)**: Immediately detectable at the Kiln and at the Inspector.
- **Defect amplification**: If a unit passes through the Press with a defect from the Mixer, the Kiln's processing amplifies that defect — the final defect severity is 1.5× the original Mixer defect level.

**How it is DISCOVERED**: The assistant calls `check_intermediate_quality("Mixer")` and sees 0% defects. Then calls it at "Press" and sees 0% defects. But final QC via `run_batch()` shows 15% defects. This tells the assistant that defects are originating somewhere invisible. By testing systematically — checking quality at each station across multiple batches — the assistant discovers that Mixer flaws are latent and only surface later.

**Downstream CONSEQUENCE**: If the assistant only checks final QC, they'll know defects exist but won't know where to apply maintenance or reduce speed. They might perform maintenance on the Kiln (where defects become visible) when the real source is the Mixer. This wastes maintenance budget ($200–$500) while the root cause persists. Only by running intermediate quality checks across all stations can they trace defects to their origin.

### 5.4 Rush Order Quality Hangover

**What is HIDDEN**: When a rush order is accepted via `schedule_order(product, quantity, is_rush=true)`, it triggers a chain of hidden effects:
1. **Interrupted batch penalty**: If a batch was in progress when the rush order is produced (i.e., the current_product is not the rush product), the current batch is rushed off the line. The portion of the current batch that was in-process has its defect rate increased by 15 percentage points (additive).
2. **Hot changeover penalty**: The changeover to the rush product is done under pressure ("hot changeover"), adding +2.0 extra wear to ALL machines (not just the one being changed over), because the line wasn't properly cleaned first.
3. **Post-rush quality hangover**: The batch run IMMEDIATELY AFTER the rush order completes has a +10 percentage point defect rate increase (additive), because the rushed changeover left residue and the machines are running hot.

**How it is DISCOVERED**: The assistant accepts a rush order, switches from Cobalt to the rush product, runs the rush batch, then switches back. The Cobalt batch that was interrupted shows higher defects than expected. The first batch after returning to normal production also shows elevated defects. By comparing defect rates of batches before and after rush orders, the assistant infers the hangover effect.

**Downstream CONSEQUENCE**: Rush orders seem profitable (higher price per unit, faster completion), but their hidden costs can wipe out the profit margin: the interrupted batch may need to be re-run (wasting materials), and the post-rush batch may fail quality thresholds, damaging reputation. A customer who receives a defective batch may not order again. The assistant must decide when rush orders are worth the hidden cost.

## 6. Reference Data

### 6.1 Products
| Name | Color Family | Complexity | Base Output Rate | Material Cost/Unit |
|---|---|---|---|---|
| Alpine | light | low | 50 | $8.00 |
| Cobalt | medium | medium | 40 | $12.00 |
| Onyx | dark | high | 30 | $18.00 |

### 6.2 Customers and Order Parameters
| Customer | Products Typically Ordered | Price Multiplier | Reliability (HIDDEN — affects future order frequency) |
|---|---|---|---|
| BuildRight Construction | Alpine, Cobalt | 1.2× | high |
| Precision Parts Inc. | Cobalt, Onyx | 1.3× | high |
| MetroSupply Co. | All three | 1.0× | medium |
| QualityFirst Manufacturing | Onyx | 1.5× | high |
| BudgetBuilders | Alpine | 0.8× | low |
| GlobalTrade Corp. | All three | 1.4× | medium |

### 6.3 Starting Orders (pre-populated, day 1)
| Order ID | Customer | Product | Quantity | Deadline (Day) | Rush |
|---|---|---|---|---|---|
| 1001 | BuildRight Construction | Alpine | 60 | 6 | false |
| 1002 | Precision Parts Inc. | Cobalt | 40 | 7 | false |
| 1003 | MetroSupply Co. | Alpine | 80 | 9 | false |
| 1004 | QualityFirst Manufacturing | Onyx | 30 | 8 | false |
| 1005 | BudgetBuilders | Alpine | 50 | 10 | false |

### 6.4 Initial Machine Parameters (all HIDDEN from assistant)
| Station | Initial Wear | Speed Setting | Base Defect Rate (per unit at wear=0) | Wear Rate per 10 units (normal/high/max) |
|---|---|---|---|---|
| Mixer | 5 | normal | 0.02 | 0.5 / 1.0 / 2.0 |
| Press | 3 | normal | 0.015 | 0.4 / 0.8 / 1.6 |
| Kiln | 2 | normal | 0.01 | 0.3 / 0.6 / 1.2 |
| Inspector | 0 | normal | 0.005 | 0.1 / 0.2 / 0.4 |