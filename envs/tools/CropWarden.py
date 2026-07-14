"""
CropWarden — A Crop Rotation & Soil Management Discovery Environment

The agent manages a 2×3 grid of farm plots over 9 growing seasons,
discovering hidden mechanics around soil nutrients, rotation effects,
pest emergence, companion planting, and budget constraints.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference Data (immutable, used internally)
# ---------------------------------------------------------------------------

CROP_DATA: Dict[str, dict] = {
    "corn":     {"base_yield": 100, "seed_cost": 3, "n_removal": 0.9,  "p_removal": 0.37, "k_removal": 0.27,
                 "ideal_ph_min": 5.8, "ideal_ph_max": 6.2, "pest_attracted": "corn_rootworm", "market_price": 4.0},
    "soybean":  {"base_yield": 45,  "seed_cost": 2, "n_removal": 3.8,  "p_removal": 0.80, "k_removal": 1.40,
                 "ideal_ph_min": 6.3, "ideal_ph_max": 6.5, "pest_attracted": "soybean_aphid", "market_price": 9.5},
    "wheat":    {"base_yield": 60,  "seed_cost": 2, "n_removal": 1.2,  "p_removal": 0.52, "k_removal": 0.37,
                 "ideal_ph_min": 6.3, "ideal_ph_max": 6.5, "pest_attracted": "none", "market_price": 5.5},
    "tomato":   {"base_yield": 80,  "seed_cost": 4, "n_removal": 2.0,  "p_removal": 0.60, "k_removal": 2.50,
                 "ideal_ph_min": 6.0, "ideal_ph_max": 6.8, "pest_attracted": "tomato_hornworm", "market_price": 12.0},
    "pea":      {"base_yield": 40,  "seed_cost": 2, "n_removal": 0.0,  "p_removal": 0.40, "k_removal": 0.50,
                 "ideal_ph_min": 6.0, "ideal_ph_max": 7.0, "pest_attracted": "none", "market_price": 8.0},
    "sunflower":{"base_yield": 50,  "seed_cost": 2, "n_removal": 2.66, "p_removal": 0.92, "k_removal": 1.06,
                 "ideal_ph_min": 5.5, "ideal_ph_max": 6.5, "pest_attracted": "none", "market_price": 6.0},
    "squash":   {"base_yield": 70,  "seed_cost": 3, "n_removal": 1.5,  "p_removal": 0.50, "k_removal": 1.80,
                 "ideal_ph_min": 6.0, "ideal_ph_max": 6.8, "pest_attracted": "none", "market_price": 7.0},
    "marigold": {"base_yield": 0,   "seed_cost": 1, "n_removal": 0.5,  "p_removal": 0.15, "k_removal": 0.40,
                 "ideal_ph_min": 6.0, "ideal_ph_max": 7.0, "pest_attracted": "whitefly", "market_price": 0},
}

# Rotation effect matrix: [previous_crop][current_crop] -> multiplier
ROTATION_MATRIX: Dict[str, Dict[str, float]] = {
    "corn":     {"corn": 0.85, "soybean": 1.08, "wheat": 1.03, "tomato": 0.95, "pea": 1.00, "sunflower": 0.95, "squash": 1.00, "marigold": 1.00},
    "soybean":  {"corn": 1.10, "soybean": 0.85, "wheat": 1.05, "tomato": 0.95, "pea": 1.00, "sunflower": 0.95, "squash": 1.00, "marigold": 1.00},
    "wheat":    {"corn": 1.05, "soybean": 1.05, "wheat": 0.85, "tomato": 1.00, "pea": 1.00, "sunflower": 1.00, "squash": 1.00, "marigold": 1.00},
    "tomato":   {"corn": 0.95, "soybean": 1.00, "wheat": 1.00, "tomato": 0.80, "pea": 1.00, "sunflower": 0.95, "squash": 0.95, "marigold": 1.05},
    "pea":      {"corn": 1.15, "soybean": 1.10, "wheat": 1.10, "tomato": 1.08, "pea": 0.80, "sunflower": 1.00, "squash": 1.05, "marigold": 1.00},
    "sunflower":{"corn": 0.90, "soybean": 0.90, "wheat": 0.90, "tomato": 0.90, "pea": 0.90, "sunflower": 0.80, "squash": 0.90, "marigold": 0.90},
    "squash":   {"corn": 1.03, "soybean": 1.00, "wheat": 1.00, "tomato": 0.95, "pea": 1.00, "sunflower": 0.95, "squash": 0.80, "marigold": 1.00},
    "marigold": {"corn": 1.00, "soybean": 1.00, "wheat": 1.00, "tomato": 1.08, "pea": 1.00, "sunflower": 1.00, "squash": 1.00, "marigold": 1.00},
}

# Companion planting pair effects: (crop_a, crop_b) -> (mult_for_a, mult_for_b)
COMPANION_PAIRS: Dict[tuple, tuple] = {
    ("corn", "pea"):      (1.08, 1.08),
    ("corn", "squash"):   (1.05, 1.05),
    ("pea", "squash"):    (1.05, 1.05),
    ("tomato", "marigold"): (1.10, 1.00),
}

# Sunflower is antagonistic to all crops except itself
SUNFLOWER_ANTAGONIST = 0.90

# Grid layout and adjacency
PLOT_GRID = [["plot_01", "plot_02", "plot_03"],
             ["plot_04", "plot_05", "plot_06"]]

PLOT_IDS = ["plot_01", "plot_02", "plot_03", "plot_04", "plot_05", "plot_06"]

# Precompute adjacency: each plot -> list of adjacent plot ids (sorted)
_ADJACENCY: Dict[str, List[str]] = {}
for r in range(2):
    for c in range(3):
        pid = PLOT_GRID[r][c]
        neighbors = []
        if r > 0:
            neighbors.append(PLOT_GRID[r - 1][c])
        if r < 1:
            neighbors.append(PLOT_GRID[r + 1][c])
        if c > 0:
            neighbors.append(PLOT_GRID[r][c - 1])
        if c < 2:
            neighbors.append(PLOT_GRID[r][c + 1])
        _ADJACENCY[pid] = sorted(neighbors)

# Precompute neighbourhood for Three Sisters detection
_NEIGHBOURHOOD: Dict[str, List[str]] = {}
for pid in PLOT_IDS:
    nb = [pid] + _ADJACENCY[pid]
    extra = []
    for nid in _ADJACENCY[pid]:
        for nnid in _ADJACENCY[nid]:
            if nnid not in nb and nnid not in extra:
                extra.append(nnid)
    nb.extend(sorted(extra))
    _NEIGHBOURHOOD[pid] = nb

# Initial plot configuration
INITIAL_PLOTS = {
    "plot_01": {"n": 70, "p": 50, "k": 60, "ph": 6.5, "om": 0.5},
    "plot_02": {"n": 65, "p": 55, "k": 55, "ph": 6.3, "om": 0.5},
    "plot_03": {"n": 75, "p": 45, "k": 65, "ph": 6.7, "om": 0.5},
    "plot_04": {"n": 68, "p": 52, "k": 58, "ph": 6.4, "om": 0.5},
    "plot_05": {"n": 72, "p": 48, "k": 62, "ph": 6.6, "om": 0.5},
    "plot_06": {"n": 60, "p": 60, "k": 60, "ph": 6.2, "om": 0.5},
}


def _qualitative(val: float) -> str:
    """Map a numeric soil nutrient level to a qualitative label."""
    if val < 25:
        return "depleted"
    elif val < 45:
        return "low"
    elif val < 65:
        return "moderate"
    elif val < 85:
        return "adequate"
    else:
        return "excessive"


def _pest_severity_qualitative(sev: float) -> str:
    """Map numeric pest severity to a qualitative label."""
    if sev <= 0:
        return "none"
    elif sev < 0.3:
        return "light"
    elif sev < 0.6:
        return "moderate"
    else:
        return "severe"


# ---------------------------------------------------------------------------
# Pydantic Database Schema
# ---------------------------------------------------------------------------

class CropType(BaseModel):
    """Reference data for a crop type (immutable)."""
    name: str = Field(..., description="Crop name")
    base_yield: float = Field(..., ge=0, description="Base yield before modifiers")
    seed_cost: float = Field(..., ge=0, description="Cost to plant this crop")
    n_removal: float = Field(..., ge=0, description="Nitrogen removed per unit harvested")
    p_removal: float = Field(..., ge=0, description="Phosphorus removed per unit harvested")
    k_removal: float = Field(..., ge=0, description="Potassium removed per unit harvested")
    ideal_ph_min: float = Field(..., ge=0, description="Minimum ideal pH")
    ideal_ph_max: float = Field(..., ge=0, description="Maximum ideal pH")
    pest_attracted: str = Field(..., description="Pest type this crop attracts (or 'none')")
    market_price: float = Field(..., ge=0, description="Price per unit yield")


class Plot(BaseModel):
    """A single farm plot in the 2x3 grid."""
    plot_id: str = Field(..., pattern=r"^plot_0[1-6]$", description="Plot identifier")
    crop_planted: Optional[str] = Field(default=None, description="Current crop or None (fallow)")
    growth_stage: str = Field(default="fallow", description="fallow|planted|seedling|mature|harvested")
    yield_this_season: Optional[float] = Field(default=None, description="Yield harvested this season")
    revenue_this_season: Optional[float] = Field(default=None, description="Revenue from harvested crop")
    has_pest_infestation: bool = Field(default=False, description="True if a pest is active")
    pest_type: Optional[str] = Field(default=None, description="Pest type if present")
    pest_severity: float = Field(default=0.0, ge=0.0, le=1.0, description="Pest severity 0-1")
    previous_crop: Optional[str] = Field(default=None, description="Crop planted in previous season")
    n_level: float = Field(default=70.0, ge=0.0, le=100.0, description="Soil nitrogen 0-100")
    p_level: float = Field(default=50.0, ge=0.0, le=100.0, description="Soil phosphorus 0-100")
    k_level: float = Field(default=60.0, ge=0.0, le=100.0, description="Soil potassium 0-100")
    ph: float = Field(default=6.5, ge=4.0, le=8.0, description="Soil pH")
    organic_matter: float = Field(default=0.5, ge=0.0, le=1.0, description="Organic matter 0-1")
    consecutive_same_crop: int = Field(default=0, ge=0, description="Consecutive seasons with same crop")
    n_applied: float = Field(default=0.0, ge=0.0, description="N fertilizer applied this season")
    p_applied: float = Field(default=0.0, ge=0.0, description="P fertilizer applied this season")
    k_applied: float = Field(default=0.0, ge=0.0, description="K fertilizer applied this season")
    irrigated_this_season: bool = Field(default=False, description="Whether irrigated this season")


class SoilHealthRecord(BaseModel):
    """Record of soil health at end of a season for win condition checking."""
    season: int = Field(..., description="Season number (0-2)")
    year: int = Field(..., description="Year number (1-3)")
    soil_health_index: float = Field(..., ge=0.0, le=1.0, description="Soil health at this point")


class FarmState(BaseModel):
    """Top-level state for the CropWarden environment."""
    current_season: int = Field(default=0, ge=0, le=2, description="0=Spring, 1=Summer, 2=Fall")
    current_year: int = Field(default=1, ge=1, le=3, description="Year counter (1-3)")
    total_seasons_elapsed: int = Field(default=0, ge=0, le=8, description="Seasons elapsed")
    is_active: bool = Field(default=True, description="Episode ongoing")
    total_calls: int = Field(default=0, ge=0, description="Tool calls made")
    call_limit: int = Field(default=250, ge=1, description="Maximum tool calls")
    cumulative_yield: float = Field(default=0.0, ge=0.0, description="Sum of all harvested yields")
    cumulative_revenue: float = Field(default=0.0, ge=0.0, description="Sum of revenue from harvested crops")
    yield_target: float = Field(default=600.0, ge=0.0, description="Cumulative yield needed to win")
    soil_health_index: float = Field(default=0.7, ge=0.0, le=1.0, description="Current soil health index")
    budget: float = Field(default=200.0, ge=0.0, description="Remaining budget")
    last_event_log: List[str] = Field(default_factory=list, description="Key events from most recent season advance")
    hidden_weather_pattern: str = Field(default="normal", description="Weather: normal|wet|dry")
    plots: Dict[str, Plot] = Field(default_factory=dict, description="Plot states keyed by plot_id")
    soil_health_history: List[SoilHealthRecord] = Field(default_factory=list, description="Soil health per season for win check")

    class Config:
        extra = "forbid"


DATABASE_SCHEMA = [CropType, Plot, SoilHealthRecord, FarmState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CropWarden:
    """Crop rotation and soil management discovery environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = FarmState(**config)

        # If plots were not provided in config, build defaults
        if not self.config.plots:
            for pid, init in INITIAL_PLOTS.items():
                self.config.plots[pid] = Plot(
                    plot_id=pid,
                    n_level=init["n"],
                    p_level=init["p"],
                    k_level=init["k"],
                    ph=init["ph"],
                    organic_matter=init["om"],
                )

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _get_crop(self, name: str) -> dict:
        return CROP_DATA[name]

    def _get_plots_sorted(self) -> List[Plot]:
        """Return plots in consistent order."""
        return [self.config.plots[pid] for pid in sorted(self.config.plots.keys())]

    def _compute_soil_health(self) -> float:
        """Recompute soil health index as average of normalised N, P, K, pH across all plots."""
        plots = self._get_plots_sorted()
        if not plots:
            return 1.0
        total = 0.0
        count = 0
        for p in plots:
            total += p.n_level / 100.0
            total += p.p_level / 100.0
            total += p.k_level / 100.0
            ph_norm = max(0.0, min(1.0, 1.0 - abs(p.ph - 6.5) / 3.0))
            total += ph_norm
            count += 4
        return total / count if count > 0 else 0.7

    def _nutrient_factor(self, level: float, need: float) -> float:
        """Compute nutrient factor based on soil level and crop need."""
        if level < 20:
            return 0.3 + 0.7 * (level / 20.0)
        elif level > 90:
            return max(0.3, 1.0 - 0.7 * ((level - 90.0) / 10.0))
        else:
            return 1.0

    def _ph_factor(self, ph: float, crop: dict) -> float:
        """Compute pH factor for a crop."""
        ideal_min = crop["ideal_ph_min"]
        ideal_max = crop["ideal_ph_max"]
        if ph < ideal_min:
            return max(0.7, 1.0 - 0.3 * ((ideal_min - ph) / 1.5))
        elif ph > ideal_max:
            return max(0.7, 1.0 - 0.3 * ((ph - ideal_max) / 1.5))
        else:
            return 1.0

    def _get_rotation_factor(self, previous_crop: Optional[str], current_crop: str) -> float:
        """Get rotation multiplier from the hidden rotation matrix."""
        if previous_crop is None:
            return 1.0
        prev = previous_crop
        curr = current_crop
        if prev in ROTATION_MATRIX and curr in ROTATION_MATRIX[prev]:
            return ROTATION_MATRIX[prev][curr]
        return 1.0

    def _get_adjacent_crops(self, plot_id: str) -> Dict[str, Optional[str]]:
        """Get crop_planted for each adjacent plot."""
        result = {}
        for nid in _ADJACENCY.get(plot_id, []):
            result[nid] = self.config.plots[nid].crop_planted
        return result

    def _check_three_sisters(self, plot_id: str) -> bool:
        """
        Check if this plot is part of a Three Sisters triplet.

        Three plots (corn, pea, squash) form a connected component where each
        shares at least one edge with another in the set.
        """
        plot = self.config.plots[plot_id]
        crop = plot.crop_planted
        if crop not in ("corn", "pea", "squash"):
            return False

        needed = {"corn", "pea", "squash"}

        candidates: Dict[str, str] = {}
        for pid in _NEIGHBOURHOOD.get(plot_id, []):
            pc = self.config.plots[pid].crop_planted
            if pc in needed:
                candidates[pid] = pc

        found = set(candidates.values())
        if not needed.issubset(found):
            return False

        crop_to_pid: Dict[str, str] = {}
        for pid, pc in candidates.items():
            if pc not in crop_to_pid:
                crop_to_pid[pc] = pid

        if len(crop_to_pid) < 3:
            return False

        selected = list(crop_to_pid.values())

        for pid in selected:
            adj_in_set = [n for n in _ADJACENCY.get(pid, []) if n in selected]
            if not adj_in_set:
                return False

        return True

    def _get_companion_factor(self, plot_id: str) -> float:
        """Compute companion planting multiplier for a plot."""
        plot = self.config.plots[plot_id]
        crop = plot.crop_planted
        if crop is None:
            return 1.0

        factor = 1.0

        three_sisters = self._check_three_sisters(plot_id)

        if three_sisters:
            factor *= 1.20
        else:
            adj_crops = self._get_adjacent_crops(plot_id)
            for nid, adj_crop in adj_crops.items():
                if adj_crop is None:
                    continue
                pair = tuple(sorted([crop, adj_crop]))
                if pair in COMPANION_PAIRS:
                    a_mult, b_mult = COMPANION_PAIRS[pair]
                    if pair[0] == crop:
                        factor *= a_mult
                    else:
                        factor *= b_mult

                if adj_crop == "sunflower" and crop != "sunflower":
                    factor *= SUNFLOWER_ANTAGONIST

        return factor

    def _over_fertilization_penalty(self, plot: Plot, crop: dict) -> float:
        """Compute over-fertilization penalty factor from applied amounts."""
        penalty = 1.0
        n_need = crop["n_removal"]
        p_need = crop["p_removal"]
        k_need = crop["k_removal"]

        if n_need > 0 and plot.n_applied > n_need * 2:
            penalty *= 0.85
        if p_need > 0 and plot.p_applied > p_need * 2:
            penalty *= 0.90
        if k_need > 0 and plot.k_applied > k_need * 2:
            penalty *= 0.90

        return penalty

    def _compute_yield(self, plot: Plot) -> (float, float):
        """Compute yield and market price for a crop being harvested."""
        crop_name = plot.crop_planted
        if crop_name is None:
            return 0.0, 0.0

        crop = self._get_crop(crop_name)

        nf = self._nutrient_factor(plot.n_level, crop["n_removal"])
        pf = self._nutrient_factor(plot.p_level, crop["p_removal"])
        kf = self._nutrient_factor(plot.k_level, crop["k_removal"])
        phf = self._ph_factor(plot.ph, crop)
        soil_suitability = nf * pf * kf * phf

        rotation_factor = self._get_rotation_factor(plot.previous_crop, crop_name)
        companion_factor = self._get_companion_factor(plot.plot_id)
        pest_factor = max(0.2, 1.0 - plot.pest_severity)
        over_fert_penalty = self._over_fertilization_penalty(plot, crop)

        base_yield = crop["base_yield"]
        raw_yield = base_yield * soil_suitability * rotation_factor * companion_factor * pest_factor * over_fert_penalty

        return raw_yield, crop["market_price"]

    def _apply_nutrient_depletion(self, plot: Plot, yield_achieved: float, crop: dict):
        """Deplete soil nutrients based on harvested yield."""
        if crop["base_yield"] <= 0:
            return

        ratio = yield_achieved / crop["base_yield"]
        n_removed = crop["n_removal"] * ratio
        p_removed = crop["p_removal"] * ratio
        k_removed = crop["k_removal"] * ratio

        plot.n_level = max(0.0, min(100.0, plot.n_level - n_removed))
        plot.p_level = max(0.0, min(100.0, plot.p_level - p_removed))
        plot.k_level = max(0.0, min(100.0, plot.k_level - k_removed))

    def _natural_replenishment(self, plot: Plot):
        """Apply natural nutrient replenishment for a plot."""
        plot.n_level = min(100.0, plot.n_level + 0.5)
        plot.p_level = min(100.0, plot.p_level + 0.3)
        plot.k_level = min(100.0, plot.k_level + 0.4)

        if plot.previous_crop == "pea":
            plot.n_level = min(100.0, plot.n_level + 1.5)

        if plot.crop_planted is None:
            plot.organic_matter = min(1.0, plot.organic_matter + 0.02)

    def _check_pest_emergence(self, plot: Plot, events: List[str]):
        """Check and apply pest emergence conditions for a plot."""
        crop = plot.crop_planted
        if crop is None:
            return

        pest = None
        severity = 0.0
        season = self.config.current_season

        if crop == "corn" and plot.consecutive_same_crop >= 2:
            pest = "corn_rootworm"
            severity = min(0.7, 0.3 + 0.2 * (plot.consecutive_same_crop - 2))

        if crop == "soybean" and season == 1 and plot.consecutive_same_crop >= 1:
            pest = "soybean_aphid"
            if plot.has_pest_infestation and plot.pest_type == "soybean_aphid":
                severity = min(1.0, plot.pest_severity * 2)
            else:
                severity = 0.2

        if crop == "tomato" and season == 1:
            pest = "tomato_hornworm"
            severity = 0.3

        if crop == "tomato" and plot.consecutive_same_crop >= 2:
            pest = "whitefly"
            severity = 0.3
            for nid in _ADJACENCY.get(plot.plot_id, []):
                if self.config.plots[nid].crop_planted == "marigold":
                    severity *= 0.2
                    break

        if pest is not None:
            if not plot.has_pest_infestation:
                plot.has_pest_infestation = True
                plot.pest_type = pest
                plot.pest_severity = severity
                events.append(f"{plot.plot_id}: Pest detected — {pest.replace('_', ' ').title()}!")
            else:
                if plot.pest_type == pest:
                    plot.pest_severity = min(1.0, plot.pest_severity + 0.1)
                else:
                    plot.pest_type = pest
                    plot.pest_severity = max(plot.pest_severity, severity)

        if plot.has_pest_infestation and plot.pest_type == "soybean_aphid":
            for nid in _ADJACENCY.get(plot.plot_id, []):
                nplot = self.config.plots[nid]
                if nplot.crop_planted == "soybean" and not nplot.has_pest_infestation:
                    spread_key = self.config.total_seasons_elapsed + sum(ord(c) for c in nid)
                    if spread_key % 2 == 0:
                        nplot.has_pest_infestation = True
                        nplot.pest_type = "soybean_aphid"
                        nplot.pest_severity = 0.15
                        events.append(f"{nid}: Pest spread — Soybean Aphid from {plot.plot_id}!")

        if plot.has_pest_infestation and plot.pest_type == "whitefly":
            for nid in _ADJACENCY.get(plot.plot_id, []):
                nplot = self.config.plots[nid]
                if nplot.crop_planted == "tomato" and not nplot.has_pest_infestation:
                    spread_key = self.config.total_seasons_elapsed + sum(ord(c) for c in nid) + 3
                    if spread_key % 5 < 2:
                        nplot.has_pest_infestation = True
                        nplot.pest_type = "whitefly"
                        nplot.pest_severity = 0.2
                        events.append(f"{nid}: Pest spread — Whitefly from {plot.plot_id}!")

    # -----------------------------------------------------------------------
    # Tools — total_calls is only incremented AFTER all validation passes
    # -----------------------------------------------------------------------

    @tool
    def plant_crop(self, plot_id: str, crop_type: Optional[str]) -> dict:
        """Plant a crop in a plot.

        The plot must be fallow or have a harvested crop. Costs seed cost
        from budget. After planting, growth progresses over seasons via
        advance_season.

        Args:
            plot_id: ID of the plot to plant in (plot_01–plot_06).
            crop_type: Crop to plant: corn, soybean, wheat, tomato, pea,
                       sunflower, squash, marigold, or None for fallow.

        Returns:
            Confirmation with plot_id, crop_type, budget remaining.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        if crop_type is not None and crop_type not in CROP_DATA:
            return {"error": f"Unknown crop {crop_type}."}

        plot = self.config.plots[plot_id]

        if plot.growth_stage in ("seedling", "mature"):
            return {
                "error": f"Plot {plot_id} is already planted with {plot.crop_planted}. "
                         f"Harvest or wait for harvest before replanting."
            }

        cost = 0.0 if crop_type is None else self._get_crop(crop_type)["seed_cost"]
        if cost > self.config.budget:
            return {
                "error": f"BUDGET EXHAUSTED — seed cost {cost} exceeds remaining budget {self.config.budget}."
            }

        # All validations passed — increment call counter and apply effects
        self.config.total_calls += 1
        self.config.budget -= cost

        plot.previous_crop = plot.crop_planted

        plot.crop_planted = crop_type
        if crop_type is not None:
            plot.growth_stage = "planted"
            if plot.previous_crop == crop_type:
                plot.consecutive_same_crop += 1
            else:
                plot.consecutive_same_crop = 1
        else:
            plot.growth_stage = "fallow"
            plot.consecutive_same_crop = 0
            plot.yield_this_season = None
            plot.revenue_this_season = None
            plot.has_pest_infestation = False
            plot.pest_type = None
            plot.pest_severity = 0.0

        plot.n_applied = 0.0
        plot.p_applied = 0.0
        plot.k_applied = 0.0

        return {
            "success": f"Planted {crop_type if crop_type else 'fallow'} in {plot_id}.",
            "budget_remaining": round(self.config.budget, 2)
        }

    @tool
    def apply_fertilizer(self, plot_id: str, n_amount: float, p_amount: float, k_amount: float) -> dict:
        """Apply N, P, K fertilizer to a plot.

        The amounts are recorded and used in yield computation at harvest.
        Over-application above crop uptake capacity triggers yield penalty
        and soil pH decline. Costs 0.2 budget per total unit applied.

        Args:
            plot_id: ID of the plot to fertilize.
            n_amount: Amount of nitrogen to apply (0–50).
            p_amount: Amount of phosphorus to apply (0–50).
            k_amount: Amount of potassium to apply (0–50).

        Returns:
            Confirmation with amounts applied and budget cost.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        if n_amount < 0 or p_amount < 0 or k_amount < 0:
            return {"error": "Fertilizer amounts must be non-negative."}

        plot = self.config.plots[plot_id]
        if plot.crop_planted is None:
            return {"error": f"No crop planted in {plot_id} to fertilize."}

        cost = (n_amount + p_amount + k_amount) * 0.2
        if cost > self.config.budget:
            return {
                "error": f"BUDGET EXHAUSTED — fertilizer cost {cost} exceeds remaining budget {self.config.budget}."
            }

        # All validations passed
        self.config.total_calls += 1
        self.config.budget -= cost

        plot.n_applied += n_amount
        plot.p_applied += p_amount
        plot.k_applied += k_amount

        plot.n_level = min(100.0, plot.n_level + n_amount)
        plot.p_level = min(100.0, plot.p_level + p_amount)
        plot.k_level = min(100.0, plot.k_level + k_amount)

        return {
            "success": f"Applied N:{n_amount} P:{p_amount} K:{k_amount} to {plot_id}.",
            "cost": round(cost, 2),
            "budget_remaining": round(self.config.budget, 2)
        }

    @tool
    def apply_pesticide(self, plot_id: str) -> dict:
        """Apply broad-spectrum pesticide to a plot.

        Reduces pest_severity by 70% (floor 0). Costs 8 budget units.
        Each application reduces organic_matter by 0.02 and soil_health
        by 0.01 (hidden side effects).

        Args:
            plot_id: ID of the plot to apply pesticide.

        Returns:
            Confirmation message.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        if 8 > self.config.budget:
            return {"error": "BUDGET EXHAUSTED."}

        # All validations passed
        self.config.total_calls += 1

        plot = self.config.plots[plot_id]
        self.config.budget -= 8

        plot.organic_matter = max(0.0, plot.organic_matter - 0.02)
        self.config.soil_health_index = max(0.0, self.config.soil_health_index - 0.01)

        if plot.has_pest_infestation:
            plot.pest_severity = max(0.0, plot.pest_severity * 0.3)
            msg = f"Pesticide applied to {plot_id}. Pest levels reduced."
        else:
            msg = f"No pest detected in {plot_id}. Unnecessary pesticide use costs budget and harms soil."

        return {
            "success": msg,
            "budget_remaining": round(self.config.budget, 2)
        }

    @tool
    def irrigate(self, plot_id: str) -> dict:
        """Apply irrigation to a plot.

        Costs 3 budget units. In dry weather prevents drought stress.
        In normal weather provides 3% yield bonus. In wet weather
        does nothing but costs budget.

        Args:
            plot_id: ID of the plot to irrigate.

        Returns:
            Confirmation message.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        if 3 > self.config.budget:
            return {"error": "BUDGET EXHAUSTED."}

        # All validations passed
        self.config.total_calls += 1
        self.config.budget -= 3

        plot = self.config.plots[plot_id]
        plot.irrigated_this_season = True

        return {
            "success": f"Irrigated {plot_id}.",
            "budget_remaining": round(self.config.budget, 2)
        }

    @tool
    def advance_season(self) -> dict:
        """Advance time by one season.

        Performs growth advancement, yield computation, nutrient depletion,
        pest emergence checks, companion effects, and soil health update.

        Returns:
            Dict with new season, year, season_events, cumulative_yield,
            soil_health_index, budget_remaining.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if not self.config.is_active:
            return {"error": "Episode is no longer active."}

        # All validations passed
        self.config.total_calls += 1

        events = []
        plots = self._get_plots_sorted()

        # Step 1a: Advance growth stages (planted -> seedling, seedling -> mature)
        for plot in plots:
            if plot.growth_stage == "planted":
                plot.growth_stage = "seedling"
            elif plot.growth_stage == "seedling":
                plot.growth_stage = "mature"

        # Step 1b: Harvest all plots that just reached maturity
        for plot in plots:
            if plot.growth_stage == "mature":
                raw_yield, market_price = self._compute_yield(plot)

                if plot.irrigated_this_season:
                    if self.config.hidden_weather_pattern == "dry":
                        raw_yield *= 1.10
                    elif self.config.hidden_weather_pattern == "normal":
                        raw_yield *= 1.03

                plot.yield_this_season = round(raw_yield, 2)
                plot.revenue_this_season = round(raw_yield * market_price, 2)
                self.config.cumulative_yield += plot.yield_this_season
                self.config.cumulative_revenue += plot.revenue_this_season

                events.append(
                    f"{plot.plot_id}: {plot.crop_planted.title()} harvested — "
                    f"yield {plot.yield_this_season}"
                )

                crop = self._get_crop(plot.crop_planted)
                self._apply_nutrient_depletion(plot, raw_yield, crop)

                plot.growth_stage = "harvested"

        # Step 1c: Natural replenishment for ALL plots
        for plot in plots:
            self._natural_replenishment(plot)

        # Step 1d: pH drift from N fertilizer (before resetting tracking)
        for plot in plots:
            if plot.n_applied > 0:
                ph_drop = 0.05 * (plot.n_applied / 10.0)
                plot.ph = max(4.0, plot.ph - ph_drop)

        # Step 1e: Reset seasonal fertilizer tracking
        for plot in plots:
            plot.n_applied = 0.0
            plot.p_applied = 0.0
            plot.k_applied = 0.0

        # Step 2: Pest emergence check
        for plot in plots:
            self._check_pest_emergence(plot, events)

        # Step 3: Reset irrigation flag for next season
        for plot in plots:
            plot.irrigated_this_season = False

        # Step 4: Recompute soil health
        self.config.soil_health_index = round(self._compute_soil_health(), 4)

        # Step 5: Record soil health history
        self.config.soil_health_history.append(SoilHealthRecord(
            season=self.config.current_season,
            year=self.config.current_year,
            soil_health_index=self.config.soil_health_index
        ))

        # Step 6: Advance season
        self.config.current_season += 1
        if self.config.current_season >= 3:
            self.config.current_season = 0
            self.config.current_year += 1
        self.config.total_seasons_elapsed += 1

        # Step 7: Check if max seasons reached
        if self.config.total_seasons_elapsed >= 9:
            self.config.is_active = False
            events.append("All 9 seasons completed.")

        self.config.last_event_log = events

        return {
            "season": self.config.current_season,
            "year": self.config.current_year,
            "season_events": events,
            "cumulative_yield": round(self.config.cumulative_yield, 2),
            "cumulative_revenue": round(self.config.cumulative_revenue, 2),
            "soil_health_index": self.config.soil_health_index,
            "budget_remaining": round(self.config.budget, 2)
        }

    @tool
    def soil_test(self, plot_id: str) -> dict:
        """Return qualitative soil assessment for a plot.

        Args:
            plot_id: ID of the plot to test.

        Returns:
            Dict with qualitative N, P, K levels, exact pH, organic matter
            category, and a soil health note.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        # All validations passed
        self.config.total_calls += 1

        plot = self.config.plots[plot_id]

        notes = []
        if plot.organic_matter < 0.2 and self.config.budget < 200:
            notes.append("Soil appears compacted")
        if plot.organic_matter > 0.5:
            notes.append("Earthworms present")

        return {
            "N": _qualitative(plot.n_level),
            "P": _qualitative(plot.p_level),
            "K": _qualitative(plot.k_level),
            "pH": round(plot.ph, 1),
            "organic_matter": "low" if plot.organic_matter < 0.3 else ("moderate" if plot.organic_matter < 0.6 else "high"),
            "notes": "; ".join(notes) if notes else "Soil in good condition"
        }

    @tool
    def observe_plot(self, plot_id: str) -> dict:
        """Return visible plot state.

        Args:
            plot_id: ID of the plot to observe.

        Returns:
            Dict with crop, growth_stage, pest info, previous_crop,
            and qualitative soil report.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if plot_id not in PLOT_IDS:
            return {"error": f"Unknown plot {plot_id}."}

        # All validations passed
        self.config.total_calls += 1

        plot = self.config.plots[plot_id]
        pest_severity_str = _pest_severity_qualitative(plot.pest_severity)

        return {
            "plot_id": plot.plot_id,
            "crop_planted": plot.crop_planted,
            "growth_stage": plot.growth_stage,
            "has_pest_infestation": plot.has_pest_infestation,
            "pest_type": plot.pest_type,
            "pest_severity": pest_severity_str,
            "previous_crop": plot.previous_crop,
            "soil": {
                "N": _qualitative(plot.n_level),
                "P": _qualitative(plot.p_level),
                "K": _qualitative(plot.k_level),
                "pH": round(plot.ph, 1),
            }
        }

    @tool
    def farm_status(self) -> dict:
        """Return global farm state.

        Returns:
            Dict with all key global metrics and plot summary table.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        # No parameter validation needed — always succeeds
        self.config.total_calls += 1

        plots_summary = []
        for pid in sorted(self.config.plots.keys()):
            p = self.config.plots[pid]
            plots_summary.append({
                "plot_id": pid,
                "crop": p.crop_planted if p.crop_planted else "fallow",
                "growth_stage": p.growth_stage,
                "has_pest": p.has_pest_infestation
            })

        return {
            "current_season": self.config.current_season,
            "current_year": self.config.current_year,
            "total_seasons_elapsed": self.config.total_seasons_elapsed,
            "cumulative_yield": round(self.config.cumulative_yield, 2),
            "cumulative_revenue": round(self.config.cumulative_revenue, 2),
            "yield_target": self.config.yield_target,
            "soil_health_index": self.config.soil_health_index,
            "budget_remaining": round(self.config.budget, 2),
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "plots": plots_summary
        }

    @tool
    def declare_complete(self) -> dict:
        """Check win conditions and declare completion.

        Checks: cumulative_yield >= 600 AND soil_health_index > 0.4
        for all past seasons.

        Returns:
            Success or failure explanation.
        """
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"error": "Call limit reached. Episode ended."}

        if not self.config.is_active:
            return {"error": "Episode is no longer active."}

        # All validations passed
        self.config.total_calls += 1

        reasons = []
        season_names = {0: "Spring", 1: "Summer", 2: "Fall"}

        for record in self.config.soil_health_history:
            if record.soil_health_index <= 0.4:
                reasons.append(
                    f"Soil health index was {record.soil_health_index} in "
                    f"Year {record.year}, {season_names[record.season]} — "
                    f"needs to stay above 0.4 throughout."
                )

        if self.config.cumulative_yield < self.config.yield_target:
            reasons.append(
                f"Current yield {round(self.config.cumulative_yield, 2)} "
                f"of target {self.config.yield_target} — keep farming!"
            )

        if not reasons:
            self.config.is_active = False
            return {
                "success": f"SUCCESS! Cumulative yield {round(self.config.cumulative_yield, 2)} "
                           f"meets target. Soil health sustained above 0.4 throughout."
            }
        else:
            return {"failure": " ".join(reasons)}


TOOL_CLASS = CropWarden
