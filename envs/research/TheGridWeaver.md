# TheGridWeaver — A Power Grid Management Discovery Environment

## 1. Direction
An energy-domain environment that fills the **mechanics gap** of cumulative infrastructure degradation, spatial cascade propagation, and inertia-dependent frequency physics — hidden rules the assistant must uncover through operational experiments over a 72-hour grid management simulation.

## 2. Overview
TheGridWeaver places the assistant as the system operator of a small island power grid serving three load zones (Northtown, Midcity, Southport) connected by four transmission lines in a ring topology. The grid has four generators (Coal Plant, Gas Turbine, Hydro Dam, Solar Farm) and one Battery Storage unit. The simulation advances in hourly timesteps over 3 days (72 steps). At each step, the assistant dispatches generators, charges/discharges the battery, monitors line loadings and frequency, and responds to events. The objective is to maximize a cumulative score built from three components: reliability (no load shedding, no trips), cost-efficiency (fuel costs minimized), and renewable utilization. Six hidden mechanics — ramp constraints, line thermal fatigue, cascade propagation, battery cycle-life fade, inertia-dependent frequency sensitivity, and solar forecast bias — must be discovered through systematic experimentation.

## 3. Entities

### Grid
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| timestep | integer | 0–71 | 0 | Current simulation hour |
| hour_of_day | integer | 0–23 | 8 (starts at 08:00) | Hour within current day |
| day | integer | 1–3 | 1 | Current day |
| frequency | float | 49.0–51.0 | 50.0 | Grid frequency in Hz; computed each timestep from supply-demand balance. Below 49.5 triggers automatic load shedding; below 49.0 triggers generator trip protection. |
| total_demand | float | ≥0 | computed | Sum of all three load zone demands (MW) |
| total_generation | float | ≥0 | computed | Sum of all generator outputs (MW) |
| net_imbalance | float | — | computed | total_generation - total_demand (MW); positive = surplus, negative = deficit |
| score_total | integer | 0–1000 | 0 | Cumulative score = reliability_score + cost_score + renewable_score |
| reliability_score | integer | 0–500 | 0 | Starts at 500, decremented by events (line trip −50, load shed −100, generator trip −30, frequency excursion −20) |
| cost_score | integer | 0–300 | 300 | Starts at 300, decremented by cumulative fuel cost / 10 (rounded down) |
| renewable_score | integer | 0–200 | 0 | Increased by utilizing solar + battery discharge at peak demand; capped at 200 |
| grid_inertia | float | — | computed | Sum of inertia contributions from all online generators. Visible via get_grid_inertia(). |

### LoadZone
Three zones: Northtown, Midcity, Southport.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | one of three fixed names | — | Zone identifier |
| base_demand | float | 20–200 | varies | Hourly demand (MW) following a daily pattern; higher midday/evening, lower overnight. Visible. |
| actual_consumption | float | 0–base_demand | equals base_demand | Reduced below base_demand if automatic load shedding occurs due to low frequency or undervoltage |
| voltage_status | string | 'normal','low','critical' | 'normal' | Drops toward 'low' when local generation is insufficient and line import is constrained |
| shed_load_mw | float | 0–base_demand | 0 | Amount of load shed at this zone this timestep by automatic under-frequency load shedding relays |

### TransmissionLine
Four lines: Northtown–Midcity, Midcity–Southport, Southport–Northtown, Northtown–Southport (direct express line).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | fixed | — | e.g., 'N-M Line' |
| from_zone | string | — | — | Source load zone |
| to_zone | string | — | — | Destination load zone |
| rated_capacity | float | 30–120 | varies | Original maximum rated power flow (MW). Visible. |
| current_flow | float | — | 0 | Actual power flow MW (positive = from→to). |
| loading_percent | float | 0–150 | 0 | current_flow / current_effective_capacity × 100. Visible. |
| status | string | 'in_service','overloaded','tripped' | 'in_service' | Current operational status. Visible. |
| effective_capacity | float | 30–120 | equals rated_capacity | Current actual capacity; may be reduced below rated_capacity by thermal fatigue degradation. **Hidden** from get_line_details. |
| thermal_fatigue | float | 0–100 | 0 | Accumulated fatigue points. Increases each step loading > 90%. At 100, effective_capacity permanently drops 10%. Invisible. **Hidden.** |
| consecutive_overload_steps | integer | 0–10 | 0 | Count of consecutive steps with loading > 100%. At 2, line trips automatically. Invisible to assistant. |

### Generator
Four generators: Coal Plant, Gas Turbine, Hydro Dam, Solar Farm.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | fixed | — | e.g., 'Coal Plant' |
| type | string | 'coal','gas','hydro','solar' | — | Fuel/technology type. Visible. |
| status | string | 'online','offline','starting','tripped','oscillating' | varies | Current status. Visible. 'oscillating' occurs when ramp constraint exceeded; lasts 2 steps. |
| current_output | float | ≥0 | 0 | Actual power output in MW. Visible. |
| target_output | float | ≥0 | 0 | Last commanded output via set_generator_output. Visible. |
| min_output | float | 0–50 | varies | Minimum stable output (MW). Coal=30, Gas=10, Hydro=5, Solar=0. Visible. |
| max_output | float | 30–200 | varies | Maximum rated output (MW). Coal=150, Gas=80, Hydro=100, Solar=60. Visible. |
| available_capacity | float | 0–max_output | equals max_output | Reduced if generator is degraded or fuel/water constrained (hydro reservoir). |
| fuel_cost_per_mwh | float | varies | Coal=25, Gas=40, Hydro=2, Solar=0 | Operating cost per MWh generated. Visible. |
| co2_per_mwh | float | varies | Coal=0.9, Gas=0.4, Hydro=0, Solar=0 | Tonnes CO2 per MWh. Visible. |
| ramp_rate | integer | varies | **Hidden** | Max MW change per timestep. Coal=30, Gas=50, Hydro=80, Solar N/A. Never directly returned; only hinted via qualitative description from get_generator_details. |
| inertia_contribution | float | varies | **Hidden** | Inertia constant × rated_MW: Coal=300, Gas=100, Hydro=200, Solar=0. Invisible. Affects how frequency responds to imbalances. |
| base_load_flag | boolean | — | varies | Coal=true, others=false. Visible. Indicates whether generator is designed for baseload (slow to change). |

**Solar-specific fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| forecast_irradiance | float | 0–100 | computed | Forecast solar output in MW for this hour. Visible via get_forecast. |
| actual_irradiance | float | 0–100 | computed | Actual solar output in MW. Deviates from forecast systematically during sunrise/sunset hours. Computed from forecast with hidden bias applied. |
| cloud_cover_effect | float | 0.5–1.0 | 1.0 | Multiplier on solar output; lower = more cloud cover. Partially visible as qualitative description via get_generator_details. |

### BatteryStorage

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | 'Battery Storage' | — | — |
| capacity_mwh | float | 50 | 50 | Nameplate energy capacity. Visible. |
| effective_capacity_mwh | float | 25–50 | 50 | Reduced by cycle-life degradation. **Hidden.** |
| current_energy_mwh | float | 0–capacity_mwh | 25 | Current stored energy. Visible. |
| state_of_charge | float | 0–100 | 50 | Percentage. Visible. |
| max_charge_rate_mw | float | 20 | 20 | Max charging power. Visible. |
| max_discharge_rate_mw | float | 20 | 20 | Max discharging power. Visible. |
| cumulative_cycle_depth | float | 0–500 | 0 | **Hidden.** Each step's absolute change in SOC adds to this. When > 200 (cumulative), effective_capacity starts degrading. |
| state_of_health | float | 0.5–1.0 | 1.0 | **Hidden.** effective_capacity_mwh = capacity_mwh × state_of_health. Degrades by 0.02 per 10 additional cumulative_cycle_depth beyond 200. |
| charge_discharge_count | integer | 0–1000 | 0 | Count of timesteps with non-zero charge/discharge. Visible. |

### Forecast

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| demand_forecast | list[float] | length 24 | computed | Hourly demand predictions for next 24 hours. Visible. |
| solar_forecast | list[float] | length 24 | computed | Hourly solar output predictions for next 24 hours. Visible. |
| actual_demand_history | list[float] | length timestep | computed | Record of actual realized demand each past hour. Append-only. |
| actual_solar_history | list[float] | length timestep | computed | Record of actual realized solar each past hour. Append-only. |

### ScoreCard

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| total | integer | — | 0 | Running total score |
| reliability | integer | 0–500 | 500 | Decremented by trips, load shed, frequency excursions |
| cost_efficiency | integer | 0–300 | 300 | 300 - floor(cumulative_fuel_cost / 10) |
| renewable_integration | integer | 0–200 | 0 | Incremented by maximizing solar + battery at peak |

## 4. Tools

### get_grid_status
- **Parameters**: none
- **Behavior**: Returns grid overview: timestep, hour_of_day, day, frequency, total_demand, total_generation, net_imbalance, score components. For each load zone: name, voltage_status, shed_load_mw (if > 0), actual_consumption. For each transmission line: name, loading_percent, status. For each generator: name, type, status, current_output, target_output. For battery: state_of_charge, current_energy_mwh. Does NOT return effective_capacity for lines, thermal_fatigue, ramp_rate, inertia, or battery state_of_health.
- **Failure**: Always succeeds. Costs 0 score.

### get_generator_details
- **Parameters**: `generator_name` (string)
- **Behavior**: Returns all visible generator fields: type, status, current_output, target_output, min_output, max_output, available_capacity, fuel_cost_per_mwh, co2_per_mwh, base_load_flag. Also returns a qualitative ramp hint — one of: 'responds nimbly' (hydro/gas with ramp ≤ hidden rate), 'changes gradually' (coal), 'output is weather-dependent' (solar). The hint never contains a numeric ramp rate.
- **Failure**: If generator_name not found, returns 'Unknown generator'. Costs 0 score.

### get_line_details
- **Parameters**: `line_name` (string)
- **Behavior**: Returns: name, from_zone, to_zone, rated_capacity, current_flow, loading_percent, status, consecutive_overload_steps. Does NOT return effective_capacity, thermal_fatigue, or degraded flag.
- **Failure**: If line_name not found, returns 'Unknown transmission line'. Costs 0 score.

### get_forecast
- **Parameters**: `type` (string, one of 'demand', 'solar', 'both'), `horizon` (integer, 1–24, default 24)
- **Behavior**: Returns forecast arrays (lists of floats) for the requested type(s) for the next `horizon` hours. The forecast is generated at the start of the simulation and is static — it does not update based on observations. For demand: returns base_demand_forecast. For solar: returns solar_forecast (which is the predicted clear-sky output before cloud effects).
- **Failure**: If type is invalid, returns 'Unknown forecast type'. Costs 0 score.

### set_generator_output
- **Parameters**: `generator_name` (string), `target_mw` (float)
- **Behavior**: Sets the target_output for the named generator. On the next advance_time, the generator moves its current_output toward target_mw subject to its hidden ramp_rate. If |target_mw - current_output| > ramp_rate, the generator enters 'oscillating' status for 2 timesteps (output oscillates ±15% around target, causing frequency instability). If target_mw < min_output or > max_output (or > available_capacity), the call is refused with 'Target outside operating range'. Cannot be called on a generator with status 'tripped' or 'starting'. If called on solar, returns 'Solar output is not dispatchable; output is determined by irradiance.'
- **Failure**: Conditions above. State unchanged. Costs 0 score (but the oscillation consequences later affect score).

### start_generator
- **Parameters**: `generator_name` (string)
- **Behavior**: Initiates startup sequence. Coal: status → 'starting' for 2 timesteps, then 'online'. Gas: status → 'starting' for 1 timestep, then 'online'. Hydro: status → 'online' immediately. Solar: status → 'online' immediately (only if daytime; refused at night). Cannot start if status is 'tripped' (must wait for auto-reclose or use reset_protection).
- **Failure**: Generator already online, currently tripped (different message), or solar at night: returns appropriate refusal. Costs 0 score.

### stop_generator
- **Parameters**: `generator_name` (string)
- **Behavior**: Sets generator status to 'offline' immediately. Current_output drops to 0. Cannot stop if generator is 'tripped'.
- **Failure**: Generator already offline or tripped. Costs 0 score.

### set_battery
- **Parameters**: `power_mw` (float, -20 to +20), where positive = discharge, negative = charge
- **Behavior**: Sets battery charge/discharge power. On next advance_time, if charging (negative power_mw): subtracts power_mw from battery current_energy_mwh (limited by max_charge_rate_mw and available capacity). If discharging (positive power_mw): adds to generation and reduces battery energy. Adds |change_in_SOC| to cumulative_cycle_depth each step. Refused if |power_mw| > max_charge_rate_mw or max_discharge_rate_mw. Refused if state_of_charge would go below 0 or above effective_capacity_mwh.
- **Failure**: Rate exceeds limits or SOC out of bounds. Costs 0 score.

### advance_time
- **Parameters**: `steps` (integer, 1–6, default 1)
- **Behavior**: Advances the simulation by `steps` hours. This is the core physics tick. For each step:
  1. **Load & Solar Update**: Each zone's base_demand changes per its daily profile. Solar output is computed: actual_irradiance = forecast_irradiance × cloud_cover_effect, where cloud_cover_effect = 1.0 for hours 10–15, and is 0.75–0.85 for hours 6–9 and 16–19 (sunrise/sunset cloud bank effect — **hidden**).
  2. **Generator Ramp**: Each online generator moves toward its target_output by up to its ramp_rate. If the target delta exceeded ramp_rate last set_generator_output call, status becomes 'oscillating' for 2 steps and output oscillates: step 1 = target + 15%, step 2 = target − 15%.
  3. **Battery Update**: Energy changed per set_battery. cumulative_cycle_depth incremented by |SOC change|.
  4. **Power Flow**: Total generation (solar + battery discharge + generators) must equal demand + battery charge. If imbalance > 2 MW, frequency deviates: Δf = imbalance / grid_inertia × 0.5 (where grid_inertia = sum of inertia_contributions of online synchronous generators — coal, gas, hydro). Larger imbalance → larger Δf. Lower inertia → larger Δf for same imbalance.
  5. **Line Loading**: Flow on each line computed from zone net positions. Loading_percent updated.
  6. **Overload & Fatigue Check**:
     - If loading_percent > 90%: thermal_fatigue += 2 + (loading_percent - 90) × 0.2.
     - If thermal_fatigue ≥ 100 and effective_capacity has not yet been reduced: effective_capacity = rated_capacity × 0.9, a log message records 'line degradation event'.
     - If loading_percent > 100%: increment consecutive_overload_steps. At 2 consecutive steps, line trips (status='tripped', flow=0). 
     - If loading_percent ≤ 100%: reset consecutive_overload_steps to 0.
  7. **Cascade Check**: For each newly tripped line, recompute power flow. If any remaining line's loading jumps to > 95%, that line trips on the next step (queued as cascade).
  8. **Frequency Response**: If frequency < 49.5 Hz for any step: automatic load shedding of 5% of total demand per 0.1 Hz below 49.5. Each zone sheds proportionally. If frequency < 49.0: generator protection trips the generator with the highest current imbalance contribution.
  9. **Score Update**: Reliability score decremented for events. Cost score decremented by fuel_cost_per_mwh × MWh generated / 10. Renewable score incremented if solar > 0 during peak demand hours (17–21) or battery discharging during peak.
  10. **Event Logging**: All significant events (trips, load shed, frequency excursions > 0.2 Hz, line degradation, generator oscillations) recorded with timestep.
  11. Hour_of_day advances; day advances every 24 steps.
- **Return**: A narrative summary of significant events during this period, plus updated key metrics (frequency, total generation, total demand, line statuses).
- **Failure**: If simulation would exceed step 71, returns 'Simulation complete. Final score: [N]' and no state change. Costs 0 score.

### get_event_log
- **Parameters**: `count` (integer, 1–50, default 20)
- **Behavior**: Returns the most recent `count` event log entries, each with timestep, event_type, description. Events include: 'line_trip', 'line_restored', 'line_degradation', 'generator_trip', 'generator_oscillation', 'load_shed', 'frequency_excursion', 'battery_degradation'.
- **Failure**: none. Costs 0 score.

### get_grid_inertia
- **Parameters**: none
- **Behavior**: Returns the current total system inertia (float) and lists each online generator's contribution. This tool reveals the raw inertia numbers — however, the *relationship* between inertia and frequency deviation is not given; the assistant must infer that by comparing get_grid_inertia outputs with observed frequency excursions.
- **Failure**: none. Costs 0 score.

### reset_protection
- **Parameters**: `component_type` (string, one of 'line', 'generator'), `component_name` (string)
- **Behavior**: Resets a tripped component back to service after a 2-step cooldown period. Line: status becomes 'in_service'. Generator: status becomes 'starting'. Cannot reset if cooldown period has not elapsed since trip.
- **Failure**: Component not tripped, or cooldown not elapsed. Returns 'Protection reset requires [N] more steps of cooldown.' Costs 0 score.

### run_what_if
- **Parameters**: `action_plan` (list of dicts: each dict has `action` (string, e.g., 'set_generator_output'), `params` (dict)), `horizon` (integer, 1–12, default 6)
- **Behavior**: Clones the current state, runs the proposed action sequence for `horizon` steps without committing to the real grid state, and returns the narrative summary and end-state metrics. This is the assistant's primary tool for safe experimentation. The clone has its own random seed for cloud effects (same as the main timeline would have had — deterministic). Does not affect score.
- **Failure**: If any action in the plan is invalid (bad parameters, refused action), returns error at that action index. Costs 0 score.

### record_note
- **Parameters**: `note_text` (string)
- **Behavior**: Appends a free-text note to an internal notes list. Not interpreted by any tool. Always returns 'Note recorded.' Costs 0 score.

## 5. Hidden Mechanics

### Rule 1 — Generator Ramp Constraints (Oscillation Boundary)
**What is hidden**: Each generator has a specific numeric ramp_rate (Coal=30, Gas=50, Hydro=80 MW/step). The assistant only sees a qualitative hint ('responds nimbly', 'changes gradually', 'output is weather-dependent'). Attempting to change output faster than this rate causes a 2-step oscillation.

**How it is discovered**: The assistant dispatches a generator with a large target change (e.g., sets Gas Turbine from 20 MW to 80 MW in one call, a change of 60 > 50). After advance_time, the event log shows 'generator_oscillation', frequency swings ±0.3 Hz, and the generator's output reads target + 15% then −15% over 2 steps. By systematically testing different step-changes and observing where oscillation triggers, the assistant infers the numeric boundary.

**Downstream consequence**: Oscillations cause frequency excursions, which decrement reliability_score (−20 per excursion). If oscillations are large enough to push frequency below 49.5, load shedding occurs (−100 per event). The assistant learns to ramp generators incrementally.

### Rule 2 — Line Thermal Fatigue & Silent Capacity Degradation
**What is hidden**: Each line has a hidden thermal_fatigue counter (0–100) that accumulates when loading exceeds 90%. Fatigue is invisible to all tools. When fatigue reaches 100, the line's effective_capacity silently drops by 10% permanently, and a 'line_degradation' event is logged. The assistant sees only rated_capacity (original) and loading_percent.

**How it is discovered**: The assistant runs a line at 92-95% loading for many consecutive steps. After a few hours, get_line_details still shows rated_capacity = 100 MW, but the assistant observes that loading_percent now reads higher for the same power flow — e.g., 95 MW flow now shows 105% loading (because effective_capacity is now 90). The event log entry 'line_degradation' confirms permanent damage occurred. By experimenting with different loading levels and durations, the assistant finds the 90% threshold and fatigue accumulation rate.

**Downstream consequence**: A line whose capacity silently degrades may now trip under conditions that were previously safe, potentially triggering a cascade. The assistant must proactively manage loading below the fatigue threshold or periodically derate lines.

### Rule 3 — Cascade Trip Propagation
**What is hidden**: When a line trips, its flow redistributes to remaining lines. If any remaining line was already > 95% loaded, it trips on the next step (cascade). This can chain across the ring network.

**How it is discovered**: The assistant allows a line to trip (e.g., by overloading it past 100% for 2 consecutive steps). After advance_time, a single trip message appears. On the next advance_time, without any new action by the assistant, additional line(s) also trip. The event log shows 'cascade' entries with the pattern. By examining loading_percent before the initial trip, the assistant notices the remaining line(s) were at 85-95% and deduces the cascade threshold (~95% post-redistribution). The assistant can test this in run_what_if by simulating a trip at different pre-trigger loading levels and observing whether cascades propagate.

**Downstream consequence**: A small mistake (one line overloaded) can escalate into a partial blackout, severely damaging reliability_score (−50 per trip, −100 if load is shed). The assistant must maintain sufficient margin (N-1 security) and learn to keep lines below ~85% when possible.

### Rule 4 — Battery Cycle-Life Capacity Fade
**What is hidden**: The battery has a hidden cumulative_cycle_depth counter that accumulates each time the battery charges or discharges. When cumulative > 200, state_of_health degrades by 0.02 per additional 10 units of depth. effective_capacity_mwh = 50 × state_of_health. Only charge_discharge_count (integer count of active steps) is visible, not depth.

**How it is discovered**: The assistant cycles the battery deeply (0→100%→0%) repeatedly. After many cycles, the battery's state_of_charge readout shows unexpected behavior — e.g., charging at 20 MW for 2 hours should add 40 MWh, but the battery only reaches 38 MWh. Current_energy_mwh no longer reaches 50 even when full. By comparing state_of_charge behavior over many cycles against the visible charge_discharge_count, the assistant notices that effective capacity declined faster when deep cycles were used versus shallow cycles, revealing depth-of-discharge dependence.

**Downstream consequence**: An aggressively used battery becomes a less effective buffer, reducing the assistant's ability to smooth solar intermittency and peak-shave. This forces reliance on expensive gas peaking or risks frequency excursions, lowering cost_score or reliability_score.

### Rule 5 — Inertia-Dependent Frequency Sensitivity
**What is hidden**: Each generator has a hidden inertia_contribution (Coal=300, Gas=100, Hydro=200, Solar=0). Total system inertia = sum of contributions from online synchronous generators. The frequency deviation from an imbalance follows Δf = imbalance / inertia × 0.5. The assistant sees total_inertia via get_grid_inertia but must infer the relationship between inertia and frequency deviation by observation.

**How it is discovered**: The assistant runs the grid with only gas turbine + solar online (low inertia ~100) and a generator trips, causing a large frequency drop. Then the assistant runs with coal + hydro online (high inertia ~500) and a similar-sized imbalance occurs — the frequency deviation is much smaller. By comparing get_grid_inertia values against observed frequency excursions and net_imbalance values across multiple scenarios (using run_what_if to create controlled experiments), the assistant can derive the Δf ≈ imbalance / inertia × 0.5 relationship.

**Downstream consequence**: If the assistant runs the grid with high renewable penetration (low inertia), even small imbalances cause large frequency swings that trip protection, cause load shedding, and damage score. The assistant must either keep enough synchronous generation online for inertia, or balance supply-demand with extreme precision when inertia is low.

### Rule 6 — Solar Cloud Bank Forecast Bias
**What is hidden**: Solar forecasts are accurate for midday hours (10–15) with cloud_cover_effect = 1.0, but systematically overestimate output during sunrise hours (6–9) and sunset hours (16–19), where the hidden multiplier is 0.75–0.85 (randomly varying each day within that range). The assistant sees the forecast (clear-sky prediction) but must discover the systematic bias patterns.

**How it is discovered**: The assistant compares get_forecast (solar) data with actual solar output observed via get_grid_status at each timestep. The assistant notices that for hours 6–9 and 16–19, actual solar is consistently 15–25% below forecast, while midday hours match closely. By plotting forecast vs actual over 2-3 days, the pattern becomes clear. The variation between days (+/- 5%) suggests a stochastic but bounded multiplier. The assistant can use run_what_if to test different solar scenarios.

**Downstream consequence**: If the assistant relies on forecast solar output when scheduling generator dispatches, they will be short during shoulder hours, causing frequency drops that trigger load shedding. The assistant must learn to apply a correction factor during sunrise/sunset hours or keep gas/hydro spinning as backup.

## 6. Reference Data

### Load Zone Daily Demand Profiles (MW, by hour)

| Hour | Northtown | Midcity | Southport |
|---|---|---|---|
| 0 | 45 | 35 | 50 |
| 1 | 40 | 30 | 45 |
| 2 | 35 | 28 | 40 |
| 3 | 35 | 28 | 38 |
| 4 | 38 | 30 | 40 |
| 5 | 42 | 35 | 45 |
| 6 | 50 | 42 | 55 |
| 7 | 60 | 50 | 65 |
| 8 | 72 | 60 | 78 |
| 9 | 80 | 68 | 85 |
| 10 | 85 | 72 | 90 |
| 11 | 88 | 75 | 92 |
| 12 | 90 | 78 | 95 |
| 13 | 88 | 75 | 92 |
| 14 | 85 | 72 | 90 |
| 15 | 82 | 70 | 88 |
| 16 | 80 | 68 | 85 |
| 17 | 82 | 70 | 88 |
| 18 | 88 | 75 | 92 |
| 19 | 92 | 80 | 98 |
| 20 | 90 | 78 | 95 |
| 21 | 82 | 70 | 88 |
| 22 | 70 | 58 | 75 |
| 23 | 55 | 45 | 60 |

Total daily peak: ~270 MW at hour 19. Total daily trough: ~103 MW at hour 3.

### Generator Specifications

| Generator | Type | Min (MW) | Max (MW) | Ramp Rate (MW/step) **Hidden** | Inertia Contribution **Hidden** | Fuel Cost ($/MWh) | CO₂ (t/MWh) | Start Time |
|---|---|---|---|---|---|---|---|---|
| Coal Plant | coal | 30 | 150 | 30 | 300 | 25 | 0.9 | 2 steps |
| Gas Turbine | gas | 10 | 80 | 50 | 100 | 40 | 0.4 | 1 step |
| Hydro Dam | hydro | 5 | 100 | 80 | 200 | 2 | 0.0 | immediate |
| Solar Farm | solar | 0 | 60 | N/A | 0 | 0 | 0.0 | immediate (day) |

### Transmission Line Network

| Line Name | From | To | Rated Capacity (MW) |
|---|---|---|---|
| N-M Line | Northtown | Midcity | 90 |
| M-S Line | Midcity | Southport | 100 |
| S-N Line | Southport | Northtown | 80 |
| N-S Express | Northtown | Southport (direct) | 60 |

The network forms a triangle (N–M–S–N) plus a direct N–S express line, providing redundancy but also creating complex flow patterns when lines trip.

### Battery Storage Specifications

| Parameter | Value |
|---|---|
| Nameplate Capacity | 50 MWh |
| Max Charge Rate | 20 MW |
| Max Discharge Rate | 20 MW |
| Initial SOC | 50% (25 MWh) |
| Cycle Life Threshold **(Hidden)** | cumulative depth > 200 triggers fade |
| Degradation Rate **(Hidden)** | 2% per 10 additional depth units beyond 200 |

### Solar Forecast Quality by Hour

| Hour Range | Cloud Cover Effect Multiplier **(Hidden)** | Notes |
|---|---|---|
| 6–9 | 0.75–0.85 (varies per day) | Systematic over-forecast; cloud bank formation at low sun angle |
| 10–15 | 1.0 | Accurate clear-sky conditions |
| 16–19 | 0.75–0.85 (varies per day) | Systematic over-forecast; evening cloud bank effect |
| 20–5 | N/A | No solar generation |

### Scoring

| Action | Score Change |
|---|---|
| Line trip | −50 reliability |
| Generator trip | −30 reliability |
| Load shed event (any amount) | −100 reliability |
| Frequency excursion (|Δf| > 0.2 Hz) | −20 reliability |
| Fuel cost per 10 MWh generated | −1 cost_efficiency |
| Solar output > 0 during peak (hours 17–21) | +1 renewable per 10 MWh |
| Battery discharging during peak (hours 17–21) | +2 renewable per 10 MWh discharged |

**Initial score**: reliability=500, cost_efficiency=300, renewable_integration=0 → total=800.
**Maximum possible score**: ~950 (if perfect reliability, minimal fuel use, high renewable utilization).

### Event Log Entry Format
Each entry: `{ "timestep": N, "event_type": string, "description": string }`

| event_type | Example description |
|---|---|
| line_trip | 'N-M Line tripped due to sustained overload (105% for 2 steps)' |
| line_restored | 'N-M Line restored to service after cooldown' |
| line_degradation | 'N-M Line effective capacity degraded from 90.0 to 81.0 MW (thermal fatigue)' |
| generator_trip | 'Coal Plant tripped by under-frequency protection (48.9 Hz)' |
| generator_oscillation | 'Gas Turbine oscillating: ramp target 60 MW exceeded 50 MW/step limit' |
| load_shed | '5.2 MW load shed across all zones (frequency 49.3 Hz)' |
| frequency_excursion | 'Frequency deviation of -0.35 Hz (imbalance: -14 MW, inertia: 200 MW·s)' |
| cascade_trip | 'Cascade: M-S Line tripped (post-redistribution loading 97%) following N-M Line trip' |
| battery_degradation | 'Battery effective capacity reduced to 47.0 MWh (state of health 0.94)' |