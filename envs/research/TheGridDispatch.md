# TheGridDispatch — A Power Grid Operations Environment

## 1. Direction
A power grid operations environment that fills the **energy domain** gap with hidden generator constraints (ramp rates, min up/down times), dynamic transmission line ratings affected by ambient conditions, and cascading failure propagation — all mechanics that span multiple dispatch intervals and reward systematic experimentation.

## 2. Overview
The assistant manages a small interconnected power grid (5 generator buses, 7 transmission lines, 3 load centers, 1 battery storage) over sequential 15-minute dispatch intervals. Each interval, the assistant must set generator output levels to balance supply with varying demand while respecting hidden physical constraints. The goal is to keep the grid stable (frequency within bounds, no line overloads, no cascading failures) across 96 intervals (one full day). The environment reveals hidden generator constraints (ramp rates, minimum up/down times) only through failed dispatch attempts, and hidden transmission line thermal ratings only when ambient temperature causes them to differ from their static nameplate values. A cascading failure mechanic means that overloading a line triggers flow redistribution that can cascade to other lines — a multi-interval chain reaction the assistant must learn to anticipate.

## 3. Entities

### Grid
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| interval | integer | 1–96 | 1 | Current 15-min dispatch interval of the day |
| time_of_day | string | — | "00:00" | Clock time (advances 15 min per interval) |
| ambient_temperature | float | -10 to 45 | varies by interval | Current outside temperature (°C). Determined by a diurnal curve. Affects transmission line ampacity. Visible via get_status(). |
| wind_speed | float | 0–30 | varies | Current wind speed (m/s). Affects line cooling/ampacity. Visible via get_status(). |
| frequency | float | 49.0–51.0 | 50.0 | Grid frequency in Hz. Deviates from 50.0 when generation ≠ load. If outside 49.5–50.5 for 2+ consecutive intervals, triggers emergency load shedding. Visible via get_status(). |
| total_load | float | 0–2000 | computed | Sum of all load demands in current interval (MW). Visible. |
| total_generation | float | — | computed | Sum of all generator outputs (MW). Must equal total_load for frequency=50.0. |
| spinning_reserve | float | — | computed | Total online capacity NOT currently dispatched (sum of (gen_max - current_output) for all online generators). Hidden exact value; only qualitative band revealed by get_status(). |
| reserve_requirement | float | — | computed | Minimum spinning reserve required. Hidden. Equal to max(0.03 * total_load, largest_single_generator_capacity). Based on NERC BAL-002 standard. |
| cascade_active | boolean | — | false | True when a cascading outage is propagating. Once true, continues until the chain resolves or grid collapses. Hidden until a line trips. |
| total_operations | integer | — | 0 | Count of all dispatch and status-changing calls made. |

### Generator
Each generator instance has:

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| gen_id | string | — | — | e.g., "GEN-NUCLEAR", "GEN-COAL", "GEN-GAS-CC", "GEN-GAS-OC", "GEN-HYDRO" |
| type | string | — | — | One of: "nuclear", "coal", "gas_cc", "gas_oc", "hydro", "solar", "wind" |
| status | string | — | "online" or "offline" | Whether the unit is committed (online/synchronized) or offline. Initially all generators are online. |
| current_output | float | 0 to max_capacity | varies | Current power output in MW |
| max_capacity | float | — | see ref data | Maximum rated output in MW |
| min_output | float | — | see ref data | Minimum stable output when online (MW). Attempting to dispatch below this is refused. |
| marginal_cost | float | — | see ref data | Cost per MWh. Visible via inspect_generator(). |
| ramp_rate | float | — | hidden | Maximum MW change per 15-min interval. **Hidden.** Must be discovered by observing successful vs. refused dispatch changes. |
| min_up_time | integer | — | hidden | Minimum number of intervals the generator must remain online after startup. **Hidden.** |
| min_down_time | integer | — | hidden | Minimum number of intervals the generator must remain offline after shutdown. **Hidden.** |
| intervals_since_state_change | integer | — | 100 | Number of consecutive intervals in current status (online/offline). Starts high so generators are initially free to change status. |
| is_committable | boolean | — | true for thermal | Whether this generator can be turned on/off (solar/wind must run when available, cannot be committed). |
| fuel_type | string | — | — | "uranium", "coal", "natural_gas", "water", "sun", "wind" |

### TransmissionLine
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| line_id | string | — | — | e.g., "LINE-NC", "LINE-CG", etc. |
| from_bus | string | — | — | Source bus name |
| to_bus | string | — | — | Destination bus name |
| static_rating | float | — | see ref data | Nameplate thermal limit in MW. Visible via inspect_line(). |
| current_flow | float | — | 0 | Current power flow in MW. Visible via inspect_line(). |
| dynamic_rating | float | — | computed | Actual ampacity limit considering ambient temperature. = static_rating * temp_factor. **Hidden** — not directly revealed as a single number; the assistant sees overload warnings when flow exceeds it. |
| temp_factor | float | 0.7–1.3 | computed | Multiplier on static_rating based on ambient temp: ≥35°C→0.70, 30°C→0.80, 25°C→0.90, 20°C→1.00, 15°C→1.10, ≤10°C→1.20. Also gets +0.05 if wind_speed > 5 m/s. **Hidden.** |
| overload_intervals | integer | 0–3 | 0 | Consecutive intervals this line has been above its dynamic_rating. Resets to 0 if flow drops below. |
| is_tripped | boolean | — | false | True if the line has disconnected due to sustained overload (3 consecutive intervals at >100% rating, or 1 interval at >130% rating). |
| can_auto_reclose | boolean | — | true | Whether the line can reclose after tripping. True for all lines. After tripping, can be reclosed after 2 intervals. |
| is_disconnected | boolean | — | false | Set to true when tripped or manually switched. |

### LoadCenter
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| load_id | string | — | — | e.g., "LOAD-CITY-1", "LOAD-CITY-2", "LOAD-INDUSTRY" |
| base_demand | float | — | varies by interval | Scheduled demand in MW for this interval. Follows a diurnal pattern (peak afternoon, low overnight). Visible via inspect_load(). |
| curtailment | float | 0 | 0–100% of base | Amount of load being shed (MW). Can be set by emergency_shed_load(). |
| is_critical | boolean | — | false | True for hospital/essential loads. Curtailing critical loads is penalized more heavily. |

### BatteryStorage
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| capacity_mwh | float | 500 | 500 | Total energy capacity in MWh |
| current_charge | float | 0–500 | 250 | Current stored energy in MWh |
| max_charge_rate | float | 50 | 50 | Maximum MW charge rate |
| max_discharge_rate | float | 50 | 50 | Maximum MW discharge rate |
| round_trip_efficiency | float | 0.85 | 0.85 | Efficiency factor. Hidden. |

### SystemLog
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| entries | list | — | [] | Chronological list of events: trips, overload warnings, frequency excursions, cascade propagation steps, emergency actions. Appended automatically. Visible via get_log(). |

## 4. Tools

### get_status
Returns summary of current grid state: interval, time_of_day, ambient_temperature, wind_speed, frequency, total_load, total_generation, spinning_reserve (qualitative band only: "adequate" if ≥ reserve_requirement, "low" if 50-99%, "critical" if <50%), active cascades flag, and list of all generators with their status and current_output, and all lines with their current_flow and any overload/trip indicators. No side effects. Always succeeds.

### inspect_generator
Returns visible generator fields: gen_id, type, status, current_output, max_capacity, min_output, marginal_cost. Does NOT return ramp_rate, min_up_time, min_down_time. Failure: unknown gen_id returns "Unknown generator."

### inspect_line
Returns visible line fields: line_id, from_bus, to_bus, static_rating, current_flow, is_tripped, is_disconnected. Does NOT return dynamic_rating or temp_factor. Failure: unknown line_id returns "Unknown transmission line."

### inspect_load
Returns load_id, base_demand, curtailment, is_critical. Always succeeds.

### dispatch
Sets the output level of an online, committable generator for the current interval. Parameters: gen_id (string), target_output (float, MW). Behavior:
- If target_output < min_output, returns refused: "Generator cannot operate below its minimum stable output of X MW."
- If |target_output - current_output| > ramp_rate, returns: "Ramp rate exceeded. Generator output changed by only X MW (max allowed)." The generator is set to current_output ± ramp_rate (clamped to the sign of the intended change, or to max/min bounds). This is how ramp_rate is discovered: the assistant observes the actual change is less than requested.
- If the generator is offline and the change would be >0, returns: "Generator is offline. Use commit_generator() first."
- Otherwise, sets current_output = target_output (clamped to [min_output, max_capacity]) and returns confirmation with new output, frequency impact, and any line flow changes.
- If the generator is not committable (solar/wind), returns: "This generator's output is determined by weather conditions and cannot be dispatched."

### commit_generator
Changes the status of a committable generator to "online." Parameters: gen_id (string). Behavior:
- If already online, returns "Generator is already online."
- If intervals_since_state_change < min_down_time, returns: "Generator cannot be started yet. Must remain offline for X more intervals." This is how min_down_time is discovered.
- Otherwise sets status="online", current_output=min_output, intervals_since_state_change=0, and returns confirmation.

### shutdown_generator
Changes the status of a committable generator to "offline." Parameters: gen_id (string). Behavior:
- If already offline, returns "Generator is already offline."
- If intervals_since_state_change < min_up_time, returns: "Generator cannot be shut down yet. Must remain online for X more intervals." This is how min_up_time is discovered.
- Otherwise sets status="offline", current_output=0, intervals_since_state_change=0, and returns confirmation.

### charge_battery
Charges the battery at a given rate. Parameters: rate (float, MW, 0–max_charge_rate). Behavior:
- If grid frequency is already below 49.8 Hz, returns: "Cannot charge during under-frequency event."
- Increases current_charge by rate * 0.25 (15 min = 0.25 hours) * round_trip_efficiency (hidden). So visible charge increase is less than expected.
- The efficiency factor is discovered by noting that charging X MW for 15 min adds less than X*0.25 MWh.
- If current_charge would exceed capacity_mwh, caps at capacity and returns confirmation with note "Battery reached full charge."
- Returns new state_of_charge percentage.

### discharge_battery
Discharges the battery at a given rate. Parameters: rate (float, MW, 0–max_discharge_rate). Behavior:
- If current_charge < rate * 0.25, only discharges available energy and returns: "Insufficient charge. Discharged X MWh (all available)."
- Reduces current_charge by rate * 0.25 / round_trip_efficiency (hidden). So discharging yields less useful energy than expected from the charge amount.
- Returns new state_of_charge percentage.

### emergency_shed_load
Curtails a percentage of load at a load center. Parameters: load_id (string), percentage (float, 0–100). Behavior:
- If frequency is > 49.5 Hz and no cascade_active, returns: "Emergency load shedding not recommended unless frequency is below 49.5 Hz or a cascade is in progress." (The tool still works if called anyway, but penalized in scoring.)
- Sets curtailment = base_demand * percentage/100.
- Reduces total_load accordingly. Helps stabilize frequency.
- If load is critical, a penalty marker is recorded.
- Returns confirmation with new load value.

### switch_line
Manually disconnects or reconnects a transmission line. Parameters: line_id (string), action ("open" or "close"). Behavior:
- If action="open" and line is already disconnected, returns "Line is already disconnected."
- If action="close" and is_tripped is true and fewer than 2 intervals have passed since trip, returns: "Line cannot be reclosed yet. Minimum 2 intervals (30 min) required after a trip."
- If action="close" and line is already connected, returns "Line is already connected."
- Otherwise changes is_disconnected and updates the grid topology for flow calculations.
- Closing a line after a cascade has started may cause immediate re-overload if the underlying condition hasn't resolved.

### advance_interval
Advances the simulation by one 15-minute dispatch interval (96 intervals = one day). Behavior:
1. Increments interval, advances time_of_day by +15 min.
2. Updates ambient_temperature and wind_speed based on diurnal curve (hidden to assistant).
3. Updates total_load based on diurnal demand curve for each LoadCenter.
4. Applies ramp checks: verifies each generator's output change from its commanded value is within its ramp_rate. If not, clamps output.
5. Runs power flow calculation (DC approximation): computes flows on all lines based on generator outputs, load demands, and grid topology (accounting for any disconnected lines).
6. For each line: if flow > dynamic_rating, increments overload_intervals. If overload_intervals >= 3, trips the line (is_tripped=true, is_disconnected=true). If flow > 1.3 * dynamic_rating, trips immediately (instantaneous overcurrent).
7. If any line trips, recalculates power flow. If any remaining line now exceeds its dynamic_rating by >20%, triggers cascade: that line also trips (propagation). Continues until no further overloads or grid is islanded.
8. Computes frequency: if total_generation > total_load, frequency rises proportionally; if total_generation < total_load, frequency drops. Rate of change = (gen - load) / total_inertia * 50. Special: if frequency drops below 49.0 Hz, automatic under-frequency load shedding engages (non-critical loads curtailed by 10% per interval until frequency stabilizes above 49.5).
9. Checks spinning_reserve against reserve_requirement. If reserve_requirement not met and a generator trips, marks a "reserve deficiency event" in log.
10. Increments each generator's intervals_since_state_change by 1.
11. Returns a narrative summary of all significant events: load changes, line flow changes, any overload warnings ("Line X at 92% of rating"), any trips, any cascade propagation steps, frequency deviation, any automatic actions taken.

If the grid enters a state where total generation cannot meet total load (islanded with insufficient generation), returns "GRID COLLAPSE — The grid has experienced a blackout. End state." and the environment is in a terminal failure state.

Failure: cannot be called if grid has collapsed or cascade_active with no path to resolution.

### get_log
Returns the SystemLog: chronological list of all events (overload warnings, trips, frequency excursions, emergency actions, cascade steps, reserve deficiency events). No side effects.

### record_hypothesis
Appends a free-text hypothesis to an internal notes list. Not interpreted by the environment. Always succeeds. Returns 'Hypothesis recorded.'

## 5. Hidden Mechanics

### Rule 1 — Generator Ramp Rate Constraints
**What is hidden:** Each thermal generator has a ramp_rate (MW per 15-min interval) that is never exposed by any tool. Coal generators can adjust ~20 MW per interval; combined-cycle gas ~40 MW; open-cycle gas ~80 MW; nuclear ~10 MW; hydro can adjust fully instantly (effectively unlimited). The assistant only knows each generator's max_capacity and current_output.

**How it is discovered:** The assistant calls dispatch(gen_id="GEN-COAL", target_output=300) when the generator is at 200 MW, expecting a +100 MW increase. The tool returns: "Ramp rate exceeded. Generator output changed by only 20 MW (max allowed)." The generator is now at 220 MW. By systematically testing different delta values, the assistant can bracket the ramp rate: a request for +19 MW succeeds, +20 succeeds, +21 fails (clamped to +20). This reveals the ramp_rate = 20 MW/interval.

**Consequence:** Ramp rate limits mean the assistant cannot instantly respond to rapid load changes with any single generator. A sudden +150 MW load increase at 08:00 (morning ramp) requires anticipating the need and pre-ramping generators across multiple intervals, or using the battery/battery for fast response. Failure to plan ahead results in frequency excursions (load > generation → frequency drops) that can trigger under-frequency load shedding.

### Rule 2 — Minimum Up Time and Down Time
**What is hidden:** Each thermal generator has a min_up_time and min_down_time (in intervals). Coal: min_up=8 intervals (2 hours), min_down=4 intervals (1 hour). CCGT: min_up=4, min_down=2. OCGT: min_up=1, min_down=1. Nuclear: min_up=96 (must run all day). Hydro: 0 (free to cycle). These are never shown by any inspection tool.

**How it is discovered:** The assistant starts a gas CC unit, dispatches it for two intervals, then calls shutdown_generator("GEN-GAS-CC"). The tool returns: "Generator cannot be shut down yet. Must remain online for X more intervals." The exact remaining intervals are stated, so the assistant learns that min_up_time=4 by noting it was told "2 more intervals" after being online for 2 intervals. Similarly, trying to restart a recently-shut-down coal unit too soon reveals min_down_time.

**Consequence:** The assistant cannot economically follow the load shape by turning generators on and off freely. A midday peak might call for starting a gas OC unit at 11:00 — but once started, it must run for at least 1 interval (15 min), and after shutdown must stay off for 1 interval. This means the assistant must think ahead about whether a generator committed for peak will be needed in the next valley period. Starting too many generators early leads to oversupply and frequency rise; starting too late leads to scarcity and frequency drop.

### Rule 3 — Dynamic Transmission Line Ratings (Ambient-Temperature-Dependent)
**What is hidden:** Each transmission line has a static_rating (visible via inspect_line) that is a conservative nameplate value. However, the actual ampacity (dynamic_rating) changes with ambient temperature and wind speed per IEEE Std 738. On a hot day (35°C+), actual capacity is only 70% of static_rating. On a cold day (10°C or below), actual capacity is 120%. High wind adds 5%. This temp_factor is never directly revealed.

**How it is discovered:** The assistant dispatches generation causing a line flow of 110 MW on a line with static_rating=120 MW — seemingly safe (92%). On a 35°C afternoon, the next advance_interval call reports: "WARNING: LINE-CG at 131% of rating (flow=110 MW, effective limit ~84 MW)." The assistant realizes the line is overloaded despite being under the static_rating. By correlating ambient_temperature (visible in get_status) with overload thresholds at different flow levels, the assistant can infer the temp_factor curve: e.g., at 35°C a line with static_rating 120 overloads at ~84 MW → factor ≈ 0.70.

**Consequence:** Transmission capacity is not static. On a hot summer afternoon when load is highest and cooling-dependent generation is most needed, line ratings are at their lowest — a double whammy. The assistant must keep flows well below static ratings on hot days, or risk cascading trips. Conversely, on cold windy nights, lines can carry more than their nameplate, creating opportunities to import cheaper power across the grid.

### Rule 4 — Cascading Failure Propagation
**What is hidden:** When a transmission line trips (3 consecutive overload intervals or instantaneous >130%), power flow instantly redistributes to remaining parallel paths. This redistribution can push other lines over their dynamic_rating. Those lines may then trip in subsequent intervals, causing further redistribution. A single line trip can thus trigger a domino-effect chain reaction across the grid. Additionally, when a line trips, there is a hidden "protection system hidden failure" probability: for the immediately following interval, adjacent lines have a 10% chance of tripping prematurely at only 80% of their rating (simulating relay miscoordination per the hidden failure model from Chen, Thorp & Dobson, 2005).

**How it is discovered:** The assistant allows a line to reach 3 overload intervals on a hot day. advance_interval is called. The first line trips. The log reports: "LINE-CG tripped (sustained overload). Recalculating power flow... LINE-C2 now at 115% of rating." Next advance_interval: "LINE-C2 tripped (overload cascade)." Eventually the assistant observes it losing multiple lines from a single trigger point. The protection hidden failure is discovered when a line trips unexpectedly at a moderate load level immediately after an adjacent line tripped — the log entry says "LINE-XX tripped (protection system anomaly)" rather than the usual overload message.

**Consequence:** A single "small" overload can trigger a catastrophic blackout. The assistant must maintain safety margins (keep lines well under rating, especially in summer) rather than running the grid at the edge. Preemptive line switching (using switch_line to open a congested path) can force flow to safer paths and prevent cascades, but at the cost of reduced transfer capability. The cascade is discovered only through experiencing it — and a full grid collapse is a terminal failure.

### Rule 5 — Spinning Reserve Requirement
**What is hidden:** NERC BAL-002 requires the grid to carry contingency reserve (spinning reserve) equal to the greater of: (a) the capacity of the largest single generator, or (b) 3% of total load + 3% of total generation. This reserve_requirement is never explicitly stated. The spinning_reserve field in get_status only shows qualitative bands ("adequate", "low", "critical"), never the numeric threshold or the formula.

**How it is discovered:** The assistant runs the grid with several generators at max output and low total online capacity headroom. get_status returns: "Spinning reserve: critical." If a large generator then trips (simulated as a random contingency event on advance_interval about 5% of intervals after interval 20), the frequency drops sharply because there is insufficient ramping capacity to replace it. The log records: "Reserve deficiency event — insufficient spinning reserve to cover loss of GEN-COAL (200 MW)." By comparing the headroom at which this warning appears against total_load and largest generator, and observing the threshold at which "low" becomes "critical", the assistant can infer the formula through systematic experimentation.

**Consequence:** Running generators at full output to minimize cost leaves no headroom for contingencies. The assistant must keep some capacity unloaded but online (spinning reserve) — incurring the fuel cost of running those generators at part load — to be ready for the sudden loss of the largest unit. Failure to maintain adequate reserve means a single generator trip causes a frequency excursion severe enough to trigger under-frequency load shedding or even collapse. The tradeoff between economic efficiency (run cheap baseload at max) and reliability (keep spare capacity) is the core strategic tension of the environment.

## 6. Reference Data

### Generators
| gen_id | type | max_capacity (MW) | min_output (MW) | ramp_rate (MW/interval) | min_up_time (intervals) | min_down_time (intervals) | marginal_cost ($/MWh) |
|---|---|---|---|---|---|---|---|
| GEN-NUCLEAR | nuclear | 400 | 300 | 10 | 96 | 96 | 10 |
| GEN-COAL | coal | 300 | 120 | 20 | 8 | 4 | 25 |
| GEN-GAS-CC | gas_cc | 250 | 75 | 40 | 4 | 2 | 45 |
| GEN-GAS-OC | gas_oc | 100 | 20 | 80 | 1 | 1 | 70 |
| GEN-HYDRO | hydro | 200 | 0 | unlimited | 0 | 0 | 5 |
| GEN-SOLAR | solar | 150 | 0 | N/A (weather-dependent) | N/A | N/A | 0 |
| GEN-WIND | wind | 200 | 0 | N/A (weather-dependent) | N/A | N/A | 0 |

Note: ramp_rate, min_up_time, min_down_time are HIDDEN from the assistant. Marginal_cost, max_capacity, min_output are VISIBLE.

### Transmission Lines
| line_id | from_bus | to_bus | static_rating (MW) |
|---|---|---|---|
| LINE-NC | BUS-NUCLEAR | BUS-CITY | 180 |
| LINE-CC | BUS-COAL | BUS-CITY | 150 |
| LINE-CG | BUS-CITY | BUS-GAS | 120 |
| LINE-CH | BUS-CITY | BUS-HYDRO | 100 |
| LINE-C2 | BUS-CITY | BUS-CITY-2 | 140 |
| LINE-2I | BUS-CITY-2 | BUS-INDUSTRY | 200 |
| LINE-CI | BUS-CITY | BUS-INDUSTRY | 160 |

### Load Centers — Diurnal Demand Pattern (MW base, before curtailment)
| Load ID | 00:00 | 02:00 | 04:00 | 06:00 | 08:00 | 10:00 | 12:00 | 14:00 | 16:00 | 18:00 | 20:00 | 22:00 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| LOAD-CITY-1 | 300 | 280 | 260 | 300 | 450 | 480 | 500 | 520 | 510 | 480 | 420 | 350 |
| LOAD-CITY-2 | 200 | 180 | 170 | 200 | 320 | 350 | 370 | 380 | 370 | 340 | 290 | 240 |
| LOAD-INDUSTRY | 250 | 250 | 250 | 250 | 350 | 400 | 400 | 400 | 400 | 350 | 300 | 250 |

Total demand ranges from ~680 MW (overnight minimum) to ~1300 MW (afternoon peak).

### Ambient Temperature Diurnal Curve
| Interval (approx time) | Temperature (°C) |
|---|---|
| 00:00–04:00 (intervals 1–16) | 10–15 |
| 04:00–08:00 (17–32) | 10–20 |
| 08:00–12:00 (33–48) | 20–30 |
| 12:00–16:00 (49–64) | 30–38 |
| 16:00–20:00 (65–80) | 25–35 |
| 20:00–24:00 (81–96) | 15–25 |

Wind speed varies randomly between 0–10 m/s, slightly higher in afternoon.

### Solar Generator Output Pattern
| Time | Output (% of 150 MW capacity) |
|---|---|
| Before 06:00 | 0% |
| 06:00 | 10% |
| 08:00 | 50% |
| 10:00 | 80% |
| 12:00 | 95% |
| 14:00 | 85% |
| 16:00 | 60% |
| 18:00 | 20% |
| 20:00+ | 0% |

### Wind Generator Output
Varies stochastically 20–80% of 200 MW capacity, with slight diurnal pattern (windier at night and afternoon, calmer morning and evening).

### Temperature Factor for Dynamic Line Rating (IEEE 738-inspired)
| Ambient Temp (°C) | temp_factor |
|---|---|
| ≤10 | 1.20 |
| 15 | 1.10 |
| 20 | 1.00 |
| 25 | 0.90 |
| 30 | 0.80 |
| ≥35 | 0.70 |

Add +0.05 if wind_speed > 5 m/s. The dynamic_rating = static_rating * temp_factor. This factor is HIDDEN — the assistant infers it by observing overloads at different temperatures.