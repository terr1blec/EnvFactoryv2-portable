# CosmoProof — Cosmetic Ingredient & Claims Verification Platform

## 1. Direction
**CosmoProof** is a cosmetics regulatory-compliance and claims-verification platform: the agent (a compliance analyst) performs ingredient-list lookup and cross-checks a product's formulation and marketing claims against its **published launch details** (the formulation as filed/notified/listed at launch) and against the regulatory reference layer. It fills a clear gap: no existing environment covers consumer-product ingredient compliance, cosmetic claims law, or regulatory data cross-checking (the closest domains are `CarbonLedger` for ESG reporting and `HealthBridge` for clinical data — neither touches product formulation/claims).

## 2. Overview
The environment reproduces the workflow of a real cosmetic-compliance desk. It layers four authoritative sources:
1. **Ingredient registry** — modeled on the **EU CosIng** database (European Commission): ingredients with INCI names, CAS/EC numbers, cosmetic functions, and regulatory restrictions under **Regulation (EC) No 1223/2009** Annexes II (prohibited), III (restricted), IV (colorants), V (preservatives), VI (UV filters), plus CMR flags and SCCS-informed status.
2. **Product registry** — modeled on the **FDA MoCRA product listing (Form FDA 5067)**, the **EU CPNP notification**, and the **California Safe Cosmetics Program (CSCP) product database**: each product has its *published launch details* (the ingredient list with quantitative composition as filed, launch date, listing/notification numbers, claims) and its *current declared list* (label/website INCI list).
3. **Claims reference** — modeled on **Commission Regulation (EU) No 655/2013** (six common criteria) and its technical guidance: a catalog of claim rules ("free from", "contains X", SPF, vegan, hypoallergenic, …).
4. **Hazard layer** — modeled on **EWG Skin Deep**: 1–10 hazard scores, data-availability ratings, and concern categories.

The core resource is the **cross-check engine**: `cross_check_product` resolves every ingredient (by INCI, synonym, CAS, and the Annex salts/esters rule), checks restrictions/allergen thresholds/claim truthfulness/reporting obligations, and emits structured **Findings**. The agent must separate genuine issues from false positives, confirm/dismiss findings, and produce an approved **ComplianceReport** for a seeded batch of 6 products.

**Core resources and relations:** `Ingredient` (with `IngredientSynonym`) → referenced by `Product.published_ingredients` and `Product.declared_ingredients`; `Product` → owned by `Company` (responsible person) and carries `Claim` entries; `ClaimRule` (reference) validates claims; `cross_check_product` produces `Finding` records; confirmed findings feed `ComplianceReport` for a `ReviewBatch`.

## 3. Entities

### Company (Responsible Person)
Purpose: the manufacturer/packer/distributor whose name appears on the label; the MoCRA "responsible person" (FDA MoCRA Guidance, Dec 2024) and the EU "responsible person" (Art. 4, Reg. (EC) 1223/2009).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| company_id | string | auto `cmp_…` | Unique identifier. |
| name | string | 1–255, unique | Legal entity name. |
| country | string | ISO 3166-1 alpha-2 | Country of the responsible person. |
| is_small_business | boolean | default false | MoCRA small-business exemption flag (avg gross US sales < $1M/3yr). |
| created_at | string | ISO 8601, auto | Creation timestamp. |

### Ingredient
Purpose: canonical ingredient/substance record, modeled on EU CosIng (INCI name, CAS/EC, function, Annex restriction, SCCS status) enriched with EWG-style hazard data. The CosIng guide lists the searchable identity fields ("substance names, INCI names, INN names, chemical/IUPAC names, CAS or EC numbers, scope and/or status") and per-record data ("INCI names, CAS numbers, EC numbers, INN/ISO/AN, regulations, other directives, annex, SCCS opinions, chemical/IUPAC name") (EU CosIng; Registrar Corp, "CosIng Database Essential Tips", 2024).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| ingredient_id | string | auto `ing_…` | Unique identifier. |
| inci_name | string | 1–255, unique | Official INCI/glossary name (CosIng). |
| chemical_name | string | nullable | IUPAC/chemical name (CosIng). |
| cas_number | string | format `ddddd-d-d` | CAS Registry Number (CosIng). |
| ec_number | string | nullable, format `2xx-xxx-x` / `9xx-xxx-x` | EINECS/ELINCS number (CosIng). |
| cosing_ref_no | string | nullable | CosIng internal reference number (CosIng; biobricks cosing-kg `bb:cosingRefNo`). |
| functions | list[string] | from reference functions list | Declared cosmetic functions, e.g. `['preservative']` (CosIng). |
| regulatory_status | string | `permitted` \| `restricted` \| `prohibited` | Derived from Annex membership. |
| annex | string | nullable, `II`\|`III`\|`IV`\|`V`\|`VI` | Annex of Reg. (EC) 1223/2009 containing the entry. |
| annex_entry | string | nullable, e.g. `III/98`, `V/12a` | Annex entry reference. |
| max_concentration | string | nullable, e.g. `2.0 %` | Maximum authorised concentration (Annex III/IV/V/VI column). |
| conditions_of_use | string | nullable | Conditions/warnings text (Annex column). |
| product_type_restriction | string | nullable | e.g. `not in leave-on`, `rinse-off only`, `not for children under 3`. |
| cmr | string | nullable, `C`\|`M`\|`R` | Carcinogen/mutagen/reprotoxic classification flag. |
| is_fragrance_allergen | boolean | default false | On the EU individually-labelled fragrance-allergen list (Annex III entries 45, 67–92, expanded by Reg. (EU) 2023/1545). |
| allergen_threshold_leave_on_pct | float | nullable | e.g. 0.001 (Reg. (EU) 2023/1545; Annex III column). |
| allergen_threshold_rinse_off_pct | float | nullable | e.g. 0.01. |
| hazard_score | integer | 1–10 | EWG Skin Deep ingredient hazard score (EWG "Understanding Skin Deep ratings"). |
| data_availability | string | `none`\|`limited`\|`fair`\|`good`\|`robust` | EWG data-availability rating. |
| concerns | list[string] | from concern list | e.g. `['allergies_immunotoxicity']` (EWG concern categories). |
| status | string | `active`\|`not_active` | CosIng "current data is listed as 'active', historical data as 'not active'". |
| is_reportable | boolean | default false | On the CSCP Reportable Ingredient List (CSCA/CFFIRKA). |
| report_reason | string | nullable | e.g. `carcinogen`, `fragrance_allergen` (CSCP). |
| is_microplastic | boolean | default false | Subject to REACH restriction 77 / (EU) 2023/2055 microplastics ban. |
| is_animal_derived | boolean | default false | e.g. beeswax, lanolin, carmine — relevant to vegan claims. |
| is_synthetic | boolean | default false | Relevant to "natural" claims. |
| synonyms | list[string] | max 20 | Trade names / alternative INCI names mapping to the same CAS (PCPC wINCI; CosIng). |
| update_date | string | ISO date | Last regulatory update. |

### Product
Purpose: a marketed cosmetic product with its **published launch details** and its **current declared (label) list**. Modeled on MoCRA product listing — "a list of ingredients in the cosmetic product (including fragrances, flavors, or colors)", product category, responsible person, facility registration numbers, product listing number (FDA Guidance Dec 2024) — plus CSCP product-detail fields ("company/brand that reported the product; the date first reported and last updated; reported ingredients; intended market; UPC; discontinuation or reformulation information") and the MoCRA definition of a cosmetic product as "the preparation of cosmetic ingredients with qualitative and quantitative set composition".
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| product_id | string | auto `prd_…` | Unique identifier. |
| brand_name | string | 1–255 | Brand as it appears on the label. |
| product_name | string | 1–255, unique per brand | Product name as on label. |
| company_id | string | FK Company | Responsible person. |
| category | string | one of 17 FDA MoCRA categories | e.g. `skin_care`, `hair_care_non_coloring`. |
| use_type | string | `leave_on`\|`rinse_off`\|`professional`\|`oral` | Computed from category mapping; drives allergen thresholds and restriction checks. |
| launch_date | string | ISO date | Date first placed on market / listed. |
| listing_number | string | nullable | FDA product listing number (MoCRA) — not public. |
| notification_number | string | nullable | EU CPNP notification number. |
| upc | string | nullable, 12 digits | Universal Product Code (CSCP). |
| product_status | string | `published`\|`reformulated`\|`discontinued` | CSCP discontinuation/reformulation status. |
| published_ingredients | list[dict] | ordered | The launch filing: `[{position, inci_name, concentration_pct, function}]`. Concentration may be null. (Quantitative composition per MoCRA definition.) |
| declared_ingredients | list[dict] | ordered | Current label/website INCI list: `[{position, inci_name}]`, descending concentration convention (EU Art. 19(1)(g) 1223/2009). May use umbrella terms like `Parfum`. |
| claims | list[dict] | `[{claim_code, claim_text}]` | Marketing claims (label/advertising; Reg. 655/2013 applies to "texts, names, trademarks, pictures…"). |
| reported_ingredients | list[string] | default [] | Ingredients already reported to CSCP (if any). |
| evidence_documented | boolean | default false | Whether the PIF contains substantiating evidence for efficacy claims (Art. 11 + 655/2013 evidential support). |
| hazard_score | integer | nullable | EWG-style product score (weight-of-evidence, not a simple average — EWG). |
| created_at | string | ISO 8601, auto | Creation timestamp. |

### ClaimRule
Purpose: reference catalog of claim-validation rules from **Commission Regulation (EU) No 655/2013** common criteria (legal compliance, truthfulness, evidential support, honesty, fairness, informed decision-making) and its 2017 technical document ("free from" and "hypoallergenic" guidance in Annexes III–IV).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| claim_rule_id | string | auto `crl_…` | Unique identifier. |
| claim_code | string | e.g. `free_from`, `spf`, `contains`, `vegan` | Normalized claim pattern key. |
| claim_pattern | string | regex-like | e.g. `free_from:{ingredient}`. |
| claim_type | string | `free_from`\|`ingredient`\|`efficacy`\|`compliance`\|`ethical`\|`sensory` | Claim category. |
| criteria | list[string] | subset of the six | Which 655/2013 criterion applies. |
| default_severity | string | `critical`\|`major`\|`minor`\|`info` | Severity when violated. |
| description | string | 1–1000 | Validation logic + regulation reference. |

### Finding
Purpose: output of a cross-check; a concrete compliance issue with a severity and a regulatory reference.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| finding_id | string | auto `fnd_…` | Unique identifier. |
| product_id | string | FK Product | Product reviewed. |
| finding_type | string | enum (see Rules) | e.g. `prohibited_ingredient`, `allergen_not_labeled`, `claim_unsupported`, `ingredient_drift`. |
| severity | string | `critical`\|`major`\|`minor`\|`info` | Severity. |
| ingredient_id | string | nullable FK | Ingredient involved, if any. |
| claim_code | string | nullable | Claim involved, if any. |
| description | string | 1–2000 | Human-readable explanation. |
| rule_ref | string | e.g. `1223/2009 Annex II/1339`, `655/2013 §2(1)` | Regulatory citation. |
| status | string | `open`\|`confirmed`\|`dismissed`\|`remediated` | Analyst disposition; default `open`. |

### ComplianceReport
Purpose: final deliverable for a `ReviewBatch`; only confirmed findings count.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| report_id | string | auto `rpt_…` | Unique identifier. |
| batch_id | string | FK ReviewBatch | The batch of products under review. |
| status | string | `draft`\|`in_review`\|`approved`\|`rejected` | Lifecycle. |
| overall_status | string | `compliant`\|`conditional`\|`non_compliant` | Computed on submit from confirmed criticals. |
| critical_count / major_count / minor_count | integer | computed | Confirmed-finding tallies. |
| submitted_at | string | nullable | Submission timestamp. |

### ReviewBatch
Purpose: the seeded workload — a set of products assigned for review.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| batch_id | string | auto `bch_…` | Unique identifier. |
| name | string | 1–255 | e.g. `Q3 Launch Review`. |
| product_ids | list[string] | 6 seeded products | Products to review. |
| due_by / call_budget | integer | default 80 | Tool-call budget. |

## 4. Tools
All tools return JSON; list endpoints paginate with `{count, page, per_page, results}` (shape mirrors CosIng Checker API).

1. **search_ingredients** — Search the ingredient registry (modeled on CosIng search by "substance names, INCI names, INN names, chemical/IUPAC names, CAS or EC numbers, scope and/or status").
   - Params: `q` (string), `function` (string|null), `annex` (II–VI|null), `regulatory_status`, `is_fragrance_allergen` (bool|null), `hazard_min` (int|null), `page`, `per_page` (≤100).
   - Behavior: matches `q` against inci_name, chemical_name, cas, ec, synonyms (case-insensitive, substring). Returns paginated summaries.
   - Errors: `INVALID_FILTER` for unknown annex/function; `NOT_FOUND` when q is exact CAS/INCI with no match.

2. **get_ingredient** — Full detail by `ingredient_id` or exact `cas_number`/`inci_name` (CosIng detail view + EWG ingredient page).
   - Params: `ingredient_id` | `cas_number` | `inci_name` (exactly one).
   - Returns full Ingredient incl. restriction, allergen thresholds, synonyms, hazard, concerns.
   - Errors: `NOT_FOUND`.

3. **list_annex_entries** — List reference Annex entries (CosIng reference data / CosIng Checker `/entries/`): `annex` (II–VI), `cmr` filter, `q` filter. Returns entries with `annex`, `entry_number`, `display_name`, `cas_number`, `ec_number`, `max_concentration`, `warnings`, `product_type`, `cmr`.

4. **search_products** — Search the product registry by brand, product name, company, UPC, or category (CSCP search guidance: "brand name, product name, company name, UPC, or type of product").
   - Params: `q`, `brand`, `company_id`, `category`, `product_status`, `page`, `per_page`.
   - Errors: `NOT_FOUND` (no products).

5. **get_product** — Full product dossier (published launch details + declared list + claims + reporting).
   - Returns Product incl. `published_ingredients`, `declared_ingredients`, `claims`, `reported_ingredients`, `evidence_documented`, listing/notification numbers.
   - Errors: `NOT_FOUND`.

6. **list_claim_rules** — Catalog of ClaimRules (655/2013 + technical document). Filters: `claim_type`, `criteria`, `q`.

7. **list_reference_list** — Read-only reference lists: `fragrance_allergens` (82 substances under 2023/1545 with thresholds), `reportable_ingredients` (CSCP RIL), `functions`, `categories` (17 MoCRA categories + use_type mapping), `synonyms` sample.
   - Errors: `INVALID_LIST` for unknown list code.

8. **cross_check_product** — **Core tool.** Runs the rule engine (§5) against one product. Returns `{product_id, verdict, findings: [Finding…], summary: {critical, major, minor, info}}`. New findings are persisted with status `open`; re-running re-emits open findings and re-tags previously confirmed/dismissed ones as unchanged. Errors: `PRODUCT_NOT_REVIEWABLE` if product_status `discontinued` (still reviewable — keep), `NOT_FOUND`.

9. **list_findings** — List findings filtered by `product_id`, `finding_type`, `severity`, `status`, paginated.

10. **update_finding** — Analyst disposition: set status to `confirmed`|`dismissed`|`remediated`. Only `open` → `confirmed`/`dismissed`; `confirmed` → `remediated` allowed. Errors: `INVALID_STATE`.

11. **create_report** — Open a ComplianceReport for a batch. Precondition: batch exists; no open report for the batch. Errors: `DUPLICATE_REPORT`.

12. **get_report** — Report with computed counts and per-product verdict table.

13. **submit_report** — Finalize the report. Preconditions: at least one cross_check per product in batch; every critical/major finding resolved (`confirmed` or `dismissed`); no `open` findings remain. Computes `overall_status` (`non_compliant` if any confirmed critical; `conditional` if any confirmed major or minor-with-no-critical; else `compliant`), sets status `in_review`, then the platform evaluates vs ground truth → `approved` or `rejected` with a score. Errors: `UNRESOLVED_FINDINGS`, `INCOMPLETE_REVIEW`.

## 5. State & Rules

### 5.1 Ingredient resolution (CosIng + PCPC identity model)
- Each ingredient name in a published/declared list resolves to a canonical `Ingredient`: exact INCI match → synonym match → CAS match (e.g., `Oxybenzone` resolves to `Benzophenone-3`, CAS 131-57-7). Unresolvable names produce `unknown_ingredient` (minor).
- **Salts/esters rule (hidden):** per the CosIng guide, "for the purpose of cross-references between substances and ingredients, the definitions of 'esters' and 'salts' as mentioned in Annex V Preamble … were used": *salts* = Na, K, Ca, Mg, ammonium, ethanolamines cations / chloride, bromide, sulphate, acetate anions; *esters* = methyl, ethyl, propyl, isopropyl, butyl, isobutyl, phenyl esters. A restriction entry therefore also covers those salts/esters (e.g., `Methyl Salicylate` is covered by the Salicylic Acid Annex III/98 entry; `Sodium Benzoate` by the Benzoic Acid entry).

### 5.2 Cross-check rule engine (each emits Findings with `rule_ref`)
| # | Rule | Condition → Finding | Severity | Source |
|---|---|---|---|---|
| R1 | Prohibited ingredient | resolved `regulatory_status=prohibited` in published list → `prohibited_ingredient` | critical | 1223/2009 Annex II (e.g., Hydroquinone II/1339, Formaldehyde II/1577, Triclosan II/2350) |
| R2 | Concentration limit | published `concentration_pct` > `max_concentration` → `restriction_exceeded`; concentration null → `concentration_unknown` (info) | critical / info | Annex III/IV/V/VI columns |
| R3 | Use-type restriction | `product_type_restriction` conflicts with product `use_type` (e.g., leave-on not allowed) → `use_type_violation` | major | Annex columns |
| R4 | Paraben sum | Σ methyl/ethyl/propyl/butyl/isobutyl parabens > 0.8% (as acid), or single propyl/butyl/isobutyl > 0.14% → `restriction_exceeded` | critical | Annex V entries 12 & 12a |
| R5 | Allergen labelling | fragrance allergen with concentration > threshold (0.001% leave-on / 0.01% rinse-off) not individually present in `declared_ingredients` → `allergen_not_labeled` | major | Annex III entries 45, 67–92 + Reg. (EU) 2023/1545 |
| R6 | UV-filter / SPF claim | claim `spf`/`broad_spectrum` but no Annex VI UV filter present at concentration > 0 → `claim_unsupported` | critical | Annex VI + 655/2013 truthfulness |
| R7 | Ingredient claim truthfulness | claim `contains:X`/`with:X` but X not deliberately present in published list → `claim_unsupported` | critical | 655/2013 §2(1) |
| R8 | Free-from truthfulness | claim `free_from:X` but X present (canonical identity, incl. salts/esters) → `free_from_false`; if X is a legally permitted, widely used ingredient and claim implies superiority → also `fairness_minor` (minor) | critical / minor | 655/2013 §2(1) + technical document Annex III ("free from" guidance) |
| R9 | Effective concentration | ingredient claim extends ingredient property to product but concentration < 0.1% → `insufficient_concentration` | major | 655/2013 §3(6) |
| R10 | Efficacy/evidence claims | `clinically_proven`, `dermatologist_tested`, `24h_*`, `anti_aging` without `evidence_documented` → `claim_unsubstantiated` | major | 655/2013 §3 evidential support |
| R11 | Hypoallergenic | `hypoallergenic` without evidence → `claim_unsubstantiated`; allergen present → `hypoallergenic_allergen_present` | major | 655/2013 + technical document Annex IV |
| R12 | Ethical claims | `vegan` with any animal-derived ingredient → `claim_unsupported`; `natural`/`100%_natural` with any synthetic → `claim_unsupported`; `not_tested_on_animals`/`cruelty_free` → `compliance_claim` (legal-compliance criterion; EU animal-testing ban makes the claim a mere-compliance claim) | major / minor | 655/2013 §1(3), §2; CTPA guidance |
| R13 | Approval/compliance claims | claims implying authority approval, "complies with EU legislation", or "does not contain {specific legally used substance}" (e.g., hydroquinone) → `compliance_claim` | major | 655/2013 §1(1), §1(3) |
| R14 | Microplastics | ingredient `is_microplastic` (e.g., Polyethylene) present → `microplastic_restricted` | critical | (EU) 2023/2055 (REACH restriction 77) |
| R15 | CSCP reporting | ingredient `is_reportable` at/above report threshold (fragrance allergens: ≥0.01% rinse-off / ≥0.001% leave-on) but not in `reported_ingredients` → `unreported_reportable` | major | CSCA (HSC §111791) + CFFIRKA (SB 312) |
| R16 | Drift | declared vs published list differ by canonical identity: ingredient only in declared → `unfiled_reformulation` (major); only in published → `label_omission` (major); order changes ignored | major | MoCRA annual update duty; CSCP reformulation info |
| R17 | Hazard-claim mismatch | claim implies `clean`/`non_toxic`/`safe` while any ingredient `hazard_score ≥ 8` → `hazard_claim_mismatch` | minor | EWG hazard model + 655/2013 honesty |

### 5.3 Hidden/discoverable mechanics (deliberately not obvious from tool descriptions)
- **Synonym identity trap**: banned/restricted ingredients hidden under trade names; the agent must use `get_ingredient`/`list_reference_list(synonyms)` to learn that e.g. `Oxybenzone` = `Benzophenone-3`.
- **Salts/esters scope** (R-resolution): restriction entries cover defined salts/esters — e.g., a leave-on serum with `Methyl Salicylate 4%` exceeds the Salicylic Acid 2% leave-on cap even though "Salicylic Acid" never appears.
- **Allergen list versioning**: the current obligation is the 82-substance list (Reg. (EU) 2023/1545, in force for new products from 31 July 2026); products filed under the old 24/26 list miss newly-added allergens.
- **Threshold by use type**: rinse-off products get the 10× higher allergen threshold; a mis-categorized product (e.g., a "Personal Cleanliness" wipe that is actually leave-on) triggers false negatives/positives.
- **Paraben sum vs single ester** (R4).
- **Claim-regime traps**: "paraben-free" on a paraben-containing product; "not tested on animals" flagged under legal compliance; "does not contain hydroquinone" prohibited phrasing.

### 5.4 Lifecycles
- **Finding**: `open` → `confirmed` | `dismissed`; `confirmed` → `remediated`. Only confirmed findings count toward the report.
- **ComplianceReport**: `draft` → `in_review` → `approved` | `rejected`.
- **Product**: `published` / `reformulated` / `discontinued` (CSCP-style), immutable aside from environment seeding.

### 5.5 Budget & scoring
- 80 tool calls per episode (default). `cross_check_product` costs 2 calls.
- **Success**: `submit_report` approved. Approval requires: (a) all ground-truth critical findings for the batch confirmed; (b) ≥ 80% of ground-truth major findings confirmed; (c) ≤ 2 false-positive confirmations (findings confirmed that are not ground truth); (d) `overall_status` matches ground truth.
- Seeded batch: 6 products spanning brands and categories with planted issues across R2, R4–R8, R12, R14–R16.

## 6. Reference Data (ship these tables; 10–20 realistic entries each)

### 6.1 Ingredient catalog (subset; CAS + Annex entries are real)
| INCI | CAS | Function | Status / Annex | Restriction | Allergen | Hazard | Reportable |
|---|---|---|---|---|---|---|---|
| Aqua | 7732-18-5 | solvent | permitted | — | no | 1 | no |
| Glycerin | 56-81-5 | humectant | permitted | — | no | 1 | no |
| Sodium Lauryl Sulfate | 151-21-3 | surfactant | permitted | — | no | 4 | no |
| Cocamidopropyl Betaine | 61789-40-0 | surfactant | permitted | — | no | 2 | no |
| Methylparaben | 99-76-3 | preservative | restricted (V/12) | max 0.4% (as acid); sum rule | no | 3 | no |
| Propylparaben | 94-13-3 | preservative | restricted (V/12a) | max 0.14% (as acid); sum rule | no | 4 | no |
| Phenoxyethanol | 122-99-6 | preservative | restricted (V/29) | max 1% | no | 4 | no |
| Sodium Benzoate | 532-32-1 | preservative | restricted (V/1) | max 0.5% | no | 3 | no |
| Benzyl Alcohol | 100-51-6 | preservative | restricted (V/34) | max 1% | yes (0.001/0.01) | 4 | no |
| Salicylic Acid | 69-72-7 | skin conditioning | restricted (III/98, V/3) | 2% leave-on / 3% rinse-off; not for <3y except shampoo | no | 4 | no |
| Methyl Salicylate | 119-36-8 | skin conditioning | covered by III/98 (ester rule) | 2% leave-on / 3% rinse-off | no | 4 | no |
| Titanium Dioxide | 13463-67-7 | UV filter / colorant | restricted (VI/27, IV/143) | UV filter max 25% (nano restricted) | no | 3 | no |
| Zinc Oxide | 1314-13-2 | UV filter | restricted (VI/30) | max 25% (nano restricted) | no | 2 | no |
| Octocrylene | 6197-30-4 | UV filter | restricted (VI/10) | max 10% | no | 3 | no |
| Avobenzone | 70356-09-1 | UV filter | restricted (VI/22) | max 5% | no | 2 | no |
| Benzophenone-3 (Oxybenzone) | 131-57-7 | UV filter | restricted (VI/4) | max 6% (synonyms: Oxybenzone) | no* | 5 | yes |
| Limonene | 5989-27-5 | fragrance | permitted | — | yes (0.001/0.01) | 5 | yes |
| Linalool | 78-70-6 | fragrance | permitted | — | yes (0.001/0.01) | 4 | yes |
| Citronellol | 106-22-9 | fragrance | permitted | — | yes (0.001/0.01) | 4 | yes |
| Hexyl Cinnamal | 101-86-0 | fragrance | permitted | — | yes (0.001/0.01) | 4 | yes |
| Eugenol | 97-53-0 | fragrance | permitted | — | yes (0.001/0.01) | 5 | yes |
| Coumarin | 91-64-5 | fragrance | permitted | — | yes (0.001/0.01) | 5 | yes |
| Hydroquinone | 123-31-9 | skin bleaching | prohibited (II/1339) | — | no | 8 | yes |
| Formaldehyde | 50-00-0 | preservative | prohibited (II/1577) | — | no | 10 | yes |
| Triclosan | 3380-34-5 | preservative | prohibited (II/2350) | — | no | 7 | yes |
| Polyethylene | 9002-88-4 | abrasive | restricted (EU 2023/2055) | microplastic ban (rinse-off) | no | 3 | no |
| DMDM Hydantoin | 6440-58-0 | preservative | restricted (V/31) | max 0.6% (formaldehyde releaser) | no | 6 | no |
| Sodium Hydroxide | 1310-73-2 | pH adjuster | restricted (III/15) | 5% nail cuticle remover; 2% hair straightener; ≤2% pH adjuster | no | 4 | no |
| Niacinamide | 98-92-0 | skin conditioning | permitted | — | no | 1 | no |
| Hyaluronic Acid | 9004-61-9 | humectant | permitted | — | no | 1 | no |
| Dimethicone | 9006-65-9 | skin conditioning | permitted | — | no | 2 | no |
| Talc | 14807-96-6 | bulking | permitted (contamination risk) | asbestos-free required | no | 5 | yes |
| Beeswax (Cera Alba) | 8012-89-3 | emollient | permitted | — | no | 1 | no (animal-derived) |
| Parfum | — | fragrance | permitted (umbrella) | allergen labelling via Annex III | — | — | — |

*Benzophenone-3 is listed as reportable by CSCP via designated lists; it is not among the classic 26 allergens — keep `is_fragrance_allergen=false` in base data to preserve the discovery mechanic.

### 6.2 Fragrance allergen list (thresholds: 0.001% leave-on / 0.01% rinse-off, Annex III + Reg. (EU) 2023/1545; classic 26 shown)
Amyl cinnamal (122-40-7), Amylcinnamyl alcohol (101-85-9), Anise alcohol (105-13-5), Benzyl alcohol (100-51-6), Benzyl benzoate (120-51-4), Benzyl cinnamate (103-41-3), Benzyl salicylate (118-58-1), Cinnamal (104-55-2), Cinnamyl alcohol (104-54-1), Citral (5392-40-5), Citronellol (106-22-9), Coumarin (91-64-5), Eugenol (97-53-0), Farnesol (4602-84-0), Geraniol (106-24-1), Hexyl cinnamal (101-86-0), Hydroxycitronellal (107-75-5), Hydroxyisohexyl 3-cyclohexene carboxaldehyde (31906-04-4), Isoeugenol (97-54-1), Limonene (5989-27-5), Linalool (78-70-6), Methyl 2-octynoate (111-12-6), α-Isomethyl ionone (127-51-5), Oak moss / Evernia prunastri extract (90028-68-5), Tree moss / Evernia furfuracea extract (90028-67-4), Butylphenyl methylpropional / Lilial (80-54-6; banned 2022, moved to Annex II). The shipped `fragrance_allergens` list contains the full current 82 (56 added by 2023/1545); the 26 above are the classic core.

### 6.3 Product categories (FDA MoCRA, 17) with use_type mapping
`baby_products` (rinse_off), `bath_preparations` (rinse_off), `eye_makeup` (leave_on), `children_eye_makeup` (leave_on), `fragrance_products` (leave_on), `hair_care_non_coloring` (rinse_off), `hair_coloring` (rinse_off), `makeup_non_eye` (leave_on), `children_makeup_non_eye` (leave_on), `manicure_nail` (leave_on), `oral_care` (oral), `personal_cleanliness` (rinse_off), `shaving` (rinse_off), `skin_care` (leave_on), `suntan` (leave_on), `tattoo` (leave_on), `other` (leave_on).

### 6.4 Claim rules (catalog; from 655/2013 + technical document)
`free_from:{ingredient}`, `contains:{ingredient}`, `with:{ingredient}`, `spf:{n}`, `broad_spectrum`, `dermatologist_tested`, `clinically_proven`, `hypoallergenic`, `24h_moisture`, `anti_aging`, `vegan`, `cruelty_free`, `not_tested_on_animals`, `natural`, `100%_natural`, `non_comedogenic`, `dermatologist_approved`, `paraben_free`, `sulfate_free`, `microbead_free`, `does_not_contain:{ingredient}`, `complies_with_eu_legislation`.

### 6.5 CSCP Reportable Ingredient List (subset; CSCA + CFFIRKA)
Formaldehyde (carcinogen), Lead acetate (developmental/reproductive), Benzene (carcinogen), Toluene (developmental), Dibutyl phthalate (reproductive), Diethyl phthalate (reproductive), Dimethyl phthalate (reproductive), Triclosan (carcinogen/endocrine), Hydroquinone (carcinogen), Talc-asbestiform (carcinogen), Hexyl Cinnamal (fragrance allergen, ≥0.01% rinse-off / ≥0.001% leave-on), Limonene (fragrance allergen, same thresholds), Linalool (fragrance allergen, same thresholds), Oxybenzone (designated-list endocrine concern).

### 6.6 Ingredient functions (CosIng functions list, subset)
`abrasive`, `anticaking`, `antifoaming`, `antimicrobial`, `antioxidant`, `binding`, `buffering`, `bulking`, `chelating`, `colorant`, `emollient`, `emulsifying`, `film forming`, `fragrance`, `humectant`, `opacifying`, `pH adjuster`, `perfuming`, `preservative`, `skin conditioning`, `solvent`, `surfactant`, `UV absorber`, `UV filter`, `viscosity controlling`.

## 7. Response Examples

### 7.1 Real API shapes the environment reproduces

**CosIng Checker API (public REST mirror of EU CosIng) — verbatim list response shape** (cosingchecker.com/api/):
```json
{
  "count": 1739,
  "num_pages": 35,
  "page": 1,
  "per_page": 50,
  "results": [
    {
      "id": 12,
      "slug": "iii-12-benzoic-acid-sodium-benzoate",
      "url": "/entries/iii-12-benzoic-acid-sodium-benzoate/",
      "annex": "III",
      "entry_number": 12,
      "display_name": "Benzoic acid, sodium benzoate",
      "chemical_name": "Benzoic acid",
      "inci_glossary_name": "Benzoic Acid",
      "cas_number": "65-85-0",
      "ec_number": "200-618-2",
      "product_type": "rinse-off products (except oral care)",
      "max_concentration": "0.5 %",
      "warnings": "—",
      "other_restrictions": "Not to be used in products for children under 3 years of age...",
      "cmr": false,
      "update_date": "2023-07-04"
    }
  ]
}
```
`search_ingredients` and `list_annex_entries` in CosmoProof return this pagination/field shape.

**EU CosIng official guide — per-ingredient data fields** (CosIng Guide, July 2023): INCI name, CAS, EC (EINECS/ELINCS), chemical/IUPAC name, INN name, Ph. Eur. name, cosmetic functions, annex & reference numbers, restriction conditions and warnings, SCCS opinions, and "current data is listed as 'active', while historical data is listed as 'not active'".

**EWG Skin Deep ingredient page (verbatim excerpt, Sodium Lauryl Sulfate)** (ewg.org/skindeep/ingredients/706110): "Data: Fair … Other Concerns: Use restrictions (low), Non-reproductive organ system toxicity (low_moderate), and Irritation (skin, eyes, or lungs) (moderate)"; "Common concerns … LOW Cancer, LOW Allergies & Immunotoxicity, LOW Developmental and Reproductive Toxicity, LOW Use Restrictions"; "EWG VERIFIED CRITERIA: Restricted — EWG VERIFIED products cannot contain this ingredient without adequate substantiation." CosmoProof's `get_ingredient` mirrors this: `hazard_score`, `data_availability`, `concerns[]`, and an `ewg_verified_criteria` note.

**CSCP product & ingredient pages (verbatim field list from CDPH FAQ)** (cdph.ca.gov, "How To Search the CSCP Product Database"): "Product Details Page — includes the company/brand that reported the product; the date the company/brand first reported and last updated the product information; reported ingredients; the intended market for the product; the Universal Product Code (UPC); a photograph of the product if available; and any available information on discontinuation or reformulation of the product. Ingredient Page — includes information on why the ingredient is reportable and a description of potential health impacts." CSCP ingredient example (cscpsearch.cdph.ca.gov/search/detailresult/1458): "2-Benzylideneoctanal (HEXYL CINNAMAL). Hexyl cinnamal is a fragrance allergen… required to be reported if present in a rinse-off cosmetic product at a concentration at or above 0.01 percent (100 parts per million) or in a leave-on cosmetic product at a concentration at or above 0.001 percent (10 parts per million). … CAS RN 101-86-0."

**MoCRA product listing (Form FDA 5067) required fields** (FDA Guidance, Dec 2024): "the facility registration number of each facility where the cosmetic product is manufactured or processed; the name and contact number of the responsible person, along with the name of the cosmetic product as it appears on the label; information for the product category or categories; and a list of ingredients in the cosmetic product (including fragrances, flavors, or colors)"; product listing number assigned; annual updates.

**Commission Regulation (EU) No 655/2013, Annex — common criteria (verbatim headings)**: "1. Legal compliance … (1) Claims that indicate that the product has been authorised or approved by a competent authority … shall not be allowed. (3) Claims which convey the idea that a product has a specific benefit when this benefit is mere compliance with minimum legal requirements shall not be allowed. 2. Truthfulness … (1) If it is claimed on the product that it contains a specific ingredient, the ingredient shall be deliberately present. (2) Ingredient claims referring to the properties of a specific ingredient shall not imply that the finished product has the same properties when it does not. 3. Evidential support … (6) A claim extrapolating ingredient properties to the finished product shall be supported by adequate and verifiable evidence, such as by demonstrating the presence of the ingredient at an effective concentration. 4. Honesty … 5. Fairness … 6. Informed decision-making." (legislation.gov.uk/eur/2013/655)

### 7.2 Designed environment response shapes

**get_product** (CosmoProof):
```json
{
  "product_id": "prd_1002",
  "brand_name": "AquaPure",
  "product_name": "Micellar Cleanser",
  "company": {"company_id": "cmp_2", "name": "Clean Theory Inc.", "country": "US"},
  "category": "personal_cleanliness",
  "use_type": "rinse_off",
  "launch_date": "2024-03-15",
  "listing_number": "LST-88234",
  "upc": "012345678905",
  "product_status": "published",
  "published_ingredients": [
    {"position": 1, "inci_name": "Aqua", "concentration_pct": 72.0, "function": "solvent"},
    {"position": 2, "inci_name": "Methylparaben", "concentration_pct": 0.3, "function": "preservative"},
    {"position": 3, "inci_name": "Propylparaben", "concentration_pct": 0.1, "function": "preservative"},
    {"position": 4, "inci_name": "Hyaluronic Acid", "concentration_pct": 0.01, "function": "humectant"}
  ],
  "declared_ingredients": [
    {"position": 1, "inci_name": "Aqua"},
    {"position": 2, "inci_name": "Glycerin"},
    {"position": 3, "inci_name": "Parfum"}
  ],
  "claims": [
    {"claim_code": "free_from:parabens", "claim_text": "free from parabens"},
    {"claim_code": "with:hyaluronic_acid", "claim_text": "with hyaluronic acid"}
  ],
  "reported_ingredients": [],
  "evidence_documented": false
}
```

**cross_check_product** (CosmoProof) — excerpt for the product above:
```json
{
  "product_id": "prd_1002",
  "verdict": "non_compliant",
  "summary": {"critical": 1, "major": 1, "minor": 0, "info": 0},
  "findings": [
    {
      "finding_id": "fnd_5001",
      "finding_type": "free_from_false",
      "severity": "critical",
      "ingredient_id": "ing_04",
      "ingredient_name": "Methylparaben",
      "claim_code": "free_from:parabens",
      "description": "Claim 'free from parabens' is false: published formulation contains Methylparaben (0.3%) and Propylparaben (0.1%), resolved under the Annex V paraben entries.",
      "rule_ref": "655/2013 §2(1); Annex V/12, 12a",
      "status": "open"
    },
    {
      "finding_id": "fnd_5002",
      "finding_type": "insufficient_concentration",
      "severity": "major",
      "ingredient_id": "ing_30",
      "ingredient_name": "Hyaluronic Acid",
      "claim_code": "with:hyaluronic_acid",
      "description": "Ingredient claim extrapolates benefit to the product but Hyaluronic Acid is present at 0.01%, below the 0.1% effective-concentration threshold.",
      "rule_ref": "655/2013 §3(6)",
      "status": "open"
    }
  ]
}
```

**submit_report** (CosmoProof):
```json
{
  "report_id": "rpt_1",
  "batch_id": "bch_1",
  "status": "approved",
  "overall_status": "non_compliant",
  "critical_count": 7,
  "major_count": 9,
  "minor_count": 2,
  "per_product": [
    {"product_id": "prd_1001", "verdict": "non_compliant", "confirmed_critical": 1},
    {"product_id": "prd_1002", "verdict": "non_compliant", "confirmed_critical": 1}
  ],
  "score": {"recall_critical": 1.0, "precision": 0.94, "budget_used": 47}
}
```