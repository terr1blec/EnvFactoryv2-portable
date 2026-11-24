# BridgewayRental — Research Report

## 1. Direction

BridgewayRental is the rental-reservation desk that closes the RochesterCollision gap between North Star Collision’s repair timing and the insured’s replacement vehicle: it imports versioned rental requests, checks MIDSIZE class capacity, and exports confirmed or cancelled reservations. It does not take custody, issue a rental agreement, or handle payment.

## 2. Overview

The signed-in operator is the rental coordinator at Bridgeway Rental, 815 Civic Center Dr NW, Rochester, MN 55901. At `2026-04-15T13:00:00Z` the desk holds only reference data — the `MIDSIZE` class at USD 52.00/day, the pickup location, and serviceable fleet — with no rental request, confirmation, or reservation yet present. The core workflow is: import North Star Collision’s `RR-2026-0233` v1 request when it is exported; preview availability for the requested dates; prepare and export a confirmation such as `RC-2026-0456` v1 with reservation `BR-778812` and status `CONFIRMED`; then process later request cancellations or confirmation corrections through new versions.

Bridgeway Rental is a scenario-local company, not a documented vendor product. No public API specification, OpenAPI document, SDK, or vendor response envelope exists for it; the environment is a simulator-local adaptation. The industry sources below establish reservation semantics — class-level availability, pickup/return dates, rate, confirmed versus cancelled, and the distinction between a reservation and later on-rent/returned custody — but they are not Bridgeway endpoints and must not be presented as such. The shared RochesterCollision contract is the sole source for exact wire keys, IDs, versions, units, and opening facts. [Infor ResRent 12.x](https://docs.infor.com/resrent/12.x/en-us/resrentolh/efk1508869308464.html) documents pickup location, pickup date, return date/days, vehicle type/SIPP, and rate-plan fields; [Caren Rental API](https://help.caren.is/doc/api-documentation/) documents listing vehicle classes available for a date range and a distinct reservation-confirm step; [ACRISS](https://www.acriss.org/car-codes/) documents industry vehicle classification.

Scope excludes physical custody, rental agreements, driver-license or insurance verification, payment, deposits, taxes, fees, mileage, fuel, damage, tolls, one-way rentals, additional drivers, and fleet maintenance. No other environment, live external service, webhook, or credential is needed; North Star Collision and the driver are records the operator acts on, not callers with their own permissions.

## 3. Entities

Types follow the shared wire: strings for identifiers, status, and currency; integers for versions; numbers for `daily_rate`; date-only strings for calendar dates; UTC ISO-8601 strings for timestamps. `predecessor_version` is the only nullable field; it is `null` only for version 1.

### RentalRequest — imported peer document

Bridgeway preserves every received version verbatim; it never edits or re-exports the request.

| Field | Contract |
|---|---|
| `rental_request_id` | String; stable identity of the request chain. |
| `request_version` | Integer ≥ 1; version counter for this request ID. |
| `predecessor_version` | Integer or `null`; `null` for v1, otherwise immediately prior version of the same request ID. |
| `claim_id` | String; fixed across versions. The insurer claim reference is opaque to Bridgeway. |
| `vehicle_vin` | String; the damaged vehicle’s VIN from the claim assignment. Fixed across versions; this is not a rental fleet unit. |
| `driver_name` | String; request-only context. It is not carried on the confirmation. |
| `requested_vehicle_class` | String; e.g. `MIDSIZE`. May change in a later request version. |
| `requested_pickup_date` | Date-only, America/Chicago. |
| `requested_return_date` | Date-only, America/Chicago; must not precede pickup. |
| `requested_at` | UTC ISO-8601 timestamp; fixed across versions. |
| `status` | `REQUESTED` or `CANCELLED`. |

The current request is the version with the highest `request_version`, never the latest arrival or latest timestamp. Every later version carries full current values. `claim_id`, `rental_request_id`, `requested_at`, and `vehicle_vin` are fixed; a version that changes one of them is not a legal correction and must be replaced by a new request ID under the shared identity rules.

### RentalConfirmation — exported Bridgeway document

Bridgeway owns the confirmation and preserves every exported version.

| Field | Contract |
|---|---|
| `rental_confirmation_id` | String; stable identity of the confirmation chain. A replacement after withdrawal gets a new ID. |
| `confirmation_version` | Integer ≥ 1. |
| `predecessor_version` | Integer or `null`; `null` for v1. |
| `rental_request_id` | String; fixed across versions. |
| `claim_id` | String; fixed across versions. |
| `reservation_id` | String; Bridgeway’s reservation identifier, distinct from the confirmation ID. Fixed across versions. |
| `vehicle_class` | String; must equal the current request’s requested class. Fixed across versions; a class change requires cancellation and a new confirmation ID. |
| `pickup_location` | String; must be the seeded Bridgeway location. Fixed across versions; a location change requires cancellation and a new confirmation ID. |
| `pickup_date` | Date-only, America/Chicago; must match the current request. May change in a later confirmation version after the request changes. |
| `return_date` | Date-only, America/Chicago; must match the current request and not precede pickup. May change in a later version after the request changes. |
| `daily_rate` | Number, USD per day; `52.0` for `MIDSIZE`. |
| `currency` | Literal `USD`. |
| `confirmed_at` | UTC ISO-8601 timestamp; the confirmation event time. Fixed across versions, including cancellation versions. |
| `status` | `CONFIRMED` or `CANCELLED`. |

The confirmation carries no `request_version`, `driver_name`, `vehicle_vin`, `total_amount`, `cancelled_at`, `cancellation_reason`, `return_location`, pickup/return times, or vehicle-unit assignment. Do not add these to the wire. Bridgeway records the accepted request version and any cancellation/audit time locally.

### RentalReservation — local record

A reservation is created when the first `CONFIRMED` confirmation version is exported. It records `reservation_id`, `rental_request_id`, `claim_id`, `vehicle_class`, `pickup_location`, `pickup_date`, `return_date`, `daily_rate`, `currency`, current status, the request version used, the current confirmation ID, and local audit timestamps. A current `CONFIRMED` reservation holds class capacity; a current `CANCELLED` confirmation releases it. The reservation is not a rental agreement and does not establish custody.

### Reference records

`RentalClass` holds `class_code`, `description`, `daily_rate`, and `active`. `FleetVehicle` holds `unit_id`, `class_code`, `operational_status`, and `home_location_id`; confirmation does not assign a unit. `RentalLocation` holds `location_id`, `name`, and `address`. These are local reference records, not peer-owned state.

Relationships: one request chain produces zero or one active reservation; one reservation has one confirmation chain; a replacement produces a new confirmation ID and reservation ID; `claim_id` links request and confirmation values. Bridgeway does not maintain a policy, claim-status, repair, parts, payment, customer, or damaged-vehicle master.

## 4. Tools

No vendor endpoint mapping exists. Draft should implement the following workflow capabilities within the shared wire contract; local tool names and signatures remain Draft’s choice.

- **Import rental request** — accepts the full declared request payload. Validates required keys, types, status vocabulary, version ≥ 1, and `predecessor_version` rules. An exact duplicate of an already-held `rental_request_id` + `request_version` + identical payload returns a native error with no write; the same version with different payload is a version conflict and also writes nothing. A lower version arriving after a higher one is preserved but does not become current. A higher version becomes current by version number, even if its immediate predecessor has not yet arrived, provided `predecessor_version == request_version - 1`. A later version changing `claim_id`, `requested_at`, or `vehicle_vin` is rejected as an illegal version. Import does not enforce class/date business eligibility; it preserves the peer record and flags issues for confirmation.
- **Read rental requests** — list all versions, current version, raw wire values, and received audit metadata. Lookup by `rental_request_id`, `claim_id`, current status, and version.
- **Read reference data and availability** — list rental classes, fleet units, locations, and class availability for a date range. Availability returns serviceable units, current confirmed holds, free units, and ineligibility reasons. Preview is read-only and does not hold capacity.
- **Preview confirmation** — takes the current request version and proposed class/dates/location/rate, and returns whether a confirmation may be exported. It checks current request status, class and date match, location, rate, temporal constraints, and class capacity. It does not create a reservation.
- **Prepare/update/discard confirmation draft** — creates an unsent local draft from a current request, copies the request’s class and dates, applies the class rate, and allocates a provisional reservation reference. Drafts may be edited or discarded without peer effect. A stale draft whose request version has changed must be updated or discarded; export refuses stale drafts.
- **Export new confirmation** — validates the draft against the current request and availability, allocates `reservation_id` and `rental_confirmation_id`, sets `confirmed_at` to the actual export instant (not a future time), emits v1 with `predecessor_version: null` and `status: CONFIRMED`, and creates the local reservation. Export is refused if the request is cancelled, the request version is stale, class/dates do not match, the pickup date is already past in America/Chicago, capacity is insufficient, or `confirmed_at` would precede `requested_at`.
- **Prepare/export confirmation revision** — for a current `CONFIRMED` confirmation, creates a later version with `predecessor_version` equal to the current version, the same `rental_confirmation_id`, `reservation_id`, `confirmed_at`, `claim_id`, and `rental_request_id`, and full current values. Only `pickup_date`, `return_date`, `daily_rate`, and `status` may change. A revision is refused if the request is currently cancelled, the proposed class/dates do not match the current request, or revised dates exceed capacity. On success, the old version is superseded and capacity is recomputed atomically.
- **Prepare/export confirmation cancellation** — for a current `CONFIRMED` confirmation, emits a later version with `status: CANCELLED`, the same `rental_confirmation_id` and `reservation_id`, the original `confirmed_at`, and full current values. The cancellation time and reason remain local audit data because the wire has no such keys. Cancellation is terminal for that confirmation ID; a later `CONFIRMED` version of the same ID is refused.
- **Prepare/export replacement confirmation** — after cancelling a confirmation for a wrong fixed field (class, pickup location, reservation/claim/request reference, or `confirmed_at`), creates a new `rental_confirmation_id` v1 with `predecessor_version: null`, a new `reservation_id`, corrected values, and a new `confirmed_at`. The old confirmation remains in history as `CANCELLED`.
- **Read confirmations and reservations** — list all versions and current status. Lookup by `rental_confirmation_id`, `reservation_id`, `rental_request_id`, `claim_id`, status, and version. Every received/exported wire value is retained; local audit fields stay outside the wire.

There are no custody, pickup, return, rental-agreement, payment, insurance, tax, mileage, fuel, damage, or fleet-maintenance tools.

## 5. State & Rules

### Request currentness and intake

Currentness is highest `request_version`, never arrival order or timestamp. Versions may arrive out of order; preserve all of them. `predecessor_version` must be `null` for v1 and exactly `request_version - 1` for later versions. A later version changing `claim_id`, `requested_at`, or `vehicle_vin` is illegal and requires a new request ID; the shared correction policy explicitly makes a mistyped VIN a withdraw-and-reissue event. `driver_name`, `requested_vehicle_class`, requested dates, and `status` may change in a later version. A current request with `status: CANCELLED` blocks new confirmations and revisions to `CONFIRMED`, but does not auto-cancel an existing confirmation. A later `REQUESTED` version is accepted as the producer’s current status; it does not revive a confirmation ID whose own current status is `CANCELLED`. Bridgeway does not verify a producer’s “before pickup” cancellation claim because it holds no custody state.

### Confirmation eligibility

A confirmation may be exported only when all of the following hold:

1. A current request version exists and its status is `REQUESTED`.
2. No current `CONFIRMED` confirmation already exists for that request unless this is a revision of that confirmation.
3. `vehicle_class` exactly equals the current request’s `requested_vehicle_class`; no upgrade, downgrade, or substitution.
4. `pickup_date` and `return_date` exactly equal the current request’s requested dates.
5. `return_date` is not before `pickup_date`; a same-day range is treated as one rental day for local capacity purposes.
6. `pickup_date` is not before the current America/Chicago calendar date at export.
7. `pickup_location` is the seeded Bridgeway location.
8. `daily_rate` equals the current `MIDSIZE` class rate, USD 52.00/day.
9. `confirmed_at` is at or after the request’s `requested_at` and not after the current time.
10. Serviceable `MIDSIZE` capacity is sufficient for the requested date range after counting current `CONFIRMED` holds.

### Capacity

Capacity is class-based, not unit-assigned. Serviceable units are `FleetVehicle` rows of the class with `operational_status: AVAILABLE` at the Bridgeway location; maintenance units do not count. Only current `CONFIRMED` confirmation versions consume capacity; superseded versions and current `CANCELLED` versions do not. Use the reserved period `[pickup_date, return_date)`, with a same-day range treated as one rental day. This half-open convention is a simulator choice because the wire has no pickup/return times.

A request cancellation does not automatically release capacity: the existing `CONFIRMED` confirmation remains current and continues to hold capacity until a `CANCELLED` confirmation version is exported. This avoids telling North Star Collision a reservation is cancelled while another reservation takes the same class. A revision that changes dates must release the old interval and hold the new interval atomically; if the new interval would exceed capacity, the revision is refused and the old version remains current. No overbooking, waitlist, standby, or upgrade path is modeled.

### Versioning, correction, cancellation, replacement

Confirmation v1 has `predecessor_version: null`; later versions use the immediately prior version. `confirmed_at` is fixed across all versions, including cancellations. `claim_id`, `rental_request_id`, and `reservation_id` are fixed across versions. `vehicle_class` and `pickup_location` are fixed across versions: a wrong class or location is a subject/location error under the shared correction policy and requires cancelling the confirmation, then issuing a new confirmation ID with a new reservation ID. `confirmed_at` is an event time; a wrong event time likewise requires cancellation and a new ID. `pickup_date`, `return_date`, and `daily_rate` may change through the version chain. `status` changes only from `CONFIRMED` to `CANCELLED`; a `CANCELLED` confirmation ID is terminal and cannot be revived.

A cancellation version retains the full last current values, changes only `status` to `CANCELLED`, and keeps the original `confirmed_at`. The wire has no `cancelled_at` or reason, so those are local audit fields. A replacement after withdrawal is a new `rental_confirmation_id` v1 with `predecessor_version: null`, a new `reservation_id`, corrected fixed values, and a new `confirmed_at`; the withdrawn confirmation remains in history as `CANCELLED`.

A later request version that changes class requires cancellation and a new confirmation ID because `vehicle_class` is fixed on the confirmation. A later request version that changes dates can be handled by a confirmation revision, or by cancellation and reissue. A later request version that changes only `driver_name` has no confirmation-wire effect; the reservation view can show the current request name. A later request version that changes `vehicle_vin`, `claim_id`, or `requested_at` is illegal and needs a new request ID.

### Time and pricing

Calendar dates are date-only in America/Chicago. All wire timestamps are exact ISO-8601 UTC with `Z`. Do not invent clock skew or future-event tolerance. The illustrative shared request at `2026-04-16T16:00:00Z` and confirmation at `2026-04-16T16:30:00Z` are after the opening instant and must not be seeded as opening records; they become reachable only when the environment clock is at or after those instants. `requested_at` is fixed across request versions; `confirmed_at` is fixed across confirmation versions. Cancellation and revision audit times may be later, but the wire’s `confirmed_at` remains the original confirmation time.

`MIDSIZE` is a fixed reference at USD 52.00 per day. The confirmation carries only `daily_rate`; it carries no total, tax, fees, deposit, insurance, mileage, fuel, or payment. A later class-rate change, if one were introduced outside this core, would not alter existing confirmations; this scenario has no rate-change workflow. An unsent draft with a bad amount is edited or discarded. A sent `daily_rate` that is later found wrong may be corrected only through a later confirmation version whose value is the locked class rate; otherwise cancellation and reissue are required.

### Readback and duplicates

Every imported request version and exported confirmation version is preserved with its raw wire values. Lists and lookups expose every version and mark the current version by highest version number. Currentness never depends on arrival order, timestamp, or list order. An exact duplicate import returns a native error without any write; a same-version different-payload import is also refused without a write. A lower version arriving after a higher version is retained but does not change currentness. Readback lookups should accept at least `rental_request_id`, `rental_confirmation_id`, `reservation_id`, `claim_id`, `status`, and version.

### Simulator choices and limitations

- Suggested opening fleet: eight `MIDSIZE` units, `BR-MID-01` through `BR-MID-08`, all `AVAILABLE` at `LOC-001`. This is a seed choice, not a shared fact; it must leave the shared example feasible.
- `MIDSIZE` is a local class code, not an ACRISS four-character code. Do not map it to `ICAR`, `IDAR`, or another SIPP code, and do not add a SIPP field.
- Pickup and return are at the same Bridgeway location; the wire has no `return_location`.
- A same-day request is treated as one rental day for capacity. Draft may keep this convention or document a stricter same-day refusal, but must not silently change the wire.
- No automatic expiry, no-show, or cancellation at pickup date. A `CONFIRMED` reservation remains current until explicitly cancelled; past dates do not affect future availability.
- No custody inference from dates. A confirmation is a reservation, not a vehicle handoff; Infor’s `Reserved/Confirmed` versus `On Rent/Returned` distinction supports keeping those states out of this environment. [Infor status table](https://docs.infor.com/resrent/12.x/en-us/resrentolh/svz1499969247271-5.html)
- No public Bridgeway API, OpenAPI, SDK, or vendor error envelope is available. Local record/list/pagination/error JSON is left to Draft.

No material conflict was found in the shared brief. Two information gaps are handled locally: the confirmation wire has no `request_version`, so Bridgeway stores the accepted request version in local audit; and the confirmation wire has no `cancelled_at` or cancellation reason, so those remain local audit fields. Neither gap justifies extending the wire.

## 6. Reference Data

| Table | Representative values | Workflow need |
|---|---|---|
| Rental location | `LOC-001`, `Bridgeway Rental`, `815 Civic Center Dr NW, Rochester, MN 55901` | Supplies the exact `pickup_location` string used by the confirmation. |
| Rental class | `MIDSIZE`, `Midsize car`, `52.00` USD/day, active | Supplies the class code and `daily_rate`; the shared reference fixes USD 52.00/day. |
| Fleet | Eight `MIDSIZE` units `BR-MID-01`–`BR-MID-08`, `AVAILABLE`, `LOC-001` | Supplies serviceable capacity for the opening confirmation workflow. Suggested seed only; no unit is assigned on the wire. |

The shared request also carries `claim_id` `CLM-2026-0142`, `vehicle_vin` `1FTFW1E50MFA12345`, and `driver_name` `Dana Whitfield` when it arrives. These are peer wire values, not local policy, claim, customer, or damaged-vehicle master records. Bridgeway does not hold `POL-AUTO-7714`, `SHOP-001`, `FO-1042`, repair estimates, parts orders, payment advices, or rental agreements.

At opening, no rental request, confirmation, reservation, or draft exists. The fleet is fully available. Only `MIDSIZE` is required by the scenario; do not invent additional class codes, rates, locations, or fleet units merely to fill a catalog. The shared illustrative request and confirmation IDs are future business records, not reference rows.

## 7. Response Examples

No verified Bridgeway API response shape exists. There is no public Bridgeway OpenAPI document, SDK model, or vendor error envelope to reproduce. The exact rental request and rental confirmation payloads are supplied in the shared RochesterCollision contract; refer to those examples rather than copying or replacing them. Preserve especially:

- request v1 `predecessor_version: null`, later request versions with the prior version number;
- confirmation v1 `predecessor_version: null`, later confirmation versions with the prior version number;
- `confirmed_at` unchanged across confirmation versions, including `CANCELLED`;
- `status` vocabulary `REQUESTED`/`CANCELLED` for requests and `CONFIRMED`/`CANCELLED` for confirmations;
- `MIDSIZE`, `USD`, `52.0` daily rate, and the exact Bridgeway pickup-location string;
- absence of `request_version`, `driver_name`, `vehicle_vin`, `total_amount`, and `cancelled_at` from the confirmation wire.

Local readback, list, pagination, availability-preview, and error JSON are unverified simulator shapes and are left to Draft.