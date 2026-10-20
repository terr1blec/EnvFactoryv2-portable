1. **Direction** — **FederalOnshoreOilGasLeaseDesk**: the other half of BLM mineral title that MiningClaimsDesk (Mining Law 1872 locatable claims) leaves uncovered — the Mineral Leasing Act of 1920 federal onshore oil & gas **lease** lifecycle (43 CFR 3100–3160): competitive-sale acquisition with bonus bidding, annual rents, 10-year primary term with production extension, APD drilling permits, wells, monthly production and royalty, lease bonds, assignments, relinquishment and termination/reinstatement. It is a natural counterpart in the under-covered **resource** domain.

2. **Overview** — The desk is a single federal onshore oil & gas lessee (operator) workspace over a portfolio of BLM oil & gas leases. The central aggregate is the **Lease**, born at a competitive **LeaseSale** where the operator bids a **bonus** on **Parcels**, is issued a lease with a 10-year primary term, an annual **rental** per acre, and a **royalty** rate on production. The operator must keep each lease in good standing by paying annual rentals and, once producing, filing **ProductionReports** and paying **royalties**; to drill it files an **Application for Permit to Drill (APD)** backed by **Bond** coverage, spuds and completes **Wells**, and reports production. It can assign lease interests to counterparties, relinquish leases, or lose them to termination (expiration, non-payment) with possible reinstatement. The BLM, ONRR, and assignee counterparties are records in desk state whose decisions arrive as updated records. All dates and obligations are derived on demand against `DeskProfile.today` under 43 CFR 3100–3160.

3. **Entities**

- **DeskProfile** — the operator's identity and the single simulated clock. Fields: `operator_id`, `operator_name`, `address`, `state`, `contact_email`, `bond_holdings` (rollup), `today`.

- **LeaseSale** — a BLM competitive oil & gas lease sale carrying the parcels offered. Fields: `sale_id`, `sale_date`, `notice_date` (= `sale_date` − 45 days), `state`, `sale_type` (competitive/non-competitive), `status` (scheduled/held/closed), `parcels`.

- **LeaseParcel** — one offering at a sale. Fields: `parcel_id`, `lease_sale_id`, `state`, `county`, `acres`, `minimum_bonus_usd`, `royalty_rate` (default 0.125), `lease_term_months` (120), `stipulations[]`, `federal_surface_fee` (included in bid), `bidder`, `bonus_bid_usd`, `status` (available/sold/unsold/withdrawn), `noncompetitive_offer_deadline` (available_for_years=2 from competitive offering).

- **Lease** — the root aggregate. Fields: `lease_serial_number` (state-prefix + 5 digits, e.g. `WYW182345`), `parcel_id`, `state`, `county`, `acres`, `effective_date` (1st of month following issuance), `primary_term_years` (10), `primary_term_expiration_date`, `term_extension` (none/production_in_paying_quantities/drilling_operations), `rental_per_acre` ($1.50 years 1–5, then $2.00), `current_annual_rental_usd`, `royalty_rate`, `stipulations[]`, `operator_id`, `bond_ids[]`, `status` (issued/producing/expired/terminated/relinquished/reinstated), `term_year_current`, `active`.

- **RentalObligation** — the per-lease, per-lease-year rent duty. Fields: `rental_id`, `lease_id`, `lease_year`, `due_date` (= lease anniversary), `rental_amount_usd`, `late_penalty_usd`, `paid_date`, `receipt_number`, `status` (due/paid/late/termination_risk).

- **Bond** — the operator's surety coverage required before lease issuance and before drilling. Fields: `bond_id`, `bond_type` (lease/statewide/nationwide), `amount_usd` ($10k/$25k/$150k), `surety`, `coverage_basis`, `effective_date`, `expiration_date`, `status`, `covered_leases[]`.

- **Apd** — Application for Permit to Drill (BLM Form 3160-3). Fields: `apd_id`, `lease_id`, `well_name`, `surface_owner`, `proposed_total_depth_ft`, `proposed_formation`, `bond_required_usd`, `submission_date`, `status` (draft/submitted/under_review/approved/rejected_denied), `decision_date`, `decision_type` (approved/approved_with_conditions/rejected), `drill_commence_deadline`.

- **Well** — a drilled well under a lease. Fields: `well_id`, `lease_id`, `apd_id`, `api_number`, `well_name`, `spud_date`, `completion_date`, `status` (permitted/spudded/completed/producing/plugged_abandoned), `producing`.

- **ProductionReport** — monthly production & disposition reported to BLM (43 CFR 3162.7). Fields: `report_id`, `lease_id`, `report_month`, `oil_bbl`, `gas_mcf`, `condensate_bbl`, `water_bbl`, `disposition`, `due_date`, `filed_date`, `status` (pending/filed/overdue).

- **RoyaltyObligation** — the computed 12.5% (or per-lease) royalty on production, payable to ONRR. Fields: `royalty_id`, `lease_id`, `report_month`, `product` (oil/gas/condensate), `volume`, `valuation_price_usd`, `royalty_rate`, `royalty_gross_usd`, `allowances_usd`, `royalty_net_due_usd`, `due_date`, `paid_date`, `receipt_number`, `status` (due/paid/late).

- **Assignment** — transfer of lease or operating-rights interest (BLM Form 3160-6). Fields: `assignment_id`, `lease_id`, `grantor_id`, `grantee_id`, `transferring_fraction`, `consideration_usd`, `filed_date`, `decision_date`, `status` (draft/filed/approved/rejected), `effective_date`.

- **Relinquishment** — voluntary surrender of a lease (43 CFR 3107). Fields: `relinquishment_id`, `lease_id`, `filed_date`, `effective_date`, `outstanding_obligations`, `status`.

- **TerminationRecord** — loss of lease by expiry or default, and reinstatement. Fields: `termination_id`, `lease_id`, `reason` (expiration/no_production/nonpayment_of_rent), `termination_date`, `reinstatement_eligible`, `reinstatement_id`, `status` (terminated/under_reinstatement/reinstated).

- **ReferenceTable** — controlled vocabularies and statutory constants (serial prefixes, state/county, stipulations, royalty rates, rental schedule, bond types, APD decision types, well status, product/disposition codes, deadline rules).

- **Deadline** — derived (never stored) dated-obligation inventory row computed against `DeskProfile.today`: `deadline_id`, `category`, `subject_type`, `subject_id`, `obligation`, `regulation`, `basis_date`, `due_date`, `days_remaining`, `status`.

4. **Tools** (24 selected; representative source operations excluded as redundant noted at the end)

- `get_desk_profile` — establish operator identity, bond posture, current simulated date. Params: none. Returns DeskProfile.

- `get_reference_data` — valid codes/constants before authoring: `table`, `query`, `limit`. Returns the requested ReferenceTable.

- `list_lease_sales` — discover competitive sales and each sale's parcels/status. Params: `state`, `sale_type`, `status`, `from_date`, `to_date`, `limit`. Returns page of sales + parcel rollups.

- `get_lease_sale` — one sale with its parcels, minimum bids, stipulations. Params: `sale_id`.

- `bid_on_parcel` — place a bonus bid at a competitive sale; on win (highest valid bid at sale close), pay bonus and issue the lease (serial assigned, effective date = 1st of next month, term & rental & royalty set). Params: `parcel_id`, `bonus_bid_usd`, `authorize_funds`. Errors if below minimum, after sale close, or no bond on file.

- `list_leases` — portfolio view filterable by `state`, `status`, `active`, `term_expiring_before`, `producing`. Returns page of lease rollups.

- `get_lease` — full lease aggregate: serial, terms, stipulations, rentals, wells, production, assignments, events. Params: `lease_serial_number`.

- `set_lease_bond` — put or verify surety coverage (lease/statewide/nationwide) on an operator or lease; gate for lease issuance and drilling. Params: `operator_id` or `lease_serial_number`, `bond_type`, `amount_usd`, `surety`, `effective_date`, `expiration_date`.

- `compute_rental_obligations` — generate or refresh the annual rental obligation(s) for a lease's current (and due) lease year(s), applying the $1.50/$2.00 per-acre schedule and any late penalty. Params: `lease_serial_number`, `lease_year`. Returns the RentalObligation(s).

- `pay_rental` — pay an annual rental before/on the anniversary to keep the lease in good standing; late payment adds penalty and flags termination risk before lease termination. Params: `rental_id`, `payment_amount_usd`, `paid_date`.

- `file_apd` — submit an Application for Permit to Drill for a lease (Form 3160-3), recording well name, depth, formation, required bond. Params: `lease_serial_number`, `well_name`, `surface_owner`, `proposed_total_depth_ft`, `proposed_formation`, `bond_id`. Errors if the lease has no bond, is not `active`, or has an active APD on the same well.

- `get_apd` — read one APD aggregate (status, submission, decision). Params: `apd_id`.

- `list_apds` — APD queue filterable by `lease_serial_number`, `status`, `decision_type`. Returns page.

- `receive_apd_decision` — record the BLM's decision on a submitted APD as an inbound record (approved / approved-with-conditions / rejected-denied), opening the drilling-commencement window on approval. Params: `apd_id`, `decision_type`, `decision_date`, `conditions[]` (optional). Returns updated APD.

- `record_spud` — start drilling a well under an approved APD, setting `spud_date` and moving Well to `spudded`; validates drilling began within the APD's commence window. Params: `apd_id`, `spud_date`.

- `record_completion` — complete the well, assigning an API number, setting `completion_date`, Well → `completed`/`producing`. Params: `apd_id`, `completion_date`, `api_number`.

- `record_production` — file a monthly production report for a lease/well (oil bbl, gas mcf, condensate, water, disposition) and default it `filed_date`; creates the derived royalty obligation. Params: `lease_serial_number`, `well_id`, `report_month`, `oil_bbl`, `gas_mcf`, `condensate_bbl`, `water_bbl`, `disposition`.

- `compute_royalty_obligations` — compute royalty due for a production month's product at the lease royalty rate using current valuation prices, applying allowances; returns the RoyaltyObligation(s). Params: `lease_serial_number`, `report_month`, `product`, `valuation_price_usd` (or `use_market_price`), `allowances_usd`.

- `pay_royalty` — settle a royalty obligation to ONRR, marking it paid with a receipt. Params: `royalty_id`, `payment_amount_usd`, `paid_date`.

- `file_assignment` — file an assignment of a lease interest to a counterparty (Form 3160-6), which the BLM must approve before effective. Params: `lease_serial_number`, `grantee_id`, `transferring_fraction`, `consideration_usd`, `filed_date`; returns Assignment. Approving decision arrives via a `decision_type` on a second call or via `receive_apd_decision`-style record.

- `relinquish_lease` — file an FLPMA relinquishment of a lease, computing effective date and surfacing any outstanding rental/royalty obligations that remain due. Params: `lease_serial_number`, `filed_date`.

- `record_termination_or_reinstatement` — record lease termination (expiration without production, or rent non-payment default) and, where eligible, file for and receive reinstatement (43 CFR 3108.2). Params: `lease_serial_number`, `action` (terminate/reinstate), `reason`, `date`.

- `list_deadlines` — derived obligation inventory across every lease: rents, royalty, production reports, primary-term expiration, APD commence windows, reinstatement. Params: `category`, `subject_type`, `subject_id`, `horizon_days`, `include_overdue`, `limit`.

- `check_compliance` — audit sweep recomputing all clocks and cross-checking bond sufficiency, rental good-standing, production-report filing, royalty payment, APD-before-spud, assignment approval and lease term, returning every missed/at-risk obligation with its 43 CFR citation and consequence. Params: `lease_serial_number` (all if omitted), `as_of`.

> Representative source operations excluded as redundant/peripheral: non-competitive offer intake (kept only as a parcel deadline; the competitive-sale path is the modeled acquisition flow), Surface Owner Consent forms and subsurface/mining-claim protection filings (peripheral), well abandonment/plugging permits and surface reclamation (outside the core lease-lifecycle use cases), and PRA royalty audit/valuation-case detail (payable accounting is captured via `compute_royalty_obligations`/`pay_royalty`).

5. **State & Rules**

- **Lease lifecycle**: `issued → active (held by rental) → producing (primary term extended by production in paying quantities or drilling operations)`, then to `expired`, `terminated` (no production at primary-term end, or rental-default under 43 CFR 3103.2/3108), `relinquished` (43 CFR 3107), or `reinstated` (43 CFR 3108.2, eligible within a limited window after termination by non-payment with certain showing). A lease cannot be issued without a bond; cannot be drilled without an approved APD and bond.
- **Competitive lease sale (43 CFR 3120)**: sale notice posted ≥ 45 days before the sale; parcels carry a minimum bonus, royalty rate, term, and stipulations; the winning bidder pays the bonus at sale close and is issued the lease; unsold parcels stay available for non-competitive offer for 2 years from their date of competitive offering (`noncompetitive_offer_deadline`).
- **Lease term & rental (FOOGLRA / 43 CFR 3103)**: 10-year primary term from `effective_date` (1st of the month following issuance). Rental due on or before the first day of each lease year (the lease anniversary): $1.50/acre/year for lease years 1–5, then $2.00/acre/year thereafter; a late payment triggers a penalty and, if unpaid past a grace period, termination for non-payment. Production in paying quantities, or ongoing drilling/reworking operations, extends the lease beyond its primary term indefinitely while it continues.
- **Royalty (43 CFR 3103.3)**: royalty on production at the lease rate (default 12.5% for onshore federal leases; some parcels 16.67% per lease terms). Valued at market/valuation price net of allowed transportation/processing allowances; due to ONRR on a monthly basis derived from the filed ProductionReport.
- **Production reporting (43 CFR 3162.7)**: monthly production reports must be filed for any month a lease or well produced; overdue/failure is a compliance violation and gates royalty settlement.
- **Drilling permits (43 CFR 3162)**: no drilling without an approved APD (Form 3160-3) and bond coverage; an approved APD carries a drilling-commencement window within which a spud must occur; a well only transitions to `producing` through spud → completion.
- **Bonds (43 CFR 3104)**: lease bond min $10,000, statewide $25,000, nationwide $150,000, required before lease issuance and before drilling; any change to bond coverage revalidates gates.
- **Assignments (43 CFR 3106)**: a lease-interest transfer must be filed with and approved by BLM (Form 3160-6) to take effect; the desk owns the filed-assignment record and its approval, not the counterparty's books.
- **Temporal derivation (all computed against `DeskProfile.today`)**: annual rental due date (anniversary), primary-term expiration date (or extended date), monthly production-report due date, monthly royalty due date, APD commence-window expiry, non-competitive offer deadline, reinstatement window. These surface as `Deadline` rows; a missed due date flips status to `missed`/`overdue` with the statutorily stated consequence (penalty, termination risk, or termination).

6. **Reference Data** (10–20 realistic entries each)

- **State serial prefixes**: Alaska `AAK`/`AAM`, Arizona `AZA`, California `CAC`, Colorado `COC`, Idaho `IDI`, Montana `MTM`, Nevada `NVN`, New Mexico `NMC`/`NMX`, North Dakota `NDM`, Oklahoma `OKO`, Oregon `ORW`, South Dakota `SDM`, Utah `UTU`, Washington `WAW`, Wyoming `WYW`.
- **Royalty rates**: `0.125` (standard onshore), `0.16667` (still-in-effect higher-rate leases / certain fold-ins), plus per-lease override.
- **Rental schedule**: lease years 1–5 `1.50` USD/acre/yr; years 6+ `2.00` USD/acre/yr; late penalty `10%` of annual rent.
- **Bond types**: `lease` $10,000, `statewide` $25,000, `nationwide` $150,000.
- **Stipulations**: `no_surface_occupancy`, `lease_terms`, `sensitive_resource`, `cultural_resource`, `communization_required`, `surface_owner_consent`, `seasonal_restriction`, `reduced_royalty`.
- **APD decision types**: `approved`, `approved_with_conditions`, `rejected_denied`, `pending`.
- **Well statuses**: `permitted`, `spudded`, `completed`, `producing`, `plugged_abandoned`.
- **Products & dispositions**: `oil`, `gas`, `condensate`, `water`; dispositions `sold_royalty_per_mcf_bbl`, `transported/processing_treated`, `used_on_lease`, `flared/vented`, `reinjected`.
- **Lease statuses**: `issued`, `producing`, `expired`, `terminated`, `relinquished`, `reinstated`.
- **Termination reasons**: `expiration_no_production`, `nonpayment_of_rent`, `relinquished_by_holder`.
- **Reinstatement eligibility**: termination-by-nonpayment where a bond was on file and the lessee pays all due amounts and penalty within the statutory window (43 CFR 3108.2).

7. **Response Examples** (desk JSON conventions; money in USD, timestamps ISO‑8601, serials in BLM format)

`bid_on_parcel` success (lease issued on winning bid):
```json
{
  "lease_serial_number": "WYW182345",
  "parcel_id": "PCL-2025-0147",
  "state": "WY",
  "county": "Natrona",
  "acres": 640.00,
  "bonus_bid_usd": 128000.00,
  "effective_date": "2026-01-01",
  "primary_term_years": 10,
  "primary_term_expiration_date": "2035-12-31",
  "current_rental_per_acre_usd": 1.50,
  "current_annual_rental_usd": 960.00,
  "royalty_rate": 0.125,
  "status": "issued",
  "stipulations": ["lease_terms", "seasonal_restriction"]
}
```

`get_lease` detail (single aggregate, selected fields):
```json
{
  "lease_serial_number": "WYW182345",
  "state": "WY",
  "county": "Natrona",
  "acres": 640.00,
  "effective_date": "2016-03-01",
  "primary_term_years": 10,
  "primary_term_expiration_date": "2026-02-28",
  "term_extension": "production_in_paying_quantities",
  "term_year_current": 10,
  "current_annual_rental_usd": 1280.00,
  "royalty_rate": 0.125,
  "operator_id": "OP-0001",
  "status": "producing",
  "active": true,
  "rentals": [
    {"rental_id": "RNT-0109", "lease_year": 10, "due_date": "2026-03-01",
     "rental_amount_usd": 1280.00, "status": "due"}
  ],
  "wells": [
    {"well_id": "WELL-0003", "api_number": "49-025-12345",
     "status": "producing", "spud_date": "2018-04-12", "completion_date": "2018-06-05"}
  ],
  "production": [
    {"report_id": "PRD-0441", "report_month": "2026-02", "oil_bbl": 1500.0,
     "gas_mcf": 3000.0, "disposition": "sold_royalty_per_mcf_bbl", "status": "filed"}
  ]
}
```

`list_leases` list/pagination envelope:
```json
{
  "leases": [
    {"lease_serial_number": "WYW182345", "state": "WY", "status": "producing", "active": true},
    {"lease_serial_number": "COC184210", "state": "CO", "status": "terminated", "active": false}
  ],
  "page_info": {"total": 12, "limit": 50, "offset": 0}
}
```

`compute_royalty_obligations` success:
```json
{
  "royalty_id": "ROY-0234",
  "lease_serial_number": "WYW182345",
  "report_month": "2026-02",
  "product": "oil",
  "volume_bbl": 1500.0,
  "valuation_price_usd": 85.00,
  "royalty_rate": 0.125,
  "royalty_gross_usd": 15937.50,
  "allowances_usd": 450.00,
  "royalty_net_due_usd": 15487.50,
  "due_date": "2026-03-11",
  "status": "due"
}
```

`list_deadlines` derived inventory:
```json
{
  "deadlines": [
    {"deadline_id": "DL-0887", "category": "lease_term", "subject_type": "lease",
     "subject_id": "WYW182345", "obligation": "primary_term_expiration",
     "regulation": "43 CFR 3103.2", "basis_date": "2016-03-01", "due_date": "2026-02-28",
     "days_remaining": 12, "status": "active"},
    {"deadline_id": "DL-0891", "category": "rental", "subject_type": "lease",
     "subject_id": "WYW182345", "obligation": "annual_rental_lease_year_10",
     "regulation": "FOOGLRA / 43 CFR 3103.2", "basis_date": "2026-03-01", "due_date": "2026-03-01",
     "days_remaining": 13, "status": "upcoming"}
  ],
  "as_of": "2026-02-16"
}
```

Error envelope (successful/affected mutation failed validation):
```json
{
  "error": {
    "code": "royalty_not_computable",
    "message": "No filed production report exists for lease WYW182345 in month 2026-02.",
    "details": {
      "lease_serial_number": "WYW182345",
      "report_month": "2026-02",
      "hint": "Call record_production for the month before computing royalties."
    }
  }
}
```

Compliance check excerpt (`check_compliance`):
```json
{
  "as_of": "2026-02-16",
  "findings": [
    {"severity": "warn", "subject_type": "lease", "subject_id": "WYW182345",
     "obligation": "annual_rental_lease_year_10", "due_date": "2026-03-01",
     "citation": "43 CFR 3103.2", "consequence": "Late payment penalty; termination risk if unpaid past grace"},
    {"severity": "critical", "subject_type": "lease", "subject_id": "COC184210",
     "obligation": "termination_by_expiration", "due_date": "2025-12-31",
     "citation": "43 CFR 3103.4", "consequence": "Lease terminated — no production in paying quantities"}
  ]
}
```