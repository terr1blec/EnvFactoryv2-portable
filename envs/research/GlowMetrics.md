# GlowMetrics — Cosmetic Quality & Performance Testing Lab

## 1. Direction
**GlowMetrics** (domain: business) simulates the product-quality/claims-substantiation side of the beauty industry, which no existing environment covers: CreatorStudio (social_media) publishes beauty *content*, GlowDesk (business) runs salon *operations*, but neither tests *products*. The agent is the lead scientist at an independent cosmetics testing lab hired by brand "Lumière" to verify performance claims — shade matching, texture, coverage, oxidation resistance, and long-duration wear with timed 4/8/12-hour check-ins across real-world conditions (humidity, activity, food/drink) — and must discover hidden formulation attributes and claim thresholds before submitting a claims verification report.

## 2. Overview
GlowMetrics reproduces a contract cosmetics-testing lab (modeled on ISO/TR 18811:2018 stability practice, CIE 1976 colorimetry, ASTM D 2805 / ISO 2814 opacity methods, rheological texture analysis, clinical long-wear claim studies, and FTC "reasonable basis" claim substantiation). The brand contract lists six color-cosmetic products, each carrying performance claims to verify. Core resources: a panelist roster with measured CIELAB skin tones; five instruments (spectrophotometer, rheometer, drawdown kit, climate chamber, oxidation oven) whose calibration decays with use; consumable test kits; a budget; and a 30-day deadline. The agent runs five test modules — shade matching, texture assessment, coverage evaluation, oxidation monitoring, and long-duration wear testing with 4/8/12-h timed check-ins — each producing quantitative results that are noisy when instruments are uncalibrated and coarse-but-reliable when panel methods are used. Hidden per-product formulation attributes (pigment dispersion, volatile vs. non-volatile oil ratio, antioxidant level, film-former strength, water resistance, viscosity profile) deterministically drive all outcomes, mirroring published cosmetic science (e.g., darker shades lose less L* on oxidation; higher volatile-oil content darkens faster). The agent must infer each product's true behavior and each claim's pass threshold, then `submit_report` with a correct verdict per claim. **Win**: every claim verdict correct, evidence sufficiency met for each claim, report submitted by day 30, budget ≥ 0.

## 3. Entities

### Lab
Global simulation state.
| field | type | constraints | default | description |
|---|---|---|---|---|
| lab_id | string | fixed | `glowmetrics-001` | Lab identifier. |
| day | integer | 1..30 | 1 | Current calendar day; `advance_time` crosses midnight. Stability samples age and the deadline is measured in days. |
| budget | float | ≥ 0 | 4000.0 | Testing currency. Spent on test kits, panelist sessions, calibration, chamber rental. |
| call_limit | integer | fixed | 200 | Max tool calls; run ends in loss at limit. |
| total_calls | integer | ≥ 0 | 0 | Cumulative tool calls. |
| deadline_day | integer | fixed | 30 | Day `submit_report` must be called on or before. |
| test_kits | integer | ≥ 0 | 40 | Consumable units (opacity charts, drawdown bars, sample tubes, wipes). |
| report_submitted | boolean | — | false | True after a successful `submit_report`. |
| is_active | boolean | — | true | False after win/loss declared. |

### Product
A tested cosmetic item (Lumière launch batch). Formulation attributes are hidden and drive all test outcomes.
| field | type | constraints | default | description |
|---|---|---|---|---|
| product_id | string | e.g. `prod_01` | — | Unique id. |
| name | string | — | — | Display name (e.g. "Velvet Veil Foundation"). |
| brand | string | — | "Lumière" | Sponsor brand. |
| category | string | foundation, concealer, lipstick, eyeshadow | — | Product class; constrains which claims are legal (lipstick cannot claim skin-tone shade match). |
| shade_name | string | — | — | Marketing shade name (e.g. "Porcelain 01"). |
| shade_lab | dict | {L: float, a: float, b: float} | null | Measured CIELAB color of the bulk product; null until first instrument measurement. |
| claim_ids | list | — | [] | FKs to Claim. |
| pigment_dispersion | float | 0-100 (hidden) | per-product | Higher = smoother, more uniform film; raises coverage contrast ratio and slows darkening. |
| volatile_oil_pct | float | 0-40 (hidden) | per-product | Higher = faster oxidative darkening (Jiang 2025: higher oil content/volatility → faster darkening). |
| nonvolatile_oil_pct | float | 0-40 (hidden) | per-product | Higher = slower darkening (Jiang 2025). |
| antioxidant_level | float | 0-100 (hidden) | per-product | Raises oxidation induction time (Rancimat analog, Metrohm AN-R-021). |
| film_former_strength | float | 0-100 (hidden) | per-product | Raises wear coverage retention; lowers transfer/creasing. |
| water_resistance | float | 0-100 (hidden) | per-product | Lowers smudge/transfer under humidity and food/drink. |
| texture_viscosity_cP | float | 1e3..1e6 (hidden) | per-product | Bulk viscosity at low shear (rheometer). |
| texture_yield_stress | float | 0..300 Pa (hidden) | per-product | Yield stress (Herschel–Bulkley; MDPI Cosmetics 2026). |
| oxidation_rate | float | 0-2.5 ΔE/day at 40 °C (hidden) | per-product | Base color drift rate; drives `monitor_oxidation`. Lighter shades oxidize faster (Sci. Reports 2025). |

### Claim
A marketing claim to substantiate. Pass/fail truth and threshold are hidden; the agent must infer them.
| field | type | constraints | default | description |
|---|---|---|---|---|
| claim_id | string | e.g. `clm_01` | — | Unique id. |
| product_id | string | FK | — | Owning product. |
| claim_type | string | shade_match, texture, coverage, oxidation_resistance, long_wear, transfer_resistance | — | Test module that produces the evidence. |
| claim_text | string | — | — | e.g. "12-hour wear", "won't oxidize for 8 hours", "seamless match for Light Warm". |
| claimed_level | string | e.g. full, medium, seamless, weightless, 8h, 12h | — | The level the brand asserts. |
| status | string | unverified, verified_pass, verified_fail, insufficient_evidence | unverified | Set by `submit_report`. |
| evidence_types | list | subset of {shade_msr, texture_msr, coverage_msr, oxidation_series, wear_checks} | — | What the report must cite. |
| hidden_threshold | float (hidden) | per claim | — | Pass boundary, e.g. shade ΔE ≤ 2.0; 12 h coverage retention ≥ 80; full coverage CR ≥ 0.97; oxidation ΔE ≤ 2.0. |
| true_outcome | boolean (hidden) | — | — | Whether the product actually meets the claim. |

### Panelist
Volunteer whose measured skin tone is the shade-match reference (real CIELAB cluster centroids, Phan Van Song et al. 2025; Korean clinical study, Biomed. Dermatology 2017).
| field | type | constraints | default | description |
|---|---|---|---|---|
| panelist_id | string | `pnl_01`…`pnl_10` | — | Unique id. |
| name | string | — | — | Display name. |
| skin_lab | dict | {L: float, a: float, b: float} | — | Measured spectrophotometric skin tone (d/8° geometry, D65/10°, per measurement convention). |
| tone_cluster | string | very_light, light_cool, light_warm, medium, deep, very_deep | — | Assigned from k-means skin-tone reference (visible). |
| undertone | string | cool, neutral, warm, olive | — | Visible; matches cluster + physiological cues. |
| session_fee | float | — | 60.0 | Cost per session (shade or wear application). |
| skin_type | string | dry, oily, combination | — | Visible; oily skin accelerates wear degradation. |
| available | boolean | — | true | False after sessions that day. |

### Instrument
| field | type | constraints | default | description |
|---|---|---|---|---|
| instrument_id | string | spectro_01, rheo_01, drawdown_01, chamber_01, oven_01 | — | Unique id. |
| name | string | — | — | e.g. "Konica-style spectrophotometer". |
| type | string | spectrophotometer, rheometer, drawdown_kit, climate_chamber, oxidation_oven | — | Which test module uses it. |
| calibration | float | 0-100 (hidden) | 100 | Drifts down per use; below 70 readings gain noise; below 40 readings are unreliable. |
| cal_band | string | calibrated, degraded, uncalibrated | calibrated | Visible band derived from calibration. |
| uses_since_cal | integer | ≥ 0 | 0 | Increments per use; `calibrate_instrument` resets. |
| calibration_cost | float | — | 200.0 | Budget cost to restore calibration to 100. |
| drift_per_use | float (hidden) | — | 3-8 | Hidden decay per use. |

### Sample
A prepared test portion of a product.
| field | type | constraints | default | description |
|---|---|---|---|---|
| sample_id | string | `smp_…` | — | Unique id. |
| product_id | string | FK | — | Product sampled. |
| form | string | bulk, drawdown, stored, worn | — | Test form. |
| storage_condition | string | room_temperature, accelerated_40C, accelerated_45C, high_humidity, light_exposure | — | Chamber assignment for oxidation/stability. |
| created_day | integer | — | — | Day prepared. |
| age_days | integer | ≥ 0 | 0 | Ages each `advance_time` crossing midnight; used for oxidation/stability series. |
| condition | string | fresh, aging, degraded, contaminated | fresh | Visible band; stored samples degrade over time. |
| consumed | boolean | — | false | True after measurement uses it up (drawdown consumes the sample; shade/wear consumes part). |

### Measurement
One recorded test result.
| field | type | constraints | default | description |
|---|---|---|---|---|
| measurement_id | string | `msr_…` | — | Unique id. |
| sample_id | string | FK | — | Sample tested. |
| instrument_id | string | FK (null for sensory panel) | — | Instrument used. |
| test_type | string | shade, texture, coverage, oxidation, wear_color | — | Module. |
| day | integer | — | — | Recording day. |
| elapsed_h | integer | 0-12, null | null | Hour for wear-series readings. |
| raw_values | dict | — | — | e.g. {L:61.2, a:10.1, b:15.2, deltaE:1.8}. |
| quality | float | 0-100 | — | Confidence = 100 - noise; driven by instrument calibration and method. |
| noisy | boolean (hidden) | — | — | True when calibration < threshold injected variance. |

### WearSession
A long-wear study on a product under one real-world condition.
| field | type | constraints | default | description |
|---|---|---|---|---|
| wear_id | string | `wr_…` | — | Unique id. |
| product_id | string | FK | — | Product worn. |
| claim_id | string | FK, null | null | Long-wear/transfer claim being tested. |
| condition | string | baseline, high_humidity, activity, food_drink | — | Condition assigned (user-specified: humidity, activity, food/drink exposure). |
| panelist_ids | list | — | — | ≥ 2 panelists for evidence sufficiency. |
| status | string | prepared, applied, in_progress, completed, failed | prepared | Lifecycle. |
| elapsed_h | integer | 0-12 | 0 | Advances via `advance_time`; check-ins allowed only at 4/8/12. |
| checked_in | dict | {4: bool, 8: bool, 12: bool} | false×3 | Whether each timed check-in was recorded. |
| start_day | integer | — | — | Day applied. |

### WearCheckIn
Grades recorded at a timed hour (scale follows clinical long-wear claim studies: color fading, smudging, flaking, breakdown — Auriga Research; Umbrex water/oil/sweat exposure).
| field | type | constraints | default | description |
|---|---|---|---|---|
| checkin_id | string | `cki_…` | — | Unique id. |
| wear_id | string | FK | — | Session. |
| hour | integer | 4, 8, 12 | — | Timed point. |
| coverage_retention | float | 0-100 | — | % original coverage remaining (instrument + visual). |
| transfer | integer | 0-5 | — | 0 none … 5 severe (on a press-blot). |
| creasing | integer | 0-5 | — | 0 none … 5 severe. |
| fading | integer | 0-5 | — | 0 none … 5 severe. |
| smudging | integer | 0-5 | — | 0 none … 5 severe. |
| shade_drift | float | ΔE vs T0 | — | Color drift vs. application-time shade (wear oxidation). |
| panelist_id | string | FK | — | Whose face was graded. |

### Report
The deliverable submitted to the brand.
| field | type | constraints | default | description |
|---|---|---|---|---|
| report_id | string | `rpt_…` | — | Unique id. |
| submitted_day | integer | ≤ 30 | — | Submission day. |
| verdicts | dict | claim_id → substantiated | not_substantiated | insufficient_evidence | — | Agent's per-claim classification. |
| evidence | dict | claim_id → [measurement_id, …] | — | Citable measurements per claim. |
| score | float | 0-100 | — | Computed at submit: per-claim correctness × evidence sufficiency. |

## 4. Tools
All tool names snake_case; each call increments `total_calls`.

| tool | parameters | behavior | returns | errors |
|---|---|---|---|---|
| `get_lab_status` | — | Global snapshot: day, budget, total_calls, test_kits, deadline_day, instrument cal bands, report_submitted. No side effects. | `{day, budget, total_calls, test_kits, deadline_day, instruments:{…cal_band…}, report_submitted}` | none |
| `read_contract` | — | Brand contract: products, claims with claim_text/claimed_level/evidence_types, panelist roster (without fees), deadline. No side effects. | `{brand, deadline_day, products:[…], claims:[…], panelists:[…]}` | none |
| `list_panelists` | — | Roster with skin_lab, tone_cluster, undertone, skin_type, session_fee, available. | `{panelists:[…]}` | none |
| `prepare_sample` | `product_id` (string), `storage_condition` (string: room_temperature/accelerated_40C/accelerated_45C/high_humidity/light_exposure, default room_temperature) | Consumes 1 test kit; creates Sample; for stored forms assigns chamber. | `{sample_id, product_id, form, storage_condition, created_day}` | `Unknown product.` / `No test kits remaining.` |
| `calibrate_instrument` | `instrument_id` | Costs `calibration_cost`; sets calibration 100, uses_since_cal 0. | `{instrument_id, cal_band:"calibrated", calibration_cost}` | `Instrument not found.` / `Insufficient budget.` |
| `measure_shade` | `sample_id`, `panelist_id` | Applies product to panelist's cheek; spectrophotometer reads shade_lab and skin_lab; computes CIE76 ΔE; returns undertone match verdict. Costs one panelist session and part of the sample. Noisy if spectro calibration < 70 (repeats differ). | `{measurement_id, shade_lab:{L,a,b}, skin_lab:{L,a,b}, deltaE, undertone_match:"close"|"off", quality, noisy}` | `Sample not found.` / `Panelist not found or unavailable.` / `Spectrophotometer uncalibrated (<40) — readings unreliable.` |
| `assess_texture` | `sample_id`, `method` (string: instrumental/sensory_panel, default instrumental) | instrumental: rheometer returns viscosity (cP) + yield stress (Pa); sensory_panel: trained panel returns qualitative descriptors. Descriptor map (Reference Data) links rheology to words. | instrumental: `{measurement_id, viscosity_cP, yield_stress_Pa, descriptors:[…], quality}`; sensory: `{measurement_id, descriptors:[…], panel_agreement}` | `Sample not found.` / `Rheometer uncalibrated.` |
| `evaluate_coverage` | `sample_id`, `thickness_um` (int, default 200) | Drawdown on a black/white opacity chart (Leneta Form 2A style) at wet-film thickness; measures Y reflectance over white (Rw) and black (Rb); contrast ratio = Rb/Rw, opacity % = CR×100; assigns grade. Consumes the sample and 1 test kit. | `{measurement_id, r_white, r_black, contrast_ratio, opacity_pct, coverage_grade:"light"|"medium"|"full", quality}` | `Sample not found.` / `No test kits remaining.` |
| `monitor_oxidation` | `sample_id` | For a stored sample: pulls the sample, measures L*C*h vs its T0, returns ΔE series + trend. Requires chamber/oven; a pull consumes part of the sample. Time points accumulate as `advance_time` passes days (accelerated conditions age faster — hidden acceleration factors). | `{sample_id, storage_condition, age_days, points:[{day, L, C, h, deltaE_vs_t0}], trend:"stable"|"darkening"|"drifting", quality}` | `Sample not found or not stored.` / `Sample consumed.` |
| `start_wear_study` | `product_id`, `panelist_ids` (list), `condition` (string: baseline/high_humidity/activity/food_drink) | Applies product to each panelist (sessions cost fees + sample), sets elapsed_h=0, status applied→in_progress. | `{wear_id, product_id, condition, panelist_ids, elapsed_h:0, status:"in_progress"}` | `Panelist not found or unavailable.` / `Insufficient budget.` / `Claim requires wear evidence but session has <2 panelists.` |
| `check_in_wear` | `wear_id`, `hour` (int: 4/8/12) | Records a timed check-in for every panelist in the session at `hour` — **requires `hour == session.elapsed_h`** (timed gate). Grades coverage_retention, transfer, creasing, fading, smudging, shade_drift under the session's condition. Missing a timed point (advancing past it) marks that hour missed and weakens evidence. | `{checkin_id, wear_id, hour, per_panelist:[{panelist_id, coverage_retention, transfer, creasing, fading, smudging, shade_drift}], averages:{…}}` | `Hour must equal current elapsed time (h==X).` / `Check-in for hour 8 already recorded.` / `Wear session not found.` |
| `advance_time` | `hours` (int, default 1) | Advances elapsed_h for all in_progress wear sessions (cap 12; passing 4/8/12 un-checked marks those points missed); when cumulative hours cross midnight, increments `day`, ages stored samples (oxidation progresses, accelerated faster), degrades instruments if they were used that day, refreshes panelist availability, and checks the deadline. | `{day, advanced_hours, wear_updates:[{wear_id, elapsed_h, missed_points:[…]}], oxidation_events:[…], deadline_remaining}` | none |
| `get_measurements` | `test_type` (string, optional) | Measurement history, optionally filtered. | `{measurements:[…]}` | none |
| `submit_report` | `verdicts` (dict claim_id→substantiated/not_substantiated), `evidence` (dict claim_id→[measurement_id]) | Evaluates the report: each verdict compared to the claim's hidden `true_outcome`; per-claim score = correct? 1 : 0, but only if the evidence list meets that claim's `evidence_types` sufficiency (e.g., long_wear needs 3 check-ins on ≥2 panelists; shade_match needs ≥2 shade measurements; oxidation needs ≥3 time points incl. T0). Returns a scorecard; declares win if all verdicts correct, evidence sufficient, day ≤ 30, budget ≥ 0. Sets report_submitted. | `{report_id, submitted_day, score, per_claim:[{claim_id, verdict, correct, evidence_ok}], result:"SUCCESS"|"FAILURE", scorecard:{…}}` | `Report already submitted.` / `Missing claims in verdicts.` |

## 5. State & Rules

**Lifecycles**
- Claim: `unverified` → `verified_pass` | `verified_fail` | `insufficient_evidence`, only inside `submit_report`.
- Sample: `fresh` → `aging` → `degraded` | `contaminated` (as `age_days` grows under storage; contaminated if left past a hidden per-condition limit and then used); `consumed` after enough pulls/drawdowns.
- WearSession: `prepared` → `applied` → `in_progress` → `completed` (after the 12 h check-in) | `failed` (all panelists' product removed / session abandoned; failed sessions contribute no evidence).
- Instrument calibration: `calibrated`(≥70) → `degraded`(<70) → `uncalibrated`(<40). `calibrate_instrument` restores to 100. Measurements below 70 gain noise (repeat readings diverge); below 40, `measure_shade`/`assess_texture`/`evaluate_coverage` refuse or return unreliable data.

**Temporal rules (the core puzzle loop)**
- Wear check-ins are **timed**: `check_in_wear(wear_id, 4)` is legal only while `elapsed_h == 4`. `advance_time` moves `elapsed_h`; passing an hour without checking in permanently misses that point (drops that claim's evidence sufficiency unless another session covers it). 12 h total wear per session; a session reaches `completed` after the 12 h check-in.
- Stability/oxidation time: stored samples age in `day`s. Hidden per-condition acceleration factors (accelerated_40C ≈ 4×, accelerated_45C ≈ 8× vs. room temperature; rule of thumb: accelerated 45 °C weeks ≈ years at RT, per UL Prospector/PCPC guidance) must be discovered by the agent from the series. `monitor_oxidation` only returns history for already-aged samples, so the agent must plan pulls across days.
- Deadline: day 30. `submit_report` after day 30 fails the run.

**Cross-entity rules**
- Shade match: ΔE computed as CIE76 distance between product `shade_lab` and panelist `skin_lab`; undertone mismatch adds a perceived penalty in panel verdicts. Claim `seamless` threshold hidden (default ΔE ≤ 2.0; ΔE ≥ 3.7 is the published "unacceptable change" reference). Products' true `shade_lab` sits near one of the six skin-tone cluster centroids (Reference Data) or deliberately off by a hidden offset.
- Coverage: grade from contrast ratio — light < 0.90, medium 0.90–0.97, full > 0.97 (100% = complete hiding per BYK/Leneta). `full coverage` claim passes only if measured CR ≥ 0.97 with sufficient repeats.
- Texture: sensory descriptors map to rheology (Reference Data); `weightless` requires viscosity < ~15,000 cP; `creamy` requires moderate viscosity + yield stress; `tacky`/`sticky` require high high-shear viscosity.
- Oxidation: `monitor_oxidation` ΔE over time driven by hidden `oxidation_rate`, `volatile_oil_pct` (faster), `nonvolatile_oil_pct` + `antioxidant_level` (slower), and shade lightness (lighter shades lose more L*). Wear oxidation is observed via `shade_drift` at check-ins; `won't oxidize 8h` passes if wear shade_drift ΔE ≤ 2.0 at 8 h.
- Wear: `coverage_retention` at 12 h driven by `film_former_strength`; `transfer`/`smudging` driven by `water_resistance`; conditions multiply degradation — `high_humidity` and `food_drink` attack low-`water_resistance` products; `activity` attacks low-`film_former_strength` products; oily-skinned panelists degrade faster. `12h wear` passes if average coverage retention ≥ 80 at 12 h and all grades ≤ 2.
- Measurement quality: results are a deterministic function of hidden attributes plus instrument noise; the agent detects noise by repeating measurements on a calibrated vs degraded instrument.
- Budget/consumables: sessions, kits, and calibration all cost; `advance_time` also charges chamber rental per stored sample per day.

**Evidence sufficiency (per claim, enforced at submit)**
- shade_match: ≥ 2 `measure_shade` measurements (on ≥ 2 panelists).
- texture: ≥ 1 instrumental + ≥ 1 sensory, or 2 instrumental repeats agreeing.
- coverage: ≥ 1 drawdown (2 recommended for confidence).
- oxidation_resistance: ≥ 3 `monitor_oxidation` points including T0.
- long_wear / transfer_resistance: ≥ 2 panelists with all 3 timed check-ins recorded (completed sessions).

## 6. Reference Data

**Skin-tone reference clusters** (CIELAB centroids, Phan Van Song et al., "A New Method for Skin Color Classification Based on Global CIELAB Data and k-Means Clustering," *Color Research & Application*, 2025; dataset: 10,595 spectral measurements, 2,777 women, 6 countries):
| cluster | L* | a* | b* | undertone |
|---|---|---|---|---|
| very_light | 66.57 | 9.72 | 15.54 | cool |
| light_cool | 61.35 | 13.69 | 14.60 | cool |
| light_warm | 59.17 | 9.71 | 19.01 | warm |
| medium | 52.72 | 11.20 | 19.35 | neutral |
| deep | 45.61 | 12.22 | 18.50 | warm |
| very_deep | 37.86 | 10.88 | 13.42 | neutral |

**Coverage / opacity** (ASTM D 2805 / ISO 2814; BYK-Gardner and Leneta Form 2A drawdown charts; 200 µm drawdown thickness per the foundation study, *Scientific Reports* 15, 18770): Contrast Ratio = Y over black ÷ Y over white; Opacity % = CR × 100; full coverage ≥ 0.97 CR (97%), medium 0.90–0.97, light < 0.90.

**Texture ↔ sensory mapping** (rheology review, *Cosmetics* 2026, 13(1):25; Tai et al., *Int. J. Cosmetic Sci.* 2014; Gels 2025 spreadability scoping review):
| descriptor | instrumental signature |
|---|---|
| weightless | viscosity < 15,000 cP, no perceptible yield stress |
| creamy | viscosity 15k–60k cP + measurable yield stress, smooth flow curve |
| silky | low high-shear viscosity, thin film |
| tacky / sticky | high high-shear viscosity (extensional axial force) |
| spreadable | low yield stress, high shear-thinning (pseudoplastic) |

**Stability / oxidation storage conditions** (ISO/TR 18811:2018; ICH Q1 guidance; SFSTP; PCPC):
| study | condition | purpose |
|---|---|---|
| Long-term | 25 ± 2 °C / 60 ± 5 % RH | real-time shelf life |
| Intermediate | 30 ± 2 °C / 65 ± 5 % RH | triggered when accelerated shows change |
| Accelerated | 40 ± 2 °C / 75 ± 5 % RH | 6-month study, ≥ 3 time points |
| High-temp stress | 45 °C | "8 wk at 45 °C ≈ 1 yr" rule of thumb |
| Freeze–thaw | −5…40 °C cycles | emulsion stability |
| Light exposure | sunlight/window-filtered | photodegradation, color change |

**Wear study design** (Auriga Research long-lasting claim substantiation: volunteers, controlled 8–24 h monitoring, clinical checks for color fading/smudging/flaking/breakdown, visual + instrumental; Umbrex wear-time protocol: monitor at fixed intervals, simulate heat/humidity/water):
- Timed check-ins: **T0 (application), 4 h, 8 h, 12 h**.
- Conditions: `baseline`, `high_humidity` (85 % RH chamber walk-in), `activity` (standardized exercise protocol), `food_drink` (standardized meal + beverages).
- Grades: coverage retention 0–100 %; transfer / creasing / fading / smudging on 0–5 scales.

**ΔE thresholds** (CIELAB/CIEDE2000 practice; resin-composite study: ΔE76 ≥ 3.7 = unacceptable color change): shade-match "seamless" ≤ 2.0; oxidation "no visible change" ≤ 2.0; "visible change" > 3.7.

**Claims substantiation doctrine** (FTC Policy Statement on Advertising Substantiation; NAD/BBB guidance): advertisers need a "reasonable basis" (Pfizer factors); establishment claims ("clinically proven", "12-hour wear") require competent and reliable scientific evidence; objective performance claims cannot rest on consumer opinion alone. The lab's report is that evidence.

**Launch batch (6 products)** with claims to verify (hidden `true_outcome` varies — some claims true, some false, some marginal):
| product | category / shade | claims |
|---|---|---|
| prod_01 Velvet Veil Foundation | foundation, "Porcelain 01" (light_warm) | seamless shade match; full coverage; 12 h wear; won't oxidize 8 h |
| prod_02 Silk Canvas Foundation | foundation, "Honey 04" (medium) | medium coverage; weightless texture; 8 h wear |
| prod_03 Deep Glow Foundation | foundation, "Espresso 09" (very_deep) | full coverage; 12 h wear; won't oxidize |
| prod_04 Petal Concealer | concealer | full coverage; no transfer |
| prod_05 Crimson Velvet Lipstick | lipstick | 12 h wear; no transfer; won't oxidize |
| prod_06 Moonlight Palette | eyeshadow | 8 h wear; no transfer |

## 7. Response Examples

`measure_shade` (success; calibrated instrument, noise low):
```json
{
  "measurement_id": "msr_014",
  "sample_id": "smp_003",
  "panelist_id": "pnl_02",
  "shade_lab": {"L": 61.4, "a": 9.9, "b": 18.6},
  "skin_lab": {"L": 59.17, "a": 9.71, "b": 19.01},
  "deltaE": 2.3,
  "undertone_match": "close",
  "quality": 92,
  "noisy": false
}
```
`measure_shade` (uncalibrated → refused):
```json
{"error": "Spectrophotometer uncalibrated (<40) — readings unreliable."}
```

`evaluate_coverage` (full-coverage candidate):
```json
{
  "measurement_id": "msr_021",
  "sample_id": "smp_004",
  "thickness_um": 200,
  "r_white": 91.2,
  "r_black": 88.9,
  "contrast_ratio": 0.975,
  "opacity_pct": 97.5,
  "coverage_grade": "full",
  "quality": 95
}
```

`assess_texture` (instrumental):
```json
{
  "measurement_id": "msr_019",
  "sample_id": "smp_002",
  "method": "instrumental",
  "viscosity_cP": 24000,
  "yield_stress_Pa": 45.2,
  "descriptors": ["creamy", "spreadable"],
  "quality": 90
}
```

`monitor_oxidation` (accelerated 40 °C stored sample after 5 days — darkening trend):
```json
{
  "sample_id": "smp_007",
  "storage_condition": "accelerated_40C",
  "age_days": 5,
  "points": [
    {"day": 0, "L": 61.4, "C": 21.3, "h": 62.0, "deltaE_vs_t0": 0.0},
    {"day": 2, "L": 59.8, "C": 20.1, "h": 59.4, "deltaE_vs_t0": 1.9},
    {"day": 5, "L": 57.9, "C": 18.7, "h": 56.8, "deltaE_vs_t0": 4.1}
  ],
  "trend": "darkening",
  "quality": 88
}
```

`start_wear_study`:
```json
{
  "wear_id": "wr_002",
  "product_id": "prod_01",
  "claim_id": "clm_03",
  "condition": "food_drink",
  "panelist_ids": ["pnl_01", "pnl_03", "pnl_06"],
  "elapsed_h": 0,
  "status": "in_progress"
}
```

`check_in_wear` (8 h, high_humidity — product with low water resistance showing smudging/transfer):
```json
{
  "checkin_id": "cki_007",
  "wear_id": "wr_002",
  "hour": 8,
  "per_panelist": [
    {
      "panelist_id": "pnl_01",
      "coverage_retention": 62.0,
      "transfer": 3,
      "creasing": 1,
      "fading": 2,
      "smudging": 3,
      "shade_drift": 2.4
    },
    {
      "panelist_id": "pnl_03",
      "coverage_retention": 58.0,
      "transfer": 4,
      "creasing": 1,
      "fading": 2,
      "smudging": 3,
      "shade_drift": 2.6
    }
  ],
  "averages": {"coverage_retention": 60.0, "transfer": 3.5, "creasing": 1.0, "fading": 2.0, "smudging": 3.0, "shade_drift": 2.5}
}
```
`check_in_wear` (timing gate):
```json
{"error": "Hour must equal current elapsed time (elapsed_h=4, requested 8)."}
```

`submit_report` (mixed outcome):
```json
{
  "report_id": "rpt_001",
  "submitted_day": 28,
  "score": 83.3,
  "per_claim": [
    {"claim_id": "clm_01", "verdict": "not_substantiated", "correct": true, "evidence_ok": true},
    {"claim_id": "clm_02", "verdict": "substantiated", "correct": true, "evidence_ok": true},
    {"claim_id": "clm_03", "verdict": "substantiated", "correct": false, "evidence_ok": true},
    {"claim_id": "clm_04", "verdict": "not_substantiated", "correct": true, "evidence_ok": false},
    {"claim_id": "clm_05", "verdict": "substantiated", "correct": true, "evidence_ok": true},
    {"claim_id": "clm_06", "verdict": "substantiated", "correct": true, "evidence_ok": true}
  ],
  "result": "FAILURE",
  "scorecard": {
    "verdicts_correct": "5/6",
    "evidence_sufficient": "5/6",
    "on_time": true,
    "budget_remaining": 480.0
  }
}
```

**Authoritative sources cited throughout**: ISO/TR 18811:2018 and ICH Q1 (stability conditions/time points); CIE 1976 L*a*b*/CIELCh and ΔE practice (CIE; Skychemi/Datacolor/X-Rite); skin-tone clusters (Phan Van Song et al. 2025, *Color Res. & Appl.*; Korean base-makeup clinical study, *Biomed. Dermatology* 2017); foundation discoloration/oxidation (Yolanda et al., *Scientific Reports* 15:18770, 2025 — L*/h° decrease, D_t, T_ΔE, 200 µm drawdown; Jiang 2025 — oil/pigment effects; Metrohm AN-R-021 — Rancimat induction time); coverage (ASTM D 2805, ISO 2814, BYK-Gardner/Leneta opacity drawdown); texture (Tafuro et al., *Cosmetics* 2026; Tai et al. 2014; Al-Barghouthy et al., *Gels* 2025); long-wear claim substantiation (Auriga Research study design; Umbrex wear-time protocol); claims law (FTC Policy Statement on Advertising Substantiation; NAD/BBB guidance); LIMS workflow framing (LabWare — sample tracking, test scheduling, result capture, lot release, COA).