## 1. Direction

**EmployeePortal** — the signed-in claimant's own self-service view for Harlow Foods' plan-year-2026 health-FSA reimbursement claim. It fills the one gap in the BenefitsOffice ecosystem: every other member is a staff desk (enrollment coordinator, claim coordinator, document clerk, card administrator, reviewer, accountant), and nothing gives the employee a scoped, read-only projection of her own case, its state label, its document request, and the determination and payment that end it.

## 2. Overview

The operator of this environment is **Elena Marsh, employee 2481**, signed in at 10:00 America/New_York on Monday 20 July 2026 (`2026-07-20T14:00:00Z`). She sees one case: her own health-FSA reimbursement claim filed 2026-07-14 for the 2026-06-29 Riverbend Urgent Care visit, billed USD 486.00, which at opening is only `RECEIVED`. The connected workflows are (a) the claim's passage through the six shared state labels, including the document-request path with its due date, and (b) the outcome path — determination 1's approved USD 338.00 and 2026-08-19 review deadline, then the posted USD 338.00 payment with its 2026-07-23 date and payment reference.

**Source status.** No public, verifiable API specification exists for a health-FSA *member/claimant* portal. The administrator platforms that run these portals (HealthEquity/WageWorks, Alight, Benefitfocus and similar) publish marketing and employer-integration material but not a documented member-portal contract, and the payer EDI/FHIR schemas that do model adjudication and payment (ANSI ASC X12 835 remittance advice, HL7 FHIR R4 `ClaimResponse` with its `payment.amount`/`payment.date`) are provider/payer exchanges, not this plan's reimbursement workflow. This report therefore grounds the **business rules** in IRS/Treasury substantiation and plan rules and grounds the **wire fields** in the admitted peer contracts already in the catalogue (ClaimDesk, CoverageBook, ReceiptVault, CardLedger, ReviewDesk), and marks every portal-local shape as an adaptation. I relied on my own knowledge of the cited documents; this run had no search or extract tools.

**Scope and exclusions.** One signed-in employee, her own claims only. Excluded by the member's stated responsibility: coverage and election detail (CoverageBook), receipt files, checksums and page reviews (ReceiptVault), card lines (CardLedger), the reviewer's reconciliation arithmetic, basis references, reason codes and internal notes (ReviewDesk), review packages and submission state (ClaimDesk's internal side), and prior-payment reads (PayoutBook). No review-request path exists anywhere in this ecosystem — see the gap note in §5.

## 3. Entities

All records below are the portal's own copies; the source of truth for each mirrored fact stays with the peer named, and no portal write reaches a peer record.

**PortalAccount** — the signed-in employee and the authorization scope of every read. `employee_number` (2481), `display_name` (Elena Marsh), `plan_year_scope` (2026), `account_status`, `preferred_timezone` (America/New_York). It is not a copy of CoverageBook's employee master: the portal holds only the shared key and the display name, and it must refuse any read or ingestion whose `employee_number` is not the signed-in account's.

**ClaimNotice** — the portal's mirror of one ClaimDesk `ReimbursementClaim`, keyed by the shared `claim_reference`. Consequential fields: `claim_reference`, `employee_number`, `plan_year`, `plan_code` (from the shared closed set), `service_date`, `provider_name`, `billed_amount_usd`, `service_type`, `filed_at`, `filing_deadline` (2026-09-27 for this service date), `current_claim_version`, `current_state`, `state_changed_at`, `last_mirrored_at`. `current_state` uses only the shared closed set `RECEIVED, AWAITING-DOCS, IN-REVIEW, DETERMINED, PAID, RETURNED`. At opening exactly one ClaimNotice exists, at `RECEIVED`, and nothing else exists.

**ClaimHeaderVersion** — immutable numbered snapshot of the claim header as mirrored, because ClaimDesk corrects a mistaken header by minting a new claim version rather than editing (`correct_claim`). Fields: `version_number`, `supersedes_version`, `plan_year`, `plan_code`, `service_date`, `provider_name`, `billed_amount_usd`, `service_type`, `reason_code`, `recorded_at`. The portal must show the current version's facts and keep earlier versions readable; it never rewrites one.

**DocumentRequest** — the employee-visible document request, derived from ClaimDesk's `documents_requests` / `return_for_documents`. Fields: `request_reference`, `claim_reference`, `outstanding_documents` (the items the coordinator named), `documents_due_date`, `reason_code`, `requested_at`, `status` (`OPEN` / `CLOSED`), `closed_at`, `close_reason_code`, `superseded_by_request_reference`. This is the only place a due date the employee must act on appears.

**DeterminationNotice** — the portal's mirror of one numbered ReviewDesk determination version, as ClaimDesk also mirrors it. Fields: `determination_reference`, `version_number`, `claim_reference`, `claim_version_basis`, `outcome` (label as supplied by ReviewDesk), `approved_amount_usd` (may be `0.00` when nothing is payable — the field is then present, not omitted), `employee_review_deadline`, `issued_at`, `mirrored_at`, `standing` (`CURRENT` / `SUPERSEDED` / `WITHDRAWN`), `supersedes_version`, `supersession_reason_code`. Determinations are numbered and superseded, never edited; earlier versions stay readable.

**PaymentNotice** — the portal's mirror of the accountant's posted reimbursement, matching ClaimDesk's `PaymentRead`. Fields: `payment_reference`, `claim_reference`, `determination_reference`, `determination_version`, `paid_amount_usd`, `payment_date`, `run_date`, `posted_at`, `mirrored_at`, `standing` (`POSTED` / `VOIDED`), `void_reason_code`. A payment reference is unique; a voided payment stays readable but is never presented as money received.

**PortalEvent** — append-only trail of what the employee's view recorded: claim mirrored, header version mirrored, state changed, document request opened/closed, determination recorded/superseded/withdrawn, payment recorded/voided, correction applied. Fields: `event_id`, `employee_number`, `claim_reference`, `event_type`, `subject_reference`, `occurred_at`, `local_date`, `reason_code`, `summary`. Portal-local audit metadata (`event_id`, `mirrored_at`) is never part of a peer payload.

**Reference-vocabulary note.** `plan_code` values, `current_state` values and `determination_reference`/`version_number` identity come from the shared contract and are fixed inputs; the portal adds no state, no plan code and no outcome code of its own.

## 4. Tools

No verified vendor endpoint exists to mirror, so this section states capabilities, preconditions, effects and refusals in prose. Names, signatures, defaults and envelopes are Draft's; the parenthesised names are proposals only, following the `AttendeePortal` / `TravelerPortal` / `ReadingRoom` precedent for a portal that both ingests peer facts and serves them.

**Identity and discovery.**
- Establish the signed-in employee and confirm the scope every other call runs under (`get_my_profile`): returns `employee_number`, `display_name`, `plan_year_scope`, timezone. No parameters — the account is the session, so no tool may be pointed at another employee.
- List her claims (`list_my_claims`): `claim_reference`, plan code, service date, provider, billed amount, current state label, whether an open document request exists, whether a live determination or posted payment exists. Paged.
- Read one claim in full (`get_my_claim`): current header version, current state label with its change instant, open document request with due date, current determination version with approved amount and review deadline plus superseded/withdrawn versions, and posted payment with date, reference and run date. Refuses a `claim_reference` not held for this employee.
- Read her own trail (`list_portal_events`): the append-only history, paged, so she can answer "what changed on 20 July".
- Read the closed catalogs and constants (`get_reference_data`): the six state labels with employee-facing wording, the three plan codes, the plan-year window, the 90-day filing window, the Thursday payment-run day and the local timezone.

**Ingestion from peers — the only write path, and only for her own employee number.** These mirror what a peer desk published; they never set a peer fact.
- Mirror a claim at intake (`record_claim_notice`): `claim_reference`, `employee_number`, `plan_year`, `plan_code`, `service_date`, `provider_name`, `billed_amount_usd`, `service_type`, `filed_at`, `filing_deadline`, `state = RECEIVED`, `source_read_at`. Refuses a duplicate `claim_reference` and any `employee_number` other than the signed-in account's.
- Mirror a later state label (`record_claim_state`): `claim_reference`, `state`, `occurred_at`, `reason_code`. Refuses a state outside the shared set and refuses to re-record the state already current.
- Mirror a corrected claim header (`record_claim_header_version`): the new numbered facts plus `reason_code`, marking the earlier version superseded and refreshing `current_claim_version`.
- Mirror a document request (`record_document_request`) and close one (`close_document_request`) with `close_reason_code` (`satisfied`, `superseded`, `withdrawn`).
- Mirror a determination (`record_determination_notice`) and a later superseding version; withdraw one (`withdraw_determination_notice`) when ReviewDesk withdraws the chain.
- Mirror a posted payment (`record_payment_notice`); void one (`void_payment_notice`) when the accountant voids it.

**Corrections of the portal's own mirror.** A mistyped mirror — wrong `claim_reference`, wrong service date, wrong provider, wrong amount, a notice filed under the wrong employee — is repaired by a reasoned correction or withdrawal that keeps the wrong entry readable (`correct_claim_notice`, `withdraw_notice`). The portal must never reach into ClaimDesk, ReviewDesk or PayoutBook to "fix" the source; it records what the source now says, or withdraws its own bad copy.

**No employee write tools.** The employee cannot set her claim state, a document due date, an approved amount or a payment. The workflow is explicit: "she can read them but cannot set them." Any optional employee-owned marker (e.g. "I have seen this document request") would be portal-local, must not alter any claim fact, and is left entirely to Draft.

## 5. State & Rules

**Identity and scope.** One signed-in account (employee 2481). Every read is scoped to that `employee_number`; ingestion of a notice whose `employee_number` differs is refused rather than stored. There is no parameter anywhere that accepts another employee's number for reading.

**The state label is mirrored, never derived.** The portal displays `current_state` exactly as ClaimDesk publishes it, from the shared closed set. A mirrored determination does not advance the label to `DETERMINED`, and a mirrored payment does not advance it to `PAID`; conversely, a label change with no determination notice is displayed as-is and the outcome section simply remains empty. Where the two disagree, the portal shows both facts and marks the notice as lagging or ahead of the state (portal-local flag, not a peer obligation) rather than inventing a reconciled state.

**Deadlines are displayed, never computed.** The portal performs no clock arithmetic to produce a date the employee relies on. `filing_deadline` (2026-09-27 for the 2026-06-29 service date) comes from ClaimDesk; `documents_due_date` (2026-08-03 on the AWAITING-DOCS path) comes from the document request; `employee_review_deadline` (2026-08-19 for determination 1) comes from ReviewDesk. The portal's own current time exists only for display and for stamping `mirrored_at`/`local_date`; it never generates or shifts a deadline, and reads are not gated by office hours (08:00–17:00 Mon–Fri is staff working time, not a portal access window).

**Substantiation basis (why the claim must be more than "received").** Under Treas. Reg. §1.125-6(b), a cafeteria plan may reimburse a health-FSA expense only once the expense, its date and its provider are substantiated, and reimbursement without substantiation is prohibited; IRS Publication 969 makes the same point from the employee side (distributions must be for qualified medical expenses and are substantiated by the plan). This is why the employee's view must be able to sit at `AWAITING-DOCS` with a due date and **no amount** — the portal shows a document request, not a provisional payout. It is also why the portal never displays a billed amount as if it were a reimbursement.

**Benefits-card offset (why the payable amount is not the billed amount).** Rev. Rul. 2003-43 permits health-FSA debit cards with merchant-category and copayment-matching substantiation, and Rev. Rul. 2004-45 addresses substantiation of card-based health FSA/HRA payments. Operationally the card charge of USD 148.00 at the same provider on the same date is already-paid money, so the reviewer's eligible out-of-pocket is 486.00 − 148.00 = 338.00. The portal displays only the resulting approved amount; it never shows the card line or the subtraction.

**Determination rules.** Determinations are numbered per claim and immutable per version. Only the `CURRENT` version's approved amount and review deadline are presented as the office's decision; superseded versions remain readable and clearly marked; a withdrawn chain shows no payable amount at all. `approved_amount_usd` is present even when `0.00`, and a zero amount is shown as "no payout approved", never as an omission.

**Payment rules.** A payment notice may only be recorded against a determination version the portal already holds, and its `paid_amount_usd` must equal that version's `approved_amount_usd`; a mismatch is refused with a coded reason and the superseding determination must be mirrored first (PayoutBook pays only against a determination it can read). `payment_date` must equal `run_date` and `run_date` must fall on the Thursday payment run in America/New_York (2026-07-23 is a Thursday) — a portal consistency check, marked local. A duplicate `payment_reference` is refused. A voided payment keeps its reference and history but stops reading as money received.

**Correction and recovery coverage.** (a) Mistyped mirror — wrong reference, date, provider or amount: corrected by a new mirrored version with a reason, or withdrawn; the bad entry stays readable. (b) Mistaken identity — a notice for another employee is refused at ingestion; one already recorded is withdrawn with a reason and disappears from her live view. (c) Mistaken time input — a mirrored notice whose `occurred_at`/`issued_at` precedes the fact it depends on (a payment before its determination, a determination before the claim) is refused rather than back-dated. (d) Unsent drafts — this member holds no drafts: nothing is composed here, so there is no draft to leak; a peer fact that never arrives simply never appears. (e) Immutable source evidence — when the peer supersedes or withdraws, the portal's earlier copy is marked `SUPERSEDED`/`WITHDRAWN`; the portal never force-displays a known-wrong original as live, and never "corrects" a peer record to match its own copy.

**Caller assertions cannot contradict known predecessor events.** The portal refuses: a determination notice citing a claim it does not hold; a superseding determination version that does not name the version it supersedes; a payment citing an absent or superseded determination version; a document request on a claim whose state is not `AWAITING-DOCS` unless ClaimDesk itself publishes it; and a state label outside the shared set. It accepts the peer's own record even where it surprises the portal (e.g. `RETURNED` with no determination), because it mirrors rather than adjudicates.

**Plan-rule caveats, marked.** The 90-day filing window, the 30-day employee review window (2026-07-20 issue → 2026-08-19) and the Thursday run day are **this plan's rules as fixed by the brief**, not statutory. Where ERISA's claims-procedure regulation (29 CFR 2560.503-1(h)(3)(i)) gives a group-health-plan claimant 180 days to appeal an adverse benefit determination, a health FSA that meets the excepted-benefit conditions of 26 CFR 54.9831-1(c)(3) is generally outside those procedures — this plan's document governs, and the portal's only obligation is to display the deadline ReviewDesk supplies. Do not substitute 180 days, a 90-day appeal window, or any other figure for the supplied date.

**Known ecosystem gap, not to be invented here.** The brief calls 2026-08-19 "the deadline for asking for a review", but no member in this ecosystem accepts a review request (ReviewDesk has no request-intake tool and PayoutBook pays only determinations). The portal therefore displays the deadline and offers no request action; a review-request path would be a new peer contract, not a portal feature.

**Read-only projection.** The employee-facing view excludes the coverage read, receipt reference and file checksum, card transactions, prior-payment reads, package and submission references, the reconciliation arithmetic and basis summary, reason-code detail beyond a human label, and all internal notes. This is a plan-design choice consistent with the individual-access principle of 45 CFR 164.524 (an individual may see her own record) and its carve-out for material compiled in anticipation of proceedings; the exclusion of working reconciliations is a design decision, not a legal conclusion.

## 6. Reference Data

Static lookups only; no employee, claim or payment fixtures beyond the one opening claim fixed by the brief.

**Claim state labels** (closed; drives the state badge and the ordering of her view). All six must be implemented.

| code | employee-facing label | meaning in her view |
|---|---|---|
| RECEIVED | Received | filed; nothing verified yet |
| AWAITING-DOCS | Documents needed | a request with a due date is open; no amount |
| IN-REVIEW | Under review | package with the reviewer |
| DETERMINED | Decision issued | a live determination with amount and deadline |
| PAID | Paid | a posted payment with date and reference |
| RETURNED | Returned | closed without payment on a return reason |

**Plan codes** (shared closed set, needed to label her claim): `MED-CHOICE` (medical), `FSA-HLTH` (health FSA), `FSA-DEP` (dependent-care FSA). The opening claim carries `FSA-HLTH`.

**Plan constants** (needed to phrase, not compute, her dates): plan year 2026-01-01…2026-12-31; 90-day filing window from service date; payment run day Thursday; local timezone America/New_York (EDT, UTC−4); staff office hours 08:00–17:00 Mon–Fri.

**Prerequisite for a reachable workflow:** one `PortalAccount` (employee 2481, Elena Marsh) and one `ClaimNotice` at `RECEIVED` for `claim_reference` from ClaimDesk, service date 2026-06-29, provider Riverbend Urgent Care, billed USD 486.00, `filing_deadline` 2026-09-27. No document request, determination or payment exists at opening. Determination outcome labels are **unverified** — the peer's `outcome` vocabulary was not visible in the admitted sketch, so the portal must accept and display the supplied label rather than map it into a catalog it invented.

## 7. Response Examples

**Limitation.** No verified source response shape exists for this member: there is no public member-portal API for a health-FSA reimbursement plan, and the payer EDI/FHIR analogues (X12 835, FHIR `ClaimResponse`) are not this workflow's contract. All local record, list, pagination and error JSON is therefore Draft's, and no vendor envelope may be presented as sourced.

What *is* established is the peer field mapping the portal must preserve. Consequential nullable/omitted distinctions:

| portal fact | source contract | presence rule |
|---|---|---|
| claim header + `current_state` | ClaimDesk `ReimbursementClaim` / `ClaimVersion` | always present; `current_state` from the shared six |
| `filing_deadline` | ClaimDesk `filing_deadline` | always present |
| document request + `documents_due_date` | ClaimDesk `documents_requests`, `return_for_documents(documents_due_date)` | **absent** unless a request is open; a closed request keeps its date and a close reason |
| determination reference/version, `outcome`, `approved_amount`, `employee_review_deadline`, `issued_at` | ClaimDesk `DeterminationRead`; ReviewDesk `DeterminationVersion` | **absent** until version 1 is issued; `approved_amount` is present and may be `0.00`; superseded versions retained with `supersedes_version` |
| `payment_reference`, `paid_amount`, `payment_date`, `run_date` | ClaimDesk `PaymentRead` | **absent** until posted; equal to the live determination's approved amount; `payment_date = run_date` on a Thursday |
| `determination_version` on a payment | ClaimDesk `PaymentRead.determination_version` | always present; must match a determination version the portal holds |

No supplied wire example exists for this member, so nothing here replaces or duplicates one; the portal's own record, list and error bodies — including the refusal codes for wrong employee, unknown claim reference, unknown state, missing superseded version and payment/amount mismatch — are left to Draft.