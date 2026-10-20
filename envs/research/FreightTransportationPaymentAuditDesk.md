# 1. Direction
A **FreightTransportationPaymentAuditDesk** — a transportation payment bureau's freight-bill audit & pay (A/P) desk. It fills the one obvious gap in the shipping cluster (FreightShipOperationsDesk, ParcelCarrierOperationsDesk, OceanCargoFreightForwardingDesk, CustomsEntryFilingDesk): they are all **outbound, shipper/forwarder/carrier-side** systems that *originate* shipments. None covers the **inbound settlement counterparty** — receiving carrier freight bills, auditing them against negotiated rate contracts, disputing overcharges, batching and paying the carrier, and re-billing the shipper client.

# 2. Overview
The desk is the accountant/handler between shipper clients and motor carriers. Carriers **submit electronic freight bills** (modeled on EDI X12 210, Motor Carrier Freight Details and Invoice), the desk **receives and audits** each bill against the shipper's **rate contract** (lane/weight-break/freight-class rate engine with fuel surcharge and accessorial rules), matching for rate differences, weight/class discrepancies, duplicate PRO numbers, and unrecognized accessorials. Clean bills are **approved and settled in batches** paid to the carrier; overcharges are routed into **overcharge claims** submitted back to the carrier for adjustment/credit; every approved-and-paid shipment is **re-billed to the shipper client** on a periodic statement. The **FreightBill** (status: received → audited → approved → paid, or rejected/in_dispute) is the central state machine; **Shipment**, **RateContract/RateEntry**, **OverchargeClaim**, **CarrierSettlement**, and **ShipperStatement** are its satellites. All dated obligations are derived on demand against `DeskProfile.today`.

# 3. Entities

### DeskProfile
Desk identity and the simulated clock every temporal rule reads.
- `bureau_id` (string, PK) — e.g. `BUR-88210`.
- `bureau_name` (string) — e.g. `"Meridian Freight Payment Bureau"`.
- `base_currency` (string, default `"USD"`).
- `policy_windows` (object) — payment terms (`net_days`, default 30), processing lead (`days_before_due`), overcharge-claim response window (`claim_response_days`, 45), settlement batch cadence (`batch_day_of_week`), statement cycle (`statement_day_of_month`), duplicate-lookback (`duplicate_lookback_days`, 180), late interest rate.
- `today` (date) — simulated current date.

### ClientShipper
The billed party whose negotiated contracts are audited.
- `client_id` (string, PK, `cli_`), `name`, `address`, `contact`, `liability_limit_usd` (freight-liability filter, default 100,000), `status` (active|inactive), `created_at`.

### Carrier
A motor carrier whose freight bills the desk audits and pays.
- `carrier_id` (string, PK, `car_`), `name`, `mc_number` (USDOT MC docket), `scac_code`, `edi_partner_id`, `payment_method` (EFT|check), `remit_to` (bank account ref), `status`, `created_at`.

### RateContract
A negotiated pricing agreement between one client and one carrier, in effect over a date range.
- `contract_id` (string, PK, `rc_`), `client_id`, `carrier_id`, `name`, `mode` (LTL|TL|both), `effective_date` (date), `expires_date` (date), `fsc_method` (indexed|flat_percent|contract_table), `fsc_base_rate` (number, e.g. fuel price index base per gallon, default 4.00), `fsc_percent` (number, e.g. percent of linehaul applied above base), `bill_types_allowed` (array: prepaid|collect|third_party), `status`.

### RateEntry
One pricing row of a contract: a lane×weight-break×class key producing a rate.
- `rate_entry_id` (string, PK, `re_`), `contract_id`, `origin_zone` (string, e.g. `"410"` 3-digit origin zip prefix or zone group), `dest_zone` (string), `freight_class` (NMFC class number), `min_weight_lbs` (number, weight break lower bound), `max_weight_lbs` (number, weight break upper bound), `rate` (number, USD, in `rate_unit`), `rate_unit` (cwt|per_mile|flat), `min_charge` (number, optional LTL minimum), `accessorials_included` (array).

### Shipment
The audited shipment projection reconstructed from the freight bill / EDI 210 header; the thing being priced.
- `shipment_id` (string, PK, `shp_`), `freight_bill_id` (FK), `client_id`, `carrier_id`, `pro_number` (carrier PRO/booking no.), `bill_type` (prepaid|collect|third_party), `bill_date` (date), `ship_datetime` (datetime), `origin_zip`, `destination_zip`, `stops` (int, default 1), `pieces` (int), `handling_unit` (string), `gross_weight_lbs` (int), `freight_class` (NMFC class), `declared_value` (number), `created_at`.

### FreightBill
The central state machine — the carrier's invoice under audit.
- `freight_bill_id` (string, PK, `fb_`), `carrier_id`, `client_id`, `shipment_id` (FK), `pro_number`, `invoice_number`, `edi_210_control` (string, EDI interchange control number), `bill_date` (date), `due_date` (date, derived = bill_date + net_days), `freight_charges` (number, billed linehaul), `fuel_surcharge` (number, billed FSC), `accessorial_charges` (number, billed accessorials), `total_billed` (number), `total_audited` (number, recomputed vs contract), `variance` (number), `status` (received|audited|in_dispute|approved|paid|rejected), `decision` (string|none: approved|rejected|rate_difference|duplicate|unrecognized_accessorial|no_contract|weight_difference|class_difference), `audit_result_id` (FK), `approved_at`, `settlement_id` (FK, nullable), `created_at`, `updated_at`.

### AuditResult
Per-line audit findings produced by `audit_freight_bill`.
- `audit_result_id` (string, PK, `ar_`), `freight_bill_id`, `overall` (pass|hold|reject), `findings` (array of {code, severity, line_ref, billed, audited, difference}), `rate_matched` (boolean), `duplicate_of` (FB id or null), `rated_linehaul`, `rated_fsc`, `rated_accessorials`, `audited_total`, `processed_at`.

### OverchargeClaim
A dispute submitted back to a carrier for a rate/weight/class overcharge found in audit.
- `claim_id` (string, PK, `ocl_`), `freight_bill_id`, `carrier_id`, `client_id`, `amount` (recovery sought), `reason` (rate_difference|weight_difference|class_difference|duplicate_charge|unrecognized_accessorial), `basis` (ref to AuditResult finding), `status` (draft|opened|submitted|adjustment_pending|credited|rejected|closed), `submitted_at`, `acknowledged_at`, `carrier_respond_due_at` (derived = submitted_at + claim_response_days), `adjusted_amount`, `credit_reference`, `resolved_at`, `created_at`.

### CarrierSettlement + SettlementLine
A payment batch of approved freight bills paid to one carrier.
- `settlement_id` (string, PK, `stl_`), `carrier_id`, `batch_number` (e.g. `STL-2026-147`), `status` (drafting|approved|funded|paid), `bill_count`, `total_amount`, `submitted_at`, `paid_at`, `payment_reference` (EFT trace no.), `created_at`.
- `SettlementLine`: `settlement_line_id`, `settlement_id`, `freight_bill_id`, `amount`, `status`.

### ShipperStatement
The periodic (e.g. monthly) invoice/cost-accrual re-billed to the shipper client for approved-and-paid freight.
- `statement_id` (string, PK, `stm_`), `client_id`, `period_start`, `period_end`, `total_freight`, `total_fsc`, `total_accessorials`, `total_overcharge_recovery` (credit), `net_due`, `status` (draft|issued|paid), `issued_at`, `paid_at`, `created_at`.

### Deadline
Derived dated-obligation inventory (never stored).
- `deadline_id`, `category` (payment|audit|dispute|settlement|statement), `subject_type`, `subject_id`, `obligation`, `basis_at`, `due_at`, `hours_remaining`, `status`, `consequence`.

### DeskEvent
Append-only audit ledger mirroring every mutation.
- `event_id`, `entity_ref`, `type`, `source`, `created_at`, `payload_ref`.

# 4. Tools (29)
Core use cases map to the audit→dispute→settle→rebill lifecycle.

**Desk & discovery**
1. `get_desk_profile` — identity, policy windows, `today`.
2. `get_reference_data(table, query, limit)` — NMFC classes, accessorial codes, FSC methods, statuses, result codes.
3. `list_clients` / `get_client(client_id, limit)` — shipper discovery.
4. `create_client(name, address, contact, liability_limit_usd)` — onboard a shipper.
5. `list_carriers(mode, status, limit)` / `get_carrier(carrier_id)` — carrier discovery + payment method.

**Rate-contract maintenance**
6. `list_rate_contracts(client_id, carrier_id, status, limit)` — find contracts.
7. `get_rate_contract(contract_id)` — contract + entries.
8. `create_rate_contract(client_id, carrier_id, name, mode, effective_date, expires_date, fsc_method, fsc_base_rate, fsc_percent)` — onboard a negotiated rate sheet.
9. `add_rate_entry(contract_id, origin_zone, dest_zone, freight_class, min_weight_lbs, max_weight_lbs, rate, rate_unit, min_charge)` — add a pricing rule.
10. `search_rates(client_id, carrier_id, origin_zip, dest_zip, freight_class, weight_lbs, ship_datetime)` — rate lookup by lane/weight/class; returns the applicable RateEntry + quoted linehaul, FSC, min charge. Powers both audit and pre-shipment quote.

**Freight-bill intake & audit**
11. `receive_freight_bill(carrier_id, pro_number, invoice_number, edi_210_control, client_id, bill_type, bill_date, origin_zip, dest_zip, pieces, gross_weight_lbs, freight_class, freight_charges, fuel_surcharge, accessorial_charges, shipment_reference)` — intake an EDI-210 freight bill. Duplicate check on (carrier, pro_number).
12. `get_freight_bill(freight_bill_id)` — read bill + audit result + decision.
13. `list_freight_bills(carrier_id, status, client_id, bill_date_after, bill_date_before, limit)` — the work queue.
14. `audit_freight_bill(freight_bill_id)` — core advance: match contract rate, recompute linehaul/FSC/accessorials, detect duplicate PRO, weight/class discrepancies and unrecognized accessorials. Produces AuditResult, sets decision, auto-routes to `in_dispute`/overcharge or `audited`.
15. `approve_freight_bill(freight_bill_id)` — confirm an audited clean bill for settlement; sets `approved`.

**Overcharge & recovery**
16. `create_overcharge_claim(freight_bill_id, reason, amount)` — open a draft dispute.
17. `submit_overcharge_claim(claim_id)` — send to carrier; starts response window. Requires the bill be `in_dispute`.
18. `record_carrier_adjustment(claim_id, adjusted_amount, credit_reference)` — carrier accepts; posts credit to the bill and shipper.
19. `get_overcharge_claim(claim_id)` / `list_overcharge_claims(status, carrier_id, window, limit)` — dispute queue + response clocks.

**Carrier settlement & payment**
20. `create_settlement_batch(carrier_id, freight_bill_ids)` — group approved bills into a draft batch.
21. `add_freight_bill_to_settlement(settlement_id, freight_bill_id)` — attach an approved bill.
22. `approve_settlement_batch(settlement_id)` — lock the batch; errors if any bill not approved or in dispute.
23. `record_carrier_payment(settlement_id, payment_reference)` — pay the batch; sets each bill `paid`.

**Shipper re-billing**
24. `generate_shipper_statement(client_id, period)` — roll up paid bills + overcharge credits into a statement.

**Clock & compliance**
25. `list_deadlines(category, subject_id, horizon_hours, include_overdue)` — the derived obligation inventory.
26. `check_compliance(freight_bill_id OR settlement_id, horizon_hours)` — audit gate recomputing every clock and cross-checking bill→contract, duplicate status, approval-before-cutoff, claim-response window, settlement funding.

**Excluded as redundant/peripheral**: thin field-level getters, an EDI file-format emulator (intake accepts structured payloads, not raw X12), archive/export endpoints, carrier-payment reconciliation detail, and report-generation breadth beyond the statement.

# 5. State & Rules

**FreightBill lifecycle**: `received → audited → approved → paid`, with branches `in_dispute` (overcharge) and `rejected` (duplicate / no contract / invalid). Only `approved` bills may enter a settlement; only `settled` bills become `paid`. A bill in `in_dispute` is held from settlement until its OverchargeClaim is `credited`/`closed` and the desk approves.

**Audit rules** (the business core):
- **Duplicate detection**: any bill whose (carrier_id, pro_number) exists within `duplicate_lookback_days` is `rejected`/`duplicate_charge`.
- **Rate match**: recompute rated linehaul by `search_rates`; compare to `freight_charges`. If billed > rated for linehaul, accessorials, or FSC, the variance routes to `in_dispute` as an overcharge.
- **No contract**: no effective RateContract for (client, carrier, ship_datetime) → decision `no_contract`, held.
- **Weight/class discrepancy**: if billed weight/class misses the contract weight-break/class, re-rate on audited weight and flag `weight_difference`/`class_difference`.
- **Accessorial validation**: only recognized accessorial codes (ReferenceData table) allowed on the account; unrecognized ones flag `unrecognized_accessorial` and are excluded from payable.
- **Liability cap**: per-shipment declared value above the client's `liability_limit_usd` flags a warning, not a fee.

**Temporal rules** (all vs `DeskProfile.today`):
- **Payment terms**: `due_date = bill_date + net_days`; bills not settled before `due_date - processing_days` emit a `payment` deadline whose consequence is late fee/interest.
- **Claim response**: OverchargeClaim must be acknowledged/adjusted within `claim_response_days` of submission, else flagged overdue.
- **Settlement cadence**: batches are cut on `batch_day_of_week`; bills approved after cutoff roll to the next batch.
- **Statement cycle**: shipper statements generate on `statement_day_of_month`.

**Cross-entity**: a FreightBill links to exactly one Shipment (reconstructed from the 210 header); approved-and-paid bills roll into ShipperStatement totals; overcharge credits subtract from statement net due.

# 6. Reference Data (seeded)
- **NMFC freight classes**: 50, 55, 60, 65, 70, 77.5, 85, 92.5, 100, 110, 125, 150, 175, 200, 250, 300, 400, 500.
- **Accessorial codes**: `LFT` liftgate, `RES` residential, `INSD` inside delivery, `APPT` appointment, `DET` detention (per 15-min), `REDEL` re-delivery, `COD` collect-on-delivery, `LI` limited access, `TARP` tarp, `HAZ` hazardous, `OVSZ` oversized, `STOP` per-stop charge.
- **Fuel surcharge methods**: `indexed` (cents/gallon index vs `fsc_base_rate`), `flat_percent`, `contract_table`.
- **Freight bill statuses**: received, audited, in_dispute, approved, paid, rejected.
- **Audit result codes**: `OK`, `RATE_DIFF`, `DUPLICATE`, `NO_CONTRACT`, `WEIGHT_DIFF`, `CLASS_DIFF`, `UNRECOGNIZED_ACCESSORIAL`, `LIABILITY_WARN`.
- **Overcharge claim statuses**: draft, opened, submitted, adjustment_pending, credited, rejected, closed.
- **Settlement statuses**: drafting, approved, funded, paid.
- **Bill types**: prepaid, collect, third_party.
- **Rate modes / units**: LTL, TL; cwt, per_mile, flat.
- **Terms**: net_days 30, duplicate_lookback 180 days, claim_response 45 days.

# 7. Response Examples
Conventions: JSON, `snake_case`, money in USD to two decimals, dates ISO-8601, IDs `fb_`/`ar_`/`ocl_`/`stl_`/`stm_`/`rc_`/`re_`.

**receive_freight_bill success (single object):**
```json
{
  "freight_bill_id": "fb_102483",
  "carrier_id": "car_7651",
  "client_id": "cli_3302",
  "pro_number": "PRO-881204",
  "invoice_number": "INV-22091",
  "edi_210_control": "02680412",
  "bill_type": "prepaid",
  "bill_date": "2026-04-02",
  "due_date": "2026-05-02",
  "freight_charges": "1440.50",
  "fuel_surcharge": "108.25",
  "accessorial_charges": "120.00",
  "total_billed": "1668.75",
  "status": "received",
  "decision": null,
  "created_at": "2026-04-03T09:14:22Z"
}
```

**audit_freight_bill success (audit result attached):**
```json
{
  "freight_bill_id": "fb_102483",
  "status": "in_dispute",
  "decision": "rate_difference",
  "audit_result": {
    "audit_result_id": "ar_73210",
    "overall": "hold",
    "rate_matched": false,
    "rated_linehaul": "1320.00",
    "rated_fsc": "99.00",
    "rated_accessorials": "120.00",
    "audited_total": "1539.00",
    "variance": "129.75",
    "findings": [
      {"code": "RATE_DIFF", "severity": "error", "line_ref": "7001*PAC", "billed": "1440.50", "audited": "1320.00", "difference": "120.50"},
      {"code": "FSC_DIFF", "severity": "warning", "line_ref": "FSC", "billed": "108.25", "audited": "99.00", "difference": "9.25"},
      {"code": "OK", "severity": "info", "line_ref": "accessorial LFT", "billed": "120.00", "audited": "120.00", "difference": "0.00"}
    ],
    "processed_at": "2026-04-03T09:15:01Z"
  },
  "overcharge_claim_id": "ocl_2201"
}
```

**list_freight_bills (list envelope):**
```json
{
  "total": 218,
  "items": [
    {
      "freight_bill_id": "fb_102483",
      "carrier_id": "car_7651",
      "client_id": "cli_3302",
      "pro_number": "PRO-881204",
      "bill_date": "2026-04-02",
      "due_date": "2026-05-02",
      "total_billed": "1668.75",
      "total_audited": "1539.00",
      "status": "in_dispute",
      "decision": "rate_difference"
    }
  ],
  "next_page": null
}
```

**Error envelope (duplicate rejected):**
```json
{
  "error": {
    "code": "duplicate_freight_bill",
    "message": "Freight bill PRO-881204 from car_7651 was already received as fb_102483 within the 180-day duplicate window.",
    "duplicate_of": "fb_102483",
    "status": 409
  }
}
```
Authoritative sources relied on (by name, not linked): EDI X12 210 (Motor Carrier Freight Details and Invoice), 214/997, NMFC (National Motor Freight Classification) class and accessorial definitions, 49 CFR Part 377 freight-charge terms, and public operational descriptions of the transportation payment bureau model (Cass Information Systems, CT Logistics, nVision Global).