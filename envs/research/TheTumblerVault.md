# 1. Direction

**TheTumblerVault** — a security-domain environment filling a mechanics gap (hidden finite state machine) absent from both TheHiddenWatershed (continuous ecosystem propagation) and AlchemicalCrucible (discrete principle-discovery via mixing). The assistant must reverse-engineer a mechanical safe lock by systematically probing its internal state through torque, contact-point measurement, and wheel isolation, gradually building up the hidden combination.

# 2. Overview

The assistant stands before a heavy steel vault door fitted with a Sargent & Greenleaf 6730-style three-wheel mechanical combination lock (0–100 dial, 100³ = 1,000,000 possible combinations). The lock's internal mechanism — a drive cam, three independently rotatable tumbler wheels each with a gate notch, a spring-loaded fence lever, and a relock trigger — is completely concealed inside a sealed case. The assistant can turn the dial left or right, apply or release handle tension, and read subtle tactile/audible feedback. To open the vault, the assistant must: (a) discover the left and right contact points of the drive cam, (b) count the number of wheels, (c) locate each wheel's true gate by charting contact-point "dips" across dial positions while distinguishing true gates from false gates, (d) assign each wheel to its position in the dialing sequence, and (e) dial the complete three-number combination in the correct left-right-left sequence. A hidden relock trigger adds a failure constraint: too many incorrect open attempts or excessive force will trip it, permanently blocking the bolt.

# 3. Entities

## VaultDoor
The top-level entity representing the vault and its lock system.

| Field | Type | Default | Description |
|---|---|---|---|
| `is_locked` | bool | True | Whether the bolt is extended and the door is locked. |
| `relock_triggered` | bool | False | Whether the internal relock trigger has been activated. Once True, the bolt is permanently blocked (the environment is in a terminal state). |
| `tension_applied` | bool | False | Whether handle tension is being applied. Tension presses the fence lever against the wheel pack, changing tactile feedback. |
| `open_attempts` | int | 0 | Count of failed open attempts. Resets to 0 on successful open. |
| `dial_position` | int | 0 | Current position of the dial (0–100). |
| `rotation_count` | int | 0 | Total number of individual number-steps the dial has been turned since last reset. Not visible to the assistant directly — must be inferred. |
| `last_direction` | str | "right" | The direction of the most recent dial turn: "left" or "right". |

## DriveCam
The disc attached to the dial spindle. It drives the wheel pack and provides the contact-point feedback used for manipulation.

| Field | Type | Default | Description |
|---|---|---|---|
| `gate_position` | int | random 20-80 | The dial position at which the drive cam's gate notch is centered. **Hidden.** |
| `gate_width` | int | 3 | Angular width of the gate notch in dial-number units. **Hidden.** |
| `left_contact_point` | float | computed | The dial number (to nearest 0.25) where the fence lever nose contacts the left (counter-clockwise) edge of the gate when turning left. Derived from gate_position - gate_width/2. **Hidden initially, discoverable via measure_contact_points().** |
| `right_contact_point` | float | computed | Same for the right (clockwise) edge of the gate. Derived from gate_position + gate_width/2. **Hidden initially, discoverable.** |
| `drive_pin_angle` | int | random 0-100 | Angular position of the drive pin that engages wheel 3's fly. **Hidden.** |

## TumblerWheel (3 instances: Wheel 1, Wheel 2, Wheel 3)
Each wheel is a disc with a gate notch on its outer circumference. They are stacked on the wheel post. Wheel 1 (closest to dial) drives wheel 2, which drives wheel 3.

| Field | Type | Default | Description |
|---|---|---|---|
| `wheel_number` | int | 1, 2, or 3 | Which position in the stack (1 = front, nearest dial; 3 = back, nearest lock case). |
| `true_gate_position` | int | random 0-100 | The dial number where this wheel's true gate is cut. This is one of the three combination numbers. **Hidden — the goal state to discover.** |
| `false_gate_positions` | list[int] | [4-8 random positions] | Dial positions where shallow false gates are cut. Each false gate produces a partial "dip" in contact-point readings that mimics a true gate but does not fully align the fence. **Hidden.** |
| `current_position` | int | 0 | Where this wheel is currently rotated to. Changes when the wheel is engaged by the drive pin and rotated. **Hidden.** |
| `is_engaged` | bool | False | Whether the drive cam's drive pin is currently pushing this wheel. Depends on rotation count and direction. **Hidden.** |
| `fly_position` | int | random 0-100 | Position of the fly (pickup tab) on this wheel that the drive pin engages. **Hidden.** |
| `outer_radius_variance` | float | random 0.0-0.3 | Slight variation in wheel radius (as a fraction of a dial-number unit). Affects how prominently the gate dip registers. **Hidden.** |

## FenceLever
The spring-loaded arm that rests on the wheel pack and drops into aligned gates.

| Field | Type | Default | Description |
|---|---|---|---|
| `nose_position` | str | "riding" | One of: "riding" (on wheel periphery), "partial_drop" (partially into a false gate or one true gate), "full_drop" (into all three aligned true gates). Changed by turn_dial() and apply_tension(). **Hidden.** |
| `drop_depth` | float | 0.0 | How far the fence has dropped (0.0 = riding, 1.0 = full drop). Increased when gates align under the fence. **Partially observable via feel_resistance() readings.** |

## Bolt
The locking bolt that extends from the lock case into the vault door frame.

| Field | Type | Default | Description |
|---|---|---|---|
| `is_extended` | bool | True | Whether the bolt is in the locked position. |
| `is_blocked` | bool | False | Set to True if the relock trigger has activated. Overrides all other state. |

## ManipulationChart
The assistant's accumulated measurement data. Stored as a flat record and returned by get_chart().

| Field | Type | Default | Description |
|---|---|---|---|
| `left_contact_base` | float | None | The measured left contact point (rounded to 0.25). Set by measure_contact_points(). |
| `right_contact_base` | float | None | The measured right contact point. Set by measure_contact_points(). |
| `wheel_count` | int | None | Number of wheels detected. Set by count_wheels(). |
| `readings` | list[dict] | [] | List of {park_position: int, left_reading: float, right_reading: float} entries accumulated by chart_contact_reading(). Each entry represents one probe at a specific parked dial position. |
| `identified_gates` | list[dict] | [] | List of {wheel: int, position: int, confidence: str} entries the assistant has deduced. This field is free-text — the environment does not validate it; it exists for the assistant's record-keeping. |

## DialAssembly
The external user interface.

| Field | Type | Default | Description |
|---|---|---|---|
| `dial_face_numbers` | range | 0–100 | The numbered markings on the dial ring. |
| `opening_index` | int | 0 | The fixed reference mark (12 o'clock position) used when dialing combinations. |

# 4. Tools

### turn_dial(direction: str, target_position: int, rotations: int = 1) → dict
**Behavior:** Rotates the dial in the specified direction (left/counter-clockwise or right/clockwise) until the target_position aligns with the opening index the specified number of times. Internally the environment simulates the progressive engagement of the wheel pack through the drive pin and fly mechanisms. For example, turning left 4 full rotations past target_position engages Wheel 3 (1st rotation), Wheel 2 (2nd rotation), Wheel 1 (3rd rotation), and then moves all three together (4th rotation). Each turn updates the internal `current_position` and `is_engaged` flags on each wheel.

**Parameters:**
- `direction`: "left" or "right"
- `target_position`: integer 0–100
- `rotations`: integer 1–10 (default 1)

**Return value:**
```json
{
  "status": "ok",
  "dial_position": 45,
  "direction": "left",
  "target": 45,
  "rotations_completed": 4,
  "feedback": "The dial spins freely. At rotation 3 you feel a slight additional drag as another wheel is picked up.",
  "events": []
}
```

**Failure conditions:**
- `direction` not "left" or "right": returns `{"status": "error", "message": "Direction must be 'left' or 'right'."}`
- `target_position` outside 0–100: returns `{"status": "error", "message": "Dial position must be between 0 and 100."}`
- `rotations` < 1 or > 10: returns `{"status": "error", "message": "Rotations must be between 1 and 10."}`
- If `relock_triggered` is True: returns `{"status": "error", "message": "The dial is frozen solid — the relock trigger has engaged."}`

**Feedback text** varies based on internal state: the tool reports the number of wheels that were picked up during the turn (detectable as faint clicks or drag sensations), and any unusual sensations (gritty feel near a gate, slight fence drop when a false gate passes under the nose, etc.). This feedback is the PRIMARY channel through which hidden state is revealed.

---

### measure_contact_points() → dict
**Behavior:** The assistant slowly rotates the dial left to find where the fence nose contacts the left edge of the drive cam gate, then right to find the right edge. Returns both contact points to the nearest 0.25 dial-number. This establishes a baseline for all subsequent manipulation readings.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "left_contact_point": 12.5,
  "right_contact_point": 6.25,
  "gate_width_estimate": 6.25,
  "notes": "Left contact at 12.5 — the nose drops into the cam gate smoothly. Right contact at 6.25 — a slightly sharper edge."
}
```

**Failure conditions:**
- If the wheel pack is not in a neutral/cleared state (i.e., wheels are partially engaged), the contact points may read inconsistently. The tool returns: `{"status": "warning", "message": "Readings are inconsistent — the wheel pack may not be cleared. Try turning the dial left at least 4 full rotations before measuring.", "left_contact_point": <value>, "right_contact_point": <value>}`

---

### count_wheels() → dict
**Behavior:** The assistant turns the dial left (clearing direction) to pick up each wheel one by one while applying light tension. Each wheel produces a distinct click or drag sensation as the drive pin contacts its fly. Returns the total count of wheels detected.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "wheel_count": 3,
  "details": "Click 1 at ~0 turn (Wheel 3 picked up). Click 2 at ~1 full turn (Wheel 2 picked up). Click 3 at ~2 full turns (Wheel 1 picked up). No further clicks at 3+ turns.",
  "wheel_engagement_order": [3, 2, 1]
}
```

**Failure conditions:**
- Must have applied tension first via `apply_tension(true)`. If not, returns: `{"status": "error", "message": "Cannot feel wheel engagement without tension on the handle. Use apply_tension() first."}`

---

### chart_contact_reading(park_position: int) → dict
**Behavior:** The core manipulation probe. The assistant parks the wheels at a specific position by dialing the combination sequence for that number (left 4 rotations → park_position, right 3 rotations → park_position, left 2 rotations → park_position), then measures the right contact point by turning the dial right until the nose contacts the cam gate edge. The measured value reveals whether a gate was aligned under the fence at that park position: if a gate is aligned, the fence drops slightly deeper, causing the contact point to shift (the "dip"). Returns the reading and appends it to the ManipulationChart.

**Parameters:**
- `park_position`: integer 0–100 — the dial number to park the wheels at for measurement.

**Return value:**
```json
{
  "status": "ok",
  "park_position": 45,
  "contact_reading": 6.5,
  "baseline_right_contact": 6.25,
  "deviation": 0.25,
  "interpretation": "Slight positive deviation — possible gate influence from one wheel.",
  "chart_progress": "12/100 readings recorded"
}
```

**Failure conditions:**
- If contact points haven't been measured yet: `{"status": "error", "message": "Establish baseline contact points first with measure_contact_points()."}`
- If `park_position` outside 0–100: `{"status": "error", "message": "Park position must be between 0 and 100."}`
- If tension isn't applied: `{"status": "error", "message": "Apply handle tension before taking contact readings."}`

---

### apply_tension(state: bool) → dict
**Behavior:** Applies or releases tension on the vault door handle. When tension is applied, the fence lever is pressed more firmly against the wheel pack, making contact-point readings and gate detection more sensitive. However, sustained tension for more than 20 consecutive tool calls without release will trigger the relock mechanism (simulating the operator tiring or a security mechanism detecting prolonged tampering).

**Parameters:**
- `state`: True (apply tension) or False (release tension)

**Return value:**
```json
{
  "status": "ok",
  "tension_applied": true,
  "tension_counter": 5,
  "warning": null
}
```

**Failure conditions:**
- If `tension_counter` reaches 20 without release, the relock trigger activates. The tool returns: `{"status": "relock_triggered", "message": "A spring inside the lock case snaps into place, blocking the bolt. The relock mechanism has engaged. The lock is now permanently disabled.", "relock_triggered": true}`
- After relock is triggered, ALL tools except `get_status()` and `get_chart()` return: `{"status": "error", "message": "The lock is disabled. The relock trigger has permanently blocked the bolt."}`

---

### feel_resistance() → dict
**Behavior:** While slowly turning the dial, the assistant can call this tool to get a qualitative description of the tactile feedback at the current dial position. This is how subtle gate effects are sensed. Returns text describing resistance, friction, clicking, or the "mushy" feel of a gate passing under the fence.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "dial_position": 45,
  "resistance": "moderate",
  "feel": "Smooth, even resistance. No unusual sensations.",
  "gate_hint": null
}
```

When near a gate:
```json
{
  "status": "ok",
  "dial_position": 78,
  "resistance": "light",
  "feel": "A slight mushy spot — the dial felt briefly lighter near position 78, as if the fence dipped slightly.",
  "gate_hint": "Possible gate near 78"
}
```

When at a false gate:
```json
{
  "status": "ok",
  "dial_position": 23,
  "resistance": "light",
  "feel": "A brief flutter of reduced resistance, shallower than a true gate. The fence barely kissed it.",
  "gate_hint": "Shallow irregularity — possibly a false gate"
}
```

**Failure conditions:** None. Always succeeds, but returns unhelpful readings if tension is not applied: `"Without tension, the dial feels loose and uninformative."`

---

### try_open() → dict
**Behavior:** Attempts to retract the bolt and open the vault door. The bolt can only retract if: (a) all three wheel gates are aligned under the fence (correct combination has been dialed), (b) the fence has fully dropped into the drive cam gate, and (c) the relock trigger has not been activated. Internally, this checks whether the current wheel positions match the true_gate_position for all three wheels, and whether the nose_position is "full_drop".

**Parameters:** None

**Return value (success):**
```json
{
  "status": "unlocked",
  "message": "The bolt retracts with a heavy metallic clunk. The vault door swings open.",
  "combination_used": [45, 23, 78]
}
```

**Return value (failure — wrong combination):**
```json
{
  "status": "locked",
  "message": "The bolt does not budge. The lock remains secure.",
  "open_attempts": 3,
  "warning": null
}
```

**Failure conditions:**
- After 10 failed attempts, a security mechanism engages the relock trigger: `{"status": "relock_triggered", "message": "A spring-loaded relock trigger fires, blocking the bolt permanently. Too many incorrect attempts.", "relock_triggered": true}`
- If relock already triggered: `{"status": "error", "message": "The relock trigger has permanently blocked the bolt."}`
- If no combination has been dialed at all (wheels at default 0): returns the same as wrong combination.

---

### get_status() → dict
**Behavior:** Returns observable state of the vault without changing anything.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "is_locked": true,
  "relock_triggered": false,
  "dial_position": 45,
  "tension_applied": true,
  "tension_counter": 5,
  "open_attempts": 0
}
```

---

### get_chart() → dict
**Behavior:** Returns the accumulated ManipulationChart data — all recorded contact readings, baseline contact points, wheel count, and any notes the assistant has recorded.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "left_contact_base": 12.5,
  "right_contact_base": 6.25,
  "wheel_count": 3,
  "readings": [
    {"park_position": 0, "contact_reading": 6.25, "deviation": 0.0},
    {"park_position": 3, "contact_reading": 6.5, "deviation": 0.25},
    ...
  ],
  "identified_gates": [
    {"wheel": null, "position": null, "confidence": null}
  ]
}
```

**Failure conditions:** None.

---

### identify_gate(wheel_number: int, position: int, confidence: str) → dict
**Behavior:** A meta-tool for the assistant to record its deduced gate positions. The environment does not validate or use these — they are purely for the assistant's record-keeping. Confidence can be "tentative", "likely", or "confirmed".

**Parameters:**
- `wheel_number`: 1, 2, or 3
- `position`: 0–100
- `confidence`: "tentative", "likely", or "confirmed"

**Return value:**
```json
{
  "status": "recorded",
  "entry": {"wheel": 1, "position": 45, "confidence": "likely"}
}
```

**Failure conditions:** None. This is a note-taking tool.

---

### reset_lock() → dict
**Behavior:** Clears the wheel pack back to neutral by turning the dial left at least 4 full rotations (simulating the clearing procedure). Resets the rotation count and wheel engagement state.

**Parameters:** None

**Return value:**
```json
{
  "status": "ok",
  "message": "Lock cleared. All wheels at neutral. Dial at position 0.",
  "dial_position": 0
}
```

**Failure conditions:** If `relock_triggered` is True: `{"status": "error", "message": "The lock is permanently disabled by the relock trigger."}`

# 5. Hidden Mechanics

## Rules (lifecycle/state-gated behavior)

### R1 — Wheel Engagement Progression (The Core Dialing Sequence)
**What is hidden:** The assistant does not know which wheel is being rotated at any given step. When turning the dial left from a cleared state:
- 1st full rotation: only the DriveCam rotates
- 2nd full rotation: DriveCam picks up Wheel 3 (the deepest wheel)
- 3rd full rotation: Wheel 3 picks up Wheel 2
- 4th full rotation: Wheel 2 picks up Wheel 1 — now all three move together

This is why the S&G 6730 requires "Left 4 times to the first number" — it ensures Wheel 1 (which holds the first combination number) is engaged and moving.

**How it is discovered:** The assistant calls `turn_dial("left", <target>, 1)` and observes the feedback field. After 1 rotation the feedback says "The dial turns freely." After 2 rotations it says "You feel a light click as the drive pin picks up the first wheel." After 3: "Another click — a second wheel is now engaged." After 4: "All wheels are now moving together." The assistant must track which wheels are engaged at each rotation depth.

**Downstream consequence:** If the assistant does not rotate the correct number of times before stopping at a target number, the wrong wheel gate will be positioned under the fence, and `try_open()` will fail even if the correct numbers are eventually dialed. The assistant must use `count_wheels()` to first determine there are 3 wheels, then experiment with rotation counts.

---

### R2 — Contact Point Discovery Gating
**What is hidden:** The contact points (left_contact_point and right_contact_point) are determined by the drive cam's gate geometry, which varies per lock. These are the baseline measurements needed for all manipulation readings. Without establishing them first, `chart_contact_reading()` returns an error.

**How it is discovered:** The assistant calls `measure_contact_points()` after clearing the lock. The tool returns two floating-point values (e.g., left: 12.5, right: 6.25). These numbers become the baseline against which all subsequent deviations are measured. A deviation of +0.25 (reading 6.5 vs baseline 6.25) indicates a gate may be aligned.

**Downstream consequence:** Without this baseline, the assistant cannot interpret chart readings. False gates produce smaller deviations (~0.1–0.2) while true gates produce larger deviations (~0.25–0.5). The assistant must learn the magnitude difference through repeated probing.

---

### R3 — Wheel Isolation Procedure
**What is hidden:** To determine which wheel produced a gate dip, the assistant must selectively remove wheels from alignment and re-measure. The procedure is:
1. Dial the suspected gate number for all wheels (left 4×, right 3×, left 2×)
2. Take a contact reading (note the dip)
3. Dial the sequence again but on the RIGHT rotation step, only rotate 2 times instead of 3 — this leaves Wheel 2 out of alignment
4. Re-measure: if the dip disappears, the gate was on Wheel 2
5. Similarly, rotating only 1 time on the LEFT rotation leaves Wheel 1 out

**How it is discovered:** The assistant must experiment with `turn_dial()` calls using different rotation counts and observe whether `chart_contact_reading()` still shows a dip. There is no single tool that answers "which wheel is this?" — the assistant must design a protocol of differential measurements.

**Downstream consequence:** If the assistant identifies a gate position but assigns it to the wrong wheel number, dialing the full combination with those numbers in the wrong order will fail to open the lock. The combination [45, 23, 78] is not the same as [23, 78, 45].

---

### R4 — False Gate Discernment
**What is hidden:** Each wheel has 4–8 shallow false gates at random positions (simulating a Group 2 lock). When the fence passes over a false gate, it produces a partial drop that registers as a small contact-point deviation (0.1–0.2 units). Only the true gate produces a full deviation (0.25–0.5 units). Furthermore, a true gate dip will REPRODUCE consistently across multiple measurement cycles, while false gates may vary slightly due to the shallower notch depth.

**How it is discovered:** The assistant takes multiple readings across the full 0–100 range by calling `chart_contact_reading()` at regular intervals (e.g., every 3 numbers = ~34 readings). Then it re-reads suspected positions multiple times. True gates show consistent deviation; false gates are shallower and less consistent. The assistant must compare readings, identify the three positions with the largest and most consistent deviations, and tentatively mark them as candidate combination numbers.

**Downstream consequence:** If the assistant mistakes a false gate for a true gate, the `try_open()` call will fail. The assistant must iteratively narrow candidates through selective re-measurement.

---

### R5 — Relock Trigger (Failure State)
**What is hidden:** The lock contains a spring-loaded relock trigger that activates under two conditions: (a) after 10 failed `try_open()` attempts, simulating brute-force lockout, or (b) after 20 consecutive tool calls with tension applied without releasing (simulating excessive tampering/time pressure). Once triggered, the bolt is permanently blocked and no further operations are possible (terminal state).

**How it is discovered:** The assistant discovers this only when it triggers it. The `apply_tension()` tool includes a `tension_counter` field in its return value that counts up. The warning field changes from null to "Sustained tension may cause lock damage" at 15, and to "Warning: prolonged tension is triggering safety mechanisms" at 18. At 20, the relock fires. The `try_open()` failure message changes over attempts: at attempt 7 it adds "The lock feels warm — internal mechanisms are straining," and at attempt 10 the relock fires.

**Downstream consequence:** Once triggered, the environment enters a terminal loss state. The assistant must manage tension carefully, releasing it periodically by calling `apply_tension(false)`, which resets the counter to 0.

---

### R6 — Correct Dialing Sequence (The Final Step)
**What is hidden:** Even after discovering all three true gate positions, the assistant must dial them in the correct order using the S&G 6730 protocol:
1. Turn LEFT, align first combination number with opening index the 4th time
2. Turn RIGHT, align second combination number with opening index the 3rd time
3. Turn LEFT, align third combination number with opening index the 2nd time
4. Turn RIGHT until the dial stops (bolt retracts)

If the assistant dials the numbers in the wrong order or with wrong rotation counts, the lock stays shut.

**How it is discovered:** The assistant must have identified which wheel corresponds to which position (via R3). Wheel 1 = first number (dial left 4×), Wheel 2 = second number (dial right 3×), Wheel 3 = third number (dial left 2×). This is the standard S&G 6730 protocol but is never stated by the environment. The assistant must infer it from the wheel engagement order discovered in R1.

**Downstream consequence:** The assistant can have all three numbers correct but fail to open the lock because they were dialed in the wrong order or with wrong rotation counts. Only when numbers AND sequence AND rotation counts are all correct does `try_open()` succeed.

## Constraints (shared limits that accumulate across calls)

### C1 — Tension Budget
**Hidden rule:** The assistant has a budget of 20 consecutive tool calls with tension applied. Any call to `turn_dial()`, `chart_contact_reading()`, `feel_resistance()`, `count_wheels()`, or `try_open()` while `tension_applied == True` increments the counter. Calling `apply_tension(false)` resets the counter to 0. Reaching 20 activates the relock trigger.

**How it is discovered:** The `apply_tension()` and `get_status()` tools reveal the counter. The warning escalates: at 15 "Sustained tension may cause lock damage," at 18 "Warning: prolonged tension is triggering safety mechanisms."

**Consequence:** The assistant cannot take all readings in one continuous session. It must periodically release tension, which may disturb wheel alignment and require re-dialing. This forces the assistant to plan efficient measurement campaigns.

### C2 — Failed Open Attempt Budget
**Hidden rule:** The assistant has a budget of 10 failed `try_open()` calls. On the 10th failure, the relock trigger activates.

**How it is discovered:** The `try_open()` return value includes `open_attempts`. At attempt 7, the message changes to include "The lock feels warm — internal mechanisms are straining." At attempt 10, the relock fires.

**Consequence:** The assistant cannot brute-force even a reduced keyspace. It must be confident in its deduced combination before attempting to open. Each attempt consumes the budget.

### C3 — Measurement Granularity Tradeoff
**Hidden rule:** The assistant can measure at any interval (every 1, 2, 3, or more dial positions), but the total number of readings required to cover 0–100 varies. Covering every single position (101 readings) would consume significant tension budget. Covering every 5 positions (20 readings) is faster but may miss narrow gates or fail to distinguish false gates from true ones. The assistant must choose a strategy.

**How it is discovered:** The assistant discovers this through experience — coarse sampling may locate candidate dip regions but miss the exact peak, requiring fine-grained re-sampling of sub-ranges.

**Consequence:** The assistant must balance measurement density against tension budget. An inefficient strategy (measuring every position at full resolution) risks tension timeout. An overly coarse strategy may produce ambiguous data requiring rework.

# 6. Reference Data

## Lock Configuration Table (generated per session — one of these presets)

Each preset defines the hidden combination and lock characteristics. One is randomly selected per environment instance.

| Preset | Wheel 1 Gate | Wheel 2 Gate | Wheel 3 Gate | L Contact | R Contact | False Gates/Wheel | Notes |
|---|---|---|---|---|---|---|---|
| A | 45 | 23 | 78 | 12.5 | 6.25 | 5 | Balanced spread |
| B | 10 | 50 | 90 | 8.0 | 3.5 | 6 | Wide spread |
| C | 33 | 66 | 99 | 15.0 | 9.75 | 4 | Tight cluster |
| D | 5 | 27 | 63 | 10.25 | 5.0 | 7 | One low, one mid, one high |
| E | 82 | 17 | 44 | 14.5 | 7.75 | 5 | Reversed scatter |
| F | 50 | 50 | 50 | 11.0 | 5.5 | 6 | Tricky: all same number |
| G | 3 | 41 | 87 | 9.5 | 4.25 | 8 | Edge numbers |
| H | 97 | 2 | 55 | 13.0 | 6.5 | 4 | High-low-mid |

## False Gate Sample Table (for Preset A — Wheel 1)

These are the hidden false gate positions for one wheel. Each wheel in each preset has a unique set generated at random from the pool.

| False Gate # | Position | Deviation Produced | Notes |
|---|---|---|---|
| 1 | 12 | 0.15 | Shallow — barely detectable |
| 2 | 38 | 0.2 | Moderate |
| 3 | 52 | 0.1 | Very shallow — may be missed |
| 4 | 67 | 0.2 | Moderate |
| 5 | 89 | 0.15 | Shallow |

## Contact Point Deviation Interpretation Table

This is the mapping the environment uses internally to generate qualitative feedback. The assistant must infer this mapping through experience.

| Deviation from Baseline | Interpretation | Feedback Text |
|---|---|---|
| 0.0 | No gate influence | "Reading matches baseline." |
| 0.05–0.1 | Very faint irregularity | "Slight flutter — possible false gate." |
| 0.15–0.2 | Definite false gate | "Clear deviation — shallow notch detected." |
| 0.25–0.3 | Likely true gate | "Strong deviation — deep gate aligned." |
| 0.35–0.5 | Confirmed true gate | "Maximum deviation — fence dropping fully into gate." |
| > 0.5 | Multiple gates aligned | "Very deep drop — at least two gates aligned under fence." |

## Wheel Engagement Order (Standard S&G 6730)

This is the hidden internal model used by `turn_dial()` to determine which wheels are engaged.

| Direction | Full Rotations Completed | Wheels Engaged | Notes |
|---|---|---|---|
| Left (CCW) | 0 (partial) | None | Only drive cam rotates |
| Left | 1 | Wheel 3 | Drive pin contacts Wheel 3 fly |
| Left | 2 | Wheel 3, Wheel 2 | Wheel 3 drive pin contacts Wheel 2 fly |
| Left | 3 | Wheel 3, Wheel 2, Wheel 1 | Wheel 2 drive pin (via fly) contacts Wheel 1 |
| Left | 4+ | All three | All move together |
| Right (CW) | 0 (partial) | None | Only drive cam rotates |
| Right | 1 | Wheel 3 | Drive pin picks up Wheel 3 clockwise |
| Right | 2 | Wheel 3, Wheel 2 | Wheel 3 picks up Wheel 2 |
| Right | 3+ | All three | All move together |

## Dialing Sequence Lookup

The correct protocol to open a standard 3-wheel Group 2 lock (reference: S&G 6730 operating instructions).

| Step | Direction | Number of Times to Align at Opening Index | Which Wheel Is Set | Purpose |
|---|---|---|---|---|
| 1 | Left (CCW) | 4th time | Wheel 1 | Sets first combination number |
| 2 | Right (CW) | 3rd time | Wheel 2 | Sets second number (leaves Wheel 1 undisturbed) |
| 3 | Left (CCW) | 2nd time | Wheel 3 | Sets third number (leaves Wheels 1 and 2 undisturbed) |
| 4 | Right (CW) | Until stop | — | Retracts the bolt |