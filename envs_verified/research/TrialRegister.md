1. **Direction**
TrialRegister — an authoritative participant-status and visit-fact ledger for one study at one site, exposed as a read-only, FHIR-shaped search/read surface. It fills the "who is actually in the denominator, and which FUP-M3 visit really happened" gap that TrialGrid (spreadsheet), TrialMail, TrialEthics and TrialBulletin cannot supply on their own.

2. **Overview**
The operator is the site research coordinator at the fictional Lakeview Clinical Research Unit (site LV-018 of Wexford Cancer Institute, Naperville, Illinois, USA, America/Chicago). Two connected read workflows: (a) resolve study `RIDGE-204`, site `LV-018`, reporting period `2026-M07` (2026-07-01 → 2026-07-31) and read participant statuses to derive the ELIGIBLE participant-key set that TrialGrid may count; (b) read FUP-M3 visit facts for those keys — scheduled, completed, or cancelled — so cancelled visits and future-dated visits are never counted as completed measures, and confirm `R204-018-047` is still ELIGIBLE before TrialMail sends clinician-specific correspondence. The member is strictly read-only for the pack: status changes are not a side effect of follow-up reporting.

Grounding: this ledger has no single public vendor API for "clinical trial participant status at a site". Publicly documented, verifiable semantics come from **HL7 FHIR R4 (4.0.1)** — the `ResearchStudy`, `ResearchSubject`, `Patient`, `Appointment`, `Encounter`, `Bundle` and `OperationOutcome` resources, the `research-subject-status` and `appointmentstatus` required value sets, and the FHIR RESTful search/paging/versioning rules. Commercial CTMS products (Medidata Rave, Veeva Vault CDMS, Oracle Clinical One, Advarra) do hold these facts but do not publish a participant-status API contract, so no vendor endpoint is claimed. The site's closed status list `ELIGIBLE | WITHDRAWN | PENDING_VERIFICATION`, the site scope, the reporting-period record and the visit-status projection used by the grid are **simulator adaptations** on top of the FHIR R4 shape, labelled as such below.

Scope exclusions: TrialRegister does not compute the two indicator counts, does not store measure values, does not edit TrialGrid cells, does not send mail or post notices, and exposes no status-mutation operation in this pack.

3. **Entities**

**Study** (`ResearchStudy`, R4). Purpose: resolve the one study the site is running. Fields: `study_key` = `RIDGE-204` (business identifier, `ResearchStudy.identifier`; system URI is a local choice), `title`, `status` = `active` (`ResearchStudy.status`), `sponsor` (fictional Wexford Cancer Institute), and an ordered `reporting_periods` list — **local adaptation** (FHIR R4 has no reporting-period element): `{period_key: "2026-M07", start_date: "2026-07-01", end_date: "2026-07-31", label: "Month 3 follow-up", timezone: "America/Chicago"}`, dates inclusive calendar dates in site local time. Relationships: 1 study → N participants, N visits, N sites.

**Site** (`Organization`, R4). Purpose: scope every read to the operating unit. Fields: `site_key` = `LV-018`, `name` = "Lakeview Clinical Research Unit", address Naperville, Illinois, US, `timezone` = `America/Chicago`. FHIR R4 has no site element on `ResearchStudy`; the study→site association is a **local adaptation** (organisation reference carried on the study's site list and on each participant/visit record). Only LV-018 is in scope; a participant from another site is not returned by a LV-018-scoped search.

**Participant** (`ResearchSubject` + its `individual` `Patient`). Purpose: the identity and status authority. Consequential fields: `participant_key` = `R204-018-047` (business identifier on `ResearchSubject.identifier`; opaque string, matched exactly, never fuzzy), `study_key`, `site_key`, `display_name` (from `Patient.name`, e.g. `{"given":["Jordan"],"family":"Vale"}` plus `text` "Jordan Vale"), `status` ∈ {`ELIGIBLE`, `WITHDRAWN`, `PENDING_VERIFICATION`} (**closed, local**; maps to `ResearchSubject.status` in R4 as eligible→`eligible`, withdrawn→`withdrawn`, pending_verification→`candidate` — the FHIR `research-subject-status` set is `candidate | eligible | active | withdrawn`, so PENDING_VERIFICATION has no exact FHIR code and must be labelled an adaptation, not a FHIR value), `status_effective_at` (instant with `-05:00`/`-06:00` offset; **local adaptation**, FHIR R4 has no status effective date — `ResearchSubject.period` is the study-participation period only), `enrollment_date`, optional `assigned_arm`, `meta.versionId` + `meta.lastUpdated` (FHIR; the evidence that a status was or was not edited during the pack). **Display names are not unique** — at least one other participant in the same study/site shares the display name "Jordan Vale"; only `participant_key` is an identity match.

**Visit** (`Appointment`, R4; completion evidence optionally `Encounter`). Purpose: authoritative schedule/cancellation/completion facts for visit code `FUP-M3`. Fields: `visit_id`, `participant_key`, `study_key`, `site_key`, `visit_code` = `FUP-M3` (local taxonomy; carried as `Appointment.serviceType`/`identifier` in a FHIR projection — adaptation), `scheduled_start` (`Appointment.start`, instant with offset), `scheduled_end`, `actual_start` (local adaptation of `Encounter.period.start`, present only for completed visits, otherwise omitted/null), `visit_status` ∈ {`scheduled`, `completed`, `cancelled`} (**local closed projection** of `appointmentstatus` = `booked | fulfilled | cancelled`; the FHIR set also contains `proposed, pending, arrived, noshow, checked-in, waitlist, entered-in-error`, which this ledger does not emit), `cancellation_reason` (only when cancelled; FHIR `Appointment.cancelationReason` CodeableConcept), `meta.versionId`/`meta.lastUpdated`. The grid's label `CANCELLED` corresponds to `visit_status = cancelled` here; the register, not the grid, is authoritative for that fact.

**StatusHistoryEntry** (grounded in the existence of FHIR `Provenance`/`AuditEvent`; shape is local). Purpose: show how a participant reached its current status so the operator can see whether a withdrawal or pending verification predates the window. Fields: `participant_key`, `changed_at` (instant ≤ opening), `from_status`, `to_status`, `reason`, `recorded_by`. Read-only here; entries are never created by the pack.

4. **Tools**
All operations are FHIR-style reads over one base. Documented FHIR REST behaviour that applies to every tool, not repeated per tool: search returns a `Bundle` of `type: "searchset"` with `entry[].resource`, `link[]` relations (`self`, `next` when more pages exist), `_count`/`_offset` paging (default `_count` = 20 here, max 100 — local defaults), optional `total`; single reads return the resource directly; unknown identifier/id → HTTP 404 with an `OperationOutcome` (`issue.severity` = `error`, `issue.code` = not-found); an unsupported status code or malformed date → HTTP 400 with `OperationOutcome` (`code` = `value`/`invalid`). No operation ever corrects, normalizes or infers a value. (HL7 FHIR R4 RESTful API + `OperationOutcome`.)

1. **Resolve study and its periods** — `ResearchStudy` search on `identifier=RIDGE-204` (FHIR `ResearchStudy` search param `identifier`). Returns the study, its status, its site list (including `LV-018`) and its reporting periods, so the operator obtains `RIDGE-204`/`LV-018`/`2026-M07`/2026-07-01→2026-07-31 from one authoritative place. Unknown study → empty `searchset` bundle with `total: 0` (FHIR search semantics; not a 404).
2. **Search participants** — `ResearchSubject` search with documented FHIR params `study` (reference), `status` (repeatable; multiple values are OR), `identifier` (exact business key), plus local `site` and advisory `name`. `_include=ResearchSubject:individual` returns the `Patient` for `display_name` in the same bundle (FHIR `_include`), so one call yields key + name + status without N+1 reads. Use for: deriving the eligible key set (`status=ELIGIBLE`, `site=LV-018`), and for the before/after read that proves WITHDRAWN and PENDING_VERIFICATION members are unchanged. `name` matching is non-authoritative and may return several rows for the same display name — the tool must not rank, dedupe or pick one.
3. **Read one participant by key** — `ResearchSubject` read/conditional read by `identifier=R204-018-047` (FHIR conditional read returns the matching single resource). Returns status, `status_effective_at`, `meta.versionId`/`lastUpdated`. This is the TrialMail pre-send eligibility confirmation and the per-row unchanged check. A near-miss key (`R204-018-47`) returns empty/404 — never a "closest match".
4. **Search visits** — `Appointment` search with `patient`/local `participant`, `identifier`, `date` with FHIR prefixes (`date=ge2026-07-01&date=le2026-07-31`), `status`, local `visit_code=FUP-M3`. Interpretation rule (adaptation, must be documented to the operator): date-only search bounds are sited in `America/Chicago` and compared against the stored instant, so `2026-07-01`…`2026-07-31` means the local calendar window, inclusive. Returns visit status, scheduled start, actual start when completed, cancellation reason. A cancelled or future-scheduled FUP-M3 is returned truthfully with its own status; the tool does not filter it out as "not completed".
5. **Read status history for one participant** — returns the ordered `StatusHistoryEntry` list (inherits the participant read/404 and the same exact-key matching). Use to justify why a participant is out of the denominator (withdrawal date vs window) and to show that no entry was created during the pack.

Not implemented, deliberately: any status write/patch, any measure or count, any cross-member write. There is no tool that returns "eligible count" or "completed count" — those are operator arithmetic over tools 2–4 (TrialRegister is expressly not the indicator calculator).

5. **State & Rules**
- **Denominator rule (sourced from the brief).** Only `status = ELIGIBLE` participants at site `LV-018` in `RIDGE-204` enter the follow-up denominator; `WITHDRAWN` and `PENDING_VERIFICATION` are excluded **before** any indicator arithmetic, regardless of whether their FUP-M3 visit was completed. The register therefore reports status truthfully and never pre-filters by name, visit or grid row.
- **Completed-visit rule.** A FUP-M3 visit counts as completed only when `visit_status = completed` (FHIR `fulfilled`) with `actual_start` inside the 2026-07-01…2026-07-31 local window. `cancelled` (FHIR `cancelled`) is never completed even if a completed measure cell exists downstream; `Entered in Error` and similar FHIR appointment states are not emitted by this ledger.
- **Temporal / as-of rule.** Opening instant is 2026-07-20T14:00:00Z = 09:00 CDT Monday 20 July 2026; every fixture `meta.lastUpdated`, `status_effective_at`, history `changed_at` and visit fact is at or before that instant. Visits scheduled after 2026-07-20T09:00 CDT and on/before 2026-07-31 remain legitimately future `scheduled` records: they keep the participant in the denominator and must never be read as completed. No clock skew, tolerance or early-processing allowance is introduced; the register simply reports the status code it holds.
- **Identity rule.** Matching is by exact `participant_key` only. Display name is a label, not a key; a same-name decoy exists and a name query returning two participants is a correct result, not an error. A key belonging to another study/site returns nothing under a mismatched study/site scope rather than a warning-and-match.
- **Immutability during the pack.** The register's state does not change as a consequence of the reporting pack; there is no status-write operation. Independent proof that unaffected participants are untouched = re-read by key and compare `meta.versionId` / `meta.lastUpdated`, plus set-comparison of `status=WITHDRAWN` and `status=PENDING_VERIFICATION` search results before and after (FHIR versioning semantics; ETag / `If-None-Match` conditional read may be used to get 304 Not Modified — optional local choice).
- **Correction / replacement path.** Because the member is read-only, there is no in-pack correction: a wrong status or wrong visit fact in the ledger blocks the pack (the coordinator reports it to the source system) and the pack response is verification plus non-publication, not a rewritten ledger. Downstream recovery from a bad TrialGrid write happens entirely inside TrialGrid (restore prior cell, rewrite intended cell). Unresolved detail for Draft: whether the fixture should ever include an `entered-in-error`-style visit revision; the safest build ships none, and StatusHistoryEntry carries provenance instead.
- **Unresolved / left to Draft.** (i) Whether a mid-window withdrawal retroactively removes a participant from a already-published period count — the brief fixes "status as read", and `status_effective_at` makes the case visible, but no retroactive restatement rule is stated. (ii) The exact decoy key, decoy status and decoy visit state (recommended: same display name, different key, `PENDING_VERIFICATION`, FUP-M3 merely scheduled, so a name match returns an ineligible row). (iii) Whether a `PENDING_VERIFICATION` record may also carry a completed FUP-M3 (recommended yes, as the cleanest test that exclusion precedes counting — a scenario choice, not a source rule).
- **Caller assertions cannot override the register.** A request that names `R204-018-047` with an implied "eligible" or a visit with an implied "completed" does not change what is returned; the stored status and visit codes govern. (Brief contract.)

6. **Reference Data**

*Participant status (closed, required everywhere a status appears) — local vocabulary with the FHIR mapping used by the projection:*

| code | enters denominator | FHIR R4 `ResearchSubject.status` mapping |
|---|---|---|
| `ELIGIBLE` | yes | `eligible` |
| `WITHDRAWN` | no | `withdrawn` |
| `PENDING_VERIFICATION` | no | `candidate` (approximate — adaptation) |

*Visit status (closed projection; grid label `CANCELLED` = `cancelled`):*

| code | counts as completed | FHIR `appointmentstatus` |
|---|---|---|
| `scheduled` | no | `booked` |
| `completed` | yes, if `actual_start` in window | `fulfilled` |
| `cancelled` | no | `cancelled` |

*Prerequisite lookup records (one row each unless noted):* study `RIDGE-204`; site `LV-018` (America/Chicago); reporting period `2026-M07` = 2026-07-01…2026-07-31; visit code `FUP-M3` = Month-3 follow-up; cancellation reasons (local small set, FHIR `cancelationReason` is a CodeableConcept): `PARTICIPANT_UNAVAILABLE`, `INTERCURRENT_ILLNESS`, `SCHEDULING_ERROR`.

*Representative participants and FUP-M3 facts* (proposed fixture shape; counts fall out as eligible = 4, completed among eligible = 2 — Draft fixes the final rows and must keep grid rows aligned):

| participant_key | display_name | status | FUP-M3 |
|---|---|---|---|
| `R204-018-047` | Jordan Vale | ELIGIBLE | completed, actual 2026-07-14 08:45 CDT (primary case) |
| `R204-018-033` | Amara Nwosu | ELIGIBLE | completed, actual 2026-07-07 10:15 CDT |
| `R204-018-056` | Dmitri Sokolov | ELIGIBLE | cancelled 2026-07-09 (`PARTICIPANT_UNAVAILABLE`) — in denominator, not in numerator |
| `R204-018-049` | Marcus Bell | ELIGIBLE | scheduled 2026-07-27 09:30 CDT (future) — in denominator, not yet completed |
| `R204-018-052` | Jordan Vale (same-name decoy) | PENDING_VERIFICATION | scheduled 2026-07-28 — never matched by name |
| `R204-018-041` | Priya Raman | WITHDRAWN (effective 2026-06-18) | cancelled, withdrawal before visit |
| `R204-018-060` | Hana Kimura | PENDING_VERIFICATION | completed 2026-07-06 — excluded despite completion |

Why needed: tool 2's `status` filter values and the denominator rule need the participant table; tool 4's `date` window and `visit_code` need the visit table and the period record; the two "excluded despite completion / cancelled despite eligibility" rows are what make exclusion-before-counting testable at all.

7. **Response Examples**
FHIR-shaped, minimal, preserving documented nullability/omission. All are **source-shaped projections with simulator-local fields clearly distinguishable** (site, periods, `status_effective_at`, `visit_code`, `visit_status` are local; `resourceType`, `Bundle`, `meta`, `OperationOutcome`, `Appointment.status` are FHIR R4).

Eligible set (tool 2), one page, `_include`d patients:

```json
{"resourceType":"Bundle","type":"searchset","timestamp":"2026-07-20T14:00:00.000Z","total":4,
 "link":[{"relation":"self","url":"ResearchSubject?study=RIDGE-204&site=LV-018&status=ELIGIBLE&_include=ResearchSubject:individual&_count=20"}],
 "entry":[
  {"resource":{"resourceType":"ResearchSubject","id":"rs-018-047","identifier":[{"system":"urn:clinicTrialOps:ridge-204:participant","value":"R204-018-047"}],
    "status":"eligible","study":{"reference":"ResearchStudy/RIDGE-204"},
    "individual":{"reference":"Patient/pt-018-047"},"siteKey":"LV-018",
    "statusEffectiveAt":"2026-06-02T09:10:00-05:00",
    "meta":{"versionId":"3","lastUpdated":"2026-07-14T14:12:00.000Z"}}},
  {"resource":{"resourceType":"Patient","id":"pt-018-047","name":[{"use":"official","given":["Jordan"],"family":"Vale","text":"Jordan Vale"}],"managingOrganization":{"reference":"Organization/LV-018"}}}
 ]}
```

Visit search (tool 4) showing the three consequential states — note `actualStart` and `cancellationReason` are **omitted**, not null, when not applicable, and future scheduled visits are returned normally:

```json
{"resourceType":"Bundle","type":"searchset","timestamp":"2026-07-20T14:00:00.000Z","total":3,
 "entry":[
  {"resource":{"resourceType":"Appointment","id":"ap-018-047-m3","status":"fulfilled","visitCode":"FUP-M3",
    "start":"2026-07-14T08:45:00-05:00","end":"2026-07-14T09:45:00-05:00","actualStart":"2026-07-14T08:52:00-05:00",
    "participant":[{"actor":{"reference":"Patient/pt-018-047"},"status":"accepted"}]}},
  {"resource":{"resourceType":"Appointment","id":"ap-018-056-m3","status":"cancelled","visitCode":"FUP-M3",
    "start":"2026-07-09T13:00:00-05:00","cancelationReason":{"text":"PARTICIPANT_UNAVAILABLE"}}},
  {"resource":{"resourceType":"Appointment","id":"ap-018-049-m3","status":"booked","visitCode":"FUP-M3",
    "start":"2026-07-27T09:30:00-05:00"}}
 ]}
```

Unknown or mismatched key (tool 3):

```json
{"resourceType":"OperationOutcome","issue":[{"severity":"error","code":"not-found",
 "diagnostics":"No ResearchSubject with identifier R204-018-47 at study RIDGE-204 / site LV-018"}]}
```

Documented-behaviour notes: `Bundle.total` may legitimately be omitted by FHIR servers when a client asks not to count — this simulator always returns it (local choice); `link.next` appears only when another page exists; single-resource reads return the bare resource, not a Bundle; error bodies are `OperationOutcome`, never a rewritten or auto-corrected record. Because no vendor product's participant-status API is publicly specified, no vendor response envelope is claimed — list shapes, pagination defaults, status catalogs and error text above are Draft-finalizable adaptations grounded in FHIR R4.