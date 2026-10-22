"""PowerSectorEmissionsComplianceDesk.

A power-sector emissions monitoring and allowance-compliance desk for one electric
generating company, reproducing the EPA Clean Air Markets (CAM) / ECMPS 2.0 surface for
40 CFR Parts 72-78 and Part 97: the monitoring ledger (facilities, units, monitoring
plans, monitor components, QA tests, certification applications), the reporting ledger
(hourly emission records, apportioned summaries, quarterly certified emissions
submissions) and the allowance ledger (accounts, serial-block holdings, transactions,
compliance obligations).  Every state advance is gated by a statutory clock derived on
demand against ``DeskProfile.today``.
"""

from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Reference data (40 CFR Parts 72-78 / 97; CAM API master-data-mgmt)
# --------------------------------------------------------------------------------------

PROGRAM_CODES = [
    {"code": "ARP", "program_name": "Acid Rain Program (SO2)", "cfr_basis": "40 CFR Parts 72-78",
     "allowance_unit": "SO2 allowance (ton)", "transfer_deadline": "March 1 after control period"},
    {"code": "CSNOX", "program_name": "CSAPR NOx Annual Trading Program",
     "cfr_basis": "40 CFR 97 subpart AAAAA", "allowance_unit": "NOx allowance (ton)",
     "transfer_deadline": "March 1 after control period"},
    {"code": "CSNOXOS", "program_name": "CSAPR NOx Ozone Season Trading Program",
     "cfr_basis": "40 CFR 97 subparts BBBBB/EEEEE/FFFFF", "allowance_unit": "NOx allowance (ton)",
     "transfer_deadline": "November 1 after control period (40 CFR 97.802)"},
    {"code": "CSSO2G1", "program_name": "CSAPR SO2 Group 1 Trading Program",
     "cfr_basis": "40 CFR 97 subpart CCCCC", "allowance_unit": "SO2 allowance (ton)",
     "transfer_deadline": "March 1 after control period"},
    {"code": "CSSO2G2", "program_name": "CSAPR SO2 Group 2 Trading Program",
     "cfr_basis": "40 CFR 97 subpart DDDDD", "allowance_unit": "SO2 allowance (ton)",
     "transfer_deadline": "March 1 after control period"},
    {"code": "TXSO2", "program_name": "Texas SO2 Trading Program",
     "cfr_basis": "40 CFR 97 subpart GGGGG", "allowance_unit": "SO2 allowance (ton)",
     "transfer_deadline": "March 1 after control period"},
    {"code": "NBP", "program_name": "NOx Budget Trading Program (historical)",
     "cfr_basis": "40 CFR 96", "allowance_unit": "NOx allowance (ton)", "transfer_deadline": "closed"},
    {"code": "CAIRNOX", "program_name": "Clean Air Interstate Rule NOx (historical)",
     "cfr_basis": "40 CFR 97 subparts AA-GG", "allowance_unit": "NOx allowance (ton)",
     "transfer_deadline": "closed"},
    {"code": "CAIRSO2", "program_name": "Clean Air Interstate Rule SO2 (historical)",
     "cfr_basis": "40 CFR 97 subparts AA-GG", "allowance_unit": "SO2 allowance (ton)",
     "transfer_deadline": "closed"},
    {"code": "MATS", "program_name": "Mercury and Air Toxics Standards reporting",
     "cfr_basis": "40 CFR 63 subpart UUUUU", "allowance_unit": "n/a (informational)",
     "transfer_deadline": "n/a"},
    {"code": "NSPS", "program_name": "New Source Performance Standards reporting",
     "cfr_basis": "40 CFR 60", "allowance_unit": "n/a (informational)", "transfer_deadline": "n/a"},
    {"code": "RGGI", "program_name": "Regional Greenhouse Gas Initiative (state program)",
     "cfr_basis": "State CO2 Budget Trading Programs", "allowance_unit": "CO2 allowance (ton)",
     "transfer_deadline": "per state program"},
]

PROGRAM_CODE_SET = [row["code"] for row in PROGRAM_CODES]
INFO_PROGRAMS = ["MATS", "NSPS"]

ACCOUNT_TYPES = [
    {"account_type": "Facility Account",
     "purpose": "Facility-level holding account; not a source compliance account.",
     "deductible_for_compliance": False},
    {"account_type": "Compliance Account",
     "purpose": "Source's account from which EPA deducts emissions and excess emissions.",
     "deductible_for_compliance": True},
    {"account_type": "General Account",
     "purpose": "Non-source holding account used to bank and transfer allowances.",
     "deductible_for_compliance": False},
    {"account_type": "Auction Account",
     "purpose": "Account receiving auctioned allowances.", "deductible_for_compliance": False},
]
ACCOUNT_TYPE_SET = [row["account_type"] for row in ACCOUNT_TYPES]

TRANSACTION_TYPES = [
    {"transaction_type": "Private Transfer", "meaning": "Holder-to-holder transfer."},
    {"transaction_type": "Allocation", "meaning": "Annual allocation recorded to the account (40 CFR 73.34(c))."},
    {"transaction_type": "Auction Award", "meaning": "Allowances recorded from a purchase at auction."},
    {"transaction_type": "Deduction for Compliance", "meaning": "Administrator's compliance deduction (40 CFR 97.824(b))."},
    {"transaction_type": "Deduction for Excess Emissions", "meaning": "Administrator's penalty deduction at the applicable ratio (40 CFR 97.824(d))."},
    {"transaction_type": "Reversal/Correction", "meaning": "Recordation adjustment after rejection of an incorrectly submitted transfer."},
]
TRANSACTION_TYPE_SET = [row["transaction_type"] for row in TRANSACTION_TYPES]

QA_TEST_TYPES = [
    "daily_calibration_error", "7_day_calibration_error", "linearity_check", "cycle_time",
    "RATA", "flow_RATA", "bias_test", "daily_interference_check",
]

METHODOLOGY_CODES = ["CEMS_APPENDIX_B", "APPENDIX_D", "APPENDIX_E", "LME"]

MONITORING_SYSTEM_TYPES = [
    "SO2 CEMS", "NOx CEMS", "CO2 CEMS", "Flow monitor", "Moisture system", "Diluent monitor",
]

UNIT_TYPES = [
    "Horizontal, dry bottom boiler", "Vertical, dry bottom boiler", "Tangential-fired boiler",
    "Cyclone boiler", "Fluidized bed boiler", "Combined cycle combustion turbine",
    "Simple cycle combustion turbine", "Integrated gasification combined cycle",
    "Reciprocating engine", "Common stack", "Common pipe header",
]

FUEL_TYPES = [
    "Coal", "Natural Gas", "Residual Oil", "Distillate Oil", "Woody Biomass",
    "Refuse-Derived Fuel", "Tire-Derived Fuel", "Petroleum Coke", "Blast Furnace Gas",
    "Landfill Gas", "Solar (supplemental)", "Wind (supplemental)",
]

SOURCE_CATEGORIES = ["Electric Utility", "Cogeneration", "Industrial", "Municipal Waste Combustor"]

QUARTERLY_REPORT_WINDOWS = {"Q1": "Apr 30", "Q2": "Jul 30", "Q3": "Oct 30", "Q4": "Jan 30"}

EPA_REGIONS = [
    {"region": 1, "office": "Boston", "states": ["CT", "ME", "MA", "NH", "RI", "VT"]},
    {"region": 2, "office": "New York", "states": ["NJ", "NY", "PR", "VI"]},
    {"region": 3, "office": "Philadelphia", "states": ["DE", "DC", "MD", "PA", "VA", "WV"]},
    {"region": 4, "office": "Atlanta", "states": ["AL", "FL", "GA", "KY", "MS", "NC", "SC", "TN"]},
    {"region": 5, "office": "Chicago", "states": ["IL", "IN", "MI", "MN", "OH", "WI"]},
    {"region": 6, "office": "Dallas", "states": ["AR", "LA", "NM", "OK", "TX"]},
    {"region": 7, "office": "Kansas City", "states": ["IA", "KS", "MO", "NE"]},
    {"region": 8, "office": "Denver", "states": ["CO", "MT", "ND", "SD", "UT", "WY"]},
    {"region": 9, "office": "San Francisco", "states": ["AZ", "CA", "HI", "NV"]},
    {"region": 10, "office": "Seattle", "states": ["AK", "ID", "OR", "WA"]},
]

MEASUREMENT_UNITS = [
    {"quantity": "SO2 mass", "unit": "tons (nearest tenth)", "basis": "40 CFR 75.64(a)(8)"},
    {"quantity": "NOx rate", "unit": "lb/mmBtu (nearest thousandth)", "basis": "40 CFR 75.64(a)(9)"},
    {"quantity": "CO2 mass", "unit": "short tons", "basis": "40 CFR 75.64(a)(10)"},
    {"quantity": "heat input", "unit": "mmBtu", "basis": "40 CFR 75.64(a)(11)"},
    {"quantity": "operating hours", "unit": "count", "basis": "40 CFR 75.64(a)(12)"},
    {"quantity": "allowance", "unit": "ton (integer serial numbers)", "basis": "40 CFR 73.34"},
]

LME_CONDITIONS = [
    {"condition": "Annual SO2 mass <= 25 tons and annual NOx mass <= 100 tons",
     "basis": "40 CFR 75.19(a)"},
    {"condition": "Annual NOx mass <= 50 tons for qualifying units", "basis": "40 CFR 75.19(a)(2)"},
    {"condition": "At least 90 percent of annual heat input from natural gas", "basis": "40 CFR 75.19(a)"},
]

REFERENCE_TABLES = {
    "program_codes": PROGRAM_CODES,
    "account_types": ACCOUNT_TYPES,
    "transaction_types": TRANSACTION_TYPES,
    "qa_test_types": QA_TEST_TYPES,
    "methodology_codes": METHODOLOGY_CODES,
    "monitoring_system_types": MONITORING_SYSTEM_TYPES,
    "unit_types": UNIT_TYPES,
    "fuel_types": FUEL_TYPES,
    "quarterly_report_windows": QUARTERLY_REPORT_WINDOWS,
    "epa_regions": EPA_REGIONS,
    "source_categories": SOURCE_CATEGORIES,
    "measurement_units": MEASUREMENT_UNITS,
    "lme_conditions": LME_CONDITIONS,
}

UPDATE_REASONS = ["initial_plan", "approval", "change_in_operation", "change_in_monitoring",
                  "annual_update"]
APPLICATION_TYPES = ["initial_certification", "recertification"]
TRIGGER_REASONS = ["initial_operation", "replacement_or_change", "denial_repeat",
                   "methodology_change"]
PLAN_STATUSES = ["draft", "submitted", "approved", "superseded"]
COMPONENT_STATUSES = ["not_certified", "provisionally_certified", "certified",
                      "recertification_required"]
SUBMISSION_STATUSES = ["draft", "submitted", "accepted", "rejected", "late"]
OBLIGATION_STATUSES = ["open", "covered", "excess_emissions", "deficiency"]
DEADLINE_CATEGORIES = ["monitoring_plan", "certification", "qa_test", "emissions_submission",
                       "allowance_transfer", "excess_emissions_penalty"]
DEADLINE_STATUSES = ["open", "met", "waived", "overdue"]
PERIOD_TYPES = ["hour", "day", "month", "quarter", "annual", "ozone_season"]

# Programs whose control period is the May 1 - September 30 ozone season.
OZONE_SEASON_PROGRAMS = {"CSNOXOS"}
SO2_PROGRAMS = {"ARP", "CSSO2G1", "CSSO2G2", "TXSO2", "CAIRSO2"}
# EPA-published annual adjustment factor used by the 40 CFR 77.6 SO2 penalty formula.
ARP_PENALTY_ADJUSTMENT_FACTOR = 1.0
ARP_PENALTY_PER_TON = 2000.0

# --------------------------------------------------------------------------------------
# Date helpers (all deterministic; the desk clock lives in the state)
# --------------------------------------------------------------------------------------

_QUARTER_START = {1: (1, 1), 2: (4, 1), 3: (7, 1), 4: (10, 1)}
_QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


def _parse_date(value: str) -> date:
    return date.fromisoformat(str(value))


def _iso(value: date) -> str:
    return value.isoformat()


def _add_days(value: str, days: int) -> str:
    return _iso(_parse_date(value) + timedelta(days=days))


def _roll_forward_business_day(value: date) -> date:
    while value.weekday() >= 5:
        value = value + timedelta(days=1)
    return value


def _quarter_start(year: int, quarter: int) -> date:
    month, day = _QUARTER_START[quarter]
    return date(year, month, day)


def _quarter_end(year: int, quarter: int) -> date:
    month, day = _QUARTER_END[quarter]
    return date(year, month, day)


def _quarter_due(year: int, quarter: int) -> date:
    """30 days following the end of each calendar quarter (40 CFR 75.64(a))."""
    return _quarter_end(year, quarter) + timedelta(days=30)


def _is_leap(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or year % 400 == 0


def _transfer_deadline(program_code: str, control_period_year: int) -> date:
    """Midnight March 1 (Feb 29 in a leap year) or the first business day thereafter;
    November 1 for the CSAPR ozone-season control period (40 CFR 72.2, 73.35(a), 97.802)."""
    if program_code in OZONE_SEASON_PROGRAMS:
        base = date(control_period_year, 11, 1)
    else:
        year = control_period_year + 1
        base = date(year, 2, 29) if _is_leap(year) else date(year, 3, 1)
    return _roll_forward_business_day(base)


def _quarters_for_period(year: int, ozone_season: bool) -> List[int]:
    return [2, 3] if ozone_season else [1, 2, 3, 4]


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class DeskProfile(BaseModel):
    """Desk identity and temporal anchor; every deadline is derived against ``today``."""

    desk_id: str = Field(default="PSECD-001", description="Desk identifier, e.g. PSECD-001")
    company_name: str = Field(default="Alabama Power Company",
                              description="Owner/operator legal name (ownerOperator)")
    designated_representative: str = Field(
        default="J. A. Whitfield, Designated Representative",
        description="DR who signs quarterly certifications (40 CFR 75.64(c))")
    alternate_designated_representative: Optional[str] = Field(
        default=None, description="Alternate designated representative name, or null")
    responsible_official_email: str = Field(default="dr@example.com",
                                            description="CAMD correspondence email address")
    participating_programs: List[str] = Field(
        default=["ARP", "CSNOX", "CSNOXOS", "CSSO2G2", "MATS"],
        description="Program codes the company reports under (programCodeInfo tokens)")
    facility_ids: List[int] = Field(default=[3, 8, 10],
                                    description="Facilities in scope (CAM facilityId)")
    today: str = Field(default="2026-10-14", description="Current date (ISO); anchors every deadline")
    api_rate_limit_per_hour: int = Field(default=1000, ge=1,
                                         description="CAM API published request limit per hour")
    api_max_page_size: int = Field(default=500, ge=1, description="CAM API published page-size cap")


class Facility(BaseModel):
    """Reporting entity EPA keys on (ORISPL number); parent of units and accounts."""

    facility_record_id: int = Field(default=0, ge=0, description="CAM record key (facilityRecordId)")
    facility_id: int = Field(default=0, ge=0, description="ORISPL/EPA facility ID (facilityId)")
    facility_name: str = Field(default="", description="Plant name (facilityName)")
    state_code: str = Field(default="AL", pattern=r"^[A-Z]{2}$", description="Two-letter state code")
    epa_region: int = Field(default=4, ge=1, le=10, description="EPA region 1-10")
    county_code: Optional[str] = Field(default=None, description="County FIPS per 40 CFR 75.64(a)(1)(ii)(G)")
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, description="Latitude (-90..90)")
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, description="Longitude (-180..180)")
    source_category: str = Field(default="Electric Utility", description="Source category token")
    primary_sic_code: str = Field(default="4911", description="Primary SIC code")
    airs_facility_id: Optional[str] = Field(default=None, description="EPA AIRS facility system ID")
    state_facility_id: Optional[str] = Field(default=None, description="State facility identifier")
    owner_operator: str = Field(default="", description="Pipe-delimited owner/operator string")


class Unit(BaseModel):
    """The affected unit (or common stack / common pipe header) that plans attach to."""

    unit_id: str = Field(default="", description="Unit identifier, pk with facility_id")
    facility_id: int = Field(default=0, ge=0, description="Parent facility (fk -> Facility)")
    unit_type: str = Field(default="Horizontal, dry bottom boiler", description="Unit type code")
    associated_stacks: Optional[str] = Field(default=None, description="Stack/pipe identifiers, or null")
    max_hourly_heat_input_mmbtu: float = Field(default=1.0, gt=0,
                                                description="Design heat input, mmBtu/hr (>0)")
    commercial_operation_date: Optional[str] = Field(default=None, description="Commercial operation date")
    lme_flag: bool = Field(default=False, description="True when the unit elects the 40 CFR 75.19 LME methodology")
    primary_fuel_type: str = Field(default="Coal", description="Primary fuel type code")
    secondary_fuel_type: Optional[str] = Field(default=None, description="Secondary fuel type code, or null")
    so2_controls: Optional[str] = Field(default=None, description="Add-on SO2 control description")
    nox_controls: Optional[str] = Field(default=None, description="Add-on NOx control description")
    participating_programs: List[str] = Field(default_factory=list,
                                              description="Program codes this unit reports under")
    operating_hours_this_quarter: float = Field(default=0.0, ge=0,
                                                description="Operating hours in the current quarter (derived)")


class MonitorComponent(BaseModel):
    """An individual monitoring system nested in a monitoring plan."""

    component_id: str = Field(default="", description="Component identifier, e.g. 3-1-SO2-A")
    plan_id: str = Field(default="", description="Parent monitoring plan (fk -> MonitoringPlan)")
    monitoring_system_type: str = Field(default="SO2 CEMS", description="Monitoring system type")
    system_identifier: str = Field(default="", description="ECMPS component/system identifier (40 CFR 75.53)")
    serial_number: Optional[str] = Field(default=None, description="Manufacturer serial number")
    span_value: float = Field(default=1.0, gt=0, description="Span value in engineering units (>0)")
    location: str = Field(default="", description="Stack/duct/pipe where the system is installed")
    certification_status: str = Field(default="not_certified",
                                      description="not_certified | provisionally_certified | certified | recertification_required")
    last_certification_date: Optional[str] = Field(default=None, description="Provisional or approval date")
    next_rata_due_date: Optional[str] = Field(default=None,
                                              description="Four QA operating quarters after the last RATA (annual for flow monitors)")


class MonitoringPlan(BaseModel):
    """The unit's electronic monitoring plan; its version in force governs hourly data."""

    plan_id: str = Field(default="", description="Plan identifier, e.g. MP-3-1-v4")
    facility_id: int = Field(default=0, ge=0, description="Parent facility (fk)")
    unit_id: str = Field(default="", description="Parent unit (fk)")
    version: int = Field(default=1, ge=1, description="Monotonic version number (>=1)")
    status: str = Field(default="draft", description="draft | submitted | approved | superseded")
    monitoring_methodologies: List[str] = Field(default_factory=list,
                                                description="Methodology codes, e.g. CEMS_APPENDIX_B")
    submitted_date: Optional[str] = Field(default=None, description="Set by submit_monitoring_plan")
    approved_date: Optional[str] = Field(default=None, description="EPA approval date")
    required_by_date: Optional[str] = Field(default=None,
                                            description="45 days before the 75.4 deadline (75.61) or 21 days before certification tests (75.62)")
    update_reason: str = Field(default="annual_update", description="40 CFR 75.53(b) trigger reason")
    components: List[MonitorComponent] = Field(default_factory=list, description="Nested monitoring systems (>=1)")


class QATest(BaseModel):
    """A quality-assurance / certification test result."""

    test_id: str = Field(default="", description="Test identifier, e.g. QA-2026-04-RATA-3-1-SO2")
    facility_id: int = Field(default=0, ge=0, description="Parent facility (fk)")
    unit_id: str = Field(default="", description="Parent unit (fk)")
    component_id: str = Field(default="", description="Tested monitoring system (fk -> MonitorComponent)")
    test_type: str = Field(default="RATA", description="QA test type code")
    begin_date: str = Field(default="2000-01-01", description="Test start date")
    end_date: str = Field(default="2000-01-01", description="Test end date (>= begin_date)")
    operating_days_covered: int = Field(default=0, ge=0,
                                        description="Consecutive unit operating days covered (>=21 for 7-day cal error)")
    result_value: float = Field(default=0.0, description="Accuracy (%) or measured deviation per test type")
    result_status: str = Field(default="pass", description="pass | fail | aborted")
    reporting_period: str = Field(default="", description="Quarter whose report carries the result (YYYY-Qn)")
    submit_deadline: Optional[str] = Field(default=None, description="Quarterly report deadline for the reporting period")
    submitted_date: Optional[str] = Field(default=None, description="Date submitted with the quarterly report")


class CertificationApplication(BaseModel):
    """Initial certification or recertification application for a unit's monitoring systems."""

    application_id: str = Field(default="", description="Application identifier, e.g. CERT-3-1-2026")
    unit_id: str = Field(default="", description="Parent unit (fk)")
    facility_id: int = Field(default=0, ge=0, description="Parent facility (fk)")
    application_type: str = Field(default="initial_certification",
                                  description="initial_certification | recertification")
    trigger_reason: str = Field(default="initial_operation", description="Trigger reason code")
    planned_test_date: Optional[str] = Field(default=None, description="Date of the first certification test")
    test_window_start: Optional[str] = Field(default=None, description="Start of the window the tests must fall inside")
    test_window_end: Optional[str] = Field(default=None, description="End of the test window")
    status: str = Field(default="planned",
                        description="planned | pending | provisionally_certified | approved | denied")
    submitted_date: Optional[str] = Field(default=None, description="Submission date (>=21 days after plan submittal)")
    sp_epa_determination_date: Optional[str] = Field(default=None, description="EPA notice of approval/disapproval")
    provisional_certification_date: Optional[str] = Field(default=None,
                                                          description="Start of provisional certification")
    affected_component_ids: List[str] = Field(default_factory=list, description="Monitoring systems tested (>=1)")
    missed_window_flag: bool = Field(default=False,
                                     description="True when the planned tests fall outside the test window")


class HourlyEmissionRecord(BaseModel):
    """The raw monitored hour; atomic input to every quarterly report."""

    record_id: str = Field(default="", description="Primary key, facility-unit-YYYYMMDD-HH")
    facility_id: int = Field(default=0, ge=0, description="Parent facility (fk)")
    unit_id: str = Field(default="", description="Parent unit (fk)")
    date: str = Field(default="2000-01-01", description="Reporting date")
    hour: int = Field(default=0, ge=0, le=23, description="Hour of day 0-23")
    operating_time_minutes: int = Field(default=0, ge=0, le=60, description="Unit/stack operating time 0-60")
    gross_load_mw: Optional[float] = Field(default=None, ge=0, description="Gross load, MW")
    heat_input_mmbtu: float = Field(default=0.0, ge=0, description="Heat input, mmBtu")
    co2_mass_short_tons: float = Field(default=0.0, ge=0, description="CO2 mass, short tons")
    so2_mass_lb: float = Field(default=0.0, ge=0, description="SO2 mass, lb")
    nox_rate_lb_per_mmbtu: Optional[float] = Field(default=None, ge=0, description="NOx emission rate, lb/mmBtu")
    nox_mass_lb: Optional[float] = Field(default=None, ge=0, description="NOx mass, lb (required for LME units)")
    methodology: str = Field(default="monitored",
                             description="monitored | substitute | appendix_D | appendix_E | lme")
    substitute_data_reason_code: Optional[str] = Field(default=None,
                                                       description="Required when methodology is substitute")
    monitoring_plan_version: int = Field(default=1, ge=1, description="MonitoringPlan.version in force for the hour")
    primary_fuel_type: str = Field(default="Coal", description="Fuel burned in that hour")


class EmissionsSummary(BaseModel):
    """Apportioned aggregate (CAMPD semantics) for one period."""

    facility_id: int = Field(default=0, ge=0, description="Facility key")
    unit_id: Optional[str] = Field(default=None, description="Unit key, or null for a facility roll-up")
    period_type: str = Field(default="quarter", description="hour | day | month | quarter | annual | ozone_season")
    year: int = Field(default=2000, description="Reporting year")
    quarter: Optional[int] = Field(default=None, ge=1, le=4, description="Quarter 1-4 when period_type is quarter")
    ozone_season: bool = Field(default=False, description="True for the May 1 - September 30 ozone season")
    so2_mass_tons: float = Field(default=0.0, ge=0, description="SO2 mass, tons, nearest tenth")
    nox_rate_lb_per_mmbtu: float = Field(default=0.0, ge=0, description="Flow-weighted NOx rate, nearest thousandth")
    nox_mass_tons: Optional[float] = Field(default=None, ge=0, description="NOx mass, tons (LME units)")
    co2_mass_tons: float = Field(default=0.0, ge=0, description="CO2 mass, short tons")
    heat_input_mmbtu: float = Field(default=0.0, ge=0, description="Heat input, mmBtu")
    operating_hours: float = Field(default=0.0, ge=0, description="Operating hour count")
    apportioned: bool = Field(default=True, description="Always true (CAMPD apportioned data)")


class SubmissionTotals(BaseModel):
    """Derived totals of a quarterly electronic data report (40 CFR 75.64(a)(8)-(12))."""

    so2_mass_tons: float = Field(default=0.0, ge=0, description="SO2 mass, tons, nearest tenth")
    nox_rate_lb_per_mmbtu: float = Field(default=0.0, ge=0, description="Flow-weighted NOx rate, nearest thousandth")
    nox_mass_tons: Optional[float] = Field(default=None, ge=0, description="NOx mass, tons")
    co2_mass_tons: float = Field(default=0.0, ge=0, description="CO2 mass, short tons")
    heat_input_mmbtu: float = Field(default=0.0, ge=0, description="Heat input, mmBtu")
    operating_hours: float = Field(default=0.0, ge=0, description="Operating hour count")


class EmissionsSubmission(BaseModel):
    """The quarterly electronic data report plus its DR certification."""

    submission_id: str = Field(default="", description="Primary key, e.g. EDR-3-2026-Q1-v2")
    facility_id: int = Field(default=0, ge=0, description="Reporting facility (fk)")
    year: int = Field(default=2000, description="Reporting year")
    quarter: int = Field(default=1, ge=1, le=4, description="Reporting quarter 1-4")
    report_version: int = Field(default=1, ge=1, description="Increments on resubmission")
    edr_format_version: str = Field(default="ECMPS 2.0 JSON", description="Report format (40 CFR 75.64(d))")
    due_date: str = Field(default="2000-01-01", description="Derived 30 days after quarter end")
    submitted_date: Optional[str] = Field(default=None, description="Electronic transfer date")
    certified_by: Optional[str] = Field(default=None, description="Designated representative name (40 CFR 75.64(c))")
    certification_statement: str = Field(default="", description="QC/QA certification statement")
    status: str = Field(default="draft", description="draft | submitted | accepted | rejected | late")
    totals: SubmissionTotals = Field(default_factory=SubmissionTotals, description="Derived quarterly totals")
    validation_errors: List[str] = Field(default_factory=list, description="Validation errors blocking acceptance")
    monitoring_plan_update_included: bool = Field(default=False,
                                                  description="A 75.53(b) plan update accompanied the report")


class AllowanceAccount(BaseModel):
    """A CAMD account whose number is the handle for every transfer and deduction."""

    account_number: str = Field(default="000000FACLTY", pattern=r"^[0-9]{6}FACLTY$",
                                description="Primary key in the form NNNNNNFACLTY")
    account_name: str = Field(default="", description="Account/plant name")
    account_type: str = Field(default="Facility Account", description="CAMD account type")
    facility_id: int = Field(default=0, ge=0, description="Associated facility (fk)")
    owner_operator: str = Field(default="", description="Pipe-delimited owner/operator string")
    state_code: str = Field(default="AL", pattern=r"^[A-Z]{2}$", description="Two-letter state code")
    epa_region: int = Field(default=4, ge=1, le=10, description="EPA region 1-10")
    source_category: str = Field(default="Electric Utility", description="Source category token")
    program_code_info: str = Field(default="", description="Comma list of program codes for the account")
    is_compliance_account: bool = Field(default=False,
                                        description="True only for the source's compliance account")


class AllowanceHolding(BaseModel):
    """Allowances held in an account as a serial-number block by vintage year."""

    account_number: str = Field(default="000000FACLTY", description="Holding account (fk -> AllowanceAccount)")
    account_name: str = Field(default="", description="Account name (identity copy of the account)")
    facility_id: int = Field(default=0, ge=0, description="Associated facility")
    program_code_info: str = Field(default="ARP", description="Program code the block is valid under")
    vintage_year: int = Field(default=1990, ge=1990, description="Control period the allowance is valid for")
    start_block: int = Field(default=1, ge=1, description="First serial number in the block")
    end_block: int = Field(default=1, ge=1, description="Last serial number in the block")
    total_block: int = Field(default=1, ge=1, description="end_block - start_block + 1")
    state_code: str = Field(default="AL", pattern=r"^[A-Z]{2}$", description="Two-letter state code")
    epa_region: int = Field(default=4, ge=1, le=10, description="EPA region 1-10")
    owner_operator: str = Field(default="", description="Pipe-delimited owner/operator string")
    account_type: str = Field(default="Facility Account", description="Account type token")


class AllowanceTransaction(BaseModel):
    """The transfer ledger entry (private transfer, allocation, auction award or deduction)."""

    transaction_id: int = Field(default=0, ge=0, description="Primary key (transactionId)")
    program_code_info: str = Field(default="ARP", description="Program code(s) of the moved allowances")
    transaction_type: str = Field(default="Private Transfer", description="Transaction type")
    transaction_total: int = Field(default=0, ge=0, description="Number of allowances moved")
    sell_account_number: str = Field(default="", description="Seller account number")
    sell_account_name: str = Field(default="", description="Seller account name")
    sell_account_type: str = Field(default="", description="Seller account type")
    buy_account_number: str = Field(default="", description="Buyer account number")
    buy_account_name: str = Field(default="", description="Buyer account name")
    buy_account_type: str = Field(default="", description="Buyer account type")
    transaction_date: str = Field(default="2000-01-01", description="Date of the transfer")
    vintage_year: int = Field(default=1990, ge=1990, description="Vintage year of the allowances")
    start_block: Optional[int] = Field(
        default=None, ge=1, description="First serial number transferred; null on a rejected record")
    end_block: Optional[int] = Field(
        default=None, ge=1, description="Last serial number transferred; null on a rejected record")
    total_block: Optional[int] = Field(
        default=None, ge=1, description="end_block - start_block + 1; null on a rejected record")
    status: str = Field(default="pending", description="pending | recorded | rejected")
    rejection_reason: Optional[str] = Field(default=None, description="Reason the transfer was rejected")
    recordation_date: Optional[str] = Field(default=None, description="Administrator recordation date (40 CFR 97.823)")


class ComplianceObligation(BaseModel):
    """The computed compliance position for a source, program and control period."""

    obligation_id: str = Field(default="", description="Primary key, e.g. OBL-3-ARP-2026")
    facility_id: int = Field(default=0, ge=0, description="Source with the compliance account (fk)")
    compliance_account_number: str = Field(default="", description="Account deductions come from (fk)")
    program_code: str = Field(default="ARP", description="Program code")
    control_period_year: int = Field(default=2000, description="Year of the control period")
    ozone_season: bool = Field(default=False, description="True for the May 1 - September 30 control period")
    emission_tons: float = Field(default=0.0, ge=0, description="Total SO2 or NOx tons for the control period")
    allowances_available_for_deduction: int = Field(default=0, ge=0,
                                                    description="Holdings satisfying 40 CFR 97.824(a)")
    allowances_deducted: int = Field(default=0, ge=0, description="Allowances actually deducted")
    excess_emissions_tons: float = Field(default=0.0, ge=0, description="max(0, emission_tons - allowances_deducted)")
    excess_emissions_ratio: float = Field(default=1.0, ge=0,
                                          description="2 for CSAPR programs (97.824(d)), 1 for ARP SO2")
    excess_penalty_usd: float = Field(default=0.0, ge=0, description="ARP SO2 dollar penalty (40 CFR 77.6)")
    allowance_transfer_deadline: str = Field(default="2000-01-01", description="Derived transfer deadline")
    status: str = Field(default="open", description="open | covered | excess_emissions | deficiency")
    determined_date: Optional[str] = Field(default=None, description="Date the deduction was recorded")


class Deadline(BaseModel):
    """One derived dated obligation row, always computed against DeskProfile.today."""

    deadline_id: str = Field(default="", description="Deadline identifier")
    category: str = Field(default="monitoring_plan", description="Clock family")
    facility_id: Optional[int] = Field(default=None, description="Facility the obligation belongs to")
    subject: str = Field(default="", description="Human-readable subject")
    due_date: str = Field(default="2000-01-01", description="Derived due date")
    days_remaining: int = Field(default=0, description="Days until due; negative means overdue")
    statutory_basis: str = Field(default="", description="Cited rule, e.g. 40 CFR 75.64(a)")
    severity: str = Field(default="info", description="info | warning | critical | overdue")
    status: str = Field(default="open", description="open | met | waived | overdue")


# --------------------------------------------------------------------------------------
# Seed data
# --------------------------------------------------------------------------------------


def _seed_facilities() -> Dict[int, Facility]:
    rows = [
        Facility(facility_record_id=1, facility_id=3, facility_name="Barry", state_code="AL",
                 epa_region=4, county_code="01097", latitude=30.7458, longitude=-88.0019,
                 primary_sic_code="4911", airs_facility_id="0100970008", state_facility_id="AL0003",
                 owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)"),
        Facility(facility_record_id=2, facility_id=8, facility_name="Gorgas", state_code="AL",
                 epa_region=4, county_code="0127", latitude=33.6728, longitude=-87.2647,
                 airs_facility_id="0100730003", state_facility_id="AL0008",
                 owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)"),
        Facility(facility_record_id=3, facility_id=10, facility_name="Greene County", state_code="AL",
                 epa_region=4, county_code="0063", latitude=32.7004, longitude=-87.9025,
                 airs_facility_id="0100630001", state_facility_id="AL0010",
                 owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)"),
        Facility(facility_record_id=4, facility_id=2828, facility_name="Cardinal", state_code="OH",
                 epa_region=5, county_code="39081", latitude=40.4167, longitude=-80.8167,
                 airs_facility_id="3908100042", state_facility_id="OH2828",
                 owner_operator="AEP Generation Resources, Inc.|Buckeye Power, Inc."),
        Facility(facility_record_id=5, facility_id=55247, facility_name="Darby Electric Generating Station",
                 state_code="OH", epa_region=5, county_code="39129", latitude=39.9264,
                 longitude=-83.0397, airs_facility_id="3912900011", state_facility_id="OH55247",
                 owner_operator="AEP Generation Resources, Inc."),
    ]
    return {row.facility_id: row for row in rows}


def _seed_units() -> Dict[str, Unit]:
    rows = [
        Unit(unit_id="1", facility_id=3, unit_type="Horizontal, dry bottom boiler",
             associated_stacks=None, max_hourly_heat_input_mmbtu=4200.0,
             commercial_operation_date="1969-06-01", lme_flag=False, primary_fuel_type="Coal",
             secondary_fuel_type="Natural Gas", so2_controls="Wet FGD",
             nox_controls="Low-NOx burners",
             participating_programs=["ARP", "CSNOX", "CSNOXOS", "CSSO2G2"]),
        Unit(unit_id="2", facility_id=3, unit_type="Tangential-fired boiler", associated_stacks=None,
             max_hourly_heat_input_mmbtu=3800.0, commercial_operation_date="1971-06-01",
             lme_flag=False, primary_fuel_type="Coal", secondary_fuel_type=None,
             so2_controls="Wet FGD", nox_controls="Selective catalytic reduction",
             participating_programs=["ARP", "CSNOX", "CSNOXOS", "CSSO2G2"]),
        Unit(unit_id="CT-1", facility_id=3, unit_type="Combined cycle combustion turbine",
             associated_stacks=None, max_hourly_heat_input_mmbtu=1200.0,
             commercial_operation_date="2001-05-01", lme_flag=True, primary_fuel_type="Natural Gas",
             secondary_fuel_type=None, so2_controls=None, nox_controls="Dry low-NOx combustors",
             participating_programs=["CSNOX", "CSNOXOS"]),
        Unit(unit_id="1", facility_id=8, unit_type="Cyclone boiler", associated_stacks=None,
             max_hourly_heat_input_mmbtu=2600.0, commercial_operation_date="1972-04-01",
             lme_flag=False, primary_fuel_type="Coal", secondary_fuel_type=None,
             so2_controls="Dry sorbent injection", nox_controls="Low-NOx burners",
             participating_programs=["ARP", "CSNOX", "CSSO2G2"]),
        Unit(unit_id="1", facility_id=10, unit_type="Combined cycle combustion turbine",
             associated_stacks=None, max_hourly_heat_input_mmbtu=900.0,
             commercial_operation_date="2003-06-01", lme_flag=False,
             primary_fuel_type="Natural Gas", secondary_fuel_type=None, so2_controls=None,
             nox_controls="Dry low-NOx combustors",
             participating_programs=["CSNOX", "CSNOXOS"]),
    ]
    return {f"{row.facility_id}:{row.unit_id}": row for row in rows}


def _seed_plans() -> Dict[str, MonitoringPlan]:
    plans: Dict[str, MonitoringPlan] = {}

    v3 = MonitoringPlan(
        plan_id="MP-3-1-v3", facility_id=3, unit_id="1", version=3, status="superseded",
        monitoring_methodologies=["CEMS_APPENDIX_B"], submitted_date="2025-02-01",
        approved_date="2025-02-20", required_by_date="2025-11-17", update_reason="annual_update",
        components=[
            MonitorComponent(component_id="3-1-SO2-A", plan_id="MP-3-1-v3",
                             monitoring_system_type="SO2 CEMS", system_identifier="3-1-SO2-A",
                             serial_number="SN-2231", span_value=500.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2025-02-10",
                             next_rata_due_date="2026-02-10"),
            MonitorComponent(component_id="3-1-NOX-A", plan_id="MP-3-1-v3",
                             monitoring_system_type="NOx CEMS", system_identifier="3-1-NOX-A",
                             serial_number="SN-8871", span_value=250.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2025-02-10",
                             next_rata_due_date="2026-02-10"),
        ])
    v4 = MonitoringPlan(
        plan_id="MP-3-1-v4", facility_id=3, unit_id="1", version=4, status="approved",
        monitoring_methodologies=["CEMS_APPENDIX_B"], submitted_date="2026-03-01",
        approved_date="2026-03-20", required_by_date="2026-11-17", update_reason="annual_update",
        components=[
            MonitorComponent(component_id="3-1-SO2-A", plan_id="MP-3-1-v4",
                             monitoring_system_type="SO2 CEMS", system_identifier="3-1-SO2-A",
                             serial_number="SN-2231", span_value=500.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2026-02-10",
                             next_rata_due_date="2027-02-10"),
            MonitorComponent(component_id="3-1-NOX-A", plan_id="MP-3-1-v4",
                             monitoring_system_type="NOx CEMS", system_identifier="3-1-NOX-A",
                             serial_number="SN-8871", span_value=250.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2026-02-10",
                             next_rata_due_date="2027-02-10"),
            MonitorComponent(component_id="3-1-FLOW-A", plan_id="MP-3-1-v4",
                             monitoring_system_type="Flow monitor", system_identifier="3-1-FLOW-A",
                             serial_number="SN-4410", span_value=1200.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2026-02-12",
                             next_rata_due_date="2027-02-12"),
            MonitorComponent(component_id="3-1-CO2-A", plan_id="MP-3-1-v4",
                             monitoring_system_type="CO2 CEMS", system_identifier="3-1-CO2-A",
                             serial_number="SN-5502", span_value=20.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2026-02-12",
                             next_rata_due_date="2027-02-12"),
        ])
    p_3_2 = MonitoringPlan(
        plan_id="MP-3-2-v1", facility_id=3, unit_id="2", version=1, status="approved",
        monitoring_methodologies=["CEMS_APPENDIX_B"], submitted_date="2025-03-03",
        approved_date="2025-03-24", required_by_date="2026-10-25", update_reason="initial_plan",
        components=[
            MonitorComponent(component_id="3-2-SO2-A", plan_id="MP-3-2-v1",
                             monitoring_system_type="SO2 CEMS", system_identifier="3-2-SO2-A",
                             serial_number="SN-3312", span_value=500.0, location="Stack 2",
                             certification_status="certified", last_certification_date="2025-03-15",
                             next_rata_due_date="2026-08-15"),
            MonitorComponent(component_id="3-2-NOX-A", plan_id="MP-3-2-v1",
                             monitoring_system_type="NOx CEMS", system_identifier="3-2-NOX-A",
                             serial_number="SN-3313", span_value=250.0, location="Stack 2",
                             certification_status="recertification_required",
                             last_certification_date="2024-11-20", next_rata_due_date="2026-06-30"),
        ])
    p_ct1 = MonitoringPlan(
        plan_id="MP-3-CT-1-v1", facility_id=3, unit_id="CT-1", version=1, status="draft",
        monitoring_methodologies=["APPENDIX_E", "LME"], submitted_date=None, approved_date=None,
        required_by_date="2026-11-17", update_reason="initial_plan",
        components=[
            MonitorComponent(component_id="3-CT1-NOX-A", plan_id="MP-3-CT-1-v1",
                             monitoring_system_type="NOx CEMS", system_identifier="3-CT1-NOX-A",
                             serial_number="SN-7781", span_value=100.0, location="Stack CT1",
                             certification_status="not_certified", last_certification_date=None,
                             next_rata_due_date=None),
        ])
    p_8_1 = MonitoringPlan(
        plan_id="MP-8-1-v2", facility_id=8, unit_id="1", version=2, status="approved",
        monitoring_methodologies=["CEMS_APPENDIX_B"], submitted_date="2026-02-20",
        approved_date="2026-03-10", required_by_date="2026-11-17", update_reason="annual_update",
        components=[
            MonitorComponent(component_id="8-1-SO2-A", plan_id="MP-8-1-v2",
                             monitoring_system_type="SO2 CEMS", system_identifier="8-1-SO2-A",
                             serial_number="SN-6612", span_value=500.0, location="Stack 1",
                             certification_status="certified", last_certification_date="2026-02-01",
                             next_rata_due_date="2027-02-01"),
        ])
    for plan in (v3, v4, p_3_2, p_ct1, p_8_1):
        plans[plan.plan_id] = plan
    return plans


def _seed_qa_tests() -> Dict[str, QATest]:
    rows = [
        QATest(test_id="QA-3-1-RATA-1", facility_id=3, unit_id="1", component_id="3-1-SO2-A",
               test_type="RATA", begin_date="2026-01-20", end_date="2026-01-20",
               operating_days_covered=0, result_value=2.1, result_status="pass",
               reporting_period="2026-Q1", submit_deadline="2026-04-30",
               submitted_date="2026-04-28"),
        QATest(test_id="QA-3-1-NOX-RATA-1", facility_id=3, unit_id="1", component_id="3-1-NOX-A",
               test_type="RATA", begin_date="2026-01-21", end_date="2026-01-21",
               operating_days_covered=0, result_value=3.4, result_status="pass",
               reporting_period="2026-Q1", submit_deadline="2026-04-30",
               submitted_date="2026-04-28"),
        QATest(test_id="QA-3-1-7DAY-1", facility_id=3, unit_id="1", component_id="3-1-SO2-A",
               test_type="7_day_calibration_error", begin_date="2026-01-02", end_date="2026-01-22",
               operating_days_covered=21, result_value=1.1, result_status="pass",
               reporting_period="2026-Q1", submit_deadline="2026-04-30",
               submitted_date="2026-04-28"),
        QATest(test_id="QA-3-1-DAILY-1", facility_id=3, unit_id="1", component_id="3-1-SO2-A",
               test_type="daily_calibration_error", begin_date="2026-01-01", end_date="2026-01-10",
               operating_days_covered=10, result_value=0.4, result_status="pass",
               reporting_period="2026-Q1", submit_deadline="2026-04-30",
               submitted_date="2026-04-28"),
        QATest(test_id="QA-3-1-FLOW-RATA-1", facility_id=3, unit_id="1", component_id="3-1-FLOW-A",
               test_type="flow_RATA", begin_date="2026-02-12", end_date="2026-02-12",
               operating_days_covered=0, result_value=1.6, result_status="pass",
               reporting_period="2026-Q1", submit_deadline="2026-04-30",
               submitted_date="2026-04-28"),
        QATest(test_id="QA-3-2-RATA-1", facility_id=3, unit_id="2", component_id="3-2-SO2-A",
               test_type="RATA", begin_date="2025-03-15", end_date="2025-03-15",
               operating_days_covered=0, result_value=4.2, result_status="pass",
               reporting_period="2025-Q1", submit_deadline="2025-04-30",
               submitted_date="2025-04-20"),
        QATest(test_id="QA-3-2-ABORT-1", facility_id=3, unit_id="2", component_id="3-2-NOX-A",
               test_type="RATA", begin_date="2026-06-24", end_date="2026-06-24",
               operating_days_covered=0, result_value=0.0, result_status="aborted",
               reporting_period="2026-Q2", submit_deadline="2026-07-30",
               submitted_date=None),
    ]
    return {row.test_id: row for row in rows}


def _seed_applications() -> Dict[str, CertificationApplication]:
    app = CertificationApplication(
        application_id="CERT-3-2-2026", unit_id="2", facility_id=3,
        application_type="recertification", trigger_reason="replacement_or_change",
        planned_test_date="2026-11-15", test_window_start="2026-10-25", test_window_end="2026-12-05",
        status="pending", submitted_date="2026-10-10", sp_epa_determination_date=None,
        provisional_certification_date=None, affected_component_ids=["3-2-NOX-A"],
        missed_window_flag=False)
    return {app.application_id: app}


def _seed_hourly() -> Dict[str, HourlyEmissionRecord]:
    out: Dict[str, HourlyEmissionRecord] = {}
    for day in range(1, 11):
        current = date(2026, 1, day)
        for hour in range(24):
            record_id = f"3-1-{current.strftime('%Y%m%d')}-{hour:02d}"
            out[record_id] = HourlyEmissionRecord(
                record_id=record_id, facility_id=3, unit_id="1", date=current.isoformat(),
                hour=hour, operating_time_minutes=60, gross_load_mw=210.0,
                heat_input_mmbtu=2100.0, co2_mass_short_tons=220.0, so2_mass_lb=310.0,
                nox_rate_lb_per_mmbtu=0.084, nox_mass_lb=176.0, methodology="monitored",
                substitute_data_reason_code=None, monitoring_plan_version=4,
                primary_fuel_type="Coal")
    return out


def _seed_submissions() -> Dict[str, EmissionsSubmission]:
    dr = "J. A. Whitfield, Designated Representative"
    statement = ("Monitoring data were recorded in accordance with 40 CFR Part 75 quality "
                 "control and quality assurance requirements; substitute values do not "
                 "systematically underestimate SO2 or NOx emissions.")
    specs = [
        (3, 2025, 1, 1, "2025-04-25", "accepted", 3200.0, 0.082, 850.0, 615000.0, 5_200_000.0, 1500.0),
        (3, 2025, 2, 1, "2025-07-24", "accepted", 3300.0, 0.083, 900.0, 622000.0, 5_260_000.0, 1520.0),
        (3, 2025, 3, 1, "2025-10-21", "accepted", 3250.0, 0.081, 880.0, 618000.0, 5_220_000.0, 1510.0),
        (3, 2025, 4, 1, "2026-01-26", "accepted", 3250.0, 0.084, 870.0, 612000.0, 5_180_000.0, 1490.0),
        (3, 2026, 2, 1, "2026-07-28", "accepted", 180.5, 0.084, 130.0, 41_500.0, 350_000.0, 320.0),
    ]
    out: Dict[str, EmissionsSubmission] = {}
    for fid, year, quarter, version, submitted, status, so2, nox_rate, nox_mass, co2, heat, hours in specs:
        submission_id = f"EDR-{fid}-{year}-Q{quarter}-v{version}"
        out[submission_id] = EmissionsSubmission(
            submission_id=submission_id, facility_id=fid, year=year, quarter=quarter,
            report_version=version, edr_format_version="ECMPS 2.0 JSON",
            due_date=_iso(_quarter_due(year, quarter)), submitted_date=submitted,
            certified_by=dr, certification_statement=statement, status=status,
            totals=SubmissionTotals(so2_mass_tons=so2, nox_rate_lb_per_mmbtu=nox_rate,
                                    nox_mass_tons=nox_mass, co2_mass_tons=co2,
                                    heat_input_mmbtu=heat, operating_hours=hours),
            validation_errors=[], monitoring_plan_update_included=True)
    rejected_id = "EDR-3-2026-Q1-v2"
    out[rejected_id] = EmissionsSubmission(
        submission_id=rejected_id, facility_id=3, year=2026, quarter=1, report_version=2,
        edr_format_version="ECMPS 2.0 JSON", due_date="2026-04-30", submitted_date="2026-05-04",
        certified_by=dr, certification_statement=statement, status="rejected",
        totals=SubmissionTotals(so2_mass_tons=37.2, nox_rate_lb_per_mmbtu=0.084,
                                nox_mass_tons=21.1, co2_mass_tons=52800.0,
                                heat_input_mmbtu=504000.0, operating_hours=240.0),
        validation_errors=[
            "missing hours: 2112 of 2160 required hours absent for 2026-Q1 "
            "(40 CFR 75.64(a)); resubmit with an incremented report_version"],
        monitoring_plan_update_included=False)
    return out


def _seed_accounts() -> Dict[str, AllowanceAccount]:
    rows = [
        AllowanceAccount(account_number="000003FACLTY", account_name="Barry",
                         account_type="Compliance Account", facility_id=3,
                         owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)",
                         state_code="AL", epa_region=4,
                         program_code_info="ARP,CSNOX,CSNOXOS,CSSO2G2,MATS",
                         is_compliance_account=True),
        AllowanceAccount(account_number="000008FACLTY", account_name="Gorgas",
                         account_type="Compliance Account", facility_id=8,
                         owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)",
                         state_code="AL", epa_region=4,
                         program_code_info="ARP,CSNOX,CSSO2G2,MATS", is_compliance_account=True),
        AllowanceAccount(account_number="000010FACLTY", account_name="Greene County",
                         account_type="Compliance Account", facility_id=10,
                         owner_operator="Alabama Power Company (Operator)|Alabama Power Company (Owner)",
                         state_code="AL", epa_region=4,
                         program_code_info="CSNOX,CSNOXOS,MATS", is_compliance_account=True),
        AllowanceAccount(account_number="002828FACLTY", account_name="Cardinal",
                         account_type="Facility Account", facility_id=2828,
                         owner_operator="AEP Generation Resources, Inc.|Buckeye Power, Inc.",
                         state_code="OH", epa_region=5, program_code_info="ARP,CSNOXOS,MATS",
                         is_compliance_account=False),
        AllowanceAccount(account_number="055247FACLTY",
                         account_name="Darby Electric Generating Station",
                         account_type="Facility Account", facility_id=55247,
                         owner_operator="AEP Generation Resources, Inc.", state_code="OH",
                         epa_region=5, program_code_info="ARP,CSNOXOS,MATS",
                         is_compliance_account=False),
    ]
    return {row.account_number: row for row in rows}


def _seed_holdings() -> Dict[str, AllowanceHolding]:
    accounts = _seed_accounts()

    def block(account_number: str, program: str, vintage: int, start: int, end: int) -> AllowanceHolding:
        account = accounts[account_number]
        return AllowanceHolding(
            account_number=account_number, account_name=account.account_name,
            facility_id=account.facility_id, program_code_info=program, vintage_year=vintage,
            start_block=start, end_block=end, total_block=end - start + 1,
            state_code=account.state_code, epa_region=account.epa_region,
            owner_operator=account.owner_operator, account_type=account.account_type)

    rows = [
        block("000003FACLTY", "ARP", 2025, 100001, 112000),
        block("000003FACLTY", "ARP", 2026, 200001, 212000),
        block("000003FACLTY", "CSNOX", 2025, 300001, 304500),
        block("000003FACLTY", "CSNOX", 2026, 310001, 310258),
        block("000003FACLTY", "CSNOXOS", 2025, 400001, 401000),
        block("000003FACLTY", "CSNOXOS", 2026, 500001, 500058),
        block("000003FACLTY", "CSNOXOS", 2026, 900201, 900400),
        block("000003FACLTY", "CSSO2G2", 2025, 600001, 604000),
        block("000003FACLTY", "CSSO2G2", 2026, 610001, 616000),
        block("002828FACLTY", "ARP", 2016, 266955, 276987),
        block("002828FACLTY", "ARP", 2026, 280001, 285000),
        block("002828FACLTY", "CSNOXOS", 2026, 286001, 286500),
        block("055247FACLTY", "ARP", 2026, 701001, 701500),
        block("055247FACLTY", "CSNOXOS", 2026, 900001, 900200),
    ]
    return {f"{row.account_number}:{row.program_code_info}:{row.vintage_year}:{row.start_block}": row
            for row in rows}


def _seed_transactions() -> Dict[int, AllowanceTransaction]:
    accounts = _seed_accounts()

    def txn(transaction_id: int, program: str, ttype: str, total: int, vintage: int,
            sell: str, buy: str, start: int, tdate: str, status: str,
            recordation: Optional[str], reason: Optional[str] = None) -> AllowanceTransaction:
        seller, buyer = accounts[sell], accounts[buy]
        return AllowanceTransaction(
            transaction_id=transaction_id, program_code_info=program, transaction_type=ttype,
            transaction_total=total, sell_account_number=seller.account_number,
            sell_account_name=seller.account_name, sell_account_type=seller.account_type,
            buy_account_number=buyer.account_number, buy_account_name=buyer.account_name,
            buy_account_type=buyer.account_type, transaction_date=tdate, vintage_year=vintage,
            start_block=start, end_block=start + total - 1, total_block=total, status=status,
            rejection_reason=reason, recordation_date=recordation)

    rows = [
        txn(9880, "ARP", "Allocation", 12000, 2025, "002828FACLTY", "000003FACLTY", 100001,
            "2025-12-15", "recorded", "2025-12-17"),
        txn(9881, "CSNOX", "Allocation", 4500, 2025, "002828FACLTY", "000003FACLTY", 300001,
            "2025-12-15", "recorded", "2025-12-17"),
        txn(9882, "CSNOXOS", "Allocation", 58, 2026, "002828FACLTY", "000003FACLTY", 500001,
            "2026-01-14", "recorded", "2026-01-16"),
        txn(9883, "ARP", "Private Transfer", 10033, 2016, "002828FACLTY", "055247FACLTY", 266955,
            "2014-11-24", "rejected", None,
            "after_transfer_deadline: transfer submitted after the allowance transfer deadline "
            "for the 2016 control period (40 CFR 72.2, 73.35(a))"),
        txn(9884, "CSNOXOS", "Private Transfer", 200, 2026, "055247FACLTY", "000003FACLTY", 900201,
            "2026-09-15", "recorded", "2026-09-17"),
    ]
    return {row.transaction_id: row for row in rows}


class DeskState(BaseModel):
    """Complete state of the power-sector emissions compliance desk."""

    current_time: str = Field(default="2026-10-14T00:00:00Z",
                              description="Current desk time as an ISO-8601 timestamp")
    profile: DeskProfile = Field(default_factory=DeskProfile,
                                 description="Desk identity and temporal anchor")
    facilities: Dict[int, Facility] = Field(default_factory=_seed_facilities,
                                            description="Facilities keyed by facility_id")
    units: Dict[str, Unit] = Field(default_factory=_seed_units,
                                   description="Units keyed by 'facility_id:unit_id'")
    monitoring_plans: Dict[str, MonitoringPlan] = Field(default_factory=_seed_plans,
                                                        description="Monitoring plan versions keyed by plan_id")
    qa_tests: Dict[str, QATest] = Field(default_factory=_seed_qa_tests,
                                        description="QA/certification tests keyed by test_id")
    certification_applications: Dict[str, CertificationApplication] = Field(
        default_factory=_seed_applications,
        description="Certification applications keyed by application_id")
    hourly_emissions: Dict[str, HourlyEmissionRecord] = Field(
        default_factory=_seed_hourly, description="Raw hourly emission records keyed by record_id")
    emissions_submissions: Dict[str, EmissionsSubmission] = Field(
        default_factory=_seed_submissions,
        description="Quarterly emissions submissions keyed by submission_id")
    allowance_accounts: Dict[str, AllowanceAccount] = Field(
        default_factory=_seed_accounts, description="Allowance accounts keyed by account_number")
    allowance_holdings: Dict[str, AllowanceHolding] = Field(
        default_factory=_seed_holdings,
        description="Serial-block allowance holdings keyed by account:program:vintage:start_block")
    allowance_transactions: Dict[int, AllowanceTransaction] = Field(
        default_factory=_seed_transactions,
        description="Allowance transactions keyed by transaction_id")
    compliance_obligations: Dict[str, ComplianceObligation] = Field(
        default_factory=dict, description="Compliance obligations keyed by obligation_id")
    counters: Dict[str, int] = Field(default_factory=lambda: {"transaction": 9884, "qa_test": 7},
                                     description="Deterministic ID counters owned by the runtime")
    api_usage: Dict[str, int] = Field(default_factory=dict,
                                      description="CAM API requests used per hour bucket")


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/profile",
        "/facilities",
        "/units",
        "/monitoring_plans",
        "/qa_tests",
        "/certification_applications",
        "/hourly_emissions",
        "/emissions_submissions",
        "/allowance_accounts",
        "/allowance_holdings",
        "/allowance_transactions",
        "/compliance_obligations",
        "/counters",
        "/api_usage",
    ],
    "advance": [
        "/current_time",
        "/profile/today",
        "/units",
        "/monitoring_plans",
        "/qa_tests",
        "/certification_applications",
        "/hourly_emissions",
        "/emissions_submissions",
        "/allowance_holdings",
        "/allowance_transactions",
        "/compliance_obligations",
        "/counters",
        "/api_usage",
    ],
    "protected": [
        "/profile/desk_id",
        "/profile/company_name",
        "/profile/designated_representative",
        "/profile/participating_programs",
        "/profile/facility_ids",
        "/facilities",
        "/allowance_accounts",
    ],
    "collections": {
        "/facilities": {"key": "facility_id"},
        "/monitoring_plans": {"key": "plan_id"},
        "/qa_tests": {"key": "test_id"},
        "/certification_applications": {"key": "application_id"},
        "/hourly_emissions": {"key": "record_id"},
        "/emissions_submissions": {"key": "submission_id"},
        "/allowance_accounts": {"key": "account_number"},
        "/allowance_transactions": {"key": "transaction_id", "counter": "/counters/transaction"},
        "/compliance_obligations": {"key": "obligation_id"},
    },
}


def _rows(container) -> List[dict]:
    if not isinstance(container, dict):
        return []
    return [row for row in container.values() if isinstance(row, dict)]


def _holdings_total(holdings: List[dict], account_number: str, program: str, vintage: int) -> int:
    return sum(int(h.get("total_block", 0)) for h in holdings
               if h.get("account_number") == account_number
               and h.get("program_code_info") == program
               and h.get("vintage_year") == vintage)


def _facility_keys(facilities: dict) -> set:
    """Facility ids as strings: JSON round-tripping stringifies the integer keys."""
    if not isinstance(facilities, dict):
        return set()
    return {str(key) for key in facilities}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a host-authored seed/advance transition.

    Raises ValueError for invalid record links, conflicting identity copies, incomplete
    domain effects (a recorded transfer that does not move allowances) or changed
    committed history.  Never mutates its inputs.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")

    facilities = after.get("facilities") or {}
    facility_keys = _facility_keys(facilities)
    units = after.get("units") or {}
    plans = after.get("monitoring_plans") or {}
    accounts = after.get("allowance_accounts") or {}
    holdings = _rows(after.get("allowance_holdings"))
    transactions = after.get("allowance_transactions") or {}

    # ---- serial-block arithmetic and non-overlap (40 CFR 73.34 / 97.824)
    spans: Dict[tuple, List[tuple]] = {}
    for holding in holdings:
        start = holding.get("start_block")
        end = holding.get("end_block")
        total = holding.get("total_block")
        if not isinstance(start, int) or not isinstance(end, int) or end < start:
            raise ValueError("allowance holding has an invalid serial block")
        if total != end - start + 1:
            raise ValueError("allowance holding total_block != end_block - start_block + 1")
        if holding.get("vintage_year", 0) < 1990:
            raise ValueError("allowance holding has an out-of-range vintage year")
        group = (holding.get("account_number"), holding.get("program_code_info"),
                 holding.get("vintage_year"))
        for other_start, other_end in spans.get(group, []):
            if not (end < other_start or start > other_end):
                raise ValueError("overlapping allowance serial blocks in one account/program/vintage")
        spans.setdefault(group, []).append((start, end))

    # ---- identity copies on holdings must match their account
    for holding in holdings:
        account = accounts.get(holding.get("account_number"))
        if account is None:
            raise ValueError("allowance holding references an unknown account")
        for field in ("account_name", "account_type", "facility_id", "state_code",
                      "epa_region", "owner_operator"):
            if holding.get(field) != account.get(field):
                raise ValueError(f"conflicting account identity copy: holding.{field}")

    # ---- units / plans / components linkage
    for key, unit in units.items():
        if str(unit.get("facility_id")) not in facility_keys:
            raise ValueError("unit references an unknown facility")
        if str(key) != f"{unit.get('facility_id')}:{unit.get('unit_id')}":
            raise ValueError("unit key does not match facility_id:unit_id")
    unit_keys = {str(key) for key in units}
    component_index = set()
    for plan_id, plan in plans.items():
        if str(plan.get("facility_id")) not in facility_keys:
            raise ValueError("monitoring plan references an unknown facility")
        if f"{plan.get('facility_id')}:{plan.get('unit_id')}" not in unit_keys:
            raise ValueError("monitoring plan references an unknown unit")
        if plan.get("version", 0) < 1:
            raise ValueError("monitoring plan version must be >= 1")
        for component in plan.get("components", []):
            if component.get("plan_id") != plan_id:
                raise ValueError("monitor component plan_id does not match its parent plan")
            if not component.get("system_identifier"):
                raise ValueError("monitor component is missing system_identifier")
            component_index.add((plan.get("facility_id"), plan.get("unit_id"),
                                 component.get("component_id")))

    for test in _rows(after.get("qa_tests")):
        if test.get("end_date", "") < test.get("begin_date", ""):
            raise ValueError("QA test end_date precedes begin_date")
        if (test.get("facility_id"), test.get("unit_id"),
                test.get("component_id")) not in component_index:
            raise ValueError("QA test references an unknown monitor component")

    for submission in _rows(after.get("emissions_submissions")):
        if str(submission.get("facility_id")) not in facility_keys:
            raise ValueError("emissions submission references an unknown facility")
        if submission.get("status") in ("submitted", "accepted", "late"):
            if not submission.get("certified_by") or not submission.get("submitted_date"):
                raise ValueError("a submitted emissions report must be certified and dated")

    for obligation in _rows(after.get("compliance_obligations")):
        if obligation.get("compliance_account_number") not in accounts:
            raise ValueError("compliance obligation references an unknown account")
        if obligation.get("allowances_deducted", 0) > obligation.get(
                "allowances_available_for_deduction", 0):
            raise ValueError("compliance obligation deducts more allowances than are available")

    for transaction in _rows(transactions):
        start = transaction.get("start_block")
        end = transaction.get("end_block")
        total = transaction.get("total_block")
        if start is None or end is None or total is None:
            if transaction.get("status") != "rejected":
                raise ValueError("a recorded allowance transaction needs a serial block")
        elif total != end - start + 1:
            raise ValueError("allowance transaction has inconsistent serial block arithmetic")
        if transaction.get("status") == "recorded" and not transaction.get("recordation_date"):
            raise ValueError("a recorded allowance transaction needs a recordation date")
        if transaction.get("status") == "rejected" and not transaction.get("rejection_reason"):
            raise ValueError("a rejected allowance transaction needs a rejection reason")

    # ---- incomplete domain effects: a newly recorded private transfer must move allowances
    before_transactions = before.get("allowance_transactions") or {}
    before_holdings = _rows(before.get("allowance_holdings"))
    for key, transaction in transactions.items():
        if str(key) in {str(k) for k in before_transactions}:
            continue
        if transaction.get("status") != "recorded":
            continue
        if transaction.get("transaction_type") != "Private Transfer":
            continue
        total = int(transaction.get("transaction_total", 0))
        program = transaction.get("program_code_info")
        vintage = transaction.get("vintage_year")
        seller = transaction.get("sell_account_number")
        buyer = transaction.get("buy_account_number")
        sold = (_holdings_total(before_holdings, seller, program, vintage)
                - _holdings_total(holdings, seller, program, vintage))
        bought = (_holdings_total(holdings, buyer, program, vintage)
                  - _holdings_total(before_holdings, buyer, program, vintage))
        if sold != total or bought != total:
            raise ValueError("a recorded private transfer must move the transferred allowances "
                             "between the seller and buyer accounts")

    if mode == "advance":
        profile_before = before.get("profile") or {}
        profile_after = after.get("profile") or {}
        for field in ("desk_id", "company_name", "designated_representative", "facility_ids",
                      "participating_programs"):
            if profile_before.get(field) != profile_after.get(field):
                raise ValueError(f"desk identity field {field!r} is immutable")
        for key, facility in (before.get("facilities") or {}).items():
            if facilities.get(key) != facility:
                raise ValueError("facility identity is immutable under advance")
        for key, account in (before.get("allowance_accounts") or {}).items():
            if accounts.get(key) != account:
                raise ValueError("allowance account identity is immutable under advance")
        for key, submission in (before.get("emissions_submissions") or {}).items():
            if submission.get("status") in ("submitted", "accepted", "late"):
                if (after.get("emissions_submissions") or {}).get(key) != submission:
                    raise ValueError("committed quarterly report history is immutable")
        for key, obligation in (before.get("compliance_obligations") or {}).items():
            if obligation.get("status") != "open":
                if (after.get("compliance_obligations") or {}).get(key) != obligation:
                    raise ValueError("a determined compliance obligation is immutable")


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class PowerSectorEmissionsComplianceDesk:
    """The emissions monitoring and allowance-compliance desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in ``self.config``."""
        self.config = DeskState(**config)

    # ------------------------------------------------------------------ private helpers

    def _today(self) -> date:
        return _parse_date(self.config.profile.today)

    def _facility(self, facility_id) -> Optional[Facility]:
        return self.config.facilities.get(facility_id)

    @staticmethod
    def _unit_key(facility_id: int, unit_id: str) -> str:
        return f"{facility_id}:{unit_id}"

    def _unit(self, facility_id, unit_id) -> Optional[Unit]:
        return self.config.units.get(f"{facility_id}:{unit_id}")

    def _facility_units(self, facility_id) -> List[Unit]:
        rows = [u for u in self.config.units.values() if u.facility_id == facility_id]
        return sorted(rows, key=lambda u: u.unit_id)

    def _unit_plans(self, facility_id: int, unit_id: str) -> List[MonitoringPlan]:
        rows = [p for p in self.config.monitoring_plans.values()
                if p.facility_id == facility_id and p.unit_id == unit_id]
        return sorted(rows, key=lambda p: p.version)

    def _current_plan(self, facility_id: int, unit_id: str) -> Optional[MonitoringPlan]:
        plans = self._unit_plans(facility_id, unit_id)
        return plans[-1] if plans else None

    def _in_force_plan(self, facility_id: int, unit_id: str) -> Optional[MonitoringPlan]:
        """Highest plan version that governs data (drafts never govern)."""
        rows = [p for p in self._unit_plans(facility_id, unit_id) if p.status != "draft"]
        rows.sort(key=lambda p: p.version)
        return rows[-1] if rows else None

    def _plan_for_version(self, facility_id: int, unit_id: str, version: int):
        for plan in self._unit_plans(facility_id, unit_id):
            if plan.version == version:
                return plan
        return None

    def _compliance_account(self, facility_id: int) -> Optional[AllowanceAccount]:
        rows = [a for a in self.config.allowance_accounts.values()
                if a.facility_id == facility_id and a.is_compliance_account]
        rows.sort(key=lambda a: a.account_number)
        return rows[0] if rows else None

    def _required_by(self, facility_id: int, unit_id: str) -> str:
        today = self._today()
        applications = [a for a in self.config.certification_applications.values()
                        if a.facility_id == facility_id and a.unit_id == unit_id
                        and a.status in ("planned", "pending") and a.planned_test_date]
        if applications:
            applications.sort(key=lambda a: (a.planned_test_date, a.application_id))
            planned = _parse_date(applications[0].planned_test_date)
            return _iso(planned - timedelta(days=21))
        return _iso(date(today.year + 1, 1, 1) - timedelta(days=45))

    def _certified(self, facility_id: int, unit_id: str) -> Optional[str]:
        """Return the component id of the first system that is not usable, or None."""
        plan = self._in_force_plan(facility_id, unit_id)
        if plan is None:
            return "unknown"
        for component in plan.components:
            if component.certification_status in ("not_certified", "recertification_required"):
                return component.component_id
        return None

    def _hours_in_quarter(self, facility_id: int, unit_id: str, year: int, quarter: int):
        start, end = _quarter_start(year, quarter), _quarter_end(year, quarter)
        rows = [r for r in self.config.hourly_emissions.values()
                if r.facility_id == facility_id and r.unit_id == unit_id
                and start <= _parse_date(r.date) <= end]
        return sorted(rows, key=lambda r: (r.date, r.hour))

    def _operating_hours(self, facility_id: int, unit_id: str, year: int, quarter: int) -> float:
        rows = self._hours_in_quarter(facility_id, unit_id, year, quarter)
        return round(sum(r.operating_time_minutes for r in rows) / 60.0, 1)

    def _qa_operating_quarters(self, facility_id: int, unit_id: str) -> int:
        today = self._today()
        count = 0
        year, quarter = today.year, (today.month - 1) // 3 + 1
        for _ in range(8):
            if self._operating_hours(facility_id, unit_id, year, quarter) >= 168.0:
                count += 1
            quarter -= 1
            if quarter == 0:
                quarter = 4
                year -= 1
        return count

    @staticmethod
    def _nox_mass_lb(record: HourlyEmissionRecord) -> float:
        if record.nox_mass_lb is not None:
            return float(record.nox_mass_lb)
        if record.nox_rate_lb_per_mmbtu is not None:
            return float(record.heat_input_mmbtu) * float(record.nox_rate_lb_per_mmbtu)
        return 0.0

    def _aggregate(self, records: List[HourlyEmissionRecord]) -> SubmissionTotals:
        so2_lb = sum(r.so2_mass_lb for r in records)
        co2 = sum(r.co2_mass_short_tons for r in records)
        heat = sum(r.heat_input_mmbtu for r in records)
        nox_lb = sum(self._nox_mass_lb(r) for r in records)
        minutes = sum(r.operating_time_minutes for r in records)
        rate = round(nox_lb / heat, 3) if heat > 0 else 0.0
        return SubmissionTotals(
            so2_mass_tons=round(so2_lb / 2000.0, 1),
            nox_rate_lb_per_mmbtu=rate,
            nox_mass_tons=round(nox_lb / 2000.0, 1) if records else None,
            co2_mass_tons=round(co2, 1),
            heat_input_mmbtu=round(heat, 1),
            operating_hours=round(minutes / 60.0, 1))

    def _latest_submission(self, facility_id: int, year: int, quarter: int):
        rows = [s for s in self.config.emissions_submissions.values()
                if s.facility_id == facility_id and s.year == year and s.quarter == quarter]
        if not rows:
            return None
        rows.sort(key=lambda s: s.report_version)
        return rows[-1]

    def _program_is_so2(self, program_code: str) -> bool:
        return program_code in SO2_PROGRAMS

    def _quarter_report_tons(self, facility_id: int, year: int, quarter: int,
                             program_code: str) -> Optional[float]:
        submission = self._latest_submission(facility_id, year, quarter)
        if submission is None or submission.status not in ("submitted", "accepted", "late"):
            return None
        if self._program_is_so2(program_code):
            return float(submission.totals.so2_mass_tons)
        return float(submission.totals.nox_mass_tons or 0.0)

    def _quarter_hourly_tons(self, facility_id: int, year: int, quarter: int,
                             program_code: str) -> float:
        start, end = _quarter_start(year, quarter), _quarter_end(year, quarter)
        rows = [r for r in self.config.hourly_emissions.values()
                if r.facility_id == facility_id and start <= _parse_date(r.date) <= end]
        if self._program_is_so2(program_code):
            return round(sum(r.so2_mass_lb for r in rows) / 2000.0, 1)
        return round(sum(self._nox_mass_lb(r) for r in rows) / 2000.0, 1)

    def _quarter_tons(self, facility_id: int, year: int, quarter: int,
                      program_code: str) -> float:
        reported = self._quarter_report_tons(facility_id, year, quarter, program_code)
        if reported is not None:
            return reported
        return self._quarter_hourly_tons(facility_id, year, quarter, program_code)

    def _control_period_tons(self, facility_id: int, year: int, ozone_season: bool,
                             program_code: str) -> float:
        total = 0.0
        for quarter in _quarters_for_period(year, ozone_season):
            total += self._quarter_tons(facility_id, year, quarter, program_code)
        return round(total, 1)

    def _eligible_holdings(self, account_number: str, program_code: str,
                           max_vintage: int) -> List[AllowanceHolding]:
        rows = [h for h in self.config.allowance_holdings.values()
                if h.account_number == account_number and h.program_code_info == program_code
                and h.vintage_year <= max_vintage]
        rows.sort(key=lambda h: (h.vintage_year, h.start_block))
        return rows

    @staticmethod
    def _holding_key(start_block: int, holding: AllowanceHolding) -> str:
        return (f"{holding.account_number}:{holding.program_code_info}:"
                f"{holding.vintage_year}:{start_block}")

    def _remove_serial_range(self, holding: AllowanceHolding, first: int, last: int) -> None:
        """Remove serials first..last (inclusive) from a holding, splitting it if needed."""
        pieces = []
        if first > holding.start_block:
            pieces.append((holding.start_block, first - 1))
        if last < holding.end_block:
            pieces.append((last + 1, holding.end_block))
        self.config.allowance_holdings.pop(self._holding_key(holding.start_block, holding), None)
        for start, end in pieces:
            clone = holding.model_copy(update={"start_block": start, "end_block": end,
                                               "total_block": end - start + 1})
            self.config.allowance_holdings[self._holding_key(start, clone)] = clone

    def _deduct(self, account_number: str, program_code: str, max_vintage: int, amount: int):
        """First-in, first-out deduction by vintage then serial number (40 CFR 97.824(c)(2))."""
        remaining = amount
        consumed = []
        for holding in self._eligible_holdings(account_number, program_code, max_vintage):
            if remaining <= 0:
                break
            take = min(remaining, holding.total_block)
            first, last = holding.start_block, holding.start_block + take - 1
            self._remove_serial_range(holding, first, last)
            consumed.append((holding.vintage_year, first, last))
            remaining -= take
        return consumed

    def _deduct_exact_vintage(self, account_number: str, program_code: str, vintage: int,
                              amount: int):
        """Consume serials of exactly one vintage (a transfer moves a single vintage only)."""
        rows = [h for h in self.config.allowance_holdings.values()
                if h.account_number == account_number and h.program_code_info == program_code
                and h.vintage_year == vintage]
        rows.sort(key=lambda h: h.start_block)
        remaining = amount
        consumed = []
        for holding in rows:
            if remaining <= 0:
                break
            take = min(remaining, holding.total_block)
            first, last = holding.start_block, holding.start_block + take - 1
            self._remove_serial_range(holding, first, last)
            consumed.append((vintage, first, last))
            remaining -= take
        return consumed

    def _deduct_serial_range(self, account_number: str, program_code: str, max_vintage: int,
                             first: int, count: int):
        """Consume the DR's requested serial numbers specifically (40 CFR 97.824(c)(1))."""
        remaining = count
        cursor = first
        consumed = []
        for holding in self._eligible_holdings(account_number, program_code, max_vintage):
            if remaining <= 0:
                break
            low = max(cursor, holding.start_block)
            high = min(cursor + remaining - 1, holding.end_block)
            if high < low:
                continue
            self._remove_serial_range(holding, low, high)
            consumed.append((holding.vintage_year, low, high))
            remaining -= high - low + 1
            cursor = high + 1
        return consumed

    def _transfer_deadline_string(self, program_code: str, control_period_year: int) -> str:
        return _iso(_transfer_deadline(program_code, control_period_year))

    def _record_deduction_transaction(self, obligation: ComplianceObligation,
                                      consumed: List[tuple]) -> None:
        account = self.config.allowance_accounts.get(obligation.compliance_account_number)
        if account is None or not consumed:
            return
        for vintage, start, end in consumed:
            identifier = self.config.counters.get("transaction", 9884) + 1
            self.config.counters["transaction"] = identifier
            self.config.allowance_transactions[identifier] = AllowanceTransaction(
                transaction_id=identifier, program_code_info=obligation.program_code,
                transaction_type="Deduction for Compliance",
                transaction_total=end - start + 1,
                sell_account_number=account.account_number, sell_account_name=account.account_name,
                sell_account_type=account.account_type,
                buy_account_number=account.account_number, buy_account_name=account.account_name,
                buy_account_type=account.account_type,
                transaction_date=obligation.determined_date or self.config.profile.today,
                vintage_year=vintage, start_block=start, end_block=end,
                total_block=end - start + 1, status="recorded",
                rejection_reason=None, recordation_date=obligation.determined_date
                or self.config.profile.today)

    def _deadline_severity(self, days_remaining: int, status: str) -> str:
        if status in ("met", "waived"):
            return "info"
        if days_remaining < 0:
            return "overdue"
        if days_remaining <= 7:
            return "critical"
        if days_remaining <= 45:
            return "warning"
        return "info"

    def _deadline_status(self, due: date, today: date, met: bool) -> str:
        if met:
            return "met"
        return "overdue" if today > due else "open"

    def _build_deadlines(self) -> List[Deadline]:
        today = self._today()
        rows: List[Deadline] = []

        def add(deadline_id: str, category: str, facility_id, subject: str, due: date,
                basis: str, met: bool) -> None:
            status = self._deadline_status(due, today, met)
            days = (due - today).days
            rows.append(Deadline(
                deadline_id=deadline_id, category=category, facility_id=facility_id,
                subject=subject, due_date=_iso(due), days_remaining=days,
                statutory_basis=basis, severity=self._deadline_severity(days, status),
                status=status))

        # monitoring plan submittals (75.61 / 75.62)
        for unit in sorted(self.config.units.values(),
                           key=lambda u: (u.facility_id, u.unit_id)):
            plans = self._unit_plans(unit.facility_id, unit.unit_id)
            if not plans:
                continue
            current = plans[-1]
            required = _parse_date(self._required_by(unit.facility_id, unit.unit_id))
            if current.status == "draft":
                met = False
            elif current.submitted_date:
                met = _parse_date(current.submitted_date) <= required
            else:
                met = False
            add(f"DL-{unit.facility_id}-{unit.unit_id}-PLAN-{today.year}", "monitoring_plan",
                unit.facility_id,
                f"Facility {unit.facility_id} / Unit {unit.unit_id} - electronic monitoring plan submittal",
                required, "40 CFR 75.61; 75.62", met)

        # certification test windows (75.62 / 75.20)
        for application in sorted(self.config.certification_applications.values(),
                                  key=lambda a: a.application_id):
            if application.status not in ("planned", "pending"):
                continue
            if not application.planned_test_date:
                continue
            due = _parse_date(application.planned_test_date) - timedelta(days=21)
            add(f"DL-{application.application_id}-CERT", "certification", application.facility_id,
                (f"Facility {application.facility_id} / Unit {application.unit_id} - "
                 f"monitoring plan submittal before certification tests"),
                due, "40 CFR 75.62", False)

        # QA / RATA recurrence (Appendix B)
        for plan in sorted(self.config.monitoring_plans.values(), key=lambda p: p.plan_id):
            if plan.status == "superseded":
                continue
            for component in plan.components:
                if not component.next_rata_due_date:
                    continue
                due = _parse_date(component.next_rata_due_date)
                add(f"DL-{component.component_id}-RATA-{due.year}", "qa_test", plan.facility_id,
                    (f"Facility {plan.facility_id} / Unit {plan.unit_id} - "
                     f"{component.monitoring_system_type} {component.component_id} RATA"),
                    due, "40 CFR Part 75 Appendix B", False)

        # quarterly electronic data reports (75.64(a))
        for facility_id in sorted(self.config.profile.facility_ids):
            for quarter in (1, 2, 3, 4):
                due = _quarter_due(today.year, quarter)
                submission = self._latest_submission(facility_id, today.year, quarter)
                met = (submission is not None
                       and submission.status in ("submitted", "accepted", "late"))
                add(f"DL-{facility_id}-EDR-{today.year}Q{quarter}", "emissions_submission",
                    facility_id,
                    f"Facility {facility_id} - Q{quarter} {today.year} electronic data report",
                    due, "40 CFR 75.64(a)", met)

        # allowance transfer deadlines (72.2 / 73.35(a) / 97.802)
        for facility_id in sorted(self.config.profile.facility_ids):
            for program in sorted(self.config.profile.participating_programs):
                if program in INFO_PROGRAMS:
                    continue
                control_year = today.year
                due = _transfer_deadline(program, control_year)
                if due < today:
                    control_year += 1
                    due = _transfer_deadline(program, control_year)
                add(f"DL-{facility_id}-{program}-{control_year}-XFER", "allowance_transfer",
                    facility_id,
                    (f"Facility {facility_id} - {program} compliance account "
                     f"allowance transfer deadline"),
                    due, "40 CFR 72.2; 73.35(a); 97.802", False)

        # excess emissions penalties (77.6 / 97.824(d))
        for obligation in sorted(self.config.compliance_obligations.values(),
                                 key=lambda o: o.obligation_id):
            if obligation.status not in ("excess_emissions", "deficiency"):
                continue
            base = obligation.determined_date or obligation.allowance_transfer_deadline
            due = _parse_date(base) + timedelta(days=30)
            basis = ("40 CFR 77.6; 77.5" if obligation.program_code == "ARP"
                     else "40 CFR 97.824(d)")
            add(f"DL-{obligation.obligation_id}-PENALTY", "excess_emissions_penalty",
                obligation.facility_id,
                (f"Facility {obligation.facility_id} - {obligation.program_code} "
                 f"{obligation.control_period_year} excess emissions obligation"),
                due, basis, False)
        unique: Dict[str, Deadline] = {}
        for row in rows:
            unique[row.deadline_id] = row
        return [unique[key] for key in sorted(unique)]

    # ------------------------------------------------------------------------- tools (UC1)

    @tool
    def get_desk_profile(self) -> dict:
        """Read the desk identity and temporal anchor used by every other workflow.

        Returns:
            Dictionary with the DeskProfile fields (company, DR/ADR, participating
            programs, in-scope facility ids, today, API limits).
        """
        profile = self.config.profile
        if not profile.desk_id:
            return {"error": "desk_not_found"}
        return profile.model_dump()

    @tool
    def get_reference_data(self, table: str = "all") -> dict:
        """Return the lookup tables that tool parameters and derived rules reference.

        Args:
            table: Which lookup table to return; "all" returns every table.

        Returns:
            Dictionary of the requested table(s).
        """
        if table == "all":
            return {name: value for name, value in REFERENCE_TABLES.items()}
        if table in REFERENCE_TABLES:
            return {table: REFERENCE_TABLES[table]}
        return {"error": "unknown_table"}

    @tool
    def list_facilities(self, state_code: Optional[str] = None,
                        program_code: Optional[str] = None, page: int = 1,
                        per_page: int = 100) -> dict:
        """Paginated facility discovery (GET /facilities-mgmt/facilities).

        Args:
            state_code: Two-letter state filter, or null for all.
            program_code: Program code filter, or null for all.
            page: 1-based page number.
            per_page: Rows per page, capped at the CAM API limit of 500.

        Returns:
            Dictionary with items (Facility rows), page and per_page.
        """
        if page is None or per_page is None or page < 1 or per_page < 1 or per_page > 500:
            return {"error": "invalid_paging"}
        # A read must not change state: rate limits are refused, not metered into the world
        if self.config.api_usage.get(self.config.current_time[:13], 0) >= self.config.profile.api_rate_limit_per_hour:
            return {"error": "rate_limit_exceeded"}

        rows = sorted(self.config.facilities.values(), key=lambda f: f.facility_id)
        if state_code:
            rows = [f for f in rows if f.state_code == state_code]
        if program_code:
            configured = [a for a in self.config.allowance_accounts.values()
                          if a.facility_id in {f.facility_id for f in rows}
                          and program_code in a.program_code_info.split(",")]
            allowed = {a.facility_id for a in configured}
            rows = [f for f in rows if f.facility_id in allowed]
        start = (page - 1) * per_page
        return {"items": [f.model_dump() for f in rows[start:start + per_page]],
                "page": page, "per_page": per_page}

    @tool
    def get_facility(self, facility_id: int) -> dict:
        """Full facility attributes for a discovered facility_id.

        Args:
            facility_id: ORISPL/EPA facility ID.

        Returns:
            Dictionary of the Facility fields plus unit_count.
        """
        facility = self._facility(facility_id)
        if facility is None:
            return {"error": "facility_not_found"}
        payload = facility.model_dump()
        payload["unit_count"] = len(self._facility_units(facility.facility_id))
        return payload

    @tool
    def list_units(self, facility_id: int, lme_only: bool = False) -> dict:
        """List the units, stacks and common pipe headers at a facility.

        Args:
            facility_id: Parent facility.
            lme_only: Return only units electing the 40 CFR 75.19 LME methodology.

        Returns:
            Dictionary with items (Unit rows).
        """
        if self._facility(facility_id) is None:
            return {"error": "facility_not_found"}
        rows = self._facility_units(facility_id)
        if lme_only:
            rows = [u for u in rows if u.lme_flag]
        return {"items": [u.model_dump() for u in rows]}

    @tool
    def get_unit(self, facility_id: int, unit_id: str) -> dict:
        """Unit attributes plus derived QA-operating-quarter count and RATA due date.

        Args:
            facility_id: Parent facility.
            unit_id: Unit identifier.

        Returns:
            Dictionary of the Unit fields with derived operating hours and RATA info.
        """
        unit = self._unit(facility_id, unit_id)
        if unit is None:
            return {"error": "unit_not_found"}
        today = self._today()
        quarter = (today.month - 1) // 3 + 1
        payload = unit.model_dump()
        # A read must not change state: derived hours are returned, not stored
        payload["operating_hours_this_quarter"] = self._operating_hours(facility_id, unit_id,
                                                                        today.year, quarter)
        payload["qa_operating_quarters"] = self._qa_operating_quarters(facility_id, unit_id)
        plan = self._in_force_plan(facility_id, unit_id)
        payload["next_rata_due_date"] = None
        if plan is not None:
            dues = [c.next_rata_due_date for c in plan.components if c.next_rata_due_date]
            if dues:
                payload["next_rata_due_date"] = sorted(dues)[0]
        return payload

    @tool
    def get_monitoring_plan(self, facility_id: int, unit_id: str) -> dict:
        """Return the monitoring plan in force for a unit, with components and status.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.

        Returns:
            Dictionary of the current MonitoringPlan fields.
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        plan = self._current_plan(facility_id, unit_id)
        if plan is None:
            return {"error": "plan_not_found"}
        return {**plan.model_dump(), "required_by_date": self._required_by(facility_id, unit_id)}

    @tool
    def update_monitoring_plan(self, facility_id: int, unit_id: str, update_reason: str,
                               monitoring_methodologies: Optional[List[str]] = None,
                               components: Optional[List[dict]] = None) -> dict:
        """Edit the draft monitoring plan version (methodologies, components, spans).

        An approved version is never edited in place: the edit creates a new draft and
        marks the prior version superseded. A submittal pending EPA action cannot be
        edited (plan_approved).

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            update_reason: 40 CFR 75.53(b) trigger reason.
            monitoring_methodologies: Replacement methodology code list, or null to keep.
            components: Replacement component list, or null to keep.

        Returns:
            Dictionary of the resulting draft MonitoringPlan.
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        if update_reason not in UPDATE_REASONS:
            return {"error": "invalid_update_reason"}
        if monitoring_methodologies is not None:
            if not isinstance(monitoring_methodologies, list) or not monitoring_methodologies:
                return {"error": "unknown_methodology"}
            for methodology in monitoring_methodologies:
                if methodology not in METHODOLOGY_CODES:
                    return {"error": "unknown_methodology"}
        prepared = None
        if components is not None:
            if not isinstance(components, list) or not components:
                return {"error": "invalid_component"}
            prepared = []
            for raw in components:
                if not isinstance(raw, dict):
                    return {"error": "invalid_component"}
                component_id = raw.get("component_id")
                system_type = raw.get("monitoring_system_type")
                system_identifier = raw.get("system_identifier")
                span_value = raw.get("span_value")
                location = raw.get("location")
                status = raw.get("certification_status", "not_certified")
                if not isinstance(component_id, str) or not component_id.strip():
                    return {"error": "invalid_component"}
                if system_type not in MONITORING_SYSTEM_TYPES:
                    return {"error": "invalid_component"}
                if not isinstance(system_identifier, str) or not system_identifier.strip():
                    return {"error": "invalid_component"}
                if isinstance(span_value, bool) or not isinstance(span_value, (int, float)) \
                        or float(span_value) <= 0:
                    return {"error": "invalid_component"}
                if not isinstance(location, str) or not location.strip():
                    return {"error": "invalid_component"}
                if status not in COMPONENT_STATUSES:
                    return {"error": "invalid_component"}
                prepared.append({
                    "component_id": component_id, "monitoring_system_type": system_type,
                    "system_identifier": system_identifier,
                    "serial_number": raw.get("serial_number"),
                    "span_value": float(span_value), "location": location,
                    "certification_status": status,
                    "last_certification_date": raw.get("last_certification_date"),
                    "next_rata_due_date": raw.get("next_rata_due_date")})

        current = self._current_plan(facility_id, unit_id)
        if current is None:
            return {"error": "plan_not_found"}
        if current.status == "submitted":
            return {"error": "plan_approved"}

        if current.status == "approved":
            version = max(p.version for p in self._unit_plans(facility_id, unit_id)) + 1
            new_plan_id = f"MP-{facility_id}-{unit_id}-v{version}"
            current.status = "superseded"
            plan = MonitoringPlan(
                plan_id=new_plan_id, facility_id=facility_id, unit_id=unit_id, version=version,
                status="draft", monitoring_methodologies=list(current.monitoring_methodologies),
                submitted_date=None, approved_date=None,
                required_by_date=self._required_by(facility_id, unit_id),
                update_reason=update_reason,
                components=[c.model_copy(update={"plan_id": new_plan_id})
                            for c in current.components])
            self.config.monitoring_plans[new_plan_id] = plan
        else:
            plan = current
            plan.update_reason = update_reason
            plan.required_by_date = self._required_by(facility_id, unit_id)

        if monitoring_methodologies is not None:
            plan.monitoring_methodologies = list(monitoring_methodologies)
        if prepared is not None:
            plan.components = [MonitorComponent(plan_id=plan.plan_id, **item)
                               for item in prepared]
        return plan.model_dump()

    @tool
    def submit_monitoring_plan(self, facility_id: int, unit_id: str) -> dict:
        """Submit the electronic monitoring plan so the draft version becomes the version in force.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.

        Returns:
            Dictionary of the submitted MonitoringPlan (with late_submission flag).
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        current = self._current_plan(facility_id, unit_id)
        if current is None or current.status != "draft":
            return {"error": "no_draft_plan"}
        if not current.components:
            return {"error": "missing_components"}
        today = self.config.profile.today
        current.required_by_date = self._required_by(facility_id, unit_id)
        current.status = "submitted"
        current.submitted_date = today
        current.approved_date = None
        payload = current.model_dump()
        payload["late_submission"] = current.required_by_date is not None and today > current.required_by_date
        return payload

    @tool
    def record_monitoring_plan_approval(self, facility_id: int, unit_id: str,
                                        approved_date: str) -> dict:
        """Record EPA's approval of the unit's monitoring plan version in force.

        The submitted version in force becomes approved with the supplied approval date,
        which is what the 40 CFR 75.20 certification/recertification path requires. It is
        then editable only through the update_monitoring_plan supersede path.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            approved_date: EPA approval date (ISO, e.g. 2026-09-01).

        Returns:
            Dictionary of the approved MonitoringPlan (same shape as get_monitoring_plan).
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        plan = self._current_plan(facility_id, unit_id)
        if plan is None:
            return {"error": "plan_not_found"}
        if plan.status != "submitted":
            return {"error": "no_submitted_plan",
                    "detail": (f"the current plan {plan.plan_id} is {plan.status}; only a "
                               "submitted plan can be approved (40 CFR 75.20)")}
        try:
            approved = _parse_date(approved_date)
        except (TypeError, ValueError):
            return {"error": "invalid_approved_date"}
        plan.status = "approved"
        plan.approved_date = approved.isoformat()
        return plan.model_dump()

    @tool
    def list_qa_tests(self, facility_id: Optional[int] = None, unit_id: Optional[str] = None,
                      test_type: Optional[str] = None,
                      reporting_period: Optional[str] = None) -> dict:
        """QA/certification test ledger read surface.

        Args:
            facility_id: Facility filter, or null.
            unit_id: Unit filter, or null.
            test_type: Test type filter, or null.
            reporting_period: YYYY-Qn reporting period filter, or null.

        Returns:
            Dictionary with items (QATest rows).
        """
        if facility_id is not None and unit_id is not None:
            if self._unit(facility_id, unit_id) is None:
                return {"error": "unit_not_found"}
        rows = list(self.config.qa_tests.values())
        if facility_id is not None:
            rows = [t for t in rows if t.facility_id == facility_id]
        if unit_id is not None:
            rows = [t for t in rows if t.unit_id == unit_id]
        if test_type is not None:
            rows = [t for t in rows if t.test_type == test_type]
        if reporting_period is not None:
            rows = [t for t in rows if t.reporting_period == reporting_period]
        rows.sort(key=lambda t: (t.begin_date, t.test_id))
        return {"items": [t.model_dump() for t in rows]}

    @tool
    def record_qa_test(self, facility_id: int, unit_id: str, component_id: str, test_type: str,
                       begin_date: str, end_date: str, result_value: float, result_status: str,
                       operating_days_covered: int = 0) -> dict:
        """Record a QA test result and recompute the tested component's RATA due date.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            component_id: Tested monitoring system.
            test_type: QA test type code.
            begin_date: Test start date (ISO).
            end_date: Test end date (ISO, >= begin_date).
            result_value: Accuracy (%) or measured deviation.
            result_status: pass | fail | aborted.
            operating_days_covered: Consecutive unit operating days covered.

        Returns:
            Dictionary of the stored QATest.
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        component = None
        for plan in reversed(self._unit_plans(facility_id, unit_id)):
            for candidate in plan.components:
                if candidate.component_id == component_id:
                    component = candidate
                    break
            if component is not None:
                break
        if component is None:
            return {"error": "component_not_found"}
        if test_type not in QA_TEST_TYPES or result_status not in ("pass", "fail", "aborted"):
            return {"error": "invalid_result"}
        try:
            begin = _parse_date(begin_date)
            end = _parse_date(end_date)
        except (TypeError, ValueError):
            return {"error": "invalid_result"}
        if end < begin:
            return {"error": "invalid_result"}
        if isinstance(result_value, bool) or not isinstance(result_value, (int, float)):
            return {"error": "invalid_result"}
        if operating_days_covered is None or operating_days_covered < 0:
            return {"error": "invalid_result"}
        if test_type == "7_day_calibration_error" and operating_days_covered < 21:
            return {"error": "insufficient_operating_days"}

        quarter = (begin.month - 1) // 3 + 1
        reporting_period = f"{begin.year}-Q{quarter}"
        identifier = self.config.counters.get("qa_test", 0) + 1
        self.config.counters["qa_test"] = identifier
        test = QATest(
            test_id=f"QA-{facility_id}-{unit_id}-{test_type}-{identifier}",
            facility_id=facility_id, unit_id=unit_id, component_id=component_id,
            test_type=test_type, begin_date=begin.isoformat(), end_date=end.isoformat(),
            operating_days_covered=int(operating_days_covered), result_value=float(result_value),
            result_status=result_status, reporting_period=reporting_period,
            submit_deadline=_iso(_quarter_due(begin.year, quarter)), submitted_date=None)
        self.config.qa_tests[test.test_id] = test

        if test_type in ("RATA", "flow_RATA"):
            if result_status == "pass":
                component.last_certification_date = end.isoformat()
                component.next_rata_due_date = _iso(end + timedelta(days=365))
                if component.certification_status in ("not_certified", "recertification_required"):
                    component.certification_status = (
                        "provisionally_certified" if component.certification_status == "not_certified"
                        else "certified")
            elif result_status == "fail":
                component.certification_status = "recertification_required"
        return test.model_dump()

    @tool
    def submit_certification_application(self, facility_id: int, unit_id: str,
                                         application_type: str, trigger_reason: str,
                                         planned_test_date: str,
                                         affected_component_ids: List[str]) -> dict:
        """Open a 40 CFR 75.20 certification/recertification application and compute its test window.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            application_type: initial_certification | recertification.
            trigger_reason: initial_operation | replacement_or_change | denial_repeat | methodology_change.
            planned_test_date: Date of the first certification test (ISO).
            affected_component_ids: Monitoring systems to be tested (>=1).

        Returns:
            Dictionary of the created CertificationApplication.
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        plan = self._current_plan(facility_id, unit_id)
        if plan is None or plan.status != "approved":
            return {"error": "plan_not_approved"}
        rata = [t for t in self.config.qa_tests.values()
                if t.facility_id == facility_id and t.unit_id == unit_id
                and t.test_type in ("RATA", "flow_RATA") and t.result_status == "pass"]
        if not rata:
            return {"error": "missing_rata"}
        if application_type not in APPLICATION_TYPES:
            return {"error": "invalid_application_type"}
        if trigger_reason not in TRIGGER_REASONS:
            return {"error": "invalid_trigger_reason"}
        if not isinstance(affected_component_ids, list) or not affected_component_ids:
            return {"error": "invalid_component"}
        known = {c.component_id for p in self._unit_plans(facility_id, unit_id)
                 for c in p.components}
        for component_id in affected_component_ids:
            if component_id not in known:
                return {"error": "invalid_component"}
        try:
            planned = _parse_date(planned_test_date)
        except (TypeError, ValueError):
            return {"error": "window_invalid"}
        today = self._today()
        window_start = planned - timedelta(days=21)
        window_end = planned + timedelta(days=20)
        if window_end < today:
            return {"error": "window_invalid"}
        identifier = self.config.counters.get("certification_application", 0) + 1
        self.config.counters["certification_application"] = identifier
        base = f"CERT-{facility_id}-{unit_id}-{today.year}"
        application_id = base if base not in self.config.certification_applications else f"{base}-{identifier}"
        application = CertificationApplication(
            application_id=application_id, unit_id=unit_id, facility_id=facility_id,
            application_type=application_type, trigger_reason=trigger_reason,
            planned_test_date=planned.isoformat(), test_window_start=window_start.isoformat(),
            test_window_end=window_end.isoformat(), status="planned",
            submitted_date=self.config.profile.today, sp_epa_determination_date=None,
            provisional_certification_date=None,
            affected_component_ids=list(affected_component_ids),
            missed_window_flag=planned < today or planned > window_end)
        self.config.certification_applications[application_id] = application
        payload = application.model_dump()
        payload["provisional_certification_eligible"] = True
        return payload

    @tool
    def get_certification_status(self, application_id: str) -> dict:
        """Read an application's state and whether the unit's data must be substituted.

        Args:
            application_id: Application identifier.

        Returns:
            Dictionary of the CertificationApplication with reporting eligibility flags.
        """
        application = self.config.certification_applications.get(application_id)
        if application is None:
            return {"error": "application_not_found"}
        payload = application.model_dump()
        valid = application.status in ("provisionally_certified", "approved")
        payload["data_may_be_reported_as_valid"] = valid
        payload["must_use_substitute_data"] = not valid
        return payload

    # ------------------------------------------------------------------------- tools (UC2)

    @tool
    def record_hourly_emissions(self, facility_id: int, unit_id: str,
                                records: List[dict]) -> dict:
        """Import monitored hourly data (bulk upsert) for a unit.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            records: HourlyEmissionRecord dictionaries (date, hour, operating_time_minutes,
                heat_input_mmbtu, so2_mass_lb, nox_rate_lb_per_mmbtu, methodology,
                monitoring_plan_version, ...).

        Returns:
            Dictionary with accepted count and per-hour rejection reasons.
        """
        unit = self._unit(facility_id, unit_id)
        if unit is None:
            return {"error": "unit_not_found"}
        if not isinstance(records, list) or not records:
            return {"error": "invalid_record"}
        in_force = self._in_force_plan(facility_id, unit_id)
        prepared = []
        for raw in records:
            if not isinstance(raw, dict):
                return {"error": "invalid_record"}
            try:
                record_date = _parse_date(raw.get("date"))
                hour = int(raw.get("hour"))
            except (TypeError, ValueError):
                return {"error": "invalid_record"}
            if hour < 0 or hour > 23:
                return {"error": "hour_out_of_range"}
            minutes = raw.get("operating_time_minutes", 0)
            if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) \
                    or minutes < 0 or minutes > 60:
                return {"error": "invalid_record"}
            methodology = raw.get("methodology", "monitored")
            if methodology not in ("monitored", "substitute", "appendix_D", "appendix_E", "lme"):
                return {"error": "invalid_record"}
            version = raw.get("monitoring_plan_version")
            if isinstance(version, bool) or not isinstance(version, int):
                return {"error": "invalid_record"}
            for field in ("heat_input_mmbtu", "co2_mass_short_tons", "so2_mass_lb",
                          "nox_rate_lb_per_mmbtu", "nox_mass_lb", "gross_load_mw"):
                value = raw.get(field)
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                    return {"error": "invalid_record"}
            fuel = raw.get("primary_fuel_type", unit.primary_fuel_type)
            if fuel not in FUEL_TYPES:
                return {"error": "invalid_record"}
            prepared.append({
                "date": record_date, "hour": hour, "minutes": int(minutes),
                "methodology": methodology, "version": version,
                "substitute_reason": raw.get("substitute_data_reason_code"),
                "gross_load_mw": raw.get("gross_load_mw"),
                "heat_input_mmbtu": float(raw.get("heat_input_mmbtu", 0.0) or 0.0),
                "co2_mass_short_tons": float(raw.get("co2_mass_short_tons", 0.0) or 0.0),
                "so2_mass_lb": float(raw.get("so2_mass_lb", 0.0) or 0.0),
                "nox_rate_lb_per_mmbtu": raw.get("nox_rate_lb_per_mmbtu"),
                "nox_mass_lb": raw.get("nox_mass_lb"),
                "primary_fuel_type": fuel})

        if in_force is None:
            return {"error": "plan_version_mismatch",
                    "detail": "no submitted or approved monitoring plan version governs this unit"}
        uncertified = self._certified(facility_id, unit_id)
        accepted = 0
        rejected = []
        version_mismatch = 0
        for item in prepared:
            stamp = f"{item['date'].isoformat()}-{item['hour']:02d}"
            if item["version"] != in_force.version:
                version_mismatch += 1
                rejected.append({"hour": stamp,
                                 "reason": (f"monitoring_plan_version {item['version']} is not "
                                            f"the version in force ({in_force.version})")})
                continue
            if item["methodology"] == "monitored" and uncertified:
                rejected.append({"hour": stamp,
                                 "reason": (f"monitoring system {uncertified} is not certified; "
                                            "hourly data must be reported with methodology substitute")})
                continue
            if item["methodology"] == "substitute" and not item["substitute_reason"]:
                rejected.append({"hour": stamp,
                                 "reason": "substitute data reason code is required for substitute data"})
                continue
            record_id = f"{facility_id}-{unit_id}-{item['date'].strftime('%Y%m%d')}-{item['hour']:02d}"
            self.config.hourly_emissions[record_id] = HourlyEmissionRecord(
                record_id=record_id, facility_id=facility_id, unit_id=unit_id,
                date=item["date"].isoformat(), hour=item["hour"],
                operating_time_minutes=item["minutes"], gross_load_mw=item["gross_load_mw"],
                heat_input_mmbtu=item["heat_input_mmbtu"],
                co2_mass_short_tons=item["co2_mass_short_tons"], so2_mass_lb=item["so2_mass_lb"],
                nox_rate_lb_per_mmbtu=item["nox_rate_lb_per_mmbtu"],
                nox_mass_lb=item["nox_mass_lb"], methodology=item["methodology"],
                substitute_data_reason_code=item["substitute_reason"],
                monitoring_plan_version=item["version"],
                primary_fuel_type=item["primary_fuel_type"])
            accepted += 1
        if accepted == 0 and version_mismatch == len(prepared):
            return {"error": "plan_version_mismatch",
                    "detail": (f"monitoring_plan_version {prepared[0]['version']} is not the "
                               f"version in force ({in_force.version})")}
        return {"accepted": accepted, "rejected": rejected}

    @tool
    def list_hourly_emissions(self, facility_id: int, unit_id: str, from_date: str,
                              to_date: str, page: int = 1, per_page: int = 500) -> dict:
        """Read raw reported hourly data (ECMPS semantics, no apportionment).

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.
            from_date: Start date (inclusive, ISO).
            to_date: End date (inclusive, ISO).
            page: 1-based page number.
            per_page: Rows per page, capped at 500.

        Returns:
            Dictionary with items (HourlyEmissionRecord rows).
        """
        if self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        if page is None or per_page is None or page < 1 or per_page < 1 or per_page > 500:
            return {"error": "invalid_paging"}
        try:
            start, end = _parse_date(from_date), _parse_date(to_date)
        except (TypeError, ValueError):
            return {"error": "invalid_range"}
        if end < start:
            return {"error": "invalid_range"}
        if (end - start).days > 366:
            return {"error": "range_too_large"}
        rows = [r for r in self.config.hourly_emissions.values()
                if r.facility_id == facility_id and r.unit_id == unit_id
                and start <= _parse_date(r.date) <= end]
        rows.sort(key=lambda r: (r.date, r.hour))
        offset = (page - 1) * per_page
        return {"items": [r.model_dump() for r in rows[offset:offset + per_page]]}

    @tool
    def get_emissions_summary(self, facility_id: int, unit_id: Optional[str] = None,
                              period_type: str = "quarter", year: int = None,
                              quarter: Optional[int] = None) -> dict:
        """Return apportioned aggregates (CAMPD semantics) for a period.

        Args:
            facility_id: Facility key.
            unit_id: Unit key, or null for a facility roll-up.
            period_type: quarter | annual | ozone_season.
            year: Reporting year.
            quarter: Quarter 1-4, required when period_type is quarter.

        Returns:
            Dictionary of the EmissionsSummary.
        """
        if self._facility(facility_id) is None:
            return {"error": "facility_not_found"}
        if year is None or not isinstance(year, int):
            return {"error": "invalid_period"}
        if period_type == "quarter":
            if quarter not in (1, 2, 3, 4):
                return {"error": "invalid_period"}
            start, end = _quarter_start(year, quarter), _quarter_end(year, quarter)
            ozone = False
        elif period_type == "annual":
            start, end, quarter = date(year, 1, 1), date(year, 12, 31), None
            ozone = False
        elif period_type == "ozone_season":
            start, end, quarter = date(year, 5, 1), date(year, 9, 30), None
            ozone = True
        else:
            return {"error": "invalid_period"}
        if unit_id is not None and self._unit(facility_id, unit_id) is None:
            return {"error": "unit_not_found"}
        rows = [r for r in self.config.hourly_emissions.values()
                if r.facility_id == facility_id and start <= _parse_date(r.date) <= end]
        if unit_id is not None:
            rows = [r for r in rows if r.unit_id == unit_id]
        if not rows:
            return {"error": "no_data"}
        totals = self._aggregate(sorted(rows, key=lambda r: (r.date, r.hour, r.unit_id)))
        summary = EmissionsSummary(
            facility_id=facility_id, unit_id=unit_id, period_type=period_type, year=year,
            quarter=quarter, ozone_season=ozone, so2_mass_tons=totals.so2_mass_tons,
            nox_rate_lb_per_mmbtu=totals.nox_rate_lb_per_mmbtu,
            nox_mass_tons=totals.nox_mass_tons, co2_mass_tons=totals.co2_mass_tons,
            heat_input_mmbtu=totals.heat_input_mmbtu, operating_hours=totals.operating_hours,
            apportioned=True)
        return summary.model_dump()

    @tool
    def submit_quarterly_emissions_report(self, facility_id: int, year: int, quarter: int,
                                          certified_by: str,
                                          certification_statement: str) -> dict:
        """Assemble the quarterly EDR, run the four 40 CFR 75.64 gates, and submit it.

        Gates: complete hourly coverage for the quarter, any 75.53(b) plan update submitted
        prior to or concurrent with the report (a)(4), daily calibration error data included
        (a)(5), and a DR certification supplied (c).

        Args:
            facility_id: Reporting facility.
            year: Reporting year.
            quarter: Reporting quarter 1-4.
            certified_by: Designated representative name.
            certification_statement: Certification statement for the report.

        Returns:
            Dictionary of the resulting EmissionsSubmission.
        """
        if self._facility(facility_id) is None:
            return {"error": "facility_not_found"}
        if quarter not in (1, 2, 3, 4):
            return {"error": "invalid_period"}
        if not certified_by or not str(certified_by).strip() \
                or not certification_statement or not str(certification_statement).strip():
            return {"error": "certification_required"}
        existing = [s for s in self.config.emissions_submissions.values()
                    if s.facility_id == facility_id and s.year == year and s.quarter == quarter]
        for submission in existing:
            if submission.status in ("submitted", "accepted", "late"):
                return {"error": "already_accepted",
                        "detail": f"{submission.submission_id} is already {submission.status}"}
        start, end = _quarter_start(year, quarter), _quarter_end(year, quarter)
        records = [r for r in self.config.hourly_emissions.values()
                   if r.facility_id == facility_id and start <= _parse_date(r.date) <= end]
        if not records:
            return {"error": "missing_hours",
                    "detail": f"no hourly records reported for {year}-Q{quarter}"}
        quarter_hours = set()
        cursor = start
        while cursor <= end:
            for hour in range(24):
                quarter_hours.add((cursor.isoformat(), hour))
            cursor = cursor + timedelta(days=1)
        for unit_id in sorted({r.unit_id for r in records}):
            reported = {(r.date, r.hour) for r in records if r.unit_id == unit_id}
            missing = quarter_hours - reported
            if missing:
                first_missing = sorted(missing)[0]
                return {"error": "missing_hours",
                        "detail": (f"Facility {facility_id} / Unit {unit_id}: {len(missing)} "
                                   f"hour(s) of the {year}-Q{quarter} calendar quarter are "
                                   f"missing (first {first_missing[0]} hour "
                                   f"{first_missing[1]:02d}); 40 CFR 75.64(a) requires "
                                   "hour-by-hour data for every hour of the quarter, and the "
                                   "unit operated during the quarter")}
        for record in records:
            plan = self._plan_for_version(facility_id, record.unit_id, record.monitoring_plan_version)
            if plan is None or plan.status == "draft":
                return {"error": "plan_update_required",
                        "detail": (f"hourly record {record.record_id} references monitoring plan "
                                   f"version {record.monitoring_plan_version}, which is not "
                                   "submitted or approved")}
        for unit_id in sorted({r.unit_id for r in records}):
            current = self._current_plan(facility_id, unit_id)
            if current is not None and current.status == "draft":
                return {"error": "plan_update_required",
                        "detail": (f"Unit {unit_id} has an unsubmitted monitoring plan update "
                                   f"({current.plan_id}); submit it prior to or concurrent with "
                                   "the quarterly report (40 CFR 75.64(a)(4))")}
        period = f"{year}-Q{quarter}"
        has_daily = any(t.test_type in ("daily_calibration_error", "daily_interference_check")
                        and t.reporting_period == period
                        for t in self.config.qa_tests.values())
        if not has_daily:
            return {"error": "missing_hours",
                    "detail": (f"daily calibration error data for {period} are not in the record "
                               "set (40 CFR 75.64(a)(5))")}

        version = max([s.report_version for s in existing], default=0) + 1
        submission_id = f"EDR-{facility_id}-{year}-Q{quarter}-v{version}"
        due = _quarter_due(year, quarter)
        today = self._today()
        update_included = False
        for unit in self._facility_units(facility_id):
            for plan in self._unit_plans(facility_id, unit.unit_id):
                if not plan.submitted_date:
                    continue
                submitted = _parse_date(plan.submitted_date)
                if start <= submitted <= today:
                    update_included = True
        submission = EmissionsSubmission(
            submission_id=submission_id, facility_id=facility_id, year=year, quarter=quarter,
            report_version=version, edr_format_version="ECMPS 2.0 JSON", due_date=_iso(due),
            submitted_date=self.config.profile.today, certified_by=certified_by,
            certification_statement=certification_statement,
            status="late" if today > due else "accepted",
            totals=self._aggregate(sorted(records, key=lambda r: (r.date, r.hour, r.unit_id))),
            validation_errors=[], monitoring_plan_update_included=update_included)
        self.config.emissions_submissions[submission_id] = submission
        return submission.model_dump()

    @tool
    def get_emissions_submission(self, facility_id: int, year: int, quarter: int,
                                 report_version: Optional[int] = None) -> dict:
        """Read a quarter's submission with totals and validation errors.

        Args:
            facility_id: Reporting facility.
            year: Reporting year.
            quarter: Reporting quarter 1-4.
            report_version: Specific report version, or null for the latest.

        Returns:
            Dictionary of the EmissionsSubmission.
        """
        rows = [s for s in self.config.emissions_submissions.values()
                if s.facility_id == facility_id and s.year == year and s.quarter == quarter]
        if not rows:
            return {"error": "submission_not_found"}
        if report_version is not None:
            rows = [s for s in rows if s.report_version == report_version]
            if not rows:
                return {"error": "submission_not_found"}
            return rows[0].model_dump()
        rows.sort(key=lambda s: s.report_version)
        return rows[-1].model_dump()

    # ------------------------------------------------------------------------- tools (UC3)

    @tool
    def list_allowance_accounts(self, facility_id: Optional[int] = None,
                                account_type: Optional[str] = None,
                                program_code: Optional[str] = None) -> dict:
        """Account discovery (account-mgmt).

        Args:
            facility_id: Facility filter, or null.
            account_type: Account type filter, or null.
            program_code: Program code filter, or null.

        Returns:
            Dictionary with items (AllowanceAccount rows).
        """
        if facility_id is not None and self._facility(facility_id) is None:
            return {"error": "facility_not_found"}
        rows = sorted(self.config.allowance_accounts.values(), key=lambda a: a.account_number)
        if facility_id is not None:
            rows = [a for a in rows if a.facility_id == facility_id]
        if account_type is not None:
            rows = [a for a in rows if a.account_type == account_type]
        if program_code is not None:
            rows = [a for a in rows if program_code in a.program_code_info.split(",")]
        return {"items": [a.model_dump() for a in rows]}

    @tool
    def get_allowance_account(self, account_number: str) -> dict:
        """Account detail plus its holdings roll-up by program and vintage.

        Args:
            account_number: CAMD account number.

        Returns:
            Dictionary with account and holdings_by_program.
        """
        account = self.config.allowance_accounts.get(account_number)
        if account is None:
            return {"error": "account_not_found"}
        grouped: Dict[tuple, int] = {}
        for holding in self.config.allowance_holdings.values():
            if holding.account_number != account_number:
                continue
            key = (holding.program_code_info, holding.vintage_year)
            grouped[key] = grouped.get(key, 0) + holding.total_block
        rollup = [{"program_code": program, "vintage_year": vintage, "total_allowances": total}
                  for (program, vintage), total in sorted(grouped.items())]
        return {"account": account.model_dump(), "holdings_by_program": rollup}

    @tool
    def get_allowance_holdings(self, account_number: str,
                               program_code: Optional[str] = None,
                               vintage_year: Optional[int] = None) -> dict:
        """Serial-block holdings for an account, the input to any compliance position.

        Args:
            account_number: CAMD account number.
            program_code: Program code filter, or null.
            vintage_year: Vintage year filter, or null.

        Returns:
            Dictionary with items (AllowanceHolding rows) and total_allowances.
        """
        if account_number not in self.config.allowance_accounts:
            return {"error": "account_not_found"}
        rows = [h for h in self.config.allowance_holdings.values()
                if h.account_number == account_number]
        if program_code is not None:
            rows = [h for h in rows if h.program_code_info == program_code]
        if vintage_year is not None:
            rows = [h for h in rows if h.vintage_year == vintage_year]
        rows.sort(key=lambda h: (h.program_code_info, h.vintage_year, h.start_block))
        return {"items": [h.model_dump() for h in rows],
                "total_allowances": sum(h.total_block for h in rows)}

    @tool
    def submit_allowance_transfer(self, sell_account_number: str, buy_account_number: str,
                                  program_code: str, vintage_year: int, total_allowances: int,
                                  transaction_date: str) -> dict:
        """Submit a private allowance transfer between two CAMD accounts.

        Args:
            sell_account_number: Seller account.
            buy_account_number: Buyer account (must be the facility's compliance account).
            program_code: Program the transferred allowances belong to.
            vintage_year: Vintage year of the allowances.
            total_allowances: Number of allowances to move (>0).
            transaction_date: Date of the transfer (ISO).

        Returns:
            Dictionary of the resulting AllowanceTransaction (recorded or rejected).
        """
        seller = self.config.allowance_accounts.get(sell_account_number)
        buyer = self.config.allowance_accounts.get(buy_account_number)
        if seller is None or buyer is None:
            return {"error": "account_not_found"}
        if program_code not in self.config.profile.participating_programs:
            return {"error": "program_not_available",
                    "detail": f"{program_code} is not in the desk's participating programs"}
        if not buyer.is_compliance_account or buyer.account_type != "Compliance Account":
            return {"error": "account_mismatch",
                    "detail": (f"{buy_account_number} is not a compliance account; a transfer into "
                               "a non-compliance account does not reduce a facility's obligation")}
        if isinstance(total_allowances, bool) or not isinstance(total_allowances, int) \
                or total_allowances <= 0:
            return {"error": "insufficient_holdings",
                    "detail": "transaction_total must be a positive number of allowances"}
        if isinstance(vintage_year, bool) or not isinstance(vintage_year, int) \
                or vintage_year < 1990:
            return {"error": "invalid_vintage_year"}
        try:
            trade_date = _parse_date(transaction_date)
        except (TypeError, ValueError):
            return {"error": "invalid_transaction_date"}

        deadline = _transfer_deadline(program_code, vintage_year)
        today = self._today()
        held = sum(h.total_block for h in self.config.allowance_holdings.values()
                   if h.account_number == sell_account_number
                   and h.program_code_info == program_code and h.vintage_year == vintage_year)

        reason = None
        if today > deadline or trade_date > deadline:
            reason = (f"after_transfer_deadline: transfer submitted after the allowance transfer "
                      f"deadline for the {vintage_year} control period ({deadline.isoformat()}) "
                      "and therefore cannot be deducted for compliance (40 CFR 72.2, 73.35(a), 97.802)")
        elif held < total_allowances:
            reason = (f"insufficient_holdings: seller {sell_account_number} holds {held} "
                      f"{program_code} allowances of vintage {vintage_year}, fewer than the "
                      f"{total_allowances} requested (40 CFR 97.823)")

        if reason is not None:
            # A rejected transfer is a completed negative outcome: the transfer ledger and the
            # transaction-ID counter are left untouched, no ID is allocated, and the rejected
            # record carries no serial block.
            return AllowanceTransaction(
                transaction_id=0, program_code_info=program_code,
                transaction_type="Private Transfer", transaction_total=total_allowances,
                sell_account_number=seller.account_number, sell_account_name=seller.account_name,
                sell_account_type=seller.account_type, buy_account_number=buyer.account_number,
                buy_account_name=buyer.account_name, buy_account_type=buyer.account_type,
                transaction_date=trade_date.isoformat(), vintage_year=vintage_year,
                start_block=None, end_block=None, total_block=None, status="rejected",
                rejection_reason=reason, recordation_date=None).model_dump()

        identifier = self.config.counters.get("transaction", 9884) + 1
        self.config.counters["transaction"] = identifier
        existing_max = max([h.end_block for h in self.config.allowance_holdings.values()
                            if h.program_code_info == program_code
                            and h.vintage_year == vintage_year], default=0)
        start_block = existing_max + 1
        end_block = start_block + total_allowances - 1
        self._deduct_exact_vintage(sell_account_number, program_code, vintage_year,
                                   total_allowances)
        new_key = f"{buyer.account_number}:{program_code}:{vintage_year}:{start_block}"
        self.config.allowance_holdings[new_key] = AllowanceHolding(
            account_number=buyer.account_number, account_name=buyer.account_name,
            facility_id=buyer.facility_id, program_code_info=program_code,
            vintage_year=vintage_year, start_block=start_block, end_block=end_block,
            total_block=total_allowances, state_code=buyer.state_code,
            epa_region=buyer.epa_region, owner_operator=buyer.owner_operator,
            account_type=buyer.account_type)
        transaction = AllowanceTransaction(
            transaction_id=identifier, program_code_info=program_code,
            transaction_type="Private Transfer", transaction_total=total_allowances,
            sell_account_number=seller.account_number, sell_account_name=seller.account_name,
            sell_account_type=seller.account_type, buy_account_number=buyer.account_number,
            buy_account_name=buyer.account_name, buy_account_type=buyer.account_type,
            transaction_date=trade_date.isoformat(), vintage_year=vintage_year,
            start_block=start_block, end_block=end_block, total_block=total_allowances,
            status="recorded", rejection_reason=None,
            recordation_date=_iso(_roll_forward_business_day(trade_date + timedelta(days=2))))
        self.config.allowance_transactions[identifier] = transaction
        return transaction.model_dump()

    @tool
    def get_allowance_transfer(self, transaction_id: int) -> dict:
        """Read a transfer's recordation state and any rejection reason.

        Args:
            transaction_id: Transaction identifier.

        Returns:
            Dictionary of the AllowanceTransaction.
        """
        transaction = self.config.allowance_transactions.get(transaction_id)
        if transaction is None:
            return {"error": "transaction_not_found"}
        return transaction.model_dump()

    @tool
    def list_allowance_transactions(self, account_number: Optional[str] = None,
                                    program_code: Optional[str] = None,
                                    from_date: Optional[str] = None,
                                    to_date: Optional[str] = None, page: int = 1,
                                    per_page: int = 100) -> dict:
        """The transfer ledger, including allocations, auction awards and deductions.

        Args:
            account_number: Account filter (either side), or null.
            program_code: Program code filter, or null.
            from_date: Start date (inclusive), or null.
            to_date: End date (inclusive), or null.
            page: 1-based page number.
            per_page: Rows per page, capped at 500.

        Returns:
            Dictionary with items, page and per_page.
        """
        if page is None or per_page is None or page < 1 or per_page < 1 or per_page > 500:
            return {"error": "invalid_paging"}
        try:
            lower = _parse_date(from_date) if from_date else None
            upper = _parse_date(to_date) if to_date else None
        except (TypeError, ValueError):
            return {"error": "invalid_period"}
        rows = sorted(self.config.allowance_transactions.values(),
                      key=lambda t: (t.transaction_date, t.transaction_id))
        if account_number is not None:
            rows = [t for t in rows if account_number in (t.sell_account_number, t.buy_account_number)]
        if program_code is not None:
            rows = [t for t in rows if t.program_code_info == program_code]
        if lower is not None:
            rows = [t for t in rows if _parse_date(t.transaction_date) >= lower]
        if upper is not None:
            rows = [t for t in rows if _parse_date(t.transaction_date) <= upper]
        offset = (page - 1) * per_page
        return {"items": [t.model_dump() for t in rows[offset:offset + per_page]],
                "page": page, "per_page": per_page}

    # ------------------------------------------------------------------------- tools (UC5)

    @tool
    def list_deadlines(self, category: Optional[str] = None, facility_id: Optional[int] = None,
                       from_date: Optional[str] = None, to_date: Optional[str] = None) -> dict:
        """The dated obligation inventory, every row derived against DeskProfile.today.

        Args:
            category: Deadline category filter, or null.
            facility_id: Facility filter, or null.
            from_date: Due-date lower bound (ISO), or null.
            to_date: Due-date upper bound (ISO), or null.

        Returns:
            Dictionary with items (Deadline rows).
        """
        if category is not None and category not in DEADLINE_CATEGORIES:
            return {"error": "invalid_category"}
        try:
            lower = _parse_date(from_date) if from_date else None
            upper = _parse_date(to_date) if to_date else None
        except (TypeError, ValueError):
            return {"error": "invalid_period"}
        rows = self._build_deadlines()
        if category is not None:
            rows = [d for d in rows if d.category == category]
        if facility_id is not None:
            rows = [d for d in rows if d.facility_id == facility_id]
        if lower is not None:
            rows = [d for d in rows if _parse_date(d.due_date) >= lower]
        if upper is not None:
            rows = [d for d in rows if _parse_date(d.due_date) <= upper]
        rows.sort(key=lambda d: (d.due_date, d.deadline_id))
        return {"items": [d.model_dump() for d in rows]}

    # ------------------------------------------------------------------------- tools (UC4)

    @tool
    def get_compliance_obligation(self, facility_id: int, program_code: str,
                                  control_period_year: int,
                                  ozone_season: bool = False) -> dict:
        """Compute the emissions, deductible allowances and position for a control period.

        Args:
            facility_id: Source with the compliance account.
            program_code: Program code, e.g. CSNOXOS.
            control_period_year: Control period year.
            ozone_season: True for the May 1 - September 30 ozone-season control period.

        Returns:
            Dictionary of the ComplianceObligation.
        """
        if program_code not in self.config.profile.participating_programs:
            return {"error": "program_not_participating",
                    "detail": f"{program_code} is not in the desk's participating programs"}
        account = self._compliance_account(facility_id)
        if account is None:
            return {"error": "no_compliance_account"}
        if control_period_year is None or not isinstance(control_period_year, int):
            return {"error": "invalid_period"}
        ozone = bool(ozone_season) or program_code in OZONE_SEASON_PROGRAMS
        obligation_id = f"OBL-{facility_id}-{program_code}-{control_period_year}"
        obligation = self.config.compliance_obligations.get(obligation_id)
        if obligation is not None and obligation.status != "open":
            return obligation.model_dump()
        emission_tons = self._control_period_tons(facility_id, control_period_year, ozone,
                                                  program_code)
        available = sum(h.total_block for h in self._eligible_holdings(
            account.account_number, program_code, control_period_year))
        if obligation is None:
            obligation = ComplianceObligation(
                obligation_id=obligation_id, facility_id=facility_id,
                compliance_account_number=account.account_number, program_code=program_code,
                control_period_year=control_period_year, ozone_season=ozone,
                emission_tons=emission_tons, allowances_available_for_deduction=available,
                allowances_deducted=0, excess_emissions_tons=0.0,
                excess_emissions_ratio=1.0 if self._program_is_so2(program_code) else 2.0,
                excess_penalty_usd=0.0,
                allowance_transfer_deadline=self._transfer_deadline_string(program_code,
                                                                          control_period_year),
                status="open", determined_date=None)
            self.config.compliance_obligations[obligation_id] = obligation
        else:
            obligation.emission_tons = emission_tons
            obligation.allowances_available_for_deduction = available
        return obligation.model_dump()

    @tool
    def run_compliance_deduction(self, obligation_id: str,
                                 serial_number_request: Optional[dict] = None) -> dict:
        """Record EPA's deduction for a control period and settle any excess emissions.

        Args:
            obligation_id: Obligation to settle.
            serial_number_request: DR serial-number-specific selection
                ({"start_block": int, "end_block": int}), or null for FIFO by vintage/serial.

        Returns:
            Dictionary of the settled ComplianceObligation.
        """
        obligation = self.config.compliance_obligations.get(obligation_id)
        if obligation is None:
            return {"error": "obligation_not_found"}
        if obligation.status != "open":
            return {"error": "already_determined",
                    "detail": f"{obligation_id} is already {obligation.status}"}
        today = self._today()
        deadline = _parse_date(obligation.allowance_transfer_deadline)
        if today < deadline:
            return {"error": "before_transfer_deadline",
                    "detail": (f"the {obligation.program_code} allowance transfer deadline for "
                               f"the {obligation.control_period_year} control period is "
                               f"{obligation.allowance_transfer_deadline}")}
        account_number = obligation.compliance_account_number
        program = obligation.program_code
        period = obligation.control_period_year
        available = sum(h.total_block for h in
                        self._eligible_holdings(account_number, program, period))
        needed = int(obligation.emission_tons + 0.5)

        requested: Optional[tuple] = None
        if serial_number_request is not None:
            if not isinstance(serial_number_request, dict):
                return {"error": "invalid_serial_number_request"}
            start = serial_number_request.get("start_block")
            end = serial_number_request.get("end_block")
            if isinstance(start, bool) or isinstance(end, bool) \
                    or not isinstance(start, int) or not isinstance(end, int) or end < start:
                return {"error": "invalid_serial_number_request"}
            held = set()
            for holding in self._eligible_holdings(account_number, program, period):
                held.update(range(holding.start_block, holding.end_block + 1))
            if not set(range(start, end + 1)).issubset(held):
                return {"error": "insufficient_allowances",
                        "detail": (f"serial numbers {start}-{end} are not held in "
                                   f"{account_number} for {program} within the "
                                   f"{period} control period (40 CFR 97.824(c)(1))")}
            requested = (start, end)

        if requested is not None:
            wanted = min(requested[1] - requested[0] + 1, needed)
            consumed = self._deduct_serial_range(account_number, program, period,
                                                 requested[0], wanted)
        else:
            consumed = self._deduct(account_number, program, period, min(available, needed))

        deducted = sum(end - start + 1 for _, start, end in consumed)
        obligation.allowances_available_for_deduction = available
        obligation.allowances_deducted = deducted
        obligation.determined_date = self.config.profile.today
        excess = round(max(0.0, obligation.emission_tons - deducted), 1)
        obligation.excess_emissions_tons = excess
        if self._program_is_so2(program):
            obligation.excess_emissions_ratio = 1.0
            obligation.excess_penalty_usd = (ARP_PENALTY_PER_TON * ARP_PENALTY_ADJUSTMENT_FACTOR
                                             * excess)
        else:
            obligation.excess_emissions_ratio = 2.0
            obligation.excess_penalty_usd = 0.0
        if excess <= 0:
            obligation.status = "covered"
        elif deducted == 0:
            obligation.status = "deficiency"
        else:
            obligation.status = "excess_emissions"
        self._record_deduction_transaction(obligation, consumed)
        return obligation.model_dump()

    @tool
    def check_compliance(self, facility_id: Optional[int] = None) -> dict:
        """Sweep open obligations and reporting obligations for the desk.

        Args:
            facility_id: Facility to scope the sweep to, or null for the whole desk.

        Returns:
            Dictionary with compliant (bool) and findings.
        """
        today = self._today()
        findings: List[dict] = []
        if facility_id is not None and self._facility(facility_id) is None:
            return {"error": "facility_not_found"}

        def scoped(value) -> bool:
            return facility_id is None or value == facility_id

        # late / missing / unpublishable quarterly reports
        for submission in sorted(self.config.emissions_submissions.values(),
                                 key=lambda s: (s.facility_id, s.year, s.quarter, s.report_version)):
            if not scoped(submission.facility_id):
                continue
            subject = (f"Facility {submission.facility_id} - Q{submission.quarter} "
                       f"{submission.year} electronic data report")
            due = _parse_date(submission.due_date)
            if submission.status == "late" or (
                    submission.submitted_date and _parse_date(submission.submitted_date) > due):
                days = (_parse_date(submission.submitted_date) - due).days
                findings.append({
                    "code": "EDR_REPORTED_LATE", "category": "emissions_submission",
                    "subject": subject,
                    "statutory_basis": (f"40 CFR 75.64(a) - report submitted "
                                        f"{submission.submitted_date}, {days} days after quarter "
                                        "end (limit 30 days)"),
                    "severity": "critical"})
            if submission.status == "rejected":
                findings.append({
                    "code": "EDR_REJECTED", "category": "emissions_submission",
                    "subject": subject,
                    "statutory_basis": ("40 CFR 75.64(a), (f) - report rejected by validation; "
                                        "resubmit with an incremented report_version"),
                    "severity": "critical"})
        for facility in sorted(self.config.facilities.values(), key=lambda f: f.facility_id):
            if not scoped(facility.facility_id):
                continue
            for quarter in (1, 2, 3, 4):
                due = _quarter_due(today.year, quarter)
                if due >= today:
                    continue
                start, end = _quarter_start(today.year, quarter), _quarter_end(today.year, quarter)
                operated = [r for r in self.config.hourly_emissions.values()
                            if r.facility_id == facility.facility_id
                            and start <= _parse_date(r.date) <= end]
                if not operated:
                    continue
                submission = self._latest_submission(facility.facility_id, today.year, quarter)
                if submission is not None and submission.status in ("submitted", "accepted", "late"):
                    continue
                findings.append({
                    "code": "EDR_MISSING", "category": "emissions_submission",
                    "subject": (f"Facility {facility.facility_id} - Q{quarter} {today.year} "
                                "electronic data report"),
                    "statutory_basis": (f"40 CFR 75.64(a) - due {due.isoformat()}; the unit "
                                        "operated in the quarter and no certified report exists"),
                    "severity": "critical"})

        # monitoring plans submitted late and overdue plan deadlines
        for unit in sorted(self.config.units.values(), key=lambda u: (u.facility_id, u.unit_id)):
            if not scoped(unit.facility_id):
                continue
            for plan in self._unit_plans(unit.facility_id, unit.unit_id):
                if not plan.submitted_date:
                    continue
                required = self._required_by(unit.facility_id, unit.unit_id)
                if plan.submitted_date > required and plan.status in ("submitted", "approved"):
                    findings.append({
                        "code": "PLAN_SUBMITTED_LATE", "category": "monitoring_plan",
                        "subject": (f"Facility {unit.facility_id} / Unit {unit.unit_id} - "
                                    f"monitoring plan {plan.plan_id}"),
                        "statutory_basis": (f"40 CFR 75.61 - plan submitted "
                                            f"{plan.submitted_date}, after {required}"),
                        "severity": "warning"})
        for deadline in self._build_deadlines():
            if not scoped(deadline.facility_id):
                continue
            if deadline.status == "overdue" and deadline.category in ("monitoring_plan",
                                                                      "certification"):
                findings.append({
                    "code": "DEADLINE_OVERDUE", "category": deadline.category,
                    "subject": deadline.subject,
                    "statutory_basis": (f"{deadline.statutory_basis} - due {deadline.due_date}, "
                                        f"{abs(deadline.days_remaining)} day(s) overdue"),
                    "severity": "overdue"})

        # uncertified / RATA-overdue monitoring systems
        for plan in sorted(self.config.monitoring_plans.values(), key=lambda p: p.plan_id):
            if plan.status == "superseded" or not scoped(plan.facility_id):
                continue
            for component in plan.components:
                overdue = False
                if component.next_rata_due_date and _parse_date(component.next_rata_due_date) < today:
                    overdue = True
                if component.certification_status in ("not_certified",
                                                      "recertification_required") or overdue:
                    basis = "40 CFR 75.20"
                    if overdue:
                        basis += (f" - RATA overdue since {component.next_rata_due_date} "
                                  "(Appendix B); hourly data must be substituted")
                    else:
                        basis += (f" - system is {component.certification_status}; hourly data "
                                  "must be substituted")
                    findings.append({
                        "code": "COMPONENT_NOT_CERTIFIED", "category": "qa_test",
                        "subject": (f"Facility {plan.facility_id} / Unit {plan.unit_id} - "
                                    f"{component.monitoring_system_type} {component.component_id}"),
                        "statutory_basis": basis, "severity": "warning"})

        # compliance positions
        for obligation in sorted(self.config.compliance_obligations.values(),
                                 key=lambda o: o.obligation_id):
            if not scoped(obligation.facility_id):
                continue
            recomputed = self._control_period_tons(obligation.facility_id,
                                                   obligation.control_period_year,
                                                   obligation.ozone_season,
                                                   obligation.program_code)
            if abs(recomputed - obligation.emission_tons) > 0.05:
                findings.append({
                    "code": "OBLIGATION_MISMATCH", "category": "allowance_transfer",
                    "subject": (f"Facility {obligation.facility_id} - {obligation.program_code} "
                                f"{obligation.control_period_year}"),
                    "statutory_basis": ("40 CFR 97.824(b) - recorded emission tons do not "
                                        "reconcile to the accepted quarterly reports"),
                    "severity": "critical"})
            if obligation.status == "open":
                shortfall = round(obligation.emission_tons
                                  - obligation.allowances_available_for_deduction, 1)
                if shortfall > 0:
                    findings.append({
                        "code": "OBLIGATION_UNCOVERED", "category": "allowance_transfer",
                        "subject": (f"Facility {obligation.facility_id} - "
                                    f"{obligation.program_code} {obligation.control_period_year}, "
                                    f"{shortfall} tons short"),
                        "statutory_basis": ("40 CFR 97.824(b) - compliance deductions cease when "
                                            "the compliance account is exhausted; 97.824(d) "
                                            "applies the excess-emissions deduction"),
                        "severity": "overdue"})
            elif obligation.excess_penalty_usd > 0:
                findings.append({
                    "code": "EXCESS_EMISSIONS_PENALTY", "category": "excess_emissions_penalty",
                    "subject": (f"Facility {obligation.facility_id} - "
                                f"{obligation.program_code} {obligation.control_period_year}, "
                                f"{obligation.excess_emissions_tons} tons excess"),
                    "statutory_basis": (f"40 CFR 77.6 - ${ARP_PENALTY_PER_TON:,.0f}/ton x annual "
                                        f"adjustment factor x {obligation.excess_emissions_tons} "
                                        f"tons = ${obligation.excess_penalty_usd:,.2f}"),
                    "severity": "overdue"})
        return {"compliant": not findings, "findings": findings}

    @tool
    def get_unit_audit_trail(self, facility_id: int, unit_id: str) -> dict:
        """Ordered history of plan versions, QA/certification events, submissions and deductions.

        Args:
            facility_id: Parent facility.
            unit_id: Parent unit.

        Returns:
            Dictionary with events ordered by date.
        """
        unit = self._unit(facility_id, unit_id)
        if unit is None:
            return {"error": "unit_not_found"}
        events: List[dict] = []

        def add(when: Optional[str], event_type: str, reference_id: str, detail: str) -> None:
            if not when:
                return
            events.append({"date": when, "event_type": event_type,
                           "reference_id": reference_id, "detail": detail})

        for plan in self._unit_plans(facility_id, unit_id):
            add(plan.submitted_date, "plan_submitted", plan.plan_id,
                f"electronic monitoring plan v{plan.version} submitted")
            add(plan.approved_date, "plan_approved", plan.plan_id,
                f"electronic monitoring plan v{plan.version} approved")
        for test in self.config.qa_tests.values():
            if test.facility_id == facility_id and test.unit_id == unit_id:
                add(test.end_date, "qa_test", test.test_id,
                    f"{test.test_type} {test.result_status} on {test.component_id}")
        for application in self.config.certification_applications.values():
            if application.facility_id == facility_id and application.unit_id == unit_id:
                add(application.submitted_date, "certification_application",
                    application.application_id,
                    f"{application.application_type} application ({application.status})")
                add(application.provisional_certification_date, "provisional_certification",
                    application.application_id, "provisional certification began")
                add(application.sp_epa_determination_date, "epa_determination",
                    application.application_id, "EPA determination received")
        for submission in self.config.emissions_submissions.values():
            if submission.facility_id != facility_id or not submission.submitted_date:
                continue
            if self._hours_in_quarter(facility_id, unit_id, submission.year, submission.quarter):
                add(submission.submitted_date, "emissions_submission", submission.submission_id,
                    f"Q{submission.quarter} {submission.year} EDR {submission.status}")
        for obligation in self.config.compliance_obligations.values():
            if obligation.facility_id != facility_id:
                continue
            if obligation.program_code not in unit.participating_programs:
                continue
            if obligation.determined_date:
                detail = (f"{obligation.allowances_deducted} {obligation.program_code} allowances "
                          f"deducted; {obligation.excess_emissions_tons} tons excess")
                add(obligation.determined_date, "compliance_deduction", obligation.obligation_id,
                    detail)
        events.sort(key=lambda e: (e["date"], e["event_type"], e["reference_id"]))
        return {"events": events}


TOOL_CLASS = PowerSectorEmissionsComplianceDesk

DATABASE_SCHEMA = [DeskProfile, Facility, Unit, MonitorComponent, MonitoringPlan, QATest,
                   CertificationApplication, HourlyEmissionRecord, EmissionsSummary,
                   SubmissionTotals, EmissionsSubmission, AllowanceAccount, AllowanceHolding,
                   AllowanceTransaction, ComplianceObligation, Deadline, DeskState]
