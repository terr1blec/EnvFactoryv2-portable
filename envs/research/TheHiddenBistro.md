1. **Direction**
A restaurant management simulation — **The Hidden Bistro** — filling the **business** domain gap with a hidden-mechanics environment where the assistant must discover ingredient spoilage rates, staff performance caps, customer satisfaction weights, health inspection scoring rules, supplier reliability patterns, and menu price elasticity through repeated operational cycles.

2. **Overview**
The assistant inherits a small bistro with a working kitchen, a few tables, a small staff, and a modest starting budget. Each day consists of a service period where customers arrive, order dishes from the menu, are served by kitchen and wait staff, and leave reviews. Between services the assistant can order ingredients from suppliers, adjust menu prices and composition, clean the restaurant, train or hire staff, and schedule shifts. The goal is to maximize the bistro's reputation and cumulative profit over 30 service days. Hidden mechanics — spoilage rates that depend on ingredient type and storage, staff skill ceilings that cap training returns, a weighted customer satisfaction function, a health inspector with a point-based scoring rubric (modeled on real municipal systems from Boston and NYC), supplier reliability that varies by vendor, and price elasticity that differs per dish — must be inferred through systematic probing across multiple service cycles.

3. **Entities**

**Bistro** — global restaurant state.
- `cash` (float, default 2000.0): Available operating funds.
- `reputation` (float 0–100, default 50): Overall restaurant rating, affected by customer satisfaction. Returned only as qualitative label ("struggling", "acceptable", "popular", "renowned", "legendary") by inspect_bistro.
- `cleanliness` (float 0–100, default 80): Kitchen and dining area cleanliness. Decays by 2–8 per service depending on how many dishes were served. Affects health inspection score and customer satisfaction.
- `day` (integer, default 0): Current day of operation. Max 30.
- `health_violations` (integer, default 0): Accumulated violation points from the most recent health inspection. Reset after each inspection.
- `last_inspection_day` (integer, default -5): Day of last health inspection. Next inspection occurs between days 5–10 after the last one (randomized).
- `inspection_due` (boolean, hidden): True when an inspection is scheduled within the next 2 days. Not directly visible.
- `total_customers_served` (integer, default 0): Running total.
- `cumulative_profit` (float, default 0): Running profit across all days.
- `ambiance_rating` (float 0–10, default 5): Affects satisfaction. Improves slowly via invest_ambiance tool.

**Ingredient** — each food item in storage.
- `name` (string): Ingredient name (e.g., "chicken_breast", "tomato", "flour").
- `quantity` (float, default varies): Units in stock.
- `freshness` (float 0–100, default 100): Degrades each day. When < 30, dish quality suffers. When < 10, using it can cause health violations. Visible via inspect_storage as qualitative ("fresh", "aging", "wilted", "spoiled").
- `storage_location` (string): "fridge", "freezer", or "pantry". Set when ingredient is first ordered. Cannot be changed.
- `days_in_storage` (integer, default 0): Incremented each advance_day. Hidden.
- `decay_rate` (float, hidden): Per-day freshness loss. Varies by ingredient type and storage. Based on real FDA/USDA cold storage charts (see Reference Data). Never returned by any tool.

**Dish** — menu offering.
- `name` (string): e.g., "herb_crusted_chicken", "garden_salad", "chocolate_cake".
- `price` (float, default per dish): Current selling price. Can be changed via set_menu_price.
- `base_prep_time` (integer, hidden): Minutes required to prepare. Affects wait time.
- `ingredients` (list of {ingredient_name: string, quantity: float}): Recipe composition.
- `popularity` (float 0–100, hidden): Base popularity weight affecting order frequency. Never directly visible.
- `price_elasticity` (float, hidden): Demand sensitivity to price changes. A value of -1.5 means a 10% price increase reduces orders by ~15%. Never returned.
- `profit_margin_contribution` (float, computed): price minus ingredient costs at current freshness (spoiled ingredients cost the same as fresh but reduce quality).
- `times_ordered` (integer, default 0): Running count across all services. Visible.

**StaffMember** — an employee.
- `name` (string): Staff name.
- `role` (string): "chef", "waiter", or "cleaner". Assigned at hire.
- `visible_skill` (integer 1–10, default 3): Displayed skill level. Actual effective skill may differ due to hidden caps and morale.
- `actual_skill` (integer, hidden): True skill level. Starts at 2–5 (randomized at hire). Training improves visible_skill at a rate of 1 per 2 training sessions, but actual_skill caps at a hidden ceiling (5–9, randomized per staff).
- `morale` (float 0–100, hidden): Affects performance. Starts at 70. Decays by 2–5 per shift worked without a day off. Improves by 5–10 when rested. Low morale (<40) reduces effective skill by up to 40%.
- `skill_ceiling` (integer, hidden): Maximum actual_skill this staff member can reach (5–9). Never returned.
- `shifts_worked` (integer, default 0): Consecutive shifts without a day off.
- `wage` (float, default 80 per shift): Daily wage cost.
- `is_on_shift` (boolean): Whether assigned to current day's service.

**Supplier** — ingredient vendor.
- `name` (string): e.g., "FreshFields", "BulkGoods", "PrimeCuts".
- `offered_ingredients` (list of strings): What they sell.
- `base_prices` (dict mapping ingredient_name to float): Current prices. Prices fluctuate daily with hidden seasonal cycles and random shocks.
- `reliability` (float 0–100, hidden): Probability that a delivery arrives on time and in full. A score of 90 means 90% of deliveries are correct. Shortfalls manifest as reduced quantity or lower starting freshness. Never returned directly.
- `quality_multiplier` (float, hidden): Starting freshness multiplier for delivered ingredients. 1.0 = full freshness, 0.7 = ingredients arrive at 70% freshness. Never returned.
- `delivery_delay` (integer, hidden): Days between order and delivery (0–2). Never returned.
- `contract_remaining` (integer, default 3): Number of remaining deliveries under current contract. Visible.
- `satisfaction` (float, hidden): Tracks cumulative delivery quality. Affects whether supplier offers better terms. Never returned.

**ServiceReport** — output of each service day.
- `day` (integer)
- `customers_served` (integer)
- `revenue` (float)
- `costs` (float)
- `profit` (float)
- `average_satisfaction` (float 0–100, returned as qualitative: "dismal", "poor", "okay", "good", "great", "excellent")
- `incidents` (list of strings): e.g., "A customer complained about slow service", "The chicken was undercooked", "Staff morale is low"
- `health_inspection_result` (string or null): Only present if inspection occurred that day.
- `tips_earned` (float): Additional revenue from tips, proportional to satisfaction.

4. **Tools**

**inspect_bistro** — Returns cash, day number, reputation (qualitative label), cleanliness (0–100), staff on shift today, and whether a health inspection is imminent ("The inspector may visit within the next 1–2 days" when inspection_due is true, otherwise "No inspection expected soon"). Failure: none.

**inspect_storage** — Returns a list of all ingredients in storage, each showing: name, quantity, storage_location, and freshness as a qualitative label ("fresh": 70–100, "aging": 30–69, "wilted": 10–29, "spoiled": 0–9). Does NOT return numeric freshness, decay_rate, or days_in_storage. Failure: if storage empty, returns "The pantry, fridge, and freezer are all empty."

**inspect_staff** — With no arguments, returns list of all staff with name, role, visible_skill, wage, and whether they are on shift today. With a staff name, returns the same plus morale as a qualitative label ("demoralized": 0–30, "subdued": 31–55, "content": 56–75, "energetic": 76–100) and a qualitative note about their performance ("seems to be hitting a ceiling in training" when visible_skill is within 1 of actual_skill ceiling). Failure: unknown staff name returns "No staff member by that name."

**inspect_supplier** — With supplier name, returns offered_ingredients list with current prices, contract_remaining, and a qualitative reliability note ("always reliable", "mostly dependable", "sometimes late", "unpredictable" — mapped from hidden reliability bins). With no arguments, returns list of all supplier names. Failure: unknown supplier returns "No supplier by that name."

**view_menu** — Returns list of dishes with their current prices, ingredients required, and times_ordered. Failure: none.

**set_menu_price** — Changes the price of a dish. Parameters: dish_name (string), new_price (float, min 1.0, max 100.0). Returns confirmation with new price. The next service will reflect demand changes based on the dish's hidden price_elasticity. Failure: if new_price < 1.0 returns "Price must be at least $1.00."; dish not on menu returns "Unknown dish."

**add_dish_to_menu** — Adds a new dish to the menu. Parameters: dish_name (string, must be from the known recipe catalog), price (float). Returns confirmation. Failure: if dish not in recipe catalog returns "Unknown recipe."; if dish already on menu returns "That dish is already on the menu."; menu already has 8 dishes returns "Menu is full (max 8 dishes)."

**remove_dish_from_menu** — Removes a dish from the menu. Parameters: dish_name (string). Returns confirmation. Failure: dish not on menu returns "That dish is not on the menu."

**order_ingredients** — Orders ingredients from a supplier. Parameters: supplier_name (string), ingredient_name (string), quantity (float). Cash is deducted at time of order based on supplier's current price. Delivery occurs after supplier's hidden delivery_delay days (during which the ingredients are in transit and unavailable). Upon delivery, the actual quantity received is multiplied by (reliability / 100) and starting freshness is set to 100 × quality_multiplier. If quantity received is less than ordered, a note says "Delivery was short: received X of Y." Failure: if cash insufficient, returns "Not enough cash. Need $X, have $Y."; if supplier doesn't carry ingredient, returns "[Supplier] does not sell [ingredient]."; if contract_remaining is 0, returns "Contract exhausted. Use negotiate_contract to renew."

**negotiate_contract** — Renews or negotiates a new contract with a supplier. Parameters: supplier_name (string). If supplier's hidden satisfaction is high (based on past order volume and reliability experience), prices may improve by 5–15%. Always resets contract_remaining to 5. Returns confirmation and new prices. Failure: none.

**schedule_shift** — Assigns which staff work today. Parameters: staff_names (list of strings). Each staff assigned gets is_on_shift=true and their shifts_worked increments. Any staff member not assigned gets a rest day (morale improves). Failure: if more than 5 staff assigned, returns "Maximum 5 staff per shift."; if any name is unknown, returns "Unknown staff member: [name]."

**train_staff** — Conducts a training session for a staff member (costs $50). Parameters: staff_name (string). If visible_skill < actual_skill, increases visible_skill by 0.5 per session. If visible_skill is within 1 of actual_skill ceiling, returns "Training seems less effective than expected — [name] may be reaching their potential." If visible_skill >= actual_skill ceiling, returns "[name] doesn't seem to be improving further with training." In both cases the $50 is still charged. Failure: staff unknown returns "Unknown staff member."

**hire_staff** — Hires a new staff member. Parameters: role (string: "chef", "waiter", "cleaner"), name (string). Costs $200 hiring fee. New staff have random hidden actual_skill (2–5), random hidden skill_ceiling (5–9), morale 70, wage 80/day. If name conflicts with existing staff, returns "A staff member with that name already exists." Failure: if cash < 200, returns "Not enough cash to hire ($200 fee)."; invalid role returns "Role must be chef, waiter, or cleaner."

**fire_staff** — Removes a staff member. Parameters: staff_name (string). Costs $100 severance. Returns confirmation. Failure: staff unknown returns "Unknown staff member."; cash < 100 returns "Not enough cash for severance."

**start_service** — Runs a full service day. This is the core multi-call operation. The simulation uses all current state (menu prices, staff assigned, ingredient freshness, cleanliness, ambiance) to compute:
- Customer volume: base 10–30 customers, modulated by reputation, day of week (every 7th day is "weekend" with 1.5× volume), and menu prices relative to a hidden "expected price" baseline.
- Order distribution: weighted by dish hidden popularity and price elasticity.
- Wait time: computed from total prep_time of ordered dishes divided by number of chefs on shift (minimum 1), plus service time divided by number of waiters.
- Food quality: computed from ingredient freshness — if any ingredient used is < 30 freshness, quality is reduced. If any ingredient is < 10, there is a chance of a "food quality incident" which adds a health violation point.
- Customer satisfaction: weighted function of food quality (weight 0.4), wait time (weight 0.3), price fairness (weight 0.2), and ambiance (weight 0.1). Hidden weight vector.
- Cleanliness decay: decreases by 2–8 depending on customers served.
- Staff morale decay: each staff on shift loses morale (2–5), morale penalty doubled if shifts_worked > 4 consecutive days.
- Revenue is computed from dishes sold. Costs include ingredient cost (at current market prices, not what was paid), staff wages, and fixed daily overhead of $50.
- Health inspection: if day falls within inspection window and random check passes (60% chance on each eligible day), an inspection occurs. Scoring uses a hidden rubric (modeled on Boston and NYC health department systems). Violations detected: using spoiled ingredients (7 points), dirty kitchen (cleanliness < 50: 5 points), improper storage (freshness < 20 in fridge: 3 points), pest evidence (if cleanliness < 30: 10 points). Total score: >90 = A (no penalty), 80–90 = B (-5 reputation), <80 = C (-15 reputation and possible closure if below 70). On C grade with score < 70, the bistro is closed for 1 day.
Returns a ServiceReport with all visible fields. Failure: if no staff scheduled, returns "Cannot open: no staff scheduled for today."; if no dishes on menu, returns "Cannot open: menu is empty."

**clean_kitchen** — Increases cleanliness. Parameters: intensity (string: "quick" costs $20, +10 cleanliness; "deep" costs $80, +30 cleanliness). If any cleaner staff is on shift, "quick" costs $10 and "deep" costs $40 (staff do the work). Returns new cleanliness level. Failure: cleanliness already at 100 returns "Kitchen is already spotless."

**invest_ambiance** — Improves ambiance_rating. Costs $100 per use, improves ambiance by 0.5–1.5 (random). Returns new ambiance_rating. Failure: if cash < 100, returns "Not enough cash."

**advance_day** — Advances to the next day without running a service (useful for letting deliveries arrive or waiting for inspections). Deducts daily overhead of $30. Triggers freshness decay for all ingredients. Returns a summary: "Day [N]: ingredients aged, $30 overhead deducted. [X] deliveries arrived." Failure: none.

**record_hypothesis** — Free-text note-keeping. Appends text to assistant's notes. Never interpreted by environment. Returns "Hypothesis recorded."

5. **Hidden Mechanics**

### Rules

**Rule 1 — Staff Skill Ceiling (Training Plateaus)**
*What is hidden*: Each staff member has a hidden `skill_ceiling` (5–9) that limits their maximum `actual_skill`. Training improves `visible_skill` at 0.5 per session, but once `visible_skill` equals the ceiling, further training has no effect — yet the $50 cost is still deducted. The `visible_skill` shown by `inspect_staff` may be lower than the ceiling for months, so the assistant cannot distinguish "still has headroom" from "nearing cap" by looking at skill alone. The only clue: `inspect_staff` with a specific name returns "seems to be hitting a ceiling in training" when visible_skill is within 1 of the ceiling.
*How discovered*: The assistant trains a staff member 3–4 times in a row and notices that the visible_skill stops increasing but the cost is still charged. Calling `inspect_staff` by name after this reveals the "hitting a ceiling" note. Comparing across staff reveals different ceilings. The consequence is that some staff are worth training further and others are not — the assistant must decide whether to keep training, switch focus, or fire and rehire.
*Multi-call span*: Requires 3+ `train_staff` calls on the same person, interspersed with `advance_day` calls, plus an `inspect_staff` call with the specific name.

**Rule 2 — Ingredient Spoilage Cascade**
*What is hidden*: Each ingredient has a hidden `decay_rate` (0.5–15.0 freshness lost per day) based on its type and storage_location. For example, "fresh_herbs" in the fridge decays at ~8/day (lasts ~12 days), "milk" in the fridge decays at ~5/day, "chicken_breast" in the freezer decays at ~0.5/day (lasts ~200 days). These rates are grounded in real FDA/USDA cold storage guidelines. When freshness drops below 30, the ingredient's flavor quality is degraded, reducing dish quality. Below 10, using the ingredient carries a risk of a "food quality incident" — a health violation (7 points under the hidden inspection rubric). The decay accelerates when the ingredient is moved to a suboptimal location — but there is no tool to move ingredients between storage areas.
*How discovered*: The assistant orders ingredients, runs several `advance_day` calls, then calls `inspect_storage` and sees the freshness label shift from "fresh" to "aging" to "wilted." By ordering the same ingredient twice at different times and tracking how many days until it reaches "spoiled," the assistant can infer the decay rate. The consequence is that the assistant must learn to order ingredients in appropriate quantities and schedule their use before spoilage occurs — over-ordering causes waste and lost cash; under-ordering causes stockouts during service.
*Multi-call span*: Requires 5–15 `advance_day` calls and 3+ `inspect_storage` calls on the same ingredient, plus a correlated `start_service` to see the downstream effect on food quality.

**Rule 3 — Health Inspection Rubric (Hidden Scoring)**
*What is hidden*: When an inspection occurs during `start_service`, the inspector checks several criteria, each carrying hidden point deductions from a starting score of 100 (modeled on real Boston and NYC municipal health inspection systems):
- Spoiled ingredient used in any dish served: −7 points (Public Health Hazard tier).
- Cleanliness < 50 at start of service: −5 points (Critical violation).
- Any ingredient in fridge with freshness < 20: −3 points (Critical violation — improper cold holding).
- Cleanliness < 30: −10 points (vermin/insect evidence).
- Staff with morale < 30 on shift: −2 points per such staff (personal hygiene / fitness to work).
The resulting score maps to a grade: ≥94 = A (no penalty), 80–93 = B (−5 reputation), 60–79 = C (−15 reputation, possible 1-day closure if <70), <60 = immediate 2-day closure.
*How discovered*: The assistant runs `start_service` and the returned ServiceReport includes a `health_inspection_result` string — but it only shows the grade ("Grade A", "Grade B", "Grade C"), not the numeric score or per-item breakdown. After several inspections with different cleanliness levels and ingredient freshness states, the assistant can correlate conditions (e.g., "every time I used that near-spoiled chicken, I got a B or C") with results. The consequence: the assistant must proactively manage cleanliness, track ingredient freshness, and keep staff morale up — not just for service quality but to pass inspections.
*Multi-call span*: Requires 3+ inspections (each across different days, separated by 5–10 days of operations), each with varying conditions, to triangulate the rubric.

**Rule 4 — Supplier Reliability and Quality Patterns**
*What is hidden*: Each supplier has a hidden `reliability` (probability of on-time full delivery, 60–100) and `quality_multiplier` (starting freshness multiplier, 0.7–1.0). The cheapest supplier (BulkGoods) has reliability 65 and quality_multiplier 0.7, meaning orders are frequently short and ingredients arrive at 70% freshness (losing ~30% of shelf life before they even arrive). The mid-priced supplier (FreshFields) has reliability 90 and quality_multiplier 0.95. The expensive supplier (PrimeCuts) has reliability 98 and quality_multiplier 1.0. `inspect_supplier` shows a qualitative reliability note ("always reliable", "mostly dependable", "sometimes late", "unpredictable") but does not quantify the freshness issue — the ingredients simply have lower starting freshness that the assistant must notice via `inspect_storage` after delivery. Additionally, prices fluctuate with hidden seasonal cycles (e.g., tomato prices rise 30% in winter) and random shock events (supply chain disruptions).
*How discovered*: The assistant orders the same ingredient from two different suppliers, notes the price difference, then after delivery calls `inspect_storage` and sees that one batch has freshness labeled "aging" while the other is "fresh" despite being delivered the same day. Repeating this reveals the quality_multiplier pattern. Noticing that BulkGoods orders are sometimes short ("Delivery was short: received 4 of 6") reveals the reliability pattern. The consequence: the assistant cannot simply pick the cheapest supplier — they must weigh price against the hidden costs of spoilage and shortage risk.
*Multi-call span*: Requires 3+ `order_ingredients` calls to each of 2+ suppliers, followed by `advance_day` (for delivery delay) and `inspect_storage` to see starting freshness — comparing across suppliers across 10+ days.

**Rule 5 — Customer Satisfaction Weight Function**
*What is hidden*: The satisfaction score for each service is a weighted sum of four factors: food quality (hidden weight 0.4), wait time (hidden weight 0.3), price fairness (hidden weight 0.2), and ambiance (hidden weight 0.1). Food quality depends on the freshness of ingredients used (average freshness of all ingredients across all dishes ordered). Wait time depends on total prep_time of ordered dishes divided by number of chefs on shift. Price fairness is a function of how far each dish's price deviates from a hidden "expected price" baseline per dish type. The weights are never revealed; the ServiceReport only returns a qualitative satisfaction label and a list of incident strings — e.g., "A customer complained about slow service" (wait time issue) or "The pasta was bland" (food quality issue) or "That seems expensive" (price fairness issue).
*How discovered*: The assistant runs `start_service` under systematically varied conditions: same menu but different staff count (changing wait time), same staff but different ingredient freshness (changing food quality), same everything but different prices. Comparing the qualitative satisfaction labels and the incident strings reveals which changes had the biggest impact. For example, cutting staff in half and seeing satisfaction drop from "good" to "poor" with a "slow service" complaint suggests wait time has significant weight. The consequence: the assistant cannot simply focus on one dimension (like food quality) — they must balance all four factors according to their hidden weights.
*Multi-call span*: Requires 6+ `start_service` calls with deliberate, isolated variable changes, each requiring preparatory tool calls (order_ingredients, schedule_shift, set_menu_price, clean_kitchen, invest_ambiance) across 10+ days.

### Constraints

**Constraint 1 — Staff Morale Budget (Consecutive Shirt Penalty)**
*Description*: Staff morale decays by 2–5 per shift worked and does not recover unless the staff member has a day off (not scheduled). After 4 consecutive shifts, the morale decay doubles (4–10 per shift). Morale below 40 reduces effective skill by up to 40% (linearly: effective_skill = actual_skill × (0.6 + 0.4 × (morale/40)) when morale < 40). This creates a constraint: the assistant has a fixed pool of staff and must decide who works when. Scheduling the same 3 staff every day for a week will cause severe performance degradation and may trigger additional health inspection penalties.
*How discovered*: After running 4+ consecutive days with the same staff, `inspect_staff` shows morale labeled "demoralized" or "subdued" and the staff-specific note mentions "appears fatigued." Service reports show declining satisfaction even with other factors held constant. Comparing schedules reveals the pattern. The consequence: the assistant must either hire more staff to allow rotation or deliberately give days off, which reduces service capacity.

**Constraint 2 — Ingredient Waste from Over-Ordering**
*Description*: Cash is finite (starts at $2000, daily overhead of $30–50, ingredient costs, staff wages). Ingredients that spoil before use represent pure loss. The assistant must learn to forecast demand — ordering too little causes stockouts and lost revenue; ordering too much causes spoilage waste. Freshness decay (Rule 2) means the assistant cannot stockpile indefinitely.
*How discovered*: After 5–10 days, the assistant may notice `inspect_storage` showing wilted/spoiled ingredients that were ordered but never used, while `inspect_bistro` shows cash declining. Comparing order quantities to actual usage from ServiceReport reveals the mismatch. The consequence: the assistant must calibrate order quantities to match forecasted demand, which requires understanding daily customer volume patterns (weekend spikes, reputation-dependent volume).

**Constraint 3 — Menu Cognitive Load (The Paradox of Choice)**
*Description*: The menu can hold up to 8 dishes. Each additional dish beyond 4 reduces a hidden "order efficiency" metric because customers take longer to decide (increases effective wait time) and the kitchen must split attention across more recipes. Specifically: 1–4 dishes: no penalty. 5 dishes: +5% wait time. 6 dishes: +12% wait time. 7 dishes: +20% wait time. 8 dishes: +30% wait time. This is grounded in real menu engineering research on the "paradox of choice" (Cornell Hospitality Research).
*How discovered*: The assistant adds dishes to the menu and runs `start_service`. Comparing wait times and satisfaction between a 4-dish menu and an 8-dish menu (with same staff and same dish types) reveals longer wait times in the latter even when the same number of dishes is ordered. Incident strings may include "customers seemed overwhelmed by the menu." The consequence: the assistant must strategically choose which dishes to offer, balancing variety against the hidden efficiency penalty.

6. **Reference Data**

**Ingredient Catalog (storage requirements, decay rates, dish associations)**
| Ingredient | Storage | Decay Rate (/day) | Used In |
|---|---|---|---|
| chicken_breast | freezer | 0.5 | herb_crusted_chicken |
| salmon_fillet | freezer | 0.5 | lemon_herb_salmon |
| beef_steak | freezer | 0.5 | classic_steak |
| shrimp | freezer | 0.8 | garlic_shrimp |
| milk | fridge | 5.0 | creamy_mushroom_soup, chocolate_cake |
| cream | fridge | 4.0 | creamy_mushroom_soup |
| butter | fridge | 2.0 | herb_crusted_chicken, chocolate_cake |
| eggs | fridge | 1.5 | chocolate_cake, classic_steak |
| fresh_herbs | fridge | 8.0 | herb_crusted_chicken, lemon_herb_salmon |
| lettuce | fridge | 6.0 | garden_salad |
| tomatoes | fridge | 4.0 | garden_salad, classic_steak |
| mushrooms | fridge | 5.0 | creamy_mushroom_soup |
| lemons | fridge | 3.0 | lemon_herb_salmon |
| garlic | pantry | 2.0 | garlic_shrimp, herb_crusted_chicken |
| onions | pantry | 2.0 | creamy_mushroom_soup |
| flour | pantry | 0.3 | chocolate_cake |
| sugar | pantry | 0.3 | chocolate_cake |
| cocoa | pantry | 0.5 | chocolate_cake |
| olive_oil | pantry | 1.0 | garden_salad, garlic_shrimp |
| rice | pantry | 0.3 | lemon_herb_salmon (side) |
| pasta | pantry | 1.0 | creamy_mushroom_soup (can be served with) |
| salt | pantry | 0.1 | all dishes (negligible cost) |
| pepper | pantry | 0.1 | all dishes (negligible cost) |
*Decay rates derived from FDA Cold Food Storage Chart and USDA Food Safety guidelines. Refrigerated items at 40°F, freezer items at 0°F.*

**Recipe Catalog (dishes with ingredients and prep times)**
| Dish Name | Ingredients | Base Prep Time (min) | Hidden Expected Price | Hidden Popularity | Hidden Elasticity |
|---|---|---|---|---|---|
| herb_crusted_chicken | chicken_breast(1), fresh_herbs(0.5), butter(0.5), garlic(0.2) | 25 | 18.00 | 75 | -1.2 |
| lemon_herb_salmon | salmon_fillet(1), lemons(1), fresh_herbs(0.3), olive_oil(0.2) | 20 | 22.00 | 60 | -1.5 |
| classic_steak | beef_steak(1), butter(0.3), tomatoes(0.5), eggs(1) | 18 | 28.00 | 80 | -1.8 |
| garlic_shrimp | shrimp(1), garlic(0.3), olive_oil(0.2) | 12 | 20.00 | 65 | -1.3 |
| creamy_mushroom_soup | mushrooms(2), cream(1), milk(0.5), onions(0.5) | 15 | 10.00 | 55 | -0.8 |
| garden_salad | lettuce(1), tomatoes(1), olive_oil(0.1) | 8 | 8.00 | 70 | -0.6 |
| chocolate_cake | flour(0.5), sugar(0.5), cocoa(0.3), eggs(2), butter(0.5), milk(0.3) | 30 | 8.00 | 40 | -0.5 |
*Elasticity values based on restaurant menu engineering research: higher-priced items (steak) tend to be more elastic while low-priced items (cake, salad) are more inelastic.*

**Supplier Data**
| Supplier | Ingredients Offered | Base Price Multiplier | Hidden Reliability | Hidden Quality | Hidden Delay (days) |
|---|---|---|---|---|---|
| FreshFields | All except chocolate_cake ingredients | 1.0× market | 90 | 0.95 | 1 |
| BulkGoods | All dry goods (flour, sugar, cocoa, rice, pasta, olive_oil), some produce (onions, garlic, lemons) | 0.7× market | 65 | 0.70 | 2 |
| PrimeCuts | chicken_breast, beef_steak, salmon_fillet, shrimp, butter, cream, eggs | 1.4× market | 98 | 1.00 | 0 |
| GreenLeaf | lettuce, tomatoes, mushrooms, fresh_herbs, lemons, garlic, onions | 0.85× market | 80 | 0.85 | 1 |

**Health Inspection Rubric (Hidden)**
| Condition | Points Deducted | Rationale Source |
|---|---|---|
| Spoiled ingredient used (freshness < 10) | 7 | Boston foodborne critical violation (10 pts) adjusted; NYC public health hazard (7+ pts) |
| Cleanliness < 50 at service start | 5 | Boston critical violation (7 pts); NYC critical (5+ pts) |
| Any fridge ingredient freshness < 20 | 3 | Improper cold holding — NYC critical violation (5 pts) |
| Cleanliness < 30 at service start | 10 | Pest evidence — highest risk tier |
| Staff with morale < 30 on shift | 2 per staff | Personal hygiene / fitness to work |

**Daily Overhead & Cost Constants**
| Item | Cost |
|---|---|
| Daily overhead (non-service day) | $30 |
| Daily overhead (service day) | $50 |
| Staff wage per shift | $80 |
| Staff hire fee | $200 |
| Staff severance | $100 |
| Quick clean | $20 ($10 with cleaner on shift) |
| Deep clean | $80 ($40 with cleaner on shift) |
| Ambiance investment | $100 |
| Staff training session | $50 |

**Reputation Tiers (derived from numeric reputation score)**
| Score Range | Label | Effect on Customer Volume |
|---|---|---|
| 0–19 | struggling | 0.5× base volume |
| 20–39 | acceptable | 0.8× base volume |
| 40–59 | popular | 1.0× base volume |
| 60–79 | renowned | 1.3× base volume |
| 80–100 | legendary | 1.6× base volume |