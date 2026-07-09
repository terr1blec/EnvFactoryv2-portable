"""
CarbonLedger - Carbon Accounting and ESG Management Platform
"""

import re
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from typing_extensions import Self

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper Constants
# ---------------------------------------------------------------------------

SCOPE_BY_SOURCE_TYPE = {
    "stationary_combustion": "1",
    "mobile_combustion": "1",
    "process_emission": "1",
    "fugitive_emission": "1",
    "purchased_electricity": "2",
    "purchased_steam": "2",
    "purchased_heating": "2",
    "purchased_cooling": "2",
}

VALID_SOURCE_TYPES = set(SCOPE_BY_SOURCE_TYPE.keys())

VALID_INDUSTRIES = {"MFG", "TEC", "FIN", "ENE", "AGR", "TRA", "HEA", "OTH"}

VALID_ORG_BOUNDARIES = {"equity_share", "financial_control", "operational_control"}

VALID_FACILITY_TYPES = {"office", "factory", "warehouse", "retail", "data_center", "fleet", "other"}

VALID_FACILITY_STATUSES = {"active", "inactive", "sold", "closed"}

VALID_FACTOR_SOURCES = {"DEFRA", "EPA", "GLEC", "IPCC", "IEA"}

VALID_UNIT_TYPES = {"weight", "energy", "volume", "money", "distance", "count", "area"}

VALID_CALCULATION_METHODS = {"ar4", "ar5", "ar6"}

VALID_INVENTORY_STATUSES = {"draft", "in_review", "locked", "verified", "archived"}

VALID_CREDIT_REGISTRIES = {"verra_vcs", "gold_standard", "acr", "car", "art", "isometric"}

VALID_CREDIT_STATUSES = {"issued", "held", "transferred", "retired", "cancelled"}

VALID_CREDIT_PROJECT_TYPES = {
    "renewable_energy", "forestry", "methane_capture", "energy_efficiency",
    "blue_carbon", "technology_removal", "soil_carbon", "other"
}

VALID_DATA_QUALITY_TIERS = {"measured", "estimated", "supplier_specific", "spend_based", "extrapolated"}

VALID_TARGET_TYPES = {"near_term", "net_zero"}

VALID_TARGET_STATUSES = {"committed", "submitted", "validated", "active", "achieved", "expired"}

VALID_TARGET_METHODS = {"absolute", "intensity", "supplier_engagement", "renewable_energy"}

VALID_REPORT_FRAMEWORKS = {"ghg_protocol", "csrd_esrs", "cdp", "tcfd", "sec", "sbti_progress"}

VALID_REPORT_STATUSES = {"draft", "generated", "reviewed", "finalized", "submitted"}

VALID_ASSURANCE_TYPES = {"limited", "reasonable", "none"}

VALID_DATA_QUALITY_STAMPS = {"actual", "estimated", "forecast"}

VALID_SIGNAL_TYPES = {"moer", "aoer", "grid_intensity"}

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class Organization(BaseModel):
    """An organization that tracks its GHG emissions."""

    org_id: str = Field(default="", description="Unique organization identifier, auto-generated with prefix org_")
    name: str = Field(..., min_length=1, max_length=255, description="Legal entity name, unique")
    industry: str = Field(..., description="Industry classification from reference list (e.g., MFG, TEC, FIN)")
    reporting_year: str = Field(..., description="End date of current reporting period in ISO date format YYYY-MM-DD")
    base_year: int = Field(..., ge=2000, le=2029, description="GHG inventory base year")
    organizational_boundary: str = Field(default="operational_control", description="Consolidation approach per GHG Protocol")
    currency: str = Field(default="USD", description="Reporting currency in ISO 4217")
    created_at: str = Field(default="", description="Creation timestamp in ISO 8601 format, auto-populated")

    @field_validator("org_id")
    @classmethod
    def validate_org_id(cls, v: str) -> str:
        if v and not v.startswith("org_"):
            raise ValueError("org_id must start with 'org_'")
        return v

    @field_validator("industry")
    @classmethod
    def validate_industry(cls, v: str) -> str:
        if v not in VALID_INDUSTRIES:
            raise ValueError(f"Invalid industry '{v}'. Must be one of {sorted(VALID_INDUSTRIES)}")
        return v

    @field_validator("organizational_boundary")
    @classmethod
    def validate_boundary(cls, v: str) -> str:
        if v not in VALID_ORG_BOUNDARIES:
            raise ValueError(f"Invalid boundary '{v}'. Must be one of {sorted(VALID_ORG_BOUNDARIES)}")
        return v

    @field_validator("reporting_year")
    @classmethod
    def validate_reporting_year(cls, v: str) -> str:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError("reporting_year must be in YYYY-MM-DD format")
        return v


class Facility(BaseModel):
    """A physical location or operation owned/operated by an organization."""

    facility_id: str = Field(default="", description="Unique facility identifier, auto-generated with prefix fac_")
    org_id: str = Field(..., description="Foreign key to Organization")
    name: str = Field(..., min_length=1, max_length=200, description="Facility name, unique per organization")
    country: str = Field(..., pattern=r"^[A-Z]{2}$", description="Country of operation, ISO 3166-1 alpha-2")
    facility_type: str = Field(default="office", description="Classification: office, factory, warehouse, retail, data_center, fleet, other")
    square_meters: Optional[float] = Field(default=None, ge=0, description="Floor area in square meters")
    status: str = Field(default="active", description="Operational status: active, inactive, sold, closed")
    created_at: str = Field(default="", description="Creation timestamp in ISO 8601 format")

    @field_validator("facility_id")
    @classmethod
    def validate_facility_id(cls, v: str) -> str:
        if v and not v.startswith("fac_"):
            raise ValueError("facility_id must start with 'fac_'")
        return v

    @field_validator("facility_type")
    @classmethod
    def validate_facility_type(cls, v: str) -> str:
        if v not in VALID_FACILITY_TYPES:
            raise ValueError(f"Invalid facility_type '{v}'. Must be one of {sorted(VALID_FACILITY_TYPES)}")
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        if v not in VALID_FACILITY_STATUSES:
            raise ValueError(f"Invalid facility status '{v}'. Must be one of {sorted(VALID_FACILITY_STATUSES)}")
        return v


class EmissionSource(BaseModel):
    """A specific source of GHG emissions within a facility."""

    source_id: str = Field(default="", description="Unique identifier, auto-generated with prefix src_")
    facility_id: str = Field(..., description="Foreign key to Facility")
    source_type: str = Field(..., description="Category: stationary_combustion, mobile_combustion, process_emission, fugitive_emission, purchased_electricity, purchased_steam, purchased_heating, purchased_cooling")
    scope: str = Field(default="", description="GHG Protocol scope (1, 2, or 3), computed from source_type")
    name: str = Field(..., min_length=1, max_length=200, description="Descriptive name")
    fuel_type: Optional[str] = Field(default=None, description="Fuel type if stationary/mobile combustion")
    equipment_type: Optional[str] = Field(default=None, description="Specific equipment model")
    is_active: bool = Field(default=True, description="Whether source is currently contributing")
    created_at: str = Field(default="", description="Creation timestamp, ISO 8601, auto-populated")

    @field_validator("source_id")
    @classmethod
    def validate_source_id(cls, v: str) -> str:
        if v and not v.startswith("src_"):
            raise ValueError("source_id must start with 'src_'")
        return v

    @field_validator("source_type")
    @classmethod
    def validate_source_type(cls, v: str) -> str:
        if v not in VALID_SOURCE_TYPES:
            raise ValueError(f"Invalid source_type '{v}'. Must be one of {sorted(VALID_SOURCE_TYPES)}")
        return v

    @model_validator(mode="after")
    def set_scope(self) -> Self:
        if not self.scope:
            self.scope = SCOPE_BY_SOURCE_TYPE.get(self.source_type, "3")
        return self


class EmissionFactor(BaseModel):
    """An emission factor linking activity data to GHG emissions."""

    factor_id: str = Field(default="", description="Unique emission factor identifier, auto-generated")
    activity_id: str = Field(..., min_length=1, max_length=100, description="Machine-readable activity identifier")
    name: str = Field(..., min_length=1, max_length=500, description="Human-readable factor name")
    category: str = Field(..., description="Activity category (Electricity, Fuel, Freight, etc.)")
    sector: str = Field(..., description="Economic sector")
    source: str = Field(..., description="Data source organization: DEFRA, EPA, GLEC, IPCC, IEA")
    source_dataset: Optional[str] = Field(default=None, description="Specific dataset name")
    year: int = Field(..., ge=1990, le=2029, description="Publication/relevance year")
    region: str = Field(default="GLOBAL", description="Geographic applicability, ISO alpha-2 or regional code")
    co2e_per_unit: float = Field(..., gt=0, description="kg CO₂e per unit of activity")
    unit_type: str = Field(..., description="Type of activity unit: weight, energy, volume, money, distance, count, area")
    unit: str = Field(..., description="Specific activity unit (e.g., kWh, kg, liter, km, tonne_km)")
    scope: str = Field(..., description="GHG Protocol scope(s) this factor applies to: 1, 2, 3, 3.1, 3.3, etc.")
    source_lca_activity: Optional[str] = Field(default=None, description="Lifecycle stage (well_to_tank, tank_to_wheel, cradle_to_gate)")
    calculation_method: str = Field(..., description="IPCC GWP methodology version: ar4, ar5, ar6")
    data_quality_flags: List[str] = Field(default_factory=list, description="List of flags for data quality issues, max 5 items")
    is_active: bool = Field(default=True, description="Whether factor is current")

    @field_validator("source")
    @classmethod
    def validate_source(cls, v: str) -> str:
        if v.upper() not in {s.upper() for s in VALID_FACTOR_SOURCES}:
            raise ValueError(f"Invalid source '{v}'. Must be one of {sorted(VALID_FACTOR_SOURCES)}")
        return v.upper()

    @field_validator("unit_type")
    @classmethod
    def validate_unit_type(cls, v: str) -> str:
        if v not in VALID_UNIT_TYPES:
            raise ValueError(f"Invalid unit_type '{v}'. Must be one of {sorted(VALID_UNIT_TYPES)}")
        return v

    @field_validator("calculation_method")
    @classmethod
    def validate_calc_method(cls, v: str) -> str:
        if v not in VALID_CALCULATION_METHODS:
            raise ValueError(f"Invalid calculation_method '{v}'. Must be one of {sorted(VALID_CALCULATION_METHODS)}")
        return v

    @field_validator("data_quality_flags")
    @classmethod
    def validate_flags_length(cls, v: List[str]) -> List[str]:
        if len(v) > 5:
            raise ValueError("data_quality_flags must have at most 5 items")
        return v


class EmissionInventory(BaseModel):
    """A yearly GHG emissions inventory for an organization."""

    inventory_id: str = Field(default="", description="Unique inventory identifier, auto-generated with prefix inv_")
    org_id: str = Field(..., description="Foreign key to Organization")
    reporting_year: int = Field(..., ge=2000, le=2029, description="Calendar/fiscal year of inventory")
    status: str = Field(default="draft", description="Lifecycle state: draft, in_review, locked, verified, archived")
    total_scope_1: float = Field(default=0.0, ge=0, description="Sum of all Scope 1 estimates in kg CO₂e, computed")
    total_scope_2_location: float = Field(default=0.0, ge=0, description="Scope 2 location-based total in kg CO₂e, computed")
    total_scope_2_market: float = Field(default=0.0, ge=0, description="Scope 2 market-based total in kg CO₂e, computed")
    total_scope_3: float = Field(default=0.0, ge=0, description="Sum of all Scope 3 estimates in kg CO₂e, computed")
    base_year_inventory_id: Optional[str] = Field(default=None, description="Foreign key to EmissionInventory for base year reference")
    locked_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when inventory was locked")
    verified_by: Optional[str] = Field(default=None, description="Third-party verifier name")
    notes: str = Field(default="", max_length=5000, description="Inventory notes")
    created_at: str = Field(default="", description="Creation timestamp, ISO 8601, auto-populated")

    @field_validator("inventory_id")
    @classmethod
    def validate_inventory_id(cls, v: str) -> str:
        if v and not v.startswith("inv_"):
            raise ValueError("inventory_id must start with 'inv_'")
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        if v not in VALID_INVENTORY_STATUSES:
            raise ValueError(f"Invalid inventory status '{v}'. Must be one of {sorted(VALID_INVENTORY_STATUSES)}")
        return v


class EmissionEstimate(BaseModel):
    """A calculated emission estimate for a specific activity."""

    estimate_id: str = Field(default="", description="Unique estimate identifier, auto-generated with prefix est_")
    inventory_id: str = Field(..., description="Foreign key to EmissionInventory")
    facility_id: str = Field(..., description="Foreign key to Facility")
    source_id: Optional[str] = Field(default=None, description="Foreign key to EmissionSource")
    factor_id: str = Field(..., description="Foreign key to EmissionFactor")
    scope: str = Field(default="", description="GHG Protocol scope (1, 2, 3), derived from source/factor")
    scope_3_category: Optional[int] = Field(default=None, ge=1, le=15, description="Scope 3 category number (1-15)")
    activity_data_value: float = Field(..., gt=0, description="Activity quantity")
    activity_data_unit: str = Field(..., description="Unit of activity (e.g., kWh, kg, km, liter)")
    co2e_kg: float = Field(default=0.0, ge=0, description="Result in kg CO₂e, computed as activity_value x factor.co2e_per_unit")
    calculation_method: str = Field(default="ar6", description="IPCC method used: ar4, ar5, ar6")
    data_quality: str = Field(default="estimated", description="Data quality tier: measured, estimated, supplier_specific, spend_based, extrapolated")
    effective_date: str = Field(..., description="ISO 8601 date when the activity occurred")
    created_at: str = Field(default="", description="When estimate was calculated, ISO 8601, auto-populated")

    @field_validator("estimate_id")
    @classmethod
    def validate_estimate_id(cls, v: str) -> str:
        if v and not v.startswith("est_"):
            raise ValueError("estimate_id must start with 'est_'")
        return v

    @field_validator("data_quality")
    @classmethod
    def validate_data_quality(cls, v: str) -> str:
        if v not in VALID_DATA_QUALITY_TIERS:
            raise ValueError(f"Invalid data_quality '{v}'. Must be one of {sorted(VALID_DATA_QUALITY_TIERS)}")
        return v

    @field_validator("calculation_method")
    @classmethod
    def validate_calc_method(cls, v: str) -> str:
        if v not in VALID_CALCULATION_METHODS:
            raise ValueError(f"Invalid calculation_method '{v}'. Must be one of {sorted(VALID_CALCULATION_METHODS)}")
        return v


class GridRegion(BaseModel):
    """An electricity grid region with emissions intensity data."""

    region_code: str = Field(..., min_length=3, max_length=20, description="Grid region identifier (e.g., CAISO_NORTH, PJM)")
    region_name: str = Field(..., min_length=1, max_length=200, description="Human-readable name")
    country: str = Field(..., pattern=r"^[A-Z]{2}$", description="Country, ISO 3166-1 alpha-2")
    grid_intensity_gco2_per_kwh: float = Field(..., ge=0, description="Average grid intensity in g CO₂e/kWh")
    marginal_intensity_gco2_per_kwh: Optional[float] = Field(default=None, ge=0, description="Marginal operating emissions rate (MOER) in g CO₂e/kWh")
    data_source: str = Field(..., description="Source: ember, epa_egrid, watt_time, defra")
    data_year: int = Field(..., ge=2000, le=2029, description="Year of the intensity data")
    is_clean_grid: bool = Field(default=False, description="Whether intensity < 100 gCO₂/kWh, computed")

    @model_validator(mode="after")
    def compute_clean_grid(self) -> Self:
        self.is_clean_grid = self.grid_intensity_gco2_per_kwh < 100
        return self


class GridHistoricalDataPoint(BaseModel):
    """A single time-series data point for grid emissions."""

    datapoint_id: str = Field(default="", description="Unique identifier, auto-generated")
    region_code: str = Field(..., description="Foreign key to GridRegion")
    timestamp: str = Field(..., description="ISO 8601 time of measurement")
    moer_co2_lbs_per_mwh: Optional[float] = Field(default=None, description="Marginal operating emissions rate in lbs CO₂/MWh")
    aoer_co2_lbs_per_mwh: Optional[float] = Field(default=None, description="Average operating emissions rate in lbs CO₂/MWh")
    grid_intensity_gco2_per_kwh: Optional[float] = Field(default=None, ge=0, description="Grid intensity in g/kWh")
    percent_renewable: Optional[float] = Field(default=None, ge=0, le=100, description="Percentage renewable generation at time")
    data_quality: str = Field(default="actual", description="Data quality stamp: actual, estimated, forecast")

    @field_validator("data_quality")
    @classmethod
    def validate_dq(cls, v: str) -> str:
        if v not in VALID_DATA_QUALITY_STAMPS:
            raise ValueError(f"Invalid data_quality '{v}'. Must be one of {sorted(VALID_DATA_QUALITY_STAMPS)}")
        return v


class ReductionTarget(BaseModel):
    """A science-based emissions reduction target."""

    target_id: str = Field(default="", description="Unique target identifier, auto-generated with prefix tgt_")
    org_id: str = Field(..., description="Foreign key to Organization")
    target_type: str = Field(..., description="SBTi target classification: near_term, net_zero")
    scope_coverage: List[str] = Field(..., min_length=1, description="Which scopes covered: scope_1, scope_2, scope_3 (min 1 item)")
    base_year: int = Field(..., ge=2000, le=2029, description="Reference year for reduction")
    base_year_emissions_kg: float = Field(default=0.0, gt=0, description="Total emissions in base year for covered scopes, >0")
    target_year: int = Field(..., ge=2000, le=2100, description="Year target must be achieved")
    reduction_pct: float = Field(..., ge=0, le=100, description="Required reduction percentage, 0-100")
    target_type_method: str = Field(default="absolute", description="Method: absolute, intensity, supplier_engagement, renewable_energy")
    intensity_metric: Optional[str] = Field(default=None, description="e.g., kgCO2e_per_revenue, kgCO2e_per_unit")
    intensity_base_value: Optional[float] = Field(default=None, description="Baseline intensity")
    intensity_target_value: Optional[float] = Field(default=None, description="Target intensity")
    status: str = Field(default="committed", description="Lifecycle: committed, submitted, validated, active, achieved, expired")
    validation_body: Optional[str] = Field(default=None, description="SBTi or other validation body")
    validation_date: Optional[str] = Field(default=None, description="ISO 8601 date when validated")
    progress_pct: float = Field(default=0.0, ge=0, le=100, description="Progress toward target, computed 0-100")
    notes: str = Field(default="", max_length=2000, description="Target notes")

    @field_validator("target_id")
    @classmethod
    def validate_target_id(cls, v: str) -> str:
        if v and not v.startswith("tgt_"):
            raise ValueError("target_id must start with 'tgt_'")
        return v

    @field_validator("target_type")
    @classmethod
    def validate_target_type(cls, v: str) -> str:
        if v not in VALID_TARGET_TYPES:
            raise ValueError(f"Invalid target_type '{v}'. Must be one of {sorted(VALID_TARGET_TYPES)}")
        return v

    @field_validator("status")
    @classmethod
    def validate_target_status(cls, v: str) -> str:
        if v not in VALID_TARGET_STATUSES:
            raise ValueError(f"Invalid status '{v}'. Must be one of {sorted(VALID_TARGET_STATUSES)}")
        return v

    @field_validator("target_type_method")
    @classmethod
    def validate_target_method(cls, v: str) -> str:
        if v not in VALID_TARGET_METHODS:
            raise ValueError(f"Invalid target_type_method '{v}'. Must be one of {sorted(VALID_TARGET_METHODS)}")
        return v

    @field_validator("scope_coverage")
    @classmethod
    def validate_scope_coverage(cls, v: List[str]) -> List[str]:
        allowed = {"scope_1", "scope_2", "scope_3"}
        for s in v:
            if s not in allowed:
                raise ValueError(f"Invalid scope '{s}' in scope_coverage. Must be one of {sorted(allowed)}")
        return v


class CarbonCredit(BaseModel):
    """A carbon credit representing one tonne of CO₂e reduction or removal."""

    credit_id: str = Field(default="", description="Unique identifier, auto-generated with prefix crd_")
    org_id: str = Field(..., description="Foreign key to Organization (current holder)")
    serial_number: str = Field(..., min_length=1, max_length=100, description="Registry serial number, unique")
    registry: str = Field(..., description="Issuing registry: verra_vcs, gold_standard, acr, car, art, isometric")
    project_id: Optional[str] = Field(default=None, description="Registry project ID")
    project_name: str = Field(..., min_length=1, max_length=500, description="Project name")
    project_type: str = Field(..., description="Type: renewable_energy, forestry, methane_capture, energy_efficiency, blue_carbon, technology_removal, soil_carbon, other")
    vintage_year: int = Field(..., ge=2000, le=2029, description="Year credits were generated")
    quantity: float = Field(..., gt=0, description="Tonnes CO₂e, >0, up to 2 decimal places")
    unit: str = Field(default="tCO2e", description="Unit of measure, usually tCO2e")
    certification_standard: Optional[str] = Field(default=None, description="Additional certification")
    status: str = Field(default="held", description="Current lifecycle state: issued, held, transferred, retired, cancelled")
    acquisition_date: Optional[str] = Field(default=None, description="ISO 8601 date when acquired")
    retirement_date: Optional[str] = Field(default=None, description="ISO 8601 date when retired")
    retirement_reason: Optional[str] = Field(default=None, description="Reason for retirement")
    retirement_beneficiary: Optional[str] = Field(default=None, description="Entity on whose behalf retired")
    cost_per_tonne: Optional[float] = Field(default=None, ge=0, description="Cost in reporting currency per tonne")
    currency: str = Field(default="USD", description="Currency of cost, ISO 4217")
    notes: str = Field(default="", max_length=2000, description="Additional notes")

    @field_validator("credit_id")
    @classmethod
    def validate_credit_id(cls, v: str) -> str:
        if v and not v.startswith("crd_"):
            raise ValueError("credit_id must start with 'crd_'")
        return v

    @field_validator("registry")
    @classmethod
    def validate_registry(cls, v: str) -> str:
        if v not in VALID_CREDIT_REGISTRIES:
            raise ValueError(f"Invalid registry '{v}'. Must be one of {sorted(VALID_CREDIT_REGISTRIES)}")
        return v

    @field_validator("project_type")
    @classmethod
    def validate_project_type(cls, v: str) -> str:
        if v not in VALID_CREDIT_PROJECT_TYPES:
            raise ValueError(f"Invalid project_type '{v}'. Must be one of {sorted(VALID_CREDIT_PROJECT_TYPES)}")
        return v

    @field_validator("status")
    @classmethod
    def validate_credit_status(cls, v: str) -> str:
        if v not in VALID_CREDIT_STATUSES:
            raise ValueError(f"Invalid credit status '{v}'. Must be one of {sorted(VALID_CREDIT_STATUSES)}")
        return v


class ComplianceReport(BaseModel):
    """A compliance report generated from a locked inventory."""

    report_id: str = Field(default="", description="Unique report identifier, auto-generated with prefix rpt_")
    org_id: str = Field(..., description="Foreign key to Organization")
    inventory_id: str = Field(..., description="Foreign key to EmissionInventory")
    framework: str = Field(..., description="Reporting framework: ghg_protocol, csrd_esrs, cdp, tcfd, sec, sbti_progress")
    title: str = Field(..., min_length=1, max_length=500, description="Report title")
    status: str = Field(default="generated", description="Report lifecycle: draft, generated, reviewed, finalized, submitted")
    total_scope_1_kg: float = Field(default=0.0, ge=0, description="Scope 1 total in kg CO₂e, computed")
    total_scope_2_location_kg: float = Field(default=0.0, ge=0, description="Scope 2 location-based in kg CO₂e, computed")
    total_scope_2_market_kg: float = Field(default=0.0, ge=0, description="Scope 2 market-based in kg CO₂e, computed")
    total_scope_3_kg: float = Field(default=0.0, ge=0, description="Scope 3 total in kg CO₂e, computed")
    total_gross_kg: float = Field(default=0.0, ge=0, description="Gross total emissions in kg CO₂e, computed")
    offsets_kg: float = Field(default=0.0, ge=0, description="Offset amount claimed from retired credits in kg CO₂e, computed")
    net_kg: float = Field(default=0.0, description="Net total after offsets in kg CO₂e, computed")
    scope_3_breakdown: Dict[str, float] = Field(default_factory=dict, description="Per-category scope 3 totals, computed")
    year_over_year_change_pct: Optional[float] = Field(default=None, description="Change from prior year percentage")
    assurance_type: str = Field(default="none", description="Assurance level: limited, reasonable, none")
    generated_at: str = Field(default="", description="ISO 8601 timestamp of generation, auto-populated")

    @field_validator("report_id")
    @classmethod
    def validate_report_id(cls, v: str) -> str:
        if v and not v.startswith("rpt_"):
            raise ValueError("report_id must start with 'rpt_'")
        return v

    @field_validator("framework")
    @classmethod
    def validate_framework(cls, v: str) -> str:
        if v not in VALID_REPORT_FRAMEWORKS:
            raise ValueError(f"Invalid framework '{v}'. Must be one of {sorted(VALID_REPORT_FRAMEWORKS)}")
        return v

    @field_validator("status")
    @classmethod
    def validate_report_status(cls, v: str) -> str:
        if v not in VALID_REPORT_STATUSES:
            raise ValueError(f"Invalid report status '{v}'. Must be one of {sorted(VALID_REPORT_STATUSES)}")
        return v

    @field_validator("assurance_type")
    @classmethod
    def validate_assurance(cls, v: str) -> str:
        if v not in VALID_ASSURANCE_TYPES:
            raise ValueError(f"Invalid assurance_type '{v}'. Must be one of {sorted(VALID_ASSURANCE_TYPES)}")
        return v


class CarbonLedgerScenario(BaseModel):
    """Top-level scenario model holding the full CarbonLedger state.

    Accepts an empty dict and produces a valid state with all defaults.
    """

    current_time: str = Field(
        default="2025-01-01T00:00:00Z",
        description="Current time as an ISO-8601 string"
    )
    orgs: Dict[str, Organization] = Field(
        default_factory=dict,
        description="Organizations keyed by org_id"
    )
    facilities: Dict[str, Facility] = Field(
        default_factory=dict,
        description="Facilities keyed by facility_id"
    )
    emission_sources: Dict[str, EmissionSource] = Field(
        default_factory=dict,
        description="Emission sources keyed by source_id"
    )
    emission_factors: Dict[str, EmissionFactor] = Field(
        default_factory=dict,
        description="Emission factors keyed by factor_id"
    )
    emission_inventories: Dict[str, EmissionInventory] = Field(
        default_factory=dict,
        description="Emission inventories keyed by inventory_id"
    )
    emission_estimates: Dict[str, EmissionEstimate] = Field(
        default_factory=dict,
        description="Emission estimates keyed by estimate_id"
    )
    grid_regions: Dict[str, GridRegion] = Field(
        default_factory=dict,
        description="Grid regions keyed by region_code"
    )
    grid_data_points: Dict[str, GridHistoricalDataPoint] = Field(
        default_factory=dict,
        description="Grid historical data points keyed by datapoint_id"
    )
    reduction_targets: Dict[str, ReductionTarget] = Field(
        default_factory=dict,
        description="Reduction targets keyed by target_id"
    )
    carbon_credits: Dict[str, CarbonCredit] = Field(
        default_factory=dict,
        description="Carbon credits keyed by credit_id"
    )
    compliance_reports: Dict[str, ComplianceReport] = Field(
        default_factory=dict,
        description="Compliance reports keyed by report_id"
    )

    # Counters for ID generation (private by convention, used internally)
    _org_counter: int = 0
    _fac_counter: int = 0
    _src_counter: int = 0
    _inv_counter: int = 0
    _est_counter: int = 0
    _tgt_counter: int = 0
    _crd_counter: int = 0
    _rpt_counter: int = 0
    _dp_counter: int = 0


# Rebuild the main model to resolve forward references
CarbonLedgerScenario.model_rebuild()


DATABASE_SCHEMA = [
    Organization,
    Facility,
    EmissionSource,
    EmissionFactor,
    EmissionInventory,
    EmissionEstimate,
    GridRegion,
    GridHistoricalDataPoint,
    ReductionTarget,
    CarbonCredit,
    ComplianceReport,
    CarbonLedgerScenario,
]

# ---------------------------------------------------------------------------
# Default Emission Factors (pre-populated into every new environment)
# ---------------------------------------------------------------------------

_DEFAULT_FACTORS: List[dict] = [
    {
        "activity_id": "electricity-supply_grid-source_residual_mix",
        "name": "Residual grid mix - kWh",
        "category": "Electricity",
        "sector": "Energy",
        "source": "DEFRA",
        "source_dataset": "2024 UK Government Conversion Factors",
        "year": 2024,
        "region": "GB",
        "co2e_per_unit": 0.21233,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "2",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "electricity-supply_grid-source_US_average",
        "name": "US average grid electricity",
        "category": "Electricity",
        "sector": "Energy",
        "source": "EPA",
        "source_dataset": "eGRID 2022",
        "year": 2024,
        "region": "US",
        "co2e_per_unit": 0.394,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "2",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "fuel-natural_gas-combustion",
        "name": "Natural gas (combusted at source)",
        "category": "Fuel",
        "sector": "Energy",
        "source": "EPA",
        "source_dataset": "EPA GHG Inventory",
        "year": 2024,
        "region": "US",
        "co2e_per_unit": 0.1816,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "1",
        "source_lca_activity": "well_to_tank",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "fuel-diesel-combustion",
        "name": "Diesel (combusted at source)",
        "category": "Fuel",
        "sector": "Energy",
        "source": "DEFRA",
        "source_dataset": "2024 UK Government Conversion Factors",
        "year": 2024,
        "region": "GLOBAL",
        "co2e_per_unit": 2.563,
        "unit_type": "volume",
        "unit": "liter",
        "scope": "1",
        "source_lca_activity": "well_to_tank",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "freight-road-freight_articulated_lorry",
        "name": "Articulated lorry freight (average)",
        "category": "Freight",
        "sector": "Transport",
        "source": "DEFRA",
        "source_dataset": "2024 UK Government Conversion Factors",
        "year": 2024,
        "region": "GB",
        "co2e_per_unit": 0.832,
        "unit_type": "distance",
        "unit": "km",
        "scope": "3",
        "source_lca_activity": "well_to_tank",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "electricity-supply_grid_source_CAISO_NORTH",
        "name": "CAISO North grid intensity",
        "category": "Electricity",
        "sector": "Energy",
        "source": "EPA",
        "source_dataset": "eGRID 2022",
        "year": 2024,
        "region": "US-CA",
        "co2e_per_unit": 0.182,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "2",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "electricity-supply_grid_source_PJM",
        "name": "PJM grid intensity",
        "category": "Electricity",
        "sector": "Energy",
        "source": "EPA",
        "source_dataset": "eGRID 2022",
        "year": 2024,
        "region": "US-PJM",
        "co2e_per_unit": 0.391,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "2",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "fuel-gasoline-combustion",
        "name": "Gasoline (combusted in vehicles)",
        "category": "Fuel",
        "sector": "Transport",
        "source": "EPA",
        "source_dataset": "EPA GHG Inventory",
        "year": 2024,
        "region": "US",
        "co2e_per_unit": 2.32,
        "unit_type": "volume",
        "unit": "liter",
        "scope": "1",
        "source_lca_activity": "well_to_tank",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "electricity-supply_grid_source_EU_average",
        "name": "EU average grid electricity",
        "category": "Electricity",
        "sector": "Energy",
        "source": "IEA",
        "source_dataset": "IEA CO2 Emissions from Fuel Combustion",
        "year": 2024,
        "region": "EU",
        "co2e_per_unit": 0.251,
        "unit_type": "energy",
        "unit": "kWh",
        "scope": "2",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
    {
        "activity_id": "refrigerant-r410a-leakage",
        "name": "R-410A refrigerant leakage",
        "category": "Refrigerant",
        "sector": "Buildings",
        "source": "IPCC",
        "source_dataset": "IPCC AR6 GWP100",
        "year": 2024,
        "region": "GLOBAL",
        "co2e_per_unit": 2088.0,
        "unit_type": "weight",
        "unit": "kg",
        "scope": "1",
        "source_lca_activity": "tank_to_wheel",
        "calculation_method": "ar6",
        "data_quality_flags": [],
        "is_active": True,
    },
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class CarbonLedger:
    """Carbon accounting and ESG management platform enabling organizations to
    track GHG emissions, manage emission factors, set reduction targets,
    handle carbon credits, and generate compliance reports.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Pre-populate emission factors if config does not provide them
        if "emission_factors" not in config or not config.get("emission_factors"):
            config["emission_factors"] = {}

        scenario = CarbonLedgerScenario(**config)

        # Populate default emission factors if none were provided
        if not scenario.emission_factors:
            for idx, factor_data in enumerate(_DEFAULT_FACTORS):
                fid = f"ef_{idx + 1:04d}"
                scenario.emission_factors[fid] = EmissionFactor(
                    factor_id=fid, **factor_data
                )

        self.config = scenario

    # ------------------------------------------------------------------ #
    # Internal Helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        """Return the configured current ISO-8601 timestamp."""
        return self.config.current_time

    def _new_org_id(self) -> str:
        self.config._org_counter += 1
        return f"org_{self.config._org_counter}"

    def _new_facility_id(self) -> str:
        self.config._fac_counter += 1
        return f"fac_{self.config._fac_counter}"

    def _new_source_id(self) -> str:
        self.config._src_counter += 1
        return f"src_{self.config._src_counter}"

    def _new_inventory_id(self) -> str:
        self.config._inv_counter += 1
        return f"inv_{self.config._inv_counter}"

    def _new_estimate_id(self) -> str:
        self.config._est_counter += 1
        return f"est_{self.config._est_counter}"

    def _new_target_id(self) -> str:
        self.config._tgt_counter += 1
        return f"tgt_{self.config._tgt_counter}"

    def _new_credit_id(self) -> str:
        self.config._crd_counter += 1
        return f"crd_{self.config._crd_counter}"

    def _new_report_id(self) -> str:
        self.config._rpt_counter += 1
        return f"rpt_{self.config._rpt_counter}"

    def _new_datapoint_id(self) -> str:
        self.config._dp_counter += 1
        return f"dp_{self.config._dp_counter}"

    def _recompute_inventory_totals(self, inventory_id: str) -> None:
        """Recompute all totals for an inventory by summing its estimates."""
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            return
        s1 = 0.0
        s2loc = 0.0
        s2mkt = 0.0
        s3 = 0.0
        for est in self.config.emission_estimates.values():
            if est.inventory_id != inventory_id:
                continue
            if est.scope == "1":
                s1 += est.co2e_kg
            elif est.scope == "2":
                s2loc += est.co2e_kg
                s2mkt += est.co2e_kg
            elif est.scope == "3":
                s3 += est.co2e_kg
        inv.total_scope_1 = s1
        inv.total_scope_2_location = s2loc
        inv.total_scope_2_market = s2mkt
        inv.total_scope_3 = s3

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Return a paginated result dictionary."""
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        return {
            "items": page_items,
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": (total + per_page - 1) // per_page if total else 1,
        }

    def _scope_from_factor(self, factor_id: str) -> str:
        """Derive the GHG scope from the factor's scope field."""
        factor = self.config.emission_factors.get(factor_id)
        if not factor:
            return "3"
        base = factor.scope.split(".")[0].strip()
        if base in ("1", "2", "3"):
            return base
        return "3"

    def _update_target_progress(self, target_id: str) -> None:
        """Recompute progress_pct for a reduction target based on latest locked inventory."""
        target = self.config.reduction_targets.get(target_id)
        if not target:
            return

        inventories = [
            inv for inv in self.config.emission_inventories.values()
            if inv.org_id == target.org_id and inv.status == "locked"
        ]
        if not inventories:
            return

        latest_inv = max(inventories, key=lambda x: x.reporting_year)

        current = 0.0
        if "scope_1" in target.scope_coverage:
            current += latest_inv.total_scope_1
        if "scope_2" in target.scope_coverage:
            current += latest_inv.total_scope_2_location
        if "scope_3" in target.scope_coverage:
            current += latest_inv.total_scope_3

        base = target.base_year_emissions_kg
        if base > 0:
            target_kg = base * (1.0 - target.reduction_pct / 100.0)
            if abs(base - target_kg) > 1e-9:
                progress = ((base - current) / (base - target_kg)) * 100.0
                target.progress_pct = max(0.0, min(100.0, progress))
            else:
                target.progress_pct = 100.0 if current <= base else 0.0

    # ------------------------------------------------------------------ #
    # Organization Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_org(
        self,
        name: str,
        industry: str,
        reporting_year: str,
        base_year: int,
        organizational_boundary: str = "operational_control",
        currency: str = "USD",
    ) -> dict:
        """Creates a new organization. Returns the created Organization object.

        Args:
            name: Legal entity name, 1-255 chars, unique.
            industry: Industry classification from reference list.
            reporting_year: End date of current reporting period in ISO date format.
            base_year: GHG inventory base year, 2000-2029.
            organizational_boundary: Consolidation approach: equity_share, financial_control, operational_control.
            currency: Reporting currency in ISO 4217.

        Returns:
            The created Organization as a dictionary.
        """
        for org in self.config.orgs.values():
            if org.name == name:
                raise ValueError(f"Organization with name '{name}' already exists")

        org_id = self._new_org_id()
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
        self.config.orgs[org_id] = org
        return org.model_dump()

    @tool
    def get_org(self, org_id: str) -> dict:
        """Returns the organization with inventory summary and computed rollups.

        Args:
            org_id: Unique organization identifier.

        Returns:
            Organization details with rollup summaries.
        """
        org = self.config.orgs.get(org_id)
        if not org:
            raise ValueError(f"Organization '{org_id}' not found")

        result = org.model_dump()

        inventories = [inv for inv in self.config.emission_inventories.values() if inv.org_id == org_id]
        result["inventory_count"] = len(inventories)
        locked = [inv for inv in inventories if inv.status == "locked"]
        if locked:
            latest = max(locked, key=lambda x: x.reporting_year)
            result["latest_locked_inventory"] = {
                "inventory_id": latest.inventory_id,
                "reporting_year": latest.reporting_year,
                "total_scope_1": latest.total_scope_1,
                "total_scope_2_location": latest.total_scope_2_location,
                "total_scope_2_market": latest.total_scope_2_market,
                "total_scope_3": latest.total_scope_3,
            }

        facilities = [f for f in self.config.facilities.values() if f.org_id == org_id]
        result["facility_count"] = len(facilities)
        result["active_facility_count"] = len([f for f in facilities if f.status == "active"])

        targets = [t for t in self.config.reduction_targets.values() if t.org_id == org_id]
        result["target_count"] = len(targets)

        credits = [c for c in self.config.carbon_credits.values() if c.org_id == org_id]
        result["held_credits"] = sum(c.quantity for c in credits if c.status == "held")
        result["retired_credits"] = sum(c.quantity for c in credits if c.status == "retired")

        return result

    @tool
    def update_org(
        self,
        org_id: str,
        name: Optional[str] = None,
        industry: Optional[str] = None,
        reporting_year: Optional[str] = None,
        base_year: Optional[int] = None,
        organizational_boundary: Optional[str] = None,
        currency: Optional[str] = None,
    ) -> dict:
        """Updates mutable fields of an organization.

        Args:
            org_id: Unique organization identifier.
            name: New legal entity name.
            industry: New industry classification.
            reporting_year: New reporting period end date.
            base_year: New base year.
            organizational_boundary: New consolidation approach.
            currency: New reporting currency.

        Returns:
            The updated Organization as a dictionary.
        """
        org = self.config.orgs.get(org_id)
        if not org:
            raise ValueError(f"Organization '{org_id}' not found")

        if name is not None:
            for o in self.config.orgs.values():
                if o.org_id != org_id and o.name == name:
                    raise ValueError(f"Organization with name '{name}' already exists")
            org.name = name
        if industry is not None:
            org.industry = industry
        if reporting_year is not None:
            org.reporting_year = reporting_year
        if base_year is not None:
            org.base_year = base_year
        if organizational_boundary is not None:
            org.organizational_boundary = organizational_boundary
        if currency is not None:
            org.currency = currency

        return org.model_dump()

    @tool
    def list_orgs(self, page: int = 1, per_page: int = 20) -> dict:
        """Returns a paginated list of organizations.

        Args:
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of organizations.
        """
        items = [org.model_dump() for org in self.config.orgs.values()]
        return self._paginate(items, page, per_page)

    # ------------------------------------------------------------------ #
    # Facility Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_facility(
        self,
        org_id: str,
        name: str,
        country: str,
        facility_type: str = "office",
        square_meters: Optional[float] = None,
    ) -> dict:
        """Creates a new facility in active status. Returns the Facility object.

        Args:
            org_id: Parent organization ID.
            name: Facility name, 1-200 chars, unique per org.
            country: Country of operation, ISO 3166-1 alpha-2.
            facility_type: Classification: office, factory, warehouse, retail, data_center, fleet, other.
            square_meters: Floor area in square meters.

        Returns:
            The created Facility as a dictionary.
        """
        if org_id not in self.config.orgs:
            raise ValueError(f"Organization '{org_id}' not found")

        for fac in self.config.facilities.values():
            if fac.org_id == org_id and fac.name == name:
                raise ValueError(f"Facility with name '{name}' already exists for this organization")

        facility_id = self._new_facility_id()
        now = self._now()
        fac = Facility(
            facility_id=facility_id,
            org_id=org_id,
            name=name,
            country=country.upper(),
            facility_type=facility_type,
            square_meters=square_meters,
            status="active",
            created_at=now,
        )
        self.config.facilities[facility_id] = fac
        return fac.model_dump()

    @tool
    def get_facility(self, facility_id: str) -> dict:
        """Returns the facility with emission source summary.

        Args:
            facility_id: Unique facility identifier.

        Returns:
            Facility details with source summary.
        """
        fac = self.config.facilities.get(facility_id)
        if not fac:
            raise ValueError(f"Facility '{facility_id}' not found")

        result = fac.model_dump()
        sources = [s for s in self.config.emission_sources.values() if s.facility_id == facility_id]
        result["source_count"] = len(sources)
        result["active_source_count"] = len([s for s in sources if s.is_active])
        return result

    @tool
    def update_facility(
        self,
        facility_id: str,
        name: Optional[str] = None,
        country: Optional[str] = None,
        facility_type: Optional[str] = None,
        square_meters: Optional[float] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Updates facility fields. Setting status to closed requires all emission sources to be inactive.

        Args:
            facility_id: Unique facility identifier.
            name: New facility name.
            country: New country.
            facility_type: New classification.
            square_meters: New floor area.
            status: New operational status.

        Returns:
            The updated Facility as a dictionary.
        """
        fac = self.config.facilities.get(facility_id)
        if not fac:
            raise ValueError(f"Facility '{facility_id}' not found")

        if name is not None:
            for f in self.config.facilities.values():
                if f.facility_id != facility_id and f.org_id == fac.org_id and f.name == name:
                    raise ValueError(f"Facility with name '{name}' already exists for this organization")
            fac.name = name
        if country is not None:
            fac.country = country.upper()
        if facility_type is not None:
            fac.facility_type = facility_type
        if square_meters is not None:
            fac.square_meters = square_meters
        if status is not None:
            if status == "closed":
                sources = [s for s in self.config.emission_sources.values() if s.facility_id == facility_id]
                if any(s.is_active for s in sources):
                    raise ValueError("Cannot close facility with active emission sources")
            fac.status = status

        return fac.model_dump()

    @tool
    def list_facilities(
        self,
        org_id: Optional[str] = None,
        status: Optional[str] = None,
        country: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of facilities.

        Args:
            org_id: Filter by organization ID.
            status: Filter by operational status.
            country: Filter by country.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of facilities.
        """
        items = []
        for fac in self.config.facilities.values():
            if org_id is not None and fac.org_id != org_id:
                continue
            if status is not None and fac.status != status:
                continue
            if country is not None and fac.country != country.upper():
                continue
            items.append(fac.model_dump())
        return self._paginate(items, page, per_page)

    # ------------------------------------------------------------------ #
    # Emission Source Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_emission_source(
        self,
        facility_id: str,
        source_type: str,
        name: str,
        fuel_type: Optional[str] = None,
        equipment_type: Optional[str] = None,
    ) -> dict:
        """Creates a new emission source in active status. Validates scope assignment based on source_type.

        Args:
            facility_id: Parent facility ID.
            source_type: Source category: stationary_combustion, mobile_combustion, process_emission, fugitive_emission, purchased_electricity, purchased_steam, purchased_heating, purchased_cooling.
            name: Descriptive name, 1-200 chars.
            fuel_type: Fuel type if applicable, from reference list.
            equipment_type: Specific equipment model.

        Returns:
            The created EmissionSource as a dictionary.
        """
        fac = self.config.facilities.get(facility_id)
        if not fac:
            raise ValueError(f"Facility '{facility_id}' not found")

        source_id = self._new_source_id()
        now = self._now()
        source = EmissionSource(
            source_id=source_id,
            facility_id=facility_id,
            source_type=source_type,
            name=name,
            fuel_type=fuel_type,
            equipment_type=equipment_type,
            is_active=True,
            created_at=now,
        )
        self.config.emission_sources[source_id] = source
        return source.model_dump()

    @tool
    def get_emission_source(self, source_id: str) -> dict:
        """Returns details of an emission source.

        Args:
            source_id: Unique source identifier.

        Returns:
            EmissionSource as a dictionary.
        """
        source = self.config.emission_sources.get(source_id)
        if not source:
            raise ValueError(f"Emission source '{source_id}' not found")
        return source.model_dump()

    @tool
    def list_emission_sources(
        self,
        facility_id: Optional[str] = None,
        scope: Optional[str] = None,
        source_type: Optional[str] = None,
        is_active: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of emission sources.

        Args:
            facility_id: Filter by facility ID.
            scope: Filter by GHG Protocol scope.
            source_type: Filter by source category.
            is_active: Filter by active status.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of emission sources.
        """
        items = []
        for src in self.config.emission_sources.values():
            if facility_id is not None and src.facility_id != facility_id:
                continue
            if scope is not None and src.scope != scope:
                continue
            if source_type is not None and src.source_type != source_type:
                continue
            if is_active is not None and src.is_active != is_active:
                continue
            items.append(src.model_dump())
        return self._paginate(items, page, per_page)

    # ------------------------------------------------------------------ #
    # Emission Factor Tools
    # ------------------------------------------------------------------ #

    @tool
    def search_factors(
        self,
        query: Optional[str] = None,
        activity_id: Optional[str] = None,
        category: Optional[str] = None,
        source: Optional[str] = None,
        region: Optional[str] = None,
        year: Optional[int] = None,
        unit_type: Optional[str] = None,
        calculation_method: Optional[str] = None,
        scope: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Searches the emission factor database by criteria. Sources: DEFRA, EPA, GLEC, IPCC, IEA.

        Args:
            query: Full-text search query (matches name, activity_id, sector).
            activity_id: Filter by exact activity ID.
            category: Filter by activity category.
            source: Filter by data source.
            region: Filter by geographic region.
            year: Filter by publication year.
            unit_type: Filter by activity unit type.
            calculation_method: Filter by IPCC GWP methodology.
            scope: Filter by GHG Protocol scope.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of matching emission factors (max 500 results).
        """
        items = []
        for factor in self.config.emission_factors.values():
            if not factor.is_active:
                continue
            if activity_id is not None and factor.activity_id != activity_id:
                continue
            if category is not None and factor.category.lower() != category.lower():
                continue
            if source is not None and factor.source.upper() != source.upper():
                continue
            if region is not None:
                if factor.region.upper() != region.upper() and factor.region != "GLOBAL":
                    continue
            if year is not None and factor.year != year:
                continue
            if unit_type is not None and factor.unit_type != unit_type:
                continue
            if calculation_method is not None and factor.calculation_method != calculation_method:
                continue
            if scope is not None and factor.scope != scope:
                continue
            if query is not None:
                q = query.lower()
                if q not in factor.name.lower() and q not in factor.activity_id.lower() and q not in factor.sector.lower():
                    continue
            items.append(factor.model_dump())

        # Enforce max 500 results
        items = items[:500]
        return self._paginate(items, page, per_page)

    @tool
    def get_factor(self, factor_id: str) -> dict:
        """Returns full details of an emission factor.

        Args:
            factor_id: Unique emission factor identifier.

        Returns:
            EmissionFactor as a dictionary.
        """
        factor = self.config.emission_factors.get(factor_id)
        if not factor:
            raise ValueError(f"Emission factor '{factor_id}' not found")
        return factor.model_dump()

    # ------------------------------------------------------------------ #
    # Emission Estimate Tools
    # ------------------------------------------------------------------ #

    @tool
    def calculate_estimate(
        self,
        inventory_id: str,
        facility_id: str,
        factor_id: str,
        activity_value: float,
        activity_unit: str,
        effective_date: str,
        source_id: Optional[str] = None,
        data_quality: str = "estimated",
    ) -> dict:
        """Calculates emissions and creates an EmissionEstimate.

        Computes co2e_kg = activity_value x factor.co2e_per_unit.
        Validates unit compatibility. Auto-assigns scope from factor.

        Args:
            inventory_id: Parent inventory ID.
            facility_id: Source facility ID.
            factor_id: Emission factor ID to use.
            activity_value: Activity data quantity, >0.
            activity_unit: Unit of activity (must match factor unit).
            effective_date: ISO 8601 date when activity occurred.
            source_id: Specific emission source ID (nullable).
            data_quality: Data quality tier: measured, estimated, supplier_specific, spend_based, extrapolated.

        Returns:
            The created EmissionEstimate as a dictionary.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")
        if inv.status in ("locked", "verified", "archived"):
            raise ValueError(f"Cannot add estimate to inventory with status '{inv.status}'")

        fac = self.config.facilities.get(facility_id)
        if not fac:
            raise ValueError(f"Facility '{facility_id}' not found")

        factor = self.config.emission_factors.get(factor_id)
        if not factor:
            raise ValueError(f"Emission factor '{factor_id}' not found")

        if source_id is not None:
            if source_id not in self.config.emission_sources:
                raise ValueError(f"Emission source '{source_id}' not found")

        if factor.unit != activity_unit:
            raise ValueError(f"Activity unit '{activity_unit}' does not match factor unit '{factor.unit}'")

        co2e_kg = activity_value * factor.co2e_per_unit
        est_scope = self._scope_from_factor(factor_id)

        estimate_id = self._new_estimate_id()
        now = self._now()
        est = EmissionEstimate(
            estimate_id=estimate_id,
            inventory_id=inventory_id,
            facility_id=facility_id,
            source_id=source_id,
            factor_id=factor_id,
            scope=est_scope,
            activity_data_value=activity_value,
            activity_data_unit=activity_unit,
            co2e_kg=co2e_kg,
            calculation_method=factor.calculation_method,
            data_quality=data_quality,
            effective_date=effective_date,
            created_at=now,
        )
        self.config.emission_estimates[estimate_id] = est
        self._recompute_inventory_totals(inventory_id)

        return est.model_dump()

    @tool
    def batch_calculate_estimates(self, estimates: List[dict]) -> dict:
        """Batch version of calculate_estimate. All-or-nothing transaction. Max 100 estimates per call.

        Args:
            estimates: List of estimate objects, each with inventory_id, facility_id, source_id,
                       factor_id, activity_value, activity_unit, effective_date, data_quality.

        Returns:
            Dictionary with created estimates or error.
        """
        if len(estimates) > 100:
            raise ValueError("Maximum 100 estimates per batch call")

        # Validate all first
        for i, ed in enumerate(estimates):
            inv_id = ed.get("inventory_id")
            fac_id = ed.get("facility_id")
            factor_id = ed.get("factor_id")
            act_val = ed.get("activity_value")
            act_unit = ed.get("activity_unit")

            if inv_id not in self.config.emission_inventories:
                raise ValueError(f"Estimate {i}: Inventory '{inv_id}' not found")
            if self.config.emission_inventories[inv_id].status in ("locked", "verified", "archived"):
                raise ValueError(f"Estimate {i}: Inventory '{inv_id}' is locked/verified/archived")
            if fac_id not in self.config.facilities:
                raise ValueError(f"Estimate {i}: Facility '{fac_id}' not found")
            if factor_id not in self.config.emission_factors:
                raise ValueError(f"Estimate {i}: Factor '{factor_id}' not found")

            factor = self.config.emission_factors[factor_id]
            if factor.unit != act_unit:
                raise ValueError(f"Estimate {i}: Unit '{act_unit}' does not match factor unit '{factor.unit}'")

        # Create all
        created = []
        for ed in estimates:
            inv_id = ed["inventory_id"]
            fac_id = ed["facility_id"]
            factor_id = ed["factor_id"]
            act_val = ed["activity_value"]
            act_unit = ed["activity_unit"]
            eff_date = ed["effective_date"]
            source_id = ed.get("source_id")
            data_q = ed.get("data_quality", "estimated")

            factor = self.config.emission_factors[factor_id]
            co2e_kg = act_val * factor.co2e_per_unit
            est_scope = self._scope_from_factor(factor_id)

            estimate_id = self._new_estimate_id()
            now = self._now()
            est = EmissionEstimate(
                estimate_id=estimate_id,
                inventory_id=inv_id,
                facility_id=fac_id,
                source_id=source_id,
                factor_id=factor_id,
                scope=est_scope,
                activity_data_value=act_val,
                activity_data_unit=act_unit,
                co2e_kg=co2e_kg,
                calculation_method=factor.calculation_method,
                data_quality=data_q,
                effective_date=eff_date,
                created_at=now,
            )
            self.config.emission_estimates[estimate_id] = est
            created.append(est.model_dump())

        # Recompute totals for each unique inventory
        inv_ids = set(e["inventory_id"] for e in estimates)
        for iid in inv_ids:
            self._recompute_inventory_totals(iid)

        return {"created": created, "count": len(created)}

    # ------------------------------------------------------------------ #
    # Inventory Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_inventory(
        self,
        org_id: str,
        reporting_year: int,
        base_year_inventory_id: Optional[str] = None,
    ) -> dict:
        """Creates a new inventory in draft status. Validates no duplicate year per organization.

        Args:
            org_id: Organization ID.
            reporting_year: Calendar/fiscal year of inventory.
            base_year_inventory_id: Reference to previous year's inventory for tracking.

        Returns:
            The created EmissionInventory as a dictionary.
        """
        if org_id not in self.config.orgs:
            raise ValueError(f"Organization '{org_id}' not found")

        for inv in self.config.emission_inventories.values():
            if inv.org_id == org_id and inv.reporting_year == reporting_year:
                raise ValueError(f"Inventory for year {reporting_year} already exists for organization '{org_id}'")

        if base_year_inventory_id is not None:
            if base_year_inventory_id not in self.config.emission_inventories:
                raise ValueError(f"Base year inventory '{base_year_inventory_id}' not found")

        inventory_id = self._new_inventory_id()
        now = self._now()
        inv = EmissionInventory(
            inventory_id=inventory_id,
            org_id=org_id,
            reporting_year=reporting_year,
            status="draft",
            base_year_inventory_id=base_year_inventory_id,
            created_at=now,
        )
        self.config.emission_inventories[inventory_id] = inv
        return inv.model_dump()

    @tool
    def get_inventory(self, inventory_id: str) -> dict:
        """Returns inventory with totals and per-scope breakdown.

        Args:
            inventory_id: Unique inventory identifier.

        Returns:
            Inventory details with totals.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")

        result = inv.model_dump()
        estimates = [e for e in self.config.emission_estimates.values() if e.inventory_id == inventory_id]
        result["estimate_count"] = len(estimates)
        return result

    @tool
    def lock_inventory(self, inventory_id: str) -> dict:
        """Transitions inventory from draft/in_review to locked. Recomputes totals. Blocks further estimate creation.

        Args:
            inventory_id: Unique inventory identifier.

        Returns:
            The locked EmissionInventory as a dictionary.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")

        if inv.status not in ("draft", "in_review"):
            raise ValueError(f"Cannot lock inventory with status '{inv.status}'")

        self._recompute_inventory_totals(inventory_id)
        inv.status = "locked"
        inv.locked_at = self._now()

        # Update progress for targets belonging to the same org
        for target in self.config.reduction_targets.values():
            if target.org_id == inv.org_id:
                self._update_target_progress(target.target_id)

        return inv.model_dump()

    @tool
    def unlock_inventory(self, inventory_id: str) -> dict:
        """Transitions inventory from locked to in_review.

        Args:
            inventory_id: Unique inventory identifier.

        Returns:
            The updated EmissionInventory as a dictionary.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")

        if inv.status != "locked":
            raise ValueError(f"Cannot unlock inventory with status '{inv.status}'")

        inv.status = "in_review"
        inv.locked_at = None
        return inv.model_dump()

    @tool
    def list_inventories(
        self,
        org_id: Optional[str] = None,
        reporting_year: Optional[int] = None,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of inventories.

        Args:
            org_id: Filter by organization ID.
            reporting_year: Filter by reporting year.
            status: Filter by status.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of inventories.
        """
        items = []
        for inv in self.config.emission_inventories.values():
            if org_id is not None and inv.org_id != org_id:
                continue
            if reporting_year is not None and inv.reporting_year != reporting_year:
                continue
            if status is not None and inv.status != status:
                continue
            items.append(inv.model_dump())
        return self._paginate(items, page, per_page)

    @tool
    def get_inventory_summary(self, inventory_id: str) -> dict:
        """Returns full emissions breakdown: per-scope, per-category (scope 3), per-facility, per-source, and year-over-year change vs base year.

        Args:
            inventory_id: Unique inventory identifier.

        Returns:
            Full emissions breakdown dictionary.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")

        self._recompute_inventory_totals(inventory_id)

        estimates = [e for e in self.config.emission_estimates.values() if e.inventory_id == inventory_id]

        scope_1_ests = [e for e in estimates if e.scope == "1"]
        scope_2_ests = [e for e in estimates if e.scope == "2"]
        scope_3_ests = [e for e in estimates if e.scope == "3"]

        # Per facility breakdown
        per_facility = {}
        for e in estimates:
            fac = self.config.facilities.get(e.facility_id)
            fac_name = fac.name if fac else e.facility_id
            if fac_name not in per_facility:
                per_facility[fac_name] = {"scope_1": 0.0, "scope_2": 0.0, "scope_3": 0.0, "total": 0.0}
            if e.scope == "1":
                per_facility[fac_name]["scope_1"] += e.co2e_kg
            elif e.scope == "2":
                per_facility[fac_name]["scope_2"] += e.co2e_kg
            elif e.scope == "3":
                per_facility[fac_name]["scope_3"] += e.co2e_kg
            per_facility[fac_name]["total"] += e.co2e_kg

        # Scope 3 per category
        scope_3_categories = {}
        for e in scope_3_ests:
            cat = e.scope_3_category if e.scope_3_category else 0
            scope_3_categories[cat] = scope_3_categories.get(cat, 0) + e.co2e_kg

        # Year-over-year change vs base year
        yoy_change = None
        if inv.base_year_inventory_id:
            base_inv = self.config.emission_inventories.get(inv.base_year_inventory_id)
            if base_inv:
                base_total = base_inv.total_scope_1 + base_inv.total_scope_2_location + base_inv.total_scope_3
                if base_total > 0:
                    current_total = inv.total_scope_1 + inv.total_scope_2_location + inv.total_scope_3
                    yoy_change = ((current_total - base_total) / base_total) * 100.0

        return {
            "inventory_id": inventory_id,
            "org_id": inv.org_id,
            "reporting_year": inv.reporting_year,
            "status": inv.status,
            "total_scope_1": inv.total_scope_1,
            "total_scope_2_location": inv.total_scope_2_location,
            "total_scope_2_market": inv.total_scope_2_market,
            "total_scope_3": inv.total_scope_3,
            "total_gross": inv.total_scope_1 + inv.total_scope_2_location + inv.total_scope_3,
            "estimate_count": len(estimates),
            "scope_1_estimate_count": len(scope_1_ests),
            "scope_2_estimate_count": len(scope_2_ests),
            "scope_3_estimate_count": len(scope_3_ests),
            "per_facility": per_facility,
            "scope_3_categories": {str(k): v for k, v in sorted(scope_3_categories.items())},
            "year_over_year_change_pct": yoy_change,
        }

    # ------------------------------------------------------------------ #
    # Grid Region Tools
    # ------------------------------------------------------------------ #

    @tool
    def get_grid_regions(
        self,
        country: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Lists available grid regions with their intensity factors.

        Args:
            country: Filter by country (ISO alpha-2).
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of grid regions.
        """
        items = []
        for region in self.config.grid_regions.values():
            if country is not None and region.country != country.upper():
                continue
            items.append(region.model_dump())
        return self._paginate(items, page, per_page)

    @tool
    def get_grid_historical(
        self,
        region_code: str,
        start_time: str,
        end_time: str,
        signal_type: str = "grid_intensity",
    ) -> dict:
        """Returns time-series of grid intensity data. Max 90 days per request.

        Args:
            region_code: Grid region identifier.
            start_time: ISO 8601 start time.
            end_time: ISO 8601 end time.
            signal_type: Type of signal: moer, aoer, grid_intensity.

        Returns:
            Dictionary with data points list.
        """
        if region_code not in self.config.grid_regions:
            raise ValueError(f"Grid region '{region_code}' not found")
        if signal_type not in VALID_SIGNAL_TYPES:
            raise ValueError(f"Invalid signal_type '{signal_type}'. Must be one of {sorted(VALID_SIGNAL_TYPES)}")

        # Validate date range (max 90 days)
        try:
            start_dt = datetime.fromisoformat(start_time)
            end_dt = datetime.fromisoformat(end_time)
            delta_days = (end_dt - start_dt).days
            if delta_days > 90 or delta_days < 0:
                raise ValueError("Date range must be positive and at most 90 days")
        except ValueError as e:
            if "Date range" in str(e):
                raise
            raise ValueError(f"Invalid date/time format: {e}")

        points = []
        for dp in self.config.grid_data_points.values():
            if dp.region_code != region_code:
                continue
            if dp.timestamp < start_time or dp.timestamp > end_time:
                continue
            val = None
            if signal_type == "moer":
                val = dp.moer_co2_lbs_per_mwh
            elif signal_type == "aoer":
                val = dp.aoer_co2_lbs_per_mwh
            else:
                val = dp.grid_intensity_gco2_per_kwh
            points.append({
                "timestamp": dp.timestamp,
                "value": val,
                "data_quality": dp.data_quality,
            })

        return {"region_code": region_code, "signal_type": signal_type, "data_points": points}

    @tool
    def get_grid_forecast(
        self,
        region_code: str,
        start_time: str,
        end_time: str,
        signal_type: str = "grid_intensity",
    ) -> dict:
        """Returns forecast grid intensity data. Max 72 hours forecast.

        Args:
            region_code: Grid region identifier.
            start_time: ISO 8601 start time.
            end_time: ISO 8601 end time (max 72h from start).
            signal_type: Type of signal: moer, aoer, grid_intensity.

        Returns:
            Dictionary with forecast data points.
        """
        if region_code not in self.config.grid_regions:
            raise ValueError(f"Grid region '{region_code}' not found")
        if signal_type not in VALID_SIGNAL_TYPES:
            raise ValueError(f"Invalid signal_type '{signal_type}'. Must be one of {sorted(VALID_SIGNAL_TYPES)}")

        try:
            start_dt = datetime.fromisoformat(start_time)
            end_dt = datetime.fromisoformat(end_time)
            delta_hours = (end_dt - start_dt).total_seconds() / 3600.0
            if delta_hours > 72 or delta_hours < 0:
                raise ValueError("Forecast range must be positive and at most 72 hours")
        except ValueError as e:
            if "Forecast range" in str(e):
                raise
            raise ValueError(f"Invalid date/time format: {e}")

        points = []
        for dp in self.config.grid_data_points.values():
            if dp.region_code != region_code:
                continue
            if dp.data_quality != "forecast":
                continue
            if dp.timestamp < start_time or dp.timestamp > end_time:
                continue
            val = None
            if signal_type == "moer":
                val = dp.moer_co2_lbs_per_mwh
            elif signal_type == "aoer":
                val = dp.aoer_co2_lbs_per_mwh
            else:
                val = dp.grid_intensity_gco2_per_kwh
            points.append({
                "timestamp": dp.timestamp,
                "value": val,
                "data_quality": dp.data_quality,
            })

        return {"region_code": region_code, "signal_type": signal_type, "data_points": points}

    # ------------------------------------------------------------------ #
    # Electricity Calculation
    # ------------------------------------------------------------------ #

    @tool
    def calculate_electricity(
        self,
        kwh: float,
        country: str,
        state: Optional[str] = None,
        cloud_provider: Optional[str] = None,
        cloud_region: Optional[str] = None,
        include_wtt: bool = False,
        include_td_losses: bool = False,
    ) -> dict:
        """Calculates Scope 2 emissions from electricity use.

        Returns location-based, market-based (if applicable), and WTT breakdown.

        Args:
            kwh: Energy consumption in kWh.
            country: Country of consumption (ISO alpha-2).
            state: State/province (if applicable).
            cloud_provider: Cloud provider for market-based estimate (e.g., aws, azure, gcp).
            cloud_region: Cloud provider region.
            include_wtt: Include well-to-tank emissions.
            include_td_losses: Include transmission and distribution losses.

        Returns:
            Dictionary with location-based, market-based, and optional WTT / T&D losses.
        """
        country = country.upper()

        # Resolve grid region or fallback to default intensity (US average ~394 g/kWh)
        region_key = f"{country}"
        if state:
            region_key = f"{country}-{state.upper()}"

        region = self.config.grid_regions.get(region_key)
        # grid_intensity_gco2_per_kwh is in g CO₂e/kWh → divide by 1000 to get kg CO₂e/kWh
        location_intensity = region.grid_intensity_gco2_per_kwh if region else 394.0

        location_based_kg = kwh * location_intensity / 1000.0

        market_based_kg = None
        if cloud_provider and cloud_region:
            cloud_intensities = {
                "aws": {"us_east": 0.106, "eu_west": 0.089, "default": 0.120},
                "azure": {"us_east": 0.098, "eu_west": 0.085, "default": 0.115},
                "gcp": {"us_east": 0.091, "eu_west": 0.078, "default": 0.105},
            }
            prov_map = cloud_intensities.get(cloud_provider.lower(), {"default": 0.120})
            intensity = prov_map.get(cloud_region.lower(), prov_map["default"])
            market_based_kg = kwh * intensity / 1000.0

        wtt_kg = None
        if include_wtt:
            wtt_factor = 0.15 * location_intensity / 1000.0
            wtt_kg = kwh * wtt_factor

        td_losses_kg = None
        if include_td_losses:
            td_factor = 0.06 * location_intensity / 1000.0
            td_losses_kg = kwh * td_factor

        result = {
            "kwh": kwh,
            "country": country,
            "location_based_kg_co2e": round(location_based_kg, 4),
        }
        if market_based_kg is not None:
            result["market_based_kg_co2e"] = round(market_based_kg, 4)
        if wtt_kg is not None:
            result["well_to_tank_kg_co2e"] = round(wtt_kg, 4)
        if td_losses_kg is not None:
            result["td_losses_kg_co2e"] = round(td_losses_kg, 4)

        return result

    # ------------------------------------------------------------------ #
    # Reduction Target Tools
    # ------------------------------------------------------------------ #

    @tool
    def create_target(
        self,
        org_id: str,
        target_type: str,
        scope_coverage: List[str],
        base_year: int,
        target_year: int,
        reduction_pct: float,
        target_type_method: str = "absolute",
        intensity_metric: Optional[str] = None,
        intensity_base_value: Optional[float] = None,
        intensity_target_value: Optional[float] = None,
        notes: str = "",
    ) -> dict:
        """Creates a science-based reduction target in committed status.

        Validates SBTi criteria: scope coverage, target year range (5-10 years for near-term, 2050 for net-zero).

        Args:
            org_id: Organization ID.
            target_type: SBTi classification: near_term, net_zero.
            scope_coverage: Scopes covered: scope_1, scope_2, scope_3.
            base_year: Reference year for reduction.
            target_year: Year target must be achieved.
            reduction_pct: Required reduction percentage (0-100).
            target_type_method: Method: absolute, intensity, supplier_engagement, renewable_energy.
            intensity_metric: Intensity metric name if using intensity method.
            intensity_base_value: Baseline intensity value.
            intensity_target_value: Target intensity value.
            notes: Target notes, max 2000 chars.

        Returns:
            The created ReductionTarget as a dictionary.
        """
        if org_id not in self.config.orgs:
            raise ValueError(f"Organization '{org_id}' not found")

        # Validate SBTi target year criteria
        years_span = target_year - base_year
        if target_type == "near_term":
            if years_span < 5 or years_span > 10:
                raise ValueError("Near-term targets must have a target year 5-10 years from base year")
        elif target_type == "net_zero":
            if target_year > 2050:
                raise ValueError("Net-zero targets must be achieved by 2050 or earlier")

        # Compute base year emissions from a locked inventory matching the base year
        base_emissions = 0.0
        for inv in sorted(
            [i for i in self.config.emission_inventories.values() if i.org_id == org_id and i.status == "locked"],
            key=lambda x: abs(x.reporting_year - base_year),
        ):
            if inv.reporting_year <= base_year:
                if "scope_1" in scope_coverage:
                    base_emissions += inv.total_scope_1
                if "scope_2" in scope_coverage:
                    base_emissions += inv.total_scope_2_location
                if "scope_3" in scope_coverage:
                    base_emissions += inv.total_scope_3
                break

        if base_emissions <= 0:
            base_emissions = 1.0  # placeholder; will be updated when inventories are locked

        target_id = self._new_target_id()
        tgt = ReductionTarget(
            target_id=target_id,
            org_id=org_id,
            target_type=target_type,
            scope_coverage=scope_coverage,
            base_year=base_year,
            base_year_emissions_kg=base_emissions,
            target_year=target_year,
            reduction_pct=reduction_pct,
            target_type_method=target_type_method,
            intensity_metric=intensity_metric,
            intensity_base_value=intensity_base_value,
            intensity_target_value=intensity_target_value,
            status="committed",
            notes=notes,
        )
        self.config.reduction_targets[target_id] = tgt
        self._update_target_progress(target_id)
        return tgt.model_dump()

    @tool
    def get_target(self, target_id: str) -> dict:
        """Returns target with computed progress_pct based on latest locked inventory.

        Args:
            target_id: Unique target identifier.

        Returns:
            ReductionTarget as a dictionary.
        """
        target = self.config.reduction_targets.get(target_id)
        if not target:
            raise ValueError(f"Target '{target_id}' not found")

        self._update_target_progress(target_id)
        return target.model_dump()

    @tool
    def update_target(
        self,
        target_id: str,
        target_type: Optional[str] = None,
        scope_coverage: Optional[List[str]] = None,
        target_year: Optional[int] = None,
        reduction_pct: Optional[float] = None,
        status: Optional[str] = None,
        validation_body: Optional[str] = None,
        validation_date: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Updates a target. Cannot update if status is validated or achieved.

        Args:
            target_id: Unique target identifier.
            target_type: New target type.
            scope_coverage: New scope coverage.
            target_year: New target year.
            reduction_pct: New reduction percentage.
            status: New status (e.g., submitted, validated).
            validation_body: Validation body name.
            validation_date: ISO 8601 validation date.
            notes: New notes.

        Returns:
            The updated ReductionTarget as a dictionary.
        """
        target = self.config.reduction_targets.get(target_id)
        if not target:
            raise ValueError(f"Target '{target_id}' not found")

        if target.status in ("validated", "achieved"):
            raise ValueError(f"Cannot update target with status '{target.status}'")

        if target_type is not None:
            target.target_type = target_type
        if scope_coverage is not None:
            target.scope_coverage = scope_coverage
        if target_year is not None:
            target.target_year = target_year
        if reduction_pct is not None:
            target.reduction_pct = reduction_pct
        if status is not None:
            target.status = status
        if validation_body is not None:
            target.validation_body = validation_body
        if validation_date is not None:
            target.validation_date = validation_date
        if notes is not None:
            target.notes = notes

        self._update_target_progress(target_id)
        return target.model_dump()

    @tool
    def list_targets(
        self,
        org_id: Optional[str] = None,
        status: Optional[str] = None,
        target_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of reduction targets.

        Args:
            org_id: Filter by organization ID.
            status: Filter by status.
            target_type: Filter by target type.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of reduction targets.
        """
        items = []
        for tgt in self.config.reduction_targets.values():
            if org_id is not None and tgt.org_id != org_id:
                continue
            if status is not None and tgt.status != status:
                continue
            if target_type is not None and tgt.target_type != target_type:
                continue
            self._update_target_progress(tgt.target_id)
            items.append(tgt.model_dump())
        return self._paginate(items, page, per_page)

    @tool
    def calculate_target_path(self, target_id: str) -> dict:
        """Generates annual reduction pathway from base_year to target_year using linear interpolation.

        Returns milestones with required, projected, and gap emissions.

        Args:
            target_id: Unique target identifier.

        Returns:
            Dictionary with annual milestones.
        """
        target = self.config.reduction_targets.get(target_id)
        if not target:
            raise ValueError(f"Target '{target_id}' not found")

        base_emissions = target.base_year_emissions_kg
        target_emissions = base_emissions * (1.0 - target.reduction_pct / 100.0)
        years_span = target.target_year - target.base_year

        if years_span <= 0:
            raise ValueError("Target year must be after base year")

        annual_reduction = (base_emissions - target_emissions) / years_span

        milestones = []
        for y in range(target.base_year, target.target_year + 1):
            required = base_emissions - annual_reduction * (y - target.base_year)

            projected = None
            for inv in self.config.emission_inventories.values():
                if inv.org_id == target.org_id and inv.reporting_year == y and inv.status == "locked":
                    projected = 0.0
                    if "scope_1" in target.scope_coverage:
                        projected += inv.total_scope_1
                    if "scope_2" in target.scope_coverage:
                        projected += inv.total_scope_2_location
                    if "scope_3" in target.scope_coverage:
                        projected += inv.total_scope_3
                    break

            gap = None
            if projected is not None:
                gap = projected - required

            milestones.append({
                "year": y,
                "required_emissions_kg": round(required, 2),
                "projected_emissions_kg": round(projected, 2) if projected is not None else None,
                "gap_kg": round(gap, 2) if gap is not None else None,
            })

        return {
            "target_id": target_id,
            "base_year": target.base_year,
            "target_year": target.target_year,
            "base_emissions_kg": base_emissions,
            "target_emissions_kg": round(target_emissions, 2),
            "reduction_pct": target.reduction_pct,
            "milestones": milestones,
        }

    # ------------------------------------------------------------------ #
    # Carbon Credit Tools
    # ------------------------------------------------------------------ #

    @tool
    def register_credit(
        self,
        org_id: str,
        serial_number: str,
        registry: str,
        project_name: str,
        project_type: str,
        vintage_year: int,
        quantity: float,
        cost_per_tonne: Optional[float] = None,
        notes: str = "",
    ) -> dict:
        """Registers a carbon credit in held status. Validates serial number uniqueness.

        Args:
            org_id: Holding organization ID.
            serial_number: Registry serial number, unique.
            registry: Issuing registry: verra_vcs, gold_standard, acr, car, art, isometric.
            project_name: Project name, 1-500 chars.
            project_type: Project type: renewable_energy, forestry, methane_capture, etc.
            vintage_year: Year credits were generated.
            quantity: Tonnes CO₂e, up to 2 decimal places.
            cost_per_tonne: Cost per tonne in reporting currency.
            notes: Additional notes, max 2000 chars.

        Returns:
            The created CarbonCredit as a dictionary.
        """
        if org_id not in self.config.orgs:
            raise ValueError(f"Organization '{org_id}' not found")

        for cred in self.config.carbon_credits.values():
            if cred.serial_number == serial_number:
                raise ValueError(f"Credit with serial number '{serial_number}' already exists")

        credit_id = self._new_credit_id()
        org = self.config.orgs[org_id]

        credit = CarbonCredit(
            credit_id=credit_id,
            org_id=org_id,
            serial_number=serial_number,
            registry=registry,
            project_name=project_name,
            project_type=project_type,
            vintage_year=vintage_year,
            quantity=quantity,
            unit="tCO2e",
            status="held",
            acquisition_date=self._now(),
            cost_per_tonne=cost_per_tonne,
            currency=org.currency,
            notes=notes,
        )
        self.config.carbon_credits[credit_id] = credit
        return credit.model_dump()

    @tool
    def get_credit(self, credit_id: str) -> dict:
        """Returns credit with full provenance information.

        Args:
            credit_id: Unique credit identifier.

        Returns:
            CarbonCredit as a dictionary.
        """
        credit = self.config.carbon_credits.get(credit_id)
        if not credit:
            raise ValueError(f"Credit '{credit_id}' not found")
        return credit.model_dump()

    @tool
    def list_credits(
        self,
        org_id: Optional[str] = None,
        registry: Optional[str] = None,
        status: Optional[str] = None,
        project_type: Optional[str] = None,
        vintage_year: Optional[int] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of carbon credits.

        Args:
            org_id: Filter by organization ID.
            registry: Filter by registry.
            status: Filter by lifecycle status.
            project_type: Filter by project type.
            vintage_year: Filter by vintage year.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of carbon credits.
        """
        items = []
        for cred in self.config.carbon_credits.values():
            if org_id is not None and cred.org_id != org_id:
                continue
            if registry is not None and cred.registry != registry:
                continue
            if status is not None and cred.status != status:
                continue
            if project_type is not None and cred.project_type != project_type:
                continue
            if vintage_year is not None and cred.vintage_year != vintage_year:
                continue
            items.append(cred.model_dump())
        return self._paginate(items, page, per_page)

    @tool
    def transfer_credit(self, credit_id: str, target_org_id: str) -> dict:
        """Transfers a held credit to another organization. Both must exist.

        Args:
            credit_id: Unique credit identifier.
            target_org_id: Target organization ID.

        Returns:
            The updated CarbonCredit as a dictionary.
        """
        credit = self.config.carbon_credits.get(credit_id)
        if not credit:
            raise ValueError(f"Credit '{credit_id}' not found")

        if credit.status != "held":
            raise ValueError(f"Cannot transfer credit with status '{credit.status}'")

        if target_org_id not in self.config.orgs:
            raise ValueError(f"Target organization '{target_org_id}' not found")

        credit.org_id = target_org_id
        # Ownership transferred; credit remains in "held" status under new owner
        return credit.model_dump()

    @tool
    def retire_credit(
        self,
        credit_id: str,
        retirement_reason: str,
        retirement_beneficiary: Optional[str] = None,
    ) -> dict:
        """Retires a credit permanently. Status becomes retired. Cannot be undone.

        Args:
            credit_id: Unique credit identifier.
            retirement_reason: Reason for retirement.
            retirement_beneficiary: Entity on whose behalf retired.

        Returns:
            The retired CarbonCredit as a dictionary.
        """
        credit = self.config.carbon_credits.get(credit_id)
        if not credit:
            raise ValueError(f"Credit '{credit_id}' not found")

        if credit.status == "retired":
            raise ValueError(f"Credit '{credit_id}' is already retired")
        if credit.status != "held":
            raise ValueError(f"Cannot retire credit with status '{credit.status}'")

        credit.status = "retired"
        credit.retirement_date = self._now()
        credit.retirement_reason = retirement_reason
        credit.retirement_beneficiary = retirement_beneficiary

        return credit.model_dump()

    @tool
    def get_credit_inventory(self, org_id: str) -> dict:
        """Returns summary of carbon credits for an organization.

        Total held, retired, available, breakdown by registry and project type.

        Args:
            org_id: Organization ID.

        Returns:
            Summary dictionary with totals and breakdowns.
        """
        if org_id not in self.config.orgs:
            raise ValueError(f"Organization '{org_id}' not found")

        credits = [c for c in self.config.carbon_credits.values() if c.org_id == org_id]

        total_held = sum(c.quantity for c in credits if c.status == "held")
        total_retired = sum(c.quantity for c in credits if c.status == "retired")
        total_transferred = sum(c.quantity for c in credits if c.status == "transferred")
        total_issued = sum(c.quantity for c in credits if c.status == "issued")

        by_registry: Dict[str, float] = {}
        for c in credits:
            by_registry[c.registry] = by_registry.get(c.registry, 0.0) + c.quantity

        by_project_type: Dict[str, float] = {}
        for c in credits:
            by_project_type[c.project_type] = by_project_type.get(c.project_type, 0.0) + c.quantity

        return {
            "org_id": org_id,
            "total_held": total_held,
            "total_retired": total_retired,
            "total_transferred": total_transferred,
            "total_issued": total_issued,
            "available": total_held,
            "by_registry": by_registry,
            "by_project_type": by_project_type,
            "total_credits": len(credits),
        }

    # ------------------------------------------------------------------ #
    # Compliance Report Tools
    # ------------------------------------------------------------------ #

    @tool
    def generate_report(
        self,
        inventory_id: str,
        framework: str,
        title: str,
    ) -> dict:
        """Generates a compliance report from a locked inventory.

        Computes all totals, scope 3 breakdown, year-over-year change, and offset summary.

        Args:
            inventory_id: Locked inventory ID.
            framework: Reporting framework: ghg_protocol, csrd_esrs, cdp, tcfd, sec, sbti_progress.
            title: Report title, 1-500 chars.

        Returns:
            The created ComplianceReport as a dictionary.
        """
        inv = self.config.emission_inventories.get(inventory_id)
        if not inv:
            raise ValueError(f"Inventory '{inventory_id}' not found")
        if inv.status != "locked":
            raise ValueError(f"Inventory must be locked to generate a report. Current status: '{inv.status}'")

        org = self.config.orgs.get(inv.org_id)
        if not org:
            raise ValueError(f"Organization '{inv.org_id}' not found")

        self._recompute_inventory_totals(inventory_id)

        # Scope 3 per-category breakdown
        scope_3_breakdown: Dict[str, float] = {}
        for est in self.config.emission_estimates.values():
            if est.inventory_id == inventory_id and est.scope == "3":
                cat = f"category_{est.scope_3_category}" if est.scope_3_category else "category_uncategorized"
                scope_3_breakdown[cat] = scope_3_breakdown.get(cat, 0.0) + est.co2e_kg

        # Offsets from retired credits of this org
        retired_credits = [
            c for c in self.config.carbon_credits.values()
            if c.org_id == inv.org_id and c.status == "retired"
        ]
        offsets_kg = sum(c.quantity * 1000.0 for c in retired_credits)

        total_gross = inv.total_scope_1 + inv.total_scope_2_location + inv.total_scope_3
        net_kg = total_gross - offsets_kg

        # Year-over-year change
        yoy_change = None
        if inv.base_year_inventory_id:
            base_inv = self.config.emission_inventories.get(inv.base_year_inventory_id)
            if base_inv:
                base_total = base_inv.total_scope_1 + base_inv.total_scope_2_location + base_inv.total_scope_3
                if base_total > 0:
                    yoy_change = ((total_gross - base_total) / base_total) * 100.0

        report_id = self._new_report_id()
        now = self._now()
        report = ComplianceReport(
            report_id=report_id,
            org_id=inv.org_id,
            inventory_id=inventory_id,
            framework=framework,
            title=title,
            status="generated",
            total_scope_1_kg=inv.total_scope_1,
            total_scope_2_location_kg=inv.total_scope_2_location,
            total_scope_2_market_kg=inv.total_scope_2_market,
            total_scope_3_kg=inv.total_scope_3,
            total_gross_kg=total_gross,
            offsets_kg=offsets_kg,
            net_kg=net_kg,
            scope_3_breakdown=scope_3_breakdown,
            year_over_year_change_pct=yoy_change,
            generated_at=now,
        )
        self.config.compliance_reports[report_id] = report
        return report.model_dump()

    @tool
    def get_report(self, report_id: str) -> dict:
        """Returns full compliance report.

        Args:
            report_id: Unique report identifier.

        Returns:
            ComplianceReport as a dictionary.
        """
        report = self.config.compliance_reports.get(report_id)
        if not report:
            raise ValueError(f"Report '{report_id}' not found")
        return report.model_dump()

    @tool
    def list_reports(
        self,
        org_id: Optional[str] = None,
        framework: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Returns a filtered paginated list of compliance reports.

        Args:
            org_id: Filter by organization ID.
            framework: Filter by framework.
            status: Filter by status.
            page: Page number for pagination.
            per_page: Number of items per page.

        Returns:
            Paginated list of compliance reports.
        """
        items = []
        for rpt in self.config.compliance_reports.values():
            if org_id is not None and rpt.org_id != org_id:
                continue
            if framework is not None and rpt.framework != framework:
                continue
            if status is not None and rpt.status != status:
                continue
            items.append(rpt.model_dump())
        return self._paginate(items, page, per_page)

    @tool
    def finalize_report(self, report_id: str) -> dict:
        """Transitions report from generated to finalized status.

        Args:
            report_id: Unique report identifier.

        Returns:
            The finalized ComplianceReport as a dictionary.
        """
        report = self.config.compliance_reports.get(report_id)
        if not report:
            raise ValueError(f"Report '{report_id}' not found")

        if report.status != "generated":
            raise ValueError(f"Cannot finalize report with status '{report.status}'")

        report.status = "finalized"
        return report.model_dump()


TOOL_CLASS = CarbonLedger
