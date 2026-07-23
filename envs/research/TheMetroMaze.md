# 1. Direction

**TheMetroMaze** — a travel-domain environment where the assistant must discover a hidden subway network topology (which stations connect to which lines) and infer latent operational constraints (express/local patterns, train-wear degradation, delay propagation at merge points, and peak-period demand surges). This fills the gap of **no travel-domain environment** and **no hidden-graph-topology discovery** across the existing set.

# 2. Overview

The assistant manages Asteria Metro, a small city system with 7 stations and 3 lines (Red, Blue, Green). The true network — station orderings on each line, transfer stations where lines share track, which line has express service, and which stations the express skips — is entirely hidden. The assistant probes by dispatching trains and reading trip reports, gradually assembling a mental map while also managing train wear (which degrades performance and can cause mid-route breakdowns), coping with delay propagation at shared track segments, and responding to passenger demand that surges during hidden peak periods. The goal is to serve passengers efficiently while balancing maintenance, capacity, and network knowledge.

# 3. Entities

## 3.1 MetroSystem

*Purpose*: Top-level simulation container.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `system_id` | string | Always `"Asteria Metro"` | — | Fixed identifier. |
| `time_period` | string | `early_morning`, `morning_peak`, `midday`, `evening_peak`, `late_evening` | `early_morning` | Current period. Advances every 10 time steps. |
| `time_counter` | int | 0–100 | 0 | Steps elapsed in current period. Incremented by `advance_time()`. |
| `period_advance_count` | int | 0–50 | 0 | Total times the period has advanced. |
| `stations` | list[Station] | 7 stations | See 6.1 | All stations. |
| `lines` | list[Line] | 3 lines | See 6.2 | All lines. |
| `trains` | list[Train] | Starts with 3 (one per line); max 6 | — | All train entities. |
| `total_passengers_served` | int | ≥0 | 0 | Cumulative delivered passengers. |
| `overall_system_score` | string | `critical`, `struggling`, `stable`, `efficient`, `thriving` | `stable` | Qualitative composite. Visible via `get_system_report()`. |

## 3.2 Station

*Purpose*: A network node where passengers board and alight.

| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `station_id` | string | Unique, e.g. `"S-01"` | Internal ID. |
| `name` | string | e.g. `"Central Plaza"` | Visible name. |
| `zone` | string | `downtown`, `midtown`, `uptown`, `suburb` | Affects hidden passenger generation rate. |
| `lines_served` | list[string] | **HIDDEN** | Which lines stop here. Discovered by observing train visits. |
| `position_on_line` | dict[str, int] | **HIDDEN** | Maps line_name → order index along that line. |
| `is_transfer_station` | bool | **HIDDEN** | True if ≥2 lines serve this station. |
| `passengers_waiting` | int | 0–50 | Visible count of waiting passengers. |
| `waiting_passenger_destinations` | dict[str, int] | `{}` | Maps destination station name → count. Visible. |
| `overcrowded` | bool | **HIDDEN** | True when `passengers_waiting ≥ 12`. Discovered when trains stop reducing the count. |
| `passenger_satisfaction` | float | 0.0–1.0, default 1.0 | **HIDDEN**. Decays each time step a passenger waits. Below 0.3 triggers complaints in system report. |
| `cumulative_passengers_generated` | int | ≥0 | Visible statistic. |

## 3.3 Line

*Purpose*: A subway route through stations.

| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `name` | string | `"Red"`, `"Blue"`, `"Green"` | Line color. |
| `stations_in_order` | list[station_id] | **HIDDEN** | Ordered station list. Revealed only after ≥1 successful trip on this line. |
| `has_express_variant` | bool | Exactly 1 line is True | **HIDDEN** |
| `express_skip_stations` | list[station_id] | **HIDDEN** | Stations the express variant bypasses. |
| `base_headway` | int (min) | Red:8, Blue:10, Green:12 | **HIDDEN** |
| `peak_headway_modifier` | float | 0.6 | **HIDDEN** — shortens headway during peaks. |
| `shared_track_segments` | list[dict] | **HIDDEN** | Sections shared between lines. E.g. `{line_a:"Red", line_b:"Blue", stations:["S-01","S-02"]}` |
| `total_trips_completed` | int | ≥0 | Visible count. |

## 3.4 Train

*Purpose*: A physical train on a line.

| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `train_id` | string | e.g. `"T-01"` | Unique ID. |
| `assigned_line` | string | Line name. | Visible. |
| `capacity` | int | 60 fixed | Max passengers. |
| `passengers_aboard` | int | 0–60 | Current load. Visible. |
| `current_station` | station_id or null | null | Where the train is stopped (null if between stations). Visible after trip. |
| `trip_count` | int | 0–50 | Trips completed. |
| `wear_level` | float | 0.0–1.0, starts 0.0 | **HIDDEN**. +0.04 per trip. Thresholds: ≥0.3 → 15% travel time increase; ≥0.6 → 35% increase; ≥0.8 → 25% breakdown chance per trip. |
| `breakdown_count` | int | 0–10 | **HIDDEN** |
| `is_in_maintenance` | bool | false | Visible. |
| `trips_since_maintenance` | int | 0 | Visible. |
| `performance_rating` | string | See below | Visible qualitative: `excellent` (wear 0–0.15), `good` (0.15–0.3), `fair` (0.3–0.5), `poor` (0.5–0.7), `critical` (0.7–1.0). |

# 4. Tools

### 4.1 `get_system_status()`

**Parameters**: None.

**Behavior**: Returns `time_period`, `time_counter`, `total_passengers_served`, `overall_system_score`, list of stations (id, name, passengers_waiting), and list of lines (name, total_trips_completed), and active trains (id, assigned_line, current_station or `"in_transit"`, passengers_aboard, trips_since_maintenance, is_in_maintenance, performance_rating). No side effects.

**Fail**: None.

### 4.2 `inspect_station(station_id)`

**Parameters**: `station_id` (string).

**Behavior**: Returns `name`, `zone`, `passengers_waiting`, `waiting_passenger_destinations` (map of destination station names to counts), `cumulative_passengers_generated`. Does NOT return `lines_served`, `position_on_line`, or `is_transfer_station`.

**Fail**: Unknown station → `"Unknown station."`

### 4.3 `inspect_line(line_name)`

**Parameters**: `line_name` (string) — `"Red"`, `"Blue"`, or `"Green"`.

**Behavior**: First call on a line returns: `"Line [name] exists but its route has not yet been mapped. Dispatch a train on this line to discover stations."` After ≥1 successful trip on that line, returns `name`, `stations_in_order` (ordered list of station names), `total_trips_completed`. Does NOT return `has_express_variant`, `express_skip_stations`, `shared_track_segments`, or headway info.

**Fail**: Unknown line name → `"Unknown line."`

### 4.4 `inspect_train(train_id)`

**Parameters**: `train_id` (string).

**Behavior**: Returns `assigned_line`, `current_station` (or `null` if between stations), `passengers_aboard`, `trips_since_maintenance`, `is_in_maintenance`, `performance_rating` (label derived from wear_level as described in Entity table).

**Fail**: Unknown train → `"Unknown train."`

### 4.5 `dispatch_train(line_name, direction)`

**Parameters**: `line_name` (string), `direction` (string) — `"forward"` or `"reverse"` (relative to the line's hidden station ordering).

**Behavior**: Selects an available train on that line (not in maintenance, not in transit). If multiple, picks the one with fewest trips since maintenance. Runs the train making all local stops.

**Returns trip report**:
- `train_id`
- `route_visited`: ordered list of station names the train called at
- `stations_skipped`: empty list (for local)
- `boarding_events`: at each station, how many boarded
- `alighting_events`: at each station, how many alighted
- `total_travel_time`: simulated minutes
- `passengers_delivered`: count
- `wear_condition`: qualitative — `"low"` (wear <0.15), `"moderate"` (0.15–0.5), `"significant"` (0.5–0.7), `"critical"` (≥0.7)

**If wear_level ≥ 0.8**: 25% chance the report says: `"Train [id] broke down between stations. It has been towed to the depot and must be sent for maintenance before it can run again."` Sets `is_in_maintenance = True`.

**Fail**: No available train → `"No available train on the [line] line. Wait for a train to complete its trip or perform maintenance."`

### 4.6 `dispatch_express(line_name, direction)`

**Parameters**: Same as `dispatch_train`.

**Behavior**: Same as dispatch_train but skips the line's express_skip_stations. Returns trip report with `stations_skipped` populated.

**If line has no express**: Returns `"This line does not appear to have express service."`

**Fail**: Same as dispatch_train.

### 4.7 `schedule_maintenance(train_id)`

**Parameters**: `train_id` (string).

**Behavior**: Sets `is_in_maintenance = True`. The train becomes available again after 3 `advance_time()` calls, at which point `wear_level = 0`, `trips_since_maintenance = 0`, `performance_rating = "excellent"`.

**Returns**: `"Train [id] sent for maintenance. Will be ready in 3 time periods."`

**Fail**: Already in maintenance → `"Train [id] is already in maintenance."`

### 4.8 `check_travel_time(origin, destination, line_name)`

**Parameters**: `origin` (station name), `destination` (station name), `line_name` (string).

**Behavior**: If the line's route is mapped (`inspect_line` has been called successfully and both stations are on it), returns estimated local travel time in minutes for a train with wear <0.3. If route not yet mapped: `"Cannot estimate — the line's route is not yet fully mapped."`

**Fail**: Unknown station → `"Unknown station."` Line doesn't serve both → `"These stations are not both served by this line."`

### 4.9 `check_merge_points()`

**Parameters**: None.

**Behavior**: Returns list of station names where the assistant has observed ≥2 lines calling (transfer stations discovered so far). Returns: `"Known shared stations: [list]. No other merge points have been discovered yet."`

**Fail**: None.

### 4.10 `advance_time(steps)`

**Parameters**: `steps` (int, 1–5, default 1).

**Behavior**: Advances by `steps`. Each step:
1. Increment `time_counter`. When it reaches 10 → advance `time_period` (wrapping cycle), reset `time_counter`.
2. Generate passengers at each station: base rate × (2.5 if peak period, else 1.0). Destinations assigned via hidden preference matrix.
3. Decrement in-maintenance timers; completed trains reset.
4. Decay `passenger_satisfaction` proportionally; extra -0.1 per step if station is overcrowded.
5. Propagate delays: if any train on any line sharing a segment has performance `"poor"` or `"critical"`, all trains on other lines sharing that segment get +20% travel time on their next trip.
6. Update `overall_system_score`.

**Returns**: Narrative: `"Time advances to [period], step [N]. [M] new passengers appeared. [P] passengers waiting. Maintenance: [Q] completed, [R] remaining. [S] stations with elevated wait times."`

**Fail**: None.

### 4.11 `get_system_report()`

**Parameters**: None.

**Behavior**: Returns `overall_system_score`, list of stations with satisfaction labels (`satisfied`, `neutral`, `impatient`, `angry`), number of trains in maintenance, lines' trip counts, and alerts (satisfaction <0.3 → `"Passenger complaints at [station]"`; delay propagation active → `"Merge point congestion at [station]"`).

### 4.12 `record_note(note_text)`

**Parameters**: `note_text` (string). Appends free-text note. Returns `"Note recorded."`.

# 5. Hidden Mechanics

## 5.1 Rules (Lifecycle/State-Gated Behavior)

### Rule 1: Line Topology Revelation

**What is hidden**: The ordered list of stations served by each line, which stations are transfer points, and the overall network graph.

**How discovered**: The assistant calls `dispatch_train("Red", "forward")` and receives a `route_visited` list — e.g. `["Central Plaza", "Riverside", "Northgate", "University"]`. This reveals Red serves those 4 stations in that order. Repeating on Blue might return `["Seaport", "Central Plaza", "Riverside", "West End"]` — showing Central Plaza and Riverside are served by both. `inspect_line()` remains stub until ≥1 trip is observed. Only by systematically dispatching on all three lines in both directions can the full graph be assembled.

**Consequence**: Without the map, the assistant cannot plan efficient routes, estimate travel times, or know where transfer opportunities exist. Misdirected dispatches waste trips and accumulate wear. The assistant must be methodical: probe each line, note which stations appear, and cross-reference to build the topology.

### Rule 2: Express Service Discovery

**What is hidden**: Exactly one of the three lines has express service that skips certain stations. Which line and which stations are unknown.

**How discovered**: Calling `dispatch_express("Red")` returns `"This line does not appear to have express service."` — confirming Red lacks it. Calling `dispatch_express("Blue")` returns a trip report with `stations_skipped: ["Central Plaza"]`, revealing Blue's express bypasses Central Plaza. Comparing `dispatch_train("Blue")` vs `dispatch_express("Blue")` travel times quantifies the savings (e.g., Seaport→West End: 12 min local, 8 min express).

**Consequence**: Using express during peaks moves passengers faster and reduces overcrowding. But testing express on the wrong line wastes a tool call. The assistant must test each line exactly once. Once discovered, express becomes a strategic lever — especially valuable during peak demand when time savings matter most.

### Rule 3: Maintenance Degradation Cycle

**What is hidden**: Wear accumulates at 0.04 per trip. Thresholds at 0.3, 0.6, and 0.8 trigger escalating penalties (15% slower, 35% slower, and 25% breakdown chance). Maintenance takes exactly 3 time steps.

**How discovered**: The assistant dispatches a train repeatedly and watches `performance_rating` shift from `"excellent"` → `"good"` → `"fair"` → `"poor"` → `"critical"`. Travel times on identical routes grow longer (e.g., a route that took 8 minutes now takes 10.8 minutes). Eventually a breakdown occurs. Scheduling `maintenance` reveals the 3-step wait. Inspecting after maintenance shows performance restored.

**Consequence**: The assistant must decide *when* to pull a train. Pulling too early wastes service time; pulling too late risks breakdowns that strand passengers. The 3-step duration means the assistant must time maintenance during off-peak periods (midday or late_evening) to minimize impact. With only 1 train per line initially, a poorly timed maintenance leaves a line with zero service for 3 periods.

## 5.2 Constraints (Shared Limits & Accumulating Budgets)

### Constraint 1: Shared-Track Delay Propagation

**What is hidden**: Two lines physically share a segment of track between two stations (Central Plaza ↔ Riverside). When a train on *either* line has `performance_rating` of `"poor"` or `"critical"`, all trains on the *other* line experience +20% travel time on their next trip through that segment.

**How discovered**: The assistant notices that Red Line travel times increase even when Red's own trains have low wear. By cross-referencing which stations are involved, they deduce the shared segment. Calling `check_merge_points()` confirms shared stations once both lines have been observed calling at them.

**Consequence**: Poor maintenance on one line drags down an unrelated line. The assistant cannot solve Blue's delay problems by fixing Blue alone — they must also fix Red if Red's trains are degraded. This forces coordinated maintenance scheduling across lines and teaches that merge-point congestion is a systemic rather than local problem.

**Example scenario**: Red train T-01 has `"poor"` performance. Blue train T-03 has `"excellent"` wear. A Blue dispatch between Seaport and West End takes 14 min instead of the expected 12 min. The assistant finds no issue with Blue's trains. After maintaining T-01, Blue's travel time returns to normal. This reveals the shared segment.

### Constraint 2: Peak Demand Surge

**What is hidden**: Passenger generation is multiplied by 2.5 during `morning_peak` and `evening_peak`. The full period cycle is: early_morning (steps 0–9) → morning_peak (10–19) → midday (20–29) → evening_peak (30–39) → late_evening (40–49) → wraps back to early_morning. Total cycle = 50 steps.

**How discovered**: By calling `advance_time()` repeatedly, the assistant sees `time_period` change. Comparing `passengers_waiting` and `cumulative_passengers_generated` before vs. after a peak transition reveals the surge (e.g., Central Plaza goes from 5 waiting to 18 in one step). `get_system_report()` shows satisfaction dropping during peaks if capacity is insufficient.

**Consequence**: The assistant must anticipate the surge and ensure trains are maintained and available *before* the peak. Sending trains to maintenance during morning_peak is catastrophic — stations fill up, satisfaction plummets, and complaints appear in the report. The assistant needs to count time steps and plan maintenance during off-peak windows (late_evening through early_morning). This creates a planning horizon where maintenance slots must be reserved in advance.

**Example scenario**: The assistant counts 8 time steps in early_morning. They know the next advance will reach step 10 (morning_peak). They defer all maintenance, keep all trains running, and even use express service. Central Plaza, a downtown station, sees 22 passengers waiting. Dispatches every available train clears the backlog. Had they sent a train to maintenance at step 8, they'd have zero service on that line during the peak.

### Constraint 3: Cumulative Fleet Wear and Limited Redundancy

**What is hidden**: The system starts with exactly 3 trains (one per line). An additional train is added to a line only after that line completes 20 cumulative trips (up to 2 trains per line, max 6 total). This threshold is hidden.

**How discovered**: After many trips on Red line (e.g., 21 trips), the assistant notices a new train ID `"T-04"` appears assigned to Red. Inspecting shows it's a new train with zero wear. The assistant can extrapolate the ~20-trip unlock threshold.

**Consequence**: In early operation, each line has exactly one train. If that train is in maintenance, the line has zero service. The assistant must be especially careful about timing maintenance during this phase. After the threshold, a second train provides redundancy, allowing one to be maintained while the other runs. But the second train also accumulates wear, compounding the maintenance scheduling problem.

**Example scenario**: In the first 19 Red trips, all Red service depends on T-01. The assistant must plan maintenance for T-01 during a low-demand period. After trip 20, T-04 appears — now the assistant can maintain T-01 while T-04 runs, but must track both trains' wear independently.

# 6. Reference Data

## 6.1 Station Reference

| ID | Name | Zone | Lines Served (Hidden) | Position on Line (Hidden) |
|---|---|---|---|---|
| S-01 | Central Plaza | downtown | Red (pos 1), Blue (pos 2) | Red:1, Blue:2 |
| S-02 | Riverside | midtown | Red (pos 2), Blue (pos 3) | Red:2, Blue:3 |
| S-03 | Northgate | uptown | Red (pos 3) | Red:3 |
| S-04 | University | uptown | Red (pos 4) | Red:4 |
| S-05 | Seaport | downtown | Blue (pos 1), Green (pos 2) | Blue:1, Green:2 |
| S-06 | West End | suburb | Blue (pos 4), Green (pos 3) | Blue:4, Green:3 |
| S-07 | Park Heights | midtown | Green (pos 1) | Green:1 |

## 6.2 Line Reference (Hidden)

| Line | Station Order | Express? | Express Skips | Shared Segments | Base Headway |
|---|---|---|---|---|---|
| Red | [Central Plaza, Riverside, Northgate, University] | No | N/A | Central Plaza↔Riverside (shared with Blue) | 8 min |
| Blue | [Seaport, Central Plaza, Riverside, West End] | **Yes** | [Central Plaza] | Central Plaza↔Riverside (shared with Red) | 10 min |
| Green | [Park Heights, Seaport, West End] | No | N/A | Seaport (shared with Blue — diverging, so no shared segment for delay propagation purposes) | 12 min |

## 6.3 Passenger Generation Rates (Hidden)

| Zone | Base Rate (passengers/step) | Peak Multiplier |
|---|---|---|
| downtown | 3 | 2.5 |
| midtown | 2 | 2.5 |
| uptown | 2 | 2.5 |
| suburb | 1 | 2.5 |

## 6.4 Destination Preference Matrix (Hidden)

*Rows: origin zone. Columns: destination zone. Values: percentage of passengers choosing each destination zone.*

| Origin \ Destination | downtown | midtown | uptown | suburb |
|---|---|---|---|---|
| downtown | 0% | 50% | 30% | 20% |
| midtown | 45% | 0% | 30% | 25% |
| uptown | 40% | 35% | 0% | 25% |
| suburb | 55% | 30% | 15% | 0% |

When assigning a specific destination station within a zone, the system distributes evenly among stations in that zone. (E.g., a suburb passenger headed downtown has equal chance of Central Plaza or Seaport.)

## 6.5 Time Period Cycle

| Period Name | Steps (0-indexed) | Generation Multiplier |
|---|---|---|
| early_morning | 0–9 | 1.0× |
| morning_peak | 10–19 | 2.5× |
| midday | 20–29 | 1.0× |
| evening_peak | 30–39 | 2.5× |
| late_evening | 40–49 | 0.5× |

Cycle repeats; periods wrap every 50 steps.

## 6.6 Initial Train Assignments

| Train ID | Assigned Line | Initial Wear | Initial Performance |
|---|---|---|---|
| T-01 | Red | 0.0 | excellent |
| T-02 | Blue | 0.0 | excellent |
| T-03 | Green | 0.0 | excellent |

Additional trains unlock on a line after that line completes 20 cumulative trips (max 2 per line, max 6 total).