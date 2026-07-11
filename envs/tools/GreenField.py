"""
GreenField — A multi-season farm simulation with 4 plots, hidden soil chemistry,
crop rotation memory, pest pressure, compaction, and daily water budget.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
import math
import random as _random_module

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Hidden crop catalogue — complete data, hidden traits are never exposed
# ---------------------------------------------------------------------------

CROP_CATALOGUE: Dict[str, dict] = {
    "wheat": {
        "id": "wheat", "name": "Wheat", "season": "spring_summer_fall", "growth_days": 7, "base_value": 12,
        "N_demand": 30, "P_demand": 20, "K_demand": 15, "is_legume": False,
        "pest_family": "grass", "root_depth": "shallow", "ph_min": 5.5, "ph_max": 7.5, "soil_preference": "neutral",
        "description": "Wheat is a hardy grass grain that thrives in neutral soils with consistent moisture."
    },
    "corn": {
        "id": "corn", "name": "Corn", "season": "summer", "growth_days": 10, "base_value": 18,
        "N_demand": 40, "P_demand": 25, "K_demand": 30, "is_legume": False,
        "pest_family": "grass", "root_depth": "medium", "ph_min": 5.5, "ph_max": 7.0, "soil_preference": "neutral",
        "description": "Corn is a tall grass that demands rich soil and plenty of sunshine to produce ears."
    },
    "soybean": {
        "id": "soybean", "name": "Soybean", "season": "summer", "growth_days": 9, "base_value": 22,
        "N_demand": 10, "P_demand": 15, "K_demand": 20, "is_legume": True,
        "pest_family": "legume", "root_depth": "medium", "ph_min": 6.0, "ph_max": 7.0, "soil_preference": "neutral",
        "description": "Soybeans enrich the soil they grow in, adding nitrogen for the next crop."
    },
    "tomato": {
        "id": "tomato", "name": "Tomato", "season": "summer", "growth_days": 10, "base_value": 30,
        "N_demand": 25, "P_demand": 20, "K_demand": 30, "is_legume": False,
        "pest_family": "solanum", "root_depth": "medium", "ph_min": 5.5, "ph_max": 6.5, "soil_preference": "slightly_acidic",
        "description": "Tomatoes prefer slightly acidic soil and respond well to consistent feeding and staking."
    },
    "potato": {
        "id": "potato", "name": "Potato", "season": "spring", "growth_days": 8, "base_value": 15,
        "N_demand": 20, "P_demand": 15, "K_demand": 35, "is_legume": False,
        "pest_family": "solanum", "root_depth": "shallow", "ph_min": 4.5, "ph_max": 6.0, "soil_preference": "acidic",
        "description": "Potatoes prefer the earth slightly sour and produce best in loose, well-drained soil."
    },
    "lettuce": {
        "id": "lettuce", "name": "Lettuce", "season": "spring_fall", "growth_days": 4, "base_value": 8,
        "N_demand": 15, "P_demand": 10, "K_demand": 20, "is_legume": False,
        "pest_family": None, "root_depth": "shallow", "ph_min": 6.0, "ph_max": 7.0, "soil_preference": "neutral",
        "description": "Lettuce is a quick-growing leafy green that prefers cool weather and balanced soil."
    },
    "cabbage": {
        "id": "cabbage", "name": "Cabbage", "season": "spring_fall", "growth_days": 7, "base_value": 14,
        "N_demand": 30, "P_demand": 15, "K_demand": 25, "is_legume": False,
        "pest_family": "brassica", "root_depth": "shallow", "ph_min": 6.0, "ph_max": 7.0, "soil_preference": "neutral",
        "description": "Cabbage forms dense heads and grows best in cool weather with firm, fertile soil."
    },
    "sunflower": {
        "id": "sunflower", "name": "Sunflower", "season": "summer", "growth_days": 9, "base_value": 20,
        "N_demand": 35, "P_demand": 25, "K_demand": 40, "is_legume": False,
        "pest_family": None, "root_depth": "deep", "ph_min": 5.5, "ph_max": 7.5, "soil_preference": "neutral",
        "description": "Sunflowers reach deep into the soil with their taproots and tolerate a range of conditions."
    },
    "alfalfa": {
        "id": "alfalfa", "name": "Alfalfa", "season": "spring_summer_fall", "growth_days": 6, "base_value": 10,
        "N_demand": 5, "P_demand": 10, "K_demand": 15, "is_legume": True,
        "pest_family": "legume", "root_depth": "deep", "ph_min": 6.0, "ph_max": 7.5, "soil_preference": "neutral",
        "description": "Alfalfa is a deep-rooted perennial legume that fixes nitrogen and improves soil structure."
    },
    "rye": {
        "id": "rye", "name": "Rye", "season": "fall_winter", "growth_days": 8, "base_value": 11,
        "N_demand": 20, "P_demand": 15, "K_demand": 10, "is_legume": False,
        "pest_family": "grass", "root_depth": "medium", "ph_min": 5.0, "ph_max": 7.0, "soil_preference": "slightly_acidic",
        "description": "Rye is a winter-hardy grain that tolerates cooler temperatures and poorer soils."
    },
    "blueberry": {
        "id": "blueberry", "name": "Blueberry", "season": "summer", "growth_days": 12, "base_value": 45,
        "N_demand": 10, "P_demand": 10, "K_demand": 15, "is_legume": False,
        "pest_family": None, "root_depth": "shallow", "ph_min": 4.0, "ph_max": 5.5, "soil_preference": "acidic",
        "description": "Blueberries demand acidic soil with plenty of organic matter and consistent moisture."
    },
    "carrot": {
        "id": "carrot", "name": "Carrot", "season": "spring_fall", "growth_days": 6, "base_value": 9,
        "N_demand": 15, "P_demand": 10, "K_demand": 25, "is_legume": False,
        "pest_family": "root", "root_depth": "deep", "ph_min": 5.5, "ph_max": 7.0, "soil_preference": "neutral",
        "description": "Carrots send edible taproots deep into loose, well-drained soil."
    },
}

# Winter-hardy crops (can survive winter die-off)
WINTER_HARDY = {"wheat", "rye"}

# ---------------------------------------------------------------------------
# Initial plot states
# ---------------------------------------------------------------------------

INITIAL_PLOTS: Dict[int, dict] = {
    1: {"soil_N": 50, "soil_P": 60, "soil_K": 40, "soil_pH": 6.5, "compaction": 0.1},
    2: {"soil_N": 45, "soil_P": 55, "soil_K": 45, "soil_pH": 6.2, "compaction": 0.15},
    3: {"soil_N": 60, "soil_P": 50, "soil_K": 35, "soil_pH": 5.8, "compaction": 0.08},
    4: {"soil_N": 40, "soil_P": 65, "soil_K": 50, "soil_pH": 6.8, "compaction": 0.12},
}

SEASON_CYCLE = ["spring", "summer", "fall", "winter"]

# ---------------------------------------------------------------------------
# Pydantic v2 models
# ---------------------------------------------------------------------------

class Plot(BaseModel):
    """A single plot on the farm."""
    plot_id: int = Field(..., ge=1, le=4, description="Unique plot identifier (1–4)")
    status: str = Field(default="fallow", pattern="^(fallow|tilled|planted)$",
                        description="Current plot preparation state")
    crop_id: Optional[str] = Field(default=None, description="Currently planted crop ID, or null")
    growth_stage: Optional[str] = Field(default=None,
                                         pattern="^(seedling|vegetative|flowering|mature|withered)$",
                                         description="Growth stage of planted crop")
    days_until_harvest: Optional[int] = Field(default=None, ge=0,
                                               description="Days remaining before harvest")
    days_since_planted: int = Field(default=0, ge=0, description="Days since current crop was planted")
    yield_multiplier: float = Field(default=1.0, ge=0.0, le=2.0,
                                     description="Composite yield multiplier (0–2)")
    pest_pressure: float = Field(default=0.0, ge=0.0, le=1.0,
                                  description="Pest pressure level (0–1), hidden below 0.3")
    soil_N: float = Field(default=50, ge=0, le=100, description="Hidden soil nitrogen level")
    soil_P: float = Field(default=60, ge=0, le=100, description="Hidden soil phosphorus level")
    soil_K: float = Field(default=40, ge=0, le=100, description="Hidden soil potassium level")
    soil_pH: float = Field(default=6.5, ge=3.0, le=8.0, description="Hidden soil acidity")
    compaction: float = Field(default=0.1, ge=0.0, le=1.0, description="Hidden soil compaction")
    rotation_history: List[str] = Field(default=[], description="Last 5 harvested crop IDs")
    prev_pest_host: Optional[str] = Field(default=None,
                                           description="Pest family of last harvested crop")
    watered_today: bool = Field(default=False, description="Whether the plot was watered today")
    examine_visits: int = Field(default=0, ge=0, description="Number of times examined (for hint richness)")


class SoilTestKit(BaseModel):
    """Consumable resource for soil sampling."""
    remaining_uses: int = Field(default=3, ge=0, le=9,
                                 description="Remaining uses for soil sampling")


class FarmLogEntry(BaseModel):
    """A single log entry."""
    day_stamp: str = Field(default="", description="Day stamp string")
    description: str = Field(default="", description="Event description")


class GreenFieldFarm(BaseModel):
    """Top-level scenario model holding the complete farm state."""
    farm_id: int = Field(default=1, ge=1, description="Unique farm identifier")
    season: str = Field(default="spring", pattern="^(spring|summer|fall|winter)$",
                         description="Current growing season")
    year: int = Field(default=1, ge=1, description="Year counter")
    day: int = Field(default=1, ge=1, le=28, description="Current day within the season")
    water_budget: int = Field(default=20, ge=0, le=20, description="Daily irrigation water available")
    treasury: float = Field(default=50.0, ge=0.0, description="Money from crop sales")
    pest_alert: bool = Field(default=False, description="True if any plot's pest_pressure >= 0.6")
    weather: str = Field(default="normal", pattern="^(drought|normal|wet)$",
                          description="Current weather pattern")
    plots: Dict[int, Plot] = Field(default_factory=lambda: {
        pid: Plot(plot_id=pid, **INITIAL_PLOTS[pid]) for pid in range(1, 5)
    }, description="Farm plots keyed by plot_id")
    soil_test_kit: SoilTestKit = Field(default=SoilTestKit(),
                                        description="Soil test kit resource")
    market_prices: Dict[str, float] = Field(default_factory=dict,
                                              description="Current market prices per crop")
    inventory: Dict[str, float] = Field(default_factory=dict,
                                          description="Harvested crop inventory (units)")
    log: List[FarmLogEntry] = Field(default=[], description="Farm event log")
    rng_counter: int = Field(default=0, ge=0, description="Internal counter for deterministic RNG")
    pest_carryover: Dict[int, float] = Field(default={},
                                               description="Pest pressure carry-over after harvest per plot")


DATABASE_SCHEMA = [Plot, SoilTestKit, FarmLogEntry, GreenFieldFarm]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class GreenField:
    """A multi-season farm simulation.

    The assistant manages 4 plots with hidden soil chemistry, crop rotation
    memory, pest emergence, compaction, and a daily water budget.
    """

    def __init__(self, config: dict):
        self.config = GreenFieldFarm(**config)
        # Ensure initial plots are fully initialized
        if not self.config.plots:
            self.config.plots = {
                pid: Plot(plot_id=pid, **INITIAL_PLOTS[pid]) for pid in range(1, 5)
            }
        # Ensure market prices are set
        if not self.config.market_prices:
            self._init_market_prices()

    # -----------------------------------------------------------------------
    # Internal helpers – deterministic RNG
    # -----------------------------------------------------------------------

    def _rand(self, lo: float, hi: float) -> float:
        """Deterministic uniform random in [lo, hi] using a seeded RNG."""
        seed = (self.config.farm_id * 10000 +
                self.config.year * 1000 +
                SEASON_CYCLE.index(self.config.season) * 100 +
                self.config.day * 10 +
                self.config.rng_counter)
        self.config.rng_counter += 1
        rng = _random_module.Random(seed)
        return lo + rng.random() * (hi - lo)

    def _rand_int(self, lo: int, hi: int) -> int:
        """Deterministic integer random in [lo, hi]."""
        return int(round(self._rand(lo, hi)))

    # -----------------------------------------------------------------------
    # Internal helpers – logging
    # -----------------------------------------------------------------------

    def _log(self, description: str):
        """Add an entry to the farm log."""
        stamp = f"Year {self.config.year}, {self.config.season.capitalize()}, Day {self.config.day}"
        entry = FarmLogEntry(day_stamp=stamp, description=description)
        self.config.log.append(entry)
        if len(self.config.log) > 200:
            self.config.log = self.config.log[-200:]

    # -----------------------------------------------------------------------
    # Internal helpers – pH availability
    # -----------------------------------------------------------------------

    def _ph_availability_factor(self, crop_id: str, soil_ph: float) -> float:
        """Fraction of soil nutrients available for a given crop, based on pH.

        If soil pH is within the crop's optimal range, availability is 1.0.
        Outside the range it drops linearly to a minimum of 0.3.
        """
        crop = CROP_CATALOGUE[crop_id]
        if crop["ph_min"] <= soil_ph <= crop["ph_max"]:
            return 1.0
        if soil_ph < crop["ph_min"]:
            return max(0.3, 1.0 - (crop["ph_min"] - soil_ph) * 0.35)
        else:
            return max(0.3, 1.0 - (soil_ph - crop["ph_max"]) * 0.35)

    # -----------------------------------------------------------------------
    # Internal helpers – yield multiplier computation
    # -----------------------------------------------------------------------

    def _compute_yield_multiplier(self, plot: Plot, crop: dict) -> Tuple[float, list]:
        """Compute the yield multiplier and gather messages about modifiers."""
        messages = []

        # pH availability gate
        ph_factor = self._ph_availability_factor(crop["id"], plot.soil_pH)

        # Available nutrients after pH gating
        avail_N = plot.soil_N * ph_factor
        avail_P = plot.soil_P * ph_factor
        avail_K = plot.soil_K * ph_factor

        # Nutrient adequacy per element
        n_adeq = min(1.0, avail_N / max(1, crop["N_demand"]))
        p_adeq = min(1.0, avail_P / max(1, crop["P_demand"]))
        k_adeq = min(1.0, avail_K / max(1, crop["K_demand"]))
        nutrient_factor = (n_adeq + p_adeq + k_adeq) / 3.0

        # Nutrient contribution to yield (0.5 to 1.5)
        nutrient_yield = 0.5 + nutrient_factor * 1.0

        if ph_factor < 0.7:
            messages.append("Soil pH limited nutrient uptake.")

        # Rotation penalty
        rotation_penalty = 0.0
        if len(plot.rotation_history) >= 1 and plot.rotation_history[-1] == crop["id"]:
            rotation_penalty = 0.15
            messages.append("Monoculture fatigue: yield reduced.")

        # Pest damage (pest_pressure was built up during growth)
        pest_penalty = plot.pest_pressure * 0.5

        # Compaction penalty
        compaction_penalty = plot.compaction * 0.3

        total = nutrient_yield - rotation_penalty - pest_penalty - compaction_penalty
        total = max(0.1, min(2.0, total))

        return total, messages

    # -----------------------------------------------------------------------
    # Internal helpers – weather-adjusted water cost
    # -----------------------------------------------------------------------

    def _water_cost(self) -> int:
        """Return the water consumption per watering based on weather."""
        w = self.config.weather
        if w == "drought":
            return 8   # ceil(1.5 * 5 = 7.5)
        elif w == "wet":
            return 3   # ceil(0.5 * 5 = 2.5)
        return 5

    # -----------------------------------------------------------------------
    # Internal helpers – market price initialization / update
    # -----------------------------------------------------------------------

    def _init_market_prices(self):
        """Set initial market prices at base_value."""
        self.config.market_prices = {
            cid: info["base_value"] for cid, info in CROP_CATALOGUE.items()
        }

    def _recalculate_market_prices(self):
        """Recalculate prices with seasonal fluctuation ±30%."""
        for cid, info in CROP_CATALOGUE.items():
            base = info["base_value"]
            fluctuation = self._rand(-0.30, 0.30)
            price = base * (1 + fluctuation)
            price = round(price, 2)
            self.config.market_prices[cid] = price

    # -----------------------------------------------------------------------
    # Internal helpers – weather roll
    # -----------------------------------------------------------------------

    def _roll_weather(self):
        """Set weather for new season: 20% drought, 50% normal, 30% wet."""
        r = self._rand(0, 1)
        if r < 0.20:
            self.config.weather = "drought"
        elif r < 0.70:
            self.config.weather = "normal"
        else:
            self.config.weather = "wet"

    # -----------------------------------------------------------------------
    # Internal helpers – pest evolution
    # -----------------------------------------------------------------------

    def _evolve_pest(self, plot: Plot):
        """Advance pest pressure by one day for a planted plot."""
        if plot.status != "planted" or not plot.crop_id:
            return
        crop = CROP_CATALOGUE[plot.crop_id]
        pest_family = crop.get("pest_family")
        weather_mult = {"drought": 0.5, "normal": 1.0, "wet": 1.3}[self.config.weather]

        if pest_family is not None and pest_family == plot.prev_pest_host:
            # Same family – pressure increases
            increment = 0.02 * weather_mult
            plot.pest_pressure = min(1.0, plot.pest_pressure + increment)
        else:
            # Different family or neutral crop – pressure decays
            plot.pest_pressure = max(0.0, plot.pest_pressure - 0.01)

    # -----------------------------------------------------------------------
    # Internal helpers – growth stage determination
    # -----------------------------------------------------------------------

    def _determine_growth_stage(self, days_since_planted: int, growth_days: int) -> str:
        """Determine growth stage based on days since planted."""
        if days_since_planted >= growth_days:
            return "mature"
        progress = days_since_planted / max(1, growth_days)
        if progress < 0.25:
            return "seedling"
        elif progress < 0.50:
            return "vegetative"
        elif progress < 0.75:
            return "flowering"
        else:
            return "mature"

    # -----------------------------------------------------------------------
    # Internal helpers – compaction recovery from weather
    # -----------------------------------------------------------------------

    def _fallow_compaction_relief(self) -> float:
        """Compaction reduction from one fallow period, weather-adjusted."""
        w = self.config.weather
        if w == "drought":
            return 0.10
        elif w == "wet":
            return 0.20
        return 0.15

    # -----------------------------------------------------------------------
    # Internal helpers – hint generation for examine_plot
    # -----------------------------------------------------------------------

    def _generate_hints(self, plot: Plot) -> str:
        """Generate textual hints based on hidden soil state."""
        hints = []

        # Nitrogen hints
        if plot.soil_N < 20:
            hints.append("The soil feels gritty and dry, with pale growth.")
        elif plot.soil_N < 40:
            hints.append("Leaves look slightly yellowed; the soil may be low in nutrients.")
        elif plot.soil_N > 80:
            hints.append("The vegetation is lush and dark green—almost too rich.")

        # Phosphorus hints
        if plot.soil_P < 20:
            hints.append("Leaves have a purplish tint and growth is stunted.")
        elif plot.soil_P < 40:
            hints.append("The plants seem slow to mature, with dull leaf color.")

        # Potassium hints
        if plot.soil_K < 20:
            hints.append("Leaf edges look scorched and stems are weak.")
        elif plot.soil_K < 40:
            hints.append("Lower leaves show some yellowing along the edges.")

        # pH hints
        if plot.soil_pH < 5.0:
            hints.append("A slight sour smell rises from the soil; earthworms are scarce.")
        elif plot.soil_pH < 5.8:
            hints.append("The soil smells earthy but slightly sharp.")
        elif plot.soil_pH > 7.5:
            hints.append("The soil feels chalky and dry.")

        # Compaction hints
        if plot.compaction >= 0.6:
            hints.append("The ground is hard underfoot; rainwater pools on the surface.")
        elif plot.compaction >= 0.35:
            hints.append("The ground feels a bit firm when you push a trowel in.")
        elif plot.compaction < 0.15:
            hints.append("The soil is loose and crumbly—earthworms are plentiful.")

        # Pest hints
        if plot.pest_pressure >= 0.6:
            hints.append("You notice chewed leaves and small insects on the undersides.")
        elif plot.pest_pressure >= 0.3:
            hints.append("A few pests scurry away when you part the leaves.")

        if not hints:
            hints.append("The soil looks healthy and balanced.")

        # Richness depends on number of visits (capped at 4)
        max_hints = min(len(hints), 2 + plot.examine_visits)
        return " ".join(hints[:max_hints])

    # -----------------------------------------------------------------------
    # Tools
    # -----------------------------------------------------------------------

    @tool
    def examine_farm(self) -> dict:
        """Return the farm's overall state with visible plot summaries and market prices.

        Returns:
            Dictionary with farm-level data and per-plot summaries.
        """
        farm = self.config
        plot_summaries = []
        for pid in sorted(farm.plots.keys()):
            p = farm.plots[pid]
            info = {
                "plot_id": pid,
                "status": p.status,
                "crop_id": p.crop_id if p.crop_id else "fallow",
                "growth_stage": p.growth_stage,
                "days_until_harvest": p.days_until_harvest,
                "yield_multiplier": self._yield_label(p.yield_multiplier),
            }
            if p.pest_pressure >= 0.3:
                info["pest_status"] = self._pest_label(p.pest_pressure)
            plot_summaries.append(info)

        # Update pest alert
        farm.pest_alert = any(
            p.pest_pressure >= 0.6 for p in farm.plots.values()
        )

        return {
            "farm_id": farm.farm_id,
            "season": farm.season,
            "year": farm.year,
            "day": farm.day,
            "weather": farm.weather,
            "water_budget": farm.water_budget,
            "treasury": round(farm.treasury, 2),
            "pest_alert": farm.pest_alert,
            "plots": plot_summaries,
            "market_prices": dict(sorted(farm.market_prices.items())),
        }

    def _yield_label(self, value: float) -> str:
        """Qualitative label for yield multiplier."""
        if value > 1.5:
            return f"{value:.1f} (excellent)"
        elif value >= 1.0:
            return f"{value:.1f} (good)"
        elif value >= 0.7:
            return f"{value:.1f} (average)"
        else:
            return f"{value:.1f} (poor)"

    def _pest_label(self, value: float) -> str:
        """Qualitative label for pest pressure."""
        if value >= 0.8:
            return "severe"
        elif value >= 0.6:
            return "moderate"
        elif value >= 0.3:
            return "low"
        return "none"

    @tool
    def examine_plot(self, plot_id: int) -> dict:
        """Return detailed visible state and textual hints for a single plot.

        Args:
            plot_id: The plot identifier (1–4).

        Returns:
            A structured plot report with visible fields and hints. Returns
            'Plot not found.' if plot_id is invalid.
        """
        if plot_id not in self.config.plots:
            return {"error": "Plot not found."}
        p = self.config.plots[plot_id]
        # Increment visit count (capped at 4)
        p.examine_visits = min(4, p.examine_visits + 1)

        report = {
            "plot_id": plot_id,
            "status": p.status,
            "crop_id": p.crop_id,
            "growth_stage": p.growth_stage,
            "days_until_harvest": p.days_until_harvest,
            "days_since_planted": p.days_since_planted,
            "yield_multiplier": self._yield_label(p.yield_multiplier),
        }
        if p.pest_pressure >= 0.3:
            report["pest_status"] = self._pest_label(p.pest_pressure)
        report["hints"] = self._generate_hints(p)
        return report

    @tool
    def till_plot(self, plot_id: int) -> str:
        """Till a fallow plot to prepare it for planting.

        Reduces compaction by 0.05 (minimum 0). Cannot till a planted plot.

        Args:
            plot_id: The plot to till (1–4).

        Returns:
            Confirmation or error message.
        """
        if plot_id not in self.config.plots:
            return "Plot not found."
        p = self.config.plots[plot_id]
        if p.status == "planted":
            return "Cannot till a planted plot. Wait until after harvest."
        if p.status == "tilled":
            return "Plot is already tilled."
        p.status = "tilled"
        p.compaction = max(0.0, p.compaction - 0.05)
        self._log(f"Tilled Plot {plot_id}.")
        return f"Plot {plot_id} has been tilled and is ready for planting."

    @tool
    def plant_plot(self, plot_id: int, crop_id: str) -> str:
        """Plant a crop in a tilled plot.

        Preconditions: plot must be tilled, crop must be known, current season
        must suit the crop, and water_budget > 0 (consumes 1 water).

        Args:
            plot_id: The plot to plant (1–4).
            crop_id: The crop identifier from the catalogue.

        Returns:
            Confirmation with expected harvest day or error message.
        """
        if plot_id not in self.config.plots:
            return "Plot not found."
        p = self.config.plots[plot_id]

        if p.status != "tilled":
            return "The plot needs tilling before planting."

        if crop_id not in CROP_CATALOGUE:
            return "Unknown crop."

        crop = CROP_CATALOGUE[crop_id]
        season = self.config.season
        allowed = crop["season"].split("_")
        if season not in allowed:
            return f"This crop cannot be planted in {season}."

        if self.config.water_budget <= 0:
            return "Not enough water remaining today to plant."

        # Check rotation: legume legacy gives +10 N credit
        if not crop["is_legume"]:
            recent = p.rotation_history
            if len(recent) >= 1:
                legume_found = False
                for past_id in recent[-2:]:
                    if past_id in CROP_CATALOGUE and CROP_CATALOGUE[past_id]["is_legume"]:
                        legume_found = True
                        break
                if legume_found:
                    p.soil_N = min(100, p.soil_N + 10)
                    self._log(f"Plot {plot_id} benefits from legume nitrogen carry-over.")

        # Apply pest carry-over from previous harvest
        carry = self.config.pest_carryover.get(plot_id, 0.0)
        if carry > 0:
            p.pest_pressure = min(1.0, carry)
            self.config.pest_carryover[plot_id] = 0.0
        else:
            # No carry-over: fresh start with some residual decay
            p.pest_pressure = 0.0

        # Plant it
        p.status = "planted"
        p.crop_id = crop_id
        p.growth_stage = "seedling"
        p.days_since_planted = 0
        p.days_until_harvest = crop["growth_days"]
        p.watered_today = True  # automatic initial watering

        # Consume 1 water for planting
        self.config.water_budget -= 1

        # Update yield multiplier
        p.yield_multiplier = self._compute_yield_multiplier(p, crop)[0]

        expected_day = self.config.day + crop["growth_days"]
        self._log(f"Planted {crop['name']} in Plot {plot_id}.")
        return f"Planted {crop['name']} in Plot {plot_id}. Expected harvest around day {expected_day}."

    @tool
    def water_plot(self, plot_id: int) -> str:
        """Water a planted plot.

        Consumes weather-adjusted water units from the farm's budget.
        Drought: 8, Normal: 5, Wet: 3.

        Args:
            plot_id: The plot to water (1–4).

        Returns:
            Confirmation or error message.
        """
        if plot_id not in self.config.plots:
            return "Plot not found."
        p = self.config.plots[plot_id]

        if p.status != "planted":
            return "Nothing to water here."
        if p.growth_stage == "mature":
            return "Crop is ready for harvest."
        if p.growth_stage == "withered":
            return "The crop has withered and cannot be watered."

        cost = self._water_cost()
        if self.config.water_budget < cost:
            return f"Not enough water remaining. Need {cost} units."

        self.config.water_budget -= cost
        p.watered_today = True
        self._log(f"Watered Plot {plot_id} ({cost} units used).")
        return f"Watered Plot {plot_id}. ({cost} water units consumed.)"

    @tool
    def apply_amendment(self, plot_id: int, amendment_type: str) -> str:
        """Apply a soil amendment to a plot.

        Costs currency from treasury. Can be applied regardless of planted status.

        Args:
            plot_id: The plot to amend (1–4).
            amendment_type: One of: nitrogen, phosphorus, potassium, lime, sulfur.

        Returns:
            Confirmation or error message.
        """
        costs = {
            "nitrogen": 10, "phosphorus": 12, "potassium": 10,
            "lime": 15, "sulfur": 15,
        }
        if amendment_type not in costs:
            return "Unknown amendment type."
        if plot_id not in self.config.plots:
            return "Plot not found."
        cost = costs[amendment_type]
        if self.config.treasury < cost:
            return f"Not enough funds. Need {cost} currency."

        p = self.config.plots[plot_id]
        self.config.treasury -= cost

        if amendment_type == "nitrogen":
            p.soil_N = min(100, p.soil_N + 20)
            msg = f"Applied nitrogen to Plot {plot_id}."
        elif amendment_type == "phosphorus":
            p.soil_P = min(100, p.soil_P + 15)
            msg = f"Applied phosphorus to Plot {plot_id}."
        elif amendment_type == "potassium":
            p.soil_K = min(100, p.soil_K + 20)
            msg = f"Applied potassium to Plot {plot_id}."
        elif amendment_type == "lime":
            p.soil_pH = min(8.0, p.soil_pH + 0.5)
            msg = f"Applied lime to Plot {plot_id}. Soil pH appears more balanced now."
        elif amendment_type == "sulfur":
            p.soil_pH = max(3.0, p.soil_pH - 0.5)
            msg = f"Applied sulfur to Plot {plot_id}. Soil pH is more acidic now."

        self._log(msg)
        return msg

    @tool
    def harvest_plot(self, plot_id: int) -> dict:
        """Harvest a mature crop from a plot.

        Computes yield based on yield_multiplier, nutrient deduction, rotation,
        pest damage, and compaction. Adds revenue to treasury.

        Args:
            plot_id: The plot to harvest (1–4).

        Returns:
            Harvest summary dictionary with yield, earnings, and messages.
            Returns error string if crop not ready.
        """
        if plot_id not in self.config.plots:
            return {"error": "Plot not found."}
        p = self.config.plots[plot_id]

        if p.status != "planted" or p.growth_stage != "mature" or not p.crop_id:
            remaining = p.days_until_harvest if p.days_until_harvest is not None else 0
            return {"error": f"Crop is not ready yet. {remaining} days remaining."}

        crop = CROP_CATALOGUE[p.crop_id]
        market_price = self.config.market_prices.get(p.crop_id, crop["base_value"])

        # Compute yield multiplier (reflects current conditions at harvest time)
        yield_mult, messages = self._compute_yield_multiplier(p, crop)

        # Random factor 0.8–1.2 (deterministic)
        rand_factor = 0.8 + self._rand(0, 1) * 0.4

        effective_yield = max(0.1, yield_mult * rand_factor)

        # Revenue
        revenue = effective_yield * market_price
        self.config.treasury += revenue

        # Deduct nutrients (pH-gated).
        # At optimal pH, 100% of nutrients are available for uptake.
        # At low pH, less is taken up (and yield suffers).
        ph_factor = self._ph_availability_factor(p.crop_id, p.soil_pH)

        # Same-crop penalty: 15% extra nutrient drain
        extra_drain = 1.0
        if len(p.rotation_history) >= 1 and p.rotation_history[-1] == p.crop_id:
            extra_drain = 1.15
            if "Monoculture fatigue: yield reduced." not in messages:
                messages.append("Monoculture fatigue: yield reduced.")

        # How much nutrient is actually taken up
        n_demand_effective = min(crop["N_demand"], p.soil_N)
        n_taken = n_demand_effective * ph_factor * extra_drain
        # But if pH limits uptake, less is deducted from soil
        n_deducted = min(p.soil_N, n_taken)

        p_demand_effective = min(crop["P_demand"], p.soil_P)
        p_taken = p_demand_effective * ph_factor * extra_drain
        p_deducted = min(p.soil_P, p_taken)

        k_demand_effective = min(crop["K_demand"], p.soil_K)
        k_taken = k_demand_effective * ph_factor * extra_drain
        k_deducted = min(p.soil_K, k_taken)

        p.soil_N = max(0, p.soil_N - n_deducted)
        p.soil_P = max(0, p.soil_P - p_deducted)
        p.soil_K = max(0, p.soil_K - k_deducted)

        # Legume N fixation
        if crop["is_legume"]:
            p.soil_N = min(100, p.soil_N + 15)
            messages.append("Legume nitrogen fixed into soil.")

        # Rotation history
        p.rotation_history.append(p.crop_id)
        if len(p.rotation_history) > 5:
            p.rotation_history = p.rotation_history[-5:]

        # Pest carry-over: if severe (>=0.7), 0.15 carries over to next planting
        if p.pest_pressure >= 0.7:
            self.config.pest_carryover[plot_id] = 0.15
            messages.append("Pest carry-over persists in the soil.")
        else:
            self.config.pest_carryover[plot_id] = 0.0

        # Update prev_pest_host for next crop's pest tracking
        p.prev_pest_host = crop.get("pest_family")

        # Compaction update
        if crop["root_depth"] == "shallow":
            p.compaction = min(1.0, p.compaction + 0.1)
        elif crop["root_depth"] == "deep":
            p.compaction = max(0.0, p.compaction - 0.15)

        # Record harvest info before reset
        harvested_crop = p.crop_id
        harvested_name = crop["name"]
        harvest_yield = effective_yield

        # Reset plot to fallow (pest_pressure is cleared; carryover stored separately)
        p.status = "fallow"
        p.crop_id = None
        p.growth_stage = None
        p.days_until_harvest = None
        p.days_since_planted = 0
        p.watered_today = False
        p.pest_pressure = 0.0  # cleared; carryover handles future infestations

        # Add yield to inventory
        inv_key = harvested_crop
        self.config.inventory[inv_key] = self.config.inventory.get(inv_key, 0) + harvest_yield

        # Build summary
        summary = {
            "crop": harvested_name,
            "yield": round(harvest_yield, 2),
            "gross_earnings": round(revenue, 2),
            "market_price_per_unit": round(market_price, 2),
            "messages": messages,
        }

        self._log(
            f"Harvested {harvested_name} from Plot {plot_id}: "
            f"{harvest_yield:.1f} units, earned {revenue:.1f} currency."
        )
        return summary

    @tool
    def soil_sample(self, plot_id: int) -> dict:
        """Take a soil sample from a plot to get exact numeric readings.

        Consumes one use from the soil test kit.

        Args:
            plot_id: The plot to sample (1–4).

        Returns:
            Full soil report with numeric values, or message if kit depleted.
        """
        if self.config.soil_test_kit.remaining_uses < 1:
            return {"error": "Soil test kit depleted."}
        if plot_id not in self.config.plots:
            return {"error": "Plot not found."}

        self.config.soil_test_kit.remaining_uses -= 1
        p = self.config.plots[plot_id]
        self._log(f"Took soil sample from Plot {plot_id}.")

        return {
            "plot_id": plot_id,
            "soil_N": round(p.soil_N, 1),
            "soil_P": round(p.soil_P, 1),
            "soil_K": round(p.soil_K, 1),
            "soil_pH": round(p.soil_pH, 2),
            "compaction": round(p.compaction, 2),
            "rotation_history": list(p.rotation_history),
            "kit_uses_remaining": self.config.soil_test_kit.remaining_uses,
        }

    @tool
    def advance_day(self, count: int = 1) -> str:
        """Advance the farm clock by a number of days (1–7 max).

        Each day simulates growth, water refresh, pest evolution, and
        season/weather transitions as needed.

        Args:
            count: Number of days to advance (1–7, default 1).

        Returns:
            A day-by-day log of notable events.
        """
        count = max(1, min(7, count))
        log_lines = []

        for _ in range(count):
            day_events = []

            # --- Per-plot growth ---
            for pid in sorted(self.config.plots.keys()):
                p = self.config.plots[pid]
                if p.status == "planted" and p.crop_id:
                    crop = CROP_CATALOGUE[p.crop_id]

                    # Check for compaction >= 0.6: watered_today only 50% effective
                    grew = p.watered_today
                    if p.compaction >= 0.6 and grew:
                        # 50% chance of counting as watered
                        r = self._rand(0, 1)
                        if r < 0.5:
                            grew = False

                    if grew and p.growth_stage not in ("mature", "withered"):
                        p.days_since_planted += 1
                        p.days_until_harvest = max(0, crop["growth_days"] - p.days_since_planted)

                        # Update growth stage
                        new_stage = self._determine_growth_stage(
                            p.days_since_planted, crop["growth_days"]
                        )
                        if new_stage != p.growth_stage:
                            p.growth_stage = new_stage
                            if new_stage == "mature":
                                day_events.append(
                                    f"Plot {pid} crops are now mature and ready to harvest."
                                )
                            elif new_stage == "flowering":
                                day_events.append(
                                    f"Plot {pid} crops have reached flowering stage."
                                )
                            elif new_stage == "vegetative":
                                day_events.append(
                                    f"Plot {pid} crops have entered vegetative growth."
                                )
                    elif not p.watered_today and p.growth_stage not in ("mature", "withered"):
                        day_events.append(
                            f"Plot {pid} did not receive water and growth stalled."
                        )

            # --- Pest evolution ---
            for pid in sorted(self.config.plots.keys()):
                p = self.config.plots[pid]
                if p.status == "planted":
                    old_pest = p.pest_pressure
                    self._evolve_pest(p)
                    if p.pest_pressure >= 0.3 and old_pest < 0.3:
                        day_events.append(f"Pest activity detected on Plot {pid}.")
                    elif p.pest_pressure >= 0.6 and old_pest < 0.6:
                        day_events.append(
                            f"Pest pressure on Plot {pid} is now moderate."
                        )
                    elif p.pest_pressure >= 0.8 and old_pest < 0.8:
                        day_events.append(
                            f"Plot {pid} has severe pest infestation!"
                        )

            # --- Water refresh ---
            self.config.water_budget = 20
            for p in self.config.plots.values():
                p.watered_today = False

            # --- Advance day ---
            self.config.day += 1
            if self.config.day > 28:
                # Season transition
                self.config.day = 1
                idx = SEASON_CYCLE.index(self.config.season)
                next_idx = (idx + 1) % 4
                prev_season = self.config.season
                self.config.season = SEASON_CYCLE[next_idx]

                # Winter -> Spring: increment year
                if prev_season == "winter" and self.config.season == "spring":
                    self.config.year += 1

                # Winter die-off: non-hardy planted crops wither
                if self.config.season == "winter":
                    for pid in sorted(self.config.plots.keys()):
                        p = self.config.plots[pid]
                        if p.status == "planted" and p.crop_id:
                            if p.crop_id not in WINTER_HARDY:
                                p.status = "fallow"
                                p.crop_id = None
                                p.growth_stage = None
                                p.days_until_harvest = None
                                p.days_since_planted = 0
                                p.watered_today = False
                                day_events.append(
                                    f"Crop on Plot {pid} withered due to cold."
                                )

                # Market update on first day of new season
                self._recalculate_market_prices()

                # Weather roll
                self._roll_weather()
                day_events.append(
                    f"New season: {self.config.season.capitalize()}. "
                    f"Weather: {self.config.weather}."
                )

            # Update yield multipliers for all planted plots
            for pid in sorted(self.config.plots.keys()):
                p = self.config.plots[pid]
                if p.status == "planted" and p.crop_id:
                    crop = CROP_CATALOGUE[p.crop_id]
                    p.yield_multiplier = self._compute_yield_multiplier(p, crop)[0]

            # Update pest_alert
            self.config.pest_alert = any(
                p.pest_pressure >= 0.6 for p in self.config.plots.values()
            )

            if day_events:
                log_lines.append(
                    f"Day {self.config.day}: {'; '.join(day_events)}"
                )
            else:
                log_lines.append(f"Day {self.config.day}: No notable events.")

        self._log(
            f"Advanced by {count} days to Year {self.config.year}, "
            f"{self.config.season.capitalize()}, Day {self.config.day}."
        )
        return "\n".join(log_lines)

    @tool
    def buy_soil_test_kit(self) -> str:
        """Purchase a soil test kit (3 uses) for 20 currency.

        Stacks with existing uses up to maximum of 9.

        Returns:
            Confirmation or error message.
        """
        if self.config.treasury < 20:
            return "Not enough funds."
        self.config.treasury -= 20
        current = self.config.soil_test_kit.remaining_uses
        self.config.soil_test_kit.remaining_uses = min(9, current + 3)
        self._log("Purchased a soil test kit.")
        return (
            f"Purchased soil test kit. "
            f"Uses remaining: {self.config.soil_test_kit.remaining_uses}."
        )

    @tool
    def examine_crop(self, crop_id: str) -> dict:
        """Return visible information about a crop from the catalogue.

        Shows id, name, season, growth_days, base_value, and a description
        with subtle hints about hidden traits.

        Args:
            crop_id: The crop identifier.

        Returns:
            Crop info card, or error if unknown.
        """
        if crop_id not in CROP_CATALOGUE:
            return {"error": "Crop not found in catalogue."}
        crop = CROP_CATALOGUE[crop_id]
        return {
            "id": crop["id"],
            "name": crop["name"],
            "season": crop["season"],
            "growth_days": crop["growth_days"],
            "base_value": crop["base_value"],
            "description": crop["description"],
        }

    @tool
    def sell_crop(self, crop_id: str, quantity: int) -> str:
        """Sell a quantity of harvested crop from inventory at current market price.

        Args:
            crop_id: The crop to sell.
            quantity: Number of units to sell.

        Returns:
            Confirmation or error message.
        """
        if quantity <= 0:
            return "Quantity must be positive."
        available = self.config.inventory.get(crop_id, 0)
        if available < quantity:
            return f"You only have {available:.1f} units of {crop_id}."
        price = self.config.market_prices.get(
            crop_id, CROP_CATALOGUE[crop_id]["base_value"]
        )
        revenue = quantity * price
        self.config.treasury += revenue
        self.config.inventory[crop_id] = available - quantity
        if self.config.inventory[crop_id] <= 0:
            del self.config.inventory[crop_id]
        self._log(
            f"Sold {quantity} units of {crop_id} for {revenue:.2f} currency."
        )
        return f"Sold {quantity} units of {crop_id} for {revenue:.2f} currency."

    @tool
    def set_fallow(self, plot_id: int) -> str:
        """Set a plot to fallow, destroying any current crop without harvest.

        Gives compaction relief (weather-adjusted) and a small N recovery.

        Args:
            plot_id: The plot to set fallow (1–4).

        Returns:
            Confirmation or error message.
        """
        if plot_id not in self.config.plots:
            return "Plot not found."
        p = self.config.plots[plot_id]

        if p.status == "fallow":
            return "Plot is already fallow."

        # If planted, destroy crop
        if p.status == "planted":
            self._log(f"Crop on Plot {plot_id} was destroyed (set fallow).")

        p.status = "fallow"
        p.crop_id = None
        p.growth_stage = None
        p.days_until_harvest = None
        p.days_since_planted = 0
        p.watered_today = False

        # Compaction relief (weather-adjusted)
        relief = self._fallow_compaction_relief()
        p.compaction = max(0.0, p.compaction - relief)

        # Small N recovery
        p.soil_N = min(100, p.soil_N + 2)

        self._log(f"Set Plot {plot_id} to fallow.")
        return (
            f"Plot {plot_id} set to fallow. "
            f"Soil compaction reduced by {relief:.0%}."
        )

    @tool
    def get_farm_log(self) -> list:
        """Return the farm log (capped at 200 entries).

        Returns:
            List of log entries with day-stamp and description.
        """
        return [
            {"day_stamp": e.day_stamp, "description": e.description}
            for e in self.config.log
        ]


TOOL_CLASS = GreenField
