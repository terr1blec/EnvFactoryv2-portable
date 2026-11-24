1. **Direction**  
ClaibornePublicWorks is the county project engineer’s console for the Cumberland Plateau 138-kV Transmission Project. It fills the project-owner seat in CumberlandCultureReview by issuing versioned cultural-resource work orders, tracking the current survey/determination/concurrence/clearance chain, and recording a local construction-release clearance without performing survey, laboratory analysis, SHPO eligibility review, or tribal consultation.

2. **Overview**  
The signed-in operator is the project engineer at Claiborne Public Works (FAC-CPW-01), Scott County, Tennessee, working under institution identifier CUMBERLAND-138KV-2026. The two connected workflows are: (1) draft, version, and export a cultural-resource `WorkOrder` to Cumberland CRM; and (2) intake the current `SurveyReport`, `EligibilityDetermination`, `TribalConcurrence`, and `ClearanceReport` versions and record local project clearance only against a current clearance report. The console does not conduct fieldwork, hold artifacts or samples, order or interpret laboratory analyses, create consultation packages, make SHPO or THPO decisions, or act for the federal agency. The business basis is Section 106 of the National Historic Preservation Act and 36 C.F.R. Part 800; there is no public vendor API specification for a county cultural-resources work-order console, so this is a simulator-local business workflow using the supplied wire contracts, not a reproduction of a vendor endpoint. Live source retrieval was unavailable because the search/extract quota was exhausted; the regulatory citations below are to the eCFR/ACHP sections from established knowledge and were not re-quoted.

3. **Entities**

All received entities preserve the exact wire field names, JSON types, enums, nullability, `version`, and `status` from the supplied contract. The notes below add relationships, local-only fields, and consequences; they do not rename or retype wire fields.

- **Project** — local project-owner record, not a wire.  
  `project_id` = `TNP-138KV-2026-03`; `project_reference_id` = `PROJECT-TNP-138KV-2026-03`; display name = `Cumberland Plateau 138-kV Transmission Project`; county = `Scott County`; state = `Tennessee`; `institution_id` = `CUMBERLAND-138KV-2026`; `time_zone` = `America/New_York`; owner facility reference = `FAC-CPW-01`. Has many route segments, work orders, received reports, and local clearance records.  
  **Identifier reconciliation:** the supplied reference catalog row is keyed `PROJECT-TNP-138KV-2026-03`, while every operational wire and the local project record use `TNP-138KV-2026-03`. Preserve both; do not rewrite the wire `project_id` to the catalog key or treat these as two projects.

- **RouteSegment** — local record.  
  `route_segment_id` = `SEG-SC-07`; `project_id` = `TNP-138KV-2026-03`; display name = `Scott County route segment`; reference row = `SEG-SC-07`. One segment belongs to one project; work orders and received reports name this segment.

- **ReferenceEntry** — stable lookup row.  
  `reference_id`, `reference_type` (`PROJECT`, `SEG`, `FACILITY`), `display_name`, optional `related_business_id`. Only the three rows in §6 are required for this member. A future wire business ID — including a new work-order ID — is not automatically a reference row, and these rows are not a closed local eligibility catalog.

- **WorkOrder** — outbound, versioned wire record.  
  Exact wire fields: `work_order_id` string; `project_id` string; `route_segment_id` string; `survey_type` enum `PHASE_I`, `PHASE_II`, `MONITORING`; `requested_start_date` America/New_York calendar date; `issued_at` timezone-aware instant; `version` integer ≥ 1; `status` enum `ISSUED`, `WITHDRAWN`.  
  Local draft state is unsent and absent from CRM: the draft may carry a local revision number, but it has no wire `version` and no `issued_at` until export. On first export, `version` = 1, `status` = `ISSUED`, and `issued_at` is the current instant. Sent versions are immutable; a correction or withdrawal is a new version with the same `work_order_id`. A correction remains `ISSUED` at the higher version; a withdrawal is `WITHDRAWN`. There is no `CORRECTED` work-order status.

- **ReceivedSurveyReport** — read-only project-owner copy of the exact CRM wire.  
  Exact fields include `survey_report_id`, `work_order_id`, `work_order_version`, `project_id`, `route_segment_id`, `survey_type`, `field_start_date`, `field_end_date`, `findings_summary` free text, `recommendation` enum `NO_HISTORIC_PROPERTIES`, `ELIGIBLE`, `NOT_ELIGIBLE`, `AVOIDANCE`, `DATA_RECOVERY`, `version`, `status` enum `FINAL`, `CORRECTED`, `WITHDRAWN`.  
  A correction preserves `survey_report_id`, `work_order_id`, `work_order_version`, and the field dates while correcting findings or recommendation. A wrong work order, segment, field date — or a work-order version that has since changed — cannot be corrected under the same ID: the report must be `WITHDRAWN` and replaced by a new `survey_report_id`. Cited by determinations and clearance reports.

- **ReceivedEligibilityDetermination** — read-only project-owner copy of the exact SHPO wire.  
  Exact fields include `determination_id`, `survey_report_id`, `survey_report_version`, `project_id`, `route_segment_id`, `determination` enum `NO_HISTORIC_PROPERTIES`, `ELIGIBLE`, `NOT_ELIGIBLE`, `NEEDS_MORE_WORK`, `conditions` string or null, `version`, `status` enum `FINAL`, `CORRECTED`, `WITHDRAWN`.  
  `conditions` null means no conditions; it is not unknown and not an empty string. A correction preserves `determination_id` and binds a new `survey_report_version`. Cited by clearance reports.

- **ReceivedTribalConcurrence** — read-only project-owner copy of the exact THPO wire.  
  Exact fields include `concurrence_id`, `consultation_id`, `consultation_version`, `project_id`, `response` enum `CONCUR`, `OBJECT`, `NO_COMMENT`, `conditions` string or null, `version`, `status` enum `FINAL`, `CORRECTED`, `WITHDRAWN`.  
  A correction preserves `concurrence_id` and binds a new `consultation_version`. Claiborne does not hold the `ConsultationPackage`, so it cannot verify that the cited consultation version was current; it preserves the peer’s assertion and uses the concurrence’s own current version for the clearance chain.

- **ReceivedClearanceReport** — read-only project-owner copy of the exact CRM wire.  
  Exact fields include `clearance_report_id`, `work_order_id`, `work_order_version`, `project_id`, `route_segment_id`, `survey_report_id`, `survey_report_version`, `determination_id`, `determination_version`, `concurrence_id`, `concurrence_version`, `clearance_status` enum `CLEARED`, `CLEARED_WITH_CONDITIONS`, `NOT_CLEARED`, `version`, `status` enum `FINAL`, `CORRECTED`, `WITHDRAWN`.  
  A correction preserves `clearance_report_id` and cites current upstream versions. A different upstream business ID — not merely a newer version of the same ID — requires a new `clearance_report_id` and retirement of the old version. This is the record that gates local project clearance.

- **LocalProjectClearance** — simulator-local record, not a wire and not a Section 106 approval.  
  `local_clearance_id`; `project_id`; `route_segment_id`; `clearance_report_id`; `clearance_report_version`; copied `clearance_status`; `conditions_acknowledged` boolean; `conditions_note` string or null; `recorded_at` timezone-aware instant; `status` local `ACTIVE` or `VOIDED`; `void_reason` null or string; `voided_at` null or instant.  
  Derived readback state is `ACTIVE`, `VOIDED`, or `STALE`; staleness is computed when the cited clearance report is no longer current or any upstream version it cites is no longer current. At most one `ACTIVE` current local clearance exists per project/segment. History is retained; mistaken records are voided, not deleted.

4. **Tools**

These are workflow capabilities, not vendor endpoints. Local tool names, signatures, defaults, pagination, and response envelopes are left to Draft.

**Work-order lifecycle**
- Create a work-order draft from the local project and route segment, capturing `survey_type` and `requested_start_date`. The work-order ID may be operator-assigned or generated; it must be unique among sent work orders. A draft is unsent and must not be visible to CRM.
- Update or discard an unsent draft. Discard removes only the draft; it does not create a wire version.
- Export a work order. Preconditions: project exists; segment belongs to the project; `survey_type` is a valid enum; `requested_start_date` falls within the 2026 field season `2026-04-15` through `2026-10-31` inclusive; the ID is not already used by a sent work order. Effect: assign `issued_at` = current instant, `version` = 1, `status` = `ISSUED`, and emit the exact supplied wire to Cumberland CRM. Refuse invalid or duplicate issuance without writing a sent record.
- Prepare a correction or withdrawal. Correction uses the same `work_order_id`, the next version, and status `ISSUED`; withdrawal uses the same ID, the next version, and status `WITHDRAWN`. Both are permitted only before fieldwork evidence exists. Observable proxy: no imported `SurveyReport` citing that work order. This proxy is a simulator adaptation; the console cannot see CRM’s internal field-start moment. After fieldwork evidence, refuse correction/withdrawal and require a new work order ID for a new survey request.
- A withdrawn work order is terminal for that ID. A replacement requires a new `work_order_id`. The brief does not state field-level restrictions for work-order corrections; recommended local policy is to allow correction of `survey_type` and `requested_start_date`, but require withdrawal plus a new work-order ID if `project_id` or `route_segment_id` is wrong, because the recipient keys the undertaking by `work_order_id`.

**Peer-record intake**
- Import a `SurveyReport`, `EligibilityDetermination`, `TribalConcurrence`, or `ClearanceReport` as the exact supplied wire. Preserve every value, including all cited business IDs and versions. Exact duplicate import — same business ID, same version, identical payload — returns a native error without any write. Same ID and version with a different payload is an integrity error without any write.
- For a `SurveyReport`: require an existing sent `WorkOrder`; require `work_order_version` to be the current version and status `ISSUED`; require project, segment, and `survey_type` to match. Refuse a report citing a withdrawn or superseded work order. A later report version becomes current; prior versions remain readable. A report whose field dates fall outside the season may be preserved but flagged as an exception; do not rewrite peer field dates.
- For an `EligibilityDetermination`: require an existing `SurveyReport`; require `survey_report_version` to be current and not `WITHDRAWN`; require project and segment to match. Preserve `conditions` null versus string. A correction that binds a new survey-report version becomes current; the prior version remains readable.
- For a `TribalConcurrence`: require the local project to match. Preserve `response` and `conditions` exactly. Claiborne cannot verify `consultation_version` because it does not hold the consultation package; do not invent a consultation record or reject solely for that missing local predecessor. A correction that binds a new consultation version becomes current; the prior version remains readable.
- For a `ClearanceReport`: require every cited ID/version to exist locally and to be current: work order current and `ISSUED`; survey report current; determination current; concurrence current. Require project and segment to match all cited records. Refuse stale or inconsistent reports. A correction may update versions of the same upstream IDs, but a different upstream business ID requires a new clearance-report ID and retirement of the old one.

**Handoff-scope note**  
The stated responsibility names survey, determination, concurrence, and clearance reports. The supplied structured handoff table declares only the CRM → Claiborne `ClearanceReport` edge. To avoid requiring peer behavior the table does not state, implement the other three intakes as read-only project-owner copies of the exact peer wire payloads; they add no fields and create no new producer obligation. If the platform permits only declared handoff edges, expose only the `ClearanceReport` import and derive the chain from its cited IDs/versions. The local clearance gate still works, but conditions visibility is reduced. This is a visibility/routing adaptation, not a new wire contract.

**Local project clearance**
- Record local project clearance only against a current `FINAL` or `CORRECTED` `ClearanceReport` for the same project/segment whose `clearance_status` is `CLEARED` or `CLEARED_WITH_CONDITIONS`, and whose cited upstream versions are all current. Refuse a missing report, a `NOT_CLEARED` report, a stale report, or a chain whose current determination is `NEEDS_MORE_WORK`.
- If `clearance_status` is `CLEARED_WITH_CONDITIONS`, require `conditions_acknowledged = true` and a non-empty conditions note or explicit reference to the current determination/concurrence conditions. The report itself carries no conditions text; the operator acknowledges conditions from the current peer records.
- Effect: create an `ACTIVE` local clearance record binding the exact `clearance_report_id` and `clearance_report_version`. No wire is sent, and no peer record is changed. Refuse a second `ACTIVE` current clearance for the same project/segment unless the operator first voids or explicitly supersedes the existing one.
- Void a mistaken local clearance with a reason; set `VOIDED`, retain the record. If a newer clearance-report version or upstream version arrives, the old local clearance becomes `STALE` by derivation; record a new local clearance against the current report rather than editing the old one.

**Readback**
- Readback surfaces for projects, route segments, reference entries, work orders, each received report family, and local clearances. Lookup by business ID and version; return every original wire value plus derived `current`/`stale` flags. All prior versions remain readable. A readback must not mutate state and must not be treated as a refusal or an import.

5. **State & Rules**

**5.1 Authority and role boundaries**  
Section 106 applies to federal undertakings; the federal agency remains responsible for the Section 106 process, with SHPO/THPO consultation, and the applicant may prepare documentation. 36 C.F.R. §§ 800.1–800.8; ACHP, *Section 106 Process*. The brief assigns the SHPO an eligibility-determination record and the THPO a concurrence record; those are ecosystem peer records, not the county engineer’s decisions. The county console must not describe its local clearance as a Section 106 approval.  
The federal nexus for this county transmission project is not specified in the brief; the simulator models the review without naming a federal agency. Do not invent one.  
Artifacts remain with Cumberland CRM; only samples go to Appalachian Archaeometry Lab. Claiborne has no artifact or sample custody, no `SampleOrder`, and no `LabReport` entity. A lab report would not transfer artifacts in any event. Curation obligations are outside this console; see 36 C.F.R. Part 79.  
SHPO eligibility and THPO concurrence are approvals, not fieldwork or sample analysis. They do not substitute for a current `SurveyReport` or `ClearanceReport`, and they do not authorize the county to clear a segment on approvals alone.

**5.2 Opening state**  
Current time is exactly `2026-04-06T13:00:00+00:00` (09:00 America/New_York). ClaibornePublicWorks holds local project `TNP-138KV-2026-03`, route segment `SEG-SC-07`, and the three reference rows. The only shared operational record is `WorkOrder` `CRW-2026-0014` v1, `status` `ISSUED`, `issued_at` `2026-04-06T12:30:00Z`, present at Cumberland CRM and unprocessed; Claiborne holds its sent copy with the same exact values. No `SurveyReport`, `EligibilityDetermination`, `TribalConcurrence`, `ClearanceReport`, or `LocalProjectClearance` exists or has been sent. No work-order draft is pre-created. Unsent records remain with their owner and are not visible to peers. Do not recompute the opening work order’s `issued_at` or treat its earlier timestamp as clock skew.

**5.3 Version and currentness**  
For every business ID, current version is the highest `version`; the predecessor is the immediately lower version. Prior versions remain readable. There is no separate `supersedes` field; do not add one to any wire or readback. `is_current` is a derived readback flag, not a wire field.  
An exact duplicate import is a native error with no write. A higher version is accepted and becomes current. A lower version arriving late may be stored as a prior version but does not become current; it must not overwrite a higher version. A same-ID/same-version payload that differs from the stored record is an integrity error, not a correction.  
`WITHDRAWN` is terminal for that business ID. A replacement uses a new ID — a new `survey_report_id`, a new `clearance_report_id`, or a new `work_order_id`, as applicable.  
A record can be current by its own highest version but stale by reference. Readback must show both dimensions. For example, a `ClearanceReport` v1 can be the highest version of its ID but stale because the SHPO determination it cites has been corrected to v2.

**5.4 Work-order rules**  
`survey_type` is limited to `PHASE_I`, `PHASE_II`, and `MONITORING`; `DATA_RECOVERY` is a survey-report recommendation or consultation type, not a work-order survey type.  
`requested_start_date` is a calendar date in America/New_York and must fall within the 2026 field season `2026-04-15` through `2026-10-31` inclusive. A work order may be issued before the season starts — the opening record is issued 2026-04-06 for a 2026-04-20 start. The brief does not state that the requested start must be on or after the issue date; Draft may add that as a local validation, but it is not a source fact.  
A correction or withdrawal must occur before CRM starts field survey. The console’s only observable evidence is an imported `SurveyReport` citing the work order. If such a report exists, refuse correction/withdrawal. This is a simulator approximation; the console cannot know CRM’s actual field-start moment.  
A work-order correction preserves the `work_order_id` and creates a higher `version` with status `ISSUED`. A withdrawal creates a higher version with status `WITHDRAWN`. A correction cannot change the project or segment under the same ID without making the ID refer to a different undertaking; recommended local policy is withdrawal plus a new ID, but the brief does not expressly forbid a same-ID project/segment change. Mark that as a Draft choice, not a source rule.  
If a work order is corrected to a new version, any `SurveyReport` citing the prior version cannot be corrected to the new version: the survey-report correction rule preserves `work_order_version`. The report must be withdrawn and replaced by a new `survey_report_id`.

**5.5 Survey-report rules**  
A `SurveyReport` may be issued by CRM only from the current `ISSUED` work order it received. Claiborne enforces that on import: a report citing a withdrawn or superseded work-order version is refused as stale.  
A survey-report correction preserves `survey_report_id`, `work_order_id`, `work_order_version`, and `field_start_date`/`field_end_date`; only findings or recommendation may change. A wrong work order, segment, field date, or work-order version requires status `WITHDRAWN` and a new `survey_report_id`.  
`findings_summary` is free text; do not parse it into structured site or sample records. `recommendation` is a closed enum. A report with `recommendation` `AVOIDANCE` or `DATA_RECOVERY` may lead to conditions downstream, but the county gate uses the current `ClearanceReport`, not the recommendation alone.  
Field dates are preserved verbatim. A report whose field dates fall outside the 2026 season is flagged as an exception for review; do not rewrite or reject solely on that basis unless Draft chooses a stricter local validation.

**5.6 Determination rules**  
SHPO may determine only the current `SurveyReport` version it received; the determination names `survey_report_version`. Claiborne refuses a determination citing a non-current or withdrawn survey report.  
A determination correction preserves `determination_id` and binds a new `survey_report_version`. A withdrawal is status `WITHDRAWN` and is terminal. `conditions` null means no conditions; preserve null rather than an empty string.  
A current determination of `NEEDS_MORE_WORK` is inconsistent with a current clearance report that says `CLEARED` or `CLEARED_WITH_CONDITIONS`; refuse local clearance and flag the inconsistency for CRM/SHPO correction. `NOT_ELIGIBLE` and `NO_HISTORIC_PROPERTIES` are not blockers by themselves; the clearance status governs.

**5.7 Concurrence rules**  
THPO may concur only the current `ConsultationPackage` version it received; the concurrence names `consultation_version`. Claiborne does not hold the consultation package, so it cannot verify that version. It accepts the peer’s assertion, preserves it, and uses the concurrence’s own current version in the clearance chain. This is a visibility limitation, not permission to create a consultation record.  
A concurrence correction preserves `concurrence_id` and binds a new `consultation_version`. A withdrawal is terminal. `conditions` null means no conditions.  
The local gate does not re-adjudicate the THPO response. It uses the `ClearanceReport`’s `clearance_status`, because the brief makes the clearance report CRM’s synthesis of the current determination and concurrence. If `clearance_status` is `CLEARED_WITH_CONDITIONS`, the operator must acknowledge the conditions from the current determination and/or concurrence. Do not invent an automatic veto from `OBJECT` when the clearance report says otherwise; do flag the combination for review.

**5.8 Clearance-report rules**  
CRM may issue a clearance report only after receiving the current SHPO determination and current THPO concurrence; the report cites those exact versions. Claiborne validates every citation on import and refuses a report that cites a non-current upstream version.  
A correction preserves `clearance_report_id` and cites current upstream versions. A different upstream business ID requires a new `clearance_report_id` and retirement of the old version. A withdrawal is terminal.  
A clearance report is not a fieldwork substitute: it must cite a current `SurveyReport`, and Claiborne must not record local clearance if the chain lacks one. A clearance report with `NOT_CLEARED` cannot support an active local clearance.

**5.9 Local-clearance rules**  
Local project clearance is the county engineer’s internal construction-release record. It is not a Section 106 approval, does not bind SHPO, THPO, CRM, or the federal agency, and sends no wire. It is recorded only against a current `ClearanceReport` with `CLEARED` or `CLEARED_WITH_CONDITIONS`, with all cited upstream versions current and the current determination not `NEEDS_MORE_WORK`.  
`CLEARED_WITH_CONDITIONS` requires explicit conditions acknowledgment. The conditions text is not on the clearance report; the operator reads it from the current determination and/or concurrence and records a note or reference.  
At most one `ACTIVE` current local clearance exists per project/segment. A new one requires voiding or explicitly superseding the prior active record. A later upstream version makes the old local clearance `STALE` by derivation; the operator records a new one rather than mutating history.  
Mistaken local clearances are voided with a reason and retained. A wrong project/segment on a local clearance is voided and re-recorded; do not edit it in place.

**5.10 Dates, time, and units**  
All calendar dates — `requested_start_date`, `field_start_date`, `field_end_date`, `requested_response_by` — are exact dates in America/New_York, with no time component. Do not convert them to UTC. `issued_at` and `recorded_at` are timezone-aware ISO 8601 instants; readback may normalize equivalent offset spelling while preserving the instant. Do not add clock skew or future-event tolerance. The opening work order’s `issued_at` is earlier than the shared initial time and must remain so.  
The 2026 field season is inclusive `2026-04-15` through `2026-10-31`; it is a hard scheduling input for new work orders. Imported peer field dates are preserved even if they fall outside the season and are flagged, not rewritten.  
The regulation provides 30-day response periods at certain Section 106 steps, including SHPO/THPO response to initiation and objection to an adverse-effect finding (36 C.F.R. §§ 800.3(c)(3), 800.5(c)(1)). Those are not a universal deadline for every consultation. The shared `requested_response_by` field belongs to the `ConsultationPackage`, which Claiborne neither produces nor imports; do not add it to the concurrence or clearance report and do not compute a statutory deadline from it.  
Currency is USD, but Claiborne has no monetary field; do not add fees, costs, or payments.

**5.11 Refusal, duplicate, and recovery paths**  
An exact duplicate wire import is a native error with no write. A same-ID/same-version conflicting import is an integrity error with no write. An import that fails referential or currentness checks is refused with no partial write. A readback or idempotent status query may succeed without writing; that is not a refusal.  
Unsent work-order drafts may be edited or discarded. Sent work orders may be corrected or withdrawn only before fieldwork evidence; after that, a new work-order ID is required. Received peer records cannot be edited or deleted locally; Claiborne can only flag them stale and refuse local clearance. Local clearances are voided and re-recorded, never deleted.  
Caller assertions cannot contradict known predecessor events: a survey report cannot cite a work order Claiborne knows is withdrawn; a determination cannot cite a withdrawn survey report; a clearance report cannot cite an older determination when a newer current determination exists; and a local clearance cannot be recorded against `NOT_CLEARED` or `NEEDS_MORE_WORK`.

6. **Reference Data**

Only three stable rows are required for ClaibornePublicWorks. They identify the project, the route segment, and the owner facility; they do not create a closed eligibility catalog.

| `reference_id` | `reference_type` | `display_name` | Related business ID / use |
|---|---|---|---|
| `PROJECT-TNP-138KV-2026-03` | PROJECT | Cumberland Plateau 138-kV Transmission Project | Operational `project_id` is `TNP-138KV-2026-03`; catalog row key keeps the `PROJECT-` prefix |
| `SEG-SC-07` | SEG | Scott County route segment | Belongs to `TNP-138KV-2026-03` |
| `FAC-CPW-01` | FACILITY | Claiborne Public Works | Owner/operator facility for the project |

No `SITE-SC-142`, `FAC-CCRM-02`, `FAC-SHPO-03`, `FAC-THPO-04`, or `FAC-AAL-05` row is required here: Claiborne does not import site-specific consultation packages, sample orders, lab reports, or agency/facility records that carry those IDs. The material/analysis lookups `CHARCOAL`, `SEDIMENT`, `CERAMIC`, `LITHIC`, `RADIOCARBON`, `RESIDUE`, `XRF`, and `PETROGRAPHY` are also not needed because this member neither creates sample orders nor receives lab reports. `PHASE_I`, `PHASE_II`, and `MONITORING` are wire enum values, not reference rows. A future work-order ID such as `CRW-2026-0015` is an operational record, not a reference row. These rows are stable; do not infer new reference entries from future wire business IDs.

7. **Response Examples**

No public vendor API or verified response schema exists for this county console, and live source retrieval was unavailable. The supplied exact wire payloads for `WorkOrder`, `SurveyReport`, `EligibilityDetermination`, `TribalConcurrence`, and `ClearanceReport` are the authoritative shapes; use them verbatim. Do not add a `supersedes` field, do not add `is_current` to a wire, do not wrap the payload in a local envelope on export, and do not change `project_id` to the reference catalog key.

The opening `WorkOrder` is the only operational record: `CRW-2026-0014` v1, `status` `ISSUED`, `issued_at` `2026-04-06T12:30:00Z`, present at Cumberland CRM and unprocessed. Preserve every value; Claiborne’s sent copy and CRM’s received copy must match. No future `SurveyReport`, `EligibilityDetermination`, `TribalConcurrence`, `ClearanceReport`, or `LocalProjectClearance` is pre-created.

Local readback, list, pagination, and error JSON are simulator-local and left to Draft. They must expose all original wire values and all versions, with derived current/stale flags, without altering the wire contract.