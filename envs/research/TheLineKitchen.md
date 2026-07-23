# TheLineKitchen

## 1. Direction

A restaurant kitchen management environment where the assistant acts as Executive Chef running dinner service, discovering hidden equipment calibration drift, carryover cooking effects, ingredient flavor compatibility networks, mise en place spoilage rates, and station capacity bottlenecks — a business/hospitality domain environment with hidden multi-call mechanics that reward systematic experimentation.

## 2. Overview

TheLineKitchen places the assistant in control of a professional kitchen during a dinner service. The kitchen has four stations (Grill, Sauté, Fry, Cold Prep), each with its own equipment and mise en place. A menu of 8 recipes draws from 20 ingredients. Orders arrive as tickets from the dining room, each listing items and courses. The assistant must prep ingredients (creating mise en place batches with hidden freshness counters), calibrate and monitor equipment (each piece has hidden per-zone temperature offsets that drift with use), cook items using the right techniques (with hidden carryover cooking — food continues to cook after removal), and assemble plates. Each dish receives a quality score based on ingredient freshness, equipment accuracy, cooking precision, and flavor compatibility between paired ingredients (grounded in the real-world food pairing hypothesis; shared flavor compounds between ingredients give synergy bonuses). The assistant discovers these hidden mechanics through trial and error, observing how each decision affects the quality score and customer satisfaction.

## 3. Entities

### Kitchen

| Field | Type | Default | Description |
|---|---|---|---|
| `kitchen_id` | string | `"TheLineKitchen"` | Fixed identifier. |
| `phase` | string | `"prep"` | Current phase: `"prep"`, `"service"`, or `"closed"`. Advances from prep to service when service begins and to closed when service ends. |
| `tick` | integer | 0 | Discrete time counter. Incremented by `advance_time()`. 1 tick ≈ 2 minutes of kitchen time. Max 60 ticks per service. |
| `reputation` | float | 100.0 | Running reputation score (0–100). Starts at 100, declines with low-quality plates, long wait times, or order errors. Influences ticket complexity in future runs. Visible only as a qualitative band (`"excellent"` 85+, `"good"` 70–84, `"fair"` 50–69, `"poor"` 30–49, `"critical"` <30) via `get_kitchen_status()`. |
| `service_tickets_handled` | integer | 0 | Count of tickets fully served. |
| `total_quality_score` | float | 0.0 | Sum of all dish quality scores across the service. |
| `ticket_queue` | list | [] | List of `OrderTicket` IDs, ordered by arrival. New tickets added by `advance_time()` during service. |
| `active_tickets` | list | [] | Tickets currently being worked on (fired but not fully served). |
| `completed_tickets` | list | [] | Tickets fully served. |
| `cook_skill` | integer | 3 | Overall kitchen crew skill level (1–5). Affects base prep speed and cook precision. Fixed per session. |
| `notes` | list | [] | Free-text notes recorded by the assistant. Not interpreted by any tool. |

### Station

| Field | Type | Default | Description |
|---|---|---|---|
| `station_id` | string | — | `"grill"`, `"saute"`, `"fry"`, or `"cold_prep"`. |
| `equipment` | Equipment | — | The Equipment object at this station. |
| `mise_en_place` | list | [] | List of `MiseEnPlace` objects (prepped ingredient batches) currently at this station. |
| `current_load` | integer | 0 | Number of items currently being cooked at this station. |
| `max_capacity` | integer | varies | Maximum concurrent items this station can handle. HIDDEN: `"grill"`: 3, `"saute"`: 4, `"fry"`: 2, `"cold_prep"`: 3. If `current_load` exceeds `max_capacity`, all in-progress items at this station have their cook time extended by +1 tick per overloaded unit per tick. |
| `active_items` | list | [] | List of `{item_name, recipe_name, start_tick, target_temp, current_temp}` dicts representing items being cooked. |

### Equipment

| Field | Type | Default | Description |
|---|---|---|---|
| `equip_id` | string | — | e.g., `"grill_range"`, `"saute_range"`, `"deep_fryer"`, `"prep_table"`. |
| `station` | string | — | Station this equipment belongs to. |
| `type` | string | — | `"range"`, `"grill"`, `"fryer"`, `"flat_top"`, or `"cold_table"`. |
| `heat_zones` | dict | — | Number and names of heating zones vary by equipment. Grill Range: `{"left", "center", "right"}`. Sauté Range: `{"burner_1", "burner_2", "burner_3", "burner_4"}`. Deep Fryer: `{"vat_1", "vat_2"}`. Cold Prep: `{"surface"}` (no heat). Each zone has: |
| | | | – `set_temp` (float): temperature set by the assistant. |
| | | | – `actual_temp` (float, HIDDEN): the real temperature the zone runs at. Computed as `set_temp + calibration_offset`. |
| | | | – `calibration_offset` (float, HIDDEN): per-zone offset (-50 to +50°F). Drifts +/‑1°F every 10 ticks of use. |
| | | | – `temp_stability` (float, HIDDEN 0.0–1.0): how tightly the zone holds actual_temp. At 1.0, actual_temp stays within 2°F of target. At 0.5, it oscillates within 15°F. Degrades with use. |
| `usage_counter` | integer | 0 | Total ticks this equipment has been actively used. |
| `needs_maintenance` | bool | false | HIDDEN. Becomes true when `usage_counter` exceeds a hidden threshold (varies per equipment: 40–60 ticks). When true, `calibration_offset` doubles and `temp_stability` halves. |
| `oil_quality` | float | 1.0 | HIDDEN. Only relevant for `"fryer"`. Starts at 1.0 (pristine). Decreases by 0.05 per batch fried. When below 0.5, fried food quality is penalized. When below 0.2, oil is acrid and produces a strong quality penalty. Visible only via `get_oil_quality()` which returns qualitative bands. |

### Ingredient

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | string | — | e.g., `"ribeye_steak"`, `"mixed_greens"`, `"potatoes"`. |
| `category` | string | — | `"protein"`, `"vegetable"`, `"dairy"`, `"grain"`, `"spice"`, `"sauce"`, `"oil"`. |
| `base_freshness_decay` | float | — | HIDDEN. How many quality points this ingredient loses per tick when prepped as mise en place. Range 0.5 (root veg) to 5.0 (leafy greens). |
| `storage` | string | — | `"dry"`, `"cold"`, `"frozen"`. |
| `flavor_compounds` | list | — | HIDDEN. List of flavor compound IDs (strings like `"FC001"`, `"FC002"`, etc.) that this ingredient contains. Based on real food pairing research (shared compounds → synergy). Never directly revealed. |
| `size_class` | string | — | HIDDEN. `"small"`, `"medium"`, `"large"`. Determines carryover cooking magnitude (larger = more carryover, grounded in real physics where larger objects have lower surface-to-volume ratio and retain more heat). |
| `target_doneness_temp` | dict | — | HIDDEN. Maps doneness levels (`"rare"`, `"medium_rare"`, `"medium"`, `"well"`) to target internal temperatures in °F. Only relevant for proteins. |
| `visible_description` | string | — | Qualitative description (e.g., "A thick-cut, well-marbled ribeye steak"). Visible via `inspect_ingredient()`. |

### MiseEnPlace

| Field | Type | Default | Description |
|---|---|---|---|
| `batch_id` | string | — | Auto-generated UUID. |
| `ingredient_name` | string | — | Name of the ingredient this batch was made from. |
| `quantity` | float | — | Units available (0.1–10.0). |
| `prep_tick` | integer | — | Kitchen tick when this batch was prepped. |
| `freshness` | float | 1.0 | HIDDEN. Starts at 1.0. Decreases each tick by `ingredient.base_freshness_decay * 0.01`. When below 0.3, quality penalty applies. When below 0.1, ingredient is spoiled (cannot be used; returns "spoiled" if attempted). |
| `storage_condition` | string | — | `"station"` (at room temp, decay rate × 2) or `"reach_in"` (refrigerated, decay rate × 0.5). Set when batch is placed. |

### Recipe

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | string | — | e.g., `"Grilled Ribeye"`, `"Caesar Salad"`. |
| `station` | string | — | Primary station: `"grill"`, `"saute"`, `"fry"`, `"cold_prep"`. |
| `ingredients` | list | — | List of `{ingredient_name, quantity}` dicts required. |
| `base_prep_time` | integer | — | Ticks needed to prep this recipe (for `prep_recipe()`). Visible. |
| `base_cook_time` | integer | — | Ticks needed to cook this recipe. HIDDEN. Must be inferred. |
| `cook_method` | string | — | `"grill"`, `"pan_sear"`, `"deep_fry"`, `"assemble"` (no heat). Visible. |
| `target_temp` | float | — | Target internal temperature in °F. Only for proteins. HIDDEN. |
| `flavor_synergy_score` | float | — | HIDDEN. Computed at init based on shared flavor compounds between all ingredient pairs in the recipe. Higher = more synergy. Ranges from 0.0 to 1.5 (bonus multiplier). |
| `flavor_clash_penalty` | float | — | HIDDEN. Some ingredient combinations are known to clash (ingredients with opposing flavor profiles — no shared compounds AND strong dissimilarity). Ranges from 0.0 to 0.5 (penalty multiplier). |
| `description` | string | — | Visible description of the dish. |

### OrderTicket

| Field | Type | Default | Description |
|---|---|---|---|
| `ticket_id` | string | — | e.g., `"T-001"`. |
| `table_id` | string | — | e.g., `"Table-4"`. |
| `arrival_tick` | integer | — | Tick when this ticket arrived. |
| `items` | list | — | List of `{item_name, recipe_name, station, modifiers, status}` dicts. |
| `courses` | list | — | Ordered list of course groups: e.g., `[{"course": 1, "items": ["item1"]}, {"course": 2, "items": ["item2", "item3"]}]`. Course 1 = appetizer, Course 2 = main, Course 3 = dessert. |
| `customer_patience` | integer | — | HIDDEN. Max ticks this table will wait total. Varies: 15–25 ticks. If total wait exceeds this, customer leaves (dish auto-scores 0 and reputation drops). |
| `wait_time` | integer | 0 | Total ticks since arrival. Accumulated each `advance_time()` until ticket is fully served. |
| `status` | string | — | `"pending"` (in queue), `"in_progress"` (being worked), `"ready"` (all items plated), `"served"` (delivered). |

## 4. Tools

### get_kitchen_status
**Parameters**: none  
**Behavior**: Returns current kitchen state: phase, tick, reputation (qualitative band), ticket_queue IDs, active_tickets status summary, completed_tickets count, and a list of stations with their current_load and mise_en_place counts. No side effects.  
**Failure**: never.

### inspect_station
**Parameters**: `station_id` (string, required)  
**Behavior**: Returns station details: station_id, current_load, max_capacity (visible — the environment returns the number, but the constraint it imposes is hidden as described), equipment type and set temperatures per zone, list of mise_en_place batches with their ingredient name, quantity, storage_condition, and a freshness indicator (qualitative: `"fresh"` >0.7, `"aging"` 0.4–0.7, `"old"` 0.2–0.4, `"spoiled"` <0.2). Also lists active_items with item_name, recipe_name, and current_temp.  
**Failure**: If `station_id` invalid, returns `"Unknown station."`

### inspect_equipment
**Parameters**: `equip_id` (string, required)  
**Behavior**: Returns equipment specs: station, type, heat_zones (names and current set_temp per zone), usage_counter, and a qualitative note on calibration: `"seems accurate"` (offset <10°F), `"might be slightly off"` (10–25°F), `"runs noticeably hot or cold"` (25–50°F). Does NOT reveal exact `calibration_offset`, `temp_stability`, or `oil_quality` numbers.  
**Failure**: If `equip_id` invalid, returns `"Unknown equipment."`

### inspect_ingredient
**Parameters**: `ingredient_name` (string, required)  
**Behavior**: Returns visible fields: name, category, storage, and a qualitative description. Also returns a sensory hint about its flavor character (e.g., "This cut has a rich, beefy aroma with subtle grassy notes" — hinting at its flavor compounds without listing them directly). Does NOT return `flavor_compounds`, `size_class`, `base_freshness_decay`, or `target_doneness_temp`.  
**Failure**: If ingredient not in catalog, returns `"Unknown ingredient."`

### inspect_recipe
**Parameters**: `recipe_name` (string, required)  
**Behavior**: Returns recipe: name, station, ingredients list with quantities, base_prep_time, cook_method, and description. Does NOT return `base_cook_time`, `target_temp`, `flavor_synergy_score`, or `flavor_clash_penalty`.  
**Failure**: If recipe not on menu, returns `"Unknown recipe."`

### prep_ingredient
**Parameters**: `ingredient_name` (string, required), `station_id` (string, required), `quantity` (float, default 1.0), `storage` (string, default `"station"`, one of `"station"` or `"reach_in"`)  
**Behavior**: Creates a MiseEnPlace batch of the named ingredient at the specified station. If `storage="reach_in"`, the batch is placed in reach-in refrigeration and its decay rate is halved. If `storage="station"`, it sits at room temp and decay rate doubles. Reduces available ingredient quantity from pantry. Returns the `batch_id` and confirmation. Consumes `base_freshness_decay * 0.5` ticks of effective preparation time (handled as an implicit time cost — the kitchen advance_time cannot be called for 1 tick after).  
**Failure**: If ingredient unavailable, returns `"Ingredient not available in sufficient quantity."` If station_id invalid, returns `"Unknown station."`

### set_equipment_temp
**Parameters**: `equip_id` (string, required), `zone` (string, required), `temperature` (float, required, range 100–500°F for heated equipment, or 0 for cold table)  
**Behavior**: Sets `set_temp` for the specified zone to the given temperature. Returns confirmation including the zone name and the set temperature. Does NOT return the actual_temp (which differs due to calibration offset).  
**Failure**: If `zone` invalid for this equipment, returns `"Invalid zone for this equipment."` If temperature out of range, returns `"Temperature outside safe operating range."`

### fire_item
**Parameters**: `ticket_id` (string, required), `item_name` (string, required), `station_id` (string, required)  
**Behavior**: Starts cooking the specified item at the specified station. Creates an entry in the station's `active_items` list. Sets `start_tick` to current tick. Sets `current_temp` to ambient (70°F). Increments the station's `current_load`. If the station's `current_load` exceeds `max_capacity` (hidden), a note appears: "The station is getting crowded." Returns confirmation with estimated cook time (visible: `base_prep_time + base_cook_time` as a range, e.g., "2-4 ticks" — not exact).  
**Failure**: If ticket doesn't exist or item not on ticket, returns `"Invalid ticket or item."` If no mise en place for required ingredients exists at the station (or it's spoiled), returns `"Missing ingredients for this item. Please prep first."`

### check_item
**Parameters**: `item_name` (string, required), `station_id` (string, required)  
**Behavior**: Returns the current internal temperature and a qualitative doneness description for the named item being cooked at the station. Doneness descriptions: "still cool inside" (<90°F), "beginning to warm" (90–110°F), "warming through" (110–130°F for proteins), "approaching target" (within 15°F of target), "at target" (at target_temp), "above target" (above target_temp). For non-protein items (fries, salads), returns "not ready" / "almost ready" / "ready" / "overcooked". No side effects.  
**Failure**: If item not found at station, returns `"Item not found at this station."`

### remove_from_heat
**Parameters**: `item_name` (string, required), `station_id` (string, required)  
**Behavior**: Removes the item from the heat source. The item's temperature continues to rise due to carryover cooking (HIDDEN). The carryover amount depends on the ingredient's `size_class` and the temperature gradient at removal: `carryover = size_class_multiplier * (actual_temp - current_temp) * 0.3` where size_class_multiplier is 0.5 for small, 1.0 for medium, 1.5 for large (grounded in real-world physics where larger objects have more retained heat). The carryover is applied over the next 2 ticks. Returns confirmation with current_temp and a note: "The item continues to cook as it rests."  
**Failure**: If item not found at station or not being cooked, returns `"No such item in progress."`

### plate_item
**Parameters**: `item_name` (string, required), `station_id` (string, required), `doneness` (string, optional — only for proteins: `"rare"`, `"medium_rare"`, `"medium"`, `"well"`)  
**Behavior**: Plates the item, finalizing its cooking. Computes the item's quality score based on multiple factors:
1. **Target accuracy**: How close the final internal temperature (including carryover) was to the recipe's target temperature for the requested doneness. Deviation past ±5°F incurs a penalty.
2. **Ingredient freshness**: Average freshness of all mise en place batches used.
3. **Equipment accuracy**: Weighted by how far actual_temp deviated from set_temp during cooking (averaged across cooking ticks).
4. **Flavor synergy**: The recipe's `flavor_synergy_score` multiplies the component scores above (bonus for well-paired ingredients).
5. **Flavor clash**: If clashing, the `flavor_clash_penalty` is applied.
6. **Fryer oil quality**: For fried items, oil_quality <0.5 incurs penalty.
7. **Doneness match**: For proteins, if the served doneness differs from what the customer expected (hidden per customer), there's a penalty.
Returns the item's quality score (0.0–10.0) and a qualitative description of why it scored that way (e.g., "Perfectly cooked! The flavors harmonize beautifully." / "Slightly overcooked. The greens are wilting."). Once plated, the item is removed from `active_items` and the station's `current_load` decreases.  
**Failure**: If item not at station or not cooked yet, returns `"Item is not ready to plate."`

### serve_ticket
**Parameters**: `ticket_id` (string, required)  
**Behavior**: Serves all plated items on a ticket to the table. Checks that all items on the ticket have been plated. Computes a final ticket quality (average of item scores minus wait_time_penalty where each tick beyond `customer_patience` reduces score by 1.0 per tick). Adds to `total_quality_score`. Increments `service_tickets_handled`. Updates `reputation`. Moves ticket from active to completed. Returns the overall table satisfaction rating: `"delighted"` (avg >8), `"satisfied"` (avg 6–8), `"unimpressed"` (avg 4–6), `"disappointed"` (avg <4).  
**Failure**: If not all items are plated, returns `"Not all items are ready yet. Please plate all items first."`

### get_oil_quality
**Parameters**: `equip_id` (string, required)  
**Behavior**: Returns a qualitative assessment of the fryer oil: `"pristine"`, `"good"`, `"decent"`, `"dark"`, `"acrid"`. Only meaningful for `"deep_fryer"`. For other equipment, returns `"Not applicable."`  
**Failure**: If equip_id invalid, returns `"Unknown equipment."`

### change_oil
**Parameters**: `equip_id` (string, required)  
**Behavior**: Replaces the fryer oil, resetting `oil_quality` to 1.0. Costs 1 tick (cannot use `advance_time` immediately after). Returns confirmation.  
**Failure**: If equipment is not a fryer, returns `"This equipment does not use oil."`

### advance_time
**Parameters**: `ticks` (integer, default 1, range 1–3)  
**Behavior**: Advances the kitchen clock by the specified number of ticks. Each tick:
1. **Cooking progression**: Each active item's `current_temp` rises toward the equipment's `actual_temp` at a rate proportional to the temperature differential. `current_temp += (actual_temp - current_temp) * 0.15`. If `current_temp` exceeds the recipe's hidden `target_temp` by >15°F, the item is flagged as overcooked.
2. **Carryover decay**: Items removed from heat have carryover applied (temp rises per rules above) for up to 2 ticks, then starts cooling.
3. **Mise en place decay**: Each batch's `freshness` decreases by `ingredient.base_freshness_decay * 0.01` (or ×2 if at room temp, ×0.5 if refrigerated).
4. **Equipment drift**: Every 10 ticks of cumulative use, each zone's `calibration_offset` drifts by +/‑1°F (random). `temp_stability` decreases by 0.01 per tick of use.
5. **Station overload**: If `current_load > max_capacity`, extend all in-progress cook times by +1 tick per overload unit.
6. **New tickets**: During `"service"` phase, new tickets may arrive (probabilistic: higher chance early in service).
7. **Wait time**: Each pending/in-progress ticket's `wait_time` increments by `ticks`. If any ticket's `wait_time` exceeds its hidden `customer_patience`, that ticket's items auto-score 0 and reputation drops.
8. **Item overcooking check**: Any item whose `current_temp` exceeds its target by >20°F is auto-burned (quality floor of 0 for that item).

Returns a narrative summary of all events that occurred during the ticks (what cooked, what spoiled, new tickets, equipment notes).  
**Failure**: If in prep phase and service hasn't started, returns `"Kitchen is in prep phase. Use start_service() to begin service."`

### start_service
**Parameters**: none  
**Behavior**: Transitions kitchen from `"prep"` to `"service"` phase. The first `advance_time()` call after this brings in the first ticket. Returns confirmation.  
**Failure**: If already in service, returns `"Service is already running."`

### end_service
**Parameters**: none  
**Behavior**: Ends the dinner service. No new tickets arrive after this. Already-active tickets must still be served. Once all active tickets are cleared, transitions to `"closed"`. Returns a final report: total tickets handled, average quality score, final reputation.  
**Failure**: If not in service, returns `"Service is not currently running."`

### get_flavor_hint
**Parameters**: `ingredient_name_1` (string, required), `ingredient_name_2` (string, required)  
**Behavior**: Returns a qualitative hint about whether two ingredients might pair well together. Possible returns: `"These share some aromatic notes — they could work well together."` (shared flavor compounds), `"These have contrasting profiles — an adventurous combination."` (no significant overlap), `"The flavors of these might compete on the palate."` (known clash). This tool is available to give the assistant a path to investigate flavor compatibility without directly revealing compound IDs. No side effects.  
**Failure**: If either ingredient not recognized, returns `"Unknown ingredient."`

### record_note
**Parameters**: `note_text` (string, required)  
**Behavior**: Appends free-text to the kitchen notes list. Not interpreted by any tool. Always succeeds. Returns `"Note recorded."`

## 5. Hidden Mechanics

### Rule 1 — Carryover Cooking (Lifecycle/State-Gated)

**What is hidden**: After a protein item is removed from the heat source via `remove_from_heat()`, its internal temperature continues to rise for up to 2 ticks before stabilizing. The magnitude of the rise depends on the ingredient's hidden `size_class` (small/medium/large) and the temperature gradient at removal — grounded in real physics where larger objects have a lower surface-to-volume ratio and retain more heat, so heat continues migrating from the hot exterior to the cooler interior. The assistant does not know which ingredients are "small" vs. "large" or that carryover exists at all.

**How it is discovered**: The assistant cooks a steak, uses `check_item()` until it reads "at target" (e.g., 130°F for medium-rare), calls `remove_from_heat()`, and immediately plates it via `plate_item()` with doneness="medium_rare". The quality feedback comes back with a note like "Slightly overcooked — this would have been perfect if pulled a few degrees earlier." The assistant then tries pulling the steak at a lower temperature (e.g., 120°F) and notices the final temp after resting rises to 130°F — the correct target. By experimenting across different proteins (salmon vs. ribeye vs. chicken), they discover that larger cuts rise more (e.g., ribeye rises 10–15°F, salmon rises 5–8°F) and can infer the size_class relationship.

**Downstream consequence**: The assistant must learn to pull each protein type at a sub-target temperature, accounting for carryover during the resting period between `remove_from_heat()` and `plate_item()`. If `advance_time()` is called after removal, carryover completes (2 ticks). The assistant must either wait the right number of ticks (calling `advance_time`) or plate immediately knowing the offset. Getting this wrong consistently produces sub-5.0 quality scores for protein dishes.

### Rule 2 — Equipment Heat Zone Drift (State-Gated with Cumulative Budget)

**What is hidden**: Each heat zone on each equipment has a hidden `calibration_offset` (-50 to +50°F) that causes `actual_temp` to differ from `set_temp`. Additionally, each zone has a hidden `temp_stability` (0.0–1.0). These values drift over time: `calibration_offset` shifts by +/‑1°F every 10 ticks of use, and `temp_stability` decreases by 0.01 per tick. Once cumulative `usage_counter` exceeds a hidden threshold (40–60 ticks), `needs_maintenance` becomes true, doubling the offset and halving stability. The assistant cannot read exact offset or stability numbers from any tool.

**How it is discovered**: The assistant sets the grill to 400°F, fires a steak on the left zone, and uses `check_item()` to track its temperature rise. If the steak reaches target temperature faster than expected (e.g., after 2 ticks instead of 3), the actual_temp was running hot. The assistant can then set the grill to a lower temperature to compensate, or use `inspect_equipment()` which may return "runs noticeably hot" (hinting at 25–50°F offset). By cooking identical items on left vs. center vs. right zones and comparing cook times, the assistant discovers the per-zone calibration differences. By tracking usage and noticing that calibration drifts over multiple service runs, they discover the cumulative drift mechanic.

**Downstream consequence**: To achieve consistent doneness, the assistant must: (1) establish baseline offset for each zone through test cooking, (2) periodically re-check as offsets drift with use, and (3) when `needs_maintenance` triggers (signaled by increasingly erratic results), compensate with more aggressive temperature adjustments or adjust cooking times. Without tracking these offsets, the assistant cannot reliably hit target temperatures, and protein dishes become inconsistent.

### Rule 3 — Flavor Compatibility Network (Constraint with Shared Budget Across Calls)

**What is hidden**: Each ingredient has a hidden set of `flavor_compounds` (based on the real-world Food Pairing Hypothesis — see Ahn et al. 2011, *Nature Scientific Reports*). When two or more ingredients are combined in a recipe, shared flavor compounds create a `flavor_synergy_score` multiplier (up to 1.5×), while ingredients with strongly opposing profiles incur a `flavor_clash_penalty` (up to 0.5×). These are computed from the recipe's ingredient list and applied during `plate_item()`. The assistant cannot see the compound list or the scores.

**How it is discovered**: The assistant plates two different recipes that use the same cooking technique and similar ingredient freshness, but one gets a surprisingly high score (e.g., 9.2) while another gets a mediocre score (e.g., 6.1). The only difference is the ingredient combination. Using `get_flavor_hint()` between ingredient pairs returns qualitative hints like "These share some aromatic notes." By systematically testing ingredient pairs and cross-referencing hints with quality outcomes, the assistant can map out which ingredients synergize and which clash. For example, testing "ribeye_steak" + "mushrooms" might give a hint about shared notes and produce high scores, while "salmon" + "parmesan" might hint at competing profiles and produce lower scores.

**Downstream consequence**: The assistant must build a mental (or noted) map of ingredient compatibility. When designing their prep strategy or choosing which menu items to prioritize, they should favor recipes with high synergy and avoid those with clashes. Since flavor compatibility is hidden, the assistant must actively experiment — trying new combinations, recording results — rather than reading optimal pairings from a manual. This mechanic rewards systematic exploration across multiple service runs.

### Rule 4 — Mise en Place Freshness Degradation (Cumulative Budget)

**What is hidden**: Each MiseEnPlace batch loses `freshness` each tick at a rate determined by the ingredient's hidden `base_freshness_decay` (0.5–5.0 points per tick). This rate doubles if the batch is stored at room temperature (`storage="station"`) and halves if refrigerated (`storage="reach_in"`). When freshness drops below 0.3, the batch applies a quality penalty to any dish using it. Below 0.1, the batch is spoiled and cannot be used. Different ingredients have vastly different decay rates (e.g., leafy greens decay ~5× faster than root vegetables), grounded in real-world produce shelf life.

**How it is discovered**: The assistant preps a batch of mixed greens and a batch of potatoes at the same time, storing both at the station. They use the greens immediately — dish scores well. They use the greens 8 ticks later — dish feedback says "The greens are wilting, affecting the texture." Meanwhile, the potatoes still taste fine. By inspecting the station's mise en place list and seeing qualitative freshness bands ("fresh" → "aging" → "old" → "spoiled"), the assistant can track decay rates. By comparing decay rates at "station" vs. after moving a batch to "reach_in" (via a `move_mise_en_place` operation or by prepping directly into reach_in), they discover that refrigeration halves decay.

**Downstream consequence**: The assistant must time their prep work to match when ingredients will be used. Prepping too early causes spoilage; prepping too late causes delays during service. They must decide which ingredients to keep at room temp for quick access (trading speed for freshness) vs. refrigerated (trading accessibility for longevity). This creates a resource-timing puzzle: the assistant has limited prep time before service begins and must prioritize which ingredients to prep, when, and where to store them.

### Rule 5 — Station Capacity Bottleneck (Constraint with Cumulative Budget)

**What is hidden**: Each station has a hidden `max_capacity` (Grill: 3, Sauté: 4, Fry: 2, Cold Prep: 3). If the number of items being cooked at a station (`current_load`) exceeds this capacity, every in-progress item at that station takes +1 tick longer per tick of overload. This compounds — a station overloaded by 2 items for 3 ticks adds 6 extra ticks to every item's cook time. The actual capacity number is never shown; only `inspect_station()` returns the number (e.g., "max_capacity: 3"), but the assistant does not know this is a hard limit until they cross it.

**How it is discovered**: The assistant fires three steaks on the grill (load=3) — they cook normally. They fire a fourth steak while the first three are still cooking (load=4). On the next tick, `check_item()` shows the first three steaks have barely risen in temperature. The narrative from `advance_time()` includes: "The grill station is backed up — items are taking longer than expected." By experimenting — firing different numbers of items at different stations — the assistant maps each station's true capacity. They notice that sauté can handle more concurrent items than fry, and that the bottleneck compounds the longer it persists.

**Downstream consequence**: The assistant must strategically sequence their cooking to avoid overloading any single station. This means: (1) coordinating orders across courses so the same station isn't hit with too many items at once, (2) staggering fire times for items on the same station, and (3) when overloaded, deciding which items to prioritize (pull early vs. let them cook through the delay). This creates a resource scheduling challenge where the hidden capacity constraints force trade-offs between speed and quality.

## 6. Reference Data

### Menu Items (8 Recipes)

| Recipe Name | Station | Key Ingredients | Cook Method | Base Prep (ticks) | Base Cook (ticks, HIDDEN) |
|---|---|---|---|---|---|
| Grilled Ribeye | grill | ribeye_steak, salt, pepper, olive_oil | grill | 1 | 4 |
| Pan-Seared Salmon | saute | salmon_fillet, butter, lemon, herbs | pan_sear | 1 | 3 |
| Classic Burger | grill | ground_beef_burger, bun, lettuce, tomato, onion | grill | 2 | 3 |
| French Fries | fry | potatoes, salt, oil | deep_fry | 2 | 3 |
| Caesar Salad | cold_prep | romaine_lettuce, parmesan, croutons, caesar_dressing | assemble | 1 | 0 |
| Mushroom Chicken | saute | chicken_breast, mushrooms, cream, butter, thyme | pan_sear | 2 | 4 |
| Fried Fish & Chips | fry | fish_fillet, potatoes, flour, eggs, breadcrumbs, oil | deep_fry | 3 | 4 |
| Grilled Vegetable Plate | grill | zucchini, bell_pepper, eggplant, olive_oil, herbs | grill | 2 | 3 |

### Ingredient Catalog (20 Items)

| Name | Category | Storage | Base Freshness Decay (HIDDEN) | Size Class (HIDDEN) | Flavor Compound IDs (HIDDEN) |
|---|---|---|---|---|---|
| ribeye_steak | protein | cold | 1.2 | large | FC001, FC002, FC003, FC004 |
| chicken_breast | protein | cold | 1.5 | medium | FC001, FC005, FC006 |
| salmon_fillet | protein | cold | 1.3 | medium | FC007, FC008, FC009, FC010 |
| fish_fillet | protein | cold | 1.4 | medium | FC007, FC009, FC011 |
| ground_beef_burger | protein | cold | 1.8 | medium | FC001, FC002, FC003 |
| romaine_lettuce | vegetable | cold | 4.5 | — | FC012, FC013 |
| mixed_greens | vegetable | cold | 5.0 | — | FC012, FC013, FC014 |
| zucchini | vegetable | cold | 2.0 | — | FC015, FC016 |
| bell_pepper | vegetable | cold | 2.5 | — | FC015, FC017, FC018 |
| eggplant | vegetable | cold | 2.0 | — | FC015, FC016, FC019 |
| mushrooms | vegetable | cold | 2.0 | — | FC020, FC003, FC021 |
| onion | vegetable | cold | 3.0 | — | FC022, FC023 |
| tomato | vegetable | cold | 3.5 | — | FC013, FC024 |
| lemon | vegetable | cold | 3.0 | — | FC025, FC026 |
| potatoes | vegetable | dry | 0.5 | — | FC027, FC028 |
| butter | dairy | cold | 1.0 | — | FC029, FC030 |
| cream | dairy | cold | 0.8 | — | FC029, FC030, FC031 |
| parmesan | dairy | cold | 1.5 | — | FC032, FC033, FC034 |
| herbs (thyme, etc.) | spice | dry | 2.0 | — | FC035, FC036 |
| olive_oil | oil | dry | 0.3 | — | FC015, FC037 |

### Flavor Compound Sharing (HIDDEN — determines synergy/clash)

**Synergy pairs** (share ≥2 compounds): ribeye+mushrooms (FC003), tomato+olive_oil (FC015), lemon+herbs (FC025 overlaps with FC035 proximity), salmon+lemon (no direct overlap but complementary), chicken+mushrooms (FC005 proximity), potatoes+olive_oil (FC027/FC015), tomato+basil (common real pairing, FC013-based)

**Clash pairs** (strongly opposing profiles — no shared compounds AND sensory incompatibility): salmon+parmesan (dairy/fish clash), beef+lemon (fatty/acidic mismatch at wrong ratios), fish+bell_pepper

### Equipment Specifications

| Equipment | Type | Zones | Initial Calibration Offsets (HIDDEN, ±°F) | Maintenance Threshold (HIDDEN) |
|---|---|---|---|---|
| grill_range | grill | left, center, right | left: -15, center: +5, right: -25 | usage_counter ≥ 50 |
| saute_range | flat_top | burner_1, burner_2, burner_3, burner_4 | b1: +10, b2: -5, b3: +20, b4: 0 | usage_counter ≥ 45 |
| deep_fryer | fryer | vat_1, vat_2 | vat_1: -10, vat_2: +15 | usage_counter ≥ 40 |
| prep_table | cold_table | surface | surface: +3 | usage_counter ≥ 60 |

### Customer Patience Thresholds (HIDDEN per ticket, randomly assigned)

| Level | Range (ticks) | Frequency |
|---|---|---|
| Impatient | 10–14 | 15% |
| Normal | 15–19 | 60% |
| Patient | 20–25 | 25% |