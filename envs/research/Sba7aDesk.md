# SBA 7(a) Guaranteed-Loan Origination & Servicing Desk

## 1. Direction
A lender-side **SBA 7(a) government-guaranteed small-business loan origination and servicing desk** for one participating 7(a) lender. It fills a finance-domain gap: every existing lending desk is product-neutral POS consumer credit, unguaranteed residential mortgage servicing, or brokerage — none covers *government-guaranteed commercial lending*, where a third-party guarantor (the SBA) underwrites, caps pricing, and pays a guaranty purchase after liquidation.

## 2. Overview
The desk operates a single participating lender's 7(a) portfolio modeled on **SBA SOP 50 10** and the **E-Tran / SBA One lender portal** data elements. It owns the full lifecycle of one guaranteed commercial loan: borrower eligibility and "credit elsewhere" underwriting (SBA Forms 1919/1920/413/912), SBA authorization, loan closing with statutory pricing caps and guaranty fee computation, disbursement, monthly borrower payment application, monthly **Servicing Report (Form 1502)**, and the default → liquidation → **guaranty purchase (Form 750)** recovery path. The SBA is a state record: its authorization and purchase decisions arrive as updated records, so every workflow completes self-contained against `DeskProfile.today` and the seeded business-day calendar. All dated obligations (payment due, 1502 filing, guaranty purchase claim) are derived on demand.

## 3. Entities

### DeskProfile
Lender identity and policy seed from which every cap, window, and clock is computed.
- `desk_id`, `lender_name`, `sba_lender_id` (e.g. `LEND000123`)
- `prime_rate_pct` — seeded prime index (default `8.00`) used for the interest-rate cap
- `guarantee_schedule` — array: `{up_to_amount, guarantee_pct}` per SOP (see Rules)
- `guaranty_fee_schedule` — array: `{from_amount, to_amount, fee_pct}`
- `maturity_windows` — `{real_estate_months: 300, equipment_months: 120, working_capital_months: 84}`
- `annual_service_fee_pct` — 0.50 (applies when guaranteed portion > $1,000,000)
- `servicing_report_due_day` — 15 (Form 1502 due by the 15th of the following month)
- `guaranty_purchase_payment_days` — 60 (SBA payment window after a complete Form 750)
- `today` — simulated current date; `business_day_calendar`

### SmallBusiness
The borrowing entity; eligibility object for size standards (13 CFR Part 121) and business-type eligibility.
- `business_id`, `legal_name`, `dba_name`, `ein_masked`
- `naics_code` — 6-digit; drives size standard lookup
- `avg_annual_receipts_usd` — 3-yr average, used for the receipts-based size standard
- `employee_count` — used for the headcount-based (SBA) size standard
- `business_type` — e.g. `corporation`, `s_corp`, `llc`, `partnership`, `sole_proprietorship`
- `located_in_us`, `eligible_industry_flag`, `size_standard_code` (looked up), `size_qualifies` (derived)
- `active`

### BorrowerPrincipal
An individual owner/guarantor who supplies SBA Form 413 (Personal Financial Statement) and Form 912 (Statement of Personal History).
- `principal_id`, `business_id`, `full_name`, `role` (e.g. `owner`, `guarantor`)
- `ownership_pct` — ≥20% owners must guarantee
- `has_form_413`, `has_form_912`, `is_guarantor`, `personal_net_worth_usd`
- `active`

### LoanApplication
The origination package (Forms 1919/1920) and its SBA authorizations.
- `application_id`
- `business_id`, `principal_ids[]`
- `loan_program` — always `7a`; `subtype` optional (e.g. `standard_7a`, `small_7a`)
- `requested_amount_usd`, `term_months`, `use_of_proceeds_code` (e.g. `working_capital`, `equipment`, `real_estate`, `refinance`, `acquisition`)
- `interest_type` (`fixed`/`variable`)
- `status` — `draft` → `eligibility_under_review` → `approved_internally` → `submitted_to_sba` → `sba_authorized` | `declined` | `withdrawn`
- determinations: `size_qualifies`, `business_type_eligible`, `use_of_proceeds_eligible`, `credit_elsewhere_finding` (`cannot_obtain` / `could_obtain` / `waived`)
- `sba_authorization_number`, `sba_authorization_date`, `decline_reason`
- `submitted_at`, `approved_at`

### Loan
The central guaranteed loan; owns pricing, guaranty math, and the servicing/delinquency state machine.
- `loan_id`, `application_id`, `business_id`
- `principal_usd`, `closing_date`, `first_payment_date`, `maturity_date`
- `interest_rate_pct` (capped per SOP), `interest_type`
- `payment_amount_usd` (level P&I, computed), `scheduled_payments`
- `guarantee_pct` (derived), `guaranteed_balance`, `unguaranteed_balance`
- `upfront_guaranty_fee_usd` (derived), `annual_service_fee_pct`, `service_fee_due`
- `status` — `closed` → `disbursed` → `servicing` → `default` → `liquidation` → `guaranty_purchase_requested` → `guaranty_paid` → (`paid_in_full` | `charged_off`)
- `delinquency_days`, `next_payment_due_date`, `last_payment_date`, `unapplied_funds`

### Payment
One borrower remittance applied to principal/interest/fees.
- `payment_id`, `loan_id`, `received_date`, `amount_usd`
- `principal`, `interest`, `late_fee`, `unapplied_balance`
- `status` (`received` | `applied` | `returned`), `applied_at`

### ServicingReport
Monthly SBA **Form 1502** record; the desk's recurring filing obligation.
- `report_id`, `loan_id`, `report_month` (YYYY-MM)
- `guaranteed_balance_outstanding`, `borrower_payments_received`, `new_guaranty_purchases_usd` (this month)
- `status` — `pending` → `filed` → `corrected`
- `due_date` (15th business day of following month), `filed_date`, `correction_reason`

### Default
Opened when the loan becomes unrecoverable; owns liquidation and proceeds.
- `default_id`, `loan_id`, `default_date`, `reason` (e.g. `payment_default`, `bankruptcy`)
- `demand_notice_sent_date`, `liquidation_start_date`, `liquidation_complete_date`
- `gross_net_liquidation_proceeds_usd`, `liquidation_expenses_usd`
- `status` — `noticed` → `liquidation` → `liquidation_complete`

### GuarantyPurchase
The SBA **Form 750** purchase request and SBA payment; the recovery terminal.
- `purchase_id`, `loan_id`, `default_id`
- `purchase_request_date`, `guaranteed_amount_claimed_usd` (= guaranteed_balance)
- `sba_review_status` — `submitted` → `sba_approved` → `paid` | `denied` | `partial`
- `sba_paid_amount_usd`, `sba_payment_date`, `denial_reason`
- `status` — `requested` → `approved` → `paid` | `denied`
- `payment_due_window_date` (purchase_request_date + 60 days policy)

### Deadline
Derived dated-obligation row; never stored, computed against `DeskProfile.today`.
- `deadline_id`, `category` (`payment_due`, `servicing_report_filing`, `liquidation_action`, `guaranty_purchase_payment`, `first_payment_due`)
- `subject_type`, `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status`, `consequence`

### ReferenceTable
Shipped controlled vocabularies and statutory constants.
- `table`, `code`, `description`, `attributes`, `is_terminal`

## 4. Tools

All tools are the desk's own operations over these loan-program records (modeled on E-Tran / SBA One portal fields, not a public SBA REST endpoint, which does not exist). Tools are grouped by the three core use cases.

**Origination:**
- **get_desk_profile** — load lender identity, all caps/windows, `today`, business-day calendar. `[]`
- **get_reference_data** — resolve a vocabulary table or statutory constant. `table`
- **list_borrowers** — discover SmallBusiness records by name/size/eligibility. `q`, `eligibility_status`, `limit`
- **get_borrower** — read one SmallBusiness with principals and derived size + eligibility flags. `business_id`
- **create_borrower** — onboard a SmallBusiness; computes `size_qualifies` from NAICS lookup. `legal_name`, `ein_masked`, `naics_code`, `avg_annual_receipts_usd`, `employee_count`, `business_type`, `located_in_us`, `active`
- **add_borrower_principal** — attach an owner/guarantor and record the Form 413/912 evidence; flags ≥20% owners as required guarantors. `business_id`, `full_name`, `role`, `ownership_pct`, `has_form_413`, `has_form_912`, `personal_net_worth_usd`
- **apply_for_loan** — create a draft LoanApplication (1919 data). `business_id`, `requested_amount_usd`, `use_of_proceeds_code`, `interest_type`, `term_months`, `subtype`
- **update_application** — fill/amend 1919/1920 credit factors and use of proceeds, and set the `credit_elsewhere_finding`. `application_id`, `use_of_proceeds_code`, `term_months`, `requested_amount_usd`, `credit_elsewhere_finding`, `notes`
- **check_eligibility** — run size + business-type + use-of-proceeds checks; moves `draft` → `eligibility_under_review`, returns per-factor pass/fail. `application_id`
- **submit_application_to_sba** — send an eligible application to SBA; `submitted_to_sba`. `application_id`, `submitted_at`
- **receive_sba_authorization** — post an inbound SBA authorization record; `sba_authorized` with number/date. `application_id`, `sba_authorization_number`, `sba_authorization_date`
- **decline_application** — terminate an application at origination. `application_id`, `reason`
- **withdraw_application** — applicant withdraws. `application_id`, `reason`

**Closing & servicing:**
- **close_loan** — turn an authorized application into a Loan: compute maximum capped interest rate from term and amount, derive `guarantee_pct`, upfront guaranty fee, maturity, level payment, service-fee posture per SOP. `application_id`, `principal_usd`, `closing_date`, `first_payment_date`, `interest_rate_pct`, `maturity_date` (or term)
- **disburse_loan** — record disbursement; `disbursed`, ready for servicing. `loan_id`, `disbursed_amount_usd`, `disbursement_date`
- **record_payment** — receive/apply a borrower payment to interest, principal, fees; advances `next_payment_due_date`, sets `delinquency_days`. `loan_id`, `received_date`, `amount_usd`, `late_fee`
- **compute_payment_schedule** — dry-run the amortized level payment and term for a loan before or after closing. `principal_usd`, `interest_rate_pct`, `term_months`, `closing_date`
- **generate_servicing_report** — draft the monthly Form 1502 for a loan and month, computing guaranteed balance and payments; sets `due_date`. `loan_id`, `report_month`
- **file_servicing_report** — mark a pending 1502 as `filed` on/after due; overdue filing is a compliance violation. `report_id`
- **list_servicing_reports** — queue of 1502 filings by loan/status/due window. `loan_id`, `status`, `due_before`, `limit`

**Default & recovery:**
- **open_default** — open a default on a delinquent loan; send the demand notice and set `default_date`. `loan_id`, `reason`, `default_date`, `demand_notice_sent_date`
- **complete_liquidation** — record liquidation completion and net proceeds. `default_id`, `liquidation_complete_date`, `gross_net_liquidation_proceeds_usd`, `liquidation_expenses_usd`
- **request_guaranty_purchase** — file the Form 750 after liquidation, claiming the guaranteed balance; sets the SBA payment window. `default_id`, `purchase_request_date`
- **record_guaranty_payment** — post the inbound SBA payment; `guaranty_paid`, terminal (loan can be charged off / closed). `purchase_id`, `sba_paid_amount_usd`, `sba_payment_date`
- **list_deadlines** — derived inventory: payment_due, servicing_report_filing, first_payment_due, guaranty_purchase_payment. `category`, `subject_type`, `loan_id`, `horizon_days`, `include_overdue`
- **check_compliance** — sweep for violations (late 1502, missed payment, easement of pricing cap, guaranty claim outside window) with SOP/CFR citations. `as_of_date`, `loan_id`

**Excluded as redundant/peripheral:** thin per-lender admin getters, bulk preview endpoints, an administrative user/role CRUD, guarantees ledger bulk-export, and SBA "esteemed status" (PLP/CLP tier-management) tooling — these do not move a core lifecycle and would inflate the surface.

## 5. State & Rules

**Loan status machine** (must be enforced):
`closed → disbursed → servicing → default → liquidation → guaranty_purchase_requested → guaranty_paid` (terminal), with `servicing → paid_in_full` (terminal) on full payoff. `guaranty_paid` may then be `charged_off`. Default may only open from `servicing` or `disbursed`; liquidation only after a default is noticed; guaranty purchase only after `liquidation_complete`.

**Pricing cap (SOP 50 10, Ch. on lending):** for loans over $25,000, the variable interest rate may not exceed **Prime + 2.25%** for terms < 7 years and **Prime + 2.75%** for terms ≥ 7 years. `close_loan` rejects a rate above the applicable cap (computed from `DeskProfile.prime_rate_pct`).

**Guarantee percentage:** **85% of the guaranteed portion of the loan amount up to $150,000**, plus **75% of the portion above $150,000** (computed once at closing into `guarantee_pct`).

**Maturity windows:** working capital up to 84 months, equipment up to 120 months, real estate up to 300 months. `close_loan` rejects a requested term beyond the window for the `use_of_proceeds_code`.

**Upfront guaranty fee (on the guaranteed portion):** 0% ≤ $150,000; 3.0% $150k–$700k; 3.5% > $700k. **Annual service fee** of 0.50%/yr on the outstanding guaranteed balance applies when the guaranteed portion exceeds $1,000,000; tracked monthly on the 1502.

**Eligibility (must all pass):** business qualifies as small per 13 CFR 121 size standard for its NAICS code; business type and use of proceeds are eligible under SOP Ch. 4; `credit_elsewhere_finding` = `cannot_obtain` (or `waived`).

**Form 1502 (recurring clock):** a monthly ServicingReport is due by the **15th business day of the month following the report month**. Unfiled past due is a violation surfaced by `check_compliance` and `list_deadlines`.

**Delinquency & default:** a `payment_due` obligation exists for each month; missing it rolls `delinquency_days`. Opening a default sends a demand notice; a `liquidation_action` clock follows.

**Guaranty purchase window:** once `liquidation_complete`, the Form 750 claim must be filed; SBA payment is expected within `guaranty_purchase_payment_days` (60, policy window) after a complete request — tracked as `guaranty_purchase_payment` deadline.

All obligations are computed against `DeskProfile.today` and the `business_day_calendar`.

## 6. Reference Data (10–20 entries each)

**size_standards** (NAICS → standard): `236220 236220 (NAICS) 1250 employees`; `311420 / 750 employees`; `339910 / 500 employees`; `423420 / industrial equipment / 250 employees`; `445110 / 60 employees`; `451110 / 40 employees`; `517312 / 1,500 employees`; `541511 / 150 employees`; `561320 / 75 employees`; `713940 / 15 employees`; `721110 / 8 employees`; `722511 / 8 employees`.

**business_types**: `corporation`, `s_corp`, `llc`, `partnership`, `sole_proprietorship`, `limited_partnership`, `nonprofit`, `tribal_entity`.

**ineligible_business_types** (SOP Ch.4): `speculation`, `gambling`, `lending`, `passive_investment`, `pyramid_scheme`, `life_coaching_only`, `religious_teaching`, `political_activity`, `government_contract_facade`, `illegal_activity`.

**use_of_proceeds_codes**: `working_capital`, `equipment`, `real_estate_acquisition`, `real_estate_construction`, `refinance`, `acquisition_of_concern`, `inventory`, `fixtures_furnishings`.

**interest_cap_rules**: `{ min_amount: 25000, short_term_months: 84, short_cap_spread: 225_bps, long_cap_spread: 275_bps }`.

**guarantee_schedule**: `{ up_to: 150000, guarantee_pct: 0.85 }`, `{ above: 150000, guarantee_pct: 0.75 }`.

**guaranty_fee_schedule**: `{ to: 150000, fee_pct: 0.0 }`, `{ 150000–700000: 3.0 }`, `{ 700000–1000000: 3.5 }`, `{ >1000000: 3.5 }`.

**maturity_windows**: `working_capital: 84`, `equipment: 120`, `real_estate_acquisition: 300`, `real_estate_construction: 300`.

**default_reasons**: `payment_default`, `bankruptcy`, `fraud`, `abandonment`, `death_of_principal`, `other`.

**loan_statuses**: `closed`, `disbursed`, `servicing`, `default`, `liquidation`, `guaranty_purchase_requested`, `guaranty_paid`, `paid_in_full`, `charged_off`.

**application_statuses**: `draft`, `eligibility_under_review`, `approved_internally`, `submitted_to_sba`, `sba_authorized`, `declined`, `withdrawn`.

## 7. Response Examples

Conventions: amounts in USD, timestamps ISO-8601, percentages as numbers (e.g. `guarantee_pct: 0.78`), following the SBA lender-portal data field naming.

**Success — `close_loan`** (pricing/guaranty math applied):
```json
{
  "loan_id": "loan-7a-000178",
  "application_id": "app-7a-000214",
  "business_id": "biz-000091",
  "principal_usd": 500000.00,
  "interest_rate_pct": 10.75,
  "interest_type": "variable",
  "maturity_date": "2038-06-01",
  "payment_amount_usd": 4785.31,
  "guarantee_pct": 0.78,
  "guaranteed_balance": 390000.00,
  "unguaranteed_balance": 110000.00,
  "upfront_guaranty_fee_usd": 13650.00,
  "annual_service_fee_pct": 0.50,
  "service_fee_applicable": false,
  "status": "closed",
  "closing_date": "2028-06-01",
  "next_payment_due_date": "2028-07-01"
}
```

**List envelope — `list_servicing_reports`** (pagination):
```json
{
  "object": "list",
  "data": [
    {
      "report_id": "srv-1502-2028-05-000178",
      "loan_id": "loan-7a-000178",
      "report_month": "2028-05",
      "guaranteed_balance_outstanding": 384210.42,
      "borrower_payments_received": 4785.31,
      "new_guaranty_purchases_usd": 0.00,
      "due_date": "2028-06-15",
      "filed_date": null,
      "status": "pending"
    }
  ],
  "has_more": false,
  "total_count": 1
}
```

**Success — `record_guaranty_payment`** (recovery terminal):
```json
{
  "purchase_id": "gpur-750-000003",
  "loan_id": "loan-7a-000017",
  "default_id": "def-000011",
  "purchase_request_date": "2028-03-10",
  "guaranteed_amount_claimed_usd": 128750.00,
  "sba_review_status": "paid",
  "sba_paid_amount_usd": 128750.00,
  "sba_payment_date": "2028-05-01",
  "payment_due_window_date": "2028-05-09",
  "loan_status": "guaranty_paid"
}
```

**Error envelope** (e.g. `check_eligibility` on an ineligible borrower):
```json
{
  "error": {
    "type": "eligibility_failure",
    "code": "ELIG_INELIGIBLE_BUSINESS_TYPE",
    "message": "The applicant's business type is ineligible for 7(a).",
    "application_id": "app-7a-000215",
    "failed_factors": ["business_type_eligible"],
    "detail": {
      "business_type": "passthrough_investment_holding",
      "reference": "SBA SOP 50 10, Chapter 4"
    }
  }
}
```

## Sources relied upon (from knowledge, no links)
SBA **SOP 50 10** (7(a) program lending policies, pricing caps, guarantee percentages, guaranty fees, eligibility Chapter 4); **13 CFR Part 121** (size standards); SBA **Forms 1919, 1920, 413, 912** (borrower/warranty application package), **Form 1502** (monthly Guaranty Purchase & Servicing Report), and **Form 750** (Request for Payment on SBA Guaranteed Loan); and the **E-Tran / SBA One** lender-portal data conventions for record/field shapes.