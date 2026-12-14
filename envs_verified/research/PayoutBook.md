## 1. Direction

**PayoutBook** — the reimbursement accountant's payment ledger for Harlow Foods' benefits office in Ithaca, New York. It fills the one gap in the BenefitsOffice ecosystem: ReviewDesk issues numbered determinations, but nothing in the catalogue *pays* them, so no claim can reach PAID and the claimant never sees a payment reference, date or amount. PayoutBook is the only authority that turns a standing determination into a posted USD reimbursement.

## 2. Overview

One signed-in operator (the reimbursement accountant) works a single ledger: she records the claims reviewer's numbered determination as the only basis for paying, checks what has already been paid for the same employee and service date, places the approved USD amount on a Thursday payment run against the employee's destination on file, releases it to mint the payment reference and payment date, and afterwards handles bank returns, overpayment recovery and superseding determinations. The claimant (Elena Marsh, employee 2481, claim filed 2026-07-14 for a 2026-06-29 Riverbend Urgent Care visit, determination 1 approved at USD 338.00) reads the posted payment, its date and reference from her own portal; she is a record in this ledger, never a caller.

**Source limitation.** Harlow Foods' benefits office is a private employer plan; there is no published API specification for its FSA reimbursement ledger, and the commercial FSA/HSA administrators (HealthEquity, WageWorks, BenefitWallet and similar) publish no public reimbursement-payment API. This report therefore grounds the *business* rules in primary US tax guidance for health FSAs and the *payment mechanics* in the ACH network rules, and marks every local record, state vocabulary, reference format and guard as a simulator adaptation. Two vendor contracts are cited only as **wire-shape models** for a payout object — never as Harlow's system: the Stripe API reference (Payout / Transfer objects) and the Gusto API reference (company reimbursements). Neither is blended into the business rules.

**Scope.** In scope: determination mirror and standing, prior-payment (duplicate) check per employee + service date, Thursday run calendar and scheduling, release/posting with payment reference and value date, bank-return and reissue, overpayment recovery when a determination is later reduced, cancellation before release, and a claimant-facing payment standing read. **Excluded:** eligibility (CoverageBook), receipt substantiation (ReceiptVault), card transactions (CardLedger), the adjudication arithmetic and the employee review deadline (ReviewDesk), claim state labels (ClaimDesk), and any general-ledger/AP function — this ledger pays health-FSA reimbursements only, in USD, and never pays a claim that has no determination.

## 3. Entities

Types/units: all amounts `amount_usd` as decimal USD to the cent (string `"338.00"` on the wire is acceptable); all dates `America/New_York` calendar dates `YYYY-MM-DD`; all instants ISO-8601 UTC. Currency is fixed to `USD`; a non-USD determination is refused.

**DeterminationRecord** — PayoutBook's immutable, versioned mirror of one ReviewDesk determination. It is the *only* authority for paying. Ownership: ReviewDesk issues it; PayoutBook mirrors and never edits an adjudication.
- `determination_reference` (ReviewDesk-minted, stable across versions), `determination_version` (integer, monotonic per reference), `supersedes_version`
- `claim_reference`, `employee_number` (shared key 2481), `employee_display_name`, `plan_year` (2026), `plan_code` (`FSA-HLTH`), `service_date` (2026-06-29), `provider_name`
- `billed_amount_usd`, `card_total_posted_usd`, `prior_reimbursement_usd` — carried as the reconciliation the reviewer rested on, for the ceiling guard below; not recomputed here
- `outcome` (`APPROVED` / `PARTIAL` / `DENIED` — align exact vocabulary with ReviewDesk, unknown here), `approved_amount_usd`
- `employee_review_deadline` (2026-08-19) — mirrored only; ReviewDesk owns it and it does **not** move when payment is late
- `issued_at`, `source_read_at`, `mirror_version`, `recorded_at`, `standing` (`STANDING` / `SUPERSEDED` / `WITHDRAWN`), `superseded_by_determination_version`

**ReimbursementPayment** — the ledger entry: one payment per standing determination version, with its own minted `payment_reference`.
- `payment_reference` (PayoutBook-minted at release; the value ClaimDesk mirrors and the claimant sees), `determination_reference` + `determination_version`, `claim_reference`, `employee_number`, `service_date`, `plan_code`
- `amount_usd`, `currency`, `payment_method` (`DIRECT_DEPOSIT` / `CHECK`), `destination_reference` (masked, e.g. last four), `run_date` (Thursday), `payment_date` (the value date the funds settle; equals `run_date` in this ledger)
- `state` — local vocabulary, Draft may rename: `SCHEDULED` → `POSTED` → (`RETURNED` → `REISSUED`) and `SCHEDULED` → `CANCELLED`; `RECOVERY_PENDING` / `RECOVERED` for overpayment
- `scheduled_at`, `released_at`, `posted_at` (ledger booking instant), `return_code`, `returned_at`, `replaces_payment_reference`, `replaced_by_payment_reference`, `recovery_reference`, `note`

**PaymentRun** — one disbursement day: `run_date` (Thursday only), `state` (`OPEN` / `CLOSED`), `cut_off_local` (`15:00` America/New_York, local policy), `released_at`, derived `item_count` and `total_usd`. Runs are derived from the items on them; a run date that is a US federal holiday is not a run day.

**PayeeDestination** — the employee's remit-to record on file; the release prerequisite that makes "pays the employee" inspectable. `destination_reference`, `employee_number`, `payment_method`, `bank_name`, `account_last4`, `status` (`ACTIVE` / `UNVERIFIED` / `CLOSED`), `verified_at`.

**PriorPaymentRead** — the dated, immutable duplicate check PayoutBook mints for one employee + service date (the analogue of CardLedger's dated read): `read_reference`, `employee_number`, `service_date`, `read_at`, `payments` (reference + amount + state), `counted_count`, `counted_total_usd`, `excluded` (cancelled/returned/superseded payments and why), `standing`.

**RecoveryAdjustment** — `recovery_reference`, `payment_reference`, `determination_version`, `amount_usd`, `disposition` (`OFFSET_FUTURE_PAYMENT` / `EMPLOYEE_REPAYMENT_REQUESTED` / `WRITTEN_OFF`), `recorded_at`, `offsets_payment_reference`.

**PaymentEvent** — append-only trail: `event_id`, `subject_type`, `subject_reference`, `event_type`, `occurred_at`, `local_date`, `actor`, `reason_code`, `changed_fields`, `summary`. Every refusal is recorded here too, so a refused release is explainable after the fact.

## 4. Tools

Capabilities PayoutBook needs, grouped by the workflow they serve. Signatures, argument names, envelopes, pagination and reference formats are Draft's.

**Basis for paying (mirror).** Record a ReviewDesk determination as a mirror version (determination reference, version, claim reference, employee number, plan year/plan code, service date, provider, billed / card / prior-reimbursement amounts, outcome, approved amount, review deadline, issued-at); record a *changed* standing (`SUPERSEDED`, `WITHDRAWN`) reported from ReviewDesk; read one determination and list determinations by standing / employee / service-date window / claim so the accountant finds approved-but-unpaid work. Recording a higher version of the same reference is what makes the earlier version non-payable — PayoutBook never edits a determination in place and never adjudicates. A mirror recorded with a wrong key or amount is retired by a new mirror version (or a standing change) *before* anything is scheduled; a known-wrong mirror is never paid "as issued".

**Duplicate / prior-payment check.** Mint a dated prior-payment read for employee + service date, and read a stored read back with its standing (a read is re-evaluated as CURRENT/STALE when a later payment posts, rather than rewritten). This is the record that "no earlier payment exists for the 2026-06-29 service" is answered from.

**Destination on file.** Read and maintain the employee's payee destination; a payment cannot be scheduled or released to a missing, unverified or closed destination — the item is held with a coded reason instead.

**Run and release.** Schedule a standing determination version onto a Thursday run date for the approved amount; reschedule before release; cancel before release; release (post) one payment or a whole run date; read a run date in full (items, amounts, holds, totals, payments already issued) and list runs. Release is the money-adjacent write: it re-checks determination standing, amount, currency, duplicate payment, destination, run-date validity and cut-off, then mints the payment reference and books the entry at the run-date value date. It refuses per item with a coded reason rather than skipping silently.

**After settlement.** Record a bank return against a posted payment (return code, dated on or after the value date); reissue a returned payment under a new payment reference against the same determination version; record an overpayment recovery when a determination is superseded downward after payment; read a payment and its event history; serve the claimant-facing standing read per claim (state, posted amount, payment date, payment reference) and per employee.

**Reference data.** Closed vocabularies and clock context: run weekday, run dates and holiday skips, cut-off, payment states and their allowed transitions, payment methods, ACH return codes, refusal reason codes, currency and amount decimals, plus the America/New_York rendering of the current instant so the accountant can tell whether today is a run day and which run date is next.

## 5. State & Rules

**A determination is the only basis for paying.** A payment requires a `STANDING` determination with `outcome` `APPROVED` or `PARTIAL` and `approved_amount_usd > 0`. A `DENIED`, `SUPERSEDED`, `WITHDRAWN` or unknown determination is refused with a coded reason (e.g. `DETERMINATION_NOT_STANDING`). This mirrors the business rule that a health FSA reimburses only an adjudicated, substantiated §213(d) expense — the plan may not pay an amount it has not determined ([IRS Pub. 969, *Health Savings Accounts and Other Tax-Favored Health Plans*](https://www.irs.gov/publications/p969); Treas. Reg. §1.125-6 substantiation rules; IRS Notice 2006-69 on correcting improper health-FSA payments).

**Ceiling guard (simulator adaptation, grounded).** Because a health FSA may not reimburse more than the participant's substantiated out-of-pocket expense, release is refused when `approved_amount_usd > billed_amount_usd − card_total_posted_usd − prior_reimbursement_usd` (486.00 − 148.00 − 0.00 = 338.00 for the opening case) or when currency ≠ USD. The refusal returns the case to ReviewDesk for a superseding determination; PayoutBook does not reduce the amount itself. PayoutBook does not re-derive the arithmetic — the reviewer's numbers are carried, checked for internal consistency, and paid.

**One payment per determination version; nothing twice for one service.** A second active payment against the same `determination_reference` + `determination_version` is refused (`DUPLICATE_PAYMENT`). A payment is also refused where a `POSTED` payment already exists for the same `employee_number` + `service_date` under any determination, unless it is netted by a recovery or replaced by a returned-and-reissued chain. `CANCELLED`, `RETURNED` and `SUPERSEDED` payments do not count as money paid; the prior-payment read must show that exclusion explicitly. Cumulative plan-year election caps are **not** enforced here: ReviewDesk owns adjudication and the shared brief assigns no cap to this ledger.

**Run calendar (local policy; source-grounded mechanics).** Payments run on Thursdays only, in `America/New_York`; a Thursday that is a US federal holiday is not a run day (in the 2026 window: **2026-11-26, Thanksgiving**). Run dates must be today or later. At the opening instant (Monday 2026-07-20, 10:00 local) the next run is **Thursday 2026-07-23**. Scheduling is allowed in advance of the run date; release is allowed from scheduling until **15:00 local on the run date** (cut-off is a local choice inside the stated 08:00–17:00 office hours), after which the run is `CLOSED` and an unreleased item must be rescheduled to the next Thursday. The ACH mechanics that make this shape authentic — batch submission with a value/effective date, PPD credit to an employee account, and returns arriving after settlement — are those of the [NACHA Operating Rules](https://www.nacha.org/rules) (SEC codes PPD/CCD, effective dating, return codes); the specific cut-off time and the Thursday cadence are Harlow-local.

**Release and posting are one atomic step in this ledger (simulator choice).** The shared brief has the accountant schedule, release and post on 2026-07-20 for the 2026-07-23 run, and requires the claimant to see the amount, date and reference immediately; so release mints `payment_reference`, sets `payment_date` = `run_date` (a future value date), and books the entry as `POSTED`. A real ACH separates submission from settlement; Draft should keep the two facts (`released_at` instant, `payment_date` date) distinct in the record even though one call performs both.

**Bank return and reissue.** A return may be recorded only on or after the payment's `payment_date`; it sets `state = RETURNED` with a NACHA return code (representative: `R01` insufficient funds, `R02` account closed, `R03` no account/unable to locate) and removes the money from the "already paid" count. The determination stays standing, so the accountant reissues under a **new** payment reference linked by `replaces_payment_reference`/`replaced_by_payment_reference`; the returned original stays readable and is never re-released in place. Reissue is refused while a destination is `UNVERIFIED`/`CLOSED`.

**Supersession and correction after payment.** A determination superseded **before** release holds or cancels the scheduled item — paying the stale amount is refused. Superseded **upward** after payment: a further payment against the superseding version is allowed, and the prior posted payment for that service is netted, never duplicated. Superseded **downward** after payment: the excess is recorded as a `RecoveryAdjustment` (`OFFSET_FUTURE_PAYMENT`, `EMPLOYEE_REPAYMENT_REQUESTED` or `WRITTEN_OFF`) and the ledger nets it — the original payment is never edited or voided to hide the overpayment. Mirrored wrong references (wrong claim, wrong employee, mis-keyed amount) are corrected by a new mirror version before release, or by cancel/recovery after release.

**Deadlines and clocks.** The employee review deadline (2026-08-19) is ReviewDesk's and is mirrored, never recomputed; a late payment does not move it, and PayoutBook never blocks a payment because that date has passed. Payment does not itself alter any claim state; ClaimDesk mirrors the payment to reach PAID. PayoutBook makes no filing-deadline judgement: the 90-day filing window and the 2026-12-31 service-incurred limit are the claim desk's and reviewer's business, and a service date in the past is not a reason to refuse payment.

**Authorizing evidence, once each.** A consequential payment is authorized by exactly: (a) the mirrored standing determination version, (b) the dated prior-payment read showing no counted payment for the service date, (c) the active payee destination, and (d) the run calendar state. Each refusal names which of these failed.

## 6. Reference Data

- **Run calendar.** Weekday `THURSDAY`; cut-off `15:00` local; representative run dates around the opening: `2026-07-23` (next after the opening instant), `2026-07-30`, `2026-08-06`; skipped holiday `2026-11-26`. Needed by scheduling and by the "next valid run date" answer.
- **Payment states (local).** `SCHEDULED`, `POSTED`, `RETURNED`, `REISSUED`, `CANCELLED`, `RECOVERY_PENDING`, `RECOVERED`; transitions as in §5.
- **Payment methods.** `DIRECT_DEPOSIT` (ACH PPD credit), `CHECK`.
- **ACH return codes (source: NACHA return-code list).** `R01` insufficient funds, `R02` account closed, `R03` no account / unable to locate; a short representative set is enough.
- **Refusal reason codes (local).** e.g. `DETERMINATION_NOT_STANDING`, `DUPLICATE_PAYMENT`, `AMOUNT_EXCEEDS_RECONCILED_CEILING`, `DESTINATION_MISSING`, `RUN_DATE_NOT_A_RUN_DAY`, `RUN_DATE_IN_PAST`, `RUN_CLOSED`, `ITEM_ALREADY_RELEASED`, `RETURN_BEFORE_VALUE_DATE`, `CURRENCY_NOT_USD`.
- **Fixed constants.** Currency `USD`, 2 decimals; timezone `America/New_York`; plan year `2026`; plan code `FSA-HLTH`.
- **Prerequisite master data.** One `PayeeDestination` for employee `2481` (Elena Marsh) in `ACTIVE` status — the brief is silent on her payment method, so Draft seeds it (e.g. `DIRECT_DEPOSIT` to a masked account) or makes registering it the first step. No other opening payment records: the ledger opens with **no payments** for employee 2481 / service date 2026-06-29, which is exactly what the prior-payment read must show. Determinations arrive only through ReviewDesk at the proper time; determination 1 does not exist at the opening instant.

## 7. Response Examples

**Unverified.** No public vendor response exists for this ledger; do not treat any envelope below as Harlow's API. Local record/list/error JSON, pagination and reference formats are left to Draft. Established business facts that any such payload must carry: `payment_reference`, `amount_usd` (`"338.00"`), `payment_date` (`"2026-07-23"`), `run_date` (`"2026-07-23"`), `state`, `determination_reference` + `determination_version`, `claim_reference`, `employee_number` (`2481`), `service_date` (`"2026-06-29"`), `currency` (`"USD"`), and the coded refusal reason on a refused release.

Two external models, cited only as shape references and not to be copied as Harlow's contract:
- Stripe API reference, Payout object — `amount` (integer minor units), `currency`, `status` (`pending`/`in_transit`/`paid`/`failed`/`canceled`), `arrival_date`, `method`, `failure_code`, `statement_descriptor`, plus the `Idempotency-Key` mechanism, which is a good analogue for "one payment per determination version".
- Gusto API reference, company reimbursements — `uuid`, `employee_uuid`, `description`, `amount` (decimal string), `payment_method` (`direct_deposit` / `check`), `receiving_account_uuid`, `created_at`, `updated_at`, and the practice of paying reimbursements on a payroll/payment run rather than instantly.

Both references should be verified against their current documentation before any field name is reused, and neither supplies the FSA-specific rules in §5, which come from IRS guidance and the shared brief.

**No material contract conflict** was found between the shared facts, the BenefitsOffice member responsibilities and PayoutBook's assigned scope.