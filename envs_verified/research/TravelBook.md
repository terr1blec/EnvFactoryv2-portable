## 1. Direction

**TravelBook** — the travel coordinator's rail-and-lodging desk for the Kettler Hall keynote visit: it mirrors SpeakerDesk's visit reference and windows, searches the Chicago→Bloomington corridor rail services and Bloomington hotels, gates time-limited offers behind a revalidation, books/rebooks/cancels rail and lodging against that visit, and publishes the travel booking reference carrying the booked arrival time and hotel address that SpeakerDesk reads back. It fills the "one visit, two provider bookings, one cited reference" gap that no existing environment covers (RailFinder/StayFinder are multi-tenant provider desks for a different corridor; BookingDesk is a pay-and-execute desk behind a TripDesk authorization).

## 2. Overview

One signed-in operator (the conference travel coordinator) works a single keynote visit inside Kettler Hall's 2026 Watershed Practice Forum (Bloomington, Indiana; America/Indiana/Indianapolis; opening instant 2026-07-20T14:00:00Z = 10:00 local). Two connected workflows: (a) **book** — mirror the visit, search corridor rail and Bloomington lodging, revalidate the time-limited offers, book a rail service arriving after 18:00 on Thu 6 Aug and departing before 14:00 on Sat 8 Aug plus the hotel nights of 6–7 Aug, then issue the travel booking reference with booked arrival time and hotel address; (b) **change** — mirror a rail operator timetable-change notice that affects the booked segment, revalidate a replacement offer on the new timetable version, rebook the rail segment, record the later arrival on the travel booking reference (22:15), and keep the lodging room and both nights intact.

Source grounding, stated once: the rail side follows the **GTFS Schedule Reference** (trips, stop_times, calendar, feed_info, Fares v2) and the **GTFS Realtime 2.0 Reference** (Alert, TripUpdate, `effect`/`cause`/`schedule_relationship` enums, epoch-second times), which are public and versioned. Lodging offer semantics follow the **Amadeus for Developers Self-Service API** documentation (Hotel List `GET /v1/reference-data/locations/hotels/by-geocode` and `/by-city`; Hotel Search v3 `GET /v3/shopping/hotel-offers` and `GET /v3/shopping/hotel-offers/{offerId}`; Hotel Booking v2 `POST /v2/booking/hotel-orders`, test environment only). Two documented limitations are carried forward rather than papered over: **no public US intercity rail retail booking API is documented** (Amtrak's public developer surface has historically been status/station oriented; the retail booking and confirmation envelope is unknown), and **Bloomington, Indiana is not on Amtrak's network** — the nearest served station is Indianapolis on the thrice-weekly Cardinal — so the corridor service fixtures here are simulator-local, as are the Bloomington hotel fixtures. Only offer/notice/policy *semantics* are sourced; the record identities, envelopes, and confirmation shapes are simulator-local.

Scope and exclusions: rail and lodging only. TravelBook holds no speaker invitation (SpeakerDesk), no room inventory or seat block (VenueBook), no schedule version (SessionBoard), no roster or headcount (GuestList), no catering order (CateringDesk), no attendee registration (AttendeePortal), no payment instrument or settlement, and no dietary decision — it carries the dietary code on its visit mirror for the desks that use it but never acts on it.

## 3. Entities

**Visit mirror** (`VisitReference`) — TravelBook's copy of the SpeakerDesk fact; travel may not exist without it.
Fields: `visit_reference` (opaque, issued by SpeakerDesk — TravelBook never mints it), speaker name and origin city, `arrival_window` = {earliest local arrival **after 18:00 on 2026-08-06**}, `departure_window` = {latest local departure **before 14:00 on 2026-08-08**}, `dietary_code` (shared set NONE/VEGETARIAN/VEGAN/GLUTEN_FREE/NUT_FREE; opening value VEGETARIAN), `accessibility_code` (NONE/STEP_FREE/WHEELCHAIR_SPACE/SIGN_INTERPRETER; opening value STEP_FREE), meeting needs (KEYNOTE 7 Aug 09:00 Auditorium; ROUNDTABLE 7 Aug 12:30 Room 214 — carried, not owned), `received_at`, `version`/`supersedes`, `status`. Windows are inclusive/exclusive as written ("after", "before") and are the binding constraint on every booking.

**RailStation** — `station_code`, `name`, city/state, IANA `timezone`, `step_free_platform` flag. Grounded in GTFS `stops.txt` (stop_id, stop_name, stop_lat/lon, `stop_timezone`, `wheelchair_boarding`).

**TimetableVersion** — immutable published snapshot: `version`, `feed_start_date`, `feed_end_date`, `published_at`, `status` (current/superseded), `supersedes`. Mirrors GTFS `feed_info.txt` (`feed_version`, `feed_start_date`, `feed_end_date`, `feed_publisher_name`). Every rail offer names the version it was priced against; every change notice names the previous and new versions.

**RailService** (trip) — `trip_id`, `route_id`, direction, origin/destination station codes, `service_calendar` (days of operation; GTFS `calendar.txt` weekday flags plus start/end date), ordered `stop_times` (stop_sequence, station, local `arrival_time`/`departure_time` as HH:MM:SS wall-clock, `pickup`/`drop_off`), `reservation_required`, `accessible`, `timetable_version`. Local wall-clock times carry no offset; the UTC instant is derived from the station timezone (America/Indiana/Indianapolis, EDT/UTC-4 in August) — the same split GTFS static (local HH:MM:SS) and GTFS-RT (epoch seconds) document.

**RailFareProduct / FareRule** — `fare_class` (COACH, BUSINESS), `fare_product_id`, `amount` and `currency` (USD; GTFS Fares v2 `fare_products.amount`/`currency`), `refundable`, `changeable`, `free_cancellation_hours_before_departure`, `refund_percent_before_window`, `refund_percent_inside_window`, `change_fee_usd`. TravelBook applies the rule; it computes no provider refunds.

**RailFareOffer** — time-limited priced quote: `offer_id`, `trip_id`, `service_date`, `fare_class`, `travellers`, `price_usd`, `fare_rule_code`, `timetable_version`, `free_cancellation_deadline`, `expires_at`, `places_remaining`, `availability_status`, `status` (issued/expired/withdrawn), `withdrawal_reason`. This is the value the coordinator carries into a booking and the value a revalidation re-checks.

**RailBooking** — TravelBook's owned purchase record: booking reference, `visit_reference`, `offer_id`, trip/route, `service_date`, origin/destination, scheduled departure and arrival as **both local wall-clock and UTC instant**, `booked_arrival_local` (the fact handed back to SpeakerDesk), coach/seat, `fare_paid_usd`, `fare_rule_code`, `timetable_version_at_booking`, `status` (booked / change_pending / rebooked / cancelled), `revision`, `supersedes`/`superseded_by`, cancellation and refund fields, `created_at`/`updated_at`.

**Hotel** — `hotel_id`, `name`, street address (line, city, state, postal, country), geo coordinates, `distance_from_kettler_hall` (value + unit), `timezone`, `check_in_time`, `check_out_time`, `front_desk_24h`, `step_free_entrance`, `accessible_rooms`, room types with occupancy caps, `status`. Grounded in Amadeus Hotel List results (`hotelId`, `name`, `geoCode`, `address`, `distance`, `amenities`) and hotel-offer `policies.checkInOut`.

**RatePlan** — versioned: `rate_plan_code`, `version`, `label`, `board_type` (ROOM_ONLY/BREAKFAST), `refundable`, `nightly_rate_usd`, `free_cancellation_hours_before_check_in`, `cancellation_penalty_usd`, `min_nights`/`max_nights`, `status`, `superseded_by_version`.

**RoomAvailability** — per hotel, room type and stay date: `rooms_remaining`, `status`, `as_of`, `reason` (append-only observations).

**RoomOffer** — `offer_id`, `hotel_id`, `room_type_code` (+ bed type, category), `rate_plan_code` + `rate_plan_version`, `check_in_date`, `check_out_date`, `nights`, `guests`, `rooms`, `total_usd` (and per-night breakdown), `free_cancellation_deadline` (property-local datetime, no offset), `expires_at`, `available`, `status`, `withdrawal_reason`. Mirrors Amadeus offer fields: `id`, `checkInDate`/`checkOutDate`, `room.typeEstimated`, `guests.adults`, `price.currency`/`price.total`, `policies.cancellation.deadline`, `policies.checkInOut`.

**LodgingBooking** — booking reference, `visit_reference`, `offer_id`, `hotel_id`, **hotel address as booked** (the value handed back), room type, `check_in_date`/`check_out_date`, nights (6 and 7 Aug), guest name, rate-plan version, `total_usd`, `cancellation_deadline`, `status` (booked / late_arrival_noted / cancelled), `late_arrival_expected_local`, revision chain, cancellation/refund fields.

**RailScheduleChange** — TravelBook's mirror of the operator's published notice: `notice_id`, `trip_id`, `service_date`, `previous_timetable_version`, `new_timetable_version`, `schedule_relationship`, `effect`, `cause`, `severity_level`, `header_text`, `description_text`, `active_period_start`/`end`, `published_at`, `status` (published/corrected/retracted), `supersedes`, plus TravelBook-local `matched_rail_booking` and `change_case_status` (open/decided/closed). Field names and enum values follow GTFS-RT `Alert` and `TripUpdate`; the matching key is `trip_id` + `service_date` (`TripDescriptor.tripId` + `startDate`).

**TravelBookingReference** — the handoff record SpeakerDesk cites: `travel_booking_reference` (stable string), `visit_reference`, `rail_booking_reference`, `lodging_booking_reference`, `booked_arrival_local` + UTC instant, `hotel_address`, `revision` (increments when a rebook changes the arrival), `issued_at`, `status` (pending / issued / revised / cancelled).

## 4. Tools

Capability groups; local names, signatures, defaults and envelopes are Draft's.

**Mirror the visit (precondition for everything else).** Record the SpeakerDesk visit handoff — visit reference, arrival and departure windows, dietary and accessibility codes, meeting needs. Refuse a visit reference that is absent, or a duplicate record whose windows contradict the windows already on file (a genuine revision from SpeakerDesk is a new version that supersedes the old, not an overwrite). Read the visit back so the operator can see the windows it must book inside. When SpeakerDesk revises a window or requirement, record the revision and flag any existing booking that no longer fits (it is not silently kept or silently cancelled).

**Rail discovery and offers.** Search corridor services by origin/destination station code, service date, earliest departure local and latest arrival local, issuing one priced, time-limited offer per operating service and fare class in USD with local departure/arrival, `places_remaining`, `timetable_version`, `expires_at` and `free_cancellation_deadline` — the facts the coordinator must have to pick a service that lands after 18:00. Search filters must be able to express the visit window, not just a date. Read one offer back in full; read one service's stop times and the timetable version in force on a given service date plus any governing notice (this is how an empty search result is explained).

**Rail pre-purchase gate.** Revalidate one offer against the clock, offer status, current seat inventory, party size and the timetable version still in force; store the verdict with the expected and confirmed total. Documented analogue: a price/availability re-confirmation step before purchase, and GTFS-RT's own premise that a trip update makes a previously priced schedule stale. A failed verdict is a refusal reason, never a silent reprice.

**Rail booking, rebooking, cancellation.** Book rail against the visit reference and a revalidated offer; derive the booked arrival time from the service's stop time at Bloomington under the timetable version in force (the operator never types an arrival). Refuse when the offer is expired or withdrawn, the revalidation failed or is stale, the party exceeds places, the arrival is not after 18:00 on 6 Aug, or the return departure is not before 14:00 on 8 Aug. Cancel a booking under its fare rule, recording the refund due. Record the operator's timetable-change notice, match it to booked segments by trip and service date, and open a change case. Rebook the rail segment from a replacement offer on the **new** timetable version after a fresh revalidation; the successor booking supersedes the original, which stays readable, and the later arrival is recorded on the travel booking reference.

**Lodging discovery and offers.** Find Bloomington hotels near Kettler Hall by geo radius (or city) with name, address, distance, check-in/check-out times and step-free/accessible-room facts; then issue one time-limited USD room offer per hotel, room type and current rate-plan version for the stay, with total, per-night breakdown and the property-local cancellation deadline. Read one offer back. Revalidate a room offer before purchase (unexpired, still available, rate-plan version current, occupancy within cap) and store the verdict. Update a mistaken availability observation with a later one so a wrong sold-out row is correctable.

**Lodging booking, change, cancellation.** Book lodging against the visit reference and a revalidated offer for check-in 6 Aug and check-out 8 Aug, recording the hotel address as booked; refuse dates that do not cover both nights, an unvalidated or expired offer, or occupancy over the cap. Note a late arrival on a booked lodging record (expected 22:15, front desk 24h) so the room is held without changing the room, the rate or the nights. Cancel a lodging booking under its rate plan. Replace a lodging booking only through a new offer plus a superseding revision.

**Handoff to SpeakerDesk.** Issue the travel booking reference once rail **and** lodging are both booked, carrying the booked arrival time and hotel address plus the two booking references; refuse while either component is missing. Revise it (new revision, same reference string) when a rebook changes the arrival. Correct transcription fields (guest name, notes, a mis-keyed hotel address or booking reference) by appended revision, never by forging a new service or price. Read the travel booking record back and list bookings and change cases.

**Reference data.** Expose the shared code sets this desk validates against (dietary, accessibility, meeting kind), the corridor station codes, fare classes and fare rules, the timetable versions, the hotel/room-type/rate-plan catalogue, and the notice vocabularies (`effect`, `cause`, `schedule_relationship`, `severity_level`).

Omitted deliberately: payments, seat maps, loyalty, multi-city itineraries, availability bulk loads, and any getter that is not needed to discover an identifier, advance state, verify an effect, or recover from a mistake.

## 5. State & Rules

1. **Visit gating.** No search, offer, booking, notice or travel reference exists for a visit whose reference has not been mirrored from SpeakerDesk. TravelBook never mints a visit reference and never widens a window: bookings are constrained by the mirrored arrival window (after 18:00 local on 2026-08-06) and departure window (before 14:00 local on 2026-08-08). *Sourced constraint:* the shared brief. *Simulator choice:* treating the window edges as strict.

2. **Timezone and time representation.** All schedule facts are stated in America/Indiana/Indianapolis local time (EDT, UTC-4 in August) **and** as UTC instants; the two are both stored and must agree, because offer expiry and cancellation deadlines are compared against the opening instant 2026-07-20T14:00:00Z and later workflow instants. GTFS static supplies local HH:MM:SS without offset; GTFS-RT supplies epoch seconds — TravelBook must not mix them.

3. **Offer lifecycle.** issued → expired | withdrawn | consumed. An offer is never edited. Booking requires (a) a stored revalidation verdict for that exact offer, (b) obtained after issuance and before expiry, (c) with the timetable version (rail) or rate-plan version (lodging) still current, and (d) places/rooms still sufficient. Failing any of these is a refusal with a coded reason and a re-search, not a silent reprice.

4. **Arrival derivation, not assertion.** `booked_arrival_local` on a rail booking is the service's scheduled arrival at Bloomington under the timetable version in force; the operator cannot type a different arrival. After a rebook the arrival must equal the replacement service's arrival under the new timetable version (the alternate path's 22:15). A caller assertion that contradicts a known predecessor event (an earlier arrival than the service schedules, or the pre-change arrival after a rebook) is refused.

5. **Rail timetable change.** The operator's notice is keyed by `trip_id` + `service_date` with previous/new timetable versions, `schedule_relationship`, `effect`, `cause`, `severity_level` and an active period (GTFS-RT `Alert`/`TripUpdate`). A notice that matches a booked segment sets that booking to `change_pending` and opens one change case; the original booking is **not** auto-cancelled and the lodging booking is **not** touched. Because the notice changes the timetable version, offers priced against the old version fail revalidation — the coordinator must search the new version, revalidate the replacement, and rebook. Declining to rebook (or no viable replacement) is a cancellation under the fare rule, not an orphaned record.

6. **Lodging stays valid.** A rail change never alters the room type, rate plan, cancellation deadline or the nights of 6 and 7 August. A later arrival is recorded as a late-arrival expectation on the lodging booking (hotel check-in 15:00, 24-hour front desk in the fixtures); the coordinator does not rebook lodging to accommodate a same-day later train. Replacing lodging requires a new offer and a superseding revision with its own reason.

7. **Refund and change terms** come from the fare rule / rate plan recorded on the booking at purchase time (free-cancellation deadline, percentages inside/outside the window, change fee). TravelBook computes the amount due under those terms and records it; it settles nothing.

8. **Corrections and terminal paths.** Mis-keyed references (wrong visit reference, wrong hotel booking reference on the travel record), wrong service date, wrong guest name, a mis-matched timetable notice, a wrong availability row, and a lodging booking made for the wrong nights all have explicit paths: superseding revision, corrected notice link, or cancellation plus replacement. Nothing is deleted; the superseded original stays readable. Unused offers are the only "unsent draft" analogue and simply expire — they never appear as bookings. The terminal states are: travel booking reference issued and revised; rail booking cancelled with refund due; lodging cancelled; change case closed after rebook or cancellation.

9. **Out of scope, asserted once.** Headcount, catering count/time/address, room holds, published schedule versions and invitee registration are other desks' facts and cannot be changed here. The dietary code is carried but not acted on; the accessibility code is carried and — a simulator choice, not a sourced rule — a STEP_FREE visit should select a hotel room type with step-free access.

10. **Unknowns left to Draft.** The rail operator's booking-confirmation shape, seat assignment semantics, the notice transport (GTFS-RT feed vs. bespoke message), and hotel order confirmation fields are unverified; Draft chooses local envelopes and marks them local.

## 6. Reference Data

Prerequisite catalogue, present at opening even though no visit or booking exists (representative entries only):

- **Stations** (GTFS `stops.txt` style): `CHI` Chicago Union Station (America/Chicago), `BLM` Bloomington Kettler (America/Indiana/Indianapolis, step-free platform) — *simulator-local code; Bloomington, IN is unserved by Amtrak in reality.*
- **Timetable versions:** `2026-SUMMER` (feed 2026-06-01→2026-09-30, published 2026-06-15, current), `2026-SUMMER-R1` (published as the change notice's new version, superseding the first).
- **Rail services:** `TRN-406` Chicago 15:55 → Bloomington **18:40** on 2026-08-06 (Thu, runs daily); `TRN-412` Bloomington **10:20** → Chicago 13:05 on 2026-08-08 (Sat); one or two decoy services that fail the windows (e.g. arriving 16:05 on 6 Aug, departing 15:40 on 8 Aug) so the window rule bites.
- **Fare products/rules (USD):** `COACH-FLEX` $64.00 refundable, free cancellation 24h before departure; `COACH-SAVER` $44.00, 50% inside 24h; `BUSINESS-FLEX` $112.00.
- **Hotels near Kettler Hall:** three to four fixtures with street addresses on Bloomington streets, distances in km, check-in 15:00 / check-out 12:00, 24-hour front desk, one with step-free accessible rooms.
- **Room types / rate plans:** KING (max 2), QUEEN-2 (max 4), ACCESSIBLE-KING (step-free, max 2); `FLEX-RO` version 1 at $189/night, free cancellation 48h before check-in; `FLEX-BB` at $219/night with breakfast; one non-refundable `SAVER-RO` at $159/night to exercise the rule.
- **Availability rows** for 2026-08-06 and 2026-08-07 as of 2026-07-20T14:00Z.
- **Shared code sets** (from the brief, used as given): dietary NONE/VEGETARIAN/VEGAN/GLUTEN_FREE/NUT_FREE; accessibility NONE/STEP_FREE/WHEELCHAIR_SPACE/SIGN_INTERPRETER; meeting kind KEYNOTE/ROUNDTABLE/BRIEFING.
- **Notice vocabularies:** GTFS-RT `effect` (e.g. SIGNIFICANT_DELAYS, MODIFIED_SERVICE, NO_SERVICE, DETOUR, OTHER_EFFECT), `cause` (e.g. CONSTRUCTION, MAINTENANCE, WEATHER, TECHNICAL_PROBLEM, OTHER_CAUSE), `schedule_relationship` (SCHEDULED, SKIPPED, CANCELED, NO_DATA, UNSCHEDULED), `severity_level` (UNKNOWN_SEVERITY, INFO, WARNING, SEVERE).

The visit reference, the booked arrival time and the hotel address are **not** reference data: they arrive through the SpeakerDesk handoff and through booking, respectively. The dietary/accessibility sets are shared closed catalogues and must be implemented in full.

## 7. Response Examples

**GTFS static rows (corridor fixture; local wall-clock, no offset):**
```
stop_times.txt: TRN-406,1,CHI,15:55:00,15:55:00 ; TRN-406,2,BLM,18:40:00,18:40:00
fare_products.txt: COACH-FLEX,Coach Flex,64.00,USD
```

**GTFS-RT 2.0 change notice for the booked segment** (documented field names; the values are the scenario's — 18:40→22:15 is `delay: 12900` seconds):
```json
{"header":{"gtfsRealtimeVersion":"2.0","incrementality":"FULL_DATASET","timestamp":1753000000},
 "entity":[{"id":"alert-TRN-406-20260806",
   "alert":{"activePeriod":[{"start":1753000000}],
     "informedEntity":[{"agencyId":"CORRIDOR","routeId":"R-CHI-BLM",
       "trip":{"tripId":"TRN-406","startDate":"20260806"}}],
     "cause":"CONSTRUCTION","effect":"SIGNIFICANT_DELAYS","severityLevel":"WARNING",
     "headerText":{"translation":[{"language":"en","text":"Train 406 delayed; revised Bloomington arrival 22:15"}]},
     "descriptionText":{"translation":[{"language":"en","text":"Timetable 2026-SUMMER-R1 supersedes 2026-SUMMER for this date."}]}}},
  {"id":"tu-TRN-406-20260806","tripUpdate":{
     "trip":{"tripId":"TRN-406","startDate":"20260806","scheduleRelationship":"SCHEDULED"},
     "stopTimeUpdate":[{"stopSequence":2,"arrival":{"delay":12900},"scheduleRelationship":"SCHEDULED"}]}}]}
```

**Amadeus Hotel Offers v3 shape** (abridged from the documented `GET /v3/shopping/hotel-offers` response; note string decimals, `available`, property-local cancellation deadline without offset):
```json
{"data":[{"type":"hotel-offers",
  "hotel":{"type":"hotel","hotelId":"<fixture-id>","name":"<Bloomington property>","cityCode":"<local>",
           "address":{"lines":["<street>"],"cityName":"Bloomington","stateCode":"IN","countryCode":"US","postalCode":"4740x"},
           "rating":"4","distance":{"value":1.2,"unit":"KM"}},
  "available":true,
  "offers":[{"id":"<opaque-offer-id>","checkInDate":"2026-08-06","checkOutDate":"2026-08-08",
    "room":{"typeEstimated":{"category":"SUPERIOR_ROOM","beds":1,"bedType":"KING"}},
    "guests":{"adults":1},
    "price":{"currency":"USD","base":"378.00","total":"378.00"},
    "policies":{"cancellation":{"deadline":"2026-08-04T15:00:00"},
                "checkInOut":{"checkInTime":"15:00","checkOutTime":"12:00"}}}]}],
 "warnings":[]}
```

**Unverified / left to Draft:** the rail operator's booking and rebooking confirmation envelope, the hotel order confirmation (`POST /v2/booking/hotel-orders` is documented only for the test environment and its order body is not a public guarantee), the notice delivery mechanism, and all local record, list, pagination and error JSON. The GTFS and GTFS-RT names above are spec-level and safe to reuse; the Amadeus field names describe offer *semantics* here, not a claim that TravelBook calls Amadeus.