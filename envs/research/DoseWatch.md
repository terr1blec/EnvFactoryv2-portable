# DoseWatch — Clinical Pharmacology Therapeutic Drug Monitoring Simulation

## 1. Direction
A Phase I clinical trial simulation where the agent manages a cohort receiving a narrow-therapeutic-index investigational drug and must discover hidden CYP3A4-mediated drug-drug interactions, therapeutic windows, steady-state kinetics, and accumulation dynamics through iterative dosing, PK sampling, safety monitoring, and dose adjustment. This fills a **mechanics gap**: no existing environment models pharmacokinetic drug-drug interactions (enzyme inhibition/induction), steady-state accumulation, or therapeutic-index management — all of which require multi-call inference from persistent state.

## 2. Overview
The agent acts as a clinical pharmacologist running a Phase I single-ascending-dose / multiple-ascending-dose trial of **Compound Z**, a fictional investigational drug. The trial follows a cohort of 6 healthy volunteers over up to 15 simulated days. The agent controls: dose level and dosing schedule; when blood samples are drawn (PK sampling); which concomitant medications (known CYP3A4 modulators) are co-administered; and whether meals accompany dosing. The environment returns: measured plasma concentrations of Compound Z at each PK draw; a composite adverse-event grade (0–4); and a therapeutic-response biomarker level (0–100). The hidden internal model simulates one-compartment PK with first-order elimination and absorption, with clearance modulated by CYP3A4 inhibition/induction when interacting drugs are present. The objective is to identify the **Recommended Phase II Dose (RP2D)** — the highest dose that maintains trough concentrations within the therapeutic window (10–20 mg/L) without triggering Grade ≥3 adverse events — by the end of the simulated trial.

## 3. Entities

### TrialState
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| trial_day | integer | 0–15, starts at 0 | Current day of the trial. Advanced by advance_time. |
| is_active | boolean | True | False after declare_rp2d succeeds or call limit (250) reached. |
| total_calls | integer | 0 | Cumulative tool calls this episode. |
| call_limit | integer | 250 | Soft cap; after this, is_active forced false. |
| cohort_size | integer | 6 | Number of enrolled volunteers. Fixed. |
| phase | string | 'sad' or 'mad' | Starts 'sad' (single ascending dose). Flips to 'mad' after the agent calls initiate_mad. In SAD phase, each dose is a one-time administration with washout. In MAD phase, daily dosing for 7 days. |
| sad_doses_completed | integer | 0 | Number of SAD cohorts dosed (0–4). Each SAD cohort is a single dose level tested in 2 subjects. |
| mad_days_completed | integer | 0 | Days of MAD dosing completed (0–7). |
| rp2d_declared | boolean | False | Set true by declare_rp2d. |
| current_dose_mg | integer | 0 | The most recent dose level administered (mg). |
| safety_grade_max | integer | 0–4 | Highest adverse event grade observed across all subjects so far. Updated after each advance_time. |
| biomarker_mean | float | 0–100 | Mean therapeutic biomarker level across cohort (higher = better efficacy, target ≥40). Updated after PK draws. |
| food_condition | string | 'fasted','fed','none' | 'none' until set_food_condition is called. The food condition for the next dose. |

### SubjectCohort (six entries, auto-managed as a group)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| subject_ids | list[string] | ['S01','S02','S03','S04','S05','S06'] | Unique subject identifiers. |
| doses_administered | array[dict] | [] | List of {day, dose_mg, drug, food_condition} per administration event. |
| pk_samples | array[dict] | [] | List of {day, hours_post_dose, drug_concentration_mg_per_L, drug_name}. Each entry is a PK observation. |
| concomitant_drugs | list[string] | [] | Drugs currently being co-administered. Can include 'clarithromycin', 'rifampin', 'fluconazole', or be empty. |

### DrugInfo (read-only reference — drugs the agent can administer)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| drug_id | string | Unique | e.g. 'compound_z', 'clarithromycin', 'rifampin', 'fluconazole' |
| name | string | | Display name. |
| drug_type | string | 'investigational','inhibitor','inducer' | Classifies the drug. |
| known_interactions | string | | Human-readable hint about known interaction potential (e.g. 'Strong CYP3A4 inhibitor — may increase levels of CYP3A4 substrates'), visible via inspect_drug. |

### PK_Parameters (hidden — never returned to agent)
| Field | Type | Description |
|---|---|---|
| t_half_hours | float | 24.0. Elimination half-life of Compound Z. |
| vd_L | float | 50.0. Volume of distribution. |
| ka_per_hour | float | 1.0. Absorption rate constant (oral). |
| cl_L_per_hour | float | 1.44. Baseline clearance (CL = 0.693 * Vd / t_half = 0.693*50/24 ≈ 1.44). |
| bioavailability | float | 0.70 (fasted), 0.90 (fed). |
| therapeutic_range_low | float | 10.0 mg/L (trough). |
| therapeutic_range_high | float | 20.0 mg/L (trough). |
| toxic_threshold | float | 25.0 mg/L (Cmax). |
| subtherapeutic_threshold | float | 8.0 mg/L (trough). |

### ConcomitantEffect (hidden — pharmacological effects of co-administered drugs)
| Field | Type | Description |
|---|---|---|
| clarithromycin_effect | float | 0.20 (CL multiplier). Strong CYP3A4 inhibitor: reduces clearance to 20% of baseline → ~5x AUC increase. |
| rifampin_effect | float | 5.0 (CL multiplier). Strong CYP3A4 inducer: increases clearance to 500% of baseline → ~80% AUC decrease. |
| fluconazole_effect | float | 0.40 (CL multiplier). Moderate CYP3A4 inhibitor: reduces clearance to 40% of baseline → ~2.5x AUC increase. |
| onset_days | int | 2 (inhibitors take 1–2 days to reach full effect; inducers take 3–5 days). |
| offset_days | int | 3 (after discontinuation, effect washes out over 3 days for inhibitors, 5 days for inducers). |

## 4. Tools

### administer_dose
**Parameters**: `drug_id` (string, default: 'compound_z'), `dose_mg` (integer, 10–400, default: 50), `subject_ids` (list[string], default: all subjects)
**Behavior**: Records a dose administration event for the specified subjects on the current trial_day. In SAD phase, this is a single dose with washout. In MAD phase, this starts or continues a daily dosing regimen. The drug is added to the subject's dosing history. If `food_condition` has been set (via set_food_condition), bioavailability is adjusted for the fed/fasted state. The agent can administer a different dose than previously used — this changes the dose for the current and future administrations. If drug_id is a concomitant drug (clarithromycin, rifampin, fluconazole), it adds that drug to the subject's concomitant_drugs list (starting a co-administration period) — the dose_mg for concomitants is ignored (fixed at standard clinical doses internally: clarithromycin 500mg BID, rifampin 600mg QD, fluconazole 200mg QD).
**Returns**: `{drug_id, dose_mg, day, food_condition, subjects, message}` confirming administration. 
**Fails** (state unchanged) if: trial_day is 0 (must call set_food_condition or advance_time first); dose_mg not in [10,25,50,100,200,400]; drug_id unrecognized; phase is 'mad' and mad_days_completed >= 7; phase is 'sad' and sad_doses_completed >= 4; subjects list contains invalid IDs.

### draw_pk_sample
**Parameters**: `hours_post_dose` (integer, 1–48, default: 24), `subject_ids` (list[string], default: all subjects)
**Behavior**: Draws a PK blood sample from specified subjects at the given hours_post_dose relative to the most recent dose administration. The environment computes the plasma concentration of Compound Z using a one-compartment PK model with first-order elimination, modulated by the current clearance multiplier (affected by any concomitant drugs present, with their onset/offset dynamics). If hours_post_dose is before the absorption phase completes (<2h), Cmax may not have been reached. If hours_post_dose is multiple (e.g. 24h), this measures a trough concentration. If a concomitant drug is present and its onset_days have elapsed, the PK reflects the modulated clearance. The result is added to pk_samples.
**Returns**: `{subject_id, hours_post_dose, drug_concentration_mg_per_L (rounded to 0.1), drug_name, safety_grade_current, biomarker_current}` for each subject, plus summary statistics (mean, min, max across cohort).
**Fails** (state unchanged) if: no dose has been administered yet; hours_post_dose not in valid range; subject_ids invalid.

### advance_time
**Parameters**: `days` (integer, 1–7, default: 1)
**Behavior**: Advances trial_day by the specified number of days. For each day advanced: (1) in SAD phase, if days pass beyond the washout period (3 days post-dose), the next cohort can be dosed; (2) in MAD phase, increments mad_days_completed; (3) computes PK decay for any unmeasured doses based on elimination half-life; (4) accumulates any concomitant drug effects (onset/offset progressing); (5) if a concomitant inducer is present for 3+ days after a new dose, the induction effect takes hold — subsequent PK samples will show lower concentrations; (6) if a concomitant inhibitor is present for 2+ days after a new dose, the inhibition effect takes hold — subsequent PK samples will show higher concentrations; (7) computes safety_grade_max (random variability with probability proportional to Cmax above toxic threshold: if mean Cmax > 25 mg/L, 70% chance of Grade 3+ event; if > 20 mg/L, 20% chance; baseline 2%); (8) computes biomarker_mean (proportional to average trough concentration, sigmoid: 5 + 95 * (Ctrough^1.5 / (Ctrough^1.5 + 12^1.5)) for Ctrough in mg/L, capped at 100).
**Returns**: `{new_day, phase, safety_grade_max, biomarker_mean, mad_days_completed, sad_doses_completed, events (list of notable events e.g. "Day 5: Clarithromycin inhibition now fully effective — Compound Z clearance reduced to 20% of baseline")}`.
**Fails** (state unchanged) if: days not in [1,7]; is_active is false; advancing would exceed trial_day 15; advancing would exceed 7 MAD days when in MAD phase.

### set_food_condition
**Parameters**: `condition` (string, default: 'fasted', choices: ['fasted','fed'])
**Behavior**: Sets the food condition for the next dose administration. 'fed' = administered with high-fat meal, increases bioavailability from 0.70 to 0.90, delays Tmax from 2h to 4h, increases Cmax by ~30%. The condition persists for all subsequent doses until changed.
**Returns**: `{condition, message: "Next dose will be administered [fasted/fed]"}`
**Fails** (state unchanged) if: condition not in valid choices.

### initiate_mad
**Parameters**: `none`
**Behavior**: Transitions the trial from SAD to MAD phase. Requires at least 2 SAD cohorts completed (sad_doses_completed >= 2) so that the agent has some PK data. Sets phase='mad', resets mad_days_completed=0. The agent can now start a 7-day multiple-ascending-dose regimen by calling administer_dose (once, which sets the dose for all 7 MAD days) followed by advance_time. In MAD phase, each dose is administered daily; PK sampling can be done at various points during the 7 days.
**Returns**: `{phase, message: "MAD phase initiated. Administer a dose to begin 7-day regimen."}`
**Fails** (state unchanged) if: already in MAD phase; fewer than 2 SAD cohorts completed; trial_day is 0.

### add_concomitant
**Parameters**: `drug_id` (string, required), `start_day` (integer, default: current trial_day + 1)
**Behavior**: Schedules a concomitant medication to be co-administered starting on start_day. The drug is added to the cohort's concomitant_drugs list and will be virtually "taken" alongside Compound Z each day. The drug's effect on Compound Z clearance begins after its onset_days and washes out after its offset_days following discontinuation (via remove_concomitant). Multiple concomitants can be active simultaneously.
**Returns**: `{drug_id, start_day, effect_description, message: "Clarithromycin (strong CYP3A4 inhibitor) will be co-administered starting day N. Expect increased Compound Z exposure."}`
**Fails** (state unchanged) if: drug_id not one of ['clarithromycin','rifampin','fluconazole']; drug_id already in concomitant_drugs; start_day > 15 or start_day <= trial_day.

### remove_concomitant
**Parameters**: `drug_id` (string, required)
**Behavior**: Discontinues the specified concomitant drug. Its effect on clearance begins to wash out according to its offset_days. Removes drug_id from concomitant_drugs list.
**Returns**: `{drug_id, message: "Rifampin discontinued. CYP3A4 induction effect will wash out over ~5 days."}`
**Fails** (state unchanged) if: drug_id not currently in concomitant_drugs.

### inspect_pk_data
**Parameters**: `subject_ids` (list[string], default: all), `day_range` (tuple[int,int], default: all)
**Behavior**: Returns all PK samples matching the filters, plus the current dosing schedule and concomitant drug list.
**Returns**: `{pk_samples (list), current_dose_mg, concomitant_drugs, food_condition, trial_day, phase}`.

### inspect_drug
**Parameters**: `drug_id` (string, required)
**Behavior**: Returns the DrugInfo entry for the specified drug, including its known_interactions field.
**Returns**: `{drug_id, name, drug_type, known_interactions}`.
**Fails** (state unchanged) if: drug_id not found.

### view_trial_status
**Parameters**: `none`
**Behavior**: Returns a comprehensive snapshot: trial_day, phase, safety_grade_max, biomarker_mean, current_dose_mg, concomitant_drugs, food_condition, mad_days_completed, sad_doses_completed, and the PK time-course summary (last 5 data points).
**Returns**: Status dict as described.

### declare_rp2d
**Parameters**: `dose_mg` (integer, required), `justification` (string, optional)
**Behavior**: Submits the agent's recommended Phase II dose. Preconditions: must have completed at least 5 days of MAD phase and have at least 3 PK data points showing trough levels within therapeutic range (10–20 mg/L) at that dose without Grade ≥3 adverse events. Internally checks: at the declared dose, was the mean trough concentration ≥10 and ≤20 mg/L, AND was safety_grade_max < 3. If conditions met, sets is_active=False and returns success with RP2D accepted. Otherwise returns failure with explanation of which condition failed (e.g. "Mean trough concentration was 8.2 mg/L — below therapeutic threshold of 10 mg/L").
**Fails** (state unchanged) if: MAD phase not completed for ≥5 days; insufficient PK data; dose_mg was never actually administered; conditions not met (returns explanation, agent can continue).

## 5. Hidden Mechanics

### 5.1 Rules

**Rule 1: CYP3A4-Mediated Clearance Modulation**
*What is hidden*: Compound Z is a sensitive CYP3A4 substrate. Its clearance is not fixed — it is multiplied by a factor determined by any concomitant drugs present. The agent does not know this pathway up front; the drug's label and `inspect_drug` only say "Primarily hepatically metabolized."
*How discovered*: The agent adds clarithromycin to the regimen (via add_concomitant), administers the same dose of Compound Z they used previously, advances 2+ days, and draws a trough PK sample. The observed concentration will be ~5× higher than the previous trough at the same dose. Similarly, adding rifampin will cause trough concentrations to fall to ~20% of previous levels at the same dose. By testing different concomitants and observing the concentration changes, the agent infers that Compound Z is metabolized by CYP3A4 — because the direction and magnitude match the known interaction profiles of these index inhibitors/inducers.
*Consequence*: The agent must adjust the Compound Z dose downward (e.g., from 200 mg QD to 50 mg QD) when co-administering a strong CYP3A4 inhibitor to keep troughs within the therapeutic window, or upward when co-administering an inducer. If the agent does not adjust, toxicity (Grade 3+ events) occurs from supratherapeutic levels, or the drug is subtherapeutic (biomarker < 40).

**Rule 2: Steady-State Kinetics & Accumulation**
*What is hidden*: Compound Z has a 24-hour elimination half-life. In the SAD phase, a single dose largely clears after 3–5 days. In the MAD phase, daily dosing causes accumulation: concentrations rise over ~5 days before reaching steady state (~94% of steady state by day 5 = 5 half-lives). The agent receives raw concentration values but is not told about half-life or the accumulation principle.
*How discovered*: The agent calls administer_dose(200 mg) once in MAD phase, advances 1 day, draws a trough (e.g., ~8 mg/L). Advances another day without another dose? No — in MAD phase, doses are automatic daily. But the agent can draw PK samples each day. They will observe that Day 2 trough > Day 1 trough, Day 3 > Day 2, etc., plateauing around Day 5. The pattern reveals accumulation. The agent can also draw PK at various hours_post_dose (e.g., 2h, 6h, 12h, 24h) after a single dose in SAD phase to observe the exponential decay curve and estimate half-life.
*Consequence*: If the agent draws PK samples before steady state, the concentrations will be lower than steady-state levels. An agent that does not account for accumulation might increase the dose prematurely (thinking levels are too low), only to have levels overshoot into toxicity once steady state is reached. The safety_grade_max may jump days later as a "delayed" adverse event.

**Rule 3: Safety-Toxicity Threshold with Delayed Expression**
*What is hidden*: The safety_grade_max does not update instantly upon administration of a high dose. It updates only when advance_time is called after the dose has had time to reach Cmax and accumulate. Specifically: if Cmax exceeds 25 mg/L at any point, there is a 70% chance of a Grade 3+ event, but this event is "detected" only on the next advance_time call (or if a PK draw is taken at the peak time). The event may also compound over multiple days — sustained supratherapeutic levels increase event probability.
*How discovered*: The agent administers a high dose (400 mg), draws a 2h sample showing Cmax = 32 mg/L, then advances 1 day. The returned events list includes "Grade 3 adverse event: elevated liver enzymes" and safety_grade_max becomes 3. If the agent had lowered the dose immediately after seeing the high Cmax, the severity might have been mitigated. If the agent ignores the high level and continues dosing, the event worsens to Grade 4.
*Consequence*: The agent must proactively monitor both trough and peak concentrations, not just rely on the summary safety_grade. Detection of a Cmax near the toxic threshold should prompt immediate dose reduction before the adverse event manifests.

**Rule 4: Food-Effect Bioavailability Shift**
*What is hidden*: Administering Compound Z with a high-fat meal increases its bioavailability from 0.70 to 0.90 (a ~29% increase in total exposure) and delays Tmax from 2h to 4h. The Cmax increases by approximately 30%. The set_food_condition tool controls this but does not reveal the numerical impact.
*How discovered*: The agent administers the same dose twice — once fasted (set_food_condition('fasted')), once fed — and compares the PK profiles. In the fed condition, Cmax is ~30% higher and occurs later. AUC (area under the curve) comparison between fed and fasted states at the same dose reveals the bioavailability difference.
*Consequence*: If the agent establishes a safe dose in the fasted state but then switches to fed without reducing the dose, trough levels may drift upward into toxicity. Conversely, switching from fed to fasted could drop levels below therapeutic.

### 5.2 Constraints

**Constraint 1: Cumulative Call Budget (250 total)**
*What is hidden*: The agent has a hard limit of 250 tool calls per episode. Each administer_dose, draw_pk_sample, advance_time, add_concomitant, remove_concomitant, set_food_condition, inspect_drug, inspect_pk_data, view_trial_status, initiate_mad, and declare_rp2d call counts toward this limit.
*How discovered*: The view_trial_status and the return of every tool includes total_calls. When total_calls approaches 250, the agent knows time is running out.
*Consequence*: The agent cannot exhaustively test every combination. Each PK draw consumes a call. Each advance consumes a call. The agent must strategically decide when to sample vs. advance vs. dose — wasteful sampling (e.g., drawing from all 6 subjects separately rather than using the default "all") burns calls.

**Constraint 2: SAD → MAD Transition Gate**
*What is hidden*: The MAD phase cannot be initiated until at least 2 SAD dose levels have been completed (sad_doses_completed >= 2). Each SAD cohort requires at least one dose and a 3-day washout (via advance_time(3) after the dose). The agent cannot skip straight to MAD.
*How discovered*: Calling initiate_mad before completing 2 SAD cohorts returns a refusal message: "MAD phase requires at least 2 SAD cohorts completed. Currently completed: [N]." The agent then realizes they must go back and test more dose levels.
*Consequence*: The agent must explore at least 2 dose levels in SAD (e.g., 50 mg and 100 mg) and collect PK data from each before they can begin the multiple-dose regimen. This forces at least some exploration before the main experiment.

**Constraint 3: Washout Period in SAD Phase**
*What is hidden*: In SAD phase, after a dose is administered, the agent must advance at least 3 days (washout) before administering a dose to the next cohort. Attempting to dose a new cohort earlier will not increase sad_doses_completed — the environment returns a message "Insufficient washout period. Please advance time to allow drug clearance."
*How discovered*: The agent administers a dose, then immediately tries to administer a new dose level. The tool returns a refusal mentioning washout. The agent must advance_time(3) or more before dosing again.
*Consequence*: The agent cannot rapidly cycle through dose levels. Each SAD cohort costs at least 2 calls (administer_dose + advance_time) plus PK sampling calls. With 4 possible SAD levels and only 250 total calls, planning is essential.

**Constraint 4: Concomitant Drug Effect Onset/Offset Lag**
*What is hidden*: Inhibitors (clarithromycin, fluconazole) take 2 days to reach full effect after starting; inducers (rifampin) take 3–5 days. After discontinuation, inhibitor effect washes out over 3 days, inducer effect over 5 days. During these onset/offset periods, the clearance multiplier changes gradually (interpolating linearly from 1.0 to the full effect).
*How discovered*: The agent adds clarithromycin, administers a dose, draws a trough after 1 day — concentration is only slightly elevated. Draws again after 2 days — concentration is now ~5× higher. If they then remove clarithromycin and draw after 2 days, the concentration is still elevated (not yet washed out). The lag reveals that these are not instantaneous effects.
*Consequence*: If the agent adds an inhibitor and immediately draws a PK sample (Day 1), they might underestimate the interaction and draw a false conclusion that the interaction is weak. Only by waiting the full onset period does the full magnitude appear. This means dose adjustments based on early data may be insufficient.

## 6. Reference Data

### Drug Reference Table
| drug_id | name | drug_type | known_interactions |
|---|---|---|---|
| compound_z | Compound Z | investigational | "Primarily hepatically metabolized. Narrow therapeutic index. Caution with CYP3A4 modulators." |
| clarithromycin | Clarithromycin | inhibitor | "Strong CYP3A4 inhibitor. May significantly increase exposure of CYP3A4 substrates. Monitor levels and reduce dose." |
| rifampin | Rifampin | inducer | "Strong CYP3A4 inducer. May significantly decrease exposure of CYP3A4 substrates. Monitor levels and increase dose." |
| fluconazole | Fluconazole | inhibitor | "Moderate CYP3A4 inhibitor / strong CYP2C9 inhibitor. May increase exposure of CYP3A4 substrates." |

### Compound Z PK Parameters (hidden — internal simulation model)
| Parameter | Value | Source/Rationale |
|---|---|---|
| Half-life (t½) | 24 hours | Comparable to drugs like fluconazole (t½ ~30h) and amiodarone (long). Chosen so steady state takes ~5 days. |
| Volume of distribution (Vd) | 50 L | Approximates total body water (typical for moderately hydrophilic drugs). |
| Bioavailability (fasted) | 0.70 | Moderate oral absorption. |
| Bioavailability (fed) | 0.90 | High-fat meal increases absorption (consistent with many lipophilic drugs; source: FDA food-effect guidance). |
| Absorption rate (ka) | 1.0 h⁻¹ | Tmax ~2h fasted, ~4h fed. |
| Clearance (CL) | 1.44 L/h | Derived: CL = 0.693 × Vd / t½ = 0.693 × 50 / 24 = 1.44 L/h. |
| Therapeutic trough range | 10–20 mg/L | Modeled after narrow-therapeutic-index drugs like theophylline (10–20 mg/L), phenytoin (10–20 mg/L); source: NHS TDM guidelines, StatPearls. |
| Toxic Cmax threshold | >25 mg/L | Consistent with many NTI drugs where toxicity begins just above the therapeutic ceiling. |
| Subtherapeutic trough | <8 mg/L | Below 8 mg/L, biomarker efficacy drops significantly (<40 on 0–100 scale). |

### Concomitant Drug Interaction Magnitudes (hidden — internal)
| Drug | Interaction Type | CL Multiplier | AUC Change | Onset | Offset | Source |
|---|---|---|---|---|---|---|
| Clarithromycin | Strong CYP3A4 inhibition | 0.20 (CL ↓ 80%) | ~5.0× increase | 2 days | 3 days | FDA table: strong CYP3A inhibitors increase sensitive substrate AUC ≥5-fold; Quinney et al. 2008 (~8× oral midazolam AUC increase). |
| Rifampin | Strong CYP3A4 induction | 5.0 (CL ↑ 400%) | ~0.20× (80% decrease) | 3–5 days | 5 days | FDA table: strong CYP3A inducers decrease sensitive substrate AUC ≥80%; Gorski et al. 2003 (oral midazolam availability ↓ 88%). |
| Fluconazole | Moderate CYP3A4 inhibition | 0.40 (CL ↓ 60%) | ~2.5× increase | 2 days | 3 days | FDA table: moderate CYP3A inhibitors increase AUC 2–5 fold; fluconazole 200mg QD is a moderate CYP3A inhibitor. |

### SAD Dose Levels (agent-chosen, not fixed schedule)
The agent selects from: 10 mg, 25 mg, 50 mg, 100 mg, 200 mg, 400 mg. Expected trough concentrations at steady state (fasted, no interactions) for reference:
| Dose | Expected Ctrough (single dose, 24h) | Expected Ctrough (MAD steady state) | Status |
|---|---|---|---|
| 10 mg | ~0.7 mg/L | ~1.4 mg/L | Subtherapeutic |
| 25 mg | ~1.8 mg/L | ~3.5 mg/L | Subtherapeutic |
| 50 mg | ~3.5 mg/L | ~7.0 mg/L | Borderline (may be subtherapeutic at trough) |
| 100 mg | ~7.0 mg/L | ~14.0 mg/L | **Therapeutic** |
| 200 mg | ~14.0 mg/L | ~28.0 mg/L | **Toxic at steady state** (Cmax > 25) |
| 400 mg | ~28.0 mg/L | ~56.0 mg/L | Toxic |

### Therapeutic Biomarker Curve (hidden — internal)
Biomarker_mean = 5 + 95 × (Ctrough^1.5 / (Ctrough^1.5 + 12^1.5))
| Ctrough (mg/L) | Biomarker (0–100) | Interpretation |
|---|---|---|
| 0 | 5 | No effect |
| 5 | ~14 | Minimal |
| 8 | ~30 | Subtherapeutic |
| 10 | ~43 | Minimum therapeutic |
| 14 | ~62 | Good |
| 20 | ~80 | Maximum therapeutic |
| >25 | >88 | Toxic (safety_grade rises) |

### Safety Grade Mapping (returned via draw_pk_sample and view_trial_status)
| Grade | Description | Trigger |
|---|---|---|
| 0 | No adverse events | Ctrough < 20 mg/L and Cmax < 25 mg/L |
| 1 | Mild (headache, nausea) | Cmax 20–25 mg/L (20% chance per day) |
| 2 | Moderate (vomiting, dizziness) | Cmax > 25 mg/L (30% chance per day) |
| 3 | Severe (elevated liver enzymes, arrhythmia) | Cmax > 25 mg/L sustained (70% chance per day after onset) |
| 4 | Life-threatening (organ failure) | Grade 3 unaddressed for 3+ consecutive days |

### Subject Identifiers
['S01', 'S02', 'S03', 'S04', 'S05', 'S06']

### Trial Day Limits
- SAD washout: 3 days between cohorts
- SAD cohorts max: 4
- MAD days max: 7 (daily dosing)
- Total trial days max: 15
- Call limit: 250