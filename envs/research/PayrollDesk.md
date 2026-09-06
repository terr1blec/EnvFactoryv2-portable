# PayrollDesk — Employer Payroll & Compliance Platform

## 1. Direction
**PayrollDesk** reproduces the Gusto Embedded Payroll API (US employer payroll: employees, pay schedules, pay runs, pay stubs, contractor payments, tax filings). It fills the **complete absence of HR/payroll coverage** in the catalogue and is the natural counterpart to the existing finance cluster (PaymentGateway/StripeInvoicing/SubscriptionManagement handle money *in*; nothing handles **paying employees and remitting taxes**), plus PlaidFinancialDataAggregation (the bank accounts payroll debits against).

## 2. Overview
The agent operates as the payroll administrator for one or more US companies. Core resources: **Company** (employer + bank account + EIN), **Employee** (with **Job**/**Compensation** and W-4 elections), **PaySchedule** (cadence: weekly/biweekly/semimonthly/monthly), derived **PayPeriod**s, **Payroll** runs (the heart: pre-generated unprocessed → prepare → update hours/earnings → calculate taxes → submit → processed, moving ACH money), **PayStub**s, **Contractor**/**ContractorPayment**s, and **TaxFiling**s (941/940/W-2). Payroll is pre-generated from pay schedules; the agent's job is to add earnings/hours, let the tax engine compute withholdings, verify totals, fund and submit before the **payroll_deadline** debit cutoff, and keep every quarterly/annual filing on time. Hidden mechanics to discover: tax rates/wage bases (FICA/FUTA/income-tax withholding), the 3:30pm PST deadline/cancel cutoff, funding requirements, transition payroll blocking on schedule changes, gross-up math, garnishment caps, and deposit-schedule penalties.

## 3. Entities
All UUIDs follow Gusto's `uuid` string format; `version` strings are opaque optimistic-concurrency tokens (required on every update, per Gusto's [idempotency/versioning guide](https://docs.gusto.com/embedded-payroll/docs/idempotency)).

### Company
Purpose: the employer tenant; owns locations, bank accounts, pay schedules, tax filings.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `uuid` | string | read-only | Company UUID (`{company_uuid}`). |
| `legal_name` | string | required, max 200 | Legal entity name. |
| `name` | string | default = legal_name | Doing-business-as name. |
| `ein` | string | 9-digit, required | Employer Identification Number (format `12-3456789`), [IRS Pub. 15 §1](https://www.irs.gov/publications/p15). |
| `version` | string | required on update | Optimistic concurrency token. |
| `address` | dict | required | `{street_1, city, state (2-letter), zip, country=USA}` — determines state tax obligations. |
| `filing_state` | string | required | 2-letter state for state unemployment (SUTA) rate lookup. |
| `locations` | list[Location] | min 1 | Company locations; `filing_address` flag on one. |
| `bank_account` | BankAccount | nullable | Funding account for payroll debits. |
| `deposit_schedule` | string | `monthly` or `semiweekly`, derived | From 4-quarter lookback of Form 941 liability (>$50,000 ⇒ semiweekly), [Pub. 15 §11](https://www.irs.gov/publications/p15). |
| `federal_tax_liability_ytd` | float | computed | Running annual employer+employee FICA + withheld income tax (drives lookback + penalties). |
| `futa_credit_reduction` | boolean | default false | True ⇒ FUTA paid at 6.0% instead of 0.6% effective, [Pub. 15 §14](https://www.irs.gov/publications/p15). |
| `cash_balance` | float | init 100,000 | Company operating cash; payroll debits draw down. |

### Location
Purpose: physical/address record for company and employees.
`uuid`, `company_uuid` (read-only), `version`, `street_1`, `street_2?`, `city`, `state`, `zip`, `country` (default `USA`), `phone_number`, `mailing_address` (bool), `filing_address` (bool). [Gusto Location schema](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-employees).

### Employee
Purpose: a W-2 worker. Onboarding status gates payroll eligibility.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `uuid` | string | read-only | Employee UUID. |
| `first_name`, `last_name` | string | required | Legal name (must match SSN per Pub. 15 §4). |
| `ssn` | string | 9 digits | **Stored masked** (`XXX-XX-1234`); required before first payroll. |
| `email`, `phone` | string | optional | Contact. |
| `home_address` | dict | required | Determines state income tax. |
| `work_email` | string | optional | Onboarding contact. |
| `onboarding_status` | string | enum: `onboarding_completed`, `admin_onboarding_incomplete`, `self_onboarding_pending_invite`, `self_onboarding_invited`, `self_onboarding_invite_overdue`, `self_onboarding_invite_expired` | [Gusto employee onboarding statuses](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-employees). Only `onboarding_completed` can be paid. |
| `payment_method` | string | `Direct Deposit` / `Check` | Payment method on payroll runs. Direct Deposit requires a bank account. |
| `employee_bank_account` | dict | nullable | `{name, routing_number, account_number, account_type: Checking/Savings}` for direct deposit. |
| `terminated` | boolean | default false | Set true by termination; terminated employees get Termination payrolls. |
| `termination_date` | string | nullable | Date services ended. |
| `w4` | dict | see Reference Data | `{filing_status, multiple_jobs (bool), dependents_amount, other_income, deductions, extra_withholding}` — drives federal income tax withholding per [Form W-4 / Pub. 15-T](https://www.irs.gov/pub/irs-pdf/fw4.pdf). |
| `state_w4` | dict | nullable | State withholding elections (e.g., NY IT-2104 allowances). |
| `pto_balances` | dict | computed | `{Vacation Hours, Sick Hours, Holiday Hours}` accrued per time-off policy. |
| `year_to_date` | dict | computed | `{gross_pay, social_security_wages, medicare_wages, federal_income_tax_withheld, social_security_tax_withheld, medicare_tax_withheld, futa_wages}` — wage-base tracking. |
| `created_at` | string | ISO 8601 | Creation timestamp. |

### Job
Purpose: employment record; owns compensation.
`uuid`, `employee_uuid`, `title`, `hire_date` (date), `two_percent_shareholder` (bool, default false), `state_worker_comp_code?`. [Gusto Jobs](https://docs.gusto.com/embedded-payroll/docs/payroll-api-capabilities-payroll-data-management/).

### Compensation
Purpose: pay rate attached to a Job (via `POST /v1/jobs/{job_id}/compensations`).
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `uuid` | string | read-only | Compensation UUID. |
| `job_uuid` | string | FK | Parent Job. |
| `rate` | float | > 0 | Pay rate (e.g., 25.00). |
| `payment_unit` | string | enum: `Hour`, `Salary`, `Commission`, `Piecework` | Unit of pay. |
| `flsa_status` | string | enum: `Exempt`, `Nonexempt` | Overtime eligibility: Nonexempt gets Overtime (1.5×) + Double overtime (2×); Exempt only Regular Hours — [FLSA / Gusto prepare docs](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll). |
| `adjustments` | float | default 0 | Fixed-dollar adjustment. |
| `effective_date` | string | required | When rate takes effect. |

### PaySchedule
Purpose: defines pay cadence; payrolls are auto-generated from it.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `uuid` | string | read-only | Pay schedule UUID. |
| `version` | string | required | Concurrency token. |
| `frequency` | string | enum: `Every week`, `Every other week`, `Twice per month`, `Monthly` | Pay frequency (52/26/24/12 runs per year), [Gusto pay schedules](https://docs.gusto.com/embedded-payroll/reference/post-v1-companies-company_id-pay_schedules). |
| `anchor_pay_date` | string | date | First pay date. |
| `anchor_end_of_pay_period` | string | date | End of first pay period. |
| `day_1` | integer | 1–31 | First pay day (Twice per month). |
| `day_2` | integer | 1–31 | Second pay day (Twice per month). |
| `custom_name` | string | optional | e.g., "Executive Biweekly". |
| `auto_payroll` | boolean | default true | If true, payroll auto-submits on deadline (auto_pilot in older versions; renamed in API v2025-11-15, [Gusto pay schedule docs](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-pay_schedules)). |
| `employee_uuids` | list | computed | Employees assigned (assignment via `pay_schedules/assign` or per-employee). |

### PayPeriod
Purpose: the time window a payroll covers ("Pay periods are the foundation of payroll" — [Gusto pay periods](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-pay_periods)).
`start_date`, `end_date`, `pay_schedule_uuid`, `check_date` (pay date), `payroll_type`: `regular` | `transition` (transition periods bridge schedule changes and **must be resolved before regular payroll can run** — [Manage Pay Schedules via API](https://docs.gusto.com/embedded-payroll/docs/manage-pay-schedules-api)).

### Payroll
Purpose: one pay run; the central state machine.
| Field | Type | Constraints/Default | Description |
|---|---|---|---|
| `payroll_uuid` | string | read-only | UUID. |
| `company_uuid` | string | read-only | FK. |
| `payroll_deadline` | string | ISO 8601 | Debit cutoff datetime (e.g., `2021-02-18T20:00:00Z`). **Submissions after this fail.** |
| `check_date` | string | date | Employee pay date. |
| `pay_period` | dict | read-only | `{start_date, end_date, pay_schedule_uuid}`. |
| `processed` | boolean | default false | True once submitted. |
| `processed_date` | string | nullable | When submitted. |
| `calculated_at` | string | nullable | Set when `calculate` completes; null until then. |
| `payroll_status_meta` | dict | computed | `{cancellable, expected_check_date, initial_check_date, expected_debit_time, payroll_late, initial_debit_cutoff_time}` ([verbatim shape below](#response-examples)). |
| `off_cycle_reason` | string | nullable | e.g., `"Transition from old pay schedule"`, `"New hire"`, `"Termination"`. |
| `submission_blockers` | list | computed | Blockers surfaced after calculation (missing bank account, insufficient funds, unfunded onboarding, unresolved transition payrolls). |
| `totals` | dict | computed after calc | `{gross_pay, net_pay, employee_taxes, employer_taxes, reimbursements, child_support_garnishment, taxes:[...], ...}` (see [payroll receipt docs](https://docs.gusto.com/embedded-payroll/docs/payroll-receipts)). |
| `employee_compensations` | list[EmployeeCompensation] | paginated (max 100) | Per-employee lines. |
| `version` | string | required | Bump on every prepare/update; stale version ⇒ 409 conflict ([Updating Payrolls](https://docs.gusto.com/app-integrations/docs/updating-payrolls)). |

### EmployeeCompensation (nested in Payroll)
Purpose: per-employee payroll line.
`employee_uuid`, `version`, `excluded` (bool, default false — excluded employees receive nothing), `payment_method` (`Direct Deposit`/`Check`), `fixed_compensations` (list of `{name, amount}`: Bonus/Commission/Correction Payment/Cash Tips/Paycheck Tips), `hourly_compensations` (list of `{name, hours, job_uuid, compensation_multiplier, flsa_status}` — Regular Hours ×1, Overtime ×1.5, Double overtime ×2), `paid_time_off` (list of `{name, hours}`: Vacation/Sick/Holiday), `gross_pay`, `net_pay`, `employee_taxes` (list `{tax_name, amount, employer, employee}`), `employee_deductions` (list `{name, amount, type: Fixed/Percent}`), `benefits` (list `{name, employee_deduction, company_contribution}`). [Gusto prepare response](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll).

### PayStub
Purpose: per-employee breakdown of a processed payroll (`GET /v1/payrolls/{payroll_id}/employees/{employee_id}/pay_stub` and `GET /v1/employees/{uuid}/pay_stubs`).
`uuid`, `employee_uuid`, `payroll_uuid`, `check_date`, `gross_pay`, `net_pay`, `total_taxes`, `total_deductions`, `earnings` (list `{name, hours, amount}`), `taxes` (list `{name, amount}`), `employee_deductions`, `additional_earnings`, `reimbursements`.

### Contractor
Purpose: 1099-NEC worker; no tax withholding.
`uuid`, `type` (`Individual`/`Business`), `wage_type` (`Hourly`/`Fixed`), `hourly_rate`, `fixed_amount`, `business_name?`, `address`, `email?`. [Gusto contractor payments](https://docs.gusto.com/embedded-payroll/docs/process-contractor-payments).

### ContractorPayment
`uuid`, `contractor_uuid`, `wage_type` (`Hourly`/`Fixed`), `wage`, `bonus`, `reimbursement`, `hours`, `hourly_rate`, `wage_total` (computed `wage*?` — Hourly: `hours×rate + bonus`; Fixed: `wage + bonus`), `payment_method` (`Direct Deposit`/`Check`), `status` (`Unfunded`/`Funded`), `check_date`, `debit_date`, `may_cancel` (bool), `invoice_number?`, `memo?`.

### ContractorPaymentGroup
`uuid`, `company_uuid`, `check_date`, `debit_date`, `status` (`Unfunded`/`Funded`), `creation_token` (idempotency), `contractor_payments` (list). Cancel allowed only if **every** payment has `may_cancel: true` — [Gusto contractor payment groups](https://docs.gusto.com/embedded-payroll/docs/process-contractor-payments).

### BankAccount
Purpose: funding account. `uuid`, `name`, `routing_number`, `account_number` (masked), `account_type` (`Checking`/`Savings`), `balance` (funds available; payroll ACH debits reduce it). Insufficient balance blocks submission.

### TaxFiling
Purpose: compliance artifacts; late filing ⇒ penalties (2–15% deposit penalties; 5%/mo failure-to-file up to 25% — [Pub. 15 §11–12](https://www.irs.gov/publications/p15)).
`uuid`, `form_type` (`941`, `940`, `W-2`, `W-3`), `period` (quarter or year), `status` (`not_started`, `in_progress`, `blocked`, `accepted`, `not_required`, `failed` — verbatim Gusto enum), `due_date`, `total_tax`, `filed_at?`, `penalty?`. Filings are auto-populated from submitted payrolls; agent must ensure each is `accepted` by its due date.

## 4. Tools
Tool naming mirrors Gusto endpoints. Every mutation returns the created/updated object plus `version`; every read returns objects plus pagination when lists are large.

### Company
- **company_get** — `(company_uuid)` → Company. Errors: `not_found`.
- **company_update** — `(company_uuid, name?, address?, bank_account?, filing_state?, version)` → Company. Errors: `not_found`, `version_conflict` (409).
- **location_create** — `(company_uuid, street_1, city, state, zip, phone_number?, mailing_address?, filing_address?)` → Location. Errors: `invalid_attribute_value` (bad state/zip).

### Employees & compensation
- **employee_create** — `(company_uuid, first_name, last_name, email?, ssn, home_address, work_email?, payment_method?, onboarding_status?, state?)` → Employee. Errors: `invalid_ssn`, `invalid_attribute_value`.
- **employee_get** / **employee_update** / **employee_list** — `(employee_uuid)` / `(employee_uuid, {fields}, version)` / `(company_uuid, terminated?, page?, per?)`. Errors: `not_found`, `version_conflict`.
- **employee_terminate** — `(employee_uuid, termination_date, run_termination_payroll: bool)` → Employee; creates a Termination payroll covering period end → termination_date for that employee. Errors: `not_found`, `invalid_operation` (already terminated).
- **job_create** — `(employee_uuid, title, hire_date, two_percent_shareholder?)` → Job.
- **compensation_create** — `(job_uuid, rate, payment_unit, flsa_status, effective_date)` → Compensation. Errors: `invalid_attribute_value` (rate ≤ 0, bad unit).

### Pay schedules & periods
- **pay_schedule_create** — `(company_uuid, frequency, anchor_pay_date, anchor_end_of_pay_period, day_1?, day_2?, custom_name?, auto_payroll?)` → PaySchedule. If company has no schedule, it is auto-assigned to **all** employees ([Gusto create pay schedule](https://docs.gusto.com/embedded-payroll/reference/post-v1-companies-company_id-pay_schedules)). Errors: `invalid_attribute_value` (day_1/day_2 required for Twice per month).
- **pay_schedule_update** — `(pay_schedule_uuid, {fields}, version)` → PaySchedule. **Generates transition pay periods** covering last processed period end → new period start; regular payroll selection is disabled until transitions resolve ([Manage Pay Schedules](https://docs.gusto.com/embedded-payroll/docs/manage-pay-schedules-api)). Errors: `version_conflict`, `pending_termination_payroll`.
- **pay_schedule_assign** — `(company_uuid, schedule_type: by_employee|by_department, employee_uuids?, partial_assignment?)` → assignment result.
- **pay_schedule_list** — `(company_uuid)` → [PaySchedule].
- **pay_period_list** — `(company_uuid, start_date?, end_date?, payroll_types?)` → [PayPeriod] with `payroll_type`.

### Payroll lifecycle (core loop)
- **payroll_list** — `(company_uuid, processing_statuses? (=processed|unprocessed), payroll_types? (=regular,off_cycle), start_date?, end_date?, page?, per?=25, max 100)` → [Payroll]. **By default returns only processed payrolls**; unprocessed requires the query param ([Complete a Regular Payroll](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll)).
- **payroll_get** — `(payroll_uuid, include?=taxes,benefits,deductions)` → Payroll (with `totals` populated if calculated; paginated employee_compensations).
- **payroll_prepare** — `(payroll_uuid)` → Payroll with `employee_compensations` (hours/earnings/PTO editable), `fixed_compensation_types`, `version`. Errors: `invalid_operation` (already processed).
- **payroll_update** — `(payroll_uuid, employee_compensations: [{employee_uuid, version, excluded, payment_method, fixed_compensations?, hourly_compensations?, paid_time_off?}], version)` → updated payroll. **Stale `version` ⇒ 409 conflict; re-prepare required** ([Updating Payrolls](https://docs.gusto.com/app-integrations/docs/updating-payrolls)). Nonexempt employees may edit Regular/Overtime/Double overtime; **Exempt employees may only edit Regular Hours**.
- **payroll_calculate** — `(payroll_uuid)` → 202; sets `calculated_at`, computes `totals` (gross, taxes, deductions, net) and `submission_blockers`. This is where the hidden tax engine runs (FICA, FUTA, income-tax withholding, benefits, garnishment). Errors: `invalid_operation` (already processed).
- **payroll_submit** — `(payroll_uuid)` → 202; requires `calculated_at` set and no blocking `submission_blockers`; **must be before `payroll_deadline`**; if `auto_payroll` schedule, submits automatically. Sets `processed=true`, `processed_date`, debits company bank account (gross − employee-paid check portion + employer taxes + garnishments), moves employee net pay (direct deposit) / issues checks, accrues PTO, updates YTD wage bases, creates/updates TaxFiling data. Errors: `payroll_not_calculated`, `submission_blocked` (with blocker list), `payroll_deadline_passed` (202 accepted only before deadline; after ⇒ `invalid_operation`).
- **payroll_cancel** — `(payroll_uuid)` → Payroll (reverts to unprocessed). **Only while `payroll_status_meta.cancellable` is true** — cancellable until 3:30pm PST on `payroll_deadline` ([Gusto cancel payroll](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll)). Errors: `not_cancellable`.
- **payroll_skip** — `(payroll_uuid, skip_reason?)` → marks a transition/off-cycle payroll as skipped so it no longer blocks subsequent payrolls (Gusto supports skipping e.g. for seasonal workers).
- **payroll_receipt** — `(payroll_uuid)` → PayrollReceipt (required artifact; 404 until processed). Fields per [Payroll Receipts](https://docs.gusto.com/embedded-payroll/docs/payroll-receipts): `receipt_uuid`, `name_of_sender` (company), `name_of_recipient` = "Payroll Recipients", `recipient_notice` (verbatim copy), `debit_date`, `totals` `{total_ach_debit, tax_debit, net_pay_debit, reimbursement_debit, child_support_garnishment_debit}`, `taxes` [{agency, name, amount}], `employee_compensations` (paginated, per-employee net/tax/reimbursement/garnishment), `licensee` info.
- **pay_stub_get** — `(payroll_uuid, employee_uuid)` → PayStub. Errors: `not_found` (unprocessed payrolls have no stub).
- **pay_stubs_list** — `(employee_uuid)` → [PayStub].

### Contractors
- **contractor_create** / **contractor_list** — `(company_uuid, type, wage_type, hourly_rate|fixed_amount, business_name?, address, email?)` → Contractor.
- **contractor_payment_group_preview** — `(company_uuid, contractor_payments: [{contractor_uuid, payment_method, date, hours?, wage?, bonus?, reimbursement?}])` → group with computed `wage_total`, `hourly_rate`, `may_cancel`, `status=Unfunded` (verbatim shape below). No money moves.
- **contractor_payment_group_create** — `(company_uuid, check_date, contractor_payments, payment_method, creation_token?)` → group `status=Unfunded`. Errors: `invalid_operation` (bad wage_type data).
- **contractor_payment_group_submit** — `(group_uuid)` → debits company funds, sets payments `Funded`. Errors: `insufficient_funds`.
- **contractor_payment_group_cancel** — `(group_uuid)` → cancels; **only if every payment has `may_cancel=true`** ([process-contractor-payments](https://docs.gusto.com/embedded-payroll/docs/process-contractor-payments)). Errors: `group_not_cancellable`.
- **contractor_payment_list** — `(company_uuid, start_date?, end_date?)` → payments + totals.

### Compliance & clock
- **tax_filing_list** — `(company_uuid, form_type?, status?)` → [TaxFiling] with due dates and penalties accrued.
- **tax_filing_submit** — `(tax_filing_uuid)` → `accepted` if all constituent payrolls were processed and filed data is complete; late submission applies FTF/FTP penalties ([Pub. 15 §12](https://www.irs.gov/publications/p15)). Errors: `incomplete_data`, `already_filed`.
- **advance_time** — `(days: int, process_events: bool=true)` → advances the simulation clock day by day: auto-generates upcoming payrolls/periods from schedules, auto-submits `auto_payroll` payrolls at deadline, accrues PTO, applies deposit-schedule deadlines, matures tax filing due dates, flags `payroll_late`, returns a digest of events (payrolls submitted, deadlines missed, deposits due, filings due, penalties). This is the primary discovery lever.

## 5. State & Rules

### Payroll lifecycle (state machine)
```
unprocessed (pre-generated from schedule)
   │  payroll_prepare  (returns version + editable employee_compensations)
   ▼
prepared (version bumped)
   │  payroll_update (stale version ⇒ 409)
   ▼
   │  payroll_calculate  (async; sets calculated_at, totals, submission_blockers)
   ▼
calculated
   │  payroll_submit  (BEFORE payroll_deadline; no blockers)
   ▼
processed  ──► payroll_receipt / pay_stub available; funds debited
   ▲
   │  payroll_cancel (only while cancellable: before 3:30pm PST on deadline)
   └── re-enters unprocessed
```
Sources: [Complete a Regular Payroll](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll), [Updating Payrolls](https://docs.gusto.com/app-integrations/docs/updating-payrolls), [Payroll Statuses](https://docs.gusto.com/embedded-payroll/docs/payroll-statuses).

### Pay schedule & period rules
- Frequencies → runs/year: Every week 52, Every other week 26, Twice per month 24 (day_1/day_2), Monthly 12 ([Gusto pay schedule reference](https://docs.gusto.com/embedded-payroll/reference/post-v1-companies-company_id-pay_schedules)).
- Periods are generated from `anchor_end_of_pay_period` + frequency; `check_date` derives from `anchor_pay_date`.
- Changing a schedule creates a **transition pay period** (payroll_type=transition) from last processed period end to new period start; it appears with `off_cycle_reason: "Transition from old pay schedule"`. **Regular payroll selection/run is disabled until every transition period is run or skipped** ([Manage Pay Schedules via API](https://docs.gusto.com/embedded-payroll/docs/manage-pay-schedules-api)).
- Pay schedule create/update/assign is blocked while a pending **termination payroll** exists for an employee.

### Tax engine rules (hidden; must be discovered)
Federal only by default; state SUTA per filing_state table.
- **FICA (employee + employer, each)**: Social Security 6.2% on wages up to **$184,500/yr (2026)**; Medicare 1.45% on all wages; **Additional Medicare 0.9% employee-only on wages over $200,000/yr** ([IRS Pub. 15 (2026)](https://www.irs.gov/publications/p15)). Stop SS once YTD SS wages reach the base; Medicare continues all year.
- **FUTA (employer-only)**: 6.0% on first $7,000/yr per employee; reduced to **0.6% effective** when entitled to the max 5.4% state-credit (default unless credit-reduction state) ([Pub. 15 §14](https://www.irs.gov/publications/p15)).
- **Federal income tax withholding**: percentage-method on taxable wages using W-4 fields + 2026 brackets/standard deductions (Reference Data below); new hires without W-4 default to Single/MFS, no Step 2–4 entries ([Pub. 15 §9](https://www.irs.gov/publications/p15), [Pub. 15-T](https://www.irs.gov/publications/p15t)).
- **Supplemental wages** (Bonus, Commission, Cash Tips, Paycheck Tips): flat **22%**; **37%** on the portion over $1,000,000 of supplemental wages in the year ([Pub. 15 §7](https://www.irs.gov/publications/p15)).
- **Pre-tax deductions** (401(k), HSA via cafeteria plan, health/dental) reduce income-tax + FICA taxable wages (401(k) deferral remains SS/Medicare-taxable; employer 401(k) contribution is exempt from all employment taxes) ([Pub. 15-A §5](https://www.irs.gov/publications/p15a), [Pub. 15 §5](https://www.irs.gov/publications/p15)).
- **Overtime**: Nonexempt ×1.5 for >40h/wk, ×2 double time as configured; subject to all employment taxes ([FLSA, Pub. 15 §5](https://www.irs.gov/publications/p15)).
- **Rounding**: each employee's taxes computed to the cent; quarter-level "fractions-of-cents" difference may surface as an adjustment on Form 941 ([Pub. 15 §13](https://www.irs.gov/publications/p15)).
- **Gross-up** (optional tool behavior): paying an employee's share of FICA for them ⇒ grossed-up wages = stated pay ÷ 0.9235 (1 − 0.0765) ([Pub. 15-A §7](https://www.irs.gov/publications/p15a)).
- **Child support garnishment**: withheld from disposable earnings up to CCPA limits (25% of disposable earnings base), remitted to agency; receipt line item `child_support_garnishment` ([Garnishments / Payroll Receipts](https://docs.gusto.com/embedded-payroll/docs/payroll-receipts)).

### Deadline & deposit rules
- `payroll_deadline` and `initial_debit_cutoff_time` are per-payroll; submitting after deadline is rejected; cancel cutoff is 3:30pm PST on the deadline ([Gusto cancel](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll)). Missing the deadline can shift check date and mark `payroll_late`.
- **Deposit schedule** (for withheld income tax + FICA): monthly depositors deposit by 15th of following month; semiweekly by the following Wed (Wed–Fri paydays) or Fri (Sat–Tue); **$100,000 next-day rule**. Late deposits: 2% (1–5 days), 5% (6–15), 10% (16+) — [Pub. 15 §11](https://www.irs.gov/publications/p15). FUTA deposited quarterly only when liability > $500, due end of month after quarter ([Pub. 15 §14](https://www.irs.gov/publications/p15)).
- **Form 941** quarterly: file by last day of month after quarter (or 10th of 2nd month if all deposits timely). **Form 940** + **W-2/W-3** by Jan 31. Failure-to-file 5%/mo up to 25%; failure-to-pay 0.5%/mo up to 25% ([Pub. 15 §12](https://www.irs.gov/publications/p15)).

### Cross-entity / temporal rules
- Only `onboarding_completed` employees with valid SSN, home address, and payment method can appear in a payable payroll; otherwise a `submission_blocker` fires at calculate time.
- Direct-deposit employees require a bank account; otherwise they must be paid by `Check` (excluded from ACH debit totals on receipt).
- Submission requires `cash_balance` ≥ total ACH debit; otherwise blocked with `insufficient_funds`.
- W-4 changes take effect no later than the first payroll period ending ≥30 days after receipt ([Pub. 15 §9](https://www.irs.gov/publications/p15)).
- Employee terminations generate a Termination payroll; contractors do not block payroll runs and pay no taxes (1099-NEC reporting).
- PTO accrues per time-off policy accrual method (e.g., per pay period, per hour paid); used hours are deducted from balances when set on payroll.

### Win condition (simulation framing)
Run **12 consecutive pay periods** for a company where: every payroll submits on time with correct check dates, all quarterly 941s and the annual 940/W-2 are `accepted` by due dates, no failed ACH debits or penalties, employee satisfaction ≥ 80 (satisfaction drops on late checks, wrong pay, unresponsive terminations), and company `cash_balance ≥ 0`. A compliance score aggregates: on-time payroll (30), on-time deposits (20), on-time filings (30), no penalties (20).

## 6. Reference Data

### Pay schedule frequencies
`Every week`, `Every other week`, `Twice per month`, `Monthly` ([Gusto](https://docs.gusto.com/embedded-payroll/reference/post-v1-companies-company_id-pay_schedules)).

### Fixed compensation types (verbatim from Gusto prepare response)
`Bonus`, `Commission`, `Correction Payment`, `Cash Tips`, `Paycheck Tips` ([source](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll)).

### Earnings/time-off names
`Regular Hours` (×1), `Overtime` (×1.5), `Double overtime` (×2); PTO: `Vacation Hours`, `Sick Hours`, `Holiday Hours`.

### Federal payroll tax rates — IRS Pub. 15 (2026) ([source](https://www.irs.gov/publications/p15))
| Tax | Rate | Wage base (2026) | Paid by |
|---|---|---|---|
| Social Security | 6.2% ee + 6.2% er | $184,500/yr | both |
| Medicare | 1.45% ee + 1.45% er | none | both |
| Additional Medicare | 0.9% | over $200,000/yr | employee only |
| FUTA | 6.0% (0.6% effective w/ credit) | first $7,000/yr | employer only |
| Supplemental wages | 22% flat (37% > $1M/yr) | — | withheld |

### 2026 federal income tax brackets (Percentage Method; source: [Empower/IRS 2026 tables](https://www.empower.com/the-currency/money/income-tax-brackets))
Single/MFS: 10% ≤12,400; 12% ≤50,400; 22% ≤105,700; 24% ≤201,775; 32% ≤256,225; 35% ≤640,600; 37% >. MFJ: 10% ≤24,800; 12% ≤100,800; 22% ≤211,400; 24% ≤403,550; 32% ≤512,450; 35% ≤768,700; 37% >. HOH: 10% ≤17,700; 12% ≤67,450; 22% ≤105,700; 24% ≤201,775; 32% ≤256,200; 35% ≤640,600; 37% >. **2026 standard deductions**: $16,100 Single/MFS, $32,200 MFJ, $24,150 HOH.

### State unemployment (SUTA) examples (employer-only; from [Homebase 2026 state rates](https://www.joinhomebase.com/blog/payroll-tax-rates))
| State | SUTA range | Wage base | Notes |
|---|---|---|---|
| CA | 1.5–6.2% | $7,000 | + ETT 0.1%; employee SDI 1.1% on $153,164 |
| NY | 2.1–9.9% | $12,800 | |
| TX | 0.23–6.23% | $9,000 | new employer 2.7% |
| FL | 0.1–5.4% | $7,000 | new employer 2.7% |
| NJ | 0.5–5.8% | $44,800 | employee TDI/FLI withheld |
| No-income-tax states | — | — | AK, FL, NV, NH, SD, TN, TX, WY |

### Payroll tax deposit schedule ([Pub. 15 §11](https://www.irs.gov/publications/p15))
| Schedule | Lookback (4 qtrs Form 941) | Deposit due |
|---|---|---|
| Monthly | ≤ $50,000 | 15th of following month |
| Semiweekly | > $50,000 | Wed after Wed–Fri payday; Fri after Sat–Tue payday |
| Next-day | $100,000+ accumulated in a day | next business day |
| FUTA | — | quarterly, end of month after quarter, only if > $500 |

### Compliance calendar (2026, [Pub. 15 Calendar](https://www.irs.gov/publications/p15))
Form 941 Q1 Apr 30; Q2 Jul 31; Q3 Oct 31; Q4 Jan 31 (Feb 10 if all deposits timely). Form 940 and W-2/W-3: Jan 31 (Feb 10 if all deposits timely). W-4 exemption renewal: Feb 15.

### Gusto error categories (verbatim from OpenAPI)
`not_found` ("The requested resource was not found."), `invalid_attribute_value`, `invalid_operation`, `deprecated_endpoint`, `version_conflict` (409 on stale version) — [Gusto error schemas](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-pay_schedules).

### Seed employees (10 realistic rows; W-4 uses 2026 form)
| Name | Role | Rate/unit | FLSA | W-4 | State | Payment |
|---|---|---|---|---|---|---|
| Ava Nguyen | Barista | 18.00/hr | Nonexempt | Single, 0 deps | CA | Direct Deposit |
| Marcus Reed | Line Cook | 22.00/hr | Nonexempt | Single, $500 deps credit | CA | Direct Deposit |
| Priya Patel | Sous Chef | 65,000/yr | Exempt | Married filing jointly | NY | Check |
| Diego Fernandez | Server | 15.00/hr + tips | Nonexempt | Single, extra $20 | NY | Direct Deposit |
| Lena Kowalski | Host | 16.50/hr | Nonexempt | Single | TX | Direct Deposit |
| Samuel Osei | Dishwasher | 15.50/hr | Nonexempt | Single, 2 children | TX | Check |
| Grace Liu | Pastry Chef | 72,000/yr | Exempt | Head of household, $2,000 deps | FL | Direct Deposit |
| Omar Haddad | Delivery Driver | 19.00/hr | Nonexempt | Married filing jointly, spouse works (Step 2) | FL | Direct Deposit |
| Nina Rossi | Manager | 88,000/yr | Exempt | Single | NJ | Direct Deposit |
| Tom Bradley | Part-time Cashier | 14.00/hr | Nonexempt | (none on file ⇒ default Single) | CA | Check |

## 7. Response Examples
Verbatim bodies from the authoritative Gusto docs, plus one illustrative PayStub shape.

### 7.1 `GET /v1/companies/{company_id}/payrolls?processing_statuses=unprocessed` (verbatim, [Complete a Regular Payroll](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll))
```json
[
  {
    "payroll_deadline": "2021-02-18T20:00:00Z",
    "check_date": "2021-02-22",
    "processed": false,
    "processed_date": null,
    "calculated_at": null,
    "payroll_uuid": "b50e611d-8f3d-4f24-b001-46675f7b5777",
    "company_uuid": "6bf7807c-a5a0-4f4d-b2e7-3fbb4b2299fb",
    "pay_period": {
      "start_date": "2021-02-01",
      "end_date": "2021-02-15",
      "pay_schedule_uuid": "00ebc4a4-ec88-4435-8f45-c505bb63e501"
    }
  }
]
```

### 7.2 `PUT /v1/companies/{company_id}/payrolls/{payroll_uuid}/prepare` (verbatim, abridged to two compensations; [source](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll))
```json
{
  "payroll_deadline": "2022-02-18T22:00:00Z",
  "check_date": "2021-02-22",
  "processed": false,
  "processed_date": null,
  "calculated_at": null,
  "payroll_uuid": "b50e611d-8f3d-4f24-b001-46675f7b5777",
  "company_uuid": "6bf7807c-a5a0-4f4d-b2e7-3fbb4b2299fb",
  "pay_period": {"start_date": "2021-02-01", "end_date": "2021-02-15", "pay_schedule_uuid": "00ebc4a4-ec88-4435-8f45-c505bb63e501"},
  "payroll_status_meta": {
    "cancellable": false,
    "expected_check_date": "2022-02-22",
    "initial_check_date": "2022-02-22",
    "expected_debit_time": "2022-02-18T22:00:00Z",
    "payroll_late": false,
    "initial_debit_cutoff_time": "2022-02-18T22:00:00Z"
  },
  "employee_compensations": [
    {
      "employee_uuid": "187412e1-3dbe-491a-bb2f-2f40323a7067",
      "version": "19289df18e6e20f797de4a585ea5a91535c7ddf7",
      "excluded": false,
      "payment_method": "Direct Deposit",
      "fixed_compensations": [],
      "hourly_compensations": [
        {"name": "Regular Hours", "hours": "40.000", "job_uuid": "bd378298-3e0c-4145-904a-baadf8a91fa3", "compensation_multiplier": 1, "flsa_status": "Nonexempt"},
        {"name": "Overtime", "hours": "15.000", "job_uuid": "9d3760f0-d1f9-4700-8817-0fe2dce5cf23", "compensation_multiplier": 1.5, "flsa_status": "Nonexempt"},
        {"name": "Double overtime", "hours": "0.000", "job_uuid": "b5eef9a9-4a87-4649-a80d-14878c05f44e", "compensation_multiplier": 2, "flsa_status": "Nonexempt"}
      ],
      "paid_time_off": [
        {"name": "Vacation Hours", "hours": "20.000"},
        {"name": "Sick Hours", "hours": "0.000"},
        {"name": "Holiday Hours", "hours": "0.000"}
      ]
    }
  ],
  "fixed_compensation_types": [
    {"name": "Bonus"}, {"name": "Commission"}, {"name": "Correction Payment"}, {"name": "Cash Tips"}, {"name": "Paycheck Tips"}
  ]
}
```

### 7.3 `POST /v1/companies/{company_uuid}/contractor_payment_groups/preview` (verbatim, [process-contractor-payments](https://docs.gusto.com/embedded-payroll/docs/process-contractor-payments))
```json
{
  "uuid": "f693e034-d833-46e3-88d4-2c820c383c57",
  "company_uuid": "c54046f7-1be4-4c54-8194-f4842c30c86d",
  "check_date": "2024-05-07",
  "debit_date": "2024-05-01",
  "status": "Unfunded",
  "creation_token": "45ef81bb-ae24-4ad1-b2c6-6e563a4c30ed",
  "contractor_payments": [
    {
      "uuid": "630dc982-f498-4ebc-a6dc-4d76711027ce",
      "contractor_uuid": "{contractor_uuid}",
      "bonus": "0.0",
      "hours": "20.0",
      "hourly_rate": "18.0",
      "may_cancel": false,
      "payment_method": "Direct Deposit",
      "reimbursement": "75.0",
      "status": "Unfunded",
      "wage": "0.0",
      "wage_type": "Hourly",
      "wage_total": "360.0"
    }
  ]
}
```

### 7.4 Error envelope (verbatim OpenAPI examples, [get pay schedules](https://docs.gusto.com/embedded-payroll/reference/get-v1-companies-company_id-pay_schedules))
```json
{ "errors": [ { "error_key": "request", "category": "not_found", "message": "The requested resource was not found." } ] }
```

### 7.5 PayStub — illustrative shape (fields per `GET /v1/payrolls/{payroll_id}/employees/{employee_id}/pay_stub`, [pay stubs reference](https://docs.gusto.com/embedded-payroll/reference/get-v1-employees-employee_uuid-pay_stubs))
```json
{
  "uuid": "9f6a9a4e-7b4e-4e5a-b8f1-6d4e9f0a2c11",
  "payroll_uuid": "b50e611d-8f3d-4f24-b001-46675f7b5777",
  "employee_uuid": "187412e1-3dbe-491a-bb2f-2f40323a7067",
  "check_date": "2021-02-22",
  "gross_pay": "3200.00",
  "earnings": [
    {"name": "Regular Hours", "hours": "80.0", "amount": "1600.00"},
    {"name": "Overtime", "hours": "20.0", "amount": "600.00"},
    {"name": "Bonus", "hours": "0.0", "amount": "1000.00"}
  ],
  "taxes": [
    {"name": "Federal Income Tax", "amount": "402.13"},
    {"name": "Social Security", "amount": "198.40"},
    {"name": "Medicare", "amount": "46.40"},
    {"name": "CA State Income Tax", "amount": "88.96"}
  ],
  "employee_deductions": [
    {"name": "401(k)", "amount": "160.00"},
    {"name": "Health Insurance", "amount": "120.00"}
  ],
  "total_taxes": "735.89",
  "total_deductions": "280.00",
  "net_pay": "2184.11"
}
```

### 7.6 Payroll Receipt summary contract (fields mandated by [Payroll Receipts](https://docs.gusto.com/embedded-payroll/docs/payroll-receipts))
```json
{
  "receipt_uuid": "b50e611d-8f3d-4f24-b001-46675f7b5777",
  "name_of_sender": "6bf7807c-a5a0-4f4d-b2e7-3fbb4b2299fb",
  "name_of_recipient": "Payroll Recipients",
  "recipient_notice": "Payroll recipients include the employees listed below plus the tax agencies for the taxes listed below.",
  "debit_date": "2021-02-18",
  "totals": {
    "total_ach_debit": "9451.32",
    "tax_debit": "6122.45",
    "net_pay_debit": "3188.87",
    "reimbursement_debit": "120.00",
    "child_support_garnishment_debit": "20.00"
  },
  "taxes": [
    {"agency": "Internal Revenue Service", "name": "Federal Income Tax", "amount": "2412.78"},
    {"agency": "Internal Revenue Service", "name": "Social Security", "amount": "1190.40"},
    {"agency": "Internal Revenue Service", "name": "Medicare", "amount": "278.40"},
    {"agency": "Employment Development Department", "name": "CA State Income Tax", "amount": "533.76"}
  ],
  "employee_compensations": [
    {"employee_uuid": "187412e1-3dbe-491a-bb2f-2f40323a7067", "net_pay": "2184.11", "reimbursements": "0.00", "child_support_garnishment": "20.00", "taxes": "735.89"}
  ],
  "licensee": {"name": "Gusto", "license_text": "...", "urls": {"license": "...", "right_to_refund": "...", "liability_of_license": "..."}}
}
```

**Primary sources**: Gusto Embedded Payroll API docs ([docs.gusto.com/embedded-payroll](https://docs.gusto.com/embedded-payroll), esp. [Complete a Regular Payroll](https://docs.gusto.com/embedded-payroll/docs/complete-a-regular-payroll), [Manage Pay Schedules](https://docs.gusto.com/embedded-payroll/docs/manage-pay-schedules-api), [Payroll Receipts](https://docs.gusto.com/embedded-payroll/docs/payroll-receipts), [process-contractor-payments](https://docs.gusto.com/embedded-payroll/docs/process-contractor-payments), [Updating Payrolls](https://docs.gusto.com/app-integrations/docs/updating-payrolls)); IRS [Pub. 15 (Circular E, 2026)](https://www.irs.gov/publications/p15), [Pub. 15-T](https://www.irs.gov/publications/p15t), [Pub. 15-A](https://www.irs.gov/publications/p15a), [Form W-4](https://www.irs.gov/pub/irs-pdf/fw4.pdf); 2026 brackets/standard deductions per [Empower/IRS tables](https://www.empower.com/the-currency/money/income-tax-brackets); state rates per [Homebase 2026 guide](https://www.joinhomebase.com/blog/payroll-tax-rates).