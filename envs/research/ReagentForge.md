## 1. Direction

**ReagentForge** — a chemistry laboratory synthesis discovery environment where the agent must discover a hidden reaction network by systematically mixing substances, controlling temperature, using catalysts, and managing contamination, in order to synthesize a target compound (Copper(II) Sulfate). This fills the "hidden reaction network" mechanics gap: no existing environment requires assembling a multi-step synthesis pathway through trial-and-error discovery of which substances react under which conditions.

## 2. Overview

The agent operates a chemistry workbench with a single reaction vessel, a rack of 7 starting reagents with limited quantities, and a set of lab equipment (burner, chiller, catalyst rack, ventilation hood). The core activity is mixing two or more reagents in the vessel, optionally adjusting temperature or adding a catalyst, and observing what happens. Each successful mix consumes reactants and produces products, which are added to the agent's inventory. The agent must discover the hidden reaction graph — which combinations react, at what temperature, and whether a catalyst is required — and navigate a multi-step synthesis pathway to produce the target compound, Copper(II) Sulfate (CuSO₄). Hidden mechanics include temperature gating (some reactions only work hot or very hot), catalyst requirement (one key reaction needs copper metal present as a catalyst), yield degradation from vessel contamination (accumulates across calls and consumes a limited cleaning budget), and safety hazards (toxic gas and explosion risks that accumulate against a lab safety score).

## 3. Entities

### LabState
- **purpose**: Global singleton representing the entire lab's state.
- **fields**:
  - `is_active` (boolean, default true) — true while the episode runs; set false by `declare_complete` or safety failure or call limit.
  - `total_calls` (integer, default 0, max 250) — count of all tool calls.
  - `target_compound` (string, "copper_sulfate") — the substance the agent must synthesize and submit.
  - `safety_score` (integer, default 100, min 0, max 100) — starts at 100. Reduced by hazardous events (toxic release, explosion). If it reaches 0, the lab is automatically shut down (is_active=false, episode lost).
  - `ventilation_active` (boolean, default false) — whether the fume hood is on. Must be on before reactions that produce toxic gases, or safety_score drops.
  - `cleaning_solution` (integer, default 5, min 0) — units of cleaning solution remaining to clean the vessel.
  - `known_substances` (list[string]) — substances the agent has successfully synthesized at least once. Starts with only the 7 starting reagents. Expanded when mix() produces a new substance.
  - `safety_incidents` (list[string]) — log of safety events (e.g., "Toxic gas release detected!"). Visible via `inspect_lab`.

### Vessel
- **purpose**: The single reaction container where all mixing occurs. Its state persists between calls.
- **fields**:
  - `contents` (dict[string, float]) — maps substance_id to quantity (units) currently in the vessel.
  - `temperature` (string, default "room_temp") — one of: "cryogenic", "cold", "room_temp", "warm", "hot", "very_hot". Changed by `apply_heat` and `apply_cool`.
  - `contamination_level` (float, default 0.0, max 1.0) — accumulates by 0.1 after each successful mix that produces a new substance, and by 0.05 after any mix. Reduced to 0.0 by `clean_vessel` (consumes 1 cleaning_solution). Directly reduces yield of subsequent reactions (yield_multiplier = 1.0 - contamination_level).
  - `catalyst_present` (list[string]) — substance_id of any catalyst currently in the vessel. Catalysts are not consumed in reactions. Persists until removed.
  - `last_mix_result` (string, default "Vessel is empty.") — human-readable description of the most recent mix outcome (what was produced, yield, any safety events).

### Substance
- **purpose**: A chemical substance the agent can hold in inventory or place in the vessel.
- **fields**:
  - `substance_id` (string) — unique ID, e.g., "copper", "sulfur", "copper_sulfide".
  - `name` (string) — display name, e.g., "Copper metal".
  - `formula` (string) — chemical formula, e.g., "Cu", "S", "CuS".
  - `state` (string) — one of: "solid", "liquid", "gas", "aqueous".
  - `is_elemental` (boolean) — true if this is a starting elemental reagent.
  - `is_hazardous` (boolean) — true if this substance is toxic, corrosive, or explosive when produced.
  - `hazard_type` (string or null) — one of: "toxic_gas", "explosive", "corrosive", null.
  - `quantity` (float) — current quantity in inventory (units).
  - `max_quantity` (float) — starting quantity. For unlimited substances (O₂, H₂O), this is a sentinel value.

### Equipment
- **purpose**: Lab equipment that can be applied to the vessel to change conditions.
- **fields**:
  - `equipment_id` (string) — unique ID: "burner", "chiller", "catalyst_rack", "ventilation_hood".
  - `name` (string) — display name.
  - `available` (boolean, default true) — false if damaged by a safety incident. Can be repaired only via `repair_equipment` (costs 2 cleaning_solution).

### Reaction (hidden — never exposed to the agent)
- **purpose**: Internal lookup data defining each possible reaction.
- **fields**:
  - `reactants` (dict[string, float]) — substance_id → quantity required.
  - `products` (dict[string, float]) — substance_id → quantity produced (before yield multiplier).
  - `required_temperature` (string) — "room_temp", "hot", or "very_hot". The vessel must be at this temp for the reaction to proceed.
  - `catalyst_required` (string or null) — substance_id of required catalyst, or null.
  - `hazard` (string or null) — null, "toxic_gas", or "explosive". If set, safety consequences apply.
  - `yield_base` (float, 0.0-1.0) — base yield before contamination penalty. Default 0.9.

## 4. Tools

### mix
- **parameters**: `substance_a` (string, required), `substance_b` (string, required), `quantity_a` (float, default 1.0), `quantity_b` (float, default 1.0).
- **behavior**: Transfers the specified quantities of substance_a and substance_b from inventory into the vessel, then checks if the combination of all substances currently in the vessel (including any remaining from previous mixes and any catalyst) matches a known Reaction at the vessel's current temperature. If a match is found: products are created in the vessel at `yield_base * (1.0 - contamination_level)` rate; reactants are consumed from the vessel (not from inventory — they were already transferred); if the reaction has a hazard, safety consequences trigger; the contamination_level increases by 0.05 (or 0.1 if a new substance is produced for the first time). If no match is found: the substances remain in the vessel, unmixed, and the result message says "No visible reaction occurs." If either substance is not in inventory with sufficient quantity, the call is refused with a message.
- **return**: A dict with `result` (description of what happened — "Reaction produced X units of [product].", "No visible reaction occurs.", or a safety warning), `vessel_contents` (current contents), `contamination_level`, and `safety_score`.
- **failure conditions**:
  - Insufficient quantity of substance_a or substance_b in inventory → message: "Not enough [substance] in inventory." No state change.
  - Vessel already contains substances that would make the combined contents explode (reaction has "explosive" hazard and the agent didn't take precautions) → message: "VIOLENT EXPLOSION! The vessel contents are destroyed. Safety score drops by 40 points." Vessel contents set to empty. Equipment may be damaged (50% chance per equipment piece). Safety_score reduced by 40.
  - Reaction produces toxic gas AND ventilation_active is false → message: "TOXIC GAS RELEASED! Safety score drops by 20 points." Safety_score reduced by 20. Substance still produced.

### apply_heat
- **parameters**: `level` (string, default "hot") — one of: "warm", "hot", "very_hot".
- **behavior**: Sets the vessel temperature to the specified level. If the burner equipment is damaged, returns a warning and doesn't change temperature. Heating consumes no resources (lab has unlimited gas). If vessel contains explosive mixtures (e.g., H₂ + O₂ at "hot" or above), triggers explosion immediately.
- **return**: "Vessel temperature is now [level]." or "Burner is damaged and cannot be used."
- **failure conditions**: Burner damaged → message: "Burner is damaged. Use repair_equipment first." No state change.

### apply_cool
- **parameters**: `level` (string, default "cold") — one of: "cold", "cryogenic".
- **behavior**: Sets the vessel temperature to the specified level. If chiller equipment is damaged, returns a warning.
- **return**: "Vessel temperature is now [level]." or "Chiller is damaged and cannot be used."

### add_catalyst
- **parameters**: `substance_id` (string, required), `quantity` (float, default 1.0).
- **behavior**: Transfers the specified quantity of substance from inventory into the vessel marked as a catalyst. Catalysts are NOT consumed by reactions and persist in the vessel across mixes. Adding the same catalyst again increases its quantity (which doesn't affect reaction rate beyond "present"). Catalysts can be removed by cleaning the vessel. If the substance is not in inventory, returns a refusal.
- **return**: "[substance] added as catalyst. It will not be consumed during reactions."
- **failure conditions**: Insufficient quantity in inventory → message: "Not enough [substance] in inventory."

### clean_vessel
- **parameters**: none.
- **behavior**: Consumes 1 unit of cleaning_solution. Sets vessel contamination_level to 0. Removes all contents (including catalysts) from the vessel. Resets temperature to room_temp. If cleaning_solution is 0, returns a refusal.
- **return**: "Vessel cleaned. Contamination reset to 0. All contents and catalysts removed."
- **failure conditions**: cleaning_solution <= 0 → message: "No cleaning solution remaining. Cannot clean vessel."

### empty_vessel
- **parameters**: none.
- **behavior**: Removes all contents from the vessel and transfers them back to inventory (at their current quantities, including any unmixed reagents). Does NOT reset contamination_level or temperature. Does NOT remove catalysts. Useful for recovering reagents from a failed mix.
- **return**: "Vessel emptied. Contents returned to inventory."

### activate_ventilation
- **parameters**: none.
- **behavior**: Sets ventilation_active to true. Once activated, stays active for the rest of the episode. Prevents safety_score loss from toxic_gas hazards.
- **return**: "Fume hood activated. Toxic gas hazards will be contained."

### inspect_vessel
- **parameters**: none.
- **behavior**: Returns full vessel state: contents with quantities, temperature, contamination_level, catalyst_present, last_mix_result. No side effects.
- **return**: Dict with all vessel fields.

### inspect_inventory
- **parameters**: none.
- **behavior**: Returns a list of all substances in inventory with their quantities, formulas, and states.
- **return**: List of substance dicts.

### inspect_lab
- **parameters**: none.
- **behavior**: Returns global lab state: safety_score, ventilation_active, cleaning_solution remaining, known_substances (list), equipment status (available/damaged), and safety_incidents log. Does NOT reveal the reaction network or hidden mechanics.
- **return**: Dict with lab state fields.

### examine_substance
- **parameters**: `substance_id` (string, required).
- **behavior**: Returns detailed information about a substance: name, formula, state, hazardous flags (if the agent has discovered them through a prior incident or by having synthesized it). For substances the agent has not yet synthesized, only basic info (name, formula, state) is shown.
- **return**: Dict with substance info.
- **failure conditions**: substance_id not in known_substances → message: "Unknown substance."

### declare_complete
- **parameters**: `substance_id` (string, required).
- **behavior**: Checks if the specified substance is in inventory with quantity >= 1.0 AND if it is the target_compound ("copper_sulfate"). If yes, sets is_active=false and returns success. If no, returns a message explaining what's missing.
- **return**: Success message or "Not yet — you need at least 1 unit of [target] in your inventory."

### repair_equipment
- **parameters**: `equipment_id` (string, required).
- **behavior**: Repairs damaged equipment. Consumes 2 cleaning_solution. Sets equipment.available to true.
- **return**: "[equipment] repaired."
- **failure conditions**: cleaning_solution < 2 → message: "Not enough cleaning solution. Need 2 units." Equipment not damaged → message: "[equipment] is not damaged."

## 5. Hidden Mechanics

### Rule 1 — The Reaction Network (state-gated discovery)

**What is hidden**: The agent does not know which combinations of substances react, what they produce, or in what ratios. There are 12 discoverable reactions. Each substance can participate in multiple reactions, and the full network is a directed graph the agent must map through trial and error.

**How it is discovered**: The agent calls `mix(substance_a, substance_b)` and observes the result message. If the combination matches a known reaction at the current temperature, the message says "Reaction produced X units of [product]." The product is added to the vessel and also added to `known_substances`. If no reaction matches, the message says "No visible reaction occurs" and the substances simply accumulate in the vessel. The agent can then try the same combination at a different temperature, or add a catalyst, or try each substance with every other substance systematically. The agent builds the graph by recording which pairs (or sets) reacted and what they produced.

**Example scenario**: The agent has copper (Cu) and sulfur (S). They call `mix("copper", "sulfur")` at room_temp → "No visible reaction occurs." They call `apply_heat("hot")` then `mix("copper", "sulfur")` → "Reaction produced 1.8 units of copper_sulfide." They now know Cu + S + heat → CuS. Later, they try CuS + O₂ at room_temp → nothing. At very_hot → "Reaction produced 1.6 units of copper_oxide and 1.6 units of sulfur_dioxide." They now know CuS + O₂ + very_hot → CuO + SO₂. Through this iterative probing, they map the network.

**Consequence**: The agent cannot reach the target (CuSO₄) without discovering the correct multi-step pathway. The shortest path requires 4 sequential discoveries: (1) Cu + S → CuS, (2) CuS + O₂ → CuO + SO₂, (3) SO₂ → H₂SO₄ (via catalytic oxidation), (4) CuO + H₂SO₄ → CuSO₄. Missing any one blocks the entire synthesis. The agent must also manage their limited reagent budgets — each failed mix wastes reagents that cannot be recovered for that quantity.

### Rule 2 — Temperature Gating (state-gated behavior)

**What is hidden**: Each reaction has a minimum temperature requirement that the agent must discover. Three temperature thresholds exist: room_temp (default), hot (requires `apply_heat("hot")`), and very_hot (requires `apply_heat("very_hot")`). Using the wrong temperature either prevents the reaction entirely or produces nothing (silent failure).

**How it is discovered**: The agent mixes reagents at room_temp → no reaction. They try again after heating → reaction occurs. Through systematic testing at each temperature, they learn which reactions need heat. Some reactions (e.g., Cu + O₂ → CuO) only work at very_hot, not at hot, requiring finer discrimination.

**Example scenario**: The agent heats the vessel to "hot" and mixes CuS + O₂ → "No visible reaction." They then heat to "very_hot" and try again → reaction produces CuO + SO₂. The agent infers a higher temperature threshold. Testing other reactions at "hot" vs "very_hot" reveals that some (like Cu + S) need only "hot" while others need "very_hot."

**Consequence**: The agent must track which temperature each discovered reaction requires. They must also sequence temperature changes across multiple calls: heating takes one call, mixing takes another. If they heat to very_hot but the reaction only needs hot, they may trigger unwanted side reactions (e.g., H₂ + O₂ explosion at hot/very_hot). Temperature persists until changed, so a reaction at very_hot leaves the vessel at very_hot for the next mix unless the agent actively cools it.

### Rule 3 — Catalyst Requirement (state-gated behavior)

**What is hidden**: The key reaction that converts SO₂ into H₂SO₄ (Reaction R7: 2SO₂ + O₂ + H₂O + hot → 2H₂SO₄) requires copper metal (Cu) as a catalyst. Without Cu present in the vessel, the reaction does not proceed at any temperature. The catalyst is not consumed — once placed, it stays until the vessel is cleaned. The agent must discover that Cu enables this reaction.

**How it is discovered**: The agent has SO₂, O₂, and H₂O in the vessel at "hot" and calls mix (or just adds the last missing reagent) → "No visible reaction occurs." They try different temperatures → still nothing. They try adding Cu to the vessel via `add_catalyst("copper")` then repeat the mix → "Reaction produced 1.6 units of sulfuric_acid." The Cu is still present (quantity unchanged). The agent now knows that Cu catalyzes this reaction. Observing that the copper quantity did not decrease confirms it acts as a catalyst.

**Example scenario**: The agent synthesizes SO₂ via R2 and wants to make H₂SO₄. They put SO₂ + O₂ + H₂O in the vessel at hot → no reaction. They try very_hot → still nothing. They check `inspect_vessel` and see the contents. They try adding Cu from inventory (which they have plenty of) as a catalyst → now the reaction works. Checking Cu quantity shows it didn't decrease.

**Consequence**: The agent must recognize that Cu has a special role beyond being a reactant. Without discovering this catalytic effect, the agent cannot produce H₂SO₄, and therefore cannot complete the synthesis of CuSO₄ (since R6 requires H₂SO₄ + CuO → CuSO₄). The catalyst persists across mixes, so once placed, the agent can run multiple batches of H₂SO₄ production without re-adding Cu — but cleaning the vessel (to reset contamination) will remove it, requiring re-addition.

### Constraint 4 — Contamination Accumulation (shared budget)

**What is hidden**: Each successful mix increases the vessel's contamination_level by 0.05 (or 0.1 for first-time discoveries). This level directly reduces the yield of all subsequent reactions by a multiplier of (1.0 - contamination_level). The contamination persists across mixes and can only be removed by `clean_vessel`, which consumes 1 unit of cleaning_solution (starting budget: 5 units). Cleaning also removes all vessel contents and catalysts, forcing the agent to restart from scratch.

**How it is discovered**: The agent runs the same reaction twice. First time: yield is ~90% (base 0.9 * contamination multiplier ~1.0 = 0.9). Second time without cleaning: contamination_level is now ~0.1, so yield is 0.9 * 0.9 = 81%. Third time: contamination ~0.2, yield 0.9 * 0.8 = 72%. The agent notices decreasing output from the same inputs and infers that the vessel is accumulating residue. Calling `inspect_vessel` reveals the contamination_level, confirming the hypothesis. The agent then tries `clean_vessel` and sees contamination reset to 0, but also notices 1 cleaning_solution was consumed.

**Example scenario**: The agent needs to produce 3 units of CuO for the next steps. They run R2 (CuS + O₂ → CuO): first batch yields 1.8 units (90% of 2). They add more CuS and repeat without cleaning: yield is 1.6 units (80% of 2). They inspect_vessel and see contamination at 0.15. They clean the vessel (consuming 1 cleaning_solution, losing all contents including any catalyst and current products), then redo the reaction: yield is back to 1.8. They now understand the trade-off between cleaning (costs limited resource, resets vessel) and accepting reduced yields.

**Consequence**: The agent must strategically decide when to clean. Cleaning too often wastes the limited cleaning_solution (5 units for the entire episode). Cleaning too rarely causes yield to degrade, potentially wasting reagents (getting only 50% yield from precious reagents). The optimal strategy: clean before performing low-yield or reagent-expensive reactions, and batch sequences of cheap reactions without cleaning. Since cleaning removes catalysts and contents, it resets progress on multi-step syntheses in the vessel — the agent may need to clean between stages of the synthesis pathway.

### Constraint 5 — Safety Hazards (shared budget)

**What is hidden**: Two reactions have safety hazards that accumulate against the lab's safety_score (starting at 100):
- R2 (2CuS + 3O₂ → 2CuO + 2SO₂) produces toxic SO₂ gas. If ventilation is not active, each run reduces safety_score by 20.
- R9 (2H₂ + O₂ → 2H₂O) is explosive at hot/very_hot. Each attempted mix triggers an explosion that reduces safety_score by 40 and destroys all vessel contents (regardless of what else is in there). Equipment may be damaged (50% chance per equipment).

When safety_score reaches 0, the lab is automatically shut down and the episode ends in failure.

**How it is discovered**: The agent runs R2 without activating ventilation → the result message includes "WARNING: Toxic gas detected! Safety procedures engaged. Safety score reduced by 20." They inspect_lab and see safety_incidents logged and safety_score decreased. They can then try `activate_ventilation()` and re-run R2 → no safety penalty. Separately, the agent runs R9 for the first time (mixing H₂ + O₂ at hot) → the result message is "VIOLENT EXPLOSION! Vessel contents destroyed. Safety score reduced by 40." They now know this combination is explosive and must be avoided or handled with extreme care.

**Example scenario**: The agent needs SO₂ to make H₂SO₄. They run R2: CuS + O₂ at very_hot → get CuO and SO₂, but safety_score drops to 80. They read the warning about toxic gas. They `activate_ventilation()` then run R2 again → no penalty. Later, they try mixing H₂ + O₂ at hot (perhaps trying to make H₂O) → explosion! Safety drops to 40, all vessel contents destroyed, burner is damaged. They now must `repair_equipment("burner")` costing 2 cleaning_solution, and be more careful with hydrogen.

**Consequence**: The agent must learn to activate ventilation before any reaction that produces toxic gas, and must avoid mixing H₂ with O₂ under heat. If they ignore these hazards, safety_score erodes until the episode fails. Equipment damage from explosions further constrains the agent by requiring repairs that consume the same precious cleaning_solution used for contamination control. This creates a trade-off: spend cleaning_solution on repairs vs. on contamination control.

## 6. Reference Data

### Substance Catalog

| substance_id | name | formula | state | is_elemental | is_hazardous | hazard_type | max_quantity | unlimited? |
|---|---|---|---|---|---|---|---|---|
| copper | Copper metal | Cu | solid | true | false | null | 5.0 | no |
| sulfur | Sulfur powder | S | solid | true | false | null | 5.0 | no |
| oxygen | Oxygen gas | O₂ | gas | true | false | null | — | yes |
| water | Water | H₂O | liquid | false | false | null | — | yes |
| hydrochloric_acid | Hydrochloric Acid | HCl | aqueous | false | true | corrosive | 8.0 | no |
| sodium_hydroxide | Sodium Hydroxide | NaOH | solid | false | true | corrosive | 5.0 | no |
| hydrogen | Hydrogen gas | H₂ | gas | true | false | null | 5.0 | no |
| copper_sulfide | Copper(II) Sulfide | CuS | solid | false | false | null | — | no |
| copper_oxide | Copper(II) Oxide | CuO | solid | false | false | null | — | no |
| copper_chloride | Copper(II) Chloride | CuCl₂ | solid | false | false | null | — | no |
| copper_hydroxide | Copper(II) Hydroxide | Cu(OH)₂ | solid | false | false | null | — | no |
| copper_sulfate | Copper(II) Sulfate | CuSO₄ | solid | false | false | null | — | no |
| sulfur_dioxide | Sulfur Dioxide | SO₂ | gas | false | true | toxic_gas | — | no |
| sulfuric_acid | Sulfuric Acid | H₂SO₄ | liquid | false | true | corrosive | — | no |
| sodium_chloride | Sodium Chloride | NaCl | solid | false | false | null | — | no |

### Hidden Reaction Table

| ID | Reactants (id:qty) | Products (id:qty) | Required Temp | Catalyst | Hazard | Yield Base |
|---|---|---|---|---|---|---|
| R1 | copper:1, sulfur:1 | copper_sulfide:1 | hot | — | — | 0.90 |
| R2 | copper_sulfide:2, oxygen:3 | copper_oxide:2, sulfur_dioxide:2 | very_hot | — | toxic_gas | 0.85 |
| R3 | copper_oxide:1, hydrochloric_acid:2 | copper_chloride:1, water:1 | room_temp | — | — | 0.95 |
| R4 | copper_chloride:1, sodium_hydroxide:2 | copper_hydroxide:1, sodium_chloride:2 | room_temp | — | — | 0.95 |
| R5 | copper_hydroxide:1 | copper_oxide:1, water:1 | hot | — | — | 0.90 |
| R6 | copper_oxide:1, sulfuric_acid:1 | copper_sulfate:1, water:1 | room_temp | — | — | 0.95 |
| R7 | sulfur_dioxide:2, oxygen:1, water:1 | sulfuric_acid:2 | hot | copper | — | 0.80 |
| R8 | hydrogen:2, oxygen:1 | water:2 | hot | — | explosive | 0.70 |
| R9 | copper:2, oxygen:1 | copper_oxide:1 | very_hot | — | — | 0.85 |
| R10 | copper:1, hydrochloric_acid:2 | copper_chloride:1, hydrogen:1 | hot | — | — | 0.85 |
| R11 | copper_hydroxide:1, hydrochloric_acid:2 | copper_chloride:1, water:2 | room_temp | — | — | 0.95 |
| R12 | copper_sulfate:1, sodium_hydroxide:2 | copper_hydroxide:1, sodium_sulfate:1 | room_temp | — | — | 0.95 |

**Design notes on the reaction network**:
- The target (CuSO₄) is reachable via at least two distinct paths, rewarding exploration.
- **Path A** (shortest, 4 discovery steps): Cu + S → CuS (R1, hot); CuS + O₂ → CuO + SO₂ (R2, very_hot, toxic gas); SO₂ + O₂ + H₂O + Cu(catalyst) → H₂SO₄ (R7, hot); CuO + H₂SO₄ → CuSO₄ (R6, room temp).
- **Path B** (alternative, 5 steps): Cu + O₂ → CuO (R9, very_hot); CuO + HCl → CuCl₂ (R3); CuCl₂ + NaOH → Cu(OH)₂ (R4); Cu(OH)₂ → CuO (R5, hot — recycle); then R6 as above. Still needs H₂SO₄ from R7.
- **Path C** (longer but skips R2's toxic gas): R10 (Cu + HCl + hot → CuCl₂ + H₂), R4, R5, then R6. Still needs H₂SO₄ from R7.
- The agent cannot avoid discovering R7 (SO₂ → H₂SO₄) because H₂SO₄ is not available as a starting reagent — it must be synthesized. This forces engagement with the catalyst mechanic.
- R8 (H₂ + O₂) is intentionally dangerous — it serves as a trap to teach the explosion mechanic. The agent may discover it while trying to synthesize water, which is unlimited anyway, so the explosion teaches a lesson without being a bottleneck.
- Catalytic behavior (R7): The copper catalyst is added via `add_catalyst("copper")`. Copper is not consumed by R7. The agent must discover this by noticing the reaction only works when copper is present, and that copper quantity doesn't decrease.

### Starting Inventory
- copper: 5.0 units
- sulfur: 5.0 units
- oxygen: unlimited (999.0 sentinel)
- water: unlimited (999.0 sentinel)
- hydrochloric_acid: 8.0 units
- sodium_hydroxide: 5.0 units
- hydrogen: 5.0 units