1. **Direction** — FrontierHomeRespiratory: the respiratory-therapy lead’s console at Frontier Home Respiratory (FHR-07), filling the home-setup and clinical-evidence gap in the BHDME-2026 network. It receives Prairie DME Supply’s versioned setup requests and exports versioned FINAL, CORRECTED and VOID setup reports to Black Hills Regional Hospital; it does not own the DME order, payer decision, stock, manufacturer shipment or delivery custody.

2. **Overview** — One signed-in operator, the respiratory-therapy lead, works a home-setup queue for the 2026-27 Black Hills respiratory season. The console becomes active when Prairie DME Supply exports a setup request naming a delivered serial; the operator establishes local patient contact information, schedules an appropriate therapist, records the home visit, device instruction, mask/interface education, patient tolerance and follow-up plan, and exports the clinical report to the hospital. Corrections and voids are new report versions, never silent edits. The console does not verify payer authorization, stock, shipment or delivery custody; those are peer responsibilities. The workflow is grounded in the DMEPOS supplier obligation to instruct the beneficiary in use of the equipment and ensure access to necessary information ([42 CFR §424.57(c)](https://www.ecfr.gov/current/title-42/chapter-IV/subchapter-B/part-424/subpart-B/section-424.57)), and in PAP clinical practice that treats device instruction, interface fitting, tolerance assessment and follow-up as part of PAP care ([AASM 2019 PAP guideline](https://jcsm.aasm.org/doi/10.5664/jcsm.9100); [AARC clinical practice guidelines](https://www.aarc.org/resources/clinical-resources/clinical-practice-guidelines/)). No public vendor API or standard FHIR profile for home respiratory setup visits was verified; the wire contract is the supplied BHDME-2026 contract, and local readback/error shapes are simulator-local.

3. **Entities**

**ReceivedSetupRequest** — Frontier’s immutable copy of each Prairie setup-request wire version; the operational authorization for one home visit for one delivered serial. Fields are exactly the supplied flat wire: `network_id`, `setup_request_id`, `setup_request_version`, `setup_request_status`, `order_id`, `order_version`, `delivery_id`, `delivery_version`, `supplier_id`, `agency_id`, `patient_reference`, `equipment_code`, `serial_number`, `requested_visit_date`, `requested_visit_window`, `setup_instructions`, `requested_at`, `supersedes_version`. Local metadata (`received_at`, `is_current`) stays outside the wire. Versions are retained; the highest `setup_request_version` is current regardless of arrival order. `network_id` is `BHDME-2026`, `agency_id` is `FHR-07`, and `supplier_id` is `PRA-DME-01`. The request carries one `serial_number`, so one request authorizes one serial and one visit; a multi-unit order needs a separate request per serial. The request’s `delivery_id`/`delivery_version` plus serial are Frontier’s matching delivery evidence; no separate Prairie-to-Frontier delivery wire is declared, and Frontier must not invent one. The request does **not** carry patient name, address, phone, caregiver contact or `discharge_date`; those cannot be inferred from the wire.

**PatientContact** — Frontier-local operational record needed to perform a home visit, keyed by `patient_reference`. Consequential fields: `patient_reference`, patient name, phone, delivery street/city/state/postal code, caregiver name/phone, caregiver-present flag, access notes, `updated_at`. It is not a shared reference row and is never exported. No patient contact records are pre-seeded at opening; the operator creates or updates this record from its own patient contact before scheduling. This is a required local capability, not an extension of the setup-request wire.

**SetupVisit** — Frontier-local schedule and completion record for one received setup-request version. Fields: local `visit_id`, `setup_request_id`, `setup_request_version`, `therapist_id`, scheduled date, scheduled window, local schedule status (for example scheduled/completed/cancelled/missed), `completed_at` UTC, actual visit date, patient-agreement or reschedule reason, and cancellation reason. The local schedule is not sent back to Prairie; `setup_request_status` is Prairie-owned and cannot be updated by Frontier’s scheduling action.

**SetupReportDraft** — local unsent working copy for a first report, correction or void. It holds a planned `setup_report_id`, the base report identity/version, purpose, candidate wire values and timestamps. A draft is discardable and never appears on the wire. A known-wrong draft must not be exported.

**SetupReport** — Frontier-authored versioned clinical evidence exported to the hospital. Fields are exactly the supplied flat wire: `network_id`, `setup_report_id`, `setup_report_version`, `setup_report_status`, `setup_request_id`, `setup_request_version`, `order_id`, `order_version`, `agency_id`, `patient_reference`, `visit_date`, `therapist_name`, `therapy_modality`, `device_serial_number`, `patient_tolerance`, `education_completed`, `follow_up_date`, `reported_at`, `supersedes_version`. Local metadata (`exported_at`, `is_current`) stays outside the wire. Versions are retained; the highest report version is current. `agency_id` is `FHR-07`; `patient_tolerance` is `TOLERATED`, `PARTIAL` or `NOT_TOLERATED`. `therapy_modality` must be consistent with the request’s `equipment_code`; for `E0470` the supplied example fixes the value `Bi-level PAP`. `follow_up_date` is required by the contract even when no follow-up is planned; the operator must supply the next planned contact date rather than null.

**Therapist** — Frontier-local staff reference. Fields: `therapist_id`, display name exactly as it should appear in `therapist_name` (for example `Jordan Lee, RRT`), credential, active/inactive status, and effective dates if Draft needs them. A completed visit may be reported by the therapist who performed it even if that therapist is no longer active, provided the local visit record names them.

4. **Tools** — Only two wire operations are fixed by the shared handoff: `import_setup_request` (the 18-key flat payload above) and `export_setup_report` (the 19-key flat payload above). Draft may name local tools freely. The console needs these capabilities:

- **Receive and read setup requests.** Import one supplied wire version verbatim; validate network, agency, supplier, enums, version lineage, equipment code and timestamp; preserve every value; compute currentness by highest version. Exact duplicate import returns a native error and writes nothing. A same-ID/same-version import with different values is a conflicting duplicate and is refused without overwriting. An older version arriving after a newer one is stored but does not become current. Readback must expose every received version through lookup by `setup_request_id`, `order_id`, `patient_reference`, status and `current_only`.

- **Maintain patient contact.** Create or update the Frontier-local contact record keyed by `patient_reference` before scheduling. This is the only source for visit address, phone and caregiver contact; the setup-request wire does not supply them.

- **Schedule, reschedule or cancel the visit.** Select an active therapist and a date/window. Scheduling requires a current setup request in `REQUESTED` or `SCHEDULED`, a patient contact record, and a visit date inside the shared season. The requested date/window is Prairie’s requested slot; scheduling a different slot requires documented patient/caregiver agreement in the local schedule, not a wire change. A current `WITHDRAWN` or `COMPLETED` request blocks new scheduling. Rescheduling updates the local visit; it does not alter the received request.

- **Record visit completion.** Record the actual visit date, therapist, device instruction/education, tolerance and follow-up date only after the visit has occurred. Completion must be at or after the request’s `received_at`; `visit_date` is the America/Denver calendar date of completion. If the request is withdrawn before completion, cancel the visit; if it is withdrawn after completion, the historical visit remains and may still be reported against the request version that was current when the visit occurred.

- **Draft, validate and export the report.** Create a first-report draft, correction draft or void draft; update it; discard it; and preflight it against the cited request/visit. Export writes a new report version and returns the exact wire retained for readback. The first export must be `FINAL` version 1 with `supersedes_version: null`; corrections export `CORRECTED`; voids export `VOID`. `DRAFT` is local-only.

- **Read back reports.** Expose every report version with all wire values, `exported_at` and currentness, filterable by `setup_report_id`, `setup_request_id`, `order_id`, `patient_reference`, status and `current_only`.

- **Read reference data.** Network members, equipment codes, therapist roster and local visit-window definitions.

5. **State & Rules**

**Currentness and import validation.** For one `setup_request_id`, version N supersedes N-1; the highest version is current. Version 1 must have `supersedes_version: null`; version N>1 must set it to N-1. A first version marked `WITHDRAWN` is not a legal withdrawal under the brief’s rule that withdrawal is a new version, so it is refused. `REQUESTED`, `SCHEDULED`, `COMPLETED` and `WITHDRAWN` are the only request-status values; `AM`, `PM` and `EVENING` are the only window values. No wire field may be null. `requested_at` is an ISO 8601 UTC timestamp and cannot be later than the console’s current time. Unknown equipment codes, wrong `network_id`, wrong `agency_id` or wrong `supplier_id` are refused without a write. A request for a visit date outside 2026-09-01 through 2027-03-31 may be preserved for audit but is not schedulable.

**Scheduling authority and evidence.** A setup request authorizes only the named `setup_request_id`/version, patient, order/version, delivery/version, equipment code and serial. A different patient, serial or order version is not covered. Frontier does not hold or verify the payer auth decision, stock, shipment or delivery confirmation; the current setup request is the agency’s operational authorization, and Prairie’s request represents that a serial was delivered. Frontier must not add a discharge-date prerequisite it cannot see, nor require a payer approval record it does not hold. The local schedule must record which request version was current at completion. If a later request correction arrives before the visit, the schedule must be reconciled; if the patient or serial changed, the old schedule is cancelled and the visit is rescheduled only against the new current version. If a correction arrives after the visit, it does not silently rewrite the completed visit or an exported report; the operator reviews whether a corrected report or void is required.

**Report export rules.** A `FINAL` report must cite a held request version, matching `order_id`/`order_version`, matching `patient_reference`, and `device_serial_number` equal to that request version’s `serial_number`. `visit_date` must equal the local completed visit date, and `reported_at` must be the actual export time in UTC, not earlier than completion or request receipt and not in the future. `therapist_name` must match a roster entry who performed the visit. `therapy_modality` must be consistent with the request’s equipment code; `E0470` must be `Bi-level PAP`. `education_completed` may be false; the report still documents what occurred. `patient_tolerance` may be any of the three values, including `NOT_TOLERATED`. `follow_up_date` must be on or after `visit_date`; it may fall after the season end because it is a future clinical plan, but it cannot be null. The report is clinical evidence only: it does not prove delivery, custody, payer approval or billing, and it does not change equipment ownership.

**Correction, void and replacement.** A correction is a new version of the same `setup_report_id`, status `CORRECTED`, with `supersedes_version` equal to the current report version. It must supersede the current version; a stale correction based on an older version is refused. Clinical corrections such as tolerance, education, therapist, follow-up date or a wrong visit date keep the same report identity and add a new `reported_at`. Correcting a wrong patient, serial or order requires matching held setup-request evidence; if the supplier has not corrected the request, the report must be `VOID` and a new report ID used only after correct evidence exists. A `VOID` is a new version, same report ID, status `VOID`, `supersedes_version` equal to the current version, preserving the last active report’s values except status, `reported_at` and `supersedes_version`. A voided report ID is terminal; it is not later corrected. If clinical evidence must be reissued for the same visit, use a new `setup_report_id` with a first `FINAL` version after the old report is voided. Prior versions remain readable in history.

**Withdrawals, stale evidence and mistaken inputs.** A current `WITHDRAWN` setup request blocks new scheduling and any new `FINAL` report. If the visit was completed before the withdrawal was received, the completed visit may still be reported against the request version that was current at completion; the withdrawal is not retroactive to a historical clinical event. If a report was exported for a visit that did not occur, void it rather than leave false evidence. A wrong `patient_reference` or `serial_number` in a received request is never corrected locally; the agency waits for a corrected request version, cancels any affected schedule, and does not visit the wrong patient or set up the wrong device. An unsent report draft may be discarded; a sent wrong report must be corrected or voided.

**Time, season and units.** Calendar dates—`requested_visit_date`, `visit_date`, `follow_up_date`—are evaluated in `America/Denver`. Wire timestamps—`requested_at`, `reported_at`—are ISO 8601 UTC. The shared activity window is 2026-09-01 through 2027-03-31 inclusive; `visit_date` must fall inside it. No clock skew or future-event tolerance is allowed. Proposed local window boundaries, which are a simulator policy and not a source fact: AM 08:00–11:59, PM 12:00–16:59, EVENING 17:00–20:00, all America/Denver. The report wire carries only the visit date, not the window; the local schedule retains the window.

**Refusals and recovery.** Refuse without writing when the request is not current, `WITHDRAWN` or `COMPLETED`; when the patient contact record is missing; when the therapist is not on the roster; when the visit date is outside the season or in the future; when the report’s patient, order, serial, modality or request version does not match the cited request; when `follow_up_date` precedes `visit_date`; when a correction does not supersede the current report version; or when a report is already voided. Correct the input or draft and retry. A stale correction is recovered by reading the current report version and drafting a new correction. A withdrawn request cannot be overridden; the agency waits for a new request version.

6. **Reference Data**

**Network members** — needed to validate wire identities and route readback. Seed only these rows; they are fixed shared reference values.

| member_id | name | roles |
|---|---|---|
| BHDME-2026 | Black Hills DME Network | all members |
| BH-HOSP-01 | Black Hills Regional Hospital | hospital, supplier, payer |
| PRA-DME-01 | Prairie DME Supply | supplier, payer, manufacturer, home health |
| GPA-2026 | Great Plains Advantage | hospital, supplier, payer |
| SUM-DME-04 | Summit DME Manufacturing | supplier, manufacturer |
| FHR-07 | Frontier Home Respiratory | supplier, home health |

**Equipment catalog** — closed network lookup; Frontier needs it to validate the request’s `equipment_code` and derive a consistent modality. `E0302` is catalogued for network completeness but is not a Frontier respiratory setup modality; a request for it may be stored for audit but is not schedulable as a respiratory visit.

| equipment_code | equipment_description | local modality mapping |
|---|---|---|
| E0470 | Bi-level PAP device | Bi-level PAP |
| E1390 | Oxygen concentrator | Oxygen therapy |
| E0601 | CPAP device | CPAP |
| E0302 | Bariatric hospital bed | not a Frontier respiratory setup |

**Visit windows** — local scheduling lookup, not a wire field.

| code | local start | local end |
|---|---|---|
| AM | 08:00 | 11:59 |
| PM | 12:00 | 16:59 |
| EVENING | 17:00 | 20:00 |

**Therapist roster** — local reference; representative rows only. The wire carries `therapist_name`, not a therapist ID.

| therapist_id | display_name | credential | status |
|---|---|---|---|
| FHR-RRT-01 | Jordan Lee, RRT | RRT | active |
| FHR-RRT-02 | Morgan Alvarez, RRT | RRT | active |
| FHR-RRT-03 | Casey Nguyen, RRT | RRT | inactive |

No patient contact rows, setup requests, visits or reports exist at opening; those arise through the declared import, local scheduling and export paths. Patient contact records are operational, not reference data.

7. **Response Examples**

No verified public vendor API response shapes exist for this workflow. The only fixed wire shapes are the shared BHDME-2026 handoff payloads; use the supplied `import_setup_request` and `export_setup_report` payload keys verbatim rather than copying or replacing them with a local envelope. A successful import should preserve every wire value and expose local `received_at`/currentness; a successful report export should preserve every wire value and expose local `exported_at`/currentness. Exact local readback JSON, pagination and error envelopes are left to Draft. An exact duplicate import returns a native error with no write; do not return a success acknowledgment for a duplicate. Do not add vendor response fields, delivery-status fields or payer fields that the contract does not declare.