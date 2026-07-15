# PipelinePulse — Multi-Echelon Supply Chain Discovery Environment

## 1. Direction
A single-agent multi-echelon supply chain inventory simulation that fills the logistics/supply-chain gap — no existing environment requires the agent to discover hidden lead times, demand patterns, batch constraints, and bullwhip-effect dynamics through time-delayed feedback across multiple echelons.

## 2. Overview
The agent manages a 4-echelon serial supply chain (Factory → Distributor → Wholesaler → Retailer) over 35 simulated weeks. Each week, customer demand arrives at the Retailer; the agent places order quantities for each echelon. Goods flow downstream through hidden 2-week lead times, and unfilled orders accumulate as backlog. The agent observes full state (inventory, backlog, pipeline) but does NOT know the lead times, the customer demand pattern, batch-ordering constraints, capacity limits, or the cost structure. The objective is to finish with a cumulative total cost below a hidden threshold by balancing holding costs against backlog penalties. The fundamental dynamic — the bullwhip effect — emerges from the interaction of hidden lead times with step-change demand.

## 3. Entities

### 3.1 `PipelinePulseState`
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `current_week` | int | 1–35, starts at 1 | Current simulation week |
| `is_active` | bool | True | False when episode ends (success, failure, or call limit) |
| `total_calls` | int | 0–250 | Accumulated tool calls |
| `call_limit` | int | 250 | Hard cap |
| `customer_demand` | int | 4 (weeks 1–4), 8 (weeks 5–35) | Weekly customer demand at Retailer. Visible each week. |
| `cumulative_cost` | float | starts at 0.0 | Sum of all holding + backlog costs incurred so far |
| `win_threshold` | float | hidden, ~$2000–2500 | Agent must achieve cumulative_cost < win_threshold to declare success |
| `episode_seed` | int | random per episode | Used for RNG (demand noise, spoilage rolls) |

### 3.2 `Echelon`
Four instances: `retailer`, `wholesaler`, `distributor`, `factory`.

| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `echelon_id` | string | One of: "retailer", "wholesaler", "distributor", "factory" | Unique identifier |
| `inventory` | int | Starts at 12 | Units on hand this week |
| `backlog` | int | Starts at 0 | Cumulative unfilled orders from downstream (never negative) |
| `pipeline` | list[dict] | See below | In-transit goods: each entry has `qty` (int) and `weeks_remaining` (int, 1 or 2) |
| `order_placed` | int | Agent sets each week | How many units this echelon ordered from upstream this week |
| `goods_received` | int | Computed | Units arriving this week (sum of pipeline items where weeks_remaining becomes 0) |
| `goods_shipped` | int | Computed | Units shipped downstream this week = min(inventory + goods_received, total_demand) |
| `holding_cost_rate` | float | hidden, $1.00/unit/week | Cost per unit held per week |
| `backlog_cost_rate` | float | hidden, $2.00/unit/week | Cost per unit backlogged per week |

**Pipeline structure**: Each echelon has a FIFO pipeline representing goods en route from its upstream supplier. Each entry has `{"qty": int, "weeks_remaining": int}`. When the agent places an order at echelon `i`, the shipment from echelon `i+1` enters pipeline[i] with `weeks_remaining=2`. Each week, all `weeks_remaining` decrement by 1; entries reaching 0 are summed into `goods_received` and added to inventory.

### 3.3 `CostSummary`
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `week_breakdown` | list[dict] | History | Per-week cost: `{week, holding_cost, backlog_cost, total}` |
| `echelon_breakdown` | dict | Per-echelon | `{echelon_id: total_cost}` |
| `bullwhip_ratio` | float | Computed | Variance of Factory orders / variance of customer demand (visible only at end) |

## 4. Tools

### 4.1 `place_orders`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `retailer_order` | int | required | Units ordered by Retailer from Wholesaler (0–50) |
| `wholesaler_order` | int | required | Units ordered by Wholesaler from Distributor (0–50) |
| `distributor_order` | int | required | Units ordered by Distributor from Factory (0–50) |
| `factory_order` | int | required | Production starts at Factory (0–50) |

**Behavior:**
1. Validates all orders are integers 0–50. If any out of range, returns an error and state is unchanged.
2. Checks batch constraints (hidden): `factory_order` must be a multiple of 4. If not, returns `"Factory production orders must be in batches of 4 units. Your order of {X} has been rounded up to {ceil(X/4)*4}."` and the order IS rounded up (state changes with the rounded value).
3. Checks capacity constraints (hidden): If `factory_order > 12`, returns `"Factory production capacity is limited. Your order of {X} exceeds maximum. Order capped at 12."` and the order IS capped at 12.
4. Stores the validated/capped orders in each echelon's `order_placed` field.
5. Calls the internal week-processing routine (see 4.1.1 below).
6. Increments `current_week` by 1.
7. Increments `total_calls` by 1.

**Returns:**
```json
{
  "week_completed": 5,
  "customer_demand": 8,
  "echelons": {
    "retailer": {"inventory": 14, "backlog": 0, "goods_received": 4, "goods_shipped": 8, "pipeline": [{"qty": 6, "weeks_remaining": 1}]},
    "wholesaler": {"inventory": 8, "backlog": 0, "goods_received": 4, "goods_shipped": 6, "pipeline": [...]},
    "distributor": {"inventory": 10, "backlog": 0, "goods_received": 4, "goods_shipped": 4, "pipeline": [...]},
    "factory": {"inventory": 18, "backlog": 0, "goods_received": 8, "goods_shipped": 4, "pipeline": [...]}
  },
  "week_cost": 42.0,
  "cumulative_cost": 186.0,
  "events": ["Retailer backlog cleared", "Factory capacity capped to 12"]
}
```

**Failure conditions:**
- Non-integer or out-of-range order: returns error, state unchanged.
- Agent calls `place_orders` when `is_active=False`: returns error.
- If `factory_order` exceeds capacity: order is silently capped to 12 (no error, but event is logged).
- If `factory_order` violates batch constraint: order is silently rounded up to next multiple of 4 (no error, but event is logged).

#### 4.1.1 Internal week-processing routine (called by place_orders)
After storing the agent's orders, the following steps execute in order:

**Step A — Advance pipelines (all echelons simultaneously):**
For each echelon `i`:
- For each entry in `pipeline[i]`: decrement `weeks_remaining` by 1.
- Sum quantities where `weeks_remaining` reached 0 into `goods_received[i]`.
- Remove arrived entries from pipeline.
- `inventory[i] += goods_received[i]`.

**Step B — Reveal and fulfill customer demand:**
- `customer_demand` for this week is set (by the environment's hidden demand function).
- Retailer's `total_demand = customer_demand + backlog[retailer]`.
- `goods_shipped[retailer] = min(inventory[retailer], total_demand)`.
- `inventory[retailer] -= goods_shipped[retailer]`.
- `backlog[retailer] = total_demand - goods_shipped[retailer]`.

**Step C — Fulfill internal orders (Wholesaler, Distributor, Factory):**
For each echelon `i` in [wholesaler, distributor, factory]:
- `total_demand[i] = order_placed[downstream_echelon] + backlog[i]`.
  - e.g., Wholesaler's demand = what Retailer ordered + Wholesaler's backlog.
- `goods_shipped[i] = min(inventory[i], total_demand[i])`.
- `inventory[i] -= goods_shipped[i]`.
- `backlog[i] = total_demand[i] - goods_shipped[i]`.
- The shipped quantity is enqueued into the downstream echelon's pipeline with `weeks_remaining=2`.
  - e.g., Wholesaler's `goods_shipped` goes into Retailer's pipeline.

**Step D — Process Factory production:**
- Factory's production order (`order_placed[factory]`) is enqueued into Factory's OWN pipeline (production pipeline) with `weeks_remaining=2`.
- This is separate and in addition to Step C: Factory's inventory can be depleted by Distributor's order (Step C), and separately Factory's production order enters the production pipeline (Step D).

**Step E — Accrue costs:**
For each echelon:
- `holding_cost = inventory[i] * holding_cost_rate[i]`.
- `backlog_cost = backlog[i] * backlog_cost_rate[i]`.
- `week_cost += holding_cost + backlog_cost`.
- `cumulative_cost += week_cost`.

**Step F — Check spoilage/obsolescence:**
(Applied before returning control to agent.)
- For each echelon, if `inventory[i] > 30`, excess above 30 is discarded with event: `"Inventory capacity exceeded at {echelon}. {X} units discarded as spoilage."`

### 4.2 `get_snapshot`
**Parameters:** None.

**Behavior:** Returns a complete view of the current state without advancing the simulation. No side effects.

**Returns:** Same structure as the `place_orders` return value but for the CURRENT week (before any orders have been placed this week). The `customer_demand` field shows the demand that will apply in the upcoming week if `place_orders` is called.

### 4.3 `get_history`
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `echelon_id` | string | required | One of the four echelon IDs |

**Behavior:** Returns a chronological log of this echelon's activity across all completed weeks. No side effects.

**Returns:**
```json
{
  "echelon_id": "retailer",
  "history": [
    {"week": 1, "inventory_start": 12, "goods_received": 4, "customer_demand": 4, "goods_shipped": 4, "backlog": 0, "inventory_end": 12, "order_placed": 4, "holding_cost": 12.0, "backlog_cost": 0.0},
    {"week": 2, ...},
    ...
  ]
}
```

### 4.4 `get_pipeline_graph`
**Parameters:** None.

**Behavior:** Returns a human-readable ASCII/table visualization of the current pipeline state for all echelons. Shows how many units are in each week-of-transit slot. No side effects.

**Returns:**
```
Pipeline Status (Week 6):
               In Transit (2 wk) | In Transit (1 wk) | Just Arrived
Retailer:              6          |        4          |     4
Wholesaler:            4          |        4          |     4
Distributor:           4          |        4          |     4
Factory (Prod):        8          |        4          |     4
```

### 4.5 `declare_success`
**Parameters:** None.

**Behavior:** Checks win condition: `cumulative_cost < win_threshold` AND `current_week > 35` (i.e., all 35 weeks completed). If both conditions met, sets `is_active=False` and returns success. If `current_week <= 35`, returns `"Cannot declare success yet. Only {X} of 35 weeks completed."`. If cumulative cost exceeds threshold, returns `"Cumulative cost ${X} exceeds the required threshold. Improve your strategy."`. State unchanged on failure; agent may continue if under call limit.

**Returns:** Success or failure message as described.

### 4.6 `reset`
**Parameters:** None.

**Behavior:** Reinitializes the environment with fresh random seed. New demand pattern (same step-change structure but week of change may vary 4–6). New win threshold. All state reset to defaults.

**Returns:** Confirmation with the new initial state snapshot.

## 5. Hidden Mechanics

### 5.1 RULES

#### Rule 1 — Lead-Time Discovery (the pipeline delay)
**What is hidden:** The agent does NOT know the lead time for goods to travel between echelons. Each inter-echelon link has a 2-week delay (goods ordered from upstream arrive 2 weeks later). The Factory production pipeline also has a 2-week delay. The lead times are uniform across all links but the agent has no way to read them from any tool.

**How it is discovered:** The agent places an order at, say, Retailer for 10 units in week 1. In week 1's fulfillment, Wholesaler ships up to 10 units (if it has inventory). Those shipped units enter Retailer's pipeline as `[{"qty": X, "weeks_remaining": 2}]`. In week 2, the agent sees `get_snapshot` showing `"weeks_remaining": 1` for those units. In week 3, the same units appear as `goods_received` = X. By tracking order placement → goods arrival across multiple weeks, the agent infers the 2-week lead time. The agent can probe by placing a test order of a distinctive quantity at one echelon and tracking when it appears in inventory downstream.

**Downstream consequences:** Without knowing the lead time, the agent will:
- Over-react to demand changes by ordering too much (expecting immediate delivery)
- Under-order by not accounting for pipeline stock already en route
- The bullwhip effect emerges: a small demand increase at Retailer causes amplified order swings at Factory because each echelon's delayed response forces upstream echelons to over-compensate

#### Rule 2 — Customer Demand Pattern
**What is hidden:** Customer demand is deterministic but follows a step-change: 4 units/week for the first 4 weeks, then 8 units/week from week 5 onward. The exact week of change (4, 5, or 6) varies per episode. The agent sees demand only as it occurs (via `get_snapshot` showing the current week's demand, or via `place_orders` return).

**How it is discovered:** The agent observes `customer_demand` week by week. When demand jumps from 4 to 8, the agent sees the new value. The pattern requires at least 4-6 weeks to become clear — the agent must notice that demand has been 8 for multiple consecutive weeks, confirming it's a permanent shift rather than a one-off spike.

**Downstream consequences:** The step change is the trigger for the bullwhip effect. An agent who doesn't recognize the step as permanent may order cautiously at first (causing shortages), then over-order once backlog accumulates (causing inventory glut upstream that persists for weeks due to lead times). The Factory, furthest from demand, sees the most volatile order pattern.

#### Rule 3 — Factory Batch Ordering Constraint
**What is hidden:** The Factory's production orders must be in multiples of 4. This models production batch/lot-size constraints common in manufacturing (full production runs).

**How it is discovered:** The agent places a `factory_order` of, say, 5 or 7. The tool returns a message: `"Factory production orders must be in batches of 4 units. Your order of 5 has been rounded up to 8."` The order is automatically rounded UP to the next multiple of 4. The agent sees the rounded value in the return of `place_orders` under the Factory's `order_placed` field.

**Downstream consequences:** Batch rounding introduces an additional amplification mechanism. If the agent needs 10 units, they must order 12 (next multiple of 4). This extra 2 units of "phantom demand" propagates upstream... but Factory is the most upstream echelon. However, the Factory's accumulated inventory from over-ordering will eventually flow to the Distributor (2 weeks later), contributing to excess inventory downstream. The agent must learn to account for batch rounding when computing order quantities.

#### Rule 4 — Factory Capacity Constraint
**What is hidden:** The Factory can produce at most 12 units per week. This models finite production capacity.

**How it is discovered:** The agent places a `factory_order` of, say, 16 or 20. The tool returns a message: `"Factory production capacity is limited. Your order of 16 exceeds maximum. Order capped at 12."` The order is silently capped at 12. The agent can discover the capacity boundary by binary-searching order quantities: order 20 → capped to 12; order 14 → capped to 12; order 12 → accepted; order 13 → capped to 12. This reveals the maximum is 12.

**Downstream consequences:** Capacity constraints mean the Factory cannot immediately satisfy large Distributor orders. When Distributor increases its order after the demand step-change, Factory may only produce 12, forcing a backlog at Factory. This backlog ripples downstream 2 weeks later as Distributor receives fewer goods than expected, causing Distributor to order even more next time — a classic bullwhip amplification mechanism.

#### Rule 5 — Inventory Spoilage (Capacity Limit)
**What is hidden:** Each echelon's warehouse has a hidden capacity of 30 units. Any inventory above 30 at the end of a week is discarded as spoilage. This prevents the agent from simply stockpiling massive inventory to avoid backlogs.

**How it is discovered:** The agent accumulates inventory at an echelon beyond 30. When `place_orders` returns, the `events` list includes: `"Inventory capacity exceeded at wholesaler. 8 units discarded as spoilage."` The agent sees inventory drop to 30 (or below) and the spoilage event. By varying order quantities and observing the threshold at which spoilage triggers, the agent can infer the capacity limit.

**Downstream consequences:** Spoilage creates a hard upper bound on inventory. An agent who over-orders to avoid backlogs will trigger spoilage, wasting the excess and incurring holding costs on inventory that is then discarded. This forces strategic ordering: the agent must balance the risk of backlog against the risk of spoilage.

### 5.2 CONSTRAINTS

#### Constraint 1 — Cumulative Cost Budget (Hidden Threshold)
**What is hidden:** The `win_threshold` (the cumulative cost below which the agent must finish) is hidden. It is set per-episode within a range (~$1800–$2500). The agent does not know the exact number.

**How it is discovered:** The agent can call `declare_success` at any point after week 35. The first failure returns `"Cumulative cost ${X} exceeds the required threshold."` revealing that the threshold is below X. By improving strategy across multiple episodes, the agent can bracket the threshold. The `get_snapshot` and `get_history` tools let the agent compute running costs.

**Downstream consequences:** The hidden threshold prevents the agent from knowing "how good is good enough." This creates pressure to optimize continuously rather than satisficing. An agent that achieves moderate cost ($2500) might declare and fail, then must replay with a better strategy.

#### Constraint 2 — Call Limit (250 calls)
**What is hidden:** None — the call limit of 250 is visible in `PipelinePulseState.call_limit`. The constraint itself is explicit but it forces efficient exploration.

**How it is used:** The agent has 250 tool calls across all tools. Each `place_orders` call advances 1 week, so at minimum 35 calls are needed for the game. The remaining ~215 calls are for `get_snapshot`, `get_history`, `get_pipeline_graph`, and failed `declare_success` attempts. The agent must use history-reading calls efficiently rather than calling `get_snapshot` every week (though that's one obvious strategy).

#### Constraint 3 — Cumulative Backlog Effect Across Echelons
**What is hidden:** Backlog is cumulative and carries forward. The agent may not immediately realize that unfilled demand does not disappear — it accumulates.

**How it is discovered:** The agent observes that after a stockout week, the next week's `total_demand` for that echelon equals new orders PLUS previous backlog. The backlog field visible in `get_snapshot` shows the cumulative value. If the agent ignores backlog, it will compound.

**Downstream consequences:** A stockout at Retailer (backlog of 3 units) means next week Retailer must fill 8 + 3 = 11 units. This forces Retailer to order more from Wholesaler, who then must order more from Distributor, etc. The backlog propagation amplifies upstream.

## 6. Reference Data

### 6.1 Demand Pattern (from the canonical MIT Beer Game, source: MIT Beer Game Instructions — newpaltz.edu)
| Week Range | Customer Demand (units/week) |
|---|---|
| 1–4 | 4 |
| 5–35 | 8 |

The step-change week varies per episode (weeks 4–6), adding mild uncertainty. In some harder variants, demand steps from 4 to 8 in week 5, then has a small random noise component (±1 unit) added from week 8 onward.

### 6.2 Holding and Backlog Cost Rates (from canonical MIT Beer Game)
| Echelon | Holding Cost ($/unit/week) | Backlog Cost ($/unit/week) |
|---|---|---|
| Retailer | 1.00 | 2.00 |
| Wholesaler | 1.00 | 2.00 |
| Distributor | 1.00 | 2.00 |
| Factory | 1.00 | 2.00 |

### 6.3 Lead Times
| Link | Lead Time (weeks) |
|---|---|
| Wholesaler → Retailer | 2 |
| Distributor → Wholesaler | 2 |
| Factory → Distributor | 2 |
| Factory production | 2 |

### 6.4 Initial Conditions (from canonical MIT Beer Game)
| Echelon | Starting Inventory | Initial Pipeline (in transit) |
|---|---|---|
| Retailer | 12 | 4 units (2 weeks out), 4 units (1 week out) |
| Wholesaler | 12 | 4 units (2 wk), 4 units (1 wk) |
| Distributor | 12 | 4 units (2 wk), 4 units (1 wk) |
| Factory | 12 | 4 units (2 wk), 4 units (1 wk) in production pipeline |

### 6.5 Constraints Summary
| Constraint | Value | Applies To |
|---|---|---|
| Factory batch size | 4 (multiples only) | factory_order |
| Factory capacity | 12 units/week | factory_order |
| Inventory spoilage cap | 30 units | All echelons |
| Call limit | 250 | All tool calls |
| Win threshold | $1800–$2500 (per-episode random) | cumulative_cost |

### 6.6 Sample Week-by-Week Trace (optimal play, provided for testing)
| Week | Customer Demand | Retailer Order | Wholesaler Order | Distributor Order | Factory Order | Cumulative Cost |
|---|---|---|---|---|---|---|
| 1 | 4 | 4 | 4 | 4 | 4 | 48.0 |
| 2 | 4 | 4 | 4 | 4 | 4 | 96.0 |
| 3 | 4 | 4 | 4 | 4 | 4 | 144.0 |
| 4 | 4 | 4 | 4 | 4 | 4 | 192.0 |
| 5 | 8 | 8 | 4 | 4 | 4 | 248.0 |
| 6 | 8 | 8 | 8 | 4 | 4 | 312.0 |
| 7 | 8 | 8 | 8 | 8 | 4 | 384.0 |
| 8 | 8 | 8 | 8 | 8 | 8 | 464.0 |
| ... | ... | (stabilized at order=8 for all) | ... | ... | ... | ... |

*Note: This "textbook" optimal trace assumes perfect knowledge. Real agent play will deviate as the agent discovers parameters.*