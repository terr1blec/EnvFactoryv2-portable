1. **Direction**
OilWellProductionRoyaltyDesk — the monthly production-reporting, Texas severance-tax, and royalty-settlement desk of a single crude-oil & natural-gas well operator. It fills the gap: upstream energy revenue-regulatory compliance, adjacent to the existing resource desks (MiningClaimsDesk, WaterRightsDesk) and energy desks (PowerSectorEmissionsComplianceDesk, BuildingPortfolioBenchmarkingDesk), which own no production-revenue or royalty-settlement lifecycle.

2. **Overview**
The operator holds oil/gas leases over mineral interests, records wells, captures their monthly production, files the Railroad Commission of Texas (RRC) Form P-2 monthly production report, computes and remits Texas crude-oil production tax (4.6%, Tax Code §202.052) and natural-gas severance tax (7.5%, Tax Code §201.052) on Comptroller Form 01-117 by the 20th day after the production month, and settles net-revenue-interested royalty owners monthly. Core records are the Lease, Well, monthly ProductionRecord, MonthlyProductionReport (P-2), SeveranceTaxLiability, RoyaltyOwner with DivisionOfInterest, and RoyaltySettlement. The RRC district office and the Texas Comptroller are counterparty records whose decisions arrive as updated records; every clock is derived on demand against OperatorProfile.today.

3. **Entities**
- **OperatorProfile** — the operator's identity and the single clock from which every obligation is derived. Fields: operator_id, operator_number (RRC Operator Number), legal_name, gln (Gas well identification number prefix), district (RRC district 1-10), mailing_address, owner_name, today, policy_windows.
- **ReferenceTable** — controlled vocabularies and tax-rate/statutory constants. Fields: table, code, description, attributes.
- **Lease** — the oil/gas lease leaseholds for mineral rights; root of royalty ownership. Fields: lease_id, lease_number, lease_name, county, state, api_prefix, lease_type, drilling_commenced_date, royalty_owners (refs), tract_acres, depth_limit, operating_interest_pct, production_taking_mode, status.
- **Well** — the physical production unit identified by API number. Fields: well_id, api_number (14-digit), well_number, lease_id, operator_number, well_name, location_county, location_district, field_name, field_code, lease_name, completion_date, recompletion_date, completion_status, well_type (oil/gas/dual), total_depth_ft, initial_production_date, meter_factor, well_status (Producing, Shut-in, Plugged, Temporarily-Abandoned), proration_status, disposal_method.
- **ProductionRecord** — one well's monthly volumes: the atomic quantity the desk reports and prices. Fields: production_id, well_id, lease_id, production_month (YYYY-MM), oil_bbl, gas_mcf, water_bbl, days_produced, meter_factor, measurement_method, oil_reported, gas_reported, status (Pending, Reported, Reopened).
- **MonthlyProductionReport** — the P-2 aggregate filed with the RRC for one production month. Fields: report_id, production_month, operator_number, due_date, submission_status (Draft, Submitted, Accepted, Rejected), field_totals, multi_well_lines, well_records, submitted_date, acceptance_number, errors [].
- **SeveranceTaxLiability** — the computed production-tax/sevarance-tax obligation for one production month, split by commodity. Fields: liability_id, production_month, commodity (oil/gas), gross_production_units (bbl or mcf), market_value_usd, tax_rate_pct, base_tax_usd, low-producing-well_credit, tax_due_usd, report_due_date, report_status (Open, Reported, Paid, Cited), payment_status.
- **TaxPayment** — every tax remittance to the Comptroller. Fields: payment_id, liability_id, production_month, commodity, amount_usd, due_date, paid_date, method (EFT/Wire), confirmation_number, penalty_usd, interest_usd, status.
- **RoyaltyOwner** — a mineral-interest owner with an ownership share. Fields: owner_id, lease_id, owner_type (Landowner, MineralOwner, OverridingRoyalty, ForeignOwner), federal_tax_id, name, address, ownership_interest_pct (division of interest), payee_name, w9_on_file, status.
- **DivisionOrder** — the record that fixes each owner's payable decimal interest on a lease. Fields: division_order_id, lease_id, owner_id, net_revenue_interest, gross_royalty_fraction, effective_date, superseded_by, status.
- **RoyaltySettlement** — one owner's royalty check for one production month, computed to the cent. Fields: settlement_id, lease_id, owner_id, production_month, oil_share_bbl, gas_share_mcf, gross_market_value_usd, allowed_deductions_usd, royalty_amount_usd, tax_withheld_usd, net_payable_usd, status (Open, Computed, Paid, Late), check_number, paid_date, statement [].
- **RoyaltyPayment** — the money movement for one settlement. Fields: payment_id, settlement_id, owner_id, amount_usd, basis_month, due_date, paid_date, method, confirmation_reference, status.
- **Deadline** — derived inventory of every clock, never stored. Fields: deadline_id, category (RRC_Report, RRC_Completion, TaxReport, TaxPayment, Royalty), subject_type, subject_id, obligation, statute (16 TAC § / Tax Code §), basis_date, due_date, days_remaining, status.

4. **Tools**
- **get_operator_profile** — discovery of operator identity, RRC operator number, district, simulated today, and policy windows. Parameters: none. Returns the OperatorProfile. Errors: none.
- **get_reference_data** — resolve controlled codes (districts, counties, well types, well statuses, measurement methods, ownership types) and read statutory constants (tax rates, report due offsets, penalty/interest rates). Parameters: table, query, limit. Returns matched rows. Errors: unknown table.
- **list_leases** — find the lease to work. Parameters: status, owner_id, county, limit, cursor. Returns pages of Lease rows. Errors: none.
- **get_lease** — read one lease aggregate incl. royalty owners and wells. Parameters: lease_id. Returns the Lease. Errors: not found.
- **create_lease** — open a new lease record. Parameters: lease_name, county, api_prefix, lease_type, tract_acres, operating_interest_pct, royalty_owners []. Returns the Lease. Errors: county/district invalid, duplicate lease.
- **list_wells** — discovery of wells by lease/status/county. Parameters: lease_id, well_type, well_status, county, limit, cursor. Returns pages. Errors: none.
- **get_well** — read one well's full field set and its production history. Parameters: well_id, include_production. Returns the Well. Errors: not found.
- **file_well_completion** — create a producing well record (the W-3 well completion act) and set initial status. Parameters: api_number, lease_id, well_number, well_name, field_name, field_code, well_type, completion_date, total_depth_ft, initial_production_date, meter_factor. Returns the Well. Errors: api_number malformed/duplicate, completion_date out of window, lease missing.
- **update_well_status** — change well status (Shut-in, Temporarily-Abandoned, Plugged) with effective date. Parameters: well_id, well_status, effective_date, reason. Returns the Well. Errors: illegal transition, plugging requires zero balance.
- **record_monthly_production** — capture a well's monthly oil/gas/water volumes. Parameters: well_id, production_month, oil_bbl, gas_mcf, water_bbl, days_produced, measurement_method. Returns the ProductionRecord. Errors: month not current/open, volumes mis-typed vs well_type, API well not producing.
- **list_production_records** — query captured volumes by well/month/status. Parameters: well_id, lease_id, production_month, status, limit, cursor. Returns pages. Errors: none.
- **prepare_production_report** — assemble the P-2 for a production month from all reported ProductionRecords, aggregating field totals. Parameters: production_month, as_of. Returns the MonthlyProductionReport draft with calculated field_totals and any validation warnings. Errors: month already submitted; wells missing reported volumes.
- **submit_production_report** — certify and file the P-2 with the RRC. Parameters: report_id, submitted_date, signer_name. Returns the submitted MonthlyProductionReport with status and acceptance_number. Errors: after due date flagged late; missing volumes.
- **get_production_report** — read a filed P-2 aggregate. Parameters: report_id. Returns the report. Errors: not found.
- **compute_severance_tax** — compute the oil and/or gas tax liability for a production month from reported volumes at market value and the statutory rate. Parameters: production_month, oil_market_price_per_bbl, gas_market_price_per_mcf, low_producing_well_credits. Returns the SeveranceTaxLiability (per commodity). Errors: month not yet P-2-reported (cannot tax un-reported production); rate table missing.
- **list_tax_liabilities** — queue of tax obligations by month/commodity/status. Parameters: production_month, commodity, report_status, payment_status, overdue_only, limit. Returns pages. Errors: none.
- **file_tax_report** — file Comptroller Form 01-117 agreeing a computed liability. Parameters: liability_id, submitted_date, signer_name. Returns the liability with report_status Reported. Errors: amount mismatch; submitted after 20th flags late (penalty + interest accrued).
- **record_tax_payment** — remit tax to the Comptroller. Parameters: liability_id, amount_usd, paid_date, method, confirmation_reference. Returns a TaxPayment and the updated liability. Errors: over/under-payment vs tax_due_usd; partial payment requires separate liability lines.
- **list_royalty_owners** — find owners on a lease. Parameters: lease_id, owner_type, status, limit, cursor. Returns pages. Errors: none.
- **get_royalty_owner** — read an owner and their division orders. Parameters: owner_id. Returns the owner. Errors: not found.
- **set_division_order** — record/fix an owner's division-of-interest (NRI) effective date. Parameters: lease_id, owner_id, net_revenue_interest, gross_royalty_fraction, effective_date. Returns the DivisionOrder, superseding the previous. Errors: applied to wrong lease; NRI out of 0-1; owner on multiple D.O. for same period.
- **compute_royalty_settlement** — price one owner/lease month to the cent from reported production at market value, net of allowed deductions and severance-tax withholding. Parameters: lease_id, owner_id, production_month, oil_market_price_per_bbl, gas_market_price_per_mcf, allowed_deductions_usd, withholding_pct. Returns the RoyaltySettlement. Errors: division order missing/non-effective; production month not reported/taxed first.
- **get_royalty_settlement** — verify a computed settlement incl. statement lines. Parameters: settlement_id, include_statement. Returns the settlement. Errors: not found.
- **record_royalty_payment** — remit the net royalty to the owner. Parameters: settlement_id, amount_usd, paid_date, method, confirmation_reference. Returns a RoyaltyPayment and updated settlement. Errors: under-payment vs net_payable (partial not allowed); late flags interest.
- **list_royalty_payments** — audit royalty checks by owner/month/status. Parameters: settlement_id, owner_id, month, status, overdue_only, limit. Returns pages. Errors: none.
- **list_deadlines** — present the derived dated inventory. Parameters: month, category, subject_type, horizon_days, include_overdue. Returns Deadline rows. Errors: none.
- **check_compliance** — audit sweep recomputing every clock and returning each violation/warning with its statutory basis. Parameters: month, lease_id, owner_id. Returns compliance rows. Errors: none.

Sources for exclusions: the RRC W-3 recompletion and daily records (completed-in-error drafts like delete_manuscript_file), the Comptroller's permit/indemnity-bond registry, and read-only well-listing/geographic maps are excluded as peripheral; every selected tool either discovers an identifier, advances a lifecycle (well → report → tax → royalty → payment), verifies effect, or recovers.

5. **State & Rules**
- **Well lifecycle:** New wells enter via file_well_completion (the W-3 act); the RRC requires the completion report filed within 30 days of completion (16 TAC §3.10) — a Deadline clock opens at completion_date. well_status transitions: only Producing wells yield production; Shut-in and Temporarily-Abundoned produce zero; Plugged wells may not record production and must have no open balance (zero reported-but-unpaid royalty).
- **Report gating:** record_monthly_production only accepts a production_month in the open window (current/one-prior month); a production month is locked once prepare_production_report/submit_production_report runs and reopening requires an RRC-accepted amendment. The P-2 monthly production report is due the 25th day of the month following the production month; filing after that is Late.
- **Severance tax gating:** compute_severance_tax only runs on months already P-2-reported. Texas oil production tax is 4.6% of market value (Tax Code §202.052); natural gas severance tax is 7.5% of market value (§201.052). Form 01-117 and the payment are both due on or before the 20th day of the month following the production month. Late payment accrues a 5% penalty plus 1% per month interest, capped at 10% of the tax (§111.061, §111.060). A low-producing (marginal) well credit can reduce the rate if the well's average production falls below statutory thresholds.
- **Royalty gating:** settle only after the month is P-2-reported and severance-taxed. Royalty equals net_revenue_interest × (reported volumes at market value − allowed deductions) − severance-tax withholding. An owner must have an effective DivisionOrder for the production month (set_division_order effective_date ≤ month). Royalty remittance due by the 25th day of the month following the sale of production; late remittance accrues statutory interest. Royalty payments are full-amount only.
- **Cross-entity consistency:** a lease's sum of net_revenue_interest across owners plus the operator's retained interest must equal 1.0; tax remitted for a month must match the computed liability before royalty is finalized; production totals in get_production_report's field_totals must equal the sum of its well_records.

6. **Reference Data**
- **RRC districts:** 01 San Antonio, 02 Corpus Christi, 03 Houston, 04 Corpus Christi/North, 05 Kilgore, 06 Mt. Pleasant, 07A Midland, 07B Abilene, 08 Midland, 08A Lubbock, 09 Wichita Falls, 10 Pampa.
- **Counties (sample):** Midland, Reeves, Loving, Andrews, Ector, Ward, Upton, Martin, Crane, Winkler, Howard, Pecos, Gaines, Yoakum, Dawson.
- **Well types:** oil, gas, dual-zone; **Well status:** Producing, Shut-in, Temporally-Abandoned, Plugged, Drilling.
- **Measurement methods:** Lease Automatic Custody Transfer (LACT), Tank Gauge, Meter, Truck/Tank Gauge, Gas Meter.
- **Ownership types:** MineralOwner, Landowner, OverridingRoyalty, WorkingInterest, ForeignOwner.
- **Tax rates:** oil_production_tax 4.6%; gas_severance_tax 7.5%; late penalty 5%; monthly interest 1% (max 10%); low-producing-well crude credit rates.
- **Report due offsets (days after month-end):** P-2 25; TaxReport 20; TaxPayment 20; Royalty 25; W-3 completion 30.
- **Disposal methods:** SWD (Salt Water Disposal), EOR (Enhanced Oil Recovery), Evaporation, Gas Disposal.

7. **Response Examples**
Success — get_well:
```json
{
  "well_id": "wl_0001",
  "api_number": "42-317-32145",
  "well_number": "1",
  "lease_id": "ls_0001",
  "lease_name": "J. Smith Ranch",
  "operator_number": "OPN-008776",
  "well_type": "oil",
  "field_code": "00876400",
  "field_name": "Spraberry (Trend Area)",
  "county": "Midland",
  "district": "08",
  "completion_date": "2024-03-18",
  "total_depth_ft": 7392,
  "meter_factor": 1.0,
  "well_status": "Producing",
  "proration_status": "Allowed",
  "last_production_month": "2025-04"
}
```
Success — record_monthly_production:
```json
{
  "production_id": "pr_000123",
  "well_id": "wl_0001",
  "lease_id": "ls_0001",
  "production_month": "2025-04",
  "oil_bbl": 318.5,
  "gas_mcf": 1240.0,
  "water_bbl": 402.0,
  "days_produced": 30,
  "measurement_method": "LACT",
  "oil_reported": true,
  "gas_reported": false,
  "status": "Pending"
}
```
Success — submit_production_report (P-2 envelope):
```json
{
  "report_id": "rpr_0001",
  "production_month": "2025-04",
  "operator_number": "OPN-008776",
  "due_date": "2025-05-25",
  "submission_status": "Submitted",
  "submitted_date": "2025-05-19",
  "acceptance_number": "RRC-A-483711",
  "warnings": [],
  "field_totals": [
    {"field_code":"00876400","oil_bbl":318.5,"gas_mcf":1240.0,"well_count":1}
  ]
}
```
Success — compute_severance_tax / file_tax_report (01-117 envelope):
```json
{
  "liability_id": "tax_0001",
  "production_month": "2025-04",
  "commodity": "oil",
  "gross_production_units": 318.5,
  "market_value_usd": 21498.75,
  "tax_rate_pct": 4.6,
  "base_tax_usd": 988.94,
  "low_producing_well_credit": 0.00,
  "tax_due_usd": 988.94,
  "report_due_date": "2025-05-20",
  "report_status": "Reported",
  "submitted_date": "2025-05-18",
  "payment_status": "Open"
}
```
Success — compute_royalty_settlement:
```json
{
  "settlement_id": "rs_0002",
  "lease_id": "ls_0001",
  "owner_id": "own_0001",
  "production_month": "2025-04",
  "oil_share_bbl": 63.70,
  "gas_share_mcf": 0.0,
  "gross_market_value_usd": 4299.75,
  "allowed_deductions_usd": 86.00,
  "royalty_amount_usd": 1266.44,
  "tax_withheld_usd": 58.25,
  "net_payable_usd": 1208.19,
  "status": "Computed",
  "statement": [
    {"line":"Oil 63.70 bbl @ $67.50","amount":4299.75},
    {"line":"Less allowed deductions","amount":-86.00},
    {"line":"Royalty @ 0.125 NRI","amount":1266.44},
    {"line":"Less severance tax withhold","amount":-58.25},
    {"line":"Net payable","amount":1208.19}
  ]
}
```
List / pagination envelope (list_production_records):
```json
{
  "items": [ ... production records ... ],
  "next_cursor": "eyJwcm9kdWN0aW9uX2lkIjoiMTAwIn0",
  "has_more": true
}
```
Error envelope:
```json
{
  "error": {
    "code": "PRODUCTION_MONTH_LOCKED",
    "message": "Production month 2025-04 is already reported and cannot be reopened without an RRC amendment.",
    "subject_id": "rpr_0001",
    "details": {"opened_by": "submit_production_report"}
  }
}
```
Late-filing penalty example:
```json
{
  "error": {
    "code": "TAX_LATE_PAYMENT",
    "message": "Payment due 2025-05-20 filed 2025-06-02: 5% penalty ($49.45) plus 1%/mo interest ($9.89) apply.",
    "subject_id": "tax_0001",
    "details": {"penalty_usd":49.45,"interest_usd":9.89,"total_due_usd":1048.28}
  }
}
```

These bodies reproduce the field conventions of the RRC Form P-2 and Well/Completion Reports and the Texas Comptroller Crude Oil Production Tax / Natural Gas Production Tax returns (Form 01-117) and the Division of Interest / royalty statement, per the current official instructions for those forms and the governing statutes and regulations cited inline (16 TAC Ch. 3; Tax Code Ch. 201, 202, 111).