# 1. Direction

**FormulaDesk** — a cosmetic product-development review environment that pairs a *cosmetic chemist collaborator* (structured INCI evaluation of claims like fragrance-free, barrier-friendly, and non-comedogenic, producing timestamped, provenance-backed review notes for filing into a PIF-style dossier) with a *shade-comparison studio* (swatching foundation shades against a spectrophotometer-calibrated reference library, photographing comparison grids, and storing annotated images with undertone-drift metadata). It fills the R&D/formulation-to-claims-substantiation gap upstream of the existing beauty-business (GlowDesk) and beauty-content (CreatorStudio) environments: nothing in the catalogue covers cosmetic *product development*, ingredient-level claim evaluation, or shade color science.

# 2. Overview

FormulaDesk models the regulatory-adjacent product-development loop of a cosmetics brand: an agent (product developer / responsible person) submits formulations as ordered INCI ingredient lists with marketing claims, a simulated cosmetic chemist decodes each list against ingredient reference data (functions, comedogenicity, irritancy, allergen membership, barrier contributions — modeled on INCI-decoding APIs such as Dermalytics `POST /v1/analyze` and INCIDecoder's `decode_inci`) and returns per-claim verdicts as timestamped review notes. Notes become legally usable evidence only when filed into a dossier with valid provenance (hash over note content, formula snapshot, ingredient-data version, timestamp, chemist id) — mirroring the Product Information File (PIF) retention and claims-substantiation rules of EU Regulation 1223/2009 and 655/2013. In parallel, the shade studio lets the agent swatch foundation shades against a reference library of CIELAB-calibrated shades, photograph the comparison grid (Google-Vision-style dominant-color extraction), annotate cells, and compute undertone-drift metadata by re-photographing after time advances (CIEDE2000 ΔE and hue-angle shift). Success requires all claims substantiated (chemist-approved verdicts filed), all shade grids annotated and drift-filed, and a complete dossier before the deadline under a review-credit budget. Hidden mechanics (per-ingredient barrier/comedogenicity/allergen attributes, per-shade oxidation drift) must be discovered by iterating formulas, re-reviewing, and re-photographing.

# 3. Entities

## Studio
Purpose: global workspace state, budgets, clock, and win metrics.
| field | type | constraints / default | description |
|---|---|---|---|
| `studio_id` | string | fixed `formuladesk-001` | Identifier. |
| `day` | integer | 1..30, default 1 | Current working day; advanced by `advance_time`. Drives oxidation, deadlines, PIF clock. |
| `deadline_day` | integer | default 20 | Day by which the dossier must be complete. |
| `total_calls` | integer | 0..call_limit, default 0 | Cumulative tool calls. |
| `call_limit` | integer | default 250 | Hard cap; run ends in loss when reached. |
| `review_credits` | integer | default 40 | Remaining credits; consumed by `request_review`, `photograph_grid`, `analyze_image_colors`, `compute_undertone_drift`. Mirrors the per-call credit model of Dermalytics (`credits_remaining`) and INCIDecoder (1 credit/call). |
| `budget` | float | default 5000.0 | USD budget for lab/test costs (patch tests, spectrophotometry). |
| `dossier_completeness` | float | 0..1 | Fraction of required filings present in the Dossier (visible). |
| `reputation` | float | 0..100, default 50 | Brand trust; falls on provenance warnings, unsubstantiated claims filed. |
| `is_active` | boolean | default true | False after win/loss declared. |

## Ingredient
Purpose: the INCI reference record the chemist decodes against. Modeled on Dermalytics `GET /v1/ingredients/{name}` (severity, comedogenicity 0–5, irritancy 0–5, functions, cas_no, ec_no), INCIDecoder ratings, and EU CosIng fields (INCI name, CAS/EC, function, Annex restriction, max concentration).
| field | type | constraints / default | description |
|---|---|---|---|
| `ingredient_id` | string | e.g. `ing_niacinamide` | Identifier. |
| `inci_name` | string | INCI name, e.g. `Niacinamide` | Canonical label name (Article 19(1)(g) 1223/2009 declaration uses INCI names). |
| `common_name` | string | e.g. `Vitamin B3` | Trade/common alias. |
| `category` | string | one of `humectant`, `emollient`, `surfactant`, `preservative`, `solvent`, `fragrance`, `pigment`, `film_former`, `occlusive`, `active`, `thickener` | Cosmetic function class (CosIng function list). |
| `functions` | list[string] | e.g. `["antioxidant","brightening"]` | Declared functions (Dermalytics/INCI API `functions`). |
| `cas_number` | string | e.g. `98-92-0` | CAS RN (CosIng). |
| `ec_number` | string | e.g. `202-700-3` | EC/EINECS number (CosIng). |
| `severity` | string | `safe` \| `low_risk` \| `moderate_risk` \| `high_risk` | Four-level severity label (Dermalytics severity enum). |
| `comedogenicity` | integer | 0–5, hidden | Pore-clogging rating on the INCIDecoder 0–5 scale; drives `non_comedogenic` verdicts. |
| `irritancy` | integer | 0–5, hidden | Irritancy on the INCIDecoder 0–5 scale; drives `sensitive_skin` verdicts. |
| `is_fragrance_allergen` | boolean | hidden until flagged | True for the 26 Annex III entries 67–92 (and 2023/1545 additions) with individual labeling obligations. |
| `allergen_inci` | string | nullable | The exact allergen name to declare when above threshold, e.g. `Linalool`. |
| `allergen_cas` | string | nullable | CAS of the allergen, e.g. `78-70-6`. |
| `annex_status` | string | `none` \| `II` \| `III` \| `IV` \| `V` \| `VI` | CosIng regulatory Annex: II prohibited, III restricted, IV colorants, V preservatives, VI UV filters. |
| `max_concentration` | float | nullable, % | Annex III max concentration where restricted (CosIng). |
| `barrier_score` | float | -5..+5, hidden | Contribution to stratum-corneum barrier function; drives `barrier_friendly` verdicts. |
| `oxidation_drift_rate` | float | 0..1, hidden | Per-day Lab shift magnitude after swatch application; drives undertone drift. |
| `undertone_bias` | string | hidden | `warm` \| `cool` \| `neutral` direction of oxidation shift. |
| `is_oxidant_pigment` | boolean | hidden | True for iron-oxide pigments that oxidize warm/orange. |

## Formula
Purpose: a product under review — an ordered INCI declaration plus claims.
| field | type | constraints / default | description |
|---|---|---|---|
| `formula_id` | string | e.g. `frm_001` | Identifier. |
| `name` | string | e.g. `Lumière Hydra Serum` | Product name. |
| `brand` | string | e.g. `Lumière` | Brand. |
| `product_type` | string | `leave_on` \| `rinse_off` | Determines allergen threshold (0.001% vs 0.01%) per Annex III 1223/2009. |
| `ingredients` | list[dict] | `[{ingredient_id, percent}]`, ordered | The INCI list in descending declaration order (labeling order per Art. 19). |
| `claim_ids` | list[string] | 1..4 claims | Claims the brand wants substantiated. |
| `status` | string | `draft` \| `submitted` \| `under_review` \| `reviewed` \| `approved` \| `rejected` \| `filed` | Lifecycle (see State & Rules). |

## Claim
Purpose: a marketing claim to substantiate (Regulation 655/2013 common criteria; claims categories per SG Systems glossary / KosmetikOn).
| field | type | constraints / default | description |
|---|---|---|---|
| `claim_id` | string | e.g. `clm_fragrance_free` | Identifier. |
| `text` | string | e.g. `"Fragrance-free"` | Claim wording (must be truthful, evidential-support criterion). |
| `category` | string | `fragrance_free` \| `barrier_friendly` \| `non_comedogenic` \| `sensitive_skin` \| `hypoallergenic` \| `dermatologically_tested` \| `long_wear` | Claim class; each maps to a hidden evaluation rule. |
| `requires_test_evidence` | boolean | default false | True for `sensitive_skin`/`hypoallergenic`/`dermatologically_tested`: an extra paid patch-test (`HRIPT`-style) evidence note is required (655/2013 evidential support; COLIPA methods). |

## Review
Purpose: a chemist evaluation job on a formula snapshot. Output shape mirrors Dermalytics `POST /v1/analyze` (per-ingredient rows + aggregate `safety_status`) plus per-claim verdicts.
| field | type | constraints / default | description |
|---|---|---|---|
| `review_id` | string | e.g. `rev_001` | Identifier. |
| `formula_id` | string | FK | Formula under review; snapshot of ingredients/percent at request time is stored. |
| `review_type` | string | `ingredient_safety` \| `fragrance` \| `barrier` \| `comedogenic` \| `claims_pack` \| `undertone` | Evaluation focus. |
| `status` | string | `queued` \| `in_progress` \| `completed` \| `failed` | Chemist job lifecycle. |
| `requested_day` | integer | day of submission | Timestamp for provenance. |
| `completed_day` | integer | nullable | Day the chemist finished. |
| `chemist_id` | string | `chem_lina` (fixed) | The chemist collaborator's identity (signature for provenance). |
| `verdicts` | dict | per-claim pass/fail | `{claim_id: {passed, confidence, evidence_type}}`. |
| `safety_status` | string | `safe` \| `review` \| `high_risk` | Aggregate formula-level status (Dermalytics `safety_status`). |
| `ingredient_rows` | list[dict] | see Response Examples | Per-ingredient matched rows (name, found, severity, comedogenicity, irritancy, cas_no, …). |
| `notes` | list[string] | note_ids | ReviewNotes produced. |

## ReviewNote
Purpose: the timestamped, provenance-backed output for filing (PIF evidence; ALCOA data integrity / document-control audit trail).
| field | type | constraints / default | description |
|---|---|---|---|
| `note_id` | string | e.g. `note_001` | Identifier. |
| `review_id` | string | FK | Owning review. |
| `chemist_id` | string | `chem_lina` | Signing chemist. |
| `timestamp` | string | ISO-8601 | Generation time; part of the provenance hash. |
| `section` | string | `claim` \| `ingredient` \| `formulation` \| `recommendation` | Note category. |
| `body` | string | free text | Chemist's evaluation text. |
| `severity` | string | `info` \| `warning` \| `critical` | Signal level. |
| `provenance_hash` | string | sha256 hex, computed at creation | `sha256(canonical_json(note content, formula snapshot, ingredient_data_version, timestamp, chemist_id))`. |
| `ingredient_data_version` | string | e.g. `cosing-2024.1` | Version of the ingredient reference data used (CosIng is updated continuously; the EC notes CosIng is informative and no legal value). |
| `filed` | boolean | default false | Set true by `file_note`. |
| `filed_day` | integer | nullable | Day filed. |
| `dossier_id` | string | nullable | Dossier containing the filed note. |

## Shade
Purpose: a foundation shade with colorimetry. Modeled on the MAC letter system (W/NW/N/NC/C), ITA depth classes, and CIELAB reference measurement (Polite Society measures each shade on a professional spectrophotometer).
| field | type | constraints / default | description |
|---|---|---|---|
| `shade_id` | string | e.g. `shd_nc15` | Identifier. |
| `product_line` | string | e.g. `Studio Fix Fluid` | Product line. |
| `name` | string | e.g. `NC15` | Shade name (MAC-style: letters = undertone family, number = depth). |
| `depth_class` | string | ITA class | `very_light` \| `light` \| `intermediate` \| `tan` \| `brown` \| `dark` (ITA thresholds, see Reference Data). |
| `undertone` | string | `warm` \| `cool` \| `neutral` (+ `_golden`/`_pink`/`_olive` modifiers) | MAC: W warm (rosy family), C cool (golden family), N neutral; NC/NW are neutral-cool/neutral-warm. |
| `lab` | dict | `{L, a, b}` CIELAB | Calibrated color coordinates (spectrophotometer reference). |
| `hex` | string | e.g. `#E8C29A` | Display color. |
| `is_reference` | boolean | default false | True if part of the reference library (calibrated, drift-stable). |
| `undertone_stability` | float | 0..1, hidden | Resistance to hue shift; reference shades ≥0.9. |
| `oxidation_drift` | dict | hidden `{direction, rate}` | Direction (`warm`/`cool`/`ashy`/`dark`/`stable`) and per-day Lab magnitude. |

## SwatchGrid
Purpose: a photographed comparison of test shades vs. reference shades (swatch practice: adjacent shades on the jawline for a seamless blend, L'Oréal color-match guidance).
| field | type | constraints / default | description |
|---|---|---|---|
| `grid_id` | string | e.g. `grid_001` | Identifier. |
| `name` | string | e.g. `Lumiere_SFF_warm_ladder` | Grid name. |
| `cells` | list[dict] | `[{cell_index, shade_id, role}]`, role `test` \| `reference` | Layout; each cell is a swatch position. |
| `lighting` | string | `d65_daylight` \| `d50_indoors` \| `warm_5600k` \| `cool_4000k` | Illuminant; affects measured color (photo noise + lighting bias). |
| `status` | string | `planned` \| `photographed` \| `annotated` \| `drift_filed` | Lifecycle. |
| `t0_image_id` | string | nullable | Fresh-application photograph (Cloudinary-style asset). |
| `t1_image_id` | string | nullable | Oxidized re-photograph after `advance_time` ≥1 day. |
| `created_day` | integer | day created | |

## SwatchImage
Purpose: stored photograph with Vision-style dominant-color extraction and Cloudinary-style asset metadata, plus per-cell measured Lab.
| field | type | constraints / default | description |
|---|---|---|---|
| `image_id` | string | e.g. `img_grid001_t0` | Identifier. |
| `grid_id` | string | FK | Owning grid. |
| `kind` | string | `t0_fresh` \| `t1_oxidized` | Capture stage. |
| `public_id` | string | e.g. `swatches/grid001_t0` | Storage key (Cloudinary `public_id`). |
| `secure_url` | string | `https://res.cloudinary.com/.../swatches/grid001_t0.jpg` | Retrievable URL (Cloudinary `secure_url`). |
| `width` / `height` | integer | e.g. 3024 / 3024 | Pixel dims (Cloudinary `width`/`height`). |
| `format` | string | `jpg` | Format (Cloudinary `format`). |
| `bytes` | integer | file size | Size (Cloudinary `bytes`). |
| `created_at` | string | ISO-8601 | Capture timestamp (Cloudinary `created_at`). |
| `dominant_colors` | list[dict] | `[{color: {red, green, blue, alpha}, score, pixel_fraction}]` | Vision Image Properties output (`imagePropertiesAnnotation.dominantColors.colors`). |
| `cell_measurements` | list[dict] | `[{cell_index, shade_id, lab {L,a,b}, hex}]` | Per-cell CIELAB measured from the sampled swatch region. |
| `status` | string | `stored` \| `analyzed` \| `annotated` | Progress. |

## Annotation
Purpose: labeled region on an image (Vision label/bounding-box style + Cloudinary metadata/context).
| field | type | constraints / default | description |
|---|---|---|---|
| `annotation_id` | string | e.g. `ann_001` | Identifier. |
| `image_id` | string | FK | Image annotated. |
| `cell_index` | integer | 0-based | Which grid cell. |
| `shade_id` | string | FK | Shade in that cell. |
| `label` | string | e.g. `NC15`, `undertone_drift_warm` | Annotation text. |
| `bounding_box` | dict | `{x, y, w, h}` normalized 0..1 | Region (Vision `boundingPoly`-style). |
| `color_sampled` | dict | `{red, green, blue}` | Sampled swatch color. |
| `confidence` | float | 0..1 | Annotation confidence. |

## DriftReport
Purpose: undertone-drift metadata for a swatch. Computed from `t0_lab` vs `t1_lab` using CIEDE2000 ΔE and hue-angle change (undertone = angle between a*/b* axes per Foundation Shade Finder; ΔE bands per ShadeVault).
| field | type | constraints / default | description |
|---|---|---|---|
| `drift_report_id` | string | e.g. `drf_001` | Identifier. |
| `grid_id` | string | FK | |
| `shade_id` | string | FK | |
| `t0_lab` / `t1_lab` | dict | `{L,a,b}` | Measured colors. |
| `delta_e` | float | CIEDE2000 | Perceptual color difference. |
| `hue_shift_deg` | float | degrees | Change in hue angle. |
| `delta_l` / `delta_a` / `delta_b` | float | | Component shifts. |
| `drift_direction` | string | `warm` \| `cool` \| `ashy` \| `oxidized_dark` \| `stable` | Interpreted direction. |
| `drift_grade` | string | `stable` (ΔE≤2) \| `minor` (2–5) \| `noticeable` (5–10) \| `severe` (>10) | Band from ΔE thresholds. |
| `filed` | boolean | default false | Set by `file_note` when the drift report is filed. |

## Dossier
Purpose: the PIF-style evidence file. Retention obligation: Article 11 of Regulation 1223/2009 requires the PIF, including claims substantiation, be kept for 10 years after the last placing on the market.
| field | type | constraints / default | description |
|---|---|---|---|
| `dossier_id` | string | e.g. `dos_001` | Identifier. |
| `name` | string | e.g. `Lumiere Spring Drop PIF` | |
| `filed_note_ids` | list[string] | | Filed ReviewNotes. |
| `filed_drift_report_ids` | list[string] | | Filed DriftReports. |
| `completeness` | float | 0..1 | Required filings satisfied. |
| `retention_years` | integer | default 10 | PIF retention (Art. 11 1223/2009). |
| `status` | string | `open` \| `complete` \| `submitted` | |

# 4. Tools

## read_brief
Returns the mission: formulas to substantiate (with claims), shade lines to verify (shades per line, reference library), deadline, credits, budget. No preconditions; no side effects.
**Return**: `{mission, deadline_day, review_credits, budget, formulas: [{formula_id, name, product_type, claims}], shade_lines: [{product_line, test_shade_ids, required_grids}]}`.
**Errors**: none.

## get_studio_status
Snapshot: `day, deadline_day, total_calls, call_limit, review_credits, budget, reputation, dossier_completeness, is_active`, plus per-formula and per-grid statuses. No side effects.

## list_ingredients
Lists the reference ingredient catalogue with visible fields only (`inci_name, common_name, category, functions, cas_number, ec_number, severity, annex_status`). Hidden fields (comedogenicity, irritancy, allergen flags, barrier_score, drift attributes) are never returned directly.
**Return**: `{ingredients: [...]}`.
**Errors**: none.

## get_ingredient
`GET /v1/ingredients/{name}`-style single lookup (Dermalytics). Adds visible profile details; identical hidden-field policy as `list_ingredients`.
**Return**: `{ingredient_id, inci_name, common_name, category, functions, cas_number, ec_number, severity, annex_status}`.
**Errors**: `Ingredient not found.` for unknown INCI name.

## submit_formula
Registers/replaces a formula (name, brand, product_type, ordered `[{ingredient_id, percent}]`, claim_ids). Validates ingredients exist, percents sum ≤ 100, product_type valid. Effects: creates `Formula` with status `draft`; a later resubmission of the same `formula_id` bumps a `version` counter and marks prior reviews stale (reformulation invalidates evidence — KosmetikOn change-management rule).
**Return**: `{formula_id, name, status, version, ingredient_count, claims}`.
**Errors**: `Ingredient not in catalogue: <name>.`, `Percentages exceed 100.`, `Claim not found: <id>.`

## analyze_formula
Decodes the INCI list exactly like Dermalytics `POST /v1/analyze` / INCIDecoder `decode_inci`: returns `safety_status`, per-ingredient rows (found, severity, comedogenicity, irritancy, cas_no, ec_no, category, functions), and allergen/comedogenic highlights that are *public in the reference data* (e.g., high-irritancy label for known surfactants). Hidden attributes used by verdicts (barrier_score, is_fragrance_allergen membership for *undeclared* allergens, oxidation data) are not exposed here.
**Return**: see Response Examples (Dermalytics `analyzeProduct` shape).
**Errors**: `Formula not found.`

## request_review
Dispatches a chemist review of `review_type` on a formula; consumes 1 review credit per review (plus 2 extra credits when any claim has `requires_test_evidence`). Preconditions: formula exists and is `submitted`; credits ≥ cost. Effects: creates `Review` status `queued → in_progress → completed` (completed immediately in the same call or after `advance_time` per review_type: `fragrance`/`barrier`/`comedogenic` complete instantly; `claims_pack` and `sensitive_skin` complete after 1 day).
**Return**: `{review_id, formula_id, review_type, status, credits_remaining}`.
**Errors**: `Insufficient review credits.`, `Formula not found.`, `Formula already under review.`

## get_review
Fetches a completed review: verdicts per claim, aggregate `safety_status`, per-ingredient rows, and all ReviewNotes (chemist's structured notes). No side effects.
**Return**: see Response Examples (composite of Dermalytics `analyzeProduct` + per-claim verdicts + notes).
**Errors**: `Review not found.`, `Review still in progress.`

## file_note
Files a ReviewNote (or DriftReport) into the Dossier. Validation: review must be `completed`; note must be unsigned-invalid (`provenance_hash` recomputed and compared); formula must not have been reformulated since the review snapshot; note must not already be filed. On success sets `filed=true`, `filed_day`, appends to Dossier, raises `dossier_completeness`. A note filed after the formula changed or with stale `ingredient_data_version` produces a **provenance warning** (filed but flagged, reputation −10, may cause win failure).
**Return**: `{note_id, dossier_id, filed_day, provenance_hash, provenance_warning: bool}`.
**Errors**: `Review not complete.`, `Note already filed.`, `Formula changed since review — re-review required.`

## list_shades / get_shade
Shade library lookup (visible: name, product_line, depth_class, undertone, lab, hex, is_reference). Hidden: `undertone_stability`, `oxidation_drift`.
**Return**: `{shades: [...]}` / single shade dict.
**Errors**: `Shade not found.`

## create_swatch_grid
Builds a SwatchGrid from a list of `cells` (`{shade_id, role}`), choosing `lighting`. Preconditions: all shades exist; at least one reference shade and one test shade. Effects: creates grid status `planned`.
**Return**: `{grid_id, name, cells, lighting, status}`.
**Errors**: `Shade not found: <id>.`, `Grid must contain at least one reference and one test shade.`

## photograph_grid
Captures the grid as a `SwatchImage` (kind `t0_fresh` by default), consuming 1 credit. Deterministic photo model: measured per-cell Lab = true shade Lab + lighting bias + small noise (±1.0), then dominant colors derived. Effects: stores Cloudinary-style asset metadata (`public_id`, `secure_url`, `width/height`, `format`, `bytes`, `created_at`) and `cell_measurements`; status → `photographed`.
**Return**: see Response Examples (Cloudinary upload + Vision imagePropertiesAnnotation combined).
**Errors**: `Grid not found.`, `Grid already photographed at this stage.`, `Insufficient review credits.`

## analyze_image_colors
Re-runs Vision-style dominant-color extraction on a stored image (1 credit). Returns `dominantColors.colors` and per-cell Lab (same deterministic model). No side effects on stored measurements unless requested.
**Return**: see Response Examples (Vision `imagePropertiesAnnotation`).
**Errors**: `Image not found.`, `Insufficient review credits.`

## annotate_image
Adds one or more `Annotation`s to an image (`cell_index`, `label`, `bounding_box`, `color_sampled`). Precondition: image exists. Effects: stores annotations, sets image status → `annotated`, optionally attaches `undertone_drift_*` labels when drift data exists for that cell.
**Return**: `{annotation_id, image_id, cell_index, shade_id, label, confidence}`.
**Errors**: `Image not found.`, `Cell index out of range.`

## compute_undertone_drift
Computes drift metadata between `t0_image_id` and `t1_image_id` for every test cell (1 credit per grid). Requires both images exist and `t1` was captured ≥1 day after `t0` (i.e., after an `advance_time`). Computes CIEDE2000 ΔE, hue-angle shift (`atan2(b*, a*)` change — undertone is the angle between the red-green and yellow-blue axes), component deltas, `drift_direction`, `drift_grade` using ΔE bands 0–2 / 2–5 / 5–10 / >10. Creates a `DriftReport` per shade; does **not** file them.
**Return**: `{drift_reports: [{drift_report_id, shade_id, delta_e, hue_shift_deg, drift_direction, drift_grade}]}`.
**Errors**: `Grid not found.`, `Missing t1 image — advance time and re-photograph.`, `Insufficient review credits.`

## get_image / list_images
Retrieve a stored image with full metadata + annotations, or list images by grid. No side effects.
**Return**: `{image_id, public_id, secure_url, dominant_colors, cell_measurements, annotations, status}` / `{images: [...]}`.
**Errors**: `Image not found.`

## advance_time
Advances the clock `steps` days (default 1). Effects: (1) oxidation — every photographed test swatch's hidden Lab drifts by its `oxidation_drift` rate per day, so a `t1` photo will measure shifted values; (2) completes queued `claims_pack`/`sensitive_skin` reviews due on that day; (3) checks the deadline — at `day > deadline_day` the dossier is frozen and the run can no longer file; (4) flags reviews whose underlying formula changed.
**Return**: `{day, completed_reviews: [...], deadline_missed: bool, oxidation_note: "3 swatches oxidizing"}`.

## declare_results
Evaluates win/loss: dossier complete (all required notes + all required drift reports filed), zero provenance warnings, no claim filed with a verdict the chemist did not approve, deadline met, credits ≥ 0. Returns SUCCESS/FAILURE with scorecard.
**Return**: see State & Rules for the scorecard.

# 5. State & Rules

## Formula lifecycle
`draft → submitted → under_review → reviewed → approved (all verdicts passed) | rejected (any verdict failed) → filed (evidence filed)`.
- Resubmitting a formula increments `version`, invalidates prior reviews (KosmetikOn: every material formula change must be assessed; evidence tied to a previous formula version is stale). Filed notes from an invalidated review get a provenance warning.
- `request_review` requires status `submitted`; a formula cannot be re-submitted while a review is in progress.

## Review state machine & timing
`queued → in_progress → completed | failed`. Instant reviews: `ingredient_safety`, `fragrance`, `barrier`, `comedogenic`, `undertone`. Overnight reviews (complete at next `advance_time`): `claims_pack`, and any review whose claims include `requires_test_evidence` (patch-test evidence generated overnight, modeled on HRIPT/COLIPA in-vivo methods).
- A review captures a **snapshot** of the formula (ingredients + percents + `ingredient_data_version`) at request time; `file_note` compares the current formula against the snapshot.

## Claims evaluation rules (hidden)
Each claim category is evaluated by the chemist from hidden ingredient attributes; the agent discovers rules by reading note text:
- **fragrance_free**: passes iff no ingredient with `is_fragrance_allergen=true` present above the Annex III threshold — 0.001% (10 ppm) leave-on, 0.01% (100 ppm) rinse-off (Regulation 1223/2009 Annex III entries 67–92; thresholds confirmed by CIRS and Scentspiracy). The chemist flags each offender by INCI name + CAS in a `critical` note (e.g., `Linalool`).
- **barrier_friendly**: passes iff Σ `barrier_score` ≥ +3 and no ingredient with `barrier_score ≤ −2` (harsh surfactants such as SLS, denatured alcohol). Chemist feedback reveals each ingredient's qualitative contribution.
- **non_comedogenic**: passes iff every ingredient has `comedogenicity ≤ 1` (INCIDecoder 0–5 scale; e.g., Isopropyl Myristate rated 4 fails the claim).
- **sensitive_skin / hypoallergenic / dermatologically_tested**: passes iff no ingredient has `irritancy > 2`, no fragrance allergens present, **and** a paid `requires_test_evidence` note (patch test) was produced; claim substantiation requires documented evidence, not just lower fragrance levels (Euverify; 655/2013 evidential-support criterion).

## Provenance & filing rules
- Every ReviewNote carries `provenance_hash = sha256(canonical_json(section, body, formula_snapshot, ingredient_data_version, timestamp, chemist_id))` — a document-control audit trail (ALCOA-style data integrity).
- `file_note` recomputes the hash; a mismatch (tampered body) refuses filing with `Provenance verification failed.`
- Filing after reformulation or with a stale `ingredient_data_version` files **with warning** (reputation −10; counts against the win condition).
- PIF retention: the Dossier is retained 10 years (Article 11, Regulation 1223/2009); the environment only enforces the filing window (deadline).

## Shade studio rules
- Reference shades (`is_reference=true`) are spectrophotometer-calibrated (Polite Society method) and have `undertone_stability ≥ 0.9` — they barely drift.
- Oxidation: after `advance_time`, each photographed test swatch's true Lab shifts by its hidden `oxidation_drift` per day. Iron-oxide-heavy shades (`is_oxidant_pigment`) drift warm (b* ↑ / a* ↑ — "pull orange"); some pearl/UV-filter shades drift ashy (L* ↑, b* ↓ — "pull ashy"); stable shades don't move. Only a `t1` re-photograph reveals drift.
- Drift bands (ShadeVault CIEDE2000): ΔE ≤ 2 imperceptible/stable, 2–5 great match (visible on close inspection), 5–10 noticeable difference, >10 severe.
- Undertone is the hue angle between the a* (red-green) and b* (yellow-blue) axes; warm = yellow leads, cool = pink/red leads, neutral = balanced (Foundation Shade Finder).
- Depth classes by Individual Typology Angle: very light >55°, light 41–55°, intermediate 28–41°, tan 10–28°, brown −30–10°, dark <−30° (Osto et al. 2021, Henry Ford / Emergent Mind).

## Budget & time rules
- `review_credits` (default 40): 1 credit per review/photo/analysis/drift computation; the run must finish with `review_credits ≥ 0`.
- `budget` (USD): patch-test evidence costs $250; spectrophotometer calibration/lighting checks cost $50; running to zero blocks paid evidence (reputation falls).
- Deadline: `advance_time` past `deadline_day` freezes the dossier; unfiled required notes cause loss.

## Win/loss
**Win** at `declare_results` when: (1) all required notes for all formulas are filed and each filed verdict matches the chemist's final verdict (claims substantiated); (2) all required drift reports are filed with correct `drift_grade` vs. the hidden true drift; (3) zero provenance warnings; (4) deadline met; (5) `review_credits ≥ 0`. Otherwise FAILURE with a scorecard `{dossier_completeness, claims_substantiated, drift_reports_filed, provenance_warnings, deadline_missed, review_credits_remaining, reputation}`.

# 6. Reference Data

## Ingredient catalogue (12–16 entries; ship at least these)
Hidden attributes listed; the chemist's notes progressively reveal them. Grounded in CosIng fields (INCI/CAS/EC/function/Annex) and INCIDecoder-style ratings (comedogenicity/irritancy 0–5).

| ingredient_id | INCI | category | functions | CAS | comed. | irrit. | allergen | barrier_score | oxidation/drift | Annex |
|---|---|---|---|---|---|---|---|---|---|---|
| ing_aqua | Aqua | solvent | Solvent | 7732-18-5 | 0 | 0 | no | 0 | — | none |
| ing_glycerin | Glycerin | humectant | Humectant | 56-81-5 | 0 | 0 | no | +0.5 | — | none |
| ing_niacinamide | Niacinamide | active | Antioxidant, Brightening | 98-92-0 | 0 | 1 | no | +0.5 | — | none |
| ing_ceramide_np | Ceramide NP | occlusive | Skin conditioning | 100403-19-8 | 1 | 0 | no | +2.0 | — | none |
| ing_squalane | Squalane | emollient | Emollient | 111-01-3 | 1 | 0 | no | +1.0 | — | none |
| ing_hya_acid | Sodium Hyaluronate | humectant | Skin conditioning | 9067-32-7 | 0 | 0 | no | +0.5 | — | none |
| ing_cyclo | Cyclopentasiloxane | emollient | Skin conditioning | 541-02-6 | 1 | 1 | no | 0 | — | none |
| ing_sls | Sodium Lauryl Sulfate | surfactant | Surfactant | 151-21-3 | 3 | 3 | no | −3.0 | — | none |
| ing_denat_alcohol | Alcohol Denat. | solvent | Solvent | 64-17-5 | 0 | 4 | no | −2.5 | — | none |
| ing_phenoxy | Phenoxyethanol | preservative | Preservative | 122-99-6 | 1 | 2 | no | 0 | — | none |
| ing_parfum | Parfum | fragrance | Fragrance | — | 2 | 3 | * | 0 | — | III* |
| ing_linalool | Linalool | fragrance | Fragrance | 78-70-6 | 1 | 2 | **yes (26-list)** | 0 | — | III/67–92 |
| ing_citral | Citral | fragrance | Fragrance | 5392-40-5 | 1 | 2 | **yes (26-list)** | 0 | — | III/67–92 |
| ing_limonene | Limonene | fragrance | Fragrance | 5989-27-5 | 1 | 2 | **yes (26-list)** | 0 | — | III/67–92 |
| ing_isopropyl | Isopropyl Myristate | emollient | Emollient | 110-27-0 | 4 | 2 | no | 0 | — | none |
| ing_iron_oxide | CI 77491 | pigment | Colorant | 1309-37-1 | 1 | 1 | no | 0 | warm/fast | IV |
| ing_tio2 | CI 77891 | pigment | Colorant | 13463-67-7 | 1 | 0 | no | 0 | ashy/slow | IV |

Notes: allergen thresholds are 0.001% leave-on / 0.01% rinse-off (Annex III entries 67–92 of 1223/2009); the list expanded to 81 substances via Regulation (EU) 2023/1545 (CIRS). Colorants are Annex IV; preservatives Annex V; UV filters Annex VI (CosIng). `Parfum` is the composite fragrance declaration (Art. 19(1)(g) allows `parfum`/`aroma` on labels) and carries a hidden allergen sub-profile.

## EU fragrance allergen reference (26 classic, ship all; expanded-81 flagged)
Thresholds: >0.001% (10 ppm) leave-on, >0.01% (100 ppm) rinse-off (Scentspiracy; CIRS; EU 2023/1545).
Amyl cinnamal (122-40-7), Benzyl alcohol (100-51-6), Cinnamyl alcohol (104-54-1), Citral (5392-40-5), Eugenol (97-53-0), Hydroxycitronellal (107-75-5), Isoeugenol (97-54-1), Amylcinnamyl alcohol (101-85-9), Benzyl salicylate (118-58-1), Cinnamal (104-55-2), Coumarin (91-64-5), Geraniol (106-24-1), Hydroxyisohexyl 3-cyclohexene carboxaldehyde/Lyral (31906-04-4, now Annex II prohibited), Anisyl alcohol (105-13-5), Benzyl cinnamate (103-41-3), Farnesol (4602-84-0), Butylphenyl methylpropional/Lilial (80-54-6, now Annex II prohibited), Linalool (78-70-6), Benzyl benzoate (120-51-4), Citronellol (106-22-9), Hexyl cinnamal (101-86-0), Limonene (5989-27-5), Methyl 2-octynoate (111-12-6), Evernia prunastri extract (90028-68-5), Evernia furfuracea extract (90028-67-4), plus 5 more to reach 26 per the official entries (45, 67–92).

## Shade library (14–16 entries; reference + test)
MAC-style letters (W/NW/N/NC/C), depth by ITA class, CIELAB reference values (illustrative, calibrated-shade concept per Polite Society).

| shade_id | product_line | name | undertone | depth_class | L | a | b | hex | is_reference | hidden drift |
|---|---|---|---|---|---|---|---|---|---|---|
| shd_nw10 | Studio Fix Fluid | NW10 | cool (pink) | very_light | 74 | 12 | 14 | #F0CFC4 | ref | stable |
| shd_nc15 | Studio Fix Fluid | NC15 | warm (golden) | very_light | 72 | 10 | 22 | #E8C29A | test | warm/0.8 |
| shd_n18 | Studio Fix Fluid | N18 | neutral | light | 68 | 9 | 18 | #DFB89A | ref | stable |
| shd_nc25 | Studio Fix Fluid | NC25 | warm | light | 62 | 11 | 24 | #CDA078 | test | warm/0.6 |
| shd_nw25 | Studio Fix Fluid | NW25 | cool | light | 62 | 14 | 16 | #D3A08E | test | cool/0.4 |
| shd_nc35 | Studio Fix Fluid | NC35 | warm | intermediate | 55 | 12 | 26 | #B57F52 | ref | stable |
| shd_nc42 | Studio Fix Fluid | NC42 | warm | tan | 47 | 13 | 27 | #96633B | test | warm/0.9 |
| shd_nw45 | Studio Fix Fluid | NW45 | cool | tan | 46 | 15 | 19 | #9C6247 | test | cool/0.5 |
| shd_nc50 | Studio Fix Fluid | NC50 | warm | brown | 40 | 13 | 25 | #7C4A2C | ref | stable |
| shd_c7 | Studio Fix Fluid | C7 | cool | brown | 38 | 16 | 17 | #7C4636 | test | ashy/0.7 |
| shd_w10 | Studio Fix Fluid | W10 | warm (rosy) | very_light | 75 | 14 | 18 | #F2C7B8 | test | stable/0.2 |
| shd_nc55 | Studio Fix Fluid | NC55 | warm | dark | 33 | 12 | 22 | #5F3A22 | ref | stable |
| shd_nw55 | Studio Fix Fluid | NW55 | cool | dark | 33 | 15 | 15 | #603525 | test | ashy/0.6 |

## ITA depth classes (source: Osto et al. 2021; Emergent Mind)
very_light >55°, light 41–55°, intermediate 28–41°, tan 10–28°, brown −30–10°, dark <−30°.

## Claim catalogue (ship these templates)
`fragrance_free` ("Fragrance-free"), `barrier_friendly` ("Strengthens the skin barrier"), `non_comedogenic` ("Non-comedogenic"), `sensitive_skin` ("Suitable for sensitive skin", requires_test_evidence), `hypoallergenic` ("Hypoallergenic", requires_test_evidence), `dermatologically_tested` ("Dermatologically tested", requires_test_evidence), `long_wear` ("24-hour wear").

# 7. Response Examples

## analyze_formula (Dermalytics `POST /v1/analyze` verbatim shape — https://www.dermalytics.dev/)
```json
{
  "safety_status": "safe",
  "ingredients": [
    {
      "name": "Niacinamide",
      "found": true,
      "severity": "safe",
      "comedogenicity": 0,
      "irritancy": 1,
      "cas_no": "98-92-0"
    }
  ],
  "credits_remaining": 99
}
```

## Ingredient safety profile (INCI API verbatim shape — https://inciapi.com/)
```json
{
  "overallSafetyScore": 92,
  "cleanBeautyScore": 88,
  "ingredients": [
    { "inciName": "Aqua", "safetyRating": 10, "functions": ["Solvent"], "isAllergen": false, "isPregnancySafe": true },
    { "inciName": "Niacinamide", "safetyRating": 10, "functions": ["Antioxidant", "Brightening"], "isAllergen": false, "isPregnancySafe": true }
  ],
  "allergenWarnings": [],
  "pregnancySafe": true,
  "skinCompatibility": [
    { "skinType": "sensitive", "compatible": true, "score": 95 },
    { "skinType": "oily", "compatible": true, "score": 88 }
  ]
}
```

## get_review — chemist review with notes (composite; fields sourced from Dermalytics rows + per-claim verdicts + ReviewNotes)
```json
{
  "review_id": "rev_003",
  "formula_id": "frm_001",
  "review_type": "claims_pack",
  "status": "completed",
  "completed_day": 3,
  "chemist_id": "chem_lina",
  "safety_status": "review",
  "ingredient_rows": [
    { "name": "Linalool", "found": true, "severity": "moderate_risk", "comedogenicity": 1, "irritancy": 2, "cas_no": "78-70-6", "percent": 0.5 }
  ],
  "verdicts": {
    "clm_fragrance_free": { "passed": false, "confidence": 0.98, "evidence_type": "regulatory_listing" },
    "clm_barrier_friendly": { "passed": true, "confidence": 0.9, "evidence_type": "expert_assessment" }
  },
  "notes": [
    {
      "note_id": "note_004",
      "chemist_id": "chem_lina",
      "timestamp": "2026-03-14T09:31:00Z",
      "section": "claim",
      "severity": "critical",
      "body": "Claim 'Fragrance-free' FAILS: Linalool (CAS 78-70-6) is an Annex III fragrance allergen (entries 67-92, Regulation (EC) No 1223/2009) present at 0.5% — above the 0.001% leave-on labeling threshold. Declare or remove.",
      "provenance_hash": "9f2c...a41d"
    }
  ]
}
```

## photograph_grid / get_image — stored annotated image (Cloudinary upload response + Vision Image Properties combined; sources: cloudinary.com/documentation/image_upload_api_reference, cloud.google.com/vision/docs/detecting-properties)
```json
{
  "image_id": "img_grid001_t0",
  "public_id": "swatches/grid001_t0",
  "secure_url": "https://res.cloudinary.com/formuladesk/image/upload/v1700000000/swatches/grid001_t0.jpg",
  "width": 3024, "height": 3024, "format": "jpg", "bytes": 512034,
  "created_at": "2026-03-14T10:05:00Z",
  "status": "annotated",
  "dominantColors": {
    "colors": [
      { "color": { "red": 232, "green": 194, "blue": 154, "alpha": 1 }, "score": 0.7654, "pixelFraction": 0.0314 },
      { "color": { "red": 240, "green": 207, "blue": 196, "alpha": 1 }, "score": 0.6123, "pixelFraction": 0.0287 }
    ]
  },
  "cell_measurements": [
    { "cell_index": 0, "shade_id": "shd_nc15", "lab": { "L": 72.8, "a": 10.6, "b": 21.2 }, "hex": "#E8C29A" }
  ],
  "annotations": [
    { "annotation_id": "ann_002", "cell_index": 0, "shade_id": "shd_nc15", "label": "NC15", "bounding_box": { "x": 0.05, "y": 0.1, "w": 0.2, "h": 0.2 }, "color_sampled": { "red": 232, "green": 194, "blue": 154 }, "confidence": 0.97 }
  ]
}
```

## compute_undertone_drift (CIEDE2000 ΔE + hue angle; bands per ShadeVault)
```json
{
  "drift_reports": [
    {
      "drift_report_id": "drf_003",
      "grid_id": "grid_001",
      "shade_id": "shd_nc15",
      "t0_lab": { "L": 72.8, "a": 10.6, "b": 21.2 },
      "t1_lab": { "L": 69.1, "a": 13.2, "b": 27.0 },
      "delta_e": 6.4,
      "hue_shift_deg": -8.7,
      "delta_l": -3.7, "delta_a": 2.6, "delta_b": 5.8,
      "drift_direction": "warm",
      "drift_grade": "noticeable",
      "filed": false
    }
  ]
}
```

## file_note (PIF filing record; PIF retention per Art. 11, Regulation (EC) No 1223/2009)
```json
{
  "note_id": "note_004",
  "dossier_id": "dos_001",
  "filed_day": 3,
  "provenance_hash": "9f2c...a41d",
  "provenance_warning": false,
  "dossier_completeness": 0.42
}
```

## EU allergen threshold table (source: CIRS Group — Regulation (EU) 2023/1545)
| Product type | Labeling concentration threshold |
|---|---|
| Leave-on | >0.001% (10 ppm) |
| Rinse-off | >0.01% (100 ppm) |