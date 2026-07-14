"""
WildFireDesk — A Wildland Fire Ecosystem Management Simulation

Manages a 5-zone dry coniferous forest landscape across seasonal cycles.
The agent conducts prescribed burns, thinning, and suppression to maintain
a Healthy Forest Index above 0.6 for 3 consecutive years without catastrophic fire.
"""

from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional
import math

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ZONE_IDS = ["zone_01", "zone_02", "zone_03", "zone_04", "zone_05"]
ADJACENT_MAP = {"zone_01": "zone_02", "zone_02": "zone_03", "zone_03": "zone_04",
                "zone_04": "zone_05", "zone_05": "zone_01"}

STAGE_ORDER = ["grassland", "shrubland", "young_forest", "mature_forest"]

INTENSITY_MAP = {"low": 0.3, "moderate": 0.5}

# Stage-dependent fuel multipliers
STAGE_SURFACE_MULT = {"grassland": 0.5, "shrubland": 1.2,
                      "young_forest": 1.0, "mature_forest": 0.8}
STAGE_LADDER_MULT = {"grassland": 0.3, "shrubland": 1.5,
                     "young_forest": 1.0, "mature_forest": 0.6}

ANNUAL_BUDGET = 120

# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _qualitative(value: float, lo: float = 0.3, hi: float = 0.6) -> str:
    """Map a numeric value to a qualitative category (low/moderate/high)."""
    if value < lo:
        return "low"
    if value < hi:
        return "moderate"
    return "high"


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 Models
# ---------------------------------------------------------------------------

class VegetationZone(BaseModel):
    """A single vegetation zone in the 5-zone landscape."""
    zone_id: str = Field(..., pattern=r"^zone_0[1-5]$",
                         description="Unique identifier: zone_01 through zone_05")
    successional_stage: str = Field(default="young_forest",
                                    description="Current ecological stage")
    # Hidden numeric fields — kept in model_dump for state round-trip but
    # never revealed verbatim to the agent (only qualitative categories).
    surface_fuel_load: float = Field(default=0.3, ge=0.0, le=3.0,
                                     description="Mass of litter, duff, and woody debris (hidden)")
    ladder_fuel_density: float = Field(default=0.2, ge=0.0, le=2.0,
                                       description="Vertical fuel continuity from understory (hidden)")
    canopy_bulk_density: float = Field(default=0.5, ge=0.0, le=1.5,
                                       description="Crown fuel mass per unit volume (hidden)")
    canopy_base_height: float = Field(default=3.0, ge=1.0, le=8.0,
                                      description="Height to lowest live branches in meters (hidden)")
    serotinous_seedbank: float = Field(default=0.3, ge=0.0, le=1.0,
                                       description="Viability of fire-dependent seeds (hidden)")
    time_since_fire: int = Field(default=5, ge=0, description="Seasons since last burn")
    burn_severity_last_fire: float = Field(default=0.0, ge=0.0, le=1.0,
                                           description="Severity of most recent fire")
    has_active_fire: bool = Field(default=False,
                                  description="Whether wildfire is currently burning")
    fire_intensity: float = Field(default=0.0, ge=0.0, le=1.0,
                                  description="Current wildfire intensity if active")

    @field_validator("successional_stage")
    @classmethod
    def _validate_stage(cls, v: str) -> str:
        allowed = {"grassland", "shrubland", "young_forest", "mature_forest"}
        if v not in allowed:
            raise ValueError(f"Invalid successional_stage: {v}")
        return v


class ForestState(BaseModel):
    """Top-level scenario state holding all simulation data."""
    current_season: int = Field(default=0, ge=0, le=3,
                                description="0=Spring, 1=Summer, 2=Fall, 3=Winter")
    current_year: int = Field(default=1, ge=1, description="Year counter")
    is_active: bool = Field(default=True, description="True while episode is ongoing")
    total_calls: int = Field(default=0, ge=0, description="Total tool calls made so far")
    budget: int = Field(default=ANNUAL_BUDGET, ge=0,
                        description="Remaining annual budget units")
    budget_spent_this_year: int = Field(default=0, ge=0,
                                        description="Budget spent since last reset")
    healthy_forest_index: Optional[float] = Field(default=None,
                                                  description="Composite health index computed year-end")
    consecutive_healthy_years: int = Field(default=0, ge=0,
                                           description="Years with HFI >= 0.6")
    catastrophic_fire_occurred: bool = Field(default=False,
                                             description="True if any zone had severity >= 0.9 this year")
    last_event_log: List[str] = Field(default_factory=list,
                                      description="Events from last season")
    # Hidden weather — kept in model_dump for state round-trip but never
    # revealed verbatim to the agent (only inferred from ignition frequency).
    hidden_weather_pattern: str = Field(default="dry",
                                        description="Per-episode weather: 'dry' or 'wet'")
    zones: Dict[str, VegetationZone] = Field(default_factory=dict,
                                             description="Vegetation zones keyed by zone_id")
    rng_counter: int = Field(default=0, ge=0,
                             description="Deterministic RNG state counter")
    thin_ladder_done_this_year: Dict[str, bool] = Field(default_factory=dict,
                                                        description="Zones with ladder thin this year")
    thin_surface_done_this_season: Dict[str, bool] = Field(default_factory=dict,
                                                           description="Zones with surface thin this season")

    @field_validator("hidden_weather_pattern")
    @classmethod
    def _validate_weather(cls, v: str) -> str:
        if v not in ("dry", "wet"):
            raise ValueError("hidden_weather_pattern must be 'dry' or 'wet'")
        return v


def _build_default_zones() -> Dict[str, VegetationZone]:
    """Create the initial 5 zones with default parameters from the research report."""
    return {
        "zone_01": VegetationZone(
            zone_id="zone_01", successional_stage="young_forest",
            surface_fuel_load=0.3, ladder_fuel_density=0.2,
            canopy_bulk_density=0.5, canopy_base_height=3.0,
            serotinous_seedbank=0.3, time_since_fire=5
        ),
        "zone_02": VegetationZone(
            zone_id="zone_02", successional_stage="young_forest",
            surface_fuel_load=0.35, ladder_fuel_density=0.15,
            canopy_bulk_density=0.5, canopy_base_height=3.5,
            serotinous_seedbank=0.25, time_since_fire=7
        ),
        "zone_03": VegetationZone(
            zone_id="zone_03", successional_stage="mature_forest",
            surface_fuel_load=0.5, ladder_fuel_density=0.4,
            canopy_bulk_density=0.6, canopy_base_height=5.0,
            serotinous_seedbank=0.4, time_since_fire=15
        ),
        "zone_04": VegetationZone(
            zone_id="zone_04", successional_stage="shrubland",
            surface_fuel_load=0.15, ladder_fuel_density=0.1,
            canopy_bulk_density=0.3, canopy_base_height=1.0,
            serotinous_seedbank=0.5, time_since_fire=3
        ),
        "zone_05": VegetationZone(
            zone_id="zone_05", successional_stage="young_forest",
            surface_fuel_load=0.4, ladder_fuel_density=0.25,
            canopy_bulk_density=0.5, canopy_base_height=3.0,
            serotinous_seedbank=0.3, time_since_fire=6
        ),
    }


DATABASE_SCHEMA = [VegetationZone, ForestState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class WildFireDesk:
    """A wildland fire ecosystem management simulation.

    Manage a 5-zone forest landscape through seasonal cycles. Tools allow
    survey, prescribed burn, thin, suppress, advance time, soil sampling,
    and declaring stability. The goal is HFI >= 0.6 for 3 consecutive years.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ForestState(**config)

        # Auto-populate zones if not provided
        if not self.config.zones:
            self.config.zones = _build_default_zones()

        # Deterministically assign weather pattern if not explicitly given
        if "hidden_weather_pattern" not in config:
            v = self._rand_float()
            self.config.hidden_weather_pattern = "dry" if v < 0.7 else "wet"

    # ------------------------------------------------------------------ #
    # Private helpers — deterministic PRNG via simple LCG
    # ------------------------------------------------------------------ #

    def _rand_float(self) -> float:
        """Deterministic pseudo-random float in [0, 1) using LCG.

        Never calls random(), hash(), or any non-deterministic function.
        The same rng_counter always produces the same result.
        """
        self.config.rng_counter += 1
        state = (4242 + self.config.rng_counter) * 1103515245 + 12345
        state = (state // 65536) % 32768
        return state / 32768.0

    def _check_active(self) -> Optional[str]:
        """Return None if episode is active, else error string."""
        if not self.config.is_active:
            return "Episode already ended."
        if self.config.total_calls >= 250:
            self.config.is_active = False
            return "Call limit (250) exceeded — episode ended."
        return None

    def _validate_zone(self, zone_id: str) -> Optional[str]:
        """Return None if valid, or an error string if invalid."""
        if zone_id not in ZONE_IDS:
            return "Unknown zone."
        return None

    def _check_budget(self, cost: int) -> Optional[str]:
        """Return None if budget sufficient, else error string."""
        if self.config.budget < cost:
            return "BUDGET EXHAUSTED."
        return None

    def _spend_budget(self, cost: int) -> None:
        """Deduct from budget and track spending."""
        self.config.budget -= cost
        self.config.budget_spent_this_year += cost

    def _qualitative_report(self, zone: VegetationZone) -> Dict[str, str]:
        """Build the qualitative fuel report (never reveals exact numbers)."""
        return {
            "surface_fuel": _qualitative(zone.surface_fuel_load),
            "ladder_fuel": _qualitative(zone.ladder_fuel_density),
            "canopy_density": _qualitative(zone.canopy_bulk_density),
            "canopy_base": _qualitative(zone.canopy_base_height, lo=2.0, hi=4.0),
        }

    def _check_crown_fire_threshold(self, zone: VegetationZone) -> bool:
        """Check if ladder fuel and canopy height enable automatic crown fire.

        When ladder_fuel_density > 0.6 AND canopy_base_height < 4.0,
        any fire transitions to crown fire (severity >= 0.8).
        """
        return zone.ladder_fuel_density > 0.6 and zone.canopy_base_height < 4.0

    def _compute_actual_burn_severity(self, zone: VegetationZone,
                                       target_intensity: float) -> float:
        """Compute actual fire severity from target and hidden fuel loads."""
        return target_intensity * (1.0 + zone.surface_fuel_load * 0.2
                                   + zone.ladder_fuel_density * 0.3)

    def _resolve_burn_cost(self, zone_id: str) -> int:
        """Apply combo discounts to prescribe_burn cost."""
        cost = 25
        if self.config.thin_ladder_done_this_year.get(zone_id, False):
            cost = 15
        if self.config.thin_surface_done_this_season.get(zone_id, False):
            cost = 10
        return cost

    def _compute_healthy_forest_index(self) -> float:
        """Compute the year-end healthy forest index.

        Formula:
          0.3 * (1 - avg_fuel_danger) + 0.3 * biodiversity_score
          + 0.4 * catastrophe_bonus
        """
        zones = list(self.config.zones.values())
        n = len(zones)
        if n == 0:
            return 0.0

        total_danger = 0.0
        for z in zones:
            surface_danger = z.surface_fuel_load / 3.0
            ladder_danger = z.ladder_fuel_density / 2.0
            total_danger += (surface_danger + ladder_danger) / 2.0
        avg_fuel_danger = total_danger / n

        stages = sorted(set(z.successional_stage for z in zones))
        num_stages = len(stages)
        if num_stages >= 3:
            biodiversity_score = 0.8
        else:
            biodiversity_score = 0.4 + 0.1 * num_stages

        catastrophe_bonus = 1.0 if not self.config.catastrophic_fire_occurred else 0.0

        hfi = (0.3 * (1.0 - avg_fuel_danger)
               + 0.3 * biodiversity_score
               + 0.4 * catastrophe_bonus)
        return max(0.0, min(1.0, hfi))

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #

    @tool
    def survey_zone(self, zone_id: str) -> dict:
        """Survey a specific zone for observable data and qualitative fuel report.

        Args:
            zone_id: Identifier of the zone to survey (e.g., 'zone_01').

        Returns:
            Dict with observable fields and qualitative fuel report.
        """
        active_err = self._check_active()
        if active_err:
            return {"error": active_err}

        err = self._validate_zone(zone_id)
        if err:
            return {"error": err}

        self.config.total_calls += 1

        zone = self.config.zones[zone_id]
        report = self._qualitative_report(zone)

        result = {
            "zone_id": zone_id,
            "successional_stage": zone.successional_stage,
            "time_since_fire": zone.time_since_fire,
            "burn_severity_last_fire": zone.burn_severity_last_fire,
            "has_active_fire": zone.has_active_fire,
            "qualitative_fuel_report": report,
        }
        if zone.has_active_fire:
            result["fire_intensity"] = zone.fire_intensity

        return result

    @tool
    def survey_landscape(self) -> dict:
        """Survey the entire landscape for a summary of all zones and global state.

        Returns:
            Landscape summary dict.
        """
        active_err = self._check_active()
        if active_err:
            return {"error": active_err}

        self.config.total_calls += 1

        zones_summary = {}
        for zid in ZONE_IDS:
            if zid in self.config.zones:
                z = self.config.zones[zid]
                zones_summary[zid] = {
                    "successional_stage": z.successional_stage,
                    "time_since_fire": z.time_since_fire,
                    "has_active_fire": z.has_active_fire,
                }

        result = {
            "zones": zones_summary,
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "budget": self.config.budget,
            "consecutive_healthy_years": self.config.consecutive_healthy_years,
        }
        if self.config.healthy_forest_index is not None:
            result["healthy_forest_index"] = self.config.healthy_forest_index

        return result

    @tool
    def prescribe_burn(self, zone_id: str, intensity: str = "low") -> str:
        """Conduct a controlled burn in the specified zone.

        Only accepted in Spring (season 0) or Fall (season 2). Hidden weather
        pattern affects escape risk. Fuel loads affect actual severity.

        Args:
            zone_id: Zone to burn.
            intensity: Target intensity: 'low' or 'moderate'.

        Returns:
            Result message describing the burn outcome.
        """
        active_err = self._check_active()
        if active_err:
            return active_err

        err = self._validate_zone(zone_id)
        if err:
            return err

        if intensity not in ("low", "moderate"):
            return "Invalid intensity. Choose 'low' or 'moderate'."

        zone = self.config.zones[zone_id]

        if zone.has_active_fire:
            return "Cannot burn — wildfire already active."

        cost = self._resolve_burn_cost(zone_id)
        budget_err = self._check_budget(cost)
        if budget_err:
            return budget_err

        if self.config.current_season not in (0, 2):
            return ("Burn refused — conditions unsuitable. "
                    "Prescribed burns require Spring or Fall conditions.")

        # All validation passed — count the call and spend budget
        self.config.total_calls += 1
        self._spend_budget(cost)

        # ---- Hidden checks ----
        target_intensity_val = INTENSITY_MAP[intensity]

        # Check 1: Crown fire threshold
        if self._check_crown_fire_threshold(zone):
            crown_severity = 0.8 + self._rand_float() * 0.2
            zone.burn_severity_last_fire = crown_severity
            zone.time_since_fire = 0
            zone.has_active_fire = False
            zone.fire_intensity = 0.0

            zone.canopy_bulk_density = max(0.0, zone.canopy_bulk_density * 0.3)
            zone.surface_fuel_load = max(0.0, zone.surface_fuel_load * 0.2)
            zone.ladder_fuel_density = max(0.0, zone.ladder_fuel_density * 0.2)
            zone.canopy_base_height = max(1.0, zone.canopy_base_height * 1.2)
            zone.serotinous_seedbank = min(1.0, zone.serotinous_seedbank + 0.1)

            if crown_severity >= 0.9:
                self.config.catastrophic_fire_occurred = True

            sv = "low"
            if crown_severity >= 0.4:
                sv = "moderate"
            if crown_severity >= 0.7:
                sv = "high"
            return f"CROWN FIRE — fire transitioned to canopy. Severity: {sv}."

        # Check 2: Escape from weather conditions
        escape_chance = 0.0
        weather = self.config.hidden_weather_pattern
        if weather == "dry":
            if self.config.current_season == 2:      # Fall
                escape_chance = 0.30
            elif self.config.current_season == 0:    # Spring
                escape_chance = 0.10

        escaped = self._rand_float() < escape_chance

        # Check 3: Actual severity from fuel loads
        actual_severity = self._compute_actual_burn_severity(zone, target_intensity_val)
        if actual_severity > 0.7:
            escaped = True

        if escaped:
            zone.has_active_fire = True
            zone.fire_intensity = 0.5
            return "PRESCRIBED BURN ESCAPED — wildfire now active in " + zone_id + "."

        # ---- Successful controlled burn ----
        zone.surface_fuel_load = max(0.0, zone.surface_fuel_load * 0.4)
        zone.ladder_fuel_density = max(0.0, zone.ladder_fuel_density * 0.6)
        zone.canopy_base_height = min(8.0, zone.canopy_base_height + 0.3)
        zone.time_since_fire = 0
        zone.serotinous_seedbank = min(1.0, zone.serotinous_seedbank + 0.1)
        zone.burn_severity_last_fire = actual_severity

        severity_label = "low-intensity surface fire"
        if actual_severity >= 0.4:
            severity_label = "moderate surface fire"
        if actual_severity >= 0.7:
            severity_label = "high severity surface fire"

        return f"Prescribed burn successful — {zone_id}: {severity_label}."

    @tool
    def thin(self, zone_id: str, target: str = "ladder") -> str:
        """Perform mechanical fuel treatment in a zone.

        Args:
            zone_id: Zone to thin.
            target: What to remove: 'ladder', 'surface', or 'crown'.

        Returns:
            Result message describing the thinning outcome.
        """
        active_err = self._check_active()
        if active_err:
            return active_err

        err = self._validate_zone(zone_id)
        if err:
            return err

        if target not in ("ladder", "surface", "crown"):
            return "Invalid target. Choose 'ladder', 'surface', or 'crown'."

        zone = self.config.zones[zone_id]

        if zone.has_active_fire:
            return "Cannot thin — wildfire active."

        costs = {"ladder": 15, "surface": 15, "crown": 20}
        cost = costs[target]

        budget_err = self._check_budget(cost)
        if budget_err:
            return budget_err

        # All validation passed — count the call and spend budget
        self.config.total_calls += 1
        self._spend_budget(cost)

        if target == "ladder":
            zone.ladder_fuel_density = max(0.05, zone.ladder_fuel_density * 0.5)
            zone.canopy_base_height = min(8.0, zone.canopy_base_height + 0.5)
            zone.surface_fuel_load = min(3.0, zone.surface_fuel_load + 0.05)
            self.config.thin_ladder_done_this_year[zone_id] = True
            return f"Thinning complete — ladder fuels reduced in {zone_id}."

        elif target == "surface":
            zone.surface_fuel_load = max(0.05, zone.surface_fuel_load * 0.6)
            self.config.thin_surface_done_this_season[zone_id] = True
            return f"Thinning complete — surface fuels reduced in {zone_id}."

        else:   # crown
            zone.canopy_bulk_density = max(0.0, zone.canopy_bulk_density * 0.7)
            zone.surface_fuel_load = min(3.0, zone.surface_fuel_load + 0.1)
            zone.serotinous_seedbank = max(0.0, zone.serotinous_seedbank - 0.02)
            return f"Thinning complete — canopy density reduced in {zone_id}."

    @tool
    def suppress(self, zone_id: str) -> str:
        """Attempt to extinguish an active wildfire in the zone.

        Cost = 20 + floor(fire_intensity * 30). Success depends on intensity,
        weather, and season. Fire at intensity >= 0.9 is unstoppable.

        Args:
            zone_id: Zone with active fire.

        Returns:
            Result message.
        """
        active_err = self._check_active()
        if active_err:
            return active_err

        err = self._validate_zone(zone_id)
        if err:
            return err

        zone = self.config.zones[zone_id]

        if not zone.has_active_fire:
            return "No active fire in this zone."

        if zone.fire_intensity >= 0.9:
            return "SUPPRESSION IMPOSSIBLE — fire has grown beyond control capacity."

        cost = 20 + int(math.floor(zone.fire_intensity * 30))
        budget_err = self._check_budget(cost)
        if budget_err:
            return budget_err

        # Compute success probability
        success_prob = 1.0 - (zone.fire_intensity * 0.5)
        weather = self.config.hidden_weather_pattern
        if weather == "dry" and self.config.current_season == 1:
            success_prob = max(0.0, success_prob - 0.2)

        # All validation passed — count the call and spend budget
        self.config.total_calls += 1
        self._spend_budget(cost)

        if self._rand_float() < success_prob:
            zone.burn_severity_last_fire = zone.fire_intensity
            if zone.burn_severity_last_fire >= 0.9:
                self.config.catastrophic_fire_occurred = True

            zone.has_active_fire = False
            zone.fire_intensity = 0.0
            zone.time_since_fire = 0
            zone.surface_fuel_load = min(3.0, zone.surface_fuel_load + 0.02)

            return (f"Suppression successful — fire extinguished in {zone_id}. "
                    f"Recorded severity: {zone.burn_severity_last_fire:.2f}.")
        else:
            zone.fire_intensity = min(1.0, zone.fire_intensity + 0.1)
            return (f"Suppression failed — fire intensifying. "
                    f"Current intensity: {zone.fire_intensity:.2f}.")

    @tool
    def advance_season(self, count: int = 1) -> dict:
        """Advance time by the specified number of seasons (1-4).

        Processes fuel accumulation, natural ignition, fire spread,
        ecological succession, serotiny decay, post-fire regeneration,
        and year-end health index computation.

        Args:
            count: Number of seasons to advance (1-4).

        Returns:
            Dict with new season, year, events list, and optional health index.
        """
        active_err = self._check_active()
        if active_err:
            return {"error": active_err}

        if count < 1 or count > 4:
            return {"error": "Count must be between 1 and 4 seasons."}

        # Validation passed — count the call
        self.config.total_calls += 1

        events = []
        computed_hfi_this_call = False

        for _ in range(count):
            self.config.current_season += 1
            if self.config.current_season > 3:
                self.config.current_season = 0
                self.config.current_year += 1

                self.config.healthy_forest_index = self._compute_healthy_forest_index()
                computed_hfi_this_call = True

                if self.config.healthy_forest_index >= 0.6:
                    self.config.consecutive_healthy_years += 1
                else:
                    self.config.consecutive_healthy_years = 0

                self.config.budget = ANNUAL_BUDGET
                self.config.budget_spent_this_year = 0
                self.config.catastrophic_fire_occurred = False
                self.config.thin_ladder_done_this_year = {}

                events.append(f"Year {self.config.current_year} begins — "
                              f"budget reset to {ANNUAL_BUDGET}.")
                events.append(f"Healthy Forest Index: "
                              f"{self.config.healthy_forest_index:.4f} "
                              f"(consecutive healthy years: "
                              f"{self.config.consecutive_healthy_years})")

            self.config.thin_surface_done_this_season = {}

            # ---- 1. Fuel accumulation (zones without active fire) ----
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if not z.has_active_fire:
                    surf_rate = (0.04
                                 * (1.0 + z.time_since_fire / 20.0)
                                 * STAGE_SURFACE_MULT.get(z.successional_stage, 1.0))
                    z.surface_fuel_load = min(3.0, z.surface_fuel_load + surf_rate)

                    ladder_rate = (0.03
                                   * (1.0 + z.time_since_fire / 20.0)
                                   * STAGE_LADDER_MULT.get(z.successional_stage, 1.0))
                    z.ladder_fuel_density = min(2.0, z.ladder_fuel_density + ladder_rate)

                    z.time_since_fire += 1

            # ---- 2. Natural ignition (Summer only) ----
            if self.config.current_season == 1:
                ign_prob = 0.20 if self.config.hidden_weather_pattern == "dry" else 0.10

                if self._rand_float() < ign_prob:
                    idx = int(self._rand_float() * 5)
                    zid = ZONE_IDS[idx]
                    z = self.config.zones[zid]
                    if z.surface_fuel_load > 0.5 and z.ladder_fuel_density > 0.3:
                        z.has_active_fire = True
                        z.fire_intensity = 0.3 + (z.surface_fuel_load * 0.1)
                        events.append(f"Lightning ignition — {zid}: "
                                      f"wildfire started (intensity "
                                      f"{z.fire_intensity:.2f}).")
                    else:
                        events.append(f"Lightning strike in {zid} — "
                                      f"fuels too sparse to carry fire.")

            # ---- 3. Active fire escalation ----
            intensity_deltas = {}
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if z.has_active_fire:
                    growth = 0.1 + (z.ladder_fuel_density * 0.15)
                    if (self.config.hidden_weather_pattern == "dry"
                            and self.config.current_season == 1):
                        growth += 0.05
                    adj_id = ADJACENT_MAP[zid]
                    if (adj_id in self.config.zones
                            and self.config.zones[adj_id].has_active_fire):
                        growth *= 2.0
                    intensity_deltas[zid] = growth

            for zid, delta in intensity_deltas.items():
                z = self.config.zones[zid]
                z.fire_intensity = min(1.0, z.fire_intensity + delta)

            # ---- 4. Fire spread ----
            new_ignitions = []
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if z.has_active_fire and z.fire_intensity >= 0.7:
                    spread_prob = z.ladder_fuel_density * 0.30
                    if self._rand_float() < spread_prob:
                        target_id = ADJACENT_MAP[zid]
                        target = self.config.zones[target_id]
                        if not target.has_active_fire:
                            new_ignitions.append(target_id)
                            events.append(f"Fire spread — {zid} -> {target_id}.")

            for target_id in new_ignitions:
                t = self.config.zones[target_id]
                t.has_active_fire = True
                t.fire_intensity = 0.3

            # ---- 5. Ecological succession ----
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                stage = z.successional_stage
                next_stage = None
                if stage == "grassland" and z.time_since_fire >= 8:
                    next_stage = "shrubland"
                elif (stage == "shrubland"
                      and z.time_since_fire >= 16
                      and z.serotinous_seedbank > 0.2):
                    next_stage = "young_forest"
                elif (stage == "young_forest"
                      and z.time_since_fire >= 30
                      and z.serotinous_seedbank > 0.2):
                    next_stage = "mature_forest"

                if next_stage is not None:
                    z.successional_stage = next_stage
                    events.append(f"Succession — {zid}: {stage} -> {next_stage}.")

            # ---- 6. Serotiny decay ----
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if z.time_since_fire > 10 and z.serotinous_seedbank > 0:
                    z.serotinous_seedbank = max(0.0, z.serotinous_seedbank - 0.02)

            # ---- 7. Post-fire regeneration ----
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if z.time_since_fire == 1:
                    if 0.2 <= z.burn_severity_last_fire <= 0.7:
                        z.serotinous_seedbank = min(1.0,
                                                    z.serotinous_seedbank + 0.15)
                    elif z.burn_severity_last_fire > 0.9:
                        z.serotinous_seedbank = max(0.0,
                                                    z.serotinous_seedbank - 0.3)
                        if self._rand_float() < 0.20:
                            cur_idx = (STAGE_ORDER.index(z.successional_stage)
                                       if z.successional_stage in STAGE_ORDER
                                       else -1)
                            if cur_idx > 0:
                                prev_stage = STAGE_ORDER[cur_idx - 1]
                                events.append(f"Type conversion — {zid}: "
                                              f"{z.successional_stage} -> "
                                              f"{prev_stage} (crown fire).")
                                z.successional_stage = prev_stage

            # ---- 8. Fire burnout at max intensity ----
            for zid in ZONE_IDS:
                z = self.config.zones[zid]
                if z.has_active_fire and z.fire_intensity >= 1.0:
                    z.burn_severity_last_fire = 1.0
                    z.has_active_fire = False
                    z.fire_intensity = 0.0
                    z.surface_fuel_load = max(0.0, z.surface_fuel_load * 0.1)
                    z.ladder_fuel_density = max(0.0, z.ladder_fuel_density * 0.1)
                    z.canopy_bulk_density = max(0.0, z.canopy_bulk_density * 0.2)
                    z.canopy_base_height = max(1.0, z.canopy_base_height * 1.5)
                    z.time_since_fire = 0
                    self.config.catastrophic_fire_occurred = True
                    events.append(f"Fire burnout — {zid}: "
                                  f"catastrophic crown fire (severity 1.0).")

        self.config.last_event_log = events

        result = {
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "events": events,
        }

        if computed_hfi_this_call:
            result["healthy_forest_index"] = self.config.healthy_forest_index

        return result

    @tool
    def order_soil_sample(self, zone_id: str) -> str:
        """Order a laboratory analysis of soil nutrients and seed bank viability.

        Args:
            zone_id: Zone to sample.

        Returns:
            Analysis report string.
        """
        active_err = self._check_active()
        if active_err:
            return active_err

        err = self._validate_zone(zone_id)
        if err:
            return err

        budget_err = self._check_budget(5)
        if budget_err:
            return budget_err

        # All validation passed — count the call and spend budget
        self.config.total_calls += 1
        self._spend_budget(5)

        zone = self.config.zones[zone_id]

        seedbank_q = _qualitative(zone.serotinous_seedbank, lo=0.3, hi=0.6)
        nitrogen_q = _qualitative(0.5, lo=0.3, hi=0.6)

        lines = [
            f"Soil Analysis — {zone_id}:",
            f"  Seed bank: {seedbank_q}",
            f"  Soil nitrogen: {nitrogen_q}",
        ]

        note = None
        if zone.serotinous_seedbank > 0.5 and zone.time_since_fire > 10:
            note = "Pine cones observed: mostly closed."
        elif zone.serotinous_seedbank < 0.2 and zone.time_since_fire < 5:
            note = "Limited serotinous seed presence detected."
        elif zone.time_since_fire > 20:
            note = "Deep organic layer; infrequent fire return interval."

        if note:
            lines.append(f"  Ecological note: {note}")

        return "\n".join(lines)

    @tool
    def declare_stable(self) -> str:
        """Attempt to win the episode.

        Requires consecutive_healthy_years >= 3.

        Returns:
            Success or failure message.
        """
        active_err = self._check_active()
        if active_err:
            return active_err

        # No validation to fail — count the call immediately
        self.config.total_calls += 1

        if self.config.consecutive_healthy_years >= 3:
            self.config.is_active = False
            return "SUCCESS — Forest ecosystem stable for 3 consecutive years."
        else:
            return (f"Not yet — healthy_forest_index must remain >= 0.6 for "
                    f"3 consecutive years. Current streak: "
                    f"{self.config.consecutive_healthy_years}.")


TOOL_CLASS = WildFireDesk
