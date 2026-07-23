from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ============================================================
# Database Schema
# ============================================================

class Feedstock(BaseModel):
    """Reference data for a compostable material."""
    name: str = Field(..., description="Identifier name")
    category: str = Field(..., description="'green' or 'brown'")
    cn_ratio: float = Field(..., ge=0, description="Fixed C:N ratio")
    moisture_pct: float = Field(..., ge=0, le=100, description="Moisture content as-added (%)")
    carbon_pct: float = Field(..., ge=0, le=100, description="Carbon content (% of dry mass)")
    nitrogen_pct: float = Field(..., ge=0, le=100, description="Nitrogen content (% of dry mass)")
    p2o5_pct: float = Field(default=0.1, ge=0, le=100, description="P₂O₅ content (% of dry mass)")
    k2o_pct: float = Field(default=0.1, ge=0, le=100, description="K₂O content (% of dry mass)")
    description: str = Field(..., description="Flavour text")


class ObservationLogEntry(BaseModel):
    """A single entry in the observation log."""
    entry_id: int = Field(..., ge=0, description="Auto-incrementing identifier")
    day: int = Field(..., ge=0, description="Days elapsed when recorded")
    tool_used: str = Field(..., description="Tool that produced this entry")
    observations: Dict[str, Union[str, float, int, bool]] = Field(
        default={}, description="Key-value pairs of observations"
    )


class Pile(BaseModel):
    """The central composting pile entity."""
    pile_id: str = Field(default="pile-001", description="Immutable identifier")
    total_mass_kg: float = Field(default=0.0, ge=0, description="Total wet mass of all material")
    dry_mass_kg: float = Field(default=0.0, ge=0, description="Dry mass (non-water)")
    water_mass_kg: float = Field(default=0.0, ge=0, description="Water mass")
    carbon_mass_kg: float = Field(default=0.0, ge=0, description="Total elemental carbon mass")
    nitrogen_mass_kg: float = Field(default=0.0, ge=0, description="Total elemental nitrogen mass")
    p2o5_mass_kg: float = Field(default=0.0, ge=0, description="Total P₂O₅ mass")
    k2o_mass_kg: float = Field(default=0.0, ge=0, description="Total K₂O mass")
    cn_ratio: Optional[float] = Field(default=None, description="Computed C:N ratio (hidden)")
    moisture_pct: float = Field(default=0.0, ge=0, le=100, description="Percentage water by wet mass (hidden)")
    temperature_c: float = Field(default=20.0, ge=0, le=80, description="Core temperature in °C")
    oxygen_level: float = Field(default=21.0, ge=0, le=21.0, description="% oxygen in pore spaces (hidden)")
    phase: str = Field(
        default="inactive",
        description="Phase: inactive/mesophilic/thermophilic/cooling/curing/mature"
    )
    days_elapsed: int = Field(default=0, ge=0, description="Simulated days since first feedstock added")
    days_since_turn: int = Field(default=0, ge=0, description="Days since last turning")
    total_turns: int = Field(default=0, ge=0, description="Lifetime count of turns")
    mesophilic_bacteria_pct: float = Field(default=0.0, ge=0, le=100, description="Hidden: mesophilic microbe share")
    thermophilic_bacteria_pct: float = Field(default=0.0, ge=0, le=100, description="Hidden: thermophilic microbe share")
    fungi_pct: float = Field(default=0.0, ge=0, le=100, description="Hidden: fungi share")
    ammonia_level: float = Field(default=0.0, ge=0, le=100, description="Hidden: excess nitrogen indicator")
    pathogen_level: float = Field(default=100.0, ge=0, le=100, description="Hidden: pathogen load")
    organic_acids_level: float = Field(default=0.0, ge=0, le=100, description="Hidden: phytotoxic organic acids")
    total_n_loss_pct: float = Field(default=0.0, ge=0, le=100, description="Hidden: cumulative nitrogen lost")
    volume_reduction_pct: float = Field(default=0.0, ge=0, le=75, description="Hidden: pile shrinkage relative to peak")


class CompostPileState(BaseModel):
    """Top-level state model holding the complete composting ecosystem state."""
    pile: Pile = Field(default_factory=Pile, description="The composting pile")
    feedstocks: Dict[str, Feedstock] = Field(
        default={
            "vegetable_scraps": Feedstock(
                name="vegetable_scraps", category="green", cn_ratio=17.0,
                moisture_pct=75.0, carbon_pct=42.0, nitrogen_pct=2.5,
                p2o5_pct=0.3, k2o_pct=0.8,
                description="Kitchen vegetable peelings, cores, trimmings."
            ),
            "grass_clippings": Feedstock(
                name="grass_clippings", category="green", cn_ratio=19.0,
                moisture_pct=80.0, carbon_pct=44.0, nitrogen_pct=2.3,
                p2o5_pct=0.4, k2o_pct=1.5,
                description="Fresh lawn clippings. High moisture, decomposes fast."
            ),
            "coffee_grounds": Feedstock(
                name="coffee_grounds", category="green", cn_ratio=20.0,
                moisture_pct=60.0, carbon_pct=50.0, nitrogen_pct=2.5,
                p2o5_pct=0.2, k2o_pct=0.3,
                description="Used coffee grounds. Dark, fine-textured."
            ),
            "fresh_manure": Feedstock(
                name="fresh_manure", category="green", cn_ratio=15.0,
                moisture_pct=70.0, carbon_pct=40.0, nitrogen_pct=2.7,
                p2o5_pct=0.3, k2o_pct=0.6,
                description="Well-aged horse/cow manure (not fresh pet waste)."
            ),
            "garden_weeds": Feedstock(
                name="garden_weeds", category="green", cn_ratio=30.0,
                moisture_pct=70.0, carbon_pct=45.0, nitrogen_pct=1.5,
                p2o5_pct=0.2, k2o_pct=0.5,
                description="Fresh pulled weeds without seeds."
            ),
            "seaweed": Feedstock(
                name="seaweed", category="green", cn_ratio=19.0,
                moisture_pct=80.0, carbon_pct=38.0, nitrogen_pct=2.0,
                p2o5_pct=0.3, k2o_pct=1.0,
                description="Rinsed seaweed, rich in trace minerals."
            ),
            "dry_leaves": Feedstock(
                name="dry_leaves", category="brown", cn_ratio=55.0,
                moisture_pct=20.0, carbon_pct=50.0, nitrogen_pct=0.9,
                p2o5_pct=0.1, k2o_pct=0.2,
                description="Autumn leaves, dry and crispy."
            ),
            "straw": Feedstock(
                name="straw", category="brown", cn_ratio=75.0,
                moisture_pct=15.0, carbon_pct=48.0, nitrogen_pct=0.6,
                p2o5_pct=0.05, k2o_pct=0.5,
                description="Wheat or oat straw, golden and hollow-stemmed."
            ),
            "wood_chips": Feedstock(
                name="wood_chips", category="brown", cn_ratio=400.0,
                moisture_pct=20.0, carbon_pct=50.0, nitrogen_pct=0.1,
                p2o5_pct=0.01, k2o_pct=0.05,
                description="Untreated hardwood chips, slow to decompose."
            ),
            "sawdust": Feedstock(
                name="sawdust", category="brown", cn_ratio=325.0,
                moisture_pct=15.0, carbon_pct=48.0, nitrogen_pct=0.15,
                p2o5_pct=0.01, k2o_pct=0.05,
                description="Fine wood dust from untreated lumber."
            ),
            "shredded_paper": Feedstock(
                name="shredded_paper", category="brown", cn_ratio=170.0,
                moisture_pct=8.0, carbon_pct=45.0, nitrogen_pct=0.3,
                p2o5_pct=0.02, k2o_pct=0.02,
                description="Non-glossy, non-colored paper, shredded."
            ),
            "pine_needles": Feedstock(
                name="pine_needles", category="brown", cn_ratio=80.0,
                moisture_pct=25.0, carbon_pct=50.0, nitrogen_pct=0.6,
                p2o5_pct=0.05, k2o_pct=0.1,
                description="Pine or spruce needles, acidic."
            ),
        },
        description="Reference catalog of compostable feedstocks"
    )
    observation_log: List[ObservationLogEntry] = Field(default=[], description="Append-only log of measurements")
    entry_counter: int = Field(default=0, ge=0, description="Auto-increment counter for log entries")
    heat_hours_accumulated: float = Field(default=0.0, ge=0, description="Hidden: cumulative heat-hours above 20°C")
    days_in_current_phase: int = Field(default=0, ge=0, description="Hidden: days spent in current phase")
    cumulative_days_above_55c: int = Field(default=0, ge=0, description="Hidden: total days at ≥55°C")
    days_in_curing: int = Field(default=0, ge=0, description="Hidden: days spent in curing phase")
    turn_budget_remaining: int = Field(default=30, ge=0, description="Hidden: turns remaining (max 30)")
    samples_taken: int = Field(default=0, ge=0, description="Hidden: number of samples taken")
    sample_counter: int = Field(default=0, ge=0, description="Hidden: counter for sample IDs")
    germination_test_used: bool = Field(default=False, description="Whether germination test has been used")
    initialized: bool = Field(default=False, description="Whether the pile has been started at least once")
    peak_total_mass_kg: float = Field(default=0.0, ge=0, description="Hidden: peak mass for volume calculation")
    active_samples: Dict[str, bool] = Field(default={}, description="Sample ID -> consumed flag")
    ph: float = Field(default=7.0, ge=0, le=14, description="Hidden: pH of the pile")
    feedstock_added_names: List[str] = Field(default=[], description="Ordered list of feedstock names added")
    easily_degradable_carbon_remaining: float = Field(default=0.0, ge=0, description="Hidden: remaining degradable carbon")


DATABASE_SCHEMA = [Feedstock, ObservationLogEntry, Pile, CompostPileState]


# ============================================================
# Environment Class
# ============================================================

class CompostPile:
    """Manage a composting pile over simulated time.

    Add feedstocks, turn, water, inspect, sample, and analyze to produce
    mature compost. Hidden internal state (C:N ratio, moisture, oxygen,
    microbial populations, phase) evolves through gated phases; turn and
    sample budgets are limited.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CompostPileState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _recompute_cn_ratio(self) -> None:
        """Recompute the C:N ratio from carbon and nitrogen masses."""
        p = self.config.pile
        if p.nitrogen_mass_kg > 0:
            p.cn_ratio = p.carbon_mass_kg / p.nitrogen_mass_kg
        else:
            p.cn_ratio = None

    def _recompute_moisture_pct(self) -> None:
        """Recompute moisture percentage from water and total mass."""
        p = self.config.pile
        if p.total_mass_kg > 0:
            p.moisture_pct = (p.water_mass_kg / p.total_mass_kg) * 100.0
        else:
            p.moisture_pct = 0.0

    def _recompute_volume_reduction(self) -> None:
        """Recompute volume reduction relative to peak mass."""
        p = self.config.pile
        if self.config.peak_total_mass_kg > 0:
            ratio = p.total_mass_kg / self.config.peak_total_mass_kg
            p.volume_reduction_pct = min(75.0, max(0.0, (1.0 - ratio) * 100.0))
        else:
            p.volume_reduction_pct = 0.0

    def _update_peak_mass(self) -> None:
        """Track peak mass for volume reduction calculations."""
        if self.config.pile.total_mass_kg > self.config.peak_total_mass_kg:
            self.config.peak_total_mass_kg = self.config.pile.total_mass_kg

    def _conditions_good(self) -> bool:
        """Check if pile conditions are favourable for microbial activity.

        Good means: C:N between 20-40, moisture 30-70%, oxygen > 5%.
        """
        p = self.config.pile
        good_cn = p.cn_ratio is not None and 20.0 <= p.cn_ratio <= 40.0
        good_moisture = 30.0 <= p.moisture_pct <= 70.0
        good_oxygen = p.oxygen_level > 5.0
        return good_cn and good_moisture and good_oxygen

    def _get_temperature_phase_label(self) -> str:
        """Get a human-readable label for the current temperature range."""
        t = self.config.pile.temperature_c
        if t <= 10:
            return "cold (0-10°C)"
        elif t <= 30:
            return "ambient (10-30°C)"
        elif t <= 40:
            return "mesophilic (30-40°C)"
        elif t <= 50:
            return "thermophilic (low) (40-50°C)"
        elif t <= 65:
            return "thermophilic (optimal) (50-65°C)"
        else:
            return "overheating (danger) (>65°C)"

    def _get_squeeze_result(self) -> str:
        """Map moisture percentage to squeeze-test qualitative result."""
        m = self.config.pile.moisture_pct
        if m < 40:
            return "dry and dusty — no drops"
        elif m < 54:
            return "damp but no drops"
        elif m < 65:
            return "moist — one or two drops"
        elif m <= 70:
            return "wet — many drops"
        else:
            return "soggy — streams of water"

    def _get_appearance(self) -> str:
        """Get qualitative appearance based on phase and breakdown."""
        p = self.config.pile
        if not self.config.initialized or p.total_mass_kg <= 0:
            return "pile is empty — no material added yet"
        if p.phase in ("curing", "mature"):
            return "dark brown, uniform, crumbly — looks like rich soil"
        if p.phase == "cooling":
            return "mostly dark and crumbly, few recognizable pieces"
        if p.phase == "thermophilic":
            return "beginning to break down, some pieces recognizable"
        # inactive / mesophilic
        if self.config.heat_hours_accumulated > 200:
            return "beginning to break down, some pieces recognizable"
        return "fresh ingredients visible, layered"

    def _get_smell(self) -> str:
        """Get qualitative smell based on ammonia, anaerobic conditions, etc."""
        p = self.config.pile
        if not self.config.initialized or p.total_mass_kg <= 0:
            return "no strong odor"
        if p.oxygen_level < 5.0:
            return "sour / rotten eggs"
        if p.ammonia_level > 50:
            return "strong ammonia"
        if p.ammonia_level > 20:
            return "slight ammonia"
        if p.phase in ("curing", "mature"):
            return "earthy, pleasant"
        return "earthy, pleasant"

    def _get_volume_description(self) -> str:
        """Get qualitative volume description."""
        v = self.config.pile.volume_reduction_pct
        if v < 10:
            return "full"
        elif v < 30:
            return "slightly reduced"
        elif v < 50:
            return "about half the original"
        else:
            return "significantly reduced"

    def _get_visible_organisms(self) -> str:
        """Get qualitative description of visible organisms."""
        p = self.config.pile
        if not self.config.initialized or p.total_mass_kg <= 0:
            return "none visible"
        if p.oxygen_level < 5.0:
            return "fly larvae present"
        if p.fungi_pct > 30:
            return "some white fungi patches"
        if p.phase in ("curing", "mature"):
            return "tiny bugs and worms present"
        return "none visible"

    def _log_observation(self, tool_name: str, observations: dict) -> None:
        """Append an entry to the observation log."""
        self.config.entry_counter += 1
        entry = ObservationLogEntry(
            entry_id=self.config.entry_counter,
            day=self.config.pile.days_elapsed,
            tool_used=tool_name,
            observations=observations,
        )
        self.config.observation_log.append(entry)

    def _advance_days(self, days: int) -> None:
        """Advance simulated time by the given number of days.

        Each day, update temperature, heat-hours, oxygen, microbes,
        phase progression, nitrogen loss, moisture, and organic acids.
        """
        for _ in range(days):
            self._advance_one_day()

    def _advance_one_day(self) -> None:
        """Advance one simulated day, updating all time-dependent state."""
        p = self.config.pile
        c = self.config

        # --- Temperature dynamics ---
        self._update_daily_temperature()

        # --- Heat-hours accumulation ---
        if p.temperature_c > 20.0:
            # degree-hours above 20°C × 24 hours/day
            c.heat_hours_accumulated += (p.temperature_c - 20.0) * 24.0

        # --- Track days above 55°C for pathogen kill ---
        if p.temperature_c >= 55.0:
            c.cumulative_days_above_55c += 1
            p.pathogen_level = max(0.0, p.pathogen_level - 12.0)

        # --- Oxygen dynamics ---
        if p.days_since_turn > 0:
            # Oxygen depletes by ~2% per day when not turned
            p.oxygen_level = max(0.0, p.oxygen_level - 2.0)
        else:
            # Freshly turned: oxygen replenishes slightly
            p.oxygen_level = min(21.0, p.oxygen_level + 3.0)

        # --- Nitrogen loss (C:N < 20 AND temp > 40°C) ---
        if p.cn_ratio is not None and p.cn_ratio < 20.0 and p.temperature_c > 40.0:
            loss_rate = 0.015 * (p.temperature_c / 40.0)  # 1.5% at 40°C, ~2.25% at 60°C
            n_lost = p.nitrogen_mass_kg * loss_rate
            p.nitrogen_mass_kg = max(0.0, p.nitrogen_mass_kg - n_lost)
            p.total_mass_kg = max(0.0, p.total_mass_kg - n_lost)
            p.water_mass_kg = max(0.0, p.water_mass_kg * (1.0 - loss_rate))
            p.dry_mass_kg = max(0.0, p.dry_mass_kg * (1.0 - loss_rate))
            # Track the loss as a fraction of original nitrogen
            # total_n_loss_pct accumulates additively
            fractional_loss = n_lost / max(0.001, p.nitrogen_mass_kg + n_lost)
            p.total_n_loss_pct = min(100.0, p.total_n_loss_pct + fractional_loss * 100.0)
            p.ammonia_level = min(100.0, p.ammonia_level + 5.0 * loss_rate * 100.0)
            self._recompute_cn_ratio()
            self._recompute_moisture_pct()

        # --- Moisture evaporation ---
        if p.temperature_c > 30.0:
            evap_rate = 0.5 * (p.temperature_c / 40.0)  # ~0.5% at 30°C, ~1% at 65°C
            evap_water = p.water_mass_kg * (evap_rate / 100.0)
            p.water_mass_kg = max(0.0, p.water_mass_kg - evap_water)
            p.total_mass_kg = max(0.0, p.total_mass_kg - evap_water)
            self._recompute_moisture_pct()

        # --- Organic acids dynamics ---
        if p.phase in ("cooling", "curing"):
            p.organic_acids_level = max(0.0, p.organic_acids_level - 3.0)
        elif p.phase in ("mesophilic", "thermophilic"):
            if self._conditions_good():
                p.organic_acids_level = min(100.0, p.organic_acids_level + 2.0)
        # In inactive phase, acids slowly decline
        elif p.phase == "inactive" and p.organic_acids_level > 0:
            p.organic_acids_level = max(0.0, p.organic_acids_level - 1.0)

        # --- pH dynamics ---
        self._update_ph()

        # --- Microbial dynamics ---
        self._update_microbes()

        # --- Easily-degradable carbon consumption ---
        if p.phase in ("mesophilic", "thermophilic") and self._conditions_good():
            # Consume ~2% of remaining degradable carbon per day
            c.easily_degradable_carbon_remaining *= 0.98

        # --- Increment days_since_turn ---
        p.days_since_turn += 1

        # --- Volume reduction ---
        self._recompute_volume_reduction()

        # --- Phase progression ---
        self._update_phase()

    def _update_daily_temperature(self) -> None:
        """Update temperature based on phase and conditions (daily change)."""
        p = self.config.pile
        c = self.config

        if not self.config.initialized or p.total_mass_kg <= 0:
            p.temperature_c = max(20.0, p.temperature_c - 1.0)
            return

        if p.phase in ("inactive",):
            if p.total_mass_kg > 0 and self._conditions_good() and c.heat_hours_accumulated < 100:
                p.temperature_c = min(35.0, p.temperature_c + 1.5)
            else:
                p.temperature_c = max(20.0, p.temperature_c - 1.0)

        elif p.phase == "mesophilic":
            if self._conditions_good():
                p.temperature_c = min(42.0, p.temperature_c + 2.5)
            else:
                p.temperature_c = max(20.0, p.temperature_c - 1.5)

        elif p.phase == "thermophilic":
            if self._conditions_good() and c.easily_degradable_carbon_remaining > 0:
                p.temperature_c = min(65.0, p.temperature_c + 1.5)
            else:
                p.temperature_c = max(20.0, p.temperature_c - 2.0)

        elif p.phase in ("cooling", "curing", "mature"):
            p.temperature_c = max(20.0, p.temperature_c - 1.5)

    def _update_ph(self) -> None:
        """Update pH based on phase and conditions."""
        p = self.config.pile
        if not self.config.initialized or p.total_mass_kg <= 0:
            self.config.ph = 7.0
            return

        # Early stages tend to be slightly acidic; mature compost is near neutral
        if p.phase in ("inactive", "mesophilic"):
            # Slightly acidic from organic acids
            target_ph = 6.5 - (p.organic_acids_level / 100.0) * 1.5
        elif p.phase == "thermophilic":
            # pH rises during thermophilic phase
            target_ph = 7.5 + (p.ammonia_level / 100.0) * 1.0
        elif p.phase == "cooling":
            target_ph = 7.5
        else:  # curing / mature
            target_ph = 7.2

        # Smooth movement toward target
        self.config.ph += (target_ph - self.config.ph) * 0.3

    def _update_microbes(self) -> None:
        """Update microbial population composition."""
        p = self.config.pile
        if not self.config.initialized or p.total_mass_kg <= 0:
            p.mesophilic_bacteria_pct = 0.0
            p.thermophilic_bacteria_pct = 0.0
            p.fungi_pct = 0.0
            return

        temp = p.temperature_c
        good = self._conditions_good()

        if temp < 40:
            # Mesophilic conditions
            p.mesophilic_bacteria_pct = min(80.0, p.mesophilic_bacteria_pct + 5.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 3.0)
            p.fungi_pct = min(40.0, p.fungi_pct + 2.0)
        elif 40 <= temp <= 65:
            # Thermophilic conditions
            p.mesophilic_bacteria_pct = max(0.0, p.mesophilic_bacteria_pct - 4.0)
            p.thermophilic_bacteria_pct = min(80.0, p.thermophilic_bacteria_pct + 5.0)
            p.fungi_pct = max(0.0, p.fungi_pct - 2.0)
        else:
            # Too hot
            p.mesophilic_bacteria_pct = max(0.0, p.mesophilic_bacteria_pct - 5.0)
            p.thermophilic_bacteria_pct = max(0.0, p.thermophilic_bacteria_pct - 5.0)
            p.fungi_pct = max(0.0, p.fungi_pct - 3.0)

        # Normalize so they sum to at most 100
        total = p.mesophilic_bacteria_pct + p.thermophilic_bacteria_pct + p.fungi_pct
        if total > 100.0:
            scale = 100.0 / total
            p.mesophilic_bacteria_pct *= scale
            p.thermophilic_bacteria_pct *= scale
            p.fungi_pct *= scale

    def _update_phase(self) -> None:
        """Update phase based on accumulated conditions.

        Phase progression:
          inactive -> mesophilic (heat-hours >= 100)
          mesophilic -> thermophilic (temp > 40°C sustained)
          thermophilic -> cooling (degradable carbon < 15% of original)
          cooling -> curing (temp < 30°C for 3+ days)
          curing -> mature (organic_acids < 15 AND days_in_curing >= 20)
        """
        p = self.config.pile
        c = self.config

        if not self.config.initialized or p.total_mass_kg <= 0:
            return

        if p.phase == "inactive":
            if c.heat_hours_accumulated >= 100.0:
                p.phase = "mesophilic"
                c.days_in_current_phase = 0

        elif p.phase == "mesophilic":
            c.days_in_current_phase += 1
            if p.temperature_c > 40.0 and c.days_in_current_phase >= 1:
                p.phase = "thermophilic"
                c.days_in_current_phase = 0

        elif p.phase == "thermophilic":
            c.days_in_current_phase += 1
            # Transition to cooling when heat-hours reach threshold
            # (~6 days at 55°C) indicating easily-degradable carbon is depleted
            if c.heat_hours_accumulated >= 5000.0:
                p.phase = "cooling"
                c.days_in_current_phase = 0

        elif p.phase == "cooling":
            c.days_in_current_phase += 1
            if p.temperature_c < 30.0 and c.days_in_current_phase >= 3:
                p.phase = "curing"
                c.days_in_current_phase = 0
                c.days_in_curing = 0

        elif p.phase == "curing":
            c.days_in_curing += 1
            if p.organic_acids_level < 15.0 and c.days_in_curing >= 20:
                p.phase = "mature"



    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def add_feedstock(self, feedstock_name: str, amount_kg: float) -> str:
        """Add a feedstock to the pile.

        On first call, initializes the pile. Updates carbon, nitrogen, moisture
        mass and recomputes hidden C:N ratio and moisture percentage. Advances
        days_elapsed by 1. If pile is in curing or mature phase, resets phase
        to inactive. Returns confirmation and qualitative statement.

        Args:
            feedstock_name: One of the 12 known feedstock names
                (e.g., vegetable_scraps, dry_leaves).
            amount_kg: Mass in kg to add. Must be between 0.5 and 50.

        Returns:
            A descriptive confirmation string.
        """
        # Validate feedstock name
        feedstocks = self.config.feedstocks
        if feedstock_name not in feedstocks:
            return "Unknown feedstock."

        # Validate amount
        if amount_kg < 0.5 or amount_kg > 50.0:
            return "Amount must be between 0.5 and 50 kg."

        feedstock = feedstocks[feedstock_name]
        p = self.config.pile

        # Store the feedstock addition for tracking
        self.config.feedstock_added_names.append(feedstock_name)

        # --- Phase reset if adding to curing/mature pile ---
        if p.phase in ("curing", "mature"):
            p.phase = "inactive"
            self.config.days_in_current_phase = 0
            self.config.heat_hours_accumulated *= 0.5  # partial discount

        # --- Compute added masses ---
        water_added = amount_kg * (feedstock.moisture_pct / 100.0)
        dry_mass_added = amount_kg - water_added
        carbon_added = dry_mass_added * (feedstock.carbon_pct / 100.0)
        nitrogen_added = dry_mass_added * (feedstock.nitrogen_pct / 100.0)
        p2o5_added = dry_mass_added * (feedstock.p2o5_pct / 100.0)
        k2o_added = dry_mass_added * (feedstock.k2o_pct / 100.0)

        first_addition = not self.config.initialized or p.total_mass_kg <= 0

        # --- Update pile masses ---
        p.total_mass_kg += amount_kg
        p.dry_mass_kg += dry_mass_added
        p.water_mass_kg += water_added
        p.carbon_mass_kg += carbon_added
        p.nitrogen_mass_kg += nitrogen_added
        p.p2o5_mass_kg += p2o5_added
        p.k2o_mass_kg += k2o_added

        # If first addition, set easily-degradable carbon
        if first_addition:
            self.config.initialized = True
            self.config.easily_degradable_carbon_remaining = carbon_added
            p.temperature_c = 20.0
        else:
            # Add to pool of degradable carbon
            self.config.easily_degradable_carbon_remaining += carbon_added * 0.8

        # --- Recompute derived values ---
        self._recompute_cn_ratio()
        self._recompute_moisture_pct()
        self._update_peak_mass()

        # --- Update pH from feedstock type ---
        if feedstock.category == "brown":
            # Browns are slightly acidic
            self.config.ph += (6.5 - self.config.ph) * 0.1 * (amount_kg / 10.0)
        else:
            # Greens are neutral to slightly alkaline
            self.config.ph += (7.0 - self.config.ph) * 0.1 * (amount_kg / 10.0)

        # --- Advance time ---
        self._advance_days(1)

        # --- Build qualitative response ---
        has_greens = any(
            self.config.feedstocks.get(n, Feedstock(
                name="", category="", cn_ratio=0, moisture_pct=0,
                carbon_pct=0, nitrogen_pct=0, description=""
            )).category == "green"
            for n in self.config.feedstock_added_names
        )
        has_browns = any(
            self.config.feedstocks.get(n, Feedstock(
                name="", category="", cn_ratio=0, moisture_pct=0,
                carbon_pct=0, nitrogen_pct=0, description=""
            )).category == "brown"
            for n in self.config.feedstock_added_names
        )

        mix_statement = ""
        if has_greens and has_browns:
            mix_statement = " The pile now has a mix of green and brown materials."
        elif has_greens:
            mix_statement = " The pile consists mostly of green (nitrogen-rich) materials."
        elif has_browns:
            mix_statement = " The pile consists mostly of brown (carbon-rich) materials."

        return (
            f"Added {amount_kg:.1f} kg of {feedstock.description} "
            f"({feedstock.category}, C:N {feedstock.cn_ratio:.0f}:1). "
            f"Pile mass is now {p.total_mass_kg:.1f} kg.{mix_statement}"
        )

    @tool
    def turn_pile(self) -> str:
        """Turn the pile to aerate it.

        Resets days_since_turn, increments total_turns, consumes one unit
        from the turn budget. Adds oxygen, affects temperature (cools if
        hot, warms if cold and active), reduces moisture. Advances time
        by 1 day.

        Returns:
            A flavour-text description including remaining turn budget.
        """
        p = self.config.pile

        if self.config.turn_budget_remaining <= 0:
            return (
                "You have no more energy for turning. "
                "The pile must be managed passively from here."
            )

        # Consume turn budget
        self.config.turn_budget_remaining -= 1
        p.total_turns += 1
        p.days_since_turn = 0

        # --- Oxygen replenishment ---
        p.oxygen_level = min(21.0, p.oxygen_level + 12.0)

        # --- Temperature effects ---
        temp_effect = ""
        if p.temperature_c > 65.0:
            # Overheating: significant cooling
            cooling = 5.0 + (p.temperature_c - 65.0) * 0.5
            p.temperature_c = max(20.0, p.temperature_c - cooling)
            temp_effect = "Steam rises dramatically as you turn the pile."
        elif 40.0 <= p.temperature_c <= 65.0:
            # Thermophilic: moderate cooling, will recover if active
            cooling = 3.0 + (p.temperature_c - 40.0) * 0.1  # 3-5.5°C
            p.temperature_c = max(30.0, p.temperature_c - cooling)
            temp_effect = "Steam rises as you turn the pile, releasing a warm earthy smell."
        elif p.temperature_c < 40.0 and p.phase not in ("cooling", "curing", "mature"):
            # Cold but active: re-invigoration
            warming = 2.0 + (40.0 - p.temperature_c) * 0.1  # 2-4°C
            p.temperature_c = min(42.0, p.temperature_c + warming)
            temp_effect = "Turning aerates the cooler pile, likely re-invigorating activity."
        else:
            # Cooling/curing/mature: no reheating
            p.temperature_c = max(20.0, p.temperature_c - 1.0)
            temp_effect = "Turning reveals the pile is no longer heating up."

        # --- Moisture reduction (1-3% evaporation) ---
        evap = 1.0 + (p.temperature_c / 40.0) * 2.0  # 1-3% based on temp
        evap_water = p.water_mass_kg * (evap / 100.0)
        p.water_mass_kg = max(0.0, p.water_mass_kg - evap_water)
        p.total_mass_kg = max(0.0, p.total_mass_kg - evap_water)
        self._recompute_moisture_pct()

        # --- Advance time ---
        self._advance_days(1)

        # --- Log observation ---
        self._log_observation("turn_pile", {
            "temperature_c": round(p.temperature_c, 1),
            "days_since_turn": p.days_since_turn,
            "total_turns": p.total_turns,
            "turn_budget_remaining": self.config.turn_budget_remaining,
        })

        return (
            f"{temp_effect} "
            f"The center feels {self._describe_temp_feel()}. "
            f"Days since last turn: {p.days_since_turn}. "
            f"Energy remaining: {self.config.turn_budget_remaining}"
        )

    def _describe_temp_feel(self) -> str:
        """Describe how the pile feels to the touch."""
        t = self.config.pile.temperature_c
        if t < 20:
            return "cool to the touch"
        elif t < 30:
            return "slightly warm"
        elif t < 40:
            return "warm"
        elif t < 55:
            return "hot"
        elif t < 65:
            return "very hot"
        else:
            return "too hot to touch comfortably"

    @tool
    def water_pile(self, amount_liters: float) -> str:
        """Add water to the pile.

        Each liter adds 1 kg of water mass. If moisture exceeds 65%, a
        saturation warning is issued. If moisture exceeds 75%, leachate
        drains away. Advances days_elapsed by 1.

        Args:
            amount_liters: Water in liters. Must be between 0.5 and 20.

        Returns:
            A qualitative assessment of the pile's moisture condition.
        """
        if amount_liters < 0.5 or amount_liters > 20.0:
            return "Amount must be between 0.5 and 20 liters."

        p = self.config.pile

        # Add water
        p.water_mass_kg += amount_liters
        p.total_mass_kg += amount_liters
        self._recompute_moisture_pct()
        self._update_peak_mass()

        # Check saturation
        saturation_note = ""
        if p.moisture_pct > 75.0:
            # Leachate drains
            excess = p.moisture_pct - 75.0
            drain_water = p.water_mass_kg * (excess / 100.0)
            p.water_mass_kg -= drain_water
            p.total_mass_kg -= drain_water
            self._recompute_moisture_pct()
            saturation_note = " Some water pools on the surface and drains away as leachate."
        elif p.moisture_pct > 65.0:
            saturation_note = " The pile feels saturated — be careful not to over-water."

        # Advance time
        self._advance_days(1)

        # Qualitative assessment
        squeeze = self._get_squeeze_result()
        assessment = f"The pile now feels {squeeze}.{saturation_note}"

        self._log_observation("water_pile", {
            "water_added_liters": amount_liters,
            "squeeze_result": squeeze,
        })

        return assessment

    @tool
    def measure_temperature(self) -> dict:
        """Measure the core temperature of the pile.

        Does NOT advance time. Returns exact temperature and phase label.

        Returns:
            A dict with temperature_c, phase_label, feels, and a log note.
        """
        p = self.config.pile
        temp = p.temperature_c
        label = self._get_temperature_phase_label()

        self._log_observation("measure_temperature", {
            "temperature_c": round(temp, 1),
            "phase_label": label,
        })

        return {
            "temperature_c": round(temp, 1),
            "phase_label": label,
            "feels": self._describe_temp_feel().capitalize(),
            "observation_logged": True,
        }

    @tool
    def inspect_pile(self) -> dict:
        """Inspect the pile qualitatively.

        Does NOT advance time. Returns appearance, smell, squeeze test
        result, volume, visible organisms, and current phase.

        Returns:
            A dict with qualitative observations.
        """
        p = self.config.pile

        result = {
            "appearance": self._get_appearance(),
            "smell": self._get_smell(),
            "squeeze_test": self._get_squeeze_result(),
            "volume": self._get_volume_description(),
            "visible_organisms": self._get_visible_organisms(),
            "phase": p.phase,
        }

        self._log_observation("inspect_pile", result)
        return result

    @tool
    def take_sample(self) -> str:
        """Take a physical sample for later lab analysis.

        Limited to 3 samples per session (hard constraint). Advances
        days_elapsed by 1. Returns a sample ID.

        Returns:
            A sample ID string (e.g., 'sample-001') or an error message.
        """
        if self.config.samples_taken >= 3:
            return "No sample containers remaining."

        self.config.samples_taken += 1
        self.config.sample_counter += 1
        sample_id = f"sample-{self.config.sample_counter:03d}"
        self.config.active_samples[sample_id] = False  # not yet consumed

        self._advance_days(1)

        self._log_observation("take_sample", {
            "sample_id": sample_id,
        })

        return sample_id

    @tool
    def analyze_sample(self, sample_id: str, analysis_type: str) -> dict:
        """Analyze a previously taken sample.

        Consumes the sample (used up). Returns exact numeric data for the
        selected analysis type. This is the ONLY way to get precise numbers.

        Args:
            sample_id: The sample ID returned by take_sample().
            analysis_type: One of 'cn_ratio', 'moisture', 'ph', 'npk',
                'maturity_panel'.

        Returns:
            A dict with the requested data, or an error dict.
        """
        valid_types = {"cn_ratio", "moisture", "ph", "npk", "maturity_panel"}
        if analysis_type not in valid_types:
            return "Unknown analysis type."

        if sample_id not in self.config.active_samples:
            return "Sample not found or already analyzed."

        if self.config.active_samples[sample_id]:
            return "Sample not found or already analyzed."

        p = self.config.pile

        # Build result BEFORE consuming the sample, so logging failure doesn't lose it
        result = {}

        if analysis_type == "cn_ratio":
            if p.cn_ratio is not None:
                result = {"cn_ratio": round(p.cn_ratio, 1)}
            else:
                result = {"cn_ratio": None}

        elif analysis_type == "moisture":
            result = {"moisture_pct": round(p.moisture_pct, 1)}

        elif analysis_type == "ph":
            result = {"ph": round(self.config.ph, 1)}

        elif analysis_type == "npk":
            total = p.total_mass_kg
            if total > 0:
                n_pct = (p.nitrogen_mass_kg / total) * 100.0
                p2o5_pct = (p.p2o5_mass_kg / total) * 100.0
                k2o_pct = (p.k2o_mass_kg / total) * 100.0
            else:
                n_pct = p2o5_pct = k2o_pct = 0.0
            result = {
                "n_pct": round(n_pct, 2),
                "p2o5_pct": round(p2o5_pct, 2),
                "k2o_pct": round(k2o_pct, 2),
            }

        elif analysis_type == "maturity_panel":
            # Compute germination index from internal state
            gi = self._compute_germination_index()
            if p.cn_ratio is not None:
                cn = round(p.cn_ratio, 1)
            else:
                cn = None
            result = {
                "cn_ratio": cn,
                "moisture_pct": round(p.moisture_pct, 1),
                "ph": round(self.config.ph, 1),
                "germination_index": round(gi, 1),
            }

        # Log BEFORE consuming the sample (atomicity: logging failure won't lose the sample)
        flat_obs = {"sample_id": sample_id, "analysis_type": analysis_type}
        # Convert None values to strings for the log (ObservationLogEntry rejects None)
        for k, v in result.items():
            flat_obs[k] = v if v is not None else "unavailable"
        self._log_observation("analyze_sample", flat_obs)

        # Now consume the sample
        self.config.active_samples[sample_id] = True

        result["observation_logged"] = True
        return result

    def _compute_germination_index(self) -> float:
        """Compute an estimated germination index from current state.

        Based on organic acids, C:N ratio, phase, and pathogen level.
        """
        p = self.config.pile
        gi = 100.0

        # Organic acids reduce GI
        gi -= p.organic_acids_level * 0.8

        # C:N ratio effect
        if p.cn_ratio is not None:
            if p.cn_ratio > 25:
                gi -= (p.cn_ratio - 25) * 1.0
            elif p.cn_ratio < 8:
                gi -= (8 - p.cn_ratio) * 3.0

        # Pathogens reduce GI
        gi -= p.pathogen_level * 0.3

        # Phase bonus
        if p.phase == "mature":
            gi += 15.0
        elif p.phase == "curing":
            gi += 5.0
        elif p.phase in ("inactive", "mesophilic"):
            gi -= 20.0

        # Ammonia reduces GI
        gi -= p.ammonia_level * 0.2

        return max(0.0, min(100.0, gi))

    @tool
    def seed_germination_test(self) -> dict:
        """Perform a 10-day seed germination test on the compost.

        Can only be used once per session (unless reset). Advances
        days_elapsed by 10. Returns germination count, root length
        comparison, germination index, and assessment.

        Returns:
            A dict with test results or an error dict.
        """
        p = self.config.pile

        # Check if pile is too hot
        if p.temperature_c > 50.0:
            return "The pile is too hot for seeds — they would be cooked."

        # Check if already used
        if self.config.germination_test_used:
            return "A germination test has already been conducted this session."

        self.config.germination_test_used = True

        # Advance time by 10 days
        self._advance_days(10)

        # Compute germination results
        gi = self._compute_germination_index()

        # Number of seeds germinating (20 seeds total)
        seeds_germinated = max(0, min(20, int(gi * 20.0 / 100.0)))

        # Root length as % of control
        root_length_pct = gi * 0.9

        # Assessment
        if gi >= 80:
            assessment = (
                "Excellent germination! The compost is mature and non-phytotoxic. "
                "It is safe for all garden uses."
            )
        elif gi >= 65:
            assessment = (
                "Good germination. The compost is approaching maturity but may "
                "still have mild phytotoxic effects. Allow more curing time."
            )
        elif gi >= 50:
            assessment = (
                "Moderate germination. The compost still has some phytotoxic "
                "compounds. More curing time is needed."
            )
        else:
            assessment = (
                "Poor germination. The compost is still phytotoxic and not ready "
                "for use. Allow significantly more curing time."
            )

        result = {
            "seeds_germinated": seeds_germinated,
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

        The environment evaluates the accumulated state: C:N ratio, phase,
        pathogen kill history, nitrogen retention, and overall quality.

        Returns:
            A dict with the Compost Quality Report, or an error dict.
        """
        p = self.config.pile

        if p.total_mass_kg <= 0 or not self.config.initialized:
            return "Nothing to finalize."

        if p.phase in ("mesophilic", "thermophilic"):
            return "The pile is still actively decomposing. Finalizing now would produce immature compost."

        # --- Compute final metrics ---
        c = self.config

        # Final C:N ratio
        cn_final = p.cn_ratio if p.cn_ratio is not None else 99.9

        # Final moisture
        moisture_final = p.moisture_pct

        # NPK (dry weight basis)
        dry_mass = p.dry_mass_kg if p.dry_mass_kg > 0 else 0.001
        n_pct = (p.nitrogen_mass_kg / dry_mass) * 100.0
        p2o5_pct = (p.p2o5_mass_kg / dry_mass) * 100.0
        k2o_pct = (p.k2o_mass_kg / dry_mass) * 100.0

        # Pathogen elimination
        pathogen_kill = c.cumulative_days_above_55c >= 3

        # Germination index (compute from state)
        gi = self._compute_germination_index()

        # Phytotoxin-free
        phytotoxin_free = p.organic_acids_level < 15.0

        # Curing days
        curing_days = c.days_in_curing

        # Nitrogen loss
        n_loss = p.total_n_loss_pct

        # --- Determine grade ---
        grade = "Poor"

        # Check Excellent
        if (10.0 <= cn_final <= 15.0 and p.phase == "mature"
                and pathogen_kill and gi >= 80.0
                and n_loss < 20.0 and curing_days >= 28):
            grade = "Excellent"
        # Check Good
        elif (10.0 <= cn_final <= 20.0 and p.phase in ("curing", "mature")
              and pathogen_kill and gi >= 65.0
              and n_loss <= 30.0 and curing_days >= 14):
            grade = "Good"
        # Check Fair
        elif (15.0 <= cn_final <= 25.0 and p.phase == "curing"
              and c.cumulative_days_above_55c >= 1 and gi >= 50.0
              and n_loss <= 40.0 and curing_days >= 7):
            grade = "Fair"
        else:
            grade = "Poor"

        # --- Build assessment text ---
        if grade == "Excellent":
            assessment = (
                "Mature, stable compost suitable for all garden uses. "
                "Rich dark colour, earthy smell, excellent structure."
            )
        elif grade == "Good":
            assessment = (
                "Well-matured compost suitable for most garden uses. "
                "May benefit from additional curing for seed-starting mixes."
            )
        elif grade == "Fair":
            assessment = (
                "Partially mature compost. Suitable as a soil conditioner "
                "but may cause issues with sensitive plants. More curing recommended."
            )
        else:
            assessment = (
                "Immature or low-quality compost. Not recommended for garden use "
                "without further curing. High phytotoxin or pathogen levels."
            )

        report = {
            "grade": grade,
            "cn_ratio_final": round(cn_final, 1),
            "moisture_final_pct": round(moisture_final, 1),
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

        self._log_observation("finalize_compost", report)
        return report

    @tool
    def view_pile_history(self) -> dict:
        """View the observation log and summary statistics.

        Returns:
            A dict with the log entries, days_elapsed, and total_turns.
        """
        return {
            "log_entries": [
                entry.model_dump() for entry in self.config.observation_log
            ],
            "days_elapsed": self.config.pile.days_elapsed,
            "total_turns": self.config.pile.total_turns,
        }

    @tool
    def reset_session(self) -> str:
        """Reset all state to defaults.

        Clears the pile, observation log, turn budget, sample count,
        and all hidden state.

        Returns:
            A confirmation message.
        """
        self.config = CompostPileState()
        return "Session reset. The pile is empty and ready for a new start."


TOOL_CLASS = CompostPile
