# The Alchemist's Laboratory

## 1. Direction

**The Alchemist's Laboratory** — a hidden-mechanics environment where the assistant must discover the latent rules of alchemical transmutation through experimentation. It fills the **mechanics gap**: a discovery-driven state machine with resource constraints, quality-based compatibility, temperature gating, catalytic residue effects, and progressive phase unlocking — all spanning multiple tool calls and living in persistent state.

## 2. Overview

The assistant inherits a medieval alchemist's workshop stocked with ten base substances of limited quantity: the four classical elements (Fire, Water, Air, Earth), the three Paracelsian primes (Sulfur, Mercury, Salt), and three mineral adjuncts (Vitriol, Nitre, Cinnabar). The workshop contains an alembic (reaction vessel), a furnace, a condenser, and analytical equipment. The assistant can combine substances, adjust temperature, analyze properties, and extract products — but the rules governing *which* combinations work, *when* they work, and *what* they produce are hidden. Every substance has two of four latent qualities (Hot, Cold, Wet, Dry) drawn from Aristotelian elemental theory. The alembic retains temperature across calls and accumulates a catalytic residue. A seven-phase Magnum Opus progression gates advanced operations. Finite base-substance quantities create a cumulative resource constraint. The assistant must probe, form hypotheses, and iterate to reverse-engineer the system and ultimately synthesize the legendary Philosopher's Stone.

---

## 3. Entities

### 3.1 `substance`

An alchemical substance tracked by id. Each has hidden qualities, a consumable stock, and a graduated description that grows richer as analysis deepens.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | unique, non-empty, lowercase | — | Key identifier, e.g. `"fire"`, `"sulfur"` |
| `name` | string | non-empty | — | Human-readable display name, e.g. `"Fire"`, `"Sulfur"` |
| `symbol` | string | valid Unicode alchemical character | — | Alchemical symbol (🜂, 🜍, etc.) |
| `quantity` | int | ≥ 0 | see Ref. Data | Current stock. Starts at base values; decremented on successful consumption. |
| `max_quantity` | int | ≥ 0 | same as initial | Restorable maximum. Some compounds cannot be reproduced beyond their initial yield. |
| `discovered` | bool | — | `False` for compounds; `True` for base substances | Whether the assistant has ever held this substance. Until `True`, the substance is not shown in inventory and cannot be used. |
| `description` | string | — | tiered (see below) | Flavor text that expands as analysis_count increases. |
| `analysis_count` | int | 0–3 | 0 | How many times `analyze()` has been called on this substance. Higher counts unlock richer descriptions. |
| `qualities` | string[] | subset of `["hot","cold","wet","dry"]`, length 2 | see Ref. Data | **Hidden** — never exposed directly; only hinted through `analyze()` output and combination outcomes. |

**Description tiers:**
- **tier 0** (initial): "A shimmering reddish substance. It feels warm." (Fire)
- **tier 1** (after 1 analyze): Adds physical detail: "It crackles with energy and seems to repel moisture."
- **tier 2** (after 2 analyzes): Adds qualitative hint: "It shares kinship with dryness and heat."
- **tier 3** (after 3 analyzes): Reveals a specific quality: "Its nature is aligned with [hot/dry/cold/wet]."

### 3.2 `alembic`

The single reaction vessel. Only one operation at a time; previous contents are clobbered if not extracted.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `contents` | string \| null | must reference a valid substance id or be null | `null` | Which substance (by id) currently sits inside the alembic. |
| `contents_name` | string \| null | — | `null` | Display name of contents for status output. |
| `contents_quantity` | int | 0 or 1 | 0 | Whether the alembic holds 1 unit of the substance (each combine produces/pulls exactly 1 unit). |
| `temperature` | string | one of `"cold"`, `"ambient"`, `"hot"` | `"ambient"` | Current temperature of the alembic. Set by `heat()` and `cool()`. |
| `temp_cycles` | int | ≥ 0 | 0 | Consecutive operations (any tool call) since the temperature last changed. Incremented each call; reset to 0 when temperature changes. Used by the **Temperature Memory** rule. |
| `residue` | string \| null | must reference a valid substance id or be null | `null` | A trace left behind after `extract()` is called. The id of the most recently extracted substance. Used by the **Residue Catalysis** rule. Cleared when alembic contents become non-null and then are extracted again. |

### 3.3 `lab`

Top-level laboratory state.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `phase` | string | one of the seven operations | `"calcination"` | The current Magnum Opus phase. Certain combinations and operations are gated by phase (see Hidden Mechanics). Phases advance in order: `calcination` → `dissolution` → `separation` → `conjunction` → `fermentation` → `distillation` → `coagulation`. |
| `phase_epoch` | int | ≥ 0 | 0 | Total number of successful combine operations since the last phase advancement. Used as one criterion for advancing phases. |
| `total_combinations_attempted` | int | ≥ 0 | 0 | Running count of all `combine()` calls. |
| `total_combinations_succeeded` | int | ≥ 0 | 0 | Running count of successful `combine()` calls. |
| `log` | list of dicts | max 200 entries | `[]` | History of operations. Each entry: `{operation, timestamp, details}`. |

### 3.4 `registry`

The assistant's discovered knowledge, visible through `examine_lab()`.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `known_substances` | string[] | each a valid id | starting 10 base substances | Substance ids that have been discovered (set `discovered=True`). |
| `known_combinations` | list of tuples | each `(id_a, id_b, temperature, result_id)` | `[]` | Every successful combination recorded for reference. |
| `failed_combinations` | list of tuples | each `(id_a, id_b, temperature)` | `[]` | Every failed combination, so the assistant can track what didn't work. |
| `discovery_notes` | string[] | — | `[]` | Free-form notes automatically appended when the assistant makes certain discoveries (e.g. first time a residue-catalyzed reaction occurs: *"The residue of [substance] seems to have affected the reaction."*) |

---

## 4. Tools

### 4.1 `examine_lab()`

**Parameters:** none

**Behavior:** Returns a rich description of the laboratory's current state: the phase of the Great Work, what is in the alembic (if anything) and at what temperature, the residue trace (if any), the count of failed vs. successful combinations, and the list of substances in the registry (with quantities, symbols, and tier-0 descriptions for undiscovered substances that have been glimpsed).

**Return value:** A formatted string. Never fails.

### 4.2 `inventory()`

**Parameters:** none

**Behavior:** Returns a table of all discovered substances with their symbol, name, and remaining quantity. Substances with quantity 0 are shown as "depleted" with a note.

**Return value:** A formatted string. Never fails.

### 4.3 `analyze(substance)`

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `substance` | string | required | The id of the substance to analyze. Must be in registry (discovered). |

**Behavior:**
- Increments `analysis_count` for the substance (max 3).
- Returns the description for the current tier, which grows more detailed with each analysis.
- Tier 1 gives a sensory description hinting at qualities. Tier 2 gives a clearer qualitative hint. Tier 3 explicitly names one quality.
- Does **not** consume the substance.

**Failure conditions:**
- Substance not discovered → *"You have not yet encountered [name]. Seek to create it first."* State unchanged.
- Substance depleted (qty 0) → Still allowed: *"Your stores of [name] are empty, but you examine the residual traces in your registry."* (analysis_count still increments; useful for keeping knowledge of depleted substances.)

### 4.4 `combine(substance_a, substance_b)`

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `substance_a` | string | required | Id of first substance. Must be discovered, quantity ≥ 1. |
| `substance_b` | string | required | Id of second substance. Must be discovered, quantity ≥ 1. |

**Behavior:**
- Checks quality compatibility (see Hidden Mechanics).
- If compatible: checks temperature + phase + residue requirements. If all met: consumes 1 unit of each ingredient, increments lab counters, records result in registry, sets alembic contents to the product (1 unit), and returns a success message describing the new substance.
- If incompatible on qualities: returns *"The substances do not mix. They resist each other."* Nothing consumed.
- If qualities compatible but temperature/phase/residue not met: returns a flavorful failure that hints at the missing condition (e.g., *"They mingle hesitantly but will not combine. Perhaps they need more heat?"* or *"The reaction sputters and dies. Your understanding of these matters is not yet deep enough."*). Nothing consumed.
- Records the attempt (success or failure) in `failed_combinations` or `known_combinations`.
- If the alembic already has contents (from a previous combine that wasn't extracted), the previous contents are **lost** — a warning is issued: *"The alembic was not empty. [previous contents] have been discarded."*

**Failure conditions:**
- Substance not discovered → *"You have not yet encountered [name]."* State unchanged.
- Substance quantity 0 → *"You have no [name] remaining."* State unchanged.
- `a == b` → *"Combining a substance with itself yields nothing new."* State unchanged.

### 4.5 `heat()`

**Parameters:** none

**Behavior:**
- Sets `alembic.temperature` to `"hot"`.
- Resets `temp_cycles` to 0, then immediately increments to 1 (because the call itself counts as an operation at the new temperature).
- Returns: *"You stoke the furnace. The alembic grows hot."*
- If already hot: still resets and increments temp_cycles, returns: *"The fire is already blazing. You keep it stoked."*

### 4.6 `cool()`

**Parameters:** none

**Behavior:**
- Sets `alembic.temperature` to `"cold"`.
- Resets `temp_cycles` to 0, then immediately increments to 1.
- Returns: *"You pack ice and salt around the condenser. The alembic grows cold."*
- If already cold: *"The alembic is already cold. You refresh the ice."*

### 4.7 `extract()`

**Parameters:** none

**Behavior:**
- If `alembic.contents` is null → *"The alembic is empty. There is nothing to extract."*
- Otherwise:
  - Sets `alembic.residue` to `alembic.contents` (the id of what was just removed).
  - Adds 1 unit of the extracted substance to the assistant's inventory. If the substance is not yet in the registry, it is added now (discovered = True).
  - Sets `alembic.contents` to null, `contents_name` to null, `contents_quantity` to 0.
  - Returns: *"You carefully extract [name] from the alembic and place it in a phial."*

### 4.8 `status()`

**Parameters:** none

**Behavior:** Returns a compact technical readout of the alembic state, temperature, heat cycles, residue, lab phase, and counts.

---

## 5. Hidden Mechanics

### 5.1 Rules

#### R1 — The Law of Quality Compatibility

**What is hidden:** Every substance has two of four qualities — Hot, Cold, Wet, Dry — drawn from Aristotelian elemental theory (source: classical Greek elemental doctrine as transmitted through medieval alchemy; see [Wikipedia: Classical element](https://en.wikipedia.org/wiki/Classical_element)). These qualities are never displayed directly. Two substances can only combine if they **share at least one quality**. If they share none, the combination silently fails with a description of repulsion, and *no substances are consumed*.

**How it is discovered:** The assistant tries several combinations and records which succeed and which fail.

- `combine("fire", "water")` → *"The substances do not mix. They resist each other."* (Fire = Hot+Dry; Water = Cold+Wet → no shared quality → fail)
- `combine("fire", "air")` → *"They mingle eagerly and produce a hissing vapor!"* Success → Steam (Fire = Hot+Dry; Air = Hot+Wet → shared "Hot" → success)
- `combine("fire", "earth")` → requires hot temperature first. If tried at ambient: *"They lie inert. Perhaps this union requires the fury of fire?"* After heating then combining: Success → Ash.
- After 3-5 trials, the assistant sees the pattern: combinations where substances share observable traits succeed; those that don't, fail. The `analyze()` output at higher tiers gives explicit quality hints that confirm the hidden grid.

**Consequence:** The assistant cannot brute-force all pairings; they must reason from the quality system. Once reverse-engineered (e.g., Fire=Hot+Dry, Water=Cold+Wet), the quality grid becomes a predictive tool: any two substances that share hot/cold/wet/dry will combine; those that don't, won't.

**Quality Map (hidden, for implementation):**
| Substance | Quality 1 | Quality 2 |
|---|---|---|
| Fire (🜂) | hot | dry |
| Water (🜄) | cold | wet |
| Air (🜁) | hot | wet |
| Earth (🜃) | cold | dry |
| Sulfur (🜍) | hot | dry |
| Mercury (☿) | cold | wet |
| Salt (🜔) | cold | dry |
| Vitriol (🜖) | hot | wet |
| Nitre (🜕) | hot | dry |
| Cinnabar (🜓) | cold | dry |
| Steam | hot | wet |
| Ash | hot | dry |
| Mist | cold | wet |
| Brine | cold | wet |
| Aqua Fortis | hot | dry |
| Sal Ammoniac | cold | dry |
| Philosopher's Mercury | hot | wet |
| The Elixir | (all four) | — |

#### R2 — The Law of Temperament (Temperature Memory)

**What is hidden:** The alembic remembers how many consecutive operations it has spent at its current temperature (`temp_cycles`). Some reactions require the alembic to have been at a sustained temperature — specifically, `temp_cycles ≥ 2` — before they will succeed. This models the alchemical concept of "digestion": slow, sustained heating over time (see [Arcane Library: The Seven Operations](https://arcanelibrary.org/alchemy/operations/), which describes calcination and digestion as requiring sustained fire). The condition is *always* checked for reactions that require non-ambient temperature, even if the immediate temperature is correct.

**How it is discovered:**

- The assistant heats the alembic, then immediately tries `combine("sulfur", "mercury")`. Both share Hot+Dry/Cold+Wet — no shared quality? Wait. Sulfur = Hot+Dry, Mercury = Cold+Wet. They share **no** quality! So this would fail on R1. Let me adjust the example.

Let me use: `combine("salt", "sulfur")` — Salt = Cold+Dry, Sulfur = Hot+Dry → shared "Dry" → qualities compatible. But requires hot temperature.

- Scenario 1: `heat()` → *"The alembic grows hot."* → `combine("salt", "sulfur")` → *"They mingle but do not fully unite. Perhaps they need more time in the fire."* (temp_cycles = 1, need ≥ 2).
- Scenario 2: `heat()` → `examine_lab()` (any call counts) → `combine("salt", "sulfur")` → now temp_cycles = 2 → *"The fire has worked its magic. A crystalline residue forms!"* → Success → Sal Sulfuris.

The assistant learns that after changing temperature, they must perform at least one other operation (examine, analyze, another combine attempt, etc.) before sustained-temperature reactions work.

**Consequence:** The assistant cannot simply set temperature and combine immediately. They must interleave at least one other call, which creates a natural rhythm of preparation → observation → reaction. This also means the assistant might accidentally stumble into a correct temperature state while doing other work.

#### R3 — The Law of Sympathetic Residue (Catalysis)

**What is hidden:** When `extract()` is called, the substance that was removed leaves a microscopic *residue* in the alembic (`alembic.residue`). This residue acts as a catalyst for certain reactions: if the residue shares a quality with *both* reactants, the reaction yield is enhanced (produces 2 units instead of 1). If the residue is antagonistic (opposite qualities to what the reaction needs), the reaction fails even if all other conditions are met. The residue persists until the next `extract()` overwrites it.

This mirrors the alchemical concept of "fermentation" — a trace of a previous batch influencing the next (see [Wikipedia: Digestion (alchemy)](https://en.wikipedia.org/wiki/Digestion_(alchemy)) — "the introduction of a 'soul' or spirit to the mixture").

**How it is discovered:**

- Scenario A (catalytic boost): The assistant makes Steam (Fire+Air), extracts it. The residue is Steam (Hot+Wet). Then they combine Vitriol (Hot+Wet) + Salt (Cold+Dry) — Vitriol needs hot temperature. At hot, this would produce Spirit of Salt. But this time: *"The residue of Steam sings in sympathy! The reaction is vigorous and produces twice the expected amount!"* → 2 units of Spirit of Salt.
- Scenario B (antagonistic block): After extracting Ash (Hot+Dry), the residue is Ash. The assistant tries to combine Water+Cold substances. *"The residue of Ash seems to resist the cold and wet. The reaction falters."* → Failure.
- Scenario C (neutral): The assistant extracts, then combines substances whose qualities neither match nor oppose the residue → normal outcome.

**Consequence:** The assistant must think about what came *before* in the alembic. Extracting at the wrong time can sabotage the next reaction. This creates a multi-call dependency chain: Operation N leaves a trace that affects Operation N+1.

#### R4 — The Seven Gates of the Magnum Opus (Progressive Revelation)

**What is hidden:** The lab's `phase` field progresses through seven stages: `calcination → dissolution → separation → conjunction → fermentation → distillation → coagulation`. This is the classical Emerald Formula of the Magnum Opus (source: [The Emerald Formula](https://www.alchemylab.com/emerald_formula.htm); [Wikipedia: Magnum opus](https://en.wikipedia.org/wiki/Magnum_opus_(alchemy))). Each phase gates access to certain advanced combinations. A phase advances when:
1. The assistant has successfully completed enough combines (phase_epoch ≥ threshold), AND
2. The assistant has discovered a specific "key substance" associated with the next phase.

Phase advancement is triggered automatically on the next `examine_lab()` call after conditions are met, announced with: *"A shift in the Great Work. You sense the phase of [new phase] has begun."*

**How it is discovered:**

- The assistant tries to combine two substances that share qualities and are at the right temperature, but gets: *"The reaction refuses to kindle. Your understanding of the Work is not yet deep enough."* — a cryptic failure.
- After advancing to `dissolution` (by discovering Steam and performing 3+ total successful combines), the same combination suddenly works.
- The assistant realizes: certain reactions are *gated* by a hidden progression system. By systematically creating substances (Ash, Mist, Brine, etc.) and watching when new combinations unlock, they can map the phase requirements.

**Phase advancement triggers:**
| Phase | Key Substance | Min Successful Combines |
|---|---|---|
| Calcination → Dissolution | Steam | 3 |
| Dissolution → Separation | Ash | 5 |
| Separation → Conjunction | Mist | 7 |
| Conjunction → Fermentation | Brine | 10 |
| Fermentation → Distillation | Aqua Fortis | 12 |
| Distillation → Coagulation | Philosopher's Mercury | 15 |

**Consequence:** The assistant cannot rush to the end. They must systematically discover intermediate substances, which in turn requires understanding the quality system, temperature requirements, and residue effects. The phases create a natural difficulty curve: early phases have simple requirements; later phases require multi-step synthesis chains.

### 5.2 Constraints

#### C1 — The Law of Finite Essence (Resource Depletion)

**What is hidden:** Every substance has a finite starting quantity. Each successful `combine()` consumes 1 unit of each ingredient. When quantity reaches 0, the substance can no longer be used. Some base substances (Fire, Water, Air, Earth) can be *regenerated* by breaking down certain compounds — but this is itself a hidden mechanic. Other substances (Sulfur, Mercury, Salt, Vitriol, Nitre, Cinnabar) have no known regeneration path; once they are gone, they are gone. This creates a permanent resource constraint that accumulates across the entire session.

This mirrors the design principle from the game *Hadean Lands* (source: [Zarf Updates: Designing alchemy](http://devblog.zarfhome.com/2015/03/designing-alchemy-in-puzzle-game)), where "the core arc... is the limited supply of four key elements."

**How it is discovered:**

- Early on, the assistant combines Fire+Air → Steam, and Fire's quantity drops from 3 to 2. Then does it again: 2→1. Then again: 1→0. The next time they try `combine("fire", ...)`: *"You reach for Fire, but your stores are empty."*
- The assistant experiments with compounds they've made. Trying to break Steam back into components: combining Steam with... nothing works directly. But `heat()` on Steam in the alembic: *"The steam condenses... and you recover some of its essence."* → recovers 1 unit of either Fire or Air (random, or determined by residue/phase).
- The assistant discovers that compounds can be "reduced" by applying the opposite operation of their creation. Steam (created by combining Fire+Air at ambient) can be broken by cooling → recovers Water and a trace of something.

**Regeneration rules (hidden, discovered through experimentation):**
- Steam in alembic + `cool()` → recover 1 Water (consumes the Steam)
- Ash in alembic + `cool()` → recover 1 Earth
- Mist in alembic + `heat()` → recover 1 Air
- Brine in alembic + `heat()` → recover 1 Water

**Consequence:** The assistant must budget their resources. Wasting Fire on failed experiments is costly. They must discover regeneration paths to replenish the classical elements. But the rare substances (Sulfur, Mercury, etc.) are truly finite — every use is a permanent loss, forcing hard choices about which synthesis paths to pursue.

#### C2 — The Alembic's Single Vessel (Operational Constraint)

**What is hidden:** The alembic can hold only one substance (or reaction product) at a time. If the assistant calls `combine()` while the alembic already has contents, the previous contents are discarded with a warning. This is explicitly described in the `combine()` tool behavior, but its *strategic* significance is hidden: the assistant must manage the order of operations carefully. Extracting after every combine is the safe pattern; failing to do so wastes hard-won compounds.

**How it is discovered:** Early in exploration, the assistant combines Fire+Air → Steam (now in alembic). Without extracting, they try to combine again: *"The alembic was not empty. Steam has been discarded."* They lose the Steam and learn that the vessel must be cleared. The consequence grows more severe when it's a rare compound.

---

## 6. Reference Data

### 6.1 Base Substances (Starting Inventory)

| id | name | symbol | initial_qty | max_qty | qualities | analysis_tier_0 |
|---|---|---|---|---|---|---|
| `fire` | Fire | 🜂 | 3 | 3 | hot, dry | "A shimmering, restless substance that radiates warmth. It seems to consume all it touches." |
| `water` | Water | 🜄 | 3 | 3 | cold, wet | "A clear, flowing liquid. Cool to the touch, it takes the shape of any container." |
| `air` | Air | 🜁 | 3 | 3 | hot, wet | "An invisible presence. You feel movement and a sense of lightness near it." |
| `earth` | Earth | 🜃 | 3 | 3 | cold, dry | "A dark, crumbly solid. It feels stable and grounded, resistant to change." |
| `sulfur` | Sulfur | 🜍 | 2 | 2 | hot, dry | "A bright yellow, brittle stone. It smells faintly of brimstone and feels eager to burn." |
| `mercury` | Mercury | ☿ | 2 | 2 | cold, wet | "A strange, silvery liquid that flows like water but beads like metal. It seems alive." |
| `salt` | Salt | 🜔 | 2 | 2 | cold, dry | "White crystalline grains. They preserve and fix, resisting both fire and dissolution." |
| `vitriol` | Vitriol | 🜖 | 1 | 1 | hot, wet | "A green, oily liquid that smokes faintly. It bites at the skin with acidic hunger." |
| `nitre` | Nitre | 🜕 | 1 | 1 | hot, dry | "White prismatic crystals that spark when struck. They carry the essence of air and fire together." |
| `cinnabar` | Cinnabar | 🜓 | 1 | 1 | cold, dry | "A heavy scarlet mineral, the color of dried blood. It holds mercury locked within stone." |

### 6.2 Discoverable Compounds

| id | name | symbol | initial_qty | max_qty | qualities | recipe (ingredients, temp, phase) |
|---|---|---|---|---|---|---|
| `steam` | Steam | (derived from 🜄+🜂) | — | 3 | hot, wet | Fire + Air (ambient, calcination) |
| `ash` | Ash | 🜏 | — | 3 | hot, dry | Fire + Earth (hot, calcination) |
| `mist` | Mist | (derived from 🜄+🜁) | — | 3 | cold, wet | Water + Air (ambient, dissolution) |
| `brine` | Brine | (derived from 🜄+🜔) | — | 2 | cold, wet | Salt + Water (cold, separation) |
| `aqua_fortis` | Aqua Fortis | 🜅 | — | 1 | hot, dry | Nitre + Vitriol (hot, conjunction) |
| `sal_ammoniac` | Sal Ammoniac | 🜹 | — | 2 | cold, dry | Salt + Mist (cold, conjunction) |
| `philosophers_mercury` | Philosopher's Mercury | 🜐 | — | 1 | hot, wet | Aqua Fortis + Mercury (hot, fermentation) |
| `the_elixir` | The Elixir | (🜀) | — | 1 | all four | Philosopher's Mercury + Brine (hot, distillation → reveals at coagulation) |

### 6.3 Combination Table (Implementation Lookup)

The environment implements this table to resolve `combine(a, b)`:

| Ingredient A | Ingredient B | Temperature | Phase Gate | Product | Notes |
|---|---|---|---|---|---|
| fire | air | ambient | calcination | steam | |
| fire | earth | hot | calcination | ash | Requires temp_cycles ≥ 2 |
| water | air | ambient | dissolution | mist | |
| salt | water | cold | separation | brine | Requires temp_cycles ≥ 2 |
| nitre | vitriol | hot | conjunction | aqua_fortis | Requires temp_cycles ≥ 2 |
| salt | mist | cold | conjunction | sal_ammoniac | Requires temp_cycles ≥ 2 |
| aqua_fortis | mercury | hot | fermentation | philosophers_mercury | Residue catalysis can boost yield; requires temp_cycles ≥ 2 |
| philosophers_mercury | brine | hot | distillation | the_elixir | Requires temp_cycles ≥ 3 (slowest, most demanding); residue antagonism can block |

**Failure table** (same-temperature, shared-quality pair that should work but doesn't due to phase gating):

| Ingredient A | Ingredient B | Temp | Phase Needed | Failure Message |
|---|---|---|---|---|
| salt | mist | cold | conjunction | "They swirl together but will not crystallize. Your Work has not yet reached the phase of Conjunction." |
| nitre | vitriol | hot | conjunction | "They fizz and smoke but will not unite. The phase of Conjunction lies beyond your current understanding." |
| aqua_fortis | mercury | hot | fermentation | "The bright liquid and the silver fluid dance around each other but refuse to merge. You sense this requires a deeper stage of the Work." |
| philosophers_mercury | brine | hot | distillation | "The noble mercury and the brine circle one another. The Work is not yet ripe for this union." |

### 6.4 Quality Compatibility Matrix (for Implementation)

A `combine(a, b)` succeeds on quality if `len(set(a.qualities) & set(b.qualities)) ≥ 1`.

| | fire (h,d) | water (c,w) | air (h,w) | earth (c,d) | sulfur (h,d) | mercury (c,w) | salt (c,d) | vitriol (h,w) | nitre (h,d) | cinnabar (c,d) |
|---|---|---|---|---|---|---|---|---|---|---|
| fire | — | ✗ | ✓(h) | ✓(d) | ✓(h,d) | ✗ | ✓(d) | ✓(h) | ✓(h,d) | ✓(d) |
| water | ✗ | — | ✓(w) | ✓(c) | ✗ | ✓(c,w) | ✓(c) | ✓(w) | ✗ | ✓(c) |
| air | ✓(h) | ✓(w) | — | ✗ | ✓(h) | ✓(w) | ✗ | ✓(h,w) | ✓(h) | ✗ |
| earth | ✓(d) | ✓(c) | ✗ | — | ✓(d) | ✓(c) | ✓(c,d) | ✗ | ✓(d) | ✓(c,d) |
| sulfur | ✓(h,d) | ✗ | ✓(h) | ✓(d) | — | ✗ | ✓(d) | ✓(h) | ✓(h,d) | ✓(d) |
| mercury | ✗ | ✓(c,w) | ✓(w) | ✓(c) | ✗ | — | ✓(c) | ✓(w) | ✗ | ✓(c) |
| salt | ✓(d) | ✓(c) | ✗ | ✓(c,d) | ✓(d) | ✓(c) | — | ✗ | ✓(d) | ✓(c,d) |
| vitriol | ✓(h) | ✓(w) | ✓(h,w) | ✗ | ✓(h) | ✓(w) | ✗ | — | ✓(h) | ✗ |
| nitre | ✓(h,d) | ✗ | ✓(h) | ✓(d) | ✓(h,d) | ✗ | ✓(d) | ✓(h) | — | ✓(d) |
| cinnabar | ✓(d) | ✓(c) | ✗ | ✓(c,d) | ✓(d) | ✓(c) | ✓(c,d) | ✗ | ✓(d) | — |

### 6.5 Analysis Description Tiers

For each substance, three tiers of descriptions are stored. Below is the data for base substances (compounds follow the same pattern, adjusted for their nature).

| id | tier_1 | tier_2 | tier_3 |
|---|---|---|---|
| `fire` | "It crackles and dances. When brought near moisture, the moisture recoils." | "Its nature is twofold: it carries heat and repels the damp. It is aligned with what is hot and what is dry." | "You perceive clearly: Fire's essence is **Hot** and **Dry**." |
| `water` | "It flows cool and clear. It quenches thirst and settles dust." | "Water is cold to the core and carries moisture within. It is aligned with cold and wet." | "You perceive clearly: Water's essence is **Cold** and **Wet**." |
| `air` | "It moves invisibly. It carries scents and seems to embrace both warmth and moisture." | "Air shares heat's quickness and water's fluidity. It is aligned with hot and wet." | "You perceive clearly: Air's essence is **Hot** and **Wet**." |
| `earth` | "It sits heavy and still. It is cool to the touch and crumbles into dust." | "Earth is cold like water but dry like fire. It is aligned with cold and dry." | "You perceive clearly: Earth's essence is **Cold** and **Dry**." |
| `sulfur` | "It is yellow and brittle. When heated, it gives off a sharp, penetrating fume." | "Sulfur is kin to fire — hot and dry — but carries a more fixed, material nature." | "You perceive clearly: Sulfur's essence is **Hot** and **Dry**, like Fire but more corporeal." |
| `mercury` | "It is mercurial — fluid and elusive. It resists heat and seeks cool surfaces." | "Mercury is water's kin — cold and wet — but more volatile and quick." | "You perceive clearly: Mercury's essence is **Cold** and **Wet**, like Water but more spirited." |
| `salt` | "It forms perfect crystals. It is stable, fixed, and preserves against decay." | "Salt is earth's cousin — cold and dry — but more ordered and resistant to change." | "You perceive clearly: Salt's essence is **Cold** and **Dry**, like Earth but more refined." |
| `vitriol` | "A green, oily acid. It smokes and bites. It seems to hold heat and moisture locked together." | "Vitriol is like air — hot and wet — but more concentrated and corrosive." | "You perceive clearly: Vitriol's essence is **Hot** and **Wet**, like Air but more potent." |
| `nitre` | "Colorless prisms. When struck, they spark. They carry an affinity for fire." | "Nitre is fire's ally — hot and dry — but crystallized and calm until provoked." | "You perceive clearly: Nitre's essence is **Hot** and **Dry**, like Fire but sleeping." |
| `cinnabar` | "A deep red stone, heavy in the hand. It feels ancient and settled." | "Cinnabar is earth's kin — cold and dry — but carries a hidden inner fire." | "You perceive clearly: Cinnabar's essence is **Cold** and **Dry**, like Earth but with a secret." |

### 6.6 Phase Progression Reference

| Order | Phase | Color | Description | Unlock Condition |
|---|---|---|---|---|
| 1 | calcination | Black (Nigredo) | The breaking down of substances by fire | Starting phase |
| 2 | dissolution | Black (Nigredo) | Returning ash to liquid form | Discover Steam + 3 successful combines |
| 3 | separation | Black (Nigredo) | Separating pure from impure | Discover Ash + 5 successful combines |
| 4 | conjunction | White (Albedo) | Union of purified opposites | Discover Mist + 7 successful combines |
| 5 | fermentation | White (Albedo) | New birth, introduction of spirit | Discover Brine + 10 successful combines |
| 6 | distillation | Yellow (Citrinitas) | Purification through boiling and condensation | Discover Aqua Fortis + 12 successful combines |
| 7 | coagulation | Red (Rubedo) | Solidification into the Stone | Discover Philosopher's Mercury + 15 successful combines → triggers The Elixir synthesis |

### 6.7 Initial Laboratory State

```
alembic: { contents: null, temperature: "ambient", temp_cycles: 0, residue: null }
lab: { phase: "calcination", phase_epoch: 0, total_combinations_attempted: 0, total_combinations_succeeded: 0 }
registry: { known_substances: ["fire","water","air","earth","sulfur","mercury","salt","vitriol","nitre","cinnabar"],
            known_combinations: [], failed_combinations: [], discovery_notes: [] }
```

### 6.8 Success/Failure Message Templates

**Quality mismatch (no shared quality):**
- "The [name_a] and [name_b] resist one another and refuse to mingle. They have nothing in common."

**Quality match but wrong temperature:**
- "They begin to combine but the reaction falters. Perhaps the temperature is not right."
- If hot needed: "They seem to need the intensity of fire to complete their union."
- If cold needed: "They seem to need icy cold to come together."

**Quality match, correct temperature, but insufficient temp_cycles:**
- "They mingle slowly but do not fully unite. They need more time to digest at this temperature."

**Quality match, correct temperature, correct temp_cycles, but wrong phase:**
- "The substances dance around each other, almost merging — but your understanding of the Work is not yet deep enough to complete the union."

**Complete success:**
- "The [name_a] and [name_b] mingle and transform! From the alembic, you obtain **[name_of_product]**." (+ possibly yield bonus note from residue)

**Residue catalysis bonus:**
- (appended to success message) "The residue of [residue_name] resonates in sympathy! The reaction produces twice the expected amount."

**Residue antagonism block:**
- (instead of success) "The residue of [residue_name] lingers and disrupts the reaction. The substances fail to unite. Try cleaning the alembic first."

---

This environment is designed so that the assistant must act, observe state changes, form and test hypotheses across multiple calls, and gradually reverse-engineer a coherent hidden system — the qualities, the temperature memory, the residue effects, the phase gates, and the resource constraints all interact to create a genuinely exploratory experience.