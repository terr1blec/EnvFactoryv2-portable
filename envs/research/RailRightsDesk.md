1. **Direction** — A rail-journey ticketing and passenger-rights desk for one European long-distance rail operator/retailer, reproducing the DB/Hafas journeys→fare-offers→booking→ticket lifecycle overlaid with the EU Regulation 2021/782 passenger-rights clocks (delay compensation, refund, rerouting). It fills the travel-domain gap (only air and hotel exist) with ground-rail retailing whose lifecycle and statutory obligations are wholly unlike air's.

2. **Overview** — The desk owns a single rail operator's retail sales and post-journey passenger-rights layer. An operator searches stations (`EVA` codes), plans journeys between two stops on a date (Hafas `journeys`), gets priced fare offers (Sparpreis/Flexpreis/Bahncard), books one offer into a `Booking`, and issues a `Ticket` (printed or mobile PDF) with an optional seat reservation. Inbound disruptions arrive as `DelayEvent` records from the operator's operational feed; because the incumbent counterparty (the traffic/operations feed) is a state record, delays are delivered into desk state. Each delay that meets a threshold attributes liability under Reg 2021/782 and opens `PassengerClaim`s the desk must decide and pay within statutory windows (compensation within one month; refund of a cancelled service within 14 days; rerouting at no extra cost; travel credit ≥12 months validity). All dated obligations are derived on demand against `DeskProfile.today`.

**Source convention.** The journey/fare/booking surface reproduces the **Deutsche Bahn / Hafas `journeys` interface** as documented in the open-source `hafas-client` (public-transport) project and DB's public retail conventions: station lookup by `EVA`(IBNR) code, journey legs with scheduled/predicted times, fare offers keyed to the journey with per-passenger prices. The rights side reproduces **Regulation (EU) 2021/782** Arts. 7–8 (information), 16 (delay compensation), 17/19 (refund/reimbursement), 18 (rerouting), 20 (payment time limits), 22 (rebooking), 24 (travel assistance). 

3. **Entities**

- **DeskProfile** — seed: `operator_name`, `currency` ("EUR"), `default_class` ("1"/"2"), `policy_windows` (compensation_pay_days=30, refund_pay_days=14, reroute_window_hours=72, travel_credit_validity_months=12), `today` (simulated clock, ISO datetime). 
- **Station** — reference lookup for origins/destinations. Fields: `eva_id` (IBNR code), `name`, `state`, `title`, `category`, `location.latitude`/`longitude`, `timezone`. Read-only.
- **Journey** — one planned trip origin→destination on a date/class. Fields: `id` (`jny_…`), `origin_eva_id`, `destination_eva_id`, `planned_departure`, `planned_arrival`, `duration_minutes`, `transfers`, `class`, `status` (`PLANNED`,`ADDED`,`ALTERED`,`PART_CANCELLED`,`CANCELLED`), `legs` (array), `fares_available`.
- **TrainLeg (TripLeg)** — one train product on a journey. Fields: `id`, `journey_id`, `line_name` (e.g. "ICE 78"), `product_type` (`high_speed`/`intercity`/`regional`/`night`), `carrier_name`, `direction`, `scheduled_departure`, `scheduled_arrival`, `stops` (array), `track`, `remarks`.
- **Stop** — origin/intermediate/destination point. Fields: `eva_id`, `name`, `scheduled_arrival`, `scheduled_departure`, `predicted_arrival`, `predicted_departure`, `arrival_status` (`SCHEDULED`/`PREDICTED`/`CANCELLED`/`PLATFORM_CHANGED`), `scheduled_platform`, `predicted_platform`, `arrival_delay_minutes`, `departure_delay_minutes`, `sequence`.
- **FareOffer** — a priced product for one journey+class. Fields: `id` (`off_…`), `journey_id`, `product_name` (`Super Sparpreis`,`Sparpreis`,`Flexpreis`), `class`, `price_per_passenger` (`{amount, currency}`), `total_price`, `railcard_reduction` (`{type, discount_percent}`), `conditions` (exchangeable, refundable, seat_reservation_required), `expires_at`.
- **Booking** — confirmed contract. Fields: `id` (`bk_…`), `booking_reference` (e.g. `BR-8F3K2L`), `journey_id`, `offer_id`, `passengers` (array), `class`, `total_amount`, `status` (`RESERVED`→`CONFIRMED`→`TICKETED`; `CANCELLED`), `payment_method`, `created_at`, `confirmed_at`, `ticketed_at`, `ticket_ids`.
- **BookingPassenger** — `id`, `booking_id`, `first_name`, `last_name`, `type` (`adult`,`child`,`youth`,`senior`), `birth_date`, `railcard`, `seat_preferences`.
- **Ticket** — issued proof of carriage. Fields: `id` (`tic_…`), `booking_id`, `booking_reference`, `passenger_ids`, `status` (`ISSUED`,`USED`,`EXPIRED`,`CANCELLED`), `travel_period_start`, `travel_period_end`, `seat_reservation` (`{coach, seat, car_class}`), `document_url`, `issued_at`, `cancelled_at`.
- **DelayEvent** — inbound disruption; the rights trigger. Fields: `id` (`dly_…`), `train_number`, `offering_line`, `leg_start_stop_id`, `leg_end_stop_id`, `departure_planned`, `departure_predicted`, `arrival_planned`, `arrival_predicted`, `arrival_delay_minutes`, `cause` (`operator`,`rolling_stock`,`passenger_incident`,`infrastructure`,`weather`,`force_majeure`), `journey_status_after`, `delivered_at`, `acknowledged`.
- **PassengerClaim** — a rights action opened against a DelayEvent. Fields: `id` (`clm_…`), `kind` (`compensation`,`refund`,`rerouting`,`seat_refund`), `booking_id`, `ticket_id`, `delay_event_id`, `claimant_name`, `claimed_amount`, `status` (`SUBMITTED`,`RESPONSIBLE`,`EXCLUDED`,`APPROVED`,`PAID`,`DECLINED`), `liability` (`responsible`/`excluded`), `decision_notes`, `payout` (`{mode:"money"|"credit", amount, currency, reference, paid_at, valid_until}`), `due_at`, `resolved_at`.
- **PassengerRightsDeadline** — derived obligation row (never stored): `deadline_id`, `subject_type`, `subject_id`, `category`, `obligation`, `basis_at`, `due_at`, `hours_remaining`, `status`, `consequence`.
- **ReferenceTable** — closed vocabularies (§6).

4. **Tools**

1. `get_desk_profile()` — seed: currency, class default, policy windows, `today`.
2. `get_reference_data(table, query, limit)` — vocabularies: product_types, fare_products, passenger_types, railcards, delay_causes, journey_statuses, claim_kinds, compensation_rates, booking_statuses, ticket_statuses, error_codes.
3. `search_stations(query, limit)` — discover `eva_id` codes before planning.
4. `get_station(eva_id)` — read one station.
5. `list_journeys(origin_eva_id, destination_eva_id, departing_at, class, passengers, max_transfers, filter_products)` — the core search; returns journeys with legs/status/realtime.
6. `get_journey(journey_id)` — refresh one journey incl. latest prognosis.
7. `list_fare_offers(journey_id, passengers)` — priced products for the journey.
8. `get_fare_offer(offer_id)` — conditions/expiry before booking.
9. `create_booking(selected_offer, passengers, payment_method, seat_reservations)` — reserve offer into a `RESERVED` booking; returns `booking_reference`.
10. `get_booking(booking_id)` — verification read.
11. `list_bookings(passenger_name, departure_from/to, status, limit)` — desk queue.
12. `issue_ticket(booking_id)` — confirm+pay+mint `Ticket` (+ seat); status→`TICKETED`; gates on payment and offer validity.
13. `list_tickets(booking_id, status, limit)` — ticket inventory.
14. `get_ticket(ticket_id)` — read ticket, travel window, seat.
15. `record_delay_event(...)` — deliver an inbound disruption into state; links eligible bookings whose leg it covers.
16. `compute_compensation(booking_id | delay_event_id)` — read-only decision support: percent (25/50), amount, `liability` (`responsible`/`excluded`).
17. `submit_compensation_claim(booking_id, delay_event_id, claimant_name)` — open claim; sets `due_at` = +30 days.
18. `pay_compensation(claim_id, mode, paid_at)` — pay money or mint travel credit (≥12-mo validity); claim→`PAID`. Paying after due_at is a violation.
19. `request_ticket_refund(booking_id|ticket_id, full_or_partial)` — per Art 17/19; `due_at`=+14 days.
20. `process_ticket_refund(claim_id, mode, paid_at)` — settle in money (default) or credit; voids ticket's onward validity.
21. `request_rerouting(booking_id, delay_event_id, preferred_window)` — open `rerouting` claim; find a comparable alternative.
22. `rebook_passenger(claim_id, new_journey_id, new_offer_id)` — move to comparable service at no extra cost; closes rerouting.
23. `cancel_booking(booking_id)` — pre-ticketing cancellation (recovery path).
24. `list_passenger_claims(kind, status, due_before, limit)` — rights work queue.
25. `get_passenger_claim(claim_id)` — decision/payout verification.
26. `list_deadlines(subject_id, category, horizon_hours, include_overdue)` — derived obligation inventory.
27. `check_compliance(subject_id, horizon_hours)` — audit gate: recompute all 2021/782 windows; cross-check liability vs delay cause; certify tickets consistent.

**Excluded as redundant/peripheral:** a read-only station departure board mirroring `get_journey`; batch fleet schedule/revenue admin; multi-operator interlining gets (one operator, self-contained).

5. **State & Rules**

- Booking: `RESERVED → CONFIRMED → TICKETED`; `CANCELLED` terminal pre-ticket. `issue_ticket` requires payment + a valid offer (`expires_at`). A reserved-but-unpaid booking lapses when its offer expires.
- Ticket: `ISSUED → USED` on effective travel date; `EXPIRED` when `travel_period_end` passes; `CANCELLED` only via processed refund.
- Passenger rights (2021/782): compensation **25%** for arrival delay **≥60 min**, **50%** for **≥120 min**, of the journey price, **only where attributable to the operator**; excluded for force majeure / third-party infrastructure / weather / passenger fault. Cause read from `DelayEvent`.
- Compensation **paid within one month** of a valid claim (`due_at` = submit + 30 days); late/unpaid = violation.
- Refund of a cancelled, not-provided service: **100% refund within 14 days**, in money; if travel credit offered it must be ≥12 months valid and refundable to money on request.
- Rerouting: **comparable alternative at no extra cost** within the desk's window.
- Claims are per (booking, delay) pairing; duplicates for the same DelayEvent are rejected; claims are non-transferable.
- Temporal: all `due_at`/`hours_remaining` derive from `DeskProfile.today`; compensation rate/liability recomputed by `check_compliance`, so a mis-recorded delay cause flips claim compliance status.

6. **Reference Data**

- **Product types**: `high_speed`, `intercity`, `regional`, `night`.
- **Fare products**: `Super Sparpreis` (non-refundable), `Sparpreis` (restricted), `Flexpreis` (exchangeable/refundable). `Deutschlandticket` modelled read-only (not valid on high-speed).
- **Passenger types**: `adult`, `child` (4–14), `youth` (15–26), `senior` (60+).
- **Railcards**: `BahnCard 25` (25%), `BahnCard 50` (50% Flexpreis), `BahnCard 100`.
- **Delay causes** (liability key): `operator` (responsible), `rolling_stock` (responsible), `passenger_incident` (responsible), `infrastructure` (excluded), `weather` (excluded), `force_majeure` (excluded).
- **Compensation rates**: `{min_delay:60, percent:25}`, `{min_delay:120, percent:50}`.
- **Journey statuses**: `PLANNED`, `ADDED`, `ALTERED`, `PART_CANCELLED`, `CANCELLED`.
- **Claim kinds**: `compensation`, `refund`, `rerouting`, `seat_refund`.
- **Booking**: `RESERVED`, `CONFIRMED`, `TICKETED`, `CANCELLED`. **Ticket**: `ISSUED`, `USED`, `EXPIRED`, `CANCELLED`.
- **Stations** (seed): Berlin Hbf (8011160), Hamburg Hbf (8002549), Frankfurt(Main)Hbf (8000105), Munich Hbf (8000261), Cologne Hbf (8000207), Hanover Hbf (8000152), Stuttgart Hbf (8000096), Leipzig Hbf (8010205), Dresden Hbf (8010085), Nuremberg Hbf (8000284), Bremen Hbf (8000050), Amsterdam Centraal (8400058), Paris Est (87271010), Zürich HB (8503000).

7. **Response Examples** (Hafas/DB + EU-law conventions; money as string decimals in EUR; times ISO 8601 with offset)

`list_journeys` success:
```
{"journeys":[{"id":"jny_1A2B","origin_eva_id":8011160,"destination_eva_id":8002549,
  "planned_departure":"2026-09-14T08:12:00+02:00","planned_arrival":"2026-09-14T11:45:00+02:00",
  "duration_minutes":213,"transfers":0,"class":"2","status":"PLANNED","fares_available":true,
  "legs":[{"id":"leg_11","line_name":"ICE 78","product_type":"high_speed","carrier_name":"DB Fernverkehr",
    "scheduled_departure":"2026-09-14T08:12:00+02:00","scheduled_arrival":"2026-09-14T11:45:00+02:00",
    "stops":[{"eva_id":8011160,"name":"Berlin Hbf","scheduled_departure":"2026-09-14T08:12:00+02:00",
       "predicted_departure":"2026-09-14T08:18:00+02:00","departure_delay_minutes":6,
       "scheduled_platform":"5","predicted_platform":"5"},
      {"eva_id":8002549,"name":"Hamburg Hbf","scheduled_arrival":"2026-09-14T11:45:00+02:00",
       "predicted_arrival":"2026-09-14T12:01:00+02:00","arrival_delay_minutes":16,
       "arrival_status":"PREDICTED","predicted_platform":"14"}]}]}]}
```

`get_fare_offer` success:
```
{"id":"off_5C6D","journey_id":"jny_1A2B","product_name":"Sparpreis","class":"2",
 "price_per_passenger":{"amount":"39.90","currency":"EUR"},
 "total_price":{"amount":"39.90","currency":"EUR"},
 "railcard_reduction":{"type":"BahnCard 25","discount_percent":25},
 "conditions":{"exchangeable":false,"refundable":false,"seat_reservation_required":false},
 "expires_at":"2026-09-12T23:59:00+02:00"}
```

`issue_ticket` confirmation:
```
{"id":"bk_8E9F","booking_reference":"BR-8F3K2L","journey_id":"jny_1A2B","offer_id":"off_5C6D",
 "status":"TICKETED","class":"2","total_amount":{"amount":"39.90","currency":"EUR"},
 "passengers":[{"id":"psg_1","first_name":"Anna","last_name":"Schmidt","type":"adult",
   "railcard":{"type":"BahnCard 25"}}],
 "tickets":[{"id":"tic_77AA","booking_reference":"BR-8F3K2L","status":"ISSUED",
   "travel_period_start":"2026-09-14T08:12:00+02:00","travel_period_end":"2026-09-14T11:45:00+02:00",
   "seat_reservation":{"coach":"21","seat":"42","car_class":"2"},
   "issued_at":"2026-09-10T10:04:00+02:00"}]}
```

`pay_compensation` result:
```
{"id":"clm_9D0E","kind":"compensation","booking_id":"bk_8E9F","ticket_id":"tic_77AA",
 "delay_event_id":"dly_5BA1","claimant_name":"Anna Schmidt",
 "claimed_amount":{"amount":"39.90","currency":"EUR"},
 "liability":"responsible","status":"PAID",
 "decision_notes":"arrival delay 76min => 25% of price",
 "due_at":"2026-10-15T23:59:59+02:00",
 "payout":{"mode":"money","amount":"9.98","currency":"EUR","reference":"PY-44321",
   "paid_at":"2026-09-16T12:30:00+02:00","valid_until":null}}
```

List envelope and error envelope (Hafas-style paging / DB error shape, adapted):
```
list:  {"count":2,"next":null,"data":[ ...journeys or claims... ]}
error: {"error":{"code":"OFFER_EXPIRED","message":"The selected fare offer is no longer available; refresh get_fare_offer and rebook.","fields":["offer_id"]}}
```

**Sources relied on (no live access this run):** the open-source `hafas-client` (GitHub, public-transport) documentation of the Deutsche Bahn Hafas `journeys`/station/fare reader interface and its journey/stop/leg JSON shapes; Deutsche Bahn retail fare families and BahnCard reduction conventions; **Regulation (EU) 2021/782** (rail passengers' rights, recast), in force since 7 June 2023 — Arts. 16 (delay compensation 25%/50% at 60/120 min where attributable), 17/19 (reimbursement/refund), 18 (rerouting), 20 (payment within one month, refund within 14 days, travel credit ≥12 months), 22 (rebooking), 24 (assistance).