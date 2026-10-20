# TruckloadFreightBrokerageDesk — Research Report

## 1. Direction

A **truckload (FTL) freight-brokerage load-booking and settlement desk** for one licensed property broker: quote shipper freight, cover loads with vetted motor carriers, execute pickup/delivery with appointments and detention accrual, and settle both the broker→carrier payment and the shipper→broker invoice. This fills the missing **outbound load-sourcing and capacity-covering** layer: the catalogue already owns inbound parcel (FreightShipOperationsDesk, ParcelCarrierOperationsDesk), inbound LTL bill-audit/payment (FreightTransportationPaymentAuditDesk), and ocean forwarding (OceanCargoFreightForwardingDesk), but no environment owns the full-truckload **booking and covering lifecycle** operators work daily in a brokerage/broker-TMS.

## 2. Overview

The environment models one property broker's operation. The central resource is the **Load** (a shipper's full-truckload move between an origin and a destination). The desk (1) creates a Load and prices it to a **ShipperClient** via a **LoadQuote**; (2) posts it to vetted **Carrier** partners who submit **CapacityQuotes**, and selects one to **cover** the load with agreed rate and appointment windows; (3) executes the move — schedule and record **pickup/delivery timings**, accrue **detention** after free time, and append an immutable **TrackingEvent** ledger; and (4) settles — pays the carrier under **QuickPay** terms and bills the shipper on periodic invoice terms, net of detention/accessorials. The FMCSA (MC authority, BMC-84 bond) and other counterparties are records in desk state; every dated obligation (quote validity, cover deadline, appointment cutoffs, detention clock, carrier pay, shipper invoice aging, records retention) is derived on demand against `DeskProfile.today`.

The quote/book surface follows the **Uber Freight Broker API** conventions (developer.uberfreight.com: `quote` → `book` → `shipment` → status events); the carrier-vetting and broker-carrier/shipper settlement surfaces follow **broker-TMS practice (McLeod PowerBroker / TMW / C.H. Robinson Navisphere class objects)**, since the public Uber Freight API does not expose those. FMCSA rules are sourced from **49 CFR Part 371 (broker records)**, **49 CFR Part 387 (financial responsibility, BMC-84 broker bond)**, and **49 CFR Part 390/391 (carrier registration context)**.

## 3. Entities

### DeskProfile
Broker identity and the single simulated clock.
| field | type | constraints/default | description |
|---|---|---|---|
| broker_id | string | PK | Broker identity |
| legal_name | string | | Legal entity |
| mc_number | string | MC-xxxxxx | FMCSA motor carrier/property broker number |
| fmcsa_docket | string | | Optional FF number for brokers |
| base_currency | string | "USD" | Settlement currency |
| bond | object | `{type:"BMC-84_BROKER_BOND", amount:75000}` | Broker surety bond record (49 CFR 387.307) |
| policy_windows | object | see defaults | quickpay, invoice aging, cover, quote validity, detention free-time, pickup/delivery cutoffs, records retention |
| today | datetime | simulated now | All derivations read this |

### ShipperClient
The customer whose freight the broker covers; receives invoices.
| field | type | description |
|---|---|---|
| shipper_client_id | string | PK (`CUS-...`) |
| name, address, contact, email | | Contact master |
| liability_limit_usd | number | Optional declared liability cap |
| default_invoice_term | enum | NET_15 / NET_30 / NET_45 / NET_60 |
| status | enum | ACTIVE / ON_HOLD / CLOSED |
| created_at | datetime | |

### Carrier
A vetted motor carrier whose equipment hauls; receives settlement.
| field | type | description |
|---|---|---|
| carrier_id | string | PK (`CA-...`) |
| legal_name, dba, mc_number, dot_number | | FMCSA identity |
| authority | object | `status` (ACTIVE/INACTIVE/REVOKED/EXPIRED), verified_at |
| insurance | object | `bipd_tier` (MIN_750K/1M/5M), policy_number, effective/expires |
| equipment_types | list | Constrained to this carrier's fleet |
| lanes | list | Origin/dest zones this carrier covers |
| quickpay | object | term (STANDARD_30/QUICKPAY_7/QUICKPAY_3/QUICKPAY_1_DISCOUNT/FACTOR), discount_pct |
| status | enum | VETTED / PENDING_VETTING / SUSPENDED / TERMINATED |
| created_at | datetime | |

### Load
The central state machine — the shipper's FTL move.
| field | type | description |
|---|---|---|
| load_id | string | PK; shipment number `SH-<digits>` |
| shipper_client_id | FK | |
| origin | object | city, state, zip, plus actual pickup window (earliest/latest) |
| destination | object | city, state, zip, plus delivery appointment, load_must_arrive_by |
| equipment_type | enum | VT53 / FR53 / RF53 / ... |
| weight_lbs | number | |
| freight_class | enum | NMFC 50–500 sample |
| pallet_count, pieces | number | |
| status | enum | DRAFT → QUOTED → COVERING → COVERED → BOOKED → PICKED_UP → IN_TRANSIT → DELIVERED → SETTLED; branches PENDING_CANCEL / CANCELLED / REJECTED |
| load_quote_id | FK, nullable | Quote issued to shipper |
| cover | object, nullable | carrier_id, agreed_carrier_rate, driver_name, driver_phone, tractor_plate |
| covering_deadline | datetime | Derived: quote valid_until | latest time to cover |
| detention | state on Load | accrual_start, free_time_hours, accrual_end, total_detention_hours, detention_rate |
| cancel_reason | string, nullable | |
| created_at, updated_at | datetime | |

### LoadQuote
The rate delivered to the shipper (Uber Freight `quote` object).
| field | type | description |
|---|---|---|
| quote_id | string | PK; `Q-<uuid>` |
| load_id | FK | |
| rate | object | amount USD (2dp), currency |
| valid_until | datetime | Quote expiry, drives cover deadline |
| pickup_window_start/end, load_must_arrive_by | datetime | Copied from Load |
| status | enum | QUOTED / EXPIRED / BOOKED / CANCELLED |
| created_at | datetime | |

### CapacityQuote
A carrier's offer to haul a posted load (broker load-board / reverse-auction record).
| field | type | description |
|---|---|---|
| capacity_quote_id | string | PK; `CQ-...` |
| load_id | FK | |
| carrier_id | FK | |
| amount | number | Carrier's rate (USD) |
| pickup_window_offer, delivery_offer | datetimes | |
| status | enum | PENDING / COUNTER / ACCEPTED / DECLINED / EXPIRED |
| submitted_at, responded_at | datetime | |

### TrackingEvent
Immutable per-load movement ledger.
| field | type | description |
|---|---|---|
| event_id | string | PK |
| load_id | FK | |
| event_code | enum | PICKED_UP / DEPARTED / IN_TRANSIT / APPOINTMENT_SET / DELIVERED / DELAYED / CANCELLED |
| occurred_at | datetime | |
| location | object | city/state |
| note | string | |

### DetentionCharge
Materialised detention accrual on a load (free-time overage).
| field | type | description |
|---|---|---|
| detention_id | string | PK; `DET-...` |
| load_id | FK | |
| location | enum | ORIGIN / DESTINATION |
| free_time_hours | number | default 2 |
| accrual_start | datetime | appointment arrive or actual arrival, whichever is later |
| accrual_end | datetime | actual tender/pick/delivered |
| total_hours | number | rounded (e.g. to 0.25h) |
| rate_usd_per_hour | number | |
| amount_usd | number | rate × hours |
| approved | bool | Gate for carrier settlement inclusion |

### LoadDocument
Supporting paperwork (BOL, rate confirmation, accessorial, POD).
| field | type | description |
|---|---|---|
| document_id | string | PK; `DOC-...` |
| load_id | FK | |
| doc_type | enum | BILL_OF_LADING / RATE_CONFIRMATION / ACCESSORIAL / PROOF_OF_DELIVERY / INVOICE / SETTLEMENT |
| file_ref | string | |
| uploaded_at | datetime | |

### CarrierSettlement
The broker→carrier payment batch for one carrier.
| field | type | description |
|---|---|---|
| settlement_id | string | PK (`SET-...`) |
| carrier_id | FK | |
| load_ids | list | Loads paid |
| gross | number | Sum of agreed carrier rates |
| accessorials | number | Approved detention + surcharges |
| adjustments | number | Corrections |
| net | number | gross + accessorials + adjustments − quickpay discount |
| quickpay_discount | number | |
| status | enum | DRAFT / APPROVED / PAID / VOIDED |
| due_at | datetime | Derived from quickpay term vs delivery |
| paid_at, payment_reference | | |

### ShipperInvoice
The broker→shipper invoice for covered loads, net of bid/client terms.
| field | type | description |
|---|---|---|
| invoice_id | string | PK (`INV-...`) |
| shipper_client_id | FK | |
| load_ids | list | |
| period_start/end | datetime | |
| freight | number | Sum of quoted/billed rates |
| accessorials | number | Detention/surcharges billed |
| total | number | |
| status | enum | OPEN / SENT / PAID / VOIDED |
| issued_at, due_at (net term from issue), paid_at | datetime | |

### Deadline
Derived dated-obligation inventory (never stored; computed against `today`).
| fields | deadline_id, category, subject_type, subject_id, obligation, basis_at, due_at, hours_remaining, status, consequence, regulation |

### ReferenceTable
Shipped controlled vocabularies.

### DeskEvent
Append-only mutation ledger (event_id, entity_ref, type, created_at, payload_ref).

## 4. Tools (29)

Core use-cases: (a) onboard CUS/CA + vet; (b) create + quote load; (c) cover by soliciting/selecting carrier; (d) execute (appointments, detention, tracking); (e) settle carrier + invoice shipper; (f) amend/cancel; (g) compliance gate.

1. `get_desk_profile` — desk identity, windows, today. Parameters: none.
2. `get_reference_data` — vocab tables. Params: table, query, limit.
3. `list_shipper_clients` — discovery CUS by status/name. Params: status, query, limit.
4. `get_shipper_client` — full detail incl. invoice term. Params: shipper_client_id.
5. `create_shipper_client` — onboard. Params: name, address, contact, liability_limit_usd, default_invoice_term.
6. `list_carriers` — CAs by authority/equipment/lanes. Params: authority_status, equipment_type, lane, limit.
7. `get_carrier` — full carrier detail incl. insurance/quickpay. Params: carrier_id.
8. `verify_carrier_authority` — (re)check FMCSA authority + insurance; updates Carrier.status/insurance; gate for covering. Params: carrier_id.
9. `create_load` — draft a Load. Errors if lane/equipment/window invalid. Params: shipper_client_id, origin, destination, equipment_type, weight_lbs, freight_class, pallet_count, pieces, pickup_window, load_must_arrive_by.
10. `get_load` — Load + cover + quote + tail tracking events + open detention. Params: load_id.
11. `list_loads` — work queue by status/equipment/carrier/window. Params: status, equipment_type, carrier_id, created_after, created_before, limit.
12. `quote_load` — price Load to shipper, mint LoadQuote, set valid_until and covering_deadline, Load→QUOTED. Errors if not DRAFT/QUOTED. Params: load_id, rate_amount, valid_until.
13. `request_capacity` — post Load to carriers (from lanes/equipment/carrier vetting) to open solicitation; Load→COVERING. Params: load_id, carrier_ids, offer_deadline.
14. `list_capacity_quotes` — responses by load/status/window. Params: load_id, carrier_id, status, limit.
15. `cover_load` — select a COVER carrier + agreed rate + appointments, verify authority ACTIVE unless force_cover; Load→COVERED then BOOKED; binds settlements basis. Params: load_id, capacity_quote_id, agreed_carrier_rate, driver_name, driver_phone, tractor_plate, pickup_appointment, delivery_appointment, force_cover(bool).
16. `update_load` — amend window/destination/weight/accessorials of a not-yet-picked-up Load; invalidates open quote if price-relevant. Params: load_id, fields.
17. `cancel_load` — terminate a Load; PENDING_CANCEL→CANCELLED; TONU accessorial if carrier dispatched; settles what's owed. Params: load_id, reason.
18. `schedule_pickup` — confirm appointment against carrier cutoff; BOOKED. Errors outside fill window. Params: load_id, pickup_appointment_start, pickup_appointment_end.
19. `record_pickup_time` — actual pickup; Load→PICKED_UP; starts origin detention clock if later than window+free-time. Params: load_id, occurred_at, location.
20. `record_delivery_time` — actual delivery; Load→DELIVERED; closes destination detention accrual; triggers carrier pay + shipper invoice timing. Params: load_id, occurred_at, location, note.
21. `add_detention` — approve/enter detention hours for ORIGIN or DESTINATION, computes amount; gate for settlement. Params: load_id, location, free_time_hours, accrued_hours, rate_usd_per_hour, approved.
22. `record_tracking_event` — append event. Params: load_id, event_code, occurred_at, location, note.
23. `upload_load_document` — attach BOL/rate-conf/POD. Params: load_id, doc_type, file_ref.
24. `create_shipper_invoice` — roll DELIVERED/SETTLED loads into an INV for a CUS period net of accessorials. Errors if loads not invoicable. Params: shipper_client_id, load_ids, period_start, period_end.
25. `record_shipper_payment` — CUS pays INV; INV→PAID. Params: invoice_id, amount, paid_at, payment_reference.
26. `create_carrier_settlement` — group loads into a CarrierSettlement DRAFT; validates load is DELIVERED/SETTLED, carrier vetted. Params: carrier_id, load_ids.
27. `record_carrier_payment` — fund approved CarrierSettlement; SETTLEMENT→PAID; Load→SETTLED. Params: settlement_id, payment_reference, paid_at.
28. `list_deadlines` — derived inventory. Params: category, subject_id, horizon_hours, include_overdue.
29. `check_compliance` — audit gate: recompute all clocks, cross-check cover-before-cutoff, VM authority at pickup, bond current, settlement vs agreed+accessorials, invoice aging, document retention. Params: load_id, settlement_id, invoice_id, horizon_hours.

**Excluded as redundant/peripheral** (real broker-TMS but out of the selected coherent cases): EDI 204/990 tender original parse matrix, driver-qualification-file maintenance (the carrier's own desk), full GL posting, mini-bid auction internals, and public load-board UI — capacity solicitation is collapsed into `request_capacity`/`list_capacity_quotes`.

## 5. State & Rules

**Load lifecycle:** DRAFT → QUOTED → COVERING(s) → (COVERED → BOOKED) → PICKED_UP → IN_TRANSIT → DELIVERED → SETTLED. Recovery: PENDING_CANCEL → CANCELLED (needs TONU resolution if dispatched); REJECTED if covering_deadline passes with no accepted cover. `get_load` returns tail events; state advances are sequential.

**Cross-entity rules:**
- `cover_load` requires Carrier.authority.status ACTIVE **and** insurance effective at pickup unless `force_cover`; forced covers recorded for audit.
- Covering must complete before `covering_deadline` (= quote `valid_until`); REJECTED otherwise.
- `quote_load` may only operate on DRAFT/QUOTED; re-quoting invalidates the prior quote (status → EXPIRED).
- `update_load` blocked after PICKED_UP for price-relevant fields; changing lane/weight invalidates OPEN quote.
- **Detention:** accrues per location after `free_time_hours` (default 2h) measured from the later of appointment arrive or actual arrival, until actual tender/pick/delivered; `add_detention` approves it; only approved detention enters CarrierSettlement and ShipperInvoice. (Origins: 49 CFR 371 broker records + industry detention practice.)
- **Settlement discipline:** a load may be settled only after DELIVERED (or CANCELLED/TONU); CarrierSettlement.gross must equal the agreed cover rate; accessorials only if approved.
- **Cash-flow gap:** CarrierSettlement.due_at = delivery + quickpay term (QUICKPAY_3 discount captured); ShipperInvoice.due_at = issue + client net term (NET_30). Compliance flags gap exposure.
- **Binding quote:** shipper is billed the quoted rate; carrier paid the agreed cover rate; the spread is the broker margin.

**Records retention (49 CFR §371.3):** broker must retain load docs (BOL, rate confirmation, carrier contracts) for 3 years after the load; compliance flags expiring retention.

**Derived temporal obligations (against `today`):** quote_valid_until, covering_deadline, pickup appointment window/cutoff, delivery load_must_arrive_by, detention accrual (origin/destination), carrier_pay_due, shipper_invoice_issue_due (aging policy, e.g. issue within N days of delivery), shipper_payment_due, records retention, bond renewal.

## 6. Reference Data (shipped, 10+ entries each)

- **equipment_types:** VT53, VT48, FR53, RF53, ST53, RB, CN, TL, SP, DC, TK, FB.
- **freight_classes (NMFC sample):** 50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 125, 150, 250, 400, 500.
- **load_status:** DRAFT, QUOTED, COVERING, COVERED, BOOKED, PICKED_UP, IN_TRANSIT, DELIVERED, SETTLED, PENDING_CANCEL, CANCELLED, REJECTED.
- **capacity_quote_status:** PENDING, COUNTER, ACCEPTED, DECLINED, EXPIRED.
- **accessorial_codes:** APPT, DET, LIFG, LUM, TONU, INSIDE, HAZ, STOPOFF, RDM, SEAL.
- **carrier_authority_status:** ACTIVE, INACTIVE, REVOKED, EXPIRED, AUTHORITY_ON_FILE.
- **bipd_tiers (49 CFR 387.301):** MIN_750K, MIN_1M, MIN_5M, NONE_REQUIRED.
- **quickpay_terms:** STANDARD_30, QUICKPAY_7, QUICKPAY_3, QUICKPAY_1_DISCOUNT, FACTOR.
- **invoice_payment_terms:** NET_15, NET_30, NET_45, NET_60.
- **detention_rules:** FREE_2H_STD, FREE_1H, FREE_3H, RATE_40_PH, RATE_50_PH, RATE_75_PH.
- **regions:** MIDWEST, NORTHEAST, SOUTHEAST, SOUTHWEST, WEST, NORTHWEST.

## 7. Response Examples

**Quote — `quote_load` (Uber Freight Broker API `quote` conventions; amounts USD, 2dp):**
```json
{
  "quote_id": "Q-07c3d1f4-9b2e-4a6f-b1d0-3e2c5a9f7b21",
  "load_id": "SH-1002847361",
  "status": "QUOTED",
  "origin":   {"city": "Chicago", "state": "IL", "zip": "60607"},
  "destination": {"city": "Dallas", "state": "TX", "zip": "75201"},
  "equipment_type": "VT53",
  "pickup_window_start": "2026-03-02T08:00:00-06:00",
  "pickup_window_end":   "2026-03-02T16:00:00-06:00",
  "load_must_arrive_by": "2026-03-05T12:00:00-06:00",
  "rate": {"amount": 1845.00, "currency": "USD"},
  "valid_until": "2026-02-27T00:00:00-06:00"
}
```

**Load detail — `get_load` (Uber Freight `shipment` conventions + broker settlement fields):**
```json
{
  "id": "SH-1002847361",
  "status": "BOOKED",
  "origin": {"city": "Chicago", "state": "IL", "zip": "60607"},
  "destination": {"city": "Dallas", "state": "TX", "zip": "75201"},
  "equipment_type": "VT53",
  "weight": {"pounds": 42500},
  "freight_class": "85",
  "pickup_window": {"start": "2026-03-02T08:00:00-06:00", "end": "2026-03-02T16:00:00-06:00"},
  "load_must_arrive_by": "2026-03-05T12:00:00-06:00",
  "rate": {"broker_to_shipper": 1845.00, "carrier_agreed": 1420.00, "currency": "USD"},
  "carrier": {"id": "CA-88213", "legal_name": "Starfleet Carrier LLC", "mc_number": "MC-123456", "authority_status": "ACTIVE"},
  "driver": {"name": "J. Rivera", "phone": "+1 555 0142", "tractor_plate": "IL-7X42"},
  "appt_pickup": {"start": "2026-03-02T08:00:00-06:00", "end": "2026-03-02T16:00:00-06:00"},
  "appt_delivery": {"start": "2026-03-05T08:00:00-06:00", "end": "2026-03-05T16:00:00-06:00"},
  "tracking_events": [
    {"event_code": "PICKED_UP", "occurred_at": "2026-03-02T09:14:00-06:00", "location": {"city": "Chicago", "state": "IL"}},
    {"event_code": "DEPARTED",  "occurred_at": "2026-03-02T10:02:00-06:00"}
  ],
  "detention": {"accrual_start": null, "free_time_hours": 2, "approved_hours": 0, "amount_usd": 0.00}
}
```

**Cover — `cover_load` result:**
```json
{
  "load_id": "SH-1002847361",
  "status": "BOOKED",
  "carrier_id": "CA-88213",
  "agreed_carrier_rate": 1420.00,
  "authority_verified_at": "2026-02-25T10:00:00-06:00",
  "covering_deadline_met": true
}
```

**Error envelope (shared):**
```json
{
  "errors": [
    {"code": "load_not_in_expected_state", "message": "Load SH-1002847361 is not in a coverable state (current: PICKED_UP).", "param": "load_id"},
    {"code": "carrier_authority_not_active", "message": "Carrier CA-88213 authority not ACTIVE and force_cover not set.", "param": "carrier_id"}
  ],
  "reference": "8f4c2a6b"
}
```

**Carrier settlement — `record_carrier_payment` (broker-TMS class object):**
```json
{
  "settlement_id": "SET-204812",
  "carrier_id": "CA-88213",
  "load_ids": ["SH-1002847361", "SH-1002847120"],
  "gross": 2795.00,
  "accessorials": 40.00,
  "quickpay_discount": -56.70,
  "net": 2778.30,
  "status": "PAID",
  "due_at": "2026-03-08T00:00:00-06:00",
  "paid_at": "2026-03-08T09:30:00-06:00",
  "payment_reference": "ACH-993117"
}
```

**Shipper invoice — `create_shipper_invoice` (broker-TMS class object):**
```json
{
  "invoice_id": "INV-77140",
  "shipper_client_id": "CUS-1102",
  "load_ids": ["SH-1002847361"],
  "period_start": "2026-03-01", "period_end": "2026-03-31",
  "freight": 1845.00,
  "accessorials": 50.00,
  "total": 1895.00,
  "status": "OPEN",
  "issued_at": "2026-03-06T12:00:00-06:00",
  "due_at": "2026-04-05T23:59:59-06:00"
}
```

**Deadline inventory — `list_deadlines`:**
```json
{
  "today": "2026-02-26T12:00:00-06:00",
  "deadlines": [
    {"deadline_id": "DL-4011", "category": "covering", "subject_type": "load", "subject_id": "SH-1002847361",
     "obligation": "Cover load before quote expiry", "basis_at": "2026-02-26T12:00:00-06:00",
     "due_at": "2026-02-27T00:00:00-06:00", "hours_remaining": 12.0, "status": "OPEN",
     "consequence": "Load rejected if not covered", "regulation": "Contract/quote window"}
  ]
}
```

Sources: Uber Freight Broker API reference (developer.uberfreight.com — quote/book/shipment/status), 49 CFR Part 371 (broker records, §371.3), 49 CFR Part 387 (broker bond §387.307, BIPD §387.301), FMCSA MC-authority vetting practice, and broker-TMS object conventions (McLeod PowerBroker / TMW / C.H. Robinson Navisphere class) for the carrier-vetting, detention, settlement, and shipper-invoice surfaces the public Uber Freight API does not expose.