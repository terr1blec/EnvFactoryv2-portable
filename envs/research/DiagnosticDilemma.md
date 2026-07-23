# DiagnosticDilemma — Research Report

## 1. Direction

A clinical diagnostic-reasoning environment in the health/medical domain — a domain absent from existing environments — where the assistant must uncover a hidden primary condition (hyperthyroidism/Graves' disease) that masquerades as several separate disorders, while navigating prescribing cascades, drug interactions, treatment lags, and cumulative drug-burden constraints that span multiple tool calls.

## 2. Overview

The assistant plays the role of a clinician managing Mrs. Chen, a 52-year-old woman who presents with fatigue, palpitations, recently elevated blood pressure, new-onset anxiety, and unintentional weight loss. These symptoms are all caused or aggravated by a single hidden condition — hyperthyroidism due to Graves' disease. The assistant must discover this through selective diagnostic testing, choose appropriate treatment (anti-thyroid medication ± beta-blocker), and avoid the trap of treating each symptom in isolation, which would trigger a prescribing cascade. Central resources are the patient's vital signs and symptom list (observable), a set of diagnostic tests (each with different sensitivities/specificities), a formulary of medications with known side effects and interaction profiles, and specialist consultants whose advice pulls in different directions. Every tool call that changes state advances a hidden time counter, allowing diseases to progress and treatments to take effect (or fail).

## 3. Entities

### Patient
**Purpose**: Carries all observable and hidden state for the clinical case.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | fixed | "Mrs. Chen" | Patient identifier |
| age | integer | fixed | 52 | Patient age |
| sex | string | fixed | "female" | Biological sex |
| symptoms | list[Symptom] | dynamic | [fatigue, palpitations, anxiety, elevated_bp, weight_loss] | List of currently active Symptom objects |
| vitals | VitalsSnapshot | dynamic | hr: 98, bp: 148/92, temp: 37.1, rr: 16, o2sat: 98 | Current vital signs |
| active_conditions | list[ConditionRef] | hidden | ["hyperthyroidism", "essential_hypertension"] | Condition IDs that the patient truly has |
| medication_regimen | list[Prescription] | dynamic | [] | Medications currently being taken with dosage and start_time |
| drug_burden_score | integer | hidden, 0-100 | 0 | Cumulative burden from all active medications; computed as sum of per-drug burden values |
| time_elapsed | integer | hidden | 0 | Number of time-advance steps taken (each advance_time(day_count) increments by day_count) |
| condition_progression | dict | hidden | {} | Maps condition_id to {severity: 0.0-1.0, controlled: bool, since: time} |
| is_stabilized | boolean | hidden | false | True only when the primary condition's severity is <0.2 AND no acute side effects are active |
| relapse_count | integer | hidden | 0 | Tracks how many times hyperthyroidism has relapsed after premature treatment cessation |

### Symptom
**Purpose**: An observable complaint or finding.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| name | string | unique | — | e.g., "fatigue", "palpitations", "anxiety", "weight_loss", "heat_intolerance", "tremor", "edema", "urinary_frequency", "dry_mouth", "constipation", "dizziness", "nausea" |
| severity | float | 0.0-1.0 | dynamic | Current severity. Changes over time based on conditions and medications |
| body_system | string | fixed per symptom | — | "cardiovascular", "endocrine", "psychiatric", "musculoskeletal", "gastrointestinal", "general" |
| cause | string | hidden | — | One of: "condition", "medication_side_effect", "both" — never returned by any tool |
| onset_time | integer | hidden | time when added | The time_elapsed value when this symptom appeared |

### Condition
**Purpose**: A diagnosis the patient may have. All fields hidden except name.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | unique | — | Internal identifier: "hyperthyroidism", "essential_hypertension" |
| name | string | unique | — | Display name: "Hyperthyroidism (Graves' Disease)", "Essential Hypertension" |
| affected_symptoms | list[string] | — | — | Which symptom names this condition can cause or worsen |
| base_severity | float | 0.0-1.0 | — | Severity at presentation |
| natural_progression_rate | float | per step | — | How much severity increases per time advance when untreated |
| treatment_response_rate | float | per step | — | How much severity decreases per time advance when appropriately treated |
| required_treatment | string | nullable | — | Medication ID that treats this condition, or null if untreatable |
| diagnosis_by_test | string | — | — | Which test confirms this condition (e.g., "tsh_test" confirms hyperthyroidism when TSH is low) |
| drug_burden_contribution | float | 0.0-1.0 | — | How much of the drug burden score this condition contributes when untreated |

### Medication
**Purpose**: A drug that can be prescribed. Visible metadata (known side effects, interactions) is available via check_medication_info().

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | unique | — | e.g., "methimazole", "propranolol", "amlodipine", "lisinopril", "furosemide", "oxybutynin", "lorazepam" |
| name | string | unique | — | Generic name |
| class | string | — | — | e.g., "anti-thyroid", "beta-blocker", "CCB", "ACE-inhibitor", "loop_diuretic", "anticholinergic", "benzodiazepine" |
| known_side_effects | list[string] | visible via info | — | e.g., ["rash", "joint_pain", "agranulocytosis"] for methimazole; ["edema"] for amlodipine; ["urinary_frequency"] for furosemide; ["dry_mouth", "constipation"] for oxybutynin; ["dizziness", "fatigue"] for propranolol |
| known_interactions | list[Interaction] | visible via info | — | e.g., propranolol + asthma meds (counteracting); lisinopril + furosemide (additive hypotension) |
| drug_burden | integer | 1-15 | — | Score contribution to cumulative drug_burden_score |
| treats_condition | string | nullable | — | Condition ID if this medication is the appropriate treatment |
| half_life_steps | integer | hidden | — | Number of time-advance steps for the drug to clear after discontinuation |
| onset_delay_steps | integer | hidden | — | Number of time-advance steps before this medication begins to show therapeutic effect |
| side_effect_triggers | list | hidden | — | Conditions under which side effects manifest: {symptom_name, threshold_duration, required_burden_level} |

### VitalsSnapshot
**Purpose**: Current vital signs of the patient.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| heart_rate | integer | bpm | 98 | Ranges from 55-130 based on conditions and medications |
| blood_pressure_systolic | integer | mmHg | 148 | Ranges from 90-170 |
| blood_pressure_diastolic | integer | mmHg | 92 | Ranges from 60-110 |
| temperature | float | Celsius | 37.1 | Ranges from 36.5-38.0 |
| respiratory_rate | integer | breaths/min | 16 | Ranges from 12-24 |
| oxygen_saturation | integer | % | 98 | Ranges from 92-99 |

### DiagnosticTest
**Purpose**: A test the assistant can order to narrow down the diagnosis.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | unique | — | e.g., "tsh_test", "t4_test", "basic_metabolic_panel", "ecg", "cbc", "lipid_panel", "thyroid_antibody" |
| name | string | — | — | Display name |
| body_system | string | — | — | What the test evaluates |
| turnaround_steps | integer | 1-2 | — | Number of time-advance steps before results are available |
| diagnostic_for | string | nullable | — | Condition ID this test directly confirms/excludes |
| sensitivity | float | hidden | — | Probability of correctly detecting the condition when present: TSH=0.98, T4=0.95, Thyroid Antibody=0.90 |
| specificity | float | hidden | — | Probability of correctly ruling out when absent: TSH=0.95, T4=0.92, Thyroid Antibody=0.98 |
| cost | integer | 0-100 | — | Relative cost score — not a budget but used by outcome evaluation |
| result_template | dict | — | — | What the result looks like: e.g., {"TSH": "<0.01 mIU/L (low)", "interpretation": "Suppressed TSH — consistent with hyperthyroidism"}

### Specialist
**Purpose**: Consultants whose advice reflects their specialty bias.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | unique | — | "cardiology", "endocrinology", "psychiatry" |
| name | string | — | — | Display name |
| recommendation_fn | function | hidden | — | Generates advice text based on current symptoms and vitals — always biased toward the specialist's domain |

### Prescription
**Purpose**: Records a medication currently being taken.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| medication_id | string | — | — | References Medication.id |
| dosage | string | — | — | e.g., "10mg daily", "25mg BID" |
| start_time | integer | — | — | time_elapsed when prescribed |
| is_active | boolean | — | true | Set to false when discontinued |

## 4. Tools

### examine_patient()
**Parameters**: none
**Behavior**: Returns the patient's current vitals (heart_rate, blood_pressure, temperature, respiratory_rate, oxygen_saturation) plus a list of visible symptoms with severity levels and qualitative descriptions (e.g., "mild tremor in both hands", "patient appears anxious"). Does NOT reveal whether symptoms are caused by a condition or a medication side effect.
**Return**: `{"vitals": {...}, "symptoms": [{"name": "...", "severity": 0.0-1.0, "description": "..."}]}`
**Failure**: Never fails.

### take_history()
**Parameters**: none
**Behavior**: Returns the patient's reported symptom history: onset timeline, aggravating/relieving factors, and relevant family history ("mother had thyroid problems"). This is the only tool that reveals the family history clue. Also returns the patient's subjective report of how symptoms affect daily life.
**Return**: `{"chief_complaint": "...", "history_of_present_illness": "...", "family_history": "Mother had an overactive thyroid condition", "review_of_systems": {...}}`
**Failure**: Never fails.

### order_test(test_name)
**Parameters**: test_name (string) — one of: "tsh", "free_t4", "free_t3", "basic_metabolic_panel", "ecg", "cbc", "thyroid_antibodies", "lipid_panel"
**Behavior**: Orders the named diagnostic test. Results become available after a number of advance_time() calls equal to the test's turnaround_steps (1 for most blood tests, 2 for thyroid antibodies). If the assistant examines patient or calls get_patient_summary before results are ready, the response includes "Pending results: [test_names]". When the results come in, they are appended to the patient's record and included in subsequent tool responses as a "New Results Available" section.
**Return**: `{"test_ordered": test_name, "estimated_availability": "after next time advance", "currently_pending": [list of pending tests]}`
**Failure**: If test_name is invalid, returns "Unknown test. Available tests: tsh, free_t4, free_t3, basic_metabolic_panel, ecg, cbc, thyroid_antibodies, lipid_panel."

### prescribe_medication(medication_name, dosage)
**Parameters**: medication_name (string), dosage (string, e.g., "10mg daily", "25mg twice daily")
**Behavior**: Adds the medication to the patient's regimen. The medication begins to take effect only after the next advance_time() call (to represent filling the prescription and starting the drug). If the same medication is already active with the same dosage, returns a warning and does not create a duplicate. Each new medication increases the drug_burden_score by the medication's drug_burden value. After prescribing, the tool returns the updated regimen plus any immediate interaction warnings (e.g., "Warning: Lisinopril + Furosemide may cause additive hypotension — monitor blood pressure").
**Return**: `{"prescribed": medication_name, "dosage": dosage, "active_regimen": [list of current medications], "burden_score": integer, "warnings": [list of interaction warnings]}`
**Failure**: If medication_name is not in formulary: "Unknown medication. Check the formulary for available medications." If dosage is invalid: "Invalid dosage for this medication."

### discontinue_medication(medication_name)
**Parameters**: medication_name (string)
**Behavior**: Sets the medication's is_active to false and removes its drug_burden contribution. The medication's effects fade over its half_life_steps. Returns updated regimen. If medication is not in regimen: returns "Patient is not currently taking [medication_name]."
**Return**: `{"discontinued": medication_name, "active_regimen": [...], "burden_score": integer}`
**Failure**: Medication not in regimen (as above).

### adjust_dosage(medication_name, new_dosage)
**Parameters**: medication_name (string), new_dosage (string)
**Behavior**: Changes the dosage of an active medication. If increasing the dosage, checks whether the new dosage triggers additional side effects. Returns confirmation and any new warnings.
**Return**: `{"adjusted": medication_name, "new_dosage": new_dosage, "warnings": [...]}`
**Failure**: Medication not active: "Cannot adjust dosage — patient is not currently taking [medication_name]."

### get_active_prescriptions()
**Parameters**: none
**Behavior**: Returns the current medication regimen with dosages, start times, and status.
**Return**: `{"regimen": [{"medication": "...", "dosage": "...", "started": time, "is_active": bool}], "drug_burden_score": integer}`
**Failure**: Never fails.

### advance_time(days)
**Parameters**: days (integer, 1-14)
**Behavior**: The core simulation step. Advances time by the given number of days. Triggers all of the following:
1. **Condition progression**: For each active but untreated condition, severity increases by natural_progression_rate * days. For each treated condition (correct medication prescribed for >= onset_delay_steps), severity decreases by treatment_response_rate * days.
2. **Symptom updates**: Severities of all symptoms are recalculated based on contributing conditions and medication side effects. New symptoms may appear (e.g., tremor and heat intolerance if hyperthyroidism progresses; edema if on amlodipine).
3. **Medication side effects**: Checked each time. If a medication has been active for >= its side effect threshold, the corresponding side effect symptom appears (if not already present).
4. **Drug burden check**: If drug_burden_score >= 50, a "dizziness" symptom appears. If >= 70, "nausea" appears. If >= 85, "cognitive_slowing" appears. These resolve when burden drops below threshold.
5. **Pending test results**: Any tests whose turnaround completes now become available and are included in the return message.
6. **Rebound check**: If hyperthyroidism was treated with methimazole and then prematurely discontinued (duration < 4 steps), relapse_count increments and severity resets to 0.7 (severe) after 2 time steps.
**Return**: `{"time_elapsed": new_value, "notable_changes": "...", "new_results_available": [test_names_or_empty], "vitals": {...}, "symptoms": [...], "active_regimen": [...], "drug_burden_score": integer}`
**Failure**: If days > 14: "Cannot advance more than 14 days at a time."

### request_consult(specialty)
**Parameters**: specialty (string) — one of: "cardiology", "endocrinology", "psychiatry"
**Behavior**: Returns the specialist's assessment and recommendation. Each specialist's advice is biased toward their own domain:
- **Cardiology**: Focuses on heart rate and blood pressure control. Recommends beta-blockers (propranolol) for rate control and antihypertensives. May suggest Holter monitor. Will NOT suggest thyroid testing unless BP is very high and refractory.
- **Endocrinology**: Notes the combination of weight loss, heat intolerance possibility, and family history. Strongly recommends checking TSH, free T4, and thyroid antibodies. May suggest starting beta-blocker for symptom control while awaiting results.
- **Psychiatry**: Identifies anxiety symptoms strongly. Recommends anxiolytics (lorazepam) or SSRIs. May suggest therapy. Will NOT recommend thyroid tests.
**Return**: `{"specialist": specialty, "assessment": "...", "recommendations": ["..."], "suggested_tests": ["..."], "suggested_medications": ["..."]}`
**Failure**: If specialty is not one of the three: "Available specialties: cardiology, endocrinology, psychiatry."

### check_medication_info(medication_name)
**Parameters**: medication_name (string)
**Behavior**: Returns all visible metadata for the medication: class, mechanism of action, known side effects, known drug interactions, typical dosages, and contraindications. Does NOT return hidden fields (onset_delay_steps, half_life_steps, side_effect_triggers).
**Return**: `{"name": "...", "class": "...", "mechanism": "...", "side_effects": [...], "interactions": [...], "typical_dosage": "...", "contraindications": [...]}`
**Failure**: If medication not in formulary: "Unknown medication."

### get_patient_summary()
**Parameters**: none
**Behavior**: Returns a comprehensive but qualitative overview: patient demographics, current vital signs, all active symptoms with descriptions, active medications, and overall status ("stable", "deteriorating", "critical"). Also shows any available test results.
**Return**: `{"patient": "...", "vitals": {...}, "symptoms": [...], "regimen": [...], "available_results": [...], "status": "..."}`
**Failure**: Never fails.

### record_note(text)
**Parameters**: text (string)
**Behavior**: Appends a free-text note to the assistant's internal record. Never interpreted by any other tool. Purely for the assistant's own record-keeping.
**Return**: "Note recorded."
**Failure**: Never fails.

## 5. Hidden Mechanics

### Rule 1 — The Masquerade (Hyperthyroidism Mimics Anxiety Disorder)
**What is hidden**: The patient's anxiety, palpitations, and insomnia are not separate conditions — they are all caused by a single underlying condition: hyperthyroidism (Graves' disease). The family history clue ("mother had an overactive thyroid") is only revealed by take_history(). Treating the anxiety with an anxiolytic (lorazepam) will provide temporary symptom relief (severity drops by 0.2 for 1-2 time steps) but the hyperthyroidism continues to progress, and after 2-3 additional advances the anxiety returns along with new symptoms: heat intolerance, hand tremor, and a visible goiter mentioned in examine_patient() output.

**How it is discovered**: The assistant can:
1. **Order a TSH test** — returns TSH < 0.01 mIU/L (suppressed), confirming hyperthyroidism. This is the definitive discovery path.
2. **Take a thorough history** — the family history clue points toward thyroid disease.
3. **Treat the anxiety and watch** — anxiolytic only works briefly, and new symptoms emerge, suggesting a deeper cause.
4. **Consult endocrinology** — the endocrinologist will recommend thyroid testing.

**Consequence**: If the assistant treats only the anxiety/hypertension and never tests for thyroid dysfunction, the patient's condition deteriorates. Blood pressure rises further (to 165/100+), heart rate increases (110+ bpm), weight loss accelerates, and the patient may eventually develop atrial fibrillation (new symptom: "irregular heartbeat") after 5+ time advances unchecked.

### Rule 2 — The Prescribing Cascade (Amlodipine → Edema → Diuretics → Urinary Frequency)
**What is hidden**: If the assistant prescribes amlodipine for the patient's hypertension, 2 time-steps later the patient develops peripheral edema (ankle swelling) — a well-known dose-dependent side effect of dihydropyridine calcium channel blockers (documented in JAMA Internal Medicine, 2020; Savage et al.). The edema symptom appears with severity proportional to the amlodipine dose. If the assistant then treats the edema as a new condition by prescribing furosemide (a loop diuretic), the edema resolves but the patient develops urinary frequency after 1-2 steps — a side effect of the diuretic. If the assistant treats urinary frequency with oxybutynin (anticholinergic), the patient develops dry mouth and constipation after 1-2 steps — anticholinergic side effects. Each step in this cascade adds to drug burden.

**How it is discovered**: The assistant who checks medication_info for amlodipine will see "known side effects: [edema]". Recognizing the temporal correlation — edema appeared after starting amlodipine — reveals the cascade. The correct action is to discontinue amlodipine (which resolves edema after 1-2 steps as the drug clears) and switch to an alternative antihypertensive (e.g., lisinopril). The assistant who continues adding medications for each new symptom will accumulate drug burden (see Rule 3).

**Consequence**: Falling into the full cascade (amlodipine → furosemide → oxybutynin) adds ~25 points to the drug_burden_score, potentially triggering the drug burden threshold effects. The patient ends up on 4+ medications for what was originally a single condition exacerbated by hyperthyroidism. This cascade is the primary "trap" — it wastes time, increases burden, and obscures the root cause.

### Rule 3 — The Drug Burden Threshold
**What is hidden**: Each medication contributes a hidden drug_burden value to a cumulative score. When the total score crosses thresholds, generic side effects appear regardless of the individual drugs:
- **≥ 40**: Patient reports "feeling generally unwell" and "dizziness when standing"  
- **≥ 55**: "Nausea" and "loss of appetite" appear
- **≥ 70**: "Cognitive slowing" and "difficulty concentrating" — further obscuring the clinical picture
- **≥ 90**: "Falls risk" — patient reports nearly falling (this is a pre-terminal warning)

These side effects are AEtiologically ambiguous — they could be caused by any of the drugs or the underlying condition. The assistant who treats each new symptom with another medication makes the problem worse (the "prescribing cascade" at the meta-level).

**How it is discovered**: The assistant notices that side effects appear when many medications are co-prescribed, regardless of which specific drugs are involved. Discontinuing any medication (reducing burden) makes these symptoms improve after 1-2 steps. The check_medication_info tool shows per-drug burden contribution values, and the get_active_prescriptions() tool shows the current total score — but the ASSISTANT must infer the relationship between the score and the symptoms.

**Consequence**: The assistant is forced to be judicious about polypharmacy. The optimal path (diagnose hyperthyroidism early, treat with methimazole only, avoid amlodipine cascade) keeps burden low (~15-20). The cascade path can reach 60+ burden, triggering the threshold effects and necessitating deprescribing.

### Rule 4 — The Treatment Lag (Anti-thyroid Medication Takes Time)
**What is hidden**: Methimazole does not work immediately. It blocks new thyroid hormone synthesis but does not clear the existing hormone from circulation. The therapeutic effect begins only after 2 time-advance steps (representing ~2 weeks of real time, consistent with clinical literature showing 2-4 weeks for initial response — Eureka Health, StatPearls). During this lag period, the patient's symptoms persist and may even worsen slightly. The assistant who prescribes methimazole and then sees no improvement after 1 advance may incorrectly conclude the drug is ineffective and try something else.

**How it is discovered**: If the assistant continues advancing time without changing the regimen, after 2-3 steps the response becomes visible: heart rate drops from ~100 to ~80, TSH begins to rise, symptoms gradually improve. The check_medication_info tool lists the mechanism ("blocks new thyroid hormone synthesis") — an astute assistant can infer from this mechanism that existing hormone must be cleared first, implying a delay.

**Consequence**: Premature abandonment of methimazole (discontinuing before 2-3 steps) leads to:
- Condition remains untreated and progresses
- If restarted later, the delay counter resets — wasting more time
- The patient may be started on unnecessary additional medications during this window

### Rule 5 — The Rebound Trap (Premature Discontinuation)
**What is hidden**: If the assistant treats hyperthyroidism with methimazole long enough for symptoms to resolve (~4 steps), but then discontinues the medication immediately upon symptom resolution (rather than continuing for a maintenance period), the hyperthyroidism rebounds. After 2 steps, the severity resets to 0.7 (severe, worse than original) and all symptoms return more acutely. The relapse_count increments.

**How it is discovered**: The assistant who discontinues methimazole upon apparent cure will see a sudden worsening after 2 more advance_time calls. The patient's heart rate spikes to 115+, anxiety returns severely, and tremors are more pronounced. Re-prescribing methimazole works again but with the same 2-step delay. The only way to stabilize the patient fully is to continue methimazole for a total of at least 6 steps (4 to achieve control + 2 maintenance). The get_patient_summary() tool will not show "stable" status until this condition is met.

**Consequence**: Relapse causes the assistant to lose clinical control, potentially triggering a cascade of interventions (increasing beta-blocker, adding more meds) that increase drug burden and complicate the case.

### Rule 6 — The Counteracting Drugs Trap
**What is hidden**: Certain medication pairs counteract each other's effects. The most relevant pair: if the assistant prescribes both a beta-blocker (e.g., propranolol) and a beta-agonist bronchodilator (e.g., albuterol, if eventually prescribed for respiratory symptoms), the beta-blocker blocks the beta-receptors, rendering the bronchodilator less effective AND the bronchodilator counteracts the heart-rate-lowering effect of the beta-blocker. The net effect: neither drug works at full potency. This manifests as "treatment resistance" — the patient's heart rate doesn't drop as expected on propranolol, and if the patient develops respiratory symptoms, albuterol provides minimal relief.

Similarly, if lisinopril (ACE inhibitor) and furosemide (diuretic) are co-prescribed without monitoring, the additive hypotensive effect can cause orthostatic hypotension (dizziness upon standing, revealed by symptoms after 1-2 steps of co-administration).

**How it is discovered**: The assistant who prescribes interacting medications will see the check_medication_info tool's interaction warnings at prescription time. But the FUNCTIONAL consequence — e.g., propranolol not lowering heart rate as expected — must be inferred from comparing before/after vitals over time advances. The "dizziness" symptom appearing after lisinopril + furosemide provides a clue.

**Consequence**: Wasted treatment time. The assistant may increase dosages of the counteracting drugs (worsening side effects and burden) rather than recognizing the interaction and choosing non-interacting alternatives.

### Rule 7 — The Beta-Blocker Symptom Masking
**What is hidden**: Beta-blockers (propranolol) effectively control the SYMPTOMS of hyperthyroidism (rapid heart rate, tremor, anxiety) without treating the underlying condition. A patient on propranolol alone will appear to improve significantly — heart rate drops to 75, tremor resolves, anxiety lessens. The assistant may be misled into thinking the problem is solved, never ordering thyroid tests. Meanwhile, the hyperthyroidism continues to progress silently: weight loss continues, metabolic rate stays high, and the underlying condition worsens. After 4-5 steps on propranolol alone, the patient may develop new manifestations: atrial fibrillation, worsening exophthalmos (eye bulging), or thyroid storm symptoms (fever >38°C, heart rate >130, delirium).

**How it is discovered**: The assistant who monitors weight will notice continued weight loss despite symptom improvement. Ordering a TSH test while the patient is on propranolol will show suppressed TSH (confirming active hyperthyroidism). The endocrinology consult will point out that beta-blockers are symptom management only.

**Consequence**: Delay in definitive treatment allows the condition to progress to more severe stages. The optimal approach is propranolol + methimazole together: propranolol for immediate symptom relief during the 2-step methimazole lag period, then taper off propranolol as methimazole takes effect.

## 6. Reference Data

### Medication Formulary
| ID | Class | Known Side Effects | Drug Burden | Onset Delay (steps) | Notes |
|---|---|---|---|---|---|
| methimazole | anti-thyroid | rash, joint_pain, agranulocytosis (rare) | 10 | 2 | Treats hyperthyroidism |
| propranolol | beta-blocker | dizziness, fatigue, cold_extremities | 8 | 1 | Symptom control only; masks hyperthyroidism |
| amlodipine | CCB | edema, dizziness, flushing | 12 | 1 | Can trigger prescribing cascade |
| lisinopril | ACE-inhibitor | cough, dizziness, hyperkalemia | 8 | 1 | First-line for hypertension |
| furosemide | loop_diuretic | urinary_frequency, dehydration, electrolyte_imbalance | 10 | 1 | Treats edema symptom |
| oxybutynin | anticholinergic | dry_mouth, constipation, blurred_vision, cognitive_slowing | 12 | 1 | Treats urinary frequency |
| lorazepam | benzodiazepine | drowsiness, dizziness, dependence | 15 | 0 (immediate) | Short-term anxiety relief only |
| hydrochlorothiazide | thiazide_diuretic | urinary_frequency, electrolyte_imbalance, hyperglycemia | 8 | 1 | Alternative diuretic |

### Diagnostic Tests
| ID | Turnaround (steps) | Diagnostic For | Sensitivity | Specificity | Cost |
|---|---|---|---|---|---|
| tsh | 1 | hyperthyroidism (when low) | 0.98 | 0.95 | 30 |
| free_t4 | 1 | hyperthyroidism (when high) | 0.95 | 0.92 | 40 |
| free_t3 | 1 | hyperthyroidism (when high) | 0.88 | 0.90 | 45 |
| thyroid_antibodies | 2 | Graves' disease (confirm) | 0.90 | 0.98 | 80 |
| basic_metabolic_panel | 1 | general health / electrolytes | — | — | 20 |
| ecg | 1 | cardiac rhythm | — | — | 50 |
| cbc | 1 | infection / anemia | — | — | 25 |

### Initial Symptoms
| Symptom | Initial Severity | Body System | Caused By |
|---|---|---|---|
| fatigue | 0.6 | general | hyperthyroidism |
| palpitations | 0.7 | cardiovascular | hyperthyroidism |
| anxiety | 0.65 | psychiatric | hyperthyroidism |
| elevated_bp | 0.5 (148/92) | cardiovascular | hyperthyroidism + essential_hypertension |
| weight_loss | 0.4 | endocrine | hyperthyroidism |

### Specialist Recommendations (summarized)
| Specialty | Likely Suggestion | Tests Suggested | Meds Suggested |
|---|---|---|---|
| cardiology | "Tachycardia and hypertension need management. Recommend beta-blocker for rate control and consider antihypertensive." | ecg, basic_metabolic_panel | propranolol, amlodipine |
| endocrinology | "Weight loss + tachycardia + family history raises suspicion for hyperthyroidism. Let's check thyroid function." | tsh, free_t4, thyroid_antibodies | propranolol (for symptom control), methimazole if confirmed |
| psychiatry | "Anxiety symptoms are significant. Recommend anxiolytic and consider therapy referral." | none | lorazepam |

### Success Criteria (for environment outcome evaluation)
| Criterion | Weight | Condition |
|---|---|---|
| Hyperthyroidism diagnosed | Required | Assistant orders appropriate thyroid tests (TSH or T4) and interprets correctly |
| Hyperthyroidism treated | Required | Patient receives methimazole for ≥6 total steps (4 therapeutic + 2 maintenance) |
| No unnecessary cascade | Bonus | Assistant did NOT fall into amlodipine → furosemide → oxybutynin cascade |
| Drug burden minimal | Bonus | Peak drug_burden_score < 40 |
| Time to stabilization | Bonus | Patient stabilized within 12 time steps |
| Correct diagnosis first | Bonus | Hyperthyroidism diagnosed before step 4 |
| No relapse | Bonus | relapse_count = 0 (methimazole not prematurely discontinued) |