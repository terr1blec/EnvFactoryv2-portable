1. **Direction**
Build **AirOffers**, the air consolidator in the TravelClub ecosystem: it owns flight offer search on the Buffalo–Toronto market for 18 September 2026, the airline fare-rule catalogue, per-flight seat availability, and the time-limited priced offer records that TripDesk registers as candidate references and that BookingDesk revalidates before purchase. No new gap discovery applies — the ecosystem member and its responsibility are fixed.

2. **Overview**
The operator is the consolidator's air desk: it publishes its fare-rule catalogue and schedule/availability, issues priced flight offers against a requested origin/destination/date, cabin, party composition and currency, answers offer readback and pre-purchase revalidation, and can withdraw an offer or correct availability when inventory moves. Two connected workflows matter: (a) the club coordinator searches offers for BUF→YYZ on 18 Sep 2026 (and the 20 Sep return), reads the fare-rule terms and expiry, and hands one offer reference to TripDesk; (b) the trip leader in BookingDesk revalidates that exact offer — price, party, availability, expiry — before a reservation is created, and gets a refusal rather than a silent substitution when the quote is stale, withdrawn, sold out or re-priced.

Verified grounding: the offer search and re-pricing semantics are modelled on **Amadeus for Developers' Self-Service Flight Offers Search v2 (`GET /v2/shopping/flight-offers`) and Flight Offers Price v1 (`POST /v1/shopping/flight-offers/pricing`)** API references, with **Airport & City Search v1** for IATA airport reference data; offer **expiry** and the **refund/change condition** fields are corroborated by the **Duffel Air API** documentation (`expires_at`, `conditions.refund_before_departure` / `change_before_departure`, `total_amount`/`total_currency`). These are two documented sources used for different facts and are labelled per fact below; AirOffers is not claimed to be either vendor's exact API. Airport/carrier codes follow IATA; durations follow ISO 8601; time zones follow the IANA database.

Scope: airport/carrier reference data, fare-rule catalogue, schedule fixtures, per-flight/date/cabin availability, offer issuance, readback, revalidation, withdrawal, availability correction and fare-rule revision. **Excluded**: traveler identity and passport clearance (TripDesk), reservations and ticketing (BookingDesk), payments/refunds and any currency conversion (MemberWallet), flight schedule-change notices (the ecosystem's post-booking change trigger is rail, not air), and any passenger-name or document capture — AirOffers prices by party composition only.

3. **Entities**

- **Airport** — operator reference record for every airport used in search, connections and arrival-deadline checks. `airport_code` (IATA 3-letter), `name`, `city`, `country_code` (ISO 3166-1 alpha-2), `timezone` (IANA, e.g. `America/New_York` for BUF, `America/Toronto` for YYZ). Grounded in Amadeus Airport & City Search reference data and IATA coding. The time zone is consequential: all schedule times are stated in the airport's local time, so a cross-border arrival instant is only comparable after the zone is applied.
- **Carrier** — `carrier_code` (IATA 2-character marketing code), `name`, `operating` flag distinguishing marketing carriers from regional operators. Amadeus returns carrier codes in `validatingAirlineCodes[]` and resolves them through `dictionaries.carriers`; AirOffers holds the same mapping locally.
- **Flight** — one scheduled leg operated on a route for a season: `carrier_code`, `flight_number`, `origin_airport_code`, `destination_airport_code`, `departure_local` / `arrival_local` (local wall-clock datetimes with the airport zones), `duration` (ISO 8601, e.g. `PT1H26M`), `aircraft_code` (IATA 3-char, e.g. `CR9`), `operating_carrier_code`, `stops` (0 for a leg), `valid_from` / `valid_to`, `days_of_operation`, and a per-cabin fare table naming `fare_basis` and `fare_rule_code`. Mirrors the Amadeus segment fields `carrierCode`, `number`, `aircraft.code`, `operating.carrierCode`, `departure.at`, `arrival.at`, `duration`; the schedule values themselves are **simulator fixtures**, not a verified 2026 timetable.
- **FareRule** — the consolidator's published change/refund terms, addressed by `fare_rule_code` plus `version`: `refundable` (bool), `changeable` (bool), `refund_penalty_amount` / `change_penalty_amount` (decimal string, CAD), `free_cancellation_hours_before_departure` (int, nullable), `penalty_applies_inside_hours` (int, nullable), `checked_bags` (`quantity` and `weight`/`weight_unit`), `advance_purchase_days`, `status` (`ACTIVE`/`SUPERSEDED`), `superseded_by_version`. Every offer names exactly one rule version. Field semantics follow the airline fare-rule concept and are corroborated by Duffel's documented `conditions.refund_before_departure` / `conditions.change_before_departure` objects (`allowed`, `penalty_amount`, `penalty_currency`); the specific penalty values are consolidator fixtures.
- **FareOffer** — an immutable, time-limited priced quote for one itinerary, cabin, party and currency. Carries: opaque stable `offer_id`; `issued_at`; `expires_at`; `status` (`ACTIVE` / `EXPIRED` / `WITHDRAWN`); `itineraries[]` (one for one-way, two when a return date was requested — Amadeus orders outbound first); each itinerary has `duration` and `segments[]` (per-segment `segment_id`, `carrier_code`, `flight_number`, `operating_carrier_code`, `aircraft_code`, `origin`/`destination` with local `at` and IANA zone plus derived UTC instant, `duration`, `number_of_stops`); `cabin`; `fare_basis`; `fare_rule_code` + `fare_rule_version`; `price` object (`currency`, `base`, `fees[]`, `total`, `grand_total` — decimal **strings**, as Amadeus documents `price.*` as strings and Duffel documents `total_amount`/`total_currency` as strings); `number_of_bookable_seats` (int, minimum across segments, Amadeus `numberOfBookableSeats`); `availability_status`; `validating_airline_codes[]`; `last_ticketing_date` (`lastTicketingDate`); `instant_ticketing_required` (bool); `travellers[]` (`traveller_id`, `traveller_type` `ADULT`/`CHILD`/`INFANT`, per-traveller `price` and per-segment `fare_details`: `cabin`, `fare_basis`, `booking_class`, `included_checked_bags`); and, if withdrawn, `withdrawal_reason` / `withdrawn_at`.
- **AvailabilityRow** — per `flight_number` (or `trip` leg), `service_date`, `cabin`: `places_remaining` (int ≥ 0), `availability_status` (`AVAILABLE` / `LIMITED` / `SOLD_OUT`), `as_of` instant, `reason`. The consolidator's inventory stand-in; it decides whether a quote reads available and whether a revalidation can still confirm seats. Modelled on the Amadeus bookable-seat count, with the observation timestamp a local adaptation.
- **RevalidationCheck** — the audit record of a pre-purchase check: `offer_id`, `checked_at`, `travellers`, `expected_total`/`expected_currency` supplied by the caller, `confirmed_total`/`confirmed_currency`, `result` (`CONFIRMED` / `PRICE_CHANGED` / `EXPIRED` / `WITHDRAWN` / `SEATS_INSUFFICIENT`), `reasons[]`. Amadeus's pricing call both re-validates and returns the updated price, so the outcome is recorded rather than only returned.

4. **Tools** (source endpoints named where verified; local names, signatures and envelopes left to Draft)

*Reference / discovery*
- **Airport and carrier lookup** — Amadeus Airport & City Search v1 (`GET /v1/reference-data/locations?subType=AIRPORT&keyword=…`) is the documented source for mapping `BUF` / `YYZ` to names, countries and zones; AirOffers exposes its own airport and carrier lists so search inputs can be resolved. Needed because search takes IATA codes and the arrival deadline is evaluated in the destination zone.
- **`list_fare_rules`** — exposes the published change/refund catalogue with `fare_rule_code`, version and terms; accepts a code and version so a downstream party holding a reservation's fare-rule code can resolve exactly the version quoted and see whether it has since been superseded. Amadeus exposes fare rules through the pricing call's `include=detailed-fare-rules`, which returns rules attached to a priced offer rather than a standalone catalogue; a standalone catalogue is a **simulator adaptation**.
- **`list_flights` / `get_flight`** — schedule readback: which legs operate on a route and date, with local times, aircraft, operating carrier, cabin fares and the availability row for that date. Prerequisite for setting availability and for explaining a search that returns nothing. Amadeus has no standalone schedule endpoint in the self-service set; this is a local reference surface over seeded fixture data.
- **`check_flight_availability`** — inputs `flight_number` (or leg id), `service_date`, `cabin`, `travellers`; returns places remaining, status and `as_of`. Lets an operator tell a full flight from an available one before quoting.

*Offer lifecycle*
- **`search_flight_offers`** — Amadeus `GET /v2/shopping/flight-offers`. Documented query inputs: `originLocationCode`, `destinationLocationCode`, `departureDate`, `returnDate`, `adults` (required, 1–9), `children`, `infants`, `travelClass` (`ECONOMY` / `PREMIUM_ECONOMY` / `BUSINESS` / `FIRST`), `includedAirlineCodes`, `excludedAirlineCodes`, `nonStop`, `currencyCode` (ISO 4217), `maxPrice`, `max` (default 250), `includedCheckedBagsOnly`. Effect: issues one priced offer per feasible itinerary/cabin, each with availability, expiry, fare rule and local segment times. Refusals: unknown/unsupported airport code, departure date in the past, party size outside the documented bounds, no itinerary arriving on the requested date. Amadeus `id` values are unique **only within one response** — the stable cross-party `offer_id` required by this ecosystem is a simulator adaptation (see State & Rules).
- **`get_flight_offer`** — readback by `offer_id`: full terms, fare rule version, availability at issuance, expiry, and current status (`ACTIVE`/`EXPIRED`/`WITHDRAWN`). Downstream identification tool: TripDesk's registered reference and BookingDesk's revalidation both resolve here without re-searching.
- **`list_flight_offers`** — find offers previously issued (route, departure date, cabin, status, issued window, limit/offset) so an operator can recover a reference taken earlier in the session. Local surface; Amadeus has no offer list because offers are per-response artifacts.
- **`revalidate_flight_offer`** — Amadeus Flight Offers Price v1 (`POST /v1/shopping/flight-offers/pricing`, `include=detailed-fare-rules`). Documented constraint: the request body carries the **whole flight-offer object** (`data.type = "flight-offers-pricing"`, `data.flightOffers[]`), not an id alone — hence the adaptation that AirOffers accepts its own `offer_id` plus the caller's expected total/currency and party, and echoes the priced offer it re-confirmed. Effects: re-check expiry and withdrawal, re-check places for the party, re-price under the fare rule version currently in force, and record a RevalidationCheck. Refusals are explicit, never silent: `EXPIRED`, `WITHDRAWN`, `SEATS_INSUFFICIENT`, `PRICE_CHANGED` (with both totals), plus `INVALID_OFFER_REFERENCE`. Amadeus documents that pricing returns the offer's updated price; the explicit `PRICE_CHANGED` signal and the refusal to overwrite an accepted amount are simulator rules.
- **`withdraw_flight_offer`** — consolidator-side withdrawal of an issued quote (airline pulls the fare or inventory) with a `reason`; the offer stays readable with `WITHDRAWN` status and revalidation then refuses. Adaptation: Amadeus offers simply lapse; a named withdrawal with an audit reason is local.

*Maintenance*
- **`update_flight_availability`** — set `places_remaining` for a flight/date/cabin with a `reason`; the operator's inventory desk, standing in for an airline availability feed. Must recompute `availability_status` (`LIMITED` when places ≤ 3, `SOLD_OUT` at 0 — simulator thresholds) and stamp `as_of`.
- **`publish_fare_rule`** — creates a new `fare_rule_code` at version 1 so offers can name it.
- **`revise_fare_rule`** — publishes a new immutable version of an existing rule (re-price of penalty, corrected bag allowance, corrected refundability), superseding the prior version while leaving it readable; also the path to reactivate a withdrawn rule. Existing offers keep naming the version they were quoted against, so a downstream reservation snapshot still resolves.

5. **State & Rules**

- **Offer issuance and expiry.** An offer is a quote, not a hold: Amadeus issues per-response offer ids and requires re-pricing before booking; Duffel documents offers with an `expires_at`. AirOffers therefore stamps `issued_at` and `expires_at` on every offer and treats expiry as a terminal status. Simulator choice: validity is **30 minutes** from issuance (a local policy, not a vendor value). Expiry is computed from the clock, never from a caller assertion; an offer whose `expires_at` has passed reports `EXPIRED` even if no one has read it. Opening time 2026-07-20T14:00:00Z is well before the 18 Sep travel date — travel-date proximity is irrelevant to quote expiry, and no offer may be back-dated or pre-expired.
- **Availability.** `number_of_bookable_seats` at issuance is the minimum over the offer's segments; an offer with zero places is not issued. `availability_status` is `AVAILABLE` (≥ 4), `LIMITED` (1–3), `SOLD_OUT` (0). Availability is read at revalidation time, so an offer issued when seats existed may revalidate as `SEATS_INSUFFICIENT`.
- **Revalidation is the purchase gate.** BookingDesk may create a reservation only against an offer whose latest revalidation is `CONFIRMED` for the same party and the same total, and only before `expires_at`. Revalidation must re-check, not echo: expiry, withdrawal, places for the party, and the fare rule version in force. If the re-priced total differs from the caller's expected total, the result is `PRICE_CHANGED` carrying both amounts and the offer is not silently re-quoted; the club decides whether the new total still fits the USD budget before authorising. Amounts are returned in the offer's quoted currency (CAD by default) — **AirOffers performs no currency conversion**; the documented 1 CAD = 0.73 USD rate belongs to MemberWallet and the club compares in USD.
- **Time semantics.** Schedule times are local wall-clock at each airport plus the airport's IANA zone, as Amadeus documents `departure.at` / `arrival.at`; AirOffers additionally exposes a derived UTC instant so a cross-border deadline (16:00 ET on 18 Sep 2026 = 20:00Z, America/New_York on EDT) is comparable. A leg stated in `America/Toronto` and a leg stated in `America/Chicago` are not comparable as raw local strings; the derived instant is what TripDesk's arrival check uses. Return date 20 Sep 2026 produces a second itinerary on the same offer, and the offer total covers the whole party across both itineraries.
- **Party composition.** Offers are priced per `ADULT` / `CHILD` / `INFANT` counts; a revalidation for a different party is not a confirmation of the original offer (it re-prices, and the result reports the changed total). AirOffers never holds passenger names, passports or documents — those are TripDesk's.
- **Corrections and immutable evidence.** Offers are immutable; a wrong quote (wrong date, wrong cabin, wrong party) is corrected by `withdraw_flight_offer` with a reason and a fresh search, never by mutating the issued record, so the withdrawn original stays readable as evidence of what a peer may have cited. Fare-rule mistakes are corrected by `revise_fare_rule` (new version, prior version readable, `superseded_by_version` set). Availability mistakes are corrected by a new `update_flight_availability` observation with `as_of` and `reason`. `last_ticketing_date` and `instant_ticketing_required` are carried from the source so BookingDesk can see a ticketing deadline, but AirOffers issues no tickets and takes no payment.
- **Sourced vs. simulated.** Sourced: the offer/itinerary/segment/price/traveller-pricing structure and field names, `numberOfBookableSeats`, `lastTicketingDate`, `validatingAirlineCodes`, the `travelClass` vocabulary, the whole-object pricing request, and the existence of offer expiry and refund/change conditions. Simulated/adapted: stable cross-party offer ids, the 30-minute validity window, `LIMITED ≤ 3`, the standalone fare-rule catalogue with versions, withdrawal as a named state, `PRICE_CHANGED` as an explicit refusal, and the derived UTC instants.
- **Coordination note (not a conflict).** TripDesk's `register_offer_reference` carries rail-flavoured fields (`timetable_version`, `feed_start_date`, `feed_end_date`). AirOffers has no timetable-version concept; its equivalents are flight `valid_from`/`valid_to`, the offer's `issued_at`/`expires_at`, and `fare_rule_code`+version, which TripDesk can carry as the `cancellation_rule` fact. No AirOffers field should be fabricated to fill a rail-shaped slot.

6. **Reference Data**

*Airports* (IATA codes and IANA zones; fixture selection, workflow need: search inputs, connections and deadline arithmetic)

| code | name | city | country | timezone |
|---|---|---|---|---|
| BUF | Buffalo Niagara International | Buffalo | US | America/New_York |
| YYZ | Toronto Pearson International | Toronto | CA | America/Toronto |
| YTZ | Billy Bishop Toronto City | Toronto | CA | America/Toronto |
| DTW | Detroit Metropolitan Wayne County | Detroit | US | America/Detroit |
| ORD | Chicago O'Hare International | Chicago | US | America/Chicago |
| CLT | Charlotte Douglas International | Charlotte | US | America/New_York |
| YUL | Montréal–Trudeau International | Montréal | CA | America/Toronto |
| EWR | Newark Liberty International | Newark | US | America/New_York |

There is no nonstop BUF–YYZ in this fixture set, so every offer connects — which is what makes the 16:00 ET arrival deadline bite.

*Carriers* (workflow need: interpreting `validating_airline_codes`, operating carrier and airline filters): `DL` Delta Air Lines; `9E` Endeavor Air (Delta Connection, operating); `UA` United Airlines; `OO` SkyWest (operating); `AA` American Airlines; `OH` PSA Airlines (operating); `AC` Air Canada; `QK` Jazz Aviation (Air Canada Express, operating).

*Fare rules* (representative, consolidator fixtures; penalties CAD)

| code | label | refundable | changeable | free cancel before dep (h) | refund penalty | change penalty | bags |
|---|---|---|---|---|---|---|---|
| FR-LIGHT-NR | Light, non-refundable | false | true | — | n/a | 125.00 | 0 |
| FR-SEMI-FLEX | Semi-flex | true | true | — | 150.00 inside 168 h | 0.00 | 1 × 23 kg |
| FR-FLEX-REF | Full flex | true | true | 24 | 0.00 | 0.00 | 1 × 23 kg |
| FR-BIZ-FLEX | Business flex | true | true | 12 | 0.00 | 0.00 | 2 × 32 kg |
| FR-PROMO-NC | Promo, no changes | false | false | — | n/a | n/a | 0 |

*Flights, 18 Sep 2026 (Friday) and 20 Sep 2026 (Sunday) — simulator fixtures, local times*

| carrier/flight | leg | dep local | arr local | dur |
|---|---|---|---|---|
| DL 2043 | BUF→DTW | 06:15 | 07:41 | PT1H26M |
| DL 5120 (op 9E) | DTW→YYZ | 09:20 | 10:47 | PT1H27M |
| UA 5602 | BUF→ORD | 06:00 | 07:12 | PT2H12M |
| UA 8123 | ORD→YYZ | 08:45 | 11:22 | PT1H37M |
| AA 5390 | BUF→CLT | 05:50 | 07:48 | PT1H58M |
| AA 4477 | CLT→YYZ | 10:05 | 12:05 | PT2H00M |
| AC 8681 (op QK) | BUF→YUL | 10:20 | 11:45 | PT1H25M |
| AC 8941 (op QK) | YUL→YYZ | 13:20 | 14:50 | PT1H30M |
| DL 2870 | BUF→DTW | 12:20 | 13:46 | PT1H26M |
| DL 5122 (op 9E) | DTW→YYZ | 16:30 | 17:57 | PT1H27M |
| DL 5121 (20 Sep) | YYZ→DTW | 12:15 | 13:45 | PT1H30M |
| DL 2044 (20 Sep) | DTW→BUF | 15:30 | 16:45 | PT1H15M |

*Representative seed availability, 18 Sep 2026, ECONOMY*: DL 5120 3 places (`LIMITED`, so a party of four fails revalidation); UA 8123 9; AA 4477 6; AC 8941 1 (`LIMITED`); DL 5122 4. Representative economy totals per adult in CAD: DL via DTW 486.00; UA via ORD 512.00; AA via CLT 534.00; AC via YUL 468.00; DL 2870/5122 402.00 (arrives 17:57 — after the 16:00 deadline). Flex variants price roughly 40 % higher and business roughly 2.5×.

7. **Response Examples**

Documented Amadeus `flight-offers` element shape (abridged to the fields AirOffers relies on; values are local fixtures, so the *shape* is verified and the *values* are not):

```json
{
  "type": "flight-offer",
  "id": "1",
  "source": "GDS",
  "instantTicketingRequired": false,
  "lastTicketingDate": "2026-09-11",
  "numberOfBookableSeats": 9,
  "itineraries": [
    {
      "duration": "PT4H32M",
      "segments": [
        {
          "id": "1",
          "numberOfStops": 0,
          "departure": { "iataCode": "BUF", "at": "2026-09-18T06:15:00" },
          "arrival": { "iataCode": "DTW", "at": "2026-09-18T07:41:00" },
          "carrierCode": "DL", "number": "2043", "aircraft": { "code": "CR9" },
          "operating": { "carrierCode": "9E" }, "duration": "PT1H26M"
        },
        {
          "id": "2",
          "numberOfStops": 0,
          "departure": { "iataCode": "DTW", "at": "2026-09-18T09:20:00" },
          "arrival": { "iataCode": "YYZ", "at": "2026-09-18T10:47:00" },
          "carrierCode": "DL", "number": "5120", "aircraft": { "code": "CR9" },
          "operating": { "carrierCode": "9E" }, "duration": "PT1H27M"
        }
      ]
    }
  ],
  "price": {
    "currency": "CAD", "total": "486.00", "base": "402.00",
    "fees": [ { "amount": "56.00", "type": "SUPPLIER" }, { "amount": "28.00", "type": "TICKETING" } ],
    "grandTotal": "486.00"
  },
  "pricingOptions": { "fareType": ["PUBLISHED"], "includedCheckedBagsOnly": false },
  "validatingAirlineCodes": ["DL"],
  "travelerPricings": [
    {
      "travelerId": "1", "fareOption": "STANDARD", "travelerType": "ADULT",
      "price": { "currency": "CAD", "total": "486.00", "base": "402.00" },
      "fareDetailsBySegment": [
        { "segmentId": "1", "cabin": "ECONOMY", "fareBasis": "TLX0S0N1", "class": "T",
          "includedCheckedBags": { "quantity": 0 } },
        { "segmentId": "2", "cabin": "ECONOMY", "fareBasis": "TLX0S0N1", "class": "T",
          "includedCheckedBags": { "quantity": 0 } }
      ]
    }
  ]
}
```

Amadeus `at` values are local times without an offset; AirOffers additionally derives `2026-09-18T14:47:00Z` for the YYZ arrival (10:47 EDT) and `2026-09-18T10:15:00Z` for the BUF departure — the adaptation the 16:00 ET deadline check depends on.

Documented Flight Offers Price response envelope (shape only; `bookingRequirements` presence is documented but its content is not relied on here):

```json
{
  "data": {
    "type": "flight-offers-pricing",
    "flightOffers": [ { "...": "the re-priced flight-offer, same shape as above" } ]
  },
  "dictionaries": { "locations": {}, "carriers": {}, "aircraft": {}, "currencies": {} }
}
```

Duffel's documented offer fields that corroborate the expiry/condition semantics (`expires_at`, `total_amount`, `total_currency`, `conditions.refund_before_departure.allowed` / `.penalty_amount` / `.penalty_currency`, `conditions.change_before_departure.*`) are used as evidence for the *existence and meaning* of those facts, not merged into the Amadeus shape above.

Unverified/left to Draft: the exact local envelope for `search_flight_offers` results (list wrapper, pagination, dictionaries), the `offer_id` and RevalidationCheck JSON, the fare-rule catalogue JSON, error objects and codes, and all list/pagination shapes. Amadeus's documented offer id is per-response only, so the stable identifier this ecosystem needs has no verified vendor shape and must not be presented as one.