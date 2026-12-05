## 1. Direction

**TripCase** — the visa consultant's case desk inside the existing VisaOffice ecosystem, filling the gap between the curated rule registry (EntryRules) and the evidence registry (DocumentVault): one signed-in consultant turns a traveler's itinerary into an application reference whose requirement checklist, readiness decision and submission status are pinned to one exact EntryRules version.

## 2. Overview

TripCase is a private back-office system, not a vendor API. No public OpenAPI/Swagger specification, SDK or developer portal exists for it, and none exists for any VisaOffice member; the only verifiable public artefacts are the regulatory and consular texts that fix the requirement categories, thresholds, windows and fee bands the registry carries. Research therefore grounds the *business* contract in: Regulation (EC) No 810/2009 (the Schengen Visa Code) as amended by Regulation (EU) 2019/1155; Regulation (EU) 2016/399 (Schengen Borders Code) Art. 6; Regulation (EU) 2018/1806 Annexes I–II (visa-required nationalities); Commission Delegated Regulation (EU) 2024/1415 (fee amounts from 11 June 2024); and the published Portugal short-stay guidance of the Consulate General of Portugal in London and its VFS Global UK visa application centres. Where those sources give a value, it is cited below; where the exact Portugal-specific figure is a consulate publication, it is carried by EntryRules and marked as such rather than asserted here.

One operator, one connected workflow: (a) open a case from the itinerary, pin the resolved EntryRules version and compare its requirement lines with the itinerary; (b) issue the application reference and its requirement checklist, mirror DocumentVault's per-line evidence read, and record a readiness decision; (c) record the submission outcome against the consulate's returned reference, and reopen the comparison when the consulate or a destination notice adds a requirement or moves the departure date.

**Exclusions (stated once):** TripCase does not publish rule text, own evidence files or evidence status, submit to the consulate, own the returned consulate reference, publish advisories, or hold traveler subscription controls. It opens with no cases, no drafts, no pins and no comparisons.

**Peer-contract limitation:** in the current catalogue only `EntryRules` and `DocumentVault` have published sketches. `SubmissionDesk`, `AdvisoryWire`, `CoordinatorDesk` and `TravelerPortal` are named in the brief but not yet specified, so TripCase must expose a *local* surface for recording the submission outcome and returned reference and must not assume peer field names beyond what the brief fixes: the returned consulate reference is distinct from the application reference, and the consulate's state resolves to accepted / further documents requested / changed departure date.

## 3. Entities

**CaseDraft** (local, invisible downstream, consumes no reference). Staged itinerary and traveler details that may be corrected or discarded before anything is issued: `draft_reference`, traveler display name, nationality, passport type, passport number (optional), passport issue date, passport expiry date, residence country (`GB`), UK residence-permit type and expiry, destination country, travel purpose, intended departure date, intended return date, lodging basis, staged-by, created/updated instants, validation findings. Discarding leaves an audit event and no case.

**ApplicationCase** (durable, TripCase-owned identity). Purpose: the case of record for one traveler's one short-stay application. Fields: `application_reference` (TripCase-issued, distinct from any consulate reference), the traveler and itinerary fields above as recorded (itinerary edits supersede, never overwrite, an earlier itinerary snapshot), `stay_days` (derived, inclusive), `case_state`, current `rule_pin` pointer, current `comparison_version`, current `checklist_version`, current readiness standing, mirrored `submission_status` with `consulate_returned_reference` when recorded, `closed_at`/`withdrawn_at` and reasons, `created_at`/`updated_at`. Relationships: one case → many rule pins (only one current), many comparisons, many checklist versions, many evidence-status reads, many case events.

**RulePin** (mirror of one exact EntryRules version). Purpose: the authority TripCase cites for requirements, recorded so a later withdrawal or supersession upstream is visible against a live case. Fields copied from `EntryRules.resolve_rule_version` / `get_rule_version` — `rule_set_code`, `rule_version`, `content_sha256`, `effective_from`, `effective_to`, `validity_window_start`, `validity_window_end`, `max_stay_days`, `reference_period_days`, `lodging_window_earliest_days_before_departure`, `lodging_window_latest_days_before_departure`, `consular_fee_schedule`, and the ordered `requirement_lines` snapshot (each: `line_no`, `requirement_code`, `label`, `category`, `obligation`, `condition_text`, `applies_to`, `accepted_evidence`, `thresholds`, `source_reference`, `notes`). Plus TripCase-local: `resolved_as_of` (the instant the consultant resolved), `pinned_at`, `pin_status` (current / superseded_by_pin / upstream_withdrawn_observed), `superseded_by`. TripCase never edits line text; it only evaluates the structured `applies_to` and `thresholds` fields it is given.

**RequirementComparison** (numbered, immutable per version). Purpose: TripCase's own judgement of which requirement lines this case must satisfy and whether the itinerary itself already fails one. Fields: `application_reference`, `comparison_version`, `rule_set_code`/`rule_version`/`content_sha256` it rests on, the itinerary snapshot (departure/return, passport expiry, insurance figure where stated, lodging window), per-line results (`line_no`, `requirement_code`, `applicability` = `applies` | `not_applicable` | `conditional` | `manual_review`, `itinerary_finding` = `satisfied_by_itinerary` | `action_required` | `insufficient_data`, `finding_code`, `finding_note`), overall outcome, `recorded_at`/`recorded_by`, `supersedes_version`, `reopen_reason_code`, `note`. A comparison never mutates; a re-run is a new version.

**RequirementChecklist** (versioned, issued with the application reference). Purpose: the artefact DocumentVault adopts, one per `checklist_version`. Fields: `application_reference`, `checklist_version`, traveler display name, destination, nationality, passport type, purpose, `rule_set_code`, `rule_version`, intended departure/return, `checklist_issued_at`, and `lines` in the shape DocumentVault already requires from `record_requirement_checklist`: `line_no`, `requirement_code`, `label`, `category`, `obligation`, `applies_to`, `accepted_evidence`, `thresholds` — plus TripCase's `applicability` for that case. Applicable lines only are carried as must-satisfy; `not_applicable` lines are carried with their determination so the clerk can see the exclusion.

**EvidenceStatusRead** (mirror, not ownership). Purpose: what TripCase read from DocumentVault's `get_evidence_status(application_reference, checklist_version)` and what the readiness decision was based on. Fields: `application_reference`, `checklist_version` read, `read_at` (Europe/London local + UTC), per-line `status_label` (DocumentVault's vocabulary, e.g. missing / received / accepted / rejected / expired), `evidence_reference` list, TripCase's mapped standing per line (`evidence_accepted` | `evidence_outstanding` | `not_applicable`), counts, `note`. A read is immutable evidence of what was seen at that instant.

**ReadinessDecision** (versioned). Fields: `application_reference`, `decision_version`, `readiness` = `ready_to_submit` | `not_ready`, the `comparison_version` and `checklist_version` it rests on, the `evidence_status_read` reference it rests on, `outstanding_lines`, `blocking_findings`, `decided_at`/`decided_by`, `note`, and the later `superseded_by` / `reset_reason`.

**SubmissionStatusRecord** (mirror of SubmissionDesk's outcome). Fields: `application_reference`, `consulate_returned_reference`, `submitted_at` (Europe/London), `appointment_at`, `consulate_status_label` as read (mapped to TripCase's vocabulary `accepted` | `further_documents_requested` | `departure_date_changed` | `other`), `outstanding_action`, `note`, `recorded_at`, `supersedes`. TripCase never mints or alters the returned reference.

**CaseEvent** (append-only audit): `event_id`, `application_reference`, `event_type`, `at` (UTC) and `local_time`, `actor`, `reason_code`, `note`, `changed_fields`.

## 4. Tools

Capabilities, not signatures; local names, defaults and envelopes are Draft's choice. Every write names the case by `application_reference` except the draft tools, and every consequential decision names the rule version, comparison version, checklist version and evidence read it rests on.

**Discovery and reference**

- Reference-catalogue read: the closed value sets TripCase enforces (purpose, passport type, nationality, case state, applicability, itinerary-finding, readiness, reopen reason, consulate status label, date/time formats, page limits) so no caller guesses a code. Requirement categories are *not* TripCase's catalogue — they arrive with the rule lines and are echoed.
- Case listing: filter by state, traveler name, application reference, departure-date range; newest-first; paged.
- Case read: the full current picture — traveler, itinerary, current pin (with digest), current comparison, current checklist version, latest evidence read, readiness standing, submission status and returned reference, outstanding lines and blocking findings.
- Case event listing: append-only trail including discarded drafts, superseded pins, reopened comparisons and withdrawn cases.

**Opening a case**

- Create draft: records the traveler and itinerary and returns a `draft_reference`; validates that destination is a Schengen destination handled by the office, purpose is a short-stay purpose, return is after departure, passport expiry is after departure, and that the stay does not exceed the reference period on its face. It does not yet know `max_stay_days`, so the definitive stay check belongs to the comparison.
- Update draft: replaces staged itinerary/traveler fields wholesale so a mistyped date never becomes a case fact.
- Discard draft: abandons the staged case with a reason, consuming no application reference.

**Pinning the rule version and comparing**

- Record entry-rule version: the consultant (or an operator transcribing the `EntryRules` read) records the single governing version for this scope — `rule_set_code`, `rule_version`, `content_sha256`, effective and validity windows, stay/lodging facts, fee schedule, and the ordered requirement-line snapshot — together with `resolved_as_of`. TripCase refuses a pin whose `validity_window_start`/`_end` do not contain the intended travel dates, whose `effective_from`/`effective_to` do not cover `resolved_as_of`, whose digest is malformed, or that duplicates a line number. Re-pinning supersedes the prior pin and never edits it.
- Compare requirements: runs the per-line comparison of the current pin against the recorded itinerary and issues the next `comparison_version`. Refuses when no current pin exists, when the pin's validity window no longer covers the itinerary (dates changed after pinning), or when a required itinerary fact (e.g. stated insurance coverage, lodging window) is absent for a line whose `thresholds` need it — in that last case it records `insufficient_data` rather than guessing. It evaluates only structured `applies_to`/`thresholds`; a line whose condition is prose-only becomes `manual_review` with the condition text attached.
- Issue application reference: mints `application_reference` and `checklist_version` 1 from the current comparison, moves the case to `open`, and returns the checklist. Refuses without a current comparison, or if the itinerary fails an absolute precondition carried by the pin (stay longer than `max_stay_days` in `reference_period_days`) — that must be corrected first, not submitted on.
- Requirement-checklist read: the DocumentVault handoff — returns the checklist for a given `checklist_version` in the field shape DocumentVault's `record_requirement_checklist` requires, so the clerk adopts exactly the lines TripCase compared.

**Evidence mirror and readiness**

- Record evidence status: records what DocumentVault reported for this application at this instant, keyed by the `checklist_version` that was read, with per-line labels and evidence references. Refuses a read whose `checklist_version` is not the case's current checklist version (a stale read cannot support a decision) and refuses a line number absent from that checklist.
- Assess readiness: the case decision. Returns `ready_to_submit` only when a current comparison exists, every `applies` line maps to `evidence_accepted` in the latest evidence read for the current checklist version, and no line carries `action_required`. Otherwise returns `not_ready` with the outstanding lines and blocking findings enumerated. Refuses if there is no evidence read at all, or if the latest read predates the current checklist version or current comparison version. Recording a readiness decision is a versioned event; a later reopen resets standing without deleting the earlier decision.

**Submission tracking and reopen**

- Record submission status: stores SubmissionDesk's submission outcome against the application reference — submitted instant, appointment, the consulate's `consulate_returned_reference`, the consulate's status label and any outstanding action. Refuses a returned reference equal to the application reference (they are different identifiers), refuses a blank returned reference, and refuses submission recording while the case is not `ready_to_submit`. A consulate status of *further documents requested* or *departure date changed* sets the case to `action_required` and demands a reopen, so the views cannot keep showing a completed submission.
- Revise itinerary: records a changed departure/return date or corrected traveler/passport fact on an issued case, superseding the itinerary snapshot and invalidating the pin's applicability, the comparison and the readiness standing. It refuses to leave the case ready; the consultant must re-pin and re-compare for the new dates before readiness can be recorded again.
- Reopen requirement comparison: records the reason (consulate further-documents request, changed departure date, or an upstream rule version change/withdrawal observed on the pinned version) and returns the case to comparison-pending; the next comparison issues a new `checklist_version` that DocumentVault adopts, so a new missing line can be filed. Refuses when the case is `closed` or `withdrawn`.
- Close case: terminal outcome (decided/refused/abandoned by traveler) with a coded reason; keeps every pin, comparison, checklist and read readable.
- Withdraw case: abandons a case before submission with a reason; refuses once a submission status has been recorded (that path is reopen → close, not withdrawal).

## 5. State & Rules

**Jurisdiction and clock.** Bristol, England; all local times Europe/London (BST, UTC+1 on 20 July 2026); office hours 09:00–17:30. Opening instant `2026-07-20T14:00:00Z` = 15:00 local. TripCase stores instants in UTC and renders local time; notice/date windows use Europe/London local dates. No member converts EUR to GBP: consular fees stay EUR as published, office service fees are GBP. *(Simulator/brief fact, not a vendor API fact.)*

**Lifecycle.** `draft → open → ready_to_submit → submitted`, with `action_required` as a live state entered from `ready_to_submit`/`submitted` on a reopen, and terminal `closed` / `withdrawn`. Allowed transitions only: draft→open via application-reference issue; open→ready via a readiness decision; ready→open when a new comparison or checklist version is issued; ready/submitted→action_required on revise-itinerary or reopen; action_required→open→ready→submitted again; any non-terminal→closed; draft/open/ready→withdrawn. A `submitted` case cannot be re-readied without an intervening reopen.

**Requirement evaluation (sourced).** The pinned rule version is the sole authority for requirements and thresholds; TripCase evaluates only structured fields and never restates rule text. Regulatory facts the registry encodes, and which therefore appear in comparisons: passports must be valid at least three months after the intended departure from Schengen and issued within the previous ten years (Schengen Borders Code, Regulation (EU) 2016/399, Art. 6(1)(a)); a short-stay stay may not exceed 90 days in any 180-day period (same Art. 6(1)) — carried as `max_stay_days` / `reference_period_days`, so TripCase compares against the pinned values rather than a hardcoded 90; travel medical insurance must cover the whole stay across all Schengen states with minimum coverage of EUR 30,000 (Visa Code, Regulation (EC) No 810/2009, Art. 15); an application may be lodged no earlier than six months and, in principle, no later than 15 calendar days before the intended visit (Visa Code Art. 14(1), as amended by Regulation (EU) 2019/1155). TripCase records the lodgement-window standing as a case finding (`lodgement_window_late` / `lodgement_window_early`) rather than refusing the case, because the Code allows later lodging in justified individual cases; the justification is a note, not a waiver TripCase can grant.

**Requirement-line determination.** For each line: `not_applicable` only when the line's `applies_to` is structured and evaluable and the itinerary does not match it; `manual_review` whenever applicability depends on prose-only conditions; `action_required` when the itinerary itself contradicts a threshold (e.g. passport expiry earlier than the required margin, stated insurance below the coverage threshold, lodging dated outside the pinned lodging window); `satisfied_by_itinerary` when the itinerary meets the threshold with no document needed. `action_required` is a hard block on readiness — evidence filing cannot cure an itinerary that is itself non-compliant.

**Evidence is read, not owned.** DocumentVault owns evidence status; TripCase maps the public status label into its own standing vocabulary (shared meanings permit this translation) and refuses to treat `missing`, `rejected` or `expired` as satisfied. A read keyed to a superseded `checklist_version` is stale and cannot support readiness; the remedy is a new comparison and checklist version, then a fresh read.

**Corrections.** Nothing consequential is overwritten: itinerary revisions supersede an itinerary snapshot; rule re-pins supersede a pin; comparisons, checklists, readiness decisions, evidence reads and submission records are versioned and append-only. Mistaken inputs are corrected by superseding records, and an unsent/mistyped draft is discarded rather than promoted. A wrongly pinned rule version (e.g. the analyst later withdrew it upstream) is not silently replaced: the case records `upstream_withdrawn_observed`, reopens, and re-pins to a named replacement version, leaving the wrong citation readable on the case history. Caller-supplied facts cannot contradict known predecessor events — e.g. an evidence read naming a checklist version that was never issued, or a returned reference identical to the application reference, are refused.

**Reference distinctness.** `application_reference` is TripCase's own identifier issued once per case; `consulate_returned_reference` arrives only from SubmissionDesk and is never generated, edited or reused by TripCase. Neither is a substitute for the other in any read.

**Fees.** EntryRules supplies the consular fee schedule; TripCase mirrors the applicable band on the case for display only (Visa Code Art. 12 as amended: EUR 90 for adults, EUR 45 for children aged 6–11, exemption under 6, and a reduced EUR 35 band for nationals of third countries covered by a readmission agreement — amounts set by Commission Delegated Regulation (EU) 2024/1415 from 11 June 2024). TripCase does not compute, convert or collect fees; the office's own GBP service fee is not a TripCase field.

**Unresolved / for Draft.** Whether TripCase advances its own clock beyond the shared opening instant, the exact application-reference format, page sizes, and the precise Portugal daily-subsistence threshold and UK-residence-permit validity margin (consulate publications carried by EntryRules) are open. The four unspecified peer members' field names are unknown; TripCase's submission-status recording surface is therefore a local adaptation of the brief's stated facts.

## 6. Reference Data

TripCase holds no opening records: no case, draft, pin or comparison exists at `2026-07-20T14:00:00Z`. Prerequisites are the EntryRules published rule set (already present in that member) and DocumentVault's checklist adoption, both read at workflow time.

**Travel purpose (short-stay, closed set)** — needed to resolve and pin a rule version: `tourism`, `business`, `visiting_family_or_friends`, `cultural`, `sports`, `official_visit`, `medical`, `short_study`, `transit`. Representative only; the authoritative purpose catalog is the scope key EntryRules matches on.

**Passport type** — `ordinary`, `official`, `diplomatic`, `service`, `emergency_travel_document`. Needed because rule sets are scoped by passport type.

**Nationality (ISO 3166-1 alpha-2 subset used by the Bristol office)** — e.g. `IN`, `NG`, `CN`, `PK`, `TR`, `ZA`, `PH`, `UA`, `GH`, `BR`. Needed to resolve the rule set; the visa-required/visa-exempt status of a nationality is a matter for EntryRules' scope (Regulation (EU) 2018/1806 Annexes I–II), not a TripCase eligibility test.

**Residence country** — `GB` for this office. Needed because rule sets are scoped by residence country and the consulate's jurisdiction follows UK residence.

**Case state** — `draft`, `open`, `ready_to_submit`, `submitted`, `action_required`, `closed`, `withdrawn`.

**Applicability outcome** — `applies`, `not_applicable`, `conditional`, `manual_review`.

**Itinerary finding** — `satisfied_by_itinerary`, `action_required`, `insufficient_data`, with finding codes including `passport_validity_shortfall`, `passport_age_exceeded`, `stay_exceeds_max_days`, `insurance_below_threshold`, `insurance_period_shortfall`, `lodging_outside_window`, `lodgement_window_late`, `lodgement_window_early`.

**Readiness** — `ready_to_submit`, `not_ready`.

**Reopen reason** — `further_documents_requested`, `departure_date_changed`, `upstream_rule_version_changed`, `upstream_rule_version_withdrawn`.

**Consulate status label (public label → office vocabulary)** — `submitted_accepted` → `accepted`; `further_documents_requested` → `further_documents_requested`; `departure_date_changed` → `departure_date_changed`; anything else → `other` with the raw label preserved.

**Requirement categories and requirement codes** are *not* TripCase reference data: they arrive with the pinned rule lines (EntryRules' `RequirementLine.category` / `requirement_code`) and are echoed verbatim into the comparison and the checklist, so the two members cannot drift. Likewise `document_type_code` belongs to DocumentVault and is not duplicated here.

**Illustrative fresh case (for Draft's choice, not an opening record):** nationality `IN`, ordinary passport, purpose `tourism`, UK residence permit held, departure 2026-09-12, return 2026-09-26 (15 days inclusive), lodged 2026-07-20 — 54 days before departure, inside the six-month/15-day lodging window (Visa Code Art. 14(1)) and well inside 90/180.

## 7. Response Examples

**Verified source shapes: none available.** TripCase is an internal office system with no published API specification, and neither is any other VisaOffice member; the regulator and consulate publish rules, not response envelopes. Accordingly no source response JSON is reproduced, and no pagination, error-envelope or nullable-field shape is asserted as a vendor fact — those are left to Draft.

What *is* fixed and must be preserved is the **admitted peer contract** on the one consequential handoff, because DocumentVault's `record_requirement_checklist` already declares the fields it accepts. TripCase's checklist read must therefore supply, per line: `line_no`, `requirement_code`, `label`, `category`, `obligation`, `applies_to`, `accepted_evidence`, `thresholds` — plus the header fields `application_reference`, `traveler_display_name`, `destination_country`, `nationality`, `passport_type`, `travel_purpose`, `rule_set_code`, `rule_version`, `intended_departure_date`, `intended_return_date`, `checklist_issued_at`. DocumentVault's `get_evidence_status(application_reference, checklist_version)` is the read TripCase mirrors, so TripCase's evidence-status recording must be keyed by that same `checklist_version`.

Illustrative local shape (TripCase's own design, **not** vendor-verified — shown only to show how the peer fields line up):

```json
{
  "application_reference": "VISA-BRS-2026-0001",
  "checklist_version": 1,
  "rule_set_code": "PT-IN-ORD-TOURISM-GB",
  "rule_version": 3,
  "content_sha256": "…",
  "intended_departure_date": "2026-09-12",
  "intended_return_date": "2026-09-26",
  "lines": [
    {"line_no": 1, "requirement_code": "TRAVEL_DOCUMENT_VALIDITY", "category": "travel_document",
     "obligation": "mandatory", "applies_to": {"nationality": ["*"]},
     "accepted_evidence": ["passport_bio_page"], "thresholds": {"months_after_departure": 3, "max_issue_age_years": 10},
     "applicability": "applies"}
  ]
}
```

The remaining record, list, comparison, readiness, submission-status and error envelopes are Draft's to design from Entities and State & Rules.