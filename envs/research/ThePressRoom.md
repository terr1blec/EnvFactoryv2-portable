# ThePressRoom — Embargoed Beauty PR Unboxing & Wear-Test Desk

## 1. Direction
ThePressRoom fills a gap in the **business** domain: while GlowDesk covers beauty-salon operations and StoreFlow covers e-commerce, nothing models the **beauty-PR content-creation workflow** — receiving an embargoed product, swatching its shade card, documenting formula claims, running a timed 12-hour wear test with periodic photo evidence, and validating the brand's marketing claims against EU/US claim-substantiation standards.

## 2. Overview
The agent plays a beauty content creator / PR recipient who receives an embargoed foundation launch from a brand ("Lumière Cosmetics" — fictional brand, real-world workflow). The environment reproduces the actual lifecycle of a beauty press sample: a **PR package** (product + shade card + press note + NDA/embargo agreement, per Collabios and real Coty NDAs) arrives; the agent **unboxes** it, **swatches** shades from the shade card to find the model's correct match (Fenty-style 50-shade system with depth tiers × undertones), reads and **takes notes on the label claims** (EU 1223/2009 Art. 19 labeling: INCI list, batch code, PAO), tracks the **embargo date** (never publish before it), runs a **sequestered 12-hour wear test** (ALS protocol) with **periodic standardized photo documentation** (Canfield VISIA-CR style lighting modes at T0/T2/T4/T8/T12), and finally **validates each claim** (EU 655/2013 common criteria + FTC 16 CFR §255.5 disclosure) before publishing a compliant review. The core puzzle is discovering, through probing, that some on-label claims are **overstated** (wear time, transfer resistance, non-comedogenic), that evidence quality gates what can be claimed, and that embargo + disclosure compliance gates what can be published.

## 3. Entities
All fields trace to the cited real-world sources. Hidden fields drive the puzzle; visible fields are what tools return.

### 3.1 `Campaign`
Purpose: the PR launch being covered; tracks embargo and launch timing. (Source: real PR embargo practice — PR Newswire "How to Use Embargoes & Exclusives in PR"; Carve Comms "Breaking Down PR Embargoes"; Collabios PR-package guide.)
- `campaign_id` (string) — stable id, e.g. `cmp_lumiere_01`.
- `brand` (string) — fictional brand, `Lumiere Cosmetics`; hidden-adjacent but stable.
- `product_name` (string) — the foundation name, e.g. `Lumiere Velvet Veil Soft Matte Longwear Foundation`.
- `seeded_at` (datetime) — simulated datetime the box arrives (fixed, e.g. `2026-03-10T09:00:00Z`); the simulation clock starts here.
- `embargo_datetime` (datetime) — **hidden until the press note is read**; per Coty NDA the embargo date may be "to be communicated" and is only revealed by reading the note inside the box. Publishing before it breaches the agreement.
- `launch_datetime` (datetime) — retail/launch date; publishing after this loses relevance (Source: PR #1 in Beautyholics Anonymous: embargoes "maximise the impact of coverage ... at the time the product is available in store").
- `status` (string) — `seeded` → `active` (after unbox) → `lifted` (embargo datetime passed) or `breached` (early publish).
- `package_contents` (list) — what `unbox_package` returns: product, shade card, press note, agreement.
- `brand_trust` (float, hidden) — 0–100; drops on embargo breach, unsubstantiated negative claims, or claim errors; gates future PR access ("do-not-contact list", Source: Beautyholics Anonymous PR #3).

### 3.2 `EmbargoAgreement`
Purpose: the confidentiality/embargo contract governing disclosure. (Sources: verbatim Coty media-hub NDA language; PR Newswire best practice — "Clear labels stop confusion about when news can go live, and timestamps are meaningless without time zones"; Flinque: "a signed NDA, a clear embargo date and time in the brief, content pre-approval before the lift".)
- `agreement_id` (string) — stable id.
- `campaign_id` (string) — FK to Campaign.
- `embargo_date` (date) / `embargo_time` (time) / `timezone` (string) — the go-live instant, e.g. `2026-03-24 09:00 America/New_York`.
- `restrictions` (list[string]) — verbatim-ish terms: "You shall not disclose any Confidential Information ... until the official embargo date", "no comments, images, or social feeds about the product before the embargo date" (Source: Coty NDA; Beautyholics PR #3).
- `consequence` (string) — "removed from PR list / do-not-contact" (Source: Beautyholics PR #3).
- `status` (string) — `signed` (hidden in box), `active` (after unbox), `lifted`, `breached`.

### 3.3 `Product`
Purpose: the tested foundation; carries the EU-mandated label data and the list of marketing claims. (Sources: EU 1223/2009 Article 19(1)(a)–(g) — responsible person, nominal content, date of minimum durability/PAO symbol (Annex VII point 2 open-jar), batch number, function, INCI ingredient list in descending order; Fenty Pro Filt'r product page for a real foundation's data.)
- `product_id` (string) — e.g. `prd_vv001`.
- `name` (string) — product name.
- `category` (string) — `foundation`.
- `nominal_content` (string) — e.g. `32 mL / 1.08 oz` (Source: Fenty).
- `responsible_person` (string) — e.g. `Lumiere Cosmetics SA, Paris` (Art 19(1)(a)).
- `function` (string) — `make-up: foundation` (Art 19(1)(f)).
- `batch_code` (string) — e.g. `L2603A` (Art 19(1)(e)).
- `pao_months` (integer) — e.g. `24` (open-jar symbol "24M", Art 19(1)(c) / Annex VII point 2).
- `finish` (string) — `matte` / `natural` / `radiant` (Source: Fenty finish taxonomy; Clinique finish guide).
- `coverage` (string) — `medium-to-full`.
- `shade_count` (integer) — `50` (Source: Fenty "50 boundary-breaking shades").
- `ingredient_list` (list[`Ingredient`]) — INCI, descending concentration (Art 19(1)(g)).
- `claim_ids` (list[string]) — on-label claims.
- `is_clean` flags (hidden) — `contains_oil`, `contains_paraben`, `contains_fragrance`, `max_comedogenic_rating` computed from `ingredient_list`.

### 3.4 `Shade`
Purpose: one entry of the shade card; the swatching/matching subsystem. (Sources: the real Fenty Pro Filt'r 50-shade range — numbers + undertone descriptors; Sephora Studio Undertone Finder PDF — depth tiers Very Fair→Very Deep × undertones Warm/Neutral/Cool/Peach/Olive/Golden; Clinique/Estée Lauder shade-matching guidance — jawline swatch, natural daylight, vein test.)
- `shade_id` (string) — e.g. `shd_420`.
- `number` (string) — e.g. `#420`.
- `name` (string) — e.g. `#420 — Medium Deep with warm golden undertones`.
- `depth_tier` (string) — `very_fair, fair, light, light_medium, medium, medium_deep, deep, very_deep`.
- `undertone` (string) — `neutral, cool_pink, cool_peach, warm_yellow, warm_golden, warm_peach, warm_olive, warm_neutral, warm_bronze, neutral_olive`.
- `lab` (dict, hidden) — colorimetric `{L, a, b}` per shade (Source: foundation colorimetry ΔL/Δa/Δb, Xiao et al. 2024 in vitro foundation evaluation).
- `drydown_shift` (float, hidden) — post-application color shift; matte formulas "let dry completely to find your perfect match" (Source: Fenty How To).

### 3.5 `Ingredient`
Purpose: INCI reference data with Fulton comedogenicity/irritancy and allergen flags; powers the "non-comedogenic"/"oil-free"/"paraben-free" claim checks. (Sources: INCI nomenclature — PCPC INCIpedia/CosIng; Fulton 0–5 comedogenic scale from rabbit-ear model — INCIDecoder "On Comedogenic and Irritancy Ratings" and TruHue checker; CureSkin INCI flags dataset — `comedogenic` 0–5, `eu_allergen`, `fragrance`, blank = not assessed; EU 1223/2009 Art 19(1)(g) concentration order.)
- `ingredient_id` (string).
- `inci_name` (string) — e.g. `Dimethicone`, `Talc`, `Parfum/Fragrance`.
- `cas_number` (string, nullable).
- `function` (string) — e.g. `film former, emollient, filler, pigment, preservative, fragrance, humectant, UV filter`.
- `comedogenic_rating` (integer|blank) — 0–5 per Fulton; **blank means unrated, never "safe"** (Source: CureSkin semantics).
- `irritancy_rating` (integer|blank) — 0–5.
- `eu_allergen` (boolean) — EU-declared cosmetic allergen flag.
- `fragrance` (boolean).
- `position` (integer) — index in the INCI list = descending concentration (Art 19(1)(g)).

### 3.6 `Claim`
Purpose: a marketing claim printed on the product/label that the review must validate. (Sources: real claim copy — Fenty Pro Filt'r ("Noncomedogenic", "Oil-free, Paraben-free", "longwear, shine-free, soft matte finish", "climate-adaptive technology ... fight heat, sweat + shine", "available in 50 shades"); Lancôme Teint Idole "Ultra 24 Hour Long Wear" and NYX "Waterproof ... up to 24 hours" (both cited by NYT Wirecutter); claim substantiation law — EU 655/2013 Annex criteria 3 (Evidential support), 4 (Honesty); EU technical document on cosmetic claims 2017 evidence types.)
- `claim_id` (string).
- `text` (string) — verbatim claim wording.
- `claim_type` (string) — `wear_time, transfer_resistance, sweat_resistance, oil_control, coverage, finish, non_comedogenic, clean_ingredients, shade_range, waterproof`.
- `claimed_value` (string|number) — e.g. `24` (hours), `true`, `50`.
- `on_label` (boolean) — visible on packaging/press note.
- `required_evidence` (string) — the evidence type that can substantiate it: `product_performance_test`, `consumer_perception`, `expert_assessment`, `ingredient_analysis`, `published_literature` (Source: 2017 Technical Document §3 evidence approaches: consumer perception tests, experimental studies, published information; COLIPA Guideline).
- `ground_truth` (dict, hidden) — the simulator's true value this claim asserts, e.g. `{true_wear_hours: 8.5}` or `{true_transfer_level: 42}` or `{true_comedogenic: true}`.
- `status` (string) — `pending, supported, refuted, insufficient_evidence`.

### 3.7 `Model`
Purpose: the wear-test subject whose skin the product is matched to and worn on. (Sources: Estée Lauder Foundation Finder dimensions — skin intensity (Light…Deepest), undertone (Cool/Neutral/Warm), coverage, finish, skin type; Clinique undertone tests — vein test, burn/tan behavior; Fitzpatrick I–VI mapping per Color Season AI skin-color chart; Rivoli/Complife clinical study — 30 subjects, phototypes II–III, combination/oily skin, standardized application.)
- `model_id` (string) — e.g. `mdl_aya`.
- `name` (string).
- `depth_tier` (string) — fair/light/light_medium/medium/medium_deep/deep.
- `undertone` (string) — cool/neutral/warm/olive.
- `skin_type` (string) — oily/combination/dry/normal.
- `fitzpatrick` (integer) — I–VI.
- `true_match_shade_id` (string, hidden) — the correct Shade; wrong undertone match produces ashiness/orange cast and faster wear failure.
- `sebum_rate` (float, hidden) — drives shine & coverage decay.
- `oxidation_reactivity` (float, hidden) — drives ΔL darkening over time.

### 3.8 `WearTest`
Purpose: the timed 12-hour sequestered wear study. (Sources: ALS Global makeup-claims page — "ALS routinely performs sequestered studies for time-based claims such as: long wear, non-fading, non-feathering, smudge proof, coverage, mattifying, oil control, and color intensity. Subjects can be sequestered in our clinic for up to 12 hours"; application by licensed cosmetologist; Rivoli clinical study timepoints T0/T15min/T1h/T4h/T14; Wirecutter wear-testing ("got patchy at the six-hour mark", "disappeared from my T-zone ... eight hours").)
- `wear_test_id` (string).
- `product_id`, `model_id`, `shade_id` (string) — FKs.
- `status` (string) — `draft, running, completed, invalidated`.
- `started_at` (datetime) — simulated start; T0.
- `duration_hours` (integer) — `12`.
- `timepoints` (list[int]) — `[0, 2, 4, 8, 12]`.
- `application` (dict) — `{method: brush|sponge|finger, primer: boolean, setting_powder: boolean, amount: light|medium|full}`.
- `environment` (dict) — `{humidity: low|normal|high, activity: sedentary|active}` (Source: ALS "hot room and active wear" sweat-resistance methods).
- `photos` (list[`PhotoDocument`]), `observations` (list[`WearObservation`]).
- `evidence_quality` (float, computed) — weighted by timepoints covered, photo quality, and test integrity; gates `validate_claim`.

### 3.9 `PhotoDocument`
Purpose: periodic standardized photo evidence. (Sources: Canfield VISIA-CR — 7 lighting modalities ("Standard, Raked, Cross-Polarized, Parallel-Polarized, Narrow Band Blue Absorption, Narrow Band Blue Fluorescence, UVA Absorption"), left/front/right views, MatchPose® registration, "clean skin" and consistent-booth protocol for reproducible serial imaging; clinical photography EXIF timestamps; JMIR remote-imaging guidance on lighting/positioning quality.)
- `photo_id` (string).
- `wear_test_id` (string).
- `timepoint_hour` (integer) — 0/2/4/8/12.
- `lighting_mode` (string) — `standard, cross_polarized, parallel_polarized, uva, narrow_band_blue`.
- `view` (string) — `left, front, right`.
- `captured_at` (datetime) — simulated EXIF timestamp.
- `quality_score` (float, 0–100, computed) — penalized by inconsistent lighting, poor registration, wrong view, or unstandardized skin prep (Source: VISIA AppNotes reproducibility warnings).
- `features` (dict, computed) — `{coverage_retention, creasing, oxidation_dE, shine_area, transfer_marks}` extracted from the image (Source: VISIA feature set — spots, wrinkles, texture, pores, red areas; Messaraa 2021 UV-fluorescence wear assessment).

### 3.10 `WearObservation`
Purpose: expert-grade and instrumental wear attributes at a timepoint. (Sources: Validated Claim Support expert grading — anchored 0–4 / 0–9 numeric scales for shine, pore appearance, skin tone evenness, etc.; Xiao et al. 2024 — coverage rate (%), color ΔL/Δa/Δb dullness/oxidation, migration resistance, contact-angle water/sweat/sebum resistance; Kao 2015 — "coming-off" and "agglomeration" deterioration around smile lines.)
- `observation_id` (string); `wear_test_id` (string); `timepoint_hour` (int).
- `coverage_retention` (0–100) — % of initial coverage remaining.
- `creasing` (0–9) — severity in fine lines/smile lines.
- `oxidation_dE` (float) — colorimetric change vs T0 (CIELAB ΔE).
- `shine_area` (0–100) — % of T-zone with visible shine/sebum breakthrough.
- `transfer_amount` (0–100) — material transferred (mask/fabric press).
- `patchiness` (0–9) — uneven wear / coming-off.
- `instrumental` (dict, nullable) — `{sebum_reading, contact_angle_deg, uv_fluorescence_retention}`.

### 3.11 `DisclosureCheck`
Purpose: FTC endorsement disclosure compliance for the review. (Sources: 16 CFR §255.5 verbatim — "When there exists a connection between the endorser and the seller ... and that connection is not reasonably expected by the audience, such connection must be disclosed clearly and conspicuously"; §255.5 examples — free/discounted products and **early access to a product** are material connections; FTC 2023 revision — disclosures "hard to miss", not buried in hashtags; Collabios — "#gifted at the start of the caption".)
- `disclosure_id` (string).
- `material_connection` (string) — e.g. `gifted_PR_product` (always true here: the product was gifted and embargoed early access, both material per §255.5).
- `text` (string) — e.g. `"Gifted by Lumiere Cosmetics"`.
- `placement` (string) — `first_line_of_caption | buried_hashtags | image_overlay | none`.
- `clear_and_conspicuous` (boolean, computed) — true only for `first_line_of_caption` (or equivalent) at the start.
- `compliant` (boolean, computed).

### 3.12 `ReviewReport`
Purpose: the final publishable review and the environment's deliverable. (Sources: real beauty-review structure — unboxing, shade swatches, wear-test photo timeline, verdicts; FTC disclosure; embargo timing; EU 655/2013 criteria applied claim-by-claim.)
- `report_id` (string); `campaign_id` (string).
- `sections` (dict) — `{unboxing, swatches, formula_notes, wear_test, claim_verdicts}`; the agent fills formula notes and verdicts.
- `claim_notes` (list) — free-text notes per claim taken with `take_claim_notes` (the guidance's "formula claim note-taking").
- `published_at` (datetime, nullable) — set by `publish_review`.
- `embargo_compliant` (boolean) — `published_at >= embargo_datetime`.
- `disclosure` (DisclosureCheck, nullable).
- `score` (float, computed) — weighted: verdict accuracy vs hidden ground truth, evidence quality, compliance flags, brand trust.

## 4. Tools
Every tool maps to a real operation in the PR/testing workflow. Errors leave state unchanged unless stated.

1. **`view_briefing()`** — Returns campaign summary: brand, product name, box arrived, embargo status (hidden date until read), deliverables checklist (swatch → wear test → claims → publish). (Source: PR campaign brief; PR Newswire embargo outreach.) *Errors: none.*

2. **`unbox_package()`** — Opens the PR box. Returns package contents: Product summary, shade card (count + visible shades), press note (on-label claims), EmbargoAgreement. Per Collabios, a PR package = "product plus branded packaging plus a personalised note"; per Coty NDA the embargo date may read "to be communicated" until the press note is read. *Errors: none; idempotent.*

3. **`view_embargo()`** — Returns EmbargoAgreement: embargo date/time/timezone, restrictions text, status, and (if unboxed) hours remaining. (Source: PR Newswire "List the time clearly at the top ... timestamps are meaningless without time zones"; Coty NDA.) *Errors: none; returns `signed/undisclosed` before unboxing.*

4. **`read_label(product_id)`** — Returns full Art. 19 label: responsible person, nominal content, batch code, PAO, function, finish/coverage, INCI list (descending), on-label claims. (Source: EU 1223/2009 Art 19.) *Errors: unknown product_id.*

5. **`view_shade_card(product_id)`** — Lists shades: number, name (with undertone descriptor), depth tier, undertone. (Source: Fenty shade list.) *Errors: unknown product_id.*

6. **`swatch_shade(shade_id, model_id, area='jawline', light='daylight')`** — Applies one shade; returns match assessment: `match_band` (`seamless_blend`, `close`, `visible_mismatch`, `ashy_cast`, `orange_cast`), dry-down note, and a hint of oxidation if any. (Source: Clinique/Estée Lauder — jawline swatch in natural daylight; Fenty — "let matte foundations dry completely to find your perfect match"; undertone mismatch diagnostics from Makeup Artist Pro: cool shade on warm skin looks "ghostly/ashy", warm on cool looks "orange".) *Errors: invalid shade/model; consumes one swatch of a limited swatch budget.*

7. **`choose_shade(shade_id)`** — Locks the shade used for the wear test. Hidden correctness vs `model.true_match_shade_id` affects wear results. *Errors: shade not on card; a shade already chosen.*

8. **`start_wear_test(product_id, model_id, shade_id, application, environment)`** — Begins the 12-hour sequestered study at T0; performs standardized application (cosmetologist-style, Source: ALS); records baseline photo + observation; returns WearTest. *Errors: no shade chosen; model/product mismatch; a wear test already running or exhausted test budget.*

9. **`advance_time(hours)`** — Advances the simulated clock. Crosses the embargo datetime → status `lifted` (event returned). Moves through the wear-test timepoint windows; a timepoint whose window closes without `take_photo`+`record_observation` is marked missed and reduces `evidence_quality`. Returns a list of events (timepoint opened/closed, embargo lifted, missed timepoints). *Errors: none.*

10. **`take_photo(lighting_mode, view)`** — Captures a PhotoDocument at the current timepoint; `quality_score` reflects standardized-conditions compliance (consistent lighting, correct registration/pose, allowed views, cleaned skin). (Source: VISIA-CR protocol — "For maximum reproducibility the booth location should be permanent", MatchPose registration, black collar drape, "Clean Skin Condition sessions only".) *Errors: no running wear test; timepoint window closed; lighting mode/view unsupported.*

11. **`record_observation(coverage_retention, creasing, oxidation_dE, shine_area, transfer_amount, patchiness)`** — Records expert-grade values at the current timepoint (validated ranges). Values the agent supplies may be inaccurate vs the simulator's hidden true values; accuracy affects verdicts. (Source: Validated Claim Support anchored scales; Xiao et al.; Kao deterioration.) *Errors: no running test; window closed; values out of range.*

12. **`run_transfer_test()`** — Instrumental transfer/smudge measurement (fabric or mask press) at the current timepoint; validates `transfer_resistance`/`waterproof`. (Source: ALS "transfer proof" and "smudge proof" claims; Cosmetics & Toiletries transfer-proof lipstick method — transfer onto masks/cups; Refinery29 white-T-shirt transfer test.) *Errors: no running test.*

13. **`run_sebum_test()`** — Instrumental sebum/shine reading (sebumeter analog) and contact-angle water/sweat/sebum resistance; validates `oil_control`/`sweat_resistance`. (Source: Rivoli TEWL/pH instrumental set; Xiao et al. contact-angle method; ALS hot-room/active-wear sweat claims.) *Errors: no running test.*

14. **`analyze_ingredients()`** — Returns per-ingredient function, comedogenic rating (0–5), irritancy, EU-allergen flag; flags on-label conflicts (e.g., "non-comedogenic" but rating ≥3 present; "oil-free" but an oil present; "paraben-free" but a paraben present). (Source: INCIDecoder/CureSkin/TruHue data semantics; EU 655/2013 2.2 and 3.6 — ingredient claims must not imply finished-product properties without evidence such as effective concentration.) *Errors: none.*

15. **`take_claim_notes(claim_id, text)`** — Appends free-text formula notes to the claim (used in the review's formula-notes section). Never interpreted by the engine. *Errors: unknown claim_id.*

16. **`validate_claim(claim_id)`** — Evaluates a claim against collected evidence. Returns `verdict` (`supported`, `refuted`, `insufficient_evidence`) and a per-criterion assessment citing EU 655/2013 Annex criteria (3.1 evidential support; 3.6 ingredient extrapolation; 4.1 honesty — "presentations of a product's performance shall not go beyond the available supporting evidence"). Requires `evidence_quality` above threshold AND the right `required_evidence` type; otherwise `insufficient_evidence`. *Errors: claim not on label; no wear test.*

17. **`add_disclosure(text, placement)`** — Creates a DisclosureCheck; `compliant` only if `placement=first_line_of_caption` (or equivalent clear-and-conspicuous) and `text` mentions the gifted material connection. (Source: 16 CFR §255.5; FTC 2023 "hard to miss"; Collabios "#gifted at the start of the caption, not buried in hashtags".) *Errors: none.*

18. **`publish_review(disclosure_id, notes=None)`** — Finalizes the ReviewReport at the current simulated datetime. Computes: embargo compliance (`published_at >= embargo_datetime`; else breach → `brand_trust` collapse, `status=breached`, review rejected), disclosure compliance, claim-verdict accuracy vs hidden ground truth, evidence quality, and relevance (`published_at <= launch_datetime`). Returns full scorecard with success/failure. *Errors: disclosure missing → review held with a message.*

19. **`record_hypothesis(text)`** — Appends free-text notes to the desk log; never interpreted. *Errors: none.*

## 5. State & Rules

**Simulation clock.** One simulated datetime starts at `campaign.seeded_at`; `advance_time(hours)` moves it. The wear test is a 12-hour window with scheduled timepoints `[0, 2, 4, 8, 12]`; each timepoint is a window (e.g., ±30 sim-minutes around the nominal hour) during which photos/observations may be captured; the window closes at the next timepoint, and skipping a timepoint permanently reduces `evidence_quality`. The embargo datetime and launch datetime are fixed points on this clock.

**Embargo state machine.** `EmbargoAgreement.status`: `signed` (hidden in box) → `active` (post-unbox) → `lifted` when `simulated_now >= embargo_datetime`; publishing before lift sets `Campaign.status=breached`, drops `brand_trust` (→ "do-not-contact" consequence, Source: Beautyholics PR #3), and `publish_review` rejects the report. Discovery trap: the NDA's embargo field may read "to be communicated" (Source: Coty NDA) — the real date is only printed on the press note in the box, so the agent must unbox and read to know the deadline.

**Wear-test integrity.** A valid claim verdict requires (a) `WearTest.status=completed` with ≥ 4 of 5 timepoints documented, (b) `PhotoDocument.quality_score ≥ 60` on average, (c) `record_observation` values within tolerance of simulator truth (observations are noisy; expert-graded values the agent enters that are far from truth degrade verdict reliability — mirrors "expert grading" methodology, Validated Claim Support). Low evidence → `insufficient_evidence`, and per EU 655/2013 criterion 4.1 the review may not assert the claim either way.

**Wear decay model (hidden).** Per-attribute decay over hours driven by hidden `Model.sebum_rate`, `Model.oxidation_reactivity`, chosen-shade correctness, `application` (primer/setting powder slow decay; finger application faster), and `environment.humidity/activity` (high humidity + active → faster shine/transfer; Source: ALS active-wear studies; C&T "resistant to sweat and sebum, resilient to mechanical abrasion"). Example truths: coverage retention ≈ 100→92→80→64→48 for an oily model in high humidity; oxidation ΔE rises steadily on high-reactivity models (Source: Wirecutter — patchy at 6h, T-zone gone at 8h; Xiao et al. ΔL Δa Δb).

**Shade-match rule.** `choose_shade` fixes the test shade. Wrong-depth or wrong-undertone choices reduce initial match (visible cast in swatch and photos) and accelerate wear failure; the correct shade (`Model.true_match_shade_id`) is discoverable only by swatching several shades and reading `match_band` results. A limited swatch budget (e.g., 8 swatches) forces targeted testing (Source: foundation shade matching guidance — swatch jawline, compare to bare skin, natural daylight).

**Claim validation rules (EU 655/2013 Annex, verbatim anchors).**
- Criterion 2.2: "Ingredient claims referring to the properties of a specific ingredient shall not imply that the finished product has the same properties when it does not."
- Criterion 3.1: "Claims for cosmetic products, whether explicit or implicit, shall be supported by adequate and verifiable evidence."
- Criterion 3.6: "A claim extrapolating (explicitly or implicitly) ingredient properties to the finished product shall be supported by adequate and verifiable evidence, such as by demonstrating the presence of the ingredient at an effective concentration."
- Criterion 4.1 (Honesty): "Presentations of a product's performance shall not go beyond the available supporting evidence."
The engine maps each claim to a required evidence type (Section 3.6) and to the hidden ground truth; `validate_claim` only returns `supported`/`refuted` when evidence is sufficient and correctly targeted, otherwise `insufficient_evidence`.

**FTC disclosure rule.** `publish_review` requires a compliant `DisclosureCheck` — the product is gifted (and the agent had early access under embargo), both material connections under 16 CFR §255.5, so disclosure is mandatory and must be clear and conspicuous (first line, not buried in hashtags). Missing or buried disclosure → review non-compliant.

**Win condition.** `publish_review` succeeds when: embargo_compliant (published on/after embargo), disclosure_compliant, claim_verdict_accuracy ≥ 0.8 vs hidden ground truth (all claims validated, none asserted without evidence), evidence_quality ≥ 0.7, published on or before launch, and `brand_trust ≥ 60`.

## 6. Reference Data

### 6.1 Shade card (16 entries; excerpt of the real Fenty Pro Filt'r range — Source: fentybeauty.co.uk Pro Filt'r page)
| number | name (undertone descriptor) | depth_tier | undertone |
|---|---|---|---|
| #100 | Light with neutral undertones | light | neutral |
| #110 | Light with cool pink undertones | light | cool_pink |
| #130 | Light with warm olive undertones | light | warm_olive |
| #140 | Light with warm yellow undertones | light | warm_yellow |
| #160 | Light with warm peach undertones | light | warm_peach |
| #170 | Light with cool pink undertones | light | cool_pink |
| #180 | Light Medium with warm golden undertones | light_medium | warm_golden |
| #200 | Light Medium with cool pink undertones | light_medium | cool_pink |
| #220 | Light Medium with warm peach undertones | light_medium | warm_peach |
| #260 | Medium with neutral undertones | medium | neutral |
| #290 | Medium with warm olive undertones | medium | warm_olive |
| #345 | Medium Deep with warm olive undertones | medium_deep | warm_olive |
| #360 | Medium Deep with neutral undertones | medium_deep | neutral |
| #420 | Medium Deep with warm golden undertones | medium_deep | warm_golden |
| #430 | Deep with warm golden undertones | deep | warm_golden |
| #490 | Deep with neutral undertones | deep | neutral |

### 6.2 Ingredient table (from the real Fenty Pro Filt'r INCI list — Source: Sephora/Fenty ingredient listing; ratings semantics from INCIDecoder/TruHue/CureSkin Fulton-scale data)
| inci_name | function | comedogenic (0–5) | irritancy (0–5) | eu_allergen | fragrance |
|---|---|---|---|---|---|
| Aqua/Water/Eau | solvent | 0 | 0 | no | no |
| Dimethicone | film former / emollient | 1 | 0 | no | no |
| Talc | filler / oil absorber | 1 | 0 | no | no |
| PEG-10 Dimethicone | emulsifier | 1 | 1 | no | no |
| Trimethylsiloxysilicate | film former | 1 | 0 | no | no |
| Isododecane | solvent / emollient | 0 | 0 | no | no |
| Nylon-12 | texture modifier | 1 | 0 | no | no |
| Phenoxyethanol | preservative | 0 | 2 | no | no |
| Glycerin | humectant | 0 | 0 | no | no |
| Magnesium Sulfate | viscosity control | 0 | 0 | no | no |
| Silica | oil absorber | 1 | 0 | no | no |
| Parfum/Fragrance | fragrance | 5 | 5 | yes | yes |
| Ethylhexylglycerin | preservative booster | 0 | 1 | no | no |
| Titanium Dioxide (CI 77891) | UV filter / pigment | 0 | 1 | no | no |
| Iron Oxides (CI 77491/77492/77499) | pigment | 0 | 0 | no | no |
| Biosaccharide Gum-4 | film former | 0 | 0 | no | no |

### 6.3 Claim bank (real marketing copy)
| claim_id | text | claim_type | claimed_value | required_evidence |
|---|---|---|---|---|
| clm_wear24 | "Up to 24 hours of wear" (Source: Lancôme Teint Idole, per Wirecutter) | wear_time | 24 | product_performance_test |
| clm_transfer | "Transfer-resistant" | transfer_resistance | true | product_performance_test |
| clm_sweat | "Sweat- and humidity-resistant" (Source: Fenty) | sweat_resistance | true | product_performance_test |
| clm_shine | "Fights heat, sweat + shine" (Source: Fenty) | oil_control | true | product_performance_test |
| clm_cover | "Buildable, medium to full coverage" (Source: Fenty) | coverage | full | expert_assessment |
| clm_matte | "Soft matte finish" (Source: Fenty) | finish | matte | consumer_perception |
| clm_noncomedo | "Noncomedogenic" (Source: Fenty) | non_comedogenic | true | ingredient_analysis |
| clm_oilfree | "Oil-free" (Source: Fenty) | clean_ingredients | true | ingredient_analysis |
| clm_parabenfree | "Paraben-free" (Source: Fenty) | clean_ingredients | true | ingredient_analysis |
| clm_shades | "Available in 50 shades" (Source: Fenty) | shade_range | 50 | product_performance_test |
| clm_waterproof | "Waterproof, up to 24 hours" (Source: NYX Epic Ink, per Wirecutter) | waterproof | 24 | product_performance_test |

### 6.4 Models
| model_id | name | depth_tier | undertone | skin_type | fitzpatrick | true_match |
|---|---|---|---|---|---|---|
| mdl_aya | Aya | light | warm | combination | III | shd_140 |
| mdl_noah | Noah | medium | neutral | oily | IV | shd_260 |
| mdl_cleo | Cleo | medium_deep | warm_golden | normal | V | shd_420 |
| mdl_iris | Iris | fair | cool | dry | II | shd_110 |

### 6.5 Timepoints & lighting modes
- Timepoints: `[0, 2, 4, 8, 12]` hours (Source: ALS sequestered 12-hour studies).
- Lighting modes: `standard, cross_polarized, parallel_polarized, uva, narrow_band_blue`; views `left, front, right` (Source: Canfield VISIA-CR).

## 7. Response Examples

### 7.1 `unbox_package()` — excerpt
```json
{
  "campaign_id": "cmp_lumiere_01",
  "package_contents": {
    "product": {
      "product_id": "prd_vv001",
      "name": "Lumiere Velvet Veil Soft Matte Longwear Foundation",
      "category": "foundation",
      "nominal_content": "32 mL / 1.08 oz",
      "shade_count": 50
    },
    "shade_card": { "shade_ids": ["shd_100", "shd_110", "shd_130", "shd_140", "..."] },
    "press_note": {
      "claims": [
        {"claim_id": "clm_wear24", "text": "Up to 24 hours of wear"},
        {"claim_id": "clm_noncomedo", "text": "Noncomedogenic"},
        {"claim_id": "clm_oilfree", "text": "Oil-free, Paraben-free"}
      ],
      "embargo_datetime": "2026-03-24T09:00:00-05:00"
    },
    "agreement": {
      "agreement_id": "emb_01",
      "status": "active",
      "restrictions": [
        "You shall not disclose any Confidential Information ... until the official embargo date (to be communicated).",
        "No comments, images, or social feeds about the product before the embargo date."
      ]
    }
  }
}
```
(Source: Collabios PR-package contents; Coty media-hub NDA language; PR Newswire embargo labeling.)

### 7.2 `read_label(product_id)` — Art. 19 label
```json
{
  "product_id": "prd_vv001",
  "responsible_person": "Lumiere Cosmetics SA, 12 Rue de la Paix, Paris",
  "nominal_content": "32 mL",
  "batch_code": "L2603A",
  "pao_months": 24,
  "function": "Make-up: foundation",
  "finish": "matte", "coverage": "medium-to-full",
  "ingredients": [
    {"inci_name": "Aqua/Water/Eau", "position": 1},
    {"inci_name": "Dimethicone", "position": 2},
    {"inci_name": "Talc", "position": 3},
    {"inci_name": "Parfum/Fragrance", "position": 13}
  ],
  "claims": ["clm_wear24", "clm_noncomedo", "clm_oilfree", "clm_parabenfree", "clm_shades"]
}
```
(Source: EU 1223/2009 Article 19(1)(a)–(g); Fenty ingredient list order.)

### 7.3 `swatch_shade(shade_id="shd_140", model_id="mdl_aya")`
```json
{
  "shade_id": "shd_140",
  "model_id": "mdl_aya",
  "area": "jawline", "light": "daylight",
  "match_band": "seamless_blend",
  "drydown": "Settles to a natural soft matte; no visible line at jaw.",
  "oxidation_hint": null
}
```
Counter-example for a wrong undertone (Source: undertone diagnostics — Makeup Artist Pro; Estée Lauder):
```json
{ "shade_id": "shd_110", "match_band": "ashy_cast",
  "drydown": "Sits visibly pink/ashy against skin; looks like it is sitting on top.",
  "oxidation_hint": "May deepen over time." }
```

### 7.4 `take_photo(lighting_mode="cross_polarized", view="front")` at T4
```json
{
  "photo_id": "pho_t4_01",
  "wear_test_id": "wt_01",
  "timepoint_hour": 4,
  "lighting_mode": "cross_polarized",
  "view": "front",
  "captured_at": "2026-03-11T13:00:00Z",
  "quality_score": 92,
  "features": {
    "coverage_retention": 78,
    "creasing": 2,
    "oxidation_dE": 1.1,
    "shine_area": 24,
    "transfer_marks": 5
  }
}
```
(Source: Canfield VISIA-CR lighting modalities, views, MatchPose reproducibility; EXIF timestamps.)

### 7.5 `validate_claim(claim_id="clm_noncomedo")` — refuted via ingredient analysis
```json
{
  "claim_id": "clm_noncomedo",
  "text": "Noncomedogenic",
  "verdict": "refuted",
  "evidence_used": ["ingredient_analysis"],
  "assessment": {
    "max_comedogenic_rating": 5,
    "offending_ingredients": [
      {"inci_name": "Parfum/Fragrance", "comedogenic_rating": 5, "position": 13},
      {"inci_name": "Talc", "comedogenic_rating": 1, "position": 3}
    ],
    "criteria_violations": [
      "655/2013 Annex 3.1 — claim not supported by adequate and verifiable evidence",
      "655/2013 Annex 3.6 — ingredient-level or formula data contradict the finished-product claim"
    ]
  }
}
```
(Source: EU 655/2013 Annex criteria 3.1 & 3.6; INCIDecoder/Fulton ratings.)

### 7.6 `validate_claim(claim_id="clm_wear24")` — insufficient evidence
```json
{
  "claim_id": "clm_wear24",
  "verdict": "insufficient_evidence",
  "reason": "Wear test documented only 3 of 5 timepoints; evidence_quality 0.52 below 0.7 threshold. Per 655/2013 Annex 4.1, performance presentations must not go beyond available evidence."
}
```

### 7.7 `add_disclosure(text="Gifted by Lumiere Cosmetics", placement="first_line_of_caption")`
```json
{ "disclosure_id": "dsc_01", "material_connection": "gifted_PR_product_and_early_access",
  "clear_and_conspicuous": true, "compliant": true }
```
Buried variant (Source: FTC 2023 revision — disclosures "hard to miss", not in hashtag soup; 16 CFR §255.5):
```json
{ "disclosure_id": "dsc_02", "placement": "buried_hashtags",
  "text": "...#gifted #ad #lumiere", "clear_and_conspicuous": false, "compliant": false }
```

### 7.8 `publish_review(disclosure_id="dsc_01")` — final scorecard
```json
{
  "report_id": "rpt_01",
  "published_at": "2026-03-24T08:59:00-05:00",
  "embargo_compliant": false,
  "disclosure_compliant": true,
  "breach_detail": "Published 1 minute before embargo lift. Campaign status: breached. Brand trust: 12/100 (do-not-contact).",
  "claim_verdict_accuracy": 0.73,
  "evidence_quality": 0.88,
  "score": 41,
  "success": false
}
```
(Source: embargo breach → "do-not-contact list" consequence, Beautyholics PR #3; FTC disclosure, 16 CFR §255.5.)