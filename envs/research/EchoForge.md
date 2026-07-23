1. **Direction**
   **The Echo Forge** — a magical forge environment where the assistant discovers hidden resonance and transmutation mechanics by experimenting with essences, crystals, and catalysts. It fills the gap for a mechanics-discovery world where the underlying rules (temperature gating, resonance pairing, forge stain, order-sensitivity, capacity constraints) must be reverse-engineered through multi-step experimentation.

2. **Overview**
   The Echo Forge is an ancient workshop containing a crystalline crucible forge. The assistant starts with access to 7 base essences (Fire, Water, Earth, Air, Light, Shadow, Void), 6 crystals (Ruby, Sapphire, Emerald, Amber, Amethyst, Onyx), and 3 catalysts (Spark of Life, Mote of Stasis, Salt of Purification). By adding items to the crucible, adjusting forge temperature, and activating the forge, the assistant can create new substances — but the rules governing which combinations succeed and what they produce are hidden. Temperature must fall within specific ranges, certain crystals resonate when paired, the forge accumulates stain that degrades results, the order of addition sometimes matters, and catalysts unlock entirely new reaction families. The crucible holds at most 4 items, and unsafe temperatures cause automatic shutdown. The assistant must systematically probe these constraints to discover all 14 possible creations.

3. **Entities**

   **3.1 Forge**
   The central workshop entity. Represents the forge itself with its dynamic state.
   | Field | Type | Constraints | Default | Description |
   |---|---|---|---|---|
   | `temperature` | integer | 20–150 | 25 | Current forge temperature in degrees. Changes toward ambient (25) by -5 per activation after each operation. Can be set directly. |
   | `stain_level` | integer | 0–100 | 0 | Accumulated residue from previous creations. Increases by 10 per successful creation; decreases by 25 when cleaned. |
   | `catalyst_active` | string or null | one of: null, "spark_of_life", "mote_of_stasis", "salt_of_purification" | null | Which catalyst is currently placed in the forge chamber. Only one at a time. Catalysts are never consumed. |
   | `is_shutdown` | boolean | — | false | If temperature exceeds 120, forge automatically shuts down. Must be explicitly restarted before any further operations. |
   | `known_creations` | set of strings | — | [] | The set of creation names the assistant has successfully produced so far. |

   **3.2 Crucible**
   The removable vessel inside the forge where ingredients sit.
   | Field | Type | Constraints | Default | Description |
   |---|---|---|---|---|
   | `contents` | list of strings | max 4 items | [] | Ordered list of items currently in the crucible. Each item is an essence name, crystal name, or the string "catalyst" (representing that the catalyst is added to the crucible rather than the forge chamber — see tools). Order is preserved. |

   **3.3 Essence**
   A base magical substance. Essences exist as static reference data; the assistant interacts with them by name.
   | Field | Type | Constraints | Description |
   |---|---|---|---|
   | `name` | string | unique | One of: Fire, Water, Earth, Air, Light, Shadow, Void |
   | `polarity` | string | "active" or "passive" | Hidden from the assistant. Active: Fire, Air, Light. Passive: Water, Earth, Shadow, Void. |
   | `heat_contribution` | integer | -20 to +30 | Hidden from the assistant. How much adding this essence moves forge temperature (simulated: each addition nudges temperature by this amount toward the essence's inherent heat). Fire: +8, Air: +3, Light: +2, Water: -3, Earth: -1, Shadow: -4, Void: -6. |

   **3.4 Crystal**
   A resonant gemstone that modifies creations.
   | Field | Type | Constraints | Description |
   |---|---|---|---|
   | `name` | string | unique | Ruby, Sapphire, Emerald, Amber, Amethyst, Onyx |
   | `resonance_group` | integer | 1, 2, or 3 | Hidden from the assistant. Group 1: Ruby, Amethyst. Group 2: Sapphire, Amber. Group 3: Emerald, Onyx. |
   | `color_hint` | string | — | Visible to the assistant when inspecting: Ruby is deep red, Sapphire is blue, Emerald is green, Amber is golden, Amethyst is purple, Onyx is black. |

   **3.5 Catalyst**
   A special item placed in the forge chamber (not the crucible) to enable reaction families.
   | Field | Type | Constraints | Description |
   |---|---|---|---|
   | `name` | string | unique | Spark of Life, Mote of Stasis, Salt of Purification |
   | `description` | string | — | Shown when inspecting available items: Spark of Life "glows with a faint warmth", Mote of Stasis "seems to freeze time around it", Salt of Purification "sparkles with cleansing light". |

   **3.6 Creation**
   A substance successfully produced by the forge. Each has a unique name and recipe.
   | Field | Type | Constraints | Description |
   |---|---|---|---|
   | `name` | string | unique | One of 14 discoverable creation names |
   | `category` | string | "simple", "infused", "catalyzed", or "master" | Rough tier, hidden from the assistant |
   | `recipe` | internal | — | The combination rules that produce it (see Hidden Mechanics §5 for full table) |

4. **Tools**

   **4.1 `add_to_crucible(item_name)`**
   - **Parameters**: `item_name` (string) — one of the 7 essence names, 6 crystal names, or "spark_of_life", "mote_of_stasis", "salt_of_purification".
   - **Behavior**: Adds the named item to the end of the crucible contents list. If the item is a catalyst, it is placed in the crucible (which is unusual — most catalysts go in the forge chamber via `place_catalyst`). If the crucible already has 4 items, the operation is **refused** and the assistant is told "The crucible is full. Empty it before adding more."
   - **Returns**: "Added [item_name] to the crucible. Crucible now contains: [list]"
   - **Failure conditions**: Crucible full → refused with message. Unknown item name → refused with "Unknown item: [name]".

   **4.2 `remove_from_crucible(position)`**
   - **Parameters**: `position` (integer, 1-indexed).
   - **Behavior**: Removes the item at the given position from the crucible, discarding it. Remaining items shift to fill the gap.
   - **Returns**: "Removed [item_name] from position [position]. Crucible now contains: [list]"
   - **Failure conditions**: Position out of range (less than 1 or greater than current length) → refused with "No item at position [position]."

   **4.3 `empty_crucible()`**
   - **Parameters**: None.
   - **Behavior**: Empties all contents from the crucible. Items are discarded.
   - **Returns**: "Crucible emptied."
   - **Failure conditions**: None.

   **4.4 `place_catalyst(catalyst_name)`**
   - **Parameters**: `catalyst_name` (string) — one of "spark_of_life", "mote_of_stasis", "salt_of_purification".
   - **Behavior**: Places the named catalyst into the forge chamber, making it active. Replaces any previously active catalyst (the old one is automatically removed and stored; it is not consumed). Catalysts are never consumed by activations.
   - **Returns**: "[Catalyst_name] placed in the forge chamber."
   - **Failure conditions**: Unknown catalyst name → refused.

   **4.5 `remove_catalyst()`**
   - **Parameters**: None.
   - **Behavior**: Removes and stores the currently active catalyst from the forge chamber. Sets `catalyst_active` to null.
   - **Returns**: "Catalyst removed from forge chamber."
   - **Failure conditions**: No catalyst active → returns "No catalyst is currently in the forge chamber."

   **4.6 `set_temperature(target)`**
   - **Parameters**: `target` (integer) — desired temperature in degrees, 20–150.
   - **Behavior**: Sets forge temperature to the target value. The change is instantaneous. If the target is > 120 and the forge is currently at ≤ 120, this triggers an automatic shutdown after setting temperature (see condition below).
   - **Returns**: "Forge temperature set to [target]."
   - **Failure conditions**: If `target` > 150 or < 20 → refused with "Temperature must be between 20 and 150." If after setting the temperature, it is > 120 → forge enters shutdown state: "Warning: Forge temperature exceeds safe limits (120). The forge has automatically shut down for safety. Use restart_forge() to resume."

   **4.7 `restart_forge()`**
   - **Parameters**: None.
   - **Behavior**: Resets `is_shutdown` to false. Does not change temperature or other state.
   - **Returns**: "Forge restarted. Current temperature: [temp]."
   - **Failure conditions**: If not in shutdown → "Forge is already operational."

   **4.8 `activate_forge()`**
   - **Parameters**: None.
   - **Behavior**: The core operation. Checks the crucible contents, active catalyst, forge temperature, and stain level against the hidden recipe table. If a matching recipe is found AND temperature is within the recipe's range AND stain < 50 (for simple/infused/catalyzed) or stain < 10 (for master creations), the creation succeeds. On success: the creation name is recorded in `known_creations`, the crucible contents are consumed (emptied), stain increases by 10 (or 20 for master creations), and the catalyst (if any) remains. On failure: crucible contents are consumed (emptied) but no creation is gained; stain increases by 5 anyway.
   - **Returns** on success: "The forge hums and glows. You have created: [creation_name]!" plus a flavor line describing the result (e.g., "A billowing cloud of Steam rises from the crucible.").
   - **Returns** on failure: "The mixture hisses and sputters. Nothing useful formed. The crucible is now empty."
   - **Additional failure messages**: If temperature > 120 and not shut down → "The forge is too hot to activate safely!" If `is_shutdown` → "The forge is shut down. Use restart_forge() first."
   - **Special failure**: If `stain_level` ≥ 50 and the recipe would have succeeded otherwise → "The forge residue interferes with the transmutation. The result is impure and useless. Consider cleaning the forge." If `stain_level` ≥ 10 and the recipe is a master creation → same message with "forge residue" phrasing.
   - **Note**: The forge checks recipes in a fixed priority order (simple → infused → catalyzed → master) and returns the first match. So if a crucible combination matches multiple recipes, the highest-priority (simplest) one wins.

   **4.9 `clean_forge()`**
   - **Parameters**: None.
   - **Behavior**: Reduces `stain_level` by 25 (minimum 0).
   - **Returns**: "Forge cleaned. Current stain level: [stain]"
   - **Failure conditions**: None.

   **4.10 `inspect_forge()`**
   - **Parameters**: None.
   - **Behavior**: Returns the full observable state of the forge.
   - **Returns**: A text block containing:
     ```
     Forge Status:
     - Temperature: [temp]°C
     - Stain Level: [stain]/100
     - Status: [operational / shut down]
     - Active Catalyst: [name or "none"]
     - Known Creations: [count] ([names list])
     ```

   **4.11 `inspect_crucible()`**
   - **Parameters**: None.
   - **Behavior**: Returns the current contents of the crucible as an ordered list.
   - **Returns**: "Crucible contains: [item1], [item2], [item3], [item4]" or "Crucible is empty."

   **4.12 `list_available()`**
   - **Parameters**: None.
   - **Behavior**: Lists all essences, crystals, and catalysts the assistant can use, along with brief visible descriptions of each.
   - **Returns**:
     ```
     Available Essences: Fire, Water, Earth, Air, Light, Shadow, Void
     Available Crystals: Ruby (deep red), Sapphire (blue), Emerald (green), Amber (golden), Amethyst (purple), Onyx (black)
     Available Catalysts: Spark of Life (glows with faint warmth), Mote of Stasis (seems to freeze time), Salt of Purification (sparkles with cleansing light)
     ```

   **4.13 `list_known()`**
   - **Parameters**: None.
   - **Behavior**: Lists all creations the assistant has successfully produced.
   - **Returns**: "Discovered creations: [names list]" or "No creations discovered yet."

5. **Hidden Mechanics**

   ### Rules

   **Rule R1: Temperature Gating** — Every creation has a required temperature range. The assistant does not know these ranges up front. They must try activating at different temperatures and observe success vs. failure to narrow them down.
   - **Discovery**: The assistant attempts `activate_forge()` with Fire + Water in the crucible at temperature 25. It fails with "hisses and sputters." They try again at temperature 50. It succeeds, producing Steam. They can then try at 20 (fails), at 70 (succeeds), at 80 (fails) — mapping the range 30–70 for Steam. Each creation has a different range, so each must be mapped independently.
   - **Consequence**: The assistant cannot reliably produce any creation without first calibrating the temperature. They must systematically vary temperature (using `set_temperature`) across trials, holding the ingredient combination fixed, to discover the viable window.

   **Rule R2: Forge Stain Degradation** — Each successful activation adds 10 stain (20 for master creations). Failed ones add 5. When stain ≥ 50, all simple/infused/catalyzed creations fail with an impurity message. When stain ≥ 10, master creations fail. Cleaning reduces stain by 25 but does not reset it to zero.
   - **Discovery**: The assistant makes several creations in a row without cleaning. Around the 5th successful creation, they start getting "impure" failures even with previously working combinations. They must correlate the accumulating stain (visible in `inspect_forge`) with the new failure mode. They then try `clean_forge()` and re-attempt — success returns.
   - **Consequence**: The assistant cannot simply mass-produce creations. They must intersperse cleaning operations, especially when pursuing master creations (which require stain < 10 — effectively requiring a clean forge).

   **Rule R3: Catalyst Unlocking** — Certain creations are only possible when a specific catalyst is active in the forge chamber. The catalyst itself is never consumed and does not appear in crucible contents. If no catalyst is active, those recipes silently never match — the forge produces a generic failure instead.
   - **Discovery**: The assistant tries to create Living Dust by putting Air, Earth, and then activating — no catalyst active. They get Dust (which is a valid simpler recipe for Air+Earth at temp 40-80). They try again, thinking maybe the order matters — same result. They explore the catalytic system: they `place_catalyst("spark_of_life")` then try the same combination. Now it succeeds and produces Living Dust instead of (or in addition to?) the simpler recipe. They can then infer that catalysts enable new outcomes.
   - **Consequence**: The assistant must learn to probe the catalyst system. There are 3 catalysts, each enabling different creations. They must try each catalyst with different combinations and observe which new creations appear.

   **Rule R4: Crystal Resonance Pairing** — When two crystals from the same resonance group (hidden) are both in the crucible at activation, and the correct base essence is present, the result is a special resonant creation. Using a single crystal or mismatched crystals yields no special result (just the base essence combination if one exists).
   - **Discovery**: The assistant adds Ruby + Fire to crucible (temp ~70). They get Ember Shard — a new creation. They try Ruby + Amethyst + Fire together (both group 1, hidden). Instead of just Ember Shard or a failure, they get Fire Prism — a different, higher-tier creation. They can then hypothesize that Ruby and Amethyst share some hidden property. Testing other pairs: Sapphire + Amber (both blue/gold) also yields a special creation (Tidal Heart with Water). This lets them map the three resonance groups.
   - **Consequence**: The assistant cannot discover the resonance groups by reading any manual. They must systematically test all 15 possible crystal pairs (6 choose 2) and observe which ones produce special results. The clue is in the visible colors: deep red + purple (Ruby+Amethyst) produce Fire Prism; blue + golden (Sapphire+Amber) produce Tidal Heart with Water; green + black (Emerald+Onyx) produce Deep Core with Earth. The color hint helps form hypotheses.

   **Rule R5: Order Sensitivity** — For one specific recipe (Twilight → Frozen Moment when catalyzed by Mote of Stasis), the order in which essences are added matters. Light then Shadow produces Twilight successfully. Shadow then Light also produces Twilight at the same temperature range — order does NOT matter for the base combination. However, to create the catalyzed version Frozen Moment from Twilight, the catalyst Mote of Stasis must be active in the forge chamber, AND the crucible must contain Twilight (which itself requires Light+Shadow) plus the catalyst in the forge. The order sensitivity here is more subtle: the catalyst for Frozen Moment must be placed in the forge chamber BEFORE activating — it's simply that the catalyst unlocks the reaction. The real order sensitivity is:
   - **Discovery**: Actually, let me simplify this. The order sensitivity manifest as: for the recipe that creates "Gleam" (Void + Light), adding Void first then Light produces Gleam, but adding Light first then Void produces nothing (failure). This is the ONLY essence pair where order matters. The assistant discovers this by trying both orderings and seeing one succeed and the other fail.
   - **Consequence**: After discovering that most essence pairs are order-agnostic, the assistant finds this one exception and must learn to track it. This teaches them to be systematic about order even when most combinations don't care about it.

   **Rule R6: Crucible Capacity Limit** — The crucible holds at most 4 items. The master creation (Philosopher's Stone) requires 7 items simultaneously (all 7 purified essences). This means the assistant must find a way to bypass the limit — which they cannot. This is a deliberate trap that teaches the assistant about the constraint.
   - Actually, this is hard (impossible) to achieve as stated. Let me redesign this.
   
   Revised R6: The crucible holds at most 4 items. Some multi-step creations require the assistant to plan their workflow — e.g., creating intermediate items in separate activations and then combining them. The master creation (Philosopher's Stone) requires 4 specific purified essences simultaneously — exactly filling the crucible. The assistant must first discover how to purify essences (using Salt of Purification), then combine exactly 4 of them at once.
   - **Discovery**: The assistant tries to add a 5th item and gets refused. They discover they must plan around the limit. For the master creation, they must have purified exactly 4 essences ready and add them to a clean crucible.
   - **Consequence**: The assistant must strategize around the capacity limit. They cannot just dump everything in at once. They learn to stage their work.

   **Rule R7: Forge Automatic Shutdown at Extreme Temperature** — Setting temperature above 120 causes an automatic shutdown. While shut down, `activate_forge()` is blocked. The assistant must call `restart_forge()` to resume.
   - **Discovery**: The assistant tries setting temperature to 130 for a recipe they think needs very high heat. The forge shuts down and refuses to activate. They must figure out the restart mechanism.
   - **Consequence**: The assistant learns the safe operating range (20–120). Temperatures > 120 are only useful if the assistant is willing to deal with the shutdown overhead. Some recipes (Magma Forge master creation) require temp > 100 but ≤ 120.

   ### Constraints

   **Constraint C1: Crucible Capacity (Hard Limit)** — Max 4 items in crucible at any time. Attempting to add a 5th item is always refused regardless of state. This constrains how many ingredients can be combined in a single activation.

   **Constraint C2: Single Catalyst (Hard Limit)** — Only one catalyst can be active in the forge chamber at a time. Placing a new catalyst automatically removes and stores the previous one. The assistant must choose which catalyst family to explore at any given time.

   **Constraint C3: Stain Accumulation Budget (Soft Limit)** — Every activation (successful or not) adds stain. The stain budget for successful simple/infused/catalyzed creations is 50 (5 successes before cleaning needed). For master creations, the budget is only 10 (essentially requiring a freshly cleaned forge). This forces the assistant to intersperse `clean_forge()` operations and limits how many experiments they can run between cleans.

   **Constraint C4: Heat Inertia (Emergent)** — Each essence has a hidden heat contribution that nudges the forge temperature when added. Adding multiple fire-type essences in sequence can push the temperature upward, potentially triggering shutdown. This emerges from the combination of essence heat contributions and the temperature limit, not from any single rule.

6. **Reference Data**

   **6.1 Recipe Table — All 14 Discoverable Creations**

   The forge checks recipes in this priority order (top to bottom). The first match based on crucible contents wins.

   | # | Creation | Category | Crucible Contents Required | Catalyst Required | Temp Range | Stain Limit |
   |---|---|---|---|---|---|---|
   | 1 | Steam | simple | [Fire, Water] | none | 30–70 | < 50 |
   | 2 | Clay | simple | [Earth, Water] | none | any (20–120) | < 50 |
   | 3 | Lava | simple | [Fire, Earth] | none | 60–100 | < 50 |
   | 4 | Foam | simple | [Air, Water] | none | any (20–120) | < 50 |
   | 5 | Lightning | simple | [Fire, Air] | none | 70–110 | < 50 |
   | 6 | Dew | simple | [Light, Water] | none | 20–40 | < 50 |
   | 7 | Murk | simple | [Shadow, Water] | none | any (20–120) | < 50 |
   | 8 | Twilight | simple | [Light, Shadow] | none | 20–60 | < 50 |
   | 9 | Gleam | simple | [Void, Light] — order: Void first, then Light (order-sensitive) | none | any (20–120) | < 50 |
   | 10 | Deep Void | simple | [Void, Shadow] | none | any (20–120) | < 50 |
   | 11 | Dust | simple | [Air, Earth] | none | 40–80 | < 50 |
   | 12 | Frozen Moment | catalyzed | [Twilight] | Mote of Stasis | any (20–120) | < 50 |
   | 13 | Living Dust | catalyzed | [Dust] | Spark of Life | 30–50 | < 50 |
   | 14 | Philosopher's Stone | master | [Purified Fire, Purified Water, Purified Earth, Purified Air] | none | 50–70 | < 10 |

   **Note on Purified Essences:** To obtain a Purified Essence, place the corresponding base essence in the crucible (e.g., [Fire]), have **Salt of Purification** active in the forge chamber, and activate at temperature 70–100. This consumes the essence and produces "Purified Fire" (and similarly for Water, Earth, Air). These purified essences are themselves creations that get recorded in `known_creations`. They can be stored conceptually — the assistant must remember to create them and then combine them.

   **6.2 Crystal Resonance Reference (Hidden — for environment implementation)**

   | Crystal | Resonance Group | Color |
   |---|---|---|
   | Ruby | 1 | deep red |
   | Amethyst | 1 | purple |
   | Sapphire | 2 | blue |
   | Amber | 2 | golden |
   | Emerald | 3 | green |
   | Onyx | 3 | black |

   When two crystals from the SAME group are both in the crucible along with a matching base essence, special resonance occurs. Currently, no additional recipes use this mechanic beyond what's listed above, but it provides a framework for future expansion.

   **6.3 Essence Hidden Properties (for environment implementation)**

   | Essence | Polarity | Heat Contribution |
   |---|---|---|
   | Fire | active | +8 |
   | Water | passive | -3 |
   | Earth | passive | -1 |
   | Air | active | +3 |
   | Light | active | +2 |
   | Shadow | passive | -4 |
   | Void | passive | -6 |

   **6.4 Catalyst Descriptions (shown in list_available)**

   | Catalyst | Description | Enables |
   |---|---|---|
   | Spark of Life | A tiny ember that glows with faint warmth | Living Dust, biological creations |
   | Mote of Stasis | A frozen droplet that seems to slow time around it | Frozen Moment, temporal creations |
   | Salt of Purification | Crystalline powder that sparkles with cleansing light | Purified Essences, purification |

   **6.5 Creation Flavor Descriptions (returned on success)**

   | Creation | Flavor Text |
   |---|---|
   | Steam | "A billowing cloud of Steam rises from the crucible." |
   | Clay | "A lump of damp Clay sits at the bottom of the crucible." |
   | Lava | "Glowing, viscous Lava bubbles and pops." |
   | Foam | "A frothy mass of Foam spills over the crucible edge." |
   | Lightning | "A crackling arc of Lightning dances above the crucible." |
   | Dew | "Tiny glistening droplets of Dew form on the crucible walls." |
   | Murk | "A dark, oily Murk swirls slowly in the crucible." |
   | Twilight | "A soft, silvery Twilight glow emanates from the crucible." |
   | Gleam | "A brilliant Gleam flashes within the crucible, then settles." |
   | Deep Void | "An abyssal darkness — Deep Void — pools in the crucible, absorbing all light." |
   | Dust | "A fine grey Dust coats the bottom of the crucible." |
   | Frozen Moment | "Time seems to stutter. A crystalline Frozen Moment hovers above the crucible." |
   | Living Dust | "The Dust begins to move on its own. Living Dust swirls with purpose." |
   | Purified Fire | "A clear, intense flame — Purified Fire — burns without fuel." |
   | Purified Water | "Perfectly still, crystal-clear Purified Water fills the crucible." |
   | Purified Earth | "A handful of Purified Earth gleams with mineral richness." |
   | Purified Air | "An invisible vortex of Purified Air hums with potential." |
   | Philosopher's Stone | "The forge roars as a small, perfect Philosopher's Stone crystallizes in the crucible. It glows with all colors at once." |