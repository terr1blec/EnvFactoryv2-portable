## 1. Direction

**ReceiptVault** — the document-evidence registry for Harlow Foods' benefits office: it takes an uploaded itemized statement filed against one reimbursement claim, pins its SHA-256 file identity and page manifest, records page-by-page review against the three substantiation elements, accepts, rejects, replaces or voids each document version without erasing prior ones, and answers whether the claim's billed amount is actually substantiated. It fills the gap between claim intake (which only records what the employee *says* she was billed) and adjudication (which needs third-party documentary proof of that amount).

The ecosystem member and its responsibility were supplied, so no gap or vendor discovery was performed; this report only resolves the workflows, fields, rules and refusals ReceiptVault must expose.

## 2. Overview

The signed-in operator is Harlow Foods' **document clerk** in Ithaca, New York (America/New_York; opening instant 2026-07-20T14:00:00Z, i.e. Monday 20 July 2026, 10:00 local; office hours 08:00–17:00 local, Mon–Fri). Two connected workflows: (a) **intake and page review** of the itemized statement already uploaded on 2026-07-14 against Elena Marsh's claim (employee 2481, service date 2026-06-29, Riverbend Urgent Care, billed USD 486.00) — file identity, checksum verification, page outcomes, located elements — ending in an accepted receipt reference; and (b) **correction and substantiation** — rejecting an incomplete upload, accepting a replacement version, voiding a misfiled or superseded document, and serving the claim-level substantiation read that the claim coordinator pins and the claims reviewer relies on.

**Verified source basis.** No vendor publishes a "benefits receipt registry" API, so there is no product contract to reproduce; this is a business-workflow environment. Its rules and shapes are grounded in four public specifications, used only as evidence, never as a blended vendor API:

- **IRS substantiation of health-FSA expenses** — Treas. Reg. §1.125-6(b)(2) (an expense must be substantiated by independent third-party information or the employer's own records, not by the participant's assertion) and IRS Notice 2006-69 (debit-card safe harbour: a card swipe is not itself substantiation; unsubstantiated charges must be followed up and, failing that, recovered). These establish the three documentary elements — provider, date of service, amount — and the principle that card data is *reconciled against*, never *substituted for*, a document. ([Treas. Reg. §1.125-6(b)](https://www.ecfr.gov/current/title-26/section-1.125-6); IRS Notice 2006-69, 2006-31 I.R.B. 116.)
- **HL7 FHIR R4 `DocumentReference`** — the public record model for an immutable document with a lifecycle (`registered | current | superseded | entered-in-error`), `relatesTo.code = replaces`, and `content.attachment` carrying `contentType`, `size` and a base64 `hash`. This grounds "supersede rather than edit" and per-file identity. (FHIR R4 `DocumentReference`, `DocumentRelationshipType`, `Attachment`.)
- **AWS Textract `AnalyzeExpense`** — a real expense-document extraction contract returning `DocumentMetadata.Pages`, and per summary field `Type`/`ValueDetection` with `Confidence` and a **`PageNumber`**. This grounds page-anchored element findings. (AWS Textract API Reference, `AnalyzeExpense`.)
- **AWS S3 additional checksums** — `ChecksumSHA256` returned on `HeadObject`/`GetObject` only when `ChecksumMode: ENABLED`, and `x-amz-checksum-algorithm` on upload. This grounds recording a checksum at intake and *verifying* it on read before relying on the file. (Amazon S3 API Reference, `PutObject`/`GetObject`/`HeadObject` checksum parameters.)

Deliberate exclusions: ReceiptVault holds no claim state, no coverage or eligibility, no card transactions, no determination or eligible amount, no payment, no employee identity master, and no claimant-facing surface. `employee_number`, `claim_reference` and `service_date` are quoted opaque keys, not records it owns. It does not adjudicate; X12 835 CARC/RARC vocabularies belong to payer remittance and are **not** reused here — document-review refusal codes are local (see §5, §6).

## 3. Entities

### ReceiptDocument (`receipt_reference`)
The registry's own record of one documentary submission filed against one claim. Purpose: give the claim coordinator a single stable reference to cite and to pin, which survives every replacement version.

- `receipt_reference` — minted at intake, stable for the life of the document, never reused. This is the value the claim cites and the reviewer reconciles against.
- `claim_reference` — opaque peer key supplied by ClaimDesk; format is that member's choice, not fixed by the shared facts.
- `employee_number` — opaque peer key (`"2481"`). ReceiptVault keeps **no** name, hire date or other identity field; identity lives in CoverageBook.
- `plan_year` — `2026`, quoted from the claim; used for grouping and display only.
- `service_date` — America/New_York calendar date; the claim's asserted date of service (`2026-06-29`). The comparison baseline for the documented date.
- `provider_name` — the claim's asserted provider (`"Riverbend Urgent Care"`).
- `claimed_billed_amount_usd` — decimal, USD, 2 dp (`486.00`); the amount the claim asserts it was billed.
- `document_type_code` — from the closed catalog in §6.
- `status` — derived document state: `PENDING_REVIEW | IN_REVIEW | ACCEPTED | REJECTED | SUPERSEDED | VOID`. Only the newest version's verdict drives `PENDING_REVIEW/IN_REVIEW/ACCEPTED/REJECTED`; `SUPERSEDED` and `VOID` are terminal for the document as a whole.
- `current_version_number` — integer, starts at 1.
- `accepted_version_number`, `accepted_at` — nullable; set by acceptance, cleared when a later version is accepted.
- `last_rejection` — nullable object `{version_number, reason_codes[], note, rejected_at}`; the fact ClaimDesk turns into an AWAITING-DOCS return and a documents-due date.
- `superseded_by_receipt_reference` — nullable; set when a provider-issued corrected statement arrives as a *different* document.
- `void_reason_code`, `void_note`, `voided_at` — nullable.
- `received_at` — instant the upload reached the office (`2026-07-14…` for the opening document).
- `created_at`, `updated_at`.

### DocumentVersion (`version_number` within a receipt_reference)
Immutable numbered snapshot of the file as submitted. Replacing a file creates version *n+1*; version *n* keeps its bytes identity, its page review and its verdict, marked `SUPERSEDED`.

- `version_number`, `receipt_reference`.
- `file_name`, `content_type`, `size_bytes`, `page_count` — the declared page count is the review's page manifest length.
- `checksum_sha256` — lowercase hex, 64 characters; recorded at intake; algorithm fixed as SHA-256 (see §6).
- `integrity_status` — `NOT_VERIFIED | VERIFIED | FAILED`; `integrity_verified_at`, `integrity_verified_checksum_sha256`, `integrity_note`. A version whose stored bytes do not re-hash to the recorded checksum is `FAILED` and may not be accepted.
- `version_status` — `SUBMITTED | IN_REVIEW | ACCEPTED | REJECTED | SUPERSEDED | WITHDRAWN`.
- `received_at` (when this version's upload arrived), `reviewed_at`, `reviewer_note`.
- `replacement_reason_code`, `replacement_note`, `supersedes_version_number` — null for version 1.
- `documented_provider_name`, `documented_service_date`, `documented_billed_amount_usd` — null until a page review records them; these are what the *document* shows, kept separate from what the *claim asserts*.
- `documented_patient_responsibility_usd`, `documented_card_payment_usd` — nullable optional values read off the statement when shown (a statement often prints "insurance paid / patient responsibility"); recorded for the reviewer's benefit, never treated as a card-transaction fact (CardLedger owns those).

### PageReview (`receipt_reference` + `version_number` + `page_number`)
One row per declared page per version, recorded by the clerk. Corrections supersede the row and keep the prior values in the event trail.

- `page_number` (1..`page_count`), `stated_page_label` — the document's own printed label, e.g. `"Page 1 of 2"`; lets the clerk evidence that page 2 of 2 was never supplied.
- `page_outcome_code` — closed catalog (§6).
- `element_findings` — array of `{element_code, outcome: FOUND | NOT_FOUND | UNREADABLE, value_text}` for the required elements (and any optional ones) **on that page**. This is the page anchor: it answers "which page carried the billed total", in the same spirit as Textract's `PageNumber`.
- `note`, `reviewed_at`, `reviewed_by`, `revision_number`, `corrected_at`, `correction_reason`.

### ReceiptEvent
Append-only audit: `event_id`, `receipt_reference`, `version_number`, `event_type` (registered / reviewed / accepted / rejected / replaced / integrity-verified / integrity-failed / corrected / superseded / voided), `occurred_at`, `actor`, `field_name`, `previous_value`, `new_value`, `summary`.

### SubstantiationRead (derived, unstored)
The claim-level answer served to ClaimDesk and the reviewer. Fields: `claim_reference`, `employee_number`, `service_date`, `claimed_billed_amount_usd`, `outcome` (`SUBSTANTIATED | PARTIALLY_SUBSTANTIATED | NOT_SUBSTANTIATED`), `billed_amount_substantiated` (bool), `substantiated_amount_usd` (nullable), `variance_usd` (nullable), `primary_receipt_reference`, `primary_version_number`, `accepted_at`, `documented_provider_name`, `documented_service_date`, `documented_billed_amount_usd`, `required_elements[]` (`{element_code, located, page_number}`), `accepted_documents[]` (reference, version, type, documented total), `rejection` (nullable `{receipt_reference, version_number, reason_codes[], rejected_at}`), `pin_standing` (nullable `CURRENT | SUPERSEDED | VOID | REJECTED | INTEGRITY_FAILED` when the caller passes a pinned reference), `evaluated_at`.

## 4. Tools

Names and signatures are left to Draft; these are the capabilities and their source-grounded constraints. The clerk is the only operator; every read is available to the operator so the same case can be traced end to end.

**Reference and discovery**
- **Get reference data** — the closed catalogs of §6 plus the clock context (current instant, America/New_York local date, plan year 2026, office hours), so codes can be composed and dates validated.
- **List receipt documents** — filter by `claim_reference`, `employee_number`, `status`, `document_type_code`, `service_date` window, `received_at` window, `provider_name`; paged. Discovery only, never a coverage/eligibility answer.
- **Get receipt document** — full readback of one `receipt_reference`: header, every version with its file identity and verdict, every page review with its corrections, void/supersession links, and the current substantiation state. Used before any correction and to resolve a reference already copied into a claim.

**Intake**
- **Register receipt document** — creates the document and its version 1 from a filed upload: `claim_reference`, `employee_number`, `plan_year`, `service_date`, `provider_name`, `claimed_billed_amount_usd`, `document_type_code`, `received_at`, and file identity (`file_name`, `content_type`, `size_bytes`, `page_count`, `checksum_sha256`). Effect: mints `receipt_reference`, `status = PENDING_REVIEW`, `version_status = SUBMITTED`, `integrity_status = NOT_VERIFIED`, no page reviews. Refusals: unknown/malformed `claim_reference` or `employee_number`; `service_date` later than today's America/New_York date; `service_date` outside plan year 2026; `received_at` after the current instant; `page_count < 1`; `checksum_sha256` not 64 hex characters; `claimed_billed_amount_usd` not a positive 2-dp USD amount; unsupported `content_type`; size over the configured upload ceiling. A second document with the same `claim_reference` **and** the same `checksum_sha256` is refused as a duplicate and returns the existing reference rather than creating a second one (content-hash de-duplication, as content-addressed stores do).
- **Verify document file** — recomputes/compares the stored bytes against the recorded `checksum_sha256` for one version. Effect: `integrity_status = VERIFIED` or `FAILED`, with the observed checksum and instant recorded. A `FAILED` version is barred from acceptance; recovery is to attach the correct bytes as a replacement version. This is the "record the checksum, then check it" step of the workflow, modelled on S3's opt-in `ChecksumMode: ENABLED` verification on read rather than on trusting the upload's assertion.

**Page-level review**
- **Record page review** — for one `receipt_reference` + `version_number`: the array of page rows (`page_number`, `stated_page_label`, `page_outcome_code`, `element_findings[]`, `note`) plus the documented header values the clerk read (`documented_provider_name`, `documented_service_date`, `documented_billed_amount_usd`, optional `documented_patient_responsibility_usd`, `documented_card_payment_usd`) and a reviewer note. Effect: `version_status = IN_REVIEW`, document `status = IN_REVIEW`; the version's documented values become readable by the substantiation read *only* if the version is later accepted. Refusals: a page row for a page number outside `1..page_count`; a missing page row (the manifest must be complete); an `element_finding` code outside the catalog; documenting a value whose element is not marked `FOUND` on a `PRESENT_LEGIBLE` page; recording on a `VOID`, `SUPERSEDED` or `ACCEPTED` version.
- **Correct page review** — supersede one page row with corrected outcome, element findings or documented values, with a mandatory correction reason and a revision number. Effect: the corrected row governs; the prior row and its values remain readable. Refusal: correcting a page review on a voided document (void the document instead).
- **Accept document version** — issues the verdict `ACCEPTED` for one version and thereby mints the accepted receipt reference the claim cites. Preconditions, each a distinct refusal: document not `VOID`/`SUPERSEDED`; version is the current version; a complete page review exists for every declared page; `integrity_status = VERIFIED`; every required element `FOUND` on a `PRESENT_LEGIBLE` page; no page outcome of `MISSING`, `BLANK`, `WRONG_DOCUMENT` or `DUPLICATE` on a page carrying a required element. Effect: `version_status = ACCEPTED`, document `status = ACCEPTED`, `accepted_version_number`/`accepted_at` set, any earlier accepted version becomes `SUPERSEDED`. A documented provider or service date that differs from the claim is **not** silently accepted: acceptance is refused with `PROVIDER_MISMATCH` / `SERVICE_DATE_MISMATCH` because a statement for another provider or another date is not evidence for this service — the clerk rejects it instead (see below). A documented **billed total** that differs from `claimed_billed_amount_usd` does not block acceptance (the document is genuine evidence of a different amount); it is recorded and surfaces as a variance in the substantiation read.
- **Reject document version** — records a refusal verdict with one to three `reason_codes` from the closed catalog and a note. Preconditions: a page review has been recorded for the version (the clerk must have looked), version is current and not `VOID`/`SUPERSEDED`. Effect: `version_status = REJECTED`, document `status = REJECTED`, `last_rejection` populated with the reasons and instant. The document, its file and its page review stay readable; nothing is deleted. ReceiptVault stops there — it does **not** set a documents-due date, a claim state or a filing deadline; ClaimDesk derives AWAITING-DOCS and the due date from `rejected_at`.

**Replacement, supersession, withdrawal**
- **Replace document version** — attaches new bytes as version *n+1* of the same `receipt_reference`: `file_name`, `content_type`, `size_bytes`, `page_count`, `checksum_sha256`, `replacement_reason_code`, note. Effect: previous version `SUPERSEDED` (its verdict, page review and checksum remain readable and are never re-used as the accepted basis), new version `SUBMITTED`, `integrity_status = NOT_VERIFIED`, document `status = PENDING_REVIEW`, `accepted_version_number` cleared, `last_rejection` retained as history. Refusals: document `VOID`; new checksum identical to the version being replaced (nothing changed); duplicate checksum against another version of the same claim.
- **Supersede a document by a corrected statement** — when the provider issues a *new* statement rather than a better scan, a new `receipt_reference` is registered and the earlier one is voided with `superseded_by_receipt_reference` and reason `SUPERSEDED_BY_CORRECTED_STATEMENT`. (Whether this is modelled as its own tool or as an option on void is Draft's call; the behaviour is required so a corrected statement never forces the clerk to edit history.)
- **Void receipt document** — withdraws a whole document that must not be relied on (`MISFILED_WRONG_CLAIM`, `DUPLICATE_DOCUMENT`, `WRONG_EMPLOYEE`, `SUPERSEDED_BY_CORRECTED_STATEMENT`, `WITHDRAWN_BY_EMPLOYEE`) with a note and optional successor reference. Effect: `status = VOID`, no version substantiates anything, every version, page review and checksum stays readable and the reference still resolves. Refusal: voiding an already-voided document (idempotent no-op returning the existing void record is also acceptable — Draft's choice, stated once).
- **List document events** — the append-only audit for one document or one claim.

**The handoff read**
- **Get substantiation read** — for a `claim_reference`, optionally with a `pinned_receipt_reference` and `pinned_version_number`: answers whether the claim's billed amount is substantiated. Evaluation: consider the pinned document when supplied (and report its `pin_standing` if it is no longer the current accepted basis), otherwise the claim's accepted documents. A document qualifies when it is `ACCEPTED`, its accepted version's `integrity_status = VERIFIED`, its documented provider and documented service date equal the claim's, and it is not `VOID`/`SUPERSEDED`. The designated `primary_receipt_reference` is the most recently accepted qualifying document, preferring `ITEMIZED_STATEMENT` over other types. `substantiated_amount_usd` is that one document's documented billed total — documents are **not** summed (summing two statements for one visit would double-count); this is a stated simulation choice, not a sourced rule. `billed_amount_substantiated = true` only when a qualifying document's documented total equals `claimed_billed_amount_usd`; a lower or higher documented total yields `PARTIALLY_SUBSTANTIATED` with `variance_usd`. With no qualifying document, `outcome = NOT_SUBSTANTIATED` and `rejection` carries the last rejection if one exists. Every response carries `evaluated_at`.

## 5. State & Rules

**Version lifecycle.** `SUBMITTED → IN_REVIEW → (ACCEPTED | REJECTED) → SUPERSEDED`. `WITHDRAWN` is available only before a verdict (the clerk abandons a wrong upload by voiding the document). Document lifecycle: `PENDING_REVIEW → IN_REVIEW → ACCEPTED | REJECTED`, plus terminal `SUPERSEDED` and `VOID`. No transition edits a stored file, checksum, page review or verdict; every change is a new version, a corrected page row, or a void.

**Substantiation rule (sourced).** An expense must be substantiated by independent third-party documentation, and a card transaction alone never substantiates it (Treas. Reg. §1.125-6(b)(2); Notice 2006-69). ReceiptVault therefore requires, for acceptance, a legible provider-issued document showing **provider, date of service and billed amount** on its face — the three elements. A document the employee authored (a written summary, a screenshot of a balance, a card slip alone) is refused at review with `NOT_PROVIDER_DOCUMENT`. The card amount is not compared here at all: CardLedger owns posted card transactions and ReviewDesk performs the reconciliation.

**Identity and matching.** ReceiptVault compares only what it holds: the claim's asserted `provider_name`, `service_date` and `claimed_billed_amount_usd` against the documented values. Provider and service-date equality are acceptance preconditions (a mismatch means the wrong document, not a variance). A total mismatch is a recorded variance, not a refusal. Comparison of names is exact after trimming and case-folding; a materially different spelling is a mismatch the clerk resolves by rejecting, or by recording the document as read and letting the reviewer see the variance — ReceiptVault never guesses that "River Bend Urgent Care" is the same entity.

**Page-level rule.** `page_count` at intake is the manifest. Every page 1..`page_count` must receive an outcome. `MISSING` is recorded when the document's own label says `Page 2 of 2` but no page 2 exists in the file — this is exactly the "missing page 2" failure the shared workflow describes, and it makes the document unacceptable without deleting it. `PRESENT_ILLEGIBLE` and `AMOUNT_UNREADABLE` cover the "unreadable billed total" failure. `DUPLICATE` covers a scan where page 2 repeats page 1. `WRONG_DOCUMENT` covers a page belonging to a different visit.

**Rejection consequence and boundary.** A rejection is the *only* fact ReceiptVault contributes to the documents-missing branch: it returns `last_rejection` with reasons and `rejected_at`. The claim's AWAITING-DOCS state and its documents-due date (the shared example uses 2026-08-03) are ClaimDesk's to compute; the 90-day filing deadline (2026-09-27 for a 2026-06-29 service date) and the 2026-08-19 review deadline are ClaimDesk's and ReviewDesk's respectively. ReceiptVault computes none of them and must not be asked to.

**Correction coverage, including wrong inputs.** (i) Wrong claim or wrong employee at intake → void the document with `MISFILED_WRONG_CLAIM`/`WRONG_EMPLOYEE`, register a correct one; the wrong reference stays resolvable and explains itself. (ii) Wrong service date or provider entered at intake → because those fields are the claim's assertions, a mistaken entry is corrected by voiding and re-registering against the right claim, not by editing the header; a claim-side correction is a *new claim package* from ClaimDesk, and ReceiptVault records a new document against the corrected keys. (iii) Wrong file attached → `replace_document_version` with `WRONG_FILE_ATTACHED`. (iv) Missing or illegible page → reject, then `replace_document_version` with `MISSING_PAGE_SUPPLIED` / `ILLEGIBLE_RESCAN`; the rejected version remains inspectable so the sequence is auditable. (v) Bytes changed after intake → `integrity_status = FAILED`; the version cannot be accepted and the correct bytes arrive as a replacement version. (vi) Mis-keyed page finding → `correct_page_review` with a reason. (vii) Provider reissues a statement → new document reference supersedes the old; the old one is voided, never overwritten. There is no "unsent draft" state in this registry: an upload either arrived and was registered, or it never reached the office, so `received_at` is always a real past instant at or before `current_time`.

**Time rules.** All instants are recorded in UTC and displayed with the America/New_York local equivalent; all *dates* (service date, received date) are America/New_York calendar dates. `received_at` may not be after the current instant; `service_date` may not be later than today's local date and must fall within plan year 2026. There is no business-hours gate on writes — a clerk working at 07:40 does not get a refusal — and no invented clock-skew tolerance.

**Separation of duties.** Only the clerk's tools can move a version to ACCEPTED or REJECTED. The substantiation read is a read; it never mutates a document. Nothing here asserts what the card paid, what coverage applies, what the eligible amount is, or what will be paid.

**Unresolved / left to Draft.** The literal `claim_reference` value, the `receipt_reference` format, the opening document's file name, page count and SHA-256 value, the upload size ceiling, and the supported content-type list are local choices; the shared facts fix only employee 2481, service date 2026-06-29, provider, USD 486.00, and the 2026-07-14 upload. **Scenario note:** the opening statement should be seeded as a complete, legible two-page itemized statement so the documented happy path (accept → substantiated → review → payout) is reachable from 10:00 on 2026-07-20; the documents-missing branch is then exercised by rejecting that version and accepting a replacement, or by a second seeded claim — seeding it incomplete would make the primary observable outcome unreachable and contradict step 3 of the shared workflow.

## 6. Reference Data

**Document types** (`document_type_code`) — needed by intake and by the read's preference rule.

| Code | Meaning |
|---|---|
| `ITEMIZED_STATEMENT` | Provider's line-item bill; the preferred substantiating document (the opening upload) |
| `RECEIPT` | Provider's proof of payment |
| `EXPLANATION_OF_BENEFITS` | Payer statement of processed charges |
| `SUPERBILL` | Provider encounter form showing charges |
| `CARD_RECEIPT` | Merchant card slip; never sufficient alone under the substantiation rule |

**Required elements** (`element_code`) — the three sourced elements plus optional ones; the read reports located/not-located per element with its page number.

| Code | Required | Meaning |
|---|---|---|
| `PROVIDER_NAME` | yes | Name of the provider on the document |
| `SERVICE_DATE` | yes | Date of service shown on the document |
| `BILLED_AMOUNT` | yes | Total billed amount shown on the document |
| `PATIENT_RESPONSIBILITY` | no | Amount shown as patient responsibility |
| `LINE_ITEM_DETAIL` | no | Per-service line detail present |

**Page outcomes** (`page_outcome_code`): `PRESENT_LEGIBLE`, `PRESENT_ILLEGIBLE`, `MISSING`, `BLANK`, `DUPLICATE`, `WRONG_DOCUMENT`.

**Rejection reasons** (`reason_code`, 1–3 per rejection): `PAGE_MISSING`, `PAGE_ILLEGIBLE`, `AMOUNT_UNREADABLE`, `PROVIDER_MISMATCH`, `SERVICE_DATE_MISMATCH`, `NOT_PROVIDER_DOCUMENT`, `WRONG_DOCUMENT_TYPE`, `DUPLICATE_SUBMISSION`, `WRONG_CLAIM`, `CHECKSUM_MISMATCH`.

**Void reasons** (`void_reason_code`): `MISFILED_WRONG_CLAIM`, `WRONG_EMPLOYEE`, `DUPLICATE_DOCUMENT`, `SUPERSEDED_BY_CORRECTED_STATEMENT`, `WITHDRAWN_BY_EMPLOYEE`.

**Replacement reasons** (`replacement_reason_code`): `MISSING_PAGE_SUPPLIED`, `ILLEGIBLE_RESCAN`, `TRUNCATED_FILE`, `WRONG_FILE_ATTACHED`, `CORRECTED_PROVIDER_STATEMENT`.

**File constraints.** `checksum_algorithm` fixed to `SHA-256`, lowercase hex, 64 characters (S3-style algorithm-tagged checksum; FHIR `Attachment.hash` uses base64 SHA-1, so this is a deliberate local divergence and must be labelled as such). Content types: `application/pdf`, `image/jpeg`, `image/png`, `image/tiff`. Upload ceiling: a configured office limit (local choice, e.g. 15 MiB).

**Shared plan/clock facts** carried as read-only reference data (owned elsewhere): plan year 2026-01-01..2026-12-31, plan codes `MED-CHOICE`/`FSA-HLTH`/`FSA-DEP`, claim states `RECEIVED/AWAITING-DOCS/IN-REVIEW/DETERMINED/PAID/RETURNED`, current instant 2026-07-20T14:00:00Z, office hours 08:00–17:00 Mon–Fri, America/New_York. ReceiptVault displays them; it does not enforce eligibility, claim state or the 90-day filing window.

No employee roster, claim list, card-transaction list or opening history is seeded here. Prerequisite records: exactly one document — Elena Marsh's itemized statement, `employee_number` 2481, `service_date` 2026-06-29, provider Riverbend Urgent Care, `claimed_billed_amount_usd` 486.00, `document_type_code` `ITEMIZED_STATEMENT`, `received_at` 2026-07-14, version 1, `status` PENDING_REVIEW, `integrity_status` NOT_VERIFIED, no page reviews, no verdict, no substantiation.

## 7. Response Examples

**Limitation.** There is no published vendor API for a benefits receipt registry, so there is no ReceiptVault source response shape to reproduce. Per the research instruction, the local document/version/page-review/substantiation JSON, list envelopes, pagination and error bodies are left to Draft; the consequential business fields and consequences are settled in §3–§5.

What *is* verified are the three public shapes this environment's contract is modelled on. They are shown minimally and are **not** ReceiptVault's wire format:

*FHIR R4 `DocumentReference` (abbreviated) — grounds immutable documents, lifecycle and file identity:*

```json
{
  "resourceType": "DocumentReference",
  "identifier": [ { "system": "urn:example:receipts", "value": "…" } ],
  "status": "current",
  "docStatus": "final",
  "type": { "coding": [ { "code": "…" } ] },
  "context": { "period": { "start": "2026-06-29" } },
  "content": [ {
    "attachment": {
      "contentType": "application/pdf",
      "title": "…",
      "size": 184320,
      "hash": "…base64 SHA-1…",
      "creation": "2026-07-14T00:00:00Z"
    }
  } ],
  "relatesTo": [ { "code": "replaces", "target": { "reference": "DocumentReference/…" } } ]
}
```

`status` is one of `current | superseded | entered-in-error`; `relatesTo.code` includes `replaces` and `appends`. ReceiptVault's `SUPERSEDED`/`VOID`/`version_status` vocabulary maps to this idea, and its checksum is SHA-256 hex rather than FHIR's base64 SHA-1 — a labelled adaptation, not a FHIR-conformant claim.

*AWS Textract `AnalyzeExpense` (abbreviated) — grounds page-anchored element findings:*

```json
{
  "DocumentMetadata": { "Pages": 2 },
  "ExpenseDocuments": [ {
    "SummaryFields": [ {
      "Type": { "Text": "VENDOR_NAME", "Confidence": 99.1 },
      "ValueDetection": { "Text": "…", "Confidence": 98.4 },
      "PageNumber": 1
    }, {
      "Type": { "Text": "TOTAL", "Confidence": 99.6 },
      "ValueDetection": { "Text": "…", "Confidence": 97.2 },
      "PageNumber": 2
    } ]
  } ]
}
```

The `PageNumber` on each field is the precedent for `element_findings` carrying the page on which the provider, service date and billed total were read.

*AWS S3 checksum read (abbreviated) — grounds "record the checksum, then verify it before relying on the file":*

```json
{
  "ContentLength": 184320,
  "ChecksumSHA256": "…base64…",
  "Metadata": { }
}
```

`ChecksumSHA256` is returned only when the request sets `ChecksumMode: ENABLED`; the equivalent local behaviour is that `integrity_status` stays `NOT_VERIFIED` until the clerk verifies it, and a mismatch sets `FAILED` and bars acceptance.