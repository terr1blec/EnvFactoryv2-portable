from pydantic import BaseModel, Field, model_validator
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, date
from enum import Enum

from src.utils.decorator import tool

# ──────────────────────────────────────────────────────────
# Database Schema
# ──────────────────────────────────────────────────────────

class Farm(BaseModel):
    """A farm entity."""
    farm_id: str = Field(default="", description="Unique identifier, prefix farm_")
    name: str = Field(default="", min_length=1, max_length=200, description="Farm name (1-200 chars)")
    address: str = Field(default="", description="Physical address")
    timezone: str = Field(default="UTC", description="IANA timezone identifier")
    production_method: str = Field(default="CONVENTIONAL", pattern=r"^(CONVENTIONAL|ORGANIC|TRANSITIONAL)$", description="CONVENTIONAL, ORGANIC, or TRANSITIONAL")
    total_acres: float = Field(default=0.0, ge=0.0, description="Total managed acreage")
    organic_certification_body: Optional[str] = Field(default=None, description="Certifying agency if organic (nullable)")
    organic_transition_date: Optional[str] = Field(default=None, description="ISO date transition started (nullable)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 last update timestamp")


class FarmField(BaseModel):
    """A field on a farm."""
    field_id: str = Field(default="", description="Unique identifier, prefix field_")
    farm_id: str = Field(default="", description="Owning farm ID")
    name: str = Field(default="", min_length=1, max_length=200, description="Field name (1-200 chars)")
    acres: float = Field(default=1.0, ge=0.1, le=10000.0, description="Field size (0.1-10000.0)")
    soil_type: str = Field(default="LOAM", pattern=r"^(SANDY_LOAM|SILT_LOAM|CLAY_LOAM|LOAM|SAND|CLAY|PEAT)$", description="SANDY_LOAM, SILT_LOAM, CLAY_LOAM, LOAM, SAND, CLAY, or PEAT")
    soil_ph: Optional[float] = Field(default=None, description="Last measured pH (nullable)")
    soil_organic_matter_pct: Optional[float] = Field(default=None, description="Last measured organic matter % (nullable)")
    slope: str = Field(default="FLAT", pattern=r"^(FLAT|GENTLE|MODERATE|STEEP)$", description="FLAT, GENTLE, MODERATE, or STEEP")
    irrigation_type: Optional[str] = Field(default=None, pattern=r"^(DRYLAND|PIVOT|DRIP|FLOOD|MICRO_SPRINKLER)?$", description="DRYLAND, PIVOT, DRIP, FLOOD, or MICRO_SPRINKLER (nullable)")
    has_buffer_zone: bool = Field(default=False, description="Whether organic buffer exists from adjacent non-organic land")
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|FALLOW|RETIRED)$", description="ACTIVE, FALLOW, or RETIRED")
    last_crop: Optional[str] = Field(default=None, description="Crop code from last season's planting (nullable)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Crop(BaseModel):
    """A crop type."""
    crop_code: str = Field(default="", description="Unique identifier (e.g., CORN)")
    name: str = Field(default="", description="Common name")
    scientific_name: Optional[str] = Field(default=None, description="Botanical name (nullable)")
    crop_family: str = Field(default="OTHER", pattern=r"^(GRASS|LEGUME|BRASSICA|SOLANACEAE|CUCURBIT|COMPOSITAE|CHENOPOD|OTHER)$", description="GRASS, LEGUME, BRASSICA, SOLANACEAE, CUCURBIT, COMPOSITAE, CHENOPOD, or OTHER")
    typical_maturity_days: int = Field(default=90, ge=30, le=365, description="Days from planting to harvest (30-365)")
    nitrogen_need: str = Field(default="MEDIUM", pattern=r"^(LOW|MEDIUM|HIGH)$", description="LOW, MEDIUM, or HIGH")
    is_cover_crop: bool = Field(default=False, description="Whether used as cover/green manure")
    is_perennial: bool = Field(default=False, description="Whether this crop is perennial (e.g., alfalfa, tree fruit)")
    active: bool = Field(default=True, description="Whether available for planting")


class CropVariety(BaseModel):
    """A specific variety of a crop."""
    variety_id: str = Field(default="", description="Unique identifier, prefix var_")
    crop_code: str = Field(default="", description="Parent crop code")
    name: str = Field(default="", description="Variety name (e.g., Pioneer P1197Y)")
    brand: Optional[str] = Field(default=None, description="Seed company (nullable)")
    relative_maturity_days: int = Field(default=90, ge=0, description="CRM days")
    traits: List[str] = Field(default=[], description="Traits: RR, BT, HT, LL, CONV, ORGANIC")
    active: bool = Field(default=True, description="Available for use")


class Season(BaseModel):
    """A growing season."""
    season_id: str = Field(default="", description="Unique identifier, prefix seas_")
    farm_id: str = Field(default="", description="Owning farm ID")
    name: str = Field(default="", description="e.g., 2025 Spring")
    start_date: str = Field(default="2025-01-01", description="ISO date season begins")
    end_date: str = Field(default="2025-11-30", description="ISO date season ends")
    status: str = Field(default="PLANNING", pattern=r"^(PLANNING|ACTIVE|COMPLETE|ARCHIVED)$", description="PLANNING, ACTIVE, COMPLETE, or ARCHIVED")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class CropSeason(BaseModel):
    """A crop planted in a field for a specific season."""
    crop_season_id: str = Field(default="", description="Unique identifier, prefix cs_")
    season_id: str = Field(default="", description="Parent season ID")
    field_id: str = Field(default="", description="Field planted")
    crop_code: str = Field(default="", description="Crop planted")
    variety_id: Optional[str] = Field(default=None, description="Specific variety (nullable)")
    planting_date: Optional[str] = Field(default=None, description="ISO date of planting (nullable)")
    bbch_stage: Optional[int] = Field(default=None, ge=0, le=99, description="Current BBCH growth stage 0-99 (nullable)")
    bbch_updated_at: Optional[str] = Field(default=None, description="When stage was last assessed (nullable)")
    expected_harvest_date: Optional[str] = Field(default=None, description="Projected harvest window (nullable)")
    actual_harvest_date: Optional[str] = Field(default=None, description="When harvested (nullable)")
    planting_density: Optional[float] = Field(default=None, ge=0, description="Seeds/plants per acre (nullable)")
    row_spacing_inches: Optional[float] = Field(default=None, ge=0, description="Row spacing (nullable)")
    status: str = Field(default="PLANNED", pattern=r"^(PLANNED|PLANTED|GROWING|HARVESTED|FAILED|ABANDONED)$", description="PLANNED, PLANTED, GROWING, HARVESTED, FAILED, or ABANDONED")
    notes: Optional[str] = Field(default=None, max_length=2000, description="Max 2000 chars (nullable)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Activity(BaseModel):
    """A field operation activity."""
    activity_id: str = Field(default="", description="Unique identifier, prefix act_")
    crop_season_id: str = Field(default="", description="Related CropSeason ID")
    type: str = Field(default="", pattern=r"^(LAND_PREPARATION|PLANTING|SPRAYING|FERTILIZING|IRRIGATION|SCOUTING|HARVESTING|CULTIVATION|MAINTENANCE)$", description="LAND_PREPARATION, PLANTING, SPRAYING, FERTILIZING, IRRIGATION, SCOUTING, HARVESTING, CULTIVATION, or MAINTENANCE")
    status: str = Field(default="PLANNED", pattern=r"^(PLANNED|IN_PROGRESS|COMPLETED|CANCELLED)$", description="PLANNED, IN_PROGRESS, COMPLETED, or CANCELLED")
    assigned_worker_id: Optional[str] = Field(default=None, description="Worker ID (nullable)")
    equipment_id: Optional[str] = Field(default=None, description="Equipment ID (nullable)")
    start_datetime: Optional[str] = Field(default=None, description="ISO 8601 when work began (nullable)")
    end_datetime: Optional[str] = Field(default=None, description="ISO 8601 when work finished (nullable)")
    acres_covered: Optional[float] = Field(default=None, ge=0, description="Area treated (nullable)")
    notes: Optional[str] = Field(default=None, max_length=2000, description="Max 2000 chars (nullable)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 last update timestamp")


class ActivityProduct(BaseModel):
    """A product used in an activity."""
    activity_product_id: str = Field(default="", description="Unique identifier, prefix ap_")
    activity_id: str = Field(default="", description="Parent activity ID")
    product_id: str = Field(default="", description="Applied product ID")
    rate_per_acre: float = Field(default=0.0, ge=0, description="Application rate")
    rate_unit: str = Field(default="GALLONS", pattern=r"^(GALLONS|POUNDS|LITERS|KILOGRAMS|OUNCES|SEEDS)$", description="GALLONS, POUNDS, LITERS, KILOGRAMS, OUNCES, or SEEDS")
    total_amount: float = Field(default=0.0, ge=0, description="Total product used")
    tank_mix_ratio: Optional[float] = Field(default=None, ge=0, description="Proportion if tank mixed (nullable)")


class Product(BaseModel):
    """A product (seed, fertilizer, pesticide, etc.)."""
    product_id: str = Field(default="", description="Unique identifier, prefix prod_")
    name: str = Field(default="", description="Product name")
    category: str = Field(default="", pattern=r"^(SEED|FERTILIZER|PESTICIDE|HERBICIDE|FUNGICIDE|INSECTICIDE|ADJUVANT|BIOLOGICAL)$", description="SEED, FERTILIZER, PESTICIDE, HERBICIDE, FUNGICIDE, INSECTICIDE, ADJUVANT, or BIOLOGICAL")
    manufacturer: str = Field(default="", description="Manufacturer name")
    epa_registration_number: Optional[str] = Field(default=None, description="EPA Reg No. for pesticides (nullable)")
    active_ingredient: Optional[str] = Field(default=None, description="Chemical name (nullable)")
    signal_word: Optional[str] = Field(default=None, pattern=r"^(CAUTION|WARNING|DANGER)?$", description="CAUTION, WARNING, or DANGER (nullable)")
    restricted_use: bool = Field(default=False, description="Whether RUP")
    reentry_interval_hours: Optional[int] = Field(default=None, ge=0, description="REI in hours (nullable)")
    pre_harvest_interval_days: Optional[int] = Field(default=None, ge=0, description="PHI in days (nullable)")
    phi_by_crop: Optional[Dict[str, int]] = Field(default=None, description="Crop-specific PHI overrides (nullable)")
    npk_ratio: Optional[str] = Field(default=None, description="e.g., 10-20-10 for fertilizers (nullable)")
    max_rate_per_acre: Optional[float] = Field(default=None, ge=0, description="Maximum allowed application rate (nullable)")
    unit: str = Field(default="GALLONS", pattern=r"^(GALLONS|POUNDS|LITERS|KILOGRAMS|BAGS|SEEDS)$", description="GALLONS, POUNDS, LITERS, KILOGRAMS, BAGS, or SEEDS")
    active: bool = Field(default=True, description="Available for use")
    is_synthetic: bool = Field(default=False, description="Whether this is a synthetic chemical product")


class Equipment(BaseModel):
    """Farm equipment."""
    equipment_id: str = Field(default="", description="Unique identifier, prefix eq_")
    farm_id: str = Field(default="", description="Owning farm ID")
    name: str = Field(default="", description="Equipment name")
    type: str = Field(default="OTHER", pattern=r"^(TRACTOR|SPRAYER|HARVESTER|PLANTER|TILLAGE|IRRIGATION|HAND_TOOL|DRONE|OTHER)$", description="TRACTOR, SPRAYER, HARVESTER, PLANTER, TILLAGE, IRRIGATION, HAND_TOOL, DRONE, or OTHER")
    make: str = Field(default="", description="Manufacturer")
    model: str = Field(default="", description="Model number")
    year: Optional[int] = Field(default=None, ge=1900, le=2100, description="Model year (nullable)")
    tank_capacity_gallons: Optional[float] = Field(default=None, ge=0, description="For sprayers (nullable)")
    working_width_feet: Optional[float] = Field(default=None, ge=0, description="Implement width (nullable)")
    horsepower: Optional[int] = Field(default=None, ge=0, description="Engine power (nullable)")
    status: str = Field(default="OPERATIONAL", pattern=r"^(OPERATIONAL|MAINTENANCE|BROKEN|RETIRED)$", description="OPERATIONAL, MAINTENANCE, BROKEN, or RETIRED")
    last_maintenance_date: Optional[str] = Field(default=None, description="ISO date (nullable)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Worker(BaseModel):
    """A farm worker."""
    worker_id: str = Field(default="", description="Unique identifier, prefix wkr_")
    farm_id: str = Field(default="", description="Employing farm ID")
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    role: str = Field(default="LABOR", pattern=r"^(FARMER|MANAGER|OPERATOR|AGRO|LABOR|CONTRACTOR)$", description="FARMER, MANAGER, OPERATOR, AGRO, LABOR, or CONTRACTOR")
    pesticide_license_number: Optional[str] = Field(default=None, description="Applicator cert number (nullable)")
    pesticide_license_expiry: Optional[str] = Field(default=None, description="ISO date (nullable)")
    phone: Optional[str] = Field(default=None, description="Phone number (nullable)")
    email: Optional[str] = Field(default=None, description="Email address (nullable)")
    active: bool = Field(default=True, description="Whether currently employed")


class HarvestYield(BaseModel):
    """A harvest yield record."""
    harvest_id: str = Field(default="", description="Unique identifier, prefix harv_")
    crop_season_id: str = Field(default="", description="Related CropSeason ID")
    activity_id: str = Field(default="", description="Harvesting activity ID")
    harvest_date: str = Field(default="", description="ISO date of harvest")
    yield_amount: float = Field(default=0.0, ge=0, description="Quantity harvested")
    yield_unit: str = Field(default="BUSHELS", pattern=r"^(BUSHELS|TONS|POUNDS|KILOGRAMS|BARRELS)$", description="BUSHELS, TONS, POUNDS, KILOGRAMS, or BARRELS")
    moisture_pct: Optional[float] = Field(default=None, ge=0, le=100, description="Moisture content at harvest (nullable)")
    quality_grade: Optional[str] = Field(default=None, pattern=r"^(NO_1|NO_2|NO_3|FEED|PREMIUM)?$", description="NO_1, NO_2, NO_3, FEED, or PREMIUM (nullable)")
    destination: Optional[str] = Field(default=None, pattern=r"^(STORAGE|SOLD|FEED|SEED)?$", description="STORAGE, SOLD, FEED, or SEED (nullable)")
    buyer: Optional[str] = Field(default=None, description="If sold, buyer name (nullable)")
    price_per_unit: Optional[float] = Field(default=None, ge=0, description="Sale price per unit (nullable)")
    notes: Optional[str] = Field(default=None, max_length=2000, description="Max 2000 chars (nullable)")


class SoilSample(BaseModel):
    """A soil test result."""
    sample_id: str = Field(default="", description="Unique identifier, prefix soil_")
    field_id: str = Field(default="", description="Field sampled")
    sample_date: str = Field(default="", description="ISO date of sampling")
    sampling_depth_inches: int = Field(default=6, ge=0, description="Typically 6 or 8")
    ph: Optional[float] = Field(default=None, ge=0, le=14, description="pH (nullable)")
    nitrogen_ppm: Optional[float] = Field(default=None, ge=0, description="N (nullable)")
    phosphorus_ppm: Optional[float] = Field(default=None, ge=0, description="P (nullable)")
    potassium_ppm: Optional[float] = Field(default=None, ge=0, description="K (nullable)")
    calcium_ppm: Optional[float] = Field(default=None, ge=0, description="Ca (nullable)")
    magnesium_ppm: Optional[float] = Field(default=None, ge=0, description="Mg (nullable)")
    sulfur_ppm: Optional[float] = Field(default=None, ge=0, description="S (nullable)")
    zinc_ppm: Optional[float] = Field(default=None, ge=0, description="Zn (nullable)")
    manganese_ppm: Optional[float] = Field(default=None, ge=0, description="Mn (nullable)")
    organic_matter_pct: Optional[float] = Field(default=None, ge=0, le=100, description="OM % (nullable)")
    cec_meq100g: Optional[float] = Field(default=None, ge=0, description="Cation exchange capacity (nullable)")
    laboratory: Optional[str] = Field(default=None, description="Lab name (nullable)")
    notes: Optional[str] = Field(default=None, max_length=2000, description="Max 2000 chars (nullable)")


class ComplianceRecord(BaseModel):
    """A compliance record for restricted-use pesticide applications."""
    compliance_id: str = Field(default="", description="Unique identifier, prefix comp_")
    activity_id: str = Field(default="", description="Associated SPRAYING activity")
    product_id: str = Field(default="", description="Applied pesticide")
    epa_registration_number: str = Field(default="", description="EPA Reg No.")
    total_amount_applied: float = Field(default=0.0, ge=0, description="Quantity used")
    application_date: str = Field(default="", description="ISO date of application")
    field_location: str = Field(default="", description="Location description")
    applicator_worker_id: str = Field(default="", description="Worker who applied")
    phi_observed_days: Optional[int] = Field(default=None, ge=0, description="Days until harvest")
    phi_compliant: Optional[bool] = Field(default=None, description="Was PHI respected?")
    record_created_date: str = Field(default="", description="ISO date record created (within 14 days)")
    created_at: str = Field(default="2025-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class CropRotationPlan(BaseModel):
    """A multi-year rotation plan for a field."""
    rotation_id: str = Field(default="", description="Unique identifier, prefix rot_")
    field_id: str = Field(default="", description="Field this plan covers")
    plan_years: int = Field(default=3, ge=1, description="Number of years in rotation cycle")
    sequence: List[str] = Field(default=[], description="Ordered list of crop_codes")
    current_position: int = Field(default=0, ge=0, description="Index in sequence for current season")
    active: bool = Field(default=True, description="Whether this plan is active")


class CropCycleScenario(BaseModel):
    """Top-level scenario model holding the full precision farm management state."""
    current_time: str = Field(default="2025-06-15T12:00:00Z", description="Current time as an ISO-8601 string")
    farms: Dict[str, Farm] = Field(default={}, description="Farms keyed by farm_id")
    fields: Dict[str, FarmField] = Field(default={}, description="Fields keyed by field_id")
    crops: Dict[str, Crop] = Field(default={}, description="Crops keyed by crop_code")
    crop_varieties: Dict[str, CropVariety] = Field(default={}, description="Crop varieties keyed by variety_id")
    seasons: Dict[str, Season] = Field(default={}, description="Seasons keyed by season_id")
    crop_seasons: Dict[str, CropSeason] = Field(default={}, description="Crop seasons keyed by crop_season_id")
    activities: Dict[str, Activity] = Field(default={}, description="Activities keyed by activity_id")
    activity_products: Dict[str, ActivityProduct] = Field(default={}, description="Activity products keyed by activity_product_id")
    products: Dict[str, Product] = Field(default={}, description="Products keyed by product_id")
    equipment: Dict[str, Equipment] = Field(default={}, description="Equipment keyed by equipment_id")
    workers: Dict[str, Worker] = Field(default={}, description="Workers keyed by worker_id")
    harvest_yields: Dict[str, HarvestYield] = Field(default={}, description="Harvest yields keyed by harvest_id")
    soil_samples: Dict[str, SoilSample] = Field(default={}, description="Soil samples keyed by sample_id")
    compliance_records: Dict[str, ComplianceRecord] = Field(default={}, description="Compliance records keyed by compliance_id")
    rotation_plans: Dict[str, CropRotationPlan] = Field(default={}, description="Rotation plans keyed by rotation_id")
    farm_counter: int = Field(default=0, description="Internal counter for generating farm IDs")
    field_counter: int = Field(default=0, description="Internal counter for generating field IDs")
    season_counter: int = Field(default=0, description="Internal counter for generating season IDs")
    crop_season_counter: int = Field(default=0, description="Internal counter for generating crop season IDs")
    activity_counter: int = Field(default=0, description="Internal counter for generating activity IDs")
    activity_product_counter: int = Field(default=0, description="Internal counter for generating activity product IDs")
    variety_counter: int = Field(default=0, description="Internal counter for generating variety IDs")
    equipment_counter: int = Field(default=0, description="Internal counter for generating equipment IDs")
    worker_counter: int = Field(default=0, description="Internal counter for generating worker IDs")
    harvest_counter: int = Field(default=0, description="Internal counter for generating harvest IDs")
    soil_sample_counter: int = Field(default=0, description="Internal counter for generating soil sample IDs")
    compliance_counter: int = Field(default=0, description="Internal counter for generating compliance record IDs")
    rotation_counter: int = Field(default=0, description="Internal counter for generating rotation plan IDs")


DATABASE_SCHEMA = [
    Farm, FarmField, Crop, CropVariety, Season, CropSeason, Activity,
    ActivityProduct, Product, Equipment, Worker, HarvestYield,
    SoilSample, ComplianceRecord, CropRotationPlan, CropCycleScenario
]

# ──────────────────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────────────────

# Yield cap per crop (bushels/acre for corn, tons/acre for others, etc.)
YIELD_CAPS = {
    "CORN": 300,   # bu/acre
    "SOYBEANS": 100,
    "WHEAT": 150,
    "ALFALFA": 8,  # tons/acre
    "COTTON": 5,
}

# BBCH stage windows for activity types
BBCH_WINDOWS = {
    "LAND_PREPARATION": (0, 99),
    "PLANTING": (0, 9),
    "SPRAYING_PRE_EMERGENCE": (0, 9),
    "SPRAYING_POST_EMERGENCE": (10, 19),
    "SPRAYING_FUNGICIDE_T2": (37, 39),
    "SPRAYING_GENERIC": (0, 99),
    "FERTILIZING_N_SIDEDRESS": (12, 16),
    "FERTILIZING_GENERIC": (0, 99),
    "IRRIGATION": (0, 99),
    "SCOUTING": (0, 99),
    "HARVESTING": (80, 99),
    "CULTIVATION": (10, 89),
    "MAINTENANCE": (0, 99),
}


class CropCycle:
    """Precision farm management platform for planning, executing, and recording field operations."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CropCycleScenario(**config)

    # ── Helpers ──────────────────────────────────────────────

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        """Generate a sequential ID with the given prefix."""
        counter = getattr(self.config, counter_attr)
        counter += 1
        setattr(self.config, counter_attr, counter)
        return f"{prefix}{counter}"

    def _parse_iso_date(self, date_str: str) -> date:
        """Parse an ISO date string to a date object."""
        # Handle ISO 8601 datetime strings by taking just the date part
        if "T" in date_str:
            date_str = date_str.split("T")[0]
        return datetime.strptime(date_str, "%Y-%m-%d").date()

    def _parse_iso_datetime(self, dt_str: str) -> datetime:
        """Parse an ISO 8601 datetime string."""
        # Handle timezone suffix
        dt_str = dt_str.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(dt_str)
        except ValueError:
            return datetime.strptime(dt_str.split("+")[0].split("Z")[0], "%Y-%m-%dT%H:%M:%S")

    def _get_field_acres(self, field_id: str) -> float:
        """Get the acreage of a field."""
        field = self.config.fields.get(field_id)
        if not field:
            return 0.0
        return field.acres

    def _get_crop(self, crop_code: str) -> Optional[Crop]:
        """Get a crop by code."""
        return self.config.crops.get(crop_code)

    def _get_farm(self, farm_id: str) -> Optional[Farm]:
        """Get a farm by ID."""
        return self.config.farms.get(farm_id)

    def _get_field(self, field_id: str) -> Optional[FarmField]:
        """Get a field by ID."""
        return self.config.fields.get(field_id)

    def _get_season(self, season_id: str) -> Optional[Season]:
        """Get a season by ID."""
        return self.config.seasons.get(season_id)

    def _get_product(self, product_id: str) -> Optional[Product]:
        """Get a product by ID."""
        return self.config.products.get(product_id)

    def _get_equipment(self, equipment_id: str) -> Optional[Equipment]:
        """Get equipment by ID."""
        return self.config.equipment.get(equipment_id)

    def _get_worker(self, worker_id: str) -> Optional[Worker]:
        """Get a worker by ID."""
        return self.config.workers.get(worker_id)

    def _get_crop_season(self, crop_season_id: str) -> Optional[CropSeason]:
        """Get a crop season by ID."""
        return self.config.crop_seasons.get(crop_season_id)

    def _has_certified_organic_history(self, farm: Farm) -> bool:
        """Check if a farm has had certified organic crop seasons in the last 2 years."""
        if farm.production_method != "ORGANIC":
            return False
        # Check if any CropSeason on this farm's fields was harvested in the past 2 years
        current_date = self._parse_iso_date(self.config.current_time)
        two_years_ago = current_date.replace(year=current_date.year - 2)
        farm_fields = {fid for fid, f in self.config.fields.items() if f.farm_id == farm.farm_id}
        for cs in self.config.crop_seasons.values():
            if cs.field_id in farm_fields and cs.status == "HARVESTED" and cs.actual_harvest_date:
                h_date = self._parse_iso_date(cs.actual_harvest_date)
                if h_date >= two_years_ago:
                    return True
        return False

    def _get_worker_hours_last_7_days(self, worker_id: str) -> float:
        """Calculate total completed activity hours for a worker in the past 7 days."""
        now = self._parse_iso_datetime(self.config.current_time)
        week_ago = now - timedelta(days=7)
        total_hours = 0.0
        for act in self.config.activities.values():
            if act.assigned_worker_id == worker_id and act.status == "COMPLETED" and act.end_datetime:
                end_dt = self._parse_iso_datetime(act.end_datetime)
                start_dt = self._parse_iso_datetime(act.start_datetime) if act.start_datetime else end_dt
                if start_dt >= week_ago:
                    duration = (end_dt - start_dt).total_seconds() / 3600
                    total_hours += max(0, duration)
        return total_hours

    def _get_effective_phi(self, product: Product, crop_code: str) -> int:
        """Get the effective PHI for a product on a given crop, considering crop-specific overrides."""
        if product.phi_by_crop and crop_code in product.phi_by_crop:
            return product.phi_by_crop[crop_code]
        return product.pre_harvest_interval_days or 0

    def _get_max_phi_for_crop_season(self, cs: CropSeason) -> int:
        """Get the maximum PHI among all products applied to a crop season's completed SPRAYING activities."""
        max_phi = 0
        for act in self.config.activities.values():
            if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED":
                for ap in self.config.activity_products.values():
                    if ap.activity_id == act.activity_id:
                        product = self._get_product(ap.product_id)
                        if product:
                            phi = self._get_effective_phi(product, cs.crop_code)
                            if phi > max_phi:
                                max_phi = phi
        return max_phi

    def _get_last_spray_end_time_for_cs(self, cs: CropSeason) -> Optional[str]:
        """Get the end_datetime of the most recent completed SPRAYING activity on a crop season."""
        latest_end = None
        for act in self.config.activities.values():
            if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED" and act.end_datetime:
                if latest_end is None or act.end_datetime > latest_end:
                    latest_end = act.end_datetime
        return latest_end

    def _has_spray_products_on_cs(self, cs: CropSeason) -> bool:
        """Check if any completed SPRAYING activity on this crop season used products."""
        for act in self.config.activities.values():
            if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED":
                for ap in self.config.activity_products.values():
                    if ap.activity_id == act.activity_id:
                        return True
        return False

    def _get_restricted_products_for_activity(self, activity_id: str) -> List[Product]:
        """Get all restricted-use products assigned to an activity."""
        restricted = []
        for ap in self.config.activity_products.values():
            if ap.activity_id == activity_id:
                product = self._get_product(ap.product_id)
                if product and product.restricted_use:
                    restricted.append(product)
        return restricted

    def _get_max_rei_for_crop_season(self, cs: CropSeason) -> int:
        """Get the maximum REI among all products used in completed SPRAYING activities on a crop season."""
        max_rei = 0
        for act in self.config.activities.values():
            if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED":
                for ap in self.config.activity_products.values():
                    if ap.activity_id == act.activity_id:
                        product = self._get_product(ap.product_id)
                        if product and product.reentry_interval_hours:
                            if product.reentry_interval_hours > max_rei:
                                max_rei = product.reentry_interval_hours
        return max_rei

    def _get_latest_spray_end(self, cs: CropSeason) -> Optional[datetime]:
        """Get the datetime of the most recent completed SPRAYING end."""
        latest = None
        for act in self.config.activities.values():
            if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED" and act.end_datetime:
                dt = self._parse_iso_datetime(act.end_datetime)
                if latest is None or dt > latest:
                    latest = dt
        return latest

    def _get_crop_season_crop_family(self, cs: CropSeason) -> Optional[str]:
        """Get the crop family for a crop season."""
        crop = self._get_crop(cs.crop_code)
        if crop:
            return crop.crop_family
        return None

    def _get_season_year(self, season: Season) -> int:
        """Get the year of a season from its start_date."""
        return self._parse_iso_date(season.start_date).year

    def _check_season_overlap(self, farm_id: str, start_date: str, end_date: str, exclude_season_id: Optional[str] = None) -> bool:
        """Check if a date range overlaps with any existing season on the same farm."""
        s = self._parse_iso_date(start_date)
        e = self._parse_iso_date(end_date)
        for sid, season in self.config.seasons.items():
            if season.farm_id == farm_id and (exclude_season_id is None or sid != exclude_season_id):
                ss = self._parse_iso_date(season.start_date)
                se = self._parse_iso_date(season.end_date)
                # Overlap if s <= se and e >= ss
                if s <= se and e >= ss:
                    return True
        return False

    def _get_crop_seasons_for_field_in_last_n_seasons(self, field_id: str, n: int) -> List[CropSeason]:
        """Get crop seasons for a field in the last n seasons."""
        all_seasons = sorted(self.config.seasons.values(), key=lambda s: s.start_date, reverse=True)
        result = []
        count = 0
        for season in all_seasons:
            if count >= n:
                break
            for cs in self.config.crop_seasons.values():
                if cs.field_id == field_id and cs.season_id == season.season_id:
                    result.append(cs)
                    count += 1
                    break
        return result

    def _get_activity_total_amount(self, activity_id: str) -> Dict[str, float]:
        """Get total amount applied per product for an activity."""
        totals = {}
        for ap in self.config.activity_products.values():
            if ap.activity_id == activity_id:
                product = self._get_product(ap.product_id)
                if product and product.restricted_use:
                    totals[ap.product_id] = totals.get(ap.product_id, 0) + ap.total_amount
        return totals

    def _check_equipment_time_conflict(self, equipment_id: str, start_datetime: str,
                                       exclude_activity_id: Optional[str] = None,
                                       default_duration_hours: int = 8) -> Optional[str]:
        """Check if equipment has time conflicts with existing activities.
        
        Returns error message if conflict, else None.
        """
        new_start = self._parse_iso_datetime(start_datetime)
        new_end = new_start + timedelta(hours=default_duration_hours)
        for other_act in self.config.activities.values():
            if other_act.equipment_id == equipment_id and other_act.activity_id != exclude_activity_id and other_act.status in ("PLANNED", "IN_PROGRESS"):
                if other_act.start_datetime:
                    existing_start = self._parse_iso_datetime(other_act.start_datetime)
                    existing_end = self._parse_iso_datetime(other_act.end_datetime) if other_act.end_datetime else existing_start + timedelta(hours=default_duration_hours)
                    if new_start < existing_end and new_end > existing_start:
                        return f"Equipment {equipment_id} is already assigned to activity {other_act.activity_id} with overlapping time"
        return None

    # ── Tools ─────────────────────────────────────────────────

    @tool
    def create_farm(self, name: str, address: str, timezone: str, production_method: str = "CONVENTIONAL",
                    total_acres: float = 0.0, organic_certification_body: Optional[str] = None,
                    organic_transition_date: Optional[str] = None) -> dict:
        """Create a new farm.

        Args:
            name: Farm name (1-200 chars), must be unique.
            address: Physical address.
            timezone: IANA timezone identifier.
            production_method: CONVENTIONAL, ORGANIC, or TRANSITIONAL.
            total_acres: Total farm acres.
            organic_certification_body: Certifying agency if organic.
            organic_transition_date: ISO date if transitional.

        Returns:
            Dictionary with the created farm details including farm_id.
        """
        # Validate name uniqueness
        for farm in self.config.farms.values():
            if farm.name.lower() == name.lower():
                return {"error": f"Farm name '{name}' already exists"}

        farm_id = self._next_id("farm_", "farm_counter")
        now = self.config.current_time
        farm = Farm(
            farm_id=farm_id,
            name=name,
            address=address,
            timezone=timezone,
            production_method=production_method,
            total_acres=total_acres,
            organic_certification_body=organic_certification_body,
            organic_transition_date=organic_transition_date,
            created_at=now,
            updated_at=now,
        )
        self.config.farms[farm_id] = farm
        return farm.model_dump()

    @tool
    def get_farm(self, farm_id: str) -> dict:
        """Retrieve farm details with summary.

        Args:
            farm_id: Farm ID.

        Returns:
            Dictionary with farm details, field count, active seasons, total acres.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}
        field_count = sum(1 for f in self.config.fields.values() if f.farm_id == farm_id)
        active_seasons = [s for s in self.config.seasons.values() if s.farm_id == farm_id and s.status in ("PLANNING", "ACTIVE")]
        result = farm.model_dump()
        result["field_count"] = field_count
        result["active_seasons"] = len(active_seasons)
        return result

    @tool
    def update_farm(self, farm_id: str, name: Optional[str] = None, address: Optional[str] = None,
                    timezone: Optional[str] = None, production_method: Optional[str] = None,
                    total_acres: Optional[float] = None,
                    organic_certification_body: Optional[str] = None,
                    organic_transition_date: Optional[str] = None) -> dict:
        """Update mutable farm fields.

        Args:
            farm_id: Farm ID.
            name: New name.
            address: New address.
            timezone: New timezone.
            production_method: New production method (subject to lock).
            total_acres: New total acres.
            organic_certification_body: Update cert agency.
            organic_transition_date: Update transition date.

        Returns:
            Dictionary with updated farm details.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        # Cannot change FROM ORGANIC to CONVENTIONAL if any field has certified organic crop
        if production_method is not None and production_method != farm.production_method:
            if farm.production_method == "ORGANIC" and production_method == "CONVENTIONAL":
                if self._has_certified_organic_history(farm):
                    return {"error": "Cannot change from ORGANIC to CONVENTIONAL: farm has certified organic crop seasons in the last 2 years"}

        if name is not None:
            # Check name uniqueness (exclude self)
            for f in self.config.farms.values():
                if f.farm_id != farm_id and f.name.lower() == name.lower():
                    return {"error": f"Farm name '{name}' already exists"}
            farm.name = name
        if address is not None:
            farm.address = address
        if timezone is not None:
            farm.timezone = timezone
        if production_method is not None:
            farm.production_method = production_method
        if total_acres is not None:
            farm.total_acres = total_acres
        if organic_certification_body is not None:
            farm.organic_certification_body = organic_certification_body
        if organic_transition_date is not None:
            farm.organic_transition_date = organic_transition_date
        farm.updated_at = self.config.current_time
        return farm.model_dump()

    @tool
    def delete_farm(self, farm_id: str) -> dict:
        """Soft-delete a farm.

        Args:
            farm_id: Farm ID.

        Returns:
            Dictionary confirming deletion or error.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        # Check if any field has an active CropSeason
        farm_fields = {fid for fid, f in self.config.fields.items() if f.farm_id == farm_id}
        for cs in self.config.crop_seasons.values():
            if cs.field_id in farm_fields and cs.status not in ("HARVESTED", "FAILED", "ABANDONED"):
                return {"error": f"Cannot delete farm: field {cs.field_id} has active CropSeason {cs.crop_season_id}"}

        # Remove the farm (soft-delete by removing from dict - or we could mark it)
        del self.config.farms[farm_id]
        return {"message": f"Farm {farm_id} deleted", "farm_id": farm_id}

    @tool
    def list_farms(self, production_method: Optional[str] = None, page: int = 1, per_page: int = 20) -> dict:
        """List farms with optional filters.

        Args:
            production_method: Filter by production method.
            page: Page number (1-indexed).
            per_page: Results per page.

        Returns:
            Dictionary with farms list and pagination info.
        """
        farms_list = list(self.config.farms.values())
        if production_method:
            farms_list = [f for f in farms_list if f.production_method == production_method]
        total = len(farms_list)
        start = (page - 1) * per_page
        end = start + per_page
        farms_page = farms_list[start:end]
        return {
            "farms": [f.model_dump() for f in farms_page],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def create_field(self, farm_id: str, name: str, acres: float, soil_type: str, slope: str,
                     irrigation_type: Optional[str] = None, has_buffer_zone: bool = False) -> dict:
        """Create a field on a farm.

        Args:
            farm_id: Owning farm ID.
            name: Field name (unique per farm).
            acres: Field size (0.1-10000.0).
            soil_type: One of SANDY_LOAM, SILT_LOAM, CLAY_LOAM, LOAM, SAND, CLAY, PEAT.
            slope: FLAT, GENTLE, MODERATE, or STEEP.
            irrigation_type: DRYLAND, PIVOT, DRIP, FLOOD, or MICRO_SPRINKLER (optional).
            has_buffer_zone: Buffer zone flag (required if farm is ORGANIC).

        Returns:
            Dictionary with created field details.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        # Check name uniqueness per farm
        for f in self.config.fields.values():
            if f.farm_id == farm_id and f.name.lower() == name.lower():
                return {"error": f"Field name '{name}' already exists on farm {farm_id}"}

        # For organic farms, has_buffer_zone is required
        if farm.production_method == "ORGANIC" and not has_buffer_zone:
            return {"error": "Organic farms require has_buffer_zone=true for new fields"}

        field_id = self._next_id("field_", "field_counter")
        field = FarmField(
            field_id=field_id,
            farm_id=farm_id,
            name=name,
            acres=acres,
            soil_type=soil_type,
            slope=slope,
            irrigation_type=irrigation_type,
            has_buffer_zone=has_buffer_zone,
            created_at=self.config.current_time,
        )
        self.config.fields[field_id] = field
        return field.model_dump()

    @tool
    def get_field(self, field_id: str) -> dict:
        """Retrieve field with soil test history summary and current crop.

        Args:
            field_id: Field ID.

        Returns:
            Dictionary with field details, soil test summary, and current crop info.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        # Get latest soil sample
        latest_soil = None
        for s in self.config.soil_samples.values():
            if s.field_id == field_id:
                if latest_soil is None or s.sample_date > latest_soil.sample_date:
                    latest_soil = s

        # Get current crop seasons (non-terminal)
        current_cs = None
        for cs in self.config.crop_seasons.values():
            if cs.field_id == field_id and cs.status not in ("HARVESTED", "FAILED", "ABANDONED"):
                current_cs = cs
                break

        result = field.model_dump()
        result["latest_soil_sample"] = latest_soil.model_dump() if latest_soil else None
        result["current_crop_season"] = current_cs.model_dump() if current_cs else None
        return result

    @tool
    def update_field(self, field_id: str, name: Optional[str] = None, soil_type: Optional[str] = None,
                     slope: Optional[str] = None, irrigation_type: Optional[str] = None,
                     has_buffer_zone: Optional[bool] = None, status: Optional[str] = None) -> dict:
        """Update field properties.

        Args:
            field_id: Field ID.
            name: New name.
            soil_type: New soil type.
            slope: New slope.
            irrigation_type: New irrigation type.
            has_buffer_zone: Update buffer zone.
            status: ACTIVE, FALLOW, or RETIRED.

        Returns:
            Dictionary with updated field details.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        if name is not None:
            for f in self.config.fields.values():
                if f.field_id != field_id and f.farm_id == field.farm_id and f.name.lower() == name.lower():
                    return {"error": f"Field name '{name}' already exists on this farm"}
            field.name = name
        if soil_type is not None:
            field.soil_type = soil_type
        if slope is not None:
            field.slope = slope
        if irrigation_type is not None:
            field.irrigation_type = irrigation_type
        if has_buffer_zone is not None:
            field.has_buffer_zone = has_buffer_zone
        if status is not None:
            # Validate status transition
            if status not in ("ACTIVE", "FALLOW", "RETIRED"):
                return {"error": f"Invalid status: {status}"}
            field.status = status
        return field.model_dump()

    @tool
    def delete_field(self, field_id: str) -> dict:
        """Soft-delete a field.

        Args:
            field_id: Field ID.

        Returns:
            Dictionary confirming deletion or error.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        # Check if any non-terminal CropSeason references this field
        if any(cs.field_id == field_id and cs.status not in ("HARVESTED", "FAILED", "ABANDONED") for cs in self.config.crop_seasons.values()):
            return {"error": f"Cannot delete field: it has active crop seasons"}

        # Check if any soil sample references this field
        if any(s.field_id == field_id for s in self.config.soil_samples.values()):
            return {"error": f"Cannot delete field: it has soil samples"}

        # Check if any rotation plan references this field
        if any(r.field_id == field_id for r in self.config.rotation_plans.values()):
            return {"error": f"Cannot delete field: it has rotation plans"}

        del self.config.fields[field_id]
        return {"message": f"Field {field_id} deleted", "field_id": field_id}

    @tool
    def list_fields(self, farm_id: Optional[str] = None, soil_type: Optional[str] = None,
                    status: Optional[str] = None, irrigation_type: Optional[str] = None,
                    page: int = 1, per_page: int = 20) -> dict:
        """List fields with filters.

        Args:
            farm_id: Filter by farm.
            soil_type: Filter by soil type.
            status: Filter by status.
            irrigation_type: Filter by irrigation type.
            page: Page number.
            per_page: Results per page.

        Returns:
            Dictionary with fields list and pagination info.
        """
        fields_list = list(self.config.fields.values())
        if farm_id:
            fields_list = [f for f in fields_list if f.farm_id == farm_id]
        if soil_type:
            fields_list = [f for f in fields_list if f.soil_type == soil_type]
        if status:
            fields_list = [f for f in fields_list if f.status == status]
        if irrigation_type:
            fields_list = [f for f in fields_list if f.irrigation_type == irrigation_type]
        total = len(fields_list)
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "fields": [f.model_dump() for f in fields_list[start:end]],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def list_crops(self, crop_family: Optional[str] = None, is_cover_crop: Optional[bool] = None) -> dict:
        """List available crops.

        Args:
            crop_family: Filter by crop family.
            is_cover_crop: Filter cover crops.

        Returns:
            Dictionary with crops list.
        """
        crops_list = [c for c in self.config.crops.values() if c.active]
        if crop_family:
            crops_list = [c for c in crops_list if c.crop_family == crop_family]
        if is_cover_crop is not None:
            crops_list = [c for c in crops_list if c.is_cover_crop == is_cover_crop]
        return {"crops": [c.model_dump() for c in crops_list]}

    @tool
    def get_crop(self, crop_code: str) -> dict:
        """Get crop details including BBCH stage descriptions.

        Args:
            crop_code: Crop code.

        Returns:
            Dictionary with crop details.
        """
        crop = self._get_crop(crop_code)
        if not crop:
            return {"error": f"Crop {crop_code} not found"}
        # Add BBCH stage descriptions (summary)
        bbch_info = {
            "0-9": "Germination / emergence",
            "10-19": "Leaf development",
            "20-29": "Tillering / branching",
            "30-39": "Stem elongation / rosette growth",
            "40-49": "Booting / heading",
            "50-59": "Inflorescence emergence",
            "60-69": "Flowering",
            "70-79": "Fruit development",
            "80-89": "Ripening",
            "90-99": "Senescence / harvest maturity",
        }
        result = crop.model_dump()
        result["bbch_stages"] = bbch_info
        return result

    @tool
    def list_crop_varieties(self, crop_code: str, brand: Optional[str] = None, traits: Optional[List[str]] = None) -> dict:
        """List varieties for a crop.

        Args:
            crop_code: Parent crop code.
            brand: Filter by seed company.
            traits: Filter by traits (e.g., ['RR','BT']).

        Returns:
            Dictionary with varieties list.
        """
        crop = self._get_crop(crop_code)
        if not crop:
            return {"error": f"Crop {crop_code} not found"}

        varieties = [v for v in self.config.crop_varieties.values() if v.crop_code == crop_code and v.active]
        if brand:
            varieties = [v for v in varieties if v.brand and v.brand.lower() == brand.lower()]
        if traits:
            varieties = [v for v in varieties if all(t in v.traits for t in traits)]
        return {"varieties": [v.model_dump() for v in varieties]}

    @tool
    def create_season(self, farm_id: str, name: str, start_date: str, end_date: str,
                      status: str = "PLANNING") -> dict:
        """Create a growing season.

        Args:
            farm_id: Owning farm ID.
            name: Season name (unique per farm).
            start_date: ISO date season begins.
            end_date: ISO date season ends (>= start_date + 30 days).
            status: PLANNING (default), ACTIVE, COMPLETE, ARCHIVED.

        Returns:
            Dictionary with created season details.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        # Validate name uniqueness per farm
        for s in self.config.seasons.values():
            if s.farm_id == farm_id and s.name.lower() == name.lower():
                return {"error": f"Season name '{name}' already exists on farm {farm_id}"}

        # Validate date range
        sd = self._parse_iso_date(start_date)
        ed = self._parse_iso_date(end_date)
        if ed < sd:
            return {"error": "end_date must be >= start_date"}
        min_end = sd + timedelta(days=30)
        if ed < min_end:
            return {"error": "end_date must be at least 30 days after start_date"}

        # Check for overlapping seasons on same farm
        if self._check_season_overlap(farm_id, start_date, end_date):
            return {"error": "Season dates overlap with an existing season on this farm"}

        season_id = self._next_id("seas_", "season_counter")
        season = Season(
            season_id=season_id,
            farm_id=farm_id,
            name=name,
            start_date=start_date,
            end_date=end_date,
            status=status,
            created_at=self.config.current_time,
        )
        self.config.seasons[season_id] = season
        return season.model_dump()

    @tool
    def get_season(self, season_id: str) -> dict:
        """Retrieve season with list of CropSeasons.

        Args:
            season_id: Season ID.

        Returns:
            Dictionary with season details and crop seasons list.
        """
        season = self._get_season(season_id)
        if not season:
            return {"error": f"Season {season_id} not found"}
        crop_seasons = [cs for cs in self.config.crop_seasons.values() if cs.season_id == season_id]
        result = season.model_dump()
        result["crop_seasons"] = [cs.model_dump() for cs in crop_seasons]
        return result

    @tool
    def update_season(self, season_id: str, name: Optional[str] = None,
                      start_date: Optional[str] = None, end_date: Optional[str] = None,
                      status: Optional[str] = None) -> dict:
        """Update season fields.

        Args:
            season_id: Season ID.
            name: New name.
            start_date: New start date.
            end_date: New end date.
            status: New status (PLANNING->ACTIVE->COMPLETE->ARCHIVED).

        Returns:
            Dictionary with updated season details.
        """
        season = self._get_season(season_id)
        if not season:
            return {"error": f"Season {season_id} not found"}

        # Cannot change dates if any CropSeason has status PLANTED or later
        has_planted = any(
            cs.season_id == season_id and cs.status not in ("PLANNED",)
            for cs in self.config.crop_seasons.values()
        )

        if (start_date is not None or end_date is not None) and has_planted:
            return {"error": "Cannot change season dates after crops have been planted"}

        # Status transitions
        VALID_TRANSITIONS = {
            "PLANNING": ["ACTIVE"],
            "ACTIVE": ["COMPLETE"],
            "COMPLETE": ["ARCHIVED"],
        }

        if status is not None:
            if status == "ACTIVE":
                # Check that at least one CropSeason exists
                has_cs = any(cs.season_id == season_id for cs in self.config.crop_seasons.values())
                if not has_cs:
                    return {"error": "Cannot activate a season with no CropSeasons"}
            if status not in VALID_TRANSITIONS.get(season.status, []):
                # Allow same status or valid forward transitions
                if status != season.status:
                    return {"error": f"Invalid status transition from {season.status} to {status}"}

        if name is not None:
            for s in self.config.seasons.values():
                if s.season_id != season_id and s.farm_id == season.farm_id and s.name.lower() == name.lower():
                    return {"error": f"Season name '{name}' already exists on this farm"}
            season.name = name

        # Update dates
        sd = self._parse_iso_date(start_date) if start_date else self._parse_iso_date(season.start_date)
        ed = self._parse_iso_date(end_date) if end_date else self._parse_iso_date(season.end_date)

        if start_date is not None:
            season.start_date = start_date
        if end_date is not None:
            if ed < sd:
                return {"error": "end_date must be >= start_date"}
            min_end = sd + timedelta(days=30)
            if ed < min_end:
                return {"error": "end_date must be at least 30 days after start_date"}
            season.end_date = end_date

        if status is not None:
            season.status = status

        return season.model_dump()

    @tool
    def list_seasons(self, farm_id: Optional[str] = None, status: Optional[str] = None,
                     year: Optional[int] = None, page: int = 1, per_page: int = 20) -> dict:
        """List seasons with filters.

        Args:
            farm_id: Filter by farm.
            status: Filter by status.
            year: Filter by year (based on start_date).
            page: Page number.
            per_page: Results per page.

        Returns:
            Dictionary with seasons list and pagination info.
        """
        seasons_list = list(self.config.seasons.values())
        if farm_id:
            seasons_list = [s for s in seasons_list if s.farm_id == farm_id]
        if status:
            seasons_list = [s for s in seasons_list if s.status == status]
        if year is not None:
            seasons_list = [s for s in seasons_list if self._get_season_year(s) == year]
        total = len(seasons_list)
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "seasons": [s.model_dump() for s in seasons_list[start:end]],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def plant_crop(self, season_id: str, field_id: str, crop_code: str,
                   variety_id: Optional[str] = None, planting_date: Optional[str] = None,
                   planting_density: Optional[float] = None,
                   row_spacing_inches: Optional[float] = None) -> dict:
        """Create a CropSeason (plant a crop in a field).

        Args:
            season_id: Parent season ID.
            field_id: Field ID.
            crop_code: Crop code to plant.
            variety_id: Specific variety (optional).
            planting_date: ISO date of planting.
            planting_density: Seeds/plants per acre.
            row_spacing_inches: Row spacing.

        Returns:
            Dictionary with created CropSeason details.
        """
        season = self._get_season(season_id)
        if not season:
            return {"error": f"Season {season_id} not found"}

        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        crop = self._get_crop(crop_code)
        if not crop:
            return {"error": f"Crop {crop_code} not found"}
        if not crop.active:
            return {"error": f"Crop {crop_code} is not active"}

        # Validate field is on same farm as season
        field_farm = self._get_farm(field.farm_id)
        season_farm = self._get_farm(season.farm_id)
        if not field_farm or not season_farm or field.farm_id != season.farm_id:
            return {"error": "Field and season must belong to the same farm"}

        # Check no duplicate field+season
        for cs in self.config.crop_seasons.values():
            if cs.season_id == season_id and cs.field_id == field_id:
                return {"error": f"Field {field_id} already has a CropSeason in season {season_id}"}

        # Season must be PLANNING or ACTIVE
        if season.status not in ("PLANNING", "ACTIVE"):
            return {"error": f"Season is {season.status}, must be PLANNING or ACTIVE to plant"}

        # Validate planting_date is within season dates
        if planting_date:
            pd = self._parse_iso_date(planting_date)
            ss = self._parse_iso_date(season.start_date)
            se = self._parse_iso_date(season.end_date)
            if pd < ss or pd > se:
                return {"error": "Planting date must be within season's date range"}
        else:
            planting_date = season.start_date

        # Rotation compliance check
        for rot in self.config.rotation_plans.values():
            if rot.field_id == field_id and rot.active:
                # Check if the crop matches the expected crop in the sequence
                expected_crop = rot.sequence[rot.current_position]
                if crop_code != expected_crop:
                    return {"error": f"Rotation plan requires {expected_crop} at position {rot.current_position}, not {crop_code}"}

                # Check crop family: same family within last 2 seasons?
                recent_cs = self._get_crop_seasons_for_field_in_last_n_seasons(field_id, 2)
                for prev_cs in recent_cs:
                    prev_crop = self._get_crop(prev_cs.crop_code)
                    if prev_crop and prev_crop.crop_family == crop.crop_family:
                        # Perennial exemption
                        if not crop.is_perennial:
                            return {"error": f"Crop family {crop.crop_family} was planted in this field within the last 2 seasons"}
                break

        # Check variety if provided
        if variety_id:
            variety = self.config.crop_varieties.get(variety_id)
            if not variety:
                return {"error": f"Variety {variety_id} not found"}
            if variety.crop_code != crop_code:
                return {"error": f"Variety {variety_id} does not belong to crop {crop_code}"}
            if not variety.active:
                return {"error": f"Variety {variety_id} is not active"}

        # If farm is ORGANIC, ensure field has buffer zone
        farm = self._get_farm(field.farm_id)
        if farm and farm.production_method == "ORGANIC" and not field.has_buffer_zone:
            return {"error": "Cannot plant on an organic farm field without a buffer zone"}

        cs_id = self._next_id("cs_", "crop_season_counter")
        crop_season = CropSeason(
            crop_season_id=cs_id,
            season_id=season_id,
            field_id=field_id,
            crop_code=crop_code,
            variety_id=variety_id,
            planting_date=planting_date,
            planting_density=planting_density,
            row_spacing_inches=row_spacing_inches,
            status="PLANTED",
            bbch_stage=0,
            bbch_updated_at=planting_date,
            expected_harvest_date=None,
            created_at=self.config.current_time,
        )
        self.config.crop_seasons[cs_id] = crop_season

        # Update field's last_crop
        field.last_crop = crop_code

        # Advance rotation plan position
        for rot in self.config.rotation_plans.values():
            if rot.field_id == field_id and rot.active:
                rot.current_position = (rot.current_position + 1) % len(rot.sequence)
                break

        return crop_season.model_dump()

    @tool
    def update_crop_season(self, crop_season_id: str, bbch_stage: Optional[int] = None,
                           status: Optional[str] = None,
                           expected_harvest_date: Optional[str] = None,
                           notes: Optional[str] = None) -> dict:
        """Update BBCH stage, status, or other fields.

        Args:
            crop_season_id: CropSeason ID.
            bbch_stage: New BBCH stage (0-99).
            status: New status (forward only).
            expected_harvest_date: Updated expected harvest date.
            notes: Updated notes.

        Returns:
            Dictionary with updated CropSeason details.
        """
        cs = self._get_crop_season(crop_season_id)
        if not cs:
            return {"error": f"CropSeason {crop_season_id} not found"}

        # Validate status transitions
        VALID_CS_TRANSITIONS = {
            "PLANNED": ["PLANTED"],
            "PLANTED": ["GROWING"],
            "GROWING": ["HARVESTED", "FAILED", "ABANDONED"],
            "HARVESTED": [],
            "FAILED": [],
            "ABANDONED": [],
        }

        if status is not None:
            if status not in VALID_CS_TRANSITIONS.get(cs.status, []):
                # Allow same status
                if status != cs.status:
                    return {"error": f"INVALID_STATUS_TRANSITION: Cannot transition from {cs.status} to {status}"}

            cs.status = status
            if status == "HARVESTED" and not cs.actual_harvest_date:
                cs.actual_harvest_date = self.config.current_time.split("T")[0]

        if bbch_stage is not None:
            if bbch_stage < 0 or bbch_stage > 99:
                return {"error": "BBCH stage must be between 0 and 99"}
            cs.bbch_stage = bbch_stage
            cs.bbch_updated_at = self.config.current_time

        if expected_harvest_date is not None:
            cs.expected_harvest_date = expected_harvest_date

        if notes is not None:
            if len(notes) > 2000:
                return {"error": "Notes must be 2000 characters or less"}
            cs.notes = notes

        return cs.model_dump()

    @tool
    def get_crop_season(self, crop_season_id: str) -> dict:
        """Full details with linked activities, harvests, and compliance records.

        Args:
            crop_season_id: CropSeason ID.

        Returns:
            Dictionary with crop season details and related records.
        """
        cs = self._get_crop_season(crop_season_id)
        if not cs:
            return {"error": f"CropSeason {crop_season_id} not found"}

        activities = [a for a in self.config.activities.values() if a.crop_season_id == crop_season_id]
        harvests = [h for h in self.config.harvest_yields.values() if h.crop_season_id == crop_season_id]
        activity_ids = {a.activity_id for a in activities}
        compliances = [c for c in self.config.compliance_records.values() if c.activity_id in activity_ids]

        result = cs.model_dump()
        result["activities"] = [a.model_dump() for a in activities]
        result["harvests"] = [h.model_dump() for h in harvests]
        result["compliance_records"] = [c.model_dump() for c in compliances]
        return result

    @tool
    def list_crop_seasons(self, season_id: Optional[str] = None, field_id: Optional[str] = None,
                          crop_code: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List crop seasons with filters.

        Args:
            season_id: Filter by season.
            field_id: Filter by field.
            crop_code: Filter by crop.
            status: Filter by status.

        Returns:
            Dictionary with crop seasons list.
        """
        cs_list = list(self.config.crop_seasons.values())
        if season_id:
            cs_list = [cs for cs in cs_list if cs.season_id == season_id]
        if field_id:
            cs_list = [cs for cs in cs_list if cs.field_id == field_id]
        if crop_code:
            cs_list = [cs for cs in cs_list if cs.crop_code == crop_code]
        if status:
            cs_list = [cs for cs in cs_list if cs.status == status]
        return {"crop_seasons": [cs.model_dump() for cs in cs_list]}

    @tool
    def create_activity(self, crop_season_id: str, type: str,
                        spray_subtype: Optional[str] = None,
                        fertilizer_subtype: Optional[str] = None,
                        assigned_worker_id: Optional[str] = None,
                        equipment_id: Optional[str] = None,
                        start_datetime: Optional[str] = None,
                        notes: Optional[str] = None) -> dict:
        """Create a field operation.

        Args:
            crop_season_id: Related CropSeason.
            type: Activity type (e.g., SPRAYING, HARVESTING).
            spray_subtype: For SPRAYING: PRE_EMERGENCE, POST_EMERGENCE, FUNGICIDE_T2, or GENERIC.
            fertilizer_subtype: For FERTILIZING: N_SIDEDRESS or GENERIC.
            assigned_worker_id: Worker ID (optional).
            equipment_id: Equipment ID (optional).
            start_datetime: ISO 8601 start time.
            notes: Notes (max 2000).

        Returns:
            Dictionary with created activity details.
        """
        cs = self._get_crop_season(crop_season_id)
        if not cs:
            return {"error": f"CropSeason {crop_season_id} not found"}

        # Validate CropSeason status
        if cs.status in ("HARVESTED", "FAILED", "ABANDONED"):
            return {"error": f"Cannot create activity on a CropSeason with status {cs.status}"}

        # Validate subtypes
        if type == "SPRAYING" and spray_subtype is not None:
            if spray_subtype not in ("PRE_EMERGENCE", "POST_EMERGENCE", "FUNGICIDE_T2", "GENERIC"):
                return {"error": f"Invalid spray_subtype: {spray_subtype}. Must be PRE_EMERGENCE, POST_EMERGENCE, FUNGICIDE_T2, or GENERIC"}
        if type == "FERTILIZING" and fertilizer_subtype is not None:
            if fertilizer_subtype not in ("N_SIDEDRESS", "GENERIC"):
                return {"error": f"Invalid fertilizer_subtype: {fertilizer_subtype}. Must be N_SIDEDRESS or GENERIC"}

        # Validate BBCH stage for activity type
        bbch = cs.bbch_stage if cs.bbch_stage is not None else 0

        # Define BBCH windows for activity types
        bbch_windows = {
            "LAND_PREPARATION": (0, 99),
            "PLANTING": (0, 9),
            "SPRAYING": {
                "PRE_EMERGENCE": (0, 9),
                "POST_EMERGENCE": (10, 19),
                "FUNGICIDE_T2": (37, 39),
                "GENERIC": (0, 99),
            },
            "FERTILIZING": {
                "N_SIDEDRESS": (12, 16),
                "GENERIC": (0, 99),
            },
            "IRRIGATION": (0, 99),
            "SCOUTING": (0, 99),
            "HARVESTING": (80, 99),
            "CULTIVATION": (10, 89),
            "MAINTENANCE": (0, 99),
        }

        if type in bbch_windows:
            window = bbch_windows[type]
            if isinstance(window, dict):
                # Type-specific subtype
                if type == "SPRAYING":
                    sub = spray_subtype or "GENERIC"
                elif type == "FERTILIZING":
                    sub = fertilizer_subtype or "GENERIC"
                else:
                    sub = "GENERIC"
                lo, hi = window.get(sub, (0, 99))
            else:
                lo, hi = window
            if bbch < lo or bbch > hi:
                return {"error": f"Activity type {type} not allowed at BBCH stage {bbch} (allowed: {lo}-{hi})"}

        # REI check: If this is SCOUTING or HARVESTING, check if a SPRAYING activity with REI was recently completed
        if type in ("SCOUTING", "HARVESTING"):
            max_rei = self._get_max_rei_for_crop_season(cs)
            if max_rei > 0:
                last_spray_end = self._get_latest_spray_end(cs)
                if last_spray_end:
                    # If start_datetime not provided, use current_time as a reasonable default
                    rei_start = start_datetime if start_datetime else self.config.current_time
                    # Check if enough time has passed
                    start_dt = self._parse_iso_datetime(rei_start)
                    rei_end = last_spray_end + timedelta(hours=max_rei)
                    if start_dt < rei_end:
                        return {"error": f"REI of {max_rei}h not yet satisfied after last spray (ends at {rei_end.isoformat()})"}

        # Worker validation
        if assigned_worker_id:
            worker = self._get_worker(assigned_worker_id)
            if not worker:
                return {"error": f"Worker {assigned_worker_id} not found"}
            if not worker.active:
                return {"error": f"Worker {assigned_worker_id} is not active"}

            # Check worker hours (max 40 completed hours in past 7 days)
            hours = self._get_worker_hours_last_7_days(assigned_worker_id)
            if hours >= 40:
                return {"error": f"Worker {assigned_worker_id} has {hours} completed hours in the past 7 days (max 40)"}

            # SPRAYING license check is deferred to add_product_to_activity/complete_activity
            # when restricted-use products are actually added to the activity
            pass

        # Equipment validation
        if equipment_id:
            eq = self._get_equipment(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status in ("MAINTENANCE", "BROKEN"):
                return {"error": f"Equipment {equipment_id} is in {eq.status} status"}

            # Check for time conflicts with other activities using proper interval overlap
            # Use current_time as default if no start_datetime provided
            effective_equip_start = start_datetime if start_datetime else self.config.current_time
            conflict = self._check_equipment_time_conflict(equipment_id, effective_equip_start)
            if conflict:
                return {"error": conflict}

        if notes and len(notes) > 2000:
            return {"error": "Notes must be 2000 characters or less"}

        act_id = self._next_id("act_", "activity_counter")
        now = self.config.current_time
        activity = Activity(
            activity_id=act_id,
            crop_season_id=crop_season_id,
            type=type,
            status="PLANNED",
            assigned_worker_id=assigned_worker_id,
            equipment_id=equipment_id,
            start_datetime=start_datetime,
            notes=notes,
            created_at=now,
            updated_at=now,
        )
        self.config.activities[act_id] = activity
        return activity.model_dump()

    @tool
    def update_activity(self, activity_id: str, assigned_worker_id: Optional[str] = None,
                        equipment_id: Optional[str] = None, start_datetime: Optional[str] = None,
                        notes: Optional[str] = None) -> dict:
        """Change activity fields. Once COMPLETED, only notes can change.

        Args:
            activity_id: Activity ID.
            assigned_worker_id: Reassign worker.
            equipment_id: Change equipment.
            start_datetime: Update start time.
            notes: Update notes.

        Returns:
            Dictionary with updated activity details.
        """
        act = self.config.activities.get(activity_id)
        if not act:
            return {"error": f"Activity {activity_id} not found"}

        # If COMPLETED, only notes can change
        if act.status == "COMPLETED":
            if assigned_worker_id is not None or equipment_id is not None or start_datetime is not None:
                return {"error": "Cannot change worker, equipment, or start time on a COMPLETED activity"}
            if notes is not None:
                if len(notes) > 2000:
                    return {"error": "Notes must be 2000 characters or less"}
                act.notes = notes
                act.updated_at = self.config.current_time
            return act.model_dump()

        if assigned_worker_id is not None:
            worker = self._get_worker(assigned_worker_id)
            if not worker:
                return {"error": f"Worker {assigned_worker_id} not found"}
            if not worker.active:
                return {"error": f"Worker {assigned_worker_id} is not active"}

            # Check restricted-use products if this is a SPRAYING activity
            if act.type == "SPRAYING":
                restricted_products = self._get_restricted_products_for_activity(activity_id)
                if restricted_products:
                    if not worker.pesticide_license_number or not worker.pesticide_license_expiry:
                        return {"error": f"Worker {assigned_worker_id} needs a valid pesticide license for restricted-use products"}
                    try:
                        expiry = self._parse_iso_date(worker.pesticide_license_expiry)
                        now = self._parse_iso_date(self.config.current_time)
                        if expiry < now:
                            return {"error": f"Worker {assigned_worker_id}'s pesticide license expired on {worker.pesticide_license_expiry}"}
                    except Exception:
                        pass

            act.assigned_worker_id = assigned_worker_id

        if equipment_id is not None:
            eq = self._get_equipment(equipment_id)
            if not eq:
                return {"error": f"Equipment {equipment_id} not found"}
            if eq.status in ("MAINTENANCE", "BROKEN"):
                return {"error": f"Equipment {equipment_id} is in {eq.status} status"}

            # Check for time conflicts with other activities using proper interval overlap
            effective_start = start_datetime if start_datetime is not None else (act.start_datetime or self.config.current_time)
            conflict = self._check_equipment_time_conflict(equipment_id, effective_start, exclude_activity_id=activity_id)
            if conflict:
                return {"error": conflict}

            act.equipment_id = equipment_id

        if start_datetime is not None:
            # REI check for SCOUTING and HARVESTING activities
            cs = self._get_crop_season(act.crop_season_id)
            if act.type in ("SCOUTING", "HARVESTING") and cs:
                max_rei = self._get_max_rei_for_crop_season(cs)
                if max_rei > 0:
                    last_spray_end = self._get_latest_spray_end(cs)
                    if last_spray_end:
                        new_start = self._parse_iso_datetime(start_datetime)
                        rei_end = last_spray_end + timedelta(hours=max_rei)
                        if new_start < rei_end:
                            return {"error": f"REI of {max_rei}h not yet satisfied after last spray (ends at {rei_end.isoformat()})"}
            act.start_datetime = start_datetime

        if notes is not None:
            if len(notes) > 2000:
                return {"error": "Notes must be 2000 characters or less"}
            act.notes = notes

        act.updated_at = self.config.current_time
        return act.model_dump()

    @tool
    def complete_activity(self, activity_id: str, end_datetime: str,
                          acres_covered: Optional[float] = None) -> dict:
        """Mark activity as COMPLETED, record end_datetime.

        Args:
            activity_id: Activity ID.
            end_datetime: ISO 8601 end time.
            acres_covered: Area treated (optional).

        Returns:
            Dictionary with completed activity details.
        """
        act = self.config.activities.get(activity_id)
        if not act:
            return {"error": f"Activity {activity_id} not found"}

        if act.status == "CANCELLED":
            return {"error": "Cannot complete an activity that is already CANCELLED"}

        if act.status == "COMPLETED":
            return {"error": "Activity is already COMPLETED"}

        if act.status not in ("PLANNED", "IN_PROGRESS"):
            return {"error": f"Cannot complete activity with status {act.status}"}

        act.status = "COMPLETED"
        act.end_datetime = end_datetime
        if acres_covered is not None:
            act.acres_covered = acres_covered
        act.updated_at = self.config.current_time

        cs = self._get_crop_season(act.crop_season_id)

        # REI check for SCOUTING and HARVESTING activities at completion time
        if act.type in ("SCOUTING", "HARVESTING") and cs:
            max_rei = self._get_max_rei_for_crop_season(cs)
            if max_rei > 0:
                last_spray_end = self._get_latest_spray_end(cs)
                if last_spray_end:
                    # Use the activity's start time (or end time if no start) to determine if REI applies.
                    effective_start_str = act.start_datetime if act.start_datetime else end_datetime
                    effective_start = self._parse_iso_datetime(effective_start_str)
                    # Only enforce REI if the activity started after the last spray ended.
                    if effective_start > last_spray_end:
                        rei_end = last_spray_end + timedelta(hours=max_rei)
                        if effective_start < rei_end:
                            return {"error": f"REI of {max_rei}h not yet satisfied after last spray (ends at {rei_end.isoformat()})"}

        # For SPRAYING activities, check worker certification for restricted-use products
        if act.type == "SPRAYING":
            restricted_products = self._get_restricted_products_for_activity(activity_id)
            if restricted_products and act.assigned_worker_id:
                worker = self._get_worker(act.assigned_worker_id)
                if worker:
                    # Check license validity
                    if not worker.pesticide_license_number or not worker.pesticide_license_expiry:
                        return {"error": f"Worker {act.assigned_worker_id} needs a valid pesticide license for restricted-use products"}
                    try:
                        expiry = self._parse_iso_date(worker.pesticide_license_expiry)
                        if expiry < self._parse_iso_date(end_datetime):
                            return {"error": f"Worker {act.assigned_worker_id}'s pesticide license expired on {worker.pesticide_license_expiry}"}
                    except Exception:
                        pass

            # Create ComplianceRecord for each restricted-use product
            for prod in restricted_products:
                # Calculate total amount for this product in this activity
                total_amount = 0.0
                for ap in self.config.activity_products.values():
                    if ap.activity_id == activity_id and ap.product_id == prod.product_id:
                        total_amount += ap.total_amount

                comp_id = self._next_id("comp_", "compliance_counter")
                field = self._get_field(cs.field_id) if cs else None

                # Calculate PHI observed
                phi_observed = None
                phi_compliant = None
                if cs and cs.actual_harvest_date:
                    app_date = self._parse_iso_date(end_datetime.split("T")[0] if "T" in end_datetime else end_datetime)
                    harvest_date = self._parse_iso_date(cs.actual_harvest_date)
                    days_diff = (harvest_date - app_date).days
                    phi_observed = max(0, days_diff)
                    effective_phi = self._get_effective_phi(prod, cs.crop_code)
                    phi_compliant = phi_observed >= effective_phi

                compliance = ComplianceRecord(
                    compliance_id=comp_id,
                    activity_id=activity_id,
                    product_id=prod.product_id,
                    epa_registration_number=prod.epa_registration_number or "",
                    total_amount_applied=total_amount,
                    application_date=end_datetime.split("T")[0] if "T" in end_datetime else end_datetime,
                    field_location=field.name if field else "",
                    applicator_worker_id=act.assigned_worker_id or "",
                    phi_observed_days=phi_observed,
                    phi_compliant=phi_compliant,
                    record_created_date=self.config.current_time.split("T")[0],
                    created_at=self.config.current_time,
                )
                self.config.compliance_records[comp_id] = compliance

        return act.model_dump()

    @tool
    def cancel_activity(self, activity_id: str) -> dict:
        """Set activity status to CANCELLED.

        Args:
            activity_id: Activity ID.

        Returns:
            Dictionary with cancelled activity details.
        """
        act = self.config.activities.get(activity_id)
        if not act:
            return {"error": f"Activity {activity_id} not found"}

        if act.status == "COMPLETED":
            return {"error": "Cannot cancel a COMPLETED activity"}

        if act.status == "CANCELLED":
            return {"error": "Activity is already CANCELLED"}

        if act.status not in ("PLANNED", "IN_PROGRESS"):
            return {"error": f"Cannot cancel activity with status {act.status}"}

        act.status = "CANCELLED"
        act.updated_at = self.config.current_time
        return act.model_dump()

    @tool
    def list_activities(self, crop_season_id: Optional[str] = None, type: Optional[str] = None,
                        status: Optional[str] = None, assigned_worker_id: Optional[str] = None,
                        start_date: Optional[str] = None, end_date: Optional[str] = None) -> dict:
        """List activities with filters.

        Args:
            crop_season_id: Filter by crop season.
            type: Filter by activity type.
            status: Filter by status.
            assigned_worker_id: Filter by worker.
            start_date: Filter by start date (>=).
            end_date: Filter by end date (<=).

        Returns:
            Dictionary with activities list.
        """
        acts = list(self.config.activities.values())
        if crop_season_id:
            acts = [a for a in acts if a.crop_season_id == crop_season_id]
        if type:
            acts = [a for a in acts if a.type == type]
        if status:
            acts = [a for a in acts if a.status == status]
        if assigned_worker_id:
            acts = [a for a in acts if a.assigned_worker_id == assigned_worker_id]
        if start_date:
            sd = self._parse_iso_date(start_date)
            acts = [a for a in acts if a.start_datetime and self._parse_iso_date(a.start_datetime.split("T")[0]) >= sd]
        if end_date:
            ed = self._parse_iso_date(end_date)
            acts = [a for a in acts if a.end_datetime and self._parse_iso_date(a.end_datetime.split("T")[0]) <= ed]
        return {"activities": [a.model_dump() for a in acts]}

    @tool
    def add_product_to_activity(self, activity_id: str, product_id: str,
                                rate_per_acre: float, rate_unit: str,
                                tank_mix_ratio: Optional[float] = None) -> dict:
        """Record a product used in an activity.

        Args:
            activity_id: Activity ID.
            product_id: Product ID.
            rate_per_acre: Application rate.
            rate_unit: Unit of rate.
            tank_mix_ratio: Proportion if tank mixed (optional).

        Returns:
            Dictionary with created ActivityProduct details.
        """
        act = self.config.activities.get(activity_id)
        if not act:
            return {"error": f"Activity {activity_id} not found"}

        if act.status == "COMPLETED":
            return {"error": "Cannot add product to a COMPLETED activity"}

        product = self._get_product(product_id)
        if not product:
            return {"error": f"Product {product_id} not found"}
        if not product.active:
            return {"error": f"Product {product_id} is not active"}

        cs = self._get_crop_season(act.crop_season_id)

        # For SPRAYING, validate PHI and REI
        if act.type == "SPRAYING" and cs:
            # Check worker license for restricted-use products
            if product.restricted_use and act.assigned_worker_id:
                worker = self._get_worker(act.assigned_worker_id)
                if worker:
                    if not worker.pesticide_license_number or not worker.pesticide_license_expiry:
                        return {"error": f"Worker {act.assigned_worker_id} needs a valid pesticide license for restricted-use product {product_id}"}
                    try:
                        expiry = self._parse_iso_date(worker.pesticide_license_expiry)
                        now = self._parse_iso_date(self.config.current_time)
                        if expiry < now:
                            return {"error": f"Worker {act.assigned_worker_id}'s pesticide license expired on {worker.pesticide_license_expiry}"}
                    except Exception:
                        pass

        # For FERTILIZING, validate NPK rate (basic check)
        if act.type == "FERTILIZING":
            if product.category != "FERTILIZER":
                return {"error": f"Product {product_id} is not a fertilizer (category: {product.category})"}

            # Check transitional farm restrictions for synthetic products
            if product.is_synthetic and cs:
                field = self._get_field(cs.field_id)
                if field:
                    farm = self._get_farm(field.farm_id)
                    if farm and farm.production_method == "TRANSITIONAL" and farm.organic_transition_date:
                        transition_date = self._parse_iso_date(farm.organic_transition_date)
                        current_date = self._parse_iso_date(self.config.current_time)
                        years_since_transition = (current_date - transition_date).days / 365.25
                        if years_since_transition < 3:
                            return {"error": f"Cannot use synthetic products on transitional farm (only {years_since_transition:.1f} years since transition started, need 3)"}

        # Validate rate against max rate
        if product.max_rate_per_acre is not None and rate_per_acre > product.max_rate_per_acre:
            return {"error": f"Rate {rate_per_acre} exceeds max allowed rate {product.max_rate_per_acre} for product {product_id}"}

        # Calculate total amount based on acres
        total_amount = rate_per_acre
        if cs:
            field = self._get_field(cs.field_id)
            if field:
                total_amount = rate_per_acre * field.acres

        ap_id = self._next_id("ap_", "activity_product_counter")
        ap = ActivityProduct(
            activity_product_id=ap_id,
            activity_id=activity_id,
            product_id=product_id,
            rate_per_acre=rate_per_acre,
            rate_unit=rate_unit,
            total_amount=total_amount,
            tank_mix_ratio=tank_mix_ratio,
        )
        self.config.activity_products[ap_id] = ap
        return ap.model_dump()

    @tool
    def remove_product_from_activity(self, activity_product_id: str) -> dict:
        """Remove a product record from an activity.

        Args:
            activity_product_id: ActivityProduct ID.

        Returns:
            Dictionary confirming removal.
        """
        ap = self.config.activity_products.get(activity_product_id)
        if not ap:
            return {"error": f"ActivityProduct {activity_product_id} not found"}

        act = self.config.activities.get(ap.activity_id)
        if act and act.status == "COMPLETED":
            return {"error": "Cannot remove product from a COMPLETED activity"}

        del self.config.activity_products[activity_product_id]
        return {"message": f"ActivityProduct {activity_product_id} removed", "activity_product_id": activity_product_id}

    @tool
    def list_products(self, category: Optional[str] = None, manufacturer: Optional[str] = None,
                      restricted_use: Optional[bool] = None) -> dict:
        """List products with filters.

        Args:
            category: Filter by category.
            manufacturer: Filter by manufacturer.
            restricted_use: Filter by RUP flag.

        Returns:
            Dictionary with products list.
        """
        prods = [p for p in self.config.products.values() if p.active]
        if category:
            prods = [p for p in prods if p.category == category]
        if manufacturer:
            prods = [p for p in prods if p.manufacturer.lower() == manufacturer.lower()]
        if restricted_use is not None:
            prods = [p for p in prods if p.restricted_use == restricted_use]
        return {"products": [p.model_dump() for p in prods]}

    @tool
    def delete_product(self, product_id: str) -> dict:
        """Deactivate a product (soft delete). Cannot delete if referenced by any ActivityProduct.

        Args:
            product_id: Product ID.

        Returns:
            Dictionary confirming deactivation or error.
        """
        product = self._get_product(product_id)
        if not product:
            return {"error": f"Product {product_id} not found"}

        # Check if any ActivityProduct references this product
        for ap in self.config.activity_products.values():
            if ap.product_id == product_id:
                return {"error": f"Cannot delete product: it is referenced by ActivityProduct {ap.activity_product_id}"}

        # Soft delete: mark as inactive
        product.active = False
        return {"message": f"Product {product_id} deactivated", "product_id": product_id}

    @tool
    def record_harvest(self, crop_season_id: str, harvest_date: str, yield_amount: float,
                       yield_unit: str, moisture_pct: Optional[float] = None,
                       quality_grade: Optional[str] = None, destination: Optional[str] = None,
                       buyer: Optional[str] = None, price_per_unit: Optional[float] = None) -> dict:
        """Record yield for a CropSeason.

        Args:
            crop_season_id: CropSeason ID.
            harvest_date: ISO date of harvest.
            yield_amount: Quantity harvested.
            yield_unit: Unit of measure.
            moisture_pct: Moisture content (optional).
            quality_grade: Grade (optional).
            destination: STORAGE, SOLD, FEED, SEED (optional).
            buyer: Buyer name (optional).
            price_per_unit: Sale price (optional).

        Returns:
            Dictionary with created HarvestYield record.
        """
        cs = self._get_crop_season(crop_season_id)
        if not cs:
            return {"error": f"CropSeason {crop_season_id} not found"}

        # Only GROWING status can be harvested (must go through PLANTED→GROWING first)
        if cs.status not in ("GROWING",):
            return {"error": f"CropSeason status is {cs.status}, must be GROWING to harvest"}

        # PHI check: Ensure pre-harvest interval has elapsed
        # For each completed SPRAYING activity, compute the safe harvest date
        # as spray_end + max_PHI_of_that_activity; require harvest >= maximum safe date.
        if self._has_spray_products_on_cs(cs):
            latest_safe_date = None
            for act in self.config.activities.values():
                if act.crop_season_id == cs.crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED" and act.end_datetime:
                    spray_end_str = act.end_datetime.split("T")[0] if "T" in act.end_datetime else act.end_datetime
                    spray_end = self._parse_iso_date(spray_end_str)
                    max_phi_this_act = 0
                    for ap in self.config.activity_products.values():
                        if ap.activity_id == act.activity_id:
                            product = self._get_product(ap.product_id)
                            if product:
                                phi = self._get_effective_phi(product, cs.crop_code)
                                if phi > max_phi_this_act:
                                    max_phi_this_act = phi
                    safe_date = spray_end + timedelta(days=max_phi_this_act)
                    if latest_safe_date is None or safe_date > latest_safe_date:
                        latest_safe_date = safe_date
            if latest_safe_date is not None:
                harvest_d = self._parse_iso_date(harvest_date)
                if harvest_d < latest_safe_date:
                    return {"error": f"PHI not satisfied. Earliest safe harvest date: {latest_safe_date.isoformat()}, harvest: {harvest_date}"}

        # Create a harvest activity if one doesn't exist
        harvest_act_id = None
        for act in self.config.activities.values():
            if act.crop_season_id == crop_season_id and act.type == "HARVESTING" and act.status == "COMPLETED":
                harvest_act_id = act.activity_id
                break

        if not harvest_act_id:
            # Create a HARVESTING activity automatically
            act_id = self._next_id("act_", "activity_counter")
            now = self.config.current_time
            harvest_act = Activity(
                activity_id=act_id,
                crop_season_id=crop_season_id,
                type="HARVESTING",
                status="COMPLETED",
                start_datetime=f"{harvest_date}T08:00:00",
                end_datetime=f"{harvest_date}T18:00:00",
                created_at=now,
                updated_at=now,
            )
            self.config.activities[act_id] = harvest_act
            harvest_act_id = act_id

        # Check yield cap per crop (warning only)
        field = self._get_field(cs.field_id)
        yield_warning = None
        if field:
            per_acre = yield_amount / field.acres if field.acres > 0 else 0
            crop_cap = YIELD_CAPS.get(cs.crop_code)
            if crop_cap and per_acre > crop_cap:
                yield_warning = f"Yield per acre ({per_acre:.1f}) exceeds typical cap for {cs.crop_code} ({crop_cap})"

        harv_id = self._next_id("harv_", "harvest_counter")
        harvest = HarvestYield(
            harvest_id=harv_id,
            crop_season_id=crop_season_id,
            activity_id=harvest_act_id,
            harvest_date=harvest_date,
            yield_amount=yield_amount,
            yield_unit=yield_unit,
            moisture_pct=moisture_pct,
            quality_grade=quality_grade,
            destination=destination,
            buyer=buyer,
            price_per_unit=price_per_unit,
        )
        self.config.harvest_yields[harv_id] = harvest

        # Transition CropSeason to HARVESTED
        cs.status = "HARVESTED"
        cs.actual_harvest_date = harvest_date

        # Update all compliance records for this crop season with PHI data
        for act in self.config.activities.values():
            if act.crop_season_id == crop_season_id and act.type == "SPRAYING" and act.status == "COMPLETED":
                for comp in self.config.compliance_records.values():
                    if comp.activity_id == act.activity_id:
                        app_date = self._parse_iso_date(comp.application_date)
                        harvest_d = self._parse_iso_date(harvest_date)
                        days_diff = (harvest_d - app_date).days
                        comp.phi_observed_days = max(0, days_diff)
                        product = self._get_product(comp.product_id)
                        if product:
                            effective_phi = self._get_effective_phi(product, cs.crop_code)
                            comp.phi_compliant = comp.phi_observed_days >= effective_phi

        result = harvest.model_dump()
        if yield_warning:
            result["warning"] = yield_warning
        return result

    @tool
    def get_harvest(self, harvest_id: str) -> dict:
        """Retrieve a harvest record.

        Args:
            harvest_id: Harvest ID.

        Returns:
            Dictionary with harvest details.
        """
        harvest = self.config.harvest_yields.get(harvest_id)
        if not harvest:
            return {"error": f"Harvest {harvest_id} not found"}
        return harvest.model_dump()

    @tool
    def list_harvests(self, crop_season_id: Optional[str] = None, field_id: Optional[str] = None,
                      harvest_date_start: Optional[str] = None,
                      harvest_date_end: Optional[str] = None) -> dict:
        """List harvest records with filters.

        Args:
            crop_season_id: Filter by crop season.
            field_id: Filter by field (via CropSeason).
            harvest_date_start: Start date.
            harvest_date_end: End date.

        Returns:
            Dictionary with harvests list.
        """
        harvests = list(self.config.harvest_yields.values())
        if crop_season_id:
            harvests = [h for h in harvests if h.crop_season_id == crop_season_id]
        if field_id:
            field_cs_ids = {cs.crop_season_id for cs in self.config.crop_seasons.values() if cs.field_id == field_id}
            harvests = [h for h in harvests if h.crop_season_id in field_cs_ids]
        if harvest_date_start:
            sd = self._parse_iso_date(harvest_date_start)
            harvests = [h for h in harvests if self._parse_iso_date(h.harvest_date) >= sd]
        if harvest_date_end:
            ed = self._parse_iso_date(harvest_date_end)
            harvests = [h for h in harvests if self._parse_iso_date(h.harvest_date) <= ed]
        return {"harvests": [h.model_dump() for h in harvests]}

    @tool
    def submit_soil_sample(self, field_id: str, sample_date: str, ph: Optional[float] = None,
                           nitrogen_ppm: Optional[float] = None, phosphorus_ppm: Optional[float] = None,
                           potassium_ppm: Optional[float] = None,
                           organic_matter_pct: Optional[float] = None,
                           cec_meq100g: Optional[float] = None,
                           calcium_ppm: Optional[float] = None,
                           magnesium_ppm: Optional[float] = None,
                           sulfur_ppm: Optional[float] = None,
                           zinc_ppm: Optional[float] = None,
                           manganese_ppm: Optional[float] = None,
                           laboratory: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Submit a soil test result for a field.

        Args:
            field_id: Field ID.
            sample_date: ISO date of sampling.
            ph: pH (optional).
            nitrogen_ppm: N (optional).
            phosphorus_ppm: P (optional).
            potassium_ppm: K (optional).
            organic_matter_pct: OM % (optional).
            cec_meq100g: CEC (optional).
            calcium_ppm: Ca (optional).
            magnesium_ppm: Mg (optional).
            sulfur_ppm: S (optional).
            zinc_ppm: Zn (optional).
            manganese_ppm: Mn (optional).
            laboratory: Lab name (optional).
            notes: Notes (optional).

        Returns:
            Dictionary with created SoilSample details.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        sample_id = self._next_id("soil_", "soil_sample_counter")
        sample = SoilSample(
            sample_id=sample_id,
            field_id=field_id,
            sample_date=sample_date,
            ph=ph,
            nitrogen_ppm=nitrogen_ppm,
            phosphorus_ppm=phosphorus_ppm,
            potassium_ppm=potassium_ppm,
            calcium_ppm=calcium_ppm,
            magnesium_ppm=magnesium_ppm,
            sulfur_ppm=sulfur_ppm,
            zinc_ppm=zinc_ppm,
            manganese_ppm=manganese_ppm,
            organic_matter_pct=organic_matter_pct,
            cec_meq100g=cec_meq100g,
            laboratory=laboratory,
            notes=notes,
        )
        self.config.soil_samples[sample_id] = sample

        # Update field with latest soil data
        if ph is not None:
            field.soil_ph = ph
        if organic_matter_pct is not None:
            field.soil_organic_matter_pct = organic_matter_pct

        return sample.model_dump()

    @tool
    def get_soil_samples(self, field_id: str) -> dict:
        """Retrieve soil test history for a field.

        Args:
            field_id: Field ID.

        Returns:
            Dictionary with latest result summary plus trend.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        samples = [s for s in self.config.soil_samples.values() if s.field_id == field_id]
        samples.sort(key=lambda s: s.sample_date, reverse=True)

        return {
            "field_id": field_id,
            "sample_count": len(samples),
            "latest": samples[0].model_dump() if samples else None,
            "all_samples": [s.model_dump() for s in samples],
        }

    @tool
    def get_fertilizer_recommendation(self, field_id: str, crop_code: str,
                                      expected_yield: float) -> dict:
        """Given a field and upcoming crop, returns N-P-K recommendation.

        Args:
            field_id: Field ID.
            crop_code: Target crop code.
            expected_yield: Expected yield per acre.

        Returns:
            Dictionary with N-P-K recommendation and soil sample info.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        crop = self._get_crop(crop_code)
        if not crop:
            return {"error": f"Crop {crop_code} not found"}

        # Get the most recent soil sample
        latest_sample = None
        for s in self.config.soil_samples.values():
            if s.field_id == field_id:
                if latest_sample is None or s.sample_date > latest_sample.sample_date:
                    latest_sample = s

        # Check if latest sample is older than 3 years
        sample_age_warning = None
        if latest_sample:
            current_date = self._parse_iso_date(self.config.current_time)
            sample_date = self._parse_iso_date(latest_sample.sample_date)
            years_diff = (current_date - sample_date).days / 365.25
            if years_diff > 3:
                sample_age_warning = f"Latest soil sample is {years_diff:.1f} years old (older than 3 years)"
        else:
            sample_age_warning = "No soil samples found for this field"

        # Simple N-P-K recommendation based on crop nitrogen need and expected yield
        n_multipliers = {"LOW": 0.8, "MEDIUM": 1.0, "HIGH": 1.2}
        n_mult = n_multipliers.get(crop.nitrogen_need, 1.0)

        # Base recommendations (lbs/acre)
        base_n = 150 * n_mult
        base_p = 60
        base_k = 80

        # Adjust for expected yield
        yield_factor = expected_yield / 100.0 if expected_yield > 0 else 1.0

        result = {
            "field_id": field_id,
            "crop_code": crop_code,
            "expected_yield": expected_yield,
            "recommendation": {
                "nitrogen_lbs_per_acre": round(base_n * yield_factor, 1),
                "phosphorus_lbs_per_acre": round(base_p * yield_factor, 1),
                "potassium_lbs_per_acre": round(base_k * yield_factor, 1),
            },
            "latest_soil_sample": latest_sample.model_dump() if latest_sample else None,
            "warning": sample_age_warning,
        }
        return result

    @tool
    def register_equipment(self, farm_id: str, name: str, type: str, make: str, model: str,
                           year: Optional[int] = None, tank_capacity_gallons: Optional[float] = None,
                           working_width_feet: Optional[float] = None,
                           horsepower: Optional[int] = None) -> dict:
        """Add equipment to farm.

        Args:
            farm_id: Owning farm.
            name: Equipment name (unique per farm).
            type: Equipment type.
            make: Manufacturer.
            model: Model.
            year: Model year.
            tank_capacity_gallons: Sprayer capacity.
            working_width_feet: Implement width.
            horsepower: Engine power.

        Returns:
            Dictionary with created equipment details.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        # Check name uniqueness per farm
        for eq in self.config.equipment.values():
            if eq.farm_id == farm_id and eq.name.lower() == name.lower():
                return {"error": f"Equipment name '{name}' already exists on farm {farm_id}"}

        eq_id = self._next_id("eq_", "equipment_counter")
        equipment = Equipment(
            equipment_id=eq_id,
            farm_id=farm_id,
            name=name,
            type=type,
            make=make,
            model=model,
            year=year,
            tank_capacity_gallons=tank_capacity_gallons,
            working_width_feet=working_width_feet,
            horsepower=horsepower,
            created_at=self.config.current_time,
        )
        self.config.equipment[eq_id] = equipment
        return equipment.model_dump()

    @tool
    def update_equipment_status(self, equipment_id: str, status: str) -> dict:
        """Set equipment status.

        Args:
            equipment_id: Equipment ID.
            status: OPERATIONAL, MAINTENANCE, BROKEN, or RETIRED.

        Returns:
            Dictionary with updated equipment details.
        """
        eq = self._get_equipment(equipment_id)
        if not eq:
            return {"error": f"Equipment {equipment_id} not found"}

        if status == "BROKEN":
            # Check no active activity uses this equipment
            for act in self.config.activities.values():
                if act.equipment_id == equipment_id and act.status in ("PLANNED", "IN_PROGRESS"):
                    return {"error": f"Equipment is in use by active activity {act.activity_id}"}

        eq.status = status
        return eq.model_dump()

    @tool
    def list_equipment(self, farm_id: Optional[str] = None, type: Optional[str] = None,
                       status: Optional[str] = None) -> dict:
        """List equipment with filters.

        Args:
            farm_id: Filter by farm.
            type: Filter by type.
            status: Filter by status.

        Returns:
            Dictionary with equipment list.
        """
        eq_list = list(self.config.equipment.values())
        if farm_id:
            eq_list = [e for e in eq_list if e.farm_id == farm_id]
        if type:
            eq_list = [e for e in eq_list if e.type == type]
        if status:
            eq_list = [e for e in eq_list if e.status == status]
        return {"equipment": [e.model_dump() for e in eq_list]}

    @tool
    def add_worker(self, farm_id: str, first_name: str, last_name: str, role: str,
                   pesticide_license_number: Optional[str] = None,
                   pesticide_license_expiry: Optional[str] = None,
                   phone: Optional[str] = None, email: Optional[str] = None) -> dict:
        """Add a worker to a farm.

        Args:
            farm_id: Employing farm.
            first_name: First name.
            last_name: Last name.
            role: Role (FARMER, MANAGER, OPERATOR, AGRO, LABOR, CONTRACTOR).
            pesticide_license_number: Lic number (optional).
            pesticide_license_expiry: ISO date (optional).
            phone: Phone (optional).
            email: Email (optional).

        Returns:
            Dictionary with created worker details.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        wkr_id = self._next_id("wkr_", "worker_counter")
        worker = Worker(
            worker_id=wkr_id,
            farm_id=farm_id,
            first_name=first_name,
            last_name=last_name,
            role=role,
            pesticide_license_number=pesticide_license_number,
            pesticide_license_expiry=pesticide_license_expiry,
            phone=phone,
            email=email,
        )
        self.config.workers[wkr_id] = worker
        return worker.model_dump()

    @tool
    def update_worker(self, worker_id: str, first_name: Optional[str] = None,
                      last_name: Optional[str] = None, role: Optional[str] = None,
                      pesticide_license_number: Optional[str] = None,
                      pesticide_license_expiry: Optional[str] = None,
                      phone: Optional[str] = None, email: Optional[str] = None,
                      active: Optional[bool] = None) -> dict:
        """Update worker info and license.

        Args:
            worker_id: Worker ID.
            first_name: Update first name.
            last_name: Update last name.
            role: Update role.
            pesticide_license_number: Update license.
            pesticide_license_expiry: Update expiry date.
            phone: Update phone.
            email: Update email.
            active: Set active/inactive.

        Returns:
            Dictionary with updated worker details.
        """
        worker = self._get_worker(worker_id)
        if not worker:
            return {"error": f"Worker {worker_id} not found"}

        if first_name is not None:
            worker.first_name = first_name
        if last_name is not None:
            worker.last_name = last_name
        if role is not None:
            worker.role = role
        if pesticide_license_number is not None:
            worker.pesticide_license_number = pesticide_license_number
        if pesticide_license_expiry is not None:
            worker.pesticide_license_expiry = pesticide_license_expiry
        if phone is not None:
            worker.phone = phone
        if email is not None:
            worker.email = email
        if active is not None:
            worker.active = active
        return worker.model_dump()

    @tool
    def list_workers(self, farm_id: Optional[str] = None, role: Optional[str] = None,
                     active: Optional[bool] = None) -> dict:
        """List workers with filters.

        Args:
            farm_id: Filter by farm.
            role: Filter by role.
            active: Filter by active status.

        Returns:
            Dictionary with workers list.
        """
        workers = list(self.config.workers.values())
        if farm_id:
            workers = [w for w in workers if w.farm_id == farm_id]
        if role:
            workers = [w for w in workers if w.role == role]
        if active is not None:
            workers = [w for w in workers if w.active == active]
        return {"workers": [w.model_dump() for w in workers]}

    @tool
    def get_compliance_record(self, compliance_id: str) -> dict:
        """Retrieve a compliance record by ID.

        Args:
            compliance_id: Compliance record ID.

        Returns:
            Dictionary with compliance record details.
        """
        comp = self.config.compliance_records.get(compliance_id)
        if not comp:
            return {"error": f"ComplianceRecord {compliance_id} not found"}
        return comp.model_dump()

    @tool
    def list_compliance_records(self, farm_id: Optional[str] = None, worker_id: Optional[str] = None,
                                start_date: Optional[str] = None, end_date: Optional[str] = None,
                                phi_compliant: Optional[bool] = None) -> dict:
        """List compliance records with filters.

        Args:
            farm_id: Filter by farm (via activity).
            worker_id: Filter by applicator.
            start_date: Application start date.
            end_date: Application end date.
            phi_compliant: Filter by compliance status.

        Returns:
            Dictionary with compliance records list.
        """
        comps = list(self.config.compliance_records.values())

        if farm_id:
            # Get activity IDs for this farm
            farm_field_ids = {fid for fid, f in self.config.fields.items() if f.farm_id == farm_id}
            farm_cs_ids = {cs.crop_season_id for cs in self.config.crop_seasons.values() if cs.field_id in farm_field_ids}
            farm_act_ids = {a.activity_id for a in self.config.activities.values() if a.crop_season_id in farm_cs_ids}
            comps = [c for c in comps if c.activity_id in farm_act_ids]

        if worker_id:
            comps = [c for c in comps if c.applicator_worker_id == worker_id]
        if start_date:
            sd = self._parse_iso_date(start_date)
            comps = [c for c in comps if self._parse_iso_date(c.application_date) >= sd]
        if end_date:
            ed = self._parse_iso_date(end_date)
            comps = [c for c in comps if self._parse_iso_date(c.application_date) <= ed]
        if phi_compliant is not None:
            comps = [c for c in comps if c.phi_compliant == phi_compliant]

        return {"compliance_records": [c.model_dump() for c in comps]}

    @tool
    def generate_compliance_report(self, farm_id: str, start_date: str, end_date: str) -> dict:
        """Generate summary of RUP applications for a date range.

        Args:
            farm_id: Farm ID.
            start_date: Start of date range.
            end_date: End of date range.

        Returns:
            Dictionary with compliance report.
        """
        farm = self._get_farm(farm_id)
        if not farm:
            return {"error": f"Farm {farm_id} not found"}

        sd = self._parse_iso_date(start_date)
        ed = self._parse_iso_date(end_date)

        # Get compliance records on this farm within date range
        farm_field_ids = {fid for fid, f in self.config.fields.items() if f.farm_id == farm_id}
        farm_cs_ids = {cs.crop_season_id for cs in self.config.crop_seasons.values() if cs.field_id in farm_field_ids}
        farm_act_ids = {a.activity_id for a in self.config.activities.values() if a.crop_season_id in farm_cs_ids}

        records = []
        late_records = []
        for comp in self.config.compliance_records.values():
            if comp.activity_id not in farm_act_ids:
                continue
            app_date = self._parse_iso_date(comp.application_date)
            if app_date < sd or app_date > ed:
                continue

            record_dict = comp.model_dump()

            # Check if record was created within 14 days of application
            created_date = self._parse_iso_date(comp.record_created_date)
            days_diff = (created_date - app_date).days
            is_late = days_diff > 14
            record_dict["days_to_record"] = days_diff
            record_dict["is_late"] = is_late
            if is_late:
                record_dict["flag"] = "late record"
                late_records.append(record_dict)

            records.append(record_dict)

        return {
            "farm_id": farm_id,
            "date_range": {"start": start_date, "end": end_date},
            "total_records": len(records),
            "late_records": len(late_records),
            "records": records,
            "late_record_details": late_records,
        }

    @tool
    def create_rotation_plan(self, field_id: str, sequence: List[str], plan_years: int) -> dict:
        """Define a multi-year rotation sequence for a field.

        Args:
            field_id: Field ID.
            sequence: Ordered list of crop_codes (min 2).
            plan_years: Number of years in cycle.

        Returns:
            Dictionary with created rotation plan details.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        if len(sequence) < 2:
            return {"error": "Rotation sequence must have at least 2 crops"}

        # Validate all crops exist
        for crop_code in sequence:
            if not self._get_crop(crop_code):
                return {"error": f"Crop {crop_code} not found"}

        rot_id = self._next_id("rot_", "rotation_counter")
        plan = CropRotationPlan(
            rotation_id=rot_id,
            field_id=field_id,
            plan_years=plan_years,
            sequence=sequence,
            current_position=0,
            active=True,
        )
        self.config.rotation_plans[rot_id] = plan
        return plan.model_dump()

    @tool
    def get_rotation_plan(self, rotation_id: str) -> dict:
        """Retrieve rotation plan with current position and upcoming crops.

        Args:
            rotation_id: Rotation plan ID.

        Returns:
            Dictionary with rotation plan details.
        """
        plan = self.config.rotation_plans.get(rotation_id)
        if not plan:
            return {"error": f"RotationPlan {rotation_id} not found"}

        result = plan.model_dump()
        # Add upcoming crops info
        seq = plan.sequence
        pos = plan.current_position
        upcoming = []
        for i in range(len(seq)):
            idx = (pos + i) % len(seq)
            upcoming.append({
                "position": i,
                "crop_code": seq[idx],
                "crop_name": self._get_crop(seq[idx]).name if self._get_crop(seq[idx]) else seq[idx],
            })
        result["upcoming_crops"] = upcoming
        return result

    @tool
    def update_rotation_plan(self, rotation_id: str, sequence: Optional[List[str]] = None,
                             plan_years: Optional[int] = None) -> dict:
        """Change rotation sequence.

        Args:
            rotation_id: Rotation plan ID.
            sequence: New ordered list of crop_codes.
            plan_years: New cycle years.

        Returns:
            Dictionary with updated rotation plan details.
        """
        plan = self.config.rotation_plans.get(rotation_id)
        if not plan:
            return {"error": f"RotationPlan {rotation_id} not found"}

        # Check if current season planting already committed
        for cs in self.config.crop_seasons.values():
            if cs.field_id == plan.field_id and cs.status not in ("HARVESTED", "FAILED", "ABANDONED"):
                return {"error": "Cannot change rotation plan while current season crop is planted"}

        if sequence is not None:
            if len(sequence) < 2:
                return {"error": "Rotation sequence must have at least 2 crops"}
            for crop_code in sequence:
                if not self._get_crop(crop_code):
                    return {"error": f"Crop {crop_code} not found"}
            plan.sequence = sequence
            plan.current_position = 0

        if plan_years is not None:
            plan.plan_years = plan_years

        return plan.model_dump()

    @tool
    def update_bbch_stage(self, crop_season_id: str, bbch_stage: int) -> dict:
        """Manually update a CropSeason's BBCH stage.

        Args:
            crop_season_id: CropSeason ID.
            bbch_stage: New BBCH stage (0-99).

        Returns:
            Dictionary with updated CropSeason details.
        """
        cs = self._get_crop_season(crop_season_id)
        if not cs:
            return {"error": f"CropSeason {crop_season_id} not found"}

        if bbch_stage < 0 or bbch_stage > 99:
            return {"error": "BBCH stage must be between 0 and 99"}

        cs.bbch_stage = bbch_stage
        cs.bbch_updated_at = self.config.current_time
        return cs.model_dump()

    @tool
    def get_growth_stage_info(self, crop_code: str, bbch_stage: int) -> dict:
        """Return BBCH stage name/description for a given crop and stage number.

        Args:
            crop_code: Crop code.
            bbch_stage: BBCH stage number (0-99).

        Returns:
            Dictionary with stage info.
        """
        crop = self._get_crop(crop_code)
        if not crop:
            return {"error": f"Crop {crop_code} not found"}

        if bbch_stage < 0 or bbch_stage > 99:
            return {"error": "BBCH stage must be between 0 and 99"}

        stages = {
            (0, 9): "Germination / emergence",
            (10, 19): "Leaf development",
            (20, 29): "Tillering / branching",
            (30, 39): "Stem elongation / rosette growth",
            (40, 49): "Booting / heading",
            (50, 59): "Inflorescence emergence",
            (60, 69): "Flowering",
            (70, 79): "Fruit development",
            (80, 89): "Ripening",
            (90, 99): "Senescence / harvest maturity",
        }

        description = "Unknown"
        for (lo, hi), desc in stages.items():
            if lo <= bbch_stage <= hi:
                description = desc
                break

        return {
            "crop_code": crop_code,
            "crop_name": crop.name,
            "bbch_stage": bbch_stage,
            "description": description,
        }

    @tool
    def get_field_dashboard(self, field_id: str) -> dict:
        """Overview of a field.

        Args:
            field_id: Field ID.

        Returns:
            Dictionary with field overview.
        """
        field = self._get_field(field_id)
        if not field:
            return {"error": f"Field {field_id} not found"}

        # Current crop season (latest non-terminal)
        current_cs = None
        for cs in self.config.crop_seasons.values():
            if cs.field_id == field_id and cs.status not in ("HARVESTED", "FAILED", "ABANDONED"):
                if current_cs is None or cs.created_at > current_cs.created_at:
                    current_cs = cs

        # Days since planting
        days_since_planting = None
        if current_cs and current_cs.planting_date:
            plant_date = self._parse_iso_date(current_cs.planting_date)
            current_date = self._parse_iso_date(self.config.current_time)
            days_since_planting = (current_date - plant_date).days

        # Upcoming activities
        upcoming_activities = []
        if current_cs:
            upcoming_activities = [
                a for a in self.config.activities.values()
                if a.crop_season_id == current_cs.crop_season_id and a.status in ("PLANNED", "IN_PROGRESS")
            ]

        # Latest soil sample
        latest_soil = None
        for s in self.config.soil_samples.values():
            if s.field_id == field_id:
                if latest_soil is None or s.sample_date > latest_soil.sample_date:
                    latest_soil = s

        # Rotation plan
        rotation = None
        for rot in self.config.rotation_plans.values():
            if rot.field_id == field_id and rot.active:
                rotation = rot
                break

        result = {
            "field": field.model_dump(),
            "current_crop_season": current_cs.model_dump() if current_cs else None,
            "days_since_planting": days_since_planting,
            "upcoming_activities": [a.model_dump() for a in upcoming_activities],
            "latest_soil_sample": latest_soil.model_dump() if latest_soil else None,
            "rotation_plan": {
                "rotation_id": rotation.rotation_id,
                "sequence": rotation.sequence,
                "current_position": rotation.current_position,
                "next_crop": rotation.sequence[rotation.current_position] if rotation else None,
            } if rotation else None,
        }
        return result

    @tool
    def get_season_summary(self, season_id: str) -> dict:
        """Season totals: planted acres by crop, completed activities, total harvest by crop, cost summary.

        Args:
            season_id: Season ID.

        Returns:
            Dictionary with season summary.
        """
        season = self._get_season(season_id)
        if not season:
            return {"error": f"Season {season_id} not found"}

        crop_seasons = [cs for cs in self.config.crop_seasons.values() if cs.season_id == season_id]
        activities = [a for a in self.config.activities.values() if a.crop_season_id in {cs.crop_season_id for cs in crop_seasons}]
        harvests = [h for h in self.config.harvest_yields.values() if h.crop_season_id in {cs.crop_season_id for cs in crop_seasons}]

        # Planted acres by crop
        planted_by_crop = {}
        for cs in crop_seasons:
            field = self._get_field(cs.field_id)
            acres = field.acres if field else 0
            if cs.crop_code not in planted_by_crop:
                planted_by_crop[cs.crop_code] = 0.0
            planted_by_crop[cs.crop_code] += acres

        # Completed activities by type
        completed_by_type = {}
        for a in activities:
            if a.status == "COMPLETED":
                if a.type not in completed_by_type:
                    completed_by_type[a.type] = 0
                completed_by_type[a.type] += 1

        # Total harvest by crop
        harvest_by_crop = {}
        for h in harvests:
            cs = self._get_crop_season(h.crop_season_id)
            crop_code = cs.crop_code if cs else "unknown"
            if crop_code not in harvest_by_crop:
                harvest_by_crop[crop_code] = 0.0
            harvest_by_crop[crop_code] += h.yield_amount

        result = {
            "season": season.model_dump(),
            "crop_season_count": len(crop_seasons),
            "activity_count": len(activities),
            "harvest_count": len(harvests),
            "planted_acres_by_crop": planted_by_crop,
            "completed_activities_by_type": completed_by_type,
            "total_harvest_by_crop": harvest_by_crop,
        }
        return result


TOOL_CLASS = CropCycle