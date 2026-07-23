"""
WortWarden — A Craft Brewery Simulation

A sequential multi-step transformation environment where the agent must brew
a batch of beer with quality score ≥ 75 by discovering hidden cause-effect
relationships in mash biochemistry, fermentation microbiology, and water chemistry.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Union
from src.utils.decorator import tool

# =============================================================================
# Reference Data (module-level constants — hidden from the agent)
# =============================================================================

MALT_TYPES = {
    "pale_2row":       {"name": "Pale 2-Row",      "color": 2,   "extract": 37, "max_pct": 100, "base": True},
    "pilsner":         {"name": "Pilsner Malt",     "color": 1.5, "extract": 36, "max_pct": 100, "base": True},
    "maris_otter":     {"name": "Maris Otter",      "color": 3,   "extract": 37, "max_pct": 100, "base": True},
    "vienna":          {"name": "Vienna Malt",      "color": 4,   "extract": 36, "max_pct": 80,  "base": True},
    "munich_10":       {"name": "Munich 10L",       "color": 10,  "extract": 35, "max_pct": 60,  "base": False},
    "crystal_20":      {"name": "Crystal 20L",      "color": 20,  "extract": 34, "max_pct": 20,  "base": False},
    "crystal_60":      {"name": "Crystal 60L",      "color": 60,  "extract": 34, "max_pct": 15,  "base": False},
    "crystal_120":     {"name": "Crystal 120L",     "color": 120, "extract": 33, "max_pct": 10,  "base": False},
    "chocolate":       {"name": "Chocolate Malt",   "color": 350, "extract": 32, "max_pct": 10,  "base": False},
    "roasted_barley":  {"name": "Roasted Barley",   "color": 500, "extract": 32, "max_pct": 10,  "base": False},
    "black":           {"name": "Black Malt",       "color": 500, "extract": 32, "max_pct": 5,   "base": False},
    "wheat":           {"name": "Wheat Malt",       "color": 2,   "extract": 38, "max_pct": 60,  "base": True},
    "flaked_oats":     {"name": "Flaked Oats",      "color": 1,   "extract": 32, "max_pct": 20,  "base": False},
    "acidulated":      {"name": "Acidulated Malt",  "color": 3,   "extract": 34, "max_pct": 10,  "base": False},
}

HOP_VARIETIES = {
    "cascade":            {"name": "Cascade",            "alpha": 6.5},
    "centennial":         {"name": "Centennial",         "alpha": 10.0},
    "chinook":            {"name": "Chinook",            "alpha": 13.0},
    "simcoe":             {"name": "Simcoe",             "alpha": 13.0},
    "citra":              {"name": "Citra",              "alpha": 12.0},
    "hallertau":          {"name": "Hallertau",          "alpha": 4.0},
    "saaz":               {"name": "Saaz",               "alpha": 3.5},
    "fuggle":             {"name": "Fuggles",            "alpha": 5.0},
    "east_kent_golding":  {"name": "East Kent Goldings", "alpha": 5.5},
    "willamette":         {"name": "Willamette",         "alpha": 5.0},
}

YEAST_STRAINS = {
    "us05":        {"name": "American Ale (US-05)",     "type": "ale",   "temp_min": 64,  "temp_max": 70,  "atten_min": 78, "atten_max": 82, "flocculation": "medium",     "ester_profile": "low/clean",         "notes": "Industry workhorse. Low diacetyl producer."},
    "s04":         {"name": "English Ale (S-04)",       "type": "ale",   "temp_min": 64,  "temp_max": 72,  "atten_min": 73, "atten_max": 77, "flocculation": "high",       "ester_profile": "moderate/fruity",   "notes": "Good flocculation. Slightly estery."},
    "w34_70":      {"name": "Lager (W34/70)",           "type": "lager", "temp_min": 50,  "temp_max": 58,  "atten_min": 80, "atten_max": 84, "flocculation": "medium-high", "ester_profile": "very low/clean",    "notes": "Crisp lager profile. Requires diacetyl rest."},
    "belgian_abbey": {"name": "Belgian Abbey",          "type": "ale",   "temp_min": 68,  "temp_max": 78,  "atten_min": 74, "atten_max": 82, "flocculation": "medium",     "ester_profile": "high/phenolic",     "notes": "Produces clove, spice, dark fruit esters."},
    "kveik":       {"name": "Kveik (Voss)",             "type": "ale",   "temp_min": 77,  "temp_max": 100, "atten_min": 75, "atten_max": 82, "flocculation": "low",        "ester_profile": "moderate/citrusy",  "notes": "Extremely heat-tolerant. Fast fermentation."},
    "london_iii":  {"name": "London Ale III",           "type": "ale",   "temp_min": 64,  "temp_max": 74,  "atten_min": 75, "atten_max": 82, "flocculation": "medium",     "ester_profile": "moderate/fruity",   "notes": "Popular for hazies. Tropical esters."},
}

BJCP_STYLES = [
    {"name": "American Pale Ale", "og_min": 1.045, "og_max": 1.060, "fg_min": 1.010, "fg_max": 1.015, "ibu_min": 30, "ibu_max": 50, "srm_min": 5, "srm_max": 10, "abv_min": 4.5, "abv_max": 6.2, "bu_gu_target": 0.8},
    {"name": "American IPA",      "og_min": 1.056, "og_max": 1.070, "fg_min": 1.008, "fg_max": 1.014, "ibu_min": 40, "ibu_max": 70, "srm_min": 6, "srm_max": 14, "abv_min": 5.5, "abv_max": 7.5, "bu_gu_target": 0.95},
    {"name": "American Stout",    "og_min": 1.050, "og_max": 1.075, "fg_min": 1.012, "fg_max": 1.020, "ibu_min": 35, "ibu_max": 60, "srm_min": 30, "srm_max": 40, "abv_min": 4.0, "abv_max": 6.5, "bu_gu_target": 0.75},
    {"name": "Irish Stout",       "og_min": 1.036, "og_max": 1.044, "fg_min": 1.007, "fg_max": 1.011, "ibu_min": 25, "ibu_max": 45, "srm_min": 25, "srm_max": 40, "abv_min": 3.2, "abv_max": 4.5, "bu_gu_target": 0.95},
    {"name": "Munich Helles",     "og_min": 1.045, "og_max": 1.051, "fg_min": 1.008, "fg_max": 1.012, "ibu_min": 16, "ibu_max": 22, "srm_min": 3, "srm_max": 5, "abv_min": 4.7, "abv_max": 5.4, "bu_gu_target": 0.45},
    {"name": "German Pilsner",    "og_min": 1.044, "og_max": 1.050, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 25, "ibu_max": 45, "srm_min": 2, "srm_max": 4, "abv_min": 4.4, "abv_max": 5.2, "bu_gu_target": 0.8},
    {"name": "English Porter",    "og_min": 1.040, "og_max": 1.052, "fg_min": 1.008, "fg_max": 1.014, "ibu_min": 20, "ibu_max": 30, "srm_min": 20, "srm_max": 30, "abv_min": 4.0, "abv_max": 5.4, "bu_gu_target": 0.6},
    {"name": "American Wheat",    "og_min": 1.040, "og_max": 1.055, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 15, "ibu_max": 30, "srm_min": 3, "srm_max": 6, "abv_min": 4.0, "abv_max": 5.5, "bu_gu_target": 0.55},
    {"name": "Sweet Stout",       "og_min": 1.044, "og_max": 1.060, "fg_min": 1.012, "fg_max": 1.024, "ibu_min": 20, "ibu_max": 40, "srm_min": 30, "srm_max": 40, "abv_min": 4.0, "abv_max": 6.0, "bu_gu_target": 0.55},
    {"name": "Blonde Ale",        "og_min": 1.038, "og_max": 1.054, "fg_min": 1.008, "fg_max": 1.013, "ibu_min": 15, "ibu_max": 28, "srm_min": 3, "srm_max": 6, "abv_min": 3.8, "abv_max": 5.5, "bu_gu_target": 0.5},
]

BATCH_VOLUME_GALLONS = 50

# =============================================================================
# Database Schema — Pydantic v2 Models
# =============================================================================

class BreweryState(BaseModel):
    """Global state tracking time, resources, and availability."""
    day: int = Field(default=0, ge=0, le=365, description="Current simulated day (0-365).")
    is_active: bool = Field(default=True, description="True until win/loss/call-limit ends the episode.")
    total_calls: int = Field(default=0, ge=0, le=300, description="Cumulative tool calls.")
    budget: int = Field(default=200, ge=0, le=500, description="Remaining budget units (non-renewable).")
    batch_counter: int = Field(default=0, ge=0, description="Auto-incrementing counter for batch IDs.")
    yeast_strains_available: List[str] = Field(
        default=["us05", "s04", "w34_70", "belgian_abbey"],
        description="Yeast strains in inventory available for pitching."
    )
    hop_varieties_available: List[str] = Field(
        default=["cascade", "centennial", "hallertau", "fuggles"],
        description="Hop varieties in inventory."
    )
    malt_types_available: List[Dict[str, Any]] = Field(
        default=[
            {"id": k, "name": v["name"], "color_lovibond": v["color"],
             "max_pct": v["max_pct"], "is_base": v["base"]}
            for k, v in MALT_TYPES.items()
        ],
        description="Malt types available for recipe design."
    )
    last_event_log: List[str] = Field(default=[], description="Key events from the most recent advance_time call.")


class Batch(BaseModel):
    """A single beer batch moving through the brewing process."""
    batch_id: str = Field(..., description="Unique identifier, e.g. 'batch_001'.")
    stage: str = Field(default="recipe", pattern="^(recipe|mashing|boiling|fermenting|conditioning|packaged)$",
                       description="Current stage of the batch.")
    stage_day: int = Field(default=0, ge=0, le=90, description="Days elapsed in current stage.")

    # Recipe design
    recipe_grist: Dict[str, float] = Field(default={}, description="Maps malt_type -> pounds.")
    recipe_hop_schedule: List[Dict[str, Any]] = Field(default=[], description="Hop additions: {variety, amount_oz, boil_time_min}.")
    recipe_water_profile: Dict[str, int] = Field(default={"so4_ppm": 50, "cl_ppm": 50},
                                                  description="Water chemistry {so4_ppm, cl_ppm}.")
    recipe_target_og: Optional[float] = Field(default=None, description="Target original gravity from grist.")

    # Mashing
    mash_temp_f: Optional[float] = Field(default=None, ge=140, le=170, description="Mash temperature in °F.")
    mash_duration_min: Optional[int] = Field(default=None, ge=30, le=120, description="Mash duration in minutes.")
    og_achieved: Optional[float] = Field(default=None, description="Measured OG after mashing (adjusted by efficiency).")

    # Boiling
    has_dms_risk: bool = Field(default=False, description="Hidden: whether DMS precursor remains (boil < 45 min).")
    final_ibu_calculated: Optional[float] = Field(default=None, description="IBU after boil adjustment.")

    # Fermentation
    fermentation_temp_f: Optional[float] = Field(default=None, ge=40, le=100, description="Fermentation temperature in °F.")
    yeast_strain_used: Optional[str] = Field(default=None, description="Yeast strain pitched.")
    pitch_rate: str = Field(default="normal", pattern="^(low|normal|high)$", description="Pitching rate.")
    yeast_gen_at_pitch: int = Field(default=0, description="Yeast generation at time of pitching.")
    diacetyl_rest_performed: bool = Field(default=False, description="Whether diacetyl rest was executed.")
    diacetyl_rest_days: int = Field(default=0, ge=0, le=7, description="Days of diacetyl rest.")
    fusel_risk: bool = Field(default=False, description="Hidden: fusel alcohol risk from high fermentation temp.")

    # Conditioning and final
    fg_final: Optional[float] = Field(default=None, description="Final gravity after fermentation.")
    conditioning_days: int = Field(default=0, ge=0, le=90, description="Total days conditioning.")
    oxidation_level: int = Field(default=0, ge=0, description="Hidden: cumulative oxidation counter.")

    # Computed values
    abv: Optional[float] = Field(default=None, description="Alcohol by volume.")
    ibu: Optional[float] = Field(default=None, description="International Bitterness Units (computed from recipe).")
    srm: Optional[float] = Field(default=None, description="Standard Reference Method color.")
    quality_score: Optional[float] = Field(default=None, ge=0, le=100, description="Composite quality score (filled when packaged).")
    sensory_notes: List[str] = Field(default=[], description="Qualitative sensory observations from QC tests.")
    off_flavors_detected: List[str] = Field(default=[], description="Off-flavor categories flagged by QC tests.")
    attenuation_pct: Optional[float] = Field(default=None, description="Apparent attenuation percentage.")


class Inventory(BaseModel):
    """Ingredients and supplies on hand."""
    malt_stock: Dict[str, float] = Field(
        default={
            "pale_2row": 100, "pilsner": 100, "maris_otter": 100, "vienna": 100,
            "munich_10": 100, "wheat": 100,
            "crystal_20": 50, "crystal_60": 50, "crystal_120": 50,
            "chocolate": 50, "roasted_barley": 50, "black": 50,
            "flaked_oats": 50, "acidulated": 50
        },
        description="Maps malt_type name -> pounds remaining."
    )
    hop_stock: Dict[str, float] = Field(
        default={
            "cascade": 8, "centennial": 8, "chinook": 8, "simcoe": 8, "citra": 8,
            "hallertau": 8, "saaz": 8, "fuggle": 8, "east_kent_golding": 8, "willamette": 8
        },
        description="Maps hop_variety name -> ounces remaining."
    )
    yeast_generations: Dict[str, int] = Field(
        default={s: 0 for s in ["us05", "s04", "w34_70", "belgian_abbey", "kveik", "london_iii"]},
        description="Maps yeast strain -> current generation number."
    )
    yeast_viability_pct: Dict[str, float] = Field(
        default={s: 95.0 for s in ["us05", "s04", "w34_70", "belgian_abbey", "kveik", "london_iii"]},
        description="Maps yeast strain -> estimated viability percentage."
    )


class QCTestResult(BaseModel):
    """Result from a quality-control test on a packaged batch."""
    test_id: str = Field(..., description="Unique test identifier.")
    batch_id: str = Field(..., description="Batch ID tested.")
    test_type: str = Field(..., pattern="^(gravity|ibu|ph|diacetyl_force|sensory_panel|microscope)$",
                           description="Type of QC test performed.")
    readings: Dict[str, Any] = Field(default={}, description="Key-value pairs of test results.")
    day_performed: int = Field(..., ge=0, description="Day the test was conducted.")


class WortWardenState(BaseModel):
    """Top-level model holding the complete brewery simulation state."""
    state: BreweryState = Field(default_factory=BreweryState, description="Global brewery state.")
    batches: Dict[str, Batch] = Field(default={}, description="All batches keyed by batch_id.")
    inventory: Inventory = Field(default_factory=Inventory, description="Ingredients inventory.")
    qc_test_results: List[QCTestResult] = Field(default=[], description="All QC test results ever performed.")


DATABASE_SCHEMA = [BreweryState, Batch, Inventory, QCTestResult, WortWardenState]


# =============================================================================
# Environment Class — WortWarden
# =============================================================================

class WortWarden:
    """A craft brewery simulation environment.

    The agent operates a 10-barrel brewery, managing multiple concurrent batches
    through recipe design, mashing, boiling, fermentation, conditioning, and packaging.
    Hidden cause-effect rules must be discovered through multi-batch experimentation
    and quality-control testing.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = WortWardenState(**config)
        self._test_counter = 0  # For generating unique test IDs (not in state — derived)

    # -------------------------------------------------------------------------
    # Helper Methods (not tools)
    # -------------------------------------------------------------------------

    def _increment_calls(self) -> bool:
        """Increment the call counter. Returns True if still active."""
        self.config.state.total_calls += 1
        if self.config.state.total_calls >= 300:
            self.config.state.is_active = False
            return False
        return True

    def _get_batch(self, batch_id: str) -> Batch:
        """Get a batch by ID or raise ValueError."""
        if batch_id not in self.config.batches:
            raise ValueError(f"Batch '{batch_id}' not found.")
        return self.config.batches[batch_id]

    def _assert_active(self):
        """Raise if the simulation is no longer active."""
        if not self.config.state.is_active:
            raise ValueError("Simulation is no longer active (call limit reached or game ended).")

    def _compute_og_from_grist(self, grist: Dict[str, float]) -> float:
        """Compute original gravity from grist using extract potential (ppg)."""
        total_gravity_points = 0.0
        total_lbs = sum(grist.values())
        for malt_type, lbs in grist.items():
            info = MALT_TYPES[malt_type]
            total_gravity_points += lbs * info["extract"]
        # Apply typical brewhouse efficiency (75%) for recipe design target
        efficiency = 0.75
        og_points = (total_gravity_points * efficiency) / BATCH_VOLUME_GALLONS
        og = 1.0 + og_points / 1000.0
        return round(og, 4)

    def _compute_srm_from_grist(self, grist: Dict[str, float]) -> float:
        """Compute SRM color from grist using Morey formula."""
        mcu = 0.0
        total_lbs = sum(grist.values())
        for malt_type, lbs in grist.items():
            info = MALT_TYPES[malt_type]
            mcu += lbs * info["color"] / BATCH_VOLUME_GALLONS
        if mcu <= 0:
            return 0.0
        srm = 1.4922 * (mcu ** 0.6859)
        return round(srm, 1)

    def _hop_utilization(self, boil_time_min: int) -> float:
        """Determine hop isomerization utilization based on boil time."""
        if boil_time_min >= 60:
            return 0.30
        elif boil_time_min >= 30:
            return 0.25 + (boil_time_min - 30) * (0.30 - 0.25) / 30.0
        elif boil_time_min >= 15:
            return 0.10 + (boil_time_min - 15) * (0.25 - 0.10) / 15.0
        elif boil_time_min >= 5:
            return 0.05 + (boil_time_min - 5) * (0.10 - 0.05) / 10.0
        elif boil_time_min >= 1:
            return 0.02 + (boil_time_min - 1) * (0.05 - 0.02) / 4.0
        else:
            return 0.0

    def _compute_ibu_from_schedule(self, hop_schedule: List[Dict[str, Any]],
                                    boil_duration_min: Optional[int] = None) -> float:
        """Compute IBU from hop schedule, optionally adjusted by actual boil duration."""
        total_ibu = 0.0
        for addition in hop_schedule:
            variety = addition["variety"]
            amount_oz = addition["amount_oz"]
            design_boil_time = addition.get("boil_time_min", 0)

            # Effective boil time is min of design time and actual boil duration
            if boil_duration_min is not None:
                effective_boil_time = min(design_boil_time, boil_duration_min)
            else:
                effective_boil_time = design_boil_time

            alpha = HOP_VARIETIES[variety]["alpha"]
            util = self._hop_utilization(effective_boil_time)
            # Standard IBU formula: IBU = (oz * alpha% * utilization * 7489) / volume
            ibu_contribution = (amount_oz * (alpha / 100.0) * util * 7489) / BATCH_VOLUME_GALLONS
            total_ibu += ibu_contribution
        return round(total_ibu, 1)

    def _mash_efficiency_factor(self, mash_temp_f: float, mash_duration_min: int) -> float:
        """Hidden mash efficiency curve — peaks near 152°F.
        
        Returns a factor (0-1) applied to target OG to get achieved OG.
        """
        # Efficiency curve: Gaussian-like centered at 152°F
        temp_deviation = abs(mash_temp_f - 152.0)
        # Reduction: at 145 or 159, ~10% reduction; at 140 or 170, ~20% reduction
        temp_factor = 1.0 - 0.02 * (temp_deviation / 1.0) ** 1.5
        temp_factor = max(0.75, min(1.0, temp_factor))

        # Duration factor: needs about 60 min for full extraction
        dur_factor = min(1.0, mash_duration_min / 60.0)
        dur_factor = max(0.6, dur_factor)

        return round(temp_factor * dur_factor, 4)

    def _mash_fermentability(self, mash_temp_f: float) -> float:
        """Hidden: fermentability ratio based on mash temperature.
        
        Returns a value 0.4-1.0 representing the fraction of sugars that are fermentable.
        Low mash (147-150°F) → high fermentability (0.75-0.82)
        Mid mash (152-154°F) → medium (0.65-0.74)
        High mash (155-158°F) → low (0.55-0.64)
        Very high (>158°F) → very low (0.40-0.54)
        """
        if mash_temp_f <= 148:
            return 0.82 - (148 - mash_temp_f) * 0.01  # 0.82 at 148, 0.72 at 138... but min is 140
        elif mash_temp_f <= 152:
            return 0.82 - (mash_temp_f - 148) * 0.025  # 0.82 at 148, 0.72 at 152
        elif mash_temp_f <= 156:
            return 0.72 - (mash_temp_f - 152) * 0.03   # 0.72 at 152, 0.60 at 156
        else:
            return 0.60 - (mash_temp_f - 156) * 0.025   # 0.60 at 156, 0.35 at 166

    def _get_yeast_info(self, strain: str) -> Dict[str, Any]:
        """Get hidden yeast strain info."""
        return YEAST_STRAINS.get(strain, {})

    def _yeast_viability_for_gen(self, generation: int) -> float:
        """Compute viability percentage from generation number."""
        if generation == 0:
            return 95.0
        elif generation == 1:
            return 85.0
        elif generation == 2:
            return 70.0
        elif generation == 3:
            return 50.0
        else:
            return 25.0

    def _compute_fg_and_attenuation(self, batch: Batch) -> tuple:
        """Compute final gravity and attenuation based on batch parameters (hidden mechanics)."""
        og = batch.og_achieved or batch.recipe_target_og or 1.050
        mash_temp = batch.mash_temp_f or 152.0
        yeast_strain = batch.yeast_strain_used or "us05"
        yeast_info = self._get_yeast_info(yeast_strain)
        if not yeast_info:
            return og, 0.0, 0.0

        # Mash fermentability factor (R1)
        ferm_factor = self._mash_fermentability(mash_temp)

        # Yeast strain attenuation potential (midpoint of range)
        strain_atten = (yeast_info["atten_min"] + yeast_info["atten_max"]) / 2.0 / 100.0

        # Pitch rate adjustment
        pitch_factor = {"low": 0.95, "normal": 1.0, "high": 1.05}[batch.pitch_rate]

        # Yeast viability effect (R2)
        viability = self._yeast_viability_for_gen(batch.yeast_gen_at_pitch)
        viability_factor = viability / 100.0  # 0.25 to 0.95

        # Stuck fermentation risk if viability < 40% (R2 consequence)
        if viability < 40.0:
            stuck_factor = 0.7 + (viability / 100.0) * 0.3  # 0.7-0.82 when < 40%
        else:
            stuck_factor = 1.0

        # Compute attenuation
        attenuation = ferm_factor * strain_atten * pitch_factor * viability_factor * stuck_factor * 100.0
        attenuation = max(20.0, min(95.0, attenuation))

        # FG = OG - (OG - 1) * attenuation / 100
        fg = og - (og - 1.0) * attenuation / 100.0
        fg = max(1.000, min(og, round(fg, 4)))

        abv = (og - fg) * 131.25  # Standard ABV formula
        abv = round(abv, 2)

        return fg, round(attenuation, 1), abv

    def _find_closest_style(self, og: float, fg: float, ibu: float, srm: float, abv: float) -> Optional[Dict[str, Any]]:
        """Find the closest BJCP style by computing a distance metric."""
        best_style = None
        best_distance = float("inf")

        for style in BJCP_STYLES:
            # Compute normalized distance for each parameter
            og_mid = (style["og_min"] + style["og_max"]) / 2.0
            fg_mid = (style["fg_min"] + style["fg_max"]) / 2.0
            ibu_mid = (style["ibu_min"] + style["ibu_max"]) / 2.0
            srm_mid = (style["srm_min"] + style["srm_max"]) / 2.0
            abv_mid = (style["abv_min"] + style["abv_max"]) / 2.0

            og_range = max(0.001, style["og_max"] - style["og_min"])
            fg_range = max(0.001, style["fg_max"] - style["fg_min"])
            ibu_range = max(1, style["ibu_max"] - style["ibu_min"])
            srm_range = max(1, style["srm_max"] - style["srm_min"])
            abv_range = max(0.1, style["abv_max"] - style["abv_min"])

            d_og = abs(og - og_mid) / og_range
            d_fg = abs(fg - fg_mid) / fg_range
            d_ibu = abs(ibu - ibu_mid) / ibu_range
            d_srm = abs(srm - srm_mid) / srm_range
            d_abv = abs(abv - abv_mid) / abv_range

            distance = d_og + d_fg + d_ibu + d_srm + d_abv

            if distance < best_distance:
                best_distance = distance
                best_style = style

        return best_style

    def _compute_quality_score(self, batch: Batch) -> float:
        """Compute composite quality score (0-100) using hidden BJCP and mechanics."""
        og = batch.og_achieved or batch.recipe_target_og or 1.050
        fg = batch.fg_final or 1.010
        ibu = batch.final_ibu_calculated or batch.ibu or 0
        srm = batch.srm or 0
        abv = batch.abv or 0
        attenuation = batch.attenuation_pct or 0

        # 1. BALANCE (40 pts)
        style = self._find_closest_style(og, fg, ibu, srm, abv)
        balance_score = 40.0

        if style:
            # Penalty for each parameter out of range
            penalties = 0.0
            for param, value, min_f, max_f in [
                ("OG", og, style["og_min"], style["og_max"]),
                ("FG", fg, style["fg_min"], style["fg_max"]),
                ("IBU", ibu, style["ibu_min"], style["ibu_max"]),
                ("SRM", srm, style["srm_min"], style["srm_max"]),
                ("ABV", abv, style["abv_min"], style["abv_max"]),
            ]:
                if value < min_f:
                    pct_off = (min_f - value) / max(0.001, max_f - min_f)
                    penalties += min(8, pct_off * 8)
                elif value > max_f:
                    pct_off = (value - max_f) / max(0.001, max_f - min_f)
                    penalties += min(8, pct_off * 8)

            # BU:GU ratio check
            if og > 1.0:
                bu_gu = ibu / ((og - 1.0) * 1000)
                target = style["bu_gu_target"]
                ratio_dev = abs(bu_gu - target) / max(0.1, target)
                penalties += min(8, ratio_dev * 8)

            # Attenuation check
            style_fg_range = style["fg_max"] - style["fg_min"]
            if style_fg_range > 0:
                expected_atten_low = (og - style["fg_max"]) / (og - 1.0) * 100
                expected_atten_high = (og - style["fg_min"]) / (og - 1.0) * 100
                if attenuation < expected_atten_low - 10:
                    penalties += 4
                elif attenuation > expected_atten_high + 10:
                    penalties += 4

            balance_score = max(0, balance_score - penalties)
        else:
            balance_score = 20.0  # No close style found

        # 2. OFF-FLAVOR PENALTY (0 to -30)
        off_flavor_penalty = 0.0
        detected = batch.off_flavors_detected
        for off in detected:
            if off == "diacetyl":
                off_flavor_penalty += 10.0
            elif off == "DMS":
                off_flavor_penalty += 8.0
            elif off == "fusel":
                off_flavor_penalty += 12.0
            elif off == "acetaldehyde":
                off_flavor_penalty += 5.0
            elif off == "oxidation":
                off_flavor_penalty += 5.0 * min(3, batch.oxidation_level)
            elif off == "inappropriate_phenolic":
                off_flavor_penalty += 8.0
        # Also check hidden flags
        if batch.fusel_risk:
            off_flavor_penalty += 12.0
            if "fusel" not in detected:
                batch.off_flavors_detected.append("fusel")
        if batch.has_dms_risk and batch.conditioning_days >= 3:
            # DMS manifests after conditioning
            if "DMS" not in detected:
                batch.off_flavors_detected.append("DMS")
                off_flavor_penalty += 8.0
        # Diacetyl check: if no rest performed, apply penalty
        if not batch.diacetyl_rest_performed:
            if "diacetyl" not in detected:
                batch.off_flavors_detected.append("diacetyl")
                off_flavor_penalty += 10.0
        # Oxidation check
        if batch.oxidation_level >= 3:
            if "oxidation" not in detected:
                batch.off_flavors_detected.append("oxidation")
                off_flavor_penalty += 5.0 * min(3, batch.oxidation_level)

        off_flavor_penalty = min(30.0, off_flavor_penalty)

        # 3. ESTERS/PHENOLS APPROPRIATENESS (10 pts)
        ester_score = 5.0  # Start at neutral
        yeast_strain = batch.yeast_strain_used
        if yeast_strain:
            yeast_info = self._get_yeast_info(yeast_strain)
            if yeast_info:
                # Check if fermentation temp is appropriate
                temp = batch.fermentation_temp_f or 68
                temp_min = yeast_info["temp_min"]
                temp_max = yeast_info["temp_max"]
                # Within optimal range: clean profile for the strain
                if temp_min <= temp <= temp_max:
                    ester_score += 2.5
                else:
                    # Outside range: inappropriate esters/fusels
                    if temp > temp_max + 5:
                        ester_score -= 2.5
                        batch.fusel_risk = True
                    elif temp > temp_max:
                        ester_score -= 1.0
                    if temp < temp_min - 5:
                        ester_score -= 1.0

                # Check if ester profile matches style
                if style:
                    style_name = style["name"].lower()
                    ester = yeast_info["ester_profile"]
                    # American styles generally want clean
                    if "american" in style_name and "low/clean" in ester:
                        ester_score += 2.5
                    elif "american" in style_name and ("moderate" in ester or "high" in ester):
                        ester_score -= 1.0
                    # Belgian styles want phenolic
                    if "belgian" in style_name and "phenolic" in ester:
                        ester_score += 2.5
                    elif "belgian" in style_name and "low/clean" in ester:
                        ester_score -= 1.0
                    # IPA can handle some esters
                    if "ipa" in style_name and "moderate" in ester:
                        ester_score += 1.0

        ester_score = max(-5.0, min(10.0, ester_score))

        # 4. CONDITIONING BONUS (0 to +10)
        cond_days = batch.conditioning_days
        if cond_days <= 2:
            cond_bonus = 0.0
        elif cond_days <= 7:
            cond_bonus = 5.0
        elif cond_days <= 14:
            cond_bonus = 8.0
        elif cond_days <= 30:
            cond_bonus = 10.0
        else:
            # Beyond 30: bonus decreases, oxidation accumulates
            cond_bonus = 10.0 - min(10.0, (cond_days - 30) * 0.5)

        # 5. WATER CHEMISTRY MATCH (0 to +10)
        water = batch.recipe_water_profile
        so4 = water.get("so4_ppm", 50)
        cl = water.get("cl_ppm", 50)
        ratio = so4 / max(1, cl)

        water_score = 5.0  # Start neutral
        if style:
            style_name = style["name"].lower()
            # Hoppy styles benefit from high SO4:Cl
            if any(term in style_name for term in ["ipa", "pale ale", "pilsner"]):
                if 2.0 <= ratio <= 5.0:
                    water_score = 9.0
                elif 1.0 <= ratio < 2.0:
                    water_score = 7.0
                elif ratio > 5.0:
                    water_score = 5.0
                else:
                    water_score = 3.0
            # Malty styles benefit from low SO4:Cl
            elif any(term in style_name for term in ["stout", "porter", "helles", "sweet"]):
                if ratio <= 0.5:
                    water_score = 9.0
                elif ratio <= 1.0:
                    water_score = 7.0
                elif ratio <= 2.0:
                    water_score = 5.0
                else:
                    water_score = 3.0
            # Balanced styles
            else:
                if 0.5 <= ratio <= 2.0:
                    water_score = 8.0
                else:
                    water_score = 4.0

        water_score = max(0, min(10, water_score))

        # Composite
        total = balance_score - off_flavor_penalty + ester_score + cond_bonus + water_score
        total = max(0, min(100, round(total, 1)))
        return total

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def design_recipe(self, batch_id: str = None, grist: dict = None,
                      hop_schedule: list = None, water_profile: dict = None) -> dict:
        """Create a new batch at the recipe stage.

        Computes target OG, SRM, and IBU from the grist and hop schedule.
        Deducts 30 base ingredient cost from budget.

        Args:
            batch_id: Optional batch ID; auto-generated if not provided.
            grist: Mapping of malt_type name -> pounds. Must total 50-200 lbs.
            hop_schedule: List of hop additions, each dict with keys
                variety (str), amount_oz (float), boil_time_min (int).
            water_profile: Optional dict with keys so4_ppm (int) and cl_ppm (int).
                Defaults to {"so4_ppm": 50, "cl_ppm": 50}.

        Returns:
            Dictionary with batch_id, computed OG, IBU, SRM.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        # Validate inputs
        if grist is None:
            return {"error": "grist is required."}
        if hop_schedule is None:
            return {"error": "hop_schedule is required."}
        if water_profile is None:
            water_profile = {"so4_ppm": 50, "cl_ppm": 50}

        # Check budget
        if self.config.state.budget < 30:
            return {"error": "Insufficient budget. Each batch costs 30 base ingredient cost."}

        # Validate grist total
        total_lbs = sum(grist.values())
        if total_lbs < 50 or total_lbs > 200:
            return {"error": f"Grist total must be 50-200 lbs, got {total_lbs:.1f} lbs."}

        # Validate individual malts
        for malt_type, lbs in grist.items():
            if malt_type not in MALT_TYPES:
                return {"error": f"Unknown malt type '{malt_type}'."}
            info = MALT_TYPES[malt_type]
            max_lbs = total_lbs * (info["max_pct"] / 100.0)
            if lbs > max_lbs + 0.01:  # Small tolerance for floating point
                return {"error": f"'{malt_type}' exceeds max {info['max_pct']}% of grist "
                                 f"(max {max_lbs:.1f} lbs, got {lbs:.1f} lbs)."}

        # Validate hop schedule
        for addition in hop_schedule:
            variety = addition.get("variety")
            if variety not in HOP_VARIETIES:
                return {"error": f"Unknown hop variety '{variety}'."}
            if addition.get("amount_oz", 0) <= 0:
                return {"error": f"Hop amount must be positive for '{variety}'."}
            boil_time = addition.get("boil_time_min", 0)
            if boil_time < 0 or boil_time > 120:
                return {"error": f"boil_time_min must be 0-120 for '{variety}'."}

        # Generate batch ID
        if batch_id is None:
            self.config.state.batch_counter += 1
            batch_id = f"batch_{self.config.state.batch_counter:03d}"
        else:
            if batch_id in self.config.batches:
                return {"error": f"Batch '{batch_id}' already exists."}

        # Compute target OG, SRM, IBU
        target_og = self._compute_og_from_grist(grist)
        srm = self._compute_srm_from_grist(grist)
        ibu = self._compute_ibu_from_schedule(hop_schedule)

        # Create the batch
        batch = Batch(
            batch_id=batch_id,
            stage="recipe",
            recipe_grist=grist,
            recipe_hop_schedule=hop_schedule,
            recipe_water_profile=water_profile,
            recipe_target_og=target_og,
            ibu=ibu,
            srm=srm,
        )
        self.config.batches[batch_id] = batch

        # Deduct budget
        self.config.state.budget -= 30

        return {
            "batch_id": batch_id,
            "og": target_og,
            "srm": srm,
            "ibu": ibu,
        }

    @tool
    def start_mash(self, batch_id: str, mash_temp_f: float, mash_duration_min: int) -> dict:
        """Transition a batch from 'recipe' to 'mashing' stage.

        Sets mash temperature and duration, which irreversibly determines
        the fermentability of the wort.

        Args:
            batch_id: ID of batch at 'recipe' stage.
            mash_temp_f: Mash temperature in °F (140-170).
            mash_duration_min: Mash duration in minutes (30-120).

        Returns:
            Dictionary confirming mash parameters.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "recipe":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'recipe'."}
        if mash_temp_f < 140 or mash_temp_f > 170:
            return {"error": f"Mash temperature must be 140-170°F, got {mash_temp_f}°F."}
        if mash_duration_min < 30 or mash_duration_min > 120:
            return {"error": f"Mash duration must be 30-120 min, got {mash_duration_min} min."}

        batch.stage = "mashing"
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
        """Transition batch from 'mashing' to 'boiling'.

        Computes achieved OG based on mash efficiency (hidden function
        of mash temperature and duration; peaks near 152°F).

        Args:
            batch_id: ID of batch at 'mashing' stage.

        Returns:
            Dictionary with achieved OG and volume estimate.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "mashing":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'mashing'."}
        if batch.mash_temp_f is None or batch.mash_duration_min is None:
            return {"error": "Mash parameters not set. Call start_mash first."}

        # Compute mash efficiency
        eff_factor = self._mash_efficiency_factor(batch.mash_temp_f, batch.mash_duration_min)
        target_og = batch.recipe_target_og or 1.050
        achieved_og = 1.0 + (target_og - 1.0) * eff_factor
        achieved_og = round(achieved_og, 4)

        batch.og_achieved = achieved_og
        batch.stage = "boiling"

        return {
            "batch_id": batch_id,
            "og_achieved": achieved_og,
            "volume_estimate_gallons": BATCH_VOLUME_GALLONS,
            "mash_efficiency_pct": round(eff_factor * 100, 1),
        }

    @tool
    def boil(self, batch_id: str, boil_duration_min: int) -> dict:
        """Transition batch from 'boiling' to 'fermenting'.

        Computes final IBU based on hop schedule adjusted by actual boil duration.
        If boil_duration < 45 min, hidden DMS precursor remains.

        Args:
            batch_id: ID of batch at 'boiling' stage.
            boil_duration_min: Boil duration in minutes (30-90).

        Returns:
            Dictionary with final IBU and boil info.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "boiling":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'boiling'."}
        if boil_duration_min < 30 or boil_duration_min > 90:
            return {"error": f"Boil duration must be 30-90 min, got {boil_duration_min} min."}

        # Compute final IBU based on actual boil duration adjusting hop utilization
        final_ibu = self._compute_ibu_from_schedule(batch.recipe_hop_schedule, boil_duration_min)

        # Check for DMS risk (boil < 45 min = hidden DMS precursor)
        has_dms_risk = boil_duration_min < 45

        batch.final_ibu_calculated = final_ibu
        batch.has_dms_risk = has_dms_risk
        batch.stage = "fermenting"

        msg = "Sanitization achieved."
        if has_dms_risk:
            msg += " Warning: short boil may leave DMS precursor."

        return {
            "batch_id": batch_id,
            "final_ibu": final_ibu,
            "boil_duration_min": boil_duration_min,
            "message": msg,
        }

    @tool
    def pitch_yeast(self, batch_id: str, yeast_strain: str,
                    fermentation_temp_f: float, pitch_rate: str = "normal") -> dict:
        """Pitch yeast to begin fermentation.

        Transitions batch to 'fermenting'. Sets yeast strain, temperature,
        and pitch rate. Hidden rules: viability decreases with reuse;
        temperature outside optimal range increases esters/fusels.

        Args:
            batch_id: ID of batch at 'boiling' stage (post-boil).
            yeast_strain: Strain identifier (us05, s04, w34_70, belgian_abbey,
                kveik, london_iii).
            fermentation_temp_f: Temperature in °F (40-100).
            pitch_rate: One of 'low', 'normal', 'high'. Default 'normal'.

        Returns:
            Dictionary confirming pitch parameters.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "fermenting":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'fermenting'. "
                             "Boil the batch first."}
        if yeast_strain not in YEAST_STRAINS:
            return {"error": f"Unknown yeast strain '{yeast_strain}'."}
        if yeast_strain not in self.config.state.yeast_strains_available:
            return {"error": f"Yeast strain '{yeast_strain}' not in inventory. Order it first."}
        if fermentation_temp_f < 40 or fermentation_temp_f > 100:
            return {"error": f"Fermentation temperature must be 40-100°F, got {fermentation_temp_f}°F."}
        if pitch_rate not in ("low", "normal", "high"):
            return {"error": f"pitch_rate must be 'low', 'normal', or 'high', got '{pitch_rate}'."}

        # Get current generation and viability (before incrementing)
        current_gen = self.config.inventory.yeast_generations.get(yeast_strain, 0)
        viability = self._yeast_viability_for_gen(current_gen)

        batch.yeast_strain_used = yeast_strain
        batch.fermentation_temp_f = fermentation_temp_f
        batch.pitch_rate = pitch_rate
        batch.yeast_gen_at_pitch = current_gen

        # Increment generation for next use — must be last mutation before return
        self.config.inventory.yeast_generations[yeast_strain] = current_gen + 1
        # Update viability
        self.config.inventory.yeast_viability_pct[yeast_strain] = self._yeast_viability_for_gen(current_gen + 1)

        return {
            "batch_id": batch_id,
            "yeast_strain": yeast_strain,
            "fermentation_temp_f": fermentation_temp_f,
            "pitch_rate": pitch_rate,
            "yeast_viability_pct": viability,
            "yeast_generation": current_gen,
        }

    @tool
    def perform_diacetyl_rest(self, batch_id: str, days: int) -> dict:
        """Perform a diacetyl rest during fermentation.

        Raises temperature by 5°F and holds for given days (simulated).
        Reduces hidden diacetyl precursor. Only effective after at least
        3 days in fermenting and before fermentation finishes.

        Args:
            batch_id: ID of batch at 'fermenting' stage.
            days: Number of rest days (1-7).

        Returns:
            Dictionary confirming diacetyl rest.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "fermenting":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'fermenting'."}
        if days < 1 or days > 7:
            return {"error": f"Diacetyl rest days must be 1-7, got {days}."}
        if batch.stage_day < 3:
            return {"error": "Diacetyl rest requires at least 3 days in fermenting stage."}

        batch.diacetyl_rest_performed = True
        batch.diacetyl_rest_days = days

        return {
            "batch_id": batch_id,
            "diacetyl_rest_days": days,
            "message": f"Diacetyl rest initiated. Temperature raised by 5°F for {days} days.",
        }

    @tool
    def start_conditioning(self, batch_id: str) -> dict:
        """Transition batch from 'fermenting' to 'conditioning'.

        Computes final gravity (FG), ABV, and attenuation based on OG,
        mash temperature (fermentability), yeast strain attenuation,
        pitch rate, and fermentation temperature (all hidden mechanics).

        Args:
            batch_id: ID of batch at 'fermenting' stage.

        Returns:
            Dictionary with FG, ABV, attenuation percentage.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "fermenting":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'fermenting'."}

        # Compute FG and attenuation
        fg, attenuation, abv = self._compute_fg_and_attenuation(batch)

        # Check for fusel risk from high fermentation temp
        if batch.yeast_strain_used:
            yeast_info = self._get_yeast_info(batch.yeast_strain_used)
            if yeast_info and batch.fermentation_temp_f:
                if batch.fermentation_temp_f > yeast_info["temp_max"] + 5:
                    batch.fusel_risk = True

        batch.fg_final = fg
        batch.attenuation_pct = attenuation
        batch.abv = abv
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
        """Advance a batch in the conditioning stage.

        Each day conditions: flavors meld, harsh notes mellow (benefit
        up to ~14 days). Beyond 30 days, hidden oxidation risk accumulates.

        Args:
            batch_id: ID of batch at 'conditioning' stage.
            days: Days to condition (1-30). Can be called multiple times.

        Returns:
            Dictionary with total conditioning days.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "conditioning":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'conditioning'."}
        if days < 1 or days > 30:
            return {"error": f"Conditioning days must be 1-30, got {days}."}

        # Track total conditioning days
        old_total = batch.conditioning_days
        batch.conditioning_days += days
        batch.stage_day += days

        # Hidden oxidation accumulation (C3)
        new_total = batch.conditioning_days
        if old_total <= 30 < new_total:
            # Crossed the 30-day threshold
            oxidation_days = new_total - 30
            batch.oxidation_level += oxidation_days
        elif old_total > 30:
            # Already past 30 days
            batch.oxidation_level += days

        return {
            "batch_id": batch_id,
            "conditioning_days_total": batch.conditioning_days,
        }

    @tool
    def package_batch(self, batch_id: str) -> dict:
        """Package a batch after conditioning.

        Transitions batch from 'conditioning' to 'packaged'.
        Computes final quality score based on BJCP style fit,
        off-flavors, ester appropriateness, conditioning, and
        water chemistry match.

        Args:
            batch_id: ID of batch at 'conditioning' stage.

        Returns:
            Dictionary with quality_score and any off-flavor notifications.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "conditioning":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'conditioning'."}

        # Compute quality score
        quality = self._compute_quality_score(batch)
        batch.quality_score = quality
        batch.stage = "packaged"

        notifications = []
        if batch.off_flavors_detected:
            notifications = list(batch.off_flavors_detected)

        result = {
            "batch_id": batch_id,
            "quality_score": quality,
        }
        if notifications:
            result["off_flavors_detected"] = notifications

        return result

    @tool
    def run_qc_test(self, batch_id: str, test_type: str) -> dict:
        """Run a quality-control test on a packaged batch.

        Test types and what they reveal:
        - gravity (cost 0): returns FG reading
        - ibu (cost 2): returns IBU estimate
        - ph (cost 2): returns pH reading
        - diacetyl_force (cost 3): returns 'buttery'/'trace'/'clean'
        - sensory_panel (cost 5): returns flavor notes, updates batch sensory data
        - microscope (cost 4): returns viability % and contamination flag

        Args:
            batch_id: ID of a packaged batch.
            test_type: One of: gravity, ibu, ph, diacetyl_force, sensory_panel, microscope.

        Returns:
            Dictionary with test results.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "packaged":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'packaged'."}

        valid_tests = ("gravity", "ibu", "ph", "diacetyl_force", "sensory_panel", "microscope")
        if test_type not in valid_tests:
            return {"error": f"Unknown test_type '{test_type}'. Valid: {', '.join(valid_tests)}."}

        # Check budget
        costs = {"gravity": 0, "ibu": 2, "ph": 2, "diacetyl_force": 3, "sensory_panel": 5, "microscope": 4}
        cost = costs[test_type]
        if self.config.state.budget < cost:
            return {"error": f"Insufficient budget. '{test_type}' costs {cost}, have {self.config.state.budget}."}

        self.config.state.budget -= cost

        # Generate test result
        self._test_counter += 1
        test_id = f"test_{self._test_counter:03d}"

        readings = {}

        if test_type == "gravity":
            fg = batch.fg_final or 1.010
            readings = {"fg": fg}

        elif test_type == "ibu":
            ibu = batch.final_ibu_calculated or batch.ibu or 0
            readings = {"ibu": ibu}

        elif test_type == "ph":
            # pH is typically 3.8-4.8 for finished beer
            # Deterministic based on batch characteristics
            og = batch.og_achieved or batch.recipe_target_og or 1.050
            ph = 4.2 + (og - 1.050) * 2.0  # Higher OG → slightly higher pH
            ph = max(3.8, min(4.8, round(ph, 2)))
            readings = {"ph": ph}

        elif test_type == "diacetyl_force":
            if batch.diacetyl_rest_performed:
                readings = {"result": "clean"}
            else:
                readings = {"result": "buttery"}
                if "diacetyl" not in batch.off_flavors_detected:
                    batch.off_flavors_detected.append("diacetyl")
            # Check if rest was too early (not effective)
            if batch.diacetyl_rest_performed and batch.stage_day < 3:
                readings = {"result": "trace"}

        elif test_type == "sensory_panel":
            notes = []
            # Body description based on attenuation
            atten = batch.attenuation_pct
            if atten is not None:
                if atten >= 78:
                    notes.append("body: thin")
                elif atten >= 68:
                    notes.append("body: medium")
                else:
                    notes.append("body: full")

            # Bitterness description
            ibu = batch.final_ibu_calculated or batch.ibu or 0
            if ibu >= 50:
                notes.append("bitter: high")
            elif ibu >= 25:
                notes.append("bitter: medium")
            else:
                notes.append("bitter: low")

            # Malt character
            srm = batch.srm or 0
            if srm >= 25:
                notes.append("malt: dark/roasty")
            elif srm >= 8:
                notes.append("malt: medium")
            else:
                notes.append("malt: light/pale")

            # Yeast ester profile
            if batch.yeast_strain_used:
                yeast_info = self._get_yeast_info(batch.yeast_strain_used)
                if yeast_info:
                    temp = batch.fermentation_temp_f or 68
                    if temp > yeast_info["temp_max"] + 3:
                        notes.append("ester_level: high, fruity")
                    elif temp < yeast_info["temp_min"] - 3:
                        notes.append("ester_level: low, clean")
                    else:
                        ester = yeast_info["ester_profile"]
                        if "low/clean" in ester or "very low" in ester:
                            notes.append("ester_level: low, clean profile")
                        elif "moderate" in ester:
                            notes.append("ester_level: moderate")
                        elif "high" in ester or "phenolic" in ester:
                            notes.append("ester_level: high, phenolic/spicy")
                        else:
                            notes.append("ester_level: moderate")

            # Off-flavors
            for off in batch.off_flavors_detected:
                notes.append(f"off-flavor: {off}")

            # Hop character from water profile
            water = batch.recipe_water_profile
            so4 = water.get("so4_ppm", 50)
            cl = water.get("cl_ppm", 50)
            ratio = so4 / max(1, cl)
            if ratio >= 2.0:
                notes.append("hop_character: prominent, crisp")
            elif ratio <= 0.5:
                notes.append("malt_character: full, smooth finish")
            else:
                notes.append("hop_character: balanced")

            # Conditioning notes
            if batch.conditioning_days <= 2:
                notes.append("profile: young, sulfury")
            elif batch.conditioning_days <= 7:
                notes.append("profile: clean, flavors developing")
            elif batch.conditioning_days <= 14:
                notes.append("profile: flavors well-integrated")
            elif batch.conditioning_days <= 30:
                notes.append("profile: mature, smooth")
            else:
                notes.append("profile: aged")

            # Oxidation notes
            if batch.oxidation_level >= 3:
                notes.append("stale/papery note detected")

            readings = {"notes": notes}
            # Update batch sensory notes and off-flavors
            batch.sensory_notes = notes

        elif test_type == "microscope":
            if batch.yeast_strain_used:
                strain = batch.yeast_strain_used
                gen = batch.yeast_gen_at_pitch
                viability = self._yeast_viability_for_gen(gen)
                contamination = gen >= 3  # Higher generations more likely contaminated
                readings = {
                    "viability_pct": viability,
                    "contamination": contamination,
                }
            else:
                readings = {"viability_pct": 0, "contamination": False}

        # Record the test result
        result = QCTestResult(
            test_id=test_id,
            batch_id=batch_id,
            test_type=test_type,
            readings=readings,
            day_performed=self.config.state.day,
        )
        self.config.qc_test_results.append(result)

        return {
            "test_id": test_id,
            "batch_id": batch_id,
            "test_type": test_type,
            "readings": readings,
        }

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the global day counter.

        For each active batch, increments stage_day. Logs key events.

        Args:
            days: Number of days to advance (1-7).

        Returns:
            Dictionary with new day and per-batch stage summaries.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        if days < 1 or days > 7:
            return {"error": f"Days must be 1-7, got {days}."}

        self.config.state.day += days
        events = [f"Day advanced to {self.config.state.day}."]

        # Update all batches
        batch_summaries = []
        for batch_id in sorted(self.config.batches.keys()):
            batch = self.config.batches[batch_id]
            if batch.stage not in ("recipe", "packaged"):
                batch.stage_day += days
                batch_summaries.append({
                    "batch_id": batch_id,
                    "stage": batch.stage,
                    "stage_day": batch.stage_day,
                })
                # Check fermenting stage
                if batch.stage == "fermenting" and batch.yeast_strain_used:
                    yeast_info = self._get_yeast_info(batch.yeast_strain_used)
                    if yeast_info:
                        # Estimate fermentation progress
                        min_days = {
                            "us05": 4, "s04": 4, "w34_70": 8,
                            "belgian_abbey": 5, "kveik": 3, "london_iii": 4
                        }
                        min_ferment = min_days.get(batch.yeast_strain_used, 4)
                        if batch.stage_day >= min_ferment:
                            events.append(f"Batch {batch_id}: fermentation likely complete (day {batch.stage_day}).")
                        else:
                            events.append(f"Batch {batch_id}: fermenting day {batch.stage_day}/{min_ferment}.")

        self.config.state.last_event_log = events

        return {
            "day": self.config.state.day,
            "events": events,
            "batches": batch_summaries,
        }

    @tool
    def view_batch(self, batch_id: str) -> dict:
        """Return full observable state of a batch.

        Args:
            batch_id: ID of any existing batch.

        Returns:
            Dictionary with all observable batch fields.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        return {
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
            "final_ibu_calculated": batch.final_ibu_calculated,
            "srm": batch.srm,
            "quality_score": batch.quality_score,
            "sensory_notes": batch.sensory_notes,
            "off_flavors_detected": batch.off_flavors_detected,
            "attenuation_pct": batch.attenuation_pct,
        }

    @tool
    def view_inventory(self) -> dict:
        """Return current inventory and budget.

        Returns:
            Dictionary with malt_stock, hop_stock, yeast info, and budget.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        return {
            "malt_stock": dict(self.config.inventory.malt_stock),
            "hop_stock": dict(self.config.inventory.hop_stock),
            "yeast_strains": {
                s: {
                    "generation": self.config.inventory.yeast_generations.get(s, 0),
                    "viability_pct": self.config.inventory.yeast_viability_pct.get(s, 0),
                }
                for s in sorted(self.config.state.yeast_strains_available)
            },
            "budget": self.config.state.budget,
        }

    @tool
    def purchase_ingredients(self, malt_type: str = None, pounds: int = None,
                              hop_variety: str = None, ounces: float = None) -> dict:
        """Purchase ingredients to restock inventory.

        Deducts from budget: malt $0.2/lb, hops $1.5/oz.

        Args:
            malt_type: Malt type name (optional; omit for no malt purchase).
            pounds: Pounds of malt to purchase (required if malt_type given).
            hop_variety: Hop variety name (optional).
            ounces: Ounces of hops to purchase (required if hop_variety given).

        Returns:
            Dictionary with updated stock levels.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        total_cost = 0

        # First, calculate total cost without modifying inventory
        if malt_type is not None:
            if malt_type not in MALT_TYPES:
                return {"error": f"Unknown malt type '{malt_type}'."}
            if pounds is None or pounds <= 0:
                return {"error": "pounds must be a positive integer when purchasing malt."}
            total_cost += pounds * 0.2

        if hop_variety is not None:
            if hop_variety not in HOP_VARIETIES:
                return {"error": f"Unknown hop variety '{hop_variety}'."}
            if ounces is None or ounces <= 0:
                return {"error": "ounces must be a positive number when purchasing hops."}
            total_cost += ounces * 1.5

        if total_cost == 0:
            return {"error": "No ingredients specified for purchase."}

        # Check budget BEFORE any inventory write
        if self.config.state.budget < total_cost:
            return {"error": f"Insufficient budget. Need {total_cost:.1f}, have {self.config.state.budget}."}

        # All checks passed — now write inventory
        if malt_type is not None:
            self.config.inventory.malt_stock[malt_type] = \
                self.config.inventory.malt_stock.get(malt_type, 0) + pounds

        if hop_variety is not None:
            self.config.inventory.hop_stock[hop_variety] = \
                self.config.inventory.hop_stock.get(hop_variety, 0) + ounces

        self.config.state.budget -= total_cost

        return {
            "malt_stock": dict(self.config.inventory.malt_stock),
            "hop_stock": dict(self.config.inventory.hop_stock),
            "cost": total_cost,
            "budget_remaining": self.config.state.budget,
        }

    @tool
    def order_yeast_strain(self, strain_id: str) -> dict:
        """Order a fresh yeast strain for inventory.

        Adds a fresh strain (generation 0, viability 95%). Cost: 10 budget.
        Available strains: us05, s04, w34_70, belgian_abbey, kveik, london_iii.

        Args:
            strain_id: Yeast strain identifier.

        Returns:
            Dictionary confirming the order.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        if strain_id not in YEAST_STRAINS:
            return {"error": f"Unknown yeast strain '{strain_id}'. "
                             f"Available: us05, s04, w34_70, belgian_abbey, kveik, london_iii."}

        if self.config.state.budget < 10:
            return {"error": f"Insufficient budget. Ordering yeast costs 10, have {self.config.state.budget}."}

        self.config.state.budget -= 10

        # Add strain to available list if not already present
        if strain_id not in self.config.state.yeast_strains_available:
            self.config.state.yeast_strains_available.append(strain_id)

        # Reset to fresh
        self.config.inventory.yeast_generations[strain_id] = 0
        self.config.inventory.yeast_viability_pct[strain_id] = 95.0

        return {
            "strain_id": strain_id,
            "generation": 0,
            "viability_pct": 95.0,
            "budget_remaining": self.config.state.budget,
        }

    @tool
    def declare_success(self, batch_id: str) -> dict:
        """Declare success by evaluating a packaged batch.

        Winning operation. Checks if batch quality_score >= 75.
        If yes, ends the episode.

        Args:
            batch_id: ID of a packaged batch.

        Returns:
            Dictionary with success status and quality score.
        """
        if not self._increment_calls():
            return {"error": "Call limit reached."}
        self._assert_active()

        batch = self._get_batch(batch_id)

        if batch.stage != "packaged":
            return {"error": f"Batch '{batch_id}' is at stage '{batch.stage}', not 'packaged'. Package it first."}
        if batch.quality_score is None:
            return {"error": "Batch has no quality score. Package it first."}

        if batch.quality_score >= 75:
            self.config.state.is_active = False
            return {
                "success": True,
                "batch_id": batch_id,
                "quality_score": batch.quality_score,
                "message": f"Congratulations! Batch {batch_id} scored {batch.quality_score}/100, "
                           f"meeting the target of 75.",
            }
        else:
            return {
                "success": False,
                "batch_id": batch_id,
                "quality_score": batch.quality_score,
                "message": f"Quality score {batch.quality_score} is below target of 75.",
            }


TOOL_CLASS = WortWarden
