# PayrollRunSettlementDesk — a US multi-state payroll pay-run & tax-deposit settlement desk

## 1. Direction

**Environment:** `PayrollRunSettlementDesk` (domain: business) — the pay-run and payroll-tax settlement desk of a payroll service bureau / employer-of-record operator, for one client employer with worksites in several states.

**Gap filled:** the catalogue's HR system of record (`HRRecords`) explicitly owns employee identity, manager and team placement "and never owns access requests, approval decisions or account grants" — it has no counterparty for pay. Payroll is the system that *consumes* `employee_id`/`manager_id` and owns everything HR does not: compensation rates, W-4 withholding elections, gross-to-net settlement, ACH funding, employment-tax deposits and quarterly/annual filings. No existing environment owns money movement against a wage liability, so the whole class of "dated settlement obligations owed to a regulator or a bank" (semiweekly deposit, next-day $100,000 rule, 941/940/W-2 calendar, CCPA garnishment caps, NACHA funding file) is uncovered.

## 2. Overview

The desk settles wages for one client company and then settles the employer's resulting statutory obligations. Three ledgers run in parallel:

* **Worker pay ledger** — employees (projected from `HRRecords` by `employee_id`), effective-dated compensations, bank accounts, federal/state withholding elections taken from Forms W-4 and state equivalents, recurring deductions and court-ordered garnishments; per-run earnings (hours, overtime, PTO, bonus, tips).
* **Pay-run ledger** — a `PayRun` opened from a `PaySchedule`/`PayPeriod`, filled with earnings, calculated into a gross-to-net result (employee taxes, employer taxes, deductions, employer cost), approved, then funded: the desk produces the NACHA funding debit (CCD) and the employee net-pay credits (PPD) and the run becomes processed and unmodifiable. Off-cycle runs handle corrections, bonuses and final termination pay; the recovery path is void-and-re-run.
* **Settlement ledger** — derivative `TaxLiability` rows per jurisdiction (federal 941, federal FUTA, each state's withholding/SUI/SDI, local EIT), each with a due date derived from the depositor schedule (monthly, semiweekly, next-day), plus `TaxFiling` rows (941 + Schedule B, 940, state UI quarterly, state withholding quarterly, W-2/W-3, 1099-NEC) with their own calendar.

Everything is driven by two clocks: the **debit cutoff** on the pay run (`payroll_deadline` — miss it and the check date moves and the run is late) and the **deposit/filing calendar** derived from the depositor schedule and the statutory lookback period.

## 3. Entities

### 3.1 Company (client employer)
The account seed: everything derived downstream (depositor schedule, funding account, deadline math) reads from it.
*(Source: Gusto Embedded company-object fields — `company_uuid` in payroll examples, `docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-payrolls`; EFTPS/electronic-deposit requirement — `irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| company_uuid | string | system-assigned UUID | Employer key carried on every resource. |
| legal_name | string | required | Registered employer name. |
| ein | string | `^\d{2}-\d{7}$` | Employer Identification Number; required to file or pay electronically. |
| entity_type | enum | `sole_prop, partnership, s_corp, c_corp, llc, non_profit` | Drives 941 vs 944 eligibility. |
| filing_address | object | required | City/state/ZIP used on 941/940/W-3. |
| primary_state | string | 2-letter code | State of legal domicile. |
| depositor_schedule | enum | `monthly, semiweekly`; read-only | Derived from the lookback period; drives every deposit deadline. |
| depositor_schedule_effective_year | integer | read-only | Year the schedule was set. |
| futa_rate_effective | float | default `0.006` | FUTA rate after the 5.4% credit; higher in credit-reduction states (`Form 940 Schedule A`). |
| funding_account | object | `{bank_name, routing_number, account_number_masked, account_type, verified_at}` | The account debited for each funded run. |
| payment_speed | enum | `four_day, two_day, fast_ach, same_day` | Selects the debit cutoff offset for the check date. |
| third_party_designee | object \| null | `{name, ein, pin, eftps_enrolled}` | Reporting agent / 8655 designee used for EFTPS deposits. |
| policy_windows | dict | see §6.6 | Named windows every derived deadline reads. |
| today | string | `YYYY-MM-DD` | Simulated current date; basis of every `days_remaining`. |

### 3.2 WorkLocation / StateRegistration
One row per state (and local taxing authority) in which employees work; gates SUI/SDI/local withholding.
*(Source: 2026 SUI taxable-wage-base and rate compilations — `paycom.com/resources/blog/suta-taxes-heres-what-you-need-to-know/`, `taxnews.ey.com/news/2026-1640-...`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| location_id | string | system-assigned | Location key. |
| state | string | 2-letter code | Where the work is performed (not residence). |
| city, postal_code | string | optional | Used for local tax assignment (e.g. OH school district, PA EIT PSD code). |
| sui_account_number | string \| null | required before wages are paid in-state | State unemployment account. |
| sui_rate_effective | float | e.g. `0.0326` for TX 2026 | Experience-rated employer rate. |
| sui_wage_base | float | e.g. `9000` for TX/OH/MO 2026; `78000` for WA 2026 | Per-employee wage cap for SUI. |
| sdi_employee_rate | float \| null | e.g. `0.0825` NJ 2026, `0.07` PA 2026, `0.5` AK 2026 | Employee-paid disability/UC rate if any. |
| local_tax_code | string \| null | optional | Local EIT/occupational privilege tax code. |
| reciprocity_state | string \| null | 2-letter code | State whose resident certificate exempts the employee. |

### 3.3 Employee (payroll projection)
References `HRRecords.employee_id`; owns only payroll attributes.
*(Source: Gusto employee/payroll-entity linkage and `off_cycle`/`final_termination_payroll` semantics — `docs.gusto.com`; HR projection fields — `HRRecords` sketch.)*

| field | type | constraints / default | description |
|---|---|---|---|
| employee_uuid | string | system-assigned | Payroll-side key. |
| employee_id | string | `^[0-9]{4,9}$`, required | The authoritative id handed over by `HRRecords.get_employee_handoff`. |
| first_name, last_name | string | required | Legal name for W-2. |
| ssn_last_four | string | `^\d{4}$` | Masked SSN; full SSN never exposed by these tools. |
| work_location_id | string | FK WorkLocation | Determines work state, SUI, SDI, local tax. |
| residence_state | string | 2-letter code | State withholding may follow residence with reciprocity. |
| flsa_status | enum | `exempt, non_exempt` | Non-exempt requires overtime handling. |
| pay_type | enum | `hourly, salary` | Selects hours-based vs rate-based calculation. |
| pay_group | string | default `default` | Employees sharing a pay schedule. |
| hire_date | string | `YYYY-MM-DD` | First day for proration. |
| termination_date | string \| null | null while active | Triggers final termination payroll. |
| status | enum | `active, terminated`; read-only here | Payroll-side status mirrored from HR. |
| payment_method | enum | `direct_deposit, check`; default `direct_deposit` | Net-pay disbursement. |

### 3.4 Compensation
*(Source: Gusto compensation semantics with effective dates and `flsa_status`; off-cycle withholding basis — `docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-payrolls`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| compensation_uuid | string | system-assigned | — |
| employee_uuid | string | FK Employee, required | — |
| rate | string | decimal string, ≥ 0 | Amount (hourly rate or per-period/annual amount). |
| rate_type | enum | `hourly, annual, per_pay_period` | Interpretation of `rate`. |
| payment_unit | enum | `Hour, Year, Week, Month, Pay period` | Unit used by the calculator. |
| effective_date | string | `YYYY-MM-DD`, defaults to hire_date | Rate in force on the pay-period end date wins. |
| flsa_status | enum | `exempt, non_exempt` | Must agree with the Employee row. |
| change_reason | enum | `hire, promotion, merit, market_adjustment, correction` | Audit label. |

### 3.5 BankAccount (employee direct deposit)
*(Source: PPD credit entry fields — account number, Receiving DFI, individual name, amount, trace number — `achdevguide.nacha.org/ach-file-details`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| bank_account_uuid | string | system-assigned | — |
| employee_uuid | string | FK Employee, required | — |
| routing_number | string | 9 digits, ABA check digit valid | Sent as Receiving DFI (8) + check digit (1). |
| account_number_masked | string | last 4 shown | Full account; masked in reads. |
| account_type | enum | `checking, savings` | Selects NACHA transaction code (22/32 credits). |
| allocation_type | enum | `amount, percent, remainder`; default `remainder` | Enables split deposits. |
| allocation_value | string | required unless `remainder` | Amount or percent. |
| priority | integer | 1–10, unique per employee | Order of split deposit. |
| payout_status | enum | `active, needs_verification`; default `needs_verification` | Blocks funding until verified. |

### 3.6 FederalTaxElection (2026-or-later Form W-4)
Field names and semantics come straight from Publication 15-T's Form W-4 steps.
*(Source: `irs.gov/publications/p15t` — Steps 1–5, Step 2 checkbox, Step 3 annual credit amount, Step 4(a)/(b) annual wage adjustments, Step 4(c) per-pay-period extra withholding, 2026 "Exempt" checkbox, nonresident-alien status field.)*

| field | type | constraints / default | description |
|---|---|---|---|
| w4_version | enum | `2020_or_later, 2019_or_earlier`; default `2020_or_later` | Older forms require the computational bridge. |
| filing_status | enum | `single_or_mfs, married_filing_jointly, head_of_household` | Step 1(c). Missing W-4 is treated as `single_or_mfs` with no other entries. |
| step2_checkbox | boolean | default false | Multiple-jobs checkbox → uses the "Step 2 checkbox" withholding column. |
| step3_dependents_amount | string | decimal string, default `0.00` | Annual reduction for credits/dependents. |
| step4a_other_income | string | decimal string, default `0.00` | Annual wage increase. |
| step4b_deductions | string | decimal string, default `0.00` | Annual wage decrease. |
| step4c_extra_withholding | string | decimal string, default `0.00` | Per-pay-period addition. |
| exempt | boolean | default false; 2026 checkbox below Step 4(c) | No income-tax withholding except certain supplemental wages. |
| nonresident_alien | boolean | default false | Adds the published per-period wage adjustment (Table 1/2). |
| lock_in_letter | boolean | default false | IRS-mandated filing status/allowance caps. |
| effective_date | string | `YYYY-MM-DD` | Date the election took effect. |

### 3.7 StateTaxElection
*(Source: state equivalents of Form W-4; state income tax is withheld at the state's supplemental rate when the fixed-rate path is chosen — Gusto `fixed_withholding_rate` field description.)*

| field | type | constraints / default | description |
|---|---|---|---|
| state | string | 2-letter code, required | Withholding state. |
| state_form | enum | `NY_IT-2104, CA_DE-4, TX_none, PA_2025_UE, WA_none, NJ_W-4, OH_IT-4, IL_W-4, …` | Filed equivalent. |
| resident_state | string | 2-letter code | Determines reciprocity eligibility. |
| filing_status / allowances | enum / integer | nullable for no-tax states | State-specific. |
| additional_withholding | string | default `0.00` | Fixed per-period addition. |
| exempt | boolean | default false | Allowed only where the state permits. |
| reciprocity_certificate_on_file | boolean | default false | Suppresses resident-state withholding. |
| effective_date | string | `YYYY-MM-DD` | — |

### 3.8 Earning (per-run line)
*(Source: Gusto payroll `totals` categories — `employee_bonuses`, `employee_commissions`, `employee_cash_tips`, `employee_paycheck_tips`, `additional_earnings`, `owners_draw`, `imputed_pay`; FLSA overtime rule restated in Pub 15-T.)*

| field | type | constraints / default | description |
|---|---|---|---|
| earning_uuid | string | system-assigned | — |
| pay_run_uuid | string | FK PayRun, required | — |
| employee_uuid | string | FK Employee, required | — |
| earning_type | string | key of `earning_types` | e.g. `regular`, `overtime`, `pto`, `bonus`, `commission`, `tips_cash`. |
| hours | float \| null | ≥ 0 | Required for hourly/hour-based types. |
| rate | string \| null | required when `hours` given | Base rate for the line. |
| multiplier | float | default `1.0`; `1.5` for overtime, `2.0` for double time | FLSA: 1.5× regular rate above 40 hours/week for non-exempt. |
| amount | string | computed `hours × rate × multiplier` | Dollar line value. |
| taxable | boolean | default true | Informational (cash tips are taxable; reimbursements are not wages). |

### 3.9 Deduction
*(Source: Gusto deduction/benefit semantics — pretax vs post-tax employee deductions, employer contributions and benefit reversal off-cycle reason — `docs.gusto.com`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| deduction_uuid | string | system-assigned | — |
| employee_uuid | string | FK Employee, required | — |
| deduction_type | string | key of `deduction_types` | e.g. `401k_pretax`, `hsa_pretax`, `medical_section125`, `union_dues_posttax`. |
| amount | string \| null | — | Fixed amount. |
| percent | float \| null | 0–1 | Percentage of gross or of `basis`. |
| basis | enum | `gross, federal_taxable, net` | What the percent applies to. |
| pretax | boolean | derived from type | Reduces federal/state/FICA bases where the type is FICA-exempt. |
| employer_contribution | string | default `0.00` | Employer-paid match; adds to employer cost, not to employee net. |
| annual_goal | string \| null | optional | e.g. HSA annual limit; stops the deduction when reached. |
| effective_date, end_date | string \| null | end_date null = open | Lifecycle. |

### 3.10 Garnishment
*(Source: 15 U.S.C. §1673(a) — 25% of disposable earnings or the amount above 30× the federal minimum wage, whichever is less — `law.cornell.edu/uscode/text/15/1673`; DOL Fact Sheet #30 — up to 50%/60% for support, `$92.50 = 25% × $370` example — `dol.gov/agencies/whd/fact-sheets/30-cppa`; 50–65% support range — `childsupport.ny.gov/employer/limitations`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| garnishment_uuid | string | system-assigned | — |
| employee_uuid | string | FK Employee, required | — |
| garnishment_type | string | key of `garnishment_types` | `child_support_ivd`, `creditor_garnishment`, `student_loan_admin`, `federal_tax_levy`, `bankruptcy_chapter13`, … |
| case_number | string | required | Court/agency docket. |
| issuing_agency / payee_name / remittance_address | string | required | Where the withheld money is remitted. |
| amount | string \| null | — | Fixed per-period withhold. |
| percent_of_disposable | float \| null | e.g. `0.25` | Percentage form. |
| cap_basis | enum | `ccpa_25_or_30x_fed_min_wage, support_50, support_55_arrears, support_60, support_65` | Cap the engine must apply. |
| arrears_amount | string | default `0.00` | Raises support cap to the arrears band. |
| total_withholding_status | enum | `active, terminated, suspended`; default `active` | Release order ends it. |

### 3.11 PaySchedule / PayPeriod
*(Source: Gusto `pay_period {start_date, end_date, pay_schedule_uuid}` and the `withholding_pay_period` enum — `Every week, Every other week, Twice per month, Monthly, Quarterly, Semiannually, Annually`.)*

| field | type | description |
|---|---|---|
| pay_schedule_uuid | string | Schedule key. |
| frequency | enum | `weekly, biweekly, semi_monthly, monthly`. |
| anchor_date | string | First pay-period start. |
| check_date_offset_days | integer | Days after period end that is payday (e.g. 5). |
| pay_group | string | Employees assigned to this schedule. |
| pay_period_id | string | Concrete period: `start_date`, `end_date`, `check_date`, `deadline_at`, `status` (`open, processing, closed`). |

### 3.12 PayRun
The aggregate root, reproducing Gusto's payroll object field-for-field where the source defines it.
*(Source: verbatim `Payroll` schema and examples in Gusto's OpenAPI for `GET /v1/companies/{company_id}/payrolls` — `docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-payrolls`; `processing_request` enum and failure bodies — `docs.gusto.com/embedded-payroll/docs/payroll-processing-request`.)*

| field | type | constraints / default | description |
|---|---|---|---|
| payroll_uuid / uuid | string | UUID, read-only | Pay run key. |
| company_uuid | string | read-only | Owning company. |
| status | enum | `draft, calculated, approved, submitted, processed, failed, voided` | Desk state machine (see §5). |
| processed | boolean | read-only | True once successfully processed; processed payrolls **cannot be updated**. |
| processed_date | string \| null | read-only | Null until processed. |
| calculated_at | string \| null (date-time) | read-only | Timestamp of the last valid calculation. |
| off_cycle | boolean | read-only | Whether this is an off-cycle run. |
| off_cycle_reason | enum \| null | Gusto enum verbatim | `Adhoc, Benefit reversal, Bonus, Correction, Dismissed employee, Hired employee, Wage correction, Tax reconciliation, Reversal, Disability insurance distribution, Transition from old pay schedule`. |
| final_termination_payroll | boolean | off-cycle only | Marks final pay at termination. |
| withholding_pay_period | enum \| null | off-cycle only | Table used for withholding on off-cycle runs. |
| skip_regular_deductions | boolean \| null | off-cycle only | Blocks regular deductions/contributions. |
| fixed_withholding_rate | boolean \| null | off-cycle only | Withhold at 22% federal supplemental rate and the state's supplemental rate. |
| pay_period | object | read-only | `{start_date, end_date, pay_schedule_uuid}`. |
| check_date | string | read-only | Date employees are paid. |
| payroll_deadline | string (date-time) | read-only | Deadline to run the payroll for on-time payment; a recalculation moves both check date and deadline. |
| payroll_status_meta | object | read-only | `{cancellable, expected_check_date, initial_check_date, expected_debit_time, payroll_late, initial_debit_cutoff_time}`. |
| payroll_late | boolean \| null | read-only | `expected_check_date > initial_check_date`. |
| totals | object | read-only | Verbatim field set in §7.1 — `company_debit, net_pay_debit, tax_debit, reimbursement_debit, child_support_debit, gross_pay, net_pay, employee_taxes, employer_taxes, benefits, employee_benefits_deductions, reimbursements, imputed_pay, check_amount, employee_bonuses, employee_commissions, employee_cash_tips, employee_paycheck_tips, additional_earnings, owners_draw, deferred_payroll_taxes, other_deductions`. |
| payroll_taxes | list | with `include=payroll_taxes` | `[{name, employer, amount}]`. |
| submission_blockers / credit_blockers | list | read-only | `{blocker_type, blocker_name, unblock_options[], selected_option, status}`; credit-blocker status enum `unresolved, pending_review, resolved, failed`, unblock types `submit_wire, submit_bank_screenshot, respond_to_high_risk_fraud_rfi, wait_for_reverse_wire`. |
| processing_request | object \| null | read-only | `{status, errors[]}` with status ∈ `calculating, calculate_success, submitting, submit_success, processing_failed`; null before any calculate/submit. |
| payment_speed_changed | object \| null | read-only | `{original_check_date, current_check_date, original_debit_date, current_debit_date, reason}`. |
| created_at | string (date-time) | read-only | — |

### 3.13 Payslip (employee compensation within a run)
*(Source: Gusto employee-compensation aggregation as reflected in `totals` and the net-pay guard; W-2 box mapping — `irs.gov/forms-pubs/about-form-w-2` and Form W-2 `irs.gov/pub/irs-pdf/fw2.pdf`.)*

| field | type | description |
|---|---|---|
| payslip_uuid | string | — |
| pay_run_uuid / employee_uuid | string | Owners. |
| hours / overtime_hours / pto_hours | float | Time components. |
| gross_pay, net_pay | string | Money totals as decimal strings. |
| employee_taxes | list | `[{name, jurisdiction, amount}]` — federal income tax, social security, Medicare, additional Medicare, state income tax, state disability, local EIT. |
| employer_taxes | list | Social security, Medicare, FUTA, state SUI, state SDI/paid-leave, local. |
| deductions | list | `[{deduction_type, employee_amount, employer_amount, pretax}]`. |
| garnishments | list | `[{garnishment_uuid, amount, remitted_to, cap_applied}]`. |
| reimbursements / imputed_pay | string | Non-taxable reimbursement and taxable imputed income. |
| check_amount | string | Net pay issued by check when `payment_method = check`. |
| ytd | object | W-2-aligned YTD: `box1_wages`, `box2_fed_income_tax`, `box3_ss_wages`, `box4_ss_tax`, `box5_medicare_wages`, `box6_medicare_tax`, plus `additional_medicare_wages` for the 0.9% tracking. |

### 3.14 TaxLiability, TaxDeposit, TaxFiling
*(Sources: two deposit schedules and the $100,000 next-day rule, monthly = 15th of following month, semiweekly = Wed→Wed / Sat–Tue→Fri, FUTA $500 quarterly threshold — `irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates`; 941 quarterly due dates + 10 extra days when taxes were deposited timely, 940 annual with the same 10-day rule, W-2/1099-NEC by Jan 31 — same IRS page; Schedule B for semiweekly depositors vs monthly liability on the return — `irs.gov/instructions/i941`.)*

**TaxLiability:** `liability_id`, `jurisdiction` (`federal_941`, `federal_futa`, `state_<XX>_withholding`, `state_<XX>_sui`, `state_<XX>_sdi`, `local_<code>`), `tax_type` (`federal_income_tax`, `social_security`, `medicare`, `additional_medicare`, `futa`, `state_income_tax`, `sui`, `sdi`, `local_eit`), `period_start`, `period_end`, `payment_date` (the pay date that starts the deposit clock), `amount`, `depositor_schedule`, `due_date`, `status` (`accrued, scheduled, deposited, filed, overdue`), `day_accumulated_total` (for the next-day rule).

**TaxDeposit:** `deposit_id`, `liability_ids[]`, `jurisdiction`, `amount`, `method` (`eftps, state_ach, same_day_wire`; federal deposits must be electronic), `tax_period_end`, `ein`, `scheduled_date`, `settled_date`, `confirmation_number`, `status` (`scheduled, submitted, settled, returned`).

**TaxFiling:** `filing_id`, `form_type`, `jurisdiction`, `tax_year`, `period` (quarter or year), `due_date`, `extended_due_date` (the +10-day timely-deposit date), `status` (`open, ready, filed, amended, overdue`), `total_tax_liability`, `total_deposits`, `balance_due`, `filed_at`, `confirmation_number`, `attachments[]` (e.g. `schedule_b` for semiweekly depositors).

### 3.15 FundingFile (NACHA)
*(Source: fixed-width record layouts, SEC codes PPD/CCD, file header/control, batch header/control, entry-detail, addenda — `achdevguide.nacha.org/ach-file-details`.)*

| field | type | description |
|---|---|---|
| funding_file_id | string | — |
| pay_run_uuid | string | Run the file settles. |
| file_creation_date / file_creation_time | string | `YYMMDD` / `HHMM`. |
| immediate_destination | string | 9-digit routing of the institution receiving the file (the employer's ODFI), blank-prefixed. |
| immediate_origin | string | 9-digit routing/company id of the originator. |
| file_id_modifier | string | `A–Z, 0–9`; unique per processing day for duplicate-file detection. |
| batches[] | list | Each: `service_class_code` (220 credits-only, 225 debits-only, 200 mixed), `company_name`, `company_identification`, `sec_code` (`PPD` for employee net-pay credits, `CCD` for the employer funding debit), `company_entry_description` (`PAYROLL`), `effective_entry_date`, `originating_dfi_identification`, `batch_number`, `entries[]`, `batch_control{entry_addenda_count, entry_hash, total_debit, total_credit}`. |
| entries[] | list | `{transaction_code (22 credit checking / 27 debit checking / 32 credit savings / 37 debit savings / 23,28 prenote / 24,29 zero-dollar), receiving_dfi_identification, check_digit, dfi_account_number, amount, identification_number, receiving_name, addenda_indicator, trace_number}`. |
| file_control | object | `{batch_count, block_count, entry_addenda_count, entry_hash, total_debit_entry_amount, total_credit_entry_amount}`. |

### 3.16 PayrollDeadline (derived, never stored)
Same shape and discipline as the catalogue's other deadline inventories: `deadline_id`, `category`, `entity_ref` (payrun_/liab_/filing_/emp_), `obligation`, `basis_field`, `basis_at`, `due_at`, `days_remaining`, `status` (`upcoming, due_soon, overdue, met, missed, waived`), `consequence`, `source`.

### 3.17 LedgerEvent (append-only) and ReferenceTable
`LedgerEvent`: `event_id`, `pay_run_uuid`, `liability_ids[]`, `type` (closed list: `pay_run.created, earnings.set, pay_run.calculated, pay_run.calculation_failed, pay_run.approved, pay_run.funded, funding_file.generated, pay_run.processed, pay_run.voided, off_cycle.created, liability.accrued, deposit.scheduled, deposit.settled, filing.filed, w2_batch.submitted`), `origin` (`desk | bureau_engine | irs_eftps | state_agency | odfi`), `created_at`, `payload_ref`.
`ReferenceTable`: `{table, total_results, items[]}` returned by `get_reference_data`.

## 4. Tools

29 tools. Each is discovery, state advance, verification, or recovery.

### Profile & reference
**1. `get_company_profile`** — precondition for every workflow.
Params: none. Behavior: read-only; returns Company including `depositor_schedule`, `policy_windows`, `today`, `futa_rate_effective`, funding account last-4. Returns: Company object. Errors: none.
*Source: Gusto company-access/company context; IRS depositor-schedule determination (`irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates`).*

**2. `get_reference_data`** — discover every valid controlled input before a write.
Params: `table` (string, default null = all), `query` (string, default null), `limit` (int, default 50). Behavior: read-only lookup over the shipped tables in §6. Returns: `{table, total_results, items[]}`. Errors: `400 UNKNOWN_TABLE` (nothing changes).

### Employee payroll setup
**3. `list_employees`** — find an employee and its `employee_uuid`; also the reconciliation read against `HRRecords`.
Params: `status` (`active|terminated`, default null), `work_location_id`, `pay_group`, `limit` (default 25), `offset` (default 0). Returns: collection envelope with `total_elements`/`page`. Errors: `400` invalid pagination.

**4. `get_employee`** — read one payroll worker with current compensation, elections, deduction and garnishment summaries before editing.
Params: `employee_uuid`. Errors: `404 employee_not_found`.

**5. `set_compensation`** — hire/promotion/correction: establish the effective-dated rate the calculator uses.
Params: `employee_uuid` (required), `rate` (string, required), `rate_type` (`hourly|annual|per_pay_period`, default `hourly`), `payment_unit` (default `Hour`), `effective_date` (default today), `flsa_status`, `change_reason` (default `hire`). Behavior: supersedes the open compensation whose `effective_date` matches and returns the new row; a rate change after a run is calculated applies only to runs whose period ends on/after the effective date. Returns `{compensation_uuid, employee_uuid, rate, effective_date, message}`. Errors: `404`, `422 invalid_rate`, `409 compensation_locked` (period already processed).

**6. `set_payment_method`** — pay-path setup; also the recovery path when a bank account must be corrected or marked unverified.
Params: `employee_uuid`, `payment_method` (`direct_deposit|check`, default `direct_deposit`), `bank_accounts` (list of `{routing_number, account_number, account_type, allocation_type, allocation_value, priority}`). Behavior: validates the ABA routing check digit; replaces the employee's split-deposit set atomically; new accounts start `needs_verification` and block funding until verified. Returns `{employee_uuid, payment_method, bank_accounts[], payout_status}`. Errors: `422 invalid_routing_number`, `422 allocation_total_exceeds_100_percent`, `409 payout_locked`.

**7. `set_federal_tax_election`** — record the Form W-4 (2026) that the withholding engine consumes.
Params: `employee_uuid`, `w4_version` (default `2020_or_later`), `filing_status` (default `single_or_mfs`), `step2_checkbox`, `step3_dependents_amount`, `step4a_other_income`, `step4b_deductions`, `step4c_extra_withholding`, `exempt`, `nonresident_alien`, `effective_date`. Behavior: with no election on file the engine withholds as single/MFS with no other entries; a 2019-or-earlier form stores the bridge inputs (allowances × $4,300 into Step 4(b), plus $8,600/$12,900 into Step 4(a)). Returns the election. Errors: `404`, `422 lock_in_letter_conflict`, `409 election_locked`.
*Source: `irs.gov/publications/p15t`.*

**8. `set_state_tax_election`** — record the state equivalent (e.g. NY IT-2104, CA DE-4) or record that the state has no income tax.
Params: `employee_uuid`, `state`, `state_form`, `resident_state`, `filing_status`, `allowances`, `additional_withholding`, `exempt`, `reciprocity_certificate_on_file`, `effective_date`. Returns the election. Errors: `404`, `422 state_not_registered` (no `StateRegistration` for that state), `422 state_has_no_income_tax`.

**9. `add_deduction`** — stand up a recurring benefit/union/charity deduction, or end one (lifecycle).
Params: `employee_uuid`, `deduction_type`, `amount`|`percent`, `basis`, `employer_contribution`, `annual_goal`, `effective_date`, `end_date`, `deduction_uuid` (to terminate an existing plan). Behavior: `pretax` and FICA-exempt status are derived from the reference table, never passed by the client; ending sets `end_date` and stops future runs while leaving past payslips intact. Returns the deduction. Errors: `404`, `422 unknown_deduction_type`, `422 percent_of_net_not_allowed`.

**10. `add_garnishment`** — register a court/agency withholding order and apply the statutory cap.
Params: `employee_uuid`, `garnishment_type`, `case_number`, `issuing_agency`, `payee_name`, `remittance_address`, `amount`\|`percent_of_disposable`, `cap_basis` (default derived from type), `arrears_amount`, `start_date`, `garnishment_uuid` (to terminate/suspend on a release order). Behavior: on each calculation the engine withholds the lesser of the order and the cap — 25% of disposable earnings or the amount above 30× the federal minimum wage for ordinary debts, and 50/55/60/65% bands for support; over-cap requests are clamped and flagged. Returns the garnishment with `cap_applied`. Errors: `404`, `422 unknown_garnishment_type`, `422 cap_basis_not_applicable`.
*Source: 15 U.S.C. §1673(a); DOL Fact Sheet #30.*

### Pay-run lifecycle (the core loop)
**11. `list_pay_schedules`** — discovery of the schedule and the next open `pay_period_id` before opening a run.
Params: `pay_group` (default null). Returns `pay_schedules[]` each with `current_period {start_date, end_date, check_date, deadline_at, status}` and `next_period`. Errors: `404 pay_group_not_found`.

**12. `create_pay_run`** — open the regular run for a pay period (the desk's main state advance).
Params: `pay_schedule_uuid` or `pay_period_start_date` (one required), `check_date` (default = period end + offset), `off_cycle` (forced false here — off-cycle has its own tool). Behavior: creates the run in `draft`, snapshots every active employee in the pay group with default earnings from compensation, and derives `payroll_deadline`, `expected_check_date`, `initial_check_date` and `initial_debit_cutoff_time`. Returns the PayRun. Errors: `409 pay_run_already_exists`, `422 period_not_closed`, `422 check_date_before_period_end`.

**13. `list_pay_runs`** — the dated inventory: find runs by status, period, check date, late flag.
Params: `processing_statuses` (`processed|unprocessed`, default `processed`), `payroll_types` (`regular|off_cycle|external`, default `regular`), `start_date`, `end_date`, `date_filter_by` (`check_date`), `include` (`taxes|payroll_status_meta|totals|risk_blockers|reversals`), `page`, `per` (default 25, max 100), `sort_order` (`asc|desc`). Returns the Payroll-List shape (§7.1). Errors: `400` invalid filter combination.
*Source: Gusto `GET /v1/companies/{company_id}/payrolls` parameters verbatim.*

**14. `get_pay_run`** — verification read: totals, blockers and the asynchronous `processing_request`.
Params: `payroll_uuid`, `include` (as above). Returns the full Payroll object including `processing_request`. Errors: `404` (Gusto Not-Found error object).

**15. `set_earnings`** — enter hours/earnings for a run: the input the calculation consumes.
Params: `payroll_uuid`, `employee_uuid`, `earnings` (list of `{earning_type, hours, rate, multiplier, amount}`), `exclude_employee` (boolean, default false), `reimbursements`. Behavior: replaces that employee's earning lines for the run; rejects overtime lines for `exempt` employees; blocks edits once the run is `processed`. Returns the employee's earning set and recomputed line total. Errors: `404`, `409 pay_run_processed` (processed payrolls cannot be updated), `422 overtime_not_applicable`.

**16. `calculate_pay_run`** — the gross-to-net advance; returns deterministic totals plus the blockers that must be cleared before funding.
Params: `payroll_uuid`. Behavior: computes employee taxes (federal income tax by the percentage method, social security up to the SSA wage base, Medicare, additional Medicare above $200,000, state/local), employer taxes (FICA match, FUTA on the first $7,000, SUI per state wage base), deductions, garnishments within caps, reimbursements and the `totals` block; writes `calculated_at`; sets the async sub-state `processing_request.status = calculating` then `calculate_success`, or `processing_failed` with the nested error body. Previews `tax_liabilities_to_accrue[]` and `deadlines_created[]`. Returns the PayRun. Errors: `409 pay_run_processed`, `422 no_earnings`, plus the asynchronous failure bodies in §7.3–7.4.

**17. `approve_pay_run`** — the desk's control gate before money moves.
Params: `payroll_uuid`, `approver_note` (default null). Behavior: allowed only from `calculated`; refuses while `submission_blockers` or `credit_blockers` are unresolved; snapshots the approved totals (a later recalculation invalidates the approval). Returns `{payroll_uuid, status: "approved", approved_totals}`. Errors: `409 not_calculated`, `409 unresolved_submission_blocker`, `409 unresolved_credit_blocker`.

**18. `fund_pay_run`** — the settlement advance: submits the run to the bureau, debits the funding account and produces the NACHA file.
Params: `payroll_uuid`, `payment_speed` (`four_day|two_day|fast_ach|same_day`, default from company), `confirm_amount` (string; must equal `totals.company_debit`). Behavior: sets `processing_request.status = submitting`; on `submit_success` sets `processed = true`, `processed_date`, generates the `FundingFile` (CCD debit of `company_debit`, PPD credits of each net pay), and accrues `TaxLiability` rows with `payment_date = check_date`. Refuses past `initial_debit_cutoff_time` unless a `payment_speed` with a later cutoff is chosen (which moves the check date and sets `payment_speed_changed` and `payroll_late`). Returns the PayRun plus `funding_file_id` and `deadlines_created[]`. Errors: `409 not_approved`, `422 amount_mismatch`, `409 debit_cutoff_passed`, `409 unverified_bank_account`, `422 funding_file_creation_failed`.
*Source: Gusto calculate/submit semantics and `payroll_status_meta.expected_debit_time` / `payroll_late`; NACHA file contract.*

**19. `get_funding_file`** — verification artifact: the fixed-width NACHA file that settled the run, so the desk can prove debit/credit totals.
Params: `payroll_uuid` or `funding_file_id`. Returns the FundingFile with control totals (batch count, block count, entry/addenda count, entry hash, total debit amount, total credit amount) and the raw 94-character records. Errors: `404 funding_file_not_found`, `409 funding_file_not_generated`.
*Source: Nacha file/control/batch record definitions — `achdevguide.nacha.org/ach-file-details`.*

**20. `void_pay_run`** — recovery: cancel a misfired run before final submission and release its accruals.
Params: `payroll_uuid`, `reason` (required free text). Behavior: allowed only while `payroll_status_meta.cancellable` is true (pre-processing), or afterwards via a reversal off-cycle run; voids the run, releases its liabilities and appends `pay_run.voided`. Returns `{payroll_uuid, status: "voided", released_liability_ids[]}`. Errors: `409 not_cancellable`, `409 already_processed` (use `create_off_cycle_pay_run` with reason `Reversal`).

**21. `create_off_cycle_pay_run`** — recovery/completion path: bonus, correction, wage correction, or the final paycheck at termination.
Params: `off_cycle_reason` (Gusto enum, required), `employee_uuids` (list), `check_date`, `withholding_pay_period` (default = the employee's regular frequency), `skip_regular_deductions` (default false), `fixed_withholding_rate` (default false), `final_termination_payroll` (default false), `earnings`. Behavior: creates an `off_cycle = true` run with its own `payroll_deadline`; when `final_termination_payroll` is true the run must satisfy the work state's final-pay deadline and all-pay rules. Returns the PayRun. Errors: `404 employee_not_found`, `422 reason_required`, `422 final_pay_deadline_exceeded`.
*Source: Gusto `off_cycle_reason` enum, `withholding_pay_period`, `skip_regular_deductions`, `fixed_withholding_rate`, `final_termination_payroll`; final-pay rules Cal. Lab. Code § 201 / § 202.*

**22. `get_payslip`** — verification and employee-facing artifact: the gross-to-net breakdown plus YTD.
Params: `payroll_uuid`, `employee_uuid`. Returns the Payslip with taxes, deductions, garnishments and the W-2-aligned `ytd` block. Errors: `404 payslip_not_found` (employee not in that run).

### Tax settlement & filings
**23. `list_tax_liabilities`** — the dated obligation inventory of money owed to agencies, per jurisdiction, with the schedule-derived due date.
Params: `jurisdiction` (default null), `status` (default `accrued`), `due_before` (default null), `include_paid` (default false). Returns liabilities with `due_date`, `days_remaining`, `rule_applied` (`monthly_15th`, `semiweekly_wed_fri`, `semiweekly_sat_tue`, `next_day_100k`, `futa_quarterly_500_threshold`). Errors: `400 invalid_filter`.

**24. `record_tax_deposit`** — settle a liability: schedule or record the electronic deposit.
Params: `liability_ids[]` (required), `method` (`eftps|state_ach|same_day_wire`, default `eftps` for federal), `scheduled_date`, `amount` (default = sum of liabilities), `confirmation_number` (default null; assigned on settlement). Behavior: refuses a federal deposit by any non-electronic method; marks liabilities `scheduled` → `deposited`; a deposit recorded after `due_date` leaves the liability `overdue` and raises a compliance flag. Returns `{deposit_id, status, jurisdiction, amount, settled_date, confirmation_number}`. Errors: `404 liability_not_found`, `409 liability_already_deposited`, `422 method_not_electronic`, `422 amount_mismatch`.
*Source: EFTPS/electronic-deposit requirement — IRS employment-tax due-dates page.*

**25. `list_tax_filings`** — the filing calendar: what return is open, its due date and the +10-day extension.
Params: `form_type` (default null), `tax_year` (default current), `period` (default null), `status` (default null). Returns filings with `due_date`, `extended_due_date`, `balance_due`, `attachments[]`. Errors: `400 invalid_filter`.

**26. `file_tax_return`** — the reporting advance: file 941 (+Schedule B when the desk is a semiweekly depositor), 940, state UI quarterly or state withholding quarterly, with attachments.
Params: `filing_id`, `form_type`, `tax_period_end` (required), `total_tax_liability` (default computed from liabilities), `total_deposits` (default from deposits), `deposit_schedule` (`monthly|semiweekly`, must equal the company's), `schedule_b` (required when `deposit_schedule = semiweekly`), `final_return` (default false), `amended` (default false). Behavior: 941 is due the last day of the month after the quarter and gains 10 extra days only when all taxes were deposited timely; a semiweekly depositor must attach Schedule B while a monthly depositor reports monthly liability on the return; a state UI return is filed against the `StateRegistration`. Returns the filing with `status: "filed"`, `filed_at`, `confirmation_number`, `balance_due`. Errors: `404 filing_not_found`, `409 filing_already_filed`, `422 schedule_b_required`, `422 deposit_schedule_mismatch`, `409 quarter_not_closed`.

**27. `submit_w2_batch`** — the annual reporting advance to SSA plus the employee furnishing obligation.
Params: `tax_year`, `form_type` (`w2_w3|1099_nec_1096`, default `w2_w3`), `employee_uuids` (default all with wages in the year), `paperless_delivery_consent` (default true). Behavior: compiles Box 1–6 and Box 12 amounts from the employees' `ytd` blocks; due to SSA and to employees by Jan 31 of the following year; refuses a batch whose YTD totals disagree with processed payslips for the year. Returns `{batch_id, tax_year, form_count, total_box1_wages, total_box2_withheld, status, due_date}`. Errors: `409 ytd_mismatch`, `409 tax_year_open`, `422 no_wages_in_year`.
*Source: W-2 filing/furnishing obligations — `irs.gov/forms-pubs/about-form-w-2`; due dates — IRS employment-tax due-dates page.*

### Compliance
**28. `list_deadlines`** — computed obligation inventory across runs, liabilities and filings against `company_profile.today`.
Params: `scope` (`desk|payroll_uuid|employee_uuid|jurisdiction`, default `desk`), `category` (default null), `horizon_days` (int, default 30), `include_overdue` (bool, default true). Returns deadlines as in §3.16. Errors: `404 scope_not_found`, `400 UNKNOWN_CATEGORY`.

**29. `check_compliance`** — the audit gate: proves pay runs, deposits and filings agree with the statutes and the bank file.
Params: `payroll_uuid` (default null = whole desk), `tax_year` (default current), `horizon_days` (default 30). Returns `violations[]` and `warnings[]`, each `{code, message, regulation_or_source, entity_ref}`. Detects at least: `PAYROLL_LATE_CHECK_DATE_MOVED`, `DEBIT_CUTOFF_PASSED_UNFUNDED`, `NET_PAY_BELOW_ZERO`, `UNRESOLVED_SUBMISSION_BLOCKER`, `UNRESOLVED_CREDIT_BLOCKER`, `NO_FEDERAL_TAX_ELECTION_ON_FILE`, `STATE_REGISTRATION_MISSING_FOR_WORK_STATE`, `SS_WAGE_BASE_EXCEEDED_BUT_WITHHELD`, `ADDITIONAL_MEDICARE_NOT_WITHHELD`, `GARNISHMENT_EXCEEDS_CCPA_CAP`, `DEPOSIT_OVERDUE`, `NEXT_DAY_DEPOSIT_REQUIRED_NOT_MADE` (≥ $100,000 accumulated on one day), `FUTA_THRESHOLD_NOT_DEPOSITED` ($500 carry-forward), `FORM_941_SCHEDULE_B_MISSING`, `FORM_941_OVERDUE`, `FORM_940_OVERDUE`, `W2_SSA_FILING_OVERDUE`, `STATE_UI_QUARTERLY_OVERDUE`, `FINAL_PAY_DEADLINE_MISSED`, `FUNDING_FILE_SEC_CODE_MISMATCH` (employee credits not PPD / funding debit not CCD), `PAYSLIP_MISSING_AFTER_PROCESSED_RUN`. Never mutates state.

**Representative source operations excluded as redundant or peripheral:** Gusto company creation/onboarding and partner-managed-company endpoints, Terms-of-Service endpoints, company bank-account CRUD (folded into `fund_pay_run`), contractor payments and 1099-only flows, benefits `company_benefits` CRUD and employee-benefit enrollment, time-tracking and holiday-pay-policy endpoints, pay-schedule CRUD, location/department CRUD, employee termination-list, signatory, report and webhook/flow endpoints, and thin getters (`GET /employees/{id}/compensations`, `GET /employees/{id}/payment_methods`, `GET /payrolls/{id}/calculations`) already covered by `get_employee`/`get_pay_run`. IRS form reproduction, EFTPS account administration and e-file transmission retries are out of scope.

## 5. State & Rules

**PayRun state machine** (every transition appended to `LedgerEvent`):

```
draft ──set_earnings──▶ draft ──calculate_pay_run──▶ calculated ──approve_pay_run──▶ approved
  │                          │ (processing_failed → recalculable)
  │                          └──set_earnings after a successful calculation clears calculated_at
  ▼
voided ◀──void_pay_run── (allowed only while payroll_status_meta.cancellable = true)
approved ──fund_pay_run──▶ submitted ──submit_success──▶ processed (immutable)
                                        └──processing_failed──▶ draft (errors returned)
```
*Guards:* a **processed** payroll cannot be updated (Gusto: "processed payrolls cannot be updated"); approval requires zero unresolved submission/credit blockers; funding before `initial_debit_cutoff_time` preserves the check date, funding after it requires a different `payment_speed`, moves the check date and sets `payroll_late = true` (`expected_check_date > initial_check_date`); a payroll is not guaranteed to be processed merely because the deadline passed.

**Calculation rules:** non-exempt employees: `1.5 ×` the regular rate above 40 hours/week, with qualified overtime compensation reported separately for the 2026 Form W-4 overtime deduction (Pub 15-T What's New). Social security 6.2% each side capped at the 2026 SSA wage base (gated by `ytd.box3_ss_wages`); Medicare 1.45% each with no cap plus 0.9% additional Medicare withholding once wages exceed $200,000. FUTA 6.0% on the first $7,000 with the 5.4% credit applied through `futa_rate_effective`. Supplemental wages (bonus, off-cycle) may be withheld at the 22% optional flat rate — which is why off-cycle runs carry `fixed_withholding_rate` and `withholding_pay_period` — and 37% is mandatory above $1,000,000 in a year. Net pay must be ≥ 0 or the run fails with the nested `net_pay` error.
*Sources: `irs.gov/publications/p15t`; `docs.gusto.com/embedded-payroll/docs/payroll-processing-request`.*

**Accrual rule:** every processed run creates `TaxLiability` rows keyed to `payment_date = check_date`, not to the period end, so deposit clocks start on payday.

**Deposit rules (temporal, must be enforced):**
* *monthly* depositor: liability for a month is due the 15th of the following month (next business day when the 15th falls on a weekend or D.C. holiday).
* *semiweekly* depositor: wages paid Wednesday–Friday → due the following Wednesday; paid Saturday–Tuesday → due the following Friday.
* *next-day rule*: if tax accumulates to $100,000 or more on any single day, the deposit is due the next business day regardless of schedule.
* *FUTA*: if the quarter's liability (plus any undeposited earlier amount) is ≥ $500, deposit by the last day of the month after quarter end; ≤ $500 is carried forward, and a fourth-quarter remainder ≤ $500 may be paid with Form 940 by Jan 31.
**Source: `irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates`.**

**Filing rules:** Form 941 is due the last day of the month after each quarter end (Apr 30, Jul 31, Oct 31, Jan 31) and gains 10 extra days when all taxes were deposited timely; a semiweekly depositor reports daily liability on Schedule B while a monthly depositor reports monthly totals on the return; Form 940 and Forms W-2/W-3 are due Jan 31 (Form 940 gains 10 days when FUTA was deposited timely; W-2s must also be furnished to employees by Jan 31); Form 1099-NEC with Form 1096 is due Jan 31. State UI and state withholding returns are quarterly on the same month-after-quarter rhythm and are filed against the `StateRegistration`.

**Gross-to-net cross-entity rules:** an employee may not appear in a run if its `work_location_id` has no `sui_account_number` (a state registration must exist before wages are paid in that state); pretax `deduction_type`s reduce the federal/state taxable base (and the FICA base where the type is FICA-exempt) before withholding is computed; per-pay-period `step4c_extra_withholding` is added after the table lookup; `step3_dependents_amount` is an annual reduction; garnishment withholding uses post-deduction, post-tax **disposable earnings** and is clamped to the order's `cap_basis`.

**Garnishment lifecycle:** `active` → `suspended` (on an agency order or while disposable earnings fall below the 30× federal-minimum-wage floor) → `terminated` (release or payoff with `arrears_amount` satisfied). Support orders take precedence over ordinary creditor orders in the same run.

**ACH rules:** the employer funding leg is a **CCD debit** and each employee net pay is a **PPD credit** to a consumer account; an employee whose `payout_status` is unverified cannot be funded; the file's `effective_entry_date` must equal the run's check date and each `trace_number` must be unique; control totals (entry/addenda count, entry hash = sum of receiving-DFI fields, total debit and credit amounts, block count) must reconcile or the file is rejected.
*Source: `achdevguide.nacha.org/ach-file-details`.*

**Simulated clock:** `today` is fixed by the company profile and drives `days_remaining` for every deadline; `payroll_deadline` and `initial_debit_cutoff_time` are timestamps, while deposit and filing dates are calendar dates with next-business-day roll.

## 6. Reference Data

**6.1 `earning_types`** (16) — key, label, hourly_input, notes:

| key | label | hourly_input | notes |
|---|---|---|---|
| regular | Regular | yes | base wages |
| overtime | Overtime (1.5×) | yes | FLSA §7(a) premium |
| double_time | Double time | yes | state/CBA premium |
| holiday | Holiday worked | yes | state premium rules |
| vacation_pto | Vacation/PTO | hours only | not hours worked for OT |
| sick | Sick pay | hours only | — |
| bereavement | Bereavement | hours only | — |
| jury_duty | Jury duty | hours only | often imputed wage |
| shift_differential | Shift differential | yes | included in the regular rate |
| on_call | On-call pay | hours only | included in the regular rate |
| bonus | Bonus | no | Gusto `employee_bonuses`; supplemental wage |
| commission | Commission | no | Gusto `employee_commissions`; supplemental |
| tips_cash | Cash tips | no | Gusto `employee_cash_tips`; tip reporting |
| tips_paycheck | Paycheck tips | no | Gusto `employee_paycheck_tips` |
| back_pay | Back pay | hours or flat | correction runs |
| imputed_income | Imputed income | no | Gusto `imputed_pay` (e.g. group-term life) |

*(Sources: Gusto `totals` field names; Pub 15-T overtime and tips provisions.)*

**6.2 `deduction_types`** (19): `401k_pretax` (pretax, FICA-taxable), `401k_roth` (post-tax), `401k_loan_repayment` (post-tax), `hsa_pretax` (pretax, FICA-exempt), `fsa_health` (pretax, FICA-exempt), `medical_section125` (pretax, FICA-exempt), `dental_posttax`, `vision_posttax`, `group_term_life_imputed` (imputed income), `std_imputed`, `union_dues_posttax`, `charitable_posttax`, `parking_transit_commuter`, `tuition_reimbursement_posttax`, `uniform_deduction_posttax`, `wage_assignment_creditor`, `employer_401k_match`, `employer_hsa`, `employer_health_contribution`. Each row carries `pretax`, `fica_exempt`, `employer_contribution_allowed`.
*(Source: Gusto benefits/deductions distinction, including the `Benefit reversal` off-cycle reason.)*

**6.3 `garnishment_types`** (10) — key, statutory cap: `child_support_ivd` (50% / 55% with >12 weeks arrears), `spousal_support` (60% / 65% with arrears), `medical_support_levy` (50/60 bands), `creditor_garnishment` (25% of disposable earnings or 30× federal minimum wage, lesser), `student_loan_admin` (as creditor), `federal_tax_levy` (IRC levy exempt amount), `state_tax_levy` (state schedule), `bankruptcy_chapter13` (order-specified), `wage_assignment_voluntary` (contract), `support_arrears_order_payoff`.
*(Sources: 15 U.S.C. §1673; DOL Fact Sheet #30; NY child-support employer limitations page.)*

**6.4 `state_tax_profiles`** (18) — state / 2026 SUI wage base / min–max employer rate / employee-paid rate:
AL 8,000 / 0.14–5.34 · AK 54,200 / 1–5.4 (employee 0.5%) · AZ 8,000 / 0.03–8.36 · AR 7,000 / 0.2–10.1 · CA 7,000 / 1.5–6.2 · CO 30,600 / 0.56–7.34 · CT 27,000 / 1.1–9.9 · FL 7,000 / 0.1–5.4 · GA 9,500 / 0.04–8.1 · HI 64,500 / 0.1–5.6 · IL 14,250 / 0.75–7.05 · NY 17,600 / 1.625–9.425 · NJ 44,800 / 0.5–5.8 (employee 0.0825%) · OH 9,000 / 0.55–10.25 · OK 25,000 / 0.2–5.8 · PA 10,000 / 1.419–10.3734 (employee 0.07%) · TX 9,000 / 0.32–6.32 · WA 78,200 / 0–6.12.
*(Sources: Paycom 2026 SUTA wage-base/rate table — `paycom.com/resources/blog/suta-taxes-heres-what-you-need-to-know/`; EY 2026 wage-base update — `taxnews.ey.com/news/2026-1640-...`; TX rates — `twc.texas.gov/programs/unemployment-tax/tax-rates`. State agencies are primary; these rows are the shipped seed.)*

**6.5 `filing_types`** (12): `form_941` (federal, quarterly, last day of month after quarter, +10 days if timely deposits), `form_941_schedule_b` (daily liability for semiweekly depositors, filed with 941), `form_944` (annual, employers with ≤ $1,000/yr liability, IRS-approved), `form_940` (FUTA annual, Jan 31, +10 days), `form_943` (agricultural annual), `form_945` (nonpayroll withheld income annual), `form_w2_w3` (SSA, Jan 31 to SSA and to employees), `form_1099_nec_1096` (Jan 31), `state_ui_quarterly` (per state, e.g. CA DE 9/DE 9C, NY NYS-45, TX C-3), `state_withholding_quarterly`, `local_eit_quarterly`, `futa_schedule_a` (credit-reduction states, attached to 940).
*(Sources: IRS employment-tax due-dates page; IRS Instructions for Form 941; IRS About Form W-2.)*

**6.6 `policy_windows`** (12): `payment_speed_four_day_cutoff_days: 4`, `two_day_cutoff_days: 2`, `fast_ach_cutoff_days: 1`, `same_day_cutoff_hour: "11:00"`, `monthly_deposit_day: 15`, `semiweekly_deposit_wed_fri_offset_days: {wed:5, thu:6, fri:4}`, `semiweekly_deposit_sat_tue_offset_days: 5`, `next_day_deposit_threshold: 100000`, `futa_deposit_threshold: 500`, `filing_extension_days_timely_deposit: 10`, `final_pay_ca_discharge_hours: 0`, `final_pay_ca_quit_no_notice_hours: 72`.
*(Sources: IRS employment-tax due-dates page; Gusto `payroll_status_meta`; Cal. Lab. Code §201/§202 and `dir.ca.gov/dlse/FAQ_Paydays.htm`.)*

**6.7 `withholding_pay_periods`** (7, verbatim Gusto enum): `Every week, Every other week, Twice per month, Monthly, Quarterly, Semiannually, Annually`.
*(Source: Gusto `payroll.withholding_pay_period`.)*

**6.8 `off_cycle_reasons`** (11, verbatim Gusto enum): `Adhoc, Benefit reversal, Bonus, Correction, Dismissed employee, Hired employee, Wage correction, Tax reconciliation, Reversal, Disability insurance distribution, Transition from old pay schedule`.
*(Source: Gusto `off_cycle_reason`.)*

**6.9 `deadline_categories`** (14): `pay_run_debit_cutoff`, `semiweekly_deposit`, `monthly_deposit`, `next_day_deposit`, `futa_quarterly_deposit`, `form_941_filing`, `form_941_schedule_b_filing`, `form_940_filing`, `w2_ssa_filing`, `w2_employee_furnishing`, `state_ui_quarterly_filing`, `state_withholding_quarterly_filing`, `final_pay_deadline`, `off_cycle_correction_window` — each with `basis_field`, `offset`, `consequence`, `source`.
*(Sources: IRS employment-tax due-dates page; Gusto `payroll_status_meta`; Cal. Lab. Code §201.)*

**6.10 `ach_sec_codes` / `ach_transaction_codes`** (8 rows + trancodes): `PPD` (prearranged payment/deposit — recurring or single consumer credit/debit under written authorization; used for employee net-pay credits), `PPD+` (one addenda), `CCD`/`CCD+` (corporate credit or debit — "commonly used by Originators… to fund payroll"; used for the employer funding debit), `CTX` (corporate trade exchange, up to 9,999 addenda), `WEB` (internet-initiated), `TEL` (telephone-initiated), `RCK` (re-presented check), `IAT` (international). Transaction codes: `22` credit to checking, `27` debit to checking, `32` credit to savings, `37` debit to savings, `23`/`28` prenotification, `24`/`29` zero-dollar with addenda, `33`/`38`, `34`/`39`.
*(Source: `achdevguide.nacha.org/ach-file-details` and its Service Class Codes / Common Data Elements pages.)*

**6.11 `payroll_blocker_types`** (9): `employee_compensations` → nested `net_pay` (`invalid_attribute_value`), `base` → "Payroll was not processed before deadline. Please recalculate payroll to get updated dates.", `base` → `internal_error` fallback, plus submission blockers (`unresolved`, `resolved`) and credit blockers (`unresolved`, `pending_review`, `resolved`, `failed`) with unblock types `submit_wire`, `submit_bank_screenshot`, `respond_to_high_risk_fraud_rfi`, `wait_for_reverse_wire`.
*(Source: Gusto processing-request error documentation.)*

**6.12 `w2_boxes`** (14): 1 Wages, tips, other compensation; 2 Federal income tax withheld; 3 Social security wages; 4 Social security tax withheld; 5 Medicare wages and tips; 6 Medicare tax withheld; 7 Social security tips; 10 Dependent care benefits; 11 Nonqualified plans; 12 Codes (D = 401(k), DD = cost of employer-sponsored health coverage, W = HSA employer contributions, AA = designated Roth); 13 Statutory employee / Retirement plan / Third-party sick pay checkboxes; 14 Other; 15–20 State and local.
*(Source: Form W-2 and Instructions for Forms W-2 and W-3 — `irs.gov/forms-pubs/about-form-w-2`, `irs.gov/pub/irs-pdf/fw2.pdf`.)*

**6.13 `state_final_pay_rules`** (10 rows, statute-cited): CA discharge — immediately, all wages including accrued vacation (Cal. Lab. Code § 201; `dir.ca.gov/dlse/FAQ_Paydays.htm`); CA quit without 72-hours' notice — within 72 hours, with notice — on the final payday (§ 202); NY — next regular payday (N.Y. Lab. Law § 191); TX — within 6 days for involuntary discharge, next regular payday for voluntary (Tex. Lab. Code § 61.014); plus rows for WA, IL, CO, MA, NJ, PA, each row naming its own statute. Where the desk has no verified statute row for a work state, `create_off_cycle_pay_run` refuses `final_pay_deadline_exceeded` unless a payroll manager overrides the window.

## 7. Response Examples

**7.1 `list_pay_runs` / `get_pay_run` — verbatim Gusto Payroll example**
*(source: Gusto OpenAPI `GET /v1/companies/{company_id}/payrolls`, retrieved from `docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-payrolls`)*

```json
{
  "uuid": "b441a30b-2adb-489e-b7b7-9d094011a3f8",
  "employee_compensations": [],
  "submission_blockers": [],
  "credit_blockers": [],
  "payroll_uuid": "b441a30b-2adb-489e-b7b7-9d094011a3f8",
  "company_uuid": "9aa93530-43d5-484e-b608-33214109420d",
  "off_cycle": false,
  "auto_payroll": false,
  "processed": true,
  "processed_date": "2025-06-16",
  "calculated_at": "2025-06-16T16:58:03Z",
  "pay_period": {
    "start_date": "2025-05-25",
    "end_date": "2025-06-09",
    "pay_schedule_uuid": "40ff5990-0191-4796-9717-32f7dd3e94d5"
  },
  "check_date": "2025-06-13",
  "external": false,
  "payroll_deadline": "2025-06-17T23:00:00Z",
  "totals": {
    "employee_bonuses": "0.00",
    "employee_commissions": "0.00",
    "employee_cash_tips": "0.00",
    "employee_paycheck_tips": "0.00",
    "additional_earnings": "0.00",
    "owners_draw": "0.00",
    "benefits": "0.00",
    "check_amount": "0.00",
    "child_support_debit": "0.00",
    "company_debit": "0.00",
    "deferred_payroll_taxes": "0.00",
    "employee_benefits_deductions": "0.00",
    "employee_taxes": "0.00",
    "employer_taxes": "0.00",
    "gross_pay": "0.00",
    "imputed_pay": "0.00",
    "net_pay": "0.00",
    "net_pay_debit": "0.00",
    "other_deductions": "0.00",
    "reimbursement_debit": "0.00",
    "reimbursements": "0.00",
    "tax_debit": "0.00"
  },
  "payroll_status_meta": {
    "cancellable": false,
    "expected_check_date": "2025-06-13",
    "initial_check_date": "2025-06-13",
    "expected_debit_time": "2025-06-17T23:00:00Z",
    "payroll_late": false,
    "initial_debit_cutoff_time": "2025-06-17T23:00:00Z"
  },
  "processing_request": { "status": "submit_success", "errors": [] },
  "created_at": "2025-06-16T16:58:03Z",
  "partner_owned_disbursement": null
}
```

**7.2 `get_pay_run` — same contract plus accrued liabilities.** Seeded run: pay period 2026-06-16 → 2026-06-30, check date 2026-07-06, `today = 2026-06-30`; money figures are what the engine must derive from the cited tables (FICA components are shown checkable).

```json
{
  "payroll_uuid": "0e0f2b5a-9c31-4a6e-9d2e-1b2c3d4e5f60",
  "company_uuid": "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f801",
  "status": "calculated",
  "off_cycle": false,
  "pay_period": { "start_date": "2026-06-16", "end_date": "2026-06-30",
                  "pay_schedule_uuid": "40ff5990-0191-4796-9717-32f7dd3e94d5" },
  "check_date": "2026-07-06",
  "payroll_deadline": "2026-07-01T23:00:00Z",
  "calculated_at": "2026-06-30T18:12:40Z",
  "processed": false,
  "processed_date": null,
  "payroll_status_meta": {
    "cancellable": true,
    "expected_check_date": "2026-07-06",
    "initial_check_date": "2026-07-06",
    "expected_debit_time": "2026-07-01T23:00:00Z",
    "payroll_late": false,
    "initial_debit_cutoff_time": "2026-07-01T23:00:00Z"
  },
  "totals": {
    "gross_pay": "3944.16",
    "net_pay": "3018.14",
    "employee_taxes": "492.72",
    "employer_taxes": "302.31",
    "employee_benefits_deductions": "201.00",
    "benefits": "75.00",
    "reimbursements": "0.00",
    "check_amount": "0.00",
    "child_support_debit": "322.30",
    "net_pay_debit": "3165.44",
    "tax_debit": "795.03",
    "reimbursement_debit": "0.00",
    "company_debit": "3960.47"
  },
  "processing_request": { "status": "calculate_success", "errors": [] },
  "submission_blockers": [],
  "credit_blockers": [],
  "tax_liabilities_to_accrue": [
    { "jurisdiction": "federal_941", "tax_type": "federal_income_tax",
      "payment_date": "2026-07-06", "amount": "231.40", "depositor_schedule": "semiweekly",
      "due_date": "2026-07-08", "rule_applied": "semiweekly_sat_tue" },
    { "jurisdiction": "federal_941", "tax_type": "social_security",
      "payment_date": "2026-07-06", "amount": "489.08", "due_date": "2026-07-08" },
    { "jurisdiction": "federal_futa", "tax_type": "futa",
      "payment_date": "2026-07-06", "amount": "84.00", "due_date": "2026-07-31" },
    { "jurisdiction": "state_CA_sui", "tax_type": "sui",
      "payment_date": "2026-07-06", "amount": "151.20", "due_date": "2026-07-31" }
  ],
  "deadlines_created": [
    { "deadline_id": "DDL-10031", "category": "pay_run_debit_cutoff",
      "obligation": "Fund payroll before the debit cutoff or the check date moves",
      "basis_field": "payroll_status_meta.initial_debit_cutoff_time",
      "basis_at": "2026-07-01T23:00:00Z", "due_at": "2026-07-01T23:00:00Z",
      "days_remaining": 1, "status": "due_soon", "entity_ref": "0e0f2b5a-…",
      "source": "https://docs.gusto.com/embedded-payroll/docs/payroll-processing-request" },
    { "deadline_id": "DDL-10032", "category": "semiweekly_deposit",
      "obligation": "Deposit employment taxes for the 2026-07-06 pay date",
      "basis_field": "check_date", "basis_at": "2026-07-06",
      "due_at": "2026-07-08", "days_remaining": 8, "status": "upcoming",
      "entity_ref": "liab_4471",
      "source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates" }
  ]
}
```

**7.3 `calculate_pay_run` — asynchronous failure, `net_pay < 0` (verbatim)**
*(source: `docs.gusto.com/embedded-payroll/docs/payroll-processing-request`)*

```json
"processing_request": {
  "status": "processing_failed",
  "errors": [
    {
      "error_key": "employee_compensations",
      "category": "nested_errors",
      "metadata": { "employee_uuid": "4f8d4b3c-dab0-4ede-b52c-857c34404629" },
      "errors": [
        {
          "error_key": "net_pay",
          "category": "invalid_attribute_value",
          "message": "Net pay must be greater than or equal to 0. This is likely occurring due to deductions, tax withholding for benefits, or additional tax withholding exceeding employee pay. Can modify these, add pay, or exclude employee from this payroll."
        }
      ]
    }
  ]
}
```

**7.4 `fund_pay_run` — stale deadline failure (verbatim)** *(same source)*

```json
"processing_request": {
  "status": "processing_failed",
  "errors": [
    { "error_key": "base", "category": "invalid_attribute_value",
      "message": "Payroll was not processed before deadline. Please recalculate payroll to get updated dates." }
  ]
}
```

**7.5 Not-found refusal shape (verbatim)** *(source: Gusto `Not-Found-Error-Object`)*

```json
{ "errors": [ { "error_key": "request", "category": "not_found",
                "message": "The requested resource was not found." } ] }
```

**7.6 `get_payslip` — employee net-pay row** (shape to implement; money figures illustrative, FICA components derivable from the published rates).

```json
{
  "payslip_uuid": "ps_7c1a2b3d",
  "payroll_uuid": "0e0f2b5a-9c31-4a6e-9d2e-1b2c3d4e5f60",
  "employee_uuid": "emp_00041",
  "employee_id": "701984",
  "hours": 80.0,
  "overtime_hours": 6.0,
  "pto_hours": 0.0,
  "gross_pay": "2225.00",
  "employee_taxes": [
    { "name": "federal_income_tax", "jurisdiction": "federal_941", "amount": "184.00" },
    { "name": "social_security", "jurisdiction": "federal_941", "amount": "137.95" },
    { "name": "medicare", "jurisdiction": "federal_941", "amount": "32.26" },
    { "name": "state_income_tax", "jurisdiction": "state_CA_withholding", "amount": "58.00" },
    { "name": "state_sdi", "jurisdiction": "state_CA_sdi", "amount": "24.48" }
  ],
  "employer_taxes": [
    { "name": "social_security", "amount": "137.95" },
    { "name": "medicare", "amount": "32.26" },
    { "name": "futa", "amount": "4.20" },
    { "name": "sui", "jurisdiction": "state_CA_sui", "amount": "75.60" }
  ],
  "deductions": [
    { "deduction_type": "401k_pretax", "employee_amount": "100.00", "employer_amount": "50.00", "pretax": true },
    { "deduction_type": "medical_section125", "employee_amount": "75.00", "employer_amount": "25.00", "pretax": true }
  ],
  "garnishments": [
    { "garnishment_uuid": "gar_8812", "amount": "322.30",
      "remitted_to": "CA DCSS — Case 1234567", "cap_applied": "ccpa_25_or_30x_fed_min_wage" }
  ],
  "reimbursements": "0.00",
  "imputed_pay": "0.00",
  "check_amount": "0.00",
  "net_pay": "1423.31",
  "payment_method": "direct_deposit",
  "ytd": {
    "box1_wages": "26450.00", "box2_fed_income_tax": "2184.00",
    "box3_ss_wages": "26825.00", "box4_ss_tax": "1663.15",
    "box5_medicare_wages": "26825.00", "box6_medicare_tax": "388.96",
    "additional_medicare_wages": "0.00"
  }
}
```

**7.7 `get_funding_file` — NACHA artifact** (records constructed strictly from the field layouts in §3.15; the source specifies 94-character records, record size `094`, blocking factor `10`, and the header/trailer/batch/entry fields).

```json
{
  "funding_file_id": "ff_20260701_A",
  "payroll_uuid": "0e0f2b5a-9c31-4a6e-9d2e-1b2c3d4e5f60",
  "file_creation_date": "260701",
  "file_creation_time": "0930",
  "immediate_destination": " 121000248",
  "immediate_origin": " 121000358",
  "file_id_modifier": "A",
  "record_size": "094",
  "blocking_factor": "10",
  "format_code": "1",
  "batches": [
    {
      "service_class_code": "225",
      "company_name": "NORTHWIND ANALYTICS LLC",
      "company_identification": "1234567890",
      "sec_code": "CCD",
      "company_entry_description": "PAYROLL",
      "effective_entry_date": "260706",
      "originating_dfi_identification": "12100035",
      "batch_number": 1,
      "entries": [
        { "transaction_code": "27", "receiving_dfi_identification": "12100024",
          "check_digit": "8", "dfi_account_number": "000123456789",
          "amount": "3960.47", "receiving_name": "NORTHWIND ANALYTICS LLC",
          "trace_number": "121000350000001" }
      ],
      "batch_control": { "entry_addenda_count": 1, "entry_hash": "12100024",
                         "total_debit_entry_dollar_amount": "3960.47",
                         "total_credit_entry_dollar_amount": "0.00" }
    },
    {
      "service_class_code": "220",
      "company_name": "NORTHWIND ANALYTICS LLC",
      "company_identification": "1234567890",
      "sec_code": "PPD",
      "company_entry_description": "PAYROLL",
      "effective_entry_date": "260706",
      "originating_dfi_identification": "12100035",
      "batch_number": 2,
      "entries": [
        { "transaction_code": "22", "receiving_dfi_identification": "02100002",
          "check_digit": "1", "dfi_account_number": "987654321",
          "amount": "1423.31", "identification_number": "701984",
          "receiving_name": "SCHRUTE DWIGHT K",
          "addenda_indicator": "0", "trace_number": "121000350000002" }
      ],
      "batch_control": { "entry_addenda_count": 1, "entry_hash": "02100002",
                         "total_debit_entry_dollar_amount": "0.00",
                         "total_credit_entry_dollar_amount": "1423.31" }
    }
  ],
  "file_control": {
    "batch_count": 2, "block_count": 1, "entry_addenda_count": 2,
    "entry_hash": "14200026", "total_debit_entry_dollar_amount": "3960.47",
    "total_credit_entry_dollar_amount": "3165.44"
  }
}
```

**7.8 `check_compliance` — violations & warnings**

```json
{
  "as_of": "2026-06-30",
  "scope": { "payroll_uuid": "0e0f2b5a-9c31-4a6e-9d2e-1b2c3d4e5f60", "tax_year": 2026 },
  "violations": [
    { "code": "FORM_941_SCHEDULE_B_MISSING",
      "message": "Company is a semiweekly depositor for 2026; the 2026 Q2 Form 941 was filed without Schedule B. Daily tax liability must be reported on Schedule B (Form 941).",
      "regulation_or_source": "https://www.irs.gov/instructions/i941",
      "entity_ref": "filing_2026Q2_941" },
    { "code": "GARNISHMENT_EXCEEDS_CCPA_CAP",
      "message": "Garnishment gar_8812 (creditor) requested 40% of disposable earnings; clamped to the lesser of 25% of disposable earnings or the amount above 30x the federal minimum wage.",
      "regulation_or_source": "https://www.law.cornell.edu/uscode/text/15/1673",
      "entity_ref": "gar_8812" }
  ],
  "warnings": [
    { "code": "DEPOSIT_OVERDUE",
      "message": "Semiweekly deposit for pay date 2026-06-19 was due 2026-06-24 and is not recorded.",
      "regulation_or_source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates",
      "entity_ref": "liab_4402" },
    { "code": "NEXT_DAY_DEPOSIT_REQUIRED_NOT_MADE",
      "message": "Tax accumulated on 2026-06-19 reached $104,220.18; the deposit was due the next business day.",
      "regulation_or_source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates",
      "entity_ref": "liab_4402" },
    { "code": "FUTA_THRESHOLD_NOT_DEPOSITED",
      "message": "2026 Q2 FUTA liability of $1,248.00 exceeds $500 and is due by 2026-07-31.",
      "regulation_or_source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates",
      "entity_ref": "liab_4488" },
    { "code": "FINAL_PAY_DEADLINE_MISSED",
      "message": "Employee emp_00088 was discharged in CA on 2026-06-26; Cal. Lab. Code 201 requires wages immediately at discharge, but final pay was issued 2026-07-06.",
      "regulation_or_source": "https://www.dir.ca.gov/dlse/FAQ_Paydays.htm",
      "entity_ref": "emp_00088" }
  ]
}
```

**7.9 `list_tax_liabilities` — schedule-derived due dates** (rows derived verbatim from the IRS rules: monthly = 15th of following month; semiweekly Wed–Fri → next Wed, Sat–Tue → next Fri; $100,000 next-day rule; FUTA $500 quarterly threshold).

```json
{
  "as_of": "2026-06-30",
  "liabilities": [
    { "liability_id": "liab_4402", "jurisdiction": "federal_941", "tax_type": "federal_income_tax",
      "payment_date": "2026-06-19", "amount": "18320.44", "depositor_schedule": "semiweekly",
      "rule_applied": "semiweekly_wed_fri", "due_date": "2026-06-24", "days_remaining": -6,
      "status": "accrued" },
    { "liability_id": "liab_4478", "jurisdiction": "federal_941", "tax_type": "medicare",
      "payment_date": "2026-06-19", "amount": "6120.10", "depositor_schedule": "semiweekly",
      "rule_applied": "semiweekly_wed_fri", "due_date": "2026-06-24", "days_remaining": -6,
      "status": "accrued" },
    { "liability_id": "liab_4488", "jurisdiction": "federal_futa", "tax_type": "futa",
      "period_start": "2026-04-01", "period_end": "2026-06-30", "amount": "1248.00",
      "rule_applied": "futa_quarterly_500_threshold", "due_date": "2026-07-31",
      "days_remaining": 31, "status": "accrued" },
    { "liability_id": "liab_4471", "jurisdiction": "state_CA_withholding", "tax_type": "state_income_tax",
      "payment_date": "2026-06-19", "amount": "4180.00", "rule_applied": "state_quarterly",
      "due_date": "2026-07-31", "days_remaining": 31, "status": "accrued" }
  ]
}
```

**7.10 `list_tax_filings` — the calendar**

```json
{
  "tax_year": 2026,
  "filings": [
    { "filing_id": "filing_2026Q2_941", "form_type": "form_941", "jurisdiction": "federal",
      "period": "2026Q2", "due_date": "2026-07-31", "extended_due_date": "2026-08-10",
      "status": "open", "attachments": ["form_941_schedule_b"] },
    { "filing_id": "filing_2026Q2_ca_de9", "form_type": "state_ui_quarterly",
      "jurisdiction": "state_CA", "period": "2026Q2", "due_date": "2026-07-31",
      "status": "open" },
    { "filing_id": "filing_2026Q2_ny_nys45", "form_type": "state_withholding_quarterly",
      "jurisdiction": "state_NY", "period": "2026Q2", "due_date": "2026-07-31",
      "status": "open" },
    { "filing_id": "filing_2025_940", "form_type": "form_940", "jurisdiction": "federal",
      "period": "2025", "due_date": "2026-01-31", "extended_due_date": "2026-02-10",
      "status": "filed" },
    { "filing_id": "filing_2025_w2", "form_type": "form_w2_w3", "jurisdiction": "SSA",
      "period": "2025", "due_date": "2026-01-31", "status": "filed" },
    { "filing_id": "filing_2026_1099nec", "form_type": "form_1099_nec_1096",
      "jurisdiction": "federal", "period": "2026", "due_date": "2027-01-31",
      "status": "open" }
  ]
}
```

**7.11 Refusal shapes for the two most-used advances**

```json
// fund_pay_run
{ "success": false,
  "error": { "code": 409, "type": "DEBIT_CUTOFF_PASSED",
    "message": "Payroll 0e0f2b5a-… passed its debit cutoff 2026-07-01T23:00:00Z; choose a later payment_speed so the check date and deadline can be recalculated.",
    "source": "https://docs.gusto.com/embedded-payroll/docs/payroll-processing-request",
    "details": { "payroll_uuid": "0e0f2b5a-…", "initial_debit_cutoff_time": "2026-07-01T23:00:00Z" } } }

// file_tax_return
{ "success": false,
  "error": { "code": 422, "type": "SCHEDULE_B_REQUIRED",
    "message": "Company depositor_schedule is semiweekly for 2026; Form 941 for 2026Q2 must be filed with Schedule B carrying daily tax liability.",
    "source": "https://www.irs.gov/instructions/i941",
    "details": { "form_type": "form_941", "period": "2026Q2", "depositor_schedule": "semiweekly" } } }
```

**7.12 Reference-data read shape**

```json
{
  "table": "deadline_categories",
  "total_results": 14,
  "items": [
    { "category": "semiweekly_deposit", "basis_field": "check_date",
      "offset": "paid Wed-Fri -> following Wed; paid Sat-Tue -> following Fri",
      "consequence": "late deposit penalty; compliance violation DEPOSIT_OVERDUE",
      "source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates" },
    { "category": "next_day_deposit", "basis_field": "day_accumulated_total",
      "offset": "next business day when >= $100,000",
      "consequence": "late deposit penalty; the next-day rule overrides the monthly/semiweekly schedule",
      "source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates" },
    { "category": "form_941_filing", "basis_field": "quarter_end",
      "offset": "+1 month last day (Apr 30 / Jul 31 / Oct 31 / Jan 31), +10 days when all taxes deposited timely",
      "consequence": "failure-to-file penalty; the +10-day extension is forfeited",
      "source": "https://www.irs.gov/businesses/small-businesses-self-employed/employment-tax-due-dates" },
    { "category": "final_pay_deadline", "basis_field": "termination_date",
      "offset": "CA: 0 hours on discharge; 72 hours on quit without notice",
      "consequence": "waiting-time penalties under Cal. Lab. Code 203",
      "source": "https://www.dir.ca.gov/dlse/FAQ_Paydays.htm" }
  ]
}
```