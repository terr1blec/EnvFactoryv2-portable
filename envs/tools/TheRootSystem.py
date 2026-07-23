"""
Farm Root System Environment.

A simulation of a small mixed farm in the Midwest USA with four fields,
soil histories, seasonal cycles, pH-gated nutrients, pest lifecycles,
a seasonal operation-point budget, and a yield-based win condition.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class SoilHistory(BaseModel):
    """Record of a field's soil condition over seasons."""
    soil_type: str = Field(default="silt loam", description="Soil texture classification")
    ph_level: float = Field(default=7.0, ge=0.0, le=14.0, description="Soil pH on a 0–14 scale")
    organic_matter: float = Field(default=3.0, ge=0.0, description="Organic matter percentage")
    nutrient_n: int = Field(default=50, ge=0, description="Nitrogen level (ppm)")
    nutrient_p: int = Field(default=30, ge=0, description="Phosphorus level (ppm)")
    nutrient_k: int = Field(default=40, ge=0, description="Potassium level (ppm)")
    compaction: float = Field(default=1.2, ge=0.0, description="Bulk density (g/cm³)")
    moisture: float = Field(default=0.25, ge=0.0, le=1.0, description="Volumetric water content (0–1)")


class FieldInfo(BaseModel):
    """A single field on the farm."""
    field_id: int = Field(..., ge=0, description="Field identifier")
    name: str = Field(default="", description="Human-readable field name")
    acres: float = Field(default=10.0, ge=0.0, description="Field size in acres")
    soil: SoilHistory = Field(default_factory=SoilHistory, description="Current soil condition")
    crop_planted: Optional[str] = Field(default=None, description="Crop currently growing, if any")
    planting_date: Optional[str] = Field(default=None, description="Date the crop was planted")
    planting_day: int = Field(default=0, ge=0, description="Day of year when planted")
    last_tilled: Optional[str] = Field(default=None, description="Last tillage date")
    last_fertilized: Optional[str] = Field(default=None, description="Last fertilization date")
    last_irrigated: Optional[str] = Field(default=None, description="Last irrigation date")
    last_lime_applied: Optional[str] = Field(default=None, description="Last lime application date")
    previous_crop: Optional[str] = Field(default=None, description="Crop grown in the previous season")
    pest_egg_stage: float = Field(default=0.0, ge=0.0, le=100.0, description="Pest egg development (0–100)")
    pest_level: float = Field(default=0.0, ge=0.0, le=100.0, description="Pest infestation level (0–100)")
    gdd_accumulated: float = Field(default=0.0, ge=0.0, description="Growing degree days accumulated since planting")
    times_fertilized_this_season: int = Field(default=0, ge=0, description="Number of fertilizations this season")
    lime_applied_this_season: bool = Field(default=False, description="Whether lime was applied this season")


class SeasonalRecord(BaseModel):
    """Aggregated record for one season cycle."""
    season: str = Field(default="spring", description="Season name")
    year: int = Field(default=1, ge=1, description="Year number")
    total_spent: float = Field(default=0.0, ge=0.0, description="Budget spent this season ($)")
    operations_count: int = Field(default=0, ge=0, description="Operations performed this season")
    revenue_earned: float = Field(default=0.0, ge=0.0, description="Revenue from harvests this season ($)")


class TheRootSystemState(BaseModel):
    """Top-level state model for the farm simulation.

    Holds all mutable state for the environment.  Every default is set so
    that an empty dict ``{}`` produces a valid, seeded world.
    """
    # ── Time & season ──────────────────────────────────────────────
    year: int = Field(default=3, ge=1, description="Current year")
    season: str = Field(default="spring", description="Current season (spring/summer/fall/winter)")
    day: int = Field(default=1, ge=1, le=365, description="Current day of the year")
    current_time: str = Field(
        default="Year 3, Spring — Day 1",
        description="Human-readable current time string",
    )

    # ── Farm resources ─────────────────────────────────────────────
    budget: float = Field(default=50000.0, ge=0.0, description="Remaining operational budget ($)")
    operation_budget: int = Field(default=50, ge=0, description="Operation-point budget per season")
    operation_budget_spent: int = Field(default=0, ge=0, description="Operation points spent this season")
    total_operations: int = Field(default=0, ge=0, description="Total operations performed across all seasons")
    total_revenue: float = Field(default=0.0, ge=0.0, description="Total revenue earned across all seasons ($)")

    # ── Fields ─────────────────────────────────────────────────────
    fields: Dict[int, FieldInfo] = Field(
        default_factory=lambda: {
            0: FieldInfo(
                field_id=0,
                name="North Field",
                acres=12.0,
                soil=SoilHistory(
                    soil_type="silt loam", ph_level=6.8, organic_matter=3.5,
                    nutrient_n=55, nutrient_p=32, nutrient_k=42,
                    compaction=1.15, moisture=0.28,
                ),
                previous_crop="corn",
            ),
            1: FieldInfo(
                field_id=1,
                name="East Field",
                acres=8.5,
                soil=SoilHistory(
                    soil_type="clay loam", ph_level=7.2, organic_matter=2.8,
                    nutrient_n=40, nutrient_p=28, nutrient_k=35,
                    compaction=1.30, moisture=0.32,
                ),
                previous_crop="soybeans",
            ),
            2: FieldInfo(
                field_id=2,
                name="South Pasture",
                acres=15.0,
                soil=SoilHistory(
                    soil_type="sandy loam", ph_level=6.5, organic_matter=2.0,
                    nutrient_n=30, nutrient_p=20, nutrient_k=25,
                    compaction=1.10, moisture=0.18,
                ),
                previous_crop="hay",
            ),
            3: FieldInfo(
                field_id=3,
                name="West Bottom",
                acres=10.0,
                soil=SoilHistory(
                    soil_type="silty clay", ph_level=7.5, organic_matter=4.2,
                    nutrient_n=70, nutrient_p=40, nutrient_k=50,
                    compaction=1.40, moisture=0.35,
                ),
                previous_crop="corn",
            ),
        },
        description="Farm fields keyed by field_id",
    )

    # ── Season history ─────────────────────────────────────────────
    season_history: List[SeasonalRecord] = Field(
        default_factory=lambda: [
            SeasonalRecord(season="spring", year=1, total_spent=12000.0, operations_count=45, revenue_earned=18000.0),
            SeasonalRecord(season="summer", year=1, total_spent=15000.0, operations_count=52, revenue_earned=22000.0),
            SeasonalRecord(season="fall", year=1, total_spent=8000.0, operations_count=30, revenue_earned=14000.0),
            SeasonalRecord(season="winter", year=1, total_spent=3000.0, operations_count=12, revenue_earned=0.0),
            SeasonalRecord(season="spring", year=2, total_spent=14000.0, operations_count=48, revenue_earned=20000.0),
            SeasonalRecord(season="summer", year=2, total_spent=16000.0, operations_count=55, revenue_earned=25000.0),
            SeasonalRecord(season="fall", year=2, total_spent=9000.0, operations_count=33, revenue_earned=16000.0),
            SeasonalRecord(season="winter", year=2, total_spent=3500.0, operations_count=14, revenue_earned=0.0),
        ],
        description="Historical records for past seasons",
    )

    # ── Weather ────────────────────────────────────────────────────
    weather: str = Field(default="normal", description="Current weather condition")
    temperature: float = Field(default=12.0, description="Current temperature (°C)")
    precipitation: float = Field(default=0.0, ge=0.0, description="Today's precipitation (mm)")

    # ── Reference data ─────────────────────────────────────────────
    crop_prices: Dict[str, float] = Field(
        default={
            "corn": 4.50, "soybeans": 10.00, "wheat": 6.00,
            "oats": 3.50, "alfalfa": 0.15, "hay": 0.10,
        },
        exclude=True,
        description="Market price per unit for each crop ($)",
    )
    operation_costs: Dict[str, float] = Field(
        default={
            "till": 25.0, "plant": 15.0, "fertilize": 40.0,
            "irrigate": 20.0, "harvest": 30.0, "spray": 35.0,
            "lime": 20.0, "scout": 10.0, "soil_test": 15.0,
            "apply_pesticide": 45.0,
        },
        exclude=True,
        description="Cost per acre for each operation type ($)",
    )
    operation_points: Dict[str, int] = Field(
        default={
            "till": 10, "plant": 10, "fertilize": 10,
            "irrigate": 8, "harvest": 10, "spray": 8,
            "lime": 10, "scout": 4, "soil_test": 4,
            "apply_pesticide": 10,
        },
        exclude=True,
        description="Operation-point cost for each operation type",
    )
    base_temps: Dict[str, float] = Field(
        default={
            "corn": 10.0, "soybeans": 10.0, "wheat": 5.0,
            "oats": 5.0, "alfalfa": 5.0, "hay": 5.0,
        },
        exclude=True,
        description="Base temperature (°C) for GDD calculation per crop",
    )
    crop_gdd_requirements: Dict[str, float] = Field(
        default={
            "corn": 150.0, "soybeans": 130.0, "wheat": 110.0,
            "oats": 100.0, "alfalfa": 90.0, "hay": 80.0,
        },
        exclude=True,
        description="Growing-degree-day requirement to reach maturity per crop",
    )
    base_yields: Dict[str, float] = Field(
        default={
            "corn": 180.0, "soybeans": 50.0, "wheat": 70.0,
            "oats": 60.0, "alfalfa": 4000.0, "hay": 3500.0,
        },
        exclude=True,
        description="Base yield (bushels or lb per acre) per crop",
    )


DATABASE_SCHEMA = [
    SoilHistory,
    FieldInfo,
    SeasonalRecord,
    TheRootSystemState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class TheRootSystem:
    """Farm Root System environment — all state lives in ``self.config``."""

    def __init__(self, config: dict):
        self.config = TheRootSystemState(**config)
        # Ensure all 10 operations are always available, even if the seeded
        # config dict overrides operation_costs / operation_points with only
        # the original 6 entries (till, plant, fertilize, irrigate, harvest, spray).
        _all_op_costs = {
            "till": 25.0, "plant": 15.0, "fertilize": 40.0,
            "irrigate": 20.0, "harvest": 30.0, "spray": 35.0,
            "lime": 20.0, "scout": 10.0, "soil_test": 15.0,
            "apply_pesticide": 45.0,
        }
        for op, cost in _all_op_costs.items():
            if op not in self.config.operation_costs:
                self.config.operation_costs[op] = cost

        _all_op_pts = {
            "till": 10, "plant": 10, "fertilize": 10,
            "irrigate": 8, "harvest": 10, "spray": 8,
            "lime": 10, "scout": 4, "soil_test": 4,
            "apply_pesticide": 10,
        }
        for op, pts in _all_op_pts.items():
            if op not in self.config.operation_points:
                self.config.operation_points[op] = pts

    # ── Private helpers ────────────────────────────────────────────

    def _deduct_budget(self, amount: float) -> None:
        """Deduct *amount* from the farm budget and increment the operation counter."""
        self.config.budget -= amount
        self.config.total_operations += 1

    def _deduct_operation_points(self, op_type: str) -> bool:
        """Check and deduct operation points. Returns True if successful."""
        cost = self.config.operation_points.get(op_type, 10)
        if self.config.operation_budget_spent + cost > self.config.operation_budget:
            return False
        self.config.operation_budget_spent += cost
        return True

    def _validate_field(self, field_id: int) -> Optional[FieldInfo]:
        """Return the field or None if it does not exist."""
        return self.config.fields.get(field_id)

    def _compute_ph_factor(self, ph: float) -> float:
        """Return the nutrient-availability factor based on pH.

        Optimal range 6.0–7.0 gives full availability.
        Below 5.5 or above 7.5 only 50% is available.
        Between 5.5–6.0 and 7.0–7.5 it tapers linearly.
        """
        if 6.0 <= ph <= 7.0:
            return 1.0
        if ph < 5.5 or ph > 7.5:
            return 0.5
        if ph < 6.0:
            # 5.5 -> 0.5, 6.0 -> 1.0
            return 0.5 + (ph - 5.5) * (0.5 / 0.5)  # = 0.5 + (ph-5.5)*1.0
        # 7.0 -> 1.0, 7.5 -> 0.5
        return 1.0 - (ph - 7.0) * (0.5 / 0.5)  # = 1.0 - (ph-7.0)*1.0

    def _compute_yield(self, field: FieldInfo, crop: str) -> float:
        """Compute yield per acre based on soil conditions, GDD, pests, and rotation."""
        base_yield = self.config.base_yields.get(crop, 100.0)
        required_gdd = self.config.crop_gdd_requirements.get(crop, 100.0)

        # Nutrient factor: geometric mean of N, P, K normalized to 100 ppm
        n_ratio = min(1.0, field.soil.nutrient_n / 100.0)
        p_ratio = min(1.0, field.soil.nutrient_p / 50.0)
        k_ratio = min(1.0, field.soil.nutrient_k / 50.0)
        nutrient_factor = (n_ratio * p_ratio * k_ratio) ** (1.0 / 3.0)

        # pH factor
        ph_factor = self._compute_ph_factor(field.soil.ph_level)

        # Moisture factor
        m = field.soil.moisture
        if 0.20 <= m <= 0.35:
            moisture_factor = 1.0
        elif m < 0.20:
            moisture_factor = max(0.3, m / 0.20)
        else:
            moisture_factor = max(0.3, 1.0 - (m - 0.35) / 0.25)

        # GDD factor
        gdd_factor = min(1.0, field.gdd_accumulated / required_gdd)

        # Pest factor
        pest_factor = max(0.0, 1.0 - field.pest_level / 100.0)

        # Rotation bonus: 15% boost if different from previous crop
        rotation_bonus = 1.15 if field.previous_crop != crop else 1.0

        return base_yield * nutrient_factor * ph_factor * moisture_factor * gdd_factor * pest_factor * rotation_bonus

    def _advance_pests(self, field: FieldInfo, days: int) -> None:
        """Advance pest egg development and infestation based on temperature and monoculture."""
        temp = self.config.temperature
        for _ in range(days):
            # Development rate depends on temperature (15–30°C optimal)
            if temp >= 15 and temp <= 30:
                dev_rate = 2.0
            elif temp >= 10 and temp < 15:
                dev_rate = 1.0
            elif temp > 30 and temp <= 35:
                dev_rate = 1.5
            else:
                dev_rate = 0.5

            # Monoculture accelerates pest development
            if field.previous_crop == field.crop_planted and field.crop_planted is not None:
                dev_rate *= 1.5

            field.pest_egg_stage = min(100.0, field.pest_egg_stage + dev_rate)

            # When egg stage hits 100, eggs hatch into active pests
            if field.pest_egg_stage >= 100:
                field.pest_level = min(100.0, field.pest_level + 5.0)
                field.pest_egg_stage = 0.0

    def _accumulate_gdd(self, field: FieldInfo, days: int) -> None:
        """Accumulate growing degree days for a planted field."""
        if field.crop_planted is None:
            return
        base_temp = self.config.base_temps.get(field.crop_planted, 10.0)
        for _ in range(days):
            gdd_day = max(0.0, self.config.temperature - base_temp)
            field.gdd_accumulated += gdd_day

    # ── Tools ──────────────────────────────────────────────────────

    @tool
    def get_farm_status(self) -> dict:
        """Return a snapshot of the current farm status.

        Returns:
            Dictionary with year, season, day, weather, temperature,
            precipitation, budget, operation_budget (remaining points),
            total_operations, total_revenue, field names and planted crops,
            and the number of past seasons on record.
        """
        fields_summary = {}
        for fid in sorted(self.config.fields):
            f = self.config.fields[fid]
            fields_summary[f.name] = {
                "acres": f.acres,
                "crop": f.crop_planted,
                "soil_type": f.soil.soil_type,
                "ph": f.soil.ph_level,
                "pest_level": round(f.pest_level, 1),
            }

        remaining_points = self.config.operation_budget - self.config.operation_budget_spent

        return {
            "year": self.config.year,
            "season": self.config.season,
            "day": self.config.day,
            "weather": self.config.weather,
            "temperature": self.config.temperature,
            "precipitation": self.config.precipitation,
            "budget": round(self.config.budget, 2),
            "operation_points_remaining": remaining_points,
            "total_operations": self.config.total_operations,
            "total_revenue": round(self.config.total_revenue, 2),
            "fields": fields_summary,
            "seasons_completed": len(self.config.season_history),
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance the simulation clock by *days*.

        Args:
            days: Number of days to advance (default 1).

        Returns:
            Dictionary with the new time/season/year and a message.
        """
        for _ in range(days):
            self.config.day += 1
            if self.config.day > 364:
                self.config.day = 1
                self.config.year += 1

            season_length = 91
            old_season = self.config.season

            if self.config.day <= season_length:
                self.config.season = "spring"
            elif self.config.day <= season_length * 2:
                self.config.season = "summer"
            elif self.config.day <= season_length * 3:
                self.config.season = "fall"
            else:
                self.config.season = "winter"

            # Detect season boundary crossing — reset operation budget
            if self.config.season != old_season:
                self.config.operation_budget_spent = 0
                # Reset per-field seasonal counters
                for field in self.config.fields.values():
                    field.times_fertilized_this_season = 0
                    field.lime_applied_this_season = False

            # Set weather and temperature by season
            if self.config.season == "spring":
                self.config.temperature = 12.0 + (self.config.day % 30) * 0.3
                self.config.weather = "normal"
            elif self.config.season == "summer":
                self.config.temperature = 24.0 + (self.config.day % 30) * 0.2
                self.config.weather = "warm"
            elif self.config.season == "fall":
                self.config.temperature = 10.0 + (self.config.day % 30) * 0.2
                self.config.weather = "cool"
            else:
                self.config.temperature = -2.0 + (self.config.day % 30) * 0.1
                self.config.weather = "cold"

            # Precipitation varies by season
            if self.config.season == "spring":
                self.config.precipitation = 3.0 + (self.config.day % 7) * 0.5
            elif self.config.season == "summer":
                self.config.precipitation = 2.0 + (self.config.day % 10) * 0.3
            elif self.config.season == "fall":
                self.config.precipitation = 2.5 + (self.config.day % 8) * 0.4
            else:
                self.config.precipitation = 1.0 + (self.config.day % 12) * 0.2

            # Advance pests and GDD for all fields
            for field in self.config.fields.values():
                self._advance_pests(field, 1)
                self._accumulate_gdd(field, 1)

        self.config.current_time = (
            f"Year {self.config.year}, {self.config.season.capitalize()} — Day {self.config.day}"
        )

        remaining_points = self.config.operation_budget - self.config.operation_budget_spent

        return {
            "current_time": self.config.current_time,
            "season": self.config.season,
            "year": self.config.year,
            "day": self.config.day,
            "weather": self.config.weather,
            "temperature": round(self.config.temperature, 1),
            "precipitation": round(self.config.precipitation, 1),
            "operation_points_remaining": remaining_points,
        }

    @tool
    def perform_operation(self, field_id: int, operation: str, acres: Optional[float] = None,
                          crop_type: Optional[str] = None) -> dict:
        """Perform a farming operation on a field, deducting monetary cost and operation points.

        Supported operations:
          - till: Prepare soil for planting; also resets pest egg stage by 20%.
          - plant: Sow a crop (use crop_type to specify; defaults to 'corn').
          - fertilize: Add nutrients (N+10, P+5, K+5) with pH gating. Diminishing
            returns on second+ application per season (50% effectiveness each time).
          - irrigate: Raise soil moisture.
          - harvest: Collect the crop, compute yield, generate revenue, and clear
            the field. The previous_crop is set before clearing.
          - spray: Suppress pests (reduces pest_level by 30%).
          - lime: Raise pH toward 7.0 (once per field per season).
          - scout: Check pest levels and crop development.
          - soil_test: Get detailed soil chemistry.
          - apply_pesticide: Strong pest reduction (reduces pest_level by 60%).

        Args:
            field_id: ID of the target field (0–3).
            operation: Type of operation (see list above).
            acres: Number of acres to operate on (defaults to field's full acreage).
            crop_type: Crop to plant (only used for 'plant' operation).

        Returns:
            Dictionary with the operation result, cost incurred, and remaining resources.
        """
        field = self._validate_field(field_id)
        if field is None:
            return {"error": f"Field {field_id} does not exist."}

        if operation not in self.config.operation_costs:
            return {"error": f"Unknown operation '{operation}'."}

        # Deduct operation points first
        if not self._deduct_operation_points(operation):
            pts_cost = self.config.operation_points.get(operation, 10)
            remaining = self.config.operation_budget - self.config.operation_budget_spent
            return {
                "error": (
                    f"Insufficient operation points. {operation} costs {pts_cost} points, "
                    f"only {remaining} remaining this season."
                ),
            }

        acres_used = acres if acres is not None else field.acres
        if acres_used <= 0:
            return {"error": "Acres must be positive."}

        cost_per_acre = self.config.operation_costs[operation]
        total_cost = cost_per_acre * acres_used

        if total_cost > self.config.budget:
            # Refund operation points since monetary budget failed
            pts_cost = self.config.operation_points.get(operation, 10)
            self.config.operation_budget_spent -= pts_cost
            return {
                "error": f"Insufficient budget. Need ${total_cost:.2f}, have ${self.config.budget:.2f}.",
            }

        self._deduct_budget(total_cost)

        result = {"field_id": field_id, "operation": operation, "acres": acres_used}

        # --- Execute operation-specific logic ---

        if operation == "till":
            field.last_tilled = self.config.current_time
            field.soil.compaction = max(0.8, field.soil.compaction - 0.1)
            # Tillage disrupts pest egg stage
            field.pest_egg_stage = max(0.0, field.pest_egg_stage - 20.0)
            result["message"] = f"Field tilled. Compaction reduced, pest eggs disrupted."

        elif operation == "plant":
            crop = crop_type if crop_type is not None else "corn"
            if crop not in self.config.crop_prices:
                pts_cost = self.config.operation_points.get(operation, 10)
                self.config.operation_budget_spent -= pts_cost
                self.config.budget += total_cost
                self.config.total_operations -= 1
                return {"error": f"Unknown crop '{crop}'. Choose from: {list(self.config.crop_prices.keys())}."}
            if field.crop_planted is not None:
                pts_cost = self.config.operation_points.get(operation, 10)
                self.config.operation_budget_spent -= pts_cost
                self.config.budget += total_cost
                self.config.total_operations -= 1
                return {"error": f"Field already has '{field.crop_planted}' planted. Harvest first."}
            field.crop_planted = crop
            field.planting_date = self.config.current_time
            field.planting_day = self.config.day
            field.gdd_accumulated = 0.0
            result["crop_planted"] = crop
            result["message"] = f"{crop} planted."

        elif operation == "fertilize":
            # pH-gated nutrient availability
            ph = field.soil.ph_level
            if ph < 5.5 or ph > 7.5:
                efficiency = 0.5
            elif ph < 6.0:
                efficiency = 0.5 + (ph - 5.5) * 1.0
            elif ph > 7.0:
                efficiency = 1.0 - (ph - 7.0) * 1.0
            else:
                efficiency = 1.0

            # Diminishing returns: each subsequent fertilization per season is half as effective
            dim_factor = 1.0 / (2 ** field.times_fertilized_this_season)
            effective_efficiency = efficiency * dim_factor

            n_boost = int(round(10 * effective_efficiency))
            p_boost = int(round(5 * effective_efficiency))
            k_boost = int(round(5 * effective_efficiency))

            field.soil.nutrient_n += n_boost
            field.soil.nutrient_p += p_boost
            field.soil.nutrient_k += k_boost
            field.last_fertilized = self.config.current_time
            field.times_fertilized_this_season += 1

            result.update({
                "ph_efficiency": round(efficiency, 2),
                "diminishing_factor": round(dim_factor, 2),
                "n_added": n_boost,
                "p_added": p_boost,
                "k_added": k_boost,
                "message": (
                    f"Fertilized at {round(efficiency * 100)}% pH efficiency, "
                    f"{round(dim_factor * 100)}% diminishing factor. "
                    f"N+{n_boost}, P+{p_boost}, K+{k_boost}."
                ),
            })

        elif operation == "irrigate":
            field.last_irrigated = self.config.current_time
            old_moisture = field.soil.moisture
            field.soil.moisture = min(0.40, field.soil.moisture + 0.10)
            result["moisture_before"] = round(old_moisture, 3)
            result["moisture_after"] = round(field.soil.moisture, 3)
            result["message"] = "Field irrigated."

        elif operation == "harvest":
            if field.crop_planted is None:
                pts_cost = self.config.operation_points.get(operation, 10)
                self.config.operation_budget_spent -= pts_cost
                self.config.budget += total_cost
                self.config.total_operations -= 1
                return {"error": "No crop to harvest. Plant something first."}

            crop = field.crop_planted
            yield_per_acre = self._compute_yield(field, crop)
            total_yield = yield_per_acre * acres_used
            price_per_unit = self.config.crop_prices.get(crop, 0.0)
            revenue = total_yield * price_per_unit

            self.config.budget += revenue
            self.config.total_revenue += revenue

            # Record previous crop before clearing
            field.previous_crop = crop
            old_crop = crop

            field.crop_planted = None
            field.planting_date = None
            field.planting_day = 0
            field.gdd_accumulated = 0.0
            # Reset pest egg stage after harvest (field is cleared)
            field.pest_egg_stage = max(0.0, field.pest_egg_stage - 30.0)

            result.update({
                "crop_harvested": old_crop,
                "yield_per_acre": round(yield_per_acre, 2),
                "total_yield": round(total_yield, 2),
                "price_per_unit": price_per_unit,
                "revenue": round(revenue, 2),
                "remaining_budget": round(self.config.budget, 2),
                "message": f"Harvested {old_crop}: ${revenue:.2f} revenue.",
            })

        elif operation == "spray":
            # Suppress pests by 30%
            old_pest = field.pest_level
            field.pest_level = max(0.0, field.pest_level * 0.7)
            result["pest_level_before"] = round(old_pest, 1)
            result["pest_level_after"] = round(field.pest_level, 1)
            result["message"] = f"Spray applied. Pest level reduced from {round(old_pest,1)}% to {round(field.pest_level,1)}%."

        elif operation == "lime":
            if field.lime_applied_this_season:
                pts_cost = self.config.operation_points.get(operation, 10)
                self.config.operation_budget_spent -= pts_cost
                self.config.budget += total_cost
                self.config.total_operations -= 1
                return {"error": "Lime can only be applied once per field per season."}
            if field.soil.ph_level >= 7.0:
                result["message"] = f"pH is already {field.soil.ph_level}. No lime needed."
            else:
                old_ph = field.soil.ph_level
                # Raise pH by 0.3 toward 7.0
                new_ph = min(7.0, field.soil.ph_level + 0.3)
                field.soil.ph_level = new_ph
                field.last_lime_applied = self.config.current_time
                field.lime_applied_this_season = True
                result["ph_before"] = round(old_ph, 2)
                result["ph_after"] = round(new_ph, 2)
                result["message"] = f"Lime applied. pH raised from {round(old_ph,2)} to {round(new_ph,2)}."

        elif operation == "scout":
            result.update({
                "crop": field.crop_planted,
                "pest_level": round(field.pest_level, 1),
                "pest_egg_stage": round(field.pest_egg_stage, 1),
                "gdd_accumulated": round(field.gdd_accumulated, 1),
                "moisture": round(field.soil.moisture, 3),
                "ph": field.soil.ph_level,
                "message": "Scouting complete.",
            })

        elif operation == "soil_test":
            result.update({
                "ph": field.soil.ph_level,
                "organic_matter": field.soil.organic_matter,
                "nitrogen": field.soil.nutrient_n,
                "phosphorus": field.soil.nutrient_p,
                "potassium": field.soil.nutrient_k,
                "compaction": field.soil.compaction,
                "moisture": round(field.soil.moisture, 3),
                "message": "Soil test complete.",
            })

        elif operation == "apply_pesticide":
            old_level = field.pest_level
            old_eggs = field.pest_egg_stage
            field.pest_level = max(0.0, field.pest_level * 0.4)
            field.pest_egg_stage = max(0.0, field.pest_egg_stage * 0.3)
            result["pest_level_before"] = round(old_level, 1)
            result["pest_level_after"] = round(field.pest_level, 1)
            result["pest_eggs_before"] = round(old_eggs, 1)
            result["pest_eggs_after"] = round(field.pest_egg_stage, 1)
            result["message"] = (
                f"Pesticide applied. Pest level from {round(old_level,1)}% to "
                f"{round(field.pest_level,1)}%, eggs from {round(old_eggs,1)} to "
                f"{round(field.pest_egg_stage,1)}."
            )

        # Always include cost and remaining resources
        result.update({
            "cost": round(total_cost, 2),
            "remaining_budget": round(self.config.budget, 2),
            "operation_points_remaining": self.config.operation_budget - self.config.operation_budget_spent,
            "total_operations": self.config.total_operations,
        })

        return result

    @tool
    def get_field_details(self, field_id: int) -> dict:
        """Get detailed soil and crop info for a specific field.

        Args:
            field_id: ID of the field (0–3).

        Returns:
            Dictionary with field properties and soil measurements.
        """
        field = self._validate_field(field_id)
        if field is None:
            return {"error": f"Field {field_id} does not exist."}

        return {
            "field_id": field.field_id,
            "name": field.name,
            "acres": field.acres,
            "crop_planted": field.crop_planted,
            "planting_date": field.planting_date,
            "last_tilled": field.last_tilled,
            "last_fertilized": field.last_fertilized,
            "last_irrigated": field.last_irrigated,
            "last_lime_applied": field.last_lime_applied,
            "previous_crop": field.previous_crop,
            "pest_level": round(field.pest_level, 1),
            "pest_egg_stage": round(field.pest_egg_stage, 1),
            "gdd_accumulated": round(field.gdd_accumulated, 1),
            "times_fertilized_this_season": field.times_fertilized_this_season,
            "soil": {
                "type": field.soil.soil_type,
                "ph": field.soil.ph_level,
                "organic_matter": field.soil.organic_matter,
                "nitrogen": field.soil.nutrient_n,
                "phosphorus": field.soil.nutrient_p,
                "potassium": field.soil.nutrient_k,
                "compaction": field.soil.compaction,
                "moisture": round(field.soil.moisture, 3),
            },
        }


TOOL_CLASS = TheRootSystem
