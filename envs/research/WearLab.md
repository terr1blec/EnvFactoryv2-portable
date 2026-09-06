# 1. Direction

**WearLab** — a cosmetics wear-testing laboratory that simulates a structured clinical wear-test protocol (timed checkpoint capture, tissue transfer documentation, CIELAB color/oxidation analysis, longitudinal panelist data collection) for lipstick and liquid foundation, ending in a COLIPA-style product review report. It fills the gap of an *objective, instrument-driven cosmetics testing* environment: the existing beauty-domain environments are business-side (GlowDesk salon management) or chemistry-side (LabBench, ReagentForge); none simulate human-subject clinical wear testing with colorimetry, transfer quantification, and claim substantiation.

# 2. Overview

The agent is the study coordinator at an independent cosmetic testing laboratory. The lab runs **12-hour wear studies** on color cosmetics (lipsticks, liquid foundations) across a cohort of human panelists. Each study follows a timed protocol with **checkpoints at T0, T2, T4, T6, T8, T10, T12 hours** (Lipseek 12-hour lipstick challenge logs checkpoints at hours 2, 4, 6, 8, 10, 12; T0 is the post-application baseline). At each checkpoint the coordinator must:

1. **Timed checkpoint capture** — standardized facial photography in standard and cross-polarized light (VISIA-CR2 practice: center/left/right views, standard light 1&2 + cross-polarized, JCAD 2021);
2. **Tissue transfer documentation** — a tissue/blot press test, quantified by tissue weight gain (mg) plus image-analysis of transfer area and transfer ΔE (SCC Vol 51 No 5 p.58: "Amount transferred was calculated through weight gain of the tissue. Visual assessments and Image Analysis were used"; the kiss test / blot test in transfer-proof lipstick methodology);
3. **Color/oxidation analysis** — spectrophotometer readings in CIE L\*a\*b\* (D65, 2° observer; CM-700d class instrument), computing ΔE vs baseline, ΔL\*/Δa\*/Δb\*, chroma/hue, ITA°, and darkening/oxidation metrics (foundation darkening measured by ΔE and ΔITA° per Chen et al., Skin Res Technol 2023; JND ≈ 2.3);
4. **Longitudinal data collection** — panelist VAS diaries (0–100) and expert anchored grading (0–9) at each checkpoint, aggregated across panelists.

Core resources: **Study → Panelist → Checkpoint → ColorMeasurement / TransferTest / ImageCapture / DiaryEntry / ExpertGrade**, supported by **Product** (hidden true wear parameters), **Instrument** (spectrophotometer/camera/balance with hidden drift), and **TissueLot** (hidden absorbency variability). The agent must discover hidden wear mechanics — oxidation-vs-fading confounding, destructive transfer sampling, sebum dependence, instrument drift, tissue-lot variation, activity (meal/drink) effects — and finally `generate_report` a COLIPA-structured report and `submit_review` a product verdict whose claims are scored against hidden truth.

# 3. Entities

> Every field below traces to a real source. Hidden fields are marked **(hidden)** — never returned in full precision; the environment returns qualitative bands/symptoms instead.

### Study
Purpose: a wear-test protocol instance binding one product to a panelist cohort and a checkpoint schedule.
- `study_id` (string) — e.g. `study_ws_001`.
- `product_id` (string) — the tested product.
- `panelist_ids` (list[string]) — enrolled cohort (2–8; ≥4 needed for report statistics, COLIPA IV.1.5).
- `wear_day` (integer, default 1) — repeat-cycle index for test–retest longitudinal data; `1` is the primary cycle, `2` an optional verification repeat (real CROs replicate wear tests for reliability).
- `checkpoint_schedule` (list[string]) — `["T0","T2","T4","T6","T8","T10","T12"]` (Lipseek checkpoint log: 2, 4, 6, 8, 10, 12; T0 added as baseline per Chen et al. "baseline (T0, immediately after sample preparation)").
- `current_checkpoint` (string) — the active checkpoint label.
- `status` (string) — `draft → active → data_collection → analysis → report_ready → submitted` (COLIPA test lifecycle: identification → schedule → methodology → results → conclusion).
- `activity_defaults` (dict) — default meal/drink events per checkpoint (e.g., lunch between T4–T6, dinner between T8–T10), matching real wear-test protocols that include "two hot beverages, a lunch involving a bread roll, an afternoon snack, and a dinner with moderately oily food" (Lipseek).
- `hypotheses` (list[string]) — free-text notes from `record_hypothesis`; never interpreted.

### Product
Purpose: the tested color cosmetic. Each product carries a hidden **true wear profile** that drives all measurements; the agent never sees these numbers directly.
- `product_id` (string) — e.g. `prod_lip_03`.
- `name` (string) — display name.
- `category` (string) — `lipstick` or `foundation`.
- `shade` (string) — shade name (e.g., `Velvet Crimson`).
- `finish` (string, lipstick) — `matte`, `satin`, `glossy` (finish drives transfer propensity; glossy lipsticks "can easily transfer to glasses, clothes, or skin", Girlactik).
- `formula_type` (string, foundation) — `liquid`, `cushion`, `powder` (liquid foundations are the core of oxidation testing; powder foundation darkening is formula-dependent, Chen et al.).
- `reference_lab` (dict) — L\*a\*b\* of the applied shade at T0 on a standard opacity chart (real anchor values from Chen et al. Table 2 for a commercial foundation: L\*=80.95, a\*=11.59, b\*=20.63; lipstick shade values in the range of PMC10693985 within-group ΔE 3.25–4.89).
- `true_fade_rate` **(hidden)** (float) — fractional pigment loss per hour from sebum/abrasion baseline (0.002–0.02 h⁻¹).
- `true_oxidation_max` **(hidden)** (float) — asymptotic ΔE from oxidation/darkening (real 120-min ΔE of 36 commercial foundations ranged ≈1 to ≈8; Chen et al.).
- `true_oxidation_tau` **(hidden)** (float) — first-order time constant; darkening is fastest in the first 2 h (Chen et al. report ΔE at 5, 10, 60, 120 min; Yan et al. define Dt and TΔE).
- `true_transfer_propensity` **(hidden)** (float) — fraction of remaining pigment removed per standard tissue press (0.05–0.30).
- `true_film_strength` **(hidden)** (float) — 0–1 resistance to cracking/feathering after meals (low → coverage drops sharply after oily meals; "greasy foods can break down the pigments and polymers", Girlactik).

### Panelist
Purpose: a human volunteer with skin-type factors that modulate wear.
- `panelist_id` (string) — e.g. `pnl_01`.
- `name` (string).
- `fitzpatrick` (string) — phototype I–VI (Fitzpatrick 1975; EyeWiki).
- `ita_band` (string) — visible band from ITA°: `very_light`, `light`, `intermediate`, `tan`, `brown`, `dark` (Chardon et al. 1991 classification; objective ITA categories are used as an adjunct to Fitzpatrick because FST is subjective, Osto et al. 2022).
- `baseline_lab` (dict) — bare-skin L\*a\*b\* at the test site (cheek for foundation, lower lip for lipstick) measured before application; skin is measured in CIELAB with chroma and hue reported (Weatherall & Coombs 1992; PMC10410235 lip color: L\*, C\*, h).
- `sebum_level` **(hidden)** (integer 0–3) — oily skin accelerates fading/sliding and foundation darkening ("sebum, sweat, and light would all affect the darkening", Huang et al. 2021).
- `lip_moisture` **(hidden)** (integer 0–3) — dry lips cause patchy lipstick fading ("the tester who skipped exfoliation showed patchy fading at hour three", Lipseek).
- `status` (string) — `enrolled`, `active`, `withdrawn` (withdrawal removes the panelist's incomplete data from the report; real studies record withdrawals).
- `diary_honesty` **(hidden)** (float 0.7–1.0) — self-assessment reliability multiplier (VAS is subjective; Weigl et al. 2020).

### Checkpoint
Purpose: a timed protocol step in the 12-hour wear cycle.
- `checkpoint_id` (string) — e.g. `cp_ws001_T4`.
- `study_id`, `wear_day`, `panelist_id` (strings).
- `label` (string) — `T0`,`T2`,`T4`,`T6`,`T8`,`T10`,`T12`; offset hours = 0,2,4,6,8,10,12 (Lipseek).
- `status` (string) — `scheduled → current → captured → analyzed` (capture requires the checkpoint's image + optional color/transfer; analyzed requires `analyze_checkpoint`).
- `elapsed_h` (float) — hours since application at this checkpoint.
- `activity_events` (list[dict]) — events (meal/drink) that occurred before this checkpoint; each event applies mechanical removal and oxidation acceleration.
- `captures` (dict) — flags for `image`, `color`, `transfer`, `diary`, `expert` completed at this checkpoint.

### ColorMeasurement
Purpose: a single CIELAB instrument reading.
- `measurement_id` (string).
- `checkpoint_id`, `panelist_id`, `site` (string — `cheek_left`, `cheek_right`, `forehead`, `lower_lip`, `upper_lip`; real protocols measure ≥3 of forehead/cheeks/jaw, Weatherall & Coombs 1992; lip color measured on upper/inferior lips, PMC10410235).
- `lab` (dict) — L\*, a\*, b\* values; measured with illuminant D65, 2° observer, specular component excluded for skin/makeup surface (instrument-configurable SCI/SCE per CM-700d; Chen et al. used D65/2°).
- `mode` (string) — `SCI` or `SCE` (specular component included/excluded; CM-700d "easily switches between SCE and SCI measurement modes").
- `instrument_id` (string).
- `valid` (boolean) — false if instrument calibration overdue at capture time (calibration drift corrupts readings; CM-700d repeatability ΔE\*ab ≤ 0.04 with proper calibration).
- `n_repeats` (integer, default 3) — real protocols take 3 measurements per site and average (Chen et al.: "Three measurements were happened for each sample, and their average value was calculated").

### TransferTest
Purpose: documented tissue/blot transfer at a checkpoint (the "kiss test"/tissue press), quantified three ways.
- `transfer_id` (string).
- `checkpoint_id`, `panelist_id`.
- `tissue_lot_id` (string) — tissue batch used (lot absorbency varies; real studies note substrate effect).
- `pressure_g` (float, default 500) — press force (grams); "pressure of removal" is a known transfer-test variable (SCC Vol 51).
- `duration_s` (float, default 5) — press duration.
- `weight_before_mg`, `weight_after_mg` (floats) — tissue weight gain = transferred pigment mass (SCC Vol 51: "Amount transferred was again calculated through weight gain of the tissue").
- `transfer_area_pct` (float) — % of the pressed area covered by transferred pigment, from image analysis of the tissue (SCC Vol 51: "Image Analysis was used"; darker shades make transferred pigment easier to observe — color of product is a variable).
- `transfer_delta_e` (float) — ΔE between the transferred stain color (measured on the tissue) and the product's reference_lab (color difference on CIELAB; within-group lipstick ΔE measured 3.25–4.89, PMC10693985).
- `visual_grade` (string) — qualitative: `none`, `faint`, `moderate`, `heavy` (visual assessment used alongside image analysis, SCC Vol 51).

### ImageCapture
Purpose: standardized checkpoint photography.
- `image_id` (string).
- `checkpoint_id`, `panelist_id`.
- `light_mode` (string) — `standard` or `cross_polarized` (cross-polarized eliminates specular reflections and visualizes subsurface/coverage; parallel vs cross-polarized are standard clinical photography modes, Hanlon 2018; VISIA-CR2 captures standard + cross-polarized sets).
- `view` (string) — `center`, `left`, `right` (VISIA-CR2 protocol captures right/left/center views, JCAD 2021).
- `quality` (string) — `good`, `degraded` (lighting drift if the camera rig was not verified; standardized photography requires identical depth of field, exposure, perspective, point of view, AJOPS).
- `analysis` (dict, optional) — coverage/evenness metrics from image analysis when used (image analysis of skin color in CIELAB is established, Weatherall & Coombs; intra/inter-rater reliability studies PMC3778111).

### DiaryEntry
Purpose: panelist self-assessment (subjective questionnaires complement clinical data, VCS).
- `entry_id` (string).
- `checkpoint_id`, `panelist_id`.
- `vas` (dict) — items on a 0–100 visual analogue scale (VAS: "a continuous line, typically 100 mm long, anchored by two opposite descriptors", Clinchamps 2026): `comfort`, `color_intensity`, `shine`, `dryness` (higher = more), `overall_liking`.
- `activity_log` (list[string]) — self-reported events (ate, drank hot beverage, exercised, touched face).
- `honesty_weighted` **(hidden)** (float) — the stored score is the panelist's true perception × diary_honesty + noise.

### ExpertGrade
Purpose: blinded expert scoring on an anchored 0–9 scale.
- `grade_id` (string).
- `checkpoint_id`, `panelist_id`, `expert_id`.
- `wear_score` (integer 0–9) — anchored scale, e.g. 0 = complete product loss, 9 = full intensity (VCS: "scales range from 0-4 points or 0-9 points, with defined specific intervals and descriptors for each individual value").
- `evenness` (integer 0–9), `coverage` (integer 0–9), `cracking` (integer 0–9, higher = worse), `transfer_visible` (integer 0–9).
- `expert_strictness` **(hidden)** (float 0.8–1.2) — multiplier (inter-rater variability is documented; STRESS index used to quantify observer variability, PMC10693985).

### Instrument
Purpose: lab devices with drift/calibration mechanics.
- `instrument_id` (string) — e.g. `spec_01`, `cam_01`, `bal_01`.
- `type` (string) — `spectrophotometer`, `camera_rig`, `precision_balance`.
- `specs` (dict, spectrophotometer) — real device config: spectral range 400–700 nm, interval 10 nm, geometry diffuse/0°, apertures 8 mm and 3 mm, illuminants D65/A/C/…, observers 2°/10°, repeatability ΔE\*ab ≤ 0.04 (Konica Minolta CM-700d).
- `calibration_due_h` (float) — hours until calibration expires; resets on `calibrate_instrument`.
- `drift` **(hidden)** (float) — growing offset applied to readings after calibration expiry; hidden magnitude per instrument type.
- `status` (string) — `operational`, `needs_calibration`.

### TissueLot
Purpose: consumable tissue stock for transfer tests with lot variability.
- `tissue_lot_id` (string) — e.g. `lot_A2`.
- `stock` (integer) — remaining tissue sheets; depletes per transfer test.
- `absorbency` **(hidden)** (float 0.9–1.1) — multiplies measured weight gain and area % (substrate/paper variability is a real transfer-test variable; 100 gsm paper used in forensic transfer studies).
- `note` (string) — manufacturer lot label.

### Report
Purpose: the COLIPA-structured product review artifact.
- `report_id` (string).
- `study_id` (string).
- `sections` (dict) — keyed by COLIPA test-report items (COLIPA Guidelines 2008): `identification` (IV.1.1), `objective` (IV.1.2), `test_schedule` (IV.1.3), `methodology` (IV.1.4), `statistics` (IV.1.5), `results` (IV.1.6), `discussion` (IV.1.7), `conclusion` (IV.1.8), `signatures` (IV.1.9), `summary` (IV.1.10).
- `endpoints` (dict) — computed claim metrics: `color_retention_8h_pct` (mean ± SD across panelists), `transfer_resistance_grade` (0–9 from aggregated transfer data), `oxidation_stability_grade` (0–9 from aggregated ΔE/ΔITA° data).
- `data_completeness` (float 0–1) — fraction of required captures present.
- `valid` (boolean) — true if completeness ≥ 0.75, statistics present, and no invalid (uncalibrated) measurements were used.
- `status` (string) — `draft → complete → submitted`.

# 4. Tools

All tools are snake_case. Where a failure occurs, state is unchanged unless noted.

### view_dashboard
Returns study status, current checkpoint, elapsed hours, per-checkpoint capture flags, instrument calibration-due warnings, tissue stock, and cohort completion. No failure.
Parameters: none.

### create_study
Creates a `Study` in `draft` with the given product, panelists, and schedule. Refused if fewer than 2 panelists or if product/panelists don't exist. Returns the study.
Parameters: `product_id` (string), `panelist_ids` (list[string]), `wear_day` (int, default 1), `checkpoint_schedule` (list[string], default `["T0","T2","T4","T6","T8","T10","T12"]`).

### enroll_panelist
Registers a panelist with Fitzpatrick phototype and measured baseline L\*a\*b\* at the test site (bare skin after 30-min acclimation, per Chen et al. forearm protocol). Computes ITA° from the entered L\*/b\* and returns the ITA band. Refused on duplicate.
Parameters: `panelist_id`, `site` (string), `lab` (dict {L,a,b}).

### view_panelist
Returns panelist profile: Fitzpatrick type, ITA band, baseline lab, status, and qualitative skin notes ("sebum visible on blotting paper" band etc.). Never returns numeric sebum/moisture.
Parameters: `panelist_id`.

### apply_product
T0 application: applies product to the test site at the protocol dosage — **2 mg/cm² over a 4×4 cm area for foundation** (Chen et al.: "Products were applied onto the inner area of forearm skin at the size of 4 × 4 cm2 with the dosage of 2 mg/cm2"); lipstick applied per lipstick protocol (thin even layers; blot-and-set, Girlactik). Establishes the T0 baseline `ColorMeasurement` (mean of 3 readings). Required before any later checkpoint. Returns the T0 baseline lab.
Parameters: `study_id`, `panelist_id`, `site`, `layers` (int, default 1, lipstick only).

### advance_time
Advances the study to the next checkpoint. **Applies wear dynamics for the elapsed hours**: oxidation proceeds continuously (first-order toward `true_oxidation_max`; most darkening in the first 2 h, Chen et al.), fading proceeds from sebum and scheduled activity events (fade_rate × elapsed × (1 + 0.5×sebum)). Returns a TimeReport with per-panelist qualitative change bands (e.g., "L* trending lower — darkening", "chroma dropping — pigment loss"). Refused if current checkpoint's required image capture is missing unless the agent confirms a skip (skips reduce completeness).
Parameters: `study_id`.

### schedule_activity
Declares a meal/drink/contact event at the current checkpoint (real wear tests include "two hot beverages, lunch, snack, dinner with oily food", Lipseek). Each event applies mechanical pigment removal (multiplies fade for the event; oily meals strongly reduce lipstick wear, Girlactik) and accelerates oxidation slightly. Default protocol events occur automatically if not overridden. Returns confirmation with a qualitative wear note.
Parameters: `study_id`, `event` (string: `hot_beverage`, `meal_dry`, `meal_oily`, `snack`, `exercise`, `face_touch`), `at_checkpoint` (string).

### capture_image
Standardized photography at the current checkpoint. Requires camera rig verification: if `calibrate_instrument(cam_01)` hasn't been run recently, the image is flagged `degraded` (lighting drift; standardized photography demands identical exposure/lighting across sessions, AJOPS). Options: light mode (standard/cross-polarized), view (center/left/right). Cross-polarized images enable coverage analysis; standard images enable color analysis. Returns the ImageCapture record.
Parameters: `study_id`, `panelist_id`, `light_mode` (default `standard`), `view` (default `center`), `verify_rig` (bool, default false).

### measure_color
Spectrophotometer reading at a site (mean of 3 readings, D65/2°, mode SCI/SCE). If the instrument's calibration is overdue, the reading is flagged `valid: false` and carries hidden drift offset (repeatability spec ΔE\*ab ≤ 0.04 only holds when calibrated, CM-700d). Returns L\*, a\*, b\*, mode, validity, and a calibration warning if applicable.
Parameters: `study_id`, `panelist_id`, `site`, `mode` (default `SCE`), `instrument_id` (default `spec_01`).

### run_transfer_test
Performs the tissue press at the current checkpoint: presses a tissue sheet at given pressure/duration, weighs it before/after, photographs the tissue for image analysis, and measures the stain color. Returns weight gain (mg), transfer area %, transfer ΔE vs product reference, visual grade, and the tissue lot used. **Destructive**: removes pigment from the site (fraction = remaining_pigment × true_transfer_propensity × pressure_factor), which raises later L\* and lowers C\*. Refused if tissue stock is 0.
Parameters: `study_id`, `panelist_id`, `pressure_g` (default 500), `duration_s` (default 5), `tissue_lot_id` (default best-stocked lot).

### collect_diary
Collects the panelist's VAS self-assessment (0–100 items: comfort, color_intensity, shine, dryness, overall_liking) plus activity log. Stored score = true perception × diary_honesty + noise (VAS subjectivity, Weigl et al. 2020; VCS adds subjective questionnaires to clinical studies). Returns the raw entry.
Parameters: `study_id`, `panelist_id`.

### expert_grade
Blinded expert grades the panelist's site on anchored 0–9 scales (wear_score, evenness, coverage, cracking, transfer_visible) using the checkpoint image. Grade = anchored score × expert_strictness (inter-rater variability is quantified with STRESS in real studies, PMC10693985). Requires at least one captured image at this checkpoint.
Parameters: `study_id`, `panelist_id`, `expert_id`.

### calibrate_instrument
Performs calibration: spectrophotometer against the white calibration tile (CM-700d white-plate calibration), camera rig against a color chart with fixed white balance (fixed WB and color-temperature-conversion filters improve color accuracy, PubMed 20923467), balance against calibration weights. Resets `calibration_due_h` and hidden drift. Consumes a small per-calibration cost (protocol budget). Returns the new calibration-due horizon.
Parameters: `instrument_id`.

### order_tissue
Orders tissue sheets; the arriving lot is drawn from a distribution of hidden absorbency (0.9–1.1). Returns the assigned lot id and its visible label only — absorbency is never shown. Using a high-absorbency lot inflates transfer weight/area (paper variability, SCC Vol 51).
Parameters: `study_id`, `quantity` (int, default 20).

### analyze_checkpoint
Computes derived metrics vs the panelist's T0 baseline: ΔE\*ab (CIE76), ΔL\*, Δa\*, Δb\*, ΔC\*, ΔH\* (CIE94/CIEDE2000 also available), ITA° change (ΔITA°), chroma retention % = (C\*_t / C\*_0) × 100, and time-to-JND (TΔE: first checkpoint where ΔE ≥ 2.3, per Yan et al. TΔE "time until a critical discoloration"). Requires ≥1 valid color measurement at this checkpoint. Returns the derived metrics with qualitative interpretation ("darkening dominant", "fading dominant", "mixed").
Parameters: `study_id`, `panelist_id`, `formula` (default `cie76`, options `cie76`,`cie94`,`ciede2000`).

### view_series
Returns the longitudinal table for a panelist (or cohort mean): per checkpoint, L\*a\*b\*, ΔE, retention %, transfer area %, diary VAS, expert grades. This is the primary discovery tool for building the wear model.
Parameters: `study_id`, `panelist_id` (optional; without it returns cohort mean table).

### record_hypothesis
Appends free-text notes to the study log; never interpreted. Parameters: `study_id`, `text`.

### generate_report
Assembles the COLIPA-structured report (IV.1.1–IV.1.10) from collected data: identification, objective, test schedule, methodology (instrument config, dosage, sites), statistics (mean ± SD across panelists), results (endpoint tables), discussion, conclusion, signatures, summary (COLIPA 2008). Computes the three claim endpoints: `color_retention_8h_pct`, `transfer_resistance_grade`, `oxidation_stability_grade`. Refused if completeness < 0.75 or any invalid measurements are included. Returns the Report with `valid` flag and a list of any missing sections.
Parameters: `study_id`.

### submit_review
Final evaluation. Compares the report's claim endpoints against the product's hidden true parameters and scores accuracy:
- wear claim: |reported color retention at T8 − hidden true retention| ≤ 5 percentage points;
- transfer claim: reported transfer resistance grade within ±1 grade of hidden truth;
- oxidation claim: reported oxidation stability grade within ±1 grade of hidden truth;
- report completeness ≥ 0.75 and all included measurements valid.
Returns the scorecard: per-dimension accuracy, overall verdict (the product review rating: `excellent`, `good`, `fair`, `poor`), and success boolean.
Parameters: `study_id`.

# 5. State & Rules

### Study lifecycle
`draft` (create_study) → `active` (apply_product at T0) → `data_collection` (advance_time through checkpoints) → `analysis` (after final checkpoint analyzed) → `report_ready` (generate_report valid) → `submitted` (submit_review). Tools that mutate measurements are refused outside `data_collection`.

### Checkpoint state machine
`scheduled → current → captured → analyzed`. `advance_time` moves only to the next checkpoint and only after the current checkpoint's mandatory `capture_image` is done (or a confirmed skip that lowers completeness). All 7 labels T0–T12 must be visited in order; skipping more than 2 checkpoints per panelist blocks report generation.

### Wear dynamics (hidden, discovered through probing)
- **Oxidation/darkening** is time-driven and first-order: ΔE(t) ≈ true_oxidation_max × (1 − e^(−t/τ)); ≥70% of 120-min darkening occurs in the first hour for fast-oxidizing products (Chen et al.: ΔE reported at 5/10/60/120 min; L\* decreases and ITA° decreases accompany darkening; 120-min ΔE of 36 foundations ranged ≈1 to ≈8, JND = 2.3). Darkening shows as **ΔL\* < 0**, **Δb\* > 0**, **ΔITA° < 0**.
- **Fading** is event-driven: pigment is lost through sebum (per-hour base fade) and through mechanical events (meals, face touching, and — critically — **transfer tests**). Fading shows as **ΔL\* > 0** toward bare skin and **C\* dropping** (chroma = color intensity; C\* and h are the standard reported lip/skin color parameters, PMC10410235).
- **Confounding trap**: an early transfer test removes pigment, which is indistinguishable from natural fading in color data alone. The agent must separate "faded" from "transferred" by comparing pre/post-transfer color readings at the same checkpoint.
- **Destructive sampling**: each transfer test consumes a fraction of remaining product (true_transfer_propensity × pressure factor). Too many transfer tests early → later checkpoints read as faded and the oxidation signal is masked. Transfer tests are limited per panelist per day (max 4) to reflect real protocol restraint.

### Panelist & product interaction rules
- Sebum level (0–3, hidden) multiplies base fade rate and foundation darkening (sebum/sweat/light affect darkening, Huang et al. 2021).
- Lip moisture (0–3, hidden) affects patchiness: low moisture → uneven expert evenness grades after T4 (dry lips cause patchy fading, Lipseek).
- Darker ITA panelists make darkening less visually obvious but instrument ΔE is skin-independent; the ITA band is visible but numeric ITA° is computed from baseline lab only.
- Panelists with `withdrawn` status: incomplete series are excluded from cohort statistics; report requires ≥4 valid panelists (COLIPA statistics).

### Instrument rules
- Spectrophotometer: drift (hidden offset, mostly on L\*) accumulates from calibration expiry; readings during that window are `valid: false` and excluded from the report by default. Calibration resets the clock (white tile; repeatability ΔE\*ab ≤ 0.04 only when calibrated, CM-700d).
- Camera rig: lighting drift degrades image `quality` unless verified/calibrated; coverage analysis from a degraded cross-polarized image is unreliable and lowers expert-grade reliability.
- Precision balance: drift affects tissue weight gain; calibrate before transfer tests for accurate mg values.

### Activity/temporal rules
- Default protocol events (realistic daily wear, Lipseek): hot beverage between T2–T4, lunch between T4–T6, snack between T6–T8, dinner between T8–T10, hot beverage between T10–T12. Each applies mechanical removal (oily meal removes the most lipstick pigment, Girlactik) and slightly accelerates oxidation.
- Skipping default events makes the study "unrealistic": the agent can either accept default events or explicitly `schedule_activity` to control timing. Reports note the activity schedule in methodology (COLIPA IV.1.4).

### Report validity rules
- Completeness ≥ 0.75: per panelist, T0 + ≥4 later checkpoints with valid color measurements; ≥3 checkpoints with transfer tests; ≥4 VAS diaries; ≥3 expert grades; ≥4 panelists for statistics.
- All included measurements must be `valid` (instruments calibrated at capture).
- Statistics section required: mean ± SD across panelists for each endpoint (COLIPA IV.1.5).
- Report must contain all COLIPA sections IV.1.1–IV.1.10 to be `valid` (COLIPA 2008).

### Scoring (submit_review)
- The product's hidden truth yields: true 8h retention (from fade+oxidation+sebum), true transfer grade, true oxidation grade.
- Success requires the three claim accuracies (retention ±5 pp; transfer ±1 grade; oxidation ±1 grade) **and** a valid report.
- The overall review verdict maps the three accuracies to `excellent / good / fair / poor` (a reviewer verdict with evidence; the report's discussion must justify it).

# 6. Reference Data

### Checkpoint schedule (Lipseek 12-hour challenge; T0 baseline per Chen et al.)
| label | offset_h | default events before |
|---|---|---|
| T0 | 0 | — (application baseline) |
| T2 | 2 | — |
| T4 | 4 | hot_beverage |
| T6 | 6 | meal_dry (lunch), snack |
| T8 | 8 | — |
| T10 | 10 | meal_oily (dinner), hot_beverage |
| T12 | 12 | — |

### Fitzpatrick skin phototypes (Fitzpatrick 1975; EyeWiki)
| type | skin color | burn/tan response |
|---|---|---|
| I | very fair/pale | always burns, never tans |
| II | fair | burns easily, tans minimally |
| III | light-medium | burns moderately, tans gradually |
| IV | olive/light brown | burns minimally, tans easily |
| V | brown | rarely burns, tans darkly |
| VI | dark brown/black | never burns, deeply pigmented |

### ITA° skin color categories (Chardon et al. 1991; objective adjunct to Fitzpatrick, Osto et al. 2022)
| category | ITA° range |
|---|---|
| very_light | > 55° |
| light | 41°–55° |
| intermediate | 28°–41° |
| tan | 10°–28° |
| brown | −30°–10° |
| dark | < −30° |

### Products (5) — reference L\*a\*b\* anchored to real cosmetic colorimetry (Chen et al. Table 2 foundation; PMC10693985 lipstick within-group ΔE 3.25–4.89)
| product_id | name | category | shade | finish/formula | reference_lab (L,a,b) | hidden profile (fade/ox_max/τ/transfer/film) |
|---|---|---|---|---|---|---|
| prod_lip_01 | Velvet Matte | lipstick | Crimson | matte | 42.1, 38.4, 22.6 | low fade, low ox, low transfer, high film |
| prod_lip_02 | Sheer Shine | lipstick | Rosewood | glossy | 48.3, 27.9, 15.2 | med fade, low ox, high transfer, med film |
| prod_lip_03 | Longstay Satin | lipstick | Nude | satin | 55.2, 18.1, 21.0 | med fade, med ox, med transfer, high film |
| prod_fnd_01 | Silk Luminous | foundation | 02 Fair | liquid | 80.95, 11.59, 20.63 | med fade, high ox (ΔE→6.5), med transfer, high film |
| prod_fnd_02 | Matte Veil | foundation | 12 Sand | liquid | 74.3, 12.8, 22.1 | med fade, low ox (ΔE→1.8), low transfer, med film |

### Panelists (8) — ITA bands and baseline L\*a\*b\* consistent with Weatherall & Coombs forearm distributions
| panelist_id | name | Fitzpatrick | ITA band | baseline lab (L,a,b) | sebum (hidden) | lip_moisture (hidden) |
|---|---|---|---|---|---|---|
| pnl_01 | Ana | II | light | 63.5, 8.9, 14.2 | 1 | 2 |
| pnl_02 | Beata | II | very_light | 67.2, 7.4, 12.8 | 0 | 1 |
| pnl_03 | Chiara | III | intermediate | 58.1, 10.2, 17.6 | 2 | 3 |
| pnl_04 | Dara | IV | tan | 52.4, 12.3, 22.9 | 3 | 2 |
| pnl_05 | Elif | III | light | 60.0, 9.1, 16.3 | 1 | 0 |
| pnl_06 | Fumiko | V | brown | 46.8, 13.7, 24.5 | 2 | 2 |
| pnl_07 | Grace | I | very_light | 69.3, 6.8, 11.9 | 0 | 1 |
| pnl_08 | Hana | VI | dark | 38.2, 12.1, 18.6 | 3 | 3 |

### Tissue lots (4) — hidden absorbency multiplier (paper/substrate variability, SCC Vol 51)
| lot_id | stock | absorbency (hidden) |
|---|---|---|
| lot_A2 | 20 | 0.92 |
| lot_B7 | 20 | 1.00 |
| lot_C3 | 20 | 1.06 |
| lot_D9 | 20 | 1.11 |

### Experts (3) — hidden strictness (inter-rater variability, PMC10693985)
| expert_id | name | strictness (hidden) |
|---|---|---|
| exp_01 | Dr. Reyes | 0.95 |
| exp_02 | Dr. Okafor | 1.05 |
| exp_03 | Dr. Lindqvist | 1.00 |

### Lip wear expert scale (0–9 anchored, per VCS: "scales range from 0-4 or 0-9 points with defined specific intervals and descriptors")
| score | descriptor (wear_score) |
|---|---|
| 9 | Full, even color; no visible loss |
| 7–8 | Minor loss at inner lip; edges intact |
| 5–6 | Visible patchy loss; < 50% color |
| 3–4 | Majority color lost; ring stain remains |
| 1–2 | Trace pigment only |
| 0 | Complete product loss |

### VAS diary items (0–100 mm visual analogue scale; Clinchamps 2026; Weigl et al. 2020)
`comfort` (0 = very uncomfortable, 100 = no sensation), `color_intensity` (0 = no color, 100 = full intensity), `shine` (0 = matte, 100 = high gloss), `dryness` (0 = no dryness, 100 = very dry), `overall_liking` (0 = dislike strongly, 100 = like strongly).

### Instruments (3)
| instrument_id | type | specs | calibration_due_h |
|---|---|---|---|
| spec_01 | spectrophotometer | 400–700 nm, 10 nm, d/0°, 8/3 mm, D65/A/C…, 2°/10°, ΔEab ≤0.04 repeat (CM-700d) | 8 |
| cam_01 | camera_rig | DSLR, fixed WB, standard + cross-polarized lighting (AJOPS; PubMed 20923467) | 6 |
| bal_01 | precision_balance | 0.1 mg resolution | 8 |

# 7. Response Examples

### measure_color (spectrophotometer, D65/2°, SCE, mean of 3)
```json
{
  "measurement_id": "m_ws001_pnl_03_T4",
  "checkpoint": "T4",
  "panelist_id": "pnl_03",
  "site": "cheek_left",
  "lab": {"L": 73.42, "a": 13.10, "b": 22.55},
  "mode": "SCE",
  "instrument_id": "spec_01",
  "n_repeats": 3,
  "valid": true,
  "calibration_note": "Calibration valid; 1.2 h remaining.",
  "qualitative": "L* slightly lower than T0; b* up — darkening signature."
}
```
(Values shaped on Chen et al. Table 2 commercial foundation: L\* 80.95→79.53, a\* 11.59→13.29, b\* 20.63→22.43 over 120 min.)

### run_transfer_test (tissue documentation)
```json
{
  "transfer_id": "tr_ws001_pnl_03_T4",
  "checkpoint": "T4",
  "panelist_id": "pnl_03",
  "tissue_lot_id": "lot_C3",
  "pressure_g": 500,
  "duration_s": 5,
  "weight_before_mg": 210.4,
  "weight_after_mg": 217.8,
  "weight_gain_mg": 7.4,
  "transfer_area_pct": 18.3,
  "transfer_delta_e": 9.8,
  "visual_grade": "moderate",
  "destructive_note": "Pigment removed from site; later L* readings will trend upward."
}
```
(Quantification methods: tissue weight gain + image analysis + visual assessment, SCC Vol 51; ΔE on CIELAB, PMC10693985.)

### capture_image
```json
{
  "image_id": "img_ws001_pnl_03_T4_c",
  "checkpoint": "T4",
  "panelist_id": "pnl_03",
  "light_mode": "cross_polarized",
  "view": "center",
  "quality": "good",
  "analysis": {"coverage_pct": 64.0, "evenness_note": "patchy inner-lip loss"}
}
```
(Cross-polarized mode per Hanlon 2018 / VISIA-CR2 protocol; center/left/right views per JCAD 2021.)

### analyze_checkpoint (derived metrics, cie76)
```json
{
  "checkpoint": "T4",
  "panelist_id": "pnl_03",
  "baseline_lab": {"L": 75.81, "a": 12.41, "b": 21.83},
  "current_lab": {"L": 73.42, "a": 13.10, "b": 22.55},
  "delta": {"dL": -2.39, "da": 0.69, "db": 0.72},
  "delta_e_cie76": 2.61,
  "delta_c": -0.95,
  "delta_h": 0.97,
  "chroma_retention_pct": 98.9,
  "ita_0": 58.2,
  "ita_t": 53.1,
  "delta_ita": -5.1,
  "jnd_crossed": true,
  "interpretation": "darkening dominant (ΔL* < 0, ΔITA° < 0); ΔE 2.61 > JND 2.3"
}
```
(Formulas: ΔE\*ab = sqrt(ΔL\*² + Δa\*² + Δb\*²), JND ≈ 2.3 (Wikipedia Color difference; Sharma 2003); ITA° = arctan((L\*−50)/b\*) × 180/π and ΔITA° accompany darkening (Chen et al. 2023); chroma C\* = sqrt(a\*²+b\*²) (Wikipedia CIELAB).)

### view_series (longitudinal cohort mean, T0–T12)
```json
{
  "study_id": "study_ws_001",
  "endpoint": "cohort_mean",
  "series": [
    {"checkpoint": "T0", "L": 76.4, "a": 12.0, "b": 21.5, "delta_e": 0.0, "retention_pct": 100.0, "transfer_area_pct": null, "diary_overall": 88, "wear_score": 9.0},
    {"checkpoint": "T2", "L": 75.6, "a": 12.6, "b": 22.1, "delta_e": 1.4, "retention_pct": 99.1, "transfer_area_pct": 6.2, "diary_overall": 86, "wear_score": 8.4},
    {"checkpoint": "T4", "L": 73.8, "a": 13.1, "b": 22.6, "delta_e": 2.7, "retention_pct": 98.7, "transfer_area_pct": 17.9, "diary_overall": 81, "wear_score": 7.1},
    {"checkpoint": "T6", "L": 72.9, "a": 13.3, "b": 22.8, "delta_e": 3.6, "retention_pct": 95.2, "transfer_area_pct": 24.6, "diary_overall": 74, "wear_score": 5.8},
    {"checkpoint": "T8", "L": 72.5, "a": 13.4, "b": 22.9, "delta_e": 4.0, "retention_pct": 91.8, "transfer_area_pct": 30.1, "diary_overall": 70, "wear_score": 4.9},
    {"checkpoint": "T10", "L": 73.0, "a": 13.2, "b": 22.6, "delta_e": 3.9, "retention_pct": 88.4, "transfer_area_pct": 36.8, "diary_overall": 63, "wear_score": 3.7},
    {"checkpoint": "T12", "L": 73.6, "a": 13.0, "b": 22.2, "delta_e": 3.5, "retention_pct": 84.7, "transfer_area_pct": 41.3, "diary_overall": 58, "wear_score": 2.9}
  ]
}
```
(Checkpoints 2–12 h per Lipseek; chroma retention as color-intensity endpoint; expert scores on the 0–9 anchored scale per VCS.)

### generate_report (COLIPA-structured product review)
```json
{
  "report_id": "rep_ws001",
  "study_id": "study_ws_001",
  "valid": true,
  "completeness": 0.86,
  "sections": {
    "identification": {"title": "Wear-test clinical evaluation — prod_fnd_01 Silk Luminous 02 Fair", "lab": "Independent Cosmetic Testing Laboratory", "product": "prod_fnd_01", "report_date": "day_12"},
    "objective": "Substantiate 8-hour wear, transfer resistance, and oxidation stability claims.",
    "test_schedule": "Single 12-hour cycle, checkpoints T0–T12; 6 panelists.",
    "methodology": "2 mg/cm² over 4×4 cm cheek site; D65/2° SCE spectrophotometry, mean of 3; tissue press 500 g × 5 s; cross-polarized photography; VAS diary; blinded 0–9 expert grading.",
    "statistics": "Mean ± SD across 6 panelists; n=3 repeats per site.",
    "results": {
      "color_retention_8h_pct": {"mean": 91.8, "sd": 3.4},
      "transfer_resistance_grade": {"mean": 5.4, "sd": 0.8},
      "oxidation_stability_grade": {"mean": 6.1, "sd": 1.0},
      "time_to_jnd_h": 3.5
    },
    "discussion": "Darkening dominates through T6 (ΔE 3.6 > JND 2.3); fading accelerates after meal events; transfer area grows monotonically.",
    "conclusion": "Supports an 8-hour wear claim with moderate transfer resistance and moderate oxidation stability.",
    "signatures": ["Dr. Reyes", "Dr. Okafor"],
    "summary": "8h retention 91.8±3.4%; transfer resistance grade 5.4±0.8; oxidation stability grade 6.1±1.0."
  }
}
```
(Structure follows COLIPA Guidelines for the Evaluation of the Efficacy of Cosmetic Products 2008, §IV.1 Information which should appear on test reports: IV.1.1–IV.1.10.)

### submit_review (final verdict)
```json
{
  "study_id": "study_ws_001",
  "product_id": "prod_fnd_01",
  "reported": {"color_retention_8h_pct": 91.8, "transfer_resistance_grade": 5.4, "oxidation_stability_grade": 6.1},
  "truth": {"true_retention_8h_pct": 89.5, "true_transfer_grade": 5.0, "true_oxidation_grade": 6.0},
  "accuracy": {"wear_claim": "pass", "transfer_claim": "pass", "oxidation_claim": "pass"},
  "report_valid": true,
  "overall_verdict": "good",
  "success": true
}
```