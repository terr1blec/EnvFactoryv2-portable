"""
Tide Pool Observatory — A simulated rocky-intertidal ecosystem where the agent
discovers hidden ecological rules (keystone predation, trophic cascades,
competitive hierarchies, facilitative mutualisms) by introducing species,
adjusting conditions, advancing tides, and observing interactions.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import random

from src.utils.decorator import tool

# ============================================================
# Internal species reference data (immutable constants)
# ============================================================

_ZONE_ORDER = {"high": 0, "middle": 1, "low": 2}

_SPECIES_DEFS = {
    "mytilus_californianus": {
        "common_name": "California Mussel",
        "trophic_level": "filter_feeder",
        "preferred_zone": "middle",
        "temp_tolerance_min": 5.0,
        "temp_tolerance_max": 28.0,
        "salinity_tolerance_min": 25.0,
        "salinity_tolerance_max": 40.0,
        "desiccation_resistance": 0.6,
        "competitive_ability": 0.9,
        "prey_ids": [],
        "facilitates": ["porphyra_sp"],
        "facilitated_by": ["porphyra_sp"],
        "is_keystone": False,
        "individual_mass": 0.5,
        "is_sessile": True,
        "recovery_rate": 0.2,
    },
    "pisaster_ochraceus": {
        "common_name": "Ochre Sea Star",
        "trophic_level": "top_predator",
        "preferred_zone": "low",
        "temp_tolerance_min": 5.0,
        "temp_tolerance_max": 22.0,
        "salinity_tolerance_min": 28.0,
        "salinity_tolerance_max": 35.0,
        "desiccation_resistance": 0.3,
        "competitive_ability": 0.0,
        "prey_ids": ["mytilus_californianus", "semibalanus_cariosus", "lottia_pelta"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": True,
        "individual_mass": 2.0,
        "is_sessile": False,
        "recovery_rate": 0.15,
    },
    "balanus_glandula": {
        "common_name": "Acorn Barnacle",
        "trophic_level": "filter_feeder",
        "preferred_zone": "high",
        "temp_tolerance_min": 3.0,
        "temp_tolerance_max": 30.0,
        "salinity_tolerance_min": 20.0,
        "salinity_tolerance_max": 42.0,
        "desiccation_resistance": 0.9,
        "competitive_ability": 0.6,
        "prey_ids": [],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.3,
        "is_sessile": True,
        "recovery_rate": 0.3,
    },
    "semibalanus_cariosus": {
        "common_name": "Thatched Barnacle",
        "trophic_level": "filter_feeder",
        "preferred_zone": "middle",
        "temp_tolerance_min": 4.0,
        "temp_tolerance_max": 26.0,
        "salinity_tolerance_min": 25.0,
        "salinity_tolerance_max": 38.0,
        "desiccation_resistance": 0.65,
        "competitive_ability": 0.65,
        "prey_ids": [],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.35,
        "is_sessile": True,
        "recovery_rate": 0.25,
    },
    "pollicipes_polymerus": {
        "common_name": "Gooseneck Barnacle",
        "trophic_level": "filter_feeder",
        "preferred_zone": "middle",
        "temp_tolerance_min": 5.0,
        "temp_tolerance_max": 25.0,
        "salinity_tolerance_min": 26.0,
        "salinity_tolerance_max": 37.0,
        "desiccation_resistance": 0.6,
        "competitive_ability": 0.7,
        "prey_ids": [],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.4,
        "is_sessile": True,
        "recovery_rate": 0.2,
    },
    "porphyra_sp": {
        "common_name": "Porphyra (Red Algae)",
        "trophic_level": "producer",
        "preferred_zone": "high",
        "temp_tolerance_min": 2.0,
        "temp_tolerance_max": 30.0,
        "salinity_tolerance_min": 20.0,
        "salinity_tolerance_max": 40.0,
        "desiccation_resistance": 0.85,
        "competitive_ability": 0.3,
        "prey_ids": [],
        "facilitates": ["mytilus_californianus"],
        "facilitated_by": ["mytilus_californianus"],
        "is_keystone": False,
        "individual_mass": 0.15,
        "is_sessile": True,
        "recovery_rate": 0.3,
    },
    "fucus_distichus": {
        "common_name": "Rockweed",
        "trophic_level": "producer",
        "preferred_zone": "middle",
        "temp_tolerance_min": 4.0,
        "temp_tolerance_max": 24.0,
        "salinity_tolerance_min": 25.0,
        "salinity_tolerance_max": 36.0,
        "desiccation_resistance": 0.5,
        "competitive_ability": 0.2,
        "prey_ids": [],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.2,
        "is_sessile": True,
        "recovery_rate": 0.2,
    },
    "lottia_pelta": {
        "common_name": "Shield Limpet",
        "trophic_level": "grazer",
        "preferred_zone": "high",
        "temp_tolerance_min": 5.0,
        "temp_tolerance_max": 28.0,
        "salinity_tolerance_min": 22.0,
        "salinity_tolerance_max": 40.0,
        "desiccation_resistance": 0.8,
        "competitive_ability": 0.0,
        "prey_ids": ["porphyra_sp", "fucus_distichus"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.4,
        "is_sessile": False,
        "recovery_rate": 0.25,
    },
    "littorina_sitkana": {
        "common_name": "Sitka Periwinkle",
        "trophic_level": "grazer",
        "preferred_zone": "high",
        "temp_tolerance_min": 3.0,
        "temp_tolerance_max": 30.0,
        "salinity_tolerance_min": 18.0,
        "salinity_tolerance_max": 42.0,
        "desiccation_resistance": 0.9,
        "competitive_ability": 0.0,
        "prey_ids": ["porphyra_sp"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.1,
        "is_sessile": False,
        "recovery_rate": 0.3,
    },
    "anthopleura_elegantissima": {
        "common_name": "Giant Green Anemone",
        "trophic_level": "predator",
        "preferred_zone": "low",
        "temp_tolerance_min": 6.0,
        "temp_tolerance_max": 22.0,
        "salinity_tolerance_min": 28.0,
        "salinity_tolerance_max": 35.0,
        "desiccation_resistance": 0.25,
        "competitive_ability": 0.0,
        "prey_ids": ["lottia_pelta", "littorina_sitkana"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 1.5,
        "is_sessile": False,
        "recovery_rate": 0.1,
    },
    "nucella_lamellosa": {
        "common_name": "Frilled Dogwinkle",
        "trophic_level": "predator",
        "preferred_zone": "low",
        "temp_tolerance_min": 4.0,
        "temp_tolerance_max": 24.0,
        "salinity_tolerance_min": 26.0,
        "salinity_tolerance_max": 36.0,
        "desiccation_resistance": 0.35,
        "competitive_ability": 0.0,
        "prey_ids": ["balanus_glandula", "semibalanus_cariosus"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.3,
        "is_sessile": False,
        "recovery_rate": 0.15,
    },
    "cancer_productus": {
        "common_name": "Red Rock Crab",
        "trophic_level": "predator",
        "preferred_zone": "low",
        "temp_tolerance_min": 5.0,
        "temp_tolerance_max": 23.0,
        "salinity_tolerance_min": 27.0,
        "salinity_tolerance_max": 36.0,
        "desiccation_resistance": 0.3,
        "competitive_ability": 0.0,
        "prey_ids": ["mytilus_californianus", "lottia_pelta", "littorina_sitkana"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 2.5,
        "is_sessile": False,
        "recovery_rate": 0.15,
    },
    "katharina_tunicata": {
        "common_name": "Black Chiton",
        "trophic_level": "grazer",
        "preferred_zone": "low",
        "temp_tolerance_min": 6.0,
        "temp_tolerance_max": 22.0,
        "salinity_tolerance_min": 27.0,
        "salinity_tolerance_max": 35.0,
        "desiccation_resistance": 0.3,
        "competitive_ability": 0.0,
        "prey_ids": ["porphyra_sp", "fucus_distichus"],
        "facilitates": [],
        "facilitated_by": [],
        "is_keystone": False,
        "individual_mass": 0.6,
        "is_sessile": False,
        "recovery_rate": 0.15,
    },
}

# ============================================================
# Pydantic models
# ============================================================

class Event(BaseModel):
    """An observable interaction recorded during tide cycles."""
    event_id: str = Field(..., description="Unique identifier for this event")
    tide_cycle: int = Field(..., ge=0, description="Which tide cycle this occurred in")
    event_type: str = Field(..., description="Type of event: predation, competition, facilitation, mortality, reproduction, migration, disturbance")
    description: str = Field(..., description="Natural language summary of what happened")
    species_involved: List[str] = Field(default_factory=list, description="species_ids involved")
    outcome: str = Field(default="", description="Brief result, e.g. 'mussel abundance decreased by 5'")


class Population(BaseModel):
    """An active population of a species in the pool."""
    population_id: str = Field(..., description="Unique identifier")
    species_id: str = Field(..., description="Reference to SpeciesReference.species_id")
    abundance: int = Field(default=1, ge=0, description="Number of individuals (0-100)")
    health: float = Field(default=1.0, ge=0.0, le=1.0, description="0-1 health. Declines from stress, predation, competition.")
    biomass: float = Field(default=0.0, ge=0.0, description="Computed as abundance x individual_mass")
    zone: str = Field(default="middle", description="Which zone they occupy")
    established: bool = Field(default=False, description="Becomes true after surviving 3+ tide cycles")


class SpeciesReference(BaseModel):
    """Immutable species information from the reference table."""
    species_id: str = Field(..., description="Unique species identifier")
    common_name: str = Field(..., description="Human-readable common name")
    trophic_level: str = Field(..., description="One of: producer, grazer, filter_feeder, predator, top_predator")
    preferred_zone: str = Field(..., description="One of: high, middle, low, any")
    temp_tolerance_min: float = Field(..., description="Lower lethal temperature in C")
    temp_tolerance_max: float = Field(..., description="Upper lethal temperature in C")
    salinity_tolerance_min: float = Field(..., description="Lower lethal salinity in ppt")
    salinity_tolerance_max: float = Field(..., description="Upper lethal salinity in ppt")
    desiccation_resistance: float = Field(..., ge=0.0, le=1.0, description="Probability of surviving one low-tide exposure")
    competitive_ability: float = Field(..., ge=0.0, le=1.0, description="Relative ability to win space competition")
    prey_ids: List[str] = Field(default_factory=list, description="IDs of species this one consumes")
    facilitates: List[str] = Field(default_factory=list, description="IDs of species this one facilitates")
    facilitated_by: List[str] = Field(default_factory=list, description="IDs of species that facilitate this one")
    is_keystone: bool = Field(default=False, description="Whether removal triggers a trophic cascade")


class Pool(BaseModel):
    """The container representing the tide pool environment."""
    pool_id: str = Field(default="pool-0", description="Unique identifier for this pool instance")
    name: str = Field(default="Mukkaw Bay Tide Pool", description="Human-readable label")
    tide_zone: str = Field(default="middle", description="One of: high, middle, low")
    water_temperature: float = Field(default=14.0, ge=8.0, le=25.0, description="Water temperature in C")
    salinity: float = Field(default=32.0, ge=28.0, le=38.0, description="Salinity in ppt")
    tide_state: str = Field(default="low", description="high or low")
    space_remaining: float = Field(default=70.0, ge=0.0, le=100.0, description="Abstract space units (0-100)")
    habitat_complexity: float = Field(default=0.2, ge=0.0, le=1.0, description="0-1 habitat complexity")
    biodiversity_score: float = Field(default=0.0, ge=0.0, le=1.0, description="Biodiversity score computed each tide cycle")
    stability_score: float = Field(default=1.0, ge=0.0, le=1.0, description="0-1 stability score")
    elapsed_tides: int = Field(default=0, ge=0, description="Total completed tide cycles")
    recent_events: List[Event] = Field(default_factory=list, description="Last 20 events")


class TidePoolObservatoryConfig(BaseModel):
    """Top-level scenario model holding the full state of the tide pool observatory."""
    pool: Pool = Field(default_factory=lambda: Pool(
        pool_id="pool-0",
        name="Mukkaw Bay Tide Pool",
        tide_zone="middle",
        water_temperature=14.0,
        salinity=32.0,
        tide_state="low",
        space_remaining=70.0,
        habitat_complexity=0.2,
        biodiversity_score=0.0,
        stability_score=1.0,
        elapsed_tides=0,
        recent_events=[],
    ), description="The tide pool environment")
    populations: Dict[str, Population] = Field(default_factory=dict, description="Populations keyed by population_id")
    next_pop_id: int = Field(default=0, ge=0, description="Counter for generating population IDs")
    next_event_id: int = Field(default=0, ge=0, description="Counter for generating event IDs")
    cascade_cycles_without_pisaster: int = Field(default=0, ge=0, description="Consecutive tide cycles without Pisaster")
    cascade_active: bool = Field(default=False, description="Whether the trophic cascade is active")
    abundance_history: List[int] = Field(default_factory=list, description="Total abundance for last cycles (for stability)")
    health_history: Dict[str, List[float]] = Field(default_factory=dict, description="Health history per population for trend detection")
    initialized: bool = Field(default=False, description="Whether initial populations have been seeded")

    model_config = {"extra": "forbid"}


DATABASE_SCHEMA = [Event, Population, SpeciesReference, Pool, TidePoolObservatoryConfig]


# ============================================================
# Environment class
# ============================================================

class TidePoolObservatory:
    """A simulated rocky-intertidal ecosystem where the agent discovers
    hidden ecological rules through experimentation."""

    def __init__(self, config: dict):
        self.config = TidePoolObservatoryConfig(**config)
        if not self.config.initialized:
            self._seed_initial_populations()
            self.config.initialized = True

    # ── Internal helpers ──────────────────────────────────────────

    def _species(self, species_id: str) -> dict:
        """Look up species definition from the internal table."""
        return _SPECIES_DEFS[species_id]

    def _all_species_ids(self) -> List[str]:
        """Return sorted list of all known species IDs."""
        return sorted(_SPECIES_DEFS.keys())

    def _make_event(self, event_type: str, description: str,
                    species_involved: Optional[List[str]] = None,
                    outcome: str = "") -> Event:
        """Create a new Event and append it to recent_events (capped at 20)."""
        eid = f"evt-{self.config.next_event_id}"
        self.config.next_event_id += 1
        evt = Event(
            event_id=eid,
            tide_cycle=self.config.pool.elapsed_tides,
            event_type=event_type,
            description=description,
            species_involved=species_involved or [],
            outcome=outcome,
        )
        self.config.pool.recent_events.append(evt)
        # Keep only the last 20
        if len(self.config.pool.recent_events) > 20:
            self.config.pool.recent_events = self.config.pool.recent_events[-20:]
        return evt

    def _make_pop_id(self) -> str:
        pid = f"pop-{self.config.next_pop_id}"
        self.config.next_pop_id += 1
        return pid

    def _rng(self, seed_offset: int = 0) -> random.Random:
        """Deterministic RNG seeded from elapsed_tides and offset."""
        return random.Random(self.config.pool.elapsed_tides * 1000 + seed_offset)

    def _zone_step_diff(self, preferred: str, actual: str) -> int:
        return abs(_ZONE_ORDER.get(preferred, 1) - _ZONE_ORDER.get(actual, 1))

    def _compute_biodiversity(self) -> float:
        """Compute biodiversity score from current populations."""
        max_possible = 8.0
        pop_list = [p for p in self.config.populations.values() if p.abundance > 2]
        species_count = len(pop_list)
        if species_count == 0:
            return 0.0
        total_abundance = sum(p.abundance for p in pop_list)
        if total_abundance == 0:
            return 0.0
        # Evenness
        evenness = 0.0
        for p in pop_list:
            proportion = p.abundance / total_abundance
            evenness += (proportion - 1.0 / species_count) ** 2
        evenness = 1.0 - evenness
        evenness = max(0.0, evenness)
        return (species_count / max_possible) * evenness

    def _compute_stability(self) -> float:
        """Compute stability score from abundance history."""
        hist = self.config.abundance_history
        if len(hist) < 2:
            return 1.0
        # Use last 5 entries
        recent = hist[-5:] if len(hist) >= 5 else hist
        mean_ab = sum(recent) / len(recent)
        variance = sum((a - mean_ab) ** 2 for a in recent) / len(recent)
        return max(0.0, 1.0 - variance / 1000.0)

    def _update_habitat_complexity(self):
        """Recalculate habitat complexity based on mussel abundance."""
        pool = self.config.pool
        mussel_mass = 0.0
        for pop in self.config.populations.values():
            if pop.species_id == "mytilus_californianus" and pop.abundance > 20:
                mussel_mass = pop.abundance * _SPECIES_DEFS["mytilus_californianus"]["individual_mass"]
                break
        base = 0.15 if pool.tide_zone == "high" else (0.2 if pool.tide_zone == "middle" else 0.35)
        bonus = 0.3 if mussel_mass > 0 else 0.0
        pool.habitat_complexity = min(1.0, base + bonus)

    def _update_space(self):
        """Recalculate space_remaining based on sessile populations."""
        total_space = 100.0
        used = 0.0
        for pop in self.config.populations.values():
            sd = _SPECIES_DEFS.get(pop.species_id)
            if sd and sd["is_sessile"]:
                used += pop.abundance * 1.0
        self.config.pool.space_remaining = max(0.0, total_space - used)

    def _record_abundance_history(self):
        """Record total abundance for stability tracking."""
        total = sum(p.abundance for p in self.config.populations.values())
        self.config.abundance_history.append(total)

    def _record_health(self, pop_id: str, health: float):
        """Record a health snapshot for trend detection."""
        if pop_id not in self.config.health_history:
            self.config.health_history[pop_id] = []
        self.config.health_history[pop_id].append(health)
        # Keep last 5
        if len(self.config.health_history[pop_id]) > 5:
            self.config.health_history[pop_id] = self.config.health_history[pop_id][-5:]

    def _health_trend(self, pop_id: str) -> str:
        """Return 'increasing', 'stable', or 'decreasing' based on last 3 health records."""
        hist = self.config.health_history.get(pop_id, [])
        recent = hist[-3:] if len(hist) >= 3 else hist
        if len(recent) < 2:
            return "stable"
        if recent[-1] > recent[0] + 0.02:
            return "increasing"
        if recent[-1] < recent[0] - 0.02:
            return "decreasing"
        return "stable"

    def _populations_by_species(self, species_id: str) -> List[Population]:
        """Return list of populations for a given species."""
        return [p for p in self.config.populations.values() if p.species_id == species_id]

    def _has_species(self, species_id: str) -> bool:
        """Check if any population of this species exists with abundance > 0."""
        return any(p.abundance > 0 for p in self._populations_by_species(species_id))

    def _has_facilitator(self, species_id: str) -> bool:
        """Check if any facilitator for this species is present."""
        sd = _SPECIES_DEFS.get(species_id)
        if not sd:
            return False
        for fac_id in sd.get("facilitated_by", []):
            if self._has_species(fac_id):
                return True
        return False

    def _seed_initial_populations(self):
        """Seed initial populations based on pool configuration."""
        pool = self.config.pool
        zone = pool.tide_zone

        if zone == "high":
            self._introduce_internal("balanus_glandula", 15)
            self._introduce_internal("littorina_sitkana", 8)
        elif zone == "middle":
            self._introduce_internal("mytilus_californianus", 12)
            self._introduce_internal("balanus_glandula", 8)
            self._introduce_internal("semibalanus_cariosus", 5)
            self._introduce_internal("lottia_pelta", 4)
            self._introduce_internal("fucus_distichus", 6)
        elif zone == "low":
            self._introduce_internal("mytilus_californianus", 20)
            self._introduce_internal("semibalanus_cariosus", 10)
            self._introduce_internal("pollicipes_polymerus", 8)
            self._introduce_internal("pisaster_ochraceus", 3)
            self._introduce_internal("lottia_pelta", 6)
            self._introduce_internal("katharina_tunicata", 4)
            self._introduce_internal("anthopleura_elegantissima", 2)
            self._introduce_internal("fucus_distichus", 10)
        # Update state after seeding
        self._update_space()
        self._update_habitat_complexity()
        self._record_abundance_history()
        for pop in self.config.populations.values():
            self._record_health(pop.population_id, pop.health)

    def _introduce_internal(self, species_id: str, quantity: int) -> Population:
        """Internal introduction (used for seeding). Always succeeds."""
        sd = _SPECIES_DEFS[species_id]
        existing = self._populations_by_species(species_id)
        if existing:
            pop = existing[0]
            pop.abundance += quantity
        else:
            pop_id = self._make_pop_id()
            biomass_val = quantity * sd["individual_mass"]
            pop = Population(
                population_id=pop_id,
                species_id=species_id,
                abundance=quantity,
                health=1.0,
                biomass=biomass_val,
                zone=self.config.pool.tide_zone,
                established=False,
            )
            self.config.populations[pop.population_id] = pop
        pop.biomass = pop.abundance * sd["individual_mass"]
        return pop

    # ── Tools ─────────────────────────────────────────────────────

    @tool
    def survey_pool(self) -> dict:
        """Return the full pool state, all populations, and recent events.

        Returns:
            Dictionary with pool, populations, and recent_events.
        """
        pop_summary = {}
        for pid, pop in self.config.populations.items():
            sd = _SPECIES_DEFS.get(pop.species_id, {})
            pop_summary[pid] = {
                "population_id": pop.population_id,
                "species_id": pop.species_id,
                "common_name": sd.get("common_name", pop.species_id),
                "abundance": pop.abundance,
                "health": round(pop.health, 4),
                "biomass": round(pop.biomass, 4),
                "zone": pop.zone,
                "established": pop.established,
            }
        return {
            "pool": self.config.pool.model_dump(),
            "populations": pop_summary,
            "recent_events": [e.model_dump() for e in self.config.pool.recent_events],
        }

    @tool
    def introduce_species(self, species_id: str, quantity: int = 1) -> dict:
        """Introduce a new species (or add to existing) in the pool.

        Args:
            species_id: Species identifier from the reference table.
            quantity: Number of individuals to introduce (1-10).

        Returns:
            Dictionary with success, population_id, and message.
        """
        if species_id not in _SPECIES_DEFS:
            available = ", ".join(self._all_species_ids())
            return {
                "success": False,
                "message": f"Unknown species '{species_id}'. Available species: {available}",
            }
        if quantity <= 0 or quantity > 10:
            return {
                "success": False,
                "message": f"Quantity must be between 1 and 10 (got {quantity}).",
            }

        sd = _SPECIES_DEFS[species_id]
        pool_zone = self.config.pool.tide_zone

        # Check space for sessile species
        if sd["is_sessile"]:
            space_needed = quantity * 1.0
            available_space = self.config.pool.space_remaining
            if available_space <= 0:
                return {
                    "success": False,
                    "message": f"Insufficient open space. No {sd['common_name']} individuals could attach.",
                }
            if available_space < space_needed:
                # Partial introduction
                allowed = int(available_space // 1)
                if allowed <= 0:
                    return {
                        "success": False,
                        "message": f"Insufficient open space. No {sd['common_name']} individuals could attach.",
                    }
                actual_qty = allowed
                message = f"Only {actual_qty} of {quantity} {sd['common_name']} could attach; insufficient open space."
                pop = self._introduce_internal(species_id, actual_qty)
                self._update_space()
                return {
                    "success": True,
                    "population_id": pop.population_id,
                    "message": message,
                }
            else:
                pop = self._introduce_internal(species_id, quantity)
                self._update_space()
        else:
            pop = self._introduce_internal(species_id, quantity)

        # Zone mismatch warning
        warning = ""
        pref_zone = sd["preferred_zone"]
        if pref_zone != "any":
            diff = self._zone_step_diff(pref_zone, pool_zone)
            if diff == 2:
                warning = f" Warning: {sd['common_name']} prefer {pref_zone} zones; this is a {pool_zone} zone pool. Mortality may be swift."
            elif diff == 1:
                warning = f" Note: {sd['common_name']} prefer {pref_zone} zones; they may experience some stress in this {pool_zone} zone pool."

        return {
            "success": True,
            "population_id": pop.population_id,
            "message": f"Introduced {quantity} {sd['common_name']} (population {pop.population_id}).{warning}",
        }

    @tool
    def remove_species(self, population_id: str, quantity: Optional[int] = None) -> dict:
        """Remove individuals from a population.

        Args:
            population_id: ID of the population to remove from.
            quantity: Number of individuals to remove. If None, removes the entire population.

        Returns:
            Dictionary with success, message, and optional cascade_warning.
        """
        if population_id not in self.config.populations:
            return {
                "success": False,
                "message": f"Population '{population_id}' not found.",
            }

        pop = self.config.populations[population_id]
        sd = _SPECIES_DEFS[pop.species_id]

        if quantity is None:
            removed = pop.abundance
            pop.abundance = 0
        else:
            if quantity <= 0:
                return {
                    "success": False,
                    "message": "Quantity must be positive.",
                }
            removed = min(quantity, pop.abundance)
            pop.abundance -= removed

        # Update biomass
        pop.biomass = pop.abundance * sd["individual_mass"]

        # Delete if abundance is 0
        if pop.abundance <= 0:
            del self.config.populations[population_id]
            # Clean health history
            self.config.health_history.pop(population_id, None)

        # Update space if sessile
        if sd["is_sessile"]:
            self._update_space()

        result = {
            "success": True,
            "message": f"Removed {removed} {sd['common_name']} from the pool.",
        }

        # Keystone warning (cryptic)
        if sd["is_keystone"]:
            self.config.cascade_cycles_without_pisaster = 0
            result["cascade_warning"] = (
                "The pool seems quieter without the sea stars. "
                "You wonder what will happen next tide."
            )

        return result

    @tool
    def adjust_condition(self, parameter: str, value: float) -> dict:
        """Adjust pool temperature or salinity.

        Args:
            parameter: 'temperature' or 'salinity'.
            value: New value within allowed range.

        Returns:
            Dictionary with success, new_value, and message.
        """
        if parameter == "temperature":
            if value < 8.0 or value > 25.0:
                return {
                    "success": False,
                    "new_value": value,
                    "message": f"Temperature must be between 8 and 25°C (got {value}).",
                }
            self.config.pool.water_temperature = value
            return {
                "success": True,
                "new_value": value,
                "message": f"Water temperature set to {value}°C.",
            }
        elif parameter == "salinity":
            if value < 28.0 or value > 38.0:
                return {
                    "success": False,
                    "new_value": value,
                    "message": f"Salinity must be between 28 and 38 ppt (got {value}).",
                }
            self.config.pool.salinity = value
            return {
                "success": True,
                "new_value": value,
                "message": f"Salinity set to {value} ppt.",
            }
        else:
            return {
                "success": False,
                "new_value": value,
                "message": f"Unknown parameter '{parameter}'. Use 'temperature' or 'salinity'.",
            }

    @tool
    def advance_tides(self, count: int = 1) -> dict:
        """Simulate tide cycles, processing ecological interactions.

        Args:
            count: Number of tide cycles to simulate (1-10).

        Returns:
            Dictionary with cycles_completed, summary, new_events, and scores.
        """
        if count <= 0 or count > 10:
            return {
                "cycles_completed": 0,
                "summary": f"Count must be between 1 and 10 (got {count}).",
                "new_events": [],
                "scores": {"biodiversity": self.config.pool.biodiversity_score,
                           "stability": self.config.pool.stability_score},
            }

        all_new_events = []
        pool = self.config.pool
        cycles_completed = 0

        for cycle_idx in range(count):
            # If collapsed, stop
            if pool.stability_score <= 0.0:
                break
            cycles_completed += 1

            # One tide cycle = low tide + high tide
            pool.elapsed_tides += 1
            cycle_num = pool.elapsed_tides

            # ========================================================
            # Phase 1: Desiccation check (low tide)
            # ========================================================
            stress_mult = {"high": 1.0, "middle": 0.6, "low": 0.2}.get(pool.tide_zone, 0.6)

            pop_ids_to_remove = []
            for pid, pop in list(self.config.populations.items()):
                sd = _SPECIES_DEFS[pop.species_id]
                desiccation_resist = sd["desiccation_resistance"]

                # G4: Porphyra-mussel mutualism - mussels get 40% desiccation reduction when Porphyra present
                if pop.species_id == "mytilus_californianus" and self._has_species("porphyra_sp"):
                    desiccation_resist = min(1.0, desiccation_resist + (1.0 - desiccation_resist) * 0.4)

                # Zone mismatch increases effective desiccation
                pref_zone = sd["preferred_zone"]
                zone_diff = self._zone_step_diff(pref_zone, pool.tide_zone)
                if zone_diff == 2:
                    extra_loss = 0.4
                elif zone_diff == 1:
                    extra_loss = 0.1
                else:
                    extra_loss = 0.0

                # Health loss from desiccation
                health_loss = (1.0 - desiccation_resist) * stress_mult + extra_loss
                pop.health -= health_loss

                # G7: Recovery during high tide (partial)
                recovery = sd.get("recovery_rate", 0.2)
                pop.health = min(1.0, pop.health + recovery * 0.5)

                pop.health = max(0.0, pop.health)
                self._record_health(pid, pop.health)

                # Check for death
                if pop.health <= 0.0:
                    death_count = max(1, pop.abundance // 2)
                    pop.abundance -= death_count
                    if pop.abundance <= 0:
                        pop_ids_to_remove.append(pid)
                        evt = self._make_event(
                            "mortality",
                            f"All {sd['common_name']} have died from stress.",
                            [pop.species_id],
                            f"{sd['common_name']} population died"
                        )
                        all_new_events.append(evt)
                    else:
                        pop.health = 0.2
                        evt = self._make_event(
                            "mortality",
                            f"Several {sd['common_name']} have died from desiccation.",
                            [pop.species_id],
                            f"{sd['common_name']} abundance decreased by {death_count}"
                        )
                        all_new_events.append(evt)

                # Check for established status
                if not pop.established and pop.abundance > 0:
                    hist = self.config.health_history.get(pid, [])
                    if len(hist) >= 3:
                        recent_health = hist[-3:]
                        if all(h > 0.0 for h in recent_health):
                            pop.established = True

            # Remove dead populations
            for pid in pop_ids_to_remove:
                self.config.health_history.pop(pid, None)
                self.config.populations.pop(pid, None)

            # ========================================================
            # Phase 2: Temperature / salinity stress
            # ========================================================
            temp = pool.water_temperature
            sal = pool.salinity

            for pid, pop in list(self.config.populations.items()):
                sd = _SPECIES_DEFS[pop.species_id]
                temp_ok = sd["temp_tolerance_min"] <= temp <= sd["temp_tolerance_max"]
                sal_ok = sd["salinity_tolerance_min"] <= sal <= sd["salinity_tolerance_max"]

                if not temp_ok:
                    if temp < sd["temp_tolerance_min"]:
                        stress = (sd["temp_tolerance_min"] - temp) / sd["temp_tolerance_min"]
                    else:
                        stress = (temp - sd["temp_tolerance_max"]) / sd["temp_tolerance_max"]
                    stress = min(0.3, max(0.02, stress * 0.5))
                    pop.health -= stress
                    pop.health = max(0.0, pop.health)
                    evt = self._make_event(
                        "mortality",
                        f"Extreme temperatures are taking a toll on {sd['common_name']}.",
                        [pop.species_id],
                        f"{sd['common_name']} health decreased by {stress:.2f}"
                    )
                    all_new_events.append(evt)

                if not sal_ok:
                    if sal < sd["salinity_tolerance_min"]:
                        stress = (sd["salinity_tolerance_min"] - sal) / sd["salinity_tolerance_min"]
                    else:
                        stress = (sal - sd["salinity_tolerance_max"]) / sd["salinity_tolerance_max"]
                    stress = min(0.3, max(0.02, stress * 0.5))
                    pop.health -= stress
                    pop.health = max(0.0, pop.health)

                # Check for death from stress
                if pop.health <= 0.0:
                    death_count = max(1, pop.abundance // 2)
                    pop.abundance -= death_count
                    if pop.abundance <= 0:
                        self.config.health_history.pop(pid, None)
                        self.config.populations.pop(pid, None)
                        evt = self._make_event(
                            "mortality",
                            f"All {sd['common_name']} have succumbed to environmental stress.",
                            [pop.species_id],
                            f"{sd['common_name']} population died"
                        )
                        all_new_events.append(evt)

            # ========================================================
            # Phase 3: Predation
            # ========================================================
            predator_pops = sorted(
                [(pid, p) for pid, p in self.config.populations.items()
                 if _SPECIES_DEFS[p.species_id]["trophic_level"] in ("predator", "top_predator") and p.abundance > 0],
                key=lambda x: x[0]
            )

            for pred_id, pred_pop in predator_pops:
                pred_sd = _SPECIES_DEFS[pred_pop.species_id]
                prey_ids = pred_sd["prey_ids"]
                if not prey_ids:
                    continue

                max_consume = max(1, int(pred_pop.abundance * 0.3))
                total_consumed = 0

                available_prey = sorted(
                    [(pid, p) for pid, p in self.config.populations.items()
                     if p.species_id in prey_ids and p.abundance > 0],
                    key=lambda x: x[0]
                )

                if not available_prey:
                    pred_pop.health -= 0.05
                    pred_pop.health = max(0.0, pred_pop.health)
                    evt = self._make_event(
                        "mortality",
                        f"{pred_sd['common_name']} are struggling to find enough food.",
                        [pred_pop.species_id],
                        f"{pred_sd['common_name']} health decreased"
                    )
                    all_new_events.append(evt)
                    continue

                prey_abundance_sum = sum(p.abundance for _, p in available_prey)
                if prey_abundance_sum < pred_pop.abundance:
                    pred_pop.health -= 0.05
                    pred_pop.health = max(0.0, pred_pop.health)
                    evt = self._make_event(
                        "mortality",
                        f"Hungry {pred_sd['common_name']} were seen wandering beyond the pool.",
                        [pred_pop.species_id],
                        f"{pred_sd['common_name']} health decreased"
                    )
                    all_new_events.append(evt)

                # Consume prey in order
                consume_order = sorted(available_prey, key=lambda x: x[0])
                for prey_id, prey_pop in consume_order:
                    if total_consumed >= max_consume:
                        break
                    prey_sd = _SPECIES_DEFS[prey_pop.species_id]
                    consume = min(max_consume - total_consumed, prey_pop.abundance,
                                  max(1, int(prey_pop.abundance * 0.3)))
                    if consume > 0:
                        prey_pop.abundance -= consume
                        total_consumed += consume
                        prey_pop.biomass = prey_pop.abundance * prey_sd["individual_mass"]
                        evt = self._make_event(
                            "predation",
                            f"{pred_sd['common_name']} consumed {consume} {prey_sd['common_name']}.",
                            [pred_pop.species_id, prey_pop.species_id],
                            f"{prey_sd['common_name']} abundance decreased by {consume}"
                        )
                        all_new_events.append(evt)

                        if prey_pop.abundance <= 0:
                            self.config.health_history.pop(prey_id, None)
                            self.config.populations.pop(prey_id, None)

            # ========================================================
            # Phase 4: Competition for space (sessile species)
            # ========================================================
            sessile_pops = sorted(
                [(pid, p) for pid, p in self.config.populations.items()
                 if _SPECIES_DEFS[p.species_id]["is_sessile"] and p.abundance > 0],
                key=lambda x: x[0]
            )

            if len(sessile_pops) >= 2:
                sorted_by_comp = sorted(
                    sessile_pops,
                    key=lambda x: _SPECIES_DEFS[x[1].species_id]["competitive_ability"],
                    reverse=True
                )
                space_low = pool.space_remaining < 30.0
                loss_range = (3, 4) if space_low else (1, 2)

                for i, (strong_pid, strong_pop) in enumerate(sorted_by_comp):
                    for j, (weak_pid, weak_pop) in enumerate(sorted_by_comp):
                        if i >= j:
                            continue
                        strong_sd = _SPECIES_DEFS[strong_pop.species_id]
                        weak_sd = _SPECIES_DEFS[weak_pop.species_id]
                        if weak_pop.abundance <= 0:
                            continue
                        rng = self._rng(cycle_num * 200 + i * 10 + j)
                        loss = rng.randint(loss_range[0], loss_range[1])
                        loss = min(loss, weak_pop.abundance)
                        if loss > 0:
                            weak_pop.abundance -= loss
                            weak_pop.biomass = weak_pop.abundance * weak_sd["individual_mass"]
                            evt = self._make_event(
                                "competition",
                                f"{weak_sd['common_name']} are being crowded off the rocks by {strong_sd['common_name']}.",
                                [weak_pop.species_id, strong_pop.species_id],
                                f"{weak_sd['common_name']} abundance decreased by {loss}"
                            )
                            all_new_events.append(evt)
                            if weak_pop.abundance <= 0:
                                self.config.health_history.pop(weak_pid, None)
                                self.config.populations.pop(weak_pid, None)

            # ========================================================
            # Phase 5: Facilitation
            # ========================================================
            for pid, pop in list(self.config.populations.items()):
                sd = _SPECIES_DEFS[pop.species_id]
                for fac_id in sd.get("facilitated_by", []):
                    if self._has_species(fac_id):
                        bonus = 0.1
                        pop.health = min(1.0, pop.health + bonus)
                        evt = self._make_event(
                            "facilitation",
                            f"{sd['common_name']} appear healthier near stands of {_SPECIES_DEFS[fac_id]['common_name']}.",
                            [pop.species_id, fac_id],
                            f"{sd['common_name']} health increased by {bonus}"
                        )
                        all_new_events.append(evt)
                        break

            # ========================================================
            # Phase 6: Reproduction
            # ========================================================
            rng = self._rng(cycle_num * 300)

            for pid, pop in list(self.config.populations.items()):
                sd = _SPECIES_DEFS[pop.species_id]
                if not pop.established or pop.health <= 0.5:
                    continue

                base_chance = 0.15

                # Grace period: mussels reproduce at 60% chance during grace period (cycles 1-2)
                if not self.config.cascade_active and self.config.cascade_cycles_without_pisaster >= 1 and self.config.cascade_cycles_without_pisaster < 3 and pop.species_id == "mytilus_californianus":
                    base_chance = 0.60

                # Porphyra: if mussels present, double reproduction chance
                if pop.species_id == "porphyra_sp" and self._has_species("mytilus_californianus"):
                    base_chance = min(0.40, base_chance * 2)

                if rng.random() < base_chance:
                    increase = rng.randint(1, 2)
                    pop.abundance += increase
                    pop.biomass = pop.abundance * sd["individual_mass"]
                    evt = self._make_event(
                        "reproduction",
                        f"New {sd['common_name']} recruits spotted on the rocks." if sd["is_sessile"]
                        else f"A fresh batch of {sd['common_name']} has settled in the pool.",
                        [pop.species_id],
                        f"{sd['common_name']} abundance increased by {increase}"
                    )
                    all_new_events.append(evt)

            # ========================================================
            # Phase 7: Update scores and state
            # ========================================================
            self._update_space()
            self._update_habitat_complexity()
            self._record_abundance_history()
            pool.biodiversity_score = self._compute_biodiversity()
            pool.stability_score = self._compute_stability()

            # ========================================================
            # Cascade tracking
            # ========================================================
            if not self._has_species("pisaster_ochraceus"):
                self.config.cascade_cycles_without_pisaster += 1
                # Grace period (cycles 1-2): mussels spread rapidly
                if self.config.cascade_cycles_without_pisaster >= 1 and self.config.cascade_cycles_without_pisaster < 3:
                    if self._has_species("mytilus_californianus"):
                        evt = self._make_event(
                            "disturbance",
                            "Without their main predator, California Mussels are spreading rapidly across the rocks.",
                            ["mytilus_californianus"],
                            "Mussels spreading rapidly during grace period"
                        )
                        all_new_events.append(evt)
                # Cascade activation after 3 cycles
                if self.config.cascade_cycles_without_pisaster >= 3:
                    self.config.cascade_active = True
                    if self._has_species("mytilus_californianus"):
                        evt = self._make_event(
                            "disturbance",
                            "California Mussels are taking over the rocks, crowding out all other species.",
                            ["mytilus_californianus"],
                            "Mussel explosion triggered by keystone removal"
                        )
                        all_new_events.append(evt)
            else:
                self.config.cascade_cycles_without_pisaster = 0
                if self.config.cascade_active:
                    self.config.cascade_active = False
                    evt = self._make_event(
                        "disturbance",
                        "The return of the Ochre Sea Stars seems to be restoring balance.",
                        ["pisaster_ochraceus"],
                        "Cascade ended by reintroduction of keystone predator"
                    )
                    all_new_events.append(evt)

            # ========================================================
            # Phase 8: Toggle tide state
            # ========================================================
            pool.tide_state = "high" if pool.tide_state == "low" else "low"

            # Check for collapse
            if pool.stability_score <= 0.0:
                remaining = [p for p in self.config.populations.values() if p.abundance > 0]
                if remaining:
                    names = ", ".join(sorted(set(
                        _SPECIES_DEFS[p.species_id]["common_name"] for p in remaining
                    )))
                    evt = self._make_event(
                        "disturbance",
                        f"The ecosystem has collapsed. Only {names} remain.",
                        [p.species_id for p in remaining],
                        "Ecosystem collapse"
                    )
                else:
                    evt = self._make_event(
                        "disturbance",
                        "The ecosystem has collapsed. Nothing remains.",
                        [],
                        "Ecosystem collapse"
                    )
                all_new_events.append(evt)
                break

        if pool.stability_score <= 0.0:
            summary = "The ecosystem has collapsed."
        else:
            pop_count = len([p for p in self.config.populations.values() if p.abundance > 0])
            summary = f"Completed {cycles_completed} tide cycles. {pop_count} species present. Biodiversity: {pool.biodiversity_score:.3f}, Stability: {pool.stability_score:.3f}."

        return {
            "cycles_completed": cycles_completed,
            "summary": summary,
            "new_events": [e.model_dump() for e in all_new_events],
            "scores": {
                "biodiversity": round(pool.biodiversity_score, 4),
                "stability": round(pool.stability_score, 4),
            },
        }

    @tool
    def observe_population(self, population_id: str) -> dict:
        """Get detailed information about a specific population.

        Args:
            population_id: ID of the population to observe.

        Returns:
            Dictionary with population, species, health_trend, and recent_encounters.
        """
        if population_id not in self.config.populations:
            return {
                "error": f"Population '{population_id}' not found.",
            }

        pop = self.config.populations[population_id]
        sd = _SPECIES_DEFS[pop.species_id]

        species_info = {
            "species_id": pop.species_id,
            "common_name": sd["common_name"],
            "trophic_level": sd["trophic_level"],
            "preferred_zone": sd["preferred_zone"],
            "temp_tolerance_min": sd["temp_tolerance_min"],
            "temp_tolerance_max": sd["temp_tolerance_max"],
            "salinity_tolerance_min": sd["salinity_tolerance_min"],
            "salinity_tolerance_max": sd["salinity_tolerance_max"],
            "desiccation_resistance": sd["desiccation_resistance"],
            "competitive_ability": sd["competitive_ability"],
            "prey_ids": sd["prey_ids"],
            "facilitates": sd["facilitates"],
            "facilitated_by": sd["facilitated_by"],
        }

        trend = self._health_trend(population_id)

        recent_encounters = [
            e.model_dump() for e in self.config.pool.recent_events
            if pop.species_id in e.species_involved
        ]

        return {
            "population": pop.model_dump(),
            "species": species_info,
            "health_trend": trend,
            "recent_encounters": recent_encounters,
        }

    @tool
    def get_species_catalog(self) -> dict:
        """Return the full species reference table (excluding keystone flag).

        Returns:
            Dictionary with list of species (as dicts, without is_keystone).
        """
        species_list = []
        for sid in self._all_species_ids():
            sd = _SPECIES_DEFS[sid]
            # Omit is_keystone (G10)
            species_list.append({
                "species_id": sid,
                "common_name": sd["common_name"],
                "trophic_level": sd["trophic_level"],
                "preferred_zone": sd["preferred_zone"],
                "temp_tolerance_min": sd["temp_tolerance_min"],
                "temp_tolerance_max": sd["temp_tolerance_max"],
                "salinity_tolerance_min": sd["salinity_tolerance_min"],
                "salinity_tolerance_max": sd["salinity_tolerance_max"],
                "desiccation_resistance": sd["desiccation_resistance"],
                "competitive_ability": sd["competitive_ability"],
                "prey_ids": sd["prey_ids"],
                "facilitates": sd["facilitates"],
                "facilitated_by": sd["facilitated_by"],
            })
        return {"species": species_list}

    @tool
    def check_stability(self) -> dict:
        """Return current biodiversity and stability scores with qualitative assessment.

        Returns:
            Dictionary with biodiversity_score, stability_score, assessment, and species_count.
        """
        pool = self.config.pool
        species_count = len([p for p in self.config.populations.values() if p.abundance > 2])

        if pool.stability_score <= 0.0:
            assessment = "collapsed"
        elif pool.stability_score >= 0.7 and pool.biodiversity_score >= 0.5:
            assessment = "stable"
        elif pool.stability_score >= 0.4:
            assessment = "declining"
        else:
            assessment = "unstable"

        return {
            "biodiversity_score": round(pool.biodiversity_score, 4),
            "stability_score": round(pool.stability_score, 4),
            "assessment": assessment,
            "species_count": species_count,
        }


TOOL_CLASS = TidePoolObservatory
