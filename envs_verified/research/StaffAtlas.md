# StaffAtlas — Research Report

## 1. Direction
StaffAtlas is Kestrel Ridge Outdoor School’s people-operations master-data desk. It fills the exact-reference and effective-dating gap: two staff share the display name “Jordan Reyes,” and a future leave correction must be visible and usable before it takes effect, without allowing a namesake or stale contact route to be used downstream.

## 2. Overview
StaffAtlas is operated by the people-operations coordinator. It supports the roster workflow by resolving the two `Jordan Reyes` records, checking `HEALTH` eligibility across 12–23 October 2026, exposing JR-207’s leave effective 14 October, and supplying CrewMail with a current consented contact route for JR-207 and the proposed replacement, Sam Okafor. It is a local adaptation of BambooHR API v1 employee and time-off semantics: BambooHR supplies employee and approved-time-off fields, while effective-dated role assignments, credential eligibility, consent, and leave versioning are StaffAtlas-local models. Scope is exact-reference reads, bounded eligibility reads, contact-route reads, and future-dated leave correction/retirement. Excluded: roster versions, shift codes, notice delivery, approval decisions, overtime calculation, payroll, broad employee directories, and identity merges. No material contract conflict was found; the brief’s fixed references and dates are preserved, and the BambooHR gaps are labelled adaptations rather than vendor behavior.

## 3. Entities
All records below are StaffAtlas-owned. `staff_reference` is the only cross-system identity key.

### StaffRecord
- `staff_reference` — string, immutable, unique. Exact values include `JR-104` and `JR-207`. Display names are not keys.
- `display_name` — string; duplicates are allowed and expected. `Jordan Reyes` appears twice.
- `given_name`, `family_name`, `preferred_name` — strings; `preferred_name` nullable.
- `site_code` — string; `MAIN_CAMPUS`. `site_name` — `Main Campus`.
- `employment_status` — `ACTIVE` or `INACTIVE`, mapped from BambooHR `status` (`Active`/`Inactive`). `LEAVE` is not stored here; it is derived on a date.
- `hire_date` — date. `termination_date` — date or null; null means no termination.
- `record_version` — integer. `updated_at` — UTC timestamp.
- Relationships: one-to-many role assignments, credentials, leave intervals, and contact routes. Each child carries `staff_reference`.

BambooHR field basis: `id`, `employeeId`, `firstName`, `lastName`, `displayName`, `workEmail`, `mobilePhone`, `jobTitle`, `department`, `location`, `status`, `hireDate`, `terminationDate` are documented on `GET /v1/employees/{id}` in the BambooHR API Reference v1, Get Employee.

### RoleAssignment
- `role_assignment_id` — string.
- `staff_reference` — FK to StaffRecord.
- `role_code` — closed shared vocabulary: `LEAD`, `FIELD`, `HEALTH`, `KITCHEN`, `MAINT`.
- `site_code` — string, normally `MAIN_CAMPUS`.
- `effective_from` — local date, inclusive.
- `effective_to` — local date or null, inclusive; null means open-ended.
- `record_version` — integer.
- Constraint: no overlapping assignments for the same staff, role, and site; `effective_to` cannot precede `effective_from`.

Role assignments are a StaffAtlas-local extension of BambooHR employee tables, not a standard BambooHR employee field. The extension is supported by BambooHR’s Employee Tables API, but the role schema and effective-date semantics are local.

### Credential
- `credential_id` — string.
- `staff_reference` — FK.
- `credential_type` — `WFR` or `FOOD_HANDLER` in the representative catalog.
- `credential_number` — string or null.
- `issued_on` — date.
- `expires_on` — date, inclusive; valid through the end of that local date.
- `verification_status` — `VERIFIED`, `EXPIRED`, `REVOKED`, or `PENDING`.
- `verified_at` — UTC timestamp.
- `evidence_reference` — string.
- Constraint: role eligibility requires all credentials configured for the role to be `VERIFIED` and unexpired on the date checked.

Credentials are a local extension via BambooHR employee tables; BambooHR does not natively model Kestrel Ridge’s role-credential eligibility rules.

### LeaveInterval
- `leave_id` — string.
- `staff_reference` — FK.
- `leave_type` — representative values `UNPAID_LEAVE`, `MEDICAL_LEAVE`, `TRAINING_LEAVE`.
- `starts_on` — local date, inclusive.
- `ends_on` — local date, inclusive.
- `status` — `APPROVED`, `PENDING`, `CANCELLED`, or `SUPERSEDED`. Only a current `APPROVED` interval affects derived staff status.
- `recorded_at` — UTC timestamp.
- `version` — integer; incremented on correction.
- `supersedes_leave_id` — string or null.
- `reason_code` — correction reason where applicable.
- `evidence_reference` — string.
- Constraint: approved current leave intervals for one staff member cannot overlap. Old versions remain auditable and are marked `SUPERSEDED`, never deleted.

BambooHR Time Off Requests supply the source interval fields `id`, `employeeId`, `status`, `start`, `end`, `created`, `type`, and `amount` (BambooHR API Reference v1, Time Off Requests). StaffAtlas maps `approved` to `APPROVED`, adds version/supersession, and derives `LEAVE` only for dates actually covered.

### ContactRoute
- `route_id` — string.
- `staff_reference` — FK.
- `channel_type` — `EMAIL` or `SMS`.
- `destination` — string; PII, returned only to the signed-in operator.
- `notice_purpose` — `ASSIGNMENT_NOTICE` or `LATE_CHANGE_NOTICE`.
- `consent_status` — `GRANTED` or `WITHDRAWN`.
- `consent_effective_from` — local date.
- `valid_through` — local date, inclusive.
- `verified_at` — UTC timestamp.
- `route_status` — `CURRENT` or `STALE`.
- Constraint: at most one current consented route per staff-reference and notice-purpose. If data contains multiple eligible routes, the read refuses rather than guessing.

BambooHR supplies contact fields such as `workEmail`, `homeEmail`, and `mobilePhone`; consent, purpose scoping, and route validity are StaffAtlas-local.

### StaffChangeEvent
- `change_id`, `staff_reference`, `entity_type`, `entity_id`, `change_type`, `effective_from`, `recorded_at`, `actor`, `reason_code`, `previous_version`, `new_version`.
- Local audit record; not a downstream handoff. It supports versioned leave correction and evidence retention.

## 4. Tools
### `find_staff_candidates`
- Required input: `display_name` — exact, trimmed, case-insensitive display name. Optional `site_code` to narrow.
- Effect: read-only; returns up to 20 candidates with `staff_reference`, `display_name`, role codes, site, and derived status on the current local date. Sets `ambiguous: true` when more than one candidate is returned. Does not return contact details.
- Refusals/limits: blank or fewer than 3 characters → `QUERY_TOO_BROAD`; more than 20 matches → `TOO_MANY_CANDIDATES`; unknown site → `UNKNOWN_SITE`. No substring or fuzzy search, no automatic selection, and no general employee list or pagination.
- Source mapping: BambooHR’s `GET /v1/employees/directory` is an unscoped directory, so StaffAtlas exposes a local exact-name index over its fields rather than returning the directory.

### `read_staff_record`
- Required input: `staff_reference` — exact reference. Optional `as_of` local date, defaulting to the current local date (opening: `2026-10-05`).
- Effect: read-only; returns identity, source employment status, derived status on `as_of`, hire/termination dates, role assignments active on `as_of`, credentials, and leave intervals overlapping the 30-day window beginning at `as_of`, including leave IDs and versions.
- Refusals: unknown or malformed reference → `STAFF_NOT_FOUND` / `INVALID_STAFF_REFERENCE`; a display name supplied instead of a reference → `EXACT_STAFF_REFERENCE_REQUIRED`.
- Source mapping: BambooHR employee record, employee custom tables, and Time Off Requests.

### `check_role_eligibility`
- Required inputs: `staff_reference`, `role_code`, `site_code`, `start_date`, `end_date`.
- Effect: read-only; returns overall eligibility plus contiguous local-date segments with `from`, `to`, derived status, `eligible`, `reason_codes`, and the blocking `role_assignment_id`, `leave_id`/`leave_version`, or `credential_ids` where applicable.
- Constraints: `start_date <= end_date`; range at most 31 days; role and site must be valid catalog values. The caller must include both local dates for an overnight shift; StaffAtlas does not interpret shift codes such as `NIGHT`.
- Key expected results:
  - `JR-104` + `HEALTH`, 12–23 October: ineligible every date with `ROLE_NOT_HELD`, even though the WFR credential is valid.
  - `JR-207` + `HEALTH`, 12–23 October: eligible 12–13 October; ineligible 14–23 October with `STATUS_LEAVE`.
  - `SO-311` + `HEALTH`, 16–17 October: eligible.
- Refusals: unknown reference, invalid role/site, inverted dates, or range over 31 days. A display name is refused, never resolved by guess.

### `read_contact_route`
- Required inputs: `staff_reference`, `notice_purpose` (`ASSIGNMENT_NOTICE` or `LATE_CHANGE_NOTICE`). Optional `as_of` timestamp, defaulting to current time.
- Effect: read-only; returns exactly one deliverable route if one exists, with `route_id`, `channel_type`, `destination`, `consent_status`, `consent_effective_from`, `valid_through`, and `verified_at`. Otherwise returns `deliverable: false` with a reason.
- Negative outcomes/refusals: `NO_CONSENTED_ROUTE`, `CONSENT_WITHDRAWN`, `STALE_CHANNEL`, or `ROUTE_CONFLICT`; unknown reference or invalid purpose is refused. No fallback to another channel, another purpose, or a namesake.
- Source mapping: BambooHR contact fields plus the StaffAtlas-local consent register.

### `replace_leave_interval`
- Required inputs: `staff_reference`, `leave_id`, `expected_version`, `reason_code`, `evidence_reference`, plus either replacement `starts_on`/`ends_on` or an explicit cancellation request.
- Effect: atomic StaffAtlas-local write. Amending a future-dated leave supersedes the current version, creates a new `APPROVED` version with the replacement dates, and records an audit event. Cancelling creates a new `CANCELLED` version. Derived status and eligibility change from the effective date. No notice is sent.
- Refusals: unknown reference; leave not owned by that reference → `LEAVE_NOT_FOUND_FOR_STAFF`; stale version → `VERSION_CONFLICT`; leave already started → `LEAVE_ALREADY_STARTED`; invalid range → `INVALID_DATE_RANGE`; overlap with another approved leave → `LEAVE_OVERLAP`; after termination → `AFTER_TERMINATION`; missing evidence → `EVIDENCE_REQUIRED`; no-op → `NO_CHANGE`; inconsistent cancellation request → `INVALID_REQUEST`.
- Source limitation: BambooHR’s public Time Off API documents listing requests and changing request status; a date-amendment endpoint was not verified in this run. The correction is therefore a StaffAtlas-local versioned write against its own leave record, with the source time-off request retained as evidence. It must not be described as a BambooHR update endpoint.

## 5. State & Rules

### Identity and namesake resolution
`staff_reference` is immutable and unique; display names are not unique. `find_staff_candidates` may return both `JR-104` and `JR-207` for “Jordan Reyes.” Resolution means selecting the exact reference, not merging records. No identity-merge or alias-collapse tool exists. Every other StaffAtlas tool requires the exact reference, so a caller cannot accidentally act on a namesake by supplying only a display name.

The two opening records must remain distinct: `JR-104` holds `FIELD`; `JR-207` holds `HEALTH`. `JR-104` is not eligible for `HEALTH` because the role assignment is absent, even if a health-related credential exists. This is the namesake guard.

### Effective dating and derived status
All effective dates are local `America/Los_Angeles` calendar dates and are inclusive. A leave starting 14 October applies from 00:00 local on 14 October through the end of 23 October. A credential expiring 31 October remains valid on 31 October. A role assignment ending 13 October is not active on 14 October.

Derived status on local date `D`:
1. `INACTIVE` if `termination_date != null` and `termination_date <= D`, or if source employment status is `INACTIVE`.
2. Otherwise `LEAVE` if a current `APPROVED` leave interval covers `D`.
3. Otherwise `ACTIVE`.

At opening on 5 October, JR-207 is `ACTIVE`; on 14 October JR-207 is `LEAVE`. This is not clock skew or an early-processed future event. The future leave is a legitimate future attribute and must be visible in a range read. A current-only check that ignores the 14–23 October window would wrongly conclude that JR-207 can cover the 16 October `NIGHT` `HEALTH` line.

### Eligibility calculation
For each date in the requested range, StaffAtlas requires:
- an exact staff record;
- derived status not `INACTIVE`;
- at least one active `RoleAssignment` for the requested `role_code` and `site_code`;
- no current `APPROVED` leave covering the date;
- every credential required by the role is `VERIFIED` and has `expires_on >= date`.

Reason codes are returned for every failed condition: `ROLE_NOT_HELD`, `STATUS_LEAVE`, `STATUS_INACTIVE`, `CREDENTIAL_MISSING`, `CREDENTIAL_EXPIRED`, `CREDENTIAL_REVOKED`, `SITE_NOT_ASSIGNED`. For JR-207 on 14–23 October, the role and WFR credential are otherwise valid; the sole blocker is `STATUS_LEAVE`. For JR-104, the sole blocker for `HEALTH` is `ROLE_NOT_HELD`.

StaffAtlas does not calculate overtime, assign shifts, or know roster versions. It also does not interpret `AM`/`PM`/`NIGHT`; a caller checking a `NIGHT` shift must include both the start and following local date. If a credential expires on the start date of an overnight shift, the following-date segment will correctly show `CREDENTIAL_EXPIRED`.

### Contact route and consent
A route is deliverable at timestamp `T` only when:
- the reference is exact;
- `notice_purpose` matches the requested purpose;
- `consent_status = GRANTED`;
- `consent_effective_from <= T`’s local date;
- `valid_through >= T`’s local date;
- `route_status = CURRENT`; and
- exactly one such route exists.

Consent to assignment notices does not imply consent to late-change notices. JR-207’s `LATE_CHANGE_NOTICE` route and Sam Okafor’s `ASSIGNMENT_NOTICE` route are separate. Leave status does not suppress a late-change route; JR-207 can still receive a late-change notice while on leave. StaffAtlas never sends the notice and does not know the roster version; CrewMail must cite the exact roster version in its own notice.

### Late correction and retirement
A leave interval is versioned evidence, not an editable scalar. Only future-dated intervals (`starts_on > current local date`) can be replaced or cancelled through `replace_leave_interval`. Once leave has started, direct correction is refused; a retroactive adjustment requires a separate process outside this build.

Correcting a leave requires the current `expected_version`. A stale version is refused atomically, so a concurrent correction cannot be overwritten. The staff reference on the leave cannot be changed; a leave linked to another reference is refused, covering mistaken identity. Replacement dates must be valid, must not overlap another current approved leave, and must not fall after termination. A no-op is refused. On success, the old version becomes `SUPERSEDED`, the new version becomes current, and the audit event records the old and new versions, reason, evidence, actor, and `recorded_at`. The original is retired or replaced, never silently rewritten.

The opening JR-207 leave is a representative version-2 correction, effective 14–23 October and recorded before opening. A further correction would produce version 3. StaffAtlas does not send anything when a leave changes; downstream systems must re-read. A missing CrewMail notice is not evidence that the StaffAtlas leave fact is absent.

### Atomicity, limits, and boundaries
All writes validate fully before changing state; a refusal leaves versions and audit unchanged. Reads are consistent snapshots at current time; a successful write is visible to subsequent reads. There is no fuzzy matching, no display-name fallback, no general employee listing, and no pagination surface. `find_staff_candidates` is capped; other reads require exact references and bounded role/date ranges.

StaffAtlas does not own or store roster versions, assignment lines, vacancy flags, shift codes, overtime cost, notice drafts, delivery receipts, approvals, or approval reasons. It does not approve rosters, send notices, or merge identities. Overtime and `OVERTIME`/`CERT_EXPIRY`/`NAMESAKE_CORRECTION` decisions belong to ApprovalGate; StaffAtlas supplies only the underlying exact-reference, credential, status, and eligibility facts.

## 6. Reference Data

Role and credential requirements are static StaffAtlas configuration. The shared role codes are fixed by the brief; the credential requirements are local policy.

| role_code | required credential(s) | site scope |
|---|---|---|
| LEAD | WFR | MAIN_CAMPUS |
| FIELD | WFR | MAIN_CAMPUS |
| HEALTH | WFR | MAIN_CAMPUS |
| KITCHEN | FOOD_HANDLER | MAIN_CAMPUS |
| MAINT | none | MAIN_CAMPUS |

Credential types: `WFR` = Wilderness First Responder; `FOOD_HANDLER` = Food Handler Card.

| vocabulary | representative values | use |
|---|---|---|
| channel_type | EMAIL, SMS | contact route |
| notice_purpose | ASSIGNMENT_NOTICE, LATE_CHANGE_NOTICE | consent scope |
| consent_status | GRANTED, WITHDRAWN | contact route |
| leave_type | UNPAID_LEAVE, MEDICAL_LEAVE, TRAINING_LEAVE | leave interval |

| reason_code | category | meaning |
|---|---|---|
| ROLE_NOT_HELD | eligibility | no active role assignment for requested role/site |
| STATUS_LEAVE | eligibility | approved leave covers the date |
| STATUS_INACTIVE | eligibility | terminated or inactive |
| CREDENTIAL_MISSING | eligibility | required credential not on file |
| CREDENTIAL_EXPIRED | eligibility | `expires_on` before the date |
| CREDENTIAL_REVOKED | eligibility | credential verification is revoked |
| SITE_NOT_ASSIGNED | eligibility | role assignment exists at another site |
| EFFECTIVE_DATE_ERROR | correction | wrong leave start or end date |
| EMPLOYEE_MISMATCH | correction | leave linked to the wrong staff reference |
| OTHER | correction | documented other correction reason |

Representative opening staff facts:

| staff_reference | display_name | role(s) | status 2026-10-05 | status 2026-10-14 | credential | consequential fact |
|---|---|---|---|---|---|---|
| JR-104 | Jordan Reyes | FIELD | ACTIVE | ACTIVE | WFR valid | no HEALTH role |
| JR-207 | Jordan Reyes | HEALTH | ACTIVE | LEAVE | WFR valid to 2026-10-31 | leave 14–23 October |
| SO-311 | Sam Okafor | HEALTH | ACTIVE | ACTIVE | WFR valid to 2027-03-31 | proposed replacement; local fixture reference |

`JR-104` and `JR-207` are fixed shared references. `SO-311` is a representative local fixture reference, not a fixed fact in the brief; downstream systems must obtain Sam Okafor’s exact reference from StaffAtlas rather than hard-code it from this report.

Representative contact routes:

| staff_reference | notice_purpose | channel | consent | valid_through |
|---|---|---|---|---|
| JR-207 | LATE_CHANGE_NOTICE | EMAIL | GRANTED | 2026-12-31 |
| SO-311 | ASSIGNMENT_NOTICE | SMS | GRANTED | 2026-12-31 |

Role requirements and credential types are static lookup data. Staff records, role assignments, credentials, leave intervals, and contact routes are mutable StaffAtlas-owned records; downstream consumers read them and do not update them. New or changed staff facts arrive through StaffAtlas operations or pre-seeded fixtures, not through downstream roster or notice payloads.

## 7. Response Examples

### BambooHR API v1 — Get Employee response subset
Field names are BambooHR source fields; values are StaffAtlas fixtures. `status` is BambooHR employment status, not the derived `LEAVE` status. `terminationDate: null` is preserved.

```json
{
  "id": "207",
  "employeeId": "JR-207",
  "firstName": "Jordan",
  "lastName": "Reyes",
  "displayName": "Jordan Reyes",
  "workEmail": "j.reyes207@kestrelridge.example",
  "mobilePhone": "+1-541-555-0147",
  "jobTitle": "Health Aide",
  "department": "Program",
  "location": "Main Campus",
  "status": "Active",
  "hireDate": "2024-06-03",
  "terminationDate": null
}
```

### BambooHR API v1 — Time Off Requests response subset
`start` and `end` are inclusive local dates. `created` is the late-correction timestamp. StaffAtlas maps `approved` to `APPROVED` and adds local versioning and supersession.

```json
[
  {
    "id": "88231",
    "employeeId": "JR-207",
    "status": "approved",
    "name": "Jordan Reyes",
    "start": "2026-10-14",
    "end": "2026-10-23",
    "created": "2026-10-05T14:40:00Z",
    "type": "Unpaid Leave",
    "amount": "80.00"
  }
]
```

No verified BambooHR response shape is reproduced for effective-dated role assignments, credentials, consent, or the StaffAtlas eligibility/contact/correction envelopes. Those are StaffAtlas-local models; local list, eligibility-segment, contact-route, error, and pagination JSON is left to Draft. BambooHR HTTP error bodies are not treated as part of the local contract; refusal reasons and envelopes are local choices.

Source basis: BambooHR API Reference v1, Get Employee; Time Off Requests; Employee Tables. No web access was available in this run, so exact custom-table field shapes, consent data, and error bodies were not re-verified and remain marked as local adaptations. Shared identity, dates, codes, and opening facts are taken from the RosterRelay brief.