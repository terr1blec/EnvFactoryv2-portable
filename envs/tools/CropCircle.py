"""
CropCircle — A Multi-Season Farm Rotation Simulation

A turn-based small-farm simulation where the agent manages four fields
across Spring, Summer, Fall, and Winter seasons.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field as PydanticField
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference Data — immutable catalogues
# ---------------------------------------------------------------------------

CROP_CATALOGUE: Dict[str, Dict[str, Any]] = {
    "corn": {
        "crop_id": "corn",
        "name": "Corn",
        "family": "grass",
        "type": "grain",
        "seasons_to_mature": 2,
        "plant_seasons": [0, 1],
        "base_yield_value": 8,
        "base_yield_units": 20,
        "seed_cost": 15,
        "n_demand": 18,
        "p_demand": 8,
        "k_demand": 6,
        "n_fixation_rate": 0,
        "pest_attraction": {"corn_earworm": 80},
    },
    "wheat": {
        "crop_id": "wheat",
        "name": "Wheat",
        "family": "grass",
        "type": "grain",
        "seasons_to_mature": 2,
        "plant_seasons": [1, 2],
        "base_yield_value": 6,
        "base_yield_units": 18,
        "seed_cost": 10,
        "n_demand": 14,
        "p_demand": 6,
        "k_demand": 5,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    "soybean": {
        "crop_id": "soybean",
        "name": "Soybean",
        "family": "legume",
        "type": "legume",
        "seasons_to_mature": 2,
        "plant_seasons": [0],
        "base_yield_value": 7,
        "base_yield_units": 14,
        "seed_cost": 12,
        "n_demand": 4,
        "p_demand": 5,
        "k_demand": 8,
        "n_fixation_rate": 10,
        "pest_attraction": {"aphid": 30},
    },
    "beans": {
        "crop_id": "beans",
        "name": "Beans",
        "family": "legume",
        "type": "legume",
        "seasons_to_mature": 1,
        "plant_seasons": [0, 1],
        "base_yield_value": 5,
        "base_yield_units": 10,
        "seed_cost": 8,
        "n_demand": 3,
        "p_demand": 4,
        "k_demand": 6,
        "n_fixation_rate": 8,
        "pest_attraction": {"aphid": 40},
    },
    "tomato": {
        "crop_id": "tomato",
        "name": "Tomato",
        "family": "solanaceae",
        "type": "vegetable",
        "seasons_to_mature": 2,
        "plant_seasons": [0],
        "base_yield_value": 12,
        "base_yield_units": 12,
        "seed_cost": 20,
        "n_demand": 12,
        "p_demand": 6,
        "k_demand": 15,
        "n_fixation_rate": 0,
        "pest_attraction": {"hornworm": 90},
    },
    "potato": {
        "crop_id": "potato",
        "name": "Potato",
        "family": "solanaceae",
        "type": "root",
        "seasons_to_mature": 2,
        "plant_seasons": [0],
        "base_yield_value": 7,
        "base_yield_units": 18,
        "seed_cost": 15,
        "n_demand": 10,
        "p_demand": 5,
        "k_demand": 20,
        "n_fixation_rate": 0,
        "pest_attraction": {"beetle": 85},
    },
    "carrot": {
        "crop_id": "carrot",
        "name": "Carrot",
        "family": "root",
        "type": "root",
        "seasons_to_mature": 1,
        "plant_seasons": [0, 1],
        "base_yield_value": 4,
        "base_yield_units": 12,
        "seed_cost": 6,
        "n_demand": 6,
        "p_demand": 4,
        "k_demand": 10,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    "cabbage": {
        "crop_id": "cabbage",
        "name": "Cabbage",
        "family": "brassica",
        "type": "vegetable",
        "seasons_to_mature": 2,
        "plant_seasons": [0, 2],
        "base_yield_value": 6,
        "base_yield_units": 14,
        "seed_cost": 10,
        "n_demand": 10,
        "p_demand": 5,
        "k_demand": 8,
        "n_fixation_rate": 0,
        "pest_attraction": {"cabbage_worm": 75},
    },
    # Companion-only crops
    "squash": {
        "crop_id": "squash",
        "name": "Squash",
        "family": "cucurbit",
        "type": "vegetable",
        "seasons_to_mature": 2,
        "plant_seasons": [0, 1],
        "base_yield_value": 0,
        "base_yield_units": 0,
        "seed_cost": 8,
        "n_demand": 8,
        "p_demand": 4,
        "k_demand": 6,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    "basil": {
        "crop_id": "basil",
        "name": "Basil",
        "family": "herb",
        "type": "vegetable",
        "seasons_to_mature": 1,
        "plant_seasons": [0, 1],
        "base_yield_value": 0,
        "base_yield_units": 0,
        "seed_cost": 5,
        "n_demand": 4,
        "p_demand": 2,
        "k_demand": 3,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    "dill": {
        "crop_id": "dill",
        "name": "Dill",
        "family": "herb",
        "type": "vegetable",
        "seasons_to_mature": 1,
        "plant_seasons": [0, 1, 2],
        "base_yield_value": 0,
        "base_yield_units": 0,
        "seed_cost": 5,
        "n_demand": 3,
        "p_demand": 2,
        "k_demand": 2,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    "sunflower": {
        "crop_id": "sunflower",
        "name": "Sunflower",
        "family": "other",
        "type": "grain",
        "seasons_to_mature": 2,
        "plant_seasons": [0],
        "base_yield_value": 0,
        "base_yield_units": 0,
        "seed_cost": 10,
        "n_demand": 12,
        "p_demand": 6,
        "k_demand": 8,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
    # 3-season crop to reach the "mature" growth stage
    "pumpkin": {
        "crop_id": "pumpkin",
        "name": "Pumpkin",
        "family": "cucurbit",
        "type": "vegetable",
        "seasons_to_mature": 3,
        "plant_seasons": [0],
        "base_yield_value": 9,
        "base_yield_units": 16,
        "seed_cost": 14,
        "n_demand": 16,
        "p_demand": 7,
        "k_demand": 12,
        "n_fixation_rate": 0,
        "pest_attraction": {},
    },
}

PEST_CATALOGUE: Dict[str, Dict[str, Any]] = {
    "corn_earworm": {
        "pest_id": "corn_earworm",
        "name": "Corn Earworm",
        "preferred_families": ["grass"],
        "base_proliferation_rate": 8,
        "pesticide_weakness_stage": "larva",
    },
    "hornworm": {
        "pest_id": "hornworm",
        "name": "Tomato Hornworm",
        "preferred_families": ["solanaceae"],
        "base_proliferation_rate": 7,
        "pesticide_weakness_stage": "larva",
    },
    "beetle": {
        "pest_id": "beetle",
        "name": "Colorado Potato Beetle",
        "preferred_families": ["solanaceae"],
        "base_proliferation_rate": 6,
        "pesticide_weakness_stage": "larva",
    },
    "cabbage_worm": {
        "pest_id": "cabbage_worm",
        "name": "Cabbage Worm",
        "preferred_families": ["brassica"],
        "base_proliferation_rate": 5,
        "pesticide_weakness_stage": "larva",
    },
    "aphid": {
        "pest_id": "aphid",
        "name": "Aphid",
        "preferred_families": ["legume"],
        "base_proliferation_rate": 4,
        "pesticide_weakness_stage": "adult",
    },
}

# Companion planting synergy matrix.
COMPANION_MATRIX: Dict[tuple, Dict[str, float]] = {
    ("corn", "beans"): {"main_yield": 1.15},
    ("corn", "squash"): {"main_yield": 1.10},
    ("corn", "sunflower"): {"main_yield": 0.90},
    ("tomato", "basil"): {"pest_tomato": -0.30},
    ("tomato", "carrot"): {"main_yield": 1.10},
    ("tomato", "potato"): {"pest_both": 0.30},
    ("potato", "beans"): {"main_yield": 1.10},
    ("potato", "corn"): {"main_yield": 0.90},
    ("cabbage", "dill"): {"pest_cabbage": -0.20},
    ("cabbage", "carrot"): {"main_yield": 1.10},
    ("beans", "squash"): {"main_yield": 1.10},
    ("beans", "sunflower"): {"main_yield": 0.90},
    ("carrot", "tomato"): {"main_yield": 1.10},
}

SEASON_NAMES = ["Spring", "Summer", "Fall", "Winter"]

# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class Crop(BaseModel):
    """Reference data for a crop type (immutable catalogue)."""

    crop_id: str = PydanticField(..., description="Unique crop identifier")
    name: str = PydanticField(..., description="Human-readable name")
    family: str = PydanticField(..., description="Crop family")
    type: str = PydanticField(..., description="General category")
    seasons_to_mature: int = PydanticField(..., ge=1, le=3, description="Seasons from planting to harvest-ready")
    plant_seasons: List[int] = PydanticField(..., description="Seasons when plantable: subset of [0,1,2]")
    base_yield_value: int = PydanticField(..., ge=0, description="Revenue units per unit yield")
    base_yield_units: int = PydanticField(..., ge=0, description="Base quantity harvested from one field-season")
    seed_cost: int = PydanticField(..., ge=0, description="Budget cost per seed packet")
    n_demand: int = PydanticField(..., ge=0, le=30, description="N depletion per harvest")
    p_demand: int = PydanticField(..., ge=0, le=15, description="P depletion per harvest")
    k_demand: int = PydanticField(..., ge=0, le=20, description="K depletion per harvest")
    n_fixation_rate: int = PydanticField(..., ge=0, le=15, description="N added to soil/season if legume past seedling")
    pest_attraction: Dict[str, int] = PydanticField(default={}, description="Maps pest_id to attraction weight")


class Pest(BaseModel):
    """Reference data for a pest species (immutable catalogue)."""

    pest_id: str = PydanticField(..., description="Unique pest identifier")
    name: str = PydanticField(..., description="Human-readable name")
    preferred_families: List[str] = PydanticField(..., description="Crop families this pest targets")
    base_proliferation_rate: float = PydanticField(..., ge=0, description="Pest_level increase per season on host crop")
    pesticide_weakness_stage: str = PydanticField(..., description="Stage where pesticide is most effective")


class FieldPlot(BaseModel):
    """One of four farm plots."""

    field_id: str = PydanticField(..., pattern=r"^field_0[1-4]$", description="Unique field identifier")
    current_crop: Optional[str] = PydanticField(default=None, description="Currently planted crop id or null")
    companion_crop: Optional[str] = PydanticField(default=None, description="Companion crop id or null")
    growth_stage: str = PydanticField(default="bare", description="Growth stage: bare/seedling/growing/mature/ready")
    days_until_ready: int = PydanticField(default=0, ge=0, le=3, description="Seasons remaining until harvest-ready")
    soil_n: int = PydanticField(default=50, ge=0, le=100, description="Soil nitrogen level 0-100")
    soil_p: int = PydanticField(default=50, ge=0, le=100, description="Soil phosphorus level 0-100")
    soil_k: int = PydanticField(default=50, ge=0, le=100, description="Soil potassium level 0-100")
    pest_level: int = PydanticField(default=0, ge=0, le=100, description="Pest infestation intensity 0-100")
    pest_species: Optional[str] = PydanticField(default=None, description="Dominant pest species if pest_level > 10")
    rotation_history: List[str] = PydanticField(default=[], description="Last 4 crops planted, most recent first")
    yield_multiplier: float = PydanticField(default=1.0, ge=0.1, le=2.0, description="Computed multiplier at harvest")


class Inventory(BaseModel):
    """Storage for purchased inputs."""

    seeds: Dict[str, int] = PydanticField(default={}, description="Maps crop_id to seed packet count")
    fertilizer_n: int = PydanticField(default=0, ge=0, description="Units of nitrogen fertilizer")
    fertilizer_p: int = PydanticField(default=0, ge=0, description="Units of phosphorus fertilizer")
    fertilizer_k: int = PydanticField(default=0, ge=0, description="Units of potassium fertilizer")
    pesticide: int = PydanticField(default=0, ge=0, description="Units of broad-spectrum pesticide")
    harvested_crops: Dict[str, int] = PydanticField(default={}, description="Maps crop_id to harvested units not yet sold")


class PestPopulation(BaseModel):
    """Hidden regional pest state."""

    regional_pest_pressure: Dict[str, int] = PydanticField(
        default={}, description="Maps pest_id to baseline pressure 0-100"
    )
    resistance_level: Dict[str, float] = PydanticField(
        default={}, description="Maps pest_id to resistance multiplier, starts at 1.0"
    )


class FarmState(BaseModel):
    """Global simulation state — the top-level scenario model."""

    current_season: int = PydanticField(default=0, ge=0, le=3, description="0=Spring, 1=Summer, 2=Fall, 3=Winter")
    current_year: int = PydanticField(default=1, ge=1, description="Current year")
    is_active: bool = PydanticField(default=True, description="True while episode is active")
    total_calls: int = PydanticField(default=0, ge=0, le=250, description="Total tool calls made")
    budget: int = PydanticField(default=300, ge=0, description="Available budget")
    cumulative_profit: int = PydanticField(default=0, description="Sum of all harvest revenues minus costs")
    target_profit: int = PydanticField(default=5000, description="Win condition threshold (profit >= target AND budget > 0)")
    season_events: List[str] = PydanticField(default=[], description="Key events from last season update")
    pest_resistance_log: Dict[str, float] = PydanticField(
        default={}, description="Maps pest species to current resistance multiplier"
    )
    fields: Dict[str, FieldPlot] = PydanticField(
        default={
            "field_01": FieldPlot(field_id="field_01"),
            "field_02": FieldPlot(field_id="field_02"),
            "field_03": FieldPlot(field_id="field_03"),
            "field_04": FieldPlot(field_id="field_04"),
        },
        description="The four farm fields",
    )
    inventory: Inventory = PydanticField(default=Inventory(), description="Inventory of supplies")
    pest_population: PestPopulation = PydanticField(default=PestPopulation(), description="Hidden regional pest state")


DATABASE_SCHEMA = [Crop, Pest, FieldPlot, Inventory, PestPopulation, FarmState]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class CropCircle:
    """Multi-season farm rotation simulation environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FarmState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_crop(self, crop_id: str) -> dict:
        """Look up crop reference data by ID."""
        return CROP_CATALOGUE[crop_id]

    def _get_pest(self, pest_id: str) -> dict:
        """Look up pest reference data by ID."""
        return PEST_CATALOGUE[pest_id]

    def _ensure_pest_pressure(self, pest_id: str):
        """Initialise regional pressure and resistance for a pest if absent."""
        pp = self.config.pest_population
        if pest_id not in pp.regional_pest_pressure:
            pp.regional_pest_pressure[pest_id] = 0
        if pest_id not in pp.resistance_level:
            pp.resistance_level[pest_id] = 1.0

    def _soil_band(self, value: int) -> str:
        """Convert numeric soil value to qualitative band."""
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

    def _pest_band(self, value: int) -> str:
        """Convert numeric pest level to qualitative band."""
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

    def _health_note(self, value: float) -> str:
        """Convert yield_multiplier to qualitative health note."""
        if value >= 1.3:
            return "thriving"
        elif value >= 1.0:
            return "healthy"
        elif value >= 0.7:
            return "stressed"
        else:
            return "struggling"

    def _record_call(self):
        """Increment total_calls and check call-limit exhaustion."""
        self.config.total_calls += 1
        if self.config.total_calls >= 250:
            self.config.is_active = False

    def _check_bankruptcy(self):
        """Set is_active=False if budget <= 0 and no pending harvest."""
        if self.config.budget <= 0:
            has_pending_harvest = any(
                f.growth_stage == "ready" for f in self.config.fields.values()
            )
            if not has_pending_harvest:
                self.config.is_active = False

    def _resolve_seed(self, crop_id: str) -> int:
        """Ensure 1 seed of crop_id is available; auto-buy if needed.
        Returns the cost incurred (0 if from inventory, seed_cost if bought),
        or -1 if cannot afford."""
        inv = self.config.inventory
        crop = self._get_crop(crop_id)
        cost = crop["seed_cost"]

        if inv.seeds.get(crop_id, 0) >= 1:
            inv.seeds[crop_id] -= 1
            return 0
        else:
            if self.config.budget < cost:
                return -1
            self.config.budget -= cost
            self.config.cumulative_profit -= cost
            return cost

    def _resolve_fertilizer_unit(self, ftype: str) -> int:
        """Ensure 1 unit of fertilizer type is available; auto-buy if needed.
        Returns cost (0 from inventory, 2 if bought), or -1 if cannot afford."""
        inv = self.config.inventory
        attr_map = {"n": "fertilizer_n", "p": "fertilizer_p", "k": "fertilizer_k"}
        attr = attr_map[ftype]
        current = getattr(inv, attr)
        if current >= 1:
            setattr(inv, attr, current - 1)
            return 0
        else:
            if self.config.budget < 2:
                return -1
            self.config.budget -= 2
            self.config.cumulative_profit -= 2
            return 2

    def _resolve_pesticide(self) -> int:
        """Ensure 1 unit pesticide available; auto-buy if needed.
        Returns cost (0 from inventory, 15 if bought), or -1 if cannot afford."""
        inv = self.config.inventory
        if inv.pesticide >= 1:
            inv.pesticide -= 1
            return 0
        else:
            if self.config.budget < 15:
                return -1
            self.config.budget -= 15
            self.config.cumulative_profit -= 15
            return 15

    def _get_companion_effect(self, main_crop: str, companion: str) -> Dict[str, float]:
        """Get companion planting effects. Returns dict with effect keys.
        Returns empty dict if pair is neutral (no effect)."""
        return COMPANION_MATRIX.get((main_crop, companion), {})

    def _get_pest_stage_distribution(self, field: FieldPlot) -> str:
        """Get qualitative description of pest life stage distribution."""
        pest_id = field.pest_species
        if not pest_id:
            return "No pest population"

        key = f"infest_season:{field.field_id}:{pest_id}"
        season_count = self.config.pest_resistance_log.get(key, 0)

        # Stage progression:
        # 0-1 → eggs dominate, 2 → larvae, 3 → adults, 4+ → mixed
        stage_idx = min(int(season_count), 4)

        if stage_idx <= 1:
            return "Mostly eggs with some larvae"
        elif stage_idx == 2:
            return "Predominantly larvae"
        elif stage_idx == 3:
            return "Predominantly adults"
        else:
            return "Mixed stages with all life phases present"

    def _get_pest_trend(self, field: FieldPlot) -> str:
        """Determine if pest population is growing, stable, or declining."""
        pest_level = field.pest_level
        if pest_level >= 60:
            return "growing"
        elif pest_level >= 20:
            return "stable"
        else:
            return "declining"

    def _infestation_stage_multiplier(self, field: FieldPlot) -> float:
        """Determine the stage multiplier for pesticide effectiveness."""
        pest_id = field.pest_species
        if not pest_id:
            return 1.0

        pest_data = self._get_pest(pest_id)
        weakness_stage = pest_data["pesticide_weakness_stage"]

        key = f"infest_season:{field.field_id}:{pest_id}"
        season_count = self.config.pest_resistance_log.get(key, 0)

        if season_count <= 1:
            current_stage = "egg"
        elif season_count == 2:
            current_stage = "larva"
        elif season_count == 3:
            current_stage = "adult"
        else:
            current_stage = "mixed"

        if current_stage == weakness_stage:
            return 3.0
        elif current_stage == "egg":
            return 2.0
        elif current_stage == "adult":
            return 0.5
        else:
            return 1.0

    def _compute_yield_multiplier(self, field: FieldPlot) -> dict:
        """Compute yield multiplier and breakdown factors at harvest time.

        Returns dict with 'multiplier', 'soil_label', 'rotation_label',
        'rotation_factor', 'companion_label', 'companion_factor',
        'pest_label', 'pest_factor'.
        """
        crop_id = field.current_crop
        if not crop_id:
            return {"multiplier": 1.0}

        crop_data = self._get_crop(crop_id)

        # --- Soil fertility factor ---
        soil_avg = (field.soil_n / 100.0 + field.soil_p / 100.0 + field.soil_k / 100.0) / 3.0
        soil_factor = soil_avg

        limiting = field.soil_n < 20 or field.soil_p < 20 or field.soil_k < 20
        if limiting:
            soil_factor = min(soil_factor, 0.5)

        soil_label = "Soil: fertile" if soil_factor > 0.7 else "Soil: depleted"

        # --- Rotation factor ---
        rotation_factor = 1.0
        rotation_label = "Rotation: neutral"

        if len(field.rotation_history) >= 2:
            prev_crop_id = field.rotation_history[1]
            prev_crop = self._get_crop(prev_crop_id)
            current_family = crop_data["family"]

            if prev_crop["family"] == current_family:
                # Count consecutive same-family in history (up to 4)
                same_count = 0
                for hist_crop_id in field.rotation_history:
                    if self._get_crop(hist_crop_id)["family"] == current_family:
                        same_count += 1
                    else:
                        break
                if same_count >= 4:
                    rotation_factor = 0.4
                elif same_count >= 3:
                    rotation_factor = 0.6
                else:
                    rotation_factor = 0.75
                rotation_label = "Rotation: penalty"
            elif prev_crop["family"] == "legume" and current_family == "grass":
                rotation_factor = 1.2
                rotation_label = "Rotation: bonus"

        # --- Companion factor ---
        companion_factor = 1.0
        companion_label = "Companion: none"

        if field.companion_crop:
            effect = self._get_companion_effect(crop_id, field.companion_crop)
            main_yield_effect = effect.get("main_yield", 1.0)
            companion_factor = main_yield_effect
            if main_yield_effect > 1.0:
                companion_label = "Companion: bonus"
            elif main_yield_effect < 1.0:
                companion_label = "Companion: penalty"
            else:
                if "pest_tomato" in effect and crop_id == "tomato":
                    companion_label = "Companion: pest suppression"
                elif "pest_cabbage" in effect and crop_id == "cabbage":
                    companion_label = "Companion: pest suppression"
                elif "pest_both" in effect:
                    companion_label = "Companion: pest risk"
                else:
                    companion_label = "Companion: neutral"

        # --- Pest factor ---
        pest_factor = 1.0 - field.pest_level / 200.0
        if field.pest_level > 0:
            if field.pest_level >= 60:
                pest_label = "Pest: severe penalty"
            elif field.pest_level >= 30:
                pest_label = "Pest: moderate penalty"
            else:
                pest_label = "Pest: minor penalty"
        else:
            pest_label = "Pest: healthy"

        mult = soil_factor * rotation_factor * companion_factor * pest_factor
        mult = max(0.1, min(2.0, mult))

        return {
            "multiplier": mult,
            "soil_label": soil_label,
            "rotation_label": rotation_label,
            "rotation_factor": rotation_factor,
            "companion_label": companion_label,
            "companion_factor": companion_factor,
            "pest_label": pest_label,
            "pest_factor": pest_factor,
        }

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def survey_field(self, field_id: str) -> dict:
        """Survey a single field for observable data.

        Args:
            field_id: The field identifier (field_01 to field_04).

        Returns:
            Dictionary with field state info including qualitative soil and
            pest reports.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}
        self._record_call()

        field = self.config.fields[field_id]
        result: dict = {
            "field_id": field_id,
            "current_crop": field.current_crop,
            "companion_crop": field.companion_crop,
            "growth_stage": field.growth_stage,
            "days_until_ready": field.days_until_ready,
            "soil_n": self._soil_band(field.soil_n),
            "soil_p": self._soil_band(field.soil_p),
            "soil_k": self._soil_band(field.soil_k),
            "pest_level": self._pest_band(field.pest_level),
            "crop_health": self._health_note(field.yield_multiplier),
        }
        if field.pest_level >= 10 and field.pest_species:
            pest_data = self._get_pest(field.pest_species)
            result["pest_species"] = pest_data["name"]
        return result

    @tool
    def survey_farm(self) -> dict:
        """Survey the entire farm for a summary of all fields and global state.

        Args: None

        Returns:
            Dictionary with farm summary.
        """
        self._record_call()
        fields_summary: dict = {}
        for fid in ["field_01", "field_02", "field_03", "field_04"]:
            field = self.config.fields[fid]
            entry: dict = {
                "current_crop": field.current_crop,
                "growth_stage": field.growth_stage,
                "crop_health": self._health_note(field.yield_multiplier),
                "pest_status": self._pest_band(field.pest_level),
            }
            if field.pest_level >= 10 and field.pest_species:
                pest_data = self._get_pest(field.pest_species)
                entry["pest_species"] = pest_data["name"]
            fields_summary[fid] = entry

        cp = self.config.cumulative_profit
        if cp >= self.config.target_profit:
            profit_band = "target reached"
        elif cp >= self.config.target_profit * 0.75:
            profit_band = "high"
        elif cp >= self.config.target_profit * 0.5:
            profit_band = "moderate"
        elif cp >= self.config.target_profit * 0.25:
            profit_band = "low"
        else:
            profit_band = "very low"

        return {
            "current_season": SEASON_NAMES[self.config.current_season],
            "current_season_idx": self.config.current_season,
            "current_year": self.config.current_year,
            "budget": self.config.budget,
            "profit": profit_band,
            "is_active": self.config.is_active,
            "season_events": list(self.config.season_events),
            "fields": fields_summary,
        }

    @tool
    def order_soil_test(self, field_id: str) -> dict:
        """Order a laboratory soil test for a field.

        Args:
            field_id: The field to test.

        Returns:
            Dictionary with semi-quantitative NPK bands and organic matter reading.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}
        if self.config.budget < 10:
            return {"error": "BUDGET EXHAUSTED."}
        self._record_call()

        self.config.budget -= 10
        self.config.cumulative_profit -= 10

        field = self.config.fields[field_id]

        def band10(val: int) -> str:
            lower = (val // 10) * 10
            upper = min(lower + 10, 100)
            return f"{lower}–{upper}"

        avg_npk = (field.soil_n + field.soil_p + field.soil_k) / 3.0
        if avg_npk >= 70:
            om = "high"
        elif avg_npk >= 40:
            om = "moderate"
        else:
            om = "low"

        return {
            "field_id": field_id,
            "nitrogen": band10(field.soil_n),
            "phosphorus": band10(field.soil_p),
            "potassium": band10(field.soil_k),
            "organic_matter": om,
        }

    @tool
    def plant_crop(
        self,
        field_id: str,
        crop_id: str,
        companion_id: Optional[str] = None,
    ) -> dict:
        """Plant a crop in a field, optionally with a companion crop.

        Args:
            field_id: Target field.
            crop_id: Crop to plant.
            companion_id: Optional companion crop to interplant.

        Returns:
            Confirmation with seed cost deducted.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}
        if crop_id not in CROP_CATALOGUE:
            return {"error": f"Unknown crop: {crop_id}"}

        field = self.config.fields[field_id]

        if field.growth_stage not in ("bare", "ready"):
            return {
                "error": (
                    f"Field is not ready for planting — it contains "
                    f"{field.growth_stage} {field.current_crop or ''}."
                )
            }

        crop = self._get_crop(crop_id)

        if self.config.current_season not in crop["plant_seasons"]:
            season_name = SEASON_NAMES[self.config.current_season]
            return {
                "error": f"{crop['name']} cannot be planted in {season_name}."
            }

        if companion_id and companion_id not in CROP_CATALOGUE:
            return {"error": f"Unknown companion crop: {companion_id}"}

        self._record_call()

        main_cost = self._resolve_seed(crop_id)
        if main_cost == -1:
            return {"error": f"Cannot afford {crop['name']} seeds."}

        total_cost = main_cost
        companion_warning = None

        if companion_id:
            comp_crop = self._get_crop(companion_id)
            comp_cost = self._resolve_seed(companion_id)
            if comp_cost == -1:
                return {"error": f"Cannot afford {comp_crop['name']} seeds."}
            total_cost += comp_cost

            effect = self._get_companion_effect(crop_id, companion_id)
            if effect and effect.get("main_yield", 1.0) < 1.0:
                companion_warning = (
                    f"Warning: {crop['name']} and {comp_crop['name']} "
                    f"are not recommended companions."
                )

        # Update field
        field.current_crop = crop_id
        field.companion_crop = companion_id
        field.growth_stage = "seedling"
        field.days_until_ready = crop["seasons_to_mature"]
        field.yield_multiplier = 1.0

        # Update rotation history (most recent first, max 4 entries)
        field.rotation_history.insert(0, crop_id)
        if len(field.rotation_history) > 4:
            field.rotation_history = field.rotation_history[:4]

        result: dict = {
            "status": "success",
            "field_id": field_id,
            "crop": crop["name"],
            "seed_cost": total_cost,
        }
        if companion_id:
            result["companion"] = comp_crop["name"]
        if companion_warning:
            result["warning"] = companion_warning

        return result

    @tool
    def apply_fertilizer(
        self,
        field_id: str,
        n_amount: int = 0,
        p_amount: int = 0,
        k_amount: int = 0,
    ) -> dict:
        """Apply NPK fertilizer to a field.

        Args:
            field_id: Target field.
            n_amount: Units of N fertilizer (0-30).
            p_amount: Units of P fertilizer (0-30).
            k_amount: Units of K fertilizer (0-30).

        Returns:
            Confirmation with total cost.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}
        self._record_call()

        field = self.config.fields[field_id]
        total_cost = 0

        for _ in range(n_amount):
            cost = self._resolve_fertilizer_unit("n")
            if cost == -1:
                return {"error": "BUDGET EXHAUSTED."}
            total_cost += cost
            field.soil_n = min(100, field.soil_n + 1)

        for _ in range(p_amount):
            cost = self._resolve_fertilizer_unit("p")
            if cost == -1:
                return {"error": "BUDGET EXHAUSTED."}
            total_cost += cost
            if field.soil_p > 80:
                if (field.soil_p % 2) == 0:
                    field.soil_p = min(100, field.soil_p + 1)
            else:
                field.soil_p = min(100, field.soil_p + 1)

        for _ in range(k_amount):
            cost = self._resolve_fertilizer_unit("k")
            if cost == -1:
                return {"error": "BUDGET EXHAUSTED."}
            total_cost += cost
            field.soil_k = min(100, field.soil_k + 1)

        return {
            "status": "success",
            "field_id": field_id,
            "n_applied": n_amount,
            "p_applied": p_amount,
            "k_applied": k_amount,
            "total_cost": total_cost,
        }

    @tool
    def apply_pesticide(self, field_id: str) -> dict:
        """Apply pesticide to a field to control pests.

        Args:
            field_id: Target field.

        Returns:
            Qualitative outcome message.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}

        field = self.config.fields[field_id]

        if field.pest_level == 0:
            return {"error": "No pest detected in this field."}
        self._record_call()

        cost = self._resolve_pesticide()
        if cost == -1:
            return {"error": "BUDGET EXHAUSTED."}

        pest_id = field.pest_species
        if pest_id:
            self._ensure_pest_pressure(pest_id)

            resistance = self.config.pest_population.resistance_level.get(pest_id, 1.0)
            stage_mult = self._infestation_stage_multiplier(field)

            reduction = int(30.0 * stage_mult / resistance)
            old_level = field.pest_level
            field.pest_level = max(0, field.pest_level - reduction)

            new_res = min(3.0, resistance + 0.2)
            self.config.pest_population.resistance_level[pest_id] = new_res
            self.config.pest_resistance_log[pest_id] = new_res

            actual_reduction = old_level - field.pest_level
            pct = actual_reduction / max(1, old_level) * 100

            if pct >= 60:
                outcome = "Pest population decimated"
            elif pct >= 30:
                outcome = "Pest population reduced"
            else:
                outcome = "Pesticide had limited effect"

            pest_name = self._get_pest(pest_id)["name"]
            return {
                "status": outcome,
                "pest_species": pest_name,
                "pest_level_remaining": self._pest_band(field.pest_level),
            }
        else:
            reduction = 15
            field.pest_level = max(0, field.pest_level - reduction)
            return {
                "status": "Pest population reduced",
                "pest_species": "unknown",
                "pest_level_remaining": self._pest_band(field.pest_level),
            }

    @tool
    def advance_season(self, count: int = 1) -> dict:
        """Advance time by the specified number of seasons.

        For each season: growth stage advances, legume N fixation, nutrient
        depletion, pest dynamics, and winter special effects.

        Args:
            count: Number of seasons to advance (1-4).

        Returns:
            Dictionary with new season, year, and list of events.
        """
        if count < 1 or count > 4:
            return {"error": "Count must be between 1 and 4."}
        self._record_call()

        all_events: List[str] = []

        for _ in range(count):
            events: List[str] = []
            season = self.config.current_season
            next_season = (season + 1) % 4
            entering_winter = (next_season == 3)
            wrapping_year = (next_season == 0)

            for fid in ["field_01", "field_02", "field_03", "field_04"]:
                field = self.config.fields[fid]

                # --- 1. Growth ---
                if field.days_until_ready > 0 and field.current_crop:
                    field.days_until_ready -= 1
                    if field.days_until_ready == 0:
                        field.growth_stage = "ready"
                        crop_name = self._get_crop(field.current_crop)["name"]
                        events.append(f"{fid}: {crop_name} is now ready for harvest")

                # Advance growth stage for non-bare, non-ready crops
                if field.current_crop and field.growth_stage not in ("bare", "ready"):
                    if field.growth_stage == "seedling":
                        field.growth_stage = "growing"
                    elif field.growth_stage == "growing":
                        field.growth_stage = "mature"

                # --- 2. Legume N fixation ---
                if (
                    field.current_crop
                    and field.growth_stage not in ("bare", "seedling")
                ):
                    crop_data = self._get_crop(field.current_crop)
                    if crop_data["n_fixation_rate"] > 0:
                        field.soil_n = min(100, field.soil_n + crop_data["n_fixation_rate"])

                # (Nutrient depletion occurs at harvest, not mid-season)

                # --- 4. Pest dynamics ---
                if field.current_crop and field.growth_stage not in ("bare",):
                    crop_data = self._get_crop(field.current_crop)
                    companion_pest_mod = 1.0
                    if field.companion_crop:
                        comp_effect = self._get_companion_effect(
                            field.current_crop, field.companion_crop
                        )
                        if "pest_tomato" in comp_effect and field.current_crop == "tomato":
                            companion_pest_mod = 1.0 + comp_effect["pest_tomato"]
                        if "pest_cabbage" in comp_effect and field.current_crop == "cabbage":
                            companion_pest_mod = 1.0 + comp_effect["pest_cabbage"]
                        if "pest_both" in comp_effect:
                            companion_pest_mod = 1.0 + comp_effect["pest_both"]

                    for pest_id, attraction in crop_data["pest_attraction"].items():
                        if attraction <= 0:
                            continue
                        self._ensure_pest_pressure(pest_id)
                        pest_data = self._get_pest(pest_id)
                        if crop_data["family"] in pest_data["preferred_families"]:
                            regional = self.config.pest_population.regional_pest_pressure.get(pest_id, 0)
                            increase = int(
                                pest_data["base_proliferation_rate"]
                                * (1 + regional / 100)
                                * companion_pest_mod
                            )
                            field.pest_level = min(100, field.pest_level + increase)

                            if field.pest_level >= 10 and not field.pest_species:
                                field.pest_species = pest_id
                                key = f"infest_season:{fid}:{pest_id}"
                                self.config.pest_resistance_log[key] = 0

                            if field.pest_species == pest_id:
                                key = f"infest_season:{fid}:{pest_id}"
                                self.config.pest_resistance_log[key] = (
                                    self.config.pest_resistance_log.get(key, 0) + 1
                                )

                    # Regional pest pressure feedback: if field pest_level > 50, increase regional baseline
                    if field.pest_level > 50 and field.pest_species:
                        pid = field.pest_species
                        current = self.config.pest_population.regional_pest_pressure.get(pid, 0)
                        boost = int((field.pest_level - 50) * 0.3)
                        if boost > 0:
                            self.config.pest_population.regional_pest_pressure[pid] = min(100, current + boost)

            # Pest spread between adjacent fields (10% of source pest_level)
            fids_sorted = ["field_01", "field_02", "field_03", "field_04"]
            for i in range(len(fids_sorted)):
                src_id = fids_sorted[i]
                src = self.config.fields[src_id]
                if src.pest_level > 0 and src.pest_species:
                    if i + 1 < len(fids_sorted):
                        tgt_id = fids_sorted[i + 1]
                        tgt = self.config.fields[tgt_id]
                        spread = max(1, int(src.pest_level * 0.1))
                        if spread > 0:
                            tgt.pest_level = min(100, tgt.pest_level + spread)
                            if tgt.pest_level >= 10 and not tgt.pest_species:
                                tgt.pest_species = src.pest_species
                            events.append(f"{src_id}: Pest spread to {tgt_id}")

            # --- 5. Winter (season=3) special handling ---
            if entering_winter:
                for fid in ["field_01", "field_02", "field_03", "field_04"]:
                    field = self.config.fields[fid]

                    if field.growth_stage == "ready" and field.current_crop:
                        crop_data = self._get_crop(field.current_crop)
                        half_yield = max(1, crop_data["base_yield_units"] // 2)
                        self.config.inventory.harvested_crops[field.current_crop] = (
                            self.config.inventory.harvested_crops.get(field.current_crop, 0)
                            + half_yield
                        )
                        events.append(
                            f"{fid}: {crop_data['name']} auto-harvested at "
                            f"50% yield (winter kill)"
                        )
                        field.soil_n = max(0, field.soil_n - crop_data["n_demand"])
                        field.soil_p = max(0, field.soil_p - crop_data["p_demand"])
                        field.soil_k = max(0, field.soil_k - crop_data["k_demand"])
                        field.current_crop = None
                        field.companion_crop = None
                        field.growth_stage = "bare"
                        field.days_until_ready = 0
                        field.yield_multiplier = 1.0
                        field.pest_level = 0
                        field.pest_species = None

                    elif field.current_crop and field.growth_stage not in ("bare",):
                        crop_data = self._get_crop(field.current_crop)
                        field.current_crop = None
                        field.companion_crop = None
                        field.growth_stage = "bare"
                        field.days_until_ready = 0
                        field.yield_multiplier = 1.0
                        field.pest_level = 0
                        field.pest_species = None
                        events.append(
                            f"{fid}: {crop_data['name']} killed by winter frost"
                        )

                    field.soil_n = min(100, field.soil_n + 3)
                    field.soil_p = min(100, field.soil_p + 3)
                    field.soil_k = min(100, field.soil_k + 3)

                pp = self.config.pest_population
                for pest_id in sorted(pp.regional_pest_pressure.keys()):
                    old = pp.regional_pest_pressure[pest_id]
                    pp.regional_pest_pressure[pest_id] = max(0, int(old * 0.7))
                    events.append(
                        f"Regional {pest_id} pressure decreased from {old} "
                        f"to {pp.regional_pest_pressure[pest_id]}"
                    )

            # --- 6. Year wrap: budget subsidy ---
            if wrapping_year:
                self.config.current_year += 1
                self.config.budget += 50
                events.append(
                    f"Annual subsidy of 50 received. Budget: {self.config.budget}"
                )

            self.config.current_season = next_season
            all_events.extend(events)

        self._check_bankruptcy()
        self.config.season_events = all_events

        return {
            "current_season": SEASON_NAMES[self.config.current_season],
            "current_season_idx": self.config.current_season,
            "current_year": self.config.current_year,
            "is_active": self.config.is_active,
            "events": all_events,
        }

    @tool
    def harvest_field(self, field_id: str) -> dict:
        """Harvest the crop in the specified field.

        Args:
            field_id: Field to harvest.

        Returns:
            Harvest summary with yield amount and qualitative multiplier breakdown.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}

        field = self.config.fields[field_id]

        if field.growth_stage != "ready":
            return {"error": "Field is not ready for harvest."}

        crop_id = field.current_crop
        if not crop_id:
            return {"error": "Nothing to harvest."}
        self._record_call()

        crop_data = self._get_crop(crop_id)

        mult_info = self._compute_yield_multiplier(field)
        mult = mult_info["multiplier"]
        field.yield_multiplier = mult

        base_units = crop_data["base_yield_units"]
        yield_amount = max(1, int(base_units * mult))
        revenue_value = yield_amount * crop_data["base_yield_value"]

        self.config.inventory.harvested_crops[crop_id] = (
            self.config.inventory.harvested_crops.get(crop_id, 0) + yield_amount
        )

        # Deduct full NPK demand at harvest (no mid-season depletion)
        field.soil_n = max(0, field.soil_n - crop_data["n_demand"])
        field.soil_p = max(0, field.soil_p - crop_data["p_demand"])
        field.soil_k = max(0, field.soil_k - crop_data["k_demand"])

        breakdown = [mult_info["soil_label"]]
        breakdown.append(mult_info["rotation_label"])
        breakdown.append(mult_info["companion_label"])
        breakdown.append(mult_info["pest_label"])

        field.current_crop = None
        field.companion_crop = None
        field.growth_stage = "bare"
        field.days_until_ready = 0
        field.pest_level = 0
        field.pest_species = None
        field.yield_multiplier = 1.0

        return {
            "status": "success",
            "field_id": field_id,
            "crop": crop_data["name"],
            "yield_units": yield_amount,
            "revenue_value": revenue_value,
            "yield_multiplier": round(mult, 2),
            "factors": breakdown,
        }

    @tool
    def sell_crop(self, crop_id: str, quantity: int) -> dict:
        """Sell harvested crop from inventory.

        Args:
            crop_id: Crop to sell.
            quantity: Quantity to sell.

        Returns:
            Confirmation with total revenue.
        """
        if crop_id not in CROP_CATALOGUE:
            return {"error": f"Unknown crop: {crop_id}"}

        inv = self.config.inventory
        available = inv.harvested_crops.get(crop_id, 0)

        if available < quantity:
            crop_data = self._get_crop(crop_id)
            return {"error": f"Not enough {crop_data['name']} in storage."}
        self._record_call()

        crop_data = self._get_crop(crop_id)
        revenue = quantity * crop_data["base_yield_value"]

        inv.harvested_crops[crop_id] = available - quantity
        self.config.budget += revenue
        self.config.cumulative_profit += revenue

        return {
            "status": "success",
            "crop": crop_data["name"],
            "quantity_sold": quantity,
            "total_revenue": revenue,
            "budget": self.config.budget,
            "cumulative_profit": self.config.cumulative_profit,
        }

    @tool
    def buy_supplies(self, item: str, quantity: int) -> dict:
        """Purchase supplies and add to inventory.

        Args:
            item: Item to buy. One of 'seeds_<crop_id>', 'fertilizer_n',
                  'fertilizer_p', 'fertilizer_k', 'pesticide'.
            quantity: Number of units (1-50).

        Returns:
            Confirmation with total cost.
        """
        if quantity < 1 or quantity > 50:
            return {"error": "Quantity must be between 1 and 50."}

        if item.startswith("seeds_"):
            crop_id = item[6:]
            if crop_id not in CROP_CATALOGUE:
                return {"error": f"Unknown crop: {crop_id}"}
        elif item not in ("fertilizer_n", "fertilizer_p", "fertilizer_k", "pesticide"):
            return {"error": f"Unknown item: {item}"}
        self._record_call()

        total_cost = 0
        item_name = ""

        if item.startswith("seeds_"):
            crop_id = item[6:]
            crop_data = self._get_crop(crop_id)
            unit_cost = crop_data["seed_cost"]
            total_cost = unit_cost * quantity
            if self.config.budget < total_cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.budget -= total_cost
            self.config.cumulative_profit -= total_cost
            self.config.inventory.seeds[crop_id] = (
                self.config.inventory.seeds.get(crop_id, 0) + quantity
            )
            item_name = f"{crop_data['name']} Seeds"
        elif item == "fertilizer_n":
            total_cost = 2 * quantity
            if self.config.budget < total_cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.budget -= total_cost
            self.config.cumulative_profit -= total_cost
            self.config.inventory.fertilizer_n += quantity
            item_name = "Nitrogen Fertilizer"
        elif item == "fertilizer_p":
            total_cost = 2 * quantity
            if self.config.budget < total_cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.budget -= total_cost
            self.config.cumulative_profit -= total_cost
            self.config.inventory.fertilizer_p += quantity
            item_name = "Phosphorus Fertilizer"
        elif item == "fertilizer_k":
            total_cost = 2 * quantity
            if self.config.budget < total_cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.budget -= total_cost
            self.config.cumulative_profit -= total_cost
            self.config.inventory.fertilizer_k += quantity
            item_name = "Potassium Fertilizer"
        elif item == "pesticide":
            total_cost = 15 * quantity
            if self.config.budget < total_cost:
                return {"error": "BUDGET EXHAUSTED."}
            self.config.budget -= total_cost
            self.config.cumulative_profit -= total_cost
            self.config.inventory.pesticide += quantity
            item_name = "Pesticide"

        return {
            "status": "success",
            "item": item_name,
            "quantity": quantity,
            "total_cost": total_cost,
            "budget": self.config.budget,
        }

    @tool
    def inspect_pest_lifecycle(self, field_id: str) -> dict:
        """Inspect pest life stage distribution in a field.

        Args:
            field_id: Field to inspect.

        Returns:
            Dictionary with stage distribution and population trend.
        """
        if field_id not in self.config.fields:
            return {"error": "Unknown field."}

        field = self.config.fields[field_id]

        if field.pest_level == 0:
            return {"error": "No pest population detected."}

        if self.config.budget < 8:
            return {"error": "BUDGET EXHAUSTED."}
        self._record_call()

        self.config.budget -= 8
        self.config.cumulative_profit -= 8

        stage_desc = self._get_pest_stage_distribution(field)
        trend = self._get_pest_trend(field)

        pest_name = "Unknown"
        if field.pest_species:
            pest_name = self._get_pest(field.pest_species)["name"]

        return {
            "field_id": field_id,
            "pest_species": pest_name,
            "stage_distribution": stage_desc,
            "population_trend": trend,
        }

    @tool
    def submit_balance(self) -> dict:
        """Check win condition and end episode if met.

        Win requires: cumulative_profit >= target_profit AND budget > 0.

        Args: None

        Returns:
            Success or shortfall message.
        """
        self._record_call()
        cp = self.config.cumulative_profit
        target = self.config.target_profit
        if cp >= target and self.config.budget > 0:
            self.config.is_active = False
            return {
                "status": "success",
                "message": "Target profit reached! Congratulations.",
            }
        else:
            ratio = cp / target
            if ratio >= 0.9:
                distance = "nearly there"
            elif ratio >= 0.75:
                distance = "getting close"
            elif ratio >= 0.5:
                distance = "halfway there"
            elif ratio >= 0.25:
                distance = "making progress"
            else:
                distance = "far from target"
            return {
                "status": "not yet",
                "message": f"Not yet — {distance}.",
            }


TOOL_CLASS = CropCircle
