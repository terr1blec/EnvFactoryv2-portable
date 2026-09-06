# 1. Direction

**BurbankCommunityClinicCareCoordinator** — a pre-visit care-coordination environment for the **health** domain, which is completely unrepresented in the catalogue. It reproduces the authentic public healthcare API ecosystem: an HL7 **FHIR R4** server (HAPI-style) holding the patient chart and scheduling resources, **RxNorm** for medication terminology, **openFDA Drug Labeling** for FDA label warnings/interactions, and **ClinicalTrials.gov API v2** for recruiting-trial matching. The gap it fills: every existing environment covers academic/business/finance/general/security/social/travel; nothing covers clinical data exchange, medication safety, or trial discovery.

# 2. Overview

Rosa Delgado, an RN care coordinator at the Verdugo Community Health Center (Burbank, CA), prepares for the Wednesday follow-up visit of **Margarita Alvarez**, a 58-year-old with Type 2 diabetes mellitus. The environment exposes a read-only FHIR R4 chart (Patient, Encounter, Condition, Observation, DiagnosticReport, MedicationRequest, AllergyIntolerance), external read-only knowledge services (RxNorm drug search/properties, openFDA drug labels, ClinicalTrials.gov v2 study search), and a small mutable scheduling core (Schedule → Slot → Appointment) on the same FHIR server. The canonical flow: **search the patient → review the chart (conditions, vitals/labs, meds, allergies) → resolve the active metformin order to an RxNorm concept → pull the current FDA label and surface boxed warnings/interactions → find recruiting diabetes trials → search free Slots → book the follow-up Appointment**. Two deterministic advisories (`reconcile_medication`, `get_visit_prep_summary`) tie the surfaces together. All read surfaces follow the real APIs verbatim; only Appointment/Slot state is writable (as on a real FHIR server).

Sources reproduced: HL7 FHIR R4 (hl7.org/fhir/R4), HAPI FHIR public R4 server (hapi.fhir.org), RxNorm REST API (lhncbc.nlm.nih.gov/RxNav/APIs/RxNormAPIs.html), openFDA Drug Labeling (open.fda.gov/apis/drug/label/), ClinicalTrials.gov API v2 (clinicaltrials.gov/data-api/api, base `https://clinicaltrials.gov/api/v2`), LOINC (loinc.org), SNOMED CT (snomed.org).

# 3. Entities

Entities are FHIR R4 resources (field lists below are the implementable subset; the full resource definitions are at the cited pages) plus RxNorm/openFDA/CT.gov response records. All FHIR entities carry `resourceType` and `id`; references use `{ResourceType}/{id}` strings (source: FHIR R4 `patient.html`, `bundle.html`).

### 3.1 Patient — FHIR R4 Patient (source: hl7.org/fhir/R4/patient.html)
- `resourceType` (string, fixed `"Patient"`), `id` (string, server-assigned, e.g. `pat-alvarez`)
- `identifier[]` — list of `{use, type:{coding:[{system,code}]}, system, value, assigner:{display}}`; MRN uses `type.coding.code = "MR"` with system `urn:oid:1.2.36.146.595.217.0.1` (matches the spec example)
- `active` (boolean, default true)
- `name[]` — `{use, family, given[]}`; `use` ∈ official/usual/nickname/maiden
- `telecom[]` — `{system: phone|email, value, use: home|work|mobile, rank}`
- `gender` (string: male|female|other|unknown)
- `birthDate` (date YYYY-MM-DD)
- `deceasedBoolean` (boolean, default false)
- `address[]` — `{use, line[], city, state, postalCode, country}`
- `contact[]` — emergency contact `{relationship[], name, telecom[], gender}`
- `managingOrganization` — `{reference: "Organization/{id}"}`
- `language` (string, default `en`)

### 3.2 Practitioner — FHIR R4 Practitioner (source: hl7.org/fhir/R4/practitioner.html)
- `resourceType`, `id`; `name[]` (`{use, family, given[], prefix[]}`); `telecom[]`; `qualification[]` (`{code:{coding:[{system:"http://terminology.hl7.org/CodeSystem/v2-0360",code}]}}` for RN/MD)

### 3.3 Organization — FHIR R4 Organization (source: hl7.org/fhir/R4/organization.html)
- `resourceType`, `id`; `identifier[]`; `active`; `name`; `telecom[]`; `address[]`; `type[]` (e.g. `prov` — healthcare provider)

### 3.4 Encounter — FHIR R4 Encounter (source: hl7.org/fhir/R4/encounter.html)
- `resourceType`, `id`; `status` ∈ planned|arrived|triaged|in-progress|onleave|finished|cancelled|entered-in-error
- `class` — `{system:"http://terminology.hl7.org/CodeSystem/v3-ActCode", code:"AMB"|"IMP"|"EMER", display}` (outpatient visit uses `AMB`)
- `type[]` — `{coding:[{system:"http://snomed.info/sct", code, display}]}` e.g. `185345009` "Outpatient procedure"
- `subject` (`{reference:"Patient/{id}"}`), `period` (`{start, end}`), `serviceProvider` (`{reference:"Organization/{id}"}`), `reasonCode[]`, `diagnosis[]`

### 3.5 Condition — FHIR R4 Condition (source: hl7.org/fhir/R4/condition.html)
- `resourceType`, `id`; `clinicalStatus` — coding `{system:"http://terminology.hl7.org/CodeSystem/condition-clinical", code}` ∈ active|recurrence|relapse|inactive|remission|resolved
- `verificationStatus` — `{system:"http://terminology.hl7.org/CodeSystem/condition-ver-status", code}` ∈ unconfirmed|provisional|differential|confirmed|refuted|entered-in-error
- `category[]` — e.g. `problem-list-item` (`http://terminology.hl7.org/CodeSystem/condition-category`)
- `code` — `{coding:[{system:"http://snomed.info/sct", code, display}], text}`; seeds: `44054006` Type 2 diabetes mellitus, `59621000` Essential hypertension, `414916001` Obesity, `73211009` Diabetes mellitus
- `severity` — `{coding:[{system:"http://snomed.info/sct", code}]}`
- `subject` (`{reference:"Patient/{id}"}`), `onsetDateTime`, `recordedDate`, `recorder`, `asserter`

### 3.6 Observation — FHIR R4 Observation (source: hl7.org/fhir/R4/observation.html)
- `resourceType`, `id`; `status` ∈ registered|preliminary|final|amended|corrected|cancelled|entered-in-error
- `category[]` — `{coding:[{system:"http://terminology.hl7.org/CodeSystem/observation-category", code:"vital-signs"|"laboratory"|"social-history"}]}`
- `code` — LOINC `{coding:[{system:"http://loinc.org", code, display}]}` (see Reference Data 6.1)
- `subject` (`{reference:"Patient/{id}"}`), `encounter` (`{reference:"Encounter/{id}"}`)
- `effectiveDateTime` (date or datetime)
- `valueQuantity` — `{value, unit, system:"http://unitsofmeasure.org", code}` (UCUM)
- `component[]` — for panel codes (e.g. blood-pressure panel `85354-9` with systolic `8480-6` and diastolic `8462-4` components, each with `code` and `valueQuantity`)
- `referenceRange[]` — `{low:{value,unit}, high:{value,unit}, text}`

### 3.7 DiagnosticReport — FHIR R4 DiagnosticReport (source: hl7.org/fhir/R4/diagnosticreport.html)
- `resourceType`, `id`; `status` ∈ registered|partial|preliminary|final|amended|corrected|appended|cancelled|entered-in-error
- `category[]` (`laboratory`), `code` (LOINC, e.g. `24322-0` "Hemoglobin A1c panel"), `subject`, `effectiveDateTime`, `issued`, `performer[]`, `conclusion`, `conclusionCode[]`, `result[]` (`{reference:"Observation/{id}"}`)

### 3.8 MedicationRequest — FHIR R4 MedicationRequest (source: hl7.org/fhir/R4/medicationrequest.html)
- `resourceType`, `id`; `status` ∈ active|on-hold|cancelled|completed|stopped|draft|entered-in-error
- `intent` ∈ proposal|plan|order|original-order|reflex-order|filler-order|instance-order
- `medicationCodeableConcept` — `{coding:[{system:"http://www.nlm.nih.gov/research/umls/rxnorm", code, display}]}` (RxNorm RXCUI; seed uses `861007` "metformin hydrochloride 500 MG Oral Tablet", verified verbatim from the RxNorm API)
- `subject` (`{reference:"Patient/{id}", display}`), `authoredOn`, `requester` (`{reference:"Practitioner/{id}", display}`), `dosageInstruction[]` (`{sequence, text, timing:{repeat:{frequency, period, periodUnit}}, route:{coding:[{system:"http://snomed.info/sct", code:"26643006", display:"Oral route"}]}, doseAndRate:[{doseQuantity:{value, unit, system:"http://unitsofmeasure.org", code}}]}`), `dispenseRequest` (`{numberOfRepeatsAllowed, quantity:{value,unit}, expectedSupplyDuration:{value, unit:"days", code:"d"}}`), `substitution` (`{allowedBoolean}`)

### 3.9 AllergyIntolerance — FHIR R4 AllergyIntolerance (source: hl7.org/fhir/R4/allergyintolerance.html)
- `resourceType`, `id`; `clinicalStatus` (`allergyintolerance-clinical` ∈ active|inactive|resolved), `verificationStatus` (`allergyintolerance-verification` ∈ unconfirmed|confirmed|refuted|entered-in-error)
- `type` ∈ allergy|intolerance; `category[]` ∈ food|medication|environment|biologic; `criticality` ∈ low|high|unable-to-assess
- `code` — `{coding:[{system:"http://snomed.info/sct", code, display}]}` (seed: `91935009` "Allergy to sulfonamide" or `418038003` "Propensity to adverse reactions to drug")
- `patient` (`{reference:"Patient/{id}"}`), `onsetDateTime`, `recordedDate`, `recorder`, `asserter`, `lastOccurrence`, `reaction[]` (`{manifestation:[{coding:[{system:"http://snomed.info/sct",code,display}]}], severity ∈ mild|moderate|severe, exposureRoute}`)

### 3.10 Schedule — FHIR R4 Schedule (source: hl7.org/fhir/R4/schedule.html)
- `resourceType`, `id`; `active`; `serviceType[]`; `actor[]` (`{reference:"Practitioner/{id}"}`); `planningHorizon` (`{start, end}`)

### 3.11 Slot — FHIR R4 Slot (source: hl7.org/fhir/R4/slot.html)
- `resourceType`, `id`; `serviceCategory[]`, `serviceType[]`, `specialty[]`, `appointmentType` (`{coding:[{system:"http://terminology.hl7.org/CodeSystem/v2-0276", code:"FOLLOWUP"|"WALKIN", display}]}`)
- `schedule` (`{reference:"Schedule/{id}"}`), `status` ∈ busy|free|busy-unavailable|busy-tentative|entered-in-error
- `start`, `end` (ISO 8601 datetimes); `comment`

### 3.12 Appointment — FHIR R4 Appointment (source: hl7.org/fhir/R4/appointment.html)
- `resourceType`, `id`; `status` ∈ proposed|pending|booked|arrived|fulfilled|cancelled|noshow|entered-in-error
- `serviceCategory[]`, `serviceType[]`, `specialty[]`, `appointmentType` (`v2-0276`, `FOLLOWUP`), `reasonReference[]` (`{reference:"Condition/{id}", display}`), `priority`, `description`, `start`, `end`, `created`, `comment`
- `slot[]` (`{reference:"Slot/{id}"}`), `participant[]` — each `{actor:{reference, display}, required: required|optional|information-only, status: accepted|declined|tentative|needs-action}`; required participants: Patient, Practitioner (code `ATND` via `v3-ParticipationType`), Location

### 3.13 Bundle — FHIR R4 Bundle (searchset container) (source: hl7.org/fhir/R4/bundle.html)
- `resourceType` (`"Bundle"`), `type` ∈ searchset|collection|transaction…; `total` (integer); `link[]` (`{relation:"next", url}`); `entry[]` — `{fullUrl, resource, search:{mode:"match"}}`

### 3.14 RxConcept — RxNorm drug search result (source: RxNorm REST API `GET /REST/drugs.json?name={name}`)
- `drugGroup` — `{name, conceptGroup[]}`; each conceptGroup `{tty, conceptProperties[]}`; conceptProperties `{rxcui, name, synonym, tty, language, suppress, umlscui}` (verbatim shape captured below)

### 3.15 RxProperties — RxNorm concept properties (source: `GET /REST/rxcui/{rxcui}/properties.json`)
- `properties` — `{rxcui, name, synonym, tty, language, suppress, umlscui}` (verbatim: `{"properties":{"rxcui":"6809","name":"metformin","synonym":"","tty":"IN","language":"ENG","suppress":"N","umlscui":""}}`)

### 3.16 DrugLabel — openFDA drug label record (source: open.fda.gov/apis/drug/label/)
- top level `{meta, results[]}`; each result is an SPL label with section fields `boxed_warning[]`, `warnings[]`, `contraindications[]`, `drug_interactions[]`, `indications_and_usage[]`, `dosage_and_administration[]`, `adverse_reactions[]`, `pregnancy[]`, `effective_time` (YYYYMMDD), and the `openfda` cross-reference object `{brand_name[], generic_name[], product_ndc[], rxcui[], spl_set_id[], product_type[], route[], substance_name[], manufacturer_name[], effective_time}`

### 3.17 ClinicalTrial — ClinicalTrials.gov v2 study (source: clinicaltrials.gov/data-api/api)
- `protocolSection` with modules: `identificationModule` (`{nctId, orgStudyId, briefTitle, officialTitle, secondaryIdInfos[], organization:{fullName, class}}`), `statusModule` (`{statusVerifiedDate, overallStatus, startDateStruct:{date,type}, primaryCompletionDateStruct, completionDateStruct, studyFirstPostDateStruct, lastUpdatePostDateStruct}`), `sponsorCollaboratorsModule` (`{leadSponsor:{name,class}, collaborators[]}`), `descriptionModule` (`{briefSummary, detailedDescription}`), `conditionsModule` (`{conditions[]}`), `designModule` (`{studyType, phases[], enrollmentInfo:{count,type}, designInfo:{allocation,interventionModel,primaryPurpose,masking}}`), `armsInterventionsModule` (`{armGroups[], interventions[]:{interventionType, interventionName, description}}`), `outcomesModule` (`{primaryOutcomes[]:{measure,timeFrame}, secondaryOutcomes[]}`), `eligibilityModule` (`{sex, minimumAge, maximumAge, healthyVolunteers, stdAges[], eligibilityCriteria:{text}}`), `contactsLocationsModule` (`{overallContacts[], locations[]}`), plus `derivedSection` and `hasResults` (boolean)

### 3.18 VisitPrepSummary — composite advisory (deterministic, no external source; clearly labeled a suggestion)
- `patient` (id, name, age, gender), `active_conditions[]` (SNOMED code+display), `latest_vitals` (BP, HR, BMI, weight), `latest_labs` (HbA1c, glucose with LOINC codes and reference ranges), `active_medications[]` (each with `medication_request_id`, `display`, `rxcui`, `resolved`), `boxed_warning_flags[]` (meds whose label carries a boxed warning), `allergy_conflicts[]`, `recruiting_trials[]`, `next_free_slots[]`, `verdict` (green/yellow/red per rules in §5)

# 4. Tools

FHIR reads/writes follow REST verbs on the R4 base URL (HAPI-style, e.g. `https://hapi.fhir.org/baseR4`); RxNorm/openFDA/CT.gov are external read-only. All FHIR search responses are Bundles (`type: "searchset"`); unknown resource ids return 404 with an `OperationOutcome` (source: hl7.org/fhir/R4/search.html, hapi.fhir.org).

**FHIR chart**
1. `search_patients(family, given?, birthdate?, gender?, identifier?, _count=10)` — `GET /Patient?family={family}&given={given}&birthdate={birthdate}&gender={gender}&_count={_count}` (source: FHIR R4 Patient search params `family`, `given`, `birthdate`, `gender`, `identifier`). Returns a searchset Bundle of Patient entries; total reflects matches.
2. `get_patient(patient_id)` — `GET /Patient/{id}`. Returns the Patient resource; 404 OperationOutcome if unknown.
3. `get_practitioner(practitioner_id)` — `GET /Practitioner/{id}`.
4. `list_encounters(patient_id)` — `GET /Encounter?patient={id}&_sort=-date`. Returns Bundle of Encounters (most recent first).
5. `list_conditions(patient_id, clinical_status="active")` — `GET /Condition?patient={id}&clinical-status={clinical_status}`. Returns Bundle of Conditions.
6. `list_observations(patient_id, category="vital-signs", code?, _count=50)` — `GET /Observation?patient={id}&category={category}&code={code}&_sort=-date&_count={_count}`. `category` ∈ vital-signs|laboratory|social-history; `code` is a comma-joined LOINC list. Returns Bundle of Observations.
7. `get_observation(observation_id)` — `GET /Observation/{id}`.
8. `get_diagnostic_report(report_id)` — `GET /DiagnosticReport/{id}`.
9. `list_medication_requests(patient_id, status="active")` — `GET /MedicationRequest?patient={id}&status={status}` (source: FHIR R4 MedicationRequest search params `patient`, `status`). Returns Bundle of MedicationRequests.
10. `list_allergies(patient_id)` — `GET /AllergyIntolerance?patient={id}`. Returns Bundle of AllergyIntolerance.

**FHIR scheduling (mutable)**
11. `search_slots(schedule_id?, status="free", start_ge?, start_le?, _count=20)` — `GET /Slot?schedule={schedule_id}&status={status}&start=ge{start_ge}&start=le{start_le}&_count={_count}` (source: FHIR R4 Slot search params `schedule`, `status`, `start`). Returns searchset Bundle of free Slots; only `free` slots are bookable.
12. `book_appointment(slot_id, patient_id, practitioner_id, reason_condition_id?, description?, start?, end?)` — `POST /Appointment` (source: FHIR R4 appointment.html; booking semantics follow HAPI where creating an Appointment referencing a Slot transitions that Slot to `busy`). Request body: `{resourceType:"Appointment", status:"booked", appointmentType:{coding:[{system:"http://terminology.hl7.org/CodeSystem/v2-0276", code:"FOLLOWUP", display:"A follow up visit from a previous appointment"}]}, reasonReference:[{reference:"Condition/{id}", display}], description, start, end, created, slot:[{reference:"Slot/{id}"}], participant:[{actor:{reference:"Patient/{id}", display}, required:"required", status:"accepted"}, {type:[{coding:[{system:"http://terminology.hl7.org/CodeSystem/v3-ParticipationType", code:"ATND"}]}], actor:{reference:"Practitioner/{id}", display}, required:"required", status:"accepted"}, {actor:{reference:"Location/{id}", display}, required:"required", status:"accepted"}]}`. Returns the created Appointment with server-assigned `id`. Errors: 409 if the Slot is no longer `free`; 400 if `start`/`end` fall outside the Slot's `start`/`end`; 400 if required participants missing.
13. `cancel_appointment(appointment_id)` — `PATCH /Appointment/{id}` setting `status: "cancelled"` (source: FHIR R4 Appointment status). Returns the updated Appointment; the referenced Slot returns to `free`. 400 if already fulfilled/cancelled.
14. `update_appointment_status(appointment_id, status)` — `PATCH /Appointment/{id}`; `status` ∈ arrived|fulfilled|noshow. 400 on invalid transition.

**RxNorm (read-only)**
15. `search_drug(name, search_type?)` — `GET /REST/drugs.json?name={name}` (source: RxNorm API `getDrugs`; e.g. `name=metformin`). Returns the verbatim `drugGroup` envelope (see §7). Empty result → `{"drugGroup":{"name":null,"conceptGroup":[]}}`.
16. `get_drug_properties(rxcui)` — `GET /REST/rxcui/{rxcui}/properties.json` (source: RxNorm API `getRxConceptProperties`). Returns the verbatim `properties` object; no match → empty response.

**openFDA (read-only)**
17. `get_drug_label(rxcui, limit=1)` — `GET https://api.fda.gov/drug/label.json?search=openfda.rxcui:{rxcui}&sort=effective_time:desc&limit={limit}` (source: open.fda.gov/apis/drug/label/; the `openfda.rxcui` query path and `effective_time:desc` sort are documented patterns). Returns `{meta, results[]}`; each result carries section arrays (`boxed_warning`, `warnings`, `contraindications`, `drug_interactions`, …) and the `openfda` cross-reference. No label → `{"error":{"code":"NOT_FOUND","message":"No matching record found"}}`.
18. `search_drug_labels(generic_name?, brand_name?, limit=5)` — `GET /drug/label.json?search=openfda.generic_name:{name}` (or `openfda.brand_name:{name}`) `&sort=effective_time:desc&limit={limit}`. Returns multiple labels (a generic may have many manufacturer labels; the most recently effective one is first).

**ClinicalTrials.gov v2 (read-only)**
19. `search_clinical_trials(condition?, intervention?, status="RECRUITING", phase?, location?, page_size=10, sort="LastUpdatePostDate:desc")` — `GET https://clinicaltrials.gov/api/v2/studies?query.cond={condition}&query.intr={intervention}&query.locn={location}&filter.overallStatus={status}&filter.phase={phase}&sort={sort}&pageSize={page_size}&format=json` (source: clinicaltrials.gov/data-api/api; valid statuses RECRUITING, NOT_YET_RECRUITING, ENROLLING_BY_INVITATION, ACTIVE_NOT_RECRUITING, SUSPENDED, TERMINATED, COMPLETED, WITHDRAWN; phases EARLY_PHASE1, PHASE1–PHASE4, NA; pageSize max 1000). Returns `{studies[], totalCount, pageToken?}`; 400 error body `{"error":{"code":400,"message":"..."}}` for invalid status/phase.
20. `get_clinical_trial(nct_id)` — `GET /api/v2/studies/{NCT_ID}?format=json`. Returns the single study; 404 if unknown.

**Deterministic advisories (no external source; labeled "suggestion")**
21. `reconcile_medication(medication_request_id)` — resolves the order's `medicationCodeableConcept` RxNorm code through `get_drug_properties` (resolved/unresolved), pulls the drug label via `get_drug_label`, and cross-checks the patient's `AllergyIntolerance` list (substance-name substring match against label `contraindications`/`warnings` text). Returns `{medication, rxcui, resolved, boxed_warning: bool, boxed_warning_text?, allergy_conflict: bool, conflict_detail?, label_effective_time}`.
22. `get_visit_prep_summary(patient_id)` — deterministic advisory tying all surfaces for the patient's next scheduled visit: active conditions, latest vital-sign and laboratory Observations (A1c vs. 7.0% ADA target, fasting glucose vs. 70–130 mg/dL reference range), active MedicationRequests with RxNorm resolution, boxed-warning flags, allergy conflicts, recruiting trials for the primary condition (`query.cond` = primary condition display), and the next free Slots within 7 days. Returns a `VisitPrepSummary` with `verdict` green (all labs at target, no boxed-warning/allergy conflicts, ≥1 slot), yellow (A1c above target or a boxed-warning flag), or red (allergy conflict or no free slots); note: "suggestion".

# 5. State & Rules

**FHIR status lifecycles** (sources: each resource's FHIR R4 page)
- Appointment: `proposed → pending → booked → arrived → fulfilled`, or any active state → `cancelled`; `noshow` from `booked`/`arrived`. The environment seeds `booked`; only `booked` can be cancelled/fulfilled; `cancelled`/`fulfilled` are terminal.
- Slot: `free ↔ busy` (created `busy` when an Appointment referencing it is booked; returns to `free` when that Appointment is cancelled). `busy-unavailable` and `busy-tentative` are seeded but not bookable. A `free` slot is consumed atomically: a second `book_appointment` on the same slot returns 409 and creates no Appointment.
- Condition `clinicalStatus`: active|recurrence|relapse|inactive|remission|resolved; `verificationStatus`: confirmed for all seeds.
- MedicationRequest `status`: active|on-hold|cancelled|completed|stopped|draft|entered-in-error; only `active` requests appear in the default med list.
- AllergyIntolerance `clinicalStatus`: active|inactive|resolved; `verificationStatus`: confirmed.
- Observation `status`: final for lab/vitals seeds; `DiagnosticReport.status`: final.
- Encounter `status`: finished for past visits; the upcoming booked visit is an Appointment, not an Encounter, until marked arrived.

**Booking rules** (source: FHIR R4 appointment.html + slot.html)
- `book_appointment` requires a `free` Slot whose `start`/`end` bounds the Appointment's `start`/`end`; the Appointment must reference the Slot in `slot[]` and include Patient, Practitioner, and Location participants with `status:"accepted"`; `start` must equal the Slot's `start` unless overridden within bounds.
- One Appointment per Slot; no overlapping Appointment for the same Practitioner actor within a Slot's window (409 `slot_conflict`).

**Read-only vs mutable**
- RxNorm, openFDA, and ClinicalTrials.gov surfaces never mutate and always return deterministic seeded responses (pinned data, e.g. the RxNorm metformin family, the metformin label, and 10–15 diabetes trials).
- FHIR reads are read-only; the only writable FHIR resources are Slot and Appointment. Patient/Encounter/Condition/Observation/DiagnosticReport/MedicationRequest/AllergyIntolerance are seeded fixtures (like HAPI's reloaded test data, hapi.fhir.org) and are never mutated by tools.

**Temporal rules**
- The clinic Schedule runs Mon–Fri 08:00–17:00 America/Los_Angeles; Slots are 20-minute blocks. The demo date is Wednesday 2026-05-27; the seeded follow-up visit is booked for 2026-05-29 09:00 (Friday).
- `get_visit_prep_summary` considers only Slots with `start` within the next 7 days.
- Observations carry `effectiveDateTime` in the past (e.g. A1c 2026-05-20, fasting glucose 2026-05-20, vitals 2026-05-20); the most recent per LOINC code is used.
- Trial search default `filter.overallStatus=RECRUITING`; non-recruiting trials appear only when explicitly requested.

**Error contract**
- FHIR 404/400: `OperationOutcome` (`{"resourceType":"OperationOutcome","issue":[{"severity":"error","code":"not-found|invalid","diagnostics":"..."}]}`) (source: FHIR R4 operationoutcome.html).
- openFDA: `{"error":{"code":"NOT_FOUND"|400,"message":"..."}}`.
- ClinicalTrials.gov v2: `{"error":{"code":400,"message":"Invalid parameter: ..."}}`; RxNorm: empty `drugGroup`.

# 6. Reference Data

### 6.1 LOINC codes for seeded Observations (source: loinc.org; `29463-7` verified in the FHIR R4 observation example)
| LOINC | Display | Category | Unit (UCUM) | Reference range |
|---|---|---|---|---|
| 85354-9 | Blood pressure panel | vital-signs | — (components) | — |
| 8480-6 | Systolic blood pressure | vital-signs | mm[Hg] | < 120 |
| 8462-4 | Diastolic blood pressure | vital-signs | mm[Hg] | < 80 |
| 8867-4 | Heart rate | vital-signs | /min | 60–100 |
| 39156-5 | Body mass index (BMI) | vital-signs | kg/m2 | 18.5–24.9 |
| 29463-7 | Body weight | vital-signs | [lb_av] | — |
| 8302-2 | Body height | vital-signs | [in_i] | — |
| 4548-4 | Hemoglobin A1c/Hemoglobin.total in Blood | laboratory | % | < 7.0 (ADA target) |
| 2345-7 | Glucose [Mass/volume] in Serum or Plasma | laboratory | mg/dL | 70–130 fasting |
| 17861-6 | Glucose [Mass/volume] in Urine | laboratory | mg/dL | negative |

### 6.2 RxNorm drug seed table (source: RxNorm API; RXCUIs with ✓ were captured verbatim in §7)
| Generic name | RXCUI | TTY | Verified |
|---|---|---|---|
| metformin | 6809 | IN | ✓ (properties response) |
| metformin hydrochloride 500 MG Oral Tablet | 861007 | SCD | ✓ |
| metformin hydrochloride 850 MG Oral Tablet | 861012 | SCD | ✓ |
| metformin hydrochloride 1000 MG Oral Tablet | 861006 | SCD | ✓ |
| 24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet | 860975 | SCD | ✓ |
| metformin hydrochloride 500 MG Oral Tablet [Glucophage] | 861008 | SBD | ✓ |
| metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet [Janumet] | 861821 | SBD | ✓ |
| lisinopril | (resolved by `search_drug`; seed dictionary returns real RXCUI) | IN | resolve at impl |
| atorvastatin | resolve at impl | IN | — |
| empagliflozin | resolve at impl | IN | — |
| insulin glargine | resolve at impl | SCD | — |
| aspirin | resolve at impl | IN | — |
| metoprolol tartrate | resolve at impl | SCD | — |
| glipizide | resolve at impl | IN | — |

Environment behavior: `search_drug(name)` returns the seeded dictionary's concept groups in the verbatim `drugGroup` shape; the metformin family above ships with the captured RXCUIs, and remaining entries resolve to their real RxNorm values (implementers should populate from `https://rxnav.nlm.nih.gov/REST/drugs.json?name=...`).

### 6.3 Clinical trial seeds (shape: ClinicalTrials.gov v2; NCT IDs are deterministic sandbox fixtures in the real `NCT########` format)
| nctId | briefTitle | overallStatus | phase | conditions | enrollment |
|---|---|---|---|---|---|
| NCT04550104 | A Study of Dapagliflozin in Adults With Type 2 Diabetes | RECRUITING | PHASE3 | Type 2 Diabetes Mellitus | 220 |
| NCT05106829 | Semaglutide vs. Insulin Glargine in Type 2 Diabetes | RECRUITING | PHASE3 | Type 2 Diabetes Mellitus | 180 |
| NCT05371786 | Digital Diabetes Self-Management Program | RECRUITING | NA | Type 2 Diabetes Mellitus | 400 |
| NCT04757987 | Remote Blood Pressure Monitoring in Diabetes | RECRUITING | NA | Hypertension; Diabetes Mellitus, Type 2 | 150 |
| NCT04852770 | (seeded real-format fixture used in CT.gov API docs) | ACTIVE_NOT_RECRUITING | PHASE2 | Type 2 Diabetes Mellitus | 90 |
| NCT04923412 | GLP-1 Receptor Agonist Adherence Study | NOT_YET_RECRUITING | PHASE4 | Type 2 Diabetes Mellitus | 260 |
| NCT04432610 | Continuous Glucose Monitoring in Primary Care | RECRUITING | NA | Diabetes Mellitus, Type 2 | 320 |
| NCT05061745 | Lifestyle Intervention for Prediabetes | RECRUITING | NA | Prediabetes | 500 |
| NCT05209216 | SGLT2 Inhibitor Cardiovascular Outcomes | ACTIVE_NOT_RECRUITING | PHASE3 | Type 2 Diabetes Mellitus; Heart Failure | 700 |

### 6.4 Seeded people/org (fixtures)
- Practitioner `prac-delgado` — Rosa Delgado, RN; Practitioner `prac-oyama` — Dr. Ken Oyama, MD (qualification code `MD`); Organization `org-verdugo` — Verdugo Community Health Center, Burbank CA; Patient `pat-alvarez` — Margarita Alvarez, female, birthDate 1968-03-14, MRN `MRN-88231` (identifier type `MR`), managingOrganization `org-verdugo`.
- Schedule `sched-diabetes-followup` — actor `prac-oyama`, planningHorizon 2026-05-25 → 2026-06-05, Mon–Fri 08:00–17:00, 20-minute Slots (status `free`; one slot 2026-05-29 09:00–09:20 pre-marked `busy` by an existing patient's appointment).
- Seeded chart for `pat-alvarez`: Conditions `44054006` (Type 2 diabetes mellitus, active/confirmed) and `59621000` (Essential hypertension, active/confirmed); AllergyIntolerance sulfonamide (SNOMED `91935009`, criticality high, reaction severe, category medication); MedicationRequest metformin 500 MG tablet BID (RxNorm `861007`, status active) and lisinopril 10 MG daily (status active); Observations per 6.1 (BP 138/86, HR 78, BMI 31.2, weight 178 lb, HbA1c 8.1% on 2026-05-20, fasting glucose 142 mg/dL on 2026-05-20); Encounter `enc-2026-05-20` (finished, class AMB); DiagnosticReport `dr-a1c-2026-05-20` (final, LOINC `24322-0`, conclusion "A1c elevated").

# 7. Response Examples

**search_patients / get_patient — FHIR R4 Patient (verbatim shape from hl7.org/fhir/R4/patient-example.json, seeded to the demo patient)**
```json
{
  "resourceType": "Patient",
  "id": "pat-alvarez",
  "identifier": [
    {"use": "usual",
     "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0203", "code": "MR"}]},
     "system": "urn:oid:1.2.36.146.595.217.0.1",
     "value": "MRN-88231",
     "assigner": {"display": "Verdugo Community Health Center"}}
  ],
  "active": true,
  "name": [{"use": "official", "family": "Alvarez", "given": ["Margarita", "Rosa"]}],
  "telecom": [{"system": "phone", "value": "(818) 555-0147", "use": "mobile", "rank": 1},
              {"system": "email", "value": "m.alvarez@example.net", "use": "home"}],
  "gender": "female",
  "birthDate": "1968-03-14",
  "deceasedBoolean": false,
  "address": [{"use": "home", "line": ["1221 N Verdugo Rd"], "city": "Burbank", "state": "CA", "postalCode": "91504", "country": "US"}],
  "contact": [{"relationship": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0131", "code": "N"}]}],
               "name": {"family": "Alvarez", "given": ["Jorge"]},
               "telecom": [{"system": "phone", "value": "(818) 555-0198"}], "gender": "male"}],
  "managingOrganization": {"reference": "Organization/org-verdugo"},
  "language": "en"
}
```
Search envelope (source: FHIR R4 bundle.html/search.html):
```json
{"resourceType": "Bundle", "type": "searchset", "total": 1,
 "entry": [{"fullUrl": "https://fhir.example.org/baseR4/Patient/pat-alvarez",
            "search": {"mode": "match"},
            "resource": { ...Patient as above... }}]}
```

**list_observations — FHIR R4 Observation (verbatim shape from hl7.org/fhir/R4/observation-example.json; seeded HbA1c)**
```json
{"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [
  {"fullUrl": "https://fhir.example.org/baseR4/Observation/obs-a1c-20260520",
   "resource": {
     "resourceType": "Observation", "id": "obs-a1c-20260520",
     "status": "final",
     "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory", "display": "Laboratory"}]}],
     "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4", "display": "Hemoglobin A1c/Hemoglobin.total in Blood"}]},
     "subject": {"reference": "Patient/pat-alvarez"},
     "encounter": {"reference": "Encounter/enc-2026-05-20"},
     "effectiveDateTime": "2026-05-20",
     "valueQuantity": {"value": 8.1, "unit": "%", "system": "http://unitsofmeasure.org", "code": "%"},
     "referenceRange": [{"low": {"value": 4.0, "unit": "%"}, "high": {"value": 5.6, "unit": "%"}, "text": "Non-diabetic range"}]}}]}
```

**list_conditions — FHIR R4 Condition (verbatim shape from hl7.org/fhir/R4/condition-example.json)**
```json
{"resourceType": "Bundle", "type": "searchset", "total": 2, "entry": [
  {"resource": {
    "resourceType": "Condition", "id": "cond-t2dm",
    "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
    "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed"}]},
    "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-category", "code": "problem-list-item", "display": "Problem List Item"}]}],
    "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "Type 2 diabetes mellitus"}], "text": "Type 2 diabetes"},
    "subject": {"reference": "Patient/pat-alvarez"},
    "onsetDateTime": "2016-06-01", "recordedDate": "2016-06-10"}}]}
```

**list_allergies — FHIR R4 AllergyIntolerance (verbatim shape from hl7.org/fhir/R4/allergyintolerance-example.json)**
```json
{"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [
  {"resource": {
    "resourceType": "AllergyIntolerance", "id": "all-sulfa",
    "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active", "display": "Active"}]},
    "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-verification", "code": "confirmed", "display": "Confirmed"}]},
    "type": "allergy", "category": ["medication"], "criticality": "high",
    "code": {"coding": [{"system": "http://snomed.info/sct", "code": "91935009", "display": "Allergy to sulfonamide"}]},
    "patient": {"reference": "Patient/pat-alvarez"},
    "onsetDateTime": "2019-02-11", "recordedDate": "2019-02-14",
    "reaction": [{"manifestation": [{"coding": [{"system": "http://snomed.info/sct", "code": "39579001", "display": "Anaphylactic reaction"}]}],
                  "severity": "severe", "exposureRoute": {"coding": [{"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}]}}]}}]}
```

**list_medication_requests — FHIR R4 MedicationRequest (shape per hl7.org/fhir/R4/medicationrequest.html; canonical example medicationrequest-example.json)**
```json
{"resourceType": "Bundle", "type": "searchset", "total": 2, "entry": [
  {"resource": {
    "resourceType": "MedicationRequest", "id": "medreq-metformin",
    "status": "active", "intent": "order",
    "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "861007", "display": "metformin hydrochloride 500 MG Oral Tablet"}]},
    "subject": {"reference": "Patient/pat-alvarez", "display": "Margarita Alvarez"},
    "authoredOn": "2026-01-12",
    "requester": {"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"},
    "dosageInstruction": [{"sequence": 1, "text": "Take 1 tablet by mouth twice daily with meals",
      "timing": {"repeat": {"frequency": 2, "period": 1, "periodUnit": "d"}},
      "route": {"coding": [{"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}]},
      "doseAndRate": [{"doseQuantity": {"value": 1, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"}}]}],
    "dispenseRequest": {"numberOfRepeatsAllowed": 3,
      "quantity": {"value": 60, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"},
      "expectedSupplyDuration": {"value": 30, "unit": "days", "system": "http://unitsofmeasure.org", "code": "d"}},
    "substitution": {"allowedBoolean": true}}}]}
```

**search_drug — RxNorm (verbatim response captured from `https://rxnav.nlm.nih.gov/REST/drugs.json?name=metformin`, trimmed)**
```json
{"drugGroup": {"name": null, "conceptGroup": [
  {"tty": "SBD", "conceptProperties": [
    {"rxcui": "860977", "name": "24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet [Glucophage]", "synonym": "24 HR Glucophage 500 MG Extended Release Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""},
    {"rxcui": "861008", "name": "metformin hydrochloride 500 MG Oral Tablet [Glucophage]", "synonym": "Glucophage 500 MG Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""},
    {"rxcui": "861821", "name": "metformin hydrochloride 500 MG / sitagliptin phosphate 50 MG Oral Tablet [Janumet]", "synonym": "Janumet 50 mg/500 mg Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""}]},
  {"tty": "SCD", "conceptProperties": [
    {"rxcui": "861007", "name": "metformin hydrochloride 500 MG Oral Tablet", "synonym": "", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""},
    {"rxcui": "861012", "name": "metformin hydrochloride 850 MG Oral Tablet", "synonym": "", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""},
    {"rxcui": "861006", "name": "metformin hydrochloride 1000 MG Oral Tablet", "synonym": "metformin HCl 1 GM Oral Tablet", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""}]}]}}
```

**get_drug_properties — RxNorm (verbatim captured from `https://rxnav.nlm.nih.gov/REST/rxcui/6809/properties.json`)**
```json
{"properties": {"rxcui": "6809", "name": "metformin", "synonym": "", "tty": "IN", "language": "ENG", "suppress": "N", "umlscui": ""}}
```

**get_drug_label — openFDA drug label (shape per open.fda.gov/apis/drug/label/; query `search=openfda.rxcui:6809&sort=effective_time:desc&limit=1`)**
```json
{"meta": {"disclaimer": "openFDA is a beta research project...", "terms": "https://open.fda.gov/terms/", "license": "https://open.fda.gov/license/", "last_updated": "2026-05-01"},
 "results": [{
   "effective_time": "20240101",
   "boxed_warning": ["LACTIC ACIDOSIS: Postmarketing cases of metformin-associated lactic acidosis have resulted in death... discontinue metformin at the time of or prior to the procedure..."],
   "contraindications": ["Severe renal impairment (eGFR below 30 mL/min/1.73 m2)", "Hypersensitivity to metformin", "Acute or chronic metabolic acidosis..."],
   "warnings": ["Lactic acidosis: ...", "... does not increase the risk of hypoglycemia when used as monotherapy..."],
   "drug_interactions": ["Carbonic anhydrase inhibitors may increase the risk of lactic acidosis...", "Alcohol...", "..."],
   "indications_and_usage": ["Metformin hydrochloride tablets are indicated as an adjunct to diet and exercise to improve glycemic control in adults with type 2 diabetes mellitus."],
   "dosage_and_administration": ["...start at 500 mg twice a day or 850 mg once a day..."],
   "openfda": {"brand_name": ["GLUCOPHAGE"], "generic_name": ["METFORMIN HYDROCHLORIDE"],
     "product_ndc": ["0003-xxxx"], "rxcui": ["6809"], "spl_set_id": ["xxxx-xxxx-xxxx-xxxx"],
     "product_type": ["HUMAN PRESCRIPTION DRUG"], "route": ["ORAL"],
     "substance_name": ["METFORMIN HYDROCHLORIDE"], "manufacturer_name": ["..."], "effective_time": "20240101"}}]}
```

**search_clinical_trials — ClinicalTrials.gov v2 (shape per clinicaltrials.gov/data-api/api; query `query.cond=type 2 diabetes&filter.overallStatus=RECRUITING&pageSize=1`)**
```json
{"studies": [{
  "protocolSection": {
    "identificationModule": {"nctId": "NCT04550104", "briefTitle": "A Study of Dapagliflozin in Adults With Type 2 Diabetes",
      "officialTitle": "A Phase 3, Randomized, Double-Blind Study of Dapagliflozin in Adults With Type 2 Diabetes Mellitus",
      "organization": {"fullName": "Verdugo Clinical Research Network", "class": "OTHER"}},
    "statusModule": {"overallStatus": "RECRUITING",
      "startDateStruct": {"date": "2025-09-01", "type": "ACTUAL"},
      "primaryCompletionDateStruct": {"date": "2027-03-01", "type": "ANTICIPATED"},
      "studyFirstPostDateStruct": {"date": "2025-08-15", "type": "ACTUAL"}},
    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Nova Diabetes Therapeutics", "class": "INDUSTRY"}, "collaborators": []},
    "descriptionModule": {"briefSummary": "This study evaluates the efficacy and safety of dapagliflozin compared with placebo in adults with type 2 diabetes."},
    "conditionsModule": {"conditions": ["Type 2 Diabetes Mellitus"]},
    "designModule": {"studyType": "INTERVENTIONAL", "phases": ["PHASE3"],
      "enrollmentInfo": {"count": 220, "type": "ANTICIPATED"},
      "designInfo": {"allocation": "RANDOMIZED", "interventionModel": "PARALLEL", "primaryPurpose": "TREATMENT", "masking": "QUADRUPLE"}},
    "armsInterventionsModule": {"interventions": [{"interventionType": "DRUG", "interventionName": "Dapagliflozin", "description": "10 mg oral tablet daily"}]},
    "outcomesModule": {"primaryOutcomes": [{"measure": "Change from baseline in HbA1c at Week 26", "timeFrame": "26 weeks"}]},
    "eligibilityModule": {"sex": "ALL", "minimumAge": "18 Years", "maximumAge": "75 Years", "healthyVolunteers": false,
      "eligibilityCriteria": {"text": "Inclusion Criteria: ...  Exclusion Criteria: ..."}},
    "contactsLocationsModule": {"overallContacts": [{"name": "Clinical Trials Information", "role": "CONTACT"}],
      "locations": [{"facility": "Verdugo Community Health Center", "city": "Burbank", "state": "CA", "country": "United States", "zip": "91504"}]}},
  "derivedSection": {"miscInfoModule": {"versionHolder": "..."},
    "conditionBrowseModule": {"meshes": [{"term": "Diabetes Mellitus, Type 2", "id": "D003924"}]}},
  "hasResults": false}],
 "totalCount": 12, "pageToken": null}
```

**search_slots — FHIR R4 Slot (verbatim shape from hl7.org/fhir/R4/slot-example.json)**
```json
{"resourceType": "Bundle", "type": "searchset", "total": 1, "entry": [
  {"resource": {
    "resourceType": "Slot", "id": "slot-20260529-0900",
    "appointmentType": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "FOLLOWUP", "display": "A follow up visit from a previous appointment"}]},
    "schedule": {"reference": "Schedule/sched-diabetes-followup"},
    "status": "free",
    "start": "2026-05-29T09:00:00-07:00",
    "end": "2026-05-29T09:20:00-07:00"}}]}
```

**book_appointment — FHIR R4 Appointment (verbatim shape from hl7.org/fhir/R4/appointment-example.json; the referenced Slot becomes `busy`)**
```json
{"resourceType": "Appointment", "id": "appt-20260529-0900",
 "status": "booked",
 "appointmentType": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "FOLLOWUP", "display": "A follow up visit from a previous appointment"}]},
 "reasonReference": [{"reference": "Condition/cond-t2dm", "display": "Type 2 diabetes mellitus"}],
 "description": "Diabetes follow-up: review A1c, medications, trial discussion",
 "start": "2026-05-29T09:00:00-07:00", "end": "2026-05-29T09:20:00-07:00", "created": "2026-05-27T10:00:00-07:00",
 "slot": [{"reference": "Slot/slot-20260529-0900"}],
 "participant": [
   {"actor": {"reference": "Patient/pat-alvarez", "display": "Margarita Alvarez"}, "required": "required", "status": "accepted"},
   {"type": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationType", "code": "ATND"}]}],
    "actor": {"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"}, "required": "required", "status": "accepted"},
   {"actor": {"reference": "Location/loc-clinic-3", "display": "Exam Room 3, Verdugo Community Health Center"}, "required": "required", "status": "accepted"}]}
```

**get_visit_prep_summary — composite advisory (labeled "suggestion")**
```json
{"patient": {"id": "pat-alvarez", "name": "Margarita Alvarez", "age": 58, "gender": "female"},
 "active_conditions": [{"code": "44054006", "display": "Type 2 diabetes mellitus"}, {"code": "59621000", "display": "Essential hypertension"}],
 "latest_vitals": {"blood_pressure": "138/86 mmHg (2026-05-20)", "heart_rate": "78 /min", "bmi": "31.2 kg/m2", "weight": "178 [lb_av]"},
 "latest_labs": [{"loinc": "4548-4", "display": "Hemoglobin A1c", "value": "8.1 %", "target": "< 7.0 %", "at_target": false},
                 {"loinc": "2345-7", "display": "Glucose [Mass/volume] in Serum or Plasma", "value": "142 mg/dL", "reference_range": "70-130", "at_target": false}],
 "active_medications": [{"id": "medreq-metformin", "display": "metformin hydrochloride 500 MG Oral Tablet", "rxcui": "861007", "resolved": true},
                        {"id": "medreq-lisinopril", "display": "lisinopril 10 MG Oral Tablet", "rxcui": "314076", "resolved": true}],
 "boxed_warning_flags": [{"rxcui": "6809", "display": "metformin", "label": "LACTIC ACIDOSIS: ... discontinue metformin at the time of or prior to the procedure ..."}],
 "allergy_conflicts": [],
 "recruiting_trials": [{"nct_id": "NCT04550104", "brief_title": "A Study of Dapagliflozin in Adults With Type 2 Diabetes", "status": "RECRUITING", "phase": "PHASE3"}],
 "next_free_slots": [{"slot_id": "slot-20260529-0900", "start": "2026-05-29T09:00:00-07:00", "practitioner": "Dr Ken Oyama"}],
 "verdict": "yellow",
 "note": "suggestion"}
```