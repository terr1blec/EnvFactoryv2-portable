# Defined Contribution (401(k)) Plan Recordkeeping & Compliance Desk

## 1. Direction
A recordkeeper's operations desk for one client sponsor's 401(k) defined-contribution plan, filling the retirement/benefits-administration gap in the finance domain. It is the natural downstream consumer of the existing payroll desk (employee deferrals and employer match flow from payroll) and the upstream feeder asset base that a brokerage or treasury sits under — yet no current environment administers a retirement plan. It is self-contained: the employer, participant population, trust-asset sources, and tax authorities are all desk state.

Source documentation relied on (named, not linked): IRS annual retirement-plan limit tables ("401(k) limit increases" revenue procedure/IRS Newsroom notices for the 2025 plan year), IRC §§ 402(g), 415(c), 401(a)(17), 401(k)/401(m), 401(a)(9), 72(p), and 401(k)(12); DOL Field Assistance Bulletin 2004-02 and 29 CFR 2510.3-102 (participant-deferral remittance timing); ERISA § 404(a); SECURE Act (2019) and SECURE 2.0 Act (2022) (RMD age, Roth employer match); IRS Form 5500 annual-return instructions; and the SPARK Institute / PSCA contribution and data file standards (payroll-to-recordkeeper file field conventions).

## 2. Overview
The desk is the system of record for a single employer's 401(k) plan as administered by a third-party recordkeeper. Core resources: the **Plan** (features, eligibility, vesting schedule, match formula, limits), **Participants** (enrolled employees with deferral elections and vesting service), each participant's **Account** (source-level balances such as pre-tax deferral / Roth / employer match / rollover with a vested position), **Contributions** imported from payroll in **ContributionBatches** and remitted to the plan trust within the DOL deadline, **Loans**, **Distributions** (termination, rollover — direct and 60-day indirect, hardship, RMD, in-service, QDRO), and the derived **TestResult** (401(k)/401(m) ADP-ACP nondiscrimination) and plan-year **Statement**. Every statutory obligation is computed on demand against `DeskProfile.today` and the plan's policy windows, so the operator can, within this one desk, enroll a participant, import and remit a pay batch, apply vested/forfeiture math, issue a loan, process a rollover/termination distribution, force an RMD, run the nondiscrimination test, issue the participant statement, and prove compliance.

## 3. Entities
Only entities required by the core use cases below. Field format `name : type; constraints; default — description`. Money in USD integer cents unless an `_usd` decimal is stated; dates ISO `YYYY-MM-DD`; IDs opaque locators.

### DeskProfile (singleton)
The recordkeeper's identity, the simulated clock, the plan(s) it administers, and the policy windows every derivation reads.
- `desk_id : str` — recordkeeper identity.
- `recordkeeper_name : str` — e.g. "Crestline Retirement Services".
- `default_currency : str = "USD"`.
- `plans : [{ plan_id }]` — the plan population this desk administers.
- `today : date` — simulated current date (default `2025-07-15`).
- `business_day_holidays : [date]` — federal-holiday calendar used for business-day deadlines.
- `limit_year : int = 2025` — the IRS plan-year limit table row in force (see Reference Data).
- `rmd_age : int = 73` — SECURE 2.0 RMD age for the simulated population.
- `policy_windows : { rollover_window_days:60, loan_foreclosure_days:... }` — plan-document timers.

### Plan
The governing document features driving eligibility, vesting, match, loans, hardship, and remittance timing.
- `plan_id : str` — locator.
- `employer_name : str`, `ein : str`.
- `plan_year_start / plan_year_end : date` — plan-year span (calendar year).
- `plan_status : enum(ACTIVE, TERMINATED)`.
- `eligibility : { service_months:int, age_years:int, entry_semiannual:bool }` — first entry date after satisfying service + age (semi-annual 1/1 or 7/1 entry if configured, else monthly).
- `auto_enroll_flag : bool`, `auto_enroll_pct : pct`.
- `def_election_limits : { max_elective_pct : pct, catch_up_age : int = 50, match_cap_pct : pct }`.
- `match_formula : { type: enum(SAFE_HARBOR_BASIC, SAFE_HARBOR_ENHANCED, DOLLAR_PERCENT, MATCH_NONE), match_pct : pct, cap_pct : pct, per_pay_period : bool }` — employer match.
- `vesting_schedule : { type: enum(GRADED_2_6, CLIFF_3, CLIFF_5, IMMEDIATE), table: [year->pct] }` — applies to employer money.
- `loan_features : { max_outstanding_usd : int = 50000, vest_pct_cap : pct = 50, max_loans : int, min_amount_usd : int = 1000, default_repayment_term_months : int = 60 }`.
- `hardship_eligible : bool`, `rmd_eligible_flag : bool = true`.
- `contribution_remittance_rule : enum(SMALL_PLAN_7BD, GENERAL_15BD)` — DOL timing rule (`GENERAL_15BD` default; `SMALL_PLAN_7BD` for plans with <100 participants on the first day of the plan year).
- `prior_year_hce_adp / prior_year_hce_acp : pct(nullable)` — used for the ADP/ACP current-year limit if the plan elects that basis.
- `last_form_5500_filed_year : int` — last plan year whose Form 5500 was filed.
- `created_at / updated_at`.

### Participant
A person eligible for or enrolled in the plan.
- `participant_id : str`.
- `plan_id : str`.
- `ssn_tail : str(4)`, `first_name`, `last_name`, `date_of_birth : date`.
- `hire_date : date`, `rehire_date : date?`, `eligibility_date : date?` — set by `enroll_participant`; drives first-pay-period deferral eligibility.
- `status : enum(ACTIVE, TERMINATED, REHIRED)`.
- `termination_date : date?` — the distributable event for termination distributions.
- `years_of_vesting_service : number` — completed years credited toward the vesting schedule.
- `hce : bool` — highly compensated employee (>5% owner or $160k comp in the prior year).
- `age : int` (derived), `rmd_age_reached : bool` (derived: attained `rmd_age` by the prior calendar-year end).
- `deferral_election : { pre_tax_pct, roth_pct, catch_up_flag, effective_date }` (per-pay-period percent).
- `last_pay_date : date?` — said payroll date, used for contribution remittance math.
- `created_at / updated_at`.

### Account
The participant's trust balance, segmented by contribution source, with a vested position.
- `account_id : str`, `participant_id`, `plan_id`.
- `sources : { <source_code>: { balance_usd, vested_usd } }` — per PRE_TAX_401K, ROTH_401K, EMPLOYER_MATCH, EMPLOYER_NON_ELECTIVE, QNEC, QMAC, ROLLOVER, AFTER_TAX.
- `vested_balance_usd : int` (sum of `vested_usd`), `total_balance_usd : int`.
- `loan_outstanding_usd : int` (principal balance of open loans).
- `hardship_distributable : bool` (derived from deferral sources and plan feature).

### ContributionBatch
The payroll-to-recordkeeper import unit (per the SPARK/PSCA contribution-file convention: one record per participant per source per pay date).
- `batch_id : str`, `plan_id`.
- `payroll_date : date` — the date the contribution would otherwise have been payable to the participant (the "otherwise payable" anchor for the DOL remittance clock).
- `pay_period_end : date`.
- `total_elective_usd`, `total_match_usd`, `total_employer_usd : int`.
- `funds_remitted_on : date?` — set by `record_trust_remittance`; the basis for whether remittance was timely.
- `remittance_deadline : date` — derived at import: `SMALL_PLAN_7BD` → 7th business day after `payroll_date`; `GENERAL_15BD` → 15th business day of the month following the month of `payroll_date`.
- `status : enum(PENDING_REMITTANCE, REMITTED, REJECTED)`.
- `contributions_count : int`.

### Contribution
One participant's deferral/match credited to their account by the batch.
- `contribution_id : str`, `batch_id`, `plan_id`, `participant_id`, `account_id`.
- `source : enum` — one of the source codes above.
- `type : enum(ELECTIVE_DEFERRAL, ROTH_DEFERRAL, CATCH_UP, EMPLOYER_MATCH, EMPLOYER_NON_ELECTIVE, QNEC, QMAC)`.
- `gross_amount_usd : int`.
- `annual_additions_current : int` — running §415(c) year-to-date additions for the participant, capped at the limit-year table's annual-additions figure.
- `annual_deferral_current : int` — running §402(g) elective-deferral year-to-date total for the participant.
- `status : enum(PENDING_REMITTANCE, REMITTED, REJECTED)`.
- `rejected_reason : str?` — e.g. "HCE_OVER_402g" or "EXCEEDS_415c".

### Remittance
The recorded transfer of a batch's dollars from the employer to the plan trust (29 CFR 2510.3-102 / FAB 2004-02).
- `remittance_id : str`, `batch_id`, `plan_id`.
- `payroll_date : date`, `funds_transferred_on : date`.
- `amount_usd : int`.
- `deadline : date`, `business_days_late : int` (0 = on time).
- `status : enum(ON_TIME, LATE)`.

### Loan
A participant loan drawn from the vested account (IRC § 72(p)).
- `loan_id : str`, `participant_id`, `account_id`, `plan_id`.
- `principal_usd : int` — ≤ lesser of $50k or 50% of vested balance (reduced by the highest outstanding loan balance in the prior 12 months).
- `origination_date : date`.
- `vested_balance_at_issue_usd : int`, `vested_pct_at_issue : pct`.
- `interest_rate_pct : pct`, `term_months : int` (≤60; longer only for primary-residence).
- `payment_frequency : enum(MONTHLY, BIWEEKLY)`.
- `status : enum(ACTIVE, DUE, DEFAULT, FORECLOSED, REPAID)`.
- `unpaid_principal_usd : int`, `last_repayment_date : date?`.
- `default_date : date?`, `foreclosure_date : date?`.
- `created_at / updated_at`.

### Distribution
A payment out of the participant's account on a distributable event (termination, rollover, hardship, RMD, in-service ≥59½, QDRO, death, disability).
- `distribution_id : str`, `participant_id`, `account_id`, `plan_id`.
- `type : enum(TERMINATION, ROLLOVER_DIRECT, ROLLOVER_INDIRECT, HARDSHIP, IN_SERVICE_AGE_59_5, RMD, QDRO, DEATH, DISABILITY)`.
- `source : enum` — the source(s) drawn.
- `gross_amount_usd : int` — limited to the vested amount; non-vested employer money is forfeited first (see State & Rules).
- `federal_withholding_pct : pct` — 20% mandatory on an eligible rollover not made as a direct rollover; 10% on a distribution not made as part of a series of substantially equal payments, unless a direct rollover.
- `net_amount_usd : int` = gross − federal withholding − state withholding.
- `rollover_election : enum(NONE, DIRECT, INDIRECT_60_DAY)?`.
- `rollover_window_end : date?` — for INDIRECT, `paid_date + 60 calendar days`.
- `distributable_event_date : date` — e.g. termination date, RMD required-begin date, QDRO date.
- `status : enum(PREPARED, PENDING_ROLLOVER, PROCESSED, TAXABLE_NOT_ROLLED, VOIDED)`.
- `paid_date : date?`, `created_at / updated_at`.

### RmdProjection (computed, not stored)
Result of `compute_rmd`.
- `participant_id`, `plan_id`, `rmd_year : int`.
- `account_balance_usd : int` (prior-year-end balance), `life_expectancy_factor : number` (Uniform Lifetime Table), `rmd_amount_usd : int`, `first_year_rmd : bool`, `required_begin_date : date` (April 1 following the calendar year the participant reaches `rmd_age`), `annual_due_date : date` (Dec 31 for RMD years after the first), `satisfied_for_year : bool`, `status : enum(TAKEN, DUE, OVERDUE, NOT_YET_DUE)`.

### TestResult
Result of the 401(k)/401(m) ADP-ACP nondiscrimination test for one plan year.
- `test_id : str`, `plan_id`, `plan_year : int`.
- `hce_adp / nhce_adp / hce_acp / nhce_acp : pct`.
- `adp_limit : pct` — the greater of `2 + nhce_adp` and, where elected, the 125%/2× prior-year basis.
- `acp_limit : pct` analogous.
- `adp_result / acp_result : enum(PASS, FAIL)`.
- `status : enum(DRAFT, CERTIFIED)`.

### Statement
The participant statement issued quarterly (participant-directed plans) or annually, required within 45 days after the end of the period.
- `statement_id : str`, `plan_id`, `participant_id`, `account_id`.
- `as_of_date : date`, `type : enum(QUARTERLY, ANNUAL)`.
- `sources` snapshot, `total_balance_usd : int`, `vested_balance_usd : int`, `contributions_ytd_usd : int`, `earnings_ytd_usd : int`, `issued_date : date`, `required_by : date`.

### Deadline (derived, never stored)
- `deadline_id`, `kind : enum(CONTRIBUTION_REMITTANCE, FORM_5500, RMD, ROLLOVER_60_DAY, LOAN_REPAYMENT, LOAN_DEFAULT, VESTING, STATEMENT, ADP_TEST, CONTRIBUTION_LIMIT)`, `subject_type`, `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status : enum(OPEN, DUE, OVERDUE, SATISFIED)`, `statutory_basis`.

### ReferenceTable
Shipped controlled vocabularies and limit/rule constants (see section 6).

## 4. Tools
27 tools. Each serves discovery, a core lifecycle advance, verification, or a recovery path. Representative source operations deliberately excluded are listed at the end.

### Discovery / configuration
1. **get_desk_profile** — UC all. No params. Returns DeskProfile: identity, plans, `today`, holiday calendar, `limit_year`, `rmd_age`, policy windows. Every derivation reads this, so call first.
2. **get_reference_data** — UC all. Params `table, query, limit`. Returns one shipped code/limit table (vesting schedules, source codes, distribution type codes, loan statuses, rollover codes, withholding codes, limit_year rows, remittance rules, uniform-lifetime RMD factors). Precondition for every write.

### Plan & participant
3. **list_plans** — discover plan_ids. Params `status?, limit, offset`.
4. **get_plan** — read one Plan including eligibility, vesting, match, loan, remittance rule, limits. Params `plan_id`.
5. **list_participants** — population/work queue. Params `plan_id, status?, hce?, enrolled_only?, aged_for_rmd?, term_date_from?, limit, offset`.
6. **get_participant** — read one participant with account sources, deferral election, loans, vesting. Params `participant_id`.
7. **enroll_participant** — UC1. Params `plan_id, ssn_tail, first_name, last_name, date_of_birth, hire_date, deferral_election{pre_tax_pct, roth_pct, catch_up_flag}`. Validates age/service eligibility against the plan's `eligibility`; computes `eligibility_date`; casts the deferral election (subject to `def_election_limits`, cap for HCE if over `hce`); opens the Account with zero balances. Returns the participant.
8. **update_deferral_election** — UC1. Params `participant_id, pre_tax_pct?, roth_pct?, catch_up_flag?, effective_date`. Validates limit for HCE participants (elective deferral percent that would exceed §402(g) is rejected); effective-dated. Returns updated election.

### Contributions (import, allocate, remit)
9. **record_contribution_batch** — UC2. Params `plan_id, payroll_date, pay_period_end, contributions:[{participant_id, type, source, gross_amount_usd}]`. Imports the SPARK/PSCA-format payroll file: validates each contribution against the running §402(g) deferral cap and §415(c) annual-additions cap (rejecting HCE/over-limit lines), computes the match owed per the plan's `match_formula`, credits each participant Account's source balances, creates the ContributionBatch with `status=PENDING_REMITTANCE` and derives `remittance_deadline` from the plan's `contribution_remittance_rule`. Returns the batch with per-participant contributions.
10. **list_contributions** — UC2. Params `plan_id?, participant_id?, batch_id?, status?, payroll_date_from?, payroll_date_to?, limit, offset`. List/pagination envelope.
11. **get_contribution** — UC2 verification. Params `contribution_id`.
12. **record_trust_remittance** — UC2. Params `batch_id, funds_transferred_on`. Moves the batch PENDING→REMITTED, sets `funds_remitted_on`, creates the Remittance, and computes `business_days_late` vs the derived `remittance_deadline` (0 = on time). The pivotal advance that settles the batch's money into the plan trust within the DOL window.
13. **list_remittances** — UC2. Params `plan_id?, batch_id?, status?`. Audit of remittances with deadline/late flags.

### Vesting & forfeitures
14. **set_vesting_service** — UC3. Params `participant_id, years_of_vesting_service, as_of`. Adds credited service; recomputes the vested percentage per the plan's `vesting_schedule` and re-derives each employer source's `vested_usd`. Used after a plan-year end or years-of-service event.
15. **apply_forfeiture** — UC3. Params `participant_id, source, amount_usd, reason`. Forfeits non-vested employer money (on termination/resigned/zero-vested employer source) and either reallocates it among remaining participants per the plan's forfeiture provision or holds it as plan forfeiture balance. Returns the forfeiture ledger effect.

### Loans
16. **create_participant_loan** — UC4. Params `participant_id, principal_usd, interest_rate_pct, term_months, payment_frequency, origination_date`. Validates against §72(p): principal ≤ lesser of $50k or 50% of vested balance (reduced by highest outstanding balance in prior 12 months), ≤ `max_loans`, term ≤60 months (primary-residence exempted). Opens the loan ACTIVE and reduces the account's available vested loan capacity.
17. **record_loan_repayment** — UC4. Params `loan_id, payment_date, principal_paid_usd, interest_paid_usd`. Applies a payroll-deduction repayment; reduces `unpaid_principal_usd`; moves the loan toward `REPAID`; enforces the 5-year amortization and the deemed-distribution/default branch if repayments miss the schedule.
18. **list_participant_loans** — UC4. Params `participant_id, status?`. Queue/audit of loans.

### Distributions & rollovers
19. **create_distribution** — UC5/UC6. Params `participant_id, type, source, gross_amount_usd, rollover_election, distributable_event_date`. Validates the event is distributable (termination date for TERMINATION; age≥59½ for IN_SERVICE; RMD due for RMD; QDRO document for QDRO), limits gross to the vested amount, computes mandatory 20% federal withholding on non-direct rollovers (and 10% on a non-series distribution), forfeits non-vested employer money first, and creates the distribution PREPARED (or PENDING_ROLLOVER with a 60-day window for INDIRECT).
20. **process_distribution** — UC5/UC6. Params `distribution_id, paid_date`. Cuts the payment: posts `net_amount_usd`, marks PROCESSED, reduces the account source balances and vested balances. For a DIRECT rollover moves it immediately to an eligible-rollover destination; for INDIRECT opens the `rollover_window_end = paid_date + 60 days`. Returns the paid distribution.
21. **record_rollover_election** — UC5 (recovery). Params `distribution_id, rolled_over_on_date, amount_rolled_usd`. For an INDIRECT distribution, records that the participant reinvested within 60 days: marks the distribution ROLLOVER-complete (not taxable). If called after the 60-day window, marks TAXABLE_NOT_ROLLED.
22. **list_distributions** — UC5/UC6. Params `participant_id, type?, status?, rollover_complete?`. Queue/audit incl. rollover windows.

### RMD
23. **compute_rmd** — UC6. Params `participant_id, rmd_year?`. Computes the RMD projection for the participant: prior-year-end account balance ÷ the Uniform Lifetime Table life-expectancy factor, first-year `required_begin_date` = April 1 following the year the participant reaches `rmd_age`, subsequent `annual_due_date` = Dec 31 of `rmd_year`; can be satisfied by an RMD distribution. Returns the RmdProjection + the deadline row.

### Testing, statements, compliance
24. **run_adp_test** — UC7. Params `plan_id, plan_year`. Computes the ADP for HCEs and NHCEs from the year's deferral contributions and comp, applies the 401(k)(3) limit (`hce_adp ≤ nhce_adp + 2`, or the elected prior-year basis), computes the ACP for match, and returns the TestResult (PASS/FAIL per test). The desk surfaces the corrective-action branch (excess contributions) in the result.
25. **prepare_plan_statement** — UC7. Params `participant_id, as_of_date, type=QUARTERLY|ANNUAL`. Generates the Statement snapshot required to be furnished within 45 days after period end; sets `required_by = as_of_date + 45 days`.
26. **list_deadlines** — all UCs. Params `kind?, plan_id?, participant_id?, due_from?, due_to?, status?, horizon_days, include_overdue, limit`. Derives the full dated-obligation inventory on demand against `today`: CONTRIBUTION_REMITTANCE (per batch), FORM_5500 (July 31 following plan-year end), RMD, ROLLOVER_60_DAY, LOAN_REPAYMENT/DEFAULT, STATEMENT, ADP_TEST, CONTRIBUTION_LIMIT.
27. **check_plan_compliance** — UC8. Params `plan_id?, participant_id?, as_of_date?`. Sweeps every clock and cross-checks: contributions remitted within the DOL window; Form 5500 filed by the 7th-month deadline; each RMD satisfied; indirect rollovers completed within 60 days; loans amortizing (no deemed distributions unprocessed); ADP/ACP tested and within limit; participant statements furnished within 45 days; no §402(g)/§415(c) over-limits. Returns violations/warnings with citations and remedies.

**Excluded as redundant or peripheral** (from the broader recordkeeping surface): thin getters (`get_loan`, `get_distribution`, `get_vesting_schedule`), plan-adoption/plan-amendment/restatement wiring, bulk participant-import CSV upload, the investment-fund transfer / participant-directed trading desk (that belongs to an investments environment), plan-to-plan transfer (spinoff/merger) files, §5500 e-filing transport (filing deadline is surfaced as a deadline; filing itself is a plan-accounting detail), and the Voluntary Correction Program submission.

## 5. State & Rules
Lifecycles and the temporal rules that bind every state advance, all derived against `DeskProfile.today` and the plan's `business_day_holidays`.

- **Contribution remittance (DOL, 29 CFR 2510.3-102 / FAB 2004-02).** On `record_contribution_batch`, `remittance_deadline` is derived from `payroll_date`: `GENERAL_15BD` = the 15th business day of the month following the month in which the contribution would otherwise have been payable; `SMALL_PLAN_7BD` = the 7th business day after the otherwise-payable date. A batch is compliant only if `record_trust_remittance` sets `funds_remitted_on.rule_status=ON_TIME`. Late remittance is a DOL prohibited-transaction-grade violation surfaced by `check_plan_compliance`.
- **Contribution limits.** Elective deferrals stop at §402(g) ($23,500 for 2025, plus $7,500 catch-up for age ≥50 line); annual additions stop at §415(c) ($70,000 for 2025); compensation recognized caps at §401(a)(17) ($350,000). `record_contribution_batch` rejects over-limit lines with `rejected_reason`, and the running counters on Contribution drive `CONTRIBUTION_LIMIT` deadlines.
- **Vesting.** Employer sources vest per the plan's `vesting_schedule` (sample: `GRADED_2_6` 0/20/40/60/80/100 at years 1–6, or `CLIFF_3` 0/0/100). `set_vesting_service` re-derives `vested_usd`; only vested amounts are distributable; non-vested employer money converts to a forfeiture at termination (via `apply_forfeiture`) which may be reallocated.
- **Loan lifecycle (IRC § 72(p)).** Origination capped at lesser of $50k or 50% of vested balance (net of the highest outstanding balance in the prior 12 months), term ≤60 months (longer only for primary residence), repayments via payroll on schedule. A missed repayment moves ACTIVE→DUE; persistent non-payment (plan-document window, default 90 days) moves DUE→DEFAULT (deemed distribution — creates a taxable distribution), then FORECLOSED against the account balance.
- **Distribution / rollover lifecycle.** Only a distributable event opens a distribution (termination after `termination_date`, age ≥59½ in-service, RMD due, QDRO, death, disability). Non-direct rollovers carry mandatory 20% federal withholding (plus 10% for a non-series distribution unless a direct rollover). An `INDIRECT_60_DAY` distribution must be reinvested within 60 calendar days of `paid_date` (`record_rollover_election`); after the window it becomes `TAXABLE_NOT_ROLLED`. RMD money is not eligible for rollover.
- **RMD (IRC § 401(a)(9), SECURE & SECURE 2.0).** A participant whose attained age reaches `rmd_age` (73) by the prior calendar-year end must begin RMDs: first-year required-begin date is **April 1** of the year following the year they attain `rmd_age`; every later year's RMD is due **Dec 31** of that year. `compute_rmd` derives both dates and the amount (prior-year-end balance ÷ Uniform Lifetime Table factor). An RMD not satisfied by its due date is `OVERDUE`.
- **ADP/ACP nondiscrimination (IRC § 401(k)/401(m)).** After each plan year, `run_adp_test` computes the HCE and NHCE deferral/match percentages; a test passes if `hce ≤ nhce + 2` (three-part safe harbor alternative recognized, or the plan's elected prior-year basis). A failing ADP test surfaces excess contributions that must be corrected (refunded/corrected distributions) — surfaced as a TEST_RESULT obligation.
- **Participant statement.** Furnished quarterly for participant-directed plans, within 45 days after quarter end (`required_by = as_of_date + 45 days`).
- **Form 5500.** Annual return due by the last day of the 7th month after plan-year end (July 31 for a calendar-year plan), extended to Oct 15 on filing extension; surfaced as `FORM_5500` in `list_deadlines`.
- **Eligibility entry.** A participant is eligible after meeting the plan's `service_months` and `age_years`; `enroll_participant` sets `eligibility_date` as the first entry date on or after satisfying both (semi-annual entry if configured) and rejects enrollment before it.
- **HCE.** A participant with comp > the `hce_threshold` ($160,000 for 2025) or >5% owner is `hce=true`; HCE deferral/matches are the tested group in ADP/ACP.

## 6. Reference Data
Shipped lookup tables (10–20 entries each), per the plan's policy and the IRS/DOL sources.

**vesting_schedules** — `GRADED_2_6` 0/20/40/60/80/100 (y1–6); `CLIFF_3` 0/0/100; `CLIFF_5` 0/0/0/0/100; `IMMEDIATE` 100.

**contribution_source_codes** — `PRE_TAX_401K`, `ROTH_401K`, `CATCH_UP`, `EMPLOYER_MATCH`, `EMPLOYER_NON_ELECTIVE`, `QNEC`, `QMAC`, `ROLLOVER`, `AFTER_TAX`.

**distribution_type_codes** — `TERMINATION`, `ROLLOVER_DIRECT`, `ROLLOVER_INDIRECT`, `HARDSHIP`, `IN_SERVICE_AGE_59_5`, `RMD`, `QDRO`, `DEATH`, `DISABILITY`.

**loan_status_codes** — `ACTIVE`, `DUE`, `DEFAULT`, `FORECLOSED`, `REPAID`.

**rollover_election_codes** — `NONE`, `DIRECT`, `INDIRECT_60_DAY`.

**withholding_codes** — `MANDATORY_20` (non-direct eligible rollover), `PREMATURE_10` (before 59½ unless SEPP), `STATE_DEFAULT`, `NONE` (direct rollover / after-tax basis).

**remittance_rules** — `GENERAL_15BD` (15th business day of following month, DOL 2510.3-102); `SMALL_PLAN_7BD` (7 business days, plan with <100 participants on first day of plan year).

**limit_year** (IRS 2025 plan-year table) — `elective_deferral:23500`, `catch_up:7500`, `annual_additions_415c:70000`, `comp_cap_401a17:350000`, `hce_threshold:160000`. (Rows for 2024: 23000/7500/69000/345000/150000 also shipped for term-dated comparisons.)

**match_formula_codes** — `SAFE_HARBOR_BASIC` (100% up to 3% + 50% of 3–5%), `SAFE_HARBOR_ENHANCED`, `DOLLAR_PERCENT`, `MATCH_NONE`.

**uniform_lifetime_rmd_factors** (IRC 401(a)(9) Uniform Lifetime Table excerpt) — age 72:27.4, 73:26.5, 74:25.5, 75:24.6, 76:23.7, 77:22.9, 78:22.0, 79:21.1, 80:20.2.

**participant_status_codes** — `ACTIVE`, `TERMINATED`, `REHIRED`.

**deadline_kind_codes** — `CONTRIBUTION_REMITTANCE`, `FORM_5500`, `RMD`, `ROLLOVER_60_DAY`, `LOAN_REPAYMENT`, `LOAN_DEFAULT`, `STATEMENT`, `ADP_TEST`, `CONTRIBUTION_LIMIT`.

## 7. Response Examples
Bodies follow the desk's API convention (snake_case, opaque locators, money in integer USD-cents fields suffixed `_usd` where decimal-year limits apply, dates ISO). These are the shapes the 27 tools return.

**Success — `get_participant`:**
```json
{
  "participant_id": "part_01JQX8K2RTF4",
  "plan_id": "plan_01JQA7W3L9Z2",
  "ssn_tail": "4321",
  "first_name": "Ana",
  "last_name": "Rivera",
  "date_of_birth": "1976-04-12",
  "hire_date": "2019-02-04",
  "eligibility_date": "2019-08-01",
  "status": "ACTIVE",
  "termination_date": null,
  "years_of_vesting_service": 6.0,
  "hce": false,
  "age": 49,
  "rmd_age_reached": false,
  "deferral_election": {
    "pre_tax_pct": 6.0,
    "roth_pct": 2.0,
    "catch_up_flag": false,
    "effective_date": "2025-01-01"
  },
  "last_pay_date": "2025-07-11",
  "account": {
    "account_id": "acct_01JQX8K2X1P9",
    "sources": {
      "PRE_TAX_401K": { "balance_usd": 14520.34, "vested_usd": 14520.34 },
      "EMPLOYER_MATCH": { "balance_usd": 6230.11, "vested_usd": 3110.55 },
      "ROLLOVER": { "balance_usd": 11200.00, "vested_usd": 11200.00 }
    },
    "vested_balance_usd": 28830.89,
    "total_balance_usd": 31950.45,
    "loan_outstanding_usd": 4120.75
  },
  "created_at": "2019-07-01T09:04:11Z",
  "updated_at": "2025-07-11T18:22:03Z"
}
```

**Success — `record_contribution_batch`** (per SPARK/PSCA contribution-file convention; shows derived remittance window and limit checks):
```json
{
  "batch_id": "batch_01JQZLX7MR42",
  "plan_id": "plan_01JQA7W3L9Z2",
  "payroll_date": "2025-07-11",
  "pay_period_end": "2025-07-04",
  "remittance_deadline": "2025-08-15",
  "remittance_rule": "GENERAL_15BD",
  "total_elective_usd": 24830.50,
  "total_match_usd": 6210.00,
  "total_employer_usd": 0,
  "status": "PENDING_REMITTANCE",
  "contributions_count": 48,
  "contributions": [
    {
      "contribution_id": "contr_01JQZLX8QQ12",
      "participant_id": "part_01JQX8K2RTF4",
      "source": "PRE_TAX_401K",
      "type": "ELECTIVE_DEFERRAL",
      "gross_amount_usd": 312.40,
      "annual_deferral_current": 4056.20,
      "annual_additions_current": 4320.10,
      "status": "PENDING_REMITTANCE"
    },
    {
      "contribution_id": "contr_01JQZLX8QR33",
      "participant_id": "part_01JQX8K2RTF4",
      "source": "EMPLOYER_MATCH",
      "type": "EMPLOYER_MATCH",
      "gross_amount_usd": 156.20,
      "annual_additions_current": 4476.30,
      "status": "PENDING_REMITTANCE"
    },
    {
      "contribution_id": "contr_01JQZLX8QD19",
      "participant_id": "part_01JQX8M51B07",
      "source": "PRE_TAX_401K",
      "type": "ELECTIVE_DEFERRAL",
      "gross_amount_usd": 0,
      "rejected_reason": "OVER_402G",
      "status": "REJECTED"
    }
  ]
}
```

**List/pagination envelope — `list_contributions`** (also the envelope for `list_participants`, `list_remittances`, `list_participant_loans`, `list_distributions`, `list_deadlines`):
```json
{
  "object": "list",
  "data": [
    {
      "contribution_id": "contr_01JQZLX8QQ12",
      "participant_id": "part_01JQX8K2RTF4",
      "plan_id": "plan_01JQA7W3L9Z2",
      "payroll_date": "2025-07-11",
      "pay_period_end": "2025-07-04",
      "type": "ELECTIVE_DEFERRAL",
      "source": "PRE_TAX_401K",
      "gross_amount_usd": 312.40,
      "batch_id": "batch_01JQZLX7MR42",
      "status": "PENDING_REMITTANCE"
    }
  ],
  "has_more": true,
  "total_count": 1240
}
```

**Error envelope** (used by every mutation when validation fails; shape follows the desk's API error convention):
```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "not_vested_for_distribution",
    "message": "Participant part_01JQX8K2RTF4 is 50% vested in source EMPLOYER_MATCH; a distribution request of 2000.00 exceeds the 3110.55 vested amount. Reduce the requested amount or forfeit the non-vested employer money first (apply_forfeiture).",
    "param": "gross_amount_usd",
    "request_id": "req_01JQZXN9PD63"
  }
}
```
Other representative error codes: `over_402g_limit`, `over_415c_limit`, `below_hce_participation`, `not_distributable_event`, `rmd_overdue_first`, `outside_rollover_window`, `loan_over_50pct_vested`, `loan_over_50000`, `batch_late_remittance`, `ineligible_for_enrollment`.