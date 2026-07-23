# ThePowerHub — A Smart Building Energy Management Environment

## 1. Direction
Fills the **energy** domain gap with a smart-building energy management simulation where the assistant must discover hidden time-of-use rate structures, weather-dependent solar generation, battery degradation mechanics, and building thermal dynamics by probing the system's state through iterative operational decisions.

## 2. Overview
The assistant manages a residential smart building's energy systems over a 7-day simulation (168 hourly timesteps). The building has a 6 kW solar array, a 13.5 kWh lithium-ion battery (Tesla Powerwall-class), an air-source heat pump HVAC system, an electric vehicle charger, and a grid connection under a time-of-use tariff. Each hour, the assistant can observe meter readings, indoor/outdoor temperature, solar generation, and battery state of charge; make decisions about thermostat setpoints, battery charging/discharging, EV charging, and appliance scheduling; then advance time. Hidden mechanics span multiple hours and involve cumulative effects (degradation, thermal inertia, rate discovery) that the assistant must reverse-engineer through systematic experimentation.

## 3. Entities

### Building
The physical structure with thermal properties.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `indoor_temperature` | float | 10.0–35.0 °C | 20.0 | Current indoor air temperature. Changed by `set_thermostat` → HVAC operation → heat flow each timestep. Visible. |
| `outdoor_temperature` | float | -10.0–40.0 °C | varies | External temperature from weather. Not directly controllable. Visible via `get_weather`. |
| `hvac_mode` | string | "off","heat","cool" | "off" | Current HVAC operating mode. Set by `set_thermostat`. |
| `hvac_setpoint` | float | 16.0–28.0 °C | 21.0 | Target temperature for HVAC. Set by `set_thermostat`. |
| `hvac_running` | boolean | — | false | Whether HVAC compressor is actively running this hour. Computed each timestep from setpoint vs indoor temp. |
| `hvac_power_kw` | float | 0.0–4.5 | 0.0 | Power drawn by HVAC this hour (kW). Depends on COP which depends on outdoor temp. |
| `thermal_resistance` | float | (hidden) | 0.15 | Building envelope thermal resistance in °C/kW. **Hidden.** Determines how fast indoor temp drifts toward outdoor temp when HVAC is off. |
| `thermal_capacitance` | float | (hidden) | 2.5 | Building thermal mass in kWh/°C. **Hidden.** Determines thermal inertia. |
| `baseload_kw` | float | 0.2–1.5 | varies | Hourly baseload from lights, electronics, etc. Follows a hidden occupancy pattern. Visible on meter reading. |

### SolarArray
The rooftop photovoltaic system.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `capacity_kw` | float | 6.0 | 6.0 | Peak rated capacity. Visible. |
| `generation_kw` | float | 0.0–6.0 | computed | Actual power output this hour. Depends on sun position (time-of-day, season), cloud cover (hidden weather state), and panel orientation. Visible via `get_solar_generation`. |
| `total_kwh_generated` | float | ≥0 | 0 | Cumulative energy produced. |
| `panel_tilt` | int | 30 | 30 | Panel tilt angle in degrees. Fixed. |
| `panel_azimuth` | int | 180 | 180 | Panel azimuth (180=south-facing). Fixed. |

### Battery
Lithium-ion energy storage system.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `nominal_capacity_kwh` | float | 13.5 | 13.5 | Original capacity when new. Visible. |
| `current_capacity_kwh` | float | 8.0–13.5 | 13.5 | Current usable capacity after degradation. **Hidden** until cumulative degradation reaches detectable threshold. |
| `state_of_charge` | float | 0.0–1.0 | 0.5 | Fraction of current capacity. Visible via `get_battery_status`. |
| `soc_kwh` | float | 0.0–current_capacity | computed | Absolute stored energy. |
| `charge_power_kw` | float | 0.0–5.0 | 0.0 | Power drawn to charge (positive) or discharged (negative). Set by `set_battery_power`. |
| `total_cycles` | float | ≥0 | 0 | Cumulative equivalent full cycles. **Hidden.** Incremented each timestep by (|discharge_kwh| / current_capacity) * 0.5. |
| `degradation_factor` | float | 0.6–1.0 | 1.0 | Multiplier on capacity. **Hidden.** Updated after each full cycle equivalent based on depth-of-discharge during that cycle. |
| `round_trip_efficiency` | float | 0.90 | 0.90 | Round-trip efficiency. 90% of energy put in can be extracted. Visible via `inspect_component("battery")`. |
| `max_charge_rate` | float | 5.0 | 5.0 | Max charge power in kW. Visible. |
| `max_discharge_rate` | float | 5.0 | 5.0 | Max discharge power in kW. Visible. |

### HVAC
Air-source heat pump providing heating and cooling.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `type` | string | "heat_pump" | "heat_pump" | Visible via `inspect_component`. |
| `cop_heating` | float | 1.5–5.0 | computed | Coefficient of Performance in heating mode. **Hidden formula** based on outdoor temperature: COP ≈ 0.094×T_out + 4.34, clipped to [1.5, 5.0]. Source: NREL empirical model (Marsik et al. 2023). Degraded by -0.1 per 100 hours of continuous runtime without cycling. |
| `cop_cooling` | float | 1.5–4.5 | computed | Coefficient of Performance in cooling mode. Similar temperature-dependent formula. |
| `rated_power_kw` | float | 4.5 | 4.5 | Compressor rated electrical input. |
| `runtime_hours` | int | ≥0 | 0 | Cumulative runtime hours since last full cycle (compressor on for <30 min resets). **Hidden.** Used to compute COP degradation from continuous runtime. |
| `min_off_hours` | int | 1 | 1 | Minimum hours HVAC must remain off after cycling off (compressor protection). Enforced by the environment — if assistant changes setpoint back within 1 hour of turning off, the HVAC ignores the command. |

### EVCharger
Electric vehicle charging station.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `connected` | boolean | — | varies | Whether an EV is plugged in. Follows hidden occupancy schedule (EV arrives home at ~18:00 weekdays, departs at ~08:00). |
| `charge_power_kw` | float | 0.0–7.2 | 0.0 | Power drawn for EV charging. Set by `set_ev_charger`. |
| `battery_size_kwh` | float | 60 | 60 | EV battery capacity. |
| `ev_soc` | float | 0.0–1.0 | var | EV state of charge (0–100%). Arrives at specific SOC depending on a hidden daily driving distance (10–40 kWh consumed). |
| `charging_efficiency` | float | (hidden) | 0.85 at 7.2kW, 0.92 at 3.6kW | **Hidden.** Charging losses depend on rate. Discoverable by comparing energy drawn from grid vs EV SOC increase. |
| `target_soc` | float | 1.0 | 1.0 | Target SOC by departure time. Not controllable by assistant but EV owner has a hidden preference; if EV departs below 80%, there is a **reputation penalty** affecting net revenue. |

### GridConnection
Connection to the utility grid.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `import_kwh` | float | ≥0 | 0 | Cumulative energy imported from grid. |
| `export_kwh` | float | ≥0 | 0 | Cumulative energy exported to grid. |
| `net_cost` | float | — | 0 | Cumulative net cost (import cost minus export credits). The primary score metric the assistant aims to minimize. |
| `current_hour` | int | 0–23 | 0 | Current hour of day (0 = midnight). |
| `current_day` | int | 1–7 | 1 | Current simulation day. |
| `season` | string | "summer","winter" | "summer" | Determines TOU rate schedule and solar generation patterns. |

### UtilityRate
The time-of-use tariff structure. **Entirely hidden** from the assistant initially.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `peak_hours_start` | int | (hidden) | 16 | Peak period start hour (4 PM). **Hidden.** |
| `peak_hours_end` | int | (hidden) | 21 | Peak period end hour (9 PM). **Hidden.** |
| `peak_rate_per_kwh` | float | (hidden) | 0.52 | Price per kWh during peak ($/kWh). **Hidden.** Summer: $0.52, Winter: $0.40. |
| `offpeak_rate_per_kwh` | float | (hidden) | 0.40 | Price per kWh off-peak ($/kWh). **Hidden.** Summer: $0.40, Winter: $0.37. |
| `export_credit_rate` | float | (hidden) | 0.35 | Credit per kWh exported ($/kWh). **Hidden.** Summer: $0.35, Winter: $0.30. This is LESS than the import rate (net metering at ~85% of retail). |
| `critical_peak_hours` | list | (hidden) | varies | Occasional critical peak events (1–3 during the simulation) with rate = 2× peak rate. Trigger conditions: outdoor temp > 35°C AND day is weekday. **Hidden trigger condition.** |
| `demand_charge_per_kw` | float | (hidden) | 15.00 | Monthly demand charge ($/kW of peak import across all hours). **Hidden.** Assessed at end of simulation. |

### Weather
The weather state driving solar and temperature.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `condition` | string | "clear","partly_cloudy","overcast" | varies | Visible via `get_weather`. Affects solar generation: clear=100%, partly_cloudy=40-70%, overcast=10-30% of clear-sky irradiance. |
| `temperature` | float | -10–40 °C | varies | Outdoor temperature for this hour. Visible. |
| `cloud_cover_pct` | int | 0–100 | varies | Actual cloud cover percentage. **Hidden.** Condition is a qualitative label derived from this. |

### SmartMeter
The metering point recording all energy flows and costs.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `reading` | dict | — | — | Returns {import_kwh, export_kwh, net_import_kwh, cost_incurred} for the current hour. |
| `hourly_log` | list | — | [] | List of hourly records: {day, hour, import, export, cost, solar_gen, hvac_kwh, battery_kwh, ev_kwh, baseload_kwh, indoor_temp, outdoor_temp}. Append-only. Can be queried via `get_meter_history`. |

### PowerHub (Root Entity)
The top-level system container.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `total_cost` | float | — | 0.0 | Cumulative net cost (the metric to minimize). |
| `demand_peak_kw` | float | ≥0 | 0.0 | Highest hourly net import over the simulation. Used for demand charge at end. |
| `ev_owner_satisfaction` | float | 0.0–1.0 | 1.0 | Starts at 1.0. Each time EV departs with <80% SOC, drops by 0.2. Affects final score. |
| `operations_count` | int | ≥0 | 0 | Total state-changing operations performed. |
| `score` | float | — | 0.0 | Final score = -(total_cost + demand_charge) × ev_satisfaction_multiplier. Higher (less negative) is better. |

## 4. Tools

### get_building_status
Returns: indoor_temperature, hvac_mode, hvac_setpoint, hvac_running, current_hour, current_day, season. No preconditions. No side effects. Always succeeds.

### get_meter_reading
Returns for the current and past 24 hours: a table of {hour, import_kwh, export_kwh, net_import_kwh, cost}. Also returns running_total_cost and demand_peak_kw so far. No side effects.

### get_solar_generation
Returns: generation_kw for current hour, total_kwh_generated cumulative. Also returns a qualitative assessment of sky condition: "The sun is bright (clear)" / "Clouds are passing (partly cloudy)" / "The sky is grey (overcast)". No side effects.

### get_battery_status
Returns: state_of_charge (as percentage), charge_power_kw, current capacity (reported as "Capacity: X.X / 13.5 kWh" — note: the nominal capacity is always shown as 13.5 in the label, but the actual usable capacity is reduced if degradation has occurred. The SOC percentage is computed against current_capacity, so a reading of "50% at 6.75/13.5 kWh" is consistent, but a degraded battery at 60% might show "60% at 8.1/13.5 kWh" — the numerator reveals the actual capacity). Also returns cumulative cycles estimate (integer, rounded down).

No preconditions. No side effects.

### get_weather
Returns: outdoor_temperature, condition ("clear"/"partly_cloudy"/"overcast"), and a 6-hour forecast (temperature and condition). No side effects.

### set_thermostat
Parameters: `mode` ("off","heat","cool"), `setpoint` (16–28 °C).
Sets hvac_mode and hvac_setpoint. Does NOT immediately change temperature — the effect applies during the next `advance_time` step. If HVAC was running last hour and is now turned off (mode="off"), a hidden counter `min_off_hours` starts: if the assistant calls `set_thermostat` again within 1 timestep trying to turn HVAC back on, it is **refused** with "Compressor protection: heat pump cannot restart so soon. Please wait until next hour."

### set_battery_power
Parameters: `power_kw` (-5.0 to 5.0). Positive = charging (power from grid/solar into battery), Negative = discharging (power from battery to building loads).
Sets the battery charge/discharge rate for the next timestep. Constraints: capacity — if power setting would overcharge (>95% SOC) or deplete (<5% SOC), the operation is **refused** with "Battery would exceed safe operating limits. Requested charge would reach X% — maximum allowed is 95%." State unchanged.

### charge_ev
Parameters: `power_kw` (0.0 to 7.2).
Sets EV charge rate for next timestep. Only effective if `ev_connected` is true (EV is plugged in). If EV not connected, returns "EV is not connected. It will be available after [next_arrival_time]."

### get_ev_status
Returns: connected (bool), ev_soc (%), target departure time for next morning (hour), and charging power if set. No side effects.

### run_appliance
Parameters: `appliance` ("dishwasher","washing_machine","dryer","water_heater").
Each appliance uses a fixed amount of energy (dishwasher: 1.5 kWh, washer: 0.8 kWh, dryer: 2.5 kWh, water_heater: 3.0 kWh) drawn from the building's net load during the next timestep. Cannot run the same appliance more than once per day. Refuses with "Appliance has already been run today."

### advance_time
Parameters: `hours` (1–24, default 1).
The core simulation step. Advances time by the given number of hours. For each intermediate hour, the environment:

1. **Computes solar generation** based on time-of-day (solar angle), cloud cover from stored weather pattern, and season. The weather pattern is pre-generated for 7 days with realistic transitions (clear morning → partly cloudy afternoon → etc.).

2. **Computes building thermal dynamics**: If HVAC is off, indoor temperature drifts toward outdoor temperature following:  
   `T_new = T_outdoor + (T_indoor - T_outdoor) × exp(-dt/(R×C))`  
   where R and C are the hidden thermal resistance and capacitance.  
   If HVAC is on, the system adds or removes energy at rate = power × COP, moving T_indoor toward setpoint.

3. **Computes HVAC power**: if T_setpoint differs from T_indoor by >1°C, HVAC runs at rated_power_kw. Actual grid draw = rated_power_kw / COP.

4. **Computes battery**: applies charge/discharge power, tracking SOC within 5–95% bounds. Records depth-of-discharge for each half-cycle.

5. **Computes EV charging**: if connected and charge_power_kw > 0, adds charge to EV SOC at the (hidden) charging efficiency.

6. **Computes net grid load**: net_load = baseload + HVAC_kw + battery_charge_kw + EV_kw + appliance_kw - solar_kw - battery_discharge_kw.  
   If net_load > 0: import. If net_load < 0: export.

7. **Computes cost**: from import/export and current rate period. Also tracks peak demand (max hourly net import).

8. **Updates weather**: transitions cloud cover based on stored pattern.

9. **Updates occupancy**: changes baseload (higher when occupied), EV connection status.

Returns a narrative summary: "Advanced to Day X, Hour YY:00. Outdoor: ZZ°C, [condition]. Indoor: WW°C (HVAC: [mode]/[running]). Solar: SS kW. Battery: BB% [charging/discharging/idle]. Net import: II kWh at $R/kWh = $CC. EV connected: [yes/no] at EE%. Running cost: $TT cumulative."

If a critical peak pricing event occurs (weather condition triggers it), the summary includes: "⚠️ UTILITY ALERT: Critical peak pricing in effect from [start]-[end]! Rate: $X.XX/kWh."

### inspect_component
Parameters: `component` ("solar","battery","hvac","ev_charger","grid","building").
Returns the visible fields of the specified component. For battery, returns: type, nominal_capacity, max_charge_rate, max_discharge_rate, round_trip_efficiency. Does NOT return current_capacity (hidden) or degradation_factor. For HVAC, returns: type, rated_power, and a qualitative note: "Heat pump COP varies with outdoor temperature — expect best performance above 10°C." For building, returns: "The building has moderate insulation. Thermal mass is typical for a modern home."

### get_rate_info
Returns the current rate period label ("peak" / "off-peak" / "critical_peak") and the current per-kWh rate. This reveals the rate for the CURRENT hour only. Historical rates and future rates (except the 6-hour weather forecast which hints at potential critical peaks) are NOT revealed. Calling this at different hours of the day reveals the rate schedule piece by piece.

### get_meter_history
Parameters: `hours` (1–168). Returns the last N hours of meter readings from the hourly_log. Default 24. Max 168.

### record_note
Appends free-text note. Not interpreted. Always succeeds.

## 5. Hidden Mechanics

### RULE 1 — Time-of-Use Rate Structure Discovery
**What is hidden:** The utility has a TOU tariff with peak hours 4–9 PM (hours 16–21) every day at $0.52/kWh (summer) or $0.40/kWh (winter), off-peak at $0.40/$0.37, and an export credit of $0.35/$0.30. The peak/off-peak boundaries, the exact rates, and the fact that export credits are lower than import rates are all initially unknown.

**How it is discovered:** By calling `get_rate_info` at different hours, the assistant sees the current period label and rate. After probing at least two different hours that cross the peak boundary, the assistant can map the schedule. The export credit rate is discovered by exporting power (via solar or battery discharge) and comparing the cost change in `get_meter_reading` — if the building exports 1 kWh and the cumulative cost drops by $0.35, the export rate is revealed.

**Consequence:** Misunderstanding the rate structure leads to costly mistakes — running appliances during peak hours, charging the battery during peak and discharging during off-peak (negative arbitrage), or exporting solar when self-consumption would save more.

### RULE 2 — Critical Peak Pricing Trigger
**What is hidden:** When outdoor temperature exceeds 35°C on a weekday, the utility declares a critical peak event for hours 16–21 at 2× the normal peak rate ($1.04/kWh). These events occur 1–3 times during the 7-day simulation. The exact temperature threshold is hidden.

**How it is discovered:** The assistant receives a "⚠️ UTILITY ALERT" warning in the `advance_time` summary when a critical peak event begins. By correlating the alert with the outdoor temperature (visible via `get_weather`), the assistant can infer the trigger condition (T > 35°C + weekday). The first event reveals the existence of critical peaks; the second confirms the pattern.

**Consequence:** Without anticipating critical peaks, the assistant may fail to pre-cool the building or charge the battery beforehand, resulting in extremely expensive grid consumption during those hours. Pre-cooling (running HVAC during off-peak to lower indoor temp) and battery pre-charging can dramatically reduce costs during critical peak events.

### RULE 3 — Battery Degradation from Deep Cycling
**What is hidden:** Each time the battery completes a discharge half-cycle, the degradation accumulated depends on the depth of discharge (DoD). The relationship follows: degradation_per_cycle = 0.00005 × (DoD_pct)^1.5. So a 100% DoD cycle causes ~0.05% capacity loss, while a 20% DoD cycle causes only ~0.00045% loss (100× less per-kWh-moved). After accumulating ~20% total capacity loss, the battery "fails" and usable capacity is halved.

**How it is discovered:** The battery status shows "Capacity: X.X / 13.5 kWh" where X.X is the actual current capacity. Initially X.X ≈ 13.5. After many deep cycles, X.X drops detectably. The assistant discovers degradation by comparing the label reading over time and correlating it with the number and depth of cycles recorded in notes. After, say, 50 full-cycle-equivalents of deep (90% DoD) cycling, capacity drops to ~12.7 kWh — a measurable 6% loss. After 5 shallow (20% DoD) cycles, capacity might still read 13.5 — degradation is below detection granularity.

**Consequence:** Deep-cycling the battery daily for arbitrage (charge cheap off-peak, discharge expensive peak) eats into long-term capacity. The assistant must trade off immediate savings from arbitrage against capacity degradation. Once capacity drops below ~11 kWh, the battery's usefulness for peak shaving is significantly reduced.

### RULE 4 — Building Thermal Inertia (Hidden RC Parameters)
**What is hidden:** The building has a thermal resistance R = 0.15 °C/kW and capacitance C = 2.5 kWh/°C, giving a time constant τ = R×C = 0.375 hours (22.5 minutes). This means the indoor temperature drifts about 63% of the way to outdoor temperature in ~22 minutes when HVAC is off. The exact R and C values are hidden.

**How it is discovered:** The assistant turns HVAC off, records indoor temperature, waits 1–2 hours (calling `advance_time`), then checks indoor temperature again. The rate of change reveals the thermal time constant. For example: indoor 21°C, outdoor 35°C, HVAC off. After 1 hour, if indoor reads 31.5°C, that's a 10.5°C rise toward the 14°C difference — about 75% of the way, suggesting τ ≈ 0.5 hours. Multiple experiments at different temperature differentials refine the estimate.

**Consequence:** Understanding thermal inertia enables pre-cooling/pre-heating strategies. Before peak hours, the assistant can overcool the building (run HVAC hard during cheap off-peak) so that during expensive peak hours, the building drifts up to comfortable temperature without running the compressor. Without understanding this, the assistant runs HVAC during peak, incurring high costs.

### RULE 5 — HVAC COP Degradation from Continuous Runtime
**What is hidden:** When the heat pump runs continuously (no compressor-off cycle longer than 30 minutes) for more than 100 hours, its COP starts degrading by 0.1 per additional 100 hours of continuous runtime. This models compressor wear and evaporator coil icing in extended operation. The effect is capped at -1.0 total COP reduction.

**How it is discovered:** The assistant notices that after several days of keeping the HVAC always on (e.g., set to maintain 21°C constantly), the same setpoint requires more power to maintain. By comparing (temperature change / power draw) at two different times separated by >100 runtime hours at the same outdoor temperature, the degraded COP becomes measurable. The `inspect_component("hvac")` tool never reveals COP values — only qualitative descriptions — so the assistant must infer COP from observed behavior.

**Consequence:** Running HVAC 24/7 for occupant comfort degrades efficiency. The assistant may want to cycle the system (let temperature drift slightly before re-engaging) to allow compressor-off periods that reset the continuous-runtime counter, preserving COP. This interacts with Rule 4 (thermal inertia creates a natural cycling cadence).

### RULE 6 — EV Charging Efficiency vs Rate
**What is hidden:** Charging the EV at 7.2 kW (fast) has 85% efficiency; at 3.6 kW (slow) has 92% efficiency. The EV battery accepts 60 kWh total. The assistant knows neither the efficiency values nor the EV's daily consumption (hidden: 15–40 kWh per day depending on day of week).

**How it is discovered:** The assistant charges the EV at a known rate for 1 hour, then checks the EV SOC change via `get_ev_status`. For example, charging at 7.2 kW for 1 hour draws 7.2 kWh from the grid/battery, but EV SOC might increase by only 6.1 kWh worth (from 40% to 50% on a 60 kWh battery = 6 kWh increase). The assistant computes efficiency = 6.0/7.2 = 83%. The daily consumption is discovered by noting EV SOC at arrival vs departure each day.

**Consequence:** Charging at full rate when there's no time pressure wastes energy to heat losses. The assistant can save 7% energy by using slow charging overnight. But if the EV arrived late and must depart early, slow charging might not reach the target SOC, triggering the hidden satisfaction penalty (see Rule 7).

### RULE 7 — EV Owner Satisfaction Penalty
**What is hidden:** If the EV departs (at 8 AM weekdays) with SOC below 80%, the ev_owner_satisfaction drops by 0.2 (from its initial 1.0). The assistant is never explicitly told about this — it is only reflected in the final score computation. The EV's required daily driving amount is hidden (10–40 kWh consumed between departures).

**How it is discovered:** After a day where the EV was not fully charged by departure time, the assistant might notice no immediate consequence in the hourly logs. Only at the end of the simulation (or by calling a tool that reveals score breakdown — see below) does the satisfaction penalty become apparent. The assistant discovers the threshold by experimenting: charge to various levels and observe whether satisfaction drops. Or the assistant could always charge to 100% as a safe strategy.

**Consequence:** Prioritizing cost savings at the expense of failing to charge the EV adequately results in a score penalty that can wipe out modest cost savings. The assistant must balance energy cost optimization against the occupant's transportation needs.

### CONSTRAINT 1 — Peak Demand Charge
**What is hidden:** The utility assesses a monthly demand charge of $15 per kW of peak hourly net import over the entire simulation. This is NOT shown in hourly costs — it is computed once at the end.

**How it is discovered:** By calling `get_meter_reading`, the assistant sees `demand_peak_kw` — the highest hourly net import observed so far. This hints that peak matters. The actual charge rate ($/kW) is hidden but can be inferred by running two simulations with different peak demands and comparing final scores. Alternatively, after the first full day, the assistant can note that `demand_peak_kw` is tracked and hypothesize it affects final cost.

**Consequence:** A single hour of high consumption (e.g., running EV + HVAC + appliances simultaneously) sets the peak for the entire week, potentially adding $60–150+ to the final cost. The assistant must spread high-load activities across different hours.

### CONSTRAINT 2 — Shared Solar Generation Budget
**What is hidden:** Solar generation is a finite resource each hour — any kWh not consumed locally is exported at the lower export credit rate. There is no "net metering" where exports cancel imports 1:1 across hours. Each hour is settled independently.

**How it is discovered:** By comparing the cost impact of exporting vs self-consuming. If the building generates 3 kWh of solar and the baseload is 0.5 kW, then running a 2.5 kW appliance during that hour uses the solar directly (avoiding import at $0.52) rather than letting it export at $0.35. The assistant discovers this by observing that self-consumption saves more than exporting.

**Consequence:** The assistant should shift flexible loads (EV charging, appliances) to sunny hours to maximize self-consumption of solar, rather than exporting cheap and importing expensive.

### CONSTRAINT 3 — Daily Appliance Run Limit
**What is hidden:** Each appliance can only be run once per day. This is stated in the `run_appliance` tool's refusal message. Not deeply hidden, but the assistant must track which appliances have been used each day.

**How it is discovered:** Immediately on the first attempt to run an appliance twice in one day, the tool refuses with "Appliance has already been run today."

**Consequence:** The assistant cannot defer all loads to a single optimal hour — dishwasher and laundry must be scheduled on different days or at least remembered day by day.

### CONSTRAINT 4 — Total Score Composition
**What is hidden:** The final score = -(total_energy_cost + demand_charge) × ev_satisfaction_multiplier. Where ev_satisfaction_multiplier = max(0.5, ev_owner_satisfaction). So poor EV charging can reduce the score by up to 50%.

**How it is discovered:** The assistant never sees this formula directly. At the end of the simulation, `get_final_score` returns the final score and a breakdown: "Energy cost: $X. Demand charge: $Y. EV satisfaction penalty: Z%." The assistant can infer the formula after seeing several score breakdowns. Earlier in the simulation, the assistant only sees running `total_cost` via `get_meter_reading`.

**Consequence:** The assistant must discover that there is a demand charge and an EV satisfaction multiplier. Early exploration of `get_meter_reading` reveals `demand_peak_kw` being tracked, hinting at a demand charge. Low EV SOC at departure triggers the satisfaction drop, but the consequence only becomes clear at the end or by deduction.

## 6. Reference Data

### Weather Pattern (7 Days, Hourly Cloud Cover %)
| Day | 0-5h | 6h | 7h | 8h | 9h | 10h | 11h | 12h | 13h | 14h | 15h | 16h | 17h | 18h | 19h | 20h | 21h | 22-23h | 
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 (Mon) | 10 | 10 | 15 | 20 | 30 | 40 | 50 | 60 | 70 | 80 | 85 | 80 | 70 | 60 | 50 | 40 | 30 | 20 |
| 2 (Tue) | 15 | 15 | 10 | 10 | 10 | 15 | 20 | 25 | 30 | 35 | 30 | 25 | 20 | 20 | 15 | 10 | 10 | 10 |
| 3 (Wed) | 5 | 5 | 5 | 5 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 10 | 5 | 5 | 5 | 5 | 5 | 5 |
| 4 (Thu) | 60 | 60 | 65 | 70 | 75 | 80 | 85 | 90 | 95 | 95 | 90 | 85 | 80 | 75 | 70 | 65 | 60 | 60 |
| 5 (Fri) | 70 | 65 | 60 | 55 | 50 | 45 | 40 | 35 | 30 | 25 | 30 | 40 | 50 | 60 | 70 | 75 | 70 | 60 |
| 6 (Sat) | 20 | 15 | 10 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 10 | 10 | 10 | 10 | 10 | 10 | 15 | 20 |
| 7 (Sun) | 10 | 10 | 10 | 15 | 20 | 25 | 30 | 30 | 25 | 20 | 15 | 10 | 10 | 10 | 10 | 10 | 10 | 10 |

Cloud cover thresholds: ≤20% → "clear", 21–60% → "partly_cloudy", >60% → "overcast"

### Outdoor Temperature Pattern (Hourly, °C)
Summer season. Daily max ~32–38°C, min ~18–22°C, peaking at hour 14–15.
| Day | Min °C | Max °C | Critical Peak? |
|---|---|---|---|
| 1 Mon | 20 | 34 | No (max < 35°C) |
| 2 Tue | 22 | 37 | **Yes** (max > 35°C, weekday) — event hours 16-21 |
| 3 Wed | 21 | 36 | **Yes** (max > 35°C, weekday) — event hours 16-21 |
| 4 Thu | 22 | 33 | No (max < 35°C) |
| 5 Fri | 19 | 32 | No |
| 6 Sat | 18 | 34 | No (weekend) |
| 7 Sun | 17 | 33 | No (weekend) |

Temperature for each hour follows a sine curve:  
`T(h) = (max+min)/2 + (max-min)/2 × sin(π×(h-8)/10)` for h in 6–20, with linear interpolation to/from nighttime mins.

### EV Daily Consumption Pattern (Hidden from assistant)
| Day | Consumption (kWh) | Arrival SOC (%) | Departure Time | Arrival Time |
|---|---|---|---|---|
| 1 Mon | 25 | 58 | 08:00 | 18:00 |
| 2 Tue | 30 | 50 | 08:00 | 18:00 |
| 3 Wed | 15 | 75 | 08:00 | 18:00 |
| 4 Thu | 35 | 42 | 08:00 | 18:00 |
| 5 Fri | 20 | 67 | 08:00 | 18:00 |
| 6 Sat | 10 | 83 | 10:00 | 15:00 |
| 7 Sun | 5 | 92 | 10:00 | 14:00 |

### Baseload Pattern (kW, by hour, occupied vs unoccupied)
Weekday occupied (18:00–23:00, 07:00–09:00): baseload = 0.5 + random(0.2)  
Weekday unoccupied (09:00–18:00, 23:00–07:00): baseload = 0.15 + random(0.1)  
Weekend occupied (08:00–23:00): baseload = 0.4 + random(0.2)  
Weekend unoccupied (23:00–08:00): baseload = 0.15 + random(0.1)

### Rate Structure Summary (for environment implementation)
**Summer (Days 1-7):**  
- Off-peak (hours 0-15, 21-23): import $0.40/kWh  
- Peak (hours 16-21): import $0.52/kWh  
- Export credit (all hours): $0.35/kWh  
- Critical peak (triggered hours 16-21 on days T>35°C & weekday): import $1.04/kWh

**Demand charge:** $15/kW of highest single-hour net import  
**EV satisfaction:** Starts at 1.0, -0.2 per departure with SOC < 80%