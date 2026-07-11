from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Union
from math import isclose

from src.utils.decorator import tool

# ═══════════════════════════════════════════════════════════════
# Reference Data – Feedstock Catalog
# ═══════════════════════════════════════════════════════════════

FEEDSTOCK_CATALOG: Dict[str, Dict[str, Any]] = {
    "vegetable_scraps": {
        "name": "vegetable_scraps",
        "category": "green",
        "cn_ratio": 17.0,
        "moisture_pct": 75.0,
        "carbon_pct": 42.0,
        "nitrogen_pct": 2.5,
        "description": "Kitchen vegetable peelings, cores, trimmings.",
        "easily_degradable_fraction": 0.80,
    },
    "grass_clippings": {
        "name": "grass_clippings",
        "category": "green",
        "cn_ratio": 19.0,
        "moisture_pct": 80.0,
        "carbon_pct": 44.0,
        "nitrogen_pct": 2.3,
        "description": "Fresh lawn clippings. High moisture, decomposes fast.",
        "easily_degradable_fraction": 0.85,
    },
    "coffee_grounds": {
        "name": "coffee_grounds",
        "category": "green",
        "cn_ratio": 20.0,
        "moisture_pct": 60.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 2.5,
        "description": "Used coffee grounds. Dark, fine-textured.",
        "easily_degradable_fraction": 0.70,
    },
    "fresh_manure": {
        "name": "fresh_manure",
        "category": "green",
        "cn_ratio": 15.0,
        "moisture_pct": 70.0,
        "carbon_pct": 40.0,
        "nitrogen_pct": 2.7,
        "description": "Well-aged horse/cow manure (not fresh pet waste).",
        "easily_degradable_fraction": 0.75,
    },
    "garden_weeds": {
        "name": "garden_weeds",
        "category": "green",
        "cn_ratio": 30.0,
        "moisture_pct": 70.0,
        "carbon_pct": 45.0,
        "nitrogen_pct": 1.5,
        "description": "Fresh pulled weeds without seeds.",
        "easily_degradable_fraction": 0.70,
    },
    "seaweed": {
        "name": "seaweed",
        "category": "green",
        "cn_ratio": 19.0,
        "moisture_pct": 80.0,
        "carbon_pct": 38.0,
        "nitrogen_pct": 2.0,
        "description": "Rinsed seaweed, rich in trace minerals.",
        "easily_degradable_fraction": 0.80,
    },
    "dry_leaves": {
        "name": "dry_leaves",
        "category": "brown",
        "cn_ratio": 55.0,
        "moisture_pct": 20.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.9,
        "description": "Autumn leaves, dry and crispy.",
        "easily_degradable_fraction": 0.50,
    },
    "straw": {
        "name": "straw",
        "category": "brown",
        "cn_ratio": 75.0,
        "moisture_pct": 15.0,
        "carbon_pct": 48.0,
        "nitrogen_pct": 0.6,
        "description": "Wheat or oat straw, golden and hollow-stemmed.",
        "easily_degradable_fraction": 0.40,
    },
    "wood_chips": {
        "name": "wood_chips",
        "category": "brown",
        "cn_ratio": 400.0,
        "moisture_pct": 20.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.1,
        "description": "Untreated hardwood chips, slow to decompose.",
        "easily_degradable_fraction": 0.10,
    },
    "sawdust": {
        "name": "sawdust",
        "category": "brown",
        "cn_ratio": 325.0,
        "moisture_pct": 15.0,
        "carbon_pct": 48.0,
        "nitrogen_pct": 0.15,
        "description": "Fine wood dust from untreated lumber.",
        "easily_degradable_fraction": 0.15,
    },
    "shredded_paper": {
        "name": "shredded_paper",
        "category": "brown",
        "cn_ratio": 170.0,
        "moisture_pct": 8.0,
        "carbon_pct": 45.0,
        "nitrogen_pct": 0.3,
        "description": "Non-glossy, non-colored paper, shredded.",
        "easily_degradable_fraction": 0.30,
    },
    "pine_needles": {
        "name": "pine_needles",
        "category": "brown",
        "cn_ratio": 80.0,
        "moisture_pct": 25.0,
        "carbon_pct": 50.0,
        "nitrogen_pct": 0.6,
        "description": "Pine or spruce needles, acidic.",
        "easily_degradable_fraction": 0.35,
    },
}

# ═══════════════════════════════════════════════════════════════
# Database Schema – Pydantic v2 Models
# ═══════════════════════════════════════════════════════════════

class FeedstockData(BaseModel):
    """Immutable reference data for a single feedstock type."""
    name: str = Field(..., description="Identifier, e.g. vegetable_scraps")
    category: str = Field(..., description="green or brown")
    cn_ratio: float = Field(..., ge=1.0, description="Fixed C:N ratio")
    moisture_pct: float = Field(..., ge=0, le=100, description="Moisture content %")
    carbon_pct: float = Field(..., ge=0, le=100, description="Carbon % of dry mass")
    nitrogen_pct: float = Field(..., ge=0, le=100, description="Nitrogen % of dry mass")
    description: str = Field("", description="Short flavour text")
    easily_degradable_fraction: float = Field(0.5, ge=0, le=1.0, description="Fraction of carbon that is easily degradable")


class PileState(BaseModel):
    """Hidden and observable state of the compost pile."""
    pile_id: str = Field(default="pile-001", description="Fixed identifier")
    total_mass_kg: float = Field(default=0.0, ge=0, description="Total wet mass of all material")
    dry_mass_kg: float = Field(default=0.0, ge=0, description="Dry mass (total minus water)")
    water_mass_kg: float = Field(default=0.0, ge=0, description="Mass of water in the pile")
    carbon_mass_kg: float = Field(default=0.0, ge=0, description="Total elemental carbon mass")
    nitrogen_mass_kg: float = Field(default=0.0, ge=0, description="Total elemental nitrogen mass")
    moisture_pct: float = Field(default=0.0, ge=0, le=100, description="Water % by wet mass")
    temperature_c: float = Field(default=20.0, ge=0, le=80, description="Core temperature in °C")
    oxygen_level: float = Field(default=21.0, ge=0, le=21, description="% oxygen in pore spaces")
    phase: str = Field(default="inactive", description="inactive|mesophilic|thermophilic|cooling|curing|mature")
    days_elapsed: int = Field(default=0, ge=0, description="Simulated days since first addition")
    days_since_turn: int = Field(default=0, ge=0, description="Days since last turning")
    total_turns: int = Field(default=0, ge=0, description="Lifetime turn count")
    heat_accumulator: float = Field(default=0.0, ge=0, description="Cumulative heat-hours above 20°C")
    organic_acids_level: float = Field(default=0.0, ge=0, le=100, description="Phytotoxic organic acids level")
    pathogen_level: float = Field(default=100.0, ge=0, le=100, description="Pathogen load (weed seeds, harmful microbes)")
    total_n_loss_pct: float = Field(default=0.0, ge=0, le=100, description="Cumulative nitrogen lost to volatilization")
    ammonia_level: float = Field(default=0.0, ge=0, le=100, description="Ammonia indicator")
    mesophilic_bacteria_pct: float = Field(default=0.0, ge=0, le=100, description="Mesophilic microbe population share")
    thermophilic_bacteria_pct: float = Field(default=0.0, ge=0, le=100, description="Thermophilic microbe population share")
    fungi_pct: float = Field(default=0.0, ge=0, le=100, description="Fungi population share")
    days_above_55_c: int = Field(default=0, ge=0, description="Cumulative days temperature >= 55°C")
    days_in_curing: int = Field(default=0, ge=0, description="Days spent in curing phase")
    remaining_easily_degradable_carbon_kg: float = Field(default=0.0, ge=0, description="Remaining easily-degradable carbon mass")
    total_easily_degradable_carbon_added_kg: float = Field(default=0.0, ge=0, description="Total easily-degradable carbon ever added")
    peak_mass_kg: float = Field(default=0.0, ge=0, description="Peak wet mass recorded (for volume reduction)")
    germination_index_result: Optional[float] = Field(default=None, description="GI from seed_germination_test if done")


class ObservationLogEntry(BaseModel):
    """A single observation recorded by a measurement tool."""
    entry_id: int = Field(..., ge=0, description="Auto-incrementing entry ID")
    day: int = Field(..., ge=0, description="days_elapsed when recorded")
    tool_used: str = Field(..., description="Which tool produced this entry")
    observations: Dict[str, Any] = Field(default={}, description="Key-value pairs of observations")


class CompostPileScenario(BaseModel):
    """Top-level scenario model holding the full compost pile state."""
    pile: PileState = Field(default_factory=PileState, description="The pile's complete state")
    observation_log: List[ObservationLogEntry] = Field(default=[], description="Append-only log of measurements")
    log_entry_counter: int = Field(default=0, ge=0, description="Auto-incrementing counter for log entries")
    remaining_turns: int = Field(default=30, ge=0, le=30, description="Remaining turn actions from a budget of 30")
    samples_remaining: int = Field(default=3, ge=0, le=3, description="Remaining lab sample analyses")
    current_sample_id_counter: int = Field(default=0, ge=0, description="Counter for generating sample IDs")
    taken_samples: Dict[str, bool] = Field(default={}, description="Sample ID -> consumed (True) or available (False)")
    germination_test_used: bool = Field(default=False, description="Whether seed_germination_test has been used")
    feedstock_catalog: Dict[str, FeedstockData] = Field(
        default={k: FeedstockData(**v) for k, v in FEEDSTOCK_CATALOG.items()},
        description="Immutable feedstock reference data"
    )


DATABASE_SCHEMA = [FeedstockData, PileState, ObservationLogEntry, CompostPileScenario]


# ═══════════════════════════════════════════════════════════════
# Environment Class – CompostPile
# ═══════════════════════════════════════════════════════════════

class CompostPile:
    """Manage a composting pile over simulated time.

    The assistant adds feedstocks, turns, waters, measures, and analyzes
    to produce high-quality mature compost. Hidden continuous state variables
    (C:N ratio, moisture, oxygen, temperature, microbial populations) evolve
    based on actions, and the assistant must discover phase-gated operations,
    cumulative budgets, and qualitative-to-quantitative mapping through
    experimentation.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CompostPileScenario(**config)

    # ──────────────────────────────────────────────────────────
    # Helpers – state queries
    # ──────────────────────────────────────────────────────────

    def _cn_ratio(self) -> float:
        """Compute hidden C:N ratio."""
        p = self.config.pile
        if p.nitrogen_mass_kg <= 0:
            return 999.0
        return p.carbon_mass_kg / p.nitrogen_mass_kg

    def _easily_degradable_pct(self) -> float:
        """Percentage of easily-degradable carbon remaining vs total added."""
        p = self.config.pile
        if p.total_easily_degradable_carbon_added_kg <= 0:
            return 100.0
        return (p.remaining_easily_degradable_carbon_kg / p.total_easily_degradable_carbon_added_kg) * 100.0

    def _volume_reduction_pct(self) -> float:
        """Estimate volume reduction relative to peak mass."""
        p = self.config.pile
        if p.peak_mass_kg <= 0:
            return 0.0
        return max(0.0, min(75.0, (1.0 - p.total_mass_kg / p.peak_mass_kg) * 100.0))

    def _squeeze_result(self) -> str:
        """Map moisture_pct to squeeze-test qualitative result."""
        m = self.config.pile.moisture_pct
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

    def _appearance(self) -> str:
        """Determine qualitative appearance from phase and state."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "empty"
        if p.phase == "inactive":
            return "fresh ingredients visible, layered"
        if p.phase in ("mesophilic", "thermophilic"):
            if p.heat_accumulator < 500:
                return "fresh ingredients visible, layered"
            elif p.heat_accumulator < 2000:
                return "beginning to break down, some pieces recognizable"
            else:
                return "mostly dark and crumbly, few recognizable pieces"
        if p.phase in ("cooling", "curing"):
            if p.days_in_curing < 10:
                return "mostly dark and crumbly, few recognizable pieces"
            else:
                return "dark brown, uniform, crumbly — looks like rich soil"
        if p.phase == "mature":
            return "dark brown, uniform, crumbly — looks like rich soil"
        return "fresh ingredients visible, layered"

    def _smell(self) -> str:
        """Determine qualitative smell from state."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "no strong odor"
        if p.ammonia_level > 60:
            return "strong ammonia"
        if p.ammonia_level > 25:
            return "slight ammonia"
        if p.oxygen_level < 5 or p.organic_acids_level > 50:
            return "sour / rotten eggs"
        if p.phase in ("curing", "mature") and p.organic_acids_level < 20:
            return "earthy, pleasant"
        return "earthy, pleasant"

    def _visible_organisms(self) -> str:
        """Determine visible organisms based on state."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "none visible"
        if p.phase in ("curing", "mature") and p.fungi_pct > 30:
            return "some white fungi patches"
        if p.phase in ("cooling", "curing"):
            return "tiny bugs and worms present"
        if p.phase == "inactive" and p.days_elapsed > 3:
            return "none visible"
        if p.ammonia_level > 50 or p.oxygen_level < 5:
            return "fly larvae present"
        return "none visible"

    def _volume_description(self) -> str:
        """Qualitative volume description."""
        red = self._volume_reduction_pct()
        if red < 10:
            return "full"
        elif red < 30:
            return "slightly reduced"
        elif red < 50:
            return "about half the original"
        else:
            return "significantly reduced"

    def _temperature_phase_label(self) -> str:
        """Label for temperature reading."""
        t = self.config.pile.temperature_c
        if t < 10:
            return "cold (0-10°C)"
        elif t < 30:
            return "ambient (10-30°C)"
        elif t < 40:
            return "mesophilic (30-40°C)"
        elif t < 50:
            return "thermophilic (low) (40-50°C)"
        elif t <= 65:
            return "thermophilic (optimal) (50-65°C)"
        else:
            return "overheating (danger) (>65°C)"

    def _temperature_feels(self) -> str:
        t = self.config.pile.temperature_c
        if t < 20:
            return "Cool"
        elif t < 30:
            return "Warm"
        elif t < 40:
            return "Hot"
        elif t < 55:
            return "Very hot"
        else:
            return "Extremely hot — steam rising"

    def _add_log_entry(self, tool_name: str, observations: dict):
        """Append a new observation log entry."""
        self.config.log_entry_counter += 1
        entry = ObservationLogEntry(
            entry_id=self.config.log_entry_counter,
            day=self.config.pile.days_elapsed,
            tool_used=tool_name,
            observations=observations,
        )
        self.config.observation_log.append(entry)

    # ──────────────────────────────────────────────────────────
    # Helpers – time advancement & simulation
    # ──────────────────────────────────────────────────────────

    def _advance_days(self, days: int):
        """Simulate the passage of *days* (calls _simulate_one_day each)."""
        for _ in range(days):
            self._simulate_one_day()

    def _simulate_one_day(self):
        """Simulate one full day of pile evolution."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            p.days_elapsed += 1
            p.days_since_turn += 1
            return

        # 1. Update temperature
        self._update_temperature()

        # 2. Accumulate heat-hours
        p.heat_accumulator += max(0.0, p.temperature_c - 20.0)

        # 3. Track days above 55°C (for pathogen kill)
        if p.temperature_c >= 55.0:
            p.days_above_55_c += 1

        # 4. Update phase
        self._update_phase()

        # 5. Update microbial populations
        self._update_microbial_populations()

        # 6. Nitrogen loss (ammonia volatilization)
        self._handle_nitrogen_loss()

        # 7. Moisture evaporation
        self._update_moisture()

        # 8. Oxygen consumption
        self._update_oxygen()

        # 9. Organic acids dynamics
        self._update_organic_acids()

        # 10. Pathogen level
        self._update_pathogen_level()

        # 11. Consume easily-degradable carbon
        self._consume_carbon()

        # 12. Volume update
        self._update_volume()

        # 13. Days counters
        p.days_elapsed += 1
        p.days_since_turn += 1

    def _update_temperature(self):
        """Update temperature based on current pile conditions (one day)."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            p.temperature_c = 20.0
            return

        temp = p.temperature_c
        cn = self._cn_ratio()
        moisture_ok = 40.0 <= p.moisture_pct <= 65.0
        cn_ok = 20.0 <= cn <= 40.0
        oxygen_ok = p.oxygen_level > 5.0
        has_fuel = self._easily_degradable_pct() > 15.0

        if p.phase in ("inactive", "mesophilic"):
            if cn_ok and moisture_ok and oxygen_ok and p.total_mass_kg > 0:
                if temp < 30:
                    temp += 3.0
                elif temp < 40:
                    temp += 2.0
                elif temp < 55:
                    temp += 3.0
                elif temp < 65:
                    temp += 1.0
                else:
                    temp -= 1.0
            else:
                if temp > 25:
                    temp -= 1.0
                elif temp > 20:
                    temp -= 0.5

        elif p.phase == "thermophilic":
            if not has_fuel or not (cn_ok and moisture_ok):
                temp -= 3.0
            elif temp > 65.0:
                temp -= 2.0
            elif temp < 40.0:
                temp += 3.0
            elif not oxygen_ok:
                temp -= 2.0
            # else maintain

        elif p.phase == "cooling":
            temp -= 2.0
            if temp < 25:
                temp = max(20.0, temp - 1.0)

        elif p.phase in ("curing", "mature"):
            temp = max(20.0, temp - 1.0)

        p.temperature_c = max(0.0, min(80.0, temp))

    def _update_phase(self):
        """Check and perform phase transitions."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            p.phase = "inactive"
            return

        if p.phase == "inactive":
            if p.heat_accumulator >= 100.0:
                p.phase = "mesophilic"

        elif p.phase == "mesophilic":
            if p.temperature_c > 40.0 and p.days_since_turn >= 1:
                p.phase = "thermophilic"

        elif p.phase == "thermophilic":
            if p.temperature_c < 40.0 and self._easily_degradable_pct() < 15.0 and p.heat_accumulator >= 300:
                p.phase = "cooling"

        elif p.phase == "cooling":
            if p.temperature_c < 30.0 and p.days_since_turn >= 3:
                p.phase = "curing"
                p.days_in_curing = 0

        elif p.phase == "curing":
            if p.organic_acids_level < 15.0 and p.days_in_curing >= 20:
                p.phase = "mature"
            else:
                p.days_in_curing += 1

    def _update_microbial_populations(self):
        """Shift microbial populations based on temperature."""
        p = self.config.pile
        temp = p.temperature_c

        if p.total_mass_kg <= 0:
            p.mesophilic_bacteria_pct = 0.0
            p.thermophilic_bacteria_pct = 0.0
            p.fungi_pct = 0.0
            return

        # Mesophilic: thrive at 20-40°C
        # Thermophilic: thrive at 40-65°C
        # Fungi: thrive during cooling/curing (15-35°C)

        if temp >= 55.0:
            p.mesophilic_bacteria_pct = max(0.0, p.mesophilic_bacteria_pct - 5.0)
            p.thermophilic_bacteria_pct = min(90.0, p.thermophilic_bacteria_pct + 5.0)
            p.fungi_pct = max(0.0, p.fungi_pct - 3.0)
        elif temp >= 40.0:
            p.mesophilic_bacteria_pct = max(10.0, p.mesophilic_bacteria_pct - 3.0)
            p.thermophilic_bacteria_pct = min(80.0, p.thermophilic_bacteria_pct + 4.0)
            p.fungi_pct = max(0.0, p.fungi_pct - 1.0)
        elif temp >= 25.0:
            p.mesophilic_bacteria_pct = min(70.0, p.mesophilic_bacteria_pct + 3.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 4.0)
            if p.phase in ("cooling", "curing", "mature"):
                p.fungi_pct = min(40.0, p.fungi_pct + 2.0)
        else:
            p.mesophilic_bacteria_pct = min(50.0, p.mesophilic_bacteria_pct + 1.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 5.0)
            p.fungi_pct = min(50.0, p.fungi_pct + 1.0)

        # Normalize so the three sum to approx 100
        total = p.mesophilic_bacteria_pct + p.thermophilic_bacteria_pct + p.fungi_pct
        if total > 0:
            scale = 100.0 / total
            p.mesophilic_bacteria_pct = min(100.0, p.mesophilic_bacteria_pct * scale)
            p.thermophilic_bacteria_pct = min(100.0, p.thermophilic_bacteria_pct * scale)
            p.fungi_pct = min(100.0, p.fungi_pct * scale)

    def _handle_nitrogen_loss(self):
        """Ammonia volatilization when C:N < 20 and temp > 40°C."""
        p = self.config.pile
        cn = self._cn_ratio()

        if cn < 20.0 and p.temperature_c > 40.0 and p.nitrogen_mass_kg > 0:
            # Lose 0.5-1.5% of remaining nitrogen per day
            loss_fraction = 0.008  # 0.8% per day
            n_lost = p.nitrogen_mass_kg * loss_fraction
            # Update nitrogen mass
            p.nitrogen_mass_kg = max(0.0, p.nitrogen_mass_kg - n_lost)
            # Track cumulative loss percentage
            p.total_n_loss_pct = min(100.0, p.total_n_loss_pct + loss_fraction * 100.0)
            p.ammonia_level = min(100.0, p.ammonia_level + 3.0)
        else:
            # Ammonia levels decrease when conditions improve
            p.ammonia_level = max(0.0, p.ammonia_level - 2.0)

    def _update_moisture(self):
        """Evaporation: moisture decreases based on temperature and turning."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return

        # Base evaporation
        evap_rate = 0.003 * (p.temperature_c / 20.0)  # 0.3% at 20°C, more at higher temps

        water_loss_kg = p.water_mass_kg * evap_rate
        p.water_mass_kg = max(0.0, p.water_mass_kg - water_loss_kg)
        p.total_mass_kg = p.dry_mass_kg + p.water_mass_kg

        if p.total_mass_kg > 0:
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0
        else:
            p.moisture_pct = 0.0

    def _update_oxygen(self):
        """Microbial oxygen consumption."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            p.oxygen_level = 21.0
            return

        # Consumption depends on temperature (activity level)
        if p.temperature_c > 40.0:
            consumption = 2.5
        elif p.temperature_c > 25.0:
            consumption = 1.5
        else:
            consumption = 0.5

        p.oxygen_level = max(0.0, p.oxygen_level - consumption)

    def _update_organic_acids(self):
        """Organic acids production and consumption."""
        p = self.config.pile

        if p.phase in ("mesophilic", "thermophilic"):
            # Acids are produced during active decomposition
            cn = self._cn_ratio()
            if cn > 40.0 or cn < 15.0:
                p.organic_acids_level = min(100.0, p.organic_acids_level + 3.0)
            else:
                p.organic_acids_level = min(100.0, p.organic_acids_level + 1.5)

        elif p.phase in ("cooling", "curing"):
            # Acids are consumed by fungi and mesophilic microbes
            consumption = 3.0 if p.fungi_pct > 20 else 1.5
            p.organic_acids_level = max(0.0, p.organic_acids_level - consumption)

        elif p.phase == "mature":
            p.organic_acids_level = max(0.0, p.organic_acids_level - 2.0)

    def _update_pathogen_level(self):
        """Pathogen reduction at high temperatures."""
        p = self.config.pile
        if p.temperature_c >= 55.0:
            p.pathogen_level = max(0.0, p.pathogen_level - 8.0)
        elif p.temperature_c >= 45.0:
            p.pathogen_level = max(0.0, p.pathogen_level - 3.0)
        # else stable

    def _consume_carbon(self):
        """Consume easily-degradable carbon based on temperature."""
        p = self.config.pile
        if p.remaining_easily_degradable_carbon_kg <= 0:
            return

        if p.temperature_c > 40.0:
            consumption_rate = 0.08  # 8% of remaining per day (~23 days to reach <15%)
        elif p.temperature_c > 30.0:
            consumption_rate = 0.025  # 2.5%
        elif p.temperature_c > 20.0:
            consumption_rate = 0.008  # 0.8%
        else:
            consumption_rate = 0.002

        consumed = p.remaining_easily_degradable_carbon_kg * consumption_rate
        p.remaining_easily_degradable_carbon_kg = max(0.0, p.remaining_easily_degradable_carbon_kg - consumed)

        # Also reduce total carbon and dry mass (CO2 loss)
        carbon_lost = consumed
        p.carbon_mass_kg = max(0.0, p.carbon_mass_kg - carbon_lost)

        # Dry mass decreases by the carbon lost (plus associated non-carbon, simplified)
        dry_loss = carbon_lost * 1.3
        p.dry_mass_kg = max(0.0, p.dry_mass_kg - dry_loss)
        p.total_mass_kg = p.dry_mass_kg + p.water_mass_kg

        if p.total_mass_kg > 0:
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0
        else:
            p.moisture_pct = 0.0

    def _update_volume(self):
        """Track peak mass for volume reduction estimation."""
        p = self.config.pile
        if p.total_mass_kg > p.peak_mass_kg:
            p.peak_mass_kg = p.total_mass_kg

    def _apply_turn_temperature_effect(self):
        """Apply temperature changes from turning (called inside turn_pile, not _simulate_one_day)."""
        p = self.config.pile
        temp = p.temperature_c
        phase = p.phase

        if temp > 65.0:
            # Overheating: significant cooling
            temp -= 7.0
            p.temperature_c = max(0.0, temp)
        elif 40.0 <= temp <= 65.0 and phase == "thermophilic":
            # Active thermophilic: moderate cooling
            temp -= 4.0
            p.temperature_c = max(0.0, temp)
        elif temp < 40.0 and phase not in ("cooling", "curing", "mature"):
            # Cold pile: turn can re-invigorate (small rise)
            temp += 3.0
            p.temperature_c = min(80.0, temp)
        # else: cooling/curing turn has minimal temperature effect

        # Apply moisture loss from turning (1-3%)
        if p.total_mass_kg > 0:
            evap_loss = 0.02 * p.water_mass_kg
            p.water_mass_kg = max(0.0, p.water_mass_kg - evap_loss)
            p.total_mass_kg = p.dry_mass_kg + p.water_mass_kg
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0

    def _add_feedstock_to_pile(self, feedstock_name: str, amount_kg: float):
        """Add feedstock mass to the pile (helper, no time advancement)."""
        p = self.config.pile
        fs = self.config.feedstock_catalog[feedstock_name]

        # Compute dry and water mass from feedstock
        dry_mass_added = amount_kg * (1.0 - fs.moisture_pct / 100.0)
        water_added = amount_kg * (fs.moisture_pct / 100.0)
        carbon_added = dry_mass_added * (fs.carbon_pct / 100.0)
        nitrogen_added = dry_mass_added * (fs.nitrogen_pct / 100.0)
        easily_degradable_added = carbon_added * fs.easily_degradable_fraction

        # Update pile masses
        p.total_mass_kg += amount_kg
        p.dry_mass_kg += dry_mass_added
        p.water_mass_kg += water_added
        p.carbon_mass_kg += carbon_added
        p.nitrogen_mass_kg += nitrogen_added
        p.remaining_easily_degradable_carbon_kg += easily_degradable_added
        p.total_easily_degradable_carbon_added_kg += easily_degradable_added

        # Update moisture %
        if p.total_mass_kg > 0:
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0

        # Update peak mass
        if p.total_mass_kg > p.peak_mass_kg:
            p.peak_mass_kg = p.total_mass_kg

        # Reset phase if curing or mature
        if p.phase in ("curing", "mature"):
            p.phase = "inactive"
            p.heat_accumulator = 0.0

    def _pile_description(self) -> str:
        """Qualitative description of the pile's composition."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "The pile is empty."

        cn = self._cn_ratio()
        parts = []
        if 20 <= cn <= 40:
            parts.append("The pile has a good mix of green and brown materials.")
        elif cn < 20:
            parts.append("The pile seems heavy on greens (nitrogen-rich materials).")
        else:
            parts.append("The pile seems heavy on browns (carbon-rich materials).")

        parts.append(f"The pile weighs about {p.total_mass_kg:.1f} kg.")
        return " ".join(parts)

    # ──────────────────────────────────────────────────────────
    # Tools – Agent-facing
    # ──────────────────────────────────────────────────────────

    @tool
    def add_feedstock(self, feedstock_name: str, amount_kg: float) -> str:
        """Add a quantity of feedstock to the pile.

        On first call when pile is empty, initializes state. Adds the feedstock's
        carbon, nitrogen, and moisture mass. Advances days_elapsed by 1. If the pile
        had reached curing or mature phase, resets phase to inactive.

        Args:
            feedstock_name: One of the 12 known feedstock names (e.g. vegetable_scraps).
            amount_kg: Mass in kilograms to add (min 0.5, max 50).

        Returns:
            A confirmation message with qualitative description of the pile.
            Never returns exact numeric values.
        """
        # Validate feedstock_name
        if feedstock_name not in self.config.feedstock_catalog:
            return "Unknown feedstock."

        # Validate amount
        if amount_kg < 0.5 or amount_kg > 50.0:
            return "Amount must be between 0.5 and 50 kg."

        p = self.config.pile
        fs = self.config.feedstock_catalog[feedstock_name]

        # Add feedstock to the pile
        self._add_feedstock_to_pile(feedstock_name, amount_kg)

        # Advance time by 1 day
        self._advance_days(1)

        msg = f"Added {amount_kg} kg of {fs.description} "
        msg += f"({'green' if fs.category == 'green' else 'brown'} material). "
        msg += self._pile_description()

        self._add_log_entry("add_feedstock", {
            "feedstock": feedstock_name,
            "amount_kg": amount_kg,
            "category": fs.category,
        })

        return msg

    @tool
    def turn_pile(self) -> str:
        """Turn the pile.

        Resets days_since_turn to 0, increments total_turns, consumes 1 unit from
        the hidden turn budget (30 total). Adds oxygen, adjusts temperature based
        on current conditions, and reduces moisture slightly.

        Returns:
            Flavour-text description of what happened, including days_since_turn
            and remaining turn budget.
        """
        if self.config.remaining_turns <= 0:
            return "You have no more energy for turning. The pile must be managed passively from here."

        p = self.config.pile

        if p.total_mass_kg <= 0:
            return "The pile is empty. Nothing to turn."

        # Consume a turn
        self.config.remaining_turns -= 1
        p.total_turns += 1
        p.days_since_turn = 0

        # Apply temperature effect of turning
        self._apply_turn_temperature_effect()

        # Restore oxygen
        p.oxygen_level = min(21.0, p.oxygen_level + 12.0)

        # Build response
        temp = p.temperature_c
        phase = p.phase
        response_parts = []

        if temp > 60:
            response_parts.append("Steam rises as you turn the pile, releasing a warm earthy smell. The center feels very hot.")
        elif temp > 40:
            response_parts.append("You turn the pile, releasing heat from the core. It smells earthy and warm.")
        elif phase in ("cooling", "curing"):
            response_parts.append("Turning reveals that the pile is cooling down. The material is dark and crumbly.")
        elif phase == "mature":
            response_parts.append("The pile is dark, rich, and crumbly. Turning doesn't produce any heat.")
        else:
            response_parts.append("You turn the pile, aerating the materials. It looks fresh and mixed.")

        # Check if turning produces reheating signal
        if phase in ("cooling", "curing", "mature"):
            response_parts.append("The pile no longer heats up after turning.")
        elif temp < 40:
            response_parts.append("The pile warms slightly from the aeration.")

        # Advance time by 1 day
        self._advance_days(1)

        response_parts.append(f"Days since last turn: {p.days_since_turn}.")
        response_parts.append(f"Energy remaining: {self.config.remaining_turns}.")

        result = " ".join(response_parts)

        self._add_log_entry("turn_pile", {
            "temperature_after_turn_c": round(p.temperature_c, 1),
            "phase": p.phase,
            "remaining_turns": self.config.remaining_turns,
        })

        return result

    @tool
    def water_pile(self, amount_liters: float) -> str:
        """Add water to the pile.

        Each liter adds moisture mass. If moisture exceeds 65%, warns of saturation.
        If moisture exceeds 75%, some water drains as leachate.

        Args:
            amount_liters: Water to add in liters (min 0.5, max 20).

        Returns:
            A qualitative moisture assessment.
        """
        if amount_liters < 0.5 or amount_liters > 20.0:
            return "Amount must be between 0.5 and 20 liters."

        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "The pile is empty. Adding water would just run off."

        water_added_kg = amount_liters  # 1L ≈ 1kg

        p.water_mass_kg += water_added_kg
        p.total_mass_kg = p.dry_mass_kg + p.water_mass_kg
        p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0

        # Drain if >75%
        drained = False
        if p.moisture_pct > 75.0:
            excess = p.moisture_pct - 75.0
            drain_water = p.water_mass_kg * (excess / p.moisture_pct)
            p.water_mass_kg -= drain_water
            p.total_mass_kg = p.dry_mass_kg + p.water_mass_kg
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0
            drained = True

        # Determine qualitative assessment
        m = p.moisture_pct
        if m > 70:
            msg = "Water pools on the surface — the pile is saturated."
            if drained:
                msg += " Some water drains as leachate."
        elif m > 65:
            msg = "The pile feels very wet. Be careful not to overwater."
        elif m > 54:
            msg = "The pile now feels damp but not soggy."
        elif m > 40:
            msg = "The pile is moderately moist."
        else:
            msg = "The pile still feels dry. More water may be needed."

        # Advance time by 1 day
        self._advance_days(1)

        self._add_log_entry("water_pile", {
            "amount_liters": amount_liters,
            "drained": drained,
        })

        return msg

    @tool
    def measure_temperature(self) -> dict:
        """Probe the core temperature.

        Does NOT advance time. Returns exact temperature and phase label.

        Returns:
            A dict with temperature_c, phase_label, and feels fields.
        """
        p = self.config.pile
        if p.total_mass_kg <= 0:
            result = {
                "temperature_c": 20.0,
                "phase_label": "inactive",
                "feels": "Ambient",
            }
        else:
            result = {
                "temperature_c": round(p.temperature_c, 1),
                "phase_label": self._temperature_phase_label(),
                "feels": self._temperature_feels(),
            }

        self._add_log_entry("measure_temperature", {
            "temperature_c": result["temperature_c"],
            "phase_label": result["phase_label"],
        })

        result["observation_logged"] = True
        return result

    @tool
    def inspect_pile(self) -> dict:
        """Return qualitative observations about the pile's current state.

        Does NOT advance time. Primary discovery tool for understanding
        the pile without depleting sample budget.

        Returns:
            A dict with appearance, smell, squeeze_test, volume, visible_organisms,
            and phase fields — all qualitative, never exact numeric values.
        """
        p = self.config.pile
        if p.total_mass_kg <= 0:
            result = {
                "appearance": "empty",
                "smell": "no strong odor",
                "squeeze_test": "N/A — pile is empty",
                "volume": "empty",
                "visible_organisms": "none visible",
                "phase": "inactive",
            }
        else:
            result = {
                "appearance": self._appearance(),
                "smell": self._smell(),
                "squeeze_test": self._squeeze_result(),
                "volume": self._volume_description(),
                "visible_organisms": self._visible_organisms(),
                "phase": p.phase,
            }

        self._add_log_entry("inspect_pile", dict(result))
        return result

    @tool
    def take_sample(self) -> str:
        """Take a physical sample for later analysis.

        Limited to 3 per session. Advances days_elapsed by 1.

        Returns:
            A sample ID string (e.g., sample-001). No analysis results yet.
        """
        if self.config.samples_remaining <= 0:
            return "No sample containers remaining."

        self.config.current_sample_id_counter += 1
        sample_id = f"sample-{self.config.current_sample_id_counter:03d}"
        self.config.taken_samples[sample_id] = False  # not yet consumed
        self.config.samples_remaining -= 1

        # Advance time by 1 day
        self._advance_days(1)

        self._add_log_entry("take_sample", {
            "sample_id": sample_id,
            "samples_remaining": self.config.samples_remaining,
        })

        return f"Sample taken: {sample_id}"

    @tool
    def analyze_sample(self, sample_id: str, analysis_type: str) -> dict:
        """Analyze a previously taken sample.

        Consumes the sample (used up). Returns exact numeric data for the
        selected analysis type. This is the ONLY way to get precise numbers.

        Args:
            sample_id: Sample ID from take_sample().
            analysis_type: One of cn_ratio, moisture, ph, npk, maturity_panel.

        Returns:
            A dict with the requested analysis data.
        """
        valid_types = {"cn_ratio", "moisture", "ph", "npk", "maturity_panel"}
        if analysis_type not in valid_types:
            return {"error": "Unknown analysis type."}

        if sample_id not in self.config.taken_samples:
            return {"error": "Sample not found or already analyzed."}

        if self.config.taken_samples[sample_id]:
            return {"error": "Sample not found or already analyzed."}

        # Consume the sample
        self.config.taken_samples[sample_id] = True

        p = self.config.pile
        cn = self._cn_ratio()

        result = {}

        if analysis_type == "cn_ratio":
            result = {"cn_ratio": round(cn, 1)}

        elif analysis_type == "moisture":
            result = {"moisture_pct": round(p.moisture_pct, 1)}

        elif analysis_type == "ph":
            # pH is derived from organic acids and feedstock mix
            ph = 7.0 - (p.organic_acids_level / 100.0) * 2.5
            result = {"ph": round(ph, 1)}

        elif analysis_type == "npk":
            if p.dry_mass_kg > 0:
                n_pct = (p.nitrogen_mass_kg / p.dry_mass_kg) * 100.0
            else:
                n_pct = 0.0
            p2o5_pct = round(0.3 + (n_pct * 0.4), 2)
            k2o_pct = round(0.5 + (n_pct * 0.6), 2)
            result = {
                "n_pct": round(n_pct, 2),
                "p2o5_pct": p2o5_pct,
                "k2o_pct": k2o_pct,
            }

        elif analysis_type == "maturity_panel":
            ph = 7.0 - (p.organic_acids_level / 100.0) * 2.5
            if p.organic_acids_level < 10 and p.phase in ("curing", "mature"):
                gi = 80.0 + (p.days_in_curing / 20.0) * 20.0
                gi = min(100.0, gi)
            elif p.organic_acids_level < 25:
                gi = 60.0
            elif p.organic_acids_level < 50:
                gi = 40.0
            else:
                gi = 20.0
            result = {
                "cn_ratio": round(cn, 1),
                "moisture_pct": round(p.moisture_pct, 1),
                "ph": round(ph, 1),
                "germination_index": round(gi, 1),
            }

        self._add_log_entry("analyze_sample", {
            "sample_id": sample_id,
            "analysis_type": analysis_type,
            "result": result,
        })

        return result

    @tool
    def seed_germination_test(self) -> dict:
        """Perform a 10-day seed germination test on the compost.

        Can only be used once per session unless reset. Advances days_elapsed by 10.
        Returns germination count, root length comparison, GI, and assessment.

        Returns:
            A dict with seeds_germinated, control_germination, avg_root_length_pct_of_control,
            germination_index, and assessment.
        """
        p = self.config.pile

        if p.total_mass_kg <= 0:
            return {"error": "The pile is empty. Nothing to test."}

        if self.config.germination_test_used:
            return {"error": "A germination test has already been conducted this session."}

        # Check if pile is too hot
        if p.temperature_c > 50.0:
            return {
                "error": "The pile is too hot for seeds — they would be cooked.",
                "temperature_c": round(p.temperature_c, 1),
            }

        # Can only do test if pile is in cooling or beyond
        if p.phase in ("inactive", "mesophilic", "thermophilic"):
            return {
                "error": "The pile is still actively decomposing. Seeds would not survive.",
                "phase": p.phase,
            }

        self.config.germination_test_used = True

        # Simulate 10 days
        self._advance_days(10)

        # Calculate GI based on organic acids, curing time, pathogen level
        oa = p.organic_acids_level
        if oa < 10 and p.phase in ("curing", "mature") and p.days_in_curing >= 20:
            gi = 85.0 + min(15.0, p.days_in_curing / 2.0)
            gi = min(100.0, gi)
            assessment = "Excellent — mature, non-phytotoxic compost suitable for all uses."
        elif oa < 20 and p.phase in ("curing", "mature"):
            gi = 65.0 + min(20.0, p.days_in_curing * 2.0)
            gi = min(95.0, gi)
            assessment = "The compost is approaching maturity but may still have mild phytotoxic effects. Allow more curing time."
        elif oa < 35:
            gi = 40.0 + (35.0 - oa) * 2.0
            gi = min(65.0, gi)
            assessment = "The compost still contains moderate levels of phytotoxic organic acids. More curing needed."
        else:
            gi = 20.0 + (50.0 - min(50.0, oa)) * 0.6
            gi = min(50.0, gi)
            assessment = "The compost is still phytotoxic — not safe for plants. Allow more curing time."

        seeds_germinated = max(0, min(20, int(20 * gi / 100.0)))
        control_germ = 20
        root_length_pct = gi * 0.95

        result = {
            "seeds_germinated": seeds_germinated,
            "control_germination": control_germ,
            "avg_root_length_pct_of_control": round(root_length_pct, 1),
            "germination_index": round(gi, 1),
            "assessment": assessment,
        }

        # Store GI for finalize
        p.germination_index_result = round(gi, 1)

        self._add_log_entry("seed_germination_test", dict(result))
        return result

    @tool
    def finalize_compost(self) -> dict:
        """Declare the compost finished and perform final quality assessment.

        Returns:
            A dict with grade, nutrient values, and assessment.
        """
        p = self.config.pile

        if p.total_mass_kg <= 0:
            return {"error": "Nothing to finalize."}

        if p.phase in ("mesophilic", "thermophilic"):
            return {
                "error": "The pile is still actively decomposing. Finalizing now would produce immature compost.",
                "phase": p.phase,
            }

        cn = self._cn_ratio()
        pathogen_kill = p.days_above_55_c >= 3
        gi = p.germination_index_result

        # Compute grade
        grade = "Poor"
        assessment_parts = []

        if cn < 8 or cn > 25:
            grade = "Poor"
            assessment_parts.append(f"C:N ratio of {cn:.1f}:1 is outside the ideal range.")
        elif 15 <= cn <= 20:
            if p.phase in ("curing", "mature") and pathogen_kill:
                if gi is not None and gi >= 80 and p.total_n_loss_pct < 20 and p.days_in_curing >= 28:
                    grade = "Excellent"
                    assessment_parts.append("Mature, stable compost suitable for all garden uses.")
                elif gi is not None and gi >= 65 and p.total_n_loss_pct <= 30 and p.days_in_curing >= 14:
                    grade = "Good"
                    assessment_parts.append("Good quality compost, suitable for most garden uses.")
                elif gi is not None and gi >= 50 and p.total_n_loss_pct <= 40 and p.days_in_curing >= 7:
                    grade = "Fair"
                    assessment_parts.append("Acceptable compost with some limitations.")
                else:
                    grade = "Fair"
                    assessment_parts.append("Fair compost quality.")
            else:
                grade = "Fair"
                assessment_parts.append("C:N is acceptable but pathogen kill or maturity incomplete.")
        elif 10 <= cn <= 15:
            if p.phase == "mature" and pathogen_kill:
                if gi is not None and gi >= 80 and p.total_n_loss_pct < 20 and p.days_in_curing >= 28:
                    grade = "Excellent"
                    assessment_parts.append("Mature, stable compost suitable for all garden uses. Rich dark colour, earthy smell, excellent structure.")
                else:
                    grade = "Good"
                    assessment_parts.append("Good compost quality.")
            elif p.phase in ("curing", "mature") and pathogen_kill:
                grade = "Good"
                assessment_parts.append("Good compost quality with adequate maturity.")
            else:
                grade = "Fair"
                assessment_parts.append("C:N is ideal but other factors need improvement.")

        if grade == "Poor":
            if not assessment_parts:
                assessment_parts.append("Compost quality is poor. Consider adjusting the process.")

        # Build nutrient values
        if p.dry_mass_kg > 0:
            n_pct = (p.nitrogen_mass_kg / p.dry_mass_kg) * 100.0
        else:
            n_pct = 0.0
        p2o5_pct = round(0.3 + (n_pct * 0.4), 2)
        k2o_pct = round(0.5 + (n_pct * 0.6), 2)

        result = {
            "grade": grade,
            "cn_ratio_final": round(cn, 1),
            "moisture_final_pct": round(p.moisture_pct, 1),
            "n_pct": round(n_pct, 2),
            "p2o5_pct": p2o5_pct,
            "k2o_pct": k2o_pct,
            "pathogen_elimination": pathogen_kill,
            "germination_index": gi if gi is not None else "N/A",
            "phytotoxin_free": p.organic_acids_level < 15.0,
            "total_nitrogen_loss_pct": round(p.total_n_loss_pct, 1),
            "curing_days": p.days_in_curing,
            "assessment": " ".join(assessment_parts),
        }

        self._add_log_entry("finalize_compost", dict(result))
        return result

    @tool
    def view_pile_history(self) -> dict:
        """Return the observation log and summary statistics.

        Returns:
            A dict with the list of log entries, days_elapsed, and total_turns.
        """
        p = self.config.pile
        return {
            "log_entries": [
                {
                    "entry_id": e.entry_id,
                    "day": e.day,
                    "tool": e.tool_used,
                    "observations": e.observations,
                }
                for e in self.config.observation_log
            ],
            "days_elapsed": p.days_elapsed,
            "total_turns": p.total_turns,
            "remaining_turns": self.config.remaining_turns,
            "samples_remaining": self.config.samples_remaining,
        }

    @tool
    def reset_session(self) -> str:
        """Reset all state to defaults.

        Clears the pile, restores turn budget to 30 and sample count to 3,
        and clears the observation log.

        Returns:
            A confirmation message.
        """
        self.config = CompostPileScenario()
        return "Session reset. The pile is empty. All budgets restored."


TOOL_CLASS = CompostPile
