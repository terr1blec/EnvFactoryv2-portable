1. **Direction**
FrenchBroadVetClinic is the shelter veterinarian’s clinical console for Blue Ridge Animal Shelter (BRAS) in Buncombe County, North Carolina. It fills the clinical-evidence gap between BRAS’s versioned exam request and the shelter’s later placement or transfer decisions: import the request, record the exam and authorized procedures, and export a versioned exam report, including corrections and voids.

2. **Overview**
The signed-in operator is the veterinarian at FBVC-CLINIC. The console owns received exam requests, local clinical encounters/report drafts, and sent exam reports; BRAS is a record counterparty, not a caller. The core workflow is: import `EXR-2026-0016` v1, confirm the current ACTIVE request version, examine the animal, record authorized procedures and findings, and export `exam_report_id` v1 to BRAS. The recovery workflow is: correct a report with a new version, or void it and, where identity or event time was wrong, issue a fresh report under a new business ID.

No commercial product or public API is named for this fictional clinic. Targeted discovery found no public OpenAPI/Swagger or SDK contract for this exact shelter exam-request/exam-report workflow, so no vendor API version, response envelope, pagination, or vendor error code can be verified. The fixed ecosystem wire is the integration contract. The business basis is North Carolina veterinary practice and recordkeeping law and the Association of Shelter Veterinarians’ shelter spay-neuter guidance: the veterinarian must have a veterinarian-client-patient relationship, surgery must meet current practice standards, and the medical record must preserve examination findings, weight, drugs, procedures, vaccinations, and abnormalities ([NC G.S. 90-181(7a)](https://www.ncvmb.org/laws.php#gs90-181); [21 NCAC 66 .0207(b)(9), (12)](http://reports.oah.state.nc.us/ncac/title%2021%20-%20occupational%20licensing%20boards%20and%20commissions/chapter%2066%20-%20veterinary%20medical%20board/21%20ncac%2066%20.0207.html); [ASV 2016 spay-neuter guidelines](https://avmajournals.avma.org/view/journals/javma/249/2/javma.249.2.165.xml); [ASV 2022 shelter standards](https://www.sheltervet.org/guidelines-for-standards-of-care-in-animal-shelters)).

Scope is deliberately narrow: clinical examination, spay/neuter, vaccination, dental and treatment procedures, findings, weight, and a clinical fit-for-adoption opinion. The clinic does not own impound, kennel intake, behavioral evaluation, placement/adoption approval, quarantine orders, rabies testing, rescue transfer, or billing. It has temporary clinical custody only and does not transfer ownership or custody.

At opening `2026-06-15T13:00:00Z`, FBVC holds BRAS’s `EXR-2026-0016` v1, sent and unprocessed; no exam report exists. The contract’s `EXR-2026-0024` and `EXRPT-2026-0019` are future illustrative wires, not opening records, and must not be seeded.

3. **Entities**

### ReceivedExamRequest
The verbatim, versioned inbound wire from BRAS. It is the clinic’s only authority to examine the named animal and perform the listed services. FBVC stores every received version; the highest version is current. The request is owned by BRAS; FBVC does not create, edit, or re-send it.

| Field | Type / values | Consequential meaning |
|---|---|---|
| `exam_request_id` | string | Business ID; stable across versions |
| `version` | integer, starts at 1 | Higher version is current |
| `animal_id` | string | Opaque animal business ID; must match the report |
| `shelter_id` | string; declared value `BRAS` | The authorizing shelter/caretaker |
| `species` | `DOG` / `CAT` / `OTHER` / `BAT` | Carried for clinical context |
| `requested_services` | array of `SPAY_NEUTER` / `VACCINATION` / `HEALTH_CERTIFICATE` / `DENTAL` / `TREATMENT` | Services authorized by this request version |
| `bite_quarantine` | boolean | Context only; FBVC does not own or alter quarantine |
| `requested_at` | ISO 8601 UTC timestamp | Request event time |
| `priority` | `ROUTINE` / `PRIORITY` | Queue context; no SLA is defined |
| `status` | `ACTIVE` / `VOID` | `VOID` retires the request |

All fields are required and non-null. The wire does not carry sex, breed, color, age, microchip, hold type, or hold-release date; the clinic must not invent those values from another system. The opening record is:

`exam_request_id=EXR-2026-0016`, `version=1`, `animal_id=ANI-2026-0175`, `shelter_id=BRAS`, `species=DOG`, `requested_services=[SPAY_NEUTER, HEALTH_CERTIFICATE]`, `bite_quarantine=false`, `requested_at=2026-06-15T12:45:00Z`, `priority=ROUTINE`, `status=ACTIVE`.

### ExamReport
The versioned outbound clinical report from FBVC to BRAS. It is a summary/export, not the clinic’s full medical record. FBVC owns the report; BRAS stores each received version. The report’s own version is independent of `exam_request_version`; it authorizes only the named request ID and version actually received and examined, never a later request version.

| Field | Type / values | Consequential meaning |
|---|---|---|
| `exam_report_id` | string | Business ID; stable across corrections |
| `version` | integer, starts at 1 | Higher version is current |
| `exam_request_id` | string | Must name a received request |
| `exam_request_version` | integer | Must name the version examined |
| `animal_id` | string | Must match the named request |
| `exam_at` | ISO 8601 UTC timestamp | Clinical event time |
| `procedures` | array of `SPAY` / `NEUTER` / `VACCINATION` / `DENTAL` / `TREATMENT` | Procedures actually performed and authorized |
| `findings` | `HEALTHY` / `NEEDS_TREATMENT` / `UNFIT` | Clinical finding category |
| `weight_lb` | decimal pounds | Measured exam weight |
| `fit_for_adoption` | boolean | Clinical opinion only; not adoption approval or custody |
| `status` | `ACTIVE` / `VOID` | `VOID` retires the report business ID |

All fields are required and non-null. No minimum array length is stated; an exam-only report may have an empty `procedures` list, but must not use null. `findings` is a category, not a narrative; the local clinical record holds the narrative. `fit_for_adoption` is not derived automatically from `findings`, and `UNFIT` is not defined by the shared contract as “unfit for adoption,” “unfit for surgery,” or any custody outcome.

### LocalClinicalEncounter / ReportDraft
The clinic’s local, non-wire record of the examination and the source of the report. It may be richer than the wire: attending veterinarian, local encounter ID, request ID/version, animal ID, `exam_at`, weight, physical-exam findings and narrative, procedure detail, anesthetic/drug names with doses and routes, vaccine product/type/dose/route/lot, dental/treatment detail, complications, and the fit opinion. This local detail is needed because the NC rule requires dates and types of vaccinations and all medical and surgical procedures, with records retained three years after the last visit or discharge ([21 NCAC 66 .0207(b)(12)](http://reports.oah.state.nc.us/ncac/title%2021%20-%20occupational%20licensing%20boards%20and%20commissions/chapter%2066%20-%20veterinary%20medical%20board/21%20ncac%2066%20.0207.html)), and ASV guidance calls for physical-exam findings, body weight, drugs/doses/routes, the surgical procedure, and abnormalities in the medical record ([ASV 2016](https://avmajournals.avma.org/view/journals/javma/249/2/javma.249.2.165.xml)). These details stay local unless a field exists in the fixed wire.

An unsent draft is not a peer record. It may be edited or discarded without any wire; it is absent from BRAS until exported.

4. **Tools**

### Fixed handoff operations
- **`import_exam_request`** — receive BRAS’s exact `ExamRequest` wire. It stores every wire value verbatim, makes the highest version current, preserves prior versions, accepts later versions and `VOID`, and creates no exam or report. An exact duplicate import is a native error with no write. A same-version/different-payload import is invalid; a lower version after a higher one must not become current.
- **`export_exam_report`** — send a new, corrected, or voided `ExamReport` to BRAS using the exact report keys. This is the only outbound report handoff; there is no side channel. It must not send a second record with the same `exam_report_id` and `version`.
- **`get_exam_request` / `list_exam_requests`** — public readback by request ID, animal ID, status, and version history, retaining every received wire value, including superseded and `VOID` versions.
- **`get_exam_report` / `list_exam_reports`** — public readback by report ID, request ID, animal ID, status, and version history, retaining every exported wire value.

### Necessary local capabilities
- **Record or save an exam/draft** against a received, current ACTIVE request version: capture `exam_at`, `weight_lb`, `procedures`, `findings`, `fit_for_adoption`, and local clinical detail. This does not write to BRAS.
- **Update or discard an unsent draft**: edit local values or remove the draft without a wire. An exported report cannot be edited in place; it must be corrected through a new version.
- **Prepare a report correction**: create a new `ExamReport` version under the same `exam_report_id` for same-event corrections to procedures, findings, weight, or fit opinion, preserving the original `exam_at`.
- **Prepare a report void**: create a `VOID` version under the same `exam_report_id` to retire the report. `VOID` is terminal for that business ID.
- **Replace an invalid report**: if the animal or `exam_at` was wrong, void the current report and issue a fresh `exam_report_id`; do not “correct” those fields in place.

No tool should create an exam request, place or adopt an animal, set or release quarantine, order rabies testing, transfer rescue custody, or bill/claim. BRAS’s request is the only clinical authorization.

5. **State & Rules**

### Identity, versioning, and currentness
For both wires, the prefixed business ID plus `version` identifies the record; there is no predecessor field. The highest received version is current; prior versions remain in receiver history. A correction or retirement is a new version under the same business ID, and `status=VOID` retires it. A later `ACTIVE` version under a retired ID is invalid resurrection and must be refused; a replacement requires a fresh business ID.

A report’s own `version` is independent of `exam_request_version`. A report v2 may still reference request v1 if v1 was the version actually examined. The report does not authorize a later request version merely because that later version exists.

For an imported request, a later version may correct `requested_services`, `priority`, or `bite_quarantine`, or set `status=VOID`. It may not change the animal identity or event time: `animal_id`, `species`, `shelter_id`, and `requested_at` are not repairable in place. A wrong animal, location, or request time requires the producer to void the request and issue a fresh `exam_request_id`; the clinic should reject a same-ID version that attempts that change.

For a report, same-event corrections to `procedures`, `findings`, `weight_lb`, or `fit_for_adoption` use a new version under the same `exam_report_id` and preserve the original `exam_at`. Changing `animal_id` or `exam_at` in place is prohibited; the clinic must void the current report and issue a fresh `exam_report_id`. A wrong `exam_request_version` may be corrected only if the same clinical event was actually performed under the corrected, received request version and the procedures were authorized; otherwise the report must be voided and a new exam/report performed.

An exact duplicate import returns a native error without any write. A lower version arriving after a higher version is stale and must never become current; retaining it as historical is optional, but it cannot authorize an exam.

### Authority and preconditions
FBVC may examine only against the current ACTIVE request version it has received from BRAS. The declared shelter counterparty is `BRAS`; an unknown `shelter_id` is outside this handoff and should be refused rather than silently accepted.

The report’s `animal_id` must match the request’s `animal_id`. The exam timestamp should not precede the request timestamp; this is a local temporal-consistency rule, not a vendor API rule. The request’s `priority` creates no deadline or SLA.

FBVC has temporary clinical custody only. It cannot transfer ownership, approve adoption, place an animal, set rescue custody, or clear a bite quarantine. `bite_quarantine` is imported context; it does not authorize the clinic to alter quarantine status or report a quarantine release. `fit_for_adoption` is a clinical opinion for BRAS; it is not adoption approval, legal clearance, or custody.

The clinic does not see BRAS’s kennel, hold, placement, or rescue records. It must not infer hold expiry, adoption readiness, or rescue custody from the exam request. `animal_id` is an opaque business ID, not a reference row.

### Clinical content and procedure mapping
The veterinarian performs the examination and remains responsible for the clinical judgment; NC law requires a veterinarian-client-patient relationship in which the veterinarian has assumed responsibility, the caretaker has agreed to follow instructions, and the veterinarian has sufficient knowledge through examination ([NC G.S. 90-181(7a)](https://www.ncvmb.org/laws.php#gs90-181)). ASV guidance calls for a pre-surgical physical examination by a veterinarian or supervised veterinary student, verification of sex/reproductive status where possible, and weight determined as close to surgery as possible ([ASV 2016](https://avmajournals.avma.org/view/journals/javma/249/2/javma.249.2.165.xml)). Surgery must meet current standards for anesthesia, asepsis, life support, monitoring, and recovery ([21 NCAC 66 .0207(b)(9)](http://reports.oah.state.nc.us/ncac/title%2021%20-%20occupational%20licensing%20boards%20and%20commissions/chapter%2066%20-%20veterinary%20medical%20board/21%20ncac%2066%20.0207.html)).

The report’s `procedures` should be limited to services authorized by the current request version. The mapping is:
- `SPAY_NEUTER` authorizes `SPAY` for a female or `NEUTER` for a male, as determined at examination. The request does not carry sex, so the clinic must determine it clinically and must not guess.
- `VACCINATION` maps to `VACCINATION`.
- `DENTAL` maps to `DENTAL`.
- `TREATMENT` maps to `TREATMENT`.
- `HEALTH_CERTIFICATE` has no matching procedure code in the shared vocabulary. Do not invent a code, do not substitute `VACCINATION`, and do not treat the request as proof that a certificate was issued. Certificate issuance, if modeled, is a local/administrative record only; the fixed report wire cannot attest it.

The opening request is exactly this case: it authorizes `SPAY_NEUTER` and `HEALTH_CERTIFICATE`, but the report can record only `SPAY` or `NEUTER` (after sex determination), not a health-certificate procedure. An exam-only or surgery-only report with no health-certificate attestation is the only wire-consistent outcome.

Vaccine product/type, dose, route, lot, and administration detail belong in the local record, not in the wire. The wire’s `VACCINATION` is a generic summary. ASV guidance recommends vaccination and strongly recommends rabies vaccination in accordance with state/local law; the clinic must not encode a rabies result or quarantine decision in the exam report ([ASV 2016](https://avmajournals.avma.org/view/journals/javma/249/2/javma.249.2.165.xml)).

`findings` is a closed category. `UNFIT` is not defined by the shared contract; do not infer adoption denial, euthanasia, or custody from it. `fit_for_adoption` is separately recorded and remains a clinical opinion.

### Report lifecycle, correction, and replacement
A new report starts at `version=1` under a new `exam_report_id` and is exported as `ACTIVE`. A same-event correction is exported as a later `ACTIVE` version under the same ID; BRAS’s current report becomes the higher version, and prior versions remain in history.

A `VOID` report retires the business ID. Do not later send an `ACTIVE` version under that same `exam_report_id`. If a replacement is clinically necessary, use a fresh `exam_report_id`.

If a report was exported and later found to have the wrong animal or wrong `exam_at`, void the current report and issue a fresh report under a new ID. The old version remains as historical evidence but is not the current report.

If BRAS later sends a corrected request version, the clinic must not silently rewrite an existing report to that new request version. The report remains tied to the version actually examined. A new examination under the later request version is a new clinical event and should produce a new report business ID, not a correction of the old report.

If a request is voided after a report was exported, the report is not automatically voided; the clinic must review whether the request was voided for a wrong animal/identity or other reason affecting the clinical record. If the clinical record is invalid, the clinic must void or replace the report through the report’s own versioning. A local change never silently updates BRAS.

An unsent draft may be edited or discarded locally. It is absent from BRAS and needs no wire correction. If a draft consumed a version number, do not reuse that version for a different payload; allocate the next version or a fresh ID according to the Draft’s identity policy, consistent with the ecosystem’s precedent that an unsent draft can consume a version before a later sent version.

### Temporal, units, and reference rules
All wire timestamps are exact ISO 8601 UTC instants. Local calendar dates use America/New_York, with a date deadline expiring at 23:59 local; the exam request and report themselves have no date-only fields. `weight_lb` is decimal pounds. `version` and `exam_request_version` are integers starting at 1. All wire fields are required and non-null. Currency is USD but no monetary field exists in this workflow.

The request’s `requested_at` is the request event time, not the clinic’s receipt time; local receipt time is audit metadata outside the wire. The report’s `exam_at` is the clinical event time, not the export time. No `due_at`, `expires_at`, or `held_until` is part of the clinic’s wire.

### Refusals and recovery
Refuse, without a partial write: unknown/foreign `shelter_id`; unknown or malformed code values; missing or null required fields; non-UTC timestamps; an exact duplicate import; a same-version/different-payload import; a lower version attempting to displace a higher current version; a `VOID` request being used for a new exam; a report referencing a request ID/version FBVC did not receive; a report animal mismatch; an `exam_at` before `requested_at`; an unauthorized procedure; a duplicate `exam_report_id`+`version`; an attempt to resurrect a `VOID` report; and an attempt to repair `animal_id` or `exam_at` in place.

Recovery paths are: import the later request version or `VOID`; discard an unsent draft; export a corrected report version; void the current report and issue a fresh business ID for wrong animal/time; and read back all versions to establish currentness.

### Source/brief gaps
No material conflict with the supplied fixed contracts was found. The following are unresolved or limiting, not a basis for inventing wire fields:
- `HEALTH_CERTIFICATE` is a requested service but has no procedure code; the report cannot attest certificate issuance.
- `UNFIT` is undefined as to its object; it must not be converted into an adoption or custody decision.
- The shared reference allocation mentions hold codes for FBVC, but no FBVC wire carries `hold_type`; the clinic must not invent a hold context from `bite_quarantine`.
- `sex` is not carried on the exam request/report; it is determined clinically for `SPAY`/`NEUTER`.
- The fixed wire is a summary; NC-required vaccine type, drug, and procedure detail belongs in the local clinical record.
- No public API specification exists for this fictional product; no vendor response envelope or error codes are verified.

6. **Reference Data**

### Parties and sites
| Code | Type | Display name / use |
|---|---|---|
| `BCAC` | party | Buncombe County Animal Control; shared reference, not an FBVC counterparty |
| `BRAS` | party | Blue Ridge Animal Shelter; the authorizing shelter |
| `FBVC` | party | French Broad Veterinary Clinic; the clinic |
| `WNCRP` | party | WNC Rescue Partners; shared reference, not an FBVC counterparty |
| `MPHL` | party | Mountain Public Health Laboratory; shared reference, not an FBVC counterparty |
| `BCAC-HQ` | site | Animal-control site; shared reference |
| `BRAS-MAIN` | site | Shelter site; shared reference |
| `FBVC-CLINIC` | site | Clinic site; the signed-in operator’s site |
| `MPHL-LAB` | site | Laboratory site; shared reference |

### Request/report code sets
| Set | Values | Workflow use |
|---|---|---|
| `species` | `DOG`, `CAT`, `OTHER`, `BAT` | Request/report context |
| `sex` | `MALE`, `FEMALE`, `UNKNOWN` | Local exam; needed to choose `SPAY` vs `NEUTER` |
| `priority` | `ROUTINE`, `PRIORITY` | Request queue context; no deadline |
| `requested_services` | `SPAY_NEUTER`, `VACCINATION`, `HEALTH_CERTIFICATE`, `DENTAL`, `TREATMENT` | Import validation and procedure authorization |
| `procedures` | `SPAY`, `NEUTER`, `VACCINATION`, `DENTAL`, `TREATMENT` | Report export |
| `findings` | `HEALTHY`, `NEEDS_TREATMENT`, `UNFIT` | Report export |
| `status` | `ACTIVE`, `VOID` | Currentness and retirement |

`SPAY_NEUTER` is a request-level service; `SPAY`/`NEUTER` are report-level procedures chosen from the examined sex. `HEALTH_CERTIFICATE` has no procedure counterpart. `TREATMENT` is a generic procedure code; diagnosis, drugs, and details remain local.

### Shared hold vocabulary
| Set | Values | FBVC use |
|---|---|---|
| `hold_type` | `STRAY_HOLD`, `BITE_QUARANTINE`, `OWNER_SURRENDER`, `SEIZED` | Shared code set, but no exam-request/report field carries it. Do not infer a hold from `bite_quarantine` or use it to clear/release an animal. |

### Units and identity
| Reference | Value |
|---|---|
| `weight_lb` | decimal pounds |
| `version` | integer starting at 1 |
| Wire timestamps | ISO 8601 UTC |
| Local calendar | America/New_York; date deadline 23:59 local |
| Currency | USD; no monetary field in this workflow |

These values are stable shared reference data, not records recreated per case. The clinic needs party/site, species, priority, requested-services, procedure, finding, and status values for validation and readback. It does not need rabies-result, specimen, transfer-reason, or transfer-decision catalogs for its declared handoffs.

7. **Response Examples**
No verified source response examples exist. FrenchBroadVetClinic is not a named commercial product, and targeted discovery found no public API/OpenAPI/SDK specification for this exact exam-request/exam-report contract. Do not invent a vendor envelope, pagination scheme, or vendor error codes. The fixed wire keys and types are defined in **Entities**; local get/list shapes and error JSON are left to Draft.

The only actual opening request is `EXR-2026-0016` v1, with the complete values listed in **Entities**. The contract’s `EXR-2026-0024` and `EXRPT-2026-0019` are future illustrative examples, not opening events; no exam report exists at opening. The opening request’s `HEALTH_CERTIFICATE` service has no matching report procedure, so Draft must not fabricate one or treat the future example as a completed certificate.