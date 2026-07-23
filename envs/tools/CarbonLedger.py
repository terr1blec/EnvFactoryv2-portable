"""
CarbonLedger — Carbon Accounting & ESG Management Platform
===========================================================
Domain: environment
Modeled on Climatiq, emissions.dev, WattTime, and CarbonRegistry APIs.
Aligned with GHG Protocol Corporate Standard and SBTi Corporate Net-Zero Standard.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
from datetime import datetime

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 Models
# ---------------------------------------------------------------------------

class Organization(BaseModel):
    """Root entity representing a company or reporting entity conducting GHG accounting."""
    org_id: str = Field(..., description="Unique organization identifier, auto-generated with prefix 'org_'.")
    name: str = Field(..., description="Legal entity name, 1-255 chars, unique across all organizations.")
    industry: Optional[str] = Field(default=None, description="Industry classification from reference list (nullable).")
    reporting_year: Optional[str] = Field(default=None, description="End date of current reporting period (ISO date YYYY-MM-DD).")
    base_year: Optional[int] = Field(default=None, ge=2000, le=2029, description="GHG inventory base year (2000-2029).")
    organizational_boundary: str = Field(default="operational_control", pattern=r"^(equity_share|financial_control|operational_control)$", description="Consolidation approach per GHG Protocol.")
    currency: str = Field(default="USD", description="ISO 4217 reporting currency.")
    created_at: str = Field(default="", description="ISO 8601 timestamp, set automatically on creation.")


class Facility(BaseModel):
    """Physical site or operational unit where emissions occur."""
    facility_id: str = Field(..., description="Unique facility identifier, auto-generated with prefix 'fac_'.")
    org_id: str = Field(..., description="Foreign key to the parent Organization.")
    name: str = Field(..., description="Facility name, 1-200 chars, unique per organization.")
    country: str = Field(..., description="ISO 3166-1 alpha-2 country code.")
    facility_type: str = Field(default="office", pattern=r"^(office|factory|warehouse|retail|data_center|fleet|other)$", description="Facility classification.")
    square_meters: Optional[float] = Field(default=None, ge=0, description="Facility floor area in square meters.")
    status: str = Field(default="active", pattern=r"^(active|inactive|sold|closed)$", description="Operational status.")
    created_at: str = Field(default="", description="ISO 8601 timestamp, set automatically on creation.")


class EmissionSource(BaseModel):
    """Specific emission source category at a facility."""
    source_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'src_'.")
    facility_id: str = Field(..., description="Foreign key to parent Facility.")
    source_type: str = Field(..., pattern=r"^(stationary_combustion|mobile_combustion|process_emission|fugitive_emission|purchased_electricity|purchased_steam|purchased_heating|purchased_cooling)$", description="Source category type.")
    scope: str = Field(..., pattern=r"^[123]$", description="GHG Protocol scope computed from source_type.")
    name: str = Field(..., description="Descriptive name, 1-200 chars.")
    fuel_type: Optional[str] = Field(default=None, description="Fuel type if stationary/mobile combustion (nullable).")
    equipment_type: Optional[str] = Field(default=None, description="Specific equipment model (nullable).")
    is_active: bool = Field(default=True, description="Whether source is currently contributing.")
    created_at: str = Field(default="", description="ISO 8601 timestamp, set automatically on creation.")


class EmissionFactor(BaseModel):
    """Lookup data for converting activity data into CO₂e."""
    factor_id: str = Field(..., description="Unique identifier, auto-generated.")
    activity_id: str = Field(..., description="Machine-readable activity identifier (1-100 chars).")
    name: str = Field(..., description="Human-readable factor name (1-500 chars).")
    category: str = Field(..., description="Activity category (e.g., 'Electricity', 'Fuel', 'Freight').")
    sector: str = Field(..., description="Economic sector.")
    source: str = Field(..., description="Data source organization (e.g., 'DEFRA', 'EPA').")
    source_dataset: Optional[str] = Field(default=None, description="Specific dataset name.")
    year: int = Field(..., ge=1990, le=2029, description="Publication/relevance year.")
    region: str = Field(default="GLOBAL", description="Geographic applicability.")
    co2e_per_unit: float = Field(..., ge=0, description="kg CO₂e per unit of activity.")
    unit_type: str = Field(..., pattern=r"^(weight|energy|volume|money|distance|count|area)$", description="Type of activity unit.")
    unit: str = Field(..., description="Specific activity unit (e.g., 'kWh', 'kg', 'liter', 'km', 'tonne_km').")
    scope: str = Field(..., description="GHG Protocol scope(s) this factor applies to (e.g., '1', '2', '3.4').")
    source_lca_activity: Optional[str] = Field(default=None, description="Lifecycle stage (e.g., 'well_to_tank', 'tank_to_wheel').")
    calculation_method: str = Field(default="ar6", pattern=r"^(ar4|ar5|ar6)$", description="IPCC GWP methodology version.")
    data_quality_flags: List[str] = Field(default=[], description="Data quality flags (max 5 items).")
    is_active: bool = Field(default=True, description="Whether factor is current and can be used in estimates.")


class EmissionInventory(BaseModel):
    """Reporting-period-specific collection of all emission estimates for an organization."""
    inventory_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'inv_'.")
    org_id: str = Field(..., description="Foreign key to the reporting Organization.")
    reporting_year: int = Field(..., ge=2000, le=2029, description="Calendar/fiscal year of inventory.")
    status: str = Field(default="draft", pattern=r"^(draft|in_review|locked|verified|archived)$", description="Lifecycle state.")
    total_scope_1: float = Field(default=0.0, ge=0, description="Sum of all Scope 1 estimates (kg CO₂e).")
    total_scope_2_location: float = Field(default=0.0, ge=0, description="Scope 2 location-based total.")
    total_scope_2_market: float = Field(default=0.0, ge=0, description="Scope 2 market-based total.")
    total_scope_3: float = Field(default=0.0, ge=0, description="Sum of all Scope 3 estimates.")
    base_year_inventory_id: Optional[str] = Field(default=None, description="Reference inventory for tracking changes.")
    locked_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when inventory was locked.")
    verified_by: Optional[str] = Field(default=None, description="Third-party verifier name.")
    notes: str = Field(default="", description="Inventory notes (max 5000 chars).")
    created_at: str = Field(default="", description="ISO 8601 timestamp, set automatically on creation.")
    has_estimates: bool = Field(default=False, description="Whether the inventory has at least one estimate.")


class EmissionEstimate(BaseModel):
    """A single calculated result converting activity data to CO₂e using a specific emission factor."""
    estimate_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'est_'.")
    inventory_id: str = Field(..., description="Foreign key to parent EmissionInventory.")
    facility_id: str = Field(..., description="Foreign key to source Facility.")
    source_id: Optional[str] = Field(default=None, description="Foreign key to EmissionSource (nullable).")
    factor_id: str = Field(..., description="Foreign key to EmissionFactor used.")
    scope: str = Field(..., pattern=r"^[123]$", description="GHG Protocol scope.")
    scope_3_category: Optional[int] = Field(default=None, ge=1, le=15, description="Scope 3 category number (1-15).")
    activity_data_value: float = Field(..., ge=0, description="Activity quantity.")
    activity_data_unit: str = Field(..., description="Unit of activity (e.g., 'kWh', 'kg', 'km', 'liter').")
    co2e_kg: float = Field(..., ge=0, description="Result in kg CO₂e: activity_value × factor.co2e_per_unit.")
    calculation_method: str = Field(..., pattern=r"^(ar4|ar5|ar6)$", description="IPCC method used.")
    data_quality: str = Field(default="estimated", pattern=r"^(measured|estimated|supplier_specific|spend_based|extrapolated)$", description="Data quality tier.")
    effective_date: str = Field(..., description="ISO 8601 date when the activity occurred.")
    created_at: str = Field(default="", description="ISO 8601 timestamp when estimate was calculated.")


class GridRegion(BaseModel):
    """Represents an electricity grid balancing authority or region for Scope 2 location-based emissions."""
    region_code: str = Field(..., description="Grid region identifier (3-20 chars, unique).")
    region_name: str = Field(..., description="Human-readable name (1-200 chars).")
    country: str = Field(..., description="ISO 3166-1 alpha-2 country code.")
    grid_intensity_gco2_per_kwh: float = Field(..., ge=0, description="Average grid carbon intensity in g CO₂e/kWh.")
    marginal_intensity_gco2_per_kwh: Optional[float] = Field(default=None, ge=0, description="Marginal operating emissions rate (MOER).")
    data_source: str = Field(..., pattern=r"^(ember|epa_egrid|watt_time|defra|IEA)$", description="Source of intensity data.")
    data_year: int = Field(..., description="Year of the intensity data.")
    is_clean_grid: bool = Field(default=False, description="Whether grid intensity < 100 gCO₂/kWh.")


class ReductionTarget(BaseModel):
    """A science-based emissions reduction target aligned with SBTi methodology."""
    target_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'tgt_'.")
    org_id: str = Field(..., description="Foreign key to the Organization setting the target.")
    target_type: str = Field(..., pattern=r"^(near_term|net_zero)$", description="SBTi target classification.")
    scope_coverage: List[str] = Field(..., description="List of scopes covered: at least one of 'scope_1', 'scope_2', 'scope_3'.")
    base_year: int = Field(..., description="Reference year for reduction.")
    base_year_emissions_kg: float = Field(..., ge=0, description="Total emissions in base year for covered scopes.")
    target_year: int = Field(..., description="Year target must be achieved.")
    reduction_pct: float = Field(..., ge=0, le=100, description="Required reduction percentage.")
    target_type_method: str = Field(default="absolute", pattern=r"^(absolute|intensity|supplier_engagement|renewable_energy)$", description="Target-setting method per SBTi.")
    intensity_metric: Optional[str] = Field(default=None, description="Intensity metric if method is 'intensity'.")
    intensity_base_value: Optional[float] = Field(default=None, description="Baseline intensity.")
    intensity_target_value: Optional[float] = Field(default=None, description="Target intensity.")
    status: str = Field(default="committed", pattern=r"^(committed|submitted|validated|active|achieved|expired)$", description="Lifecycle status.")
    validation_body: Optional[str] = Field(default=None, description="SBTi or other validation body.")
    validation_date: Optional[str] = Field(default=None, description="ISO 8601 date when validated.")
    progress_pct: float = Field(default=0.0, ge=0, le=100, description="Progress toward target.")
    notes: str = Field(default="", description="Target notes (max 2000 chars).")


class CarbonCredit(BaseModel):
    """Represents a verified carbon offset credit from a registry."""
    credit_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'crd_'.")
    org_id: str = Field(..., description="Foreign key to the current holder Organization.")
    serial_number: str = Field(..., description="Registry serial number (1-100 chars, unique).")
    registry: str = Field(..., pattern=r"^(verra_vcs|gold_standard|acr|car|art|isometric)$", description="Issuing registry.")
    project_id: Optional[str] = Field(default=None, description="Registry project ID.")
    project_name: str = Field(..., description="Project name (1-500 chars).")
    project_type: str = Field(..., pattern=r"^(renewable_energy|forestry|methane_capture|energy_efficiency|blue_carbon|technology_removal|soil_carbon|other)$", description="Project type.")
    vintage_year: int = Field(..., ge=2000, le=2029, description="Year credits were generated.")
    quantity: float = Field(..., ge=0, description="Tonnes CO₂e.")
    unit: str = Field(default="tCO2e", description="Unit of measure.")
    certification_standard: Optional[str] = Field(default=None, description="Additional certification.")
    status: str = Field(default="held", pattern=r"^(issued|held|transferred|retired|cancelled)$", description="Current lifecycle state.")
    acquisition_date: Optional[str] = Field(default=None, description="ISO 8601 date when acquired.")
    retirement_date: Optional[str] = Field(default=None, description="ISO 8601 date when retired.")
    retirement_reason: Optional[str] = Field(default=None, description="Reason for retirement.")
    retirement_beneficiary: Optional[str] = Field(default=None, description="Entity on whose behalf retired.")
    cost_per_tonne: Optional[float] = Field(default=None, ge=0, description="Cost per tonne in reporting currency.")
    currency: str = Field(default="USD", description="ISO 4217 currency of cost.")
    notes: str = Field(default="", description="Additional notes (max 2000 chars).")


class ComplianceReport(BaseModel):
    """A generated report summarizing emissions for disclosure to regulators or frameworks."""
    report_id: str = Field(..., description="Unique identifier, auto-generated with prefix 'rpt_'.")
    org_id: str = Field(..., description="Foreign key to the reporting Organization.")
    inventory_id: str = Field(..., description="Foreign key to source EmissionInventory.")
    framework: str = Field(..., pattern=r"^(ghg_protocol|csrd_esrs|cdp|tcfd|sec|sbti_progress)$", description="Reporting framework.")
    title: str = Field(..., description="Report title (1-500 chars).")
    status: str = Field(default="draft", pattern=r"^(draft|generated|reviewed|finalized|submitted)$", description="Report lifecycle.")
    total_scope_1_kg: float = Field(default=0.0, ge=0, description="Scope 1 total.")
    total_scope_2_location_kg: float = Field(default=0.0, ge=0, description="Scope 2 location-based total.")
    total_scope_2_market_kg: float = Field(default=0.0, ge=0, description="Scope 2 market-based total.")
    total_scope_3_kg: float = Field(default=0.0, ge=0, description="Scope 3 total.")
    total_gross_kg: float = Field(default=0.0, ge=0, description="Gross total: sum of scopes.")
    offsets_kg: float = Field(default=0.0, ge=0, description="Offset amount claimed from retired credits.")
    net_kg: float = Field(default=0.0, ge=0, description="Net total: gross - offsets.")
    scope_3_breakdown: Dict[str, float] = Field(default={}, description="Per-category scope 3 totals.")
    year_over_year_change_pct: Optional[float] = Field(default=None, description="Change from prior year.")
    assurance_type: str = Field(default="none", pattern=r"^(limited|reasonable|none)$", description="Assurance level.")
    generated_at: str = Field(default="", description="ISO 8601 timestamp of generation.")
    uncertainty_notes: List[str] = Field(default=[], description="Data quality uncertainty notes.")


class GridHistoricalDataPoint(BaseModel):
    """A time-series datapoint of grid carbon intensity for location-based Scope 2 calculations."""
    datapoint_id: str = Field(..., description="Unique identifier, auto-generated.")
    region_code: str = Field(..., description="Foreign key to GridRegion.")
    timestamp: str = Field(..., description="ISO 8601 timestamp of measurement.")
    moer_co2_lbs_per_mwh: Optional[float] = Field(default=None, description="Marginal operating emissions rate (lbs CO₂/MWh).")
    aoer_co2_lbs_per_mwh: Optional[float] = Field(default=None, description="Average operating emissions rate (lbs CO₂/MWh).")
    grid_intensity_gco2_per_kwh: Optional[float] = Field(default=None, description="Grid intensity in g CO₂/kWh.")
    percent_renewable: Optional[float] = Field(default=None, ge=0, le=100, description="% renewable generation at time.")
    data_quality: str = Field(..., pattern=r"^(actual|estimated|forecast)$", description="Data quality stamp.")


# ---------------------------------------------------------------------------
# Main State Model
# ---------------------------------------------------------------------------

class CarbonLedgerState(BaseModel):
    """Complete state for the CarbonLedger environment."""
    current_time: str = Field(default="2024-06-01T00:00:00Z", description="Current simulation time (ISO 8601).")

    # Counters for auto-generated IDs
    org_counter: int = Field(default=0, ge=0, description="Counter for auto-generating org IDs.")
    facility_counter: int = Field(default=0, ge=0, description="Counter for auto-generating facility IDs.")
    source_counter: int = Field(default=0, ge=0, description="Counter for auto-generating source IDs.")
    factor_counter: int = Field(default=0, ge=0, description="Counter for auto-generating factor IDs.")
    inventory_counter: int = Field(default=0, ge=0, description="Counter for auto-generating inventory IDs.")
    estimate_counter: int = Field(default=0, ge=0, description="Counter for auto-generating estimate IDs.")
    target_counter: int = Field(default=0, ge=0, description="Counter for auto-generating target IDs.")
    credit_counter: int = Field(default=0, ge=0, description="Counter for auto-generating credit IDs.")
    report_counter: int = Field(default=0, ge=0, description="Counter for auto-generating report IDs.")
    datapoint_counter: int = Field(default=0, ge=0, description="Counter for auto-generating datapoint IDs.")

    # Core data stores
    organizations: Dict[str, Organization] = Field(default={}, description="Organizations keyed by org_id.")
    facilities: Dict[str, Facility] = Field(default={}, description="Facilities keyed by facility_id.")
    emission_sources: Dict[str, EmissionSource] = Field(default={}, description="Emission sources keyed by source_id.")
    emission_factors: Dict[str, EmissionFactor] = Field(default={}, description="Emission factors keyed by factor_id.")
    inventories: Dict[str, EmissionInventory] = Field(default={}, description="Emission inventories keyed by inventory_id.")
    estimates: Dict[str, EmissionEstimate] = Field(default={}, description="Emission estimates keyed by estimate_id.")
    grid_regions: Dict[str, GridRegion] = Field(default={}, description="Grid regions keyed by region_code.")
    grid_data_points: Dict[str, GridHistoricalDataPoint] = Field(default={}, description="Grid historical datapoints keyed by datapoint_id.")
    targets: Dict[str, ReductionTarget] = Field(default={}, description="Reduction targets keyed by target_id.")
    credits: Dict[str, CarbonCredit] = Field(default={}, description="Carbon credits keyed by credit_id.")
    reports: Dict[str, ComplianceReport] = Field(default={}, description="Compliance reports keyed by report_id.")

    # Indexes
    org_names: Dict[str, str] = Field(default={}, description="Organization name -> org_id mapping.")
    facility_names_by_org: Dict[str, Dict[str, str]] = Field(default={}, description="org_id -> {facility_name: facility_id}.")
    credit_serials: Dict[str, str] = Field(default={}, description="serial_number -> credit_id mapping.")
    org_inventories: Dict[str, Dict[int, str]] = Field(default={}, description="org_id -> {reporting_year: inventory_id}.")

    # Industry reference list
    industries: List[str] = Field(default=[
        "AGR", "MFG", "TEC", "RET", "FIN", "HEA", "TRA", "ENE", "CON", "PRO"
    ], description="Valid industry classification codes.")

    # Valid emission factor sources
    valid_factor_sources: List[str] = Field(default=[
        "DEFRA", "EPA", "GLEC", "IEA", "IPCC", "ADEME", "Ecoinvent", "Ember"
    ], description="Valid emission factor data sources.")

    # Valid source types -> scope mapping
    source_type_to_scope: Dict[str, str] = Field(default={
        "stationary_combustion": "1",
        "mobile_combustion": "1",
        "process_emission": "1",
        "fugitive_emission": "1",
        "purchased_electricity": "2",
        "purchased_steam": "2",
        "purchased_heating": "2",
        "purchased_cooling": "2",
    }, description="Mapping from source_type to GHG Protocol scope.")

    # Unit compatibility checking
    compatible_units: Dict[str, List[str]] = Field(default={
        "weight": ["kg", "g", "tonne", "lb"],
        "energy": ["kWh", "MWh", "GJ", "MJ", "BTU"],
        "volume": ["liter", "m3", "gallon"],
        "money": ["USD", "EUR", "GBP", "JPY"],
        "distance": ["km", "mile"],
        "count": ["unit", "item", "piece"],
        "area": ["m2", "ha", "acre"],
    }, description="Compatible units per unit_type.")


DATABASE_SCHEMA = [
    Organization, Facility, EmissionSource, EmissionFactor,
    EmissionInventory, EmissionEstimate, GridRegion, ReductionTarget,
    CarbonCredit, ComplianceReport, GridHistoricalDataPoint,
    CarbonLedgerState
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CarbonLedger:
    """Carbon accounting and ESG management platform."""

    VALID_INDUSTRIES = {"AGR", "MFG", "TEC", "RET", "FIN", "HEA", "TRA", "ENE", "CON", "PRO"}
    VALID_REGISTRIES = {"verra_vcs", "gold_standard", "acr", "car", "art", "isometric"}
    VALID_PROJECT_TYPES = {"renewable_energy", "forestry", "methane_capture", "energy_efficiency", "blue_carbon", "technology_removal", "soil_carbon", "other"}
    VALID_SOURCE_TYPES = {"stationary_combustion", "mobile_combustion", "process_emission", "fugitive_emission", "purchased_electricity", "purchased_steam", "purchased_heating", "purchased_cooling"}
    SOURCE_TYPE_TO_SCOPE = {
        "stationary_combustion": "1", "mobile_combustion": "1",
        "process_emission": "1", "fugitive_emission": "1",
        "purchased_electricity": "2", "purchased_steam": "2",
        "purchased_heating": "2", "purchased_cooling": "2",
    }
    SCOPE_LABELS = {"1": "scope_1", "2": "scope_2", "3": "scope_3"}

    # Unit compatibility: unit_type -> list of compatible units
    UNIT_TYPE_MAP = {
        "kWh": "energy", "MWh": "energy", "GJ": "energy", "MJ": "energy",
        "kg": "weight", "g": "weight", "tonne": "weight", "lb": "weight",
        "liter": "volume", "L": "volume", "m3": "volume", "gallon": "volume",
        "km": "distance", "mile": "distance",
        "tonne_km": "distance", "tkm": "distance",
        "USD": "money", "EUR": "money", "GBP": "money",
        "unit": "count", "item": "count",
        "m2": "area", "ha": "area",
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Build default state with seed data
        cfg = dict(config)
        self.config = CarbonLedgerState(**cfg)
        self._seed_reference_data()

    def _now(self) -> str:
        """Return the current simulation time."""
        return self.config.current_time

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        """Generate a deterministic auto-incrementing ID."""
        current = getattr(self.config, counter_attr)
        next_val = current + 1
        setattr(self.config, counter_attr, next_val)
        return f"{prefix}{next_val}"

    def _get_unit_type(self, unit: str) -> Optional[str]:
        """Resolve the type of a measurement unit."""
        u = unit.lower().replace(" ", "_")
        # Direct lookup
        for key, val in self.UNIT_TYPE_MAP.items():
            if u == key.lower():
                return val
        # Try matching pattern
        return None

    def _units_compatible(self, unit1: str, unit2: str) -> bool:
        """Check if two units are compatible (same unit_type or same unit)."""
        u1 = unit1.lower().replace(" ", "_")
        u2 = unit2.lower().replace(" ", "_")
        if u1 == u2:
            return True
        t1 = self._get_unit_type(unit1)
        t2 = self._get_unit_type(unit2)
        if t1 is not None and t2 is not None:
            return t1 == t2
        return False

    def _recompute_inventory_totals(self, inventory_id: str):
        """Recompute all total fields for an inventory based on its estimates."""
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            return
        scope_1 = 0.0
        scope_2_loc = 0.0
        scope_2_mkt = 0.0
        scope_3 = 0.0
        has_estimates = False
        for est in self.config.estimates.values():
            if est.inventory_id == inventory_id:
                has_estimates = True
                if est.scope == "1":
                    scope_1 += est.co2e_kg
                elif est.scope == "2":
                    scope_2_loc += est.co2e_kg
                    scope_2_mkt += est.co2e_kg
                elif est.scope == "3":
                    scope_3 += est.co2e_kg
        inv.total_scope_1 = scope_1
        inv.total_scope_2_location = scope_2_loc
        inv.total_scope_2_market = scope_2_mkt
        inv.total_scope_3 = scope_3
        inv.has_estimates = has_estimates

    def _get_org_scopes_with_active_sources(self, org_id: str) -> set:
        """Get the set of scopes for which the org has active emission sources."""
        scopes = set()
        for fac in self.config.facilities.values():
            if fac.org_id == org_id:
                for src in self.config.emission_sources.values():
                    if src.facility_id == fac.facility_id and src.is_active:
                        scopes.add(src.scope)
        return scopes

    def _get_org_estimates_scopes(self, inventory_id: str) -> set:
        """Get the set of scopes covered by estimates in an inventory."""
        scopes = set()
        for est in self.config.estimates.values():
            if est.inventory_id == inventory_id:
                scopes.add(est.scope)
        return scopes

    def _get_locked_inventory_for_year(self, org_id: str, year: int) -> Optional[str]:
        """Get a locked inventory ID for an org and year, if one exists."""
        org_inv = self.config.org_inventories.get(org_id, {})
        inv_id = org_inv.get(year)
        if inv_id and inv_id in self.config.inventories:
            inv = self.config.inventories[inv_id]
            if inv.status == "locked":
                return inv_id
        return None

    def _get_latest_locked_inventory(self, org_id: str, max_year: Optional[int] = None) -> Optional[str]:
        """Get the most recent locked inventory for an org, optionally up to a max year."""
        org_inv = self.config.org_inventories.get(org_id, {})
        best = None
        best_year = -1
        for year, inv_id in org_inv.items():
            if inv_id in self.config.inventories:
                inv = self.config.inventories[inv_id]
                if inv.status == "locked":
                    if max_year is None or year <= max_year:
                        if year > best_year:
                            best_year = year
                            best = inv_id
        return best

    def _get_scope_3_category(self, factor_scope: str) -> Optional[int]:
        """Extract scope 3 category number from factor scope string like '3.4'."""
        if factor_scope.startswith("3."):
            try:
                return int(factor_scope.split(".")[1])
            except (ValueError, IndexError):
                return None
        return None

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Paginate a list of items."""
        if per_page < 1:
            per_page = 20
        if page < 1:
            page = 1
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        return {
            "items": items[start:end],
            "total": total,
        }

    def _org_summary(self, org: Organization) -> dict:
        """Build an organization dict with computed rollups."""
        inv_count = 0
        total_s1 = 0.0
        total_s2 = 0.0
        total_s3 = 0.0
        org_inv = self.config.org_inventories.get(org.org_id, {})
        for inv_id in org_inv.values():
            if inv_id in self.config.inventories:
                inv = self.config.inventories[inv_id]
                inv_count += 1
                if inv.status == "locked":
                    total_s1 += inv.total_scope_1
                    total_s2 += inv.total_scope_2_location
                    total_s3 += inv.total_scope_3
        d = org.model_dump()
        d["inventory_count"] = inv_count
        d["total_locked_scope_1"] = total_s1
        d["total_locked_scope_2"] = total_s2
        d["total_locked_scope_3"] = total_s3
        return d

    def _get_reduction_target_progress(self, target: ReductionTarget) -> float:
        """Compute progress_pct for a reduction target based on latest locked inventory."""
        # Find the latest locked inventory up to target_year
        latest_inv_id = self._get_latest_locked_inventory(target.org_id, target.target_year)
        if latest_inv_id is None:
            return 0.0
        latest_inv = self.config.inventories[latest_inv_id]
        # Sum emissions for covered scopes
        current_emissions = 0.0
        base_emissions = target.base_year_emissions_kg
        scope_map = {"scope_1": "1", "scope_2": "2", "scope_3": "3"}
        for sc in target.scope_coverage:
            s = scope_map.get(sc)
            if s == "1":
                current_emissions += latest_inv.total_scope_1
            elif s == "2":
                current_emissions += latest_inv.total_scope_2_location
            elif s == "3":
                current_emissions += latest_inv.total_scope_3

        if base_emissions <= 0:
            return 0.0

        target_reduction = base_emissions * (target.reduction_pct / 100.0)
        actual_reduction = base_emissions - current_emissions
        if actual_reduction <= 0:
            return 0.0
        if actual_reduction >= target_reduction:
            return 100.0
        return (actual_reduction / target_reduction) * 100.0

    def _seed_reference_data(self):
        """Seed the emission factor database and grid regions from reference data."""
        # Only seed if the factor db is empty (first init)
        if self.config.emission_factors:
            return

        # ---- Seed Emission Factors ----
        factors_data = [
            # activity_id, name, category, sector, source, region, co2e_per_unit, unit, scope, unit_type, year
            ("electricity-supply_grid-source_residual_mix", "Grid electricity — residual mix", "Electricity", "Energy", "DEFRA", "GB", 0.207, "kWh", "2", "energy", 2024),
            ("electricity-supply_grid-source_residual_mix", "Grid electricity — residual mix", "Electricity", "Energy", "DEFRA", "DE", 0.332, "kWh", "2", "energy", 2024),
            ("electricity-supply_grid-source_residual_mix", "Grid electricity — residual mix", "Electricity", "Energy", "EPA", "US", 0.378, "kWh", "2", "energy", 2024),
            ("fuel-combustion-natural_gas", "Natural gas combustion", "Fuel", "Energy", "DEFRA", "GB", 0.18316, "kWh", "1", "energy", 2024),
            ("fuel-combustion-diesel", "Diesel combustion", "Fuel", "Transport", "DEFRA", "GB", 2.68, "liter", "1", "volume", 2024),
            ("fuel-combustion-gasoline", "Gasoline combustion", "Fuel", "Transport", "EPA", "US", 2.31, "liter", "1", "volume", 2024),
            ("freight-road-articulated_diesel", "Freight — articulated HGV diesel", "Freight", "Transport", "GLEC", "GLOBAL", 0.62, "tonne_km", "3.4", "distance", 2024),
            ("freight-sea-container", "Freight — container ship", "Freight", "Transport", "GLEC", "GLOBAL", 0.013, "tonne_km", "3.4", "distance", 2024),
            ("freight-air-long_haul", "Freight — long haul air", "Freight", "Transport", "GLEC", "GLOBAL", 0.56, "tonne_km", "3.4", "distance", 2024),
            ("travel-flight-short_haul_economy", "Short-haul flight economy", "Travel", "Transport", "DEFRA", "GB", 0.125, "km", "3.6", "distance", 2024),
            ("travel-flight-long_haul_business", "Long-haul flight business", "Travel", "Transport", "DEFRA", "GB", 0.362, "km", "3.6", "distance", 2024),
            ("travel-rail-national", "National rail", "Travel", "Transport", "DEFRA", "GB", 0.028, "km", "3.6", "distance", 2024),
            ("waste-landfill-municipal", "Municipal waste to landfill", "Waste", "Waste", "EPA", "US", 0.58, "kg", "3.5", "weight", 2024),
            ("purchased-goods-steel", "Steel — section (cradle-to-gate)", "Materials", "Manufacturing", "ICE", "GLOBAL", 1.61, "kg", "3.1", "weight", 2024),
            ("purchased-goods-concrete", "Concrete (cradle-to-gate)", "Materials", "Manufacturing", "ICE", "GLOBAL", 0.13, "kg", "3.1", "weight", 2024),
            ("fugitive-refrigerant-r410a", "Refrigerant R410A leak", "Fugitive", "Manufacturing", "DEFRA", "GB", 2088, "kg", "1", "weight", 2024),
        ]

        for idx, (act_id, name, cat, sector, source, region, co2e, unit, scope, unit_type, year) in enumerate(factors_data):
            fid = self._next_id("fct_", "factor_counter")
            factor = EmissionFactor(
                factor_id=fid,
                activity_id=act_id,
                name=name,
                category=cat,
                sector=sector,
                source=source,
                year=year,
                region=region,
                co2e_per_unit=co2e,
                unit_type=unit_type,
                unit=unit,
                scope=scope,
                calculation_method="ar6",
                is_active=True,
            )
            self.config.emission_factors[fid] = factor

        # ---- Seed Grid Regions ----
        grid_data = [
            ("CAISO_NORTH", "California ISO — North", "US", 192, None, "epa_egrid", 2024),
            ("CAISO_SOUTH", "California ISO — South", "US", 215, None, "epa_egrid", 2024),
            ("PJM", "PJM Interconnection", "US", 378, None, "epa_egrid", 2024),
            ("ERCOT", "Electric Reliability Council of Texas", "US", 364, None, "epa_egrid", 2024),
            ("GB", "Great Britain", "GB", 207, None, "ember", 2024),
            ("DE", "Germany", "DE", 332, None, "ember", 2024),
            ("FR", "France", "FR", 56, None, "ember", 2024),
            ("IS", "Iceland", "IS", 10, None, "ember", 2024),
            ("NO", "Norway", "NO", 18, None, "ember", 2024),
            ("AU-NSW", "New South Wales", "AU", 820, None, "ember", 2024),
            ("AU-TAS", "Tasmania", "AU", 140, None, "ember", 2024),
            ("JP-KN", "Kansai (Japan)", "JP", 470, None, "ember", 2024),
            ("IN", "India (national)", "IN", 710, None, "IEA", 2024),
            ("CN", "China (national)", "CN", 550, None, "IEA", 2024),
            ("BR", "Brazil (national)", "BR", 100, None, "IEA", 2024),
        ]

        for (code, name, country, intensity, marginal, source, year) in grid_data:
            region = GridRegion(
                region_code=code,
                region_name=name,
                country=country,
                grid_intensity_gco2_per_kwh=float(intensity),
                marginal_intensity_gco2_per_kwh=float(marginal) if marginal is not None else None,
                data_source=source,
                data_year=year,
                is_clean_grid=intensity < 100,
            )
            self.config.grid_regions[code] = region

    # ======================================================================
    # TOOLS — Organization & Facility Management
    # ======================================================================

    @tool
    def create_org(self, name: str, industry: Optional[str] = None,
                   reporting_year: Optional[str] = None,
                   base_year: Optional[int] = None,
                   organizational_boundary: str = "operational_control",
                   currency: str = "USD") -> dict:
        """Creates a new Organization.

        Args:
            name: Legal entity name, 1-255 chars, must be unique across all organizations.
            industry: Industry classification code from reference list (nullable).
            reporting_year: End date of current reporting period in ISO date YYYY-MM-DD (nullable).
            base_year: GHG inventory base year (2000-2029, nullable).
            organizational_boundary: Consolidation approach: 'equity_share', 'financial_control', or 'operational_control'.
            currency: ISO 4217 reporting currency (e.g., 'USD').

        Returns:
            The created Organization object as a dict.

        Raises:
            ValueError: DUPLICATE_NAME if name already exists.
            ValueError: INVALID_INDUSTRY if industry is not in reference list.
        """
        # Validate uniqueness
        if name in self.config.org_names:
            raise ValueError("DUPLICATE_NAME")
        # Validate industry
        if industry is not None and industry not in self.VALID_INDUSTRIES:
            raise ValueError("INVALID_INDUSTRY")

        org_id = self._next_id("org_", "org_counter")
        now = self._now()
        org = Organization(
            org_id=org_id,
            name=name,
            industry=industry,
            reporting_year=reporting_year,
            base_year=base_year,
            organizational_boundary=organizational_boundary,
            currency=currency,
            created_at=now,
        )
        self.config.organizations[org_id] = org
        self.config.org_names[name] = org_id
        self.config.org_inventories[org_id] = {}
        self.config.facility_names_by_org[org_id] = {}

        return org.model_dump()

    @tool
    def get_org(self, org_id: str) -> dict:
        """Returns an Organization with computed rollup summaries.

        Args:
            org_id: Organization identifier.

        Returns:
            Organization dict with additional computed fields (inventory_count, total_locked_scope_*).

        Raises:
            ValueError: NOT_FOUND if org_id does not exist.
        """
        org = self.config.organizations.get(org_id)
        if org is None:
            raise ValueError("NOT_FOUND")
        return self._org_summary(org)

    @tool
    def update_org(self, org_id: str, industry: Optional[str] = None,
                   reporting_year: Optional[str] = None,
                   base_year: Optional[int] = None,
                   organizational_boundary: Optional[str] = None,
                   currency: Optional[str] = None) -> dict:
        """Updates mutable fields of an Organization.

        Args:
            org_id: Organization identifier.
            industry: New industry code (nullable).
            reporting_year: New reporting year end date (nullable).
            base_year: New base year (2000-2029, nullable).
            organizational_boundary: New consolidation approach (nullable).
            currency: New reporting currency (nullable).

        Returns:
            Updated Organization dict.

        Raises:
            ValueError: NOT_FOUND if org_id does not exist.
            ValueError: INVALID_STATE if attempting to change immutable fields.
        """
        org = self.config.organizations.get(org_id)
        if org is None:
            raise ValueError("NOT_FOUND")

        if industry is not None:
            if industry not in self.VALID_INDUSTRIES:
                raise ValueError("INVALID_INDUSTRY")
            org.industry = industry
        if reporting_year is not None:
            org.reporting_year = reporting_year
        if base_year is not None:
            org.base_year = base_year
        if organizational_boundary is not None:
            if organizational_boundary not in ("equity_share", "financial_control", "operational_control"):
                raise ValueError("INVALID_STATE")
            org.organizational_boundary = organizational_boundary
        if currency is not None:
            org.currency = currency

        return org.model_dump()

    @tool
    def list_orgs(self, page: int = 1, per_page: int = 20) -> dict:
        """Returns a paginated list of all Organizations.

        Args:
            page: Page number (1-indexed).
            per_page: Items per page (max 100).

        Returns:
            Dict with 'orgs' (list of Organization dicts) and 'total' (int).
        """
        all_orgs = [self._org_summary(o) for o in sorted(self.config.organizations.values(), key=lambda x: x.org_id)]
        result = self._paginate(all_orgs, page, min(per_page, 100))
        return {"orgs": result["items"], "total": result["total"]}

    @tool
    def create_facility(self, org_id: str, name: str, country: str,
                        facility_type: str = "office",
                        square_meters: Optional[float] = None) -> dict:
        """Creates a Facility under an Organization.

        Args:
            org_id: Parent organization ID.
            name: Facility name (1-200 chars, unique per org).
            country: ISO 3166-1 alpha-2 country code.
            facility_type: Facility classification (default 'office').
            square_meters: Floor area in square meters (>0, nullable).

        Returns:
            The created Facility dict.

        Raises:
            ValueError: NOT_FOUND if org does not exist.
            ValueError: DUPLICATE_NAME if name already used in same org.
        """
        if org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        name_map = self.config.facility_names_by_org.get(org_id, {})
        if name in name_map:
            raise ValueError("DUPLICATE_NAME")

        if facility_type not in {"office", "factory", "warehouse", "retail", "data_center", "fleet", "other"}:
            facility_type = "office"

        fac_id = self._next_id("fac_", "facility_counter")
        now = self._now()
        fac = Facility(
            facility_id=fac_id,
            org_id=org_id,
            name=name,
            country=country,
            facility_type=facility_type,
            square_meters=square_meters,
            status="active",
            created_at=now,
        )
        self.config.facilities[fac_id] = fac
        self.config.facility_names_by_org[org_id][name] = fac_id
        return fac.model_dump()

    @tool
    def get_facility(self, facility_id: str) -> dict:
        """Returns a Facility with a summary of its emission sources.

        Args:
            facility_id: Facility identifier.

        Returns:
            Facility dict with 'source_count' and 'active_source_count'.

        Raises:
            ValueError: NOT_FOUND if facility_id does not exist.
        """
        fac = self.config.facilities.get(facility_id)
        if fac is None:
            raise ValueError("NOT_FOUND")
        d = fac.model_dump()
        # Add source summary
        src_count = 0
        active_src_count = 0
        for src in self.config.emission_sources.values():
            if src.facility_id == facility_id:
                src_count += 1
                if src.is_active:
                    active_src_count += 1
        d["source_count"] = src_count
        d["active_source_count"] = active_src_count
        return d

    @tool
    def update_facility(self, facility_id: str, name: Optional[str] = None,
                        facility_type: Optional[str] = None,
                        square_meters: Optional[float] = None,
                        status: Optional[str] = None) -> dict:
        """Updates mutable fields of a Facility.

        Args:
            facility_id: Facility identifier.
            name: New name (unique per org).
            facility_type: New facility type.
            square_meters: New floor area.
            status: New status ('active', 'inactive', 'sold', 'closed').

        Returns:
            Updated Facility dict.

        Raises:
            ValueError: NOT_FOUND if facility does not exist.
            ValueError: HAS_ACTIVE_SOURCES if trying to close while sources are active.
        """
        fac = self.config.facilities.get(facility_id)
        if fac is None:
            raise ValueError("NOT_FOUND")

        if status is not None:
            if status == "closed":
                # Check all emission sources are inactive
                for src in self.config.emission_sources.values():
                    if src.facility_id == facility_id and src.is_active:
                        raise ValueError("HAS_ACTIVE_SOURCES")
            fac.status = status

        if name is not None:
            # Check uniqueness within org
            name_map = self.config.facility_names_by_org.get(fac.org_id, {})
            if name != fac.name and name in name_map:
                raise ValueError("DUPLICATE_NAME")
            # Remove old name mapping
            if fac.name in name_map:
                del name_map[fac.name]
            fac.name = name
            name_map[name] = facility_id

        if facility_type is not None:
            if facility_type in {"office", "factory", "warehouse", "retail", "data_center", "fleet", "other"}:
                fac.facility_type = facility_type

        if square_meters is not None:
            fac.square_meters = square_meters

        return fac.model_dump()

    @tool
    def list_facilities(self, org_id: Optional[str] = None,
                        status: Optional[str] = None,
                        country: Optional[str] = None,
                        page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of Facilities.

        Args:
            org_id: Filter by parent organization ID.
            status: Filter by status (e.g., 'active').
            country: Filter by ISO country code.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'facilities' and 'total'.
        """
        items = []
        for fac in sorted(self.config.facilities.values(), key=lambda x: x.facility_id):
            if org_id is not None and fac.org_id != org_id:
                continue
            if status is not None and fac.status != status:
                continue
            if country is not None and fac.country != country:
                continue
            items.append(fac.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"facilities": result["items"], "total": result["total"]}

    @tool
    def create_emission_source(self, facility_id: str, source_type: str,
                               name: str, fuel_type: Optional[str] = None,
                               equipment_type: Optional[str] = None) -> dict:
        """Creates an EmissionSource under a Facility.

        Args:
            facility_id: Parent facility ID.
            source_type: Source category type (e.g., 'stationary_combustion', 'purchased_electricity').
            name: Descriptive name (1-200 chars).
            fuel_type: Fuel type if applicable (nullable).
            equipment_type: Equipment model (nullable).

        Returns:
            The created EmissionSource dict.

        Raises:
            ValueError: NOT_FOUND if facility does not exist.
            ValueError: INVALID_TYPE if source_type is not valid.
        """
        if facility_id not in self.config.facilities:
            raise ValueError("NOT_FOUND")
        if source_type not in self.VALID_SOURCE_TYPES:
            raise ValueError("INVALID_TYPE")

        scope = self.SOURCE_TYPE_TO_SCOPE[source_type]
        src_id = self._next_id("src_", "source_counter")
        now = self._now()
        src = EmissionSource(
            source_id=src_id,
            facility_id=facility_id,
            source_type=source_type,
            scope=scope,
            name=name,
            fuel_type=fuel_type,
            equipment_type=equipment_type,
            is_active=True,
            created_at=now,
        )
        self.config.emission_sources[src_id] = src
        return src.model_dump()

    @tool
    def get_emission_source(self, source_id: str) -> dict:
        """Returns full details of an EmissionSource.

        Args:
            source_id: Source identifier.

        Returns:
            EmissionSource dict.

        Raises:
            ValueError: NOT_FOUND if source_id does not exist.
        """
        src = self.config.emission_sources.get(source_id)
        if src is None:
            raise ValueError("NOT_FOUND")
        return src.model_dump()

    @tool
    def list_emission_sources(self, facility_id: Optional[str] = None,
                              scope: Optional[str] = None,
                              source_type: Optional[str] = None,
                              is_active: Optional[bool] = None,
                              page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of EmissionSources.

        Args:
            facility_id: Filter by parent facility.
            scope: Filter by scope ('1','2','3').
            source_type: Filter by source type.
            is_active: Filter by active status.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'sources' and 'total'.
        """
        items = []
        for src in sorted(self.config.emission_sources.values(), key=lambda x: x.source_id):
            if facility_id is not None and src.facility_id != facility_id:
                continue
            if scope is not None and src.scope != scope:
                continue
            if source_type is not None and src.source_type != source_type:
                continue
            if is_active is not None and src.is_active != is_active:
                continue
            items.append(src.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"sources": result["items"], "total": result["total"]}

    # ======================================================================
    # TOOLS — Emission Factor & Calculation
    # ======================================================================

    @tool
    def search_factors(self, query: Optional[str] = None,
                       activity_id: Optional[str] = None,
                       category: Optional[str] = None,
                       source: Optional[str] = None,
                       region: Optional[str] = None,
                       year: Optional[int] = None,
                       unit_type: Optional[str] = None,
                       calculation_method: Optional[str] = None,
                       scope: Optional[str] = None,
                       page: int = 1, per_page: int = 20) -> dict:
        """Searches the emission factor database by multiple criteria.

        Args:
            query: Free-text search query.
            activity_id: Exact activity_id to search.
            category: Activity category (e.g., 'Electricity', 'Fuel').
            source: Data source organization (e.g., 'DEFRA', 'EPA').
            region: Geographic region code.
            year: Publication year.
            unit_type: Type of activity unit.
            calculation_method: IPCC method version ('ar4', 'ar5', 'ar6').
            scope: Filter by applicable scope.
            page: Page number (1-indexed).
            per_page: Items per page (max 500).

        Returns:
            Dict with 'factors' (list), 'total' (int), 'possible_filters' (dict).
        """
        items = []
        for fac in self.config.emission_factors.values():
            if not fac.is_active:
                continue
            if query is not None and query.lower() not in fac.name.lower() and query.lower() not in fac.activity_id.lower():
                continue
            if activity_id is not None and fac.activity_id != activity_id:
                continue
            if category is not None and fac.category != category:
                continue
            if source is not None and fac.source != source:
                continue
            if region is not None and fac.region != region:
                continue
            if year is not None and fac.year != year:
                continue
            if unit_type is not None and fac.unit_type != unit_type:
                continue
            if calculation_method is not None and fac.calculation_method != calculation_method:
                continue
            if scope is not None and fac.scope != scope:
                continue
            items.append(fac.model_dump())

        items.sort(key=lambda x: x["factor_id"])

        # Build possible_filters from result set
        possible_filters = {}
        categories = set()
        sources = set()
        regions = set()
        unit_types = set()
        methods = set()
        scopes = set()
        for f in items:
            categories.add(f["category"])
            sources.add(f["source"])
            regions.add(f["region"])
            unit_types.add(f["unit_type"])
            methods.add(f["calculation_method"])
            scopes.add(f["scope"])
        possible_filters["categories"] = sorted(categories)
        possible_filters["sources"] = sorted(sources)
        possible_filters["regions"] = sorted(regions)
        possible_filters["unit_types"] = sorted(unit_types)
        possible_filters["calculation_methods"] = sorted(methods)
        possible_filters["scopes"] = sorted(scopes)

        max_per_page = min(per_page, 500)
        result = self._paginate(items, page, max_per_page)
        return {"factors": result["items"], "total": result["total"], "possible_filters": possible_filters}

    @tool
    def get_factor(self, factor_id: str) -> dict:
        """Returns full details of a specific EmissionFactor.

        Args:
            factor_id: Emission factor identifier.

        Returns:
            EmissionFactor dict.

        Raises:
            ValueError: NOT_FOUND if factor_id does not exist.
        """
        factor = self.config.emission_factors.get(factor_id)
        if factor is None:
            raise ValueError("NOT_FOUND")
        return factor.model_dump()

    @tool
    def calculate_estimate(self, inventory_id: str, facility_id: str,
                           source_id: Optional[str], factor_id: str,
                           activity_value: float, activity_unit: str,
                           effective_date: str,
                           data_quality: str = "estimated") -> dict:
        """Calculates a single EmissionEstimate by converting activity data to CO₂e.

        Formula: co2e_kg = activity_value × factor.co2e_per_unit.

        Args:
            inventory_id: Parent inventory identifier.
            facility_id: Source facility identifier.
            source_id: Specific emission source (nullable).
            factor_id: Emission factor identifier.
            activity_value: Activity data quantity (>0).
            activity_unit: Unit of activity (e.g., 'kWh', 'kg').
            effective_date: ISO 8601 date of activity occurrence.
            data_quality: Data quality tier ('measured', 'estimated', 'supplier_specific', 'spend_based', 'extrapolated').

        Returns:
            The created EmissionEstimate dict.

        Raises:
            ValueError: NOT_FOUND for any missing reference.
            ValueError: INVENTORY_LOCKED if inventory is locked.
            ValueError: UNIT_MISMATCH if units are incompatible.
            ValueError: SCOPE_CONFLICT if source and factor scopes conflict.
        """
        # Validate inventory
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")
        if inv.status in ("locked", "verified"):
            raise ValueError("INVENTORY_LOCKED")

        # Validate facility
        fac = self.config.facilities.get(facility_id)
        if fac is None:
            raise ValueError("NOT_FOUND")

        # Validate factor
        factor = self.config.emission_factors.get(factor_id)
        if factor is None:
            raise ValueError("NOT_FOUND")

        # Validate source if provided
        source_obj = None
        source_scope = None
        if source_id is not None:
            source_obj = self.config.emission_sources.get(source_id)
            if source_obj is None:
                raise ValueError("NOT_FOUND")
            source_scope = source_obj.scope

        # Unit compatibility check
        if not self._units_compatible(activity_unit, factor.unit):
            raise ValueError("UNIT_MISMATCH")

        # Scope conflict check (G15)
        factor_scope = factor.scope.split(".")[0]  # Get base scope from "3.4" -> "3"
        if source_scope is not None and source_scope != factor_scope:
            raise ValueError("SCOPE_CONFLICT")

        # Data quality
        if data_quality not in ("measured", "estimated", "supplier_specific", "spend_based", "extrapolated"):
            data_quality = "estimated"

        # Compute
        co2e_kg = activity_value * factor.co2e_per_unit

        scope_val = source_scope if source_scope is not None else factor_scope
        scope_3_cat = self._get_scope_3_category(factor.scope)

        est_id = self._next_id("est_", "estimate_counter")
        now = self._now()
        est = EmissionEstimate(
            estimate_id=est_id,
            inventory_id=inventory_id,
            facility_id=facility_id,
            source_id=source_id,
            factor_id=factor_id,
            scope=scope_val,
            scope_3_category=scope_3_cat,
            activity_data_value=activity_value,
            activity_data_unit=activity_unit,
            co2e_kg=co2e_kg,
            calculation_method=factor.calculation_method,
            data_quality=data_quality,
            effective_date=effective_date,
            created_at=now,
        )
        self.config.estimates[est_id] = est

        # Recompute inventory totals
        self._recompute_inventory_totals(inventory_id)

        return est.model_dump()

    @tool
    def batch_calculate_estimates(self, estimates: list) -> list:
        """Batch version of calculate_estimate, processes up to 100 estimate requests atomically.

        Args:
            estimates: List of dicts, each containing inventory_id, facility_id, source_id (nullable),
                       factor_id, activity_value, activity_unit, effective_date, data_quality.

        Returns:
            List of created EmissionEstimate dicts.

        Raises:
            ValueError: BATCH_SIZE_EXCEEDED if >100 items.
            ValueError: Any per-item validation error (all-or-nothing).
        """
        if len(estimates) > 100:
            raise ValueError("BATCH_SIZE_EXCEEDED")

        # Validate all first
        validated = []
        for i, req in enumerate(estimates):
            inv_id = req.get("inventory_id")
            fac_id = req.get("facility_id")
            src_id = req.get("source_id")
            fact_id = req.get("factor_id")
            act_val = req.get("activity_value")
            act_unit = req.get("activity_unit")
            eff_date = req.get("effective_date")
            dq = req.get("data_quality", "estimated")

            # Validate inventory
            inv = self.config.inventories.get(inv_id)
            if inv is None:
                raise ValueError(f"NOT_FOUND: inventory_id {inv_id}")
            if inv.status in ("locked", "verified"):
                raise ValueError(f"INVENTORY_LOCKED: inventory {inv_id}")

            fac = self.config.facilities.get(fac_id)
            if fac is None:
                raise ValueError(f"NOT_FOUND: facility_id {fac_id}")

            factor = self.config.emission_factors.get(fact_id)
            if factor is None:
                raise ValueError(f"NOT_FOUND: factor_id {fact_id}")

            if src_id is not None:
                source_obj = self.config.emission_sources.get(src_id)
                if source_obj is None:
                    raise ValueError(f"NOT_FOUND: source_id {src_id}")
                if source_obj.scope != factor.scope.split(".")[0]:
                    raise ValueError(f"SCOPE_CONFLICT at index {i}")

            if not self._units_compatible(act_unit, factor.unit):
                raise ValueError(f"UNIT_MISMATCH at index {i}")

            validated.append((inv_id, fac_id, src_id, fact_id, act_val, act_unit, eff_date, dq, factor))

        # All valid, create
        results = []
        for (inv_id, fac_id, src_id, fact_id, act_val, act_unit, eff_date, dq, factor) in validated:
            inv = self.config.inventories[inv_id]

            co2e_kg = act_val * factor.co2e_per_unit
            if src_id:
                source_obj = self.config.emission_sources[src_id]
                scope_val = source_obj.scope
            else:
                scope_val = factor.scope.split(".")[0]

            scope_3_cat = self._get_scope_3_category(factor.scope)
            est_id = self._next_id("est_", "estimate_counter")
            now = self._now()
            est = EmissionEstimate(
                estimate_id=est_id,
                inventory_id=inv_id,
                facility_id=fac_id,
                source_id=src_id,
                factor_id=fact_id,
                scope=scope_val,
                scope_3_category=scope_3_cat,
                activity_data_value=act_val,
                activity_data_unit=act_unit,
                co2e_kg=co2e_kg,
                calculation_method=factor.calculation_method,
                data_quality=dq if dq in ("measured", "estimated", "supplier_specific", "spend_based", "extrapolated") else "estimated",
                effective_date=eff_date,
                created_at=now,
            )
            self.config.estimates[est_id] = est
            self._recompute_inventory_totals(inv_id)
            results.append(est.model_dump())

        return results

    # ======================================================================
    # TOOLS — Inventory Management
    # ======================================================================

    @tool
    def create_inventory(self, org_id: str, reporting_year: int,
                         base_year_inventory_id: Optional[str] = None) -> dict:
        """Creates a new EmissionInventory for an organization and reporting year.

        Args:
            org_id: Organization identifier.
            reporting_year: Calendar/fiscal year (2000-2029).
            base_year_inventory_id: Optional reference to a base year inventory.

        Returns:
            The created EmissionInventory dict.

        Raises:
            ValueError: DUPLICATE_YEAR if inventory already exists for that org/year.
            ValueError: INVALID_YEAR if year out of range.
        """
        if org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        if reporting_year < 2000 or reporting_year > 2029:
            raise ValueError("INVALID_YEAR")

        # Check duplicate
        org_inv = self.config.org_inventories.get(org_id, {})
        if reporting_year in org_inv:
            raise ValueError("DUPLICATE_YEAR")

        inv_id = self._next_id("inv_", "inventory_counter")
        now = self._now()
        inv = EmissionInventory(
            inventory_id=inv_id,
            org_id=org_id,
            reporting_year=reporting_year,
            status="draft",
            base_year_inventory_id=base_year_inventory_id,
            created_at=now,
        )
        self.config.inventories[inv_id] = inv
        self.config.org_inventories[org_id][reporting_year] = inv_id
        return inv.model_dump()

    @tool
    def get_inventory(self, inventory_id: str) -> dict:
        """Returns an EmissionInventory with computed totals.

        Args:
            inventory_id: Inventory identifier.

        Returns:
            EmissionInventory dict with computed total fields.

        Raises:
            ValueError: NOT_FOUND if inventory does not exist.
        """
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")
        self._recompute_inventory_totals(inventory_id)
        return inv.model_dump()

    @tool
    def lock_inventory(self, inventory_id: str) -> dict:
        """Transitions inventory from 'draft' or 'in_review' to 'locked'.

        Args:
            inventory_id: Inventory identifier.

        Returns:
            Updated EmissionInventory dict.

        Raises:
            ValueError: INVALID_STATE if current status is not draft/in_review.
            ValueError: MISSING_SOURCES if no estimates or scopes not covered.
        """
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")

        if inv.status not in ("draft", "in_review"):
            raise ValueError("INVALID_STATE")

        # Recompute totals
        self._recompute_inventory_totals(inventory_id)

        # Must have at least one estimate (G4)
        if not inv.has_estimates:
            raise ValueError("MISSING_SOURCES")

        # Must cover all scopes that the org has active sources for (G5)
        org_scopes = self._get_org_scopes_with_active_sources(inv.org_id)
        est_scopes = self._get_org_estimates_scopes(inventory_id)
        for s in org_scopes:
            if s not in est_scopes:
                raise ValueError("MISSING_SOURCES")

        inv.status = "locked"
        inv.locked_at = self._now()
        return inv.model_dump()

    @tool
    def unlock_inventory(self, inventory_id: str) -> dict:
        """Transitions inventory from 'locked' back to 'in_review'.

        Args:
            inventory_id: Inventory identifier.

        Returns:
            Updated EmissionInventory dict.

        Raises:
            ValueError: INVALID_STATE if not locked.
        """
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")
        if inv.status != "locked":
            raise ValueError("INVALID_STATE")

        inv.status = "in_review"
        inv.locked_at = None
        return inv.model_dump()

    @tool
    def list_inventories(self, org_id: Optional[str] = None,
                         reporting_year: Optional[int] = None,
                         status: Optional[str] = None,
                         page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of EmissionInventories.

        Args:
            org_id: Filter by organization.
            reporting_year: Filter by year.
            status: Filter by status.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'inventories' and 'total'.
        """
        items = []
        for inv in sorted(self.config.inventories.values(), key=lambda x: x.inventory_id):
            self._recompute_inventory_totals(inv.inventory_id)
            if org_id is not None and inv.org_id != org_id:
                continue
            if reporting_year is not None and inv.reporting_year != reporting_year:
                continue
            if status is not None and inv.status != status:
                continue
            items.append(inv.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"inventories": result["items"], "total": result["total"]}

    @tool
    def get_inventory_summary(self, inventory_id: str) -> dict:
        """Returns a detailed breakdown of an inventory.

        Args:
            inventory_id: Inventory identifier.

        Returns:
            Dict with 'scopes', 'facilities', 'categories', 'yoy_change'.

        Raises:
            ValueError: NOT_FOUND if inventory does not exist.
        """
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")

        self._recompute_inventory_totals(inventory_id)

        # Per scope
        scopes = {
            "scope_1": inv.total_scope_1,
            "scope_2_location": inv.total_scope_2_location,
            "scope_2_market": inv.total_scope_2_market,
            "scope_3": inv.total_scope_3,
        }

        # Per facility
        facilities = {}
        for est in self.config.estimates.values():
            if est.inventory_id == inventory_id:
                fac_id = est.facility_id
                if fac_id not in facilities:
                    fac = self.config.facilities.get(fac_id)
                    facilities[fac_id] = {
                        "facility_name": fac.name if fac else fac_id,
                        "scope_1": 0.0,
                        "scope_2": 0.0,
                        "scope_3": 0.0,
                        "total": 0.0,
                    }
                facilities[fac_id][f"scope_{est.scope}"] += est.co2e_kg
                facilities[fac_id]["total"] += est.co2e_kg

        # Per scope 3 category
        categories = {}
        for est in self.config.estimates.values():
            if est.inventory_id == inventory_id and est.scope_3_category is not None:
                cat = f"category_{est.scope_3_category}"
                categories[cat] = categories.get(cat, 0.0) + est.co2e_kg

        # Year-over-year change
        yoy_change = None
        if inv.base_year_inventory_id:
            base_inv = self.config.inventories.get(inv.base_year_inventory_id)
            if base_inv and base_inv.status == "locked":
                self._recompute_inventory_totals(base_inv.inventory_id)
                current_total = inv.total_scope_1 + inv.total_scope_2_location + inv.total_scope_3
                base_total = base_inv.total_scope_1 + base_inv.total_scope_2_location + base_inv.total_scope_3
                if base_total > 0:
                    yoy_change = ((current_total - base_total) / base_total) * 100.0

        return {
            "scopes": scopes,
            "facilities": facilities,
            "categories": categories,
            "yoy_change": yoy_change,
        }

    # ======================================================================
    # TOOLS — Grid & Electricity
    # ======================================================================

    @tool
    def get_grid_regions(self, country: Optional[str] = None,
                         page: int = 1, per_page: int = 20) -> dict:
        """Lists available grid regions with their intensity factors.

        Args:
            country: ISO alpha-2 country code filter.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'regions' and 'total'.
        """
        items = []
        for reg in sorted(self.config.grid_regions.values(), key=lambda x: x.region_code):
            if country is not None and reg.country != country:
                continue
            items.append(reg.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"regions": result["items"], "total": result["total"]}

    @tool
    def get_grid_historical(self, region_code: str, start_time: str,
                            end_time: str, signal_type: str = "both") -> dict:
        """Returns time-series of grid intensity data for a region.

        Args:
            region_code: Grid region code (e.g., 'CAISO_NORTH').
            start_time: ISO 8601 start timestamp.
            end_time: ISO 8601 end timestamp.
            signal_type: 'moer', 'aoer', or 'both'.

        Returns:
            Dict with 'data_points' and 'region'.

        Raises:
            ValueError: NOT_FOUND if region does not exist.
            ValueError: RANGE_EXCEEDED if date range >90 days.
        """
        if region_code not in self.config.grid_regions:
            raise ValueError("NOT_FOUND")

        # Check range (must be at most 90 days)
        from datetime import datetime
        start_dt = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
        delta = (end_dt - start_dt).days
        if delta > 90:
            raise ValueError("RANGE_EXCEEDED")

        # Filter existing data points
        data_points = []
        for dp in sorted(self.config.grid_data_points.values(), key=lambda x: x.timestamp):
            if dp.region_code == region_code:
                if dp.timestamp >= start_time and dp.timestamp <= end_time:
                    if signal_type == "moer":
                        d = dp.model_dump()
                        d["aoer_co2_lbs_per_mwh"] = None
                        d["grid_intensity_gco2_per_kwh"] = None
                        data_points.append(d)
                    elif signal_type == "aoer":
                        d = dp.model_dump()
                        d["moer_co2_lbs_per_mwh"] = None
                        data_points.append(d)
                    else:
                        data_points.append(dp.model_dump())

        region = self.config.grid_regions[region_code]
        return {"data_points": data_points, "region": region.model_dump()}

    @tool
    def get_grid_forecast(self, region_code: str,
                          start_time: Optional[str] = None,
                          end_time: Optional[str] = None,
                          signal_type: str = "moer") -> dict:
        """Returns forecast grid intensity data for a region (max 72 hours ahead).

        Args:
            region_code: Grid region code.
            start_time: Optional start of forecast window (default now).
            end_time: Optional end of forecast window (max 72h from start).
            signal_type: 'moer' or 'aoer'.

        Returns:
            Dict with 'forecast' and 'region'.

        Raises:
            ValueError: NOT_FOUND if region does not exist.
            ValueError: REGION_UNSUPPORTED if no forecast available.
        """
        if region_code not in self.config.grid_regions:
            raise ValueError("NOT_FOUND")

        # Return forecast data points (those with data_quality='forecast')
        forecast = []
        for dp in sorted(self.config.grid_data_points.values(), key=lambda x: x.timestamp):
            if dp.region_code == region_code and dp.data_quality == "forecast":
                if start_time and dp.timestamp < start_time:
                    continue
                if end_time and dp.timestamp > end_time:
                    continue
                if signal_type == "moer":
                    d = dp.model_dump()
                    d["aoer_co2_lbs_per_mwh"] = None
                    forecast.append(d)
                elif signal_type == "aoer":
                    d = dp.model_dump()
                    d["moer_co2_lbs_per_mwh"] = None
                    forecast.append(d)
                else:
                    forecast.append(dp.model_dump())

        region = self.config.grid_regions[region_code]
        return {"forecast": forecast, "region": region.model_dump()}

    @tool
    def calculate_electricity(self, kwh: float, country: str,
                              state: Optional[str] = None,
                              cloud_provider: Optional[str] = None,
                              cloud_region: Optional[str] = None,
                              include_wtt: bool = False,
                              include_td_losses: bool = False) -> dict:
        """Calculates Scope 2 emissions from electricity use.

        Args:
            kwh: Electricity consumption in kWh (>0).
            country: ISO alpha-2 country code.
            state: State or subregion (optional, for US).
            cloud_provider: Cloud provider name for market-based (optional).
            cloud_region: Cloud region ID (optional).
            include_wtt: Whether to include well-to-tank scope 3.3 emissions.
            include_td_losses: Whether to include transmission & distribution losses.

        Returns:
            Dict with scope_2, scope_3_category_3, and grid_source.

        Raises:
            ValueError: INVALID_COUNTRY if country not recognized.
        """
        # Find a grid region for this country, or use country-level fallback
        best_region = None
        for reg in self.config.grid_regions.values():
            if reg.country.upper() == country.upper():
                if state and state.upper() in reg.region_code:
                    best_region = reg
                    break
                if best_region is None:
                    best_region = reg

        if best_region is None:
            raise ValueError("INVALID_COUNTRY")

        intensity = best_region.grid_intensity_gco2_per_kwh
        # kg CO₂e = kWh * (g/kWh) / 1000
        location_based_kg = kwh * intensity / 1000.0

        # Market-based: same as location-based unless cloud provider info given
        market_based_kg = location_based_kg

        result = {
            "scope_2": {
                "location_based_kg": location_based_kg,
                "market_based_kg": market_based_kg,
                "grid_intensity_gco2_per_kwh": intensity,
                "region_code": best_region.region_code,
                "region_name": best_region.region_name,
            },
            "scope_3_category_3": {},
            "grid_source": best_region.model_dump(),
        }

        if include_wtt:
            # Well-to-tank: ~20% of scope 2
            wtt_kg = location_based_kg * 0.2
            result["scope_3_category_3"] = {
                "wtt_kg": wtt_kg,
                "description": "Well-to-tank emissions from fuel and energy-related activities",
            }

        if include_td_losses:
            t_losses = location_based_kg * 0.05  # ~5% T&D losses
            result["scope_2"]["td_losses_kg"] = t_losses
            result["scope_2"]["total_with_losses_kg"] = location_based_kg + t_losses

        return result

    # ======================================================================
    # TOOLS — Reduction Targets
    # ======================================================================

    @tool
    def create_target(self, org_id: str, target_type: str,
                      scope_coverage: list, base_year: int,
                      target_year: int, reduction_pct: float,
                      target_type_method: str = "absolute",
                      intensity_metric: Optional[str] = None,
                      intensity_base_value: Optional[float] = None,
                      intensity_target_value: Optional[float] = None) -> dict:
        """Creates a science-based reduction target.

        Args:
            org_id: Organization identifier.
            target_type: 'near_term' or 'net_zero'.
            scope_coverage: List of scopes covered (e.g., ['scope_1', 'scope_2', 'scope_3']).
            base_year: Reference year.
            target_year: Year target must be achieved.
            reduction_pct: Required reduction percentage (0-100).
            target_type_method: 'absolute' (default), 'intensity', 'supplier_engagement', 'renewable_energy'.
            intensity_metric: Intensity metric if method='intensity' (nullable).
            intensity_base_value: Baseline intensity (nullable).
            intensity_target_value: Target intensity (nullable).

        Returns:
            The created ReductionTarget dict.

        Raises:
            ValueError: INVALID_SCOPE if scope coverage violates SBTi rules.
            ValueError: INVALID_TIMEFRAME if target_year out of range.
            ValueError: UNREALISTIC_REDUCTION if reduction_pct unrealistic.
        """
        if org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        # Validate target_type
        if target_type not in ("near_term", "net_zero"):
            raise ValueError("INVALID_TIMEFRAME")

        # Validate scope_coverage
        valid_scopes = {"scope_1", "scope_2", "scope_3"}
        if not scope_coverage or not all(s in valid_scopes for s in scope_coverage):
            raise ValueError("INVALID_SCOPE")

        # G26: Net-zero must include scope_1, scope_2, scope_3
        if target_type == "net_zero":
            required = {"scope_1", "scope_2", "scope_3"}
            if not required.issubset(set(scope_coverage)):
                raise ValueError("INVALID_SCOPE")

        # G25: Timeframe validation
        if target_type == "near_term":
            min_year = base_year + 5
            max_year = base_year + 10
            if target_year < min_year or target_year > max_year:
                raise ValueError("INVALID_TIMEFRAME")
        elif target_type == "net_zero":
            if target_year != 2050:
                raise ValueError("INVALID_TIMEFRAME")

        # G27: Near-term can't be >95%
        if target_type == "near_term" and reduction_pct > 95:
            raise ValueError("UNREALISTIC_REDUCTION")

        # Compute base year emissions from locked inventory
        base_emissions_kg = 0.0
        base_inv_id = self._get_locked_inventory_for_year(org_id, base_year)
        if base_inv_id:
            base_inv = self.config.inventories[base_inv_id]
            scope_map = {"scope_1": "1", "scope_2": "2", "scope_3": "3"}
            for sc in scope_coverage:
                s = scope_map.get(sc)
                if s == "1":
                    base_emissions_kg += base_inv.total_scope_1
                elif s == "2":
                    base_emissions_kg += base_inv.total_scope_2_location
                elif s == "3":
                    base_emissions_kg += base_inv.total_scope_3

        tgt_id = self._next_id("tgt_", "target_counter")
        target = ReductionTarget(
            target_id=tgt_id,
            org_id=org_id,
            target_type=target_type,
            scope_coverage=scope_coverage,
            base_year=base_year,
            base_year_emissions_kg=base_emissions_kg,
            target_year=target_year,
            reduction_pct=reduction_pct,
            target_type_method=target_type_method,
            intensity_metric=intensity_metric,
            intensity_base_value=intensity_base_value,
            intensity_target_value=intensity_target_value,
            status="committed",
            progress_pct=0.0,
        )
        self.config.targets[tgt_id] = target

        # Compute initial progress
        target.progress_pct = self._get_reduction_target_progress(target)

        return target.model_dump()

    @tool
    def get_target(self, target_id: str) -> dict:
        """Returns a ReductionTarget with computed progress_pct.

        Args:
            target_id: Target identifier.

        Returns:
            ReductionTarget dict.

        Raises:
            ValueError: NOT_FOUND if target does not exist.
        """
        target = self.config.targets.get(target_id)
        if target is None:
            raise ValueError("NOT_FOUND")
        target.progress_pct = self._get_reduction_target_progress(target)
        return target.model_dump()

    @tool
    def update_target(self, target_id: str, status: Optional[str] = None,
                      validation_body: Optional[str] = None,
                      validation_date: Optional[str] = None,
                      notes: Optional[str] = None) -> dict:
        """Updates mutable fields of a ReductionTarget.

        Args:
            target_id: Target identifier.
            status: New status (e.g., 'submitted').
            validation_body: Validation body name (nullable).
            validation_date: Validation date (nullable).
            notes: Updated notes.

        Returns:
            Updated ReductionTarget dict.

        Raises:
            ValueError: NOT_FOUND if target does not exist.
            ValueError: INVALID_STATE if target is validated or achieved.
        """
        target = self.config.targets.get(target_id)
        if target is None:
            raise ValueError("NOT_FOUND")

        if target.status in ("validated", "achieved"):
            raise ValueError("INVALID_STATE")

        if status is not None:
            valid_statuses = {"committed", "submitted", "validated", "active", "achieved", "expired"}
            if status in valid_statuses:
                target.status = status
        if validation_body is not None:
            target.validation_body = validation_body
        if validation_date is not None:
            target.validation_date = validation_date
        if notes is not None:
            target.notes = notes

        target.progress_pct = self._get_reduction_target_progress(target)
        return target.model_dump()

    @tool
    def list_targets(self, org_id: Optional[str] = None,
                     status: Optional[str] = None,
                     target_type: Optional[str] = None,
                     page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of ReductionTargets.

        Args:
            org_id: Filter by organization.
            status: Filter by status.
            target_type: Filter by target type.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'targets' and 'total'.
        """
        items = []
        for tgt in sorted(self.config.targets.values(), key=lambda x: x.target_id):
            tgt.progress_pct = self._get_reduction_target_progress(tgt)
            if org_id is not None and tgt.org_id != org_id:
                continue
            if status is not None and tgt.status != status:
                continue
            if target_type is not None and tgt.target_type != target_type:
                continue
            items.append(tgt.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"targets": result["items"], "total": result["total"]}

    @tool
    def calculate_target_path(self, target_id: str) -> dict:
        """Generates an annual reduction pathway from base_year to target_year.

        Args:
            target_id: Target identifier.

        Returns:
            Dict with 'milestones' (list of {year, required_kg, projected_kg, gap_kg}) and 'total_gap_kg'.

        Raises:
            ValueError: NOT_FOUND if target does not exist.
            ValueError: MISSING_INVENTORY if base year inventory not locked.
        """
        target = self.config.targets.get(target_id)
        if target is None:
            raise ValueError("NOT_FOUND")

        # Need locked inventory for base year (G30)
        base_inv_id = self._get_locked_inventory_for_year(target.org_id, target.base_year)
        if base_inv_id is None:
            raise ValueError("MISSING_INVENTORY")

        base_inv = self.config.inventories[base_inv_id]
        self._recompute_inventory_totals(base_inv.inventory_id)

        # Compute base year emissions for covered scopes
        scope_map = {"scope_1": "1", "scope_2": "2", "scope_3": "3"}
        base_total = 0.0
        for sc in target.scope_coverage:
            s = scope_map.get(sc)
            if s == "1":
                base_total += base_inv.total_scope_1
            elif s == "2":
                base_total += base_inv.total_scope_2_location
            elif s == "3":
                base_total += base_inv.total_scope_3

        # Find latest projected inventory
        latest_inv_id = self._get_latest_locked_inventory(target.org_id, target.target_year)
        projected_current = base_total
        projected_year = target.base_year
        if latest_inv_id:
            latest_inv = self.config.inventories[latest_inv_id]
            self._recompute_inventory_totals(latest_inv.inventory_id)
            projected_current = 0.0
            for sc in target.scope_coverage:
                s = scope_map.get(sc)
                if s == "1":
                    projected_current += latest_inv.total_scope_1
                elif s == "2":
                    projected_current += latest_inv.total_scope_2_location
                elif s == "3":
                    projected_current += latest_inv.total_scope_3
            projected_year = latest_inv.reporting_year

        # Linear interpolation
        num_years = target.target_year - target.base_year
        reduction_total = base_total * (target.reduction_pct / 100.0)
        required_per_year = reduction_total / num_years if num_years > 0 else 0

        # Projected path: linear from projected_current to base_total - reduction_total
        remaining_years = target.target_year - projected_year if projected_year < target.target_year else 1
        if remaining_years <= 0:
            remaining_years = 1
        projected_per_year = (projected_current - (base_total - reduction_total)) / remaining_years if remaining_years > 0 else 0

        milestones = []
        for year in range(target.base_year, target.target_year + 1):
            year_offset = year - target.base_year
            required_kg = base_total - (required_per_year * year_offset)
            if required_kg < 0:
                required_kg = 0

            if year <= projected_year:
                projected_kg = projected_current - (projected_per_year * (projected_year - year))
            else:
                projected_kg = projected_current - (projected_per_year * (year - projected_year))

            gap_kg = projected_kg - required_kg
            milestones.append({
                "year": year,
                "required_kg": round(required_kg, 4),
                "projected_kg": round(projected_kg, 4),
                "gap_kg": round(gap_kg, 4),
            })

        total_gap = sum(m["gap_kg"] for m in milestones)

        return {"milestones": milestones, "total_gap_kg": round(total_gap, 4)}

    # ======================================================================
    # TOOLS — Carbon Credits
    # ======================================================================

    @tool
    def register_credit(self, org_id: str, serial_number: str,
                        registry: str, project_name: str,
                        project_type: str, vintage_year: int,
                        quantity: float,
                        cost_per_tonne: Optional[float] = None,
                        notes: str = "") -> dict:
        """Registers a carbon credit from a registry into the platform.

        Args:
            org_id: Current holder organization ID.
            serial_number: Unique registry serial number (1-100 chars).
            registry: Issuing registry code (e.g., 'verra_vcs').
            project_name: Project name (1-500 chars).
            project_type: Project type from reference list.
            vintage_year: Year credits were generated (2000-2029).
            quantity: Tonnes CO₂e (>0, up to 2 decimal places).
            cost_per_tonne: Cost per tonne in currency (>=0, nullable).
            notes: Additional notes (max 2000 chars).

        Returns:
            The created CarbonCredit dict.

        Raises:
            ValueError: DUPLICATE_SERIAL if serial_number already registered.
            ValueError: INVALID_REGISTRY if registry not recognized.
        """
        if org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        # G14: Check serial uniqueness
        if serial_number in self.config.credit_serials:
            raise ValueError("DUPLICATE_SERIAL")

        if registry not in self.VALID_REGISTRIES:
            raise ValueError("INVALID_REGISTRY")

        if project_type not in self.VALID_PROJECT_TYPES:
            raise ValueError(f"INVALID_REGISTRY")  # project type invalid

        crd_id = self._next_id("crd_", "credit_counter")
        now = self._now()
        credit = CarbonCredit(
            credit_id=crd_id,
            org_id=org_id,
            serial_number=serial_number,
            registry=registry,
            project_name=project_name,
            project_type=project_type,
            vintage_year=vintage_year,
            quantity=quantity,
            status="held",
            acquisition_date=now,
            cost_per_tonne=cost_per_tonne,
            notes=notes,
        )
        self.config.credits[crd_id] = credit
        self.config.credit_serials[serial_number] = crd_id
        return credit.model_dump()

    @tool
    def get_credit(self, credit_id: str) -> dict:
        """Returns a CarbonCredit with full provenance.

        Args:
            credit_id: Credit identifier.

        Returns:
            CarbonCredit dict.

        Raises:
            ValueError: NOT_FOUND if credit does not exist.
        """
        credit = self.config.credits.get(credit_id)
        if credit is None:
            raise ValueError("NOT_FOUND")
        return credit.model_dump()

    @tool
    def list_credits(self, org_id: Optional[str] = None,
                     registry: Optional[str] = None,
                     status: Optional[str] = None,
                     project_type: Optional[str] = None,
                     vintage_year: Optional[int] = None,
                     page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of CarbonCredits.

        Args:
            org_id: Filter by holder organization.
            registry: Filter by registry.
            status: Filter by status.
            project_type: Filter by project type.
            vintage_year: Filter by vintage year.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'credits' and 'total'.
        """
        items = []
        for crd in sorted(self.config.credits.values(), key=lambda x: x.credit_id):
            if org_id is not None and crd.org_id != org_id:
                continue
            if registry is not None and crd.registry != registry:
                continue
            if status is not None and crd.status != status:
                continue
            if project_type is not None and crd.project_type != project_type:
                continue
            if vintage_year is not None and crd.vintage_year != vintage_year:
                continue
            items.append(crd.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"credits": result["items"], "total": result["total"]}

    @tool
    def transfer_credit(self, credit_id: str, target_org_id: str) -> dict:
        """Transfers a carbon credit to another organization.

        Args:
            credit_id: Credit identifier.
            target_org_id: Target organization identifier.

        Returns:
            Updated CarbonCredit dict.

        Raises:
            ValueError: NOT_FOUND if credit or target org doesn't exist.
            ValueError: INVALID_STATE if credit not in 'held' status.
        """
        credit = self.config.credits.get(credit_id)
        if credit is None:
            raise ValueError("NOT_FOUND")
        if target_org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        if credit.status != "held":
            raise ValueError("INVALID_STATE")

        credit.org_id = target_org_id
        # status stays 'held'
        return credit.model_dump()

    @tool
    def retire_credit(self, credit_id: str, retirement_reason: str,
                      retirement_beneficiary: Optional[str] = None) -> dict:
        """Permanently retires a carbon credit.

        Args:
            credit_id: Credit identifier.
            retirement_reason: Reason for retirement (required).
            retirement_beneficiary: Entity on whose behalf retired (nullable).

        Returns:
            Updated CarbonCredit dict.

        Raises:
            ValueError: ALREADY_RETIRED if credit already retired.
            ValueError: INVALID_STATE if not in 'held' status.
        """
        credit = self.config.credits.get(credit_id)
        if credit is None:
            raise ValueError("NOT_FOUND")

        if credit.status == "retired":
            raise ValueError("ALREADY_RETIRED")

        if credit.status != "held":
            raise ValueError("INVALID_STATE")

        now = self._now()
        credit.status = "retired"
        credit.retirement_date = now
        credit.retirement_reason = retirement_reason
        credit.retirement_beneficiary = retirement_beneficiary
        return credit.model_dump()

    @tool
    def get_credit_inventory(self, org_id: str) -> dict:
        """Returns a summary of carbon credits held and retired by an organization.

        Args:
            org_id: Organization identifier.

        Returns:
            Dict with 'held', 'retired', 'available' summaries.

        Raises:
            ValueError: NOT_FOUND if org does not exist.
        """
        if org_id not in self.config.organizations:
            raise ValueError("NOT_FOUND")

        held_tco2e = 0.0
        retired_tco2e = 0.0
        held_by_registry = {}
        held_by_project = {}
        retired_by_registry = {}
        retired_by_project = {}

        for crd in self.config.credits.values():
            if crd.org_id != org_id:
                continue
            if crd.status == "held":
                held_tco2e += crd.quantity
                held_by_registry[crd.registry] = held_by_registry.get(crd.registry, 0.0) + crd.quantity
                held_by_project[crd.project_type] = held_by_project.get(crd.project_type, 0.0) + crd.quantity
            elif crd.status == "retired":
                retired_tco2e += crd.quantity
                retired_by_registry[crd.registry] = retired_by_registry.get(crd.registry, 0.0) + crd.quantity
                retired_by_project[crd.project_type] = retired_by_project.get(crd.project_type, 0.0) + crd.quantity

        return {
            "held": {
                "total_tco2e": held_tco2e,
                "registries": held_by_registry,
                "project_types": held_by_project,
            },
            "retired": {
                "total_tco2e": retired_tco2e,
                "registries": retired_by_registry,
                "project_types": retired_by_project,
            },
            "available": {
                "total_tco2e": held_tco2e,
            },
        }

    # ======================================================================
    # TOOLS — Compliance Reports
    # ======================================================================

    @tool
    def generate_report(self, inventory_id: str, framework: str, title: str) -> dict:
        """Generates a compliance report from a locked inventory.

        Args:
            inventory_id: Source locked inventory identifier.
            framework: Reporting framework (e.g., 'ghg_protocol', 'cdp').
            title: Report title (1-500 chars).

        Returns:
            The created ComplianceReport dict.

        Raises:
            ValueError: INVENTORY_NOT_LOCKED if inventory not locked.
            ValueError: MISSING_DATA if required data incomplete.
        """
        inv = self.config.inventories.get(inventory_id)
        if inv is None:
            raise ValueError("NOT_FOUND")
        if inv.status != "locked":
            raise ValueError("INVENTORY_NOT_LOCKED")

        self._recompute_inventory_totals(inventory_id)

        # Compute totals
        s1 = inv.total_scope_1
        s2l = inv.total_scope_2_location
        s2m = inv.total_scope_2_market
        s3 = inv.total_scope_3
        gross = s1 + s2l + s2m + s3

        # Sum retired credits for this inventory year (G21)
        offsets_kg = 0.0
        for crd in self.config.credits.values():
            if crd.status == "retired" and crd.retirement_date is not None:
                # Check if org matches and vintage <= inventory year (G31)
                if crd.org_id == inv.org_id and crd.vintage_year <= inv.reporting_year:
                    offsets_kg += crd.quantity * 1000  # convert tCO2e to kg

        # G32: Cap offsets at gross
        offsets_kg = min(offsets_kg, gross)

        net = gross - offsets_kg

        # Scope 3 breakdown
        s3_breakdown = {}
        uncertainty_notes = []
        for est in self.config.estimates.values():
            if est.inventory_id == inventory_id:
                if est.scope_3_category is not None:
                    cat_key = f"category_{est.scope_3_category}"
                    s3_breakdown[cat_key] = s3_breakdown.get(cat_key, 0.0) + est.co2e_kg
                # G33: Flag spend_based and extrapolated
                if est.data_quality in ("spend_based", "extrapolated"):
                    note = f"Estimate {est.estimate_id} uses {est.data_quality} data quality"
                    if note not in uncertainty_notes:
                        uncertainty_notes.append(note)

        # Year-over-year change
        yoy_change = None
        if inv.base_year_inventory_id:
            base_inv = self.config.inventories.get(inv.base_year_inventory_id)
            if base_inv and base_inv.status == "locked":
                self._recompute_inventory_totals(base_inv.inventory_id)
                base_total = base_inv.total_scope_1 + base_inv.total_scope_2_location + base_inv.total_scope_3
                if base_total > 0:
                    yoy_change = ((gross - base_total) / base_total) * 100.0

        rpt_id = self._next_id("rpt_", "report_counter")
        now = self._now()
        report = ComplianceReport(
            report_id=rpt_id,
            org_id=inv.org_id,
            inventory_id=inventory_id,
            framework=framework,
            title=title,
            status="generated",
            total_scope_1_kg=s1,
            total_scope_2_location_kg=s2l,
            total_scope_2_market_kg=s2m,
            total_scope_3_kg=s3,
            total_gross_kg=gross,
            offsets_kg=offsets_kg,
            net_kg=net,
            scope_3_breakdown=s3_breakdown,
            year_over_year_change_pct=yoy_change,
            generated_at=now,
            uncertainty_notes=uncertainty_notes,
        )
        self.config.reports[rpt_id] = report
        return report.model_dump()

    @tool
    def get_report(self, report_id: str) -> dict:
        """Returns a ComplianceReport with all computed fields.

        Args:
            report_id: Report identifier.

        Returns:
            ComplianceReport dict.

        Raises:
            ValueError: NOT_FOUND if report does not exist.
        """
        report = self.config.reports.get(report_id)
        if report is None:
            raise ValueError("NOT_FOUND")
        return report.model_dump()

    @tool
    def list_reports(self, org_id: Optional[str] = None,
                     framework: Optional[str] = None,
                     status: Optional[str] = None,
                     page: int = 1, per_page: int = 20) -> dict:
        """Returns a filtered paginated list of ComplianceReports.

        Args:
            org_id: Filter by organization.
            framework: Filter by framework.
            status: Filter by status.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dict with 'reports' and 'total'.
        """
        items = []
        for rpt in sorted(self.config.reports.values(), key=lambda x: x.report_id):
            if org_id is not None and rpt.org_id != org_id:
                continue
            if framework is not None and rpt.framework != framework:
                continue
            if status is not None and rpt.status != status:
                continue
            items.append(rpt.model_dump())
        result = self._paginate(items, page, min(per_page, 100))
        return {"reports": result["items"], "total": result["total"]}

    @tool
    def finalize_report(self, report_id: str) -> dict:
        """Transitions a report from 'generated' to 'finalized'.

        Args:
            report_id: Report identifier.

        Returns:
            Updated ComplianceReport dict.

        Raises:
            ValueError: INVALID_STATE if not in 'generated' status.
        """
        report = self.config.reports.get(report_id)
        if report is None:
            raise ValueError("NOT_FOUND")
        if report.status != "generated":
            raise ValueError("INVALID_STATE")

        report.status = "finalized"
        return report.model_dump()


TOOL_CLASS = CarbonLedger
