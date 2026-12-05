1. **Direction**
Build **VehicleYard**: the yard attendant's live-fleet console for the Alder Commons cooperative — the fleet list with fleet numbers and vehicle state, pre-release inspection of lock/range/availability against a booking reference, operating lights/locks/climate, and the release or refusal record that BookingBoard reads back. It fills the "physical vehicle" gap in the CarShare ecosystem: MemberDesk, RateBoard and BookingBoard all deal in references and terms, but nothing owns the vehicle itself.

2. **Overview**
One signed-in yard attendant works a Saturday pickup at the Alder Commons yard in Tacoma, Washington (PDT, UTC−7). The attendant browses the advisory fleet list, opens a pickup by the **booking reference** plus the **fleet number** the booking states, inspects the vehicle that is actually in the bay (lock state, estimated range in miles, availability), operates the lock, lights or climate as needed, and then either releases the vehicle (recording the release facts BookingBoard reads back) or refuses release with a reason code and observed facts, leaving reassignment and member notice to BookingBoard. A second, small path keeps availability honest: ServiceBay's maintenance hold for a fleet number is recorded and cleared here, and a returned vehicle is closed out of its open release so it shows available again.

Evidence base and limitation: the workflow's vehicle-control semantics are grounded in the **Tesla Fleet API** (developer.tesla.com Fleet API documentation: *Vehicles*, *Vehicle Data*, *Vehicle Commands*, endpoints under `/api/1/vehicles/...`), and the advisory availability-feed semantics in the **GBFS v3.0 specification** (MobilityData, `vehicle_status.json`, `vehicle_types.json`, `station_status.json`). These are two separate published contracts used for two different purposes and are not blended into one vendor API. This run had no network access, so the field lists and envelopes below are reproduced from those documents from memory; where I could not be certain of a detail it is marked **unknown/unverified**. Aggregator APIs (e.g. Smartcar's battery/security signals) expose equivalent range and lock facts, which is corroboration that these field meanings are not vendor-unique — no Smartcar shapes are used. The cooperative's own fleet numbers, yard locations, minimum-range release policy and refusal catalogue are **simulator-local** and marked as such.

Scope exclusions: no rates, insurance, quotes or return terms (RateBoard); no reservation creation, reassignment or cancellation (BookingBoard); no return time, odometer-of-record or return condition (ReturnBay); no charge computation (ChargeSheet); no fault severity or hold decision (ServiceBay — only the intake of its hold against a fleet number).

3. **Entities**

**Vehicle (fleet record)** — VehicleYard's own record for one cooperative car, keyed by the cooperative **fleet number** (e.g. `AC-01`), which is the shared handoff key stated in the workflow. Holds: fleet number (unique, stable), display name, make/model/year, plate, `propulsion_type` (GBFS `vehicle_types.propulsion_type` vocabulary: `electric`, `combustion`, `hybrid`, and `plug-in_hybrid` in v3.0 — verify the exact list before closing the catalogue), home yard id, `max_range_meters`/rated range, and the **live state** the yard acts on: lock state (`locked`/`unlocked`), battery percent, rated range and estimated range in miles, climate on/off and setpoint, doors/frunk/trunk open flags, telemetry state (`online`/`asleep`/`offline`), `last_reported` instant, availability status, and the currently open release id (if any). Odometer is **not** VehicleYard's record of truth — ReturnBay owns the return odometer; VehicleYard does not surface one.

**Pickup inspection** — one attempt to check a specific vehicle against a specific booking. Fields: inspection id, `booking_reference` (opaque string issued by BookingBoard; VehicleYard does not parse or validate its format), `booked_fleet_number` (what the booking states), `fleet_number` (the vehicle actually in the bay), inspected-at instant, attendant, observed lock state, observed doors/trunk open flags, observed estimated range in miles, minimum required range applied, observed availability findings, telemetry state, `result` (`passed`/`failed`), and an ordered list of failure reason codes. Latest inspection for a booking governs; a re-inspection is allowed only while no release exists for that booking.

**Release record** — the release/refusal outcome and the return value BookingBoard reads back. Fields: release id, `booking_reference`, `fleet_number`, `inspection_id`, result (`released`/`refused`), release instant, the lock operation performed and its outcome, range at release in miles, refusal reason code and free-text note (refusals only), open/closed state, and a void/supersede link if corrected. Append-only; corrections never edit the original.

**Vehicle command (operation log)** — one operator-initiated vehicle function call: command id, `fleet_number`, command type (`lock`, `unlock`, `flash_lights`, `climate_on`, `climate_off`, `set_climate_temperature`), parameters, requested-at, result (`accepted`/`rejected`), rejection reason (e.g. `vehicle_offline`, `could_not_wake_buses`, `not_permitted`), and the state observed immediately after.

**Maintenance hold intake** — ServiceBay's hold as it reaches the yard: `hold_reference` (ServiceBay's), `fleet_number`, reason category, placed-at, cleared-at, status. VehicleYard does not classify severity or decide holds; it records the hold it is told about and lets it drive availability.

**Yard / pickup location** — id, name, address, timezone (`America/Los_Angeles`); used by the fleet list and by availability ("present at the home yard").

4. **Tools**
Local names, signatures and envelopes are Draft's; the capabilities below are what the workflows require.

*Discovery / read*
- **List the advisory fleet list** as BookingBoard browses it: fleet number, display name, propulsion type, availability status, current estimated range in miles, home yard, `last_reported`. This is the published advisory feed (GBFS `vehicle_status`-shaped semantics), explicitly advisory — the pickup inspection is the only authoritative check.
- **Get one vehicle** by fleet number: static attributes plus live state, current hold (if any), open release (if any), and recent command outcomes.
- **Read the range estimate** for a fleet number: report the vehicle's own reported rated range and estimated range (Tesla `charge_state.battery_range` vs `est_battery_range`), battery percent, and the **basis** (`vehicle_reported_estimated` when the vehicle supplies an estimate, `derived_from_percent` when only percent and rated range are available), with an as-of instant. No invented consumption model.
- **Get an inspection** by inspection id or booking reference; **get a release** by booking reference or release id; **list releases** filtered by fleet number and/or date.
- **Reference data**: yards, reason-code catalogue, availability-status catalogue, command catalogue, units, and the cooperative minimum-release-range policy.

*Pickup lifecycle*
- **Inspect vehicle for pickup** — inputs: `booking_reference`, `booked_fleet_number`, `fleet_number` (vehicle in the bay). Effect: reads fresh live state (a Tesla-asleep vehicle must be woken; a failed wake yields `vehicle_offline`/`could_not_wake_buses` findings), compares booked vs actual fleet number, checks range against policy and availability against holds/open releases, and stores a passed/failed inspection with all observed facts. Failure codes do not by themselves change vehicle state.
- **Release vehicle** — input: `inspection_id` (and implicitly its booking/fleet). Preconditions: inspection result `passed`, no release already recorded for that booking, vehicle still available. Effect: sends the unlock command, confirms the vehicle reports unlocked, then records a `released` release with the lock outcome, range at release and timestamp; the vehicle's open release is set so it is no longer advertised available. Refuses if the unlock does not take effect (`lock_unresponsive`) — in that case no release is recorded.
- **Refuse release** — inputs: `inspection_id`, `reason_code` from the closed catalogue, optional note. Effect: records a `refused` release carrying the inspection's observed facts; the vehicle stays locked and its availability is unchanged; reassignment and member notice are BookingBoard's.
- **Close release (vehicle back in yard)** — input: `release_id`, plus the lock action performed on return. Effect: closes the open release and re-derives availability (available again only if no active hold and the vehicle is not in service/away). This is a **yard-side** event and is not ReturnBay's return ticket; return time, odometer and condition remain ReturnBay's record.
- **Void release** — input: `release_id`, reason. Effect: supersedes a release recorded against the wrong booking reference or wrong fleet number, closes its open-release effect, and leaves the original record visible with its void marker. A correct release is then recorded through the normal path.

*Vehicle functions*
- **Operate lock** (`lock`/`unlock`), **flash lights**, **set climate** (`on` with a setpoint, or `off`). Each returns accepted/rejected plus the state observed afterwards and writes a command record. These are the operator's own actions and are available outside the release path (locating a car, locking it after a return, pre-cooling for pickup).

*Availability inputs*
- **Record maintenance hold** — inputs: `fleet_number`, `hold_reference` (ServiceBay's), reason category, note. Effect: the vehicle shows unavailable in the fleet list; no release may pass while the hold is active.
- **Clear maintenance hold** — input: `hold_reference`, cleared reason. Effect: availability re-derived (available again unless in service/away or still released).
- **Update vehicle status** — inputs: `fleet_number`, status (`available`, `in_service`, `away_from_yard`), note. Yard-side state change with no effect on bookings.

5. **State & Rules**

- **Availability derivation (simulator rule over sourced fields).** A vehicle is advertised available iff it has no active hold, is not `in_service`/`away_from_yard`, is at its home yard, and has no open release. This mirrors GBFS `is_disabled`/`is_reserved` semantics (`is_reserved` here is the yard's own open-release fact, not BookingBoard's reservation) [GBFS v3.0, `vehicle_status.json`]. A reservation on BookingBoard is *not* reflected here — the ecosystem states a booking "is a reservation record, not a vehicle lock or a change to live availability".
- **Inspection is the only authority.** The published fleet list is advisory; the release decision rests solely on the inspection's fresh live read of lock, range and availability. Source-grounded basis: Tesla `vehicle_data` returns `vehicle_state.locked`, `charge_state.battery_range`/`est_battery_range`, `charge_state.battery_level`, door/frunk flags and vehicle `state`; a vehicle that is `asleep` must be woken before commands are accepted [Tesla Fleet API, *Vehicle Data*, *Wake Up*].
- **Identity rule.** If the booking's stated fleet number differs from the fleet number of the vehicle in the bay, the inspection fails with `fleet_number_mismatch` and no vehicle function is operated. The booking reference is stored verbatim as an opaque key; VehicleYard cannot confirm that BookingBoard issued it, and must not claim to have done so.
- **Range rule (simulator policy, not a vendor rule).** Release requires estimated range at or above the cooperative minimum (proposed: 30 miles, configurable in reference data). Range is reported in miles; where the source is GBFS `current_range_meters`, convert with 1 mi = 1609.344 m. The threshold is a local policy choice — no source document defines it — and must be labelled as such wherever it is shown.
- **Lock rule.** Release completes only if the unlock command is accepted *and* the vehicle subsequently reports unlocked. If the vehicle is offline/asleep and cannot be woken, or the state does not change, the attendant records a refusal (`vehicle_offline` / `lock_unresponsive`) and no release. Tesla command-level failures come back as a 200 response with `result: false` and a reason such as `could_not_wake_buses`; transport/auth failures (401/403/404) and rate limiting (429) are separate and must not be recorded as a vehicle fault [Tesla Fleet API, *Vehicle Commands*].
- **Doors rule.** A vehicle reporting an open door, frunk or trunk at inspection fails with `door_or_lid_open` even when lock and range pass; the attendant closes it and re-inspects.
- **Temporal rule.** All event instants (inspection, release, refusal, command, hold) are assigned by the system at write time from the member's `current_time`; callers do not supply timestamps, so no backdating, clock skew or future-event tolerance exists. Opening instant is 2026-07-24T16:00:00−07:00; the pickup is 2026-07-25, so no inspection or release exists at opening and none may be created before its real time.
- **Correction coverage.** Wrong booking reference, wrong fleet number and wrong vehicle state are all recoverable: a mistaken inspection is superseded by a fresh inspection (allowed only while no release exists for the booking), and a mistaken release is voided with a reason and then re-recorded. Records are append-only — a voided release keeps its original facts plus void marker. Refusals are terminal for that attempt and are superseded only by a new inspection; VehicleYard never converts a refusal into a release or reassigns the member.
- **Boundary rules.** VehicleYard never prices, never computes charges, never edits ReturnBay's return facts, never classifies a fault, never cancels or reassigns a booking, and never marks a vehicle released before it has actually operated the lock and observed the state. A hold arriving from ServiceBay makes the vehicle unavailable but does not by itself touch any booking.
- **Unknowns for Draft.** The permitted climate setpoint band (`set_temps` takes `driver_temp` and `passenger_temp` as Celsius strings; the exact allowed band is not stated in the documentation I rely on — validate a plausible band locally and label it a simulator constraint). Exact per-vehicle telemetry availability varies by make/model/software, so the simulator should treat missing signals as `unknown` rather than false.

6. **Reference Data**
- **Yards / pickup locations** (2 entries needed): `alder-commons-yard` — Alder Commons Yard, Tacoma, WA, `America/Los_Angeles`; plus one secondary lot for the `away_from_yard` case. Needed by the fleet list and by the availability rule.
- **Availability statuses** (closed local catalogue): `available`, `on_hold`, `in_service`, `away_from_yard`.
- **Refusal reason codes** (closed local catalogue, drives the refusal record and BookingBoard's notice): `fleet_number_mismatch`, `vehicle_on_hold`, `vehicle_in_use`, `vehicle_unavailable`, `vehicle_offline`, `lock_unresponsive`, `range_below_minimum`, `door_or_lid_open`, `inspection_missing`.
- **Command catalogue**: `lock`, `unlock`, `flash_lights`, `climate_on`, `climate_off`, `set_climate_temperature`.
- **Unit annotations**: range miles (source GBFS metres ÷ 1609.344), battery percent as a fraction 0–1 (GBFS `current_fuel_percent`) or 0–100 integer (Tesla `battery_level`) — pick one internally and state it on output; temperature Celsius (Tesla). All money is USD and belongs to other members.
- **Policy values**: `minimum_release_range_miles` = 30 (simulator policy), climate setpoint band (simulator constraint, see Unknowns).
- **Propulsion vocabulary**: GBFS `vehicle_types.propulsion_type` (`electric`, `combustion`, `hybrid`, `plug-in_hybrid`) — confirm the exact v3.0 list before freezing.
- **Opening fleet (illustrative prerequisites, Draft to finalise)**: six vehicles `AC-01`…`AC-06` at the Alder Commons yard with mixed range and status — e.g. one comfortable (≈168 mi, available), one moderate (≈92 mi, available), one below the release threshold (≈22 mi, available), one on an active ServiceBay hold, one `away_from_yard`, one recently returned and available. These values are fixture choices, not source facts, and no booking, inspection, release or command record exists at the opening instant. A hold's `hold_reference` must look like ServiceBay's own reference, not one minted here.

7. **Response Examples**
Verified-contract shapes reproduced from the named documents; exact field subsets vary by vehicle and software version, so treat absent signals as `unknown`, not `false`.

Tesla Fleet API `GET /api/1/vehicles/{id}/vehicle_data` (abridged, values illustrative):
```json
{"response": {
  "id_s": "…", "vehicle_id": 1234567890, "vin": "5YJ…", "display_name": "AC-01",
  "state": "online",
  "charge_state": {"battery_level": 82, "battery_range": 168.4, "est_battery_range": 151.2,
                   "charging_state": "Disconnected"},
  "climate_state": {"is_climate_on": false, "inside_temp": 24.5, "driver_temp_setting": 21.0,
                    "is_preconditioning": false},
  "vehicle_state": {"locked": true, "df": false, "dr": false, "pf": false, "pr": false,
                    "ft": false, "rt": false, "odometer": 21437.6}
}}
```
Tesla Fleet API command envelope, `POST /api/1/vehicles/{id}/command/door_unlock`:
```json
{"response": {"result": true, "reason": ""}}
```
Command-level failure (HTTP 200, no state change): `{"response": {"result": false, "reason": "could_not_wake_buses"}}`.

GBFS v3.0 `vehicle_status.json` (abridged):
```json
{"last_updated": "2026-07-24T23:00:00Z", "ttl": 60, "version": "3.0",
 "data": {"vehicles": [
   {"vehicle_id": "AC-01", "is_reserved": false, "is_disabled": false,
    "current_range_meters": 270369, "current_fuel_percent": 0.82,
    "station_id": "alder-commons-yard", "last_reported": "2026-07-24T22:58:00Z"}]}}
```
Local inspection/release/command/fleet-list JSON, pagination and error envelopes are **unverified and simulator-local** — Draft should design them around the fields in Entities and the rules in State & Rules rather than mirroring either source envelope. Cross-member values are fixed by the supplied contract: the operator supplies `booking_reference` and `fleet_number`, and the release record must echo both unchanged so BookingBoard can match the case.