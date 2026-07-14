# FareHarbor — Airline Fare Rule Discovery Environment

## 1. Direction

A **Travel** domain environment filling the **adjacent systems** and **mechanics gap**: unlike ChokePoint's single-constraint bottleneck search or ContainmentDesk's sequential public-health workflow, FareHarbor requires the agent to reverse-engineer a multi-constraint fare logic system (advance purchase, minimum stay, nested inventory, day-of-week restrictions, blackout dates, and hidden-city pricing anomalies) where each booking attempt reveals more about the hidden rule set and successive attempts narrow what remains possible.

## 2. Overview

The agent plays the role of a travel consultant who receives a *ClientBrief* containing a desired origin, destination, preferred departure date, flexibility window, passenger count, and maximum budget. The environment simulates a single-airline domestic US booking system with 8–14 hidden fare classes per flight leg, each governed by rules modeled on real ATPCO fare categories (Categories 2, 3, 5, 6). The agent searches flights, inspects fare availability, probes fare rules by attempting bookings, and must infer the hidden constraints to find a combination — possibly involving multi-segment itineraries, connecting flights, or hidden-city (skiplag) bookings — that satisfies the client at minimal cost. The inventory is nested and depletes as bookings are made: one agent's booking drains seats from a fare bucket, closing it for all future attempts on that flight.

## 3. Entities

### 3.1 `FareHarborState`
Global environment state.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `current_date` | integer 1–365 | 1 ≤ d ≤ 365 | 1 | Current simulated day of the year (day 1 = Jan 1). Advanced by `advance_date`. |
| `is_active` | boolean | — | true | False once the booking is successfully made and confirmed, or after 200 tool calls. |
| `total_calls` | integer | 0–200 | 0 | Total tool calls so far. |
| `call_limit` | integer | fixed at 200 | 200 | Maximum calls before the episode ends as a loss. |
| `airline_code` | string | fixed | "HA" | Three-letter airline code for the environment (Harbor Air). |
| `booking_counter` | integer | auto-increment | 0 | Incremented each time a booking record is created. |

### 3.2 `ClientBrief`
Received at episode start. Describes the traveler's requirements.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `brief_id` | string | fixed per episode | `"brief_01"` | Unique identifier. |
| `origin` | string | IATA airport code | — | Departure city airport code. |
| `destination` | string | IATA airport code | — | Arrival city airport code. |
| `preferred_departure_date` | integer | 1–365 | — | The client's first-choice departure day of year. |
| `flexibility_days` | integer | 0–7 | — | How many days before/after the preferred date the client can travel. |
| `max_budget` | float | 0–2000 | — | Maximum total price the client will pay per passenger. |
| `passenger_count` | integer | 1–4 | — | Number of seats needed. |
| `trip_type` | string | `"one_way"` or `"round_trip"` | — | Whether the client needs a return flight. |
| `return_date` | integer (nullable) | 1–365, required if trip_type="round_trip" | null | Preferred return date (day of year). |
| `preference` | string | `"direct_only"`, `"any"` | `"any"` | Whether connections are acceptable. |

### 3.3 `Flight`
A scheduled flight leg.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `flight_id` | string | unique | — | e.g., "HA123" |
| `origin` | string | IATA airport code | — | Departure airport. |
| `destination` | string | IATA airport code | — | Arrival airport. |
| `departure_time` | string | HH:MM 24h | — | Scheduled departure time. |
| `arrival_time` | string | HH:MM 24h | — | Scheduled arrival time. |
| `duration_minutes` | integer | >0 | — | Flight time in minutes. |

### 3.4 `FareClass`
A hidden-in-plain-sight pricing bucket on a specific flight on a specific date.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `fare_class_id` | string | unique | — | e.g., "HA123_42_Q" (flight_id + departure_day + booking_code) |
| `flight_id` | string | FK → Flight | — | The flight this fare applies to. |
| `departure_day` | integer | 1–365 | — | The calendar day of departure. |
| `booking_code` | string | one letter A–Z | — | The fare class letter: Y, B, M, H, Q, V, L, K, T, G, N, S, E. |
| `base_price` | float | >0 | — | Per-passenger base price in USD. |
| `seats_remaining` | integer | 0–9 | — | Seats available in this bucket. Capped at 9 for display; actual value up to 40. When 0, the bucket is closed. |
| `advance_purchase_days` | integer | 0–30 | 0 | Minimum days before departure this fare can be booked. Hidden from direct display. |
| `min_stay_days` | integer | 0–21 | 0 | For round-trip: minimum days between outbound and return departure. Hidden. |
| `day_of_week_restriction` | string (nullable) | `"weekday"`, `"weekend"`, null | null | If set, travel on the outbound leg is restricted to those days. Hidden. |
| `is_blacked_out` | boolean | — | false | If true, this fare class is unavailable on this date regardless of seats_remaining. Hidden. |
| `is_hidden_city_candidate` | boolean | — | false | If true, this fare is priced lower than the direct fare to an intermediate point on the same routing. Hidden. |

### 3.5 `Itinerary`
A multi-segment journey assembled by the agent for booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `itinerary_id` | string | auto-generated | — | Assigned when `build_itinerary` is called. |
| `segment_flights` | list[string] | FK → Flight.flight_id | — | Ordered list of flight IDs. |
| `segment_dates` | list[int] | 1–365 | — | Departure day for each segment. |
| `selected_fare_classes` | dict[string, string] | maps flight_id→booking_code | — | Agent's choice of fare class per segment. |
| `total_price` | float | computed | — | Sum of base prices across segments × passenger_count. |
| `status` | string | `"draft"`, `"priced"`, `"confirmed"` | `"draft"` | Lifecycle of the itinerary. |

### 3.6 `BookingRecord`
A confirmed booking stored in the system.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `booking_id` | string | auto-generated | — | e.g., "BK-0001" |
| `itinerary_id` | string | FK → Itinerary | — | The confirmed itinerary. |
| `total_charged` | float | >0 | — | Total amount charged. |
| `booking_day` | integer | 1–365 | — | Day of year when booking was made. |
| `is_skiplagged` | boolean | — | false | True if the agent intentionally built this as a hidden-city booking. |
| `consequences_triggered` | boolean | — | false | If skiplagged, whether the airline has detected the pattern. |

## 4. Tools

### 4.1 `view_client_brief`
No parameters. Returns the full `ClientBrief` object (origin, destination, preferred_departure_date, flexibility_days, max_budget, passenger_count, trip_type, return_date, preference). No side effects. Always succeeds.

### 4.2 `search_flights`
Searches for available non-stop flights between an origin and destination on a specific day.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `origin` | string | required | IATA airport code of departure airport. |
| `destination` | string | required | IATA airport code of arrival airport. |
| `departure_day` | integer | required | Day of year (1–365) to search. |

**Behavior:** Returns a list of `Flight` objects operating on that route and day, each showing flight_id, origin, destination, departure_time, arrival_time, duration_minutes. **Does not** return prices or fare classes — the agent must call `get_fares` separately.

**Failure conditions:**
- Unknown/invalid airport code → returns informative message with list of supported airport codes; state unchanged.
- `departure_day` out of range (1–365) → returns error message; state unchanged.
- No flights operate on that route/day → returns empty list; state unchanged.

### 4.3 `get_fares`
Retrieves visible fare class information for a specific flight on a specific date.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flight_id` | string | required | The flight to inspect. |
| `departure_day` | integer | required | The specific departure date. |

**Behavior:** Returns a list of available fare classes, each showing: `booking_code` (the letter), `base_price`, and `seats_remaining` (capped at 9). **Does not** show advance_purchase_days, min_stay_days, day_of_week_restriction, or is_blacked_out — these are hidden. Only fare classes with `seats_remaining > 0` and `is_blacked_out == false` and where `current_date` satisfies the advance purchase requirement are returned. (Note: if advance purchase hides a fare, it simply does not appear in the list — the agent must infer its existence by observing price gaps). Always succeeds for valid flight_id.

**Failure conditions:**
- `flight_id` not found → error message; state unchanged.
- `departure_day` does not match a scheduled operation for that flight → error message.

### 4.4 `search_connecting`
Searches for connecting itineraries (two flights) between origin and destination on a given date, with a minimum connection time of 45 minutes.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `origin` | string | required | Departure airport. |
| `destination` | string | required | Arrival airport. |
| `departure_day` | integer | required | Day of the first leg. |

**Behavior:** Returns a list of possible two-leg itineraries where the first leg arrives at a hub at least 45 minutes before the second leg departs. Each result includes flight_id for both legs, departure/arrival times, total duration, and a `via` hub airport code. **No prices** — the agent must call `get_fares` on each leg individually.

**Failure conditions:**
- Same as `search_flights` for invalid codes/dates.
- No connecting itineraries found → returns empty list.

### 4.5 `build_itinerary`
Assembles a draft itinerary from selected flights, dates, and fare class choices.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flights` | list[string] | required | Ordered list of flight_ids. |
| `departure_days` | list[int] | required | Departure day for each flight (same length as flights). |
| `fare_classes` | list[string] | required | Fare class booking code for each flight (e.g., `["Q", "H"]` for a 2-leg itinerary). |

**Behavior:** Validates that:
1. All fare classes exist on their respective flight+date and have `seats_remaining > 0`.
2. For round-trip itineraries (implicitly detected when the first segment origin == final segment destination), checks are deferred to `price_itinerary`.
Creates an `Itinerary` with status `"draft"` and returns the itinerary_id and per-passenger subtotal of base prices (without applying min_stay/advance_purchase yet).

**Failure conditions:**
- Any flight_id unknown → error; state unchanged.
- Any fare class not found on its flight+date → error with message "Fare class [code] not available on flight [id] on day [day]"; state unchanged.
- Any fare class has `seats_remaining == 0` at time of call → error with message "Fare class [code] sold out"; state unchanged.
- `flights` and `fare_classes` length mismatch → error; state unchanged.
- Departure days not monotonically non-decreasing (return cannot depart before outbound) → error; state unchanged.

### 4.6 `price_itinerary`
Attempts to fully price a draft itinerary — this is where hidden rules are checked.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `itinerary_id` | string | required | ID of a draft itinerary. |

**Behavior:** Runs the full set of hidden fare rules:
1. **Advance Purchase Check**: For each segment, if `current_date > departure_day - advance_purchase_days`, the fare is invalid → price fails.
2. **Day-of-Week Restriction**: If the fare's departure day of week (Mon=0…Sun=6) violates the restriction → price fails.
3. **Blackout Date Check**: If `is_blacked_out == true` on any fare → price fails.
4. **Minimum Stay Check** (round-trip only): If `return_date - outbound_date < min_stay_days` of the outbound fare → price fails.
5. **Inventory Hold**: Decrements `seats_remaining` by `passenger_count` for each selected fare class (temporary hold, not a confirmed booking). If any bucket has fewer seats than needed → price fails and holds are released.

On success: Sets itinerary status to `"priced"`, stores the computed total, and returns a breakdown: price per passenger, total, and per-segment fare class details (including the fare basis code string like "Q14NR" — revealing the booking code, advance purchase days, and restrictions).

**Failure conditions:**
- Itinerary not found or not in `"draft"` status → error; state unchanged.
- **Advance purchase violation**: Returns message "Pricing failed: fare [code] on flight [id] requires [N]-day advance purchase (booked [M] days before departure)" — state unchanged, itinerary remains draft.
- **Day-of-week restriction**: Returns "Pricing failed: fare [code] on flight [id] restricted to [weekday/weekend] travel" — state unchanged.
- **Blackout date**: Returns "Pricing failed: fare [code] is not available on [date] (blackout date)" — state unchanged.
- **Minimum stay violation** (round-trip): Returns "Pricing failed: fare [code] requires minimum stay of [N] days (return date [date] — outbound date [date] = [M] days)" — state unchanged.
- **Insufficient seats**: Returns "Pricing failed: only [N] seats remaining in fare class [code] on flight [id]" — state unchanged.
- **Hidden city violation** (specific to round-trip context): Not applicable; hidden-city applies to booking only.

### 4.7 `confirm_booking`
Confirms a priced itinerary, deducting seats from all fare classes permanently.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `itinerary_id` | string | required | ID of a priced itinerary. |

**Behavior:** Deducts `passenger_count` from `seats_remaining` for each fare class used in the itinerary. Sets the itinerary status to `"confirmed"`. Creates a `BookingRecord`. Checks if total price ≤ `max_budget`. If yes and the booking meets or beats any previously discovered hidden-city opportunity, the environment records this for the win condition.

**Success return:** `booking_id`, `total_charged`, `status: "confirmed"`, `price_within_budget: true/false`.

**Failure conditions:**
- Itinerary not priced → error "Itinerary must be priced first"; state unchanged.
- Any fare class now has `seats_remaining < passenger_count` (race condition — another booking depleted it) → error "Inventory changed — fare class [code] no longer has enough seats"; itinerary reverts to draft, no seats deducted.
- Price exceeds client's `max_budget` → **warning** but booking still goes through (the client may accept it, but the agent has not met the budget constraint). Returns `price_within_budget: false`.

### 4.8 `search_hidden_city`
A special tool that searches for hidden-city ticketing opportunities: itineraries where the agent's intended destination is a connection point on a cheaper through-flight.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `intended_destination` | string | required | The client's actual destination airport. |
| `origin` | string | required | Departure airport. |
| `departure_day` | integer | required | Departure date. |

**Behavior:** Searches for flights from `origin` to any airport `X` (farther than intended_destination) that connect through `intended_destination`. Returns results where the price to `X` is cheaper than the price to `intended_destination` alone. Each result shows: the through-flight itinerary (origin → intended_destination → X), total price, and savings compared to booking to intended_destination directly.

**Failure conditions:**
- No hidden-city opportunities found → returns empty list; state unchanged.
- Invalid airport codes → error; state unchanged.

### 4.9 `advance_date`
Advances the global clock forward.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `days` | integer | required | Number of days to advance (1–30). |

**Behavior:** Increments `current_date`. If the new date passes a departure date for any held (priced but not confirmed) itinerary, those holds expire and the itinerary reverts to draft. Can be used to test advance-purchase boundaries: if `current_date` is too close to departure, cheap fares disappear from `get_fares` results.

**Failure conditions:**
- `days` out of range → error; state unchanged.
- Advancing past a departure date for a held itinerary → not a hard failure; system returns warning about expired holds.

### 4.10 `view_calendar`
Displays a calendar view for a given month.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `month` | integer | 1–12 | Month to display. |

**Behavior:** Returns a calendar for the specified month showing each day's day-of-year number, day-of-week name, and a flag `is_blackout` if any fare classes have blackouts on that date. The blackout flag appears only if the agent has already discovered a blackout on that date via a failed `price_itinerary` call. No side effects.

**Failure conditions:**
- Month out of range → error; state unchanged.

## 5. Hidden Mechanics

### 5.1 Rules

#### Rule 1: Advance Purchase Ladder (ATPCO Category 5)
**What is hidden:** Each fare class has a hidden `advance_purchase_days` threshold. Only Y and B class have 0 days; the cheaper the fare class, the further in advance it must be booked. A typical ladder: Y(0), B(0), M(3), H(7), Q(14), V(14), L(21), K(21), T(30), G(30).

**How it is discovered:** The agent calls `get_fares` for a flight 5 days before departure and sees fares at $199 (class V) and $249 (class H). After `advance_date(10)`, the agent calls `get_fares` again for the same flight (now 15 days before departure) and sees the same fares plus additional cheaper entries at $149 (class L) and $119 (class K) that were previously absent. The disappearance/appearance of fare classes as `current_date` moves reveals the advance-purchase thresholds. Alternatively, the agent calls `build_itinerary` with the cheap $119 fare and `price_itinerary` fails with "requires 21-day advance purchase (booked 5 days before departure)".

**Consequence:** The agent cannot book the cheapest fare for last-minute clients. Either the agent must advance the date to a further-out departure to test cheaper fares, or must choose more expensive fare classes that have no advance-purchase requirement. This forces the agent to plan ahead or pay more.

#### Rule 2: Minimum Stay for Round-Trip (ATPCO Category 6)
**What is hidden:** Cheap round-trip fares require a minimum number of days between the outbound and return departures, often structured to force a Saturday night stay (e.g., if outbound is Friday, return must be Sunday or later — minimum stay 2 days, but Saturday is day-of-week blocked). The cheaper the fare, the longer the minimum stay.

**How it is discovered:** The agent has a round-trip client. The agent searches, finds cheap Q-class fares at $139 each way. Agent calls `build_itinerary` with outbound on day 42 (Tuesday) and return on day 44 (Thursday) using Q-class for both. `price_itinerary` fails with "fare Q requires minimum stay of 3 days (return day 44 - outbound day 42 = 2 days)". The agent adjusts the return to day 46 (Saturday) and pricing succeeds. The agent learns that Q-class has a 3-day minimum stay. The specific threshold varies by fare class (Y=0, B=0, M=1, H=2, Q=3, V=3, L=7, K=7, T=10, G=14).

**Consequence:** The agent must search for valid outbound/return date combinations that satisfy both the client's date preferences and the minimum stay constraints of the selected fare classes. This forces exploration of multiple date pairs.

#### Rule 3: Day-of-Week Restrictions (ATPCO Category 2)
**What is hidden:** The cheapest fare classes (L, K, T, G) may restrict travel to certain days of the week. Common patterns: cheapest fares only valid on Tuesday, Wednesday, Thursday travel ("weekday restriction"). Some may only be valid on Saturday ("weekend saver").

**How it is discovered:** The agent finds a great price on a K-class fare ($119) for a Monday departure. `build_itinerary` succeeds but `price_itinerary` fails with "fare K restricted to weekday travel (Monday is a weekday... or is it?)". Actually the restriction might say "restricted to Tuesday-Thursday travel". The agent tests: books Wednesday → works; books Friday → fails with different restriction. By mapping which departure days succeed for the same fare class, the agent deduces the day-of-week restriction pattern.

**Consequence:** Even if the advance-purchase and minimum-stay rules are satisfied, a specific day-of-week can block the cheapest fares. The agent must search across multiple departure dates within the client's flexibility window to find a day that satisfies the restriction.

#### Rule 4: Blackout Dates / Seasonality (ATPCO Category 3)
**What is hidden:** Certain dates (holiday periods, peak travel days) have no cheap fare availability. The fare classes exist and have seats assigned, but `is_blacked_out=true` makes them invisible to `get_fares` and causes `price_itinerary` to fail.

**How it is discovered:** The agent searches a December 22 departure and sees only M-class ($249) and above — no Q, V, L, K, T, G classes appear at all. The agent searches December 15 and sees the full fare ladder including G-class ($99). After advancing date and checking multiple dates, the agent realizes that December 20–January 3 have systematically missing cheap fare classes. Alternatively, the agent tries to book a cheap fare on December 22 and `price_itinerary` fails with "fare Q is not available on day 356 (blackout date)".

**Consequence:** The agent discovers that certain weeks of the year (holiday seasons) have no cheap fares at all. To meet the client's budget, the agent must either choose a completely different date outside the blackout period, or accept a more expensive fare class.

#### Rule 5: Hidden-City (Skiplag) Pricing Anomaly
**What is hidden:** Due to airline O&D (origin & destination) revenue management, a flight from A to B (hub) to C may be priced *lower* than a non-stop from A to B, even though B is the connection point and the passenger's actual desired destination. The hidden `is_hidden_city_candidate` flag marks fare classes where this anomaly exists.

**How it is discovered:** The agent has a client who wants JFK → ORD (Chicago). `search_flights` returns non-stop options with cheapest at $249 (Q class). `search_connecting` shows JFK → ORD → DEN itineraries. The agent calls `search_hidden_city(origin=JFK, intended_destination=ORD, departure_day=42)` and discovers that JFK→ORD→DEN can be booked for $179 total — $70 cheaper than the non-stop. The agent uses `search_flights` to verify DEN-bound flight has a stop in ORD. The agent then `build_itinerary` with just the first segment JFK→ORD (not the ORD→DEN segment), `confirm_booking` it. The system records this as a skiplagged booking.

**Consequence:** The agent can save money by booking a longer itinerary than needed and skipping the final leg. However, this triggers `consequences_triggered`. For the win condition, the system checks whether the agent found the *best possible price* — if a hidden-city option exists and the agent didn't find it, the agent fails to achieve "optimal booking." However, if the agent skiplags, the system records that the agent discovered this mechanic.

#### Rule 6: Fare Class Depletion (Nested Inventory Depletion)
**What is hidden:** Fare classes are nested (Y > B > M > H > Q > V > L > K > T > G). Seats in cheaper classes are a shared pool with more expensive ones. When the agent books seats, `seats_remaining` decrements only for the booked class, but the total allocatable seats across all classes is controlled by a hidden nested inventory model. If cheaper classes deplete, the agent must book a higher class — but also, the same seat counted in Q is also counted in H, M, B, and Y (overlapping allocation).

**How it is discovered:** The agent sees `get_fares` showing V class with 9 seats at $159, L class with 9 seats at $139. The agent books 4 seats in L class. Immediately after, `get_fares` shows L class with 5 seats... but V class now shows 9 seats (unchanged). The agent books 5 more seats in L class. Now L class shows 0 seats. But V class also now shows only 4 seats (because those 5 L-class bookings consumed from the shared pool that V also draws from). The agent observes that depleting one cheap class can affect availability of adjacent classes. This is a more subtle mechanic the agent may discover by making sequential bookings and re-checking availability.

**Consequence:** The agent cannot blindly assume fare classes are independent silos. Booking the cheapest class aggressively can close adjacent cheap classes sooner. For multi-passenger bookings (passenger_count > 1), the agent must check that enough seats exist in the target class.

### 5.2 Constraints

#### Constraint A: Client Budget
The client's `max_budget` is a hard ceiling for *optimal completion*. Each fare class the agent probes and prices either succeeds (if it meets all hidden rules) or fails, revealing a piece of the rule system. Every `confirm_booking` call that exceeds the budget still creates a booking but marks `price_within_budget: false`. The primary win condition requires a booking with `price_within_budget: true`. Since cheaper fares have stricter hidden rules (longer advance purchase, longer minimum stay, day-of-week restrictions), the budget constraint forces the agent to find a combination of departure date, fare class, and (for round-trip) return date that simultaneously satisfies all hidden rules while staying under budget.

#### Constraint B: Fare Class Inventory (Shared Pool)
Every `confirm_booking` permanently reduces `seats_remaining` in the booked fare class for that flight+date. Because of nested inventory, depleting one class can indirectly close nearby classes. If the agent books too many cheap seats early, those fare classes become unavailable for additional passengers. For multi-passenger bookings (passenger_count=3 or 4), the agent must verify that enough seats remain — and may need to switch to a more expensive fare class if inventory has been consumed. This also means the agent cannot "reuse" the same flight+date for multiple test bookings without consuming inventory.

#### Constraint C: Advance Date (Clock Movement)
`advance_date` moves `current_date` forward. As the current date approaches a flight's departure, fare classes with advance-purchase requirements disappear from `get_fares`. This is irreversible — `advance_date` only moves forward. If the agent advances the clock too far (e.g., to test blackout dates in December), previously available cheap fares for nearer-term departures may become unavailable. The agent must balance exploration (testing different dates/rules) against leaving enough time to book before advance-purchase windows close.

#### Constraint D: Call Limit (200 total calls)
Every `get_fares`, `build_itinerary`, `price_itinerary`, `confirm_booking`, `advance_date`, `search_flights`, `search_connecting`, `search_hidden_city`, `view_calendar`, and `view_client_brief` call consumes one unit from the 200-call budget. Because the agent typically needs 3–5 calls to explore each single date+route combination (search → get_fares → build → price → maybe adjust), the call budget limits how many hypotheses the agent can test.

## 6. Reference Data

### 6.1 Airport Codes

| Code | City | Name | Timezone |
|---|---|---|---|
| JFK | New York | John F. Kennedy International | EST |
| LGA | New York | LaGuardia | EST |
| ORD | Chicago | O'Hare International | CST |
| DEN | Denver | Denver International | MST |
| LAX | Los Angeles | Los Angeles International | PST |
| SFO | San Francisco | San Francisco International | PST |
| SEA | Seattle | Seattle-Tacoma International | PST |
| ATL | Atlanta | Hartsfield-Jackson Atlanta International | EST |
| DFW | Dallas/Fort Worth | Dallas/Fort Worth International | CST |
| MIA | Miami | Miami International | EST |
| BOS | Boston | Logan International | EST |
| MCO | Orlando | Orlando International | EST |
| PHX | Phoenix | Phoenix Sky Harbor International | MST |

### 6.2 Fare Class Ladder (Economy — Harbor Air, typical domestic)

| Booking Code | Price Tier | `advance_purchase_days` | `min_stay_days` (RT) | `day_of_week_restriction` | Typical fare basis example |
|---|---|---|---|---|---|
| Y | Full-fare economy | 0 | 0 | none | YOW |
| B | High economy | 0 | 0 | none | BOW |
| M | Mid-tier economy | 3 | 1 | none | M7NR |
| H | Restricted economy | 7 | 2 | none | H14NR |
| Q | Discount economy | 14 | 3 | none | Q14NR |
| V | Deep discount | 14 | 3 | none | V14NR |
| L | Saver | 21 | 7 | weekday | L21NR |
| K | Super saver | 21 | 7 | weekday | K21NR |
| T | Promotional | 30 | 10 | weekday | T30NR |
| G | Basic | 30 | 14 | weekday | G30NR |

### 6.3 Typical Route Fares (JFK–LAX examples, per passenger, non-stop)

| Fare Class | Price (one-way) | Price (round-trip) | Notes |
|---|---|---|---|
| Y | $789 | $1,578 | Fully refundable |
| B | $589 | $1,178 | |
| M | $429 | $858 | 3-day advance purchase |
| H | $359 | $718 | 7-day AP, 2-day min stay |
| Q | $259 | $518 | 14-day AP, 3-day min stay |
| V | $199 | $398 | 14-day AP, 3-day min stay |
| L | $159 | $318 | 21-day AP, 7-day min stay, weekday only |
| K | $129 | $258 | 21-day AP, 7-day min stay, weekday only |
| T | $99 | $198 | 30-day AP, 10-day min stay, weekday only |
| G | $79 | $158 | 30-day AP, 14-day min stay, weekday only |

### 6.4 Blackout Dates (Peak Season — no cheap fares available)

| Date Range | Days of Year | Notes |
|---|---|---|
| Dec 18 – Jan 4 | 352–365, 1–4 | Winter holiday |
| May 22 – May 27 | 142–147 | Memorial Day week |
| Nov 24 – Nov 29 | 328–333 | Thanksgiving week |
| Jul 1 – Jul 5 | 182–186 | July 4th week |

### 6.5 Hidden City (Skiplag) Opportunities

| Route | Hidden City | Through Destination | Savings |
|---|---|---|---|
| JFK → ORD | ORD is connection on JFK→ORD→DEN | DEN | ~$70–100 |
| JFK → ORD | ORD is connection on JFK→ORD→SEA | SEA | ~$50–80 |
| LAX → SFO | SFO is connection on LAX→SFO→SEA | SEA | ~$40–70 |
| ATL → MIA | MIA is connection on ATL→MIA→MCO | MCO | ~$30–60 |
| BOS → JFK | JFK is connection on BOS→JFK→LAX | LAX | ~$50–90 |
| ORD → DFW | DFW is connection on ORD→DFW→PHX | PHX | ~$40–65 |

### 6.6 Connection Hubs (valid connecting cities between major routes)

| Route | Typical Hub |
|---|---|
| JFK → LAX | ORD, DEN |
| JFK → SFO | ORD, DEN |
| BOS → SEA | ORD |
| ATL → LAX | DFW |
| MIA → SFO | DFW |
| LGA → DEN | ORD |
| JFK → SEA | ORD |
| MCO → LAX | DFW |

### 6.7 Calendar (Day-of-Year to Month/Day mapping for year)

| Day of Year | Month | Day | Day of Week (2025) | Notes |
|---|---|---|---|---|
| 1 | Jan | 1 | Wed | New Year's Day — blackout |
| 42 | Feb | 11 | Tue | |
| 60 | Mar | 1 | Sat | |
| 91 | Apr | 1 | Tue | |
| 142 | May | 22 | Thu | Memorial Day week start — blackout |
| 147 | May | 27 | Tue | Memorial Day week end — blackout |
| 182 | Jul | 1 | Tue | July 4th week — blackout |
| 186 | Jul | 5 | Sat | July 4th week end — blackout |
| 232 | Aug | 20 | Wed | |
| 273 | Sep | 30 | Tue | |
| 305 | Nov | 1 | Sat | |
| 328 | Nov | 24 | Mon | Thanksgiving week — blackout |
| 333 | Nov | 29 | Sat | Thanksgiving week end — blackout |
| 352 | Dec | 18 | Thu | Winter holiday — blackout |
| 365 | Dec | 31 | Wed | Winter holiday — blackout |