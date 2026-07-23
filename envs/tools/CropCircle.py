"""CropCircle — A Multi-Season Farm Rotation Simulation.

A turn-based small-farm simulation where the agent manages four fields
across Spring, Summer, Fall, and Winter growing seasons. The goal is to
reach a cumulative profit of 10,000 units within 30 seasons (10 years)
by discovering hidden rules of crop rotation, companion planting, pest
lifecycles, and soil nutrient management.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel
from pydantic import Field as PydanticField
from src.utils.decorator import tool


# =========================================================================
# Reference Data — Immutable Catalogues
# =========================================================================

class CropRef(BaseModel):
    """Reference data for a crop — immutable catalogue entry."""
    crop_id: str = PydanticField(..., description="Unique identifier, e.g. 'corn'")
    name: str = PydanticField(..., description="Human-readable name")
    family: str = PydanticField(..., description="Crop family: grass/legume/solanaceae/brassica/root/cucurbit")
    type: str = PydanticField(..., description="General category: grain/legume/vegetable/root")
    seasons_to_mature: int = PydanticField(..., ge=1, le=3, description="Growing seasons from planting to harvest-ready")
    plant_seasons: List[int] = PydanticField(..., description="Seasons in which this crop can be planted (0=Spring,1=Summer,2=Fall)")
    base_yield_value: int = PydanticField(..., ge=0, description="Revenue per unit yield")
    base_yield_units: int = PydanticField(..., ge=0, description="Base quantity harvested from one field-season before multiplier")
    seed_cost: int = PydanticField(..., ge=0, description="Budget cost to buy seed for one field")
    n_demand: int = PydanticField(..., ge=0, le=30, description="Nitrogen depletion per harvest")
    p_demand: int = PydanticField(..., ge=0, le=15, description="Phosphorus depletion per harvest")
    k_demand: int = PydanticField(..., ge=0, le=20, description="Potassium depletion per harvest")
    n_fixation_rate: int = PydanticField(default=0, ge=0, le=15, description="N added to soil per season for legumes past seedling")
    pest_attraction: Dict[str, int] = PydanticField(default={}, description="Maps pest_id to attraction weight (0-100)")


class PestRef(BaseModel):
    """Reference data for a pest — immutable catalogue entry."""
    pest_id: str = PydanticField(..., description="Unique pest identifier")
    name: str = PydanticField(..., description="Human-readable name")
    preferred_families: List[str] = PydanticField(..., description="Crop families this pest targets")
    base_proliferation_rate: float = PydanticField(..., ge=0, description="Base pest_level increase per season with host")
    pesticide_weakness_stage: str = PydanticField(..., pattern="^(egg|larva|adult)$",
                                                   description="Life stage at which pesticide is most effective")


# Build the crop catalogue once.
CROP_CATALOGUE: Dict[str, CropRef] = {
    crop.crop_id: crop for crop in [
        CropRef(crop_id="corn", name="Corn", family="grass", type="grain",
                seasons_to_mature=2, plant_seasons=[0, 1],
                base_yield_value=8, base_yield_units=20, seed_cost=15,
                n_demand=18, p_demand=8, k_demand=6, n_fixation_rate=0,
                pest_attraction={"corn_earworm": 80}),
        CropRef(crop_id="wheat", name="Wheat", family="grass", type="grain",
                seasons_to_mature=2, plant_seasons=[1, 2],
                base_yield_value=6, base_yield_units=18, seed_cost=10,
                n_demand=14, p_demand=6, k_demand=5, n_fixation_rate=0,
                pest_attraction={}),
        CropRef(crop_id="soybean", name="Soybean", family="legume", type="legume",
                seasons_to_mature=2, plant_seasons=[0],
                base_yield_value=7, base_yield_units=14, seed_cost=12,
                n_demand=4, p_demand=5, k_demand=8, n_fixation_rate=10,
                pest_attraction={"aphid": 30}),
        CropRef(crop_id="beans", name="Beans", family="legume", type="legume",
                seasons_to_mature=1, plant_seasons=[0, 1],
                base_yield_value=5, base_yield_units=10, seed_cost=8,
                n_demand=3, p_demand=4, k_demand=6, n_fixation_rate=8,
                pest_attraction={"aphid": 40}),
        CropRef(crop_id="tomato", name="Tomato", family="solanaceae", type="vegetable",
                seasons_to_mature=2, plant_seasons=[0],
                base_yield_value=12, base_yield_units=12, seed_cost=20,
                n_demand=12, p_demand=6, k_demand=15, n_fixation_rate=0,
                pest_attraction={"hornworm": 90}),
        CropRef(crop_id="potato", name="Potato", family="solanaceae", type="root",
                seasons_to_mature=2, plant_seasons=[0],
                base_yield_value=7, base_yield_units=18, seed_cost=15,
                n_demand=10, p_demand=5, k_demand=20, n_fixation_rate=0,
                pest_attraction={"beetle": 85}),
        CropRef(crop_id="carrot", name="Carrot", family="root", type="root",
                seasons_to_mature=1, plant_seasons=[0, 1],
                base_yield_value=4, base_yield_units=12, seed_cost=6,
                n_demand=6, p_demand=4, k_demand=10, n_fixation_rate=0,
                pest_attraction={}),
        CropRef(crop_id="cabbage", name="Cabbage", family="brassica", type="vegetable",
                seasons_to_mature=2, plant_seasons=[0, 2],
                base_yield_value=6, base_yield_units=14, seed_cost=10,
                n_demand=10, p_demand=5, k_demand=8, n_fixation_rate=0,
                pest_attraction={"cabbage_worm": 75}),
    ]
}

# Build the pest catalogue once.
PEST_CATALOGUE: Dict[str, PestRef] = {
    pest.pest_id: pest for pest in [
        PestRef(pest_id="corn_earworm", name="Corn Earworm",
                preferred_families=["grass"], base_proliferation_rate=8,
                pesticide_weakness_stage="larva"),
        PestRef(pest_id="hornworm", name="Tomato Hornworm",
                preferred_families=["solanaceae"], base_proliferation_rate=7,
                pesticide_weakness_stage="larva"),
        PestRef(pest_id="beetle", name="Colorado Potato Beetle",
                preferred_families=["solanaceae"], base_proliferation_rate=6,
                pesticide_weakness_stage="larva"),
        PestRef(pest_id="cabbage_worm", name="Cabbage Worm",
                preferred_families=["brassica"], base_proliferation_rate=5,
                pesticide_weakness_stage="larva"),
        PestRef(pest_id="aphid", name="Aphid",
                preferred_families=["legume"], base_proliferation_rate=4,
                pesticide_weakness_stage="adult"),
    ]
}

# Companion planting synergy matrix.
# Maps main_crop -> companion_crop -> (main_yield_mult, pest_mod)
COMPANION_MATRIX: Dict[str, Dict[str, Dict[str, float]]] = {
    "corn": {
        "beans":   {"main_yield": 1.15, "pest_mod": 0},
        "squash":  {"main_yield": 1.10, "pest_mod": 0},
        "sunflower": {"main_yield": 0.90, "pest_mod": 0},
    },
    "tomato": {
        "basil":   {"main_yield": 1.0, "pest_mod": -0.30},
        "carrot":  {"main_yield": 1.10, "pest_mod": 0},
        "potato":  {"main_yield": 1.0, "pest_mod": 0.30},
    },
    "potato": {
        "beans":   {"main_yield": 1.10, "pest_mod": 0},
        "corn":    {"main_yield": 0.90, "pest_mod": 0},
        "tomato":  {"main_yield": 1.0, "pest_mod": 0.30},
    },
    "cabbage": {
        "dill":    {"main_yield": 1.0, "pest_mod": -0.20},
        "carrot":  {"main_yield": 1.10, "pest_mod": 0},
    },
    "beans": {
        "squash":  {"main_yield": 1.10, "pest_mod": 0},
        "sunflower": {"main_yield": 0.90, "pest_mod": 0},
        "potato":  {"main_yield": 1.10, "pest_mod": 0},
    },
    "carrot": {
        "tomato":  {"main_yield": 1.10, "pest_mod": 0},
        "cabbage": {"main_yield": 1.10, "pest_mod": 0},
    },
}

# Known incompatible pairs that produce a warning at planting time.
INCOMPATIBLE_PAIRS: set[tuple[str, str]] = {
    ("tomato", "potato"),
    ("potato", "tomato"),
}

SEASON_NAMES = ["Spring", "Summer", "Fall", "Winter"]


# =========================================================================
# Database Schema — Pydantic v2 Models
# =========================================================================

class Inventory(BaseModel):
    """Storage for purchased inputs."""
    seeds: Dict[str, int] = PydanticField(default={}, description="Maps crop_id to count of seed packets")
    fertilizer_n: int = PydanticField(default=0, ge=0, description="Units of nitrogen fertilizer")
    fertilizer_p: int = PydanticField(default=0, ge=0, description="Units of phosphorus fertilizer")
    fertilizer_k: int = PydanticField(default=0, ge=0, description="Units of potassium fertilizer")
    pesticide: int = PydanticField(default=0, ge=0, description="Units of broad-spectrum pesticide")
    harvested_crops: Dict[str, int] = PydanticField(default={}, description="Maps crop_id -> units harvested and not yet sold")


class PestPopulation(BaseModel):
    """Hidden regional pest state."""
    regional_pest_pressure: Dict[str, int] = PydanticField(
        default={},
        description="Maps pest_id -> 0-100 baseline pressure for the farm"
    )
    resistance_level: Dict[str, float] = PydanticField(
        default={},
        description="Maps pest_id -> resistance multiplier (1.0-3.0)"
    )
    infestation_seasons: Dict[str, int] = PydanticField(
        default={},
        description="Maps pest_id -> seasons since first infestation at farm level"
    )


class Plot(BaseModel):
    """One of four farm plots."""
    field_id: str = PydanticField(..., pattern=r"^field_0[1-4]$", description="Unique field identifier")
    current_crop: Optional[str] = PydanticField(default=None, description="Crop ID currently planted, or null if bare")
    companion_crop: Optional[str] = PydanticField(default=None, description="Companion crop ID, or null")
    growth_stage: str = PydanticField(default="bare", pattern=r"^(bare|seedling|growing|mature|ready)$",
                                       description="Growth stage of the current crop")
    days_until_ready: int = PydanticField(default=0, ge=0, le=3,
                                           description="Seasons remaining until harvest-ready")
    soil_n: int = PydanticField(default=50, ge=0, le=100, description="Soil nitrogen level (0-100)")
    soil_p: int = PydanticField(default=50, ge=0, le=100, description="Soil phosphorus level (0-100)")
    soil_k: int = PydanticField(default=50, ge=0, le=100, description="Soil potassium level (0-100)")
    pest_level: int = PydanticField(default=0, ge=0, le=100, description="Pest infestation intensity (0-100)")
    pest_species: Optional[str] = PydanticField(default=None, description="Dominant pest species if pest_level > 0")
    rotation_history: List[str] = PydanticField(default=[], description="Last 3 crops planted (most recent first)")
    yield_multiplier: float = PydanticField(default=1.0, ge=0.1, le=2.0,
                                            description="Computed at harvest from rotation, companion, soil, pest")
    companion_history: List[str] = PydanticField(default=[], description="Last 3 companion crops used")
    pest_seasons: Dict[str, int] = PydanticField(default={}, description="Maps pest_id -> seasons present in this field")


class FarmState(BaseModel):
    """Global simulation state."""
    current_season: int = PydanticField(default=0, ge=0, le=3,
                                         description="0=Spring, 1=Summer, 2=Fall, 3=Winter")
    current_year: int = PydanticField(default=1, ge=1, description="Current year, starting at 1")
    is_active: bool = PydanticField(default=True, description="False after win, call-limit exhaustion, or bankruptcy")
    total_calls: int = PydanticField(default=0, ge=0, le=250, description="Incremented on every tool call")
    budget: int = PydanticField(default=200, ge=0, description="Available capital")
    cumulative_profit: int = PydanticField(default=0, description="Sum of all harvest revenues minus all costs")
    target_profit: int = PydanticField(default=10000, description="Win condition threshold")
    season_events: List[str] = PydanticField(default=[], description="Key events from the last season update")


class CropCircleState(BaseModel):
    """Top-level scenario model holding the complete simulation state."""
    farm: FarmState = PydanticField(default=FarmState(), description="Global simulation state")
    plots: Dict[str, Plot] = PydanticField(
        default={
            "field_01": Plot(field_id="field_01"),
            "field_02": Plot(field_id="field_02"),
            "field_03": Plot(field_id="field_03"),
            "field_04": Plot(field_id="field_04"),
        },
        description="Four farm plots keyed by field_id"
    )
    inventory: Inventory = PydanticField(default=Inventory(), description="Storage for purchased inputs")
    pest_population: PestPopulation = PydanticField(default=PestPopulation(), description="Hidden regional pest state")


DATABASE_SCHEMA = [CropRef, PestRef, Inventory, PestPopulation, Plot, FarmState, CropCircleState]


# =========================================================================
# Environment Class
# =========================================================================

class CropCircle:
    """A multi-season farm simulation environment.

    The agent manages four fields, planting crops, applying fertilizer and
    pesticide, and harvesting.  Hidden mechanics include rotation penalties,
    companion-planting synergies, pest lifecycles, and soil NPK dynamics.
    """

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        self.config = CropCircleState(**config)
    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_crop(self, crop_id: str) -> CropRef:
        """Look up a crop from the catalogue."""
        return CROP_CATALOGUE[crop_id]

    def _get_pest(self, pest_id: str) -> PestRef:
        """Look up a pest from the catalogue."""
        return PEST_CATALOGUE[pest_id]

    def _ensure_budget(self, cost: int) -> Optional[str]:
        """Check if budget is sufficient; return error msg if not, else None."""
        if self.config.farm.budget < cost:
            return "BUDGET EXHAUSTED."
        return None

    def _spend(self, amount: int) -> None:
        """Deduct budget (caller must have checked)."""
        self.config.farm.budget -= amount
        self.config.farm.cumulative_profit -= amount  # costs reduce profit

    def _auto_buy_seed(self, crop_id: str) -> Optional[str]:
        """Ensure at least 1 seed in inventory, auto-buying from budget."""
        inv = self.config.inventory
        if inv.seeds.get(crop_id, 0) >= 1:
            return None
        crop = self._get_crop(crop_id)
        err = self._ensure_budget(crop.seed_cost)
        if err:
            return f"Cannot afford {crop_id} seeds."
        self._spend(crop.seed_cost)
        inv.seeds[crop_id] = inv.seeds.get(crop_id, 0) + 1
        return None

    def _auto_buy_fertilizer(self, nutrient: str, amount: int) -> Optional[str]:
        """Auto-buy fertilizer units if inventory short; cost 2 per unit."""
        inv = self.config.inventory
        key = f"fertilizer_{nutrient}"
        current = getattr(inv, key)
        if current >= amount:
            return None
        needed = amount - current
        cost = needed * 2
        err = self._ensure_budget(cost)
        if err:
            return "BUDGET EXHAUSTED."
        self._spend(cost)
        setattr(inv, key, current + needed)
        return None

    def _auto_buy_pesticide(self) -> Optional[str]:
        """Ensure at least 1 pesticide in inventory; cost 15."""
        inv = self.config.inventory
        if inv.pesticide >= 1:
            return None
        err = self._ensure_budget(15)
        if err:
            return "BUDGET EXHAUSTED."
        self._spend(15)
        inv.pesticide += 1
        return None

    def _qualitative_soil(self, value: int) -> str:
        """Convert numeric soil value to qualitative category."""
        if value <= 20:
            return "depleted"
        elif value <= 40:
            return "low"
        elif value <= 60:
            return "moderate"
        elif value <= 80:
            return "adequate"
        else:
            return "rich"

    def _qualitative_pest(self, value: int) -> str:
        """Convert numeric pest level to qualitative category."""
        if value == 0:
            return "none"
        elif value <= 20:
            return "trace"
        elif value <= 40:
            return "light"
        elif value <= 60:
            return "moderate"
        elif value <= 80:
            return "heavy"
        else:
            return "severe"

    def _qualitative_health(self, ymult: float) -> str:
        """Crop health from yield_multiplier."""
        if ymult >= 1.3:
            return "thriving"
        elif ymult >= 1.0:
            return "healthy"
        elif ymult >= 0.7:
            return "stressed"
        else:
            return "struggling"

    def _get_companion_effect(self, main_crop: str, companion: str) -> Dict[str, float]:
        """Look up companion effect; returns dict with main_yield, pest_mod."""
        default = {"main_yield": 1.0, "pest_mod": 0}
        if main_crop in COMPANION_MATRIX and companion in COMPANION_MATRIX[main_crop]:
            return COMPANION_MATRIX[main_crop][companion]
        # Also check reverse (effects defined from the companion as main crop)
        if companion in COMPANION_MATRIX and main_crop in COMPANION_MATRIX[companion]:
            return COMPANION_MATRIX[companion][main_crop]
        return default

    def _compute_yield_multiplier(self, plot: Plot) -> Dict[str, object]:
        """Compute yield multiplier factors and return breakdown.

        Returns dict: {'total_multiplier': float, 'factors': [str, ...]}
        """
        mult = 1.0
        factors = []

        # 1. Soil fertility factor
        soil_avg = (plot.soil_n / 100.0 + plot.soil_p / 100.0 + plot.soil_k / 100.0) / 3.0

        # If any nutrient < 20, cap the multiplier at 0.5
        if plot.soil_n < 20 or plot.soil_p < 20 or plot.soil_k < 20:
            limiting_mult = min(0.5, soil_avg)
            mult *= limiting_mult
            factors.append("Soil: limiting nutrient")
        else:
            mult *= soil_avg
            factors.append(f"Soil: {self._qualitative_soil(int(soil_avg * 100))}")

        # 2. Rotation factor
        rh = plot.rotation_history  # most recent first
        if len(rh) >= 1 and plot.current_crop is not None:
            prev_crop_id = rh[0]
            prev_crop = self._get_crop(prev_crop_id)
            curr_crop = self._get_crop(plot.current_crop)

            if prev_crop.family == curr_crop.family:
                # Same family penalty - check how many consecutive
                same_count = 1
                for cid in rh[1:]:
                    if self._get_crop(cid).family == curr_crop.family:
                        same_count += 1
                    else:
                        break
                penalty_map = {1: 0.75, 2: 0.60, 3: 0.40}
                penalty = penalty_map.get(same_count, 0.40)
                mult *= penalty
                factors.append(f"Rotation: penalty (x{penalty})")
            elif prev_crop.type == "legume" and curr_crop.family == "grass":
                # Legume followed by grass = bonus
                mult *= 1.2
                factors.append("Rotation: bonus (x1.2)")
            else:
                factors.append("Rotation: neutral")

        # 3. Companion factor
        if plot.companion_crop is not None and plot.current_crop is not None:
            effect = self._get_companion_effect(plot.current_crop, plot.companion_crop)
            comp_mult = effect["main_yield"]
            if comp_mult != 1.0:
                if comp_mult > 1.0:
                    factors.append(f"Companion: bonus (x{comp_mult})")
                else:
                    factors.append(f"Companion: penalty (x{comp_mult})")
            mult *= comp_mult

        # 4. Pest factor
        if plot.pest_level > 0:
            pest_penalty = 1.0 - plot.pest_level / 200.0
            mult *= pest_penalty
            factors.append(f"Pest: penalty (x{pest_penalty:.2f})")
        else:
            factors.append("Pest: none")

        # Clamp
        mult = max(0.1, min(2.0, mult))
        return {"total_multiplier": mult, "factors": factors}

    def _add_resistance(self, pest_id: str) -> None:
        """Increase resistance for a pest species by 0.2, max 3.0."""
        pp = self.config.pest_population
        current = pp.resistance_level.get(pest_id, 1.0)
        new_val = min(3.0, current + 0.2)
        pp.resistance_level[pest_id] = new_val
    def _get_pest_life_stage(self, pest_id: str, field_pest_seasons: int) -> str:
        """Determine dominant life stage based on seasons since infestation.

        Season 1: eggs, Season 2: larvae, Season 3: adults, Season 4+: mixed.
        """
        if field_pest_seasons <= 1:
            return "egg"
        elif field_pest_seasons == 2:
            return "larva"
        elif field_pest_seasons == 3:
            return "adult"
        else:
            return "mixed"

    def _record_call(self) -> None:
        """Increment total_calls; check limit."""
        self.config.farm.total_calls += 1
        if self.config.farm.total_calls >= 250:
            self.config.farm.is_active = False

    def _check_bankruptcy(self) -> None:
        """If budget is 0, episode ends."""
        if self.config.farm.budget <= 0:
            self.config.farm.is_active = False

    def _get_or_init_pest(self, pest_id: str, plot: Plot) -> None:
        """Ensure pest is tracked in plot, regional, and infestation seasons."""
        pp = self.config.pest_population
        if pest_id not in pp.regional_pest_pressure:
            pp.regional_pest_pressure[pest_id] = 0
        if pest_id not in pp.resistance_level:
            pp.resistance_level[pest_id] = 1.0
        if pest_id not in pp.infestation_seasons:
            pp.infestation_seasons[pest_id] = 0
        if pest_id not in plot.pest_seasons:
            plot.pest_seasons[pest_id] = 0

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def survey_field(self, field_id: str) -> Union[dict, str]:
        """Return observable data for a single field.

        Args:
            field_id: Identifier of the field to survey (field_01..field_04).

        Returns:
            Dictionary with field state info, or error string if field_id invalid.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        p = self.config.plots[field_id]
        result = {
            "field_id": field_id,
            "current_crop": p.current_crop,
            "companion_crop": p.companion_crop,
            "growth_stage": p.growth_stage,
            "days_until_ready": p.days_until_ready,
            "soil_n": self._qualitative_soil(p.soil_n),
            "soil_p": self._qualitative_soil(p.soil_p),
            "soil_k": self._qualitative_soil(p.soil_k),
            "pest_level": self._qualitative_pest(p.pest_level),
        }
        if p.pest_level >= 10 and p.pest_species is not None:
            result["pest_species"] = p.pest_species
        else:
            result["pest_species"] = None

        # Crop health
        if p.current_crop is not None and p.growth_stage not in ("bare",):
            result["crop_health"] = self._qualitative_health(p.yield_multiplier)
        else:
            result["crop_health"] = None

        return result

    @tool
    def survey_farm(self) -> dict:
        """Return a summary of all fields plus global state.

        Returns:
            Dictionary with field summaries, season, year, budget, profit, events.
        """
        self._record_call()
        fields_summary = {}
        for fid, p in sorted(self.config.plots.items()):
            health = None
            if p.current_crop is not None and p.growth_stage not in ("bare",):
                health = self._qualitative_health(p.yield_multiplier)
            fields_summary[fid] = {
                "current_crop": p.current_crop,
                "companion_crop": p.companion_crop,
                "growth_stage": p.growth_stage,
                "days_until_ready": p.days_until_ready,
                "crop_health": health,
                "pest_level": self._qualitative_pest(p.pest_level),
                "pest_species": p.pest_species,
            }

        return {
            "fields": fields_summary,
            "current_season": SEASON_NAMES[self.config.farm.current_season],
            "current_season_index": self.config.farm.current_season,
            "current_year": self.config.farm.current_year,
            "budget": self.config.farm.budget,
            "cumulative_profit": self.config.farm.cumulative_profit,
            "season_events": self.config.farm.season_events,
            "total_calls": self.config.farm.total_calls,
            "is_active": self.config.farm.is_active,
        }

    @tool
    def order_soil_test(self, field_id: str) -> Union[dict, str]:
        """Order a laboratory soil analysis with semi-quantitative NPK bands.

        Args:
            field_id: Field to test.

        Returns:
            Dictionary with NPK band readings, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        err = self._ensure_budget(10)
        if err:
            return "BUDGET EXHAUSTED."
        self._spend(10)

        p = self.config.plots[field_id]

        def band(v: int) -> str:
            lower = (v // 10) * 10
            upper = min(lower + 10, 100)
            return f"{lower}-{upper}"

        return {
            "field_id": field_id,
            "nitrogen": f"N: {band(p.soil_n)}",
            "phosphorus": f"P: {band(p.soil_p)}",
            "potassium": f"K: {band(p.soil_k)}",
            "organic_matter": "moderate" if p.soil_n + p.soil_p + p.soil_k > 150 else "low",
        }

    @tool
    def plant_crop(self, field_id: str, crop_id: str,
                   companion_id: Optional[str] = None) -> Union[dict, str]:
        """Plant a crop in a field, optionally with a companion.

        Args:
            field_id: Field to plant in.
            crop_id: Crop to plant.
            companion_id: Optional companion crop.

        Returns:
            Confirmation dict, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        p = self.config.plots[field_id]

        # Precondition: field must be bare or ready
        if p.growth_stage not in ("bare", "ready"):
            return f"Field is not ready for planting — it contains {p.growth_stage}."

        # Precondition: season must be valid for crop
        if crop_id not in CROP_CATALOGUE:
            return f"Unknown crop: {crop_id}."
        crop = self._get_crop(crop_id)
        if self.config.farm.current_season not in crop.plant_seasons:
            season_name = SEASON_NAMES[self.config.farm.current_season]
            return f"{crop.name} cannot be planted in {season_name}."

        # Seed availability — pre-check all costs before any mutation
        companion_warning = None

        # Validate companion crop ID first (pure check, no mutation)
        if companion_id is not None:
            if companion_id not in CROP_CATALOGUE:
                return f"Unknown companion crop: {companion_id}."
            pair = (crop_id, companion_id)
            if pair in INCOMPATIBLE_PAIRS:
                companion_warning = f"Warning: {crop_id} and {companion_id} are incompatible — yield penalty at harvest."

        # Determine which seeds need auto-buying
        needs_main = self.config.inventory.seeds.get(crop_id, 0) < 1
        needs_comp = (companion_id is not None and
                      self.config.inventory.seeds.get(companion_id, 0) < 1)

        # Compute total seed cost for any auto-buys needed
        total_seed_cost = 0
        if needs_main:
            total_seed_cost += self._get_crop(crop_id).seed_cost
        if needs_comp:
            total_seed_cost += self._get_crop(companion_id).seed_cost

        # Check budget for all seeds at once
        if total_seed_cost > 0:
            err = self._ensure_budget(total_seed_cost)
            if err:
                return "BUDGET EXHAUSTED."

        # Now perform all purchases and deductions atomically
        if needs_main:
            self._spend(self._get_crop(crop_id).seed_cost)
            self.config.inventory.seeds[crop_id] = self.config.inventory.seeds.get(crop_id, 0) + 1

        if needs_comp:
            self._spend(self._get_crop(companion_id).seed_cost)
            self.config.inventory.seeds[companion_id] = self.config.inventory.seeds.get(companion_id, 0) + 1

        # Deduct seeds for planting
        self.config.inventory.seeds[crop_id] -= 1
        if companion_id is not None:
            self.config.inventory.seeds[companion_id] -= 1

        # Record rotation if replacing a crop
        old_crop = p.current_crop
        if old_crop is not None:
            p.rotation_history.insert(0, old_crop)
            if len(p.rotation_history) > 3:
                p.rotation_history = p.rotation_history[:3]

        if p.companion_crop is not None:
            p.companion_history.insert(0, p.companion_crop)
            if len(p.companion_history) > 3:
                p.companion_history = p.companion_history[:3]

        p.current_crop = crop_id
        p.companion_crop = companion_id
        p.growth_stage = "seedling"
        p.days_until_ready = crop.seasons_to_mature
        p.yield_multiplier = 1.0  # reset; recomputed at harvest

        result = {
            "field_id": field_id,
            "crop_planted": crop_id,
            "companion_planted": companion_id,
            "seed_cost": crop.seed_cost,
            "budget_remaining": self.config.farm.budget,
        }
        if companion_warning:
            result["warning"] = companion_warning

        return result

    @tool
    def apply_fertilizer(self, field_id: str, n_amount: int = 0,
                         p_amount: int = 0, k_amount: int = 0) -> Union[dict, str]:
        """Apply NPK fertilizer to a field.

        Args:
            field_id: Field to fertilize.
            n_amount: Units of nitrogen (0-30).
            p_amount: Units of phosphorus (0-30).
            k_amount: Units of potassium (0-30).

        Returns:
            Confirmation dict, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        # Auto-buy if needed — pre-check total cost before any mutation
        inv = self.config.inventory
        total_prebuy_cost = 0
        prebuy_plan = []  # (nutrient, needed_amount)

        for nutrient, amt in [("n", n_amount), ("p", p_amount), ("k", k_amount)]:
            if amt > 0:
                key = f"fertilizer_{nutrient}"
                current = getattr(inv, key)
                if current < amt:
                    needed = amt - current
                    total_prebuy_cost += needed * 2
                    prebuy_plan.append((nutrient, needed))

        if total_prebuy_cost > 0:
            err = self._ensure_budget(total_prebuy_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_prebuy_cost)
            for nutrient, needed in prebuy_plan:
                key = f"fertilizer_{nutrient}"
                setattr(inv, key, getattr(inv, key) + needed)

        p = self.config.plots[field_id]
        total_cost = 0

        def _apply_nutrient(soil_val: int, amount: int) -> int:
            """Apply `amount` units of nutrient, 50% efficiency above 80."""
            applied_count = 0
            for _ in range(amount):
                if soil_val >= 100:
                    break
                if soil_val > 80:
                    # 50% efficiency: every other unit adds a point
                    if applied_count % 2 == 0:
                        soil_val = min(100, soil_val + 1)
                else:
                    soil_val = min(100, soil_val + 1)
                applied_count += 1
            return soil_val

        # Apply N
        if n_amount > 0:
            inv.fertilizer_n -= n_amount
            p.soil_n = _apply_nutrient(p.soil_n, n_amount)
            total_cost += n_amount * 2

        # Apply P
        if p_amount > 0:
            inv.fertilizer_p -= p_amount
            p.soil_p = _apply_nutrient(p.soil_p, p_amount)
            total_cost += p_amount * 2

        # Apply K
        if k_amount > 0:
            inv.fertilizer_k -= k_amount
            p.soil_k = _apply_nutrient(p.soil_k, k_amount)
            total_cost += k_amount * 2

        return {
            "field_id": field_id,
            "n_applied": n_amount,
            "p_applied": p_amount,
            "k_applied": k_amount,
            "total_cost": total_cost,
            "budget_remaining": self.config.farm.budget,
        }

    @tool
    def apply_pesticide(self, field_id: str) -> Union[dict, str]:
        """Apply 1 unit of pesticide to a field.

        Args:
            field_id: Field to treat.

        Returns:
            Dict with qualitative outcome, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        p = self.config.plots[field_id]
        if p.pest_level == 0 or p.pest_species is None:
            return "No pest detected in this field."

        err = self._auto_buy_pesticide()
        if err:
            return err

        self.config.inventory.pesticide -= 1

        pest_id = p.pest_species
        pest = self._get_pest(pest_id)
        pp = self.config.pest_population

        # Determine life stage
        field_pest_seasons = p.pest_seasons.get(pest_id, 1)
        stage = self._get_pest_life_stage(pest_id, field_pest_seasons)

        # Stage multiplier
        weakness = pest.pesticide_weakness_stage
        if stage == weakness:
            stage_mult = 1.5
        elif stage == "mixed":
            stage_mult = 1.0
        else:
            stage_mult = 0.5

        # Resistance
        resistance = pp.resistance_level.get(pest_id, 1.0)

        # Base effectiveness: 30 points reduction
        reduction = int(30 * stage_mult / resistance)
        old_level = p.pest_level
        p.pest_level = max(0, p.pest_level - reduction)

        # Increase resistance
        self._add_resistance(pest_id)

        if pest_id not in pp.infestation_seasons:
            pp.infestation_seasons[pest_id] = 0

        # Qualitative outcome
        reduction_pct = (old_level - p.pest_level) / old_level * 100 if old_level > 0 else 0
        if reduction_pct >= 60:
            outcome = "Pest population decimated"
        elif reduction_pct >= 30:
            outcome = "Pest population reduced"
        else:
            outcome = "Pesticide had limited effect"

        return {
            "field_id": field_id,
            "pest_species": pest_id,
            "outcome": outcome,
            "pest_level_remaining": self._qualitative_pest(p.pest_level),
            "life_stage": stage,
            "budget_remaining": self.config.farm.budget,
        }

    @tool
    def advance_season(self, count: int = 1) -> Union[dict, str]:
        """Advance time by the specified number of seasons.

        Args:
            count: Number of seasons to advance (1-4).

        Returns:
            Dict with new season, year, and events, or error string.
        """
        self._record_call()
        if count < 1 or count > 4:
            return "Invalid count — must be between 1 and 4."

        all_events = []

        for _ in range(count):
            events = []
            season = self.config.farm.current_season
            year = self.config.farm.current_year

            # Process each plot
            for pid in ["field_01", "field_02", "field_03", "field_04"]:
                p = self.config.plots[pid]

                if p.current_crop is None:
                    continue

                crop = self._get_crop(p.current_crop)

                # 1. Growth: advance growth stage
                if p.growth_stage in ("seedling", "growing", "mature"):
                    if p.growth_stage == "seedling":
                        p.growth_stage = "growing"
                    elif p.growth_stage == "growing":
                        p.growth_stage = "mature"
                    if p.days_until_ready > 0:
                        p.days_until_ready -= 1
                        if p.days_until_ready == 0:
                            p.growth_stage = "ready"
                            events.append(f"{pid}: {crop.name} is ready for harvest")

                # 2. Legume N fixation (past seedling)
                if crop.n_fixation_rate > 0 and p.growth_stage not in ("bare", "seedling"):
                    p.soil_n = min(100, p.soil_n + crop.n_fixation_rate)

                # 3. Nutrient depletion (growing or later)
                if p.growth_stage in ("growing", "mature", "ready"):
                    p.soil_n = max(0, p.soil_n - crop.n_demand // 2)
                    p.soil_p = max(0, p.soil_p - crop.p_demand // 2)
                    p.soil_k = max(0, p.soil_k - crop.k_demand // 2)

                # 4. Pest dynamics
                for pest_id, attraction in crop.pest_attraction.items():
                    if attraction <= 0:
                        continue
                    pest = self._get_pest(pest_id)
                    self._get_or_init_pest(pest_id, p)
                    pp = self.config.pest_population

                    # Base increase: proliferation_rate * attraction_weight/100 * (1 + regional/100)
                    regional = pp.regional_pest_pressure.get(pest_id, 0)
                    effective_rate = pest.base_proliferation_rate * (attraction / 100.0)
                    increase = int(effective_rate * (1 + regional / 100.0))
                    if increase < 1:
                        increase = 1

                    # Companion pest_mod effect
                    if p.companion_crop is not None and p.current_crop is not None:
                        effect = self._get_companion_effect(p.current_crop, p.companion_crop)
                        pest_mod = effect.get("pest_mod", 0)
                        if pest_mod != 0:
                            increase = max(1, int(increase * (1 + pest_mod)))

                    p.pest_level = min(100, p.pest_level + increase)

                    # Track pest species
                    if p.pest_level > 0:
                        if p.pest_species is None:
                            p.pest_species = pest_id
                        p.pest_seasons[pest_id] = p.pest_seasons.get(pest_id, 0) + 1
                        pp.infestation_seasons[pest_id] = pp.infestation_seasons.get(pest_id, 0) + 1

                    if increase > 0 and p.pest_level > 20:
                        events.append(f"{pid}: {pest.name} infestation detected (level {self._qualitative_pest(p.pest_level)})")

            # Pest spread between adjacent fields
            plot_ids = ["field_01", "field_02", "field_03", "field_04"]
            for i in range(len(plot_ids) - 1):
                src = self.config.plots[plot_ids[i]]
                dst = self.config.plots[plot_ids[i + 1]]
                if src.pest_level > 0 and src.pest_species is not None:
                    spread = int(src.pest_level * 0.10)
                    if spread > 0:
                        dst.pest_level = min(100, dst.pest_level + spread)
                        if dst.pest_species is None:
                            dst.pest_species = src.pest_species
                        self._get_or_init_pest(src.pest_species, dst)
                        if dst.pest_seasons.get(src.pest_species, 0) == 0:
                            dst.pest_seasons[src.pest_species] = 1

            # Regional pest pressure feedback: any field with pest_level > 50 contributes
            for pid in plot_ids:
                p = self.config.plots[pid]
                if p.pest_level > 50 and p.pest_species is not None:
                    pp = self.config.pest_population
                    current = pp.regional_pest_pressure.get(p.pest_species, 0)
                    pp.regional_pest_pressure[p.pest_species] = min(100, current + 2)

            # 5. Winter (season == 3) special handling
            if season == 3:
                for pid in ["field_01", "field_02", "field_03", "field_04"]:
                    p = self.config.plots[pid]
                    if p.current_crop is None:
                        continue
                    crop = self._get_crop(p.current_crop)

                    if p.growth_stage == "ready":
                        # Auto-harvest at 50% yield
                        mult_info = self._compute_yield_multiplier(p)
                        mult = mult_info["total_multiplier"] * 0.5
                        yield_units = int(crop.base_yield_units * mult)
                        if yield_units > 0:
                            inv = self.config.inventory
                            inv.harvested_crops[crop.crop_id] = inv.harvested_crops.get(crop.crop_id, 0) + yield_units
                            events.append(f"{pid}: {crop.name} auto-harvested (winter) — {yield_units} units (50% winter yield)")
                        # Deplete soil
                        p.soil_n = max(0, p.soil_n - crop.n_demand)
                        p.soil_p = max(0, p.soil_p - crop.p_demand)
                        p.soil_k = max(0, p.soil_k - crop.k_demand)
                        # Record rotation
                        if p.current_crop is not None:
                            p.rotation_history.insert(0, p.current_crop)
                            if len(p.rotation_history) > 3:
                                p.rotation_history = p.rotation_history[:3]
                        if p.companion_crop is not None:
                            p.companion_history.insert(0, p.companion_crop)
                            if len(p.companion_history) > 3:
                                p.companion_history = p.companion_history[:3]
                        # Reset field
                        p.current_crop = None
                        p.companion_crop = None
                        p.growth_stage = "bare"
                        p.days_until_ready = 0
                        p.yield_multiplier = 1.0

                    elif p.growth_stage in ("seedling", "growing", "mature"):
                        # Non-hardy crops die in winter
                        events.append(f"{pid}: {crop.name} died (winter kill)")
                        if p.current_crop is not None:
                            p.rotation_history.insert(0, p.current_crop)
                            if len(p.rotation_history) > 3:
                                p.rotation_history = p.rotation_history[:3]
                        if p.companion_crop is not None:
                            p.companion_history.insert(0, p.companion_crop)
                            if len(p.companion_history) > 3:
                                p.companion_history = p.companion_history[:3]
                        p.current_crop = None
                        p.companion_crop = None
                        p.growth_stage = "bare"
                        p.days_until_ready = 0
                        p.yield_multiplier = 1.0

                # Soil regeneration (winter fallow effect)
                for pid in ["field_01", "field_02", "field_03", "field_04"]:
                    p = self.config.plots[pid]
                    p.soil_n = min(100, p.soil_n + 3)
                    p.soil_p = min(100, p.soil_p + 3)
                    p.soil_k = min(100, p.soil_k + 3)

                # Pest overwintering: regional pest pressure decays by 30%
                pp = self.config.pest_population
                for pest_id in list(pp.regional_pest_pressure.keys()):
                    pp.regional_pest_pressure[pest_id] = max(0, int(pp.regional_pest_pressure[pest_id] * 0.7))

                # Pest levels in fields decay in winter
                for pid in ["field_01", "field_02", "field_03", "field_04"]:
                    p = self.config.plots[pid]
                    if p.pest_level > 0:
                        p.pest_level = max(0, int(p.pest_level * 0.5))
                        if p.pest_level == 0:
                            p.pest_species = None

            # 6. Advance season
            if season < 3:
                self.config.farm.current_season = season + 1
            else:
                # Wrap to Spring, increment year
                self.config.farm.current_season = 0
                self.config.farm.current_year += 1
                # Annual subsidy
                self.config.farm.budget += 50
                events.append(f"Annual subsidy: +50 budget (new budget: {self.config.farm.budget})")

            # Update for next iteration
            season = self.config.farm.current_season
            all_events.extend(events)

        # Store events
        self.config.farm.season_events = all_events

        # Check bankruptcy after any budget changes
        self._check_bankruptcy()

        return {
            "current_season": SEASON_NAMES[self.config.farm.current_season],
            "current_season_index": self.config.farm.current_season,
            "current_year": self.config.farm.current_year,
            "events": all_events,
            "budget": self.config.farm.budget,
        }

    @tool
    def harvest_field(self, field_id: str) -> Union[dict, str]:
        """Harvest a field that has reached the 'ready' stage.

        Args:
            field_id: Field to harvest.

        Returns:
            Dict with harvest summary, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        p = self.config.plots[field_id]
        if p.growth_stage != "ready":
            return "Field is not ready for harvest."

        if p.current_crop is None:
            return "Nothing to harvest."

        crop = self._get_crop(p.current_crop)

        # Compute yield multiplier BEFORE recording rotation
        mult_info = self._compute_yield_multiplier(p)
        mult = mult_info["total_multiplier"]
        factors = mult_info["factors"]

        yield_units = int(crop.base_yield_units * mult)
        revenue_value = yield_units * crop.base_yield_value

        # Add to inventory
        inv = self.config.inventory
        inv.harvested_crops[crop.crop_id] = inv.harvested_crops.get(crop.crop_id, 0) + yield_units

        # Deplete soil NPK
        p.soil_n = max(0, p.soil_n - crop.n_demand)
        p.soil_p = max(0, p.soil_p - crop.p_demand)
        p.soil_k = max(0, p.soil_k - crop.k_demand)

        # Record rotation history (after computing multiplier)
        p.rotation_history.insert(0, p.current_crop)
        if len(p.rotation_history) > 3:
            p.rotation_history = p.rotation_history[:3]

        if p.companion_crop is not None:
            p.companion_history.insert(0, p.companion_crop)
            if len(p.companion_history) > 3:
                p.companion_history = p.companion_history[:3]

        # Reset field
        harvested_crop = p.current_crop
        harvested_companion = p.companion_crop
        p.current_crop = None
        p.companion_crop = None
        p.growth_stage = "bare"
        p.days_until_ready = 0
        p.yield_multiplier = mult

        return {
            "field_id": field_id,
            "crop_harvested": harvested_crop,
            "companion": harvested_companion,
            "yield_units": yield_units,
            "revenue_value": revenue_value,
            "yield_multiplier": round(mult, 2),
            "factors": list(factors),
            "budget": self.config.farm.budget,
        }

    @tool
    def sell_crop(self, crop_id: str, quantity: int) -> Union[dict, str]:
        """Sell a harvested crop from inventory.

        Args:
            crop_id: Crop to sell.
            quantity: Units to sell.

        Returns:
            Confirmation with total revenue, or error string.
        """
        self._record_call()
        inv = self.config.inventory
        available = inv.harvested_crops.get(crop_id, 0)
        if available < quantity:
            return f"Not enough {crop_id} in storage. Available: {available}, requested: {quantity}."

        if crop_id not in CROP_CATALOGUE:
            return f"Unknown crop: {crop_id}."

        crop = self._get_crop(crop_id)
        revenue = quantity * crop.base_yield_value
        inv.harvested_crops[crop_id] -= quantity
        if inv.harvested_crops[crop_id] <= 0:
            del inv.harvested_crops[crop_id]

        self.config.farm.budget += revenue
        self.config.farm.cumulative_profit += revenue

        return {
            "crop_sold": crop_id,
            "quantity": quantity,
            "total_revenue": revenue,
            "budget": self.config.farm.budget,
            "cumulative_profit": self.config.farm.cumulative_profit,
        }

    @tool
    def buy_supplies(self, item: str, quantity: int) -> Union[dict, str]:
        """Purchase supplies and add to inventory.

        Args:
            item: Item to buy. Format: 'seeds_<crop_id>', 'fertilizer_n',
                  'fertilizer_p', 'fertilizer_k', or 'pesticide'.
            quantity: Number of units (1-50).

        Returns:
            Confirmation with total cost, or error string.
        """
        self._record_call()
        if quantity < 1 or quantity > 50:
            return "Quantity must be between 1 and 50."

        total_cost = 0

        if item.startswith("seeds_"):
            crop_id = item[6:]
            if crop_id not in CROP_CATALOGUE:
                return f"Unknown crop: {crop_id}."
            crop = self._get_crop(crop_id)
            total_cost = crop.seed_cost * quantity
            err = self._ensure_budget(total_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_cost)
            inv = self.config.inventory
            inv.seeds[crop_id] = inv.seeds.get(crop_id, 0) + quantity
            return {
                "item": item,
                "quantity": quantity,
                "total_cost": total_cost,
                "budget": self.config.farm.budget,
            }

        elif item == "fertilizer_n":
            total_cost = 2 * quantity
            err = self._ensure_budget(total_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_cost)
            self.config.inventory.fertilizer_n += quantity

        elif item == "fertilizer_p":
            total_cost = 2 * quantity
            err = self._ensure_budget(total_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_cost)
            self.config.inventory.fertilizer_p += quantity

        elif item == "fertilizer_k":
            total_cost = 2 * quantity
            err = self._ensure_budget(total_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_cost)
            self.config.inventory.fertilizer_k += quantity

        elif item == "pesticide":
            total_cost = 15 * quantity
            err = self._ensure_budget(total_cost)
            if err:
                return "BUDGET EXHAUSTED."
            self._spend(total_cost)
            self.config.inventory.pesticide += quantity

        else:
            return f"Unknown item: {item}. Use 'seeds_<crop_id>', 'fertilizer_n', 'fertilizer_p', 'fertilizer_k', or 'pesticide'."

        return {
            "item": item,
            "quantity": quantity,
            "total_cost": total_cost,
            "budget": self.config.farm.budget,
        }

    @tool
    def inspect_pest_lifecycle(self, field_id: str) -> Union[dict, str]:
        """Return a report on the pest population's current life stage distribution.

        Args:
            field_id: Field to inspect.

        Returns:
            Dict with stage distribution and trend, or error string.
        """
        self._record_call()
        if field_id not in self.config.plots:
            return "Unknown field."

        p = self.config.plots[field_id]
        if p.pest_level == 0 or p.pest_species is None:
            return "No pest population detected."

        err = self._ensure_budget(8)
        if err:
            return "BUDGET EXHAUSTED."
        self._spend(8)

        pest_id = p.pest_species
        field_pest_seasons = p.pest_seasons.get(pest_id, 1)
        stage = self._get_pest_life_stage(pest_id, field_pest_seasons)

        stage_desc = {
            "egg": "Mostly eggs with few larvae",
            "larva": "Predominantly larvae",
            "adult": "Predominantly adults",
            "mixed": "Mixed stages — eggs, larvae, and adults present",
        }

        # Trend based on regional pest pressure
        pp = self.config.pest_population
        regional = pp.regional_pest_pressure.get(pest_id, 0)
        if regional > 50:
            trend = "growing"
        elif regional > 20:
            trend = "stable"
        else:
            trend = "declining"

        return {
            "field_id": field_id,
            "pest_species": pest_id,
            "stage_description": stage_desc.get(stage, "Unknown stage"),
            "trend": trend,
            "pest_level": self._qualitative_pest(p.pest_level),
        }

    @tool
    def submit_balance(self) -> Union[str, dict]:
        """Check win condition.

        Returns:
            Success dict if cumulative_profit >= target, otherwise shortfall msg.
        """
        self._record_call()
        if self.config.farm.cumulative_profit >= self.config.farm.target_profit and self.config.farm.budget > 0:
            self.config.farm.is_active = False
            return {
                "success": True,
                "cumulative_profit": self.config.farm.cumulative_profit,
                "target": self.config.farm.target_profit,
                "message": "Congratulations! You have reached the profit target!",
            }
        else:
            shortfall = self.config.farm.target_profit - self.config.farm.cumulative_profit
            return f"Not yet — cumulative profit is {self.config.farm.cumulative_profit}, need {self.config.farm.target_profit} (shortfall: {shortfall})."


TOOL_CLASS = CropCircle
