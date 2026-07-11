"""
CompostPile — A Living Composting Ecosystem

A resource-transformation and ecosystem-management environment in the agriculture domain.
The assistant manages a single composting pile over simulated time, with hidden internal state
including C:N ratio, moisture, oxygen, microbial composition, and phase-gated temperature evolution.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ──────────────────────────────────────────────────────────
# Reference Data — Feedstock Catalog (immutable constants)
# ──────────────────────────────────────────────────────────

FEEDSTOCK_CATALOG = {
    "vegetable_scraps": {
        "name": "vegetable_scraps",
        "category": "green",
        "cn_ratio": 17.0,
        "moisture_pct": 75.0,
        "carbon_pct": 42.0,
        "nitrogen_pct": 2.5,
        "description": "Kitchen vegetable peelings, cores, trimmings.",
    },
    "grass_clippings": {
        "name": "grass_clippings",
        "category": "green",
        "cn_ratio": 19.0,
        "moisture_pct": 80.0,
        "carbon_pct": 44.0,
        "nitrogen_pct": 2.3,
        "description": "Fresh lawn clippings. High moisture, decomposes fast.",
    },
    "coffee_grounds": {
        "name": "coffee_grounds",
        "category": "green",
        "cn_ratio": 20.0,
        "moisture_pct": 60.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 2.5,
        "description": "Used coffee grounds. Dark, fine-textured.",
    },
    "fresh_manure": {
        "name": "fresh_manure",
        "category": "green",
        "cn_ratio": 15.0,
        "moisture_pct": 70.0,
        "carbon_pct": 40.0,
        "nitrogen_pct": 2.7,
        "description": "Well-aged horse/cow manure (not fresh pet waste).",
    },
    "garden_weeds": {
        "name": "garden_weeds",
        "category": "green",
        "cn_ratio": 30.0,
        "moisture_pct": 70.0,
        "carbon_pct": 45.0,
        "nitrogen_pct": 1.5,
        "description": "Fresh pulled weeds without seeds.",
    },
    "seaweed": {
        "name": "seaweed",
        "category": "green",
        "cn_ratio": 19.0,
        "moisture_pct": 80.0,
        "carbon_pct": 38.0,
        "nitrogen_pct": 2.0,
        "description": "Rinsed seaweed, rich in trace minerals.",
    },
    "dry_leaves": {
        "name": "dry_leaves",
        "category": "brown",
        "cn_ratio": 55.0,
        "moisture_pct": 20.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.9,
        "description": "Autumn leaves, dry and crispy.",
    },
    "straw": {
        "name": "straw",
        "category": "brown",
        "cn_ratio": 75.0,
        "moisture_pct": 15.0,
        "carbon_pct": 48.0,
        "nitrogen_pct": 0.6,
        "description": "Wheat or oat straw, golden and hollow-stemmed.",
    },
    "wood_chips": {
        "name": "wood_chips",
        "category": "brown",
        "cn_ratio": 400.0,
        "moisture_pct": 20.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.1,
        "description": "Untreated hardwood chips, slow to decompose.",
    },
    "sawdust": {
        "name": "sawdust",
        "category": "brown",
        "cn_ratio": 325.0,
        "moisture_pct": 15.0,
        "carbon_pct": 48.0,
        "nitrogen_pct": 0.15,
        "description": "Fine wood dust from untreated lumber.",
    },
    "shredded_paper": {
        "name": "shredded_paper",
        "category": "brown",
        "cn_ratio": 170.0,
        "moisture_pct": 8.0,
        "carbon_pct": 45.0,
        "nitrogen_pct": 0.3,
        "description": "Non-glossy, non-colored paper, shredded.",
    },
    "pine_needles": {
        "name": "pine_needles",
        "category": "brown",
        "cn_ratio": 80.0,
        "moisture_pct": 25.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.6,
        "description": "Pine or spruce needles, acidic.",
    },
}

# ──────────────────────────────────────────────────────────
# Pydantic v2 Models — Database Schema
# ──────────────────────────────────────────────────────────


class Feedstock(BaseModel):
    """Immutable feedstock material that can be added to the pile."""
    name: str = Field(..., description="Display name, e.g., vegetable_scraps.")
    category: str = Field(..., pattern="^(green|brown)$", description="green (N-rich) or brown (C-rich).")
    cn_ratio: float = Field(..., ge=0.0, description="Fixed C:N value for this material.")
    moisture_pct: float = Field(..., ge=0.0, le=100.0, description="Moisture content of this material as-added.")
    carbon_pct: float = Field(..., ge=0.0, le=100.0, description="Carbon content (% of dry mass).")
    nitrogen_pct: float = Field(..., ge=0.0, le=100.0, description="Nitrogen content (% of dry mass).")
    description: str = Field("", description="Short flavour text.")


class ObservationLogEntry(BaseModel):
    """A single entry in the append-only observation log."""
    entry_id: int = Field(..., ge=0, description="Auto-incrementing identifier.")
    day: int = Field(..., ge=0, description="Days elapsed when recorded.")
    tool_used: str = Field(..., description="Which tool produced this entry.")
    observations: Dict[str, object] = Field(default={}, description="Key-value pairs of what was observed.")


class Pile(BaseModel):
    """The central composting pile entity. Most numeric state is hidden from the assistant."""
    pile_id: str = Field(default="pile-001", description="Immutable identifier, fixed per session.")
    total_mass_kg: float = Field(default=0.0, ge=0.0, description="Total wet mass of all material in the pile.")
    carbon_mass_kg: float = Field(default=0.0, ge=0.0, description="Total mass of elemental carbon in the pile.")
    nitrogen_mass_kg: float = Field(default=0.0, ge=0.0, description="Total mass of elemental nitrogen in the pile.")
    moisture_pct: float = Field(default=0.0, ge=0.0, le=100.0, description="Percentage water by wet mass (hidden).")
    temperature_c: float = Field(default=20.0, ge=0.0, le=80.0, description="Core temperature in °C.")
    oxygen_level: float = Field(default=21.0, ge=0.0, le=21.0, description="Oxygen % in pore spaces (hidden).")
    phase: str = Field(default="inactive", pattern="^(inactive|mesophilic|thermophilic|cooling|curing|mature)$",
                       description="Current lifecycle phase.")
    days_elapsed: int = Field(default=0, ge=0, description="Simulated days since first feedstock addition.")
    days_since_turn: int = Field(default=0, ge=0, description="Days since last turning.")
    total_turns: int = Field(default=0, ge=0, description="Lifetime count of turns.")
    mesophilic_bacteria_pct: float = Field(default=0.0, ge=0.0, le=100.0,
                                           description="Population share of mesophilic microbes (hidden).")
    thermophilic_bacteria_pct: float = Field(default=0.0, ge=0.0, le=100.0,
                                             description="Population share of thermophilic microbes (hidden).")
    fungi_pct: float = Field(default=0.0, ge=0.0, le=100.0,
                             description="Population share of fungi (hidden).")
    ammonia_level: float = Field(default=0.0, ge=0.0, le=100.0,
                                 description="Indicator of excess nitrogen volatilization (hidden).")
    pathogen_level: float = Field(default=100.0, ge=0.0, le=100.0,
                                  description="Pathogen load, reduced during thermophilic phase (hidden).")
    organic_acids_level: float = Field(default=0.0, ge=0.0, le=100.0,
                                       description="Phytotoxic organic acids (hidden).")
    total_n_loss_pct: float = Field(default=0.0, ge=0.0, le=100.0,
                                    description="Cumulative nitrogen lost to volatilization (hidden).")
    volume_reduction_pct: float = Field(default=0.0, ge=0.0, le=75.0,
                                        description="How much the pile has shrunk relative to peak volume.")
    heat_accumulator: float = Field(default=0.0, ge=0.0,
                                    description="Cumulative heat-hours above 20°C (hidden, gates phase transitions).")
    days_in_curing: int = Field(default=0, ge=0, description="Days spent in curing phase (hidden).")
    turn_budget_remaining: int = Field(default=30, ge=0, le=30,
                                       description="Remaining turn actions from a hidden budget of 30.")
    samples_taken: int = Field(default=0, ge=0, le=3,
                               description="Number of samples taken so far (limited to 3 total).")
    original_carbon_mass_kg: float = Field(default=0.0, ge=0.0,
                                           description="Carbon mass at start of thermophilic phase, to detect depletion.")
    days_since_phase_transition: int = Field(default=0, ge=0,
                                             description="Days since last phase transition.")
    cumulative_hot_days_above_55: int = Field(default=0, ge=0,
                                              description="Cumulative simulated days at >=55°C for pathogen kill.")
    seed_germination_used: bool = Field(default=False,
                                        description="Whether seed_germination_test has been used this session.")
    compost_finalized: bool = Field(default=False,
                                    description="Whether finalize_compost has already been called.")
    sample_counter: int = Field(default=0, ge=0, description="Counter for generating sample IDs.")
    entry_counter: int = Field(default=0, ge=0, description="Counter for observation log entry IDs.")
    original_nitrogen_mass_kg: float = Field(default=0.0, ge=0.0,
                                             description="Original nitrogen mass, for computing loss percentage.")


class CompostPileScenario(BaseModel):
    """Top-level scenario model holding the complete composting environment state."""
    pile: Pile = Field(default_factory=Pile, description="The compost pile entity.")
    observation_log: List[ObservationLogEntry] = Field(default=[], description="Append-only log of measurements.")
    samples: Dict[str, Optional[Dict[str, object]]] = Field(default={},
                                                            description="Samples taken, keyed by sample ID. None means taken but not analyzed.")
    current_time: str = Field(default="2024-06-01T08:00:00Z",
                              description="Current simulated time as ISO-8601 string (moves with days_elapsed).")


DATABASE_SCHEMA = [Feedstock, ObservationLogEntry, Pile, CompostPileScenario]


# ──────────────────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────────────────

class CompostPile:
    """A living composting ecosystem where the assistant manages a single compost pile."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CompostPileScenario(**config)

    # ── Private Helpers ─────────────────────────────────

    @property
    def _pile(self) -> Pile:
        return self.config.pile

    def _log_observation(self, tool_used: str, observations: dict) -> None:
        """Append an entry to the observation log."""
        self._pile.entry_counter += 1
        entry = ObservationLogEntry(
            entry_id=self._pile.entry_counter,
            day=self._pile.days_elapsed,
            tool_used=tool_used,
            observations=observations,
        )
        self.config.observation_log.append(entry)

    def _compute_cn_ratio(self) -> float:
        """Compute the hidden C:N ratio."""
        pile = self._pile
        if pile.nitrogen_mass_kg <= 0.0 or pile.total_mass_kg <= 0.0:
            return 0.0
        return pile.carbon_mass_kg / pile.nitrogen_mass_kg

    def _compute_moisture_pct(self) -> float:
        """Compute moisture as percentage of wet mass (stored directly)."""
        return self._pile.moisture_pct

    # ── Daily Mechanics ─────────────────────────────────

    def _add_daily_nitrogen_loss(self) -> None:
        """
        Nitrogen loss: each simulated day, if C:N < 20 and temp > 40°C,
        a fraction of nitrogen is lost as ammonia.
        """
        pile = self._pile
        cn = self._compute_cn_ratio()
        if cn < 20.0 and pile.temperature_c > 40.0 and pile.nitrogen_mass_kg > 0.0:
            loss_fraction = 0.02
            n_lost = pile.nitrogen_mass_kg * loss_fraction
            pile.nitrogen_mass_kg -= n_lost
            if pile.nitrogen_mass_kg < 0:
                pile.nitrogen_mass_kg = 0.0
            pile.total_mass_kg -= n_lost
            if pile.total_mass_kg < 0:
                pile.total_mass_kg = 0.0
            if pile.original_nitrogen_mass_kg > 0:
                n_loss_pct_point = (n_lost / pile.original_nitrogen_mass_kg) * 100.0
                pile.total_n_loss_pct = min(100.0, pile.total_n_loss_pct + n_loss_pct_point)
            pile.ammonia_level = min(100.0, pile.ammonia_level + 2.0)

    def _add_daily_oxygen_consumption(self) -> None:
        """Each day, microbes consume oxygen. Faster when hot."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return
        if pile.temperature_c < 20:
            consumption = 0.1
        elif pile.temperature_c < 40:
            consumption = 0.4
        elif pile.temperature_c < 65:
            consumption = 1.0  # moderated so turning can sustain aerobic conditions
        else:
            consumption = 2.0
        pile.oxygen_level = max(0.0, pile.oxygen_level - consumption)

    def _add_daily_carbon_decomposition(self) -> None:
        """
        Microbes consume carbon (releasing CO2) each day during active phases.
        This drives the depletion_ratio used to gate the thermophilic → cooling transition.
        """
        pile = self._pile
        if pile.total_mass_kg <= 0 or pile.carbon_mass_kg <= 0:
            return
        if pile.phase in ("mesophilic", "thermophilic"):
            if pile.temperature_c < 30:
                rate = 0.01   # 1%/day — slow mesophilic
            elif pile.temperature_c < 40:
                rate = 0.03   # 3%/day — active mesophilic
            elif pile.temperature_c < 65:
                rate = 0.08   # 8%/day — thermophilic sweet spot
            else:
                rate = 0.04   # 4%/day — too hot, some inhibition
            c_lost = pile.carbon_mass_kg * rate
            pile.carbon_mass_kg = max(0.0, pile.carbon_mass_kg - c_lost)
            pile.total_mass_kg = max(0.0, pile.total_mass_kg - c_lost)

    def _add_daily_moisture_loss(self) -> None:
        """Each day, some moisture evaporates, faster when hot."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return
        evap_rate = 0.5
        if pile.temperature_c > 40:
            evap_rate += 0.8
        if pile.temperature_c > 60:
            evap_rate += 1.2
        moisture_mass = pile.total_mass_kg * (pile.moisture_pct / 100.0)
        loss_water = moisture_mass * (evap_rate / 100.0)
        if loss_water > 0:
            pile.total_mass_kg = max(0.0, pile.total_mass_kg - loss_water)
            if pile.total_mass_kg > 0:
                new_moisture_mass = moisture_mass - loss_water
                pile.moisture_pct = (new_moisture_mass / pile.total_mass_kg) * 100.0
                pile.moisture_pct = max(0.0, min(100.0, pile.moisture_pct))
            else:
                pile.moisture_pct = 0.0

    def _add_daily_microbial_activity(self) -> None:
        """Update microbial populations based on temperature and conditions."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return
        temp = pile.temperature_c

        if temp < 30:
            pile.mesophilic_bacteria_pct = min(100.0, pile.mesophilic_bacteria_pct + 2.0)
            pile.thermophilic_bacteria_pct = max(0.0, pile.thermophilic_bacteria_pct - 1.0)
        elif 30 <= temp <= 40:
            pile.mesophilic_bacteria_pct = min(100.0, pile.mesophilic_bacteria_pct + 1.0)
            pile.thermophilic_bacteria_pct = min(100.0, pile.thermophilic_bacteria_pct + 0.5)
        elif 40 < temp <= 65:
            pile.mesophilic_bacteria_pct = max(0.0, pile.mesophilic_bacteria_pct - 1.5)
            pile.thermophilic_bacteria_pct = min(100.0, pile.thermophilic_bacteria_pct + 3.0)
            if temp >= 55:
                pile.pathogen_level = max(0.0, pile.pathogen_level - 10.0)
                pile.cumulative_hot_days_above_55 += 1
        else:
            pile.thermophilic_bacteria_pct = max(0.0, pile.thermophilic_bacteria_pct - 2.0)
            pile.mesophilic_bacteria_pct = max(0.0, pile.mesophilic_bacteria_pct - 1.0)

        if temp < 40 and pile.oxygen_level > 10:
            pile.fungi_pct = min(100.0, pile.fungi_pct + 0.5)
        elif pile.oxygen_level < 5:
            pile.fungi_pct = max(0.0, pile.fungi_pct - 1.0)

        total = pile.mesophilic_bacteria_pct + pile.thermophilic_bacteria_pct + pile.fungi_pct
        if total > 100:
            scale = 100.0 / total
            pile.mesophilic_bacteria_pct *= scale
            pile.thermophilic_bacteria_pct *= scale
            pile.fungi_pct *= scale

    def _add_daily_organic_acids(self) -> None:
        """Organic acids accumulate during active decomposition, consumed during curing."""
        pile = self._pile
        if pile.phase in ("mesophilic", "thermophilic"):
            pile.organic_acids_level = min(100.0, pile.organic_acids_level + 1.5)
        elif pile.phase == "cooling":
            pile.organic_acids_level = max(0.0, pile.organic_acids_level - 0.5)
        elif pile.phase == "curing":
            pile.organic_acids_level = max(0.0, pile.organic_acids_level - 2.0)
        elif pile.phase == "mature":
            pile.organic_acids_level = max(0.0, pile.organic_acids_level - 1.0)

    def _add_daily_volume_reduction(self) -> None:
        """Volume shrinks as material decomposes."""
        pile = self._pile
        if pile.phase in ("thermophilic", "cooling", "curing", "mature") and pile.total_mass_kg > 0:
            pile.volume_reduction_pct = min(75.0, pile.volume_reduction_pct + 0.15)

    def _advance_one_day(self) -> None:
        """Simulate one day passing. Applied when time advances.

        Order matters:
        1. Environmental changes using current (pre-update) temperature
        2. Counter bookkeeping
        3. Phase transition check
        4. Temperature evolution for the day
        5. Heat accumulation using post-update temperature
        """
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return

        # 1) Daily environmental changes (use current temperature)
        self._add_daily_nitrogen_loss()
        self._add_daily_oxygen_consumption()
        self._add_daily_carbon_decomposition()
        self._add_daily_moisture_loss()
        self._add_daily_microbial_activity()  # counts hot days from current temp
        self._add_daily_organic_acids()
        self._add_daily_volume_reduction()

        # 2) Track elapsed counters
        pile.days_since_turn += 1
        pile.days_since_phase_transition += 1

        # 3) Update phase based on cumulative heat and conditions
        self._update_phase()

        # 4) Temperature evolution for the day
        self._update_temperature()

        # 5) Heat accumulation (above 20°C baseline) using *after-update* temperature
        if pile.temperature_c > 20:
            pile.heat_accumulator += pile.temperature_c - 20.0

        # 6) Track curing days
        if pile.phase == "curing":
            pile.days_in_curing += 1

        # 7) Increment simulated days
        pile.days_elapsed += 1

    def _update_phase(self) -> None:
        """
        Phase transition logic based on cumulative heat-hours and conditions.

        Transition thresholds (hidden):
          inactive → mesophilic:  heat_accumulator >= 100
          mesophilic → thermophilic:  temperature > 40°C
          thermophilic → cooling:  carbon depletion >= 85% AND heat >= 1000
                                  OR temperature < 40°C for 3+ days
          cooling → curing:  temperature < 30°C for 3+ days
          curing → mature:  organic_acids_level < 15 AND days_in_curing >= 20
        """
        pile = self._pile
        if pile.total_mass_kg <= 0:
            pile.phase = "inactive"
            return

        current_phase = pile.phase
        heat = pile.heat_accumulator
        temp = pile.temperature_c
        cn_ratio = self._compute_cn_ratio()

        if current_phase == "inactive":
            if heat >= 100 and temp >= 10 and pile.nitrogen_mass_kg > 0 and cn_ratio > 0:
                pile.original_carbon_mass_kg = pile.carbon_mass_kg
                pile.phase = "mesophilic"
                pile.days_since_phase_transition = 0

        elif current_phase == "mesophilic":
            if temp > 40:
                pile.phase = "thermophilic"
                pile.days_since_phase_transition = 0
                pile.original_carbon_mass_kg = pile.carbon_mass_kg

        elif current_phase == "thermophilic":
            carbon_consumed = pile.original_carbon_mass_kg - pile.carbon_mass_kg
            depletion_ratio = 0.0
            if pile.original_carbon_mass_kg > 0:
                depletion_ratio = carbon_consumed / pile.original_carbon_mass_kg
            if (depletion_ratio >= 0.85 and heat >= 1000) or (temp < 40 and pile.days_since_phase_transition > 3):
                pile.phase = "cooling"
                pile.days_since_phase_transition = 0

        elif current_phase == "cooling":
            if temp < 30 and pile.days_since_phase_transition >= 3:
                pile.phase = "curing"
                pile.days_since_phase_transition = 0
                pile.days_in_curing = 0

        elif current_phase == "curing":
            if pile.organic_acids_level < 15 and pile.days_in_curing >= 20:
                pile.phase = "mature"
                pile.days_since_phase_transition = 0

    def _update_temperature(self) -> None:
        """Update temperature based on microbial activity and ambient conditions.

        Key design: even the 'inactive' phase allows self-heating when the pile has
        a reasonable C:N ratio and moisture — this is essential to escape the
        chicken-and-egg problem (heat needs temp>20°C, but temp stays at 20°C
        without a non-ambient target).

        The approach rate of 0.3 (30% of gap per day) means the pile reaches
        near-target within ~7 days.
        """
        pile = self._pile
        if pile.total_mass_kg <= 0:
            pile.temperature_c = 20.0
            return

        cn_ratio = self._compute_cn_ratio()
        moisture = self._compute_moisture_pct()
        oxygen = pile.oxygen_level
        ambient = 20.0
        approach_rate = 0.3

        if pile.phase == "inactive":
            # Even in inactive phase, a balanced pile self-heats via microbial action.
            # This lets the heat_accumulator grow so the pile can transition to mesophilic.
            if 0 < cn_ratio < 60 and 40 <= moisture <= 70:
                # Warmer target with more nitrogen (lower C:N = more microbial activity)
                target = 25.0 + (40.0 - min(cn_ratio, 40.0)) * 0.5
                target = min(40.0, max(20.0, target))
            else:
                target = ambient
            pile.temperature_c += (target - pile.temperature_c) * approach_rate
            pile.temperature_c = max(ambient, min(70.0, pile.temperature_c))

        elif pile.phase == "mesophilic":
            target = 30.0 + (cn_ratio / 100.0) * 10.0
            target = min(40.0, max(30.0, target))
            if cn_ratio < 40 and 40 <= moisture <= 65:
                target += 5.0
            pile.temperature_c += (target - pile.temperature_c) * approach_rate
            pile.temperature_c = max(ambient, min(70.0, pile.temperature_c))

        elif pile.phase == "thermophilic":
            if cn_ratio < 40 and 40 <= moisture <= 65 and oxygen > 5:
                target = 55.0 + (25.0 - min(cn_ratio, 25.0)) * 0.5
                target = min(65.0, max(50.0, target))
            elif cn_ratio > 60:
                target = 40.0
            else:
                target = 45.0
            pile.temperature_c += (target - pile.temperature_c) * approach_rate
            pile.temperature_c = max(ambient, min(70.0, pile.temperature_c))

        elif pile.phase in ("cooling", "curing"):
            target = ambient
            pile.temperature_c += (target - pile.temperature_c) * 0.15
            pile.temperature_c = max(ambient, min(40.0, pile.temperature_c))

        elif pile.phase == "mature":
            pile.temperature_c += (ambient - pile.temperature_c) * 0.1
            pile.temperature_c = max(ambient, min(30.0, pile.temperature_c))

        # Anaerobic penalty
        if oxygen < 5 and pile.phase not in ("inactive",):
            pile.temperature_c = max(ambient, pile.temperature_c - 2.0)

    # ── Qualitative Observation Helpers ─────────────────

    def _get_squeeze_result(self) -> str:
        """Map moisture % to squeeze test qualitative result."""
        m = self._compute_moisture_pct()
        if m < 40:
            return "dry and dusty — no drops"
        elif m < 54:
            return "damp but no drops"
        elif m <= 65:
            return "moist — one or two drops"
        elif m <= 70:
            return "wet — many drops"
        else:
            return "soggy — streams of water"

    def _get_appearance(self) -> str:
        """Map phase and progression to appearance description."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return "empty"
        if pile.phase == "inactive":
            return "fresh ingredients visible, layered"
        if pile.phase == "mesophilic":
            return "beginning to break down, some pieces recognizable"
        if pile.phase == "thermophilic":
            if pile.heat_accumulator < 2000:
                return "beginning to break down, some pieces recognizable"
            else:
                return "mostly dark and crumbly, few recognizable pieces"
        if pile.phase == "cooling":
            return "mostly dark and crumbly, few recognizable pieces"
        if pile.phase in ("curing", "mature"):
            if pile.organic_acids_level < 15:
                return "dark brown, uniform, crumbly — looks like rich soil"
            return "mostly dark and crumbly, few recognizable pieces"
        return "fresh ingredients visible, layered"

    def _get_smell(self) -> str:
        """Determine smell based on hidden state."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return "no strong odor"
        if pile.ammonia_level > 50:
            return "strong ammonia"
        elif pile.ammonia_level > 20:
            return "slight ammonia"
        elif pile.oxygen_level < 5:
            return "sour / rotten eggs"
        elif pile.phase in ("curing", "mature") and pile.organic_acids_level < 15:
            return "earthy, pleasant"
        elif pile.phase == "mature":
            return "earthy, pleasant"
        elif pile.phase == "inactive":
            return "earthy, pleasant"
        else:
            return "earthy, pleasant"

    def _get_volume_description(self) -> str:
        """Describe volume based on volume_reduction_pct."""
        v = self._pile.volume_reduction_pct
        if v < 10:
            return "full"
        elif v < 30:
            return "slightly reduced"
        elif v < 50:
            return "about half the original"
        else:
            return "significantly reduced"

    def _get_visible_organisms(self) -> str:
        """Describe visible organisms based on conditions."""
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return "none visible"
        if pile.oxygen_level < 5 and pile.moisture_pct > 70:
            return "fly larvae present"
        if pile.fungi_pct > 30:
            return "some white fungi patches"
        if pile.phase in ("cooling", "curing") and pile.oxygen_level > 10:
            return "tiny bugs and worms present"
        if pile.phase == "mature":
            return "tiny bugs and worms present"
        return "none visible"

    def _get_phase_label(self, temp: float) -> str:
        """Get a human-readable temperature phase label."""
        if temp <= 10:
            return "cold (0-10°C)"
        elif temp < 30:
            return "ambient (10-30°C)"
        elif temp < 40:
            return "mesophilic (30-40°C)"
        elif temp < 50:
            return "thermophilic (low) (40-50°C)"
        elif temp <= 65:
            return "thermophilic (optimal) (50-65°C)"
        else:
            return "overheating (danger) (>65°C)"

    def _get_feels(self, temp: float) -> str:
        """Get qualitative temperature feel."""
        if temp <= 10:
            return "Cold"
        elif temp < 30:
            return "Ambient"
        elif temp < 40:
            return "Warm"
        elif temp < 50:
            return "Hot"
        elif temp <= 65:
            return "Very hot"
        else:
            return "Dangerously hot"

    def _reset_phase_to_inactive(self) -> None:
        """Reset phase to inactive when fresh feedstock is added during curing/mature."""
        pile = self._pile
        pile.phase = "inactive"
        pile.heat_accumulator = max(0.0, pile.heat_accumulator * 0.3)
        pile.original_carbon_mass_kg = 0.0
        pile.days_since_phase_transition = 0
        pile.days_in_curing = 0
        pile.organic_acids_level = max(0.0, pile.organic_acids_level * 0.5)

    # ── Tool Methods ────────────────────────────────────

    @tool
    def add_feedstock(self, feedstock_name: str, amount_kg: float) -> str:
        """Add a specified amount of feedstock to the pile.

        On first call (pile empty) initializes state. Adds carbon, nitrogen, and
        moisture mass. Advances time by 1 day. If pile is in curing or mature phase,
        resets phase to inactive (fresh feedstock restarts the process).

        Args:
            feedstock_name: One of the 12 known feedstock names (e.g., vegetable_scraps,
                           grass_clippings, coffee_grounds, dry_leaves, straw, etc.).
            amount_kg: Mass in kg to add, between 0.5 and 50.

        Returns:
            A qualitative confirmation message describing what was added, the current
            pile mass, and a qualitative statement about the pile's composition.
        """
        if feedstock_name not in FEEDSTOCK_CATALOG:
            return "Unknown feedstock."

        if amount_kg < 0.5 or amount_kg > 50.0:
            return "Amount must be between 0.5 and 50 kg."

        feedstock = FEEDSTOCK_CATALOG[feedstock_name]
        pile = self._pile

        if pile.phase in ("curing", "mature"):
            self._reset_phase_to_inactive()

        # Capture current water BEFORE updating total_mass_kg
        was_empty = pile.total_mass_kg <= 0
        old_total = pile.total_mass_kg
        current_water = old_total * (pile.moisture_pct / 100.0) if not was_empty else 0.0

        # Calculate dry mass and component masses
        moisture_pct = feedstock["moisture_pct"]
        dry_matter_fraction = (100.0 - moisture_pct) / 100.0
        dry_mass = amount_kg * dry_matter_fraction
        water_mass = amount_kg - dry_mass

        carbon_added = dry_mass * (feedstock["carbon_pct"] / 100.0)
        nitrogen_added = dry_mass * (feedstock["nitrogen_pct"] / 100.0)

        # Update pile masses (safe order: current_water already captured)
        pile.total_mass_kg = old_total + amount_kg
        pile.carbon_mass_kg += carbon_added
        pile.nitrogen_mass_kg += nitrogen_added

        # Track original nitrogen for loss percentage computation
        if was_empty:
            pile.original_nitrogen_mass_kg = pile.nitrogen_mass_kg
        else:
            pile.original_nitrogen_mass_kg += nitrogen_added

        # Update moisture
        new_water = current_water + water_mass
        pile.moisture_pct = (new_water / pile.total_mass_kg) * 100.0
        pile.moisture_pct = min(100.0, max(0.0, pile.moisture_pct))

        if was_empty:
            pile.oxygen_level = 21.0
            pile.temperature_c = 20.0

        # Advance time by 1 simulated day
        self._advance_one_day()

        # Build qualitative statement
        cn_ratio = self._compute_cn_ratio()
        category = feedstock["category"]
        type_desc = "nitrogen-rich green" if category == "green" else "carbon-rich brown"

        has_green = False
        has_brown = False
        if cn_ratio > 0:
            if cn_ratio < 30:
                has_green = True
                has_brown = cn_ratio > 15
            elif cn_ratio < 60:
                has_green = True
                has_brown = True
            else:
                has_brown = True
                has_green = cn_ratio < 100

        mix_desc = ""
        if has_green and has_brown:
            mix_desc = " The pile now has a mix of green and brown materials."
        elif has_green:
            mix_desc = " The pile is mostly green materials."
        elif has_brown:
            mix_desc = " The pile is mostly brown materials."

        self._log_observation("add_feedstock", {
            "feedstock": feedstock_name,
            "amount_kg": amount_kg,
            "mass_kg": round(pile.total_mass_kg, 1),
        })

        return (
            f"Added {amount_kg} kg of {feedstock_name} ({type_desc}) to the pile. "
            f"The pile now has a total wet mass of {pile.total_mass_kg:.1f} kg."
            f"{mix_desc}"
        )

    @tool
    def turn_pile(self) -> str:
        """Turn the pile to aerate it.

        Resets days_since_turn to 0, increments total_turns, consumes 1 from the
        hidden turn budget (30 total). Adds oxygen toward 21%. Cools the pile based
        on temperature regime. Advances time by 1 simulated day.

        Returns:
            A flavour-text description of what happened, including days_since_turn
            and remaining turn budget.
        """
        pile = self._pile

        if pile.turn_budget_remaining <= 0:
            return "You have no more energy for turning. The pile must be managed passively from here."

        if pile.total_mass_kg <= 0:
            return "The pile is empty. Nothing to turn."

        pile.turn_budget_remaining -= 1
        pile.total_turns += 1
        pile.days_since_turn = 0

        # Restore oxygen
        pile.oxygen_level = min(21.0, pile.oxygen_level + 10.0)

        # Temperature effects based on phase and temperature
        temp = pile.temperature_c
        phase = pile.phase
        temp_change = 0.0
        effects_desc = []

        if temp > 65:
            temp_change = -(5.0 + (temp - 65.0) * 0.5)
            effects_desc.append("steam rises dramatically as you turn the pile")
            effects_desc.append("the pile cools significantly")
        elif temp >= 40 and phase == "thermophilic":
            temp_change = -(3.0 + (temp - 40.0) * 0.1)
            effects_desc.append("steam rises as you turn the pile, releasing a warm earthy smell")
            effects_desc.append("the center feels hot")
        elif temp >= 40 and phase in ("cooling", "curing"):
            temp_change = -3.0
            effects_desc.append("turning reveals the pile is no longer heating up")
            effects_desc.append("dry pockets are visible")
        elif temp < 40 and phase in ("inactive", "mesophilic"):
            temp_change = 2.0 + (temp / 30.0)
            effects_desc.append("turning aerates the pile, bringing fresh oxygen to the center")
            if phase == "inactive":
                effects_desc.append("the pile feels cool")
            else:
                effects_desc.append("a faint warmth rises from the pile")
        elif temp < 40 and phase in ("cooling", "curing"):
            temp_change = -1.0
            effects_desc.append("turning reveals the pile has cooled and no longer reheats")

        pile.temperature_c = max(10.0, min(80.0, pile.temperature_c + temp_change))

        # Moisture evaporation from turning
        if pile.moisture_pct > 0:
            evap_loss = 1.0 + (temp / 40.0)
            water_mass = pile.total_mass_kg * (pile.moisture_pct / 100.0)
            evap_water = water_mass * (evap_loss / 100.0)
            if evap_water > 0:
                pile.total_mass_kg = max(0.0, pile.total_mass_kg - evap_water)
                if pile.total_mass_kg > 0:
                    new_water = water_mass - evap_water
                    pile.moisture_pct = (new_water / pile.total_mass_kg) * 100.0
                    pile.moisture_pct = max(0.0, min(100.0, pile.moisture_pct))
                else:
                    pile.moisture_pct = 0.0
            if evap_loss > 2:
                effects_desc.append("some moisture evaporates in the process")

        desc = ". ".join(effects_desc) + "."
        if not effects_desc:
            desc = "You turn the pile. Nothing much seems to change."

        self._advance_one_day()

        self._log_observation("turn_pile", {
            "total_turns": pile.total_turns,
            "temp_after": round(pile.temperature_c, 1),
        })

        return (
            f"{desc} Days since last turn: {pile.days_since_turn}. "
            f"Energy remaining: {pile.turn_budget_remaining}."
        )

    @tool
    def water_pile(self, amount_liters: float) -> str:
        """Add water to the pile to adjust moisture.

        Each liter adds moisture mass. If moisture >65% warns of saturation.
        If moisture >75%, some water drains out as leachate. Advances time by 1 day.

        Args:
            amount_liters: Water to add in liters, between 0.5 and 20.

        Returns:
            A qualitative assessment of the pile's moisture condition.
        """
        if amount_liters < 0.5 or amount_liters > 20.0:
            return "Amount must be between 0.5 and 20 liters."

        pile = self._pile
        if pile.total_mass_kg <= 0:
            return "The pile is empty. Water would just run off."

        water_added = amount_liters
        current_water = pile.total_mass_kg * (pile.moisture_pct / 100.0)
        new_water = current_water + water_added
        pile.total_mass_kg += water_added
        pile.moisture_pct = (new_water / pile.total_mass_kg) * 100.0
        pile.moisture_pct = min(100.0, max(0.0, pile.moisture_pct))

        result = ""
        if pile.moisture_pct > 75:
            drain_pct = (pile.moisture_pct - 75.0) * 0.5
            drain_water = pile.total_mass_kg * (drain_pct / 100.0)
            pile.total_mass_kg = max(0.0, pile.total_mass_kg - drain_water)
            if pile.total_mass_kg > 0:
                pile.moisture_pct = 75.0 - drain_pct * 0.2
            else:
                pile.moisture_pct = 0.0
            result = "Water pools on the surface — the pile is saturated. Some leachate drains out the bottom."
        elif pile.moisture_pct > 65:
            result = "The pile feels damp but is approaching saturation. Be careful not to overwater."
        elif pile.moisture_pct > 54:
            result = "The pile now feels damp but not soggy. Moisture seems good."
        elif pile.moisture_pct > 40:
            result = "The pile feels adequately moist now."
        else:
            result = "The pile still feels dry. It could use more water."

        self._log_observation("water_pile", {
            "amount_liters": amount_liters,
            "moisture_feeling": result,
        })
        self._advance_one_day()

        return result

    @tool
    def measure_temperature(self) -> dict:
        """Probe the core temperature of the pile.

        Does NOT advance time. Returns exact temperature in °C, a phase label,
        and a qualitative feel description.

        Returns:
            A dict with temperature_c, phase_label, and feels keys.
        """
        pile = self._pile
        temp = pile.temperature_c

        if pile.total_mass_kg <= 0:
            result = {
                "temperature_c": 20.0,
                "phase_label": "ambient (10-30°C)",
                "feels": "Ambient",
            }
        else:
            result = {
                "temperature_c": round(temp, 1),
                "phase_label": self._get_phase_label(temp),
                "feels": self._get_feels(temp),
            }

        self._log_observation("measure_temperature", result)
        result["observation_recorded"] = True

        return result

    @tool
    def inspect_pile(self) -> dict:
        """Inspect the pile for qualitative observations.

        Returns appearance, smell, squeeze test result, volume description,
        visible organisms, and the current lifecycle phase. Does NOT advance time.

        Returns:
            A dict with appearance, smell, squeeze_test, volume, visible_organisms,
            and phase fields.
        """
        pile = self._pile
        if pile.total_mass_kg <= 0:
            result = {
                "appearance": "empty",
                "smell": "no strong odor",
                "squeeze_test": "dry and dusty — no drops",
                "volume": "empty",
                "visible_organisms": "none visible",
                "phase": "inactive",
            }
        else:
            result = {
                "appearance": self._get_appearance(),
                "smell": self._get_smell(),
                "squeeze_test": self._get_squeeze_result(),
                "volume": self._get_volume_description(),
                "visible_organisms": self._get_visible_organisms(),
                "phase": pile.phase,
            }

        self._log_observation("inspect_pile", result)
        return result

    @tool
    def take_sample(self) -> str:
        """Take a physical sample from the pile for later analysis.

        Limited to 3 total samples per session. Advances time by 1 day.

        Returns:
            A sample ID string, e.g., "sample-001".
        """
        pile = self._pile
        if pile.samples_taken >= 3:
            return "No sample containers remaining."

        if pile.total_mass_kg <= 0:
            return "The pile is empty. Nothing to sample."

        pile.samples_taken += 1
        pile.sample_counter += 1
        sample_id = f"sample-{pile.sample_counter:03d}"
        self.config.samples[sample_id] = None

        self._log_observation("take_sample", {"sample_id": sample_id})
        self._advance_one_day()

        return sample_id

    @tool
    def analyze_sample(self, sample_id: str, analysis_type: str) -> dict:
        """Analyze a previously taken sample.

        Consumes the sample (one-time use). Returns exact numeric data for the
        selected analysis type.

        Args:
            sample_id: The sample ID returned by take_sample().
            analysis_type: One of: cn_ratio, moisture, ph, npk, maturity_panel.

        Returns:
            A dict with the requested analysis data.
        """
        valid_types = {"cn_ratio", "moisture", "ph", "npk", "maturity_panel"}
        if analysis_type not in valid_types:
            return {"error": "Unknown analysis type."}

        if sample_id not in self.config.samples:
            return {"error": "Sample not found or already analyzed."}

        if self.config.samples[sample_id] is not None:
            return {"error": "Sample not found or already analyzed."}

        pile = self._pile
        pile_data = {}

        if analysis_type == "cn_ratio":
            cn = self._compute_cn_ratio()
            pile_data = {"cn_ratio": round(cn, 1)}

        elif analysis_type == "moisture":
            pile_data = {"moisture_pct": round(self._compute_moisture_pct(), 1)}

        elif analysis_type == "ph":
            base_ph = 7.0
            if pile.organic_acids_level > 50:
                ph = base_ph - 1.5
            elif pile.organic_acids_level > 20:
                ph = base_ph - 0.8
            elif pile.phase in ("curing", "mature"):
                ph = base_ph + 0.3
            else:
                ph = base_ph - 0.2
            pile_data = {"ph": round(ph, 1)}

        elif analysis_type == "npk":
            if pile.total_mass_kg > 0:
                dry_mass = pile.total_mass_kg * (1.0 - pile.moisture_pct / 100.0)
                if dry_mass > 0:
                    n_pct = (pile.nitrogen_mass_kg / dry_mass) * 100.0
                else:
                    n_pct = 0.0
            else:
                n_pct = 0.0
            p2o5_pct = max(0.1, n_pct * 0.5)
            k2o_pct = max(0.2, n_pct * 0.8)
            pile_data = {
                "n_pct": round(n_pct, 2),
                "p2o5_pct": round(p2o5_pct, 2),
                "k2o_pct": round(k2o_pct, 2),
            }

        elif analysis_type == "maturity_panel":
            cn = self._compute_cn_ratio()
            moisture = self._compute_moisture_pct()
            base_ph = 7.0
            if pile.organic_acids_level > 50:
                ph = base_ph - 1.5
            elif pile.organic_acids_level > 20:
                ph = base_ph - 0.8
            elif pile.phase in ("curing", "mature"):
                ph = base_ph + 0.3
            else:
                ph = base_ph - 0.2
            if pile.organic_acids_level < 15 and pile.phase in ("curing", "mature"):
                gi = 80.0 + (pile.days_in_curing / 100.0) * 20.0
                gi = min(100.0, gi)
            elif pile.phase == "cooling":
                gi = 40.0
            elif pile.organic_acids_level < 30:
                gi = 30.0
            else:
                gi = 20.0
            pile_data = {
                "cn_ratio": round(cn, 1),
                "moisture_pct": round(moisture, 1),
                "ph": round(ph, 1),
                "germination_index": round(gi, 1),
            }

        self.config.samples[sample_id] = pile_data

        self._log_observation("analyze_sample", {
            "sample_id": sample_id,
            "analysis_type": analysis_type,
            "results": pile_data,
        })

        return pile_data

    @tool
    def seed_germination_test(self) -> dict:
        """Perform a seed germination test on the compost.

        Plants 20 seeds, waits 10 simulated days (advances days_elapsed by 10).
        Can only be used once per session unless pile is reset.

        Returns:
            A dict with germination results including seeds_germinated,
            control_germination, avg_root_length_pct_of_control, germination_index,
            and assessment.
        """
        pile = self._pile
        if pile.seed_germination_used:
            return {"error": "A germination test has already been conducted this session."}

        if pile.total_mass_kg <= 0:
            return {"error": "The pile is empty. Nothing to test."}

        if pile.phase in ("thermophilic",) or pile.temperature_c > 50:
            return {"error": "The pile is too hot for seeds — they would be cooked."}

        if pile.phase == "inactive" and pile.heat_accumulator < 100:
            return {"error": "The pile is too inactive for seeds — they would not germinate in fresh material."}

        pile.seed_germination_used = True

        for _ in range(10):
            self._advance_one_day()

        oa = pile.organic_acids_level
        phase = pile.phase
        curing_days = pile.days_in_curing

        if phase == "mature" and oa < 15 and curing_days >= 20:
            gi = 85.0 + min(15.0, curing_days * 0.5)
            gi = min(100.0, gi)
        elif phase in ("curing", "mature") and oa < 20:
            gi = 60.0 + min(30.0, curing_days * 1.5)
            gi = min(95.0, gi)
        elif phase == "cooling" and oa < 30:
            gi = 35.0 + max(0.0, 20.0 - oa)
        else:
            gi = 10.0 + max(0.0, 30.0 - oa)

        gi = max(0.0, min(100.0, gi))
        germinated = int(round(20.0 * gi / 100.0))
        germinated = max(0, min(20, germinated))
        root_length_pct = gi * 0.9 + 10.0
        root_length_pct = min(100.0, root_length_pct)

        if gi >= 80:
            assessment = "The compost is mature and ready for use. Excellent germination results."
        elif gi >= 65:
            assessment = "The compost is approaching maturity but may still have mild phytotoxic effects. Allow more curing time."
        elif gi >= 50:
            assessment = "The compost is still somewhat immature. It may inhibit seed germination. More curing is needed."
        else:
            assessment = "The compost is still phytotoxic and not safe for plants. Allow more time for curing."

        result = {
            "seeds_germinated": germinated,
            "control_germination": 20,
            "avg_root_length_pct_of_control": round(root_length_pct, 1),
            "germination_index": round(gi, 1),
            "assessment": assessment,
        }

        self._log_observation("seed_germination_test", result)
        return result

    @tool
    def finalize_compost(self) -> dict:
        """Finalize the compost and receive a quality assessment.

        Returns a detailed Compost Quality Report with grade, composition,
        and assessment. Fails if pile still actively decomposing or empty.

        Returns:
            A dict with grade, cn_ratio_final, moisture_final_pct, n_pct,
            p2o5_pct, k2o_pct, pathogen_elimination, germination_index,
            phytotoxin_free, total_nitrogen_loss_pct, curing_days, assessment.
        """
        pile = self._pile
        if pile.total_mass_kg <= 0:
            return {"error": "Nothing to finalize."}

        if pile.phase in ("mesophilic", "thermophilic"):
            return {"error": "The pile is still actively decomposing. Finalizing now would produce immature compost."}

        cn_ratio = self._compute_cn_ratio()
        moisture_pct = self._compute_moisture_pct()

        if pile.total_mass_kg > 0:
            dry_mass = pile.total_mass_kg * (1.0 - moisture_pct / 100.0)
            if dry_mass > 0:
                n_pct = (pile.nitrogen_mass_kg / dry_mass) * 100.0
            else:
                n_pct = 0.0
        else:
            n_pct = 0.0
        p2o5_pct = max(0.1, n_pct * 0.5)
        k2o_pct = max(0.2, n_pct * 0.8)

        pathogen_elimination = pile.cumulative_hot_days_above_55 >= 3

        oa = pile.organic_acids_level
        curing_days = pile.days_in_curing
        if pile.phase == "mature" and oa < 15 and curing_days >= 20:
            gi = 85.0 + min(15.0, curing_days * 0.5)
            gi = min(100.0, gi)
        elif pile.phase in ("curing", "mature") and oa < 20:
            gi = 60.0 + min(30.0, curing_days * 1.5)
            gi = min(95.0, gi)
        else:
            gi = 30.0 + max(0.0, 20.0 - oa)
        gi = max(0.0, min(100.0, gi))

        phytotoxin_free = oa < 15 and gi >= 80
        n_loss = pile.total_n_loss_pct

        grade = "Poor"
        assessment_text = ""

        if (10 <= cn_ratio <= 15 and pile.phase == "mature" and pathogen_elimination
                and gi >= 80 and n_loss < 20 and curing_days >= 28):
            grade = "Excellent"
            assessment_text = ("Mature, stable compost suitable for all garden uses. "
                               "Rich dark colour, earthy smell, excellent structure.")
        elif (10 <= cn_ratio <= 20 and pile.phase in ("curing", "mature") and pathogen_elimination
              and gi >= 65 and n_loss <= 30 and curing_days >= 14):
            grade = "Good"
            assessment_text = ("Good quality compost suitable for most garden uses. "
                               "May benefit from additional curing time for sensitive plants.")
        elif (15 <= cn_ratio <= 25 and pile.phase == "curing"
              and pile.cumulative_hot_days_above_55 >= 1 and gi >= 50 and n_loss <= 40 and curing_days >= 7):
            grade = "Fair"
            assessment_text = ("Fair quality compost. Suitable as a soil amendment "
                               "but may have some phytotoxic effects on sensitive plants. "
                               "Consider longer curing.")
        else:
            grade = "Poor"
            if cn_ratio > 25 or cn_ratio < 8:
                assessment_text = ("The C:N ratio is out of ideal range. "
                                   "The compost may tie up nitrogen in soil or be too rich.")
            elif pile.phase not in ("curing", "mature"):
                assessment_text = "The compost has not fully matured. More curing time is needed."
            elif not pathogen_elimination:
                assessment_text = "The pile never reached sufficient temperature to kill pathogens."
            elif n_loss > 40:
                assessment_text = "Excessive nitrogen loss has occurred, reducing compost quality."
            else:
                assessment_text = "The compost quality is poor. Consider starting over with better management."

        result = {
            "grade": grade,
            "cn_ratio_final": round(cn_ratio, 1),
            "moisture_final_pct": round(moisture_pct, 1),
            "n_pct": round(n_pct, 2),
            "p2o5_pct": round(p2o5_pct, 2),
            "k2o_pct": round(k2o_pct, 2),
            "pathogen_elimination": pathogen_elimination,
            "germination_index": round(gi, 1),
            "phytotoxin_free": phytotoxin_free,
            "total_nitrogen_loss_pct": round(n_loss, 1),
            "curing_days": curing_days,
            "assessment": assessment_text,
        }

        pile.compost_finalized = True
        self._log_observation("finalize_compost", result)
        return result

    @tool
    def view_pile_history(self) -> dict:
        """View the observation log and summary statistics.

        Returns:
            A dict with log entries (list), total days_elapsed, total_turns,
            and pile phase.
        """
        pile = self._pile
        return {
            "log": [
                {
                    "entry_id": e.entry_id,
                    "day": e.day,
                    "tool_used": e.tool_used,
                    "observations": e.observations,
                }
                for e in self.config.observation_log
            ],
            "days_elapsed": pile.days_elapsed,
            "total_turns": pile.total_turns,
            "phase": pile.phase,
            "total_mass_kg": round(pile.total_mass_kg, 1),
        }

    @tool
    def reset_session(self) -> str:
        """Reset all state to defaults.

        Clears the pile, observation log, and restores turn budget and sample count.

        Returns:
            A confirmation message.
        """
        self.config = CompostPileScenario()
        return "Session reset. The pile is empty and all resources have been restored."


TOOL_CLASS = CompostPile
