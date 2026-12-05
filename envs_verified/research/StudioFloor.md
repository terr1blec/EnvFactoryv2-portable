## 1. Direction

**StudioFloor** — the producer's production-scheduling desk at Northlight Studio, Providence. It fills the gap between a completed client signature and billable/executable work: no existing DesignStudio member converts a signed acceptance into an assigned team and dated kickoff/review/delivery milestones, holds or releases that schedule when the acceptance goes stale, or records the deposit invoice reference at kickoff.

## 2. Overview

StudioFloor is operated by one signed-in producer. Two connected workflows are in scope: (a) **acceptance-to-schedule** — the producer mirrors the SignoffDesk acceptance, verifies it names the *current* ProposalDesk revision, assigns the design team and books kickoff, review and delivery milestones inside studio hours; (b) **standing maintenance** — when a later proposal revision is issued, an envelope is voided/superseded or a client changes scope, the schedule is held and later released only against a fresh acceptance for the new revision, with the deposit invoice reference and mirrored paid state recorded at kickoff confirmation. Exclusions: no envelope preparation or signing (SignoffDesk), no fee authoring or revision issuing (ProposalDesk), no invoice issuance or voiding (InvoiceDesk), no asset export (DesignLibrary).

StudioFloor is not a vendor product, so it has no vendor API contract. Its record semantics are grounded in two documented API patterns that model exactly these two objects: **signature-envelope completion/voiding** (DocuSign eSignature REST API v2.1 — `Envelopes: getEnvelope`, `EnvelopeRecipients: listRecipients`, envelope "Correct") and **dated schedule milestones with assignees** (Basecamp 3 API `schedule_entries` and `todos`; Asana API `tasks` with `due_on`/`due_at`/`assignee`). Availability checking follows the Google Calendar API v3 `freebusy.query` pattern. These are *pattern sources* for field semantics and refusal behavior; StudioFloor's own records, statuses and payloads are simulator-local and are left to Draft.

## 3. Entities

**AcceptanceHandoff** (local mirror of SignoffDesk's `AcceptanceRecord`; the only admissible basis for scheduling). Fields carried from the shared contract: `acceptance_reference`, `envelope_reference`, `proposal_reference`, `revision_number`, `asset_reference`, `asset_revision`, `export_reference`, `accepted_fee_total_usd` (USD, 2 dp), `signer_name`, `signer_role`, `signed_at` (instant with offset), `signed_at_local` (America/New_York render), `studio_signer_name`, `studio_signed_at`, `state` (SignoffDesk's acceptance state: e.g. completed / superseded / voided / expired — Draft fixes the closed set), `superseded_by_revision`, `completed_at`. Local audit: `recorded_at`, `recorded_by`, `corrected_from`. An acceptance is *valid for scheduling* only when its state is completed **and** its `revision_number` equals the current proposal revision **and** it has not been superseded or voided. DocuSign precedent: an envelope is `completed` only when every recipient is complete, and voiding is a terminal status with a recorded reason and `statusChangedDateTime` (DocuSign eSignature REST API v2.1, `Envelopes`/`EnvelopeRecipients`).

**ProposalRevisionStanding** (local mirror of the ProposalDesk revision the producer compares against): `proposal_reference`, `revision_number`, `state` (awaiting approval / accepted / superseded / withdrawn), `fee_total_usd`, `asset_revision`, `export_reference`, `issued_at`, `supersedes_revision`, `valid_until`. Recording a higher `revision_number` for the same proposal is the event that makes an existing acceptance stale; the acceptance record itself is not rewritten (it keeps its own revision number), so staleness is a computed comparison, mirroring how DocuSign's "Correct" produces a *new* envelope identity rather than mutating the old one (DocuSign eSignature REST API v2.1, Envelopes: Correct — exact corrected-envelope status vocabulary to be treated as unverified).

**ProductionJob** — one scheduled engagement per accepted revision: `job_reference`, `proposal_reference`, `acceptance_reference`, `revision_number`, `accepted_fee_total_usd`, `currency` (USD), `status` (local: e.g. draft / scheduled / held / kickoff_confirmed / cancelled — Draft fixes), `hold_reason_code`, `hold_note`, `held_at`, `scheduled_at`, `kickoff_confirmed_at`, `deposit_invoice_reference`, timestamps/actors.

**TeamMember** (seeded roster): `team_member_reference`, `name`, `role_codes` (closed catalog, e.g. design_lead, designer, production_artist), `active`, `studio_hours_only`. **JobAssignment**: `job_reference`, `team_member_reference`, `role_code`, `assigned_at`, `released_at`.

**Milestone** — Basecamp/Asana-shaped: `milestone_reference`, `job_reference`, `milestone_type` (kickoff | review | delivery), `all_day` (boolean), `start_date` (date, for all-day) **or** `start_at` + `end_at` (instant with offset, for the timed kickoff), `status` (planned / rescheduled / completed / cancelled), `sequence`, `rescheduled_from`, `note`. Asana's rule that `due_on` (date-only) and `due_at` (UTC timestamp) are mutually exclusive informs the all-day-vs-timed split (Asana API, Tasks); Basecamp schedule entries carry `all_day`, `starts_at`, `ends_at` (Basecamp 3 API, `schedule_entries`).

**DepositInvoiceRecord** — local mirror only, never an invoice of record: `invoice_reference`, `job_reference`, `proposal_reference`, `revision_number`, `acceptance_reference`, `amount_usd`, `due_date`, `payment_status` (local catalog mirroring InvoiceDesk, e.g. issued / paid / void), `recorded_at`.

**ProductionEvent** — append-only audit with before/after values for acceptance corrections, holds/releases, milestone reschedules and deposit-record corrections.

## 4. Tools

Capabilities required (names/signatures/envelopes are Draft's choice; no vendor endpoints are claimed):

- **Discovery**: read the fixed catalogs and studio terms (milestone types, role codes, hold reason codes, job/milestone statuses, payment statuses, studio hours 09:00–17:30 America/New_York, 50% deposit, Net 15, USD); list acceptance handoffs to find the one to register (filters by acceptance reference, proposal reference, revision, state, recorded date window); list production jobs (by status, proposal reference, acceptance reference, held flag); read one job end to end as the public readback (valid acceptance + revision + team + three milestone dates + deposit invoice number/amount/due date/payment state); list the team roster and a member's booked slots.
- **Handoff intake**: record the SignoffDesk acceptance facts (the contract fields above) and record/refresh the current ProposalDesk revision standing. Refusals: an acceptance whose revision is below the recorded current revision is stored but immediately reported stale; a duplicate `acceptance_reference` is rejected; a later `revision_number` for the same proposal marks any earlier acceptance stale in readback rather than deleting it.
- **Verification**: re-check one acceptance against the recorded current revision and its state, returning valid/stale/void/superseded plus the reason and the revision to obtain — the DocuSign analogue is reading envelope `status` + `completedDateTime` before relying on it.
- **Scheduling lifecycle**: open a production job on a *valid* acceptance (copying the accepted fee and revision, refusing when the acceptance is stale, void or superseded); assign design team members by role (refusing unknown/inactive members and double-assigning one member to two conflicting kickoffs); book a milestone (kickoff as a timed event inside studio hours on a bookable day, review and delivery as dated milestones, enforcing kickoff < review < delivery and no past dates); reschedule or correct a milestone (reason, audit, `rescheduled_from`); hold the schedule with a coded reason; release the schedule only after re-verification shows a valid acceptance for the current revision and any now-past milestones have been rebooked; cancel the job when the engagement stops.
- **Kickoff and deposit**: record the deposit invoice reference with amount (50% of the accepted fee, USD 2 dp), due date (issue date + 15 days) and mirrored payment status; confirm kickoff only when the team is assigned, all three milestones are booked, and the recorded deposit invoice is paid — otherwise refuse with the unmet condition; correct a mis-keyed acceptance or deposit record with a before/after audit that re-holds the job when it invalidates the standing.
- **Audit**: list the job's events with before/after values.

Pagination precedent only: DocuSign list responses return `resultSetSize`, `start_position`, `totalSetSize`, `nextUri`; Asana returns `next_page.offset` with `limit`; Basecamp uses `Link` headers — Draft picks one local list convention.

## 5. State & Rules

- **Eligibility to schedule (sourced from the shared contract).** A job may be opened, and a held job released, only when the acceptance state is completed, its `revision_number` equals the recorded current proposal revision, it is not superseded or voided, and its `accepted_fee_total_usd` equals that revision's `fee_total_usd`. Any mismatch is a refusal naming the reason and the revision needed.
- **Staleness (shared contract).** Issuing revision *n+1* at ProposalDesk makes an acceptance naming revision *n* stale; StudioFloor never rewrites the acceptance's revision number. Effect: the job is held (`acceptance_stale_revision`), existing milestone dates remain readable but are not standing, and the deposit record is surfaced as requiring reissue (InvoiceDesk owns the actual void — StudioFloor only flags; this flag is a simulator choice). A release requires a new acceptance naming *n+1*.
- **Void/supersede (DocuSign precedent).** A voided envelope is terminal with a reason and change time; a superseded envelope's acceptance is stale. Neither is deleted; both stay inspectable and neither can authorize scheduling or kickoff.
- **Temporal rules (studio local, America/New_York; EDT = UTC−4 on 20 July 2026).** Timed kickoff must start and end within 09:00–17:30 local on its booked date; instants are stored with offset and rendered local. Milestone order is kickoff < review < delivery. No milestone may be dated before the acceptance signing date or before the current instant. Whether weekends are bookable and the minimum lead time between kickoff and review are **not stated in the brief** — Draft must choose and publish them in reference data rather than infer them from the 30-day proposal validity.
- **Capacity.** A team member cannot be double-booked for two kickoffs overlapping in time; the availability check follows the freebusy pattern (busy intervals over a queried window). Team assignment must include at least one `design_lead` before a job can be scheduled (local policy — mark as a choice).
- **Deposit arithmetic.** Deposit = 50% of `accepted_fee_total_usd`, USD, 2 dp, half-up on any odd cent (local rounding choice); due date = invoice issue date + 15 calendar days (Net 15, stated fact). Kickoff confirmation requires a recorded invoice reference whose mirrored status is paid.
- **Correction and recovery.** Mis-keyed acceptance reference/revision/signer, wrong milestone type or date, and a wrong deposit invoice number are all correctable with a before/after audit; a correction that breaks the standing automatically holds the job. An unsent/unregistered acceptance simply does not exist for StudioFloor; a job cancelled before kickoff keeps its milestone history.
- **Precedence.** A caller's assertion cannot override the recorded proposal standing or the recorded acceptance state: recording a revision or void after scheduling re-evaluates the job rather than trusting the operator's claim.

## 6. Reference Data

Needed by every workflow: closed catalogs read before any write. Representative entries only.

- **Milestone types**: kickoff, review, delivery (kickoff is the timed type; review/delivery are dated).
- **Team role codes**: design_lead, designer, production_artist — needed by team assignment; seeded roster of ~4 members is a local fixture, not a vendor roster.
- **Hold reason codes**: acceptance_missing, acceptance_stale_revision, acceptance_superseded, acceptance_voided, scope_change_pending_approval, team_unavailable, client_request.
- **Job statuses**: draft, scheduled, held, kickoff_confirmed, cancelled.
- **Milestone statuses**: planned, rescheduled, completed, cancelled.
- **Deposit payment statuses** (mirror of InvoiceDesk): issued, paid, void.
- **Fixed terms**: studio timezone America/New_York; studio hours 09:00–17:30; currency USD; deposit 50%; Net 15.

Peer-owned mutable records (acceptances, proposal revisions, invoices) arrive only through the recording tools above; seeded examples never constitute a closed eligibility catalog.

## 7. Response Examples

Source shapes that ground the semantics (verified public documentation; **not** StudioFloor's payloads — StudioFloor's own record/list/error JSON is left to Draft, as it has no vendor API):

DocuSign eSignature REST API v2.1 — `GET /restapi/v2.1/accounts/{accountId}/envelopes/{envelopeId}` (abridged):
```json
{"envelopeId":"…","status":"completed","sentDateTime":"2026-07-21T13:02:11.0000000Z",
 "completedDateTime":"2026-07-22T18:41:07.0000000Z","statusChangedDateTime":"2026-07-22T18:41:07.0000000Z"}
```
`GET …/envelopes/{envelopeId}/recipients` (abridged; per-signer status precedes envelope completion):
```json
{"signers":[{"recipientId":"1","roleName":"Client Signatory","name":"…","email":"…",
  "routingOrder":"1","status":"completed","sentDateTime":"…","deliveredDateTime":"…","signedDateTime":"2026-07-22T18:40:52.0000000Z"}]}
```
Consequential facts preserved: `status` is a closed vocabulary; `signedDateTime`/`completedDateTime` are optional until reached; voided envelopes carry a reason and change time; times carry an offset (DocuSign typically `Z`), so StudioFloor must convert to America/New_York for the shared "signing time in studio local time".

Basecamp 3 API — schedule entry (abridged; `all_day` distinguishes dated from timed milestones):
```json
{"id":1069478917,"status":"active","summary":"Kickoff — Northlight rebrand",
 "created_at":"2026-07-23T14:10:00.000-04:00","starts_at":"2026-08-03T10:00:00.000-04:00",
 "ends_at":"2026-08-03T11:00:00.000-04:00","all_day":false,"participants":[{"id":…,"name":"…"}]}
```
Asana API — task with date-only or timed due (mutually exclusive; `due_at` is UTC):
```json
{"gid":"1207…","name":"Design review","due_on":"2026-08-14","due_at":null,"assignee":{"gid":"…"},"completed":false}
```

**Unverified / left to Draft**: DocuSign's corrected-envelope status vocabulary and whether a corrected envelope voids or retires the original; the exact Basecamp/Asana pagination envelope; and every StudioFloor-local identifier, status catalog, list shape and error body. No conflict was found between the shared DesignStudio contract and these source semantics.