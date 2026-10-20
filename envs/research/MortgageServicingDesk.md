## 1. Direction

A **residential mortgage loan-servicing operations desk** for a single mortgage servicer, modelled on the **MISMO** mortgage-servicing data model and enforcing the CFPB's mortgage-servicing duties under **Regulation X (RESPA, 12 CFR Part 1024)** and **Regulation Z (12 CFR Part 1026)**. The desk owns boarded loans with escrow/impound accounts, monthly payment application, annual escrow analysis and disbursements, the hazard- and force-placed-insurance lifecycle (§1024.37), borrower error-resolution and information-request clocks (§1024.35), early-intervention and loss-mitigation workflows on delinquent loans (§§1024.39–1024.41), and itemized payoff statements — with every dated obligation computed on demand against `ServicerProfile.today`. It fills the consumer-mortgage *servicing* gap in the finance domain: **PointOfSaleLending** covers consumer *origination*, and no existing environment owns the real-property-secured *payment → escrow → disbursement → force-placed-insurance → loss-mitigation → payoff* servicing lifecycle.

## 2. Overview

The desk is the servicing arm of a mortgage servicer, Crestline Mortgage Servicing, LLC. Its central resource is the **Loan** — the mortgage note, its investor owner, current balance, amortization terms, and servicing status — with an attached **EscrowAccount** that accumulates the borrower's monthly escrow contributions and pays property tax, hazard/flood insurance, and PMI items on their due dates.

The core operating cycles are:
- **(a) payments** — borrower payments are received and applied to principal, interest, escrow, and fees, with late-fee and delinquency clocks;
- **(b) escrow** — an annual escrow analysis reconciles projected disbursements against collected funds, producing a shortage/surplus and an adjusted monthly escrow payment, and disbursements are cut from the account;
- **(c) insurance** — the servicer tracks the borrower's hazard policy and, when coverage lapses, sends the required notice and may force-place insurance only after the 45-day window, terminating and refunding once borrower coverage arrives;
- **(d) RESPA servicing** — borrower written error notices and information requests are acknowledged within 5 business days and resolved within 30 (extendable to 45);
- **(e) loss mitigation** — delinquent borrowers get early-intervention notices by the 36th day of delinquency and complete loss-mitigation applications are evaluated within 30 days;
- **(f) payoff** — payoff requests yield itemized statements good through a date.

Borrowers, tax authorities, insurers, and GSE/portfolio investors are counterparty records in state; every workflow completes self-contained.

## 3. Entities

I'll enumerate each entity with its field table. (All types, constraints, defaults, descriptions given.) — writing out fully:

### 3.1 ServicerProfile
| field | type | constraints | default | description |
|---|---|---|---|---|
| servicer_id | string | unique | seeded | Identifier of the servicing entity |
| servicer_name | string | required | "Crestline Mortgage Servicing, LLC" | Legal name |
| nmls_id | string | required | seeded | NMLS identifier |
| investors | array | seeded | 3 items | Investor owners (Fannie Mae, Freddie Mac, portfolio) |
| policy_windows | object | required | see §6 | The statutory/desk windows driving all derivations |
| today | date | required | simulated | Current-date anchor of the environment |
| business_day_calendar | array | optional | seeded | For RESPA business-day computations |

### 3.2 Loan
| field | type | constraints | description |
|---|---|---|---|
| loan_number | string | 10 digits, unique | Servicing loan number |
| investor_id | string | ref investors | Investor |
| investor_type | enum | conventional/fha/va/usda/portfolio | Product channel |
| lien_type | enum | first/second | Lien position |
| amortization_type | enum | fixed/adjustable | Amortization |
| note_rate_pct | decimal | 0<rate | Contract rate |
| original_principal | decimal | >0 | Original UPB |
| current_principal | decimal | ≥0 | Remaining UPB |
| original_term_months | int | 120–480 | Term |
| remaining_term_months | int | ≥0 | |
| origination_date | date | ≤ first_payment_date | |
| first_payment_date | date | | |
| maturity_date | date | origination+term | |
| scheduled_pi | decimal | >0 | Monthly P+I |
| escrow_account_id | string | | Link to escrow |
| borrower | object | | name, ssn_masked, phone, email, property_address |
| loan_status | enum | see ref data | Current / delinquent_30/60/90/120 / forbearance / modified / paid_in_full / in_foreclosure |
| delinquency_days | int | ≥0 | days past due (derived) |
| next_due_date | date | | |
| last_payment_date | date | | |
| last_payment_amount | decimal | | |
| pmi_active | bool | | PMI in force |
| pmi_cancel_requested | bool | | |
| hazard_insurance_current | bool | | Policy in good standing |
| hazard_policy_id | string | | current borrower policy |
| force_placed_open | bool | | active force-placed policy |
| late_fee_amount | decimal | | scheduled late fee |
| unapplied_funds | decimal | | payments not applied |
| status | enum | active/paid_off/service_release | |

### 3.3 Payment
| field | type | description |
|---|---|---|
| payment_id | string (unique) | |
| loan_number | string | |
| received_date | date | date received |
| received_by | enum | mail/ach/wire/lockbox |
| amount_received | decimal | |
| application_date | date | date applied to account |
| applied_amount | decimal | |
| principal | decimal | |
| interest | decimal | |
| escrow | decimal | |
| fees_applied | decimal | |
| late_fee_charged | decimal | |
| unapplied_balance | decimal | |
| payment_period | YYYY-MM | period applied to |
| payoff_flag | bool | |
| status | enum | received/applied/returned/unapplied |
| remaining_principal_after | decimal | |

### 3.4 EscrowAccount
| field | type | description |
|---|---|---|
| escrow_account_id | string (unique) | |
| loan_number | string | |
| escrow_balance | decimal | current balance |
| computation_year_start | date | |
| computation_year_end | date | |
| next_analysis_date | date | |
| cushion | decimal | current cushion |
| target_cushion | decimal | = 1/6 of projected annual disbursements (cap) |
| monthly_escrow_payment | decimal | |
| current_shortage | decimal | |
| current_surplus | decimal | |
| last_annual_statement_date | date | within 30 days of year-end (§1024.17) |
| escrow_items | array | list of EscrowItem |
| latest_analysis_id | string | |

### 3.5 EscrowItem
| field | type | description |
|---|---|---|
| escrow_item_id | string | |
| item_type | enum | property_tax/hazard_insurance/flood_insurance/pmi/hoa/other |
| annual_amount | decimal | |
| due_date | date | |
| paid_amount | decimal | |
| last_paid_date | date | |
| payee | string | |
| account_no | string | payer account |
| status | enum | pending/disbursed/overdue |

### 3.6 EscrowDisbursement
| field | type | description |
|---|---|---|
| disbursement_id | string | |
| loan_number | string | |
| escrow_item_id | string | |
| disbursement_date | date | |
| amount | decimal | |
| payee | string | |
| reference_no | string | check/ACH ref |
| status | enum | prepared/disbursed/failed/re-issued |

### 3.7 EscrowAnalysis
| field | type | description |
|---|---|---|
| analysis_id | string | |
| loan_number | string | |
| computation_year_start/end | date/date | |
| analysis_date | date | |
| projected_annual_disbursements | decimal | |
| total_contributions_collected | decimal | |
| cushion_cap | decimal | ≤ 1/6 of projected annual |
| projected_balance | decimal | |
| surplus | decimal | ≥ $50 refundable / <$50 auto-refund (§1024.17) |
| shortage | decimal | |
| shortage_repayment_months | int | default 12 |
| adjusted_monthly_escrow_payment | decimal | |
| prior_monthly_escrow_payment | decimal | |
| annual_statement_due_date | date | year_end + 30 days |
| status | enum | draft/analysis_complete/statement_issued |

### 3.8 HazardPolicy
| field | type | description |
|---|---|---|
| hazard_policy_id | string | |
| loan_number | string | |
| carrier | string | |
| policy_number | string | |
| coverage_amount | decimal | |
| effective_date | date | |
| expiration_date | date | |
| evidence_received_date | date | |
| evidence_valid | bool | |
| premium_escrow | bool | |
| force_placed | bool | |
| status | enum | active/expired/cancelled/terminated |

### 3.9 ForcePlacedInsurance
| field | type | description |
|---|---|---|
| fp_id | string | |
| loan_number | string | |
| hazard_policy_id | string | |
| coverage_lapse_date | date | |
| notice_sent_date | date | |
| notice_tracking_no | string | |
| force_place_eligible_date | date | notice_sent + 45 days |
| force_placed_date | date | |
| carrier | string | |
| annual_premium | decimal | |
| policy_effective_date | date | |
| policy_expiration_date | date | |
| borrower_policy_received_date | date | |
| termination_date | date | |
| refund_amount | decimal | force-placed premium from coverage commencement |
| status | enum | notice_pending/notice_sent/eligible_to_place/placed/terminated |

### 3.10 RESPARequest
| field | type | description |
|---|---|---|
| respa_request_id | string | |
| loan_number | string | |
| type | enum | error/resquest_for_information |
| error_category | enum | escrow_analysis/payment_application/payoff/force_placed/transfer/other |
| borrower_name | string | |
| content | string | |
| received_date | date | |
| channel | enum | mail/fax/portal |
| acknowledge_due_date | date | +5 business days |
| acknowledge_date | date | |
| response_due_date | date | +30 business days |
| extension_applied | bool | |
| extension_reason | string | limited conditions |
| response_due_date_ext | date | +45 business days |
| resolution | string | |
| resolution_date | date | |
| status | enum | open/corrected/responded/closed |

### 3.11 EarlyIntervention
| field | type | description |
|---|---|---|
| ei_notice_id | string | |
| loan_number | string | |
| first_delinquency_date | date | |
| delinquency_days | int | |
| method | enum | written/live_contact |
| notice_date | date | |
| notice_due_date | date | 36th day of delinquency |
| accomplished_by_date | date | 45th day |
| housing_counselor_referral | bool | |
| status | enum | due/issued/complied/not_complied |

### 3.12 LossMitigationApplication
| field | type | description |
|---|---|---|
| application_id | string | |
| loan_number | string | |
| received_date | date | |
| status | enum | incomplete/complete_pending_docs/complete/under_review/evaluated/withdrawn |
| completeness_date | date | |
| evaluation_due_date | date | completeness + 30 days |
| evaluation_date | date | |
| evaluation_result | enum | approved/denied/offer_made |
| hardship | string | |
| appeal_eligible | bool | |

### 3.13 LossMitigationAgreement
| field | type | description |
|---|---|---|
| agreement_id | string | |
| loan_number | string | |
| application_id | string | |
| type | enum | forbearance/loan_modification/repayment_plan/short_sale/deed_in_lieu |
| terms | object | forbearance_months / new_rate / new_term / modified_payment |
| start_date | date | |
| end_date | date | |
| status | enum | offered/accepted/active/completed/breached/terminated |
| next_payment_date | date | |

### 3.14 Payoff
| field | type | description |
|---|---|---|
| payoff_request_id | string | |
| loan_number | string | |
| request_date | date | |
| requested_by | string | |
| statement_due_date | date | request + 5 business days |
| statement_issue_date | date | |
| good_through_date | date | statement + 30 days |
| payoff_amount | decimal | itemized total |
| principal_due | decimal | |
| accrued_interest | decimal | |
| per_diem_interest | decimal | daily rate |
| escrow_balance | decimal | |
| fees_due | decimal | |
| unpaid_late_fees | decimal | |
| status | enum | requested/statement_issued/paid_off/expired |

### 3.15 Deadline
Derived inventory row (never stored): deadline_id, loan_number, category, obligation, regulation, basis_date, due_date, days_remaining, status.

### 3.16 ReferenceTable
Controlled vocabularies and statutory constants (§6).

## 4. Tools

Twenty-eight operations, each mapped to a core use case. Full parameters + return + errors per tool.

1. **get_desk_profile** — read ServicerProfile (identity, policy_windows, today). Params: none. Returns: minimal ServicerProfile. Errors: none.
2. **get_reference_data** — resolve an enum table or the statutory constants. Params: table, query, limit. Returns: rows. Errors: unknown_table.
3. **list_loans** — queue of loans by status/delinquency/investor/due. Params: loan_status, investor_type, delinquent_only, next_due_before, limit. Returns: list of Loan summaries + deadlines. Errors: none.
4. **get_loan** — full Loan aggregate with escrow, policies, payments count, open RESPA requests, delinquency. Params: loan_number. Returns: Loan (expanded). Errors: not_found.
5. **board_loan** — onboard a loan with borrower, terms, and initial escrow items. Params: loan_number, investor_type, lien_type, amortization_type, note_rate_pct, original_principal, original_term_months, origination_date, first_payment_date, scheduled_pi, borrower, escrow_items. Returns: Loan. Errors: invalid_rate, duplicate_loan, invalid_dates.
6. **record_payment** — receive a payment, apply to principal/interest/escrow/fees on the application date; recompute delinquency, catch late fees. Params: loan_number, amount_received, received_date, received_by, application_date, payment_period, payoff_flag. Returns: Payment. Errors: payment_period_mismatch, negative_amount, already_applied.
7. **get_payment** — read one Payment. Params: payment_id. Errors: not_found.
8. **list_payments** — payments by loan/period/status. Params: loan_number, payment_period, status, limit. Errors: none.
9. **compute_late_fee** — dry-run of the late fee and whether it applies (grace window). Params: loan_number, as_of. Errors: none.
10. **get_escrow_account** — read EscrowAccount with its items and disbursement history. Params: loan_number. Errors: no_escrow.
11. **run_escrow_analysis** — compute the annual analysis for the computation year and produce the shortage/surplus and adjusted monthly payment; sets the annual statement due date. Params: loan_number, computation_year_end, projected_annual_disbursements, shortage_repayment_months. Returns: EscrowAnalysis. Errors: escrow_disbursements_missing, invalid_year.
12. **record_escrow_disbursement** — cut a disbursement from the escrow account for an item (tax/insurance premium). Params: loan_number, escrow_item_id, amount, payee, disbursement_date, reference_no. Returns: EscrowDisbursement. Errors: insufficient_escrow, item_not_due.
13. **list_escrow_disbursements** — audit queue by loan/status/date. Params: loan_number, status, from_date, to_date, limit. Errors: none.
14. **record_hazard_policy** — record the borrower's hazard policy (evidence), mark hazard_insurance_current, terminate + refund any open force-placed. Params: loan_number, carrier, policy_number, coverage_amount, effective_date, expiration_date, evidence_received_date. Returns: HazardPolicy. Errors: future_lapse, invalid_coverage.
15. **initiate_force_placed** — given a lapse (no current valid policy), send the §1024.37 notice, open the force-placed record, set force_place_eligible_date = notice + 45 days. Params: loan_number, coverage_lapse_date, notice_sent_date, notice_tracking_no. Returns: ForcePlacedInsurance. Errors: coverage_in_force, notice_already_sent.
16. **place_force_placed_insurance** — place the carrier force-placed policy only on/after the eligible date. Params: fp_id, carrier, annual_premium, policy_effective_date. Returns: ForcePlacedInsurance. Errors: too_early, already_placed.
17. **list_force_placed** — inspect open force-placed records (notice_pending/notice_sent/eligible_to_place/placed). Params: loan_number, status, limit. Errors: none.
18. **log_respa_request** — record a borrower error notice or information request; set acknowledge_due_date (+5 business days) and response_due_date (+30 business days); optionally apply a §1024.35(e) extension to 45. Params: loan_number, type, error_category, content, received_date, channel, extension_applied, extension_reason. Returns: RESPARequest. Errors: invalid_type, missing_info.
19. **respond_to_respa_request** — mark acknowledged (if not done) and resolve; set resolution and resolution_date; move status to responded/closed. Params: respa_request_id, resolution, resolution_date, corrected_amount. Returns: RESPARequest. Errors: not_found, late_response_flag.
20. **list_respa_requests** — open/overdue RESPA clock queue by loan/status/due_before. Params: loan_number, status, due_before, limit. Errors: none.
21. **issue_early_intervention_notice** — generate the §1024.39 notice on a delinquent loan (written or live contact) and record the compliance that it is accomplished by the 45th day. Params: loan_number, method, notice_date. Returns: EarlyIntervention. Errors: not_delinquent, already_issued.
22. **submit_loss_mitigation_application** — record a borrower's loss-mitigation application; set status to incomplete until docs complete. Params: loan_number, received_date, hardship. Returns: LossMitigationApplication. Errors: not_in_default, duplicate.
23. **evaluate_loss_mitigation_application** — when the application is complete, evaluate within 30 days and record the result (approved/denied/offer_made). Params: application_id, evaluation_result, evaluation_date, offer. Returns: LossMitigationApplication. Errors: incomplete, overdue_flag.
24. **record_loss_mitigation_agreement** — accept the served option into a forbearance/modification/repayment agreement and return the loan to the agreed state. Params: application_id, agreement_type, terms, start_date, end_date. Returns: LossMitigationAgreement. Errors: no_offer, invalid_terms.
25. **create_payoff_request** — record the borrower's payoff request and set the 5-business-day statement deadline. Params: loan_number, requested_by, request_date. Returns: Payoff. Errors: paid_in_full.
26. **generate_payoff_statement** — produce the itemized payoff statement with principal, accrued interest, per-diem, escrow balance, fees, and the good-through date. Params: payoff_request_id, per_diem_interest, good_through_date. Returns: Payoff. Errors: not_found.
27. **list_deadlines** — derived dated-obligation inventory across the serviced portfolio. Params: loan_number, category, horizon_days, include_overdue, limit. Returns: Deadline rows. Errors: none.
28. **check_compliance** — audit sweep recomputing every clock and returning violations/warnings with their Reg X/Reg Z citations and consequences. Params: loan_number, horizon_days. Returns: compliance_report. Errors: none.

**Excluded as redundant/peripheral source operations** (kept out of scope): the full TILA–RESPA *origination* disclosure flow (early Truth-in-Lending/Good-faith Estimate closing disclosures), duplicate GET-only field getters folded into `get_loan`, the bulk periodic-statement print run (a single scheduled monthly statement is implied by `next_due_date`), GSE investor reporting batches to Fannie/Freddie, and the complete state foreclosure/property-disposition process (the desk enforces only the pre-foreclosure 120-day gate).

## 5. State & Rules

### 5.1 Payment application & delinquency
- A payment received by 5 pm on a business day is applied as of that day; otherwise the next business day (12 CFR §1024.34(b)).
- Payments are applied to fees, then interest, then escrow, then principal (servicer policy per §1024.34); any excess is unapplied_funds.
- A late fee may be charged only if the periodic payment is not received by the note's contractual grace date; charging before that is prohibited (§1024.34(a)).
- `delinquency_days` = days from the last fully-paid due date that the borrower is past due; if > 30/60/90/120 the loan moves to `delinquent_30/60/90/120_plus`.
- First-filing gate: the servicer may not make the first foreclosure notice/filing until the loan is **more than 120 days delinquent** (12 CFR §1026.41).

### 5.2 Escrow (§1024.17)
- Within **30 days** of the end of the escrow computation year the servicer must deliver the annual escrow statement and analysis.
- The account may not hold more than the projected annual disbursements minus a cushion not exceeding **1/6 of the projected annual disbursements** (2-months cushion cap).
- **Surplus ≥ $50** is returned or applied per the borrower's request; **surplus < $50** must be returned to the borrower.
- A **shortage** may be repaid over 12 months (or as agreed) by adjusting the monthly escrow payment; the adjusted payment feeds `run_escrow_analysis`.

### 5.3 Force-placed insurance (§1024.37)
- If the servicer has a reasonable basis to believe hazard coverage has lapsed, it must send a written notice stating that coverage is required, that the borrower may obtain their own policy, and that force-placed may be charged if not.
- The servicer **may not charge for force-placed** unless it has not received evidence of continuous coverage by the **45th day after** the notice (unless the lapse earlier; here `force_place_eligible_date = notice_sent_date + 45 days`).
- When the borrower provides valid coverage, the servicer must terminate the force-placed policy and refund all force-placed premiums paid from the date coverage existed.

### 5.4 RESPA error resolution & information requests (§1024.35)
- Borrowers may submit written error notices and information requests; the servicer must **acknowledge within 5 business days** and, unless corrected within 5 business days, **investigate and respond within 30 business days**.
- The 30-day window may be extended to **45 business days** only under limited conditions (impacted by force majeure/natural disaster, pending public-record documents, etc.).
- The servicer must correct errors, make the borrower's account whole, and provide a written explanation.

### 5.5 Early intervention & loss mitigation (§§1024.39–1024.41)
- On a loan more than **36 days** delinquent, the servicer must provide a written notice (loss-mitigation, housing counselor info) **no later than the 36th day** of delinquency, or establish live contact by the 36th day; must be accomplished by the **45th day**.
- Once a borrower submits a complete loss-mitigation application (received more than 37 days before a foreclosure sale), the servicer must **evaluate within 30 days** and give written notice of the decision within 30 days.
- If denied, the servicer must state the reason; a borrower may re-apply if circumstances change; an appeal right may be offered by the investor.

### 5.6 Payoff statements
- Within the desk's window (**5 business days**) of a payoff request the servicer must provide an itemized payoff statement good through a stated date (commonly **30 days** after the statement date).

### 5.7 Temporal model
- All due dates/late flags derive from `ServicerProfile.today` and the `policy_windows`; nothing is stored as a hard deadline. `list_deadlines` and `check_compliance` are pure derivations.
- Business-day offsets (RESPA acknowledge/response, payoff) use the seeded business-day calendar.

## 6. Reference Data
Shipped lookup tables (10–20 entries each) and statutory constants:

**deadline_rules** (windows): payoff_statement_days=5, payoff_good_through_days=30, escrow_statement_days=30, escrow_cushion_months=2, force_placed_notice_days=45, early_intervention_day=36, early_intervention_deadline_day=45, loss_mitigation_eval_days=30, respa_acknowledge_biz_days=5, respa_response_biz_days=30, respa_response_ext_biz_days=45, foreclosure_120_day_gate=120, late_fee_grace_days, good_grace.

**loan_statuses**: current, delinquent_30, delinquent_60, delinquent_90, delinquent_120_plus, forbearance, modified, suspended, paid_in_full, in_foreclosure.

**investor_types**: conventional, fha, va, usda, portfolio.

**amortization_types**: fixed, adjustable.

**lien_types**: first, second.

**payment_methods**: mail, ach, wire, lockbox.

**payment_statuses**: received, applied, returned, unapplied.

**escrow_item_types**: property_tax, hazard_insurance, flood_insurance, pmi, hoa, other.

**escrow_statuses**: active, analysis_due, statement_issued, closed.

**disbursement_statuses**: prepared, disbursed, failed, re_issued.

**hazard_policy_statuses**: active, expired, cancelled, terminated.

**force_placed_statuses**: notice_pending, notice_sent, eligible_to_place, placed, terminated.

**respa_request_types**: error, request_for_information.

**respa_error_categories**: escrow_analysis, payment_application, payoff_statement, force_placed_insurance, servicing_transfer, other.

**respa_statuses**: open, acknowledged, corrected, responded, closed.

**loss_mitigation_application_statuses**: incomplete, complete_pending_docs, complete, under_review, evaluated, withdrawn.

**loss_mitigation_agreement_types**: forbearance, loan_modification, repayment_plan, short_sale, deed_in_lieu.

**payoff_statuses**: requested, statement_issued, paid_off, expired.

**deadline_categories** (for list_deadlines): payment_due, late_fee, escrow_statement, escrow_disbursement_due, force_placed_eligible, respa_response, respa_acknowledge, early_intervention, loss_mitigation_eval, payoff_statement, foreclosure_gate.

## 7. Response Examples
Bodies in the API's own conventions (a modern mortgage-servicing JSON API on the MISMO object model; dates YYYY-MM-DD, money in dollars to cents, loan_number 10 digits).

**Success — record_payment**
```json
{
  "payment_id": "pymt-00084721",
  "loan_number": "1000234567",
  "received_date": "2026-02-03",
  "received_by": "mail",
  "amount_received": 1892.45,
  "application_date": "2026-02-03",
  "applied_amount": 1892.45,
  "principal": 512.18,
  "interest": 1037.94,
  "escrow": 342.33,
  "fees_applied": 0.00,
  "late_fee_charged": 0.00,
  "unapplied_balance": 0.00,
  "payment_period": "2026-02-01",
  "payoff_flag": false,
  "status": "applied",
  "remaining_principal_after": 244812.60,
  "delinquency_status_after": "CURRENT",
  "next_due_date": "2026-03-01"
}
```

**List envelope — run_escrow_analysis / list_escrow_disbursements**
```json
{
  "object": "list",
  "loan_number": "1000234567",
  "has_more": false,
  "total_count": 3,
  "data": [
    {
      "disbursement_id": "disp-00021001",
      "loan_number": "1000234567",
      "escrow_item_id": "ei-ptx-88",
      "item_type": "property_tax",
      "disbursement_date": "2026-01-15",
      "amount": 1788.40,
      "payee": "Hillsborough County Tax Collector",
      "reference_no": "ACH-991204",
      "status": "disbursed"
    }
  ]
}
```

**Success — generate_payoff_statement**
```json
{
  "payoff_request_id": "po-0003312",
  "loan_number": "1000234567",
  "request_date": "2026-03-04",
  "requested_by": "Borrower",
  "statement_due_date": "2026-03-11",
  "statement_issue_date": "2026-03-05",
  "good_through_date": "2026-04-04",
  "payoff_amount": 245810.22,
  "principal_due": 244812.60,
  "accrued_interest": 895.42,
  "per_diem_interest": 34.43,
  "escrow_balance": 92.20,
  "fees_due": 0.00,
  "unpaid_late_fees": 0.00,
  "status": "statement_issued"
}
```

**RESPA request after log_respa_request**
```json
{
  "respa_request_id": "rq-0001132",
  "loan_number": "1000234567",
  "type": "error",
  "error_category": "escrow_analysis",
  "borrower_name": "Jordan A. Reyes",
  "content": "My escrow balance/cushion seems wrong.",
  "received_date": "2026-02-10",
  "channel": "mail",
  "acknowledge_due_date": "2026-02-17",
  "acknowledge_date": "2026-02-13",
  "response_due_date": "2026-03-12",
  "extension_applied": false,
  "extension_reason": null,
  "response_due_date_ext": null,
  "resolution": "Recalculated escrow; surplus $95.40 to be refunded.",
  "resolution_date": "2026-03-06",
  "status": "responded"
}
```

**Error envelope**
```json
{
  "error": {
    "type": "invalid_payment_period",
    "code": "PAYMENT_PERIOD_MISMATCH",
    "message": "The received amount does not match the scheduled amount for the current payment period; review before applying.",
    "loan_number": "1000234567",
    "hint": "run compute_late_fee to verify grace/late-fee state"
  }
}
```

**Compliance report (check_compliance) — violations/warnings excerpt**
```json
{
  "as_of": "2026-03-05",
  "loan_number": "1000234567",
  "violations": [
    {
      "obligation": "Force-placed insurance must not be charged before the 45th day after notice",
      "regulation": "12 CFR §1024.37",
      "basis_date": "2026-02-12",
      "due_date": "2026-03-29",
      "status": "at_risk"
    }
  ],
  "warnings": [
    {
      "obligation": "RESPA response due within 30 business days of receipt",
      "regulation": "12 CFR §1024.35(e)",
      "basis_date": "2026-02-10",
      "due_date": "2026-03-12",
      "status": "open"
    }
  ]
}
```

**Statutory/policy-window source (named, no links):** CFPB Regulation X (RESPA) 12 CFR Part 1024 §§1024.17, 1024.34–1024.41; CFPB Regulation Z 12 CFR Part 1026 §1026.36 (servicing) and §1026.41 (foreclosure protections / periodic statements); the Fannie Mae Single-Family Selling & Servicing Guide and Freddie Mac Single-Family Seller/Servicer Guide (investor servicing, escrow, delinquency, loss-mitigation handbook); the MISMO Mortgage Servicing data model (Loan, LoanState, EscrowAccount, EscrowItem, parties, losses, payoff) for entity and field conventions; and the American Escrow Association / state escrow-statute norms for the disbursement schedule.