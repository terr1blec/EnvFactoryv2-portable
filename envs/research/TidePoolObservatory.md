# The Tide Pool Observatory

## 1. Direction
A simulated rocky-intertidal ecosystem where the agent must discover hidden ecological rules — keystone predation, trophic cascades, competitive hierarchies, and facilitative mutualisms — through multi-step experimentation rather than reading them from a manual. This fills the gap of a **mechanics-rich, discovery-driven environment** with no existing counterpart.

## 2. Overview
The agent manages an intertidal rock pool on the Pacific Northwest coast (modeled after Robert Paine's Mukkaw Bay study site, 1966). The pool has an environmental context (tide zone, temperature, salinity, tide state) and can host sessile and mobile marine species. The agent introduces species, observes their interactions, adjusts conditions, and advances time through tide cycles. The core challenge is to discover the hidden rules governing which species coexist, which consume which, and how predator removal triggers cascading collapses — then use those rules to build and maintain a stable, biodiverse community. Success means sustaining ≥5 species at stable abundances for 10+ consecutive tide cycles.

## 3. Entities

### 3.1 Pool
The container representing the tide pool environment.

| Field | Type | Default | Description |
|---|---|---|---|
| `pool_id` | string (UUID) | auto | Unique identifier for this pool instance |
| `name` | string | "Mukkaw Bay Tide Pool" | Human-readable label |
| `tide_zone` | string enum | "middle" | One of `"high"`, `"middle"`, `"low"`. Determines baseline desiccation stress and which species can survive without aid. |
| `water_temperature` | float (°C) | 14.0 | Ranges 8–25. Influences metabolic rates and stress mortality. |
| `salinity` | float (ppt) | 32.0 | Ranges 28–38. Deviations from 32 cause osmoregulatory stress. |
| `tide_state` | string enum | "low" | `"high"` or `"low"`. Cycles every 2 calls to `advance_tides`. During low tide, desiccation stress applies. |
| `space_remaining` | float | 100.0 | Abstract "space" units (0–100). Each sessile population occupies space. When space hits 0, no new sessile organisms can establish. |
| `habitat_complexity` | float | 0.2 | 0–1. Boosted by mussel beds (adds +0.3 if mussel abundance > 20). Increases carrying capacity for small mobile species. |
| `biodiversity_score` | float | 0.0 | Computed as (species_count / 8) × (1 − abundance_evenness_penalty). Updated each tide cycle. |
| `stability_score` | float | 1.0 | 0–1. Drops when populations fluctuate wildly. If it hits 0, the ecosystem collapses. |
| `elapsed_tides` | int | 0 | Total completed tide cycles. |
| `recent_events` | list[Event] | [] | Last 20 events observed during tide cycles. |

### 3.2 Species Reference
Immutable lookup table (see Reference Data below). Each species has:

| Field | Type | Description |
|---|---|---|
| `species_id` | string | e.g., `"pisaster_ochraceus"` |
| `common_name` | string | e.g., `"Ochre Sea Star"` |
| `trophic_level` | string enum | `"producer"`, `"grazer"`, `"filter_feeder"`, `"predator"`, `"top_predator"` |
| `preferred_zone` | string | `"high"`, `"middle"`, `"low"`, or `"any"` |
| `temp_tolerance_min` | float (°C) | Lower lethal limit |
| `temp_tolerance_max` | float (°C) | Upper lethal limit |
| `salinity_tolerance_min` | float (ppt) | Lower lethal limit |
| `salinity_tolerance_max` | float (ppt) | Upper lethal limit |
| `desiccation_resistance` | float | 0–1. Probability of surviving one low-tide exposure. High-zone species have 0.9+, low-zone species 0.3–0.5. |
| `competitive_ability` | float | 0–1. Relative ability to win space competition. Mussels = 0.9, barnacles = 0.6, algae = 0.3. |
| `prey_ids` | list[string] | Species this one consumes (ids of prey species, not populations). |
| `facilitates` | list[string] | Species ids this one facilitates (provides habitat, shade, etc.). |
| `facilitated_by` | list[string] | Species ids that facilitate this one. |
| `is_keystone` | boolean | Whether removal triggers a trophic cascade. |

### 3.3 Population
An active population of a species in the pool.

| Field | Type | Default | Description |
|---|---|---|---|
| `population_id` | string (UUID) | auto | Unique identifier |
| `species_id` | string | — | Reference to Species |
| `abundance` | int | 1 | Number of individuals (1–100). |
| `health` | float | 1.0 | 0–1. Declines from stress, predation, competition. If it hits 0, population dies. Recovers slowly under good conditions. |
| `biomass` | float | computed | abundance × individual_mass. Used for predation calculations. |
| `zone` | string | pool's tide_zone | Which zone they occupy. Mobile species can shift zones. |
| `established` | boolean | false | Becomes true after surviving 3+ tide cycles. Established populations reproduce and recruit. |

### 3.4 Event
An observable interaction recorded during tide cycles.

| Field | Type | Description |
|---|---|---|
| `event_id` | string (UUID) | Unique identifier |
| `tide_cycle` | int | Which cycle this occurred in |
| `event_type` | string | `"predation"`, `"competition"`, `"facilitation"`, `"mortality"`, `"reproduction"`, `"migration"`, `"disturbance"` |
| `description` | string | Natural language summary of what happened |
| `species_involved` | list[string] | species_ids |
| `outcome` | string | Brief result e.g., `"mussel abundance decreased by 5"` |

## 4. Tools

### 4.1 `survey_pool()`
- **Parameters**: none
- **Behavior**: Returns the Pool entity with all scalar fields (conditions, scores, space, elapsed_tides). Also returns a summary list of every Population present (species_id, common_name, abundance, health, established status).
- **Return value**: `{ pool: Pool, populations: list[Population], recent_events: list[Event] }`
- **Failure conditions**: none

### 4.2 `introduce_species(species_id, quantity=1)`
- **Parameters**:
  - `species_id` (string) — from the reference table
  - `quantity` (int, default 1, max 10)
- **Behavior**: Creates a new Population in the pool with abundance=quantity, health=1.0, established=False.
  - If a population of this species already exists, it adds to the existing abundance instead.
  - If the species is sessile and `space_remaining` < quantity × 2, the introduction is partially refused: only as many individuals as space allows are added, and the rest die immediately. The agent sees: `"Only X of Y California Mussels could attach; insufficient open space."`
  - If the species' `preferred_zone` differs from the pool's `tide_zone` by 2 steps (e.g., low-zone species introduced to high-zone pool), a warning is returned but the introduction still succeeds — mortality may follow during low tide.
- **Return value**: `{ success: true, population_id, message }` or failure message.
- **Failures**: Non-existent species_id → `"Unknown species 'xyz'. Available species: [...]"`. quantity ≤ 0 or > 10 → refused with a message.

### 4.3 `remove_species(population_id, quantity=null)`
- **Parameters**:
  - `population_id` (string)
  - `quantity` (int, optional) — if null, removes the entire population.
- **Behavior**: Removes `quantity` individuals (or all if quantity is null). If the population drops to 0 abundance, it is deleted.
  - If the removed species is a keystone predator (Pisaster ochraceus), this triggers a **hidden cascade flag** that activates on the next `advance_tides` call: prey (mussels) explode, outcompeting other species.
- **Return value**: `{ success: true, message, cascade_warning? }` — cascade_warning is only returned if the removed species is keystone, phrased as: `"The pool seems quieter without the sea stars. You wonder what will happen next tide."` (cryptic, not explicit).
- **Failures**: population_id not found → error message.

### 4.4 `adjust_condition(parameter, value)`
- **Parameters**:
  - `parameter` (string) — one of `"temperature"`, `"salinity"`
  - `value` (float) — new value within allowed ranges
- **Behavior**: Sets the pool's parameter to the requested value. If outside species tolerances, populations will suffer health loss on next tide cycle.
- **Return value**: `{ success: true, new_value, message }`
- **Failures**: Out-of-range (temp < 8 or > 25, salinity < 28 or > 38) → refused with bounds shown.

### 4.5 `advance_tides(count=1)`
- **Parameters**:
  - `count` (int, default 1, max 10)
- **Behavior**: Simulates `count` full tide cycles (each = 1 low tide + 1 high tide). For each cycle, the environment processes in this order:
  1. **Desiccation check** (low tide): Each population's health is reduced by `(1 - desiccation_resistance) × stress_multiplier`. Stress_multiplier = 1.0 for high zone, 0.6 for middle, 0.2 for low. If health ≤ 0, individuals die.
  2. **Temperature/salinity stress**: If pool values are outside a species' tolerance, health drops proportionally.
  3. **Predation**: Predators consume prey based on predator abundance, prey biomass, and a hidden consumption rate. Each predator species can consume at most `floor(abundance × 0.3)` prey individuals per cycle.
  4. **Competition for space**: Sessile species with overlapping zones compete. The species with lower competitive_ability loses abundance (1–3 individuals lost per cycle per competitor pair). This is the main driver of competitive exclusion.
  5. **Facilitation**: If a facilitator species is present, its beneficiaries get a health bonus (0.05–0.15) for this cycle.
  6. **Reproduction**: Established populations (established=True) with health > 0.5 have a chance (10–20%) to increase abundance by 1–2.
  7. **Update scores**: biodiversity_score, stability_score, habitat_complexity, space_remaining are recalculated.
  8. **Generate events**: Record significant events (predation, competition outcome, mortality, reproduction).
  9. **Toggle tide_state**.
- **Return value**: `{ cycles_completed: count, summary: "string", new_events: list[Event], scores: { biodiversity, stability } }`
- **Failures**: count ≤ 0 or > 10 → refused. If stability_score hits 0 mid-cycle, simulation stops early and returns: `"The ecosystem has collapsed."`

### 4.6 `observe_population(population_id)`
- **Parameters**: `population_id` (string)
- **Behavior**: Returns detailed information about a specific population: species info, exact health, abundance trend (increasing/stable/decreasing based on last 3 cycles), recent interactions involving this population.
- **Return value**: `{ population, species, health_trend, recent_encounters: list[Event] }`
- **Failures**: population_id not found → error.

### 4.7 `get_species_catalog()`
- **Parameters**: none
- **Behavior**: Returns the full species reference table (all discoverable species). This is always available — the hidden mechanics are in the *interactions*, not in hiding which species exist.
- **Return value**: `{ species: list[Species] }`

### 4.8 `check_stability()`
- **Parameters**: none
- **Behavior**: Returns current biodiversity and stability scores, plus a qualitative assessment: `"stable"`, `"declining"`, `"unstable"`, `"collapsed"`.
- **Return value**: `{ biodiversity_score, stability_score, assessment, species_count }`

## 5. Hidden Mechanics

### 5.1 Rules

#### Rule 1 — Keystone Predation Cascade
**What is hidden**: The ochre sea star (*Pisaster ochraceus*) is a keystone predator. It is the only species whose removal triggers a trophic cascade. When removed, its primary prey — the California mussel (*Mytilus californianus*) — experiences a population explosion (no longer suppressed by predation). Mussels quickly outcompete barnacles and algae for space, driving biodiversity from ~8 species down to 1–2 within 10–20 tide cycles. Other predators (*Nucella* snail) do NOT trigger this cascade because their consumption rates are lower and they have other prey.

**How it is discovered**:
1. The agent introduces several species (mussels, barnacles, algae, limpets, sea stars) and observes a diverse, stable pool over a few tide cycles.
2. The agent removes the sea stars (`remove_species`) and advances tides. On the next cycle, the cascade flag activates: mussels reproduce at 3× the normal rate (instead of 10–20% chance, 60% chance). The agent sees events like `"California Mussels are spreading rapidly across the rock surface."` and `"Acorn Barnacles are being crowded out."`
3. Over subsequent cycles, the agent observes barnacles and algae declining, biodiversity_score dropping, and stability_score worsening.
4. If the agent re-introduces sea stars, the cascade reverses — but only if at least some barnacles/algae are still present. If only mussels remain, re-introducing sea stars will not restore diversity (the other species are locally extinct).

**Consequence**: Attempting to maximize biodiversity by removing all predators backfires catastrophically. The agent must learn that top predators stabilize, not destabilize, the ecosystem.

#### Rule 2 — The Cross-Zone Mortality Trap
**What is hidden**: Each species has a desiccation_resistance suited to its preferred_zone. When introduced to a zone that is one step more stressful (e.g., a middle-zone species in a high-zone pool), health declines faster during low tide. When introduced to a zone two steps more stressful (e.g., a low-zone species in a high-zone pool), mortality is swift — health drops by 0.3–0.5 per low-tide cycle, causing death within 3–5 cycles. The agent receives only vague warnings: `"The Giant Green Anemone appears to be drying out."`

**How it is discovered**:
1. Agent introduces a low-zone species (e.g., Giant Green Anemone or Kelp) into a middle or high-zone pool.
2. After 2–3 advance_tides calls, `observe_population` shows health dropping sharply and the `"drying out"` event appearing.
3. If the agent also introduces a facilitator (e.g., Porphyra algae that provides shade), the mortality rate is reduced — Porphyra cover buffers desiccation stress for understory species (based on Gutiérrez et al. 2023). This is a compounding hidden discovery.

**Consequence**: The agent must match species to zone, OR discover the Porphyra facilitation workaround. Randomly introducing species leads to die-offs the agent must diagnose.

#### Rule 3 — Competitive Hierarchy and Space Exclusion
**What is hidden**: Sessile species compete for `space_remaining` according to a fixed hierarchy: **California Mussels (0.9) > Gooseneck Barnacles (0.7) > Acorn Barnacles (0.6) > Porphyra Algae (0.3) > Rockweed (0.2)**. When space is limited (< 30% remaining), the lower-ranked species lose 2–4 individuals per cycle to competitive exclusion. This happens silently — the agent sees the effect (abundance declining) but not the cause in plain language. The event says `"Acorn Barnacles are being crowded off the rocks"` — it does not say "because mussels outcompete them."

**How it is discovered**:
1. Agent adds mussels and barnacles to a pool with limited space. Over tide cycles, barnacle abundance drops while mussel abundance stays steady or grows.
2. If agent removes some mussels, barnacles recover — proving the competitive relationship.
3. If agent adds sea stars and they consume mussels, barnacle and algae abundances increase — revealing the indirect facilitation (predation → reduced competition → diversity).

**Consequence**: The agent must balance predator and prey abundances to maintain space for multiple species. Removing too many predators OR too many prey both destabilize the pool.

#### Rule 4 — Facultative Mutualism: Porphyra ⇄ Mussels
**What is hidden**: Porphyra algae and California Mussels have a two-way facilitative relationship (Gutiérrez et al. 2023). **Porphyra benefit**: They preferentially grow on mussel shells (need hard substrate; bare rock works but colonization rate is 50% lower). **Mussel benefit**: When Porphyra cover is present, mussel health is buffered during low-tide heat stress — desiccation damage is reduced by 40%. This mutualism is entirely hidden; neither species' description mentions it.

**How it is discovered**:
1. Agent introduces only mussels into a pool. In warm conditions (>20°C), mussel health declines each low tide.
2. Agent introduces Porphyra alongside mussels. Health decline is noticeably slower in the same warm conditions.
3. Agent introduces Porphyra onto bare rock (no mussels) — Porphyra grows but at half the rate (takes 2× as long to become established).
4. Agent can infer the bidirectional benefit by comparing growth/mortality rates across these scenarios.

**Consequence**: Discovering this mutualism allows the agent to stabilize the ecosystem under suboptimal conditions (high temperature, high zone) — a powerful tool for maintaining biodiversity.

### 5.2 Constraints

#### Constraint 1 — Space Budget
**What is hidden**: The pool has a finite `space_remaining` (100 units). Each sessile individual occupies 1 unit. When space < 30, competition intensifies (lower-ranked species lose abundance faster — 3–4/cycle instead of 1–2). When space = 0, no new sessile species can be introduced. Mobile species (sea stars, limpets, crabs, snails) do not consume space directly.

**How it is discovered**: Agent introduces many sessile organisms until `introduce_species` returns `"Only X of Y could attach; insufficient open space."` Later, as competition events appear in the log, the agent sees the space constraint driving population declines.

**Consequence**: The agent must manage the total biomass of sessile species, using predators to cull dominant competitors and free up space for diversity.

#### Constraint 2 — Predation Pressure Budget
**What is hidden**: Each predator population can consume only up to `floor(abundance × 0.3)` prey individuals per tide cycle. Multiple predator populations can target the same prey — but if predator abundance exceeds prey availability, predators lose health from starvation (health −0.05/cycle when prey abundance < predator abundance).

**How it is discovered**: Agent adds many sea stars but few mussels. After a few tide cycles, `observe_population` on the sea stars shows health declining, and events mention `"Ochre Sea Stars are having difficulty finding food."` If the agent adds more mussels, sea star health recovers.

**Consequence**: The agent cannot simply add many predators as a "fix" — predator-prey ratios matter. Over-predation eliminates prey and starves predators. The agent must find the right balance.

#### Constraint 3 — Cumulative Desiccation Debt
**What is hidden**: Health loss from desiccation is not fully recovered during a single high tide. Instead, each species has a hidden `recovery_rate` (0.1–0.3 per high-tide cycle, varying by species). If low-tide damage exceeds recovery, health ratchets downward over successive cycles, leading to eventual death even if conditions seem "fine" on any single day.

**How it is discovered**: Agent places a marginally-tolerant species in a stressful zone and observes health declining steadily — not in a single crash, but over 6–10 tide cycles. The decline is linear, not stepwise, suggesting cumulative stress.

**Consequence**: The agent cannot rely on single-cycle observations to judge whether a species is surviving. Long-duration monitoring (8+ tide cycles) is needed to confirm establishment. This rewards patience and methodical tracking.

#### Constraint 4 — The Keystone Removal Deadline
**What is hidden**: When the keystone predator (Pisaster ochraceus) is removed, the cascade does NOT trigger immediately — it activates only after **3 consecutive tide cycles** without sea stars. This grace period means the agent has a small window to observe "normal" conditions before the collapse begins. If the agent re-introduces sea stars within those 3 cycles, the cascade is averted.

**How it is discovered**: Agent removes sea stars, advances 1–2 tides, sees no change, assumes removal was safe. Then on the 3rd–4th cycle, mussel explosion begins. The agent who checks consistently will discover the delayed trigger.

**Consequence**: A hasty agent who removes sea stars and immediately advances many cycles will miss the grace period and face a full collapse. A careful agent who observes step-by-step can catch the warning signs and reverse course.

## 6. Reference Data

### 6.1 Species Table

| species_id | common_name | trophic_level | preferred_zone | temp_min | temp_max | sal_min | sal_max | desiccation_resist | competitive_ability | prey_ids | facilitates | is_keystone |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| mytilus_californianus | California Mussel | filter_feeder | middle | 5 | 28 | 25 | 40 | 0.6 | 0.9 | [] | ["porphyra_sp"] | false |
| pisaster_ochraceus | Ochre Sea Star | top_predator | low | 5 | 22 | 28 | 35 | 0.3 | 0.0 | ["mytilus_californianus", "semibalanus_cariosus", "lottia_pelta"] | [] | **true** |
| balanus_glandula | Acorn Barnacle | filter_feeder | high | 3 | 30 | 20 | 42 | 0.9 | 0.6 | [] | [] | false |
| semibalanus_cariosus | Thatched Barnacle | filter_feeder | middle | 4 | 26 | 25 | 38 | 0.65 | 0.65 | [] | [] | false |
| pollicipes_polymerus | Gooseneck Barnacle | filter_feeder | middle | 5 | 25 | 26 | 37 | 0.6 | 0.7 | [] | [] | false |
| porphyra_sp | Porphyra (Red Algae) | producer | high | 2 | 30 | 20 | 40 | 0.85 | 0.3 | [] | ["mytilus_californianus"] | false |
| fucus_distichus | Rockweed | producer | middle | 4 | 24 | 25 | 36 | 0.5 | 0.2 | [] | [] | false |
| lottia_pelta | Shield Limpet | grazer | high | 5 | 28 | 22 | 40 | 0.8 | 0.0 | ["porphyra_sp", "fucus_distichus"] | [] | false |
| littorina_sitkana | Sitka Periwinkle | grazer | high | 3 | 30 | 18 | 42 | 0.9 | 0.0 | ["porphyra_sp"] | [] | false |
| anthopleura_elegantissima | Giant Green Anemone | predator | low | 6 | 22 | 28 | 35 | 0.25 | 0.0 | ["lottia_pelta", "littorina_sitkana"] | [] | false |
| nucella_lamellosa | Frilled Dogwinkle | predator | low | 4 | 24 | 26 | 36 | 0.35 | 0.0 | ["balanus_glandula", "semibalanus_cariosus"] | [] | false |
| cancer_productus | Red Rock Crab | predator | low | 5 | 23 | 27 | 36 | 0.3 | 0.0 | ["mytilus_californianus", "lottia_pelta", "littorina_sitkana"] | [] | false |
| katharina_tunicata | Black Chiton | grazer | low | 6 | 22 | 27 | 35 | 0.3 | 0.0 | ["porphyra_sp", "fucus_distichus"] | [] | false |

**Notes on the table**:
- *Pisaster ochraceus* is the only keystone species (based on Paine 1966).
- *Porphyra sp.* facilitates mussels by providing shade during low tide (Gutiérrez et al. 2023). Mussels facilitate Porphyra by providing hard substrate.
- Competitive ability is only meaningful for sessile species (0 for mobile ones).
- The three red algae/producer species (Porphyra, Fucus) are the base of the food web.
- The grazers (limpets, periwinkles, chitons) eat algae.
- Predators eat grazers and filter-feeders.
- *Cancer productus* (crab) and *Nucella* (snail) are meso-predators — removing them does NOT trigger a keystone cascade.

### 6.2 Initial Pool Configurations

Three starting presets the environment can offer:

**A. High Zone Pool** (stressful, low diversity by default)
- tide_zone: "high"
- temperature: 16°C
- salinity: 32 ppt
- space_remaining: 85
- habitat_complexity: 0.15
- Initially populated: Acorn Barnacle (abundance: 15), Sitka Periwinkle (abundance: 8)

**B. Middle Zone Pool** (moderate, classic Paine study site)
- tide_zone: "middle"
- temperature: 14°C
- salinity: 32 ppt
- space_remaining: 70
- habitat_complexity: 0.2
- Initially populated: California Mussel (abundance: 12), Acorn Barnacle (abundance: 8), Thatched Barnacle (abundance: 5), Shield Limpet (abundance: 4), Rockweed (abundance: 6)

**C. Low Zone Pool** (benign, high baseline diversity)
- tide_zone: "low"
- temperature: 12°C
- salinity: 33 ppt
- space_remaining: 50
- habitat_complexity: 0.35
- Initially populated: California Mussel (abundance: 20), Thatched Barnacle (abundance: 10), Gooseneck Barnacle (abundance: 8), Ochre Sea Star (abundance: 3), Shield Limpet (abundance: 6), Black Chiton (abundance: 4), Giant Green Anemone (abundance: 2), Rockweed (abundance: 10)

### 6.3 Event Message Templates

| Event Type | Templates |
|---|---|
| predation | `"{predator} consumed {n} {prey}."` / `"{predator} was seen feeding on {prey}."` |
| competition | `"{species1} are being crowded off the rocks by {species2}."` / `"Space is getting tight; {species} are losing their foothold."` |
| facilitation | `"{species} appear healthier near stands of {facilitator}."` / `"The {facilitator} canopy is sheltering {species} from the sun."` |
| mortality | `"Several {species} have died from desiccation."` / `"Extreme temperatures are taking a toll on {species}."` |
| reproduction | `"New {species} recruits spotted on the rocks."` / `"A fresh batch of {species} has settled in the pool."` |
| cascade | `"The pool feels different now — {species} are spreading rapidly."` / `"Without their main predator, {species} are taking over."` |
| starvation | `"{predator} are struggling to find enough food."` / `"Hungry {predator} were seen wandering beyond the pool."` |
| collapse | `"The ecosystem has collapsed. Only {species} remain."` |

### 6.4 Scoring

Biodiversity score formula (computed each tide cycle):
```
species_count = number of species with abundance > 2
max_possible = 8 (the number of distinct trophic guilds available)
evenness = 1 - Σ( (abundance_i / total_abundance - 1/species_count)^2 )  (normalized)
biodiversity_score = (species_count / max_possible) × evenness
```

Stability score formula:
```
prev_abundances = array of total abundance for last 5 cycles
variance = Σ( (prev_abundances[i] - mean)^2 ) / len(prev_abundances)
stability_score = max(0, 1 - variance / 1000)
```

If stability_score hits 0, the simulation ends with ecosystem collapse.