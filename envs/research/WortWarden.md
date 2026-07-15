# WortWarden — A Craft Brewery Simulation

## 1. Direction

WortWarden fills the **artisanal food/beverage production** gap — a sequential multi-step transformation process where decisions at each stage compound into delayed quality feedback. Unlike existing batch-comparison environments (ReagentForge's reactions, TheFlyRoom's crosses), WortWarden requires the agent to run multiple batches concurrently, each taking 7–21 simulated days, and use quality-control testing across batches to reverse-engineer hidden cause-effect relationships in mash biochemistry, fermentation microbiology, and water chemistry.

## 2. Overview

The agent operates a small 10-barrel (310-gallon) craft brewery. Each batch of beer passes through five stages — **recipe design, mashing, boiling, fermentation, conditioning** — before being packaged and evaluated. The agent can run multiple batches at different stages simultaneously. Time advances in days. After packaging, the agent can run quality-control tests (gravity, IBU, pH, diacetyl force test, sensory panel) that produce qualitative or semi-quantitative readings. The goal is to brew a batch that scores **≥ 75/100 quality** on a composite score that rewards balance (OG:FG attenuation, IBU:gravity ratio within style ranges, low off-flavors, appropriate ester levels for the yeast strain). The agent discovers hidden cause-effect rules by comparing QC results across batches where a single parameter was varied.

## 3. Entities

### BreweryState
Global state tracking time and resources.

| Field | Type | Constraint | Default | Description |
|---|---|---|---|---|
| day | integer | 0–365 | 0 | Current simulated day. Advanced by advance_time. |
| is_active | boolean | — | true | False after win/loss/call limit (300 calls). |
| total_calls | integer | 0–300 | 0 | Cumulative tool calls. |
| budget | integer | 0–500 | 200 | Units of brewery budget. Spent on ingredients, lab tests. |
| batch_counter | integer | auto-increment | 0 | Counter for assigning batch_ids. |
| yeast_strains_available | list[str] | — | ["us05", "s04", "w34_70", "belgian_abbey"] | Yeast strains in inventory. Each has hidden properties. |
| hop_varieties_available | list[str] | — | ["cascade", "centennial", "hallertau", "fuggles"] | Hop varieties in inventory. |
| malt_types_available | list[dict] | — | See reference data | Grain bill options with name, color_lovibond, max_pct. |
| last_event_log | list[str] | — | [] | Key events from the most recent advance_time call. |

### Batch
A single beer batch moving through the process.

| Field | Type | Constraint | Default | Description |
|---|---|---|---|---|
| batch_id | string | auto | — | e.g. "batch_001" |
| stage | string | one of: recipe → mashing → boiling → fermenting → conditioning → packaged | "recipe" | Current stage. Only certain tools available at each stage. |
| stage_day | integer | 0–90 | 0 | Days elapsed since entering current stage. |
| recipe_grist | dict | see reference | null | Maps malt_type → pounds. Sum constrains OG. |
| recipe_hop_schedule | list[dict] | — | [] | Each: {variety, amount_oz, boil_time_min, addition_type}. boil_time: 0=dry-hop, 1-5=whirlpool/aroma, 15=flavor, 60=bittering. |
| recipe_water_profile | dict | — | {"so4_ppm": 50, "cl_ppm": 50} | Sulfate and chloride ppm. Default balanced. |
| recipe_target_og | float | 1.020–1.120 | — | Target original gravity computed from grist. |
| mash_temp_f | float | 140–170 | null | Mash temperature set during mashing stage. |
| mash_duration_min | integer | 30–120 | null | Mash duration. |
| og_achieved | float | — | null | Measured original gravity after mashing/boiling. |
| fg_final | float | — | null | Measured final gravity after fermentation completes. |
| fermentation_temp_f | float | — | null | Temperature during fermentation. |
| yeast_strain_used | string | — | null | Which yeast strain was pitched. |
| pitch_rate | string | low, normal, high | "normal" | Yeast pitching rate. |
| diacetyl_rest_performed | boolean | — | false | Whether temperature was raised at end of fermentation. |
| diacetyl_rest_days | integer | 1–7 | 0 | Days of diacetyl rest. |
| conditioning_days | integer | 0–90 | 0 | Days spent conditioning after fermentation. |
| abv | float | — | null | Alcohol by volume, computed from OG and FG. |
| ibu | float | — | null | International Bitterness Units, computed from hop schedule. |
| srm | float | — | null | Color, computed from grist. |
| quality_score | float | 0–100 | null | Composite quality score (filled when packaged). |
| sensory_notes | list[str] | — | [] | Observable descriptors from QC testing. |
| off_flavors_detected | list[str] | — | [] | Off-flavors flagged by tests. |
| attenuation_pct | float | — | null | Apparent attenuation: (OG-FG)/(OG-1)*100. |

### QCTestResult
Results from a quality-control test on a packaged batch.

| Field | Type | Constraint | Default | Description |
|---|---|---|---|---|
| test_id | string | auto | — | — |
| batch_id | string | — | — | — |
| test_type | string | — | — | "gravity", "ibu", "ph", "diacetyl_force", "sensory_panel", "microscope" |
| readings | dict | — | — | Key-value pairs of test results (qualitative bands or numeric). |
| day_performed | integer | — | — | Day the test was conducted. |

### Inventory
Ingredients on hand.

| Field | Type | Constraint | Default | Description |
|---|---|---|---|---|
| malt_stock | dict | — | initial | Maps malt_type → pounds remaining. |
| hop_stock | dict | — | initial | Maps hop_variety → ounces remaining. |
| yeast_generations | dict | — | initial | Maps yeast_strain → current_generation_number (starts at 0 for each fresh strain). |
| yeast_viability_pct | dict | — | initial | Maps yeast_strain → estimated viability %. Drops each reuse. |

## 4. Tools

### design_recipe(batch_id, grist, hop_schedule, water_profile)
Creates the recipe for a new batch. `grist` is a dict mapping malt_type → pounds (total 50–200 lbs). `hop_schedule` is a list of {variety, amount_oz, boil_time_min}. `water_profile` is optional {so4_ppm, cl_ppm}. Computes and stores `recipe_target_og` from grist extract potential, `srm` from malt color, `ibu` from hop alpha acids and boil times using standard formulas. Returns batch_id, computed OG, SRM, IBU.

**Fails if**: batch at wrong stage (must be "recipe"), grist total outside range, unknown malt/hop, budget insufficient (each batch costs 30 base ingredients cost deducted from budget). State unchanged.

### start_mash(batch_id, mash_temp_f, mash_duration_min)
Transitions batch from "recipe" to "mashing". Sets mash parameters.

**Fails if**: batch not at "recipe" stage, mash_temp outside 140–170°F, duration outside 30–120 min. State unchanged.

### complete_mash(batch_id)
Advances batch from "mashing" to "boiling". Computes `og_achieved` from recipe_target_og adjusted by mash efficiency (hidden function of mash_temp and duration: lower temp → more fermentable sugars, slightly lower OG; higher temp → more dextrins, slightly higher OG; efficiency curve peaks near 152°F). Returns achieved OG and volume estimate.

**Fails if**: batch not at "mashing" stage. State unchanged.

### boil(batch_id, boil_duration_min)
Advances batch from "boiling" to "fermenting". Boil_duration must be 30–90 min. Computes final IBU based on hop_schedule × boil_duration adjustments (60-min additions give full isomerization; 15-min gives 30%; 5-min gives 10%; 0-min/dry-hop gives 0% bitterness). Sanitization achieved. DMS precursor driven off (hidden: if boil_duration < 45 min, residual DMS may later cause off-flavor but only detectable via sensory panel after conditioning).

**Fails if**: batch not at "boiling" stage, duration out of range. State unchanged.

### pitch_yeast(batch_id, yeast_strain, fermentation_temp_f, pitch_rate)
Transitions batch to "fermenting". Sets yeast strain, temp, pitch rate. If yeast_strain generational count > 3 for reused yeast, hidden viability penalty applies (slower fermentation, increased off-flavor risk). Fermentation temp outside strain's hidden optimal range increases ester/fusel production.

**Fails if**: batch not at "fermenting" stage (post-boil), unknown yeast strain, fermentation_temp outside 40–100°F, strain not in inventory. State unchanged.

### perform_diacetyl_rest(batch_id, days)
Raises fermentation temperature by 5°F (simulated) and holds for given days. Only callable during "fermenting" stage after at least 3 days have passed since pitch_yeast. Reduces hidden diacetyl precursor level. If called before fermentation is ~70% complete, less effective.

**Fails if**: batch not at "fermenting" stage, days not 1–7, batch has been in fermenting < 3 days. State unchanged.

### start_conditioning(batch_id)
Transitions batch from "fermenting" to "conditioning". Computes `fg_final` based on OG, mash_temp (fermentability), yeast strain attenuation, pitch rate, and fermentation temp. Computes `abv` from OG-FG. Final attenuation is a hidden function: mash_temp low (148°F) + healthy yeast → high attenuation (80%+); mash_temp high (158°F) → low attenuation (60-65%). If fermentation_temp exceeds yeast optimal range by >5°F, hidden fusel alcohol penalty applies. If yeast viability < 40% (reuse > 3 generations), hidden stuck-fermentation risk (FG higher than expected). Returns FG, ABV, attenuation.

**Fails if**: batch not at "fermenting" stage. State unchanged.

### condition(batch_id, days)
Advances batch in "conditioning" stage by given days. Each day conditions, flavors meld and harsh notes mellow (hidden benefit up to ~14 days), but beyond 30 days oxidation risk increases (hidden: stale/papery notes develop). Returns days remaining (unlimited).

**Fails if**: batch not at "conditioning" stage, days not 1–30. State unchanged.

### package_batch(batch_id)
Transitions batch from "conditioning" to "packaged". Computes final `quality_score` based on: attenuation_match_to_style (how well OG-FG fits BJCP ranges for the beer's implicit style), IBU:gravity ratio balance (BU:GU ratio near target range), absence of off-flavors (diacetyl, DMS, fusel, oxidation, acetaldehyde), appropriate ester level for yeast strain, diacetyl rest adequacy. Returns quality_score, notifications of any detected off-flavor categories.

**Fails if**: batch not at "conditioning" stage. State unchanged.

### run_qc_test(batch_id, test_type)
Runs a quality-control test on a packaged batch. test_type options and what they reveal:
- **"gravity"**: Returns FG (numeric). Cost: 0.
- **"ibu"**: Returns IBU (numeric estimate). Cost: 2.
- **"ph"**: Returns pH (numeric, 3.8–4.8 typical). Cost: 2.
- **"diacetyl_force"**: Returns qualitative result ("buttery" / "trace" / "clean"). Cost: 3.
- **"sensory_panel"**: Returns list of detected flavor notes (e.g. ["fruity esters: moderate", "malt: medium", "bitter: high", "off-flavor: diacetyl_trace"]). Descriptions are qualitative bands. Cost: 5.
- **"microscope"**: Checks yeast health. Returns estimated viability % and contamination flag. Cost: 4.

**Fails if**: batch not at "packaged" stage, test_type unknown, budget insufficient. State unchanged.

### advance_time(days)
Advances the global `day` counter by 1–7 days. For each active batch, increments `stage_day` by days. Checks stage transitions for fermenting (minimum days based on yeast strain and task completion). Returns new day and per-batch stage summaries.

**Fails if**: days not 1–7. State unchanged.

### view_batch(batch_id)
Returns full observable state of a batch: stage, stage_day, recipe parameters (OG, IBU, SRM, grist, hops), mash temp/duration, fermentation temp/strain/pitch rate, FG, ABV, attenuation, quality_score (if packaged), sensory_notes, off_flavors_detected.

### view_inventory()
Returns malt_stock, hop_stock, yeast_strains_available with generations and viability estimates, budget remaining.

### purchase_ingredients(malt_type, pounds, hop_variety, ounces)
Adds ingredients to inventory. Deducts from budget (malt: 0.2/lb, hops: 1.5/oz). Returns new stock levels.

**Fails if**: budget insufficient, unknown ingredient types.

### order_yeast_strain(strain_id)
Adds a fresh yeast strain (generation 0, viability 95%) to inventory. Cost: 10 budget. Only available strains: "us05", "s04", "w34_70", "belgian_abbey", "kveik", "london_iii".

**Fails if**: budget insufficient, strain unknown.

### declare_success(batch_id)
Winning operation. Checks if batch quality_score ≥ 75. If yes, episode ends with success. If no, returns "Quality score X is below target of 75." Batch remains packaged.

## 5. Hidden Mechanics

Each mechanic below is **invisible** on the entity fields. The agent discovers them by running batches, varying one parameter at a time, and comparing QC test outputs across batches.

### Rules — Lifecycle / State-Gated Behavior

**R1 — Mash Temperature Fermentability Lock (spans recipe → mashing → fermenting → packaged)**

*What is hidden*: The mash temperature chosen during `start_mash` irreversibly sets the fermentability ratio of the wort. A low mash (147–150°F) favors beta-amylase, producing highly fermentable sugars → high attenuation (75–82%) → dry beer, higher ABV, lower FG. A high mash (155–158°F) favors alpha-amylase, producing unfermentable dextrins → low attenuation (55–65%) → fuller body, lower ABV, higher FG. Temperatures 151–154°F produce intermediate results.

*How discovered*: The agent brews two batches with identical recipes but different mash temps (e.g., 148°F vs 156°F). After both are fermented identically (same yeast, same temp) and packaged, `run_qc_test("gravity")` reveals different FGs and thus different attenuations. The relationship is monotonic but non-linear. The agent must run at least 3 batches at different mash temps to map the curve. The `sensory_panel` test on the two beers also reveals "body: thin/medium/full" notes that correlate.

*Consequence*: Without discovering this, the agent cannot predict FG from OG, cannot design beers with target ABV/body, and cannot score well on balance (attenuation match to style). If they always use the same mash temp, they produce the same body regardless of recipe — a porter might turn out thin, a pilsner might turn out syrupy.

**R2 — Yeast Reuse Viability Cascade (spans multiple batches)**

*What is hidden*: Each time a yeast strain is used (via `pitch_yeast`), its hidden generation counter increments. Fresh strain (gen 0): viability 95%. After 1 reuse (gen 1): 85%. Gen 2: 70%. Gen 3: 50%. Gen 4+: 25% (severe underperformance risk). Low viability causes: slower fermentation (longer stage times), higher risk of incomplete attenuation (stuck fermentation producing sweet, high-FG beer), increased diacetyl and acetaldehyde off-flavors, and higher ester production (muddy profile).

*How discovered*: The agent reuses the same yeast strain for batch after batch. The first batch completes normally. The third reuse batch, when tested via `run_qc_test("diacetyl_force")`, returns "buttery" or `run_qc_test("microscope")` shows "viability: 50%". The `sensory_panel` reports "off-flavor: diacetyl_detected" and/or "ester_level: high". The agent infers the relationship between reuse count and quality degradation. Ordering a fresh strain (`order_yeast_strain`) resets the counter.

*Consequence*: The agent must track how many times each strain has been used and order fresh yeast before viability drops too low. Running batch after batch on old yeast produces increasingly poor quality scores.

**R3 — Diacetyl Rest Timing Gate (spans fermenting → conditioning → packaged)**

*What is hidden*: Yeast produces diacetyl (butter off-flavor) as a byproduct of amino acid metabolism. During late fermentation, yeast reabsorbs and reduces diacetyl — but only if given a warm rest (`perform_diacetyl_rest`). If the agent calls `start_conditioning` (which ends fermentation) without having called `perform_diacetyl_rest` first, or calls it too early (before day 3 of fermenting), residual diacetyl remains. If called too late (after fermentation is complete — gravity has stopped dropping), there's no active yeast left to do the cleanup.

*How discovered*: The agent runs two identical batches. Batch A: pitches yeast, waits 5 days, goes directly to conditioning without diacetyl rest. Batch B: pitches yeast, waits 5 days, performs a 2-day diacetyl rest, then conditions. After packaging both, `run_qc_test("diacetyl_force")` on Batch A returns "buttery" and on Batch B returns "clean". `run_qc_test("sensory_panel")` on Batch A lists "off-flavor: diacetyl". Batch B is clean. The agent infers that a warm rest step is needed before ending fermentation. Further probing (varying the day of the rest) reveals the effective window.

*Consequence*: Skipping the diacetyl rest produces butter-flavored beer (lower quality score). Performing it at the right time (after active fermentation peak but before completion) yields clean beer.

**R4 — Fermentation Temperature Ester Profile (spans fermenting → packaged)**

*What is hidden*: Each yeast strain has a hidden optimal temperature range. Fermenting above the optimal range increases ester production (fruity flavors: banana, pear, apple) and fusel alcohols (harsh solvent notes). Fermenting below it produces a cleaner but potentially sluggish fermentation. The specific effects:
- US-05 (American ale): Optimal 64–70°F. Below 64°F: clean but slow. Above 72°F: escalating esters, fusel notes above 76°F.
- S-04 (English ale): Optimal 64–72°F. Naturally more estery. Above 74°F: excessive esters become solvent-like.
- W34/70 (Lager): Optimal 50–58°F. Above 62°F: produces unexpected fruity esters (atypical for lager).
- Belgian Abbey: Optimal 68–78°F. Produces desired phenols (clove, spice) at higher temps; below 65°F: sluggish, under-attenuated.

*How discovered*: The agent pitches the same recipe with the same strain at different fermentation temperatures. After packaging, `run_qc_test("sensory_panel")` returns different ester/phenol descriptions. E.g., US-05 at 68°F → "ester_level: low, clean profile"; US-05 at 78°F → "ester_level: high, fruity". The agent cross-references temperature with sensory output to map each strain's hidden range.

*Consequence*: Fermenting at wrong temperatures produces inappropriate flavor profiles (fruity lager or neutral Belgian) and may introduce fusel off-flavors (harshness), lowering quality score.

### Constraints — Shared Limits and Budgets

**C1 — Sulfate-to-Chloride Water Chemistry Ratio (spans recipe → packaged, shared across all batches the agent makes)**

*What is hidden*: The ratio of sulfate (SO₄) to chloride (Cl) in the water profile (set in `design_recipe`) affects perceived hop bitterness vs. malt sweetness. A high SO₄:Cl ratio (≥ 3:1, e.g. 200:50 ppm) makes hops taste drier, crisper, more bitter — but can come across as harsh if sulfate exceeds 250 ppm. A low SO₄:Cl ratio (≤ 1:2, e.g. 50:150 ppm) emphasizes malt fullness, sweetness, smoothness — but can taste dull or flabby with low bitterness. The ratio interacts with the BU:GU (bitterness-to-gravity ratio).

*How discovered*: The agent brews two identical IPA recipes except for water profile. Batch A: 200:50 SO₄:Cl. Batch B: 50:150 SO₄:Cl. `sensory_panel` on Batch A: "bitter: high, crisp finish, hop_character: prominent". Batch B: "bitter: medium, malt_character: full, smooth finish". The agent infers the ratio's effect. Further batches narrow the ideal ranges.

*Consequence*: Choosing the wrong water chemistry for the style (e.g., high chloride for a West Coast IPA, high sulfate for a sweet stout) creates a perceptually unbalanced beer. The quality score is penalized. The agent must learn which ratio suits which target profile.

**C2 — Boil Duration / Hop Utilization Budget (spans boiling → packaged, shared in recipe design)**

*What is hidden*: The total bitterness (IBU) extracted from hops is a function of boil time × alpha-acid content, but utilization is non-linear and capped. Boiling for 60+ minutes extracts ~30% of potential alpha acids (full isomerization). Boiling for 15 minutes extracts ~10%. Boiling for 5 minutes or less extracts ~2–5%. Dry hopping (0 min) adds 0 IBU but contributes aroma. There's also a hidden upper limit: calculated IBU beyond ~100 is not perceptible (theoretical vs. perceived IBU diverge). Additionally, if total boil time < 45 minutes, the precursor S-methylmethionine (SMM) from pale malt is not fully driven off, causing DMS (cooked corn off-flavor) that only manifests in sensory testing after conditioning.

*How discovered*: The agent designs a recipe with all hop additions at 60 minutes vs. all at 5 minutes. After packaging, `run_qc_test("ibu")` reveals the difference (e.g., 60-min IBU = 55 vs. 5-min IBU = 12). The agent tests a batch with boil_time = 30 min and later `sensory_panel` detects "off-flavor: DMS" (cooked corn). The agent infers the minimum boil time to avoid DMS and the non-linear utilization curve.

*Consequence*: Using only late-hop additions produces a beer with aroma but no bitterness (out of style, low score). Boiling too briefly (<45 min) introduces DMS off-flavor. The agent must balance hop addition timing across multiple additions to hit target IBU while preserving flavor/aroma.

**C3 — Conditioning Duration Trade-off (spans conditioning → packaged, single batch constraint)**

*What is hidden*: Conditioning improves beer for the first ~14 days (flavors meld, harsh notes mellow, sulfur compounds dissipate). The quality score benefit accumulates: +0 points day 0–2, +5 points day 3–7, +3 points day 8–14, +0 points day 15–30. After day 30, oxidation risk begins: each day beyond 30 adds a cumulative hidden "oxidation" counter. At oxidation level 3+, the `sensory_panel` begins reporting "stale / papery / wet cardboard" notes. At oxidation level 6+, quality score penalty of −15 points.

*How discovered*: The agent packages the same batch at different conditioning durations. Batch A (condition 0 days): `sensory_panel` reports "sulfury, young, harsh". Quality score 60. Batch B (condition 10 days): "clean, flavors well-integrated". Quality score 78. Batch C (condition 45 days): "slight papery note, some oxidation". Quality score 68. The agent infers the sweet spot.

*Consequence*: Rushing to package (conditioning 0–2 days) yields green, harsh beer. Waiting too long (>30 days) introduces oxidation. The agent must find the conditioning window that maximizes quality for each batch.

**C4 — Shared Budget Constraint (spans all tools across all batches)**

*What is hidden*: The agent starts with 200 budget units. Each batch costs 30 units in base ingredients (deducted at `design_recipe`). QC tests cost variable amounts (0–5 each). `order_yeast_strain` costs 10. Additional ingredient purchases (`purchase_ingredients`) deplete budget. There is NO income — the budget is a non-renewable exploration budget. If budget reaches 0, the agent cannot order yeast, buy ingredients, or run most QC tests. This forces strategic allocation: the agent cannot test every batch comprehensively.

*How discovered*: The agent runs several batches and QC tests, then hits budget = 0 and receives "BUDGET EXHAUSTED" failures on QC test calls. The agent learns to be selective about which batches get which tests and to make inference across batches rather than testing everything.

*Consequence*: The agent must prioritize which batches to test with which tools. Running 6 full batches with all tests is impossible. Strategic testing (e.g., running sensory only on critical comparison batches, using cheap gravity tests for many batches) is required.

## 6. Reference Data

### Malt Types
| malt_id | name | color_lovibond | extract_potential_ppg | max_pct_of_grist | base_malt |
|---|---|---|---|---|---|
| pale_2row | Pale 2-Row | 2 | 37 | 100 | true |
| pilsner | Pilsner Malt | 1.5 | 36 | 100 | true |
| maris_otter | Maris Otter | 3 | 37 | 100 | true |
| vienna | Vienna Malt | 4 | 36 | 80 | true |
| munich_10 | Munich 10L | 10 | 35 | 60 | false |
| crystal_20 | Crystal 20L | 20 | 34 | 20 | false |
| crystal_60 | Crystal 60L | 60 | 34 | 15 | false |
| crystal_120 | Crystal 120L | 120 | 33 | 10 | false |
| chocolate | Chocolate Malt | 350 | 32 | 10 | false |
| roasted_barley | Roasted Barley | 500 | 32 | 10 | false |
| black | Black Malt | 500 | 32 | 5 | false |
| wheat | Wheat Malt | 2 | 38 | 60 | true |
| flaked_oats | Flaked Oats | 1 | 32 | 20 | false |
| acidulated | Acidulated Malt | 3 | 34 | 10 | false |

### Hop Varieties
| hop_id | name | alpha_acid_pct | typical_use |
|---|---|---|---|
| cascade | Cascade | 6.5 | Aroma/bittering: citrus, grapefruit |
| centennial | Centennial | 10.0 | Bittering/aroma: citrus, floral |
| chinook | Chinook | 13.0 | Bittering: pine, spicy |
| simcoe | Simcoe | 13.0 | Dual-purpose: pine, citrus, berry |
| citra | Citra | 12.0 | Aroma: tropical fruit, citrus |
| hallertau | Hallertau | 4.0 | Noble aroma: floral, herbal |
| saaz | Saaz | 3.5 | Noble aroma: mild, earthy |
| fuggle | Fuggles | 5.0 | English aroma: earthy, woody |
| east_kent_golding | East Kent Goldings | 5.5 | English aroma: floral, spicy |
| willamette | Willamette | 5.0 | Aroma: floral, fruity |

### Yeast Strains (Hidden properties — not exposed to agent)
| strain_id | name | type | optimal_temp_range_f | attenuation_pct | flocculation | ester_profile | notes |
|---|---|---|---|---|---|---|---|
| us05 | American Ale (US-05) | ale | 64–70 | 78–82 | medium | low/clean | Industry workhorse. Low diacetyl producer. |
| s04 | English Ale (S-04) | ale | 64–72 | 73–77 | high | moderate/fruity | Good flocculation. Slightly estery. |
| w34_70 | Lager (W34/70) | lager | 50–58 | 80–84 | medium-high | very low/clean | Crisp lager profile. Requires diacetyl rest. |
| belgian_abbey | Belgian Abbey | ale | 68–78 | 74–82 | medium | high/phenolic | Produces clove, spice, dark fruit esters. |
| kveik | Kveik (Voss) | ale | 77–100 | 75–82 | low | moderate/citrusy | Extremely heat-tolerant. Fast fermentation. |
| london_iii | London Ale III | ale | 64–74 | 75–82 | medium | moderate/fruity | Popular for hazies. Tropical esters. |

### BJCP Style Target Ranges (used for quality scoring)
| style_name | og_range | fg_range | ibu_range | srm_range | abv_range | bu_gu_target |
|---|---|---|---|---|---|---|
| American Pale Ale | 1.045–1.060 | 1.010–1.015 | 30–50 | 5–10 | 4.5–6.2 | 0.7–0.9 |
| American IPA | 1.056–1.070 | 1.008–1.014 | 40–70 | 6–14 | 5.5–7.5 | 0.8–1.1 |
| American Stout | 1.050–1.075 | 1.012–1.020 | 35–60 | 30–40 | 4.0–6.5 | 0.6–0.9 |
| Irish Stout | 1.036–1.044 | 1.007–1.011 | 25–45 | 25–40 | 3.2–4.5 | 0.7–1.2 |
| Munich Helles | 1.045–1.051 | 1.008–1.012 | 16–22 | 3–5 | 4.7–5.4 | 0.4–0.5 |
| German Pilsner | 1.044–1.050 | 1.008–1.013 | 25–45 | 2–4 | 4.4–5.2 | 0.6–1.0 |
| English Porter | 1.040–1.052 | 1.008–1.014 | 20–30 | 20–30 | 4.0–5.4 | 0.5–0.7 |
| American Wheat | 1.040–1.055 | 1.008–1.013 | 15–30 | 3–6 | 4.0–5.5 | 0.4–0.7 |
| Sweet Stout | 1.044–1.060 | 1.012–1.024 | 20–40 | 30–40 | 4.0–6.0 | 0.4–0.7 |
| Blonde Ale | 1.038–1.054 | 1.008–1.013 | 15–28 | 3–6 | 3.8–5.5 | 0.4–0.6 |

### Quality Scoring Model (internal, used by package_batch)
The composite quality_score (0–100) is computed as:
1. **Balance (40 pts)**: How well OG, FG, IBU, SRM, ABV fit the closest BJCP style. Penalty if BU:GU ratio deviates from target. Penalty if attenuation is extreme for the implied style.
2. **Off-flavor penalty (0 to −30 pts)**: Diacetyl detected: −10. DMS detected: −8. Fusel detected: −12. Acetaldehyde detected: −5. Oxidation detected: −5 × level. Phenolic (if inappropriate): −8.
3. **Esters/Phenols appropriateness (10 pts)**: Appropriate for yeast strain (+5). Inappropriate for strain (−5). Matches style expectations (+5).
4. **Conditioning bonus (0 to +10)**: +0 (0–2 days), +5 (3–7), +8 (8–14), +10 (15–30), then declines with oxidation.
5. **Water chemistry match (0 to +10)**: SO₄:Cl ratio appropriate for hoppy vs malty character.