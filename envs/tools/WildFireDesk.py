"""
WildFireDesk — A Wildland Fire Ecosystem Management Simulation

A resource-puzzle environment where the agent manages a 5-zone dry coniferous
forest landscape across seasonal cycles.  The agent conducts prescribed burns,
mechanical thinning, and suppression while inferring hidden fuel thresholds,
cascade dynamics, and ecological feedback loops.

Goal: sustain a Healthy Forest Index > 0.6 for 3 consecutive years without
catastrophic fire.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ZONE_IDS = ["zone_01", "zone_02", "zone_03", "zone_04", "zone_05"]
SEASON_NAMES = ["Spring", "Summer", "Fall", "Winter"]

# Adjacency: zone_N spreads to zone_{N+1} with wrap
_ADJACENT = {
    "zone_01": "zone_02",
    "zone_02": "zone_03",
    "zone_03": "zone_04",
    "zone_04": "zone_05",
    "zone_05": "zone_01",
}

# Default initial conditions per zone
_INITIAL_ZONES: Dict[str, dict] = {
    "zone_01": {
        "stage": "young_forest", "surface": 0.3, "ladder": 0.2,
        "canopy_bulk": 0.5, "canopy_ht": 3.0, "seedbank": 0.3, "tsf": 5,
    },
    "zone_02": {
        "stage": "young_forest", "surface": 0.35, "ladder": 0.15,
        "canopy_bulk": 0.5, "canopy_ht": 3.5, "seedbank": 0.25, "tsf": 7,
    },
    "zone_03": {
        "stage": "mature_forest", "surface": 0.5, "ladder": 0.4,
        "canopy_bulk": 0.5, "canopy_ht": 5.0, "seedbank": 0.4, "tsf": 15,
    },
    "zone_04": {
        "stage": "shrubland", "surface": 0.15, "ladder": 0.1,
        "canopy_bulk": 0.5, "canopy_ht": 1.0, "seedbank": 0.5, "tsf": 3,
    },
    "zone_05": {
        "stage": "young_forest", "surface": 0.4, "ladder": 0.25,
        "canopy_bulk": 0.5, "canopy_ht": 3.0, "seedbank": 0.3, "tsf": 6,
    },
}

# Stage-dependent fuel-accumulation multipliers (Table 6.4)
_STAGE_SURFACE_MULT = {
    "grassland": 0.5, "shrubland": 1.2,
    "young_forest": 1.0, "mature_forest": 0.8,
}
_STAGE_LADDER_MULT = {
    "grassland": 0.3, "shrubland": 1.5,
    "young_forest": 1.0, "mature_forest": 0.6,
}

# Succession thresholds (seasons since fire)
_GRASSLAND_TO_SHRUBLAND = 8
_SHRUBLAND_TO_YOUNG_FOREST = 16
_YOUNG_FOREST_TO_MATURE_FOREST = 30


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _qualitative_surface(val: float) -> str:
    if val < 0.3:
        return "low"
    if val <= 0.6:
        return "moderate"
    return "high"


def _qualitative_ladder(val: float) -> str:
    if val < 0.3:
        return "sparse"
    if val <= 0.6:
        return "moderate"
    return "dense"


def _qualitative_canopy(val: float) -> str:
    if val < 0.3:
        return "sparse"
    if val <= 0.6:
        return "moderate"
    return "dense"


def _qualitative_canopy_height(val: float) -> str:
    if val < 3.0:
        return "low"
    if val <= 5.0:
        return "moderate"
    return "high"


def _qualitative_seedbank(val: float) -> str:
    if val < 0.3:
        return "low"
    if val <= 0.6:
        return "moderate"
    return "high"


def _qualitative_nitrogen(val: float) -> str:
    if val < 0.3:
        return "low"
    if val <= 0.6:
        return "moderate"
    return "high"


def _severity_label(sev: float) -> str:
    if sev < 0.1:
        return "no fire"
    if sev < 0.4:
        return "low-intensity surface fire"
    if sev < 0.7:
        return "moderate-intensity surface fire"
    if sev < 0.9:
        return "high-severity surface / partial crown fire"
    return "catastrophic crown fire"


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class VegetationZone(BaseModel):
    """A single vegetation zone in the landscape."""

    zone_id: str = Field(
        ..., description="One of zone_01 through zone_05."
    )
    successional_stage: str = Field(
        default="young_forest",
        description="One of: grassland, shrubland, young_forest, mature_forest.",
    )
    surface_fuel_load: float = Field(
        default=0.3, ge=0.0, le=3.0,
        description="Mass of litter and dead wood (0.0–3.0). Hidden from agent.",
    )
    ladder_fuel_density: float = Field(
        default=0.2, ge=0.0, le=2.0,
        description="Vertical fuel continuity (0.0–2.0). Hidden from agent.",
    )
    canopy_bulk_density: float = Field(
        default=0.5, ge=0.0, le=1.5,
        description="Crown fuel mass per volume (0.0–1.5). Hidden from agent.",
    )
    canopy_base_height: float = Field(
        default=3.0, ge=1.0, le=8.0,
        description="Height to lowest live branches in metres. Hidden.",
    )
    serotinous_seedbank: float = Field(
        default=0.3, ge=0.0, le=1.0,
        description="Viability of fire-dependent seeds. Hidden (qualitative only).",
    )
    time_since_fire: int = Field(
        default=5, ge=0,
        description="Seasons since this zone last burned.",
    )
    burn_severity_last_fire: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Severity of the most recent fire.",
    )
    has_active_fire: bool = Field(
        default=False,
        description="True if a wildfire is currently burning here.",
    )
    fire_intensity: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Current wildfire intensity if active.",
    )
    unstoppable_seasons: int = Field(
        default=0, ge=0,
        description="Consecutive seasons at unstoppable intensity (>=0.9).",
    )
    # Internal tracking for combo discounts
    thin_ladder_year: int = Field(
        default=0, ge=0,
        description="Year when ladder was last thinned (0 = never this year).",
    )
    thin_surface_year: int = Field(
        default=0, ge=0,
        description="Year when surface was last thinned (0 = never this year).",
    )
    thin_surface_season: int = Field(
        default=-1,
        description="Season index when surface was last thinned (-1 = none this season).",
    )


class ForestState(BaseModel):
    """Top-level state for the WildFireDesk simulation."""

    current_season: int = Field(
        default=0, ge=0, le=3,
        description="0=Spring, 1=Summer, 2=Fall, 3=Winter.",
    )
    current_year: int = Field(
        default=1, ge=1,
        description="Year counter; increments when season wraps 3→0.",
    )
    is_active: bool = Field(
        default=True,
        description="False when episode is won or call limit exceeded.",
    )
    total_calls: int = Field(
        default=0, ge=0,
        description="Total tool calls made so far.",
    )
    budget: int = Field(
        default=120, ge=0,
        description="Annual budget units; reset to 120 at year start.",
    )
    budget_spent_this_year: int = Field(
        default=0, ge=0,
        description="Cumulative budget spent since last annual reset.",
    )
    healthy_forest_index: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Composite index computed each year-end.",
    )
    consecutive_healthy_years: int = Field(
        default=0, ge=0,
        description="Years with healthy_forest_index ≥ 0.6.",
    )
    catastrophic_fire_occurred: bool = Field(
        default=False,
        description="True if any zone had crown fire severity ≥ 0.9 this year.",
    )
    last_event_log: list = Field(
        default=[],
        description="Key events from the most recent advance_season.",
    )
    hidden_weather_pattern: str = Field(
        default="dry",
        description="'dry' or 'wet'; controls ignition & escape probabilities. Hidden from agent.",
    )
    rng_seed: int = Field(
        default=42, ge=0,
        description="Deterministic seed for pseudo-random decisions.",
    )
    rng_counter: int = Field(
        default=0, ge=0,
        description="Incremented each time a random draw is made.",
    )
    zones: Dict[str, VegetationZone] = Field(
        default_factory=lambda: {
            zid: VegetationZone(
                zone_id=zid,
                successional_stage=info["stage"],
                surface_fuel_load=info["surface"],
                ladder_fuel_density=info["ladder"],
                canopy_bulk_density=info["canopy_bulk"],
                canopy_base_height=info["canopy_ht"],
                serotinous_seedbank=info["seedbank"],
                time_since_fire=info["tsf"],
            )
            for zid, info in _INITIAL_ZONES.items()
        },
        description="The five vegetation zones keyed by zone_id.",
    )

    @model_validator(mode="before")
    @classmethod
    def _ensure_zones(cls, data: dict) -> dict:
        """If zones is not provided, populate with defaults."""
        if "zones" not in data or data["zones"] is None:
            data["zones"] = {}
        # Ensure all five zones exist
        for zid, info in _INITIAL_ZONES.items():
            if zid not in data["zones"] or data["zones"][zid] is None:
                data["zones"][zid] = {
                    "zone_id": zid,
                    "successional_stage": info["stage"],
                    "surface_fuel_load": info["surface"],
                    "ladder_fuel_density": info["ladder"],
                    "canopy_bulk_density": info["canopy_bulk"],
                    "canopy_base_height": info["canopy_ht"],
                    "serotinous_seedbank": info["seedbank"],
                    "time_since_fire": info["tsf"],
                }
        return data


DATABASE_SCHEMA = [VegetationZone, ForestState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class WildFireDesk:
    """Wildland fire ecosystem management simulation.

    ALL mutable state lives in ``self.config`` (a ``ForestState`` instance).
    """

    def __init__(self, config: dict):
        self.config = ForestState(**config)

    # ── private helpers ────────────────────────────────────────────────

    def _rand(self) -> float:
        """Deterministic pseudo-random float in [0, 1)."""
        rng = random.Random(str(self.config.rng_seed) + "_" + str(self.config.rng_counter))
        self.config.rng_counter += 1
        return rng.random()

    def _rand_int(self, n: int) -> int:
        """Deterministic pseudo-random integer in [0, n-1]."""
        return int(self._rand() * n)

    def _spend(self, amount: int) -> bool:
        """Spend budget; return False if insufficient."""
        if self.config.budget < amount:
            return False
        self.config.budget -= amount
        self.config.budget_spent_this_year += amount
        return True

    def _valid_zone(self, zone_id: str) -> bool:
        return zone_id in ZONE_IDS

    def _zone(self, zone_id: str) -> VegetationZone:
        return self.config.zones[zone_id]

    def _qualitative_report(self, zone: VegetationZone) -> Dict[str, str]:
        """Build the qualitative fuel report shown to the agent."""
        return {
            "surface_fuel": _qualitative_surface(zone.surface_fuel_load),
            "ladder_fuel": _qualitative_ladder(zone.ladder_fuel_density),
            "canopy_density": _qualitative_canopy(zone.canopy_bulk_density),
            "canopy_base_height": _qualitative_canopy_height(zone.canopy_base_height),
        }

    def _compute_healthy_index(self) -> float:
        """Compute year-end Healthy Forest Index."""
        zones_list = list(self.config.zones.values())
        n = len(zones_list)

        # Average fuel danger
        total_danger = 0.0
        stages = set()
        for z in zones_list:
            danger = (z.surface_fuel_load / 3.0 + z.ladder_fuel_density / 2.0) / 2.0
            total_danger += danger
            stages.add(z.successional_stage)
        avg_fuel_danger = total_danger / max(n, 1)

        # Biodiversity score
        unique_stages = len(stages)
        if unique_stages >= 3:
            biodiversity_score = 0.8
        else:
            biodiversity_score = 0.4 + 0.1 * unique_stages

        # Catastrophic fire penalty
        no_catastrophe = 1.0 if not self.config.catastrophic_fire_occurred else 0.0

        index = (
            0.3 * (1.0 - avg_fuel_danger)
            + 0.3 * biodiversity_score
            + 0.4 * no_catastrophe
        )
        return max(0.0, min(1.0, index))

    def _advance_one_season(self) -> list:
        """Process a single season tick and return a list of event strings."""
        events = []
        s_prev = self.config.current_season
        # 1. Increment season
        self.config.current_season = (self.config.current_season + 1) % 4
        wrapped = s_prev == 3 and self.config.current_season == 0

        # Reset season-tracked flags at the start of each new season
        for z in self.config.zones.values():
            z.thin_surface_season = -1

        # Increment time_since_fire at the start of the season (before any checks)
        for z in self.config.zones.values():
            z.time_since_fire += 1

        season_name = SEASON_NAMES[self.config.current_season]

        # 2. Fuel accumulation (zones without active fire)
        for z in self.config.zones.values():
            if z.has_active_fire:
                continue
            tsf = z.time_since_fire
            tsf_mult = 1.0 + tsf / 20.0
            s_mult_surf = _STAGE_SURFACE_MULT.get(z.successional_stage, 1.0)
            s_mult_lad = _STAGE_LADDER_MULT.get(z.successional_stage, 1.0)

            surf_inc = 0.04 * tsf_mult * s_mult_surf
            lad_inc = 0.03 * tsf_mult * s_mult_lad

            z.surface_fuel_load = min(3.0, z.surface_fuel_load + surf_inc)
            z.ladder_fuel_density = min(2.0, z.ladder_fuel_density + lad_inc)

        # 3. Natural ignition check (Summer only)
        if self.config.current_season == 1:  # Summer
            base_prob = 0.10
            if self.config.hidden_weather_pattern == "dry":
                base_prob = 0.20
            if self._rand() < base_prob:
                # Pick a random zone (deterministic)
                idx = self._rand_int(5)
                zid = ZONE_IDS[idx]
                z = self._zone(zid)
                if z.surface_fuel_load > 0.5 and z.ladder_fuel_density > 0.3 and not z.has_active_fire:
                    z.has_active_fire = True
                    z.fire_intensity = 0.3 + z.surface_fuel_load * 0.1
                    events.append(
                        f"{zid}: natural ignition — wildfire starts (intensity {z.fire_intensity:.2f})."
                    )
                else:
                    events.append(f"{zid}: natural ignition attempt failed — insufficient fuel to carry fire.")

        # 4. Active fire growth and spread
        # First, check for merging (adjacent zones both on fire)
        merging_pairs = set()
        for zid in ZONE_IDS:
            nid = _ADJACENT[zid]
            if self._zone(zid).has_active_fire and self._zone(nid).has_active_fire:
                merging_pairs.add(zid)
                merging_pairs.add(nid)

        for zid in ZONE_IDS:
            z = self._zone(zid)
            if not z.has_active_fire:
                continue

            # Growth
            dry_bonus = 0.05 if (self.config.hidden_weather_pattern == "dry" and self.config.current_season == 1) else 0.0
            growth = 0.1 + z.ladder_fuel_density * 0.15 + dry_bonus
            if zid in merging_pairs:
                growth *= 2.0  # merged fire front
            z.fire_intensity = min(1.0, z.fire_intensity + growth)

            # Spread check if intensity >= 0.7
            if z.fire_intensity >= 0.7:
                spread_chance = z.ladder_fuel_density * 0.30
                if self._rand() < spread_chance:
                    nid = _ADJACENT[zid]
                    nbr = self._zone(nid)
                    if not nbr.has_active_fire:
                        nbr.has_active_fire = True
                        # If source fire is unstoppable, new fire starts higher
                        src_intensity = z.fire_intensity
                        nbr.fire_intensity = 0.3 if src_intensity < 0.9 else 0.6
                        events.append(f"{zid} → {nid}: fire spreads to adjacent zone.")

            # Unstoppable fire logic
            if z.fire_intensity >= 0.9:
                z.unstoppable_seasons += 1
                if z.unstoppable_seasons >= 3:
                    # Fire burns itself out after 3 seasons of unstoppable burning
                    z.has_active_fire = False
                    z.fire_intensity = 0.0
                    z.burn_severity_last_fire = 1.0
                    z.canopy_bulk_density = max(0.0, z.canopy_bulk_density * 0.1)
                    z.surface_fuel_load = max(0.05, z.surface_fuel_load * 0.2)
                    z.ladder_fuel_density = max(0.05, z.ladder_fuel_density * 0.2)
                    self.config.catastrophic_fire_occurred = True
                    events.append(
                        f"{zid}: UNSTOPPABLE FIRE BURNS OUT — catastrophic damage (severity 1.0)."
                    )
                else:
                    events.append(
                        f"{zid}: WARNING — fire at unstoppable intensity season {z.unstoppable_seasons}/3."
                    )
            else:
                z.unstoppable_seasons = 0

        # 5. Ecological succession
        for z in self.config.zones.values():
            if z.successional_stage == "grassland" and z.time_since_fire >= _GRASSLAND_TO_SHRUBLAND:
                z.successional_stage = "shrubland"
                events.append(f"{z.zone_id}: succession grassland → shrubland.")
            elif z.successional_stage == "shrubland" and z.time_since_fire >= _SHRUBLAND_TO_YOUNG_FOREST:
                if z.serotinous_seedbank > 0.2:
                    z.successional_stage = "young_forest"
                    events.append(f"{z.zone_id}: succession shrubland → young_forest.")
            elif z.successional_stage == "young_forest" and z.time_since_fire >= _YOUNG_FOREST_TO_MATURE_FOREST:
                if z.serotinous_seedbank > 0.2:
                    z.successional_stage = "mature_forest"
                    events.append(f"{z.zone_id}: succession young_forest → mature_forest.")

        # 6. Serotiny decay
        for z in self.config.zones.values():
            if z.time_since_fire > 10 and z.serotinous_seedbank > 0:
                z.serotinous_seedbank = max(0.0, z.serotinous_seedbank - 0.02)

        # 7. Post-fire regeneration
        for z in self.config.zones.values():
            if z.time_since_fire == 1:
                sev = z.burn_severity_last_fire
                if 0.2 <= sev <= 0.7:
                    z.serotinous_seedbank = min(1.0, z.serotinous_seedbank + 0.15)
                    events.append(f"{z.zone_id}: moderate fire stimulates seed release (+0.15 seedbank).")
                elif sev > 0.9:
                    z.serotinous_seedbank = max(0.0, z.serotinous_seedbank - 0.3)
                    events.append(f"{z.zone_id}: catastrophic fire destroys seed bank (-0.30 seedbank).")
                    # 20% chance of regression
                    if self._rand() < 0.20:
                        stage_order = ["grassland", "shrubland", "young_forest", "mature_forest"]
                        idx = stage_order.index(z.successional_stage) if z.successional_stage in stage_order else -1
                        if idx > 0:
                            z.successional_stage = stage_order[idx - 1]
                            events.append(f"{z.zone_id}: regresses to {z.successional_stage} after catastrophic fire.")

        # 8. Year-end processing (after all seasonal effects)
        if wrapped:
            # Compute healthy index from current state (end of Winter / end of year)
            self.config.healthy_forest_index = self._compute_healthy_index()
            if self.config.healthy_forest_index >= 0.6:
                self.config.consecutive_healthy_years += 1
            else:
                self.config.consecutive_healthy_years = 0
            events.append(
                f"Year-end: healthy_forest_index = {self.config.healthy_forest_index:.3f} "
                f"(consecutive healthy years: {self.config.consecutive_healthy_years})."
            )
            # Now reset for the new year
            self.config.current_year += 1
            self.config.budget = 120
            self.config.budget_spent_this_year = 0
            self.config.catastrophic_fire_occurred = False
            for z in self.config.zones.values():
                z.thin_ladder_year = 0
            events.append(
                f"Year {self.config.current_year} begins — budget replenished to 120."
            )

        return events

    # ── Agent-facing tools ─────────────────────────────────────────────

    @tool
    def survey_zone(self, zone_id: str) -> dict:
        """Return observable data and a qualitative fuel report for a zone.

        Args:
            zone_id: Zone identifier, e.g. 'zone_01'.

        Returns:
            Dict with observable fields and qualitative fuel report.
        """
        if not self._valid_zone(zone_id):
            return {"error": "Unknown zone."}

        z = self._zone(zone_id)
        report = self._qualitative_report(z)
        result = {
            "zone_id": zone_id,
            "successional_stage": z.successional_stage,
            "time_since_fire": z.time_since_fire,
            "burn_severity_last_fire": z.burn_severity_last_fire,
            "has_active_fire": z.has_active_fire,
            "fuel_report": report,
        }
        if z.has_active_fire:
            result["fire_intensity"] = round(z.fire_intensity, 2)
        return result

    @tool
    def survey_landscape(self) -> dict:
        """Return a high-level summary of all zones and global state.

        Returns:
            Landscape summary dict.
        """
        zones_summary = {}
        for zid in ZONE_IDS:
            z = self._zone(zid)
            zones_summary[zid] = {
                "successional_stage": z.successional_stage,
                "time_since_fire": z.time_since_fire,
                "has_active_fire": z.has_active_fire,
            }

        return {
            "current_season": SEASON_NAMES[self.config.current_season],
            "current_season_index": self.config.current_season,
            "current_year": self.config.current_year,
            "budget": self.config.budget,
            "budget_spent_this_year": self.config.budget_spent_this_year,
            "healthy_forest_index": self.config.healthy_forest_index,
            "consecutive_healthy_years": self.config.consecutive_healthy_years,
            "catastrophic_fire_this_year": self.config.catastrophic_fire_occurred,
            "zones": zones_summary,
        }

    @tool
    def prescribe_burn(self, zone_id: str, intensity: str = "low") -> str:
        """Attempt a controlled burn in the specified zone (Spring or Fall only).

        Args:
            zone_id: Zone identifier.
            intensity: 'low' or 'moderate' target intensity.

        Returns:
            Result message describing the outcome.
        """
        if not self._valid_zone(zone_id):
            return "Unknown zone."

        z = self._zone(zone_id)

        if z.has_active_fire:
            return f"Cannot burn — wildfire already active in {zone_id}."

        # Season check (Rule 2)
        if self.config.current_season not in (0, 2):
            return "Burn refused — conditions unsuitable. Prescribed burns require Spring or Fall conditions."

        # Compute base cost and apply combo discounts (Constraint 1)
        base_cost = 25
        # thin(ladder) same year → cost 15
        if z.thin_ladder_year == self.config.current_year:
            base_cost = 15
        # thin(surface) same year AND same season → cost 10
        if (z.thin_surface_year == self.config.current_year and
                z.thin_surface_season == self.config.current_season):
            base_cost = 10

        if not self._spend(base_cost):
            return "BUDGET EXHAUSTED."

        target_map = {"low": 0.3, "moderate": 0.5}
        target_intensity = target_map.get(intensity, 0.3)

        # Crown fire threshold check (Rule 1)
        crown_fire = z.ladder_fuel_density > 0.6 and z.canopy_base_height < 4.0

        # Actual severity computation
        raw_severity = target_intensity * (1.0 + z.surface_fuel_load * 0.2 + z.ladder_fuel_density * 0.3)
        if crown_fire:
            actual_severity = max(0.8, raw_severity)
        else:
            actual_severity = raw_severity

        # Check whether the burn escapes
        escaped = actual_severity > 0.7

        if not escaped:
            # Random escape check (weather-dependent)
            if self.config.hidden_weather_pattern == "dry":
                if self.config.current_season == 2:   # Fall
                    escape_chance = 0.30
                elif self.config.current_season == 0:  # Spring
                    escape_chance = 0.10
                else:
                    escape_chance = 0.0
            else:
                escape_chance = 0.0

            if escape_chance > 0.0 and self._rand() < escape_chance:
                escaped = True

        if escaped:
            z.has_active_fire = True
            z.fire_intensity = 0.5
            if actual_severity >= 0.9:
                self.config.catastrophic_fire_occurred = True
            return f"PRESCRIBED BURN ESCAPED — wildfire now active in {zone_id}."

        # ---- Success (non-escaped) ----
        z.surface_fuel_load = max(0.05, z.surface_fuel_load * 0.4)  # -60%
        z.ladder_fuel_density = max(0.05, z.ladder_fuel_density * 0.6)  # -40%
        z.canopy_base_height = min(8.0, z.canopy_base_height + 0.3)
        z.time_since_fire = 0
        z.serotinous_seedbank = min(1.0, z.serotinous_seedbank + 0.1)
        z.burn_severity_last_fire = actual_severity

        if actual_severity >= 0.9:
            self.config.catastrophic_fire_occurred = True

        return f"Prescribed burn completed in {zone_id}. Severity: {_severity_label(actual_severity)}."

    @tool
    def thin(self, zone_id: str, target: str = "ladder") -> str:
        """Mechanical fuel treatment in a zone.

        Args:
            zone_id: Zone identifier.
            target: 'ladder', 'surface', or 'crown'.

        Returns:
            Qualitative confirmation message.
        """
        if not self._valid_zone(zone_id):
            return "Unknown zone."

        z = self._zone(zone_id)

        if z.has_active_fire:
            return f"Cannot thin — wildfire active in {zone_id}."

        costs = {"ladder": 15, "surface": 15, "crown": 20}
        cost = costs.get(target, 15)

        if not self._spend(cost):
            return "BUDGET EXHAUSTED."

        if target == "ladder":
            z.ladder_fuel_density = max(0.05, z.ladder_fuel_density * 0.5)
            z.canopy_base_height = min(8.0, z.canopy_base_height + 0.5)
            z.surface_fuel_load = min(3.0, z.surface_fuel_load + 0.05)  # slash
            z.thin_ladder_year = self.config.current_year
            return f"Ladder fuel thinning completed in {zone_id}. Understory density reduced."

        elif target == "surface":
            z.surface_fuel_load = max(0.05, z.surface_fuel_load * 0.6)  # -40%
            z.thin_surface_year = self.config.current_year
            z.thin_surface_season = self.config.current_season
            return f"Surface fuel raking completed in {zone_id}. Litter and debris reduced."

        elif target == "crown":
            z.canopy_bulk_density = max(0.0, z.canopy_bulk_density * 0.7)  # -30%
            z.serotinous_seedbank = max(0.0, z.serotinous_seedbank - 0.02)
            z.surface_fuel_load = min(3.0, z.surface_fuel_load + 0.1)  # slash
            return f"Crown thinning completed in {zone_id}. Canopy density reduced."

        return f"Unknown target '{target}'."

    @tool
    def suppress(self, zone_id: str) -> str:
        """Attempt to extinguish an active wildfire in a zone.

        Args:
            zone_id: Zone identifier.

        Returns:
            Result message.
        """
        if not self._valid_zone(zone_id):
            return "Unknown zone."

        z = self._zone(zone_id)

        if not z.has_active_fire:
            return f"No active fire in {zone_id}."

        if z.fire_intensity >= 0.9:
            return "SUPPRESSION IMPOSSIBLE — fire has grown beyond control capacity."

        cost = 20 + int(math.floor(z.fire_intensity * 30.0))
        if not self._spend(cost):
            return "BUDGET EXHAUSTED."

        # Success probability
        success_prob = 1.0 - z.fire_intensity * 0.5
        if (
            self.config.hidden_weather_pattern == "dry"
            and self.config.current_season == 1  # Summer
        ):
            success_prob -= 0.20

        success_prob = max(0.0, min(1.0, success_prob))

        if self._rand() < success_prob:
            # Record severity before extinguishing
            z.burn_severity_last_fire = z.fire_intensity
            z.has_active_fire = False
            z.fire_intensity = 0.0
            # Suppression paradox (Rule 4): fuel remains; add +0.02 surface
            z.surface_fuel_load = min(3.0, z.surface_fuel_load + 0.02)
            return f"Suppression successful in {zone_id}. Fire extinguished."

        # Failure
        z.fire_intensity = min(1.0, z.fire_intensity + 0.1)
        return f"Suppression failed — fire intensifying in {zone_id}."

    @tool
    def advance_season(self, count: int = 1) -> dict:
        """Advance time by the specified number of seasons (1–4).

        Args:
            count: Number of seasons to advance (1–4).

        Returns:
            Dict with new season, year, events list, and healthy index if year-end.
        """
        count = max(1, min(4, count))
        all_events = []
        for _ in range(count):
            all_events.extend(self._advance_one_season())

        self.config.last_event_log = all_events[-10:]  # keep last 10 events

        result = {
            "current_season": SEASON_NAMES[self.config.current_season],
            "current_season_index": self.config.current_season,
            "current_year": self.config.current_year,
            "events": all_events,
            "budget": self.config.budget,
        }
        return result

    @tool
    def order_soil_sample(self, zone_id: str) -> str:
        """Order a laboratory soil analysis for a zone.

        Args:
            zone_id: Zone identifier.

        Returns:
            Qualitative soil analysis string.
        """
        if not self._valid_zone(zone_id):
            return "Unknown zone."

        if not self._spend(5):
            return "BUDGET EXHAUSTED."

        z = self._zone(zone_id)
        seed_q = _qualitative_seedbank(z.serotinous_seedbank)

        # Soil nitrogen: derived deterministically from zone properties (hidden stable value)
        nitro_val = 0.3 + (z.time_since_fire % 7) * 0.05 + z.surface_fuel_load * 0.1
        nitro_q = _qualitative_nitrogen(min(1.0, nitro_val))

        # Cryptic ecological note
        note = ""
        if z.serotinous_seedbank > 0.5 and z.time_since_fire > 10:
            note = "Pine cones observed: mostly closed."
        elif z.serotinous_seedbank > 0.5 and z.time_since_fire <= 5:
            note = "Recent fire evidence: some open cones observed."
        elif z.serotinous_seedbank < 0.2:
            note = "Low seed viability — cones appear empty or degraded."
        else:
            note = "Soil structure appears typical for this successional stage."

        return (
            f"Soil analysis for {zone_id}:\n"
            f"  Seed bank: {seed_q}\n"
            f"  Soil nitrogen: {nitro_q}\n"
            f"  Ecological note: {note}"
        )

    @tool
    def declare_stable(self) -> str:
        """Attempt to win the episode by declaring the forest stable.

        Precondition: consecutive_healthy_years >= 3.

        Returns:
            Success or failure message.
        """
        if self.config.consecutive_healthy_years >= 3:
            self.config.is_active = False
            return "SUCCESS — Forest ecosystem stable for 3 consecutive years."

        return (
            f"Not yet — healthy_forest_index must remain ≥ 0.6 for 3 consecutive years. "
            f"Current streak: {self.config.consecutive_healthy_years}."
        )


TOOL_CLASS = WildFireDesk
