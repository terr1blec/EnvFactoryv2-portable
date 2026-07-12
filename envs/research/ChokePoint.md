# ChokePoint — Specification

## 1. Direction

A serial production line simulation in the business domain that enforces Goldratt's Five Focusing Steps as a discoverable improvement loop, filling the gap for a hidden-rule industrial-engineering world where the agent must infer which of five stations is the true bottleneck from noisy WIP signals, then invest capital to elevate it — only to have the bottleneck shift elsewhere.

## 2. Overview

ChokePoint models a five-station serial flow line: **Cutting → Welding → Painting → Assembly → QA**. Each station has a fixed but **hidden** processing capacity (units per shift). Exactly one station is the system bottleneck at any time — it governs the line's throughput. The agent is given a daily throughput target and a capital budget. Through a cycle of running shifts to generate WIP data, running diagnoses (which read queue-depth and idle-time patterns to flag a candidate), and spending budget to elevate a station, the agent must raise the bottleneck's capacity enough to hit the target. A hidden total-WIP buffer cap means that setting the upstream release rate above the bottleneck pace causes spoilage costs that drain budget. No tool ever returns a station's capacity directly; the agent infers the bottleneck from per-station queue depths, idle time, starve time, and the diagnosis tool's flag — which itself only works after enough shift data has accumulated.

## 3. Entities

### 3.1 `ProductionLine` (singleton, global state)

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `cycle` | int | 0 | ≥ 0 | Number of completed shifts (incremented by run_shift). Counter, not a clock — every run_shift moves exactly one shift forward. |
| `shift_throughput` | int | 0 | ≥ 0 | Finished units that cleared QA in the most recent completed shift. Resets each shift. |
| `cumulative_throughput` | int | 0 | ≥ 0 | Total finished units across all completed shifts. |
| `total_wip` | int | 0 | ≥ 0 | Sum of all units currently in all inter-station buffers. |
| `wip_cap` | int | 500 | hidden, fixed | Maximum total WIP the line can hold. When total_wip exceeds this during a shift, spoilage cost accrues. **Never returned by any tool.** |
| `spoilage_cost` | int | 0 | ≥ 0 | Cumulative spoilage cost incurred so far from exceeding wip_cap. |
| `budget` | int | 120 | ≥ 0 | Remaining capital budget for elevation and spoilage. If it hits 0 and the target is unmet, the episode ends in failure. |
| `release_rate` | int | 50 | 10–200 | Units released into Cutting per shift (settable via set_release_rate). Controls the rope. |
| `target_throughput` | int | 72 | hidden per-episode | The sustained daily throughput target that must be met **over 3 consecutive shifts** to succeed. Set at episode start. |
| `target_met` | bool | False | — | True when the running average of shift_throughput over the most recent 3 shifts ≥ target_throughput. |
| `consecutive_met` | int | 0 | 0–3 | Count of consecutive shifts where shift_throughput ≥ target_throughput. The target is considered "sustained" when this reaches 3. |
| `last_diagnosis_shift` | int | -1 | — | The cycle number when run_diagnosis was last called. Used to enforce the precondition that a fresh diagnosis is needed after a shift. |
| `last_diagnosis_result` | str or null | null | — | The station flagged by the most recent diagnosis, or null if no diagnosis has been run this cycle. |

### 3.2 `Station` (five instances: cutting, welding, painting, assembly, qa)

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `station_id` | str | — | one of the five names | Unique identifier. |
| `capacity` | int | — | hidden, 35–150 | **Never returned.** Units the station can process per shift under normal conditions. This is the hidden truth the agent must infer. |
| `base_capacity` | int | — | hidden | The original capacity before any elevations. Used internally to compute elevation effects. |
| `elevation_count` | int | 0 | 0–3 | How many times this station has been elevated. |
| `queue_in` | int | 0 | ≥ 0 | Units waiting in the buffer immediately upstream of this station. Observable. |
| `queue_out` | int | 0 | ≥ 0 | Units waiting in the buffer immediately downstream of this station (technically this is the next station's queue_in, but reported per-station for convenience). Observable. |
| `idle_time` | float | 0.0 | 0.0–1.0 | Fraction of the most recent shift this station spent idle (no work to do — starved of input). Observable. |
| `starve_time` | float | 0.0 | 0.0–1.0 | Fraction of the most recent shift this station spent starved (blocked because downstream buffer full). Observable. |
| `units_processed` | int | 0 | ≥ 0 | Units this station processed in the most recent shift. Observable. |
| `processing_pattern` | list[int] | [] | — | Rolling history of units_processed over the last 5 shifts. Used by the diagnosis logic to detect trends. Not directly observable (the agent sees only the latest shift's data via read_wip). |

### 3.3 `DiagnosisRecord` (one per run_diagnosis call, append-only log)

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| `diagnosis_id` | int | — | auto-increment | Unique ID for this diagnosis. |
| `shift` | int | — | — | The cycle at which this diagnosis was made. |
| `flagged_station` | str | — | one of the five | Station identified as the likely bottleneck this shift. |
| `confidence` | str | — | "low", "medium", "high" | How clear the bottleneck signal was. Early shifts (low data) return "low"; after 3+ shifts the signal strengthens. |
| `bottleneck_signature` | dict | — | — | A dict of the WIP and idle-time values that triggered this flag, so the agent can learn what patterns mean. |

## 4. Tools

### 4.1 `run_shift(count=1)`
**Parameters:**
- `count` (int, default=1, 1–5): Number of shifts to run consecutively.

**Behavior:**
Advances the production line by `count` shifts. Each shift simulates material flow through all five stations in sequence:
1. The release_rate determines how many units enter Cutting's input buffer.
2. Each station processes at most `capacity` units this shift, drawing from its `queue_in` and outputting to the next station's `queue_in`.
3. If total_wip exceeds wip_cap at any point during the shift, spoilage cost accrues: `spoilage_cost += (total_wip - wip_cap) * 2` per shift where excess occurred. Budget is reduced accordingly.
4. After the shift completes, per-station `units_processed`, `idle_time`, `starve_time`, and queue depths are recorded. `shift_throughput` is set to QA's `units_processed`.
5. Checks whether the target is sustained (3 consecutive shifts meeting target).

**Returns:**
```json
{
  "cycle": 5,
  "shifts_run": 2,
  "shift_throughput": 55,
  "cumulative_throughput": 260,
  "total_wip": 145,
  "spoilage_cost": 0,
  "budget_remaining": 120,
  "consecutive_target_shifts": 0,
  "target_met": false
}
```

**Failure conditions:**
- If `count` ≤ 0 or > 5: the tool returns an error message (e.g., "count must be between 1 and 5") and state is unchanged.
- If `budget` ≤ 0 and the target is not yet met: returns error "Budget exhausted — cannot run further shifts." Episode ends.

### 4.2 `read_wip()`
**Parameters:** None.

**Behavior:**
Returns a per-station snapshot of queue depths and idle/starve times from the most recently completed shift. This is the agent's primary data-gathering tool for detecting the bottleneck.

**Returns:**
```json
{
  "cycle": 5,
  "stations": {
    "cutting":   {"queue_in": 0,  "queue_out": 35, "idle_time": 0.0, "starve_time": 0.0, "units_processed": 50},
    "welding":   {"queue_in": 35, "queue_out": 55, "idle_time": 0.0, "starve_time": 0.0, "units_processed": 50},
    "painting":  {"queue_in": 55, "queue_out": 30, "idle_time": 0.0, "starve_time": 0.0, "units_processed": 50},
    "assembly":  {"queue_in": 30, "queue_out": 10, "idle_time": 0.15, "starve_time": 0.0, "units_processed": 45},
    "qa":        {"queue_in": 10, "queue_out": 0,  "idle_time": 0.30, "starve_time": 0.0, "units_processed": 40}
  },
  "total_wip": 130,
  "shift_throughput": 40
}
```

**Failure conditions:** None; always succeeds.

### 4.3 `run_diagnosis()`
**Parameters:** None.

**Behavior:**
Analyses the production data from the last several shifts to identify which station shows the strongest bottleneck signature. Uses the Roser et al. "bottleneck walk" logic:
- **Blocked upstream, starved downstream**: A station with high queue_in (growing), near-zero idle_time (working continuously), and downstream stations showing idle/starve time, is the bottleneck.
- A single shift is too noisy — diagnosis requires data from at least 2 prior shifts to produce a meaningful result; with 3+ shifts the confidence is "high".
- If no shift has been run since the last diagnosis, the tool returns the previous diagnosis result (stale — no new data).

**Returns:**
```json
{
  "cycle": 5,
  "analysis_shift_range": [3, 4, 5],
  "flagged_station": "welding",
  "confidence": "high",
  "bottleneck_signature": {
    "queue_growth_front": "+12 per shift avg",
    "idle_fraction": 0.02,
    "starve_fraction": 0.01,
    "downstream_starved": ["painting"],
    "upstream_blocked": ["cutting"]
  }
}
```

**Failure conditions:**
- If no shift has been run yet (`cycle == 0`): returns error "Cannot diagnose — run at least one shift first." State unchanged.
- If the bottleneck signature is ambiguous (e.g., two stations have similar queue patterns and confidence would be "low"): still returns a flag but with `confidence: "low"` and a note that the signal is weak. This is not a failure — the flag may be wrong.

### 4.4 `elevate_station(station_id)`
**Parameters:**
- `station_id` (str): One of "cutting", "welding", "painting", "assembly", "qa".

**Behavior:**
Spends budget to increase the station's hidden capacity by a fixed increment (+25 units/shift). Increments the station's `elevation_count`.

**PRECONDITION (enforced loop):** The station must have been flagged by the most recent `run_diagnosis` call (i.e., `last_diagnosis_result` must equal `station_id`, and `last_diagnosis_shift` must equal current `cycle`). If the agent tries to elevate a station that was not flagged in the most recent diagnosis, the tool returns a refusal message.

Cost per elevation: 30 budget units.

**Returns on success:**
```json
{
  "station": "welding",
  "elevation_count": 1,
  "new_capacity_estimate": null,
  "budget_remaining": 90,
  "message": "Welding capacity increased. Run shifts to see the effect."
}
```
Note: `new_capacity_estimate` is always `null` — the exact new capacity is never revealed.

**Failure conditions:**
- If `station_id` is not a valid station name: returns error.
- If `last_diagnosis_result` is null (no diagnosis run yet): returns error "No diagnosis data available. Run run_diagnosis after a shift to identify the bottleneck before elevating."
- If `last_diagnosis_result` != `station_id`: returns error "Elevation of {station_id} refused. The most recent diagnosis flagged {last_diagnosis_result} as the constraint. Only the diagnosed constraint may be elevated." State unchanged.
- If `last_diagnosis_shift` < `cycle` (a shift has been run since the diagnosis — data is stale): returns error "Diagnosis data is stale. Run run_diagnosis again after the most recent shift." State unchanged. (This forces the IDENTIFY→ELEVATE cycle to stay tight.)
- If `budget` < 30: returns error "Insufficient budget ({budget}) — elevation costs 30."
- If the station has already been elevated 3 times: returns error "{station_id} has already been elevated 3 times and cannot be further upgraded."

### 4.5 `set_release_rate(rate)`
**Parameters:**
- `rate` (int, 10–200): Number of units to release into Cutting per shift.

**Behavior:**
Sets the `release_rate` for future shifts. This is the "rope" — it controls how much raw material enters the line each shift.

**Returns:**
```json
{
  "release_rate": 65,
  "message": "Release rate set to 65 units/shift."
}
```

**Failure conditions:**
- If `rate` < 10 or > 200: returns error "Release rate must be between 10 and 200."

### 4.6 `get_financials()`
**Parameters:** None.

**Behavior:**
Returns the current budget, spoilage costs, and throughput summary. No side effects.

**Returns:**
```json
{
  "budget_remaining": 90,
  "budget_spent_on_elevations": 30,
  "spoilage_cost": 0,
  "cumulative_throughput": 260,
  "total_shifts_run": 5,
  "avg_throughput_per_shift": 52.0,
  "target_throughput": 72,
  "consecutive_target_shifts": 0
}
```

**Failure conditions:** None.

### 4.7 `reset()`
**Parameters:** None.

**Behavior:**
Resets the environment to its initial state with fresh random capacities and a new target. Returns a confirmation message. Used between episodes.

**Returns:** `{"status": "reset complete", "new_target_throughput": 72, "initial_budget": 120}`

## 5. Hidden Mechanics

### 5.1 Rules (Lifecycle / State-Gated Behavior)

#### Rule 1 — The Five-Step Loop Is Enforced as a Precondition Chain

**What is hidden:** The agent does not know that `elevate_station` will **refuse** to work on any station that was not flagged by the most recent `run_diagnosis`. It also does not know that `run_diagnosis` returns only a stale/weak result unless at least 2 shifts have been run since the last diagnosis (or since the start). The full loop is: **run_shift → read_wip (optional but informative) → run_diagnosis → elevate_station (only the flagged one) → run_shift again to verify → repeat.**

**How discovered:** The agent calls `elevate_station("cutting")` on shift 1 without running `run_diagnosis` first and receives a refusal message explaining that diagnosis must precede elevation. The agent then calls `run_diagnosis` on shift 1 (before any shift) and receives an error that a shift must be run first. After running a shift, calling `run_diagnosis` works but returns `confidence: "low"`. The agent attempts to `elevate_station` on the low-confidence flag and succeeds — but if the low-confidence flag was wrong (pointing to a non-bottleneck), the elevation wastes budget and yields zero throughput gain. This teaches the agent that **multiple shifts of data** produce high-confidence, reliable flags.

**Consequence:** Forces the agent into the discovery cycle: generate data (run_shift) → observe patterns (read_wip) → interpret (run_diagnosis) → act (elevate_station) → measure effect (run_shift again). A hasty agent who elevates on a single shift of data may invest in the wrong station and waste non-renewable budget.

#### Rule 2 — Bottleneck Shifts After Elevation Past the Next-Slowest Station

**What is hidden:** When a bottleneck station's capacity is elevated past the capacity of the next-slowest station, the bottleneck moves to a different station. The shift does NOT happen immediately upon elevation — it surfaces only during subsequent shifts as queues drain and rebuild in new places. The agent who elevates Welding from 50→75 and then runs one shift might see throughput jump to ~60 (limited by Assembly at 60, which is now the new bottleneck). This only becomes apparent on the second or third shift after elevation as Assembly's queue grows and upstream stations become blocked.

**How discovered:** The agent elevates Welding (the flagged bottleneck) and on the next shift throughput rises — but not to 75. It rises only to ~60. `read_wip` shows that Assembly now has a growing queue_in, near-zero idle_time, and QA is showing starve_time. The agent runs `run_diagnosis` and it now flags Assembly. Comparing before/after WIP patterns across shifts reveals that the bottleneck migrated.

**Consequence:** A single elevation is never sufficient. The agent must re-enter the IDENTIFY loop. This gives the environment its multi-round character — a genuinely repeated POOGI cycle, not a one-shot puzzle.

#### Rule 3 — The "Mirage" Trap: Elevating a Non-Bottleneck Yields Zero Throughput Gain

**What is hidden:** If the agent elevates a station that is NOT the current bottleneck, the line's throughput stays flat (still gated by the real bottleneck). The elevated station simply runs faster but spends more time blocked (its queue_out fills, and it can't offload to the bottleneck). The WIP pattern remains unchanged — the bottleneck station still has the largest queue_in and the highest idle-adjacent utilization.

**How discovered:** The agent receives a low-confidence diagnosis flagging Painting (a false positive) and elevates it for 30 budget. On the next shift, throughput is identical to before. `read_wip` shows that Painting's `idle_time` increased (it finishes its work faster and then waits for Welding to consume), while Welding's queue_in is still the largest. The agent has spent 30 budget with zero throughput gain. Comparing `read_wip` before and after confirms the real bottleneck hasn't changed.

**Consequence:** Budget waste. The budget of 120 allows exactly 4 elevations. If the agent wastes even one on a mirage, they have only 3 correct elevations left. With a 3-elevation path to the target (see section 6 Reference Data), this is exactly enough — but if spoilage costs also drain budget, the agent may fall short.

#### Rule 4 — Stale Diagnosis Cannot Drive Elevation

**What is hidden:** After running a diagnosis and then running additional shifts, the diagnosis result is considered "stale." The agent cannot `elevate_station` using a diagnosis from 3 shifts ago — the bottleneck may have already shifted naturally (due to statistical fluctuations). `elevate_station` checks that `last_diagnosis_shift == current_cycle`.

**How discovered:** The agent runs a diagnosis, flags Welding, runs 3 more shifts to "gather more data," then tries to elevate Welding. The tool refuses: "Diagnosis data is stale. Run run_diagnosis again after the most recent shift." The agent must call `run_diagnosis` again on the current cycle, which returns a fresh flag.

**Consequence:** The agent cannot batch work — diagnose, run many shifts, then elevate. The cycle must be tight: recent data → action.

### 5.2 Constraints (Shared Limits / Accumulating Budgets)

#### Constraint 1 — The WIP Buffer Cap (Subordination)

**What is hidden:** There is a hidden `wip_cap` of 500 total units across all inter-station buffers. When `set_release_rate` is set higher than the bottleneck's processing capacity, WIP accumulates shift over shift. Once total_wip exceeds 500, spoilage cost accrues at a rate of `(total_wip - 500) * 2` budget units per shift. This punishes the "feed everything as fast as possible" approach.

**How discovered:** The agent sets `release_rate = 200` (max) and runs a shift. The first shift may show high throughput as material floods the line. By shift 3 or 4, `read_wip` shows `total_wip` growing rapidly (e.g., 400, then 550). After a shift where total_wip > 500, `get_financials()` shows `spoilage_cost > 0` and budget has dropped. The agent connects the high release rate to the spoilage. Reducing the release rate to match the bottleneck's pace (inferred from per-station `units_processed`) stops the spoilage.

**Consequence:** The agent must "subordinate" — set the release rate at or slightly below the bottleneck's processing rate (discoverable from read_wip as the station where `units_processed` is consistently lowest across shifts). If the agent never discovers this constraint, spoilage drains budget, potentially leaving insufficient funds for the required elevations.

#### Constraint 2 — Budget Is a Shared Resource Across All Calls

**What is hidden:** The initial budget of 120 is consumed by both `elevate_station` (30 each) AND spoilage costs. The agent may not realize that spoilage reduces the same pool needed for elevation. If the agent overspends on spoilage early, there may not be enough budget left for the 3–4 elevations needed to reach the target.

**How discovered:** After several shifts with high release_rate, `get_financials()` shows budget has dropped from 120 to, say, 90, with spoilage_cost at 30. The agent then tries to `elevate_station` twice (60 budget) and finds only 30 remaining — enough for one more elevation, but the target is not yet met. The episode ends in failure when budget hits 0.

**Consequence:** Resource trade-off: invest in diagnosis (run shifts to gather data → potential spoilage) vs. conserve budget vs. elevate. This creates genuine strategic tension.

#### Constraint 3 — Diagnosis Confidence Improves Only with Multiple Shifts of Data

**What is hidden:** `run_diagnosis` after only 1 shift returns `confidence: "low"` and may flag the wrong station (there's a ~30% chance of a false positive on a single shift due to statistical noise — the "bowl phenomenon" in short production lines where near-balanced stations can temporarily appear as the bottleneck). After 2 shifts, confidence is "medium" (~10% false positive). After 3+ shifts, confidence is "high" (<1% false positive).

**How discovered:** The agent runs 1 shift, diagnoses, gets a "low" confidence flag for Painting, elevates Painting, sees no throughput gain. The agent then runs 3 shifts, diagnoses again (confidence "high"), gets Welding flagged, elevates it, and sees throughput rise. Comparing the outcomes teaches the agent that more data produces reliable signals.

**Consequence:** Patience pays. A rushing agent risks the mirage trap. A methodical agent who collects 3+ shifts of WIP data before acting makes reliable decisions.

## 6. Reference Data

### 6.1 Hidden Station Capacity Profiles (one selected per episode with ~20% randomness)

| Profile | Cutting | Welding | Painting | Assembly | QA | Initial Bottleneck | Target | Elevations Needed |
|---|---|---|---|---|---|---|---|---|
| A (default) | 100 | 50 | 80 | 60 | 70 | Welding | 72 | 3 |
| B | 110 | 55 | 85 | 65 | 75 | Welding | 76 | 3 |
| C | 95 | 60 | 90 | 55 | 80 | Assembly | 70 | 3 |
| D | 120 | 65 | 70 | 60 | 85 | Assembly | 74 | 3 |
| E | 90 | 55 | 100 | 70 | 65 | QA | 70 | 3 |

**Elevation path for Profile A (base scenario):**
- Initial throughput: ~50 (gated by Welding at 50)
- **Elevate Welding** (50→75): Throughput rises to ~60 (gated by Assembly at 60). New bottleneck: Assembly.
- **Elevate Assembly** (60→85): Throughput rises to ~70 (gated by QA at 70? Actually Welding was 75, Painting 80, Assembly 85, QA 70, Cutting 100. Slowest is QA at 70). New bottleneck: QA.
- **Elevate QA** (70→95): Throughput rises to ~75. Sustained throughput ≥ 72. Target met.

Total budget cost: 3 elevations × 30 = 90. Remaining: 30 for spoilage cushion.

### 6.2 Elevation Cost Table

| Elevation # on a given station | Cost | Capacity increment |
|---|---|---|
| 1st | 30 | +25 |
| 2nd | 30 | +25 |
| 3rd (max) | 30 | +25 |

A station can be elevated at most 3 times. Each elevation costs the same (30) and adds the same increment (+25).

### 6.3 Diagnosis Confidence by Data Quantity

| Shifts since last flag change | Confidence | False positive rate |
|---|---|---|
| 0 (no shifts run) | Error — cannot diagnose | N/A |
| 1 shift | "low" | ~30% |
| 2 shifts | "medium" | ~10% |
| 3+ shifts | "high" | <1% |

### 6.4 Spoilage Model

- Hidden `wip_cap`: 500 units.
- During each shift, if running `total_wip` exceeds 500 at any simulation substep, `spoilage_cost += (running_total_wip - 500) * 2`.
- Spoilage is deducted from budget at the end of the shift.
- Example: If total_wip hits 580 during a shift, spoilage = (580 - 500) × 2 = 160. But this is per-substep within the shift — realistically the cap is checked once at the end of each simulated "day" within the shift. Implementation: check at shift-end. If total_wip > 500, spoilage = (total_wip - 500) × 2.

### 6.5 Signal Thresholds for Bottleneck Detection (used by run_diagnosis)

The diagnosis tool uses these heuristics derived from Roser et al. (2015):

| Signal | Indicator | Direction |
|---|---|---|
| Station i's queue_in is > 70% full and growing over consecutive shifts | Bottleneck is at station i or downstream | Points downstream |
| Station i+1 has idle_time > 0.15 (starved for input) | Bottleneck is upstream (likely station i) | Points upstream |
| Station i has idle_time < 0.05 AND queue_in > 50 | Station i is working continuously with a backlog — likely the bottleneck | Pinpoints i |
| Station i has both idle_time > 0.2 AND starve_time > 0.2 | Station i is neither bottleneck nor blocking — has spare capacity | Eliminates i |

The tool triangulates across all five stations and all signals to produce the flag.

### 6.6 Example Shift Simulation for Profile A (release_rate = 55, no elevation)

| Shift | Cutting proc | Welding proc | Painting proc | Assembly proc | QA proc | Throughput | Total WIP |
|---|---|---|---|---|---|---|---|
| 1 | 55 (cap 100) | 50 (cap 50) | 50 (cap 80) | 50 (cap 60) | 50 (cap 70) | 50 | 5 |
| 2 | 55 | 50 | 50 | 50 | 50 | 50 | 10 |
| 3 | 55 | 50 | 50 | 50 | 50 | 50 | 15 |
| 4 | 55 | 50 | 50 | 50 | 50 | 50 | 20 |
| 5 | 55 | 50 | 50 | 50 | 50 | 50 | 25 |

Throughput stabilizes at 50 (the bottleneck). WIP grows linearly (5 per shift) because release_rate (55) > bottleneck (50). This continues until total_wip hits wip_cap, at which point spoilage begins.

After elevating Welding to 75:

| Shift | Cutting | Welding | Painting | Assembly | QA | Throughput | Total WIP |
|---|---|---|---|---|---|---|---|
| 6 | 55 | 55 (cap 75) | 55 (cap 80) | 55 (cap 60) | 55 (cap 70) | 55 | 25 |
| 7 | 55 | 55 | 55 | 55 (cap 60←bottleneck) | 55 | 55 | 25 |
| 8 | 55 | 55 | 55 | 55 | 55 | 55 | 25 |

Throughput rises to 55 but is now gated by Assembly (60). WIP stops growing because release_rate (55) < Assembly capacity (60). The new bottleneck (Assembly) is visible from its queue_in growing and its downstream (QA) starting to show starve_time.