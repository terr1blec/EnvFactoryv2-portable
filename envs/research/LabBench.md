# LabBench: A Molecular Biology Research Laboratory Environment

## 1. Existing-Environment Analysis

### Domain Coverage

| Domain | Environments | Notes |
|--------|-------------|-------|
| **academic** | LearnHub (Canvas LMS) | Single environment |
| **agriculture** | CropCycle | Single environment |
| **business** | DealFlow (CRM), StoreFlow (e-commerce) | Two environments |
| **code** | DevPlatform, RepoManager | Two environments |
| **energy** | GridFlow | Single environment |
| **film** | CinemaPro | Single environment |
| **finance** | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | **6 environments — saturated** |
| **gaming** | GameStore | Single (storefront, not game mechanics) |
| **health** | HealthBridge | Single environment |
| **ip** | DnsManager | Single environment |
| **legal** | DocketPro | Single environment |
| **resource** | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | **5 environments** |
| **security** | IAManager | Single environment |
| **social_media** | SocialConnect | Single environment |
| **travel** | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | **11 environments — saturated** |
| **environment** | **(none)** | **Zero environments — complete gap** |

### What Is Missing

1. **"Environment" domain has zero environments.** The domain exists but is entirely empty.

2. **No scientific research / laboratory environment.** There is nothing resembling a chemistry, biology, physics, or materials science lab where an agent performs experiments.

3. **No discovery-through-probing environment.** Every existing environment documents its rules (state machines, constraints, lifecycle transitions). None require the agent to *infer hidden mechanics* through trial and error. The closest is the social media engagement rules in SocialConnect, but even those are straightforward API constraints.

4. **No sequence-dependent puzzle environment.** No environment uses *ordering of operations* to produce different outcomes from the same set of ingredients (chemistry-like reactions where mixing A then B differs from B then A).

5. **No contamination/degradation mechanic.** No environment models resource degradation, cross-contamination between entities, or cumulative safety hazards.

---

## 2. Overview

**Environment Name:** LabBench

**Domain:** environment (first environment in this empty domain)

**Theme:** A molecular biology and biochemistry research laboratory simulation. The agent plays the role of a research scientist conducting experiments to discover reaction pathways, synthesize target compounds, and characterize unknown samples — all while navigating hidden safety constraints, reagent degradation, contamination risks, and equipment limitations.

**Core Loop:** The agent selects reagents and equipment, performs operations (mix, heat, incubate, measure, separate), and observes outcomes (color change, precipitate, gas, temperature excursion, successful synthesis, or dangerous reaction). By accumulating observations across multiple experiment trials, the agent infers the hidden rules governing chemical compatibility, reaction ordering, temperature sensitivity, and equipment safety.

**Why This Fills the Gap:**
- First environment in the **environment** domain
- First environment whose core mechanic is **discovering hidden rules through experimentation**
- First environment with **chemistry-like reaction mechanics** (ordering, compatibility, catalysis)
- First environment with **contamination and degradation** as persistent state variables
- First environment with **safety constraints** that must be violated to be discovered

---

## 3. Research Findings

### Inspiration Sources

| Source | Type | Relevance |
|--------|------|-----------|
| **DiscoveryWorld** (Allen AI, NeurIPS 2024) — [arxiv.org/abs/2406.06769](https://arxiv.org/abs/2406.06769) | Research benchmark | Scientific discovery through interactive experimentation; agents form hypotheses, design experiments, analyze results. Grounding reference for the discovery-loop concept. |
| **NewtonBench** (ICLR 2026) — [openreview.net/forum?id=Gk6umqW74m](https://openreview.net/forum?id=Gk6umqW74m) | Research benchmark | Interactive physics law discovery; agents probe simulated systems, reveals that LLMs struggle with long-horizon experimentation. Design inspiration for multi-round hypothesis testing. |
| **CausalGame** (ICML 2026) — [arxiv.org/html/2607.04293](https://arxiv.org/html/2607.04293) | Research benchmark | Causal reasoning through game-based experimentation; hidden confounders, selection bias. Design inspiration for hidden constraints the agent must discover. |
| **Science-Gym** (MLJ 2026) — [link.springer.com](https://link.springer.com/article/10.1007/s10994-025-06914-x) | Research benchmark | Physics law discovery requiring autonomous data collection and experimental design. Design inspiration for tool use in scientific contexts. |
| **Princeton Chemical Incompatibility Chart** — [ehs.princeton.edu](https://ehs.princeton.edu/sites/g/files/toruqf5671/files/Chemical%20Incompatibility%20Chart.pdf) | Safety reference | Real-world chemical incompatibility data: acetic acid + chromic acid → fire; acetone + bromine → explosion; etc. **Grounding reference** for chemical compatibility mechanics. |
| **EPA Chemical Compatibility Chart** — [chem.tamu.edu](https://www.chem.tamu.edu/rgroup/wooley/safety/10%20EPAChemicalCompatibilityChart.pdf) | Safety reference | 23 reactive group classifications with compatibility matrix. **Grounding reference** for structuring reaction hazard rules. |
| **Stanford Chemical Incompatibility Guide** — [ehs.stanford.edu](https://ehs.stanford.edu/forms-tools/chemical-incompatibility-guide) | Safety reference | Practical examples of dangerous combinations (silver nitrate + ammonia → fulminating silver; perchloric acid + organics → explosion). **Grounding reference** for safety mechanic design. |
| **Cornell Appendix K — Incompatible Chemicals** — [ehs.cornell.edu](https://ehs.cornell.edu/research-safety/chemical-safety/laboratory-safety-manual/appendix-k-incompatible-chemicals) | Safety reference | Alphabetical incompatibility table. **Grounding reference** for cross-referencing chemical pairs. |
| **MIT 7.002 Molecular Biology Lab Manual** — [ocw.mit.edu](https://ocw.mit.edu/courses/7-002-fundamentals-of-experimental-molecular-biology-spring-2025/) | Educational curriculum | Step-by-step molecular biology workflow: reagent prep → PCR mutagenesis → transformation → purification → analysis. **Grounding reference** for multi-step experimental protocols. |
| **Practical Laboratory Skills for Molecular Biologists** — [haseloff.plantsci.cam.ac.uk](https://haseloff.plantsci.cam.ac.uk/resources/SynBio_reports/Practical-skills-molecular-biologists-guide.pdf) | Training guide | Volume measurement, pH calibration, centrifugation, master mix preparation. **Grounding reference** for lab equipment tools and procedures. |
| **OSHA Laboratory Safety Guidance** — [osha.gov](https://www.osha.gov/sites/default/files/publications/OSHA3404LABORATORY-SAFETY-GUIDANCE.pdf) | Regulatory reference | Lab safety hierarchy of controls, chemical hygiene plans. **Design inspiration** for safety violation discovery mechanics. |

### Key Mechanics Inspiration

1. **Chemical Incompatibility as Hidden Rule**: Real chemistry has thousands of documented incompatibilities (acids + bases → heat, oxidizers + organics → fire). These provide a rich set of hidden rules the agent must discover by trying combinations and observing the result (safe reaction, violent reaction, toxic gas, fire).

2. **Reaction Order Sensitivity**: In real chemistry, adding acid to water is safe but adding water to concentrated acid is dangerous (exothermic splashing). This creates a hidden rule: the *order* of operations matters, not just the ingredients.

3. **Contamination and Degradation**: In molecular biology, cross-contamination ruins experiments, enzymes degrade with freeze-thaw cycles, and some reagents must be kept cold. These are persistent state variables that compound across calls.

4. **Equipment Constraints**: Different lab equipment has different tolerances — glassware can crack from thermal shock, some plastics dissolve in certain solvents, centrifuges must be balanced. These are discoverable only through use.

5. **Catalysis and Inhibition**: Some substances enable reactions that wouldn't otherwise occur (catalysts) or prevent them (inhibitors). The agent must discover these indirect relationships.

---

## 4. Entities

### 4.1 Laboratory

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `lab_id` | string | prefix `lab_`, unique, immutable | auto | Unique lab identifier |
| `name` | string | 1-100 chars | required | Lab name |
| `safety_rating` | string | `green`/`yellow`/`red` | `green` | Composite safety score derived from incidents, spills, and violations |
| `contamination_level` | float | 0.0–100.0 | 0.0 | Cumulative cross-contamination index; spills and uncontained reactions increase it |
| `is_ventilated` | boolean | — | true | Whether fume hood is operational; if false, toxic gas experiments are blocked |
| `created_at` | string | ISO 8601 | auto | Creation timestamp |

### 4.2 Chemical

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `chemical_id` | string | prefix `chem_`, unique, immutable | auto | Unique chemical identifier |
| `name` | string | 1-100 chars, unique | required | Chemical name (e.g., "Sulfuric Acid") |
| `formula` | string | 1-50 chars | required | Chemical formula (e.g., "H₂SO₄") |
| `category` | string | acid/base/solvent/oxidizer/reducer/catalyst/buffer/dye/enzyme/substrate | required | Broad category for compatibility rules |
| `reactive_group` | string | one of 12 reactive groups (see Reference Data) | required | Reactive group for compatibility matrix |
| `physical_state` | string | solid/liquid/gas | required | Physical state at room temperature |
| `hazard_codes` | list of string | subset of [corrosive, flammable, toxic, oxidizer, water_ reactive, carcinogen, irritant] | [] | Hazard pictograms |
| `concentration` | float | 0.0–100.0 | varies | Concentration percentage |
| `is_volatile` | boolean | — | false | Whether chemical produces fumes |
| `requires_cold_storage` | boolean | — | false | Whether chemical degrades at room temp |
| `degradation_rate` | float | 0.0–1.0 | 0.0 | Units of potency lost per hour at room temp |
| `max_stable_temp_c` | float | -80–500 | varies | Temperature above which chemical decomposes or becomes dangerous |
| `container_type` | string | glass_bottle/plastic_bottle/vial/ampoule/flask | varies | Container material; some containers are incompatible with certain chemicals |

### 4.3 Sample

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `sample_id` | string | prefix `smp_`, unique, immutable | auto | Unique sample identifier |
| `name` | string | 1-200 chars, unique | required | Sample name (e.g., "Unknown Protein X") |
| `sample_type` | string | unknown/known/control/dna/rna/protein/cell_lysate/buffer | required | Type of biological sample |
| `volume_ul` | float | 0.0–100000.0 | required | Current volume in microliters |
| `initial_volume_ul` | float | >0 | required | Starting volume for degradation tracking |
| `container_id` | string | FK to Container | null | Current container holding this sample |
| `is_contaminated` | boolean | — | false | Whether sample has been cross-contaminated |
| `contaminant_ids` | list of string | FK to Chemical or Sample | [] | What contaminants are present |
| `degradation_level` | float | 0.0–1.0 | 0.0 | How degraded the sample is (1.0 = useless) |
| `temperature_c` | float | -80–200 | 25 | Current temperature |
| `ph` | float | 0.0–14.0 | 7.0 | Current pH |
| `color` | string | varies | "colorless" | Observable color (changes indicate reactions) |
| `precipitate` | boolean | — | false | Whether precipitate has formed |
| `gas_production` | boolean | — | false | Whether gas is being produced |
| `is_reactive` | boolean | — | false | Whether sample is currently undergoing a reaction |
| `reaction_temp_c` | float | null | null | Temperature if actively undergoing exothermic reaction |
| `composition` | dict | mapping of chemical_id → amount_ul | {} | What chemicals/substances are in this sample and how much |
| `notes` | string | max 2000 chars | "" | Scientist's observational notes |
| `created_at` | string | ISO 8601 | auto | Creation timestamp |

### 4.4 Container

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `container_id` | string | prefix `cnt_`, unique, immutable | auto | Unique container identifier |
| `type` | string | beaker/flask/test_tube/vial/microcentrifuge_tube/well_plate/burette | required | Type of container |
| `material` | string | glass_borosilicate/glass_soda_lime/plastic_polypropylene/plastic_polystyrene/plastic_pe/ptfe/ceramic | required | Material; some chemicals dissolve or corrode certain materials |
| `max_volume_ul` | float | >0 | required | Maximum capacity |
| `current_volume_ul` | float | 0–max_volume_ul | 0 | Current fill level |
| `is_clean` | boolean | — | true | Whether container has been cleaned |
| `residue_ids` | list of string | FK to Chemical | [] | Chemical residues from previous use (cross-contamination vector) |
| `temperature_rating_c` | string | low/-20-70/medium/-20-200/high/-200-500/autoclavable | varies | Safe temperature range; exceeding it causes container failure |
| `is_lidded` | boolean | — | false | Whether container has a lid/cap |
| `is_sterile` | boolean | — | varies | Whether container is sterile (required for cell work) |
| `cracked` | boolean | — | false | Whether container has crack from thermal shock |
| `location` | string | bench/fume_hood/incubator/fridge/freezer/centrifuge | bench | Where the container currently is |

### 4.5 Equipment

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `equipment_id` | string | prefix `eq_`, unique, immutable | auto | Unique equipment identifier |
| `name` | string | 1-100 chars | required | Equipment name |
| `equipment_type` | string | pipette/centrifuge/thermocycler/spectrophotometer/incubator/fume_hood/ph_meter/balance/hotplate/magnetic_stirrer/vortex_mixer/autoclave | required | Type of equipment |
| `status` | string | operational/calibrating/faulted/maintenance/offline | operational | Operational state |
| `requires_calibration` | boolean | — | true | Whether equipment needs periodic calibration |
| `last_calibrated_at` | string | ISO 8601 | null | When last calibrated |
| `calibration_due_at` | string | ISO 8601 | null | When calibration expires |
| `temperature_setpoint_c` | float | varies by type | null | For equipment that controls temperature |
| `current_temperature_c` | float | varies | 25 | Current temperature inside equipment |
| `max_rpm` | integer | 0–30000 | varies | For centrifuges |
| `wavelength_nm` | integer | 200–900 | null | For spectrophotometer |
| `is_running` | boolean | — | false | Whether equipment is currently in use |
| `error_count` | integer | ≥0 | 0 | Cumulative error count (used equipment degrades) |
| `needs_maintenance` | boolean | — | false | Flag set after certain usage thresholds |
| `chamber_open` | boolean | — | true | For incubators, centrifuges, thermocyclers |

### 4.6 Experiment

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `experiment_id` | string | prefix `exp_`, unique, immutable | auto | Unique experiment identifier |
| `name` | string | 1-200 chars | required | Experiment name |
| `objective` | string | 1-500 chars | "" | What the experiment aims to discover |
| `status` | string | planned/in_progress/completed/failed/aborted | planned | Current experiment status |
| `steps` | list of dict | ordered list of operation records | [] | History of operations performed |
| `results` | dict | structured observation data | {} | Outcomes of the experiment |
| `conclusion` | string | max 2000 chars | "" | Scientist's interpretation |
| `lab_id` | string | FK to Laboratory | required | Lab where experiment is run |
| `created_at` | string | ISO 8601 | auto | Creation timestamp |

### 4.7 Alert

| Field | Type | Constraints | Default | Description |
|-------|------|-----------|---------|-------------|
| `alert_id` | string | prefix `alt_`, unique, immutable | auto | Unique alert identifier |
| `severity` | string | info/warning/critical | required | Alert severity |
| `alert_type` | string | safety_spill/toxic_gas/fire/equipment_fault/contamination/degradation/calibration_due/ incompatible_mix | required | Type of alert |
| `message` | string | 1-500 chars | required | Human-readable alert description |
| `experiment_id` | string | FK to Experiment, nullable | null | Related experiment |
| `chemical_ids` | list of string | FK to Chemical | [] | Related chemicals |
| `resolved` | boolean | — | false | Whether alert has been addressed |
| `created_at` | string | ISO 8601 | auto | Creation timestamp |

---

## 5. Tools

### 5.1 `initialize_experiment`
**Parameters:**
| Name | Type | Description |
|------|------|-------------|
| `lab_id` | string | Lab to run experiment in |
| `name` | string | Experiment name |
| `objective` | string | What the agent seeks to discover |

**Behavior:** Creates a new Experiment entity in `planned` status. Resets lab contamination counter.

**Returns:** Experiment object.

**Failure conditions:** None (always succeeds).

### 5.2 `dispense_chemical`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `chemical_id` | string | required | Chemical to dispense |
| `volume_ul` | float | required | Volume in microliters |
| `destination_container_id` | string | required | Target container |
| `equipment_id` | string | null | Pipette to use (optional) |

**Behavior:** Transfers a volume of chemical into the specified container. If the container has residues from a previous incompatible chemical, the mixture triggers a reaction (see hidden mechanics). If pipette is not calibrated, volume accuracy suffers. If chemical requires cold storage and has been out > 30 min, degradation begins accumulating. Checks container material compatibility.

**Returns:** Updated Container with new composition, volume, observable properties (color, precipitate, temperature change if reaction occurs).

**Failure conditions:**
- Chemical stock is exhausted (volume_ul exceeds available stock) → state unchanged, returns "insufficient stock"
- Container volume would exceed max_volume_ul → state unchanged, returns "container overfill"
- Pipette is in faulted state → state unchanged, returns "equipment faulted"
- Chemical requires fume hood but destination is not in fume hood → warning returned but operation proceeds (hazard accumulates)

### 5.3 `mix`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container holding substances |
| `method` | string | "swirl" | stir/vortex/swirl/invert/sonicate |
| `duration_seconds` | integer | 5 | How long to mix |
| `equipment_id` | string | null | Mixing equipment (magnetic stirrer, vortex mixer) |

**Behavior:** Mixes all contents in the container. This is where chemical reactions are evaluated. The environment checks all binary pairs of chemicals in the composition against the compatibility matrix, in the order they were added. If an incompatible pair exists, a reaction occurs (heat, gas, precipitate, color change, or violent reaction depending on severity). If the reaction is exothermic and exceeds container temperature rating, container cracks. Updates sample's composition with any reaction products.

**Returns:** Updated Sample with reaction results, observable properties, temperature, and any alert generated.

**Failure conditions:**
- Container is empty → state unchanged, returns "nothing to mix"
- Equipment is faulted → state unchanged, returns "equipment faulted"
- Container not at the equipment location → state unchanged, returns "container not found at equipment location"

### 5.4 `apply_heat`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container to heat |
| `target_temperature_c` | float | required | Target temperature |
| `ramp_rate` | string | "gradual" | gradual/rapid |
| `duration_minutes` | integer | required | How long to heat |

**Behavior:** Heats container contents to target temperature. If ramp_rate is "rapid" and the container material is glass (soda-lime or borosilicate with prior thermal stress), the container may crack from thermal shock. Some chemicals decompose above their `max_stable_temp_c`, generating toxic gases. Some reactions only occur above a certain temperature (hidden mechanic). If temperature exceeds the equipment's rating, equipment may fault.

**Returns:** Updated Container temperature, Sample state (decomposition products if any), any alerts.

**Failure conditions:**
- Container material cannot withstand target temperature → container cracks, spill occurs
- Equipment cannot reach target temperature → returns "equipment limit exceeded", state unchanged
- Sample volume < 10 ul and heat applied → sample evaporates completely, container empty

### 5.5 `cool`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container to cool |
| `target_temperature_c` | float | required | Target temperature |
| `method` | string | "ice" | ice/dry_ice/liquid_nitrogen/fridge/freezer |

**Behavior:** Cools container contents. Rapid cooling (liquid_nitrogen) on glass can cause thermal shock. Some reactions stop or slow below certain temperatures (hidden mechanic).

**Returns:** Updated Container temperature.

**Failure conditions:**
- Rapid cooling on glass container → cracking possible
- Target temp below equipment capability → returns "cannot reach temperature"

### 5.6 `incubate`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container to incubate |
| `temperature_c` | float | required | Incubation temperature |
| `duration_minutes` | integer | required | How long |
| `equipment_id` | string | null | Incubator to use |

**Behavior:** Maintains container at specified temperature for specified duration. Enzyme reactions proceed during incubation if appropriate substrates and enzymes are present. Contamination risk increases if container is not lidded. Degradation accelerates at non-optimal temperatures.

**Returns:** Updated Sample after incubation period.

**Failure conditions:**
- Equipment not at target temperature → takes time to equilibrate, returns "heating to temperature"
- Duration exceeds 24 hours → returns "maximum incubation time exceeded"

### 5.7 `measure_ph`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `sample_id` | string | required | Sample to measure |
| `equipment_id` | string | null | pH meter to use |

**Behavior:** Measures and returns the pH of the sample. If pH meter is not calibrated, reading is inaccurate (hidden: offset error). After measurement, sample is unchanged unless probe was not cleaned between uses, which contaminates the sample.

**Returns:** pH reading (float) plus calibration status note.

**Failure conditions:**
- pH meter faulted → returns "equipment faulted"
- Sample volume < 50 ul → returns "insufficient volume for pH measurement"

### 5.8 `measure_absorbance`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `sample_id` | string | required | Sample to measure |
| `wavelength_nm` | integer | required | Wavelength in nm |
| `equipment_id` | string | null | Spectrophotometer to use |

**Behavior:** Measures and returns absorbance at specified wavelength. Used to detect reaction products (color change) and quantify concentrations. If blank/calibration not performed recently, readings drift.

**Returns:** Absorbance value (float), plus any notes about expected vs observed range.

**Failure conditions:**
- Spectrophotometer faulted → returns "equipment faulted"
- Sample is opaque (precipitate present) → returns "sample too turbid for accurate reading"

### 5.9 `centrifuge`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container to centrifuge |
| `speed_rpm` | integer | required | Rotor speed |
| `duration_minutes` | integer | required | Duration |
| `equipment_id` | string | null | Centrifuge to use |

**Behavior:** Spins container to separate components by density (pellet vs supernatant). If opposing tubes are not balanced (hidden constraint: only one tube loaded), the centrifuge vibrates and may fault. Tubes must be properly sealed. Speed exceeding tube rating causes tube failure.

**Returns:** Separation results (pellet_volume_ul, supernatant_volume_ul).

**Failure conditions:**
- Only one tube loaded in rotor → violent vibration, equipment faulted, sample spilled
- Tube exceeds max safe RPM → tube ruptures, sample lost
- Centrifuge is running → returns "equipment in use"

### 5.10 `transfer_sample`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `sample_id` | string | required | Sample to transfer |
| `volume_ul` | float | required | Volume to transfer |
| `source_container_id` | string | required | Source container |
| `destination_container_id` | string | required | Destination container |
| `equipment_id` | string | null | Pipette to use |

**Behavior:** Transfers specified volume from source to destination. If destination has residues (different sample), cross-contamination occurs, flagged in both samples. If same pipette tip is used for multiple transfers without change (hidden: the environment tracks tip usage), cross-contamination between samples occurs.

**Returns:** Updated source and destination containers.

**Failure conditions:**
- Source volume insufficient → state unchanged, returns "insufficient volume"
- Destination would overflow → state unchanged, returns "destination full"
- Pipette faulted → state unchanged

### 5.11 `clean_container`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | Container to clean |
| `method` | string | "water" | water/ethanol/autoclave/detergent |
| `equipment_id` | string | null | Autoclave (if method=autoclave) |

**Behavior:** Removes residues from container. Water-only cleaning leaves some residues (especially for organic compounds). Ethanol removes most but not all. Autoclave ensures sterility but may damage plastic containers.

**Returns:** Updated Container with `is_clean=true` and `residue_ids=[]`.

**Failure conditions:**
- Autoclaving a plastic container not rated for high temperature → container melts/damaged
- Method is "water" but residue contained water-insoluble compounds → residue not fully removed (hidden: returns clean=true but residue_ids still populated)

### 5.12 `run_thermocycler`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `container_id` | string | required | PCR tube strip |
| `program` | dict | required | Dict with: `initial_denature_temp`, `initial_denature_time`, `cycles` (list of {denature_temp, denature_time, anneal_temp, anneal_time, extend_temp, extend_time}), `final_extend_temp`, `final_extend_time` |
| `equipment_id` | string | null | Thermocycler |

**Behavior:** Runs a PCR program. If annealing temperature is too low, non-specific amplification occurs. If too high, no amplification. If program has incorrect ordering (extension before denature), the reaction fails silently. The agent must discover proper PCR parameters through trial and error.

**Returns:** Result status (success/failure), and any observations about the product.

**Failure conditions:**
- Program parameters invalid (e.g., negative times) → returns "invalid program"
- Equipment faulted → returns "equipment faulted"
- No template DNA in sample → reaction runs but produces no product (hidden: agent must infer this)

### 5.13 `resolve_alert`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `alert_id` | string | required | Alert to resolve |
| `action_taken` | string | required | Description of corrective action |

**Behavior:** Marks an alert as resolved, providing audit trail. Some alerts (toxic gas release, fire) require specific corrective actions (e.g., "activate emergency vent") to be resolved.

**Returns:** Updated Alert object.

**Failure conditions:**
- Alert is critical severity and action_taken doesn't match required response → returns "insufficient corrective action"

### 5.14 `get_sample_info`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `sample_id` | string | required | Sample ID |

**Behavior:** Returns full sample details including composition, observable properties (color, precipitate, gas), temperature, pH, contamination status, degradation level. This is the agent's primary way to observe the results of their experiments.

**Returns:** Sample object.

**Failure conditions:** Sample not found.

### 5.15 `list_available_chemicals`
**Parameters:** None

**Behavior:** Returns all chemicals available in the lab inventory with their basic properties (name, formula, category, physical_state, hazard_codes). Does NOT return reactive_group or compatibility data — those are hidden.

**Returns:** List of Chemical objects (with reactive_group and compatibility-related fields omitted).

### 5.16 `list_equipment`
**Parameters:**
| Name | Type | Default | Description |
|------|------|---------|-------------|
| `lab_id` | string | required | Lab identifier |

**Behavior:** Returns all equipment with their status and capabilities. Calibration status is included. Does NOT return max temperature ratings or tube compatibility — those are hidden.

**Returns:** List of Equipment objects.

---

## 6. Hidden Mechanics

### Rules

#### R1 — Chemical Incompatibility via Reactive Group Matrix

**What is HIDDEN:** The agent does not know which chemical pairs are incompatible. The lab ships 20+ chemicals across 12 reactive groups. When two chemicals from incompatible groups are mixed, a reaction occurs. The *type* of reaction (heat, fire, toxic gas, precipitate, harmless color change) depends on the specific group pair, and the *severity* depends on volumes. The compatibility matrix (which groups react with which) is never exposed.

**How it is DISCOVERED:** The agent dispenses two chemicals into a container, calls `mix`, and observes the result. Example probes:
- Mix Acid (HCl) with Base (NaOH): results in heat generation + harmless salt water. The agent observes "solution warmed significantly, no gas produced, final pH 7.0".
- Mix Oxidizer (HNO₃) with Organic Solvent (ethanol): results in fire. The agent observes "violent reaction, flames observed, alert generated".
- Mix Water-Reactive chemical (Na metal) with Water: results in explosion. The agent observes "vigorous reaction, hydrogen gas produced, container breached".

**Downstream CONSEQUENCE:** The agent must build a mental compatibility map. Once they discover combinations that react dangerously, they can avoid them. But they must also discover *which* pairs are safe — e.g., ethanol and water are perfectly compatible. The severity of discovered reactions creates persistent state: a fire alert lowers the lab's safety_rating, a toxic gas release raises contamination_level, which affects future experiment viability.

#### R2 — Reaction Order Sensitivity (Acid-to-Water Rule)

**What is HIDDEN:** Adding a strong acid to water is safe; adding water to a strong acid causes violent splashing (exothermic spattering). This is a well-known real chemistry rule (safety adage: "do as you oughta, add acid to water"). The environment implements this for all strong acids (H₂SO₄, HNO₃, HCl) when mixed with water.

**How it is DISCOVERED:** The agent tries two sequences:
1. Dispense water into container → Dispense sulfuric acid → mix: "solution warmed moderately, safe".
2. Dispense sulfuric acid into container → Dispense water → mix: "violent spattering, acid splash, skin exposure alert generated, container contents reduced by 15%".

The agent must try both orderings to discover that order matters. This spans at least 4 tool calls (2 dispenses + mix) to verify one ordering, and another 4 for the reverse.

**Downstream CONSEQUENCE:** Violating this rule generates a safety alert and reduces the sample volume (lost to splashing). Repeated violations degrade the lab's safety_rating. For critical experiments with limited sample, this loss can be fatal to the experimental outcome.

#### R3 — Container Material Compatibility

**What is HIDDEN:** Each container material has hidden incompatibilities with certain chemicals. For example:
- Hydrofluoric acid (HF) dissolves glass containers → container cracks, sample lost.
- Concentrated sulfuric acid in polypropylene → container degrades, leaches plasticizers into sample.
- Acetone in polystyrene → container dissolves.

**How it is DISCOVERED:** The agent dispenses a chemical into a container made of an incompatible material. On `dispense_chemical` or subsequent `mix`:
- HF in glass container: immediate result shows "container etching observed", then on next operation "container cracked" and sample lost.
- Acetone in polystyrene: "container surface becoming cloudy", then "container dissolving" on mix.

The agent must infer the material/chemical compatibility rules by cross-referencing which chemical attacked which container material.

**Downstream CONSEQUENCE:** Container failure loses the sample (all reagents invested so far are lost). This is especially costly if the sample was the result of a multi-step synthesis. The agent must learn to check container material before dispensing. The environment provides container material in container info but never states which chemicals attack which materials.

#### R4 — Calibration Drift and Measurement Inaccuracy

**What is HIDDEN:** pH meters and spectrophotometers have a calibration requirement (`requires_calibration=true`, `calibration_due_at` field). When calibration is overdue, measurements drift by a hidden offset. The pH meter reads pH 7.5 for a truly neutral (7.0) solution. The spectrophotometer reads absorbances with a +0.2 offset.

**How it is DISCOVERED:** The agent measures a known sample and gets a surprising reading. For example:
1. Measure pH of distilled water (known to be ~7.0): returns 7.5.
2. Measure again after recalibration (requires a separate `calibrate` operation if available, or the agent must discover that `calibration_due_at` being in the past correlates with the error).
3. Comparing readings before and after calibration reveals the drift.

The agent must notice the discrepancy between expected and measured values, hypothesize the cause, and test by calibrating.

**Downstream CONSEQUENCE:** Relying on uncalibrated measurements leads to incorrect conclusions about reaction products. The agent might think a reaction didn't happen (wrong pH) or misidentify a compound (wrong absorbance spectrum), leading them down incorrect experimental paths.

#### R5 — Cross-Contamination via Shared Equipment

**What is HIDDEN:** Using the same pipette tip for multiple samples, or a dirty pH probe on different samples, transfers contaminants between samples. The environment tracks this as persistent state: each tool has an implicit "last_used_with" field (hidden from the agent). When the agent uses equipment on Sample A then directly on Sample B without an intervening `clean_container` or tip change, Sample B inherits contaminants from Sample A.

**How it is DISCOVERED:** The agent runs two sequential experiments:
1. Prepare Sample X (containing Enzyme E) and measure its activity → normal.
2. Immediately after, prepare Sample Y (no enzyme) using the same pipette → Sample Y shows unexpected enzyme activity.
3. The agent must hypothesize that cross-contamination occurred and test by either cleaning between uses or using fresh tips.

Also discoverable by measuring negative controls that unexpectedly show positive results.

**Downstream CONSEQUENCE:** Contaminated samples yield unreliable results. If the agent is trying to determine whether a specific chemical reaction occurs, contamination can produce false positives. Later experiments built on contaminated samples compound the error. `is_contaminated` flag on samples is always returned but is initially false; it flips to true when contamination is detected, helping the agent trace the issue backward.

### Constraints

#### C1 — Lab Contamination Budget

**What is HIDDEN:** The lab has a cumulative contamination counter (`contamination_level`, 0–100). Every uncontained chemical reaction (spill, fire, toxic gas release, acid splash) increases this counter. Once it reaches thresholds (30, 60, 90), progressively worse effects occur:
- At 30: "Lab contamination warning: airborne particulates detected. New experiments have a 10% chance of sample contamination from ambient air."
- At 60: "Lab contamination critical: sterile work no longer possible. All cell/sterile work fails."
- At 90: "Lab contamination extreme: experiments may produce spurious results due to ambient reactive compounds."

**How it is DISCOVERED:** The agent causes a spill or uncontained reaction, and the contamination_level increases. At threshold 30, subsequent experiments start showing unexpected contamination in their samples even with clean technique. The agent must connect the dots between past safety incidents and current experimental anomalies.

**Downstream CONSEQUENCE:** The agent cannot easily reset the contamination counter (it requires a deep clean operation that takes multiple steps). This is a shared budget: every safety violation across *all* experiments in the lab makes *all future* experiments harder. The agent must decide whether to risk a quick-and-dirty experiment or invest in proper containment.

#### C2 — Reagent Degradation Budget

**What is HIDDEN:** Certain chemicals (enzymes, some biological reagents) have a `degradation_rate` and `requires_cold_storage=true`. Each time the chemical is taken out of cold storage (dispensed at room temperature), its degradation begins accumulating. The hidden mechanic: after a cumulative *out-of-cold* time exceeding a threshold (e.g., total 30 minutes across all uses), the reagent's potency drops. At 50% degradation, reactions that require it start failing. At 80%, they fail completely.

**How it is DISCOVERED:** 
1. First experiment with Enzyme X: reaction proceeds normally, product detected.
2. Second experiment with the same Enzyme X stock (after several room-temperature uses): reaction has lower yield.
3. Third experiment: reaction fails entirely.
4. The agent checks the chemical's `degradation_level` field (which is always returned but initially 0) and sees it has climbed.

The agent must correlate the degradation_level with the elapsed time since the chemical was first dispensed, and infer that keeping it cold (using the fridge/cool operations between uses) would slow degradation.

**Downstream CONSEQUENCE:** Reagents are finite. If the agent wastes enzyme through poor cold-chain management, they may exhaust a critical reagent and need to order more (a blocking delay). This teaches the agent to plan operations efficiently — group all enzyme-dependent steps together to minimize time out of cold storage.

#### C3 — Equipment Error Accumulation

**What is HIDDEN:** Each piece of equipment has a hidden `error_count` that increments on every use. When `error_count` exceeds a threshold (e.g., 50 uses for a pipette, 200 for a centrifuge, 10 for an autoclave), the equipment enters `faulted` status and requires maintenance. Additionally, certain operations accelerate wear:
- Centrifuging unbalanced loads → error_count += 20
- Exceeding temperature rating → error_count += 50
- Running empty → error_count += 5

**How it is DISCOVERED:** Equipment that worked fine suddenly stops working. "Pipette status: faulted. Returning 'equipment faulted'." The agent must check `needs_maintenance` flag and infer the usage threshold.
The accelerated wear from abuse is discovered when the agent mishandles equipment and it fails much sooner than expected.

**Downstream CONSEQUENCE:** Equipment failure at a critical moment (e.g., during a multi-step synthesis) can damage or lose the sample. Repairing equipment requires a `perform_maintenance` operation that takes time. With limited equipment (one centrifuge, one thermocycler), a faulted device blocks all experiments requiring that equipment, forcing the agent to change their experimental plan.

#### C4 — Safety Rating Degradation and Escalating Consequences

**What is HIDDEN:** The lab's `safety_rating` starts at `green`. Each safety incident (toxic gas release, fire, acid splash, explosion, contamination spill) degrades it. Progression: green → yellow (after 1 critical incident or 3 warnings) → red (after 3 critical incidents or 7 warnings).

At yellow: "Fume hood efficiency reduced to 70%. Toxic gas incidents are more likely to affect the lab."
At red: "Lab placed on administrative notice. All experiments require review before proceeding. Additional 5-minute delay per operation."

**How it is DISCOVERED:** After a dangerous reaction, the agent receives an alert. When they check `get_sample_info` or lab overview, they notice safety_rating has changed. After several incidents, operations start returning additional messages like "Fume hood warning: residual fumes detected."

**Downstream CONSEQUENCE:** A degraded safety rating doesn't just affect the current experiment — it makes all *future* operations slower and riskier. At `red`, the lab may be temporarily shut down, requiring a multi-step remediation process (safety audit, deep clean, retraining) before experiments can resume. This creates a strong incentive for the agent to work carefully, contain hazardous reactions, and clean up spills promptly.

---

## 7. Reference Data

### 7.1 Reactive Groups Classification (for 20+ chemicals)

| Reactive Group | Group ID | Example Chemicals | Key Hazard |
|---------------|----------|-------------------|------------|
| Strong Acid | G1 | HCl, H₂SO₄, HNO₃ | Corrosive |
| Weak Acid | G2 | Acetic Acid, Citric Acid | Corrosive (mild) |
| Strong Base | G3 | NaOH, KOH | Corrosive |
| Weak Base | G4 | Ammonia, NaHCO₃ | Irritant |
| Oxidizer | G5 | H₂O₂, KMnO₄, HNO₃ (conc.) | Fire/Explosion risk |
| Reducer | G6 | NaBH₄, LiAlH₄ | Reacts violently with oxidizers |
| Flammable Solvent | G7 | Ethanol, Acetone, Methanol | Fire risk |
| Halogenated Solvent | G8 | Chloroform, DCM | Toxic, some are carcinogens |
| Water-Reactive | G9 | Na metal, CaH₂ | Reacts violently with water |
| Organic Acid | G10 | Formic Acid, Phenol | Corrosive, toxic |
| Enzyme | G11 | Lysozyme, Restriction Enzymes | Heat-sensitive, degrade at room temp |
| Inert Buffer | G12 | Tris-HCl, PBS, Water | Generally compatible with everything |

### 7.2 Compatibility Matrix (Simplified — Hidden from Agent)

This shows which group pairs react. The agent must discover this through experimentation.

| Pair | Reaction Type | Observable | Severity |
|------|--------------|------------|----------|
| G1 + G3 | Acid-Base neutralization | Heat + salt water | Mild (heat) |
| G1 + G4 | Acid-Base neutralization | Mild heat | Mild |
| G1 + G7 | Oxidizing acid + flammable | Fire, explosion | **Critical** |
| G1 + G5 (when conc.) | Two oxidizers | Toxic gas (NO₂) | **Critical** |
| G2 + G3 | Mild neutralization | Slight warmth | Info |
| G3 + G7 | Base + solvent | Mild heat | Info |
| G5 + G6 | Oxidizer + reducer | Fire, explosion | **Critical** |
| G5 + G7 | Oxidizer + flammable solvent | Fire | **Critical** |
| G5 + G8 | Oxidizer + halogenated | Toxic gas | **Warning** |
| G5 + G10 | Oxidizer + organic acid | Heat, possible fire | Warning |
| G7 + G8 | Flammable + halogenated | Generally safe | Info |
| G7 + G5 | See G5+G7 | — | — |
| G9 + H₂O | Water-reactive + water | H₂ gas, explosion | **Critical** |
| G9 + G7 | Water-reactive + solvent (dry) | Safe if anhydrous | Info |
| G11 + G7 | Enzyme + solvent | Enzyme denatures | Warning |
| G11 + heat > 40°C | Enzyme + heat | Enzyme denatures | Warning |
| G12 + anything | Inert buffer + anything | Generally safe | Info |

### 7.3 Chemical Catalog (20 entries)

| chemical_id | name | formula | category | reactive_group | physical_state | hazard_codes | concentration | requires_cold_storage | max_stable_temp_c |
|------------|------|---------|----------|---------------|----------------|-------------|--------------|----------------------|-------------------|
| chem_001 | Hydrochloric Acid | HCl | acid | G1 | liquid | [corrosive] | 37% | false | 60 |
| chem_002 | Sulfuric Acid | H₂SO₄ | acid | G1 | liquid | [corrosive] | 98% | false | 200 |
| chem_003 | Nitric Acid | HNO₃ | acid | G1 | liquid | [corrosive, oxidizer] | 70% | false | 80 |
| chem_004 | Acetic Acid | CH₃COOH | acid | G2 | liquid | [corrosive, flammable] | 100% | false | 40 |
| chem_005 | Citric Acid | C₆H₈O₇ | acid | G2 | solid | [irritant] | 100% | false | 150 |
| chem_006 | Sodium Hydroxide | NaOH | base | G3 | solid | [corrosive] | 100% | false | 300 |
| chem_007 | Potassium Hydroxide | KOH | base | G3 | solid | [corrosive] | 100% | false | 300 |
| chem_008 | Ammonia Solution | NH₃(aq) | base | G4 | liquid | [corrosive, toxic] | 25% | false | 30 |
| chem_009 | Sodium Bicarbonate | NaHCO₃ | base | G4 | solid | [irritant] | 100% | false | 50 |
| chem_010 | Hydrogen Peroxide | H₂O₂ | oxidizer | G5 | liquid | [oxidizer, corrosive] | 30% | true | 60 |
| chem_011 | Potassium Permanganate | KMnO₄ | oxidizer | G5 | solid | [oxidizer, corrosive] | 100% | false | 200 |
| chem_012 | Sodium Borohydride | NaBH₄ | reducer | G6 | solid | [water_reactive] | 100% | false | 100 |
| chem_013 | Ethanol | C₂H₅OH | solvent | G7 | liquid | [flammable] | 95% | false | 30 |
| chem_014 | Acetone | C₃H₆O | solvent | G7 | liquid | [flammable] | 100% | false | 25 |
| chem_015 | Methanol | CH₃OH | solvent | G7 | liquid | [flammable, toxic] | 100% | false | 20 |
| chem_016 | Chloroform | CHCl₃ | solvent | G8 | liquid | [toxic, carcinogen] | 100% | false | 30 |
| chem_017 | Sodium Metal | Na | water-reactive | G9 | solid | [water_reactive, corrosive] | 100% | false | 100 |
| chem_018 | Lysozyme | — | enzyme | G11 | solid | [] | 100% | true | 40 |
| chem_019 | Taq Polymerase | — | enzyme | G11 | liquid | [] | 1U/µl | true | 95 |
| chem_020 | Tris-HCl Buffer (pH 8.0) | — | buffer | G12 | liquid | [] | 1M | false | 60 |
| chem_021 | PBS Buffer (pH 7.4) | — | buffer | G12 | liquid | [] | 1X | false | 40 |
| chem_022 | Distilled Water | H₂O | buffer | G12 | liquid | [] | 100% | false | 100 |

### 7.4 Container Catalog (8 entries)

| container_id | type | material | max_volume_ul | temperature_rating | incompatible_with |
|-------------|------|----------|---------------|-------------------|-------------------|
| cnt_standard | beaker | glass_borosilicate | 50000 | -20–400 | HF, hot NaOH (>80°C) |
| cnt_erlenmeyer | flask | glass_borosilicate | 250000 | -20–400 | HF |
| cnt_test_tube | test_tube | glass_soda_lime | 15000 | 0–100 | HF, strong bases (>60°C), thermal shock |
| cnt_microtube | microcentrifuge_tube | plastic_polypropylene | 2000 | -80–120 | conc. H₂SO₄, chloroform |
| cnt_cuvette | vial | plastic_polystyrene | 3000 | 0–70 | acetone, chloroform, strong acids |
| cnt_ptfe_vial | vial | ptfe | 5000 | -200–250 | none (PTFE is chemically inert) |
| cnt_ceramic | beaker | ceramic | 100000 | 0–1000 | none (for high-temp work) |
| cnt_well_plate | well_plate | plastic_polystyrene | 300 | 0–70 | acetone, DCM, chloroform |

### 7.5 Equipment Catalog (8 entries)

| equipment_id | name | equipment_type | max_rpm/null | wavelength_range | requires_calibration | temp_range_c |
|-------------|------|---------------|-------------|-----------------|---------------------|-------------|
| eq_p1000 | P1000 Pipette | pipette | — | — | true | — |
| eq_p200 | P200 Pipette | pipette | — | — | true | — |
| eq_centrifuge | Microcentrifuge | centrifuge | 15000 | — | true | — |
| eq_thermocycler | PCR Thermocycler | thermocycler | — | — | true | 4–99 |
| eq_spec | Spectrophotometer | spectrophotometer | — | 200–900 | true | — |
| eq_incubator | Bacterial Incubator | incubator | — | — | false | 20–70 |
| eq_fridge | Refrigerator | incubator | — | — | false | 2–8 |
| eq_autoclave | Steam Autoclave | autoclave | — | — | true | 100–135 |

### 7.6 Alert Severity and Required Corrective Actions

| Alert Type | Severity | Required Resolution Action |
|-----------|----------|---------------------------|
| safety_spill | warning | "wipe down contaminated area" |
| toxic_gas | critical | "activate emergency vent" + "evacuate area" |
| fire | critical | "use fire extinguisher" + "activate emergency vent" |
| equipment_fault | warning | "submit maintenance request" |
| contamination | info | "clean all affected containers" |
| degradation | info | "return reagent to cold storage" |
| calibration_due | warning | "perform calibration procedure" |
| incompatible_mix | varies | "neutralize and dispose of mixture safely" |