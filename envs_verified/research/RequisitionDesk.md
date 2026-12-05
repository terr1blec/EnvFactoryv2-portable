## 1. Direction

**RequisitionDesk** — the agency recruiter's requisition-of-record desk for HiringOffice (Boise, Idaho), filling the gap for the vacancy-intake side of the supplied HiringOffice ecosystem: versioned job requirements, employer account contacts, pay range, shift, application window, board release, and open/hold/closed/filled status that every other member cites by `REQ-26-0142`.

## 2. Overview

One operator: the employer-account recruiter at HiringOffice, signed in to RequisitionDesk only. Two connected workflows are in scope. **(a) Vacancy intake and promotion**: the recruiter captures the Cedar Bench Kitchen vacancy, cuts requisition version 1 (evening shift 15:00–23:00 America/Boise, USD 21.00–24.00 per hour, food-handler certification, 24 months line-cook experience, Boise ID, applications close 2026-08-03, target start 2026-08-17), confirms the employer announcement wording matches that version, and releases the public-safe terms to the candidate-facing board. **(b) Maintenance and fill**: the recruiter amends terms as a new version (never overwriting a released version), re-releases, holds, closes, records the accepted-offer/placement outcome as "filled pending start", confirms the start, and reopens the requisition when PlacementDesk reports the offer withdrawn.

**Source basis and limitation.** No vendor ATS product is assigned to this member and no public requisition API was targeted, so **no vendor endpoint is reproduced here**. The external facts used are the public job-posting interchange contract: **schema.org `JobPosting`** (property names, `MonetaryAmount`/`QuantitativeValue`, `employmentType` enumeration) and **Google Search Central's "Job posting structured data"** documentation (required vs. recommended properties, the `identifier`/`PropertyValue` used to update or expire a posting, `validThrough` as the posting's end). The agency-side analogue is **HR Open Standards Recruiting ("Position Opening")**, which carries the same facts in interchange form; I have not verified its exact element names and do not assert them. Everything else — requisition statuses, version numbering, release snapshots, fill notices, tool names, and JSON envelopes — is a **simulator adaptation** for Draft to finalise.

**Exclusions.** RequisitionDesk does not hold candidate profiles, resumes, preferences, applications or their status labels (OpeningBoard), screening decisions or conversation notes (ApplicationDesk), interview appointments or panel votes (InterviewDesk), offer terms, acceptance or placements (PlacementDesk), employee records or onboarding tasks (StaffRecords), or announcement text/publication windows (AnnouncementBoard). It reads/records those as opaque peer references and public-safe term snapshots only.

## 3. Entities

### EmployerAccount
The agency's employer client record; owner of the requisition relationship. Fields: `employer_reference` (agency-assigned), `name` ("Cedar Bench Kitchen"), `sector` (e.g., restaurant/food service), `location` (city Boise, region ID, country US), `account_status` (active/inactive), `primary_contact_reference`. Cedar Bench Kitchen is the only employer needed for the core workflow; additional employers exist only as prerequisite data for `list_employers`.

### EmployerContact
Named people at the employer the recruiter corresponds with. Fields: `contact_reference`, `employer_reference`, `role` (closed vocabulary, see Reference Data), `name`, `email`, `phone`, `active`, `superseded_at`/`superseded_by` when replaced. Roles the ecosystem implies: a hiring manager (panel/decision), an HR/onboarding contact (StaffRecords side), a hiring-communications contact (announcement side). Contact names/emails are **fixtures for Draft**; only the roles are implied by the brief. Contacts are records the recruiter acts on — they never call the desk. Contact details are internal: they must not appear in the public-safe terms handed to OpeningBoard.

### Requisition
The anchor record every member cites. Fields: `requisition_reference` (format `REQ-YY-NNNN`, e.g. `REQ-26-0142`; assigned once at draft creation and immutable — peers store it rather than assuming a shared ID), `employer_reference`, `current_version` (integer), `status` (draft / open / on_hold / closed / filled_pending_start / filled), `status_changed_at`, `created_at`, `updated_at`, `latest_release_reference`, `latest_fill_reference`, `accepting_applications` (derived, see State & Rules). Status belongs to the requisition; terms belong to versions.

### RequisitionVersion
Immutable snapshot of the job terms. Identity is the pair **`requisition_reference` + `version`** (integer, starting at 1); this pair is what PlacementDesk cites when issuing an offer "from the requisition version". Fields:
- `version`, `created_at`, `created_by`, `change_reason` (required for every version after 1), `supersedes_version`
- `job_title` (e.g. "Evening Line Cook" — fixture wording)
- `work_location`: `city` "Boise", `region` "ID", `country` "US", optional `street_address`
- `shift`: `start_local` "15:00", `end_local` "23:00", `days` (e.g. Mon–Sun or an explicit day set), `timezone` "America/Boise", `overnight` (derived: true when `end_local` ≤ `start_local`)
- `pay_range`: `currency` "USD" (fixed by shared facts), `unit` (HOUR | YEAR — shared facts: hourly unless the requisition states an annual salary), `min`, `max` (decimals, same unit; 21.00 / 24.00 here)
- `requirements`: ordered list of `{type, code, label, stage, minimum_months?}` — here `{type: "certification", code: "FOOD_HANDLER", stage: "pre_start"}` and `{type: "minimum_experience", minimum_months: 24, stage: "at_application"}`
- `application_close_date` (local date, 2026-08-03), `target_start_date` (local date, 2026-08-17), optional `openings_count` (1)
- `employment_type` (schema.org enumeration value; the brief fixes only the shift, so the exact value is a **fixture decision**)
- `internal_notes` (never public), `public_terms` (the projected public-safe subset, below)

### BoardRelease
The record of what the desk handed the candidate-facing board. Fields: `release_reference`, `requisition_reference`, `released_version`, `released_at`, `public_terms`, `announcement_reference`, `announcement_check` (`checked_version`, `checked_at`, `matched`, `mismatched_fields[]`), `status` (current | superseded | withdrawn), `superseded_by`. Only the **latest** release is what the board shows; an amendment makes the latest release stale (`release_current = false`) until re-release. Release is not publishing: OpeningBoard owns publication and mapping; RequisitionDesk owns the terms it hands over.

`public_terms` fields (public-safe projection of a version): `requisition_reference`, `version`, `employer_name`, `job_title`, `work_location` (city/region/country only), `shift`, `pay_range`, `requirements` (labels + stage, no internal codes beyond the public label), `employment_type`, `application_close_date`, `target_start_date`, `date_posted` (= release date), `announcement_reference`. Excluded: `internal_notes`, employer contact email/phone, recruiter/screening criteria, agency identifiers beyond the requisition reference.

### FillNotice
The recruiter's record that this requisition was filled, built from the peer placement facts. Fields: `fill_reference`, `requisition_reference`, `requisition_version_used` (the version the offer was issued against), `offer_reference` (e.g. `OFF-2071`), `placement_reference` (e.g. `PLC-903`), `candidate_reference`, `application_reference` (e.g. `APP-3107`), `start_date` (2026-08-17), `pay_rate` + `pay_unit` + `currency` (22.50 HOUR USD), `shift`, `recorded_at`, `status` (recorded | withdrawn), `withdrawn_on`, `withdrawal_reference`, `employee_reference` (from StaffRecords, e.g. `EMP-4416`, recorded at start confirmation). Peer references are opaque: the desk cannot verify that they exist, only that they are internally consistent and not duplicated.

### FillWithdrawal
The peer notice that the accepted offer/placement no longer stands, plus the desk's reopen decision. Fields: `withdrawal_reference`, `fill_reference`, `placement_reference`, `offer_reference`, `reason` (closed vocabulary), `withdrawn_on` (local date), `received_at`, `reopened_requisition_to` ("open"), `close_date_extended_to` (when the old window had passed and a new version was required).

### RequisitionEvent
Append-only audit log: `event_reference`, `requisition_reference`, `version?`, `event_type` (drafted, version_created, opened, released, held, closed, fill_recorded, fill_withdrawn, reopened, start_confirmed, draft_discarded, contact_saved), `at` (UTC instant, displayed America/Boise), `actor`, `reason`, `changed_fields`, `peer_reference?`.

## 4. Tools

Capabilities below are workflow requirements; names/signatures/envelopes are Draft's. 18 operations, discovery + lifecycle + correction/readback.

**Discovery and reference**
- **Resolve employer accounts and their contacts** — `list_employers` (filter by name, sector, account status) and `get_employer` (one employer with its active contacts and their roles). Needed before intake (which employer, which hiring manager/HR contact is named on the requisition) and before the announcement check (who owns the announcement).
- **Read the desk's closed vocabularies and prerequisites** — `get_reference_data`: requisition statuses, close reasons, fill-withdrawal reasons, contact roles, pay units, employment types, requirement types/stages, certification codes. Needed so `amend_requisition`, `close_requisition`, `record_placement_withdrawal` and requirement capture take valid codes.
- **Find requisitions** — `list_requisitions` (employer, status, released/not released, close-date window, free-text on title/reference, limit/offset). Used to recover `REQ-26-0142` and to see which requisitions are open.
- **Read one requisition as peers cite it** — `get_requisition(requisition_reference, version?)`. Without `version` returns the current state plus current version, latest release, latest fill notice, announcement check, derived `accepting_applications`/`release_current`, and a compact version history. With `version` returns that immutable snapshot, so a peer holding "REQ-26-0142 v1" resolves exactly what was offered against. This is the single readback every handoff uses.
- **Audit trail** — `list_requisition_events` (requisition, event types, from/to, limit/offset).

**Core lifecycle writes**
- **`create_requisition_draft`** — employer_reference, job_title, work_location, shift, pay_range, requirements[], application_close_date, target_start_date, employment_type, internal_notes. Allocates `REQ-YY-NNNN` and version 1 in status `draft`. Refuses unknown/inactive employer, `pay_min > pay_max`, non-positive amounts, `target_start_date < application_close_date`, malformed local times. A draft is invisible to every other member and to the board; it can exist unfinished.
- **`update_requisition_draft`** — replaces version-1 fields while status is `draft` only; no reason required (nothing was published). Refuses on any non-draft status.
- **`discard_requisition_draft`** — removes a never-released draft from active listings and logs `draft_discarded`; the reference is not reissued. Refuses once the requisition has left `draft`.
- **`open_requisition`** — `draft → open` and `on_hold → open`. Records `opened_at`/`resumed_at` and reason for a resume. Refuses from `closed`, `filled_pending_start`, `filled`. Opening does **not** release terms to the board (see `release_requisition`), so a requisition can be open internally before promotion.
- **`amend_requisition`** — creates version N+1 with a required `change_reason`, superseding N while leaving N readable. Any subset of version fields may change (pay range, shift, requirements, close date, target start, location, title, employment_type). Refuses while `filled_pending_start` or `filled` (an offer was issued against a version; the desk cannot rewrite the terms it is standing behind — the fill must first be withdrawn), and refuses a no-op amendment. Amending a released requisition marks the latest release stale and invalidates the announcement check; the board keeps showing the older version's public terms until re-release.
- **`release_requisition`** — promotes the current version to the candidate-facing board. Inputs: requisition_reference, `announcement_reference`, `announcement_checked_version`, and the announcement wording the recruiter read (job title, shift start/end, pay min/max). Effects: compares those values with the current version, stores an `announcement_check` (matched / mismatched_fields), creates a `BoardRelease` with the public-safe terms and `date_posted`, supersedes the previous release, returns the public_terms payload the board maps. Refuses when the requisition is `draft`, `closed`, `filled_pending_start` or `filled`; when `announcement_checked_version` is not the current version (a stale check); when the announcement wording mismatches the current version (the recruiter must have the employer correct the announcement first — the desk cannot edit announcement text); and it is idempotent for an already-current release of the same version.
- **`hold_requisition`** — `open → on_hold` with a required reason and `hold_from` date; the board shows the opening but not accepting applications. Refuses on any other status; warns (does not silently shift dates) when the hold spans `application_close_date`.
- **`close_requisition`** — `open | on_hold → closed` with `close_reason` from the closed vocabulary and optional `closed_on`. Refuses from `draft`, `filled_pending_start`, `filled`; refuses a second close.
- **`record_fill`** — `open | on_hold | closed → filled_pending_start`. Inputs: placement_reference, offer_reference, candidate_reference, application_reference, `requisition_version_used`, start_date, pay_rate/pay_unit/currency, shift. Effects: creates a FillNotice, sets status, logs the event, returns the requisition with the fill notice and a `term_checks` block (`pay_within_range`, `shift_matches_version`, `version_is_current`). Refuses on `draft`; refuses a second active fill notice; refuses an unknown `requisition_version_used`; refuses `pay_rate` outside the current version's pay range in the same unit (the desk owns the range — PlacementDesk must correct the offer or the recruiter must amend); refuses a start_date earlier than the requisition's open/release date. `term_checks` mismatches on shift/version are recorded and returned, not silently normalised.
- **`record_placement_withdrawal`** — `filled_pending_start → open`. Inputs: fill_reference or placement_reference, offer_reference, `reason` from the closed vocabulary, `withdrawn_on`, `notice_reference`, optional `new_application_close_date`. Effects: marks the FillNotice `withdrawn` (never deletes it), records the withdrawal, reopens the requisition with a reopen event and `reopened_at`, leaves the existing BoardRelease current when the released version and its close date are still in the future. Refuses when there is no active fill notice; refuses a withdrawal date before the fill date; refuses when `withdrawn_on`/today is past `application_close_date` unless `new_application_close_date` is supplied — in that case it creates a new version (extended window), which then requires a fresh announcement check and re-release.
- **`confirm_start`** — `filled_pending_start → filled`. Inputs: employee_reference, `started_on`. Effects: stores the employee reference on the FillNotice, sets status `filled`, logs the event. Refuses on any other status; refuses `started_on` later than the desk's current local date (a start cannot be confirmed before it happens); refuses an employee_reference already used on another active fill.
- **`save_employer_contact`** — creates or supersedes an employer contact (role, name, email, phone). Superseding keeps the prior values readable and is the correction path for a wrong contact. Refuses an unknown employer or a role outside the vocabulary.

**Not included**: any candidate/application/interview/offer/employee/announcement authoring operation, a broad CRUD matrix over versions, or thin getters for employer addresses and individual events.

## 5. State & Rules

**Status machine (simulator choice).** `draft → open ⇄ on_hold`; `open | on_hold | closed → filled_pending_start`; `filled_pending_start → filled` or `→ open` (withdrawal); `open | on_hold → closed`. `filled` and `closed` are terminal for normal flow; a `closed` requisition can still receive a fill notice from an earlier interview round. `draft` can be discarded. Every transition appends a RequisitionEvent; no transition deletes history.

**Version rules.** Version 1 is created with the draft; every later version is an immutable, reasoned snapshot. Only `requisition_reference + version` identifies the terms a peer offered against; the desk must never mutate a version in place, including a version already released. Amendments are blocked while a fill notice is active (`filled_pending_start`/`filled`) because the desk cannot retroactively change terms it already handed to PlacementDesk. A wrong value in a released version is corrected by `amend_requisition` + `release_requisition` (the board then shows the new version), never by editing.

**Release and announcement alignment.** The board shows exactly one release: the latest. A release is valid only while `released_version == current_version`; otherwise the desk reports `release_current: false` and `accepting_applications: false`. The announcement check is bound to the version it verified; amending the requisition makes it stale and blocks re-release until the recruiter re-reads the (corrected) announcement and supplies a check against the current version. A mismatched announcement blocks promotion — the recruiter asks the employer to correct it; RequisitionDesk does not edit announcement text and cannot override the mismatch.

**Application window (temporal).** `application_close_date` and `target_start_date` are local dates in America/Boise (MDT, UTC-6 on 2026-07-20). `accepting_applications = (status == "open") and (current_local_date <= application_close_date) and release_current`. Passing the close date does not change status by itself; the desk surfaces the ended window and the recruiter closes or extends it. `target_start_date` must be on or after `application_close_date` in every version. A hold does not shift the close date.

**Shift and pay.** Shift times are wall-clock local times in `America/Boise`; `end_local <= start_local` means the shift crosses midnight and `overnight` is true (15:00–23:00 is not). Pay is `{currency: USD, unit: HOUR|YEAR, min, max}` with `min <= max`; hourly and annual amounts are never converted or compared to each other (no exchange or FTE conversion is invented). Reference data for pay units follows schema.org `QuantitativeValue.unitText` / Google's recommended unit values (`HOUR`, `DAY`, `WEEK`, `MONTH`, `YEAR`), restricted here to the two the agency uses.

**Fill and reopen.** A fill notice requires the accepted-offer evidence (offer reference, placement reference, candidate reference, application reference) plus the version the offer was issued against. Only one active fill notice per requisition. Withdrawal is the only way out of `filled_pending_start` other than confirming the start; withdrawal never erases the notice — it marks it withdrawn with reason and date and reopens the requisition. `recorded_in_error` is the correction path for a fill recorded against the wrong placement/offer reference: withdraw with that reason, then record the correct fill. If the application window has already closed, reopening requires a new version with an extended close date, which in turn requires a fresh announcement check and re-release.

**Start confirmation.** A start is confirmed only with an employee reference from StaffRecords and only on or after the recorded start date. Confirming a future start (e.g. 2026-08-17 while the desk's clock is 2026-07-20) is refused; no clock skew or early-processing tolerance exists. A start-date change arriving from PlacementDesk is recorded as a corrected fill, not a silent edit of the notice.

**Corrections summary.** Wrong draft field → `update_requisition_draft`; wrong released term → new version + re-release; wrong announcement link/wording → corrected by the employer, re-checked, then re-release; wrong employer contact → `save_employer_contact` supersede; wrong fill reference → withdraw (`recorded_in_error`) then re-record; unsent draft → `discard_requisition_draft`. Caller-supplied peer references are assertions the desk stores but cannot verify; the desk validates internal consistency (known version, pay within range, no duplicate placement reference) and refuses contradictions with its own records.

**Opening facts (fixed).** At 2026-07-20T14:00:00Z the desk holds `REQ-26-0142` for Cedar Bench Kitchen in status `open`, version 1 with the terms listed in §3, released to the board with a current release, applications closing 2026-08-03, target start 2026-08-17; the announcement "Evening line cooks wanted" is published on AnnouncementBoard. No fill notice, withdrawal, placement or employee record exists at open, and OpeningBoard's `APP-3107` / InterviewDesk's `SHORT-118` / PlacementDesk's `OFF-2071` / `PLC-903` / StaffRecords' `EMP-4416` are created later through their own workflows — they must not be pre-seeded here. The announcement reference value is a **local fixture** for Draft to choose (the brief names only the announcement title).

## 6. Reference Data

| Catalogue | Representative entries | Used by |
|---|---|---|
| `requisition_status` (local) | draft, open, on_hold, closed, filled_pending_start, filled | every lifecycle write and `get_requisition` |
| `close_reason` (local) | application_window_closed, employer_withdrew, filled_elsewhere, duplicate, cancelled_by_agency | `close_requisition` |
| `fill_withdrawal_reason` (local) | offer_withdrawn_by_employer, candidate_withdrew_acceptance, terms_no_longer_match, recorded_in_error | `record_placement_withdrawal` |
| `pay_unit` (schema.org/Google `unitText`) | HOUR, YEAR | `create_requisition_draft`, `amend_requisition`, `record_fill` |
| `employment_type` (schema.org closed set) | FULL_TIME, PART_TIME, CONTRACTOR, TEMPORARY, INTERN, VOLUNTEER, PER_DIEM, OTHER | requisition version; public terms |
| `requirement_type` (local) | certification, minimum_experience, education, language, physical | requirement list on a version |
| `requirement_stage` (local, aligned with brief) | at_application, pre_start | food-handler certification is `pre_start` (PlacementDesk carries it as a pre-start condition); experience is `at_application` |
| `certification_code` (local) | FOOD_HANDLER | version requirements; public requirement labels |
| `contact_role` (local) | account_owner, hiring_manager, hr_onboarding, hiring_communications | `save_employer_contact`, `get_employer` |

Prerequisite data: one employer (Cedar Bench Kitchen, Boise ID) with at least a hiring-manager and an HR/onboarding contact; the announcement reference as read-only evidence; the America/Boise zone. Currency `USD` is fixed by shared facts and is not a lookup table. Certification issuers (e.g. the local health district behind a food-handler card) are **not verified** here and are not needed to model the requirement — the requisition records the employer's requirement and its stage, not the issuer's API.

## 7. Response Examples

**Verified source shape (schema.org `JobPosting`, JSON-LD; property names per schema.org and Google Search Central "Job posting structured data").** This is the interchange shape the requisition's public-safe terms map onto; it is not a RequisitionDesk response.

```json
{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "identifier": { "@type": "PropertyValue", "name": "Cedar Bench Kitchen", "value": "REQ-26-0142" },
  "title": "Evening Line Cook",
  "datePosted": "2026-07-20",
  "validThrough": "2026-08-03",
  "hiringOrganization": { "@type": "Organization", "name": "Cedar Bench Kitchen" },
  "jobLocation": {
    "@type": "Place",
    "address": { "@type": "PostalAddress", "addressLocality": "Boise", "addressRegion": "ID", "addressCountry": "US" }
  },
  "baseSalary": {
    "@type": "MonetaryAmount",
    "currency": "USD",
    "value": { "@type": "QuantitativeValue", "minValue": 21.00, "maxValue": 24.00, "unitText": "HOUR" }
  },
  "jobStartDate": "2026-08-17",
  "experienceRequirements": { "@type": "OccupationalExperienceRequirements", "monthsOfExperience": 24 },
  "qualifications": "Current food-handler card; two years of line-cook experience",
  "employmentType": ["PART_TIME"]
}
```

Notes on the verified shape: `datePosted` is a Date and `validThrough` the posting's end (Google expires postings whose `validThrough` has passed); `identifier` is the stable posting identity Google uses to update or expire a posting, which is why `REQ-26-0142` is carried rather than replaced; `baseSalary.value` is a `QuantitativeValue` whose `minValue`/`maxValue`/`unitText` carry the range and unit; `employmentType` is a closed enumeration and `PART_TIME` in the example is a **fixture choice** — the brief fixes the shift, not the employment type. `jobStartDate` is a Date, and a future value is a legitimate attribute, not a reason to process early.

**Local API shapes.** RequisitionDesk's own request/response JSON, list pagination, error envelope, status/version objects, release payload and fill/withdrawal notices are **unverified simulator designs** and are left entirely to Draft. What they must carry is fixed above: the requisition reference as the immutable anchor, `requisition_reference + version` as the term identity, the public-safe term projection handed to OpeningBoard, the announcement check bound to a version, the fill notice with its peer placement/offer references, the withdrawn-but-readable fill notice, and the derived `accepting_applications` / `release_current` flags.

**Unresolved for Draft**: the announcement reference value and employer contact names; whether the opening fixture records an announcement check for version 1 or requires the recruiter to record it before re-release; the exact `employment_type`; requisition numbering beyond `REQ-26-0142`; whether hold/resume needs its own event vocabulary entries. None of these changes the rules above.