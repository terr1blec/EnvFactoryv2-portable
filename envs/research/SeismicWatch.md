1. **Direction**
   **SeismicWatch** — a volcano observatory monitoring simulation that fills the gap in natural-hazard monitoring (no existing environment covers seismic/volcanic monitoring) and introduces a new mechanics kind: *signal-interpretation discovery*, where the agent must infer a hidden underground state by reading noisy, multi-parameter data streams (seismic, deformation, gas) and recognizing precursory patterns that evolve over time.

2. **Overview**
   The agent acts as a volcano observatory scientist at a simulated stratovolcano (modeled loosely on real-world volcanoes like Mount St. Helens, Whakaari, and Axial Seamount). The volcano has a hidden internal state (magma pressure, hydrothermal seal integrity, shallow gas accumulation) that evolves through distinct phases: background quiescence, deep magma intrusion, shallow pressurization, seal formation, and final eruption. The agent manages a network of 6–8 monitoring stations (seismometers, GPS, gas sensors, tiltmeters, webcams) and must interpret the data they produce to issue appropriate alert levels (GREEN → YELLOW → ORANGE → RED) at the right times. The core challenge is that the hidden state is not directly observable — it must be inferred from evolving patterns across multiple data streams, which have noise, calibration drift, and ambiguous signals. The agent must also manage a limited budget for deploying temporary stations, performing maintenance, and running gas sampling flights.

3. **Entities**

   **Volcano**
   - `name`: string, fixed, "Mount Thalassa"
   - `hidden_phase`: string, one of "quiescent", "deep_intrusion", "shallow_pressurization", "seal_formation", "pre_eruptive", "erupting", "post_eruptive". Hidden. Never returned directly. Controls which processes are active.
   - `magma_pressure`: float, 0.0–100.0, hidden. Increases slowly during deep_intrusion, faster during shallow_pressurization. Drives most signals.
   - `seal_integrity`: float, 0.0–1.0, hidden. Decreases during seal_formation and pre_eruptive as cracks form. Starts at 0.0 (no seal), increases during seal_formation, decreases during pre_eruptive. When it drops below 0.3, eruption becomes imminent.
   - `gas_accumulation`: float, 0.0–100.0, hidden. SO2 and CO2 trapped below seal. Increases during seal_formation. Released during eruption.
   - `deformation_rate`: float, hidden. Inflation rate in mm/day. Positive during intrusion and pressurization, changes sign during pre_eruptive.
   - `cumulative_inflation`: float, hidden. Total inflation in cm since start of episode.
   - `alert_level`: string, "GREEN", "YELLOW", "ORANGE", "RED". Set by the agent via `set_alert_level`. The environment tracks whether the agent's level correctly matches the hidden state.
   - `alert_correctness`: float, 0.0–100.0. Starts at 100. Decreases each time step when the agent's alert level does not match the hidden state's recommended level. Below 50, episode ends in loss.
   - `tick`: integer, current simulation hour (0–720)
   - `is_active`: boolean, true until win/loss/call limit
   - `total_calls`: integer, 0–300
   - `call_limit`: integer, 300
   - `operational_budget`: float, starts at 1000.0. Spent on flights, temporary deployments, maintenance. Replenished by 150 every 72 hours.
   - `last_eruption_day`: integer, hidden. Day of last eruption. Used to set a cooldown period.
   - `eruption_forecast_remaining`: integer, hidden. Countdown ticks until eruption when pre_eruptive phase is reached. Starts at 24–48 when entering pre_eruptive.
   - `volcano_type`: string, "stratovolcano", fixed. Determines personality parameters.

   **SeismicStation**
   - `station_id`: string, e.g., "THAL-01"
   - `name`: string, e.g., "North Flank"
   - `type`: string, "broadband" or "short_period"
   - `status`: string, "operational", "degraded", "offline". Degraded by snowfall, wildlife, or battery issues.
   - `earthquake_rate`: float, number of micro-earthquakes per hour in the last tick. Visible.
   - `earthquake_rate_trend`: string, "stable", "increasing", "decreasing", "surge". Computed from last 6 ticks.
   - `earthquake_types`: list of strings, each "vt" (volcano-tectonic), "lp" (long-period), "hybrid", "tremor". Visible. The composition of types shifts as the volcano progresses through phases.
   - `rsam_level`: float, real-time seismic amplitude measurement, normalized 0.0–100.0. Visible.
   - `rsam_trend`: string, "stable", "rising", "falling", "erratic". Visible.
   - `tremor_detected`: boolean. True when continuous tremor signal is present. Visible.
   - `tremor_frequency_hz`: float, hidden. Shifts from 2–5 Hz (deep) to 1–2 Hz (shallow) as magma rises.
   - `clock_drift_ms`: float, hidden. 0–50 ms. Drifts over time without GPS sync. Affects location accuracy of earthquakes.
   - `last_gps_sync_tick`: integer, hidden. 
   - `noise_level`: float, 0.0–1.0. Affected by weather (wind, rain). Visible as qualitative band.
   - `x`: float, grid coordinate
   - `y`: float, grid coordinate

   **GpsStation**
   - `station_id`: string, e.g., "GPS-01"
   - `name`: string, e.g., "Summit GPS"
   - `status`: string, "operational", "degraded", "offline"
   - `displacement_north_mm`: float, cumulative displacement since monitoring start. Visible.
   - `displacement_east_mm`: float
   - `displacement_vertical_mm`: float
   - `inflation_rate_mm_per_day`: float, derived from displacement changes. Visible.
   - `noise_level`: float, 0.0–1.0. High during storms. Visible qualitatively.
   - `is_continuous`: boolean. If true, streams data every tick. If false, requires campaign measurement.

   **GasSensor**
   - `sensor_id`: string, e.g., "GAS-01"
   - `name`: string, e.g., "Plume SO2"
   - `type`: string, "so2" or "co2" or "h2s"
   - `status`: string, "operational", "offline"
   - `reading_ppm`: float, current gas concentration. Visible.
   - `reading_trend`: string, "stable", "rising", "falling", "spike". Visible.
   - `is_ground_based`: boolean. If false, requires a flight mission to collect.

   **Tiltmeter**
   - `tiltmeter_id`: string, e.g., "TILT-01"
   - `name`: string
   - `status`: string, "operational", "offline", "drifted"
   - `tilt_radial_microradians`: float, tilt away from summit. Visible.
   - `tilt_trend`: string, "stable", "inflating", "deflating". Visible.
   - `calibration_drift`: float, hidden. 0.0–0.05. Accumulates over time.

   **Webcam**
   - `webcam_id`: string, "CAM-01"
   - `name`: string
   - `status`: string, "operational", "obscured" (by clouds/fog/darkness), "offline"
   - `visible_activity`: string, null or "steaming", "ash_puffs", "glow", "eruption_column". Visible.
   - `is_daytime`: boolean, derived from tick.

   **Event**
   - `event_id`: string, auto-generated
   - `tick`: integer
   - `type`: string, one of "earthquake_swarm", "tremor_onset", "tremor_change", "gas_spike", "inflation_acceleration", "deflation", "ash_emission", "explosion", "station_outage", "station_restored"
   - `description`: string, human-readable narrative
   - `stations_involved`: list of station IDs

   **FlightMission**
   - `mission_id`: auto-generated
   - `status`: string, "planned", "in_progress", "completed", "aborted"
   - `gas_measurements`: dict, populated on completion
   - `cost`: float, 50 budget units
   - `requires_good_weather`: boolean. If weather is bad, mission aborts.

4. **Tools**

   `get_observatory_status()`
   Returns current tick, alert_level, alert_correctness, operational_budget, a summary of all stations (name, status, key metrics for each type), recent events (last 10), and webcam status. Always succeeds.

   `get_station_detail(station_id)`
   Returns full details for a seismic station: earthquake_rate, earthquake_rate_trend, earthquake_types list, rsam_level, rsam_trend, tremor_detected, noise_level, status. Does NOT return clock_drift_ms, tremor_frequency_hz, or last_gps_sync_tick. Fails with "Unknown station" if station_id invalid.

   `get_gps_detail(gps_id)`
   Returns displacements, inflation_rate_mm_per_day, noise_level, status. Does NOT return anything hidden. Fails with "Unknown GPS station" if invalid.

   `get_gas_detail(sensor_id)`
   Returns reading_ppm, reading_trend, status, and whether ground-based. Fails with "Unknown sensor" if invalid.

   `get_tiltmeter_detail(tiltmeter_id)`
   Returns tilt_radial, tilt_trend, status. Does NOT return calibration_drift. Fails with "Unknown tiltmeter" if invalid.

   `view_webcam(webcam_id)`
   Returns a textual description of what the webcam shows: visible_activity, status, and whether obscured. Fails with "Unknown webcam" or "Webcam is offline" if status is offline.

   `run_mission(mission_type, parameter)`
   Two modes:
   - Gas survey: `mission_type="gas_survey"`, parameter is a sensor_id. Costs 50 budget. If weather is bad (hidden), returns "Mission aborted: weather conditions unsafe for flight." If weather is good, returns updated gas readings for the sensor plus any additional sensors along the flight path. On completion, sets status to "completed". Fails if budget < 50 or if a mission is already in progress.
   - Temporary deployment: `mission_type="deploy_station"`, parameter is a location string like "east_flank". Costs 80 budget. Deploys a temporary short-period seismic station that starts streaming data. Lasts 168 ticks then auto-removes. Fails if budget < 80 or max temporary stations (2) already deployed.

   `set_alert_level(level)`
   Sets the observatory's alert level to one of "GREEN", "YELLOW", "ORANGE", "RED". Each call costs 0 budget. The environment compares the new level against the hidden state's recommended level after the next advance_time. If the agent's level is correct (matches the recommended level for the current hidden_phase), alert_correctness increases by 2 (max 100). If incorrect, alert_correctness decreases by 5 each tick until corrected. Returns a confirmation message. Refused if level is not one of the four valid values.

   `advance_time(hours)`
   Advances simulation by 1–24 hours. Each tick:
   - Updates hidden magma pressure, seal integrity, gas accumulation based on hidden_phase
   - Checks for phase transitions (e.g., deep_intrusion→shallow_pressurization when magma_pressure > 50, or shallow_pressurization→seal_formation when seal_integrity > 0.5)
   - Generates earthquakes according to phase: vt quakes during deep_intrusion, lp events during shallow_pressurization, hybrid during seal_formation, tremor during pre_eruptive
   - Updates GPS displacements (inflation accelerates during shallow_pressurization, may reverse in pre_eruptive)
   - Updates gas readings (SO2 rises during shallow_pressurization, may drop during seal_formation as seal traps gas, then spikes before eruption)
   - Updates tiltmeter readings
   - Applies station degradation (random, small chance per tick)
   - Applies clock drift to seismic stations not synced recently
   - Consumes budget for base operations (5 per tick)
   - Checks alert_correctness: if below 50, ends episode with loss
   - Checks if pre_eruptive countdown reached 0: triggers eruption phase, generates a major event
   - Generates event log entries for significant changes
   Returns a narrative summary of key events: new earthquakes, tremor changes, deformation changes, gas changes, station status changes, and any phase clues (ambient descriptions, never direct phase names). Fails if hours outside 1–24 or if is_active is false.

   `sync_gps(station_id)`
   Resets clock_drift_ms to 0 for the specified seismic station. Costs 0 budget but can only be called once per 24 simulated hours per station. Returns confirmation. Fails if station_id not found, if station already synced within last 24 ticks, or if station is offline.

   `maintain_station(station_id)`
   Restores a degraded or offline seismic station to operational status. Costs 20 budget. Returns confirmation. Fails if station not found, if already operational, or budget < 20.

   `get_event_log(count)`
   Returns the most recent `count` events (1–50). Each event includes tick, type, description, stations_involved. Always succeeds.

   `get_forecast()`
   Returns a weather forecast for the next 48 hours: "clear", "cloudy", "rainy", "stormy". Weather affects webcam visibility, flight mission success, and noise levels. No cost. Always succeeds.

   `record_note(text)`
   Appends a free-text note to the observatory log. Not interpreted by any tool. Always returns "Note recorded."

5. **Hidden Mechanics**

   **Rules — Lifecycle/State-Gated Behavior**

   *Rule 1: The Unrest Escalation Sequence*
   **What is hidden:** The volcano progresses through a fixed sequence of hidden phases: quiescent → deep_intrusion → shallow_pressurization → seal_formation → pre_eruptive → erupting → post_eruptive. The agent cannot read the phase name. Each phase gates which signals appear and which operations are effective.
   **How discovered:** The agent must observe the *combination* of signals across multiple ticks. In quiescent, earthquake_rate is 0–2/hr, all vt type, deformation stable, gas low. When deep_intrusion begins, vt rate rises to 5–15/hr, inflation starts at 0.5 mm/day, RSAM rises gradually, gas stable. When shallow_pressurization begins (magma_pressure > 50), lp events appear (observed as earthquake_types including "lp"), inflation accelerates to 2–5 mm/day, SO2 starts rising, RSAM trend becomes "rising". When seal_formation begins (seal_integrity > 0.5), hybrid events appear, gas readings may paradoxically *drop* or stabilize as the seal traps gas, inflation continues, RSAM becomes "erratic". When pre_eruptive begins (seal_integrity < 0.3), tremor is detected, earthquake_types includes "tremor", gas may spike, deformation may reverse (deflation begins), and a countdown starts.
   **Consequence:** The agent must set the alert level correctly for each phase. The recommended levels are: quiescent→GREEN, deep_intrusion→YELLOW, shallow_pressurization→ORANGE, seal_formation→ORANGE, pre_eruptive→RED, erupting→RED, post_eruptive→YELLOW then GREEN. If the agent sets the wrong level, alert_correctness drops each tick, and if it stays wrong too long (below 50), the episode ends in loss. The agent must infer the correct level from the signal patterns, not from a manual.

   *Rule 2: The Gas Seal Paradox*
   **What is hidden:** During seal_formation phase, the hydrothermal seal is building in the shallow conduit. This causes SO2 gas readings to *stabilize or decrease* even as magma pressure continues to rise. A naive agent might interpret falling gas as de-escalation and lower the alert level — which would be punished.
   **How discovered:** The agent observes gas readings rising during shallow_pressurization, then plateauing or declining while RSAM stays elevated and earthquake_types shift to include "hybrid" events. The webcam may show "steaming" decreasing. The agent must recognize that the combination of stable/falling gas + rising RSAM + hybrid earthquakes + continued inflation means the system is *sealing*, not calming. The clue is in the divergence between gas (flat/falling) and deformation/RSAM (still rising).
   **Consequence:** If the agent lowers the alert level during seal_formation (e.g., from ORANGE to YELLOW), alert_correctness drops sharply. The agent must maintain ORANGE through this phase despite the misleading gas signal.

   *Rule 3: The Pre-Eruptive Reversal*
   **What is hidden:** When the system enters the pre_eruptive phase (seal integrity dropping below 0.3 due to cracking), three signals change in a distinctive way: (1) inflation may reverse to deflation as cracks open and the edifice relaxes, (2) tremor appears on seismic stations, and (3) gas may spike as the seal starts leaking. The agent has a limited window (24–48 ticks) to raise the alert level to RED before the eruption occurs.
   **How discovered:** The agent sees the tilt trend flip from "inflating" to "deflating" or sees GPS displacement rates decrease or reverse. Simultaneously, tremor_detected becomes true on one or more stations. The agent must recognize this *combination* as the final warning. If the agent delays raising to RED, the eruption occurs while still at ORANGE, causing a massive alert_correctness penalty.
   **Consequence:** If the agent fails to set RED before the eruption countdown expires, the eruption happens anyway and alert_correctness drops by 30 points, potentially ending the episode. If the agent correctly sets RED in time, they are rewarded with a large alert_correctness boost.

   **Constraints — Shared Limits and Budgets**

   *Constraint 1: Seismic Station Clock Drift*
   **What is hidden:** Each seismic station has a hidden clock_drift_ms that accumulates at 0.5–2 ms per tick (depending on station quality). When drift exceeds 20 ms, earthquake location accuracy degrades, and the earthquake_rate values become unreliable (the environment introduces ±30% noise). The agent cannot read clock_drift directly.
   **How discovered:** The agent can call `sync_gps(station_id)` on a station. The return message includes a qualitative note like "Clock drift was [small/moderate/large] before reset." By comparing drift magnitudes across stations and over time, the agent can infer the drift rate. Alternatively, if the agent notices that two nearby stations report very different earthquake rates for the same region, drift may be the cause.
   **Consequence:** If the agent lets drift accumulate, earthquake data becomes unreliable, making phase detection harder. The agent must periodically sync stations, but each station can only be synced once per 24 ticks. With 6+ stations, the agent must prioritize which stations to sync and when — a scheduling constraint.

   *Constraint 2: Operational Budget*
   **What is hidden:** The budget starts at 1000 and is consumed by: base operations (5/tick), flight missions (50 each), temporary deployments (80 each), and station maintenance (20 each). It is replenished by 150 every 72 ticks. The agent does not know the replenishment schedule or amount.
   **How discovered:** By spending budget and observing the balance after advance_time calls, the agent can infer that ~150 is added every ~72 hours. The exact timing and amount must be discovered through observation.
   **Consequence:** The agent must choose between deploying temporary stations (improves data coverage), running gas missions (critical for detecting the seal paradox), and maintaining stations (essential for data quality). Poor budget management means missing critical data at key moments.

   *Constraint 3: The Hidden Weather Effect*
   **What is hidden:** Weather (obtained via `get_forecast()`) affects three systems: (1) webcam visibility (obscured during rain/storm), (2) flight mission success (aborted during storm), (3) seismic noise levels (elevated during high wind). The agent cannot fly gas missions in bad weather but may not know this until attempting.
   **How discovered:** The agent calls `get_forecast()` to see the weather. If they attempt a flight mission during stormy weather, it aborts with a message about unsafe conditions. If they try to view the webcam during clouds, it returns "obscured". If they check seismic noise levels during windy conditions, they see elevated noise_level.
   **Consequence:** The agent must plan gas missions around weather windows. Missing a gas reading during a critical phase (e.g., seal_formation) due to bad weather means losing a key data point. The agent may need to wait or use alternative signals.

6. **Reference Data**

   **Station Reference Table**
   | station_id | name | type | x | y | notes |
   |---|---|---|---|---|---|
   | THAL-01 | North Flank | broadband | 5 | 8 | |
   | THAL-02 | South Flank | broadband | 5 | 2 | |
   | THAL-03 | East Ridge | short_period | 8 | 5 | |
   | THAL-04 | West Valley | short_period | 2 | 5 | |
   | THAL-05 | Summit Dome | broadband | 5 | 5 | closest to vent |
   | THAL-06 | Distal North | short_period | 5 | 10 | |
   | GPS-01 | Summit GPS | — | 5 | 5 | |
   | GPS-02 | Flank GPS | — | 7 | 3 | |
   | GPS-03 | Base GPS | — | 3 | 7 | |
   | GAS-01 | Plume SO2 | so2 | 5 | 5 | ground-based |
   | GAS-02 | Distal CO2 | co2 | 5 | 8 | ground-based |
   | GAS-03 | Airborne SO2 | so2 | — | — | requires flight mission |
   | TILT-01 | Summit Tilt | — | 5 | 5 | |
   | TILT-02 | Radial Tilt | — | 6 | 5 | |
   | CAM-01 | Summit View | — | 5 | 5 | |

   **Phase Reference Table (Internal)**
   | hidden_phase | recommended_alert | key_signals | duration_range |
   |---|---|---|---|
   | quiescent | GREEN | vt_rate 0–2/hr, deformation <0.5mm/day, gas stable, no tremor | indefinite |
   | deep_intrusion | YELLOW | vt_rate 5–15/hr, inflation 0.5–2mm/day, RSAM gradually rising, gas stable-low | 72–168 ticks |
   | shallow_pressurization | ORANGE | lp events appear, inflation 2–5mm/day, SO2 rising, RSAM "rising" | 48–96 ticks |
   | seal_formation | ORANGE | hybrid events appear, gas plateau/falling, RSAM "erratic", inflation continues | 48–72 ticks |
   | pre_eruptive | RED | tremor detected, gas spike, inflation reversal/deflation, countdown 24–48 ticks | 24–48 ticks |
   | erupting | RED | eruption column, ash, deflation, high tremor | 24–72 ticks |
   | post_eruptive | YELLOW→GREEN | declining signals, cooling, gradual return to baseline | 72–168 ticks |

   **Phase Transition Triggers (Internal)**
   | From | To | Condition |
   |---|---|---|
   | quiescent | deep_intrusion | magma_pressure > 5 (random trigger, ~tick 48–120) |
   | deep_intrusion | shallow_pressurization | magma_pressure > 50 |
   | shallow_pressurization | seal_formation | seal_integrity > 0.5 (seal grows when magma_pressure > 60 and shallow_pressurization active) |
   | seal_formation | pre_eruptive | seal_integrity < 0.3 (cracks form when magma_pressure > 85) |
   | pre_eruptive | erupting | countdown reaches 0 OR magma_pressure > 98 |
   | erupting | post_eruptive | magma_pressure < 30 (after eruption releases pressure) |
   | post_eruptive | quiescent | magma_pressure < 5 AND tick > 72 in post_eruptive |

   **Seismic Station Degradation Rates (Internal)**
   | Station | drift_rate_ms_per_tick | degradation_chance_per_tick |
   |---|---|---|
   | THAL-01 | 0.8 | 0.5% |
   | THAL-02 | 0.6 | 0.3% |
   | THAL-03 | 1.5 | 0.8% |
   | THAL-04 | 1.2 | 0.7% |
   | THAL-05 | 0.4 | 0.4% |
   | THAL-06 | 1.8 | 1.0% |