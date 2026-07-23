# TheEmptySeat — Airline Revenue Management Simulation

## 1. Direction
A travel-domain airline revenue management environment where the assistant, acting as a revenue manager for "Aether Airways," must discover hidden fare-class nesting/protection levels, route-specific no-show rates, and demand booking-curve dynamics through iterative pricing, inventory, and overbooking experiments across a small city network — filling the travel domain gap.

## 2. Overview
The assistant manages Aether Airways, a small carrier with **4 cities** (JFK, LAX, ORD, MIA) operating **6 routes** with daily flights. Each flight has **150 seats** distributed across **6 nested fare classes** (Y > B > M > H > Q > V), each with a hidden protection level — the number of seats reserved for higher-paying classes that lower classes cannot access. Over a simulation "month" of 30 days, the assistant books passengers, opens/closes fare classes, chooses whether to oversell (based on hidden no-show rates per route), and observes outcomes after each flight departure. The goal is to maximize cumulative **nett revenue** (total fare revenue minus denied boarding compensation and reputation damage penalties). The complexity spans multiple calls: each booking depletes a fare class's hidden inventory, revealing the protection levels only when a class unexpectedly closes while physical seats remain; each departure reveals the gap between bookings and actual boardings, exposing the no-show rate; and each booking-day advance reveals how the booking curve's shape shifts seasonally.

## 3. Entities

### Airline
**Purpose**: Global state container for the carrier; holds cumulative financials, reputation, and scheduling context.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `airline_name` | string | fixed | `"Aether Airways"` | Fixed identifier. |
| `current_day` | integer | 1–30 | 1 | Current simulation day. Each day, a subset of flights depart and a new booking day begins for future flights. |
| `total_revenue` | float | ≥0.0 | 0.0 | Cumulative fare revenue from all booked passengers across all departed flights. |
| `denied_boarding_cost` | float | ≥0.0 | 0.0 | Cumulative compensation paid for involuntary denied boardings. |
| `nett_revenue` | float | ≥0.0 | 0.0 | `total_revenue - denied_boarding_cost - reputation_penalty`. The score metric. |
| `reputation` | string | one of `"excellent"`, `"good"`, `"fair"`, `"poor"`, `"damaged"` | `"excellent"` | Qualitative indicator of customer goodwill. Drops if denied boardings exceed 5 per 1000 passengers over a rolling 10-day window. When `"poor"` or `"damaged"`, future demand for that airline's flights is suppressed by 10–25% (hidden multiplier). |
| `reputation_penalty` | float | ≥0.0 | 0.0 | Cumulative revenue lost to suppressed demand due to reputation damage. Tracked internally; only `nett_revenue` is visible. |
| `booking_days_remaining` | integer | 0–60 | 60 | For the most advanced scheduled flight, how many booking days remain before its departure. Set per flight, not globally. |
| `total_operations` | integer | ≥0 | 0 | Cumulative count of all state-changing operations performed. |

### City
**Purpose**: An airport node in the network.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | string | one of: `"JFK"`, `"LAX"`, `"ORD"`, `"MIA"` | — | IATA airport code. Visible. |
| `name` | string | — | — | Full city name, e.g., `"New York"`. Visible. |

### Route
**Purpose**: A directional city-pair connection with hidden demand and no-show characteristics.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `route_id` | string | format: `"JFK→LAX"` | — | Origin→Destination. Visible. |
| `origin` | string (City code) | valid city | — | Departure city. Visible. |
| `destination` | string (City code) | valid city | — | Arrival city. Visible. |
| `distance_miles` | integer | 500–3000 | — | Great-circle distance. Visible via `inspect_route()`. |
| `no_show_rate` | float | 0.02–0.15 | — | **Hidden.** Probability each booked passenger fails to show. Higher on business-heavy routes (JFK→LAX: 0.10) and lower on leisure routes (ORD→MIA: 0.03). Varies by day-of-week (Fri/Sun higher). Discovered by comparing `booked_count` to `actual_boardings` across multiple departures. |
| `demand_base` | integer | 100–300 | — | **Hidden.** Base daily demand for this route across all fare classes. Multiplied by a booking-curve factor (0.3–2.0 based on days-until-departure) and a day-of-week factor. Discovered by observing booking velocity. |
| `demand_factors` | dict | — | — | **Hidden.** Maps `days_to_departure` buckets to demand multipliers: early(60–31d):0.3, mid(30–15d):1.0, peak(14–7d):1.6, late(6–3d):1.3, last(2–0d):0.8. Only the qualitative description `"slow"`, `"moderate"`, `"high"`, `"very high"`, `"tapering"` is revealed via `inspect_booking_pace()`. |

### Flight
**Purpose**: A specific scheduled departure on a route at a specific time, with physical capacity and per-fare-class inventory.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `flight_id` | string | e.g., `"AA-1001"` | — | Unique flight number. Visible. |
| `route_id` | string (Route) | valid route | — | Route this flight operates. Visible. |
| `departure_day` | integer | 1–35 | — | Simulation day of departure. Can be in the future or past. Visible. |
| `departure_time` | string | HH:MM format | — | Local departure time. Visible. |
| `capacity` | integer | 150 | 150 | Physical seats on the aircraft. Visible. |
| `booked_count` | integer | 0–capacity+overbooking_buffer | 0 | Total passengers currently booked across all fare classes. Visible. |
| `overbooking_limit` | integer | capacity–capacity×1.15 | capacity | Maximum bookings allowed. Default = capacity + floor(capacity × route's hidden no_show_rate × 1.5). **Hidden.** The assistant sees only the current `booked_count` and whether overbooking is "available" vs. "restricted". |
| `fare_classes` | list of FareClass objects | 6 classes | — | The six fare class buckets for this flight. |
| `status` | string | one of: `"scheduled"`, `"departed"`, `"cancelled"` | `"scheduled"` | Whether the flight has departed. |
| `actual_boardings` | integer | 0–capacity | — | Number of passengers who actually showed up. Set at departure. Visible after `depart_flight()`. |
| `denied_boardings` | integer | 0–capacity | 0 | Passengers bumped involuntarily. Set at departure. Visible after `depart_flight()`. |

### FareClass
**Purpose**: A booking class bucket on a specific flight, with price, availability, and hidden protection level.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `class_code` | string | one of: `"Y"`, `"B"`, `"M"`, `"H"`, `"Q"`, `"V"` | — | Fare class letter. Y is highest (most expensive), V is lowest (cheapest). Visible. |
| `price` | integer | varies by class (see reference data) | — | Current price for this class on this flight. Visible. |
| `seats_remaining` | integer | 0–capacity | — | How many seats are still bookable in this class RIGHT NOW. Visible. When 0, the class is "closed" for booking. **Note:** `seats_remaining` does NOT equal physical seats remaining — it reflects the nested inventory after protection levels are applied. |
| `protection_level` | integer | 0–capacity | — | **Hidden.** The number of seats protected for THIS class and all higher classes. E.g., if Y protection = 10, B protection = 25, then V (lowest) can access at most capacity - 25 = 125 seats. Discovered by: booking V until it closes at, say, 125 bookings, confirming protection level. |
| `is_open` | boolean | true/false | true | Whether this class is currently accepting bookings. The assistant can manually close it via `modify_fare_class()`. |
| `cumulative_bookings` | integer | 0–capacity | 0 | Tracks total bookings made in this class for this flight. Visible. |

### Booking
**Purpose**: A record of a passenger booking transaction.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `booking_id` | string | auto-generated | — | Unique booking reference, e.g. `"BK-042"`. |
| `flight_id` | string | valid flight | — | Flight booked. |
| `fare_class` | string | valid class | — | Class booked. |
| `price_paid` | integer | >0 | — | Fare collected. |
| `is_no_show` | boolean or null | null until departure | null | Whether this passenger failed to board. Set at departure. Hidden until `depart_flight()` runs. |

### RevenueManagementSystem
**Purpose**: A meta-entity exposing analytic tools and recording probed information.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `booking_curve_observations` | list[dict] | — | [] | Accumulated records of booking velocity at various days-until-departure. Each entry: `{flight_id, days_to_departure, bookings_today, class}`. Appended by any booking or advance action. |
| `no_show_estimates` | dict | — | {} | Route → {estimated rate, observations_count}. Updated automatically after each `depart_flight()`. Visible via `analyze_performance()`. |
| `notes` | list[string] | — | [] | Free-text notes recorded by assistant. |

## 4. Tools

### `get_network_status`
**Parameters**: none
**Behavior**: Returns airline name, current_day, nett_revenue, reputation (qualitative), and a list of all cities, routes, and upcoming flights (flight_id, route, departure_day, booked_count, capacity, status).
**Return**: Dict with all visible Airline fields and lists of City/Route/Flight summaries.
**Failure**: None.

---

### `inspect_route`
**Parameters**: 
- `route_id` (string, required) — e.g., `"JFK→LAX"`

**Behavior**: Returns route_id, origin, destination, distance_miles, and a **qualitative** description of the route's usual travel pattern: e.g., `"Heavy business traffic; high last-minute demand"` for JFK→LAX, or `"Mostly leisure; books well in advance"` for ORD→MIA. Does NOT return no_show_rate or demand_base.
**Return**: Dict with visible route fields.
**Failure**: If route_id unknown: `"Unknown route. Available routes: JFK→LAX, JFK→ORD, JFK→MIA, LAX→ORD, LAX→MIA, ORD→MIA."` State unchanged.

---

### `inspect_flight`
**Parameters**:
- `flight_id` (string, required)

**Behavior**: Returns full flight details: flight_id, route_id, departure_day, departure_time, capacity, booked_count, status, and a list of all fare classes on this flight with their class_code, price, seats_remaining, cumulative_bookings, and is_open. The `seats_remaining` reflects the nested inventory after protection.
**Return**: Dict with flight and fare class details.
**Failure**: If flight_id unknown: `"Flight not found."` State unchanged.

---

### `inspect_fare_class`
**Parameters**:
- `flight_id` (string, required)
- `class_code` (string, required) — one of Y, B, M, H, Q, V

**Behavior**: Returns class_code, price, seats_remaining, is_open, cumulative_bookings, and a qualitative rule description (e.g., `"Fully refundable, no advance purchase required"` for Y; `"Non-refundable, 14-day advance purchase required, change fee $200"` for Q). Does NOT return protection_level.
**Return**: Dict with visible FareClass fields.
**Failure**: If flight_id or class_code invalid: `"Flight or fare class not found."` State unchanged.

---

### `book_passenger`
**Parameters**:
- `flight_id` (string, required)
- `class_code` (string, required)
- `quantity` (integer, default=1, 1–10)

**Behavior**: Books `quantity` passenger(s) on the specified flight in the specified fare class. Each booking:
1. Checks that the class is open (`is_open=true`) and has `seats_remaining >= quantity`. If not, returns refusal.
2. Checks that `booked_count + quantity` does not exceed the flight's `overbooking_limit`. If it would exceed, returns `"Overbooking limit reached for this flight."`
3. Checks that the flight has not already departed.
4. Decrements `seats_remaining` by `quantity`. Increments `booked_count` by `quantity`. Increments `cumulative_bookings` by `quantity`. Adds `quantity × price` to `total_revenue`.
5. Creates `quantity` new Booking records (hidden; tracked internally).
6. Records the booking event in `booking_curve_observations`.

The **key hidden behavior**: When a fare class's `seats_remaining` reaches 0, it closes. But the seats in this class are nested — if a higher class (say B) has its own remaining seats, those seats are NOT accessible to a lower class (say Q) even if physical seats exist. The assistant discovers protection levels when they try to book Q but get `"Fare class V is sold out"` while the flight still shows only 90 of 150 seats booked — meaning 60 seats are protected for higher classes.

**Return**: `"Booked 2 passenger(s) on AA-1001 in class Q. Fare collected: $500. Class Q now has 8 seats remaining."` or a refusal message.
**Failure conditions**:
- Class closed: `"Fare class V is sold out on this flight."`
- Overbooking limit: `"Booking cannot exceed the overbooking limit for this flight."`
- Flight departed: `"This flight has already departed."`
- Invalid flight/class: appropriate message.

---

### `modify_fare_class`
**Parameters**:
- `flight_id` (string, required)
- `class_code` (string, required)
- `action` (string, one of `"open"`, `"close"`, `"reprice"`)
- `new_price` (integer, optional, only for `"reprice"`)

**Behavior**: Opens, closes, or re-prices a fare class on a specific flight.
- `"close"`: Sets `is_open=false`. Any future booking attempts against this class will be refused. Does NOT refund existing bookings.
- `"open"`: Sets `is_open=true`, but only if `seats_remaining > 0` and flight hasn't departed. If `seats_remaining=0`, returns `"Cannot open a class with no remaining seats."`
- `"reprice"`: Changes the price of this class to `new_price`. The new price must be between 50% and 150% of the class's baseline price (to prevent unrealistic pricing). Recorded in `booking_curve_observations` as a pricing action. **Hidden effect**: Frequent repricing (>3 changes on the same flight within 5 booking days) triggers a hidden "customer uncertainty" penalty that reduces demand factor by 5% per additional change (cumulative).

**Return**: `"Class Y on AA-1001 is now closed."` or refusal.
**Failure**: Invalid action, invalid price range, flight already departed.

---

### `advance_booking_day`
**Parameters**:
- `days` (integer, default=1, 1–5)

**Behavior**: Advances `current_day` by `days`. For each scheduled flight that has NOT yet departed:
1. Computes new `days_to_departure` = `departure_day - current_day`.
2. Looks up the route's hidden `demand_base` and multiplies by the hidden `demand_factors[days_bucket]` × `day_of_week_multiplier` × `reputation_multiplier` (if reputation is poor/damaged) to get new demand for THIS day.
3. Distributes the demand probabilistically across open fare classes using a hidden willingness-to-pay distribution: ~10% Y, ~15% B, ~20% M, ~25% H, ~20% Q, ~10% V (simulating that only some passengers can afford each tier). If a lower class is closed, demand shifts up to the next available open class.
4. Adds bookings accordingly, decrementing fare class `seats_remaining`. If all classes are closed or full, the demand is "lost" (no booking made).
5. If any fare class reaches `seats_remaining=0`, it auto-closes.

For flights that reach `departure_day` during this advance: triggers auto-departure (see `depart_flight` behavior, but without the assistant calling it — they are notified of the results).

**Return**: A narrative summary: `"Day 15. 3 flights departed. 5 scheduled flights received new bookings. Flight AA-1001 (JFK→LAX) departed with 138 booked, 125 boarded, 0 denied. Flight AA-1003 (JFK→MIA) departed with 155 booked, 148 boarded, 5 denied — compensation cost: $2,500. Booking velocity: moderate on most routes, high on JFK→LAX."`
**Failure**: Cannot advance past day 30. `"The simulation ends at day 30. No further advances possible."`

---

### `depart_flight`
**Parameters**:
- `flight_id` (string, required)

**Behavior**: Manually triggers departure of a flight whose `departure_day == current_day`. For each booked passenger, applies the route's hidden `no_show_rate` (randomly determines no-show). Computes:
- `actual_boardings` = `booked_count - no_shows`
- `denied_boardings` = max(0, `actual_boardings - capacity`)
- If `denied_boardings > 0`: selects which passengers are denied (last to book, lowest fare class first), pays compensation = `denied_boardings × min(2 × avg_fare, 1550)` per DOT-like rules. Adds to `denied_boarding_cost`.
- If `denied_boardings > 0` and rolling 10-day denied boarding rate exceeds 5 per 1000 passengers: reduces `reputation` one level.
- Adds to `no_show_estimates` for the route: new data point to refine the estimate.
- Sets flight `status = "departed"`.

**Return**: `"Flight AA-1001 (JFK→LAX) departed. Booked: 138. Showed up: 125 (no-show rate: 9.4%). Denied: 0. Revenue added: $52,400."` or `"... Denied: 3. Compensation cost: $3,100. Total nett revenue for this flight: $49,300."`

**Failure**: If flight_id unknown, already departed, or `departure_day != current_day`: `"Flight cannot depart yet (departure is on day 18, currently day 15)."` or `"Flight already departed."`

---

### `get_revenue_report`
**Parameters**: none
**Behavior**: Returns nett_revenue, total_revenue, denied_boarding_cost, reputation_penalty, reputation, total_operations, and a per-flight breakdown of departed flights (flight_id, booked, boarded, denied, revenue, compensation).
**Return**: Dict.
**Failure**: None.

---

### `analyze_performance`
**Parameters**:
- `route_id` (string, optional) — if omitted, returns all routes.

**Behavior**: Returns for the specified route(s):
- Number of departed flights on this route
- Average booked_count per flight
- Average actual_boardings per flight
- Average no_show_rate observed (computed from all departed flights on this route)
- Estimated no_show_rate (the algorithm's current best guess, updated each departure)
- Booking curve observations: for each days-before-departure bucket, the average daily bookings observed.

The longer the assistant waits to call this, the more data it accumulates.

**Return**: Dict with route performance data.
**Failure**: If route_id unknown: `"Route not found."`

---

### `check_booking_pace`
**Parameters**:
- `flight_id` (string, required)

**Behavior**: Returns a qualitative assessment of booking velocity for this flight: `"Pace: [slow/moderate/rapid/very rapid]. Days until departure: 12. Booked: 65/150."` and a short narrative: `"At current pace, this flight is on track to reach 92% load factor. Business class (Y, B) bookings are below typical levels."`
**Return**: String.
**Failure**: Invalid flight_id.

---

### `record_note`
**Parameters**:
- `note_text` (string)

**Behavior**: Appends free-text note to `RevenueManagementSystem.notes`. Not interpreted by environment. Returns `"Note recorded."`
**Failure**: None.

## 5. Hidden Mechanics

### Rules

#### Rule R1 — Fare Class Nesting and Protection Levels (Lifecycle / State-Gated)
**What is hidden**: Each flight's 6 fare classes (Y→V) are nested — lower classes share a pool of seats that is capped by the protection levels of higher classes. For example, if class B has a protection level of 40, that means 40 seats are reserved for class B and Y only; class V (lowest) cannot access those 40 seats even if they remain empty. The protection levels are set per flight at initialization and range from small (Y: 5 seats) to large (cumulative: B:20, M:45, H:80, Q:120, V:150). The assistant knows neither the per-class protection levels nor the nesting structure.

**How it is discovered**: The assistant books passengers in the lowest class (V) repeatedly. At some point, `book_passenger` returns `"Fare class V is sold out"` even though `inspect_flight` shows the flight is only 80% booked (e.g., 120 of 150 seats booked). The assistant now knows that 30 seats are protected for higher classes. By then booking Q until it closes and comparing the cumulative bookings, they can infer the Q protection level. Repeating this across classes maps the entire protection ladder. A more advanced probe: book V until closure, note the count at closure, then open V again (if it had auto-closed due to reaching 0 seats) — actually, V won't reopen because it truly has 0 remaining in its bucket (as distinct from the higher classes' protected seats).

**Downstream consequence**: Knowing the protection levels lets the assistant make informed overbooking and pricing decisions. Without this knowledge, they might close a high-value class too early (thinking seats are scarce) or keep a low class open too long (overselling cheap seats that displace higher-yield later bookings). The hidden cost of ignorance is a 10–20% revenue loss compared to optimal.

#### Rule R2 — Booking Curve Demand Shape (Lifecycle / Time-Gated)
**What is hidden**: Demand for each route follows a hidden S-curve over the 60-day booking horizon: early(60–31d): 0.3×, mid(30–15d): 1.0×, peak(14–7d): 1.6×, late(6–3d): 1.3×, last(2–0d): 0.8×. The shape differs by route — business routes (JFK→LAX) have higher late-stage multipliers (2.0× in peak), while leisure routes (ORD→MIA) have higher early multipliers (0.6× early). The assistant only sees a qualitative label (`"slow"`, `"moderate"`, `"high"`) via `check_booking_pace()`.

**How it is discovered**: The assistant calls `advance_booking_day()` and observes how many bookings each flight receives per day at different points in the horizon. On day 60 (60 days before departure), booking 2 passengers on JFK→LAX might be normal; on day 20 (20 days before), booking 18 passengers in one day is normal. By mapping booking velocity over time across multiple flights on the same route, the assistant can infer the curve's shape. `analyze_performance()` helps by aggregating historical booking-pace observations.

**Downstream consequence**: A mistaken belief about the booking curve leads to bad timing decisions. If the assistant thinks demand will stay low and keeps cheap V and Q classes open, they may sell all seats cheap before peak demand hits — losing the opportunity to sell those seats at higher Y/B prices when business travelers flood in. If they think demand will spike but it doesn't, they may hold seats too long and depart with empty seats. Correct inference lets them match class availability to the demand wave.

#### Rule R3 — No-Show Rate Variance by Route and Day-of-Week (Lifecycle / State-Gated)
**What is hidden**: Each route has a hidden `no_show_rate` that varies by day-of-week. Business routes (JFK→LAX) average 10% no-show overall, rising to 14% on Friday departures (business travelers changing plans) and 6% on Tuesday. Leisure routes (ORD→MIA) average 3% no-show, rising to 5% on Sunday, but only 2% on Wednesday. The assistant cannot see these rates directly.

**How it is discovered**: The assistant books flights and then calls `depart_flight()`. The post-departure report shows `"Booked: 138. Showed up: 125 (no-show rate: 9.4%)."` One observation gives a noisy signal. By departing multiple flights on the same route and same day-of-week, and aggregating via `analyze_performance()`, the assistant gets a statistically reliable estimate. The estimate becomes more precise with each additional departure observation.

**Downstream consequence**: Without knowing the no-show rate, the assistant cannot safely oversell. If they oversell JFK→LAX by 10 seats expecting 10% no-shows, but the actual no-show is 6% (Tuesday departure), they incur denied boarding costs of ~$3,100. If they don't oversell JFK→LAX on a Friday (14% no-show), they depart with 6 empty seats that could have been sold to standby passengers (revenue loss ~$2,000+). The hidden rates make overbooking a genuine discovery problem rather than a formula.

### Constraints

#### Constraint C1 — Cumulative Denied Boarding Compensation Budget (Shared Accumulation)
**What is hidden**: The airline has no explicit "budget" line item for denied boarding compensation, but every involuntary denied boarding costs `min(2 × avg_fare, $1,550)` per passenger (mirroring 14 CFR §250.5). This subtracts directly from `nett_revenue`. Additionally, if the rolling 10-day denied boarding rate exceeds 5 per 1000 passengers, `reputation` drops one notch (excellent→good→fair→poor→damaged). At `"poor"` or `"damaged"`, future demand on ALL flights is suppressed by 10–25% (hidden multiplier in the booking generation logic).

**How it is discovered**: The assistant calls `depart_flight()` and sees compensation deducted. The first time it happens, the report says `"Denied: 3. Compensation cost: $3,100."` The assistant can track this via `get_revenue_report()`. The reputation drop is visible via `get_network_status()` which shows the qualitative label changing. But the demand suppression effect is only observable indirectly: after reputation drops, future `advance_booking_day()` calls produce fewer bookings than expected for the same route/day/days-before-departure combination. The assistant must compare pre-drop and post-drop booking velocities to quantify the effect.

**Downstream consequence**: The assistant faces a trade-off on every flight: overbook aggressively (more revenue from filled seats but risk of compensation costs and reputation damage) or conservatively (lower revenue but safe). The constraint becomes tighter as the simulation progresses because each denied boarding event narrows future margins. At "damaged" reputation, demand is suppressed 25% — a severe penalty that can wipe out an entire day's profit.

#### Constraint C2 — Frequent Fare Repricing Penalty (Shared Accumulation)
**What is hidden**: If the assistant calls `modify_fare_class(..., action="reprice", ...)` more than 3 times on the same flight within any 5-day window, a hidden "customer uncertainty" penalty activates. For each additional reprice beyond 3, the flight's demand factor is reduced by 5% for the remainder of its booking horizon. This penalty is cumulative per flight (but not across flights). The penalty does not reset — once triggered, it persists until departure.

**How it is discovered**: The assistant changes prices aggressively (say, 5 times in 3 days on AA-1001). On the next `advance_booking_day()`, booking velocity for AA-1001 is noticeably lower than on comparable flights (same route, same days-before-departure, same reputation level). By comparing against a control flight that wasn't repriced, the assistant can infer that frequent changes hurt demand. The `check_booking_pace()` output may subtly note: `"Booking velocity is lower than typical for this route and time horizon"` without stating the cause.

**Downstream consequence**: The assistant is discouraged from making many small price adjustments. Instead, they must gather enough data to set a good price and stick with it — or absorb the penalty. This mirrors real-world airline practice where fare changes are batched and deliberate, not continuous.

## 6. Reference Data

### Routes Table (6 routes)

| Route ID | Origin | Destination | Distance (mi) | Hidden no_show_rate (base) | Hidden demand_base | Travel pattern description |
|---|---|---|---|---|---|---|
| JFK→LAX | JFK | LAX | 2,475 | 0.10 | 280 | "Heavy business traffic; high last-minute demand" |
| JFK→ORD | JFK | ORD | 740 | 0.07 | 220 | "Mixed business and leisure; steady demand" |
| JFK→MIA | JFK | MIA | 1,090 | 0.05 | 200 | "Leisure-heavy; books earlier in advance" |
| LAX→ORD | LAX | ORD | 1,750 | 0.08 | 210 | "Moderate business; some leisure" |
| LAX→MIA | LAX | MIA | 2,340 | 0.04 | 180 | "Primarily leisure with seasonal peaks" |
| ORD→MIA | ORD | MIA | 1,200 | 0.03 | 160 | "Mostly leisure; books well in advance" |

### Day-of-Week No-Show Multipliers (hidden, applied to base no_show_rate)

| Day | Business routes (JFK→LAX, JFK→ORD, LAX→ORD) | Leisure routes (JFK→MIA, LAX→MIA, ORD→MIA) |
|---|---|---|
| Mon | 0.9 | 1.0 |
| Tue | 0.7 | 0.8 |
| Wed | 0.8 | 0.7 |
| Thu | 1.1 | 1.0 |
| Fri | 1.4 | 1.2 |
| Sat | 1.2 | 1.5 |
| Sun | 1.3 | 1.8 |

### Fare Class Reference Table (baseline prices)

| Class | Baseline Price | Typical Restrictions (visible via inspect_fare_class) | Representative Earning Rate |
|---|---|---|---|
| Y | $800 | "Fully refundable, no advance purchase required, no change fee" | 100% miles |
| B | $600 | "Fully refundable, no advance purchase, $100 change fee" | 100% miles |
| M | $450 | "Non-refundable, 7-day advance purchase, $200 change fee" | 75% miles |
| H | $350 | "Non-refundable, 14-day advance purchase, $200 change fee" | 50% miles |
| Q | $250 | "Non-refundable, 21-day advance purchase, $300 change fee" | 50% miles |
| V | $150 | "Non-refundable, 30-day advance purchase, no changes, no miles" | 0% miles |

### Initial Protection Levels per Flight (hidden; identical across all flights)

| Class | Protection Level (cumulative seats reserved for this class AND all higher classes) | Meaning for lower classes |
|---|---|---|
| Y | 5 | 5 seats only Y can access |
| B | 20 | 20 seats only Y and B can access |
| M | 50 | 50 seats only Y, B, M can access |
| H | 85 | 85 seats only Y, B, M, H can access |
| Q | 125 | 125 seats only Y, B, M, H, Q can access |
| V | 150 | All 150 seats accessible to all classes (V is the lowest) |

So V's `seats_remaining` starts at 150 - 125 = 25. Q's starts at 125 - 85 = 40. H's at 85-50=35. M's at 50-20=30. B's at 20-5=15. Y's at 5.

### Flight Schedule (for a typical simulation run, 30 days)

| Flight ID | Route | Departure Day | Departure Time | Day of Week (example) |
|---|---|---|---|---|
| AA-1001 | JFK→LAX | 3, 10, 17, 24 | 08:00 | Various |
| AA-1002 | JFK→LAX | 6, 13, 20, 27 | 18:00 | Various |
| AA-1003 | JFK→MIA | 2, 9, 16, 23, 30 | 09:30 | Various |
| AA-1004 | JFK→ORD | 4, 11, 18, 25 | 07:00 | Various |
| AA-1005 | LAX→ORD | 3, 10, 17, 24 | 11:00 | Various |
| AA-1006 | LAX→MIA | 5, 12, 19, 26 | 14:00 | Various |
| AA-1007 | ORD→MIA | 4, 11, 18, 25 | 06:30 | Various |
| AA-1008 | JFK→LAX | 8, 15, 22, 29 | 12:00 | Various |
| AA-1009 | JFK→ORD | 7, 14, 21, 28 | 17:00 | Various |
| AA-1010 | LAX→ORD | 6, 13, 20, 27 | 09:00 | Various |
| AA-1011 | JFK→MIA | 5, 12, 19, 26 | 16:00 | Various |
| AA-1012 | ORD→MIA | 8, 15, 22, 29 | 11:30 | Various |

Total: ~48 flights across the 30-day simulation (12 flight numbers × ~4 departures each, departing every 7 days).

### Booking Curve Demand Factors by Days-Until-Departure (hidden per route type)

| Days Before Departure | Business route multiplier | Leisure route multiplier |
|---|---|---|
| 60–31 | 0.3 | 0.6 |
| 30–15 | 1.0 | 1.0 |
| 14–7 | 1.8 | 1.3 |
| 6–3 | 1.5 | 1.0 |
| 2–0 | 0.9 | 0.5 |

### Willingness-to-Pay Distribution (hidden; fraction of demand that will book at each class if open)

| Class Y | Class B | Class M | Class H | Class Q | Class V |
|---|---|---|---|---|---|
| 5% | 10% | 20% | 25% | 25% | 15% |

If a class is closed, its fraction shifts proportionally to the next higher open class (simulating buy-up behavior).