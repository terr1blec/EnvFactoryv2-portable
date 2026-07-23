1. **Direction**
**TheLoadDispatcher** — A power grid balancing and contingency management environment, filling the **energy** domain gap, with hidden generator ramp-rate and lifecycle constraints, weather-dependent dynamic transmission line ratings, and cascading overload propagation mechanics.

2. **Overview**
The assistant takes the role of a transmission system operator (TSO) managing a small regional power grid serving three load zones (North, Central, South) through a network of five transmission lines and three generators (coal, gas, hydro) over a 24-hour operational horizon. Each hour, the assistant sees a demand forecast, generator status, and line loads, and must decide which generators to run, at what output, and whether to take lines in or out of service — all while keeping frequency stable (60 Hz ± 0.5 Hz), avoiding transmission overloads, and preventing cascading blackouts. The hidden mechanics revolve around generator ramp limits (changing output too fast trips the unit), minimum up/down times (once started or stopped, a generator must stay in that state for a fixed period), weather-dependent line ratings (line capacity shrinks in hot, calm weather and grows in cold, windy weather), cascading overload propagation (when a line trips, its flow redistributes and can overload parallel lines), and load forecast error (forecast accuracy decays over the horizon, hiding real demand until the hour arrives).

3. **Entities**

### GridControl
- **purpose**: Top-level singleton holding the overall state of the power system.
- **fields**:
  - `hour` (int, 1–24, default: 1) — Current hour of the simulation horizon.
  - `frequency` (float, 59.5–60.5, default: 60.0) — System frequency in Hz. Drops when generation < demand; rises when generation > demand. Read-only visible via `get_grid_status()`.
  - `total_demand` (float, MW) — Current actual total demand across all zones. Set by `advance_hour()`.
  - `status` (string, one of: `stable`, `alert`, `emergency`, `blackout`, default: `stable`) — Read-only qualitative summary. `alert` = frequency outside ±0.3 Hz or a line >90% rated; `emergency` = frequency outside ±0.5 Hz or UFLS triggered; `blackout` = cascade has caused system collapse (terminal loss).
  - `ufls_triggered` (boolean, default: false) — Set to true when under-frequency load shedding has occurred this hour; resets each hour.
  - `ufls_mw` (float, default: 0) — MW of load shed this hour by UFLS.
  - `total_operations` (int, default: 0) — Count of all state-changing tool calls made.
  - `score` (int, default: 0) — Accumulated points (positive for delivering load without incidents; penalties for UFLS, cascades, blackouts).

### Generator (×3: `Coal-1`, `Gas-2`, `Hydro-3`)
- **purpose**: Dispatchable power plants the assistant controls.
- **fields**:
  - `generator_id` (string, e.g. `Coal-1`) — Unique identifier.
  - `name` (string, e.g. `Riverside Coal`) — Human-readable name.
  - `fuel_type` (string, one of: `coal`, `gas`, `hydro`) — Determines ramp rate category and min up/down times.
  - `status` (string, one of: `offline`, `starting`, `online`, `stopping`, `tripped`, default: `offline`) — Current operational state.
  - `current_output` (float, MW, default: 0) — Current power output.
  - `max_output` (float, MW) — Maximum rated capacity. Visible.
  - `min_output` (float, MW) — Minimum stable output when online. Visible.
  - `ramp_rate` (float, MW/hour) — **Hidden**. Maximum change in output per hour. Coal: 100, Gas: 200, Hydro: 300.
  - `min_uptime` (int, hours) — **Hidden**. Minimum hours generator must stay online once started. Coal: 4, Gas: 2, Hydro: 1.
  - `min_downtime` (int, hours) — **Hidden**. Minimum hours generator must stay offline once stopped. Coal: 3, Gas: 1, Hydro: 1.
  - `hours_in_current_state` (int, default: 0) — **Hidden**. Hours elapsed since last state transition. Used to enforce min_uptime/min_downtime.
  - `remaining_start_cycles` (int) — **Visible** as "starts remaining." Coal starts: 6, Gas starts: 10, Hydro starts: 20. Decremented each time the generator transitions offline→starting. When 0, the generator cannot be started.
  - `heat_rate_cost` (string, qualitative: `high`, `medium`, `low`) — **Visible** relative operating cost per MWh, derived from fuel type.
  - `fuel_remaining` (float, hours, default: ∞ for coal, 12 for gas, ∞ for hydro) — **Visible** as hours of fuel remaining at current output.

### TransmissionLine (×5: `L1`–`L5`)
- **purpose**: Overhead power lines connecting the load zones in a meshed network.
- **fields**:
  - `line_id` (string, e.g. `L1`) — Unique identifier.
  - `from_zone` (string) — Origin load zone.
  - `to_zone` (string) — Destination load zone.
  - `status` (string, one of: `operational`, `overloaded`, `tripped`, default: `operational`) — Current line status.
  - `current_flow` (float, MW, default: 0) — Current power flow on the line. Set by `advance_hour()`.
  - `static_rating` (float, MW) — **Visible** conservative seasonal rating (e.g., 200 MW). Never changes.
  - `dynamic_rating` (float, MW) — **Hidden**. Actual weather-dependent capacity. Computed from temperature, wind speed at each hour. Range: static_rating × (0.7–1.4).
  - `emergency_rating` (float, MW) — **Hidden**. Short-term overload limit (15-minute rating), typically 1.15× dynamic_rating. If flow exceeds emergency_rating for one hour, line trips.
  - `conductor_temp` (float, °C, default: 25) — **Hidden**. Conductor temperature computed from flow × ambient weather. If >100°C, line trips.
  - `parallel_group` (string, e.g. `corridor_A`) — **Hidden**. Identifies which lines share the same corridor for cascading overload calculations.
  - `protection_relay_id` (string) — Links to the ProtectionRelay for this line.

### LoadZone (×3: `North`, `Central`, `South`)
- **purpose**: Demand centers with forecasted and actual load.
- **fields**:
  - `zone_id` (string, e.g. `North`) — Unique identifier.
  - `forecast_demand` (list[float]) — **Visible** demand forecast for the current hour and next 4 hours. Accuracy degrades with horizon: Hour+1: ±2% error, Hour+2: ±5%, Hour+3: ±10%, Hour+4: ±15%.
  - `actual_demand` (float) — **Hidden** until the hour arrives. The true demand at this zone. Determined by a base hidden pattern (e.g., morning ramp) + weather-dependent component + random noise.
  - `shed_load` (float, default: 0) — MW of load shed at this zone due to UFLS.
  - `zone_type` (string, one of: `residential`, `industrial`, `mixed`) — **Hidden** qualitative type that correlates with demand pattern shape.

### WeatherSystem (singleton, hidden)
- **purpose**: Determines line ratings, demand patterns, and is only partially observable.
- **fields**:
  - `temperature` (float, °C) — **Hidden** exact value. Range 0–40°C.
  - `wind_speed` (float, m/s) — **Hidden** exact value. Range 0–15 m/s.
  - `condition_label` (string, one of: `calm_hot`, `calm_mild`, `windy_mild`, `windy_cold`, `storm`) — **Partially visible** via `get_weather_report()` as a qualitative band.

### ProtectionRelay (×5, one per line, hidden)
- **purpose**: Simulates the real-world hidden-failure phenomenon where protection relays can misoperate under stress.
- **fields**:
  - `relay_id` (string, e.g. `R1`) — Matches `line_id`.
  - `has_hidden_failure` (boolean, default: false) — **Hidden**. True for 1 of the 5 relays (randomly assigned at init).
  - `is_activated` (boolean, default: false) — **Hidden**. Set to true if a nearby disturbance (line trip, frequency excursion >0.3 Hz) occurs while `has_hidden_failure` is true. Once activated, the relay will trip its associated line spuriously within 1–3 hours.
  - `misoperation_chance` (float, 0–1) — **Hidden**. Base probability of misoperation per stressful event. 0.3 for the faulty relay, 0.0 for all others.

4. **Tools**

### `get_grid_status()`
- **Parameters**: None
- **Behavior**: Returns a summary object containing: `hour`, `frequency`, `status`, `total_demand`, `ufls_triggered`, `ufls_mw`, `score`, and a list of generators (id, status, current_output, max_output, remaining_start_cycles, fuel_remaining), a list of lines (id, status, current_flow, static_rating), and a list of zones (id, forecast_demand[0], actual_demand if this hour, shed_load).
- **Return**: JSON summary.
- **Failure**: Never fails. Costs 0 operations.

### `inspect_generator(generator_id)`
- **Parameters**: `generator_id` (string)
- **Behavior**: Returns all **visible** fields for a generator: name, fuel_type, status, current_output, max_output, min_output, remaining_start_cycles, heat_rate_cost, fuel_remaining. Does NOT return ramp_rate, min_uptime, min_downtime, or hours_in_current_state.
- **Failure**: If `generator_id` is invalid, returns `"Unknown generator."` Costs 0 operations.

### `inspect_line(line_id)`
- **Parameters**: `line_id` (string)
- **Behavior**: Returns visible fields: status, current_flow, static_rating. Does NOT return dynamic_rating, emergency_rating, conductor_temp, or parallel_group.
- **Failure**: Invalid `line_id` returns `"Unknown line."` Costs 0 operations.

### `start_generator(generator_id)`
- **Parameters**: `generator_id` (string)
- **Behavior**: If generator is `offline` and `remaining_start_cycles > 0`, transitions it to `starting`. The generator produces 0 output during the start-up hour, then becomes `online` at the next `advance_hour()` call (with output at min_output). Decrements `remaining_start_cycles`. Records the start in the event log. If generator is `tripped`, returns `"Cannot start [generator]: unit is tripped and must be reset first."` (No reset tool exists — tripped is effectively permanent for this horizon, teaching the assistant to avoid tripping.)
- **Failure modes**: If already `online`, `starting`, or `stopping`: `"Cannot start [generator]: it is currently [status]."` If `remaining_start_cycles == 0`: `"Cannot start [generator]: no remaining start cycles. Maintenance required."` If `status == tripped`: `"Cannot start [generator]: unit is tripped and cannot be restarted."` Costs 1 operation.

### `stop_generator(generator_id)`
- **Parameters**: `generator_id` (string)
- **Behavior**: If generator is `online`, checks `hours_in_current_state >= min_uptime`. If yes, transitions to `stopping`. The generator produces min_output during the stopping hour, then becomes `offline` at the next `advance_hour()`. If `hours_in_current_state < min_uptime`, returns refusal.
- **Failure modes**: If generator is not `online`: `"Cannot stop [generator]: it is not running."` If min_uptime not satisfied: `"Cannot stop [generator]: minimum uptime of X hours not yet met (currently Y hours)."` Costs 1 operation.

### `set_generator_output(generator_id, target_mw)`
- **Parameters**: `generator_id` (string), `target_mw` (float, MW)
- **Behavior**: If generator is `online`, computes the absolute MW change `|target_mw - current_output|`. If this exceeds `ramp_rate`, the generator **trips** immediately (status → `tripped`, output → 0, event log entry added). Otherwise, sets `current_output = target_mw` (capped to min_output–max_output range). If generator is `starting` or `stopping`, the output change is queued for when it becomes `online`/`offline` (the transition itself is unaffected). Returns confirmation of new output or trip notification.
- **Failure modes**: If generator is `offline` or `tripped`: `"Cannot set output: generator is not online."` If target outside min–max range: `"Target output must be between [min] and [max] MW."` Costs 1 operation. **On ramp-rate violation** (trips the generator): state changes, event logged — this is the primary discovery mechanism.

### `disconnect_line(line_id)`
- **Parameters**: `line_id` (string)
- **Behavior**: If line is `operational`, sets status to `tripped`. Redistributes the line's flow to other lines in the same `parallel_group` using a simplified DC load-flow redistribution. If any line in the group exceeds its emergency_rating as a result, that line also trips (cascading effect logged). Returns confirmation including which other lines (if any) tripped as a result.
- **Failure modes**: If line is already `tripped`: `"Line [line_id] is already out of service."` Costs 1 operation.

### `reconnect_line(line_id)`
- **Parameters**: `line_id` (string)
- **Behavior**: If line is `tripped` (and not the result of a cascading blackout collapse), sets status back to `operational` and recalculates flows. If the grid has suffered a general blackout (status = `blackout`), return `"Cannot reconnect: system has collapsed."`
- **Failure modes**: If line is already `operational`: `"Line [line_id] is already in service."` Costs 1 operation.

### `request_demand_forecast()`
- **Parameters**: None
- **Behavior**: Returns a dict mapping each zone_id to a list of forecast demands for current_hour + next 4 hours (5 values). The first value (current hour) is within ±2% of actual demand; accuracy degrades as described in LoadZone. Does NOT reveal actual demand for future hours.
- **Return**: Dict of `{zone_id: [forecast_h0, forecast_h1, forecast_h2, forecast_h3, forecast_h4]}`. Costs 0 operations.

### `get_weather_report()`
- **Parameters**: None
- **Behavior**: Returns qualitative weather information: condition_label (one of `calm_hot`, `calm_mild`, `windy_mild`, `windy_cold`, `storm`), a qualitative temperature band (`cool`, `mild`, `warm`, `hot`), and a qualitative wind band (`calm`, `breezy`, `windy`). The bands are coarse (e.g., `hot` = 30–40°C, `warm` = 20–30°C, etc.). Does NOT return exact numeric values.
- **Return**: Weather summary dict. Costs 0 operations.

### `advance_hour()`
- **Parameters**: None
- **Behavior**: The core time-advance function. Performs these steps in order:
  1. **Generator state transitions**: `starting`→`online` (output at min_output); `stopping`→`offline` (output 0); increments `hours_in_current_state` for all generators.
  2. **Demand realization**: Computes actual demand per zone (hidden base pattern + weather effect + noise). Sets `total_demand`.
  3. **Supply-demand balance**: Sums generator outputs. Computes mismatch `ΔP = generation - demand`. Updates frequency: `new_freq = 60.0 + ΔP / 1000` (simplified). Clamped to 59.0–61.0.
  4. **UFLS check**: If frequency < 59.5 Hz, UFLS activates: sheds `min(demand * 0.1, (60.0 - frequency) * total_demand / 10)` MW from the zone with highest demand. Sets `ufls_triggered = true`, logs event.
  5. **Line flow calculation**: Computes flows on each line using simplified DC power flow from generator injections to zone loads.
  6. **Line thermal check**: For each line, computes conductor temperature based on flow and weather [simplified IEEE 738 model: `temp = ambient + (flow^2 * R) / (h * A)`]. If `conductor_temp > 100°C` OR `flow > emergency_rating`, line trips. Logs event.
  7. **Cascading check**: For each tripped line, redistributes its flow to parallel lines using line outage distribution factors. If any resulting flow exceeds `emergency_rating` on a parallel line, that line also trips (logged as cascade event). Continues until no more lines trip or all lines in a corridor have tripped.
  8. **Hidden failure check**: For each ProtectionRelay where `has_hidden_failure=True` and a disturbance (nearby line trip, frequency excursion >0.3 Hz) occurred, sets `is_activated=True`. While activated, each `advance_hour()` has a 0.3 probability per hour that the relay trips its line spuriously.
  9. **Score update**: +10 points per hour with no UFLS/no cascade/no blackout; +5 if UFLS happened but was contained; -50 if cascade happened; -100 if blackout.
  10. **Increments** `hour`. If `hour > 24`, simulation ends (terminal state).
- **Return**: A narrative summary string describing what happened: e.g., `"Hour 7: Demand rose to 480 MW. Frequency stable at 60.0 Hz. Line L3 tripped (overload). Cascade: L4 also tripped. UFLS activated: 35 MW shed in South zone."`
- **Failure**: Cannot be called more than once per tool call. If called when `hour > 24`, returns `"Simulation complete."` Costs 1 operation.

### `get_event_log()`
- **Parameters**: None
- **Behavior**: Returns a list of recent event entries (last 20), each with hour, type (`generator_trip`, `line_trip`, `cascade`, `ufls`, `startup`, `shutdown`, `output_change`, `relay_misoperation`), and a description string. The description string for generator trips includes the ramp rate that was violated (e.g., `"Coal-1 tripped: requested change 200 MW exceeds ramp rate 100 MW/h"`). For line trips, includes the dynamic_rating and flow values at time of trip. For cascades, includes the redistribution flows. For relay misoperations, includes `"Protection relay R3 activated: spurious trip on line L3"`.
- **Return**: List of event dicts. Costs 0 operations.

### `run_contingency_analysis()`
- **Parameters**: None
- **Behavior**: Simulates the loss of each single element (N-1) on the current state without actually changing the live grid. Returns a list of `(element, result, details)` tuples where result is `secure` (no overloads >100% of static_rating on remaining elements) or `at_risk` (some element exceeds 100% but not emergency_rating) or `insecure` (some element exceeds emergency_rating). Uses static_rating (not hidden dynamic_rating) for this calculation, so it gives a false sense of security when weather is hot.
- **Return**: List of contingency results. Costs 0 operations. **Hidden dynamic**: Because this uses static_rating, it may report `secure` when the actual weather-dependent limits would cause failures — the assistant must learn to distrust it in hot weather.

### `record_note(note_text)`
- **Parameters**: `note_text` (string)
- **Behavior**: Appends a free-text note to the assistant's internal notes list. Not interpreted by any tool. Always returns `"Note recorded."` Costs 0 operations.

5. **Hidden Mechanics**

### Rules

#### R1 — Generator Ramp-Rate Trip (State-Gated Behavior)
- **What is hidden**: Each generator has a hidden `ramp_rate` (MW/hour) that limits how fast its output can change. Coal-1: 100 MW/h, Gas-2: 200 MW/h, Hydro-3: 300 MW/h. These exact values are never disclosed.
- **How it is discovered**: The assistant calls `set_generator_output(Coal-1, target_mw=400)` when the generator is at 200 MW. The difference (200 MW) exceeds the hidden ramp rate (100 MW/h). On the next `advance_hour()` (or immediately, depending on implementation), the generator transitions to `tripped` status, output drops to 0, and the event log entry reads: `"Coal-1 tripped: requested change of 200 MW exceeds ramp rate of 100 MW/h."` The ramp rate is revealed in the event log **only on failure**.
- **Consequence**: A tripped generator cannot be restarted within the simulation horizon. If demand is high and the assistant has no other generation, this forces UFLS or even blackout. The assistant must learn to make gradual output changes by calling `set_generator_output` with increments ≤ the hidden limit, and to use fast-ramping generators (hydro, gas) for quick response.

#### R2 — Generator Minimum Up/Down Time (State-Gated Behavior)
- **What is hidden**: Each generator has hidden `min_uptime` (Coal: 4h, Gas: 2h, Hydro: 1h) and `min_downtime` (Coal: 3h, Gas: 1h, Hydro: 1h). These enforce how long a generator must remain in its current state after a transition.
- **How it is discovered**: (a) The assistant starts Coal-1, then calls `stop_generator(Coal-1)` two hours later. The tool returns: `"Cannot stop Coal-1: minimum uptime of 4 hours not yet met (currently 2 hours)."` (b) The assistant stops Coal-1, then two hours later calls `start_generator(Coal-1)`. It starts fine (downtime satisfied). But if they try to start it only 1 hour after stopping, it returns: `"Cannot start Coal-1: minimum downtime of 3 hours not yet met (currently 1 hour)."` The exact numbers are revealed in the refusal messages.
- **Consequence**: If the assistant needs to rapidly respond to a changing load profile (e.g., demand drops sharply in the evening), a coal generator may be stuck online for 4 hours, forcing the assistant to back down other generators or even keep uneconomic generation running. Conversely, if demand spikes after a coal plant was shut down, the assistant may be unable to restart it for 3 hours, forcing reliance on gas/hydro.

#### R3 — Weather-Dependent Dynamic Line Rating (State-Gated Behavior)
- **What is hidden**: Each line's true capacity is `dynamic_rating`, computed as `static_rating × weather_factor`, where weather_factor ranges from 0.7 (hot calm: 35°C, 0 m/s) to 1.4 (cold windy: 5°C, 10 m/s). This factor is never shown directly. The assistant only sees `static_rating` (a fixed seasonal value in `inspect_line()`) and qualitative weather bands from `get_weather_report()`.
- **How it is discovered**: (a) On a `calm_hot` day (temperature 35°C+), the assistant pushes a line to 180 MW, well below its static_rating of 200 MW. During `advance_hour()`, the conductor temperature computation exceeds 100°C and the line trips. The event log shows: `"Line L1 tripped: conductor temperature 112°C (flow 180 MW, dynamic_rating 140 MW)."` The assistant can cross-reference this trip with the weather report to infer the pattern. (b) On a `windy_cold` day, the assistant notices they can safely push the same line to 250 MW (above static_rating) without tripping. Experimenting with different weather conditions reveals the correlation.
- **Consequence**: The `run_contingency_analysis()` tool uses static_rating and thus gives dangerously optimistic results during hot weather. The assistant must learn to derate lines manually based on weather reports. During cold/windy weather, the assistant can safely push lines harder, enabling more economic dispatch or handling of contingencies.

#### R4 — Cascading Overload Propagation (State-Gated Behavior)
- **What is hidden**: Lines are grouped into parallel corridors (e.g., L1/L2 share corridor A; L3/L4/L5 form a ring). When any line trips, its flow is redistributed to other lines in its group according to hidden Line Outage Distribution Factors (LODFs). If a receiving line was already heavily loaded, it may exceed its emergency_rating and also trip.
- **How it is discovered**: Line L3 is carrying 160 MW (static_rating 200 MW, but dynamic_rating is 170 MW due to warm weather) and trips. The event log shows: `"Cascade: after L3 tripped, L4's flow jumped from 120 MW to 285 MW exceeding emergency_rating of 195 MW. L4 tripped."` By observing which lines trip together, the assistant can map the hidden parallel_group structure.
- **Consequence**: A single line trip can trigger a domino effect, de-energizing an entire corridor and potentially isolating a load zone. The assistant must keep headroom on parallel paths — the N-1 principle — and be especially conservative when weather is hot (line ratings are lower, so redistribution is more likely to cause overloads).

#### R5 — Protection Relay Hidden Failure (State-Gated Behavior)
- **What is hidden**: One of the five protection relays (randomly selected at init) has `has_hidden_failure = True`. This relay appears identical to all others on inspection. When a disturbance occurs (a line trip, a frequency excursion >0.3 Hz), the relay's `is_activated` flag is set. While activated, it has a 30% chance per hour of spuriously tripping its associated line.
- **How it is discovered**: After a disturbance (e.g., L2 tripped from overload, frequency briefly dropped to 59.6 Hz), the assistant reconnects all lines and settles the system. Then, 1–3 hours later, L5 trips with no apparent cause. The event log reads: `"Relay misoperation: Protection relay R5 (associated with L5) activated falsely. Hidden failure suspected."` By repeating this pattern and noticing that the same line keeps tripping spuriously after disturbances, the assistant can infer which relay is faulty and plan around it (e.g., keep spare capacity on that line's corridor).
- **Consequence**: A line may trip at an unpredictable moment, potentially causing cascading failures if the assistant hasn't kept headroom. The assistant learns that after any disturbance, they should monitor for unexpected trips and consider preemptively reducing load on the affected line.

#### R6 — Load Forecast Error (State-Gated Behavior)
- **What is hidden**: The demand forecast is accurate (±2%) for the current hour but degrades to ±5% at H+2, ±10% at H+3, and ±15% at H+4. Additionally, the underlying demand follows hidden daily patterns (morning ramp 6–9 AM, midday plateau, evening peak 5–8 PM, night trough) plus a weather-dependent component (hot days increase A/C load by 5–15%, cold days increase heating load).
- **How it is discovered**: The assistant sees a forecast of 450 MW for hour 14, commits generation accordingly, then `advance_hour()` reveals actual demand of 510 MW. Frequency drops to 59.6 Hz, UFLS activates, and the event log records `"UFLS: demand surge 60 MW above forecast."` Comparing forecast vs. actual across multiple hours reveals the accuracy pattern and the daily shape. By correlating weather reports with forecast error, the assistant may discover that hot weather = higher demand.
- **Consequence**: The assistant learns to distrust long-range forecasts and maintain sufficient operating reserve (uncommitted capacity on online generators) to handle surprises. The hidden daily pattern means certain hours are riskier than others, rewarding assistants who build a mental model of the daily load curve.

### Constraints

#### C1 — Spinning Reserve Budget (Cumulative Shared Limit)
- **What is hidden**: The system must maintain at least 15% of current total demand as online spinning reserve (total online max_output minus current total output). This is not stated anywhere in the visible interface.
- **How it is discovered**: The assistant dispatches all generators to 95% of max output, leaving only 5% headroom. Demand unexpectedly rises 8% above forecast (within the hidden forecast error range). The frequency drops quickly and UFLS kicks in. The event log includes: `"UFLS: insufficient spinning reserve (required 72 MW, available 24 MW). 40 MW shed."` Multiple such events across different scenarios reveal the 15% threshold.
- **Consequence**: Each hour the assistant operates below the reserve threshold, any demand increase is likely to trigger UFLS. The assistant must strategically keep spare capacity — running a generator below max output even when not needed, or keeping a fast-ramping unit online as a cushion. This constraint interacts with generator ramp rates and min uptimes: the assistant can't just spin up a coal plant instantly when reserve drops.

#### C2 — Generator Cycling Budget (Cumulative Shared Limit)
- **What is hidden**: Each generator has a limited number of start cycles (Coal: 6, Gas: 10, Hydro: 20), visible as `remaining_start_cycles`. Each `start_generator()` call decrements the count. When zero, the generator cannot be started again. There is no way to replenish this budget within the simulation.
- **How it is discovered**: The assistant cycles Coal-1 on and off multiple times to follow the daily load shape. After the 6th start, the 7th attempt returns: `"Cannot start Coal-1: no remaining start cycles. Maintenance required."` The assistant must manage without that generator for the remaining hours.
- **Consequence**: The assistant must treat start cycles as a finite resource, not a free action. Strategic planning means keeping generators online through shoulder hours rather than cycling them, especially coal with its high cycling cost. This interacts with min uptime/downtime: restarting a generator that was just shut down also wastes its limited starts. The total cycling budget across all generators forms a shared constraint the assistant must allocate across the 24-hour horizon.

6. **Reference Data**

### Generator Reference Table

| ID | Name | Fuel Type | Max Output (MW) | Min Output (MW) | Ramp Rate (MW/h) * | Min Uptime (h) * | Min Downtime (h) * | Start Cycles | Heat Rate Cost |
|---|---|---|---|---|---|---|---|---|---|
| Coal-1 | Riverside Coal | coal | 300 | 60 | 100 | 4 | 3 | 6 | high |
| Gas-2 | Lakeside Gas | gas | 200 | 40 | 200 | 2 | 1 | 10 | medium |
| Hydro-3 | Mountain Hydro | hydro | 150 | 0 | 300 | 1 | 1 | 20 | low |

*Hidden fields; included here for implementation.

### Transmission Line Reference Table

| ID | From Zone | To Zone | Static Rating (MW) | Emergency Rating Factor | Parallel Group |
|---|---|---|---|---|---|
| L1 | North | Central | 200 | 1.15 | Corridor_A |
| L2 | North | Central | 200 | 1.15 | Corridor_A |
| L3 | Central | South | 200 | 1.15 | Corridor_B |
| L4 | Central | South | 180 | 1.15 | Corridor_B |
| L5 | North | South | 250 | 1.10 | Ring_Main |

### Load Zone Demand Patterns (hidden, used by simulation engine)

| Zone | Type | Morning Ramp (6–9) | Midday Plateau (10–16) | Evening Peak (17–20) | Night Trough (21–5) | Weather Sensitivity |
|---|---|---|---|---|---|---|
| North | residential | +10% per hour | 100% | 120% | 40% | +5% per 10°C above 25°C |
| Central | industrial | 80%→100% at 7AM | 100% | 90%→60% | 50% | +2% per 10°C above 25°C |
| South | mixed | +8% per hour | 100% | 110% | 45% | +8% per 10°C above 25°C (more A/C) |

### Weather Conditions (hidden table, sampled each hour)

| Condition Label | Temp Range (°C) | Wind Range (m/s) | Rating Factor | Prob. of Occurrence |
|---|---|---|---|---|
| calm_hot | 30–40 | 0–2 | 0.70–0.75 | 0.15 |
| calm_mild | 15–25 | 0–3 | 0.85–0.95 | 0.25 |
| windy_mild | 15–25 | 5–10 | 1.05–1.20 | 0.25 |
| windy_cold | 0–10 | 5–12 | 1.20–1.40 | 0.20 |
| storm | 5–15 | 10–15 | 1.00–1.10 | 0.15 (but high demand volatility) |

### Demand Forecast Error Model (applied per zone, independently)

| Horizon | Error Distribution (σ as % of forecast) |
|---|---|
| Current hour (H0) | Normal(μ=0, σ=2%) |
| H+1 | Normal(μ=0, σ=5%) |
| H+2 | Normal(μ=0, σ=10%) |
| H+3 | Normal(μ=0, σ=15%) |

### Default Initial State (Hour 1)

- All generators: `offline`, `remaining_start_cycles` at max.
- All lines: `operational`, flow = 0.
- Load: all zones at night-trough levels (approx. 60% of daily peak).
- Frequency: 60.0 Hz.
- Weather: randomly sampled from the weather table.
- Score: 0.

### Scoring Rubric (applied each `advance_hour()`)

| Condition | Points |
|---|---|
| System stable (no UFLS, no trips, freq in range) | +10 |
| UFLS occurred but contained (no cascade) | +5 |
| Any line tripped (non-cascade) | -10 |
| Cascade occurred (2+ lines trip from redistribution) | -50 |
| Blackout (all zones isolated or frequency < 47 Hz) | -100 (terminal) |
| Spinning reserve < 15% threshold (warning) | -5 |

### Network topology (simplified single-line diagram)

```
         North
        /     \
       L1     L2
       |       |
      Central--L5--South
       |       |
       L3     L4
        \     /
         South
```

Generators: Coal-1 at North, Gas-2 at Central, Hydro-3 at South.