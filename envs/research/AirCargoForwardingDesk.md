# 1. Direction

The **AirCargoForwardingDesk** is a single IATA air-cargo forwarder's export operations, air-waybill, flight-booking, dangerous-goods, ULD, tracking, and Montreal Convention cargo-claim desk. It fills the air-freight-forwarding gap in the freight environment set — the air-mode sibling of OceanCargoFreightForwardingDesk, complementing the parcel/brokerage/audit desks already present. It owns the full Shipment → House/Master Air Waybill → flight Booking and airline-warehouse cut-off → IATA DGR dangerous-goods offer and carrier acceptance → ULD build-up → Cargo-IMP FSU tracking milestones → proof-of-delivery → Montreal Convention 1999 claim lifecycle, plus a derived dated-obligation inventory. Counterparties (shippers, consignees, issuing carriers, ground handlers), carrier flights, reference data, and the clock (DeskProfile.today + the IATA/cargo holiday calendar) all ship with the desk, so every workflow completes end to end.

# 2. Overview

The operator is the House-Air-Waybill (HAWB) issuer and, for consolidations, the Master-Air-Waybill (MAWB) consolidator. Each export job is a **CargoShipment** folder (parties, commodity, pieces, gross/chargeable weight, volume, Incoterm, freight terms) holding one or more **CargoLine** rows. The desk issues an **AirWaybill** — a House AWB under a carrier-signed **Master Air Waybill** when consolidating — which is the contract of carriage and the desk's central state machine. Space is secured by a **Booking** on a **Flight** (the airline projection carrying flight number, airline, origin/destination airports, STD/STA, capacity, and the booking and cargo-receipt cut-off). Dangerous goods are declared in a **DangerousGoods** record prepared against the IATA DGR and accepted by the carrier before tender. ULD build-up is recorded in **Uld** records. Movement is proven by an append-only **CargoMilestone** ledger using Cargo-IMP FSU status codes (RCS/DEP/ARR/RCF/DLV) that the desk emits as FSU messages. Delivery records proof of delivery. A **Claim** captures the consignee's Montreal Convention notice of complaint and the desk's adjudication against the SDR/kg limit. The **Deadline** inventory and **check_compliance** gate tie every entity to DeskProfile.today and the IATA calendar. Money is USD; the claim limit is expressed in SDRs and converted at the desk's daily SDR rate.

# 3. Entities

## DeskProfile
Forwarder identity and the single clock; every derived date reads `today` and the policy windows.
| field | type | constraints | default | description |
|---|---|---|---|---|
| desk_id | string | pk | | desk identifier |
| forwarder_name | string | | | legal name |
| iata_cargo_agent_code | string | 7–8 digit IATA CASS code | | CASS/Cargo-IMP agent code |
| cass_house_prefix | string | 3-digit numeric | 981 | HAWB numeric prefix |
| base_currency | string | ISO 4217 | USD | settlement currency |
| daily_sdr_rate_usd | number | >0 | 1.34 | SDR→USD rate for claim limits |
| policy_windows | object | | | notice_damage_days=14, notice_delay_days=21, action_time_limit_years=2, booking_cutoff_hours=6, cargo_receipt_cutoff_hours=24, visa/cutoff wording, claim_response_days=10 |
| today | date | simulated | | current date for all derivations |
| holiday_calendar | string[] | | | cargo/IATA country holidays |

## ReferenceTable
Shipped controlled vocabularies: airlines (IATA codes + AWB prefixes), airports (IATA codes), aircraft types, ULD codes with tare, DG classes 1–9, UN numbers/proper shipping names, packing groups, FSU status codes, charge codes, rate classes, Incoterms, currencies, roles.

## Counterparty
Shipper, consignee, notify party, issuing carrier (airline), or ground-handling agent.
| field | type | description |
|---|---|---|
| counterparty_id | string | pk |
| name | string | legal name |
| role | enum | shipper / consignee / notify / airline / ground_handler |
| iata_code | string | two-letter code when role=airline |
| awb_prefix | string(3) | airline numeric AWB prefix when role=airline |
| city_airport | string | principal office airport (IATA) |
| address / contact | string | |
| carrier_liability_opted_out | bool | SDR-limit disclaimer on file |
| status | enum | active / suspended |
| created_at | datetime | |

## Flight
Read-only carrier projection the forwarder books against.
| field | type | description |
|---|---|---|
| flight_id | string | pk |
| airline_id | counterparty | issuing carrier |
| flight_number | string | e.g. "LX 0017" |
| origin_airport / destination_airport | string (IATA) | |
| std / sta | datetime | scheduled departure/arrival |
| aircraft_type | string | e.g. "B747-8F" |
| capacity_kg | number | allocatable chargeable kg |
| booking_deadline | datetime | derived = STD − booking_cutoff_hours |
| cargo_receipt_cutoff | datetime | derived = STD − cargo_receipt_cutoff_hours |
| status | enum | scheduled / departed / arrived / cancelled |

## Booking
Allocation of space for one AWB on one flight.
| field | type | description |
|---|---|---|
| booking_id | string | pk |
| awb_id | awb | the AWB being booked |
| flight_id | flight | |
| chargeable_weight_kg | number | |
| booking_status | enum | requested / confirmed / standby / rejected |
| cutoff_met | bool | derived: tendered before cargo_receipt_cutoff |
| confirmed_at | datetime | |

## CargoShipment
The job folder; unit of work for a consignment.
| field | type | description |
|---|---|---|
| shipment_id | string | pk |
| shipper_id / consignee_id / notify_id | counterparty | |
| commodity | string | generic description |
| total_pieces | int | |
| gross_weight_kg / volume_cbm | number | |
| chargeable_weight_kg | number | derived = max(gross, volume×167) |
| incoterm | enum | EXW/FCA/FOB/CIF/CIP/DPU/DAP/DDP |
| freight_terms | enum | prepaid / collect |
| declared_value_carriage | enum | NVD / SVD(+amount) |
| declared_value_customs_usd | number | |
| dg_flag | bool | true when a DangerousGoods record attaches |
| status | enum | draft / awb_issued / booked / tendered / in_transit / delivered / closed / cancelled |

## CargoLine
One commodity line within the shipment: description, hs_code, units, gross_weight_kg, volume_cbm, value_usd.

## AirWaybill
The transport document; the central state machine (HAWB or MAWB).
| field | type | description |
|---|---|---|
| awb_id | string | pk |
| awb_number | string | HAWB `{house_prefix}-{serial}`; MAWB `{airline_prefix}-{serial}` |
| awb_type | enum | house / master |
| master_awb_id | awb | house → its holding master |
| shipment_id | shipment | |
| issuing_carrier_id | counterparty | airline that signed the AWB |
| origin/destination_airport | string | |
| routing | array | {carrier_code, first, second, third airports} |
| pieces / gross_weight_kg / chargeable_weight_kg | | |
| rate_class | enum | M / R / Q / C / S |
| rate_charge | number | per-kg |
| weight_charge_usd / valuation_charge_usd / other_charges_usd / total_charge_usd | number | total = weight + valuation + tax + other |
| freight_terms | enum | prepaid / collect |
| handling_information | string | |
| dg_flag | bool | |
| status | enum | draft / issued / accepted_by_carrier / in_transit / delivered / closed / cancelled |
| messages_sent | string[] | FWB / FHL / FSU emitted |
| issued_at | datetime | |

## DangerousGoods
IATA DGR shipper's declaration + carrier acceptance.
| field | type | description |
|---|---|---|
| dg_id | string | pk |
| awb_id | awb | |
| un_number | string | e.g. "UN 3481" |
| proper_shipping_name | string | |
| dg_class | enum | 1..9 |
| subsidiary_risk / packing_group | string / enum(I/II/III) | |
| net_qty_kg / packaging_type | | |
| declared | bool | declaration complete |
| carrier_acceptance | enum | pending / accepted / rejected |
| limited_quantity_flag | bool | |
| checked_rules | bool | DGR packing/labelling/quantity pass |

## Uld
`uld_id`, `uld_code` (e.g. PMC), `uld_serial`, `awb_id`, `pieces`, `gross_weight_kg`, `tare_kg`, `built_at`.

## CargoMilestone
`milestone_id`, `awb_id`, `airport`, `event_code` (RCS/DEP/ARR/RCF/DLV/TGC), `event_datetime`, `recorded_at`.

## Claim
Montreal Convention cargo claim.
| field | type | description |
|---|---|---|
| claim_id | string | pk |
| awb_id | awb | |
| consignee_id | counterparty | claimant |
| claim_type | enum | damage / loss / delay |
| notice_due_at | datetime | derived = DLV+14d damage, DLV+21d delay |
| noticed_at / notice_timely | datetime / bool | |
| weight_kg | number | claim basis weight |
| claimed_usd | number | |
| liability_limit_sdr_usd | number | derived = kg × 17 SDR × daily rate |
| outcome | enum | pending / acknowledged / paid / rejected / closed |
| paid_usd | number | capped at liability_limit_sdr_usd |
| action_deadline | date | derived = arrival + 2 years |
| resolved_at | datetime | |

## Deadline
Derived dated-obligation inventory row (never stored): deadline_id, kind, subject_type, subject_id, basis_at, due_at, hours_remaining, status, consequence.

## DeskEvent
Append-only audit ledger mirroring every mutation.

# 4. Tools

**get_desk_profile()** → desk identity, CASS code, house prefix, daily SDR rate, policy windows, holiday calendar, today. Seed for all windows.

**get_reference_data(table, query, limit)** → shipped code table (airlines, airports, aircraft, ULD, DG classes, UN numbers, FSU codes, charge codes, rate classes, incoterms, roles, currencies).

**list_counterparties / get_counterparty / create_counterparty** → discover / read / onboard shippers, consignees, notify parties, airlines (with IATA code + AWB prefix), ground handlers.

**list_carrier_flights / get_carrier_flight** → discover the airline schedule with STD/STA, capacity and cut-off deadlines; read one flight.

**create_shipment / get_shipment / list_shipments** → open the cargo folder; read; work queue.

**add_cargo_line** → append a commodity line to a draft shipment.

**issue_air_waybill** → issue an HAWB (or open a MAWB for a consolidation) once the folder is complete; mints the AWB number (`981-{serial}`), computes chargeable weight and charges, emits the FWB message, sets status issued.

**get_air_waybill / list_air_waybills** → read one AWB (routing, charges, status); discovery by type/status/airport.

**create_booking** → request space for an AWB on a flight; errors if cut-off passed or capacity full; returns booking_id and cutoff_met.

**confirm_booking** → record the airline's confirmation (confirmed) or standby.

**add_dangerous_goods** → attach an IATA DGR DG declaration; runs the DGR packing/labelling/quantity/class rules; sets carrier_acceptance (accepted / rejected).

**create_uld** → record a ULD build-up for an AWB (code, serial, pieces, gross, tare).

**record_cargo_milestone** → append an FSU milestone (RCS/DEP/ARR/RCF/DLV) and emit the FSU message; enforces ordering.

**list_cargo_milestones** → audit the tracking ledger for an AWB.

**record_delivery** → record DLV with proof-of-delivery signer/time and consignee; closes transit, opens notice-of-complaint and 2-year action clocks.

**create_claim** → register the consignee's notice of complaint (damage ≤14d, delay ≤21d); computes liability_limit_sdr_usd and action_deadline.

**get_claim / list_claims** → read one claim; work queue by type/outcome/window.

**respond_to_claim** → record the carrier/desk outcome (paid to the SDR limit, rejected, or closed) and record settlement.

**list_deadlines(kind, subject_id, horizon_hours, include_overdue)** → derive the whole dated inventory (cut-off, notice, 2-year action, claim response) with citations.

**check_compliance(as_of_date, awb_id)** → desk sweep recomputing every clock and cross-checking DG acceptance before tender, cut-off met, DLV before notice due, claim notice within window, action within 2 years; returns violations with consequence and citation.

Excluded as redundant/peripheral: the full Cargo-XML FWB edit matrix (amend/alias operations), Cargo-IMP SRV special-service requests, the e-AWB/e-Freight opt-in registry and its digital-message service, aircraft weight-and-balance/load-planning, ULD reassignment aliases, and break-bulk/warehouse bin-status management.

# 5. State & Rules

Lifecycles:
- **AirWaybill:** draft → issued → accepted_by_carrier → in_transit → delivered → closed; branch issued → cancelled (no departure / returned cargo).
- **CargoShipment:** draft → awb_issued → booked → tendered → in_transit → delivered → closed.
- **Booking:** requested → confirmed / standby / rejected; only a confirmed booking may be tendered.
- **DangerousGoods:** declared → accepted / rejected; a rejected DG blocks tender.
- An AWB is tendered only when: booking confirmed, DG accepted (if flagged), cargo_receipt_cutoff met, and (for consolidation) a MAWB exists.
- Milestone ordering enforced: RCS → DEP → ARR → RCF → DLV.
- DLV (proof of delivery) closes transit and starts the claim clocks.

Temporal rules (derived against DeskProfile.today + holiday calendar):
- Cargo receipt cut-off: tender ≤ cargo_receipt_cutoff = STD − cargo_receipt_cutoff_hours; later tender blocks the flight.
- **Montreal Convention 1999 Art. 31:** damage notice in writing within 14 days of receipt; delay notice within 21 days of cargo placed at the consignee's disposal (derived notice_due_at).
- **Montreal Convention 1999 Art. 35:** no action unless commenced within 2 years from arrival, or from when the aircraft ought to have arrived (derived action_deadline).
- **Montreal Convention 1999 Art. 22(3):** carrier liability limited to 17 SDR/kg; paid_usd capped at liability_limit_sdr_usd = weight_kg × 17 × daily_sdr_rate_usd.
- Claim response expected within claim_response_days; overdue surfaced.

Cross-entity rules:
- Direct shipment: one HAWB rides the airline MAWB line. Consolidation: exactly one MAWB holding one or more HAWBs.
- Chargeable weight = max(gross_weight_kg, volume_cbm × 167); rate class M applies at/below the minimum.
- total_charge_usd = weight + valuation + tax + other.
- DG shipments require declared AND carrier_acceptance=accepted before tender.

# 6. Reference Data
Airlines (Lufthansa/LH, Swiss/LX, Air France/AF, KLM/KL, British Airways/BA, Emirates/EK, Qatar/QR, Singapore/SQ, Cathay/CX, United/UA, Delta/DL, American/AA, AeroLogic/3S, Nippon Cargo/KZ) with AWB prefixes, marked illustrative of the IATA AWB-prefix registry. Airports: JFK, LHR, FRA, CDG, AMS, SIN, HKG, DXB, LAX, ORD, MIA, PVG, NRT, ICN. Aircraft: B747-8F, B777-200F, MD-11F, A330-200F, B767-300F, A350-900F, B757-200F. ULD codes: PMC, PAG, AKE, AAY, AMA, AQ6, DQF, RKN, AAP with tare weights. DG classes 1–9 with representative UN numbers (UN 1203 petrol PG II, UN 1263 paint, UN 1993 flammable liquid n.o.s. PG II, UN 1950 aerosols, UN 3082 environmentally hazardous substance PG III, UN 3481 lithium-ion batteries in equipment, UN 1006 argon, UN 1230 methanol). FSU status codes: RCS, DEP, ARR, RCF, DLV, TGC. Charge codes: AWT (weight), AWC (additional/valuation), XPS (express). Rate classes: M, R, Q, C, S. Incoterms 2020: EXW, FCA, FOB, CIF, CIP, DPU, DAP, DDP. Roles: shipper, consignee, notify, airline, ground_handler. House prefix 981 (the universal house air waybill prefix).

# 7. Response Examples

Success — get_air_waybill:
```json
{
  "data": {
    "awb_id": "awb_9f3a2",
    "awb_number": "981-84219365",
    "awb_type": "house",
    "master_awb_id": "awb_m_7d1c",
    "shipment_id": "shp_1a2b3c",
    "issuing_carrier": {"counterparty_id": "cp_lh", "iata_code": "LH", "awb_prefix": "020"},
    "origin_airport": "JFK",
    "destination_airport": "FRA",
    "routing": [{"carrier_code": "020", "first": "JFK", "second": "CDG", "third": "FRA"}],
    "pieces": 12,
    "gross_weight_kg": 1520.0,
    "chargeable_weight_kg": 1760.0,
    "rate_class": "Q",
    "rate_charge": 3.85,
    "weight_charge_usd": 6776.00,
    "valuation_charge_usd": 0.00,
    "other_charges_usd": 214.50,
    "total_charge_usd": 6990.50,
    "freight_terms": "prepaid",
    "handling_information": "KEEP DRY / NOTIFY CONSIGNEE BLDG 402",
    "dg_flag": false,
    "status": "issued",
    "messages_sent": ["FWB", "FSU"],
    "issued_at": "2026-05-14T09:30:00Z"
  }
}
```

List — list_air_waybills:
```json
{
  "data": [
    {
      "awb_id": "awb_9f3a2",
      "awb_number": "981-84219365",
      "awb_type": "house",
      "status": "issued",
      "origin_airport": "JFK",
      "destination_airport": "FRA",
      "pieces": 12,
      "total_charge_usd": 6990.50,
      "next_deadline": {
        "kind": "cargo_receipt_cutoff",
        "due_at": "2026-05-15T18:00:00Z",
        "hours_remaining": 31.5
      }
    }
  ],
  "total": 1,
  "limit": 25
}
```

Error — create_booking after cut-off:
```json
{
  "error": {
    "code": "CUTOFF_PASSED",
    "message": "Cargo acceptance for flight LX0017 has closed.",
    "detail": {
      "flight_id": "flt_77",
      "std": "2026-05-16T08:00:00Z",
      "cargo_receipt_cutoff": "2026-05-15T18:00:00Z",
      "today": "2026-05-16T06:00:00Z"
    },
    "suggestion": "Book on a later flight or request a carrier acceptance waiver."
  }
}
```