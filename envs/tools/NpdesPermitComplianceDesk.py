from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ConfigDict

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data constants
# ---------------------------------------------------------------------------

POLLUTANTS = {
    "00310": {"parameter_name": "BOD5", "units": "mg/L", "method_basis": "5-day BOD"},
    "00340": {"parameter_name": "COD", "units": "mg/L", "method_basis": "dichromate"},
    "00530": {"parameter_name": "TSS", "units": "mg/L", "method_basis": "gravimetric"},
    "00400": {"parameter_name": "pH", "units": "s.u.", "method_basis": "electrometric"},
    "00610": {"parameter_name": "Ammonia-N", "units": "mg/L", "method_basis": "colorimetric"},
    "00625": {"parameter_name": "TRC", "units": "\u00b5g/L", "method_basis": "amperometric"},
    "50050": {"parameter_name": "Flow", "units": "MGD", "method_basis": "flow meter"},
    "00556": {"parameter_name": "Oil&Grease", "units": "mg/L", "method_basis": "gravimetric"},
    "00665": {"parameter_name": "TP", "units": "mg/L", "method_basis": "colorimetric"},
    "00600": {"parameter_name": "TN", "units": "mg/L", "method_basis": "colorimetric"},
    "01042": {"parameter_name": "Copper", "units": "\u00b5g/L", "method_basis": "ICP"},
    "01090": {"parameter_name": "Zinc", "units": "\u00b5g/L", "method_basis": "ICP"},
    "31616": {"parameter_name": "E.coli", "units": "cfu/100mL", "method_basis": "membrane filter"},
    "00300": {"parameter_name": "DO", "units": "mg/L", "method_basis": "Winkler"},
    "00078": {"parameter_name": "Temperature", "units": "\u00b0C", "method_basis": "thermometric"},
    "00605": {"parameter_name": "Nitrate-N", "units": "mg/L", "method_basis": "colorimetric"},
}

LIMIT_TYPES = [
    {"code": "daily_max"}, {"code": "monthly_avg"}, {"code": "30d_avg"},
    {"code": "7d_avg"}, {"code": "annual_avg"}, {"code": "instant_min"},
    {"code": "instant_max"},
]

BASIS = [
    {"code": "technology_elg"},
    {"code": "water_quality_rp"},
    {"code": "production_based"},
]

ELG_CITATIONS = [
    {"citation": "40 CFR 433", "name": "Metal Finishing"},
    {"citation": "40 CFR 437", "name": "Centralized Waste Treatment"},
    {"citation": "40 CFR 420", "name": "Iron & Steel"},
    {"citation": "40 CFR 419", "name": "Petroleum Refining"},
    {"citation": "40 CFR 432", "name": "Meat Products"},
    {"citation": "40 CFR 429", "name": "Timber"},
    {"citation": "40 CFR 414", "name": "Organic Chemicals"},
    {"citation": "40 CFR 471", "name": "Oil & Gas/Coal Mining"},
    {"citation": "40 CFR 464", "name": "Metal Molding/Casting"},
    {"citation": "40 CFR 430", "name": "Pulp, Paper & Paperboard"},
]

MONITORING_FREQUENCIES = [
    {"code": "daily"}, {"code": "weekly"}, {"code": "monthly"}, {"code": "quarterly"},
    {"code": "semiannual"}, {"code": "annual"}, {"code": "continuous"},
]

SAMPLE_TYPES = [{"code": "composite"}, {"code": "grab"}]

ENFORCEMENT_TYPES = [
    {"code": "notice_of_violation"}, {"code": "administrative_compliance_order"},
    {"code": "administrative_penalty"}, {"code": "field_citation"},
    {"code": "emergency_action"},
]

REPORT_TYPES = [
    {"code": "bypass"}, {"code": "upset"}, {"code": "unauthorized_discharge"},
    {"code": "noncompliance_notice"}, {"code": "section_308_info"},
]

MILESTONE_ACTION_TYPES = [
    {"code": "engineering_design"}, {"code": "construction_start"},
    {"code": "construction_complete"}, {"code": "best_available_tech_install"},
    {"code": "interim_effluent_limit_achieved"}, {"code": "final_effluent_limit"},
    {"code": "complete_wet_test"}, {"code": "submit_certification"},
    {"code": "operator_certification"},
]

PERMIT_STATUSES = [
    {"code": "proposed"}, {"code": "final_issued"}, {"code": "renewal_pending"},
    {"code": "administratively_continued"}, {"code": "terminated"},
]

DEADLINE_RULES = [
    {"code": "dmr_due", "basis": "40 CFR 122.41"},
    {"code": "bypass_24h", "basis": "40 CFR 122.41(m)"},
    {"code": "bypass_5d", "basis": "40 CFR 122.41(m)"},
    {"code": "citizen_suit_60d", "basis": "CWA \u00a7505"},
    {"code": "renewal_180d", "basis": "40 CFR 122.21(d)"},
    {"code": "msgp_annual_report_0130", "basis": "2021 MSGP"},
    {"code": "milestone_due", "basis": "40 CFR 122.41(l)"},
    {"code": "response_due", "basis": "permit action"},
]

# MSGP benchmark values (2021 MSGP Table subset), used for stormwater benchmarks.
MSGP_BENCHMARKS = {
    "00530": {"value": 100, "units": "mg/L"},
    "01042": {"value": 14.0, "units": "\u00b5g/L"},
    "01090": {"value": 120.0, "units": "\u00b5g/L"},
    "00310": {"value": 30.0, "units": "mg/L"},
    "00665": {"value": 1.0, "units": "mg/L"},
    "00605": {"value": 10.0, "units": "mg/L"},
}

REFERENCE_TABLES = {
    "pollutants": [{"parameter_code": k, **v} for k, v in POLLUTANTS.items()],
    "limit_types": LIMIT_TYPES,
    "basis": BASIS,
    "elg_citations": ELG_CITATIONS,
    "monitoring_frequencies": MONITORING_FREQUENCIES,
    "sample_types": SAMPLE_TYPES,
    "enforcement_types": ENFORCEMENT_TYPES,
    "report_types": REPORT_TYPES,
    "milestone_action_types": MILESTONE_ACTION_TYPES,
    "permit_statuses": PERMIT_STATUSES,
    "deadline_rules": DEADLINE_RULES,
}

VALID_LIMIT_TYPES = {r["code"] for r in LIMIT_TYPES}
VALID_MONITORING_FREQUENCIES = {r["code"] for r in MONITORING_FREQUENCIES}
VALID_SAMPLE_TYPES = {r["code"] for r in SAMPLE_TYPES}
VALID_BASIS = {r["code"] for r in BASIS}
VALID_ENFORCEMENT_TYPES = {r["code"] for r in ENFORCEMENT_TYPES}
VALID_MILESTONE_ACTION_TYPES = {r["code"] for r in MILESTONE_ACTION_TYPES}
VALID_PERMIT_STATUSES = {r["code"] for r in PERMIT_STATUSES}
VALID_DMR_STATUSES = {"draft", "prepared", "submitted", "certified", "late", "certified_late"}
POPULATED_MSGP_BENCHMARKS = set(MSGP_BENCHMARKS.keys())


def _err(code: str, message: str, status: int = 422, **extra) -> dict:
    body = {"code": code, "message": message, "status": status}
    body.update(extra)
    return {"error": body}


def _parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 date/datetime into a datetime."""
    v = value.strip()
    v = v.replace("Z", "+00:00") if v.endswith("Z") else v
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})$", v)
        if m:
            return datetime.strptime(v, "%Y-%m-%d")
        raise ValueError(f"Invalid ISO date: {value}")


def _date_only(value: str) -> str:
    return _parse_iso(value).strftime("%Y-%m-%d")


def _add_days(value: str, days: int) -> str:
    return (_parse_iso(value) + timedelta(days=days)).strftime("%Y-%m-%d")


def _callable_days_between(a: str, b: str) -> int:
    da = _parse_iso(a).date()
    db = _parse_iso(b).date()
    return (db - da).days


def _validate_date(value, field: str):
    if value is None:
        return None
    try:
        return _date_only(value)
    except ValueError as exc:
        raise ValueError(f"{field}: {value} is not a valid date ({exc})")


def _cmp_dates(a: str, b: str) -> int:
    da = _parse_iso(a).date()
    db = _parse_iso(b).date()
    return (da > db) - (da < db)


def json_text(obj) -> str:
    """Flatten an object into a searchable lowercase string."""
    return " ".join(str(v).lower() for v in _flatten(obj))


def _flatten(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _flatten(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _flatten(v)
    else:
        yield node


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class PolicyWindows(BaseModel):
    """Policy constants from which all compliance clocks are derived."""
    model_config = ConfigDict(populate_by_name=True)
    electronic_dmr_due_day: int = Field(default=15, ge=1, le=28, description="Day of month electronic DMRs are due")
    renewal_advance_days: int = Field(default=180, ge=0, description="Days before expiry the renewal window opens")
    comment_days: int = Field(default=30, ge=0, description="Public comment period length in days")
    bypass_24h_hours: int = Field(default=24, ge=0, description="Hours for verbal bypass notification")
    bypass_5d_days: int = Field(default=5, ge=0, description="Days for written bypass notification")
    citizen_suit_60d_days: int = Field(default=60, ge=0, description="Days in the citizen-suit notice window")
    msgp_annual_report_due_month_day: str = Field(default="01-30", pattern=r"^\d{2}-\d{2}$", description="Month-day the MSGP annual report is due")


class FacilityProfile(BaseModel):
    """The operator's identity and the single simulated clock."""
    model_config = ConfigDict(populate_by_name=True)
    facility_id: str = Field(default="fac-001", description="Internal facility identifier")
    facility_name: str = Field(default="Example Manufacturing", description="Facility legal name")
    npdes_pd_id: str = Field(default="VA0001234", description="NPDES permit number")
    permit_type: str = Field(default="individual", description="Type of principal permit")
    authorized_state: str = Field(default="VA", description="CWA-authorized state")
    epa_region: str = Field(default="Region 3", description="EPA region")
    is_major: bool = Field(default=True, description="Whether the facility is a major discharger")
    mailing_address: str = Field(default="123 Main St", description="Mailing address")
    facility_address: str = Field(default="456 Plant Rd", description="Physical address")
    contact_name: str = Field(default="Jane Operator", description="Primary contact")
    contact_email: str = Field(default="ops@facility.tld", description="Contact email")
    netdmr_user: str = Field(default="netdmr@facility.tld", description="Electronic signature identity")
    electronic_reporting_enabled: bool = Field(default=True, description="Whether NetDMR electronic reporting is active")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Policy constants")


class MonitoringRequirement(BaseModel):
    """A monitoring requirement assigned to an outfall."""
    model_config = ConfigDict(populate_by_name=True)
    parameter_code: str = Field(..., description="EPA 5-digit parameter code")
    frequency: str = Field(..., description="Monitoring frequency")
    sample_type: str = Field(..., description="composite or grab")


class Outfall(BaseModel):
    """A single permitted discharge point."""
    model_config = ConfigDict(populate_by_name=True)
    outfall_id: str = Field(..., description="Unique outfall identifier")
    permit_id: str = Field(..., description="Parent permit")
    outfall_number: str = Field(..., description="Outfall label, e.g. OUT001")
    receiving_water: str = Field(..., description="Receiving waterbody")
    design_flow_mgd: float = Field(default=0.0, ge=0, description="Design flow in MGD")
    lat: Optional[float] = Field(default=None, description="Latitude")
    lon: Optional[float] = Field(default=None, description="Longitude")
    status: str = Field(default="active", description="Outfall operational status")
    monitoring_requirements: List[MonitoringRequirement] = Field(default_factory=list, description="Monitoring requirements")


class EffluentLimit(BaseModel):
    """One numeric discharge limit on an outfall."""
    model_config = ConfigDict(populate_by_name=True)
    limit_id: str = Field(..., description="Unique limit identifier")
    permit_id: str = Field(..., description="Parent permit")
    outfall_id: str = Field(..., description="Outfall to which the limit applies")
    parameter_code: str = Field(..., description="EPA 5-digit parameter code")
    parameter_name: str = Field(..., description="Parameter name")
    limit_type: str = Field(..., description="Limit type")
    limit_value: float = Field(..., description="Numeric limit value")
    limit_units: str = Field(..., description="Units of measure")
    basis: str = Field(..., description="technology_elg, water_quality_rp, production_based")
    elg_cfr_citation: Optional[str] = Field(default=None, description="CFR citation")
    monitoring_frequency: str = Field(..., description="Monitoring frequency")
    sample_type: str = Field(..., description="composite or grab")
    monitoring_location: Optional[str] = Field(default=None, description="Where the sample is taken")
    active: bool = Field(default=True, description="Whether the limit is in effect")
    superseded_by: Optional[str] = Field(default=None, description="limit_id of replacement, if any")


class ComplianceScheduleMilestone(BaseModel):
    """A dated action item from the permit's compliance schedule."""
    model_config = ConfigDict(populate_by_name=True)
    milestone_id: str = Field(..., description="Unique milestone identifier")
    permit_id: str = Field(..., description="Parent permit")
    action_type: str = Field(..., description="Milestone action type")
    description: str = Field(default="", description="Description of the required action")
    due_date: str = Field(..., description="Due date")
    status: str = Field(default="not_due", description="not_due, pending, overdue, or completed")
    completed_date: Optional[str] = Field(default=None, description="Date completed, if any")
    enforcement_flag: bool = Field(default=False, description="True if completed late")

    @property
    def action_type_valid(self) -> bool:
        return self.action_type in VALID_MILESTONE_ACTION_TYPES


class DischargePermit(BaseModel):
    """The root aggregate: an individual or stormwater permit."""
    model_config = ConfigDict(populate_by_name=True)
    permit_id: str = Field(..., description="Unique permit identifier")
    permit_number: str = Field(..., description="NPDES permit number")
    permit_type: str = Field(..., description="individual or stormwater_msgp")
    permit_status: str = Field(default="final_issued", description="Permit status")
    issuing_authority: str = Field(default="state", description="epa or state")
    issue_date: Optional[str] = Field(default=None, description="Date issued")
    effective_date: Optional[str] = Field(default=None, description="Date effective")
    expiration_date: Optional[str] = Field(default=None, description="Date expires")
    term_years: int = Field(default=5, ge=0, description="Permit term in years")
    receiving_water: Optional[str] = Field(default=None, description="Receiving waterbody")
    renewed_by: Optional[str] = Field(default=None, description="permit_id of the successor permit")
    status_reason: Optional[str] = Field(default=None, description="Rationale for current status")
    outfalls: List[Outfall] = Field(default_factory=list, description="Outfalls tied to the permit")
    limits: List[EffluentLimit] = Field(default_factory=list, description="Effluent limits tied to the permit")
    compliance_schedule: List[ComplianceScheduleMilestone] = Field(default_factory=list, description="Compliance schedule milestones")


class SampleMeasurement(BaseModel):
    """A single laboratory result."""
    model_config = ConfigDict(populate_by_name=True)
    sample_id: str = Field(..., description="Unique sample identifier")
    outfall_id: str = Field(..., description="Outfall where sampled")
    parameter_code: str = Field(..., description="EPA parameter code")
    sample_date: str = Field(..., description="Date sampled")
    measured_value: float = Field(..., description="Measured numeric result")
    measured_units: str = Field(..., description="Units of the result")
    lab: str = Field(default="", description="Laboratory")
    method_code: Optional[str] = Field(default=None, description="Analytical method code")
    result_qualifier: Optional[str] = Field(default=None, description="Qualifier, e.g. ND")
    reportable: bool = Field(default=True, description="Whether reportable on a DMR")
    superseded_by: Optional[str] = Field(default=None, description="Replacement sample_id, if any")
    notes: Optional[str] = Field(default=None, description="Free-text notes")


class Exceedance(BaseModel):
    """A detected violation of an effluent limit on a DMR."""
    model_config = ConfigDict(populate_by_name=True)
    exceedance_id: str = Field(..., description="Unique exceedance identifier")
    dmr_id: str = Field(..., description="Parent DMR")
    parameter_code: str = Field(..., description="Parameter that exceeded the limit")
    limit_type: str = Field(..., description="Type of limit violated")
    limit_value: float = Field(..., description="The applicable limit value")
    measured_value: float = Field(..., description="Measured result that violated the limit")
    exceedance_date: str = Field(..., description="Date of the exceeding sample")
    reported: bool = Field(default=False, description="Whether the noncompliance notice has been filed")
    report_deadline: Optional[str] = Field(default=None, description="Derived notice deadline")
    report_submitted: Optional[str] = Field(default=None, description="Date the notice was filed, if any")
    notes: Optional[str] = Field(default=None, description="Notes on the reporting")


class LimitComparison(BaseModel):
    """Per-parameter comparison of measured vs limit for a DMR."""
    model_config = ConfigDict(populate_by_name=True)
    parameter_code: str = Field(..., description="Parameter code")
    parameter_name: str = Field(..., description="Parameter name")
    limit_type: str = Field(..., description="Limit type")
    limit_value: float = Field(..., description="Limit value")
    limit_units: str = Field(..., description="Limit units")
    outfall_id: str = Field(default="", description="Outfall the limit applies to")
    sample_count: int = Field(default=0, ge=0, description="Number of samples in the period")
    measured_max: Optional[float] = Field(default=None, description="Maximum measured value")
    measured_avg: Optional[float] = Field(default=None, description="Average measured value")
    measured_min: Optional[float] = Field(default=None, description="Minimum measured value")
    exceeded: bool = Field(default=False, description="Whether the limit was exceeded")


class DischargeMonitoringReport(BaseModel):
    """The filed aggregate of sample results vs limits for one reporting period."""
    model_config = ConfigDict(populate_by_name=True)
    dmr_id: str = Field(..., description="Unique DMR identifier")
    permit_id: str = Field(..., description="Parent permit")
    reporting_period_type: str = Field(..., description="monthly, quarterly, semiannual, annual")
    reporting_period_start: str = Field(..., description="First day of the period")
    reporting_period_end: str = Field(..., description="Last day of the period")
    due_date: str = Field(..., description="Derived electronic filing deadline")
    no_discharge: bool = Field(default=False, description="Whether no discharge occurred")
    limit_comparisons: List[LimitComparison] = Field(default_factory=list, description="Per-parameter comparisons")
    exceedances: List[Exceedance] = Field(default_factory=list, description="Exceedance records")
    status: str = Field(default="draft", description="draft, prepared, submitted, certified, late, certified_late")
    submitted_date: Optional[str] = Field(default=None, description="Date electronically filed")
    signed_by: Optional[str] = Field(default=None, description="Signatory identity")
    electronic_system: str = Field(default="netdmr", description="Electronic submission system")
    confirmation_id: Optional[str] = Field(default=None, description="System confirmation identifier")
    digital_signature: Optional[str] = Field(default=None, description="Digital signature record")


class DischargeReport(BaseModel):
    """A bypass, upset, or unauthorized discharge report with its clocks."""
    model_config = ConfigDict(populate_by_name=True)
    report_id: str = Field(..., description="Unique report identifier")
    outfall_id: str = Field(..., description="Outfall involved")
    report_type: str = Field(..., description="bypass, upset, or unauthorized_discharge")
    occurrence_date_time: str = Field(..., description="Date/time of occurrence")
    discovery_date_time: str = Field(..., description="Date/time the facility learned of it")
    discovery_date: str = Field(..., description="Calendar date of discovery")
    reason: Optional[str] = Field(default=None, description="Reason for the discharge")
    permit_id: Optional[str] = Field(default=None, description="Parent permit")
    deadline_24h: str = Field(..., alias="24h_deadline", description="Verbal notification deadline")
    deadline_5d: str = Field(..., alias="5d_deadline", description="Written report deadline")
    verbal_notified: bool = Field(default=False, description="Whether the 24h verbal notification was made")
    written_report_submitted: bool = Field(default=False, description="Whether the 5-day written report was filed")
    status: str = Field(default="open", description="Report status")


class EnforcementAction(BaseModel):
    """An inbound agency action with a response deadline."""
    model_config = ConfigDict(populate_by_name=True)
    enforcement_id: str = Field(..., description="Unique enforcement identifier")
    permit_id: str = Field(..., description="Parent permit")
    action_type: str = Field(..., description="notice_of_violation, ACO, penalty, citation, emergency_action")
    issued_by: str = Field(..., description="Agency that issued the action")
    issued_date: str = Field(..., description="Date issued")
    response_due_date: str = Field(..., description="Response deadline")
    description: str = Field(default="", description="Description of the alleged violation")
    penalty_amount_usd: Optional[float] = Field(default=None, ge=0, description="Penalty amount in USD")
    status: str = Field(default="open", description="open, responded, settled, resolved, overdue")
    response_submitted: Optional[str] = Field(default=None, description="Date the response was filed, if any")
    response_text: Optional[str] = Field(default=None, description="Text of the response, if any")


class CitizenSuitNotice(BaseModel):
    """A CWA section 505 citizen-suit notice with a 60-day clock."""
    model_config = ConfigDict(populate_by_name=True)
    notice_id: str = Field(..., description="Unique notice identifier")
    permit_id: str = Field(..., description="Parent permit")
    claimant: str = Field(..., description="Party filing the notice")
    notice_date: str = Field(..., description="Date the notice was given")
    sixty_day_deadline: str = Field(..., description="notice_date + 60 days")
    suit_filed: bool = Field(default=False, description="Whether a suit has been filed")
    status: str = Field(default="open", description="open or resolved")


class PermitRenewal(BaseModel):
    """The renewal application lifecycle."""
    model_config = ConfigDict(populate_by_name=True)
    renewal_id: str = Field(..., description="Unique renewal identifier")
    permit_id: str = Field(..., description="Parent permit")
    application_due_date: str = Field(..., description="Effective expiry minus 180 days")
    application_submitted_date: Optional[str] = Field(default=None, description="Date the application was filed")
    application_status: str = Field(default="not_due", description="not_due, due, submitted, draft_permit_noticed, final_decision")
    draft_public_notice_date: Optional[str] = Field(default=None, description="Date the draft was publicly noticed")
    comment_period_end: Optional[str] = Field(default=None, description="draft notice + 30 days")
    final_decision_date: Optional[str] = Field(default=None, description="Date of the final renewal decision")
    renewed_permit_id: Optional[str] = Field(default=None, description="permit_id of the renewed permit")


class StormwaterBenchmarkQuarter(BaseModel):
    """A quarterly MSGP benchmark sampling result."""
    model_config = ConfigDict(populate_by_name=True)
    quarter: str = Field(..., description="Quarter identifier, e.g. Q1-2031")
    parameter_code: str = Field(..., description="Parameter code")
    result: float = Field(..., description="Measured result")
    units: str = Field(..., description="Units")
    compliant: bool = Field(..., description="Whether the result is below the benchmark")
    benchmark_value: float = Field(..., description="The applicable MSGP benchmark value")


class StormwaterCoverage(BaseModel):
    """The MSGP stormwater coverage record."""
    model_config = ConfigDict(populate_by_name=True)
    coverage_id: str = Field(..., description="Unique coverage identifier")
    permit_id: str = Field(..., description="Parent stormwater permit")
    noi_submitted_date: str = Field(..., description="Date the NOI was submitted")
    noe_confirmation: Optional[str] = Field(default=None, description="NOE confirmation identifier")
    coverage_effective_date: str = Field(..., description="Date coverage became effective")
    benchmark_quarters: List[StormwaterBenchmarkQuarter] = Field(default_factory=list, description="Quarterly benchmark results")
    annual_report_year: Optional[str] = Field(default=None, description="Calendar year covered by the annual report")
    annual_report_due: Optional[str] = Field(default=None, description="Jan 30 of the year after the report year")
    annual_report_submitted: Optional[str] = Field(default=None, description="Date the annual report was filed, if any")
    additional_monitoring_required: bool = Field(default=False, description="Set when a benchmark is non-compliant")
    not_date: Optional[str] = Field(default=None, description="Date the NOT was filed, if any")
    status: str = Field(default="active", description="active or terminated")


class PermitState(BaseModel):
    """Top-level scenario model holding the complete desk state."""
    model_config = ConfigDict(populate_by_name=True)
    current_time: str = Field(default="2031-06-12", description="Current ISO-8601 date (the simulated clock)")
    profile: FacilityProfile = Field(default_factory=FacilityProfile, description="Facility identity profile")
    permits: Dict[str, DischargePermit] = Field(default_factory=dict, description="Permits keyed by permit_id")
    samples: Dict[str, SampleMeasurement] = Field(default_factory=dict, description="Sample measurements keyed by sample_id")
    dmrs: Dict[str, DischargeMonitoringReport] = Field(default_factory=dict, description="DMRs keyed by dmr_id")
    discharge_reports: Dict[str, DischargeReport] = Field(default_factory=dict, description="Discharge reports keyed by report_id")
    enforcement_actions: Dict[str, EnforcementAction] = Field(default_factory=dict, description="Enforcement actions keyed by enforcement_id")
    citizen_suit_notices: Dict[str, CitizenSuitNotice] = Field(default_factory=dict, description="Citizen suit notices keyed by notice_id")
    renewals: Dict[str, PermitRenewal] = Field(default_factory=dict, description="Renewals keyed by renewal_id")
    stormwater_coverages: Dict[str, StormwaterCoverage] = Field(default_factory=dict, description="Stormwater coverages keyed by coverage_id")

    # ID counters
    sample_seq: int = Field(default=0, ge=0, description="Sample ID counter")
    dmr_seq: int = Field(default=0, ge=0, description="DMR ID counter")
    report_seq: int = Field(default=0, ge=0, description="Discharge report ID counter")
    enforcement_seq: int = Field(default=0, ge=0, description="Enforcement action ID counter")
    notice_seq: int = Field(default=0, ge=0, description="Citizen suit notice ID counter")
    renewal_seq: int = Field(default=0, ge=0, description="Renewal ID counter")
    coverage_seq: int = Field(default=0, ge=0, description="Coverage ID counter")
    limit_seq: int = Field(default=0, ge=0, description="Limit ID counter")
    outfall_seq: int = Field(default=0, ge=0, description="Outfall ID counter")
    milestone_seq: int = Field(default=0, ge=0, description="Milestone ID counter")
    exceedance_seq: int = Field(default=0, ge=0, description="Exceedance ID counter")
    permit_seq: int = Field(default=0, ge=0, description="Permit ID counter")
    deadline_seq: int = Field(default=0, ge=0, description="Derived deadline sequence (transient)")


DATABASE_SCHEMA = [
    PolicyWindows, FacilityProfile, MonitoringRequirement, Outfall, EffluentLimit,
    ComplianceScheduleMilestone, DischargePermit, SampleMeasurement, Exceedance,
    LimitComparison, DischargeMonitoringReport, DischargeReport, EnforcementAction,
    CitizenSuitNotice, PermitRenewal, StormwaterBenchmarkQuarter, StormwaterCoverage,
    PermitState,
]

AUTHORING_POLICY = {
    "seed": [
        "/profile", "/samples", "/dmrs", "/discharge_reports",
        "/enforcement_actions", "/citizen_suit_notices", "/renewals",
        "/stormwater_coverages",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/permits/*/permit_id", "/permits/*/permit_number", "/permits/*/permit_type",
        "/samples/*/sample_id", "/dmrs/*/dmr_id", "/discharge_reports/*/report_id",
        "/enforcement_actions/*/enforcement_id", "/citizen_suit_notices/*/notice_id",
        "/renewals/*/renewal_id", "/stormwater_coverages/*/coverage_id",
        "/profile/facility_id", "/profile/npdes_pd_id",
    ],
    "collections": {
        "/permits": {"key": "permit_id", "counter": "/permit_seq"},
        "/samples": {"key": "sample_id", "counter": "/sample_seq"},
        "/dmrs": {"key": "dmr_id", "counter": "/dmr_seq"},
        "/discharge_reports": {"key": "report_id", "counter": "/report_seq"},
        "/enforcement_actions": {"key": "enforcement_id", "counter": "/enforcement_seq"},
        "/citizen_suit_notices": {"key": "notice_id", "counter": "/notice_seq"},
        "/renewals": {"key": "renewal_id", "counter": "/renewal_seq"},
        "/stormwater_coverages": {"key": "coverage_id", "counter": "/coverage_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-specific integrity checks for authoring edits."""
    after_permits = {p.get("permit_id"): p for p in after.get("permits", {}).values()}

    # No permit_id may be linked via renewed_by to an unknown permit.
    for pid, permit in after_permits.items():
        renewed_by = permit.get("renewed_by")
        if renewed_by and renewed_by not in after_permits:
            raise ValueError(
                f"Permit {pid} has renewed_by={renewed_by}, which is not an existing permit. "
                "Link renewed_by to an existing permit_id."
            )

    if mode == "seed":
        return

    # Conflict detection: identity copy of an active permit_number duplicated.
    active_numbers = {}
    for pid, permit in after_permits.items():
        if permit.get("permit_status") == "terminated":
            continue
        num = permit.get("permit_number")
        if not num:
            continue
        if num in active_numbers and active_numbers[num] != pid:
            raise ValueError(
                f"Active permit_number {num} is held by both {active_numbers[num]} and {pid}. "
                "An NPDES permit number must belong to exactly one active permit."
            )
        active_numbers[num] = pid


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class NpdesPermitComplianceDesk:
    """Operator workspace for one industrial discharge facility's NPDES compliance desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PermitState(**config)
        self._bootstrap()

    # -- internal helpers ---------------------------------------------------

    def _bootstrap(self):
        if not self.config.permits and not self.config.samples and not self.config.dmrs:
            self._seed_default_world()

    def _seed_default_world(self):
        """Create the operator's default permit, limits, outfall, and samples."""
        permit = DischargePermit(
            permit_id="perm-001",
            permit_number=self.config.profile.npdes_pd_id,
            permit_type="individual",
            permit_status="final_issued",
            issuing_authority="state",
            issue_date="2026-05-01",
            effective_date="2026-06-01",
            expiration_date="2031-05-31",
            term_years=5,
            receiving_water="James River",
        )
        outfall = Outfall(
            outfall_id="out-001",
            permit_id="perm-001",
            outfall_number="OUT001",
            receiving_water="James River",
            design_flow_mgd=2.5,
            status="active",
            monitoring_requirements=[
                MonitoringRequirement(parameter_code="00530", frequency="monthly", sample_type="composite"),
                MonitoringRequirement(parameter_code="00610", frequency="monthly", sample_type="composite"),
                MonitoringRequirement(parameter_code="00340", frequency="monthly", sample_type="composite"),
                MonitoringRequirement(parameter_code="50050", frequency="continuous", sample_type="grab"),
            ],
        )
        limit1 = EffluentLimit(
            limit_id="lim-001", permit_id="perm-001", outfall_id="out-001",
            parameter_code="00530", parameter_name="TSS", limit_type="daily_max",
            limit_value=80, limit_units="mg/L", basis="technology_elg",
            elg_cfr_citation="40 CFR 437", monitoring_frequency="monthly",
            sample_type="composite", monitoring_location="outfall",
        )
        limit2 = EffluentLimit(
            limit_id="lim-002", permit_id="perm-001", outfall_id="out-001",
            parameter_code="00610", parameter_name="Ammonia-N", limit_type="monthly_avg",
            limit_value=4.0, limit_units="mg/L", basis="water_quality_rp",
            monitoring_frequency="monthly", sample_type="composite",
            monitoring_location="outfall",
        )
        limit3 = EffluentLimit(
            limit_id="lim-003", permit_id="perm-001", outfall_id="out-001",
            parameter_code="00340", parameter_name="COD", limit_type="daily_max",
            limit_value=300, limit_units="mg/L", basis="technology_elg",
            elg_cfr_citation="40 CFR 437", monitoring_frequency="monthly",
            sample_type="composite", monitoring_location="outfall",
        )
        limit4 = EffluentLimit(
            limit_id="lim-004", permit_id="perm-001", outfall_id="out-001",
            parameter_code="50050", parameter_name="Flow", limit_type="monthly_avg",
            limit_value=3.0, limit_units="MGD", basis="technology_elg",
            monitoring_frequency="continuous", sample_type="grab",
            monitoring_location="flow meter",
        )
        permit.outfalls = [outfall]
        permit.limits = [limit1, limit2, limit3, limit4]

        samples = [
            SampleMeasurement(sample_id="smp-0001", outfall_id="out-001", parameter_code="00530",
                              sample_date="2031-04-15", measured_value=65, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM2540D"),
            SampleMeasurement(sample_id="smp-0002", outfall_id="out-001", parameter_code="00610",
                              sample_date="2031-04-15", measured_value=2.1, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM4500"),
            SampleMeasurement(sample_id="smp-0003", outfall_id="out-001", parameter_code="00340",
                              sample_date="2031-04-15", measured_value=180, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM5220"),
            SampleMeasurement(sample_id="smp-0004", outfall_id="out-001", parameter_code="00530",
                              sample_date="2031-05-22", measured_value=95, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM2540D"),
            SampleMeasurement(sample_id="smp-0005", outfall_id="out-001", parameter_code="00530",
                              sample_date="2031-05-01", measured_value=48, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM2540D"),
            SampleMeasurement(sample_id="smp-0006", outfall_id="out-001", parameter_code="00610",
                              sample_date="2031-05-22", measured_value=5.5, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM4500"),
            SampleMeasurement(sample_id="smp-0007", outfall_id="out-001", parameter_code="00340",
                              sample_date="2031-05-22", measured_value=340, measured_units="mg/L",
                              lab="Acme Labs", method_code="SM5220"),
            SampleMeasurement(sample_id="smp-0008", outfall_id="out-001", parameter_code="50050",
                              sample_date="2031-05-22", measured_value=2.2, measured_units="MGD",
                              lab="", method_code="flow meter"),
        ]
        self.config.permits["perm-001"] = permit
        self.config.sample_seq = 8
        self.config.permit_seq = 1
        self.config.limit_seq = 4
        self.config.outfall_seq = 1
        for s in samples:
            self.config.samples[s.sample_id] = s

        apr_dmr = DischargeMonitoringReport(
            dmr_id="dmr-00041",
            permit_id="perm-001",
            reporting_period_type="monthly",
            reporting_period_start="2031-04-01",
            reporting_period_end="2031-04-30",
            due_date="2031-05-15",
            status="certified",
            submitted_date="2031-05-12",
            signed_by=self.config.profile.netdmr_user,
            confirmation_id="CDX-0000AB12",
        )
        self.config.dmrs["dmr-00041"] = apr_dmr
        self.config.dmr_seq = 41

    # -- helpers ------------------------------------------------------------

    def _today(self) -> str:
        return _date_only(self.config.current_time)

    def _require_permit(self, permit_id: str) -> DischargePermit:
        permit = self.config.permits.get(permit_id)
        if permit is None:
            raise KeyError(permit_id)
        return permit

    def _require_outfall(self, outfall_id: str) -> Outfall:
        for permit in self.config.permits.values():
            for outfall in permit.outfalls:
                if outfall.outfall_id == outfall_id:
                    return outfall
        raise KeyError(outfall_id)

    def _due_date_for_period(self, reporting_period_end: str) -> str:
        end = _parse_iso(reporting_period_end).date()
        due_day = self.config.profile.policy_windows.electronic_dmr_due_day
        if end.month == 12:
            month, year = 1, end.year + 1
        else:
            month, year = end.month + 1, end.year
        try:
            return date(year, month, due_day).isoformat()
        except ValueError:
            return date(year, month, 28).isoformat()

    def _deadline_status(self, due_date: str) -> str:
        diff = _callable_days_between(self._today(), due_date)
        if diff < 0:
            return "overdue"
        if diff <= 30:
            return "due"
        return "not_due"

    def _effective_permit_status(self, permit: DischargePermit, as_of: Optional[str] = None) -> str:
        """Effective permit status: an expired, undecided individual permit is treated as
        administratively_continued until it is superseded by a renewed permit."""
        if permit.permit_status == "terminated":
            return "terminated"
        today = as_of or self._today()
        if (permit.permit_type == "individual" and permit.expiration_date
                and _cmp_dates(today, permit.expiration_date) > 0
                and not permit.renewed_by):
            return "administratively_continued"
        return permit.permit_status

    def _build_deadline(self, deadline_id, category, subject_type, subject_id,
                        obligation, basis, due_date, completed=False) -> dict:
        today = self._today()
        days_remaining = _callable_days_between(today, due_date)
        if completed:
            status = "completed"
        elif days_remaining < 0:
            status = "overdue"
        elif days_remaining <= 30:
            status = "due"
        else:
            status = "not_due"
        return {
            "deadline_id": deadline_id,
            "category": category,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "obligation": obligation,
            "basis": basis,
            "due_date": due_date,
            "days_remaining": days_remaining,
            "status": status,
        }

    def _suite_deadlines(self, filters: dict) -> List[dict]:
        category = filters.get("category")
        subject_type = filters.get("subject_type")
        subject_id = filters.get("subject_id")
        horizon_days = filters.get("horizon_days", 365)
        include_overdue = filters.get("include_overdue", True)

        out = []

        def matches(d):
            if category and d["category"] != category:
                return False
            if subject_type and d["subject_type"] != subject_type:
                return False
            if subject_id and d["subject_id"] != subject_id:
                return False
            if not include_overdue and d["status"] == "overdue":
                return False
            if horizon_days is not None and d["status"] not in ("overdue", "completed"):
                if d["days_remaining"] > horizon_days:
                    return False
            return True

        for dmr in self.config.dmrs.values():
            done = dmr.status in ("certified", "submitted", "certified_late")
            out.append(self._build_deadline(
                f"dl-dmr-{dmr.dmr_id}", "dmr", "dmr", dmr.dmr_id,
                f"File {dmr.reporting_period_end} DMR", "40 CFR 122.41",
                dmr.due_date, completed=done))

        for rep in self.config.discharge_reports.values():
            out.append(self._build_deadline(
                f"dl-bypass24-{rep.report_id}", "bypass", "discharge_report", rep.report_id,
                "24-hour verbal notification of discharge", "40 CFR 122.41(m)",
                _date_only(rep.deadline_24h), completed=rep.verbal_notified))
            out.append(self._build_deadline(
                f"dl-bypass5-{rep.report_id}", "bypass", "discharge_report", rep.report_id,
                "5-day written report of discharge", "40 CFR 122.41(m)",
                _date_only(rep.deadline_5d), completed=rep.written_report_submitted))

        for notice in self.config.citizen_suit_notices.values():
            out.append(self._build_deadline(
                f"dl-csn-{notice.notice_id}", "citizen_suit", "citizen_suit_notice", notice.notice_id,
                f"Respond to citizen suit notice from {notice.claimant} (CWA 505)",
                "CWA \u00a7505", notice.sixty_day_deadline, completed=notice.suit_filed))

        for renewal in self.config.renewals.values():
            done = renewal.application_status in ("submitted", "draft_permit_noticed", "final_decision")
            out.append(self._build_deadline(
                f"dl-ren-{renewal.renewal_id}", "renewal", "renewal", renewal.renewal_id,
                "Submit renewal application", "40 CFR 122.21(d)",
                renewal.application_due_date, completed=done))

        for permit in self.config.permits.values():
            for mil in permit.compliance_schedule:
                done = mil.status == "completed"
                out.append(self._build_deadline(
                    f"dl-mil-{mil.milestone_id}", "milestone", "milestone", mil.milestone_id,
                    f"Milestone: {mil.action_type}", "40 CFR 122.41(l)",
                    mil.due_date, completed=done))

        for enf in self.config.enforcement_actions.values():
            done = enf.status in ("responded", "settled", "resolved")
            out.append(self._build_deadline(
                f"dl-enf-{enf.enforcement_id}", "enforcement", "enforcement", enf.enforcement_id,
                f"Respond to {enf.action_type}", "enforcement action",
                enf.response_due_date, completed=done))

        for cov in self.config.stormwater_coverages.values():
            if cov.annual_report_due:
                done = cov.annual_report_submitted is not None or cov.status == "terminated"
                out.append(self._build_deadline(
                    f"dl-msgp-{cov.coverage_id}", "msgp_annual_report", "stormwater_coverage", cov.coverage_id,
                    "Submit MSGP annual report", "2021 MSGP",
                    cov.annual_report_due, completed=done))

        for dmr in self.config.dmrs.values():
            for exc in dmr.exceedances:
                if exc.reported:
                    continue
                out.append(self._build_deadline(
                    f"dl-exc-{exc.exceedance_id}", "exceedance", "exceedance", exc.exceedance_id,
                    f"Report exceedance of {exc.parameter_code}", "40 CFR 122.41",
                    exc.report_deadline or exc.exceedance_date, completed=False))

        matched = [d for d in out if matches(d)]
        matched.sort(key=lambda d: (d["due_date"], d["deadline_id"]))
        return matched

    # -- Discovery ----------------------------------------------------------

    @tool
    def get_facility_profile(self) -> dict:
        """Return the facility's identity, the simulated current date, and policy windows.

        Returns:
            Dictionary with the full facility profile including today and policy_windows.
        """
        p = self.config.profile
        return {
            **p.model_dump(),
            "today": self.config.current_time,
            "policy_windows": p.policy_windows.model_dump(),
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 20) -> dict:
        """Look up control vocabularies from the reference tables.

        Args:
            table: Reference table name (pollutants, limit_types, basis, elg_citations,
                monitoring_frequencies, sample_types, enforcement_types, report_types,
                milestone_action_types, permit_statuses, deadline_rules).
            query: Optional substring filter on row content.
            limit: Maximum rows to return.

        Returns:
            Dictionary with the table name, matching rows, and total count.
        """
        if table is None:
            tables = sorted(REFERENCE_TABLES.keys())
            return {"table": None, "rows": [{"table": t, "count": len(REFERENCE_TABLES[t])} for t in tables], "total": len(tables)}
        if table not in REFERENCE_TABLES:
            return _err("UNKNOWN_TABLE", f"Table '{table}' not found.", 404)
        rows = REFERENCE_TABLES[table]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in json_text(r)]
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return {"table": table, "rows": rows, "total": len(rows)}

    @tool
    def list_permits(self, permit_type: Optional[str] = None, permit_status: Optional[str] = None) -> dict:
        """List the facility's permits, optionally filtered by type and status.

        Args:
            permit_type: individual or stormwater_msgp.
            permit_status: Filter by permit status.

        Returns:
            Dictionary with a list of permit summaries.
        """
        if permit_type is not None and permit_type not in ("individual", "stormwater_msgp"):
            return _err("INVALID_PERMIT_TYPE", "permit_type must be individual or stormwater_msgp.", 422)
        if permit_status is not None and permit_status not in VALID_PERMIT_STATUSES:
            return _err("INVALID_PERMIT_STATUS", f"permit_status must be one of {sorted(VALID_PERMIT_STATUSES)}.", 422)
        items = []
        for permit in sorted(self.config.permits.values(), key=lambda p: p.permit_id):
            eff_status = self._effective_permit_status(permit)
            if permit_type and permit.permit_type != permit_type:
                continue
            if permit_status and eff_status != permit_status:
                continue
            items.append({
                "permit_id": permit.permit_id,
                "permit_number": permit.permit_number,
                "permit_type": permit.permit_type,
                "permit_status": eff_status,
                "effective_date": permit.effective_date,
                "expiration_date": permit.expiration_date,
                "receiving_water": permit.receiving_water,
                "outfalls_count": len(permit.outfalls),
            })
        return {"items": items, "next_cursor": None}

    @tool
    def get_permit(self, permit_id: str) -> dict:
        """Read the full aggregate of a permit including outfalls, limits, and compliance schedule.

        Args:
            permit_id: Permit identifier from list_permits.

        Returns:
            Dictionary with the full permit record.
        """
        try:
            permit = self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        data = permit.model_dump()
        data["permit_status"] = self._effective_permit_status(permit)
        return data

    # -- Permit intake ------------------------------------------------------

    @tool
    def receive_permit_issuance(self, permit_number: str, effective_date: str, expiration_date: str,
                                receiving_water: str, outfalls: list, limits: list,
                                compliance_schedule: Optional[list] = None,
                                is_major: Optional[bool] = None) -> dict:
        """Record a newly issued final individual permit.

        Args:
            permit_number: NPDES permit number.
            effective_date: Effective date of the permit.
            expiration_date: Expiration date (effective + 5 years).
            receiving_water: Receiving waterbody.
            outfalls: List of outfall specifications.
            limits: List of effluent limit specifications.
            compliance_schedule: Optional list of compliance schedule milestones.
            is_major: Whether the facility is a major discharger.

        Returns:
            Dictionary with the created permit summary.
        """
        try:
            eff = _validate_date(effective_date, "effective_date")
            exp = _validate_date(expiration_date, "expiration_date")
            if eff and exp and exp <= eff:
                return _err("INVALID_TERM", "expiration_date must be after effective_date.", 422)
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)

        if eff and exp and _callable_days_between(eff, exp) != 5 * 365:
            return _err("INVALID_TERM", "Permit term must be 5 years (expiration = effective + 5 years).", 422)

        # G10: no duplicate active permit_number.
        for permit in self.config.permits.values():
            if permit.permit_status != "terminated" and permit.permit_number == permit_number:
                return _err("DUPLICATE_PERMIT_NUMBER",
                            f"Active permit number {permit_number} already exists as {permit.permit_id}.", 422)

        # Validate nested components completely before writing any state.
        try:
            eff_objs, lim_objs, mil_objs = self._build_permit_components(
                permit_number, eff, exp, receiving_water, outfalls, limits, compliance_schedule)
        except ValueError as exc:
            return _err("INVALID_INPUT", str(exc), 422)

        permit_id = f"perm-{self.config.permit_seq + 1:03d}"
        self.config.permit_seq += 1

        new_permit = DischargePermit(
            permit_id=permit_id,
            permit_number=permit_number,
            permit_type="individual",
            permit_status="final_issued",
            issuing_authority="state",
            issue_date=eff,
            effective_date=eff,
            expiration_date=exp,
            term_years=5,
            receiving_water=receiving_water,
            outfalls=eff_objs,
            limits=lim_objs,
            compliance_schedule=mil_objs,
            status_reason="Issued",
        )
        # Fix nested permit_id references.
        for o in new_permit.outfalls:
            o.permit_id = permit_id
        for l in new_permit.limits:
            l.permit_id = permit_id
        for m in new_permit.compliance_schedule:
            m.permit_id = permit_id
        self.config.permits[permit_id] = new_permit

        if is_major is not None:
            self.config.profile.is_major = bool(is_major)
            self.config.profile.permit_type = "individual"

        return {
            "permit_id": permit_id,
            "permit_number": permit_number,
            "permit_type": "individual",
            "permit_status": "final_issued",
            "effective_date": eff,
            "expiration_date": exp,
            "term_years": 5,
            "receiving_water": receiving_water,
            "outfalls_count": len(new_permit.outfalls),
            "limits_count": len(new_permit.limits),
            "compliance_schedule_count": len(new_permit.compliance_schedule),
        }

    def _build_permit_components(self, permit_number, eff, exp, receiving_water,
                                 outfalls, limits, compliance_schedule):
        """Validate the full request first, then allocate IDs and build components.

        No state (including ID counters) is mutated unless the entire input validates,
        so a refused request leaves the environment completely unchanged.
        """
        if not isinstance(outfalls, list) or not outfalls:
            raise ValueError("outfalls must be a non-empty list.")
        if not isinstance(limits, list):
            raise ValueError("limits must be a list.")
        if compliance_schedule is not None and not isinstance(compliance_schedule, list):
            raise ValueError("compliance_schedule must be a list.")

        # ---- Phase 1: validate and normalize every component (no state writes) ----
        outfall_specs = []
        for idx, of in enumerate(outfalls, start=1):
            if not isinstance(of, dict):
                raise ValueError(f"outfalls[{idx-1}] must be an object.")
            onum = of.get("outfall_number") or f"OUT{idx:03d}"
            if any(o["outfall_number"] == onum for o in outfall_specs):
                raise ValueError(f"Duplicate outfall_number {onum!r} in outfalls.")
            reqs = []
            for m in of.get("monitoring_requirements", []):
                if not isinstance(m, dict):
                    raise ValueError("monitoring_requirements entries must be objects.")
                pc = m.get("parameter_code")
                freq = m.get("frequency", "monthly")
                st = m.get("sample_type", "composite")
                if pc not in POLLUTANTS:
                    raise ValueError(f"Unknown parameter_code {pc!r} in monitoring requirements.")
                if freq not in VALID_MONITORING_FREQUENCIES:
                    raise ValueError(f"Invalid monitoring frequency {freq!r}.")
                if st not in VALID_SAMPLE_TYPES:
                    raise ValueError(f"Invalid sample_type {st!r}.")
                reqs.append(MonitoringRequirement(parameter_code=pc, frequency=freq, sample_type=st))
            outfall_specs.append({
                "outfall_number": onum,
                "receiving_water": of.get("receiving_water", receiving_water),
                "design_flow_mgd": float(of.get("design_flow_mgd", 0.0)),
                "lat": of.get("lat"), "lon": of.get("lon"),
                "status": of.get("status", "active"),
                "monitoring_requirements": reqs,
            })

        limit_specs = []
        for idx, lim in enumerate(limits, start=1):
            if not isinstance(lim, dict):
                raise ValueError(f"limits[{idx-1}] must be an object.")
            pc = lim.get("parameter_code")
            if pc not in POLLUTANTS:
                raise ValueError(f"Unknown parameter_code {pc!r} in limit {idx}.")
            if lim.get("limit_type") not in VALID_LIMIT_TYPES:
                raise ValueError(f"Invalid limit_type {lim.get('limit_type')!r} in limit {idx}.")
            if lim.get("basis", "technology_elg") not in VALID_BASIS:
                raise ValueError(f"Invalid basis {lim.get('basis')!r} in limit {idx}.")
            if lim.get("monitoring_frequency", "monthly") not in VALID_MONITORING_FREQUENCIES:
                raise ValueError(f"Invalid monitoring_frequency {lim.get('monitoring_frequency')!r} in limit {idx}.")
            if lim.get("sample_type", "composite") not in VALID_SAMPLE_TYPES:
                raise ValueError(f"Invalid sample_type {lim.get('sample_type')!r} in limit {idx}.")
            onum = lim.get("outfall_number")
            matching = [o for o in outfall_specs if o["outfall_number"] == onum] if onum else outfall_specs
            if not matching:
                raise ValueError(f"Limit {idx} references unknown outfall_number {onum!r}.")
            try:
                lv = float(lim.get("limit_value"))
            except (TypeError, ValueError):
                raise ValueError(f"limit_value must be numeric in limit {idx}.")
            if lv < 0:
                raise ValueError(f"limit_value must be non-negative in limit {idx}.")
            limit_specs.append({
                "parameter_code": pc,
                "limit_type": lim.get("limit_type"),
                "limit_value": lv,
                "limit_units": lim.get("limit_units", POLLUTANTS[pc]["units"]),
                "basis": lim.get("basis", "technology_elg"),
                "elg_cfr_citation": lim.get("elg_cfr_citation"),
                "monitoring_frequency": lim.get("monitoring_frequency", "monthly"),
                "sample_type": lim.get("sample_type", "composite"),
                "monitoring_location": lim.get("monitoring_location"),
                "outfall_number": matching[0]["outfall_number"],
            })

        milestone_specs = []
        if compliance_schedule:
            for c in compliance_schedule:
                if not isinstance(c, dict):
                    raise ValueError("compliance_schedule entries must be objects.")
                if c.get("action_type") not in VALID_MILESTONE_ACTION_TYPES:
                    raise ValueError(f"Invalid milestone action_type {c.get('action_type')!r}.")
                try:
                    due = _validate_date(c.get("due_date"), "milestone due_date")
                except ValueError as exc:
                    raise ValueError(str(exc))
                if due is None:
                    raise ValueError("Milestone requires a due_date.")
                milestone_specs.append({
                    "action_type": c.get("action_type"),
                    "description": c.get("description", ""),
                    "due_date": due,
                })

        # ---- Phase 2: all validation passed -> allocate IDs and build objects ----
        outfall_objs = []
        limit_objs = []
        milestone_objs = []

        for spec in outfall_specs:
            self.config.outfall_seq += 1
            outfall_objs.append(Outfall(
                outfall_id=f"out-{self.config.outfall_seq:03d}",
                permit_id="", outfall_number=spec["outfall_number"],
                receiving_water=spec["receiving_water"],
                design_flow_mgd=spec["design_flow_mgd"],
                lat=spec["lat"], lon=spec["lon"],
                status=spec["status"],
                monitoring_requirements=spec["monitoring_requirements"],
            ))
        outfall_by_number = {o.outfall_number: o for o in outfall_objs}
        for spec in limit_specs:
            of = outfall_by_number.get(spec["outfall_number"], outfall_objs[0])
            self.config.limit_seq += 1
            limit_objs.append(EffluentLimit(
                limit_id=f"lim-{self.config.limit_seq:03d}",
                permit_id="", outfall_id=of.outfall_id,
                parameter_code=spec["parameter_code"],
                parameter_name=POLLUTANTS[spec["parameter_code"]]["parameter_name"],
                limit_type=spec["limit_type"], limit_value=spec["limit_value"],
                limit_units=spec["limit_units"], basis=spec["basis"],
                elg_cfr_citation=spec["elg_cfr_citation"],
                monitoring_frequency=spec["monitoring_frequency"],
                sample_type=spec["sample_type"],
                monitoring_location=spec["monitoring_location"],
            ))
        for spec in milestone_specs:
            self.config.milestone_seq += 1
            milestone_objs.append(ComplianceScheduleMilestone(
                milestone_id=f"mil-{self.config.milestone_seq:03d}",
                permit_id="", action_type=spec["action_type"],
                description=spec["description"], due_date=spec["due_date"],
            ))

        return outfall_objs, limit_objs, milestone_objs

    # -- Compliance schedule ------------------------------------------------

    @tool
    def add_compliance_schedule_milestone(self, permit_id: str, action_type: str,
                                          description: Optional[str] = None,
                                          due_date: Optional[str] = None) -> dict:
        """Add a dated milestone to a permit.

        Args:
            permit_id: Permit to which the milestone is added.
            action_type: Milestone action type from reference data.
            description: Description of the milestone.
            due_date: Due date for the milestone.

        Returns:
            Dictionary with the created milestone.
        """
        try:
            permit = self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        if action_type not in VALID_MILESTONE_ACTION_TYPES:
            return _err("INVALID_ACTION_TYPE", f"action_type must be one of {sorted(VALID_MILESTONE_ACTION_TYPES)}.", 422)
        try:
            due = _validate_date(due_date, "due_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if due is None:
            return _err("INVALID_DATE", "due_date is required.", 422)

        self.config.milestone_seq += 1
        mil = ComplianceScheduleMilestone(
            milestone_id=f"mil-{self.config.milestone_seq:03d}",
            permit_id=permit_id, action_type=action_type,
            description=description or "", due_date=due,
            status=self._deadline_status(due),
        )
        permit.compliance_schedule.append(mil)
        return mil.model_dump()

    @tool
    def complete_compliance_milestone(self, milestone_id: str, completed_date: str) -> dict:
        """Mark a compliance schedule milestone completed.

        Args:
            milestone_id: Milestone identifier.
            completed_date: Date of completion.

        Returns:
            Dictionary with the updated milestone.
        """
        try:
            cdate = _validate_date(completed_date, "completed_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if cdate is None:
            return _err("INVALID_DATE", "completed_date is required.", 422)
        for permit in self.config.permits.values():
            for mil in permit.compliance_schedule:
                if mil.milestone_id == milestone_id:
                    if mil.status == "completed":
                        return _err("MILESTONE_ALREADY_COMPLETED",
                                    f"Milestone {milestone_id} is already completed.", 422)
                    mil.status = "completed"
                    mil.completed_date = cdate
                    mil.enforcement_flag = _cmp_dates(cdate, mil.due_date) > 0
                    return mil.model_dump()
        return _err("MILESTONE_NOT_FOUND", f"Milestone {milestone_id} not found.", 404)

    @tool
    def list_compliance_milestones(self, permit_id: Optional[str] = None,
                                   status: Optional[str] = None) -> dict:
        """List compliance schedule milestones, filterable by permit and status.

        Args:
            permit_id: Filter by permit.
            status: Filter by status (not_due, pending, overdue, completed).

        Returns:
            Dictionary with a list of milestone summaries.
        """
        if status is not None and status not in ("not_due", "pending", "overdue", "completed"):
            return _err("INVALID_STATUS", "status must be not_due, pending, overdue, or completed.", 422)
        items = []
        today = self._today()
        for permit in sorted(self.config.permits.values(), key=lambda p: p.permit_id):
            if permit_id and permit.permit_id != permit_id:
                continue
            for mil in permit.compliance_schedule:
                eff_status = mil.status
                if eff_status != "completed":
                    diff = _callable_days_between(today, mil.due_date)
                    eff_status = "overdue" if diff < 0 else ("pending" if diff <= 30 else "not_due")
                if status and eff_status != status:
                    continue
                items.append({
                    "milestone_id": mil.milestone_id,
                    "permit_id": permit.permit_id,
                    "action_type": mil.action_type,
                    "description": mil.description,
                    "due_date": mil.due_date,
                    "status": eff_status,
                    "completed_date": mil.completed_date,
                    "enforcement_flag": mil.enforcement_flag,
                })
        return {"items": items, "next_cursor": None}

    # -- Sample measurements -------------------------------------------------

    @tool
    def record_sample_measurement(self, outfall_id: str, parameter_code: str, sample_date: str,
                                  measured_value: float, measured_units: Optional[str] = None,
                                  lab: Optional[str] = None, method_code: Optional[str] = None,
                                  result_qualifier: Optional[str] = None) -> dict:
        """Enter a laboratory result for an outfall and parameter.

        Args:
            outfall_id: Outfall where the sample was taken.
            parameter_code: EPA 5-digit parameter code.
            sample_date: Date of sampling.
            measured_value: Measured result.
            measured_units: Units of the result.
            lab: Laboratory name.
            method_code: Analytical method code.
            result_qualifier: Qualifier such as ND.

        Returns:
            Dictionary with the created sample.
        """
        try:
            self._require_outfall(outfall_id)
        except KeyError:
            return _err("OUTFALL_NOT_FOUND", f"Outfall {outfall_id} not found.", 404)
        if parameter_code not in POLLUTANTS:
            return _err("UNKNOWN_PARAMETER", f"Unknown parameter_code {parameter_code}.", 422)
        try:
            sdate = _validate_date(sample_date, "sample_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if measured_value is None or measured_value < 0:
            return _err("INVALID_VALUE", "measured_value must be a non-negative number.", 422)

        self.config.sample_seq += 1
        sample = SampleMeasurement(
            sample_id=f"smp-{self.config.sample_seq:04d}",
            outfall_id=outfall_id, parameter_code=parameter_code,
            sample_date=sdate, measured_value=float(measured_value),
            measured_units=measured_units or POLLUTANTS[parameter_code]["units"],
            lab=lab or "", method_code=method_code,
            result_qualifier=result_qualifier,
        )
        self.config.samples[sample.sample_id] = sample
        return sample.model_dump()

    @tool
    def list_sample_measurements(self, outfall_id: Optional[str] = None, parameter_code: Optional[str] = None,
                                 from_date: Optional[str] = None, to_date: Optional[str] = None,
                                 limit: int = 50) -> dict:
        """Query recorded lab results.

        Args:
            outfall_id: Filter by outfall.
            parameter_code: Filter by parameter.
            from_date: Lower bound on sample_date.
            to_date: Upper bound on sample_date.
            limit: Maximum rows to return.

        Returns:
            Dictionary with a list of sample summaries.
        """
        items = []
        for sample in sorted(self.config.samples.values(), key=lambda s: (s.sample_date, s.sample_id)):
            if outfall_id and sample.outfall_id != outfall_id:
                continue
            if parameter_code and sample.parameter_code != parameter_code:
                continue
            if from_date and sample.sample_date < from_date:
                continue
            if to_date and sample.sample_date > to_date:
                continue
            items.append({
                "sample_id": sample.sample_id,
                "outfall_id": sample.outfall_id,
                "parameter_code": sample.parameter_code,
                "sample_date": sample.sample_date,
                "measured_value": sample.measured_value,
                "measured_units": sample.measured_units,
                "lab": sample.lab,
                "result_qualifier": sample.result_qualifier,
                "reportable": sample.reportable,
            })
            if limit is not None and limit >= 0 and len(items) >= limit:
                break
        return {"items": items, "next_cursor": None}

    # -- DMRs ----------------------------------------------------------------

    @tool
    def prepare_dmr(self, permit_id: str, reporting_period_type: str, reporting_period_end: str) -> dict:
        """Prepare a DMR for a reporting period from samples and limits.

        Args:
            permit_id: Permit for which to prepare the DMR.
            reporting_period_type: monthly, quarterly, semiannual, or annual.
            reporting_period_end: Last day of the reporting period.

        Returns:
            Dictionary with the prepared DMR aggregate.
        """
        try:
            permit = self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        if reporting_period_type not in ("monthly", "quarterly", "semiannual", "annual"):
            return _err("INVALID_PERIOD_TYPE", "reporting_period_type must be monthly, quarterly, semiannual, or annual.", 422)
        try:
            pend = _validate_date(reporting_period_end, "reporting_period_end")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if pend is None:
            return _err("INVALID_DATE", "reporting_period_end is required.", 422)

        period_start = self._period_start(pend, reporting_period_type)

        period_samples = [
            s for s in self.config.samples.values()
            if s.reportable and period_start <= s.sample_date <= pend
        ]
        if not period_samples:
            return _err("NO_SAMPLES", f"No reportable samples found for the reporting period {period_start} to {pend}.", 422)

        outfall_ids = {o.outfall_id for o in permit.outfalls}
        active_limits = [l for l in permit.limits if l.active and l.outfall_id in outfall_ids]

        comparisons = []
        for lim in active_limits:
            lim_samples = [s for s in period_samples
                           if s.parameter_code == lim.parameter_code and s.outfall_id == lim.outfall_id]
            if not lim_samples:
                continue
            vals = [s.measured_value for s in lim_samples]
            avg = sum(vals) / len(vals)
            mx = max(vals)
            mn = min(vals)
            comparisons.append(LimitComparison(
                parameter_code=lim.parameter_code,
                parameter_name=lim.parameter_name,
                limit_type=lim.limit_type,
                limit_value=lim.limit_value,
                limit_units=lim.limit_units,
                outfall_id=lim.outfall_id,
                sample_count=len(vals),
                measured_max=round(mx, 4),
                measured_avg=round(avg, 4),
                measured_min=round(mn, 4),
                exceeded=self._limit_exceeded(lim, avg, mx, mn),
            ))

        due_date = self._due_date_for_period(pend)

        existing = None
        for dmr in self.config.dmrs.values():
            if (dmr.permit_id == permit_id and dmr.reporting_period_type == reporting_period_type
                    and dmr.reporting_period_end == pend and dmr.status in ("draft", "prepared")):
                existing = dmr
                break

        new_exceedances = []
        for comp in comparisons:
            if not comp.exceeded:
                continue
            lim = next(l for l in active_limits
                       if l.parameter_code == comp.parameter_code and comp.limit_type == l.limit_type
                       and l.outfall_id == comp.outfall_id)
            lim_samples = [s for s in period_samples
                           if s.parameter_code == comp.parameter_code and s.outfall_id == comp.outfall_id]
            offending = None
            for s in sorted(lim_samples, key=lambda x: x.sample_date):
                if self._value_violates(lim, s.measured_value):
                    offending = s
                    break
            if offending is None:
                offending = sorted(lim_samples, key=lambda x: x.measured_value, reverse=True)[0]
            self.config.exceedance_seq += 1
            new_exceedances.append(Exceedance(
                exceedance_id=f"exc-{self.config.exceedance_seq:04d}",
                dmr_id=existing.dmr_id if existing else "",
                parameter_code=comp.parameter_code,
                limit_type=comp.limit_type,
                limit_value=comp.limit_value,
                measured_value=offending.measured_value,
                exceedance_date=offending.sample_date,
                report_deadline=self._due_date_for_period(offending.sample_date),
            ))

        if existing:
            existing.limit_comparisons = comparisons
            kept = [e for e in existing.exceedances if e.reported]
            for exc in new_exceedances:
                exc.dmr_id = existing.dmr_id
            existing.exceedances = kept + new_exceedances
            existing.status = "prepared"
            existing.due_date = due_date
            dmr = existing
        else:
            self.config.dmr_seq += 1
            dmr_id = f"dmr-{self.config.dmr_seq:05d}"
            for exc in new_exceedances:
                exc.dmr_id = dmr_id
            dmr = DischargeMonitoringReport(
                dmr_id=dmr_id, permit_id=permit_id,
                reporting_period_type=reporting_period_type,
                reporting_period_start=period_start,
                reporting_period_end=pend,
                due_date=due_date,
                status="prepared",
                limit_comparisons=comparisons,
                exceedances=new_exceedances,
            )
            self.config.dmrs[dmr_id] = dmr

        return self._dmr_response(dmr)

    def _period_start(self, end: str, period_type: str) -> str:
        end_date = _parse_iso(end).date()
        if period_type == "monthly":
            return date(end_date.year, end_date.month, 1).isoformat()
        if period_type == "quarterly":
            q = (end_date.month - 1) // 3
            return date(end_date.year, q * 3 + 1, 1).isoformat()
        if period_type == "semiannual":
            start_month = 1 if end_date.month <= 6 else 7
            return date(end_date.year, start_month, 1).isoformat()
        return f"{end_date.year}-01-01"

    def _limit_exceeded(self, lim: EffluentLimit, avg: float, mx: float, mn: float) -> bool:
        if lim.limit_type in ("monthly_avg", "annual_avg"):
            return avg > lim.limit_value
        if lim.limit_type == "instant_min":
            return mn < lim.limit_value
        return mx > lim.limit_value

    def _value_violates(self, lim: EffluentLimit, value: float) -> bool:
        if lim.limit_type in ("monthly_avg", "annual_avg"):
            return value > lim.limit_value
        if lim.limit_type == "instant_min":
            return value < lim.limit_value
        return value > lim.limit_value

    def _dmr_response(self, dmr: DischargeMonitoringReport) -> dict:
        permit = self.config.permits.get(dmr.permit_id)
        return {
            "dmr_id": dmr.dmr_id,
            "permit_id": dmr.permit_id,
            "permit_number": permit.permit_number if permit else "",
            "outfalls": [o.outfall_number for o in (permit.outfalls if permit else [])],
            "reporting_period_type": dmr.reporting_period_type,
            "reporting_period_start": dmr.reporting_period_start,
            "reporting_period_end": dmr.reporting_period_end,
            "due_date": dmr.due_date,
            "no_discharge": dmr.no_discharge,
            "status": dmr.status,
            "submitted_date": dmr.submitted_date,
            "limit_comparisons": [c.model_dump() for c in dmr.limit_comparisons],
            "exceedances": [e.model_dump() for e in dmr.exceedances],
        }

    @tool
    def submit_dmr(self, dmr_id: str, signed_by: str, submitted_date: str) -> dict:
        """Certify and electronically file a prepared DMR via NetDMR.

        Args:
            dmr_id: DMR identifier from prepare_dmr or list_dmrs.
            signed_by: Electronic signatory (should be netdmr_user).
            submitted_date: Date of electronic submission.

        Returns:
            Dictionary with the submitted DMR.
        """
        dmr = self.config.dmrs.get(dmr_id)
        if dmr is None:
            return _err("DMR_NOT_FOUND", f"DMR {dmr_id} not found.", 404)
        if dmr.status != "prepared":
            permit = self.config.permits.get(dmr.permit_id)
            return _err("INVALID_DMR_STATUS",
                        f"DMR {dmr_id} cannot be submitted from status '{dmr.status}'; run prepare_dmr first.",
                        422, permit_number=permit.permit_number if permit else None)
        try:
            sdate = _validate_date(submitted_date, "submitted_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if sdate is None:
            return _err("INVALID_DATE", "submitted_date is required.", 422)
        if not self.config.profile.electronic_reporting_enabled:
            return _err("ELECTRONIC_REPORTING_DISABLED",
                        "Electronic reporting is disabled; cannot submit DMR.", 422)

        if sdate <= dmr.due_date:
            dmr.status = "certified"
        else:
            dmr.status = "certified_late"
        dmr.submitted_date = sdate
        dmr.signed_by = signed_by
        dmr.electronic_system = "netdmr"
        dmr.confirmation_id = self._next_confirmation_id()
        dmr.digital_signature = f"sig-{dmr.confirmation_id.lower()}"

        permit = self.config.permits.get(dmr.permit_id)
        return {
            "dmr_id": dmr.dmr_id,
            "permit_number": permit.permit_number if permit else "",
            "outfall": permit.outfalls[0].outfall_number if permit and permit.outfalls else "",
            "reporting_period_type": dmr.reporting_period_type,
            "reporting_period_start": dmr.reporting_period_start,
            "reporting_period_end": dmr.reporting_period_end,
            "due_date": dmr.due_date,
            "submitted_date": sdate,
            "status": dmr.status,
            "electronic_system": "NetDMR",
            "signed_by": signed_by,
            "confirmation_id": dmr.confirmation_id,
            "exceedances": [e.model_dump() for e in dmr.exceedances],
        }

    def _next_confirmation_id(self) -> str:
        count = sum(1 for d in self.config.dmrs.values() if d.confirmation_id) + 1
        h = f"{count * 2654435761 & 0xFFFFFFFF:08X}"
        return f"CDX-{h}"

    @tool
    def get_dmr(self, dmr_id: str) -> dict:
        """Read a full DMR aggregate.

        Args:
            dmr_id: DMR identifier from prepare_dmr or list_dmrs.

        Returns:
            Dictionary with the complete DMR.
        """
        dmr = self.config.dmrs.get(dmr_id)
        if dmr is None:
            return _err("DMR_NOT_FOUND", f"DMR {dmr_id} not found.", 404)
        return self._dmr_response(dmr)

    @tool
    def list_dmrs(self, permit_id: Optional[str] = None, status: Optional[str] = None,
                  overdue_only: bool = False, due_before: Optional[str] = None) -> dict:
        """List DMR obligations, filterable by status and due date.

        Args:
            permit_id: Filter by permit.
            status: Filter by DMR status.
            overdue_only: Only return overdue or certified_late DMRs.
            due_before: Only return DMRs due before this date.

        Returns:
            Dictionary with a list of DMR summaries.
        """
        if status is not None and status not in VALID_DMR_STATUSES:
            return _err("INVALID_STATUS", f"status must be one of {sorted(VALID_DMR_STATUSES)}.", 422)
        items = []
        today = self._today()
        for dmr in sorted(self.config.dmrs.values(), key=lambda d: (d.reporting_period_end, d.dmr_id)):
            if permit_id and dmr.permit_id != permit_id:
                continue
            if status and dmr.status != status:
                continue
            is_overdue = (dmr.status not in ("certified", "submitted", "certified_late")
                          and _callable_days_between(today, dmr.due_date) < 0)
            is_overdue = is_overdue or dmr.status == "certified_late"
            if overdue_only and not is_overdue:
                continue
            if due_before and dmr.due_date >= due_before:
                continue
            permit = self.config.permits.get(dmr.permit_id)
            items.append({
                "dmr_id": dmr.dmr_id,
                "permit_number": permit.permit_number if permit else "",
                "reporting_period_type": dmr.reporting_period_type,
                "period_start": dmr.reporting_period_start,
                "period_end": dmr.reporting_period_end,
                "due_date": dmr.due_date,
                "status": dmr.status,
                "exceedances": len(dmr.exceedances),
                "overdue": is_overdue,
            })
        return {"items": items, "next_cursor": None}

    @tool
    def record_exceedance_report(self, exceedance_id: str, reported_date: str,
                                 notes: Optional[str] = None) -> dict:
        """File the 40 CFR 122.41 noncompliance notice for a DMR exceedance.

        Args:
            exceedance_id: Exceedance identifier from prepare_dmr or get_dmr.
            reported_date: Date the notice was filed.
            notes: Notes on the reporting.

        Returns:
            Dictionary with the updated exceedance.
        """
        try:
            rdate = _validate_date(reported_date, "reported_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if rdate is None:
            return _err("INVALID_DATE", "reported_date is required.", 422)
        for dmr in self.config.dmrs.values():
            for exc in dmr.exceedances:
                if exc.exceedance_id == exceedance_id:
                    if exc.reported:
                        return _err("EXCEEDANCE_ALREADY_REPORTED",
                                    f"Exceedance {exceedance_id} already reported.", 422)
                    exc.reported = True
                    exc.report_submitted = rdate
                    if notes:
                        exc.notes = notes
                    return {
                        "exceedance_id": exc.exceedance_id,
                        "dmr_id": dmr.dmr_id,
                        "parameter_code": exc.parameter_code,
                        "reported": True,
                        "report_submitted": rdate,
                        "report_deadline": exc.report_deadline,
                        "notes": exc.notes,
                    }
        return _err("EXCEEDANCE_NOT_FOUND", f"Exceedance {exceedance_id} not found.", 404)

    # -- Discharge reports (bypass/upset/unauthorized) -----------------------

    @tool
    def report_unauthorized_discharge(self, outfall_id: str, report_type: str,
                                      occurrence_date_time: str, discovery_date_time: str) -> dict:
        """Record a bypass, upset, or unauthorized discharge and open its notification clocks.

        Args:
            outfall_id: Outfall involved.
            report_type: bypass, upset, or unauthorized_discharge.
            occurrence_date_time: Date and time of occurrence.
            discovery_date_time: Date and time the facility learned of it.

        Returns:
            Dictionary with the created report.
        """
        try:
            self._require_outfall(outfall_id)
        except KeyError:
            return _err("OUTFALL_NOT_FOUND", f"Outfall {outfall_id} not found.", 404)
        if report_type not in ("bypass", "upset", "unauthorized_discharge"):
            return _err("INVALID_REPORT_TYPE", "report_type must be bypass, upset, or unauthorized_discharge.", 422)
        try:
            occ = _parse_iso(occurrence_date_time)
            disc = _parse_iso(discovery_date_time)
        except ValueError:
            return _err("INVALID_DATE", "occurrence_date_time or discovery_date_time is invalid.", 422)
        if disc < occ:
            return _err("INVALID_DATE", "discovery_date_time must not be before occurrence_date_time.", 422)

        policy = self.config.profile.policy_windows
        deadline_24 = (disc + timedelta(hours=policy.bypass_24h_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        deadline_5 = (disc + timedelta(days=policy.bypass_5d_days)).strftime("%Y-%m-%dT%H:%M:%SZ")

        permit_id = None
        for permit in self.config.permits.values():
            for o in permit.outfalls:
                if o.outfall_id == outfall_id:
                    permit_id = permit.permit_id

        self.config.report_seq += 1
        rep = DischargeReport(
            report_id=f"rep-{self.config.report_seq:04d}",
            outfall_id=outfall_id,
            report_type=report_type,
            occurrence_date_time=occ.strftime("%Y-%m-%dT%H:%M:%SZ"),
            discovery_date_time=disc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            discovery_date=_date_only(discovery_date_time),
            deadline_24h=deadline_24,
            deadline_5d=deadline_5,
            permit_id=permit_id,
            status="open",
        )
        self.config.discharge_reports[rep.report_id] = rep
        return {
            "report_id": rep.report_id,
            "outfall_id": rep.outfall_id,
            "permit_id": rep.permit_id,
            "report_type": rep.report_type,
            "occurrence_date_time": rep.occurrence_date_time,
            "discovery_date_time": rep.discovery_date_time,
            "24h_deadline": rep.deadline_24h,
            "5d_deadline": rep.deadline_5d,
            "verbal_notified": rep.verbal_notified,
            "written_report_submitted": rep.written_report_submitted,
            "status": rep.status,
        }

    @tool
    def list_discharge_reports(self, report_type: Optional[str] = None,
                               status: Optional[str] = None) -> dict:
        """List recorded discharge reports.

        Args:
            report_type: Filter by report type.
            status: Filter by status.

        Returns:
            Dictionary with a list of report summaries.
        """
        items = []
        today = self._today()
        for rep in sorted(self.config.discharge_reports.values(), key=lambda r: r.report_id):
            if report_type and rep.report_type != report_type:
                continue
            eff_status = self._eff_report_status(rep)
            if status and eff_status != status:
                continue
            items.append({
                "report_id": rep.report_id,
                "outfall_id": rep.outfall_id,
                "permit_id": rep.permit_id,
                "report_type": rep.report_type,
                "occurrence_date_time": rep.occurrence_date_time,
                "discovery_date_time": rep.discovery_date_time,
                "24h_deadline": rep.deadline_24h,
                "5d_deadline": rep.deadline_5d,
                "verbal_notified": rep.verbal_notified,
                "written_report_submitted": rep.written_report_submitted,
                "status": eff_status,
            })
        return {"items": items, "next_cursor": None}

    def _eff_report_status(self, rep: DischargeReport) -> str:
        if rep.verbal_notified and rep.written_report_submitted:
            return "closed"
        today = self._today()
        if not rep.verbal_notified and today > _date_only(rep.deadline_24h):
            return "overdue"
        if not rep.written_report_submitted and today > _date_only(rep.deadline_5d):
            return "overdue"
        return "open"

    @tool
    def record_bypass_notification(self, report_id: str, notified_date: str) -> dict:
        """Record the 24-hour verbal notification for an open discharge report.

        Args:
            report_id: Report identifier from report_unauthorized_discharge.
            notified_date: Date/time the verbal notification was made.

        Returns:
            Dictionary with the updated report.
        """
        rep = self.config.discharge_reports.get(report_id)
        if rep is None:
            return _err("REPORT_NOT_FOUND", f"Discharge report {report_id} not found.", 404)
        if rep.verbal_notified:
            return _err("ALREADY_NOTIFIED", f"Report {report_id} already has a verbal notification.", 422)
        try:
            _parse_iso(notified_date)
        except ValueError:
            return _err("INVALID_DATE", f"notified_date invalid: {notified_date}", 422)
        rep.verbal_notified = True
        rep.status = "closed" if rep.written_report_submitted else "open"
        return {
            "report_id": rep.report_id,
            "outfall_id": rep.outfall_id,
            "report_type": rep.report_type,
            "24h_deadline": rep.deadline_24h,
            "5d_deadline": rep.deadline_5d,
            "verbal_notified": True,
            "written_report_submitted": rep.written_report_submitted,
            "status": rep.status,
        }

    @tool
    def file_written_report(self, report_id: str, submitted_date: str) -> dict:
        """File the 5-day written report for an open discharge report.

        Args:
            report_id: Report identifier from report_unauthorized_discharge.
            submitted_date: Date the written report was filed.

        Returns:
            Dictionary with the updated report.
        """
        rep = self.config.discharge_reports.get(report_id)
        if rep is None:
            return _err("REPORT_NOT_FOUND", f"Discharge report {report_id} not found.", 404)
        if rep.written_report_submitted:
            return _err("ALREADY_SUBMITTED", f"Report {report_id} already has a written report.", 422)
        try:
            _parse_iso(submitted_date)
        except ValueError:
            return _err("INVALID_DATE", f"submitted_date invalid: {submitted_date}", 422)
        rep.written_report_submitted = True
        rep.status = "closed" if rep.verbal_notified else "open"
        return {
            "report_id": rep.report_id,
            "outfall_id": rep.outfall_id,
            "report_type": rep.report_type,
            "24h_deadline": rep.deadline_24h,
            "5d_deadline": rep.deadline_5d,
            "verbal_notified": rep.verbal_notified,
            "written_report_submitted": True,
            "status": rep.status,
        }

    # -- Enforcement ---------------------------------------------------------

    @tool
    def record_enforcement_action(self, permit_id: str, action_type: str, issued_by: str,
                                  issued_date: str, response_due_date: str,
                                  description: Optional[str] = None,
                                  penalty_amount_usd: Optional[float] = None) -> dict:
        """Record an inbound NOV, ACO, penalty, citation, or emergency action.

        Args:
            permit_id: Permit the action applies to.
            action_type: notice_of_violation, administrative_compliance_order, etc.
            issued_by: Agency issuer.
            issued_date: Date issued.
            response_due_date: Response deadline.
            description: Description of the alleged violation.
            penalty_amount_usd: Penalty amount, if any.

        Returns:
            Dictionary with the created enforcement action.
        """
        try:
            self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        if action_type not in VALID_ENFORCEMENT_TYPES:
            return _err("INVALID_ACTION_TYPE", f"action_type must be one of {sorted(VALID_ENFORCEMENT_TYPES)}.", 422)
        try:
            idate = _validate_date(issued_date, "issued_date")
            rdate = _validate_date(response_due_date, "response_due_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if idate is None or rdate is None:
            return _err("INVALID_DATE", "issued_date and response_due_date are required.", 422)
        if penalty_amount_usd is not None and penalty_amount_usd < 0:
            return _err("INVALID_PENALTY", "penalty_amount_usd must be non-negative.", 422)

        self.config.enforcement_seq += 1
        enf = EnforcementAction(
            enforcement_id=f"enf-{self.config.enforcement_seq:04d}",
            permit_id=permit_id, action_type=action_type, issued_by=issued_by,
            issued_date=idate, response_due_date=rdate,
            description=description or "", penalty_amount_usd=penalty_amount_usd,
            status="open",
        )
        self.config.enforcement_actions[enf.enforcement_id] = enf
        return enf.model_dump()

    @tool
    def respond_to_enforcement_action(self, enforcement_id: str, response_text: str,
                                      submitted_date: str) -> dict:
        """File a response to an enforcement action by its deadline.

        Args:
            enforcement_id: Enforcement identifier.
            response_text: Text of the response.
            submitted_date: Date the response was filed.

        Returns:
            Dictionary with the updated enforcement action.
        """
        enf = self.config.enforcement_actions.get(enforcement_id)
        if enf is None:
            return _err("ENFORCEMENT_NOT_FOUND", f"Enforcement {enforcement_id} not found.", 404)
        if enf.status in ("responded", "settled", "resolved"):
            return _err("ENFORCEMENT_ALREADY_RESPONDED",
                        f"Enforcement {enforcement_id} is already {enf.status}.", 422)
        try:
            sdate = _validate_date(submitted_date, "submitted_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if sdate is None:
            return _err("INVALID_DATE", "submitted_date is required.", 422)
        enf.status = "responded"
        enf.response_submitted = sdate
        enf.response_text = response_text
        return {
            "enforcement_id": enf.enforcement_id,
            "permit_id": enf.permit_id,
            "action_type": enf.action_type,
            "status": enf.status,
            "response_submitted": sdate,
            "response_due_date": enf.response_due_date,
            "late": _cmp_dates(sdate, enf.response_due_date) > 0,
        }

    @tool
    def list_enforcement_actions(self, permit_id: Optional[str] = None,
                                 status: Optional[str] = None) -> dict:
        """List enforcement actions, filterable by permit and status.

        Args:
            permit_id: Filter by permit.
            status: Filter by status.

        Returns:
            Dictionary with a list of enforcement action summaries.
        """
        items = []
        today = self._today()
        for enf in sorted(self.config.enforcement_actions.values(), key=lambda e: e.enforcement_id):
            if permit_id and enf.permit_id != permit_id:
                continue
            eff_status = enf.status
            if eff_status not in ("responded", "settled", "resolved") and _callable_days_between(today, enf.response_due_date) < 0:
                eff_status = "overdue"
            if status and eff_status != status:
                continue
            permit = self.config.permits.get(enf.permit_id)
            items.append({
                "enforcement_id": enf.enforcement_id,
                "permit_id": enf.permit_id,
                "permit_number": permit.permit_number if permit else "",
                "action_type": enf.action_type,
                "issued_by": enf.issued_by,
                "issued_date": enf.issued_date,
                "response_due_date": enf.response_due_date,
                "status": eff_status,
                "penalty_amount_usd": enf.penalty_amount_usd,
                "response_submitted": enf.response_submitted,
            })
        return {"items": items, "next_cursor": None}

    @tool
    def record_citizen_suit_notice(self, permit_id: str, claimant: str, notice_date: str) -> dict:
        """Record a CWA section 505 citizen suit notice and open the 60-day clock.

        Args:
            permit_id: Permit the notice relates to.
            claimant: Party filing the notice.
            notice_date: Date the notice was given.

        Returns:
            Dictionary with the created notice.
        """
        try:
            self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        try:
            nd = _validate_date(notice_date, "notice_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if nd is None:
            return _err("INVALID_DATE", "notice_date is required.", 422)

        deadline = _add_days(nd, self.config.profile.policy_windows.citizen_suit_60d_days)

        self.config.notice_seq += 1
        notice = CitizenSuitNotice(
            notice_id=f"csn-{self.config.notice_seq:04d}",
            permit_id=permit_id, claimant=claimant,
            notice_date=nd, sixty_day_deadline=deadline,
            status="open",
        )
        self.config.citizen_suit_notices[notice.notice_id] = notice
        return notice.model_dump()

    @tool
    def resolve_citizen_suit_notice(self, notice_id: str, suit_filed: bool = True) -> dict:
        """Resolve a CWA 505 citizen suit notice, marking whether a suit was filed.

        Args:
            notice_id: Notice identifier from record_citizen_suit_notice.
            suit_filed: Whether a suit was actually filed.

        Returns:
            Dictionary with the updated notice.
        """
        notice = self.config.citizen_suit_notices.get(notice_id)
        if notice is None:
            return _err("NOTICE_NOT_FOUND", f"Notice {notice_id} not found.", 404)
        if notice.status == "resolved":
            return _err("NOTICE_ALREADY_RESOLVED", f"Notice {notice_id} is already resolved.", 422)
        if notice.permit_id not in self.config.permits:
            return _err("PERMIT_NOT_FOUND", f"Permit {notice.permit_id} not found.", 404)
        notice.suit_filed = bool(suit_filed)
        notice.status = "resolved"
        return notice.model_dump()

    # -- Renewal -------------------------------------------------------------

    @tool
    def submit_renewal_application(self, permit_id: str, submitted_date: str,
                                   confirm: Optional[bool] = None) -> dict:
        """Submit a renewal application against the 180-day clock.

        Args:
            permit_id: Permit to renew.
            submitted_date: Date the application was filed.
            confirm: Confirmation to proceed with renewal.

        Returns:
            Dictionary with the renewal record.
        """
        try:
            permit = self._require_permit(permit_id)
        except KeyError:
            return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
        if permit.permit_type != "individual":
            return _err("NOT_INDIVIDUAL_PERMIT", "Only individual permits can be renewed.", 422)
        try:
            sdate = _validate_date(submitted_date, "submitted_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if sdate is None:
            return _err("INVALID_DATE", "submitted_date is required.", 422)

        if not permit.expiration_date:
            return _err("NO_EXPIRATION", "Permit has no expiration date.", 422)

        window_advance_days = self.config.profile.policy_windows.renewal_advance_days
        eff_status = self._effective_permit_status(permit)
        window_open = False
        if eff_status == "administratively_continued":
            window_open = True
        elif permit.expiration_date:
            days_to_expiry = _callable_days_between(sdate, permit.expiration_date)
            if 0 <= days_to_expiry <= window_advance_days:
                window_open = True
        if not window_open:
            return _err("RENEWAL_WINDOW_CLOSED",
                        "The 180-day renewal window is not open; post-expiry submission requires administratively_continued status.", 422)
        if eff_status == "administratively_continued" and permit.permit_status != "administratively_continued":
            permit.permit_status = "administratively_continued"
            permit.status_reason = "Expired; administratively continued pending renewal"
        if permit.permit_status in ("final_issued", "proposed"):
            permit.permit_status = "renewal_pending"

        renewal = next((r for r in self.config.renewals.values() if r.permit_id == permit_id), None)
        if renewal is None:
            app_due = _add_days(permit.expiration_date, -window_advance_days)
            self.config.renewal_seq += 1
            renewal = PermitRenewal(
                renewal_id=f"ren-{self.config.renewal_seq:04d}",
                permit_id=permit_id, application_due_date=app_due,
            )
            self.config.renewals[renewal.renewal_id] = renewal

        policy = self.config.profile.policy_windows
        draft_notice = sdate
        comment_end = _add_days(draft_notice, policy.comment_days)

        renewal.application_submitted_date = sdate
        renewal.application_status = "submitted"
        renewal.draft_public_notice_date = draft_notice
        renewal.comment_period_end = comment_end

        return {
            "renewal_id": renewal.renewal_id,
            "permit_id": permit_id,
            "permit_number": permit.permit_number,
            "application_due_date": renewal.application_due_date,
            "application_submitted_date": sdate,
            "application_status": renewal.application_status,
            "draft_public_notice_date": draft_notice,
            "comment_period_end": comment_end,
            "permit_status": permit.permit_status,
        }

    @tool
    def finalize_renewal(self, renewal_id: str, final_decision_date: str) -> dict:
        """Record the final renewal decision, issue the successor permit, and retire the predecessor.

        Args:
            renewal_id: Renewal identifier from submit_renewal_application.
            final_decision_date: Date the final renewal decision was made (on/after expiration).

        Returns:
            Dictionary with the successor permit summary.
        """
        renewal = self.config.renewals.get(renewal_id)
        if renewal is None:
            return _err("RENEWAL_NOT_FOUND", f"Renewal {renewal_id} not found.", 404)
        if renewal.application_status not in ("submitted", "draft_permit_noticed"):
            return _err("INVALID_RENEWAL_STATUS",
                        "Renewal must be submitted before the final decision can be recorded.", 422)
        permit = self.config.permits.get(renewal.permit_id)
        if permit is None:
            return _err("PERMIT_NOT_FOUND", f"Permit {renewal.permit_id} not found.", 404)
        try:
            fdate = _validate_date(final_decision_date, "final_decision_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if fdate is None:
            return _err("INVALID_DATE", "final_decision_date is required.", 422)
        if not permit.expiration_date:
            return _err("NO_EXPIRATION", "Permit has no expiration date.", 422)
        if _cmp_dates(fdate, permit.expiration_date) < 0:
            return _err("DECISION_TOO_EARLY",
                        "final_decision_date must be on or after the permit expiration date.", 422)

        successor_eff = _add_days(permit.expiration_date, 1)
        successor_exp = _add_days(successor_eff, 5 * 365)

        self.config.permit_seq += 1
        successor_id = f"perm-{self.config.permit_seq:03d}"

        successor_outfalls = []
        for o in permit.outfalls:
            successor_outfalls.append(Outfall(
                outfall_id=o.outfall_id, permit_id=successor_id,
                outfall_number=o.outfall_number, receiving_water=o.receiving_water,
                design_flow_mgd=o.design_flow_mgd, lat=o.lat, lon=o.lon,
                status=o.status,
                monitoring_requirements=[MonitoringRequirement(
                    parameter_code=m.parameter_code, frequency=m.frequency, sample_type=m.sample_type)
                    for m in o.monitoring_requirements],
            ))
        successor_limits = []
        for l in permit.limits:
            successor_limits.append(EffluentLimit(
                limit_id=l.limit_id, permit_id=successor_id, outfall_id=l.outfall_id,
                parameter_code=l.parameter_code, parameter_name=l.parameter_name,
                limit_type=l.limit_type, limit_value=l.limit_value, limit_units=l.limit_units,
                basis=l.basis, elg_cfr_citation=l.elg_cfr_citation,
                monitoring_frequency=l.monitoring_frequency, sample_type=l.sample_type,
                monitoring_location=l.monitoring_location, active=l.active,
            ))
        successor = DischargePermit(
            permit_id=successor_id, permit_number=permit.permit_number,
            permit_type="individual", permit_status="final_issued",
            issuing_authority=permit.issuing_authority,
            issue_date=fdate, effective_date=successor_eff, expiration_date=successor_exp,
            term_years=5, receiving_water=permit.receiving_water,
            outfalls=successor_outfalls, limits=successor_limits,
            status_reason="Renewed permit",
        )
        self.config.permits[successor_id] = successor

        renewal.application_status = "final_decision"
        renewal.final_decision_date = fdate
        renewal.renewed_permit_id = successor_id
        permit.renewed_by = successor_id
        permit.permit_status = "terminated"
        permit.status_reason = "Superseded by renewed permit"

        return {
            "renewal_id": renewal.renewal_id,
            "predecessor_permit_id": permit.permit_id,
            "predecessor_permit_status": permit.permit_status,
            "successor_permit_id": successor_id,
            "successor_permit_number": successor.permit_number,
            "successor_permit_status": successor.permit_status,
            "successor_effective_date": successor_eff,
            "successor_expiration_date": successor_exp,
            "final_decision_date": fdate,
            "renewed_by": permit.renewed_by,
        }

    @tool
    def list_renewals(self, permit_id: Optional[str] = None,
                      application_status: Optional[str] = None) -> dict:
        """List renewal applications, filterable by permit and application status.

        Args:
            permit_id: Filter by permit.
            application_status: Filter by status.

        Returns:
            Dictionary with a list of renewal summaries.
        """
        if application_status is not None and application_status not in (
                "not_due", "due", "submitted", "draft_permit_noticed", "final_decision"):
            return _err("INVALID_STATUS", f"Invalid application_status {application_status}.", 422)
        items = []
        for renewal in sorted(self.config.renewals.values(), key=lambda r: r.renewal_id):
            if permit_id and renewal.permit_id != permit_id:
                continue
            eff_status = self._eff_renewal_status(renewal)
            if application_status and eff_status != application_status:
                continue
            permit = self.config.permits.get(renewal.permit_id)
            items.append({
                "renewal_id": renewal.renewal_id,
                "permit_id": renewal.permit_id,
                "permit_number": permit.permit_number if permit else "",
                "application_due_date": renewal.application_due_date,
                "application_submitted_date": renewal.application_submitted_date,
                "application_status": eff_status,
                "final_decision_date": renewal.final_decision_date,
                "renewed_permit_id": renewal.renewed_permit_id,
            })
        return {"items": items, "next_cursor": None}

    def _eff_renewal_status(self, renewal: PermitRenewal) -> str:
        if renewal.application_status in ("submitted", "draft_permit_noticed", "final_decision"):
            return renewal.application_status
        if renewal.application_status == "not_due":
            today = self._today()
            if _cmp_dates(today, renewal.application_due_date) >= 0:
                return "due"
        return renewal.application_status

    # -- Stormwater ----------------------------------------------------------

    @tool
    def list_stormwater_coverages(self, status: Optional[str] = None) -> dict:
        """List the facility's MSGP stormwater coverage records.

        Args:
            status: Optional filter on coverage status (active or terminated).

        Returns:
            Dictionary with a list of stormwater coverage summaries, each carrying the
            coverage_id needed by schedule_stormwater_annual_report and the other
            stormwater coverage tools.
        """
        if status is not None and status not in ("active", "terminated"):
            return _err("INVALID_STATUS", "status must be active or terminated.", 422)
        items = []
        for cov in sorted(self.config.stormwater_coverages.values(), key=lambda c: c.coverage_id):
            if status and cov.status != status:
                continue
            items.append({
                "coverage_id": cov.coverage_id,
                "permit_id": cov.permit_id,
                "noi_submitted_date": cov.noi_submitted_date,
                "coverage_effective_date": cov.coverage_effective_date,
                "annual_report_year": cov.annual_report_year,
                "annual_report_due": cov.annual_report_due,
                "annual_report_submitted": cov.annual_report_submitted,
                "status": cov.status,
            })
        return {"items": items, "next_cursor": None}

    @tool
    def get_stormwater_coverage(self, coverage_id: str) -> dict:
        """Read one MSGP stormwater coverage record by its identifier.

        Args:
            coverage_id: Coverage identifier from list_stormwater_coverages.

        Returns:
            Dictionary with the full coverage record, or a COVERAGE_NOT_FOUND error.
        """
        cov = self.config.stormwater_coverages.get(coverage_id)
        if cov is None:
            return _err("COVERAGE_NOT_FOUND", f"Coverage {coverage_id} not found.", 404)
        return cov.model_dump()

    @tool
    def apply_stormwater_coverage(self, noi_submitted_date: str,
                                  noe_confirmation: Optional[str] = None) -> dict:
        """Submit an NOI for MSGP stormwater coverage.

        Args:
            noi_submitted_date: Date the NOI was submitted.
            noe_confirmation: NOE confirmation identifier.

        Returns:
            Dictionary with the created coverage record.
        """
        for cov in self.config.stormwater_coverages.values():
            if cov.status == "active":
                return _err("COVERAGE_EXISTS", "Stormwater coverage already exists.", 422)
        try:
            nd = _validate_date(noi_submitted_date, "noi_submitted_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if nd is None:
            return _err("INVALID_DATE", "noi_submitted_date is required.", 422)

        self.config.permit_seq += 1
        permit_id = f"perm-{self.config.permit_seq:03d}"
        permit = DischargePermit(
            permit_id=permit_id,
            permit_number=f"MSGP-{self.config.profile.npdes_pd_id}",
            permit_type="stormwater_msgp",
            permit_status="final_issued",
            issuing_authority="epa",
            issue_date=nd,
            effective_date=nd,
            receiving_water="stormwater",
            status_reason="MSGP coverage",
        )
        self.config.permits[permit_id] = permit

        self.config.coverage_seq += 1
        cov = StormwaterCoverage(
            coverage_id=f"cov-{self.config.coverage_seq:04d}",
            permit_id=permit_id,
            noi_submitted_date=nd,
            noe_confirmation=noe_confirmation,
            coverage_effective_date=nd,
            status="active",
        )
        self.config.stormwater_coverages[cov.coverage_id] = cov
        return cov.model_dump()

    @tool
    def schedule_stormwater_annual_report(self, coverage_id: str, report_year: str) -> dict:
        """Set an MSGP annual report obligation without filing it.

        Args:
            coverage_id: Coverage identifier.
            report_year: Calendar year the report covers.

        Returns:
            Dictionary with the coverage's annual report obligation.
        """
        cov = self.config.stormwater_coverages.get(coverage_id)
        if cov is None:
            return _err("COVERAGE_NOT_FOUND", f"Coverage {coverage_id} not found.", 404)
        if cov.status == "terminated":
            return _err("COVERAGE_TERMINATED", f"Coverage {coverage_id} is already terminated.", 422)
        if not re.match(r"^\d{4}$", str(report_year)):
            return _err("INVALID_YEAR", "report_year must be a 4-digit year.", 422)
        mm, dd = self.config.profile.policy_windows.msgp_annual_report_due_month_day.split("-")
        due = f"{int(str(report_year)) + 1}-{mm}-{dd}"
        cov.annual_report_year = str(report_year)
        cov.annual_report_due = due
        cov.annual_report_submitted = None
        return {
            "coverage_id": cov.coverage_id,
            "annual_report_year": cov.annual_report_year,
            "annual_report_due": cov.annual_report_due,
            "annual_report_submitted": cov.annual_report_submitted,
            "status": cov.status,
        }

    @tool
    def record_stormwater_benchmark(self, coverage_id: str, quarter: str, parameter_code: str,
                                    result: float, units: Optional[str] = None,
                                    compliant: Optional[bool] = None) -> dict:
        """Record a quarterly MSGP benchmark sampling result.

        Args:
            coverage_id: Stormwater coverage identifier.
            quarter: Quarter identifier, e.g. Q1-2031.
            parameter_code: Parameter code.
            result: Measured result.
            units: Units.
            compliant: Whether the result is below the benchmark.

        Returns:
            Dictionary with the coverage's updated benchmark.
        """
        cov = self.config.stormwater_coverages.get(coverage_id)
        if cov is None:
            return _err("COVERAGE_NOT_FOUND", f"Coverage {coverage_id} not found.", 404)
        if cov.status == "terminated":
            return _err("COVERAGE_TERMINATED", f"Coverage {coverage_id} is already terminated.", 422)
        if parameter_code not in POPULATED_MSGP_BENCHMARKS:
            return _err("NO_BENCHMARK", f"No MSGP benchmark value defined for parameter {parameter_code}.", 422)
        bm = MSGP_BENCHMARKS[parameter_code]
        if result is None or result < 0:
            return _err("INVALID_VALUE", "result must be a non-negative number.", 422)

        is_compliant = bool(result <= bm["value"]) if compliant is None else bool(compliant)
        entry = StormwaterBenchmarkQuarter(
            quarter=quarter, parameter_code=parameter_code,
            result=float(result), units=units or bm["units"],
            compliant=is_compliant, benchmark_value=bm["value"],
        )
        cov.benchmark_quarters = [b for b in cov.benchmark_quarters
                                  if not (b.quarter == quarter and b.parameter_code == parameter_code)]
        cov.benchmark_quarters.append(entry)
        if not is_compliant:
            cov.additional_monitoring_required = True

        return {
            "coverage_id": cov.coverage_id,
            "quarter": quarter,
            "parameter_code": parameter_code,
            "result": entry.result,
            "units": entry.units,
            "benchmark_value": bm["value"],
            "compliant": is_compliant,
            "additional_monitoring_required": cov.additional_monitoring_required,
        }

    @tool
    def submit_stormwater_annual_report(self, coverage_id: str, report_year: str,
                                        submitted_date: str) -> dict:
        """File the MSGP annual report by its January 30 deadline.

        Args:
            coverage_id: Coverage identifier.
            report_year: Calendar year covered by the report.
            submitted_date: Date filed.

        Returns:
            Dictionary with the coverage.
        """
        cov = self.config.stormwater_coverages.get(coverage_id)
        if cov is None:
            return _err("COVERAGE_NOT_FOUND", f"Coverage {coverage_id} not found.", 404)
        if cov.status == "terminated":
            return _err("COVERAGE_TERMINATED", f"Coverage {coverage_id} is already terminated.", 422)
        if not re.match(r"^\d{4}$", str(report_year)):
            return _err("INVALID_YEAR", "report_year must be a 4-digit year.", 422)
        try:
            sdate = _validate_date(submitted_date, "submitted_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if sdate is None:
            return _err("INVALID_DATE", "submitted_date is required.", 422)

        mm, dd = self.config.profile.policy_windows.msgp_annual_report_due_month_day.split("-")
        due = f"{int(str(report_year)) + 1}-{mm}-{dd}"
        cov.annual_report_year = str(report_year)
        cov.annual_report_due = due
        cov.annual_report_submitted = sdate
        return {
            "coverage_id": cov.coverage_id,
            "annual_report_year": cov.annual_report_year,
            "annual_report_due": cov.annual_report_due,
            "annual_report_submitted": cov.annual_report_submitted,
            "status": cov.status,
            "late": _cmp_dates(sdate, due) > 0,
        }

    @tool
    def record_notice_of_termination(self, coverage_id: str, not_date: str,
                                     reason: Optional[str] = None) -> dict:
        """File a Notice of Termination and close stormwater coverage.

        Args:
            coverage_id: Coverage identifier.
            not_date: Date the NOT was filed.
            reason: Reason for termination.

        Returns:
            Dictionary with the coverage.
        """
        cov = self.config.stormwater_coverages.get(coverage_id)
        if cov is None:
            return _err("COVERAGE_NOT_FOUND", f"Coverage {coverage_id} not found.", 404)
        if cov.status == "terminated":
            return _err("COVERAGE_TERMINATED", f"Coverage {coverage_id} is already terminated.", 422)
        try:
            nd = _validate_date(not_date, "not_date")
        except ValueError as exc:
            return _err("INVALID_DATE", str(exc), 422)
        if nd is None:
            return _err("INVALID_DATE", "not_date is required.", 422)
        cov.status = "terminated"
        cov.not_date = nd
        return {
            "coverage_id": cov.coverage_id,
            "not_date": nd,
            "status": cov.status,
            "reason": reason,
        }

    # -- Deadlines & compliance ----------------------------------------------

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, horizon_days: int = 365,
                       include_overdue: bool = True) -> dict:
        """Derive the inventory of dated obligations.

        Args:
            category: Filter by deadline category.
            subject_type: Filter by subject entity type.
            subject_id: Filter by subject entity id.
            horizon_days: Only include deadlines within this many days.
            include_overdue: Whether to include overdue deadlines.

        Returns:
            Dictionary with the computed deadline inventory.
        """
        filters = {
            "category": category, "subject_type": subject_type, "subject_id": subject_id,
            "horizon_days": horizon_days, "include_overdue": include_overdue,
        }
        deadlines = self._suite_deadlines(filters)
        return {"items": deadlines, "next_cursor": None}

    @tool
    def check_compliance(self, permit_id: Optional[str] = None, as_of: Optional[str] = None) -> dict:
        """Audit sweep recomputing all clocks and returning violations and warnings.

        Args:
            permit_id: Permit to audit; defaults to all permits.
            as_of: Date to audit as of; defaults to FacilityProfile.today.

        Returns:
            Dictionary with as_of, a list of violations, and a list of warnings.
        """
        if as_of is None:
            as_of = self._today()
        else:
            try:
                as_of = _date_only(as_of)
            except ValueError:
                return _err("INVALID_DATE", f"as_of date invalid: {as_of}", 422)

        violations = []
        warnings = []
        today = as_of

        permits = self.config.permits.values()
        if permit_id:
            if permit_id not in self.config.permits:
                return _err("PERMIT_NOT_FOUND", f"Permit {permit_id} not found.", 404)
            permits = [self.config.permits[permit_id]]

        permit_ids = {p.permit_id for p in permits}

        for dmr in self.config.dmrs.values():
            if dmr.permit_id not in permit_ids:
                continue
            submitted = dmr.status in ("certified", "submitted")
            if submitted:
                continue
            days = _callable_days_between(today, dmr.due_date)
            if days < 0:
                violations.append({
                    "category": "dmr", "subject_id": dmr.dmr_id,
                    "obligation": f"File DMR for period ending {dmr.reporting_period_end}",
                    "basis": "40 CFR 122.41", "due_date": dmr.due_date,
                })
            elif days <= 30:
                warnings.append({
                    "category": "dmr", "subject_id": dmr.dmr_id,
                    "obligation": f"File DMR for period ending {dmr.reporting_period_end}",
                    "basis": "40 CFR 122.41", "due_date": dmr.due_date,
                })

        for dmr in self.config.dmrs.values():
            for exc in dmr.exceedances:
                if exc.reported or dmr.permit_id not in permit_ids:
                    continue
                due = exc.report_deadline or exc.exceedance_date
                if _callable_days_between(today, due) < 0:
                    violations.append({
                        "category": "exceedance", "subject_id": exc.exceedance_id,
                        "obligation": f"Report exceedance of parameter {exc.parameter_code}",
                        "basis": "40 CFR 122.41", "due_date": due,
                    })

        for permit in permits:
            for mil in permit.compliance_schedule:
                if mil.status == "completed":
                    continue
                if _callable_days_between(today, mil.due_date) < 0:
                    violations.append({
                        "category": "milestone", "subject_id": mil.milestone_id,
                        "obligation": f"Complete milestone {mil.action_type}",
                        "basis": "40 CFR 122.41(l)", "due_date": mil.due_date,
                    })

        for enf in self.config.enforcement_actions.values():
            if enf.permit_id not in permit_ids:
                continue
            if enf.status in ("responded", "settled", "resolved"):
                continue
            if _callable_days_between(today, enf.response_due_date) < 0:
                violations.append({
                    "category": "enforcement", "subject_id": enf.enforcement_id,
                    "obligation": f"Respond to {enf.action_type}",
                    "basis": "enforcement action", "due_date": enf.response_due_date,
                })

        for notice in self.config.citizen_suit_notices.values():
            if notice.permit_id not in permit_ids:
                continue
            if notice.suit_filed:
                continue
            days = _callable_days_between(today, notice.sixty_day_deadline)
            if days < 0:
                violations.append({
                    "category": "citizen_suit", "subject_id": notice.notice_id,
                    "obligation": f"CWA 505 notice from {notice.claimant} - resolve before suit",
                    "basis": "CWA \u00a7505", "due_date": notice.sixty_day_deadline,
                })
            elif days <= 60:
                warnings.append({
                    "category": "citizen_suit", "subject_id": notice.notice_id,
                    "obligation": f"CWA 505 notice from {notice.claimant} within 60-day window",
                    "basis": "CWA \u00a7505", "due_date": notice.sixty_day_deadline,
                })

        for permit in permits:
            if permit.permit_type != "individual":
                continue
            renewal = next((r for r in self.config.renewals.values() if r.permit_id == permit.permit_id), None)
            if renewal and renewal.application_status in ("submitted", "draft_permit_noticed", "final_decision"):
                continue
            eff_status = self._effective_permit_status(permit, as_of=today)
            if eff_status == "administratively_continued":
                violations.append({
                    "category": "renewal", "subject_id": permit.permit_id,
                    "obligation": "Permit administratively continued; final renewal decision required",
                    "basis": "40 CFR 122.21(d)", "due_date": permit.expiration_date,
                })
                continue
            if permit.expiration_date:
                days = _callable_days_between(today, permit.expiration_date)
                app_due = _add_days(permit.expiration_date, -self.config.profile.policy_windows.renewal_advance_days)
                if days < 0:
                    violations.append({
                        "category": "renewal", "subject_id": permit.permit_id,
                        "obligation": "Permit expired; renewal requires administratively continued status",
                        "basis": "40 CFR 122.21(d)", "due_date": permit.expiration_date,
                    })
                elif days <= self.config.profile.policy_windows.renewal_advance_days:
                    warnings.append({
                        "category": "renewal", "subject_id": permit.permit_id,
                        "obligation": "Renewal application due before expiry",
                        "basis": "40 CFR 122.21(d)", "due_date": app_due,
                    })

        for cov in self.config.stormwater_coverages.values():
            if cov.permit_id not in permit_ids or cov.status == "terminated":
                continue
            if cov.annual_report_due and cov.annual_report_submitted is None:
                days = _callable_days_between(today, cov.annual_report_due)
                if days < 0:
                    violations.append({
                        "category": "msgp_annual_report", "subject_id": cov.coverage_id,
                        "obligation": "Submit MSGP annual report",
                        "basis": "2021 MSGP", "due_date": cov.annual_report_due,
                    })
                elif days <= 30:
                    warnings.append({
                        "category": "msgp_annual_report", "subject_id": cov.coverage_id,
                        "obligation": "Submit MSGP annual report",
                        "basis": "2021 MSGP", "due_date": cov.annual_report_due,
                    })

        for rep in self.config.discharge_reports.values():
            if not rep.verbal_notified and _callable_days_between(today, _date_only(rep.deadline_24h)) < 0:
                violations.append({
                    "category": "bypass", "subject_id": rep.report_id,
                    "obligation": "24-hour verbal notification of discharge",
                    "basis": "40 CFR 122.41(m)", "due_date": _date_only(rep.deadline_24h),
                })
            if not rep.written_report_submitted and _callable_days_between(today, _date_only(rep.deadline_5d)) < 0:
                violations.append({
                    "category": "bypass", "subject_id": rep.report_id,
                    "obligation": "5-day written report of discharge",
                    "basis": "40 CFR 122.41(m)", "due_date": _date_only(rep.deadline_5d),
                })

        return {"as_of": today, "violations": violations, "warnings": warnings}


TOOL_CLASS = NpdesPermitComplianceDesk