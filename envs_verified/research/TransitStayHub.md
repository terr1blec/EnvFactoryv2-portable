## 1. Direction

`TransitStayHub` — the OTA travel desk of the VitaConcierge ecosystem: dated rail/flight/hotel/venue inventory with a two-phase `held → confirmed` machine and a read-back itinerary manifest for case `USR-2026-309`. It is the only member that owns travel inventory state, so the ecosystem gains a bookable supplier side without duplicating preference memory, dining/delivery, or calendar/policy authority.

## 2. Overview

Operator: OTA travel desk (one signed-in desk operator; no login/session/token/password/`acting_as` surface). Two connected workflows: (a) *search → feasibility → hold → confirm → manifest read-back* for Dr. Lin Wei's 2026-09-25 `SHA-HQ → HGH-EAST` First Class quiet-car/window rail plus one night at `HTL-WESTLAKE-12`; (b) *rebook / cancel* of an already-confirmed booking when the keynote deadline moves earlier or the rail service is delayed, with atomic inventory release and a new manifest version.

Grounding: **no public developer API exists for China Railway (12306) seat inventory or for Chinese domestic OTA rail/hotel supply**, so rail inventory, station gazetteer and seat/commodity codes here are a **simulator adaptation of published China Railway business semantics** (train codes `G…`, seat classes 商务座/一等座/二等座, quiet-carriage service, window-seat letters) — not a vendor contract. Flight/hotel modeling follows the *documented shapes* of Amadeus for Developers' **Flight Offers Search v2** and **Hotel Search v3** reference APIs, and the two-phase hold life cycle follows the IATA **NDC Offer & Order Management** order lifecycle plus the GDS/IATA **ticketing time limit** concept (Resolution 830d). Search filter/pagination ideals are taken from those Amadeus references; TransitStayHub's own request/response envelopes remain simulator-local and are left to Draft.

Scope note: this member does **not** decide preferences, enforce the 3200.00 CNY cap, screen menus, stage deliveries, or commit calendars. It accepts supplier-agnostic constraint values (class, floor, distance, deadline), prices them, and owns only inventory and booking state. Flights and venue tickets are searchable inventory categories but are not booked in the core workflow.

## 3. Entities

**RailServiceOffer** (dated rail inventory; adaptation of China Railway operations)
- `service_code` (e.g. `G7307`; G-series = high-speed EMU), `operating_date` (`2026-09-25`).
- `origin_station_code` / `destination_station_code` (`SHA-HQ`, `HGH-EAST`), resolved against a station gazetteer carrying name, `lat`/`lon`, `timezone` (`Asia/Shanghai`) — `SHA-HQ` 31.1942/121.3206, `HGH-EAST` 30.2908/120.2127.
- `departure_at` / `arrival_at` as Asia/Shanghai local instants with explicit `+08:00` (`2026-09-25T10:48:00+08:00` → `2026-09-25T11:36:00+08:00`); `duration_minutes` derived. Amadeus flight offers return local datetimes **without** offset; TransitStayHub must carry the offset explicitly for determinism (adaptation).
- Seat-class offers keyed by closed class code (`BUSINESS`, `FIRST`, `SECOND`) with `fare_amount` + `currency` (`FIRST` `117.00` CNY on `G7307`), `seats_remaining`, and carriage attributes incl. `QUIET_CARRIAGE` flag; `seat_positions_available` subset of `WINDOW`/`AISLE`/`MIDDLE` (China Railway 3+2 second class uses letters A B C ‖ D F, 2+2 first class A C ‖ D F — **A and F are window seats**).
- Fare rule ref (refund/change tiers, see State & Rules).

**FlightOffer** (search-only category; shape modeled on Amadeus Flight Offers Search v2 `data[]`)
- `carrier_code` + `flight_number`, `origin_airport_iata` / `destination_airport_iata`, `departure_at` / `arrival_at`, `duration`, `stops`, cabin in Amadeus' `travelClass` vocabulary (`ECONOMY`, `PREMIUM_ECONOMY`, `BUSINESS`, `FIRST`), `price.total` + `currency` (CNY), `refundable`. Note: `SHA-HQ`/`HGH-EAST` are railway stations, not airports; the Shanghai–Hangzhou corridor has no scheduled air service, so a flight search on this case legitimately returns an empty list — flight fixtures must use real airport pairs (SHA/PVG → other cities) and are **local fixtures only**.

**HotelPropertyOffer** (dated room inventory; shape modeled on Amadeus Hotel Search v3 offers)
- `hotel_code` (`HTL-WESTLAKE-12`), name, city, `lat`/`lon`, `distance_km` to a named anchor POI (1.1 km to `POI-HZ-SUMMIT`; static reference value that must agree with GeoChronoEngine's Haversine result), star rating, check-in/check-out times (China practice ~14:00 / 12:00 — local fixture).
- Room offer per stay date range (`2026-09-25` → `2026-09-26`): `room_type`, `floor` (`14`), `smoking_allowed` (`false`), `quiet_room` (`true`), `beds`, `rate_total` + `currency` (`1180.00` CNY for the night, whether tax-inclusive per Amadeus' `price.total` convention is a Draft choice to state), `rooms_remaining`, `cancellation_policy` (`refundable` flag + deadline + penalty, mirroring Amadeus v3 `policies.refundable.cancellations[]`).

**VenueInventory** — venue/attraction code (`POI-HZ-SUMMIT`), date, entry slot capacity and price. Search-only in this workflow; no venue booking step is required.

**TravelBooking / ItineraryManifest** (the case record this member owns)
- Local `booking_ref`, `principal_ref` (`USR-2026-309`), `coordinator_ref` (`CON-SH-04`), `status` ∈ `held` | `confirmed` | `cancelled` (+ derived `expired`), `version` (int, starts 1, +1 per rebook), `created_at`, `updated_at`, `hold_expires_at` (present only while `held`; `null` once confirmed), `segments[]`, `total_amount` + `currency` (`1297.00` CNY for rail + hotel), `traveler` object (`principal_ref`, `full_name` "Dr. Lin Wei").
- `segments[]` entry: `segment_id`, `segment_type` (`rail` | `flight` | `hotel` | `venue`), supplier code + date(s), class/cabin, `assignment` (`carriage`+`seat` e.g. `03`/`12A`, or `room`+`floor`), `amount`, `currency`, `fare_rule`, and — after a rebook — `replaced_by` / `replaces` lineage plus `change_reason`.
- The manifest read-back is this record projected for the confirmed state; it exposes the arrival instant `2026-09-25T11:36:00+08:00` and the hotel desk (`HTL-WESTLAKE-12`) that LocalLifeBox consumes for the 18:00 delivery, and the `1297.00` CNY travel subtotal that CalendarGuard combines with 560.00 + 96.00 = 1953.00 against the 3200.00 cap.

## 4. Tools

Eight operations, all deterministic, no payment capture, no preference inference, no policy clearance.

**`search_rail_and_flights`** — read-only. Inputs: `origin_code`, `destination_code`, `travel_date` (`2026-09-25`), `mode` filter (`rail` | `flight` | `both`), optional constraints `travel_class`, `quiet_carriage` (bool), `seat_position`, `earliest_departure`, `required_arrival_by` (`2026-09-25T12:22:00+08:00`), `sort`. Effect: returns matching offers, each annotated with `arrival_slack_minutes` and feasibility hint against `required_arrival_by`. No inventory mutation. Refusals: unknown station/airport code, date in the past relative to the member's pinned `current_time` (`2026-09-24T01:00:00Z`), unsupported class code. Expected shape of the case result: `G7307` (10:48→11:36, FIRST 117.00 CNY, quiet car, window) feasible; `G7315` (11:52→12:40) present but infeasible against the 12:22 bound.

**`search_hotels_and_venues`** — read-only. Inputs: `anchor_poi` (`POI-HZ-SUMMIT`), `check_in`/`check_out` (`2026-09-25`/`2026-09-26`), `guests`, `category` (`hotel` | `venue`), constraints `min_floor` (`10`), `nonsmoking_only`, `quiet_only`, `max_distance_km` (`2.5`). Effect: returns offers with distance, floor, smoking/quiet flags, rate, cancellation policy, availability; each carries an explicit `constraint_match` list so a mismatch is observable rather than silently filtered. Constraint values are *supplied* — the desk does not derive them from a preference profile.

**`check_transfer_feasibility`** — read-only computation, the workflow's pivotal operation. Inputs: `arrival_at` (or the rail `service_code`), `required_arrival_by` (`2026-09-25T13:30:00+08:00` keynote check-in), `transfer_minutes` (`68` = 38 base drive + 15 weather + 15 station exit, per GeoChronoEngine), optional `minimum_connection_minutes` for rail-to-rail at the same station. Effect: `latest_acceptable_arrival` (`12:22:00+08:00`), `slack_minutes`, `feasible` boolean. Refusals: negative/zero `transfer_minutes`, unknown station/POI code, deadline already in the past. Expected results: `G7307` feasible with 46 minutes slack; `G7315` infeasible (`12:40` > `12:22`, −18 minutes).

**`hold_travel_inventory`** — first phase. Inputs: `principal_ref`, `traveler` name, one or more items (`rail`: service code, date, class, `seat_position`; `hotel`: hotel code, stay dates, room attributes incl. floor/quiet/non-smoking), optional `required_arrival_by`. Effect: creates a `held` booking, **decrements** the dated seat/room counts, returns `booking_ref`, `status: "held"`, `hold_expires_at`, provisional assignments, `total_amount`/`currency`. Refusals: `SOLD_OUT`, `CONSTRAINT_VIOLATION` (no quiet-car window seat, no ≥10F non-smoking room), `ARRIVAL_BOUND_VIOLATION`, `DEPARTURE_IN_PAST`, `DUPLICATE_HOLD` (same principal + service + date already held/confirmed), unknown code. Rationale for the two-phase design: mirror the NDC order-created-but-not-paid state carrying a payment/ticketing time limit, after which the order auto-cancels and inventory returns to sale.

**`confirm_travel_booking`** — second phase. Input: `booking_ref`. Effect: `held → confirmed`, finalizes seat/room assignment (e.g. carriage 03 seat 12A; room on 14F non-smoking), sets `hold_expires_at` to `null`, fixes `version`, returns the manifest. Behaviour: idempotent success (unchanged manifest) when already confirmed; refusals `HOLD_NOT_FOUND`, `HOLD_EXPIRED`, `BOOKING_CANCELLED`.

**`rebook_travel_segment`** — confirmed-state replacement. Inputs: `booking_ref`, `segment_id`, replacement service code + class/position (or replacement room), `required_arrival_by` when the deadline changed, `reason_code` (`weather_delay` | `deadline_advanced` | `desk_correction`). Effect: atomic — reserves new inventory, releases old, increments `version`, records lineage and `price_delta` (new − old, CNY), returns the new manifest. Refusals: `BOOKING_NOT_CONFIRMED`, `NO_INVENTORY`, `CONSTRAINT_VIOLATION`, `ARRIVAL_BOUND_VIOLATION` (e.g. any replacement arriving after the recomputed bound), `SAME_SERVICE`, missing `reason_code`. No delay feed exists in this environment, so the delay/earlier-deadline trigger is an **operator-supplied reason plus a recomputed bound from GeoChronoEngine** — a local adaptation, not a vendor feature.

**`cancel_travel_booking`** — Inputs: `booking_ref`, `reason`, optional `segment_id` (partial cancel). Effect: releases inventory back to the dated counts, computes `refund_estimate` from the fare/cancellation rule, sets `cancelled` (with `cancelled_at`), keeps the record readable. Refusals: `BOOKING_NOT_FOUND`; `ALREADY_CANCELLED` handled idempotently when reason matches, otherwise reported as a conflict.

**`get_itinerary_manifest`** — read-only. Inputs: `principal_ref` (`USR-2026-309`) or `booking_ref`. Effect: returns the case's current booking(s) with status, segments, assignments, `total_amount`, `currency`, `version`, `hold_expires_at`, `updated_at`. This is the object LocalLifeBox (arrival time, hotel desk) and CalendarGuard (travel subtotal, segment times) mirror; it is a projection only and never mutates bookings.

## 5. State & Rules

- **Lifecycle (local state machine, adapted from NDC order management).** `(none) → held` (hold decrements inventory) `→ confirmed` (inventory committed, manifest issued); `held → cancelled | expired` (inventory restored); `confirmed → confirmed@version+1` via rebook (old segment released, new reserved, atomic); `confirmed → cancelled` (inventory restored, refund estimate). Confirm on the same `held` booking is idempotent. Inventory can never be oversold: a seat/room is counted against `seats_remaining`/`rooms_remaining` while held and while confirmed.
- **Hold time limit.** Source concept: IATA/GDS ticketing time limit (Res. 830d) and NDC orders that expire when unpaid. Local choice: a deterministic TTL from the member's pinned `current_time` (`2026-09-24T09:00:00+08:00`), exposed as `hold_expires_at`. Draft must choose a TTL long enough that the whole main workflow (`hold` then `confirm` at the same pinned instant) succeeds and short enough to be observable — e.g. 60 minutes — and treat "expired" only as `current_time > hold_expires_at`, never by wall clock. Exact TTL is a **simulator choice**, not a vendor fact.
- **Arrival-bound rule (authoritative for accept/reject).** Feasible iff `arrival_at_at_station + transfer_minutes ≤ required_arrival_by`. With the GeoChronoEngine figures (68 min; `13:30` deadline) the latest acceptable `HGH-EAST` arrival is `12:22:00+08:00`; `G7307` (11:36) passes with 46 minutes slack, `G7315` (12:40) fails by 18 minutes and must not be held/confirmed/rebooked for this case. The desk consumes the bound and the transfer minutes as inputs; it does not compute Haversine distances or weather buffers itself.
- **Constraint application (not preference ownership).** Class/quiet-car/window and floor/quiet/non-smoking/≤2.5 km constraints are passed in as values and matched against inventory attributes; a mismatch is refused or reported as `constraint_match` failure. `First Class, Quiet Car, Window` and `non-smoking floor ≥ 10, ≤ 2.5 km from POI-HZ-SUMMIT` are the values PrefMemoryHub supplies; TransitStayHub never infers them.
- **Money.** All amounts CNY with 2-decimal strings; travel subtotal for the case = `117.00 + 1180.00 = 1297.00` CNY. This member **does not** enforce the 3200.00 CNY cap or any dietary/safety policy (CalendarGuard's authority) — it only reports its own subtotal so peers can total 1953.00.
- **Cancellation/refund rules.** Rail refund tiers follow China Railway's published passenger refund scale (free well ahead of departure, escalating penalty bands inside 48/24 hours, small flat fee within 24 hours); **exact band boundaries and percentages are marked unverified here** and should be encoded as an explicit local `fare_rule` table rather than asserted as vendor API behaviour. Hotel `HTL-WESTLAKE-12` uses a local fixture policy (refundable until a stated deadline on the arrival day, penalty thereafter; non-refundable rate variant optional). A `held` booking cancellation incurs no fee.
- **Temporal rules.** Departures/stays must be in the future of the pinned `current_time` (all 2026-09-25 services qualify). Rail search is by operating date; the hotel stay requires both nights `2026-09-25` and `2026-09-26` available. No clock skew and no early processing of future events.
- **Correction coverage.** A hold created with a wrong date, wrong traveler name, wrong service, or wrong room attributes is corrected by `cancel_travel_booking` on the held record and a fresh hold — held records are never edited in place. A confirmed segment is corrected only by `rebook_travel_segment` (lineage preserved, version incremented); if the rebook itself was wrong, rebook again from the latest version. Unsent/never-confirmed holds simply expire or are cancelled and must not appear as booked travel. A confirmed booking cancelled because it is known-wrong does not need to be "used"; it is retired with its refund estimate visible.
- **Duplicate/mistaken identity.** A duplicate hold for the same principal + service + date is refused rather than merged; a hold for another principal does not satisfy `get_itinerary_manifest` for `USR-2026-309`.
- **Conflicts with the brief:** none found. (Note: the brief has the desk both search "against the schedule bound" and call `check_transfer_feasibility`; treated as a convenience annotation in search plus the authoritative check in the feasibility tool, not a second rule source.)

## 6. Reference Data

Prerequisite lookups the workflows need (seed values only, not a closed eligibility catalog):

**Stations / anchor POIs** — `SHA-HQ` Shanghai Hongqiao Railway Station (31.1942, 121.3206); `HGH-EAST` Hangzhou East Railway Station (30.2908, 120.2127); `POI-HZ-SUMMIT` West Lake Tech Summit Venue (30.2645, 120.1512) used as distance anchor. Airports for flight mode: `SHA`, `PVG`, `HGH`. Timezone `Asia/Shanghai`, currency `CNY`.

**Rail services, 2026-09-25 (adaptation; only G7307/G7315 are fixed by the brief)** — `G7307` SHA-HQ 10:48 → HGH-EAST 11:36, FIRST 117.00 CNY, quiet-carriage inventory with window seats; `G7315` SHA-HQ 11:52 → HGH-EAST 12:40, FIRST fare is a local fixture (not fixed by the brief). At least one **earlier** service fixture (departing before 10:48, arriving well before 12:22) is needed for the alternate rebook path — local fixture, invented schedule, must be labelled as such.

**Seat classes / positions** — `BUSINESS` 商务座, `FIRST` 一等座, `SECOND` 二等座; positions `WINDOW` (A/F), `AISLE` (C/D), `MIDDLE` (B).

**Hotel** — `HTL-WESTLAKE-12`: Hangzhou, 1.1 km to `POI-HZ-SUMMIT`, 14F non-smoking quiet room, 1180.00 CNY/night, 1 room available for `2026-09-25 → 2026-09-26` (a second room type / higher-floor variant is optional local fixture).

**Room attribute codes** — `NON_SMOKING`, `QUIET_ROOM`, `HIGH_FLOOR` (floor ≥ 10), used to map the supplied preference values.

**Policy codes** — `REFUNDABLE_UNTIL`, `NON_REFUNDABLE`, `PARTIAL_REFUND`, plus rail refund-tier table (see rules) and reason codes `weather_delay` / `deadline_advanced` / `desk_correction`.

**Opening state** — at `2026-09-24T01:00:00Z` no booking exists for `USR-2026-309` (no held, confirmed or cancelled records); `G7307`, `HTL-WESTLAKE-12` and the earlier fixtures are on sale with unsold inventory; `G7315` is on sale but inadmissible for this case's bound.

## 7. Response Examples

**Source limitation:** China Railway seat inventory, Chinese OTA rail/hotel supply and any "hold" rail API are not publicly documented, so **no verified rail response shape exists**. Local record/list/pagination/error JSON for TransitStayHub is left to Draft; the established business fields above (service code, `+08:00` instants, class code, quiet-car flag, seat position, fare, hold expiry, booking status/version, assignment, manifest totals) are the contract that matters.

Verified-shaped references that inform the modeling (Amadeus for Developers reference docs, Flight Offers Search v2 and Hotel Search v3; field names follow the published schemas, abbreviated):

```
// Flight Offers Search v2 — GET /v2/shopping/flight-offers (abridged)
{ "meta": { "count": 1 },
  "data": [ { "type": "flight-offer", "id": "1",
    "itineraries": [ { "duration": "PT2H5M",
      "segments": [ { "departure": { "iataCode": "SHA", "at": "2026-09-25T10:48:00" },
                      "arrival":   { "iataCode": "HGH", "at": "2026-09-25T12:53:00" },
                      "carrierCode": "MU", "number": "5643",
                      "duration": "PT2H5M", "numberOfStops": 0 } ] } ],
    "price": { "currency": "CNY", "total": "117.00", "base": "98.00", "grandTotal": "117.00" },
    "travelerPricings": [ { "travelerId": "1", "fareDetailsBySegment": [
      { "segmentId": "1", "cabin": "FIRST", "class": "C" } ] } ] } ] }
```
Note the documented behaviour that `departure.at` is **local datetime without an offset** — TransitStayHub deliberately carries `+08:00` explicitly instead (adaptation, keeps comparisons deterministic).

```
// Hotel Search v3 — GET /v3/shopping/hotel-offers (abridged)
{ "data": [ { "type": "hotel-offers",
    "hotel": { "hotelId": "HTL-WESTLAKE-12", "name": "...", "cityCode": "HGH",
               "latitude": 30.26, "longitude": 120.16 },
    "available": true,
    "offers": [ { "id": "…", "checkInDate": "2026-09-25", "checkOutDate": "2026-09-26",
      "roomQuantity": 1,
      "room": { "typeEstimated": { "category": "DELUXE_ROOM", "beds": 1, "bedType": "KING" } },
      "guests": { "adults": 1 },
      "price": { "currency": "CNY", "total": "1180.00" },
      "policies": { "refundable": { "cancellationRefund": "…",
        "cancellations": [ { "deadline": "2026-09-24T18:00:00+08:00", "amount": "0.00" } ] } } } ] } ] }
```
Differences to note for Draft: Amadeus exposes hotel availability as an `available` boolean plus per-offer policies rather than a remaining-room count, and hotel offers are date-scoped rather than per-night inventory — the simulator may keep an explicit `rooms_remaining` (local extension) since overbooking refusal is part of this member's behaviour.

Order-lifecycle grounding (IATA NDC Offer & Order Management, e.g. schema 21.3, and IATA Resolution 830d ticketing time limit): an order may be created and held without payment and carries a **time limit** after which it is auto-cancelled and the inventory returns to sale; subsequent changes use a re-shop/order-change flow and cancellation uses order-cancel. Element-level paths are not asserted here (**unverified**) — only the `held → confirmed`/`rebook`/`cancel` semantics and the existence of an expiring time limit are relied upon.