# Research Report: HealthBridge

---

## 1. Existing-Environment Analysis

**Domains currently covered:**

| Domain | Environments | Count |
|--------|-------------|-------|
| travel | FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, CarRental, CarRentalLegacy, RailConnect, TrainBooking, ActivityBooking, CorporateTravelBooking, TravelGuard | 11 |
| finance | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | 6 |
| resource | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | 5 |
| security | IAManager | 1 |
| ip | DnsManager | 1 |
| code | DevPlatform | 1 |
| social_media | SocialConnect | 1 |
| film | CinemaPro | 1 |
| **academic** | — | **0** |
| **legal** | — | **0** |
| **health** | — | **0** |
| **energy** | — | **0** |
| **environment** | — | **0** |
| **agriculture** | — | **0** |
| **business** | — | **0** |
| **gaming** | — | **0** |

**Key findings:**
- The **health** domain is completely absent despite being a massive industry with highly complex, well-documented APIs (HL7 FHIR, Epic, Cerner, athenahealth).
- No existing environment models healthcare workflows — patient registration, appointment scheduling, clinical encounters, medication prescribing/dispensing, lab results, insurance processing, or diagnosis coding.
- Healthcare APIs have uniquely rich state machines (Encounter: planned→arrived→triaged→in-progress→finished→completed; MedicationRequest: active→on-hold→ended→stopped→completed→cancelled), cross-entity dependencies (prescriptions require active Patient + valid Practitioner + valid Encounter), and regulatory constraints (HIPAA privacy, DEA controlled-substance schedules, ICD-10 coding, prior authorization).
- This represents the largest domain coverage gap and the richest opportunity for deliberate complexity.

---

## 2. Proposed Research Directions

### Direction A: **HealthBridge** (health domain)
An Electronic Health Records (EHR) and Practice Management platform modeled on the HL7 FHIR R4 standard. Agents manage patients, practitioners, appointments, encounters, medical conditions, medication prescribing and dispensing, lab observations, and insurance coverage. The environment enforces clinical workflow state machines, HIPAA-style consent rules, DEA controlled-substance schedules, ICD-10 diagnosis coding, medication interaction checks, refill limits, prior authorization dependencies, and time-bound validity periods.

### Direction B: **Contractor** (legal domain)
A contract lifecycle management platform inspired by DocuSign and Ironclad APIs. Agents manage contract templates, negotiation, e-signature workflows, approval chains, clause libraries, versioning, expiry, renewal, and audit trails. Complexity comes from multi-party approval routing, jurisdiction-specific clause validation, signature-order enforcement, and time-bound acceptance windows.

### Direction C: **CropManager** (agriculture domain)
A farm management platform inspired by climate and agronomy data APIs. Agents manage fields, crop plantings, irrigation schedules, fertilizer/pesticide applications, harvest tracking, and regulatory compliance. Complexity comes from seasonal timing constraints, input compatibility rules, weather-dependent operations, yield prediction, and subsidy/insurance compliance.

### Commitment

I commit to **HealthBridge** (health domain). Rationale:

1. **Largest coverage gap**: health is the most critical missing domain with zero existing environments.
2. **Richest API foundation**: FHIR (Fast Healthcare Interoperability Resources) is a mature, extensively documented REST API standard with 150+ resource types, used by Epic, Cerner, athenahealth, and mandated by the 21st Century Cures Act.
3. **Natural complexity**: Clinical workflows have inherently complex state machines, cross-entity dependencies, regulatory constraints, and real-world rules that map perfectly to the "design APIs with complexity" pattern.
4. **Maximum educational value**: Healthcare interoperability is both technically challenging and societally important — an ideal testbed for agent orchestration.

---

## 3. Overview

**HealthBridge** simulates a cloud-based Electronic Health Records (EHR) and Practice Management platform modeled on the HL7 FHIR R4 standard. It allows agents to manage the full lifecycle of patient care in a clinical setting.

**Core Resources and Relationships:**
- **Patient** — The central subject of care. Must exist before any clinical activity.
- **Practitioner** — Healthcare providers (doctors, nurses) who deliver care.
- **Organization** — Healthcare facilities (hospitals, clinics, pharmacies).
- **Appointment** — A planned meeting between patient and practitioner for a specific date/time. Can transition to an Encounter.
- **Encounter** — An actual patient-practitioner interaction with a rich state machine (planned→arrived→triaged→in-progress→on-hold→discharged→completed→cancelled). Most other resources are scoped to an Encounter.
- **Condition** — Diagnoses recorded using ICD-10 codes. Linked to Patients and Encounters.
- **MedicationRequest** — A prescription or medication order. Has its own state machine (active→on-hold→ended→stopped→completed→cancelled→draft). Contains dosage instructions, refill authorizations, and substitution rules.
- **MedicationDispense** — The pharmacy's response to a MedicationRequest. States: preparation→in-progress→completed→cancelled→on-hold.
- **Observation** — Clinical measurements (vital signs, lab results). Linked to Patients and Encounters.
- **Coverage** — Insurance/payer information for billing and prior authorization.
- **AllergyIntolerance** — Patient allergy records that affect medication prescribing.
- **Consent** — HIPAA-style patient privacy authorizations that restrict data access.

---

## 4. Research Findings

### 4.1 HL7 FHIR R4 Standard

**Source:** HL7 FHIR Specification v4.0.1 (R4), the normative release used in production.

- FHIR (Fast Healthcare Interoperability Resources) defines a RESTful API with resources exchanged as JSON or XML.
- Each resource has a `resourceType`, `id`, `meta` (versionId, lastUpdated, profile, security, tag), and domain-specific fields.
- FHIR uses "modifier elements" (flagged `?!`) that can change the clinical meaning — systems must handle them.
- FHIR search is standardized: `GET /Resource?param=value&_sort=field&_count=N&_include=Resource:param`.

**Key FHIR endpoints for our environment:**
- `Patient` — CRUD + search by name, identifier, birthdate, etc.
- `Practitioner` — CRUD + search by name, identifier.
- `Organization` — CRUD + search by name, type.
- `Appointment` — CRUD + search by patient, practitioner, date range, status.
- `Encounter` — CRUD + search by patient, practitioner, date, status. Status has lifecycle: planned → arrived → triaged → in-progress → on-hold → discharged → completed → cancelled → entered-in-error.
- `Condition` — CRUD + search by patient, encounter, code (ICD-10), clinicalStatus.
- `MedicationRequest` — CRUD + search by patient, encounter, status, medication. Status: draft → active → on-hold → completed → stopped → cancelled → entered-in-error → unknown.
- `MedicationDispense` — CRUD. Status: preparation → in-progress → completed → cancelled → on-hold → stopped → entered-in-error → declined.
- `Observation` — CRUD + search by patient, encounter, code (LOINC), category, date. Status: registered → preliminary → final → amended → corrected → cancelled → entered-in-error.
- `Coverage` — Insurance coverage details. Contains beneficiary, payor, relationship, period, order.
- `AllergyIntolerance` — CRUD. ClinicalStatus: active → inactive → resolved. VerificationStatus: unconfirmed → confirmed → refuted → entered-in-error.
- `Consent` — CRUD. Status: draft → proposed → active → rejected → inactive → entered-in-error.

### 4.2 Appointment Status Lifecycle (from FHIR R4)

From the HL7 Appointment specification:
- `proposed` — Initial state when appointment is created.
- `pending` — Some participants have not yet responded.
- `booked` — All participants have accepted; the appointment is confirmed.
- `arrived` — The patient has arrived at the location.
- `fulfilled` — The appointment has been completed and resulted in an Encounter.
- `cancelled` — The appointment was cancelled.
- `noshow` — The patient did not show up.
- `entered-in-error` — The appointment was created in error.

Key: An Appointment with status `fulfilled` links to an Encounter via `Encounter.appointment`.

### 4.3 Encounter Status Lifecycle (from FHIR R4)

Statuses: `planned` → `arrived` → `triaged` → `in-progress` → `on-hold` → `discharged` → `completed` → `cancelled` → `discontinued` → `entered-in-error` → `unknown`.

Valid transitions (not all are forward):
- `planned` → `arrived` (patient shows up)
- `planned` → `cancelled` (cancelled before patient arrives)
- `arrived` → `triaged` (initial assessment done)
- `arrived` → `cancelled` (patient leaves before being seen)
- `triaged` → `in-progress` (active care begins)
- `in-progress` → `on-hold` (care paused)
- `on-hold` → `in-progress` (care resumes)
- `in-progress` → `discharged` (patient discharged but encounter not finalized)
- `discharged` → `completed` (all documentation done)
- `in-progress` → `completed` (direct completion for ambulatory)
- Any→ `cancelled` (abandoned)
- `completed` → `entered-in-error` (error correction)

### 4.4 MedicationRequest Status Lifecycle (from FHIR R4)

From the MedicationRequest specification:
- `draft` → `active` (prescription is authorized and can be filled)
- `draft` → `cancelled` (never activated)
- `active` → `on-hold` (paused, e.g., awaiting lab results)
- `active` → `completed` (all refills dispensed, course finished)
- `active` → `stopped` (discontinued by practitioner)
- `active` → `cancelled` (voided)
- `on-hold` → `active` (resumed)
- `on-hold` → `stopped` (discontinued while on hold)
- `completed` → `entered-in-error`
- `stopped` → `entered-in-error`

Key constraints from FHIR:
- `intent` distinguishes `proposal` | `plan` | `order` | `original-order` | `reflex-order` | `filler-order` | `instance-order` | `option`.
- `priority`: `routine` | `urgent` | `asap` | `stat`.
- `dosageInstruction` contains structured dosage (timing, dose, route, rate).
- `dispenseRequest.numberOfRepeatsAllowed` — number of refills (0 means no refills).
- `dispenseRequest.validityPeriod` — time window when the prescription is valid.
- `substitution.allowedBoolean` — whether generic substitution is permitted.

### 4.5 MedicationDispense Lifecycle (from FHIR R4)

From the MedicationDispense specification:
- `preparation` → `in-progress` (being filled)
- `preparation` → `cancelled` (filling abandoned)
- `in-progress` → `completed` (dispensed and handed over)
- `in-progress` → `on-hold` (waiting for stock or clarification)
- `on-hold` → `in-progress` (resumed)
- `in-progress` → `cancelled` (dispensing cancelled)
- `completed` → `entered-in-error`
- Special: `declined` — pharmacy declined to dispense.

### 4.6 Real-World Medical Constraints

**DEA Controlled Substance Schedules** (from US Drug Enforcement Administration):
- **Schedule I** (C1): No accepted medical use (not prescribable).
- **Schedule II** (C2): High abuse potential (oxycodone, fentanyl, Adderall). Requires written/electronic prescription. No refills. 90-day supply max.
- **Schedule III** (C3): Moderate abuse potential (Tylenol with codeine, testosterone). 5 refills in 6 months.
- **Schedule IV** (C4): Lower abuse potential (Xanax, Valium, Ambien). 5 refills in 6 months.
- **Schedule V** (C5): Low abuse potential (cough preparations with codeine). As directed.

**HIPAA Privacy Rule** (from HHS):
- Patients must provide written authorization (Consent) for disclosures beyond treatment, payment, and operations.
- Minimum necessary standard applies.
- Patients have the right to access, amend, and request restrictions on their health information.
- Breach notification required for unsecured PHI.

**Medication Contraindications** (from FDA):
- Drug-drug interactions can be severe (e.g., Warfarin + NSAIDs = bleeding risk; MAOIs + SSRIs = serotonin syndrome).
- Drug-allergy interactions: penicillin allergy → avoid all beta-lactams.
- Pregnancy categories (A, B, C, D, X) for medications.

**Insurance Prior Authorization** (from CMS):
- Certain medications and procedures require pre-approval from the insurance company before they can be performed/dispensed.
- Prior authorization requests include clinical justification (diagnosis codes, lab results, previous treatments tried).
- Authorization may be approved, denied, or pended for more information.

### 4.7 ICD-10 Diagnosis Codes (Reference Data)

Most common outpatient ICD-10 codes from CMS data:
- I10 — Essential (primary) hypertension
- E11.9 — Type 2 diabetes mellitus without complications
- M54.5 — Low back pain
- E78.5 — Hyperlipidemia
- J45.909 — Unspecified asthma
- F32.9 — Major depressive disorder
- I50.9 — Heart failure
- N39.0 — Urinary tract infection
- J06.9 — Acute upper respiratory infection
- R51 — Headache
- J18.9 — Pneumonia
- E66.9 — Obesity
- G47.33 — Obstructive sleep apnea
- M17.9 — Osteoarthritis of knee
- F41.9 — Anxiety disorder
- K21.9 — Gastro-esophageal reflux disease
- N18.9 — Chronic kidney disease
- E03.9 — Hypothyroidism
- D50.9 — Iron deficiency anemia
- L03.90 — Cellulitis

### 4.8 LOINC Codes for Common Lab Observations

From the Regenstrief LOINC database:
- 2339-0 — Glucose [Mass/volume] in Blood
- 2345-7 — Glucose [Mass/volume] in Serum or Plasma
- 6299-2 — Urea Nitrogen [Mass/volume] in Serum or Plasma (BUN)
- 38483-4 — Creatinine [Mass/volume] in Blood
- 2951-2 — Sodium [Moles/volume] in Serum or Plasma
- 2823-3 — Potassium [Moles/volume] in Serum or Plasma
- 2075-0 — Chloride [Moles/volume] in Serum or Plasma
- 2028-9 — Carbon dioxide [Moles/volume] in Serum or Plasma
- 718-7 — Hemoglobin [Mass/volume] in Blood
- 4544-3 — Hematocrit [Volume fraction] of Blood
- 6690-2 — Leukocytes [#/volume] in Blood (WBC)
- 777-3 — Platelets [#/volume] in Blood
- 2093-3 — Total Cholesterol [Mass/volume] in Serum or Plasma
- 2089-1 — LDL Cholesterol [Mass/volume] in Serum or Plasma
- 2085-9 — HDL Cholesterol [Mass/volume] in Serum or Plasma
- 2571-8 — Triglyceride [Mass/volume] in Serum or Plasma
- 42757-8 — Estimated GFR (eGFR)
- 1751-7 — Albumin [Mass/volume] in Serum or Plasma
- 3084-1 — Alanine aminotransferase (ALT) [Enzymatic activity]
- 1920-8 — Aspartate aminotransferase (AST) [Enzymatic activity]

### 4.9 Common Medications for Reference Data

From FDA/NLM RxNorm data:
| Medication | Strength | Form | DEA Schedule | Common Uses |
|-----------|----------|------|-------------|-------------|
| Lisinopril | 10 mg, 20 mg | Tablet | None | Hypertension |
| Metformin | 500 mg, 1000 mg | Tablet | None | Type 2 Diabetes |
| Amlodipine | 5 mg, 10 mg | Tablet | None | Hypertension |
| Atorvastatin | 10 mg, 20 mg, 40 mg | Tablet | None | Hyperlipidemia |
| Omeprazole | 20 mg, 40 mg | Capsule | None | GERD |
| Albuterol | 90 mcg/actuation | Inhaler | None | Asthma |
| Levothyroxine | 25 mcg, 50 mcg, 100 mcg | Tablet | None | Hypothyroidism |
| Metoprolol | 25 mg, 50 mg | Tablet | None | Hypertension |
| Warfarin | 1 mg, 2 mg, 5 mg | Tablet | None | Anticoagulation |
| Ibuprofen | 200 mg, 400 mg, 600 mg | Tablet | None | Pain/Inflammation |
| Oxycodone | 5 mg, 10 mg | Tablet | CII | Pain |
| Alprazolam | 0.25 mg, 0.5 mg, 1 mg | Tablet | CIV | Anxiety |
| Fentanyl | 25 mcg/hr, 50 mcg/hr | Patch | CII | Pain |
| Amoxicillin | 250 mg, 500 mg | Capsule | None | Infection |
| Azithromycin | 250 mg, 500 mg | Tablet | None | Infection |

---

## 5. Entities

### 5.1 Patient

**Purpose:** Demographics and administrative information about an individual receiving healthcare. A Patient record must exist before any clinical activity. Each patient has a unique Medical Record Number (MRN).

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| patient_id | string | Auto-generated, prefix "P-" | — | Unique patient identifier (MRN) |
| identifier | string | 1-64 chars | — | External identifier (e.g., SSN, driver's license) |
| active | boolean | — | true | Whether this patient record is in active use |
| first_name | string | 1-100 chars | — | Given name |
| last_name | string | 1-100 chars | — | Family name |
| date_of_birth | string (date) | Must be in past, ISO 8601 | — | Date of birth |
| gender | string | male, female, other, unknown | unknown | Administrative gender |
| address_line | string | 1-200 chars | — | Street address |
| city | string | 1-100 chars | — | City |
| state | string | 2-char ISO state code | — | State/province |
| postal_code | string | 5-10 chars | — | Postal code |
| phone | string | 10-20 chars | — | Primary phone number |
| email | string | Valid email format | — | Email address |
| marital_status | string | never-married, married, divorced, widowed, separated, unknown | unknown | Marital status |
| general_practitioner_id | string (ref) | Reference to Practitioner | null | Patient's primary care provider |
| managing_organization_id | string (ref) | Reference to Organization | null | Organization that maintains this record |
| deceased | boolean | — | false | Whether the patient is deceased |
| deceased_date_time | string (datetime) | Only if deceased=true | null | Date/time of death |
| created_at | string (datetime) | Auto-generated, ISO 8601 | — | Record creation timestamp |
| updated_at | string (datetime) | Auto-generated, ISO 8601 | — | Record last update timestamp |

### 5.2 Practitioner

**Purpose:** A healthcare provider (doctor, nurse, pharmacist) who delivers clinical services. Must be associated with at least one Organization.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| practitioner_id | string | Auto-generated, prefix "PR-" | — | Unique practitioner identifier |
| identifier | string | 1-64 chars | — | Professional license number (e.g., DEA number, NPI) |
| active | boolean | — | true | Whether the practitioner is active |
| first_name | string | 1-100 chars | — | Given name |
| last_name | string | 1-100 chars | — | Family name |
| specialty | string | See reference data | — | Clinical specialty (e.g., Cardiology, Family Medicine) |
| qualification | string | 1-200 chars | — | Professional qualification (e.g., MD, DO, PharmD) |
| dea_number | string | 9 chars (2 letters + 7 digits) | null | DEA registration number for controlled substances |
| npi_number | string | 10 digits | null | National Provider Identifier |
| phone | string | 10-20 chars | — | Contact phone |
| email | string | Valid email format | — | Email address |
| organization_id | string (ref) | Reference to Organization | — | Primary practice organization |
| created_at | string (datetime) | Auto-generated | — | Record creation timestamp |

### 5.3 Organization

**Purpose:** A healthcare facility (hospital, clinic, pharmacy) that provides services. Organizations own patient records, employ practitioners, and serve as the service provider for Encounters.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| organization_id | string | Auto-generated, prefix "ORG-" | — | Unique organization identifier |
| name | string | 1-200 chars, unique | — | Organization name |
| type | string | clinic, hospital, pharmacy, laboratory, nursing_home, pharmacy | — | Type of healthcare facility |
| active | boolean | — | true | Whether the organization is active |
| address_line | string | 1-200 chars | — | Street address |
| city | string | 1-100 chars | — | City |
| state | string | 2-char ISO state code | — | State |
| postal_code | string | 5-10 chars | — | Postal code |
| phone | string | 10-20 chars | — | Contact phone |
| email | string | Valid email format | — | Email address |
| npi_number | string | 10 digits | null | Organizational NPI |
| created_at | string (datetime) | Auto-generated | — | Record creation timestamp |

### 5.4 Appointment

**Purpose:** A booking of a healthcare event between a patient and healthcare provider(s) for a specific date/time. Can result in an Encounter when fulfilled.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| appointment_id | string | Auto-generated, prefix "APT-" | — | Unique appointment identifier |
| status | string | proposed, pending, booked, arrived, fulfilled, cancelled, noshow, entered-in-error | proposed | Current appointment status |
| patient_id | string (ref) | Reference to Patient, required | — | The patient for this appointment |
| practitioner_id | string (ref) | Reference to Practitioner, required | — | The practitioner for this appointment |
| organization_id | string (ref) | Reference to Organization, required | — | The organization where appointment occurs |
| start_time | string (datetime) | Must be in future on creation, ISO 8601 | — | Scheduled start date/time |
| end_time | string (datetime) | Must be after start_time, ISO 8601 | — | Scheduled end date/time |
| minutes_duration | integer | 5-240 | 30 | Duration in minutes |
| appointment_type | string | routine, followup, urgent, emergency, checkup, consultation, procedure, virtual | routine | Type of appointment |
| reason_code | string | ICD-10 code or free text | — | Reason for the appointment |
| description | string | 0-500 chars | "" | Free-text description |
| slot_id | string | — | null | Reference to a specific time slot |
| created_at | string (datetime) | Auto-generated | — | Creation timestamp |
| encounter_id | string (ref) | Reference to Encounter, set when fulfilled | null | The Encounter resulting from this appointment |

**Status State Machine:**
- `proposed` → `pending` (when some participants notified)
- `proposed` → `cancelled` (cancelled before booking)
- `pending` → `booked` (all participants confirmed)
- `pending` → `cancelled` (cancelled before booking)
- `booked` → `arrived` (patient checked in)
- `booked` → `cancelled` (cancelled by patient or provider)
- `booked` → `noshow` (patient didn't arrive)
- `arrived` → `fulfilled` (appointment completed → Encounter created)
- `fulfilled` → `entered-in-error`

### 5.5 Encounter

**Purpose:** An interaction between a patient and healthcare provider(s) for the purpose of providing healthcare service(s). This is the central clinical record around which other resources (Conditions, MedicationRequests, Observations) are organized.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| encounter_id | string | Auto-generated, prefix "ENC-" | — | Unique encounter identifier |
| status | string | planned, arrived, triaged, in-progress, on-hold, discharged, completed, cancelled, discontinued, entered-in-error | planned | Current encounter status |
| class | string | inpatient, outpatient, ambulatory, emergency, home-health, virtual, other | outpatient | Classification of the encounter |
| type | string | See reference data | — | Specific type (e.g., "General examination", "Consultation") |
| priority | integer | 1-5 | 3 | Urgency (1=highest, 5=lowest) |
| patient_id | string (ref) | Reference to Patient, required | — | The patient |
| practitioner_id | string (ref) | Reference to Practitioner, required | — | Primary practitioner |
| organization_id | string (ref) | Reference to Organization, required | — | Service provider organization |
| appointment_id | string (ref) | Reference to Appointment | null | The appointment that led to this encounter |
| actual_start_time | string (datetime) | ISO 8601 | null | When the encounter actually began |
| actual_end_time | string (datetime) | ISO 8601, must be after start_time | null | When the encounter actually ended |
| reason_code | string | ICD-10 code | — | Primary reason for encounter |
| diagnosis_code | string | ICD-10 code | null | Primary diagnosis (set during encounter) |
| subject_status | string | arrived, triaged, receiving-care, on-leave, departed, discharged | null | Patient-specific status within the encounter |
| created_at | string (datetime) | Auto-generated | — | Creation timestamp |
| updated_at | string (datetime) | Auto-generated | — | Last update timestamp |

**Status State Machine (simplified FHIR R4):**
- `planned` → `arrived` (patient is present)
- `planned` → `cancelled` (cancelled before patient arrives)
- `arrived` → `triaged` (initial assessment done)
- `arrived` → `cancelled` (patient left before triage)
- `triaged` → `in-progress` (active care begins)
- `in-progress` → `on-hold` (care paused, e.g., awaiting test results)
- `on-hold` → `in-progress` (care resumed)
- `in-progress` → `discharged` (patient released, but documentation may be pending)
- `in-progress` → `completed` (direct completion for simple outpatient visits)
- `discharged` → `completed` (all documentation finalized)
- `completed` → `entered-in-error` (error correction)
- Any status except `completed` → `cancelled` or `discontinued`

### 5.6 Condition

**Purpose:** A diagnosis or medical condition associated with a patient, recorded using ICD-10 codes. Conditions can be linked to specific Encounters.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| condition_id | string | Auto-generated, prefix "CND-" | — | Unique condition identifier |
| patient_id | string (ref) | Reference to Patient, required | — | The patient |
| encounter_id | string (ref) | Reference to Encounter | null | The encounter where this was diagnosed |
| code | string | Valid ICD-10 code, required | — | ICD-10 diagnosis code |
| display_name | string | 1-300 chars | — | Human-readable diagnosis name |
| clinical_status | string | active, recurrence, relapse, inactive, remission, resolved | active | Clinical status of the condition |
| verification_status | string | unconfirmed, provisional, differential, confirmed, refuted, entered-in-error | confirmed | Verification level |
| severity | string | mild, moderate, severe | moderate | Severity of the condition |
| onset_date | string (date) | Must be in past, ISO 8601 | — | When the condition began |
| recorded_date | string (datetime) | Auto-generated | — | When the condition was recorded |
| abatement_date | string (date) | ISO 8601, only if clinical_status=resolved | null | When the condition resolved |
| notes | string | 0-2000 chars | "" | Clinical notes |

### 5.7 MedicationRequest

**Purpose:** An order or prescription for a medication to be supplied to a patient. The core of the medication management workflow.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| medication_request_id | string | Auto-generated, prefix "MR-" | — | Unique identifier |
| status | string | draft, active, on-hold, completed, stopped, cancelled, entered-in-error, unknown | draft | Current status |
| intent | string | proposal, plan, order, original-order, reflex-order, filler-order, instance-order, option | order | Clinical intent |
| category | string | inpatient, outpatient, community, discharge | outpatient | Prescribing context |
| priority | string | routine, urgent, asap, stat | routine | Urgency |
| medication_code | string | Valid medication code (from reference data) | — | Medication identifier |
| medication_name | string | 1-200 chars | — | Human-readable medication name |
| patient_id | string (ref) | Reference to Patient, required | — | Patient receiving the medication |
| practitioner_id | string (ref) | Reference to Practitioner, required | — | Prescribing practitioner |
| encounter_id | string (ref) | Reference to Encounter | null | Encounter context |
| organization_id | string (ref) | Reference to Organization | — | Prescribing organization |
| dosage_instruction | string | 1-500 chars | — | e.g., "Take 1 tablet by mouth twice daily" |
| dosage_quantity | float | > 0 | 1 | Quantity per dose |
| dosage_unit | string | tablet, capsule, mg, mcg, ml, drop, puff, patch, injection | tablet | Unit of dosage |
| dosage_frequency | string | once_daily, twice_daily, three_times_daily, four_times_daily, every_4_hours, every_6_hours, every_8_hours, as_needed | twice_daily | Frequency of administration |
| dosage_route | string | oral, topical, intravenous, intramuscular, subcutaneous, inhalation, sublingual, rectal, ophthalmic | oral | Route of administration |
| quantity_per_dispense | integer | 1-1000 | 30 | Amount to dispense per fill |
| number_of_refills | integer | 0-12 | 0 | Number of refills authorized |
| validity_period_start | string (date) | ISO 8601 | — | When prescription becomes valid |
| validity_period_end | string (date) | ISO 8601, must be after start | — | When prescription expires |
| substitution_allowed | boolean | — | true | Whether generic substitution is permitted |
| course_of_therapy_type | string | continuous, acute, seasonal, PRN | acute | Therapeutic context |
| reason_code | string | ICD-10 code | — | Diagnosis for prescribing |
| authored_on | string (datetime) | Auto-generated | — | When the request was authored |
| prior_prescription_id | string (ref) | Reference to MedicationRequest | null | Previous prescription being replaced |
| dea_schedule | string | None, CII, CIII, CIV, CV | None | DEA controlled substance schedule (derived from medication) |
| requires_prior_auth | boolean | — | false | Whether prior authorization needed |
| prior_auth_status | string | not_required, required, pending, approved, denied | not_required | Prior authorization status |
| created_at | string (datetime) | Auto-generated | — | Creation timestamp |
| updated_at | string (datetime) | Auto-generated | — | Last update timestamp |

**Status State Machine (FHIR R4):**
- `draft` → `active` (prescriber signs/releases)
- `draft` → `cancelled` (never activated)
- `active` → `on-hold` (paused by practitioner)
- `active` → `completed` (course finished or all refills used)
- `active` → `stopped` (discontinued by practitioner)
- `active` → `cancelled` (voided)
- `on-hold` → `active` (resumed)
- `on-hold` → `stopped` (discontinued while on hold)
- `on-hold` → `cancelled` (voided while on hold)
- `completed` → `entered-in-error`
- `stopped` → `entered-in-error`

### 5.8 MedicationDispense

**Purpose:** The record of a medication being dispensed to/by a patient in response to a MedicationRequest.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| dispense_id | string | Auto-generated, prefix "DSP-" | — | Unique dispense identifier |
| status | string | preparation, in-progress, completed, cancelled, on-hold, stopped, entered-in-error, declined | preparation | Current status |
| medication_request_id | string (ref) | Reference to MedicationRequest, required | — | The prescription being filled |
| patient_id | string (ref) | Reference to Patient, required | — | Patient receiving the medication |
| dispenser_organization_id | string (ref) | Reference to Organization (type=pharmacy), required | — | Pharmacy dispensing the medication |
| practitioner_id | string (ref) | Reference to Practitioner | null | Pharmacist who dispensed |
| quantity_dispensed | integer | 1-1000 | — | Number of units dispensed |
| days_supply | integer | 1-90 | 30 | Expected duration of supply |
| when_prepared | string (datetime) | ISO 8601 | — | When the dispensing was prepared |
| when_handed_over | string (datetime) | ISO 8601, after when_prepared | null | When the medication was handed to patient |
| note | string | 0-1000 chars | "" | Dispensing notes |
| substitution_performed | boolean | — | false | Whether generic substitution was done |
| substituted_medication | string | 1-200 chars | null | Name of substituted medication if applicable |
| created_at | string (datetime) | Auto-generated | — | Creation timestamp |

### 5.9 Observation

**Purpose:** Clinical measurements, vital signs, or laboratory results associated with a patient. Examples: blood pressure, heart rate, lab test results.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| observation_id | string | Auto-generated, prefix "OBS-" | — | Unique observation identifier |
| status | string | registered, preliminary, final, amended, corrected, cancelled, entered-in-error | registered | Current status |
| category | string | vital-signs, laboratory, imaging, social-history, survey, exam, therapy | laboratory | Category of observation |
| code | string | LOINC code (see reference data) | — | Observation identifier |
| display_name | string | 1-300 chars | — | Human-readable name (e.g., "Blood Glucose") |
| patient_id | string (ref) | Reference to Patient, required | — | Subject of observation |
| encounter_id | string (ref) | Reference to Encounter | null | Encounter context |
| practitioner_id | string (ref) | Reference to Practitioner | null | Clinician who collected/ordered the observation |
| value_quantity | float | — | null | Numeric result value |
| value_unit | string | — | null | Unit of measure |
| value_string | string | 0-500 chars | null | Textual result value |
| value_code | string | 0-100 chars | null | Coded result (e.g., "positive", "negative") |
| interpretation | string | normal, abnormal, high, low, critical_high, critical_low, indeterminate, not_applicable | normal | Interpretation of result |
| reference_range_low | float | — | null | Lower bound of reference range |
| reference_range_high | float | — | null | Upper bound of reference range |
| issued_date | string (datetime) | ISO 8601 | — | When the observation was issued |
| effective_date_time | string (datetime) | ISO 8601 | — | When the observation was made |
| notes | string | 0-2000 chars | "" | Clinical notes |

### 5.10 Coverage

**Purpose:** Insurance or payer information for a patient. Used for billing eligibility verification and prior authorization.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| coverage_id | string | Auto-generated, prefix "COV-" | — | Unique coverage identifier |
| patient_id | string (ref) | Reference to Patient, required | — | Insured individual |
| payer_organization_id | string (ref) | Reference to Organization (type=insurance), required | — | Insurance company/payer |
| relationship | string | insured, subscriber, dependent, other | insured | Relationship to subscriber |
| subscriber_id | string | 1-50 chars | — | Member/group ID |
| subscriber_name | string | 1-200 chars | — | Name of subscriber |
| network | string | in-network, out-of-network, unknown | unknown | Network status |
| plan_name | string | 1-200 chars | — | Insurance plan name (e.g., "Blue Cross PPO") |
| plan_type | string | hmo, ppo, pos, epo, medicaid, medicare, tricare, other | ppo | Type of insurance plan |
| period_start | string (date) | ISO 8601 | — | Coverage start date |
| period_end | string (date) | ISO 8601 | — | Coverage end date |
| deductible_remaining | float | >= 0 | 0 | Remaining annual deductible |
| out_of_pocket_remaining | float | >= 0 | 0 | Remaining out-of-pocket maximum |
| copay_amount | float | >= 0 | 0 | Standard copay per visit |
| active | boolean | — | true | Whether coverage is currently active |
| created_at | string (datetime) | Auto-generated | — | Record creation timestamp |

### 5.11 AllergyIntolerance

**Purpose:** Record of a patient's allergy or intolerance to a substance. Critical for medication safety checks.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| allergy_id | string | Auto-generated, prefix "ALG-" | — | Unique allergy identifier |
| patient_id | string (ref) | Reference to Patient, required | — | Patient with the allergy |
| substance | string | 1-200 chars | — | Allergen substance (e.g., "Penicillin", "Peanuts") |
| clinical_status | string | active, inactive, resolved | active | Clinical status |
| verification_status | string | unconfirmed, confirmed, refuted, entered-in-error | confirmed | Verification status |
| type | string | allergy, intolerance | allergy | Whether it's a true allergy or intolerance |
| category | string | food, medication, environment, biologic | medication | Category of substance |
| criticality | string | low, high, unable-to-assess | high | Risk of harm from exposure |
| reaction | string | 1-500 chars | — | Description of typical reaction |
| onset_date | string (date) | ISO 8601 | — | When the allergy was first identified |
| recorded_date | string (datetime) | Auto-generated | — | When the allergy was recorded |
| notes | string | 0-1000 chars | "" | Clinical notes |

### 5.12 Consent

**Purpose:** Patient authorization (or restriction) for others to access or use their health information. Models HIPAA-style privacy consent.

| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| consent_id | string | Auto-generated, prefix "CNS-" | — | Unique consent identifier |
| patient_id | string (ref) | Reference to Patient, required | — | Patient giving/withholding consent |
| status | string | draft, proposed, active, rejected, inactive, entered-in-error | draft | Current consent status |
| scope | string | privacy, treatment, research, disclosure, all | treatment | Scope of consent |
| category | string | opt-in, opt-out, consent-for-treatment, disclosure-restriction, research-authorization, hipaa-authorization | opt-in | Type of consent |
| policy_text | string | 1-5000 chars | — | Description of what was agreed to |
| provision_type | string | permit, deny | permit | Whether it permits or denies the action |
| provision_actions | string | access, read, write, disclose, all | all | Specific actions covered |
| provision_purpose | string | treatment, payment, operations, research, marketing, all | treatment | Purpose of use |
| start_date | string (date) | ISO 8601 | — | When consent becomes effective |
| end_date | string (date) | ISO 8601, must be after start_date | null | When consent expires |
| signed_date | string (datetime) | ISO 8601 | — | When the patient signed |
| created_at | string (datetime) | Auto-generated | — | Record creation timestamp |

---

## 6. Tools

### 6.1 Patient Tools

#### `create_patient`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| first_name | string | — | Given name (1-100 chars) |
| last_name | string | — | Family name (1-100 chars) |
| date_of_birth | string (date) | — | Date of birth (ISO 8601, must be in past) |
| gender | string | "unknown" | male, female, other, unknown |
| address_line | string | — | Street address |
| city | string | — | City |
| state | string | — | 2-char state code |
| postal_code | string | — | Postal code (5-10 chars) |
| phone | string | — | Phone (10-20 chars) |
| email | string | — | Valid email |
| marital_status | string | "unknown" | never-married, married, divorced, widowed, separated, unknown |
| general_practitioner_id | string | null | Practitioner ID (must exist) |
| managing_organization_id | string | null | Organization ID (must exist) |

**Behavior:** Creates a new Patient with auto-generated patient_id (prefix "P-"). Sets active=true, created_at=now. Validates name, DOB (must be in past), email format, state code, and referenced entities exist.

**Return:** Created Patient object.

**Errors:** `InvalidParameterError` (validation), `ReferenceNotFoundError` (practitioner/organization not found).

#### `get_patient`
**Parameters:** `patient_id` (string)
**Behavior:** Returns the Patient object by ID.
**Return:** Patient object.
**Errors:** `NotFoundError` (patient not found).

#### `search_patients`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| name | string | null | Partial name search (first or last) |
| date_of_birth | string (date) | null | Filter by DOB |
| phone | string | null | Filter by phone |
| active | boolean | null | Filter by active status |
| page | integer | 1 | Page number |
| per_page | integer | 20 | Results per page (max 100) |

**Behavior:** Returns paginated list of patients matching filters. At least one filter must be provided.
**Return:** `{ patients: [...], total_count: int, page: int, per_page: int }`
**Errors:** `InvalidParameterError` (no filters).

#### `update_patient`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient to update |
| first_name | string | null | New first name |
| last_name | string | null | New last name |
| address_line | string | null | New address |
| city | string | null | New city |
| state | string | null | New state |
| postal_code | string | null | New postal code |
| phone | string | null | New phone |
| email | string | null | New email |
| marital_status | string | null | New marital status |
| active | boolean | null | New active status |
| general_practitioner_id | string | null | New PCP |
| managing_organization_id | string | null | New managing org |

**Behavior:** Updates mutable fields. Cannot change patient_id, date_of_birth, or gender after creation. If deceased=true, requires deceased_date_time.
**Return:** Updated Patient object.
**Errors:** `NotFoundError`, `ImmutableFieldError`, `InvalidParameterError`.

#### `delete_patient`
**Parameters:** `patient_id` (string)
**Behavior:** Soft-deletes a patient (sets active=false). Fails with `ConflictError` if the patient has active appointments, open encounters, or active medication requests.
**Return:** `{ deleted: true, patient_id: string }`
**Errors:** `NotFoundError`, `ConflictError`.

### 6.2 Practitioner Tools

#### `create_practitioner`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| first_name | string | — | Given name |
| last_name | string | — | Family name |
| specialty | string | — | Clinical specialty |
| qualification | string | — | Professional qualification |
| dea_number | string | null | DEA registration (9 chars) |
| npi_number | string | null | NPI (10 digits) |
| phone | string | — | Contact phone |
| email | string | — | Email |
| organization_id | string | — | Primary organization |

**Behavior:** Creates a new practitioner. Validates DEA number format (2 letters + 7 digits) if provided. NPI must be 10 digits if provided.
**Return:** Practitioner object.
**Errors:** `InvalidParameterError`, `ReferenceNotFoundError`.

#### `get_practitioner`, `search_practitioners`, `update_practitioner`, `delete_practitioner`
Similar CRUD pattern as Patient.

### 6.3 Organization Tools

#### `create_organization`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| name | string | — | Name (must be unique, 1-200 chars) |
| type | string | — | clinic, hospital, pharmacy, laboratory, nursing_home, insurance |
| address_line | string | — | Street address |
| city | string | — | City |
| state | string | — | 2-char state code |
| postal_code | string | — | Postal code |
| phone | string | — | Phone |
| email | string | — | Email |
| npi_number | string | null | Org NPI |

**Behavior:** Creates an organization. Name must be unique.
**Return:** Organization object.
**Errors:** `DuplicateNameError`, `InvalidParameterError`.

#### `get_organization`, `search_organizations`, `update_organization`, `delete_organization`
Similar CRUD pattern. Delete fails if organization has active practitioners, patients, or encounters.

### 6.4 Appointment Tools

#### `create_appointment`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient (must exist, active) |
| practitioner_id | string | — | Practitioner (must exist, active) |
| organization_id | string | — | Organization (must exist, active) |
| start_time | string (datetime) | — | ISO 8601 datetime |
| minutes_duration | integer | 30 | 5-240 |
| appointment_type | string | "routine" | routine, followup, urgent, checkup, consultation, procedure, virtual |
| reason_code | string | — | ICD-10 code or reason text |
| description | string | "" | Free text |

**Behavior:** Creates appointment in `proposed` status. Validates all referenced entities exist and are active. Checks practitioner is associated with organization. Validates start_time is in the future (by at least 15 minutes). Checks for schedule conflicts (practitioner has no overlapping appointment at same time).
**Return:** Appointment object.
**Errors:** `NotFoundError`, `ConflictError` (schedule conflict), `InvalidParameterError` (time in past).

#### `get_appointment`, `search_appointments`
**search_appointments parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | null | Filter by patient |
| practitioner_id | string | null | Filter by practitioner |
| organization_id | string | null | Filter by org |
| status | string | null | Filter by status |
| start_date_from | string (date) | null | Start date range |
| start_date_to | string (date) | null | End date range |
| page | integer | 1 | Pagination |
| per_page | integer | 20 | Max 100 |

#### `update_appointment_status`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| appointment_id | string | — | Target appointment |
| status | string | — | New status |

**Behavior:** Transitions appointment status. Validates transition is legal per state machine. If status=`fulfilled`, automatically creates an Encounter linked to this appointment.
**Return:** Updated Appointment (and optionally the created Encounter if fulfilled).
**Errors:** `NotFoundError`, `InvalidStateTransitionError`.

#### `cancel_appointment`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| appointment_id | string | — | Target appointment |
| reason | string | "" | Cancellation reason |

**Behavior:** Sets status to `cancelled`. Fails if status is already `fulfilled`, `cancelled`, or `entered-in-error`.
**Return:** Updated Appointment.
**Errors:** `NotFoundError`, `InvalidStateTransitionError`.

#### `check_availability`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| practitioner_id | string | — | Practitioner to check |
| organization_id | string | — | Organization |
| date | string (date) | — | Specific date (YYYY-MM-DD) |

**Behavior:** Returns available time slots for a practitioner on a given date based on their schedule and existing appointments. Each slot has start_time, end_time.
**Return:** `{ slots: [{ start_time, end_time }, ...] }`
**Errors:** `NotFoundError`.

### 6.5 Encounter Tools

#### `create_encounter`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient (must exist, active) |
| practitioner_id | string | — | Practitioner (must exist) |
| organization_id | string | — | Organization (must exist) |
| class | string | "outpatient" | inpatient, outpatient, ambulatory, emergency, home-health, virtual, other |
| type | string | "General examination" | Type of encounter |
| priority | integer | 3 | 1-5 |
| reason_code | string | — | ICD-10 reason code |
| appointment_id | string | null | Link to an appointment |

**Behavior:** Creates encounter in `planned` status. If appointment_id is provided, validates the appointment exists and sets the appointment status to `fulfilled`.
**Return:** Encounter object.
**Errors:** `NotFoundError`, `ConflictError` (if patient has another active encounter of same class).

#### `get_encounter`, `search_encounters`
**search_encounters parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | null | Filter |
| practitioner_id | string | null | Filter |
| organization_id | string | null | Filter |
| status | string | null | Filter |
| date_from | string (date) | null | Range start |
| date_to | string (date) | null | Range end |
| page | integer | 1 | Pagination |
| per_page | integer | 20 | Max 100 |

#### `update_encounter_status`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| encounter_id | string | — | Target encounter |
| status | string | — | New status |

**Behavior:** Transitions encounter status per state machine. Records timestamps: `actual_start_time` when status changes to `arrived` or `in-progress`; `actual_end_time` when status changes to `completed` or `cancelled`.
**Return:** Updated Encounter.
**Errors:** `NotFoundError`, `InvalidStateTransitionError`.

#### `add_diagnosis_to_encounter`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| encounter_id | string | — | Target encounter |
| condition_id | string | — | Condition to associate |
| use | string | "billing" | admission, billing, discharge, working |

**Behavior:** Associates a Condition with an Encounter as a diagnosis. Encounter must be in `in-progress`, `discharged`, or `completed` status.
**Return:** Updated Encounter.
**Errors:** `NotFoundError`, `InvalidStateError`.

### 6.6 Condition Tools

#### `create_condition`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| encounter_id | string | null | Encounter where diagnosed |
| code | string | — | ICD-10 code |
| clinical_status | string | "active" | active, recurrence, relapse, inactive, remission, resolved |
| verification_status | string | "confirmed" | unconfirmed, provisional, differential, confirmed, refuted, entered-in-error |
| severity | string | "moderate" | mild, moderate, severe |
| onset_date | string (date) | — | When condition began |
| notes | string | "" | Clinical notes |

**Behavior:** Creates a condition. Validates ICD-10 code against reference data. If encounter_id is provided, validates encounter belongs to the same patient.
**Return:** Condition object.
**Errors:** `NotFoundError`, `InvalidCodeError`, `MismatchedReferenceError`.

#### `search_conditions`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | null | Filter |
| encounter_id | string | null | Filter |
| code | string | null | Filter by ICD-10 code prefix |
| clinical_status | string | null | Filter |
| page | integer | 1 | Pagination |
| per_page | integer | 20 | Max 100 |

#### `update_condition`, `delete_condition`
Update allows changing clinical_status, severity, notes. Delete soft-removes.

### 6.7 MedicationRequest Tools

#### `create_medication_request`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| practitioner_id | string | — | Prescriber |
| encounter_id | string | null | Encounter context |
| organization_id | string | — | Prescribing org |
| medication_code | string | — | Medication code |
| intent | string | "order" | proposal, plan, order |
| priority | string | "routine" | routine, urgent, asap, stat |
| dosage_instruction | string | — | e.g., "Take 1 tablet twice daily" |
| dosage_quantity | float | 1 | Quantity per dose |
| dosage_unit | string | "tablet" | tablet, capsule, mg, mcg, ml |
| dosage_frequency | string | "twice_daily" | once_daily, twice_daily, three_times_daily, four_times_daily, every_4_hours, every_6_hours, every_8_hours, as_needed |
| dosage_route | string | "oral" | oral, topical, intravenous, intramuscular, subcutaneous, inhalation, sublingual, rectal, ophthalmic |
| quantity_per_dispense | integer | 30 | Amount per fill |
| number_of_refills | integer | 0 | Number of refills |
| validity_period_start | string (date) | — | When Rx is valid |
| validity_period_end | string (date) | — | When Rx expires |
| substitution_allowed | boolean | true | Generic substitution |
| course_of_therapy_type | string | "acute" | continuous, acute, seasonal, PRN |
| reason_code | string | — | ICD-10 diagnosis code |
| prior_prescription_id | string | null | Previous Rx being replaced |

**Behavior:** Creates MedicationRequest in `draft` status. Performs validation:
1. Patient and practitioner exist and are active.
2. Medication code is valid (from reference data).
3. DEA schedule check: if CII, `number_of_refills` must be 0 and validity period max 90 days.
4. If CIII/CIV, `number_of_refills` max 5 and validity period max 180 days.
5. Allergy check: If patient has an active allergy to the medication substance, a warning is raised (does not block creation but flags in notes).
6. Drug interaction check: If patient has other active medications, known interactions are flagged.
7. If requires_prior_auth is true (based on payer/medication), prior_auth_status is set to `required`.

**Return:** MedicationRequest object (with warnings if any).
**Errors:** `NotFoundError`, `InvalidCodeError`, `DEARestrictionError`, `InvalidParameterError`.

#### `get_medication_request`, `search_medication_requests`
**search_medication_requests parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | null | Filter |
| practitioner_id | string | null | Filter |
| encounter_id | string | null | Filter |
| status | string | null | Filter |
| medication_code | string | null | Filter |
| page | integer | 1 | Pagination |
| per_page | integer | 20 | Max 100 |

#### `update_medication_request_status`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| medication_request_id | string | — | Target |
| status | string | — | New status |
| status_reason | string | null | Reason for change |

**Behavior:** Transitions status per MedicationRequest state machine. If transitioning from `draft` to `active`, performs all validation checks (allergy, interaction, DEA, prior auth). If prior_auth_status is `required` or `pending`, blocks transition to `active`.
**Return:** Updated MedicationRequest.
**Errors:** `NotFoundError`, `InvalidStateTransitionError`, `PriorAuthorizationRequiredError`, `AllergyConflictError`.

#### `dispense_medication`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| medication_request_id | string | — | Prescription to fill |
| dispenser_organization_id | string | — | Pharmacy organization |
| quantity_dispensed | integer | — | Amount dispensed |
| days_supply | integer | 30 | Days supply |
| substitution_performed | boolean | false | Whether generic was substituted |
| substituted_medication | string | null | Name if substituted |
| note | string | "" | Dispensing notes |

**Behavior:** Creates a MedicationDispense in `preparation` status linked to the MedicationRequest. Validates:
1. MedicationRequest is in `active` status.
2. Quantity_dispensed ≤ quantity_per_dispense.
3. Validity period has not expired.
4. Number of refills has not been exceeded (tracks cumulative fills).
5. If CII, only one dispense allowed (no refills).

Then auto-transitions through `preparation → in-progress → completed`.

**Return:** Created MedicationDispense object.
**Errors:** `NotFoundError`, `InvalidStateError`, `RefillLimitExceededError`, `PrescriptionExpiredError`, `QuantityExceededError`.

### 6.8 Observation Tools

#### `create_observation`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| encounter_id | string | null | Encounter context |
| practitioner_id | string | null | Ordering clinician |
| category | string | "laboratory" | vital-signs, laboratory, imaging, social-history, survey, exam, therapy |
| code | string | — | LOINC code |
| value_quantity | float | null | Numeric value |
| value_unit | string | null | Unit |
| value_string | string | null | Text value |
| value_code | string | null | Coded value |
| interpretation | string | "normal" | normal, abnormal, high, low, critical_high, critical_low |
| reference_range_low | float | null | Reference low |
| reference_range_high | float | null | Reference high |
| effective_date_time | string (datetime) | — | When observed |
| notes | string | "" | Notes |

**Behavior:** Creates an Observation in `preliminary` status. Validates LOINC code. Sets interpretation automatically based on value vs. reference range if not provided.
**Return:** Observation object.
**Errors:** `NotFoundError`, `InvalidCodeError`.

#### `finalize_observation`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| observation_id | string | — | Target |

**Behavior:** Transitions from `preliminary` to `final`.
**Return:** Updated Observation.
**Errors:** `NotFoundError`, `InvalidStateError`.

#### `search_observations`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | null | Filter |
| encounter_id | string | null | Filter |
| category | string | null | Filter |
| code | string | null | Filter by LOINC prefix |
| status | string | null | Filter |
| date_from | string (datetime) | null | Date range start |
| date_to | string (datetime) | null | Date range end |
| page | integer | 1 | Pagination |
| per_page | integer | 20 | Max 100 |

### 6.9 Coverage & Prior Auth Tools

#### `create_coverage`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Insured patient |
| payer_organization_id | string | — | Insurance org (type=insurance) |
| relationship | string | "insured" | insured, subscriber, dependent, other |
| subscriber_id | string | — | Member ID |
| subscriber_name | string | — | Subscriber name |
| network | string | "unknown" | in-network, out-of-network, unknown |
| plan_name | string | — | Plan name |
| plan_type | string | "ppo" | hmo, ppo, pos, epo, medicaid, medicare, tricare, other |
| period_start | string (date) | — | Start date |
| period_end | string (date) | — | End date |
| deductible_remaining | float | 0 | $0-$10000 |
| out_of_pocket_remaining | float | 0 | $0-$20000 |
| copay_amount | float | 0 | $0-$100 |

#### `check_eligibility`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| service_type | string | — | office_visit, medication, lab, imaging, procedure, emergency |

**Behavior:** Returns coverage eligibility for the specified service. Checks if patient has active coverage covering the service period. Returns deductible/copay info.
**Return:** `{ eligible: bool, coverage_id: string, plan_name: string, copay: float, deductible_remaining: float, network: string }`
**Errors:** `NotFoundError` (no active coverage).

#### `submit_prior_auth`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| medication_request_id | string | — | Medication needing auth |
| clinical_justification | string | — | Supporting clinical info |

**Behavior:** Creates a prior authorization request. Checks that the patient has active coverage. Returns one of: `approved`, `denied`, `pended` based on a deterministic rule (e.g., automatically approved for standard non-CII meds; pended for CII; denied if no clinical justification provided).
**Return:** `{ authorization_id: string, status: string, ... }`
**Errors:** `NotFoundError`.

### 6.10 Allergy & Consent Tools

#### `create_allergy`, `search_allergies`, `delete_allergy`
Standard CRUD for AllergyIntolerance. Delete is soft (sets status to resolved).

#### `create_consent`, `get_consent`, `update_consent_status`, `delete_consent`
Standard CRUD for Consent. Delete only allowed if status is `draft` or `rejected`.

### 6.11 Clinical Safety Tools

#### `check_drug_interactions`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| medication_code | string | — | Proposed medication |

**Behavior:** Returns a list of potential drug-drug and drug-allergy interactions between the proposed medication and the patient's active medications/allergies.
**Return:** `{ interactions: [{ severity: string, description: string, interacting_medication: string }], allergies: [{ substance: string, criticality: string }] }`
**Errors:** `NotFoundError`.

#### `get_patient_medication_history`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| patient_id | string | — | Patient |
| status | string | null | Filter by Rx status |

**Behavior:** Returns all medication requests (active and historical) for a patient, with associated dispense records.
**Return:** `{ medication_requests: [...], dispenses: [...] }`
**Errors:** `NotFoundError`.

---

## 7. Complexity Design

### Resource Lifecycle and State Machines

**Appointment State Machine:**
```
proposed → pending → booked → arrived → fulfilled (+ creates Encounter)
                                              ↘ noshow
         ↘ cancelled (from any pre-fulfilled state)
         → entered-in-error (from fulfilled)
```

**Encounter State Machine:**
```
planned → arrived → triaged → in-progress → on-hold ↔ in-progress
                                      ↘ discharged → completed
                                      ↘ completed (for simple visits)
         ↘ cancelled / discontinued (from planned, arrived, triaged)
         → entered-in-error (from completed, cancelled)
```

**MedicationRequest State Machine:**
```
draft → active → on-hold ↔ active
           ↘ completed (course finished)
           ↘ stopped (discontinued)
           ↘ cancelled
      → entered-in-error (from completed, stopped, cancelled)
```

**MedicationDispense State Machine:**
```
preparation → in-progress → completed
         ↘ cancelled
         ↘ on-hold → in-progress
         ↘ declined
```

### Rules

**R1 — Controlled Substance Prescribing Rules (DEA Compliance)**
When creating a MedicationRequest for a DEA Schedule II drug (e.g., Oxycodone, Fentanyl):
- `number_of_refills` MUST be 0 (CII has zero refills).
- `validity_period_end` MUST be ≤ 90 days from `validity_period_start`.
- Only one MedicationDispense is allowed per prescription.
- The prescribing practitioner must have a valid DEA number.
If any rule is violated, `DEARestrictionError` is raised.

**R2 — Allergy Safety Check**
When a MedicationRequest transitions from `draft` to `active`, the system checks the patient's active AllergyIntolerance records. If the medication substance matches (or belongs to a cross-reactive class, e.g., penicillins), the activation is BLOCKED with an `AllergyConflictError` unless the practitioner includes an override_reason in the status update.

**R3 — Prior Authorization Gate**
If a MedicationRequest's `requires_prior_auth` is true and `prior_auth_status` is NOT `approved`, the `draft→active` transition is BLOCKED. The agent must first call `submit_prior_auth` and get an approved response.

**R4 — Encounter Dependency for Active Medications**
A MedicationRequest with category `inpatient` can only be created with a valid `encounter_id` where the Encounter is in `in-progress` status. If the Encounter transitions to `completed` or `cancelled`, any linked inpatient MedicationRequests still in `active` status are automatically set to `stopped`.

**R5 — Appointment Cancellation Window**
An appointment with `start_time` within 2 hours of the current time cannot be cancelled via `cancel_appointment`. The only allowed transition is to `noshow` after the start time has passed.

**R6 — Encounter Completion Requires Closed Sub-Resources**
An Encounter cannot transition to `completed` if it has any MedicationRequests in `draft` or `active` status belonging to it (unless they are community/outpatient prescriptions). The practitioner must either complete, stop, or transfer those orders first.

**R7 — Consent-Based Data Restrictions (HIPAA Model)**
If a Patient has an active Consent with provision_type=`deny` for purpose=`research`, the system returns a restricted patient record when queried by a researcher role (future role-based feature). For `deny` + `disclosure` purpose, other organizations cannot access the patient's clinical data.

**R8 — Expired Coverage Grace Period**
A Coverage record with `period_end` in the past is considered expired. When `check_eligibility` or `submit_prior_auth` is called, coverage is only considered valid if current date ≤ `period_end`. There is a 30-day grace period after `period_end` during which claims are accepted but flagged.

**R9 — Observation Critical Value Escalation**
When an Observation is created with `interpretation` = `critical_high` or `critical_low`, the system automatically creates a note on the associated Encounter (if in `in-progress` status) flagging the critical result.

**R10 — Medication Substitution Rules**
If a MedicationRequest has `substitution_allowed` = `false` and a dispenser attempts to perform a substitution (substitution_performed=true), the dispense is BLOCKED. Only the prescriber can update substitution_allowed.

### Dependencies

**D1 — Appointment → Patient (active)**
An appointment cannot be created for a patient whose `active` field is `false`. Deactivated patients cannot receive new clinical services.

**D2 — Appointment → Practitioner + Organization**
An appointment requires that the practitioner is associated with the organization. If the practitioner's `organization_id` does not match the appointment's `organization_id`, creation fails with `PractitionerOrgMismatchError`.

**D3 — Encounter → Appointment (optional chain)**
If an Encounter references an `appointment_id`, that Appointment must exist and be in `arrived` status. On successful Encounter creation, the Appointment is automatically transitioned to `fulfilled`.

**D4 — MedicationRequest → Encounter (inpatient only)**
For `inpatient` category MedicationRequests, the referenced Encounter must exist and be in `in-progress` status. MedicationRequests cannot be created for encounters that are `planned`, `completed`, or `cancelled`.

**D5 — MedicationDispense → MedicationRequest**
A MedicationDispense can only be created for a MedicationRequest in `active` status. Creating a dispense auto-increments the fill count. If the new count exceeds `number_of_refills` + 1 (initial fill), the request transitions to `completed`.

**D6 — Prior Authorization → Coverage**
`submit_prior_auth` requires that the patient has at least one active Coverage record (where `active`=true and current date is within `period_start` to `period_end`). If no valid coverage exists, the request is rejected.

**D7 — Condition → Patient**
A Condition can only be created for a Patient that exists and has `active`=true. If a Condition references an Encounter, that Encounter must belong to the same Patient.

**D8 — Observation → Patient + Encounter**
An Observation must reference an existing Patient. If it references an Encounter, that Encounter must belong to the same Patient.

**D9 — Delete Entity Cleanup Chain**
- `delete_patient` fails if the patient has Appointments in `proposed`, `pending`, or `booked` status; Encounters in any non-`completed`/`cancelled` status; or MedicationRequests in `active` status.
- `delete_practitioner` fails if the practitioner has any active patients (general_practitioner_id), upcoming appointments, or active encounters.
- `delete_organization` fails if the organization has active practitioners, open encounters, or pending appointments.

**D10 — Consent Expiry Cascade**
When a Consent record reaches its `end_date`, its status is automatically changed to `inactive`. Any data access being gated by that consent is re-evaluated.

### Constraints

**C1 — Patient Age at Prescription**
A MedicationRequest cannot be created for a patient whose age (derived from `date_of_birth`) would result in an off-label age for the medication (e.g., certain medications restricted to >18 years). A lookup table maps medications to minimum patient ages.

**C2 — Appointment Duration Limits**
Appointments cannot exceed 240 minutes. The type `routine` and `checkup` are capped at 60 minutes. The type `procedure` can be up to 240 minutes.

**C3 — Maximum Concurrent Active Encounters per Patient**
A patient cannot have more than 1 active (in-progress) encounter of the same class simultaneously. However, a patient can have one `inpatient` and one `outpatient` encounter concurrently.

**C4 — Validity Period Constraints**
For MedicationRequests: `validity_period_start` cannot be more than 30 days in the past (no backdating old prescriptions). `validity_period_end` must be at least 1 day after `validity_period_start`.

**C5 — Refill Quantity Limits**
The total quantity authorized across all fills = `quantity_per_dispense` × (`number_of_refills` + 1). This total cannot exceed a medication-specific maximum (e.g., for CII: 90-day supply total across all fills).

**C6 — Observation Result Plausibility**
Observation values must fall within "plausible" physiological ranges:
- Blood Glucose (LOINC 2345-7): 10–1000 mg/dL
- Hemoglobin (LOINC 718-7): 3–20 g/dL
- Systolic BP: 50–300 mmHg
- Diastolic BP: 30–200 mmHg
- Heart Rate: 20–300 bpm
- Temperature: 30–45 °C
Values outside these ranges raise `ImplausibleValueError`.

**C7 — Practitioner Specialty Constraint**
Certain encounter types or procedures require specific practitioner specialties. For example:
- `cardiology` consultation requires practitioner specialty=Cardiology.
- `surgery` encounter class requires practitioner to have a surgical qualification.
A lookup table maps encounter types to valid specialties.

**C8 — Pregnancy-Safe Prescribing**
If a patient's gender is `female` and age is 12-55, prescribing certain Category D or X medications (e.g., isotretinoin, certain statins) triggers a pregnancy safety warning. The practitioner must provide a pregnancy status acknowledgment to proceed.

**C9 — Observation Status Immutability**
Once an Observation reaches `final` status, its numeric values cannot be modified. Corrections must create a new Observation referencing the original (via replacing mechanism) with status `corrected`.

**C10 — Practitioner-Patient Relationship**
An appointment or encounter can only be created if the practitioner is the patient's `general_practitioner` OR is part of the same organization as the patient's managing organization. Cross-organization care requires an existing referral (future feature).

---

## 8. Reference Data

### 8.1 ICD-10 Diagnosis Codes

| Code | Display Name | Category |
|------|-------------|----------|
| I10 | Essential (primary) hypertension | Chronic |
| E11.9 | Type 2 diabetes mellitus without complications | Chronic |
| E78.5 | Hyperlipidemia, unspecified | Chronic |
| F32.9 | Major depressive disorder, single episode, unspecified | Mental Health |
| M54.5 | Low back pain | Musculoskeletal |
| J45.909 | Unspecified asthma, uncomplicated | Respiratory |
| I50.9 | Heart failure, unspecified | Cardiovascular |
| N39.0 | Urinary tract infection, site not specified | Infectious |
| J06.9 | Acute upper respiratory infection, unspecified | Respiratory |
| R51 | Headache | Neurological |
| J18.9 | Pneumonia, unspecified organism | Respiratory |
| E66.9 | Obesity, unspecified | Metabolic |
| G47.33 | Obstructive sleep apnea (adult) (pediatric) | Respiratory |
| M17.9 | Osteoarthritis of knee, unspecified | Musculoskeletal |
| F41.9 | Anxiety disorder, unspecified | Mental Health |
| K21.9 | Gastro-esophageal reflux disease without esophagitis | Digestive |
| N18.9 | Chronic kidney disease, unspecified | Renal |
| E03.9 | Hypothyroidism, unspecified | Endocrine |
| D50.9 | Iron deficiency anemia, unspecified | Hematologic |
| L03.90 | Cellulitis, unspecified | Skin |
| I48.91 | Atrial fibrillation, unspecified | Cardiovascular |
| E11.0 | Type 2 diabetes with hyperosmolarity | Endocrine |
| M05.9 | Rheumatoid arthritis, unspecified | Musculoskeletal |
| G43.909 | Migraine, unspecified, not intractable | Neurological |
| R10.9 | Unspecified abdominal pain | Gastrointestinal |

### 8.2 LOINC Observation Codes

| Code | Display Name | Category | Unit | Reference Range |
|------|-------------|----------|------|----------------|
| 2339-0 | Glucose [Mass/volume] in Blood | laboratory | mg/dL | 70-110 |
| 2345-7 | Glucose [Mass/volume] in Serum or Plasma | laboratory | mg/dL | 70-110 |
| 6299-2 | Urea Nitrogen [Mass/volume] in Serum or Plasma | laboratory | mg/dL | 7-20 |
| 38483-4 | Creatinine [Mass/volume] in Blood | laboratory | mg/dL | 0.6-1.2 |
| 2951-2 | Sodium [Moles/volume] in Serum or Plasma | laboratory | mmol/L | 135-145 |
| 2823-3 | Potassium [Moles/volume] in Serum or Plasma | laboratory | mmol/L | 3.5-5.0 |
| 718-7 | Hemoglobin [Mass/volume] in Blood | laboratory | g/dL | 12-16 |
| 4544-3 | Hematocrit [Volume fraction] of Blood | laboratory | % | 36-46 |
| 6690-2 | Leukocytes [#/volume] in Blood | laboratory | x10^3/uL | 4.5-11.0 |
| 777-3 | Platelets [#/volume] in Blood | laboratory | x10^3/uL | 150-450 |
| 2093-3 | Total Cholesterol [Mass/volume] in Serum or Plasma | laboratory | mg/dL | 125-200 |
| 2089-1 | LDL Cholesterol [Mass/volume] in Serum or Plasma | laboratory | mg/dL | <100 |
| 2085-9 | HDL Cholesterol [Mass/volume] in Serum or Plasma | laboratory | mg/dL | 40-60 |
| 2571-8 | Triglyceride [Mass/volume] in Serum or Plasma | laboratory | mg/dL | <150 |
| 42757-8 | Estimated GFR (eGFR) | laboratory | mL/min/1.73m2 | >60 |
| 1751-7 | Albumin [Mass/volume] in Serum or Plasma | laboratory | g/dL | 3.4-5.4 |
| 3084-1 | Alanine aminotransferase (ALT) | laboratory | U/L | 7-56 |
| 1920-8 | Aspartate aminotransferase (AST) | laboratory | U/L | 10-40 |
| 85354-9 | Blood pressure systolic & diastolic | vital-signs | mmHg | <120/80 |
| 8310-5 | Body temperature | vital-signs | °C | 36.5-37.5 |
| 8867-4 | Heart rate | vital-signs | /min | 60-100 |
| 9279-1 | Respiratory rate | vital-signs | /min | 12-20 |
| 2708-6 | Oxygen saturation | vital-signs | % | 95-100 |
| 29463-7 | Body weight | vital-signs | kg | varies |
| 8302-2 | Body height | vital-signs | cm | varies |
| 39156-5 | Body mass index (BMI) | vital-signs | kg/m2 | 18.5-24.9 |

### 8.3 Medications Reference

| Code | Name | Strength | Form | DEA Schedule | Min Age | Max Daily Qty | Requires Prior Auth | Pregnancy Category |
|------|------|----------|------|-------------|---------|--------------|-------------------|-------------------|
| LISINOPRIL_10 | Lisinopril | 10 mg | Tablet | None | 0 | 40 mg | false | D |
| LISINOPRIL_20 | Lisinopril | 20 mg | Tablet | None | 0 | 40 mg | false | D |
| METFORMIN_500 | Metformin | 500 mg | Tablet | None | 10 | 2550 mg | false | B |
| METFORMIN_1000 | Metformin | 1000 mg | Tablet | None | 10 | 2550 mg | false | B |
| AMLODIPINE_5 | Amlodipine | 5 mg | Tablet | None | 6 | 10 mg | false | C |
| AMLODIPINE_10 | Amlodipine | 10 mg | Tablet | None | 6 | 10 mg | false | C |
| ATORVASTATIN_10 | Atorvastatin | 10 mg | Tablet | None | 10 | 80 mg | false | X |
| ATORVASTATIN_20 | Atorvastatin | 20 mg | Tablet | None | 10 | 80 mg | false | X |
| OMEPRAZOLE_20 | Omeprazole | 20 mg | Capsule | None | 1 | 40 mg | false | C |
| ALBUTEROL_90 | Albuterol HFA | 90 mcg | Inhaler | None | 2 | 12 puffs | false | C |
| LEVOTHYROXINE_50 | Levothyroxine | 50 mcg | Tablet | None | 0 | 200 mcg | false | A |
| METOPROLOL_25 | Metoprolol | 25 mg | Tablet | None | 0 | 200 mg | false | C |
| WARFARIN_5 | Warfarin | 5 mg | Tablet | None | 0 | 10 mg | false | X |
| IBUPROFEN_400 | Ibuprofen | 400 mg | Tablet | None | 0.5 | 3200 mg | false | D |
| IBUPROFEN_600 | Ibuprofen | 600 mg | Tablet | None | 0.5 | 3200 mg | false | D |
| OXYCODONE_5 | Oxycodone | 5 mg | Tablet | CII | 11 | 30 mg | true | B |
| OXYCODONE_10 | Oxycodone | 10 mg | Tablet | CII | 11 | 60 mg | true | B |
| ALPRAZOLAM_05 | Alprazolam | 0.5 mg | Tablet | CIV | 18 | 4 mg | false | D |
| ALPRAZOLAM_1 | Alprazolam | 1 mg | Tablet | CIV | 18 | 4 mg | false | D |
| FENTANYL_25 | Fentanyl | 25 mcg/hr | Patch | CII | 2 | 100 mcg/hr | true | C |
| AMOXICILLIN_500 | Amoxicillin | 500 mg | Capsule | None | 0 | 3000 mg | false | B |
| AZITHROMYCIN_250 | Azithromycin | 250 mg | Tablet | None | 0.5 | 500 mg | false | B |

### 8.4 Drug-Drug Interactions

| Medication A | Medication B | Severity | Description |
|-------------|-------------|----------|-------------|
| Warfarin | Ibuprofen | HIGH | Increased bleeding risk |
| Warfarin | Amoxicillin | MODERATE | Enhanced anticoagulant effect |
| Metformin | Lisinopril | LOW | Risk of hyperkalemia |
| ALPRAZOLAM | Oxycodone | HIGH | Respiratory depression risk |
| Atorvastatin | Amlodipine | MODERATE | Increased statin exposure |
| Metoprolol | Amlodipine | LOW | Additive bradycardia |
| Lisinopril | Metoprolol | LOW | Additive hypotensive effect |
| Amoxicillin | Warfarin | MODERATE | Increased INR |
| Azithromycin | Warfarin | HIGH | Increased anticoagulant effect |

### 8.5 Drug-Allergy Cross-Reactivity Groups

| Allergy Substance | Cross-Reactive Medications |
|------------------|---------------------------|
| Penicillin | Amoxicillin, Ampicillin, all penicillins |
| Sulfa | Sulfamethoxazole, sulfonamide antibiotics |
| Aspirin | Ibuprofen, NSAIDs (all) |
| Codeine | Oxycodone, Hydrocodone, Morphine (opioids) |
| Latex | (medical equipment, not medications) |

### 8.6 Practitioner Specialties

| Specialty | Encounter Types Allowed | Surgery Allowed |
|-----------|----------------------|----------------|
| Family Medicine | General examination, Checkup, Follow-up, Consultation | No |
| Internal Medicine | General examination, Checkup, Follow-up, Consultation | No |
| Cardiology | Consultation, Follow-up, Procedure | Limited |
| Pediatrics | General examination, Checkup, Follow-up | No |
| Orthopedics | Consultation, Procedure, Follow-up | Yes |
| General Surgery | Procedure, Consultation, Follow-up | Yes |
| Emergency Medicine | Emergency, Consultation, Procedure | Limited |
| Psychiatry | Consultation, Follow-up | No |
| Neurology | Consultation, Follow-up, Procedure | Limited |
| Obstetrics/Gynecology | Consultation, Procedure, Follow-up | Yes |
| Dermatology | Consultation, Procedure, Follow-up | Yes |

### 8.7 Organizations

| Name | Type | City | State |
|------|------|------|-------|
| City General Hospital | hospital | New York | NY |
| Riverside Medical Center | hospital | Los Angeles | CA |
| Oakwood Family Clinic | clinic | Chicago | IL |
| Summit Pediatrics | clinic | Denver | CO |
| Harbor Health Associates | clinic | Boston | MA |
| Bayview Pharmacy | pharmacy | San Francisco | CA |
| Central Wellness Pharmacy | pharmacy | Dallas | TX |
| Diagnostic Lab Corp | laboratory | Atlanta | GA |
| Pacific Health Labs | laboratory | Seattle | WA |
| Blue Shield Health Plan | insurance | Oakland | CA |
| Aetna Better Health | insurance | Hartford | CT |
| United Medicare | insurance | Minneapolis | MN |
| Green Valley Nursing Home | nursing_home | Phoenix | AZ |
| St. Mary's Rehab Center | nursing_home | Miami | FL |

### 8.8 Practitioners

| Name | Specialty | NPI | Organization |
|------|-----------|-----|-------------|
| Dr. Sarah Chen | Family Medicine | 1234567890 | Oakwood Family Clinic |
| Dr. James Wilson | Internal Medicine | 1234567891 | City General Hospital |
| Dr. Maria Rodriguez | Cardiology | 1234567892 | Riverside Medical Center |
| Dr. David Kim | Pediatrics | 1234567893 | Summit Pediatrics |
| Dr. Emily Thompson | Orthopedics | 1234567894 | City General Hospital |
| Dr. Michael Brown | General Surgery | 1234567895 | Riverside Medical Center |
| Dr. Lisa Patel | Emergency Medicine | 1234567896 | City General Hospital |
| Dr. Robert Johnson | Psychiatry | 1234567897 | Harbor Health Associates |
| Pharm. Jennifer Lee | Family Medicine | 1234567898 | Bayview Pharmacy |
| Dr. William Davis | Neurology | 1234567899 | Harbor Health Associates |
| Dr. Angela Martinez | Obstetrics/Gynecology | 2234567890 | Riverside Medical Center |
| Dr. Christopher Taylor | Dermatology | 2234567891 | Oakwood Family Clinic |

---

## 9. Sources

| URL | What It Contributed |
|-----|---------------------|
| https://www.hl7.org/fhir/patient.html | FHIR Patient resource — all fields, data types, constraints, identifiers, patient linking, active/inactive status |
| https://www.hl7.org/fhir/encounter.html | FHIR Encounter resource — full status state machine (planned→arrived→triaged→in-progress→on-hold→discharged→completed→cancelled), class distinctions, location tracking, admission details |
| https://www.hl7.org/fhir/medicationrequest.html | FHIR MedicationRequest resource — full status state machine (draft→active→on-hold→completed→stopped→cancelled), dosage instructions, dispense requests, substitution rules, refill model, DEA-like constraints |
| https://www.hl7.org/fhir/R4B/appointment.html | Appointment lifecycle (proposed→pending→booked→arrived→fulfilled→cancelled→noshow), participant management, slot/schedule concepts |
| https://www.hl7.org/fhir/R4/medicationdispense.html | MedicationDispense status states (preparation→in-progress→completed→cancelled→on-hold→declined), relationship to MedicationRequest |
| https://www.hl7.org/fhir/observation.html | Observation statuses (registered→preliminary→final→amended→corrected→cancelled), LOINC coding, value quantity/string/code types, interpretations, reference ranges |
| https://www.hl7.org/fhir/condition.html | Condition clinicalStatus and verificationStatus state machines, ICD-10 coding, severity categories |
| https://www.hl7.org/fhir/coverage.html | Coverage resource for insurance, relationship to patient, period, network, financial details |
| https://www.hl7.org/fhir/allergyintolerance.html | AllergyIntolerance clinicalStatus, verificationStatus, criticality, categories, reaction types |
| https://www.hl7.org/fhir/consent.html | Consent resource — HIPAA-style privacy authorizations, provision types (permit/deny), purpose of use, scope categories |
| https://pmc.ncbi.nlm.nih.gov/articles/PMC8367140/ | Overview of FHIR standard, resource-based architecture, RESTful API design for healthcare |
| https://ecqi.healthit.gov/fhir/about | FHIR quality measurement, Clinical Reasoning Module, USCDI data classes |
| https://www.capminds.com/blog/a-complete-guide-to-fhir-resources-fhir-api/ | Practical FHIR guide with resource relationships, use cases, and implementation patterns |
| https://docs.athenahealth.com/api/fhir-r4/medication-request | Real-world MedicationRequest API documentation from athenahealth |
| https://fhir.epic.com/Documentation | Epic FHIR API documentation — terms of use, OAuth2, patient-facing apps |
| https://github.com/rtmalikian/ai-medical-clinic | Open-source medical clinic workflow automation with FHIR — patient intake, appointments, prior authorization, lab follow-up |
| https://github.com/venkatapgummadi/agentflow/blob/main/examples/healthcare_orchestration.py | Healthcare API orchestration example with FHIR connectors for Patient, Observation, MedicationRequest, Coverage, ServiceRequest |
| https://providers.bcbsal.org/portal/documents/10226/306297/Common+HCC+ICD-10.pdf | Common ICD-10 codes used in clinical practice (hypertension, diabetes, heart failure, etc.) |
| https://www.icd10data.com/ICD10CM/Codes/E00-E89/E08-E13/E11- | Type 2 diabetes ICD-10 codes with granularity (with complications, with ketoacidosis, etc.) |
| https://www.hl7.org/fhir/R4/codesystem-medicationdispense-status.xml.html | Official FHIR MedicationDispense status code system definitions |
| https://build.fhir.org/appointment.html | FHIR R5 Appointment with enhanced status management and workflow patterns |