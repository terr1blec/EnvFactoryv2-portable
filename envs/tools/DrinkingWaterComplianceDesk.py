"""DrinkingWaterComplianceDesk — Safe Drinking Water Act compliance system of record.

Owns the state-approved sampling-site roster, planned and collected samples, contract
laboratory results, rule computations, exceedances and their dated obligations, RTCR
coliform assessments and sanitary defects, the SDWIS-shaped violation register, Tier
1/2/3 public notices plus lead public education, the LCRR service-line inventory with
its customer-notification ledger, the annual Consumer Confidence Report and periodic
state reports — all dated from a single desk clock.
"""

from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------
RuleCode = Literal["RTCR", "LCR", "DBPR", "SWTR", "NITRATE"]
ReportRuleCode = Literal["RTCR", "LCR", "DBPR", "SWTR", "NITRATE", "OTH"]
MonitoringPurpose = Literal[
    "total_coliform", "e_coli", "chlorine_residual", "tthm", "haa5",
    "lead", "copper", "nitrate", "turbidity",
]
SiteTypeCode = Literal[
    "distribution", "entry_point", "source_water", "treated_water_tap",
    "residential_tap", "school_or_childcare", "storage_tank", "commercial",
]
ContaminantCode = Literal[
    "TC", "EC", "PB", "CU", "TTHM", "HAA5", "CL2F", "NO3", "NO2", "AS", "F",
    "TURB", "RA226_228", "GA", "U", "ATZ", "TCE", "PCE", "2,4-D", "GLY",
]
UnitCode = Literal["mg/L", "MPN/100mL", "CFU/100mL", "NTU", "pCi/L", "%"]
SampleTypeCode = Literal[
    "routine", "repeat", "confirmation", "follow_up", "split", "duplicate",
    "source_water", "quality_control", "special",
]
SamplePurpose = Literal[
    "routine_monitoring", "repeat_after_positive", "confirmation", "al_followup",
    "wqp_monitoring", "assessment_followup", "ccr_data",
]
SampleStatus = Literal[
    "planned", "collected", "in_transit", "received_by_lab", "resulted",
    "invalidated", "cancelled",
]
ResultStatus = Literal["preliminary", "final", "amended"]
DeterminationType = Literal[
    "ninety_percentile", "locational_running_annual_average",
    "coliform_monthly_percent_positive", "e_coli_mcl",
    "disinfectant_running_annual_average", "minimum_residual_percent_below",
    "monitoring_completeness", "single_sample_maximum",
]
ThresholdType = Literal["MCL", "AL", "MRDL", "TT", "none"]
ViolationTypeCode = Literal["MCL", "MRDL", "TT", "MON", "RPT", "PN", "OTH", "CCR"]
ViolationCategory = Literal["health_based", "monitoring_reporting", "other"]
ViolationStatus = Literal[
    "open", "pn_pending", "corrective_action_pending", "returned_to_compliance", "closed",
]
ExceedanceType = Literal["action_level", "mcl", "mrdl", "treatment_technique", "monitoring", "reporting"]
ExceedanceStatus = Literal["open", "obligations_in_progress", "returned_to_compliance", "closed"]
NoticeTypeCode = Literal["tier_1", "tier_2", "tier_3", "lead_public_education"]
NoticeStatus = Literal["issued", "certified", "closed", "late"]
DefectTypeCode = Literal[
    "cross_connection", "storage_tank_intrusion", "treatment_deficiency", "pressure_loss",
    "main_break", "monitoring_deficiency", "sampling_site_problem", "other",
]
LslStatus = Literal["lead", "galvanized_requiring_replacement", "non_lead", "lead_status_unknown"]
MaterialCode = Literal["LEAD", "GALV", "COPPER", "PLASTIC", "OTHER", "UNK"]
EvidenceSource = Literal[
    "records_review", "visual_inspection", "excavated", "tap_sample_results",
    "statistical_prediction", "customer_report",
]

RULES = ("RTCR", "LCR", "DBPR", "SWTR", "NITRATE")
CONTAMINANT_CODES = (
    "TC", "EC", "PB", "CU", "TTHM", "HAA5", "CL2F", "NO3", "NO2", "AS", "F",
    "TURB", "RA226_228", "GA", "U", "ATZ", "TCE", "PCE", "2,4-D", "GLY",
)
RULE_PRIMARY_CONTAMINANT = {"RTCR": "TC", "LCR": "PB", "DBPR": "TTHM", "SWTR": "CL2F", "NITRATE": "NO3"}
RULE_PURPOSES = {
    "RTCR": ("total_coliform", "e_coli", "chlorine_residual"),
    "LCR": ("lead", "copper"),
    "DBPR": ("tthm", "haa5"),
    "SWTR": ("turbidity", "chlorine_residual"),
    "NITRATE": ("nitrate",),
}
COLIFORM_CONTAMINANTS = ("TC", "EC")
MICRO_UNITS = ("MPN/100mL", "CFU/100mL")
CONTAMINANT_UNITS = {
    "TC": ("MPN/100mL", "CFU/100mL"), "EC": ("MPN/100mL", "CFU/100mL"),
    "PB": ("mg/L",), "CU": ("mg/L",), "TTHM": ("mg/L",), "HAA5": ("mg/L",),
    "CL2F": ("mg/L",), "NO3": ("mg/L",), "NO2": ("mg/L",), "AS": ("mg/L",),
    "F": ("mg/L",), "TURB": ("NTU",), "RA226_228": ("pCi/L",), "GA": ("pCi/L",),
    "U": ("mg/L",), "ATZ": ("mg/L",), "TCE": ("mg/L",), "PCE": ("mg/L",),
    "2,4-D": ("mg/L",), "GLY": ("mg/L",),
}
DELIVERY_METHOD_CODES = (
    "radio_tv_broadcast", "newspaper", "direct_mail", "bill_insert", "hand_delivery",
    "posting", "website", "social_media", "email", "public_meeting",
)
INVALIDATION_REASON_CODES = (
    "container_broken", "holding_time_exceeded", "lab_qc_failure", "temperature_exceeded",
    "protocol_deviation", "sampling_error", "sample_not_analyzed", "duplicate_not_required",
)
SUBMISSION_METHODS = ("state_e_reporting_portal", "email", "mail")
NON_COMPLIANCE_SAMPLE_TYPES = ("split", "duplicate")
MIN_RESIDUAL_MGL = 0.2


def _err(code: str, message: str, details: Optional[List[dict]] = None,
         remedy: Optional[str] = None) -> dict:
    """Build the desk's native error envelope."""
    body = {"code": code, "message": message, "success": False}
    if details:
        body["details"] = details
    if remedy:
        body["remedy"] = remedy
    return {"error": body}


def _round_half_up(value: float) -> int:
    """Deterministic half-up rounding used by the 90th-percentile rank."""
    return int(value + 0.5)


# --------------------------------------------------------------------------------------
# Reference-data row models
# --------------------------------------------------------------------------------------
class Contaminant(BaseModel):
    """One regulated contaminant with its thresholds and notice tier."""
    contaminant_code: str = Field(..., description="SDWIS contaminant code")
    name: str = Field(default="", description="Common name")
    rule_code: str = Field(default="NITRATE", description="Rule that regulates it")
    mcl: Optional[float] = Field(default=None, description="Maximum contaminant level")
    mclg: Optional[float] = Field(default=None, description="Maximum contaminant level goal")
    mrdl: Optional[float] = Field(default=None, description="Maximum residual disinfectant level")
    action_level: Optional[float] = Field(default=None, description="Lead/copper action level")
    acute: bool = Field(default=False, description="True when a single result is acute")
    health_based: bool = Field(default=True, description="Health-based when exceeded")
    pn_tier: str = Field(default="2", description="Public-notice tier from the tier table")
    unit: str = Field(default="mg/L", description="Reporting unit")
    typical_source: str = Field(default="", description="CCR typical source language")
    health_effects: str = Field(default="", description="CCR health-effects language")
    note: str = Field(default="", description="Threshold caveat")


class MonitoringRequirement(BaseModel):
    """A population-band monitoring requirement row."""
    rule_code: str = Field(..., description="Rule the row belongs to")
    contaminant_codes: List[str] = Field(default_factory=list, description="Analytes covered")
    population_min: int = Field(default=0, ge=0, description="Lower population bound")
    population_max: int = Field(default=1000000000, ge=0, description="Upper population bound")
    frequency: str = Field(default="monthly", description="Monitoring frequency")
    required_count: int = Field(default=0, ge=0, description="Samples or sites required")
    unit_label: str = Field(default="samples", description="What the count measures")
    note: str = Field(default="", description="Statutory basis")


class ObligationRule(BaseModel):
    """A window that a trigger imposes on the system."""
    trigger: str = Field(..., description="Trigger description")
    obligation_type: str = Field(..., description="Obligation type code")
    window_days: int = Field(default=0, description="Window in days")
    window_hours: int = Field(default=0, description="Window in hours")
    statutory_basis: str = Field(default="", description="CFR citation")
    description: str = Field(default="", description="Obligation description")


class PublicNoticeTierRule(BaseModel):
    """Maps a violation or contaminant to a public-notice tier and window."""
    trigger: str = Field(..., description="Violation/contaminant trigger")
    tier: str = Field(..., description="1 | 2 | 3")
    window_days: int = Field(default=0, description="Window in days")
    window_hours: int = Field(default=0, description="Window in hours")
    statutory_basis: str = Field(default="", description="CFR citation")


class ViolationTypeRef(BaseModel):
    """SDWIS violation type."""
    code: str = Field(..., description="VIOLATION_TYPE_CODE")
    name: str = Field(default="", description="Type name")
    category: str = Field(default="other", description="SDWIS category")


class Laboratory(BaseModel):
    """A certified contract laboratory."""
    lab_id: str = Field(..., description="Desk laboratory id")
    name: str = Field(default="", description="Laboratory name")
    certification_number: str = Field(default="", description="State certification number")
    certification_expires_on: str = Field(default="", description="Certification expiry date")
    accredited_analytes: List[str] = Field(default_factory=list, description="Accredited analytes")
    turnaround_days: int = Field(default=5, ge=0, description="Reported turnaround")


class Operator(BaseModel):
    """A certified operator on the roster."""
    operator_id: str = Field(..., description="Operator id")
    name: str = Field(default="", description="Operator name")
    operator_class: str = Field(default="", description="Certification class")
    certification_number: str = Field(default="", description="Certification number")
    expires_on: str = Field(default="", description="Certification expiry date")


class AnalyticalMethod(BaseModel):
    """An analytical method and the analytes it covers."""
    method_code: str = Field(..., description="Method code")
    technique: str = Field(default="", description="Technique")
    analytes: List[str] = Field(default_factory=list, description="Analytes")
    unit: str = Field(default="mg/L", description="Reporting unit")


class InvalidationReason(BaseModel):
    """A permitted invalidation reason."""
    code: str = Field(..., description="Reason code")
    description: str = Field(default="", description="Reason description")


class DeliveryMethodRef(BaseModel):
    """A permitted public-notice delivery method."""
    code: str = Field(..., description="Delivery method code")
    description: str = Field(default="", description="Method description")


class SampleTypeRef(BaseModel):
    """A sample type and whether it counts for compliance."""
    code: str = Field(..., description="Sample type code")
    counts_for_compliance: bool = Field(default=True, description="Counts toward compliance")


class StateReportingRequirement(BaseModel):
    """A periodic report owed to the primacy agency."""
    report_type: str = Field(..., description="Report type code")
    rule_code: str = Field(default="", description="Rule the report belongs to")
    frequency: str = Field(default="", description="Reporting frequency")
    due_offset_days: int = Field(default=10, description="Days after period end")
    due_month_day: str = Field(default="", description="Fixed MM-DD due date when set")
    statutory_basis: str = Field(default="", description="CFR citation")


# --------------------------------------------------------------------------------------
# Shipped reference data
# --------------------------------------------------------------------------------------
CONTAMINANT_ROWS = [
    {"contaminant_code": "TC", "name": "Total coliform", "rule_code": "RTCR", "mclg": 0.0,
     "unit": "MPN/100mL", "pn_tier": "2", "typical_source": "Naturally present in the environment",
     "health_effects": "Coliforms are bacteria that are naturally present in the environment and are used as an indicator that other, potentially harmful, bacteria may be present.",
     "note": "MCL exceeded when more than 5% of monthly routine+repeat samples are positive (40 CFR 141.859)."},
    {"contaminant_code": "EC", "name": "Escherichia coli", "rule_code": "RTCR", "mcl": 0.0, "mclg": 0.0,
     "acute": True, "unit": "MPN/100mL", "pn_tier": "1",
     "typical_source": "Human and animal fecal waste",
     "health_effects": "E. coli can cause severe gastrointestinal illness and can be life threatening to people with weakened immune systems.",
     "note": "Any E. coli in a routine or repeat sample is an acute MCL violation (40 CFR 141.860)."},
    {"contaminant_code": "PB", "name": "Lead", "rule_code": "LCR", "mclg": 0.0, "action_level": 0.015,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Corrosion of household plumbing systems",
     "health_effects": "Infants and children who drink water containing lead in excess of the action level could experience delays in their physical or mental development."},
    {"contaminant_code": "CU", "name": "Copper", "rule_code": "LCR", "mclg": 1.3, "action_level": 1.3,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Corrosion of household plumbing systems",
     "health_effects": "Short-term exposure to copper can cause gastrointestinal distress; long-term exposure may cause liver or kidney damage."},
    {"contaminant_code": "TTHM", "name": "Total trihalomethanes", "rule_code": "DBPR", "mcl": 0.080,
     "mclg": 0.0, "unit": "mg/L", "pn_tier": "2", "typical_source": "By-product of drinking-water chlorination",
     "health_effects": "Some people who drink water containing trihalomethanes in excess of the MCL over many years may experience problems with their liver, kidneys, or central nervous systems."},
    {"contaminant_code": "HAA5", "name": "Haloacetic acids (five)", "rule_code": "DBPR", "mcl": 0.060,
     "mclg": 0.0, "unit": "mg/L", "pn_tier": "2", "typical_source": "By-product of drinking-water chlorination",
     "health_effects": "Some people who drink water containing haloacetic acids in excess of the MCL over many years may have an increased risk of getting cancer."},
    {"contaminant_code": "CL2F", "name": "Free chlorine residual", "rule_code": "SWTR", "mrdl": 4.0,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Water additive used to control microbes",
     "health_effects": "Some people who use water containing chlorine well in excess of the MRDL could experience irritating effects to their eyes and nose.",
     "note": "SWTR treatment technique requires a detectable distribution residual of at least 0.2 mg/L in at least 95% of monthly measurements (40 CFR 141.72)."},
    {"contaminant_code": "NO3", "name": "Nitrate (as nitrogen)", "rule_code": "NITRATE", "mcl": 10.0,
     "mclg": 10.0, "acute": True, "unit": "mg/L", "pn_tier": "1", "typical_source": "Runoff from fertilizer use; leaching from septic tanks, sewage; erosion of natural deposits",
     "health_effects": "Infants below the age of six months who drink water containing nitrate in excess of the MCL could become seriously ill and, if untreated, may die."},
    {"contaminant_code": "NO2", "name": "Nitrite (as nitrogen)", "rule_code": "NITRATE", "mcl": 1.0,
     "mclg": 1.0, "acute": True, "unit": "mg/L", "pn_tier": "1", "typical_source": "Runoff from fertilizer use; leaching from septic tanks, sewage; erosion of natural deposits",
     "health_effects": "Infants below the age of six months who drink water containing nitrite in excess of the MCL could become seriously ill."},
    {"contaminant_code": "AS", "name": "Arsenic", "rule_code": "NITRATE", "mcl": 0.010, "mclg": 0.0,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Erosion of natural deposits; runoff from orchards",
     "health_effects": "Some people who drink water containing arsenic in excess of the MCL over many years could experience skin damage or circulatory problems."},
    {"contaminant_code": "F", "name": "Fluoride", "rule_code": "NITRATE", "mcl": 4.0, "mclg": 4.0,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Erosion of natural deposits; water additive that promotes strong teeth",
     "health_effects": "Some people who drink water containing fluoride in excess of the MCL over many years could get bone disease, including pain and tenderness of the bones."},
    {"contaminant_code": "TURB", "name": "Turbidity", "rule_code": "SWTR", "mclg": None,
     "unit": "NTU", "pn_tier": "2", "typical_source": "Soil runoff",
     "health_effects": "Turbidity has no health effects, but it can interfere with disinfection and provide a medium for microbial growth.",
     "note": "Treatment technique: filtered water must be <=0.3 NTU in at least 95% of monthly measurements and never exceed 1 NTU."},
    {"contaminant_code": "RA226_228", "name": "Combined radium 226/228", "rule_code": "NITRATE",
     "mcl": 5.0, "mclg": 0.0, "unit": "pCi/L", "pn_tier": "2", "typical_source": "Erosion of natural deposits",
     "health_effects": "Some people who drink water containing radium 226 or 228 in excess of the MCL over many years may have an increased risk of getting cancer."},
    {"contaminant_code": "GA", "name": "Gross alpha particle activity", "rule_code": "NITRATE",
     "mcl": 15.0, "mclg": 0.0, "unit": "pCi/L", "pn_tier": "2", "typical_source": "Erosion of natural deposits",
     "health_effects": "Certain minerals are radioactive and may emit a form of radiation known as alpha radiation."},
    {"contaminant_code": "U", "name": "Uranium", "rule_code": "NITRATE", "mcl": 0.030, "mclg": 0.0,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Erosion of natural deposits",
     "health_effects": "Some people who drink water containing uranium in excess of the MCL over many years may have an increased risk of getting cancer and kidney toxicity."},
    {"contaminant_code": "ATZ", "name": "Atrazine", "rule_code": "NITRATE", "mcl": 0.003, "mclg": 0.003,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Runoff from herbicide used on row crops",
     "health_effects": "Some people who drink water containing atrazine in excess of the MCL over many years could experience problems with their cardiovascular system or reproductive difficulties."},
    {"contaminant_code": "TCE", "name": "Trichloroethylene", "rule_code": "NITRATE", "mcl": 0.005,
     "mclg": 0.0, "unit": "mg/L", "pn_tier": "2", "typical_source": "Discharge from metal degreasing sites and other factories",
     "health_effects": "Some people who drink water containing trichloroethylene in excess of the MCL over many years could experience liver problems and an increased risk of cancer."},
    {"contaminant_code": "PCE", "name": "Tetrachloroethylene", "rule_code": "NITRATE", "mcl": 0.005,
     "mclg": 0.0, "unit": "mg/L", "pn_tier": "2", "typical_source": "Discharge from factories and dry cleaners",
     "health_effects": "Some people who drink water containing tetrachloroethylene in excess of the MCL over many years could have liver problems and an increased risk of cancer."},
    {"contaminant_code": "2,4-D", "name": "2,4-Dichlorophenoxyacetic acid", "rule_code": "NITRATE",
     "mcl": 0.07, "mclg": 0.07, "unit": "mg/L", "pn_tier": "2", "typical_source": "Runoff from herbicide used on row crops",
     "health_effects": "Some people who drink water containing 2,4-D in excess of the MCL over many years could experience problems with their kidneys, liver, or adrenal glands."},
    {"contaminant_code": "GLY", "name": "Glyphosate", "rule_code": "NITRATE", "mcl": 0.7, "mclg": 0.7,
     "unit": "mg/L", "pn_tier": "2", "typical_source": "Runoff from herbicide use",
     "health_effects": "Some people who drink water containing glyphosate in excess of the MCL over many years could experience problems with their kidneys or reproductive difficulties."},
]

MONITORING_ROWS = [
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 0, "population_max": 1000,
     "frequency": "monthly", "required_count": 1, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 2501, "population_max": 3300,
     "frequency": "monthly", "required_count": 3, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 9401, "population_max": 10300,
     "frequency": "monthly", "required_count": 11, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 50001, "population_max": 59000,
     "frequency": "monthly", "required_count": 70, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 70001, "population_max": 83000,
     "frequency": "monthly", "required_count": 90, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 96001, "population_max": 130000,
     "frequency": "monthly", "required_count": 110, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 130001, "population_max": 220000,
     "frequency": "monthly", "required_count": 170, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1 — the desk's band"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 220001, "population_max": 320000,
     "frequency": "monthly", "required_count": 250, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "RTCR", "contaminant_codes": ["TC", "EC"], "population_min": 320001, "population_max": 450000,
     "frequency": "monthly", "required_count": 330, "unit_label": "routine coliform samples", "note": "40 CFR 141.854 Table 1"},
    {"rule_code": "LCR", "contaminant_codes": ["PB", "CU"], "population_min": 100001, "population_max": 1000000000,
     "frequency": "six_month", "required_count": 100, "unit_label": "sites", "note": "40 CFR 141.86 — the desk's row"},
    {"rule_code": "LCR", "contaminant_codes": ["PB", "CU"], "population_min": 50001, "population_max": 100000,
     "frequency": "six_month", "required_count": 60, "unit_label": "sites", "note": "40 CFR 141.86"},
    {"rule_code": "LCR", "contaminant_codes": ["PB", "CU"], "population_min": 10001, "population_max": 50000,
     "frequency": "six_month", "required_count": 40, "unit_label": "sites", "note": "40 CFR 141.86"},
    {"rule_code": "LCR", "contaminant_codes": ["PB", "CU"], "population_min": 3301, "population_max": 10000,
     "frequency": "annual", "required_count": 20, "unit_label": "sites", "note": "40 CFR 141.86"},
    {"rule_code": "DBPR", "contaminant_codes": ["TTHM", "HAA5"], "population_min": 10001, "population_max": 25000,
     "frequency": "quarterly", "required_count": 2, "unit_label": "state-approved sites", "note": "40 CFR 141.130"},
    {"rule_code": "DBPR", "contaminant_codes": ["TTHM", "HAA5"], "population_min": 25001, "population_max": 50000,
     "frequency": "quarterly", "required_count": 3, "unit_label": "state-approved sites", "note": "40 CFR 141.130"},
    {"rule_code": "DBPR", "contaminant_codes": ["TTHM", "HAA5"], "population_min": 50001, "population_max": 100000,
     "frequency": "quarterly", "required_count": 4, "unit_label": "state-approved sites", "note": "40 CFR 141.130"},
    {"rule_code": "DBPR", "contaminant_codes": ["TTHM", "HAA5"], "population_min": 100001, "population_max": 500000,
     "frequency": "quarterly", "required_count": 4, "unit_label": "state-approved sites", "note": "40 CFR 141.130 — the desk's row"},
    {"rule_code": "DBPR", "contaminant_codes": ["TTHM", "HAA5"], "population_min": 500001, "population_max": 1000000000,
     "frequency": "quarterly", "required_count": 6, "unit_label": "state-approved sites", "note": "40 CFR 141.130"},
    {"rule_code": "SWTR", "contaminant_codes": ["CL2F"], "population_min": 10000, "population_max": 1000000000,
     "frequency": "monthly", "required_count": 1, "unit_label": "residual datasets", "note": "40 CFR 141.72 — residual >=0.2 mg/L in >=95% of measurements"},
    {"rule_code": "SWTR", "contaminant_codes": ["TURB"], "population_min": 10000, "population_max": 1000000000,
     "frequency": "monthly", "required_count": 1, "unit_label": "turbidity datasets", "note": "40 CFR 141.73 — continuous CFE monitoring"},
    {"rule_code": "NITRATE", "contaminant_codes": ["NO3", "NO2"], "population_min": 0, "population_max": 1000000000,
     "frequency": "quarterly", "required_count": 1, "unit_label": "samples", "note": "40 CFR 141.62 — surface-water quarterly nitrate"},
]

OBLIGATION_ROWS = [
    {"trigger": "routine coliform positive", "obligation_type": "repeat_sampling", "window_hours": 24,
     "statutory_basis": "40 CFR 141.857", "description": "Collect three repeat samples within 24 hours"},
    {"trigger": "failure to take repeat samples", "obligation_type": "mcl_violation", "window_days": 0,
     "statutory_basis": "40 CFR 141.859", "description": "Failure to take every required repeat is itself an MCL violation"},
    {"trigger": "coliform or E. coli MCL", "obligation_type": "coliform_assessment_level_1", "window_days": 30,
     "statutory_basis": "40 CFR 141.858(b)", "description": "Complete and submit a Level 1 assessment within 30 days"},
    {"trigger": "second MCL or repeat failure within 12 months", "obligation_type": "coliform_assessment_level_2",
     "window_days": 30, "statutory_basis": "40 CFR 141.858(c)", "description": "Complete and submit a Level 2 assessment within 30 days"},
    {"trigger": "sanitary defect identified", "obligation_type": "corrective_action", "window_days": 90,
     "statutory_basis": "40 CFR 141.858(b)(2)", "description": "Correct the sanitary defect within the state-approved timeframe"},
    {"trigger": "lead action level exceedance", "obligation_type": "lead_public_education", "window_days": 60,
     "statutory_basis": "40 CFR 141.85(a)(1)", "description": "Deliver lead public education to all bill-paying customers within 60 days"},
    {"trigger": "lead action level exceedance", "obligation_type": "wqp_monitoring_plan", "window_days": 180,
     "statutory_basis": "40 CFR 141.87", "description": "Implement water-quality-parameter monitoring and corrosion control"},
    {"trigger": "end of LCR monitoring period", "obligation_type": "state_report", "window_days": 10,
     "statutory_basis": "40 CFR 141.90", "description": "Report LCR results to the state within 10 days of period end"},
    {"trigger": "DBPR results received", "obligation_type": "state_report", "window_days": 10,
     "statutory_basis": "40 CFR 141.134", "description": "Report DBP results within 10 days after the month of receipt"},
    {"trigger": "end of coliform month", "obligation_type": "state_report", "window_days": 10,
     "statutory_basis": "40 CFR 141.860", "description": "File the coliform monthly summary within 10 days of month end"},
    {"trigger": "end of month", "obligation_type": "state_report", "window_days": 10,
     "statutory_basis": "40 CFR 141.31", "description": "File the SWTR monthly operational report within 10 days of month end"},
    {"trigger": "acute or waterborne emergency", "obligation_type": "state_notification_24h", "window_hours": 24,
     "statutory_basis": "40 CFR 141.31(d)", "description": "Notify the primacy agency within 24 hours"},
    {"trigger": "violation detected", "obligation_type": "public_notice_tier_1", "window_hours": 24,
     "statutory_basis": "40 CFR 141.202", "description": "Issue a Tier 1 public notice within 24 hours"},
    {"trigger": "violation detected", "obligation_type": "public_notice_tier_2", "window_days": 30,
     "statutory_basis": "40 CFR 141.203", "description": "Issue a Tier 2 public notice within 30 days"},
    {"trigger": "violation detected", "obligation_type": "public_notice_tier_3", "window_days": 365,
     "statutory_basis": "40 CFR 141.204", "description": "Issue a Tier 3 public notice within 12 months"},
    {"trigger": "violation persisting", "obligation_type": "public_notice_repeat", "window_days": 90,
     "statutory_basis": "40 CFR 141.204(d)", "description": "Repeat the notice at least every three months while the violation persists"},
    {"trigger": "public notice issued", "obligation_type": "public_notice_certification", "window_days": 10,
     "statutory_basis": "40 CFR 141.31(d)", "description": "Certify the notice to the primacy agency within 10 days"},
    {"trigger": "annual CCR cycle", "obligation_type": "ccr_delivery", "window_days": 0,
     "statutory_basis": "40 CFR 141.152", "description": "Deliver the CCR by July 1 and certify by October 1"},
]

PN_TIER_ROWS = [
    {"trigger": "E. coli MCL", "tier": "1", "window_hours": 24, "statutory_basis": "40 CFR 141.202"},
    {"trigger": "nitrate MCL", "tier": "1", "window_hours": 24, "statutory_basis": "40 CFR 141.202"},
    {"trigger": "nitrite MCL", "tier": "1", "window_hours": 24, "statutory_basis": "40 CFR 141.202"},
    {"trigger": "waterborne emergency order", "tier": "1", "window_hours": 24, "statutory_basis": "40 CFR 141.202"},
    {"trigger": "total coliform MCL", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "TTHM LRAA MCL", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "HAA5 LRAA MCL", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "MRDL violation", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "lead/copper treatment technique", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "failed Level 1 or Level 2 assessment", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "uncorrected significant deficiency", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "SWTR minimum residual treatment technique", "tier": "2", "window_days": 30, "statutory_basis": "40 CFR 141.203"},
    {"trigger": "monitoring violation", "tier": "3", "window_days": 365, "statutory_basis": "40 CFR 141.204"},
    {"trigger": "reporting violation", "tier": "3", "window_days": 365, "statutory_basis": "40 CFR 141.204"},
    {"trigger": "failure to provide required public notice", "tier": "3", "window_days": 365, "statutory_basis": "40 CFR 141.204"},
]

VIOLATION_TYPE_ROWS = [
    {"code": "MCL", "name": "Maximum contaminant level violation", "category": "health_based"},
    {"code": "MRDL", "name": "Maximum residual disinfectant level violation", "category": "health_based"},
    {"code": "TT", "name": "Treatment technique violation", "category": "health_based"},
    {"code": "MON", "name": "Monitoring violation", "category": "monitoring_reporting"},
    {"code": "RPT", "name": "Reporting violation", "category": "monitoring_reporting"},
    {"code": "PN", "name": "Public notice violation", "category": "other"},
    {"code": "OTH", "name": "Other violation", "category": "other"},
    {"code": "CCR", "name": "Consumer confidence report violation", "category": "other"},
]

LAB_ROWS = [
    {"lab_id": "LAB-PA-014", "name": "Keystone Environmental Laboratories", "certification_number": "68-0142",
     "certification_expires_on": "2027-04-30", "accredited_analytes": ["TC", "EC", "PB", "CU", "TTHM", "HAA5", "NO3"],
     "turnaround_days": 5},
    {"lab_id": "LAB-PA-027", "name": "Cedar Analytical Services", "certification_number": "68-0271",
     "certification_expires_on": "2026-12-31", "accredited_analytes": ["PB", "CU", "NO3", "CL2F"], "turnaround_days": 5},
    {"lab_id": "LAB-PA-031", "name": "Delaware Valley Water Labs", "certification_number": "68-0318",
     "certification_expires_on": "2027-08-15", "accredited_analytes": ["TTHM", "HAA5", "RA226_228", "GA", "U"],
     "turnaround_days": 12},
    {"lab_id": "LAB-PA-042", "name": "Susquehanna Microbiology", "certification_number": "68-0425",
     "certification_expires_on": "2026-08-31", "accredited_analytes": ["TC", "EC"], "turnaround_days": 2},
]

OPERATOR_ROWS = [
    {"operator_id": "OP-101", "name": "D. Whitfield", "operator_class": "Class A — Surface Water Treatment",
     "certification_number": "PA-DEP-DS-44812", "expires_on": "2027-03-31"},
    {"operator_id": "OP-102", "name": "M. Ruiz", "operator_class": "Class B",
     "certification_number": "PA-DEP-DS-50119", "expires_on": "2026-06-15"},
    {"operator_id": "OP-103", "name": "T. Nkemelu", "operator_class": "Class A",
     "certification_number": "PA-DEP-DS-46710", "expires_on": "2028-01-31"},
    {"operator_id": "OP-104", "name": "J. Sarno", "operator_class": "Class C — Distribution",
     "certification_number": "PA-DEP-DS-51224", "expires_on": "2026-11-30"},
    {"operator_id": "OP-105", "name": "A. Boyd", "operator_class": "Class B",
     "certification_number": "PA-DEP-DS-47990", "expires_on": "2027-09-30"},
    {"operator_id": "OP-106", "name": "R. Lindqvist", "operator_class": "Class D",
     "certification_number": "PA-DEP-DS-53001", "expires_on": "2026-05-31"},
]

METHOD_ROWS = [
    {"method_code": "SM_9223B", "technique": "Colilert enzyme substrate", "analytes": ["TC", "EC"], "unit": "MPN/100mL"},
    {"method_code": "SM_9222", "technique": "Membrane filtration", "analytes": ["TC", "EC"], "unit": "CFU/100mL"},
    {"method_code": "EPA_200.8", "technique": "ICP-MS", "analytes": ["PB", "CU"], "unit": "mg/L"},
    {"method_code": "SM_3113B", "technique": "Graphite furnace atomic absorption", "analytes": ["PB", "CU"], "unit": "mg/L"},
    {"method_code": "EPA_524.2", "technique": "GC/MS purge and trap", "analytes": ["TTHM"], "unit": "mg/L"},
    {"method_code": "EPA_552.3", "technique": "GC/ECD", "analytes": ["HAA5"], "unit": "mg/L"},
    {"method_code": "SM_4500_CL_G", "technique": "DPD colorimetric", "analytes": ["CL2F"], "unit": "mg/L"},
    {"method_code": "EPA_300.0", "technique": "Ion chromatography", "analytes": ["NO3", "NO2"], "unit": "mg/L"},
    {"method_code": "SM_2130_B", "technique": "Nephelometric turbidity", "analytes": ["TURB"], "unit": "NTU"},
    {"method_code": "EPA_200.7", "technique": "ICP-AES", "analytes": ["AS", "U", "F"], "unit": "mg/L"},
    {"method_code": "EPA_537", "technique": "LC-MS/MS", "analytes": ["ATZ", "GLY", "2,4-D"], "unit": "mg/L"},
    {"method_code": "SM_7500_RA", "technique": "Radiochemical", "analytes": ["GA", "RA226_228"], "unit": "pCi/L"},
]

INVALIDATION_ROWS = [
    {"code": "container_broken", "description": "Sample container was broken or leaked"},
    {"code": "holding_time_exceeded", "description": "Analysis window was exceeded"},
    {"code": "lab_qc_failure", "description": "Laboratory quality-control failure"},
    {"code": "temperature_exceeded", "description": "Preservation temperature was exceeded"},
    {"code": "protocol_deviation", "description": "Collection protocol deviation, e.g. a non-first-draw LCR sample"},
    {"code": "sampling_error", "description": "Sampling error at the site"},
    {"code": "sample_not_analyzed", "description": "The laboratory never analysed the sample"},
    {"code": "duplicate_not_required", "description": "The duplicate or split was not required"},
]

DELIVERY_ROWS = [{"code": c, "description": c.replace("_", " ")} for c in DELIVERY_METHOD_CODES]

SAMPLE_TYPE_ROWS = [
    {"code": "routine", "counts_for_compliance": True},
    {"code": "repeat", "counts_for_compliance": True},
    {"code": "confirmation", "counts_for_compliance": True},
    {"code": "follow_up", "counts_for_compliance": True},
    {"code": "split", "counts_for_compliance": False},
    {"code": "duplicate", "counts_for_compliance": False},
    {"code": "source_water", "counts_for_compliance": False},
    {"code": "quality_control", "counts_for_compliance": False},
    {"code": "special", "counts_for_compliance": True},
]

STATE_REPORT_ROWS = [
    {"report_type": "coliform_monthly_summary", "rule_code": "RTCR", "frequency": "monthly",
     "due_offset_days": 10, "statutory_basis": "40 CFR 141.860"},
    {"report_type": "dbp_quarterly_results", "rule_code": "DBPR", "frequency": "quarterly",
     "due_offset_days": 10, "statutory_basis": "40 CFR 141.134"},
    {"report_type": "lcr_monitoring_period_report", "rule_code": "LCR", "frequency": "six_month",
     "due_offset_days": 10, "statutory_basis": "40 CFR 141.90"},
    {"report_type": "swtr_monthly_operational_report", "rule_code": "SWTR", "frequency": "monthly",
     "due_offset_days": 10, "statutory_basis": "40 CFR 141.31"},
    {"report_type": "service_line_inventory_update", "rule_code": "OTH", "frequency": "annual",
     "due_offset_days": 0, "due_month_day": "10-16", "statutory_basis": "40 CFR 141.84(a)"},
]


class ReferenceData(BaseModel):
    """Every coded table the desk validates against — read-only, shipped with the environment."""
    contaminants: List[Contaminant] = Field(default_factory=lambda: [Contaminant(**r) for r in CONTAMINANT_ROWS], description="Regulated contaminants and thresholds")
    monitoring_requirements: List[MonitoringRequirement] = Field(default_factory=lambda: [MonitoringRequirement(**r) for r in MONITORING_ROWS], description="Population-band monitoring requirements")
    obligation_rules: List[ObligationRule] = Field(default_factory=lambda: [ObligationRule(**r) for r in OBLIGATION_ROWS], description="Obligation windows")
    public_notice_tiers: List[PublicNoticeTierRule] = Field(default_factory=lambda: [PublicNoticeTierRule(**r) for r in PN_TIER_ROWS], description="Public-notice tier table")
    violation_types: List[ViolationTypeRef] = Field(default_factory=lambda: [ViolationTypeRef(**r) for r in VIOLATION_TYPE_ROWS], description="SDWIS violation types")
    laboratories: List[Laboratory] = Field(default_factory=lambda: [Laboratory(**r) for r in LAB_ROWS], description="Certified contract laboratories")
    operators: List[Operator] = Field(default_factory=lambda: [Operator(**r) for r in OPERATOR_ROWS], description="Certified operators")
    analytical_methods: List[AnalyticalMethod] = Field(default_factory=lambda: [AnalyticalMethod(**r) for r in METHOD_ROWS], description="Analytical methods")
    invalidation_reasons: List[InvalidationReason] = Field(default_factory=lambda: [InvalidationReason(**r) for r in INVALIDATION_ROWS], description="Permitted invalidation reasons")
    delivery_methods: List[DeliveryMethodRef] = Field(default_factory=lambda: [DeliveryMethodRef(**r) for r in DELIVERY_ROWS], description="Public-notice delivery methods")
    sample_types: List[SampleTypeRef] = Field(default_factory=lambda: [SampleTypeRef(**r) for r in SAMPLE_TYPE_ROWS], description="Sample types")
    state_reporting_requirements: List[StateReportingRequirement] = Field(default_factory=lambda: [StateReportingRequirement(**r) for r in STATE_REPORT_ROWS], description="Periodic state-reporting requirements")


# --------------------------------------------------------------------------------------
# Desk profile
# --------------------------------------------------------------------------------------
class PrimacyAgency(BaseModel):
    """The agency every notice, report and certification is addressed to."""
    agency_code: str = Field(default="PA", description="Agency code")
    name: str = Field(default="Pennsylvania Department of Environmental Protection", description="Agency name")
    program: str = Field(default="Safe Drinking Water Program", description="Program name")
    epa_region: str = Field(default="EPA Region 3", description="EPA region")
    e_reporting_portal: str = Field(default="PA DEP Drinking Water Electronic Reporting (DWER)", description="Reporting portal")


class OperatorInCharge(BaseModel):
    """The certified operator responsible for the system."""
    name: str = Field(default="D. Whitfield", description="Operator name")
    certification_number: str = Field(default="PA-DEP-DS-44812", description="Certification number")
    operator_class: str = Field(default="Class A — Surface Water Treatment", description="Certification class")
    expires_on: str = Field(default="2027-03-31", description="Certification expiry date")


class DeskProfile(BaseModel):
    """The desk's regulatory identity; period, CCR, survey and inventory state are derived, never stored."""
    desk_id: str = Field(default="DWCD-01", description="Desk identifier")
    utility_name: str = Field(default="Riverton Water Department", description="Operator name")
    pws_id: str = Field(default="PA1460055", pattern=r"^[A-Z]{2}\d{7}$", description="SDWIS public water system id, immutable")
    pws_name: str = Field(default="Riverton Water Dept — Cedar Creek Surface Water Treatment Plant", description="SDWIS PWS_NAME")
    system_type_code: str = Field(default="CWS", description="SDWIS system type")
    primary_source_type: Literal["SW", "GW", "GWUDI"] = Field(default="SW", description="Primary source type")
    source_water: str = Field(default="Cedar Creek / Riverton Reservoir", description="Source water")
    treatment_summary: List[str] = Field(default_factory=lambda: ["conventional filtration", "free-chlorine disinfection", "orthophosphate corrosion control", "fluoridation"], description="Installed treatment trains")
    population_served: int = Field(default=151800, gt=0, description="Population served, keys every monitoring requirement")
    service_connections: int = Field(default=60000, gt=0, description="Metered service connections")
    timezone: str = Field(default="America/New_York", description="Local timezone")
    primacy_agency: PrimacyAgency = Field(default_factory=PrimacyAgency, description="Primacy agency record")
    operator_in_charge: OperatorInCharge = Field(default_factory=OperatorInCharge, description="Operator in charge")
    last_survey_date: str = Field(default="2024-09-18", description="Date of the last state sanitary survey")


# --------------------------------------------------------------------------------------
# Sampling sites
# --------------------------------------------------------------------------------------
class SamplingSite(BaseModel):
    """A state-approved sampling point on the monitoring plan."""
    site_id: str = Field(..., description="PK, SS-####")
    site_code: str = Field(..., description="State-assigned unique code")
    site_name: str = Field(default="", description="Human label")
    site_type: SiteTypeCode = Field(default="distribution", description="SDWIS sample-point classification")
    monitoring_purposes: List[MonitoringPurpose] = Field(default_factory=list, description="Analyses the site serves")
    coliform_rotation_group: Optional[Literal["A", "B", "C", "D"]] = Field(default=None, description="Rotation group")
    routine_frequency: Literal["monthly", "quarterly", "as_scheduled"] = Field(default="monthly", description="Monitoring cadence")
    lcr_tier: Optional[Literal["1", "2", "3"]] = Field(default=None, description="LCR site-selection tier")
    service_line_id: Optional[str] = Field(default=None, description="FK to ServiceLine")
    service_address_id: Optional[str] = Field(default=None, description="Read-only billing service-address key")
    meter_id: Optional[str] = Field(default=None, description="Read-only field-services meter key")
    address_line1: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State")
    postal_code: str = Field(default="", description="Postal code")
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0, description="Latitude")
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0, description="Longitude")
    premise_contact_name: Optional[str] = Field(default=None, description="Premise contact")
    premise_contact_phone: Optional[str] = Field(default=None, description="Premise contact phone")
    status: Literal["pending_state_approval", "active", "inactive"] = Field(default="pending_state_approval", description="Approval status")
    state_approval_date: Optional[str] = Field(default=None, description="Date the site became active")
    notes: Optional[str] = Field(default=None, description="Internal note")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 update timestamp")


class FieldMeasurements(BaseModel):
    """Field measurements recorded at collection."""
    chlorine_residual_mg_l: Optional[float] = Field(default=None, description="Free chlorine residual, mg/L")
    ph: Optional[float] = Field(default=None, description="pH")
    water_temperature_c: Optional[float] = Field(default=None, description="Water temperature, C")
    ambient_temperature_c: Optional[float] = Field(default=None, description="Ambient temperature, C")


class InvalidationBlock(BaseModel):
    """Audit block for a voided sample."""
    reason_code: Optional[str] = Field(default=None, description="Invalidation reason code")
    reason_note: Optional[str] = Field(default=None, description="Narrative justification")
    invalidated_by: Optional[str] = Field(default=None, description="Who invalidated the sample")
    invalidated_at: Optional[str] = Field(default=None, description="ISO-8601 invalidation timestamp")
    state_approval_reference: Optional[str] = Field(default=None, description="State concurrence reference")


class SampleCollection(BaseModel):
    """One physical sample from planning through laboratory result."""
    sample_id: str = Field(..., description="PK, SC-<year>-######")
    site_id: str = Field(..., description="FK to SamplingSite")
    rule_code: RuleCode = Field(..., description="Rule the sample serves")
    analysis_suite: List[str] = Field(default_factory=list, description="Contaminant codes requested")
    sample_type: SampleTypeCode = Field(default="routine", description="Sample type")
    purpose: SamplePurpose = Field(default="routine_monitoring", description="Monitoring purpose")
    collection_date: Optional[str] = Field(default=None, description="Local collection date")
    collection_time: Optional[str] = Field(default=None, description="Local collection time")
    collected_by: Optional[str] = Field(default=None, description="Collecting operator id")
    collector_certification_number: Optional[str] = Field(default=None, description="Collector certification number")
    due_by: Optional[str] = Field(default=None, description="ISO-8601 repeat deadline")
    trigger_sample_id: Optional[str] = Field(default=None, description="Positive routine sample that caused this repeat")
    linked_routine_sample_id: Optional[str] = Field(default=None, description="Routine sample this answers")
    repeat_position: Optional[Literal["same_site", "upstream", "downstream"]] = Field(default=None, description="Repeat position around the trigger site")
    status: SampleStatus = Field(default="planned", description="Sample lifecycle status")
    shipped_date: Optional[str] = Field(default=None, description="Date shipped to the laboratory")
    lab_id: Optional[str] = Field(default=None, description="Receiving laboratory id")
    lab_received_datetime: Optional[str] = Field(default=None, description="ISO-8601 laboratory receipt time")
    holding_time_deadline: Optional[str] = Field(default=None, description="Derived holding-time deadline")
    planned_collection_date: Optional[str] = Field(default=None, description="Planned collection date")
    planned_time_window: Optional[str] = Field(default=None, description="Planned time window")
    assigned_collector: Optional[str] = Field(default=None, description="Planned collector operator id")
    field_measurements: FieldMeasurements = Field(default_factory=FieldMeasurements, description="Field measurements")
    invalidation: InvalidationBlock = Field(default_factory=InvalidationBlock, description="Invalidation audit block")
    notes: Optional[str] = Field(default=None, description="Planning or collection note")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 update timestamp")


class LabResult(BaseModel):
    """One analyte result reported by the certified laboratory."""
    result_id: str = Field(..., description="PK, LR-<year>-######")
    sample_id: str = Field(..., description="FK to SampleCollection")
    lab_id: str = Field(..., description="FK to Laboratory")
    lab_sample_number: str = Field(default="", description="Laboratory accession number")
    contaminant_code: ContaminantCode = Field(..., description="Contaminant analysed")
    analytical_method_code: str = Field(..., description="FK to AnalyticalMethod")
    result_value: Optional[float] = Field(default=None, description="Numeric result")
    result_text: Optional[Literal["Present", "Absent", "TNTC"]] = Field(default=None, description="Microbiological result text")
    unit: UnitCode = Field(default="mg/L", description="Reporting unit")
    qualifier: Optional[Literal["ND", "detected", "estimated", "J"]] = Field(default=None, description="Result qualifier")
    method_detection_limit: Optional[float] = Field(default=None, description="Reported MDL")
    reporting_level: Optional[float] = Field(default=None, description="Reported RL")
    analysis_date: str = Field(default="", description="Date of analysis")
    received_date: str = Field(default="", description="Date the result reached the desk")
    result_status: ResultStatus = Field(default="final", description="Result status; only final counts")
    amendment_reason: Optional[str] = Field(default=None, description="Required when amended")
    compliance_flags: List[str] = Field(default_factory=list, description="Derived compliance flags")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")


class Obligation(BaseModel):
    """A dated work item attached to an exceedance."""
    obligation_id: str = Field(..., description="Obligation id")
    obligation_type: str = Field(..., description="Obligation type code")
    description: str = Field(default="", description="What must be done")
    due_date: Optional[str] = Field(default=None, description="Statutory due date")
    statutory_basis: str = Field(default="", description="CFR citation")
    status: Literal["open", "completed", "overdue"] = Field(default="open", description="Obligation status")
    completed_date: Optional[str] = Field(default=None, description="Date completed")


class ComplianceDetermination(BaseModel):
    """A stored rule computation over a compliance period."""
    determination_id: str = Field(..., description="PK, CD-<period>-<rule>[-<site>]")
    rule_code: RuleCode = Field(..., description="Rule computed")
    contaminant_code: ContaminantCode = Field(..., description="Contaminant computed")
    determination_type: DeterminationType = Field(..., description="Computation performed")
    period_begin_date: str = Field(..., description="Compliance period begin")
    period_end_date: str = Field(..., description="Compliance period end")
    site_id: Optional[str] = Field(default=None, description="Site for site-specific computations")
    required_sample_count: int = Field(default=0, ge=0, description="Required count")
    valid_sample_count: int = Field(default=0, ge=0, description="Valid counted results")
    sample_count: int = Field(default=0, ge=0, description="Samples counted")
    positive_count: int = Field(default=0, ge=0, description="Positives counted")
    computed_value: float = Field(default=0.0, description="Computed statistic")
    unit: str = Field(default="mg/L", description="Unit of the computed value")
    threshold_value: Optional[float] = Field(default=None, description="Crossed threshold")
    threshold_type: ThresholdType = Field(default="none", description="Threshold kind")
    exceedance: bool = Field(default=False, description="True when the value crosses the threshold")
    computation_note: str = Field(default="", description="Required traceability text")
    input_result_ids: List[str] = Field(default_factory=list, description="LabResult ids used")
    monitoring_status: Literal["complete", "shortfall"] = Field(default="complete", description="Monitoring completeness")
    status: Literal["preliminary", "final"] = Field(default="final", description="Determination status")
    state_report_due_date: Optional[str] = Field(default=None, description="Derived state-report due date")
    computed_at: str = Field(default="", description="ISO-8601 computation timestamp")


class Exceedance(BaseModel):
    """A threshold crossing plus the dated obligations it triggers; never deleted."""
    exceedance_id: str = Field(..., description="PK, EXC-<year>-####")
    rule_code: RuleCode = Field(..., description="Rule the exceedance belongs to")
    contaminant_code: ContaminantCode = Field(..., description="Contaminant that crossed the threshold")
    exceedance_type: ExceedanceType = Field(..., description="Exceedance type")
    determination_id: Optional[str] = Field(default=None, description="Producing determination")
    period_begin_date: str = Field(default="", description="Compliance period begin")
    period_end_date: str = Field(default="", description="Compliance period end")
    site_id: Optional[str] = Field(default=None, description="Site for site-specific crossings")
    detected_date: str = Field(default="", description="Date the crossing was detected")
    value: float = Field(default=0.0, description="Measured or computed value")
    threshold_value: Optional[float] = Field(default=None, description="Crossed threshold")
    unit: str = Field(default="mg/L", description="Unit")
    health_based: bool = Field(default=True, description="Health-based when true")
    acute: bool = Field(default=False, description="Acute when true")
    pn_tier: str = Field(default="2", description="Public-notice tier")
    obligations: List[Obligation] = Field(default_factory=list, description="Dated obligations")
    status: ExceedanceStatus = Field(default="open", description="Exceedance status")
    violation_id: Optional[str] = Field(default=None, description="Linked violation")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 update timestamp")


class SanitaryDefect(BaseModel):
    """A defect identified by a coliform assessment."""
    defect_id: str = Field(..., description="PK, DEF-<year>-####")
    description: str = Field(default="", description="Defect description")
    location: str = Field(default="", description="Where the defect was found")
    defect_type: DefectTypeCode = Field(default="other", description="Defect classification")
    significant: bool = Field(default=False, description="Significant deficiency when true")
    corrective_action_plan: str = Field(default="", description="Planned correction")
    due_date: Optional[str] = Field(default=None, description="Correction due date")
    completed_date: Optional[str] = Field(default=None, description="Date corrected")
    status: Literal["open", "corrected"] = Field(default="open", description="Defect status")
    verification_note: Optional[str] = Field(default=None, description="Verification note")
    evidence_reference: Optional[str] = Field(default=None, description="Evidence reference")


class ColiformAssessment(BaseModel):
    """An RTCR Level 1 / Level 2 assessment and its sanitary defects."""
    assessment_id: str = Field(..., description="PK, ASM-<year>-####")
    assessment_type: Literal["level_1", "level_2"] = Field(..., description="Assessment level")
    rule_code: RuleCode = Field(default="RTCR", description="Rule")
    trigger_exceedance_id: str = Field(..., description="Triggering exceedance")
    trigger_reason: Literal["total_coliform_mcl", "e_coli_mcl", "failure_to_take_repeats"] = Field(default="total_coliform_mcl", description="Why the assessment was required")
    due_date: str = Field(default="", description="Completion and submission deadline")
    conducted_date: str = Field(default="", description="Date conducted")
    conducted_by: str = Field(default="", description="Conductor")
    conductor_qualification: str = Field(default="", description="Conductor qualification")
    findings_summary: str = Field(default="", description="Findings narrative")
    sanitary_defects: List[SanitaryDefect] = Field(default_factory=list, description="Defects identified")
    submitted_to_state_date: Optional[str] = Field(default=None, description="Submission date")
    status: Literal["due", "completed", "submitted", "closed"] = Field(default="due", description="Assessment status")


class Violation(BaseModel):
    """An SDWIS-shaped violation."""
    violation_id: str = Field(..., description="PK, VIO-<year>-####")
    sdwis_violation_id: Optional[str] = Field(default=None, description="State-assigned SDWIS id")
    rule_code: RuleCode = Field(..., description="Rule violated")
    contaminant_code: Optional[ContaminantCode] = Field(default=None, description="Contaminant, nullable for TT/PN")
    violation_type_code: ViolationTypeCode = Field(..., description="SDWIS VIOLATION_TYPE_CODE")
    violation_category: ViolationCategory = Field(default="other", description="SDWIS category")
    health_based: bool = Field(default=False, description="Health-based when true")
    acute: bool = Field(default=False, description="Acute when true")
    pn_tier: str = Field(default="3", description="Public-notice tier")
    compliance_period_begin_date: str = Field(default="", description="Compliance period begin")
    compliance_period_end_date: str = Field(default="", description="Compliance period end")
    violation_begin_date: str = Field(default="", description="Date the violation began")
    detected_date: str = Field(default="", description="Date detected")
    source: Literal["self_identified", "state_issued"] = Field(default="self_identified", description="Who identified it")
    description: str = Field(default="", description="Narrative")
    exceedance_id: Optional[str] = Field(default=None, description="Linked exceedance")
    pn_required: bool = Field(default=False, description="Public notice required")
    pn_due_date: Optional[str] = Field(default=None, description="Public-notice deadline")
    pn_completed_date: Optional[str] = Field(default=None, description="Date the last required notice issued")
    pn_notice_ids: List[str] = Field(default_factory=list, description="Notices issued against this violation")
    repeat_due_date: Optional[str] = Field(default=None, description="Next three-month repeat due date")
    state_notified_date: Optional[str] = Field(default=None, description="24-hour state notification date")
    return_to_compliance_date: Optional[str] = Field(default=None, description="Return-to-compliance date")
    resolution_note: Optional[str] = Field(default=None, description="Resolution narrative")
    status: ViolationStatus = Field(default="open", description="Violation status")


class NoticeContent(BaseModel):
    """The required content blocks of a public notice."""
    headline: str = Field(default="", description="Headline")
    situation: str = Field(default="", description="Situation description")
    health_effects: str = Field(default="", description="Health effects language")
    actions_taken: str = Field(default="", description="Actions taken")
    what_customers_should_do: str = Field(default="", description="Customer actions")
    for_more_information: str = Field(default="", description="Contact information")
    required_language_included: bool = Field(default=False, description="Required standard language present")


class PublicNotice(BaseModel):
    """A Tier 1/2/3 notice or lead public education with its certification and repeat clocks."""
    notice_id: str = Field(..., description="PK, PN-<year>-####")
    notice_type: NoticeTypeCode = Field(..., description="Notice type")
    tier: Optional[Literal["1", "2", "3"]] = Field(default=None, description="Tier, null for lead public education")
    rule_code: RuleCode = Field(..., description="Rule the notice answers")
    contaminant_code: Optional[ContaminantCode] = Field(default=None, description="Contaminant")
    violation_id: Optional[str] = Field(default=None, description="FK to Violation")
    exceedance_id: Optional[str] = Field(default=None, description="FK to Exceedance")
    issued_date: str = Field(default="", description="Date issued")
    issued_by: str = Field(default="", description="Person who issued the notice")
    delivery_methods: List[str] = Field(default_factory=list, description="Delivery methods used")
    languages: List[str] = Field(default_factory=lambda: ["en"], description="Languages issued")
    content: NoticeContent = Field(default_factory=NoticeContent, description="Notice content")
    state_notified_date: Optional[str] = Field(default=None, description="State notification date")
    certification_due_date: Optional[str] = Field(default=None, description="issued_date + 10 days")
    certification_submitted_date: Optional[str] = Field(default=None, description="Certification date")
    certification_method: Optional[str] = Field(default=None, description="Certification method")
    submitted_to: List[str] = Field(default_factory=list, description="Certification recipients")
    repeat_due_date: Optional[str] = Field(default=None, description="Next three-month repeat")
    repeat_count: int = Field(default=0, ge=0, description="Repeat notices issued")
    last_repeat_date: Optional[str] = Field(default=None, description="Most recent repeat date")
    pn_late: bool = Field(default=False, description="Issued or certified after the statutory window")
    status: NoticeStatus = Field(default="issued", description="Notice status")


class NotificationLedger(BaseModel):
    """LCRR notification ledger for one service line."""
    identification_notice_date: Optional[str] = Field(default=None, description="Identification notice date")
    last_annual_notice_date: Optional[str] = Field(default=None, description="Last annual notice date")
    disturbance_notice_dates: List[str] = Field(default_factory=list, description="Disturbance notice dates")
    replacement_notice_date: Optional[str] = Field(default=None, description="Replacement notice date")


class ServiceLine(BaseModel):
    """A service line in the LCRR inventory."""
    service_line_id: str = Field(..., description="PK, SL-######")
    service_address_id: Optional[str] = Field(default=None, description="Read-only billing key")
    meter_id: Optional[str] = Field(default=None, description="Read-only field-services key")
    address_line1: str = Field(default="", description="Premise address")
    city: str = Field(default="", description="City")
    postal_code: str = Field(default="", description="Postal code")
    occupancy_type: Literal["residential", "commercial", "school", "childcare_facility", "other"] = Field(default="residential", description="Occupancy type")
    customer_name: str = Field(default="", description="Owner or occupant of record")
    utility_side_material_code: MaterialCode = Field(default="UNK", description="Utility-side material")
    customer_side_material_code: MaterialCode = Field(default="UNK", description="Customer-side material")
    lsl_status: LslStatus = Field(default="lead_status_unknown", description="LCRR classification")
    evidence_source: Optional[EvidenceSource] = Field(default=None, description="Evidence supporting the classification")
    evidence_date: Optional[str] = Field(default=None, description="Date the evidence was obtained")
    verified_by: Optional[str] = Field(default=None, description="Person who verified the classification")
    replacement_required: bool = Field(default=False, description="Replacement programme applies")
    replacement_scheduled_date: Optional[str] = Field(default=None, description="Planned replacement date")
    replacement_completed_date: Optional[str] = Field(default=None, description="Replacement completion date")
    replacement_method: Optional[Literal["full", "partial"]] = Field(default=None, description="Replacement method")
    cost_borne_by: Optional[str] = Field(default=None, description="Who bears the replacement cost")
    notification: NotificationLedger = Field(default_factory=NotificationLedger, description="Notification ledger")
    notes: Optional[str] = Field(default=None, description="Evidence note")
    status: Literal["active", "lead_replaced", "retired"] = Field(default="active", description="Line status")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 update timestamp")


class DetectedContaminant(BaseModel):
    """One contaminant row of the CCR detected-contaminant table."""
    contaminant_code: str = Field(default="", description="Contaminant code")
    contaminant_name: str = Field(default="", description="Contaminant name")
    rule_code: str = Field(default="", description="Rule")
    range_low: Optional[float] = Field(default=None, description="Lowest detected value")
    range_high: Optional[float] = Field(default=None, description="Highest detected value")
    unit: str = Field(default="mg/L", description="Unit")
    mcl: Optional[float] = Field(default=None, description="MCL")
    mclg: Optional[float] = Field(default=None, description="MCLG")
    mrdl: Optional[float] = Field(default=None, description="MRDL")
    al: Optional[float] = Field(default=None, description="Action level")
    typical_source: str = Field(default="", description="Typical source language")
    violation_flag: bool = Field(default=False, description="Violation in the report year")
    health_effects: str = Field(default="", description="Health-effects language")


class CCRViolationSummary(BaseModel):
    """One violation row of the CCR violation summary."""
    violation_id: str = Field(default="", description="Violation id")
    violation_type_code: str = Field(default="", description="Violation type")
    contaminant_code: Optional[str] = Field(default=None, description="Contaminant")
    detected_date: str = Field(default="", description="Detection date")


class SpecialStatements(BaseModel):
    """Mandatory CCR special statements."""
    lead_statement: str = Field(default="If present, elevated levels of lead can cause serious health problems, especially for pregnant women and young children.", description="Lead statement")
    arsenic_statement: str = Field(default="While your drinking water meets the EPA standard for arsenic, it does contain low levels of arsenic.", description="Arsenic statement")
    nitrate_statement: str = Field(default="Nitrate in drinking water at levels above 10 ppm is a health risk for infants of less than six months of age.", description="Nitrate statement")
    fluoride_statement: str = Field(default="Some people who drink water containing fluoride in excess of the MCL over many years could get bone disease.", description="Fluoride statement")


class ConsumerConfidenceReport(BaseModel):
    """The annual CCR with its July 1 delivery and October 1 certification clocks."""
    ccr_id: str = Field(..., description="PK, CCR-<report_year>")
    pws_id: str = Field(default="PA1460055", description="System covered")
    report_year: int = Field(..., ge=1990, description="Calendar year covered")
    delivery_due_date: str = Field(default="", description="July 1 of report_year + 1")
    certification_due_date: str = Field(default="", description="October 1 of report_year + 1")
    detected_contaminants: List[DetectedContaminant] = Field(default_factory=list, description="Detected-contaminant table")
    violations_summary: List[CCRViolationSummary] = Field(default_factory=list, description="Violation summary")
    special_statements: SpecialStatements = Field(default_factory=SpecialStatements, description="Mandatory statements")
    delivery_methods: List[str] = Field(default_factory=list, description="Delivery methods used")
    delivered_date: Optional[str] = Field(default=None, description="Delivery date")
    posted_online_date: Optional[str] = Field(default=None, description="Online posting date")
    copies_available_upon_request: bool = Field(default=True, description="Paper copies available")
    certification_submitted_date: Optional[str] = Field(default=None, description="Certification date")
    certified_to: List[str] = Field(default_factory=list, description="Certification recipients")
    status: Literal["not_started", "generated", "delivered", "certified"] = Field(default="not_started", description="CCR status")


class StateReport(BaseModel):
    """A periodic report filed with the primacy agency."""
    report_id: str = Field(..., description="PK, RPT-<year>-####")
    report_type: str = Field(..., description="Report type code")
    rule_code: ReportRuleCode = Field(..., description="Rule the report belongs to")
    period_begin_date: str = Field(default="", description="Reporting period begin")
    period_end_date: str = Field(default="", description="Reporting period end")
    due_date: str = Field(default="", description="Due date")
    submitted_date: Optional[str] = Field(default=None, description="Date filed")
    submission_method: Optional[str] = Field(default=None, description="Submission method")
    acknowledgement_reference: Optional[str] = Field(default=None, description="Portal acknowledgement")
    notes: Optional[str] = Field(default=None, description="Submission note")
    status: Literal["due", "submitted_on_time", "submitted_late"] = Field(default="due", description="Submission status")
    result_ids_used: List[str] = Field(default_factory=list, description="Lab results the submitted report is based on")
    result_values_used: Dict[str, Union[float, str]] = Field(default_factory=dict, description="Value or text of each result used, keyed by result id")


# --------------------------------------------------------------------------------------
# Default fixture
# --------------------------------------------------------------------------------------
def _site(site_id, code, name, stype, purposes, group=None, tier=None, sl=None, status="active",
          approval="2021-07-14", addr="", pc="17801", lat=None, lon=None):
    return SamplingSite(
        site_id=site_id, site_code=code, site_name=name, site_type=stype,
        monitoring_purposes=purposes, coliform_rotation_group=group, lcr_tier=tier,
        service_line_id=sl, status=status,
        state_approval_date=approval if status == "active" else None,
        address_line1=addr, city="Riverton", state="PA", postal_code=pc,
        latitude=lat, longitude=lon,
        created_at="2021-07-14T09:00:00-04:00", updated_at="2026-05-01T09:00:00-04:00")


def _seed_sites() -> Dict[str, SamplingSite]:
    rows = [
        _site("SS-0001", "RT-0001", "Maple Ave & 3rd St hydrant", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "A", addr="Maple Ave & 3rd St",
              lat=40.8641, lon=-76.7922),
        _site("SS-0002", "RT-0002", "Chestnut St standpipe", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "B", addr="Chestnut St",
              lat=40.8663, lon=-76.7884),
        _site("SS-0003", "RT-0003", "Riverside Park fountain tap", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "C", addr="Riverside Park",
              lat=40.8620, lon=-76.7991),
        _site("SS-0004", "RT-0004", "Oak Grove Ave hydrant", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "D", addr="Oak Grove Ave",
              lat=40.8702, lon=-76.7810),
        _site("SS-0005", "RT-0005", "Elm St & 5th Ave tap", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "A", addr="Elm St & 5th Ave",
              lat=40.8678, lon=-76.7943),
        _site("SS-0006", "RT-0006", "Willow Creek Rd tap", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "B", addr="Willow Creek Rd",
              lat=40.8588, lon=-76.7802),
        _site("SS-0007", "EP-01", "Cedar Creek plant entry point", "entry_point",
              ["chlorine_residual", "turbidity", "nitrate", "lead", "copper"], addr="100 Water Works Rd",
              lat=40.8595, lon=-76.8020),
        _site("SS-0008", "DBP-01", "North Zone DBP site", "distribution",
              ["tthm", "haa5", "chlorine_residual"], addr="North Zone pump station",
              lat=40.8790, lon=-76.7850),
        _site("SS-0009", "DBP-02", "South Zone DBP site", "distribution",
              ["tthm", "haa5", "chlorine_residual"], addr="South Zone pump station",
              lat=40.8520, lon=-76.7870),
        _site("SS-0010", "DBP-03", "East Zone DBP site", "distribution",
              ["tthm", "haa5", "chlorine_residual"], addr="East Zone pump station",
              lat=40.8630, lon=-76.7720),
        _site("SS-0011", "DBP-04", "West Zone DBP site", "commercial",
              ["tthm", "haa5", "chlorine_residual"], addr="West Zone pump station",
              lat=40.8690, lon=-76.8080),
        _site("SS-0012", "LCR-0131", "1247 Birch Ln kitchen tap", "residential_tap",
              ["lead", "copper"], tier="1", sl="SL-000123", addr="1247 Birch Ln",
              lat=40.8655, lon=-76.7905),
        _site("SS-0013", "LCR-0132", "88 Spruce St kitchen tap", "residential_tap",
              ["lead", "copper"], tier="2", sl="SL-000124", addr="88 Spruce St",
              lat=40.8612, lon=-76.7930),
        _site("SS-0014", "LCR-0133", "410 Pine St kitchen tap", "residential_tap",
              ["lead", "copper"], tier="3", sl="SL-000125", addr="410 Pine St",
              lat=40.8681, lon=-76.7990),
        _site("SS-0015", "RT-0007", "Birch Ln hydrant", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "C", addr="Birch Ln",
              lat=40.8650, lon=-76.7910),
        _site("SS-0016", "RT-0008", "Spruce St standpipe", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "D", addr="Spruce St",
              lat=40.8608, lon=-76.7935),
        _site("SS-0017", "RT-0009", "Cedar Ridge School tap", "school_or_childcare",
              ["total_coliform", "e_coli", "chlorine_residual"], "A", status="pending_state_approval",
              addr="5 Cedar Ridge Rd", lat=40.8715, lon=-76.7760),
        _site("SS-0018", "RT-0010", "Walnut St & 2nd Ave tap", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "B", addr="Walnut St & 2nd Ave",
              lat=40.8668, lon=-76.7962),
        _site("SS-0019", "RT-0011", "Hillside Ave hydrant", "distribution",
              ["total_coliform", "e_coli", "chlorine_residual"], "C", addr="Hillside Ave",
              lat=40.8730, lon=-76.7890),
    ]
    return {s.site_id: s for s in rows}


def _seed_service_lines() -> Dict[str, ServiceLine]:
    rows = [
        ServiceLine(service_line_id="SL-000123", service_address_id="SA-4471", meter_id="MTR-887123",
                    address_line1="1247 Birch Ln", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="R. Alvarez",
                    utility_side_material_code="LEAD", customer_side_material_code="COPPER",
                    lsl_status="lead", evidence_source="visual_inspection", evidence_date="2026-04-02",
                    verified_by="D. Whitfield", replacement_required=True,
                    replacement_scheduled_date="2026-09-15", cost_borne_by="utility",
                    notification=NotificationLedger(identification_notice_date="2026-04-28"),
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2026-04-28T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000124", service_address_id="SA-4488", meter_id="MTR-887140",
                    address_line1="88 Spruce St", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="K. Osei",
                    utility_side_material_code="LEAD", customer_side_material_code="GALV",
                    lsl_status="lead", evidence_source="records_review", evidence_date="2026-04-02",
                    verified_by="D. Whitfield", replacement_required=True,
                    notification=NotificationLedger(identification_notice_date="2026-04-28"),
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2026-04-28T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000125", service_address_id="SA-4502", meter_id="MTR-887155",
                    address_line1="410 Pine St", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="L. Ferraro",
                    utility_side_material_code="UNK", customer_side_material_code="UNK",
                    lsl_status="lead_status_unknown",
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2024-04-11T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000456", service_address_id="SA-5510", meter_id="MTR-889001",
                    address_line1="512 Cedar Ridge Rd", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="M. Delgado",
                    utility_side_material_code="UNK", customer_side_material_code="UNK",
                    lsl_status="lead_status_unknown",
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2024-04-11T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000457", service_address_id="SA-5522", meter_id="MTR-889020",
                    address_line1="91 Walnut St", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="T. Brennan",
                    utility_side_material_code="LEAD", customer_side_material_code="COPPER",
                    lsl_status="lead", evidence_source="excavated", evidence_date="2026-05-12",
                    verified_by="D. Whitfield", replacement_required=True,
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2026-05-12T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000458", service_address_id="SA-5530", meter_id="MTR-889031",
                    address_line1="12 Hillside Ave", city="Riverton", postal_code="17801",
                    occupancy_type="residential", customer_name="J. Iyer",
                    utility_side_material_code="COPPER", customer_side_material_code="COPPER",
                    lsl_status="non_lead", evidence_source="records_review", evidence_date="2025-10-01",
                    verified_by="D. Whitfield",
                    notification=NotificationLedger(last_annual_notice_date="2026-02-10"),
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2025-10-01T09:00:00-04:00"),
        ServiceLine(service_line_id="SL-000459", service_address_id="SA-5541", meter_id="MTR-889044",
                    address_line1="Cedar Ridge School", city="Riverton", postal_code="17801",
                    occupancy_type="school", customer_name="Cedar Ridge School District",
                    utility_side_material_code="PLASTIC", customer_side_material_code="COPPER",
                    lsl_status="non_lead", evidence_source="visual_inspection", evidence_date="2025-11-04",
                    verified_by="D. Whitfield",
                    notification=NotificationLedger(last_annual_notice_date="2026-01-15"),
                    created_at="2024-04-11T09:00:00-04:00", updated_at="2025-11-04T09:00:00-04:00"),
    ]
    return {r.service_line_id: r for r in rows}


def _seed_samples() -> Dict[str, SampleCollection]:
    rows = []

    def add(sample_id, site_id, rule, suite, stype, purpose, cdate=None, ctime=None,
            status="resulted", lab="LAB-PA-014", planned=None, window=None, collector=None,
            received=None, trigger=None, position=None, shipped=None, due=None,
            field=None, notes=None):
        rows.append(SampleCollection(
            sample_id=sample_id, site_id=site_id, rule_code=rule, analysis_suite=suite,
            sample_type=stype, purpose=purpose, collection_date=cdate, collection_time=ctime,
            collected_by=collector, collector_certification_number=None,
            due_by=due, trigger_sample_id=trigger, repeat_position=position, status=status,
            shipped_date=shipped, lab_id=lab if status in ("in_transit", "received_by_lab", "resulted") else None,
            lab_received_datetime=received, planned_collection_date=planned,
            planned_time_window=window, assigned_collector=collector,
            field_measurements=field or FieldMeasurements(),
            created_at="2026-01-02T08:00:00-04:00", updated_at="2026-05-20T08:00:00-04:00",
            notes=notes))

    # RTCR May 2026 routine samples
    add("SC-2026-000001", "SS-0001", "RTCR", ["TC", "EC", "CL2F"], "routine", "routine_monitoring",
        "2026-05-04", "09:10", collector="OP-101", received="2026-05-04T13:20:00-04:00")
    add("SC-2026-000002", "SS-0002", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2026-05-20", "07:45", collector="OP-101", received="2026-05-20T09:15:00-04:00")
    add("SC-2026-000003", "SS-0003", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2026-05-06", "08:30", collector="OP-104", received="2026-05-06T12:05:00-04:00")
    add("SC-2026-000004", "SS-0004", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2026-05-19", "09:15", collector="OP-103", received="2026-05-19T11:40:00-04:00")
    add("SC-2026-000005", "SS-0005", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2026-05-20", "06:50", status="received_by_lab", collector="OP-103",
        received="2026-05-20T08:30:00-04:00")
    add("SC-2026-000006", "SS-0006", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        status="planned", collector="OP-103", planned="2026-05-22", window="08:00-11:00")
    add("SC-2026-000007", "SS-0015", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2026-05-18", "10:05", status="collected", collector="OP-104")
    add("SC-2026-000008", "SS-0016", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        status="planned", collector="OP-101", planned="2026-05-26", window="07:00-10:00")
    add("SC-2026-000009", "SS-0018", "RTCR", ["TC", "EC"], "duplicate", "routine_monitoring",
        "2026-05-04", "09:20", collector="OP-101", received="2026-05-04T13:20:00-04:00")

    # LCR 2026 H1 period samples
    add("SC-2026-000010", "SS-0012", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-02-10", "07:00", collector="OP-103", lab="LAB-PA-027", received="2026-02-10T15:00:00-04:00")
    add("SC-2026-000011", "SS-0013", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-02-11", "07:05", collector="OP-103", lab="LAB-PA-027", received="2026-02-11T15:00:00-04:00")
    add("SC-2026-000012", "SS-0014", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-02-12", "07:10", collector="OP-103", lab="LAB-PA-027", received="2026-02-12T15:00:00-04:00")
    add("SC-2026-000013", "SS-0012", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-03-04", "07:00", collector="OP-103", lab="LAB-PA-027", received="2026-03-04T15:00:00-04:00")
    add("SC-2026-000014", "SS-0013", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-03-05", "07:05", collector="OP-103", lab="LAB-PA-027", received="2026-03-05T15:00:00-04:00")
    add("SC-2026-000015", "SS-0014", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2026-03-06", "07:10", collector="OP-103", lab="LAB-PA-027", received="2026-03-06T15:00:00-04:00")

    # DBPR Q2 2026
    add("SC-2026-000016", "SS-0008", "DBPR", ["TTHM", "HAA5"], "routine", "routine_monitoring",
        "2026-04-14", "08:00", collector="OP-105", lab="LAB-PA-031", received="2026-04-14T16:00:00-04:00")
    add("SC-2026-000017", "SS-0009", "DBPR", ["TTHM", "HAA5"], "routine", "routine_monitoring",
        "2026-04-14", "09:00", collector="OP-105", lab="LAB-PA-031", received="2026-04-14T16:00:00-04:00")
    add("SC-2026-000018", "SS-0010", "DBPR", ["TTHM", "HAA5"], "routine", "routine_monitoring",
        "2026-04-15", "08:00", collector="OP-105", lab="LAB-PA-031", received="2026-04-15T16:00:00-04:00")
    add("SC-2026-000019", "SS-0011", "DBPR", ["TTHM", "HAA5"], "routine", "routine_monitoring",
        "2026-04-15", "10:00", collector="OP-105", lab="LAB-PA-031", received="2026-04-15T16:00:00-04:00")

    # SWTR + nitrate at the entry point, May 2026
    field = FieldMeasurements(chlorine_residual_mg_l=0.78, ph=7.6, water_temperature_c=14.2,
                              ambient_temperature_c=19.5)
    add("SC-2026-000020", "SS-0007", "SWTR", ["CL2F", "TURB"], "routine", "routine_monitoring",
        "2026-05-06", "07:30", collector="OP-101", field=field)
    add("SC-2026-000021", "SS-0007", "SWTR", ["CL2F", "TURB"], "routine", "routine_monitoring",
        "2026-05-13", "07:30", collector="OP-101", field=field)
    add("SC-2026-000022", "SS-0007", "SWTR", ["CL2F"], "routine", "routine_monitoring",
        "2026-05-19", "07:30", collector="OP-101", field=field)
    add("SC-2026-000023", "SS-0007", "NITRATE", ["NO3"], "routine", "routine_monitoring",
        "2026-05-06", "07:45", collector="OP-101", lab="LAB-PA-014")

    # 2024 monitoring data used to build the 2024 Consumer Confidence Report
    add("SC-2024-000001", "SS-0012", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2024-02-10", "07:00", collector="OP-101", lab="LAB-PA-027", received="2024-02-10T15:00:00-05:00")
    add("SC-2024-000002", "SS-0013", "LCR", ["PB", "CU"], "routine", "routine_monitoring",
        "2024-02-11", "07:05", collector="OP-101", lab="LAB-PA-027", received="2024-02-11T15:00:00-05:00")
    add("SC-2024-000003", "SS-0001", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2024-05-06", "09:00", collector="OP-104", received="2024-05-06T13:00:00-04:00")
    add("SC-2024-000004", "SS-0002", "RTCR", ["TC", "EC"], "routine", "routine_monitoring",
        "2024-05-07", "09:00", collector="OP-104", received="2024-05-07T13:00:00-04:00")
    add("SC-2024-000005", "SS-0008", "DBPR", ["TTHM", "HAA5"], "routine", "routine_monitoring",
        "2024-04-14", "08:00", collector="OP-105", lab="LAB-PA-031", received="2024-04-14T16:00:00-04:00")
    return {r.sample_id: r for r in rows}


def _res(result_id, sample_id, lab, num, code, method, value, unit, text=None,
         qualifier=None, analysis=None, received=None, flags=None, status="final"):
    return LabResult(result_id=result_id, sample_id=sample_id, lab_id=lab, lab_sample_number=num,
                     contaminant_code=code, analytical_method_code=method, result_value=value,
                     result_text=text, unit=unit, qualifier=qualifier, analysis_date=analysis or "",
                     received_date=received or "", result_status=status,
                     compliance_flags=flags or [], created_at="2024-01-02T08:00:00-04:00")


def _seed_results() -> Dict[str, LabResult]:
    rows = [
        # RTCR May 2026
        _res("LR-2026-000001", "SC-2026-000001", "LAB-PA-014", "RIV-26-10001", "TC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2026-05-05", "2026-05-05", ["within_limit"]),
        _res("LR-2026-000002", "SC-2026-000001", "LAB-PA-014", "RIV-26-10001", "EC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2026-05-05", "2026-05-05", ["within_limit"]),
        _res("LR-2026-000003", "SC-2026-000003", "LAB-PA-014", "RIV-26-10003", "TC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2026-05-07", "2026-05-07", ["within_limit"]),
        _res("LR-2026-000004", "SC-2026-000004", "LAB-PA-042", "RIV-26-10004", "TC", "SM_9223B", 23.0,
             "MPN/100mL", "Present", "detected", "2026-05-19", "2026-05-19", ["triggers_repeat_sampling"]),
        _res("LR-2026-000005", "SC-2026-000004", "LAB-PA-042", "RIV-26-10004", "EC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2026-05-19", "2026-05-19", []),
        _res("LR-2026-000006", "SC-2026-000002", "LAB-PA-042", "RIV-26-10006", "TC", "SM_9223B", 41.0,
             "MPN/100mL", "Present", "detected", "2026-05-20", "2026-05-20",
             ["acute_mcl_trigger", "triggers_repeat_sampling", "single_sample_above_mcl"]),
        _res("LR-2026-000007", "SC-2026-000002", "LAB-PA-042", "RIV-26-10006", "EC", "SM_9223B", 12.0,
             "MPN/100mL", "Present", "detected", "2026-05-20", "2026-05-20",
             ["acute_mcl_trigger", "triggers_repeat_sampling", "single_sample_above_mcl"]),
        _res("LR-2026-000008", "SC-2026-000009", "LAB-PA-014", "RIV-26-10009", "TC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2026-05-05", "2026-05-05", []),
        # LCR 2026 H1
        _res("LR-2026-000010", "SC-2026-000010", "LAB-PA-027", "CAS-26-2010", "PB", "EPA_200.8", 0.004,
             "mg/L", None, "detected", "2026-02-17", "2026-02-17", ["within_limit"]),
        _res("LR-2026-000011", "SC-2026-000011", "LAB-PA-027", "CAS-26-2011", "PB", "EPA_200.8", 0.002,
             "mg/L", None, "detected", "2026-02-18", "2026-02-18", ["within_limit"]),
        _res("LR-2026-000012", "SC-2026-000012", "LAB-PA-027", "CAS-26-2012", "PB", "EPA_200.8", 0.017,
             "mg/L", None, "detected", "2026-02-19", "2026-02-19", ["above_action_level"]),
        _res("LR-2026-000013", "SC-2026-000013", "LAB-PA-027", "CAS-26-2013", "PB", "EPA_200.8", 0.021,
             "mg/L", None, "detected", "2026-03-11", "2026-03-11", ["above_action_level"]),
        _res("LR-2026-000014", "SC-2026-000014", "LAB-PA-027", "CAS-26-2014", "PB", "EPA_200.8", 0.006,
             "mg/L", None, "detected", "2026-03-12", "2026-03-12", ["within_limit"]),
        _res("LR-2026-000015", "SC-2026-000015", "LAB-PA-027", "CAS-26-2015", "PB", "EPA_200.8", 0.011,
             "mg/L", None, "detected", "2026-03-13", "2026-03-13", ["within_limit"]),
        _res("LR-2026-000016", "SC-2026-000010", "LAB-PA-027", "CAS-26-2010", "CU", "EPA_200.8", 0.06,
             "mg/L", None, "detected", "2026-02-17", "2026-02-17", ["within_limit"]),
        # DBPR Q2 2026
        _res("LR-2026-000020", "SC-2026-000016", "LAB-PA-031", "DVW-26-3021", "TTHM", "EPA_524.2", 0.041,
             "mg/L", None, "detected", "2026-04-22", "2026-04-22", ["within_limit"]),
        _res("LR-2026-000021", "SC-2026-000016", "LAB-PA-031", "DVW-26-3021", "HAA5", "EPA_552.3", 0.022,
             "mg/L", None, "detected", "2026-04-22", "2026-04-22", ["within_limit"]),
        _res("LR-2026-000022", "SC-2026-000017", "LAB-PA-031", "DVW-26-3022", "TTHM", "EPA_524.2", 0.038,
             "mg/L", None, "detected", "2026-04-22", "2026-04-22", ["within_limit"]),
        _res("LR-2026-000023", "SC-2026-000018", "LAB-PA-031", "DVW-26-3023", "TTHM", "EPA_524.2", 0.052,
             "mg/L", None, "detected", "2026-04-23", "2026-04-23", ["within_limit"]),
        _res("LR-2026-000024", "SC-2026-000019", "LAB-PA-031", "DVW-26-3024", "TTHM", "EPA_524.2", 0.033,
             "mg/L", None, "detected", "2026-04-23", "2026-04-23", ["within_limit"]),
        # SWTR residual + turbidity + nitrate
        _res("LR-2026-000030", "SC-2026-000020", "LAB-PA-027", "CAS-26-3030", "CL2F", "SM_4500_CL_G", 0.78,
             "mg/L", None, "detected", "2026-05-06", "2026-05-06", ["within_limit"]),
        _res("LR-2026-000031", "SC-2026-000020", "LAB-PA-014", "RIV-26-1030", "TURB", "SM_2130_B", 0.09,
             "NTU", None, "detected", "2026-05-06", "2026-05-06", ["within_limit"]),
        _res("LR-2026-000032", "SC-2026-000021", "LAB-PA-027", "CAS-26-3032", "CL2F", "SM_4500_CL_G", 0.81,
             "mg/L", None, "detected", "2026-05-13", "2026-05-13", ["within_limit"]),
        _res("LR-2026-000033", "SC-2026-000022", "LAB-PA-027", "CAS-26-3033", "CL2F", "SM_4500_CL_G", 0.15,
             "mg/L", None, "detected", "2026-05-19", "2026-05-19", ["distribution_residual_below_minimum"]),
        _res("LR-2026-000034", "SC-2026-000023", "LAB-PA-014", "RIV-26-1034", "NO3", "EPA_300.0", 2.1,
             "mg/L", None, "detected", "2026-05-08", "2026-05-08", ["within_limit"]),
        # 2024 CCR data
        _res("LR-2024-000001", "SC-2024-000001", "LAB-PA-027", "CAS-24-1001", "PB", "EPA_200.8", 0.008,
             "mg/L", None, "detected", "2024-02-17", "2024-02-17", ["within_limit"]),
        _res("LR-2024-000002", "SC-2024-000001", "LAB-PA-027", "CAS-24-1001", "CU", "EPA_200.8", 0.06,
             "mg/L", None, "detected", "2024-02-17", "2024-02-17", ["within_limit"]),
        _res("LR-2024-000003", "SC-2024-000002", "LAB-PA-027", "CAS-24-1002", "PB", "EPA_200.8", 0.005,
             "mg/L", None, "detected", "2024-02-18", "2024-02-18", ["within_limit"]),
        _res("LR-2024-000004", "SC-2024-000003", "LAB-PA-014", "RIV-24-2001", "TC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2024-05-07", "2024-05-07", ["within_limit"]),
        _res("LR-2024-000005", "SC-2024-000004", "LAB-PA-014", "RIV-24-2002", "TC", "SM_9223B", 0.0,
             "MPN/100mL", "Absent", "ND", "2024-05-08", "2024-05-08", ["within_limit"]),
        _res("LR-2024-000006", "SC-2024-000005", "LAB-PA-031", "DVW-24-3001", "TTHM", "EPA_524.2", 0.045,
             "mg/L", None, "detected", "2024-04-22", "2024-04-22", ["within_limit"]),
    ]
    return {r.result_id: r for r in rows}


def _obligation(num, otype, desc, due, basis, status="open", completed=None):
    return Obligation(obligation_id=f"OBL-{num:04d}", obligation_type=otype, description=desc,
                      due_date=due, statutory_basis=basis, status=status, completed_date=completed)


def _seed_exceedances() -> Dict[str, Exceedance]:
    exc1 = Exceedance(
        exceedance_id="EXC-2026-0001", rule_code="RTCR", contaminant_code="EC", exceedance_type="mcl",
        determination_id=None, period_begin_date="2026-05-01", period_end_date="2026-05-31",
        site_id="SS-0002", detected_date="2026-05-20", value=12.0, threshold_value=0.0,
        unit="MPN/100mL", health_based=True, acute=True, pn_tier="1", status="open",
        obligations=[
            _obligation(1, "repeat_sampling", "Collect three repeat samples within 24 hours",
                        "2026-05-21", "40 CFR 141.857"),
            _obligation(2, "state_notification_24h", "Notify PA DEP within 24 hours",
                        "2026-05-21", "40 CFR 141.31(d)"),
            _obligation(3, "public_notice_tier_1", "Issue a Tier 1 public notice within 24 hours",
                        "2026-05-21", "40 CFR 141.202"),
            _obligation(4, "coliform_assessment_level_1", "Complete and submit a coliform assessment",
                        "2026-06-19", "40 CFR 141.858"),
        ],
        created_at="2026-05-20T09:15:00-04:00", updated_at="2026-05-20T09:15:00-04:00")
    exc2 = Exceedance(
        exceedance_id="EXC-2026-0002", rule_code="RTCR", contaminant_code="TC",
        exceedance_type="mcl", determination_id="CD-2026-04-RTCR-TC",
        period_begin_date="2026-04-01", period_end_date="2026-04-30", site_id=None,
        detected_date="2026-04-30", value=5.6, threshold_value=5.0, unit="%",
        health_based=True, acute=False, pn_tier="2", status="obligations_in_progress",
        obligations=[
            _obligation(5, "coliform_assessment_level_1", "Complete and submit a Level 1 assessment",
                        "2026-05-30", "40 CFR 141.858(b)", status="completed", completed="2026-05-05"),
            _obligation(6, "public_notice_tier_2", "Issue a Tier 2 public notice within 30 days",
                        "2026-05-30", "40 CFR 141.203"),
        ],
        created_at="2026-04-30T16:00:00-04:00", updated_at="2026-05-05T09:00:00-04:00")
    return {e.exceedance_id: e for e in (exc1, exc2)}


def _seed_assessments() -> Dict[str, ColiformAssessment]:
    asm = ColiformAssessment(
        assessment_id="ASM-2026-0001", assessment_type="level_1", rule_code="RTCR",
        trigger_exceedance_id="EXC-2026-0002", trigger_reason="total_coliform_mcl",
        due_date="2026-05-30", conducted_date="2026-05-05", conducted_by="D. Whitfield",
        conductor_qualification="PA-DEP Class A system personnel",
        findings_summary="Distribution residual loss in the south zone after a main break.",
        sanitary_defects=[
            SanitaryDefect(defect_id="DEF-2026-0001", description="Low residual after main break repair",
                           location="SS-0003", defect_type="treatment_deficiency", significant=True,
                           corrective_action_plan="Increase booster dosing and flush the main",
                           due_date="2026-08-03", status="open"),
            SanitaryDefect(defect_id="DEF-2026-0002", description="Storage tank hatch gasket degraded",
                           location="Chestnut St standpipe", defect_type="storage_tank_intrusion",
                           significant=False, corrective_action_plan="Replace the hatch gasket",
                           due_date="2026-08-03", status="open"),
        ],
        submitted_to_state_date="2026-05-06", status="submitted")
    return {asm.assessment_id: asm}


def _seed_violations() -> Dict[str, Violation]:
    v1 = Violation(
        violation_id="VIO-2026-0001", rule_code="RTCR", contaminant_code=None,
        violation_type_code="OTH", violation_category="other", health_based=False, acute=False,
        pn_tier="3", compliance_period_begin_date="2026-04-01", compliance_period_end_date="2026-04-30",
        violation_begin_date="2026-04-01", detected_date="2026-04-30", source="self_identified",
        description="Operating records for the April 2026 filtration run were incomplete.",
        pn_required=False, status="open")
    v2 = Violation(
        violation_id="VIO-2026-0002", rule_code="SWTR", contaminant_code="CL2F",
        violation_type_code="TT", violation_category="health_based", health_based=True, acute=False,
        pn_tier="2", compliance_period_begin_date="2026-04-01", compliance_period_end_date="2026-04-30",
        violation_begin_date="2026-04-01", detected_date="2026-04-30", source="state_issued",
        description="Distribution residual below 0.2 mg/L in more than 5% of April measurements.",
        pn_required=True, pn_due_date="2026-05-30", pn_notice_ids=["PN-2026-0001"],
        repeat_due_date="2026-08-15", status="pn_pending")
    return {v.violation_id: v for v in (v1, v2)}


def _seed_notices() -> Dict[str, PublicNotice]:
    n1 = PublicNotice(
        notice_id="PN-2026-0001", notice_type="tier_2", tier="2", rule_code="SWTR",
        contaminant_code="CL2F", violation_id="VIO-2026-0002", issued_date="2026-05-15",
        issued_by="D. Whitfield", delivery_methods=["newspaper", "website", "direct_mail"],
        languages=["en"], status="issued",
        content=NoticeContent(headline="WATER QUALITY NOTICE",
                              situation="Distribution residual fell below the minimum in April 2026.",
                              health_effects="Inadequate disinfection can allow microbial contamination.",
                              actions_taken="Booster chlorination and distribution flushing were increased.",
                              what_customers_should_do="Customers with severely compromised immune systems should consult their doctor.",
                              for_more_information="Riverton Water Department, (555) 555-0134",
                              required_language_included=True),
        state_notified_date="2026-05-15", certification_due_date="2026-05-25",
        repeat_due_date="2026-08-15")
    return {n1.notice_id: n1}


def _seed_ccrs() -> Dict[str, ConsumerConfidenceReport]:
    ccr = ConsumerConfidenceReport(
        ccr_id="CCR-2025", pws_id="PA1460055", report_year=2025,
        delivery_due_date="2026-07-01", certification_due_date="2026-10-01",
        detected_contaminants=[
            DetectedContaminant(contaminant_code="PB", contaminant_name="Lead", rule_code="LCR",
                                range_low=0.0, range_high=0.019, unit="mg/L", mcl=None, mclg=0.0,
                                al=0.015, typical_source="Corrosion of household plumbing systems",
                                violation_flag=False,
                                health_effects="Infants and children who drink water containing lead in excess of the action level could experience delays in their physical or mental development."),
            DetectedContaminant(contaminant_code="TTHM", contaminant_name="Total trihalomethanes",
                                rule_code="DBPR", range_low=0.031, range_high=0.061, unit="mg/L",
                                mcl=0.080, mclg=0.0,
                                typical_source="By-product of drinking-water chlorination",
                                violation_flag=True,
                                health_effects="Some people who drink water containing trihalomethanes in excess of the MCL over many years may experience problems with their liver, kidneys, or central nervous systems."),
        ],
        violations_summary=[CCRViolationSummary(violation_id="VIO-2025-0003",
                                                violation_type_code="MCL",
                                                contaminant_code="TTHM",
                                                detected_date="2025-09-30")],
        status="generated")
    return {ccr.ccr_id: ccr}


class DrinkingWaterComplianceScenario(BaseModel):
    """Complete DrinkingWaterComplianceDesk state."""
    current_time: str = Field(default="2026-05-20T09:15:00-04:00", description="Desk clock as an ISO-8601 string")
    desk: DeskProfile = Field(default_factory=DeskProfile, description="Regulatory identity record")
    reference: ReferenceData = Field(default_factory=ReferenceData, description="Read-only coded tables")
    sampling_sites: Dict[str, SamplingSite] = Field(default_factory=_seed_sites, description="Sampling sites keyed by site id")
    samples: Dict[str, SampleCollection] = Field(default_factory=_seed_samples, description="Sample collections keyed by sample id")
    results: Dict[str, LabResult] = Field(default_factory=_seed_results, description="Laboratory results keyed by result id")
    determinations: Dict[str, ComplianceDetermination] = Field(default_factory=dict, description="Compliance determinations keyed by determination id")
    exceedances: Dict[str, Exceedance] = Field(default_factory=_seed_exceedances, description="Exceedances keyed by exceedance id")
    assessments: Dict[str, ColiformAssessment] = Field(default_factory=_seed_assessments, description="Coliform assessments keyed by assessment id")
    violations: Dict[str, Violation] = Field(default_factory=_seed_violations, description="Violations keyed by violation id")
    public_notices: Dict[str, PublicNotice] = Field(default_factory=_seed_notices, description="Public notices keyed by notice id")
    service_lines: Dict[str, ServiceLine] = Field(default_factory=_seed_service_lines, description="Service lines keyed by service line id")
    ccrs: Dict[str, ConsumerConfidenceReport] = Field(default_factory=_seed_ccrs, description="Consumer Confidence Reports keyed by ccr id")
    state_reports: Dict[str, StateReport] = Field(default_factory=dict, description="State reports keyed by report id")
    site_seq: int = Field(default=20, ge=0, description="Next sampling-site sequence number")
    sample_seq: int = Field(default=24, ge=0, description="Next sample sequence number")
    result_seq: int = Field(default=40, ge=0, description="Next lab-result sequence number")
    exceedance_seq: int = Field(default=3, ge=0, description="Next exceedance sequence number")
    assessment_seq: int = Field(default=2, ge=0, description="Next assessment sequence number")
    violation_seq: int = Field(default=3, ge=0, description="Next violation sequence number")
    notice_seq: int = Field(default=2, ge=0, description="Next public-notice sequence number")
    service_line_seq: int = Field(default=460, ge=0, description="Next service-line sequence number")
    report_seq: int = Field(default=1, ge=0, description="Next state-report sequence number")
    defect_seq: int = Field(default=3, ge=0, description="Next sanitary-defect sequence number")
    obligation_seq: int = Field(default=7, ge=0, description="Next obligation sequence number")


DATABASE_SCHEMA = [
    Contaminant, MonitoringRequirement, ObligationRule, PublicNoticeTierRule, ViolationTypeRef,
    Laboratory, Operator, AnalyticalMethod, InvalidationReason, DeliveryMethodRef, SampleTypeRef,
    StateReportingRequirement, ReferenceData, PrimacyAgency, OperatorInCharge, DeskProfile,
    SamplingSite, FieldMeasurements, InvalidationBlock, SampleCollection, LabResult, Obligation,
    ComplianceDetermination, Exceedance, SanitaryDefect, ColiformAssessment, Violation,
    NoticeContent, PublicNotice, NotificationLedger, ServiceLine, DetectedContaminant,
    CCRViolationSummary, SpecialStatements, ConsumerConfidenceReport, StateReport,
    DrinkingWaterComplianceScenario,
]

AUTHORING_POLICY = {
    "seed": [
        "/desk/population_served", "/desk/service_connections", "/desk/last_survey_date",
        "/desk/primacy_agency", "/desk/operator_in_charge",
        "/sampling_sites", "/samples", "/results", "/determinations", "/exceedances",
        "/assessments", "/violations", "/public_notices", "/service_lines", "/ccrs",
        "/state_reports", "/site_seq", "/sample_seq", "/result_seq", "/exceedance_seq",
        "/assessment_seq", "/violation_seq", "/notice_seq", "/service_line_seq",
        "/report_seq", "/defect_seq", "/obligation_seq",
    ],
    "advance": ["/results", "/violations"],
    "protected": ["/desk/desk_id", "/desk/pws_id", "/desk/system_type_code", "/desk/primary_source_type"],
    "collections": {
        "/sampling_sites": {"key": "site_id", "counter": "/site_seq", "counter_prefix": "SS-"},
        "/samples": {"key": "sample_id", "counter": "/sample_seq", "counter_pattern": r"^SC-\d{4}-(\d+)$"},
        "/results": {"key": "result_id", "counter": "/result_seq", "counter_pattern": r"^LR-\d{4}-(\d+)$"},
        "/exceedances": {"key": "exceedance_id", "counter": "/exceedance_seq", "counter_pattern": r"^EXC-\d{4}-(\d+)$"},
        "/assessments": {"key": "assessment_id", "counter": "/assessment_seq", "counter_pattern": r"^ASM-\d{4}-(\d+)$"},
        "/violations": {"key": "violation_id", "counter": "/violation_seq", "counter_pattern": r"^VIO-\d{4}-(\d+)$"},
        "/public_notices": {"key": "notice_id", "counter": "/notice_seq", "counter_pattern": r"^PN-\d{4}-(\d+)$"},
        "/service_lines": {"key": "service_line_id", "counter": "/service_line_seq", "counter_pattern": r"^SL-(\d+)$"},
        "/state_reports": {"key": "report_id", "counter": "/report_seq", "counter_pattern": r"^RPT-\d{4}-(\d+)$"},
        "/determinations": {"key": "determination_id"},
        "/ccrs": {"key": "ccr_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants that must hold for any author- or host-applied change."""
    desk = after.get("desk", {}) or {}
    if desk.get("pws_id") != "PA1460055":
        raise ValueError(
            "desk.pws_id must remain the immutable primacy identity 'PA1460055'; "
            f"got {desk.get('pws_id')!r}")

    sites = after.get("sampling_sites", {}) or {}
    samples = after.get("samples", {}) or {}
    results = after.get("results", {}) or {}
    exceedances = after.get("exceedances", {}) or {}
    service_lines = after.get("service_lines", {}) or {}
    violations = after.get("violations", {}) or {}

    for sid, site in sites.items():
        sl = site.get("service_line_id")
        if sl is not None and sl not in service_lines:
            raise ValueError(
                f"sampling site {sid}: service_line_id {sl!r} does not exist in /service_lines; "
                f"use one of {sorted(service_lines)[:5]}")

    for sid, sample in samples.items():
        if sample.get("site_id") not in sites:
            raise ValueError(
                f"sample {sid}: site_id {sample.get('site_id')!r} does not exist in /sampling_sites")
        trig = sample.get("trigger_sample_id")
        if trig is not None and trig not in samples:
            raise ValueError(f"sample {sid}: trigger_sample_id {trig!r} does not exist")

    for rid, result in results.items():
        if result.get("sample_id") not in samples:
            raise ValueError(
                f"lab result {rid}: sample_id {result.get('sample_id')!r} does not exist in /samples")

    for eid, exc in exceedances.items():
        vid = exc.get("violation_id")
        if vid is not None and vid not in violations:
            raise ValueError(f"exceedance {eid}: violation_id {vid!r} does not exist in /violations")

    if mode == "advance":
        for key in ("sampling_sites", "samples", "service_lines", "desk"):
            before_rows = before.get(key, {}) or {}
            after_rows = after.get(key, {}) or {}
            for k in before_rows:
                if k not in after_rows:
                    raise ValueError(f"advance mode may not remove {key}/{k} (committed history)")
        for rid, result in (after.get("results", {}) or {}).items():
            old = (before.get("results", {}) or {}).get(rid)
            if old is not None and old.get("result_status") == "final" and result != old:
                raise ValueError(
                    f"advance mode may not rewrite the final lab result {rid}; "
                    "author a new amended result instead")


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock; every deadline is derived from it at read time."""
    state["current_time"] = new_time
    return state


class DrinkingWaterComplianceDesk:
    """Safe Drinking Water Act compliance system of record for PWS PA1460055."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DrinkingWaterComplianceScenario(**config)

    # ------------------------------------------------------------------ helpers
    def _today(self) -> date:
        dt = self._parse_dt(self.config.current_time)
        return dt.date() if dt is not None else date(2026, 5, 20)

    def _parse_date(self, value: Optional[str]) -> Optional[date]:
        if value is None:
            return None
        try:
            return date.fromisoformat(str(value).strip())
        except Exception:
            return None

    def _parse_dt(self, value: Optional[str]) -> Optional[datetime]:
        if value is None:
            return None
        try:
            dt = datetime.fromisoformat(str(value).strip())
        except Exception:
            return None
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt

    def _valid_time_window(self, value: str) -> bool:
        """Accept 'HH:MM' or 'HH:MM-HH:MM' local time windows only."""
        segments = str(value).strip().split("-")
        if len(segments) not in (1, 2):
            return False
        for segment in segments:
            bits = segment.strip().split(":")
            if len(bits) != 2 or len(bits[0]) != 2 or len(bits[1]) != 2:
                return False
            if not bits[0].isdigit() or not bits[1].isdigit():
                return False
            if not (0 <= int(bits[0]) <= 23 and 0 <= int(bits[1]) <= 59):
                return False
        return True

    def _tz_suffix(self) -> str:
        try:
            dt = datetime.fromisoformat(str(self.config.current_time))
        except Exception:
            return ""
        if dt.tzinfo is None:
            return ""
        total = int(dt.utcoffset().total_seconds())
        sign = "+" if total >= 0 else "-"
        total = abs(total)
        return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"

    def _iso(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%S") + self._tz_suffix()

    def _month_end(self, d: date) -> date:
        if d.month == 12:
            return date(d.year, 12, 31)
        return date(d.year, d.month + 1, 1) - timedelta(days=1)

    def _period_for(self, rule: str, ref: date):
        if rule in ("RTCR", "SWTR"):
            return ref.replace(day=1), self._month_end(ref)
        if rule in ("DBPR", "NITRATE"):
            start_month = ((ref.month - 1) // 3) * 3 + 1
            return date(ref.year, start_month, 1), self._month_end(date(ref.year, start_month + 2, 1))
        if ref.month <= 6:
            return date(ref.year, 1, 1), date(ref.year, 6, 30)
        return date(ref.year, 7, 1), date(ref.year, 12, 31)

    def _period_tag(self, rule: str, begin: date, end: date) -> str:
        # A quarter and an annual window may start together; both boundaries identify the period.
        return f"{begin.isoformat()}_{end.isoformat()}"

    def _required_count(self, rule: str) -> int:
        pop = self.config.desk.population_served
        for row in self.config.reference.monitoring_requirements:
            if row.rule_code != rule:
                continue
            if row.population_min <= pop <= row.population_max:
                return row.required_count
        return 0

    def _contaminant(self, code: str) -> Optional[Contaminant]:
        for row in self.config.reference.contaminants:
            if row.contaminant_code == code:
                return row
        return None

    def _lab(self, lab_id: str) -> Optional[Laboratory]:
        for row in self.config.reference.laboratories:
            if row.lab_id == lab_id:
                return row
        return None

    def _operator(self, operator_id: str) -> Optional[Operator]:
        for row in self.config.reference.operators:
            if row.operator_id == operator_id:
                return row
        return None

    def _alloc(self, counter_name: str, pattern: str, taken) -> str:
        seq = getattr(self.config, counter_name)
        candidate = ""
        while True:
            candidate = pattern.format(seq)
            seq += 1
            if candidate not in taken:
                break
        setattr(self.config, counter_name, seq)
        return candidate

    def _new_sample_id(self) -> str:
        return self._alloc("sample_seq", f"SC-{self._today().year}-{{:06d}}", self.config.samples)

    def _new_result_id(self) -> str:
        return self._alloc("result_seq", f"LR-{self._today().year}-{{:06d}}", self.config.results)

    def _new_exceedance_id(self) -> str:
        return self._alloc("exceedance_seq", f"EXC-{self._today().year}-{{:04d}}", self.config.exceedances)

    def _new_assessment_id(self) -> str:
        return self._alloc("assessment_seq", f"ASM-{self._today().year}-{{:04d}}", self.config.assessments)

    def _new_violation_id(self) -> str:
        return self._alloc("violation_seq", f"VIO-{self._today().year}-{{:04d}}", self.config.violations)

    def _new_notice_id(self) -> str:
        return self._alloc("notice_seq", f"PN-{self._today().year}-{{:04d}}", self.config.public_notices)

    def _new_report_id(self) -> str:
        return self._alloc("report_seq", f"RPT-{self._today().year}-{{:04d}}", self.config.state_reports)

    def _new_defect_id(self) -> str:
        taken = {d.defect_id for a in self.config.assessments.values() for d in a.sanitary_defects}
        return self._alloc("defect_seq", f"DEF-{self._today().year}-{{:04d}}", taken)

    def _new_obligation_id(self) -> str:
        self.config.obligation_seq += 1
        return f"OBL-{self.config.obligation_seq:04d}"

    def _results_for(self, sample_id: str) -> List[LabResult]:
        return sorted((r for r in self.config.results.values() if r.sample_id == sample_id),
                      key=lambda r: r.result_id)

    def _drop_superseded(self, results: List[LabResult]) -> List[LabResult]:
        """Drop results replaced by a later amended result for the same sample and analyte."""
        latest: Dict[tuple, str] = {}
        for r in sorted(results, key=lambda x: x.result_id):
            if r.result_status == "amended":
                latest[(r.sample_id, r.contaminant_code)] = r.result_id
        return [r for r in results
                if latest.get((r.sample_id, r.contaminant_code), r.result_id) == r.result_id]

    def _final_results_for(self, sample_id: str) -> List[LabResult]:
        return self._drop_superseded(
            [r for r in self._results_for(sample_id) if r.result_status != "preliminary"])

    def _is_positive(self, result: LabResult) -> bool:
        if result.contaminant_code not in COLIFORM_CONTAMINANTS:
            return False
        if result.result_text == "Present":
            return True
        if result.result_text in ("Absent", "TNTC"):
            return False
        return (result.result_value or 0.0) > 0.0

    def _sample_positives(self, sample_id: str) -> int:
        return sum(1 for r in self._final_results_for(sample_id) if self._is_positive(r))

    def _results_summary(self, sample_id: str) -> str:
        rs = self._results_for(sample_id)
        if not rs:
            return "pending"
        parts = []
        for r in rs:
            if r.result_text:
                if r.result_value is not None:
                    parts.append(f"{r.contaminant_code} {r.result_text} ({r.result_value} {r.unit})")
                else:
                    parts.append(f"{r.contaminant_code} {r.result_text}")
            else:
                parts.append(f"{r.contaminant_code} {r.result_value} {r.unit}")
        return ", ".join(parts)

    def _date_in(self, sample: SampleCollection, begin: date, end: date) -> bool:
        d = self._parse_date(sample.collection_date or sample.planned_collection_date)
        if d is None:
            return False
        return begin <= d <= end

    def _counts_for_compliance(self, sample_type: str) -> bool:
        for row in self.config.reference.sample_types:
            if row.code == sample_type:
                return row.counts_for_compliance
        return sample_type not in NON_COMPLIANCE_SAMPLE_TYPES

    def _counts(self, rule: str, begin: date, end: date) -> dict:
        valid = sched = transit = lab = invalid = 0
        sites = set()
        for s in self.config.samples.values():
            if s.rule_code != rule or not self._date_in(s, begin, end):
                continue
            if s.status == "cancelled":
                continue
            if s.status == "invalidated":
                invalid += 1
                continue
            if s.status == "planned":
                sched += 1
                continue
            if not self._counts_for_compliance(s.sample_type):
                continue
            valid += 1
            sites.add(s.site_id)
            if s.status == "in_transit":
                transit += 1
            elif s.status == "received_by_lab":
                lab += 1
        return {"valid": valid, "scheduled": sched, "in_transit": transit,
                "at_lab": lab, "invalidated": invalid, "sites_used": sorted(sites)}

    def _open_repeat_windows(self) -> List[dict]:
        windows = []
        for s in sorted(self.config.samples.values(), key=lambda x: x.sample_id):
            if s.sample_type != "routine" or s.rule_code != "RTCR":
                continue
            if s.status in ("invalidated", "cancelled", "planned"):
                continue
            if self._sample_positives(s.sample_id) == 0:
                continue
            repeats = [r for r in self.config.samples.values()
                       if r.trigger_sample_id == s.sample_id and r.status != "cancelled"]
            pending = [r for r in repeats if r.status in ("planned", "collected")]
            if repeats and not pending:
                continue
            due = s.due_by
            if due is None:
                cdate = self._parse_date(s.collection_date)
                if cdate is not None:
                    due = self._iso(datetime.combine(cdate, datetime.min.time()) + timedelta(hours=24))
            windows.append({
                "sample_id": s.sample_id,
                "trigger_result_id": next((r.result_id for r in self._final_results_for(s.sample_id)
                                           if self._is_positive(r)), None),
                "due_by": due,
                "repeats_created": len(repeats),
                "status": "open",
            })
        return windows

    def _period_shortfall(self, rule: str, begin: date, end: date) -> Optional[dict]:
        counts = self._counts(rule, begin, end)
        required = self._required_count(rule)
        if counts["valid"] >= required:
            return None
        return {"rule_code": rule, "period_begin_date": begin.isoformat(),
                "period_end_date": end.isoformat(), "required_sample_count": required,
                "valid_sample_count": counts["valid"],
                "shortfall": required - counts["valid"]}

    def _site_record(self, site: SamplingSite) -> dict:
        d = site.model_dump()
        dated = [self._parse_date(s.collection_date) for s in self.config.samples.values()
                 if s.site_id == site.site_id and s.collection_date]
        dated = [x for x in dated if x is not None]
        year = self._today().year
        d["last_sampled_date"] = max(dated).isoformat() if dated else None
        d["samples_collected_ytd"] = sum(1 for x in dated if x.year == year)
        return d

    def _sample_record(self, sample: SampleCollection) -> dict:
        site = self.config.sampling_sites.get(sample.site_id)
        flags: List[str] = []
        for r in self._results_for(sample.sample_id):
            for f in r.compliance_flags:
                if f not in flags:
                    flags.append(f)
        return {
            "sample_id": sample.sample_id, "site_id": sample.site_id,
            "site_code": site.site_code if site else None,
            "rule_code": sample.rule_code, "sample_type": sample.sample_type,
            "purpose": sample.purpose, "status": sample.status,
            "collection_date": sample.collection_date, "collection_time": sample.collection_time,
            "lab_id": sample.lab_id, "results_summary": self._results_summary(sample.sample_id),
            "positives": self._sample_positives(sample.sample_id), "compliance_flags": flags,
            "trigger_sample_id": sample.trigger_sample_id,
        }

    def _sample_list_record(self, sample: SampleCollection) -> dict:
        """List-view row for one sample: identity, lifecycle and the ids of its lab results."""
        return {
            "sample_id": sample.sample_id, "site_id": sample.site_id,
            "rule_code": sample.rule_code, "sample_type": sample.sample_type,
            "purpose": sample.purpose, "status": sample.status,
            "collection_date": sample.collection_date, "collection_time": sample.collection_time,
            "lab_id": sample.lab_id,
            "result_ids": [r.result_id for r in self._results_for(sample.sample_id)],
            "trigger_sample_id": sample.trigger_sample_id,
        }

    def _sample_detail_record(self, sample: SampleCollection) -> dict:
        row = self._sample_record(sample)
        row.pop("results_summary", None)
        row.pop("positives", None)
        row.pop("compliance_flags", None)
        row.pop("site_code", None)
        row.pop("site_name", None)
        row["result_ids"] = [r.result_id for r in self._results_for(sample.sample_id)]
        row["collection_time"] = sample.collection_time
        row["analysis_suite"] = list(sample.analysis_suite)
        row["due_by"] = sample.due_by
        row["holding_time_deadline"] = sample.holding_time_deadline
        return row

    def _aggregated_flags(self, sample_id: str) -> List[str]:
        flags: List[str] = []
        for r in self._results_for(sample_id):
            for f in r.compliance_flags:
                if f not in flags:
                    flags.append(f)
        return flags

    def _page(self, rows: List[dict], limit, offset) -> dict:
        limit = 50 if limit is None else max(1, min(int(limit), 200))
        offset = 0 if offset is None else max(0, int(offset))
        total = len(rows)
        window = rows[offset:offset + limit]
        return {"data": window, "page": {"limit": limit, "offset": offset, "total": total,
                                         "has_more": offset + limit < total}}

    def _notification_due(self, line: ServiceLine, as_of: date) -> bool:
        ledger = line.notification
        year = as_of.year
        if line.lsl_status in ("lead", "galvanized_requiring_replacement"):
            if ledger.identification_notice_date is None:
                return True
            identified = self._parse_date(ledger.identification_notice_date)
            classified = self._parse_date(line.evidence_date)
            # A notice sent before the evidence date that established the current lead
            # classification (e.g. a prior unknown-status contact) does not satisfy the
            # identification duty created by that classification.
            if identified is not None and classified is not None and identified < classified:
                return True
            annual = self._parse_date(ledger.last_annual_notice_date)
            if annual is None or annual.year != year:
                return True
            if line.replacement_completed_date and ledger.replacement_notice_date is None:
                return True
            if line.replacement_scheduled_date and not line.replacement_completed_date \
                    and ledger.replacement_notice_date is None:
                return True
        elif line.lsl_status == "lead_status_unknown":
            annual = self._parse_date(ledger.last_annual_notice_date)
            if annual is None or annual.year != year:
                return True
        return False

    def _deadlines(self, as_of: date) -> List[dict]:
        out: List[dict] = []

        def add(did, category, rule, title, due, entity_type, entity_id, basis, priority,
                completed=False):
            d = self._parse_date(due)
            days = (d - as_of).days if d else None
            if completed:
                status = "completed"
            elif days is not None and days < 0:
                status = "overdue"
            elif days is not None and days <= 7:
                status = "due_soon"
            else:
                status = "open"
            out.append({"deadline_id": did, "category": category, "rule_code": rule,
                        "title": title, "due_date": due, "days_remaining": days,
                        "status": status, "related_entity_type": entity_type,
                        "related_entity_id": entity_id, "statutory_basis": basis,
                        "priority": priority})

        for exc in sorted(self.config.exceedances.values(), key=lambda e: e.exceedance_id):
            if exc.status in ("closed", "returned_to_compliance"):
                continue
            for ob in exc.obligations:
                cat = {"public_notice_tier_1": "public_notice", "public_notice_tier_2": "public_notice",
                       "public_notice_tier_3": "public_notice", "lead_public_education": "public_notice",
                       "coliform_assessment_level_1": "assessment",
                       "coliform_assessment_level_2": "assessment",
                       "corrective_action": "corrective_action",
                       "state_report": "reporting",
                       "state_notification_24h": "reporting",
                       "repeat_sampling": "sampling"}.get(ob.obligation_type, "reporting")
                add(f"DL-{exc.exceedance_id}-{ob.obligation_id}", cat, exc.rule_code,
                    f"{ob.obligation_type} for {exc.exceedance_id}", ob.due_date, "exceedance",
                    exc.exceedance_id, ob.statutory_basis,
                    "high" if exc.health_based else "medium",
                    completed=(ob.status == "completed"))

        for w in self._open_repeat_windows():
            add(f"DL-RTCR-REPEAT-{w['sample_id'][-6:]}", "sampling", "RTCR",
                f"Repeat samples for {w['sample_id']}",
                (w["due_by"] or "")[:10] or None, "sample_collection", w["sample_id"],
                "40 CFR 141.857", "high")

        for asm in sorted(self.config.assessments.values(), key=lambda a: a.assessment_id):
            if asm.status in ("submitted", "closed"):
                continue
            add(f"DL-ASM-{asm.assessment_id}", "assessment", "RTCR",
                f"{asm.assessment_type} assessment submission", asm.due_date, "assessment",
                asm.assessment_id, "40 CFR 141.858", "high")
            for defect in asm.sanitary_defects:
                if defect.status == "open":
                    add(f"DL-{defect.defect_id}", "corrective_action", "RTCR",
                        f"Correct sanitary defect {defect.defect_id} at {defect.location}",
                        defect.due_date, "sanitary_defect", defect.defect_id,
                        "40 CFR 141.858(b)(2)", "high" if defect.significant else "medium")

        for vio in sorted(self.config.violations.values(), key=lambda v: v.violation_id):
            if vio.status in ("closed",):
                continue
            if vio.pn_required and vio.pn_completed_date is None:
                add(f"DL-PN-{vio.violation_id}", "public_notice", vio.rule_code,
                    f"Tier {vio.pn_tier} public notice for {vio.violation_id}", vio.pn_due_date,
                    "violation", vio.violation_id, "40 CFR 141.202-141.204",
                    "high" if vio.pn_tier == "1" else ("medium" if vio.pn_tier == "2" else "low"))

        for notice in sorted(self.config.public_notices.values(), key=lambda n: n.notice_id):
            if notice.certification_submitted_date is None and notice.status != "closed":
                add(f"DL-CERT-{notice.notice_id}", "certification", notice.rule_code,
                    f"Certify public notice {notice.notice_id}", notice.certification_due_date,
                    "public_notice", notice.notice_id, "40 CFR 141.31(d)", "medium")

        for rule in ("RTCR", "SWTR", "NITRATE"):
            begin, end = self._period_for(rule, as_of)
            short = self._period_shortfall(rule, begin, end)
            if short:
                add(f"DL-{rule}-PERIOD-{end.isoformat()}", "monitoring", rule,
                    f"{rule} monitoring period ends", end.isoformat(), "period", rule,
                    "40 CFR 141.854-141.860", "high" if short["shortfall"] > 0 else "low")

        for rule, rtype in (("RTCR", "coliform_monthly_summary"),
                            ("SWTR", "swtr_monthly_operational_report"),
                            ("LCR", "lcr_monitoring_period_report"),
                            ("DBPR", "dbp_quarterly_results")):
            begin, end = self._period_for(rule, as_of)
            if end >= as_of:
                continue
            filed = [r for r in self.config.state_reports.values()
                     if r.report_type == rtype and r.period_end_date == end.isoformat()]
            due = (end + timedelta(days=10)).isoformat()
            add(f"DL-RPT-{rtype}-{end.isoformat()}", "reporting", rule,
                f"{rtype} for {begin.isoformat()}..{end.isoformat()}", due, "state_report", rtype,
                "40 CFR 141.31", "high", completed=bool(filed))

        latest_ccr = self._latest_ccr()
        if latest_ccr is not None and latest_ccr.status in ("generated", "delivered"):
            if latest_ccr.status == "generated":
                add(f"DL-{latest_ccr.ccr_id}-DELIVER", "ccr", "OTH",
                    f"Deliver {latest_ccr.ccr_id} to customers", latest_ccr.delivery_due_date,
                    "consumer_confidence_report", latest_ccr.ccr_id, "40 CFR 141.152", "medium")
            else:
                add(f"DL-{latest_ccr.ccr_id}-CERTIFY", "ccr", "OTH",
                    f"Certify {latest_ccr.ccr_id} to the state and EPA",
                    latest_ccr.certification_due_date, "consumer_confidence_report",
                    latest_ccr.ccr_id, "40 CFR 141.155", "medium")

        for line in sorted(self.config.service_lines.values(), key=lambda l: l.service_line_id):
            if self._notification_due(line, as_of):
                add(f"DL-LCRR-{line.service_line_id}", "service_line_notification", "LCR",
                    f"LCRR customer notification for {line.service_line_id}",
                    (as_of + timedelta(days=30)).isoformat(), "service_line",
                    line.service_line_id, "40 CFR 141.84", "medium")

        last_survey = self._parse_date(self.config.desk.last_survey_date)
        if last_survey is not None:
            next_survey = date(last_survey.year + 3, last_survey.month, last_survey.day)
            add("DL-SANITARY-SURVEY", "sanitary_survey", "OTH", "Next state sanitary survey",
                next_survey.isoformat(), "desk_profile", self.config.desk.desk_id,
                "40 CFR 141.21", "low")

        out.sort(key=lambda d: (d["due_date"] or "9999-99-99", d["deadline_id"]))
        return out

    def _latest_ccr(self) -> Optional[ConsumerConfidenceReport]:
        if not self.config.ccrs:
            return None
        return max(self.config.ccrs.values(), key=lambda c: c.report_year)

    def _open_obligations(self, exc: Exceedance) -> List[Obligation]:
        return [o for o in exc.obligations if o.status != "completed"]

    def _refresh_exceedance_status(self, exc: Exceedance) -> None:
        if exc.status in ("returned_to_compliance", "closed"):
            return
        open_obs = self._open_obligations(exc)
        exc.status = "open" if len(open_obs) == len(exc.obligations) else "obligations_in_progress"

    def _derive_tier(self, violation_type_code: str, contaminant_code: Optional[str]) -> str:
        """Derive the public-notice tier: non-health-based types are always Tier 3."""
        category = "other"
        for row in self.config.reference.violation_types:
            if row.code == violation_type_code:
                category = row.category
                break
        if category != "health_based":
            return "3"
        if contaminant_code is not None:
            cont = self._contaminant(contaminant_code)
            if cont is not None:
                return cont.pn_tier
        return {"TT": "2", "MCL": "2", "MRDL": "2"}.get(violation_type_code, "3")

    def _tier_window_days(self, tier: str) -> int:
        return {"1": 1, "2": 30, "3": 365}.get(tier, 365)

    def _add_months(self, d: date, months: int) -> date:
        month = d.month - 1 + months
        year = d.year + month // 12
        month = month % 12 + 1
        day = min(d.day, self._month_end(date(year, month, 1)).day)
        return date(year, month, day)

    def _make_violation(self, violation_type_code, rule_code, contaminant_code, period_begin,
                        period_end, violation_begin, detected, source, description,
                        exceedance_id=None, health_based=None, acute=None, tier=None,
                        sdwis_violation_id=None) -> Violation:
        ref_type = None
        for row in self.config.reference.violation_types:
            if row.code == violation_type_code:
                ref_type = row
                break
        if ref_type is None:
            raise ValueError(violation_type_code)
        category = ref_type.category
        cont = self._contaminant(contaminant_code) if contaminant_code else None
        hb = category == "health_based" if health_based is None else bool(health_based)
        ac = bool(cont.acute) if (cont is not None and acute is None) else bool(acute)
        pn_tier = tier if tier else self._derive_tier(violation_type_code, contaminant_code)
        detected_date = self._parse_date(detected) or self._today()
        due = detected_date + timedelta(days=self._tier_window_days(pn_tier))
        vid = self._new_violation_id()
        vio = Violation(
            violation_id=vid, sdwis_violation_id=sdwis_violation_id, rule_code=rule_code,
            contaminant_code=contaminant_code, violation_type_code=violation_type_code,
            violation_category=category, health_based=hb, acute=ac, pn_tier=pn_tier,
            compliance_period_begin_date=period_begin or "", compliance_period_end_date=period_end or "",
            violation_begin_date=violation_begin or "", detected_date=detected_date.isoformat(),
            source=source, description=description, exceedance_id=exceedance_id,
            pn_required=True, pn_due_date=due.isoformat(),
            repeat_due_date=self._add_months(detected_date, 3).isoformat(),
            status="pn_pending")
        self.config.violations[vid] = vio
        if exceedance_id and exceedance_id in self.config.exceedances:
            exc = self.config.exceedances[exceedance_id]
            if exc.violation_id is None:
                exc.violation_id = vid
            ob_type = f"public_notice_tier_{pn_tier}"
            exc.obligations.append(Obligation(
                obligation_id=self._new_obligation_id(), obligation_type=ob_type,
                description=f"Issue a Tier {pn_tier} public notice for {vid}",
                due_date=due.isoformat(),
                statutory_basis={"1": "40 CFR 141.202", "2": "40 CFR 141.203", "3": "40 CFR 141.204"}[pn_tier],
                status="open"))
            exc.updated_at = self.config.current_time
            self._refresh_exceedance_status(exc)
        return vio

    def _obligation(self, otype, description, due_date, basis) -> Obligation:
        return Obligation(obligation_id=self._new_obligation_id(), obligation_type=otype,
                          description=description, due_date=due_date, statutory_basis=basis,
                          status="open")

    def _create_exceedance(self, rule, contaminant, exc_type, determination_id, begin, end,
                           site_id, detected, value, threshold, unit, tier, acute, obligations):
        eid = self._new_exceedance_id()
        exc = Exceedance(
            exceedance_id=eid, rule_code=rule, contaminant_code=contaminant, exceedance_type=exc_type,
            determination_id=determination_id, period_begin_date=begin, period_end_date=end,
            site_id=site_id, detected_date=detected, value=value, threshold_value=threshold,
            unit=unit, health_based=True, acute=acute, pn_tier=tier, obligations=obligations,
            status="open", created_at=self.config.current_time, updated_at=self.config.current_time)
        self.config.exceedances[eid] = exc
        return exc

    def _exceedance_record(self, exc: Exceedance) -> dict:
        as_of = self._today()
        d = exc.model_dump()
        obs = []
        for ob in exc.obligations:
            row = ob.model_dump()
            due = self._parse_date(ob.due_date)
            row["days_remaining"] = (due - as_of).days if due else None
            obs.append(row)
        d["obligations"] = obs
        d["obligations_open"] = len(self._open_obligations(exc))
        return d

    def _violation_record(self, vio: Violation) -> dict:
        return vio.model_dump()

    def _notice_record(self, notice: PublicNotice, as_of: date) -> dict:
        d = notice.model_dump()
        due = self._parse_date(notice.certification_due_date)
        d["certification_days_remaining"] = (due - as_of).days if due else None
        return d

    def _period_status(self, rule: str, begin: date, end: date, as_of: date,
                       include_samples: bool) -> dict:
        counts = self._counts(rule, begin, end)
        required = self._required_count(rule)
        period_samples = [s for s in self.config.samples.values()
                          if s.rule_code == rule and self._date_in(s, begin, end)]
        period_samples.sort(key=lambda s: s.sample_id)
        positives = sum(1 for s in period_samples if self._sample_positives(s.sample_id) > 0)
        pct = round(positives / counts["valid"] * 100.0, 2) if counts["valid"] else 0.0

        result = {
            "rule_code": rule,
            "period_begin_date": begin.isoformat(),
            "period_end_date": end.isoformat(),
            "as_of_date": as_of.isoformat(),
            "days_remaining": (end - as_of).days,
            "required_sample_count": required,
            "valid_sample_count": counts["valid"],
            "scheduled_not_collected": counts["scheduled"],
            "in_transit_or_at_lab": counts["in_transit"] + counts["at_lab"],
            "invalidated_count": counts["invalidated"],
            "monitoring_status": "complete" if counts["valid"] >= required else "in_progress",
            "sites_used_this_period": len(counts["sites_used"]),
            "positive_samples": positives,
            "percent_positive_to_date": pct,
            "open_repeat_windows": [w for w in self._open_repeat_windows()
                                    if begin.isoformat() <= (w["due_by"] or "")[:10] <= end.isoformat()],
            "current_determination": None,
            "next_deadlines": [],
        }

        if rule == "RTCR":
            result["contaminant_group"] = "total_coliform_e_coli"
            if counts["valid"] >= 40:
                projected = pct > 5.0
                note = ("40 CFR 141.859: with >=40 routine samples per month, the MCL is violated "
                        "when routine+repeat positives exceed 5%.")
            else:
                projected = positives >= 2
                note = ("40 CFR 141.859: with fewer than 40 routine samples per month, two or more "
                        "positives in the month violate the MCL.")
            result["mcl_projection"] = {
                "method": "coliform_monthly_percent_positive", "positives": positives,
                "samples_counted": counts["valid"], "threshold_percent": 5.0,
                "projected_violation": projected, "note": note}

        dets = [d for d in self.config.determinations.values()
                if d.rule_code == rule and d.period_begin_date == begin.isoformat()
                and d.period_end_date == end.isoformat()]
        if dets:
            dets.sort(key=lambda d: d.determination_id)
            result["current_determination"] = dets[-1].model_dump()

        if end >= as_of:
            result["next_deadlines"].append({
                "title": f"{rule} monitoring period ends", "due_date": end.isoformat(),
                "statutory_basis": "40 CFR 141.854" if rule == "RTCR" else "40 CFR 141.31"})
        for rtype, rrule in (("coliform_monthly_summary", "RTCR"),
                             ("dbp_quarterly_results", "DBPR"),
                             ("lcr_monitoring_period_report", "LCR"),
                             ("swtr_monthly_operational_report", "SWTR")):
            if rrule == rule and end < as_of:
                result["next_deadlines"].append({
                    "title": f"{rtype} due to the primacy agency",
                    "due_date": (end + timedelta(days=10)).isoformat(),
                    "statutory_basis": "40 CFR 141.31"})

        if include_samples:
            result["samples"] = [s.sample_id for s in period_samples]
        return result

    # ------------------------------------------------------------------ 1 profile
    @tool
    def get_desk_profile(self) -> dict:
        """Return the desk clock, the PWS identity and every derived obligation summary.

        Returns:
            Dictionary with the fixed identity fields plus today, current_periods,
            ccr_status, sanitary_survey and service_line_inventory recomputed from state.
        """
        desk = self.config.desk
        as_of = self._today()
        out = desk.model_dump()
        out["today"] = as_of.isoformat()
        out["current_time"] = self.config.current_time

        periods = []
        for rule in ("RTCR", "LCR", "DBPR"):
            begin, end = self._period_for(rule, as_of)
            counts = self._counts(rule, begin, end)
            row = {"rule_code": rule, "period_begin_date": begin.isoformat(),
                   "period_end_date": end.isoformat()}
            if rule == "DBPR":
                row["required_site_count"] = self._required_count(rule)
            else:
                row["required_sample_count"] = self._required_count(rule)
            row["valid_sample_count"] = counts["valid"]
            if end >= as_of:
                row["days_remaining"] = (end - as_of).days
            periods.append(row)
        out["current_periods"] = periods

        ccr = self._latest_ccr()
        if ccr is None:
            out["ccr_status"] = {"ccr_id": None, "status": "not_started"}
        else:
            out["ccr_status"] = {
                "ccr_id": ccr.ccr_id, "report_year": ccr.report_year,
                "delivery_due_date": ccr.delivery_due_date,
                "certification_due_date": ccr.certification_due_date,
                "status": ccr.status, "delivered_date": ccr.delivered_date,
            }

        last = self._parse_date(desk.last_survey_date)
        next_due = date(last.year + 3, last.month, last.day) if last else None
        siginificant_open = sum(
            1 for a in self.config.assessments.values() for d in a.sanitary_defects
            if d.significant and d.status == "open")
        out["sanitary_survey"] = {
            "last_survey_date": desk.last_survey_date,
            "next_survey_due_date": next_due.isoformat() if next_due else None,
            "outstanding_significant_deficiencies": siginificant_open,
        }

        totals = {"lead": 0, "galvanized_requiring_replacement": 0, "non_lead": 0,
                  "lead_status_unknown": 0}
        for line in self.config.service_lines.values():
            totals[line.lsl_status] = totals.get(line.lsl_status, 0) + 1
        out["service_line_inventory"] = {
            "as_of_date": as_of.isoformat(),
            "total_service_lines": max(self.config.desk.service_connections, len(self.config.service_lines)),
            "lead": totals["lead"],
            "galvanized_requiring_replacement": totals["galvanized_requiring_replacement"],
            "non_lead": totals["non_lead"],
            "lead_status_unknown": totals["lead_status_unknown"],
            "annual_inventory_update_due": f"{as_of.year}-10-16",
            "annual_notice_cycle_last_completed": "2025-09-25",
        }
        return out

    # ------------------------------------------------------------------ 2 reference data
    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Return one coded reference table, or every table when none is named.

        Args:
            table: One of contaminants, monitoring_requirements, obligation_rules,
                public_notice_tiers, violation_types, laboratories, operators,
                analytical_methods, invalidation_reasons, delivery_methods, sample_types,
                state_reporting_requirements. Omit for all tables.

        Returns:
            Dictionary with the requested table name and its rows, or all tables.
        """
        ref = self.config.reference
        tables = {
            "contaminants": ref.contaminants,
            "monitoring_requirements": ref.monitoring_requirements,
            "obligation_rules": ref.obligation_rules,
            "public_notice_tiers": ref.public_notice_tiers,
            "violation_types": ref.violation_types,
            "laboratories": ref.laboratories,
            "operators": ref.operators,
            "analytical_methods": ref.analytical_methods,
            "invalidation_reasons": ref.invalidation_reasons,
            "delivery_methods": ref.delivery_methods,
            "sample_types": ref.sample_types,
            "state_reporting_requirements": ref.state_reporting_requirements,
        }
        if table is None:
            return {"table": "all", "tables": {k: [r.model_dump() for r in v] for k, v in tables.items()}}
        if table not in tables:
            return _err("UNKNOWN_REFERENCE_TABLE", f"No reference table named '{table}' exists.",
                        [{"field": "table", "value": table,
                          "constraint": "one of the 12 published reference tables"}],
                        "Call get_reference_data without table to list the available tables.")
        return {"table": table, "rows": [r.model_dump() for r in tables[table]]}

    # ------------------------------------------------------------------ 3 monitoring status
    @tool
    def get_monitoring_status(self, rule_code: Optional[str] = None,
                              period_begin_date: Optional[str] = None,
                              period_end_date: Optional[str] = None,
                              as_of_date: Optional[str] = None,
                              include_samples: bool = True) -> dict:
        """Report the per-rule period worklist: required, valid, in-transit and positive counts.

        Args:
            rule_code: RTCR | LCR | DBPR | SWTR | NITRATE; omit for every rule.
            period_begin_date: Compliance period begin; omit to use the current period.
            period_end_date: Compliance period end; omit to use the current period.
            as_of_date: Date the status is computed for; defaults to the desk clock date.
            include_samples: Include the period's sample ids in the response; call
                get_sample_collection to read an individual sample record.

        Returns:
            Dictionary with the per-rule status, or a data list when rule_code is omitted.
        """
        if rule_code is not None and rule_code not in RULES:
            return _err("RULE_NOT_FOUND", f"Rule code '{rule_code}' is not monitored by this desk.",
                        [{"field": "rule_code", "value": rule_code,
                          "constraint": "RTCR | LCR | DBPR | SWTR | NITRATE"}],
                        "Call get_reference_data with table=monitoring_requirements to see the supported rules.")
        as_of = self._parse_date(as_of_date) if as_of_date else self._today()
        if as_of is None:
            return _err("INVALID_DATE", f"as_of_date '{as_of_date}' is not a valid ISO-8601 date.")
        begin = self._parse_date(period_begin_date) if period_begin_date else None
        end = self._parse_date(period_end_date) if period_end_date else None

        rules = [rule_code] if rule_code else list(RULES)
        results = []
        for rule in rules:
            if (begin is None) != (end is None):
                return _err("INVALID_PERIOD",
                            "period_begin_date and period_end_date must be supplied together.")
            if begin is not None and end is not None:
                if end < begin:
                    return _err("INVALID_PERIOD", "period_end_date must not precede period_begin_date.")
                pbegin, pend = begin, end
            else:
                pbegin, pend = self._period_for(rule, as_of)
            results.append(self._period_status(rule, pbegin, pend, as_of, bool(include_samples)))
        if rule_code:
            return results[0]
        return {"data": results}

    # ------------------------------------------------------------------ 4 list sites
    @tool
    def list_sampling_sites(self, rule_code: Optional[str] = None, site_type: Optional[str] = None,
                            monitoring_purpose: Optional[str] = None, lcr_tier: Optional[str] = None,
                            status: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List the sampling-site roster with derived sampling history.

        Args:
            rule_code: Restrict to sites serving this rule.
            site_type: Restrict to a site type.
            monitoring_purpose: Restrict to sites serving this analysis.
            lcr_tier: Restrict to an LCR tier.
            status: Restrict to pending_state_approval | active | inactive.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated site records and a page block.
        """
        rows = []
        for site in sorted(self.config.sampling_sites.values(), key=lambda s: s.site_id):
            if rule_code is not None:
                if rule_code not in RULES:
                    return _err("RULE_NOT_FOUND", f"Rule code '{rule_code}' is not monitored by this desk.")
                if not set(site.monitoring_purposes) & set(RULE_PURPOSES[rule_code]):
                    continue
            if site_type is not None and site.site_type != site_type:
                continue
            if monitoring_purpose is not None and monitoring_purpose not in site.monitoring_purposes:
                continue
            if lcr_tier is not None and site.lcr_tier != lcr_tier:
                continue
            if status is not None and site.status != status:
                continue
            rows.append(self._site_record(site))
        return self._page(rows, limit, offset)

    # ------------------------------------------------------------------ 4b get site
    @tool
    def get_sampling_site(self, site_id: str) -> dict:
        """Return one sampling-site record from the state-approved roster.

        Args:
            site_id: The site id carried by a sample record, e.g. SS-0001.

        Returns:
            The sampling site record including site_id, site_code, site_name, site_type,
            monitoring_purposes, coliform rotation group, LCR tier, approval status and its
            derived last_sampled_date and samples_collected_ytd, or an error envelope when the
            site id is unknown.
        """
        site = self.config.sampling_sites.get(site_id)
        if site is None:
            return _err("SITE_NOT_FOUND", f"Sampling site {site_id} does not exist.",
                        [{"field": "site_id", "value": site_id}],
                        "Call list_sampling_sites to obtain a valid site id.")
        return self._site_record(site)

    # ------------------------------------------------------------------ 5 create site
    @tool
    def create_sampling_site(self, site_code: str, site_name: Optional[str] = None,
                             site_type: Optional[str] = None,
                             monitoring_purposes: Optional[List[str]] = None,
                             address_line1: Optional[str] = None, city: Optional[str] = None,
                             state: Optional[str] = None, postal_code: Optional[str] = None,
                             latitude: Optional[float] = None, longitude: Optional[float] = None,
                             premise_contact_name: Optional[str] = None,
                             premise_contact_phone: Optional[str] = None,
                             service_line_id: Optional[str] = None,
                             state_approval_reference: Optional[str] = None) -> dict:
        """Add a sampling point to the state-approved roster.

        Args:
            site_code: State-assigned unique code.
            site_name: Human label.
            site_type: SDWIS sample-point classification.
            monitoring_purposes: Non-empty list of analyses the site will serve.
            address_line1: Street address.
            city: City.
            state: Two-letter state.
            postal_code: Postal code.
            latitude: Latitude in -90..90.
            longitude: Longitude in -180..180.
            premise_contact_name: Contact for arranging first-draw taps.
            premise_contact_phone: Contact phone.
            service_line_id: Service-line id, required for LCR sites.
            state_approval_reference: State approval document; supplying it activates the site.

        Returns:
            The created site record, or an error envelope.
        """
        if not site_code:
            return _err("INVALID_REQUEST", "site_code is required.")
        if any(s.site_code == site_code for s in self.config.sampling_sites.values()):
            existing = next(s.site_id for s in self.config.sampling_sites.values() if s.site_code == site_code)
            return _err("SITE_CODE_DUPLICATE", f"Site code {site_code} is already assigned to {existing}.",
                        [{"field": "site_code", "value": site_code, "constraint": "unique"}],
                        "Choose a new state-assigned site code.")
        internal_types = ("distribution", "entry_point", "source_water", "treated_water_tap",
                          "residential_tap", "school_or_childcare", "storage_tank", "commercial")
        if site_type is None:
            site_type = "distribution"
        if site_type not in internal_types:
            return _err("INVALID_SITE_TYPE", f"site_type '{site_type}' is not a known sample-point classification.",
                        [{"field": "site_type", "value": site_type,
                          "constraint": " | ".join(internal_types)}])
        purposes = list(monitoring_purposes or [])
        if not purposes:
            return _err("INVALID_REQUEST", "monitoring_purposes must be a non-empty list.",
                        [{"field": "monitoring_purposes", "value": purposes,
                          "constraint": "non-empty"}])
        allowed = set(MonitoringPurpose.__args__)  # type: ignore[attr-defined]
        bad = [p for p in purposes if p not in allowed]
        if bad:
            return _err("INVALID_MONITORING_PURPOSE",
                        f"Unknown monitoring purpose(s): {', '.join(sorted(bad))}.",
                        [{"field": "monitoring_purposes", "value": p,
                          "constraint": " | ".join(sorted(allowed))} for p in sorted(bad)])
        if latitude is not None and not (-90.0 <= latitude <= 90.0):
            return _err("INVALID_COORDINATES", f"latitude {latitude} is outside -90..90.",
                        [{"field": "latitude", "value": latitude, "constraint": "-90..90"}])
        if longitude is not None and not (-180.0 <= longitude <= 180.0):
            return _err("INVALID_COORDINATES", f"longitude {longitude} is outside -180..180.",
                        [{"field": "longitude", "value": longitude, "constraint": "-180..180"}])
        if service_line_id is not None and service_line_id not in self.config.service_lines:
            return _err("SERVICE_LINE_NOT_FOUND", f"Service line {service_line_id} does not exist.",
                        [{"field": "service_line_id", "value": service_line_id}],
                        "Call list_service_lines to obtain a valid service-line id.")
        if service_line_id is not None and "lead" in purposes and "copper" in purposes:
            pass
        if service_line_id is not None and not set(purposes) & {"lead", "copper"}:
            return _err("INVALID_REQUEST",
                        "A service_line_id may only be set on a lead/copper monitoring site.")

        site_id = self._alloc("site_seq", "SS-{:04d}", self.config.sampling_sites)
        now = self.config.current_time
        if state_approval_reference:
            status_value = "active"
            approval_date = self._today().isoformat()
        else:
            status_value = "pending_state_approval"
            approval_date = None
        site = SamplingSite(
            site_id=site_id, site_code=site_code, site_name=site_name or "", site_type=site_type,
            monitoring_purposes=purposes, service_line_id=service_line_id,
            address_line1=address_line1 or "", city=city or "", state=state or "",
            postal_code=postal_code or "", latitude=latitude, longitude=longitude,
            premise_contact_name=premise_contact_name, premise_contact_phone=premise_contact_phone,
            status=status_value, state_approval_date=approval_date, created_at=now, updated_at=now)
        self.config.sampling_sites[site_id] = site
        return self._site_record(site)

    # ------------------------------------------------------------------ 6 update site
    @tool
    def update_sampling_site(self, site_id: str, site_name: Optional[str] = None,
                             monitoring_purposes: Optional[List[str]] = None,
                             coliform_rotation_group: Optional[str] = None,
                             lcr_tier: Optional[str] = None,
                             routine_frequency: Optional[str] = None,
                             status: Optional[str] = None,
                             state_approval_reference: Optional[str] = None,
                             notes: Optional[str] = None) -> dict:
        """Amend a site's tier, purposes, rotation group, cadence, name or status.

        Args:
            site_id: The site to amend.
            site_name: New label.
            monitoring_purposes: Replacement list of analyses.
            coliform_rotation_group: A-D, or 'none' to clear.
            lcr_tier: 1 | 2 | 3, or 'none' to clear.
            routine_frequency: monthly | quarterly | as_scheduled.
            status: pending_state_approval | active | inactive.
            state_approval_reference: State approval document, required to activate.
            notes: Internal note recorded with the amendment.

        Returns:
            The updated site record, or an error envelope.
        """
        site = self.config.sampling_sites.get(site_id)
        if site is None:
            return _err("SITE_NOT_FOUND", f"Sampling site {site_id} does not exist.",
                        [{"field": "site_id", "value": site_id}],
                        "Call list_sampling_sites to obtain a valid site id.")
        allowed = set(MonitoringPurpose.__args__)  # type: ignore[attr-defined]
        if monitoring_purposes is not None:
            if not monitoring_purposes:
                return _err("INVALID_REQUEST", "monitoring_purposes must be a non-empty list.")
            bad = [p for p in monitoring_purposes if p not in allowed]
            if bad:
                return _err("INVALID_MONITORING_PURPOSE",
                            f"Unknown monitoring purpose(s): {', '.join(sorted(bad))}.")
        if routine_frequency is not None and routine_frequency not in ("monthly", "quarterly", "as_scheduled"):
            return _err("INVALID_FREQUENCY", f"routine_frequency '{routine_frequency}' is not supported.")
        if status is not None and status not in ("pending_state_approval", "active", "inactive"):
            return _err("INVALID_STATUS", f"status '{status}' is not supported.")
        if coliform_rotation_group is not None and coliform_rotation_group not in ("A", "B", "C", "D", "none"):
            return _err("INVALID_ROTATION_GROUP", "coliform_rotation_group must be A, B, C, D or 'none'.")
        if lcr_tier is not None and lcr_tier not in ("1", "2", "3", "none"):
            return _err("INVALID_TIER", "lcr_tier must be 1, 2, 3 or 'none'.")

        new_tier = site.lcr_tier if lcr_tier is None else (None if lcr_tier == "none" else lcr_tier)
        if new_tier == "1":
            line = self.config.service_lines.get(site.service_line_id or "")
            if line is None:
                return _err("TIER1_REQUIRES_LEAD_SERVICE_LINE",
                            f"Site {site_id} cannot be Tier 1 without a linked lead service line.",
                            [{"field": "lcr_tier", "value": "1",
                              "constraint": "requires a linked service line with lsl_status in (lead, galvanized_requiring_replacement)"}],
                            "Reclassify the service line with record_service_line_material or select a different tier.")
            if line.lsl_status not in ("lead", "galvanized_requiring_replacement"):
                return _err("TIER1_REQUIRES_LEAD_SERVICE_LINE",
                            f"Site {site_id} cannot be Tier 1: its service line {line.service_line_id} is classified {line.lsl_status}.",
                            [{"field": "lcr_tier", "value": "1",
                              "constraint": "requires service line lsl_status in (lead, galvanized_requiring_replacement)"}],
                            "Reclassify the service line with record_service_line_material or select a different tier.")
        if status == "active" and site.status != "active" and not state_approval_reference:
            return _err("STATE_APPROVAL_REQUIRED",
                        f"Activating site {site_id} requires a state approval reference.",
                        [{"field": "state_approval_reference", "value": None,
                          "constraint": "required when status becomes active"}],
                        "Record the PA DEP approval reference for the new sampling point.")

        if site_name is not None:
            site.site_name = site_name
        if monitoring_purposes is not None:
            site.monitoring_purposes = list(monitoring_purposes)
        if coliform_rotation_group is not None:
            site.coliform_rotation_group = None if coliform_rotation_group == "none" else coliform_rotation_group
        if lcr_tier is not None:
            site.lcr_tier = new_tier
        if routine_frequency is not None:
            site.routine_frequency = routine_frequency
        if status is not None:
            site.status = status
            if status == "active" and site.state_approval_date is None:
                site.state_approval_date = self._today().isoformat()
        if notes is not None:
            site.notes = notes
        site.updated_at = self.config.current_time
        return self._site_record(site)

    # ------------------------------------------------------------------ 7 schedule sample
    @tool
    def schedule_sample_collection(self, site_id: str, rule_code: str,
                                   analysis_suite: Optional[List[str]] = None,
                                   sample_type: str = "routine",
                                   purpose: str = "routine_monitoring",
                                   planned_collection_date: Optional[str] = None,
                                   planned_time_window: Optional[str] = None,
                                   assigned_collector: Optional[str] = None,
                                   notes: Optional[str] = None) -> dict:
        """Plan a sample at an approved site and report its position in the period.

        Args:
            site_id: The site to sample.
            rule_code: RTCR | LCR | DBPR | SWTR | NITRATE.
            analysis_suite: Contaminant codes to request.
            sample_type: routine | repeat | confirmation | follow_up | split | duplicate |
                source_water | quality_control | special.
            purpose: Monitoring purpose code.
            planned_collection_date: Intended collection date.
            planned_time_window: Intended local time window.
            assigned_collector: Operator id from the roster.
            notes: Planning note.

        Returns:
            The planned sample with its period position, or an error envelope.
        """
        site = self.config.sampling_sites.get(site_id)
        if site is None:
            return _err("SITE_NOT_FOUND", f"Sampling site {site_id} does not exist.",
                        [{"field": "site_id", "value": site_id}],
                        "Call list_sampling_sites to obtain a valid site id.")
        if site.status != "active":
            return _err("SITE_NOT_ACTIVE",
                        f"Site {site_id} is {site.status}; only active sites may host compliance samples.",
                        [{"field": "site_id", "value": site_id, "constraint": "status must be active"}],
                        "Activate the site with update_sampling_site and a state approval reference.")
        if rule_code not in RULES:
            return _err("RULE_NOT_FOUND", f"Rule code '{rule_code}' is not monitored by this desk.")
        if not set(site.monitoring_purposes) & set(RULE_PURPOSES[rule_code]):
            return _err("RULE_NOT_APPLICABLE_TO_SITE",
                        f"Site {site_id} does not serve {rule_code}; its monitoring purposes are "
                        f"{', '.join(site.monitoring_purposes) or 'none'}.",
                        [{"field": "rule_code", "value": rule_code,
                          "constraint": f"site purposes must include one of {', '.join(RULE_PURPOSES[rule_code])}"}])
        if sample_type not in SampleTypeCode.__args__:  # type: ignore[attr-defined]
            return _err("INVALID_SAMPLE_TYPE", f"sample_type '{sample_type}' is not supported.")
        if purpose not in SamplePurpose.__args__:  # type: ignore[attr-defined]
            return _err("INVALID_PURPOSE", f"purpose '{purpose}' is not supported.")
        suite = list(analysis_suite or [])
        bad = [c for c in suite if c not in CONTAMINANT_CODES]
        if bad:
            return _err("INVALID_CONTAMINANT", f"Unknown contaminant code(s): {', '.join(sorted(bad))}.",
                        [{"field": "analysis_suite", "value": c} for c in sorted(bad)])
        if not suite:
            return _err("INVALID_REQUEST", "analysis_suite must be a non-empty list of contaminant codes.")
        if assigned_collector is not None:
            op = self._operator(assigned_collector)
            if op is None:
                return _err("COLLECTOR_NOT_FOUND", f"Operator {assigned_collector} is not on the roster.")
            expires = self._parse_date(op.expires_on)
            if expires is not None and expires < self._today():
                return _err("COLLECTOR_CERTIFICATION_EXPIRED",
                            f"Operator {op.operator_id} ({op.name}) certification {op.certification_number} "
                            f"expired {op.expires_on}.",
                            [{"field": "assigned_collector", "value": assigned_collector,
                              "constraint": "certification current at planning time"}])
        pdate = self._parse_date(planned_collection_date) if planned_collection_date else None
        if planned_collection_date and pdate is None:
            return _err("INVALID_DATE",
                        f"planned_collection_date '{planned_collection_date}' is not a valid ISO-8601 date, "
                        "e.g. 2026-05-22.",
                        [{"field": "planned_collection_date", "value": planned_collection_date,
                          "constraint": "valid ISO-8601 calendar date"}])
        if planned_time_window is not None and str(planned_time_window).strip() == "":
            planned_time_window = None
        if planned_time_window is not None and not self._valid_time_window(planned_time_window):
            return _err("INVALID_TIME_WINDOW",
                        f"planned_time_window '{planned_time_window}' is not a valid local time window.",
                        [{"field": "planned_time_window", "value": planned_time_window,
                          "constraint": "HH:MM or HH:MM-HH:MM"}],
                        "Supply a window such as '08:00-11:00'.")
        if pdate is None:
            pdate = self._today()
        begin, end = self._period_for(rule_code, pdate)
        if end < self._today():
            return _err("PERIOD_CLOSED",
                        f"The {rule_code} period {begin.isoformat()}..{end.isoformat()} has already closed.",
                        [{"field": "planned_collection_date", "value": planned_collection_date,
                          "constraint": f"must fall inside the open {rule_code} period"}],
                        "Plan the sample inside the current monitoring period.")

        if sample_type in ("routine", "special") and rule_code == "RTCR":
            month_begin, month_end = self._period_for("RTCR", pdate)
            for other in self.config.samples.values():
                if other.site_id != site_id or other.sample_type not in ("routine", "special"):
                    continue
                if other.rule_code != "RTCR" or other.status == "cancelled":
                    continue
                if not self._date_in(other, month_begin, month_end):
                    continue
                return _err("DUPLICATE_SITE_SAMPLE",
                            f"Site {site_id} already has a routine total-coliform sample in the "
                            f"{pdate.year:04d}-{pdate.month:02d} calendar month ({other.sample_id}).",
                            [{"field": "site_id", "value": site_id,
                              "constraint": "one routine coliform sample per site per calendar month without a state waiver"}],
                            "Rotate to another site in the same rotation group or obtain a state waiver.")

        sample_id = self._new_sample_id()
        now = self.config.current_time
        sample = SampleCollection(
            sample_id=sample_id, site_id=site_id, rule_code=rule_code, analysis_suite=suite,
            sample_type=sample_type, purpose=purpose, status="planned",
            planned_collection_date=pdate.isoformat(), planned_time_window=planned_time_window,
            assigned_collector=assigned_collector, notes=notes, created_at=now, updated_at=now)
        self.config.samples[sample_id] = sample
        counts = self._counts(rule_code, begin, end)
        required = self._required_count(rule_code)
        out = sample.model_dump()
        out["period_position"] = f"sample {counts['valid'] + counts['scheduled']} of {required} for {begin.year:04d}-{begin.month:02d}"
        return out

    # ------------------------------------------------------------------ 8 record collection
    @tool
    def record_sample_collection(self, sample_id: str, collection_date: str,
                                 collection_time: Optional[str] = None,
                                 collected_by: Optional[str] = None,
                                 collector_certification_number: Optional[str] = None,
                                 field_measurements: Optional[Dict[str, float]] = None,
                                 shipped_date: Optional[str] = None,
                                 lab_id: Optional[str] = None,
                                 lab_received_datetime: Optional[str] = None,
                                 notes: Optional[str] = None) -> dict:
        """Record the physical collection of a planned sample and start the holding clock.

        Args:
            sample_id: The planned sample.
            collection_date: Local collection date.
            collection_time: Local collection time.
            collected_by: Operator id from the roster.
            collector_certification_number: Certification number validated against the roster.
            field_measurements: Map with chlorine_residual_mg_l, ph, water_temperature_c,
                ambient_temperature_c.
            shipped_date: Date shipped to the laboratory.
            lab_id: Receiving laboratory id.
            lab_received_datetime: ISO-8601 laboratory receipt time.
            notes: Collection note.

        Returns:
            The updated sample, or an error envelope.
        """
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return _err("SAMPLE_NOT_FOUND", f"Sample {sample_id} does not exist.",
                        [{"field": "sample_id", "value": sample_id}],
                        "Call list_sample_collections to obtain a valid sample id.")
        if sample.status != "planned":
            return _err("SAMPLE_NOT_PLANNED",
                        f"Sample {sample_id} is in status '{sample.status}'; only planned samples may be collected.",
                        [{"field": "sample_id", "value": sample_id, "constraint": "status must be planned"}])
        cdate = self._parse_date(collection_date)
        if cdate is None:
            return _err("INVALID_DATE",
                        f"collection_date '{collection_date}' is not a valid ISO-8601 date, e.g. 2026-05-22.",
                        [{"field": "collection_date", "value": collection_date,
                          "constraint": "valid ISO-8601 calendar date"}])
        ctime = collection_time or "00:00"
        try:
            cdt = datetime.fromisoformat(f"{cdate.isoformat()}T{ctime}:00")
        except Exception:
            return _err("INVALID_TIME", f"collection_time '{collection_time}' is not a valid HH:MM time.",
                        [{"field": "collection_time", "value": collection_time,
                          "constraint": "HH:MM"}])
        if collected_by is not None:
            op = self._operator(collected_by)
            if op is None:
                return _err("COLLECTOR_NOT_FOUND", f"Operator {collected_by} is not on the roster.")
            expires = self._parse_date(op.expires_on)
            if expires is not None and expires < cdate:
                return _err("COLLECTOR_CERTIFICATION_EXPIRED",
                            f"Operator {op.operator_id} ({op.name}) certification {op.certification_number} "
                            f"expired {op.expires_on} and cannot be used for collections after that date.",
                            [{"field": "collected_by", "value": collected_by,
                              "constraint": "certification current at collection time"}],
                            "Assign a collector with a current certification, e.g. OP-101 or OP-103.")
            if collector_certification_number is not None \
                    and collector_certification_number != op.certification_number:
                return _err("CERTIFICATION_NUMBER_MISMATCH",
                            f"Certification number {collector_certification_number} does not belong to "
                            f"operator {op.operator_id} ({op.certification_number}).",
                            [{"field": "collector_certification_number",
                              "value": collector_certification_number,
                              "constraint": f"must equal {op.certification_number}"}])
        if lab_id is not None and self._lab(lab_id) is None:
            return _err("LAB_NOT_FOUND", f"Laboratory {lab_id} is not a certified contract lab.",
                        [{"field": "lab_id", "value": lab_id}],
                        "Call get_reference_data with table=laboratories for the lab ids.")

        is_coliform = sample.rule_code == "RTCR" or bool(set(sample.analysis_suite) & set(COLIFORM_CONTAMINANTS))
        deadline = cdt + timedelta(hours=30) if is_coliform else cdt + timedelta(hours=48)
        if lab_received_datetime is not None:
            received = self._parse_dt(lab_received_datetime)
            if received is None:
                return _err("INVALID_DATETIME",
                            f"lab_received_datetime '{lab_received_datetime}' is not a valid ISO-8601 timestamp.")
            if received > deadline:
                return _err("HOLDING_TIME_EXCEEDED",
                            f"Sample {sample_id} would be received by the laboratory after the "
                            f"{'30-hour coliform' if is_coliform else '48-hour'} holding window.",
                            [{"field": "lab_received_datetime", "value": lab_received_datetime,
                              "constraint": f"collection + {'30' if is_coliform else '48'} hours"}],
                            "Invalidate the sample with reason_code=holding_time_exceeded and collect a replacement.")

        sd = None
        if shipped_date is not None:
            sd = self._parse_date(shipped_date)
            if sd is None:
                return _err("INVALID_DATE",
                            f"shipped_date '{shipped_date}' is not a valid ISO-8601 date, e.g. 2026-05-22.",
                            [{"field": "shipped_date", "value": shipped_date,
                              "constraint": "valid ISO-8601 calendar date"}])

        fm = FieldMeasurements()
        if field_measurements:
            keys = set(FieldMeasurements.model_fields.keys())
            unknown = [k for k in field_measurements if k not in keys]
            if unknown:
                return _err("INVALID_FIELD_MEASUREMENT",
                            f"Unknown field measurement key(s): {', '.join(sorted(unknown))}.",
                            [{"field": k, "constraint": " | ".join(sorted(keys))} for k in sorted(unknown)])
            clean: Dict[str, Optional[float]] = {}
            for key, raw in field_measurements.items():
                if raw is None:
                    clean[key] = None
                    continue
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    return _err("INVALID_FIELD_MEASUREMENT",
                                f"field_measurements[{key}] value {raw!r} is not numeric.",
                                [{"field": key, "value": raw, "constraint": "number or null"}])
                clean[key] = float(raw)
            try:
                fm = FieldMeasurements(**clean)
            except Exception:
                return _err("INVALID_FIELD_MEASUREMENT",
                            "field_measurements could not be interpreted.",
                            [{"field": "field_measurements", "value": field_measurements}])

        sample.collection_date = cdate.isoformat()
        sample.collection_time = ctime
        sample.collected_by = collected_by
        sample.collector_certification_number = collector_certification_number
        sample.field_measurements = fm
        sample.holding_time_deadline = self._iso(deadline)
        sample.notes = notes if notes is not None else sample.notes
        if sd is not None:
            sample.shipped_date = sd.isoformat()
        if lab_id is not None:
            sample.lab_id = lab_id
        if lab_received_datetime is not None:
            sample.lab_received_datetime = lab_received_datetime
            sample.status = "received_by_lab"
        elif sample.shipped_date is not None:
            sample.status = "in_transit"
        else:
            sample.status = "collected"
        sample.updated_at = self.config.current_time
        return sample.model_dump()

    # ------------------------------------------------------------------ 9 record lab result
    @tool
    def record_lab_result(self, lab_id: str, received_date: str,
                          results: List[Dict[str, Union[str, float, bool, int, None]]],
                          lab_report_reference: Optional[str] = None) -> dict:
        """Ingest a laboratory report and open every obligation its results trigger.

        Args:
            lab_id: Reporting laboratory id.
            received_date: Date the desk received the report.
            results: List of result items, each with sample_id or lab_sample_number,
                contaminant_code, analytical_method_code, result_value, result_text, unit,
                qualifier, method_detection_limit, reporting_level, analysis_date,
                result_status, amendment_reason.
            lab_report_reference: Laboratory report or accession reference.

        Returns:
            The created results, each sample's new status and the side-effect block.
        """
        lab = self._lab(lab_id)
        if lab is None:
            return _err("LAB_NOT_FOUND", f"Laboratory {lab_id} is not a certified contract lab.",
                        [{"field": "lab_id", "value": lab_id}],
                        "Call get_reference_data with table=laboratories for the lab ids.")
        if not results:
            return _err("INVALID_REQUEST", "results must be a non-empty list.")
        rdate = self._parse_date(received_date)
        if rdate is None:
            return _err("INVALID_DATE", f"received_date '{received_date}' is not a valid ISO-8601 date.")

        planned = []
        for index, item in enumerate(results):
            if not isinstance(item, dict):
                return _err("INVALID_REQUEST", f"results[{index}] must be an object.")
            sample_id = item.get("sample_id")
            lab_number = item.get("lab_sample_number")
            if not sample_id and lab_number:
                match = [s for s in self.config.samples.values() if s.sample_id == lab_number]
                sample_id = match[0].sample_id if match else None
            sample = self.config.samples.get(sample_id) if sample_id else None
            if sample is None:
                return _err("SAMPLE_NOT_FOUND",
                            f"results[{index}]: sample {sample_id or lab_number!r} does not exist.",
                            [{"field": "sample_id", "value": sample_id}],
                            "Call list_sample_collections to obtain a valid sample id.")
            if sample.status not in ("collected", "in_transit", "received_by_lab"):
                return _err("SAMPLE_NOT_IN_RESULTABLE_STATE",
                            f"Sample {sample.sample_id} is in status '{sample.status}'; a result may only be "
                            "recorded against a collected, in_transit or received_by_lab sample.",
                            [{"field": "sample_id", "value": sample.sample_id,
                              "constraint": "collected | in_transit | received_by_lab"}])
            contaminant = item.get("contaminant_code")
            if contaminant not in CONTAMINANT_CODES:
                return _err("INVALID_CONTAMINANT",
                            f"results[{index}]: unknown contaminant code {contaminant!r}.",
                            [{"field": "contaminant_code", "value": contaminant}])
            if contaminant not in (lab.accredited_analytes or []):
                return _err("LAB_NOT_CERTIFIED_FOR_ANALYTE",
                            f"{lab.name} ({lab.lab_id}) is not accredited for {contaminant}.",
                            [{"field": "contaminant_code", "value": contaminant,
                              "constraint": f"lab accreditation: {', '.join(lab.accredited_analytes)}"}],
                            "Route the analyte to a laboratory accredited for it.")
            method = item.get("analytical_method_code")
            method_row = next((m for m in self.config.reference.analytical_methods
                               if m.method_code == method), None)
            if method_row is None:
                return _err("INVALID_METHOD",
                            f"results[{index}]: analytical method {method!r} is not on the method roster.",
                            [{"field": "analytical_method_code", "value": method}])
            unit = item.get("unit")
            if unit not in CONTAMINANT_UNITS[contaminant]:
                return _err("INVALID_UNIT_FOR_CONTAMINANT",
                            f"results[{index}]: unit {unit!r} is not valid for {contaminant}.",
                            [{"field": "unit", "value": unit,
                              "constraint": " | ".join(CONTAMINANT_UNITS[contaminant])}])
            text = item.get("result_text")
            if text is not None and text not in ("Present", "Absent", "TNTC"):
                return _err("INVALID_RESULT_TEXT", f"results[{index}]: result_text {text!r} is not supported.")
            value = item.get("result_value")
            if value is not None:
                try:
                    value = float(value)
                except Exception:
                    return _err("INVALID_RESULT_VALUE",
                                f"results[{index}]: result_value {item.get('result_value')!r} is not numeric.")
            if value is None and text is None:
                return _err("INVALID_REQUEST",
                            f"results[{index}]: supply result_value or result_text.")
            qualifier = item.get("qualifier")
            if qualifier is not None and qualifier not in ("ND", "detected", "estimated", "J"):
                return _err("INVALID_QUALIFIER",
                            f"results[{index}]: qualifier {qualifier!r} is not supported.",
                            [{"field": "qualifier", "value": qualifier,
                              "constraint": "ND | detected | estimated | J"}])
            analysis_date = item.get("analysis_date")
            if analysis_date:
                adate = self._parse_date(analysis_date)
                if adate is None:
                    return _err("INVALID_DATE",
                                f"results[{index}]: analysis_date {analysis_date!r} is not a valid "
                                "ISO-8601 date, e.g. 2026-05-22.",
                                [{"field": "analysis_date", "value": analysis_date,
                                  "constraint": "valid ISO-8601 calendar date"}])
                analysis_date = adate.isoformat()
            else:
                analysis_date = rdate.isoformat()
            limits: Dict[str, Optional[float]] = {}
            for limit_key in ("method_detection_limit", "reporting_level"):
                raw_limit = item.get(limit_key)
                if raw_limit is None:
                    limits[limit_key] = None
                    continue
                try:
                    limits[limit_key] = float(raw_limit)
                except Exception:
                    return _err("INVALID_RESULT_VALUE",
                                f"results[{index}]: {limit_key} {raw_limit!r} is not numeric.",
                                [{"field": limit_key, "value": raw_limit}])
            status = item.get("result_status") or "final"
            if status not in ("preliminary", "final", "amended"):
                return _err("INVALID_RESULT_STATUS", f"results[{index}]: result_status {status!r} is not supported.")
            if status == "amended" and not item.get("amendment_reason"):
                return _err("AMENDMENT_REASON_REQUIRED",
                            f"results[{index}]: amendment_reason is required for amended results.")
            for other in self.config.results.values():
                if other.sample_id == sample.sample_id and other.contaminant_code == contaminant:
                    return _err("DUPLICATE_ANALYTE_RESULT",
                                f"Sample {sample.sample_id} already has a {contaminant} result ({other.result_id}).",
                                [{"field": "contaminant_code", "value": contaminant,
                                  "constraint": "one result per analyte per sample"}])
            if any(p[0].sample_id == sample.sample_id and p[1] == contaminant for p in planned):
                return _err("DUPLICATE_ANALYTE_RESULT",
                            f"Sample {sample.sample_id} appears twice for analyte {contaminant} in this report.")
            if contaminant in COLIFORM_CONTAMINANTS and sample.lab_received_datetime:
                received = self._parse_dt(sample.lab_received_datetime)
                cdt = self._parse_dt(f"{sample.collection_date}T{sample.collection_time or '00:00'}:00") \
                    if sample.collection_date else None
                if received is not None and cdt is not None and received > cdt + timedelta(hours=30):
                    hours = (received - cdt).total_seconds() / 3600.0
                    return _err("HOLDING_TIME_EXCEEDED",
                                f"Total coliform sample {sample.sample_id} was received by the laboratory "
                                f"{hours:.0f} hours after collection; the 30-hour analysis window required by "
                                "40 CFR 141.854 was exceeded and the result cannot be used for compliance.",
                                [{"field": "lab_received_datetime", "value": sample.lab_received_datetime,
                                  "constraint": "collection_datetime + 30 hours"}],
                                "Invalidate the sample with reason_code=holding_time_exceeded and collect a replacement.")
            planned.append((sample, {
                "contaminant_code": contaminant, "analytical_method_code": method, "unit": unit,
                "result_value": value, "result_text": text,
                "qualifier": qualifier,
                "method_detection_limit": limits["method_detection_limit"],
                "reporting_level": limits["reporting_level"],
                "analysis_date": analysis_date,
                "result_status": status, "amendment_reason": item.get("amendment_reason"),
                "lab_sample_number": item.get("lab_sample_number") or lab_report_reference or "",
            }))

        created = []
        affected_samples: Dict[str, SampleCollection] = {}
        side_effects: List[dict] = []
        for sample, data in planned:
            flags = self._flags_for(data["contaminant_code"], data["result_value"], data["result_text"])
            result = LabResult(
                result_id=self._new_result_id(), sample_id=sample.sample_id, lab_id=lab_id,
                lab_sample_number=data["lab_sample_number"],
                contaminant_code=data["contaminant_code"],
                analytical_method_code=data["analytical_method_code"],
                result_value=data["result_value"], result_text=data["result_text"],
                unit=data["unit"], qualifier=data["qualifier"],
                method_detection_limit=data["method_detection_limit"],
                reporting_level=data["reporting_level"], analysis_date=data["analysis_date"],
                received_date=rdate.isoformat(), result_status=data["result_status"],
                amendment_reason=data["amendment_reason"], compliance_flags=flags,
                created_at=self.config.current_time)
            self.config.results[result.result_id] = result
            created.append(result)
            affected_samples[sample.sample_id] = sample
            side_effects.append(self._apply_result_side_effects(sample, result))

        for sample in affected_samples.values():
            sample.status = "resulted"
            sample.updated_at = self.config.current_time

        return {
            "results": [r.model_dump() for r in created],
            "sample_status": "resulted",
            "samples": {sid: s.status for sid, s in affected_samples.items()},
            "lab_report_reference": lab_report_reference,
            "side_effects": side_effects,
        }

    def _flags_for(self, contaminant: str, value: Optional[float],
                   text: Optional[str]) -> List[str]:
        flags: List[str] = []
        cont = self._contaminant(contaminant)
        present = text == "Present" or (text is None and value is not None and value > 0 and
                                        contaminant in COLIFORM_CONTAMINANTS)
        if contaminant in COLIFORM_CONTAMINANTS and present:
            if contaminant == "EC":
                flags.append("acute_mcl_trigger")
            flags.append("triggers_repeat_sampling")
        if value is not None and cont is not None:
            if cont.mcl is not None and value > cont.mcl:
                flags.append("single_sample_above_mcl")
            if cont.action_level is not None and value > cont.action_level:
                flags.append("above_action_level")
        if contaminant == "CL2F" and value is not None and value < MIN_RESIDUAL_MGL:
            flags.append("distribution_residual_below_minimum")
        if not flags:
            flags.append("within_limit")
        return flags

    def _apply_result_side_effects(self, sample: SampleCollection, result: LabResult) -> dict:
        side: dict = {"result_id": result.result_id, "sample_id": sample.sample_id,
                      "contaminant_code": result.contaminant_code, "flags": list(result.compliance_flags)}
        present = self._is_positive(result)
        if result.contaminant_code in COLIFORM_CONTAMINANTS and present and result.result_status != "preliminary":
            now = self._parse_dt(self.config.current_time) or datetime(2026, 5, 20, 9, 15)
            due = now + timedelta(hours=24)
            sample.due_by = self._iso(due)
            side["repeat_sampling_required"] = True
            side["repeat_sample_due_by"] = sample.due_by
            side["deadline_hours"] = 24
            if result.contaminant_code == "EC":
                period_begin, period_end = self._period_for("RTCR",
                                                            self._parse_date(sample.collection_date)
                                                            or self._today())
                detected = self._parse_date(sample.collection_date) or self._today()
                obligations = [
                    self._obligation("repeat_sampling", "Collect three repeat samples within 24 hours",
                                     due.date().isoformat(), "40 CFR 141.857"),
                    self._obligation("state_notification_24h", "Notify the primacy agency within 24 hours",
                                     due.date().isoformat(), "40 CFR 141.31(d)"),
                    self._obligation("public_notice_tier_1", "Issue a Tier 1 public notice within 24 hours",
                                     due.date().isoformat(), "40 CFR 141.202"),
                    self._obligation("coliform_assessment_level_1",
                                     "Complete and submit a Level 1 assessment within 30 days",
                                     (detected + timedelta(days=30)).isoformat(), "40 CFR 141.858(b)"),
                ]
                exc = self._create_exceedance(
                    "RTCR", "EC", "mcl", None, period_begin.isoformat(), period_end.isoformat(),
                    sample.site_id, detected.isoformat(), float(result.result_value or 0.0), 0.0,
                    "MPN/100mL", "1", True, obligations)
                side["state_notification_required_by"] = due.date().isoformat()
                side["exceedance_created"] = self._exceedance_record(exc)
                side["obligations"] = [o.model_dump() for o in exc.obligations]
                side["assessment_type_required"] = "level_1"
                side["violation_id"] = exc.violation_id
        return side

    # ------------------------------------------------------------------ 10 list samples
    @tool
    def list_sample_collections(self, rule_code: Optional[str] = None,
                                sample_type: Optional[str] = None, status: Optional[str] = None,
                                site_id: Optional[str] = None,
                                collection_date_from: Optional[str] = None,
                                collection_date_to: Optional[str] = None,
                                positive_only: bool = False,
                                limit: int = 50, offset: int = 0) -> dict:
        """List samples with the ids of their laboratory results.

        Args:
            rule_code: Restrict to a rule.
            sample_type: Restrict to a sample type.
            status: Restrict to a lifecycle status.
            site_id: Restrict to a site.
            collection_date_from: Earliest collection date.
            collection_date_to: Latest collection date.
            positive_only: Return only samples with a positive coliform/E. coli result.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated sample records and a page block. Each row carries the
            collection identity and lifecycle fields plus result_ids, the identifiers of its
            laboratory results; call list_lab_results with the sample id to read those results,
            their values, their result text and their compliance flags. Rows carry site_id only;
            call get_sampling_site with that site_id to resolve the site's code, name and roster
            fields.
        """
        start = self._parse_date(collection_date_from) if collection_date_from else None
        stop = self._parse_date(collection_date_to) if collection_date_to else None
        if collection_date_from and start is None:
            return _err("INVALID_DATE", f"collection_date_from '{collection_date_from}' is not a valid date.")
        if collection_date_to and stop is None:
            return _err("INVALID_DATE", f"collection_date_to '{collection_date_to}' is not a valid date.")
        rows = []
        for sample in sorted(self.config.samples.values(), key=lambda s: s.sample_id):
            if rule_code is not None and sample.rule_code != rule_code:
                continue
            if sample_type is not None and sample.sample_type != sample_type:
                continue
            if status is not None and sample.status != status:
                continue
            if site_id is not None and sample.site_id != site_id:
                continue
            cdate = self._parse_date(sample.collection_date or sample.planned_collection_date)
            if start is not None and (cdate is None or cdate < start):
                continue
            if stop is not None and (cdate is None or cdate > stop):
                continue
            if positive_only and self._sample_positives(sample.sample_id) == 0:
                continue
            rows.append(self._sample_list_record(sample))
        return self._page(rows, limit, offset)

    # ------------------------------------------------------------------ 10b get sample
    @tool
    def get_sample_collection(self, sample_id: str) -> dict:
        """Return one sample collection record and the ids of its laboratory results.

        Args:
            sample_id: The sample id, e.g. SC-2026-000017.

        Returns:
            The sample record with its site_id, lifecycle status, analysis suite, due_by,
            holding_time_deadline and the identifiers of its related laboratory results under
            result_ids; call list_lab_results to resolve those results, their values and their
            compliance flags, and call get_sampling_site with the returned site_id to resolve the
            site record, its site_code and its site_name. Returns an error envelope when the
            sample id is unknown.
        """
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return _err("SAMPLE_NOT_FOUND", f"Sample {sample_id} does not exist.",
                        [{"field": "sample_id", "value": sample_id}],
                        "Call list_sample_collections to obtain a valid sample id.")
        return self._sample_detail_record(sample)

    # ------------------------------------------------------------------ 10c list results
    @tool
    def list_lab_results(self, sample_id: str) -> dict:
        """Resolve the laboratory results recorded for one sample collection.

        Args:
            sample_id: The sample id whose laboratory results to read, e.g. SC-2026-000001.

        Returns:
            Dictionary with the sample id, the sample's result_ids, each laboratory result
            (result_id, contaminant_code, result_value, result_text, unit, result_status and
            compliance_flags), the sample-level results_summary, positives and the aggregated
            compliance_flags, or an error envelope when the sample id is unknown.
        """
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return _err("SAMPLE_NOT_FOUND", f"Sample {sample_id} does not exist.",
                        [{"field": "sample_id", "value": sample_id}],
                        "Call list_sample_collections to obtain a valid sample id.")
        results = self._results_for(sample_id)
        rows = []
        for r in results:
            rows.append({
                "result_id": r.result_id,
                "sample_id": r.sample_id,
                "lab_id": r.lab_id,
                "lab_sample_number": r.lab_sample_number,
                "contaminant_code": r.contaminant_code,
                "analytical_method_code": r.analytical_method_code,
                "result_value": r.result_value,
                "result_text": r.result_text,
                "unit": r.unit,
                "qualifier": r.qualifier,
                "analysis_date": r.analysis_date,
                "received_date": r.received_date,
                "result_status": r.result_status,
                "compliance_flags": list(r.compliance_flags),
            })
        return {
            "sample_id": sample_id,
            "result_ids": [r.result_id for r in results],
            "results": rows,
            "results_summary": self._results_summary(sample_id),
            "positives": self._sample_positives(sample_id),
            "compliance_flags": self._aggregated_flags(sample_id),
        }

    # ------------------------------------------------------------------ 11 invalidate sample
    @tool
    def invalidate_sample(self, sample_id: str, reason_code: str, reason_note: Optional[str] = None,
                          state_approval_reference: Optional[str] = None) -> dict:
        """Void a sample and record the shortfall it leaves in its monitoring period.

        Args:
            sample_id: The sample to void.
            reason_code: One of the reference invalidation reasons.
            reason_note: Narrative justification stored in the audit block.
            state_approval_reference: Required when voiding a positive-result or final-resulted sample.

        Returns:
            The updated sample with its period shortfall, or an error envelope.
        """
        sample = self.config.samples.get(sample_id)
        if sample is None:
            return _err("SAMPLE_NOT_FOUND", f"Sample {sample_id} does not exist.",
                        [{"field": "sample_id", "value": sample_id}])
        if sample.status in ("invalidated", "cancelled"):
            return _err("SAMPLE_ALREADY_TERMINAL", f"Sample {sample_id} is already {sample.status}.")
        if sample.status == "resulted":
            if not reason_note:
                return _err("REASON_NOTE_REQUIRED",
                            f"Sample {sample_id} carries final results; a reason_note is required.",
                            [{"field": "reason_note", "value": None}])
        valid_reasons = {r.code for r in self.config.reference.invalidation_reasons}
        if reason_code not in valid_reasons:
            return _err("INVALID_REASON_CODE", f"reason_code '{reason_code}' is not a permitted invalidation reason.",
                        [{"field": "reason_code", "value": reason_code,
                          "constraint": " | ".join(sorted(valid_reasons))}])
        positive = self._sample_positives(sample.sample_id) > 0
        has_final = any(r.result_status == "final" for r in self._results_for(sample.sample_id))
        if (positive or has_final) and not state_approval_reference:
            return _err("STATE_APPROVAL_REQUIRED",
                        f"Sample {sample_id} carries a {'final positive total-coliform' if positive else 'final'} "
                        "result; voiding it requires a state approval reference.",
                        [{"field": "state_approval_reference", "value": None,
                          "constraint": "required for positive or final-resulted samples"}],
                        "Obtain PA DEP concurrence and resubmit with the approval reference.")

        if sample.status == "planned":
            sample.status = "cancelled"
        else:
            sample.status = "invalidated"
        sample.invalidation = InvalidationBlock(
            reason_code=reason_code, reason_note=reason_note,
            invalidated_by=self.config.desk.operator_in_charge.name,
            invalidated_at=self.config.current_time,
            state_approval_reference=state_approval_reference)
        sample.updated_at = self.config.current_time

        cdate = self._parse_date(sample.collection_date or sample.planned_collection_date)
        shortfall = None
        if cdate is not None:
            begin, end = self._period_for(sample.rule_code, cdate)
            short = self._period_shortfall(sample.rule_code, begin, end)
            if short is not None:
                shortfall = short
        out = sample.model_dump()
        out["counted_for_compliance"] = False
        out["period_shortfall"] = shortfall
        return out

    # ------------------------------------------------------------------ 12 repeat samples
    @tool
    def schedule_repeat_samples(self, trigger_sample_id: str, upstream_site_id: Optional[str] = None,
                                downstream_site_id: Optional[str] = None,
                                due_by: Optional[str] = None) -> dict:
        """Create the same-site plus upstream and downstream repeats for a positive routine sample.

        Args:
            trigger_sample_id: The positive routine sample.
            upstream_site_id: Override the upstream repeat site.
            downstream_site_id: Override the downstream repeat site.
            due_by: ISO-8601 deadline for the repeats; defaults to the trigger notification + 24 h.

        Returns:
            The created repeats, or an error envelope.
        """
        trigger = self.config.samples.get(trigger_sample_id)
        if trigger is None:
            return _err("SAMPLE_NOT_FOUND", f"Sample {trigger_sample_id} does not exist.",
                        [{"field": "trigger_sample_id", "value": trigger_sample_id}])
        if trigger.sample_type != "routine" or trigger.rule_code != "RTCR":
            return _err("SAMPLE_NOT_POSITIVE",
                        f"Sample {trigger_sample_id} is a {trigger.sample_type} {trigger.rule_code} sample; "
                        "only routine coliform samples trigger repeats.",
                        [{"field": "trigger_sample_id", "value": trigger_sample_id}])
        if trigger.status in ("invalidated", "cancelled"):
            return _err("SAMPLE_NOT_POSITIVE", f"Sample {trigger_sample_id} is {trigger.status} and cannot trigger repeats.")
        if self._sample_positives(trigger_sample_id) == 0:
            return _err("SAMPLE_NOT_POSITIVE",
                        f"Sample {trigger_sample_id} has no Present total-coliform or E. coli result.",
                        [{"field": "trigger_sample_id", "value": trigger_sample_id}])
        existing = [s for s in self.config.samples.values()
                    if s.trigger_sample_id == trigger_sample_id and s.status != "cancelled"]
        if existing:
            ids = ", ".join(sorted(s.sample_id for s in existing))
            return _err("REPEATS_ALREADY_SCHEDULED",
                        f"Repeat samples already exist for trigger sample {trigger_sample_id} ({ids}).",
                        [{"field": "trigger_sample_id", "value": trigger_sample_id}],
                        "Record results for the existing repeat samples, or invalidate them before rescheduling.")

        site = self.config.sampling_sites.get(trigger.site_id)
        if site is None:
            return _err("SITE_NOT_FOUND", f"Sampling site {trigger.site_id} does not exist.")

        def candidates():
            return [s for s in sorted(self.config.sampling_sites.values(), key=lambda x: x.site_id)
                    if s.status == "active" and s.site_id != trigger.site_id
                    and set(s.monitoring_purposes) & {"total_coliform", "e_coli"}]

        pool = candidates()
        if upstream_site_id is not None:
            up = self.config.sampling_sites.get(upstream_site_id)
            if up is None or up.status != "active":
                return _err("SITE_NOT_FOUND", f"Upstream site {upstream_site_id} does not exist or is not active.")
        else:
            lower = [s for s in pool if s.site_id < trigger.site_id]
            up = lower[-1] if lower else None
        if downstream_site_id is not None:
            down = self.config.sampling_sites.get(downstream_site_id)
            if down is None or down.status != "active":
                return _err("SITE_NOT_FOUND", f"Downstream site {downstream_site_id} does not exist or is not active.")
        else:
            higher = [s for s in pool if s.site_id > trigger.site_id]
            down = higher[0] if higher else None
        if up is None or down is None or up.site_id == down.site_id:
            return _err("INSUFFICIENT_NEARBY_SITES",
                        f"Fewer than two other active coliform sites are available around {trigger.site_id} "
                        "and no overrides were given.",
                        [{"field": "trigger_sample_id", "value": trigger_sample_id}],
                        "Supply upstream_site_id and downstream_site_id explicitly.")

        if due_by is not None:
            if self._parse_dt(due_by) is None:
                return _err("INVALID_DATETIME", f"due_by '{due_by}' is not a valid ISO-8601 timestamp.")
            deadline = due_by
        elif trigger.due_by:
            deadline = trigger.due_by
        else:
            now = self._parse_dt(self.config.current_time) or datetime(2026, 5, 20, 9, 15)
            deadline = self._iso(now + timedelta(hours=24))

        now_iso = self.config.current_time
        created = []
        for position, target in (("same_site", site), ("upstream", up), ("downstream", down)):
            rid = self._new_sample_id()
            repeat = SampleCollection(
                sample_id=rid, site_id=target.site_id, rule_code="RTCR",
                analysis_suite=list(trigger.analysis_suite) or ["TC", "EC"],
                sample_type="repeat", purpose="repeat_after_positive", status="planned",
                trigger_sample_id=trigger_sample_id, linked_routine_sample_id=trigger_sample_id,
                repeat_position=position, due_by=deadline,
                planned_collection_date=(self._parse_date(trigger.collection_date) or self._today()).isoformat(),
                assigned_collector=trigger.collected_by, created_at=now_iso, updated_at=now_iso)
            self.config.samples[rid] = repeat
            created.append({"sample_id": rid, "site_id": target.site_id, "position": position,
                            "status": "planned", "due_by": deadline})
        if trigger.due_by is None:
            trigger.due_by = deadline
            trigger.updated_at = now_iso
        return {"trigger_sample_id": trigger_sample_id, "due_by": deadline,
                "repeats": created, "obligation_status": "open"}

    # ------------------------------------------------------------------ 13 compute determination
    @tool
    def compute_compliance_determination(self, rule_code: str, period_begin_date: Optional[str] = None,
                                         period_end_date: Optional[str] = None,
                                         contaminant_code: Optional[str] = None,
                                         site_id: Optional[str] = None,
                                         allow_partial: bool = False) -> dict:
        """Run the period computation for a rule and open the exceedances it produces.

        In this simulation, LRAA uses four consecutive completed calendar quarters, averaging
        each quarter's mean equally. Every represented site needs all four quarters; otherwise
        INSUFFICIENT_SAMPLES is returned. Restrict site_id to compute one complete site.
        Older available quarters never substitute for a missing required quarter.

        Args:
            rule_code: RTCR | LCR | DBPR | SWTR | NITRATE.
            period_begin_date: Period begin; LRAA defaults to four completed quarters, other rules to current period.
            period_end_date: LRAA ends at the last completed quarter by default; explicit LRAA bounds cover four full quarters.
            contaminant_code: Restrict the computation to one contaminant.
            site_id: Restrict to one site for site-specific computations.
            allow_partial: Store a preliminary non-LRAA determination for an open period; LRAA needs four completed quarters.

        Returns:
            The determination, any exceedance created and any monitoring violation created.
        """
        if rule_code not in RULES:
            return _err("RULE_NOT_FOUND", f"Rule code '{rule_code}' is not monitored by this desk.",
                        [{"field": "rule_code", "value": rule_code,
                          "constraint": "RTCR | LCR | DBPR | SWTR | NITRATE"}])
        if contaminant_code is not None and contaminant_code not in CONTAMINANT_CODES:
            return _err("INVALID_CONTAMINANT", f"Unknown contaminant code '{contaminant_code}'.",
                        [{"field": "contaminant_code", "value": contaminant_code}])
        if site_id is not None and site_id not in self.config.sampling_sites:
            return _err("SITE_NOT_FOUND", f"Sampling site {site_id} does not exist.")
        contaminant = contaminant_code or RULE_PRIMARY_CONTAMINANT[rule_code]
        dtype = self._determination_type(rule_code, contaminant)
        if dtype is None:
            return _err("DETERMINATION_TYPE_NOT_SUPPORTED",
                        f"Rule {rule_code} with contaminant {contaminant} has no supported computation.",
                        [{"field": "contaminant_code", "value": contaminant}])

        today = self._today()
        begin = self._parse_date(period_begin_date) if period_begin_date else None
        end = self._parse_date(period_end_date) if period_end_date else None
        if (period_begin_date and begin is None) or (period_end_date and end is None):
            return _err("INVALID_DATE", "period_begin_date and period_end_date must be valid ISO-8601 dates.")
        if dtype == "locational_running_annual_average":
            # Simulation contract: exactly four consecutive completed calendar quarters.
            if end is None:
                quarter_begin, quarter_end = self._period_for("DBPR", today)
                end = quarter_end if quarter_end <= today else quarter_begin - timedelta(days=1)
            first_quarter = self._last_quarters(end)[0]
            annual_begin = date(int(first_quarter[:4]), (int(first_quarter[-1]) - 1) * 3 + 1, 1)
            if begin is None:
                begin = annual_begin
            if begin != annual_begin or end != self._period_for("DBPR", end)[1]:
                return _err("INVALID_PERIOD", "LRAA requires exactly four consecutive complete calendar quarters.",
                            [{"field": "period_begin_date", "value": begin.isoformat()},
                             {"field": "period_end_date", "value": end.isoformat()}])
        elif begin is None or end is None:
            begin, end = self._period_for(rule_code, today)
        if end < begin:
            return _err("INVALID_PERIOD", "period_end_date must not precede period_begin_date.")
        closed = end <= today
        if not closed and (not allow_partial or dtype == "locational_running_annual_average"):
            return _err("PERIOD_NOT_CLOSED",
                        f"The {begin.isoformat()}..{end.isoformat()} {rule_code} period has not ended as of "
                        f"the desk clock date {today.isoformat()}.",
                        [{"field": "period_end_date", "value": end.isoformat(),
                          "constraint": "period_end_date must be on or before the desk clock date"}],
                        "LRAA needs four completed quarters." if dtype == "locational_running_annual_average"
                        else "Recompute with allow_partial=true for a preliminary determination.")

        valid_results = self._final_results_in(rule_code, contaminant, begin, end, site_id)
        if not valid_results and dtype != "monitoring_completeness":
            return _err("INSUFFICIENT_SAMPLES",
                        f"No final, non-invalidated {contaminant} results exist for {rule_code} "
                        f"between {begin.isoformat()} and {end.isoformat()}.",
                        [{"field": "period_end_date", "value": end.isoformat()},
                         {"field": "contaminant_code", "value": contaminant}],
                        "Collect and result the period's samples before computing.")

        counts = self._counts(rule_code, begin, end)
        required = self._required_count(rule_code)
        shortfall = counts["valid"] < required
        tag = self._period_tag(rule_code, begin, end)
        det_id = f"CD-{tag}-{rule_code}-{contaminant}" + (f"-{site_id}" if site_id else "")
        comp = self._compute_value(dtype, rule_code, contaminant, begin, end, site_id, valid_results)
        if comp is None:
            return _err("INSUFFICIENT_SAMPLES",
                        f"The {dtype} computation has no usable input results for {det_id}.")
        effective_site = comp.get("site_id") or site_id
        existing = self.config.determinations.get(det_id)
        if existing is None or existing.status != "final":
            existing = next((determination for determination in self.config.determinations.values()
                             if determination.status == "final" and determination.rule_code == rule_code
                             and determination.contaminant_code == contaminant
                             and determination.period_begin_date == begin.isoformat()
                             and determination.period_end_date == end.isoformat()
                             and determination.site_id == effective_site), None)
        if existing is not None and closed:
            return _err("DUPLICATE_FINAL_DETERMINATION",
                        f"A final {rule_code} {contaminant} determination already exists for "
                        f"{begin.isoformat()}..{end.isoformat()} ({det_id}).",
                        [{"field": "period_end_date", "value": end.isoformat(),
                          "constraint": "one final determination per rule/period/contaminant/site"}],
                        "Recompute only if new amended results are ingested, or compute a different period.")

        value = comp["value"]
        threshold = comp["threshold"]
        exceeded = comp["exceeded"]
        used_ids = comp["input_result_ids"]

        determination = ComplianceDetermination(
            determination_id=det_id, rule_code=rule_code, contaminant_code=contaminant,
            determination_type=dtype, period_begin_date=begin.isoformat(),
            period_end_date=end.isoformat(), site_id=comp.get("site_id") or site_id,
            required_sample_count=required, valid_sample_count=counts["valid"],
            sample_count=comp["sample_count"], positive_count=comp["positive_count"],
            computed_value=value, unit=comp["unit"], threshold_value=threshold,
            threshold_type=comp["threshold_type"], exceedance=exceeded,
            computation_note=comp["note"], input_result_ids=used_ids,
            monitoring_status="shortfall" if shortfall else "complete",
            status="final" if closed else "preliminary",
            state_report_due_date=(end + timedelta(days=10)).isoformat(),
            computed_at=self.config.current_time)
        self.config.determinations[det_id] = determination

        exceedance_created = None
        if exceeded:
            exceedance_created = self._open_determination_exceedance(
                determination, begin, end, comp)

        violation_created = None
        if closed and shortfall:
            violation_created = self._make_violation(
                "MON", rule_code, contaminant, begin.isoformat(), end.isoformat(),
                begin.isoformat(), end.isoformat(),
                "self_identified",
                f"{counts['valid']} of {required} required {rule_code} samples were collected and "
                f"resulted for {begin.isoformat()}..{end.isoformat()}.")

        out = {"determination": determination.model_dump(),
               "exceedance_created": self._exceedance_record(exceedance_created) if exceedance_created else None,
               "monitoring_violation_created": (violation_created.model_dump()
                                                if violation_created else None)}
        if not closed:
            out["note"] = ("period is open; this is a preview computed with allow_partial=true "
                           "and will be recomputed at period end")
        return out

    def _determination_type(self, rule: str, contaminant: str) -> Optional[str]:
        if rule == "LCR" and contaminant in ("PB", "CU"):
            return "ninety_percentile"
        if rule == "DBPR" and contaminant in ("TTHM", "HAA5"):
            return "locational_running_annual_average"
        if rule == "DBPR" and contaminant == "CL2F":
            return "disinfectant_running_annual_average"
        if rule == "RTCR" and contaminant == "TC":
            return "coliform_monthly_percent_positive"
        if rule == "RTCR" and contaminant == "EC":
            return "e_coli_mcl"
        if rule == "SWTR" and contaminant in ("CL2F", "TURB"):
            return "minimum_residual_percent_below"
        if rule == "NITRATE":
            return "single_sample_maximum"
        return None

    def _final_results_in(self, rule: str, contaminant: Optional[str], begin: date, end: date,
                          site_id: Optional[str] = None) -> List[LabResult]:
        out = []
        # Superseded originals are excluded; a null amendment stays and withdraws its original.
        for r in self._drop_superseded(sorted(self.config.results.values(), key=lambda x: x.result_id)):
            if r.result_status == "preliminary" or (contaminant is not None and r.contaminant_code != contaminant):
                continue
            sample = self.config.samples.get(r.sample_id)
            if sample is None or sample.rule_code != rule:
                continue
            if sample.status in ("invalidated", "cancelled"):
                continue
            if not self._counts_for_compliance(sample.sample_type):
                continue
            if site_id is not None and sample.site_id != site_id:
                continue
            if not self._date_in(sample, begin, end):
                continue
            out.append(r)
        return out

    def _compute_value(self, dtype, rule, contaminant, begin, end, site_id, results):
        if dtype == "ninety_percentile":
            values = sorted(r.result_value for r in results if r.result_value is not None)
            n = len(values)
            if n == 0:
                return None
            rank = max(1, min(n, _round_half_up(0.9 * n)))
            value = values[rank - 1]
            cont = self._contaminant(contaminant)
            threshold = cont.action_level if cont else None
            exceeded = threshold is not None and value > threshold
            note = (f"{n} valid first-draw results sorted ascending; rank = round(0.9 x {n}) = {rank}; "
                    f"{value} {cont.unit if cont else ''} vs the action level {threshold}")
            return {"value": round(value, 6), "threshold": threshold, "threshold_type": "AL",
                    "exceeded": exceeded, "sample_count": n, "positive_count": 0,
                    "unit": cont.unit if cont else "mg/L", "note": note,
                    "input_result_ids": [r.result_id for r in results]}

        if dtype == "locational_running_annual_average":
            # Bucket every usable result at its site into its calendar quarter and hold the
            # result objects so the note and input_result_ids can name exactly what was used.
            by_site: Dict[str, Dict[str, List[LabResult]]] = {}
            for r in results:
                sample = self.config.samples.get(r.sample_id)
                if sample is None:
                    continue
                by_site.setdefault(sample.site_id, {})
                if r.result_value is None:
                    continue
                d = self._parse_date(sample.collection_date)
                if d is None:
                    continue
                key = f"{d.year:04d}Q{(d.month - 1) // 3 + 1}"
                by_site.setdefault(sample.site_id, {}).setdefault(key, []).append(r)
            if not by_site:
                return None

            # Never substitute an older available quarter or hide an incomplete site.
            quarter_keys = self._last_quarters(end)
            if any(not set(quarter_keys).issubset(quarters) for quarters in by_site.values()):
                return None

            best = None
            for sid in sorted(by_site):
                used_quarters = quarter_keys
                quarterly: List[tuple] = []
                used: List[LabResult] = []
                for key in used_quarters:
                    rows = sorted(by_site[sid][key], key=lambda r: r.result_id)
                    values = [r.result_value for r in rows if r.result_value is not None]
                    quarterly.append((key, sum(values) / len(values)))
                    used.extend(rows)
                lraa = sum(v for _, v in quarterly) / len(quarterly)
                if best is None or lraa > best[1]:
                    best = (sid, lraa, len(quarterly), quarterly, used)
            if best is None:
                return None

            cont = self._contaminant(contaminant)
            threshold = cont.mcl if cont else None
            exceeded = threshold is not None and best[1] > threshold
            breakdown = "; ".join(f"{key}={value:.4f}" for key, value in best[3])
            note = (f"locational running annual average at {best[0]}: {best[2]} quarter(s) "
                    f"averaged ({breakdown}); LRAA {best[1]:.4f} mg/L vs MCL {threshold} "
                    f"from {len(best[4])} final result(s)")
            return {"value": round(best[1], 6), "threshold": threshold, "threshold_type": "MCL",
                    "exceeded": exceeded, "sample_count": len(best[4]), "positive_count": 0,
                    "unit": cont.unit if cont else "mg/L", "note": note, "site_id": best[0],
                    "input_result_ids": [r.result_id for r in best[4]]}

        if dtype == "disinfectant_running_annual_average":
            by_month: Dict[str, List[float]] = {}
            for r in results:
                d = self._parse_date(self.config.samples[r.sample_id].collection_date)
                if d is None or r.result_value is None:
                    continue
                by_month.setdefault(f"{d.year:04d}-{d.month:02d}", []).append(r.result_value)
            if not by_month:
                return None
            means = [sum(v) / len(v) for _, v in sorted(by_month.items())]
            raa = sum(means) / len(means)
            cont = self._contaminant(contaminant)
            threshold = cont.mrdl if cont else None
            exceeded = threshold is not None and raa > threshold
            note = (f"running annual average of {len(means)} monthly averages: {raa:.4f} mg/L "
                    f"vs MRDL {threshold}")
            return {"value": round(raa, 6), "threshold": threshold, "threshold_type": "MRDL",
                    "exceeded": exceeded, "sample_count": len(results), "positive_count": 0,
                    "unit": cont.unit if cont else "mg/L", "note": note,
                    "input_result_ids": [r.result_id for r in results]}

        if dtype == "minimum_residual_percent_below":
            values = [r.result_value for r in results if r.result_value is not None]
            if not values:
                return None
            if contaminant == "TURB":
                below = sum(1 for v in values if v > 0.3)
                label = "above 0.3 NTU"
                threshold = 5.0
            else:
                below = sum(1 for v in values if v < MIN_RESIDUAL_MGL)
                label = "below 0.2 mg/L"
                threshold = 5.0
            percent = below / len(values) * 100.0
            exceeded = percent > threshold
            note = (f"{below} of {len(values)} measurements ({percent:.2f}%) were {label}; "
                    f"the treatment technique allows no more than {threshold}% in a month")
            return {"value": round(percent, 4), "threshold": threshold, "threshold_type": "TT",
                    "exceeded": exceeded, "sample_count": len(values), "positive_count": below,
                    "unit": "%", "note": note,
                    "input_result_ids": [r.result_id for r in results]}

        if dtype == "coliform_monthly_percent_positive":
            counted, positives = self._coliform_counts(begin, end, site_id)
            if counted == 0:
                return None
            percent = positives / counted * 100.0
            if counted >= 40:
                exceeded = percent > 5.0
                note = (f"{positives} positive of {counted} routine+repeat samples ({percent:.2f}%); "
                        "with >=40 samples the MCL is exceeded above 5%")
            else:
                exceeded = positives >= 2
                note = (f"{positives} positive of {counted} routine+repeat samples; with fewer than "
                        "40 samples two or more positives violate the MCL")
            return {"value": round(percent, 4), "threshold": 5.0, "threshold_type": "MCL",
                    "exceeded": exceeded, "sample_count": counted, "positive_count": positives,
                    "unit": "%", "note": note,
                    "input_result_ids": [r.result_id for r in results]}

        if dtype == "e_coli_mcl":
            counted, positives = self._coliform_counts(begin, end, site_id, ecoli_only=True)
            if counted == 0:
                return None
            exceeded = positives >= 1
            note = (f"E. coli present in {positives} of {counted} routine+repeat samples; any E. coli "
                    "is an acute MCL violation")
            return {"value": float(positives), "threshold": 0.0, "threshold_type": "MCL",
                    "exceeded": exceeded, "sample_count": counted, "positive_count": positives,
                    "unit": "MPN/100mL", "note": note,
                    "input_result_ids": [r.result_id for r in results]}

        # single_sample_maximum
        values = [r.result_value for r in results if r.result_value is not None]
        if not values:
            return None
        value = max(values)
        cont = self._contaminant(contaminant)
        threshold = cont.mcl if cont else None
        exceeded = threshold is not None and value > threshold
        note = f"maximum of {len(values)} final results: {value} {cont.unit if cont else ''} vs MCL {threshold}"
        return {"value": value, "threshold": threshold, "threshold_type": "MCL" if threshold is not None else "none",
                "exceeded": exceeded, "sample_count": len(values), "positive_count": 0,
                "unit": cont.unit if cont else "mg/L", "note": note,
                "input_result_ids": [r.result_id for r in results]}

    def _last_quarters(self, end: date) -> List[str]:
        keys = []
        y, m = end.year, ((end.month - 1) // 3) * 3 + 1
        for _ in range(4):
            keys.append(f"{y:04d}Q{(m - 1) // 3 + 1}")
            m -= 3
            if m <= 0:
                m += 12
                y -= 1
        return list(reversed(keys))

    def _coliform_counts(self, begin: date, end: date, site_id=None, ecoli_only: bool = False):
        counted = 0
        positives = 0
        for s in sorted(self.config.samples.values(), key=lambda x: x.sample_id):
            if s.rule_code != "RTCR" or s.sample_type not in ("routine", "repeat", "special"):
                continue
            if s.status in ("invalidated", "cancelled", "planned"):
                continue
            if site_id is not None and s.site_id != site_id:
                continue
            if not self._date_in(s, begin, end):
                continue
            final = [r for r in self._final_results_for(s.sample_id)
                     if r.contaminant_code in COLIFORM_CONTAMINANTS]
            if not final:
                continue
            counted += 1
            if ecoli_only:
                if any(r.contaminant_code == "EC" and self._is_positive(r) for r in final):
                    positives += 1
            else:
                if any(self._is_positive(r) for r in final):
                    positives += 1
        return counted, positives

    def _open_determination_exceedance(self, det: ComplianceDetermination, begin: date, end: date,
                                       comp: dict) -> Exceedance:
        for existing in sorted(self.config.exceedances.values(), key=lambda e: e.exceedance_id):
            if existing.determination_id == det.determination_id:
                existing.value = comp["value"]
                existing.threshold_value = comp["threshold"]
                existing.unit = comp["unit"]
                existing.period_begin_date = begin.isoformat()
                existing.period_end_date = end.isoformat()
                existing.site_id = comp.get("site_id") or det.site_id
                existing.updated_at = self.config.current_time
                return existing
        rule = det.rule_code
        contaminant = det.contaminant_code
        detected = end.isoformat()
        cont = self._contaminant(contaminant)
        acute = bool(cont.acute) if cont else False
        obligations: List[Obligation] = []
        if rule == "LCR":
            exc_type = "action_level"
            tier = "2"
            obligations.append(self._obligation(
                "lead_public_education", "Deliver lead public education to all bill-paying customers",
                (end + timedelta(days=60)).isoformat(), "40 CFR 141.85(a)(1)"))
            obligations.append(self._obligation(
                "public_notice_tier_2", "Issue a Tier 2 public notice",
                (end + timedelta(days=30)).isoformat(), "40 CFR 141.203"))
            obligations.append(self._obligation(
                "wqp_monitoring_plan", "Implement water-quality-parameter monitoring and corrosion control",
                (end + timedelta(days=180)).isoformat(), "40 CFR 141.87"))
            obligations.append(self._obligation(
                "state_report", "Report the LCR monitoring period results to the state",
                (end + timedelta(days=10)).isoformat(), "40 CFR 141.90"))
        elif rule == "RTCR":
            exc_type = "mcl"
            tier = "1" if contaminant == "EC" else "2"
            if contaminant == "EC":
                obligations.append(self._obligation(
                    "repeat_sampling", "Collect three repeat samples within 24 hours",
                    (begin + timedelta(days=1)).isoformat(), "40 CFR 141.857"))
                obligations.append(self._obligation(
                    "state_notification_24h", "Notify the primacy agency within 24 hours",
                    (begin + timedelta(days=1)).isoformat(), "40 CFR 141.31(d)"))
            obligations.append(self._obligation(
                f"public_notice_tier_{tier}", f"Issue a Tier {tier} public notice",
                (end + timedelta(days=1 if tier == "1" else 30)).isoformat(),
                "40 CFR 141.202" if tier == "1" else "40 CFR 141.203"))
            obligations.append(self._obligation(
                "coliform_assessment_level_1", "Complete and submit a Level 1 assessment",
                (end + timedelta(days=30)).isoformat(), "40 CFR 141.858(b)"))
        elif rule == "DBPR":
            exc_type = "mcl" if contaminant in ("TTHM", "HAA5") else "mrdl"
            tier = "2"
            obligations.append(self._obligation(
                "public_notice_tier_2", "Issue a Tier 2 public notice",
                (end + timedelta(days=30)).isoformat(), "40 CFR 141.203"))
            obligations.append(self._obligation(
                "state_report", "Report the DBP results to the state",
                (end + timedelta(days=10)).isoformat(), "40 CFR 141.134"))
        elif rule == "SWTR":
            exc_type = "treatment_technique"
            tier = "2"
            obligations.append(self._obligation(
                "public_notice_tier_2", "Issue a Tier 2 public notice",
                (end + timedelta(days=30)).isoformat(), "40 CFR 141.203"))
        else:
            exc_type = "mcl"
            tier = "1" if acute else "2"
            obligations.append(self._obligation(
                f"public_notice_tier_{tier}", f"Issue a Tier {tier} public notice",
                (end + timedelta(days=1 if tier == "1" else 30)).isoformat(),
                "40 CFR 141.202" if tier == "1" else "40 CFR 141.203"))
        return self._create_exceedance(
            rule, contaminant, exc_type, det.determination_id, begin.isoformat(), end.isoformat(),
            comp.get("site_id"), detected, comp["value"], comp["threshold"], comp["unit"],
            tier, acute, obligations)

    # ------------------------------------------------------------------ 14 list exceedances
    @tool
    def list_exceedances(self, rule_code: Optional[str] = None, contaminant_code: Optional[str] = None,
                         exceedance_type: Optional[str] = None, status: Optional[str] = None,
                         detected_from: Optional[str] = None, detected_to: Optional[str] = None,
                         limit: int = 50, offset: int = 0) -> dict:
        """List exceedances with their dated obligations and days remaining.

        Args:
            rule_code: Restrict to a rule.
            contaminant_code: Restrict to a contaminant.
            exceedance_type: action_level | mcl | mrdl | treatment_technique | monitoring | reporting.
            status: open | obligations_in_progress | returned_to_compliance | closed.
            detected_from: Earliest detected_date.
            detected_to: Latest detected_date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated exceedance records and a page block.
        """
        start = self._parse_date(detected_from) if detected_from else None
        stop = self._parse_date(detected_to) if detected_to else None
        if (detected_from and start is None) or (detected_to and stop is None):
            return _err("INVALID_DATE", "detected_from and detected_to must be valid ISO-8601 dates.")
        rows = []
        for exc in sorted(self.config.exceedances.values(), key=lambda e: e.exceedance_id):
            if rule_code is not None and exc.rule_code != rule_code:
                continue
            if contaminant_code is not None and exc.contaminant_code != contaminant_code:
                continue
            if exceedance_type is not None and exc.exceedance_type != exceedance_type:
                continue
            if status is not None and exc.status != status:
                continue
            d = self._parse_date(exc.detected_date)
            if start is not None and (d is None or d < start):
                continue
            if stop is not None and (d is None or d > stop):
                continue
            rows.append(self._exceedance_record(exc))
        return self._page(rows, limit, offset)

    # ------------------------------------------------------------------ 15 assessment
    @tool
    def complete_coliform_assessment(self, trigger_exceedance_id: str, assessment_type: str,
                                     conducted_date: str, conducted_by: str,
                                     conductor_qualification: Optional[str] = None,
                                     findings_summary: Optional[str] = None,
                                     sanitary_defects: Optional[List[Dict[str, Union[str, bool, int, float, None]]]] = None,
                                     submitted_to_state_date: Optional[str] = None) -> dict:
        """Complete and submit a Level 1 or Level 2 coliform assessment.

        Args:
            trigger_exceedance_id: The MCL exceedance that triggered the assessment.
            assessment_type: level_1 | level_2, validated against the 12-month history.
            conducted_date: Date the assessment was conducted.
            conducted_by: Conductor name.
            conductor_qualification: Qualification evidence; Level 2 requires state or approved personnel.
            findings_summary: Findings narrative.
            sanitary_defects: Each with description, location, defect_type, significant,
                corrective_action_plan, due_date.
            submitted_to_state_date: Date the assessment was submitted to the primacy agency.

        Returns:
            The assessment record, or an error envelope.
        """
        exc = self.config.exceedances.get(trigger_exceedance_id)
        if exc is None:
            return _err("EXCEEDANCE_NOT_FOUND", f"Exceedance {trigger_exceedance_id} does not exist.",
                        [{"field": "trigger_exceedance_id", "value": trigger_exceedance_id}],
                        "Call list_exceedances to obtain a valid exceedance id.")
        if exc.rule_code != "RTCR" or exc.exceedance_type != "mcl":
            return _err("EXCEEDANCE_NOT_ASSESSABLE",
                        f"Exceedance {trigger_exceedance_id} is a {exc.rule_code} {exc.exceedance_type} "
                        "crossing; only RTCR MCL exceedances trigger coliform assessments.")
        existing = [a for a in self.config.assessments.values()
                    if a.trigger_exceedance_id == trigger_exceedance_id]
        if existing:
            return _err("ASSESSMENT_ALREADY_COMPLETED",
                        f"Assessment {existing[0].assessment_id} already exists for "
                        f"{trigger_exceedance_id}.",
                        [{"field": "trigger_exceedance_id", "value": trigger_exceedance_id}])
        if assessment_type not in ("level_1", "level_2"):
            return _err("INVALID_ASSESSMENT_TYPE", "assessment_type must be level_1 or level_2.")
        cdate = self._parse_date(conducted_date)
        if cdate is None:
            return _err("INVALID_DATE", f"conducted_date '{conducted_date}' is not a valid ISO-8601 date.")
        detected = self._parse_date(exc.detected_date) or self._today()
        due = detected + timedelta(days=30)
        required_type = self._required_assessment_type(exc, detected)

        if assessment_type != required_type:
            return _err("ASSESSMENT_TYPE_MISMATCH",
                        f"The 12-month trigger history requires a {required_type} assessment for "
                        f"{trigger_exceedance_id}; {assessment_type} was supplied.",
                        [{"field": "assessment_type", "value": assessment_type,
                          "constraint": f"must be {required_type}"}],
                        "Review the 12-month MCL history and resubmit with the required level.")
        if required_type == "level_2":
            qualification = (conductor_qualification or "").lower()
            approved = any(token in qualification for token in ("state", "pa dep", "dep ", "approved", "third party"))
            if not approved:
                return _err("CONDUCTOR_NOT_QUALIFIED_FOR_LEVEL_2",
                            "A Level 2 assessment must be conducted by the state or a state-approved "
                            f"third party; '{conducted_by}' is system personnel.",
                            [{"field": "conducted_by", "value": conducted_by,
                              "constraint": "state or state-approved third party for level_2"}],
                            "Schedule the Level 2 with PA DEP or an approved contractor and resubmit.")
        if not findings_summary:
            return _err("FINDINGS_REQUIRED", "findings_summary is required.",
                        [{"field": "findings_summary", "value": None}])
        submitted = self._parse_date(submitted_to_state_date) if submitted_to_state_date else None
        if submitted_to_state_date and submitted is None:
            return _err("INVALID_DATE", "submitted_to_state_date is not a valid ISO-8601 date.")

        pending: List[dict] = []
        for index, item in enumerate(sanitary_defects or []):
            if not isinstance(item, dict) or not item.get("description"):
                return _err("INVALID_DEFECT", f"sanitary_defects[{index}] requires a description.")
            dtype = item.get("defect_type") or "other"
            if dtype not in DefectTypeCode.__args__:  # type: ignore[attr-defined]
                return _err("INVALID_DEFECT_TYPE",
                            f"sanitary_defects[{index}]: defect_type '{dtype}' is not supported.",
                            [{"field": "defect_type", "value": dtype}])
            due_raw = item.get("due_date")
            d_due = self._parse_date(due_raw) if due_raw else None
            if due_raw and d_due is None:
                return _err("INVALID_DATE", f"sanitary_defects[{index}]: due_date '{due_raw}' is invalid.")
            if d_due is None:
                d_due = cdate + timedelta(days=90)
            pending.append({"description": str(item.get("description")),
                            "location": str(item.get("location") or ""), "defect_type": dtype,
                            "significant": bool(item.get("significant", False)),
                            "corrective_action_plan": str(item.get("corrective_action_plan") or ""),
                            "due_date": d_due.isoformat()})
        defects: List[SanitaryDefect] = [
            SanitaryDefect(defect_id=self._new_defect_id(), status="open", **row) for row in pending]

        aid = self._new_assessment_id()
        trigger_reason = "e_coli_mcl" if exc.contaminant_code == "EC" else "total_coliform_mcl"
        if submitted is not None:
            status = "submitted"
        else:
            status = "completed"
        assessment = ColiformAssessment(
            assessment_id=aid, assessment_type=assessment_type, rule_code="RTCR",
            trigger_exceedance_id=trigger_exceedance_id, trigger_reason=trigger_reason,
            due_date=due.isoformat(), conducted_date=cdate.isoformat(), conducted_by=conducted_by,
            conductor_qualification=conductor_qualification or "", findings_summary=findings_summary,
            sanitary_defects=defects, submitted_to_state_date=submitted.isoformat() if submitted else None,
            status=status)
        self.config.assessments[aid] = assessment

        ob_type = f"coliform_assessment_{assessment_type}"
        for ob in exc.obligations:
            if ob.obligation_type in (ob_type, "coliform_assessment_level_1", "coliform_assessment_level_2") \
                    and ob.status != "completed":
                ob.status = "completed"
                ob.completed_date = (submitted or cdate).isoformat()
        exc.updated_at = self.config.current_time
        self._refresh_exceedance_status(exc)

        violation_created = None
        late = cdate > due or (submitted is not None and submitted > due)
        if late:
            violation_created = self._make_violation(
                "TT", "RTCR", "TC", exc.period_begin_date, exc.period_end_date,
                exc.detected_date, (submitted or cdate).isoformat(), "self_identified",
                f"{assessment_type} assessment for {trigger_exceedance_id} was completed after its "
                f"{due.isoformat()} deadline.", exceedance_id=trigger_exceedance_id)

        out = assessment.model_dump()
        out["exceedance_status"] = exc.status
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        return out

    def _required_assessment_type(self, exc: Exceedance, detected: date) -> str:
        window_start = detected - timedelta(days=365)
        prior_mcl = []
        for other in self.config.exceedances.values():
            if other.exceedance_id == exc.exceedance_id:
                continue
            if other.rule_code != "RTCR" or other.exceedance_type != "mcl":
                continue
            d = self._parse_date(other.detected_date)
            if d is None or not (window_start <= d <= detected):
                continue
            prior_mcl.append(other.exceedance_id)
        prior_level1 = []
        for asm in self.config.assessments.values():
            if asm.trigger_exceedance_id == exc.exceedance_id:
                continue
            d = self._parse_date(asm.conducted_date)
            if d is None or not (window_start <= d <= detected):
                continue
            if asm.assessment_type == "level_1":
                prior_level1.append(asm.assessment_id)
        if prior_mcl or prior_level1:
            return "level_2"
        return "level_1"

    # ------------------------------------------------------------------ 16 resolve defect
    @tool
    def resolve_sanitary_defect(self, defect_id: str, correction_description: str,
                                completed_date: str, verification_note: Optional[str] = None,
                                evidence_reference: Optional[str] = None) -> dict:
        """Close out a sanitary defect and raise a TT violation when the correction ran late.

        Args:
            defect_id: The sanitary defect to close.
            correction_description: What was done to correct the defect.
            completed_date: Date the correction was completed.
            verification_note: Verification of the correction.
            evidence_reference: Photo, report or portal reference evidencing the correction.

        Returns:
            The defect record with any violation created, or an error envelope.
        """
        found = None
        for asm in self.config.assessments.values():
            for defect in asm.sanitary_defects:
                if defect.defect_id == defect_id:
                    found = (asm, defect)
                    break
            if found:
                break
        if found is None:
            return _err("DEFECT_NOT_FOUND", f"Sanitary defect {defect_id} does not exist.",
                        [{"field": "defect_id", "value": defect_id}])
        assessment, defect = found
        if defect.status == "corrected":
            return _err("DEFECT_ALREADY_RESOLVED",
                        f"Sanitary defect {defect_id} was already corrected on {defect.completed_date}.",
                        [{"field": "defect_id", "value": defect_id}],
                        "No action needed; open a new defect on the assessment if the condition recurs.")
        if not correction_description:
            return _err("CORRECTIVE_ACTION_REQUIRED",
                        f"Sanitary defect {defect_id} requires a correction_description.",
                        [{"field": "correction_description", "value": None}])
        cdate = self._parse_date(completed_date)
        if cdate is None:
            return _err("INVALID_DATE", f"completed_date '{completed_date}' is not a valid ISO-8601 date.")
        if defect.significant and not defect.corrective_action_plan:
            return _err("CORRECTIVE_ACTION_REQUIRED",
                        f"Significant deficiency {defect_id} has no corrective action plan on record.",
                        [{"field": "corrective_action_plan", "value": None}])

        defect.status = "corrected"
        defect.completed_date = cdate.isoformat()
        defect.verification_note = verification_note
        defect.evidence_reference = evidence_reference

        violation_created = None
        due = self._parse_date(defect.due_date)
        if due is not None and cdate > due and defect.significant:
            trigger_exc = self.config.exceedances.get(assessment.trigger_exceedance_id)
            violation_created = self._make_violation(
                "TT", "RTCR", None,
                trigger_exc.period_begin_date if trigger_exc else "",
                trigger_exc.period_end_date if trigger_exc else "",
                defect.due_date or "", cdate.isoformat(), "self_identified",
                f"Significant deficiency {defect_id} at {defect.location} was not corrected by its "
                f"{defect.due_date} deadline.",
                exceedance_id=assessment.trigger_exceedance_id)

        if all(d.status == "corrected" for d in assessment.sanitary_defects):
            assessment.status = "closed"
        out = defect.model_dump()
        out["assessment_id"] = assessment.assessment_id
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        out["assessment_status"] = assessment.status
        return out

    # ------------------------------------------------------------------ 17 record violation
    @tool
    def record_violation(self, violation_type_code: str, rule_code: str,
                         compliance_period_begin_date: str, compliance_period_end_date: str,
                         detected_date: str, description: str,
                         contaminant_code: Optional[str] = None,
                         violation_begin_date: Optional[str] = None,
                         source: str = "self_identified",
                         health_based: Optional[bool] = None, acute: Optional[bool] = None,
                         tier: Optional[str] = None, exceedance_id: Optional[str] = None,
                         sdwis_violation_id: Optional[str] = None) -> dict:
        """Register a violation and derive its category, health-based flag, tier and notice deadline.

        Args:
            violation_type_code: MCL | MRDL | TT | MON | RPT | PN | OTH | CCR.
            rule_code: Rule violated.
            compliance_period_begin_date: SDWIS compliance period begin.
            compliance_period_end_date: SDWIS compliance period end.
            detected_date: Date the violation was detected.
            description: Required narrative.
            contaminant_code: Contaminant, omit for TT/PN violations.
            violation_begin_date: Date the violation began.
            source: self_identified | state_issued.
            health_based: Override the derived health-based flag.
            acute: Override the derived acute flag.
            tier: Override the derived public-notice tier.
            exceedance_id: Link the violation to the exceedance that produced it.
            sdwis_violation_id: State-assigned SDWIS id when already issued.

        Returns:
            The created violation, or an error envelope.
        """
        if violation_type_code not in ViolationTypeCode.__args__:  # type: ignore[attr-defined]
            return _err("INVALID_VIOLATION_TYPE",
                        f"violation_type_code '{violation_type_code}' is not an SDWIS violation type.",
                        [{"field": "violation_type_code", "value": violation_type_code,
                          "constraint": "MCL | MRDL | TT | MON | RPT | PN | OTH | CCR"}])
        if rule_code not in RULES:
            return _err("RULE_NOT_FOUND", f"Rule code '{rule_code}' is not monitored by this desk.")
        if contaminant_code is not None and contaminant_code not in CONTAMINANT_CODES:
            return _err("INVALID_CONTAMINANT", f"Unknown contaminant code '{contaminant_code}'.")
        if not compliance_period_begin_date or not compliance_period_end_date:
            return _err("PERIOD_REQUIRED", "compliance_period_begin_date and compliance_period_end_date are required.")
        pbegin = self._parse_date(compliance_period_begin_date)
        pend = self._parse_date(compliance_period_end_date)
        if pbegin is None or pend is None:
            return _err("INVALID_DATE", "The compliance period dates are not valid ISO-8601 dates.")
        if pend < pbegin:
            return _err("INVALID_PERIOD", "compliance_period_end_date must not precede compliance_period_begin_date.")
        detected = self._parse_date(detected_date)
        if detected is None:
            return _err("INVALID_DATE", f"detected_date '{detected_date}' is not a valid ISO-8601 date.")
        vbegin = self._parse_date(violation_begin_date) if violation_begin_date else pbegin
        if violation_begin_date and vbegin is None:
            return _err("INVALID_DATE", "violation_begin_date is not a valid ISO-8601 date.")
        if source not in ("self_identified", "state_issued"):
            return _err("INVALID_SOURCE", "source must be self_identified or state_issued.")
        if tier is not None and tier not in ("1", "2", "3"):
            return _err("INVALID_TIER", f"tier '{tier}' is not a public-notice tier.",
                        [{"field": "tier", "value": tier, "constraint": "1 | 2 | 3"}])
        if not description:
            return _err("INVALID_REQUEST", "description is required.",
                        [{"field": "description", "value": None}])
        if exceedance_id is not None and exceedance_id not in self.config.exceedances:
            return _err("EXCEEDANCE_NOT_FOUND", f"Exceedance {exceedance_id} does not exist.",
                        [{"field": "exceedance_id", "value": exceedance_id}],
                        "Call list_exceedances to obtain a valid exceedance id, or omit exceedance_id "
                        "for a state-issued finding.")
        try:
            violation = self._make_violation(
                violation_type_code, rule_code, contaminant_code,
                pbegin.isoformat(), pend.isoformat(), vbegin.isoformat(), detected.isoformat(),
                source, description, exceedance_id, health_based, acute, tier, sdwis_violation_id)
        except ValueError:
            return _err("INVALID_VIOLATION_TYPE", f"Unknown violation type '{violation_type_code}'.")
        return violation.model_dump()

    # ------------------------------------------------------------------ 18 list violations
    @tool
    def list_violations(self, rule_code: Optional[str] = None, violation_type_code: Optional[str] = None,
                        health_based: Optional[bool] = None, status: Optional[str] = None,
                        detected_from: Optional[str] = None, detected_to: Optional[str] = None,
                        limit: int = 50, offset: int = 0) -> dict:
        """List the violation register with public-notice and resolution status.

        Args:
            rule_code: Restrict to a rule.
            violation_type_code: Restrict to a violation type.
            health_based: Restrict to health-based or non-health-based violations.
            status: open | pn_pending | corrective_action_pending | returned_to_compliance | closed.
            detected_from: Earliest detected_date.
            detected_to: Latest detected_date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated violation records and a page block.
        """
        start = self._parse_date(detected_from) if detected_from else None
        stop = self._parse_date(detected_to) if detected_to else None
        if (detected_from and start is None) or (detected_to and stop is None):
            return _err("INVALID_DATE", "detected_from and detected_to must be valid ISO-8601 dates.")
        rows = []
        for vio in sorted(self.config.violations.values(), key=lambda v: v.violation_id):
            if rule_code is not None and vio.rule_code != rule_code:
                continue
            if violation_type_code is not None and vio.violation_type_code != violation_type_code:
                continue
            if health_based is not None and vio.health_based != bool(health_based):
                continue
            if status is not None and vio.status != status:
                continue
            d = self._parse_date(vio.detected_date)
            if start is not None and (d is None or d < start):
                continue
            if stop is not None and (d is None or d > stop):
                continue
            rows.append(self._violation_record(vio))
        return self._page(rows, limit, offset)

    # ------------------------------------------------------------------ 19 resolve violation
    @tool
    def resolve_violation(self, violation_id: str, return_to_compliance_date: str,
                          resolution_note: Optional[str] = None) -> dict:
        """Return a violation to compliance, then close it on a second call.

        Args:
            violation_id: The violation to resolve.
            return_to_compliance_date: Date the system returned to compliance.
            resolution_note: Resolution narrative.

        Returns:
            The updated violation, or an error envelope.
        """
        vio = self.config.violations.get(violation_id)
        if vio is None:
            return _err("VIOLATION_NOT_FOUND", f"Violation {violation_id} does not exist.",
                        [{"field": "violation_id", "value": violation_id}],
                        "Call list_violations to obtain a valid violation id.")
        rdate = self._parse_date(return_to_compliance_date)
        if rdate is None:
            return _err("INVALID_DATE", "return_to_compliance_date is not a valid ISO-8601 date.")
        detected = self._parse_date(vio.detected_date)
        if detected is not None and rdate < detected:
            return _err("RESOLUTION_BEFORE_DETECTION",
                        f"return_to_compliance_date {rdate.isoformat()} precedes the "
                        f"{vio.detected_date} detection date.",
                        [{"field": "return_to_compliance_date", "value": rdate.isoformat(),
                          "constraint": f"on or after {vio.detected_date}"}])

        open_pn: List[str] = []
        if vio.pn_required and vio.pn_completed_date is None:
            open_pn.append(f"public notice due {vio.pn_due_date}")
        if vio.exceedance_id and vio.exceedance_id in self.config.exceedances:
            exc = self.config.exceedances[vio.exceedance_id]
            for ob in self._open_obligations(exc):
                if ob.obligation_type.startswith("public_notice"):
                    open_pn.append(f"{ob.obligation_type} due {ob.due_date}")
        if open_pn:
            return _err("OPEN_OBLIGATIONS",
                        f"Violation {violation_id} still has {len(open_pn)} open public-notice "
                        f"obligation(s): {', '.join(open_pn)}.",
                        [{"field": "violation_id", "value": violation_id,
                          "constraint": "no open public-notice obligations"}],
                        "Issue and certify the required public notice before resolving.")
        if vio.violation_type_code == "MON":
            begin = self._parse_date(vio.compliance_period_begin_date)
            end = self._parse_date(vio.compliance_period_end_date)
            if begin is not None and end is not None:
                counts = self._counts(vio.rule_code, begin, end)
                required = self._required_count(vio.rule_code)
                if counts["valid"] < required:
                    return _err("OPEN_OBLIGATIONS",
                                f"Violation {violation_id} cannot be resolved: the "
                                f"{begin.isoformat()}..{end.isoformat()} {vio.rule_code} period still shows "
                                f"{counts['valid']} of {required} required samples.",
                                [{"field": "violation_id", "value": violation_id,
                                  "constraint": "missed monitoring must be completed"}],
                                "Collect and result the outstanding samples, then resolve.")

        if vio.status in ("returned_to_compliance",):
            vio.status = "closed"
            if vio.exceedance_id and vio.exceedance_id in self.config.exceedances:
                exc = self.config.exceedances[vio.exceedance_id]
                if not self._open_obligations(exc):
                    exc.status = "closed"
                    exc.updated_at = self.config.current_time
            return self._violation_record(vio)
        if vio.status == "closed":
            return _err("VIOLATION_ALREADY_CLOSED", f"Violation {violation_id} is already closed.")

        vio.return_to_compliance_date = rdate.isoformat()
        vio.resolution_note = resolution_note
        vio.status = "returned_to_compliance"
        vio.pn_completed_date = vio.pn_completed_date or (vio.pn_due_date or rdate.isoformat())
        for notice in self.config.public_notices.values():
            if notice.violation_id == violation_id and notice.certification_submitted_date:
                notice.status = "closed"
        if vio.exceedance_id and vio.exceedance_id in self.config.exceedances:
            exc = self.config.exceedances[vio.exceedance_id]
            exc.status = "returned_to_compliance"
            exc.updated_at = self.config.current_time
        return self._violation_record(vio)

    # ------------------------------------------------------------------ 20 issue notice
    @tool
    def issue_public_notice(self, notice_type: str, issued_date: str, issued_by: str,
                            content: Dict[str, Union[str, bool]],
                            delivery_methods: List[str], tier: Optional[str] = None,
                            violation_id: Optional[str] = None, exceedance_id: Optional[str] = None,
                            contaminant_code: Optional[str] = None,
                            languages: Optional[List[str]] = None) -> dict:
        """Issue a Tier 1/2/3 notice or lead public education and start its clocks.

        Args:
            notice_type: tier_1 | tier_2 | tier_3 | lead_public_education.
            issued_date: Date the notice is issued.
            issued_by: Person issuing the notice.
            content: Map with headline, situation, health_effects, actions_taken,
                what_customers_should_do, for_more_information, required_language_included.
            delivery_methods: Non-empty subset of the reference delivery methods.
            tier: 1 | 2 | 3; must match the violation or exceedance tier.
            violation_id: The violation being noticed.
            exceedance_id: The exceedance being noticed.
            contaminant_code: Contaminant the notice is about.
            languages: Languages used; defaults to en.

        Returns:
            The created notice, or an error envelope.
        """
        if notice_type not in ("tier_1", "tier_2", "tier_3", "lead_public_education"):
            return _err("INVALID_NOTICE_TYPE", f"notice_type '{notice_type}' is not supported.",
                        [{"field": "notice_type", "value": notice_type}])
        if violation_id is None and exceedance_id is None:
            return _err("INVALID_REQUEST",
                        "At least one of violation_id or exceedance_id is required.",
                        [{"field": "violation_id", "value": None},
                         {"field": "exceedance_id", "value": None}])
        vio = None
        exc = None
        if violation_id is not None:
            vio = self.config.violations.get(violation_id)
            if vio is None:
                return _err("VIOLATION_NOT_FOUND", f"Violation {violation_id} does not exist.",
                            [{"field": "violation_id", "value": violation_id}])
        if exceedance_id is not None:
            exc = self.config.exceedances.get(exceedance_id)
            if exc is None:
                return _err("EXCEEDANCE_NOT_FOUND", f"Exceedance {exceedance_id} does not exist.",
                            [{"field": "exceedance_id", "value": exceedance_id}])
        if exc is None and vio is not None and vio.exceedance_id:
            exc = self.config.exceedances.get(vio.exceedance_id)
        if vio is None and exc is not None and exc.violation_id:
            vio = self.config.violations.get(exc.violation_id)

        required_tier = None
        if notice_type != "lead_public_education":
            if tier is None:
                return _err("TIER_MISMATCH", "tier is required for tiered notices.",
                            [{"field": "tier", "value": None}])
            if tier not in ("1", "2", "3"):
                return _err("INVALID_TIER", f"tier '{tier}' is not a public-notice tier.")
            if notice_type != f"tier_{tier}":
                return _err("TIER_MISMATCH",
                            f"notice_type {notice_type} does not match tier {tier}.",
                            [{"field": "tier", "value": tier}])
            if vio is not None:
                required_tier = vio.pn_tier
            elif exc is not None:
                required_tier = exc.pn_tier
            if required_tier is not None and tier != required_tier:
                source = f"Violation {violation_id}" if vio is not None else f"Exceedance {exceedance_id}"
                return _err("TIER_MISMATCH",
                            f"{source} is Tier {required_tier}; a tier_{tier} notice cannot be issued against it.",
                            [{"field": "tier", "value": tier,
                              "constraint": f"must equal the derived pn_tier {required_tier}"}],
                            f"Issue a tier_{required_tier} notice instead.")
        rule_code = None
        if exc is not None:
            rule_code = exc.rule_code
        elif vio is not None:
            rule_code = vio.rule_code
        else:
            rule_code = "NITRATE"

        content_map = dict(content or {})
        required_keys = ("headline", "situation", "health_effects", "actions_taken",
                         "what_customers_should_do", "for_more_information", "required_language_included")
        missing = [k for k in required_keys if not content_map.get(k)]
        if missing:
            return _err("NOTICE_CONTENT_INCOMPLETE",
                        f"The notice content is missing required element(s): {', '.join(missing)}.",
                        [{"field": k, "value": content_map.get(k)} for k in missing],
                        "Supply the full public-notice content required by 40 CFR 141.205.")
        methods = list(delivery_methods or [])
        bad_methods = [m for m in methods if m not in DELIVERY_METHOD_CODES]
        if bad_methods:
            return _err("INVALID_DELIVERY_METHOD",
                        f"Unknown delivery method(s): {', '.join(sorted(bad_methods))}.",
                        [{"field": "delivery_methods", "value": m} for m in sorted(bad_methods)])
        if not methods:
            return _err("DELIVERY_METHOD_REQUIRED", "At least one delivery method is required.",
                        [{"field": "delivery_methods", "value": []}])
        langs = list(languages) if languages else ["en"]
        if not langs:
            return _err("MISSING_REQUIRED_LANGUAGE", "languages must not be empty.",
                        [{"field": "languages", "value": langs}])
        idate = self._parse_date(issued_date)
        if idate is None:
            return _err("INVALID_DATE", f"issued_date '{issued_date}' is not a valid ISO-8601 date.")
        if not issued_by:
            return _err("INVALID_REQUEST", "issued_by is required.")

        pn_late = False
        statutory_due = None
        if notice_type == "lead_public_education":
            if exc is not None:
                end = self._parse_date(exc.period_end_date)
                if end is not None:
                    statutory_due = end + timedelta(days=60)
        else:
            if vio is not None and vio.pn_due_date:
                statutory_due = self._parse_date(vio.pn_due_date)
            elif exc is not None:
                detected = self._parse_date(exc.detected_date)
                if detected is not None:
                    statutory_due = detected + timedelta(days=self._tier_window_days(exc.pn_tier))
        if statutory_due is not None and idate > statutory_due:
            pn_late = True

        prior = [n for n in self.config.public_notices.values()
                 if n.violation_id == violation_id and n.violation_id is not None
                 and n.notice_type == notice_type and n.status != "closed"]
        notice_id = self._new_notice_id()
        repeat_due = self._add_months(idate, 3) if notice_type != "lead_public_education" else None
        notice = PublicNotice(
            notice_id=notice_id, notice_type=notice_type,
            tier=None if notice_type == "lead_public_education" else tier,
            rule_code=rule_code,
            contaminant_code=contaminant_code or (exc.contaminant_code if exc else
                                                  (vio.contaminant_code if vio else None)),
            violation_id=violation_id, exceedance_id=exceedance_id,
            issued_date=idate.isoformat(), issued_by=issued_by, delivery_methods=methods,
            languages=langs,
            content=NoticeContent(
                headline=str(content_map.get("headline", "")),
                situation=str(content_map.get("situation", "")),
                health_effects=str(content_map.get("health_effects", "")),
                actions_taken=str(content_map.get("actions_taken", "")),
                what_customers_should_do=str(content_map.get("what_customers_should_do", "")),
                for_more_information=str(content_map.get("for_more_information", "")),
                required_language_included=bool(content_map.get("required_language_included", False))),
            state_notified_date=idate.isoformat() if (tier == "1" and notice_type != "lead_public_education") else None,
            certification_due_date=(idate + timedelta(days=10)).isoformat(),
            repeat_due_date=repeat_due.isoformat() if repeat_due else None,
            repeat_count=len(prior),
            last_repeat_date=idate.isoformat() if prior else None,
            pn_late=pn_late, status="late" if pn_late else "issued")
        self.config.public_notices[notice_id] = notice

        if prior:
            prior[0].repeat_count = notice.repeat_count
            prior[0].last_repeat_date = idate.isoformat()

        if vio is not None:
            if notice_id not in vio.pn_notice_ids:
                vio.pn_notice_ids.append(notice_id)
            if notice_type != "lead_public_education":
                vio.pn_completed_date = idate.isoformat()
            if vio.status == "open":
                vio.status = "pn_pending"
        if exc is not None:
            ob_type = f"public_notice_tier_{tier}" if notice_type != "lead_public_education" else "lead_public_education"
            for ob in exc.obligations:
                if ob.obligation_type == ob_type and ob.status != "completed":
                    ob.status = "completed"
                    ob.completed_date = idate.isoformat()
                    break
            exc.updated_at = self.config.current_time
            self._refresh_exceedance_status(exc)

        violation_created = None
        if pn_late:
            violation_created = self._make_violation(
                "PN", rule_code, notice.contaminant_code,
                exc.period_begin_date if exc else "", exc.period_end_date if exc else "",
                idate.isoformat(), idate.isoformat(), "self_identified",
                f"The {notice_type} notice for {violation_id or exceedance_id} was issued "
                f"{idate.isoformat()}, after its statutory deadline.",
                exceedance_id=exceedance_id)

        out = notice.model_dump()
        out["violation_status"] = vio.status if vio is not None else None
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        return out

    # ------------------------------------------------------------------ 21 certify notice
    @tool
    def certify_public_notice(self, notice_id: str, certification_date: str,
                              certification_method: str,
                              submitted_to: Optional[List[str]] = None) -> dict:
        """Submit the 10-day certification of an issued notice to the primacy agency.

        Args:
            notice_id: The issued notice.
            certification_date: Date the certification was submitted.
            certification_method: state_e_reporting_portal | email | mail.
            submitted_to: Certification recipients; defaults to the primacy agency.

        Returns:
            The updated notice, or an error envelope.
        """
        notice = self.config.public_notices.get(notice_id)
        if notice is None:
            return _err("NOTICE_NOT_FOUND", f"Public notice {notice_id} does not exist.",
                        [{"field": "notice_id", "value": notice_id}],
                        "Call list_public_notices to obtain a valid notice id.")
        if notice.status not in ("issued", "late"):
            return _err("CERTIFICATION_ALREADY_RECORDED",
                        f"Notice {notice_id} was already certified on {notice.certification_submitted_date}."
                        if notice.certification_submitted_date else
                        f"Notice {notice_id} is in status '{notice.status}' and cannot be certified.",
                        [{"field": "notice_id", "value": notice_id}],
                        "No further certification is required for this notice.")
        if certification_method not in SUBMISSION_METHODS:
            return _err("INVALID_SUBMISSION_METHOD",
                        f"certification_method '{certification_method}' is not supported.",
                        [{"field": "certification_method", "value": certification_method,
                          "constraint": " | ".join(SUBMISSION_METHODS)}])
        cdate = self._parse_date(certification_date)
        if cdate is None:
            return _err("INVALID_DATE", f"certification_date '{certification_date}' is not a valid ISO-8601 date.")
        issued = self._parse_date(notice.issued_date)
        if issued is not None and cdate < issued:
            return _err("INVALID_DATE", "certification_date must not precede the issue date.")

        notice.certification_submitted_date = cdate.isoformat()
        notice.certification_method = certification_method
        notice.submitted_to = list(submitted_to) if submitted_to else [self.config.desk.primacy_agency.name]
        due = self._parse_date(notice.certification_due_date)
        late = due is not None and cdate > due
        if late:
            notice.pn_late = True
        notice.status = "late" if late else "certified"

        vio = self.config.violations.get(notice.violation_id) if notice.violation_id else None
        violation_created = None
        if late:
            violation_created = self._make_violation(
                "PN", notice.rule_code, notice.contaminant_code, "", "",
                notice.issued_date, cdate.isoformat(), "self_identified",
                f"The certification of {notice_id} was submitted {cdate.isoformat()}, after its "
                f"{notice.certification_due_date} deadline.",
                exceedance_id=notice.exceedance_id)
        if vio is not None and vio.status in ("pn_pending",) :
            open_corrective = []
            if vio.exceedance_id and vio.exceedance_id in self.config.exceedances:
                open_corrective = [o for o in self._open_obligations(self.config.exceedances[vio.exceedance_id])
                                   if not o.obligation_type.startswith("public_notice")]
            if open_corrective:
                vio.status = "corrective_action_pending"
        out = notice.model_dump()
        out["violation_status"] = vio.status if vio is not None else None
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        return out

    # ------------------------------------------------------------------ 22 list notices
    @tool
    def list_public_notices(self, notice_type: Optional[str] = None, tier: Optional[str] = None,
                            violation_id: Optional[str] = None, status: Optional[str] = None,
                            issued_from: Optional[str] = None, issued_to: Optional[str] = None,
                            limit: int = 50, offset: int = 0) -> dict:
        """List the public-notice ledger with certification and repeat status.

        Args:
            notice_type: tier_1 | tier_2 | tier_3 | lead_public_education.
            tier: Restrict to a tier.
            violation_id: Restrict to a violation.
            status: issued | certified | closed | late.
            issued_from: Earliest issued_date.
            issued_to: Latest issued_date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated notice records and a page block.
        """
        start = self._parse_date(issued_from) if issued_from else None
        stop = self._parse_date(issued_to) if issued_to else None
        if (issued_from and start is None) or (issued_to and stop is None):
            return _err("INVALID_DATE", "issued_from and issued_to must be valid ISO-8601 dates.")
        as_of = self._today()
        rows = []
        for notice in sorted(self.config.public_notices.values(), key=lambda n: n.notice_id):
            if notice_type is not None and notice.notice_type != notice_type:
                continue
            if tier is not None and notice.tier != tier:
                continue
            if violation_id is not None and notice.violation_id != violation_id:
                continue
            if status is not None and notice.status != status:
                continue
            d = self._parse_date(notice.issued_date)
            if start is not None and (d is None or d < start):
                continue
            if stop is not None and (d is None or d > stop):
                continue
            rows.append(self._notice_record(notice, as_of))
        return self._page(rows, limit, offset)

    # ------------------------------------------------------------------ 23 list service lines
    @tool
    def list_service_lines(self, lsl_status: Optional[str] = None,
                           occupancy_type: Optional[str] = None, postal_code: Optional[str] = None,
                           notification_due: bool = False, limit: int = 50, offset: int = 0) -> dict:
        """List the LCRR service-line inventory with material-class totals.

        Args:
            lsl_status: lead | galvanized_requiring_replacement | non_lead | lead_status_unknown.
            occupancy_type: residential | commercial | school | childcare_facility | other.
            postal_code: Restrict to a postal code.
            notification_due: Return only lines with an outstanding notification obligation.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated service-line records, material totals and a page block.
            Each row carries service_line_id, the inventory fields and the computed
            notification_due flag but no embedded notification ledger; call
            get_service_line_notification with the row's service_line_id to read the
            identification, annual, disturbance and replacement notification dates.
        """
        as_of = self._today()
        totals = {"lead": 0, "galvanized_requiring_replacement": 0, "non_lead": 0,
                  "lead_status_unknown": 0}
        for line in self.config.service_lines.values():
            totals[line.lsl_status] = totals.get(line.lsl_status, 0) + 1
        rows = []
        for line in sorted(self.config.service_lines.values(), key=lambda l: l.service_line_id):
            if lsl_status is not None and line.lsl_status != lsl_status:
                continue
            if occupancy_type is not None and line.occupancy_type != occupancy_type:
                continue
            if postal_code is not None and line.postal_code != postal_code:
                continue
            due = self._notification_due(line, as_of)
            if notification_due and not due:
                continue
            row = line.model_dump()
            row.pop("notification", None)
            row["notification_due"] = due
            rows.append(row)
        page = self._page(rows, limit, offset)
        page["totals"] = totals
        return page

    # ------------------------------------------------------------------ 23b get line notification
    @tool
    def get_service_line_notification(self, service_line_id: str) -> dict:
        """Resolve the LCRR customer-notification ledger for one service line.

        Args:
            service_line_id: The service-line id carried by a list_service_lines row, e.g. SL-000123.

        Returns:
            Dictionary with service_line_id and notification, the exact ledger holding
            identification_notice_date, last_annual_notice_date, disturbance_notice_dates and
            replacement_notice_date, or an error envelope when the service line is unknown.
        """
        line = self.config.service_lines.get(service_line_id)
        if line is None:
            return _err("SERVICE_LINE_NOT_FOUND", f"Service line {service_line_id} does not exist.",
                        [{"field": "service_line_id", "value": service_line_id}],
                        "Call list_service_lines to obtain a valid service line id.")
        return {"service_line_id": line.service_line_id,
                "notification": line.notification.model_dump()}

    # ------------------------------------------------------------------ 24 record material
    @tool
    def record_service_line_material(self, service_line_id: str,
                                     utility_side_material_code: Optional[str] = None,
                                     customer_side_material_code: Optional[str] = None,
                                     lsl_status: Optional[str] = None,
                                     evidence_source: Optional[str] = None,
                                     evidence_date: Optional[str] = None,
                                     verified_by: Optional[str] = None,
                                     replacement_scheduled_date: Optional[str] = None,
                                     replacement_completed_date: Optional[str] = None,
                                     replacement_method: Optional[str] = None,
                                     notes: Optional[str] = None) -> dict:
        """Reclassify a service line on evidence and open the customer-notification duty it creates.

        Args:
            service_line_id: The line to reclassify.
            utility_side_material_code: LEAD | GALV | COPPER | PLASTIC | OTHER | UNK.
            customer_side_material_code: LEAD | GALV | COPPER | PLASTIC | OTHER | UNK.
            lsl_status: lead | galvanized_requiring_replacement | non_lead | lead_status_unknown.
            evidence_source: records_review | visual_inspection | excavated | tap_sample_results |
                statistical_prediction | customer_report.
            evidence_date: Date the evidence was obtained.
            verified_by: Person verifying the classification.
            replacement_scheduled_date: Planned replacement date.
            replacement_completed_date: Completion date; moves the line to lead_replaced.
            replacement_method: full | partial.
            notes: Evidence note.

        Returns:
            The updated line with its new notification obligation, or an error envelope.
        """
        line = self.config.service_lines.get(service_line_id)
        if line is None:
            return _err("SERVICE_LINE_NOT_FOUND", f"Service line {service_line_id} does not exist.",
                        [{"field": "service_line_id", "value": service_line_id}],
                        "Call list_service_lines to obtain a valid service line id.")
        materials = MaterialCode.__args__  # type: ignore[attr-defined]
        for field_name, value in (("utility_side_material_code", utility_side_material_code),
                                  ("customer_side_material_code", customer_side_material_code)):
            if value is not None and value not in materials:
                return _err("INVALID_MATERIAL_CODE",
                            f"{field_name} '{value}' is not a material code.",
                            [{"field": field_name, "value": value,
                              "constraint": " | ".join(materials)}])
        if lsl_status is not None and lsl_status not in LslStatus.__args__:  # type: ignore[attr-defined]
            return _err("INVALID_STATUS_TRANSITION",
                        f"lsl_status '{lsl_status}' is not a valid LCRR classification.",
                        [{"field": "lsl_status", "value": lsl_status,
                          "constraint": " | ".join(LslStatus.__args__)}])  # type: ignore[attr-defined]
        if evidence_source is not None and evidence_source not in EvidenceSource.__args__:  # type: ignore[attr-defined]
            return _err("EVIDENCE_SOURCE_REQUIRED",
                        f"evidence_source '{evidence_source}' is not a recognised evidence source.",
                        [{"field": "evidence_source", "value": evidence_source}])
        if replacement_method is not None and replacement_method not in ("full", "partial"):
            return _err("INVALID_STATUS_TRANSITION", "replacement_method must be full or partial.")

        edate = self._parse_date(evidence_date) if evidence_date else None
        if evidence_date and edate is None:
            return _err("INVALID_DATE", f"evidence_date '{evidence_date}' is not a valid ISO-8601 date.")
        new_status = lsl_status if lsl_status is not None else line.lsl_status
        leaving_unknown = line.lsl_status == "lead_status_unknown" and new_status != "lead_status_unknown"
        if leaving_unknown:
            if evidence_source in (None, "statistical_prediction") or edate is None or not verified_by:
                return _err("EVIDENCE_SOURCE_REQUIRED",
                            f"Service line {service_line_id} cannot move from lead_status_unknown to "
                            f"{new_status} without a non-prediction evidence source.",
                            [{"field": "evidence_source", "value": evidence_source,
                              "constraint": "records_review | visual_inspection | excavated | tap_sample_results | customer_report"},
                             {"field": "evidence_date", "value": evidence_date},
                             {"field": "verified_by", "value": verified_by}],
                            "Perform a records review or visual inspection and resubmit with that "
                            "evidence source, date and verifier.")
        if new_status == "lead_status_unknown" and evidence_source is not None \
                and line.lsl_status != "lead_status_unknown":
            return _err("INVALID_STATUS_TRANSITION",
                        f"Service line {service_line_id} cannot be returned to lead_status_unknown once classified.",
                        [{"field": "lsl_status", "value": "lead_status_unknown"}])

        rcompleted = self._parse_date(replacement_completed_date) if replacement_completed_date else None
        if replacement_completed_date and rcompleted is None:
            return _err("INVALID_DATE", "replacement_completed_date is not a valid ISO-8601 date.")
        rscheduled = self._parse_date(replacement_scheduled_date) if replacement_scheduled_date else None
        if replacement_scheduled_date and rscheduled is None:
            return _err("INVALID_DATE", "replacement_scheduled_date is not a valid ISO-8601 date.")

        was_program_eligible = line.lsl_status in ("lead", "galvanized_requiring_replacement")
        if utility_side_material_code is not None:
            line.utility_side_material_code = utility_side_material_code
        if customer_side_material_code is not None:
            line.customer_side_material_code = customer_side_material_code
        line.lsl_status = new_status
        if evidence_source is not None:
            line.evidence_source = evidence_source
        if edate is not None:
            line.evidence_date = edate.isoformat()
        if verified_by is not None:
            line.verified_by = verified_by
        if notes is not None:
            line.notes = notes
        if rscheduled is not None:
            line.replacement_scheduled_date = rscheduled.isoformat()
        now_eligible = new_status in ("lead", "galvanized_requiring_replacement")
        if now_eligible:
            line.replacement_required = True
        if rcompleted is not None:
            line.replacement_completed_date = rcompleted.isoformat()
            line.replacement_method = replacement_method or "full"
            line.status = "lead_replaced"
        line.updated_at = self.config.current_time

        obligation = None
        if now_eligible and not was_program_eligible:
            base = edate or self._today()
            obligation = {
                "notification_type": "identification_notice",
                "due_date": (base + timedelta(days=30)).isoformat(),
                "statutory_basis": "LCRR identification notice within 30 days",
                "status": "open",
            }
        out = line.model_dump()
        out["notification_obligation"] = obligation
        return out

    # ------------------------------------------------------------------ 25 notify customer
    @tool
    def notify_service_line_customer(self, service_line_id: str, notification_type: str,
                                     notification_date: str, method: Optional[str] = None,
                                     language: str = "en",
                                     disturbance_date: Optional[str] = None,
                                     notes: Optional[str] = None) -> dict:
        """Record an LCRR customer notification on the service-line ledger.

        Args:
            service_line_id: The line being notified about.
            notification_type: identification_notice | annual_lsl_notice | unknown_status_notice |
                disturbance_notice_24h | replacement_planned_notice | replacement_completed_notice.
            notification_date: Date the customer was notified.
            method: Delivery method.
            language: Language used.
            disturbance_date: Date of the disturbance, required for disturbance notices.
            notes: Notification note.

        Returns:
            The updated notification ledger, or an error envelope.
        """
        line = self.config.service_lines.get(service_line_id)
        if line is None:
            return _err("SERVICE_LINE_NOT_FOUND", f"Service line {service_line_id} does not exist.",
                        [{"field": "service_line_id", "value": service_line_id}])
        ntypes = ("identification_notice", "annual_lsl_notice", "unknown_status_notice",
                  "disturbance_notice_24h", "replacement_planned_notice", "replacement_completed_notice")
        if notification_type not in ntypes:
            return _err("INVALID_NOTIFICATION_TYPE",
                        f"notification_type '{notification_type}' is not supported.",
                        [{"field": "notification_type", "value": notification_type,
                          "constraint": " | ".join(ntypes)}])
        ndate = self._parse_date(notification_date)
        if ndate is None:
            return _err("INVALID_DATE", f"notification_date '{notification_date}' is not a valid ISO-8601 date.")
        if method is not None and method not in DELIVERY_METHOD_CODES:
            return _err("INVALID_DELIVERY_METHOD",
                        f"method '{method}' is not a recognised delivery method.",
                        [{"field": "method", "value": method,
                          "constraint": " | ".join(DELIVERY_METHOD_CODES)}])
        if line.lsl_status == "lead_status_unknown" and notification_type == "identification_notice":
            return _err("INVALID_NOTIFICATION_TYPE",
                        f"Service line {service_line_id} is lead_status_unknown; record an "
                        "unknown_status_notice instead.")
        ledger = line.notification

        if notification_type == "identification_notice":
            base = self._parse_date(line.evidence_date)
            prior = (self._parse_date(ledger.identification_notice_date)
                     if ledger.identification_notice_date else None)
            # A stored notice only satisfies the duty when it was recorded on or after the evidence
            # date that established the line's current classification; an earlier contact (for
            # example a prior unknown-status notice) does not block the new identification notice.
            if prior is not None and (base is None or prior >= base):
                return _err("NOTIFICATION_ALREADY_RECORDED_THIS_CYCLE",
                            f"An identification notice for {service_line_id} was already recorded on "
                            f"{ledger.identification_notice_date}.",
                            [{"field": "notification_type", "value": notification_type}])
            if base is None:
                return _err("NOTIFICATION_WINDOW_MISSED",
                            f"Service line {service_line_id} has no classification date on record.",
                            [{"field": "evidence_date", "value": None}])
            window = base + timedelta(days=30)
            if ndate > window:
                return _err("NOTIFICATION_WINDOW_MISSED",
                            f"Service line {service_line_id} was classified {line.lsl_status} on "
                            f"{base.isoformat()}; the identification notice was due {window.isoformat()} "
                            f"but is dated {ndate.isoformat()}.",
                            [{"field": "notification_date", "value": ndate.isoformat(),
                              "constraint": "classification_date + 30 days"}],
                            "Send the notice immediately and record the late notification; the miss is "
                            "reported in the inventory compliance check.")
            ledger.identification_notice_date = ndate.isoformat()
        elif notification_type in ("annual_lsl_notice", "unknown_status_notice"):
            last = self._parse_date(ledger.last_annual_notice_date)
            if last is not None and last.year == ndate.year:
                return _err("NOTIFICATION_ALREADY_RECORDED_THIS_CYCLE",
                            f"An annual notice for {service_line_id} was already recorded in {ndate.year} "
                            f"on {last.isoformat()}.",
                            [{"field": "notification_type", "value": notification_type}],
                            "Annual notices may only be recorded once per calendar year per premise.")
            ledger.last_annual_notice_date = ndate.isoformat()
        elif notification_type == "disturbance_notice_24h":
            if disturbance_date is None:
                return _err("INVALID_REQUEST",
                            "disturbance_date is required for a disturbance notice.",
                            [{"field": "disturbance_date", "value": None}])
            ddate = self._parse_date(disturbance_date)
            if ddate is None:
                return _err("INVALID_DATE", "disturbance_date is not a valid ISO-8601 date.")
            if ndate > ddate:
                return _err("NOTIFICATION_WINDOW_MISSED",
                            f"The disturbance notice for {service_line_id} is dated {ndate.isoformat()}, "
                            f"after the {ddate.isoformat()} disturbance; it was due beforehand.",
                            [{"field": "notification_date", "value": ndate.isoformat(),
                              "constraint": "within 24 hours before a disturbance"}],
                            "LCRR requires notification within 24 hours before any disturbance.")
            ledger.disturbance_notice_dates.append(ndate.isoformat())
        elif notification_type == "replacement_planned_notice":
            if not line.replacement_scheduled_date and not line.replacement_completed_date:
                return _err("NOTIFICATION_WINDOW_MISSED",
                            f"Service line {service_line_id} has no scheduled replacement date.",
                            [{"field": "replacement_scheduled_date", "value": None}])
            ledger.replacement_notice_date = ndate.isoformat()
        else:
            if not line.replacement_completed_date:
                return _err("NOTIFICATION_WINDOW_MISSED",
                            f"Service line {service_line_id} has no completed replacement on record.",
                            [{"field": "replacement_completed_date", "value": None}])
            ledger.replacement_notice_date = ndate.isoformat()

        if notes is not None:
            line.notes = notes
        line.updated_at = self.config.current_time
        return {
            "service_line_id": line.service_line_id,
            "notification_type": notification_type,
            "notification_date": ndate.isoformat(),
            "method": method,
            "language": language,
            "notification": ledger.model_dump(),
            "obligation_status": "completed",
            "next_annual_notice_due": f"{ndate.year}-12-31",
            "notification_due": self._notification_due(line, self._today()),
        }

    # ------------------------------------------------------------------ 26 generate CCR
    @tool
    def generate_consumer_confidence_report(self, report_year: int) -> dict:
        """Build the annual Consumer Confidence Report from a closed year of final results.

        Args:
            report_year: The calendar year the report covers.

        Returns:
            The generated CCR, or an error envelope.
        """
        today = self._today()
        if report_year is None:
            return _err("INVALID_REQUEST", "report_year is required.")
        try:
            report_year = int(report_year)
        except Exception:
            return _err("INVALID_REQUEST", f"report_year {report_year!r} is not an integer.")
        if report_year >= today.year:
            return _err("REPORT_YEAR_IN_FUTURE",
                        f"Report year {report_year} has not closed as of the desk clock date "
                        f"{today.isoformat()}.",
                        [{"field": "report_year", "value": report_year,
                          "constraint": f"must be earlier than {today.year}"}])
        ccr_id = f"CCR-{report_year}"
        if ccr_id in self.config.ccrs:
            return _err("CCR_ALREADY_GENERATED", f"A CCR for report year {report_year} already exists ({ccr_id}).",
                        [{"field": "report_year", "value": report_year}],
                        "Deliver the existing report or regenerate for a different year.")

        by_contaminant: Dict[str, List[float]] = {}
        for r in self._drop_superseded(sorted(self.config.results.values(), key=lambda x: x.result_id)):
            if r.result_status == "preliminary" or r.result_value is None:
                continue
            sample = self.config.samples.get(r.sample_id)
            if sample is None or sample.status in ("invalidated", "cancelled"):
                continue
            d = self._parse_date(sample.collection_date)
            if d is None or d.year != report_year:
                continue
            by_contaminant.setdefault(r.contaminant_code, []).append(r.result_value)
        if not by_contaminant:
            return _err("NO_MONITORING_DATA",
                        f"No final, non-invalidated results exist for report year {report_year}.",
                        [{"field": "report_year", "value": report_year}],
                        "Generate the CCR for a year with completed monitoring.")

        detected = []
        for code in sorted(by_contaminant):
            values = by_contaminant[code]
            cont = self._contaminant(code)
            violation_flag = False
            if cont is not None:
                if cont.mcl is not None and max(values) > cont.mcl:
                    violation_flag = True
                if cont.action_level is not None and max(values) > cont.action_level:
                    violation_flag = True
            detected.append(DetectedContaminant(
                contaminant_code=code, contaminant_name=cont.name if cont else code,
                rule_code=cont.rule_code if cont else "",
                range_low=min(values), range_high=max(values),
                unit=cont.unit if cont else "mg/L",
                mcl=cont.mcl if cont else None, mclg=cont.mclg if cont else None,
                mrdl=cont.mrdl if cont else None, al=cont.action_level if cont else None,
                typical_source=cont.typical_source if cont else "",
                violation_flag=violation_flag,
                health_effects=cont.health_effects if cont else ""))

        violations = []
        for vio in sorted(self.config.violations.values(), key=lambda v: v.violation_id):
            d = self._parse_date(vio.detected_date)
            if d is not None and d.year == report_year:
                violations.append(CCRViolationSummary(
                    violation_id=vio.violation_id, violation_type_code=vio.violation_type_code,
                    contaminant_code=vio.contaminant_code, detected_date=vio.detected_date))

        ccr = ConsumerConfidenceReport(
            ccr_id=ccr_id, pws_id=self.config.desk.pws_id, report_year=report_year,
            delivery_due_date=f"{report_year + 1}-07-01",
            certification_due_date=f"{report_year + 1}-10-01",
            detected_contaminants=detected, violations_summary=violations,
            special_statements=SpecialStatements(), status="generated")
        self.config.ccrs[ccr_id] = ccr
        return ccr.model_dump()

    # ------------------------------------------------------------------ 27 deliver CCR
    @tool
    def deliver_consumer_confidence_report(self, ccr_id: str,
                                           delivery_methods: Optional[List[str]] = None,
                                           delivered_date: Optional[str] = None,
                                           posted_online_date: Optional[str] = None,
                                           copies_available_upon_request: bool = True,
                                           certification_submitted_date: Optional[str] = None,
                                           certified_to: Optional[List[str]] = None) -> dict:
        """Deliver the CCR by July 1 and record the October 1 certification.

        Args:
            ccr_id: The generated report.
            delivery_methods: Non-empty delivery methods.
            delivered_date: Date delivered to customers.
            posted_online_date: Date posted online.
            copies_available_upon_request: Whether paper copies are available on request.
            certification_submitted_date: Date the certification was filed.
            certified_to: Certification recipients; defaults to the primacy agency and EPA Region 3.

        Returns:
            The updated CCR, or an error envelope.
        """
        ccr = self.config.ccrs.get(ccr_id)
        if ccr is None:
            return _err("CCR_NOT_FOUND", f"Consumer Confidence Report {ccr_id} does not exist.",
                        [{"field": "ccr_id", "value": ccr_id}],
                        "Call generate_consumer_confidence_report for the report year first.")
        if ccr.status == "not_started":
            return _err("CCR_NOT_GENERATED", f"{ccr_id} has not been generated and cannot be delivered.",
                        [{"field": "ccr_id", "value": ccr_id, "constraint": "status must be generated"}],
                        f"Call generate_consumer_confidence_report for report_year {ccr.report_year} first.")
        if certification_submitted_date is None and ccr.status != "generated":
            return _err("CCR_ALREADY_DELIVERED",
                        f"{ccr_id} was already delivered on {ccr.delivered_date}.",
                        [{"field": "ccr_id", "value": ccr_id}],
                        "Supply certification_submitted_date to record the certification.")

        violation_created = None
        if certification_submitted_date is None:
            methods = list(delivery_methods or [])
            if not methods:
                return _err("DELIVERY_METHOD_REQUIRED",
                            "At least one delivery method is required to deliver the report.",
                            [{"field": "delivery_methods", "value": []}])
            bad = [m for m in methods if m not in DELIVERY_METHOD_CODES]
            if bad:
                return _err("INVALID_DELIVERY_METHOD",
                            f"Unknown delivery method(s): {', '.join(sorted(bad))}.")
            ddate = self._parse_date(delivered_date) if delivered_date else self._today()
            if delivered_date and ddate is None:
                return _err("INVALID_DATE", f"delivered_date '{delivered_date}' is not a valid ISO-8601 date.")
            pod = None
            if posted_online_date is not None:
                pod = self._parse_date(posted_online_date)
                if pod is None:
                    return _err("INVALID_DATE",
                                f"posted_online_date '{posted_online_date}' is not a valid ISO-8601 date, "
                                "e.g. 2026-06-15.",
                                [{"field": "posted_online_date", "value": posted_online_date,
                                  "constraint": "valid ISO-8601 calendar date"}])
            ccr.delivery_methods = methods
            ccr.delivered_date = ddate.isoformat()
            if pod is not None:
                ccr.posted_online_date = pod.isoformat()
            ccr.copies_available_upon_request = bool(copies_available_upon_request)
            ccr.status = "delivered"
            due = self._parse_date(ccr.delivery_due_date)
            if due is not None and ddate > due:
                violation_created = self._make_violation(
                    "CCR", "NITRATE", None, f"{ccr.report_year}-01-01", f"{ccr.report_year}-12-31",
                    ccr.delivery_due_date, ddate.isoformat(), "self_identified",
                    f"CCR-{ccr.report_year} was delivered {ddate.isoformat()}, after its "
                    f"{ccr.delivery_due_date} deadline.")
        else:
            cdate = self._parse_date(certification_submitted_date)
            if cdate is None:
                return _err("INVALID_DATE", "certification_submitted_date is not a valid ISO-8601 date.")
            if ccr.status == "generated":
                return _err("CCR_NOT_DELIVERED",
                            f"{ccr_id} must be delivered to customers before it is certified.",
                            [{"field": "ccr_id", "value": ccr_id, "constraint": "status must be delivered"}])
            ccr.certification_submitted_date = cdate.isoformat()
            ccr.certified_to = list(certified_to) if certified_to else [
                self.config.desk.primacy_agency.name, self.config.desk.primacy_agency.epa_region]
            ccr.status = "certified"
            due = self._parse_date(ccr.certification_due_date)
            if due is not None and cdate > due:
                violation_created = self._make_violation(
                    "CCR", "NITRATE", None, f"{ccr.report_year}-01-01", f"{ccr.report_year}-12-31",
                    ccr.certification_due_date, cdate.isoformat(), "self_identified",
                    f"The certification of CCR-{ccr.report_year} was filed {cdate.isoformat()}, after its "
                    f"{ccr.certification_due_date} deadline.")
        out = ccr.model_dump()
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        return out

    # ------------------------------------------------------------------ 28 submit report
    @tool
    def submit_compliance_report(self, report_type: str, period_begin_date: str,
                                 period_end_date: str, submitted_date: str,
                                 submission_method: Optional[str] = None,
                                 attachment_reference: Optional[str] = None,
                                 notes: Optional[str] = None) -> dict:
        """File a periodic report with the primacy agency and record on-time or late status.

        Args:
            report_type: coliform_monthly_summary | dbp_quarterly_results |
                lcr_monitoring_period_report | swtr_monthly_operational_report |
                service_line_inventory_update.
            period_begin_date: Reporting period begin.
            period_end_date: Reporting period end.
            submitted_date: Date the report is filed.
            submission_method: state_e_reporting_portal | email | mail.
            attachment_reference: Attachment or portal reference.
            notes: Submission note.

        Returns:
            The stored report with any violation created, or an error envelope.
        """
        req = next((r for r in self.config.reference.state_reporting_requirements
                    if r.report_type == report_type), None)
        if req is None:
            names = ", ".join(r.report_type for r in self.config.reference.state_reporting_requirements)
            return _err("REPORT_TYPE_NOT_FOUND", f"report_type '{report_type}' is not a required state report.",
                        [{"field": "report_type", "value": report_type, "constraint": names}],
                        "Call get_reference_data with table=state_reporting_requirements.")
        begin = self._parse_date(period_begin_date)
        end = self._parse_date(period_end_date)
        if begin is None or end is None:
            return _err("INVALID_DATE", "The reporting period dates are not valid ISO-8601 dates.")
        if end < begin:
            return _err("INVALID_PERIOD", "period_end_date must not precede period_begin_date.")
        sdate = self._parse_date(submitted_date)
        if sdate is None:
            return _err("INVALID_DATE", f"submitted_date '{submitted_date}' is not a valid ISO-8601 date.")
        today = self._today()
        if end > today:
            return _err("PERIOD_NOT_CLOSED",
                        f"The {begin.isoformat()}..{end.isoformat()} period has not ended as of the desk "
                        f"clock date {today.isoformat()}.",
                        [{"field": "period_end_date", "value": end.isoformat(),
                          "constraint": "period_end_date must be on or before the desk clock date"}],
                        "File the report after the reporting period closes.")
        if submission_method is not None and submission_method not in SUBMISSION_METHODS:
            return _err("INVALID_SUBMISSION_METHOD",
                        f"submission_method '{submission_method}' is not supported.",
                        [{"field": "submission_method", "value": submission_method,
                          "constraint": " | ".join(SUBMISSION_METHODS)}])
        for other in self.config.state_reports.values():
            if other.report_type != report_type:
                continue
            ob = self._parse_date(other.period_begin_date)
            oe = self._parse_date(other.period_end_date)
            if ob is None or oe is None:
                continue
            if begin <= oe and ob <= end:
                return _err("PERIOD_OVERLAP",
                            f"{report_type} {other.report_id} already covers {other.period_begin_date}.."
                            f"{other.period_end_date}, which overlaps the requested period.",
                            [{"field": "period_begin_date", "value": period_begin_date}],
                            "File a non-overlapping period or amend the existing report.")

        if req.due_month_day:
            month, day = (int(x) for x in req.due_month_day.split("-"))
            due = date(end.year, month, day)
        else:
            due = end + timedelta(days=req.due_offset_days)
        late = sdate > due

        # Record exactly which effective results back the filing (withdrawn ones carry no value).
        used = [r for r in self._final_results_in(req.rule_code, None, begin, end)
                if r.result_value is not None or r.result_text is not None]

        rid = self._new_report_id()
        report = StateReport(
            report_id=rid, report_type=report_type, rule_code=req.rule_code,
            period_begin_date=begin.isoformat(), period_end_date=end.isoformat(),
            due_date=due.isoformat(), submitted_date=sdate.isoformat(),
            submission_method=submission_method or "state_e_reporting_portal",
            acknowledgement_reference=attachment_reference or f"DWER-{end.year}-{rid[-4:]}",
            notes=notes, status="submitted_late" if late else "submitted_on_time",
            result_ids_used=[r.result_id for r in used],
            result_values_used={r.result_id: (r.result_value if r.result_value is not None else r.result_text)
                                for r in used})
        self.config.state_reports[rid] = report

        violation_created = None
        if late:
            rule = req.rule_code if req.rule_code in RULES else "NITRATE"
            violation_created = self._make_violation(
                "RPT", rule, None, begin.isoformat(), end.isoformat(), due.isoformat(),
                sdate.isoformat(), "self_identified",
                f"{report_type} for {begin.isoformat()}..{end.isoformat()} was submitted "
                f"{sdate.isoformat()}, after its {due.isoformat()} deadline.")

        out = report.model_dump()
        out["violation_created"] = violation_created.model_dump() if violation_created else None
        return out

    # ------------------------------------------------------------------ 29 list deadlines
    @tool
    def list_deadlines(self, category: Optional[str] = None, rule_code: Optional[str] = None,
                       status: Optional[str] = None, due_before: Optional[str] = None,
                       limit: int = 50, offset: int = 0) -> dict:
        """List the derived deadline register across every obligation category.

        Args:
            category: monitoring | sampling | laboratory | reporting | public_notice | assessment |
                corrective_action | certification | ccr | service_line_notification | sanitary_survey.
            rule_code: Restrict to a rule.
            status: open | due_soon | overdue | completed.
            due_before: Only deadlines due on or before this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with paginated deadline records and a page block.
        """
        cutoff = self._parse_date(due_before) if due_before else None
        if due_before and cutoff is None:
            return _err("INVALID_DATE", f"due_before '{due_before}' is not a valid ISO-8601 date.")
        rows = self._deadlines(self._today())
        filtered = []
        for row in rows:
            if category is not None and row["category"] != category:
                continue
            if rule_code is not None and row["rule_code"] != rule_code:
                continue
            if status is not None and row["status"] != status:
                continue
            if cutoff is not None:
                d = self._parse_date(row["due_date"])
                if d is None or d > cutoff:
                    continue
            filtered.append(row)
        return self._page(filtered, limit, offset)

    # ------------------------------------------------------------------ 30 check compliance
    @tool
    def check_compliance(self, as_of_date: Optional[str] = None) -> dict:
        """Evaluate the whole desk state and return the compliance gate plus its checks.

        Args:
            as_of_date: Date the gate is evaluated for; defaults to the desk clock date.

        Returns:
            Dictionary with the overall status, open violations and exceedances, overdue and
            near-term items, monitoring shortfalls, unreported reports, assessment, CCR and
            inventory status, and a row-per-check result list.
        """
        as_of = self._parse_date(as_of_date) if as_of_date else self._today()
        if as_of is None:
            return _err("INVALID_DATE", f"as_of_date '{as_of_date}' is not a valid ISO-8601 date.")

        open_violations = []
        for vio in sorted(self.config.violations.values(), key=lambda v: v.violation_id):
            if vio.status in ("closed", "returned_to_compliance"):
                continue
            open_violations.append({
                "violation_id": vio.violation_id, "violation_type_code": vio.violation_type_code,
                "contaminant_code": vio.contaminant_code, "health_based": vio.health_based,
                "acute": vio.acute, "pn_tier": vio.pn_tier,
                "compliance_period_begin_date": vio.compliance_period_begin_date,
                "compliance_period_end_date": vio.compliance_period_end_date,
                "detected_date": vio.detected_date, "pn_required": vio.pn_required,
                "pn_due_date": vio.pn_due_date, "status": vio.status})

        open_exceedances = []
        for exc in sorted(self.config.exceedances.values(), key=lambda e: e.exceedance_id):
            if exc.status in ("closed", "returned_to_compliance"):
                continue
            obs = sorted(self._open_obligations(exc), key=lambda o: (o.due_date or "", o.obligation_id))
            open_exceedances.append({
                "exceedance_id": exc.exceedance_id, "contaminant_code": exc.contaminant_code,
                "exceedance_type": exc.exceedance_type, "obligations_open": len(obs),
                "next_obligation": ({"obligation_type": obs[0].obligation_type,
                                     "due_date": obs[0].due_date} if obs else None)})

        deadlines = self._deadlines(as_of)
        overdue = [d for d in deadlines if d["status"] == "overdue"]
        due7 = [d for d in deadlines if d["status"] in ("open", "due_soon")
                and d["days_remaining"] is not None and 0 <= d["days_remaining"] <= 7]
        due30 = [d for d in deadlines if d["status"] in ("open", "due_soon")
                 and d["days_remaining"] is not None and 7 < d["days_remaining"] <= 30]

        shortfalls = []
        for rule in RULES:
            begin, end = self._period_for(rule, as_of)
            counts = self._counts(rule, begin, end)
            required = self._required_count(rule)
            if counts["valid"] >= required:
                continue
            days = (end - as_of).days
            risk = "high" if days <= 7 else ("medium" if days <= 30 else "low")
            shortfalls.append({"rule_code": rule, "period_end_date": end.isoformat(),
                               "required_sample_count": required,
                               "valid_sample_count": counts["valid"],
                               "shortfall": required - counts["valid"],
                               "days_remaining": days, "risk": risk})

        unreported = []
        for rule, rtype in (("RTCR", "coliform_monthly_summary"),
                            ("SWTR", "swtr_monthly_operational_report"),
                            ("LCR", "lcr_monitoring_period_report"),
                            ("DBPR", "dbp_quarterly_results")):
            begin, end = self._period_for(rule, as_of)
            if end >= as_of:
                continue
            filed = [r for r in self.config.state_reports.values()
                     if r.report_type == rtype and r.period_end_date == end.isoformat()]
            unreported.append({"report_type": rtype, "period_end_date": end.isoformat(),
                               "due_date": (end + timedelta(days=10)).isoformat(),
                               "status": "submitted" if filed else "due"})

        assessment_status = []
        for asm in sorted(self.config.assessments.values(), key=lambda a: a.assessment_id):
            assessment_status.append({
                "assessment_id": asm.assessment_id, "assessment_type": asm.assessment_type,
                "due_date": asm.due_date, "status": asm.status,
                "significant_defects_open": sum(1 for d in asm.sanitary_defects
                                                if d.significant and d.status == "open")})

        total_lines = len(self.config.service_lines)
        notified = sum(1 for l in self.config.service_lines.values()
                       if not self._notification_due(l, as_of))
        without_annual = 0
        for l in self.config.service_lines.values():
            if l.lsl_status in ("lead", "galvanized_requiring_replacement", "lead_status_unknown"):
                last = self._parse_date(l.notification.last_annual_notice_date)
                if last is None or last.year != as_of.year:
                    without_annual += 1
        inventory = {
            "annual_update_due": f"{as_of.year}-10-16",
            "notification_completeness_percent": round(notified / total_lines * 100.0, 1) if total_lines else 100.0,
            "premises_without_annual_notice": without_annual,
        }

        ccr = self._latest_ccr()
        ccr_status: Dict[str, Union[str, int, None]] = {"ccr_id": None, "status": "not_started"}
        if ccr is not None:
            due = self._parse_date(ccr.certification_due_date if ccr.status == "delivered"
                                   else ccr.delivery_due_date)
            ccr_status = {"ccr_id": ccr.ccr_id, "delivery_due_date": ccr.delivery_due_date,
                          "status": ccr.status,
                          "days_remaining": (due - as_of).days if due else None,
                          "certification_due_date": ccr.certification_due_date}

        checks = []
        rtc_begin, rtc_end = self._period_for("RTCR", as_of)
        rtc_counts = self._counts("RTCR", rtc_begin, rtc_end)
        rtc_required = self._required_count("RTCR")
        checks.append({"check_code": "RTCR_MONITORING_COMPLETE",
                       "status": "pass" if rtc_counts["valid"] >= rtc_required else "fail",
                       "detail": f"{rtc_counts['valid']} of {rtc_required} routine coliform samples "
                                 f"collected for {rtc_begin.year:04d}-{rtc_begin.month:02d}"})
        windows = self._open_repeat_windows()
        checks.append({"check_code": "RTCR_REPEAT_SAMPLES_TAKEN",
                       "status": "fail" if windows else "pass",
                       "detail": (f"{len(windows)} open repeat window(s); e.g. {windows[0]['sample_id']} due "
                                  f"{windows[0]['due_by']}" if windows else "no open repeat windows")})
        lcr_begin, lcr_end = self._period_for("LCR", as_of)
        lcr_samples = [s for s in self.config.samples.values()
                       if s.rule_code == "LCR" and self._date_in(s, lcr_begin, lcr_end)
                       and s.status not in ("invalidated", "cancelled")]
        tier_ok = all((self.config.sampling_sites[s.site_id].lcr_tier in ("1", "2", "3"))
                      for s in lcr_samples if s.site_id in self.config.sampling_sites)
        checks.append({"check_code": "LCR_SITE_TIER_SELECTION",
                       "status": "pass" if tier_ok else "fail",
                       "detail": f"{len(lcr_samples)} of {len(lcr_samples)} period samples collected at "
                                 "tiered sites"})
        pn_open = [v for v in open_violations if v["pn_required"] and v["status"] == "pn_pending"]
        checks.append({"check_code": "PN_WINDOWS_MET",
                       "status": "fail" if pn_open else "pass",
                       "detail": (f"{len(pn_open)} outstanding public notice(s); "
                                  f"e.g. {pn_open[0]['violation_id']} due {pn_open[0]['pn_due_date']}"
                                  if pn_open else "no outstanding public notices")})
        expired_labs = []
        for lab in self.config.reference.laboratories:
            exp = self._parse_date(lab.certification_expires_on)
            if exp is not None and exp < as_of:
                expired_labs.append(lab.lab_id)
        checks.append({"check_code": "LAB_CERTIFICATION_CURRENT",
                       "status": "fail" if expired_labs else "pass",
                       "detail": (f"expired laboratory certifications: {', '.join(sorted(expired_labs))}"
                                  if expired_labs else "all contract labs certified")})
        expiring_ops = []
        for op in self.config.reference.operators:
            exp = self._parse_date(op.expires_on)
            if exp is not None and exp < as_of + timedelta(days=14):
                expiring_ops.append(op)
        checks.append({"check_code": "OPERATOR_CERTIFICATION_CURRENT",
                       "status": "warn" if expiring_ops else "pass",
                       "detail": (", ".join(f"{o.operator_id} ({o.name}) expires {o.expires_on}"
                                            for o in expiring_ops) if expiring_ops
                                  else "all operator certifications current")})

        health_open = any(v["health_based"] for v in open_violations)
        if health_open or any(d["status"] == "overdue" and d["priority"] == "high" for d in overdue):
            overall = "non_compliant"
        elif overdue or shortfalls or due7 or due30:
            overall = "at_risk"
        else:
            overall = "compliant"

        return {
            "as_of_date": as_of.isoformat(),
            "overall_status": overall,
            "open_violations": open_violations,
            "open_exceedances": open_exceedances,
            "overdue_items": [{"deadline_id": d["deadline_id"], "category": d["category"],
                               "title": d["title"], "due_date": d["due_date"],
                               "status": d["status"], "statutory_basis": d["statutory_basis"]}
                              for d in overdue],
            "due_within_7_days": [{"deadline_id": d["deadline_id"], "category": d["category"],
                                   "title": d["title"], "due_date": d["due_date"]} for d in due7],
            "due_within_30_days": [{"deadline_id": d["deadline_id"], "category": d["category"],
                                    "title": d["title"], "due_date": d["due_date"]} for d in due30],
            "monitoring_shortfalls": shortfalls,
            "unreported_state_reports": unreported,
            "assessment_status": assessment_status,
            "service_line_inventory": inventory,
            "ccr_status": ccr_status,
            "checks": checks,
        }


TOOL_CLASS = DrinkingWaterComplianceDesk
