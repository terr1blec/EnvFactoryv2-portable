"""
CompostPile — A Living Composting Ecosystem
Hidden-mechanic environment for agricultural domain with phase-gated operations,
cumulative resource budgets, and partial observability.
"""

from typing import Dict, List
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
#  Reference Data  (immutable class-level catalog)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
#  Pydantic v2 Schema
# ---------------------------------------------------------------------------

class ObservationLogEntry(BaseModel):
    """A single entry in the observation log."""
    entry_id: int = Field(..., ge=1, description="Auto-incrementing entry ID")
    day: int = Field(..., ge=0, description="Days elapsed when recorded")
    tool_used: str = Field(..., description="Tool that produced this entry")
    observations: Dict[str, object] = Field(
        default={}, description="Key-value pairs of observed data"
    )


class Pile(BaseModel):
    """The central composting pile entity with hidden and visible state."""

    # ---- Visible / partially observable fields ----
    pile_id: str = Field(
        default="pile-001",
        description="Fixed identifier for this pile",
    )
    total_mass_kg: float = Field(
        default=0.0, ge=0.0, description="Total wet mass in kg"
    )
    temperature_c: float = Field(
        default=20.0, ge=0.0, le=80.0, description="Core temperature in °C"
    )
    phase: str = Field(
        default="inactive",
        pattern=r"^(inactive|mesophilic|thermophilic|cooling|curing|mature)$",
        description="Current composting phase",
    )
    days_elapsed: int = Field(
        default=0, ge=0, description="Simulated days since first feedstock added"
    )
    days_since_turn: int = Field(
        default=0, ge=0, description="Days since last turning"
    )
    total_turns: int = Field(
        default=0, ge=0, description="Lifetime count of turns"
    )
    turn_budget_remaining: int = Field(
        default=30, ge=0, le=30, description="Remaining allowed turn actions"
    )
    samples_taken: int = Field(
        default=0, ge=0, le=3, description="Physical samples taken this session"
    )
    volume_reduction_pct: float = Field(
        default=0.0, ge=0.0, le=75.0,
        description="How much the pile has shrunk relative to peak volume",
    )

    # ---- Hidden fields (never returned directly) ----
    carbon_mass_kg: float = Field(
        default=0.0, ge=0.0, description="Mass of elemental carbon in kg (hidden)"
    )
    nitrogen_mass_kg: float = Field(
        default=0.0, ge=0.0, description="Mass of elemental nitrogen in kg (hidden)"
    )
    water_mass_kg: float = Field(
        default=0.0, ge=0.0, description="Mass of water in kg (hidden)"
    )
    oxygen_level: float = Field(
        default=21.0, ge=0.0, le=21.0,
        description="Percent oxygen in pore spaces (hidden)",
    )
    heat_accumulator: float = Field(
        default=0.0, ge=0.0,
        description="Cumulative heat-hours above 20°C (hidden)",
    )
    organic_acids_level: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Phytotoxic organic acids level (hidden)",
    )
    pathogen_level: float = Field(
        default=100.0, ge=0.0, le=100.0,
        description="Pathogen load 0–100 (hidden)",
    )
    ammonia_level: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Ammonia volatilization indicator (hidden)",
    )
    total_n_loss_pct: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Cumulative nitrogen lost to volatilization (hidden)",
    )
    ph: float = Field(
        default=7.0, ge=0.0, le=14.0, description="Current pH of the pile (hidden)"
    )
    mesophilic_bacteria_pct: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Population share of mesophilic microbes (hidden)",
    )
    thermophilic_bacteria_pct: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Population share of thermophilic microbes (hidden)",
    )
    fungi_pct: float = Field(
        default=0.0, ge=0.0, le=100.0,
        description="Population share of fungi (hidden)",
    )
    days_above_55: int = Field(
        default=0, ge=0,
        description="Cumulative days at >=55°C (pathogen kill tracking)",
    )
    days_in_curing: int = Field(
        default=0, ge=0, description="Days spent in curing phase",
    )
    days_stable_below_30: int = Field(
        default=0, ge=0,
        description="Consecutive days temperature < 30°C in cooling phase",
    )
    initial_carbon_mass_kg: float = Field(
        default=0.0, ge=0.0,
        description="Carbon mass baseline for phase-gating and fuel tracking",
    )
    next_sample_id: int = Field(
        default=1, ge=1, description="Counter for generating sample IDs"
    )
    next_log_entry_id: int = Field(
        default=1, ge=1, description="Counter for log entry IDs"
    )
    germination_test_used: bool = Field(
        default=False, description="Whether seed_germination_test has been used"
    )


class SampleRecord(BaseModel):
    """Tracks a taken sample and whether it has been consumed by analysis."""
    sample_id: str = Field(..., description="Sample identifier")
    day_taken: int = Field(..., ge=0, description="Day the sample was taken")
    consumed: bool = Field(
        default=False, description="Whether the sample has been analyzed"
    )


class CompostScenario(BaseModel):
    """Top-level scenario model holding the complete compost-pile state."""
    pile: Pile = Field(default=Pile(), description="The composting pile")
    observation_log: List[ObservationLogEntry] = Field(
        default=[], description="Append-only log of measurements and inspections"
    )
    samples: Dict[str, SampleRecord] = Field(
        default={}, description="Samples taken, keyed by sample_id"
    )


DATABASE_SCHEMA = [ObservationLogEntry, Pile, SampleRecord, CompostScenario]


# ---------------------------------------------------------------------------
#  Environment
# ---------------------------------------------------------------------------

class CompostPile:
    """Manage a composting pile over simulated time.

    Build and maintain the pile by adding feedstocks, turning, watering,
    inspecting, and testing.  Uncover hidden phase-gated rules and shared
    budgets to produce mature, high-quality compost.
    """

    HEAT_LOSS_COEFF = 0.3           # how quickly the pile loses heat to ambient
    MESOPHILIC_HEAT_GEN = 7.0       # max heat generation in mesophilic phase
    THERMOPHILIC_HEAT_GEN = 13.0    # max heat generation in thermophilic phase

    def __init__(self, config: dict) -> None:
        self.config = CompostScenario(**config)

    # ── Helpers (private, not tools) ────────────────────────────────────

    def _get_cn_ratio(self) -> float:
        """Compute current C:N ratio (hidden value)."""
        n = self.config.pile.nitrogen_mass_kg
        if n <= 0:
            return 9999.0
        return self.config.pile.carbon_mass_kg / n

    def _get_moisture_pct(self) -> float:
        """Compute current moisture percentage."""
        m = self.config.pile.total_mass_kg
        if m <= 0:
            return 0.0
        return (self.config.pile.water_mass_kg / m) * 100.0

    @staticmethod
    def _get_squeeze_result(moisture: float) -> str:
        """Map moisture % to squeeze-test qualitative result."""
        if moisture < 40:
            return "dry and dusty — no drops"
        if moisture < 54:
            return "damp but no drops"
        if moisture < 65:
            return "moist — one or two drops"
        if moisture < 70:
            return "wet — many drops"
        return "soggy — streams of water"

    def _get_appearance(self) -> str:
        """Qualitative appearance based on phase and progress."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "empty — no material in the pile"
        if p.phase in ("inactive",):
            if p.heat_accumulator < 50:
                return "fresh ingredients visible, layered"
            return "beginning to break down, some pieces recognizable"
        if p.phase in ("mesophilic", "thermophilic"):
            if p.heat_accumulator < 2000:
                return "beginning to break down, some pieces recognizable"
            return "mostly dark and crumbly, few recognizable pieces"
        if p.phase in ("cooling",):
            return "mostly dark and crumbly, few recognizable pieces"
        if p.phase in ("curing", "mature"):
            if p.days_in_curing < 10:
                return "mostly dark and crumbly, few recognizable pieces"
            return "dark brown, uniform, crumbly — looks like rich soil"
        return "fresh ingredients visible, layered"

    def _get_smell(self) -> str:
        """Qualitative smell based on ammonia and organic acids."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "no strong odor"
        if p.ammonia_level >= 60:
            return "strong ammonia"
        if p.ammonia_level >= 25:
            return "slight ammonia"
        if p.organic_acids_level >= 40:
            return "sour / rotten eggs"
        if p.phase in ("curing", "mature") and p.organic_acids_level < 20:
            return "earthy, pleasant"
        return "earthy, pleasant"

    def _get_volume_description(self) -> str:
        """Qualitative volume description."""
        vr = self.config.pile.volume_reduction_pct
        if vr < 5:
            return "full"
        if vr < 25:
            return "slightly reduced"
        if vr < 50:
            return "about half the original"
        return "significantly reduced"

    def _get_visible_organisms(self) -> str:
        """Qualitative observation of visible life."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "none visible"
        if p.ammonia_level > 50 or p.organic_acids_level > 60:
            return "fly larvae present"
        if p.fungi_pct > 20:
            return "some white fungi patches"
        if p.phase in ("curing", "mature"):
            return "tiny bugs and worms present"
        return "none visible"

    def _get_phase_label(self) -> str:
        """Human-readable phase label."""
        p = self.config.pile
        t = p.temperature_c
        if p.phase == "inactive":
            return "inactive"
        if p.phase == "mesophilic":
            return "mesophilic (30-40°C)"
        if p.phase == "thermophilic":
            if t > 65:
                return "thermophilic — overheating (danger)"
            if t >= 50:
                return "thermophilic (optimal 50-65°C)"
            if t >= 40:
                return "thermophilic (low 40-50°C)"
            return "thermophilic"
        if p.phase == "cooling":
            return "cooling"
        if p.phase == "curing":
            return "curing"
        if p.phase == "mature":
            return "mature"
        return p.phase

    @staticmethod
    def _get_temperature_feels(t: float) -> str:
        """Feels-like description for a temperature."""
        if t <= 10:
            return "Cold"
        if t <= 30:
            return "Ambient"
        if t <= 40:
            return "Warm"
        if t <= 50:
            return "Hot"
        if t <= 65:
            return "Very Hot"
        return "Dangerously Hot"

    def _log_observation(self, tool_used: str, observations: dict) -> None:
        """Append an entry to the observation log."""
        p = self.config.pile
        entry = ObservationLogEntry(
            entry_id=p.next_log_entry_id,
            day=p.days_elapsed,
            tool_used=tool_used,
            observations=observations,
        )
        self.config.pile.next_log_entry_id += 1
        self.config.observation_log.append(entry)

    def _compute_activity(self) -> float:
        """Compute microbial activity factor (0–1) from pile conditions.

        This is the core hidden driver of all decomposition dynamics.
        """
        p = self.config.pile
        cn = self._get_cn_ratio()
        moisture = self._get_moisture_pct()

        # C:N factor — optimal 25–35
        if cn < 10:
            cn_factor = max(0.05, cn / 10.0 * 0.4)
        elif cn <= 25:
            cn_factor = 0.4 + 0.6 * (cn - 10.0) / 15.0
        elif cn <= 35:
            cn_factor = 1.0
        elif cn <= 60:
            cn_factor = 1.0 - 0.6 * (cn - 35.0) / 25.0
        else:
            cn_factor = max(0.05, 0.4 - 0.35 * (cn - 60.0) / 340.0)

        # Moisture factor — optimal 40–65%
        if moisture < 15:
            moisture_factor = max(0.02, moisture / 15.0 * 0.2)
        elif moisture < 40:
            moisture_factor = 0.2 + 0.8 * (moisture - 15.0) / 25.0
        elif moisture <= 65:
            moisture_factor = 1.0
        elif moisture <= 75:
            moisture_factor = 1.0 - 0.5 * (moisture - 65.0) / 10.0
        else:
            moisture_factor = max(0.05, 0.5 - 0.45 * (moisture - 75.0) / 25.0)

        # Oxygen factor
        oxy = p.oxygen_level
        if oxy < 3:
            oxygen_factor = 0.05
        elif oxy < 10:
            oxygen_factor = 0.2 + 0.8 * (oxy - 3.0) / 7.0
        else:
            oxygen_factor = 1.0

        # Fuel factor — how much easily-degradable carbon remains
        if p.initial_carbon_mass_kg > 0:
            remaining = p.carbon_mass_kg / p.initial_carbon_mass_kg
            fuel_factor = min(1.0, max(0.05, remaining * 2.0))
        else:
            fuel_factor = 0.0

        return cn_factor * moisture_factor * oxygen_factor * fuel_factor

    def _simulate_one_day(self) -> None:
        """Advance the pile by one simulated day (hidden mechanics)."""
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return  # nothing to simulate

        p.days_since_turn += 1
        p.days_elapsed += 1

        # --- Temperature dynamics ---
        activity = self._compute_activity()

        if p.phase in ("thermophilic",):
            heat_gen = activity * self.THERMOPHILIC_HEAT_GEN
        elif p.phase in ("mesophilic", "inactive"):
            heat_gen = activity * self.MESOPHILIC_HEAT_GEN
        else:
            heat_gen = 0.0

        heat_loss = (p.temperature_c - 20.0) * self.HEAT_LOSS_COEFF
        temp_change = heat_gen - heat_loss
        p.temperature_c += temp_change
        p.temperature_c = max(0.0, min(80.0, p.temperature_c))

        # --- Carbon consumption (easily-degradable) ---
        if p.phase in ("mesophilic", "thermophilic") and activity > 0.05:
            consumption_rate = 0.008 * activity
            consumed = p.carbon_mass_kg * consumption_rate
            consumed = min(consumed, p.carbon_mass_kg * 0.5)
            p.carbon_mass_kg = max(0.0, p.carbon_mass_kg - consumed)
            mass_loss = consumed * 2.5
            mass_loss = min(mass_loss, p.total_mass_kg * 0.05)
            p.total_mass_kg = max(0.0, p.total_mass_kg - mass_loss)

        # --- Oxygen consumption ---
        if activity > 0.05:
            p.oxygen_level = max(0.0, p.oxygen_level - activity * 1.5)

        # --- Passive oxygen replenishment ---
        if p.oxygen_level < 21.0:
            p.oxygen_level = min(21.0, p.oxygen_level + 0.5)

        # --- Moisture evaporation ---
        if p.temperature_c > 30:
            moisture = self._get_moisture_pct()
            evap_frac = min(1.0, moisture * 0.02) / 100.0
            water_loss = p.water_mass_kg * evap_frac
            water_loss = min(water_loss, p.water_mass_kg * 0.05)
            p.water_mass_kg = max(0.0, p.water_mass_kg - water_loss)
            p.total_mass_kg = max(0.0, p.total_mass_kg - water_loss)

        # --- Heat accumulator ---
        if p.temperature_c > 20:
            p.heat_accumulator += (p.temperature_c - 20.0) * 24.0

        # --- Pathogen reduction at high temperature ---
        if p.temperature_c >= 55:
            p.days_above_55 += 1
            p.pathogen_level = max(0.0, p.pathogen_level - 12.0)

        # --- Organic acids dynamics ---
        if p.phase in ("mesophilic", "thermophilic"):
            p.organic_acids_level = min(100.0, p.organic_acids_level + 2.0 * activity)
        elif p.phase == "cooling":
            p.organic_acids_level = max(0.0, p.organic_acids_level - 2.0)
        elif p.phase in ("curing", "mature"):
            p.organic_acids_level = max(0.0, p.organic_acids_level - 4.0)
            if p.phase == "curing":
                p.days_in_curing += 1

        # --- Ammonia / nitrogen loss ---
        cn = self._get_cn_ratio()
        if cn < 20.0 and p.temperature_c > 40.0 and p.phase not in (
            "inactive", "curing", "mature"
        ):
            p.total_n_loss_pct = min(100.0, p.total_n_loss_pct + 0.4)
            p.ammonia_level = min(100.0, p.ammonia_level + 4.0)
            n_lost = p.nitrogen_mass_kg * 0.002
            p.nitrogen_mass_kg = max(0.0, p.nitrogen_mass_kg - n_lost)

        # Ammonia dissipation
        if p.ammonia_level > 0 and p.temperature_c < 35:
            p.ammonia_level = max(0.0, p.ammonia_level - 1.5)

        # --- pH dynamics ---
        if p.phase == "thermophilic" and p.ammonia_level > 20:
            p.ph = min(9.0, p.ph + 0.05)
        elif p.phase in ("curing", "mature"):
            p.ph += (7.2 - p.ph) * 0.05
        elif p.organic_acids_level > 40:
            p.ph = max(4.5, p.ph - 0.05)

        # --- Microbial populations ---
        if p.phase == "mesophilic":
            p.mesophilic_bacteria_pct = min(100.0, p.mesophilic_bacteria_pct + 3.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 1.0)
            p.fungi_pct = min(30.0, p.fungi_pct + 0.5)
        elif p.phase == "thermophilic":
            p.mesophilic_bacteria_pct = max(0.0, p.mesophilic_bacteria_pct - 2.0)
            p.thermophilic_bacteria_pct = min(100.0, p.thermophilic_bacteria_pct + 4.0)
            p.fungi_pct = max(0.0, p.fungi_pct - 1.0)
        elif p.phase in ("cooling", "curing"):
            p.mesophilic_bacteria_pct = min(60.0, p.mesophilic_bacteria_pct + 1.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 2.0)
            p.fungi_pct = min(60.0, p.fungi_pct + 2.0)

        # --- Volume reduction (clamped to never go negative) ---
        if p.initial_carbon_mass_kg > 0:
            consumed_frac = max(
                0.0, 1.0 - (p.carbon_mass_kg / p.initial_carbon_mass_kg)
            )
            p.volume_reduction_pct = min(75.0, consumed_frac * 50.0)

        # --- Phase transitions ---
        self._check_phase_transition()

    def _check_phase_transition(self) -> None:
        """Check and apply phase transitions based on hidden thresholds."""
        p = self.config.pile
        phase = p.phase

        if phase == "inactive" and p.total_mass_kg > 0:
            if p.heat_accumulator >= 100 and p.temperature_c > 20:
                p.phase = "mesophilic"

        elif phase == "mesophilic":
            if p.temperature_c > 40:
                p.phase = "thermophilic"

        elif phase == "thermophilic":
            fuel_depleted = False
            if p.initial_carbon_mass_kg > 0:
                frac_remaining = p.carbon_mass_kg / p.initial_carbon_mass_kg
                if frac_remaining < 0.15 and p.heat_accumulator >= 3000:
                    fuel_depleted = True
            if p.heat_accumulator >= 5000:
                fuel_depleted = True

            if fuel_depleted and p.temperature_c < 45:
                p.phase = "cooling"
                p.days_stable_below_30 = 0

        elif phase == "cooling":
            if p.temperature_c < 30:
                p.days_stable_below_30 += 1
            else:
                p.days_stable_below_30 = 0

            if p.days_stable_below_30 >= 3:
                p.phase = "curing"
                p.days_in_curing = 0

        elif phase == "curing":
            if p.organic_acids_level < 15.0 and p.days_in_curing >= 20:
                p.phase = "mature"

    def _advance_days(self, days: int) -> None:
        """Advance the simulation by a number of days."""
        for _ in range(days):
            self._simulate_one_day()

    # ── Agent Tools ─────────────────────────────────────────────────────

    @tool
    def add_feedstock(self, feedstock_name: str, amount_kg: float) -> str:
        """Add a feedstock to the composting pile.

        If the pile is empty this initialises state.  Adds carbon, nitrogen
        and moisture from the feedstock.  Recomputes the C:N ratio and
        moisture content (hidden).  Advances time by one day.

        If the pile has already reached curing or mature phase, adding new
        material resets the phase to inactive — fresh feedstock restarts
        the decomposition process.

        Args:
            feedstock_name: One of the known feedstock names.
            amount_kg: Mass in kg to add (must be between 0.5 and 50).

        Returns:
            A confirmation message with qualitative description.
        """
        if feedstock_name not in FEEDSTOCK_CATALOG:
            return "Unknown feedstock."

        if amount_kg < 0.5 or amount_kg > 50:
            return "Amount must be between 0.5 and 50 kg."

        fs = FEEDSTOCK_CATALOG[feedstock_name]
        p = self.config.pile

        was_empty = p.total_mass_kg <= 0
        reset_phase = p.phase in ("curing", "mature")

        water_added = amount_kg * (fs["moisture_pct"] / 100.0)
        dry_mass_added = amount_kg - water_added
        carbon_added = dry_mass_added * (fs["carbon_pct"] / 100.0)
        nitrogen_added = dry_mass_added * (fs["nitrogen_pct"] / 100.0)

        p.total_mass_kg += amount_kg
        p.water_mass_kg += water_added
        p.carbon_mass_kg += carbon_added
        p.nitrogen_mass_kg += nitrogen_added

        if was_empty or reset_phase:
            # Fresh start: set baseline to the current (new) carbon load
            p.initial_carbon_mass_kg = p.carbon_mass_kg
            p.heat_accumulator = 0.0
        else:
            # Mid-cycle addition: update the baseline so the fuel factor
            # and volume tracking use the new peak carbon load.
            p.initial_carbon_mass_kg = max(
                p.initial_carbon_mass_kg, p.carbon_mass_kg
            )

        if reset_phase:
            p.phase = "inactive"
            p.days_above_55 = 0
            p.days_in_curing = 0
            p.days_stable_below_30 = 0
            p.volume_reduction_pct = 0.0

        self._advance_days(1)

        # Build qualitative response
        cn = self._get_cn_ratio()
        if cn < 20:
            mix_desc = (
                "The pile is heavily nitrogen-rich (greens). "
                "Consider adding browns for balance."
            )
        elif cn > 40:
            mix_desc = (
                "The pile is heavily carbon-rich (browns). "
                "Consider adding greens for balance."
            )
        else:
            mix_desc = "The pile now has a good mix of green and brown materials."

        return (
            f"Added {amount_kg} kg of {fs['description']} "
            f"({fs['category']}, C:N {fs['cn_ratio']:.0f}:1). "
            f"Pile mass: {p.total_mass_kg:.1f} kg. "
            f"{mix_desc}"
        )

    @tool
    def turn_pile(self) -> str:
        """Turn the composting pile to aerate it.

        Resets days_since_turn.  Consumes one unit from the hidden turn
        budget (max 30).  Adds oxygen, reduces moisture, and affects
        temperature depending on current phase.  Advances time by one day.

        Returns:
            A flavour-text description of what happened, plus days since
            last turn and remaining energy.
        """
        p = self.config.pile
        if p.turn_budget_remaining <= 0:
            return (
                "You have no more energy for turning. "
                "The pile must be managed passively from here."
            )

        if p.total_mass_kg <= 0:
            return "There is nothing to turn — the pile is empty."

        p.turn_budget_remaining -= 1
        p.total_turns += 1
        p.days_since_turn = 0

        # Oxygen boost
        p.oxygen_level = min(21.0, p.oxygen_level + 8.0)

        # Immediate temperature effects
        temp = p.temperature_c
        phase = p.phase
        can_reheat = phase in ("inactive", "mesophilic", "thermophilic")
        is_exhausted = phase in ("cooling", "curing", "mature")

        if temp > 65:
            cooling = 6.0 + (temp - 65.0) * 0.3
            p.temperature_c = max(20.0, temp - cooling)
            temp_desc = (
                "Steam billows as you turn the pile. The core temperature drops "
                "sharply — the pile was overheating."
            )
        elif temp >= 40 and can_reheat and not is_exhausted:
            cooling = 3.0 + (temp - 40.0) * 0.1
            p.temperature_c = max(30.0, temp - cooling)
            temp_desc = (
                "Heat radiates from the turning fork. The center is hot and steamy, "
                "but the pile has been aerated well."
            )
        elif temp < 40 and can_reheat and not is_exhausted:
            warming = 2.0 + (p.temperature_c - 20.0) * 0.15
            p.temperature_c = min(45.0, temp + warming)
            temp_desc = (
                "Turning stirs life into the pile. You notice warm air rising "
                "from the fresh surface."
            )
        else:
            p.temperature_c = max(15.0, temp - 2.0)
            temp_desc = (
                "Turning reveals dry pockets. The pile no longer heats up."
            )

        # Moisture reduction from turning
        moisture = self._get_moisture_pct()
        if moisture > 10:
            evap_pct = 1.0 + (moisture / 100.0) * 2.0
            water_loss = p.water_mass_kg * (evap_pct / 100.0)
            water_loss = min(water_loss, p.water_mass_kg * 0.05)
            p.water_mass_kg = max(0.0, p.water_mass_kg - water_loss)
            p.total_mass_kg = max(0.0, p.total_mass_kg - water_loss)

        self._advance_days(1)

        return (
            f"{temp_desc} "
            f"Days since last turn: {p.days_since_turn}. "
            f"Energy remaining: {p.turn_budget_remaining}."
        )

    @tool
    def water_pile(self, amount_liters: float) -> str:
        """Add water to the composting pile.

        Each liter adds 1 kg of moisture mass.  If moisture exceeds 65%
        a saturation warning is given; above 75% some water drains as
        leachate.  Advances time by one day.

        Args:
            amount_liters: Water in liters to add (0.5 to 20).

        Returns:
            A qualitative assessment of pile moisture.
        """
        if amount_liters < 0.5 or amount_liters > 20:
            return "Amount must be between 0.5 and 20 liters."

        p = self.config.pile
        if p.total_mass_kg <= 0:
            return "The pile is empty — water just runs off."

        p.water_mass_kg += amount_liters
        p.total_mass_kg += amount_liters

        moisture = self._get_moisture_pct()

        if moisture > 75:
            excess = moisture - 75.0
            drain_frac = excess / 100.0
            drain_water = p.water_mass_kg * drain_frac * 0.3
            drain_water = min(drain_water, p.water_mass_kg * 0.2)
            p.water_mass_kg = max(0.0, p.water_mass_kg - drain_water)
            p.total_mass_kg = max(0.0, p.total_mass_kg - drain_water)
            moisture = self._get_moisture_pct()

        self._advance_days(1)

        if moisture > 70:
            return (
                "Water pools on the surface — the pile is saturated. "
                "Some liquid drains out as leachate."
            )
        if moisture > 65:
            return "The pile feels very wet. Water seeps when squeezed."
        if moisture >= 54:
            return "The pile now feels damp but not soggy."
        if moisture >= 40:
            return "The pile is moderately moist."
        return "The pile still feels dry. More water would help."

    @tool
    def measure_temperature(self) -> dict:
        """Probe the core temperature of the pile.

        Does NOT advance time.  Returns exact temperature and a phase
        category label.

        Returns:
            Dict with temperature_c, phase_label, feels, and a note
            that the measurement was logged.
        """
        p = self.config.pile
        temp = p.temperature_c

        if p.total_mass_kg <= 0:
            phase_label = "inactive"
            feels = "Ambient"
        else:
            phase_label = self._get_phase_label()
            feels = self._get_temperature_feels(temp)

        result = {
            "temperature_c": round(temp, 1),
            "phase_label": phase_label,
            "feels": feels,
        }

        self._log_observation("measure_temperature", dict(result))
        result["observation_logged"] = True
        return result

    @tool
    def inspect_pile(self) -> dict:
        """Return qualitative observations about the pile.

        Does NOT advance time.  Returns appearance, smell, squeeze test
        result, volume description, visible organisms, and the current
        phase label.  Never returns exact numeric state.

        Returns:
            Dict with qualitative observation fields.
        """
        p = self.config.pile
        if p.total_mass_kg <= 0:
            result = {
                "appearance": "empty — no material in the pile",
                "smell": "no strong odor",
                "squeeze_test": "dry and dusty — no drops",
                "volume": "empty",
                "visible_organisms": "none visible",
                "phase": "inactive",
            }
            self._log_observation("inspect_pile", dict(result))
            return result

        moisture = self._get_moisture_pct()
        result = {
            "appearance": self._get_appearance(),
            "smell": self._get_smell(),
            "squeeze_test": self._get_squeeze_result(moisture),
            "volume": self._get_volume_description(),
            "visible_organisms": self._get_visible_organisms(),
            "phase": self._get_phase_label(),
        }
        self._log_observation("inspect_pile", dict(result))
        return result

    @tool
    def take_sample(self) -> str:
        """Take a physical sample for later laboratory analysis.

        Limited to 3 samples per session.  Advances time by one day.

        Returns:
            A sample ID string (e.g. 'sample-001').
        """
        p = self.config.pile
        if p.samples_taken >= 3:
            return "No sample containers remaining."

        if p.total_mass_kg <= 0:
            return "Nothing to sample — the pile is empty."

        sample_id = f"sample-{p.next_sample_id:03d}"
        p.next_sample_id += 1
        p.samples_taken += 1

        record = SampleRecord(
            sample_id=sample_id,
            day_taken=p.days_elapsed,
            consumed=False,
        )
        self.config.samples[sample_id] = record

        self._advance_days(1)

        return sample_id

    @tool
    def analyze_sample(self, sample_id: str, analysis_type: str) -> dict:
        """Analyze a previously taken sample.

        Consumes the sample (one use).  Returns exact numeric data for
        the selected analysis type.  This is the ONLY way to get precise
        numbers.

        Args:
            sample_id: Sample ID from take_sample().
            analysis_type: One of 'cn_ratio', 'moisture', 'ph', 'npk',
                'maturity_panel'.

        Returns:
            Dict with the requested analysis data.
        """
        valid_types = {"cn_ratio", "moisture", "ph", "npk", "maturity_panel"}
        if analysis_type not in valid_types:
            return {"error": "Unknown analysis type."}

        if sample_id not in self.config.samples:
            return {"error": "Sample not found or already analyzed."}

        sample = self.config.samples[sample_id]
        if sample.consumed:
            return {"error": "Sample not found or already analyzed."}

        sample.consumed = True

        p = self.config.pile
        cn = self._get_cn_ratio()
        moisture = self._get_moisture_pct()

        total_dry = p.total_mass_kg - p.water_mass_kg
        if total_dry > 0:
            n_pct = (p.nitrogen_mass_kg / total_dry) * 100.0
            p2o5_pct = max(0.1, n_pct * 0.5)
            k2o_pct = max(0.2, n_pct * 0.8)
        else:
            n_pct = 0.0
            p2o5_pct = 0.0
            k2o_pct = 0.0

        # Germination index
        gi = max(0.0, min(100.0, 100.0 - p.organic_acids_level * 1.2))
        if p.phase == "curing":
            gi = min(100.0, gi + p.days_in_curing * 1.0)
        elif p.phase == "mature":
            gi = min(100.0, gi + 20.0)

        result_data = {}
        if analysis_type == "cn_ratio":
            result_data = {"cn_ratio": round(cn, 1)}
        elif analysis_type == "moisture":
            result_data = {"moisture_pct": round(moisture, 1)}
        elif analysis_type == "ph":
            result_data = {"ph": round(p.ph, 1)}
        elif analysis_type == "npk":
            result_data = {
                "n_pct": round(n_pct, 2),
                "p2o5_pct": round(p2o5_pct, 2),
                "k2o_pct": round(k2o_pct, 2),
            }
        elif analysis_type == "maturity_panel":
            result_data = {
                "cn_ratio": round(cn, 1),
                "moisture_pct": round(moisture, 1),
                "ph": round(p.ph, 1),
                "germination_index": round(gi, 1),
            }

        self._log_observation(
            "analyze_sample",
            {
                "sample_id": sample_id,
                "analysis_type": analysis_type,
                "data": dict(result_data),
            },
        )
        result_data["observation_logged"] = True
        return result_data

    @tool
    def seed_germination_test(self) -> dict:
        """Perform a seed germination test on the compost.

        Plants 20 seeds, waits 10 simulated days.  Can only be used once
        per session unless the pile is reset.  Returns germination count,
        root length comparison, and germination index.

        Returns:
            Dict with germination test results.
        """
        p = self.config.pile
        if p.germination_test_used:
            return {
                "error": "A germination test has already been conducted this session."
            }

        if p.total_mass_kg <= 0:
            return {"error": "The pile is empty — nothing to test."}

        if p.phase in ("inactive", "mesophilic", "thermophilic") and p.temperature_c > 50:
            return {
                "error": "The pile is too hot for seeds — they would be cooked."
            }

        p.germination_test_used = True
        self._advance_days(10)

        moisture = self._get_moisture_pct()
        cn = self._get_cn_ratio()
        organic_acids = p.organic_acids_level

        gi = max(0.0, min(100.0, 100.0 - organic_acids * 1.2))
        if p.phase == "curing":
            gi = min(100.0, gi + p.days_in_curing * 1.0)
        elif p.phase == "mature":
            gi = min(100.0, gi + 25.0)
        elif p.phase in ("cooling",):
            gi = min(100.0, gi + 5.0)

        if moisture < 30 or moisture > 75:
            gi *= 0.7
        elif moisture < 40 or moisture > 65:
            gi *= 0.9

        if cn > 25 or cn < 8:
            gi *= 0.8

        gi = max(0.0, min(100.0, gi))

        seeds = int(round(20.0 * gi / 100.0))
        seeds = max(0, min(20, seeds))
        control = 20
        avg_root_pct = max(0.0, min(100.0, gi * 0.9 + 10.0))

        if gi >= 80:
            assessment = (
                "Excellent germination! The compost is mature and safe "
                "for all plants. Rich dark colour and earthy smell."
            )
        elif gi >= 65:
            assessment = (
                "The compost is approaching maturity but may still have "
                "mild phytotoxic effects. Allow more curing time."
            )
        elif gi >= 50:
            assessment = (
                "Moderate germination. The compost still contains some "
                "organic acids that inhibit root growth. More curing is "
                "recommended."
            )
        else:
            assessment = (
                "Poor germination — the compost is still phytotoxic. "
                "Allow more curing time for organic acids to break down."
            )

        result = {
            "seeds_germinated": seeds,
            "control_germination": control,
            "avg_root_length_pct_of_control": round(avg_root_pct, 1),
            "germination_index": round(gi, 1),
            "assessment": assessment,
        }

        self._log_observation("seed_germination_test", dict(result))
        return result

    @tool
    def finalize_compost(self) -> dict:
        """Declare the compost finished and receive a quality assessment.

        Performs a final evaluation based on C:N ratio, phase, pathogen
        kill history, nitrogen retention, and germination data.

        Returns:
            Dict with grade, final metrics, and assessment text.
        """
        p = self.config.pile
        if p.total_mass_kg <= 0:
            return {"error": "Nothing to finalize."}

        if p.phase in ("mesophilic", "thermophilic"):
            return {
                "error": "The pile is still actively decomposing. "
                "Finalizing now would produce immature compost."
            }

        cn = self._get_cn_ratio()
        moisture = self._get_moisture_pct()

        total_dry = p.total_mass_kg - p.water_mass_kg
        if total_dry > 0:
            n_pct = (p.nitrogen_mass_kg / total_dry) * 100.0
            p2o5_pct = max(0.1, n_pct * 0.5)
            k2o_pct = max(0.2, n_pct * 0.8)
        else:
            n_pct = 0.0
            p2o5_pct = 0.0
            k2o_pct = 0.0

        pathogen_kill = p.days_above_55 >= 3
        curing_days = p.days_in_curing
        if p.phase == "mature":
            curing_days = max(20, curing_days)

        gi = max(0.0, min(100.0, 100.0 - p.organic_acids_level * 1.2))
        if p.phase == "curing":
            gi = min(100.0, gi + p.days_in_curing * 1.0)
        elif p.phase == "mature":
            gi = min(100.0, gi + 25.0)

        # Grading
        score = 0

        if 10 <= cn <= 15:
            score += 3
        elif 10 <= cn <= 20:
            score += 2
        elif 15 <= cn <= 25:
            score += 1

        if p.phase == "mature":
            score += 3
        elif p.phase == "curing":
            score += 2

        if pathogen_kill:
            score += 2
        elif p.days_above_55 >= 1:
            score += 1

        if gi >= 80:
            score += 2
        elif gi >= 65:
            score += 1

        n_loss = p.total_n_loss_pct
        if n_loss < 20:
            score += 2
        elif n_loss <= 30:
            score += 1
        elif n_loss <= 40:
            score += 0
        else:
            score -= 1

        if curing_days >= 28:
            score += 2
        elif curing_days >= 14:
            score += 1
        elif curing_days >= 7:
            score += 0

        if score >= 10:
            grade = "Excellent"
            assessment = (
                "Mature, stable compost suitable for all garden uses. "
                "Rich dark colour, earthy smell, excellent structure."
            )
        elif score >= 7:
            grade = "Good"
            assessment = (
                "Good quality compost suitable for most garden uses. "
                "May still benefit from a little more curing time."
            )
        elif score >= 4:
            grade = "Fair"
            assessment = (
                "The compost is usable but not fully mature. "
                "Best used as a soil amendment rather than seed starting."
            )
        else:
            grade = "Poor"
            assessment = (
                "Immature compost. Not recommended for direct plant use "
                "without further curing."
            )

        phytotoxin_free = p.organic_acids_level < 15.0

        result = {
            "grade": grade,
            "cn_ratio_final": round(cn, 1),
            "moisture_final_pct": round(moisture, 1),
            "n_pct": round(n_pct, 2),
            "p2o5_pct": round(p2o5_pct, 2),
            "k2o_pct": round(k2o_pct, 2),
            "pathogen_elimination": pathogen_kill,
            "germination_index": round(gi, 1),
            "phytotoxin_free": phytotoxin_free,
            "total_nitrogen_loss_pct": round(n_loss, 1),
            "curing_days": curing_days,
            "assessment": assessment,
        }

        self._log_observation("finalize_compost", dict(result))
        return result

    @tool
    def view_pile_history(self) -> dict:
        """Return the full observation log and summary statistics.

        Returns:
            Dict with log entries, total days elapsed, and total turns.
        """
        p = self.config.pile
        entries = []
        for entry in self.config.observation_log:
            entries.append({
                "entry_id": entry.entry_id,
                "day": entry.day,
                "tool_used": entry.tool_used,
                "observations": dict(entry.observations),
            })
        return {
            "log": entries,
            "days_elapsed": p.days_elapsed,
            "total_turns": p.total_turns,
        }

    @tool
    def reset_session(self) -> str:
        """Reset all state to defaults.

        Clears the observation log and restores the turn budget and
        sample count.

        Returns:
            Confirmation message.
        """
        self.config = CompostScenario()
        return (
            "Session reset. The pile is empty. Build it with add_feedstock() "
            "to begin composting."
        )


TOOL_CLASS = CompostPile
