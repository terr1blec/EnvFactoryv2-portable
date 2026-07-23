1. **Direction** — **TheGridControl**: An energy-domain power grid dispatch and cascading failure environment that fills the uncovered energy domain and the mechanics gap of cascade propagation through a hidden network topology with unobserved line ratings, generator constraints, and N-1 security rules.

2. **Overview** — The assistant acts as an ISO/RTO system operator managing a 6-bus power network (based on an IEEE 6-bus test system topology). The network has 3 generators with hidden ramp-rate, minimum-uptime/downtime, and must-run constraints; 7 transmission lines with hidden thermal ratings that can be overloaded; and 3 load buses with hourly-varying demand (plus a hidden wind farm at bus 1 with a undisclosed generation pattern). The assistant dispatches generators (sets their MW output), monitors flows, and reads prices, while trying to discover: (a) each line's true ampacity (the thermal limit is not directly shown — only a conservative "static rating" is revealed, hiding the additional headroom available under favorable conditions), (b) each generator's ramp limits and commitment constraints, (c) a hidden wind output pattern, and (d) the N-1 security rule (the system must survive any single element loss). If a line is loaded above its true thermal limit, it overheats, sags, and after a delay (proportional to overload %) trips its breaker, re-routing power and potentially causing cascading failures. The operator's score is cumulative reliability (load served without interruption) minus economic cost (fuel + startup costs + congestion rents). The environment runs for 48 hourly dispatch intervals (2 days) with daily peak/off-peak cycles.

3. **Entities**

### Grid
| Field | Type | Default | Description |
|---|---|---|---|
| `grid_id` | string | `"TheGridControl"` | Fixed identifier. |
| `dispatch_hour` | integer | 1 | Current hour of simulation (1–48). Incremented by `advance_hour()`. |
| `total_operations` | integer | 0 | Cumulative count of all state-changing operations. |
| `total_load_served_mwh` | float | 0 | Cumulative MWh of load successfully served (never exceeds total demand). |
| `total_fuel_cost` | float | 0 | Cumulative fuel cost from dispatched generation ($). |
| `total_startup_cost` | float | 0 | Cumulative startup costs incurred. |
| `total_congestion_cost` | float | 0 | Accumulated congestion rent ($). |
| `total_curtailed_load_mwh` | float | 0 | Load shed due to cascading failure or insufficient generation — the primary penalty metric. |
| `score` | float | 0 | Computed as `total_load_served_mwh * 100 - total_fuel_cost - total_startup_cost * 10 - total_curtailed_load_mwh * 500`. |
| `cascade_active` | boolean | false | True when a cascading failure event is in progress (lines tripping sequentially). The operator cannot dispatch during a cascade; they can only observe. |
| `cascade_timer` | integer | 0 | Counts down each `advance_hour()` while `cascade_active` is true. Active cascade ends when this reaches 0 and no new lines have tripped in that hour. |

### Bus
| Field | Type | Default | Description |
|---|---|---|---|
| `bus_id` | string | — | Identifier: `Bus-1` through `Bus-6`. |
| `voltage_kv` | integer | — | Nominal voltage. Fixed per bus: 1=138, 2=138, 3=138, 4=138, 5=138, 6=138. Visible. |
| `base_demand_mw` | float | — | Forecast base load at this bus for the current hour. Bus 3:20%, Bus4:40%, Bus5:40% of total hourly demand. Visible via `get_load_forecast()`. |
| `actual_demand_mw` | float | — | Real load (may deviate from forecast by up to ±5% hidden random noise). Used in power balance calculation. Hidden. |
| `locational_marginal_price` | float | — | LMP at this bus for the current hour ($/MWh). Computed internally after dispatch; visible via `get_lmp_report()`. |
| `net_injection_mw` | float | — | Net MW injected at this bus (generation - load). Positive = net gen, negative = net load. Visible after dispatch. |

### Generator
| Field | Type | Default | Description |
|---|---|---|---|
| `gen_id` | string | — | `Gen-1`, `Gen-2`, `Gen-3`. |
| `bus_id` | string | — | Bus where connected: Gen-1→Bus-1, Gen-2→Bus-2, Gen-3→Bus-6. |
| `type` | string | — | Visible type description: Gen-1="Coal/Steam", Gen-2="Gas/CT", Gen-3="Oil/Steam". |
| `pmin_mw` | integer | — | Minimum stable generation. Visible: Gen-1=100, Gen-2=10, Gen-3=10. |
| `pmax_mw` | integer | — | Maximum output. Visible: Gen-1=220, Gen-2=100, Gen-3=40. |
| `current_output_mw` | float | 0 | Current dispatched MW output. Set by `dispatch_generator()`. Must be 0 or between pmin and pmax. |
| `is_committed` | boolean | false | Whether the generator is committed (online/synchronized). Must be true for output > 0. Set by `commit_generator()`. |
| `fuel_cost_a` | float | — | Quadratic fuel cost coefficient a ($). HIDDEN. Gen-1: 0.00045, Gen-2: 0.001, Gen-3: 0.005. |
| `fuel_cost_b` | float | — | Linear fuel cost coefficient b ($/MWh). HIDDEN. Gen-1: 13.5, Gen-2: 40, Gen-3: 17.7. |
| `fuel_cost_c` | float | — | Constant fuel cost coefficient c ($). HIDDEN. Gen-1: 177, Gen-2: 130, Gen-3: 137. |
| `startup_cost` | integer | — | Cost to start the unit ($). HIDDEN. Gen-1: 100, Gen-2: 200, Gen-3: 60. |
| `shutdown_cost` | integer | — | Cost to shut down ($). HIDDEN. Gen-1: 50, Gen-2: 100, Gen-3: 0. |
| `ramp_up_mw_per_h` | integer | — | Maximum increase in output per hour (MW/h). HIDDEN. Gen-1: 55, Gen-2: 50, Gen-3: 20. |
| `ramp_down_mw_per_h` | integer | — | Maximum decrease per hour. HIDDEN. Gen-1: 55, Gen-2: 50, Gen-3: 20. |
| `min_uptime_h` | integer | — | Minimum hours the unit must stay online once committed. HIDDEN. Gen-1: 4, Gen-2: 3, Gen-3: 1. |
| `min_downtime_h` | integer | — | Minimum hours the unit must stay offline once decommitted. HIDDEN. Gen-1: 4, Gen-2: 2, Gen-3: 1. |
| `hours_since_commit` | integer | 0 | Hours since this unit was last committed. Tracks uptime for min_uptime enforcement. HIDDEN. |
| `hours_since_decommit` | integer | 0 | Hours since this unit was last decommitted. Tracks downtime. HIDDEN. |
| `is_must_run` | boolean | false | Gen-1 is must-run (always committed). HIDDEN — the assistant discovers that Gen-1 cannot be decommitted. |
| `co2_rate_lbs_per_mwh` | integer | — | Emissions factor (lbs CO2/MWh). Gen-1: 2200, Gen-2: 1200, Gen-3: 1700. Hidden. |

### TransmissionLine
| Field | Type | Default | Description |
|---|---|---|---|
| `line_id` | string | — | `Line-1` through `Line-7`. |
| `from_bus` | string | — | Sending bus. |
| `to_bus` | string | — | Receiving bus. |
| `reactance_pu` | float | — | Per-unit reactance. Visible. Used for power flow calculation. |
| `static_rating_mw` | integer | — | Conservative "nameplate" rating (MW). This is what `inspect_line()` returns as the rating. HIDDEN: it is *not* the true limit — it's a lower bound. |
| `true_thermal_limit_mw` | integer | — | The actual physical limit (MW) — higher than static rating by 10–40% depending on ambient conditions that are HIDDEN. Exceeding this causes overheating. |
| `current_flow_mw` | float | 0 | Current real power flow on this line (MW). Direction: positive = from→to. Computed after each dispatch. |
| `overload_pct` | float | 0 | How much the line is overloaded as % above true_thermal_limit (0 if below limit). Updated each advance_hour. |
| `overload_duration_h` | integer | 0 | Consecutive hours this line has been overloaded. If >= threshold (2h for >10% overload, 1h for >25%), the line trips. |
| `is_outaged` | boolean | false | Whether this line has tripped and is out of service. Once outaged, stays out for 4 hours (repair time). |
| `outage_timer` | integer | 0 | Counts down each hour. Line returns to service when 0. |
| `ambient_temp_c` | integer | — | Current ambient temperature (affects true_thermal_limit). Generated internally per hour (range 5–35°C). HIDDEN. |

### WindFarm
| Field | Type | Default | Description |
|---|---|---|---|
| `bus_id` | string | — | Bus-1. |
| `current_output_mw` | float | — | Current wind generation (MW). Follows a hidden diurnal pattern with randomness: higher at night, lower midday, with a seasonal baseline. HIDDEN pattern. |
| `capacity_mw` | integer | 40 | Installed capacity. Visible. |
| `forecast_mw` | float | — | Day-ahead forecast provided to the operator. May differ from actual by up to ±20%. This is the reported value. |

### LoadProfile
| Field | Type | Default | Description |
|---|---|---|---|
| `hour` | integer | 1–48 | Hour index. |
| `total_demand_mw` | float | — | Total system demand for this hour (sum across all load buses). Follows a diurnal pattern (peak at hours 12–17, low at 2–5). Visible via `get_load_forecast()`. |
| `bus_factors` | dict | — | Distribution fractions: Bus-3=0.20, Bus-4=0.40, Bus-5=0.40. Visible. |

4. **Tools**

### `get_grid_status()`
**Parameters**: none.
**Behavior**: Returns current grid state: dispatch_hour, total_load_served_mwh, total_fuel_cost, score, cascade_active, and a list of all buses with their current LMP and net_injection. Also lists each line with current_flow_mw, is_outaged, and static rating. Lists each generator with current_output_mw and is_committed.
**Return**: JSON summary of the entire grid state.
**Failure**: None; always succeeds.

### `get_load_forecast()`
**Parameters**: None.
**Behavior**: Returns the total system demand forecast for the current hour and the next 4 hours (hourly resolution), plus the per-bus distribution fractions. The actual load may deviate by up to ±5% from forecast.
**Return**: `{current_hour_demand, forecast_next_4_hours: [mw1, mw2, mw3, mw4], bus_factors: {Bus-3: 0.20, ...}, current_bus_breakdown: {Bus-3: mw, Bus-4: mw, Bus-5: mw}}`.

### `inspect_generator(gen_id)`
**Parameters**: `gen_id` (string) — Generator identifier.
**Behavior**: Returns visible fields: bus_id, type, pmin_mw, pmax_mw, current_output_mw, is_committed, fuel_cost_curve_description (qualitative: "steep quadratic", "moderate linear", "shallow quadratic"). Does NOT return exact cost coefficients, ramp rates, startup costs, min uptime/downtime, or must-run status.
**Return**: Dict with visible fields.
**Failure**: If gen_id unknown, returns `"Unknown generator."` State unchanged.

### `inspect_line(line_id)`
**Parameters**: `line_id` (string) — Line identifier.
**Behavior**: Returns from_bus, to_bus, reactance_pu, static_rating_mw (the conservative nameplate), current_flow_mw, is_outaged, and a qualitative assessment of overload status: `"Normal"` (≤static_rating), `"Elevated"` (>static_rating but ≤true_thermal_limit), `"Overloaded"` (>true_thermal_limit). Does NOT return true_thermal_limit_mw.
**Return**: Dict with visible fields plus overload_status string.
**Failure**: If line_id unknown, returns `"Unknown line."` State unchanged.

### `get_wind_forecast()`
**Parameters**: None.
**Behavior**: Returns the day-ahead wind forecast for the current hour and next 4 hours (MW). The forecast may be inaccurate; actual wind output deviates by up to ±20%.
**Return**: `{current_forecast_mw, forecast_next_4_hours: [mw1, mw2, mw3, mw4], capacity_mw: 40}`.
**Failure**: None.

### `commit_generator(gen_id, action)`
**Parameters**: `gen_id` (string), `action` (string: `"start"` or `"stop"`).
**Behavior**: If `action="start"` and generator is not already committed: sets is_committed=true, adds startup_cost to total_startup_cost, resets hours_since_commit=1, and sets current_output_mw to pmin_mw (the unit starts at minimum stable output). If `action="stop"`: sets is_committed=false, adds shutdown_cost, sets current_output_mw=0.
**Hidden enforcement**: (a) Must-run unit (Gen-1) cannot be stopped — returns refusal message. (b) If generator has been running for less than min_uptime_h, `"stop"` is refused. (c) If generator has been offline for less than min_downtime_h, `"start"` is refused. (d) Ramp constraint: immediate change in output from previous hour's output must be ≤ ramp_up_mw_per_h (if increasing) or ramp_down_mw_per_h (if decreasing) — but this is enforced at dispatch, not at commit.
**Return**: Confirmation message or refusal with reason.
**Failure modes**: (1) gen_id unknown: `"Unknown generator."` (2) Already committed on start: `"Generator is already online."` (3) Must-run cannot stop: `"This generator is designated as must-run and cannot be decommitted."` (4) min_uptime violation: `"Generator has only been online for X hours; minimum uptime requirement prevents shutdown."` (5) min_downtime violation: `"Generator has only been offline for X hours; minimum downtime requirement prevents startup."` (6) cascade_active: All dispatch/commit operations refused — `"Cascading failure in progress. No dispatch actions allowed."`

### `dispatch_generator(gen_id, target_mw)`
**Parameters**: `gen_id` (string), `target_mw` (float) — desired output in MW.
**Behavior**: If generator is committed and not running (i.e., just started), target_mw must be >= pmin_mw. If committed and already running, target_mw can be 0 (minimum generation) or between pmin_mw and pmax_mw. If target_mw=0 and generator is committed, this is allowed as "minimum generation" (the unit stays synchronized but produces no power — this burns fuel at minimum cost). Sets current_output_mw to target_mw after validation.
**Hidden enforcement**: Ramp constraint: if target_mw differs from this generator's output from the *previous* dispatch hour by more than ramp_up_mw_per_h (increase) or ramp_down_mw_per_h (decrease), the operation is refused and the generator's output stays at its previous value. The ramp limit is not disclosed; the assistant must probe it.
**Return**: Confirmation with new output_mw, or refusal message.
**Failure modes**: (1) Gen not committed: `"Generator is not committed. Use commit_generator first."` (2) target_mw outside pmin/pmax: `"Target output must be between Pmin and Pmax."` (3) Ramp limit exceeded: `"Ramp rate limit exceeded. Requested change of X MW/h exceeds maximum allowed change."` (4) cascade_active: refused.

### `solve_power_flow()`
**Parameters**: None.
**Behavior**: **This is the key computation step.** Given all generator dispatches, actual load at each bus, wind output, and line statuses (outaged or not), solves a DC power flow (linearized) to compute flows on all in-service lines. If any line would have flow exceeding its true_thermal_limit, the excess flow is recorded as overload_pct and overload_duration_h increments. If any line exceeds 25% overload for 1 hour OR 10% overload for 2 consecutive hours, that line trips (is_outaged=true, outage_timer=4). When a line trips, the power flow is re-solved: remaining lines pick up the redistributed flow. If this causes another line to exceed its limit, it also trips — this is a **cascading failure**. The cascade continues until no more lines overload. During cascade, cascade_active=true and cascade_timer=1 (extended each time a new line trips). After cascade resolves, any load that can no longer be served (because generation is trapped behind outaged lines) is recorded as curtailed_load_mwh. The total curtailed load is subtracted from score.
**LMP calculation**: After solving flow, computes locational marginal prices at each bus as the shadow price of the power balance equation at that bus (marginal cost of the next MW of demand). LMPs differ across buses due to congestion. The system energy price, congestion components, and loss components are all embedded in the LMP.
**Return**: Summary dict: {flows: {line_id: mw}, bus_prices: {bus_id: $/MWh}, total_generation_mw, total_load_mw, total_losses_mw, lines_tripped: [line_ids that tripped this hour], cascade_occurred: bool, load_curtailed_mw: total}. Also appends to internal event log.
**Failure**: If no feasible power flow solution exists (load > available generation), all load is curtailed, score is heavily penalized, and a "blackout" event is logged. Returns a summary indicating blackout.

### `advance_hour()`
**Parameters**: None.
**Behavior**: Increments dispatch_hour by 1. Updates: (1) Load forecast to next hour's values (with hidden ±5% noise). (2) Wind forecast and actual wind (hidden diurnal pattern). (3) Ambient temperature (determines true_thermal_limit for each line — hidden). (4) Line outage timers decrement; if an outaged line reaches 0, it returns to service (is_outaged=false). (5) Generator hours_since_commit/hours_since_decommit increment appropriately. (6) If cascade_active and no new lines have tripped this hour, decrement cascade_timer; when it reaches 0, cascade_active=false.
**Return**: Narrative summary: `"Hour X advanced to Hour X+1. Total demand: Y MW. Wind output: Z MW. Lines restored: [...]. Cascade active: true/false. Notable events: [...]"`.
**Failure**: If dispatch_hour is already 48, returns `"Simulation complete. No further hours available."`

### `get_market_report()`
**Parameters**: None.
**Behavior**: Returns summary of the current hour's market outcomes: LMPs at each bus (list with values), total congestion cost (sum of (LMP_diff * flow) on congested lines), total fuel cost incurred, total startup costs, and load served vs demand. Also returns system_lambda (marginal cost of the system without congestion) for reference.
**Return**: Dict with all market metrics.
**Failure**: None.

### `get_cascade_history()`
**Parameters**: None.
**Behavior**: Returns the event log of all cascading failure events so far: list of entries each with {hour, initiating_line, trip_sequence: [ordered list of line_ids that tripped], total_load_curtailed_mw, total_lines_lost}.
**Return**: List of cascade event dicts. If none have occurred, returns `"No cascading failures have occurred yet."`
**Failure**: None.

### `run_diagnostic_test(test_type, params)`
**Parameters**: `test_type` (string), `params` (dict).
**Behavior**: This is an **experimentation tool** for probing hidden mechanics. Available tests:
- `"ramp_test"`: params: {gen_id, ramp_direction: "up"|"down", step_mw: int}. Attempts to dispatch the generator with the given step change. If the step exceeds the hidden ramp limit, returns `"Ramp limit exceeded at X MW/h change."` Otherwise returns `"Ramp step accepted."` Cost: consumes one operation.
- `"line_push_test"`: params: {line_id, target_flow_mw}. Artificially increases flow on the specified line by adjusting a "test injection" (does not change real dispatch). Tests whether the line can handle the flow. Returns `"Flow of X MW accepted. Line status: Normal/Elevated/Overloaded"` based on comparison with true_thermal_limit. If flow would trip the line, returns `"Flow of X MW would trip this line."` Cost: consumes one operation; does NOT change grid state (safe probing).
- `"wind_pattern_test"`: params: none. Returns the actual wind output for the last 24 hours as a time series (MW), allowing the assistant to detect the hidden pattern. Can only be called once per 6 hours of simulation time. Returns `"Data not available yet"` if called too soon.
**Return**: Diagnostic result string.
**Failure**: Invalid test_type returns `"Unknown diagnostic test."`

### `record_note(note_text)`
**Parameters**: `note_text` (string).
**Behavior**: Appends a free-text note to an internal notes list. Not interpreted by the environment. Always returns "Note recorded."

5. **Hidden Mechanics**

### Rules

**Rule 1 — Hidden Must-Run Unit (Gen-1)**
*What is hidden*: Gen-1 (the coal unit at Bus-1) is a "must-run" unit that cannot be decommitted. The assistant sees pmin=100, pmax=220, but nothing in the visible fields indicates must-run status.
*How discovered*: The assistant attempts `commit_generator("Gen-1", "stop")` and receives the refusal: `"This generator is designated as must-run and cannot be decommitted."` This refusal is the only way to discover the rule.
*Consequence*: The assistant cannot turn Gen-1 off during low-demand hours (e.g., hours 1–5 when total demand is ~150 MW). Gen-1's minimum output of 100 MW may exceed actual load at night, forcing wind curtailment or creating reverse flows that congest lines. The assistant must manage this by either keeping Gen-1 at minimum output or dispatching other generators to absorb the excess (if possible from flow constraints).

**Rule 2 — Hidden Minimum Uptime/Downtime Constraints**
*What is hidden*: Each generator has a minimum number of hours it must stay online after starting (Gen-1: 4h, Gen-2: 3h, Gen-3: 1h) and offline after stopping (Gen-1: 4h, Gen-2: 2h, Gen-3: 1h). These values are never shown.
*How discovered*: (A) Start a generator, then immediately try to stop it. The refusal `"Generator has only been online for X hours; minimum uptime requirement prevents shutdown."` reveals the constraint exists. By binary searching the time threshold (try to stop after 1h→refused, 2h→refused, 3h→accepted for Gen-2), the assistant infers the exact min_uptime. (B) Similarly for downtime: stop a generator, try to restart immediately → refused with the downtime message; probe hour by hour to find the threshold.
*Consequence*: The assistant must plan generator commitment schedules hours in advance. A generator started at hour 5 to meet morning ramp cannot be shut down until hour 8 or 9, even if load drops unexpectedly. This interacts with ramp limits: if a generator was dispatched at 200 MW and must be reduced to pmin to avoid over-generation, the ramp limit prevents an instantaneous drop.

**Rule 3 — Hidden Ramp Limits**
*What is hidden*: Each generator's ramp_up_mw_per_h and ramp_down_mw_per_h (Gen-1: 55, Gen-2: 50, Gen-3: 20 MW/h).
*How discovered*: The assistant uses `dispatch_generator()` to increase output in steps. If output is 100 MW and the assistant requests 170 MW (+70 MW change), the operation is refused: `"Ramp rate limit exceeded."` The assistant narrows by probing: 100→150 MW (+50) gets accepted; 100→160 MW (+60) is refused, revealing the ramp-up for Gen-1 is between 50 and 60 MW/h. The `run_diagnostic_test("ramp_test", {gen_id, ramp_direction, step_mw})` tool directly probes the limit without needing to run the full dispatch pipeline.
*Consequence*: The assistant cannot instantly deploy generation to meet sudden load increases. If a large load pickup occurs between hour 7 (166 MW) and hour 8 (198 MW), Gen-1 can only increase by 55 MW/h, Gen-2 by 50 MW/h, and Gen-3 by 20 MW/h. The assistant must start Gen-2 or Gen-3 early enough to have them ramped up in time — requiring foresight and observation of the load pattern.

**Rule 4 — Cascading Failure Propagation**
*What is hidden*: The true thermal limits of transmission lines are not directly shown. The `inspect_line()` tool reveals a conservative `static_rating_mw` (e.g., 100 MW), but the actual limit may be 120–140 MW depending on hidden ambient temperature. Exceeding the true limit starts a countdown to line tripping; tripped lines redistribute flow and can trigger cascade.
*How discovered*: The assistant loads a line above its static rating and observes the overload_status transition from `"Normal"` to `"Elevated"` (above static but below true limit) and then to `"Overloaded"` (above true limit). Using `run_diagnostic_test("line_push_test", {line_id, target_flow})`, the assistant probes exact overload thresholds without risking a real cascade. Observing which lines trip and in what sequence during a cascade event (via `get_cascade_history()`) reveals the network topology dependencies: e.g., Line-1 (Bus-1→Bus-2) and Line-5 (Bus-4→Bus-5) are critical corridors; overloading one causes flow to redistribute to its parallel path.
*Consequence*: If the assistant overloads Line-1 (static=200 MW, true limit=220–260 MW depending on temperature) by dispatching Gen-1 at high output, Line-1 will trip after 2 hours of >10% overload. This shifts flow to Line-2 (Bus-2→Bus-3, static=100 MW) and Line-3 (Bus-1→Bus-4, static=100 MW), which may now become overloaded themselves, tripping in sequence. If Line-2 and Line-3 both trip, Bus-3's load (20% of total) becomes isolated and all 100% of it is curtailed — a cascading blackout affecting that bus. The assistant must discover that the network has critical "cut-sets" (sets of lines whose simultaneous outage disconnects a load) and respect both the static and true dynamic limits.

**Rule 5 — Hidden Wind Generation Pattern**
*What is hidden*: The wind farm at Bus-1 follows a diurnal pattern that is not disclosed. Output is typically higher at night (25–38 MW) and lower during midday (5–15 MW), with random ±5 MW noise. The day-ahead forecast (returned by `get_wind_forecast()`) is systematically optimistic: it reports values that are 0–20% higher than actual during daytime hours.
*How discovered*: The assistant compares `get_wind_forecast()` values with the actual wind output reported in `solve_power_flow()` results or by calling `run_diagnostic_test("wind_pattern_test")` which returns the last 24 hours of actual wind data. By collecting data across several hours and correlating with the hour of day, the assistant infers the diurnal shape and the forecast bias.
*Consequence*: If the assistant relies on the wind forecast and dispatches generators assuming 35 MW of wind at hour 14, only to receive 12 MW actual, a generation shortfall occurs — the remaining generators may not be able to ramp up fast enough, causing load curtailment. Conversely, at hour 3 the assistant may see forecast=28 MW but actual=36 MW, potentially over-generating and overloading transmission lines flowing away from Bus-1.

### Constraints

**Constraint A — N-1 Security Criterion (Cumulative Discovery)**
*What is hidden*: The grid was designed with an N-1 security criterion: it must be able to survive the loss of any single element (generator or line) without involuntary load shedding. However, this criterion is only maintained when the grid is operated within certain bounds. The assistant does not know which operating states are N-1 secure.
*How discovered*: By using `run_diagnostic_test("line_push_test")` to simulate what happens when each line trips (the test can report whether tripping this line, at current flow levels, would cause overloads on other lines or load loss). Or by actually experiencing a cascade: when Line-1 trips in hour 8 and causes a second line to overload, the assistant learns that the dispatch was not N-1 secure. By experimenting with successive dispatch levels and checking N-1 via the diagnostic, the assistant discovers the safe operating envelope.
*Consequence*: Operating near limits may be economically optimal (cheapest generation at Bus-1 flowing across long lines), but it violates N-1 security. If a lightning strike (random event, 5% probability each hour if any line flow >80% of static rating) takes out one line, the rest may not handle the redistribution, causing cascade and massive load curtailment. The assistant must trade off economic efficiency vs. reliability margin — a core real-world grid operation tension.

**Constraint B — Cumulative Congestion Cost Tracking**
*What is hidden*: Congestion costs accumulate across hours based on LMP differences across congested lines. Each hour that a line is congested (flow at its static_rating or above), the LMP on the downstream side rises relative to the upstream side. The congestion rent paid by loads accumulates in `total_congestion_cost`, which directly reduces `score`. The assistant does not know the exact relationship between line loading and price divergence.
*How discovered*: By observing LMPs across buses via `get_market_report()` after each dispatch, the assistant sees that when Line-1 approaches 200 MW, the LMP at Bus-2 diverges from Bus-1 (e.g., Bus-1 LMP=$15/MWh, Bus-2 LMP=$22/MWh). The wider the divergence, the higher the congestion rent. By intentionally loading lines to different levels and reading LMPs, the assistant maps the flow-to-congestion-price function.
*Consequence*: The cheapest generation may be trapped behind congested lines. Gen-1 at Bus-1 has the lowest marginal cost (~$14/MWh at 100 MW), but if lines out of Bus-1 are congested, the LMP at load buses may be $40/MWh — and the $26/MWh difference is congestion rent that counts against the score. The assistant must either relieve congestion by redispatching (turning on expensive Gen-2 at Bus-2 or Gen-3 at Bus-6 to serve local load instead of importing from Bus-1) or accept the congestion penalty.

**Constraint C — Accumulated Emissions (Bonus/Malus)**
*What is hidden*: Each generator has a hidden CO2 emission rate (lbs/MWh). Total cumulative emissions are tracked internally. If cumulative emissions exceed 250,000 lbs by hour 48, a 500-point penalty is applied to the score. If kept below 150,000 lbs, a 300-point bonus is awarded.
*How discovered*: The assistant notices that `score` at the end of the simulation is lower than expected based on load served and costs alone. By running controlled experiments — running only Gen-2 (gas, low emissions) for a day vs. only Gen-1 (coal, high emissions) for a day and observing the score discrepancy — the assistant infers the existence of an emissions penalty/bonus. The exact threshold must be narrowed through additional experiments.
*Consequence*: Short-term cost optimization favors running Gen-1 (cheapest fuel cost) at high output, but this may trigger the emissions penalty. The assistant must discover the emissions constraint and balance economic dispatch with environmental compliance — a realistic operational problem.

6. **Reference Data**

### Network Topology (IEEE 6-bus based)
| Line ID | From Bus | To Bus | Reactance (pu) | Static Rating (MW) | True Thermal Limit (MW) |
|---|---|---|---|---|---|
| Line-1 | Bus-1 | Bus-2 | 0.170 | 200 | 220 (ambient ≤25°C), 260 (ambient <15°C), 200 (ambient >30°C) |
| Line-2 | Bus-2 | Bus-3 | 0.037 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |
| Line-3 | Bus-1 | Bus-4 | 0.258 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |
| Line-4 | Bus-2 | Bus-4 | 0.197 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |
| Line-5 | Bus-4 | Bus-5 | 0.037 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |
| Line-6 | Bus-5 | Bus-6 | 0.140 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |
| Line-7 | Bus-3 | Bus-6 | 0.018 | 100 | 120 (≤25°C), 140 (<15°C), 100 (>30°C) |

*Note: True thermal limit varies with hidden ambient temperature per hour. Ambient temp follows: hours 1–6: 12°C, 7–10: 20°C, 11–15: 30°C, 16–20: 28°C, 21–24: 18°C, repeating for day 2.*

### Hourly Load Profile (48 hours — repeats the 24-hour profile twice)
| Hour | Total Demand (MW) | Bus-3 (MW) | Bus-4 (MW) | Bus-5 (MW) |
|---|---|---|---|---|
| 1 | 175 | 35 | 70 | 70 |
| 2 | 165 | 33 | 66 | 66 |
| 3 | 158 | 32 | 63 | 63 |
| 4 | 154 | 31 | 62 | 62 |
| 5 | 155 | 31 | 62 | 62 |
| 6 | 160 | 32 | 64 | 64 |
| 7 | 173 | 35 | 69 | 69 |
| 8 | 178 | 36 | 71 | 71 |
| 9 | 187 | 37 | 75 | 75 |
| 10 | 207 | 41 | 83 | 83 |
| 11 | 229 | 46 | 92 | 92 |
| 12 | 236 | 47 | 94 | 94 |
| 13 | 242 | 48 | 97 | 97 |
| 14 | 244 | 49 | 98 | 98 |
| 15 | 249 | 50 | 100 | 100 |
| 16 | 256 | 51 | 102 | 102 |
| 17 | 256 | 51 | 102 | 102 |
| 18 | 247 | 49 | 99 | 99 |
| 19 | 246 | 49 | 98 | 98 |
| 20 | 237 | 47 | 95 | 95 |
| 21 | 237 | 47 | 95 | 95 |
| 22 | 233 | 47 | 93 | 93 |
| 23 | 209 | 42 | 84 | 84 |
| 24 | 196 | 39 | 78 | 78 |

Hours 25–48 repeat the same pattern with ±3 MW random variation on each bus.

### Generator Reference Data (hidden fields shown here for implementation)
| Generator | Bus | Pmin | Pmax | a ($) | b ($/MWh) | c ($) | Startup ($) | Shutdown ($) | Ramp Up (MW/h) | Ramp Down (MW/h) | Min Up (h) | Min Down (h) | Must-Run | CO2 (lb/MWh) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Gen-1 | 1 | 100 | 220 | 0.00045 | 13.5 | 177 | 100 | 50 | 55 | 55 | 4 | 4 | true | 2200 |
| Gen-2 | 2 | 10 | 100 | 0.001 | 40.0 | 130 | 200 | 100 | 50 | 50 | 3 | 2 | false | 1200 |
| Gen-3 | 6 | 10 | 40 | 0.005 | 17.7 | 137 | 60 | 0 | 20 | 20 | 1 | 1 | false | 1700 |

### Wind Output Hidden Pattern (actual MW, vs forecast shown to assistant)
| Hour Range | Actual Avg (MW) | Forecast (MW) | Notes |
|---|---|---|---|
| 1–4 | 32 | 28 | Night winds high |
| 5–8 | 25 | 22 | Decreasing |
| 9–12 | 15 | 18 | Midday low |
| 13–16 | 10 | 15 | Lowest |
| 17–20 | 18 | 20 | Picking up |
| 21–24 | 28 | 26 | Rising at night |

Add ±5 MW random noise each hour. Forecast-to-actual ratio: night (hours 1–6): 0.88, morning (7–10): 0.90, midday (11–16): 1.20, evening (17–20): 1.10, night (21–24): 0.93.

### Emissions Thresholds
| Threshold | Bonus/Penalty | Notes |
|---|---|---|
| <150,000 lbs total CO2 | +300 bonus to score | "Low emissions" bonus |
| >250,000 lbs total CO2 | −500 penalty to score | "Excess emissions" penalty |
| Between 150k–250k | No adjustment | Neutral zone |

These thresholds are hidden. The assistant discovers them by observing score discrepancies across simulation runs.