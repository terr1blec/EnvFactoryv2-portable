# CedarBrookFuneralHome — Research Report

## 1. Direction

CedarBrookFuneralHome is the licensed funeral-home custody and disposition-authorization desk for Winooski Valley, Vermont. It fills the missing funeral-home link between the hospital/examiner release, the county disposition permit, and the crematory’s authority to cremate.

## 2. Overview

The signed-in operator is the licensed funeral arranger at Cedar Brook Funeral Home, FAC-FH-014. The environment has two connected workflows. First, the arranger accepts a release of remains from Winooski Valley Medical Center or the Winooski District Medical Examiner Office, or takes a residence/hospice removal into local custody; maintains the next-of-kin authorizing-agent record and the EDRS state file number; and files a versioned disposition permit application with Winooski County Vital Records. Second, when the registrar issues a current CREMATION permit, the arranger issues a versioned cremation authorization to Green Mountain Crematory citing the exact permit, and receives the crematory’s versioned completion. Cedar Brook never decides jurisdiction, issues permits, performs cremation, or files the cremation record.

**Source and API limitation.** The governing source is Vermont law and vital-records practice, not a public vendor API. Vermont Statutes Online (2025 session) supplies the permit, waiting-period, right-to-disposition and fee rules. No public API specification was found for Vermont EDRS, a Vermont town/county vital-records permit system, or a funeral-home case-management product; Passare advertises a public API but no public developer reference or version is available, so no vendor endpoint, JSON envelope, pagination or error shape is verified. The shared handoff payloads are the only fixed wire shapes. [Passare public API note](https://www.passare.com/blog/what-is-a-public-api)

**Scope and exclusions.** One funeral home, its own cases, local agent records, permit applications and cremation authorizations. Death-certificate registration in EDRS, burial/interment, cemetery records, permit-fee remittance, and the crematory-to-registrar cremation-record filing are outside Cedar Brook’s records. No money moves on a wire.

**Source/brief conflicts and adaptations.** Vermont vital records are town-clerk and Department of Health functions, not a county registrar; “Winooski County Vital Records” and its versioned permit-decision wire are simulator adaptations. Vermont’s burial-transit permit, cremation permit and cremation authorization steps are merged into the brief’s single disposition-permit and cremation-authorization model; `permit_number`, `valid_through` and `certified_copies` are simulator controls, not verified Vermont field names. The brief fixes the registrar’s permit fee at USD 15.00, while the current § 5201 snippet states a USD 25.00 fee paid to the Department by the person requesting cremation; because the brief is the fixed world and no money moves, preserve USD 15.00 as a simulator-local fee and do not present it as current Vermont law. The USD 10.00 certified-copy fee is consistent with 18 V.S.A. § 5017 for vital-event certificates, but permit certified copies are not verified. [§ 5201](https://legislature.vermont.gov/statutes/section/18/107/05201) [§ 5017](https://legislature.vermont.gov/statutes/section/18/101/05017)

## 3. Entities

### FacilityReference

Read-only shared reference rows: `facility_id` (string) and `facility_name` (string). Cedar Brook needs FAC-WVM-01 Winooski Valley Medical Center, FAC-MED-03 Winooski District Medical Examiner Office, FAC-FH-014 Cedar Brook Funeral Home, and FAC-CRM-02 Green Mountain Crematory. FAC-CEM-07 Willow Rest Cemetery is registrar-only; do not seed it for Cedar Brook unless a burial workflow is explicitly added.

### DecedentCase

Local arrangement file, keyed by `case_ref` (string, `DEC-YYYY-NNNN`). The hospital allocates `case_ref` for hospital deaths; Cedar Brook allocates it for residence/hospice removals; it is never reused and is preserved verbatim by every holder. Fields: `decedent_name`, `decedent_date_of_birth` (date), `death_date` (date, America/New_York), `death_place_type` (enum), `death_place_facility_id` (nullable; null unless HOSPITAL or HOSPICE_FACILITY), `state_file_number` (local EDRS value, not a reference row), `assigned_arranger_id`, `opened_at` (UTC). One case can have multiple releases, applications, permit decisions, authorizations and completions over time; each family is current by its own id/version, not by a single case-level status. `case_ref` creates no lookup or eligibility.

### ReceivedReleaseOfRemains

The funeral home’s copy of the hospital or examiner release wire, with every wire field preserved exactly. `release_id` + `release_version` identify the record; the highest version is current. `supersedes_version` is null only on version 1. `retired_at` and `retirement_reason` are both null while active and both non-null when retired. `releasing_party_id` plus `authority_type` (HOSPITAL_RELEASE or MEDICAL_EXAMINER_CLEARANCE) distinguish the two producers; `authority_record_id` and `authority_record_version` cite the producer’s hospital release authorization or examiner decision. `implant_flag` is NONE, PACEMAKER or OTHER_IMPLANT. `personal_effects_note` is free text. The release is authority to hand over, not proof that custody changed.

### CustodyEvent (local removal intake)

Local record of the signed physical pickup or the funeral home’s own residence/hospice removal. Fields: `case_ref`; optional `release_id`/`release_version` for release-backed hospital/examiner pickups; `removed_at` (UTC); `removed_from` (facility, residence or hospice); `death_place_type`; `death_place_facility_id`; `received_by_staff_id`; `signed_pickup_evidence`; custody holder is FAC-FH-014. For DEC-2026-0146 the opening custody event is at 2026-03-10T13:05:00Z under REL-2026-0092 v1. A custody event is not a wire and does not make a release current or valid.

### AuthorizingAgentRecord

Cedar Brook’s local next-of-kin/authorizing-agent record. `authorizing_agent_ref` (e.g., NOK-2026-0146), `case_ref`, `full_name`, `contact_note`, `relationship` (SPOUSE, CHILD, PARENT, SIBLING, OTHER), `priority_basis` (written directive/advance directive, spouse, sole child or majority of children, parents, sole sibling or majority, next of kin, guardian, other willing person, or funeral director/crematory operator after attested unsuccessful attempts), `evidence` (ID, signed authorization, attestation), `recorded_at`, `recorded_by_staff_id`. The wire carries only `authorizing_agent_ref` and `authorizing_agent_relationship`; name and contact stay local. The opening record is NOK-2026-0146, relationship CHILD (daughter); the brief gives no name, so none should be invented.

### DispositionPermitApplication

Cedar Brook’s versioned application wire to the registrar, with every wire field preserved. `application_id` + `application_version` identify it; highest version is current; `supersedes_version` is null only on version 1. `record_action` is SUBMIT, CORRECT or WITHDRAW. Fields include `case_ref`, `disposition_type` (BURIAL or CREMATION), `requested_provider_id`/`requested_provider_name`, `state_file_number`, decedent name/DOB, `death_date`, `death_place_type`, nullable `death_place_facility_id`, cited `release_id`/`release_version`, `requested_by_staff_id`, `submitted_at`. Opening: DPA-2026-0217 v1, exported 2026-03-10T13:20:00Z, undecided.

### ReceivedPermitDecision

The registrar’s versioned decision, with every wire field preserved. `permit_id` + `permit_version` identify it; highest version is current. It answers a specific `application_id` + `application_version` and a `disposition_type`; it authorizes only that cited application version and disposition type. `outcome` is ISSUED, DENIED or REVISION_REQUIRED. `outcome_reason` is null when ISSUED and one of INCOMPLETE_CERTIFICATE_FACTS, DISPOSITION_NOT_PERMITTED, MEDICAL_EXAMINER_HOLD, MISSING_RELEASE_REFERENCE, OTHER otherwise. `permit_number` and `valid_through` are null and `certified_copies` is 0 unless ISSUED. `valid_through` is a calendar date in America/New_York. No decision exists at opening.

### CremationAuthorization

Cedar Brook’s versioned authorization to Green Mountain Crematory, with every wire field preserved. `authorization_id` + `authorization_version` identify it; highest version is current; `record_action` is SUBMIT, CORRECT or WITHDRAW. It cites `permit_id`, `permit_version`, `permit_number` and `valid_through`, and carries `case_ref`, decedent name/DOB, `implant_flag`, `container_type` (COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER), `authorizing_agent_ref`, `authorizing_agent_relationship`, `requested_cremation_date` (America/New_York date), `authorized_by_staff_id`, `submitted_at`. No authorization exists at opening.

### ReceivedCremationCompletion

The crematory’s versioned completion wire, with every wire field preserved. `cremation_id` + `cremation_version` identify it; highest version is current. `retired_at` and `retirement_reason` are both null while active and both non-null when retired. It cites `authorization_id`/version and `permit_id`/version, and carries `case_ref`, `retort_id` (CR-01 or CR-02), `id_verification_method` (TWO_PERSON_ID_CHECK or WITNESSED_METAL_TAG), `metal_tag_number`, `started_at`/`completed_at` (UTC), `cremains_weight_grams` (integer grams), `cremains_container_id`, `seal_number`, `cremains_disposition` (RELEASED_TO_FUNERAL_HOME or HELD_AT_CREMETORY), `crematory_operator_id`. No completion exists at opening.

## 4. Tools

No verified vendor endpoints; the following are workflow capabilities. Draft chooses names, signatures and local envelopes.

**Receive a release of remains.** Import the exact handoff payload from either producer. Preserve every value and every version; make the highest `release_version` current; keep retired versions readable. An exact duplicate import is a native error with no write. Import alone does not create custody. Refuse a payload whose `authority_type` does not match its `releasing_party_id` role (hospital release from the hospital; examiner clearance from the examiner office) or whose required authority citation/identity fields are absent. A release for a case with an existing current release is accepted as a new version or a replacement `release_id` according to the producer’s versioning, not silently overwritten.

**Record physical custody / removal intake.** Create the local custody event after the signed pickup or the funeral home’s own residence/hospice removal. Inputs: `case_ref`, release citation when release-backed, `removed_at`, place/type, receiving staff, signed-pickup evidence. Effect: custody holder becomes FAC-FH-014 and the case is available for arrangement. Refuse a release-backed pickup when the cited release is unknown, retired, for a different case/decedent, or not current; for residence/hospice, permit a local intake without inventing a hospital/examiner release. Do not treat a release import as the pickup.

**Maintain the authorizing agent.** Create or supersede the local record with agent ref, name/contact, relationship, priority basis and evidence. Effect: the current agent is the only person who may authorize cremation. Refuse an agent who is not a competent adult with a priority basis under 18 V.S.A. § 5227, or a lower-priority agent without a recorded attestation of unsuccessful attempts to contact higher-priority persons. Do not add the agent’s name to the shared wire.

**Record the state file number.** Store the EDRS `state_file_number` on the case. It is required before a permit application is exported. A corrected state file number is a local field correction; if an application is already filed, use the application correction path described below.

**File a disposition permit application.** Draft, save and export a versioned application. Inputs: case, disposition type, requested provider, state file number, decedent/death facts, active release citation, staff, submission time. Effect: creates/advances the application wire; version 1 is SUBMIT, later versions are CORRECT or WITHDRAW. Refuse export without custody, without a current active release for the same case, without a state file number, with a provider/disposition mismatch, or when the application is closed by an ISSUED permit. An unsent wrong draft is discarded locally, not sent as a correction.

**Import a permit decision.** Preserve the exact decision payload and every version; make the highest `permit_version` current. Validate that it cites a known application and version and the same case/disposition. Effect: the current decision governs; ISSUED supplies `permit_number`, `valid_through` and `certified_copies`; DENIED/REVISION_REQUIRED supplies a reason and null permit fields. If a correction invalidates an ISSUED permit, flag the linked authorization for withdrawal.

**Issue or withdraw a cremation authorization.** Draft, save and export only against a current permit decision whose `outcome` is ISSUED, whose `disposition_type` is CREMATION, and whose cited application/version is the one Cedar Brook filed for this case. Inputs: exact permit citation, decedent, current agent ref/relationship, implant flag, container type, requested cremation date, staff, submission time. Effect: creates/advances the authorization; a later version may CORRECT or WITHDRAW while no completion exists. Refuse if the permit is not current ISSUED, if permit number/valid_through are null, if the requested date is after `valid_through`, if the case/decedent/agent does not match, or if a completion already exists. A change of case_ref, decedent identity or authorizing agent requires withdrawal plus a new `authorization_id`.

**Import a cremation completion.** Preserve the exact completion payload and every version; make the highest `cremation_version` current; keep retired completions readable. Validate the cited authorization/permit and case. Effect: the completion is the funeral home’s terminal disposition evidence. Do not edit it locally; a wrong case/subject/start/completion time is repaired by the crematory retiring the completion and issuing a new `cremation_id`, not by Cedar Brook changing the import.

**Read back.** Support lookup by `case_ref`, `release_id`, `application_id`, `permit_id`, `authorization_id`, `cremation_id`, and current/retired/decision state, with all versions and all retained wire values. Local pagination, error envelopes and database ids are Draft’s choice.

## 5. State & Rules

### 5.1 Currentness and versioning

For every family, the highest integer version of a business id is current; version 1 has `supersedes_version` null; every later version names the version it replaces. A new version does not delete the prior version. An exact duplicate import returns a native error without a write. A same-version payload that differs from the stored payload is not a correction and must not overwrite; treat it as an error/receipt exception. A successful import is a receipt, not a refusal and not an authorization decision. Currentness is per business id: a case may have several applications or permits, and the current authority is the latest current record that satisfies the workflow, not simply the latest row on the case.

### 5.2 Release and custody

Documented Vermont baseline: no body may be buried, entombed, removed or otherwise disposed of without a burial-transit permit; it may be issued by a municipal clerk, county clerk, deputy clerk, licensed Vermont funeral director, registered crematorium owner/manager, or law enforcement officer. The death certificate must be filed, and the permit is issued after the death certificate or preliminary report. The funeral director or authorized person delivers the permit to the cemetery, crematorium or place of donation. [18 V.S.A. § 5201](https://legislature.vermont.gov/statutes/section/18/107/05201) [18 V.S.A. § 5207](https://legislature.vermont.gov/statutes/section/18/107/05207) [VDH Death Registration Manual](https://www.healthvermont.gov/sites/default/files/documents/pdf/HS_VR-Death-Manual.pdf)

Under the shared contract, a hospital may export a release only for a case it referred with a current DECLINED decision, or for a case it never referred, and never while a decision is ACCEPTED or undecided; the examiner releases only under its own current ACCEPTED decision. Cedar Brook does not re-decide those facts; it receives a release wire as the producer’s authorization. The release is not the transfer. Custody changes only at the signed physical pickup recorded locally; for DEC-2026-0146 that is 2026-03-10T13:05:00Z. A retired release cannot establish custody, and a release for the wrong case/decedent must not be used to file an application or authorization. If a release is retired after pickup, the historical custody event remains, but Cedar Brook must obtain a replacement release before relying on that custody for a new application or authorization. A release correction that changes only `implant_flag`, `personal_effects_note` or releasing staff is a new version of the same `release_id`; a wrong `case_ref` or wrong releasing party requires retirement and a new `release_id`.

### 5.3 Authorizing agent and state file

Vermont’s right to disposition runs, absent a written directive, to the person appointed in an advance directive, then spouse, sole surviving child or a majority of children, parents, sole surviving sibling or a majority, next of kin, guardian, any other willing and able person, and finally the funeral director or crematory operator who attests to unsuccessful attempts to contact higher-priority persons. [18 V.S.A. § 5227](https://legislature.vermont.gov/statutes/section/18/107/05227) The local agent record must capture the basis, not just the relationship. The opening daughter is a CHILD and is the current agent for DEC-2026-0146. The state file number is an EDRS value recorded locally; it is not a shared reference row and does not create eligibility.

### 5.4 Permit application and decision

An application requires custody, an active release for the same case (the shared wire field is `release_id`/`release_version`), a state file number, decedent/death facts and a disposition type/provider. The application cites a specific release version; a retired or mismatched release makes the application unusable. Corrections use a new `application_version` of the same `application_id` while no decision exists or while the current decision is REVISION_REQUIRED. A change of decedent identity, `case_ref` or `disposition_type` requires a new `application_id` plus a WITHDRAW version of the old one. An application whose permit is ISSUED is closed. The brief does not define a correction path after a DENIED decision; do not assume one—treat DENIED as not reopenable by a simple new version and let Draft choose a new application or a hold-resolution path.

The current permit decision governs and authorizes only the cited application version and disposition type. A correction keeps the same `permit_id` and `permit_number` while the outcome remains ISSUED; a version that invalidates the permit sets DENIED, `permit_number` and `valid_through` null, `certified_copies` 0, and a non-null reason. A MEDICAL_EXAMINER_HOLD denial requires Cedar Brook to send an authorization WITHDRAW before any cremation starts. A REVISION_REQUIRED decision permits an application correction; it does not authorize cremation. A caller cannot assert an ISSUED permit or custody that the current imported predecessor records do not show.

### 5.5 Cremation authorization and completion

Cedar Brook may issue a cremation authorization only against a current ISSUED CREMATION permit. The authorization must cite the current `permit_id`/`permit_version`, the non-null `permit_number`, and the current `valid_through`; the decedent, case, agent and disposition must match. A cremation started after `valid_through` is outside the crematory’s authority, so Cedar Brook must not request a date after that calendar date and must not export an authorization whose cited permit has expired. If the permit is corrected to a new version that remains ISSUED, check the authorization’s cited `permit_version` against the current version; the brief does not state whether re-citation is required, so Draft must choose and document that behavior. If the correction invalidates the permit, withdraw the authorization while no completion exists. A change of case_ref, decedent identity or authorizing agent requires withdrawal plus a new `authorization_id`; other corrections use a new `authorization_version`. Once a completion exists, the authorization is terminal and cannot be corrected or withdrawn.

Vermont law requires at least 24 hours after death before cremation, in addition to the permit. [18 V.S.A. § 5201](https://legislature.vermont.gov/statutes/section/18/107/05201) The shared records carry `death_date` and `requested_cremation_date` as calendar dates, not a death time, so exact 24-hour arithmetic is not possible for every case. Draft may enforce the conservative rule that the requested date must be later than `death_date` in America/New_York, and leave the precise 24-hour check to the crematory’s `started_at` evidence; do not invent a clock-skew tolerance.

The completion is the funeral home’s terminal disposition evidence. A weight/container/seal correction is a new `cremation_version` with `started_at` and `completed_at` unchanged; a wrong case, subject or start/completion time requires retirement and a new `cremation_id`. The retired record stays readable but no longer evidences current disposition. The crematory files the cremation record directly with the registrar; Cedar Brook has no filing import and cannot verify the registrar’s booking. Its local case may close on completion/cremains receipt, but that is not proof of filing.

### 5.6 Temporal and identity rules

All `*_at` values are ISO 8601 UTC ending in Z; `*_date`, `death_date`, `valid_through` and `requested_cremation_date` are America/New_York calendar dates. Opening is 2026-03-10T14:00:00Z. The examiner decision at 15:10Z, permit decision at 16:45Z, authorization at 18:05Z, examiner release at 2026-03-11T14:00:00Z, and completion/filing on 2026-03-12/13 are later events and must not exist at opening. A wrong case_ref, decedent identity, release, permit citation, agent or time follows the correction/retirement path for that record; never overwrite a received wire or a completed record in place.

### 5.7 Source/brief conflict note

The brief’s permit fee is USD 15.00; the current § 5201 snippet says the person requesting cremation pays the Department USD 25.00. Preserve the brief’s USD 15.00 as the simulator’s local registrar fee; it is not a verified current Vermont fee. Vermont’s actual permit/cremation process is not a county-registrar ISSUED/valid_through decision, and the brief’s single disposition permit is a simulator merge of separate Vermont steps. These are adaptations, not vendor facts.

## 6. Reference Data

| ID | Display name | Cedar Brook use |
|---|---|---|
| FAC-WVM-01 | Winooski Valley Medical Center | Hospital release producer; `death_place_facility_id` for hospital deaths; `facility_id` on referrals received by peers. |
| FAC-MED-03 | Winooski District Medical Examiner Office | Examiner clearance release producer. |
| FAC-FH-014 | Cedar Brook Funeral Home | Own facility/custody holder; local case ownership. |
| FAC-CRM-02 | Green Mountain Crematory | `requested_provider_id` on cremation applications and authorization recipient. |
| FAC-CEM-07 | Willow Rest Cemetery | Registrar-only; do not seed for Cedar Brook unless burial workflow is added. |

Representative local values: staff `FH-ARR-07` (arranger), agent `NOK-2026-0146` (daughter), state file `VT-2026-011482`, case `DEC-2026-0146`. These are records/case values, not reference rows. Fee reference: permit USD 15.00, certified copy USD 10.00 each; collected locally, no wire field. [§ 5017](https://legislature.vermont.gov/statutes/section/18/101/05017)

Closed enums used by Cedar Brook (no member may add values):

- `record_action`: SUBMIT, CORRECT, WITHDRAW.
- `authority_type`: HOSPITAL_RELEASE, MEDICAL_EXAMINER_CLEARANCE.
- `implant_flag`: NONE, PACEMAKER, OTHER_IMPLANT.
- `disposition_type`: BURIAL, CREMATION.
- `death_place_type`: HOSPITAL, RESIDENCE, HOSPICE_FACILITY, OTHER.
- `outcome`: ISSUED, DENIED, REVISION_REQUIRED.
- `outcome_reason`: INCOMPLETE_CERTIFICATE_FACTS, DISPOSITION_NOT_PERMITTED, MEDICAL_EXAMINER_HOLD, MISSING_RELEASE_REFERENCE, OTHER.
- `container_type`: COMBUSTIBLE_CONTAINER, ALTERNATE_CONTAINER.
- `authorizing_agent_relationship`: SPOUSE, CHILD, PARENT, SIBLING, OTHER.
- `id_verification_method`: TWO_PERSON_ID_CHECK, WITNESSED_METAL_TAG.
- `cremains_disposition`: RELEASED_TO_FUNERAL_HOME, HELD_AT_CREMETORY.
- `retort_id`: CR-01, CR-02.

`reportable_criteria`, `jurisdiction`, `declined_reason` and `custody_holder` belong to peer wires and are not Cedar Brook decision fields; preserve them if read, but do not add values.

## 7. Response Examples

No verified vendor API response shapes exist for this member. Passare’s public API is advertised but its developer reference is not publicly available; Vermont EDRS and the fictional county registrar expose no public API in scope. The shared handoff payloads for REL-2026-0092, DPA-2026-0217, PMT-2026-0451, CA-2026-0074, CRM-2026-0061 and CF-2026-0033 are the authoritative fixed wire shapes; use their exact keys and do not add local audit/routing fields. Opening presence is limited to REL-2026-0092 v1 and DPA-2026-0217 v1 (and the local custody/agent/state-file records); the later payloads are illustrative future events, not opening records.

Local readback should return every retained wire value, every version, the computed current version and retirement/decision state, plus local links (case, agent, custody event). Draft defines the JSON, pagination and error envelope. The Vermont burial-transit permit paper form is the closest source artifact: it carries decedent identification, date/place of death, disposition, the signature of the clerk/deputy or funeral director, and a filing instruction to the town clerk by the 10th day of the month following disposition. [Form copy](https://www.vermontfuneral.org/uploads/1/4/0/1/140150276/vt_burial_transit_permit.pdf) Vermont death-registration guidance also states that the funeral director or authorized person delivers the permit to the sexton of the cemetery, crematorium or place of donation. [VDH Death Registration Manual](https://www.healthvermont.gov/sites/default/files/documents/pdf/HS_VR-Death-Manual.pdf)

## 8. Open Items for Draft

- **Residence/hospice permit applications.** The shared wire requires `release_id`/`release_version`, but no peer release exists for a funeral-home removal intake and the brief gives no null meaning. Do not fabricate a hospital/examiner release. Either treat a local removal-intake reference as the cited release and label it simulator-local, or limit permit filing to release-backed cases until clarified.
- **Exact 24-hour wait.** Only calendar dates are available; use a conservative next-day rule or leave precise timing to the crematory.
- **Burial applications.** `disposition_type` includes BURIAL, but Cedar Brook has no cemetery reference (FAC-CEM-07 is registrar-only). Do not invent a cemetery row; cremation is the fully evidenced workflow.
- **Denied applications.** No correction path is defined after DENIED; do not assume a simple new version.
- **Corrected-but-still-ISSUED permit.** The brief does not say whether an existing authorization must be re-versioned to cite a new permit version; choose and document one behavior.
- **Permit validity and certified-copy counts.** These are simulator controls, not verified Vermont semantics.
- **Implant removal.** The completion wire has no implant-removal confirmation; Cedar Brook can carry `implant_flag` but cannot verify removal.
- **Filing visibility.** The crematory files with the registrar; Cedar Brook has no filing import and cannot prove the registrar booked the cremation record.