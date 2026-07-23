# DiagnosisWard — Clinical Diagnostic Reasoning Environment

## 1. Direction
A medical diagnosis environment (Health domain) filling the gap of a clinical reasoning simulator where the assistant must discover hidden disease-progression staging, test accuracy characteristics (sensitivity/specificity), treatment-timing windows, and a cumulative antibiotic-resistance budget — all through multi-patient experimentation rather than reading a manual.

## 2. Overview
The assistant acts as a physician in a hospital ward. Patients arrive with chief complaints (cough, fever, sore throat, fatigue) and have a hidden underlying condition selected from six possible diseases (Influenza, Strep Pharyngitis, Infectious Mononucleosis, Pneumonia, Acute Bronchitis, Viral URI). Each disease has a three-stage progression (Early → Established → Complicated) that alters symptom presentation. The assistant must gather information through history-taking, physical exams, and diagnostic tests; interpret results despite tests having hidden sensitivity/specificity; prescribe treatments that are only effective during certain windows; and manage a hospital-wide antibiotic resistance counter that accumulates across all patients when antibiotics are misused. The goal is to correctly diagnose and treat each patient efficiently, accumulating a score.

## 3. Entities

### 3.1 HospitalWard
- **purpose**: Tracks global environment state shared across all patients
- **fields**:
  - `day_counter` — int, default 0 — total days elapsed since first admission; advances via `advance_time()`
  - `active_patients` — list[Patient], default [] — patients currently admitted and not discharged
  - `treated_patients` — int, default 0 — count of successfully discharged patients
  - `failed_patients` — int, default 0 — patients whose condition worsened past recovery threshold
  - `antibiotic_misuse_counter` — int, default 0 — counts every time antibiotics are prescribed for a non-bacterial condition; hidden
  - `resistance_level` — float, default 0.0 — computed as min(0.6, max(0, antibiotic_misuse_counter - 2) * 0.2); reduces antibiotic efficacy by this fraction; hidden
  - `diagnostic_budget` — int, default 10 — tests remaining for the entire session; consumed by order_test(); when 0, no more tests can be ordered
  - `score` — int, default 0 — accumulates points from successful diagnoses and treatments

### 3.2 Patient
- **purpose**: Represents a single patient with a hidden condition
- **fields**:
  - `patient_id` — string, auto-assigned (e.g., "P-001") — visible
  - `name` — string — e.g., "Alex M." — visible
  - `age` — int, 5–65 — visible
  - `chief_complaint` — string — e.g., "sore throat and fever for 2 days" — visible on admission
  - `hidden_condition` — string — the true disease name; hidden
  - `disease_stage` — int, 1–3 — 1=Early, 2=Established, 3=Complicated; hidden; starts at 1, advances via `advance_time()`
  - `days_since_onset` — int, default 1 — increments each `advance_time()`
  - `symptom_profile` — dict[str, str] — maps symptom names to severity ("absent", "mild", "moderate", "severe"); computed dynamically from hidden_condition + stage; visible via `ask_about_symptom()`
  - `vitals` — dict[str, float] — temperature (°C), heart_rate (bpm), respiratory_rate, oxygen_saturation; visible via `measure_vitals()`
  - `physical_exam_findings` — dict[str, str] — findings from `perform_exam()`; computed from condition + stage
  - `test_results` — dict[str, dict] — maps test_name to {status: "pending"|"available", result: str or None}; populated by `order_test()`, flipped to "available" after 1 `advance_time()` for rapid tests, 2 for gold-standard tests
  - `active_treatments` — list[str] — treatments currently prescribed
  - `treatment_start_day` — dict[str, int] — maps treatment_name to the day_counter when prescribed
  - `is_stable` — bool, default True — becomes False if disease reaches stage 3 and no effective treatment is given within 2 days
  - `diagnosis_made` — bool, default False — set True by `propose_diagnosis()` if correct
  - `is_discharged` — bool, default False

### 3.3 Condition (Reference Catalog)
- **purpose**: Reference data for each disease — visible only through inspect_condition, which returns qualitative descriptions, NOT numeric parameters
- **fields**:
  - `name` — string — disease name
  - `etiology` — string — "viral" or "bacterial"
  - `typical_symptoms` — list[string] — qualitative list (e.g., ["fever", "cough", "fatigue"])
  - `typical_exam_findings` — list[string] — e.g., ["pharyngeal erythema", "tonsillar exudate"]
  - `effective_treatments` — list[string] — which treatments can treat it
  - **hidden fields** (never returned by any tool):
    - `stage_symptoms` — dict[int, list[tuple[str, str]]] — maps stage to [(symptom, severity), ...]
    - `stage_vitals_range` — dict[int, dict] — vitals ranges per stage
    - `treatment_window` — dict[str, tuple[int, int]] — for each treatment, which days_since_onset range it is effective in

### 3.4 DiagnosticTest (Reference Catalog)
- **purpose**: Defines available tests
- **fields**:
  - `name` — string
  - `turnaround_time` — int — days (1 for rapid, 2 for gold standard)
  - `description` — string — what the test measures; visible
  - **hidden fields**:
    - `sensitivity` — float — true positive rate (0.0–1.0)
    - `specificity` — float — true negative rate (0.0–1.0)

### 3.5 Medication (Reference Catalog)
- **purpose**: Defines available treatments
- **fields**:
  - `name` — string
  - `category` — string — "antibiotic", "antiviral", "supportive", "corticosteroid"
  - `treatable_conditions` — list[string] — which conditions this can treat
  - `description` — string — visible
  - **hidden fields**:
    - `effective_window_start` — int — earliest days_since_onset when effective
    - `effective_window_end` — int — latest days_since_onset when effective (or -1 for no upper limit)
    - `side_effect_risk` — float — 0.0–0.3; probability of adverse reaction if paired with incompatible medication

## 4. Tools

### 4.1 `admit_patient(chief_complaint: str = None)`
- **Behavior**: Creates a new Patient with a randomly selected hidden condition (or one matching the provided chief complaint if given). The patient is assigned a unique ID and added to `active_patients`. The chief complaint is returned along with patient ID, name, and age.
- **Return**: `{"patient_id": "P-001", "name": "Alex M.", "age": 28, "chief_complaint": "sore throat and fever for 2 days", "days_since_onset": 1}`
- **Failure**: If `active_patients` already has 3 patients, returns "Ward is at capacity. Discharge a patient first."

### 4.2 `get_patient_info(patient_id: str)`
- **Behavior**: Returns all visible patient fields: demographics, chief_complaint, days_since_onset, is_stable, diagnosis_made, is_discharged, active_treatments. Does NOT return symptom_profile, vitals, or test_results (those have dedicated tools).
- **Return**: Dict with the above fields.
- **Failure**: Unknown patient_id returns "No patient with that ID."

### 4.3 `ask_about_symptom(patient_id: str, symptom_name: str)`
- **Behavior**: Returns the severity of the specified symptom for the patient. Available symptoms depend on the condition and stage.
- **Return**: `{"symptom": "cough", "severity": "moderate", "onset": "2 days ago"}`
- **Failure**: Unknown patient returns "No patient with that ID."

### 4.4 `measure_vitals(patient_id: str)`
- **Behavior**: Returns current vital signs. Values shift with disease stage and progression.
- **Return**: `{"temperature": 38.9, "heart_rate": 102, "respiratory_rate": 20, "oxygen_saturation": 97}`
- **Failure**: Unknown patient ID.

### 4.5 `perform_exam(patient_id: str, exam_type: str)`
- **Behavior**: Performs a physical examination of the specified type. Options: "throat", "chest_auscultation", "lymph_nodes", "abdominal", "general". Returns findings relevant to the condition and stage.
- **Return**: `{"exam": "throat", "findings": ["pharyngeal erythema", "tonsillar exudate", "swollen uvula"]}`
- **Failure**: Invalid exam_type returns "Unknown examination type." Unknown patient returns "No patient with that ID."

### 4.6 `order_test(patient_id: str, test_name: str)`
- **Behavior**: Orders a diagnostic test. Reduces `diagnostic_budget` by 1. If budget is 0, refuses. Sets test status to "pending". Test becomes available after `turnaround_time` days of `advance_time()`. When test results are retrieved, the environment applies the test's hidden sensitivity/specificity against the true condition to produce the result.
- **Return**: `{"test": "rapid_strep", "status": "pending", "estimated_result": "1 day"}`
- **Failure cases**:
  - Budget exhausted: "No remaining diagnostic budget."
  - Unknown test: "Unknown test."
  - Test already ordered and pending: "Test already pending for this patient."
  - Unknown patient: returns error.

### 4.7 `get_test_result(patient_id: str, test_name: str)`
- **Behavior**: If the test has completed (turnaround_time days have passed), returns the result. If still pending, returns "Test results are not yet available."
- **Return**: `{"test": "rapid_strep", "result": "positive", "confidence": "rapid antigen test"}`
- **Failure**: Test never ordered returns "No such test ordered for this patient."

### 4.8 `prescribe_treatment(patient_id: str, treatment_name: str)`
- **Behavior**: Prescribes a treatment for the patient. Records the day_counter when prescribed. If the treatment is an antibiotic and the patient's hidden condition is viral, increments `antibiotic_misuse_counter` by 1 (hidden effect). If `resistance_level > 0` and the treatment is an antibiotic, efficacy is reduced by the resistance fraction. Any side effect risks are checked and applied.
- **Return**: `{"treatment": "amoxicillin", "prescribed": true, "note": "Prescription recorded."}`
- **Failure cases**:
  - Unknown treatment: "Unknown treatment."
  - Unknown patient: error.
  - Treatment already prescribed: warns "This treatment is already active for this patient."

### 4.9 `assess_progress(patient_id: str)`
- **Behavior**: Evaluates how the patient is responding to treatment. Returns qualitative description of condition trajectory — "improving", "stable", "deteriorating", or "critical". This is based on whether the correct treatment was prescribed within its effective window, disease stage, and days since stage advancement.
- **Return**: `{"status": "improving", "temperature_trend": "decreasing", "symptom_trend": "resolving"}`
- **Failure**: Unknown patient.

### 4.10 `advance_time(steps: int = 1)`
- **Behavior**: Advances `day_counter` by the specified number of steps. For each step:
  1. All active patients increment `days_since_onset` by 1.
  2. If a patient's `days_since_onset` crosses a stage boundary (day 3 → stage 2, day 6 → stage 3), their symptom_profile, vitals, and exam findings update accordingly.
  3. Pending test results may become available.
  4. If a patient is at stage 3 with no effective treatment for 2+ days, `is_stable` becomes False.
  5. If `is_stable` is False for 3+ days total, the patient's condition is considered failed, and they are auto-discharged with "Patient's condition deteriorated beyond recovery."
- **Return**: `{"day": 4, "events": ["P-001 entered Established stage", "P-001 rapid_strep results available"], "patients_deteriorated": [], "patients_failed": []}`
- **Note**: `advance_time()` cannot be called more than 3 times per patient case (to prevent infinite time loops). This constraint is lifted when there are no active patients.

### 4.11 `propose_diagnosis(patient_id: str, diagnosis: str)`
- **Behavior**: Formally states a diagnosis. If the diagnosis matches the patient's `hidden_condition`, sets `diagnosis_made = True` and adds +20 to score. If incorrect, the attempt is recorded; after 2 wrong attempts, the patient's true condition is revealed and the patient is auto-discharged with reduced score.
- **Return on success**: `{"correct": true, "diagnosis": "Streptococcal Pharyngitis", "score": 20}`
- **Return on failure**: `{"correct": false, "attempts_remaining": 1, "hint": "Consider the pattern of symptoms and test results."}`
- **Failure**: Unknown patient.

### 4.12 `discharge_patient(patient_id: str, final_diagnosis: str = None)`
- **Behavior**: Discharges the patient. If `diagnosis_made` is True and the patient was treated effectively (assessed from progress), adds +10 bonus score. If `final_diagnosis` is provided and correct (and diagnosis not already made via propose_diagnosis), also counts as correct. Removes patient from `active_patients`.
- **Return**: `{"discharged": true, "final_outcome": "treated successfully", "score_earned": 10}`
- **Failure**: Unknown patient.

### 4.13 `get_ward_summary()`
- **Behavior**: Returns overview of ward state: day_counter, active_patients count, treated/failed counts, diagnostic_budget remaining, score. Does NOT reveal antibiotic_misuse_counter or resistance_level.
- **Return**: Dict with above fields. Always succeeds.

### 4.14 `inspect_condition(condition_name: str)`
- **Behavior**: Returns qualitative description of a condition from the Conditions reference catalog. Returns typical symptoms, etiology (viral/bacterial), and treatment options. Does NOT return stage-specific symptoms, vitals ranges, or treatment windows.
- **Return**: Dict with qualitative fields.
- **Failure**: Unknown condition name.

### 4.15 `inspect_test(test_name: str)`
- **Behavior**: Returns what the test measures and its turnaround time. Does NOT return sensitivity or specificity.
- **Return**: `{"test": "rapid_strep", "measures": "Group A Streptococcus antigen", "turnaround": "1 day"}`
- **Failure**: Unknown test name.

### 4.16 `get_antibiotic_resistance_warning()`
- **Behavior**: If `antibiotic_misuse_counter >= 2`, returns a vague warning: "There are signs of increased antibiotic resistance in the ward. Some antibiotics may be less effective." Otherwise returns "No resistance concerns detected." Does NOT give exact numbers.
- **Return**: String as described.

## 5. Hidden Mechanics

### 5.1 Rules (Lifecycle/State-Gated Behavior)

**Rule 1: Disease Progression Staging**
- **What is hidden**: Each disease has 3 stages (Early=days 1-2, Established=days 3-5, Complicated=days 6+). In Early stage, symptoms are mild and non-specific — many diseases look alike. In Established stage, the full symptom profile emerges, making discrimination easier. In Complicated stage, severe manifestations appear (e.g., pleural effusion in pneumonia, peritonsillar abscess in strep), and the patient becomes harder to treat successfully.
- **How it is discovered**: The assistant admits a patient, measures vitals and asks about symptoms on day 1. They call `advance_time()` twice, then measure again. Symptoms that were "mild" become "moderate" or "severe"; new symptoms appear (e.g., "chest pain" appears only in pneumonia stage 2+). The assistant notes the pattern across multiple patients and across time points.
- **Consequence**: Diagnosing in Early stage is hard (high ambiguity) but allows wider treatment windows. Waiting too long (Complicated stage) makes treatment less effective and risks patient deterioration. The assistant must balance speed vs. accuracy.

**Rule 2: Treatment Timing Windows**
- **What is hidden**: Each treatment is only effective during a specific `days_since_onset` window. Antivirals (oseltamivir) for influenza: effective only if given within days 1-3 (Early stage). Antibiotics for strep: effective days 1-6 (all stages). Corticosteroids for severe inflammation: only effective from day 4+ (Established/Complicated); harmful if given in Early stage (worsens outcomes). Supportive care (fluids, rest): always effective but slow.
- **How it is discovered**: The assistant prescribes oseltamivir to Patient A on day 1 (recovers quickly) and to Patient B on day 5 (no improvement). Comparing these outcomes reveals the window. Similarly, prescribing corticosteroids on day 2 and seeing deterioration reveals the Early-stage harm.
- **Consequence**: The assistant must diagnose early enough to hit treatment windows but accurately enough to choose the right treatment. Missing a window means the patient may deteriorate despite correct diagnosis.

**Rule 3: Treatment-Efficacy Lock after Incorrect Treatment**
- **What is hidden**: If a patient receives a treatment that is ineffective for their condition (e.g., antibiotics for a viral infection), and then later receives the correct treatment, the correct treatment's efficacy is reduced by 30% (as the body has been weakened by ineffective treatment and the disease has progressed).
- **How it is discovered**: The assistant gives amoxicillin to a patient who turns out to have influenza. Later they give oseltamivir, but the patient recovers more slowly than a previous influenza patient who received oseltamivir first.
- **Consequence**: Experimenting with treatments is costly — the assistant is penalized for guessing rather than diagnosing properly.

### 5.2 Constraints (Shared Budgets / Accumulating Limits)

**Constraint 1: Cumulative Antibiotic Resistance**
- **What is hidden**: The ward has a shared `antibiotic_misuse_counter`. Every time the assistant prescribes an antibiotic for a non-bacterial condition (viral URI, influenza, mono), this counter increments by 1. When it reaches 3, the `resistance_level` becomes 0.2 (20% efficacy reduction). At 4, it's 0.4. At 5+, it's 0.6 (max). This applies to ALL subsequent patients — antibiotics become less effective ward-wide.
- **How it is discovered**: The assistant treats a strep patient with amoxicillin early in the session and it works well. Later, after mis-prescribing antibiotics for several viral cases, they treat another strep patient with amoxicillin — but the patient recovers more slowly or not at all. The `get_antibiotic_resistance_warning()` tool gives vague hints but no numbers. Only by tracking the correlation between misuse count and treatment outcomes can the rule be inferred.
- **Consequence**: The assistant must use diagnostic tests to confirm bacterial infection before prescribing antibiotics. Indiscriminate antibiotic use creates a long-term penalty that compounds across the entire session.

**Constraint 2: Limited Diagnostic Budget**
- **What is hidden**: The `diagnostic_budget` starts at 10 tests for the entire session. Each `order_test()` consumes 1 unit. Some tests are cheap (rapid tests — 1 unit), but there are only 10 total across all patients. The assistant must decide which tests are worth ordering and which patients to test thoroughly vs. diagnose clinically.
- **How it is discovered**: The assistant orders many tests on the first patient, then finds they cannot order any tests for patient 3. The budget is visible in `get_ward_summary()` as a number, but the total limit (10) is not stated upfront.
- **Consequence**: Forces the assistant to be strategic about test use. They must learn which tests are most informative for which conditions and cannot test everything.

**Constraint 3: Maximum Patient Capacity (3) with Time Pressure**
- **What is hidden**: Only 3 patients can be in the ward simultaneously. `advance_time()` can only be called 3 times per active patient case (cumulative across the session). This prevents the assistant from stalling indefinitely and forces decisions.
- **How it is discovered**: Trying to admit a 4th patient while 3 are active returns the capacity error. After ~3 `advance_time()` calls, the tool starts returning warnings about time constraints.
- **Consequence**: The assistant must prioritize which patient to work on, cannot avoid making decisions, and must discharge patients to make room for new ones.

## 6. Reference Data

### 6.1 Diseases

| Disease | Etiology | Stage 1 Symptoms (Days 1-2) | Stage 2 Symptoms (Days 3-5) | Stage 3 Symptoms (Day 6+) | Effective Treatments |
|---|---|---|---|---|---|
| Influenza | viral | fever(mild), fatigue(mild), cough(mild) | fever(high 39-40°C), cough(mod), body aches(severe), fatigue(severe), sore throat(mod), headache(mod) | fever(persistent), cough(severe), dyspnea(mod), pneumonia_complication | oseltamivir, supportive_care |
| Streptococcal Pharyngitis | bacterial | sore throat(mod), fever(mild), headache(mild) | sore throat(severe), fever(high 38.5-39.5°C), swollen_lymph_nodes(mod), tonsillar_exudate, difficulty_swallowing(mod) | peritonsillar_abscess, fever(severe), difficulty_swallowing(severe), muffled_voice | amoxicillin, penicillin, supportive_care |
| Infectious Mononucleosis | viral | fatigue(severe), sore throat(mod), fever(mild) | fatigue(severe), sore throat(severe), fever(mod 38-39°C), swollen_lymph_nodes(severe), splenomegaly, tonsillar_exudate | hepatitis, jaundice(mild), severe_fatigue, abdominal_pain | supportive_care, corticosteroids(if airway compromised) |
| Pneumonia | bacterial | cough(mild), fever(mod), fatigue(mild) | cough(severe productive), fever(high 39-40°C), dyspnea(mod), chest_pain(mod), crackles_on_auscultation | hypoxemia, sepsis, pleural_effusion, confusion(in elderly) | amoxicillin, azithromycin, supportive_care |
| Acute Bronchitis | viral (90%) or bacterial | cough(mild dry), chest_discomfort(mild), low_grade_fever | cough(productive mod), fatigue(mod), chest_discomfort(mod), wheezing | persistent_cough, chest_tightness | supportive_care, bronchodilators |
| Viral URI (Common Cold) | viral | runny_nose(mod), sneezing, sore throat(mild), cough(mild) | nasal_congestion(mod), cough(mod), sneezing, mild_fatigue | symptoms_resolving | supportive_care |

### 6.2 Diagnostic Tests

| Test Name | Turnaround (Days) | Hidden Sensitivity | Hidden Specificity | What It Detects |
|---|---|---|---|---|
| rapid_strep | 1 | 0.80 | 0.95 | Group A Strep antigen (rapid antigen test) |
| throat_culture | 2 | 0.95 | 0.99 | Group A Strep growth (gold standard) |
| rapid_flu | 1 | 0.70 | 0.98 | Influenza A/B antigen |
| pcr_flu | 2 | 0.97 | 0.99 | Influenza viral RNA |
| monospot | 1 | 0.85 | 0.95 | EBV heterophile antibodies |
| ebv_serology | 2 | 0.95 | 0.98 | EBV-specific antibodies |
| chest_xray | 1 | 0.85 | 0.90 | Lung infiltrates/consolidation |
| sputum_culture | 2 | 0.80 | 0.95 | Bacterial pathogen in sputum |
| crp | 1 | — | — | C-reactive protein level (quantitative: 5-300 mg/L) — not diagnostic alone but indicative of inflammation level |
| cbc | 1 | — | — | Complete blood count — WBC count with differential (lymphocytosis, neutrophilia patterns) |
| blood_culture | 2 | 0.70 | 0.99 | Bacteremia detection |

### 6.3 Treatments

| Treatment | Category | Treatable Conditions | Effective Window (Days Since Onset) | Notes |
|---|---|---|---|---|
| amoxicillin | antibiotic | Strep Pharyngitis, Pneumonia | 1-6 | Efficacy reduced by resistance_level |
| penicillin | antibiotic | Strep Pharyngitis | 1-6 | Efficacy reduced by resistance_level |
| azithromycin | antibiotic | Pneumonia, Acute Bronchitis (bacterial) | 1-6 | Efficacy reduced by resistance_level |
| oseltamivir | antiviral | Influenza | 1-3 | Only effective in Early stage |
| supportive_care | supportive | All | 1-∞ | Always safe but slow recovery |
| corticosteroids | corticosteroid | Mono (airway compromise), severe inflammation | 4-10 | Harmful if given days 1-3 (worsens outcomes) |
| bronchodilators | supportive | Acute Bronchitis | 2-10 | Symptom relief only |

### 6.4 Treatment Interactions

| Treatment Pair | Side Effect Risk | Effect |
|---|---|---|
| amoxicillin + corticosteroids | 0.10 | Increased GI discomfort, reduced antibiotic absorption |
| oseltamivir + supportive_care | 0.0 | No interaction |
| amoxicillin + azithromycin | 0.15 | Increased GI side effects, QT prolongation risk |

### 6.5 Test-Disease Discrimination Matrix (for implementation reference)

| Disease | Rapid Strep | Throat Culture | Rapid Flu | PCR Flu | Monospot | Chest X-Ray | WBC Pattern |
|---|---|---|---|---|---|---|---|
| Influenza | negative | negative | positive* | positive* | negative | normal | normal/low |
| Strep Pharyngitis | positive* | positive* | negative | negative | negative | normal | elevated neutrophils |
| Mono | negative | negative | negative | negative | positive* | normal (rare splenomegaly) | lymphocytosis |
| Pneumonia | negative | negative (unless rare) | negative | negative | negative | positive* (infiltrate) | elevated neutrophils |
| Bronchitis | negative | negative | negative | negative | negative | normal/hyperinflation | normal/elevated |
| Viral URI | negative | negative | negative | negative | negative | normal | normal |

(* With probability determined by test sensitivity. False negatives/positives possible per hidden sensitivity/specificity values.)

Sources: Cochrane meta-analysis of RADT accuracy (Cohen et al. 2016) — sensitivity ~86%, specificity ~95% for rapid strep tests; CDC respiratory virus symptom comparison tables; UK Health Security Agency respiratory virus key features.