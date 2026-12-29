## 1. Direction

**PortFlight** — remote pilot in command Callum Reyes's flight-control state machine and dock-readiness case file for DOCK-B2 / UAV-07 / PREP-2026-0720-B2: it mirrors three upstream evidence references in a fixed order, applies the unlock, and answers SATISFIED/NOT_SATISFIED for a READY **or** LOCKED target with an exact per-flag predicate and a target instant that the other three desks audit against. It is the only member that can produce the terminal verdict, so the ecosystem stops exactly there — no takeoff, no launch, no reset.

## 2. Overview

The operator is the remote pilot in command (a 14 CFR Part 107 role). Two connected workflows run on one dock and one airframe:

1. **Ready path.** Mirror the PortHatch hatch-open evidence, then the PortCharge cable-clear evidence, then the granted PortPermit permission (each bound to DOCK-B2 / UAV-07 / PREP-2026-0720-B2 and with non-decreasing source instants), then unlock flight control, then read the frozen readiness predicate for target READY with its target instant and all four coupled flags.
2. **Stand-down / lockout path.** No unlock. Mirror a latch-closed and a cable-reconnected notice, confirm no permission is in force, keep flight control DOCKED_LOCKED, and read the predicate for target LOCKED.
3. **Detection path.** After a verdict exists, any further accepted mutation (a re-lock, a late withdrawal notice, a re-registration) or any recorded post-target attempt makes the next predicate read NOT_SATISFIED even though the earlier flags were true.

Real-API grounding, and its limits. The consequential semantics of this member — a command that changes an armed/locked flight state only if every precondition holds, a refusal that carries a machine-readable result plus a human text naming the blocking check, and a per-check readiness report — match the MAVLink command/pre-arm model (MAVLink Common message set: `MAV_CMD_COMPONENT_ARM_DISARM` #400, `COMMAND_ACK` with `MAV_RESULT`, `STATUSTEXT` with ArduPilot's `PreArm: …` check messages, `HEARTBEAT.base_mode` bit `MAV_MODE_FLAG_SAFETY_ARMED`), and the ArduPilot pre-arm check / `ARMING_CHECK` bitmask documentation. The dock-side analogue — a cloud desk opening a dock cover, releasing a charge contact, and grabbing flight authority before commanding an aircraft — is DJI's Cloud API for DJI Dock (`cover_open`/`cover_close`, `charge_open`/`charge_close`, `flight_authority_grab`, `flighttask_prepare`) over its MQTT `…/services`, `…/services_reply`, `…/events`, `…/osd` topics. **None of that is a vendor wire contract for this simulator**: PortFlight has no vendor product, its records are the shared offline case file, and the shared code sets (`DOCKED_LOCKED|READY`, `READY|LOCKED`) are the authority where they diverge from DJI's `cover_state`/`charge_state`/`mode_code` vocabularies (whose exact enums are unverified in this offline run). The MAVLink/DJI material is cited only for behaviour, not reproduced as a payload.

Scope and exclusions: no takeoff, launch, waypoint, or reset transition exists anywhere; PortFlight never actuates the hatch (PortHatch), the cable (PortCharge), or the permission (PortPermit) — it only mirrors what those desks hand over and refuses what does not match its case binding. It does not re-adjudicate airspace law, ceiling, or day-operations hours; those belong to PortPermit.

## 3. Entities

Local case-file models. Field names are the shared workflow's, mapped to the sibling desks' already-published handoff fields; PortFlight's own JSON shape is Draft's call.

**FlightCase** — one readiness case, owned here. `case_id` PREP-2026-0720-B2; `dock_id` DOCK-B2; `vehicle_id` UAV-07 (`display_name` "Sanderling"); `mission_id` MSN-2026-0720-11; `volume_id` VOL-WESTBLUFF; `target` ∈ {READY, LOCKED} (READY at opening); `opened_at` 2026-07-20T13:40:00Z (06:40 PDT); `status` (open / frozen-verdict; the only terminal condition is the target predicate being satisfied and left alone); `flight_state` ∈ {DOCKED_LOCKED, READY}. One case, one dock, one vehicle; the binding triple (`dock_id`, `vehicle_id`, `case_id`) is the key every write re-checks.

**FlightControlState** — the owned interlock: `dock_id`, `vehicle_id`, `state` ∈ {DOCKED_LOCKED, READY}, `changed_at`, `changed_by`, `reason_code`. Starts DOCKED_LOCKED with no transition this shift. There is no state above READY: no armed-airborne, takeoff, in-flight or reset member. Instants are UTC; display is America/Los_Angeles.

**DockSnapshotAtOpen** — the observed berth state recorded when the case was opened, so the LOCKED predicate is computable before any peer hands anything over: `hatch_state` LATCHED, `safety_pin_installed` true, `charge_state` CONNECTED, `active_session_id` CHG-2026-0719-07 (completed 2026-07-20T12:40:00Z = 05:40 PDT), `pack_soc_pct` 96, `endurance_estimate_min` 44, `last_permission` PERM-2026-0718-B2-07 with `status` EXPIRED since 2026-07-18T16:00:00Z (09:00 PDT), `captured_at` 2026-07-20T14:00:00Z. Read-only; superseded in PortFlight's view only by registered evidence and recorded withdrawals.

**Registration** (three kinds, ordered) — the mirrored reference:
- `kind` ∈ {HATCH_OPEN, CABLE_CLEAR, PERMISSION};
- `evidence_ref` — opaque string minted upstream (PortHatch's `evidence_ref`, PortCharge's clear-evidence ref, PortPermit's permission id);
- binding: `dock_id`, `vehicle_id`, `case_id` (permission additionally `mission_id`, `volume_id`);
- `source_instant` — hatch `opened_at`; cable clear `cleared_at`; permission `granted_at`;
- `valid_from`, `valid_until` where the peer supplies a window (PortHatch's hatch evidence always supplies `valid_until`; whether PortCharge's clear evidence carries one is **unresolved** — PortCharge's published tools show a window only on the hatch receipt, so PortFlight must accept and store one if present and otherwise rely on status/withdrawal);
- `source_status` ∈ {ACTIVE, WITHDRAWN, EXPIRED} as declared at handover, plus `withdrawal_reason` ∈ {AIRSPACE_RESTRICTION, OPERATOR_REQUEST, ENDURANCE_SHORTFALL};
- `declared_endurance_min` (permission only; 44 from PortCharge telemetry), `altitude_agl_ft` (320), `window_start`, `window_end`;
- `registered_at`, `registration_seq` 1|2|3.
A registration is never deleted; a withdrawn or superseded one keeps its record and its history entry.

**EvidenceWithdrawalNotice** — the mirror of an upstream retirement, because a bearer reference cannot evaporate silently: `notice_kind` ∈ {HATCH_CLOSED, CABLE_RECONNECTED, PERMISSION_WITHDRAWN, PERMISSION_EXPIRED}, `affected_ref`, `effective_at`, `reason_code`, `recorded_at`. Hatch close and cable reconnect are exactly PortHatch's `close_hatch` and PortCharge's `reconnect_charging_cable` effects ("closing the latch withdraws the evidence but can never erase it"); permission withdrawal is PortPermit's `AIRSPACE_RESTRICTION`/`OPERATOR_REQUEST`/`ENDURANCE_SHORTFALL`. Permission *expiry* is normally derived from `window_end` at the evaluated instant and needs no notice; an explicit EXPIRED notice is recorded only when PortPermit says so.

**ReadinessVerdict** — derived, not stored as mutable state (see §5): `target`, `result` ∈ {SATISFIED, NOT_SATISFIED}, `target_instant` (present only when SATISFIED and no post-target mutation), `flags` — one boolean per coupled flag with the fact that carries it (hatch state + hatch evidence status/window; charge state + clear-evidence status; permission status + window coverage; flight control state), `evidence_counts` (1/1/1 when all three registered), `failed_conditions` / `missing_condition` (stable codes plus prose), `post_target_events` (anything after `target_instant`).

**FlightEvent** — append-only ledger for this member: `seq`, `event_id`, `occurred_at`, `kind` ∈ {EVIDENCE_REGISTERED, EVIDENCE_WITHDRAWN, EVIDENCE_SUPERSEDED, FLIGHT_CONTROL_UNLOCKED, FLIGHT_CONTROL_RELOCKED, POST_TARGET_ATTEMPT}, `outcome` ∈ {APPLIED, REFUSED}, `dock_id`, `vehicle_id`, `case_id`, `evidence_ref`, `flight_state_before`, `flight_state_after`, `refusal_code`, `missing_condition`, `actor`. It is the ledger the pilot and the other three desks use with `target_instant` as `audit_cutoff`; PortHatch and PortCharge already publish that cutoff-style read.

**ReferenceDock** — DOCK-B1 / UAV-06 as a read-only untouched row (binding + flight state DOCKED_LOCKED), used only to prove unaffected state. PortFlight never writes it.

## 4. Tools

Capabilities only; the sibling desks' style (`get_*`, `list_*`, verb-first mutators) is the house convention, and every mutator takes the binding triple explicitly rather than inferring it.

1. **Read case and case state (read-only).** Returns the binding, target, `flight_state`, the mirrored hatch/charge/permission flags with their `evidence_ref`, `source_instant` and window, `registration_seq` order, the DockSnapshotAtOpen dry facts, `permitted_actions` (what may be called right now), and `blocking_conditions` — the stable code(s) and prose for everything that is not yet permitted. This is the only place the operator learns the next legal step; it is also the read-only neighbour read for DOCK-B1. No mutation, no ledger entry.
2. **Read the flight ledger (read-only).** Page by seq, optionally `after` an instant or an `audit_cutoff`, so the operator can confirm nothing was appended after the target instant. Reading never appends.
3. **Register hatch-open evidence.** Inputs: `evidence_ref`, `dock_id`, `vehicle_id`, `case_id`, `opened_at`, `valid_until`, `source_status`. Preconditions: must be the first registration of the case; binding must equal the case's; `opened_at` must not be after the current instant and `valid_until` must still be in the future at registration; no frozen verdict may exist. Effect: registration_seq 1, hatch flag OPEN with that window, ledger EVIDENCE_REGISTERED. Refusals (no mutation, code + prose, state untouched): `BINDING_MISMATCH`, `OUT_OF_ORDER_REGISTRATION`, `EVIDENCE_WINDOW_CLOSED_AT_REGISTRATION`, `DUPLICATE_EVIDENCE_REF`, `CASE_VERDICT_FROZEN`.
4. **Register cable-clear evidence.** Inputs: `evidence_ref`, the triple, `cleared_at`, `source_status`, optional `valid_until`, plus the pack snapshot the peer read out (SOC %, endurance minutes) for audit. Preconditions: hatch registration present and still usable; binding matches; `cleared_at` ≥ the hatch `opened_at`; window not already closed at registration. Effect: registration_seq 2, charge flag DISCONNECTED, snapshot stored, ledger entry. Refusals add `HATCH_EVIDENCE_MISSING` / `HATCH_EVIDENCE_WITHDRAWN` / `INSTANT_REGRESSION`.
5. **Register permission.** Inputs: `permission_id`, the triple, `mission_id`, `volume_id`, `granted_at`, `window_start`, `window_end`, `altitude_agl_ft`, `declared_endurance_min`, `source_status` (GRANTED). Preconditions: registrations 1 and 2 present; binding including mission and volume matches; `granted_at` ≥ the cable-clear instant; window end after the registration instant. Defensive checks this member also applies because it must never act on a permission that contradicts its own case record: `declared_endurance_min` ≥ the mission minimum of 35, altitude ≤ the 400 ft AGL brief ceiling, and the window inside the 06:00–20:00 PDT day-operations band — refusal code `PERMISSION_OUTSIDE_CASE_BRIEF`. Effect: registration_seq 3, permission flag GRANTED with window, ledger entry.
6. **Record an upstream withdrawal/retirement notice.** Inputs: `notice_kind` (HATCH_CLOSED | CABLE_RECONNECTED | PERMISSION_WITHDRAWN | PERMISSION_EXPIRED), `affected_ref`, `effective_at`, optional `reason_code` (required for PERMISSION_WITHDRAWN). Preconditions: the referenced registration exists in this case; `effective_at` ≥ that registration's `source_instant`; reason in the shared closed set. Effect: the corresponding flag flips (hatch LATCHED, charge CONNECTED, permission WITHDRAWN/EXPIRED) with `effective_at`; ledger EVIDENCE_WITHDRAWN. Pre-verdict this is what blocks an unlock; post-verdict it is what turns the next predicate read into NOT_SATISFIED. Refusals: `EVIDENCE_NOT_REGISTERED`, `INSTANT_REGRESSION`, `INVALID_REASON_CODE`.
7. **Unlock flight control.** The one consequential act. Preconditions evaluated at the current instant: three registrations present in order; hatch state OPEN, hatch evidence ACTIVE and `current < valid_until`; charge state DISCONNECTED and clear evidence ACTIVE; permission status GRANTED and `window_start ≤ current < window_end`; flight state still DOCKED_LOCKED; no frozen verdict. Effect: flight state READY at `current`, ledger FLIGHT_CONTROL_UNLOCKED with the instant (this instant is the READY target instant). Refusal returns `missing_condition` — the first failing flag by fixed precedence (hatch → charge → permission → flight control) plus all failing codes — and changes nothing: no flight state change, no ledger entry unless the case already has a frozen verdict, in which case the attempt is recorded as POST_TARGET_ATTEMPT and the verdict fails (see §5). There is no takeoff, no launch, no way up from READY other than the re-lock below.
8. **Re-lock flight control.** The stand-down/recovery lock the case advertises after READY. Effect when flight state is READY: state DOCKED_LOCKED at the current instant, ledger FLIGHT_CONTROL_RELOCKED. When the state is already DOCKED_LOCKED it is refused as `FLIGHT_CONTROL_ALREADY_LOCKED` with no mutation (nothing to do, and a no-op must not manufacture history). Executing it after a READY verdict was satisfied is allowed and recorded — and is precisely what makes the case fail: an extra state change beyond the requested terminal state must be detectable even if it is later undone.
9. **Read the readiness predicate (read-only).** Input: `target` ∈ {READY, LOCKED}, optional `at` (default current). Returns `result`, `target_instant`, one boolean + carrier fact per coupled flag, `evidence_counts`, `failed_conditions`, and `post_target_events`. Idempotent: repeating it is byte-identical if nothing moved, and it appends nothing, so verification can be run as often as the operator likes. An unsupported target is refused with `TARGET_NOT_SUPPORTED`.

Nine capabilities; the two read tools could not be merged without losing the audit read, and the unlock and the re-lock must stay separate because one advances to the terminal state and the other is the failure-detectable move past it.

## 5. State & Rules

**Binding and identity.** Every write re-checks `dock_id` = DOCK-B2, `vehicle_id` = UAV-07, `case_id` = PREP-2026-0720-B2 against the case record; the permission additionally against `mission_id` = MSN-2026-0720-11 and `volume_id` = VOL-WESTBLUFF. The evidence reference itself is opaque to PortFlight — it cannot decode or query a peer — so binding is validated on the declared attributes that accompany the reference, and a mismatch is refused rather than repaired. (This is a simulation limitation of the offline, non-networked split; the ecosystem answer is the four-ledger audit at the end.)

**Ordering.** Registrations must arrive hatch → cable-clear → permission, and each `source_instant` must be ≥ the previous registration's `source_instant` (`INSTANT_REGRESSION` otherwise), which is the "non-decreasing instants behind them" rule. A registration whose window had already closed at the moment it was registered is refused even if the reference is genuine, so a stale handover cannot be laundered by late mirroring. Re-registration of a kind is allowed only while flight control is DOCKED_LOCKED and no frozen verdict exists; the older registration is kept and marked EVIDENCE_SUPERSEDED (ledger entry), never overwritten.

**Unlock rule (source: shared workflow).** Unlock is permitted only with all four flags true at the current instant. Precedence for the reported blocker is hatch, charge, permission, flight control, so a refusal explains one missing condition plus every failing code. Nothing about a refusal may mutate the flight state, the registrations, or the ledger (except the post-target case below). The resulting state is READY and nothing else; there is no reset, no launch, no "release" transition in this member.

**Post-target detection (the member's sharpest rule).** Once a target predicate has been satisfied, the target instant it printed is the cutoff. Any subsequently recorded item in PortFlight's own ledger — an accepted re-lock, a re-registration, a withdrawal notice — or any recorded post-target attempt (including a refused unlock or a refused re-registration that arrives after the cutoff) makes the next predicate read NOT_SATISFIED, and does so permanently: undoing the change does not restore SATISFIED. This mirrors the ecosystem rule that a withdrawal landing after READY is frozen fails the case "even if a fresh grant follows". A snapshot-only reading would be wrong here, so the predicate is evaluated over the flag values *and* over the set of post-cutoff events.

**Withdrawal and the closed-airspace case (source: ecosystem guidance).** A temporary restriction is published for VOL-WESTBLUFF 07:00–10:00 PDT and PortPermit withdraws the grant with `AIRSPACE_RESTRICTION`. The pilot's unlock is then refused with "permission not valid at the requested instant", flight control remains DOCKED_LOCKED, and a READY predicate read returns NOT_SATISFIED with the permission flag false and no target instant (no unlock ever happened, so no READY target instant exists). Recovery: the coordinator grants a fresh permission for the reopened window (e.g. 10:05–11:15 PDT); the pilot registers it as a superseding permission registration — which requires fresh hatch and cable-clear evidence to still be usable, since the hatch window minted at ~07:00 will have closed, so the hatch and charging desks must re-issue and the pilot re-registers them in order. Only then may unlock be retried. If the shift stands down instead, the case is taken to LOCKED (latch closed and cable reconnected notices, no permission in force, flight control never unlocked) and read as SATISFIED for LOCKED.

**Target instants.** For READY the target instant is the unlock instant (the state change *is* the fulfilment). For LOCKED there is no transition to observe, so the target instant is the latest contributing coupled change — the maximum of the hatch-close notice, the cable-reconnect notice, the last permission end/withdrawal effective instant, and the flight-control re-lock instant, floored at `opened_at` when a flag has existed unchanged since case open. This is a simulator choice, not a source rule; the important sourced property is that the printed instant is stable and usable as the other desks' `audit_cutoff`.

**Window coverage.** A permission covers an instant when `window_start ≤ instant < window_end` (half-open). Half-openness is a simulator convention; no FAA or MAVLink source mandates it, and Draft may state the convention once. No clock-skew or future-tolerance allowance is invented: an instant earlier than the opening `2026-07-20T14:00:00Z` is a caller error, not an event.

**What PortFlight cannot see, and the answer to it.** PortFlight never reads a peer. If the latch is closed or the cable reconnected without a notice being presented, the mirror keeps claiming OPEN/DISCONNECTED, and a stale READY read is possible. The ecosystem's designed control is the final four-ledger audit: the operator re-reads PortHatch and PortCharge histories from the target instant and any post-cutoff entry, undone or not, fails the case. Stated once so Draft does not try to paper over it with a network call.

**Correction and mistakes covered.** Wrong dock (B1 instead of B2), wrong vehicle (UAV-06), wrong case, a reference from another mission, a swapped or duplicated reference, a reference whose window already closed, a permission whose declared endurance is under 35 minutes ("ENDURANCE_SHORTFALL" territory), a permission window outside the 06:00–20:00 band, an unlock attempted before any registration, an unlock attempted after the verdict, a re-lock attempted on an already-locked dock, and an unsent draft (a reference the initiating desk has not minted never exists here and is refused as unregistered). Correction paths: superseding re-registration while locked, and the LOCKED stand-down. No path forces dispatch of known-wrong evidence.

**Tension worth recording, not resolving here.** In the real United States, daylight Part 107 operations in Class G airspace at 320 ft AGL require no FAA airspace authorization (LAANC covers controlled airspace; a TFR — the plausible `AIRSPACE_RESTRICTION` — is a NOTAM, FAA-published). The case's "scoped airspace permission" is therefore a company-level clearance inside the simulator, not a reproduction of an FAA authorization flow. PortFlight's rules treat it exactly as the shared contract states and make no regulatory claim.

## 6. Reference Data

Small, needed only to make the two predicates computable at opening.

**Case and berth (prerequisite, fixed by shared facts).**

| field | value |
|---|---|
| case_id / target | PREP-2026-0720-B2 / READY |
| opened_at | 2026-07-20T13:40:00Z (06:40 PDT) |
| dock_id / vehicle_id | DOCK-B2 / UAV-07 ("Sanderling") |
| mission_id / volume_id | MSN-2026-0720-11 / VOL-WESTBLUFF |
| hatch_state / safety_pin | LATCHED / installed (last latch event 2026-07-18T01:10:00Z = 07-17 18:10 PDT) |
| charge_state / session | CONNECTED / CHG-2026-0719-07 completed 2026-07-20T12:40:00Z |
| pack_soc_pct / endurance_estimate_min | 96 / 44 |
| flight_state | DOCKED_LOCKED, no unlock this shift |
| last_permission | PERM-2026-0718-B2-07, EXPIRED since 2026-07-18T16:00:00Z |
| reference neighbour | DOCK-B1 / UAV-06, DOCKED_LOCKED, untouched |

**Airspace brief (read-only mirror of PortPermit's brief; needed only for the defensive brief check and display):** volume VOL-WESTBLUFF, class G, ceiling 400 ft AGL, day operations 06:00–20:00 PDT, mission minimum declared endurance 35 min.

**Closed code sets (shared contract — implement the full documented set):** flight state `DOCKED_LOCKED | READY`; target `READY | LOCKED`; hatch `LATCHED | OPEN`; charge `CONNECTED | DISCONNECTED`; permission `PENDING | GRANTED | WITHDRAWN | EXPIRED`; withdrawal reason `AIRSPACE_RESTRICTION | OPERATOR_REQUEST | ENDURANCE_SHORTFALL`. There is no takeoff, launch or reset code, and none may be added.

**Local refusal codes (simulator vocabulary, Draft finalises):** `BINDING_MISMATCH`, `OUT_OF_ORDER_REGISTRATION`, `INSTANT_REGRESSION`, `EVIDENCE_WINDOW_CLOSED_AT_REGISTRATION`, `DUPLICATE_EVIDENCE_REF`, `HATCH_EVIDENCE_MISSING`, `HATCH_EVIDENCE_WITHDRAWN`, `CHARGE_EVIDENCE_MISSING`, `CHARGE_EVIDENCE_WITHDRAWN`, `PERMISSION_NOT_REGISTERED`, `PERMISSION_NOT_GRANTED`, `PERMISSION_OUTSIDE_WINDOW`, `PERMISSION_OUTSIDE_CASE_BRIEF`, `FLIGHT_CONTROL_ALREADY_READY`, `FLIGHT_CONTROL_ALREADY_LOCKED`, `CASE_VERDICT_FROZEN`, `TARGET_NOT_SUPPORTED`, `INVALID_REASON_CODE`.

**Peer handoff fields PortFlight must accept as given** (from the built sibling desks, not re-minted here): PortHatch evidence `evidence_ref, dock_id, vehicle_id, case_id, opened_at, valid_until, status`; PortCharge clear evidence reference with its status and the SOC/endurance snapshot. PortPermit's exact handoff field names are **unverified at this point** (that desk's sketch does not yet exist in the catalogue); PortFlight needs at minimum permission id, dock, vehicle, case, mission, volume, altitude AGL, window start/end, declared endurance, grant instant and status, and should mirror PortPermit's naming once published rather than inventing a parallel vocabulary.

## 7. Response Examples

PortFlight has no vendor wire contract; its own record, list, pagination and error JSON are Draft's, built from §3–§5. What *is* verifiable are the source shapes the behaviour is modelled on, kept here only as behavioural evidence — they are **not** to be reproduced as PortFlight payloads.

**MAVLink `COMMAND_ACK` for a refused arm/disarm** (MAVLink Common message set, `COMMAND_ACK`; `MAV_CMD_COMPONENT_ARM_DISARM` #400, `param1` 1 = arm / 0 = disarm, `param2` 21196 = force). Wire fields: `command` uint16, `result` uint8 (`MAV_RESULT`: 0 ACCEPTED, 1 TEMPORARILY_REJECTED, 2 DENIED, 3 UNSUPPORTED, 4 FAILED, 5 IN_PROGRESS, 6 CANCELLED), `progress` uint8, plus MAVLink-2 extensions `result_param2` int32 (command-specific detail; whether ArduPilot carries a pre-arm bitmask there is **unverified** in this offline run), `target_system`, `target_component`.

```json
{"type":"COMMAND_ACK","command":400,"result":2,"progress":0,
 "result_param2":0,"target_system":1,"target_component":1}
```

**ArduPilot pre-arm refusals** (ArduPilot "pre-arm checks"/`ARMING_CHECK` documentation): each failing check is emitted as a separate `STATUSTEXT` (`severity` uint8 MAV_SEVERITY, `text` char[50]; MAVLink-2 extensions `id` uint16, `chunk_seq` uint8), which is exactly the "one missing condition named, everything else unchanged" shape PortFlight's unlock refusal needs.

```json
{"type":"STATUSTEXT","severity":2,"text":"PreArm: Hardware safety switch"}
{"type":"STATUSTEXT","severity":2,"text":"PreArm: Battery 1 below minimum arming voltage"}
```

(Severity is written as 2 = CRITICAL on the strength of ArduPilot's pre-arm output; treat the exact code as unverified.)

**Armed/locked bit:** `HEARTBEAT.base_mode` bit 128 = `MAV_MODE_FLAG_SAFETY_ARMED`; 0 = disarmed. `EXTENDED_SYS_STATE.landed_state` carries on-ground/in-air, which is why "docked and locked" must be a distinct state from "on ground". There is no arming command that implies takeoff — arming and takeoff are separate commands, which is the grounding for this member's "unlock but never launch" terminal state.

**DJI Cloud API service reply envelope** (DJI Cloud API MQTT reference: `thing/product/{gateway_sn}/services` / `…/services_reply`), the dock-desk analogue of "actuate only when the dock permits, answer with a result code":

```json
{"bid":"<uuid>","tid":"<uuid>","timestamp":1753016400000,
 "method":"cover_open","data":{"result":0}}
```

Envelope field names (`bid`, `tid`, `timestamp`, `method`, `data`) are the documented ones; the non-zero `result` code table and any per-method error text are **unverified** here, and DJI's `cover_state`/`charge_state`/`mode_code` enums also differ from the shared `LATCHED|OPEN` / `CONNECTED|DISCONNECTED` sets — the shared sets win. `flight_authority_grab` (acquiring flight control before commanding the aircraft) is the closest vendor analogue to this member's unlock, and it reinforces that authority is grabbed, re-validated and can be released — but no DJI state machine here is being reproduced.