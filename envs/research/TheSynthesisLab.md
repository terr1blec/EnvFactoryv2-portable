# TheSynthesisLab — Academic Chemistry Research Laboratory

## 1. Direction
An organic chemistry synthesis laboratory in the **academic** domain (completely empty domain), filling the **chemical reaction network discovery** mechanics gap. The assistant discovers hidden reaction pathways, condition-dependent yields, catalyst gating, competing mechanisms, and side-reaction cascades through systematic experimentation — distinct from AlchemicalCrucible (fantasy principle values) and TheCultivar (genetics).

## 2. Overview
The assistant manages a synthetic chemistry research lab at "Meridian University." They have access to a ChemicalInventory of 12 starting reagents, a ReactionStation with controllable parameters (temperature, pH, catalyst, solvent, reaction time), and analytical instruments (NMR spectrometer, TLC plate reader). The hidden internal structure is a **reaction network**: a directed graph of 40+ known transformations, each with hidden condition windows (temperature range, pH range, required catalyst), yield functions (dependent on conditions), and side-reaction probabilities (competing pathways that produce byproducts). The assistant's goal is to discover and optimize a multi-step synthesis pathway to a target compound (a specific natural product-like molecule) within a limited reagent budget and time (30 reaction runs). Each run consumes reagents, and the results must be characterized to infer structure.

## 3. Entities

### 3.1 Laboratory
The top-level entity holding global state.
- **name** (string, fixed: "Meridian University Synthesis Laboratory")
- **reaction_count** (integer, 0–30, default 0) — number of reactions performed so far. Hard cap: 30.
- **budget** (float, 0.0–100.0, default 100.0) — remaining research funds. Each reaction consumes 3.0 budget; each NMR/IR characterization consumes 1.0. When 0, only informational tools (catalog browse, notebook) are allowed.
- **current_phase** (string, "exploration" or "target_synthesis", default "exploration") — advances to "target_synthesis" when target_revealed becomes true.
- **target_revealed** (boolean, default False) — set to True after the 6th reaction or when the assistant calls reveal_target(), whichever comes first.
- **target_compound** (string, nullable) — the name of the target molecule to synthesize. Set when target_revealed becomes True. One of 3 possible targets per episode (randomly selected).
- **target_synthesized** (boolean, default False) — set True when the target compound appears as a product in any reaction's product list.
- **notebook** (list of strings) — free-text notes recorded by the assistant.

### 3.2 Compound
Every distinct molecule in the environment. Some are available as reagents; others must be discovered as reaction products.
- **compound_id** (string) — unique identifier, e.g., "cmp-001".
- **name** (string) — IUPAC-like name or common name, e.g., "Benzaldehyde", "2-Hydroxybenzaldehyde", "(Z)-3-Phenylpropenal".
- **formula** (string) — empirical formula, e.g., "C7H6O". Visible.
- **structure_hint** (string) — qualitative description of functional groups apparent from initial inspection, e.g., "Contains an aldehyde group and an aromatic ring." 
- **compound_class** (string) — one of: "alkane", "alkene", "alcohol", "aldehyde", "ketone", "carboxylic_acid", "ester", "ether", "amine", "amide", "aromatic", "phenol", "halide", "epoxide", "lactone", "heterocycle", "diol", "enone", "nitrile", "target". Visible.
- **visible_nmr_peaks** (list of dicts) — each dict: {chemical_shift: float, multiplicity: string ("s","d","t","q","m"), integration: integer}. These are the simplified NMR fingerprint returned by characterize(). See Reference Data.
- **visible_ir_bands** (list of dicts) — each dict: {wavenumber: float, intensity: string ("s","m","w"), bond_type: string}. Corresponds to key IR stretches. See Reference Data.
- **smiles** (string, hidden) — SMILES notation used internally for reaction matching. NEVER returned.
- **is_reagent** (boolean) — True if this compound is available in the ChemicalInventory.
- **is_discovered** (boolean) — True if this compound has been produced as a product or is a reagent. Compounds can only be used as reagents in further reactions once discovered.
- **melting_point** (string, nullable) — observed melting point range, e.g., "95-97 °C". Populated by characterize() for solid compounds.

### 3.3 ChemicalInventory
The stockroom of available starting materials and discovered compounds.
- **stock** (list of dicts) — each: {compound_id: string, name: string, quantity: float (0.0–10.0, default 10.0 for reagents, 0.0 for undiscovered compounds)}. 
- **shared_reagent_budget** (float, hidden, default 50.0) — a global pool of "reagent equivalents." Each reaction consumes a minimum of 1.0 equivalent from each reagent used. When a reagent's quantity drops to 0, it cannot be used as a starting material in further reactions.

### 3.4 ReactionStation
The equipment for running chemical reactions.
- **status** (string, "idle" or "running", default "idle") — set to "running" during a reaction, reset to "idle" after run_reaction completes.
- **current_reactants** (list of compound_ids, max 3) — set when run_reaction is called.
- **current_conditions** (dict) — last used reaction parameters.
- **thermal_cycler_available** (boolean, default True) — if False, high-temperature reactions (>100°C) are refused. Set to False after 3 high-temp runs; reset after a maintenance call.

### 3.5 ReactionRecord
A log of every reaction performed.
- **record_id** (integer, auto-increment)
- **run_number** (integer, 1–30)
- **reactants** (list of compound names)
- **conditions** — {temperature: int, ph: string, catalyst: string or null, solvent: string, time: string}
- **outcome** (string) — "success", "partial", "failure", "side_reaction"
- **products** (list of {compound_id: string, name: string, yield: float (0–100%), byproduct: boolean})
- **conversion_pct** (float, 0–100) — percentage of limiting reagent converted.
- **notes** (string) — qualitative description of what happened.

### 3.6 TargetCompound
The goal molecule the assistant must synthesize.
- **target_id** (string) — e.g., "target-001".
- **name** (string) — e.g., "trans-Cinnamaldehyde" or "Salicylaldehyde" or "Styrene Oxide".
- **smiles** (string, hidden) — NEVER returned.
- **hint_text** (string) — a qualitative research clue, e.g., "Recent literature suggests this compound can be accessed via a base-catalyzed aldol condensation followed by dehydration."
- **discovery_path_length** (integer, hidden) — minimum number of reaction steps from available reagents. 2, 3, or 4 depending on target.

## 4. Tools

### 4.1 browse_inventory()
**Parameters**: none.
**Behavior**: Returns ChemicalInventory: list of all discovered compounds (is_discovered=True) with their names, formulas, compound_class, and quantities. Also shows remaining budget and reaction_count.
**Failure conditions**: None.
**Return value**: Dict with stock list, budget, reaction_count.

### 4.2 inspect_compound()
**Parameters**: compound_name (string).
**Behavior**: Returns a compound's name, formula, compound_class, structure_hint, melting_point (if known), quantity remaining, and whether it has been used as a reagent before.
**Failure conditions**: Compound not discovered → "Unknown compound. You must discover this compound first."
**Return value**: Dict with compound details.

### 4.3 run_reaction()
**Parameters**: 
- reactants (list of strings, 1–3 compound names)
- temperature (integer, 20–200 °C, default 25)
- ph (string, one of "strongly_acidic", "weakly_acidic", "neutral", "weakly_basic", "strongly_basic", default "neutral")
- catalyst (string or null, one of: "pd_c", "pt_c", "cucl", "zncl2", "h2so4", "naoh", "hcl", "alcl3", "none", default "none")
- solvent (string, one of: "water", "ethanol", "dichloromethane", "toluene", "dmf", "thf", "acetic_acid", "hexane", default "ethanol")
- time (string, one of: "30min", "1h", "3h", "6h", "12h", "24h", default "1h")

**Behavior**: 
1. Checks preconditions (budget ≥ 3, reaction_count < 30, station_idle, enough quantity of each reactant, thermal_cycler if temp>100).
2. Deducts 3 budget, increments reaction_count, sets station to "running".
3. Internally: looks up the reaction rules for the given reactant combination.
4. For each applicable reaction:
   - Checks if conditions (temp, pH, catalyst, solvent, time) fall within the reaction's hidden condition windows.
   - If fully inside all windows: reaction succeeds with base yield (70–95%).
   - If partially inside: partial success with reduced yield (20–60%).
   - If outside critical window: failure (0% conversion).
   - Side_reaction check: each reaction has a competing side_reactant_probability (0–30%). Rolled separately; if triggered, a byproduct is added to products.
5. Deducts reagent quantities (1.0 from each reactant used; more if reaction fails).
6. Records outcome in ReactionRecord.
7. If any product is the target_compound, sets target_synthesized=True.

**Failure conditions**:
- Budget insufficient → "Insufficient research budget. Current budget: X."
- Max reactions reached → "You have used all 30 reaction runs."
- Station not idle → "A reaction is already in progress."
- Insufficient reagent quantity → "Not enough [compound]. Available: X, needed: 1.0."
- Temperature > 100 but thermal cycler unavailable → "The thermal cycler is currently unavailable due to wear. Call service_equipment() to restore it."
- Invalid reactant (not discovered) → "[compound] is not a known compound."
- No reaction rule matches the given reactant combination → "No reaction occurred under these conditions. The reactants appear to be unreactive."

**Return value**: Dict with:
- outcome (string)
- conversion_pct (float)
- products (list of {name, yield, byproduct})
- narrative (string describing what happened, e.g., "A pale yellow solution formed. TLC shows a new spot.")
- reaction_number (integer)

### 4.4 characterize()
**Parameters**: compound_name (string), technique (string, one of: "nmr", "ir", "tlc", "melting_point", default "nmr").

**Behavior**: 
- "nmr": Returns the compound's visible_nmr_peaks as a formatted text description, e.g., "1H NMR (CDCl3): δ 9.90 (1H, s), 7.55 (2H, m), 7.45 (2H, m), 7.25 (1H, m)". Also returns integration ratios.
- "ir": Returns the compound's visible_ir_bands, e.g., "IR (neat): 1705 (s, C=O), 1600 (m, C=C), 750 (s, aromatic C-H) cm⁻¹".
- "tlc": Returns Rf value and qualitative purity assessment (e.g., "Single spot, Rf = 0.45 in 3:7 ethyl acetate/hexane. Appears pure." or "Two spots observed: Rf 0.45 and 0.62. Sample may contain an impurity.")
- "melting_point": Returns observed melting point range if the compound is a solid (otherwise "Compound appears to be a liquid at room temperature.").

Costs 1 budget per characterization. Does NOT consume the compound.

**Failure conditions**: Compound not discovered → "Compound unknown."
**Return value**: String with spectral data.

### 4.5 reveal_target()
**Parameters**: none.
**Behavior**: If target_revealed is already True, returns current target info. Otherwise, sets target_revealed=True, reveals the target_compound name, and provides a qualitative hint about its synthesis. Also displays: "Professor Chen has assigned you a new target: synthesize [target]. The department has indicated this can be accomplished in 2–4 steps from available reagents."
**Failure conditions**: None.
**Return value**: Dict with target_name, hint_text.

### 4.6 view_reaction_history()
**Parameters**: run_number (integer, optional).
**Behavior**: If run_number provided, returns the full ReactionRecord for that specific run. If omitted, returns summary list of all completed reactions: run_number, reactants, outcome, products.
**Failure conditions**: Run number out of range → "Reaction record not found."
**Return value**: List of reaction summaries or single full record.

### 4.7 service_equipment()
**Parameters**: none.
**Behavior**: Resets thermal_cycler_available to True. Costs 5 budget. Can only be called once per 5 reaction runs.
**Failure conditions**: Budget < 5 → "Insufficient budget."
**Return value**: "Equipment serviced. Thermal cycler is now available."

### 4.8 check_synthesis_progress()
**Parameters**: none.
**Behavior**: Shows overall progress toward the target: whether target has been synthesized, how many intermediates have been discovered, the reaction path length inferred so far (shortest known sequence from reagents to target), and the total different compounds discovered so far out of the full network size.
**Failure conditions**: None, but if target_revealed is False, returns "No target has been assigned yet. Perform more reactions or use reveal_target()."
**Return value**: Dict with progress metrics.

### 4.9 record_note()
**Parameters**: text (string).
**Behavior**: Appends a free-text note to the laboratory notebook. Not interpreted by environment. Always succeeds.
**Return value**: "Note recorded."

### 4.10 submit_target()
**Parameters**: none.
**Behavior**: If target_synthesized is True, computes a final score based on: number of steps used to reach the target (fewer = better), total budget remaining, number of side compounds discovered, number of characterizations performed. Returns win with score breakdown.
If target_synthesized is False, returns "You have not yet synthesized the target compound. Continue experimenting."
**Failure conditions**: None.

## 5. Hidden Mechanics

### 5.1 Rules

#### 5.1.1 Reaction Condition Windows (Temperature Gating)
**What is hidden**: Each reaction in the network has a hidden temperature window [T_min, T_max] within which it proceeds. Outside this window, conversion drops to zero. Additionally, some reactions have a narrow "sweet spot" (10–15°C wide) where yield is optimal (>80%); outside the sweet spot but inside the window, yield is reduced (30–60%).
**How it is discovered**: The assistant runs the same reactant combination at different temperatures (e.g., 25°C, 50°C, 80°C, 120°C) and observes the yield and conversion_pct changing. A reaction that succeeds at 80°C but fails at 25°C reveals the lower temperature boundary. By iterating, the assistant maps the window.
**Downstream consequence**: The assistant must run multiple reactions at different conditions to find the optimal temperature, consuming reagent budget. If they settle for suboptimal temperatures, the yield is reduced, which may leave insufficient material for downstream reactions (since reagent quantity is consumed from inventory per run, and low-yield runs consume reagents with little product).

#### 5.1.2 Catalyst Gating
**What is hidden**: Several key reactions are "gated" — they only proceed at all when a specific catalyst is present. Without the catalyst, the reactants show no conversion even under perfect temperature/pH conditions. The catalyst is consumed (its effect is present for up to 3 reactions, then a new batch is needed). The hidden catalyst_remaining counter (per catalyst type) starts at 3 and decrements each time that catalyst is used in a successful reaction.
**How it is discovered**: The assistant tries a reaction with catalyst="none" and gets failure. They try the same reaction with catalyst="pd_c" and it succeeds. By testing different catalysts on the same reactant pair, they discover which catalyst unlocks which transformation. The depletion is discovered when a previously successful reaction suddenly fails with the message "Catalyst appears to be exhausted. Order a new supply using order_catalyst()."
**Downstream consequence**: The assistant must manage catalyst inventory. Using a rare catalyst on a low-value reaction may leave none for a critical step. Order_catalyst() costs 8 budget and takes 3 reaction turns to arrive (a hidden delivery timer), forcing the assistant to either wait or find alternative pathways.

#### 5.1.3 Side Reaction Competition
**What is hidden**: Several reactant pairs have multiple possible reaction pathways. The desired pathway is the "intended" reaction (producing the target intermediate), but a competing side reaction (e.g., polymerization, over-oxidation, rearrangement) may occur instead. The probability of the side reaction increases with temperature (hidden: +5% per 10°C above 60°C) and with reaction time (+10% for 24h vs 1h). The side reaction produces a different, often undesirable, byproduct.
**How it is discovered**: The assistant runs a reaction they expect to produce compound A, but the product list shows compound B instead (or a mixture: {A: 40%, B: 30%}). By running the same reactants at different temperatures and times and comparing product distributions, the assistant infers the competition. The byproduct, once characterized, has different NMR/IR signals.
**Downstream consequence**: The assistant must strike a balance — higher temperature may increase yield of the desired product (up to a point) but also increases side-reaction probability. Short reaction times may reduce side reactions but lower conversion. This forces multi-variable optimization across at least 3–4 runs.

#### 5.1.4 Solvent Polarity Matching
**What is hidden**: Each reaction has a hidden "preferred solvent polarity" range. Solvents have dielectric constants (hidden but inferable): hexane (2.0), toluene (2.4), THF (7.5), dichloromethane (9.1), ethanol (24.6), water (80.1), DMF (38.3), acetic_acid (6.2). The reaction yield is modulated by a solvent_match factor (0.0–1.0) based on how close the solvent's polarity is to the reaction's preferred range. Some reactions require polar protic solvents (water, ethanol), others require aprotic (DMF, THF), and some are only efficient in non-polar solvents (hexane, toluene).
**How it is discovered**: The assistant runs the same reaction with different solvents. find that yield is 80% in ethanol but 15% in hexane. By testing 3–4 solvents, they observe the pattern.
**Downstream consequence**: The assistant may need to order a specific solvent, or adapt pathways to use available solvents. A reaction that needs DMF will fail in water.

#### 5.1.5 pH-Dependent Product Selectivity
**What is hidden**: Some reactant pairs can produce two different products depending on pH. For example, an aldehyde + primary amine can form an imine (under weakly acidic, pH 4–6) or a hemiaminal (under basic, pH 8–10). The pH range for each product is non-overlapping and hidden.
**How it is discovered**: The assistant runs the same reactants with ph="weakly_acidic" and gets product A, then with ph="weakly_basic" and gets product B. Characterizing both reveals they are different compounds with distinct NMR spectra.
**Downstream consequence**: The assistant may need to carefully control pH to get the desired intermediate for a multi-step path. Getting the "wrong" product wastes reagents but also discovers a new compound that might be useful for an alternative pathway.

### 5.2 Constraints

#### 5.2.1 Shared Reagent Depletion Budget
**What is hidden (cumulative)**: Each reagent compound has a limited quantity (10.0 units). Each reaction consumes 1.0 unit per reagent used. Failed reactions still consume reagents. Unlike a simple counter, this is a **shared pool constraint**: a single reagent may be used in multiple different reactions (e.g., benzaldehyde might react with aniline in one step and with acetone in another), so using it for one pathway reduces availability for others. The assistant cannot "re-synthesize" reagents from scratch unless they discover a reaction that produces them from other available compounds.
**How it is discovered**: After running 8–10 reactions, the assistant calls browse_inventory() and notices that some reagent quantities are at 2.0 or 0.0. Attempting a reaction with a depleted reagent gives "Not enough [compound]. Available: 0.0, needed: 1.0." 
**Downstream consequence**: Early wasteful reactions (exploring unproductive pathways) can deplete key reagents, forcing the assistant to either find alternative synthetic routes or use different starting materials. This creates genuine trade-offs: do you explore widely to map the network, or conserve reagents to have enough for the final target synthesis?

#### 5.2.2 Cumulative Thermal Cyclizer Wear
**What is hidden (cumulative)**: The reaction station's thermal cycler (needed for reactions >100°C) has hidden wear_level (0–100), which increases by 30 each time a reaction at >100°C is run. When wear_level reaches 100, the thermal_cycler_available flag becomes False, and all reactions requiring >100°C are refused until service_equipment() is called. service_equipment() costs 5 budget and can only be called once per 5 reaction runs.
**How it is discovered**: After the 3rd high-temp reaction, the assistant tries a 4th and gets "The thermal cycler is currently unavailable due to wear." The messaging provides a clue: "The equipment log shows excessive thermal cycling."
**Downstream consequence**: The assistant may be mid-way through a synthetic plan that requires a high-temperature step, only to find the cycler broken. They must either service it (costs budget and cannot be done if <5 runs since last service) or find an alternative low-temperature pathway. This is a multi-call constraint that accumulates silently.

#### 5.2.3 Reaction-Time Budget (Max 30 Runs)
**What is hidden**: There is a hard cap of 30 reaction runs. This is visible (reaction_count displayed in browse_inventory()), but the number of runs needed to discover all gating conditions, map temperature windows, and execute the multi-step synthesis to the target is typically 20–28. There is very little margin for random exploration.
**How it is discovered**: The cap is visible, but its tightness is only felt when the assistant realizes they've used 15 runs and still haven't identified a pathway to the target.
**Downstream consequence**: The assistant must balance exploration (mapping the reaction network) with exploitation (executing the synthesis). Excessive trial-and-error exploration leaves insufficient runs for the multi-step synthesis.

## 6. Reference Data

### 6.1 Starting Reagents (12 compounds)
| Compound Name | Formula | Class | Quantity |
|---|---|---|---|
| Benzaldehyde | C7H6O | aldehyde | 10.0 |
| Acetophenone | C8H8O | ketone | 10.0 |
| Aniline | C6H7N | amine | 10.0 |
| Phenol | C6H6O | phenol | 10.0 |
| Acetic Anhydride | C4H6O3 | anhydride | 10.0 |
| Ethanol | C2H6O | alcohol | 10.0 |
| Ethylene Oxide | C2H4O | epoxide | 8.0 |
| Benzene | C6H6 | aromatic | 10.0 |
| Acetyl Chloride | C2H3ClO | acyl_chloride | 8.0 |
| Formaldehyde | CH2O | aldehyde | 8.0 |
| Methylamine | CH5N | amine | 10.0 |
| Nitrobenzene | C6H5NO2 | nitro | 8.0 |

### 6.2 Target Compounds (3 possible, randomly selected per episode)
| Compound Name | Formula | Steps from Reagents | Hint |
|---|---|---|---|
| trans-Cinnamaldehyde | C9H8O | 2 | "An aldol condensation between benzaldehyde and acetaldehyde under basic conditions, followed by dehydration." |
| Salicylaldehyde | C7H6O2 | 3 | "Ortho-formylation of phenol via the Reimer-Tiemann reaction requires chloroform and strong base." |
| N-Phenylacetamide | C8H9NO | 2 | "Acetylation of aniline with acetic anhydride under mildly acidic conditions." |

### 6.3 Representative Reaction Network (10 key reactions)

| ID | Reactants | Conditions Gate | Products | Hidden Window |
|---|---|---|---|---|
| RX-01 | Benzaldehyde + Acetophenone | catalyst: NaOH, temp: 20–60°C, ph: basic | Chalcone (enone) | Optimal: 40–50°C, yield 85% |
| RX-02 | Benzaldehyde + Aniline | catalyst: HCl (trace), temp: 20–40°C, ph: weakly_acidic | N-Benzylideneaniline (imine) | Optimal: 25–35°C, yield 90% |
| RX-03 | Ethylene Oxide + Aniline | temp: 60–120°C, solvent: ethanol | 2-Anilinoethanol (amino alcohol) | Requires: ethanol as solvent. Optimal: 80–100°C |
| RX-04 | Acetyl Chloride + Aniline | catalyst: none, temp: 0–30°C, ph: weakly_basic | N-Phenylacetamide (target) | Side rxn if temp>30°C: produces 2,4-diacetylaniline |
| RX-05 | Benzaldehyde + Formaldehyde | catalyst: NaOH, temp: 40–80°C, ph: strongly_basic | 2-Hydroxyacetophenone + byproduct | Side rxn: Cannizzaro if temp>70°C produces benzyl alcohol |
| RX-06 | Phenol + Formaldehyde | catalyst: NaOH, temp: 60–100°C, ph: strongly_basic | o-Hydroxybenzyl alcohol | Requires: strongly_basic. Optimal: 70–80°C |
| RX-07 | o-Hydroxybenzyl alcohol (oxidation) | catalyst: CuCl, temp: 80–120°C, solvent: DMF | Salicylaldehyde (target) | Requires: CuCl catalyst, temp>80°C |
| RX-08 | Benzaldehyde + Acetaldehyde* | catalyst: NaOH, temp: 20–60°C, ph: weakly_basic | 3-Hydroxy-3-phenylpropanal (aldol) | Optimal: 30–40°C. Side rxn >50°C: direct dehydration to cinnamaldehyde |
| RX-09 | 3-Hydroxy-3-phenylpropanal (dehydration) | catalyst: HCl, temp: 60–100°C, ph: weakly_acidic | trans-Cinnamaldehyde (target) | Requires: weakly_acidic or strongly_acidic. Optimal: 80°C |
| RX-10 | Acetic Anhydride + Aniline | catalyst: none, temp: 20–60°C, ph: weakly_acidic | N-Phenylacetamide + acetic acid | Also works at neutral pH but slower. Optimal: 40–50°C, yield 95% |

*\*Acetaldehyde is not a starting reagent. It must be produced by oxidation of ethanol or by another pathway discovered through the network.*

### 6.4 Representative NMR Data (for 8 key compounds)
All data cited in simplified form following standard NMR references (LibreTexts, Chemistry Steps NMR tables).

| Compound | ¹H NMR Key Signals (δ ppm, multiplicity, integration) | Key IR Bands (cm⁻¹) |
|---|---|---|
| Benzaldehyde | 9.90 (1H, s), 7.55 (2H, m), 7.45 (2H, m), 7.25 (1H, m) | 1705 (s, C=O), 1600 (m, C=C), 750 (s, Ar-H) |
| Chalcone | 7.90 (1H, d, J=16), 7.75 (2H, m), 7.60 (1H, d, J=16), 7.50 (3H, m), 7.40 (3H, m) | 1660 (s, C=O conjugated), 1600 (m, C=C), 980 (m, trans CH=CH) |
| N-Benzylideneaniline | 8.40 (1H, s), 7.85 (2H, m), 7.45 (3H, m), 7.35 (2H, m), 7.20 (3H, m) | 1640 (m, C=N), 1590 (m, C=C), 750 (s, Ar-H) |
| N-Phenylacetamide | 8.10 (1H, br s, NH), 7.50 (2H, d), 7.30 (2H, t), 7.10 (1H, t), 2.15 (3H, s) | 3300 (m, N-H), 1680 (s, C=O amide), 1550 (m, N-H bend) |
| Salicylaldehyde | 11.0 (1H, s, OH), 9.85 (1H, s, CHO), 7.55 (1H, dd), 7.45 (1H, dt), 6.95 (2H, m) | 3200 (br, O-H), 1665 (s, C=O), 1280 (s, C-O) |
| trans-Cinnamaldehyde | 9.65 (1H, d, J=8), 7.55 (2H, m), 7.45 (3H, m), 7.40 (1H, d, J=16), 6.65 (1H, dd, J=16,8) | 1680 (s, C=O conjugated), 1625 (m, C=C), 975 (m, trans CH=CH) |
| 2-Anilinoethanol | 7.15 (2H, t), 6.70 (3H, m), 3.80 (2H, t), 3.30 (2H, t), 1.60 (1H, br s, NH), 1.20 (1H, br s, OH) | 3350 (br, O-H/N-H), 1600 (m, C=C), 1050 (s, C-O) |
| 3-Hydroxy-3-phenylpropanal | 9.80 (1H, s), 7.35 (5H, m), 5.10 (1H, dd), 2.80 (2H, m), 2.50 (1H, br s, OH) | 3400 (br, O-H), 1720 (s, C=O), 1050 (s, C-O) |