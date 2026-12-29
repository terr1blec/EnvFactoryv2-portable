## 1. Direction

**ProbeMinutes** — the Reimbursement Review Committee meeting-minutes system inside the ComplianceProbe ecosystem. It fills the gap between a redacted tip (ProbeInbox) and a versioned attachment tree (ProbeFiles): it is the only member that turns "the committee meeting of 2026-06-18" into an exact, resolvable audit-evidence pointer (packet title + nested folder path) without carrying file content, staff IDs or voucher data.

## 2. Overview

The operator is the **governance clerk** of the fictional City of Larkspur, Colorado, Office of Internal Audit, working in `America/Denver` (MDT, UTC−6) at the shared opening instant 2026-07-20T14:00:00Z. Two connected workflows are supported: (a) resolve a committee by its published name to a stable committee code, then resolve one meeting by committee code + calendar date; (b) read the approved minutes items of that meeting to locate the item that records a travel exception, and read its **attachment pointer** (packet title plus the exact nested folder path) which the records custodian in ProbeFiles then resolves to a file family. A third, supporting read gives the meeting attendance as printed.

Source grounding: the data model and lookup semantics are modelled on the **Granicus Legistar Web API v1** (developer help at `webapi.legistar.com/Help`), whose public resources include `Bodies`, `Events`, `EventItems`, `EventMinutesItems`, `Matters` and `MatterAttachments`, and whose event records carry minutes-status and agenda/minutes sequence fields. This offline run could not re-open the specification, so **exact field types, nullability and the precise minutes-status vocabulary are unverified** and are marked as such below; the access model here (exact-reference reads only, no enumeration) is a deliberate simulator adaptation, not Legistar's API surface, which is broad and list-oriented.

Scope and exclusions (stated once): minutes publication and approval happen *outside* this surface — the clerk reads what has been published, and this environment exposes no create/update/approve operations. Excluded entirely: file bytes and file versions (ProbeFiles), staff identities and staff IDs (ProbeStaff), voucher/postings/amounts (ProbeVouchers), tip content or source (ProbeInbox), finding records (ProbeFindings), and any cross-meeting search, keyword search, bulk export or mirror of another member's table.

## 3. Entities

**Committee (body).** A standing body of the City of Larkspur. Source analogue: Legistar `Body` (`BodyId`, `BodyName`, `BodyTypeName`). Consequential fields: `committee_code` (short stable key, e.g. `RRC`) and `display_name` (canonical published name, e.g. "Reimbursement Review Committee"). The **name→code relationship is the only discovery step** this member offers: the tip gives a committee *name*, downstream keys use the *code*. Name matching is exact on the canonical published name; near-names are not resolved here.

**Meeting.** One convened session of one committee. Identity is the pair (`committee_code`, `meeting_date`) plus a session discriminator because a body can hold more than one session on the same day (Legistar permits multiple events per body/date). Fields: `meeting_reference` (stable local identifier derived from committee code and date, e.g. `RRC-2026-06-18`, unique and stable across republication), `committee_code`, `meeting_date` (ISO calendar date `YYYY-MM-DD` in America/Denver; **no UTC conversion is performed on this field**), `start_time` (local time string), `session_type` (closed set: `REGULAR`, `SPECIAL`), `location`, `minutes_status`, `minutes_approved_on` (date, null while not approved), `minutes_revision` (integer ≥ 1; incremented only if the committee corrects and republishes the same meeting's minutes), `item_count`. `minutes_status` vocabulary used here (simulator choice, informed by Legistar minutes-status values which are unverified): `DRAFT`, `APPROVED`. Only `APPROVED` minutes are served in full.

**Minutes item.** One numbered line of the approved minutes. Source analogue: Legistar `EventItem` / `EventMinutesItem` (agenda sequence vs. minutes sequence are distinct source fields; this member uses the **printed minutes item number**, and does not expose agenda sequence). Fields: `meeting_reference`, `item_number` (integer, unique within the meeting, as printed), `title` (short subject line), `action` (closed vocabulary — see Reference Data), `discussion_text` (prose record of what was said/decided), `motion` (nullable object: `mover`, `seconder`, `ayes`, `nays`, `abstentions`, all integers except mover/seconder printed names), `exception_detail` (nullable object for travel-exception items: `traveler_printed_name` — the name **exactly as printed, often surname plus initial**, `printed_affiliation` — department only, `event_name`, `travel_start_date`, `travel_end_date`), and `attachment_pointers[]`.

**Attachment pointer.** A reference recorded inside an item that says *what document supported this item and where it is filed*. Fields: `attachment_title` (exact document-family title as filed, e.g. "Spring Conference Exception Packet"), `folder_path` (array of exact display segments, root first, e.g. `["Audit Evidence","2026","June","Reimbursement Review Committee","2026-06-18"]`), `media_type` (e.g. `application/pdf`) and `declared_pages` (integer, null if not declared). A pointer is **not** a file: it carries no file ID, no version state, no content, no staff ID, no voucher reference. Version state (`CURRENT` / `SUPERSEDED`) belongs to ProbeFiles and must not appear in minutes output.

**Attendance entry.** A person recorded as present. Fields: `meeting_reference`, `printed_name` (as printed, may be an initial form such as "J. Alvarez"), `printed_affiliation` (e.g. `Public Works`, `Parks & Recreation`, or a citizen role), `attendance_role` (`COMMITTEE_MEMBER`, `STAFF_PRESENT`, `PRESENTER`, `CLERK`, `LEGAL_COUNSEL`), `presence` (`PRESENT`, `ABSENT`, `EXCUSED`). **A printed name is a display label, not an identity key**: no staff ID, no email, no employee number, and it is *not* sufficient to choose between namesakes (see State & Rules).

## 4. Tools

Five operations; no CRUD matrix, no getters beyond those the two workflows require.

1. **Resolve committee name to code.** Input: the committee name as it appears on the published agenda/minutes header (non-empty string). Effect: returns `committee_code`, `display_name`, `clerk_name`, `meeting_cadence`. Refusals: blank/whitespace/`*`/`%` → validation error; no exact canonical match (e.g. "Reimbursement Review Subcommittee") → not-found with a neutral hint to use the canonical name on the published header; the refusal lists no candidate committees. This is the only discovery call and it reads static reference data, never a meeting or item.
2. **Resolve one meeting by committee code + date.** Inputs: `committee_code` (from op 1) and `meeting_date` (`YYYY-MM-DD`, America/Denver). Effect: returns the meeting header fields in §3. Refusals: non-ISO date (e.g. `06/18/2026`) → invalid-format error, never silently reinterpreted; unknown code → not-found; two sessions on that date → returns **both** `meeting_reference` values with their `session_type` and requires the caller to re-issue with the chosen `meeting_reference`; minutes not yet approved → returns the header with `minutes_status: DRAFT` and `minutes_approved_on: null` and grants no item access.
3. **List the items of one meeting.** Input: `meeting_reference`. Effect: ordered summaries (`item_number`, `title`, `action`, `has_attachment` boolean). Requires `APPROVED`; a `DRAFT` meeting is refused with a pending-approval message that reveals no item text. Bounded to that meeting's own items (a dozen or so records); there is no way to list items across meetings.
4. **Read one minutes item in full.** Inputs: `meeting_reference`, `item_number`. Effect: `title`, `action`, `discussion_text`, `motion`, `exception_detail`, `attachment_pointers[]`. Refusals: item number absent from that meeting → not-found; meeting not `APPROVED` → refused. This is the operation that hands the analyst the folder-and-title pointer that ProbeFiles requires, and the only one that returns `exception_detail`.
5. **Read the attendance of one meeting.** Input: `meeting_reference`. Effect: ordered attendance entries as printed. Lookup **by person name is not offered**: there is no attendee search, no name parameter, and a caller cannot ask "which meetings did J. Alvarez attend".

Deliberately omitted: minutes document download (bytes are ProbeFiles' responsibility), create/amend/approve operations, agenda lookups (pre-meeting documents are not part of the evidence chain), pagination (each operation is bounded to one meeting), and any revision-history operation — a corrected republication is reflected in `minutes_revision` and `minutes_approved_on` on the same stable `meeting_reference`, so no separate history surface is required.

## 5. State & Rules

**Exactness.** Committee, meeting, item and folder-path resolution are exact-match and case-sensitive on the canonical strings. Blank, whitespace-only, wildcard (`*`, `%`, `_`) and non-ISO date inputs are refused before any lookup. Failures return one of three distinguishable outcomes — validation error, not-found, not-yet-approved — and never embed a corrected key, a sibling record, or a "did you mean" that discloses another meeting or committee (`meeting_reference` guessing is not rewarded).

**Publication gate.** Only minutes that the committee has approved are readable in item form. `DRAFT` minutes exist as a meeting header only. This is a simulator choice modelling normal clerk practice; the published-minutes/open-records obligation for a Colorado local public body under the Open Meetings Law (C.R.S. § 24-6-402) and records access under the Colorado Open Records Act (C.R.S. § 24-72-201 et seq.) are the general business basis, not the source of the exact gate implemented here.

**Temporal rules.** `meeting_date` is a Denver-local calendar date and is never derived from UTC; the standard handoff to ProbeVouchers is a `travel_start_date`/`travel_end_date` pair that must be copied verbatim, not recomputed. The 2026-06-18 minutes must already be `APPROVED` at the opening instant — a scenario choice placing `minutes_approved_on` before 2026-07-20 — so that the workflow is unblocked without any phantom event. The 2026-07-24 17:00 MDT review deadline and the 2026-05-01…2026-06-30 expense window are ProbeFindings/ProbeVouchers rules and are **not** re-implemented or re-validated here; ProbeMinutes stores no deadline.

**Namesake rule (consequential).** The minutes record the traveller as a printed initial-form name plus department only ("J. Alvarez (Public Works)"). An initial plus a common surname identified by the tip can never select between two employees. ProbeMinutes therefore **must not** be used to resolve identity, must not expose staff IDs, and must not expose an attendee name search that would let a caller infer identity from meeting attendance. The tie-break (staff ID → legal name → department → effective assignment dates) happens in ProbeStaff against the exact staff ID supplied by the CURRENT attachment in ProbeFiles. Minutes supply only the corroborating department and conference context.

**Pointer rule.** The `attachment_pointers[]` on the exception item is the sole route into ProbeFiles. The title and every `folder_path` segment must be returned verbatim (spelled month name included) because Files matches the exact nested path. ProbeMinutes does not know, and must not assert, file version state, file count, current-vs-superseded status, voucher references, or amounts. If an analyst returns with a stale or superseded lead, minutes give no correction: the pointer is version-agnostic and the recovery path lies in the file-version history and the current packet (ProbeFiles), then re-verification of staff ID and travel dates (ProbeStaff).

**Correction coverage.** Minutes text can be corrected only by republication of the same meeting: `minutes_revision` increments, `minutes_approved_on` is reset to the new approval date, and the `meeting_reference` and every `item_number` stay stable so downstream citations remain resolvable. A correction never re-points an unchanged item to a different document silently; if an attachment title or folder path genuinely changed, the revision change is observable on the meeting header. Out-of-order or malformed historical republication is out of scope.

**Unsent/unpublished.** A meeting whose minutes are still `DRAFT` (2026-07-16 fixture) has no readable item text, so no downstream member can have received its pointer. Draft minutes are absent from the evidence chain by construction, not by access control alone.

**Scenario choices vs. sourced rules.** Sourced (believed, unverified offline): body/event/item/attachment decomposition, distinct agenda and minutes sequences, minutes-status existence, action-name vocabulary. Simulator choices: `meeting_reference` format, `minutes_status` set, `session_type` set, `attendance_role` set, revision counter, and the exact-reference-only access model.

**Unchanged-state verification.** After the finding is finalised in ProbeFindings, a fresh read here must return exactly the same values: meeting `RRC-2026-06-18` still `APPROVED` with the same `minutes_revision`, item 4 with the same action, motion and pointer, and attendance unchanged. ProbeMinutes has no write path, so any difference would indicate corruption rather than a business effect.

## 6. Reference Data

**Committees** (static lookup; needed by op 1 to convert the tip's committee name to a code). Representative entries:

| code | display_name | clerk | cadence |
|---|---|---|---|
| `RRC` | Reimbursement Review Committee | L. Marchetti | monthly, 3rd Thursday |
| `AUD` | Audit Committee | P. Iyer | quarterly |
| `PARC` | Parks & Recreation Advisory Board | S. Nakamura | monthly, 2nd Thursday |
| `FAC` | Financial Advisory Committee | D. Osei | bi-monthly |
| `TPC` | Transportation Policy Committee | M. Voss | monthly |

**Meeting fixtures** (prerequisite data; the opening state the operator can reach at 2026-07-20T14:00:00Z). `RRC` is the target; the others are date/name decoys:

| meeting_reference | committee | date | session | minutes_status | approved_on | revision |
|---|---|---|---|---|---|---|
| `RRC-2026-06-18` | RRC | 2026-06-18 | REGULAR | APPROVED | 2026-07-02 | 1 |
| `RRC-2026-05-21` | RRC | 2026-05-21 | REGULAR | APPROVED | 2026-06-04 | 1 |
| `RRC-2026-07-16` | RRC | 2026-07-16 | REGULAR | DRAFT | null | 1 |
| `PARC-2026-06-18` | PARC | 2026-06-18 | REGULAR | APPROVED | 2026-06-30 | 1 |
| `AUD-2026-07-09` | AUD | 2026-07-09 | SPECIAL | APPROVED | 2026-07-14 | 1 |

The 2026-07-16 RRC meeting deliberately shares a date with the tip's receipt date and its minutes are unapproved, so a mis-typed year/day ends in a neutral "not yet approved" rather than a false lead.

**Item action values** (closed set; modelled on Legistar `EventItemActionName` free-text conventions, exact source list unverified): `RECEIVED_AND_FILED`, `APPROVED`, `APPROVED_AS_AMENDED`, `REFERRED`, `TABLED`, `NO_ACTION`.

**Folder-path taxonomy** (static; required because Files matches the exact nested path): root `Audit Evidence`; year `YYYY`; spelled month names `January`…`December` (the June fixture uses `June`, not `06`); committee segment = the canonical `display_name` ("Reimbursement Review Committee"); terminal segment = `YYYY-MM-DD` meeting date. The target pointer is therefore title "Spring Conference Exception Packet" at `Audit Evidence / 2026 / June / Reimbursement Review Committee / 2026-06-18`.

**Attendance roles / presence:** `COMMITTEE_MEMBER`, `STAFF_PRESENT`, `PRESENTER`, `CLERK`, `LEGAL_COUNSEL`; `PRESENT`, `ABSENT`, `EXCUSED`.

**Target item content (fixture sketch, not a verbatim record).** `RRC-2026-06-18`, item 4: travel exception for the Spring Utility Leadership Conference; traveller printed as "J. Alvarez (Public Works)"; travel window 2026-05-19 to 2026-05-22; discussion notes the exception to the standard lodging rate and that the supporting packet is filed in the June 2026 audit-evidence folder; action `RECEIVED_AND_FILED`; motion mover Chair R. Okafor, seconder D. Whitfield, ayes 5, nays 0, abstentions 1; one attachment pointer to the packet above. **No dollar amounts, voucher references, staff numbers or file versions appear anywhere in this item.** Attendance for the same meeting lists "J. Alvarez" with affiliation `Public Works` and no employee number, and lists the committee members separately.

**Not needed here:** employee records (ProbeStaff owns them), voucher category/state codes (ProbeVouchers), tip confidentiality tags (ProbeInbox), finding dispositions (ProbeFindings). ProbeMinutes must not carry copies.

## 7. Response Examples

**Source-verification limitation.** This run had no search or fetch access, so no Granicus Legistar Web API response payload could be re-verified. I rely on the structure of the Legistar Web API v1 documentation (`webapi.legistar.com/Help`), whose resources are `Bodies`, `Events`, `EventItems`, `EventMinutesItems`, `Matters` and `MatterAttachments`, and on my recollection that event records expose fields such as an event/body identifier and name, event date, agenda and minutes status names, agenda and minutes item sequences, item titles, action names and attachment names/links. **Field spellings, types, nullability, pagination and error envelopes are unverified**; treat the mapping as business evidence, not as a contract.

**Local shapes left to Draft.** Because no verified source envelope is available, no JSON is asserted here for meetings, items, attendance or errors. Draft should define the record, list and error envelopes for the five operations, keeping: ISO `YYYY-MM-DD` for `meeting_date`, `travel_start_date`, `travel_end_date`; local time string for `start_time`; integer `item_number`, `minutes_revision`, `declared_pages` (null when undeclared); nullable `minutes_approved_on`, `motion`, `exception_detail`; `folder_path` as an ordered array of exact display segments; and three distinguishable refusal outcomes (validation, not-found, not-yet-approved) that carry no corrective key. The supplied shared contract (USD amounts, voucher line states, file version states, finding dispositions, the `CONFIDENTIAL_SOURCE` tag, opening instant 2026-07-20T14:00:00Z) is referenced, not restated: ProbeMinutes emits none of those values and consumes only the committee name, the meeting date and the exception context from the upstream tip handoff.

**Unresolved for Draft (flagged, not guessed):** the exact Legistar minutes-status vocabulary and event/item field names; whether a committee-and-date pair can collide in this fixture set (it does for 2026-06-18 across `RRC` and `PARC`, and the design resolves it by requiring the committee code rather than by date alone); and whether a session discriminator is needed at all beyond the single-session fixtures above.