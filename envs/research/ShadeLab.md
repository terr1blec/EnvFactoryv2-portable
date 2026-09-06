# ShadeLab — Cosmetic Product Testing & Claim Substantiation Platform

## 1. Direction
**ShadeLab** is a cosmetics product-testing laboratory platform that fills a gap no existing environment covers: the complete, structured product-testing protocol for a color cosmetic — patch testing, multi-day interval photo documentation, dermatology clearance tracking, wear-test data logging, hex-value color comparison, batch/ingredient compliance, spreadsheet-style result logging, and drafting a formal technical proposal with shade recommendations. It integrates the health-clearance and media-documentation workflows that existing cosmetics-adjacent environments (GlowDesk, LabBench, TheHiddenBistro) only touch piecemeal.

## 2. Overview
The agent is the study coordinator at **ShadeLab**, a contract research lab hired by the cosmetics brand *Aurelia Beauty* to validate and substantiate a new **lipstick line ("Velvet Matte")** over a 28-day study program. The agent must: (1) register the test product with a batch code and a CosIng-verified INCI formula; (2) screen and enroll human panelists (Fitzpatrick skin types, exclusion criteria); (3) run occlusive **patch tests** (48 h application, ICDRG-graded readings at 48/96 h and day 7, ROAT follow-ups for doubtful reactions); (4) obtain **dermatology clearance**; (5) run an **8-hour wear test** logging color-retention %, bleeding, transfer and comfort at fixed intervals; (6) capture **standardized clinical photos** at multi-day intervals (baseline/day 3/day 7) with a calibration card, then compare measured **hex values** against **shade standards** via CIELAB ΔE; (7) log every observation into a **spreadsheet-style results workbook**; (8) manage **adverse events** under MoCRA (serious AEs reported within 15 business days, MedWatch 3500A with label copy); and (9) draft and submit a **technical proposal** with specific shade recommendations, structured per cosmetic claim-substantiation guidelines (Cosmetics Europe). Hidden mechanics to discover: ingredient concentration restrictions, panelist allergen reactivity profiles, irritant-vs-allergic reaction differentiation, "angry back" false positives, photo calibration noise, batch color drift, wear-threshold acceptance (color retention ≥ 82.7 %, bleeding ≤ 2.37), AE reporting deadlines, and the proposal audit's required sections.

## 3. Entities

### 3.1 StudyState
Global singleton; holds program clock and win/loss bookkeeping.
| name | type | constraints/default | description |
|---|---|---|---|
| program_id | string | fixed `sl-2025-001` | Study program identifier. |
| current_day | integer | 0–28, default 0 | Current program day; `advance_day` moves it. |
| deadline_day | integer | fixed 28 | Last day `submit_final` may be called. |
| budget | float | default 12000.0 | Shared testing budget; spent by every lab action (patch panels, photo sessions, instrument runs, dermatologist review, ROAT kits). If it goes negative the program fails. |
| total_calls | integer | 0–250 | Tool-call counter; 250 calls ends the episode. |
| phase | string | `setup`, `testing`, `documentation`, `submission` | Gating phase for some tools. |
| known_ingredients | list[str] | [] | INCI names the agent has looked up via `search_ingredient`. |
| program_score | float | hidden | Cumulative compliance/protocol score; drives final evaluation. |

### 3.2 Product
The cosmetic under test (the lipstick line).
| name | type | constraints/default | description |
|---|---|---|---|
| product_id | string | prefix `prd_` | Unique product identifier. |
| name | string | e.g. `Velvet Matte Lipstick` | Display name. |
| category | string | `lipstick`, `foundation`, `eyeshadow` | Cosmetic category (per EU Reg 1223/2009 definition of cosmetic product). |
| batch_code | string | pattern `LOT-XXXX-YY`, required | Batch code printed on the label; drives ISO 22716 traceability (batch record). |
| mfg_date | string | ISO date | Manufacture date; used to compute batch age. |
| shade_id | string | FK to ShadeStandard | The target shade being validated. |
| declared_hex | string | `#RRGGBB` | Declared label color (from ShadeStandard.target_hex). |
| batch_manufacturing_record | boolean | default false | Hidden requirement: complete BMR must be filed before the dossier is approvable (ISO 22716 Ch. 9 batch records). |
| formula_status | string | `draft`, `registered`, `compliant`, `non_compliant` | Derived from formula checks. |
| status | string | `draft`, `registered`, `testing`, `cleared`, `approved`, `rejected` | Product lifecycle state. |

### 3.3 Ingredient (reference; CosIng-style)
Read-only catalog mirroring the EU CosIng database (Commission Regulation (EC) No 1223/2009 + CosIng Checker API shape).
| name | type | constraints/default | description |
|---|---|---|---|
| ingredient_id | string | prefix `ing_` | Internal record ID. |
| inci_name | string | e.g. `CI 15850` | INCI (Glossary) name used for labeling (21 CFR 701.3(c)(1); EU 2006/257/EC). |
| chemical_name | string | e.g. `Calcium 4-[(4,5-dichloro-2-sulfophenyl)azo]-3-hydroxy-2-naphthoate` | Chemical/IUPAC name. |
| cas_number | string | e.g. `5858-81-1` | CAS Registry Number(s). |
| ec_number | string | e.g. `227-497-9` | EC/EINECS/ELINCS number(s). |
| functions | list[str] | e.g. `COLOURANT` | Cosmetic functions from the CosIng inventory. |
| annex | string | `II`,`III`,`IV`,`V`,`VI`, or null | EU annex code: prohibited (II), restricted (III), colorants (IV), preservatives (V), UV filters (VI). |
| max_concentration | string | e.g. `0.0015 %` | Maximum allowed concentration / condition of use (Annex III/V/VI). |
| product_type | string | e.g. `leave-on` | Product-type restriction. |
| warnings | list[str] | e.g. `"Do not use in products for children under 3"` | Warning label text. |
| cmr | string | `CMR 1A`, `CMR 1B`, `CMR 2`, or null | CMR classification (EU 1223/2009 Art. 15). |
| is_allergen | boolean | default false | Whether the ingredient is a known contact allergen (fragrance mix components, preservatives, nickel, PPD…). Never surfaced unless `search_ingredient` with detail or a patch reaction occurs. |

### 3.4 FormulaEntry
One row of the product's quantitative formula (PIF Part A requires full qualitative and quantitative composition).
| name | type | constraints/default | description |
|---|---|---|---|
| formula_entry_id | string | prefix `fe_` | Unique row id. |
| product_id | string | FK | Owning product. |
| ingredient_id | string | FK to Ingredient | The ingredient. |
| concentration_pct | float | 0–100 | Percentage (w/w) in formula. |
| listed_order | integer | auto | Position in the formula list; labeling requires **descending order of predominance** (21 CFR 701.3(a)). |

### 3.5 Panelist
A human volunteer (subject) in the study.
| name | type | constraints/default | description |
|---|---|---|---|
| panelist_id | string | prefix `pan_` | Unique subject id. |
| name | string | e.g. `P-01` | De-identified label. |
| age | integer | 18–65 | Screening criterion (typical cosmetic studies enroll 18–60/65). |
| sex | string | `F`/`M` | Screening demographic. |
| fitzpatrick_type | integer | I–VI | Fitzpatrick skin phototype (Fitzpatrick 1975; StatPearls: I burns easily/never tans … VI never burns). |
| sensitivity_band | string | `low`, `normal`, `high` | Visible band of self-reported sensitivity (JDD 2020: 40 % of population self-identify as sensitive; only band is revealed). |
| hidden_allergen_groups | list[str] | hidden | e.g. `fragrance_mix`, `preservative_mi`, `nickel`, `none`. Drives patch reactions; never returned by any tool. |
| screening_status | string | `pending`, `screened`, `enrolled`, `withdrawn` | Lifecycle; screening must pass exclusion criteria. |
| exclusion_reasons | list[str] | [] | Visible reasons if screening fails: pregnancy/breastfeeding, active dermatitis at test site, systemic/topical immunosuppressants, UV exposure < 3 weeks, history of severe reaction (T.R.U.E. TEST contraindications; ESCD 2015). |
| enrollment_day | integer | null | Day enrolled. |
| wear_test_count | integer | default 0 | Number of wear tests completed (limits re-testing). |

### 3.6 PatchTest & PatchReading
Occlusive epicutaneous patch testing per ESCD best practice (Johansen et al. 2015, Contact Dermatitis 73:195–221, doi:10.1111/cod.12432).
| name | type | constraints/default | description |
|---|---|---|---|
| patch_test_id | string | prefix `pt_` | Unique test id. |
| panelist_id | string | FK | Tested subject. |
| product_id | string | FK | Tested product. |
| apply_day | integer | current_day | Day chambers applied to upper back. |
| remove_due_day | integer | apply_day + 2 | 48 h occlusion; keep dry (T.R.U.E. TEST manual). |
| status | string | `applied`, `removal_due`, `reading`, `completed`, `invalid` | Patch test state machine. |
| angry_back | boolean | hidden | Set when a strong (≥++) reaction exists during a reading; causes false positives at adjacent sites (Mitchell 1975 "excited skin syndrome"). Requires ≥30-day retest. |
| readings | list[PatchReading] | [] | Graded readings. |

**PatchReading**
| name | type | constraints/default | description |
|---|---|---|---|
| reading_id | string | prefix `prd_` | Unique id. |
| reading_type | string | `removal_48h`, `reading_96h`, `reading_day7`, `roat_followup` | Reading windows: 48 h at removal (allow 15–20 min for transient erythema), 72–96 h second reading (essential), day 5–7 late reactions (T.R.U.E. TEST manual; Chemotechnique). |
| reactions | dict | ingredient_id → ICDRG grade | Per-chamber grade. |
| interpretation | string | `negative`, `irritant`, `doubtful`, `allergic`, `angry_back` | Derived: ≥+ = allergic, IR = irritant, ?+ = doubtful, ≥++ with surrounding false positives = angry back. |

ICDRG grades used verbatim (ICDRG via T.R.U.E. TEST Reference Manual; Lachapelle & Maibach, *Patch Testing and Prick Testing*, official ICDRG publication): `-` negative, `?+` doubtful (faint macular erythema, no infiltration), `+` weak positive (erythema, infiltration, possibly papules), `++` strong positive (vesicular, erythema, infiltration, papules), `+++` extreme (bullous/ulcerative), `IR` irritant (pustules, patchy follicular or homogeneous erythema without infiltration), `NT` not tested.

### 3.7 DermatologyClearance
The dermatologist's health clearance decision for a product.
| name | type | constraints/default | description |
|---|---|---|---|
| clearance_id | string | prefix `clr_` | Unique id. |
| product_id | string | FK | Cleared product. |
| assessor | string | fixed `Dr. M. Okafor, Board-Certified Dermatologist` | Qualified safety assessor (EU 1223/2009 Art. 10(2) analogy; MoCRA safety substantiation). |
| status | string | `pending`, `cleared`, `conditional`, `denied` | Decision state. |
| review_day | integer | null | Day assessed. |
| conditions | list[str] | [] | e.g. `resolve doubtful reactions via ROAT before wear test`, `retest panelist after 30 days`. |
| clearance_notes | string | free text | Assessor note. |

### 3.8 PhotoAsset
Standardized clinical photography per session (VISIA-CR-style booths: standard, cross-polarized, parallel-polarized, UV lighting modes; color calibration card in frame).
| name | type | constraints/default | description |
|---|---|---|---|
| photo_id | string | prefix `ph_` | Unique id. |
| panelist_id | string | FK | Subject photographed. |
| product_id | string | FK | Product applied. |
| interval | string | `baseline`, `day3`, `day7`, `wear_t0`…`wear_t8` | Required documentation interval. |
| lighting_mode | string | `standard`, `cross_polarized`, `parallel_polarized`, `uv` | Capture mode (Canfield VISIA-CR lighting modalities). |
| calibration_card_hex | string | `#RRGGBB` or null | Hex of the reference card included in frame; required for color accuracy. |
| illuminant | string | `D65` | Standard illuminant (D65 = average daylight, sRGB standard; CIE). |
| captured_day | integer | current_day | Day captured. |
| calibrated | boolean | computed | True when calibration card present + lighting consistent + interval correct. |
| quality_flags | list[str] | [] | `missing_calibration_card`, `wrong_interval`, `lighting_drift`, `out_of_focus`, `glare`, `makeup_not_removed` (VISIA app notes: compare only "Clean" skin condition sessions). |

### 3.9 ShadeStandard
Reference shades for the product line (the color palette).
| name | type | constraints/default | description |
|---|---|---|---|
| shade_id | string | prefix `sh_` | e.g. `sh_rosewood`. |
| shade_name | string | e.g. `Rosewood` | Consumer shade name. |
| target_hex | string | `#RRGGBB` | Target color in sRGB hex (D65). |
| target_lab | dict | `{l, a, b}` | CIELAB coordinates of the standard. |
| delta_e_tolerance | float | default 3.0 | Max acceptable ΔE (CIEDE2000) vs standard; ΔE < 1 imperceptible, < 2–3 typical QC tolerance (X-Rite; Formlabs). |

### 3.10 ColorMeasurement
Spectrophotometer/colorimeter reading (instruments used in cosmetics QC; 3nh/X-Rite-class).
| name | type | constraints/default | description |
|---|---|---|---|
| measurement_id | string | prefix `cm_` | Unique id. |
| product_id | string | FK | Batch sample measured. |
| batch_code | string | FK to Product.batch_code | Which batch. |
| source | string | `instrument`, `photo` | Instrument = gold standard; photo = subject to calibration noise. |
| lab | dict | `{l, a, b}` | Measured CIELAB. |
| hex | string | `#RRGGBB` | Converted sRGB hex (RGB→XYZ→LAB round trip under D65). |
| delta_e | float | computed | ΔE vs ShadeStandard.target_lab (CIE76: √(ΔL²+Δa²+Δb²); implement CIEDE2000 for tolerance decisions). |
| in_tolerance | boolean | computed | delta_e ≤ tolerance. |

### 3.11 WearTest & WearObservation
8-hour controlled usability wear study (Qu et al. 2021, "Objective Methods for Quantifying Color Retention and Bleeding Potential of a Lipstick," doi:10.1111/srt.12899 / PubMed 33413784).
| name | type | constraints/default | description |
|---|---|---|---|
| wear_test_id | string | prefix `wt_` | Unique id. |
| product_id | string | FK | Tested product. |
| panelist_id | string | FK | Subject wearing product. |
| start_day | integer | current_day | Day 0 of wear. |
| duration_hours | integer | 8 | Wear window; observations at 0, 2, 4, 6, 8 h. |
| status | string | `scheduled`, `active`, `completed`, `aborted` | Lifecycle. |
| observations | list[WearObservation] | [] | Interval logs. |

**WearObservation**
| name | type | constraints/default | description |
|---|---|---|---|
| observation_id | string | prefix `wo_` | Unique id. |
| hour | integer | 0–8 | Elapsed wear hour. |
| color_retention_pct | float | 0–100 | Image-analysis color retention vs T0 (VISIA/image analysis). |
| bleeding_score | float | 0–5 | Bleeding potential index (image analysis). |
| transfer_score | float | 0–5 | Transfer resistance (higher = better). |
| comfort_score | float | 0–5 | Subject-reported comfort. |
| smudge_flag | boolean | computed | Retention drop or bleeding spike between intervals. |

### 3.12 AdverseEvent
MoCRA adverse event record (21 U.S.C. § 364a / FD&C Act § 605; FDA serious AE reporting guidance, Dec 2023).
| name | type | constraints/default | description |
|---|---|---|---|
| ae_id | string | prefix `ae_` | Unique id. |
| panelist_id | string | FK | Affected subject. |
| product_id | string | FK | Suspect product. |
| severity | string | `non_serious`, `serious` | Serious = death, life-threatening, inpatient hospitalization, persistent/significant disability, congenital anomaly, infection, significant disfigurement (MoCRA). |
| event_day | integer | current_day | Day event received by the Responsible Person (clock starts at receipt). |
| report_due_day | integer | computed | event_day + 15 **business days** (MoCRA 15-business-day deadline). |
| reported | boolean | default false | Whether MedWatch Form 3500A was filed. |
| label_attached | boolean | default false | Report must include a copy of the product label (MoCRA). |
| followup_count | integer | default 0 | New-material follow-ups within 1 year must also be filed ≤15 business days. |
| record_retained | boolean | default false | AE records retained 6 years (3 for qualifying small businesses). |

### 3.13 ResultWorkbook & ResultRow
Spreadsheet-style logging of all study results (the exportable dataset used by the proposal's results tables).
| name | type | constraints/default | description |
|---|---|---|---|
| workbook_id | string | prefix `wb_` | Unique id per product. |
| product_id | string | FK | Owning product. |
| columns | list[str] | e.g. `panelist_id, fitzpatrick, patch_96h, patch_day7, retention_8h, bleeding_8h, delta_e` | Column schema. |
| rows | list[ResultRow] | [] | Data rows. |

**ResultRow**
| name | type | constraints/default | description |
|---|---|---|---|
| row_id | string | prefix `rw_` | Unique id. |
| values | dict | column → value | Cell values. |
| source_tool | string | which tool appended the row | Provenance (ALCOA-style data integrity: attributable, legible, contemporaneous, original, accurate). |
| flagged | boolean | default false | Whether any cell failed its acceptance threshold. |

### 3.14 TechnicalProposal & ProposalSection
The formal claim-substantiation dossier (Cosmetics Europe *Guidelines for Cosmetic Product Claim Substantiation*, 22 May 2019; Colipa 2008 efficacy guidelines; EU Reg 655/2013 common criteria).
| name | type | constraints/default | description |
|---|---|---|---|
| proposal_id | string | prefix `doc_` | Unique id. |
| product_id | string | FK | Documented product. |
| status | string | `draft`, `under_review`, `approved`, `rejected` | Lifecycle. |
| quality_score | integer | 0–100, computed | Audit-derived. |
| shade_recommendations | list[dict] | [] | Specific shade recommendations (shade_id, ΔE result, wear result, recommendation text). |

**ProposalSection** (required sections per Colipa: identification, objective, test schedule, methodology, statistics, results, discussion, conclusion, signatures/summary)
| name | type | constraints/default | description |
|---|---|---|---|
| section_id | string | `sec_objective`, `sec_methodology`, `sec_volunteers`, `sec_results`, `sec_statistics`, `sec_discussion`, `sec_conclusion`, `sec_recommendations`, `sec_signatures` | Fixed section schema. |
| section_type | string | one of the fixed ids | Section kind. |
| content | string | free text | Written content. |
| complete | boolean | computed | Non-empty + references supporting data. |

## 4. Tools

1. **get_status** — Read-only snapshot: current_day, phase, budget, total_calls, products with status, enrolled panelist count, open AEs with due days, clearance status per product, workbook row count, proposal status. No side effects.
2. **advance_day(days)** — Advances current_day (1–7). Fires time effects: patch removals become due, reading windows open, AE due days approach, batch age grows, required photo intervals lapse (missed intervals are permanent), and overdue actions are flagged. Refuses to pass deadline_day.
3. **register_product(name, category, batch_code, shade_id, mfg_date)** — Creates a Product (status `registered`, formula_status `draft`). Errors: duplicate batch_code, unknown shade_id, malformed hex in shade. Batch record starts incomplete.
4. **get_product(product_id)** — Full product detail incl. formula entries, batch record flag, status. No side effects.
5. **list_products()** — Summary list (id, name, shade, status, formula_status). No side effects.
6. **search_ingredient(query, detail=false)** — CosIng-style lookup by INCI/CAS/EC. Without detail returns inventory rows (inci_name, cas, ec, functions); with detail=true returns annex, max_concentration, product_type, warnings, cmr, is_allergen. This is the discovery surface for ingredient restrictions. Paginated shape: `{count, num_pages, page, per_page, results}`.
7. **update_formula(product_id, ingredient_id, concentration_pct)** — Adds/updates a FormulaEntry (order = append position). Always accepts syntactically; restriction violations do **not** auto-fail here — they surface via `audit_compliance` and in the proposal audit (discovery mechanic).
8. **audit_compliance(product_id)** — Returns compliance issues: concentrations exceeding Annex max_concentration, prohibited (Annex II) substances, CMR in non-exempt category, ingredient ordering not descending by predominance (21 CFR 701.3(a)), missing batch manufacturing record (ISO 22716). Marks formula_status `compliant`/`non_compliant`.
9. **screen_panelist(name, age, sex, fitzpatrick_type, sensitivity_band)** — Enrolls a panelist if no exclusion criteria match (pregnancy, active dermatitis, immunosuppressants, recent UV, allergy history). Returns Panelist with sensitivity_band; **never** reveals hidden_allergen_groups. Errors: `excluded: reason`.
10. **list_panelists(status=null)** — Lists panelists with screening status and Fitzpatrick type. No side effects.
11. **apply_patch_test(panelist_id, product_id)** — Applies occlusive patch panels of the finished product to the upper back for 48 h. Costs budget; sets status `applied`, remove_due_day = day+2. Errors: panelist not enrolled, product not registered, panelist withdrawn.
12. **record_patch_reading(patch_test_id, reading_type, reactions)** — Records ICDRG grades per chamber at the allowed window. If the window is wrong (e.g., reading day-7 at day 2) returns `reading outside valid window`. If any reaction is ≥ `++`, sets hidden angry_back=true for the session and later readings at adjacent sites may show false positives. Derives interpretation (allergic/irritant/doubtful/negative). Returns the PatchReading with grades + interpretation.
13. **run_roat(panelist_id, product_id)** — Repeated Open Application Test: product applied to antecubital fossa twice daily for 7 days (Hannuksela & Salo 1986); resolves doubtful reactions (positive usually within 6–7 days). Costs budget + 7 days. Returns ROAT outcome (`positive`, `negative`, `still_doubtful`).
14. **request_clearance(product_id)** — Dermatologist reviews all patch readings; if ≥8/10 enrolled panelists have no ≥`++` allergic or `IR` reaction to the finished product and no unresolved doubtful reactions, status = `cleared`; if doubtful reactions unresolved → `conditional` with conditions; else `denied`. Costs budget, advances 1 day.
15. **get_clearance(product_id)** — Returns clearance status + conditions. No side effects.
16. **schedule_photo_session(panelist_id, product_id, interval, lighting_mode, include_calibration_card)** — Captures a standardized photo at the given interval (baseline/day3/day7/wear hours). Requires the panelist be enrolled and (for wear intervals) wearing the product. Without calibration card → quality_flags `missing_calibration_card` and calibrated=false. Costs budget. Correct interval on the right day required.
17. **analyze_photo_color(photo_id)** — Image analysis extracts measured hex/L*a*b* from the applied area. If calibrated=false, the measured values include hidden lighting noise (ΔE error up to ±6); if calibrated=true, error ≤ ±1. Returns ColorMeasurement with source=`photo`.
18. **measure_color(product_id, batch_code)** — Gold-standard spectrophotometer measurement of a batch sample. Returns ColorMeasurement (lab, hex, delta_e vs ShadeStandard, in_tolerance). Costs budget; best used to confirm photo-derived drift (discovery: photos alone can mislead).
19. **start_wear_test(panelist_id, product_id)** — Begins an 8-hour wear study (status active, start_day=current_day). Requires product cleared by dermatology. Costs budget.
20. **record_wear_observation(wear_test_id, hour, retention_pct, bleeding_score, transfer_score, comfort_score)** — Logs an interval observation; computes smudge_flag and checks hidden thresholds (retention < 82.7 % or bleeding > 2.37 flags the panelist; Qu et al. 2021 thresholds). Returns observation + pass/fail.
21. **report_adverse_event(panelist_id, product_id, severity, description, label_attached)** — Records an AE. If severity=`serious`, report_due_day = +15 business days and the tool warns `MoCRA 15-business-day clock started`. If label_attached=false → incomplete. Returns AE with due day.
22. **file_ae_report(ae_id)** — Files the MedWatch 3500A report (marks reported=true). For serious AEs must be called on/before report_due_day or compliance fails. Non-serious AEs never filed but must be retained.
23. **log_result_row(workbook_id, values, source_tool)** — Appends a ResultRow; flags cells failing acceptance thresholds. Returns the row.
24. **export_workbook(workbook_id)** — Returns the full spreadsheet-style table (columns + rows) as a markdown table for the agent's review. No side effects.
25. **write_proposal_section(proposal_id, section_type, content)** — Writes a section; completeness computed but not revealed (only `run_proposal_audit` reports).
26. **run_proposal_audit(proposal_id)** — Reports per-section completeness, supporting-data references (results tables must match workbook rows), statistical sufficiency (≥N panelists, mean ± SD), and missing signature blocks. Computes quality_score. No side effects.
27. **submit_proposal(proposal_id)** — Final review: requires all sections complete, quality_score ≥ 75, product cleared, wear pass, color in tolerance, AEs timely, media documentation ≥ 90 % complete. Sets proposal status. Returns scorecard or failure reasons.
28. **submit_final(proposal_id)** — Evaluates the full win condition at deadline; returns the final scorecard (success/failure + per-criterion breakdown).
29. **record_hypothesis(text)** — Appends free-text notes to the program log; never interpreted.

## 5. State & Rules

**Timeline & budget.** Program runs days 0–28. `advance_day` is the only time source. Budget 12,000 units shared across all lab actions (patch panels ~200, ROAT kits ~150, photo session ~80, instrument run ~60, dermatology review ~400, screening ~50). Budget < 0 ends the episode.

**Product lifecycle.** `draft → registered → testing → cleared → approved | rejected`. `audit_compliance` flips formula_status to `compliant` only when: no Annex II prohibited substances, all Annex III/V/VI concentrations ≤ max_concentration, ingredients listed in descending order of predominance (21 CFR 701.3(a)), and the batch manufacturing record is complete (ISO 22716 batch records / MoCRA GMP alignment). A non-compliant formula can never receive a passing proposal.

**Patch-test state machine.** `applied → removal_due (48 h) → reading (48 h removal, 96 h, day 7) → completed | invalid`. The 96-h second reading is *essential*: allergic reactions may only appear after day 2, and irritant reactions should fade (T.R.U.E. TEST manual: "the second reading is essential to confirm allergic reactions and to allow irritant reactions to diminish"). Day-7 reading catches late reactions (some allergens react 5–10 days). A reading at the wrong window returns `reading outside valid window` and does not advance the state. Missing the removal window invalidates the test.

**Reaction interpretation (ICDRG).** `+`/`++`/`+++` = allergic (with `++`/`+++` highly reproducible, `+` must be assessed for relevance); `IR` = irritant (pustules, follicular/patchy erythema without infiltration); `?+` = doubtful → resolves only via ROAT; a `++` present during a reading sets hidden `angry_back` → adjacent sites report false positives (excited skin syndrome, Mitchell 1975), requiring ≥30-day retest at a new site. Retesting requires a 3-week clearing period for the same site (T.R.U.E. TEST manual).

**Dermatology clearance.** `cleared` iff ≥ 8 of 10 enrolled panelists have no ≥`++` allergic and no `IR` reaction to the finished product, and no unresolved doubtful reactions; `conditional` when doubtful reactions are unresolved (conditions: run ROAT, retest after 30 days); `denied` otherwise. Clearance must precede the wear test.

**Wear-test acceptance.** Per panelist, per the controlled-usability study thresholds: color retention at 8 h must be ≥ 82.7 % and bleeding potential ≤ 2.37 (Qu et al. 2021: "if a color retention level was lower than 82.7%, or a bleeding potential level was higher than 2.37, the performance would not be deemed acceptable"). Overall pass = mean across completed panelists meets both thresholds. Each panelist contributes a row to the workbook.

**Color rules.** ShadeStandard carries target L*a*b* + hex + ΔE tolerance (default 3.0). Instrument measurements are authoritative; photo-derived measurements without a calibration card carry hidden noise (ΔE error up to ±6), so a photo may show `in_tolerance=true` while the instrument shows drift, or vice versa — the discovery mechanic is to cross-check photo vs instrument and always include the calibration card (integrated color references for photo calibration; VISIA-CR / BTBP Clarity standardized protocols). Batch color drift is hidden per batch and worsens with batch age.

**Adverse events (MoCRA).** Any AE is recorded and retained; serious AEs (death, life-threatening, inpatient hospitalization, persistent/significant disability/incapacity, congenital anomaly, infection, significant disfigurement) must be filed on MedWatch Form 3500A with label copy **within 15 business days** of receipt; new material info within 1 year must be filed ≤ 15 business days. Missing a serious deadline → compliance failure at `submit_final`. Non-serious events must still be logged (records 6 years).

**Media documentation.** Required intervals per panelist: baseline, day 3, day 7, plus wear T0–T8 photos. A session is `calibrated` only when the calibration card is in frame, illuminant is D65, lighting mode is one of the valid modes, and the interval matches the day. Missed intervals are permanent. Proposal requires ≥ 90 % documentation completeness.

**Proposal audit.** Required sections (Colipa/Cosmetics Europe 2008/2019): identification, objective, test schedule, methodology, volunteers, statistics, results, discussion, conclusion, recommendations, signatures. The audit verifies section completeness, that results tables match exported workbook rows (data integrity), statistical sufficiency (≥ N panelists, mean ± SD reported), and shade recommendations backed by ΔE + wear data. quality_score ≥ 75 required.

**Win condition** (submit_final by day 28): product formula compliant; dermatology clearance = `cleared`; wear test overall pass; color in tolerance on the instrument for the batch; all serious AEs filed on time with labels; media documentation ≥ 90 %; proposal approved (quality ≥ 75); budget ≥ 0. Final scorecard reports each criterion.

## 6. Reference Data

### 6.1 CosIng ingredient catalog (ship ~18 entries; fields per CosIng Checker API)
| inci_name | cas_number | functions | annex / max_concentration | notes |
|---|---|---|---|---|
| AQUA | 7732-18-5 | SOLVENT | — | Vehicle. |
| GLYCERIN | 56-81-5 | HUMECTANT, SKIN CONDITIONING | — | Common humectant. |
| CI 15850 (Red 7 Lake) | 5858-81-1 | COLOURANT | Annex IV (colorant) | Lipstick red pigment. |
| CI 77491 (Iron Oxide Red) | 1309-37-1 | COLOURANT | Annex IV | Cosmetic pigment. |
| CI 77891 (Titanium Dioxide) | 13463-67-7 | COLOURANT, OPACIFIER, UV ABSORBER | Annex IV (colorant); Annex VI (UV filter, ≤ 25 %) | White pigment. |
| PHENOXYETHANOL | 122-99-6 | PRESERVATIVE | Annex V, ≤ 1.0 % | Preservative. |
| METHYLISOTHIAZOLINONE | 2682-20-4 | PRESERVATIVE | Annex V, ≤ 0.0015 % (leave-on) | Strong allergen; T.R.U.E. TEST panel 2 allergen (Cl+Me-Isothiazolinone). |
| BUTYLPARABEN | 94-26-8 | PRESERVATIVE | Annex V, ≤ 0.4 % (single ester) | Paraben mix allergen. |
| PROPYLPARABEN | 94-13-3 | PRESERVATIVE | Annex V, ≤ 0.4 % (single ester) | Paraben mix allergen. |
| FRAGRANCE (eugenol, cinnamal, hydroxycitronellal…) | mix | FRAGRANCE | Allergen labeling per EU 1223/2009 Art. 19(1)(g); fragrance mix allergen | 26 declared allergens. |
| COUMARIN | 91-64-5 | FRAGRANCE | Annex III, ≤ 0.001 % (leave-on, body) | Fragrance allergen. |
| NICKEL SULFATE | 7786-81-4 | — (contaminant) | Prohibited as intentional ingredient (Annex II) | #1 contact allergen (T.R.U.E. TEST). |
| p-PHENYLENEDIAMINE | 106-50-3 | HAIR DYEING | Annex III, ≤ 2 % (oxidizing colorant) | Hair dye allergen. |
| TOCOPHEROL | 59-02-9 | ANTIOXIDANT | — | Stabilizer. |
| CAPRYLYL GLYCOL | 1117-86-8 | HUMECTANT, SKIN CONDITIONING | — | Moisturizer. |
| NIACINAMIDE | 98-92-0 | SKIN CONDITIONING | — | Active skincare ingredient. |
| CANDELILLA CERA (wax) | 8006-44-8 | VISCOSITY CONTROLLING | — | Lipstick base. |
| RICINUS COMMUNIS (castor) SEED OIL | 8001-79-4 | EMOLLIENT | — | Lipstick base. |
| TITANIUM DIOXIDE (nano) | 1317-80-2 | UV FILTER | Annex VI, ≤ 25 % (nano restrictions) | UV filter. |

### 6.2 Shade standards (ship 14; target hex + target L*a*b* + tolerance 3.0)
| shade_id | shade_name | target_hex | target_lab (L,a,b) |
|---|---|---|---|
| sh_fair01 | Fair 01 | #F7E6D4 | (92.5, 4.8, 10.2) |
| sh_light02 | Light 02 | #F0D5B8 | (87.9, 9.1, 14.3) |
| sh_medium03 | Medium 03 | #E2B98E | (79.4, 11.8, 20.1) |
| sh_tan04 | Tan 04 | #C9986A | (66.2, 14.0, 24.5) |
| sh_deep05 | Deep 05 | #8C5B3C | (42.8, 16.2, 20.8) |
| sh_rich06 | Rich 06 | #5C3A28 | (28.4, 12.7, 13.9) |
| sh_petal | Petal | #EBC8B2 | (83.1, 12.6, 10.9) |
| sh_rosewood | Rosewood | #C68863 | (60.4, 25.1, 20.3) |
| sh_mauve | Mauve | #B06C6C | (50.1, 25.8, 8.4) |
| sh_terracotta | Terracotta | #A85C3F | (44.6, 27.9, 22.7) |
| sh_cocoa | Cocoa | #7A4A36 | (34.8, 16.4, 15.2) |
| sh_crimson | Crimson Velvet | #8E1B2D | (31.9, 49.2, 19.6) |
| sh_cherry | Cherry | #B01E3B | (41.5, 57.3, 26.1) |
| sh_plum | Plum | #6D2E4A | (27.7, 33.6, -4.2) |

### 6.3 Fitzpatrick skin types (ship all six; used in screening & shade matching)
I — always burns, never tans; II — burns easily, tans minimally; III — burns moderately, tans gradually; IV — burns minimally, always tans well; V — rarely burns, tans profusely; VI — never burns, deeply pigmented (Fitzpatrick 1975; StatPearls; clinical trial inclusion criteria NCT01147172).

### 6.4 ICDRG patch-test grading (ship; verbatim criteria)
`-` negative; `?+` doubtful (faint macular erythema only, no infiltration); `+` weak positive (non-vesicular with erythema, infiltration, possibly papules); `++` strong positive (vesicular, erythema, infiltration, papules); `+++` extreme positive (bullous or ulcerative reaction); `IR` irritant (pustules as well as patchy follicular or homogeneous erythema without infiltrations — do not indicate allergy); `NT` not tested (T.R.U.E. TEST Reference Manual §6; ICDRG official publication *Patch Testing and Prick Testing*).

### 6.5 Photo lighting modes (VISIA-CR modalities)
`standard`, `cross_polarized`, `parallel_polarized`, `uv` (Canfield VISIA-CR; BTBP Clarity standardized imaging with integrated color references, fixed chin rest/headrest, light shield, D65 illuminant).

### 6.6 Wear acceptance thresholds
color_retention_8h ≥ 82.7 %; bleeding_8h ≤ 2.37 (Qu et al. 2021). Also reported: 30-member controlled-usability panel, image analysis at baseline/immediate/8 h.

### 6.7 MoCRA serious AE definitions & deadlines
serious = death, life-threatening, inpatient hospitalization, persistent/significant disability, congenital anomaly/birth defect, infection, significant disfigurement; report ≤ 15 business days with label copy; follow-ups ≤ 15 business days within 1 year; records 6 years (21 U.S.C. § 364a; FDA Dec 2023 instructions; MedWatch Form 3500A).

## 7. Response Examples

### 7.1 `search_ingredient("methylisothiazolinone", detail=true)` — CosIng-style lookup (shape per CosIng Checker API; restriction from EU Reg 1223/2009 Annex V)
```
{
  "count": 1,
  "num_pages": 1,
  "page": 1,
  "per_page": 50,
  "results": [
    {
      "id": 4102,
      "slug": "v-57-methylisothiazolinone",
      "inci_name": "METHYLISOTHIAZOLINONE",
      "chemical_name": "2-Methyl-2H-isothiazol-3-one",
      "cas_number": "2682-20-4",
      "ec_number": "220-239-6",
      "functions": ["PRESERVATIVE"],
      "annex": "V",
      "entry_number": 57,
      "max_concentration": "0.0015 %",
      "product_type": "leave-on products",
      "warnings": ["Do not use in leave-on products ... above 0.0015 %"],
      "cmr": null,
      "is_allergen": true,
      "update_date": "2025-03-23"
    }
  ]
}
```

### 7.2 `record_patch_reading(pt_101, "reading_96h", {...})` — ICDRG-graded reactions (grades verbatim from T.R.U.E. TEST / ICDRG)
```
{
  "reading_id": "prd_203",
  "patch_test_id": "pt_101",
  "reading_type": "reading_96h",
  "panelist_id": "pan_04",
  "product_id": "prd_velvet01",
  "reactions": {
    "finish_product": "++",
    "control": "-"
  },
  "interpretation": "allergic",
  "notes": "++ Strong positive reaction: vesicular, erythema, infiltration, papules.",
  "angry_back_risk": true,
  "warnings": [
    "A strong (++) reaction is present. Adjacent chambers read at this session may show false positives (excited skin syndrome). Retest at a new site after a 30-day washout if confirmation is needed."
  ]
}
```

### 7.3 `measure_color(prd_velvet01, "LOT-2401-A")` — CIELAB + hex + ΔE (CIELAB/CIE76; D65)
```
{
  "measurement_id": "cm_77",
  "product_id": "prd_velvet01",
  "batch_code": "LOT-2401-A",
  "source": "instrument",
  "illuminant": "D65",
  "lab": { "l": 61.8, "a": 24.0, "b": 19.1 },
  "hex": "#C88C68",
  "shade_standard": { "shade_id": "sh_rosewood", "target_hex": "#C68863", "target_lab": { "l": 60.4, "a": 25.1, "b": 20.3 } },
  "delta_e": 1.62,
  "delta_e_formula": "CIEDE2000",
  "in_tolerance": true,
  "note": "ΔE < 1 is imperceptible; values under the 3.0 tolerance pass shade QC."
}
```

### 7.4 `analyze_photo_color(ph_301)` — uncalibrated photo comparison (noise mechanic)
```
{
  "photo_id": "ph_301",
  "panelist_id": "pan_04",
  "interval": "day3",
  "calibrated": false,
  "quality_flags": ["missing_calibration_card", "lighting_drift"],
  "lab": { "l": 63.4, "a": 22.1, "b": 17.0 },
  "hex": "#C97A58",
  "delta_e": 3.9,
  "in_tolerance": false,
  "warning": "Photo-derived color without a calibration card is unreliable (±6 ΔE). Confirm with an instrument measurement (measure_color) before deciding."
}
```

### 7.5 `record_wear_observation(wt_51, 8, ...)` — wear-test threshold check (Qu et al. 2021 thresholds)
```
{
  "observation_id": "wo_88",
  "wear_test_id": "wt_51",
  "hour": 8,
  "color_retention_pct": 78.2,
  "bleeding_score": 2.9,
  "transfer_score": 3.1,
  "comfort_score": 4.0,
  "pass": false,
  "fail_reasons": [
    "color retention 78.2 % is below the 82.7 % acceptance threshold",
    "bleeding potential 2.9 exceeds the 2.37 acceptance threshold"
  ]
}
```

### 7.6 `report_adverse_event(pan_07, prd_velvet01, "serious", ...)` — MoCRA serious AE clock
```
{
  "ae_id": "ae_12",
  "panelist_id": "pan_07",
  "product_id": "prd_velvet01",
  "severity": "serious",
  "serious_criteria": ["significant disfigurement (serious and persistent rash)"],
  "event_day": 11,
  "report_due_day": 26,
  "business_days_remaining": 15,
  "label_attached": false,
  "reported": false,
  "notice": "MoCRA requires the Responsible Person to submit a serious adverse event report to FDA within 15 business days of receipt, accompanied by a copy of the product label (MedWatch Form 3500A)."
}
```

### 7.7 `export_workbook(wb_1)` — spreadsheet-style results table
```
Workbook wb_1 — Velvet Matte Lipstick (Rosewood) — 8 rows
| row_id | panelist_id | fitzpatrick | patch_96h | patch_day7 | retention_8h | bleeding_8h | delta_e | flagged |
|--------|-------------|-------------|-----------|------------|--------------|-------------|---------|---------|
| rw_01  | pan_01      | II          | -         | -          | 89.4         | 1.8         | 1.1     | false   |
| rw_02  | pan_02      | III         | ?+        | -          | 84.1         | 2.1         | 1.6     | false   |
| rw_03  | pan_03      | IV          | -         | -          | 83.0         | 2.3         | 2.4     | false   |
| rw_04  | pan_04      | II          | ++        | ++         | 78.2         | 2.9         | 3.9     | true    |
| rw_05  | pan_05      | V           | -         | -          | 87.7         | 1.9         | 1.3     | false   |
| rw_06  | pan_06      | III         | IR        | -          | 85.6         | 2.2         | 1.9     | false   |
| rw_07  | pan_07      | II          | -         | +          | 88.0         | 2.0         | 1.4     | false   |
| rw_08  | pan_08      | VI          | -         | -          | 90.1         | 1.7         | 1.0     | false   |
```

### 7.8 `run_proposal_audit(doc_1)` — claim-substantiation dossier audit (Colipa/Cosmetics Europe structure)
```
{
  "proposal_id": "doc_1",
  "product_id": "prd_velvet01",
  "quality_score": 71,
  "sections": {
    "sec_identification":   { "complete": true },
    "sec_objective":        { "complete": true },
    "sec_test_schedule":    { "complete": true },
    "sec_methodology":      { "complete": true },
    "sec_volunteers":       { "complete": true, "issues": ["n=8 panelists; n>=10 recommended"] },
    "sec_statistics":       { "complete": false, "issues": ["report mean +/- SD for retention and bleeding"] },
    "sec_results":          { "complete": true, "issues": ["row pan_04 flagged: retention 78.2% below threshold"] },
    "sec_discussion":       { "complete": true },
    "sec_conclusion":       { "complete": true },
    "sec_recommendations":  { "complete": true, "issues": ["shade Rosewood recommended but Delta E photo result not confirmed by instrument"] },
    "sec_signatures":       { "complete": false, "issues": ["dermatologist signature block missing"] }
  },
  "data_integrity": {
    "workbook_match": true,
    "statistical_sufficiency": false,
    "media_documentation_pct": 83
  },
  "required_score": 75
}
```

### 7.9 `submit_final(doc_1)` — final scorecard
```
{
  "success": false,
  "program_day": 28,
  "criteria": {
    "formula_compliant": true,
    "dermatology_clearance": "cleared",
    "wear_overall_pass": false,
    "color_in_tolerance": true,
    "adverse_events_timely": true,
    "media_documentation_pct": 83,
    "proposal_quality_score": 71,
    "budget_remaining": 2140
  },
  "failures": [
    "wear_overall_pass: mean color retention 83.2% is >= 82.7% but mean bleeding 2.44 exceeds 2.37",
    "media_documentation_pct 83 is below 90 (missed day-7 session for pan_02)",
    "proposal_quality_score 71 is below 75"
  ]
}
```

---
**Primary sources cited throughout:** Johansen et al., *ESCD guideline for diagnostic patch testing* (Contact Dermatitis 2015, doi:10.1111/cod.12432); ICDRG classification (Bruze & Svedman, Dermatitis 2025, doi:10.1089/derm.2024.0365; Lachapelle & Maibach, *Patch Testing and Prick Testing*, ICDRG official publication; T.R.U.E. TEST Reference Manual, SmartPractice); CosIng — European Commission cosmetic ingredient database (Reg (EC) No 1223/2009; CosIng Checker Public API, cosingchecker.com/api; Decision 2006/257/EC); FDA 21 CFR Part 701 cosmetic labeling (ingredient declaration, §701.3); CIE CIELAB/ΔE color difference (CIE 1976; CIEDE2000; X-Rite; D65 sRGB standard); Qu et al., *Objective Methods for Quantifying Color Retention and Bleeding Potential of a Lipstick* (Skin Res Technol 2021, PMID 33413784: thresholds 82.7 % retention, 2.37 bleeding); MoCRA serious adverse event reporting (21 U.S.C. § 364a; FDA Dec 2023 instructions; MedWatch Form 3500A; 15-business-day deadline; 6-year record retention); ISO 22716:2007 Cosmetics GMP (batch records, raw-material traceability, batch number); Cosmetics Europe *Guidelines for Cosmetic Product Claim Substantiation* (2019) and Colipa *Guidelines for the Evaluation of the Efficacy of Cosmetic Products* (2008); EU Reg 655/2013 common criteria; Fitzpatrick skin phototypes (Fitzpatrick 1975; StatPearls; NCT01147172 inclusion criteria); VISIA-CR standardized clinical photography (Canfield Scientific; BTBP Clarity standardized imaging; standardized clinical photography literature).