"""
WortWarden — A Craft Brewery Simulation Environment.

The agent manages multiple batches through five brewing stages (recipe → mashing →
boiling → fermenting → conditioning → packaged) and must brew a batch scoring ≥75
quality by discovering hidden biochemical and process interactions.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Union
import math

from src.utils.decorator import tool

# ═══════════════════════════════════════════════════════════════════════════════
# Reference Data
# ═══════════════════════════════════════════════════════════════════════════════

MALT_TYPES: Dict[str, dict] = {
    "pale_2row":  {"name": "Pale 2-Row",     "color_lovibond": 2,   "extract_potential_ppg": 37, "max_pct_of_grist": 100, "base_malt": True},
    "pilsner":    {"name": "Pilsner Malt",    "color_lovibond": 1.5, "extract_potential_ppg": 36, "max_pct_of_grist": 100, "base_malt": True},
    "maris_otter":{"name": "Maris Otter",     "color_lovibond": 3,   "extract_potential_ppg": 37, "max_pct_of_grist": 100, "base_malt": True},
    "vienna":     {"name": "Vienna Malt",     "color_lovibond": 4,   "extract_potential_ppg": 36, "max_pct_of_grist": 80,  "base_malt": True},
    "munich_10":  {"name": "Munich 10L",      "color_lovibond": 10,  "extract_potential_ppg": 35, "max_pct_of_grist": 60,  "base_malt": False},
    "crystal_20": {"name": "Crystal 20L",     "color_lovibond": 20,  "extract_potential_ppg": 34, "max_pct_of_grist": 20,  "base_malt": False},
    "crystal_60": {"name": "Crystal 60L",     "color_lovibond": 60,  "extract_potential_ppg": 34, "max_pct_of_grist": 15,  "base_malt": False},
    "crystal_120":{"name": "Crystal 120L",    "color_lovibond": 120, "extract_potential_ppg": 33, "max_pct_of_grist": 10,  "base_malt": False},
    "chocolate":  {"name": "Chocolate Malt",  "color_lovibond": 350, "extract_potential_ppg": 32, "max_pct_of_grist": 10,  "base_malt": False},
    "roasted_barley":{"name": "Roasted Barley","color_lovibond": 500, "extract_potential_ppg": 32, "max_pct_of_grist": 10,  "base_malt": False},
    "black":      {"name": "Black Malt",      "color_lovibond": 500, "extract_potential_ppg": 32, "max_pct_of_grist": 5,   "base_malt": False},
    "wheat":      {"name": "Wheat Malt",      "color_lovibond": 2,   "extract_potential_ppg": 38, "max_pct_of_grist": 60,  "base_malt": True},
    "flaked_oats":{"name": "Flaked Oats",     "color_lovibond": 1,   "extract_potential_ppg": 32, "max_pct_of_grist": 20,  "base_malt": False},
    "acidulated": {"name": "Acidulated Malt", "color_lovibond": 3,   "extract_potential_ppg": 34, "max_pct_of_grist": 10,  "base_malt": False},
}

HOP_VARIETIES: Dict[str, dict] = {
    "cascade":           {"name": "Cascade",             "alpha_acid_pct": 6.5,  "typical_use": "Aroma/bittering: citrus, grapefruit"},
    "centennial":        {"name": "Centennial",          "alpha_acid_pct": 10.0, "typical_use": "Bittering/aroma: citrus, floral"},
    "chinook":           {"name": "Chinook",             "alpha_acid_pct": 13.0, "typical_use": "Bittering: pine, spicy"},
    "simcoe":            {"name": "Simcoe",              "alpha_acid_pct": 13.0, "typical_use": "Dual-purpose: pine, citrus, berry"},
    "citra":             {"name": "Citra",               "alpha_acid_pct": 12.0, "typical_use": "Aroma: tropical fruit, citrus"},
    "hallertau":         {"name": "Hallertau",           "alpha_acid_pct": 4.0,  "typical_use": "Noble aroma: floral, herbal"},
    "saaz":              {"name": "Saaz",                "alpha_acid_pct": 3.5,  "typical_use": "Noble aroma: mild, earthy"},
    "fuggle":            {"name": "Fuggles",             "alpha_acid_pct": 5.0,  "typical_use": "English aroma: earthy, woody"},
    "east_kent_golding": {"name": "East Kent Goldings",  "alpha_acid_pct": 5.5,  "typical_use": "English aroma: floral, spicy"},
    "willamette":        {"name": "Willamette",          "alpha_acid_pct": 5.0,  "typical_use": "Aroma: floral, fruity"},
}

YEAST_STRAINS: Dict[str, dict] = {
    "us05":        {"name": "American Ale (US-05)",  "type": "ale",   "optimal_min_f": 64, "optimal_max_f": 70, "attenuation_pct": 80, "flocculation": "medium",      "ester_profile": "low/clean",       "notes": "Industry workhorse. Low diacetyl producer."},
    "s04":         {"name": "English Ale (S-04)",    "type": "ale",   "optimal_min_f": 64, "optimal_max_f": 72, "attenuation_pct": 75, "flocculation": "high",         "ester_profile": "moderate/fruity",  "notes": "Good flocculation. Slightly estery."},
    "w34_70":      {"name": "Lager (W34/70)",        "type": "lager", "optimal_min_f": 50, "optimal_max_f": 58, "attenuation_pct": 82, "flocculation": "medium-high",  "ester_profile": "very low/clean",  "notes": "Crisp lager profile. Requires diacetyl rest."},
    "belgian_abbey":{"name": "Belgian Abbey",         "type": "ale",   "optimal_min_f": 68, "optimal_max_f": 78, "attenuation_pct": 78, "flocculation": "medium",      "ester_profile": "high/phenolic",   "notes": "Produces clove, spice, dark fruit esters."},
    "kveik":       {"name": "Kveik (Voss)",           "type": "ale",   "optimal_min_f": 77, "optimal_max_f": 100,"attenuation_pct": 78, "flocculation": "low",          "ester_profile": "moderate/citrusy","notes": "Extremely heat-tolerant. Fast fermentation."},
    "london_iii":  {"name": "London Ale III",         "type": "ale",   "optimal_min_f": 64, "optimal_max_f": 74, "attenuation_pct": 78, "flocculation": "medium",      "ester_profile": "moderate/fruity", "notes": "Popular for hazies. Tropical esters."},
}

BJCP_STYLES: List[dict] = [
    {"name": "American Pale Ale",  "og_min": 1.045, "og_max": 1.060, "fg_min": 1.010, "fg_max": 1.015, "ibu_min": 30, "ibu_max": 50,  "srm_min": 5,  "srm_max": 10,  "abv_min": 4.5, "abv_max": 6.2, "bu_gu_target": 0.8},
    {"name": "American IPA",       "og_min": 1.056, "og_max": 1.070, "fg_min": 1.008, "fg_max": 1.014, "ibu_min": 40, "ibu_max": 70,  "srm_min": 6,  "srm_max": 14,  "abv_min": 5.5, "abv_max": 7.5, "bu_gu_target": 0.95},
    {"name": "American Stout",     "og_min": 1.050, "og_max": 1.075, "fg_min": 1.012, "fg_max": 1.020, "ibu_min": 35, "ibu_max": 60,  "srm_min": 30, "srm_max": 40,  "abv_min": 4.0, "abv_max": 6.5, "bu_gu_target": 0.75},
    {"name": "Irish Stout",        "og_min": 1.036, "og_max": 1.044, "fg_min": 1.007, "fg_max": 1.011, "ibu_min": 25, "ibu_max": 45,  "srm_min": 25, "srm_max": 40,  "abv_min": 3.2, "abv_max": 4.5, "bu_gu_target": 0.95},
    {"name": "Munich Helles",      "og_min": 1.045, "og_max": 1.051, "fg_min": 1.008, "fg_max": 1.012, "ibu_min": 16, "ibu_max": 22,  "srm_min": 3,  "srm_max": 5,   "abv_min": 4.7, "abv_max": 5.4, "bu_gu_target": 0.45},
    {"name": "German Pilsner",     "og_min": 1.044, "og_max": 1.050, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 25, "ibu_max": 45,  "srm_min": 2,  "srm_max": 4,   "abv_min": 4.4, "abv_max": 5.2, "bu_gu_target": 0.8},
    {"name": "English Porter",     "og_min": 1.040, "og_max": 1.052, "fg_min": 1.008, "fg_max": 1.014, "ibu_min": 20, "ibu_max": 30,  "srm_min": 20, "srm_max": 30,  "abv_min": 4.0, "abv_max": 5.4, "bu_gu_target": 0.6},
    {"name": "American Wheat",     "og_min": 1.040, "og_max": 1.055, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 15, "ibu_max": 30,  "srm_min": 3,  "srm_max": 6,   "abv_min": 4.0, "abv_max": 5.5, "bu_gu_target": 0.55},
    {"name": "Sweet Stout",        "og_min": 1.044, "og_max": 1.060, "fg_min": 1.012, "fg_max": 1.024, "ibu_min": 20, "ibu_max": 40,  "srm_min": 30, "srm_max": 40,  "abv_min": 4.0, "abv_max": 6.0, "bu_gu_target": 0.55},
    {"name": "Blonde Ale",         "og_min": 1.038, "og_max": 1.054, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 15, "ibu_max": 28,  "srm_min": 3,  "srm_max": 6,   "abv_min": 3.8, "abv_max": 5.5, "bu_gu_target": 0.5},
]

AVAILABLE_YEAST_STRAIN_IDS = ["us05", "s04", "w34_70", "belgian_abbey", "kveik", "london_iii"]

# ═══════════════════════════════════════════════════════════════════════════════
# Pydantic Models (Database Schema)
# ═══════════════════════════════════════════════════════════════════════════════

class Batch(BaseModel):
    """A single beer batch moving through the brewing process."""
    batch_id: str = Field(..., description="Auto-generated identifier e.g. batch_001")
    stage: str = Field(default="recipe", description="Current stage: recipe, mashing, boiling, fermenting, conditioning, packaged")
    stage_day: int = Field(default=0, ge=0, le=365, description="Days elapsed since entering current stage")
    recipe_grist: Optional[Dict[str, float]] = Field(default=None, description="Maps malt_type -> pounds")
    recipe_hop_schedule: Optional[List[Dict[str, Any]]] = Field(default=None, description="Hop additions: [{variety, amount_oz, boil_time_min}]")
    recipe_water_profile: Dict[str, float] = Field(default={"so4_ppm": 50.0, "cl_ppm": 50.0}, description="Water chemistry in ppm")
    recipe_target_og: Optional[float] = Field(default=None, description="Target original gravity from grist")
    mash_temp_f: Optional[float] = Field(default=None, description="Mash temperature in °F")
    mash_duration_min: Optional[int] = Field(default=None, description="Mash duration in minutes")
    og_achieved: Optional[float] = Field(default=None, description="Original gravity achieved after mashing")
    fg_final: Optional[float] = Field(default=None, description="Final gravity after fermentation")
    fermentation_temp_f: Optional[float] = Field(default=None, description="Fermentation temperature in °F")
    yeast_strain_used: Optional[str] = Field(default=None, description="Yeast strain used")
    pitch_rate: str = Field(default="normal", description="Pitch rate: low, normal, high")
    diacetyl_rest_performed: bool = Field(default=False, description="Whether diacetyl rest was performed")
    diacetyl_rest_days: int = Field(default=0, ge=0, le=7, description="Days of diacetyl rest")
    conditioning_days: int = Field(default=0, ge=0, description="Total days spent conditioning")
    abv: Optional[float] = Field(default=None, description="Alcohol by volume")
    ibu: Optional[float] = Field(default=None, description="International Bitterness Units")
    srm: Optional[float] = Field(default=None, description="Standard Reference Method color")
    quality_score: Optional[float] = Field(default=None, description="Composite quality score 0-100, set when packaged")
    sensory_notes: List[str] = Field(default=[], description="Flavor descriptors from sensory panel")
    off_flavors_detected: List[str] = Field(default=[], description="Off-flavor categories detected")
    attenuation_pct: Optional[float] = Field(default=None, description="Apparent attenuation percentage")
    # Internal hidden tracking (not exposed via view_batch)
    dms_risk: bool = Field(default=False, exclude=True)
    oxidation_level: int = Field(default=0, ge=0, exclude=True)
    fusel_penalty: bool = Field(default=False, exclude=True)
    diacetyl_precursor_level: float = Field(default=1.0, ge=0.0, le=1.0, exclude=True)
    acetaldehyde_risk: bool = Field(default=False, exclude=True)


class QCTestResult(BaseModel):
    """Results from a quality-control test on a packaged batch."""
    test_id: str = Field(..., description="Auto-generated test identifier")
    batch_id: str = Field(..., description="Batch that was tested")
    test_type: str = Field(..., description="One of: gravity, ibu, ph, diacetyl_force, sensory_panel, microscope")
    readings: Dict[str, Any] = Field(default={}, description="Key-value pairs of test results")
    day_performed: int = Field(..., ge=0, description="Day the test was conducted")


class Inventory(BaseModel):
    """Ingredients and supplies on hand."""
    malt_stock: Dict[str, float] = Field(default={
        "pale_2row": 100.0, "pilsner": 0.0, "maris_otter": 0.0, "vienna": 0.0,
        "munich_10": 0.0, "crystal_20": 20.0, "crystal_60": 10.0, "crystal_120": 0.0,
        "chocolate": 10.0, "roasted_barley": 10.0, "black": 0.0, "wheat": 0.0,
        "flaked_oats": 0.0, "acidulated": 0.0,
    }, description="Maps malt type -> pounds remaining")
    hop_stock: Dict[str, float] = Field(default={
        "cascade": 8.0, "centennial": 6.0, "hallertau": 4.0, "fuggle": 4.0,
    }, description="Maps hop variety -> ounces remaining")
    yeast_generations: Dict[str, int] = Field(default={
        "us05": 0, "s04": 0, "w34_70": 0, "belgian_abbey": 0,
    }, description="Maps yeast strain -> current generation number")
    yeast_viability_pct: Dict[str, float] = Field(default={
        "us05": 95.0, "s04": 95.0, "w34_70": 95.0, "belgian_abbey": 95.0,
    }, description="Maps yeast strain -> estimated viability percentage")


class BreweryState(BaseModel):
    """Top-level scenario model holding the full brewery state."""
    day: int = Field(default=0, ge=0, le=365, description="Current simulated day")
    is_active: bool = Field(default=True, description="False after win/loss/call limit")
    total_calls: int = Field(default=0, ge=0, le=300, description="Cumulative tool calls")
    budget: int = Field(default=200, ge=0, le=500, description="Remaining budget units")
    batch_counter: int = Field(default=0, ge=0, description="Counter for assigning batch_ids")
    yeast_strains_available: List[str] = Field(default=["us05", "s04", "w34_70", "belgian_abbey"],
                                                description="Yeast strains in inventory")
    hop_varieties_available: List[str] = Field(default=["cascade", "centennial", "hallertau", "fuggles"],
                                                description="Hop varieties in inventory")
    malt_types_available: List[str] = Field(default=list(MALT_TYPES.keys()),
                                            description="Grain bill options")
    last_event_log: List[str] = Field(default=[], description="Key events from most recent advance_time")
    batches: Dict[str, Batch] = Field(default={}, description="Active batches keyed by batch_id")
    qc_test_results: List[QCTestResult] = Field(default=[], description="All QC test results")
    inventory: Inventory = Field(default=Inventory(), description="Ingredients and supplies on hand")
    qc_test_counter: int = Field(default=0, ge=0, description="Counter for assigning test_ids")


DATABASE_SCHEMA = [Batch, QCTestResult, Inventory, BreweryState]


# ═══════════════════════════════════════════════════════════════════════════════
# Environment Class
# ═══════════════════════════════════════════════════════════════════════════════

class WortWarden:
    """Craft brewery simulation environment."""

    def __init__(self, config: dict):
        self.config = BreweryState(**config)

    # ── Validation Helpers ──────────────────────────────────────────────────

    def _check_active(self) -> None:
        """Raise ValueError if environment is no longer active."""
        if not self.config.is_active:
            raise ValueError("Environment is no longer active (episode ended).")

    def _check_budget(self, cost: int) -> None:
        """Raise ValueError if budget insufficient."""
        if self.config.budget < cost:
            raise ValueError(f"BUDGET EXHAUSTED: need {cost} but only {self.config.budget} remaining.")

    def _get_batch(self, batch_id: str) -> Batch:
        """Get batch by id, raise if not found."""
        if batch_id not in self.config.batches:
            raise ValueError(f"Batch '{batch_id}' not found.")
        return self.config.batches[batch_id]

    def _check_stage(self, batch: Batch, expected_stage: str) -> None:
        """Raise if batch is not at the expected stage."""
        if batch.stage != expected_stage:
            raise ValueError(f"Batch '{batch.batch_id}' is at stage '{batch.stage}', expected '{expected_stage}'.")

    def _increment_calls(self) -> None:
        """Increment total_calls and check limit."""
        self.config.total_calls += 1
        if self.config.total_calls >= 300:
            self.config.is_active = False

    def _spend_budget(self, amount: int) -> None:
        """Deduct from budget, raise if insufficient."""
        self._check_budget(amount)
        self.config.budget -= amount

    def _next_batch_id(self) -> str:
        """Generate the next batch id deterministically."""
        self.config.batch_counter += 1
        return f"batch_{self.config.batch_counter:03d}"

    def _next_test_id(self) -> str:
        """Generate the next test id deterministically."""
        self.config.qc_test_counter += 1
        return f"test_{self.config.qc_test_counter:03d}"

    # ── Core Computation Helpers ────────────────────────────────────────────

    def _compute_target_og(self, grist: Dict[str, float], total_lbs: float) -> float:
        """Compute target OG from grist using PPG.

        Uses a commercial-scale batch volume (45 gal) so that
        a 50-200 lb grist produces realistic OG (1.020–1.120).
        total_points = sum(lbs * ppg for each malt)
        SG = 1 + (total_points * efficiency / batch_vol) / 1000
        """
        total_points = 0.0
        for malt_id, lbs in grist.items():
            info = MALT_TYPES[malt_id]
            total_points += lbs * info["extract_potential_ppg"]
        batch_vol = 45.0
        efficiency = 0.65
        sg_points = (total_points * efficiency) / batch_vol
        og = 1.0 + sg_points / 1000.0
        # Clamp to valid range
        return max(1.020, min(1.120, round(og, 4)))

    def _compute_srm(self, grist: Dict[str, float], total_lbs: float) -> float:
        """Compute SRM (color) from grist using Morey formula.

        MCU = (malt_color_lovibond * lbs) / batch_vol_gallons
        SRM = 1.4922 * MCU^0.6859
        Uses 30 gal batch volume for realistic SRM values.
        """
        batch_vol = 30.0
        mcu = 0.0
        for malt_id, lbs in grist.items():
            info = MALT_TYPES[malt_id]
            mcu += info["color_lovibond"] * lbs / batch_vol
        if mcu <= 0:
            return 0.0
        srm = 1.4922 * (mcu ** 0.6859)
        return round(srm, 2)

    def _compute_ibu_from_schedule(self, hop_schedule: List[Dict[str, Any]], boil_duration_min: int) -> float:
        """Compute IBU from hop schedule.

        Utilization factors based on boil_time_min:
        - 60+ min: full utilization (~30% of alpha acids)
        - 30 min: ~20%
        - 15 min: ~10%
        - 5 min: ~5%
        - 0 min (dry-hop): 0%
        """
        total_ibu = 0.0
        batch_vol = 5.5

        for addition in hop_schedule:
            variety = addition["variety"]
            amount_oz = addition["amount_oz"]
            boil_time = addition.get("boil_time_min", 60)

            alpha_pct = HOP_VARIETIES[variety]["alpha_acid_pct"]

            # If actual boil duration is shorter than hop boil_time, use actual boil duration
            actual_boil = min(boil_time, boil_duration_min) if boil_time > 0 else 0

            if actual_boil >= 60:
                utilization = 0.30
            elif actual_boil >= 45:
                utilization = 0.25
            elif actual_boil >= 30:
                utilization = 0.20
            elif actual_boil >= 20:
                utilization = 0.15
            elif actual_boil >= 10:
                utilization = 0.10
            elif actual_boil >= 5:
                utilization = 0.05
            elif actual_boil >= 1:
                utilization = 0.02
            else:
                utilization = 0.0

            # IBU = (ounces * alpha_acid_pct * utilization * 7489) / (batch_vol * 1000)
            ibu_contribution = (amount_oz * alpha_pct * utilization * 7489) / (batch_vol * 1000)
            total_ibu += ibu_contribution

        return round(total_ibu, 2)

    def _compute_mash_efficiency(self, mash_temp_f: float, mash_duration_min: int) -> float:
        """Compute mash extraction efficiency.

        Peaks around 152°F. Efficiency drops as temp deviates.
        """
        optimal_temp = 152.0
        deviation = abs(mash_temp_f - optimal_temp)
        efficiency_penalty = deviation * 0.005  # 0.5% per °F deviation
        base_efficiency = 0.85
        efficiency = max(0.70, base_efficiency - efficiency_penalty)
        # Duration bonus: longer mash -> slightly more efficient (diminishing)
        duration_bonus = min(0.05, mash_duration_min / 120.0 * 0.05)
        return min(0.92, efficiency + duration_bonus)

    def _compute_fermentability(self, mash_temp_f: float) -> float:
        """Compute fermentability ratio based on mash temp.

        Low mash (147-150°F): high fermentability (75-82%)
        Medium mash (151-154°F): intermediate (65-75%)
        High mash (155-158°F): low fermentability (55-65%)
        """
        if mash_temp_f <= 148:
            return 0.82
        elif mash_temp_f <= 150:
            return 0.78
        elif mash_temp_f <= 152:
            return 0.72
        elif mash_temp_f <= 154:
            return 0.66
        elif mash_temp_f <= 156:
            return 0.60
        else:
            return 0.55

    def _compute_fg_and_attenuation(
        self, batch: Batch, yeast_info: dict
    ) -> tuple:
        """Compute final gravity and attenuation percentage."""
        og = batch.og_achieved
        if og is None:
            og = batch.recipe_target_og
        if og is None:
            og = 1.050

        # Base fermentability from mash temp
        fermentability = self._compute_fermentability(batch.mash_temp_f)

        # Yeast attenuation factor
        yeast_atten = yeast_info["attenuation_pct"] / 100.0

        # Pitch rate factor
        pitch_rate_factors = {"low": 0.90, "normal": 1.0, "high": 1.05}
        pitch_factor = pitch_rate_factors.get(batch.pitch_rate, 1.0)

        # Yeast viability factor
        viability = self.config.inventory.yeast_viability_pct.get(batch.yeast_strain_used, 95.0)
        viability_factor = 0.4 + 0.6 * (viability / 100.0)
        if viability < 40:
            # Stuck fermentation risk - FG will be higher
            stuck_penalty = 1.0 - (40.0 - viability) / 100.0
            viability_factor = min(viability_factor, stuck_penalty)

        # Fermentation temp effect on attenuation
        temp = batch.fermentation_temp_f
        opt_min = yeast_info["optimal_min_f"]
        opt_max = yeast_info["optimal_max_f"]
        if temp < opt_min:
            temp_factor = 0.90  # Cold sluggish
        elif temp > opt_max:
            excess = temp - opt_max
            temp_factor = max(0.75, 1.0 - excess * 0.03)  # Hot stress reduces attenuation
        else:
            temp_factor = 1.0

        # Combined attenuation
        effective_atten = fermentability * yeast_atten * pitch_factor * viability_factor * temp_factor
        effective_atten = max(0.40, min(0.90, effective_atten))

        # FG = OG - (OG - 1) * effective_atten
        fg = og - (og - 1.0) * effective_atten
        fg = max(1.001, round(fg, 4))

        actual_atten = ((og - fg) / (og - 1.0)) * 100.0 if og > 1.0 else 0.0

        return fg, round(actual_atten, 2)

    def _compute_abv(self, og: float, fg: float) -> float:
        """Compute ABV from OG and FG."""
        return round((og - fg) * 131.25, 2)

    def _assess_off_flavors(self, batch: Batch) -> List[str]:
        """Determine what off-flavors are present."""
        off_flavors = []

        # Diacetyl - if no rest performed or ineffective
        if batch.diacetyl_rest_performed:
            if batch.diacetyl_rest_days >= 2 and batch.diacetyl_precursor_level < 0.5:
                pass  # Clean
            elif batch.diacetyl_precursor_level < 0.7:
                off_flavors.append("diacetyl_trace")
            else:
                off_flavors.append("diacetyl_detected")
        else:
            # No rest at all
            off_flavors.append("diacetyl_detected")

        # DMS - if boil < 45 min and base malts used
        if batch.dms_risk:
            off_flavors.append("DMS_detected")

        # Fusel alcohols - if fermentation temp too high
        if batch.fusel_penalty:
            off_flavors.append("fusel_detected")

        # Acetaldehyde - if yeast viability low
        if batch.acetaldehyde_risk:
            off_flavors.append("acetaldehyde_detected")

        # Oxidation
        if batch.oxidation_level >= 6:
            off_flavors.append("oxidation_high")
        elif batch.oxidation_level >= 3:
            off_flavors.append("oxidation_trace")

        # Inappropriate phenolics for some yeast strains
        # (Belgian Abbey producing phenols is appropriate; others producing them isn't)
        yeast = batch.yeast_strain_used
        if yeast and yeast != "belgian_abbey":
            # Check if fermentation temp was far above optimal for non-Belgian strains
            if yeast in YEAST_STRAINS:
                info = YEAST_STRAINS[yeast]
                if batch.fermentation_temp_f and batch.fermentation_temp_f > info["optimal_max_f"] + 8:
                    off_flavors.append("phenolic_detected")

        return off_flavors

    def _find_closest_style(self, og: float, fg: float, ibu: float, srm: float, abv: float) -> dict:
        """Find the closest matching BJCP style based on all parameters."""
        best_style = None
        best_distance = float("inf")

        for style in BJCP_STYLES:
            # Compute normalized distance for each parameter
            def dist(val, vmin, vmax):
                if val < vmin:
                    return (vmin - val) / (vmax - vmin + 0.001)
                elif val > vmax:
                    return (val - vmax) / (vmax - vmin + 0.001)
                else:
                    return 0.0

            d_og = dist(og, style["og_min"], style["og_max"])
            d_fg = dist(fg, style["fg_min"], style["fg_max"])
            d_ibu = dist(ibu, style["ibu_min"], style["ibu_max"])
            d_srm = dist(srm, style["srm_min"], style["srm_max"])
            d_abv = dist(abv, style["abv_min"], style["abv_max"])

            distance = d_og + d_fg + d_ibu + d_srm + d_abv

            if distance < best_distance:
                best_distance = distance
                best_style = style

        return best_style

    def _compute_quality_score(self, batch: Batch) -> float:
        """Compute the composite quality score for a packaged batch."""
        og = batch.og_achieved or batch.recipe_target_og or 1.050
        fg = batch.fg_final or 1.010
        ibu = batch.ibu or 0
        srm = batch.srm or 0
        abv = batch.abv or 0
        attenuation = batch.attenuation_pct or 0

        # 1. Balance (60 pts)
        closest = self._find_closest_style(og, fg, ibu, srm, abv)
        style = closest if closest else BJCP_STYLES[0]

        balance_score = 60.0
        # Penalty for each parameter outside range
        def range_penalty(val, vmin, vmax, max_penalty=10):
            if vmin <= val <= vmax:
                return 0
            if val < vmin:
                return min(max_penalty, (vmin - val) / ((vmax - vmin) + 0.001) * max_penalty)
            else:
                return min(max_penalty, (val - vmax) / ((vmax - vmin) + 0.001) * max_penalty)

        balance_score -= range_penalty(og, style["og_min"], style["og_max"])
        balance_score -= range_penalty(fg, style["fg_min"], style["fg_max"])
        balance_score -= range_penalty(ibu, style["ibu_min"], style["ibu_max"])
        balance_score -= range_penalty(srm, style["srm_min"], style["srm_max"])
        balance_score -= range_penalty(abv, style["abv_min"], style["abv_max"])

        # BU:GU ratio check
        bu_gu = ibu / (og * 1000 - 1000) if og > 1 else 0
        target_bu_gu = style["bu_gu_target"]
        bu_gu_penalty = abs(bu_gu - target_bu_gu) / target_bu_gu * 8 if target_bu_gu > 0 else 0
        balance_score -= min(8, bu_gu_penalty)

        # Attenuation match
        expected_atten_low = ((og - style["fg_max"]) / (og - 1)) * 100 if og > 1 else 70
        expected_atten_high = ((og - style["fg_min"]) / (og - 1)) * 100 if og > 1 else 80
        if attenuation < expected_atten_low:
            balance_score -= min(8, (expected_atten_low - attenuation) / 5 * 2)
        elif attenuation > expected_atten_high:
            balance_score -= min(8, (attenuation - expected_atten_high) / 5 * 2)

        balance_score = max(0, balance_score)

        # 2. Off-flavor penalty (0 to -30)
        off_flavor_penalty = 0
        for off in batch.off_flavors_detected:
            if off == "diacetyl_detected":
                off_flavor_penalty += 10
            elif off == "diacetyl_trace":
                off_flavor_penalty += 4
            elif off == "DMS_detected":
                off_flavor_penalty += 8
            elif off == "fusel_detected":
                off_flavor_penalty += 12
            elif off == "acetaldehyde_detected":
                off_flavor_penalty += 5
            elif off == "oxidation_high":
                off_flavor_penalty += 15
            elif off == "oxidation_trace":
                off_flavor_penalty += 5
            elif off == "phenolic_detected":
                off_flavor_penalty += 8

        # 3. Esters/Phenols appropriateness (15 pts)
        ester_score = 7.0
        yeast = batch.yeast_strain_used
        if yeast and yeast in YEAST_STRAINS:
            yeast_info = YEAST_STRAINS[yeast]
            ep = yeast_info["ester_profile"]

            # Determine if esters match style
            style_name = style["name"].lower()
            if "ipa" in style_name or "pale" in style_name:
                # IPA/APA: moderate esters OK
                if ep == "low/clean":
                    pass  # Neutral
                elif ep in ("moderate/fruity", "moderate/citrusy"):
                    ester_score += 2  # Can be pleasant
                elif ep == "high/phenolic":
                    ester_score -= 3  # Too much for style
            elif "lager" in style_name or "helles" in style_name or "pils" in style_name:
                # Clean lager styles: low esters preferred
                if ep == "very low/clean" or ep == "low/clean":
                    ester_score += 3
                elif ep == "high/phenolic":
                    ester_score -= 5
                else:
                    ester_score -= 2
            elif "stout" in style_name or "porter" in style_name:
                # Dark beers: low-moderate esters OK
                if ep == "high/phenolic":
                    ester_score -= 3
                elif ep in ("moderate/fruity", "moderate/citrusy"):
                    ester_score += 1
            elif "belgian" in style_name:
                # Belgian styles expect phenols
                if ep == "high/phenolic":
                    ester_score += 5
                else:
                    ester_score -= 3
            else:
                # Other styles
                if ep == "high/phenolic":
                    ester_score -= 2

            # Check fermentation temp deviation from optimal
            temp = batch.fermentation_temp_f
            if temp:
                opt_min = yeast_info["optimal_min_f"]
                opt_max = yeast_info["optimal_max_f"]
                if temp < opt_min:
                    ester_score -= 2  # Under-attenuated, sluggish
                elif temp > opt_max + 5:
                    ester_score -= 3  # Excessive esters/fusel
                elif temp > opt_max:
                    ester_score -= 1  # Slightly elevated esters
                elif opt_min <= temp <= opt_max:
                    ester_score += 1  # In optimal range

        ester_score = max(-5, min(15, ester_score))

        # 4. Conditioning bonus (0 to +15)
        cond_days = batch.conditioning_days
        if cond_days <= 2:
            cond_bonus = 0
        elif cond_days <= 7:
            cond_bonus = 8
        elif cond_days <= 14:
            cond_bonus = 12
        elif cond_days <= 30:
            cond_bonus = 15
        else:
            # Past 30 days, bonus declines
            cond_bonus = max(0, 15 - (cond_days - 30) * 3)

        # 5. Water chemistry match (0 to +10)
        water = batch.recipe_water_profile
        so4 = water.get("so4_ppm", 50)
        cl = water.get("cl_ppm", 50)
        ratio = so4 / max(cl, 1)

        # Determine if ratio is appropriate for style
        style_name = style["name"].lower()
        if any(x in style_name for x in ["ipa", "pale ale", "pilsner"]):
            # Hoppy styles benefit from higher SO4:Cl
            if ratio >= 3.0:
                water_score = 10
            elif ratio >= 2.0:
                water_score = 8
            elif ratio >= 1.0:
                water_score = 6
            else:
                water_score = 3
        elif any(x in style_name for x in ["stout", "porter", "helles", "sweet"]):
            # Malty styles benefit from lower SO4:Cl
            if ratio <= 0.5:
                water_score = 10
            elif ratio <= 1.0:
                water_score = 8
            elif ratio <= 2.0:
                water_score = 6
            else:
                water_score = 3
        else:
            # Balanced styles benefit from balanced ratio
            if 0.5 <= ratio <= 2.0:
                water_score = 10
            elif 0.3 <= ratio <= 3.0:
                water_score = 7
            else:
                water_score = 4

        composite = balance_score - off_flavor_penalty + ester_score + cond_bonus + water_score
        composite = max(0, min(100, round(composite, 2)))

        return composite

    # ── Agent Tools ─────────────────────────────────────────────────────────

    @tool
    def design_recipe(self, batch_id: str, grist: dict, hop_schedule: list, water_profile: dict = None) -> dict:
        """Create a recipe for a new batch in 'recipe' stage.

        Computes target OG, SRM, and IBU from the grist and hop schedule.
        Deducts 30 budget for base ingredients.

        Args:
            batch_id: The batch identifier.
            grist: Maps malt type name (string) to pounds (float). Total must be 50-200 lbs.
            hop_schedule: List of dicts, each with 'variety' (string), 'amount_oz' (float),
                         and 'boil_time_min' (int).
            water_profile: Optional dict with 'so4_ppm' and 'cl_ppm'. Defaults to
                          {'so4_ppm': 50, 'cl_ppm': 50}.

        Returns:
            Dict with batch_id, computed OG, SRM, IBU, and total_lbs.

        Raises:
            ValueError: If validation fails or budget insufficient.
        """
        self._check_active()

        # If batch_id already exists, check it's in recipe stage
        if batch_id in self.config.batches:
            batch = self._get_batch(batch_id)
            self._check_stage(batch, "recipe")

        # Validate grist
        if not grist:
            raise ValueError("Grist must not be empty.")
        total_lbs = sum(float(v) for v in grist.values())
        if total_lbs < 50 or total_lbs > 200:
            raise ValueError(f"Total grist weight {total_lbs:.1f} lbs must be between 50 and 200 lbs.")

        # Validate all malt types exist and respect max percentages
        for malt_id, lbs in grist.items():
            if malt_id not in MALT_TYPES:
                raise ValueError(f"Unknown malt type: '{malt_id}'.")
            info = MALT_TYPES[malt_id]
            pct = (lbs / total_lbs) * 100.0
            if pct > info["max_pct_of_grist"]:
                raise ValueError(f"Malt '{malt_id}' used at {pct:.1f}% but max is {info['max_pct_of_grist']}% of grist.")

        # Validate hop schedule
        if not hop_schedule:
            raise ValueError("Hop schedule must not be empty.")
        for addition in hop_schedule:
            variety = addition.get("variety", "")
            if variety not in HOP_VARIETIES:
                raise ValueError(f"Unknown hop variety: '{variety}'.")
            amount = addition.get("amount_oz", 0)
            if amount <= 0:
                raise ValueError(f"Hop amount must be positive, got {amount}.")
            boil_time = addition.get("boil_time_min", 0)
            if boil_time < 0 or boil_time > 120:
                raise ValueError(f"Boil time must be 0-120 min, got {boil_time}.")

        # Check hop stock availability
        for addition in hop_schedule:
            variety = addition["variety"]
            amount = addition["amount_oz"]
            available = self.config.inventory.hop_stock.get(variety, 0)
            if available < amount:
                raise ValueError(f"Insufficient hops: need {amount}oz of '{variety}' but only {available}oz available.")

        # Check malt stock availability
        for malt_id, lbs in grist.items():
            available = self.config.inventory.malt_stock.get(malt_id, 0)
            if available < lbs:
                raise ValueError(f"Insufficient malt: need {lbs}lbs of '{malt_id}' but only {available}lbs available.")

        # Process water profile
        if water_profile is None:
            water_profile = {"so4_ppm": 50.0, "cl_ppm": 50.0}
        else:
            water_profile = {
                "so4_ppm": float(water_profile.get("so4_ppm", 50)),
                "cl_ppm": float(water_profile.get("cl_ppm", 50)),
            }

        self._increment_calls()
        # Spend budget
        self._spend_budget(30)

        # Consume ingredients from stock
        for malt_id, lbs in grist.items():
            self.config.inventory.malt_stock[malt_id] -= lbs
        for addition in hop_schedule:
            self.config.inventory.hop_stock[addition["variety"]] -= addition["amount_oz"]

        # Compute recipe values
        target_og = self._compute_target_og(grist, total_lbs)
        srm = self._compute_srm(grist, total_lbs)
        ibu = self._compute_ibu_from_schedule(hop_schedule, 60)  # Full IBU calculation

        # Create or update batch
        if batch_id in self.config.batches:
            batch = self.config.batches[batch_id]
        else:
            batch = Batch(batch_id=batch_id)
            self.config.batches[batch_id] = batch

        batch.stage = "recipe"
        batch.stage_day = 0
        batch.recipe_grist = grist
        batch.recipe_hop_schedule = hop_schedule
        batch.recipe_water_profile = water_profile
        batch.recipe_target_og = target_og
        batch.srm = srm
        batch.ibu = ibu

        return {
            "batch_id": batch_id,
            "target_og": target_og,
            "srm": srm,
            "ibu": ibu,
            "total_lbs": total_lbs,
        }

    @tool
    def start_mash(self, batch_id: str, mash_temp_f: float, mash_duration_min: int) -> dict:
        """Transition batch from 'recipe' to 'mashing'. Set mash parameters.

        Args:
            batch_id: The batch identifier.
            mash_temp_f: Mash temperature in °F (140-170).
            mash_duration_min: Mash duration in minutes (30-120).

        Returns:
            Dict confirming mash started with parameters.

        Raises:
            ValueError: If validation fails.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "recipe")

        if mash_temp_f < 140 or mash_temp_f > 170:
            raise ValueError(f"Mash temperature {mash_temp_f}°F must be between 140 and 170°F.")
        if mash_duration_min < 30 or mash_duration_min > 120:
            raise ValueError(f"Mash duration {mash_duration_min} min must be between 30 and 120 min.")

        self._increment_calls()

        batch.stage = "mashing"
        batch.stage_day = 0
        batch.mash_temp_f = mash_temp_f
        batch.mash_duration_min = mash_duration_min

        return {
            "batch_id": batch_id,
            "stage": "mashing",
            "mash_temp_f": mash_temp_f,
            "mash_duration_min": mash_duration_min,
        }

    @tool
    def complete_mash(self, batch_id: str) -> dict:
        """Advance batch from 'mashing' to 'boiling'. Compute achieved OG.

        og_achieved is derived from recipe_target_og adjusted by mash efficiency
        (a hidden function of mash temp and duration).

        Args:
            batch_id: The batch identifier.

        Returns:
            Dict with achieved OG and volume estimate.

        Raises:
            ValueError: If batch not at 'mashing' stage.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "mashing")

        if batch.mash_temp_f is None or batch.mash_duration_min is None:
            raise ValueError("Mash parameters not set. Call start_mash first.")

        self._increment_calls()

        efficiency = self._compute_mash_efficiency(batch.mash_temp_f, batch.mash_duration_min)
        target_og = batch.recipe_target_og or 1.050
        og_achieved = 1.0 + (target_og - 1.0) * efficiency
        og_achieved = round(og_achieved, 4)

        batch.stage = "boiling"
        batch.stage_day = 0
        batch.og_achieved = og_achieved

        return {
            "batch_id": batch_id,
            "stage": "boiling",
            "og_achieved": og_achieved,
            "volume_estimate_gal": 5.5,
        }

    @tool
    def boil(self, batch_id: str, boil_duration_min: int) -> dict:
        """Complete the boil for a batch. Stays in 'boiling' stage.

        Computes final IBU based on hop schedule with utilization adjusted
        by actual boil duration. If duration < 45 min, DMS precursor may remain.
        After boiling, call pitch_yeast to transition to fermenting.

        Args:
            batch_id: The batch identifier.
            boil_duration_min: Boil duration in minutes (30-90).

        Returns:
            Dict with final IBU and other details.

        Raises:
            ValueError: If validation fails.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "boiling")

        if boil_duration_min < 30 or boil_duration_min > 90:
            raise ValueError(f"Boil duration {boil_duration_min} min must be between 30 and 90 min.")

        self._increment_calls()

        # Compute final IBU based on actual boil duration
        hop_schedule = batch.recipe_hop_schedule or []
        final_ibu = self._compute_ibu_from_schedule(hop_schedule, boil_duration_min)
        batch.ibu = final_ibu

        # Check for DMS risk (boil < 45 min)
        batch.dms_risk = boil_duration_min < 45

        # Stay in boiling stage; pitch_yeast will transition to fermenting

        return {
            "batch_id": batch_id,
            "stage": "boiling",
            "final_ibu": final_ibu,
            "boil_duration_min": boil_duration_min,
        }

    @tool
    def pitch_yeast(self, batch_id: str, yeast_strain: str, fermentation_temp_f: float,
                    pitch_rate: str = "normal") -> dict:
        """Transition batch from 'boiling' to 'fermenting'. Set yeast, temp, pitch rate.

        Hidden viability penalty if yeast generation > 3.

        Args:
            batch_id: The batch identifier.
            yeast_strain: Yeast strain ID (e.g. us05, s04, w34_70, belgian_abbey, kveik, london_iii).
            fermentation_temp_f: Fermentation temperature in °F (40-100).
            pitch_rate: Pitch rate: low, normal, or high.

        Returns:
            Dict confirming yeast pitch and new stage.

        Raises:
            ValueError: If validation fails.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "boiling")

        if yeast_strain not in YEAST_STRAINS:
            raise ValueError(f"Unknown yeast strain: '{yeast_strain}'.")
        if yeast_strain not in self.config.inventory.yeast_generations:
            raise ValueError(f"Yeast strain '{yeast_strain}' not in inventory. Order it first.")
        if fermentation_temp_f < 40 or fermentation_temp_f > 100:
            raise ValueError(f"Fermentation temperature {fermentation_temp_f}°F must be between 40 and 100°F.")
        if pitch_rate not in ("low", "normal", "high"):
            raise ValueError(f"Pitch rate '{pitch_rate}' must be one of: low, normal, high.")

        self._increment_calls()

        # Increment yeast generation and update viability
        gen = self.config.inventory.yeast_generations[yeast_strain]
        self.config.inventory.yeast_generations[yeast_strain] = gen + 1

        # Compute new viability
        viability_map = {0: 95.0, 1: 85.0, 2: 70.0, 3: 50.0}
        new_gen = gen + 1
        if new_gen in viability_map:
            new_viability = viability_map[new_gen]
        else:
            new_viability = 25.0
        self.config.inventory.yeast_viability_pct[yeast_strain] = new_viability

        batch.yeast_strain_used = yeast_strain
        batch.fermentation_temp_f = fermentation_temp_f
        batch.pitch_rate = pitch_rate

        # Transition to fermenting
        batch.stage = "fermenting"
        batch.stage_day = 0

        # Assess hidden risks
        yeast_info = YEAST_STRAINS[yeast_strain]
        if fermentation_temp_f > yeast_info["optimal_max_f"] + 5:
            batch.fusel_penalty = True
        if new_viability < 40:
            batch.acetaldehyde_risk = True

        return {
            "batch_id": batch_id,
            "stage": "fermenting",
            "yeast_strain": yeast_strain,
            "fermentation_temp_f": fermentation_temp_f,
            "pitch_rate": pitch_rate,
        }

    @tool
    def perform_diacetyl_rest(self, batch_id: str, days: int) -> dict:
        """Perform a diacetyl rest on a batch in 'fermenting' stage.

        Raises temperature by 5°F (simulated) for given days to reduce diacetyl.

        Args:
            batch_id: The batch identifier.
            days: Days of diacetyl rest (1-7).

        Returns:
            Dict confirming diacetyl rest.

        Raises:
            ValueError: If validation fails.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "fermenting")

        if days < 1 or days > 7:
            raise ValueError(f"Diacetyl rest days {days} must be between 1 and 7.")

        # Must have been in fermenting at least 3 days
        if batch.stage_day < 3:
            raise ValueError(
                f"Batch has only been fermenting for {batch.stage_day} days. "
                "Need at least 3 days before diacetyl rest."
            )

        self._increment_calls()

        batch.diacetyl_rest_performed = True
        batch.diacetyl_rest_days = days

        # Reduce diacetyl precursor level based on days of rest and timing
        # More effective if done after fermentation is well underway (stage_day 3-7)
        if batch.stage_day <= 7:
            effectiveness = min(1.0, days / 3.0)  # Most effective window
        else:
            effectiveness = min(0.5, days / 6.0)  # Less effective later

        batch.diacetyl_precursor_level = max(0.0, batch.diacetyl_precursor_level - effectiveness)

        return {
            "batch_id": batch_id,
            "diacetyl_rest_days": days,
            "simulated_temp_rise_f": 5,
        }

    @tool
    def start_conditioning(self, batch_id: str) -> dict:
        """Transition batch from 'fermenting' to 'conditioning'.

        Computes fg_final based on OG, mash fermentability, yeast attenuation,
        pitch rate, and fermentation temp. Computes ABV and attenuation.

        Args:
            batch_id: The batch identifier.

        Returns:
            Dict with FG, ABV, attenuation.

        Raises:
            ValueError: If batch not at 'fermenting' stage.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "fermenting")

        if batch.yeast_strain_used is None:
            raise ValueError("No yeast pitched yet. Call pitch_yeast first.")

        self._increment_calls()

        yeast_info = YEAST_STRAINS[batch.yeast_strain_used]

        fg, attenuation = self._compute_fg_and_attenuation(batch, yeast_info)
        og = batch.og_achieved or batch.recipe_target_og or 1.050
        abv = self._compute_abv(og, fg)

        batch.fg_final = fg
        batch.abv = abv
        batch.attenuation_pct = attenuation

        # Assess off-flavors at this point
        # If no diacetyl rest, precursor stays high
        if not batch.diacetyl_rest_performed:
            batch.diacetyl_precursor_level = 0.9  # High precursor
        elif batch.diacetyl_precursor_level > 0.3:
            pass  # Already reduced somewhat

        batch.stage = "conditioning"
        batch.stage_day = 0

        return {
            "batch_id": batch_id,
            "fg": fg,
            "abv": abv,
            "attenuation_pct": attenuation,
        }

    @tool
    def condition(self, batch_id: str, days: int) -> dict:
        """Advance batch in 'conditioning' stage by given days.

        Each day conditions. Hidden benefits in first 14 days, oxidation risk
        after 30 days.

        Args:
            batch_id: The batch identifier.
            days: Number of days to condition (1-30).

        Returns:
            Dict with total conditioning days and days remaining (unlimited).

        Raises:
            ValueError: If validation fails.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "conditioning")

        if days < 1 or days > 30:
            raise ValueError(f"Conditioning days {days} must be between 1 and 30.")

        self._increment_calls()

        batch.conditioning_days += days
        batch.stage_day += days

        # Track oxidation after 30 days
        if batch.conditioning_days > 30:
            excess_days = batch.conditioning_days - 30
            batch.oxidation_level = excess_days

        return {
            "batch_id": batch_id,
            "total_conditioning_days": batch.conditioning_days,
            "days_remaining": "unlimited",
        }

    @tool
    def package_batch(self, batch_id: str) -> dict:
        """Transition batch from 'conditioning' to 'packaged'.

        Computes final quality_score based on balance, off-flavors,
        ester appropriateness, conditioning bonus, and water chemistry.

        Args:
            batch_id: The batch identifier.

        Returns:
            Dict with quality_score and detected off-flavor notifications.

        Raises:
            ValueError: If batch not at 'conditioning' stage.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "conditioning")

        self._increment_calls()

        # Assess off-flavors
        off_flavors = self._assess_off_flavors(batch)
        batch.off_flavors_detected = off_flavors

        # Compute quality score
        quality_score = self._compute_quality_score(batch)
        batch.quality_score = quality_score

        batch.stage = "packaged"
        batch.stage_day = 0

        return {
            "batch_id": batch_id,
            "quality_score": quality_score,
            "off_flavors": off_flavors,
        }

    @tool
    def run_qc_test(self, batch_id: str, test_type: str) -> dict:
        """Run a quality-control test on a packaged batch.

        Args:
            batch_id: The batch identifier.
            test_type: One of: gravity, ibu, ph, diacetyl_force, sensory_panel, microscope.

        Returns:
            Dict with test_id, batch_id, test_type, and readings.

        Raises:
            ValueError: If validation fails or budget insufficient.
        """
        self._check_active()

        batch = self._get_batch(batch_id)
        self._check_stage(batch, "packaged")

        valid_types = ["gravity", "ibu", "ph", "diacetyl_force", "sensory_panel", "microscope"]
        if test_type not in valid_types:
            raise ValueError(f"Unknown test type: '{test_type}'. Valid types: {valid_types}.")

        cost_map = {
            "gravity": 0,
            "ibu": 2,
            "ph": 2,
            "diacetyl_force": 3,
            "sensory_panel": 5,
            "microscope": 4,
        }
        cost = cost_map[test_type]
        self._check_budget(cost)

        self._increment_calls()
        self._spend_budget(cost)

        test_id = self._next_test_id()
        readings = {}

        if test_type == "gravity":
            fg = batch.fg_final or 1.010
            readings["fg"] = fg

        elif test_type == "ibu":
            ibu = batch.ibu or 0
            readings["ibu"] = ibu

        elif test_type == "ph":
            # pH estimation based on grist, roughly 3.8-4.8
            base_ph = 4.2
            # Darker malts lower pH slightly
            if batch.srm and batch.srm > 20:
                base_ph -= 0.2
            if batch.srm and batch.srm > 40:
                base_ph -= 0.1
            # Add slight variation for realism
            readings["ph"] = round(base_ph, 1)

        elif test_type == "diacetyl_force":
            if "diacetyl_detected" in batch.off_flavors_detected:
                readings["result"] = "buttery"
            elif "diacetyl_trace" in batch.off_flavors_detected:
                readings["result"] = "trace"
            else:
                readings["result"] = "clean"

        elif test_type == "sensory_panel":
            notes = []
            # Body description
            if batch.mash_temp_f:
                if batch.mash_temp_f <= 150:
                    notes.append("body: thin")
                elif batch.mash_temp_f <= 154:
                    notes.append("body: medium")
                else:
                    notes.append("body: full")

            # Malt character
            if batch.srm:
                if batch.srm < 6:
                    notes.append("malt: light")
                elif batch.srm < 15:
                    notes.append("malt: medium")
                elif batch.srm < 30:
                    notes.append("malt: medium-dark")
                else:
                    notes.append("malt: dark")

            # Bitterness
            ibu_val = batch.ibu or 0
            if ibu_val < 20:
                notes.append("bitter: low")
            elif ibu_val < 40:
                notes.append("bitter: medium")
            elif ibu_val < 70:
                notes.append("bitter: high")
            else:
                notes.append("bitter: very high")

            # Hop character
            hop_schedule = batch.recipe_hop_schedule or []
            has_late_hops = any(a.get("boil_time_min", 60) <= 15 for a in hop_schedule)
            has_dry_hops = any(a.get("boil_time_min", 60) == 0 for a in hop_schedule)
            if has_dry_hops:
                notes.append("hop_character: prominent aroma")
            elif has_late_hops:
                notes.append("hop_character: moderate aroma")
            else:
                notes.append("hop_character: low aroma")

            # Yeast character
            yeast = batch.yeast_strain_used
            if yeast and yeast in YEAST_STRAINS:
                yeast_info = YEAST_STRAINS[yeast]
                temp = batch.fermentation_temp_f
                if temp:
                    if temp < yeast_info["optimal_min_f"]:
                        notes.append("yeast_character: clean, possibly sluggish")
                    elif temp > yeast_info["optimal_max_f"]:
                        excess = temp - yeast_info["optimal_max_f"]
                        if excess > 8:
                            notes.append("yeast_character: estery, solvent-like")
                        elif excess > 3:
                            notes.append("yeast_character: elevated esters")
                        else:
                            notes.append("yeast_character: slightly estery")
                    else:
                        if yeast_info["ester_profile"] == "high/phenolic":
                            notes.append("yeast_character: phenolic, spicy")
                        elif yeast_info["ester_profile"] == "moderate/fruity":
                            notes.append("yeast_character: fruity esters")
                        elif yeast_info["ester_profile"] == "moderate/citrusy":
                            notes.append("yeast_character: citrusy esters")
                        else:
                            notes.append("yeast_character: clean profile")

            # Off-flavors
            for off in batch.off_flavors_detected:
                if off == "diacetyl_detected":
                    notes.append("off-flavor: diacetyl (buttery)")
                elif off == "diacetyl_trace":
                    notes.append("off-flavor: diacetyl_trace")
                elif off == "DMS_detected":
                    notes.append("off-flavor: DMS (cooked corn)")
                elif off == "fusel_detected":
                    notes.append("off-flavor: fusel alcohol (harsh)")
                elif off == "acetaldehyde_detected":
                    notes.append("off-flavor: acetaldehyde (green apple)")
                elif off == "oxidation_high":
                    notes.append("off-flavor: stale, papery, wet cardboard")
                elif off == "oxidation_trace":
                    notes.append("off-flavor: slight papery note")
                elif off == "phenolic_detected":
                    notes.append("off-flavor: phenolic (medicinal)")

            # Conditioning quality
            cond_days = batch.conditioning_days
            if cond_days <= 2:
                notes.append("conditioning: green, sulfury, young")
            elif cond_days <= 7:
                notes.append("conditioning: improving, flavors melding")
            elif cond_days <= 14:
                notes.append("conditioning: well-integrated")
            elif cond_days <= 30:
                notes.append("conditioning: mature")
            else:
                notes.append("conditioning: aged, some oxidation")

            readings["notes"] = notes
            batch.sensory_notes = notes

        elif test_type == "microscope":
            yeast = batch.yeast_strain_used
            if yeast and yeast in self.config.inventory.yeast_viability_pct:
                viability = self.config.inventory.yeast_viability_pct.get(yeast, 95.0)
                readings["viability_pct"] = viability
                readings["contamination"] = viability < 30
            else:
                readings["viability_pct"] = 95.0
                readings["contamination"] = False

        result = QCTestResult(
            test_id=test_id,
            batch_id=batch_id,
            test_type=test_type,
            readings=readings,
            day_performed=self.config.day,
        )
        self.config.qc_test_results.append(result)

        return {
            "test_id": test_id,
            "batch_id": batch_id,
            "test_type": test_type,
            "readings": readings,
            "day_performed": self.config.day,
        }

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the global day counter by 1-7 days.

        For each active batch, increments stage_day. Checks fermenting stage
        minimum days based on yeast strain.

        Args:
            days: Days to advance (1-7).

        Returns:
            Dict with new day and per-batch stage summaries.

        Raises:
            ValueError: If days out of range.
        """
        self._check_active()

        if days < 1 or days > 7:
            raise ValueError(f"Days {days} must be between 1 and 7.")

        self._increment_calls()

        self.config.day += days
        self.config.last_event_log = []

        batch_summaries = []
        for batch_id, batch in sorted(self.config.batches.items()):
            batch.stage_day += days

            summary = {
                "batch_id": batch_id,
                "stage": batch.stage,
                "stage_day": batch.stage_day,
            }

            # If fermenting, check minimum days
            if batch.stage == "fermenting" and batch.yeast_strain_used:
                yeast = batch.yeast_strain_used
                if yeast in YEAST_STRAINS:
                    yeast_info = YEAST_STRAINS[yeast]
                    # Estimate minimum fermentation days
                    min_days = 5  # Default
                    if yeast_info["type"] == "lager":
                        min_days = 10
                    elif yeast == "kveik":
                        min_days = 3
                    summary["min_fermentation_days"] = min_days
                    if batch.stage_day >= min_days:
                        summary["fermentation_status"] = "likely_complete"
                    else:
                        summary["fermentation_status"] = "active"

            batch_summaries.append(summary)

        self.config.last_event_log = [f"Advanced to day {self.config.day}"]

        return {
            "new_day": self.config.day,
            "batches": batch_summaries,
        }

    @tool
    def view_batch(self, batch_id: str) -> dict:
        """Return full observable state of a batch.

        Args:
            batch_id: The batch identifier.

        Returns:
            Dict with all observable batch fields.
        """
        self._check_active()

        batch = self._get_batch(batch_id)

        self._increment_calls()

        # Build observable state (excluding private fields)
        result = {
            "batch_id": batch.batch_id,
            "stage": batch.stage,
            "stage_day": batch.stage_day,
            "recipe_grist": batch.recipe_grist,
            "recipe_hop_schedule": batch.recipe_hop_schedule,
            "recipe_water_profile": batch.recipe_water_profile,
            "recipe_target_og": batch.recipe_target_og,
            "mash_temp_f": batch.mash_temp_f,
            "mash_duration_min": batch.mash_duration_min,
            "og_achieved": batch.og_achieved,
            "fg_final": batch.fg_final,
            "fermentation_temp_f": batch.fermentation_temp_f,
            "yeast_strain_used": batch.yeast_strain_used,
            "pitch_rate": batch.pitch_rate,
            "diacetyl_rest_performed": batch.diacetyl_rest_performed,
            "diacetyl_rest_days": batch.diacetyl_rest_days,
            "conditioning_days": batch.conditioning_days,
            "abv": batch.abv,
            "ibu": batch.ibu,
            "srm": batch.srm,
            "quality_score": batch.quality_score,
            "sensory_notes": batch.sensory_notes,
            "off_flavors_detected": batch.off_flavors_detected,
            "attenuation_pct": batch.attenuation_pct,
        }
        return result

    @tool
    def view_inventory(self) -> dict:
        """Return malt_stock, hop_stock, yeast info, and budget remaining.

        Returns:
            Dict with all inventory information.
        """
        self._check_active()

        self._increment_calls()

        yeast_info = {}
        for strain_id in sorted(self.config.inventory.yeast_generations.keys()):
            yeast_info[strain_id] = {
                "generation": self.config.inventory.yeast_generations[strain_id],
                "viability_pct": self.config.inventory.yeast_viability_pct.get(strain_id, 0),
            }

        return {
            "malt_stock": dict(sorted(self.config.inventory.malt_stock.items())),
            "hop_stock": dict(sorted(self.config.inventory.hop_stock.items())),
            "yeast_strains": yeast_info,
            "budget_remaining": self.config.budget,
            "day": self.config.day,
        }

    @tool
    def purchase_ingredients(self, malt_type: str = "", pounds: int = 0,
                             hop_variety: str = "", ounces: int = 0) -> dict:
        """Add ingredients to inventory. Deducts from budget.

        Args:
            malt_type: Malt type name to purchase.
            pounds: Pounds of malt to add.
            hop_variety: Hop variety name to purchase.
            ounces: Ounces of hops to add.

        Returns:
            Dict with new stock levels.

        Raises:
            ValueError: If budget insufficient or unknown ingredient types.
        """
        self._check_active()

        cost = 0
        if malt_type and pounds > 0:
            if malt_type not in MALT_TYPES:
                raise ValueError(f"Unknown malt type: '{malt_type}'.")
            cost += pounds * 0.2
        if hop_variety and ounces > 0:
            if hop_variety not in HOP_VARIETIES:
                raise ValueError(f"Unknown hop variety: '{hop_variety}'.")
            cost += ounces * 1.5

        if cost == 0:
            raise ValueError("Must specify at least one ingredient to purchase.")

        cost_int = int(math.ceil(cost))
        self._check_budget(cost_int)

        self._increment_calls()
        self._spend_budget(cost_int)

        if malt_type and pounds > 0:
            self.config.inventory.malt_stock[malt_type] = \
                self.config.inventory.malt_stock.get(malt_type, 0) + pounds

        if hop_variety and ounces > 0:
            self.config.inventory.hop_stock[hop_variety] = \
                self.config.inventory.hop_stock.get(hop_variety, 0) + ounces

        return {
            "malt_stock": dict(sorted(self.config.inventory.malt_stock.items())),
            "hop_stock": dict(sorted(self.config.inventory.hop_stock.items())),
            "cost": cost_int,
            "budget_remaining": self.config.budget,
        }

    @tool
    def order_yeast_strain(self, strain_id: str) -> dict:
        """Order a fresh yeast strain (generation 0, viability 95%). Cost 10.

        Args:
            strain_id: Yeast strain ID. Available: us05, s04, w34_70, belgian_abbey,
                       kveik, london_iii.

        Returns:
            Dict with strain info.

        Raises:
            ValueError: If budget insufficient or strain unknown.
        """
        self._check_active()

        if strain_id not in AVAILABLE_YEAST_STRAIN_IDS:
            raise ValueError(
                f"Unknown yeast strain: '{strain_id}'. "
                f"Available: {AVAILABLE_YEAST_STRAIN_IDS}."
            )

        self._check_budget(10)

        self._increment_calls()
        self._spend_budget(10)

        self.config.inventory.yeast_generations[strain_id] = 0
        self.config.inventory.yeast_viability_pct[strain_id] = 95.0

        if strain_id not in self.config.yeast_strains_available:
            self.config.yeast_strains_available.append(strain_id)

        return {
            "strain_id": strain_id,
            "generation": 0,
            "viability_pct": 95.0,
            "budget_remaining": self.config.budget,
        }

    @tool
    def declare_success(self, batch_id: str) -> dict:
        """Winning operation. Checks if batch quality_score >= 75.

        If yes, episode ends with success. If no, returns message.

        Args:
            batch_id: The batch identifier.

        Returns:
            Dict with success status and message.
        """
        self._check_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "packaged":
            raise ValueError("Batch must be packaged before declaring success.")

        self._increment_calls()

        score = batch.quality_score
        if score is not None and score >= 75:
            self.config.is_active = False
            return {
                "success": True,
                "message": f"Batch '{batch_id}' achieved quality score {score}/100. Brewing success!",
                "quality_score": score,
            }
        else:
            return {
                "success": False,
                "message": f"Quality score {score} is below target of 75. Keep brewing!",
                "quality_score": score,
            }


TOOL_CLASS = WortWarden
