# 1. Existing-Environment Analysis

## Domains Covered
All three existing environments belong to the **finance** domain:

| Environment | Core System | What it Does |
|---|---|---|
| PlaidFinancialDataAggregation | Bank data aggregation | Links accounts, reads transactions/balances/identity/auth numbers |
| StripeInvoicing | Billing system | Draft → open → paid/uncollectible/void lifecycle, credit notes, invoice items |
| StripePaymentIntents | Payment processing | Customers, payment methods, intents, charges, refunds, card testing |

## Gaps Identified

### Domain Gap
Every environment is **finance/FinTech**. No coverage exists for: gaming, energy, health, travel, agriculture, environment, social media, or other domains.

### Mechanics Gap (Critical)
All three environments are **well-documented API protocols** where the assistant reads a manual and follows documented state transitions. The difficulty is in *executing correctly*, not in *figuring out how the system works*. There is zero need for the assistant to probe, form hypotheses, or uncover hidden logic. The rules are stated upfront.

**No existing environment has hidden, discoverable mechanics** — the core design requirement of this exercise.

### Depth Gap
The existing environments are primarily **queries and CRUD operations** on predefined entities. Interactions are shallow: create an entity, transition its state, read it back. The complexity lives in a single call's parameter validation, not across a chain of calls where later outcomes depend on earlier choices in non-obvious ways.

## Conclusion
There is a clear opening for an environment in the **gaming** domain that embeds **hidden rules requiring multi-call probing and hypothesis formation** — exactly the kind of "complex mode" world described in the brief.

---

# 2. Overview

## Environment: The Alchemist's Atelier

**Domain**: Gaming  
**Core concept**: An alchemical crafting laboratory where the assistant plays as a novice alchemist's apprentice transcribing a damaged grimoire. The grimoire's recipe pages are faded, torn, or written in cryptic shorthand. The assistant must reconstruct the recipes by systematically combining ingredients, observing results, and inferring the hidden principles of alchemical transmutation.

**Core loop**: Select two ingredients → combine them via a tool (mortar, alembic, crucible) → observe the result → record the discovered recipe → use new substances as ingredients in further experiments.

**What makes it a "hidden mechanics" environment**: The recipe table is never given to the assistant upfront. Every successful combination is a discovery. But more importantly, the alchemical system has **latent rules that transcend individual recipes** — ordering constraints, catalyst behavior, quality inheritance, milestone gating, and resource budgets — that the assistant must infer by observing patterns across multiple experiments.

---

# 3. Research Findings

## 3a. Design Inspiration Sources (Pure Inspiration)

1. **Little Alchemy 1 & 2** (Recloak / Jakub Koziol, 2010-2017)  
   *Source: little-alchemy.fandom.com, dexerto.com, thegamer.com*  
   - Starts with 4 basic elements (Air, Earth, Fire, Water), expands to 580+ elements  
   - "Time" element is a **milestone unlock** — appears automatically at 100 discoveries, not via a recipe  
   - Elements have tiers: simple → complex, with later elements requiring multi-step chains  
   - Many elements have multiple recipe paths (e.g., "Alien" = Life + Space OR Life + Galaxy)  
   - **Key inspiration**: milestone gating, substitution equivalence, discovery-driven progression

2. **Hadean Lands** (Andrew Plotkin, 2014)  
   *Source: blog.zarfhome.com (designer's own post on alchemy puzzle design)*  
   - "The core arc is the limited supply of four key elements. You need all four for the endgame."  
   - Design principle: "Any action you try on a given substance will produce a new and interesting result"  
   - Principle of **economy**: "Everything in the game should be used at least twice, ideally in slightly different ways"  
   - Rituals produce distinctive feedback — right vs. wrong actions give observably different sensory descriptions  
   - Recipes are given, but substitution and inversion of ritual elements creates hidden depth  
   - **Key inspiration**: limited-element budget, multi-use constraint, observable failure modes that teach

3. **Hidden Grimoire: Idle Alchemy** (claucas, 2025)  
   *Source: itch.io*  
   - "22 recipes are hidden behind cryptic-but-fair hints, the only way to learn them is to experiment"  
   - "Every failed mix yields Residue, and even Residue hides a recipe of its own"  
   - **Key inspiration**: failure-as-information (failed experiments produce valuable byproducts)

4. **Game of Hidden Rules (GOHR)** (Pulick et al., 2022-2024)  
   *Source: arXiv 2207.10218, rulegame.wisc.edu*  
   - Board-clearing game where a hidden rule determines which pieces go in which buckets  
   - Rule syntax supports stationary (feature-based), non-stationary (sequence-based), and priority rules  
   - DQN agent must infer rules through trial and error over multiple episodes  
   - **Key inspiration**: structured rule language, hidden rule as core mechanic, episodic learning

5. **Hero's Journey** (asherz720, 2026)  
   *Source: GitHub*  
   - RPG-style game where some rules are deliberately hidden; agent infers from demonstrations  
   - Tests inductive reasoning: see examples → infer hidden pattern → apply to novel entities  
   - **Key inspiration**: rule induction from observation, demonstration-based learning

6. **Noita Alchemy** (Nolla Games, 2020)  
   *Source: mejoress.com*  
   - Three-ingredient system where some ingredients are **catalysts marked with * — not consumed** in the transformation  
   - Catalyst modifies the reaction but persists (e.g., "Teleportatium" evaporates acid without being consumed)  
   - **Key inspiration**: catalyst mechanics (ingredient that enables a reaction but is not itself consumed)

7. **ScalyTales** (2024)  
   *Source: scalytales.com*  
   - Genetics simulator: "Hidden alleles only discoverable by breeding"  
   - Non-Mendelian inheritance patterns toggleable; inbreeding coefficient tracking  
   - **Key inspiration**: hidden traits revealed only by specific combinations, quality inheritance

## 3b. Grounding References (Real-World API Patterns)

The environment is **invented** (not a wrapper around a real API), so grounding references serve to make entities, tools, and constraints feel realistic and self-consistent:

- **Little Alchemy recipe catalogs** (multiple sources) for realistic element hierarchies and naming conventions  
- **Hadean Lands design document** for principle of "limited supply of key resources" and ritual-failure feedback  
- **GOHR framework** for how hidden rules can be systematically defined and how agents can discover them through repeated interaction  
- **Noita catalyst mechanic** for the concept of non-consumed reagents that enable transformations

---

# 4. Entities

## 4.1 Ingredient
**Purpose**: The fundamental substance in the alchemical system. Ingredients are what the assistant combines to discover new substances. Every discovered substance becomes a new ingredient.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `ing_` | — | Unique identifier |
| `name` | string | 2-50 chars, unique | — | Human-readable name (e.g., "Aqua Regia") |
| `category` | string | One of: `base`, `refined`, `compound`, `essence`, `catalyst` | `base` | Broad category determining behavior |
| `tier` | integer | 1-10 | 1 | Complexity tier (1 = basic, 10 = magnum opus). Influences which recipes this ingredient can participate in. |
| `discovery_depth` | integer | 0-20 | 0 | How many combination steps from base elements this ingredient is (0 = starter). Not directly visible to assistant — must be inferred from behavior. |
| `purity` | float | 0.0 - 1.0 | 1.0 | Quality of the substance, inherited from creation path. Higher purity enables higher-tier recipes. Influences yield quantity in certain reactions. |
| `yield_quantity` | integer | 1-10 | 1 | How many units are produced when this ingredient is created. Some recipes consume multiple units. |
| `is_catalyst` | boolean | — | false | If true, this ingredient enables certain reactions without being consumed. |
| `catalyst_uses_remaining` | integer | null | null | Number of times a catalyst can be used before depletion (null = not a catalyst or unlimited). Hidden from assistant — must be discovered by observing that a catalyst stops working. |
| `decay_timer` | integer | null | null | Number of future experiments this ingredient survives before degrading. Hidden — discovered when a once-pure substance produces unexpectedly weak results. |
| `created_at_step` | integer | — | — | The experiment step number when this ingredient was first discovered. |

## 4.2 Experiment
**Purpose**: Records a single attempted combination. Every experiment is logged and can be inspected. Failed experiments are as informative as successes.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `exp_` | — | Unique identifier |
| `step_number` | integer | Auto-incrementing | — | Sequential experiment number |
| `ingredient_a_id` | string | References Ingredient.id | — | First ingredient used |
| `ingredient_b_id` | string | References Ingredient.id | — | Second ingredient used |
| `tool_id` | string | References Tool.id | — | Which tool was used |
| `result_ingredient_id` | string | null if failed | — | The resulting ingredient, if successful |
| `success` | boolean | — | — | Whether the combination produced a new substance |
| `byproduct` | string | null | — | Any byproduct created (e.g., "Residue" on failures, "Essence Dust" on successes) |
| `essence_cost` | integer | — | — | How much essence was consumed |
| `observation` | string | — | — | A textual description of what happened — smoke color, bubbling pattern, sound, scent. Changes subtly based on hidden factors (purity, catalyst presence, milestone state). This is the **primary discovery channel** for hidden mechanics. |

## 4.3 Tool
**Purpose**: Equipment used to perform combinations. Different tools enable different kinds of reactions. Some tools unlock new recipe paths, and tool choice matters for certain hidden combinations.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `tl_` | — | Unique identifier |
| `name` | string | 2-40 chars | — | e.g., "Mortar and Pestle", "Alembic", "Crucible", "Crystal Vial", "Athanaor" |
| `description` | string | — | — | What the tool does |
| `required_tier` | integer | 1-10 | 1 | Minimum ingredient tier this tool can handle |
| `essence_multiplier` | float | 0.5 - 3.0 | 1.0 | Modifies essence cost of experiments using this tool. Hidden — discovered by comparing costs across tools. |
| `available` | boolean | — | true | Whether the tool is unlocked. Milestone-gated. |

## 4.4 AtelierState
**Purpose**: The overall state of the laboratory. Tracks resources, milestone progress, and environment-wide constraints.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `essence` | integer | 0-1000 | 100 | Mana-like resource consumed by experiments. Regenerates by 1 per step (max 100). |
| `discovery_count` | integer | — | 4 | Total unique ingredients discovered |
| `step_count` | integer | — | 0 | Total experiments performed |
| `milestones_unlocked` | list of strings | — | [] | Milestones reached (e.g., `milestone_10`, `milestone_25`, `milestone_50`). Each unlocks new tools, ingredients, or recipe paths. Hidden — the assistant discovers these when an experiment suddenly starts producing results that were previously impossible. |
| `residue_stored` | integer | — | 0 | Accumulated from failed experiments. Can be used as a catalyst once enough is collected. Hidden mechanic. |
| `essence_regeneration_rate` | integer | — | 1 | Essence recovered per step. Can increase via milestones. |

## 4.5 Recipe
**Purpose**: A known combination that has been discovered. The recipe book starts empty and grows as the assistant experiments.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `rcp_` | — | Unique identifier |
| `ingredient_a_id` | string | References Ingredient.id | — | First ingredient |
| `ingredient_b_id` | string | References Ingredient.id | — | Second ingredient |
| `optional_tool_id` | string | Nullable | null | Which tool must be used (null = any tool works) |
| `result_id` | string | References Ingredient.id | — | The resulting ingredient |
| `discovered_at_step` | integer | — | — | When this recipe was first successfully used |

---

# 5. Tools

## 5.1 `examine_atelier`
**Description**: Returns the current state of the laboratory — essence, tools available, milestone status (visible ones), and number of known ingredients. No cost.

**Parameters**: None.

**Behavior**: Returns a snapshot of `AtelierState` and lists of known ingredients, available tools, and discovered recipes.

**Return value**: `{ "essence": 85, "step_count": 12, "discovery_count": 7, "tools": [...], "known_ingredients": [...], "known_recipes": [...], "residue": 3 }`

**Failure conditions**: Never fails.

## 5.2 `examine_ingredient`
**Description**: Inspects a specific ingredient in detail — name, category, description, and observable properties. The hidden fields (decay timer, catalyst uses remaining, purity score) are NOT shown — but the observation text may hint at them.

**Parameters**:
| Parameter | Type | Default | Description |
|---|---|---|---|
| `ingredient_id` | string | required | The ingredient to examine |

**Behavior**: Returns all visible properties of the ingredient plus a flavor text observation.

**Return value**: `{ "id": "ing_aqua_regia", "name": "Aqua Regia", "category": "compound", "tier": 4, "observation": "A fuming golden liquid that seems to shimmer with an inner heat. The vial feels faintly warm." }`

**Failure conditions**: If ingredient_id not found → "No such ingredient in the grimoire."

## 5.3 `combine`
**Description**: The primary action. Attempts to combine two ingredients using a tool. Consumes essence. May succeed (produce a new ingredient) or fail (produce residue). 

**Parameters**:
| Parameter | Type | Default | Description |
|---|---|---|---|
| `ingredient_a` | string | required | ID of the first ingredient |
| `ingredient_b` | string | required | ID of the second ingredient |
| `tool` | string | "mortar_and_pestle" | Which tool to use |

**Behavior**:
1. Validates that both ingredients exist and are available (not decayed or consumed)
2. Validates that the tool is unlocked
3. Checks if ingredient_a tier or ingredient_b tier exceeds tool's `required_tier` — if so, the tool shatters or is inadequate, returning an observation hinting that a better tool is needed
4. Deducts essence = base_cost (default 5) × tool.essence_multiplier
5. Checks the recipe table for a match (ingredient_a + ingredient_b + tool combination)
6. If recipe exists → creates result, applies purity inheritance (average of parents), sets decay timer based on purity, returns success observation
7. If no recipe exists → the assistant observes the failure (color, sound, residue produced), increments residue_stored
8. Checks milestone conditions after each experiment

**Return value on success**: `{ "success": true, "result": { "id": "ing_brimstone", "name": "Brimstone", "tier": 3, "category": "refined" }, "observation": "The mixture turns a deep orange and begins to smoke with a sharp, sulfuric smell. A lump of Brimstone forms in the crucible.", "essence_consumed": 5, "byproduct": null }`

**Return value on failure**: `{ "success": false, "observation": "The liquids sizzle and separate, producing an acrid blue smoke. Nothing useful forms, but a black residue coats the bottom of the vessel.", "essence_consumed": 5, "byproduct": "residue" }`

**Failure conditions**:
- Insufficient essence → `{ "success": false, "error": "Not enough essence. Need 5, have 2." }`, state unchanged
- Unknown ingredient → refused, state unchanged
- Tool inadequate for ingredient tier → `{ "success": false, "observation": "The Mortar and Pestle cannot handle such a powerful substance. The ingredient pulses with energy and leaps from the bowl." }`, but essence is still consumed (wasted)
- Ingredient has decayed → `{ "success": false, "observation": "The ingredient crumbles to dust as you reach for it. It seems to have degraded over time." }`, ingredient removed from inventory

## 5.4 `describe_experiment`
**Description**: Returns the full observation log for a past experiment — including details the assistant might have missed on first glance.

**Parameters**:
| Parameter | Type | Default | Description |
|---|---|---|---|
| `experiment_id` | string | required | Which experiment to inspect |

**Behavior**: Retrieves the saved Experiment record. Returns the observation text, which may contain clues the assistant can re-read to form hypotheses.

**Return value**: `{ "step": 14, "ingredient_a": { "id": "ing_quicksilver", "name": "Quicksilver" }, "ingredient_b": { "id": "ing_sulfur", "name": "Sulfur" }, "tool": "crucible", "success": true, "result_id": "ing_cinnabar", "byproduct": null, "essence_cost": 8, "observation": "..." }`

**Failure conditions**: Experiment ID not found → "No record of that experiment."

## 5.5 `list_experiments`
**Description**: Lists all experiments performed, with filtering options.

**Parameters**:
| Parameter | Type | Default | Description |
|---|---|---|---|
| `success_only` | boolean | false | Filter to only successful experiments |
| `ingredient_id` | string | null | Filter to experiments involving this ingredient |
| `limit` | integer | 25 | Max results |

**Behavior**: Returns chronological list of experiments with summary info.

**Return value**: `{ "experiments": [...], "total_count": 42, "has_more": true }`

## 5.6 `transmute_residue`
**Description**: Attempts to transmute accumulated residue into a useful substance. Consumes all stored residue. Only available once enough residue has accumulated (hidden threshold).

**Parameters**: None.

**Behavior**: If `residue_stored >= 5`, consumes 5 residue and produces a random low-tier ingredient. If `residue_stored < 5`, fails.

**Return value on success**: `{ "success": true, "result": { "id": "ing_ash_essence", "name": "Ash Essence", "tier": 2 }, "observation": "The black residue glows faintly, then compresses into a small gray crystal. Ash Essence." }`

**Return value on failure**: `{ "success": false, "observation": "Not enough residue to attempt transmutation. Need more failed experiments." }`

---

# 6. Hidden Mechanics

## RULES (State-Gated / Lifecycle Behavior)

### Rule 1: Tier Gating — High-Tier Ingredients Refuse Low-Tier Tools

**What is hidden**: An ingredient's `tier` field is visible, but the constraint that **a tool can only handle ingredients up to (required_tier + 2)** is not documented. The Mortar and Pestle (required_tier=1) works for tiers 1-3. Attempting to crush a tier 4 ingredient in it causes the tool to be inadequate.

**How it is discovered**: The assistant creates a tier 4 ingredient (e.g., "Cinnabar"), then tries to combine it with something using the Mortar and Pestle. Instead of a normal failure (which produces residue), the tool "cannot handle" the substance and the ingredient is returned undamaged — but essence is still consumed. The observation says: *"The Mortar and Pestle cannot contain such a potent substance. The Cinnabar rolls out of the bowl as if repelled."*

**Consequence**: The assistant must deduce that higher-tier ingredients require better tools (Alembic, Crucible, Athanaor). They discover this when they unlock a new tool and retry the combination — and it works. This teaches that tool choice is a strategic variable, not just flavor.

---

### Rule 2: Milestone Gating — Certain Recipes Only Work After Enough Discoveries

**What is hidden**: Following the Little Alchemy 2 "Time" mechanic (source: gamerant.com — "time appears after 100 items discovered"), certain recipes in this environment are **inactive until the assistant reaches a discovery milestone**. For example, the recipe for "Philosopher's Mercury" (ingredient_a = Quicksilver, ingredient_b = Salt of Wisdom) will always fail until `discovery_count >= 25`, at which point it starts succeeding.

**How it is discovered**: The assistant tries a combination that seems logical given the names and categories of the ingredients — and it fails. They try again later (after discovering more substances), and it suddenly succeeds. The success observation might hint at the mechanism: *"The mixture remains inert at first, but then something seems to awaken—as if the lab itself recognizes your growing mastery. The Quicksilver and Salt of Wisdom blend into a shimmering silver liquid: Philosopher's Mercury."*

**Consequence**: The assistant learns that the laboratory "levels up" with them. They cannot brute-force all combinations in one go; they must explore breadth-first, building up their discovery count before deep chains become possible.

---

### Rule 3: Order Sensitivity — A + B ≠ B + A for Catalyst Reactions

**What is hidden**: For reactions involving a catalyst, the **order matters**. If ingredient A is a catalyst and B is a base, the reaction works. If B is placed first and A second, the catalyst is not recognized and the reaction fails. More subtly, the system checks if the first-placed ingredient matches a "base" pattern — if the first ingredient lacks the right properties, the catalyst cannot bind.

**How it is discovered**: The assistant tries combine(catalyst, base) and it succeeds. Later they try combine(base, catalyst) and it fails with observation: *"The ingredients touch and fizzle weakly. The [base name] seems unable to accept the [catalyst name]'s influence when presented this way."* 
The assistant can then cross-reference their experiment log: all successful catalyst reactions had the catalyst in position A, all failed ones had it in position B.

**Consequence**: The assistant learns that combination order matters for certain reactions. They must develop the habit of trying both orderings when a logical combination fails.

---

### Rule 4: Purity Inheritance Chain — Impure Parents Produce Weak Offspring

**What is hidden**: When an ingredient is created from a combination, its `purity` is the **average of its two parents' purities** (with a small random variance). This means that every step in a long crafting chain degrades purity. An ingredient created from two `purity: 0.5` parents will have `purity: ~0.5`. An ingredient created from two `purity: 1.0` parents will have `purity: ~1.0`. Purity affects whether certain high-tier reactions succeed — a tier 6 reaction may require `purity >= 0.8` in at least one parent.

**How it is discovered**: The assistant creates "Aqua Regia" via two different paths. Path A: Sulfur (tier 2) + Quicksilver (tier 2) → Cinnabar (tier 4, purity 1.0). Path B: the same but through a longer chain where intermediate purities degraded. The assistant tries both Cinnabar samples in the same high-tier reaction. Path A's succeeds; Path B's fails. The only difference is the purity. The observation for the failure says: *"The Cinnabar seems faded, lacking its characteristic luster. The reaction cannot complete."*

**Consequence**: The assistant discovers that the "quality" of an ingredient depends on how it was made. Short, direct crafting chains produce purer substances than long, indirect ones. They must plan their crafting routes, choosing between fast discovery (any path works) and quality (direct paths only).

---

### Rule 5: Ingredient Decay — Substances Degrade Over Time

**What is hidden**: Every ingredient has a hidden `decay_timer` (number of experiments it survives). Each experiment step decrements this timer. When it hits 0, the ingredient is marked as "decayed" and can no longer be used. Base ingredients (tier 1) never decay. Refined ingredients (tier 2-3) decay after 20 steps. Compounds (tier 4-6) decay after 10 steps. Essences (tier 7+) decay after 5 steps. Catalysts never decay.

**How it is discovered**: The assistant crafts a rare tier 5 compound, then spends several experiments exploring basic combinations. When they return to use the compound, it crumbles to dust. The observation says: *"The [compound name] has sublimated into a faint colored vapor. Only a dry residue remains in its container."* The assistant checks old experiment logs and realizes the substance was created 12 steps ago — and that other similar-tier substances also decayed around step 10-12.

**Consequence**: The assistant learns that high-value substances are perishable. They must either use them quickly or plan their experiments so that the final recipe is attempted before intermediate ingredients decay. This forces strategic sequencing — you can't just hoard ingredients.

---

## CONSTRAINTS (Shared Accumulating Budgets)

### Constraint A: Essence Budget — Every Experiment Narrows Future Options

**What is hidden**: Essence is a regenerating resource (base: 100 max, regen 1/step). Each experiment costs 5-15 essence depending on the tool used. The assistant sees their current essence level but may not immediately grasp the regeneration dynamics or that using expensive tools (Athanaor: 3× multiplier) rapidly drains the budget.

**How it is discovered**: The assistant performs several expensive experiments in rapid succession, then reaches 0 essence. The next experiment is refused with: *"You have exhausted your essence. The laboratory needs time to replenish."*  
Examining the atelier shows essence ticking up by 1 each step. Comparing tool costs reveals the multiplier pattern: Mortar (1×), Alembic (1.5×), Crucible (2×), Athanaor (3×).  

**Consequence**: The assistant must manage essence as a strategic resource. They can do many cheap experiments (breadth-first exploration) or fewer expensive ones (targeted high-tier attempts). They can also examine the current essence level before deciding which tool to use.

---

### Constraint B: Residue Accumulation — Failure Builds a Secondary Resource

**What is hidden**: Every failed experiment produces 1 unit of residue (stored in `AtelierState.residue_stored`). When `residue_stored >= 5`, the `transmute_residue` tool becomes available, allowing the assistant to convert 5 residue into a random low-tier ingredient. When `residue_stored >= 15`, a hidden recipe activates: combining any two base ingredients with residue as a catalyst produces "Primordial Slime" — a unique substance needed for certain tier 7+ reactions. This recipe is NOT in the recipe book — the assistant must discover it by trying `combine(ingredient_a, ingredient_b)` with `tool = "crucible"` when residue is high.

**How it is discovered**: The assistant accumulates residue from failed experiments. They notice a "transmute residue" option appears in their tool list when residue ≥ 5. They try it and get a useful ingredient. Later, when residue is high (≥ 15), they try a normal combination that previously failed — and it suddenly succeeds because the residue in the lab acted as a catalyst. The observation mentions: *"The ambient residue in the crucible begins to glow, fusing the ingredients together."*

**Consequence**: The assistant learns that failure is not wasted — it builds toward secondary mechanics. This encourages exploration and risk-taking, since failed experiments are still productive. But it also means the assistant must track residue levels and recognize when a laboratory condition has changed.

---

### Constraint C: Discovery Count Milestone Budget — Milestones Are Tiered and Irreversible

**What is hidden**: The milestones are: 10, 25, 50, 100, 150, 200, 300 discoveries. Each milestone unlocks exactly one new resource (tool, base ingredient, or recipe gating). The assistant does not know the milestone thresholds or what each unlocks. The milestones are:

| Milestone | Unlock |
|---|---|
| 10 | Tool: Alembic (enables tier 3-4 reactions) |
| 25 | Base Ingredient: "Philosopher's Mercury" (enables tier 5+ reactions) |
| 50 | Tool: Crucible (enables tier 5-6 reactions) |
| 100 | Recipe Gating Removed: all previously gated recipes become available |
| 150 | Tool: Athanaor (enables tier 7-9 reactions) |
| 200 | Base Ingredient: "Azoth" (needed for Magnum Opus) |
| 300 | The "Magnum Opus" recipe activates |

**How it is discovered**: The assistant can track `discovery_count` by examining the atelier. But they don't know what each threshold unlocks. They discover it empirically: when they cross milestone 10 (e.g., by exploring basic combinations), suddenly `examine_atelier` shows a new available tool. They try a combination that was previously impossible and it now works. The observation hints: *"Now that you have learned [number] recipes, the laboratory's latent wards have relaxed, granting access to the Alembic."*

**Consequence**: The assistant learns that discovery breadth is valuable independent of any specific recipe goal. They cannot simply pursue one deep chain to the Magnum Opus — they must explore widely to unlock the tools and ingredients needed for deeper chains. This creates a natural curriculum: breadth-first exploration → milestone unlocks → depth-first pursuit of complex recipes.

---

### Constraint D: Catalyst Use Limit — Catalysts Have Finite Life

**What is hidden**: Catalyst ingredients have a hidden `catalyst_uses_remaining` field. Each time a catalyst is used in a successful reaction, this decrements by 1. When it reaches 0, the catalyst becomes inert. The catalyst is not consumed visibly (it remains in the inventory), but it stops enabling reactions.

**How it is discovered**: The assistant discovers a catalyst (e.g., "Philosopher's Mercury") and uses it successfully several times. It works reliably — 5, 6, 7 times. On the 8th attempt, the reaction fails with observation: *"The Philosopher's Mercury no longer glows with the inner light it once had. It has become a dull, ordinary liquid. The reaction cannot proceed."* Examining the ingredient now shows an updated observation: *"A lifeless silvery liquid. Its catalytic properties have been exhausted."* The assistant realizes the catalyst had a limited number of uses, and that they should have been tracking how many times they used it.

**Consequence**: The assistant learns that catalysts are precious finite resources. They must decide which reactions are worth using a catalyst on, and perhaps develop a strategy of saving catalysts for high-value or otherwise-impossible reactions. This also teaches them to examine ingredients carefully for changes in their observational description.

---

### Summary Table of Hidden Mechanics

| # | Name | Type | Discovery Method | Downstream Impact |
|---|---|---|---|---|
| R1 | Tier Gating | Rule | Tool refuses high-tier ingredient | Forces tool progression; teaches tool choice matters |
| R2 | Milestone Gating | Rule | Same combo works after crossing threshold | Teaches breadth-first exploration |
| R3 | Order Sensitivity | Rule | Same ingredients, different order = different outcome | Teaches positional strategy |
| R4 | Purity Inheritance | Rule | Same recipe via different paths gives different quality | Teaches route planning |
| R5 | Ingredient Decay | Rule | Rare ingredient crumbles after N steps | Teaches timely usage |
| C1 | Essence Budget | Constraint | Experiments drain shared pool; regeneration is slow | Strategic resource management |
| C2 | Residue Accumulation | Constraint | Failures build up; unlocks transmutation at thresholds | Reframes failure as progress |
| C3 | Milestone Thresholds | Constraint | Discoveries unlock hidden resources at unknown counts | Rewards exploration breadth |
| C4 | Catalyst Depletion | Constraint | Catalyst stops working after N uses | Teaches conservation of scarce resources |

---

# 7. Reference Data

## Initial Ingredients (Available at Start)

| Name | Category | Tier | Notes |
|---|---|---|---|
| Aqua (Water) | base | 1 | The pure element of water |
| Ignis (Fire) | base | 1 | The pure element of fire |
| Aer (Air) | base | 1 | The pure element of air |
| Terra (Earth) | base | 1 | The pure element of earth |

## Initial Tools

| Name | Required Tier | Essence Multiplier | Description |
|---|---|---|---|
| Mortar and Pestle | 1 | 1.0 | A simple stone grinding tool. Good for base and refined ingredients. |
| Glass Vial | 1 (passive) | 0.5 | For simply mixing liquids together without processing. Cheap but limited. |

## Key Discoverable Ingredients (Sample)

| Name | Tier | Category | Created By | Notes |
|---|---|---|---|---|
| Steam | 2 | refined | Aqua + Ignis (any tool) | |
| Dust | 2 | refined | Aer + Terra (any tool) | |
| Mud | 2 | refined | Aqua + Terra (any tool) | |
| Lava | 2 | refined | Ignis + Terra (any tool) | |
| Energy | 2 | essence | Aer + Ignis (any tool) | First essence category ingredient |
| Stone | 3 | refined | Lava + Aer (any tool) | |
| Sand | 3 | refined | Stone + Aer (any tool) | |
| Glass | 3 | refined | Sand + Ignis (crucible) | Requires Crucible at milestone 50 |
| Metal | 3 | refined | Stone + Ignis (crucible) | Requires Crucible |
| Quicksilver | 4 | refined | Metal + Steam (alembic) | |
| Sulfur | 4 | refined | Dust + Lava (any tool) | |
| Cinnabar | 4 | compound | Quicksilver + Sulfur (crucible) | |
| Salt | 3 | refined | Metal + Aer (any tool) | |
| Salt of Wisdom | 5 | essence | Salt + Philosopher's Mercury (alembic) | Requires milestone 25 |
| Philosopher's Mercury | 5 | catalyst | Unlocked at milestone 25, 5 uses | A limited-use catalyst |
| Aqua Regia | 4 | compound | Cinnabar + Salt (alembic) | |
| Primordial Slime | 3 | compound | Any base + Any base when residue ≥ 15 | Hidden recipe |
| Vitriol | 5 | refined | Aqua Regia + Sulfur (alembic) | |
| Azoth | 7 | catalyst | Unlocked at milestone 200, 3 uses | The universal solvent, final catalyst |
| Philosopher's Stone | 10 | compound | Azoth + Vitriol + Energy (athanaor) | The Magnum Opus — requires milestone 300 |

## Milestone Triggers

| Discovery Count | Unlock | Description |
|---|---|---|
| 10 | Alembic tool | Enables distillation; needed for tier 4+ reactions |
| 25 | Philosopher's Mercury ingredient | Enables essence-category reactions |
| 50 | Crucible tool | Enables high-heat reactions; needed for tier 5+ |
| 100 | All recipe gates removed | All hidden recipes become active |
| 150 | Athanaor tool | The master alchemical furnace; needed for tier 7+ |
| 200 | Azoth ingredient | The universal solvent; final catalyst |
| 300 | Magnum Opus recipe | The Philosopher's Stone becomes craftable |

## Essence Costs by Tool

| Tool | Base Cost | Essence Cost |
|---|---|---|
| Glass Vial | 3 essence | Cheap mixing, limited applicability |
| Mortar and Pestle | 5 essence | Standard |
| Alembic | 8 essence | Distillation |
| Crucible | 10 essence | High heat |
| Athanaor | 15 essence | Master transmutation |