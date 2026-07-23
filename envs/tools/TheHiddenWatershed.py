"""
TheHiddenWatershed — A river basin ecosystem simulation environment.

5-zone river network (Headwaters → Upper River → Middle River → Lower River → Estuary)
with hidden groundwater hydrology, delayed trophic cascades, bioaccumulation thresholds,
seasonal breeding windows, and upstream-downstream propagation delays.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
#  Pydantic v2 schema models
# ---------------------------------------------------------------------------

class Species(BaseModel):
    """A species in the ecosystem with visible and hidden attributes."""
    name: str = Field(..., description="Common name of the species.")
    type: str = Field(..., description="Trophic level: producer, primary_consumer, secondary_consumer, tertiary_consumer.")
    native_zones: List[str] = Field(..., description="Zones this species can naturally inhabit.")
    reproduction_rate: float = Field(default=0.05, ge=0.0, le=0.5, description="Base reproduction rate.")
    diet: List[str] = Field(default_factory=list, description="Species names this species consumes (HIDDEN).", exclude=True)
    optimal_temp_range: List[float] = Field(default_factory=lambda: [5.0, 30.0],
                                            description="[low, high] optimal temp range (HIDDEN).", exclude=True)
    contaminant_tolerance: float = Field(default=50.0, ge=0.0,
                                         description="Threshold above which health effects begin (HIDDEN).", exclude=True)
    bioaccumulation_factor: float = Field(default=1.0, ge=0.0,
                                          description="Multiplier for contaminant concentration from food (HIDDEN).", exclude=True)
    breeding_seasons: List[str] = Field(default_factory=list,
                                        description="Seasons when reproduction is boosted (HIDDEN).", exclude=True)
    hatchery_stock: int = Field(default=0, ge=0, description="Number available in hatchery, shared across all zones.")

    model_config = {"extra": "forbid"}


class GroundwaterReservoir(BaseModel):
    """An underground aquifer with hidden connections to surface zones."""
    id: str = Field(..., description="Identifier: gw_north, gw_south, gw_east.")
    connected_zones: List[str] = Field(default_factory=list,
                                       description="Zones this reservoir exchanges water with (HIDDEN).", exclude=True)
    storage_level: float = Field(default=0.5, ge=0.0, le=1.0, description="Proportion of capacity (0.0-1.0).")
    recharge_rate: float = Field(default=0.03, ge=0.0, description="Recharge rate per season (HIDDEN).", exclude=True)
    discharge_points: List[str] = Field(default_factory=list,
                                        description="Zones receiving groundwater discharge (HIDDEN).", exclude=True)
    contaminant_burden: float = Field(default=0.0, ge=0.0,
                                      description="Accumulated contaminant concentration (HIDDEN).", exclude=True)

    model_config = {"extra": "forbid"}


class Diversion(BaseModel):
    """A water diversion structure at a zone."""
    zone_name: str = Field(..., description="Zone where diversion is located.")
    diversion_rate: float = Field(default=0.0, ge=0.0, le=0.8, description="Fraction of flow diverted (0.0-0.8).")
    target_zone: Optional[str] = Field(default=None, description="Where diverted water goes; null = removed from system.")
    is_active: bool = Field(default=False, description="Whether the diversion is operating.")
    efficiency: float = Field(default=0.9, ge=0.0, le=1.0, description="Efficiency of water transport (HIDDEN).", exclude=True)

    model_config = {"extra": "forbid"}


class ContaminantSource(BaseModel):
    """A point source of pollution."""
    name: str = Field(..., description="Name of the source, e.g. Factory Outfall.")
    zone: str = Field(..., description="Zone where source is located.")
    contaminant_type: str = Field(..., description="Type: heavy_metals, nitrates, pfas, sediment.")
    output_rate: float = Field(..., ge=0.0, description="Amount produced per season (visible).")
    can_be_mitigated: bool = Field(default=False, description="Whether mitigation is fully effective (HIDDEN).", exclude=True)

    model_config = {"extra": "forbid"}


class TransitEffect(BaseModel):
    """An upstream effect propagating downstream with a delay."""
    type: str = Field(..., description="Type: 'flow' or 'contaminant'.")
    target_zone: str = Field(..., description="Zone this effect will arrive at.")
    amount: float = Field(..., description="Magnitude of the effect.")
    contaminant_type: Optional[str] = Field(default=None, description="Contaminant type if relevant.")
    contaminant_name: Optional[str] = Field(default=None, description="Contaminant name if relevant.")
    remaining_delay: int = Field(..., ge=0, description="Seasons until this effect is applied.")

    model_config = {"extra": "forbid"}


class Zone(BaseModel):
    """A single river zone along the watershed continuum."""
    name: str = Field(..., description="Zone name.")
    water_quality: Dict[str, float] = Field(
        default_factory=lambda: {
            "temperature": 10.0, "dissolved_oxygen": 8.0,
            "turbidity": 20.0, "nitrate": 1.0, "contaminant_level": 0.0
        },
        description="Water quality metrics."
    )
    flow_rate: float = Field(default=1.0, ge=0.0, description="Relative volumetric flow.")
    populations: Dict[str, int] = Field(default_factory=dict, description="Species -> population count.")
    contaminant_pool: Dict[str, float] = Field(default_factory=dict,
                                                description="Contaminant name -> concentration (ppb).")
    mitigation_active: Dict[str, bool] = Field(default_factory=dict, description="Active mitigation types at this zone.")
    mitigation_seasons: Dict[str, int] = Field(default_factory=dict,
                                                description="How many seasons each mitigation has been active.")
    monitor_installed: bool = Field(default=False, description="Whether a continuous monitor is installed.")

    model_config = {"extra": "forbid"}


class RiverBasin(BaseModel):
    """Top-level state container for the entire watershed ecosystem."""
    zones: Dict[str, Zone] = Field(default_factory=dict, description="All zones keyed by name.")
    current_season: str = Field(default="spring", description="Current season.")
    season_counter: int = Field(default=0, ge=0, description="Counts toward automatic season advance.")
    total_operations: int = Field(default=0, ge=0, description="Total state-changing tool calls made.")
    overall_health_score: float = Field(default=0.0, ge=0.0, description="Composite ecosystem health score.")
    species_catalog: Dict[str, Species] = Field(default_factory=dict, description="All species definitions.")
    groundwater_reservoirs: Dict[str, GroundwaterReservoir] = Field(default_factory=dict,
                                                                     description="Hidden groundwater reservoirs.")
    diversions: Dict[str, Diversion] = Field(default_factory=dict, description="Active diversions keyed by zone name.")
    contaminant_sources: Dict[str, ContaminantSource] = Field(default_factory=dict,
                                                               description="All contaminant sources keyed by name.")
    hatchery_stock: Dict[str, int] = Field(default_factory=dict, description="Remaining hatchery stock per species.")
    discovered_groundwater: Dict[str, str] = Field(default_factory=dict,
                                                    description="Zone -> reservoir_id mapping for discovered connections.")
    hypothesis_notes: List[str] = Field(default_factory=list, description="Recorded hypotheses.")
    transit_effects: List[TransitEffect] = Field(default_factory=list,
                                                  description="In-transit upstream-to-downstream propagation effects.")
    previous_populations: Dict[str, Dict[str, int]] = Field(default_factory=dict,
                                                             description="Zone -> species -> pop from previous season.")
    accumulated_burden: Dict[str, Dict[str, float]] = Field(default_factory=dict,
                                                             description="Zone -> species -> accumulated contaminant burden.")
    pending_events: List[str] = Field(default_factory=list,
                                       description="Events to report on next tool call if monitors installed.")

    model_config = {"extra": "forbid"}


DATABASE_SCHEMA = [Species, GroundwaterReservoir, Diversion, ContaminantSource, TransitEffect, Zone, RiverBasin]


# ---------------------------------------------------------------------------
#  Constants
# ---------------------------------------------------------------------------

ZONE_NAMES = ["Headwaters", "Upper River", "Middle River", "Lower River", "Estuary"]
SEASON_CYCLE = ["spring", "summer", "autumn", "winter"]
AUTO_ADVANCE_INTERVAL = 5

ZONE_INDEX = {name: i for i, name in enumerate(ZONE_NAMES)}

# Minimal aliases: only trivial synonyms, NOT distinct species compressed into one.
SPECIES_SYNONYMS = {
    "Algae": "Periphyton",
    "Diatoms": "Periphyton",
}

# Baseline water quality for each zone
ZONE_BASELINES = {
    "Headwaters": {"temperature": 8.0, "dissolved_oxygen": 9.0, "turbidity": 5.0, "nitrate": 0.3, "contaminant_level": 0.0},
    "Upper River": {"temperature": 12.0, "dissolved_oxygen": 8.5, "turbidity": 10.0, "nitrate": 0.5, "contaminant_level": 2.0},
    "Middle River": {"temperature": 16.0, "dissolved_oxygen": 7.5, "turbidity": 20.0, "nitrate": 1.0, "contaminant_level": 5.0},
    "Lower River": {"temperature": 20.0, "dissolved_oxygen": 6.5, "turbidity": 35.0, "nitrate": 2.0, "contaminant_level": 10.0},
    "Estuary": {"temperature": 24.0, "dissolved_oxygen": 5.5, "turbidity": 50.0, "nitrate": 3.0, "contaminant_level": 15.0},
}

# Season effects on temperature
SEASON_TEMP_DELTA = {"spring": 2.0, "summer": 5.0, "autumn": -1.0, "winter": -4.0}

# Special events per season
SEASON_SPECIAL = {
    "spring": "Snowmelt increases flow by 20% in Headwaters and Upper River.",
    "summer": "Heat wave possible (20% chance: +3°C extra).",
    "autumn": "Leaf fall increases detritus, boosting primary consumers.",
    "winter": "Ice cover reduces DO by 1.0 mg/L in Headwaters and Upper River.",
}

# Contaminant transport multiplier per season
SEASON_CONTAM_TRANSPORT = {"spring": 1.0, "summer": 0.8, "autumn": 1.2, "winter": 1.5}

# Breeding multiplier per season (applied on top of species-specific)
SEASON_BREEDING_MULT = {"spring": 1.0, "summer": 1.0, "autumn": 1.0, "winter": 0.1}


def _canonical_species_name(name: str) -> str:
    """Map a synonym to the canonical catalog name. Returns None if unknown."""
    if name in SPECIES_SYNONYMS:
        return SPECIES_SYNONYMS[name]
    # Direct lookup works if it's already canonical
    return name  # caller must verify against catalog


def _canonize_zone_name(name: str) -> str:
    """Map a possibly non-canonical zone name to a canonical ZONE_NAMES entry."""
    if name in ZONE_INDEX:
        return name
    lower = name.lower().replace(" ", "").replace("_", "").replace("-", "")
    for canon in ZONE_NAMES:
        canon_lower = canon.lower().replace(" ", "")
        if lower == canon_lower:
            return canon
    fuzzy_map = {
        "upperreach": "Upper River", "upperreac": "Upper River",
        "upperriver": "Upper River", "upper": "Upper River",
        "midreach": "Middle River", "midriver": "Middle River",
        "mid": "Middle River", "middle": "Middle River",
        "lowerreach": "Lower River", "lowerriver": "Lower River",
        "lower": "Lower River",
        "headwater": "Headwaters", "headwaters": "Headwaters",
        "estuary": "Estuary",
    }
    if lower in fuzzy_map:
        return fuzzy_map[lower]
    return name  # give up


class TheHiddenWatershed:
    """A river basin ecosystem simulation with hidden hydrology and ecology mechanics."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""

        # --- 1. Build canonical zones from baselines ---
        zones = {}
        for name in ZONE_NAMES:
            wq = dict(ZONE_BASELINES[name])
            base_contaminant = wq.get("contaminant_level", 0.0)
            cp = {}
            if base_contaminant > 0:
                cp["background"] = base_contaminant
            zones[name] = Zone(
                name=name,
                water_quality=wq,
                flow_rate=1.0,
                populations={},
                contaminant_pool=cp,
            )

        # --- 2. Seed initial populations with some base organisms ---
        seed_pops = {
            "Headwaters": {"Periphyton": 500, "Mayfly Nymph": 200, "Snail": 100},
            "Upper River": {"Periphyton": 600, "Mayfly Nymph": 150, "Caddisfly Larva": 200, "Minnow": 50},
            "Middle River": {"Periphyton": 700, "Caddisfly Larva": 150, "Freshwater Shrimp": 100, "Snail": 80, "Minnow": 60},
            "Lower River": {"Periphyton": 500, "Freshwater Shrimp": 120, "Snail": 60, "Stickleback": 40},
            "Estuary": {"Periphyton": 400, "Freshwater Shrimp": 80, "Snail": 40, "Stickleback": 30},
        }
        for zone_name, pops in seed_pops.items():
            zones[zone_name].populations = dict(pops)

        # Build initial previous populations
        prev_pops = {}
        for zone_name, zone_obj in zones.items():
            prev_pops[zone_name] = dict(zone_obj.populations)

        species_catalog = _build_species_catalog()
        hatchery_stock = {s.name: s.hatchery_stock for s in species_catalog.values() if s.hatchery_stock > 0}

        # Build initial accumulated burden
        accumulated_burden = {}
        for zone_name in ZONE_NAMES:
            accumulated_burden[zone_name] = {}

        # --- 3. Parse the seed config (may use non-canonical names) ---
        cfg = dict(config)

        # Normalize zone keys in zones dict
        if "zones" in cfg and isinstance(cfg["zones"], dict):
            raw_zones = cfg["zones"]
            canonized = {}
            for raw_key in raw_zones:
                canon = _canonize_zone_name(raw_key)
                if canon in ZONE_INDEX:
                    canonized[canon] = raw_zones[raw_key]
            cfg["zones"] = canonized

        # Normalize transit_effects target_zone
        if "transit_effects" in cfg and isinstance(cfg["transit_effects"], list):
            normalized_effects = []
            for effect in cfg["transit_effects"]:
                if isinstance(effect, dict) and "target_zone" in effect:
                    e = dict(effect)
                    e["target_zone"] = _canonize_zone_name(e["target_zone"])
                    normalized_effects.append(e)
                else:
                    normalized_effects.append(effect)
            cfg["transit_effects"] = normalized_effects

        # Normalize discovered_groundwater keys
        if "discovered_groundwater" in cfg and isinstance(cfg["discovered_groundwater"], dict):
            norm_dg = {}
            for raw_key, val in cfg["discovered_groundwater"].items():
                canon = _canonize_zone_name(raw_key)
                norm_dg[canon] = val
            cfg["discovered_groundwater"] = norm_dg

        # Parse into RiverBasin to leverage validation
        user_config = RiverBasin(**cfg)

        # --- 4. Apply seed zone data onto canonical zones ---
        if user_config.zones:
            for canon_name in ZONE_NAMES:
                seed_zone_data = user_config.zones.get(canon_name)
                if seed_zone_data is None:
                    continue
                zone_obj = zones[canon_name]
                if isinstance(seed_zone_data, dict):
                    for attr, val in seed_zone_data.items():
                        if attr == "water_quality" and isinstance(val, dict):
                            zone_obj.water_quality.update(val)
                        elif attr == "populations" and isinstance(val, dict):
                            zone_obj.populations = _normalize_populations(val, species_catalog)
                        elif attr == "contaminant_pool" and isinstance(val, dict):
                            zone_obj.contaminant_pool.update(_normalize_contaminant_pool(val))
                        elif attr == "flow_rate" and isinstance(val, (int, float)):
                            zone_obj.flow_rate = float(val)
                        elif attr == "monitor_installed" and isinstance(val, bool):
                            zone_obj.monitor_installed = val
                        elif attr == "mitigation_active" and isinstance(val, dict):
                            zone_obj.mitigation_active.update(val)
                        elif attr == "mitigation_seasons" and isinstance(val, dict):
                            zone_obj.mitigation_seasons.update(val)
                elif isinstance(seed_zone_data, Zone):
                    if seed_zone_data.populations:
                        zone_obj.populations = _normalize_populations(seed_zone_data.populations, species_catalog)
                    if seed_zone_data.water_quality:
                        zone_obj.water_quality.update(seed_zone_data.water_quality)
                    if seed_zone_data.contaminant_pool:
                        zone_obj.contaminant_pool.update(
                            _normalize_contaminant_pool(seed_zone_data.contaminant_pool)
                        )
                    if seed_zone_data.flow_rate != 1.0:
                        zone_obj.flow_rate = seed_zone_data.flow_rate
                    if seed_zone_data.monitor_installed:
                        zone_obj.monitor_installed = True
                    zone_obj.mitigation_active.update(seed_zone_data.mitigation_active)
                    zone_obj.mitigation_seasons.update(seed_zone_data.mitigation_seasons)

        # --- 5. Normalize contaminant source zone references ---
        cont_sources = _build_contaminant_sources()
        for src in cont_sources.values():
            src.zone = _canonize_zone_name(src.zone)

        # --- 6. Build final state ---
        self.config = RiverBasin(
            zones=zones,
            current_season=user_config.current_season,
            season_counter=user_config.season_counter,
            total_operations=user_config.total_operations,
            overall_health_score=user_config.overall_health_score,
            species_catalog=species_catalog,
            groundwater_reservoirs=_build_groundwater_reservoirs(),
            contaminant_sources=cont_sources,
            hatchery_stock=hatchery_stock,
            previous_populations=prev_pops,
            accumulated_burden=accumulated_burden,
            discovered_groundwater=user_config.discovered_groundwater,
            hypothesis_notes=user_config.hypothesis_notes,
            transit_effects=user_config.transit_effects,
            pending_events=user_config.pending_events,
        )

    # ------------------------------------------------------------------
    #  Helpers
    # ------------------------------------------------------------------

    def _get_season_index(self, season: str) -> int:
        return SEASON_CYCLE.index(season)

    def _next_season(self, season: str) -> str:
        idx = self._get_season_index(season)
        return SEASON_CYCLE[(idx + 1) % 4]

    def _zone_downstream_zones(self, zone_name: str) -> List[str]:
        idx = ZONE_INDEX[zone_name]
        return ZONE_NAMES[idx + 1:]

    def _zone_upstream_zones(self, zone_name: str) -> List[str]:
        idx = ZONE_INDEX[zone_name]
        return ZONE_NAMES[:idx]

    def _is_valid_zone(self, name: str) -> bool:
        return name in ZONE_INDEX

    def _is_adjacent_downstream(self, source: str, target: str) -> bool:
        s_idx = ZONE_INDEX[source]
        t_idx = ZONE_INDEX[target]
        return t_idx == s_idx + 1

    def _is_downstream(self, source: str, target: str) -> bool:
        return ZONE_INDEX[target] > ZONE_INDEX[source]

    def _compute_cumulative_diversion_rate(self) -> float:
        total = 0.0
        for div in self.config.diversions.values():
            if div.is_active:
                total += div.diversion_rate
        return total

    def _get_contaminant_sources_for_zone(self, zone_name: str) -> List[ContaminantSource]:
        return [s for s in self.config.contaminant_sources.values() if s.zone == zone_name]

    def _qualitative_health(self, score: float) -> str:
        if score < 0.2:
            return "failing"
        elif score < 0.4:
            return "poor"
        elif score < 0.6:
            return "fair"
        elif score < 0.8:
            return "good"
        else:
            return "thriving"

    def _compute_health_score(self) -> float:
        scores = []
        for zone in self.config.zones.values():
            if zone.populations:
                species_count = len(zone.populations)
                ideal_count = 4.0
                diversity = min(1.0, species_count / ideal_count)
            else:
                diversity = 0.0
            wq = zone.water_quality
            do_score = min(1.0, wq.get("dissolved_oxygen", 0) / 9.0)
            turbidity_score = max(0.0, 1.0 - wq.get("turbidity", 0) / 100.0)
            nitrate_score = max(0.0, 1.0 - wq.get("nitrate", 0) / 10.0)
            contaminant_score = max(0.0, 1.0 - wq.get("contaminant_level", 0) / 100.0)
            wq_composite = (do_score + turbidity_score + nitrate_score + contaminant_score) / 4.0
            flow_score = min(1.0, zone.flow_rate / 1.0)
            zone_score = (diversity * 0.3 + wq_composite * 0.4 + flow_score * 0.3)
            scores.append(zone_score)
        if not scores:
            return 0.0
        return sum(scores) / len(scores)

    def _record_event(self, event: str):
        self.config.pending_events.append(event)

    def _collect_events(self) -> List[str]:
        events = list(self.config.pending_events)
        self.config.pending_events.clear()
        return events

    def _should_report_events(self) -> bool:
        return any(z.monitor_installed for z in self.config.zones.values())

    def _increment_operations(self):
        self.config.total_operations += 1
        self.config.season_counter += 1
        if self.config.season_counter >= AUTO_ADVANCE_INTERVAL:
            self.config.season_counter = 0
            self._apply_season_advance()

    def _apply_season_advance(self):
        """Apply all seasonal effects."""
        old_season = self.config.current_season
        new_season = self._next_season(old_season)
        self.config.current_season = new_season

        events = []

        temp_delta = SEASON_TEMP_DELTA.get(new_season, 0.0)

        if new_season == "spring":
            for zn in ["Headwaters", "Upper River"]:
                z = self.config.zones.get(zn)
                if z:
                    z.flow_rate = min(2.0, z.flow_rate * 1.2)
            events.append(SEASON_SPECIAL["spring"])

        elif new_season == "summer":
            rng_seed = self.config.total_operations * 7 + 13
            if (rng_seed % 100) < 20:
                temp_delta += 3.0
                events.append("Heat wave strikes! Temperature increased by an additional 3°C.")
            events.append(SEASON_SPECIAL["summer"])

        elif new_season == "autumn":
            events.append(SEASON_SPECIAL["autumn"])
            for zone in self.config.zones.values():
                for sp_name, pop in list(zone.populations.items()):
                    sp = self.config.species_catalog.get(sp_name)
                    if sp and sp.type == "primary_consumer":
                        zone.populations[sp_name] = int(pop * 1.15) + 1

        elif new_season == "winter":
            for zn in ["Headwaters", "Upper River"]:
                z = self.config.zones.get(zn)
                if z:
                    z.water_quality["dissolved_oxygen"] = max(2.0, z.water_quality["dissolved_oxygen"] - 1.0)
            events.append(SEASON_SPECIAL["winter"])

        for zone in self.config.zones.values():
            base_temp = ZONE_BASELINES[zone.name]["temperature"]
            current = zone.water_quality["temperature"]
            target = base_temp + temp_delta
            zone.water_quality["temperature"] = current + (target - current) * 0.5

        self._process_transit_effects(events)
        self._apply_contaminant_sources(events)
        self._process_groundwater(events)
        self._apply_mitigations()
        self._apply_bioaccumulation(events)
        self._update_populations(events)
        self._apply_flow_effects()
        self._check_diversion_constraints(events)
        self.config.overall_health_score = self._compute_health_score()

        if events:
            summary = "; ".join(events)
            event_msg = f"Season advances to {new_season}. Notable events: {summary}"
        else:
            event_msg = f"Season advances to {new_season}."

        self._record_event(event_msg)

    def _process_transit_effects(self, events: List[str]):
        remaining = []
        for effect in self.config.transit_effects:
            effect.remaining_delay -= 1
            if effect.remaining_delay <= 0:
                zone = self.config.zones.get(effect.target_zone)
                if zone is None:
                    continue
                if effect.type == "flow":
                    zone.flow_rate = max(0.0, zone.flow_rate + effect.amount)
                    if abs(effect.amount) > 0.05:
                        events.append(
                            f"Flow {'increased' if effect.amount > 0 else 'decreased'} by "
                            f"{abs(effect.amount):.2f} at {effect.target_zone} (propagation arrival)."
                        )
                elif effect.type == "contaminant" and effect.contaminant_name:
                    cname = effect.contaminant_name
                    current = zone.contaminant_pool.get(cname, 0.0)
                    zone.contaminant_pool[cname] = max(0.0, current + effect.amount)
                    zone.water_quality["contaminant_level"] = max(
                        0.0, zone.water_quality.get("contaminant_level", 0.0) + effect.amount
                    )
                    if abs(effect.amount) > 0.5:
                        events.append(
                            f"Contaminant '{cname}' {'increased' if effect.amount > 0 else 'decreased'} "
                            f"by {abs(effect.amount):.1f} ppb at {effect.target_zone} (propagation arrival)."
                        )
            else:
                remaining.append(effect)
        self.config.transit_effects = remaining

    def _apply_contaminant_sources(self, events: List[str]):
        transport_mult = SEASON_CONTAM_TRANSPORT.get(self.config.current_season, 1.0)
        for src in self.config.contaminant_sources.values():
            zone = self.config.zones.get(src.zone)
            if zone is None:
                continue
            cname = src.contaminant_type
            amount = src.output_rate * transport_mult
            current = zone.contaminant_pool.get(cname, 0.0)
            zone.contaminant_pool[cname] = current + amount
            zone.water_quality["contaminant_level"] = zone.water_quality.get("contaminant_level", 0.0) + amount
            for down_zone in self._zone_downstream_zones(src.zone):
                delay = ZONE_INDEX[down_zone] - ZONE_INDEX[src.zone]
                self.config.transit_effects.append(TransitEffect(
                    type="contaminant",
                    target_zone=down_zone,
                    amount=amount,
                    contaminant_type=cname,
                    contaminant_name=cname,
                    remaining_delay=delay,
                ))
            for gw in self.config.groundwater_reservoirs.values():
                if src.zone in gw.connected_zones:
                    gw.contaminant_burden += amount * 0.15
            if amount > 0.5:
                events.append(
                    f"Contaminant source '{src.name}' released {amount:.1f} ppb of {cname} at {src.zone}."
                )

    def _process_groundwater(self, events: List[str]):
        for gw in self.config.groundwater_reservoirs.values():
            for zone_name in gw.connected_zones:
                if zone_name not in gw.discharge_points:
                    zone = self.config.zones.get(zone_name)
                    if zone and zone.flow_rate > 0.3:
                        recharge = gw.recharge_rate * (zone.flow_rate / 1.0)
                        for cname, conc in zone.contaminant_pool.items():
                            infiltrate = conc * 0.05 * recharge
                            gw.contaminant_burden += infiltrate
                        gw.storage_level = min(1.0, gw.storage_level + recharge)
            for discharge_zone in gw.discharge_points:
                if gw.storage_level > 0.1:
                    discharge_amount = min(gw.recharge_rate, gw.storage_level * 0.2)
                    zone = self.config.zones.get(discharge_zone)
                    if zone:
                        zone.flow_rate += discharge_amount * 0.3
                        if gw.contaminant_burden > 0.1:
                            cname = "heavy_metals"
                            released_contaminant = gw.contaminant_burden * 0.1
                            current = zone.contaminant_pool.get(cname, 0.0)
                            zone.contaminant_pool[cname] = current + released_contaminant
                            zone.water_quality["contaminant_level"] = (
                                zone.water_quality.get("contaminant_level", 0.0) + released_contaminant
                            )
                            gw.contaminant_burden -= released_contaminant
                            events.append(
                                f"Groundwater discharge from {gw.id} released {released_contaminant:.1f} ppb "
                                f"contaminants into {discharge_zone}."
                            )
                        gw.storage_level = max(0.0, gw.storage_level - discharge_amount)

    def _apply_mitigations(self):
        for zone in self.config.zones.values():
            for mtype, active in list(zone.mitigation_active.items()):
                if not active:
                    continue
                zone.mitigation_seasons[mtype] = zone.mitigation_seasons.get(mtype, 0) + 1
                sources = self._get_contaminant_sources_for_zone(zone.name)
                persistent = any(not s.can_be_mitigated for s in sources)
                effectiveness = 0.5 if persistent else 1.0
                if mtype == "filtration":
                    reduction = 0.30 * effectiveness
                    for cname in list(zone.contaminant_pool.keys()):
                        zone.contaminant_pool[cname] = max(0.0, zone.contaminant_pool[cname] * (1 - reduction))
                    zone.water_quality["contaminant_level"] = sum(zone.contaminant_pool.values())
                elif mtype == "aeration":
                    increase = 1.5 * effectiveness
                    zone.water_quality["dissolved_oxygen"] = min(12.0, zone.water_quality["dissolved_oxygen"] + increase)
                elif mtype == "riparian_buffer":
                    nitrate_reduction = 0.25 * effectiveness
                    zone.water_quality["nitrate"] = max(0.0, zone.water_quality["nitrate"] * (1 - nitrate_reduction))
                    temp_reduction = 1.0 * effectiveness
                    zone.water_quality["temperature"] = max(0.0, zone.water_quality["temperature"] - temp_reduction)
                elif mtype == "sediment_trap":
                    reduction = 0.40 * effectiveness
                    zone.water_quality["turbidity"] = max(0.0, zone.water_quality["turbidity"] * (1 - reduction))
                    for cname in list(zone.contaminant_pool.keys()):
                        if cname in ("sediment", "heavy_metals"):
                            zone.contaminant_pool[cname] = max(0.0, zone.contaminant_pool[cname] * (1 - reduction * 0.5))
                    zone.water_quality["contaminant_level"] = sum(zone.contaminant_pool.values())

    def _apply_bioaccumulation(self, events: List[str]):
        transport_mult = SEASON_CONTAM_TRANSPORT.get(self.config.current_season, 1.0)
        for zone in self.config.zones.values():
            for sp_name, pop in list(zone.populations.items()):
                species = self.config.species_catalog.get(sp_name)
                if species is None or species.type != "tertiary_consumer" or pop <= 0:
                    continue
                water_contaminant = zone.water_quality.get("contaminant_level", 0.0)
                zone_burdens = self.config.accumulated_burden.get(zone.name, {})
                current_burden = zone_burdens.get(sp_name, 0.0)
                baf = species.bioaccumulation_factor
                new_burden = current_burden + (baf * water_contaminant * transport_mult * 0.1)
                zone_burdens[sp_name] = new_burden
                self.config.accumulated_burden[zone.name] = zone_burdens
                tolerance = species.contaminant_tolerance
                if new_burden > tolerance and pop > 5:
                    crash_ratio = 0.6 + (new_burden / tolerance) * 0.3
                    crash_ratio = min(0.9, crash_ratio)
                    new_pop = max(0, int(pop * (1 - crash_ratio)))
                    zone.populations[sp_name] = new_pop
                    zone_burdens[sp_name] = 0.0
                    events.append(
                        f"Mass die-off of {sp_name} observed at {zone.name}: cause unknown. "
                        f"Population dropped from {pop} to {new_pop}."
                    )

    def _update_populations(self, events: List[str]):
        season = self.config.current_season
        for zone in self.config.zones.values():
            if not zone.populations:
                continue
            prev_pops = dict(zone.populations)
            self.config.previous_populations[zone.name] = prev_pops
            # Reproduction phase
            new_pops = dict(zone.populations)
            for sp_name, pop in zone.populations.items():
                species = self.config.species_catalog.get(sp_name)
                if species is None or pop <= 0:
                    continue
                is_breeding = season in species.breeding_seasons
                breeding_mult = 3.0 if is_breeding else 0.1
                temp = zone.water_quality.get("temperature", 20.0)
                opt_low, opt_high = species.optimal_temp_range
                temp_factor = 0.1 if (temp < opt_low or temp > opt_high) else 1.0
                winter_factor = SEASON_BREEDING_MULT.get(season, 1.0)
                contaminant = zone.water_quality.get("contaminant_level", 0.0)
                contaminant_factor = max(0.1, 1.0 - (contaminant / max(1, species.contaminant_tolerance)) * 0.5)
                effective_rate = (species.reproduction_rate * breeding_mult
                                  * temp_factor * winter_factor * contaminant_factor)
                carrying_cap = 1000 if species.type == "producer" else 500
                space = max(0, carrying_cap - pop)
                new_individuals = min(int(pop * effective_rate), space)
                if new_individuals > 0:
                    new_pops[sp_name] = pop + new_individuals
            zone.populations = new_pops
            # Predation phase
            pred_pops = dict(zone.populations)
            tertiary_species = [s for s in pred_pops.keys()
                                if self.config.species_catalog.get(s) and
                                self.config.species_catalog[s].type == "tertiary_consumer"]
            for t_sp_name in tertiary_species:
                t_species = self.config.species_catalog[t_sp_name]
                t_pop = pred_pops.get(t_sp_name, 0)
                if t_pop <= 0:
                    continue
                for prey_name in t_species.diet:
                    prey_species = self.config.species_catalog.get(prey_name)
                    if prey_species is None or prey_species.type not in ("secondary_consumer", "primary_consumer"):
                        continue
                    prey_pop = pred_pops.get(prey_name, 0)
                    if prey_pop <= 0:
                        continue
                    eaten = int(t_pop * 0.05 * min(1.0, prey_pop / max(1, t_pop)))
                    eaten = min(eaten, prey_pop)
                    pred_pops[prey_name] = max(0, pred_pops.get(prey_name, 0) - eaten)
                total_prey_available = sum(pred_pops.get(p, 0) for p in t_species.diet)
                if total_prey_available < t_pop * 0.5:
                    starvation_loss = int(t_pop * 0.1)
                    pred_pops[t_sp_name] = max(0, t_pop - starvation_loss)
            secondary_species = [s for s in pred_pops.keys()
                                 if self.config.species_catalog.get(s) and
                                 self.config.species_catalog[s].type == "secondary_consumer"]
            prev_tertiary = sum(
                pop for sp, pop in self.config.previous_populations.get(zone.name, {}).items()
                if self.config.species_catalog.get(sp) and
                self.config.species_catalog[sp].type == "tertiary_consumer"
            )
            current_tertiary = sum(pred_pops.get(s, 0) for s in tertiary_species)
            secondary_predation_modifier = 1.0
            if prev_tertiary > current_tertiary and prev_tertiary > 0:
                secondary_predation_modifier = 1.0 + (prev_tertiary - current_tertiary) / prev_tertiary * 0.5
            elif current_tertiary > prev_tertiary and current_tertiary > 0:
                secondary_predation_modifier = max(0.5, 1.0 - (current_tertiary - prev_tertiary) / current_tertiary * 0.3)
            for s_sp_name in secondary_species:
                s_species = self.config.species_catalog[s_sp_name]
                s_pop = pred_pops.get(s_sp_name, 0)
                if s_pop <= 0:
                    continue
                for prey_name in s_species.diet:
                    prey_species = self.config.species_catalog.get(prey_name)
                    if prey_species is None or prey_species.type not in ("primary_consumer", "producer"):
                        continue
                    prey_pop = pred_pops.get(prey_name, 0)
                    if prey_pop <= 0:
                        continue
                    eaten = int(s_pop * 0.06 * secondary_predation_modifier * min(1.0, prey_pop / max(1, s_pop)))
                    eaten = min(eaten, prey_pop)
                    pred_pops[prey_name] = max(0, pred_pops.get(prey_name, 0) - eaten)
            primary_species = [s for s in pred_pops.keys()
                               if self.config.species_catalog.get(s) and
                               self.config.species_catalog[s].type == "primary_consumer"]
            prev_secondary = sum(
                pop for sp, pop in self.config.previous_populations.get(zone.name, {}).items()
                if self.config.species_catalog.get(sp) and
                self.config.species_catalog[sp].type == "secondary_consumer"
            )
            current_secondary = sum(pred_pops.get(s, 0) for s in secondary_species)
            primary_grazing_modifier = 1.0
            if current_secondary < prev_secondary:
                primary_grazing_modifier = 1.0 + (prev_secondary - current_secondary) / max(1, prev_secondary) * 0.3
            for p_sp_name in primary_species:
                p_species = self.config.species_catalog[p_sp_name]
                p_pop = pred_pops.get(p_sp_name, 0)
                if p_pop <= 0:
                    continue
                for prey_name in p_species.diet:
                    if prey_name in ("sunlight", "nutrients", "detritus", "leaf litter"):
                        continue
                    prey_species = self.config.species_catalog.get(prey_name)
                    if prey_species is None:
                        continue
                    prey_pop = pred_pops.get(prey_name, 0)
                    if prey_pop <= 0:
                        continue
                    eaten = int(p_pop * 0.08 * primary_grazing_modifier * min(1.0, prey_pop / max(1, p_pop)))
                    eaten = min(eaten, prey_pop)
                    pred_pops[prey_name] = max(0, pred_pops.get(prey_name, 0) - eaten)
            zone.populations = pred_pops

    def _apply_flow_effects(self):
        for zone in self.config.zones.values():
            flow = zone.flow_rate
            if flow < 0.8:
                conc_factor = 1.0 + (0.8 - flow) * 0.5
                zone.water_quality["contaminant_level"] = min(100.0, zone.water_quality["contaminant_level"] * conc_factor)
                zone.water_quality["nitrate"] = min(20.0, zone.water_quality["nitrate"] * conc_factor)
                zone.water_quality["turbidity"] = min(200.0, zone.water_quality["turbidity"] * conc_factor)
            if flow < 0.7:
                do_reduction = (0.7 - flow) * 2.0
                zone.water_quality["dissolved_oxygen"] = max(1.0, zone.water_quality["dissolved_oxygen"] - do_reduction)
            if flow < 0.6:
                temp_shift = (0.6 - flow) * 3.0
                base_temp = ZONE_BASELINES[zone.name]["temperature"]
                if zone.water_quality["temperature"] > base_temp:
                    zone.water_quality["temperature"] = min(40.0, zone.water_quality["temperature"] + temp_shift)

    def _check_diversion_constraints(self, events: List[str]):
        total_diverted = self._compute_cumulative_diversion_rate()
        if total_diverted > 0.30:
            for zone in self.config.zones.values():
                zidx = ZONE_INDEX[zone.name]
                stress_factor = (total_diverted - 0.30) * zidx * 0.5
                if stress_factor > 0.01:
                    zone.water_quality["dissolved_oxygen"] = max(1.0, zone.water_quality["dissolved_oxygen"] - stress_factor * 0.5)
                    zone.water_quality["temperature"] = min(40.0, zone.water_quality["temperature"] + stress_factor * 0.3)
                    zone.water_quality["contaminant_level"] = min(100.0, zone.water_quality["contaminant_level"] + stress_factor * 0.2)
        if total_diverted >= 0.40:
            estuary = self.config.zones.get("Estuary")
            if estuary:
                for sp_name in list(estuary.populations.keys()):
                    species = self.config.species_catalog.get(sp_name)
                    if species and species.type in ("tertiary_consumer", "secondary_consumer"):
                        old_pop = estuary.populations.get(sp_name, 0)
                        if old_pop > 0:
                            loss = int(old_pop * 0.8)
                            estuary.populations[sp_name] = max(0, old_pop - loss)
                            events.append(
                                f"Low-flow crisis at Estuary: {sp_name} population crashed by {loss} individuals."
                            )

    # ------------------------------------------------------------------
    #  Tools
    # ------------------------------------------------------------------

    @tool
    def inspect_zone(self, zone_name: str) -> dict:
        """Return all visible fields for the named zone.

        Args:
            zone_name: Name of the zone to inspect.

        Returns:
            Dictionary with zone state: water quality, flow rate, populations, contaminant sources.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        zone = self.config.zones[canon]
        sources = self._get_contaminant_sources_for_zone(canon)
        source_info = []
        for src in sources:
            source_info.append({
                "name": src.name,
                "contaminant_type": src.contaminant_type,
                "output_rate": src.output_rate,
            })
        result = {
            "zone_name": zone.name,
            "water_quality": dict(zone.water_quality),
            "flow_rate": round(zone.flow_rate, 3),
            "populations": dict(zone.populations),
            "contaminant_pool": dict(zone.contaminant_pool),
            "contaminant_sources": source_info,
        }
        events = self._collect_events()
        if events and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def inspect_species(self, species_name: str) -> dict:
        """Return species type, native zones, and qualitative description.

        Does NOT return diet, optimal temperature range, contaminant tolerance,
        bioaccumulation factor, or breeding seasons.

        Args:
            species_name: Common name of the species.

        Returns:
            Dictionary with visible species info.
        """
        canon = _canonical_species_name(species_name)
        species = self.config.species_catalog.get(canon)
        if species is None:
            return {"error": "Unknown species."}
        descriptions = {
            "Periphyton": "Photosynthetic algae and biofilm forming the base of the food web. Thrives in sunlit, nutrient-rich conditions.",
            "Mayfly Nymph": "Important aquatic insect larvae that graze on periphyton. Sensitive to pollution and low oxygen.",
            "Caddisfly Larva": "Case-building insect larvae that filter-feed on algae and organic matter. Indicator of good water quality.",
            "Freshwater Shrimp": "Scavenging crustaceans that consume detritus and algae. Tolerant of moderate conditions.",
            "Snail": "Slow-moving grazers that keep periphyton in check. Can tolerate a range of conditions.",
            "Minnow": "Small forage fish that feed on insect larvae. Key prey for larger fish.",
            "Stickleback": "Small spine-bearing fish found in warmer, lower waters. Feeds on small invertebrates.",
            "Bass": "Top predator in warmer river zones. Controls forage fish populations.",
            "Trout": "Cold-water predator preferring cool, well-oxygenated headwaters. Sensitive to warming.",
            "Pike": "Ambush predator in lower river and estuary. Requires well-structured habitat.",
        }
        return {
            "name": species.name,
            "type": species.type,
            "native_zones": list(species.native_zones),
            "description": descriptions.get(canon, f"A species in the river ecosystem. Trophic level: {species.type}."),
        }

    @tool
    def divert_water(self, zone_name: str, diversion_rate: float, target_zone: Optional[str] = None) -> dict:
        """Create or modify a water diversion at the specified zone.

        Args:
            zone_name: Zone to place the diversion.
            diversion_rate: Fraction of flow diverted (0.0 to 0.8).
            target_zone: Optional zone to route diverted water to.

        Returns:
            Confirmation with new flow_rate at the zone.
        """
        canon_zone = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon_zone):
            return {"error": "Unknown zone."}
        if diversion_rate < 0.0 or diversion_rate > 0.8:
            return {"error": "Cannot divert more than 80% of flow."}
        if target_zone is not None:
            canon_target = _canonize_zone_name(target_zone)
            if not self._is_valid_zone(canon_target):
                return {"error": f"Unknown target zone '{target_zone}'."}
            if not self._is_downstream(canon_zone, canon_target):
                return {"error": "Water cannot flow uphill / Water cannot skip zones."}
            if not self._is_adjacent_downstream(canon_zone, canon_target):
                return {"error": "Water cannot flow uphill / Water cannot skip zones."}
            target_zone = canon_target
        current_total = self._compute_cumulative_diversion_rate()
        existing = self.config.diversions.get(canon_zone)
        existing_rate = existing.diversion_rate if existing and existing.is_active else 0.0
        new_total = current_total - existing_rate + diversion_rate
        if new_total > 0.40:
            diversion_rate = max(0.0, 0.40 - (current_total - existing_rate))
            if diversion_rate <= 0:
                return {"error": "Maximum sustainable diversion reached. Cannot add more diversions."}
        zone = self.config.zones[canon_zone]
        original_flow = zone.flow_rate
        flow_reduction = original_flow * diversion_rate
        zone.flow_rate = max(0.0, original_flow - flow_reduction)
        if canon_zone in self.config.diversions and self.config.diversions[canon_zone].is_active:
            div = self.config.diversions[canon_zone]
            div.diversion_rate = diversion_rate
            div.target_zone = target_zone
        else:
            div = Diversion(
                zone_name=canon_zone,
                diversion_rate=diversion_rate,
                target_zone=target_zone,
                is_active=True,
                efficiency=0.9,
            )
            self.config.diversions[canon_zone] = div
        for down_zone in self._zone_downstream_zones(canon_zone):
            delay = ZONE_INDEX[down_zone] - ZONE_INDEX[canon_zone]
            self.config.transit_effects.append(TransitEffect(
                type="flow", target_zone=down_zone,
                amount=-flow_reduction * 0.5, remaining_delay=delay,
            ))
        if diversion_rate > 0:
            infiltrate = flow_reduction * 0.15
            for gw in self.config.groundwater_reservoirs.values():
                if canon_zone in gw.connected_zones:
                    gw.storage_level = min(1.0, gw.storage_level + infiltrate * 0.1)
        if target_zone and self._is_valid_zone(target_zone):
            target = self.config.zones[target_zone]
            target.flow_rate += flow_reduction * div.efficiency
        for discharge_zone in ["Middle River", "Lower River", "Estuary"]:
            dz = self.config.zones.get(discharge_zone)
            if dz and dz.flow_rate > 1.2:
                upstream_diversions = [
                    d for d in self.config.diversions.values()
                    if d.is_active and ZONE_INDEX[d.zone_name] < ZONE_INDEX[discharge_zone]
                ]
                if upstream_diversions:
                    self._record_event(
                        f"Unexpected water level increase observed at {discharge_zone} despite reduced upstream flow."
                    )
        self._increment_operations()
        result = {
            "message": f"Diversion set at {canon_zone}: {diversion_rate*100:.0f}% of flow diverted.",
            "new_flow_rate": round(zone.flow_rate, 3),
        }
        if new_total > 0.30 and new_total <= 0.40:
            result["warning"] = "Cumulative diversion exceeds 30%. Downstream zones may show stress."
        events = self._collect_events()
        if events and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def release_water(self, zone_name: str) -> dict:
        """Remove any active diversion at the named zone, restoring natural flow.

        Args:
            zone_name: Zone to release water from diversion.

        Returns:
            Confirmation with restored flow_rate.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        if canon not in self.config.diversions or not self.config.diversions[canon].is_active:
            return {"error": "No active diversion at this zone."}
        zone = self.config.zones[canon]
        diversion = self.config.diversions[canon]
        restored_flow = diversion.diversion_rate * 1.0
        zone.flow_rate = min(2.0, zone.flow_rate + restored_flow)
        del self.config.diversions[canon]
        self._increment_operations()
        result = {
            "message": f"Diversion removed at {canon}. Natural flow restored.",
            "new_flow_rate": round(zone.flow_rate, 3),
        }
        events = self._collect_events()
        if events and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def monitor_groundwater(self, location_hint: Optional[str] = None) -> dict:
        """Report groundwater status.

        Args:
            location_hint: Optional zone name to query groundwater status.

        Returns:
            Groundwater information or vague report.
        """
        if location_hint is None:
            total_storage = sum(gw.storage_level for gw in self.config.groundwater_reservoirs.values())
            if total_storage > 2.0:
                status = "Groundwater levels appear normal."
            elif total_storage > 1.0:
                status = "Groundwater levels appear slightly depleted in some areas."
            else:
                status = "Groundwater levels appear severely depleted in some areas."
            return {"report": status}
        canon = _canonize_zone_name(location_hint)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        discovered = self.config.discovered_groundwater.get(canon)
        if discovered is None:
            return {"report": f"No groundwater data available for {canon}. Consider tracing water sources."}
        gw = self.config.groundwater_reservoirs.get(discovered)
        if gw is None:
            return {"report": "No groundwater data available."}
        return {
            "zone": canon,
            "groundwater_reservoir_id": gw.id,
            "storage_level": round(gw.storage_level, 3),
            "contaminant_burden": round(gw.contaminant_burden, 3),
        }

    @tool
    def trace_water_upstream(self, zone_name: str) -> dict:
        """Trace water origins for a zone.

        Args:
            zone_name: Zone to trace water origin.

        Returns:
            Dictionary with upstream contributions and anomalous source flag.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        idx = ZONE_INDEX[canon]
        if idx == 0:
            return {"message": "This is the headwater source. No upstream zones."}
        upstream_zones = self._zone_upstream_zones(canon)
        total_upstream = len(upstream_zones)
        contributions = []
        for uz in upstream_zones:
            zone = self.config.zones.get(uz)
            weight = max(0.1, zone.flow_rate) if zone else 0.5
            contributions.append({"zone": uz, "contribution_pct": round(weight / max(0.1, total_upstream), 3)})
        anomalous = False
        anomalous_reason = None
        for gw in self.config.groundwater_reservoirs.values():
            if canon in gw.discharge_points and gw.storage_level > 0.3:
                anomalous = True
                anomalous_reason = f"Water appears to come from unknown source (possible groundwater connection to {gw.id})."
        result = {"upstream_contributions": contributions, "anomalous_source": anomalous}
        if anomalous_reason:
            result["anomalous_reason"] = anomalous_reason
        return result

    @tool
    def stock_organism(self, zone_name: str, species_name: str, quantity: int) -> dict:
        """Introduce individuals of a species into a zone from the hatchery.

        Args:
            zone_name: Target zone.
            species_name: Species to stock.
            quantity: Number of individuals to introduce (1-100).

        Returns:
            Confirmation with new population count.
        """
        canon_zone = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon_zone):
            return {"error": "Unknown zone."}
        canon_species = _canonical_species_name(species_name)
        species = self.config.species_catalog.get(canon_species)
        if species is None:
            return {"error": "Unknown species."}
        available = self.config.hatchery_stock.get(canon_species, 0)
        if available <= 0:
            return {"error": "Species not available from hatchery."}
        if quantity > available:
            return {"error": f"Only {available} individuals available."}
        if canon_zone not in species.native_zones:
            return {"error": f"{species.name} cannot survive in {canon_zone}."}
        if quantity < 1 or quantity > 100:
            return {"error": "Quantity must be between 1 and 100."}
        zone = self.config.zones[canon_zone]
        current_pop = zone.populations.get(canon_species, 0)
        zone.populations[canon_species] = current_pop + quantity
        self.config.hatchery_stock[canon_species] = available - quantity
        self._increment_operations()
        result = {
            "message": f"{quantity} {species.name} stocked into {canon_zone}.",
            "new_population": zone.populations[canon_species],
            "hatchery_remaining": self.config.hatchery_stock.get(canon_species, 0),
        }
        events = self._collect_events()
        if events and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def sample_water(self, zone_name: str) -> dict:
        """Return detailed water chemistry for a zone.

        More detailed than inspect_zone: returns precise values for all parameters
        including individual contaminant species and their concentrations.

        Args:
            zone_name: Zone to sample.

        Returns:
            Dictionary with precise water chemistry values.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        zone = self.config.zones[canon]
        return {
            "zone": zone.name,
            "temperature": round(zone.water_quality.get("temperature", 0), 2),
            "dissolved_oxygen": round(zone.water_quality.get("dissolved_oxygen", 0), 2),
            "turbidity": round(zone.water_quality.get("turbidity", 0), 2),
            "nitrate": round(zone.water_quality.get("nitrate", 0), 2),
            "total_contaminant_level": round(zone.water_quality.get("contaminant_level", 0), 2),
            "contaminant_pool": {k: round(v, 2) for k, v in sorted(zone.contaminant_pool.items())},
            "flow_rate": round(zone.flow_rate, 3),
            "sampling_note": "Individual contaminant species and their concentrations are listed in contaminant_pool.",
        }

    @tool
    def install_monitor(self, zone_name: str) -> dict:
        """Install a continuous monitoring station at a zone.

        Args:
            zone_name: Zone to install a monitor.

        Returns:
            Confirmation message.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        zone = self.config.zones[canon]
        if zone.monitor_installed:
            return {"error": "Monitor already installed."}
        zone.monitor_installed = True
        return {"message": f"Monitor installed at {canon}. You will now receive automated event alerts."}

    @tool
    def deploy_mitigation(self, zone_name: str, mitigation_type: str) -> dict:
        """Deploy a mitigation measure at a zone.

        Args:
            zone_name: Zone where to apply mitigation.
            mitigation_type: Type: filtration, aeration, riparian_buffer, or sediment_trap.

        Returns:
            Confirmation with new water quality values.
        """
        canon = _canonize_zone_name(zone_name)
        if not self._is_valid_zone(canon):
            return {"error": "Unknown zone."}
        valid_types = ["filtration", "aeration", "riparian_buffer", "sediment_trap"]
        if mitigation_type not in valid_types:
            return {"error": f"Invalid mitigation type. Choose from: {', '.join(valid_types)}."}
        zone = self.config.zones[canon]
        sources = self._get_contaminant_sources_for_zone(canon)
        persistent = any(not s.can_be_mitigated for s in sources)
        zone.mitigation_active[mitigation_type] = True
        zone.mitigation_seasons[mitigation_type] = zone.mitigation_seasons.get(mitigation_type, 0)
        effectiveness = 0.5 if persistent else 1.0
        if mitigation_type == "filtration":
            reduction = 0.30 * effectiveness
            for cname in list(zone.contaminant_pool.keys()):
                zone.contaminant_pool[cname] = max(0.0, zone.contaminant_pool[cname] * (1 - reduction))
            zone.water_quality["contaminant_level"] = sum(zone.contaminant_pool.values())
        elif mitigation_type == "aeration":
            increase = 1.5 * effectiveness
            zone.water_quality["dissolved_oxygen"] = min(12.0, zone.water_quality["dissolved_oxygen"] + increase)
        elif mitigation_type == "riparian_buffer":
            nitrate_reduction = 0.25 * effectiveness
            zone.water_quality["nitrate"] = max(0.0, zone.water_quality["nitrate"] * (1 - nitrate_reduction))
            temp_reduction = 1.0 * effectiveness
            zone.water_quality["temperature"] = max(0.0, zone.water_quality["temperature"] - temp_reduction)
        elif mitigation_type == "sediment_trap":
            reduction = 0.40 * effectiveness
            zone.water_quality["turbidity"] = max(0.0, zone.water_quality["turbidity"] * (1 - reduction))
            for cname in list(zone.contaminant_pool.keys()):
                if cname in ("sediment", "heavy_metals"):
                    zone.contaminant_pool[cname] = max(0.0, zone.contaminant_pool[cname] * (1 - reduction * 0.5))
            zone.water_quality["contaminant_level"] = sum(zone.contaminant_pool.values())
        self._increment_operations()
        result = {
            "message": f"{mitigation_type} deployed at {canon}.",
            "water_quality": {k: round(v, 2) for k, v in zone.water_quality.items()},
        }
        if persistent:
            result["note"] = "This contamination source is persistent; mitigation is less effective than expected."
        events = self._collect_events()
        if events and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def advance_season(self) -> dict:
        """Manually advance the season by one step.

        Triggers all seasonal effects: reproduction, migration, temperature changes,
        contaminant transport, and special events.

        Returns:
            Season advance summary with notable events.
        """
        self._apply_season_advance()
        self.config.total_operations += 1
        self.config.season_counter += 1
        events = self._collect_events()
        summary = events[-1] if events else f"Season advances to {self.config.current_season}."
        result = {"message": summary}
        if len(events) > 1 and self._should_report_events():
            result["ecosystem_events"] = events
        return result

    @tool
    def get_ecosystem_report(self) -> dict:
        """Get a qualitative ecosystem health summary.

        Returns:
            Narrative report string.
        """
        self.config.overall_health_score = self._compute_health_score()
        health_label = self._qualitative_health(self.config.overall_health_score)
        at_risk = []
        for zone in self.config.zones.values():
            for sp_name, pop in zone.populations.items():
                capacity = 1000 if sp_name == "Periphyton" else 500
                if pop > 0 and pop < capacity * 0.2:
                    at_risk.append(f"{sp_name} in {zone.name} ({pop} individuals)")
        trends = []
        for zone in self.config.zones.values():
            wq = zone.water_quality
            if wq.get("contaminant_level", 0) > 50:
                trends.append(f"High contaminant levels detected in {zone.name}")
            if wq.get("dissolved_oxygen", 10) < 4.0:
                trends.append(f"Low dissolved oxygen in {zone.name} (risk of fish kill)")
            if wq.get("temperature", 20) > 30:
                trends.append(f"Elevated temperature in {zone.name}")
        warnings = []
        total_div = self._compute_cumulative_diversion_rate()
        if total_div > 0.30:
            warnings.append(f"Cumulative diversion rate at {total_div*100:.0f}% — approaching critical threshold.")
        for zone in self.config.zones.values():
            if zone.flow_rate < 0.3:
                warnings.append(f"Critically low flow at {zone.name}.")
        parts = [f"Ecosystem health: {health_label}."]
        if at_risk:
            parts.append(f"Species at risk: {'; '.join(at_risk[:5])}.")
        if trends:
            parts.append(f"Notable trends: {'; '.join(trends[:3])}.")
        if warnings:
            parts.append(f"Warnings: {'; '.join(warnings)}.")
        else:
            parts.append("No active warnings.")
        return {"report": " ".join(parts), "health_label": health_label}

    @tool
    def record_hypothesis(self, note_text: str) -> dict:
        """Record a hypothesis for later reference.

        Args:
            note_text: Free-text hypothesis.

        Returns:
            Confirmation.
        """
        self.config.hypothesis_notes.append(note_text)
        lower_note = note_text.lower()
        for gw_id, gw in self.config.groundwater_reservoirs.items():
            for dz in gw.discharge_points:
                # Case-insensitive match: compare lowercased discharge zone to lowercased note
                if dz.lower() in lower_note and (gw_id in lower_note or "groundwater" in lower_note or "aquifer" in lower_note):
                    for zone_name in ZONE_NAMES:
                        # Case-insensitive match for zone_name too
                        if zone_name.lower() in lower_note and zone_name in gw.discharge_points:
                            if zone_name not in self.config.discovered_groundwater:
                                self.config.discovered_groundwater[zone_name] = gw_id
        return {"message": "Hypothesis recorded."}


# Helper functions that need access to species_catalog for filtering
def _normalize_populations(pops: Dict[str, int], catalog: Dict[str, Species]) -> Dict[str, int]:
    """Normalize population dict keys from synonyms to canonical species names,
    keeping only species that exist in the catalog."""
    result = {}
    for raw_name, count in pops.items():
        canon = _canonical_species_name(raw_name)
        if canon in catalog and count > 0:
            result[canon] = result.get(canon, 0) + count
    return result


def _normalize_contaminant_pool(cp: Dict[str, float]) -> Dict[str, float]:
    """Normalize contaminant pool keys (e.g. 'contaminant_level' -> constituent)."""
    result = {}
    for k, v in cp.items():
        if k == "contaminant_level":
            continue
        result[k] = v
    return result


def _build_species_catalog() -> Dict[str, Species]:
    """Build the full species catalog with hidden fields."""
    return {
        "Periphyton": Species(
            name="Periphyton", type="producer",
            native_zones=["Headwaters", "Upper River", "Middle River", "Lower River", "Estuary"],
            reproduction_rate=0.12, diet=["sunlight", "nutrients"],
            optimal_temp_range=[10.0, 30.0], contaminant_tolerance=200.0,
            bioaccumulation_factor=0.5, breeding_seasons=["spring", "summer", "autumn", "winter"],
            hatchery_stock=0,
        ),
        "Mayfly Nymph": Species(
            name="Mayfly Nymph", type="primary_consumer",
            native_zones=["Headwaters", "Upper River", "Middle River"],
            reproduction_rate=0.08, diet=["Periphyton", "detritus"],
            optimal_temp_range=[8.0, 22.0], contaminant_tolerance=40.0,
            bioaccumulation_factor=1.0, breeding_seasons=["spring", "summer"],
            hatchery_stock=500,
        ),
        "Caddisfly Larva": Species(
            name="Caddisfly Larva", type="primary_consumer",
            native_zones=["Upper River", "Middle River", "Lower River"],
            reproduction_rate=0.07, diet=["Periphyton", "leaf litter"],
            optimal_temp_range=[10.0, 25.0], contaminant_tolerance=45.0,
            bioaccumulation_factor=1.2, breeding_seasons=["spring"],
            hatchery_stock=500,
        ),
        "Freshwater Shrimp": Species(
            name="Freshwater Shrimp", type="primary_consumer",
            native_zones=["Middle River", "Lower River", "Estuary"],
            reproduction_rate=0.09, diet=["Periphyton", "detritus"],
            optimal_temp_range=[15.0, 30.0], contaminant_tolerance=35.0,
            bioaccumulation_factor=1.5, breeding_seasons=["summer"],
            hatchery_stock=500,
        ),
        "Snail": Species(
            name="Snail", type="primary_consumer",
            native_zones=["Headwaters", "Upper River", "Middle River", "Lower River", "Estuary"],
            reproduction_rate=0.06, diet=["Periphyton"],
            optimal_temp_range=[10.0, 28.0], contaminant_tolerance=60.0,
            bioaccumulation_factor=1.8, breeding_seasons=["spring", "autumn"],
            hatchery_stock=500,
        ),
        "Minnow": Species(
            name="Minnow", type="secondary_consumer",
            native_zones=["Upper River", "Middle River", "Lower River"],
            reproduction_rate=0.05, diet=["Mayfly Nymph", "Caddisfly Larva"],
            optimal_temp_range=[12.0, 26.0], contaminant_tolerance=30.0,
            bioaccumulation_factor=2.5, breeding_seasons=["spring", "summer"],
            hatchery_stock=200,
        ),
        "Stickleback": Species(
            name="Stickleback", type="secondary_consumer",
            native_zones=["Middle River", "Lower River", "Estuary"],
            reproduction_rate=0.05, diet=["Freshwater Shrimp", "Snail"],
            optimal_temp_range=[14.0, 28.0], contaminant_tolerance=25.0,
            bioaccumulation_factor=2.8, breeding_seasons=["summer"],
            hatchery_stock=200,
        ),
        "Bass": Species(
            name="Bass", type="tertiary_consumer",
            native_zones=["Middle River", "Lower River", "Estuary"],
            reproduction_rate=0.04, diet=["Minnow", "Stickleback"],
            optimal_temp_range=[15.0, 27.0], contaminant_tolerance=20.0,
            bioaccumulation_factor=5.0, breeding_seasons=["spring"],
            hatchery_stock=200,
        ),
        "Trout": Species(
            name="Trout", type="tertiary_consumer",
            native_zones=["Headwaters", "Upper River"],
            reproduction_rate=0.03, diet=["Mayfly Nymph", "Minnow"],
            optimal_temp_range=[6.0, 18.0], contaminant_tolerance=15.0,
            bioaccumulation_factor=4.0, breeding_seasons=["autumn"],
            hatchery_stock=200,
        ),
        "Pike": Species(
            name="Pike", type="tertiary_consumer",
            native_zones=["Lower River", "Estuary"],
            reproduction_rate=0.035, diet=["Stickleback", "Minnow"],
            optimal_temp_range=[12.0, 25.0], contaminant_tolerance=18.0,
            bioaccumulation_factor=6.0, breeding_seasons=["spring"],
            hatchery_stock=100,
        ),
    }


def _build_groundwater_reservoirs() -> Dict[str, GroundwaterReservoir]:
    """Build hidden groundwater reservoirs."""
    return {
        "gw_north": GroundwaterReservoir(
            id="gw_north",
            connected_zones=["Headwaters", "Middle River"],
            storage_level=0.5, recharge_rate=0.03,
            discharge_points=["Middle River"],
            contaminant_burden=0.0,
        ),
        "gw_south": GroundwaterReservoir(
            id="gw_south",
            connected_zones=["Upper River", "Lower River"],
            storage_level=0.5, recharge_rate=0.02,
            discharge_points=["Lower River"],
            contaminant_burden=0.0,
        ),
        "gw_east": GroundwaterReservoir(
            id="gw_east",
            connected_zones=["Middle River", "Estuary"],
            storage_level=0.5, recharge_rate=0.04,
            discharge_points=["Estuary"],
            contaminant_burden=0.0,
        ),
    }


def _build_contaminant_sources() -> Dict[str, ContaminantSource]:
    """Build the fixed contaminant sources."""
    return {
        "Mine Drainage": ContaminantSource(
            name="Mine Drainage", zone="Upper River",
            contaminant_type="heavy_metals", output_rate=15.0, can_be_mitigated=False,
        ),
        "Agricultural Runoff": ContaminantSource(
            name="Agricultural Runoff", zone="Middle River",
            contaminant_type="nitrates", output_rate=8.0, can_be_mitigated=True,
        ),
        "Factory Outfall": ContaminantSource(
            name="Factory Outfall", zone="Lower River",
            contaminant_type="pfas", output_rate=25.0, can_be_mitigated=True,
        ),
        "Urban Stormwater": ContaminantSource(
            name="Urban Stormwater", zone="Lower River",
            contaminant_type="sediment", output_rate=40.0, can_be_mitigated=True,
        ),
        "Historical Landfill Leachate": ContaminantSource(
            name="Historical Landfill Leachate", zone="Headwaters",
            contaminant_type="heavy_metals", output_rate=5.0, can_be_mitigated=False,
        ),
    }


TOOL_CLASS = TheHiddenWatershed
