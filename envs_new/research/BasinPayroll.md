## 1. Direction

**BasinPayroll** is the payroll-implementation console for Juniper Works LLC (JW-0142) during the fall 2026 Walla Walla production ramp. It fills the outsourced payroll-administration gap: it receives versioned payroll-setup and termination wires, creates or closes the local payroll record, computes first and final pay dates, and returns versioned confirmations.

## 2. Overview

The signed-in operator is a payroll implementation specialist at Basin Payroll, Juniper Works’ payroll service provider. Two connected workflows are in scope: (1) onboard a hired employee from a received payroll setup, assign a payroll ID, derive the first pay date from the employer’s pay schedule, and export a `SETUP_COMPLETE`, `PENDING`, or `REJECTED` confirmation; and (2) close payroll from a received termination notice, validate the final pay date against Washington’s next-regular-payday rule, compute the final pay amount from the local payroll worksheet, and export a `TERMINATED`, `PENDING`, `REJECTED`, or `CANCELLED` confirmation. Washington requires a regular scheduled payday at least monthly, and final wages are due at the end of the established pay period—enforced by L&I as on or before the next regularly scheduled payday ([L&I, Getting Paid](https://www.lni.wa.gov/workers-rights/wages/getting-paid/); [RCW 49.48.010](https://app.leg.wa.gov/RCW/default.aspx?cite=49.48.010)).

BasinPayroll has no published vendor API specification. The wire keys and enums are fixed by the supplied shared contract; local behavior below is a business-process adaptation, not a vendor endpoint. The console does not own the offer, candidate/employee master, screening, occupational health, IT access, tax filing, payment disbursement, benefits, or I-9. At `2026-08-03T16:00:00Z` it holds reference rows only: no payroll setup, payroll record, payroll confirmation, termination notice, or termination confirmation. The supplied `PAY-2026-0037`/`PCF-2026-0037` and `TRM-2026-0004`/`TCF-2026-0004` wires are illustrative future records, not opening state.

## 3. Entities

### ReceivedPayrollSetupVersion

Immutable verbatim copy of each Juniper Works `payroll_setup` wire; keys and nullability are exactly those in the shared contract. It is the sole authority for creating or correcting a payroll record—BasinPayroll does not read the cited Juniper Works offer.

Consequential values: `payroll_setup_id` and `version` identify the setup family; `supersedes_version` is null only for version 1 and otherwise names the immediately prior setup version. `employer_id` must be `JW-0142`; `employee_id` and `candidate_id` are identity-bearing; `offer_id`/`offer_version` are received assertions; `position_code`, `site_code`, and `cost_center` must match local reference rows; `pay_type` is `HOURLY` or `SALARY`; exactly one of `hourly_rate` (USD/hour) and `annual_salary` (USD/year) is non-null; `flsa_status` is `NON_EXEMPT` or `EXEMPT`; `pay_frequency` is `BIWEEKLY` or `SEMIMONTHLY`; `start_date` is a local calendar date; `requested_at` is a timezone-aware instant; `status` is `SUBMITTED` or `CANCELLED`. No field is null. Add local `received_at`.

A correction is a new version of the same `payroll_setup_id`; a cancellation is a new `CANCELLED` version. A cancellation is not a termination and cannot close an already-active payroll record.

### PayrollRecord

BasinPayroll-local record created only after a valid `SUBMITTED` payroll setup is received. It persists across setup corrections and links the received setup to the exported confirmation. The local `payroll_id` is provider-allocated and stable; the example `PR-0142-0214` is illustrative, not a derivation rule.

Consequential local fields: `payroll_id`, `payroll_setup_id`, `current_setup_version`, `employee_id`, `candidate_id`, `offer_id`/`offer_version`, position/site/cost-center, pay type, rate fields, FLSA status, pay frequency, `start_date`, derived `first_pay_date`, lifecycle state, and termination linkage. It does not exist at opening. A payroll record is not proof that the employee started work, completed I-9, or received pay.

### PayrollConfirmationVersion

Immutable exported `payroll_confirmation` wire. Consequential values: `payroll_confirmation_id` and its own `version`/`supersedes_version`; `payroll_setup_id` and the relied-on `setup_version`; employer/employee; provider `payroll_id`; `first_pay_date`; `pay_frequency`; `completed_at`; `exception_note`; `status`. `completed_at` is BasinPayroll’s processing-completion instant, not the pay date and not evidence of disbursement. `SETUP_COMPLETE` requires a null `exception_note`; `PENDING` and `REJECTED` require a non-null note. The enum has no `CANCELLED`; `TERMINATED` is reserved for a termination notice.

A correction keeps the same `payroll_confirmation_id`, uses a higher version naming its predecessor, and updates `setup_version` only when the underlying setup version changed.

### ReceivedTerminationNoticeVersion

Immutable verbatim copy of each Juniper Works `termination_notice` wire. It is the sole authority for closing payroll; BasinPayroll does not read Juniper Works’ termination table.

Consequential values: `termination_notice_id` and its own version family; `termination_id`/`termination_version` name the producer’s local termination record; `employee_id`; `last_working_day`; `reason_code` (`VOLUNTARY`, `INVOLUNTARY`, `RETIREMENT`, `END_OF_ASSIGNMENT`); proposed `final_pay_date`; `requested_at`; `status` (`SUBMITTED` or `CANCELLED`). No field is null. Add local `received_at`. A correction is a new version of the same notice ID; a cancellation is a new `CANCELLED` version.

### TerminationConfirmationVersion

Immutable exported `termination_confirmation` wire. Consequential values: `termination_confirmation_id` and its own version family; `termination_notice_id` and relied-on `notice_version`; provider `payroll_id`; `final_pay_date`; `final_pay_amount`; `completed_at`; `exception_note`; `status`. `TERMINATED` requires a non-null `final_pay_amount` and null exception note. `PENDING` and `REJECTED` require a non-null exception note and may have a null amount. `CANCELLED` is supported but its exception-note/amount nullability is not specified by the shared facts; leave that to Draft rather than adding contract fields. `completed_at` is processing completion, not proof of payment.

A correction keeps the same `termination_confirmation_id`, uses a higher version naming its predecessor, and updates `notice_version` only when the underlying notice version changed.

### PaySchedule / PayPeriod (local reference)

BasinPayroll’s pay calendar: frequency, anchor pay date, anchor period end, period start/end, and pay date. It is used to derive `first_pay_date` and the lawful ceiling for `final_pay_date`. Public payroll platforms model this with a frequency and an anchor pay date ([Gusto, Create a pay schedule](https://docs.gusto.com/embedded-payroll/docs/create-a-pay-schedule)); this is design evidence, not BasinPayroll’s contract. Assignment of an employee/site to a schedule is a local configuration choice.

### FinalPayWorksheet (local, non-wire)

A local computation record for termination pay because the termination notice carries no hours, earnings, leave balances, or deductions. It records the pay inputs used, the computed USD `final_pay_amount`, and its status. Draft may model this as a worksheet, a payroll-record snapshot, or equivalent; the wire does not supply these inputs.

## 4. Tools

The final tool names and signatures belong to Draft. The required capabilities are:

- **Receive a payroll setup.** Accept the exact shared `payroll_setup` keys. Store every version verbatim; verify version/supersedes, employer, reference codes, rate exclusivity, enum values, and identity consistency. A valid first `SUBMITTED` version creates a pending local payroll record and computes a provisional `first_pay_date`; it does not itself export a confirmation. Refuse an exact duplicate import without any write, a same-version/different-payload conflict, a supersedes mismatch, an unknown site/position/cost-center/frequency, an identity change on an existing setup ID, and a setup ID already terminated. A `CANCELLED` version before payroll activation closes the pending case; after a `SETUP_COMPLETE` confirmation it is refused and a termination notice is required.

- **Prepare and export payroll confirmation.** Use the current setup version and local payroll record. Require a configured pay schedule; compute `first_pay_date`, assign/retain `payroll_id`, and choose `SETUP_COMPLETE`, `PENDING`, or `REJECTED` from readiness. `PENDING`/`REJECTED` need an exception note. Export version 1, or a new version of the same `payroll_confirmation_id` after a setup correction or a BasinPayroll calculation correction. Refuse a stale setup version, a cancelled setup, or a terminated payroll record.

- **Receive a termination notice.** Accept the exact shared `termination_notice` keys and store every version verbatim. Require an active payroll record matching `employee_id` and `candidate_id`; verify version/supersedes, `termination_id`/`termination_version` consistency, `last_working_day >= start_date`, reason enum, and `final_pay_date`. Compute the scheduled final-pay ceiling; a notice date after that ceiling or before `last_working_day` is not silently rewritten—it becomes a `PENDING` or `REJECTED` confirmation with an exception and a corrected notice as the recovery path. A `CANCELLED` version before termination closure cancels the case.

- **Prepare and export termination confirmation.** Use the current notice and payroll record. Compute/validate `final_pay_date`, compute `final_pay_amount` from the local worksheet, and emit `TERMINATED`, `PENDING`, `REJECTED`, or `CANCELLED`. `TERMINATED` requires an amount and a null exception note. A missing worksheet, missing payroll record, noncompliant date, or already-passed regular payday yields `PENDING`/`REJECTED` with a note, not a fabricated amount.

- **Prepare a confirmation correction.** Create a new version of the same confirmation ID when a setup/termination correction changes the relied-on version, or when BasinPayroll corrects its own date/amount/completion error. The new version names its prior confirmation version and sets `setup_version`/`notice_version` to the currently relied-on source version. Refuse a correction with no prior version or an identity change that would require a different business ID.

- **Read/list received and exported records.** Public readback must retain all wire values plus local `received_at`/`exported_at`, currentness, and superseded-by information. Support lookup by business ID/version, employee/candidate, status, and receipt/export window. Lists paginate; envelopes and local error shapes are Draft’s choice. An exact duplicate import returns a native error without a write; a no-op receipt is not a refusal.

- **Read reference data.** Expose employer, sites, positions, cost centers, pay frequencies, pay schedules, reason codes, and the local policy rows used to check Washington timing and FLSA handling.

- **Discard an unsent confirmation draft, if Draft uses drafts.** Drafts are editable/discardable local objects and never appear in wire history.

## 5. State & Rules

### Opening and time

The console opens at `2026-08-03T16:00:00Z` (09:00 America/Los_Angeles) with reference rows only. `PAY-2026-0037`, `PCF-2026-0037`, `TRM-2026-0004`, and `TCF-2026-0004` are not present. No payroll record exists until a valid setup is imported. The opening candidate `CAND-2026-0142` and offer `OFR-2026-0087` are not payroll records in this console.

### Version identity and currentness

Each wire family has its own business ID and version family. `payroll_setup_id`, `payroll_confirmation_id`, `termination_notice_id`, and `termination_confirmation_id` do not supersede one another. A confirmation’s `supersedes_version` names its own prior confirmation version, while `setup_version` or `notice_version` names the source wire version relied on. This distinction must be preserved in every correction. Currentness is the highest version received for that business ID; versions are immutable and never deleted. A lower version received after a higher one may be retained as history but cannot become current. A version collision with different payload, or a `supersedes_version` that is not the immediately prior version, is refused.

### Payroll setup eligibility and first pay date

A payroll record may be created only from a `SUBMITTED` setup whose employer, site, position, cost center, pay type, FLSA status, and frequency are valid and whose rate fields are exactly one non-null. The cited `offer_id`/`offer_version` are not verified against Juniper Works; they are received assertions. BasinPayroll does not check screening reports, fitness determinations, IT access, or I-9. A setup is not a hiring decision and a `SETUP_COMPLETE` confirmation is not proof of work authorization or actual work.

`first_pay_date` is the pay date for the first pay period containing `start_date`—i.e., the scheduled payday after that period ends—not necessarily the start date itself. The example `start_date=2026-08-24` and `first_pay_date=2026-09-04` is consistent with a biweekly schedule whose period ending 2026-08-30 is paid 2026-09-04. This is a local pay-calendar rule. The first pay date must be on or after `start_date` and must not exceed Washington’s at-least-monthly payday requirement; a missing schedule blocks the confirmation rather than producing a guessed date ([L&I, Getting Paid](https://www.lni.wa.gov/workers-rights/wages/getting-paid/)).

### Pay type, FLSA status, and overtime

`pay_type` and `flsa_status` are independent employer assertions; BasinPayroll records them and does not classify the employee. A `NON_EXEMPT` employee is generally entitled to overtime at not less than 1.5 times the regular rate for hours over 40 in a workweek ([DOL Fact Sheet #23](https://www.dol.gov/agencies/whd/fact-sheets/23-flsa-overtime-pay); [L&I, Overtime](https://www.lni.wa.gov/workers-rights/wages/overtime/)). An `EXEMPT` salaried employee is generally paid on a salary basis and must receive the full salary for any week in which the employee performs any work, subject to regulatory exceptions ([29 C.F.R. § 541.602(a)](https://www.law.cornell.edu/cfr/text/29/541.602)). Washington’s 2026 salary threshold for executive, administrative, and professional exemptions is listed by L&I at $1,541.70 per week ([L&I, Changes to overtime rules](https://www.lni.wa.gov/workers-rights/wages/overtime/changes-to-overtime-rules)). That threshold is reference information, not a BasinPayroll eligibility gate: BasinPayroll does not know the employee’s duties or exemption category and must not reject a setup solely because `pay_type=HOURLY` and `flsa_status=EXEMPT`, or because a salary is below the threshold.

### Termination eligibility and final pay date

A termination notice is actionable only for an active payroll record matching the employee and candidate. `last_working_day` cannot precede the payroll record’s `start_date`. Washington treats discharge and voluntary withdrawal the same for final-pay timing: wages are due at the end of the established pay period, enforced as on or before the next regularly scheduled payday ([RCW 49.48.010(2)](https://app.leg.wa.gov/RCW/default.aspx?cite=49.48.010); [L&I, Getting Paid](https://www.lni.wa.gov/workers-rights/wages/getting-paid/)). `reason_code` therefore does not switch the timing rule; it is recorded for reporting and for any employer-specific benefit policy.

BasinPayroll computes the scheduled ceiling as the pay date for the pay period containing `last_working_day`. The notice’s proposed `final_pay_date` is accepted if it is on or after `last_working_day` and on or before that ceiling. A later date is a `PENDING`/`REJECTED` exception requiring a corrected notice; an earlier date is permissible if it is not before `last_working_day`. If the regular payday has already passed when the notice is received, the confirmation is `PENDING`/`REJECTED` with an exception that manual off-cycle handling is required; this wire has no off-cycle payroll field. The example `last_working_day=2026-09-18` and `final_pay_date=2026-09-25` is consistent with the next regular payday after the period containing 2026-09-18.

Final pay must not be withheld because IT equipment, keys, uniforms, or tools have not been returned ([L&I, Getting Paid](https://www.lni.wa.gov/workers-rights/wages/getting-paid/)). BasinPayroll does not receive BlueDoorIT custody records and must not condition a termination confirmation on them.

### Final pay amount

The termination notice contains no hours, earnings, leave balance, or deductions, so `final_pay_amount` cannot be derived from the wire alone. BasinPayroll must use its local payroll record and a final-pay worksheet: regular wages through `last_working_day`, overtime for non-exempt hours over 40 in each workweek, additional authorized earnings, and only deductions required by law or specifically agreed ([RCW 49.48.010(3)](https://app.leg.wa.gov/RCW/default.aspx?cite=49.48.010)). For exempt salaried employees, do not automatically prorate the final week by hours; the salary-basis rule generally requires the full salary for any week in which work was performed, subject to exceptions. Washington does not require vacation, personal-holiday, or severance payout; include such amounts only when the employer’s pay policy/worksheet authorizes them ([L&I, Getting Paid](https://www.lni.wa.gov/workers-rights/wages/getting-paid/); [L&I, Holiday, Vacation & Bereavement Leave](https://www.lni.wa.gov/workers-rights/leave/holiday-vacation-bereavement-leave)). The contract does not specify whether `final_pay_amount` is gross or net, or how taxes are handled; readback must not imply net pay or tax filing.

### Status lifecycle and evidence effect

A payroll record moves from pending setup to active on a `SETUP_COMPLETE` confirmation, to closing on a termination notice, and to closed on a `TERMINATED` termination confirmation. A setup cancelled before activation is cancelled locally. `PENDING` means a cure is still possible; `REJECTED` means the received request cannot be executed as submitted. `SETUP_COMPLETE` is evidence of payroll-record creation for the stated start date, not proof of work authorization, I-9 completion, or payment. `TERMINATED` is evidence that the payroll record was closed and a final amount computed, not proof that the final pay was disbursed.

### Corrections, cancellations, and stale drafts

A setup correction is a new `SUBMITTED` version of the same `payroll_setup_id`; it updates the payroll record and, if a confirmation already exists, requires a new version of the same `payroll_confirmation_id` citing the new `setup_version`. A termination correction is a new `SUBMITTED` version of the same `termination_notice_id`; it requires a new version of the same `termination_confirmation_id` citing the new `notice_version`. A BasinPayroll error in its own first/final pay date, amount, or `completed_at` can be corrected by a new confirmation version without a new producer version. Old versions remain in history.

A setup cancellation before activation closes the pending case. Once a `SETUP_COMPLETE` confirmation exists, a setup cancellation is refused; the correct path is a termination notice. A termination cancellation before a `TERMINATED` confirmation cancels the closing case; if a confirmation already exists, export a new `CANCELLED` version. After `TERMINATED`, cancellation is refused because the payroll record is closed; a new termination notice or payroll adjustment is required outside this wire. A mistaken cancellation can be repaired by a later `SUBMITTED` version only before activation/closure; after activation, a new business ID is required.

Identity-bearing values—`employer_id`, `employee_id`, `candidate_id`, and `offer_id`—cannot be changed by a correction to the same setup ID; such a change requires a new `payroll_setup_id`. `offer_version` may advance when the underlying accepted offer is corrected, but the cited offer is not verified locally. A termination notice that names the wrong employee/candidate or a different payroll record is refused; a wrong date or reason is corrected by a new notice version.

Unsent confirmation drafts are not wire records. If a newer setup or notice version arrives, a draft prepared against the older version becomes stale and cannot be exported; it must be refreshed or discarded. A confirmation correction cannot rely on a stale source version.

### Contract notes and unresolved points

No material contract conflict was found. Two enum/nullability gaps are handled locally: (1) `payroll_confirmation.status` has no `CANCELLED`, so a setup cancelled before activation produces no payroll confirmation; if a `PENDING` confirmation already exists, a new `REJECTED` version with an exception note is the only supported terminal non-success mapping. (2) `termination_confirmation` does not specify `exception_note`/`final_pay_amount` nullability for `CANCELLED`; Draft should choose without adding enum values.

Unresolved: the exact final-pay calculation basis (hours/earnings source, gross/net treatment), the exact pay-schedule assignment for each site/position, and whether a lower out-of-order version should be stored or refused are local design decisions. They are not vendor API facts.

## 6. Reference Data

These are static local reference rows, not peer records and not created by incoming wires. Business IDs on setup/termination wires do not create reference rows.

| Table | Representative entries | Why needed |
|---|---|---|
| Employer | `JW-0142` — Juniper Works LLC, USD, America/Los_Angeles | Validate employer, currency, and date basis. |
| Sites | `PLNT-01` Walla Walla Plant; `WHSE-02` Eastgate Warehouse; `OFC-03` Administrative Office | Validate setup/termination site and select pay schedule. |
| Positions | `MAINT-TECH-2`; `PROD-ASSOC-1`; `CDL-DRIVER-1`; `OFFICE-ADMIN-2` | Validate setup position. |
| Cost centers | `PLNT-MAINT`; `PLNT-PROD`; `WHSE-OPS`; `OFC-ADMIN` | Validate setup cost center. |
| Pay frequencies | `BIWEEKLY` — 26 pay dates/year, 14-day cycle; `SEMIMONTHLY` — 24 pay dates/year, twice monthly | Select the pay calendar; the two are not interchangeable. |
| Pay schedules | `BWS-2026-A`: BIWEEKLY, anchor pay date 2026-09-04, anchor period end 2026-08-30, periods Mon–Sun, paid Friday after period end. `BWS-2026-B`: BIWEEKLY, anchor pay date 2026-09-25, anchor period end 2026-09-20, same rule. `SMS-2026-A`: SEMIMONTHLY, anchor pay date 2026-09-25, anchor period end 2026-09-15, 1st–15th paid on the 25th, 16th–end paid on the 10th of the next month. | Derive `first_pay_date` and the final-pay ceiling. Multiple schedules may exist; assignment is local. |
| Reason codes | `VOLUNTARY`; `INVOLUNTARY`; `RETIREMENT`; `END_OF_ASSIGNMENT` | Closed vocabulary for termination notices; reason does not change Washington final-pay timing. |
| Policy rows | `WA_FINAL_PAY`: next regular payday, no equipment-return withholding; `WA_PAY_FREQ`: at least monthly; `FLSA_OT`: 1.5× over 40 for non-exempt; `FLSA_SALARY_BASIS`: full salary for a workweek with work | Operator checks; do not convert these into local eligibility classifications. |

The first setup workflow needs a configured BIWEEKLY schedule and valid employer/site/position/cost-center rows. The termination workflow additionally needs an existing active payroll record; the example `EMP-0188` termination presupposes a payroll record that is not part of opening facts and must be created through a setup import if Draft uses that case.

## 7. Response Examples

BasinPayroll has no published vendor API or verified response schema. Its wire shapes are exactly the supplied shared `payroll_setup`, `payroll_confirmation`, `termination_notice`, and `termination_confirmation` contracts; do not add, remove, or rename keys, and do not copy the illustrative future examples into opening state. Public payroll-platform documentation—such as Gusto’s termination flow and anchor-pay-date pay schedules—informed the local design of final-pay and pay-calendar behavior, but it is not BasinPayroll’s contract and must not be presented as such ([Gusto, Terminate a W-2 employee](https://docs.gusto.com/embedded-payroll/docs/terminate-a-w2-employee); [Gusto, Create a pay schedule](https://docs.gusto.com/embedded-payroll/docs/create-a-pay-schedule)). Local record/list/pagination/error envelopes remain Draft’s choice.