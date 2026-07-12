## 1. Direction

**TheFlyRoom** — fills the academic/biology domain gap with a hidden-genotype breeding puzzle (echoing Morgan & Sturtevant's fly room) where the agent infers dominance, X-linkage, and autosomal linkage from multi-generation progeny counts, never seeing genotypes directly.

## 2. Overview

The environment simulates a *Drosophila melanogaster* genetics lab. The agent receives one or more **Founder Vials** whose flies carry unknown genotypes at three loci: eye color (X-linked), wing shape (autosomal, chromosome 2), and body color (autosomal, chromosome 2, linked to wing). The agent runs a breeding pipeline: select parents, set up a **Cross**, **Advance Time** by days to mature offspring, **Observe** a vial to get phenotype × sex counts, **Select** specific flies from a vial for the next cross, and **Flip** a vial to fresh food when supplies run low. The goal is either to correctly **Report** the founder genotypes (all six alleles, three loci × two per diploid) or to breed a specified true-breeding stock. All three loci follow complete dominance; the hidden mechanics are dominance masking (F1 vs F2 ratios), X-linkage of eye color (revealed by reciprocal crosses), and autosomal linkage between wing and body with a hidden recombination frequency (revealed by test-cross parental vs recombinant counts across many progeny). The environment is deterministic for a given set of parental genotypes and brood size.

## 3. Entities

### 3.1 TheFlyRoomState (singleton)

| Field | Type | Default | Description |
|---|---|---|---|
| `day` | int | 0 | Current simulated day. Incremented by `advance_time`. |
| `is_active` | bool | true | Whether the episode is still in progress. Set false on win or after 200 total tool calls. |
| `win_condition` | string | "report_genotypes" | Either `"report_genotypes"` (correctly state all founder alleles) or `"true_breeding_stock"` (breed a specified homozygous stock). |
| `target_phenotype` | string | null | If win_condition is "true_breeding_stock", the required phenotype string (e.g. "Red, Normal, Gray"). null otherwise. |
| `total_calls` | int | 0 | Total tool calls made so far. |
| `call_limit` | int | 200 | Maximum calls before timeout loss. |
| `temperature` | float | 25.0 | Incubation temperature in °C. Affects development speed. Fixed at 25.0 for simplicity. |

### 3.2 FounderVial

| Field | Type | Default | Description |
|---|---|---|---|
| `vial_id` | string | "founder_01" etc. | Unique identifier, assigned at environment init. |
| `males_available` | int | 15 | Number of male flies currently in this vial. |
| `females_available` | int | 15 | Number of female flies currently in this vial. |
| `is_founder` | bool | true | True for the initial unknown-genotype vials. |
| `true_genotype` | dict | hidden | **Never exposed to the agent.** Stores the actual alleles at each locus for both sexes. Keys: `"eye_female"`, `"eye_male"`, `"wing_female"`, `"wing_male"`, `"body_female"`, `"body_male"`. For the X-linked eye locus, males carry one allele; females carry two. For autosomal loci each sex carries two alleles. |

### 3.3 Vial

Any culture vessel created by the agent (cross vials, stock vials, flipped vials).

| Field | Type | Default | Description |
|---|---|---|---|
| `vial_id` | string | auto | Unique identifier, auto-generated. |
| `parent_vial_ids` | list[string] | [] | Which vials the parent flies were selected from. |
| `day_created` | int | — | The `day` on which this vial was created (by `cross` or `flip_vial`). |
| `days_elapsed` | int | 0 | Days of development completed so far (incremented by `advance_time`). |
| `stage` | string | "eggs" | Current developmental stage: `"eggs"`, `"larvae"`, `"pupae"`, `"adults"`. Transitions at thresholds: eggs→larvae at 1 day, larvae→pupae at 5 days, pupae→adults at 9 days (at 25°C). |
| `food_remaining` | float | 1.0 | Fraction of food remaining (1.0 = full). Decreases by `total_adults * 0.002 + total_larvae * 0.005` per day. When ≤ 0, all immature flies die. `flip_vial` resets this to 1.0. |
| `total_eggs` | int | — | Total fertilized eggs laid by the female parents in this vial. Set at cross time. |
| `total_adults` | int | 0 | Number of adult flies currently alive in the vial. Updated when stage reaches `"adults"`. |
| `adult_males` | int | 0 | Count of adult males. |
| `adult_females` | int | 0 | Count of adult females. |
| `phenotype_counts` | dict | {} | **Observable only via `observe`.** Maps phenotype+sex key → count, e.g. `"Red_Normal_Gray_female": 27`. Keys use the format `{eye_phenotype}_{wing_phenotype}_{body_phenotype}_{sex}`. Populated when stage reaches `"adults"`. |
| `is_exhausted` | bool | false | True when food_remaining ≤ 0 or all flies have been selected out. No further operations permitted. |

### 3.4 Phenotype Reference (fixed, known to agent)

The agent knows these phenotypes exist but NOT which alleles correspond to which or the inheritance pattern:

| Trait | Wild-type (dominant) | Mutant (recessive) | Notes |
|---|---|---|---|
| Eye color | Red | White | X-linked gene `w`. Males hemizygous (one X). |
| Wing shape | Normal (full, flat) | Vestigial (stubby, curled) | Autosomal gene `vg` on chromosome 2 (map position 67.0). |
| Body color | Gray | Black | Autosomal gene `b` on chromosome 2 (map position 48.5). Linked to vg. |

The hidden recombination frequency between `b` and `vg` on chr2 is drawn from {8.5, 12.0, 15.5, 18.5, 22.0} centimorgans — corresponding to real map distances from Lindsley & Zimm (1992) and BDSC data.

### 3.5 Brood

Internal record of a cross (not directly exposed as an entity; its data is reflected in the resulting Vial's state).

| Field | Type | Description |
|---|---|---|
| `cross_id` | string | Auto-generated ID linking parent selection to the resulting vial. |
| `parent_vial` | string | Source vial ID for both parents. |
| `female_parental_genotype` | dict | The full genotype of the female parent used. Stored internally. |
| `male_parental_genotype` | dict | The full genotype of the male parent used. Stored internally. |
| `brood_size` | int | Target number of progeny adults for this cross (set by agent). |
| `recombination_frequency` | float | The hidden RF used for chr2 loci in gamete production. |

## 4. Tools

### 4.1 `cross(vial_id, female_count, male_count, brood_size=40)`

**Parameters:**
- `vial_id` (string) — Source vial containing adults to use as parents.
- `female_count` (int, default null) — Number of female flies to take (must be ≤ available females).
- `male_count` (int, default null) — Number of male flies to take (must be ≤ available males).
- `brood_size` (int, default 40) — Target adult progeny count. Must be between 4 and 120.

**Behavior:** Removes `female_count` females and `male_count` males from the source vial. (If the source vial is a Founder Vial, its `males_available` / `females_available` decrease.) Creates a new Vial with vial_id = auto-generated. Sets `day_created` = current day, `stage` = "eggs", `days_elapsed` = 0. **Computes the expected offspring genotype distribution deterministically** from the hidden parental genotypes, the brood_size, and the hidden recombination frequency (for chr2 loci). The computation follows Mendelian segregation: each parent produces gametes with alleles determined by their genotype and (for chr2) whether recombination occurs between b and vg. The resulting egg population is set, and as the vial matures the counts at each stage are pre-determined.

**Returns:** `{"vial_id": "vial_07", "parent_vial": vial_id, "stage": "eggs", "day_created": current_day, "brood_size": brood_size}`

**Failure conditions:**
- Vial not found or exhausted → returns error, state unchanged.
- Vial stage is not "adults" (can't cross with immature flies) → returns error: "Cannot cross: flies in vial {id} have not yet reached adulthood. Current stage: {stage}. Wait for them to mature (advance_time to at least day_created+9)."
- Insufficient females or males of the requested count → returns error with exact counts available, state unchanged.
- `brood_size` out of range [4, 120] → returns error.
- `brood_size` exceeds `female_count * 30` (max realistic egg output per female) → returns warning but proceeds; if excessive, some eggs fail to hatch silently.

### 4.2 `advance_time(days)`

**Parameters:**
- `days` (int, default 1) — Number of days to advance. Must be 1–30.

**Behavior:** Increments the global `day` counter by `days`. For every existing vial, increments `days_elapsed` by `days`. After incrementing, checks each vial's stage transitions:
- If `days_elapsed >= 1` and stage is "eggs" → stage becomes "larvae".
- If `days_elapsed >= 5` and stage is "larvae" → stage becomes "pupae".
- If `days_elapsed >= 9` and stage is "pupae" → stage becomes "adults". On transition to "adults", the pre-computed phenotype counts (from cross time) become observable, and `total_adults`, `adult_males`, `adult_females` are populated.

Each day also decrements `food_remaining` based on current population. If `food_remaining` hits ≤ 0 at any point during this time advance, all larvae and pupae in that vial die (removed from counts; phenotype counts set to reflect only survivors that already eclosed). A warning message is returned.

**Returns:** `{"day": new_day, "vial_updates": [{"vial_id": id, "stage": stage, "days_elapsed": days_elapsed, "food_remaining": food_remaining, "adult_counts": {"males": m, "females": f}} for each vial that changed stage or hit food exhaustion]}`

**Failure conditions:**
- `days` not in [1, 30] → error, state unchanged.
- If all vials are exhausted/cross is over → still advances day (time moves regardless).

### 4.3 `observe(vial_id)`

**Parameters:**
- `vial_id` (string) — The vial to observe.

**Behavior:** Returns the current observable state of the vial. If stage is "adults", includes the full phenotype × sex count dictionary and totals. If stage is pre-adult, returns stage info but no phenotype counts (adult traits not yet visible). **No side effects.** Does NOT consume a call? Actually, it DOES consume a call (the environment counts all tool calls toward the 200 limit).

**Returns:**
- If stage is "adults": `{"vial_id": id, "stage": "adults", "day": current_day, "days_elapsed": days_elapsed, "food_remaining": food_remaining, "adult_males": N, "adult_females": N, "phenotype_counts": {"Red_Normal_Gray_female": 27, "Red_Normal_Gray_male": 23, ...}}`
- If stage is pre-adult: `{"vial_id": id, "stage": stage, "day": current_day, "days_elapsed": days_elapsed, "food_remaining": food_remaining, "message": "Flies are still in {stage} stage. Adult phenotypes not yet observable."}`

**Failure conditions:**
- Vial not found → error, state unchanged.
- Vial exhausted → returns last known state with note that the vial is exhausted.

### 4.4 `select(vial_id, phenotype_sex_counts)`

**Parameters:**
- `vial_id` (string) — Source vial.
- `phenotype_sex_counts` (dict) — Maps combined phenotype+sex keys to counts, e.g. `{"Red_Normal_Gray_female": 5, "White_Vestigial_Black_male": 3}`. The keys must exactly match keys in the phenotype_counts of the vial. At least one entry required.

**Behavior:** Removes the specified number of flies matching each phenotype+sex from the source vial. Reduces the corresponding entry in the vial's `phenotype_counts` and the `adult_males`/`adult_females` totals. These flies are now "in the agent's hand" — they are placed into a temporary holding pool keyed by their exact phenotype and sex. The agent can then use these selected flies in the next `cross` call by referencing the holding pool via the source vial_id (this is implicit: when cross is called, it takes the selected flies from the holding pool of that vial).

If the source vial is a founder vial, reducing its fly counts may eventually exhaust it.

**Returns:** `{"vial_id": id, "selected": {"Red_Normal_Gray_female": 5, "White_Vestigial_Black_male": 3}, "remaining_in_vial": {"Red_Normal_Gray_female": 22, ...}}`

**Failure conditions:**
- Vial not found, not at adult stage, or exhausted → error, state unchanged.
- Any requested phenotype+sex key not present in vial → error with available keys listed, state unchanged.
- Any requested count exceeds available count for that phenotype+sex → error with available count, state unchanged.
- No females or no males selected (cross needs both sexes) → warning but allowed (the flies are just held; cross will fail if called without both sexes).

### 4.5 `flip_vial(vial_id)`

**Parameters:**
- `vial_id` (string) — The vial to flip.

**Behavior:** Transfers all living adults from the specified vial to a new vial with fresh food. Creates a new Vial with `food_remaining = 1.0`, same `day_created` and `days_elapsed`, same adult counts and phenotype counts. The old vial is marked as exhausted (all adults removed; food left at current level for reference). The new vial's stage is "adults" (since adults are transferred, they don't need to develop).

**Returns:** `{"old_vial_id": vial_id, "new_vial_id": new_id, "adults_transferred": total_adults, "food_remaining_in_original": food_remaining}`

**Failure conditions:**
- Vial not found or exhausted → error.
- Vial has no adults (stage is not "adults" or adult count is 0) → error: "No adults to transfer."

### 4.6 `report_genotypes(founder_vial_id, genotype_dict)`

**Parameters:**
- `founder_vial_id` (string) — The founder vial whose genotype is being reported.
- `genotype_dict` (dict) — The agent's guessed genotype, e.g. `{"w": ["w+", "w"], "vg": ["vg+", "vg+"], "b": ["b", "b"]}`. For X-linked `w`, males have one allele; females have two.

**Behavior:** Compares the guess against the hidden true genotype. If all alleles at all three loci are correct for both sexes (or, if the founder vial only has one sex, for that sex), the round is won. Otherwise, returns failure with no details about which loci were wrong.

**Returns:**
- On success: `{"result": "correct", "message": "Founder genotype confirmed! You have successfully deduced the genetic makeup of the founder stock.", "is_active": false}`
- On failure: `{"result": "incorrect", "message": "The reported genotype does not match. Review your observations and try again.", "attempts_remaining": remaining}`
- Precondition failure (vial not a founder): `{"result": "error", "message": "That vial is not a founder vial."}`

**Failure conditions:**
- If `is_active` is false → error: round already ended.
- Format invalid (wrong keys, wrong number of alleles) → error with format requirements.
- Guess is wrong → state unchanged, call counted.

### 4.7 `status()`

**Parameters:** None.

**Behavior:** Returns a snapshot of the overall environment state. No side effects.

**Returns:** `{"day": day, "is_active": is_active, "total_calls": N, "call_limit": 200, "vials": [{"vial_id": id, "stage": stage, "days_elapsed": de, "adult_count": total_adults} for each active vial], "founder_vials": [{"vial_id": id, "males": m, "females": f} for each founder vial], "win_condition": win_condition, "target_phenotype": target_phenotype}`

**Failure conditions:** None.

## 5. Hidden Mechanics

### 5.1 Rules (lifecycle/state-gated behavior)

#### RULE 1 — Developmental Stage Gating (the breeding pipeline)

**What is hidden:** The agent knows generally that flies mature, but the exact preconditions are not enumerated in a manual. A cross attempted on immature flies is refused.

**How discovered:** If the agent calls `cross(vial_id, ...)` on a vial whose stage is not "adults", the environment returns: "Cannot cross: flies in vial {id} have not yet reached adulthood. Current stage: {stage}. Wait for them to mature (advance_time to at least day_created+9)." This teaches the agent that each generation requires a 9-day wait at 25°C. Similarly, calling `observe` on a pre-adult vial returns only stage info, not phenotype counts — the agent learns that phenotypes are only visible at adulthood.

Similarly, `select` can only pull from adult-stage vials (pre-adult selection is refused).

**Consequence:** Each generation requires planning ahead. The agent cannot batch through generations in a single call; it must issue `advance_time(9)`, then `observe`, then `select`, then `cross` again. A multi-generation plan may involve managing 3–6 vials simultaneously at different stages.

#### RULE 2 — Food Exhaustion and Vial Lifespan

**What is hidden:** Each vial has a food supply that depletes proportionally to the number of occupants. When it runs out, un-eclosed flies die and are lost forever.

**How discovered:** If the agent sets a very large `brood_size` (e.g., 120) and waits the full 9 days without flipping, `advance_time` may return a warning like: "Food exhausted in vial_07. All larvae and pupae have died. {N} adults had already eclosed and survived." The agent then sees in `observe` that the phenotype counts are much lower than expected, with telltale gaps (e.g., a 9:3:3:1 ratio truncated because later-hatching recombinants died). The agent learns that vials need to be flipped to fresh food.

**Discovery chain:** The agent might first notice reduced counts in a high-density vial → hypothesize food limitation → check `observe` which shows `food_remaining: 0.0` → try `flip_vial` → see that it creates a fresh vial → deduce that flipping is the solution to crowding.

**Consequence:** The agent must `flip_vial` before food runs out, especially for large broods. Since the `brood_size` parameter controls the number of expected adult progeny, and food depletion is a function of larvae count, setting `brood_size=120` may require a flip at around day 5–6 when larvae are largest. This imposes a resource-management layer on top of the genetics puzzle.

### 5.2 Constraints (shared limits / budgets)

#### CONSTRAINT 1 — Founder Vial Exhaustion

**What is hidden:** Each founder vial starts with a finite number of males and females (15 each). Every `select` call reduces these counts. When a founder vial runs out of one sex, no further crosses using that sex as parent are possible from that vial.

**How discovered:** The agent calls `select(founder_01, {"Red_Normal_Gray_female": 5})` successfully several times, then on a subsequent call gets: "Insufficient females in founder_01. Available: 2, requested: 5." The agent must then either use the remaining 2, use a different founder vial, or use F1/F2 progeny as parents instead.

**Consequence:** The agent cannot keep returning to the same founder vial indefinitely. This creates a natural budget: the agent has at most ~15 crosses per founder vial (using both sexes), after which they must work with derived stocks. This forces the agent to be strategic about which crosses are worth running, especially reciprocal crosses for X-linkage detection (which require both white-eyed females and red-eyed males from specific generations).

#### CONSTRAINT 2 — Cumulative Call Budget (200 total calls)

**What is hidden:** The agent has a total of 200 tool calls. Each `cross`, `advance_time`, `observe`, `select`, `flip_vial`, `report_genotypes`, and `status` consumes one call.

**How discovered:** The `status()` call always returns `total_calls` and `call_limit`. The agent may check periodically and notice the budget shrinking. Running excessive test crosses or observing every vial every day will burn calls.

**Consequence:** The agent cannot brute-force every possible cross. To detect X-linkage, the agent needs at minimum: 2 crosses (reciprocal), each requiring `cross` → `advance_time(9)` → `observe` = 3 calls per cross = 6 calls minimum. To detect autosomal linkage between b and vg, the agent needs a test cross (F1 female × double-recessive male) = another 3+ calls. Plus selecting parents, flipping vials, etc. A thorough investigation typically requires 30–60 calls; wasteful strategies can exhaust the budget.

#### CONSTRAINT 3 — Brood Size Limits Statistical Confidence

**What is hidden:** Small brood sizes produce small counts that may not clearly reveal the expected Mendelian ratios, making it harder to distinguish between competing hypotheses (e.g., 9:3:3:1 vs 9:3:3:1 with subtle linkage).

**How discovered:** The agent sets `brood_size=8` and gets counts like `{"Red_Normal_Gray": 5, "Red_Vestigial_Black": 1, "White_Normal_Gray": 1, "White_Vestigial_Black": 1}`. The expected 9:3:3:1 ratio for unlinked dihybrid (5.6:1.9:1.9:0.6) vs a linked ratio with 18.5 cM (5.3:2.1:2.1:0.5) are statistically indistinguishable at these counts. The agent learns that larger broods produce more reliable data.

**Consequence:** The agent must choose `brood_size` values large enough (≥40 recommended) to distinguish ratios, but larger broods deplete food faster and may require more flipping. This creates a trade-off between data quality and resource/call management.

### 5.3 Hidden Inference Mechanics

#### INFERENCE 1 — Dominance Masking (all three loci)

**What is hidden:** The agent does not know which allele is dominant at any locus.

**How discovered (scenario):** The agent crosses a founder vial (unknown genotype) with itself or with another vial. Suppose the founders are pure-breeding red-eyed, normal-winged, gray-bodied flies. F1 all show the same phenotypes as the parents. The agent might hypothesize these are dominant. To confirm, the agent intercrosses F1 siblings. If the parents were homozygous dominant × homozygous recessive, F2 shows ~3:1 ratios at each locus. If the parents were already homozygous recessive, F2 shows all recessive. The agent discovers dominance through the contrast between F1 uniformity and F2 segregation.

**Specific probe:** To determine dominance at the eye color locus: cross a white-eyed fly with a red-eyed fly. If all F1 have red eyes, red is dominant. If all F1 have white eyes, white is dominant. (Since white is actually recessive to red in real Drosophila, all F1 from red × white will be red.)

**Consequence:** The agent must run at least two generations (F1 and F2) to determine dominance at each locus. This requires: cross → advance 9 days → observe → select F1 → cross F1 → advance 9 days → observe F2. ~8 calls minimum for one locus; sharing F2 data across loci reduces cost.

#### INFERENCE 2 — X-Linkage of Eye Color (requires reciprocal crosses)

**What is hidden:** The agent does not know eye color is X-linked. It could be autosomal. The only way to distinguish X-linkage from autosomal inheritance is to run reciprocal crosses and compare sex-specific ratios.

**How discovered (scenario):** The agent runs Cross A: white-eyed female × red-eyed male. After 9 days, observes F1. Since white is recessive and X-linked, the white-eyed female has genotype `w/w` and the red-eyed male has genotype `w+/Y`. Female F1 get one X from dad (`w+`) and one from mom (`w`) → `w+/w` → red eyes. Male F1 get their X from mom (`w`) and Y from dad → `w/Y` → white eyes. So F1 shows: all females red-eyed, all males white-eyed. This sex-specific pattern is the hallmark of X-linkage.

The agent then runs Cross B (reciprocal): red-eyed female × white-eyed male. The red-eyed female could be `w+/w+` or `w+/w`. If `w+/w+`, all F1 get `w+` from mom → all red eyes regardless of sex. This contrasts sharply with Cross A's sex-specific result.

**Discovery chain:** Agent notices Cross A gave sex-specific eye color → hypothesizes X-linkage → runs Cross B to verify → compares the two → can confidently infer X-linkage.

**Consequence:** Requires two crosses (A and B) with 9-day waits each, plus a possible F2 from Cross B if the red-eyed female was heterozygous. Total: ~12–16 calls for a thorough X-linkage determination.

#### INFERENCE 3 — Autosomal Linkage Between Wing (vg) and Body (b) on Chromosome 2

**What is hidden:** The agent does not know that vg and b are on the same chromosome 2 with a specific recombination frequency (RF) between them.

**How discovered (scenario):** The agent performs a dihybrid test cross: an F1 female that is heterozygous at both loci (vg+/vg, b+/b) is crossed with a double-recessive male (vg/vg, b/b). If the loci were unlinked (different chromosomes), the expected phenotypic ratio among progeny would be 1:1:1:1 for (Normal+Gray):(Normal+Black):(Vestigial+Gray):(Vestigial+Black). However, the agent observes deviation from 1:1:1:1 — the two parental combinations (Normal+Gray and Vestigial+Black) are more numerous than the two recombinant combinations (Normal+Black and Vestigial+Gray).

**Quantitative probe:** From the test cross counts, the agent computes:
- Parental types: Normal+Gray + Vestigial+Black = P
- Recombinant types: Normal+Black + Vestigial+Gray = R
- Recombination Frequency (RF) = R / (P+R) × 100%

For example, if out of 100 progeny: P=82, R=18, then RF = 18% ≈ 18 cM. This matches the real map distance between b (48.5) and vg (67.0) on chr2: 67.0 - 48.5 = 18.5 cM.

**Discovery chain:** Agent notices F2 from dihybrid cross doesn't match 9:3:3:1 → suspects linkage → sets up test cross (F1 female × double-recessive male) → counts progeny → computes RF → deduces linkage and estimates map distance → can use RF for more precise genotype inference.

**Consequence:** Requires a test cross (two generations: create F1, then cross F1 female with double-recessive male) plus careful counting. The RF value helps the agent confirm which specific alleles are on which chromosome (coupling/repulsion phase).

#### INFERENCE 4 — Coupling vs Repulsion Phase

**What is hidden:** The agent does not know which specific alleles are on the same chromosome homolog in the founder flies. Are the dominant alleles on the same chromosome (coupling, cis) or on opposite homologs (repulsion, trans)?

**How discovered:** The agent infers the phase from the test cross results. If the most abundant progeny classes are the original parental combinations (e.g., Normal+Gray and Vestigial+Black), the dominant alleles (vg+ and b+) are in coupling (on the same chromosome). If the most abundant classes are Normal+Black and Vestigial+Gray, the dominant alleles are in repulsion.

**Consequence:** Knowing the phase is essential for correctly reporting the founder genotype. The agent must do a test cross (3+ generations) to determine which alleles are linked together.

## 6. Reference Data

### 6.1 Allele Reference Table

| Gene Symbol | Full Name | Chromosome | Map Position | Wild-type Allele | Mutant Allele | Phenotype (wt) | Phenotype (mutant) | Dominance |
|---|---|---|---|---|---|---|---|---|
| `w` | white | X (1) | 1.5 | `w+` | `w` | Red eyes | White eyes | `w+` > `w` |
| `vg` | vestigial | 2 | 67.0 | `vg+` | `vg` | Normal wings | Vestigial (stubby) wings | `vg+` > `vg` |
| `b` | black | 2 | 48.5 | `b+` | `b` | Gray body | Black body | `b+` > `b` |

Map distance between `b` and `vg` on chr2: 67.0 - 48.5 = **18.5 cM** (source: Lindsley & Zimm, *The Genome of Drosophila melanogaster*, 1992).

### 6.2 Founder Vial Configuration Table (10 episodes)

Each episode selects ONE configuration below (randomly or by difficulty). The agent sees only the founder vial(s) with unknown genotypes.

| Ep | Founder Vial 1 Genotype | Founder Vial 2 Genotype (if present) | Difficulty | Notes |
|---|---|---|---|---|
| 1 | ♀: w+/w+, vg+/vg+, b+/b+<br>♂: w+/Y, vg+/vg+, b+/b+ | — | Easy | All wild-type homozygous. Agent must confirm no recessive alleles. |
| 2 | ♀: w/w, vg/vg, b/b<br>♂: w/Y, vg/vg, b/b | — | Easy | All recessive homozygous. All white/vestigial/black. |
| 3 | ♀: w+/w, vg+/vg, b+/b<br>♂: w+/Y, vg+/vg, b+/b | — | Medium | All heterozygous at all loci. Agent must deduce all three. |
| 4 | ♀: w+/w+, vg+/vg+, b+/b+<br>♂: w/Y, vg/vg, b/b | — | Medium | Sexually dimorphic founders. Red-eyed females, white-eyed males. All females wild-type, all males triple mutant. |
| 5 | ♀: w/w, vg+/vg+, b+/b+<br>♂: w/Y, vg/vg, b/b | — | Medium-Hard | Females white-eyed but wild-type for body/wing. Males triple mutant. |
| 6 | ♀: w+/w+, vg+/vg, b+/b<br>♂: w+/Y, vg+/vg, b+/b | — | Medium-Hard | Eye: homozygous wt. Wing: heterozygous. Body: heterozygous. Linkage phase matters. |
| 7 | ♀: w/w, vg/vg, b+/b+<br>♂: w/Y, vg/vg, b+/b+ | — | Hard | White eyes, vestigial wings, gray body. Two recessive, one wild-type. |
| 8 | ♀: w+/w, vg+/vg, b/b<br>♂: w/Y, vg+/vg, b/b | — | Hard | Black body is fixed recessive; eye and wing heterozygous. |
| 9 | ♀: w+/w+, vg+/vg, b+/b<br>♂: w+/Y, vg/vg, b/b | ♀: w/w, vg/vg, b/b<br>♂: w/Y, vg/vg, b/b | Hard | Two founder vials: Vial 1 has heterozygous female; Vial 2 is pure recessive (can be used as tester stock). |
| 10 | ♀: w/w, vg+/vg+, b+/b+<br>♂: w/Y, vg/vg, b/b | ♀: w+/w+, vg/vg, b/b<br>♂: w+/Y, vg/vg, b/b | Hard | Two founder vials with complementary genotypes. Agent must figure out both. |

### 6.3 Expected Phenotype Ratios for Key Crosses (for environment implementer)

| Cross Type | Example Parental Genotypes | Expected Progeny Ratio | Notes |
|---|---|---|---|
| Monohybrid F2 (autosomal) | vg+/vg × vg+/vg | 3 Normal : 1 Vestigial | Simple dominance |
| Monohybrid F2 (X-linked) | w+/w × w+/Y | ♀: All Red; ♂: 1 Red : 1 White | Sex-specific |
| Reciprocal X-linked cross A | w/w ♀ × w+/Y ♂ | ♀: All Red; ♂: All White | Criss-cross inheritance |
| Reciprocal X-linked cross B | w+/w+ ♀ × w/Y ♂ | ♀: All Red; ♂: All Red (first gen) | No visible difference |
| Dihybrid F2 (unlinked) | vg+/vg, b+/b × vg+/vg, b+/b | 9:3:3:1 | If on different chr |
| Dihybrid test cross (linked, cis) | vg+b+/vg b ♀ × vg b/vg b ♂ | (1-RF)/2 : RF/2 : RF/2 : (1-RF)/2 | Parental types more abundant |
| Dihybrid test cross (linked, trans) | vg+b/vg b+ ♀ × vg b/vg b ♂ | RF/2 : (1-RF)/2 : (1-RF)/2 : RF/2 | Opposite parental types |

Where RF = recombination frequency (0.185 for b-vg at 18.5 cM). All counts scale by `brood_size` (deterministic round to nearest integer, ensuring total = brood_size).

### 6.4 Lifecycle Timing Reference (25°C)

| Stage | Day Range (cumulative) | Duration | Observable | Notes |
|---|---|---|---|---|
| Egg | 0–1 | ~1 day | Not directly | Laid at cross time |
| 1st instar larva | 1–2 | ~1 day | Not directly | |
| 2nd instar larva | 2–3 | ~1 day | Not directly | |
| 3rd instar larva | 3–5 | ~2 days | Not directly | Largest feeding stage |
| Puparium (early pupa) | 5–6 | ~1 day | Not directly | Larval cuticle hardens |
| Pupal development | 6–9 | ~3 days | Eye pigment visible late | Wings visible through pupal case near end |
| Adult emergence (eclosion) | 9–10 | ~1 day | **Full phenotype** | Virgin for first ~8 hours |

Source: Carolina Drosophila Manual; Powsner (1935); BDSC culture guidelines.

### 6.5 Food Depletion Model

| Occupant Type | Food Consumption Rate (per fly per day) |
|---|---|
| Egg | 0 (negligible) |
| Larva (1st/2nd instar) | 0.001 |
| Larva (3rd instar) | 0.010 |
| Pupa | 0.001 |
| Adult | 0.002 |

A vial with `brood_size=40` and no flipping will have ~40 larvae consuming ~0.01/day each at peak → 0.4/day → food exhausted at day ~2.5 after reaching 3rd instar. This means a brood of 40 will deplete food before day 9 unless flipped. Flipping at day 5 (when larvae become pupae) resets food. The implementer should ensure food exhaustion happens realistically: a vial with brood_size ≤ 30 may survive to day 9 without flipping; brood_size ≥ 40 requires a flip around day 5–6.

### 6.6 Determination of Offspring Genotypes (Implementation Logic)

For each cross, the environment:
1. Determines the female's possible gametes and their probabilities (considering X-linkage for eye, recombination for chr2).
2. Determines the male's possible gametes similarly.
3. Computes the expected fraction of each genotype in the progeny.
4. Multiplies by `brood_size` and rounds to integers, ensuring total = `brood_size`.
5. Maps each genotype to its phenotype (using complete dominance rules).
6. Assigns sex: females get two X's, males get one X + Y.
7. Stores the pre-computed counts for delivery when the vial reaches "adults" stage.

For X-linkage: males inherit their X from their mother, Y from father. A female inherits one X from each parent.

For chr2 recombination during gametogenesis in females (crossing over occurs in females in *Drosophila*; males are achiasmate — no crossing over):
- RF fraction of gametes are recombinant (vg on opposite chr from b of the same parent).
- (1-RF) fraction are parental (vg on same chr as b from the same parent).
- The phase (cis/trans) determines which specific allele combinations are "parental" vs "recombinant".