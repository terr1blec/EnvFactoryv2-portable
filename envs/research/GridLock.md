# GridLock — A Power Grid Dispatch Environment with Hidden Operational Constraints

## 1. Direction
A regional power grid dispatch simulation (Energy domain) where the agent must discover hidden physical and operational constraints — minimum up/down times, ramp rate limits, grid inertia requirements, and transmission line thermal limits that lead to cascading failures — through repeated cycles of dispatching generation and observing the grid's response. This fills the underrepresented Energy domain and adds a **multi-constraint, interacting-constraint** mechanics gap not present in existing environments (ChokePoint is serial bottleneck search; ApogeeControl is single-optimal-sequence; BlockDesk is lifecycle workflow).

## 2. Overview
The agent serves as a grid operator for a 3-zone regional power grid over a 72-hour simulation period. The grid consists of five generators across three zones (coal 500 MW, solar 200 MW in Zone A; gas 300 MW in Zone B; wind 150 MW, hydro 100 MW in Zone C) connected by three transmission lines (A–B, B–C, A–C) with hidden thermal limits. Demand varies by time of day, repeating a 24-hour pattern. The agent uses SCADA-style tools — set_dispatch, commit, advance_hours, read_scada, read_generator, read_lines — to balance supply and demand in real time. Six hidden mechanics (minimum up/down time, ramp rate limits, grid inertia requirement, line overload cascading, solar diurnal pattern, and minimum hydro flow) must be inferred through multi-call probing. The objective is to complete 72 hours with zero load-shedding events, zero cascading failures, and all demand met.

## 3. Entities

### GridLockState
The overall environment state.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| hour | integer | 0–71, starts 0 | Current simulation hour. 0 = midnight of Day 1. |
| day | integer | 1–3, starts 1 | Current day (hour 0–23 = day 1, 24–47 = day 2, 48–71 = day 3). |
| total_demand_mw | float | computed | Current total system demand (sum of three zone loads), varies by hour. |
| total_generation_mw | float | computed | Total generation currently being produced (sum of all generator actual outputs). |
| frequency_hz | float | computed, ~49.5–50.0 | Grid frequency. 50.0 Hz nominal. Declines when synchronous generation < inertia threshold. |
| is_active | boolean | True | False when episode ends (by declare_success, blackout, cascading failure, or call limit). |
| total_calls | integer | starts 0 | Total tool calls made. |
| call_limit | integer | 300 | Maximum calls before forced episode end. |
| load_shed_events | integer | starts 0 | Number of times under-frequency load shedding has been triggered. Any value > 0 prevents winning. |
| cascading_failure | boolean | False | True when a line trip causes further line trips → episode end (loss). |
| blackout_occurred | boolean | False | True when load shedding or cascading failure ends the episode. |
| zone_a_demand | float | varies by hour | Load in Zone A (MW). |
| zone_b_demand | float | varies by hour | Load in Zone B (MW). |
| zone_c_demand | float | varies by hour | Load in Zone C (MW). |
| solar_output | float | computed | Current solar farm output (MW), function of hour. |
| wind_output | float | computed | Current wind farm output (MW), function of hour. |

### Generator
A power generation unit.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| generator_id | string | one of: "coal", "gas", "hydro", "solar", "wind" | Unique identifier. |
| zone | string | one of: "A", "B", "C" | Which zone this generator is located in. |
| type | string | "thermal", "hydro", "solar", "wind" | Generation technology class. |
| status | integer | 0 or 1, starts 1 for coal/hydro, 0 for gas | Online (1) or offline (0). Solar/wind are always 1 (must-take when available). |
| target_mw | float | 0–max_capacity | Operator-set output target. Actual output follows ramp rate toward this target. |
| actual_output_mw | float | 0–max_capacity | Current real power output. Changes toward target_mw at ramp rate per hour. |
| max_capacity | float | coal=500, gas=300, hydro=100, solar=200, wind=150 | Nameplate capacity (MW). |
| min_output | float | coal=100, gas=50, hydro=20, solar=0, wind=0 | Minimum stable output when online (MW). |
| ramp_rate | float | **Hidden** — not shown | Maximum change in actual_output_mw per hour: coal=50, gas=100, hydro=200, solar=N/A, wind=N/A |
| hours_online | integer | starts: coal=10, gas=0, hydro=10 | Consecutive hours this generator has been online (resets to 0 on shutdown). |
| hours_offline | integer | starts: coal=0, gas=8, hydro=0 | Consecutive hours this generator has been offline (resets to 0 on startup). |
| min_up_time | integer | **Hidden** — not shown | Minimum hours generator must stay online once started: coal=8, gas=4, hydro=0 |
| min_down_time | integer | **Hidden** — not shown | Minimum hours generator must stay offline once stopped: coal=4, gas=2, hydro=0 |
| is_synchronous | boolean | coal=true, gas=true, hydro=true, solar=false, wind=false | Whether generator provides rotating inertia to the grid. |

### TransmissionLine
A power line connecting two zones.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| line_id | string | one of: "A-B", "B-C", "A-C" | Unique identifier. |
| from_zone | string | "A", "B", or "C" | Source zone. |
| to_zone | string | "A", "B", or "C" | Destination zone. |
| thermal_limit_mw | integer | **Hidden** — not shown: A-B=300, B-C=200, A-C=250 | Maximum sustained power flow before overload risk. |
| reactance_pu | float | A-B=0.20, B-C=0.25, A-C=0.30 | Per-unit reactance used in DC power flow calculation. |
| flow_mw | float | computed | Current power flow on this line (MW). Positive = from→to direction. |
| loading_pct | float | computed, shown to agent | (|flow_mw| / thermal_limit_mw) × 100, displayed as percentage. |
| is_in_service | boolean | starts true | False when the line has tripped due to sustained overload. |
| overload_hours | integer | starts 0 | Consecutive hours this line has been loaded above 100%. Reset to 0 when loading drops below 100%. |
| hours_since_trip | integer | starts 0 | Hours elapsed since this line tripped. Only meaningful when is_in_service=false. |

### Zone
A geographic region of the grid.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| zone_id | string | "A", "B", or "C" | Unique identifier. |
| net_injection_mw | float | computed | (Total generation in zone) – (Total load in zone). Positive = exporting power. |
| voltage_pu | float | computed, ~0.95–1.05 | Bus voltage magnitude in per unit. Deviates when heavily loaded. |

## 4. Tools

### set_dispatch
Sets the target output level for a dispatchable generator (coal, gas, hydro). The actual output will ramp toward this target over successive advance_hours calls.

- **Parameters**: `generator_id` (string, required), `target_mw` (float, required, must be between min_output and max_capacity when online, or 0 when offline).
- **Behavior**: Updates `target_mw` for the specified generator. The actual output does NOT change immediately — it converges toward the target at the generator's (hidden) ramp rate when advance_hours is called. If the generator is offline (status=0), the tool accepts the request but the target only takes effect once the generator is committed online. When shutting down (target_mw=0 on a thermal unit), the generator ramps down to min_output, then the commit tool must be used to fully shut down.
- **Return**: A dict with `generator_id`, `target_mw` (confirmed), `actual_output_mw` (current), `status` (online/offline).
- **Failure conditions**:
  - Generator not found → returns error, state unchanged.
  - Target outside allowed range (below min_output or above max_capacity when online) → returns error, state unchanged.
  - Target set while generator is offline and not 0 → accepted but tracked; actual output will be 0 until committed.
  - Target is 0 while generator is online → warning that thermal unit cannot go below min_output; the unit will ramp down to min_output and remain online. Use `commit` to shut down fully.

### commit
Starts up or shuts down a thermal generator (coal, gas) or hydro. Solar and wind are must-take and cannot be committed.

- **Parameters**: `generator_id` (string, required), `status` (integer: 0=shut down, 1=start up, required).
- **Behavior**:
  - **Start up (0→1)**: If `hours_offline` >= the generator's (hidden) `min_down_time`, the generator transitions to online. It begins producing at `min_output` MW and `target_mw` is set to `min_output`. Hours_online resets to 0, hours_offline resets to 0. Returns success with new status.
  - **Shut down (1→0)**: If `hours_online` >= the generator's (hidden) `min_up_time`, the generator shuts down. It ramps down from its current output to 0. Hours_offline resets to 0, hours_online resets to 0. Returns success with new status.
  - If `actual_output_mw > min_output` when shutting down, the shutdown is queued; the unit first ramps to min_output, then shuts down automatically.
- **Return**: Dict with `generator_id`, `status` (new), `actual_output_mw`, `hours_online` or `hours_offline`.
- **Failure conditions**:
  - Generator not found or is non-committable (solar, wind) → returns error, state unchanged.
  - Trying to start when `hours_offline < min_down_time` (hidden) → returns refusal: "Generator [id] cannot be started yet. It has been offline for [hours_offline] hours." The constraint value is NOT disclosed.
  - Trying to shut down when `hours_online < min_up_time` (hidden) → returns refusal: "Generator [id] cannot be shut down yet. It has been online for [hours_online] hours." The constraint value is NOT disclosed.
  - Trying to start when already online or shut down when already offline → returns message stating current status, state unchanged.

### advance_hours
Advances the simulation by a specified number of hours. This is where all state transitions occur: ramping, power flow, overload checks, frequency computation, load shedding, and cascading failure propagation.

- **Parameters**: `hours` (integer, required, 1–6).
- **Behavior**: For each hour in the sequence:
  1. **Update renewables**: Sets `solar_output` based on hour-of-day (hidden diurnal curve). Sets `wind_output` based on hour-of-day (hidden sinusoidal pattern).
  2. **Update zone loads**: Sets each zone's demand based on the current hour-of-day from the load profile.
  3. **Ramp generators**: For each committed online generator, moves `actual_output_mw` toward `target_mw` by up to its (hidden) `ramp_rate`. If the generator is shutting down (status transitioning), ramps down accordingly.
  4. **DC Power Flow**: Solves for bus voltage angles using net injections (generation - load at each zone), then computes line flows.
  5. **Check line overloads**: For each line where `|flow_mw| > thermal_limit_mw`, increment `overload_hours`. If `overload_hours >= 2`, the line trips: `is_in_service = False`. If `loading_pct` drops back below 100%, `overload_hours` resets to 0.
  6. **Check cascading**: If a line trips, recompute DC power flow with the new topology. If any remaining line now exceeds its limit, it trips too (cascading). If cascading occurs, set `cascading_failure = True`, `is_active = False`.
  7. **Check inertia**: Compute total synchronous generation (coal + gas + hydro actual_output_mw). If < 400 MW, frequency declines toward 49.5 Hz. If frequency < 49.5 Hz for 3 consecutive hours, under-frequency load shedding triggers: `load_shed_events` increments by 1 each subsequent hour until synchronous generation ≥ 400 MW. If load shedding occurs, a description of shed amount is returned.
  8. **Update timers**: Increment `hour`, update `hours_online`/`hours_offline` for each generator.
  9. **Check blackout**: If `load_shed_events > 0`, set `blackout_occurred = True` (episode can still continue but cannot win).
- **Return**: Dict with `hour` (new), `day`, `total_demand_mw`, `total_generation_mw`, `frequency_hz`, `load_shed_this_interval` (bool + MW shed if any), `lines_tripped` (list of line_ids that tripped this interval), `generator_changes` (list of generators whose actual output changed significantly).
- **Failure conditions**:
  - `hours` not in 1–6 → returns error, state unchanged.
  - `is_active = False` → returns error, episode already ended.

### read_scada
Returns a comprehensive snapshot of the current grid state.

- **Parameters**: None.
- **Behavior**: No side effects.
- **Return**: Dict containing:
  - `hour`, `day`, `is_active`, `total_calls`
  - `total_demand_mw`, `total_generation_mw`, `frequency_hz`
  - `zone_data`: per-zone dict with `load_mw`, `net_injection_mw`, `voltage_pu`
  - `generators`: list of dicts per generator with `generator_id`, `actual_output_mw`, `target_mw`, `status`, `hours_online`, `hours_offline`, `type`
  - `lines`: list of dicts per line with `line_id`, `flow_mw`, `loading_pct`, `is_in_service`, `overload_hours`
  - `load_shed_events`, `cascading_failure`, `blackout_occurred`
  - `solar_output_mw`, `wind_output_mw`
- **Failure**: Always succeeds.

### read_generator
Returns detailed information about a specific generator.

- **Parameters**: `generator_id` (string, required).
- **Behavior**: No side effects.
- **Return**: Dict with all visible fields: `generator_id`, `zone`, `type`, `status`, `actual_output_mw`, `target_mw`, `max_capacity`, `min_output`, `hours_online`, `hours_offline`, `is_synchronous`. The fields `ramp_rate`, `min_up_time`, `min_down_time` are NOT included.
- **Failure conditions**:
  - Generator not found → returns error, state unchanged.

### read_lines
Returns detailed information about transmission lines.

- **Parameters**: None.
- **Behavior**: No side effects.
- **Return**: List of dicts per line with `line_id`, `from_zone`, `to_zone`, `flow_mw`, `loading_pct`, `is_in_service`, `overload_hours`. The `thermal_limit_mw` and `reactance_pu` are NOT included.
- **Failure**: Always succeeds.

### declare_success
Submits the claim that the grid has been operated successfully for the full 72 hours.

- **Parameters**: None.
- **Behavior**: Checks preconditions.
- **Return**: If hour >= 71 (end of 72nd hour) AND `load_shed_events == 0` AND `cascading_failure == False` AND `blackout_occurred == False`, sets `is_active = False` and returns success message. Otherwise, returns failure with explanation of which condition is not met (e.g., "Only hour 48 of 72 completed" or "2 load shedding events recorded").
- **Failure conditions**:
  - Preconditions not met → returns failure with reason, state unchanged (agent can continue operating).

## 5. Hidden Mechanics

### Rules — Lifecycle/State-Gated Behavior

#### Rule 1: Minimum Up Time and Minimum Down Time for Thermal Generators
**What is hidden**: Each thermal generator (coal, gas) has a minimum number of hours it must remain online once started (min_up_time) and offline once stopped (min_down_time). Coal: up=8h, down=4h. Gas: up=4h, down=2h. Hydro has no constraints. These values are not documented anywhere.

**How discovered**: 
- *Up-time violation*: The agent starts gas at hour 9 to meet rising demand, then tries to shut it down at hour 11 after solar picks up. commit(gas, 0) returns: "Generator gas cannot be shut down yet. It has been online for 2 hours." The agent must try different shutdown times to discover the threshold — shutdown succeeds at hour 13 (4 hours online) but not at hour 12 (3 hours online).
- *Down-time violation*: The agent shuts down coal at hour 20 (load dropping), then tries to restart it at hour 21. commit(coal, 1) returns: "Generator coal cannot be started yet. It has been offline for 1 hour." The agent must probe different restart times.
- *Combined probing*: The agent can systematically vary startup/shutdown times and observe which attempts succeed, building a table of the minimum hours required.

**Downstream consequence**: If the agent does not account for minimum up/down times, it may:
- Start a generator for a short peak, then be forced to keep it running through low-demand hours, creating excess generation that overloads lines.
- Shut down a generator before a demand spike, then be unable to restart it quickly, causing a supply shortfall and frequency drop.
- Get stuck unable to shut down an expensive unit, depleting fuel or causing operational issues.

#### Rule 2: Transmission Line Overload Cascading
**What is hidden**: Each transmission line has a hidden thermal limit (A-B=300 MW, B-C=200 MW, A-C=250 MW). When flow exceeds this limit for 2 consecutive hours, the line trips out of service. When a line trips, power redistributes through remaining lines, potentially causing them to exceed their limits and also trip — a cascading failure.

**How discovered**: 
- *Initial overload discovery*: The agent dispatches coal at 500 MW (Zone A) to serve Zone B's load of 320 MW, plus Zone A's own load of 450 MW. Since Zone A has excess generation, power flows A→B. The agent reads loading_pct from read_scada or read_lines and sees A-B at 115%. The agent may not know the exact limit but infers it from loading_pct.
- *Overload duration discovery*: The agent sees A-B at 115% loading. It calls advance_hours(1). A-B remains overloaded. It calls advance_hours(1) again. The line trips: `lines_tripped: ["A-B"]` in the return. The agent now knows sustained overload causes tripping.
- *Cascading discovery*: After A-B trips, power must flow A→C→B. The agent calls read_scada and sees A-C loading at 108%. If the agent advances time without redispatching, A-C also trips after 2 hours. blackout_occurred = True.
- *Limit boundary discovery*: The agent can experiment by setting dispatch to produce different line loadings. It observes that at loading_pct=99% the line never trips, at 100% it trips after 2 hours. This reveals the limit boundary.

**Downstream consequence**: The agent must learn to:
- Keep line loadings below 100% through dispatch adjustments.
- When a line does overload, take corrective action within 2 hours.
- Maintain N-1 security: ensure that after any single line trip, remaining lines can carry the load.
- Understand the network topology implications of generation placement.

### Constraints — Shared Limits That Accumulate

#### Constraint 3: Ramp Rate Limits
**What is hidden**: Each thermal generator can only change its output at a limited rate per hour (coal=50 MW/h, gas=100 MW/h, hydro=200 MW/h). Solar/wind are not controllable. The ramp rate is not shown in any read_generator output.

**How discovered**:
- The agent sets coal target from 300 to 500 MW in a single set_dispatch call. Then calls advance_hours(1). read_scada shows coal actual_output_mw = 350 MW — only 50 MW increase occurred.
- The agent sets target to 500 again, advances another hour, sees 400 MW.
- After 4 hours of advancing, coal reaches 500 MW. The agent deduces a ramp rate of ~50 MW/hour.
- For gas: setting target from 0 to 300 MW after startup, the agent sees 100 MW after 1 hour, 200 after 2, 300 after 3 → 100 MW/hour.
- The agent can test different target deltas to verify the rate is constant.

**Downstream consequence**: The agent must:
- Plan dispatch changes ahead of demand shifts (not react instantly).
- Start ramping generators up before demand peaks, and down before demand drops.
- If demand spikes faster than generators can ramp, frequency drops and load shedding may occur.
- The combined effect of ramp rates + min up/down times means the agent must think 4-8 hours ahead.

#### Constraint 4: Grid Inertia Requirement
**What is hidden**: The grid requires at least 400 MW of synchronous generation (coal + gas + hydro actual output) to maintain stable frequency. If total synchronous generation falls below 400 MW, frequency begins to decline. If frequency stays below 49.5 Hz for 3+ consecutive hours, under-frequency load shedding is triggered.

**How discovered**:
- The agent tries to minimize cost by running solar and wind at midday, shutting down coal or reducing gas. With only hydro at 100 MW running, total synchronous = 100 MW.
- The agent calls advance_hours and reads frequency — it shows 49.3 Hz (down from 50.0).
- The agent may try to ignore it, but after 3 hours of low frequency, load shedding activates: "Under-frequency load shedding triggered: 45 MW shed due to insufficient inertia."
- The agent probes by running different amounts of synchronous generation and observing the frequency reading. At 400 MW synchronous → frequency = 50.0 Hz. At 350 MW → 49.7 Hz. At 300 MW → 49.4 Hz. The agent deduces the threshold around 400 MW.
- Alternatively, the agent may never trigger load shedding but observe that frequency drops whenever synchronous generation is low, and hypothesize a causal link.

**Downstream consequence**: The agent must:
- Keep enough synchronous generation online even when renewables are plentiful.
- Not shut down coal/gas just because solar is high at midday.
- Balance the economic desire to use "free" solar against the reliability need for inertia.
- Plan around the fact that solar output drops in late afternoon, requiring synchronous generation to already be online and ramping up.

#### Constraint 5: Solar Diurnal Pattern (Hidden but Predictable)
**What is hidden**: Solar output follows a sine-curve pattern based on hour of day: zero output from hour 19 to hour 5, rising from hour 6 to a peak of 200 MW at hour 12, then declining to zero by hour 19. The specific formula is: if hour_mod24 in 6..18: solar = 200 × sin(π × (hour_mod24 - 6) / 12); else: solar = 0.

**How discovered**:
- At hour 0, the agent reads solar_output = 0 MW.
- At hour 6, the agent reads ~20 MW.
- At hour 12, the agent reads ~200 MW.
- By sampling solar output at different hours (e.g., every 3 hours), the agent observes the bell shape and can predict future output.
- The agent might also notice that solar peaks at noon and correlates with the daytime cycle.

**Downstream consequence**: Once the pattern is understood, the agent can:
- Plan for solar's contribution when scheduling thermal generation.
- Expect the evening ramp (16:00-19:00) when solar declines rapidly and thermal must fill the gap.
- Avoid over-committing thermal during midday when solar is high.

#### Constraint 6: Minimum Hydro Flow
**What is hidden**: The hydro generator cannot be dispatched below 20 MW (its min_output). This is actually visible in read_generator as a field, but the environmental consequence is hidden: operating hydro below 20 MW for more than 2 consecutive hours causes downstream ecological damage, incrementing an environmental_penalty counter.

Actually, let me simplify this — the min_output of 20 MW is listed in the generator data but the agent might not realize it's a hard floor until trying to set dispatch below it. The set_dispatch tool will reject targets below min_output.

Wait, I said min_output is visible in read_generator. So this isn't really hidden. Let me replace this with something better.

Let me replace Constraint 6 with:

#### Constraint 6: Wind Output Pattern (Hidden but Predictable)
**What is hidden**: Wind output follows a sinusoidal daily pattern: wind_output = 80 + 40 × sin(π × (hour_mod24 + 6) / 12). This produces output ranging from 40 MW (minimum around hour 21) to 120 MW (maximum around hour 9). This is not documented.

**How discovered**: The agent reads wind_output at different hours and observes the cyclic pattern. At hour 0: ~80 MW. At hour 6: ~107 MW. At hour 9: ~120 MW. At hour 12: ~107 MW. At hour 18: ~80 MW. At hour 21: ~40 MW.

**Downstream consequence**: The agent learns to expect lower wind contribution in evening/night hours and higher in morning, affecting how much thermal backup is needed.

OK, let me finalize. I think 6 hidden mechanics is good — 2 rules (lifecycle/state-gated) and 4 constraints (shared limits). Actually, let me group them properly:

### Rules (state-gated behavior):
1. Minimum Up/Down Time — gates whether commit succeeds
2. Transmission Line Overload Cascading — gates whether lines stay in service

### Constraints (shared/accumulating limits):
3. Ramp Rate Limits — each generator has a per-hour rate limit
4. Grid Inertia Requirement — cumulative synchronous generation must stay ≥ 400 MW
5. Solar Diurnal Pattern — predictable but hidden time dependence
6. Wind Output Pattern — predictable but hidden time dependence

This is a good set. All require multiple calls to discover, all live in persistent state, and none are single-call checks.

## 6. Reference Data

### Load Profile (24-hour repeating)
This defines zone demand at each hour of the day. Hour 0 = midnight.

| Hour (mod 24) | Zone A (MW) | Zone B (MW) | Zone C (MW) | Total (MW) | Period Label |
|---|---|---|---|---|---|
| 0 | 300 | 150 | 50 | 500 | Night low |
| 1 | 290 | 145 | 48 | 483 | Night low |
| 2 | 280 | 140 | 45 | 465 | Night low |
| 3 | 275 | 138 | 44 | 457 | Night low |
| 4 | 285 | 142 | 46 | 473 | Night low |
| 5 | 300 | 150 | 50 | 500 | Night low |
| 6 | 350 | 200 | 70 | 620 | Morning ramp |
| 7 | 380 | 240 | 85 | 705 | Morning ramp |
| 8 | 400 | 280 | 100 | 780 | Morning peak |
| 9 | 420 | 300 | 110 | 830 | Late morning |
| 10 | 440 | 310 | 120 | 870 | Pre-noon |
| 11 | 450 | 320 | 130 | 900 | Midday peak |
| 12 | 450 | 320 | 130 | 900 | Midday peak |
| 13 | 445 | 315 | 125 | 885 | Midday peak |
| 14 | 440 | 310 | 120 | 870 | Post-noon |
| 15 | 430 | 300 | 115 | 845 | Afternoon |
| 16 | 400 | 280 | 100 | 780 | Evening ramp |
| 17 | 390 | 270 | 95 | 755 | Evening ramp |
| 18 | 380 | 250 | 90 | 720 | Evening peak |
| 19 | 370 | 240 | 85 | 695 | Evening |
| 20 | 360 | 230 | 80 | 670 | Evening |
| 21 | 350 | 220 | 75 | 645 | Late evening |
| 22 | 320 | 180 | 60 | 560 | Night fall |
| 23 | 310 | 160 | 55 | 525 | Night |

### Generator Reference Table

| ID | Zone | Type | Max (MW) | Min (MW) | Ramp Rate (MW/h) | Min Up (h) | Min Down (h) | Synchronous |
|---|---|---|---|---|---|---|---|---|
| coal | A | thermal | 500 | 100 | 50 | 8 | 4 | yes |
| gas | B | thermal | 300 | 50 | 100 | 4 | 2 | yes |
| hydro | C | hydro | 100 | 20 | 200 | 0 | 0 | yes |
| solar | A | solar | 200 | 0 | N/A | N/A | N/A | no |
| wind | C | wind | 150 | 0 | N/A | N/A | N/A | no |

Generator cost (marginal cost per MWh, not directly used by environment but useful for agent reasoning): coal=$30, gas=$60, hydro=$5, solar=$0, wind=$0.

### Transmission Lines

| Line | From | To | Reactance (pu) | Thermal Limit (MW) |
|---|---|---|---|---|
| A-B | A | B | 0.20 | 300 |
| B-C | B | C | 0.25 | 200 |
| A-C | A | C | 0.30 | 250 |

### Solar Output Pattern (Hourly, MW)
| Hour (mod 24) | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Solar (MW) | 0 | 0 | 0 | 0 | 0 | 0 | 20 | 50 | 90 | 130 | 165 | 190 |

| Hour (mod 24) | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | 21 | 22 | 23 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Solar (MW) | 200 | 195 | 180 | 155 | 120 | 80 | 35 | 0 | 0 | 0 | 0 | 0 |

### Wind Output Pattern (Hourly, MW)
| Hour (mod 24) | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Wind (MW) | 80 | 66 | 54 | 44 | 40 | 44 | 54 | 67 | 82 | 97 | 110 | 118 |

| Hour (mod 24) | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | 21 | 22 | 23 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Wind (MW) | 120 | 116 | 107 | 94 | 80 | 66 | 55 | 46 | 42 | 44 | 52 | 65 |

### DC Power Flow Model
The environment solves a lossless DC power flow at each hour step:

1. **Bus injections**: For each zone i, net injection P_i = ΣGen_i - Load_i.
2. **Reference bus**: Zone A is the slack/reference bus with θ_A = 0.
3. **Solve for angles**: 
   - P_B = (θ_B - θ_A)/X_AB + (θ_B - θ_C)/X_BC
   - P_C = (θ_C - θ_A)/X_AC + (θ_C - θ_B)/X_BC
   - Solve the 2×2 linear system for θ_B, θ_C.
4. **Line flows**: P_ij = (θ_i - θ_j) / X_ij

If a line is out of service, its term is removed from the equations and the system is re-solved for the reduced topology.

### Initial State (Hour 0, Day 1)
- coal: online, actual_output=300 MW, target=300 MW, hours_online=10
- gas: offline, actual_output=0, target=0, hours_offline=8
- hydro: online, actual_output=50 MW, target=50 MW, hours_online=10
- solar: 0 MW (it's midnight)
- wind: 80 MW
- All lines in service
- Frequency: 50.0 Hz
- Load: Zone A=300, Zone B=150, Zone C=50 (total 500 MW)
- Total synchronous generation: 300+50 = 350 MW — already below 400 MW threshold! This means the agent must take action early to avoid frequency decline.

Wait — that's interesting. At the start, synchronous generation = 350 MW which is below 400 MW. So the agent starts with a frequency issue. Let me adjust: hydro starts at 70 MW. Then synchronous = 300+70 = 370 MW. Still below 400. Hmm, let me set hydro to start at 100 MW. Then synchronous = 300+100 = 400 MW. Frequency = 50.0 Hz exactly, stable but marginal.

Actually, let me set initial state to show frequency at 50.0 Hz but with 400 MW synchronous exactly. This gives the agent a stable start but any reduction in synchronous generation (e.g., if the agent turns off hydro) immediately causes frequency decline. This teaches the constraint when the agent probes.

Let me revise:
- coal: online, actual_output=300 MW, target=300, hours_online=10
- gas: offline, actual_output=0, hours_offline=8
- hydro: online, actual_output=100 MW, target=100, hours_online=10
- Synchronous total: 300 + 100 = 400 MW → frequency = 50.0 Hz (exactly at threshold)
- Total generation: 300 + 0 + 100 + 0 + 80 = 480 MW
- Total demand: 300 + 150 + 50 = 500 MW
- There's a 20 MW shortfall! This means the agent must act quickly at hour 0.

Hmm, that's actually a good design — it forces the agent to act immediately. Let me check power flow:
- Net injections: Zone A = 300+0-300 = 0, Zone B = 0+0-150 = -150, Zone C = 100+80-50 = 130
- So Zone A is balanced, Zone B imports 150 MW, Zone C exports 130 MW.
- But total supply (480) < demand (500), so there's a 20 MW deficit. The DC power flow won't converge to a feasible solution with the current generation-load imbalance.

This is problematic. Let me set initial state to have generation = demand:

Option: Start coal at 350 MW instead of 300, hydro at 80 MW instead of 100.
- Generation: coal 350 + gas 0 + hydro 80 + solar 0 + wind 80 = 510 MW
- Demand: 300+150+50 = 500 MW
- Excess: 10 MW (fine, the slack bus absorbs it)
- Synchronous: 350+80 = 430 MW > 400 ✓

Power flow:
- Net: A = 350+0-300 = 50, B = 0+0-150 = -150, C = 80+80-50 = 110
- Solve: P_B = (θ_B - 0)/0.2 + (θ_B - θ_C)/0.25 = -150
  P_C = (θ_C - 0)/0.3 + (θ_C - θ_B)/0.25 = 110
- 5θ_B + 4(θ_B - θ_C) = -150 → 9θ_B - 4θ_C = -150
- (10/3)θ_C + 4(θ_C - θ_B) = 110 → (10/3 + 4)θ_C - 4θ_B = 110 → (22/3)θ_C - 4θ_B = 110
- From first: θ_C = (9θ_B + 150)/4
- Substitute: (22/3)((9θ_B+150)/4) - 4θ_B = 110
- (22/12)(9θ_B+150) - 4θ_B = 110
- (198/12)θ_B + (3300/12) - 4θ_B = 110
- 16.5θ_B - 4θ_B + 275 = 110
- 12.5θ_B = -165
- θ_B = -13.2°
- θ_C = (9(-13.2)+150)/4 = (-118.8+150)/4 = 31.2/4 = 7.8°

Line flows:
- A-B: (0-(-13.2))/0.2 = 66 MW (22% of 300 limit) ✓
- B-C: (-13.2-7.8)/0.25 = -84 MW (42% of 200) ✓
- A-C: (0-7.8)/0.3 = -26 MW (10.4% of 250) ✓

Good, all lines well within limits. This is a nice stable starting point. The agent has some room to maneuver.

Let me write the final initial state:
- coal: online, 350 MW, target=350, hours_online=10
- gas: offline, hours_offline=8
- hydro: online, 80 MW, target=80, hours_online=10
- solar: 0 MW
- wind: 80 MW
- Total generation: 510 MW, Total demand: 500 MW, Frequency: 50.0 Hz
- All lines in service, loadings safe

The agent's first challenge: by hour 6, demand rises to 620 MW and solar is only 20 MW. The agent must start gas or ramp coal up well in advance (due to ramp rate limits). If the agent waits until hour 6, coal can only ramp from 350 to 400 MW in one hour (50 MW/h), and gas, if started at hour 6, would need to start (min_down_time was already met at 8 hours offline) and ramp from 50 to 150 MW. Total: 400+150+80+20+80 = 730 MW > 620. OK that works actually. Let me check more carefully.

At hour 6: demand = 620 MW. Coal at 400 (ramped from 350), gas at min 50 (just started), hydro 80, solar 20, wind 54. Total = 400+50+80+20+54 = 604. Short by 16 MW!

So the agent needs to either start gas earlier (at hour 4 or 5 when min_down_time is already satisfied since gas was offline for 8 hours at start) and ramp it up further, or ramp coal higher starting earlier.

Actually gas at hour 6: the agent could have started gas at hour 4 (it's been offline 8+ hours at start, so min_down of 2 is satisfied). Then at hour 4, agent sets gas target to something. By hour 6, gas could have ramped 2 hours × 100 MW/h = 200 MW from min_output of 50, so gas = 250 MW. Or the agent could have set coal target to 500 at hour 2, so by hour 6, coal would be at 350+50×4 = 550 MW.

There are multiple viable strategies. Good.

This seems like a solid design. Let me finalize it.