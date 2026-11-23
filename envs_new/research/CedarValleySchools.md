1. **Direction**  
CedarValleySchools is the district-side special-education coordination desk for Cedar Valley, Iowa. It fills the gap between the district’s IEP/eligibility/transportation-need records and its contracted evaluation, therapy, Medicaid and transportation partners by owning versioned referral and authorization exports and the district’s receipt of evaluation, session and attendance evidence.

2. **Overview**  
The operator is the special-education coordinator at Cedar Valley Community School District. Two connected workflows dominate: (1) draft and export an evaluation referral with parental consent and a 60-calendar-day due date, then import the assessment team’s versioned evaluation report and record the district IEP team’s separate local eligibility decision; and (2) draft and export a service authorization tied to the current IEP and the evaluation report the team relied on, then import versioned therapy-session documentation and specialized-transport attendance for monitoring. No public vendor API or SDK exists for this fictional product; the wire shapes are the supplied simulator contract, while the business rules are grounded in Iowa special-education rules and IDEA. The district never sees Medicaid encounter claims or remittance advices, does not exchange `student_medicaid_id`, and does not write into partner systems. Evaluation reports, sessions, claims, remittances and transport attendance are peer-owned records that arrive only through the declared imports; the district owns students, IEPs, eligibility decisions, referrals, authorizations and transportation-need records.

3. **Entities**

**EvaluationReferral** — District-owned referral to the contracted multidisciplinary evaluation center.
- `referral_id` string business ID, stable across versions; `version` integer starting at 1; `supersedes_version` integer or null, null only at version 1.
- `student_ref` string; `school_code` reference code; `grade_level` integer.
- `referral_reason` `INITIAL_EVALUATION|REEVALUATION`.
- `suspected_areas` array of `SPEECH_LANGUAGE|READING|WRITTEN_EXPRESSION|MATH|ATTENTION|MOTOR`.
- `consent_received_on` calendar date in America/Chicago; `due_by` calendar date in America/Chicago.
- `case_manager` string; `status` `ACTIVE|WITHDRAWN`.
- No wire timestamp, author, or routing field is supplied; keep local audit metadata outside the payload.

**EvaluationReport** — Peer-owned assessment team recommendation received by the district.
- `report_id`, `version`, `supersedes_version`; `referral_id`, `referral_version`; `student_ref`.
- `evaluation_completed_on` calendar date; `eligibility` `ELIGIBLE|NOT_ELIGIBLE|DEFERRED`.
- `primary_category` and `secondary_category` from `SPECIFIC_LEARNING_DISABILITY|SPEECH_LANGUAGE_IMPAIRMENT|OTHER_HEALTH_IMPAIRMENT|AUTISM|INTELLECTUAL_DISABILITY`; `secondary_category` null when none applies.
- `assessments_completed` array of area codes from the shared six-code vocabulary. The supplied illustrative payload’s `["WISC-V","CELF-5"]` are instrument names, not area codes; see the conflict note in §5.
- `recommended_service` from `SPEECH|OCCUPATIONAL_THERAPY|PHYSICAL_THERAPY|COUNSELING`; `recommended_minutes_per_week` integer.
- `assessor_id` string; `status` `FINAL`. A report is a recommendation; it is not the district’s eligibility decision and is never pushed back as a revised report version.

**IEPRecord** — District-owned current IEP.
- `iep_id`, `student_ref`, `effective_from` date. Opening records: `IEP-2026-108821` for `STU-108821`, effective `2026-08-24`; `IEP-2026-107455` for `STU-107455`, effective `2026-08-24`.
- The brief does not supply IEP end dates, annual-review dates or service-line detail; do not invent them.

**EligibilityDecision** — District-owned local IEP-team decision, separate from the evaluation report.
- Must reference the report ID and report version relied on; records `eligibility`, `primary_category`, `secondary_category` and the district team’s decision date/participants as local fields.
- Never exported as an evaluation-report version and never used to overwrite the assessment team’s report.

**ServiceAuthorization** — District-owned authority for a named related-service window.
- `authorization_id`, `version`, `supersedes_version`; `student_ref`, `iep_id`.
- `authorizing_report_id`, `authorizing_report_version` identifying the evaluation report the IEP team relied on.
- `service_type`, `minutes_per_week` integer, `group_size` integer, `start_date`, `end_date`, `school_code`, `rendering_provider_id`.
- `status` `ACTIVE|WITHDRAWN`.
- The opening authorization `AUTH-2026-0102` names `EVR-2025-0913` version 2 even though the district receives no evaluation report at opening; this is evidence that a historical report reference may exist outside the new import path. Do not require every authorizing report to have arrived through `import_evaluation_report`.

**SessionDocumentation** — Peer-owned therapy session wire received by the district.
- `session_id`, `version`, `supersedes_version`; `authorization_id`, `authorization_version`; `student_ref`, `service_type`, `session_date`.
- `minutes_delivered` integer; `attendance` `PRESENT|ABSENT|MAKEUP`; `group_size` integer; `provider_id`.
- `note_summary` string or null; `status` `FINAL|VOID`.
- A session correction keeps `session_id`, `student_ref` and `session_date` fixed. A wrong session date is handled by exporting that `session_id` as `VOID` with `minutes_delivered` 0 and recording a new `session_id` on the correct date.

**TransportationNeed** — District-owned local record of the IEP team’s transportation determination.
- Carries the student, IEP, school, effective window, days of week, pickup window and accommodations that will populate a transport request.
- The brief does not give it a separate wire form; the exported transport request is the partner-facing representation.

**TransportRequest** — District-owned wire to the transportation carrier.
- `transport_request_id`, `version`, `supersedes_version`; `student_ref`, `iep_id`, `school_code`.
- `effective_from`, `effective_to` calendar dates; `days_of_week` array of `MON|TUE|WED|THU|FRI`.
- `pickup_window_start`, `pickup_window_end` local `HH:MM` strings in America/Chicago.
- `accommodations` array of `WHEELCHAIR_LIFT|ADULT_AIDE|HARNESS|DOOR_TO_DOOR`; `status` `ACTIVE|WITHDRAWN`.

**TransportAttendance** — Peer-owned daily boarding/delivery wire received by the district.
- `attendance_id`, `version`, `supersedes_version`; `transport_request_id`, `transport_request_version`; `student_ref`, `service_date`, `route_code`.
- `boarding_status` `BOARDED|NO_SHOW|ABSENT_EXCUSED`; `delivered_to_school_at` ISO 8601 UTC timestamp; `minutes_on_bus` integer; `status` `FINAL|VOID`.
- The brief describes delivery for `BOARDED`; it does not define whether `delivered_to_school_at` is null or omitted for `NO_SHOW`/`ABSENT_EXCUSED`. Do not invent a delivery time for a non-boarded status.

**Reference/master records** — Student, school and provider records used to validate and populate the above. They are local district master data, not a closed eligibility catalog.

4. **Tools**

The exact handoff operations supplied by the ecosystem are `export_evaluation_referral`, `import_evaluation_report`, `export_service_authorization`, `import_session_documentation`, `import_transport_attendance` and their counterpart readback. Local authoring/list tool names and signatures are left to Draft.

**Evaluation referral authoring**
- Create a draft for a student and school with `grade_level`, `referral_reason`, `suspected_areas`, `consent_received_on` and `case_manager`. Derive `due_by` from the consent date; do not accept an arbitrary due date that contradicts the consent. Require a valid student, valid school code, valid enums and a consent date before export.
- Update or discard an unsent draft. Discarding leaves no wire record and creates no version.
- Export via `export_evaluation_referral`. For a new business ID, assign version 1 and `supersedes_version` null. For a revision or withdrawal, keep the same `referral_id`, increment `version`, set `supersedes_version` to the immediately preceding version, and set `status` `ACTIVE` or `WITHDRAWN`. Refuse to export if the draft is invalid or the named predecessor is not the current version.

**Service authorization authoring**
- Create a draft for a student with a current IEP, the report ID/version the IEP team relied on, `service_type`, `minutes_per_week`, `group_size`, `start_date`, `end_date`, `school_code` and `rendering_provider_id`.
- Preconditions: current IEP for the student; local eligibility decision `ELIGIBLE`; a FINAL evaluation report the team relied on; `start_date` not after `end_date`; valid provider and service codes. Do not authorize services from a `NOT_ELIGIBLE` or unresolved `DEFERRED` report.
- Update or discard an unsent draft.
- Export via `export_service_authorization` with the same version/supersedes discipline as referrals. A withdrawal is a new version with status `WITHDRAWN`; prior compliant sessions remain historical.

**Inbound evaluation report**
- `import_evaluation_report` accepts the exact payload keys. Validate `report_id`, `version` and `supersedes_version`; the named `referral_id`/`referral_version`; matching `student_ref`; `status` `FINAL`; eligibility/category enums; and the corrected `assessments_completed` area-code vocabulary.
- Preserve every received wire value. Currentness is the highest report version received for that `report_id`, not the evaluation date. A later correction is a new version of the same `report_id`.
- An exact duplicate import returns a native error without writing. A report that names an older referral version is still evidence of the referral the assessment team received; do not reject it merely because a newer referral version exists. A report correction does not automatically change the district’s prior local eligibility decision; the team must review the new evidence.
- The illustrative payload’s instrument-name values in `assessments_completed` are not valid under the declared enum. Correct the example to area codes before use; do not accept both vocabularies silently.

**Inbound session documentation**
- `import_session_documentation` accepts the exact payload keys. Validate the authorization ID/version, student, service type and provider; `session_date` within the authorization’s `start_date`/`end_date`; `status` `FINAL|VOID`; attendance enum; integer minutes; nullable note.
- Preserve every version. Currentness is the highest session version received for that `session_id`. A `VOID` current version means no delivered service for that session.
- A session naming an authorization version that was current when the session was documented remains valid even if a later authorization version has since been received. Do not use the highest authorization version at import time as the sole test; the named version must have been received and current at documentation time.
- An exact duplicate import is a native error without a write.

**Inbound transport attendance**
- `import_transport_attendance` accepts the exact payload keys. Validate the transport request ID/version, student, service date within `effective_from`/`effective_to`, the day of week, route, boarding status, UTC delivery timestamp for `BOARDED`, integer `minutes_on_bus`, and `FINAL|VOID`.
- Preserve every version; currentness is the highest attendance version received for that `attendance_id`. A withdrawn current transport request forbids future carriage, but attendance before the withdrawal remains historical.
- An exact duplicate import is a native error without a write.

**Readback**
- Public list/get operations must expose all stored wire values, including superseded versions, by documented lookup arguments. Local database IDs may differ; business IDs and version numbers must remain stable.
- Readback covers referrals, evaluation reports, local eligibility decisions, authorizations, sessions, transport requests, transport attendance, students, IEPs, schools and providers. There are no claim or remittance tools in this environment.

5. **State & Rules**

**Versioning and currentness.** Every versioned wire carries its business ID, an integer `version` starting at 1, and `supersedes_version` naming the immediately preceding version of the same business ID, null only at version 1. Currentness is the highest version received, never the event timestamp; a replaced version never becomes current again. Corrections, revisions and withdrawals are new versions of the same business ID and record type. An exact duplicate import returns a native error without a write. These are supplied contract rules, not source-API behavior.

**Referral timing.** Iowa requires the initial evaluation and eligibility meeting within 60 calendar days of receiving parental consent. See Iowa Admin. Code 281-41.301 and the Iowa IDEA Information guidance on completing an initial evaluation. The opening record fixes the district’s counting convention: consent `2026-09-08` yields `due_by` `2026-11-06`. That is the 60th calendar day if the consent date is counted as day 1. Use `consent_received_on + 59 calendar days` for consistency with the opening record; label this as a simulator/local convention, not a separately verified Iowa calculation. If exclusive counting is used, the legal outer limit is `2026-11-07`; the earlier opening due date is still within the 60-day maximum. A referral revision that changes `consent_received_on` must recompute `due_by` in the new version.

**Referral lifecycle and correction.** A referral begins as an unsent draft; only exported versions exist on the wire. An exported referral is `ACTIVE` or `WITHDRAWN`; a revision or withdrawal is a new version. A wrong school, grade, reason, suspected area, case manager or consent date can be corrected in a new version. A wrong `student_ref` is a mistaken identity, not a data correction: withdraw the erroneous referral and create a new `referral_id` for the correct student rather than rewriting the student on a referral a partner may have acted on.

**Evaluation report and eligibility decision.** Iowa requires a group of qualified professionals and the parent to determine eligibility, and the public agency must provide the evaluation report and eligibility documentation to the parent at no cost (Iowa Admin. Code 281-41.306). In this simulator, the assessment team’s report is a recommendation; the district’s IEP-team eligibility decision is a local record and is never pushed back as a report version. A report correction is new evidence, not an automatic change to the local decision. A service authorization must rest on the district’s `ELIGIBLE` decision, the current IEP and the FINAL report version the team relied on.

**Service authorization authority.** The authorization is the district’s authority for a named service window. It carries `authorizing_report_id` and `authorizing_report_version` for the report the IEP team relied on. Iowa IEP content rules require a statement of services and their anticipated frequency, location and duration (Iowa Admin. Code 281-41.320); the shared authorization captures the service type, weekly minutes, group size, provider and start/end dates. A withdrawn authorization stops future sessions; it does not retroactively invalidate sessions that were compliant when delivered. A later authorization correction does not invalidate an earlier session documented under the version that was then current.

**Session documentation.** The therapy practice may document a session only under the current authorization version it actually received, and must name `authorization_id` and `authorization_version` on every session wire. The district receives the session wire and the note; it never sees the derived encounter claim, and the fiscal agent never sees the note. A session correction keeps `session_id`, `student_ref` and `session_date` fixed; a wrong session date is handled by exporting the same session as `VOID` with `minutes_delivered` 0 and creating a new `session_id` on the correct date. A wrong `student_ref` cannot be rewritten on a session correction; VOID the erroneous session and create a new session for the correct student.

**Transportation.** Transportation is a related service under IDEA when the IEP team determines it is necessary for the student to benefit from special education (34 C.F.R. §300.34). The district’s transportation-need record supplies the request’s effective window, days, pickup window and accommodations. The carrier may not carry a student whose current transport request version is `WITHDRAWN`. A request correction or withdrawal is a new version of the same `transport_request_id`; do not rewrite the student on a request the carrier may have routed. Attendance is reported daily with boarding status, UTC delivery timestamp, route and minutes on bus; currentness is the highest attendance version received.

**Correction and recovery coverage.** Unsent referral and authorization drafts may be discarded without consuming a wire version. A known-wrong sent referral, authorization or transport request is retired by a new version or a new business ID where identity is wrong; it is not forced into a dispatch as if correct. A known-wrong report, session or attendance record is corrected by a new version of the same business ID, with the session-specific fixed-field and wrong-date rules above. A `VOID` session or attendance version is terminal for that version; do not revive a superseded version.

**Opening anomaly.** `EVAL-2026-0041` is `INITIAL_EVALUATION` for `STU-108821`, who also has current `IEP-2026-108821`. The brief does not state that a current IEP bars an initial evaluation; a transferred/provisional IEP or a re-entry after consent revocation could explain it. Preserve the given referral reason and do not add a local precondition that would reject the opening record. If Draft introduces an eligibility precondition, it must reconcile this anomaly first.

**Iowa noncategorical adaptation.** Iowa uses a noncategorical designation and performance domains rather than the five IDEA category labels used by the shared wire. The `primary_category`/`secondary_category` enum is therefore a local reporting adaptation, not a claim that Iowa assigns those categories. Preserve the wire enum; do not invent an extra Iowa category code or a conversion that the brief does not define.

**Downstream exclusion.** Medicaid claims and remittances are outside this environment. The district does not adjudicate claims, does not see `claim_id` or remittance data, and does not exchange `student_medicaid_id`. The therapy practice’s claim is derived from a FINAL, non-voided session and is adjudicated by the fiscal agent; the district only receives session documentation. Iowa’s school-based Medicaid program is IEP-linked and requires documentation and parental consent (Iowa Department of Education, School-Based Medicaid), but those are peer-side obligations, not district tools here.

6. **Reference Data**

Peer-owned mutable records — evaluation reports, session documentation, transport attendance — arrive only through the declared imports. They are not reference tables and must not be seeded as if opening facts. District master records — students, IEPs, eligibility decisions, transportation needs — are local and may be updated through district workflow, not through partner imports. The two opening IEPs and two students are examples, not a closed eligibility catalog.

| Code | Meaning | Used by |
|---|---|---|
| CV-LINCOLN | Lincoln Elementary | Referrals, authorizations, transport requests |
| CV-HOLMES | Holmes Junior High | Referrals, authorizations, transport requests |
| CV-WEST | West High School | Reference only unless a record names it |
| PRV-2241 | J. Patel, speech-language pathologist | Speech authorizations |
| PRV-2246 | L. Nguyen, occupational therapist | OT authorizations |
| STU-108821 | Student with current IEP-2026-108821; grade 4 at CV-LINCOLN on the opening referral | Referrals, IEPs |
| STU-107455 | Student with current IEP-2026-107455 | Authorizations, sessions, transport |
| IEP-2026-108821 | Current IEP effective 2026-08-24 | Referral/anomaly context |
| IEP-2026-107455 | Current IEP effective 2026-08-24 | Authorization and transport |

| Code | Meaning | Used by |
|---|---|---|
| SPEECH | Speech-language service | Authorizations, sessions, reports |
| OCCUPATIONAL_THERAPY | Occupational therapy | Authorizations, sessions, reports |
| PHYSICAL_THERAPY | Physical therapy | Authorizations/reports when used |
| COUNSELING | Counseling | Authorizations/reports when used |
| SPEECH_LANGUAGE | Assessment area | Referral suspected areas, report assessments |
| READING | Assessment area | Referral suspected areas, report assessments |
| WRITTEN_EXPRESSION | Assessment area | Referral suspected areas, report assessments |
| MATH | Assessment area | Referral suspected areas, report assessments |
| ATTENTION | Assessment area | Referral suspected areas, report assessments |
| MOTOR | Assessment area | Referral suspected areas, report assessments |

| Code | Meaning | Used by |
|---|---|---|
| SPECIFIC_LEARNING_DISABILITY | Primary/secondary category | Evaluation reports, local eligibility decisions |
| SPEECH_LANGUAGE_IMPAIRMENT | Primary/secondary category | Evaluation reports, local eligibility decisions |
| OTHER_HEALTH_IMPAIRMENT | Primary/secondary category | Evaluation reports, local eligibility decisions |
| AUTISM | Primary/secondary category | Evaluation reports, local eligibility decisions |
| INTELLECTUAL_DISABILITY | Primary/secondary category | Evaluation reports, local eligibility decisions |
| WHEELCHAIR_LIFT | Transport accommodation | Transport requests |
| ADULT_AIDE | Transport accommodation | Transport requests |
| HARNESS | Transport accommodation | Transport requests |
| DOOR_TO_DOOR | Transport accommodation | Transport requests |

The `days_of_week` values are `MON|TUE|WED|THU|FRI`; boarding statuses are `BOARDED|NO_SHOW|ABSENT_EXCUSED`; session attendance is `PRESENT|ABSENT|MAKEUP`. The district does not need the Medicaid procedure code `92507` or `student_medicaid_id`; those belong to the therapy/claims handoff.

7. **Response Examples**

No public API specification, OpenAPI document, SDK or vendor response schema exists for CedarValleySchools; it is a fictional product. The supplied handoff payloads are the only wire contract. Preserve the opening `EVAL-2026-0041` v1 and `AUTH-2026-0102` v1 values exactly, including `due_by` `2026-11-06`. Do not copy the later illustrative report/session/claim/remittance/transport values into opening state; those are future examples.

The illustrative evaluation report’s `assessments_completed: ["WISC-V","CELF-5"]` is inconsistent with the declared area-code enum. Treat the enum as authoritative and correct that example to area codes; if the product owner intended instrument names, the shared enum must be changed before build. No verified source response envelope, pagination shape or error body exists; leave local list/readback and native duplicate-import error JSON to Draft.