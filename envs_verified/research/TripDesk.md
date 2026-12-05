## 1. Direction

**TripDesk** — the Buffalo travel club coordinator's own case-management surface for one cross-border member trip (18–20 September 2026). It fills the "coordinator" gap in this ecosystem: nothing in the catalogue owns the member's budget, document clearance, arrival deadline, itinerary acceptance, the purchase authorization handed to the booking desk, or the coordinator-facing read-back of reservations, admission and payments that other members own.

## 2. Overview

TripDesk is an internal coordinator console, not a vendor product: no public API specification exists for "a travel club coordinator's trip case," so its own record, list and error shapes are simulator-local and left to Draft. What *is* verifiable are the peer contracts whose facts TripDesk consumes and displays: rail timetable versions and service changes (GTFS Schedule `feed_info.txt`; GTFS-Realtime `Alert`/`TripUpdate`), air offers that must be re-priced before purchase (Amadeus Self-Service *Flight Offers Search v2* / *Flight Offers Price v1*), lodging offers with an explicit cancellation deadline (Amadeus *Hotel Search v3* `policies.cancellation.deadline`), and saved-method charges and refunds in minor units with documented status enums (Stripe API Reference, Payment Intents and Refunds — the model MemberWallet follows). Border-document rules come from published government guidance (Canada Border Services Agency "Visiting Canada"; U.S. Department of State passport/WHTI guidance), not from an API.

Two connected workflows, both completed by one coordinator inside TripDesk: (a) record constraints and document clearance → register and compare provider offer references in USD → accept an itinerary → issue a single-use purchase authorization for BookingDesk → record and read back the confirmed reservations and payments; (b) after purchase, record a RailFinder timetable-version change against the rail reservation, evaluate replacement offers against budget and the 16:00 ET deadline, then either authorize a revision (new reservations, additional charge/refund) or decline (cancellation and refund due under the fare rule). Scope exclusions: TripDesk does not own offers, availability, reservations, admission inventory, payment-method tokens, payment records or the conversion rate itself; it holds references, reported amounts and statuses, plus its own acceptance/authorization/decision evidence. It does not re-search providers, process payments, or act for BookingDesk, AdmissionDesk or MemberWallet.

## 3. Entities

All identifiers, status catalogs and state layout below are simulator-local unless attributed; verified peer field names are given where TripDesk must consume them.

**TripCase** — the unit of work. Holds member reference, party size, origin Buffalo / destination Toronto, trip dates 2026-09-18 → 2026-09-20, arrival deadline **2026-09-18T16:00:00-04:00** (America/New_York; Toronto is America/Toronto, same UTC−4 offset in September per IANA tzdb, so the deadline instant is 2026-09-18T20:00:00Z), budget amount in USD (comparison currency USD per brief), saved payment-method reference supplied by MemberWallet (opaque; TripDesk never sees card data), lifecycle status, and links to clearance, acceptance, authorization, reservation/admission mirrors and change notices. No reservation, admission order or payment exists at opening.

**Traveler / document clearance** — one record per traveler in the party: legal name, citizenship, passport record (number stored masked, issuing country, expiry date), and a clearance result. Clearance is date-scoped: the passport must be valid through the trip end (2026-09-20) and cover the cross-border round trip; a U.S. citizen travelling to Canada needs a valid U.S. passport and is **not** subject to Canada's eTA (CBSA "Visiting Canada"; State Department WHTI guidance). Clearance carries the evidence checked, the timestamp and the source, so a later re-issued passport or added traveler invalidates it rather than silently reusing it.

**OfferReference** — TripDesk's read-only snapshot of a provider's offer (the offer remains RailFinder's, AirOffers' or StayFinder's record). Fields: provider, `offer_kind` ∈ {rail, flight, lodging}, provider offer id, provider currency (CAD or USD; ISO 4217), provider amount, converted USD amount plus the rate reference used, service window (departure/arrival instants with timezone), for rail the **timetable version** (GTFS `feed_info.feed_version` string, with `feed_start_date`/`feed_end_date` as YYYYMMDD), cancellation rule summary with any free-cancellation deadline, offer validity/expiry where the provider states one, availability flag, and a superseded marker for correction.

**ItineraryAcceptance** — coordinator's decision: acceptance reference, one selected offer reference per kind, total USD, arrival instant used for the deadline test, the budget and deadline checks with their outcomes, accepting coordinator, timestamp, status (accepted / superseded / withdrawn). Only one acceptance is live per case.

**BookingAuthorization** — the handoff record TripDesk issues to BookingDesk: authorization reference, case reference, acceptance reference, the exact accepted offer references, the selected saved payment-method reference, the authorized USD amount (ceiling), issue and expiry instants, single-use status (issued / used / void / superseded) and the consumer. No identity or document facts are carried beyond the clearance assertion the brief specifies.

**ReservationRecord (mirror)** — what BookingDesk reports back, stored with source and report timestamp: reservation reference, kind, the offer reference it was created from, status (confirmed / change-pending / revised / canceled), amount charged in USD, payment reference and payment status, confirmation timestamp. TripDesk never derives a reservation from an offer.

**AdmissionOrderRecord (mirror)** — order reference, venue, visit date, party size, amount USD, payment reference and status, order status, reported at. Owned by AdmissionDesk; TripDesk displays it beside travel reservations.

**ScheduleChangeNotice** — rail service reference, affected rail reservation reference, previous and new timetable versions, effect drawn from the GTFS-Realtime `Alert.effect` vocabulary (e.g. `NO_SERVICE`, `REDUCED_SERVICE`, `SIGNIFICANT_DELAYS`, `DETOUR`, `MODIFIED_SERVICE`) or a `TripUpdate` whose `schedule_relationship` is `CANCELED`/`DELETED` or whose `stop_time_update.schedule_relationship` is `SKIPPED`, published timestamp, decision deadline, and status (open / accepted / declined / superseded).

**ChangeRevision** — the coordinator's decision on a notice: replacement offer references (new rail connection; possibly a different room from StayFinder), revised total USD, delta versus the original charge, budget and deadline outcomes, decision and timestamp, resulting new authorization, and the additional-charge or refund references reported by MemberWallet.

**PaymentMirror / RefundMirror** — payment reference, kind (charge or refund), amount **in minor units of the currency** (Stripe documents `amount` as an integer in the smallest currency unit), currency, status (Stripe Payment Intent statuses: `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `canceled`, `succeeded`; Refund statuses: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`), method reference, and the reservation/order it settles.

## 4. Tools

Capabilities the coordinator needs; names, signatures and envelopes are Draft's. Each operation states only its own inputs, effects and refusals, referring to the shared records above.

*Discovery and constraint confirmation*
- **Search/read trip cases** by member, status or date window, and **read one case** with its constraints, clearance state, live acceptance, authorizations, mirrors and open change notices.
- **Open a trip case** for a member (member reference, party size, dates, budget USD, deadline) — the opening fixture already exists at 2026-07-20T14:00:00Z, so this is the path for later cases.
- **Confirm trip constraints**: record budget USD, comparison currency USD, arrival deadline, and the saved payment-method reference obtained from MemberWallet; refuse a payment-method reference that MemberWallet does not attribute to this member, and refuse a budget in a currency other than the comparison currency.
- **Record document clearance** for a traveler: passport details, expiry, citizenship, checked-at. Refuse clearance if expiry precedes 2026-09-20, if the traveler count exceeds the party size, or if the evidence is dated after the check; re-clearing supersedes the prior clearance and re-opens any live acceptance that depended on it.
- **Read the documented conversion rate** (MemberWallet's published 1 CAD = 0.73 USD as of 20 July 2026) with its effective date. TripDesk stores the rate reference used on each converted offer so a later rate change never silently re-prices an existing acceptance.

*Offer comparison*
- **Register an offer reference** from a provider: provider, offer id, kind, currency, amount, service window, rail timetable version, cancellation rule/deadline, validity. Effect: computes and stores the USD comparison amount (identity for USD, multiply by the documented rate for CAD, round to cents). Refuse a kind/provider mismatch, a currency outside {CAD, USD}, a missing rate reference for CAD, or a rail offer without a timetable version.
- **Compare itinerary options**: given a set of registered offer references, return per-offer USD amounts, per-itinerary totals (one rail + one flight + one lodging), the arrival instant versus the deadline, and budget headroom. Pure evaluation, no state change.

*Acceptance and purchase authorization*
- **Accept an itinerary**: select exactly one offer per kind, then evaluate document clearance for the whole party, budget (total USD ≤ budget), deadline (arrival ≤ 2026-09-18T16:00:00-04:00), offer validity at acceptance time, and freshness of the rail timetable version. Effect: creates the live acceptance and supersedes any prior one. Refusals: over budget, arrival after the deadline, missing/failed/expired clearance, expired or superseded offer reference, incomplete provider set, or an acceptance attempt on a case whose status does not permit it.
- **Issue a booking authorization**: for the live acceptance only; carries the acceptance reference, accepted offer references, saved method reference and authorized USD ceiling; single-use, with an expiry. Refuse if no live acceptance exists, if the authorization would name a method different from the case's confirmed method, or if the acceptance has been superseded.
- **Void or supersede an authorization** that was issued in error or whose acceptance changed, before BookingDesk has used it.

*Post-purchase recording and read-back*
- **Record booking results** reported by BookingDesk: reservation references per kind, statuses, USD amounts, payment references and statuses. Refuse a reservation whose offer reference is not in the authorizing acceptance, whose amount exceeds the authorized ceiling, or a duplicate reference already recorded against another case.
- **Read confirmed trip status**: acceptance, reservation mirrors, USD amounts, payment statuses, the method used, and the admission order beside them — the completed-workflow outcome.
- **Request an admission order** for the trip date and party size, recording the order reference and status returned by AdmissionDesk and its payment reference/status; refuse a visit date outside 2026-09-18…2026-09-20 or a party size other than the case's.
- **Update an admission record** when AdmissionDesk reports amendment or cancellation (e.g. wrong party size) — the correction path keeps the original reference and records the replacement plus refund.

*Timetable-change handling*
- **Record a schedule-change notice** against the affected rail reservation: previous and new timetable versions, effect, published time, decision deadline. Refuse a notice whose new version is not newer than the recorded version, or one that names a reservation not on this case. A newer notice supersedes an open one.
- **Evaluate change options**: with replacement offer references (new rail connection, and a StayFinder replacement room if the later arrival requires it), compute the revised total USD, the delta versus amounts already charged, and the budget and deadline outcomes.
- **Decide the change**: accept → issue a replacement authorization naming the revised offer references and the same saved method, then record the revised reservations and the additional-charge/refund references. Decline → record cancellation of the rail reservation and the refund due under the fare rule, leaving the rail status canceled rather than confirmed. Both outcomes must be readable in the case.

## 5. State & Rules

**Budget and currency.** The itinerary total is rail + flight + lodging, expressed in USD (brief, step 2). Provider prices quoted in CAD are converted for comparison at the documented rate 1 CAD = 0.73 USD effective 20 July 2026; USD offers are used as quoted. Conversion is for comparison and for stating the authorized amount — MemberWallet owns payment records and the rate publication, and TripDesk must not re-derive a charge from a different rate later. Rounding to cents is a local choice; whatever rule Draft picks must be applied consistently to the acceptance, the authorization ceiling and the change evaluation. The budget test uses the converted total, not provider-currency subtotals.

**Arrival deadline.** Arrival must be at or before 2026-09-18T16:00:00-04:00 (America/New_York; 20:00Z). Comparison is on absolute instants so a provider quoting Toronto local time (same offset in September) or UTC cannot shift the result. A rail leg's arrival comes from the offer's service window for the stated timetable version, not from an assumption about the operator.

**Document clearance.** Clearance is a precondition of acceptance and of authorization; it is date-scoped and traveler-scoped. A U.S. citizen needs a valid passport for the round trip and does not need a Canadian eTA (CBSA; State Department WHTI). BookingDesk may not assert identity or document facts; TripDesk's clearance record is the only authorizing evidence, and it becomes stale when the passport record changes, the party grows, or the travel dates change.

**Offer vs reservation vs payment.** The three stay distinct. An offer reference is a snapshot that expires and that BookingDesk revalidates with the provider (Amadeus documents re-pricing of an offer before ticketing, and hotel offers carry a cancellation deadline that governs later changes). A confirmed reservation exists only when BookingDesk reports a reservation reference; TripDesk must not mark a reservation confirmed from an authorization alone, and a caller assertion cannot contradict an already-reported predecessor event (e.g. a "confirmed" report after a recorded cancellation).

**Authorization discipline.** One live acceptance per case; one live authorization per acceptance; the authorization names the exact accepted offer references, the case's saved method and a USD ceiling. Charges above the ceiling, charges to a different method, or reservations for non-authorized offers are refused and must come back as a new acceptance plus a new authorization. An authorization for an itinerary whose rail timetable version has changed since acceptance is stale and must be re-issued after re-evaluation.

**Timetable change (post-purchase).** RailFinder publishes a new schedule version that removes the booked connection. TripDesk records the notice against the reservation, with the effect from the GTFS-Realtime vocabulary and the versions involved. The coordinator then either accepts the replacement — allowed only if revised total USD ≤ budget and revised arrival ≤ 16:00 ET — producing new reservations plus an additional charge or refund, or declines, producing a canceled rail reservation and the refund due under the fare rule; the case then shows a canceled rail status and refund instead of a confirmed itinerary (brief, observable outcome 2). If the replacement is within budget but the lodging cannot be moved (StayFinder has no room), that is a decline path too, not a partial confirmation. A superseding notice replaces an open notice; the earlier decision stands only for the version it addressed.

**Corrections.** (a) A wrongly registered offer reference (wrong provider, currency, amount, timetable version) is superseded and re-registered before acceptance; after acceptance, correction requires a new acceptance and a voided or superseded authorization. (b) A wrong passport record forces re-clearance and re-opens acceptance. (c) A wrong party size on an admission order is amended or canceled through AdmissionDesk with the refund recorded against the original reference. (d) An authorization issued but not yet used can be voided; an unsent admission request or a draft acceptance is simply absent downstream and can be discarded. (e) Known-wrong evidence is never forced forward: the original record is retired, not dispatched.

**Unresolved / flagged for Draft.** (i) No public API specification exists for TripDesk itself, so statuses, identifiers and error shapes are local. (ii) Amtrak publishes no public booking/availability API; RailFinder is a simulator adaptation, and the GTFS/GTFS-Realtime contracts are the only verifiable grounding for "timetable version" and "published change." (iii) Evidence note, not a conflict: the sole direct Buffalo–Toronto train (Amtrak/VIA *Maple Leaf*, trains 63/64, crossing at Niagara Falls) reaches Toronto Union in the evening — after 16:00 ET — in the timetables I can recall; exact minutes are unverified without web access. A same-day rail option meeting the 16:00 ET deadline therefore has to be a RailFinder offer choice (e.g. an earlier departure/arrival), and Draft should not assume the real Maple Leaf timing. (iv) Whether the attraction admission counts against the USD budget is not stated in the brief; the budget rule is written for the rail+flight+lodging itinerary and the change evaluation, and admission is recorded as a separate order with its own payment.

## 6. Reference Data

- **Currencies (ISO 4217):** `USD` (member budget and comparison currency, payment currency), `CAD` (provider quotes). Needed by every conversion and by payment mirrors.
- **Documented conversion rate:** 1 CAD = 0.73 USD, effective 2026-07-20, published by MemberWallet; needed by offer registration and change evaluation. It is a published business fact, not a market feed.
- **Timezone / deadline:** `America/New_York` (club office), `America/Toronto` (destination, same offset in September), deadline instant 2026-09-18T16:00:00-04:00 = 20:00Z. Needed by the deadline test.
- **Offer kinds:** `rail`, `flight`, `lodging` — one accepted offer per kind forms an itinerary.
- **Providers:** RailFinder, AirOffers, StayFinder (offer owners), BookingDesk (purchase), AdmissionDesk (admission), MemberWallet (rate, method, payments). Names only; their records arrive as references.
- **Timetable version attributes (GTFS Schedule `feed_info.txt`):** `feed_version` (string), `feed_start_date`, `feed_end_date` (YYYYMMDD). Needed to pin a rail offer and to detect a version change.
- **Change effects (GTFS-Realtime `Alert.effect`):** `NO_SERVICE`, `REDUCED_SERVICE`, `SIGNIFICANT_DELAYS`, `DETOUR`, `ADDITIONAL_SERVICE`, `MODIFIED_SERVICE`, `STOP_MOVED`, `OTHER_EFFECT`, `NO_EFFECT`, `UNKNOWN_EFFECT`; trip-level `schedule_relationship` values `SCHEDULED`, `ADDED`, `UNSCHEDULED`, `CANCELED`, `DUPLICATED`, `DELETED`. Used only to classify a notice; TripDesk's own notice statuses stay local.
- **Payment statuses (Stripe-modeled):** Payment Intent `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `canceled`, `succeeded`; Refund `pending`, `requires_action`, `succeeded`, `failed`, `canceled`. Needed to display payment/refund state.
- **Border requirement:** valid U.S. passport for the round trip; no Canadian eTA for U.S. citizens. Needed by clearance.
- **Prerequisites, not catalogs:** one member with a saved method reference and a passport record; one trip case with budget/deadline; a set of provider offer references registered by the coordinator. The opening state contains constraints only — no offers, reservations, orders or payments are implied by any later example.

## 7. Response Examples

TripDesk has **no verified source response shape**; its case, list, acceptance, authorization, notice and error payloads are simulator-local and left entirely to Draft. The shapes below are the documented peer contracts whose fields TripDesk must be able to record; they are minimal and abbreviated, and field-level nullability for each provider remains as documented by that provider.

GTFS-Realtime service change (documented; abbreviated) — the authoritative form of "a new timetable version removes the booked connection":
```json
{"header": {"gtfsRealtimeVersion": "2.0", "timestamp": "1789000000"},
 "entity": [{"id": "alert-1",
   "alert": {"activePeriod": [{"start": 1789000000}],
     "informedEntity": [{"agencyId": "RAIL", "trip": {"tripId": "63", "scheduleRelationship": "CANCELED"}}],
     "cause": "MAINTENANCE", "effect": "NO_SERVICE",
     "headerText": {"translation": [{"language": "en", "text": "Connection removed"}]}}}]}
```

Amadeus Flight Offers Search v2 / Flight Offers Price v1 (documented fields; prices re-confirmed before ticketing):
```json
{"data": {"type": "flight-offers", "flightOffers": [{
  "type": "flight-offer", "id": "1",
  "lastTicketingDate": "2026-09-10", "numberOfBookableSeats": 4,
  "itineraries": [{"duration": "PT1H55M", "segments": [{
    "departure": {"iataCode": "BUF", "at": "2026-09-18T06:20:00"},
    "arrival": {"iataCode": "YYZ", "at": "2026-09-18T07:15:00"}}]}],
  "price": {"currency": "CAD", "total": "412.00", "base": "360.00", "grandTotal": "412.00"}}]}}
```

Amadeus Hotel Search v3 offer (documented `policies.cancellation.deadline` — the deadline that governs later lodging changes):
```json
{"data": [{"hotel": {"hotelId": "TOR123"}, "offers": [{
  "id": "OFFER-778",
  "checkInDate": "2026-09-18", "checkOutDate": "2026-09-20",
  "price": {"currency": "CAD", "total": "540.00"},
  "policies": {"cancellation": {"deadline": "2026-09-15T23:59:00-04:00",
    "description": {"text": "Free cancellation until 15 Sep"}}}}]}]}
```

Stripe-modeled payment/refund (documented status and minor-unit amount; MemberWallet's records follow this shape):
```json
{"id": "pi_1", "amount": 12450, "currency": "usd", "status": "succeeded",
 "payment_method": "pm_saved_1"}
{"id": "re_1", "amount": 3200, "currency": "usd", "status": "succeeded",
 "payment_intent": "pi_1"}
```
Amounts are integers in the currency's smallest unit (cents for USD and CAD); TripDesk displays them in USD as reported, never re-converted.