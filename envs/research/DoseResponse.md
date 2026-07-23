1. **Direction**
   **DoseResponse** — a clinical pharmacology PK/PD simulation filling the gap between existing chemistry/lab environments (ReagentForge, LabBench, TheCatalyticCascade) and health record environments (HealthBridge). No existing environment explores pharmacokinetic compartment modeling, dose-response Emax relationships, or therapeutic window discovery through iterative multi-dose experimentation.

2. **Overview**
   The agent acts as a clinical pharmacologist conducting a First-in-Human (FIH) study for an experimental drug, **VeraPharm-X (VPX)** , on a cohort of virtual subjects. The goal is to discover the drug's hidden pharmacokinetic (PK) profile (one-compartment vs. two-compartment model, absorption rate ka, elimination rate ke, volume Vd, inter-compartmental clearance Q) and pharmacodynamic (PD) properties (Emax, EC50, Hill coefficient, baseline E0, therapeutic window) through iterative dose-and-measure experiments. The agent can administer single/multiple doses via different routes (IV bolus, IV infusion, oral), collect blood samples at user-chosen time points for drug concentration measurement, observe a PD biomarker response, test for drug-drug interactions with a co-administered inhibitor, and ultimately declare the complete PK/PD model. Hidden parameters drive concentration-time curves according to compartmental ODE dynamics; the agent must infer the model structure and parameter values by designing sampling schedules that reveal biexponential decay (indicating a second compartment), accumulation kinetics (revealing half-life), and the saturable Emax relationship (revealing EC50 and maximal effect). A narrow therapeutic window means exceeding the MTC (minimum toxic concentration) triggers adverse events, while falling below the MEC (minimum effective concentration) produces no therapeutic effect, forcing the agent to find the correct dosing regimen.

3. **Entities**

   **Study**
   - `study_id`: string, auto-generated "STUDY-001". Purpose: top-level container for the simulation episode.
   - `phase`: string, one of "screening", "single_dose", "multiple_dose", "ddi", "completed". Tracks the overall study workflow.
   - `is_active`: boolean, default true. Set false by declare_complete, max call limit (250), or safety termination.
   - `total_calls`: integer, counter of all tool calls made.
   - `drug_name`: string, fixed as "VeraPharm-X".
   - `max_subjects_enrolled`: integer, fixed at 12. Caps how many subjects can be enrolled simultaneously.
   - `budget`: float, starts at 500.0 (arbitrary units). Spent on assays, subject enrollment, and DDI probe drugs. Non-renewable.

   **Subject**
   - `subject_id`: string, auto-generated "SUBJ-001" through "SUBJ-012".
   - `status`: string, one of "screened", "enrolled", "active", "withdrawn", "completed". Gated lifecycle.
   - `weight_kg`: float, 50–100. Pre-assigned on enrollment. Hidden covariate affecting volume of distribution (Vd ∝ weight).
   - `egfr`: integer, 60–120 mL/min. Pre-assigned on enrollment. Hidden covariate affecting clearance (CL ∝ eGFR).
   - `genotype_cyp2c9`: string, "wildtype", "heterozygous", "poor". Pre-assigned. Hidden — poor metabolizers have 50% reduced clearance.
   - `cohort`: string, "single_ascending", "multiple_dose", "ddi". Assigned by `enroll_subject`.
   - `dose_history`: list of dicts. Each entry: {dose_mg, route, datetime, formulation}. Records all doses administered.
   - `concentration_history`: list of dicts. Each entry: {time_hr, concentration_ng_ml, subject_id}. All measured concentrations.
   - `effect_observations`: list of dicts. Each entry: {time_hr, biomarker_response_pct}. The PD biomarker (e.g., percent change from baseline).
   - `adverse_events`: list of strings. Populated when concentration exceeds MTC. Events: "mild_headache", "nausea", "qt_prolongation", "hepatic_enzyme_elevation".
   - `ddi_coadministered`: string or null. If subject is in "ddi" cohort, records the probe inhibitor given ("ketoconazole" or "rifampin").
   - `is_active`: boolean, true while subject is enrolled and not withdrawn/completed.

   **AssayResult**
   - `assay_id`: string, auto-generated "ASSAY-001".
   - `subject_id`: string, referencing Subject.
   - `time_hr`: float, the sampling time point in hours post-dose.
   - `concentration_ng_ml`: float, drug concentration measured. Precision: ±2% of true value plus bounded noise (±0.5 ng/mL).
   - `assay_type`: string, "plasma_pk" or "biomarker_pd".
   - `biomarker_response_pct`: float or null. The PD effect as percent change from baseline.
   - `is_below_loq`: boolean. True if concentration < 1.0 ng/mL (limit of quantitation). When true, returns "<LOQ".
   - `cost`: float. Assays cost 2 budget each.

   **DDIProbeDrug**
   - `probe_id`: string, "ketoconazole" or "rifampin".
   - `mechanism`: string. Ketoconazole → "CYP3A4_inhibitor", Rifampin → "CYP3A4_inducer". Only known to the agent if they read documentation or observe effects.
   - `effect_on_clearance`: hidden. Ketoconazole reduces CL by 60% (multiplicative factor 0.4). Rifampin increases CL by 200% (factor 3.0).
   - `stock_available`: integer, units remaining. Each administration consumes 1 unit. Starts at 5 per probe.

   **TherapeuticWindow** (hidden; never returned directly)
   - `mec_ng_ml`: float, hidden. Minimum effective concentration = 25.0 ng/mL.
   - `mtc_ng_ml`: float, hidden. Minimum toxic concentration = 120.0 ng/mL.
   - `therapeutic_range_ng_ml`: [25.0, 120.0]. Discovered by observing effect vs. toxicity at different dose levels.

   **PKModel** (hidden; never returned directly)
   - `num_compartments`: hidden, 2 (two-compartment model with central + peripheral).
   - `ka_hr`: hidden, 0.8 /hr (first-order absorption rate for oral route, null for IV).
   - `ke_hr`: hidden, 0.15 /hr (elimination rate from central compartment).
   - `vd_central_l`: hidden, 35 L (central volume of distribution).
   - `vd_peripheral_l`: hidden, 75 L (peripheral volume).
   - `q_intercompartmental_lhr`: hidden, 5 L/hr (inter-compartmental clearance).
   - `bioavailability_f`: hidden, 0.75 (oral bioavailability fraction).
   - `half_life_hr`: hidden, computed as ln(2)/ke ≈ 4.6 hr.
   - `michealis_menten_km`: hidden, null (linear kinetics; no saturation at these doses).

   **PDModel** (hidden; never returned directly)
   - `e0_pct`: hidden, 0.0 (baseline effect, no drug → no change).
   - `emax_pct`: hidden, 85.0 (maximum drug effect).
   - `ec50_ng_ml`: hidden, 40.0 (concentration producing 50% of Emax).
   - `hill_coefficient`: hidden, 1.2 (slight sigmoidicity).
   - `effect_direction`: hidden, "inhibition" (drug reduces biomarker). Effect = E0 - (Emax * C^hill) / (EC50^hill + C^hill).

4. **Tools**

   **enroll_subject**
   - Parameters: `cohort` (string: "single_ascending", "multiple_dose", "ddi"), optional `weight_kg` (float, 50–100, if omitted randomly assigned), optional `egfr` (integer, 60–120, if omitted randomly assigned).
   - Behavior: Checks that active enrolled subjects < max_subjects_enrolled (12). If cohort is "ddi", checks DDI probe stock is ≥1 for at least one probe. Creates a new Subject with status "enrolled", random hidden genotype, and assigns to specified cohort. Deducts 5 budget.
   - Return value: `{subject_id, weight_kg, egfr, cohort, genotype: "CYP2C9 wildtype" (always returns "wildtype" regardless of actual genotype — genotype is hidden)}`.
   - Failures: "Budget exhausted" if budget < 5. "Maximum subjects enrolled" if >= 12 active. "DDI probes depleted" if cohort=ddi but no probe stock. "Unknown cohort" if cohort not one of the three allowed.

   **administer_dose**
   - Parameters: `subject_id` (string), `dose_mg` (float, 1.0–1000.0), `route` (string: "iv_bolus", "iv_infusion", "oral"), `infusion_duration_hr` (float, 0.25–4.0, required only if route="iv_infusion", ignored otherwise).
   - Behavior: Records dose in subject's dose_history. Advances internal simulation clock for that subject. For IV bolus, adds dose amount to central compartment. For IV infusion, adds at zero-order rate. For oral, adds to absorption depot compartment (if two-compartment) and applies first-order absorption via ka. For DDI cohort subjects, if a probe was previously administered, applies the probe's clearance modifier to the PK calculation.
   - Return value: `{subject_id, dose_mg, route, message: "Dose administered."}`.
   - Failures: "Subject not found" if subject_id invalid. "Subject not active" if withdrawn/completed. "Route not supported" if route not recognized. "Budget exhausted" (no cost). If dose_mg would produce Cmax > 200 ng/mL (estimated from previous data or from population PK prediction), returns a warning: "Warning: Predicted Cmax exceeds 200 ng/mL — consider dose reduction" but does not block.

   **collect_sample**
   - Parameters: `subject_id` (string), `time_hr` (float, 0.0–72.0 post-most-recent-dose), `assay` (string: "pk", "pd", or "both").
   - Behavior: Simulates collecting a blood sample at the specified time relative to the most recent dose. Computes the true concentration at that time from the hidden PK ODE model (with covariate adjustments for weight, eGFR, genotype, and DDI status if applicable). Adds ±2% multiplicative noise + 0.5 ng/mL additive noise for realism. If the PD assay is requested, computes the biomarker response from the hidden Emax model. If concentration < 1.0 ng/mL, returns "<LOQ" for PK. Deducts 2 budget for "pk", 2 for "pd", 3 for "both".
   - Return value: `{assay_id, subject_id, time_hr, concentration_ng_ml (or "<LOQ"), biomarker_response_pct (or null), is_below_loq}`.
   - Failures: "Subject not found" if invalid. "Subject not active" if withdrawn. "No doses administered to this subject" if dose_history is empty. "Budget exhausted" if insufficient budget. "Time must be between 0 and 72 hours" if time_hr out of range.

   **administer_ddi_probe**
   - Parameters: `subject_id` (string), `probe_id` (string: "ketoconazole" or "rifampin"), `regimen` (string: "single_dose" or "multiple_dose_5days").
   - Behavior: Only allowed if subject's cohort is "ddi". If "single_dose", applies the probe's clearance modifier for the next 24 hours (simulated). If "multiple_dose_5days", applies it for the remainder of the subject's participation. Consumes 1 unit of probe stock. Deducts 10 budget.
   - Return value: `{subject_id, probe_id, regimen, message: "Probe administered. Monitor concentrations to observe effect on VPX clearance."}`.
   - Failures: "Subject not in DDI cohort" if cohort != "ddi". "Probe not found" if unknown probe_id. "Probe stock depleted" if no units left. "Subject already has an active DDI probe" if ddi_coadministered is already set. "Budget exhausted".

   **review_data**
   - Parameters: `subject_id` (string, optional), `cohort` (string, optional — filters to that cohort).
   - Behavior: Returns all subjects matching filters with: for each subject, dose_history (summarized), concentration_history (all measured points with time and concentration), effect_observations, adverse_events list, status, DDI status.
   - Return value: `{subjects: [{ subject_id, status, cohort, weight_kg, egfr, doses_administered: int, samples_collected: int, concentrations: [{time_hr, concentration_ng_ml}], pd_observations: [{time_hr, response_pct}], adverse_events: [string], ddi_probe: string|null }]}`.
   - Failures: None.

   **get_subject_details**
   - Parameters: `subject_id` (string).
   - Behavior: Returns full detailed history for a single subject, including all raw assay results.
   - Return value: `{subject_id, status, cohort, weight_kg, egfr, dose_history: [list], assay_results: [list], adverse_events: [list], ddi_probe, genotype_label: "CYP2C9 wildtype" (always this string — genotype hidden)}`.
   - Failures: "Subject not found".

   **run_population_pk_analysis**
   - Parameters: `subject_ids` (list of strings, 2–12 subjects).
   - Behavior: Runs a population PK model fit on the collected data from the specified subjects. Uses all concentration-time points those subjects have. Returns estimated PK parameters with confidence intervals. The accuracy of estimates improves with more subjects and more time points. If data is too sparse (< 2 subjects or < 3 samples per subject), returns a warning. Deducts 15 budget.
   - Return value: `{estimated_parameters: {ka_hr: {estimate, ci_90_low, ci_90_high}, ke_hr: {estimate, ci_90_low, ci_90_high}, vd_central_l: {estimate, ci_90_low, ci_90_high}, vd_peripheral_l: {estimate, ci_90_low, ci_90_high}, q_lhr: {estimate, ci_90_low, ci_90_high}, num_compartments: {estimate: "1" or "2", confidence: "low"|"medium"|"high"}, half_life_hr: {estimate, ci_90_low, ci_90_high}, message: string}}`.
   - Failures: "Budget exhausted". "Insufficient data — need at least 2 subjects with 3+ samples each".

   **run_pd_analysis**
   - Parameters: `subject_ids` (list of strings, 1–12).
   - Behavior: Fits an Emax PD model to the concentration-effect data from the specified subjects. Returns parameter estimates. Deducts 10 budget.
   - Return value: `{estimated_parameters: {e0_pct: {estimate, ci_90_low, ci_90_high}, emax_pct: {estimate, ci_90_low, ci_90_high}, ec50_ng_ml: {estimate, ci_90_low, ci_90_high}, hill_coefficient: {estimate, ci_90_low, ci_90_high}, r_squared: float, message: string}}`.
   - Failures: "Budget exhausted". "Insufficient data — need at least 3 concentration-effect pairs across 2+ dose levels".

   **report_adverse_event**
   - Parameters: `subject_id` (string).
   - Behavior: Checks current predicted concentration for the subject. If concentration > MTC (120 ng/mL), selects an adverse event from a severity-weighted list based on how far above MTC: 1–1.5x → "mild_headache" or "nausea"; 1.5–2x → "qt_prolongation"; >2x → "hepatic_enzyme_elevation". Adds event to adverse_events list. If any subject accumulates 3+ adverse events, that subject's status becomes "withdrawn". If all active subjects are withdrawn, the study ends with safety termination.
   - Return value: `{subject_id, adverse_event: string|null, event_count: int, subject_withdrawn: bool}`.
   - Failures: "Subject not found". "Subject not active". "No doses administered".

   **withdraw_subject**
   - Parameters: `subject_id` (string), `reason` (string, optional).
   - Behavior: Sets subject status to "withdrawn". Frees a slot in max_subjects_enrolled.
   - Return value: `{subject_id, new_status: "withdrawn"}`.
   - Failures: "Subject not found". "Subject already withdrawn or completed".

   **declare_complete**
   - Parameters: `pk_ka` (float, optional), `pk_ke` (float, optional), `pk_vd_central` (float, optional), `pk_vd_peripheral` (float, optional), `pk_q` (float, optional), `pk_num_compartments` (int, optional), `pd_emax` (float, optional), `pd_ec50` (float, optional), `pd_hill` (float, optional), `mec` (float, optional), `mtc` (float, optional).
   - Behavior: Compares each submitted value against the hidden true parameter. Each parameter within ±20% of the true value counts as "correct". Requires ≥ 7 of 11 parameters correct AND no subject currently having concentration > MTC (study must be safe). Also requires at least 5 subjects have participated and at least 20 samples collected across the study.
   - Return value: If all conditions met: "SUCCESS — PK/PD profile of VeraPharm-X successfully characterized. Parameters correct: X/11. Study complete." If conditions not met, returns specific refusal message: which parameters are wrong (without revealing true values), safety status, and data adequacy. Sets is_active=false on success.
   - Failures: "Study still active — resolve safety concerns or collect more data before declaring complete." Also fails if called before minimal data adequacy.

5. **Hidden Mechanics**

   **Rule 1: Two-Compartment Model Structure — Biphasic Decline**
   - **What is hidden**: The drug follows a two-compartment model (central + peripheral), not a one-compartment model. After an IV bolus, concentration declines in two phases: a rapid *distribution phase* (α-phase) where drug moves from central to peripheral compartment, followed by a slower *elimination phase* (β-phase). A one-compartment model would show a single straight line on a log-linear plot; the two-compartment model shows a characteristic "hockey stick" bend.
   - **How discovered**: The agent must administer an IV bolus dose to a subject, then collect samples at multiple time points (e.g., at 0.25, 0.5, 1, 2, 4, 8, 12, 24 hr). When plotted on a log-linear scale (or when `run_population_pk_analysis` is run), early time points show a steeper decline than later time points. The agent should notice this inconsistency with a one-compartment model. If the agent collects only early (≤4 hr) or only late (≥8 hr) samples, they will miss the biexponential shape and infer the wrong model.
   - **Consequence**: If the agent declares a one-compartment model (num_compartments=1), that parameter is marked wrong. Dosing predictions based on one-compartment assumptions will be systematically wrong — for example, the predicted trough concentration before the next dose will be too low (ignoring drug redistributing back from peripheral compartment), potentially causing the agent to overdose thinking the drug cleared faster than it actually does.

   **Rule 2: Covariate Effects on PK — Hidden Patient Variability**
   - **What is hidden**: PK parameters vary across subjects based on three hidden covariates: (1) **Body weight** affects volume of distribution: Vd = Vd_population × (weight/70)^0.75; (2) **eGFR** affects clearance: CL = CL_population × (eGFR/90)^0.5; (3) **CYP2C9 genotype** affects clearance: "wildtype" → normal, "heterozygous" → 70% of normal CL, "poor" → 50% of normal CL. These are never revealed directly; the genotype always displays "CYP2C9 wildtype" regardless of actual genotype.
   - **How discovered**: The agent enrolls multiple subjects, administers the same dose, and collects samples at the same time points. They will observe that concentration measurements vary across subjects even with identical dosing. Plotting concentration vs. weight reveals an inverse relationship (lighter subjects have higher concentrations). Plotting vs. eGFR reveals a similar pattern (lower eGFR → higher concentration). The genotype effect is subtler: if two subjects with similar weight and eGFR still show ~2x difference in concentrations, that flags a hidden factor. The agent must compare `get_subject_details` across many subjects and cross-reference concentration data with the visible weight and eGFR fields. The genotype can only be confirmed by enrolling enough subjects to see the bimodal/trimodal distribution of clearance-corrected concentrations.
   - **Consequence**: If the agent ignores covariates, `run_population_pk_analysis` will produce wide confidence intervals, and dose predictions for individual subjects may be inaccurate. A subject with poor metabolizer genotype and low eGFR could experience toxic concentrations at a dose that is safe for most subjects — triggering adverse events that seem to occur "randomly" unless the agent figures out which subjects are vulnerable and adjusts their doses.

   **Rule 3: Therapeutic Window — Non-Linear PK/PD Separation**
   - **What is hidden**: The drug has a narrow therapeutic window: MEC = 25 ng/mL, MTC = 120 ng/mL (a ratio of only ~5x). The PD effect follows a saturable Emax curve with EC50 = 40 ng/mL (within the window). This means: (a) at doses producing concentrations < 25 ng/mL, there is no meaningful therapeutic effect (biomarker response < ~38% of max); (b) at concentrations above 120 ng/mL, adverse events occur; (c) the Emax curve saturates around 200 ng/mL (where effect approaches 100% of Emax), but toxicity precedes full efficacy by this concentration route.
   - **How discovered**: The agent must run a dose-escalation study. Starting with a low dose (e.g., 10 mg) → collect PK+PD → see low effect. Escalate to 50 mg → see moderate effect possibly with mild AE if subject is a poor metabolizer. Escalate to 150 mg → see strong effect AND adverse events. The key insight comes from plotting concentration vs. effect (PD curve) and concentration vs. toxicity (threshold). The agent runs `run_pd_analysis` to get the Emax curve, then uses `report_adverse_event` or observes elevated concentrations to find the MTC. Cross-referencing, they find the therapeutic window. A subject receiving 100 mg oral might reach Cmax ≈ 100 ng/mL (in window) at t=1-2 hr, while 200 mg oral yields Cmax ≈ 200 ng/mL (toxic). The exact MEC/MTC values require probing across dose levels.
   - **Consequence**: If the agent does not discover the window, they might pick a dose that is either ineffective (too low) or toxic (too high). The goal of `declare_complete` requires stating MEC and MTC correctly. Additionally, while running the study, if any subject has sustained concentration > 120 ng/mL and the agent doesn't adjust, adverse events accumulate and subjects withdraw, potentially ending the study in safety failure.

   **Rule 4: Drug-Drug Interaction — CYP3A4 Inhibition/Induction**
   - **What is hidden**: Ketoconazole is a strong CYP3A4 inhibitor that reduces VPX clearance by 60% (multiplying CL by 0.4). Rifampin is a strong CYP3A4 inducer that increases VPX clearance by 200% (multiplying CL by 3.0). Neither the mechanism nor the magnitude is stated. Subjects in the "ddi" cohort can receive a probe before VPX dosing.
   - **How discovered**: The agent enrolls a subject in the "ddi" cohort, administers ketoconazole (via `administer_ddi_probe` with multiple_dose_5days), then administers a standard VPX dose, and collects samples. Compared to a non-DDI subject receiving the same dose, concentrations will be dramatically higher (2-3x) and decline much more slowly. The agent infers that ketoconazole inhibits clearance. Conversely, administering rifampin produces the opposite effect — lower concentrations and faster decline. The agent must recognize this as a drug-drug interaction. If they then administer VPX to a DDI subject who has received ketoconazole at a dose that was safe in non-DDI subjects, the subject may experience toxic concentrations and adverse events — demonstrating the clinical relevance of DDI.
   - **Consequence**: To achieve full characterization of VPX, the agent should understand and ideally quantify the DDI effect. The `declare_complete` parameters do not explicitly include a DDI field, but the safety check (no subject with concentration > MTC) can be triggered by DDI-unaware dosing, and a well-characterized study should demonstrate understanding of the DDI. The DDI knowledge implicitly helps the agent get better PK estimates by explaining otherwise outlier data points.

   **Constraint 1: Budget — Shared Research Funding**
   - **What is hidden**: Nothing; the budget is visible. But the cumulative spend across enrollment (5/subject), PK assays (2/sample), PD assays (2/sample, 3 for both), population PK analysis (15), PD analysis (10), and DDI probe administration (10) means the agent must strategically allocate resources. With a starting budget of 500 and typical costs: 12 subjects × 5 = 60 enrollment; if each subject gets 8 PK+PD samples at 3 each = 24/subject × 12 = 288; that's already 348. Add a popPK analysis (15), a PD analysis (10), and a DDI probe (10) = 383. This leaves ~117 for extra samples and repeats. The agent who collects too many samples unnecessarily or repeats experiments without a clear hypothesis may run out before populating enough data for accurate parameter estimation.
   - **How discovered**: The agent monitors budget via return values (costs are reported). The budget bar decreases with each expensive operation. The agent must decide: more subjects vs. more samples per subject? Population analysis vs. more individual data? Early warning: after spending ~350, the agent should have enough data for a popPK run — if not, they've over-sampled inefficiently.
   - **Consequence**: Budget exhaustion terminates the study prematurely. The agent must design an efficient sampling schedule, not just brute-force sample at every possible time point.

   **Constraint 2: Subject Limit — Cohort Capacity**
   - **What is hidden**: Nothing; max_subjects_enrolled = 12 is visible. However, withdrawing a subject is irreversible and reduces the effective sample size. The agent starts with 12 possible subjects. If they withdraw subjects hastily (e.g., at the first adverse event instead of reducing dose), they shrink their dataset. Since `run_population_pk_analysis` needs ≥2 subjects with 3+ samples each, and the quality of estimates improves with N, the agent is incentivized to manage subjects carefully.
   - **How discovered**: Obvious from enrollment failures. But the constraint forces a trade-off: maximize subjects for robust population analysis vs. concentrate samples on fewer subjects for rich individual curves. The agent discovers through attempting enrollment that 12 is the hard cap.
   - **Consequence**: If the agent withdraws 6 subjects due to unmanaged toxicity, the remaining 6 may still provide adequate data, but confidence intervals from `run_population_pk_analysis` will widen, making it harder to get parameters within the ±20% accuracy threshold.

   **Constraint 3: Assay Limit of Quantitation (LOQ) — Missing Data at Low Concentrations**
   - **What is hidden**: The assay has a lower LOQ of 1.0 ng/mL. Samples collected late after dosing (e.g., 24+ hr post-dose for low doses) may return "<LOQ". This is a real-world constraint that means the terminal phase of the concentration-time curve cannot be observed indefinitely, introducing censored data.
   - **How discovered**: The agent collects a sample at a late time point and receives `concentration_ng_ml: "<LOQ"` and `is_below_loq: true`. This truncation means the terminal half-life estimate becomes less precise (and `run_population_pk_analysis` will reflect wider CIs for ke and half-life if many samples are below LOQ).
   - **Consequence**: The agent must sample at times when concentrations are expected to be detectable. Sampling too early misses the distribution phase; sampling too late hits LOQ. The optimal sampling schedule for a two-compartment IV bolus might be: 0.25, 0.5, 1, 2, 4, 8, 12 hr. At 24 hr, a low-dose subject might be < LOQ. The agent infers that higher doses or loading doses can extend the detectable window.

6. **Reference Data**

   **Subjects Reference Data** (pre-generated pool of 24 potential subjects; 12 are assigned on enrollment, the rest are reserve)

   | Subject ID | Weight (kg) | eGFR (mL/min) | CYP2C9 Genotype (hidden) |
   |-----------|------------|---------------|--------------------------|
   | SUBJ-001  | 68         | 90            | wildtype                 |
   | SUBJ-002  | 82         | 75            | wildtype                 |
   | SUBJ-003  | 55         | 110           | heterozygous             |
   | SUBJ-004  | 74         | 85            | wildtype                 |
   | SUBJ-005  | 91         | 60            | poor                     |
   | SUBJ-006  | 63         | 95            | wildtype                 |
   | SUBJ-007  | 78         | 70            | heterozygous             |
   | SUBJ-008  | 59         | 105           | wildtype                 |
   | SUBJ-009  | 85         | 80            | wildtype                 |
   | SUBJ-010  | 70         | 65            | poor                     |
   | SUBJ-011  | 66         | 100           | wildtype                 |
   | SUBJ-012  | 95         | 55            | heterozygous             |
   | SUBJ-013  | 72         | 88            | wildtype                 |
   | SUBJ-014  | 60         | 115           | wildtype                 |
   | SUBJ-015  | 80         | 72            | poor                     |
   | SUBJ-016  | 77         | 92            | wildtype                 |
   | SUBJ-017  | 64         | 82            | heterozygous             |
   | SUBJ-018  | 88         | 68            | wildtype                 |
   | SUBJ-019  | 69         | 98            | wildtype                 |
   | SUBJ-020  | 76         | 78            | poor                     |
   | SUBJ-021  | 83         | 62            | wildtype                 |
   | SUBJ-022  | 58         | 108           | heterozygous             |
   | SUBJ-023  | 71         | 85            | wildtype                 |
   | SUBJ-024  | 87         | 73            | wildtype                 |

   **Adverse Event Lookup Table** (triggered by concentration vs. MTC ratio)

   | Multiple of MTC | Adverse Event                                 | Severity Weight |
   |----------------|-----------------------------------------------|-----------------|
   | 1.0–1.3x       | "mild_headache"                               | 1               |
   | 1.0–1.3x       | "nausea"                                      | 1               |
   | 1.3–1.7x       | "qt_prolongation"                             | 2               |
   | 1.3–1.7x       | "dizziness"                                   | 1               |
   | 1.7–2.5x       | "hepatic_enzyme_elevation"                    | 3               |
   | 2.5x+          | "severe_hepatotoxicity"                        | 4               |

   Subjects withdrawn after accumulating 3+ adverse events (any severity).

   **DDI Probe Drugs Reference** (returned by a "documentation" tool or visible as initial knowledge)

   | Probe ID     | Name           | Typical Clinical Use               | Reported Effect on CYP3A4 |
   |-------------|---------------|-----------------------------------|--------------------------|
   | ketoconazole | Ketoconazole   | Antifungal                        | Strong inhibitor         |
   | rifampin     | Rifampin       | Antibiotic (tuberculosis)         | Strong inducer           |

   Note: The exact magnitude (40% CL or 300% CL) is NOT given — only the qualitative direction.

   **Sampling Reference Guide** (provided in initial briefing to orient the agent, not required)

   | Parameter               | Typical Sampling Window (hr) | Notes                          |
   |------------------------|-----------------------------|--------------------------------|
   | Distribution phase     | 0–2                         | Capture α-phase for 2-cmt model |
   | Elimination phase      | 2–24                        | Capture β-phase slope          |
   | Cmax (oral)            | 0.5–2                       | Depends on ka rate             |
   | Trough (multiple dose) | pre-dose & 24h post-dose    | Assess accumulation            |
   | PD effect              | 0–24                        | Align with PK sampling         |