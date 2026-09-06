# FHIR R4 Patient Portal — `FernwoodPatientPortal`

## 1. Direction
A patient-portal clinical workflow environment that faithfully reproduces the **HL7 FHIR R4 REST API** for one clinic: directory, appointment scheduling (Schedule/Slot/Appointment), encounters, conditions, lab ordering and results (ServiceRequest/Observation/DiagnosticReport), medications and refills (MedicationRequest), allergies (AllergyIntolerance), insurance (Coverage), and portal messaging (Communication). It fills the entirely-uncovered **health** domain with a canonical, normative API surface (unlike the other environments, which composite consumer/consumer-adjacent APIs).

## 2. Overview
`FernwoodPatientPortal` models one community clinic ("Fernwood Clinic") exposing the FHIR R4 REST API at `https://fhir.fernwoodclinic.org/R4`. The patient user is **Amy Shaw** (the authentic US Core `Patient/example`), who manages Type 2 diabetes (ICD-10 **E11.9**). The canonical flow: `search_slots` → `book_appointment` (Slot flips `free`→`busy`, Appointment is `booked`) → `start_encounter` (Appointment → `arrived`, Encounter `arrived`) → `add_condition` (diagnosis, `clinicalStatus=active`) → `order_lab` (ServiceRequest `active`) → `prescribe_medication` (Metformin, RxNorm 6809) → `post_lab_result`/`publish_diagnostic_report` (Observations `final`, DiagnosticReport `final`, ServiceRequest `completed`) → patient views results in `get_portal_dashboard` → `request_refill` (new MedicationRequest with `priorPrescription`). All entities, status codes, and response shapes trace to the FHIR R4 specification (v4.0.1) and its published examples; the portal layer is a deterministic composition over those resources.

## 3. Entities
Every entity is a FHIR R4 resource (field names, types, and cardinality follow the R4 resource definitions); `PortalDashboard`/`InboxMessage` are the portal layer's read-model over those resources. Resources are created with server-assigned `id` strings and the canonical `resourceType` field.

### Patient — `Patient` [FHIR R4 patient.html](http://hl7.org/fhir/R4/patient.html); shape per `Patient/example`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Patient" | discriminator |
| id | string | server-assigned | logical id, e.g. `example` or `pat-amy-shaw` |
| identifier | list | 0..* | e.g. MRN `{use:"usual", type:{coding:[{system:"http://terminology.hl7.org/CodeSystem/v2-0203", code:"MR"}]}, system:"urn:oid:1.2.36.146.595.217.0.1", value:"12345", period:{start:"2001-05-06"}, assigner:{display:"Acme Healthcare"}}` |
| active | boolean | default true | record active flag |
| name | list | 1..*; at least one `use=official` | HumanName: `use` (official/usual/maiden), `family`, `given[]` |
| telecom | list | 0..* | ContactPoint: `system` (phone/email), `value`, `use` (home/work/mobile), `rank` |
| gender | string | male\|female\|other\|unknown | administrative gender |
| birthDate | string | date YYYY-MM-DD | birth date |
| deceasedBoolean | boolean | default false | deceased flag |
| address | list | 0..* | Address: `use`, `line[]`, `city`, `state`, `postalCode`, `period` |
| managingOrganization | Reference | 0..1 | `Organization/{id}` |
| portal_user | boolean | default false | environment flag: true only for the seeded portal account (Amy Shaw) — gates portal tools |

### Practitioner — `Practitioner` [R4 practitioner.html](http://hl7.org/fhir/R4/practitioner.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Practitioner" | |
| id | string | server-assigned | e.g. `example` (Dr Adam Careful), `practitioner-1` (Ronald Bone, MD) |
| identifier | list | 0..* | NPI: `{system:"http://hl7.org/fhir/sid/us-npi", value:"9941339108"}` |
| name | list | 0..1 | HumanName, e.g. given "Ronald", family "Bone", suffix "MD" |
| telecom | list | 0..* | ContactPoint |
| gender | string | 0..1 | male\|female\|other\|unknown |
| qualification | list | 0..* | e.g. `{code:{coding:[{system:"http://terminology.hl7.org/CodeSystem/v2-0360", code:"MD"}]}}` |

### Organization — `Organization` [R4 organization.html](http://hl7.org/fhir/R4/organization.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Organization" | |
| id | string | server-assigned | e.g. `1` "Gastroenterology", `acme-healthcare`, `acme-lab` |
| active | boolean | default true | |
| type | list | 0..* | v3-OrgType coding, e.g. `prov` (healthcare provider), `govt` |
| name | string | 1..1 | display name |
| telecom / address | list | 0..* | contact data |

### HealthcareService — `HealthcareService` [R4 healthcareservice.html](http://hl7.org/fhir/R4/healthcareservice.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "HealthcareService" | |
| id | string | server-assigned | e.g. `hs-gp` |
| providedBy | Reference | 0..1 | `Organization/{id}` |
| category | list | 0..* | e.g. `{coding:[{system:"http://terminology.hl7.org/CodeSystem/service-category", code:"27", display:"General Practice"}]}` |
| type | list | 0..* | e.g. SNOMED `394814009` General practice |
| specialty | list | 0..* | SNOMED specialty codings |
| location | list | 0..* | `Location/{id}` refs |
| availableTime | list | 0..* | `{daysOfWeek:[mon,tue,...], availableStartTime, availableEndTime}` |

### Location — `Location` [R4 location.html](http://hl7.org/fhir/R4/location.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Location" | |
| id | string | server-assigned | e.g. `1` "South Wing, second floor" (Appointment example participant) |
| name | string | 0..1 | e.g. "Fernwood Clinic — Exam 3" |
| address | Address | 0..1 | clinic address |
| physicalType | CodeableConcept | 0..1 | e.g. `{coding:[{code:"ro", display:"Room"}]}` |
| telecom | list | 0..* | |

### Schedule — `Schedule` [R4 schedule.html](http://hl7.org/fhir/R4/schedule.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Schedule" | |
| id | string | server-assigned | e.g. `schedule-drbone` |
| active | boolean | default true | |
| serviceType | list | 0..* | service types offered |
| specialty | list | 0..* | specialties |
| actor | list | 1..* | `Practitioner/{id}` and/or `Location/{id}` refs |
| planningHorizon | Period | 0..1 | e.g. `{start:"2026-01-01", end:"2026-12-31"}` |

### Slot — `Slot` [R4 slot.html](http://hl7.org/fhir/R4/slot.html); shape per `Slot/example`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Slot" | |
| id | string | server-assigned | e.g. `slot-2026-06-10-0900` |
| serviceCategory / serviceType / specialty / appointmentType | list | 0..* | codings; appointmentType uses v2-0276 (`WALKIN`, `ROUTINE`, `FOLLOWUP`) |
| schedule | Reference | 1..1 | `Schedule/{id}` |
| status | string | **busy\|free\|busy-unavailable\|busy-tentative\|entered-in-error** (R4 SlotStatus) | default `free` for seeded slots |
| start / end | string | instant; start < end | slot interval (15–30 min) |
| comment | string | 0..1 | e.g. "Assessments should be performed before requesting appointments in this slot." |

### Appointment — `Appointment` [R4 appointment.html](http://hl7.org/fhir/R4/appointment.html); shape per `Appointment/example`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Appointment" | |
| id | string | server-assigned | |
| status | string | **proposed\|pending\|booked\|arrived\|fulfilled\|cancelled\|noshow\|entered-in-error** (R4 AppointmentStatus) | `booked` on booking |
| class | CodeableConcept | 1..1 | v3-ActCode, e.g. `{coding:[{system:"http://terminology.hl7.org/CodeSystem/v3-ActCode", code:"AMB", display:"ambulatory"}]}` |
| serviceCategory / serviceType / specialty | list | 0..* | codings |
| appointmentType | CodeableConcept | 0..1 | v2-0276, e.g. `FOLLOWUP` "A follow up visit from a previous appointment" |
| reason | list | 0..* | CodeableReference; may point to `Condition/{id}` |
| description | string | 0..1 | e.g. "Discussion on the results of your recent MRI" |
| start / end | instant | start < end; start must be in the future at booking | |
| created | dateTime | server-set | creation time |
| note | list | 0..* | `{text}` |
| patientInstruction | list | 0..* | e.g. "Please avoid excessive travel (specifically flying) before this appointment" |
| basedOn | list | 0..* | `ServiceRequest/{id}` refs |
| subject | Reference | 0..1 | `Patient/{id}` + display |
| participant | list | 1..*; each `{actor, required, status}` | participant `status`: **accepted\|declined\|tentative\|needs-action**; patient, practitioner (type ATND), location participants |

### Encounter — `Encounter` [R4 encounter.html](http://hl7.org/fhir/R4/encounter.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Encounter" | |
| id | string | server-assigned | |
| status | string | **planned\|arrived\|triaged\|in-progress\|onleave\|finished\|cancelled\|entered-in-error\|unknown** (R4 EncounterStatus) | |
| class | CodeableConcept | 1..1 (R4 single object, not array) | v3-ActCode: `AMB` ambulatory, `IMP` inpatient |
| type / serviceType | list | 0..* | SNOMED codings |
| subject | Reference | 0..1 | `Patient/{id}` |
| participant | list | 0..* | `{type:[{coding:[{system:".../v3-ParticipationType", code:"ATND"}]}], individual: Practitioner ref, period}` |
| period | Period | 0..1 | `{start, end}` |
| reasonCode | list | 0..* | codings |
| diagnosis | list | 0..* | `{condition: Reference(Condition/{id}), use:{coding:[{code:"DD", display:"Discharge diagnosis"}]}, rank}` |
| appointment | Reference | 0..1 | `Appointment/{id}` |

### Condition — `Condition` [R4 condition.html](http://hl7.org/fhir/R4/condition.html); shape per `Condition/example`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Condition" | |
| id | string | server-assigned | |
| clinicalStatus | CodeableConcept | 0..1 (required if verificationStatus != entered-in-error) | codesystem `http://terminology.hl7.org/CodeSystem/condition-clinical`: **active\|recurrence\|relapse\|inactive\|remission\|resolved**; default `active` |
| verificationStatus | CodeableConcept | 0..1 | `condition-ver-status`: **unconfirmed\|provisional\|differential\|confirmed\|refuted\|entered-in-error**; default `confirmed` |
| category | list | 0..* | `condition-category`: `encounter-diagnosis` "Encounter Diagnosis", `problem-list-item` |
| severity | CodeableConcept | 0..1 | SNOMED, e.g. `24484000` "Severe" |
| code | CodeableConcept | 1..1 | ICD-10-CM and/or SNOMED coding, e.g. `{coding:[{system:"http://hl7.org/fhir/sid/icd-10-cm", code:"E11.9", display:"Type 2 diabetes mellitus without complications"}]}` |
| bodySite | list | 0..* | SNOMED, e.g. `49521004` "Left external ear structure" |
| subject | Reference | 1..1 | `Patient/{id}` |
| onsetDateTime | dateTime | 0..1 | onset |
| recordedDate | dateTime | server-set | when recorded |
| recorder / asserter | Reference | 0..1 | Practitioner refs |

### Observation — `Observation` [R4 observation.html](http://hl7.org/fhir/R4/observation.html); lab shape per US Core `Observation/blood-glucose`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Observation" | |
| id | string | server-assigned | |
| status | string | **registered\|preliminary\|final\|amended\|corrected\|cancelled\|entered-in-error\|unknown** (R4 ObservationStatus) | `final` for posted results |
| category | list | 0..* | `http://terminology.hl7.org/CodeSystem/observation-category`: `laboratory` "Laboratory", `vital-signs` "Vital Signs" |
| code | CodeableConcept | 1..1 | LOINC: `{coding:[{system:"http://loinc.org", code:"2339-0", display:"Glucose Bld-mCnc"}]}` |
| subject | Reference | 1..1 | `Patient/{id}` |
| encounter | Reference | 0..1 | `Encounter/{id}` |
| effectiveDateTime | dateTime | 0..1 | collection time |
| issued | instant | server-set | when published |
| performer | list | 0..* | lab `Organization/{id}` ref |
| valueQuantity | Quantity | 0..1 | `{value, unit, system:"http://unitsofmeasure.org", code}` (UCUM), e.g. glucose `{value:76.0, unit:"mg/dL", code:"mg/dL"}` |
| referenceRange | list | 0..* | `{low:{value,unit,system,code}, high:{...}, type:{coding:[{system:"http://terminology.hl7.org/CodeSystem/referencerange-meaning", code:"normal", display:"Normal Range"}]}}` |
| interpretation | list | 0..* | e.g. `{coding:[{system:"http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", code:"H", display:"High"}]}` (computed by environment from referenceRange) |

### DiagnosticReport — `DiagnosticReport` [R4 diagnosticreport.html](http://hl7.org/fhir/R4/diagnosticreport.html); shape per `DiagnosticReport/example` (CBC bundle)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "DiagnosticReport" | |
| id | string | server-assigned | |
| status | string | **registered\|partial\|preliminary\|final\|amended\|corrected\|appended\|cancelled\|entered-in-error\|unknown** (R4 DiagnosticReportStatus) | `final` on publish |
| category | list | 0..* | v2-0074, e.g. `HM` (Hematology), `LAB` (Laboratory) |
| code | CodeableConcept | 1..1 | LOINC panel, e.g. `58410-2` "Complete blood count (hemogram) panel - Blood by Automated count" |
| subject / encounter | Reference | 1..1 / 0..1 | Patient / Encounter refs |
| effectiveDateTime / issued | dateTime / instant | server-set | |
| performer | list | 0..* | `Organization/{id}` "Acme Laboratory, Inc" |
| result | list | 0..* | `Observation/{id}` refs |
| conclusion | string | 0..1 | e.g. "Within normal limits." |
| presentedForm | list | 0..1 | `{contentType:"application/pdf", language:"en-AU", data:"<base64>"}` (seeded PDF placeholder) |

### ServiceRequest — `ServiceRequest` [R4 servicerequest.html](http://hl7.org/fhir/R4/servicerequest.html); shape per `ServiceRequest/example`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "ServiceRequest" | |
| id | string | server-assigned | |
| status | string | **draft\|active\|on-hold\|revoked\|completed\|entered-in-error\|unknown** (R4 ServiceRequestStatus) | `active` when ordered |
| intent | string | **proposal\|plan\|order\|original-order\|reflex-order\|filler-order\|instance-order\|option** | `order` |
| category | list | 0..* | SNOMED `103693007` "Diagnostic procedure (procedure)" or `108252007` "Laboratory procedure"; text "Diagnostics Procedure" |
| code | CodeableConcept | 1..1 | LOINC test/panel or SNOMED procedure, e.g. `{coding:[{system:"http://loinc.org", code:"4548-4", display:"Hemoglobin A1c/Hemoglobin.total in Blood"}]}` |
| subject | Reference | 1..1 | `Patient/{id}` |
| encounter | Reference | 0..1 | `Encounter/{id}` |
| occurrenceDateTime | dateTime | 0..1 | when the test should occur |
| authoredOn | dateTime | server-set | |
| requester | Reference | 0..1 | `Practitioner/{id}` |
| performer | list | 0..* | lab `Organization/{id}` |
| reasonCode | list | 0..* | e.g. `{coding:[{system:"http://hl7.org/fhir/sid/icd-10-cm", code:"E11.9"}]}` |

### MedicationRequest — `MedicationRequest` [R4 medicationrequest.html](http://hl7.org/fhir/R4/medicationrequest.html); shape per US Core `MedicationRequest/uscore-mo1`
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "MedicationRequest" | |
| id | string | server-assigned | |
| status | string | **active\|on-hold\|cancelled\|completed\|entered-in-error\|stopped\|draft\|unknown** (R4 MedicationRequestStatus) | `active` when prescribed |
| intent | string | proposal\|plan\|order\|original-order\|reflex-order\|filler-order\|instance-order\|option | `order` |
| medication[x] | CodeableConcept \| Reference | 1..1 | RxNorm coding: `{coding:[{system:"http://www.nlm.nih.gov/research/umls/rxnorm", code:"6809", display:"metformin"}]}`; or `Medication/{id}` ref |
| subject | Reference | 1..1 | `Patient/{id}` |
| encounter | Reference | 0..1 | `Encounter/{id}` |
| authoredOn | dateTime | server-set | |
| requester | Reference | 0..1 | `Practitioner/{id}` |
| dosageInstruction | list | 0..* | `{text:"500 mg PO twice daily", timing:{repeat:{boundsPeriod:{start}}}, route:{coding:[{system:"http://snomed.info/sct", code:"26643006", display:"Oral route"}]}, doseAndRate:[{doseQuantity:{value:500, unit:"mg", system:"http://unitsofmeasure.org", code:"mg"}}]}` |
| dispenseRequest | BackboneElement | 0..1 | `{numberOfRepeatsAllowed: 11, quantity:{value:30, unit:"tablet", ...}, expectedSupplyDuration:{value:30, unit:"days", code:"d"}}` |
| priorPrescription | Reference | 0..1 | `MedicationRequest/{id}` — set on **refill** requests |

### Medication — `Medication` [R4 medication.html](http://hl7.org/fhir/R4/medication.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Medication" | |
| id | string | server-assigned | |
| code | CodeableConcept | 0..1 | RxNorm |
| status | string | active\|inactive\|entered-in-error | default active |
| form | CodeableConcept | 0..1 | e.g. SNOMED `385055001` "Tablet" |
| ingredient | list | 0..* | `{itemCodeableConcept:{coding:[RxNorm]}, strength}` |

### AllergyIntolerance — `AllergyIntolerance` [R4 allergyintolerance.html](http://hl7.org/fhir/R4/allergyintolerance.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "AllergyIntolerance" | |
| id | string | server-assigned | |
| clinicalStatus | CodeableConcept | 0..1 | `allergyintolerance-clinical`: **active\|inactive\|resolved**; default `active` |
| verificationStatus | CodeableConcept | 0..1 | `allergyintolerance-verification`: **unconfirmed\|confirmed\|refuted\|entered-in-error**; default `confirmed` |
| type | string | allergy\|intolerance | default allergy |
| category | list | 0..* | food\|medication\|environment\|biologic |
| criticality | string | low\|high\|unable-to-assess | e.g. high |
| code | CodeableConcept | 0..1 | SNOMED finding/substance, e.g. `{coding:[{system:"http://snomed.info/sct", code:"91936005", display:"Allergy to penicillin (finding)"}]}` |
| patient | Reference | 1..1 | `Patient/{id}` |
| recordedDate | dateTime | server-set | |
| recorder / asserter | Reference | 0..1 | Practitioner refs |
| reaction | list | 0..* | `{manifestation:[{coding:[SNOMED] }], severity: mild\|moderate\|severe, onset}` |

### Coverage — `Coverage` [R4 coverage.html](http://hl7.org/fhir/R4/coverage.html); shape per `Coverage/example` (9876B1)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Coverage" | |
| id | string | server-assigned | |
| identifier | list | 0..* | member id, e.g. `{system:"http://benefitsinc.com/certificate", value:"12345"}` |
| status | string | **active\|cancelled\|draft\|entered-in-error** | default active |
| type | CodeableConcept | 1..1 | v3-ActCode `EHCPOL` "extended healthcare" |
| policyHolder / subscriber / beneficiary | Reference | 0..1 / 1..1 / 1..1 | beneficiary = `Patient/{id}` |
| dependent | string | 0..1 | "0" |
| relationship | CodeableConcept | 0..1 | `{coding:[{code:"self"}]}` |
| period | Period | 0..1 | `{start, end}` |
| payor | list | 1..* | `Organization/{id}` |
| class | list | 0..* | `coverage-class` codings: group, plan, subplan, class, subclass; e.g. `{type:{coding:[{system:"http://terminology.hl7.org/CodeSystem/coverage-class", code:"plan"}]}, value:"B37FC", name:"Full Coverage: Medical, Dental, Pharmacy, Vision, EHC"}` |

### Communication — `Communication` [R4 communication.html](http://hl7.org/fhir/R4/communication.html)
| field | type | constraints / default | description |
|---|---|---|---|
| resourceType | string | "Communication" | |
| id | string | server-assigned | |
| status | string | **preparation\|in-progress\|not-done\|on-hold\|stopped\|completed\|entered-in-error** | `completed` on send |
| category | list | 0..* | portal message category, e.g. appointment reminder, test results, general |
| subject | Reference | 0..1 | Patient ref |
| sent | dateTime | server-set | sent time |
| sender / recipient | list | 0..* / 0..* | `Patient/{id}` / `Practitioner/{id}` refs |
| payload | list | 0..* | `{contentString}` |
| read | boolean | portal-only, default false | portal inbox read flag (not part of the FHIR resource; kept on the portal read-model) |

### PortalDashboard (portal read-model — composition over the above)
| field | type | description |
|---|---|---|
| patient | Patient | the logged-in patient (Amy Shaw) |
| upcoming_appointments | list | Appointments with status booked/arrived, start >= now, sorted by start |
| active_medications | list | MedicationRequests with status active (med display, RxNorm code, dosage, refills remaining) |
| pending_lab_orders | list | ServiceRequests with status active (code, ordered date, status) |
| recent_results | list | DiagnosticReports status final, newest first (code, issued, result count, conclusion) |
| allergies | list | AllergyIntolerance active (code, criticality) |
| coverage | Coverage | beneficiary coverage, active status, period |
| unread_messages | list | Communications not read (category, sent, payload) |
| refill_requests | list | MedicationRequests created via request_refill with priorPrescription (status) |

## 4. Tools
All tools map to FHIR R4 REST operations (`GET/POST/PUT /R4/<Resource>[/id]`) plus portal aggregations. Every tool returns the full resource JSON (see Response Examples); list/search tools return a `Bundle` of `type=searchset`. Errors follow the FHIR `OperationOutcome` shape: `{"resourceType":"OperationOutcome","issue":[{"severity":"error","code":"<code>","diagnostics":"<message>"}]}` with HTTP-ish codes, e.g. `not-found` (404), `invalid` (400), `forbidden` (403), `conflict` (409) (FHIR R4 operationoutcome.html / fhir-codes).

### Directory & patient
- **get_patient** — `GET /Patient/{id}`. Params: `patient_id`. Returns Patient. Errors: `not-found` unknown id.
- **search_patients** — `GET /Patient?name=&birthdate=&gender=`. Params: `name` (string, token-matched against given/family), `birthdate` (date), `gender`, `max_results` (default 10). Returns Bundle searchset with `total` and `entry[].resource` Patient; `search.mode=match`.
- **create_patient** — `POST /Patient`. Params: `name` (list of HumanName), `gender`, `birthDate`, `telecom` (default null), `address` (default null), `identifier` (default null). Server-assigns `id`, sets `active=true`. Returns Patient. Errors: `invalid` for missing name/gender/birthDate.
- **update_patient** — `PUT /Patient/{id}`. Params: `patient_id`, `fields` (dict of editable fields: name, telecom, address, gender, active, deceasedBoolean). Returns updated Patient. Errors: `not-found`.
- **get_practitioner** — `GET /Practitioner/{id}`. Params: `practitioner_id`. Returns Practitioner. Errors: `not-found`.
- **search_practitioners** — `GET /Practitioner?name=`. Params: `name`, `max_results` (10). Returns Bundle searchset.
- **get_organization** — `GET /Organization/{id}`. Params: `organization_id`. Returns Organization. Errors: `not-found`.
- **search_healthcare_services** — `GET /HealthcareService?organization=&servicecategory=`. Params: `organization_id`, `category` (default null), `max_results` (10). Returns Bundle searchset of HealthcareService.

### Scheduling (Schedule/Slot/Appointment)
- **search_schedules** — `GET /Schedule?actor=`. Params: `practitioner_id` (default null), `location_id` (default null). Returns Bundle searchset.
- **get_schedule** — `GET /Schedule/{id}`. Params: `schedule_id`. Returns Schedule. Errors: `not-found`.
- **search_slots** — `GET /Slot?schedule=&status=&start=ge{date}`. Params: `schedule_id`, `status` (default `free`), `start` (date, default null → next 14 days), `max_results` (20). Returns Bundle searchset of free/busy Slots ordered by start.
- **get_slot** — `GET /Slot/{id}`. Params: `slot_id`. Returns Slot. Errors: `not-found`.
- **book_appointment** — `POST /Appointment`. Params: `patient_id`, `slot_id`, `appointment_type` (v2-0276, default `FOLLOWUP`), `reason` (string, default null), `description` (default null), `patient_instruction` (default null), `service_type` (SNOMED, default `394814009` General practice), `practitioner_id` (default null → schedule actor). Behavior: validates slot exists and `status=free`; creates Appointment with `status=booked`, `class=AMB`, `start/end` copied from the Slot, `created=now`, participants: patient (`required=true,status=accepted`), practitioner (ATND, accepted), location (accepted); flips the Slot to `status=busy`; if appointment start is in the past, refuses. Returns Appointment. Errors: `not-found` (slot/patient), `conflict` (slot not free, `diagnostics` "This slot is no longer available"), `invalid` (past start).
- **get_appointment** — `GET /Appointment/{id}`. Params: `appointment_id`. Returns Appointment. Errors: `not-found`.
- **search_appointments** — `GET /Appointment?patient=&date=&status=`. Params: `patient_id`, `date` (default null), `status` (default null), `max_results` (10). Returns Bundle searchset.
- **update_appointment_status** — `PUT /Appointment/{id}`. Params: `appointment_id`, `status` (`arrived|fulfilled|cancelled|noshow`). Behavior (R4 AppointmentStatus transitions): `booked→arrived` allowed at/after `start`; `booked/arrived→fulfilled` allowed only after an Encounter referencing this appointment is `finished`; `booked→cancelled` allowed before `start` and frees the Slot (`free`); `booked→noshow` allowed only after `start`. Returns Appointment. Errors: `not-found`, `invalid` (illegal transition), `conflict` (fulfilled before finished encounter / cancel after start).
- **cancel_appointment** — convenience: `update_appointment_status` to `cancelled`; refuses after `start` with `conflict` ("Appointments cannot be cancelled after the start time").

### Encounter
- **start_encounter** — `POST /Encounter`. Params: `appointment_id`. Behavior: requires Appointment `status=booked` and start <= now; sets Appointment `status=arrived`; creates Encounter `status=arrived`, `class=AMB`, `subject=Patient`, `appointment=Appointment`, participant = attending practitioner (ATND), `period.start=now`. Returns Encounter. Errors: `not-found`, `conflict` (appointment not booked), `invalid` (before start).
- **update_encounter_status** — `PUT /Encounter/{id}`. Params: `encounter_id`, `status` (`in-progress|finished|cancelled`). Behavior (R4 EncounterStatus): `arrived→in-progress`; `in-progress→finished` sets `period.end=now`; any → `cancelled` (cancelling a finished encounter refused). Returns Encounter. Errors: `not-found`, `invalid`.
- **get_encounter** — `GET /Encounter/{id}`. Params: `encounter_id`. Returns Encounter. Errors: `not-found`.
- **search_encounters** — `GET /Encounter?patient=&date=`. Params: `patient_id`, `date`, `max_results` (10). Returns Bundle searchset.

### Clinical (Condition, ServiceRequest, Observation, DiagnosticReport, MedicationRequest, AllergyIntolerance)
- **add_condition** — `POST /Condition`. Params: `patient_id`, `code` (ICD-10-CM code from Reference Data), `category` (default `encounter-diagnosis`), `clinical_status` (default `active`), `severity` (SNOMED, default null), `body_site` (default null), `onset_date` (default null), `encounter_id` (default null). Behavior: creates Condition with `clinicalStatus=active`, `verificationStatus=confirmed`, `recordedDate=now`, `recorder=current practitioner`. Returns Condition. Errors: `invalid` (unknown code), `not-found`.
- **update_condition_status** — `PUT /Condition/{id}`. Params: `condition_id`, `clinical_status` (`active|recurrence|relapse|inactive|remission|resolved`). Behavior: sets clinicalStatus (transitioning out of `resolved`/`remission` back to active refused unless `recurrence`/`relapse`). Returns Condition. Errors: `not-found`, `invalid`.
- **search_conditions** — `GET /Condition?patient=&clinical-status=`. Params: `patient_id`, `clinical_status` (default null). Returns Bundle searchset.
- **order_lab** — `POST /ServiceRequest`. Params: `patient_id`, `code` (LOINC from Reference Data), `encounter_id` (default null), `reason_code` (ICD-10, default null), `performer_id` (default `acme-lab`). Behavior: creates ServiceRequest `status=active`, `intent=order`, `category` = `108252007` Laboratory procedure (or `103693007` Diagnostic procedure for imaging codes), `occurrenceDateTime=now`, `authoredOn=now`, `requester=current practitioner`. Returns ServiceRequest. Errors: `invalid` (unknown LOINC), `not-found`.
- **get_service_request** — `GET /ServiceRequest/{id}`. Params: `service_request_id`. Returns ServiceRequest. Errors: `not-found`.
- **search_service_requests** — `GET /ServiceRequest?patient=&status=`. Params: `patient_id`, `status` (default null). Returns Bundle searchset.
- **post_lab_result** — `POST /Observation`. Params: `service_request_id`, `value` (number), `unit` (default per code), `status` (default `final`), `effective_date` (default now), `interpretation` (default auto from referenceRange: L/H). Behavior: creates Observation `status=final` (or `preliminary` if status param set), `category=laboratory`, `code` from the ServiceRequest's code, `subject` from the ServiceRequest, `encounter` if present, `performer=Organization/acme-lab`, `valueQuantity` with UCUM unit, `referenceRange` from the Reference Data table, `issued=now`. Does **not** complete the ServiceRequest (that happens at `publish_diagnostic_report`). Returns Observation. Errors: `not-found`, `invalid` (value out of plausible range for the test refused), `conflict` (result already posted for that code+request).
- **update_observation_status** — `PUT /Observation/{id}`. Params: `observation_id`, `status` (`amended|corrected|cancelled|entered-in-error`). Behavior (R4 ObservationStatus): only `final` → `amended|corrected`; any → `cancelled|entered-in-error`. Returns Observation. Errors: `not-found`, `invalid`.
- **get_observation** — `GET /Observation/{id}`. Params: `observation_id`. Returns Observation. Errors: `not-found`.
- **search_observations** — `GET /Observation?patient=&code=&date=`. Params: `patient_id`, `code` (LOINC), `date`, `max_results` (20). Returns Bundle searchset ordered by effectiveDateTime desc.
- **publish_diagnostic_report** — `POST /DiagnosticReport`. Params: `service_request_id`, `conclusion` (string, default null). Behavior: collects all `final` Observations for the ServiceRequest; if none, refuses `conflict` ("No final results to report"); creates DiagnosticReport `status=final`, `code` = ServiceRequest code (or panel `58410-2` if the request was the CBC panel), `category=LAB`/`HM` per code, `result[]` = the Observations, `issued=now`, `performer=acme-lab`, `presentedForm` = generated PDF placeholder; then sets the ServiceRequest `status=completed`. Returns DiagnosticReport. Errors: `not-found`, `conflict` (no final results), `invalid` (report already published for request).
- **get_diagnostic_report** — `GET /DiagnosticReport/{id}`. Params: `diagnostic_report_id`. Returns DiagnosticReport. Errors: `not-found`.
- **search_diagnostic_reports** — `GET /DiagnosticReport?patient=&date=`. Params: `patient_id`, `date`, `max_results` (10). Returns Bundle searchset.
- **prescribe_medication** — `POST /MedicationRequest`. Params: `patient_id`, `medication_code` (RxNorm RXCUI), `dosage_text` (e.g. "500 mg PO twice daily"), `quantity` (number, default 30), `quantity_unit` (default "tablet"), `days_supply` (default 30), `refills` (int ≥ 0, default 11), `encounter_id` (default null), `practitioner_id` (default null). Behavior: creates MedicationRequest `status=active`, `intent=order`, `medicationCodeableConcept` with RxNorm coding, `authoredOn=now`, `requester=practitioner`, `dosageInstruction[0]={text, timing, route:"26643006" Oral route, doseAndRate}`, `dispenseRequest={numberOfRepeatsAllowed: refills, quantity:{value,unit}, expectedSupplyDuration:{value: days_supply, unit:"days", code:"d"}}`. Returns MedicationRequest. Errors: `invalid` (unknown RxNorm code), `not-found`.
- **update_medication_status** — `PUT /MedicationRequest/{id}`. Params: `medication_request_id`, `status` (`on-hold|completed|stopped|cancelled`). Behavior (R4 MedicationRequestStatus): only `active` → `on-hold|completed|stopped|cancelled`; `on-hold` → `active` allowed; `stopped|cancelled|completed` are terminal. Returns MedicationRequest. Errors: `not-found`, `invalid`.
- **request_refill** — `POST /MedicationRequest` (refill). Params: `medication_request_id`. Behavior: requires the referenced request `status=active` and `dispenseRequest.numberOfRepeatsAllowed > 0`; creates a **new** MedicationRequest with `status=active`, `intent=order`, same `medicationCodeableConcept`/`subject`/`dosageInstruction`, `priorPrescription=Reference(original)`, and `dispenseRequest.numberOfRepeatsAllowed = original - 1` (refills consumed on the new request). Returns the new MedicationRequest with `prior_prescription` set. Errors: `not-found`, `conflict` ("No refills remain on this prescription"), `conflict` ("Prescription is not active; request a new prescription").
- **get_medication_request** — `GET /MedicationRequest/{id}`. Params: `medication_request_id`. Returns MedicationRequest. Errors: `not-found`.
- **search_medication_requests** — `GET /MedicationRequest?patient=&status=`. Params: `patient_id`, `status` (default null). Returns Bundle searchset.
- **add_allergy** — `POST /AllergyIntolerance`. Params: `patient_id`, `code` (SNOMED from Reference Data), `category` (default `medication`), `criticality` (default `high`), `type` (default `allergy`), `reaction` (default null). Behavior: creates AllergyIntolerance `clinicalStatus=active`, `verificationStatus=confirmed`, `recordedDate=now`. Returns AllergyIntolerance. Errors: `invalid` (unknown code), `not-found`.
- **update_allergy_status** — `PUT /AllergyIntolerance/{id}`. Params: `allergy_id`, `clinical_status` (`active|inactive|resolved`). Returns AllergyIntolerance. Errors: `not-found`, `invalid`.
- **search_allergies** — `GET /AllergyIntolerance?patient=&clinical-status=`. Params: `patient_id`, `clinical_status` (default null). Returns Bundle searchset.

### Coverage
- **get_coverage** — `GET /Coverage/{id}`. Params: `coverage_id`. Returns Coverage. Errors: `not-found`.
- **search_coverage** — `GET /Coverage?beneficiary=`. Params: `patient_id`. Returns Bundle searchset of Coverage where beneficiary = patient.

### Portal (Communication + dashboard)
- **send_message** — `POST /Communication`. Params: `patient_id`, `category` (appointment-reminder|test-results|general, default general), `content` (string), `recipient_id` (Practitioner, default null). Behavior: creates Communication `status=completed`, `sent=now`, `sender=Patient/{patient_id}`, `recipient=Practitioner/{recipient_id}`, `payload=[{contentString}]`, portal `read=false`. Returns Communication. Errors: `not-found`, `invalid` (empty content).
- **list_messages** — `GET /Communication?recipient=&sent=`. Params: `patient_id`, `max_results` (20). Returns Bundle searchset of Communications sent by or to the patient, newest first, each with the portal `read` flag.
- **mark_message_read** — `PUT /Communication/{id}` (portal). Params: `communication_id`, `read` (boolean). Sets the portal read flag. Returns Communication. Errors: `not-found`.
- **get_portal_dashboard** — `GET` portal aggregate. Params: `patient_id`. Behavior: composes `PortalDashboard` from the patient's FHIR resources (upcoming appointments, active medications with refills remaining, pending lab orders, recent final DiagnosticReports, allergies, coverage, unread messages, refill requests). Returns PortalDashboard. Errors: `not-found`; `forbidden` if patient_id is not the seeded portal user (Amy Shaw).

## 5. State & Rules

### Resource lifecycles (FHIR R4 status codes, enforced as state machines)
- **Appointment** (R4 AppointmentStatus): `proposed → pending → booked → arrived → fulfilled`; `booked → cancelled` (before start; frees Slot to `free`); `booked → noshow` (only after start); any → `entered-in-error`. `fulfilled` requires the linked Encounter to be `finished`.
- **Slot** (R4 SlotStatus): seeded `free`; `free → busy` on booking; `busy → free` on appointment cancel; `free → busy-unavailable` for blocked intervals; `entered-in-error` not seeded but accepted on update.
- **Encounter** (R4 EncounterStatus): `planned → arrived → triaged → in-progress → onleave → finished`; any → `cancelled`; `entered-in-error`. `arrived` can only be created from a `booked` Appointment at/after its start.
- **Observation** (R4 ObservationStatus): `registered → preliminary → final`; `final → amended|corrected`; any → `cancelled|entered-in-error`. `interpretation` (L/H/N) is derived deterministically from the Reference Data referenceRange.
- **DiagnosticReport** (R4 DiagnosticReportStatus): `registered → partial|preliminary → final → amended|corrected`; any → `cancelled|entered-in-error`. Publishing `final` marks the originating ServiceRequest `completed`.
- **ServiceRequest** (R4 ServiceRequestStatus): `draft → active → completed`; `active → on-hold|revoked`; `completed|revoked` terminal; `entered-in-error`. `order_lab` creates `active`.
- **MedicationRequest** (R4 MedicationRequestStatus): `draft → active`; `active → on-hold|completed|stopped|cancelled`; `on-hold → active`; `stopped|cancelled|completed` terminal. Refills never alter the original request; each refill creates a new `active` request with `priorPrescription`.
- **Condition** clinicalStatus: `active → inactive|remission|resolved`; `inactive → active`; `resolved/remission → recurrence|relapse`; verificationStatus `unconfirmed → confirmed|refuted`.
- **AllergyIntolerance** clinicalStatus: `active → inactive|resolved`; verificationStatus `unconfirmed → confirmed|refuted`.
- **Coverage** status: `active|cancelled|draft|entered-in-error` (read-mostly in this environment).

### Cross-entity rules
- A patient can only book slots on Schedules whose `actor` includes the selected practitioner; the Slot's `status` must be `free`.
- `book_appointment` copies the Slot's `start/end` into the Appointment; the Slot records no direct reference (per R4, the Appointment's `participant` links actors; the slot is tracked by its status).
- `start_encounter` requires `Appointment.status=booked`; on success the Appointment becomes `arrived`. `update_appointment_status(fulfilled)` requires a `finished` Encounter with `encounter.appointment = appointment_id`.
- `publish_diagnostic_report` requires ≥1 `final` Observation referencing the ServiceRequest; it flips the ServiceRequest to `completed` and links `result[]`.
- `request_refill` requires the original request `active` and `dispenseRequest.numberOfRepeatsAllowed > 0`; the new request's `numberOfRepeatsAllowed = original − 1`. Original `active` requests with 0 refills remain visible as active but are not refillable.
- Portal tools (`get_portal_dashboard`, `list_messages`, `mark_message_read`) only operate on the seeded portal user; other patients' data is reachable via the FHIR search/read tools (mimicking a practitioner view).

### Temporal rules (simulated clock, same pattern as SmartHomeShoppingSetup order shipment)
- Slots are seeded over the next 14 days in 15/30-minute increments during clinic hours (Mon–Fri 09:00–17:00, America/Los_Angeles).
- `book_appointment` refuses past starts; `arrived`/`noshow` only at/after `start`.
- Lab turnaround (observable via `get_observation`/`search_observations`): a ServiceRequest ordered at time T produces its result as `registered` immediately, `preliminary` after 1 simulated day, and the environment makes results `final` after the code-specific turnaround: glucose/CBC/HbA1c 1 day, cholesterol/creatinine/BUN 2 days. `get_portal_dashboard` only surfaces `final` results.
- `issued` on Observation/DiagnosticReport = the time the result became final.

## 6. Reference Data
All codes verified against LOINC, RxNav/RxNorm, ICD-10-CM (icd10data.com/AAPC), SNOMED CT (EVS/BioPortal/SNOMED Allergy IG), and FHIR R4 examples.

### LOINC lab/vital catalogue (with UCUM units and reference ranges)
| code | display | unit (UCUM) | low | high | source |
|---|---|---|---|---|---|
| 2339-0 | Glucose Bld-mCnc | mg/dL | 40.0 | 109.0 | [US Core Observation/blood-glucose](https://www.hl7.org/fhir/us/core/Observation-blood-glucose.json.html) |
| 4548-4 | Hemoglobin A1c/Hemoglobin.total in Blood | % | 4.0 | 5.6 | [LOINC 4548-4](https://loinc.org/4548-4); Huntsville HH Lab |
| 59261-8 | Hemoglobin A1c/Hemoglobin.total standardized (IFCC) | mmol/mol | 20 | 42 | [LOINC 59261-8](https://loinc.org/59261-8) |
| 2093-3 | Cholesterol [Mass/volume] in Serum or Plasma | mg/dL | (no low) | 200 | [LOINC 2093-3](https://loinc.org/2093-3); Mayo Clinic "desirable < 200" |
| 2951-2 | Sodium [Moles/volume] in Serum or Plasma | mmol/L | 135 | 145 | [LOINC 2951-2](https://loinc.org/2951-2) (EBMcalc mapping) |
| 2823-3 | Potassium [Moles/volume] in Serum or Plasma | mmol/L | 3.5 | 5.0 | [LOINC 2823-3](https://loinc.org/2823-3) |
| 2160-0 | Creatinine [Mass/volume] in Serum or Plasma | mg/dL | 0.6 | 1.2 | [LOINC 2160-0](https://loinc.org/2160-0) (EBMcalc mapping) |
| 3094-0 | Urea nitrogen [Mass/volume] in Serum or Plasma | mg/dL | 7 | 20 | LOINC 3094-0 |
| 1742-6 | Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma | U/L | 7 | 56 | LOINC 1742-6 |
| 1920-8 | Aspartate aminotransferase [Enzymatic activity/volume] in Serum or Plasma | U/L | 10 | 40 | LOINC 1920-8 |
| 718-7 | Hemoglobin [Mass/volume] in Blood | g/L | 135 | 180 | [DiagnosticReport/example](http://hl7.org/fhir/R4/diagnosticreport-example.json.html) CBC table |
| 4544-3 | Hematocrit [Volume fraction] of Blood | % | 38 | 52 | DiagnosticReport/example CBC table (0.38–0.52) |
| 6690-2 | Leukocytes [#/volume] in Blood | 10*9/L | 4.0 | 11.0 | DiagnosticReport/example CBC table |
| 777-3 | Platelets [#/volume] in Blood | 10*9/L | 150 | 450 | DiagnosticReport/example CBC table |
| 58410-2 | Complete blood count (hemogram) panel - Blood by Automated count | (panel) | — | — | DiagnosticReport/example |
| 29463-7 | Body Weight | lb_av | — | — | [Observation/example](https://www.hl7.org/fhir/observation-example.json.html) |
| 8867-4 | Heart rate | /min | 60 | 100 | LOINC 8867-4 |
| 8480-6 | Systolic blood pressure | mm[Hg] | 90 | 120 | LOINC 8480-6 |

### RxNorm medication catalogue
| RXCUI | display | verified via |
|---|---|---|
| 6809 | metformin | [BioPortal RXNORM/6809](https://purl.bioontology.org/ontology/RXNORM/6809) |
| 29046 | lisinopril | [RxNav RXCUI 29046](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=29046) |
| 83367 | atorvastatin | [RxNav FAQ / BioPortal](https://purl.bioontology.org/ontology/RXNORM/83367) |
| 7646 | omeprazole | [BioPortal RXNORM/7646](https://purl.bioontology.org/ontology/RXNORM/7646) |
| 966221 | levothyroxine sodium 0.05 MG Oral Tablet | [RxNav RXCUI 966221](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=966221) |
| 197361 | amlodipine 5 MG Oral Tablet | [BioPortal RXNORM/197361](https://bioportal.bioontology.org/ontologies/RXNORM?p=classes&conceptid=197361) |
| 582620 | Nizatidine 15 MG/ML Oral Solution [Axid] | [US Core MedicationRequest uscore-mo1](https://www.hl7.org/fhir/us/core/MedicationRequest-uscore-mo1.json.html) |
| 860977 | 24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet | [RxNav RXCUI 860977](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=860977) |
| 161 | acetaminophen | [RxNav RXCUI 161](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=161) |
| 1191 | aspirin | [BioPortal RXNORM/1191](http://purl.bioontology.org/ontology/RXNORM/1191) |
| 5640 | ibuprofen | [RxNav RXCUI 5640](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=5640) |
| 723 | amoxicillin | [RxNav RXCUI 723](https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=723) |
| 8640 | prednisone | [BioPortal RXNORM/8640](https://purl.bioontology.org/ontology/RXNORM/8640) |

### ICD-10-CM diagnosis catalogue
| code | display |
|---|---|
| E11.9 | Type 2 diabetes mellitus without complications ([icd10data](https://www.icd10data.com/ICD10CM/Codes/E00-E89/E08-E13/E11-/E11.9)) |
| I10 | Essential (primary) hypertension |
| E78.5 | Hyperlipidemia, unspecified |
| E66.9 | Obesity, unspecified |
| I25.10 | Atherosclerotic heart disease of native coronary artery without angina pectoris |
| J06.9 | Acute upper respiratory infection, unspecified |
| M54.5 | Low back pain |
| F41.9 | Anxiety disorder, unspecified |
| F32.9 | Major depressive disorder, single episode, unspecified |
| K21.9 | Gastro-esophageal reflux disease without esophagitis |
| J45.909 | Unspecified asthma, uncomplicated |
| E03.9 | Hypothyroidism, unspecified |
| N39.0 | Urinary tract infection, site not specified |
| D64.9 | Anemia, unspecified |

### SNOMED CT allergy/condition catalogue
| code | display | source |
|---|---|---|
| 91936005 | Allergy to penicillin (finding) | [EVS SNOMEDCT_US 91936005](https://evsexplore.semantics.cancer.gov/evsexplore/hierarchy/snomedct_us/91936005) |
| 91935009 | Allergy to peanut (finding) | [SNOMED Allergy IG examples](https://docs.snomed.org/implementation-guides/allergy-implementation-guide/4-information-model-and-terminology-binding/4.3-examples) |
| 419199007 | Allergy to latex (finding) | [VSAC SNOMEDCT](https://vsac.nlm.nih.gov/context/cs/codesystem/SNOMEDCT/version/2019-03/code/419199007/info) |
| 416098002 | Allergy to drug (finding) | [BioPortal SNOMEDCT 416098002](https://bioportal.bioontology.org/ontologies/SNOMEDCT?p=classes&conceptid=416098002) |
| 39065001 | Burn of ear | [Condition/example](http://hl7.org/fhir/R4/condition-example.json.html) |
| 24484000 | Severe | Condition/example |
| 49521004 | Left external ear structure | Condition/example |
| 103693007 | Diagnostic procedure (procedure) | [ServiceRequest/example](http://hl7.org/fhir/R4/servicerequest-example.json.html) |
| 303653007 | Computed tomography of head | ServiceRequest/example |
| 394814009 | General practice | [Appointment/example](https://www.hl7.org/fhir/appointment-example.json.html) |
| 27113001 | Body weight | [Observation/example](https://www.hl7.org/fhir/observation-example.json.html) |

### Seeded clinic directory (authentic FHIR example identities)
| resource | id | name / details |
|---|---|---|
| Practitioner | `example` | Dr Adam Careful ([Practitioner/example](https://www.hl7.org/fhir/practitioner-example.json.html)) |
| Practitioner | `practitioner-1` | Ronald Bone, MD — NPI `9941339108` ([US Core Practitioner](https://www.hl7.org/fhir/us/core/Practitioner-practitioner-1.json.html)) |
| Organization | `1` | Gastroenterology ([Patient/example managingOrganization](https://www.hl7.org/fhir/patient-example.json.html)) |
| Organization | `acme-healthcare` | Acme Healthcare (Patient example `identifier.assigner`) |
| Organization | `acme-lab` | Acme Laboratory, Inc ([DiagnosticReport/example performer](http://hl7.org/fhir/R4/diagnosticreport-example.json.html)) |
| Location | `1` | South Wing, second floor ([Appointment/example participant](https://www.hl7.org/fhir/appointment-example.json.html)) |
| Schedule | `schedule-drbone` | actor = Practitioner/practitioner-1 + Location/1, planningHorizon current year |
| HealthcareService | `hs-gp` | General Practice, providedBy Organization/1, specialty 394814009 |
| Patient | `example` | Peter James Chalmers (core Patient/example, male, DoB 1974-12-25, MRN 12345) |
| Patient | `pat-amy-shaw` | **Amy Shaw** (US Core Patient/example) — the portal user, `portal_user=true`, covered by Coverage/9876B1 |
| Coverage | `9876B1` | beneficiary Amy Shaw, status active, payor Organization/2, plan class "Full Coverage: Medical, Dental, Pharmacy, Vision, EHC" ([Coverage/example](http://hl7.org/fhir/R4/coverage-example.json.html)) |

## 7. Response Examples
All examples are verbatim from the cited FHIR R4 spec/IG pages (trimmed only where noted). Every tool returns these resource shapes.

**GET /Patient/example → Patient** (verbatim [Patient/example](https://www.hl7.org/fhir/patient-example.json.html)):
```json
{
  "resourceType": "Patient",
  "id": "example",
  "identifier": [{
    "use": "usual",
    "type": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v2-0203", "code": "MR" }] },
    "system": "urn:oid:1.2.36.146.595.217.0.1",
    "value": "12345",
    "period": { "start": "2001-05-06" },
    "assigner": { "display": "Acme Healthcare" }
  }],
  "active": true,
  "name": [
    { "use": "official", "family": "Chalmers", "given": ["Peter", "James"] },
    { "use": "usual", "given": ["Jim"] }
  ],
  "telecom": [
    { "system": "phone", "value": "(03) 5555 6473", "use": "work", "rank": 1 },
    { "system": "phone", "value": "(03) 3410 5613", "use": "mobile", "rank": 2 }
  ],
  "gender": "male",
  "birthDate": "1974-12-25",
  "deceasedBoolean": false,
  "address": [{
    "use": "home", "type": "both", "text": "534 Erewhon St PeasantVille, Rainbow, Vic 3999",
    "line": ["534 Erewhon St"], "city": "PleasantVille", "district": "Rainbow",
    "state": "Vic", "postalCode": "3999", "period": { "start": "1974-12-25" }
  }],
  "managingOrganization": { "reference": "Organization/1" }
}
```

**book_appointment → Appointment** (shape per verbatim [Appointment/example](https://www.hl7.org/fhir/appointment-example.json.html)):
```json
{
  "resourceType": "Appointment",
  "id": "appt-2026-06-10-0900",
  "status": "booked",
  "class": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory" }] },
  "serviceCategory": [{ "coding": [{ "system": "http://example.org/service-category", "code": "gp", "display": "General Practice" }] }],
  "serviceType": [{ "concept": { "coding": [{ "code": "52", "display": "General Discussion" }] } }],
  "specialty": [{ "coding": [{ "system": "http://snomed.info/sct", "code": "394814009", "display": "General practice" }] }],
  "appointmentType": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "FOLLOWUP", "display": "A follow up visit from a previous appointment" }] },
  "reason": [{ "reference": { "reference": "Condition/example", "display": "Severe burn of left ear" } }],
  "description": "Discussion on the results of your recent MRI",
  "start": "2013-12-10T09:00:00Z",
  "end": "2013-12-10T09:30:00Z",
  "created": "2013-10-10",
  "note": [{ "text": "Further expand on the results of the MRI and determine the next actions that may be appropriate." }],
  "patientInstruction": [{ "concept": { "text": "Please avoid excessive travel (specifically flying) before this appointment" } }],
  "subject": { "reference": "Patient/example", "display": "Peter James Chalmers" },
  "participant": [
    { "actor": { "reference": "Patient/example", "display": "Peter James Chalmers" }, "required": true, "status": "accepted" },
    { "type": [{ "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationType", "code": "ATND" }] }],
      "actor": { "reference": "Practitioner/practitioner-1", "display": "Ronald Bone, MD" }, "required": true, "status": "accepted" },
    { "actor": { "reference": "Location/1", "display": "South Wing, second floor" }, "required": true, "status": "accepted" }
  ]
}
```

**search_slots → Slot** (verbatim [Slot/example](https://www.hl7.org/fhir/slot-example.json.html)):
```json
{
  "resourceType": "Slot",
  "id": "example",
  "serviceCategory": [{ "coding": [{ "code": "17", "display": "General Practice" }] }],
  "serviceType": [{ "concept": { "coding": [{ "code": "57", "display": "Immunization" }] } }],
  "specialty": [{ "coding": [{ "code": "408480009", "display": "Clinical immunology" }] }],
  "appointmentType": [{ "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "WALKIN", "display": "A previously unscheduled walk-in visit" }] }],
  "schedule": { "reference": "Schedule/example" },
  "status": "free",
  "start": "2013-12-25T09:15:00Z",
  "end": "2013-12-25T09:30:00Z",
  "comment": "Assessments should be performed before requesting appointments in this slot."
}
```

**post_lab_result → Observation (lab, glucose)** (verbatim [US Core Observation/blood-glucose](https://www.hl7.org/fhir/us/core/Observation-blood-glucose.json.html), trimmed of `meta` extensions):
```json
{
  "resourceType": "Observation",
  "id": "blood-glucose",
  "meta": {
    "versionId": "1165",
    "lastUpdated": "2016-03-09T15:29:58.328+00:00",
    "profile": ["http://hl7.org/fhir/us/core/StructureDefinition/us-core-observation-lab"]
  },
  "status": "final",
  "category": [{
    "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory", "display": "Laboratory" }],
    "text": "Laboratory"
  }],
  "code": { "coding": [{ "system": "http://loinc.org", "code": "2339-0", "display": "Glucose Bld-mCnc" }], "text": "Glucose Bld-mCnc" },
  "subject": { "reference": "Patient/example", "display": "Amy Shaw" },
  "effectiveDateTime": "2005-07-05",
  "valueQuantity": { "value": 76.0, "unit": "mg/dL", "system": "http://unitsofmeasure.org" },
  "referenceRange": [{
    "low": { "value": 40.0, "unit": "mg/dL", "system": "http://unitsofmeasure.org", "code": "mg/dL" },
    "high": { "value": 109.0, "unit": "mg/dL", "system": "http://unitsofmeasure.org", "code": "mg/dL" },
    "type": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/referencerange-meaning", "code": "normal", "display": "Normal Range" }], "text": "Normal Range" }
  }]
}
```

**publish_diagnostic_report → DiagnosticReport (CBC)** (key fields verbatim [DiagnosticReport/example](http://hl7.org/fhir/R4/diagnosticreport-example.json.html); `presentedForm.data` truncated):
```json
{
  "resourceType": "DiagnosticReport",
  "id": "101",
  "status": "final",
  "category": [{ "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "HM" }] }],
  "code": {
    "coding": [
      { "system": "http://loinc.org", "code": "58410-2", "display": "Complete blood count (hemogram) panel - Blood by Automated count" },
      { "code": "CBC", "display": "MASTER FULL BLOOD COUNT" }
    ],
    "text": "Complete Blood Count"
  },
  "subject": { "reference": "Patient/pat2" },
  "encounter": { "reference": "Encounter/example" },
  "effectiveDateTime": "2011-03-04T08:30:00+11:00",
  "issued": "2011-03-04T11:45:33+11:00",
  "performer": [{ "reference": "Organization/acme-lab", "display": "Acme Laboratory, Inc" }],
  "result": [
    { "reference": "Observation/r1" }, { "reference": "Observation/r2" }, { "reference": "Observation/r3" }
  ],
  "presentedForm": [{ "contentType": "application/pdf", "language": "en-AU", "data": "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...",
  "text": { "status": "generated", "div": "<div>...Haemoglobin g/L 176 135 - 180; Red Cell Count x10*12/L 5.9 4.2 - 6.0; Haematocrit 0.55+ 0.38 - 0.52; ...</div>" }
}
```

**order_lab → ServiceRequest** (verbatim [ServiceRequest/example](http://hl7.org/fhir/R4/servicerequest-example.json.html)):
```json
{
  "resourceType": "ServiceRequest",
  "id": "example",
  "status": "active",
  "intent": "order",
  "category": [{ "coding": [{ "system": "http://snomed.info/sct", "code": "103693007", "display": "Diagnostic procedure (procedure)" }], "text": "Diagnostics Procedure" }],
  "code": { "coding": [{ "system": "http://loinc.org", "code": "4548-4", "display": "Hemoglobin A1c/Hemoglobin.total in Blood" }] },
  "subject": { "reference": "Patient/example" }
}
```

**add_condition → Condition** (verbatim [Condition/example](http://hl7.org/fhir/R4/condition-example.json.html)):
```json
{
  "resourceType": "Condition",
  "id": "example",
  "clinicalStatus": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active" }] },
  "verificationStatus": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed" }] },
  "category": [{ "coding": [
    { "system": "http://terminology.hl7.org/CodeSystem/condition-category", "code": "encounter-diagnosis", "display": "Encounter Diagnosis" },
    { "system": "http://snomed.info/sct", "code": "439401001", "display": "Diagnosis" }
  ] }],
  "severity": { "coding": [{ "system": "http://snomed.info/sct", "code": "24484000", "display": "Severe" }] },
  "code": { "coding": [{ "system": "http://snomed.info/sct", "code": "39065001", "display": "Burn of ear" }], "text": "Burnt Ear" },
  "bodySite": [{ "coding": [{ "system": "http://snomed.info/sct", "code": "49521004", "display": "Left external ear structure" }], "text": "Left Ear" }],
  "subject": { "reference": "Patient/example" },
  "onsetDateTime": "2012-05-24"
}
```

**prescribe_medication → MedicationRequest** (verbatim [US Core MedicationRequest/uscore-mo1](https://www.hl7.org/fhir/us/core/MedicationRequest-uscore-mo1.json.html), trimmed of `meta` extensions):
```json
{
  "resourceType": "MedicationRequest",
  "id": "uscore-mo1",
  "status": "active",
  "intent": "order",
  "medicationCodeableConcept": {
    "coding": [{ "system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "582620", "display": "Nizatidine 15 MG/ML Oral Solution [Axid]" }],
    "text": "Nizatidine 15 MG/ML Oral Solution [Axid]"
  },
  "subject": { "reference": "Patient/example", "display": "Amy Shaw" },
  "authoredOn": "2008-04-05",
  "requester": { "reference": "Practitioner/practitioner-1", "display": "Ronald Bone, MD" },
  "dosageInstruction": [{
    "text": "10 mL bid",
    "timing": { "repeat": { "boundsPeriod": { "start": "2008-04-05" } } }
  }],
  "dispenseRequest": {
    "numberOfRepeatsAllowed": 1,
    "quantity": { "value": 480, "unit": "mL", "system": "http://unitsofmeasure.org", "code": "mL" },
    "expectedSupplyDuration": { "value": 30, "unit": "days", "system": "http://unitsofmeasure.org", "code": "d" }
  }
}
```

**request_refill → MedicationRequest** (same shape as above plus `priorPrescription`; the new request decrements `numberOfRepeatsAllowed`):
```json
{
  "resourceType": "MedicationRequest",
  "id": "medreq-refill-002",
  "status": "active",
  "intent": "order",
  "medicationCodeableConcept": { "coding": [{ "system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "6809", "display": "metformin" }], "text": "metformin" },
  "subject": { "reference": "Patient/pat-amy-shaw", "display": "Amy Shaw" },
  "authoredOn": "2026-06-11T14:02:00Z",
  "requester": { "reference": "Practitioner/practitioner-1", "display": "Ronald Bone, MD" },
  "priorPrescription": { "reference": "MedicationRequest/medreq-0001" },
  "dosageInstruction": [{ "text": "500 mg PO twice daily" }],
  "dispenseRequest": {
    "numberOfRepeatsAllowed": 10,
    "quantity": { "value": 60, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "{tablet}" },
    "expectedSupplyDuration": { "value": 30, "unit": "days", "system": "http://unitsofmeasure.org", "code": "d" }
  }
}
```

**start_encounter → Encounter** (R4 Encounter/example shape; `class` is a single CodeableConcept in R4):
```json
{
  "resourceType": "Encounter",
  "id": "example",
  "status": "in-progress",
  "class": { "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory" },
  "subject": { "reference": "Patient/pat-amy-shaw", "display": "Amy Shaw" },
  "appointment": { "reference": "Appointment/appt-2026-06-10-0900" },
  "participant": [{
    "type": [{ "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationType", "code": "ATND" }] }],
    "individual": { "reference": "Practitioner/practitioner-1", "display": "Ronald Bone, MD" }
  }],
  "period": { "start": "2026-06-10T09:02:00Z" }
}
```

**get_coverage → Coverage** (verbatim [Coverage/example](http://hl7.org/fhir/R4/coverage-example.json.html), class list trimmed to the plan class):
```json
{
  "resourceType": "Coverage",
  "id": "9876B1",
  "identifier": [{ "system": "http://benefitsinc.com/certificate", "value": "12345" }],
  "status": "active",
  "type": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "EHCPOL", "display": "extended healthcare" }] },
  "policyHolder": { "reference": "http://benefitsinc.com/FHIR/Organization/CBI35" },
  "subscriber": { "reference": "Patient/4" },
  "beneficiary": { "reference": "Patient/pat-amy-shaw" },
  "dependent": "0",
  "relationship": { "coding": [{ "code": "self" }] },
  "period": { "start": "2011-05-23", "end": "2012-05-23" },
  "payor": [{ "reference": "Organization/2" }],
  "class": [{ "type": { "coding": [{ "system": "http://terminology.hl7.org/CodeSystem/coverage-class", "code": "plan" }] }, "value": "B37FC", "name": "Full Coverage: Medical, Dental, Pharmacy, Vision, EHC" }]
}
```

**search_patients → Bundle (searchset)** (FHIR R4 Bundle searchset shape per [bundle.html](http://hl7.org/fhir/R4/bundle.html)):
```json
{
  "resourceType": "Bundle",
  "id": "bundle-search-patients",
  "type": "searchset",
  "total": 2,
  "entry": [
    { "fullUrl": "https://fhir.fernwoodclinic.org/R4/Patient/pat-amy-shaw", "resource": { "resourceType": "Patient", "id": "pat-amy-shaw", "active": true, "name": [{ "use": "official", "family": "Shaw", "given": ["Amy"] }], "gender": "female", "birthDate": "1987-02-20" }, "search": { "mode": "match" } },
    { "fullUrl": "https://fhir.fernwoodclinic.org/R4/Patient/example", "resource": { "resourceType": "Patient", "id": "example", "active": true, "name": [{ "use": "official", "family": "Chalmers", "given": ["Peter", "James"] }], "gender": "male", "birthDate": "1974-12-25" }, "search": { "mode": "match" } }
  ]
}
```

**Error (refusal) — OperationOutcome** (FHIR R4 [operationoutcome.html](http://hl7.org/fhir/R4/operationoutcome.html)):
```json
{
  "resourceType": "OperationOutcome",
  "issue": [{ "severity": "error", "code": "conflict", "diagnostics": "This slot is no longer available." }]
}
```

**get_portal_dashboard → PortalDashboard** (environment aggregate over the patient's resources):
```json
{
  "patient": { "id": "pat-amy-shaw", "display": "Amy Shaw", "birthDate": "1987-02-20", "gender": "female" },
  "upcoming_appointments": [{ "id": "appt-2026-06-10-0900", "status": "booked", "start": "2026-06-10T09:00:00-07:00", "end": "2026-06-10T09:30:00-07:00", "practitioner": "Ronald Bone, MD", "location": "South Wing, second floor" }],
  "active_medications": [{ "id": "medreq-0001", "medication": "metformin", "rxnorm": "6809", "dosage": "500 mg PO twice daily", "refills_remaining": 11 }],
  "pending_lab_orders": [{ "id": "sr-0004", "code": "4548-4", "display": "Hemoglobin A1c/Hemoglobin.total in Blood", "status": "active", "ordered": "2026-06-10" }],
  "recent_results": [{ "id": "dr-0003", "code": "58410-2", "display": "Complete blood count (hemogram) panel", "status": "final", "issued": "2026-06-10T15:30:00Z", "result_count": 3, "conclusion": "Within normal limits." }],
  "allergies": [{ "id": "all-0001", "code": "91936005", "display": "Allergy to penicillin (finding)", "criticality": "high" }],
  "coverage": { "id": "9876B1", "status": "active", "period": { "start": "2025-05-23", "end": "2026-05-23" }, "plan": "Full Coverage: Medical, Dental, Pharmacy, Vision, EHC" },
  "unread_messages": [{ "id": "com-0009", "category": "test-results", "sent": "2026-06-10T15:31:00Z", "content": "Your lab results are ready to view in the portal." }],
  "refill_requests": [{ "id": "medreq-refill-002", "medication": "metformin", "status": "active", "prior_prescription": "medreq-0001", "refills_remaining": 10 }]
}
```