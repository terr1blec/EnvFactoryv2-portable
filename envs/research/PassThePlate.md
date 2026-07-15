# PassThePlate — Restaurant Kitchen Expediter Simulation

## 1. Direction
Fills a domain gap (no hospitality/food-service environment exists) with a hidden-mechanics-rich world where the agent, acting as the expediter (expo), must discover station routing dependencies, cook proficiency matrices, fire-by-prep-time coordination, equipment degradation, and ingredient depletion constraints by routing dishes, assigning cooks, and managing timing during a dinner service.

## 2. Overview
PassThePlate simulates a dinner service at a busy American bistro. The agent is the **expediter (expo)** — the central coordinator who receives tickets from the dining room, routes each dish to the correct kitchen prep stations (Grill, Sauté, Fry, Cold Prep, Expo), assigns one of three cooks, decides when to fire items so they finish together, and monitors equipment condition, ingredient stock levels, and allergen cross-contamination. The service is divided into **rounds** (each ~5 simulated minutes). Tickets arrive in waves; each ticket contains one or more dishes for a table. The objective is to complete the full service (all waves) while maintaining a high average quality score (≥70/100) and avoiding critical failures (allergen incidents, ticket times exceeding the patience threshold, or the same ingredient being 86'd three or more times). The agent discovers hidden rules by trying different station routings, cook assignments, firing sequences, and maintenance schedules, observing quality scores, ticket completion times, and failure messages.

## 3. Entities

### 3.1 KitchenState
Purpose: Global simulation state.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `service_round` | integer | 0–15, starts 0 | Current round of the dinner service. Incremented by `advance_round`. |
| `is_active` | boolean | true | False after success, critical failure, or call limit (250). |
| `total_calls` | integer | 0–250 | Cumulative tool calls. |
| `quality_score_avg` | float | 0.0–100.0 | Rolling average quality score across all completed tickets. |
| `consecutive_good_rounds` | integer | 0–3 | Rounds where the average ticket quality ≥ 70. Win requires 3 consecutive at end of service. |
| `critical_failures` | list[string] | [] | Log of critical events (allergen incidents, ticket timeouts, triple-86). Episode ends if any entry added. |
| `total_tickets_completed` | integer | 0 | Number of tickets fully served. |
| `total_tickets_dropped` | integer | 0 | Tickets that timed out or were voided due to 86'd items. |
| `budget` | integer | 100 | Units for restocking ingredients and equipment repair. Reduced by restock and repair actions. |
| `last_round_summary` | dict | {} | Summary of the most recent round: tickets_in, tickets_completed, avg_quality, events. |

### 3.2 Station
Purpose: A physical prep station in the kitchen. Each station has equipment that degrades with use and carries a contamination flag.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `station_id` | string | 'grill', 'saute', 'fry', 'cold_prep', 'expo' | Unique station identifier. |
| `name` | string | e.g., 'Grill Station' | Display name. |
| `equipment_condition` | float | 1.0 (100%) | Condition of the station's primary equipment (e.g., grill surface, fryer oil, sauté range). Degrades by 0.02–0.10 per use depending on dish. At 0.0, equipment is broken and dishes made here get quality penalty of -30. |
| `contamination_flag` | string | null | Tracks what allergen group was last present on this station's surfaces: null, 'dairy', 'gluten', 'shellfish', 'peanut', 'soy'. Set when a dish containing that allergen is routed through. |
| `queue_depth` | integer | 0 | Number of dishes waiting to be cooked at this station. Updated by `fire_item`. |
| `is_clean` | boolean | true | False after contamination_flag is set and not yet cleaned via `clean_station`. |

### 3.3 Cook
Purpose: A kitchen staff member with hidden proficiency at each station and fatigue that builds.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `cook_id` | string | 'cook_01', 'cook_02', 'cook_03' | Unique identifier. |
| `name` | string | e.g., 'Chef Ana' | Display name. |
| `station_proficiency` | dict | e.g., `{grill: 4, saute: 2, fry: 3, cold_prep: 5, expo: 3}` | **Hidden.** Per-station skill (1–5). Affects prep speed (+10% speed per point above 3, -10% per point below) and quality (+5 quality per point). Never returned by any read operation. |
| `current_station` | string | null | Which station the cook is currently assigned to. |
| `fatigue` | float | 0.0–1.0 | Increases by 0.05 per dish cooked. At ≥0.8, cook works at 50% speed and quality is reduced by -15. Resets to 0.0 by `rest_cook`. |
| `is_resting` | boolean | false | True when the cook has been sent to rest via `rest_cook`. |
| `dishes_completed` | integer | 0 | Count of dishes this cook has completed. |

### 3.4 Dish
Purpose: A menu item with defined station routing, prep times, ingredients, and allergens.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `dish_id` | string | e.g., 'classic_burger' | Unique key from reference data. |
| `name` | string | e.g., 'Classic Burger' | Display name. |
| `required_stations` | list[string] | e.g., `['grill', 'expo']` | Ordered list of stations the dish must pass through. **Hidden**: the agent discovers this by trying routings and seeing failures. |
| `prep_time` | integer | minutes | Base cook time at its primary station. **Hidden**: the agent infers this from observing ticket completion. |
| `ingredients` | list[string] | e.g., `['beef_patty', 'bun', 'lettuce', 'tomato']` | Ingredients consumed when this dish is fired. |
| `allergens` | list[string] | e.g., `['gluten', 'dairy']` | Allergen groups this dish contains. Used for contamination tracking. |
| `complexity` | string | 'simple', 'moderate', 'complex' | Affects equipment degradation rate. Simple: -0.02, Moderate: -0.05, Complex: -0.10. |

### 3.5 Ticket
Purpose: An order from a table containing one or more dishes.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `ticket_id` | string | e.g., 'TICKET_001' | Unique identifier. |
| `table_id` | string | e.g., 'table_04' | Dining table number. |
| `dishes` | list[dict] | `[{dish_id, modifier_notes}]` | Ordered dishes on this ticket. |
| `seated_round` | integer | | The round when this ticket arrived. |
| `fired_round` | integer | null | The round when `fire_ticket` was called. |
| `completion_round` | integer | null | The round when all dishes reached expo and `serve_ticket` was called. |
| `patience_threshold` | integer | 30–60 (random per ticket) | **Hidden.** Maximum rounds (simulated minutes) the table will wait before complaining. If completion_round - seated_round > patience_threshold, the ticket is dropped as a timeout. |
| `quality_score` | float | null | Computed on completion from: station routing correctness, cook proficiency match, timing coordination, equipment condition, ingredient freshness, contamination status. Range 0–100. |
| `has_allergen_alert` | boolean | false | True if a customer flagged an allergy on this ticket. If contamination detected, triggers critical failure. |
| `status` | string | 'pending' | 'pending' → 'fired' → 'in_progress' → 'ready' → 'served' or 'failed' |

### 3.6 Ingredient
Purpose: Tracks stock levels for each ingredient, with hidden par levels.
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `ingredient_id` | string | e.g., 'beef_patty' | Unique key from reference data. |
| `name` | string | e.g., 'Beef Patty (8 oz)' | Display name. |
| `current_stock` | integer | 20–40 (varies per ingredient at start) | Current units in inventory. |
| `par_level` | integer | 8–15 (hidden per ingredient) | **Hidden.** Minimum stock the agent should maintain. When current_stock drops below par_level, the next order for a dish using this ingredient triggers an 86 warning. At stock = 0, dish becomes unavailable. |
| `restock_cost` | integer | 3–8 (per unit) | Budget cost per unit to restock. |
| `perishable` | boolean | true/false | If true, stock that sits unused for 10+ rounds spoils (quality penalty if used). |

### 3.7 Equipment (per-station tracking)
Purpose: Track per-station equipment condition and temperature recovery, inspired by real commercial kitchen maintenance practices (see research on fryer recovery time ~145 seconds, walk-in cooler maintenance, and grill temperature management).
| Field | Type | Constraints / Default | Description |
|-------|------|----------------------|-------------|
| `station_id` | string | FK to Station | Which station's equipment. |
| `condition` | float | 1.0 | Degrades via use. Affects quality. |
| `needs_maintenance` | boolean | false | True when condition < 0.3. Repairs cost budget. |
| `temperature_ok` | boolean | true | Grill/fryer temperature recovery. After 4+ consecutive uses without a rest round, this becomes false and adds +50% to cook time and -15 quality penalty. Resets to true after a round with no dishes assigned to this station. |

## 4. Tools

### 4.1 `view_menu`
Returns the full list of dishes with their names and ingredient lists. Does NOT reveal required_stations, prep_time, or allergens. Always succeeds, no side effects.
**Parameters**: None.
**Returns**: List of `{dish_id, name, ingredients, complexity}`.

### 4.2 `view_tickets`
Returns all active (pending + fired + in_progress) tickets with their dishes, table_id, status, and elapsed rounds since seated. Does NOT reveal patience_threshold. No side effects.
**Parameters**: None.
**Returns**: List of ticket summaries.

### 4.3 `view_stations`
Returns snapshot of all stations: equipment_condition (as a qualitative band: 'excellent' >0.8, 'good' 0.6–0.8, 'fair' 0.4–0.6, 'poor' 0.2–0.4, 'broken' <0.2), queue_depth, is_clean, needs_maintenance, temperature_ok. Does NOT reveal contamination_flag.
**Parameters**: None.
**Returns**: List of station summaries.

### 4.4 `view_cooks`
Returns list of cooks with cook_id, name, current_station, fatigue (qualitative: 'low' <0.3, 'moderate' 0.3–0.6, 'high' 0.6–0.8, 'exhausted' >=0.8), is_resting, dishes_completed. Does NOT reveal station_proficiency.
**Parameters**: None.
**Returns**: List of cook summaries.

### 4.5 `view_inventory`
Returns current stock levels for all ingredients as qualitative bands ('full' >80% of starting, 'adequate' 50–80%, 'running_low' 25–50%, 'low' 1–25%, 'empty' =0). Does NOT reveal exact numbers or par_level.
**Parameters**: None.
**Returns**: Dict of ingredient_id → stock_band.

### 4.6 `fire_item`
Fires a single dish from a ticket to a specific station, assigning a specific cook. This is how the agent routes dishes through the kitchen.
**Parameters**:
- `ticket_id` (string): The ticket containing the dish.
- `dish_id` (string): The dish to fire.
- `station_id` (string): Station to send this dish to first.
- `cook_id` (string): Cook to assign.

**Behavior**: Checks that the dish exists on the ticket and ticket status is 'pending' or 'fired'. Checks that the station exists and is not broken (equipment_condition > 0). Checks that the cook exists, is not already assigned, and is not resting. If the station is the first required station for this dish (unknown to agent), begins preparation: consumes ingredients from stock, adds to station's queue_depth, sets cook's current_station, marks dish as in_progress on the ticket. If the station is NOT a valid station for this dish at this stage (dish hasn't been through earlier required stations yet), returns: "Dish cannot be prepared at [station] — it has not completed prior preparation steps." and state is unchanged.**If the station IS valid but is NOT the correct first station in the required_stations order, the dish's quality receives a hidden -10 penalty (since it's being routed inefficiently).** If ingredients are depleted for any ingredient in the dish, returns: "Cannot fire [dish] — [ingredient] is 86'd." and state unchanged. If the cook's fatigue >= 0.8, warns: "Cook is exhausted — quality will suffer." but allows the action.
**Returns**: `{ticket_id, dish_id, station_id, cook_id, status, ingredient_warning (if any), fatigue_warning (if any)}`.

### 4.7 `fire_ticket`
Fires ALL dishes on a ticket at once, routing each to what the agent specifies. This simulates calling the ticket to the kitchen.
**Parameters**:
- `ticket_id` (string): The ticket to fire.
- `assignments` (list of dict): Each with `{dish_id, station_id, cook_id}` for each dish.

**Behavior**: Validates each assignment individually using the same logic as `fire_item`. If any assignment fails, the entire ticket fire fails (atomic) and returns the first error encountered. If all pass, fires all dishes, sets ticket status to 'fired', records fired_round. Consumes ingredients for all dishes atomically.
**Returns**: `{ticket_id, status: 'fired', fired_round, assignments: [...each result...]}`.
**Fails** if preconditions not met (same as fire_item failures).

### 4.8 `advance_round`
Advances the simulation by one service round (~5 simulated minutes). This triggers: each station processes its queue (dishes move toward completion based on assigned cook's proficiency-modified prep time); equipment condition degrades per dish processed; fatigue increases per dish processed; temperature_ok check runs; contamination remains until cleaned; ticket completion is computed (when all dishes for a ticket have passed through all their required stations, the ticket is marked 'ready'); quality scores are computed for completed tickets; patience thresholds are checked against elapsed rounds; ingredient spoilage is checked; station queues decrement. Then new tickets may arrive (random 1–3 per wave, schedule defined by current round).
**Parameters**: None.
**Returns**: `{new_round, tickets_completed: [...{ticket_id, quality_score, completion_round, timeouts: []}...], tickets_arrived: [...ticket_ids...], events: [descriptive strings about what happened], equipment_changes: [...], fatigue_warnings: [...], 86_events: [...], avg_quality, is_active}`.
**Fails** if is_active is False: "Service has ended."

### 4.9 `assign_cook`
Assigns a cook to a station for the current round (or reassigns). Useful for moving cooks between stations between rounds.
**Parameters**:
- `cook_id` (string): Cook to assign.
- `station_id` (string): Station to assign cook to (null to unassign).

**Behavior**: Updates cook's current_station. If the cook was previously assigned to a different station, the switch happens at the start of the next round. Returns confirmation.
**Fails** if cook is resting (must call end_rest first), or station is broken.

### 4.10 `rest_cook`
Sends a cook to rest, resetting fatigue over time. Cook must be unassigned (not currently working a station).
**Parameters**:
- `cook_id` (string): Cook to rest.

**Behavior**: Sets is_resting = true. Each subsequent advance_round reduces fatigue by 0.2 per round until 0. Cook cannot be assigned to a station while resting. Returns confirmation.
**Fails** if cook is already resting, or if cook is currently assigned to a station.

### 4.11 `end_rest`
Brings a resting cook back to active duty.
**Parameters**:
- `cook_id` (string): Cook to recall.

**Behavior**: Sets is_resting = false. Cook becomes available for assignment next round. Returns confirmation.
**Fails** if cook is not resting.

### 4.12 `clean_station`
Cleans a station's surfaces, resetting contamination_flag to null and is_clean to true.
**Parameters**:
- `station_id` (string): Station to clean.

**Behavior**: The station's queue must be empty (no dishes in progress). Resets contamination_flag to null and is_clean to true. Takes one round to complete (cleaning finishes at end of next advance_round). During that round, the station cannot accept new dishes. Returns `{station_id, status: 'cleaning', estimated_completion_round}`.
**Fails** if station queue is not empty: "Cannot clean — station has dishes in progress."

### 4.13 `restock_ingredient`
Orders more of an ingredient, spending budget.
**Parameters**:
- `ingredient_id` (string): Ingredient to restock.
- `units` (integer): Number of units to order (1–20).

**Behavior**: Checks budget >= units * restock_cost. Deducts cost. Adds units to current_stock. The order arrives immediately (within the round). Returns `{ingredient_id, new_stock, cost, budget_remaining}`.
**Fails** if insufficient budget: "Insufficient budget. Need [cost] but only have [budget]." If ingredient_id unknown: "Unknown ingredient."

### 4.14 `repair_equipment`
Repairs a station's equipment, restoring condition.
**Parameters**:
- `station_id` (string): Station whose equipment to repair.

**Behavior**: Checks station queue is empty. Costs 20 budget. Restores equipment_condition to 1.0. Returns confirmation.
**Fails** if queue not empty: "Cannot repair — station has dishes in progress." If budget insufficient: "Insufficient budget."

### 4.15 `serve_ticket`
Completes a ticket that has all dishes marked 'ready' at the expo station. Finalizes quality score and checks for allergen incidents.
**Parameters**:
- `ticket_id` (string): The ticket to serve.

**Behavior**: Checks that all dishes on the ticket have completed their station routing (passed through all required_stations and are at expo). Computes final quality_score from: average station routing efficiency (no wrong stations), cook proficiency suitability, timing coordination (whether dishes finished within 2 rounds of each other), equipment condition at each station used, contamination checks (if has_allergen_alert and contamination detected on any station used → critical failure), ingredient freshness. Sets ticket status to 'served'. Returns `{ticket_id, quality_score, table_id, allergen_incident (bool)}`.
**Fails** if ticket not ready: "Ticket [id] is not ready — dishes still in progress at: [stations]." If allergen incident detected: returns the quality score but also adds a critical_failure entry ending the episode if has_allergen_alert was true.

### 4.16 `inspect_ticket`
Returns detailed information about a specific ticket without advancing time.
**Parameters**:
- `ticket_id` (string): Ticket to inspect.

**Behavior**: Returns the full ticket state: dishes with their current station, cook assigned, status per dish, elapsed rounds, and any warnings. Does NOT reveal patience_threshold, quality_score, or required_stations.
**Fails** if ticket_id not found.

### 4.17 `read_quality_history`
Returns a log of completed tickets with their quality scores and any events (timing notes, equipment warnings, contamination flags).
**Parameters**: None.
**Returns**: List of `{ticket_id, quality_score, table_id, completion_round, notes}`.

### 4.18 `declare_success`
Ends the episode with a win.
**Parameters**: None.
**Behavior**: Checks that service_round >= 15 (service complete), consecutive_good_rounds >= 3, no critical_failures, and quality_score_avg >= 70. If all met, sets is_active = false and returns success. Otherwise returns explanation of what's missing.

## 5. Hidden Mechanics

### 5.1 Rules

**Rule 1 — Station Dependency Ordering (Dish Routing)**

*What is hidden:* Each dish has a specific ordered list of stations it must pass through (required_stations), e.g., Chicken Parmesan goes through `['fry', 'saute', 'expo']`. The agent does not know the order or which stations are needed. Routing a dish to the wrong station at the wrong time yields a vague failure.

*How it is discovered:* The agent fires a dish to a station (e.g., sends Chicken Parmesan directly to 'expo'). The response is: "Dish cannot be prepared at expo — it has not completed prior preparation steps." The agent then tries 'grill' and gets the same message. Then tries 'fry' and it works. After fry completes, the agent tries 'expo' again — this time it works. By systematically testing stations, the agent maps the dependency chain. The agent can also observe that dishes routed suboptimally (sent to a correct station but not the *next* correct one) complete but with a hidden -10 quality penalty, visible only when the ticket is served and the quality score is lower than expected.

*Downstream consequence:* Incorrect routing wastes rounds (the dish sits at a station that can't process it) and erodes quality. This compounds when multiple dishes on the same ticket have different routings — the agent must manage parallel workflows across stations. On a busy ticket with 3–4 dishes, routing errors cascade: dishes pile up at wrong stations while the correct stations sit idle, the ticket's elapsed rounds climb toward the hidden patience_threshold, and by the time the agent figures out the correct routing, the table may have timed out.

**Rule 2 — Fire-by-Prep-Time Coordination**

*What is hidden:* Each dish has a hidden `prep_time` (base cook time in rounds). When a ticket contains dishes with different prep times (e.g., steak takes 4 rounds, fries take 2 rounds), firing them all at the same round means the faster dish sits under the heat lamp at expo losing quality while waiting for the slower dish. The agent must stagger firing — fire the longer-prep dish first, then fire the shorter-prep dish later so both finish together.

*How it is discovered:* The agent fires a ticket with a steak (4 rounds) and fries (2 rounds) in the same round. After advancing 2 rounds, the fries reach expo and wait. After 2 more rounds the steak arrives. When the agent serves the ticket, the quality score is lower than expected (e.g., 65 instead of 85), and the notes say: "Fries were cold — sat at pass for 2 rounds waiting for steak." By experimenting with staggered firing (fire steak, wait 2 rounds, fire fries), the agent discovers that dishes finish closer together and quality improves. Inferring exact prep times requires multiple trials: fire dish A alone, note completion round; fire dish B alone, note completion round; then compute delay.

*Downstream consequence:* Poor timing coordination on a multi-dish ticket directly damages quality. On tickets with 3+ dishes spanning 3+ stations, the agent must coordinate across stations simultaneously. A ticket with a 5-round dish (grill), a 3-round dish (saute), and a 1-round dish (cold prep) requires the agent to fire the grill dish first, wait 2 rounds then fire the saute dish, wait 2 more rounds then fire the cold prep dish. If the agent fires all at once, the cold dish waits 4 rounds at expo and arrives wilted, losing ~20 quality points.

**Rule 3 — Cook-Station Proficiency Matrix**

*What is hidden:* Each cook has a hidden 1–5 proficiency rating at each station. Cook Ana might be 5/5 at cold prep but 2/5 at grill. Cook Ben might be 4/5 at grill but 1/5 at sauté. Proficiency affects both speed (+10% per point above 3, -10% per point below 3) and quality (+5 quality points per proficiency point).

*How it is discovered:* The agent assigns Cook Ana to grill and fires a burger. It takes 4 rounds to complete. Later, Cook Ana is tired, so the agent assigns Cook Ben to grill and fires another burger. It takes 3 rounds. The agent then assigns Cook Ana to cold prep and fires a salad — it takes 2 rounds (faster than average). By systematically assigning each cook to each station with the same dish and recording completion times, the agent can infer the proficiency matrix: faster = higher proficiency. The agent must isolate the test by controlling for fatigue (resting cooks between tests) and equipment condition.

*Downstream consequence:* Putting a low-proficiency cook on a key station slows down the entire ticket and reduces quality. During a rush when multiple stations are active simultaneously, the agent must allocate the 3 cooks to stations optimally — putting the grill-specialist on grill, the cold-prep specialist on salads, and the generalist on the remaining station. Misallocation causes a bottleneck at the understaffed station while the overstaffed station sits idle. A cook with 2/5 at a station takes 20% longer per dish, which means 2 cooks on the wrong stations can delay an entire 4-dish ticket by 3–4 rounds.

**Rule 4 — Temperature Recovery (Equipment Rest)**

*What is hidden:* Each station's `temperature_ok` flag silently flips to false after 4+ consecutive rounds of use without a rest round (a round where no dishes are assigned to that station). When false, all dishes at that station cook +50% longer and get -15 quality.

*How it is discovered:* The agent runs the grill station continuously for 5 rounds. On round 5, the burger takes noticeably longer (6 rounds instead of 4). The agent checks `view_stations` and sees grill's temperature is no longer OK. If the agent then assigns no dishes to grill for one round, temperature recovers (resets to OK). The agent learns that stations need occasional rest rounds between heavy use.

*Downstream consequence:* During a busy service with consecutive waves of tickets, the agent must decide whether to rest a station (delaying dishes that need it) or push through with penalties. On a ticket with 4 grill items, running the grill for 4+ consecutive rounds means the last items suffer. The agent should either stagger grill items across rounds (fire some later) or give the grill a rest round mid-service by routing non-grill dishes first.

### 5.2 Constraints

**Constraint 1 — Equipment Degradation Budget**

*What is hidden:* Each station's `equipment_condition` starts at 1.0 (100%) and degrades by 0.02–0.10 per dish processed (based on dish complexity). Degradation is cumulative across the entire service and cannot be reversed except by `repair_equipment` which costs 20 budget per repair. The agent has a limited budget of 100 for the entire service.

*How it is discovered:* After processing ~10 burgers (each 'simple', -0.02), the grill condition drops to 0.8. The quality of grill items starts dropping (each point of condition below 1.0 reduces quality by ~0.5 points). At 0.5 condition, a burger that scored 85 now scores 60. By inspecting stations and cross-referencing quality loss per dish, the agent infers that each dish degrades equipment and lower condition hurts quality.

*Downstream consequence:* The agent faces a budget tradeoff: spend 20 on repair (leaving only 80 for restocking ingredients) or accept degrading quality. Since ingredients also need restocking (each unit costs 3–8 budget), over-repairing early leaves insufficient budget for ingredients later, causing 86 events. The agent must decide which stations to repair (probably the most-used one) and which to let degrade, and must also choose between spending on repair vs. restocking ingredients.

**Constraint 2 — Ingredient Depletion and 86 Chain**

*What is hidden:* Each ingredient has a hidden `par_level` (minimum desired stock, 8–15 units). When stock drops below par, the next attempt to fire a dish using that ingredient triggers a warning but still works. When stock hits 0, the dish becomes unavailable (86'd). Different dishes share ingredients (e.g., both "Classic Burger" and "Bacon Cheeseburger" use 'beef_patty' and 'bun'), so depleting one ingredient can 86 multiple menu items. If 3 different tickets are affected by 86's of the same ingredient, that's a critical failure.

*How it is discovered:* After serving several burgers, the agent tries to fire another burger and gets: "Cannot fire Classic Burger — beef_patty is 86'd." The agent checks `view_inventory` and sees beef_patty is 'empty'. The agent realizes ingredients are finite and must be monitored. By observing how many burgers can be made before depletion, the agent can infer starting stock (~20) and plan restocking. The agent discovers par_level by noticing that `view_inventory` shows 'running_low' while there's still stock — the system is warning that stock is below the hidden par.

*Downstream consequence:* If the agent ignores inventory, popular dishes disappear mid-service, forcing the agent to either 86 items (angering customers) or spend budget on emergency restocks. Since budget is shared with equipment repair, spending on restocks means less for repairs, creating a cascading tradeoff. A chain reaction: burger sells out → customers order chicken sandwich instead → chicken runs out → only salads left → salad ingredients run out. Each 86 adds to the 86_event count; hitting 3 on the same ingredient triggers critical failure.

**Constraint 3 — Allergen Cross-Contamination**

*What is hidden:* Each station silently tracks a `contamination_flag`. When a dish containing an allergen (e.g., gluten in a burger bun) passes through a station, the flag is set. If a subsequent dish for a different table (especially one flagged `has_allergen_alert`) passes through the same station without cleaning, cross-contamination occurs. The flag persists until `clean_station` is called.

*How it is discovered:* The agent routes a gluten-containing dish (burger with bun) through the grill. Later, a ticket with `has_allergen_alert: true` (customer with celiac orders a bunless burger) is routed through the same grill without cleaning. When served, the quality report includes: "ALLERGEN INCIDENT — Cross-contamination detected. Customer reported reaction." This adds a critical_failure entry and ends the episode. The agent now knows that contamination persists between dishes and must be cleaned. By checking `view_stations`, the agent sees is_clean: false after a contaminated dish passes through.

*Downstream consequence:* The agent must track which dishes contain allergens (discoverable from a dish's ingredients, but not explicitly labeled as allergens) and maintain clean stations. Cleaning a station costs a round of downtime (cannot accept dishes). During a busy service, the agent must decide whether to clean between every allergen transition (losing time) or risk contamination. A single missed cleaning on an allergen-alert ticket = episode failure. This creates a high-stakes constraint where the agent must read ingredient lists carefully, plan station routing to avoid contamination, and budget cleaning rounds into the service timeline.

## 6. Reference Data

### 6.1 Menu (Dishes)

| dish_id | name | required_stations | prep_time (rounds) | ingredients | allergens | complexity |
|---------|------|-------------------|---------------------|-------------|-----------|------------|
| classic_burger | Classic Burger | ['grill', 'expo'] | 3 | beef_patty, bun, lettuce, tomato | gluten, dairy | simple |
| bacon_cheeseburger | Bacon Cheeseburger | ['grill', 'expo'] | 4 | beef_patty, bun, bacon, cheddar, lettuce | gluten, dairy | moderate |
| ribeye_steak | Ribeye Steak | ['grill', 'expo'] | 4 | ribeye, butter, rosemary | dairy | simple |
| steak_frites | Steak & Frites | ['grill', 'fry', 'expo'] | 4 (grill) + 2 (fry) | ribeye, fries, butter, rosemary | dairy | complex |
| grilled_chicken_salad | Grilled Chicken Caesar | ['grill', 'cold_prep', 'expo'] | 3 (grill) + 1 (cold) | chicken_breast, romaine, parmesan, croutons, caesar_dressing | dairy, gluten, egg | moderate |
| fish_and_chips | Fish & Chips | ['fry', 'expo'] | 3 | cod, fries, batter, tartar_sauce | fish, gluten, egg | moderate |
| spaghetti_bolognese | Spaghetti Bolognese | ['saute', 'expo'] | 4 | pasta, ground_beef, tomato_sauce, parmesan | gluten, dairy | moderate |
| salmon_filet | Seared Salmon | ['saute', 'expo'] | 3 | salmon, butter, lemon, asparagus | fish, dairy | simple |
| house_salad | House Salad | ['cold_prep', 'expo'] | 1 | mixed_greens, tomato, cucumber, vinaigrette | none | simple |
| french_onion_soup | French Onion Soup | ['saute', 'expo'] | 5 | onions, beef_broth, gruyere, bread | dairy, gluten | moderate |
| fried_chicken | Fried Chicken | ['fry', 'expo'] | 4 | chicken_thigh, flour, buttermilk, seasoning | gluten, egg, dairy | moderate |
| veggie_burger | Veggie Burger | ['grill', 'expo'] | 3 | veggie_patty, bun, lettuce, tomato, avocado | gluten, soy | moderate |
| mac_and_cheese | Mac & Cheese | ['saute', 'expo'] | 3 | pasta, cheddar, milk, butter, breadcrumbs | gluten, dairy | simple |
| lava_cake | Chocolate Lava Cake | ['cold_prep', 'expo'] | 2 | chocolate, butter, eggs, flour, sugar | dairy, egg, gluten | simple |
| caesar_side | Caesar Side Salad | ['cold_prep', 'expo'] | 1 | romaine, parmesan, croutons, caesar_dressing | dairy, gluten, egg | simple |

### 6.2 Cooks

| cook_id | name | station_proficiency (hidden) |
|---------|------|------------------------------|
| cook_01 | Chef Ana | grill: 5, saute: 2, fry: 3, cold_prep: 4, expo: 3 |
| cook_02 | Chef Ben | grill: 3, saute: 4, fry: 5, cold_prep: 2, expo: 3 |
| cook_03 | Chef Carla | grill: 2, saute: 5, fry: 2, cold_prep: 5, expo: 4 |

### 6.3 Ingredients

| ingredient_id | name | starting_stock | par_level (hidden) | restock_cost | perishable |
|---------------|------|----------------|---------------------|--------------|------------|
| beef_patty | Beef Patty (8 oz) | 20 | 10 | 5 | true |
| bun | Brioche Bun | 25 | 12 | 2 | true |
| lettuce | Iceberg Lettuce | 30 | 15 | 1 | true |
| tomato | Roma Tomato | 25 | 12 | 2 | true |
| bacon | Applewood Smoked Bacon | 20 | 8 | 4 | true |
| cheddar | Cheddar Cheese | 20 | 10 | 3 | true |
| ribeye | Ribeye Steak (10 oz) | 15 | 6 | 8 | true |
| butter | Unsalted Butter | 30 | 10 | 1 | true |
| rosemary | Fresh Rosemary | 15 | 5 | 1 | true |
| fries | French Fries | 40 | 20 | 2 | false |
| chicken_breast | Chicken Breast | 20 | 10 | 4 | true |
| romaine | Romaine Lettuce | 25 | 12 | 1 | true |
| parmesan | Parmesan Cheese | 15 | 8 | 3 | true |
| croutons | Croutons | 20 | 10 | 1 | false |
| caesar_dressing | Caesar Dressing | 15 | 8 | 2 | true |
| cod | Atlantic Cod (8 oz) | 12 | 5 | 7 | true |
| batter | Beer Batter Mix | 20 | 10 | 1 | false |
| tartar_sauce | Tartar Sauce | 15 | 8 | 2 | true |
| pasta | Tagliatelle Pasta | 20 | 10 | 2 | false |
| ground_beef | Ground Beef | 20 | 10 | 4 | true |
| tomato_sauce | Tomato Sauce | 15 | 8 | 2 | false |
| salmon | Atlantic Salmon (8 oz) | 12 | 5 | 7 | true |
| lemon | Fresh Lemon | 20 | 10 | 1 | true |
| asparagus | Asparagus | 15 | 8 | 3 | true |
| mixed_greens | Mixed Greens | 25 | 12 | 1 | true |
| cucumber | English Cucumber | 20 | 10 | 1 | true |
| vinaigrette | Balsamic Vinaigrette | 15 | 8 | 2 | true |
| onions | Yellow Onion | 25 | 12 | 1 | true |
| beef_broth | Beef Broth | 15 | 8 | 2 | false |
| gruyere | Gruyère Cheese | 12 | 6 | 5 | true |
| bread | French Bread | 20 | 10 | 1 | true |
| chicken_thigh | Chicken Thigh | 20 | 10 | 3 | true |
| flour | All-Purpose Flour | 30 | 15 | 1 | false |
| buttermilk | Buttermilk | 15 | 8 | 2 | true |
| seasoning | House Seasoning | 25 | 10 | 1 | false |
| veggie_patty | Veggie Patty | 15 | 8 | 4 | true |
| avocado | Avocado | 15 | 8 | 3 | true |
| chocolate | Dark Chocolate (70%) | 10 | 5 | 4 | false |
| eggs | Eggs | 20 | 10 | 2 | true |
| sugar | White Sugar | 30 | 15 | 1 | false |
| milk | Whole Milk | 20 | 10 | 2 | true |
| breadcrumbs | Panko Breadcrumbs | 15 | 8 | 1 | false |
| soy | Soy Sauce | 10 | 5 | 2 | false |

### 6.4 Ticket Waves (Service Schedule)

The dinner service runs for ~15 rounds. Tickets arrive in waves:

| round | tickets_arriving | description |
|-------|-----------------|-------------|
| 1 | 2 | Early birds — smaller tables |
| 3 | 3 | First dinner rush |
| 5 | 2 | Continued seating |
| 7 | 3 | Peak dinner rush |
| 9 | 2 | Late peak |
| 11 | 2 | Winding down |
| 13 | 1 | Final seating |
| 15 | 0 | Last call (service over) |

Each ticket has 1–4 dishes, a random patience_threshold (30–60 rounds simulated, but since each round is ~5 min, this is 6–12 rounds of real time — the agent must track elapsed rounds per ticket via `inspect_ticket`). About 1 in 4 tickets has `has_allergen_alert: true`.