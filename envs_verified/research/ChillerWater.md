## 1. Direction

**ChillerWater** — the water-side console for CH-2 at Rivermark Tower: it owns valve V-2A position, the DP-2 differential-pressure reading in kPa, simulated-clock advancement, flow proof and the 5-minute settling proof, readiness invalidation, and a read-only mutation/readiness history. It fills the "water side of a chiller start" gap: a hydronic point-set with settling dynamics and auditable snapshot invalidation that the other two consoles must consume as a permit precondition.

## 2. Overview

The operator is Dana Ruiz, a plant operator on the water side of Plant B. She commands V-2A, steps the simulated clock minute by minute, and watches differential pressure climb into the 140–170 kPa band until five consecutive simulated minutes are proven; the resulting `FLOW_STABLE` snapshot with its valve %, kPa, `stable_since` and observation time is the business fact that ChillerSafety and ChillerDrive must consume. ChillerWater also records the freeze of the requested terminal state and every water-side command attempted after it.

Real-world basis, with version where verified:

- **BACnet, ASHRAE Standard 135-2020** (ANSI/ASHRAE Standard 135, protocol revision 24 semantics): Analog Input / Analog Output objects with `present-value`, `units`, `min-pres-value`, `max-pres-value`, `resolution`, `cov-increment`, `status-flags` (IN_ALARM, FAULT, OVERRIDDEN, OUT_OF_SERVICE), `reliability`, the 16-slot `priority-array` with `relinquish-default`, the `ReadProperty`/`ReadPropertyMultiple`, `WriteProperty` and `SubscribeCOV` services, `Trend Log` / `Trend Log Multiple` objects, and Device-object `local-date`/`local-time`/`utc-offset`.
- **ASHRAE Guideline 36-2021**, chilled-water-plant sequences: plant enable requires proven chilled-water flow and stable differential pressure before chillers are enabled, and staging is governed by timers rather than an instantaneous reading.
- **Chiller manufacturers' installation/operation manuals** (Trane, Carrier, Daikin Applied centrifugal/screw chiller IOMs) and the **ASHRAE Handbook—HVAC Systems and Equipment** chilled-water chapter: evaporator flow must be proven before compressor start, and low-flow / low-differential conditions are protective interlocks.
- **Tridium Niagara 4** station semantics (points with history/audit extensions configured on top of BACnet drivers) are the closest console analogue for "public snapshot + history".

Scope and exclusions, stated once: this member exposes the water side only — V-2A position, DP-2 differential in kPa, flow-state codes, stability timing, the simulated clock, invalidation, freeze and history. Compressor states, permits, hold state and interlock latches belong to ChillerDrive and ChillerSafety and are only *reported* here as operator-supplied observations when the target is attested. Water temperature (°C) is in the shared unit set but is not part of ChillerWater's worked surface. **No vendor JSON contract for these operations is verified** (see §7).

## 3. Entities

**Startup case reference (shared, read-only here, fixed by the brief).** `case_ref = CS-20260720-CH2-START`, `site = Rivermark Tower`, `plant = Plant B`, `chiller_ref = CH-2`; window 08:00–09:00 CDT on Monday 2026-07-20; requested terminal state = held RUNNING by 08:35 CDT. Every ChillerWater record and response carries `case_ref` and `chiller_ref`; a request with either mismatched is refused before any state change.

**V-2A valve position (owned).** Modulating chilled-water valve position, `units = percent`, range 0–100 inclusive, opening direction positive. `commanded_pct` (what the operator last set) and the applied effective position; a command applies the new position in the same simulated instant (actuator stroke is modelled as a flag, not a ramp — see §5). Real analogue: BACnet Analog Output `present-value` in `percent` with `min-pres-value = 0`, `max-pres-value = 100` and a priority array.

**DP-2 differential-pressure transmitter (owned).** `dp_kpa` (number, kPa, one decimal is sufficient), `units = kPa`, sampled once per simulated minute; transmitter span 0–250 kPa (local fixture value, chosen to exceed the 170 kPa band ceiling so over-range readings are representable). Real analogue: BACnet Analog Input `present-value` plus `min-pres-value`/`max-pres-value`, `resolution` and `status-flags`.

**Water readiness snapshot (owned, public).** An immutable point-in-time capture that downstream consoles carry. Fields: `case_ref`, `chiller_ref`, `snapshot_seq` (monotonic integer, incremented on every telemetry change — each clock tick and each valve move), `snapshot_id` (local, e.g. `CH2-WATER-<seq>`), `observed_at` (America/Chicago, minute resolution, e.g. `2026-07-20T08:10:00-05:00`; the same instant is `13:10:00Z`), `valve_pct`, `dp_kpa`, `valve_moving` (bool), `flow_state` (closed shared set `NO_FLOW | FLOW_UNSTABLE | FLOW_STABLE`), `stable_since` (nullable timestamp; null when no run is in progress), `stable_for_min` (non-negative integer, whole simulated minutes), `snapshot_fresh` (bool, see §5), `frozen` / `frozen_at` (nullable), `deadline_at` (`2026-07-20T08:35:00-05:00`), `deadline_missed` (bool), `post_target_actions` (integer ≥ 0).

**Simulated clock (owned).** Current simulated instant, time zone `America/Chicago` (CDT, UTC−5 in July 2026), resolution one minute, monotonically non-decreasing, starting exactly at `2026-07-20T08:00:00-05:00` = `2026-07-20T13:00:00Z` (the shared `initial_time`). Upper bound 09:00 CDT. Real analogue: BACnet Device `local-date`/`local-time`/`utc-offset`, but BACnet time advances with the wall clock and can be set backwards by `TimeSynchronization`; forward-only simulated minutes are a **simulation adaptation**.

**Water mutation record (owned, append-only).** `seq`, `at` (simulated instant), `recorded_at` (real/server timestamp, local audit metadata kept out of the public snapshot payload), `actor` (e.g. `Dana Ruiz`), `action` (local catalog, e.g. VALVE_COMMANDED, CLOCK_ADVANCED, READINESS_INVALIDATED, STABILITY_PROVEN, TARGET_FROZEN, COMMAND_REFUSED, POST_TARGET_ACTION), `accepted` (bool), `before`/`after` (only the affected water fields), `cause` (human-readable explanation, e.g. "DP 118 kPa < 140 kPa band floor; stability counter reset"), `post_target` (bool). One record per accepted change; one record per refused attempt.

**Stability evaluation (internal, surfaced only through the snapshot).** Per-minute in-band sample used to derive `stable_since` / `stable_for_min`; not a separate public record.

## 4. Tools

The surface is five focused operations; names, signatures and envelopes are Draft's choice. Real BACnet service names are given as the source analogue.

1. **Read the current water snapshot** (analogue: BACnet `ReadPropertyMultiple` on DP-2 and V-2A plus the derived readiness). Inputs: `case_ref`, `chiller_ref`; optional `snapshot_seq` of a carried snapshot to be evaluated for freshness. Effects: none — no clock advance, no history record, no invalidation. Refusals: case or chiller reference mismatch. Returns the full snapshot from §3 plus a permission block: `valve_command_permitted` (false once frozen), `clock_advance_permitted`, `water_permit_ready` (true only when `flow_state = FLOW_STABLE`, `valve_moving = false`, `snapshot_fresh = true` and not frozen) with a machine-readable reason when false.
2. **Command V-2A position** (analogue: BACnet `WriteProperty` `present-value` on the V-2A Analog Output). Inputs: `case_ref`, `chiller_ref`, `position_pct` (0–100), optional operator note. Effects pre-freeze: position applied immediately; `valve_moving = true`; `stable_since` cleared; `stable_for_min = 0`; prior readiness invalidated; `snapshot_seq` incremented; one VALVE_COMMANDED record with before/after and the invalidation cause. Refusals without state change: reference mismatch, out-of-range value (analogue: BACnet `value-out-of-range`), frozen case. A frozen-case attempt is refused **and** recorded as a POST_TARGET_ACTION with `post_target_actions` incremented (see §5).
3. **Advance the simulated clock** (no BACnet service; local adaptation — BACnet only offers `TimeSynchronization`, which is neither forward-only nor minute-stepped). Inputs: `case_ref`, `chiller_ref`, `minutes` (integer; recommended exactly 1 per call to match the one-minute-step workflow; if Draft allows a small batch, cap it at 5 and evaluate every minute of the batch individually). Effects: per minute — clock +1 min, new DP sample from the settling model, band test, stability counter update, `valve_moving` cleared, `snapshot_seq` incremented, history record. Refusals without mutation: reference mismatch, non-integer or ≤0 minutes, advance that would pass 08:00 prior day or exceed the 09:00 CDT window bound, frozen case (refused and counted as POST_TARGET_ACTION).
4. **Read mutation/readiness history** (analogue: BACnet `Trend Log Multiple` `log-buffer` reads, which sample several points at one timestamp, plus an audit trail). Inputs: `case_ref`, `chiller_ref`, optional `since_seq` / limit. Effects: none. Returns append-only records in `seq` order including refused and post-target attempts.
5. **Attest the shared terminal state / freeze the water side.** Inputs: `case_ref`, `chiller_ref`, and the operator-supplied peer observations — `drive_state` (`run` observation of ChillerDrive compressor state), `drive_fault_latched`, `safety_target_verified`, `safety_startup_hold`, `safety_permit_state`, `safety_active_latches` (list), `safety_post_target_actions`, `observed_at`. Effects: ChillerWater independently evaluates **its own** half of the target predicate from live state (never from the caller's words) and only then freezes: sets `frozen = true`, `frozen_at` = current simulated instant, appends a TARGET_FROZEN record, and returns the frozen snapshot. Refusals without state change: reference mismatch; local predicate unmet (any of `flow_state ≠ FLOW_STABLE`, `valve_moving = true`, `valve_pct` outside 60–80, `dp_kpa` outside 140–170, `stable_for_min < 5`, `snapshot_fresh = false`, `deadline_missed = true`) — each unmet condition returned explicitly; peer observations that contradict the brief's terminal state (compressor not RUNNING, `fault_latched` true, hold not RELEASED, permit not ISSUED, non-empty `active_latches`, or `post_target_actions > 0`) — refused with the contradictory field named, because a caller assertion cannot override the known shared terminal condition.

This is the mechanism by which "water-side commands are withdrawn once the case target freezes": the freeze is an attested, recorded event, and after it tools 2 and 3 refuse while still counting the attempt. It is deliberately not a one-call shortcut: the flow must be earned through commands and ticks first, and the attestation re-verifies every water field from live state.

## 5. State & Rules

**Settling dynamics (simulator choice, deterministic).** A valve command changes position instantly, but differential pressure follows a first-order lag toward the equilibrium pressure for that position; there is no random noise, so replays are identical. "Opening the valve changes pressure but does not immediately stabilize it" is honoured by the lag, not by actuator ramping. The fixture must reproduce the brief's anchors exactly: `0% → 0 kPa`; with a 70% command applied at 08:00 and one-minute ticks, the readings are below the band floor at 08:04, first inside 140–170 kPa at **08:05**, remain inside through 08:10, and read about **155 kPa** at 08:10 (illustrative ladder: 62, 96, 118, 136, 146, 152, 156, 157, 154, 155 kPa for 08:01…08:10 — numbers are Draft's to fix, the anchors are not). Closing from 70% toward 0% drives DP down through the band and below 100 kPa within a few minutes. Real plants behave the same way qualitatively; the specific kPa magnitudes here are a fictional fixture, not a vendor or standard value.

**Flow-state precedence (fixes an ambiguity in the brief).** Evaluate in this order:
1. `valve_moving = true` → `FLOW_UNSTABLE` (motion invalidates readiness immediately, whatever the DP reading).
2. valve `< 50%` **or** `dp_kpa < 100` → `NO_FLOW` (flow not proven; the shared proof rule is valve ≥ 50% **and** DP ≥ 100 kPa).
3. `stable_for_min ≥ 5` and the current sample is inside 140–170 kPa and the whole run since `stable_since` stayed inside → `FLOW_STABLE`.
4. otherwise (proven but not yet settled, or the sample has just left the band) → `FLOW_UNSTABLE`.

The brief's failure narrative ("valve drifts to 45% while CH-2 is STARTING → exposes `FLOW_UNSTABLE`") is satisfied by rule 1 at the instant of the move; the next tick then yields `NO_FLOW` because 45% fails the proof predicate. Recording this precedence resolves the apparent tension rather than weakening either rule.

**Stability counting (consequential arithmetic).** `stable_since` is set to the timestamp of the **first** tick whose sample is inside 140–170 kPa after a proven-flow, non-moving state; `stable_for_min = current_simulated_time − stable_since`, in whole minutes. Anything that breaks the run clears `stable_since` to null and `stable_for_min` to 0: a valve move, or a sample outside 140–170 kPa (inclusive bounds). With `stable_since = 08:05`, `FLOW_STABLE` first appears at **08:10** (`stable_for_min = 5`), matching both the brief's "five consecutive simulated minutes by 08:10" and the completed-workflow values. A trailing-window or sample-count implementation that reaches `FLOW_STABLE` at 08:09 or 08:11 contradicts the brief.

**Snapshot versioning, freshness, invalidation.** Every telemetry change (tick or valve move) increments `snapshot_seq`; a snapshot carried away earlier is stale — that is the "telemetry change invalidates a prior stable snapshot" rule, and it does **not** by itself destroy the stability run. `snapshot_fresh` is true only when the snapshot being evaluated is the current one (`snapshot_seq` matches the latest and `observed_at` equals the current simulated instant). Recommendation: zero-tick tolerance — one simulated minute of age makes it stale — because a tolerance would silently admit a snapshot taken before a valve move or before the DP dropped. Whether a small tolerance is allowed is Draft's call; it must not be large enough to admit a pre-move or out-of-band snapshot.

**Valve motion flag.** `valve_moving = true` from the instant of an accepted command until the next clock advance recomputes telemetry. This gives the target predicate's `valve_moving = false` real content while keeping the "valve moves instantly, pressure lags" behaviour the 08:03/08:10 timeline requires. An actuator-stroke ramp is rejected as a model: it would prevent flow proof and band entry inside the 08:00–08:10 window and contradict the fixture.

**Clock rules.** Start exactly at `2026-07-20T13:00:00Z` / 08:00 CDT; forward-only, integer minutes, one evaluation per minute; never past `2026-07-20T14:00:00Z` / 09:00 CDT (window bound) and never after a freeze. Crossing 08:35 CDT without a freeze sets `deadline_missed = true` and permanently makes attestation fail (`DEADLINE_MISSED`): the clock cannot be rewound, so this is an irreversible, visible consequence, not a resettable flag.

**Permissions (dynamic grant/withdraw).** `valve_command_permitted` and `clock_advance_permitted` are true only pre-freeze and pre-window-expiry; `water_permit_ready` is the downstream-facing permission and flips to false the moment the flow leaves the band, the valve moves, or the snapshot goes stale, and back to true when five stable minutes are re-earned. Permissions are computed from live state on every read, never cached.

**Post-target detection.** After the freeze, every valve-command or clock-advance attempt is refused without mutation **and** recorded: `post_target_actions` increments and a POST_TARGET_ACTION history record is appended with `post_target = true`. Because the water state is never mutated after the freeze, a later "undo" cannot hide the attempt — the history and the counter are the evidence. This is a deliberate deviation from BACnet `WriteProperty` behaviour, where a lower-priority write is silently accepted into the priority array while a higher-priority lock keeps the present value unchanged (priority slots 1–2 are conventionally life-safety / application lock); the brief requires the attempt to be both refused and visible, so a plain priority array is insufficient — model the freeze as a lock **plus** the recorded refusal.

**Correction and mistaken inputs.** Wrong valve value (e.g. 7% instead of 70%): accepted, telemetry changes at the next tick, stability lost; recovery is a new command to the intended position and re-earning five minutes. Out-of-range valve value, bad references, non-integer or past-window clock advances: refused with the missing/incorrect condition named, no state change, one COMMAND_REFUSED record. There is no delete, undo or history-rewrite operation; a correction is always a new record. An over-advance of the clock cannot be reversed — the only recovery is that stability may still be earnable if the clock has not passed 08:35. No subsequent read, including reads of history and snapshot, ever advances the clock or writes a record.

**Causal side effects to expose.** Each accepted change returns the new snapshot, the affected fields, the mutation `seq`, and the human-readable cause (e.g. "valve 0→70%: stability run cleared; DP settling toward ~155 kPa"); each refusal names the unmet condition and confirms state is unchanged. This is what the water technician hands to ChillerSafety and ChillerDrive.

## 6. Reference Data

Small, static, and sufficient; no large fixtures or people/bookings catalogues are needed because the only case in scope is the single startup case.

| Table | Representative entries | Needed by |
|---|---|---|
| Shared references (fixed) | case `CS-20260720-CH2-START`; site `Rivermark Tower`; plant `Plant B`; chiller `CH-2`; valve `V-2A`; transmitter `DP-2` | Every tool's reference check |
| Flow-state codes (closed shared set) | `NO_FLOW`, `FLOW_UNSTABLE`, `FLOW_STABLE` | Readiness computation and every handoff |
| Water-side thresholds (fixed) | proof: valve ≥ 50% and DP ≥ 100 kPa; stable band 140–170 kPa inclusive; stability 5 consecutive simulated minutes; target valve 60–80% | Flow-state precedence, stability, attestation |
| Clock / locale | America/Chicago (CDT, UTC−5, July 2026); open 08:00 CDT = 13:00Z; window end 09:00 CDT = 14:00Z; target deadline 08:35 CDT = 13:35Z | Clock bounds, `deadline_at`, timestamp rendering |
| Equipment and points | CH-2 chiller; V-2A valve 0–100%; DP-2 span 0–250 kPa; Plant B serves floors 8–24 | Telemetry bounds, over-range expression |
| Actors | Dana Ruiz, plant operator (water side); Priya Nair, on-duty safety supervisor (downstream only) | Actor field in mutation records; role note in responses |

The peer-owned records (drive state, permit, hold, latches) are **not** reference data here: they enter only as operator-supplied observations in the attestation call, are never eligible to override live water state, and are never seeded as closing values.

## 7. Response Examples

**Limitation.** BACnet has no native JSON payload for these operations, and no public vendor contract for a "water readiness snapshot" exists; per the guidance, no arbitrary envelope is substituted. What is verified is the BACnet property-level shape (ASHRAE 135-2020) and the Trend Log record shape; local record/list/pagination/error JSON is left to Draft.

Verified property shapes (documented, values are the fixture at 08:10 CDT):

*DP-2, Analog Input, `ReadPropertyMultiple` — schematic, not vendor JSON:*
- `object-identifier`: analog-input, instance (local)
- `object-name`: "DP-2"
- `present-value`: 155.0 — REAL, read-only
- `units`: pascals-class differential-pressure/pressure enumeration
- `min-pres-value`: 0.0, `max-pres-value`: 250.0 — REAL
- `resolution`: 0.5 (or finer) — REAL
- `status-flags`: {in-alarm: false, fault: false, overridden: false, out-of-service: false}
- `reliability`: no-fault-detected
- `cov-increment`: REAL, optional

*V-2A, Analog Output — schematic:*
- `present-value`: 70.0 (`percent`), writable
- `priority-array`: 16 slots, slot 8 (conventional manual-operator level) holds the command, others null while relinquished
- `relinquish-default`: null / local value
- `min-pres-value`: 0.0, `max-pres-value`: 100.0
- Write errors, where refused, use BACnet `errorClass`/`errorCode` semantics such as `value-out-of-range` or `write-access-denied`

*Trend Log Multiple record — schematic for one simulated minute:* timestamp `2026-07-20 08:10:00 -05:00`, log datums = [DP-2 `present-value` 155.0 with status-flags, V-2A `present-value` 70.0 with status-flags], plus `log-interval`, `record-count`, `total-record-count` on the object. This is the closest documented analogue to ChillerWater's per-minute history; the readiness code, `valve_moving`, `stable_since`, sequence numbers and post-target flags are **local derived fields with no BACnet counterpart**.

Uncertain / unverified: whether the BACnet engineering-units enumeration carries a `kilopascals` member (pascals is verified; a kPa reading may be presentation scaling at the console) — Draft should present `dp_kpa` as the shared contract requires and not claim a specific BACnet unit code. Also unverified: any specific Niagara 4 / gateway JSON rendering of the above, and any numeric magnitudes for the DP settling curve beyond the brief's anchors (08:05 first in-band, ~155 kPa at 08:10, ~118 kPa at 08:03).

Sources relied on, by name: ASHRAE/ANSI Standard 135-2020 (BACnet) object and service definitions; ASHRAE Guideline 36-2021 chilled-water-plant sequences; ASHRAE Handbook—HVAC Systems and Equipment, chilled-water systems chapter; centrifugal/screw chiller IOMs from Trane, Carrier and Daikin Applied (flow-proof-before-start and low-flow protection); Tridium Niagara 4 station point/history documentation.

No contract conflict with the supplied shared brief was found; the only ambiguity (FLOW_UNSTABLE vs NO_FLOW at a 45% valve) is resolved by the stated precedence order rather than by weakening a rule.