1. **Direction**
The Alchemical Atelier — a hidden-rule discovery environment where an apprentice must uncover the latent qualities, operation-chaining rules, and resource constraints of a historical alchemy lab through trial-and-error experimentation. This fills the "rule-discovery puzzle with interlocking systems" mechanic gap.

2. **Overview**
The environment is a medieval alchemical workshop. The apprentice (the assistant) starts with a small set of base substances (the four classical elements, the tria prima, and a few planetary metals) and access to five apparatus (crucible, alembic, athanor, mortar, sublimation flask). Each operation transforms a substance's state and consumes a shared Aether resource. Hidden from view are every substance's elemental qualities (hot/cold/dry/wet on a 1–10 scale), a purity value, and a "work stage" that the atelier itself progresses through as operations accumulate. The assistant must infer these hidden properties by observing how substances behave under different operations and which combinations produce which new compounds. The ultimate undiscovered goal is to advance through the four stages of the Great Work (Nigredo → Albedo → Citrinitas → Rubedo) by performing the correct sequence of operations on the right substances, culminating in the creation of the Philosopher's Stone.

3. **Entities**

**Atelier**
- *purpose*: The workshop itself — tracks global state and history.
- `aether` (int, default=50, min=0, max=100) — The ambient magical energy that powers each operation. Depletes with use; the environment describes visible "fading glow" of the athanor when low, but the exact amount is hidden.
- `work_stage` (string, default="nigredo", enum: "nigredo", "albedo", "citrinitas", "rubedo") — The hidden progression stage. The environment describes ambient color shifts: "a black pall hangs over the room" (nigredo), "the walls have taken on a pale, silvery sheen" (albedo), "a golden warmth suffuses the air" (citrinitas), "deep crimson flares at the edges of your vision" (rubedo). The stage advances automatically when enough operations in the correct quality-space have been performed.
- `operation_count` (dict, default={"calcination":0, "distillation":0, "digestion":0, "sublimation":0, "trituration":0, "dissolution":0, "coagulation":0, "separation":0, "conjunction":0, "fermentation":0}) — Tracks how many times each operation has been performed. Hidden. Used to compute Aether cost escalation and work_stage advancement.
- `last_operation_type` (string or null, default=null) — The operation type used on the most recent successful operation. Hidden. Used for the repetition penalty.
- `consecutive_same_operation` (int, default=0) — How many times the same operation type has been used in a row. Hidden. Each increment beyond 1 adds +3 to the Aether cost for that operation type.
- `day_phase` (int, default=1, range=1–7) — Simulated "planetary day" (1=Saturn, 2=Jupiter, 3=Mars, 4=Sun, 5=Venus, 6=Mercury, 7=Moon). Hidden. Affects operation outcomes for metals by ±15% effectiveness.
- `journal_entries` (list of strings) — Each newly discovered recipe or compound is recorded here. The environment returns this on EXAMINE atelier.

**Substance**
- *purpose*: A material available in the atelier. Can be a base substance or a compound discovered through operations.
- `id` (string, unique) — Internal identifier (e.g. "fire_element", "lead", "salt").
- `name` (string) — Display name (e.g. "Fire 🜂", "Lead ♄", "Salt 🜔").
- `category` (string, enum: "element", "tria_prima", "planetary_metal", "compound", "intermediate", "product") — Visible category.
- `quantity` (int, default=1, min=0) — How many units the apprentice has. Base substances are infinite (quantity=-1). Compounds are finite and consumed on use.
- `state` (string, default="solid", enum: "solid", "powder", "liquid", "vapor", "ash", "fixed") — The physical state. Changes through operations. Visible on EXAMINE.
- `purity` (float, default=1.0 for base substances, range 0.0–1.0) — **Hidden**. How pure the substance is. Operations can raise or lower this. Purity below 0.3 causes side-reactions and unpredictable results.
- `qualities` (dict: {"hot": int 1–10, "cold": int 1–10, "dry": int 1–10, "wet": int 1–10}) — **Hidden**. The four elemental qualities (based on Aristotelian physics — every substance has all four, but two are primary and two are secondary). These determine compatibility in Conjunction and Fermentation operations. Derived from historical tables (e.g., Fire: hot=9, dry=7, cold=1, wet=1; Lead: cold=7, dry=6, hot=2, wet=2).
- `planetary_correspondence` (string or null) — **Hidden** for the apprentice. For planetary metals, the associated celestial body. Used in the day_phase effectiveness modifier.
- `is_catalyst` (bool, default=False) — **Hidden**. If true, this substance is not consumed in operations but amplifies effects. Salt and Mercury (tria prima) are catalysts for certain operations.
- `discovered` (bool, default=False for compounds, True for base substances) — Whether the apprentice has identified this substance. Undiscovered compounds have names like "Unknown Grey Powder #3".

**Apparatus**
- *purpose*: Equipment used to perform operations.
- `id` (string) — Internal identifier.
- `name` (string) — e.g., "Crucible", "Alembic", "Athanor", "Mortar and Pestle", "Sublimation Flask".
- `description` (string) — Flavor text visible on EXAMINE.
- `contents` (list of substance IDs or null) — What substance is currently loaded in the apparatus.
- `temperature` (string, default="ambient", enum: "ambient", "warm", "hot", "fierce", "cool") — Visible. Set by PREPARE. Determines which operations can be performed here.
- `state` (string, default="ready", enum: "ready", "busy", "ruined") — Whether the apparatus is available.

**Journal**
- *purpose*: Record of discovered recipes, compounds, and observations.
- `entries` (list of strings) — Auto-populated when a new substance is discovered or a recipe is successfully executed.
- `recipe_hints` (list) — If a combination fails, the Journal may record "the mixture bubbled strangely but produced nothing" — hints that don't reveal the full rule.

4. **Tools**

**1. `examine(target)`**
- *parameters*:
  - `target` (string) — One of: "atelier", a substance name, an apparatus name, "journal"
- *behavior*: Returns a detailed description of the target.
  - For **atelier**: describes the ambient lighting/color (hinting at work_stage), the overall Aether level in vague terms ("the air feels charged" / "the glow is dimming" / "the athanor's flame sputters"), lists available apparatus and their states, lists available substances with their categories and visible states.
  - For **substance**: shows name, category, state, quantity. Does NOT reveal qualities, purity, or planetary correspondence.
  - For **apparatus**: shows name, description, current temperature, contents (if any), and state.
  - For **journal**: lists all discovered recipes and compounds.
- *return*: A text string with the description.
- *failure conditions*: If the target does not exist, returns "You see nothing by that name."

**2. `prepare(apparatus, setting)`**
- *parameters*:
  - `apparatus` (string) — Which apparatus to prepare.
  - `setting` (string) — What to set. For crucible/athanor: "cool", "warm", "hot", "fierce". For alembic: "slow_fire", "brisk_fire". For mortar: "dry", "wet". For sublimation flask: "gentle", "strong".
- *behavior*: Changes the apparatus temperature/setting. Consumes 0 Aether.
- *return*: "You set the [apparatus] to [setting]."
- *failure conditions*: If setting is invalid for that apparatus, returns "The [apparatus] cannot be set to that." If apparatus is busy or ruined, returns "The [apparatus] is not ready."

**3. `load(apparatus, substance)`**
- *parameters*:
  - `apparatus` (string) — Which apparatus to load.
  - `substance` (string) — Which substance to load into it.
- *behavior*: Loads the substance into the apparatus. If the apparatus already has contents, this fails — the apprentice must `unload` first. Reduces substance quantity by 1 if finite.
- *return*: "You place the [substance] into the [apparatus]."
- *failure conditions*: If substance quantity is 0, returns "You have no [substance] left." If apparatus already has contents, returns "The [apparatus] already holds [contents]. Unload it first."

**4. `unload(apparatus)`**
- *parameters*:
  - `apparatus` (string) — Which apparatus to unload.
- *behavior*: Removes contents from the apparatus and returns them to the apprentice's available substances (if space remains). If the substance transformed (e.g., from solid to ash), returns the new form.
- *return*: "You remove [substance_mass] from the [apparatus]."
- *failure conditions*: If the apparatus is empty, returns "The [apparatus] holds nothing."

**5. `operate(operation, apparatus)`**
- *parameters*:
  - `operation` (string) — One of: "calcine", "distill", "digest", "sublimate", "triturate", "dissolve", "coagulate", "separate", "conjoin", "ferment"
  - `apparatus` (string) — Which apparatus to use. Must be the correct type for the operation (see table below).
- *behavior*: Performs the alchemical operation on the loaded substance. Consumes Aether. Transforms the substance. The exact result depends on hidden qualities, purity, apparatus temperature, day phase, and work_stage. On success, a new substance or state-change is produced and recorded in the journal.
- *return*: A flavored description of what happened and the result. Examples:
  - Successful state change: "The lead in the crucible blackens and crumbles to a fine dark ash. You have produced Lead Calx."
  - Successful conjunction: "The Salt and Sulphur merge in the crucible, forming a single grey-white mass. You have produced the compound Salt of Sulphur."
  - Failed due to incompatibility: "The substances hiss and refuse to merge. The mixture separates back into its components."
  - Failed due to low purity: "A foul green smoke billows from the crucible. What remains is an impure mess. The lead calx is now tainted."
- *failure conditions*:
  - If no substance is loaded: "The [apparatus] is empty. Load a substance first."
  - If the operation cannot be done on this apparatus: "You cannot [operation] in a [apparatus]."
  - If Aether is insufficient: "The athanor's flame gutters. There is not enough Aether in the atelier to perform this operation. The Aether is depleted."

**Operation-Apparatus Mapping:**
| Operation | Correct Apparatus | Default Aether Cost | State Change |
|---|---|---|---|
| calcine | crucible | 8 | solid → ash (or powder if cooler) |
| distill | alembic | 7 | liquid → 2 components (volatile + fixed) |
| digest | athanor | 5 | no state change; matures/ages substance |
| sublimate | sublimation flask | 9 | solid → vapor → purified solid |
| triturate | mortar | 3 | solid → powder |
| dissolve | crucible (with liquid medium) | 4 | solid/powder/ash → liquid solution |
| coagulate | athanor (cool setting) | 6 | liquid → solid (crystallizes) |
| separate | alembic | 6 | separates mixed contents into components |
| conjoin | crucible | 10 | two loaded substances → one compound |
| ferment | athanor (warm, slow) | 7 | substance putrefies then transforms |

Note: conjoin requires TWO substances loaded. The assistant must `load` substance A, then `load` substance B on top. The environment description changes to note both are present.

**Aether Cost Formula (hidden from assistant):**
```
base_cost = operation_base_cost
if consecutive_same_operation > 1:
    base_cost += 3 * (consecutive_same_operation - 1)
if work_stage == "albedo": base_cost = max(1, base_cost - 1)
elif work_stage == "citrinitas": base_cost = max(1, base_cost - 2)
elif work_stage == "rubedo": base_cost = max(1, base_cost - 3)
if planetary_correspondence of loaded substance matches day_phase:
    base_cost = max(1, base_cost - 1)  # hidden bonus
if substance.purity < 0.3: base_cost += 3  # hidden penalty
```

**6. `combine(substance_a, substance_b, apparatus)`**
- *parameters*:
  - `substance_a` (string) — First substance.
  - `substance_b` (string) — Second substance.
  - `apparatus` (string) — Which apparatus to use. Defaults to "mortar" if not specified.
- *behavior*: A shortcut for `load` A → `load` B → `operate` "conjoin" on the apparatus. Consumes the combined Aether cost. If the two substances have a valid recipe (determined by hidden quality compatibility), produces a new compound. If not, returns failure and both substances are returned (purity may drop).
- *return*: Text description of success or failure.
- *failure conditions*: Same as conjoin failure. Additionally, if substances have opposing qualities (hot vs cold difference > 6, or dry vs wet difference > 6), "The substances violently repel each other. Some is lost." — purity of both drops by 0.1.

**7. `inspect(substance)`**
- *parameters*:
  - `substance` (string) — The substance to inspect more closely.
- *behavior*: Performs a deeper analysis. Reveals the substance's qualities as vague descriptors rather than numbers: e.g., "It feels warm to the touch and crumbles easily" (hot + dry). Also reveals purity as a quality band: "pristine" (0.9+), "pure" (0.7-0.9), "slightly tainted" (0.5-0.7), "impure" (0.3-0.5), "corrupted" (<0.3). Consumes 1 Aether.
- *return*: Text description with qualitative hints.
- *failure conditions*: If substance does not exist, returns "You have no such substance."

5. **Hidden Mechanics**

### Rule 1: Elemental Qualities Determine Compatibility (Conjunction & Fermentation)

**What is hidden**: Every substance has four numeric qualities (hot, cold, dry, wet) that sum to ~20, with two primary (the dominant pair) and two secondary. When `conjoin` is performed on two substances, the success depends on whether their quality profiles are "complementary" — one's primary qualities should complement the other's. Specifically: for a successful Conjunction, the primary active quality of substance A (hot or cold, whichever is higher) should oppose the primary active quality of substance B, and the primary passive quality (dry or wet) should also oppose. This mirrors the Aristotelian principle that "opposites attract" in transmutation (source: Aristotle's Meteorology, Book IV).

**How it is discovered**: The assistant performs `inspect` on two substances and gets vague quality hints (e.g., "The Salt feels cold and dry, with a hint of moisture"). Then attempts `combine(salt, sulphur, crucible)`. If incompatible, the environment returns: "The substances hiss and refuse to merge. The Salt's cold dampness seems to recoil from the Sulphur's heat." The assistant sees a pattern in the language — the description names the conflicting qualities. After several trials, the assistant can map which quality pairs work.

**Consequence**: Without understanding qualities, the assistant wastes Aether on failed conjunctions and may accidentally lower purity. Understanding qualities lets them predict which pairings will work, enabling efficient discovery of all 12+ compounds and eventually the sequence needed for the Great Work.

**Reference data behind this**: 
- Fire (🜂): hot=9, dry=7, cold=1, wet=1
- Air (🜁): hot=7, wet=8, cold=2, dry=1
- Water (🜄): cold=8, wet=7, hot=1, dry=2
- Earth (🜃): cold=7, dry=8, hot=1, wet=2
- Salt (🜔): cold=6, dry=6, hot=3, wet=3 (balanced, catalyst)
- Sulphur (🜍): hot=8, dry=6, cold=2, wet=2
- Mercury (☿): wet=8, cold=4, hot=4, dry=2 (volatile)
- Lead (♄): cold=7, dry=6, hot=2, wet=3
- Tin (♃): hot=5, wet=6, cold=3, dry=4
- Iron (♂): hot=7, dry=7, cold=2, wet=2
- Copper (♀): wet=6, hot=5, cold=4, dry=3
- Silver (☽): cold=5, wet=7, hot=3, dry=3
- Gold (☉): hot=5, dry=5, cold=4, wet=4 (perfect balance)

### Rule 2: Operation Chaining — Substances Must Be in the Right State

**What is hidden**: Many transmutations require a specific sequence of operations that change the substance's state. For example, to transform Lead into Gold (the classic chrysopoeia), the correct chain is: CALCINE lead (solid→ash) → DISSOLVE the ash (ash→solution with water element) → COAGULATE the solution (solution→fixed solid) → CONJOIN with Mercury. If any step is skipped or done out of order, the result is either nothing or an undesired intermediate. This is based on the historical "twelve gates" of George Ripley (source: George Ripley's *Compound of Alchymy*, 1471).

**How it is discovered**: The assistant tries to `conjoin` lead with mercury directly. The environment returns: "The lead remains inert. It has not been prepared — it is still in its base form and resists transmutation." The assistant then tries `calcine(lead, crucible)` and gets lead calx. Then `dissolve(lead_calx, crucible)` with water element and gets a solution. Then `coagulate(lead_solution, athanor)` and gets a fixed salt. Then `conjoin(fixed_salt, mercury, crucible)` — this time it works and produces Tin. The assistant realizes the state chain matters.

**Consequence**: The assistant must build up a map of valid operation chains for each substance. Each operation changes the state, and only certain states are receptive to certain next operations. This creates a tree of possibilities where dead ends waste Aether and reduce purity. The full Philosopher's Stone chain is the longest and most specific.

**Valid state transitions (hidden from assistant, defines the rule engine):**
- solid → (calcine) → ash → (dissolve + water) → liquid_solution → (coagulate, cool) → fixed_solid
- solid → (triturate) → powder → (dissolve + water) → liquid_solution
- solid → (sublimate) → vapor → (coagulate, cool) → purified_solid
- liquid → (distill) → vapor + fixed_residue
- ash → (dissolve + water element) → liquid_solution
- solid + solid → (conjoin) → compound_solid (if qualities compatible)
- any → (ferment, athanor warm) → putrefied → (distill) → essence

### Rule 3: Aether Escalation and Recovery — The Same Operation Repeatedly Costs More

**What is hidden**: Each time the same operation type is used twice in a row, the Aether cost increases by +3 for each additional repetition. The cost resets when a *different* operation type is used. There is also a hidden recovery mechanism: every 3rd operation of any type restores 2 Aether (representing the atelier breathing/recovering). Aether also visibly depletes at different rates depending on the work_stage.

**How it is discovered**: The assistant performs `calcine` twice in a row on the same substance. The first time costs 8 Aether. The second time, the environment says: "The crucible's fire dims as you repeat the same working — the Aether in the room does not respond as readily. This operation costs more." If the assistant examines the atelier, they see "the glow has faded considerably." The assistant tries a different operation (`triturate`), and the next `calcine` is back to normal cost. By tracking their own Aether consumption against the visible descriptions, the assistant infers the repetition penalty.

**Consequence**: This forces the assistant to vary their operations, interleaving different types. A naive approach of "keep calcining until it works" becomes increasingly expensive and may trap them with insufficient Aether to complete a chain. Strategic operation sequencing is essential.

**Aether recovery (hidden):** 
- Every 3rd operation restores 2 Aether (with a message: "A gentle warmth spreads through the atelier as the ambient Aether replenishes slightly.")
- If atelier.aether < 10 and work_stage is not rubedo, the next operation restores 1 Aether before consuming it (hidden cushion).

### Rule 4: The Great Work Progression — Hidden Stages That Unlock Operations

**What is hidden**: The atelier itself progresses through four hidden stages (Nigredo → Albedo → Citrinitas → Rubedo) based on the total number and *type diversity* of operations performed. Stage advancement is NOT triggered by any single operation but by accumulating a threshold of "work points" across diverse operation types. Each operation type contributes points toward stage advancement based on its hidden elemental resonance. The stage gates what operations are most effective and what compounds can be created.

**How it is discovered**: The assistant notices that after performing about 8-10 operations of at least 3 different types, the ambient description of the atelier changes (examine atelier): "The walls seem darker now, as if a shadow is bleeding from the stone." This is the transition to Nigredo (stage 1, which is the default — already active). After around 20 total operations with 5+ different types, the description shifts: "A pale silver light begins to permeate the workshop, pushing back the shadows." — transition to Albedo. At this point, previously impossible operations start working: "You attempt to conjoin purified substances and succeed where before they would have failed." The assistant realizes that the atelier's ambient state is not just flavor but a mechanical gate.

**Advancement thresholds (hidden):**
- Nigredo → Albedo: 15 total operations with at least 4 different operation types used
- Albedo → Citrinitas: 30 total operations with at least 6 different operation types used
- Citrinitas → Rubedo: 50 total operations with at least 8 different operation types used, AND at least one successful Philosopher's Stone precursor created

**What each stage unlocks (hidden):**
- Nigredo: Basic operations work; Conjunction only works with base substances
- Albedo: Distillation produces purer separations; Conjunction can now combine intermediates; Aether costs drop by 1
- Citrinitas: Fermentation becomes viable (produces Essences); Conjunction can create complex compounds; Aether costs drop by 2
- Rubedo: The Philosopher's Stone can be created; Sublimation produces ultra-pure substances; Aether costs drop by 3

**Consequence**: The assistant cannot create high-tier compounds (like the Stone) until they have advanced the atelier through sufficient diverse work. This prevents short-circuiting and rewards broad experimentation. An assistant who only calcines everything will never advance past Nigredo.

**Reference data**: Based on the historical Magnum Opus four-stage progression (Nigredo = blackening/putrefaction, Albedo = whitening/purification, Citrinitas = yellowing/illumination, Rubedo = reddening/perfection) as described in Zosimus of Panopolis and later codified in the alchemical tradition (source: Wikipedia, "Magnum opus (alchemy)").

### Rule 5: Purity Degradation and Side-Reactions

**What is hidden**: Every substance has a hidden purity value (0.0–1.0). Using the WRONG operation on a substance (e.g., calcining something that should be dissolved, or applying fierce heat to a wet-cold substance) reduces its purity by 0.1–0.3. Using the correct operation can raise purity slightly (0.05 per correct operation). When purity falls below 0.3, all operations involving that substance have a 40% chance of producing a random "side-reaction" — a different compound than expected, or a useless "tarry mess" that consumes the materials. Purity can be restored by `sublimate` (raises purity by 0.2) or `distill` (raises purity by 0.15).

**How it is discovered**: The assistant uses `calcine` on Water (a cold/wet liquid — completely wrong, since calcination is for solids). The environment returns: "The water hisses violently and most of it evaporates into a foul steam. What little remains is tainted." The assistant `inspect`s the residue and learns it is "corrupted." Later, the assistant tries to use this tainted water in a Conjunction and gets: "The mixture bubbles erratically and produces a green sludge instead of the expected compound." The assistant realizes that failed operations contaminate substances and contaminated substances produce unreliable results.

**Consequence**: The assistant must carefully choose the right operation for the substance's state. Mistakes compound (literally). If the assistant ruins a rare substance (e.g., one of only 2 units of Mercury), they may need to discover an alternate path or be blocked. Sublimation and Distillation become important purification tools.

6. **Reference Data**

### Base Substances (Starting Inventory)

| ID | Name | Category | State | Hot | Cold | Dry | Wet | Purity |
|---|---|---|---|---|---|---|---|---|
| fire_element | Fire 🜂 | element | vapor | 9 | 1 | 7 | 1 | 1.0 |
| earth_element | Earth 🜃 | element | solid | 1 | 7 | 8 | 2 | 1.0 |
| air_element | Air 🜁 | element | vapor | 7 | 2 | 1 | 8 | 1.0 |
| water_element | Water 🜄 | element | liquid | 1 | 8 | 2 | 7 | 1.0 |
| salt | Salt 🜔 | tria_prima | solid | 3 | 6 | 6 | 3 | 1.0 |
| sulphur | Sulphur 🜍 | tria_prima | solid | 8 | 2 | 6 | 2 | 1.0 |
| mercury | Mercury ☿ | tria_prima | liquid | 4 | 4 | 2 | 8 | 1.0 |
| lead | Lead ♄ | planetary_metal | solid | 2 | 7 | 6 | 3 | 1.0 |
| tin | Tin ♃ | planetary_metal | solid | 5 | 3 | 4 | 6 | 1.0 |
| iron | Iron ♂ | planetary_metal | solid | 7 | 2 | 7 | 2 | 1.0 |
| copper | Copper ♀ | planetary_metal | solid | 5 | 4 | 3 | 6 | 1.0 |
| silver | Silver ☽ | planetary_metal | solid | 3 | 5 | 3 | 7 | 1.0 |
| gold | Gold ☉ | planetary_metal | solid | 5 | 4 | 5 | 4 | 1.0 |

### Key Discoverable Compounds (Partial Recipe Table)

| Compound Name | Recipe (Substance A + B) | Operation | State |
|---|---|---|---|
| Calx of Lead | lead → calcine | calcine | ash |
| Calx of Tin | tin → calcine | calcine | ash |
| Calx of Iron | iron → calcine | calcine | ash |
| Salt of Sulphur | salt + sulphur | conjoin | solid |
| Mercury Sublimate | mercury → sublimate | sublimate | solid |
| Oil of Sulphur | sulphur → distill (with air) | distill | liquid |
| Aqua Vitae | salt + water → distill | distill | liquid |
| Vitriol | iron + sulphur → digest | digest | liquid |
| Essence of Lead | lead_calx → dissolve + water | dissolve | liquid |
| Fixed Salt of Lead | essence_of_lead → coagulate | coagulate | solid |
| Cinnabar | mercury + sulphur → conjoin | conjoin | solid |
| Philosopher's Stone Precursor | fixed_salt_of_lead + mercury_sublimate → conjoin (only in Citrinitas) | conjoin | solid |
| Philosopher's Stone | precursor + gold → conjoin (only in Rubedo) | conjoin | fixed |

### Day-Phase to Planetary Correspondence (Hidden)

| Day Number | Phase Name | Corresponding Metal |
|---|---|---|
| 1 | Saturn's Day | Lead ♄ |
| 2 | Jupiter's Day | Tin ♃ |
| 3 | Mars' Day | Iron ♂ |
| 4 | Sun's Day | Gold ☉ |
| 5 | Venus' Day | Copper ♀ |
| 6 | Mercury's Day | Mercury ☿ |
| 7 | Moon's Day | Silver ☽ |

### Planetary Effectiveness Modifier (Hidden)

When `operate` is called on a planetary metal whose correspondence matches the day_phase:
- Aether cost: -1
- Purity effect: +0.05 bonus
- Success rate for Conjunction involving this metal: +15%
The environment gives no direct numeric feedback, but the description changes subtly: "The [metal] gleams with an inner light as you work — as if the stars themselves smile upon this labor."

### Quality Compatibility for Conjunction (Hidden Rule)

Two substances can be successfully conjoined if:
```
abs(hot_A - cold_B) >= 4 AND abs(cold_A - hot_B) >= 4
OR
abs(dry_A - wet_B) >= 4 AND abs(wet_A - dry_B) >= 4
```
This means the opposing qualities need to be at least 4 apart (one substance's primary quality should oppose the other's). If this condition is met, the conjunction succeeds and produces the recipe's compound. If not met, the substances separate back (no consumption) but purity drops by 0.05.

If *both* conditions are strongly met (differences >= 6), the conjunction produces a bonus: +0.1 purity on the resulting compound.