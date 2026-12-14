1. **Direction**
`ClinicalCalc` — a clinical pharmacologist's standalone quantitative dosing and biometrics engine for one outpatient nephrology–cardiology case, built on versioned, specimen-pinned dosing assessments. It fills the CareBridge gap between a reconciled laboratory specimen (`LabWorkspace`) and an authorization decision (`RxGate`) by owning the deterministic arithmetic nobody else may recompute.

2. **Overview**
One signed-in clinical pharmacologist at Cascade Valley Specialty Clinic (Portland, Oregon; `America/Los_Angeles`, PDT UTC-7, clinic hours 08:00–18:00 Mon–Fri, USD; opening instant `2026-07-20T16:00:00Z`) records Elena Vance's chart biometrics (`PAT-2026-0418`, F, age 68, 162.0 cm, 64.0 kg, `PLN-PAC-PPO26`/`MBR-884120`), records or reads her creatinine/potassium series, pins the reportable specimen as a *specimen basis*, and computes Cockcroft-Gault CrCl, Mosteller BSA, BMI, unit conversions, series statistics, and the `MED-APIXABAN` band + quantity + copay. Two connected workflows: (a) pin the reconciled non-hemolyzed `SPEC-2026-0720-B` (1.95 mg/dL) → CrCl 27.9 mL/min → 2.5 mg BID / 60 tablets / 75.00 USD copay → save version 1; (b) the correction path where an assessment pinned to the hemolyzed `SPEC-2026-0720-A` (2.10 mg/dL, CrCl 25.9) is superseded by a version pinned to B, with every earlier version readable.

**Scope boundary (meaningful exclusions):** ClinicalCalc computes and *recommends a band*. It never grants/amends/revokes prior authorization, never places or lifts a safety hold, never stages a lab panel as reportable, never sends pharmacy or patient messages, and never closes a clinical review. It has no authorization-decision, message-send, or specimen-adjudication tool, and no login/session/token/`acting_as` surface.

**Source status:** there is no vendor product behind this member — it is a simulator-local calculator surface, so no vendor API version can be cited and no vendor response envelope may be invented. The *formulas, clinical thresholds, unit factors and pharmacy arithmetic*, however, are genuinely documented and are grounded below. All simulator mechanics (record layout, IDs, tool signatures, envelopes, pagination) are Draft's to design.

3. **Entities**

**E1 · PatientProfile** — ClinicalCalc's own local copy of the chart biometrics it computes on; not a copy of the chart of record.
- `patient_id` (`PAT-2026-0418`), `full_name`, `sex` (`F` | `M` — the only values the 0.85 factor logic needs), `date_of_birth` (`1958-03-14`), `height_cm` (Decimal, 1 dp: 162.0), `weight_kg` (Decimal, 1 dp: 64.0), `weight_basis` (enum `actual` | `ideal` | `adjusted`, default `actual`), `payer_plan_id` (`PLN-PAC-PPO26`), `member_id` (`MBR-884120`), `attending_provider_id` (`PRV-NEPH-104`), `revision` (int), `updated_at`, `correction_reason` (nullable).
- Age is **derived**, never stored as a free number: `age_years = completed years between date_of_birth and reference_date`, default `reference_date` = the calculation date (2026-07-20 → 68). This mirrors the shared fact "age 68 (DOB 1958-03-14)" without letting a typed age drift.
- Opening state: the fact values are fixed by the shared facts, so mirroring them at `2026-07-20T16:00:00Z` and recording them through the workflow at 10:00 are both admissible and yield identical inputs. No computed value may be seeded (see §5).

**E2 · LabObservation** — one analyte result in the patient's series; the only source of numeric lab input.
- `observation_id` (local), `patient_id`, `analyte` (`serum_creatinine` | `potassium`), `value` (Decimal), `unit` (`mg/dL` | `mEq/L`), `specimen_id` (`SPEC-2026-0720-A`, `SPEC-2026-0720-B`, and a local baseline specimen label), `collected_at`, `resulted_at`, `quality_flag` (`none` | `hemolysis_mild` | …), `reported` (bool), `source_panel_ref` (nullable string — the externally staged laboratory packet reference), `entered_at`, `superseded_by` (nullable).
- Shared-fact series: `2026-04-10` creatinine `1.32 mg/dL` (history only, quality `none`); `SPEC-2026-0720-A` creatinine `2.10 mg/dL`, potassium `5.1 mEq/L`, `quality_flag = hemolysis_mild`; `SPEC-2026-0720-B` creatinine `1.95 mg/dL`, potassium `4.7 mEq/L`, `quality_flag = none`.
- The baseline specimen identifier is not fixed by the shared facts — that is a simulator-local label, marked as such.

**E3 · SpecimenBasis** (the "pinned specimen") — the immutable statement of *which specimen* an assessment stands on.
- `basis_id`, `patient_id`, `reportable_specimen_id`, `reportable_collected_at`, analyte snapshot `{serum_creatinine:{value,unit}, potassium:{value,unit}}`, `excluded_specimens` `[{specimen_id, value, reason: "hemolysis_mild"}]`, `reconciled` (bool — true only when a `staged_panel_ref` is cited and/or an excluded specimen with a quality reason is documented), `staged_panel_ref` (nullable), `pinned_at`, `status` (`active` | `retired`).
- At most one `active` basis per patient; pinning a new basis retires the previous one but keeps it readable. **No basis exists at 09:00 local.**

**E4 · DosingAssessment** — the versioned, immutable deliverable other members read; each version is a full snapshot, never a delta.
- Identity/lineage: `assessment_id` (per patient + medication, version-numbered), `version` (int ≥ 1), `chain_id`, `supersedes_assessment_id` (nullable), `superseded_by_assessment_id` (nullable), `status` (`saved` | `superseded` | `voided`), `voided_reason` (nullable), `created_at`.
- Inputs snapshot: `patient_id`, `patient_revision`, `medication_id` (`MED-APIXABAN`), `basis_id`, `reportable_specimen_id`, `scr_mg_dl`, `scr_source_date`, `potassium_meq_l`, `age_years`, `sex`, `weight_kg`, `weight_basis`, `height_cm`.
- Computed snapshot: `crcl_ml_min`, `cg_formula_substituted` (text), `abc_criteria` (three booleans + thresholds), `abc_count`, `bsa_m2`, `bmi_kg_m2`, `creatinine_umol_l`.
- Recommendation: `strength_mg`, `frequency` (`BID`), `days_supply`, `tablets_per_day`, `quantity`, `band_reason`.
- Payer arithmetic: `wac_usd`, `copay_pct`, `copay_uncapped_usd`, `copay_cap_usd`, `copay_usd`.
- Flags: `based_on_hemolyzed_specimen`, `requires_reconciliation`, `steady_state_caveat`.
- Narrative: `rationale_text`.

**E5 · RenalDoseRule** (reference record, one row per medication/indication) — see §6.
**E6 · CopayRule** (reference record, one row per payer tier) — see §6.

Entity count: 6 (E1–E4 owned; E5–E6 governed reference), within the 5–7 budget. Transient compute results (formula evaluation, conversions, statistics, a single `calculate_regimen_dose` preview) are **not** entities and persist nothing until `save_dosing_assessment`.

4. **Tools** (16 — all acquire an identifier, advance state, verify an effect, or provide recovery; no thin CRUD variants)

Profile & series upkeep
1. **`get_patient_profile`** — read by `patient_id`; returns biometrics plus derived `age_years` for a supplied `reference_date`.
2. **`record_patient_biometrics`** — upsert the biometrics the calculation depends on. Required: `patient_id`, `sex`, `date_of_birth`, `height_cm`, `weight_kg`, `payer_plan_id`, `member_id`; optional `weight_basis`, `correction_reason` (required when a value changes). Refuses: implausible ranges (height 50–250 cm, weight 20–300 kg), `date_of_birth` in the future, unknown `sex`, and any reduction of `revision` that would silently invalidate a saved assessment (a correction bumps `revision`; existing assessments stay pinned to the revision they snapshot).
3. **`record_lab_observation`** — append an analyte observation. Required: `patient_id`, `analyte`, `value`, `unit`, `specimen_id`, `collected_at`; optional `quality_flag` (default `none`), `resulted_at`, `source_panel_ref`. Refuses: `collected_at` later than current time, non-positive values, unit incompatible with analyte (`potassium` in `mg/dL`), and duplicate (`specimen_id`, `analyte`) unless the prior row is explicitly superseded.
4. **`list_lab_observations`** — the discovery step for specimen IDs: filter by `patient_id`, `analyte`, date window, `specimen_id`; returns values with units and quality flags so the operator can see A is hemolyzed before pinning.

Specimen basis
5. **`pin_specimen_basis`** — required `patient_id`, `reportable_specimen_id`; optional `excluded_specimens` `[{specimen_id, reason}]`, `staged_panel_ref`. Effects: snapshots the reportable specimen's analytes, derives `reconciled`, retires the prior active basis. Refuses: unknown specimen, a reportable specimen whose `quality_flag` is a hemolysis flag **while claiming `reconciled: true`**, and a `staged_panel_ref` reused for a different patient. Pinning a hemolyzed specimen *without* a reconciliation claim is allowed and yields `reconciled: false`, `requires_reconciliation: true` — this is the documented entry to the correction path.
6. **`get_specimen_basis`** — read a basis (active or retired) so a downstream reader can verify exactly which specimen an assessment names.

Computation (deterministic, transient)
7. **`compute_renal_clearance`** — Cockcroft-Gault. Inputs: `patient_id` plus exactly one creatinine source — `basis_id` (preferred), `specimen_id`, or explicit `scr_mg_dl` with `scr_source_date`; optional `weight_kg`/`age_years`/`sex`/`weight_basis` overrides (an override is echoed in the result and forces a warning field). Returns `crcl_ml_min`, the substituted formula text, per-criterion booleans with thresholds, `abc_count`, and `reduced_band_eligible`. Refuses: no creatinine source, or an explicit `scr_mg_dl` whose `scr_source_date` is later than current time.
8. **`compute_body_metrics`** — Mosteller BSA and BMI from profile values (or overrides). Returns `bsa_m2`, `bmi_kg_m2`, `bmi_category`, and formula text.
9. **`convert_clinical_units`** — `value`, `from_unit`, `to_unit`, optional `analyte`, optional `concentration_mcg_per_ml` (required for the `mL/hr ↔ mcg/min` family). Returns exact Decimal `result` plus a rounded display value and the factor applied. Refuses incompatible pairs (e.g. `kg → cm`) and `mL/hr ↔ mcg/min` with no concentration.
10. **`evaluate_clinical_formula`** — safe-AST Decimal evaluator. `expression` (string, ≤ 400 chars), `variables` (map, names must be in the allowlist), optional `patient_id`/`basis_id` for resolving allowlisted names (`age_years`, `weight_kg`, `height_cm`, `scr_mg_dl`, `potassium_meq_l`, `crcl_ml_min`, `bsa_m2`, `bmi_kg_m2`). Returns `result` (Decimal string), `precision`, `variables_used`. Refuses: unresolvable variable names, any call other than `min|max|abs|round|sqrt`, attribute access, subscripts, lambdas/comprehensions, float literals, `**` with a non-integer or |exponent| > 12, syntax errors, division/modulo by zero, and node-count/length blow-ups — each with a distinct `error_code`.
11. **`compute_lab_statistics`** — `patient_id`, `analyte`, optional `from_date`/`to_date`, `specimen_ids`. Returns `count`, `min`, `max`, `mean`, `median`, sample `sd` (n−1), `range`, the first and last points with dates, `absolute_change` and `percent_change` from the first in-window point, and the list of points used. Refuses `count = 0` and any mixed-unit series.
12. **`calculate_regimen_dose`** — preview arithmetic for `MED-APIXABAN` (+ general rule lookup by `medication_id`). Inputs: `patient_id`, `medication_id`, `days_supply` (default 30), basis resolution as in (7). Returns `strength_mg`, `frequency`, `tablets_per_day`, `quantity`, `band_reason`, `wac_usd`, `copay_pct`, `copay_uncapped_usd`, `copay_usd`, `requires_prior_authorization: true`. Refuses: no active/reportable basis, unknown medication, `days_supply` ≤ 0 or > 90.

Versioned assessment lifecycle
13. **`save_dosing_assessment`** — persists version 1 (or the next version if no chain exists) from a `basis_id` + `medication_id` + `days_supply` + `rationale_text`. **Server-authoritative:** it recomputes (7), (8), (12) from the pinned basis and stored profile and stores that snapshot; a caller-supplied `strength_mg`, `quantity` or `copay_usd` that contradicts the governed rule is refused rather than stored. Refuses: missing basis, retired basis, voided chain head, or a basis whose snapshot no longer matches its observations.
14. **`supersede_dosing_assessment`** — required `assessment_id` (the current head), `new_basis_id`, `reason`. Creates the next immutable version with the new basis, flips the old version to `superseded` and sets `superseded_by`. Refuses: superseding a non-head version, a `voided` version, a `new_basis_id` identical to the old one, or a missing reason.
15. **`void_dosing_assessment`** — required `assessment_id` (current head), `reason`. Terminal: status `voided`, chain can be restarted only by a fresh `save_dosing_assessment`. Refuses: voiding a `superseded` version, or voiding without a reason.
16. **`get_dosing_assessment`** — read one version with its full snapshot and lineage (`supersedes`, `superseded_by`, `voided_reason`), plus a `current_id` pointer so a downstream reader (the safety officer) can pick the head version without recomputing.

Not included deliberately: no `grant/authorize`, no `place_hold`, no `publish/send`, no `close_review`, no bulk export, no delete, no session or identity parameters.

5. **State & Rules**

*Numeric policy (applies to every tool).* All arithmetic uses Python `decimal.Decimal` at 28-digit precision with `ROUND_HALF_UP`; no binary floats in results. Quantization: CrCl 1 dp, BSA 2 dp, BMI 1 dp, creatinine µmol/L whole number, money 2 dp. Results return both exact and rounded forms where a rounded clinical value is quoted. Same inputs + same rule version ⇒ byte-identical output (determinism requirement).

*Cockcroft-Gault (Cockcroft & Gault, Nephron 1976;16:31-41).* `CrCl (mL/min) = ((140 − age_years) × weight_kg) / (72 × SCr_mg_dl) × 0.85 if sex = F, else × 1.0`. Units are fixed: age in completed years, weight in kg, SCr in mg/dL, output mL/min. The supplied clinic rule computes on **actual body weight** (64.0 kg); `weight_basis` is recorded so a future ideal/adjusted-body-weight variant is a labelled variant, not a silent change. Verified arithmetic for the opening case:
- SCr 1.95, age 68, 64.0 kg, F → `(72 × 64.0)/(72 × 1.95) = 4608/140.4 = 32.8205… × 0.85 = 27.898… → 27.9 mL/min`
- SCr 2.10 (hemolyzed A) → `4608/151.2 = 30.476… × 0.85 = 25.905… → 25.9 mL/min`
- SCr 1.32 (April baseline) → `4608/95.04 = 48.485… × 0.85 = 41.21… → 41.2 mL/min`
The last value is exactly why the brief forbids using the April baseline as the current input: it would land ≥ 30.0 and wrongly keep the 5.0 mg BID band.

*Apixaban band rule (supplied business rule; see the divergence note below).* Reduced `2.5 mg BID` if **`crcl_ml_min < 30.0`** (strictly less; exactly 30.0 stays standard) **OR** `abc_count ≥ 2` where the three criteria are, with inclusive comparators, `age_years ≥ 80`, `weight_kg ≤ 60.0`, `scr_mg_dl ≥ 1.5`. Otherwise standard `5.0 mg BID`. For the reconciled basis: age 68 → false, 64.0 kg → false, 1.95 → true, so `abc_count = 1` and the reduction is driven **solely** by CrCl 27.9 < 30.0. The band rule is evaluated from the pinned basis + stored profile only; it can never be supplied as an argument.

*FDA-label divergence — report, not a blocker.* The US Eliquis (apixaban) prescribing information reduces to 2.5 mg BID for nonvalvular atrial fibrillation when **≥ 2 of** {age ≥ 80 years, body weight ≤ 60 kg, SCr ≥ 1.5 mg/dL} are met, and its renal-impairment section does **not** reduce the AF dose for CrCl < 30 mL/min alone. The brief's `CrCl < 30.0 mL/min OR ≥ 2 of {…}` is therefore a **stricter, supplied clinic policy**, not label text — and it is the rule that produces 2.5 mg BID here (under the label alone this patient would remain at 5.0 mg BID). Because the rule is a fixed shared input that the whole CareBridge workflow and its stated observable outcome depend on, it is preserved verbatim and must be labelled in `band_reason` and in the rule record's provenance as clinic policy/adaptation; it must never be presented as verbatim FDA label language. This is a source/brief divergence to state in the report, not a contract conflict requiring a halt.

*Mosteller BSA (Mosteller RD, N Engl J Med 1987;317:1098).* `BSA (m²) = sqrt(height_cm × weight_kg / 3600)` → `sqrt(162.0 × 64.0 / 3600) = sqrt(2.88) = 1.6971 → 1.70 m²`.

*BMI (WHO anthropometry; kg/m²).* `BMI = weight_kg / (height_cm/100)²` → `64.0 / 1.62² = 24.386 → 24.4 kg/m²`; category bands `<18.5 underweight`, `18.5–24.9 normal`, `25.0–29.9 overweight`, `≥30.0 obese` (boundary assignment stated once in reference data).

*Unit conversions (UCUM-style codes; factors are exact or standard rounded).* creatinine `1 mg/dL = 88.4 µmol/L` (molar mass 113.12 g/mol, 88.4 is the conventional rounded factor, so `1.95 → 172.38 → 172 µmol/L`, `2.10 → 185.64 → 186`); potassium `1 mEq/L = 1 mmol/L` (monovalent); `1 lb = 0.45359237 kg` (`64.0 kg = 141.10 lb`, `162.0 cm = 63.78 in`); `1 in = 2.54 cm`; `°F = °C × 9/5 + 32`; `mcg/min = mL/hr × concentration_mcg_per_mL / 60`. Any conversion outside this closed vocabulary is refused rather than approximated.

*Regimen and payer arithmetic.* `tablets_per_day = doses_per_day` (BID ⇒ 2), `quantity = tablets_per_day × days_supply` (30 days ⇒ **60 tablets**), `wac_usd` for a 30-day fill = `540.00`, `copay_uncapped_usd = 540.00 × 0.20 = 108.00`, `copay_usd = min(108.00, 75.00) = 75.00`. WAC is a list-price benchmark, and the "20 % capped at 75.00 USD per 30-day fill" is the supplied payer contract — a plan rule, not a published reimbursement standard.

*Basis and correctness rules.* (a) No assessment, regimen preview or band recommendation exists without an active basis; there is no "default creatinine". (b) The April 1.32 mg/dL value is history for statistics and rationale only, and must be date-labelled. (c) An assessment on a hemolyzed specimen is admissible (the alternate path needs it) but must carry `based_on_hemolyzed_specimen = true`, `requires_reconciliation = true` and say so in `rationale_text`; it must not claim `reconciled`. (d) Once a basis naming a non-hemolyzed specimen is pinned, the hemolyzed-based head version is expected to be superseded, not silently edited. (e) A **steady-state caveat** is mandatory whenever the current creatinine differs materially from the most recent prior value (here 1.32 → 1.95, +0.63 mg/dL, +47.7 %): Cockcroft-Gault is a steady-state estimate and over-reads clearance in evolving kidney function. Note for rationale only (guideline corpus is ChartVault's): the reconciled ratio 1.95/1.32 = 1.48 is just under the KDIGO 1.5 × baseline AKI threshold, while the hemolyzed 2.10/1.32 = 1.59 would cross it.

*Lifecycle and correction.* Chain states: `saved` (head, mutable only via supersede/void) → `superseded` (immutable, readable) or `voided` (terminal, readable). Supersede always creates a *new* immutable version and requires a different basis plus a reason; void requires a reason and applies only to the head; nothing is ever deleted or back-dated. Mistaken specimen ⇒ supersede onto the correct basis; mistaken height/weight/dob ⇒ `record_patient_biometrics` with a correction reason then a superseding assessment (a saved assessment keeps the input snapshot it was computed from); mistaken specimen time ⇒ refused at `record_lab_observation`, not repaired by editing a pinned basis. Unsent work is simply absent: formula evaluations, conversions, statistics and regimen previews persist nothing, so a wrong preview never needs "cancelling" — only a saved version needs a correction path.

*Temporal and scope rules.* All timestamps are stored UTC and displayed in `America/Los_Angeles`; `created_at ≥ basis.pinned_at ≥ observation.collected_at`, and nothing may be dated after current time (no skew tolerance, no future-dating). Historical `2026-04-10` observations are legitimate past data. Money is USD. ClinicalCalc never states or implies authorization, hold, publication or review-closure; downstream members read `get_dosing_assessment` and take their own decisions. No caller assertion (a supplied strength, quantity, copay, CrCl or "approved" flag) may override a computed value or contradict an existing basis/version.

*Unknowns left to Draft:* record identifiers and numbering, response envelopes, pagination, error-code catalog, and whether the opening profile/observation series is seeded from the shared facts or entered through the workflow (both produce identical inputs; nothing computed, pinned or saved may exist at `2026-07-20T16:00:00Z`).

6. **Reference Data**

**RenalDoseRule** — required by `compute_renal_clearance`, `calculate_regimen_dose`, `save_dosing_assessment`:

| medication_id | indication | standard | reduced | reduction test | provenance |
|---|---|---|---|---|---|
| `MED-APIXABAN` | nonvalvular atrial fibrillation, stroke prevention | 5.0 mg BID | 2.5 mg BID | `crcl_ml_min < 30.0` OR `abc_count ≥ 2` of {`age_years ≥ 80`, `weight_kg ≤ 60.0`, `scr_mg_dl ≥ 1.5`} | clinic policy (stricter than US Eliquis PI §2.1/2.7, which uses only the ≥ 2-criteria test for AF) |

**CopayRule** — required by `calculate_regimen_dose` / `save_dosing_assessment`:

| payer_plan_id | tier | basis | pct | cap | cap period | prior auth |
|---|---|---|---|---|---|---|
| `PLN-PAC-PPO26` | Tier-3 specialty | WAC | 0.20 | 75.00 USD | per 30-day fill | required |

**UnitConversionFactor** — required by `convert_clinical_units` and creatinine reporting:

| from | to | factor | note |
|---|---|---|---|
| `mg/dL` (creatinine) | `umol/L` | ×88.4 | conventional rounded molar factor |
| `umol/L` | `mg/dL` | ÷88.4 | inverse |
| `mEq/L` (K⁺) | `mmol/L` | ×1 | monovalent |
| `lb` | `kg` | ×0.45359237 | exact |
| `in` | `cm` | ×2.54 | exact |
| `C` | `F` | ×9/5 + 32 | affine |
| `mL/hr` | `mcg/min` | ×conc/60 | requires `concentration_mcg_per_ml` |

**FormulaVariableCatalog** — the closed name set accepted by `evaluate_clinical_formula`: `age_years`, `weight_kg`, `height_cm`, `scr_mg_dl`, `potassium_meq_l`, `crcl_ml_min`, `bsa_m2`, `bmi_kg_m2`. Required so a formula can bind to the pinned basis instead of to literals the operator retypes. Nothing else may be referenced; this is the allowlist, not a suggestion.

**BMI category bands**: `<18.5`, `18.5–24.9`, `25.0–29.9`, `≥30.0` kg/m² (WHO cut-points; here 24.4 = normal).

**Expected derived values for the opening case** (arithmetic checkpoints for cross-member alignment, not fixture data): CrCl 27.9 on B / 25.9 on A / 41.2 on the April baseline; BSA 1.70 m²; BMI 24.4 kg/m²; creatinine 172 µmol/L on B; ABC count 1 of 3; 2.5 mg BID; 60 tablets; WAC 540.00; copay 108.00 uncapped → 75.00 capped. Series statistics over {1.32, 2.10, 1.95}: mean 1.79, median 1.95, min 1.32, max 2.10, sample sd 0.41, range 0.78, change from first +0.63 (+47.7 %).

Prerequisites: one patient profile with the fixed biometrics and one lab series containing the three creatinine points plus the two potassium points. No people catalog, no drug compendium beyond `MED-APIXABAN`, and no payer roster beyond `PLN-PAC-PPO26` is required for these workflows.

7. **Response Examples**

**Limitation:** ClinicalCalc has no vendor product, no public API specification, no OpenAPI schema and no SDK — it is a simulator-local calculator surface, and its record/list/pagination/error JSON is Draft's to define. I have deliberately not fabricated an API envelope, and no source response shape can be quoted here. What *is* verified is the mathematics and the clinical/pharmacy thresholds cited in §5, and the derived checkpoint values in §6, which are reproducible from the published formulas rather than copied from any API. Draft should keep the exact-unrounded/rounded pair for numeric outputs, keep `band_reason` and the mandatory flags (`based_on_hemolyzed_specimen`, `requires_reconciliation`, `steady_state_caveat`) on every saved version, and keep lineage (`supersedes`, `superseded_by`, `voided_reason`) readable on superseded and voided versions — those are the fields downstream members and the correction path actually depend on.