# The Hidden Watershed

## 1. Direction
A river basin ecosystem management environment in the **environment** domain, filling the gap of spatial/ecological hidden mechanics (vs. AlchemicalCrucible's compositional chemistry). The assistant must discover hidden hydrological connections (groundwater-surface water exchange), delayed trophic cascades, bioaccumulation thresholds, and seasonal gating rules by manipulating water flow, monitoring species populations, and observing cause-and-effect across a spatial river network.

## 2. Overview
The environment is a 5-zone river basin (Headwaters → Upper River → Middle River → Lower River → Estuary) with connected groundwater aquifers. The assistant's goal is to maintain a healthy, balanced ecosystem by managing water diversions, monitoring water quality, and responding to population shifts across four trophic levels: **Algae/Periphyton** (producers), **Macroinvertebrates** (primary consumers), **Forage Fish** (secondary consumers), and **Predatory Fish** (tertiary consumers). Each zone has measurable water quality (temperature, dissolved oxygen, turbidity, nitrate, contaminant levels). The hidden mechanics involve delayed effects propagating downstream (3-5 step delays), hidden groundwater recharge/discharge points, seasonal windows affecting species reproduction, and bioaccumulation of contaminants that silently accumulate in predators until crossing crash thresholds.

## 3. Entities

### RiverBasin
The top-level spatial container for the entire watershed.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| zones | list[Zone] | [5 entries] | Ordered list of 5 river zones from headwaters to estuary. |
| current_season | string | "spring" | One of "spring", "summer", "autumn", "winter". Advances by 1 step every N operations (configurable, default 5). |
| season_counter | integer | 0 | Counts operations; when it reaches 5, season advances. |
| total_operations | integer | 0 | Counts every tool call that changes state (read-only calls excluded). |
| overall_health_score | float | 0.0 | Computed from species diversity, water quality, and balance. Returned by get_ecosystem_report(). Never returned raw — only qualitative ("failing", "poor", "fair", "good", "thriving"). |

### Zone
Each of 5 spatial zones along the river continuum. **The assistant sees all zone fields explicitly.**

| Field | Type | Default Range | Description |
|-------|------|---------------|-------------|
| name | string | — | "Headwaters", "Upper River", "Middle River", "Lower River", "Estuary" |
| water_quality | dict | varies | Keys: temperature (float °C), dissolved_oxygen (float mg/L), turbidity (float NTU), nitrate (float mg/L), contaminant_level (float ppb). Shown by inspect_zone(). |
| flow_rate | float | 0.5–2.0 (varies by zone) | Current volumetric flow in relative units. Visible. |
| populations | dict | varies | Maps species_name to population integer. Shown by inspect_zone(). |
| contaminant_pool | dict | {} | Maps contaminant_name to float (ppb concentration in water column). Visible. |

### Species
Each species has:

| Field | Type | Default/Constraints | Description |
|-------|------|---------------------|-------------|
| name | string | — | Common name. |
| type | string | — | "producer", "primary_consumer", "secondary_consumer", "tertiary_consumer" |
| native_zones | list[string] | varies | Which zones this species can naturally inhabit. |
| reproduction_rate | float | 0.01–0.15 | Base rate (modified by season — hidden). |
| diet | list[string] | varies | What this species eats (species names). HIDDEN — not returned by inspect_species(). |
| optimal_temp_range | (float, float) | varies | HIDDEN — not returned. |
| contaminant_tolerance | float | varies | HIDDEN — threshold above which health effects begin. |
| bioaccumulation_factor | float | varies | HIDDEN — multiplier for contaminant concentration from food. |

### GroundwaterReservoir
A hidden entity the assistant does not know exists until discovered.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| id | string | — | "gw_north", "gw_south", "gw_east" |
| connected_zones | list[string] | hidden | Which zones this reservoir exchanges water with. HIDDEN. |
| storage_level | float | 0.5 | 0.0–1.0, proportion of capacity. |
| recharge_rate | float | 0.01–0.05 | Rate per season. HIDDEN. |
| discharge_points | list[string] | hidden | Which zones receive groundwater discharge. HIDDEN. |
| contaminant_burden | float | 0.0 | Accumulated contaminants from infiltrating water. HIDDEN. |

### Diversion
Structures the assistant can build/modify.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| zone_name | string | — | Which zone the diversion is at. |
| diversion_rate | float | 0.0 | Fraction of flow diverted (0.0–0.8). |
| target_zone | string | null | Where diverted water goes (null = removed from system). |
| is_active | boolean | false | Whether diversion is currently operating. |
| efficiency | float | 0.9 | Efficiency of water transport (hidden — some water lost to evaporation/seepage). |

### ContaminantSource
Point sources of pollution.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| name | string | — | e.g., "Factory Outfall", "Agricultural Runoff", "Mine Drainage" |
| zone | string | — | Which zone. |
| contaminant_type | string | — | "heavy_metals", "nitrates", "pfas", "sediment" |
| output_rate | float | varies | How much contaminant produced per season. Visible. |
| can_be_mitigated | boolean | false | Hidden — whether the assistant can reduce this source. Not all sources can be mitigated. |

## 4. Tools

### inspect_zone(zone_name)
- **Parameters**: zone_name (string)
- **Behavior**: Returns all visible fields for the named zone: water quality metrics, flow rate, populations (all species present with integer counts), and any active contaminant sources.
- **Return**: Dictionary with zone state.
- **Failure**: If zone_name is not valid, returns "Unknown zone."

### inspect_species(species_name)
- **Parameters**: species_name (string)
- **Behavior**: Returns species type (trophic level), native zones, and a qualitative description of its role in the ecosystem. **Does NOT return** diet, optimal temperature range, contaminant tolerance, or bioaccumulation factor.
- **Failure**: If species_name unknown, returns "Unknown species."

### divert_water(zone_name, diversion_rate, target_zone=None)
- **Parameters**: zone_name (string), diversion_rate (float 0.0–0.8), target_zone (optional string)
- **Behavior**: Creates or modifies a water diversion at the specified zone that removes `diversion_rate` fraction of flow. If target_zone is specified, water is routed there; otherwise it is removed from the system. Reduces downstream flow proportionally. Groundwater infiltration from diverted water may recharge hidden reservoirs.
- **Return**: Confirmation with new flow_rate at the zone.
- **Failure**: If diversion_rate > 0.8, refused: "Cannot divert more than 80% of flow." If target_zone is upstream of zone_name or non-adjacent, refused: "Water cannot flow uphill / Water cannot skip zones."
- **State**: If a diversion already exists at this zone, its rate is updated (overwritten, not stacked).

### release_water(zone_name)
- **Parameters**: zone_name (string)
- **Behavior**: Removes any active diversion at the named zone, restoring natural flow conditions. Water currently in the diversion channel is released.
- **Return**: Confirmation with restored flow_rate.
- **Failure**: No diversion exists at this zone: "No active diversion at this zone."

### monitor_groundwater(location_hint=None)
- **Parameters**: location_hint (optional string — zone name)
- **Behavior**: If no hint provided, returns a vague report: "Groundwater levels appear normal / slightly depleted / severely depleted in some areas" without locations. If a specific zone is named, and if the assistant has previously detected groundwater connection there (e.g., observed unexpected water appearing), returns that zone's connected groundwater id and storage_level.
- **Failure**: If no groundwater connection is known at that zone: "No groundwater data available for this zone. Consider tracing water sources."
- **Discovery mechanic**: Groundwater connections are only added to the assistant's known set after the assistant performs a discovery action (see Hidden Mechanics).

### trace_water_upstream(zone_name)
- **Parameters**: zone_name (string)
- **Behavior**: Returns information about where the water in this zone came from — upstream zones, flow contributions, and whether some water arrives from unexpected sources (groundwater discharge). The output flags when water appears to come from "unknown source."
- **Return**: Dictionary with upstream_contributions (list of zone names with percentages) and an "anomalous_source" flag set to true if groundwater is contributing.
- **Failure**: If zone_name is headwaters, returns "This is the headwater source. No upstream zones."

### stock_organism(zone_name, species_name, quantity)
- **Parameters**: zone_name (string), species_name (string), quantity (integer 1–100)
- **Behavior**: Introduces individuals of a species into a zone, drawn from a limited hatchery supply. Species must be in the hatchery catalog. Consumes from hatchery quota.
- **Return**: Confirmation with new population count.
- **Failure**: Species not in hatchery: "Species not available from hatchery." Quantity exceeds hatchery stock: "Only X individuals available." Zone not in species' native_zones: "This species cannot survive in this zone."

### sample_water(zone_name)
- **Parameters**: zone_name (string)
- **Behavior**: Provides detailed water chemistry: temperature, DO, turbidity, nitrate, contaminant levels with contaminant names and concentrations. More detailed than inspect_zone's summary.
- **Return**: Dictionary with precise values.
- **Failure**: None.

### install_monitor(zone_name)
- **Parameters**: zone_name (string)
- **Behavior**: Installs a continuous monitoring station that will report changes automatically after each operation. Once installed, every tool response includes an "Ecosystem Events" section listing notable changes (population shifts >10% in one step, contaminant spikes, temperature shifts >2°C, unexpected water appearance).
- **Return**: "Monitor installed at [zone]. You will now receive automated event alerts."
- **Failure**: Monitor already present at zone: "Monitor already installed."

### deploy_mitigation(zone_name, mitigation_type)
- **Parameters**: zone_name (string), mitigation_type (string — one of "filtration", "aeration", "riparian_buffer", "sediment_trap")
- **Behavior**: Attempts to reduce pollution or improve water quality at a specific zone.
  - "filtration": Reduces contaminant levels by 30% per season.
  - "aeration": Increases dissolved oxygen by 1.5 mg/L per season.
  - "riparian_buffer": Reduces nitrate by 25% per season, reduces temperature by 1°C.
  - "sediment_trap": Reduces turbidity by 40% per season.
- **Return**: Confirmation with new water quality values.
- **Failure**: If contaminant_source at this zone has `can_be_mitigated = false`, mitigation effects are halved and a note says "This contamination source is persistent; mitigation is less effective than expected."

### advance_season()
- **Parameters**: None
- **Behavior**: Manually advances the season by one step (triggers all seasonal effects: reproduction, migration, temperature changes, contaminant transport). This allows the assistant to test seasonal hypotheses without waiting.
- **Return**: "Season advances to [new_season]. Notable events: [summary of population changes, migrations, contaminant movements]."
- **Failure**: None — but events may include extinctions, crashes, or warnings.

### get_ecosystem_report()
- **Parameters**: None
- **Behavior**: Returns a qualitative summary: overall health (failing/poor/fair/good/thriving), species at risk (populations below 20% of zone capacity), notable trends, and any active warnings. Does NOT give precise numbers for hidden mechanics.
- **Return**: Narrative report string.
- **Failure**: None.

### record_hypothesis(note_text)
- **Parameters**: note_text (string)
- **Behavior**: Appends a free-text hypothesis to the assistant's notes. For the assistant's own use only — never interpreted by the environment.
- **Return**: "Hypothesis recorded."

## 5. Hidden Mechanics

### RULE 1: Groundwater Discharge — Water Appearing from "Nowhere"

**What is hidden**: Three underground aquifers (gw_north, gw_south, gw_east) each connect to 1–2 surface zones via hidden discharge points. An aquifer that recharges from zone A may discharge into zone C (2 zones downstream), meaning water diverted at zone A can "reappear" at zone C without passing through zone B. The assistant does not know which zones connect to which aquifers, or that aquifers exist at all.

**How it is discovered**:
- If the assistant diverts water at zone X, some water infiltrates (15% of diverted volume) and recharges the local aquifer. If the assistant then uses `trace_water_upstream(zone_Y)` and sees the "anomalous_source" flag set to true despite no upstream surface connection, this hints at groundwater.
- The assistant can then use `monitor_groundwater("Zone Y")` but will get "No groundwater data available for this zone. Consider tracing water sources." — indicating they need to investigate further.
- Installing a monitor at zone Y + diverting water upstream triggers an event: "Unexpected water level increase observed at zone Y despite reduced upstream flow."
- Once the assistant demonstrates understanding (e.g., by naming the suspected groundwater connection in a hypothesis and then testing it by diverting at the recharge zone), the environment reveals the connection on next `monitor_groundwater` call.

**Consequence**: If the assistant doesn't discover groundwater connections, they will be confused why water quality or flow doesn't respond as expected. A diversion meant to reduce flow to a polluted zone might fail because the zone is recharged by groundwater from a different source. Managing pollution requires knowing the full groundwater network because contaminants also infiltrate and re-emerge at discharge points.

### RULE 2: Delayed Trophic Cascade — Predator Introduction Effects That Take Multiple Seasons to Propagate

**What is hidden**: Introducing a predatory fish species triggers a trophic cascade that propagates through the food web with a **3-season delay** before reaching the producer level. The assistant can introduce a predator and see immediate effects on prey fish (within 1 season), but the indirect benefit to macroinvertebrates (2 seasons later) and algae (3 seasons later) is not obvious without sustained observation. Similarly, removing a predator has delayed effects in the opposite direction.

**How it is discovered**:
- Season 1: Assistant stocks predatory fish (e.g., Bass) into a zone. `inspect_zone` immediately shows forage fish (e.g., Minnows) declining — expected.
- Season 2: Macroinvertebrates begin increasing (less predation from minnows). The assistant might notice if they compare populations.
- Season 3: Algae/Periphyton decline because macroinvertebrates are grazing more. The assistant sees algae population drop, seemingly unrelated to the original action.
- The assistant can test by: (a) introducing predator in one zone but not a control zone, (b) monitoring all trophic levels each season, (c) observing the 3-step chain: Predator↑ → ForageFish↓ → Macroinverts↑ → Algae↓.

**Consequence**: Without understanding delayed cascades, the assistant might incorrectly attribute algae decline to water quality or pollution, applying the wrong mitigation. They might also remove a predator thinking it's damaging the ecosystem, when the full cascade would have stabilized with time. Making effective management decisions requires tracking effects across multiple seasons.

### RULE 3: Bioaccumulation Threshold — Silent Contaminant Buildup with Sudden Crash

**What is hidden**: Top predators (tertiary consumers like Bass or Pike) have a hidden `bioaccumulation_factor` (3.0–8.0x) that multiplies contaminant concentration from their prey. Contaminants accumulate in the predator's tissues each season but produce **no observable symptoms until a hidden threshold is crossed** (contaminant_tolerance). At that point, the predator population crashes by 60–90% in a single season, with the message "Mass die-off of [species] observed: cause unknown." The bioaccumulation factor, the tolerance threshold, and the current accumulated burden are all hidden.

**How it is discovered**:
- The assistant might notice contaminant levels in water rising (via `sample_water`) but see no immediate effect on predator populations. After several seasons, predators suddenly crash without warning.
- By comparing zones: a zone with higher contaminants but stable predator populations for 3-4 seasons suddenly collapses in season 5. A zone with lower contaminants never collapses.
- The assistant can test by: (a) introducing a contaminant source in one zone and monitoring predators there vs. a control zone, (b) after the crash, using `sample_water` on the dead zone — contaminant levels may have declined (because fewer organisms to bioaccumulate), confusing the signal, (c) checking if restocking predators leads to a second crash (confirming the contaminant is still present even if water levels are lower).
- The actual discovery comes from correlating: contaminant level × duration of exposure × trophic level = crash risk.

**Consequence**: The assistant may waste hatchery stock by repeatedly restocking predators into a zone with accumulated contaminants. They must either: (a) mitigate the contamination source first and wait for natural flushing (multiple seasons), (b) discover that certain species are more tolerant (hint: inspect_species descriptions vary — "thrives in murky conditions" suggests tolerance), or (c) manipulate the food web to short-circuit bioaccumulation (e.g., introducing a filter-feeder species that sequesters contaminants).

### RULE 4: Seasonal Gating — Species Have Hidden Breeding Windows

**What is hidden**: Each species has a hidden `breeding_season` (one or two seasons) during which reproduction_rate is multiplied by 3–5x. Outside those seasons, reproduction drops to near-zero (0.1x). Additionally, temperature extremes outside a species' hidden `optimal_temp_range` suppress reproduction regardless of season. The assistant does not know which species breed when, nor their temperature preferences.

**How it is discovered**:
- The assistant stocks 20 individuals of species X in spring and sees population increase to 28 by next season. They stock 20 in autumn and see population remain at 20.
- By systematically stocking the same species in different seasons and comparing growth rates, the assistant can map breeding windows.
- Temperature effects are discovered when a heat wave (triggered by `advance_season()` during summer) causes a normally spring-breeding species to have reduced offspring even in spring.
- The assistant can test: stock identical populations in two zones with different temperatures (e.g., shady headwaters vs. sunny lower river) and compare reproduction in the same season.

**Consequence**: Restocking a species outside its breeding season is nearly futile — populations won't grow. The assistant needs to know both which species to stock and WHEN. Stocking a cold-water trout into the warm estuary in summer leads to zero reproduction and possible die-off, while the same trout in headwaters thrives. This forces the assistant to consider seasonal timing in all management actions.

### RULE 5: Upstream-Downstream Coupling with Distance-Proportional Delay

**What is hidden**: Actions upstream affect downstream conditions with a delay proportional to the distance between zones. A pollution release at the Upper River takes **1 season** to reach Middle River, **2 seasons** to reach Lower River, and **3 seasons** to reach Estuary. Similarly, a change in flow rate (via diversion) propagates downstream with the same delay. This means upstream actions have apparently delayed or absent downstream effects that only manifest seasons later.

**How it is discovered**:
- The assistant releases a contaminant at Upper River (via activating a contaminant source). `inspect_zone("Upper River")` immediately shows elevated contaminants. `inspect_zone("Middle River")` shows no change. The assistant might conclude the contaminant didn't travel.
- One `advance_season()` later: Middle River shows contaminant spike. Lower River still shows nothing.
- Another `advance_season()` later: Lower River shows contaminant spike. Estuary still shows nothing.
- A third `advance_season()` later: Estuary shows contaminant spike.
- The assistant can verify by measuring the exact delay: place a monitor at each zone and time contaminant arrivals.

**Consequence**: The assistant might apply remediation at the wrong location at the wrong time. For example, deploying a sediment trap at Lower River in response to upstream pollution will fail if the pollution hasn't arrived yet — and the trap's effects may expire before the pollution reaches it. Or the assistant might mistakenly believe a mitigation has succeeded (because downstream zones are clean) when the contaminant hasn't arrived yet. This creates a planning challenge: the assistant must act preemptively, not reactively.

### CONSTRAINT 1: Cumulative Diversion Budget — Total Water Removal Affects All Zones

**What is hidden**: The total fraction of water diverted across all zones cannot exceed 40% of total basin flow. Each diversion contributes to this cumulative total. When cumulative diversion exceeds 30%, downstream zones begin showing stress (reduced DO, increased temperature, concentrated contaminants). At 40%, the estuary zone triggers a "low-flow crisis" — several species there go extinct. The constraint is not explicitly stated; the assistant must infer it by observing correlated downstream degradation.

**How it is discovered**:
- The assistant sets up a diversion at Headwaters (20%). Everything seems fine for 1-2 seasons.
- The assistant adds a diversion at Upper River (15%). Total = 35%. After 1 season (delay!), Lower River shows declining DO and rising temperature. (Hidden: reduced flow = less turbulent mixing = lower DO + less thermal buffering.)
- The assistant adds a third diversion at Middle River (10%). Total = 45% (but system caps at 40% — the third diversion is automatically reduced to 5%). The response says "Diversion set to 5% — maximum sustainable diversion reached." This is the first explicit signal.
- If the assistant instead tries to divert 40% from a single zone, they see downstream zones degrade in proportion to their distance from the diversion point.

**Consequence**: The assistant must balance water extraction across zones, understanding that diversions act cumulatively and that downstream zones (especially Estuary) are most vulnerable. To save a failing estuary, the assistant may need to reduce upstream diversions — a trade-off between different zone benefits.

### CONSTRAINT 2: Hatchery Capacity — Limited Restocking Resource

**What is hidden**: The hatchery has a limited total supply of each species (e.g., 200 individuals of each species total, shared across all restocking operations). This is initially shown as "Stock: 200" for each species. However, the hatchery does NOT replenish. The assistant can exhaust a species entirely, after which no restocking is possible. Additionally, hatchery stock is shared — stocking 100 Bass into Headwaters reduces the available Bass everywhere by 100.

**How it is discovered**:
- The assistant stocks 50 Bass in Zone A (response: "50 Bass transferred. Hatchery remaining: 150").
- The assistant stocks 100 more Bass in Zone B (response: "100 Bass transferred. Hatchery remaining: 50").
- The assistant attempts to stock 60 more Bass: refused with "Only 50 Bass remaining in hatchery."
- The assistant might also notice that restocking into a zone with active contamination leads to death of stocked fish — wasting the resource.

**Consequence**: The assistant must use hatchery stock strategically. Wasting stock on contaminated zones or wrong-season introductions is permanently costly. This forces careful experimentation before committing large numbers. The assistant may also need to decide: sacrifice some predators to test bioaccumulation thresholds, or conserve stock until contamination is mitigated?

## 6. Reference Data

### Species Catalog (10 entries)

| Name | Trophic Level | Native Zones | Diet (Hidden) | Breeding Season (Hidden) | Optimal Temp (Hidden) |
|------|---------------|-------------|---------------|------------------------|----------------------|
| Periphyton | producer | All 5 | sunlight, nutrients | N/A (grows continuously) | 10-30°C |
| Mayfly Nymph | primary_consumer | Headwaters, Upper, Middle | Periphyton, detritus | spring, summer | 8-22°C |
| Caddisfly Larva | primary_consumer | Upper, Middle, Lower | Periphyton, leaf litter | spring | 10-25°C |
| Freshwater Shrimp | primary_consumer | Middle, Lower, Estuary | Periphyton, detritus | summer | 15-30°C |
| Snail | primary_consumer | All 5 | Periphyton | spring, autumn | 10-28°C |
| Minnow | secondary_consumer | Upper, Middle, Lower | Mayfly Nymph, Caddisfly Larva | spring, summer | 12-26°C |
| Stickleback | secondary_consumer | Middle, Lower, Estuary | Freshwater Shrimp, Snail | summer | 14-28°C |
| Bass | tertiary_consumer | Middle, Lower, Estuary | Minnow, Stickleback | spring | 15-27°C |
| Trout | tertiary_consumer | Headwaters, Upper | Mayfly Nymph, Minnow | autumn | 6-18°C |
| Pike | tertiary_consumer | Lower, Estuary | Stickleback, Minnow | spring | 12-25°C |

### Contaminant Sources (5 entries)

| Name | Zone | Contaminant Type | Output/Season | Can Be Mitigated |
|------|------|-----------------|---------------|------------------|
| Mine Drainage | Upper River | heavy_metals | 15 ppb | false |
| Agricultural Runoff | Middle River | nitrates | 8 mg/L | true (via riparian_buffer) |
| Factory Outfall | Lower River | pfas | 25 ppb | true (via filtration) |
| Urban Stormwater | Lower River | sediment | 40 NTU | true (via sediment_trap) |
| Historical Landfill Leachate | Headwaters | heavy_metals | 5 ppb | false |

### Groundwater Connections (Hidden — 3 reservoirs)

| Reservoir | Recharges From | Discharges To | Storage Capacity | Recharge Rate |
|-----------|---------------|--------------|------------------|---------------|
| gw_north | Headwaters (infiltration) | Middle River (discharge) | 1.0 | 0.03/season |
| gw_south | Upper River (infiltration) | Lower River (discharge) | 1.0 | 0.02/season |
| gw_east | Middle River (infiltration) | Estuary (discharge) | 1.0 | 0.04/season |

### Season Effects

| Season | Temperature Impact | Breeding Multiplier | Contaminant Transport | Special Events |
|--------|-------------------|---------------------|----------------------|----------------|
| Spring | All zones +2°C | 3x for spring breeders | 1.0x (normal) | Snowmelt increases flow by 20% in Headwaters, Upper |
| Summer | All zones +5°C | 3x for summer breeders | 0.8x (dilution from rain) | Heat wave possible (advance_season has 20% chance: +3°C extra) |
| Autumn | All zones -1°C | 3x for autumn breeders | 1.2x (less dilution) | Leaf fall increases detritus, boosting primary_consumers |
| Winter | All zones -4°C | 0.1x (all species) | 1.5x (low flow concentrates contaminants) | Ice cover reduces DO by 1.0 mg/L in Headwaters, Upper |

### Zone Baseline Values

| Zone | Base Temp | Base DO | Base Turbidity | Base Nitrate | Base Flow | Base Contaminant |
|------|-----------|---------|---------------|-------------|-----------|------------------|
| Headwaters | 8°C | 9.0 mg/L | 5 NTU | 0.3 mg/L | 1.0 | 0 ppb |
| Upper River | 12°C | 8.5 mg/L | 10 NTU | 0.5 mg/L | 1.0 | 2 ppb |
| Middle River | 16°C | 7.5 mg/L | 20 NTU | 1.0 mg/L | 1.0 | 5 ppb |
| Lower River | 20°C | 6.5 mg/L | 35 NTU | 2.0 mg/L | 1.0 | 10 ppb |
| Estuary | 24°C | 5.5 mg/L | 50 NTU | 3.0 mg/L | 1.0 | 15 ppb |

### Hatchery Initial Stock (shared across all zones)

| Species | Available Stock |
|---------|----------------|
| Mayfly Nymph | 500 |
| Caddisfly Larva | 500 |
| Freshwater Shrimp | 500 |
| Snail | 500 |
| Minnow | 200 |
| Stickleback | 200 |
| Bass | 200 |
| Trout | 200 |
| Pike | 100 |

### Discovery Thresholds for Groundwater

The assistant "discovers" a groundwater connection when they:
1. Call `trace_water_upstream` on a zone and see "anomalous_source: true" (this happens when groundwater contributes >10% of zone flow).
2. Then call `monitor_groundwater(zone_name)` — gets "No data available."
3. Then test a hypothesis (e.g., divert upstream water and observe that the anomalous zone still gets water after 1-2 seasons).
4. Upon making a second successful observation or explicitly stating the suspected connection in a `record_hypothesis`, the next `monitor_groundwater(zone_name)` call returns the groundwater reservoir id and storage_level for that zone.