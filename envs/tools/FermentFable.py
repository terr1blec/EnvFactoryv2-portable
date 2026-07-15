"""FermentFable — A Craft Brewing R&D Discovery Environment."""

from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (constants — deterministic)
# ---------------------------------------------------------------------------

MALTS = [
    {"malt_id": "pilsner", "name": "Pilsner Malt", "ppg_potential": 36, "color_lovibond": 2, "max_pct": 100,
     "description": "Light base malt, clean flavor"},
    {"malt_id": "pale_ale", "name": "Pale Ale Malt", "ppg_potential": 37, "color_lovibond": 4, "max_pct": 100,
     "description": "Slightly richer than pilsner"},
    {"malt_id": "maris_otter", "name": "Maris Otter", "ppg_potential": 38, "color_lovibond": 4, "max_pct": 100,
     "description": "Malty, nutty English base malt"},
    {"malt_id": "munich", "name": "Munich Malt", "ppg_potential": 35, "color_lovibond": 9, "max_pct": 40,
     "description": "Rich, malty, adds body and amber color"},
    {"malt_id": "vienna", "name": "Vienna Malt", "ppg_potential": 36, "color_lovibond": 4, "max_pct": 50,
     "description": "Toasty, adds warmth to color"},
    {"malt_id": "crystal_20", "name": "Crystal 20L", "ppg_potential": 34, "color_lovibond": 20, "max_pct": 15,
     "description": "Light caramel sweetness"},
    {"malt_id": "crystal_60", "name": "Crystal 60L", "ppg_potential": 34, "color_lovibond": 60, "max_pct": 15,
     "description": "Medium caramel, raisin notes"},
    {"malt_id": "crystal_120", "name": "Crystal 120L", "ppg_potential": 33, "color_lovibond": 120, "max_pct": 10,
     "description": "Dark caramel, burnt sugar"},
    {"malt_id": "chocolate", "name": "Chocolate Malt", "ppg_potential": 32, "color_lovibond": 350, "max_pct": 10,
     "description": "Dark roasted coffee, chocolate"},
    {"malt_id": "roasted_barley", "name": "Roasted Barley", "ppg_potential": 30, "color_lovibond": 500, "max_pct": 5,
     "description": "Intense dark roast, bitter"},
]

HOPS = [
    {"hop_id": "cascade", "name": "Cascade", "alpha_acid_pct": 6.0,
     "typical_use": "Aroma: citrus, grapefruit"},
    {"hop_id": "centennial", "name": "Centennial", "alpha_acid_pct": 10.0,
     "typical_use": "Bittering/aroma: floral, citrus"},
    {"hop_id": "magnum", "name": "Magnum", "alpha_acid_pct": 14.0,
     "typical_use": "Bittering: clean, neutral"},
    {"hop_id": "saaz", "name": "Saaz", "alpha_acid_pct": 3.5,
     "typical_use": "Aroma: earthy, noble"},
    {"hop_id": "hallertau", "name": "Hallertau Mittelfrüh", "alpha_acid_pct": 4.0,
     "typical_use": "Aroma: floral, spicy"},
    {"hop_id": "simcoe", "name": "Simcoe", "alpha_acid_pct": 13.0,
     "typical_use": "Dual: pine, passionfruit"},
    {"hop_id": "citra", "name": "Citra", "alpha_acid_pct": 12.0,
     "typical_use": "Aroma: tropical, citrus"},
    {"hop_id": "willamette", "name": "Willamette", "alpha_acid_pct": 5.0,
     "typical_use": "Aroma: floral, fruity"},
]

YEASTS = [
    {"strain_id": "us05", "name": "US-05 American Ale", "type": "ale",
     "temp_range_c": "18\u201322", "attenuation_range_pct": "78\u201382",
     "flocculation": "medium",
     "description": "Clean, neutral ale yeast"},
    {"strain_id": "s04", "name": "S-04 English Ale", "type": "ale",
     "temp_range_c": "18\u201322", "attenuation_range_pct": "73\u201377",
     "flocculation": "high",
     "description": "Fruity esters, high flocculation"},
    {"strain_id": "wb06", "name": "WB-06 Wheat", "type": "ale",
     "temp_range_c": "18\u201324", "attenuation_range_pct": "86\u201390",
     "flocculation": "low",
     "description": "Phenolic, for wheat beers"},
    {"strain_id": "w34_70", "name": "W-34/70 Lager", "type": "lager",
     "temp_range_c": "8\u201314", "attenuation_range_pct": "80\u201384",
     "flocculation": "medium",
     "description": "Clean lager yeast, crisp finish"},
    {"strain_id": "voss", "name": "Voss Kveik", "type": "ale",
     "temp_range_c": "25\u201340", "attenuation_range_pct": "75\u201382",
     "flocculation": "medium",
     "description": "Fast, fruity, high-temp tolerant"},
    {"strain_id": "belle_saison", "name": "Belle Saison", "type": "ale",
     "temp_range_c": "18\u201328", "attenuation_range_pct": "84\u201390",
     "flocculation": "low",
     "description": "Spicy, very dry finish"},
]

STYLES = {
    "American Pale Ale": {
        "og_min": 1.045, "og_max": 1.060,
        "fg_min": 1.010, "fg_max": 1.015,
        "abv_min": 4.5, "abv_max": 6.0,
        "ibu_min": 30, "ibu_max": 45,
        "max_diacetyl_ppb": 100,
        "max_esters_ppm": 40,
        "max_fusels_ppm": 30,
        "max_acetaldehyde_ppm": 15,
    },
    "München Helles": {
        "og_min": 1.045, "og_max": 1.051,
        "fg_min": 1.008, "fg_max": 1.012,
        "abv_min": 4.7, "abv_max": 5.5,
        "ibu_min": 18, "ibu_max": 25,
        "max_diacetyl_ppb": 50,
        "max_esters_ppm": 25,
        "max_fusels_ppm": 20,
        "max_acetaldehyde_ppm": 10,
    },
    "American IPA": {
        "og_min": 1.060, "og_max": 1.075,
        "fg_min": 1.010, "fg_max": 1.018,
        "abv_min": 6.0, "abv_max": 7.5,
        "ibu_min": 50, "ibu_max": 75,
        "max_diacetyl_ppb": 100,
        "max_esters_ppm": 50,
        "max_fusels_ppm": 40,
        "max_acetaldehyde_ppm": 15,
    },
}

# Hidden optimal temperature bands for each yeast strain (narrower than published)
YEAST_OPTIMAL_TEMP = {
    "us05": {"optimal_low": 19.0, "optimal_high": 21.0, "viable_low": 16.0, "viable_high": 24.0},
    "s04": {"optimal_low": 19.0, "optimal_high": 21.0, "viable_low": 16.0, "viable_high": 24.0},
    "wb06": {"optimal_low": 20.0, "optimal_high": 22.0, "viable_low": 16.0, "viable_high": 26.0},
    "w34_70": {"optimal_low": 10.0, "optimal_high": 12.0, "viable_low": 6.0, "viable_high": 16.0},
    "voss": {"optimal_low": 28.0, "optimal_high": 35.0, "viable_low": 22.0, "viable_high": 42.0},
    "belle_saison": {"optimal_low": 20.0, "optimal_high": 25.0, "viable_low": 16.0, "viable_high": 30.0},
}

# Hidden yeast attenuation midpoints and flocculation sensitivity
YEAST_ATTENUATION = {
    "us05": 82,
    "s04": 75,
    "wb06": 88,
    "w34_70": 82,
    "voss": 78,
    "belle_saison": 87,
}

YEAST_FLOCCULATION = {
    "us05": "medium",
    "s04": "high",
    "wb06": "low",
    "w34_70": "medium",
    "voss": "medium",
    "belle_saison": "low",
}

# Fixed brewing parameters
TOTAL_GRAIN_WEIGHT_LBS = 10.0
BATCH_VOLUME_GALLONS = 5.0
MAX_FERMENTATION_HOURS = 500


# ---------------------------------------------------------------------------
# Pydantic v2 schema models
# ---------------------------------------------------------------------------

class RecipeGrain(BaseModel):
    """A single malt entry in the grain bill."""
    malt_id: str = Field(..., description="Malt identifier from catalog")
    percentage: float = Field(..., ge=0, le=100, description="Percentage of total grain bill")


class RecipeHopAddition(BaseModel):
    """A single hop addition."""
    hop_id: str = Field(..., description="Hop identifier from catalog")
    grams: float = Field(..., ge=0, description="Weight in grams")
    boil_time_min: int = Field(..., description="Minutes before end-of-boil (60=start, 0=flameout, -1=dry hop)")


class Recipe(BaseModel):
    """The recipe formulated by the agent."""
    grain_bill: List[RecipeGrain] = Field(default=[], description="Grain bill entries")
    hop_additions: List[RecipeHopAddition] = Field(default=[], description="Hop schedule")
    yeast_strain: str = Field(default="", description="Selected yeast strain ID")


class TempHistoryEntry(BaseModel):
    """A single temperature hold in the fermentation profile."""
    hour: int = Field(..., ge=0, description="Fermentation hour when this hold started")
    temp_c: float = Field(..., description="Temperature held in °C")


class Batch(BaseModel):
    """Tracks one brew from formulation through evaluation."""
    batch_id: int = Field(..., ge=1, le=10, description="Sequential batch number (1–10)")
    phase: str = Field(default="formulation",
                       pattern="^(formulation|mash|fermentation|conditioning|evaluation)$",
                       description="Current stage of this batch")
    recipe: Recipe = Field(default=Recipe(), description="The formulated recipe")
    mash_temp_c: Optional[float] = Field(default=None, ge=40, le=80, description="Mash temperature in °C")
    mash_duration_min: Optional[int] = Field(default=None, ge=30, le=120, description="Mash duration in minutes")
    original_gravity: Optional[float] = Field(default=None, ge=1.020, le=1.120, description="Measured OG post-boil")
    final_gravity: Optional[float] = Field(default=None, ge=1.000, le=1.050, description="FG post-fermentation")
    abv: Optional[float] = Field(default=None, ge=0, le=20, description="Alcohol by volume %")
    ibu: Optional[float] = Field(default=None, ge=0, le=120, description="Bitterness in IBU")
    fermenter_temp_c: Optional[float] = Field(default=None, description="Current fermentation temperature")
    fermentation_hours_elapsed: int = Field(default=0, ge=0, le=500, description="Hours since yeast pitched")
    yeast_count: Optional[float] = Field(default=None, ge=0, description="Million viable cells/mL")
    current_gravity: Optional[float] = Field(default=None, ge=1.000, le=1.120, description="SG during fermentation")
    diacetyl_ppb: Optional[float] = Field(default=None, ge=0, description="Current diacetyl (ppb)")
    esters_ppm: Optional[float] = Field(default=None, ge=0, description="Current total esters (ppm)")
    fusels_ppm: Optional[float] = Field(default=None, ge=0, description="Current fusel alcohols (ppm)")
    acetaldehyde_ppm: Optional[float] = Field(default=None, ge=0, description="Current acetaldehyde (ppm)")
    conditioning_days: int = Field(default=0, ge=0, le=60, description="Days of cold conditioning")
    conditioning_temp_c: Optional[float] = Field(default=None, ge=0, le=20, description="Conditioning temp in °C")
    clarity_score: Optional[float] = Field(default=None, ge=0, le=10, description="Clarity 0–10")
    maturity_score: Optional[float] = Field(default=None, ge=0, le=10, description="Maturity 0–10")
    diacetyl_rest_done: bool = Field(default=False, description="Whether diacetyl rest was performed")
    diacetyl_rest_temp_c: Optional[float] = Field(default=None, description="Rest temperature")
    diacetyl_rest_hours: Optional[int] = Field(default=None, description="Rest duration in hours")
    diacetyl_rest_phase: Optional[str] = Field(default=None,
                                                pattern="^(early|peak|late)$",
                                                description="When the rest was done")
    pitch_rate: Optional[float] = Field(default=None, ge=0.5, le=20, description="Million cells/mL pitched")
    aeration_level: Optional[str] = Field(default=None,
                                           pattern="^(none|low|medium|high)$",
                                           description="Oxygenation level at pitch")
    temp_history: List[TempHistoryEntry] = Field(default=[], description="Temperature profile history")
    failed: bool = Field(default=False, description="True if contamination or autolysis occurred")
    failure_reason: Optional[str] = Field(default=None, description="Failure description if failed")


class BatchSummary(BaseModel):
    """Summary of a completed batch for status reporting."""
    batch_id: int = Field(..., description="Batch number")
    success: bool = Field(default=False, description="Whether this batch met all targets")
    style_match_score: Optional[float] = Field(default=None, ge=0, le=100)
    off_flavor_score: Optional[float] = Field(default=None, ge=0, le=100)
    clarity_score: Optional[float] = Field(default=None, ge=0, le=100)
    maturity_score: Optional[float] = Field(default=None, ge=0, le=100)


class BreweryState(BaseModel):
    """Global episode state for the brewery simulation."""
    is_active: bool = Field(default=True, description="True while batches remain and no win")
    total_batches: int = Field(default=0, ge=0, le=10, description="Batches brewed so far")
    max_batches: int = Field(default=10, ge=1, description="Hard limit on total batches")
    target_style: str = Field(default="American Pale Ale", description="Target beer style name")
    target_og_min: float = Field(default=1.045, description="Min target OG")
    target_og_max: float = Field(default=1.060, description="Max target OG")
    target_fg_min: float = Field(default=1.010, description="Min target FG")
    target_fg_max: float = Field(default=1.015, description="Max target FG")
    target_abv_min: float = Field(default=4.5, ge=0, le=20, description="Min target ABV %")
    target_abv_max: float = Field(default=6.0, ge=0, le=20, description="Max target ABV %")
    target_ibu_min: float = Field(default=30, ge=0, description="Min target IBU")
    target_ibu_max: float = Field(default=45, ge=0, description="Max target IBU")
    max_diacetyl_ppb: float = Field(default=100, ge=0, description="Max allowable diacetyl (ppb)")
    max_esters_ppm: float = Field(default=40, ge=0, description="Max allowable total esters (ppm)")
    max_fusels_ppm: float = Field(default=30, ge=0, description="Max allowable fusels (ppm)")
    max_acetaldehyde_ppm: float = Field(default=15, ge=0, description="Max allowable acetaldehyde (ppm)")
    known_styles: List[str] = Field(default=list(STYLES.keys()),
                                     description="List of style names the agent can view")
    current_batch: Optional[Batch] = Field(default=None, description="The active batch in progress")
    past_batches: List[BatchSummary] = Field(default=[], description="Summaries of completed batches")
    batch_counter: int = Field(default=0, ge=0, le=10, description="Counter for assigning batch IDs")


DATABASE_SCHEMA = [RecipeGrain, RecipeHopAddition, Recipe, TempHistoryEntry, Batch, BatchSummary, BreweryState]


# ---------------------------------------------------------------------------
# Helper: build malt lookup
# ---------------------------------------------------------------------------

def _malt_map() -> dict:
    return {m["malt_id"]: m for m in MALTS}


def _hop_map() -> dict:
    return {h["hop_id"]: h for h in HOPS}


def _yeast_map() -> dict:
    return {y["strain_id"]: y for y in YEASTS}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class FermentFable:
    """A craft brewery R&D simulation where the agent discovers hidden biochemical
    relationships by designing recipes and running multi-stage batches.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        cfg = dict(config)
        style_name = cfg.get("target_style", "American Pale Ale")
        style = STYLES.get(style_name, STYLES["American Pale Ale"])
        cfg["target_style"] = style_name
        # Map STYLES keys to BreweryState field names
        key_map = {
            "og_min": "target_og_min",
            "og_max": "target_og_max",
            "fg_min": "target_fg_min",
            "fg_max": "target_fg_max",
            "abv_min": "target_abv_min",
            "abv_max": "target_abv_max",
            "ibu_min": "target_ibu_min",
            "ibu_max": "target_ibu_max",
            "max_diacetyl_ppb": "max_diacetyl_ppb",
            "max_esters_ppm": "max_esters_ppm",
            "max_fusels_ppm": "max_fusels_ppm",
            "max_acetaldehyde_ppm": "max_acetaldehyde_ppm",
        }
        for sk, fk in key_map.items():
            if sk in style:
                cfg[fk] = style[sk]
        self.config = BreweryState(**cfg)

    # ------------------------------------------------------------------ #
    #  Private helpers (hidden mechanics simulation)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _mash_fermentability(temp_c: float) -> float:
        """Return the fraction of sugars that are fermentable based on mash temp.

        Hidden mechanics: beta-amylase active 55–65°C (peak ~63–64°C),
        alpha-amylase active 65–75°C (peak ~69°C).
        """
        if temp_c < 55:
            return 0.15
        if temp_c < 60:
            return 0.30 + (temp_c - 55) * (0.50 - 0.30) / 5.0
        if temp_c < 65:
            if temp_c <= 63:
                return 0.50 + (temp_c - 60) * (0.88 - 0.50) / 3.0
            return 0.88 - (temp_c - 63) * (0.88 - 0.78) / 2.0
        if temp_c < 70:
            return 0.70 - (temp_c - 65) * (0.70 - 0.55) / 5.0
        if temp_c < 75:
            return 0.45 - (temp_c - 70) * (0.45 - 0.25) / 5.0
        if temp_c < 78:
            return 0.20 - (temp_c - 75) * (0.20 - 0.05) / 3.0
        return 0.05

    @staticmethod
    def _mash_efficiency(temp_c: float, duration_min: int) -> float:
        """Return conversion efficiency (0–1) based on temperature and duration."""
        if temp_c < 55:
            base_eff = 0.20
        elif temp_c < 60:
            base_eff = 0.35 + (temp_c - 55) * (0.55 - 0.35) / 5
        elif temp_c < 65:
            base_eff = 0.65 + (temp_c - 60) * (0.85 - 0.65) / 5
        elif temp_c < 70:
            base_eff = 0.75 - (temp_c - 65) * (0.75 - 0.65) / 5
        elif temp_c < 75:
            base_eff = 0.50 - (temp_c - 70) * (0.50 - 0.30) / 5
        elif temp_c < 78:
            base_eff = 0.20 - (temp_c - 75) * (0.20 - 0.05) / 3
        else:
            base_eff = 0.05

        # Duration modifier: longer gives better extraction up to a point
        dur_factor = min(1.0, duration_min / 60.0)
        return base_eff * (0.7 + 0.3 * dur_factor)

    @staticmethod
    def _mash_efficiency_label(eff: float) -> str:
        """Map numeric efficiency to a qualitative label."""
        if eff >= 0.70:
            return "excellent"
        elif eff >= 0.55:
            return "good"
        elif eff >= 0.35:
            return "partial"
        else:
            return "poor"

    @staticmethod
    def _compute_og(grain_bill: list, efficiency: float) -> float:
        """Compute original gravity from grain bill and efficiency."""
        malt_dict = _malt_map()
        total_points = 0.0
        for entry in grain_bill:
            malt_id = entry["malt_id"]
            pct = entry["percentage"] / 100.0
            malt = malt_dict.get(malt_id)
            if malt is None:
                continue
            total_points += malt["ppg_potential"] * pct
        og_points = total_points * efficiency * TOTAL_GRAIN_WEIGHT_LBS / BATCH_VOLUME_GALLONS
        return 1.0 + og_points / 1000.0

    @staticmethod
    def _compute_og_points(og: float) -> float:
        return (og - 1.0) * 1000.0

    @staticmethod
    def _compute_ibu(hop_additions: list, og: float) -> float:
        """Compute IBU using a simplified Tinseth formula."""
        og_points = FermentFable._compute_og_points(og)

        def utilization(boil_min: int) -> float:
            if boil_min >= 60:
                return 0.30
            elif boil_min >= 45:
                return 0.26
            elif boil_min >= 30:
                return 0.21
            elif boil_min >= 20:
                return 0.16
            elif boil_min >= 15:
                return 0.12
            elif boil_min >= 10:
                return 0.08
            elif boil_min >= 5:
                return 0.05
            elif boil_min >= 0:
                return 0.02
            else:  # dry hop
                return 0.005

        # Gravity correction factor for Tinseth
        gravity_factor = 1.65 * (0.000125 ** (og_points / 1000.0))

        total_ibu = 0.0
        hop_dict = _hop_map()
        for addition in hop_additions:
            hop_id = addition["hop_id"]
            grams = addition["grams"]
            boil_time = addition["boil_time_min"]
            hop = hop_dict.get(hop_id)
            if hop is None:
                continue
            aa = hop["alpha_acid_pct"]
            u = utilization(boil_time) * gravity_factor
            # mg iso-alpha per liter: grams * aa% * utilization * 1000 / volume_liters
            volume_l = BATCH_VOLUME_GALLONS * 3.78541
            ibu_contrib = grams * (aa / 100.0) * u * 1000.0 / volume_l
            total_ibu += ibu_contrib

        return round(total_ibu, 2)

    @staticmethod
    def _yeast_viable_range(strain_id: str) -> tuple:
        """Return (viable_low, viable_high) for the strain."""
        info = YEAST_OPTIMAL_TEMP.get(strain_id, {"viable_low": 10, "viable_high": 30})
        return info["viable_low"], info["viable_high"]

    @staticmethod
    def _yeast_temp_penalty(strain_id: str, temp_c: float) -> dict:
        """Compute off-flavor multipliers for a given strain at a given temp.

        Returns dict with 'ester_factor', 'fusel_factor', 'diacetyl_factor',
        'acetaldehyde_factor', 'growth_factor'.
        """
        info = YEAST_OPTIMAL_TEMP.get(strain_id, {"optimal_low": 20, "optimal_high": 22,
                                                    "viable_low": 16, "viable_high": 24})
        olow, ohigh = info["optimal_low"], info["optimal_high"]
        vlow, vhigh = info["viable_low"], info["viable_high"]

        # How far from optimal
        if temp_c < olow:
            cold_offset = (olow - temp_c) / (olow - vlow) if (olow - vlow) > 0 else 0
            hot_offset = 0.0
        elif temp_c > ohigh:
            hot_offset = (temp_c - ohigh) / (vhigh - ohigh) if (vhigh - ohigh) > 0 else 0
            cold_offset = 0.0
        else:
            cold_offset = 0.0
            hot_offset = 0.0

        # Cap offsets
        cold_offset = min(1.0, cold_offset)
        hot_offset = min(1.0, hot_offset)

        # Esters: increase sharply when hot, slightly when cold
        ester_factor = 1.0 + hot_offset * 2.5 + cold_offset * 0.5

        # Fusels: increase when hot (more penalty than esters)
        fusel_factor = 1.0 + hot_offset * 3.0

        # Diacetyl: U-shaped — high at cold (slow metabolism), moderate at hot
        diacetyl_factor = 1.0 + cold_offset * 2.0 + hot_offset * 0.8

        # Acetaldehyde: high at cold
        acetaldehyde_factor = 1.0 + cold_offset * 2.5 + hot_offset * 0.3

        # Growth rate: reduced away from optimal
        growth_factor = 1.0 - (cold_offset + hot_offset) * 0.5

        return {
            "ester_factor": ester_factor,
            "fusel_factor": fusel_factor,
            "diacetyl_factor": diacetyl_factor,
            "acetaldehyde_factor": acetaldehyde_factor,
            "growth_factor": max(0.1, growth_factor),
        }

    @staticmethod
    def _calc_fermentation_phase(elapsed: int, lag_duration: int,
                                  total_expected_hours: int) -> str:
        """Determine the yeast growth phase from elapsed hours."""
        if elapsed < lag_duration:
            return "lag"
        exp_end = lag_duration + int(max(0, total_expected_hours - lag_duration) * 0.6)
        if elapsed < exp_end:
            return "exponential"
        return "stationary"

    def _compute_lag_duration(self, batch: Batch) -> int:
        """Compute lag phase duration in hours."""
        pr = batch.pitch_rate if batch.pitch_rate is not None else 10.0
        aeration = batch.aeration_level if batch.aeration_level is not None else "medium"

        # Base lag at pitch_rate=10, medium aeration
        base_lag = 12.0

        # Pitch rate factor (inverse relationship, clamped)
        pr_factor = max(0.3, min(6.0, 10.0 / pr))

        # Aeration factor
        aeration_factors = {"none": 1.5, "low": 1.2, "medium": 1.0, "high": 0.8}
        aeration_factor = aeration_factors.get(aeration, 1.0)

        # Temperature factor (based on yeast optimal)
        strain_id = batch.recipe.yeast_strain
        temp = batch.fermenter_temp_c if batch.fermenter_temp_c is not None else 20.0
        temp_penalty = self._yeast_temp_penalty(strain_id, temp)
        # Worse temp = longer lag
        lag_factor = 1.0 + (1.0 - temp_penalty["growth_factor"]) * 1.5

        lag_hours = int(base_lag * pr_factor * aeration_factor * lag_factor)
        return max(2, min(96, lag_hours))

    # ------------------------------------------------------------------ #
    #  Tools
    # ------------------------------------------------------------------ #

    @tool
    def view_catalog(self, type: Optional[str] = None) -> dict:
        """Return ingredient reference data from the catalog.

        Args:
            type: Optional filter — 'malts', 'hops', or 'yeasts'.  If None,
                  returns all three categories.

        Returns:
            Dict with keys 'malts', 'hops', 'yeasts' (or the requested one).
        """
        if type == "malts":
            return {"malts": MALTS}
        elif type == "hops":
            return {"hops": HOPS}
        elif type == "yeasts":
            return {"yeasts": YEASTS}
        elif type is None:
            return {"malts": MALTS, "hops": HOPS, "yeasts": YEASTS}
        else:
            return {"error": f"Unknown catalog type '{type}'. Use 'malts', 'hops', 'yeasts', or None."}

    @tool
    def view_target(self) -> dict:
        """Return the current episode's target style and all target ranges.

        Returns:
            Dict with target_style name and all target thresholds.
        """
        return {
            "target_style": self.config.target_style,
            "og_min": self.config.target_og_min,
            "og_max": self.config.target_og_max,
            "fg_min": self.config.target_fg_min,
            "fg_max": self.config.target_fg_max,
            "abv_min": self.config.target_abv_min,
            "abv_max": self.config.target_abv_max,
            "ibu_min": self.config.target_ibu_min,
            "ibu_max": self.config.target_ibu_max,
            "max_diacetyl_ppb": self.config.max_diacetyl_ppb,
            "max_esters_ppm": self.config.max_esters_ppm,
            "max_fusels_ppm": self.config.max_fusels_ppm,
            "max_acetaldehyde_ppm": self.config.max_acetaldehyde_ppm,
        }

    @tool
    def formulate_recipe(self, grain_bill: list, hop_additions: list,
                         yeast_strain: str) -> dict:
        """Create a new recipe on a fresh batch, consuming one batch credit.

        Args:
            grain_bill: List of dicts, each with 'malt_id' (str) and
                        'percentage' (float).  Percentages must sum to 100±1%.
            hop_additions: List of dicts, each with 'hop_id' (str),
                           'grams' (float), and 'boil_time_min' (int).
            yeast_strain: Valid strain_id from the yeast catalog.

        Returns:
            Dict with 'batch_id' and 'recipe_summary' on success.
            On failure returns an error message dict.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}

        if self.config.total_batches >= self.config.max_batches:
            return {"error": "No batch credits remaining."}

        # Validate grain bill
        malt_dict = _malt_map()
        total_pct = sum(float(g.get("percentage", 0)) for g in grain_bill)
        if abs(total_pct - 100.0) > 1.0:
            return {"error": "Grain bill percentages must sum to 100."}

        for g in grain_bill:
            mid = g.get("malt_id", "")
            if mid not in malt_dict:
                return {"error": f"Unknown malt: {mid}"}
            pct = float(g.get("percentage", 0))
            max_pct = malt_dict[mid]["max_pct"]
            if pct > max_pct:
                return {"error": f"Malt '{mid}' exceeds maximum percentage of {max_pct}%."}

        # Validate hops
        hop_dict = _hop_map()
        for h in hop_additions:
            hid = h.get("hop_id", "")
            if hid not in hop_dict:
                return {"error": f"Unknown hop: {hid}"}

        # Validate yeast
        yeast_map = _yeast_map()
        if yeast_strain not in yeast_map:
            return {"error": f"Unknown yeast strain: {yeast_strain}"}

        # Create batch
        self.config.batch_counter += 1
        batch_id = self.config.batch_counter
        grain_models = [RecipeGrain(**g) for g in grain_bill]
        hop_models = [RecipeHopAddition(**h) for h in hop_additions]
        recipe = Recipe(grain_bill=grain_models, hop_additions=hop_models,
                        yeast_strain=yeast_strain)

        batch = Batch(batch_id=batch_id, recipe=recipe)
        self.config.current_batch = batch
        self.config.total_batches += 1

        # Summary
        grain_summary = [{"malt_id": g.malt_id, "percentage": g.percentage}
                         for g in grain_models]
        hop_summary = [{"hop_id": h.hop_id, "grams": h.grams,
                        "boil_time_min": h.boil_time_min} for h in hop_models]

        return {
            "batch_id": batch_id,
            "recipe_summary": {
                "grain_bill": grain_summary,
                "hop_additions": hop_summary,
                "yeast_strain": yeast_strain,
            }
        }

    @tool
    def execute_mash(self, temp_c: float, duration_min: int) -> dict:
        """Execute the mash for the current batch's recipe.

        Mash temperature and duration determine conversion efficiency and
        wort fermentability (hidden enzyme activity curves).

        Args:
            temp_c: Mash temperature in °C (40–80).
            duration_min: Mash duration in minutes (30–120).

        Returns:
            Dict with mash_temp_c, duration_min, estimated_og, and
            conversion_efficiency_pct label.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "Formulate a recipe first."}

        if batch.phase != "formulation":
            if batch.mash_temp_c is not None:
                return {"error": "This batch has already been mashed."}
            return {"error": "Formulate a recipe first."}

        if temp_c < 40 or temp_c > 80:
            return {"error": "Mash temperature must be between 40°C and 80°C."}
        if duration_min < 30 or duration_min > 120:
            return {"error": "Mash duration must be 30–120 minutes."}

        efficiency = self._mash_efficiency(temp_c, duration_min)
        og = self._compute_og([g.model_dump() for g in batch.recipe.grain_bill],
                              efficiency)
        label = self._mash_efficiency_label(efficiency)

        # Update batch
        batch.phase = "mash"
        batch.mash_temp_c = temp_c
        batch.mash_duration_min = duration_min
        batch.original_gravity = round(og, 4)

        # Compute IBU from hop schedule (using OG for utilization)
        ibu = self._compute_ibu([h.model_dump() for h in batch.recipe.hop_additions], og)
        batch.ibu = ibu

        return {
            "mash_temp_c": temp_c,
            "duration_min": duration_min,
            "estimated_og": round(og, 4),
            "conversion_efficiency_pct": label,
        }

    @tool
    def initiate_fermentation(self, pitch_rate: float, aeration_level: str,
                               initial_temp_c: float) -> dict:
        """Pitch yeast and advance batch to fermentation phase.

        Args:
            pitch_rate: Million cells per mL (0.5–20).
            aeration_level: 'none', 'low', 'medium', or 'high'.
            initial_temp_c: Initial fermentation temperature in °C.

        Returns:
            Dict with batch_id, yeast_strain, pitch_rate, aeration_level,
            initial_temp_c, yeast_count_start.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "Formulate a recipe first."}
        if batch.phase != "mash":
            return {"error": "Batch must be mashed before fermentation."}
        if pitch_rate < 0.5 or pitch_rate > 20:
            return {"error": "Pitch rate must be 0.5–20."}
        if aeration_level not in ("none", "low", "medium", "high"):
            return {"error": "Aeration must be 'none', 'low', 'medium', or 'high'."}

        # Check viable temp range
        strain_id = batch.recipe.yeast_strain
        vlow, vhigh = self._yeast_viable_range(strain_id)
        if initial_temp_c < vlow or initial_temp_c > vhigh:
            return {"error": f"Initial temperature outside viable range for {strain_id}."}

        batch.phase = "fermentation"
        batch.fermenter_temp_c = initial_temp_c
        batch.pitch_rate = pitch_rate
        batch.aeration_level = aeration_level
        batch.fermentation_hours_elapsed = 0
        batch.yeast_count = pitch_rate
        batch.current_gravity = batch.original_gravity
        batch.diacetyl_ppb = 0.0
        batch.esters_ppm = 0.0
        batch.fusels_ppm = 0.0
        batch.acetaldehyde_ppm = 0.0

        return {
            "batch_id": batch.batch_id,
            "yeast_strain": strain_id,
            "pitch_rate": pitch_rate,
            "aeration_level": aeration_level,
            "initial_temp_c": initial_temp_c,
            "yeast_count_start": pitch_rate,
        }

    @tool
    def control_temperature(self, temp_c: float, hours: int) -> dict:
        """Control fermentation temperature for a given duration.

        Sets the fermenter temperature for the specified hours, advancing the
        fermentation simulation.  Each call progresses fermentation by `hours`.

        Args:
            temp_c: Target temperature in °C (0–45).
            hours: Duration in hours (1–72).

        Returns:
            Dict with hours_advanced and current fermentation snapshot.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "Formulate a recipe first."}
        if batch.phase != "fermentation":
            return {"error": "Batch is not in fermentation."}
        if temp_c < 0 or temp_c > 45:
            return {"error": "Temperature outside viable range."}
        if hours < 1 or hours > 72:
            return {"error": "Hours must be between 1 and 72."}
        new_total = batch.fermentation_hours_elapsed + hours
        if new_total > MAX_FERMENTATION_HOURS:
            return {"error": f"Maximum fermentation duration is {MAX_FERMENTATION_HOURS} hours."}

        # Pre-compute fermentation parameters
        strain_id = batch.recipe.yeast_strain
        og_pts = self._compute_og_points(batch.original_gravity)
        fermentability = self._mash_fermentability(batch.mash_temp_c)
        attenuation_pct = YEAST_ATTENUATION.get(strain_id, 80)
        fg_points_target = og_pts * (1.0 - fermentability * attenuation_pct / 100.0)
        total_expected_hours = int(200 / max(0.1, fermentability * attenuation_pct / 100.0))
        total_expected_hours = max(50, min(400, total_expected_hours))
        lag_duration = self._compute_lag_duration(batch)

        # Pitch-rate-dependent ester/fusel scaling factor (inverse relationship)
        # Low pitch = more esters, high pitch = fewer esters
        pr = batch.pitch_rate if batch.pitch_rate is not None else 10.0
        pitch_ester_factor = 10.0 / max(1.0, pr)

        # Snapshot current simulation state into local variables
        elapsed = batch.fermentation_hours_elapsed
        yeast = batch.yeast_count
        cur_grav = batch.current_gravity
        diacetyl = batch.diacetyl_ppb
        esters = batch.esters_ppm
        fusels = batch.fusels_ppm
        acetaldehyde = batch.acetaldehyde_ppm
        diacetyl_rest_done = batch.diacetyl_rest_done
        diacetyl_rest_temp = batch.diacetyl_rest_temp_c
        diacetyl_rest_phase = batch.diacetyl_rest_phase

        # Record temp history entry
        batch.temp_history.append(TempHistoryEntry(hour=elapsed, temp_c=temp_c))
        batch.fermenter_temp_c = temp_c

        # Simulate hour by hour using local variable update
        for _ in range(hours):
            elapsed += 1
            phase = self._calc_fermentation_phase(elapsed, lag_duration,
                                                    total_expected_hours)
            temp_penalty = self._yeast_temp_penalty(strain_id, temp_c)

            # ---- Yeast growth (logistic model) ----
            if phase == "lag":
                growth_rate = 0.01 * temp_penalty["growth_factor"]
                yeast = yeast + yeast * growth_rate
            elif phase == "exponential":
                growth_rate = 0.08 * temp_penalty["growth_factor"]
                carrying = 80.0
                yeast = yeast + yeast * growth_rate * (1.0 - yeast / carrying)
                if yeast > carrying:
                    yeast = carrying
            else:  # stationary
                yeast = yeast * 0.995

            # ---- Gravity drop ----
            if cur_grav is not None and phase in ("exponential", "stationary"):
                cur_points = (cur_grav - 1.0) * 1000.0
                remaining = cur_points - fg_points_target
                if remaining > 0.0 and yeast > 0.0:
                    if phase == "exponential":
                        consumption = 0.3 * (yeast / 40.0) * temp_penalty["growth_factor"]
                    else:
                        consumption = 0.05 * (yeast / 40.0) * temp_penalty["growth_factor"]
                    consumed = min(remaining, max(0.1, consumption))
                    cur_points -= consumed
                    cur_grav = 1.0 + cur_points / 1000.0

            # ---- Off-flavor dynamics ----
            attenuation_frac = 0.0
            cur_pts = (cur_grav - 1.0) * 1000.0
            total_drop = og_pts - fg_points_target
            drop_so_far = og_pts - cur_pts
            if total_drop > 0.0:
                attenuation_frac = drop_so_far / total_drop

            in_diacetyl_window = (16.0 <= temp_c <= 22.0 and
                                  0.40 <= attenuation_frac <= 0.75)

            if phase == "lag":
                diacetyl += 2.0 * temp_penalty["diacetyl_factor"]
                # During lag, esters grow from precursors (inversely with pitch)
                esters += 0.2 * temp_penalty["ester_factor"] * pitch_ester_factor
                fusels += 0.02 * temp_penalty["fusel_factor"]
                acetaldehyde += 1.5 * temp_penalty["acetaldehyde_factor"]

            elif phase == "exponential":
                # Ester production: inversely related to pitch rate
                # High pitch = low esters, low pitch = high esters
                aeration_factor = {"none": 1.0, "low": 0.75, "medium": 0.55, "high": 0.40}
                aer_f = aeration_factor.get(batch.aeration_level, 0.55)
                ester_prod = 1.2 * temp_penalty["ester_factor"] * pitch_ester_factor * aer_f
                esters += ester_prod

                # Fusel production: inversely related to pitch rate (healthier yeast),
                # increases with high aeration, and scales mildly with yeast count.
                fusel_prod = 0.3 * temp_penalty["fusel_factor"] * pitch_ester_factor * (yeast / 40.0)
                if batch.aeration_level == "high":
                    fusel_prod *= 2.0
                elif batch.aeration_level == "low":
                    fusel_prod *= 0.7
                elif batch.aeration_level == "none":
                    fusel_prod *= 0.4
                fusels += fusel_prod

                # Diacetyl production scales with yeast activity
                diacetyl += 3.0 * temp_penalty["diacetyl_factor"] * (yeast / 40.0)
                acetaldehyde += 2.0 * temp_penalty["acetaldehyde_factor"]

                # Diacetyl rest detection
                if in_diacetyl_window and not diacetyl_rest_done:
                    diacetyl_rest_done = True
                    diacetyl_rest_temp = temp_c
                    if attenuation_frac < 0.55:
                        diacetyl_rest_phase = "early"
                    elif attenuation_frac < 0.65:
                        diacetyl_rest_phase = "peak"
                    else:
                        diacetyl_rest_phase = "late"

            else:  # stationary
                esters *= 0.995
                fusels *= 0.998
                if in_diacetyl_window:
                    diacetyl *= 0.85
                else:
                    diacetyl *= 0.98
                acetaldehyde *= 0.97

        # Write all simulation results back to the batch model
        batch.fermentation_hours_elapsed = elapsed
        batch.yeast_count = round(yeast, 2)
        batch.current_gravity = round(cur_grav, 4)
        batch.diacetyl_ppb = round(diacetyl, 1)
        batch.esters_ppm = round(esters, 2)
        batch.fusels_ppm = round(fusels, 2)
        batch.acetaldehyde_ppm = round(acetaldehyde, 2)
        batch.diacetyl_rest_done = diacetyl_rest_done
        batch.diacetyl_rest_temp_c = diacetyl_rest_temp
        if diacetyl_rest_phase is not None:
            batch.diacetyl_rest_phase = diacetyl_rest_phase

        phase = self._calc_fermentation_phase(elapsed, lag_duration,
                                                total_expected_hours)

        return {
            "hours_advanced": hours,
            "current_gravity": batch.current_gravity,
            "yeast_count": batch.yeast_count,
            "diacetyl_ppb": batch.diacetyl_ppb,
            "esters_ppm": batch.esters_ppm,
            "fusels_ppm": batch.fusels_ppm,
            "acetaldehyde_ppm": batch.acetaldehyde_ppm,
            "phase": phase,
            "fermentation_hours_elapsed": batch.fermentation_hours_elapsed,
        }

    @tool
    def sample(self) -> dict:
        """Return a detailed readout of the current batch without advancing time.

        Returns phase-specific data depending on the batch's current phase.

        Returns:
            Dict with phase-specific fields.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "No batch has been formulated."}

        phase = batch.phase

        if phase == "formulation":
            return {
                "phase": "formulation",
                "message": "Recipe formulated but not yet mashed.",
            }

        elif phase == "mash":
            return {
                "phase": "mash",
                "original_gravity": batch.original_gravity,
                "mash_temp_c": batch.mash_temp_c,
                "mash_duration_min": batch.mash_duration_min,
            }

        elif phase == "fermentation":
            # Determine yeast growth phase
            strain_id = batch.recipe.yeast_strain
            og_pts = self._compute_og_points(batch.original_gravity)
            fermentability = self._mash_fermentability(batch.mash_temp_c)
            att_pct = YEAST_ATTENUATION.get(strain_id, 80)
            total_hours = int(200 / max(0.1, fermentability * att_pct / 100.0))
            total_hours = max(50, min(400, total_hours))
            lag = self._compute_lag_duration(batch)
            growth_phase = self._calc_fermentation_phase(
                batch.fermentation_hours_elapsed, lag, total_hours
            )

            return {
                "phase": "fermentation",
                "fermentation_phase": growth_phase,
                "fermentation_hours_elapsed": batch.fermentation_hours_elapsed,
                "current_gravity": batch.current_gravity,
                "yeast_count": batch.yeast_count,
                "diacetyl_ppb": batch.diacetyl_ppb,
                "esters_ppm": batch.esters_ppm,
                "fusels_ppm": batch.fusels_ppm,
                "acetaldehyde_ppm": batch.acetaldehyde_ppm,
                "fermenter_temp_c": batch.fermenter_temp_c,
            }

        elif phase == "conditioning":
            return {
                "phase": "conditioning",
                "conditioning_days": batch.conditioning_days,
                "conditioning_temp_c": batch.conditioning_temp_c,
                "clarity_score": batch.clarity_score,
                "maturity_score": batch.maturity_score,
                "diacetyl_ppb": batch.diacetyl_ppb,
            }

        elif phase == "evaluation":
            return self._evaluation_panel(batch)

        return {"phase": phase}

    def _evaluation_panel(self, batch: Batch) -> dict:
        """Generate the full evaluation panel for a batch."""
        return {
            "phase": "evaluation",
            "batch_id": batch.batch_id,
            "original_gravity": batch.original_gravity,
            "final_gravity": batch.final_gravity,
            "abv": batch.abv,
            "ibu": batch.ibu,
            "diacetyl_ppb": batch.diacetyl_ppb,
            "esters_ppm": batch.esters_ppm,
            "fusels_ppm": batch.fusels_ppm,
            "acetaldehyde_ppm": batch.acetaldehyde_ppm,
            "clarity_score": batch.clarity_score,
            "maturity_score": batch.maturity_score,
            "failed": batch.failed,
            "failure_reason": batch.failure_reason,
        }

    @tool
    def start_conditioning(self, days: int, temp_c: float) -> dict:
        """Advance batch to conditioning phase.

        Cold conditioning improves clarity and flavor maturity.  Very long
        conditioning (>30 days) risks autolysis for low-flocculation yeasts.

        Args:
            days: Days of conditioning (1–60).
            temp_c: Conditioning temperature in °C (0–20).

        Returns:
            Dict with conditioning_days and conditioning_temp_c.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "Formulate a recipe first."}
        if batch.phase not in ("fermentation", "conditioning"):
            return {"error": "Batch must be in fermentation before conditioning."}
        if days < 1 or days > 60:
            return {"error": "Conditioning days must be 1–60."}
        if temp_c < 0 or temp_c > 20:
            return {"error": "Conditioning temperature must be 0–20°C."}

        batch.phase = "conditioning"
        batch.conditioning_days = days
        batch.conditioning_temp_c = temp_c

        # Calculate clarity and maturity
        floc = YEAST_FLOCCULATION.get(batch.recipe.yeast_strain, "medium")
        floc_factor = {"low": 0.6, "medium": 0.8, "high": 1.0}

        # Clarity improves with time and depends on flocculation
        clarity = min(10.0, days * 1.2 * floc_factor.get(floc, 0.8))
        # Temperature effect: colder is better for clarity
        temp_factor = max(0.7, 1.0 - temp_c / 40.0)
        clarity *= temp_factor
        clarity = round(min(10.0, max(0.0, clarity)), 1)

        # Maturity improves with time, diminishing returns
        maturity = min(10.0, days * 0.6)
        if days > 21:
            maturity = min(10.0, 8.5 + (days - 21) * 0.05)
        maturity = round(min(10.0, max(0.0, maturity)), 1)

        batch.clarity_score = clarity
        batch.maturity_score = maturity

        # Off-flavor reduction during conditioning
        if batch.diacetyl_ppb is not None:
            reduction = 1.0 - min(0.95, days * 0.015)
            batch.diacetyl_ppb = round(batch.diacetyl_ppb * reduction, 1)

        # Autolysis check
        if days > 30 and floc == "low":
            batch.failed = True
            batch.failure_reason = "Autolysis: prolonged conditioning with low-flocculation yeast caused meaty off-flavors."
        elif days > 45 and floc == "medium":
            batch.failed = True
            batch.failure_reason = "Autolysis: prolonged conditioning with medium-flocculation yeast caused meaty off-flavors."

        return {
            "conditioning_days": days,
            "conditioning_temp_c": temp_c,
        }

    @tool
    def submit_batch(self) -> dict:
        """Compute final batch metrics and quality scores, then evaluate.

        If all targets are met (style_match >= 80, off-flavors below
        thresholds, clarity >= 50, maturity >= 50), the episode is won.

        Returns:
            Dict with batch_id, success flag, scores, and final measurements.
        """
        batch = self.config.current_batch
        if batch is None:
            return {"error": "Formulate a recipe first."}
        if batch.phase not in ("conditioning", "fermentation"):
            return {"error": "Batch must be conditioned before submission. Call start_conditioning."}
        if batch.phase == "fermentation":
            return {"error": "Batch must be conditioned first. Call start_conditioning."}

        batch.phase = "evaluation"

        # --- Compute FG from the formula (deterministic, full attenuation) ---
        # This represents the beer's final gravity assuming fermentation completes,
        # which is the proper metric for evaluation regardless of the simulation's
        # intermediate gravity readings.
        strain_id = batch.recipe.yeast_strain
        og_pts = self._compute_og_points(batch.original_gravity)
        fermentability = self._mash_fermentability(batch.mash_temp_c)
        att_pct = YEAST_ATTENUATION.get(strain_id, 80)

        fg_points = og_pts * (1.0 - fermentability * att_pct / 100.0)
        fg = 1.0 + fg_points / 1000.0
        batch.final_gravity = round(fg, 4)
        abv = (batch.original_gravity - batch.final_gravity) * 131.25
        batch.abv = round(abv, 2)

        # Off-flavor final values
        if batch.diacetyl_ppb is None:
            batch.diacetyl_ppb = 0.0
        if batch.esters_ppm is None:
            batch.esters_ppm = 0.0
        if batch.fusels_ppm is None:
            batch.fusels_ppm = 0.0
        if batch.acetaldehyde_ppm is None:
            batch.acetaldehyde_ppm = 0.0

        # Clarity and maturity scores (ensure set)
        if batch.clarity_score is None:
            batch.clarity_score = 0.0
        if batch.maturity_score is None:
            batch.maturity_score = 0.0

        # ---- Scoring ----
        # Style match (OG, FG, ABV, IBU)
        style_points = 0

        # OG check
        if self.config.target_og_min <= batch.original_gravity <= self.config.target_og_max:
            style_points += 25
        else:
            mid = (self.config.target_og_min + self.config.target_og_max) / 2
            dist = abs(batch.original_gravity - mid)
            range_w = (self.config.target_og_max - self.config.target_og_min) / 2
            if range_w > 0:
                ratio = max(0, 1.0 - dist / (range_w * 3))
                style_points += int(25 * ratio)

        # FG check
        if self.config.target_fg_min <= batch.final_gravity <= self.config.target_fg_max:
            style_points += 25
        else:
            mid = (self.config.target_fg_min + self.config.target_fg_max) / 2
            dist = abs(batch.final_gravity - mid)
            range_w = (self.config.target_fg_max - self.config.target_fg_min) / 2
            if range_w > 0:
                ratio = max(0, 1.0 - dist / (range_w * 3))
                style_points += int(25 * ratio)

        # ABV check
        if self.config.target_abv_min <= batch.abv <= self.config.target_abv_max:
            style_points += 25
        else:
            mid = (self.config.target_abv_min + self.config.target_abv_max) / 2
            dist = abs(batch.abv - mid)
            range_w = (self.config.target_abv_max - self.config.target_abv_min) / 2
            if range_w > 0:
                ratio = max(0, 1.0 - dist / (range_w * 3))
                style_points += int(25 * ratio)

        # IBU check
        if batch.ibu is not None:
            if self.config.target_ibu_min <= batch.ibu <= self.config.target_ibu_max:
                style_points += 25
            else:
                mid = (self.config.target_ibu_min + self.config.target_ibu_max) / 2
                dist = abs(batch.ibu - mid)
                range_w = (self.config.target_ibu_max - self.config.target_ibu_min) / 2
                if range_w > 0:
                    ratio = max(0, 1.0 - dist / (range_w * 3))
                    style_points += int(25 * ratio)
        else:
            style_points += 0

        style_match_score = min(100, style_points)

        # Off-flavor score
        off_flavor_deductions = 0.0
        if batch.diacetyl_ppb > self.config.max_diacetyl_ppb:
            excess = (batch.diacetyl_ppb - self.config.max_diacetyl_ppb) / self.config.max_diacetyl_ppb
            off_flavor_deductions += min(40, excess * 40)
        if batch.esters_ppm > self.config.max_esters_ppm:
            excess = (batch.esters_ppm - self.config.max_esters_ppm) / self.config.max_esters_ppm
            off_flavor_deductions += min(30, excess * 30)
        if batch.fusels_ppm > self.config.max_fusels_ppm:
            excess = (batch.fusels_ppm - self.config.max_fusels_ppm) / self.config.max_fusels_ppm
            off_flavor_deductions += min(20, excess * 20)
        if batch.acetaldehyde_ppm > self.config.max_acetaldehyde_ppm:
            excess = (batch.acetaldehyde_ppm - self.config.max_acetaldehyde_ppm) / self.config.max_acetaldehyde_ppm
            off_flavor_deductions += min(10, excess * 10)

        # If failed (autolysis/contamination), massive penalty
        if batch.failed:
            off_flavor_deductions += 50

        # Contamination check (deterministic)
        if batch.pitch_rate is not None and batch.pitch_rate < 1.0 and batch.aeration_level == "none":
            if not batch.failed:
                batch.failed = True
                batch.failure_reason = "Contamination: low pitch rate with no aeration allowed wild microbes to establish."
                off_flavor_deductions = max(off_flavor_deductions, 60)

        off_flavor_score = max(0, 100 - off_flavor_deductions)

        # Clarity score (0-100 scale)
        clarity_100 = min(100, batch.clarity_score * 10)

        # Maturity score (0-100 scale)
        maturity_100 = min(100, batch.maturity_score * 10)

        # Determine success
        success = (
            style_match_score >= 80
            and off_flavor_score >= 70
            and clarity_100 >= 50
            and maturity_100 >= 50
            and not batch.failed
        )

        # Build result
        result = {
            "batch_id": batch.batch_id,
            "success": success,
            "style_match_score": style_match_score,
            "off_flavor_score": off_flavor_score,
            "clarity_score": clarity_100,
            "maturity_score": maturity_100,
            "og": batch.original_gravity,
            "fg": batch.final_gravity,
            "abv": batch.abv,
            "ibu": batch.ibu,
            "diacetyl_ppb": batch.diacetyl_ppb,
            "esters_ppm": batch.esters_ppm,
            "fusels_ppm": batch.fusels_ppm,
            "acetaldehyde_ppm": batch.acetaldehyde_ppm,
            "failure_reason": batch.failure_reason,
        }

        if success:
            result["message"] = (
                f"Congratulations! Batch {batch.batch_id} meets all targets "
                f"for {self.config.target_style}."
            )
        else:
            result["message"] = (
                f"Batch {batch.batch_id} did not meet all targets. "
                f"Style match: {style_match_score}/100, "
                f"Off-flavor: {off_flavor_score}/100, "
                f"Clarity: {clarity_100}/100, "
                f"Maturity: {maturity_100}/100."
            )

        # Record summary
        summary = BatchSummary(
            batch_id=batch.batch_id,
            success=success,
            style_match_score=style_match_score,
            off_flavor_score=off_flavor_score,
            clarity_score=clarity_100,
            maturity_score=maturity_100,
        )
        self.config.past_batches.append(summary)

        # Deactivate if won or out of batches
        if success or self.config.total_batches >= self.config.max_batches:
            self.config.is_active = False
            result["episode_won"] = success
        else:
            # Clear current batch so the agent can formulate a new one
            self.config.current_batch = None

        return result

    @tool
    def status(self) -> dict:
        """Return the global BreweryState overview.

        No side effects. Always succeeds.

        Returns:
            Dict with is_active, total_batches, max_batches, current batch
            info, target_style, and past batch summaries.
        """
        current_info = None
        if self.config.current_batch is not None:
            current_info = {
                "batch_id": self.config.current_batch.batch_id,
                "phase": self.config.current_batch.phase,
            }

        return {
            "is_active": self.config.is_active,
            "total_batches": self.config.total_batches,
            "max_batches": self.config.max_batches,
            "current_batch": current_info,
            "target_style": self.config.target_style,
            "known_styles": self.config.known_styles,
            "past_batches": [
                {
                    "batch_id": s.batch_id,
                    "success": s.success,
                    "style_match_score": s.style_match_score,
                    "off_flavor_score": s.off_flavor_score,
                    "clarity_score": s.clarity_score,
                    "maturity_score": s.maturity_score,
                }
                for s in self.config.past_batches
            ],
        }


TOOL_CLASS = FermentFable
