# RailTravelBookingFulfillmentDesk

1. **Direction**
A corporate/travel-agency **rail booking and fulfillment desk** reproducing the **Amadeus Self-Service Rail API v3** lifecycle — station search → rail offer-search → seat-map → booking → order/tickets → post-booking ancillaries → refunds — for one retail booking operator. It fills the one gap in the travel corner (air ticketing and hotel FM exist; **ground rail** does not) with a self-contained rail OBT whose counterparties (rail carriers, rail travellers, ticket-issuing system) live entirely in desk state.

2. **Overview**
The desk is a rail OBT operator working a portfolio of rail bookings on behalf of rail travellers. It owns the **Station** reference (needed to build any search), the **RailOffer** quoted by rail carriers (with its passengers, itineraries, price, refundability and purchase conditions), the **Order** record (the PNR-less rail booking with `status` `PENDING` → `CONFIRMED`, holding the issued **RailTicket**s), post-booking **Ancillary** add-ons (seat reservation, catering, travel-insurance, loyalty points) and the **Refund** ledger (money-back vs voucher refunds). The agent searches stations, runs an offer search for a journey, books a priced offer (paying by card), reads back the confirmed order and its tickets, sells ancillaries up to their cutoff, and submits/tracks refunds of refundable tickets before departure. Every dated obligation (offer expiry, pending-order payment deadline, ticket-collection window, refund-before-departure cutoff, ancillary booking cutoff) is derived on demand against `DeskProfile.today` and a rail-carrier holiday/downtime calendar, surfaced as a deadline inventory and audited by a compliance gate. All counterparty events (carrier confirmations, ticket issuance, refund adjudication) are records whose states advance within the desk; no external service or credential is needed.

Source: the **Amadeus Self-Service Rail API v3** developer documentation (developers.amadeus.com, product *"Rail – Seat Map, Booking and Ancillaries"*) and its v3 *Refunds* endpoint documentation; field names, nesting, enums and envelopes follow that documentation (JSON, camelCase).

3. **Entities**
All money fields follow Amadeus conventions: decimal amounts in the offer/order currency, `currency` code string alongside.

- **DeskProfile** — singleton identity and the clock/policy configuration every derivation reads.
  - `desk_id` (string), `operator_name` (string), `billing_currency` (string, default `EUR`), `agency_id` (string, e.g. `TST-AG-0001`), `point_of_sale` (string, default `FR`), `simulated_today` (datetime), `distance_unit` (string enum `KM|MI|MILES`), `card_fee_pct` (number), `policy_windows` (object: `offer_validity_minutes`, `pending_payment_minutes`, `return_refund_days_if_unused`, `station_collect_advance_minutes`, `ancillary_cutoff_minutes`, `holiday_calendar`), `carrier_down_schedule` (array).
- **Station** — read-only reference returned by `search_stations`.
  - `code` (string, e.g. `ASDG`|`XPG`), `name` (string), `cityCode` (string), `countryCode` (string), `timeZone` (string), `type` (enum `RAIL_STATION|METRO_STATION`), `latitude`/`longitude` (number), `isSubjectToGrid` (boolean), `isInJJ` (boolean), `isBus` (boolean).
- **ReferenceTable** — closed vocabularies read via `get_reference_data` (passenger categories, ticket types/delivery types, cabin types, offer purchase conditions/booking parameters, ancillary service codes, refund status codes, order status codes, carrier company codes, error codes).
- **RailOffer** — the priced, expiring, bookable quote from `create_offer_search`; the only source of prices, refundability and ancillaries.
  - `id` (string, e.g. `NdlrJ4bI5Xut`), `type` (=`rail-offer`), `offerType` (enum `RAIL_OFFER|RAIL_DEAL`), `offerSearchId` (string, links the search), `exchangeableOnly` (bool), `itineraries` (array of `Itinerary`), `passengers` (array of `Passenger`), `price` (object `{currency,total,grandTotal,billingCurrency,base,taxes}`), `payments` (array), `cardFees` (array), `refundable` (bool), `refundInfo` (object `{ticketRule,refundCharge}`), `exchangeInfo` (object `{ticketRule,exchangeCharge}`), `bookingParameters` (object `{purchaseConditions:[…],underAge,nonSmoking,travelInsuranceInd}`), `travelAgency` (object), `reservations` (array), `tickets` (array of `RailTicket`), `linkedOffers` (array), `services` (object `{seatReservation,catering,lounge,loyaltyPoint,insurance,specialService}`), `expiresAt` (datetime, derived), `createdAt` (datetime).
  - **Itinerary** — `departure` (object `{location,date}`), `arrival` (object `{location,date}`), `duration` (string), `segments` (array of **Segment**).
  - **Segment** — `train` (object `{id,carrierCompanyCode,carrierCompanyName,number,type,name,uniqueName}`), `cabin` (object `{bed,compartment,restaurant}`), `operatingCompany` (object), `marketingCompany` (object), `terminal` (object `{departure,arrival}`), `stopOvers` (array), `duration` (string), `departure`/`arrival` (objects).
  - **Passenger** — `id` (e.g. `ADT`), `category` (enum `ADT|CHD|YTH|MIL|SEA|GAG`), `bookingFee` (object), `freeBaggage` (object), `fcs` (array).
- **SeatMap** — per-train-per-user-segment seating offered by `get_seat_map`; agnostic of the rail carrier's seat-map naming.
  - `id` (string), `type` (=`seat-map`), `departure`/`arrival` (objects), `carriages` (array of `{type,segment,…}`), `userSegmentId` (string), `bookingCode` (string), `serviceTypeCode` (string). Seat attributes `{seatNumber,type,charges,position,bike,table,wheelchair,quietArea,…}`.
- **AncillaryService** — a bookable rail ancillary shown on the offer or order.
  - `id` (string), `type` (enum `seatReservation|catering|lounge|loyaltyPoint|insurance|specialService|buggy`), `name` (string), `description` (string), `fee` (object `{currency,total}`), `quantity` (int), `segmentIds` (array), `passengerIds` (array), `bookBy` (datetime, derived cutoff), `availability` (int).
- **Order** — the core booking record (the Amadeus **rail order**); the PNR-less state machine.
  - `id` (string, e.g. `R1GZNCTZKV5X`), `type` (=`rail-order`), `offerId` (string), `status` (enum `PENDING|CONFIRMED`, plus terminal `CANCELLED|DELETED`), `passengers` (array, with `identityDocuments`), `bookingParameters` (object, incl. `purchaseConditions`), `tickets` (array of `RailTicket`), `travelAgency` (object), `card` (object, masked), `totalAmount` (object `{currency,total}`), `createdAt` (datetime), `updatedAt` (datetime), `confirmedAt` (datetime), `cancelledAt` (datetime), `availableAncillaryOffers` (array of `AncillaryService`), `validatedForPay` (bool).
  - **RailTicket** — `uniqueIdentifier` (string), `type` (enum `eTicket|HOME_DELIVERY|STATION_COLLECTION|MAIL_COLLECTION`), `deliveryType` (string), `scheduleNumber` (string), `ticketNumber` (string), `printing` (string), `itineraryNo` (string), `issueInstructions` (object), `collectBy` (datetime, derived).
- **Refund** — the submitted refund request and its adjudication ledger.
  - `id` (string, e.g. `RGI0ZZ33VV9S`), `type` (=`refund-response`), `orderId` (string), `refundAmount` (object `{currency,total}`), `refundStatus` (enum `PENDING|ACCEPTED|REFUNDED|REJECTED|CANCELLED|EXPIRED`), `refundDate` (datetime), `paymentRefund` (object `{amount,currency,refundMethod}`), `voucherRefund` (object `{amount,currency,voucherNumber}`), `validity` (object), `refunds` (array of per-ticket refund detail `{ticketNumber,status,…}`), `submittedAt` (datetime), `decisionDueAt` (datetime, derived).
- **Deadline** — derived, never-stored obligation row computed against `DeskProfile.simulated_today` and the carrier holiday/downtime calendar; returned by `list_deadlines` and attached as `nextDeadline` on offers/orders.
  - `deadline_id`, `kind` (enum: `OFFER_EXPIRY`, `PENDING_PAYMENT`, `TICKET_COLLECT`, `REFUND_CUTOFF`, `ANCILLARY_CUTOFF`, `REFUND_DECISION`), `subject_type` (`offer|order|refund|ticket`), `subject_id`, `obligation` (string), `basis_at` (datetime), `due_at` (datetime), `minutes_remaining` (int), `status` (`OPEN|OVERDUE|ACCEPTED|CLOSED`), `consequence` (string).
- **DeskEvent** — append-only audit ledger of every state advance landing in the rail system.
  - `event_id`, `kind`, `subject_type`, `subject_id`, `created_at` (datetime), `payload_ref` (string).

4. **Tools** (21 — all curried from the real Amadeus Rail endpoints)
- `get_desk_profile` — read identity, currency, policy windows, holiday calendar and `simulated_today`; precondition for every derivation. (Endpoints `GET /v1/reference-data/…` config analog; desk-local.)
- `get_reference_data` (table, query, limit) — discover closed vocabularies (passenger categories, ticket/delivery types, cabin codes, purchase conditions, ancillary codes, refund/order statuses, carrier codes, error codes) before authoring any call.
- `search_stations` (query, countryCode, limit) — *core discovery*: Amadeus `GET /v3/rail/station-search`; returns matching stations to supply `location` codes for `create_offer_search`.
- `create_offer_search` (from, to, departDate, returnDate, departBy/arriveBy, passengers, segmentRestrictions, onTimePerformance, ticketingPackage, purchaseConditions) — *core search*: Amadeus `POST /v3/rail/offer-search`; yields `offerSearchId` and an array of priced `RailOffer`s whose `id`s feed booking.
- `list_offers` (offerSearchId, sort, maxItineraries, limit, cursor) — read/searchable queue of the offers from one search, to rank before booking.
- `get_offer` (offerId) — *verification read*: refresh one offer's price, refundability, `expiresAt` and derive `nextDeadline`; the canonical read before `create_booking`.
- `get_seat_map` (offerId, userSegmentIds, departureDate) — Amadeus `POST /v3/rail/seat-map`; inspect seat availability/charges for ancillaries before booking (optional but feeds seat-reservation).
- `list_offer_ancillary_services` (offerId) — read the offer's embedded `services` (seat reservation, catering, lounge, loyalty, insurance, special service) as bookable `AncillaryService`s.
- `create_booking` (offerId, passengers[with identityDocuments], bookingParameters, payment) — *core create*: Amadeus `POST /v3/rail/booking`; validates the offer is not expired, seats ancillaries, charges the card, and returns the `Order` (with tickets for eTicket delivery, `collectBy` for station collection). Order starts `PENDING` where the carrier defers; usually becomes `CONFIRMED`.
- `get_order` (orderId) — *verification read*: Amadeus `GET /v3/rail/orders/{orderId}`; full order with status, tickets, passengers and available post-booking ancillaries; returns ids for payment, tickets, ancillary and refund calls.
- `list_orders` (status, from, to, passengerName, offerSearchId, limit, cursor) — the work queue of the desk's rail bookings with `nextDeadline` attached for prioritisation.
- `pay_order` (orderId, payment) — *recovery/close of hold*: Amadeus `POST /v3/rail/orders/{orderId}/card` (card-payment for a deferred order); captures card payment and moves a `PENDING` order to `CONFIRMED`, issuing tickets before `PENDING_PAYMENT` due.
- `get_order_tickets` (orderId) — Amadeus `GET /v3/rail/orders/{orderId}/tickets`; read the issued tickets (uniqueIdentifier, type, deliveryType, ticketNumber) and their collect/printing instructions and deadlines.
- `update_order` (orderId, passenger, bookingParameters) — amend a not-yet-paid order's passenger identity documents or booking parameters (non-smoking, purchase conditions) before payment.
- `cancel_order` (orderId, reason) — Amadeus `DELETE /v3/rail/booking/{orderId}`; delete a `PENDING` (unpaid) order to release the reserved seats; a terminal action distinct from refund.
- `book_ancillary` (orderId, ancillaryId, quantity, passengerIds, seatMapData) — Amadeus `POST /v3/rail/ancillaries/{ancillaryId}/booking`; sell a post-booking ancillary (seat reservation/insurance) on a `CONFIRMED` order before its `ANCILLARY_CUTOFF`.
- `create_refund` (orderId, confirmationContact, reason, passenger, residentCountry, taxes, refunds[segment refs]) — *core settle/reverse*: Amadeus `POST /v3/rail/refunds`; submit a refund of a refundable order; validates the refund-before-departure rule and refundability (`refundInfo.ticketRule`), returns a `Refund` `PENDING`.
- `get_refund` (refundId) — *verification read*: Amadeus `GET /v3/rail/refunds/{refundId}`; read refund status, accepted/refunded amount, payment vs voucher refund.
- `list_refunds` (orderId, status, from, to, limit) — queue/history of refunds with derived `REFUND_DECISION` deadlines.
- `list_deadlines` (kind, subject_id, horizon_minutes, include_overdue) — the derived obligation inventory recomputed against `simulated_today` and the holiday/downtime calendar.
- `check_compliance` (as_of_date, horizon_minutes) — audit one order or the whole desk for expired offers booked, unpaid `PENDING` orders past due, uncollected station tickets, refunds past the departure cutoff, and reconcile order vs ticket state.

*Excluded as redundant/peripheral (source endpoints deliberately not surfaced):* the PRM/special-assistance full passenger-flow, loyalty-program membership management, multi-offer `linkedOffers` combining, boarding/embarkation document microflow, and the standalone "create traveler" authoring — each is either a thin getter, an admin alias, or out of the core book→ticket→refund set.

5. **State & Rules**
- **Offer lifecycle:** `create_offer_search` returns offers with `expiresAt` derived as `searchedAt + offer_validity_minutes` (policy window, default 30 min; rail carriers commonly hold reservations for ~15–120 min). `create_booking` rejects an offer past `expiresAt` (error raises a `OFFER_EXPIRY` deadline violation). Booking an expired offer is the canonical compliance violation.
- **Order lifecycle:** `create_booking` creates an `Order` that is `CONFIRMED` immediately for paid eTicket deliveries, or `PENDING` where the carrier defers ticketing; a `PENDING` order must be paid via `pay_order` before `PENDING_PAYMENT` due (`createdAt + pending_payment_minutes`), else the carrier releases the seats. `CONFIRMED` orders carry issued tickets; `cancel_order` only applies to a `PENDING` order (terminal `DELETED`). Once `CONFIRMED`, the only reversal is `create_refund`.
- **Ticket rules:** eTicket orders issue immediately on confirmation. `STATION_COLLECTION` / `MAIL_COLLECTION` tickets set `collectBy = departureTime - station_collect_advance_minutes`; uncollected-by-departure is an `OVERDUE TICKET_COLLECT` compliance finding. Every `CONFIRMED` order must have at least one issued ticket — a confirmed order with zero tickets is a hard compliance violation.
- **Refundability rule:** `create_refund` is gated by the offer's `refundInfo.ticketRule` (e.g. `TCC`/`SABRE` flex codes). Non-refundable tickets (`refundable=false`) are rejected with a `REFUND_CUTOFF`/eligibility error. Refundable tickets must be refunded **before the first departure** of the itinerary (the `return_refund_days_if_unused` window applies to fully-unused return legs). A refund submitted after departure of a used segment is rejected.
- **Refund lifecycle:** `create_refund` returns `Refund` `PENDING`; the carrier adjudicates → `ACCEPTED` (amount held or voucher minted), `REFUNDED` (money-back or voucher issued), `REJECTED` (or `CANCELLED` by agency, `EXPIRED` if unanswered by `decisionDueAt = submittedAt + decision_window`). `ACCEPTED` refunds carry `paymentRefund` (money to card) or `voucherRefund` (rail voucher number) per the `refundMethod`. A refund cannot be re-submitted while a `PENDING` refund exists for the same order.
- **Ancillary rules:** seat reservation and insurance ancillaries are bookable from the offer (`list_offer_ancillary_services`) or post-booking (`book_ancillary`) up to `ANCILLARY_CUTOFF` (`departure - ancillary_cutoff_minutes`). Ancillary `fee` is added to the order total; a pre-departure seat/insurance sale after cutoff is rejected.
- **Temporal enforcement:** every rule above is derived against `DeskProfile.simulated_today` plus the carrier `holiday_calendar`/`carrier_down_schedule` (a scheduled carrier outage blocks `create_offer_search`/`create_booking` for that window and offsets no clocks). `list_deadlines` and `check_compliance` recompute on demand; deadlines are never stored.

6. **Reference Data** (shipped, read via `get_reference_data`)
- **stations** (15): `XPG` Gare du Nord, Paris 🇫🇷; `XDL` Gare de Lyon, Paris 🇫🇷; `ASDG` Amsterdam Centraal 🇳🇱; `MYB` St Pancras International, London 🇬🇧; `ZYR` Bruxelles-Midi 🇧🇪; `QKL` Köln Hbf 🇩🇪; `KFF` Frankfurt (M) Hbf 🇩🇪; `XZZ` Stuttgart Hbf 🇩🇪; `BSL` Basel SBB 🇨🇭; `ZRH` Zürich HB 🇨🇭; `GVA` Genève Cornavin 🇨🇭; `QYG` Roma Termini 🇮🇹; `XMS` Madrid Chamartín 🇪🇸; `XFRA` Wien Hbf 🇦🇹; `QYC` Lausanne 🇨🇭.
- **passenger_categories** (6): `ADT` Adult, `CHD` Child, `YTH` Youth, `MIL` Military, `SEA` Senior, `GAG` Group.
- **ticket_types/delivery_types** (4): `eTicket` · Electronic; `HOME_DELIVERY` · posted; `STATION_COLLECTION` · collect-at-station; `MAIL_COLLECTION` · mailed.
- **cabin_types** (3): `bed`, `compartment`, `restaurant`.
- **offer_purchaseConditions** (2): `ABE` · advance booking exemption; `TCC` · travel class conditions (reservation held).
- **ancillary_service_codes** (6): `seatReservation`, `catering`, `lounge`, `loyaltyPoint`, `insurance`, `specialService`.
- **order_statuses** (4): `PENDING`, `CONFIRMED`, `CANCELLED`, `DELETED`.
- **refund_statuses** (6): `PENDING`, `ACCEPTED`, `REFUNDED`, `REJECTED`, `CANCELLED`, `EXPIRED`.
- **carrier_company_codes** (8): `9B/SBB-ISO 247` Swiss Railways; `8B/Thalys`; `RES/TGV INOUI (SNCF)`; `2C/SNCF`; `ASH/Amtrak`; `9V/DB`; `X/Vy`; `0/Nederlandse Spoorwegen`.
- **error_codes** (8): `32171` invalid input data; `38197` resource not found; `1092` invalid combination; `1093` contradiction; `39151` eligibility (non-refundable); `39152` expired offer; `39153` past departure cutoff; `39100` recurring parameter.

7. **Response Examples** (Amadeus conventions — JSON, camelCase; list envelopes carry `meta`)
- **Success — `create_offer_search` (`POST /v3/rail/offer-search`, 200)**:
```json
{
  "data": [
    {
      "id": "NdlrJ4bI5Xut",
      "type": "rail-offer",
      "offerType": "RAIL_OFFER",
      "exchangeableOnly": false,
      "itineraries": [
        {
          "departure": { "location": "XPG", "date": "2026-03-20T08:30:00+01:00" },
          "arrival": { "location": "ASDG", "date": "2026-03-20T11:40:00+01:00" },
          "duration": "PT3H10M",
          "segments": [ {
            "train": { "id": "S1", "carrierCompanyCode": "2C", "carrierCompanyName": "SNCF", "number": "9168", "type": "TGV", "name": "Thalys" },
            "cabin": { "bed": false, "compartment": false, "restaurant": true },
            "operatingCompany": { "code": "2C", "name": "SNCF" },
            "marketingCompany": { "code": "2C", "name": "SNCF" },
            "terminal": { "departure": "1", "arrival": "2" },
            "stopOvers": [],
            "departure": { "location": "XPG", "date": "2026-03-20T08:30:00+01:00" },
            "arrival": { "location": "ASDG", "date": "2026-03-20T11:40:00+01:00" }
          } ]
        }
      ],
      "passengers": [ { "id": "ADT", "category": "ADT", "bookingFee": { "amount": 0, "currency": "EUR" }, "freeBaggage": {} } ],
      "price": { "currency": "EUR", "total": 99.00, "grandTotal": 100.00, "billingCurrency": "EUR", "base": 99.00, "taxes": 1.00 },
      "payments": [],
      "cardFees": [ { "paymentMethod": "CARD", "fee": 1.00, "currency": "EUR", "text": "Ticket fee" } ],
      "refundable": true,
      "refundInfo": { "ticketRule": "TCC", "refundCharge": 0 },
      "exchangeInfo": { "ticketRule": "", "exchangeCharge": 30 },
      "bookingParameters": { "purchaseConditions": ["TCC"], "underAge": false, "nonSmoking": true, "travelInsuranceInd": false },
      "travelAgency": { "name": "DeskRail", "segment": "9500" },
      "reservations": [],
      "tickets": [ { "uniqueIdentifier": "NB123456789", "type": "eTicket", "scheduleNumber": "1", "itineraryNo": "1" } ],
      "services": { "seatReservation": { "available": true, "fee": { "currency": "EUR", "total": 5.00 } } },
      "linkedOffers": [],
      "expiresAt": "2026-03-19T09:00:00Z",
      "createdAt": "2026-03-19T08:30:00Z"
    }
  ],
  "meta": { "count": 1, "links": { "self": "https://test.api.amadeus.com/v3/rail/offer-search" } }
}
```
- **Success — `create_booking` (`POST /v3/rail/booking`, 201)** returns the created order:
```json
{
  "data": {
    "id": "R1GZNCTZKV5X",
    "type": "rail-order",
    "offerId": "NdlrJ4bI5Xut",
    "status": "CONFIRMED",
    "passengers": [ { "id": "ADT", "category": "ADT", "identityDocuments": [ { "documentType": "PASSPORT", "number": "P9876543", "expiryDate": "2030-01-01" } ] } ],
    "bookingParameters": { "purchaseConditions": ["TCC"], "underAge": false, "nonSmoking": true, "travelInsuranceInd": false },
    "tickets": [ { "uniqueIdentifier": "NB123456789", "type": "eTicket", "ticketNumber": "1234567890", "printing": false, "scheduleNumber": "1", "itineraryNo": "1" } ],
    "travelAgency": { "name": "DeskRail", "segment": "9500" },
    "card": { "number": "0000 0000 0000 4242", "paymentAccount": "credit" },
    "totalAmount": { "currency": "EUR", "total": 100.00 },
    "createdAt": "2026-03-19T08:31:00Z",
    "confirmedAt": "2026-03-19T08:31:00Z",
    "availableAncillaryOffers": [ { "id": "ANC_SEAT_9001", "type": "seatReservation", "name": "Seat reservation", "fee": { "currency": "EUR", "total": 5.00 }, "quantity": 1 } ]
  }
}
```
- **List — `list_orders`** (Amadeus-style page with `meta`): each item the order object above with an attached `nextDeadline`:
```json
{
  "data": [ { "id": "R1GZNCTZKV5X", "type": "rail-order", "status": "PENDING", "offerId": "NdlrJ4bI5Xut", "totalAmount": { "currency": "EUR", "total": 100.00 }, "createdAt": "2026-03-19T08:31:00Z", "nextDeadline": { "kind": "PENDING_PAYMENT", "dueAt": "2026-03-19T13:31:00Z", "minutesRemaining": 290, "status": "OPEN" } } ],
  "meta": { "count": 1, "links": { "self": "https://test.api.amadeus.com/v3/rail/orders" } }
}
```
- **Success — `create_refund` (`POST /v3/rail/refunds`, 201)**:
```json
{
  "data": {
    "id": "RGI0ZZ33VV9S",
    "type": "refund-response",
    "orderId": "R1GZNCTZKV5X",
    "refundAmount": { "currency": "EUR", "total": 100.00 },
    "refundStatus": "PENDING",
    "refundDate": "2026-03-19T09:00:00Z",
    "paymentRefund": { "amount": 100.00, "currency": "EUR", "refundMethod": "CREDIT_CARD" },
    "refunds": [ { "ticketNumber": "1234567890", "status": "PENDING" } ],
    "submittedAt": "2026-03-19T09:00:00Z"
  }
}
```
- **Error envelope** (Amadeus `errors` block, e.g. expired offer on `create_booking`):
```json
{
  "errors": [
    {
      "status": 400,
      "code": 39152,
      "title": "Offer expired",
      "detail": "The rail offer NdlrJ4bI5Xut has expired. Run a new offer search before booking."
    }
  ]
}
```
List/get reads, `get_order_tickets` and `get_refund` return the same `{"data": …}` envelope; seat-map returns `{"data": [{"id":…,"type":"seat-map","carriages":[…]}]}`.