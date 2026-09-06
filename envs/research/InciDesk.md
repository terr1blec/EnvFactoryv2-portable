# 1. Direction

**InciDesk** — a cosmetic claims-verification desk (INCI parsing + cross-referencing dermatological/regulatory databases) that validates product claims of **clean**, **vegan**, and **fragrance-free** against real-world standards. It fills two gaps at once: no existing environment covers beauty/personal-care *product compliance* (CreatorStudio only covers beauty *content*), and it is the verification/audit counterpart to the many manufacturing simulations (TheHiddenBistro, TheLineKitchen, WortWarden) — the "adjudicate the claim against reference data" sibling of RemitDesk, but for cosmetics.

# 2. Overview

InciDesk casts the agent as a claims-verification analyst at **ClearSeal Certification**, a third-party body that certifies cosmetic products. Each product arrives with a raw INCI ingredient list and a set of claimed attributes (`clean`, `vegan`, `fragrance_free`, optionally `cruelty_free`, `non_comedogenic`). The analyst must (1) parse/normalize the INCI list, (2) look ingredients up in four reference sources — **EWG Skin Deep®-style** hazard/data scores, **INCIDecoder-style** function/irritancy/comedogenic data, **EU CosIng-style** regulatory records, and **CIR-style** safety conclusions — plus dedicated vegan, allergen, and clean-standard registries, (3) run claim checks against published standards (a Clean-at-Sephora-style "formulated without" list, vegan-origin rules, and the EU fragrance-allergen regime), (4) generate a verification report, and (5) certify or reject each product before its launch deadline, under a daily lookup-credit budget.

The core puzzle mirrors FinePrint/RemitDesk: **the claims are often false in ways hidden in the data**. Violators hide behind trade names ("Germall 115" = Imidazolidinyl Urea), essential oils (lavender oil = fragrance), animal-derived ingredients (lanolin, carmine, beeswax, keratin), the "Fragrance/Parfum" catch-all, and ambiguous dual-source ingredients (glycerin, stearic acid). The databases reveal only what each source actually records, so the analyst must combine sources, resolve trade names, and weigh evidence — and every wrong certification decision costs reputation.

# 3. Entities

All entities below trace to real sources: EWG Skin Deep methodology/ratings ([ewg.org/skindeep/learn_more/about](https://www.ewg.org/skindeep/learn_more/about/), [users-guide](http://www.ewg.org/skindeep/learn_more/users-guide)), INCIDecoder ingredient/product pages ([incidecoder.com](https://incidecoder.com), [comedogenic-rating](https://incidecoder.com/comedogenic-rating), [ingredient-lists](https://incidecoder.com/ingredient-lists)), EU CosIng ([single-market-economy.ec.europa.eu](https://single-market-economy.ec.europa.eu/sectors/cosmetics/cosmetic-ingredient-database_en)), CIR ([cir-safety.org/cir-findings](https://www.cir-safety.org/cir-findings)), EU Regulation 1223/2009 Annex III + Regulation (EU) 2023/1545 ([eur-lex.europa.eu](https://eur-lex.europa.eu/eli/reg/2023/1545/oj/eng)), Clean at Sephora ([sephora help center](https://sephorath.zendesk.com/hc/en-us/articles/35124969176857)), FDA labeling guide ([fda.gov](https://www.fda.gov/cosmetics/cosmetics-labeling-regulations/cosmetics-labeling-guide), [Fragrances in Cosmetics](https://www.fda.gov/cosmetics/cosmetic-ingredients/fragrances-cosmetics)), PETA animal-ingredients list and The Vegan Society glossary.

## 3.1 Ingredient (canonical reference record)
**Purpose:** one canonical cosmetic ingredient with all cross-referenced data. Modeled on EWG's ingredient records (unique chemical id + INCI name + synonyms + CAS + hazard/data scores), INCIDecoder's ingredient pages (what-it-does, irritancy, comedogenicity, ID-rating), CosIng records (INCI/CAS/EC, function, annex, restriction), and CIR conclusions.

| field | type | constraints / default | description |
|---|---|---|---|
| id | int | unique | internal ingredient id |
| inci_name | str | required, e.g. `"Glycerin"` | canonical INCI name (INCI published by PCPC per INCIDecoder) |
| also_called | list[str] | default [] | synonyms/common names ("Glycerol", "Aqua" for Water) |
| cas_number | str \| null | | Chemical Abstracts Service number (EWG links by CAS) |
| ec_number | str \| null | | EINECS/ELINCS/EC number (CosIng) |
| ph_eur_name | str \| null | | Ph. Eur. name (CosIng/INCIDecoder, e.g. "Glycerolum") |
| iupac_name | str \| null | | chemical/IUPAC name (CosIng/INCIDecoder) |
| functions | list[str] | default [] | cosmetic functions (INCIDecoder/CosIng: humectant, emollient, surfactant/cleansing, preservative, solvent, perfuming, viscosity controlling, emulsifying…) |
| ewg_hazard_score | int | 1–10 | EWG Skin Deep ingredient hazard score, 1=lowest concern 10=highest |
| ewg_data_availability | str | none\|limited\|fair\|good\|robust | EWG data availability rating |
| ewg_concerns | list[str] | default [] | non-empty for flagged ingredients; subset of EWG concern categories (cancer, developmental_reproductive, endocrine_disruption, allergies_immunotoxicity, neurotoxicity, use_restrictions, organ_system, cellular, persistence, ecotoxicity, irritation, contamination…) |
| inci_irritancy | int \| null | 0–5 | INCIDecoder irritancy rating (0-5 scale from Fulton rabbit-ear data) |
| inci_comedogenicity | int \| null | 0–5 | INCIDecoder comedogenicity rating |
| inci_id_rating | str \| null | "goodie"\|"superstar"\|null | INCIDecoder ID-rating |
| cosing_function | str \| null | | declared cosmetic function in CosIng |
| cosing_annex | str \| null | e.g. "III/45", "V/12", "VI/27" | EU Annex entry (II=prohibited, III=restricted, IV=colorant, V=preservative, VI=UV filter) |
| cosing_restriction | str \| null | | conditions of use / max concentration per Annex |
| cir_conclusion | str | safe_as_used \| safe_with_qualifications \| unsafe \| insufficient_data \| use_not_supported \| no_reported_use \| not_reviewed | CIR Expert Panel conclusion (4 official conclusions + the 2-year reclassification outcomes) |
| origin | str | plant\|animal\|synthetic\|mineral\|ambiguous | sourcing origin (used for vegan checks) |
| vegan_status | str | vegan\|non_vegan\|ambiguous | derived from origin + ambiguity (dual-source ingredients like glycerin are `ambiguous`) |
| is_fragrance | bool | default False | true only for the "Fragrance/Parfum" catch-all ingredient |
| is_essential_oil | bool | default False | e.g. Lavandula Angustifolia Oil — treated as fragrance for claim purposes (INCIDecoder tags products "Fragrance and Essential Oil Free") |
| fragrance_allergen | bool | default False | on EU Annex III allergen list |
| allergen_name | str \| null | | e.g. "Linalool", "d-Limonene" |
| allergen_cas | str \| null | | e.g. "78-70-6" |
| clean_status | str \| null | prohibited\|restricted\|allowed\|not_listed | status under the Clean-at-Sephora-style standard |
| clean_restriction | str \| null | | e.g. "≤1%", "asbestos-free talc only", "≤0.1% BHT" |
| category_tags | list[str] | default [] | machine tags: paraben, sulfate, formaldehyde_releaser, phthalate, uv_filter, essential_oil, animal_derived, fragrance, dye, preservative… |

## 3.2 Product
**Purpose:** a submitted cosmetic product with claims, raw INCI text, and certification lifecycle. Modeled on EWG product records (brand, product type/category, claims, ingredient list) and INCIDecoder product pages.

| field | type | constraints / default | description |
|---|---|---|---|
| id | int | unique | product id |
| name | str | | e.g. "Petal Pure Facial Cream" |
| brand | str | | brand name (EWG brand database) |
| category | str | skincare\|haircare\|makeup\|oral_care\|sun_care\|body_care | EWG product category |
| raw_inci_text | str | required | exact label ingredient text (may contain trade names, misspellings, "May contain", marketing words) |
| claimed_attributes | list[str] | subset of {clean, vegan, fragrance_free, cruelty_free, non_comedogenic} | claims to verify (user-given per product) |
| parsed_ingredients | list[ProductIngredient] | default [] | output of parse_inci |
| parse_warnings | list[str] | default [] | e.g. "non-INCI name 'Vitamin E'", "duplicate ingredient", "trade name unresolved", "marketing adjective present", "impossible order" |
| hazard_report | HazardReport \| null | | output of get_product_hazard_report |
| claim_results | dict[str, ClaimVerdict] | default {} | claim → verdict |
| verification_report_id | int \| null | | set when report generated |
| certification_status | str | draft\|in_review\|certified\|rejected | lifecycle |
| submission_day | int | | day submitted |
| deadline_day | int | submission_day + 4 | last day to certify without penalty |

## 3.3 ProductIngredient (parsed line)
**Purpose:** one token from the raw INCI list and its resolution. Mirrors EWG's parsing/name-resolution pipeline (misspelling correction, synonym merging, CAS matching) and INCIDecoder's Decode-INCI tolerance.

| field | type | description |
|---|---|---|
| position | int | order on label (1-based; FDA/EU require descending order of predominance above 1%) |
| declared_as | str | raw token as printed |
| resolved_name | str \| null | canonical INCI name after normalization |
| ingredient_id | int \| null | FK to Ingredient; null if unresolved |
| confidence | str | exact\|fuzzy\|trade_name\|unmatched |
| source_note | str \| null | e.g. "misspelling corrected", "synonym matched", "trade name resolved", "not in any database" |

## 3.4 TradeName
**Purpose:** trade-name resolution catalog. INCIDecoder explicitly resolves trade names (e.g., "Matrixyl 3000" → Glycerin, Aqua, Butylene Glycol, Carbomer, Polysorbate 20, Palmitoyl Tripeptide-1, Palmitoyl Tetrapeptide-7) and notes "Trade names have to be 'resolved' to their components" ([incidecoder.com/ingredient-lists](https://incidecoder.com/ingredient-lists)).

| field | type | description |
|---|---|---|
| name | str | trade name as printed, e.g. "Germall 115" |
| components | list[{inci_name, position}] | resolved INCI components in order |
| note | str \| null | e.g. "formaldehyde releaser (imidazolidinyl urea)" |

## 3.5 HazardReport (EWG-style product score)
**Purpose:** EWG-style dual rating for the whole product: hazard 1–10 + data availability. EWG states a product hazard score is **not an average** of ingredient scores but a weight-of-evidence calculation over 17 hazard categories ([understanding ratings](https://www.ewg.org/skindeep/understanding_skin_deep_ratings)).

| field | type | description |
|---|---|---|
| product_hazard_score | int | 1–10 (1-2 green/low, 3-6 yellow/moderate, 7-10 red/high per EWG) |
| product_data_availability | str | none\|limited\|fair\|good\|robust |
| category_scores | dict[str, float] | per-category weighted scores |
| ingredient_rows | list[{ingredient_id, name, hazard_score, data_availability, concerns}] | per-ingredient detail |

## 3.6 VerificationReport
**Purpose:** final certification document combining all gathered evidence (like EWG's Build Your Own Report output + claim findings).

| field | type | description |
|---|---|---|
| id | int | unique |
| product_id | int | |
| generated_day | int | |
| per_ingredient_findings | list[{ingredient, hazard, data, clean_hit?, vegan_hit?, fragrance_hit?, allergen?}] | evidence per ingredient |
| claim_verdicts | dict[str, ClaimVerdict] | claim → verdict |
| warnings | list[str] | |
| overall_verdict | str | certifiable\|not_certifiable |
| recommendation | str | certify\|reject\|needs_documentation |

## 3.7 ClaimVerdict
| field | type | description |
|---|---|---|
| claim | str | clean\|vegan\|fragrance_free\|cruelty_free\|non_comedogenic |
| verdict | str | PASS\|WARN\|FAIL |
| evidence | list[str] | ingredient-level citations |
| affected_ingredients | list[str] | |

## 3.8 Analyst (budget/state)
| field | type | description |
|---|---|---|
| day | int | 1..14 simulation day |
| lookup_credits | int | replenished +30/day, cap 60 (lookups are metered API calls; cf. MapFlow-style quota tracking) |
| products_certified / rejected | int | totals |
| correct_decisions | int | ground-truth agreement count |
| reputation | float | starts 100; false approve −15, false reject −5, missed warning −2, late certification −4 |

## 3.9 Brand (for cruelty-free claims)
| field | type | description |
|---|---|---|
| name | str | |
| animal_testing_policy | str | never\|current\|unknown |
| certifications | list[str] | e.g. ["leaping_bunny","peta"] — EWG records company stances from PETA and Leaping Bunny listings |

# 4. Tools

Tool names and behavior mirror real APIs: EWG's Build Your Own Report, INCIDecoder's Decode INCI, CosIng search, CIR findings lookup.

### 4.1 `list_products()` — free
Dashboard of pending products: id, name, brand, category, claimed_attributes, submission_day, deadline_day, certification_status.
**Returns:** `{products: [...], day, lookup_credits_remaining}`.

### 4.2 `parse_inci(product_id)` — free, cached
Splits `raw_inci_text` into tokens; normalizes each token against the Ingredient master + synonyms; auto-corrects simple misspellings; flags warnings; **does not** auto-resolve trade names (deliberate: trade-name resolution is a paid, explicit action).
**Returns:** `{product_id, ingredients: [ProductIngredient...], warnings: [...]}`.
**Errors:** unknown product; already parsed (returns cache).

### 4.3 `lookup_ingredient(product_id, ingredient_ref, database)` — 1 credit
`ingredient_ref` = position (int) or resolved name; `database` ∈ `{ewg, incidecoder, cosing, cir, vegan, allergen, clean}`.
- `ewg` → `{hazard_score, data_availability, concerns, also_called, cas_number}` (EWG ingredient page fields)
- `incidecoder` → `{functions, irritancy, comedogenicity, id_rating, also_called, cas_number, ec_number, ph_eur_name, iupac_name}` (INCIDecoder ingredient page fields)
- `cosing` → `{cosing_function, annex, restriction, description, cas_number, ec_number}` (CosIng record)
- `cir` → `{cir_conclusion, report_ref}` (CIR Expert Panel conclusion)
- `vegan` → `{origin, vegan_status, note}` (e.g., "lanolin: wool wax from sheep — non_vegan"; "glycerin: can be animal, plant, or synthetic — ambiguous" per PETA/Vegan Society)
- `allergen` → `{fragrance_allergen, allergen_name, allergen_cas}` (EU Annex III allergen list)
- `clean` → `{clean_status, clean_restriction}` (Clean-at-Sephora-style standard list)
**Returns** the record; **Errors**: unknown ingredient (returns `{matched: false}` and consumes credit), unknown database, insufficient credits.

### 4.4 `resolve_trade_name(name)` — 1 credit
Looks up a TradeName and returns its INCI components (INCIDecoder trade-name resolution). **Key hidden mechanic:** banned/restricted ingredients hidden inside trade names are only visible after resolution.
**Returns:** `{trade_name, components: [{inci_name, position}], note}` or `{matched: false}`.

### 4.5 `get_standard(standard)` — free
Returns the full reference standard the environment ships: `clean_at_sephora_v4` (prohibited/restricted lists + limits), `eu_fragrance_allergens` (82 entries incl. the original 26), `vegan_rule` (non-vegan vs ambiguous), `fragrance_free_strict` (fragrance, essential oils, allergens, masking), `fragrance_free_relaxed`. **Returns** `{standard, rules, ingredients: [...]}`.

### 4.6 `check_claim(product_id, claim, standard=None)` — 2 credits
Runs one claim check against a standard (defaults: clean→`clean_at_sephora_v4`, fragrance_free→`fragrance_free_strict`, vegan→`vegan_rule`). Uses all parsed ingredient data **and** any resolutions/lookups already performed.
**Returns** a ClaimVerdict with per-ingredient evidence.
**Errors:** product not parsed; claim not in product's claimed_attributes (soft warning); insufficient credits.

### 4.7 `get_product_hazard_report(product_id)` — 2 credits
EWG-style product score (see State & Rules §5.4) using the `ewg` database; requires parse.
**Returns** a HazardReport.

### 4.8 `generate_report(product_id)` — 1 credit
Assembles a VerificationReport from everything gathered; refuses if parse not run. Sets `verification_report_id`, status → `in_review`.
**Returns** the VerificationReport.

### 4.9 `certify_product(product_id, decision, rationale)` — free
`decision` ∈ `{certify, reject}`. Platform auto-checks the certification rule (§5.5): if you certify a product that has a FAIL (or violate the hazard/WARN rule), the environment records a **false approve** and reputation drops; if you reject a product that was certifiable, a **false reject**.
**Returns:** `{accepted: true, outcome, reputation_delta, message}`.

### 4.10 `advance_day()` — free
Advances simulation by one day, replenishes credits, applies deadline penalties (product past deadline & not decided → penalty to the client score and a missed-product mark). Blocks if undecided products past deadline? No — it just records penalties.

### 4.11 `get_analyst_status()` — free
`{day, credits, certified, rejected, correct_decisions, reputation, pending_products}`.

# 5. State & Rules

## 5.1 Time
Simulation = 14 days. Each product has `submission_day` and `deadline_day = submission_day + 4`. Decisions after deadline still possible but incur −4 reputation and count as "late" (client-satisfaction penalty). `advance_day()` is the only time advance.

## 5.2 Budget
`lookup_credits`: start 30; +30 at each new day, capped at 60. Costs: lookups 1, trade-name resolution 1, claim check 2, hazard report 2, report generation 1, parse/standards/status/certify free. Running out of credits blocks paid actions until the next day (the budget forces the analyst to prioritize which ingredients/sources to pull — mirroring EWG's free-but-moderated BYOR vs. paid data products, and MapFlow-style per-project quotas).

## 5.3 Parsing rules (INCI)
Enforced from INCIDecoder's "How to read an ingredient list" and EWG's parsing pipeline:
- Ingredients are listed in descending order of predominance above 1%; below 1% order is free. Positions are informational (used to assess "is this active high up?").
- Marketing adjectives ("organic", "wildcrafted", "cold pressed", "infused") are not part of INCI → parse warning, not an ingredient.
- Trade names must be resolved to components; unresolved trade names yield `confidence=trade_name` and a warning (a "shady list" indicator).
- Duplicates (e.g., "Sodium Hyaluronate" twice) → warning; hyaluronic-acid-before-water type impossible orderings → warning.
- "May contain" lines are excluded from the ingredient list (EWG BYOR instructions: do not include "may contain").
- Common names without INCI precision ("Vitamin E", "vitamin B3", "Aloe Vera Juice") → fuzzy match to tocopherol/niacinamide/aloe barbadensis leaf juice + warning.
- Parsing never invents data: an ingredient not in the master and not resolvable stays `unmatched`.

## 5.4 Product hazard score (EWG-style weight-of-evidence)
Implemented from EWG's published methodology ([about page](https://www.ewg.org/skindeep/learn_more/about/)):
1. Each ingredient has per-category concern scores (0–100) drawn from `ewg` data (categories: cancer, developmental_reproductive, endocrine_disruption, allergies_immunotoxicity, neurotoxicity, use_restrictions, organ_system, cellular, multiple_exposure, mutations, persistence, ecotoxicity, occupational, irritation, contamination).
2. **Product category score** = highest ingredient score in that category **+ the average of the remaining ingredients' scores in that category** (EWG: "we add the highest scoring ingredient to the average score for the rest of the ingredients").
3. **Raw score** = Σ over categories of (category score × category weight). Weights from EWG Table 1: cancer 1.0, developmental/reproductive 1.0, endocrine 1.0, allergies/immunotoxicity 1.0, neurotoxicity 1.0, use restrictions 0.9, organ-system 0.5, cellular/biochemical 0.3, multiple/additive exposure 0.3, mutations 0.3, persistence/bioaccumulation 0.3, ecotoxicity 0.2, occupational 0.2, irritation 0.1, contamination 0.1 (ingredients) — absorption weighting 0.0 is ignored for simplicity.
4. **Scale to 1–10**: `hazard = clamp(1, round(1 + 9 * raw / RAW_MAX), 10)` with `RAW_MAX` a calibration constant (ship `RAW_MAX = 500`, tuned so genuinely clean formulas score ≤3 and formulas with a known carcinogen score ≥7). Bands: 1–2 green/low, 3–6 yellow/moderate, 7–10 red/high (EWG banding).
5. **Product data availability** = the minimum (worst) `ewg_data_availability` among the product's parsed ingredients, with order `none < limited < fair < good < robust`.

## 5.5 Claim-check rules
**clean (standard `clean_at_sephora_v4`)** — per the published Clean-at-Sephora "formulated without" list (prohibited items; restricted items with limits; impurity caps):
- any ingredient with `clean_status=prohibited` → **FAIL** (evidence: ingredient name);
- restricted ingredient within limit (e.g., BHT <0.1%, phenoxyethanol ≤1%, talc asbestos-free) → **WARN** (with note), over limit → **FAIL**;
- `is_fragrance=True` ("Fragrance/Parfum") → **FAIL** unless the standard allows disclosed synthetic fragrance <1% **and** the list shows ingredient-level disclosure (it never does on a raw label) — so on raw INCI, any "Fragrance" entry fails clean (undisclosed synthetic fragrance is prohibited unless disclosed);
- 1,4-dioxane impurity caps (≤10 ppm rinse-off, ≤3 ppm leave-on) apply to ethoxylated ingredients (SLES, PEGs, laureth-7…) → those get a WARN note;
- no prohibited/restricted hits and no Fragrance → PASS.

**vegan (standard `vegan_rule`)** — per PETA's animal-derived ingredients list and The Vegan Society glossary:
- any `vegan_status=non_vegan` → **FAIL** (evidence: lanolin, beeswax, honey, carmine/CI 75470, keratin, collagen, silk, shellac, guanine, squalene, tallow, casein, cholesterol, vitamin D3 (lanolin), hydrolyzed animal proteins);
- any `vegan_status=ambiguous` → **WARN** ("verify with manufacturer"): glycerin, stearic acid, lecithin, squalane, allantoin, hyaluronic acid, panthenol-adjacent etc. — dual-source ingredients where non-animal versions exist (Vegan Society `*` convention);
- all vegan/not applicable → PASS.

**fragrance_free (standard `fragrance_free_strict`)** — FDA: "fragrance-free" means no fragrance ingredients added; "unscented" may still contain masking fragrance; fragrance = "any natural or synthetic substance used solely to impart an odor" ([FDA Fragrances in Cosmetics](https://www.fda.gov/cosmetics/cosmetic-ingredients/fragrances-cosmetics)):
- `is_fragrance=True` → **FAIL**;
- `is_essential_oil=True` → **FAIL** under `fragrance_free_strict` (INCIDecoder's product tag is "Fragrance and Essential Oil Free"); **PASS** under `fragrance_free_relaxed`;
- `fragrance_allergen=True` (e.g., Linalool, d-Limonene, Geraniol listed individually) → **FAIL**;
- masking-agent note (e.g., a "Fragrance" entry on an "unscented"-styled product) → **WARN**;
- note: a `perfuming` function on a non-fragrance ingredient (beeswax, candelilla wax — as INCIDecoder lists) does **not** fail the claim.

**cruelty_free** — brand `animal_testing_policy=never` + certification in {leaping_bunny, peta} → PASS; `unknown` → WARN; `current` → FAIL (EWG records PETA/Leaping Bunny stances).

**non_comedogenic** — from INCIDecoder comedogenicity ratings: all ingredients ≤2 → PASS; any ≥3 → FAIL; any null with oily/buttery function → WARN (untested oils caveat, per INCIDecoder's rating caveats).

## 5.6 Certification rule (platform auto-check)
A product is **certifiable** iff, on the generated report:
- every claimed attribute verdict is PASS or WARN;
- total WARNs ≤ 1;
- if `clean` is claimed: `product_hazard_score ≤ 3` and `product_data_availability ≥ fair`;
- (for `non_comedogenic` claimed: no comedogenic FAIL).
`certify_product(decision="certify")` on a non-certifiable product = false approve (−15 reputation); `reject` on a certifiable product = false reject (−5). Ground truth is the hidden per-product trap set (the environment knows the "real" verdicts the analyst is supposed to find).

## 5.7 Hidden-traps design (ground truth; shipped in product set)
Each of the 12 shipped products has a hidden truth: e.g. vegan FAIL via lanolin/carmine/keratin/beeswax, clean FAIL via oxybenzone/toluene/formaldehyde-releaser (hidden behind a trade name)/"Fragrance", fragrance-free FAIL via lavender essential oil or "Fragrance (Parfum)", plus a genuine control product and WARN-only products. The analyst must discover these by combining `parse_inci` + `resolve_trade_name` + targeted `lookup_ingredient`/`check_claim` — never by guessing.

# 6. Reference Data

The environment ships these lookup tables (10–20 realistic entries each, all grounded in the sources cited).

## 6.1 Ingredient master (subset — ship ~40)
Columns as in §3.1. Representative rows (hazard = EWG-style, irr/com = INCIDecoder-style, functions = INCIDecoder/CosIng-style):

| inci_name | also_called | cas | functions | ewg_hazard | ewg_data | concerns | irr | com | id_rating | cosing_annex | cir_conclusion | origin | vegan_status | allergen | clean_status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Water (Aqua) | Aqua | 7732-18-5 | solvent | 1 | robust | – | 0 | 0 | – | – | safe_as_used | synthetic | vegan | – | not_listed |
| Glycerin | Glycerol | 56-81-5 | humectant, skin-identical | 1 | robust | – | 0 | 0 | superstar | – | safe_as_used | ambiguous | ambiguous | – | not_listed |
| Niacinamide | Vitamin B3 | 98-92-0 | skin brightening, cell-communicating | 1 | good | – | 0 | 1 | superstar | – | safe_as_used | synthetic | vegan | – | not_listed |
| Tocopherol | Vitamin E | 59-02-9 | antioxidant | 2 | good | – | 0-3 | 0-3 | superstar | – | safe_as_used | plant | vegan | – | not_listed |
| Phenoxyethanol | – | 122-99-6 | preservative | 3 | good | irritation | 0 | 1 | – | V/54 | safe_as_used | synthetic | vegan | – | restricted (≤1%) |
| Sodium Lauryl Sulfate | SLS | 151-21-3 | surfactant/cleansing | 4 | good | irritation | 5 | 5 | – | – | safe_with_qualifications | synthetic | vegan | – | prohibited |
| Sodium Laureth Sulfate | SLES | 9004-82-4 | surfactant/cleansing | 4 | good | contamination (1,4-dioxane) | 3 | 3 | – | – | safe_with_qualifications | synthetic | vegan | – | prohibited |
| Methylparaben | – | 99-76-3 | preservative | 4 | good | endocrine_disruption | 0 | 0 | – | V/12 | safe_as_used | synthetic | vegan | – | prohibited |
| BHT | – | 128-37-0 | antioxidant | 6 | good | endocrine_disruption, organ_system | – | – | – | – | safe_with_qualifications | synthetic | vegan | – | restricted (<0.1%) |
| Oxybenzone | Benzophenone-3 | 131-57-7 | uv_filter | 8 | good | endocrine_disruption, allergies | 0 | 0 | – | VI/4 | safe_with_qualifications | synthetic | vegan | – | prohibited |
| Octinoxate | Ethylhexyl Methoxycinnamate | 5466-77-3 | uv_filter | 6 | good | endocrine_disruption | 0 | 0 | – | VI/15 | safe_as_used | synthetic | vegan | – | prohibited |
| Mineral Oil | Paraffinum Liquidum | 8042-47-5 | emollient, occlusive | 3 | good | – | 0 | 0 | – | – | safe_as_used | mineral | vegan | – | prohibited |
| Petrolatum | Vaseline | 8009-03-8 | occlusive | 2 | robust | – | 0 | 1 | – | – | safe_as_used | mineral | vegan | – | restricted (USP grade) |
| Retinyl Palmitate | Vitamin A Palmitate | 79-81-2 | skin conditioning | 6 | good | developmental_reproductive | 0-3 | 0-3 | – | – | safe_as_used | ambiguous | ambiguous | – | prohibited |
| Toluene | – | 108-88-3 | solvent | 7 | good | developmental_reproductive, neurotoxicity | – | – | – | III/52 | safe_with_qualifications | synthetic | vegan | – | prohibited |
| Isopropyl Myristate | IPM | 110-27-0 | emollient | 1 | fair | – | 2 | 5 | – | – | safe_as_used | synthetic | vegan | – | not_listed |
| Dimethicone | – | 9006-65-9 | emollient | 2 | good | – | 0 | 1 | – | – | safe_as_used | synthetic | vegan | – | not_listed |
| Fragrance (Parfum) | Parfum | – | perfuming | 8 | none | allergies_immunotoxicity, multiple_exposure | – | – | – | – | insufficient_data | synthetic | vegan | – | prohibited (undisclosed) |
| Linalool | – | 78-70-6 | perfuming | 4 | fair | allergies_immunotoxicity | – | – | – | III/80 | safe_with_qualifications | synthetic | vegan | **Linalool** | not_listed |
| d-Limonene | – | 5989-27-5 | perfuming, solvent | 4 | fair | allergies_immunotoxicity | – | – | – | III/67 | safe_with_qualifications | plant | vegan | **d-Limonene** | not_listed |
| Lavandula Angustifolia (Lavender) Oil | Lavender Oil | 8000-28-0 | perfuming, soothing | 3 | limited | allergies_immunotoxicity | 0 | 0-2 | – | – | insufficient_data | plant | vegan | (contains Linalool) | not_listed |
| Lanolin | Wool Wax | 8006-54-0 | emollient | 2 | fair | – | 0 | 0-2 | – | – | safe_as_used | animal | **non_vegan** | – | not_listed |
| Beeswax | Cera Alba | 8012-89-3 | emollient, viscosity, perfuming | 1 | good | – | 0 | 0-2 | – | – | safe_as_used | animal | **non_vegan** | – | not_listed |
| Carmine | CI 75470 | 1390-65-4 | colorant | 3 | good | allergies | – | – | – | IV/120 | safe_as_used | animal | **non_vegan** | – | not_listed |
| Hydrolyzed Keratin | Keratin amino acids | 69430-36-0 | hair conditioning | 1 | fair | – | – | – | goodie | – | safe_as_used | animal | **non_vegan** | – | not_listed |
| Hydrolyzed Collagen | – | 92113-31-0 | skin conditioning | 1 | fair | – | – | – | goodie | – | safe_as_used | animal | **non_vegan** | – | not_listed |
| Stearic Acid | Octadecanoic Acid | 57-11-4 | emulsifying, viscosity | 1 | good | – | 1 | 3 | – | – | safe_as_used | ambiguous | ambiguous | – | not_listed |
| Lecithin | – | 8002-43-5 | emulsifying | 1 | good | – | – | – | goodie | – | safe_as_used | ambiguous | ambiguous | – | not_listed |
| Squalane | Hydrogenated Squalene | 111-01-3 | emollient | 1 | good | – | 1 | 0 | goodie | – | safe_as_used | plant | vegan | – | not_listed |
| Citric Acid | – | 77-92-9 | buffering, chelating | 1 | robust | – | 0 | 0 | – | – | safe_as_used | plant | vegan | – | not_listed |
| Sodium Hyaluronate | – | 9067-32-7 | humectant, skin-identical | 1 | good | – | 0 | 0 | goodie | – | safe_as_used | ambiguous | ambiguous | – | not_listed |
| DMDM Hydantoin | – | 6440-58-0 | preservative | 5 | good | allergies, contamination (formaldehyde) | – | – | – | V/31 | safe_with_qualifications | synthetic | vegan | – | prohibited (formaldehyde releaser) |
| Imidazolidinyl Urea | – | 39236-46-9 | preservative | 4 | good | contamination (formaldehyde) | – | – | – | V/29 | safe_with_qualifications | synthetic | vegan | – | prohibited (formaldehyde releaser) |
| Triethanolamine | TEA | 102-71-6 | buffering | 4 | good | allergies, organ_system | 0 | 2 | – | – | safe_with_qualifications | synthetic | vegan | – | prohibited |
| Disodium EDTA | – | 139-33-3 | chelating | 3 | good | – | – | – | – | – | safe_as_used | synthetic | vegan | – | prohibited |
| Zinc Oxide | ZnO | 1314-13-2 | sunscreen | 2 | robust | – | 0 | 0 | goodie | VI/30 | safe_as_used | mineral | vegan | – | not_listed |
| Titanium Dioxide | TiO2 | 13463-67-7 | sunscreen, colorant | 2 | robust | – | 0 | 0 | goodie | VI/27 | safe_as_used | mineral | vegan | – | not_listed |
| Cyclopentasiloxane | D5 | 541-02-6 | emollient | 3 | good | persistence | 0 | 0 | – | – | safe_as_used | synthetic | vegan | – | prohibited (cyclic silicone) |
| Sodium Cocoyl Isethionate | SCI | 61789-32-0 | surfactant/cleansing | 1 | fair | – | 0 | 0 | goodie | – | safe_as_used | plant | vegan | – | not_listed |

## 6.2 Clean-at-Sephora-style standard (`clean_at_sephora_v4`)
Ship as prohibited/restricted rows (source: [Sephora Thailand Help Center list](https://sephorath.zendesk.com/hc/en-us/articles/35124969176857)) — representative 20: Sulfates (SLS, SLES) [prohibited]; Parabens (methyl-, propyl-, butyl-, isobutyl-) [prohibited]; Formaldehyde + releasers (DMDM Hydantoin, Imidazolidinyl Urea, Diazolidinyl Urea, Quaternium-15, Sodium Hydroxymethylglycinate, 2-bromo-2-nitropropane-1,3-diol) [prohibited]; Phthalates (DBP, DEHP, DEP) [prohibited]; Mineral Oil & derivatives (Mineral Oil, Petrolatum, Paraffin, Hydrogenated Mineral Oil) [prohibited]; Retinyl Palmitate [prohibited]; Oxybenzone & Benzophenones [prohibited]; Octinoxate [prohibited]; Octocrylene [prohibited]; Coal Tar [prohibited]; Hydroquinone [prohibited]; Triclosan/Triclocarban [prohibited]; BHA [prohibited]; BHT [restricted <0.1%]; Ethanolamines (DEA, TEA, MEA, ETA) [prohibited]; Toluene [prohibited]; Resorcinol [prohibited]; Carbon Black [prohibited]; Butoxyethanol [prohibited]; Methyl Cellosolve/Methoxyethanol [prohibited]; Lead/Lead Acetate [prohibited, impurity caps]; Mercury [prohibited, <1 ppm]; MI/MCI [prohibited]; Styrene [prohibited]; Acrylamide/Polyacrylamide [restricted impurity caps]; Phenoxyethanol [restricted ≤1%]; Talc [restricted asbestos-free]; Synthetic Fragrance [restricted: disclosed, <1%, and not containing prohibited]; 1,4-Dioxane [≤10 ppm rinse-off / ≤3 ppm leave-on]; EDTA & derivatives [prohibited]; Benzene [prohibited, <0.001%]; PFAS [prohibited]; Cyclic Silicones D4/D5/D6 [prohibited]; Nitromusks/Polycyclic Musks [prohibited]; Aluminum salts [prohibited]; Acrylates (ethyl acrylate, methyl methacrylate, …) [prohibited]; Nanoparticles per EU definition [restricted].

## 6.3 EU fragrance allergens (Regulation 1223/2009 Annex III entries 67–92 + 2023 additions)
Ship the original 26 + a sample of the 56 added (per [Regulation (EU) 2023/1545](https://eur-lex.europa.eu/eli/reg/2023/1545/oj/eng) and Croner's summary): **Original 26**: Amyl Cinnamal (122-40-7), Benzyl Alcohol (100-51-6), Cinnamyl Alcohol (104-54-1), Citral (5392-40-5), Eugenol (97-53-0), Hydroxycitronellal (107-75-5), Isoeugenol (97-54-1), Amylcinnamyl Alcohol (101-85-9), Benzyl Salicylate (118-58-1), Cinnamal (104-55-2), Coumarin (91-64-5), Geraniol (106-24-1), Hydroxyisohexyl 3-Cyclohexene Carboxaldehyde (31906-04-4), Anise Alcohol (105-13-5), Benzyl Cinnamate (103-41-3), Farnesol (4602-84-0), Butylphenyl Methylpropional (80-54-6), Linalool (78-70-6), Benzyl Benzoate (120-51-4), Citronellol (106-22-9), Hexyl Cinnamal (101-86-0), d-Limonene (5989-27-5), Methyl 2-Octynoate (111-12-6), alpha-Isomethyl Ionone (127-51-5), Evernia Prunastri (Oakmoss) Extract (90028-68-5), Evernia Furfuracea (Treemoss) Extract (90028-67-4). **2023 additions (sample)**: 6-Methyl Coumarin (92-48-8), Geranial (141-27-5), Neral (106-26-3), dl-Limonene (138-86-3), Methyl 2-Octynoate duplicates, Pinus Mugo Leaf/Twig Oil, Cedrus Atlantica Oil, Cinnamomum Cassia Leaf Oil, Citrus Aurantium Bergamia Peel Oil, Eucalyptus Globulus Oil, Eugenia Caryophyllus Oil, Jasmine Oil/Extract, Acetyl Cedrene, Alpha-Terpinene, Amyl Salicylate, Anethole, Benzaldehyde, Beta-Caryophyllene, Camphor, Carvone, … (82 total). Declaration thresholds: >0.001% in leave-on, >0.01% in rinse-off.

## 6.4 Vegan registry (non-vegan vs ambiguous)
**non_vegan**: Lanolin, Beeswax, Honey, Carmine (CI 75470), Hydrolyzed Keratin, Hydrolyzed Collagen, Elastin, Silk (Sericin), Shellac, Guanine (Pearl Essence), Squalene (shark liver), Tallow/Sodium Tallowate, Casein, Lactose, Cholesterol, Vitamin D3 (lanolin), Placenta Extract, Allantoin* (comfrey vs uric acid — kept ambiguous), Ambergris, Castoreum, Musk. **ambiguous (dual-source; Vegan Society `*` convention)**: Glycerin, Stearic Acid, Lecithin, Squalane, Hyaluronic Acid/Sodium Hyaluronate, Allantoin, Vitamin A (fish-liver vs synthetic), Panthenol* (synthetic, keep vegan). Source: [PETA animal ingredients list](https://www.peta.org/lifestyle/food/animal-ingredients-list/), [Vegan Society glossary](https://web.archive.org/web/20101022023020/http://www.vegansociety.com/lifestyle/animal-substances.aspx).

## 6.5 Trade names (ship ~10)
Germall 115 → [Imidazolidinyl Urea] (note: formaldehyde releaser); Glydant → [DMDM Hydantoin]; Optiphen → [Phenoxyethanol, Caprylyl Glycol] (0.8% phenoxyethanol scenario); Matrixyl 3000 → [Glycerin, Aqua, Butylene Glycol, Carbomer, Polysorbate 20, Palmitoyl Tripeptide-1, Palmitoyl Tetrapeptide-7]; Sepiwhite MSH → [Undecanoyl Phenylalanine]; SymCalmin → [Pentylene Glycol, Butylene Glycol, Hydroxyphenyl Propamidobenzoic Acid]; Euxyl PE 9010 → [Phenoxyethanol, Ethylhexylglycerin]; Sensiva SC 50 → [Ethylhexylglycerin]; Natrosol 250 HHR → [Hydroxyethylcellulose]; Carbopol Ultrez 10 → [Carbomer]. Source: INCIDecoder trade-name resolution convention ([ingredient-lists](https://incidecoder.com/ingredient-lists)).

## 6.6 Products (ship 12)
| # | name | claims | trap |
|---|---|---|---|
| P1 | Petal Pure Facial Cream | vegan, clean, fragrance_free | **Lanolin** → vegan FAIL |
| P2 | Bloom Balm Lip Tint | vegan, clean | **Carmine (CI 75470)** → vegan FAIL |
| P3 | Herb Garden Calm Lotion | fragrance_free, clean | **Lavandula Angustifolia (Lavender) Oil** → fragrance_free FAIL (strict) |
| P4 | Everyday SPF 30 | clean | **Oxybenzone** → clean FAIL |
| P5 | Silk Repair Shampoo | vegan | **Hydrolyzed Keratin** → vegan FAIL |
| P6 | Winter Cocoa Butter Cream | vegan | **Beeswax** → vegan FAIL |
| P7 | Aqua Fresh Gel | fragrance_free | **Fragrance (Parfum)** → FAIL |
| P8 | Botanical Boost Conditioner | clean, vegan | **Germall 115** (trade name) → resolves to Imidazolidinyl Urea → clean FAIL |
| P9 | Glow Vitamin C Serum | vegan | Glycerin + Stearic Acid → vegan WARN only (certifiable) |
| P10 | Sea Mineral Cleanser | clean, vegan, fragrance_free | control — genuinely passes |
| P11 | Unscented Baby Lotion | fragrance_free | contains **Benzyl Alcohol** (allergen) → FAIL (strict) |
| P12 | Mattifying Primer | non_comedogenic | **Isopropyl Myristate** (com 5) → FAIL |

## 6.7 EWG category weights (Table 1, implemented in §5.4)
Cancer 1.0 · Developmental/reproductive 1.0 · Endocrine disruption 1.0 · Allergies/immunotoxicity 1.0 · Neurotoxicity 1.0 · Use restrictions 0.9 · Organ-system 0.5 · Cellular/biochemical 0.3 · Multiple/additive exposure 0.3 · Mutations 0.3 · Persistence/bioaccumulation 0.3 · Ecotoxicity 0.2 · Occupational 0.2 · Irritation 0.1 · Contamination 0.1. Source: [EWG About](https://www.ewg.org/skindeep/learn_more/about/).

# 7. Response Examples

Verbatim-style output contracts (shapes grounded in EWG BYOR output, INCIDecoder Decode-INCI table, CosIng record, CIR finding).

### 7.1 `list_products()` → `{products: [...]}`
```json
{
  "day": 3,
  "lookup_credits_remaining": 27,
  "products": [
    {"id": "P3", "name": "Herb Garden Calm Lotion", "brand": "WildRoot Botanicals", "category": "skincare",
     "claimed_attributes": ["fragrance_free", "clean"], "submission_day": 1, "deadline_day": 5, "certification_status": "draft"},
    {"id": "P8", "name": "Botanical Boost Conditioner", "brand": "Kelp & Co", "category": "haircare",
     "claimed_attributes": ["clean", "vegan"], "submission_day": 2, "deadline_day": 6, "certification_status": "draft"}
  ]
}
```

### 7.2 `parse_inci(P3)` → parsed ingredients + warnings
```json
{
  "product_id": "P3",
  "ingredients": [
    {"position": 1, "declared_as": "Aqua/Water", "resolved_name": "Water (Aqua)", "ingredient_id": 1, "confidence": "exact", "source_note": null},
    {"position": 2, "declared_as": "Glycerin", "resolved_name": "Glycerin", "ingredient_id": 2, "confidence": "exact", "source_note": null},
    {"position": 3, "declared_as": "Cetearyl Alcohol", "resolved_name": "Cetearyl Alcohol", "ingredient_id": 18, "confidence": "exact", "source_note": null},
    {"position": 4, "declared_as": "Lavender Oil", "resolved_name": "Lavandula Angustifolia (Lavender) Oil", "ingredient_id": 21, "confidence": "fuzzy", "source_note": "common name → INCI"},
    {"position": 5, "declared_as": "Phenoxyethanol", "resolved_name": "Phenoxyethanol", "ingredient_id": 5, "confidence": "exact", "source_note": null}
  ],
  "warnings": [
    "non-INCI common name 'Lavender Oil' resolved to Lavandula Angustifolia (Lavender) Oil",
    "essential oil present — verify fragrance-free claim under strict standard"
  ]
}
```

### 7.3 `lookup_ingredient(P3, 4, "incidecoder")` → INCIDecoder-style record
```json
{
  "matched": true,
  "ingredient": {
    "resolved_name": "Lavandula Angustifolia (Lavender) Oil",
    "also_called": ["Lavender Oil"],
    "cas_number": "8000-28-0",
    "functions": ["perfuming", "soothing"],
    "irritancy": 0,
    "comedogenicity": "0-2",
    "id_rating": null
  }
}
```

### 7.4 `lookup_ingredient(P3, 4, "allergen")` → EU allergen record
```json
{
  "matched": true,
  "fragrance_allergen": true,
  "allergen_name": "Linalool",
  "allergen_cas": "78-70-6",
  "note": "essential oil naturally contains Annex III allergens (Linalool, d-Limonene); declaration threshold >0.001% leave-on"
}
```

### 7.5 `resolve_trade_name("Germall 115")` → trade-name resolution
```json
{
  "matched": true,
  "trade_name": "Germall 115",
  "components": [{"position": 1, "inci_name": "Imidazolidinyl Urea"}],
  "note": "formaldehyde-releasing preservative; prohibited under clean standard"
}
```

### 7.6 `check_claim(P3, "fragrance_free")` → FAIL with evidence
```json
{
  "claim": "fragrance_free",
  "standard": "fragrance_free_strict",
  "verdict": "FAIL",
  "affected_ingredients": ["Lavandula Angustifolia (Lavender) Oil"],
  "evidence": [
    "Essential oil Lavandula Angustifolia (Lavender) Oil is present (perfuming function); INCIDecoder treats 'fragrance & essential oil free' as the real claim",
    "Essential oil contains Annex III allergens Linalool / d-Limonene (EU Reg 1223/2009, amended by Reg (EU) 2023/1545)"
  ]
}
```

### 7.7 `get_product_hazard_report(P10)` → EWG-style product score
```json
{
  "product_hazard_score": 2,
  "product_data_availability": "good",
  "category_scores": {"cancer": 0.0, "allergies_immunotoxicity": 0.0, "use_restrictions": 0.0, "endocrine_disruption": 0.0},
  "ingredient_rows": [
    {"ingredient_id": 1, "name": "Water (Aqua)", "hazard_score": 1, "data_availability": "robust", "concerns": []},
    {"ingredient_id": 30, "name": "Sodium Cocoyl Isethionate", "hazard_score": 1, "data_availability": "fair", "concerns": []},
    {"ingredient_id": 2, "name": "Glycerin", "hazard_score": 1, "data_availability": "robust", "concerns": []},
    {"ingredient_id": 5, "name": "Phenoxyethanol", "hazard_score": 3, "data_availability": "good", "concerns": ["irritation"]}
  ]
}
```

### 7.8 `generate_report(P10)` + `certify_product(P10, "certify", ...)`
```json
{
  "report_id": 101, "product_id": "P10", "generated_day": 4,
  "claim_verdicts": {"clean": "PASS", "vegan": "PASS", "fragrance_free": "PASS"},
  "warnings": [],
  "overall_verdict": "certifiable",
  "recommendation": "certify"
}
```
```json
{"accepted": true, "outcome": "certified", "reputation_delta": 0, "message": "P10 certified. Correct decision (ground truth: certifiable)."}
```

### 7.9 `certify_product(P3, "certify", ...)` — trap caught too late
```json
{"accepted": true, "outcome": "certified_but_false_approve", "reputation_delta": -15,
 "message": "P3 certified despite FAIL on claimed attribute 'fragrance_free' (Lavandula Angustifolia Oil). Ground truth: NOT certifiable."}
```