## 1. Direction

**AnnouncementBoard** — the Cedar Bench Kitchen employer-side communications console inside HiringOffice: it publishes or locates an employer announcement, links it to exactly one agency requisition reference, and owns the announcement's publication window and audience, so a recruiter can check the message against the requisition version and a candidate can read the same public text through the linked opening.

The supplied ecosystem member is fixed; no gap/direction discovery was performed. Scope is one signed-in operator: the employer hiring communications operator.

## 2. Overview

The operator authors (or registers as located) an employer announcement such as *"Evening line cooks wanted"*, states its job copy and declared terms, sets the publication window and audience, links it to requisition reference `REQ-26-0142`, publishes it, and afterwards revises, withdraws or replaces it while keeping every earlier version readable. The connected second workflow is the readback: the agency recruiter resolves the announcement reference and gets a per-field comparison of the announcement's stated shift/pay/location/window against the requisition terms cited to this desk, and the candidate-facing board reads only the public-safe text, window, audience and announcement reference.

**Source basis and limitation.** There is no single verified public vendor API for "employer announcement linked to a staffing-agency requisition." The content contract is grounded in the **schema.org `JobPosting` vocabulary** (schema.org release 28.x) as consumed by **Google Search Central's "Job posting structured data" documentation and its job-posting content policies**, which define the public job-posting fields (`title`, `description`, `datePosted`, `validThrough`, `hiringOrganization`, `jobLocation`, `employmentType`, `baseSalary`, `jobStartDate`, `experienceRequirements`, `directApply`) and the requirement that a posting expire and be removed when it is no longer live, and that a staffing agency's posting name the actual hiring organization rather than the agency. Everything else — the requisition link, version numbering, publication window/audience catalogs, alignment readback, and the operator console itself — is a **simulator-local adaptation**, labelled as such below. Google/Search property sets change between releases; re-verify required/recommended lists at build time. No candidate applications, screening, offers, delivery tracking, or requisition editing live here.

## 3. Entities

**Announcement** (record of this desk; ID allocation left to Draft, e.g. an announcement reference such as `ANN-…`).
- `announcement_reference` — this desk's own identifier; it is what the recruiter and OpeningBoard cite (shared contract: the board "shows the announcement reference", so the reference must be stable across revisions).
- `employer_name` — the hiring organization shown to the public (Cedar Bench Kitchen), never the agency; grounded in Google's staffing-agency requirement that `hiringOrganization` be the employer.
- `headline` — short public title ("Evening line cooks wanted"); maps to `JobPosting.title`.
- `body` — public job copy (HTML/text) covering duties, shift, pay wording, requirements and how to apply; maps to `JobPosting.description`.
- **Declared terms** — the announcement's own *stated* facts, kept as typed fields so they can be compared: `job_title`, `shift_text` (e.g. "15:00–23:00, evenings"), `pay_min` / `pay_max` (USD per hour, decimals), `pay_unit` (`HOUR`), `employment_type` (schema.org enum: `FULL_TIME`, `PART_TIME`, `CONTRACTOR`, `TEMPORARY`, `INTERN`, `VOLUNTEER`, `PER_DIEM`, `OTHER`), `location_locality` ("Boise"), `location_region` ("ID"), `location_country` ("US"), `experience_months` (24 for "two years"), `start_date` (`2026-08-17`), `application_instructions`.
- `origin` — `authored_here` or `located_external`.
- `status` — at minimum draft / published / withdrawn / expired / superseded-by-successor; exact catalog to Draft.
- `current_version_number` and the immutable version chain (below).
- `requisition_link` — the single linked requisition reference plus the cited-terms snapshot used at link time (below).

**Announcement version** — an immutable numbered snapshot of headline, body, declared terms, publication window, audience codes and channel codes, with `created_at`, `reason` and `supersedes_version`. Published text is never overwritten (Google requires the live posting to match the job actually on offer; the desk's own rule is that corrections produce a new version).

**Requisition reference (cited upstream record)** — received from RequisitionDesk, read-only here: `requisition_reference` (`REQ-26-0142`), employer name, and the public-safe terms as supplied — job title, shift 15:00–23:00, pay range USD 21.00–24.00 per hour, food-handler certification requirement, two years' line-cook experience, Boise ID location, application close date `2026-08-03`, target start date `2026-08-17`, plus open/closed status and, when supplied, the requisition version label. This desk stores the reference rather than assuming a shared ID (shared contract) and **must never edit, extend or reinterpret these terms**.

**Link record** — announcement ↔ requisition reference, `linked_at`, `cited_requisition_snapshot` (the terms used for comparison), and whether an alignment readback has been taken since the last version.

**Located-announcement evidence** — for `origin = located_external`: external reference/URL, observed text, observed window, observed audience, observer, `observed_at`, and any attachment reference. Recorded as observation, not as an editable original.

**Announcement event** — append-only log: created, updated, linked, relinked, published, revised, withdrawn, expired, located, alignment-checked.

## 4. Tools

Necessary capabilities (names/signatures/envelopes left to Draft; no vendor endpoint is claimed for any of these):

**Discovery / readback**
- `get_reference_data` — audience, channel, status, withdrawal-reason and alignment-result catalogs.
- `list_requisition_references` / `get_requisition_reference` — the cited requisition references available for linking and their public-safe terms. Discovery of a valid link target; read-only.
- `list_announcements` / `get_announcement` — operator view with status, window, audience, link and version pointer.
- `get_public_announcement` — public-safe projection keyed by announcement reference: headline, body, declared public terms, window, audience, status, employer name. This is the read OpeningBoard/recruiter use; it must exclude internal notes, event log and non-public identifiers.
- `list_announcement_versions` / `list_announcement_events` — correction and audit trail.
- `check_announcement_alignment` — computed, non-authoritative comparison of the current published version's declared terms against the cited requisition snapshot, field by field, returning matched / mismatched / unknown per field. It records a readback event; it never changes either side and never "approves" the match — the recruiter draws that conclusion.

**Writes**
- `record_requisition_reference` — record the RequisitionDesk handoff (reference + public-safe terms + status). Refuses a reference that already exists with conflicting terms (requires a new cited snapshot instead of overwriting).
- `create_announcement_draft` / `update_announcement_draft` / `discard_announcement_draft` — draft lifecycle; discard only while never published.
- `link_announcement_to_requisition` — attach exactly one requisition reference, capturing the cited snapshot; relinking supersedes the previous link record and is refused for a withdrawn announcement unless the caller intends a successor.
- `publish_announcement` — publish a draft: assigns/keeps the announcement reference, freezes version 1, sets `starts_at`/`ends_at` (America/Boise, offset-bearing) and audience; refuses when prerequisites below are unmet.
- `revise_announcement` — create version *n+1* with corrected copy/terms/window/audience, superseding but not erasing version *n*; refuses while no published version exists (use `publish_announcement`).
- `record_located_announcement` — register an externally published announcement with its evidence and observed window/audience so it can be linked and read; corrections become new observations.
- `withdraw_announcement` — end publication early at an effective instant with a coded reason; text and versions stay inspectable; a withdrawn announcement cannot be silently republished under the same version.

## 5. State & Rules

**Publish preconditions** (simulator rules mapped onto documented public-posting requirements): employer name present and equal to the linked requisition's employer; headline and body non-empty; declared job title, location and pay wording present; exactly one linked requisition reference; at least one audience code; `starts_at` and `ends_at` present with `ends_at > starts_at`; the linked requisition status is released/open. The mapping is: headline→`title`, body→`description`, `starts_at`→`datePosted`, `ends_at`→`validThrough`, employer→`hiringOrganization`, Boise address→`jobLocation` (schema.org `JobPosting`; Google Search Central, Job posting structured data).

**Expiry is temporal, not a status toggle.** A published announcement becomes `expired` at `ends_at` (evaluated at the instant, in America/Boise); it must not remain readable as live copy afterwards, mirroring Google's requirement that postings be removed once no longer accepting applications. Ending early requires `withdraw_announcement` with a reason, not a silent date edit.

**Staleness and re-alignment.** A version is *stale* when the cited requisition snapshot has been replaced or the alignment readback reports a mismatch on pay, shift, location or window. A stale announcement stays published until the operator revises it or withdraws it — it is never silently rewritten, and no automatic propagation from RequisitionDesk occurs. The recruiter's "asks the employer to correct it before the opening is promoted" is therefore served by `check_announcement_alignment` → `revise_announcement` (or `withdraw_announcement` + successor).

**Corrections and mistaken inputs.** Wrong headline/body/pay/shift/date/audience → `revise_announcement` (new version; old readable). Wrong requisition link (wrong employer, wrong vacancy) → `link_announcement_to_requisition` relink on a draft, or withdraw + successor announcement when the original reference should not be reused (design choice, flagged for Draft). Wrong employer identity in published copy is a version correction, never an in-place edit. An unsent draft has no public projection and no link visible downstream. A `located_external` announcement cannot be edited here at all; a mistaken observation is corrected by a new observation with a reason.

**Time and identity.** All instants are recorded with an explicit offset; the opening instant is `2026-07-20T14:00:00+00:00` = 08:00 MDT. No clock skew, no early processing of a future `starts_at`: a draft whose window starts later is published with a future window and only becomes publicly live at `starts_at`. The announcement reference is stable across revisions; version numbers are this desk's own identity, and any requisition version label is stored only as cited evidence — no rule is built on guessed semantics of a peer version field.

**Boundaries.** This desk cannot alter requisition terms or status, cannot publish for an unreleased requisition, cannot create or decide applications, and does not track per-candidate delivery or readership: audience is a declared segment, not a recipient list.

## 6. Reference Data

- **Audience catalog** (local; schema.org has no audience vocabulary for `JobPosting`, so this is simulator data): `public_job_seeker` (surfaced on the candidate-facing board), `agency_recruiter`, `employer_staff`. Needed by `publish_announcement`/`revise_announcement` and the public projection.
- **Channel catalog** (local): `job_board`, `social_post`, `in_store_poster`, `email`. Records where the announcement was placed; not a delivery system.
- **Status catalog**: `draft`, `published`, `withdrawn`, `expired`, `superseded`.
- **Withdrawal reason codes**: `terms_changed`, `requisition_closed`, `employer_request`, `published_in_error`, `replaced_by_successor`.
- **Alignment result codes**: `matched`, `mismatched`, `unknown` (used per field; `unknown` when no cited snapshot or no comparable field exists — never reported as matched).
- **Employment-type values** come from schema.org's documented enumeration (`FULL_TIME`, `PART_TIME`, `CONTRACTOR`, `TEMPORARY`, `INTERN`, `VOLUNTEER`, `PER_DIEM`, `OTHER`) and should not be extended locally.
- **Opening prerequisite data**: cited requisition reference `REQ-26-0142` (Cedar Bench Kitchen, evening line cook, 15:00–23:00, USD 21.00–24.00/hour, food-handler card, 24 months' experience, Boise ID, close 2026-08-03, start 2026-08-17, open), and one already-published announcement *"Evening line cooks wanted"* linked to it at the opening instant, with its window and audience (fixed by the shared opening facts: "the employer announcement is published" at 2026-07-20 08:00 MDT). Requisition references are mutable peer-owned records that arrive by handoff and may be re-supplied with new terms; seed examples are not a closed eligibility catalog.

## 7. Response Examples

**Verified public shape (schema.org `JobPosting`, as documented by schema.org and Google Search Central).** This is the content contract that informs the announcement's declared fields; it is *not* an AnnouncementBoard wire response:

```json
{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "Evening Line Cook",
  "description": "<p>Evening line cook, 15:00-23:00. USD 21.00-24.00/hour. Food handler card required.</p>",
  "datePosted": "2026-07-20",
  "validThrough": "2026-08-03T23:59:59-06:00",
  "employmentType": "FULL_TIME",
  "hiringOrganization": { "@type": "Organization", "name": "Cedar Bench Kitchen" },
  "jobLocation": {
    "@type": "Place",
    "address": {
      "@type": "PostalAddress",
      "addressLocality": "Boise",
      "addressRegion": "ID",
      "addressCountry": "US"
    }
  },
  "baseSalary": {
    "@type": "MonetaryAmount",
    "currency": "USD",
    "value": { "@type": "QuantitativeValue", "minValue": 21.0, "maxValue": 24.0, "unitText": "HOUR" }
  },
  "jobStartDate": "2026-08-17",
  "experienceRequirements": { "@type": "OccupationalExperienceRequirements", "monthsOfExperience": 24 },
  "workHours": "15:00-23:00 evenings",
  "directApply": true
}
```

Consequential details to preserve: `datePosted` is a Date while `validThrough` is a DateTime with offset; `baseSalary.value` is either a single `value` or a `minValue`/`maxValue` pair with `unitText` `HOUR`; `employmentType` is a closed schema.org enumeration; `hiringOrganization.name` is the employer, not the agency.

**Unverified / left to Draft:** AnnouncementBoard's own announcement, version, list and error envelopes, its ID format, its public projection shape and any pagination are simulator-local. No public vendor specification was found for the requisition-link + window + audience record, so no response envelope is asserted for it.