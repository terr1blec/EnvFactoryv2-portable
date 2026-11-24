## 1. Direction

**ApplicationDesk** — the HiringOffice recruiter's application-screening case desk for the Cedar Bench Kitchen evening line-cook requisition in Boise, Idaho. It fills the gap between the candidate's own submission (OpeningBoard) and the employer panel's appointment (InterviewDesk): nothing in the catalogue yet holds the *screening judgement* — the per-requirement comparison of a submitted resume and preference version against one requisition version, the dated conversation record behind it, and the single selected shortlist that is the only thing the panel is allowed to receive.

## 2. Overview

One signed-in operator, the agency recruiter / screening coordinator, works a queue of submitted applications. Two connected workflows: (a) **screen and select** — record the OpeningBoard application reference with the exact resume, preference and requisition versions it is screened against, file per-requirement assessments plus dated conversation notes, record a screening result, then issue and release one shortlist reference to the employer panel; (b) **re-screen and correct** — accept a later preference version or a later requisition version, mark the standing screening stale, append a superseding decision rather than rewriting the first, and either re-release or withdraw the shortlist (the 2026-07-30 day-shifts-only change is the worked case that later voids the offer in PlacementDesk).

**Source basis and limitation.** There is no public API specification for a "screening desk"; this member is an ecosystem-supplied role with a business contract (HiringOffice brief, fixed references REQ-26-0142, APP-3107, SHORT-118, OFF-2071, PLC-903, EMP-4416). Its record and operation semantics are therefore **adaptations** grounded in two documented applicant-tracking contracts: the **Greenhouse Harvest API v1** (Applications, Applications › Reject, Applications › Move, Job Stages, Scorecards, Rejection Reasons, pagination conventions) and the **Lever API** (Opportunities, opportunity notes, `stageChanges` history, archive-with-reason). Where this report says "documented", it means those references as described in their published developer documentation; where it says "local choice", no vendor contract applies.

**Scope/exclusions.** In scope: application case intake, screening decisions and their versions, dated conversation notes, shortlist issuance/handoff/withdrawal, decline and case closure, status-label emission, audit. Out of scope by the supplied contract: requisition terms (RequisitionDesk), the candidate's own materials and preferences (OpeningBoard), interview appointment and panel decision (InterviewDesk), offers/placements (PlacementDesk), employee records (StaffRecords), announcement text (AnnouncementBoard). This desk never edits an upstream snapshot and never issues an offer.

## 3. Entities

**ApplicationCase** — one application, one case. Identity anchor is `application_reference` (`APP-3107`), which is also the key OpeningBoard and PlacementDesk cite. Fields: `application_reference` (unique; a second case for the same reference is refused), `candidate_reference`, `opening_reference` (board-side, e.g. `OPN-2210`), `requisition_reference` (`REQ-26-0142`), `requisition_version_screened` (integer, e.g. `1`), `submitted_at` (instant), `submitted_resume_version`, `submitted_preference_version` (integers, as submitted), `case_status` (local catalog: `intake`, `screening`, `shortlisted`, `released_to_panel`, `declined`, `closed`; Draft may renormalise), `current_screening_decision_reference`, `live_shortlist_reference`, `closed_reason_code`, `closed_at`, `created_at`, `updated_at`. Sourced analog: Greenhouse `application` with `candidate_id`, `job_id`, `status`, `current_stage`, `applied_at` (Harvest API v1, Applications).

**RequisitionSnapshot** — the desk's read-only copy of one immutable RequisitionDesk version; the comparison basis and never edited here. Fields: `requisition_reference`, `version`, `job_title`, `work_location` (Boise, ID), `shift` (`15:00–23:00` evening), `pay_min_hourly` / `pay_max_hourly` (USD/hour, `21.00`/`24.00`), `requirements` (structured: requirement code + required value, e.g. `FOOD_HANDLER_CERT` required, `LINE_COOK_EXPERIENCE_YEARS` ≥ 2), `application_close_date` (`2026-08-03`), `target_start_date` (`2026-08-17`), `employment_type`, `public_terms`, `received_at`. RequisitionDesk owns it; this desk records new versions only through a peer-update capability.

**CandidateSnapshot** — `candidate_reference`, `full_name` (Maya Chen), `email`, `phone`, `location`, `current_resume_version`, `current_preference_version`. Read-only copy; the board remains authoritative.

**ResumeSnapshot** — immutable `version`, `content` (basics, work history, skills, certificates incl. food-handler card with issue/expiry, education), `created_at`, `change_reason`. Cited by number only; a resume published after submission does not silently change a submitted case.

**PreferenceSnapshot** — immutable `version`, `desired_shift`, `max_commute_minutes`, `min_hourly_rate` (USD/hour), `contact_method`, `created_at`, `change_reason`. Explicit-key values (`OpeningBoard` sketch). This desk keeps a snapshot with the version number; it must not overwrite or re-author the candidate's preference record.

**ScreeningDecision** — append-only, versioned per case. Fields: `screening_reference`, `application_reference`, `decision_version`, `decision_code` (local catalog: `meets_requirements`, `partially_meets`, `does_not_meet`), `requisition_version_screened`, `preference_version_screened`, `resume_version_reviewed`, `assessments` (list of **RequirementAssessment**), `stated_pay_minimum_hourly` (copied from the cited preference version), `shift_match` (`match` / `mismatch` / `not_stated`), `pay_match` (`within_range` / `below_range_min` / `above_range_max` / `not_stated`), `screening_note`, `decided_at` (instant), `decided_by`, `supersedes_decision_reference`, `superseded_by`, `currency_basis` (`USD/hour`). Sourced analog: Greenhouse **scorecard** structure — an `overall_recommendation` plus per-attribute `{name, rating, note}` entries (Harvest API v1, Scorecards) — adapted to recruiter screening rather than interviewer feedback.

**RequirementAssessment** — `requirement_code`, `required_value`, `assessed_value`, `assessment` (`met` / `not_met` / `unverified`), `evidence_source` (`resume_version` / `candidate_stated_preference` / `conversation_note`), `evidence_reference`, `note`. `unverified` is a first-class outcome (e.g. a certification claimed without a card number or expiry).

**ConversationNote** — dated, versioned, keyed by `candidate_reference` with an optional `application_reference`, so a pre-application call note (the `2026-07-15` evening-availability conversation) is readable before any case exists. Fields: `note_reference`, `candidate_reference`, `application_reference` (nullable), `occurred_on` (local date, e.g. `2026-07-15`), `occurred_at` (instant, nullable if only a date is known), `channel` (local catalog: `phone_call`, `video_call`, `email`, `text_message`, `in_person`), `author`, `body`, `visibility` (`recruiter_private` / `shareable_with_panel`), `version`, `supersedes_note_reference`, `note_state` (`filed` / `void`), `void_reason`, `recorded_at`. Sourced analog: Lever opportunity notes attached to an opportunity with author, body and creation time (Lever API, Notes).

**ShortlistHandoff** — the only outbound artifact to the employer panel. Fields: `shortlist_reference` (`SHORT-118`), `application_reference`, `requisition_reference`, `requisition_version`, `screening_reference` + `decision_version`, `candidate_reference`, `candidate_contact` (name + one contact value per the candidate's stated `contact_method`), `included_note_references` (only notes the recruiter explicitly marked `shareable_with_panel`), `panel_note`, `status` (`issued` / `released` / `withdrawn`), `issued_at`, `released_at`, `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, `superseded_by`. **Deliberately absent** from the payload: full preference history, screening note internals the recruiter did not share, other candidates, internal identifiers beyond shortlist + application + requisition references.

**StatusNoticeOut** — public-safe label emission keyed by `application_reference`, consumed by OpeningBoard's `ingest_status_notice`. Fields: `notice_reference`, `application_reference`, `status_label` (must be in the board's closed label set: `submitted`, `screening`, `interview scheduled`, `offer extended`, `hired`, `closed`), `public_reason` (nullable; e.g. `offer withdrawn`), `emitted_at`, `applied_source` (`ApplicationDesk`). No offer terms, panel notes or internal references.

**CaseEvent** — append-only audit: `event_reference`, `application_reference`, `event_type`, `at` (UTC instant), `local_time` (America/Boise), `actor`, `reason_code`, `changed_fields`, `peer_reference`. Analog: Lever `stageChanges` retains entered/exited timestamps rather than overwriting a stage (Lever API, Opportunities).

## 4. Tools

Capabilities the desk needs; local names, signatures, defaults and envelopes are Draft's.

**Reference and discovery**
- Read the closed vocabularies (decision codes, decline/close reason codes, requirement codes, note channels, note visibility, case statuses, status labels) before any write — needed because `decision_code`, `reason_code` and `status_label` are closed sets.
- List cases by requisition reference, case status, screening currency (`current` / `stale`), candidate name or submitted-date window, with paging. Needs `REQ-26-0142` as the routine filter and must expose which cases await screening or re-screening.
- Read one case in full: header with cited versions, every screening decision version (current, superseded) with assessments, all notes in every state, the shortlist and its release/withdrawal, and emitted status notices. This is the readback peers use when they hold only `APP-3107` or `SHORT-118`.

**Intake**
- Open a case from the OpeningBoard submission, recording `application_reference`, `candidate_reference`, `opening_reference`, `requisition_reference`, the requisition version to screen against, `submitted_resume_version`, `submitted_preference_version` and `submitted_at`. Preconditions: the referenced requisition version snapshot exists locally; the application reference is not already open as a case; the cited resume/preference versions exist for that candidate. Refusals: duplicate application reference; unknown requisition version; cited version numbers not present in the snapshots.
- Record an upstream version update: a new RequisitionDesk requisition version (with its full public-safe terms) or a new OpeningBoard preference version for a candidate. Effect: the snapshot is appended and every case whose current screening cites the older version is flagged `screening_stale`; **no** existing decision value is changed. Leverage: this is the desk's equivalent of the source APIs' explicit stage/version transitions, not a silent edit.

**Screening**
- Save / discard a screening draft: an unsent working judgement, invisible to the panel and to the board, so a half-checked comparison never has to be published wrong.
- Record a screening decision against a draft or directly: writes the decision version with per-requirement assessments and the cited `requisition_version_screened`, `preference_version_screened`, `resume_version_reviewed`. Preconditions: those three versions exist for this case; a decision is issued at most once per (case, version triple) unless it supersedes an earlier one. Effects: case moves to `screening`; a `meets_requirements` decision becomes shortlist-eligible; `partially_meets` / `does_not_meet` make shortlisting ineligible without an explicit override note.
- Supersede a screening decision: appends `decision_version + 1` with a reason, marks the prior version superseded and leaves it readable. Used for a re-screen after a version change and for correcting a wrong recorded version or wrong outcome.
- Correct the case header: repair a mis-keyed `candidate_reference`, `application_reference`, `submitted_resume_version` or `submitted_preference_version` (mistaken identity/reference input) by re-recording from the board's values, superseding any decision that relied on the wrong values, and leaving an audit event. It does not delete the case.

**Notes**
- Add a dated conversation note keyed by candidate (and optionally case), with `occurred_on`/`occurred_at`, channel, body and visibility. Refusal: an `occurred_at` later than the current instant (no future-dated notes); a note for a candidate with no account.
- Correct a note: amend body, date or channel as a new version (fixing a mis-dated call), or void a note filed against the wrong candidate; the wrong version stays readable as superseded/void.

**Selection and handoff**
- Shortlist the application: from a current, non-superseded `meets_requirements` decision, allocate the shortlist reference, attach only `shareable_with_panel` notes plus the panel note, and set status `issued`. Refusals: no current decision; decision is stale against the latest known requisition/preference version; a live shortlist already exists for the case.
- Release the shortlist to the panel: the actual handoff write — sets `released_at`, freezes the payload (shortlist reference, application reference, requisition reference and version, candidate contact per stated contact method, included notes) and emits a `screening`/`interview scheduled`-class status notice to the board. Refusal: shortlist withdrawn or screening stale since issuance — the recruiter must re-screen or withdraw first, so the panel never receives a known-stale selection.
- Withdraw a shortlist: reason-coded (`preference_changed`, `requisition_changed`, `screening_corrected`, `candidate_withdrew`, `closed_by_recruiter`) with a note; retains the handoff and its release record for audit and emits a public-safe label.
- Read a shortlist by reference: lets InterviewDesk/PlacementDesk and the recruiter confirm exactly which application and requisition version the panel received.

**Outcomes and closure**
- Decline an application: reason-coded from the closed catalog with an optional note, moving the case to `declined` and emitting a public-safe `closed` label with the reason. Source analog: Greenhouse `POST /v1/applications/{id}/reject` with a `rejection_reason_id` drawn from the rejection-reasons catalog (Harvest API v1).
- Close an application: for candidate withdrawal reported from the board (no interview or offer may follow), or for a downstream notice that the accepted offer no longer stands; reason-coded, retaining screening history.
- Emit a status notice: the public-safe mirror write (label + optional public reason) keyed by application reference.
- List case events: append-only trail for one case or shortlist, so a superseded decision, a withdrawn shortlist or a corrected note is defensible.

## 5. State & Rules

**Identity and uniqueness.** One case per `application_reference`; `application_reference` + `shortlist_reference` are the shared handoff keys (supplied contract — not redesigned here). Internal audit/routing metadata stays outside the handoff payload. The desk cites, and never mutates, `requisition_reference` + version, resume version and preference version; a changed upstream value is a new version, not an edit.

**Case lifecycle.** `intake` → `screening` (draft optional, then a decision version) → `shortlisted` → `released_to_panel`, with terminal-ish branches `declined` (recruiter decision) and `closed` (candidate withdrawal, offer withdrawn, position filled). Each transition writes a `CaseEvent`. A case may be re-screened from any live state, including after release and after an offer exists — the 2026-07-30 preference change must be assessable without destroying the earlier decision. A case is never deleted; declines and voids stay readable (consistent with US employment-record retention expectations, EEOC 29 CFR 1602.14, one year from the record or the personnel action; the supplied contract, not the regulation, defines what this desk must keep readable).

**Currency (staleness) rule.** A screening decision is *current* only while `requisition_version_screened` equals the latest known requisition version **and** `preference_version_screened` equals the latest known preference version for that candidate. Any recorded upstream version bump marks the decision `stale` and, if a shortlist exists, marks it `needs_review`. Release and shortlist-eligibility both refuse on stale input. This is the simulator's adaptation of the source APIs' optimistic-concurrency guard: Greenhouse's move operation requires `from_stage_id` to match the application's current stage, and a mismatched value is refused rather than silently applied (Harvest API v1, Applications › Move). Local choice: which write is refused versus merely flagged.

**Comparison arithmetic (USD/hour, America/Boise).** Pay: candidate `min_hourly_rate` compared with `[pay_min_hourly, pay_max_hourly]`; `22.00` inside `21.00–24.00` ⇒ `within_range`. A candidate floor above `pay_max_hourly` ⇒ `above_range_max` ⇒ pay mismatch. Shift: requisition shift is `15:00–23:00` evening; candidate `desired_shift` `evening` ⇒ match, `day` ⇒ mismatch (the alternate path). Commute: `max_commute_minutes` (30) is candidate-stated only — this desk holds no distance or travel-time data and must record commute as `unverified`/`candidate_stated`, never compute it. Experience: `LINE_COOK_EXPERIENCE_YEARS ≥ 2` assessed from the cited resume version. Certification: `FOOD_HANDLER_CERT` must be evidenced in the cited resume version (card number and/or expiry); claimed-but-unevidenced ⇒ `unverified`, and an unverified certification is carried to the offer as a pre-start condition rather than being assumed met. Source analog for per-criterion structure: Greenhouse scorecard attributes carry `name`, `rating` and `note` with an overall recommendation (Harvest API v1, Scorecards).

**Decision authority.** Only this desk records screening results, notes, shortlists and declines. It cannot record the panel's decision, change interview times, issue offers, or alter the candidate's preference record; a candidate's stated minimum is copied into the decision with its preference version number, and the board's version stays authoritative.

**Handoff minimisation.** Release carries only the shortlist reference, application reference, requisition reference and version, candidate contact details as stated, and explicitly shared notes. Panel-side reads must not expose full preference history or recruiter-private notes (supplied contract; Lever's note-visibility concept is the source analogy, though its exact visibility semantics are vendor-specific and are not reproduced here).

**Re-screening, not rewriting.** A re-screen appends `decision_version + 1` citing the new versions, sets the prior version superseded, and records the concrete change (e.g. `shift_match: match → mismatch`). A preference change must never silently rewrite the original decision; the 2026-07-30 day-only change therefore yields a new `does_not_meet` (availability mismatch) decision with the prior `meets_requirements` still visible, then the shortlist is withdrawn and the case closed with `offer_withdrawn` after PlacementDesk's notice.

**Withdrawal path.** Candidate withdrawal reported from the board: case closes reason-coded, no shortlist release and no further screening is allowed, and the recruiter closes the application rather than letting it stall in `screening`.

**Corrections and replacements.** Covered explicitly: wrong candidate/application reference (case header correction + superseded decisions); wrong resume or preference version cited (supersede decision); wrong decision outcome (supersede with reason); wrong note date (note version correction; future dates refused); note filed against the wrong person (void + refile); shortlist issued from a stale decision (withdraw with `screening_corrected`, re-screen, re-issue); unsent screening draft (discard, never published). Immutable peer evidence (an upstream version, a released shortlist record, an emitted notice) is retired by supersession/withdrawal, never by deletion or by forcing the known-wrong original onward.

**Temporal and scheduling rules.** All instants stored in UTC and displayed in America/Boise (MDT, UTC−6) on Monday 20 July 2026; `initial_time` is `2026-07-20T14:00:00+00:00` = 08:00 local. Agency business hours 08:00–17:00 Mon–Fri shape when a note's `occurred_at` is plausible, but past-dated notes are legitimate — the 2026-07-15 evening-availability call predates the application and predates `initial_time`. No note may be dated after the current instant; no clock skew or future tolerance is assumed. `application_close_date` 2026-08-03 constrains submission, not screening: already-submitted cases may be screened, re-screened, shortlisted or closed after that date. `target_start_date` 2026-08-17 is informational here.

**Refusal inventory.** Unknown application/candidate/shortlist reference; duplicate case; cited version not present; screening without a citable requisition version; shortlist without a current `meets_requirements` decision; release of a stale or withdrawn shortlist; decline without a catalog reason; write on a closed case (except a superseding correction).

## 6. Reference Data

Needed because decision codes, decline reasons, requirement codes and status labels are closed vocabularies, and because the desk must be able to resolve `REQ-26-0142` version 1 and the board-side references it is handed.

| Catalog | Purpose | Representative entries |
|---|---|---|
| Screening decision codes | Outcome of a comparison | `meets_requirements`, `partially_meets`, `does_not_meet` |
| Decline reason codes | Reasoned declines / closures; modelled on the rejection-reason concept (Greenhouse `rejection_reasons` carries `id`, `name`, `type`) | `lacks_required_certification`, `insufficient_experience`, `pay_expectation_above_range`, `availability_mismatch`, `shift_mismatch`, `position_filled`, `candidate_withdrew`, `offer_withdrawn` |
| Requirement codes | Structure assessments against the requisition version | `FOOD_HANDLER_CERT`, `LINE_COOK_EXPERIENCE_YEARS`, `SHIFT_AVAILABILITY`, `PAY_EXPECTATION`, `COMMUTE_MAX_MINUTES`, `WORK_LOCATION` |
| Assessment outcomes | Per-requirement result | `met`, `not_met`, `unverified` |
| Note channels | Conversation record | `phone_call`, `video_call`, `email`, `text_message`, `in_person` |
| Note visibility | Panel exposure control | `recruiter_private`, `shareable_with_panel` |
| Case statuses | Local lifecycle | `intake`, `screening`, `shortlisted`, `released_to_panel`, `declined`, `closed` |
| Status labels (outbound) | Must match OpeningBoard's closed set | `submitted`, `screening`, `interview scheduled`, `offer extended`, `hired`, `closed` |
| Contact methods | Which contact value the handoff may carry | `text`, `email`, `phone` |
| Units | Money/time basis | `USD` per hour for rates; `America/Boise` for local times |

**Prerequisite data (not a fixture database).** RequisitionDesk's `REQ-26-0142` version 1 snapshot (title, evening shift 15:00–23:00, USD 21.00–24.00/hour, food-handler requirement, two years' line-cook experience, Boise location, close 2026-08-03, start 2026-08-17) — this is the *mutable peer-owned* record, arriving via the requisition-version update capability; it is not a static lookup code. OpeningBoard's candidate `Maya Chen` and her published resume and preference versions (evening shift, 30-minute maximum commute, USD 22.00/hour minimum, text contact), plus application `APP-3107`, arrive as intake values, not as seed catalogue entries. The pre-application conversation note dated 2026-07-15 about evening availability is a legitimate opening record (it predates the case). A second submitted application on the same requisition (different candidate) is a **local scenario choice** to make the decline and list paths reachable; it is not fixed by the shared facts. OpeningBoard's published `OPN-2210` and announcement reference are read-only references shown on the case; this desk does not maintain a competing opening catalogue.

## 7. Response Examples

ApplicationDesk's own envelopes are simulator-local and left to Draft. The only source-verified shapes are the two Greenhouse Harvest API v1 objects below, which ground the field meanings used above; they are **not** the local wire contract and must not be copied as ApplicationDesk responses.

Documented application object (Harvest API v1, `GET /v1/applications/{id}`), minimal:

```json
{
  "id": 1234567,
  "candidate_id": 98765,
  "job_id": 4567,
  "status": "active",
  "current_stage": { "id": 1, "name": "Application Review" },
  "applied_at": "2026-07-20T14:05:00.000Z",
  "rejected_at": null,
  "rejection_reason": null,
  "source": { "id": 5, "name": "Agency" }
}
```

Documented rejection-reason object (Harvest API v1, `GET /v1/rejection_reasons`), showing the catalog-plus-type pattern this desk's decline reasons adapt:

```json
{ "id": 12, "name": "Not enough experience", "type": { "id": 1, "name": "We rejected them" } }
```

Documented collection conventions (Harvest API v1): `per_page` (default 100, maximum 500) and `page` query parameters, a `Link` response header carrying `rel="next"`, and an `X-Total-Count` header; failures return an HTTP status with a message body, including `401`/`403` for credential and scope problems, `404` for unknown resources, and `422` for semantically invalid parameters such as an unknown stage or a `from_stage_id` that no longer matches the application's current stage.

**Uncertainties left to Draft (marked, not invented).** (a) The exact Greenhouse application `status` enumeration and whether "move" and "advance" are distinct documented operations — treated here only as the pattern of a guarded stage transition, not as a contract. (b) Lever note `visibility` values and their exact audience semantics; only the concept of a note attached to an opportunity with author and timestamp is relied on. (c) Whether the `closed - offer withdrawn` label reaching OpeningBoard is emitted by this desk or by PlacementDesk: the supplied contract allows either ("ApplicationDesk and PlacementDesk → OpeningBoard"), so this report specifies the notice's *content and key*, not its emitter. (d) No vendor product or version is asserted for ApplicationDesk itself: it is an ecosystem role adapted from the two ATS contracts above plus the HiringOffice brief.

No conflict was found between the supplied brief, the fixed shared references (`REQ-26-0142`, `APP-3107`, `SHORT-118`, `OFF-2071`, `PLC-903`, `EMP-4416`) and the sourced semantics above.