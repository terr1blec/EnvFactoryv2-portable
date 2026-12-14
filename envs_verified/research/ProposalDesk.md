## 1. Direction

**ProposalDesk** — the account manager's costed-proposal desk at Northlight Studio, Providence. It fills the gap between a qualified lead (InquiryDesk) and a signature envelope (SignoffDesk): nothing in the ecosystem currently writes the costed scope, USD fee lines, cited design export and numbered awaiting-approval revisions that the coordinator binds an envelope to and that a scope change must supersede.

## 2. Overview

ProposalDesk is operated by one signed-in account manager. Two connected workflows run through it:

- **Costed first issue.** Record the qualified-inquiry handoff (inquiry reference, qualified summary version, business/contact, project type, budget band with its USD range, desired launch date), record the completed DesignLibrary export (asset reference, asset revision, export reference, format, checksum), open a proposal on that inquiry reference, write the costed scope and USD fee lines, cite the (asset revision, export reference) pair, and issue revision 1 as `awaiting_approval` with a 30-day validity.
- **Post-signing scope change.** Record the client's requested change and open revision 2 as a draft; when revision 2 is issued it becomes the current revision and revision 1 becomes `superseded`, so the revision-1 envelope/acceptance is stale downstream and no deposit can be billed against revision 1.

**Scope boundary.** ProposalDesk owns proposals, their numbered revisions, fee lines, the citation of a completed export, and the revision supersession trail. It does **not** qualify inquiries (InquiryDesk), create or verify exports (DesignLibrary), send envelopes or record signatures (SignoffDesk), schedule production (StudioFloor) or bill deposits (InvoiceDesk). Acceptance identity and signing time stay in SignoffDesk; ProposalDesk guarantees only *which revision is current* and *its accepted-fee basis* (`fee_total_usd`).

**Source grounding and limitation.** No public API specification exists for a design-studio proposal desk matching this workflow, and this run has no live documentation access. The costed-document semantics below (numbered costed document, ordered line items with quantity/unit amount/line amount, document status vocabulary, currency code, expiry date) are taken from the documented **Xero Accounting API `Quotes` endpoint** and the **Intuit QuickBooks Online Accounting API `Estimate` object**; ISO 4217 supplies the USD currency code. Revision-numbered supersession, export citation and the qualified-inquiry gate are **simulator semantics derived from the supplied ecosystem brief**, not vendor facts. Uncertain vendor details are marked.

## 3. Entities

**QualifiedInquiryRecord** — ProposalDesk's immutable snapshot of the InquiryDesk handoff for one summary version. Owned by InquiryDesk; ProposalDesk stores only what it was given and never edits the source.
Fields: `inquiry_reference` (natural key quoted downstream), `summary_version` (integer), `state` (must be `qualified`), `business_name`, `contact_first_name`, `contact_last_name`, `contact_email`, `contact_phone`, `project_type_code`, `budget_band_code`, `budget_min_usd`, `budget_max_usd` (decimal, 2 dp, `min <= max`), `desired_launch_date` (calendar date), `qualified_at`, `qualified_by`, `recorded_at`, `recorded_by`. The budget band is a **range, never a quoted price**; ProposalDesk must not invent a band, project type or launch date.

**ExportEvidence** — ProposalDesk's mirror of a DesignLibrary export, keyed by `export_reference` (natural key from DesignLibrary). Owned by DesignLibrary; the operator records what was reported.
Fields: `export_reference`, `asset_reference`, `asset_revision` (integer — an **asset** revision), `format` (closed: `PDF` | `PNG`), `file_checksum` (sha-256 hex string), `completed_at` (only when completed), `status` (closed: `pending` | `completed` | `failed` | `superseded`), `status_history` (append-only: prior status, changed_at, note), `recorded_at`. A single export reference has exactly one current status; earlier statuses stay readable.

**Proposal** — the account manager's working record for one inquiry.
Fields: `proposal_reference` (local allocation, e.g. `PROP-2026-0001`), `inquiry_reference`, `inquiry_summary_version` (the version the header facts were copied from), `business_name`, contact block, `project_type_code`, `budget_band_code`, `budget_min_usd`, `budget_max_usd`, `desired_launch_date`, `currency` (always `USD`), `status` (closed: `draft` | `awaiting_approval` | `withdrawn`), `current_revision_number` (highest issued revision; `null` before first issue), `created_at`, `created_by`, `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, `updated_at`. Header facts are copies of the recorded qualified summary; they are corrected only from a recorded summary (see Rules).

**ProposalRevision** — one numbered, immutable-once-issued version of the costed scope. Revisions are numbered `1..n` per proposal, contiguous, never reused, never renumbered.
Fields: `proposal_reference`, `revision_number`, `state` (closed: `draft` | `awaiting_approval` | `superseded` | `withdrawn`), `title`, `scope_summary`, `deliverables` (ordered list of named deliverables, each with name and optional description), `phases` (ordered named phases), `included_design_revision_rounds` (integer ≥ 0, default **2** — the standard scope's design revision rounds, a *different* counter from revision numbers), `assumptions`, `exclusions`, `proposed_launch_date`, `currency` (`USD`), `fee_total_usd` (decimal 2 dp, sum of line totals), `citation` (`asset_reference`, `asset_revision`, `export_reference`, `format`, `file_checksum` snapshotted at issue), `issued_at`, `issued_by`, `valid_until` (date), `supersedes_revision`, `superseded_by_revision`, `superseded_at`, `change_reason_code`, `client_request_reference`, `client_requested_at`, `created_at`, `updated_at`.

**FeeLine** — ordered, revision-scoped cost line.
Fields: `line_number` (1..n contiguous), `description`, `deliverable_name` (optional link to a named deliverable/phase in the same revision), `quantity` (decimal > 0), `unit_price_usd` (decimal 2 dp ≥ 0), `line_total_usd` (`round_half_up(quantity × unit_price_usd, 2)`).

**ProposalEvent** — append-only audit: `event_id`, `proposal_reference`, `revision_number` (nullable), `event_type` (recorded inquiry, recorded export, created, scope updated, fee lines set, export cited, issued, superseded, scope-change opened, header corrected, withdrawn), `occurred_at`, `actor`, `detail` (prior/new values, reason codes).

## 4. Tools

Capability set required by the two workflows; local names/signatures/envelopes are Draft's choice. Every write records a `ProposalEvent` and the acting account manager. All reads/writes are scoped to the one signed-in operator.

**Discovery and reference**
- Read the closed catalogs before writing: export formats, currencies, proposal statuses, revision states, export statuses, scope-change reasons, withdrawal reasons, and the fixed terms (30-day validity, standard 2 design revision rounds). Inquiry-derived catalogs (`project_type_code`, `budget_band_code`) are **not** seeded here — they arrive only inside a recorded qualified summary.
- List proposals filtered by status, inquiry reference, current revision state and update window; returns the proposal reference the operator quotes downstream.
- Read one proposal end to end: header with copied inquiry facts, current revision with scope, fee lines, totals, citation and validity, full revision list with supersession links, recorded export evidence used, and event trail.
- List revisions of one proposal showing state, `issued_at`, `valid_until`, `fee_total_usd`, cited (asset revision, export reference), `superseded_by_revision`, `change_reason_code` — the readback that proves a scope change superseded revision 1.
- List the proposal's events with before/after values.

**Upstream handoff capture**
- **Record a qualified inquiry** from InquiryDesk: `inquiry_reference`, `summary_version`, `state`, business/contact fields, `project_type_code`, `budget_band_code`, `budget_min_usd`, `budget_max_usd`, `desired_launch_date`, `qualified_at`, `qualified_by`. Refuses when state is not `qualified`, when the budget range is missing/inverted, or when the same reference/version is re-recorded with different facts (that is a new summary version, not an edit). Re-recording a **higher** `summary_version` for the same inquiry is allowed and makes older recorded versions historical.
- **Record or update export evidence** from DesignLibrary by `export_reference`: asset reference, asset revision, format, checksum, `completed_at`, status. Same reference may be re-recorded only to move status forward along `pending → completed|failed`, `completed → superseded`, preserving the prior status in history; it never rewrites the asset revision or checksum of a completed export.
- **List export evidence** filtered by asset reference, status and format, so the manager can pick a `completed` PDF/PNG export to cite.

**Proposal lifecycle**
- **Create proposal draft** on a recorded qualified inquiry reference (plus optional title). Allocates the proposal reference, copies the header facts and the `inquiry_summary_version`, sets `currency = USD`, and creates revision 1 as `draft`. Refuses without a recorded *qualified* summary, or when the inquiry already has a proposal whose status is not `withdrawn`.
- **Update draft revision** (draft only): title, scope summary, deliverables, phases, `included_design_revision_rounds`, assumptions, exclusions, `proposed_launch_date`. Refuses on an issued, superseded or withdrawn revision.
- **Set fee lines** (draft only): replace the ordered line list; recomputes `line_total_usd` per line and `fee_total_usd`. Refuses empty lists, `quantity <= 0`, negative unit price, or more than 2 decimals in unit price / total.
- **Cite design export** (draft only): `asset_reference`, `asset_revision`, `export_reference`. Refuses unless a recorded export exists for that reference with status `completed`, format `PDF` or `PNG`, and a checksum; explicitly refuses `pending`, `failed` and `superseded` exports. Stores the citation snapshot (including format and checksum) on the draft.
- **Issue revision** (draft → `awaiting_approval`): stamps `issued_at` (America/New_York), `valid_until = issue date + 30 calendar days`, `fee_total_usd`, the citation snapshot, and `issued_by`; sets `supersedes_revision` to the previously current revision and flips that revision to `superseded` with `superseded_by_revision`/`superseded_at`; updates the proposal to `awaiting_approval` with the new `current_revision_number`. Refuses when: no draft revision exists; fee lines are empty or `fee_total_usd <= 0`; no citation is set; the citation's export is no longer `completed` (re-validated at issue); or the proposal header's `inquiry_summary_version` is not the latest recorded summary for that inquiry. Returns the issued revision with validity and the superseded predecessor.
- **Open scope-change revision** (current issued revision required): records `change_reason_code`, `client_request_reference`, `client_requested_at`, and creates revision N+1 as a `draft` pre-populated from the current revision (scope, deliverables, phases, rounds, fee lines, citation) for the manager to edit. The current revision stays current until the new revision is issued. Refuses when there is no issued revision, or when the proposal is `withdrawn`.
- **Correct proposal header** with a stated reason: repairs copied business/contact/project/budget/launch facts, or re-pins them to a newer recorded qualified summary. Refuses any value that does not equal the latest recorded qualified summary for that inquiry (the manager cannot hand-type a band, project type or launch date), and refuses on a withdrawn proposal. Issued revisions keep their own frozen scope and fee; a correction that changes commercial facts is carried by a new revision.
- **Withdraw proposal** with a reason code and note: terminates the proposal (`withdrawn`), moves any draft revision and the current revision to `withdrawn`, leaves already `superseded` revisions as `superseded`, and blocks any further revision. Reference and full history remain readable.

## 5. State & Rules

**Time and units.** Default `current_time = 2026-07-20T14:00:00+00:00` (= 10:00 America/New_York, EDT UTC−4). All stored timestamps are ISO 8601 with the local offset; all dates are America/New_York calendar dates. All money is `USD` (ISO 4217) with 2 decimal places; quantities are decimals greater than zero. No tax, discount, surcharge or multi-currency handling is in scope (simulator exclusion — the brief states USD amounts only).

**Opening state.** At the shared instant the single inquiry is logged but **not** qualified, so ProposalDesk opens with **no recorded qualified inquiry, no export evidence, no proposals, no revisions**. All of it is created through the tools; a wire example or seed value does not create an opening proposal.

**Fee arithmetic.** `line_total_usd = round_half_up(quantity × unit_price_usd, 2)`; `fee_total_usd = Σ line_total_usd` (sum of already-rounded lines, never re-rounded). `fee_total_usd` must exceed 0 to issue. `fee_total_usd` is the accepted-fee basis the downstream 50% deposit is computed from; ProposalDesk does not compute the deposit, due date or payment state.

**Qualification gate.** A proposal exists only on a recorded qualified summary; a proposal revision can be issued only while the proposal's `inquiry_summary_version` equals the latest recorded summary version for that inquiry. A newer recorded summary therefore blocks issuing until the manager re-pins the header with the correction tool (simulator rule, grounded in the brief's "never invents a budget band" handoff). Declined or voided inquiries never qualify.

**Citation gate.** The cited export must be `completed` with format `PDF` or `PNG` and a checksum at **both** citation time and issue time; `pending`, `failed` and `superseded` exports are refused. `asset_revision` (DesignLibrary numbering), `revision_number` (proposal numbering) and `included_design_revision_rounds` (the two standard creative revision rounds) are three distinct counters and are never substituted for one another. Format and checksum are snapshotted onto the issued revision, so a later DesignLibrary change cannot silently alter what was quoted.

**Revision lifecycle.** `draft → awaiting_approval → superseded` (or `withdrawn` via proposal withdrawal). At most one current (issued, non-superseded, non-withdrawn) revision per proposal; issuing N+1 supersedes N atomically. Revisions are append-only once issued: an issued scope, fee, citation or validity is **never edited**. A mistake in an issued revision (wrong fee, wrong asset revision, wrong launch date) is corrected by opening and issuing a further revision with a `change_reason_code` — not by editing, renumbering or deleting. Only drafts are editable.

**Scope change after signing.** The manager records the client's requested change (`change_reason_code` from a closed catalog, `client_request_reference`, `client_requested_at`) and issues revision N+1. From that moment revision N is `superseded` and its acceptance is stale for StudioFloor and InvoiceDesk; ProposalDesk cannot void or supersede the peer's envelope — it exposes the supersession, and the coordinator must supersede the old envelope and build one for revision N+1. If the new scope changes the design asset, the manager records a fresh completed export and re-cites it; the carried-forward citation is re-validated at issue and refused if it has since been superseded or failed.

**Validity.** `valid_until = issued_at date + 30 calendar days` (shared 30-day proposal validity; date arithmetic is a simulator choice — the boundary day itself is a Draft decision). Expiry is **derived**: a revision past `valid_until` reads as no longer open for approval but its state does not silently change, because envelope expiry is SignoffDesk's responsibility. Expiry does not block opening a further revision.

**Withdrawal and recovery.** `withdraw_proposal` is terminal for the proposal: draft and current revisions become `withdrawn`, superseded revisions stay superseded, no further revision can be issued, and the reference plus all history remain readable. Withdrawing does **not** resurrect an earlier superseded revision. Opening a proposal on the wrong inquiry is handled by withdrawal, not deletion.

**Caller assertions.** The operator cannot assert a fact the upstream record contradicts: a citation naming an export whose recorded status is not `completed` is refused; a header value differing from the latest recorded qualified summary is refused; a revision cannot be issued twice or skip a number.

**Correction coverage (incl. mistaken inputs and drafts).** Covered: wrong contact/business/project/band/launch copied onto the header (correction tool, reason required, prior values kept); a pending/failed/superseded export wrongly recorded as completed (status re-recording with history, plus citation/issue re-validation); a draft with a mistyped fee line (set fee lines again); a wrong issued fee or scope (new revision); a client change request recorded against the wrong revision reference (the draft revision can be withdrawn with the proposal and reopened as a fresh proposal — no in-place edit of an issued revision). Unsent drafts never reach SignoffDesk.

**Source vs. local.** Grounded: USD/ISO 4217 currency, 30-day validity, 2 standard revision rounds, 50% deposit/Net 15 (downstream facts, not computed here), line-item costed document with status and expiry. Simulator semantics: revision numbering/supersession, export-citation gate, inquiry-summary pinning, reference formats, status catalogs, expiry derivation. Unverified: any specific vendor's proposal-version API (see §7).

## 6. Reference Data

Static, closed catalogs (needed by citation validation, revision state checks and reason-coded writes):

| Catalog | Entries (representative) | Used by |
|---|---|---|
| `export_formats` | `PDF`, `PNG` (shared fact: exports are delivered as PDF or PNG) | cite / issue validation |
| `currencies` | `USD` (ISO 4217; 2 dp) | all fee lines and totals |
| `proposal_statuses` | `draft`, `awaiting_approval`, `withdrawn` | list filter, withdrawal |
| `revision_states` | `draft`, `awaiting_approval`, `superseded`, `withdrawn` | revision readbacks |
| `export_statuses` | `pending`, `completed`, `failed`, `superseded` | export recording, citation gate |
| `scope_change_reasons` | `added_deliverable`, `removed_deliverable`, `revised_deliverable`, `timeline_change`, `fee_adjustment` | scope-change revision, corrective re-issue |
| `withdrawal_reasons` | `client_declined`, `client_went_silent`, `opened_in_error`, `replaced_by_new_proposal` | proposal withdrawal |
| Fixed terms (not a table) | `validity_days = 30`, `standard_design_revision_rounds = 2`, `currency = USD` | issue, scope |

**Not seeded here:** `project_type_code` and `budget_band_code` (with USD min/max) belong to InquiryDesk's closed catalogs and reach ProposalDesk only inside a recorded qualified summary; the mutable peer facts (inquiry reference, summary version, business/contact, launch date, and the DesignLibrary asset/export references with their statuses) arrive only through the two recording tools. Prerequisite data for a reachable run: one qualified inquiry reference with a USD budget range, and one completed PDF or PNG export for that client project.

## 7. Response Examples

**Limitation.** No public API specification for a design-studio proposal desk was verified, and this run had no documentation access. ProposalDesk's own record, list, pagination and error JSON is therefore left to Draft; the established business fields and consequences are in §3–§5. The shapes below are documented costed-document semantics used only to ground field types (ordered line items, quantity/unit amount/line amount, currency code, status, expiry) — they are **not** ProposalDesk's contract and must not be copied as its envelope.

Xero Accounting API, `Quotes` endpoint (documented quote object; status vocabulary `DRAFT`, `SENT`, `DECLINED`, `ACCEPTED`, `INVOICED`; line items carry `Quantity`, `UnitAmount`, `DiscountRate`, `LineAmount`; document totals `SubTotal`, `TotalTax`, `Total`; `CurrencyCode`, `ExpiryDate`, `Date`):

```json
{
  "QuoteID": "…uuid…",
  "QuoteNumber": "QU-0001",
  "Status": "SENT",
  "CurrencyCode": "USD",
  "Date": "2026-07-20",
  "ExpiryDate": "2026-08-19",
  "LineItems": [
    { "Description": "Brand identity package", "Quantity": 1.0000,
      "UnitAmount": 4800.00, "LineAmount": 4800.00 }
  ],
  "SubTotal": 4800.00,
  "TotalTax": 0.00,
  "Total": 4800.00
}
```

Intuit QuickBooks Online Accounting API, `Estimate` object (documented; `TxnStatus` includes `Pending`, `Accepted`, `Closed`, `Rejected`; `ExpirationDate`; `CurrencyRef.value`; sales lines under `SalesItemLineDetail` with `Qty` and `UnitPrice`; `TotalAmt`; `DocNumber`):

```json
{
  "Id": "…",
  "DocNumber": "1001",
  "TxnStatus": "Pending",
  "TxnDate": "2026-07-20",
  "ExpirationDate": "2026-08-19",
  "CurrencyRef": { "value": "USD" },
  "Line": [
    { "DetailType": "SalesItemLineDetail", "Amount": 4800.00,
      "Description": "Brand identity package",
      "SalesItemLineDetail": { "Qty": 1, "UnitPrice": 4800.00 } }
  ],
  "TotalAmt": 4800.00
}
```

**Unresolved for Draft:** (a) whether any vendor's proposal/quote API exposes numbered *document versions* with explicit supersession — Xero and QuickBooks do not, so revision supersession here rests on the shared brief, not a vendor contract; (b) the exact treatment of the 30th validity day; (c) proposal-reference format and the pagination/error envelope, which are local design choices.