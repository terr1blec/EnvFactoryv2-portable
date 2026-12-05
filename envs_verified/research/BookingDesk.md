## 1. Direction

**BookingDesk** — the TravelClub trip leader's purchase-execution desk for one member's Buffalo→Toronto weekend trip: it receives the coordinator's accepted-itinerary authorization, revalidates the accepted rail/flight/lodging offers with each provider, executes separate rail, flight and lodging reservations against the member's saved payment method, and owns the change/cancellation status when a rail timetable change invalidates the booked connection.

## 2. Overview

The operator is the club's trip leader / booking agent in Buffalo. The two connected workflows are (a) **authorized purchase**: revalidate → create three component reservations → request payment on the authorized method → confirm, then hand references and USD amounts back to TripDesk; and (b) **forced change**: receive a RailFinder schedule-change notice that removes the booked connection, let the coordinator authorize or decline a replacement (which may also require a different room), then rebook the rail (and lodging) reservation or cancel the rail reservation and record the refund due under the fare rule.

Source grounding is split, and the split matters:

- **Flight and lodging reservation creation is grounded in a documented vendor contract**: Amadeus for Developers *Flight Create Orders v1* (`POST /v1/booking/flight-orders`), *Flight Order Management* (`GET`/`DELETE /v1/booking/flight-orders/{flightOrderId}`) and *Hotel Booking v3* (`POST /v3/booking/hotel-bookings`). The `AirOffers` and `StayFinder` members already use Amadeus offer semantics (`offer_id`, `fare_rule_code`+version, `rate_plan_code`+version, `last_ticketing_date`, `instant_ticketing_required`, `number_of_bookable_seats`), so BookingDesk is the same consolidator's booking side.
- **Rail reservation has no verifiable public booking API.** Rail retail booking APIs (SilverRail, Trainline partner, operator B2B) are partner-only and undocumented publicly. The rail reservation is therefore a **simulator-local model grounded in business evidence**: the RailFinder offer's `trip_id` + `service_date` + `timetable_version` identity and its `fare_rule_code` refund/change terms, plus GTFS/GTFS-Realtime semantics for matching a published notice to a booked trip. It is labelled an adaptation, not a vendor endpoint.
- **Payment is not BookingDesk's record.** MemberWallet owns tokens, the documented CAD→USD rate and payment/refund records; BookingDesk requests an authorization and records the returned reference and status.

**Scope exclusions (stated once):** no offer search, fare/rate publication, availability, timetable publication or schedule-notice publication (RailFinder, AirOffers, StayFinder own those); no itinerary acceptance, budget, deadline, document clearance or authorization issuance (TripDesk owns those; BookingDesk consumes them); no payment/refund records or saved-method tokens (MemberWallet); no admission orders (AdmissionDesk). BookingDesk does not own member identity — it books the traveller named in the authorization.

## 3. Entities

### BookingAuthorization (received handoff; single use)
The trip leader's working copy of TripDesk's issued authorization, registered when the coordinator accepts the itinerary. It is the only thing that permits purchase.

| field | type / notes |
|---|---|
| `authorization_reference` | TripDesk-issued identifier; the join key BookingDesk returns in its readback. |
| `trip_case_reference` | TripDesk case key; lookup key used by the trip leader ("retrieves that authorization by the trip-case reference"). |
| `member_reference`, `traveller_name`, `party_size` | identity facts from the handoff; BookingDesk never invents identity. |
| `budget_usd` | member budget in USD (comparison/purchase currency). |
| `currency` | `"USD"` — member currency; all BookingDesk amounts it reports are USD. |
| `arrival_deadline` | `2026-09-18T16:00:00-04:00` (America/New_York, same EDT offset as Toronto on the trip dates). |
| `document_clearance` | passport number, issuing country, expiry, `checked_at`, status; must be valid through `2026-09-20`. |
| `payment_method_reference` | MemberWallet saved-method token; the **only** method BookingDesk may charge under this authorization. |
| `accepted_offers` | exactly one rail, one flight and one lodging reference, each with its provider-owned price and version identity (see below). |
| `issued_at`, `status`, `consumed_at` | status lifecycle is a local choice (see §5). |

Accepted-offer sub-records, preserving provider fields:
- rail: `provider_offer_id` (RailFinder `offer_id`), `provider_currency` (CAD), `provider_amount`, `trip_id`, `service_date`, `timetable_version`, `departure_at`/`arrival_at` (absolute instants, station local time zones), `fare_class`, `travellers`, `fare_rule_code`, `free_cancellation_deadline`, `offer_expires_at`.
- flight: `offer_id`, `price{currency,total}`, `fare_rule_code` + `fare_rule_version`, `itineraries` (departure/arrival per segment, IANA zones), `last_ticketing_date`, `instant_ticketing_required`, `number_of_bookable_seats`, offer expiry.
- lodging: `offer_id`, `price{currency,total}`, `rate_plan_code` + `rate_plan_version`, `check_in_date`/`check_out_date`, `nights`, `rooms`, `room_type_code`, `hotel_id`, `free_cancellation_deadline`, offer expiry.

### OfferRevalidation (evidence record)
Per authorization and component, the provider's pre-purchase verdict recorded by the trip leader after calling the provider's own revalidation operation (`RailFinder.revalidate_offer`, `AirOffers.revalidate_flight_offer`, `StayFinder.revalidate_room_offer`). Fields: `authorization_reference`, `component`, `provider`, `provider_offer_id`, `checked_at`, `result`, `confirmed_total`, `confirmed_currency`, `version_checked` (timetable version / fare-rule version / rate-plan version), `reasons[]`. BookingDesk stores the verdict; it does not re-derive provider availability itself.

### Reservation (owned record; one per component)
| field | notes |
|---|---|
| `reservation_reference` | BookingDesk's own reference; the value TripDesk mirrors. |
| `component` | `rail` \| `flight` \| `lodging`. |
| `trip_case_reference`, `authorization_reference` | provenance. |
| `provider`, `provider_offer_id` | which provider record was purchased. |
| `provider_order_reference` | the provider's order identifier: Amadeus flight-order `id` for flight, hotel-booking `id` for lodging; rail retailer booking reference (adaptation). |
| `associated_records[]` | flight/lodging provider record locators (`reference`, `originSystemCode`, `creationDateTime`) as returned by the provider. |
| `travellers[]` | name, date of birth, contact, passport document as supplied at purchase. |
| `service` | rail: `trip_id`, `service_date`, `timetable_version`, `departure_at`, `arrival_at`, `fare_class`; flight: segments with local times and zones, `cabin`; lodging: `hotel_id`, `room_type_code`, `check_in_date`, `check_out_date`, `rooms`. |
| `provider_amount`, `provider_currency` | as charged by the provider (CAD). |
| `conversion` | `rate: 0.73`, `rate_as_of: 2026-07-20`, `usd_amount` (rounded to cents). |
| `fare_terms` | rail `fare_rule_code`; flight `fare_rule_code` + `fare_rule_version`; lodging `rate_plan_code` + `rate_plan_version`, plus the cancellation deadline and penalty/refund fields resolved from that version. |
| `status` | lifecycle in §5. |
| `revision`, `supersedes`, `superseded_by` | append-only chain; a replacement connection or room is a new revision, the old one stays readable. |
| `payment_reference`, `payment_status` | MemberWallet's reference and status. |
| `cancellation` | `cancelled_at`, `reason`, `fare_rule_applied`, `refund_due_usd`, `refund_reference`. |

### PaymentRequest (request record; MemberWallet owns the payment)
`request_reference`, `authorization_reference`, `reservation_references[]`, `method_reference`, `amount_usd`, `requested_at`, `status`, `payment_reference`, `payment_status`, `amount_authorized_usd`, `decline_reason`. A request may cover one or several reservations of the same authorization; a reservation may appear in only one open request. Refunds are recorded against the originating request/reservation.

### ScheduleChangeCase (BookingDesk's change record)
`change_reference`, `trip_case_reference`, `rail_reservation_reference`, RailFinder `notice_id`, `previous_timetable_version`, `new_timetable_version`, `schedule_relationship`, `effect`, `published_at`, `decision_deadline`, `summary`, `matched_at`, `status`, plus the coordinator's `decision`, `decided_at`, `reason`, `replacement_rail_offer_id`, `replacement_lodging_offer_id`, and the resulting reservation references and cost delta in USD.

## 4. Tools

Verified source operations are cited; BookingDesk-local operations are workflow capabilities whose local names/signatures/envelopes Draft settles.

**Discovery and readback**
- **`register_booking_authorization`** — records the TripDesk handoff for a trip case (fields in §3). Precondition: the case reference, accepted rail/flight/lodging offer references, budget, arrival deadline, document clearance and payment-method reference must all be present; an authorization for a trip case that already has a live one is refused. No reservation or charge is created.
- **`get_booking_authorization`** — resolves by `authorization_reference` **or** `trip_case_reference` (the shared workflow's lookup key). Returns the accepted offers, budget, deadline, clearance, method and whether the authorization is still usable.
- **`list_booking_authorizations`** — filtered by `trip_case_reference` and status, for recovering a handoff.
- **`get_reservation`** — full record: provider order reference, associated records, service details, provider and USD amounts, fare/rate terms, revision chain and corrections, payment and cancellation/refund status.
- **`list_reservations`** — by `trip_case_reference`, `component`, `status`.
- **`get_booking_summary`** — the coordinator-facing readback TripDesk mirrors: per component reservation reference, provider order reference, status, USD amount, payment reference/status, refund, open change case; plus travel totals, remaining budget and overall confirmation state. This is the source for TripDesk's `record_booking_result` values (refer to the supplied contract for that payload; BookingDesk does not restate it).
- **`get_reference_data`** — the closed vocabularies and the documented rate in §6.

**Purchase**
- **`record_offer_revalidation`** — stores a provider verdict for one accepted offer (fields in §3). The latest record for an offer governs; a non-confirmed latest verdict blocks purchase of that offer. Not a provider call itself — the trip leader runs the provider's revalidation and records the outcome.
- **`create_reservation`** — one operation with a `component` discriminator (`rail` | `flight` | `lodging`), because each component has a different provider order contract (see Response Examples for the two documented ones). Inputs: `authorization_reference`, the accepted offer reference, travellers, component-specific service details, and (flight) the passport document plus ticketing option. Effects: creates the provider order, stores `provider_order_reference` and associated records, records provider amount and the 0.73 conversion, sets status `pending_payment`. Refusals are listed in §5.
- **`request_payment`** — sends the selected method and USD amount to MemberWallet for the listed reservations; creates a `PaymentRequest` with status `requested`. Refuses a method other than the authorization's `payment_method_reference`, an amount that does not equal the sum of those reservations' USD amounts, or a reservation already in an open request.
- **`record_wallet_result`** — records MemberWallet's answer for a request: `payment_reference`, `status` (authorized/declined), `amount_authorized_usd`, reason; on authorized the covered reservations become `confirmed`, on declined they stay `pending_payment` and must be cancelled.

**Correction and cancellation**
- **`correct_reservation`** — appends a revision with a reason for transcription fields only: traveller contact details, passport document fields as supplied, notes, and a mis-keyed provider order reference. It cannot change component, offer reference, service dates/times, amounts, fare terms or status — those require a change or cancellation path. Refused once the reservation is `cancelled`.
- **`cancel_reservation`** — cancels with the provider (`DELETE /v1/booking/flight-orders/{flightOrderId}` for flights; hotel-booking cancellation for lodging; retailer cancellation for rail — adaptation), computes `refund_due_usd` from that reservation's stored fare/rate terms, sets status `cancelled`, and raises a refund request for MemberWallet. Refuses a reservation already `cancelled` or `replaced`; a non-refundable fare yields `refund_due_usd = 0` with the rule recorded, not an error.

**Change handling**
- **`record_schedule_change`** — records a RailFinder notice against a booked rail reservation, matched on `trip_id` + `service_date` (RailFinder's stated join key) and naming the previous/new timetable versions. Effect: opens a `ScheduleChangeCase`, marks the rail reservation `change_pending`. Refuses a notice whose trip/date matches no reservation, or a duplicate notice id for the same case.
- **`decide_schedule_change`** — records the coordinator's `authorize`/`decline` with the replacement rail offer (and replacement lodging offer if check-in moves). On `authorize` it validates that the replacement keeps arrival at or before `2026-09-18T16:00:00-04:00` and keeps travel totals within `budget_usd` at the documented rate, else refuses the authorization. On `decline` it cancels the rail reservation and raises the refund per §5.
- **`rebook_rail_reservation`** — creates the successor rail reservation from an authorized replacement offer: requires a confirmed revalidation for the replacement offer and its new `timetable_version`; supersedes the original revision, records the cost delta in USD and raises the additional charge or refund request.
- **`change_lodging_reservation`** — creates the successor lodging reservation when the rail change moves check-in or needs a different room; requires a confirmed revalidation of the replacement room offer; supersedes the original and records the delta.

**Terminal path for an unused handoff**
- **`record_authorization_withdrawal`** — records that TripDesk voided an authorization; BookingDesk then refuses any further purchase against it. (TripDesk's `void_booking_authorization` remains the owner of that act; this is BookingDesk's local read of it.)

## 5. State & Rules

**Authorization gate (all sourced from the shared workflow/brief unless marked).**
1. Purchase requires a registered authorization whose status is usable. A consumed, withdrawn or expired authorization refuses every purchase (single use, one booking run covering the accepted components).
2. Only the offers named in the authorization may be purchased; a component with no accepted offer, or an offer reference that differs from the accepted one, is refused.
3. Purchase requires `document_clearance` valid for the travel dates 18–20 September 2026 (a valid passport is required for cross-border travel); expired clearance refuses the booking.
4. The payment method must equal the authorization's `payment_method_reference`; any other method needs a new TripDesk authorization (brief: "BookingDesk cannot charge a different method without a new authorization from TripDesk").
5. Travel totals (rail + flight + lodging, at 0.73 USD/CAD, rounded to cents) must not exceed `budget_usd`; a reservation that would exceed it is refused before a provider order is created. BookingDesk reports remaining budget; admission cost is AdmissionDesk's/TripDesk's and is not netted here.
6. Rail and flight arrival must be at or before `2026-09-18T16:00:00-04:00`; a booking that would arrive later is refused.

**Revalidation gate.** A component may only be booked on the latest recorded revalidation for its offer, and only if that result is `confirmed`. If the confirmed total differs from the registered `provider_amount`/`price.total`, the offer has changed: BookingDesk refuses and the coordinator must re-accept in TripDesk (simulator rule grounded in the provider contract's offer-expiry/price-change behaviour, e.g. Amadeus segment-sell failure). Expired or withdrawn offers, and offers whose `version_checked` is not the version now in force, are refused. BookingDesk never infers availability from another environment's data.

**Reservation lifecycle (local catalog).** `pending_payment` → `confirmed` (on authorized payment) → `change_pending` (schedule change open) → `replaced` (successor revision created) or `cancelled`. A declined payment leaves the reservation `pending_payment` and it must be cancelled; a refused provider order creates no reservation. Provider order references are immutable; corrections only append revisions.

**Cancellation and refund rules, per component's own stored terms** (the provider computes no refunds; BookingDesk applies the rule and MemberWallet records the money):
- rail: RailFinder fare rule — `free_cancellation_hours_before_departure`, `refund_percent_before_window`, `refund_percent_inside_window`; non-refundable ⇒ zero refund.
- flight: AirOffers fare rule version — `refundable`, `refund_penalty_amount`, `free_cancellation_hours_before_departure`, `penalty_applies_inside_hours`.
- lodging: StayFinder rate plan version — `refundable`, `free_cancellation_hours_before_check_in`, `cancellation_penalty_amount`, `penalty_applies_inside_window`.
The rule version used is the one the reservation recorded, not the version now published.

**Change rules.**
- A notice is matched to a reservation on `trip_id` + `service_date`; the rail reservation goes `change_pending` and a case opens with the notice's `decision_deadline`.
- An `authorize` decision is refused if the replacement arrival is after the deadline, or if travel totals after replacement exceed `budget_usd`. The replacement must itself be revalidated (`confirmed`) before it is rebooked; a replacement offer is never booked on the original offer's revalidation.
- `decline` cancels the rail reservation and records the refund due under the rail fare rule; the lodging reservation is untouched; TripDesk then shows a cancelled rail status and refund rather than a confirmed itinerary (per the shared observable outcome).
- A case whose `decision_deadline` has passed is shown as overdue; BookingDesk does not auto-cancel on the deadline (simulator choice — no source fixes an auto-action).
- Corrections: a mis-keyed provider order reference or contact detail is corrected by an appended revision with reason. A mis-recorded service date/time is **not** correctable — the provider holds the real date, so the path is cancel/rebook. An unused authorization is withdrawn by TripDesk, not deleted here.
- Caller-supplied facts may not contradict predecessor events: a "confirmed" reservation cannot be recorded without an authorized payment, and a reservation cannot be rebooked against a declined change decision.

**Unknowns left to Draft:** authorization expiry length (the brief fixes no TTL — do not invent a tolerance that lets an example run early); the exact shape of TripDesk's change-decision handoff (the brief fixes `decide_change(case_id, notice_reference, decision, replacement_offer_references, payments)` but no decision-reference field, so BookingDesk should key the change on `trip_case_reference` + `notice_id` and treat TripDesk's recorded decision as the authorizing evidence); local status vocabulary; the rail booking reference format.

## 6. Reference Data

| table | entries (representative) | why needed |
|---|---|---|
| Documented conversion | `CAD→USD = 0.73`, `as_of = 2026-07-20`, source MemberWallet | Every provider price is CAD; BookingDesk stores both provider amount and USD amount, and every budget/deadline comparison uses this rate. Static for the trip; not a live feed. |
| Component → provider | `rail → RailFinder`, `flight → AirOffers`, `lodging → StayFinder` | Determines which revalidation evidence and which cancellation rule shape applies. |
| Reservation statuses | `pending_payment`, `confirmed`, `change_pending`, `replaced`, `cancelled` | Local catalog; exposed in readback and used by TripDesk's mirror. |
| Payment/refund statuses | `requested`, `authorized`, `declined`, `refund_requested`, `refunded` | Recorded from MemberWallet's answer; no local money movement. |
| Revalidation results | `confirmed`, `price_changed`, `unavailable`, `expired`, `version_superseded`, `withdrawn` | Purchase gate; only `confirmed` permits a booking. |
| Schedule relationship / effect | GTFS-Realtime Alert values, e.g. `schedule_relationship`: `SCHEDULED`, `MODIFIED`, `DELETED`, `NEW`, `SKIPPED`, `NO_SERVICE`; `effect`: `NO_SERVICE`, `REDUCED_SERVICE`, `SIGNIFICANT_DELAYS`, `DETOUR`, `MODIFIED_SERVICE`, `ADDITIONAL_SERVICE`, `STOP_MOVED`, `OTHER_EFFECT` | The notice BookingDesk records is a GTFS-Realtime trip update/alert; the vocabulary is closed by the spec. |
| Airports (illustrative) | `BUF` Buffalo Niagara International `America/New_York`; `YYZ` Toronto Pearson `America/Toronto`; `YTZ` Billy Bishop `America/Toronto` | Interpreting flight segment times and the arrival deadline; AirOffers owns the authoritative list. |
| Rail stations (illustrative) | Buffalo–Exchange Street `America/New_York`; Buffalo–Depew `America/New_York`; Toronto Union `America/Toronto` | Rail departure/arrival instants; RailFinder owns station codes — Draft should take the codes from its fixture rather than from this report. |
| Fare/rate codes | Not enumerated here — `fare_rule_code`(+version) from RailFinder/AirOffers and `rate_plan_code`(+version) from StayFinder are copied verbatim onto the reservation | Refund computation depends on the version the reservation recorded. Do not invent a catalogue. |

**Prerequisite data and opening state.** At `2026-07-20T14:00:00+00:00` (10:00 ET) BookingDesk holds **no authorization, no reservation, no payment request** — the shared facts say no reservation or payment exists yet, and TripDesk has not accepted an itinerary. The authorization arrives only through `register_booking_authorization` after the coordinator accepts one. The trip facts that must be reachable: trip dates 18–20 September 2026, arrival deadline `2026-09-18T16:00:00-04:00`, USD budget from the handoff, and one saved-method token per member from MemberWallet.

## 7. Response Examples

Only the two Amadeus shapes are presented as source-grounded; key names are from the Amadeus Flight Create Orders v1 and Hotel Booking v3 API references and should be re-checked against the live docs when available (this run had no web access, so exact nesting of optional blocks is marked uncertain).

**Flight order created** — `POST /v1/booking/flight-orders` (abridged; `id` and record locator are the values BookingDesk stores as `provider_order_reference` and `associated_records`):

```json
{ "data": {
    "type": "flight-order",
    "id": "eJzTd9f3NjIwMF...",
    "queuingOfficeId": "NCE1A0950",
    "associatedRecords": [
      { "reference": "NC1A95", "creationDateTime": "2026-08-03T15:12:00.000Z",
        "originSystemCode": "GDS", "flightOfferId": "1" }
    ],
    "flightOffers": [ { "type": "flight-offer", "id": "1",
        "itineraries": [ { "duration": "PT1H35M", "segments": [ ... ] } ],
        "price": { "currency": "CAD", "total": "412.00", "base": "352.00",
                   "grandTotal": "412.00" } } ],
    "travelers": [ { "id": "1", "travelerType": "ADULT",
        "name": { "firstName": "ADA", "lastName": "OKAFOR" },
        "contact": { "emailAddress": "...", "phones": [ ... ] },
        "documents": [ { "documentType": "PASSPORT", "number": "...",
                         "expiryDate": "2030-04-01", "issuanceCountry": "US",
                         "nationality": "US", "holder": true } ] } ],
    "ticketingAgreement": { "option": "DELAY_TO_TICKETING_DATE", "dateTime": "2026-08-04T00:00:00" }
} }
```
Uncertain: exact `ticketingAgreement.option` enum values and whether `automatedProcess`/`remarks` appear for this flow.

**Flight order read / cancel** — `GET /v1/booking/flight-orders/{flightOrderId}` returns the same `data.type: "flight-order"` object; `DELETE /v1/booking/flight-orders/{flightOrderId}` cancels it. Amadeus does not compute a refund amount — consistent with BookingDesk computing `refund_due_usd` from the stored fare rule.

**Hotel booking created** — `POST /v3/booking/hotel-bookings` (abridged; `data.id` is `provider_order_reference`):

```json
{ "data": {
    "type": "hotel-booking",
    "id": "66318...",
    "hotelBookings": [ {
        "type": "hotelBooking",
        "hotelProviderInformation": { "hotelProviderCode": "..." },
        "hotelOffer": { "id": "OFFER-REF", "checkInDate": "2026-09-18",
                        "checkOutDate": "2026-09-20", "roomQuantity": 1,
                        "rateCode": "RAC", "boardType": "ROOM_ONLY",
                        "price": { "currency": "CAD", "total": "540.00" } },
        "guests": [ { "name": { "firstName": "ADA", "lastName": "OKAFOR" } } ],
        "rooms": [ { "guestIds": ["1"], "roomOffer": { "offerId": "OFFER-REF" } } ],
        "payments": [ { "method": "creditCard", "card": { ... } } ] } ],
    "associatedRecords": [ { "reference": "PNR-REF", "originSystemCode": "GDS" } ]
} }
```
Uncertain: exact placement of `payments`/`rooms` and whether `associatedRecords` is returned on this endpoint — flagged for Draft; do not present these as BookingDesk's own envelope.

**Provider refusal** — Amadeus error envelope on a failed sell (`HTTP 400`):

```json
{ "errors": [ { "status": 400, "code": 34651, "title": "SEGMENT SELL FAILURE",
                "detail": "Could not sell segment ...",
                "source": { "pointer": "/data/flightOffers/0" } } ] }
```
BookingDesk's local refusal/error envelopes, list pagination and the **rail** reservation/booking JSON are unverified (no public rail booking contract exists) and are left to Draft, with the business fields and consequences fixed in §3 and §5.