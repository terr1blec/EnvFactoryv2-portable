from pydantic import BaseModel, Field as PydanticField
from typing import List, Optional, Dict
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (immutable, outside the state schema)
# ---------------------------------------------------------------------------

CROP_DATA = {
    "wheat": {
        "family": "cereal", "n_demand": 15, "p_demand": 8, "k_demand": 10,
        "ph_min": 5.5, "ph_max": 7.5, "base_yield": 100, "pest_host": True,
        "good_forecrops": ["soybean", "alfalfa"], "bad_forecrops": ["wheat", "corn"],
        "companion_bonus": None, "companion_penalty": "potato",
        "weed_suppression": 0.3, "n_fixation": 0, "target_yield": 65,
    },
    "corn": {
        "family": "cereal", "n_demand": 20, "p_demand": 10, "k_demand": 15,
        "ph_min": 5.5, "ph_max": 7.5, "base_yield": 100, "pest_host": True,
        "good_forecrops": ["soybean", "alfalfa"], "bad_forecrops": ["corn"],
        "companion_bonus": "soybean", "companion_penalty": "sunflower",
        "weed_suppression": 0.2, "n_fixation": 0, "target_yield": 75,
    },
    "soybean": {
        "family": "legume", "n_demand": 5, "p_demand": 8, "k_demand": 12,
        "ph_min": 5.5, "ph_max": 7.0, "base_yield": 100, "pest_host": False,
        "good_forecrops": ["corn", "wheat"], "bad_forecrops": ["soybean"],
        "companion_bonus": "corn", "companion_penalty": None,
        "weed_suppression": 0.4, "n_fixation": 12, "target_yield": 55,
    },
    "potato": {
        "family": "root", "n_demand": 10, "p_demand": 12, "k_demand": 20,
        "ph_min": 5.0, "ph_max": 6.5, "base_yield": 100, "pest_host": True,
        "good_forecrops": ["alfalfa", "wheat"], "bad_forecrops": ["potato", "sunflower"],
        "companion_bonus": None, "companion_penalty": "sunflower",
        "weed_suppression": 0.1, "n_fixation": 0, "target_yield": 80,
    },
    "sunflower": {
        "family": "oilseed", "n_demand": 18, "p_demand": 10, "k_demand": 15,
        "ph_min": 5.5, "ph_max": 7.0, "base_yield": 100, "pest_host": True,
        "good_forecrops": ["corn", "potato"], "bad_forecrops": ["sunflower", "soybean"],
        "companion_bonus": None, "companion_penalty": "potato",
        "weed_suppression": 0.3, "n_fixation": 0, "target_yield": 60,
    },
    "alfalfa": {
        "family": "legume", "n_demand": 3, "p_demand": 10, "k_demand": 15,
        "ph_min": 5.5, "ph_max": 7.5, "base_yield": 100, "pest_host": False,
        "good_forecrops": None,  # sentinel: any crop is good
        "bad_forecrops": ["alfalfa"],
        "companion_bonus": "potato", "companion_penalty": None,
        "weed_suppression": 0.5, "n_fixation": 15, "target_yield": 50,
    },
    "fallow": {
        "family": None, "n_demand": 0, "p_demand": 0, "k_demand": 0,
        "ph_min": None, "ph_max": None, "base_yield": 0, "pest_host": False,
        "good_forecrops": [], "bad_forecrops": [],
        "companion_bonus": None, "companion_penalty": None,
        "weed_suppression": 0.0, "n_fixation": 0, "target_yield": None,
    },
    "cover_crop_clover": {
        "family": "cover", "n_demand": 2, "p_demand": 3, "k_demand": 5,
        "ph_min": 5.0, "ph_max": 7.0, "base_yield": 0, "pest_host": False,
        "good_forecrops": None,  # any -> neutral (also has None for bad)
        "bad_forecrops": None,
        "companion_bonus": None, "companion_penalty": None,
        "weed_suppression": 0.6, "n_fixation": 10, "target_yield": None,
    },
}

VALID_CROPS = set(CROP_DATA.keys())
VALID_FERTILIZERS = {"npk_balanced", "nitrogen_only", "phosphorus_only",
                     "potassium_only", "lime", "compost"}
VALID_AMOUNTS = {"light", "moderate", "heavy"}
SEASONS = ["spring", "summer", "fall", "winter"]

ADJACENCY = {0: [1], 1: [0, 2], 2: [1, 3], 3: [2]}

# ---------------------------------------------------------------------------
# Pydantic v2 schema
# ---------------------------------------------------------------------------

class Field(BaseModel):
    """A single tillable plot."""
    field_id: str = PydanticField(..., pattern=r"^field_[0-3]$",
                                  description="Identifier, e.g. 'field_0'.")
    nitrogen: float = PydanticField(default=70.0, ge=0.0, le=100.0,
                                    description="Nitrogen level (0–100). Hidden.")
    phosphorus: float = PydanticField(default=60.0, ge=0.0, le=100.0,
                                      description="Phosphorus level (0–100). Hidden.")
    potassium: float = PydanticField(default=60.0, ge=0.0, le=100.0,
                                     description="Potassium level (0–100). Hidden.")
    ph: float = PydanticField(default=6.5, ge=4.0, le=8.0,
                              description="Soil pH (4.0–8.0). Hidden.")
    organic_matter: float = PydanticField(default=3.5, ge=1.0, le=10.0,
                                          description="Organic matter content (1–10). Hidden.")
    current_crop: Optional[str] = PydanticField(default=None,
                                                description="Crop planted this year, or None.")
    planted_this_year: bool = PydanticField(default=False,
                                            description="Whether a crop was planted this year.")
    yield_: float = PydanticField(default=0.0, ge=0.0, le=100.0,
                                  alias="yield",
                                  description="Most recent harvest yield (0–100).")
    pest_pressure: float = PydanticField(default=0.0, ge=0.0, le=1.0,
                                         description="Pest buildup (0–1). Hidden.")
    weed_pressure: float = PydanticField(default=0.0, ge=0.0, le=1.0,
                                         description="Weed pressure (0–1). Hidden.")
    crop_history: List[str] = PydanticField(default_factory=list,
                                            description="Last 5 crops planted (chronological).")
    target_yield: float = PydanticField(default=0.0, ge=0.0,
                                        description="Minimum yield needed for success.")
    soil_health_score: float = PydanticField(default=0.5, ge=0.0, le=1.0,
                                             description="Composite soil health (0–1). Hidden.")
    fertilizer_applications: List[dict] = PydanticField(default_factory=list,
                                                        description="Record of fertilizer applications.")
    fertilizer_count_this_year: int = PydanticField(default=0, ge=0,
                                                    description="Hidden counter for diminishing returns.")
    total_nutrient_added_this_year: float = PydanticField(default=0.0, ge=0.0,
                                                          description="Hidden total nutrients added.")

    model_config = {"populate_by_name": True}


class FarmState(BaseModel):
    """Top-level simulation state."""
    fields: List[Field] = PydanticField(
        default_factory=lambda: [
            Field(field_id="field_0", nitrogen=70.0, phosphorus=60.0,
                  potassium=60.0, ph=6.5, organic_matter=3.5),
            Field(field_id="field_1", nitrogen=70.0, phosphorus=60.0,
                  potassium=60.0, ph=6.3, organic_matter=3.0),
            Field(field_id="field_2", nitrogen=70.0, phosphorus=60.0,
                  potassium=60.0, ph=6.5, organic_matter=4.0),
            Field(field_id="field_3", nitrogen=70.0, phosphorus=60.0,
                  potassium=60.0, ph=6.5, organic_matter=3.5),
        ],
        description="The four tillable plots, indexed 0–3.",
    )
    current_season: str = PydanticField(default="spring",
                                        description="Current season: spring/summer/fall/winter.")
    current_year: int = PydanticField(default=1, ge=1, le=15,
                                      description="Current year number (1–15).")
    total_years_completed: int = PydanticField(default=0, ge=0,
                                               description="Number of full years completed.")
    weather_pattern: str = PydanticField(default="dry",
                                         description="Hidden: 'dry' or 'wet', fixed per episode.",
                                         exclude=True)
    consecutive_successful_years: int = PydanticField(default=0, ge=0,
                                                      description="Years goal has been met consecutively.")
    is_active: bool = PydanticField(default=True,
                                    description="Whether the episode is still running.")
    calls_used: int = PydanticField(default=0, ge=0,
                                    description="Number of tool calls used so far.")
    call_limit: int = PydanticField(default=250, ge=1,
                                    description="Maximum allowed tool calls.")
    labor_points: int = PydanticField(default=100, ge=0, le=100,
                                      description="Seasonal labor pool (shared, resets per season).")
    rng_seed: int = PydanticField(default=0, ge=0,
                                  description="Deterministic RNG seed/counter.")


DATABASE_SCHEMA = [Field, FarmState]

# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _qualify_nutrient(val: float) -> str:
    if val < 20:
        return "depleted"
    if val < 40:
        return "low"
    if val < 60:
        return "moderate"
    if val < 80:
        return "sufficient"
    return "abundant"


def _qualify_ph(val: float) -> str:
    if val < 5.5:
        return "acidic"
    if val < 6.5:
        return "slightly acidic"
    if val < 7.5:
        return "neutral"
    return "alkaline"


def _qualify_om(val: float) -> str:
    if val < 2:
        return "poor"
    if val < 5:
        return "moderate"
    return "rich"


def _qualify_pressure(val: float) -> str:
    if val < 0.25:
        return "low"
    if val < 0.5:
        return "moderate"
    if val < 0.75:
        return "high"
    return "severe"


def _qualify_soil_health(val: float) -> str:
    if val < 0.25:
        return "poor"
    if val < 0.5:
        return "fair"
    if val < 0.75:
        return "good"
    return "excellent"


def _compute_soil_health(f: Field) -> float:
    """Composite index from nutrients, pH, OM, pest, weed."""
    n_ok = f.nitrogen / 100.0
    p_ok = f.phosphorus / 100.0
    k_ok = f.potassium / 100.0
    ph_ok = 1.0 - abs(f.ph - 6.5) / 4.0
    om_ok = min(1.0, f.organic_matter / 5.0)
    pest_ok = 1.0 - f.pest_pressure
    weed_ok = 1.0 - f.weed_pressure
    return max(0.0, min(1.0, (n_ok + p_ok + k_ok + ph_ok + om_ok + pest_ok + weed_ok) / 7.0))


def _rotation_status(f: Field) -> str:
    """Return rotation status for soil test."""
    if len(f.crop_history) < 2:
        return "neutral"
    last = f.crop_history[-1]
    if last == "fallow" or last == "cover_crop_clover":
        return "neutral"
    # Count consecutive same-crop at end of history
    count = 1
    for h in reversed(f.crop_history[:-1]):
        if h == last:
            count += 1
        else:
            break
    if count >= 3:
        return "monoculture"
    if count >= 2:
        return "poor"
    # Check forecrop quality
    cd = CROP_DATA.get(last)
    if cd is None:
        return "neutral"
    if len(f.crop_history) >= 2:
        prev = f.crop_history[-2]
        good = cd.get("good_forecrops")
        bad = cd.get("bad_forecrops")
        good_match = (good is None and cd.get("base_yield", 0) > 0) or (isinstance(good, list) and prev in good)
        bad_match = isinstance(bad, list) and prev in bad
        if good_match:
            return "good"
        if bad_match:
            return "poor"
    return "neutral"


def _ph_effective(val: float) -> float:
    """Return the pH effectiveness multiplier for nutrient availability."""
    return min(1.0, max(0.4, (val - 4.0) / 3.0))


def _apply_fertilizer_core(f: Field, fert_type: str, amount: str,
                           weather: str, rng_val: float) -> dict:
    """Core logic for fertilizer application."""
    events = []
    warnings = []

    amount_mult = {"light": 10, "moderate": 20, "heavy": 35}
    nutrient_amount = amount_mult[amount]

    # pH effectiveness lock
    ph_locked = f.ph < 5.5 or f.ph > 7.5
    ph_mult = 0.6 if ph_locked else 1.0

    # Diminishing returns per year
    app_count = f.fertilizer_count_this_year
    if app_count == 0:
        eff_mult = 1.0
    elif app_count == 1:
        eff_mult = 0.7
    else:
        eff_mult = 0.4

    actual_add = nutrient_amount * ph_mult * eff_mult

    n_add = 0.0
    p_add = 0.0
    k_add = 0.0
    ph_change = 0.0
    om_change = 0.0

    if fert_type == "npk_balanced":
        each = actual_add / 3.0
        n_add = p_add = k_add = each
    elif fert_type == "nitrogen_only":
        n_add = actual_add
        if amount == "heavy" and app_count >= 1:
            ph_change = -0.2
    elif fert_type == "phosphorus_only":
        p_add = actual_add
    elif fert_type == "potassium_only":
        k_add = actual_add
    elif fert_type == "lime":
        if f.ph >= 7.0:
            events.append(f"Lime had no effect — soil pH is already {f.ph:.1f}.")
        else:
            boost = {"light": 0.3, "moderate": 0.5, "heavy": 0.8}[amount]
            ph_change = min(boost, 7.0 - f.ph)
    elif fert_type == "compost":
        om_change = {"light": 0.2, "moderate": 0.4, "heavy": 0.7}[amount]
        n_add = actual_add * 0.3
        p_add = actual_add * 0.2
        k_add = actual_add * 0.2

    f.nitrogen = min(100.0, max(0.0, f.nitrogen + n_add))
    f.phosphorus = min(100.0, max(0.0, f.phosphorus + p_add))
    f.potassium = min(100.0, max(0.0, f.potassium + k_add))
    f.ph = min(8.0, max(4.0, f.ph + ph_change))
    f.organic_matter = min(10.0, max(1.0, f.organic_matter + om_change))

    f.fertilizer_count_this_year += 1
    f.total_nutrient_added_this_year += nutrient_amount

    f.fertilizer_applications.append({
        "type": fert_type, "amount": amount,
        "season": "spring", "year": 0,
    })

    n_cat = _qualify_nutrient(f.nitrogen)
    msg = f"Applied {amount} {fert_type} to {f.field_id}. "
    if fert_type == "lime":
        if ph_change > 0:
            msg += f"pH raised. Soil now {_qualify_ph(f.ph)}."
        else:
            msg += "No pH change needed."
    elif fert_type == "compost":
        msg += f"Organic matter now {_qualify_om(f.organic_matter)}. Soil nitrogen {n_cat}."
    else:
        msg += f"Soil nitrogen {n_cat}."

    if ph_locked and fert_type != "lime":
        w = (f"Note: soil pH ({_qualify_ph(f.ph)}) limits fertilizer effectiveness — "
             "consider liming first.")
        warnings.append(w)

    return {"message": msg, "events": events, "warnings": warnings}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class CropCycle:
    """Agricultural crop-rotation management simulation.

    The agent manages four fields across growing seasons, aiming for 3 consecutive
    successful years (target yields met and soil health >= 0.5).
    """

    def __init__(self, config: dict):
        self.config = FarmState(**config)

    # ------------------------------------------------------------------
    #  Deterministic PRNG helper
    # ------------------------------------------------------------------
    def _drand(self) -> float:
        """Deterministic pseudo-random float in [0,1)."""
        c = self.config.rng_seed
        c = (c * 1664525 + 1013904223) & 0xFFFFFFFF
        self.config.rng_seed = c
        return ((c >> 8) & 0xFFFFFF) / 16777216.0

    # ------------------------------------------------------------------
    #  Helpers
    # ------------------------------------------------------------------
    def _get_field(self, field_id: str) -> Optional[Field]:
        for f in self.config.fields:
            if f.field_id == field_id:
                return f
        return None

    def _field_index(self, field_id: str) -> Optional[int]:
        for i, f in enumerate(self.config.fields):
            if f.field_id == field_id:
                return i
        return None

    def _compute_yield(self, f: Field) -> float:
        """Compute yield for a field at harvest (end of summer)."""
        crop = f.current_crop
        if crop is None or crop == "fallow":
            return 0.0
        cd = CROP_DATA.get(crop)
        if cd is None or cd["base_yield"] == 0:
            return 0.0

        # pH scaling on all nutrients
        pe = _ph_effective(f.ph)
        effective_n = f.nitrogen * pe
        effective_p = f.phosphorus * pe
        effective_k = f.potassium * pe

        # Nutrient factor
        nd = cd["n_demand"]
        pd = cd["p_demand"]
        kd = cd["k_demand"]
        nf = min(1.0, effective_n / nd if nd > 0 else 1.0,
                 effective_p / pd if pd > 0 else 1.0,
                 effective_k / kd if kd > 0 else 1.0)

        # pH factor
        ph_min = cd["ph_min"]
        ph_max = cd["ph_max"]
        if ph_min is not None and ph_max is not None:
            if ph_min <= f.ph <= ph_max:
                ph_factor = 1.0
            else:
                optimal = (ph_min + ph_max) / 2.0
                ph_factor = max(0.4, 1.0 - abs(f.ph - optimal) * 0.15)
        else:
            ph_factor = 1.0

        # Rotation factor (forecrop bonuses + monoculture penalty)
        rf = 1.0
        history = f.crop_history

        # Forecrop bonuses/penalties from last 2 entries before current crop
        # crop_history always has current crop appended last
        forecrops = history[:-1] if history and history[-1] == crop else history
        last_two = forecrops[-2:] if forecrops else []

        for i, prev_crop in enumerate(reversed(last_two)):
            if prev_crop == "fallow" or prev_crop == "cover_crop_clover":
                continue
            good = cd.get("good_forecrops")
            bad = cd.get("bad_forecrops")
            good_match = (good is None and cd.get("base_yield", 0) > 0) or (isinstance(good, list) and prev_crop in good)
            bad_match = isinstance(bad, list) and prev_crop in bad
            if good_match:
                rf += 0.075 if i == 0 else 0.05
            elif bad_match:
                rf += -0.1 if i == 0 else -0.05

        # Monoculture penalty (consecutive same-family)
        family = cd["family"]
        if family is not None and len(history) >= 2:
            consec = 1
            for h in reversed(history[:-1]):
                hd = CROP_DATA.get(h)
                if hd and hd.get("family") == family:
                    consec += 1
                else:
                    break
            if consec >= 2:
                rf += -0.15 - (consec - 2) * 0.1

        # Pest factor
        pf = max(0.4, 1.0 - f.pest_pressure * 0.6)

        # Weed factor
        wf = max(0.6, 1.0 - f.weed_pressure * 0.4)

        # Companion factor
        cf = 1.0
        idx = self._field_index(f.field_id)
        if idx is not None:
            for adj_idx in ADJACENCY.get(idx, []):
                adj_field = self.config.fields[adj_idx]
                adj_crop = adj_field.current_crop
                if adj_crop and adj_crop != "fallow":
                    if cd.get("companion_bonus") == adj_crop:
                        cf += 0.08
                    if cd.get("companion_penalty") == adj_crop:
                        cf += -0.1

        y = cd["base_yield"] * nf * ph_factor * rf * pf * wf * cf
        return max(0.0, min(100.0, y))

    def _compute_target_yield(self, crop: str) -> float:
        cd = CROP_DATA.get(crop)
        if cd is None:
            return 0.0
        return cd.get("target_yield", 0.0) or 0.0

    def _reset_labor(self):
        self.config.labor_points = 100

    def _check_labor(self, cost: int) -> bool:
        return self.config.labor_points >= cost

    def _spend_labor(self, cost: int):
        self.config.labor_points -= cost

    # ------------------------------------------------------------------
    #  Helper: record a crop in history (ALWAYS appends, keeps last 5)
    # ------------------------------------------------------------------
    def _record_crop(self, f: Field):
        """Append current crop to history, keeping at most 5 entries."""
        f.crop_history.append(f.current_crop)
        while len(f.crop_history) > 5:
            f.crop_history.pop(0)

    # ------------------------------------------------------------------
    #  Tools
    # ------------------------------------------------------------------
    @tool
    def plant_crop(self, field_id: str, crop: str) -> dict:
        """Plant a crop in the specified field for the current year.

        Can only be called in Spring.  If the field already has a crop planted
        this year, returns an error.

        Args:
            field_id: The field to plant, e.g. 'field_0'.
            crop: One of: wheat, corn, soybean, potato, sunflower, alfalfa,
                  fallow, cover_crop_clover.

        Returns:
            A dict with confirmation message and updated field status.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        field = self._get_field(field_id)
        if field is None:
            return {"error": "Unknown field."}

        if crop not in VALID_CROPS:
            return {"error": f"Unknown crop '{crop}'."}

        if self.config.current_season != "spring":
            return {"error": "Planting can only be done in Spring."}

        if field.planted_this_year:
            return {"error": f"Field {field_id} already planted with {field.current_crop} this season."}

        if not self._check_labor(20):
            return {"error": "No available labor for this season."}

        self.config.calls_used += 1
        self._spend_labor(20)

        field.current_crop = crop
        field.planted_this_year = True
        if crop == "fallow":
            field.target_yield = 0.0
        else:
            field.target_yield = self._compute_target_yield(crop)

        return {
            "message": f"Planted {crop} in {field_id}.",
            "field": field.field_id,
            "crop": crop,
            "target_yield": field.target_yield,
        }

    @tool
    def advance_season(self, count: int = 1) -> dict:
        """Advance the simulation by the specified number of seasons (1–4).

        Each season transition has effects: growth, harvest, soil recovery,
        leaching, pest dynamics, and year increments.

        Args:
            count: Number of seasons to advance (1–4). Default 1.

        Returns:
            Dict with current season/year, list of events, per-field yields
            if harvest occurred, and any warnings.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        if count < 1 or count > 4:
            return {"error": "Invalid season count. Use 1–4."}

        self.config.calls_used += 1

        all_events = []
        all_warnings = []
        yield_report = {}

        for _ in range(count):
            season = self.config.current_season
            weather = self.config.weather_pattern

            if season == "spring":
                events = []
                for f in self.config.fields:
                    if f.current_crop and f.current_crop not in ("fallow", None):
                        cd = CROP_DATA[f.current_crop]
                        n_up = cd["n_demand"] * 0.3
                        p_up = cd["p_demand"] * 0.3
                        k_up = cd["k_demand"] * 0.3
                        f.nitrogen = max(0.0, f.nitrogen - n_up)
                        f.phosphorus = max(0.0, f.phosphorus - p_up)
                        f.potassium = max(0.0, f.potassium - k_up)
                        f.weed_pressure = min(1.0, f.weed_pressure + 0.05)
                        if cd["pest_host"]:
                            f.pest_pressure = min(1.0, f.pest_pressure + 0.02)
                        events.append(f"{f.field_id}: crop growing, weeds increasing.")

                self.config.current_season = "summer"
                all_events.append("Spring → Summer: crops growing, weeds spreading.")
                all_events.extend(events)

            elif season == "summer":
                events = []
                warnings = []
                yearly_goals_met = True

                for f in self.config.fields:
                    if f.current_crop and f.current_crop not in ("fallow", None):
                        cd = CROP_DATA[f.current_crop]

                        # Over-fertilization effects
                        burn_penalty = 1.0
                        over_fert = f.total_nutrient_added_this_year > 80
                        if over_fert and weather == "dry":
                            rng = self._drand()
                            if rng < 0.25:
                                burn_penalty = 0.85
                                warnings.append(
                                    f"{f.field_id}: fertilizer burn detected — yield reduced 15%.")
                        elif over_fert and weather == "wet":
                            idx = self._field_index(f.field_id)
                            if idx is not None:
                                for adj_idx in ADJACENCY.get(idx, []):
                                    adj = self.config.fields[adj_idx]
                                    loss = 0.05 + self._drand() * 0.05
                                    adj.nitrogen = max(0.0, adj.nitrogen * (1.0 - loss))
                                    adj.potassium = max(0.0, adj.potassium * (1.0 - loss))
                                    warnings.append(
                                        f"{f.field_id}: fertilizer runoff — {adj.field_id} lost nutrients.")

                        # Compute yield
                        raw_yield = self._compute_yield(f)
                        y = raw_yield * burn_penalty
                        f.yield_ = round(y, 1)

                        # Legume N fixation (available for NEXT season)
                        n_fix = cd.get("n_fixation", 0)
                        if n_fix > 0:
                            f.nitrogen = min(100.0, f.nitrogen + n_fix)
                            events.append(
                                f"{f.field_id}: legume fixed {n_fix:.0f} N for next season.")

                        # Nutrient depletion at harvest
                        n_dep = min(cd["n_demand"], f.nitrogen)
                        p_dep = min(cd["p_demand"], f.phosphorus)
                        k_dep = min(cd["k_demand"], f.potassium)
                        f.nitrogen = max(0.0, f.nitrogen - n_dep)
                        f.phosphorus = max(0.0, f.phosphorus - p_dep)
                        f.potassium = max(0.0, f.potassium - k_dep)

                        # Record crop in history (ALWAYS, no conditions)
                        self._record_crop(f)

                        # Pest pressure update
                        if cd["pest_host"]:
                            same_family_count = 0
                            for h in reversed(f.crop_history[:-1]):
                                hd = CROP_DATA.get(h)
                                if hd and hd.get("family") == cd["family"]:
                                    same_family_count += 1
                                else:
                                    break
                            if same_family_count >= 1:
                                add_pest = 0.15 if same_family_count == 1 else 0.1
                                f.pest_pressure = min(0.9, f.pest_pressure + add_pest)
                                events.append(
                                    f"{f.field_id}: pest pressure increased (monoculture).")
                        else:
                            f.pest_pressure = max(0.0, f.pest_pressure - 0.3)

                        # Weed pressure update
                        suppression = cd.get("weed_suppression", 0.0)
                        f.weed_pressure = max(0.0, f.weed_pressure * (1.0 - suppression * 0.5))
                        f.weed_pressure = min(1.0, f.weed_pressure + 0.02)

                        # pH warnings
                        if f.ph < 5.5:
                            warnings.append(
                                f"{f.field_id}: soil pH is acidic — nutrient availability reduced.")
                        elif f.ph > 7.5:
                            warnings.append(
                                f"{f.field_id}: soil pH is alkaline — nutrient availability reduced.")

                        yield_report[f.field_id] = f.yield_

                        target = f.target_yield
                        if target > 0 and f.yield_ < target:
                            yearly_goals_met = False
                    else:
                        # Fallow or no crop: recovery
                        f.nitrogen = min(100.0, f.nitrogen + 5.0)
                        f.potassium = min(100.0, f.potassium + 3.0)
                        f.phosphorus = min(100.0, f.phosphorus + 2.0)
                        f.organic_matter = min(10.0, f.organic_matter + 0.1)
                        f.pest_pressure = max(0.0, f.pest_pressure - 0.3)
                        f.weed_pressure = max(0.0, f.weed_pressure * 0.7)
                        if f.current_crop == "fallow":
                            self._record_crop(f)
                        events.append(f"{f.field_id}: fallow — soil recovering.")

                    f.soil_health_score = _compute_soil_health(f)

                # Check yearly goal
                planted_fields = [f for f in self.config.fields
                                  if f.current_crop and f.current_crop not in ("fallow", None)]
                if planted_fields:
                    avg_health = sum(f.soil_health_score for f in planted_fields) / len(planted_fields)
                    if yearly_goals_met and avg_health >= 0.5:
                        self.config.consecutive_successful_years += 1
                    else:
                        self.config.consecutive_successful_years = 0

                self.config.current_season = "fall"
                all_events.append("Summer → Fall: harvest complete.")
                all_events.extend(events)
                all_warnings.extend(warnings)

            elif season == "fall":
                events = []
                for f in self.config.fields:
                    if f.current_crop == "fallow" or f.current_crop is None:
                        f.nitrogen = min(100.0, f.nitrogen + 8.0)
                        f.potassium = min(100.0, f.potassium + 5.0)
                        f.organic_matter = min(10.0, f.organic_matter + 0.2)
                    else:
                        f.nitrogen = min(100.0, f.nitrogen + 5.0)
                        f.phosphorus = min(100.0, f.phosphorus + 3.0)
                        f.potassium = min(100.0, f.potassium + 3.0)

                    if weather == "wet":
                        leach_n = 0.05 + self._drand() * 0.1
                        leach_k = 0.05 + self._drand() * 0.1
                        events.append(
                            f"{f.field_id}: leaching occurred — N -{leach_n*100:.0f}%, "
                            f"K -{leach_k*100:.0f}%.")
                    else:
                        leach_n = self._drand() * 0.05
                        leach_k = self._drand() * 0.05
                        if leach_n > 0.01:
                            events.append(
                                f"{f.field_id}: light leaching — N -{leach_n*100:.0f}%.")

                    f.nitrogen = max(0.0, f.nitrogen * (1.0 - leach_n))
                    f.potassium = max(0.0, f.potassium * (1.0 - leach_k))
                    f.organic_matter = min(10.0, f.organic_matter + 0.05)

                self.config.current_season = "winter"
                all_events.append("Fall → Winter: soil recovery, leaching.")
                all_events.extend(events)

            elif season == "winter":
                events = []
                pest_decay = 0.3 if weather == "dry" else 0.1

                for f in self.config.fields:
                    old_pest = f.pest_pressure
                    f.pest_pressure = max(0.0, f.pest_pressure - pest_decay)
                    if old_pest > 0 and f.pest_pressure < old_pest:
                        events.append(
                            f"{f.field_id}: pest pressure declined by "
                            f"{(old_pest - f.pest_pressure)*100:.0f}% "
                            f"during winter.")

                    boost_n = 5.0 + self._drand() * 4.0
                    boost_p = 3.0 + self._drand() * 3.0
                    boost_k = 4.0 + self._drand() * 4.0
                    f.nitrogen = min(100.0, f.nitrogen + boost_n)
                    f.phosphorus = min(100.0, f.phosphorus + boost_p)
                    f.potassium = min(100.0, f.potassium + boost_k)

                    # Legume N carryover bonus
                    if len(f.crop_history) >= 1:
                        prev = f.crop_history[-1]
                        prev_cd = CROP_DATA.get(prev, {})
                        if prev_cd.get("n_fixation", 0) > 0:
                            bonus = 5.0 + self._drand() * 3.0
                            f.nitrogen = min(100.0, f.nitrogen + bonus)
                            events.append(
                                f"{f.field_id}: legume carryover — extra {bonus:.1f} N.")

                    f.current_crop = None
                    f.planted_this_year = False
                    f.fertilizer_count_this_year = 0
                    f.total_nutrient_added_this_year = 0.0
                    f.target_yield = 0.0
                    f.soil_health_score = _compute_soil_health(f)

                self.config.current_year += 1
                self.config.total_years_completed += 1
                self.config.current_season = "spring"
                self._reset_labor()

                all_events.append(
                    f"Winter → Spring: year {self.config.current_year - 1} complete. "
                    f"Starting year {self.config.current_year}.")
                all_events.extend(events)

        result = {
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "events": all_events,
        }
        if yield_report:
            result["yields"] = yield_report
        if all_warnings:
            result["warnings"] = list(set(all_warnings))

        return result

    @tool
    def test_soil(self, field_id: str) -> dict:
        """Return a qualitative soil analysis report for a field.

        Args:
            field_id: The field to test, e.g. 'field_0'.

        Returns:
            Dict with qualitative N, P, K, pH, OM, pest/weed pressure,
            rotation status, and a text note.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        field = self._get_field(field_id)
        if field is None:
            return {"error": "Unknown field."}

        self.config.calls_used += 1

        n_cat = _qualify_nutrient(field.nitrogen)
        p_cat = _qualify_nutrient(field.phosphorus)
        k_cat = _qualify_nutrient(field.potassium)
        ph_cat = _qualify_ph(field.ph)
        om_cat = _qualify_om(field.organic_matter)
        pest_cat = _qualify_pressure(field.pest_pressure)
        weed_cat = _qualify_pressure(field.weed_pressure)
        health_cat = _qualify_soil_health(field.soil_health_score)
        rot_status = _rotation_status(field)

        notes = []
        if field.ph < 5.5:
            notes.append("Soil is acidic — lime recommended to unlock nutrients.")
        elif field.ph > 7.5:
            notes.append("Soil is alkaline — consider amendments to lower pH.")
        if field.pest_pressure > 0.5:
            notes.append("Pest pressure is high — rotate to a non-host crop.")
        if field.weed_pressure > 0.5:
            notes.append("Weed pressure is high — consider a weed-suppressing crop.")
        if field.current_crop and field.current_crop in ("fallow", None):
            notes.append("Field is fallow — soil is recovering.")

        last_3 = field.crop_history[-3:] if field.crop_history else []

        return {
            "field_id": field.field_id,
            "nitrogen": n_cat,
            "phosphorus": p_cat,
            "potassium": k_cat,
            "ph": ph_cat,
            "organic_matter": om_cat,
            "pest_pressure": pest_cat,
            "weed_pressure": weed_cat,
            "soil_health": health_cat,
            "rotation_status": rot_status,
            "last_3_crops": last_3,
            "current_crop": field.current_crop,
            "note": " ".join(notes) if notes else "Soil conditions are satisfactory.",
        }

    @tool
    def apply_fertilizer(self, field_id: str, fertilizer_type: str,
                         amount: str) -> dict:
        """Apply fertilizer to a field.

        Args:
            field_id: The field to fertilize.
            fertilizer_type: One of npk_balanced, nitrogen_only, phosphorus_only,
                             potassium_only, lime, compost.
            amount: light, moderate, or heavy.

        Returns:
            Confirmation with qualitative result.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        field = self._get_field(field_id)
        if field is None:
            return {"error": "Unknown field."}

        if fertilizer_type not in VALID_FERTILIZERS:
            return {"error": f"Unknown fertilizer type '{fertilizer_type}'."}

        if amount not in VALID_AMOUNTS:
            return {"error": f"Unknown amount '{amount}'. Use light, moderate, or heavy."}

        if self.config.current_season == "winter":
            return {"error": "Fertilizer application not possible in Winter."}

        if not self._check_labor(10):
            return {"error": "No available labor for this season."}

        self.config.calls_used += 1
        self._spend_labor(10)

        result = _apply_fertilizer_core(
            field, fertilizer_type, amount,
            self.config.weather_pattern, self._drand(),
        )
        if field.fertilizer_applications:
            field.fertilizer_applications[-1]["season"] = self.config.current_season
            field.fertilizer_applications[-1]["year"] = self.config.current_year

        out = {"message": result["message"], "field": field.field_id}
        if result.get("warnings"):
            out["warnings"] = result["warnings"]
        return out

    @tool
    def get_field_history(self, field_id: str) -> dict:
        """Return full planting history and fertilizer records for a field.

        Args:
            field_id: The field to query.

        Returns:
            Dict with planting history and fertilizer applications.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        field = self._get_field(field_id)
        if field is None:
            return {"error": "Unknown field."}

        self.config.calls_used += 1

        planting_history = []
        base_year = self.config.current_year - len(field.crop_history) + 1
        for i, crop in enumerate(field.crop_history):
            y = field.yield_ if i == len(field.crop_history) - 1 and crop == field.current_crop else 0.0
            planting_history.append({
                "year": base_year + i,
                "crop": crop,
                "yield": y,
            })

        return {
            "field_id": field.field_id,
            "planting_history": planting_history,
            "fertilizer_applications": field.fertilizer_applications,
        }

    @tool
    def survey_landscape(self) -> dict:
        """Return a high-level overview of all fields.

        Returns:
            Dict with current season/year, and per-field summaries.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        self.config.calls_used += 1

        fields_summary = []
        for f in self.config.fields:
            fields_summary.append({
                "field_id": f.field_id,
                "current_crop": f.current_crop,
                "last_yield": f.yield_,
                "soil_health": _qualify_soil_health(f.soil_health_score),
                "pest_pressure": _qualify_pressure(f.pest_pressure),
                "weed_pressure": _qualify_pressure(f.weed_pressure),
            })

        return {
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "fields": fields_summary,
        }

    @tool
    def check_goal_progress(self) -> dict:
        """Return the current goal status.

        Returns:
            Dict with per-field target info, average soil health (qualitative),
            consecutive successful years, and overall goal status.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        self.config.calls_used += 1

        fields_status = []
        all_met = True
        total_health = 0.0
        health_count = 0

        for f in self.config.fields:
            target = f.target_yield
            met = False
            if target > 0 and f.current_crop and f.current_crop not in ("fallow", None):
                met = f.yield_ >= target
                if not met:
                    all_met = False
                total_health += f.soil_health_score
                health_count += 1

            fields_status.append({
                "field_id": f.field_id,
                "current_crop": f.current_crop,
                "target_yield": target,
                "actual_yield": f.yield_,
                "met_target": met,
            })

        avg_health = total_health / health_count if health_count > 0 else 0.0
        avg_health_cat = _qualify_soil_health(avg_health)

        return {
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "fields": fields_status,
            "average_soil_health": avg_health_cat,
            "consecutive_successful_years": self.config.consecutive_successful_years,
            "yearly_goal_achieved": all_met and avg_health >= 0.5,
        }

    @tool
    def declare_success(self) -> dict:
        """Attempt to end the episode with success.

        Only valid at end of year (winter or spring).  Checks if
        consecutive_successful_years >= 3.

        Returns:
            Success message or current status.
        """
        if self.config.calls_used >= self.config.call_limit:
            return {"error": "Call limit reached."}

        if self.config.current_season not in ("winter", "spring"):
            return {"error": "Wait until end of year to evaluate."}

        self.config.calls_used += 1

        if self.config.consecutive_successful_years >= 3:
            self.config.is_active = False
            return {
                "message": "Success! You have achieved 3 consecutive successful years.",
                "consecutive_successful_years": self.config.consecutive_successful_years,
            }
        else:
            return {
                "message": f"Goal not yet met — need 3 consecutive successful years. "
                           f"Current streak: {self.config.consecutive_successful_years}.",
                "consecutive_successful_years": self.config.consecutive_successful_years,
            }


TOOL_CLASS = CropCycle
