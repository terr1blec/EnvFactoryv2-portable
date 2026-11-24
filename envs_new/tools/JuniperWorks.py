"""JuniperWorks people-operations console (employer JW-0142)."""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

EMPLOYER_ID = "JW-0142"
LOCAL_TZ = ZoneInfo("America/Los_Angeles")
INITIAL_TIME = "2026-08-03T16:00:00+00:00"
BIWEEKLY_ANCHOR = date(2026, 9, 4)

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

ScreeningPackage = Literal["STANDARD", "SAFETY_SENSITIVE", "DRIVING", "STANDARD_PLUS_DRIVING"]
ExamType = Literal["PHYSICAL", "DRUG_SCREEN", "PHYSICAL_AND_DRUG"]
DrugPanel = Literal["NON_DOT_5", "DOT_5", "NONE"]
PhysicalProtocol = Literal[
    "WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"
]
AccessProfile = Literal[
    "PRODUCTION_HOURLY", "WAREHOUSE_HOURLY", "MAINTENANCE", "OFFICE", "FIELD_SERVICE"
]
EquipmentPackage = Literal[
    "STANDARD_HOURLY", "MAINTENANCE_KIT", "OFFICE_LAPTOP", "FIELD_SERVICE_KIT", "NONE"
]
PayType = Literal["HOURLY", "SALARY"]
FlsaStatus = Literal["NON_EXEMPT", "EXEMPT"]
PayFrequency = Literal["BIWEEKLY", "SEMICONTHLY"]
ReasonCode = Literal["VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT"]
SystemName = Literal["EMAIL", "BADGE", "WMS", "PAYROLL_PORTAL", "VPN"]
AdjudicationFlag = Literal[
    "IDENTITY_MISMATCH", "CRIMINAL_RECORD", "MOTOR_VEHICLE_RECORD",
    "SEX_OFFENDER_REGISTRY", "OTHER",
]

WIRE_ID_FIELDS: Dict[str, str] = {
    "SCREENING_ORDER": "screening_order_id",
    "OCCUPATIONAL_EXAM_ORDER": "exam_order_id",
    "ACCESS_REQUEST": "access_request_id",
    "PAYROLL_SETUP": "payroll_setup_id",
    "OFFBOARDING_REQUEST": "offboarding_request_id",
    "TERMINATION_NOTICE": "termination_notice_id",
    "SCREENING_REPORT": "screening_report_id",
    "FITNESS_DETERMINATION": "fitness_determination_id",
    "ACCESS_CONFIRMATION": "access_confirmation_id",
    "PAYROLL_CONFIRMATION": "payroll_confirmation_id",
    "OFFBOARDING_CONFIRMATION": "offboarding_confirmation_id",
    "TERMINATION_CONFIRMATION": "termination_confirmation_id",
}

FACTOR_KEYS = (
    "seriousness",
    "number_and_types",
    "time_elapsed_excluding_incarceration",
    "rehabilitation_good_conduct_work_experience_education_training",
    "duties_and_responsibilities",
    "place_and_manner",
)


# ---------------------------------------------------------------------------
# refusal plumbing and small pure helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


def _check_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("VALIDATION_ERROR", f"{field} must be a non-empty string", field)
    return value


def _check_choice(value, allowed, field: str):
    if value not in allowed:
        _refuse(
            "VALIDATION_ERROR",
            f"{field} must be one of {list(allowed)}, received {value!r}",
            field,
        )
    return value


def _check_date(value, field: str) -> str:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        _refuse("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        _refuse("VALIDATION_ERROR", f"{field} is not a real calendar date: {value!r}", field)
    if parsed.isoformat() != value:
        _refuse("VALIDATION_ERROR", f"{field} must be exactly YYYY-MM-DD: {value!r}", field)
    return value


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("not timezone aware")
    return parsed


def _check_instant(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("VALIDATION_ERROR", f"{field} must be a timezone-aware ISO 8601 instant", field)
    try:
        _parse_instant(value)
    except ValueError:
        _refuse("VALIDATION_ERROR", f"{field} is not a timezone-aware ISO 8601 instant: {value!r}", field)
    return value


def _to_z(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_amount(value, field: str, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("VALIDATION_ERROR", f"{field} must be a number", field)
    amount = float(value)
    if not math.isfinite(amount):
        _refuse("VALIDATION_ERROR", f"{field} must be finite", field)
    dec = Decimal(str(amount))
    if dec.as_tuple().exponent < -2:
        _refuse("VALIDATION_ERROR", f"{field} allows at most two fractional digits", field)
    if dec < 0 or (dec == 0 and not allow_zero):
        _refuse("VALIDATION_ERROR", f"{field} must be greater than zero", field)
    return amount


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def next_regular_payday(frequency: str, last_working_day: date) -> date:
    """First regular payday strictly after ``last_working_day`` for the frequency."""
    if frequency == "BIWEEKLY":
        current = BIWEEKLY_ANCHOR
        while current <= last_working_day:
            current = current + timedelta(days=14)
        while current - timedelta(days=14) > last_working_day:
            current = current - timedelta(days=14)
        return current
    year, month = last_working_day.year, last_working_day.month
    for candidate in (date(year, month, 15), _month_end(year, month)):
        if candidate > last_working_day:
            return candidate
    year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return date(year, month, 15)


def _second_business_day_at_1700(notice: datetime) -> datetime:
    local = notice.astimezone(LOCAL_TZ)
    day = local.date()
    counted = 0
    while counted < 2:
        day = day + timedelta(days=1)
        if day.weekday() < 5:
            counted += 1
    return datetime(day.year, day.month, day.day, 17, 0, tzinfo=LOCAL_TZ)


def _local_midnight_after(day: date) -> datetime:
    following = day + timedelta(days=1)
    return datetime(following.year, following.month, following.day, 0, 0, tzinfo=LOCAL_TZ)


# ---------------------------------------------------------------------------
# reference rows
# ---------------------------------------------------------------------------


class SiteRow(BaseModel):
    code: str = Field(..., description="Site code, for example PLNT-01.")
    name: str = Field(..., description="Human-readable site name.")


class CostCenterRow(BaseModel):
    code: str = Field(..., description="Cost center code, for example PLNT-MAINT.")
    name: str = Field(..., description="Human-readable cost center name.")


class PositionRow(BaseModel):
    code: str = Field(..., description="Position code, for example MAINT-TECH-2.")
    title: str = Field(..., description="Human-readable position title.")
    screening_package: ScreeningPackage = Field(..., description="Screening package for this position.")
    exam_type: ExamType = Field(..., description="Occupational exam type for this position.")
    drug_panel: DrugPanel = Field(..., description="Drug panel configured for this position.")
    physical_protocol: Optional[PhysicalProtocol] = Field(
        ..., description="Physical protocol, null only when the position orders a drug screen alone."
    )
    access_profile: AccessProfile = Field(..., description="IT access profile for this position.")
    equipment_package: EquipmentPackage = Field(..., description="IT equipment package for this position.")
    pay_type: PayType = Field(..., description="Pay type for this position.")
    flsa_status: FlsaStatus = Field(..., description="FLSA status for this position.")
    pay_frequency: PayFrequency = Field(..., description="Pay frequency for this position.")
    safety_sensitive_identified_on: Optional[str] = Field(
        None, description="Date the position was designated safety sensitive before applications, or null."
    )


# ---------------------------------------------------------------------------
# local business records
# ---------------------------------------------------------------------------


class Requisition(BaseModel):
    requisition_id: str = Field(..., description="Business identifier such as REQ-2026-0031.")
    site_code: str = Field(..., description="Site code the requisition hires into.")
    position_code: str = Field(..., description="Position code the requisition hires into.")
    cost_center: str = Field(..., description="Cost center code charged for the position.")
    openings: int = Field(..., ge=1, description="Number of approved openings.")
    target_start_date: str = Field(..., description="Target start date YYYY-MM-DD.")
    status: Literal["OPEN", "CLOSED"] = Field(..., description="OPEN or CLOSED.")


class Candidate(BaseModel):
    candidate_id: str = Field(..., description="Case identifier such as CAND-2026-0142.")
    requisition_id: str = Field(..., description="Requisition that originated the candidate.")
    legal_name: str = Field(..., description="Candidate legal name used on handoff wires.")
    email: str = Field(..., description="Candidate email used on handoff wires.")
    applied_on: Optional[str] = Field(None, description="Application date YYYY-MM-DD.")
    otherwise_qualified_on: Optional[str] = Field(
        None, description="Date basic criteria were met before any criminal-history inquiry."
    )
    stage: Literal[
        "APPLIED", "OFFER_ACCEPTED", "SCREENING_IN_PROGRESS", "READY_FOR_HIRE",
        "HIRED", "NOT_HIRED",
    ] = Field(..., description="Current candidate stage.")


class OfferVersion(BaseModel):
    offer_id: str = Field(..., description="Business identifier such as OFR-2026-0087.")
    version: int = Field(..., ge=1, description="Version, highest is current.")
    supersedes_version: Optional[int] = Field(
        ..., description="Null for version 1, otherwise the immediately prior version."
    )
    candidate_id: str = Field(..., description="Candidate receiving the offer.")
    requisition_id: str = Field(..., description="Requisition supplying position, site and cost center.")
    position_code: str = Field(..., description="Position code from the requisition.")
    site_code: str = Field(..., description="Site code from the requisition.")
    cost_center: str = Field(..., description="Cost center from the requisition.")
    pay_type: PayType = Field(..., description="HOURLY or SALARY.")
    hourly_rate: Optional[float] = Field(None, description="USD per hour for HOURLY, null for SALARY.")
    annual_salary: Optional[float] = Field(None, description="USD per year for SALARY, null for HOURLY.")
    flsa_status: FlsaStatus = Field(..., description="NON_EXEMPT or EXEMPT.")
    pay_frequency: PayFrequency = Field(..., description="BIWEEKLY or SEMICONTHLY.")
    start_date: str = Field(..., description="Contingent start date YYYY-MM-DD.")
    accepted_on: str = Field(..., description="Offer acceptance date YYYY-MM-DD.")
    status: Literal["ACCEPTED", "WITHDRAWN"] = Field(..., description="ACCEPTED or WITHDRAWN.")


class OfferChain(BaseModel):
    offer_id: str = Field(..., description="Business identifier of the offer.")
    versions: List[OfferVersion] = Field(default_factory=list, description="Immutable offer versions.")


class ScreeningAdjudication(BaseModel):
    adjudication_id: str = Field(..., description="Local decision identifier.")
    candidate_id: str = Field(..., description="Candidate subject of the decision.")
    screening_report_id: str = Field(..., description="Received screening report relied on.")
    screening_version: int = Field(..., ge=1, description="Exact received report version relied on.")
    report_result: str = Field(..., description="CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN.")
    adjudication_flags: List[str] = Field(..., description="Flags copied from the report.")
    outcome: Literal[
        "ADVANCE", "REQUEST_CLARIFICATION", "PRE_ADVERSE_HOLD", "NO_ADVERSE_ACTION", "DECLINED",
    ] = Field(..., description="Local adjudication outcome.")
    adverse_action_case_id: Optional[str] = Field(
        None, description="Opened adverse-action case, or null."
    )
    decided_at: str = Field(..., description="Instant the decision was recorded.")


class AdverseActionCase(BaseModel):
    adverse_action_case_id: str = Field(..., description="Local adverse-action case identifier.")
    candidate_id: str = Field(..., description="Candidate subject of the contemplated action.")
    screening_report_id: str = Field(..., description="Received report relied on.")
    screening_version: int = Field(..., ge=1, description="Exact report version relied on.")
    specific_record_identified: str = Field(
        ..., description="Adult conviction record specifically identified to the applicant."
    )
    pre_adverse_notice_sent_at: str = Field(..., description="Instant the pre-adverse notice was issued.")
    hold_through: str = Field(..., description="Earliest instant a final decision may be recorded.")
    response_received_at: Optional[str] = Field(None, description="Instant a response was recorded, or null.")
    response_summary: Optional[str] = Field(None, description="Operator summary of the response, or null.")
    decision: Literal["PENDING", "RESCINDED", "ADVERSE_ACTION_TAKEN"] = Field(
        ..., description="PENDING, RESCINDED or ADVERSE_ACTION_TAKEN."
    )
    factor_assessments: Optional[Dict[str, str]] = Field(
        None, description="Six Washington factor assessments when adverse action was taken, otherwise null."
    )
    written_decision_at: Optional[str] = Field(None, description="Instant the final decision was recorded.")


class FitnessAdjudication(BaseModel):
    fitness_adjudication_id: str = Field(..., description="Local fitness decision identifier.")
    candidate_id: str = Field(..., description="Candidate subject of the determination.")
    fitness_determination_id: str = Field(..., description="Received fitness determination relied on.")
    fitness_version: int = Field(..., ge=1, description="Exact received determination version relied on.")
    result: str = Field(..., description="Provider fitness result.")
    restrictions: List[str] = Field(..., description="Restriction strings copied from the determination.")
    drug_test_result: str = Field(..., description="Provider drug test result, stored as received.")
    effective_on: str = Field(..., description="First date the determination may be relied on.")
    expires_on: str = Field(..., description="Last date the determination may be relied on.")
    authorizes_work: bool = Field(..., description="True only for FIT or FIT_WITH_RESTRICTIONS.")
    decided_at: str = Field(..., description="Instant the determination was accepted locally.")


class Employee(BaseModel):
    employee_id: str = Field(..., description="Local employee identifier such as EMP-0214.")
    candidate_id: str = Field(..., description="Candidate from which the employee was hired.")
    legal_name: str = Field(..., description="Employee legal name.")
    email: str = Field(..., description="Employee email.")
    site_code: str = Field(..., description="Employee site.")
    position_code: str = Field(..., description="Employee position.")
    cost_center: str = Field(..., description="Employee cost center.")
    access_profile: AccessProfile = Field(..., description="IT access profile from position access policy.")
    equipment_package: EquipmentPackage = Field(..., description="IT equipment package from position access policy.")
    hire_date: str = Field(..., description="Start date from the accepted offer at hire.")
    status: Literal["ACTIVE_PENDING_START", "ACTIVE", "TERMINATION_PENDING"] = Field(
        ..., description="Stored employment workflow status."
    )


class TerminationVersion(BaseModel):
    termination_id: str = Field(..., description="Business identifier such as TERM-2026-0004.")
    version: int = Field(..., ge=1, description="Version, highest is current.")
    supersedes_version: Optional[int] = Field(
        ..., description="Null for version 1, otherwise the immediately prior version."
    )
    employee_id: str = Field(..., description="Employee being separated.")
    last_working_day: str = Field(..., description="Last day worked YYYY-MM-DD.")
    effective_at: str = Field(..., description="Instant access must end.")
    reason_code: ReasonCode = Field(..., description="Separation reason code.")
    final_pay_date: str = Field(..., description="Final pay date YYYY-MM-DD.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class TerminationChain(BaseModel):
    termination_id: str = Field(..., description="Business identifier of the termination record.")
    versions: List[TerminationVersion] = Field(
        default_factory=list, description="Immutable termination versions."
    )


# ---------------------------------------------------------------------------
# partner wire payloads, stored verbatim
# ---------------------------------------------------------------------------


class AccountWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: SystemName = Field(..., description="Account system enum.")
    username: str = Field(..., description="Exact username string.")


class ScreeningOrderWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screening_order_id: str = Field(..., description="Screening order business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    requisition_id: str = Field(..., description="Requisition identifier.")
    position_code: str = Field(..., description="Position code.")
    site_code: str = Field(..., description="Site code.")
    screening_package: ScreeningPackage = Field(..., description="Ordered screening package.")
    candidate_legal_name: str = Field(..., description="Candidate legal name.")
    candidate_email: str = Field(..., description="Candidate email.")
    disclosure_authorized: bool = Field(..., description="True when disclosure and authorization are on file.")
    offer_accepted_on: str = Field(..., description="Offer acceptance date YYYY-MM-DD.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class ScreeningReportWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    screening_report_id: str = Field(..., description="Report business identifier.")
    screening_order_id: str = Field(..., description="Screening order the report answers.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    completed_at: str = Field(..., description="Report completion instant.")
    report_date: str = Field(..., description="Report date YYYY-MM-DD.")
    result: Literal["CLEAR", "CONSIDER", "INCOMPLETE", "WITHDRAWN"] = Field(..., description="Report result.")
    adjudication_flags: List[AdjudicationFlag] = Field(..., description="Zero or more adjudication flags.")
    summary_note: Optional[str] = Field(..., description="Additional note, or null.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(..., description="FINAL, CORRECTED or WITHDRAWN.")


class OccupationalExamOrderWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exam_order_id: str = Field(..., description="Exam order business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    requisition_id: str = Field(..., description="Requisition identifier.")
    position_code: str = Field(..., description="Position code.")
    site_code: str = Field(..., description="Site code.")
    candidate_legal_name: str = Field(..., description="Candidate legal name.")
    candidate_email: str = Field(..., description="Candidate email.")
    exam_type: ExamType = Field(..., description="Ordered exam type.")
    drug_panel: DrugPanel = Field(..., description="Ordered drug panel.")
    physical_protocol: Optional[PhysicalProtocol] = Field(
        ..., description="Physical protocol, or null for a drug screen alone."
    )
    scheduled_on: str = Field(..., description="Scheduled exam date YYYY-MM-DD.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class FitnessDeterminationWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fitness_determination_id: str = Field(..., description="Determination business identifier.")
    exam_order_id: str = Field(..., description="Exam order the determination answers.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    exam_completed_at: str = Field(..., description="Exam completion instant.")
    result: Literal[
        "FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"
    ] = Field(..., description="Provider fitness result.")
    restrictions: List[str] = Field(..., description="Restriction strings.")
    drug_test_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "NOT_APPLICABLE"] = Field(
        ..., description="Provider drug test result."
    )
    effective_on: str = Field(..., description="First reliance date YYYY-MM-DD.")
    expires_on: str = Field(..., description="Last reliance date YYYY-MM-DD.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(..., description="FINAL, CORRECTED or WITHDRAWN.")


class AccessRequestWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_request_id: str = Field(..., description="Access request business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    site_code: str = Field(..., description="Site code.")
    access_profile: AccessProfile = Field(..., description="Requested access profile.")
    equipment_package: EquipmentPackage = Field(..., description="Requested equipment package.")
    start_date: str = Field(..., description="Start date YYYY-MM-DD.")
    screening_report_id: str = Field(..., description="Cited screening report identifier.")
    screening_version: int = Field(..., ge=1, description="Cited screening report version.")
    fitness_determination_id: str = Field(..., description="Cited fitness determination identifier.")
    fitness_version: int = Field(..., ge=1, description="Cited fitness determination version.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class AccessConfirmationWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_confirmation_id: str = Field(..., description="Confirmation business identifier.")
    access_request_id: str = Field(..., description="Access request answered.")
    request_version: int = Field(..., ge=1, description="Answered access request version.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    accounts: List[AccountWire] = Field(..., description="Provisioned accounts.")
    equipment_asset_tags: List[str] = Field(..., description="Equipment asset tags, may be empty.")
    effective_start: str = Field(..., description="Effective start date YYYY-MM-DD.")
    completed_at: str = Field(..., description="Completion instant.")
    exception_note: Optional[str] = Field(..., description="Exception note, null for PROVISIONED or CANCELLED.")
    status: Literal[
        "PROVISIONED", "PARTIAL", "PENDING", "DECLINED", "CANCELLED"
    ] = Field(..., description="Provisioning status.")


class PayrollSetupWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payroll_setup_id: str = Field(..., description="Payroll setup business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    candidate_id: str = Field(..., description="Candidate identifier.")
    offer_id: str = Field(..., description="Accepted offer business identifier.")
    offer_version: int = Field(..., ge=1, description="Accepted offer version.")
    position_code: str = Field(..., description="Position code.")
    site_code: str = Field(..., description="Site code.")
    cost_center: str = Field(..., description="Cost center code.")
    pay_type: PayType = Field(..., description="HOURLY or SALARY.")
    hourly_rate: Optional[float] = Field(..., description="USD per hour, or null.")
    annual_salary: Optional[float] = Field(..., description="USD per year, or null.")
    flsa_status: FlsaStatus = Field(..., description="NON_EXEMPT or EXEMPT.")
    pay_frequency: PayFrequency = Field(..., description="BIWEEKLY or SEMICONTHLY.")
    start_date: str = Field(..., description="Start date YYYY-MM-DD.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class PayrollConfirmationWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payroll_confirmation_id: str = Field(..., description="Confirmation business identifier.")
    payroll_setup_id: str = Field(..., description="Payroll setup answered.")
    setup_version: int = Field(..., ge=1, description="Answered payroll setup version.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    payroll_id: str = Field(..., description="Partner payroll identifier.")
    first_pay_date: str = Field(..., description="First pay date YYYY-MM-DD.")
    pay_frequency: PayFrequency = Field(..., description="BIWEEKLY or SEMICONTHLY.")
    completed_at: str = Field(..., description="Completion instant.")
    exception_note: Optional[str] = Field(..., description="Exception note, null for SETUP_COMPLETE.")
    status: Literal[
        "SETUP_COMPLETE", "PENDING", "REJECTED", "TERMINATED"
    ] = Field(..., description="Payroll setup status.")


class OffboardingRequestWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offboarding_request_id: str = Field(..., description="Offboarding request business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    site_code: str = Field(..., description="Site code.")
    access_profile: AccessProfile = Field(..., description="Access profile to remove.")
    termination_id: str = Field(..., description="Termination record business identifier.")
    termination_version: int = Field(..., ge=1, description="Termination record version.")
    last_working_day: str = Field(..., description="Last working day YYYY-MM-DD.")
    effective_at: str = Field(..., description="Instant access must end.")
    reason_code: ReasonCode = Field(..., description="Separation reason code.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class OffboardingConfirmationWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offboarding_confirmation_id: str = Field(..., description="Confirmation business identifier.")
    offboarding_request_id: str = Field(..., description="Offboarding request answered.")
    request_version: int = Field(..., ge=1, description="Answered offboarding request version.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    effective_at: str = Field(..., description="Access-end instant.")
    disabled_accounts: List[SystemName] = Field(..., description="Disabled account systems, may be empty.")
    returned_asset_tags: List[str] = Field(..., description="Returned asset tags, may be empty.")
    exception_note: Optional[str] = Field(..., description="Exception note, null for DEPROVISIONED or CANCELLED.")
    completed_at: str = Field(..., description="Completion instant.")
    status: Literal[
        "DEPROVISIONED", "PARTIAL", "PENDING", "CANCELLED"
    ] = Field(..., description="Deprovisioning status.")


class TerminationNoticeWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    termination_notice_id: str = Field(..., description="Termination notice business identifier.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    termination_id: str = Field(..., description="Termination record business identifier.")
    termination_version: int = Field(..., ge=1, description="Termination record version.")
    last_working_day: str = Field(..., description="Last working day YYYY-MM-DD.")
    reason_code: ReasonCode = Field(..., description="Separation reason code.")
    final_pay_date: str = Field(..., description="Final pay date YYYY-MM-DD.")
    requested_at: str = Field(..., description="Request instant, ISO 8601.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(..., description="SUBMITTED or CANCELLED.")


class TerminationConfirmationWire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    termination_confirmation_id: str = Field(..., description="Confirmation business identifier.")
    termination_notice_id: str = Field(..., description="Termination notice answered.")
    notice_version: int = Field(..., ge=1, description="Answered notice version.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    employer_id: str = Field(..., description="Employer identifier JW-0142.")
    employee_id: str = Field(..., description="Employee identifier.")
    payroll_id: str = Field(..., description="Partner payroll identifier.")
    final_pay_date: str = Field(..., description="Final pay date YYYY-MM-DD.")
    final_pay_amount: Optional[float] = Field(..., description="Final pay amount in USD, or null.")
    completed_at: str = Field(..., description="Completion instant.")
    exception_note: Optional[str] = Field(..., description="Exception note, null for TERMINATED.")
    status: Literal[
        "TERMINATED", "PENDING", "REJECTED", "CANCELLED"
    ] = Field(..., description="Termination status.")


WirePayload = Union[
    ScreeningOrderWire,
    ScreeningReportWire,
    OccupationalExamOrderWire,
    FitnessDeterminationWire,
    AccessRequestWire,
    AccessConfirmationWire,
    PayrollSetupWire,
    PayrollConfirmationWire,
    OffboardingRequestWire,
    OffboardingConfirmationWire,
    TerminationNoticeWire,
    TerminationConfirmationWire,
]


class HandoffVersion(BaseModel):
    direction: Literal["OUTBOUND", "INBOUND"] = Field(..., description="OUTBOUND or INBOUND.")
    record_type: str = Field(..., description="Wire record type.")
    business_id: str = Field(..., description="Type-specific business identifier from the wire.")
    version: int = Field(..., ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(..., description="Null for version 1, otherwise prior version.")
    status: str = Field(..., description="Wire status value for the record type.")
    payload: WirePayload = Field(..., description="Exact wire keys and values for the record type.")
    occurred_at: str = Field(..., description="Local export or import instant, outside the wire payload.")


class HandoffChain(BaseModel):
    business_id: str = Field(..., description="Type-specific business identifier.")
    record_type: str = Field(..., description="Wire record type of every version in the chain.")
    versions: List[HandoffVersion] = Field(default_factory=list, description="Immutable wire versions.")


# ---------------------------------------------------------------------------
# seeded opening data
# ---------------------------------------------------------------------------

DEFAULT_SITES = {
    "PLNT-01": {"code": "PLNT-01", "name": "Walla Walla Plant"},
    "WHSE-02": {"code": "WHSE-02", "name": "Eastgate Warehouse"},
    "OFC-03": {"code": "OFC-03", "name": "Administrative Office"},
}

DEFAULT_COST_CENTERS = {
    "PLNT-MAINT": {"code": "PLNT-MAINT", "name": "Plant Maintenance"},
    "PLNT-PROD": {"code": "PLNT-PROD", "name": "Plant Production"},
    "WHSE-OPS": {"code": "WHSE-OPS", "name": "Warehouse Operations"},
    "OFC-ADMIN": {"code": "OFC-ADMIN", "name": "Office Administration"},
}

DEFAULT_POSITIONS = {
    "MAINT-TECH-2": {
        "code": "MAINT-TECH-2",
        "title": "Maintenance Technician II",
        "screening_package": "SAFETY_SENSITIVE",
        "exam_type": "PHYSICAL_AND_DRUG",
        "drug_panel": "NON_DOT_5",
        "physical_protocol": "MAINTENANCE_TECHNICIAN",
        "access_profile": "MAINTENANCE",
        "equipment_package": "MAINTENANCE_KIT",
        "pay_type": "HOURLY",
        "flsa_status": "NON_EXEMPT",
        "pay_frequency": "BIWEEKLY",
        "safety_sensitive_identified_on": "2026-05-15",
    },
    "PROD-ASSOC-1": {
        "code": "PROD-ASSOC-1",
        "title": "Production Associate I",
        "screening_package": "STANDARD",
        "exam_type": "PHYSICAL_AND_DRUG",
        "drug_panel": "NON_DOT_5",
        "physical_protocol": "WAREHOUSE_MATERIAL_HANDLER",
        "access_profile": "PRODUCTION_HOURLY",
        "equipment_package": "STANDARD_HOURLY",
        "pay_type": "HOURLY",
        "flsa_status": "NON_EXEMPT",
        "pay_frequency": "BIWEEKLY",
        "safety_sensitive_identified_on": None,
    },
    "CDL-DRIVER-1": {
        "code": "CDL-DRIVER-1",
        "title": "Delivery Driver",
        "screening_package": "DRIVING",
        "exam_type": "PHYSICAL_AND_DRUG",
        "drug_panel": "DOT_5",
        "physical_protocol": "CDL_DRIVER",
        "access_profile": "FIELD_SERVICE",
        "equipment_package": "FIELD_SERVICE_KIT",
        "pay_type": "HOURLY",
        "flsa_status": "NON_EXEMPT",
        "pay_frequency": "SEMICONTHLY",
        "safety_sensitive_identified_on": "2026-05-15",
    },
    "OFFICE-ADMIN-2": {
        "code": "OFFICE-ADMIN-2",
        "title": "Office Administrator",
        "screening_package": "STANDARD",
        "exam_type": "PHYSICAL",
        "drug_panel": "NONE",
        "physical_protocol": "OFFICE",
        "access_profile": "OFFICE",
        "equipment_package": "OFFICE_LAPTOP",
        "pay_type": "SALARY",
        "flsa_status": "EXEMPT",
        "pay_frequency": "SEMICONTHLY",
        "safety_sensitive_identified_on": None,
    },
}

DEFAULT_REQUISITIONS = {
    "REQ-2026-0031": {
        "requisition_id": "REQ-2026-0031",
        "site_code": "PLNT-01",
        "position_code": "MAINT-TECH-2",
        "cost_center": "PLNT-MAINT",
        "openings": 1,
        "target_start_date": "2026-08-24",
        "status": "OPEN",
    }
}

DEFAULT_CANDIDATES = {
    "CAND-2026-0142": {
        "candidate_id": "CAND-2026-0142",
        "requisition_id": "REQ-2026-0031",
        "legal_name": "Jordan Ellis",
        "email": "jordan.ellis@example.com",
        "applied_on": "2026-07-20",
        "otherwise_qualified_on": "2026-07-27",
        "stage": "SCREENING_IN_PROGRESS",
    }
}

DEFAULT_OFFERS = {
    "OFR-2026-0087": {
        "offer_id": "OFR-2026-0087",
        "versions": [
            {
                "offer_id": "OFR-2026-0087",
                "version": 1,
                "supersedes_version": None,
                "candidate_id": "CAND-2026-0142",
                "requisition_id": "REQ-2026-0031",
                "position_code": "MAINT-TECH-2",
                "site_code": "PLNT-01",
                "cost_center": "PLNT-MAINT",
                "pay_type": "HOURLY",
                "hourly_rate": 28.5,
                "annual_salary": None,
                "flsa_status": "NON_EXEMPT",
                "pay_frequency": "BIWEEKLY",
                "start_date": "2026-08-24",
                "accepted_on": "2026-07-28",
                "status": "ACCEPTED",
            }
        ],
    }
}

OPENING_SCREENING_ORDER = {
    "screening_order_id": "SCR-2026-0142",
    "version": 1,
    "supersedes_version": None,
    "employer_id": "JW-0142",
    "candidate_id": "CAND-2026-0142",
    "requisition_id": "REQ-2026-0031",
    "position_code": "MAINT-TECH-2",
    "site_code": "PLNT-01",
    "screening_package": "SAFETY_SENSITIVE",
    "candidate_legal_name": "Jordan Ellis",
    "candidate_email": "jordan.ellis@example.com",
    "disclosure_authorized": True,
    "offer_accepted_on": "2026-07-28",
    "requested_at": "2026-07-31T17:25:00Z",
    "status": "SUBMITTED",
}

DEFAULT_HANDOFFS = {
    "SCR-2026-0142": {
        "business_id": "SCR-2026-0142",
        "record_type": "SCREENING_ORDER",
        "versions": [
            {
                "direction": "OUTBOUND",
                "record_type": "SCREENING_ORDER",
                "business_id": "SCR-2026-0142",
                "version": 1,
                "supersedes_version": None,
                "status": "SUBMITTED",
                "payload": OPENING_SCREENING_ORDER,
                "occurred_at": "2026-07-31T17:25:00Z",
            }
        ],
    }
}


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Current instant, ISO 8601 with offset.")
    sites: Dict[str, SiteRow] = Field(
        default_factory=lambda: {k: SiteRow(**v) for k, v in DEFAULT_SITES.items()},
        description="Local site reference rows.",
    )
    cost_centers: Dict[str, CostCenterRow] = Field(
        default_factory=lambda: {k: CostCenterRow(**v) for k, v in DEFAULT_COST_CENTERS.items()},
        description="Local cost center reference rows.",
    )
    positions: Dict[str, PositionRow] = Field(
        default_factory=lambda: {k: PositionRow(**v) for k, v in DEFAULT_POSITIONS.items()},
        description="Local position reference rows carrying every position-level policy.",
    )
    requisitions: Dict[str, Requisition] = Field(
        default_factory=lambda: {k: Requisition(**v) for k, v in DEFAULT_REQUISITIONS.items()},
        description="Local requisitions keyed by requisition_id.",
    )
    candidates: Dict[str, Candidate] = Field(
        default_factory=lambda: {k: Candidate(**v) for k, v in DEFAULT_CANDIDATES.items()},
        description="Candidate case records keyed by candidate_id.",
    )
    offers: Dict[str, OfferChain] = Field(
        default_factory=lambda: {k: OfferChain(**v) for k, v in DEFAULT_OFFERS.items()},
        description="Offer version chains keyed by offer_id.",
    )
    employees: Dict[str, Employee] = Field(
        default_factory=dict, description="Employee master records keyed by employee_id."
    )
    terminations: Dict[str, TerminationChain] = Field(
        default_factory=dict, description="Termination version chains keyed by termination_id."
    )
    screening_adjudications: Dict[str, ScreeningAdjudication] = Field(
        default_factory=dict, description="Screening adjudications keyed by adjudication_id."
    )
    adverse_action_cases: Dict[str, AdverseActionCase] = Field(
        default_factory=dict, description="Adverse-action cases keyed by adverse_action_case_id."
    )
    fitness_adjudications: Dict[str, FitnessAdjudication] = Field(
        default_factory=dict, description="Fitness adjudications keyed by fitness_adjudication_id."
    )
    handoffs: Dict[str, HandoffChain] = Field(
        default_factory=lambda: {k: HandoffChain(**v) for k, v in DEFAULT_HANDOFFS.items()},
        description="Sent and received wire version chains keyed by business_id.",
    )
    candidate_seq: int = Field(142, ge=0, description="Last issued candidate counter.")
    offer_seq: int = Field(87, ge=0, description="Last issued offer counter.")
    employee_seq: int = Field(0, ge=0, description="Last issued employee counter.")
    screening_order_seq: int = Field(142, ge=0, description="Last issued screening order counter.")
    exam_order_seq: int = Field(0, ge=0, description="Last issued exam order counter.")
    access_request_seq: int = Field(0, ge=0, description="Last issued access request counter.")
    payroll_setup_seq: int = Field(0, ge=0, description="Last issued payroll setup counter.")
    offboarding_request_seq: int = Field(0, ge=0, description="Last issued offboarding request counter.")
    termination_notice_seq: int = Field(0, ge=0, description="Last issued termination notice counter.")
    termination_seq: int = Field(0, ge=0, description="Last issued termination record counter.")
    adjudication_seq: int = Field(0, ge=0, description="Last issued screening adjudication counter.")
    adverse_case_seq: int = Field(0, ge=0, description="Last issued adverse action case counter.")
    fitness_adjudication_seq: int = Field(0, ge=0, description="Last issued fitness adjudication counter.")


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/requisitions",
        "/candidates",
        "/offers",
        "/employees",
        "/terminations",
        "/screening_adjudications",
        "/adverse_action_cases",
        "/fitness_adjudications",
        "/handoffs",
    ],
    "advance": ["/handoffs"],
    "protected": ["/sites", "/cost_centers", "/positions"],
    "collections": {
        "/requisitions": {"key": "requisition_id"},
        "/candidates": {"key": "candidate_id", "counter": "/candidate_seq"},
        "/offers": {"key": "offer_id", "counter": "/offer_seq"},
        "/employees": {"key": "employee_id", "counter": "/employee_seq"},
        "/terminations": {"key": "termination_id", "counter": "/termination_seq"},
        "/screening_adjudications": {"key": "adjudication_id", "counter": "/adjudication_seq"},
        "/adverse_action_cases": {"key": "adverse_action_case_id", "counter": "/adverse_case_seq"},
        "/fitness_adjudications": {
            "key": "fitness_adjudication_id",
            "counter": "/fitness_adjudication_seq",
        },
        "/handoffs": {"key": "business_id"},
    },
}


def _check_version_chain(label: str, versions: list) -> None:
    numbers = sorted(v["version"] for v in versions)
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"{label} versions {numbers} are not a gap-free chain starting at 1")
    for version in versions:
        expected = None if version["version"] == 1 else version["version"] - 1
        if version.get("supersedes_version") != expected:
            raise ValueError(
                f"{label} v{version['version']} field supersedes_version="
                f"{version.get('supersedes_version')!r} must be {expected!r}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored seed and advance edits."""
    requisitions = after.get("requisitions") or {}
    candidates = after.get("candidates") or {}
    for candidate_id in sorted(candidates):
        row = candidates[candidate_id]
        if row.get("requisition_id") not in requisitions:
            raise ValueError(
                f"candidate {candidate_id} field requisition_id={row.get('requisition_id')!r} "
                f"is not an existing requisition; accepted values: {sorted(requisitions)}"
            )
        applied_on = row.get("applied_on")
        qualified_on = row.get("otherwise_qualified_on")
        if applied_on and qualified_on and qualified_on < applied_on:
            raise ValueError(
                f"candidate {candidate_id} field otherwise_qualified_on={qualified_on} must be "
                f"on or after applied_on={applied_on}"
            )
    for offer_id in sorted(after.get("offers") or {}):
        chain = after["offers"][offer_id]
        versions = chain.get("versions") or []
        _check_version_chain(f"offer {offer_id}", versions)
        for version in versions:
            candidate_id = version.get("candidate_id")
            if candidate_id not in candidates:
                raise ValueError(
                    f"offer {offer_id} v{version['version']} field candidate_id={candidate_id!r} "
                    f"is not an existing candidate; accepted values: {sorted(candidates)}"
                )
            requisition = requisitions.get(version.get("requisition_id"))
            if requisition is None:
                raise ValueError(
                    f"offer {offer_id} v{version['version']} field requisition_id="
                    f"{version.get('requisition_id')!r} is not an existing requisition"
                )
            for field_name in ("position_code", "site_code", "cost_center"):
                if version.get(field_name) != requisition.get(field_name):
                    raise ValueError(
                        f"offer {offer_id} v{version['version']} field {field_name}="
                        f"{version.get(field_name)!r} must equal requisition "
                        f"{requisition.get('requisition_id')} value {requisition.get(field_name)!r}"
                    )
    employees = after.get("employees") or {}
    for employee_id in sorted(employees):
        row = employees[employee_id]
        if row.get("candidate_id") not in candidates:
            raise ValueError(
                f"employee {employee_id} field candidate_id={row.get('candidate_id')!r} "
                f"is not an existing candidate; accepted values: {sorted(candidates)}"
            )
    for termination_id in sorted(after.get("terminations") or {}):
        chain = after["terminations"][termination_id]
        versions = chain.get("versions") or []
        _check_version_chain(f"termination {termination_id}", versions)
        for version in versions:
            if version.get("employee_id") not in employees:
                raise ValueError(
                    f"termination {termination_id} v{version['version']} field employee_id="
                    f"{version.get('employee_id')!r} is not an existing employee; "
                    f"accepted values: {sorted(employees)}"
                )
    for business_id in sorted(after.get("handoffs") or {}):
        chain = after["handoffs"][business_id]
        _check_version_chain(f"handoff {business_id}", chain.get("versions") or [])
    for adjudication_id in sorted(after.get("screening_adjudications") or {}):
        row = after["screening_adjudications"][adjudication_id]
        if row.get("candidate_id") not in candidates:
            raise ValueError(
                f"screening adjudication {adjudication_id} field candidate_id="
                f"{row.get('candidate_id')!r} is not an existing candidate"
            )
    for adjudication_id in sorted(after.get("fitness_adjudications") or {}):
        row = after["fitness_adjudications"][adjudication_id]
        if row.get("candidate_id") not in candidates:
            raise ValueError(
                f"fitness adjudication {adjudication_id} field candidate_id="
                f"{row.get('candidate_id')!r} is not an existing candidate"
            )


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock; reads derive every other time-driven value."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class JuniperWorks:
    """People Operations console for Juniper Works LLC (employer JW-0142)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_z(self) -> str:
        return _to_z(self._now())

    def _local_today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _year(self) -> int:
        return self._local_today().year

    # -- identifiers ------------------------------------------------------
    def _plan_id(self, seq_field: str, prefix: str, width: int, taken) -> Tuple[str, int]:
        """Reserve an unused identifier without touching state; the caller commits it."""
        number = getattr(self.config, seq_field)
        for _ in range(100000):
            number += 1
            identifier = f"{prefix}{number:0{width}d}"
            if not taken(identifier):
                return identifier, number
        _refuse("ID_ALLOCATION_FAILED", "no free identifier could be allocated", seq_field)

    def _commit_id(self, seq_field: str, number: int) -> None:
        setattr(self.config, seq_field, number)

    # -- reference lookups ------------------------------------------------
    def _requisition(self, requisition_id: str) -> Requisition:
        row = self.config.requisitions.get(requisition_id)
        if row is None:
            _refuse(
                "UNKNOWN_REFERENCE",
                f"requisition_id {requisition_id!r} is not a local requisition; "
                f"accepted values: {sorted(self.config.requisitions)}",
                "requisition_id",
            )
        return row

    def _position(self, position_code: str) -> PositionRow:
        row = self.config.positions.get(position_code)
        if row is None:
            _refuse(
                "UNKNOWN_REFERENCE",
                f"position_code {position_code!r} is not a local position; "
                f"accepted values: {sorted(self.config.positions)}",
                "position_code",
            )
        return row

    def _candidate(self, candidate_id: str) -> Candidate:
        row = self.config.candidates.get(candidate_id)
        if row is None:
            _refuse(
                "NOT_FOUND",
                f"candidate_id {candidate_id!r} is not a local candidate case",
                "candidate_id",
            )
        return row

    def _employee(self, employee_id: str) -> Employee:
        row = self.config.employees.get(employee_id)
        if row is None:
            _refuse(
                "NOT_FOUND",
                f"employee_id {employee_id!r} is not a local employee record",
                "employee_id",
            )
        return row

    def _offer_chain(self, offer_id: str) -> OfferChain:
        chain = self.config.offers.get(offer_id)
        if chain is None or not chain.versions:
            _refuse("NOT_FOUND", f"offer_id {offer_id!r} is not a local offer", "offer_id")
        return chain

    @staticmethod
    def _current_version(chain):
        return max(chain.versions, key=lambda item: item.version)

    def _current_accepted_offer(self, candidate_id: str) -> Optional[OfferVersion]:
        best = None
        for chain in self.config.offers.values():
            if not chain.versions:
                continue
            current = self._current_version(chain)
            if current.candidate_id != candidate_id or current.status != "ACCEPTED":
                continue
            key = (current.accepted_on, current.offer_id)
            if best is None or key > best[0]:
                best = (key, current)
        return best[1] if best else None

    # -- handoff lookups --------------------------------------------------
    def _handoff(self, record_type: str, business_id: str) -> Optional[HandoffVersion]:
        chain = self.config.handoffs.get(business_id)
        if chain is None or chain.record_type != record_type or not chain.versions:
            return None
        return self._current_version(chain)

    def _handoff_version(self, record_type: str, business_id: str, version: int) -> Optional[HandoffVersion]:
        chain = self.config.handoffs.get(business_id)
        if chain is None or chain.record_type != record_type:
            return None
        for item in chain.versions:
            if item.version == version:
                return item
        return None

    def _current_submitted_order(self, record_type: str, business_id: str) -> bool:
        """True only when the business ID's current outbound version is SUBMITTED."""
        record = self._handoff(record_type, business_id)
        return (
            record is not None
            and record.direction == "OUTBOUND"
            and record.status == "SUBMITTED"
        )

    def _require_handoff(self, record_type: str, business_id: str, field: str) -> HandoffVersion:
        record = self._handoff(record_type, business_id)
        if record is None:
            _refuse(
                "NOT_FOUND",
                f"{field} {business_id!r} is not a received or exported {record_type} record",
                field,
            )
        return record

    def _store_handoff(
        self,
        record_type: str,
        direction: str,
        business_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: str,
        payload: BaseModel,
    ) -> HandoffVersion:
        record = HandoffVersion(
            direction=direction,
            record_type=record_type,
            business_id=business_id,
            version=version,
            supersedes_version=supersedes_version,
            status=status,
            payload=payload,
            occurred_at=self._now_z(),
        )
        chain = self.config.handoffs.get(business_id)
        if chain is None:
            self.config.handoffs[business_id] = HandoffChain(
                business_id=business_id, record_type=record_type, versions=[record]
            )
        else:
            chain.versions.append(record)
            chain.versions.sort(key=lambda item: item.version)
        return record

    def _next_wire_version(self, record_type: str, business_id: str):
        chain = self.config.handoffs.get(business_id)
        if chain is None:
            return 1, None, None
        if chain.record_type != record_type:
            _refuse(
                "RECORD_TYPE_CONFLICT",
                f"{business_id!r} is already a {chain.record_type} chain, not {record_type}",
                "record_id",
            )
        current = self._current_version(chain)
        return current.version + 1, current.version, current

    def _import_wire(
        self,
        record_type: str,
        business_id: str,
        version: int,
        supersedes_version: Optional[int],
        payload: BaseModel,
    ) -> dict:
        chain = self.config.handoffs.get(business_id)
        if chain is not None and chain.record_type != record_type:
            _refuse(
                "RECORD_TYPE_CONFLICT",
                f"{business_id!r} is already a {chain.record_type} chain, not {record_type}",
                "record_id",
            )
        if version < 1:
            _refuse("VALIDATION_ERROR", "version must be a positive integer", "version")
        if version == 1:
            if supersedes_version is not None:
                _refuse(
                    "VALIDATION_ERROR",
                    "supersedes_version must be null for version 1",
                    "supersedes_version",
                )
        elif supersedes_version != version - 1:
            _refuse(
                "VALIDATION_ERROR",
                f"supersedes_version must be {version - 1} for version {version} of {business_id}",
                "supersedes_version",
            )
        existing = {}
        if chain is not None:
            existing = {item.version: item for item in chain.versions}
        if version in existing:
            stored = existing[version]
            if stored.payload == payload:
                _refuse(
                    "DUPLICATE_IMPORT",
                    f"version {version} of {business_id} has already been imported",
                    "version",
                )
            _refuse(
                "VERSION_CONFLICT",
                f"version {version} of {business_id} is already stored with different wire values",
                "version",
            )
        if version > 1 and (version - 1) not in existing:
            _refuse(
                "VERSION_GAP",
                f"version {version - 1} of {business_id} has not been received, so version "
                f"{version} cannot name it as its predecessor",
                "supersedes_version",
            )
        self._store_handoff(
            record_type,
            "INBOUND",
            business_id,
            version,
            supersedes_version,
            getattr(payload, "status"),
            payload,
        )
        return payload.model_dump()

    @staticmethod
    def _check_employer(employer_id: str) -> None:
        if employer_id != EMPLOYER_ID:
            _refuse(
                "VALIDATION_ERROR",
                f"employer_id must be {EMPLOYER_ID}, received {employer_id!r}",
                "employer_id",
            )

    # -- local evidence helpers ------------------------------------------
    def _current_screening_adj(self, candidate_id: str) -> Optional[ScreeningAdjudication]:
        best = None
        for row in self.config.screening_adjudications.values():
            if row.candidate_id != candidate_id:
                continue
            if best is None or row.adjudication_id > best.adjudication_id:
                best = row
        return best

    def _current_fitness_adj(self, candidate_id: str) -> Optional[FitnessAdjudication]:
        best = None
        for row in self.config.fitness_adjudications.values():
            if row.candidate_id != candidate_id:
                continue
            if best is None or row.fitness_adjudication_id > best.fitness_adjudication_id:
                best = row
        return best

    def _pending_adverse_case(self, candidate_id: str) -> Optional[AdverseActionCase]:
        found = None
        for row in self.config.adverse_action_cases.values():
            if row.candidate_id == candidate_id and row.decision == "PENDING":
                if found is None or row.adverse_action_case_id > found.adverse_action_case_id:
                    found = row
        return found

    def _employee_for_candidate(self, candidate_id: str) -> Optional[Employee]:
        for employee_id in sorted(self.config.employees):
            row = self.config.employees[employee_id]
            if row.candidate_id == candidate_id:
                return row
        return None

    def _current_termination(self, employee_id: str) -> Optional[TerminationVersion]:
        best = None
        for chain in self.config.terminations.values():
            if not chain.versions:
                continue
            current = self._current_version(chain)
            if current.employee_id != employee_id:
                continue
            if best is None or current.termination_id > best.termination_id:
                best = current
        return best

    def _latest_inbound(self, record_type: str, employee_id: Optional[str] = None,
                        candidate_id: Optional[str] = None) -> Optional[HandoffVersion]:
        best = None
        for business_id in sorted(self.config.handoffs):
            chain = self.config.handoffs[business_id]
            if chain.record_type != record_type or not chain.versions:
                continue
            current = self._current_version(chain)
            if current.direction != "INBOUND":
                continue
            payload = current.payload
            if employee_id is not None and getattr(payload, "employee_id", None) != employee_id:
                continue
            if candidate_id is not None and getattr(payload, "candidate_id", None) != candidate_id:
                continue
            if best is None:
                best = current
        return best

    def _current_notice_for_employee(self, employee_id: str) -> Optional[TerminationNoticeWire]:
        best = None
        best_id = None
        for business_id in sorted(self.config.handoffs):
            chain = self.config.handoffs[business_id]
            if chain.record_type != "TERMINATION_NOTICE" or not chain.versions:
                continue
            payload = self._current_version(chain).payload
            if payload.employee_id != employee_id:
                continue
            if best is None or payload.termination_notice_id > best_id:
                best = payload
                best_id = payload.termination_notice_id
        return best

    def _gate(self, candidate_id: str) -> dict:
        candidate = self.config.candidates.get(candidate_id)
        offer = self._current_accepted_offer(candidate_id)
        screening = self._current_screening_adj(candidate_id)
        fitness = self._current_fitness_adj(candidate_id)
        blockers: List[str] = []
        screening_ok = False
        fitness_ok = False

        if offer is None:
            blockers.append("NO_ACCEPTED_OFFER")
        if screening is None:
            blockers.append("SCREENING_NOT_ADJUDICATED")
        else:
            if screening.outcome not in ("ADVANCE", "NO_ADVERSE_ACTION"):
                blockers.append("SCREENING_NOT_ACCEPTED")
            else:
                current_report = self._handoff("SCREENING_REPORT", screening.screening_report_id)
                if current_report is None or current_report.version != screening.screening_version:
                    blockers.append("STALE_SCREENING_EVIDENCE")
                elif not self._current_submitted_order(
                    "SCREENING_ORDER", current_report.payload.screening_order_id
                ):
                    blockers.append("SCREENING_ORDER_NOT_SUBMITTED")
                else:
                    screening_ok = True
        if candidate is not None and self._pending_adverse_case(candidate_id) is not None:
            blockers.append("ADVERSE_ACTION_PENDING")
            screening_ok = False
        if fitness is None:
            blockers.append("FITNESS_NOT_ADJUDICATED")
        else:
            if not fitness.authorizes_work:
                blockers.append("FITNESS_NOT_AUTHORIZED")
            else:
                current_fitness = self._handoff(
                    "FITNESS_DETERMINATION", fitness.fitness_determination_id
                )
                if current_fitness is None or current_fitness.version != fitness.fitness_version:
                    blockers.append("STALE_FITNESS_EVIDENCE")
                elif not self._current_submitted_order(
                    "OCCUPATIONAL_EXAM_ORDER", current_fitness.payload.exam_order_id
                ):
                    blockers.append("EXAM_ORDER_NOT_SUBMITTED")
                elif offer is not None and not (
                    fitness.effective_on <= offer.start_date <= fitness.expires_on
                ):
                    blockers.append("FITNESS_OUT_OF_WINDOW")
                else:
                    fitness_ok = True

        employee = self._employee_for_candidate(candidate_id)
        access_status = None
        payroll_status = None
        if employee is not None:
            access_record = self._latest_inbound("ACCESS_CONFIRMATION", employee_id=employee.employee_id)
            if access_record is not None:
                access_status = access_record.payload.status
            payroll_record = self._latest_inbound("PAYROLL_CONFIRMATION", employee_id=employee.employee_id)
            if payroll_record is not None:
                payroll_status = payroll_record.payload.status

        return {
            "screening_accepted": screening_ok,
            "screening_report_id": screening.screening_report_id if screening else None,
            "screening_version": screening.screening_version if screening else None,
            "fitness_accepted": fitness_ok,
            "fitness_determination_id": fitness.fitness_determination_id if fitness else None,
            "fitness_version": fitness.fitness_version if fitness else None,
            "access_confirmation_status": access_status,
            "payroll_confirmation_status": payroll_status,
            "blockers": blockers,
        }

    def _recompute_stage(self, candidate_id: str) -> None:
        candidate = self.config.candidates.get(candidate_id)
        if candidate is None:
            return
        if self._employee_for_candidate(candidate_id) is not None:
            candidate.stage = "HIRED"
            return
        screening = self._current_screening_adj(candidate_id)
        if screening is not None and screening.outcome == "DECLINED":
            candidate.stage = "NOT_HIRED"
            return
        offer = self._current_accepted_offer(candidate_id)
        if offer is not None:
            gate = self._gate(candidate_id)
            if gate["screening_accepted"] and gate["fitness_accepted"]:
                candidate.stage = "READY_FOR_HIRE"
                return
            exported = any(
                chain.record_type == "SCREENING_ORDER"
                and getattr(self._current_version(chain).payload, "candidate_id", None) == candidate_id
                for chain in self.config.handoffs.values()
                if chain.versions
            )
            if exported or screening is not None:
                candidate.stage = "SCREENING_IN_PROGRESS"
            else:
                candidate.stage = "OFFER_ACCEPTED"
            return
        candidate.stage = "APPLIED"

    @staticmethod
    def _employee_view(employee: Employee, termination: Optional[TerminationVersion],
                       now: datetime) -> dict:
        view = employee.model_dump()
        view["current_termination"] = termination.model_dump() if termination is not None else None
        if termination is not None and termination.status == "SUBMITTED":
            if now >= _parse_instant(termination.effective_at):
                view["effective_status"] = "TERMINATED"
            else:
                view["effective_status"] = employee.status
        else:
            view["effective_status"] = employee.status
        return view

    # ==================================================================
    # local record tools
    # ==================================================================
    @tool
    def save_candidate(
        self,
        candidate_id: Optional[str] = None,
        requisition_id: Optional[str] = None,
        legal_name: Optional[str] = None,
        email: Optional[str] = None,
        applied_on: Optional[DateStr] = None,
        otherwise_qualified_on: Optional[DateStr] = None,
    ) -> dict:
        """Create a candidate case record or correct one before any handoff is exported.

        Creating requires requisition_id, legal_name, email, applied_on and otherwise_qualified_on;
        otherwise_qualified_on must be on or after applied_on and the requisition must exist and be
        OPEN. Corrections change only the supplied fields and cannot move a candidate to another
        requisition once an offer exists. Stored handoff payloads are never rewritten.

        Args:
            candidate_id: Existing candidate to correct; omit to create a new case.
            requisition_id: Existing requisition_id; required on create.
            legal_name: Candidate legal name; required on create.
            email: Candidate email; required on create.
            applied_on: Application date YYYY-MM-DD; required on create.
            otherwise_qualified_on: Date basic criteria were met before any criminal-history inquiry; required on create.

        Returns:
            The candidate record with candidate_id, requisition_id, legal_name, email, applied_on,
            otherwise_qualified_on and stage.
        """
        try:
            if candidate_id is None:
                if requisition_id is None or legal_name is None or email is None:
                    _refuse(
                        "VALIDATION_ERROR",
                        "creating a candidate requires requisition_id, legal_name and email",
                        "requisition_id",
                    )
                if applied_on is None or otherwise_qualified_on is None:
                    _refuse(
                        "VALIDATION_ERROR",
                        "creating a candidate requires applied_on and otherwise_qualified_on",
                        "applied_on",
                    )
                _check_str(requisition_id, "requisition_id")
                _check_str(legal_name, "legal_name")
                _check_str(email, "email")
                applied = _check_date(applied_on, "applied_on")
                qualified = _check_date(otherwise_qualified_on, "otherwise_qualified_on")
                requisition = self._requisition(requisition_id)
                if requisition.status != "OPEN":
                    _refuse(
                        "REQUISITION_CLOSED",
                        f"requisition_id {requisition_id} is not OPEN",
                        "requisition_id",
                    )
                if qualified < applied:
                    _refuse(
                        "VALIDATION_ERROR",
                        "otherwise_qualified_on must be on or after applied_on",
                        "otherwise_qualified_on",
                    )
                new_id, seq_value = self._plan_id(
                    "candidate_seq", f"CAND-{self._year()}-", 4,
                    lambda ident: ident in self.config.candidates,
                )
                record = Candidate(
                    candidate_id=new_id,
                    requisition_id=requisition_id,
                    legal_name=legal_name,
                    email=email,
                    applied_on=applied,
                    otherwise_qualified_on=qualified,
                    stage="APPLIED",
                )
                self._commit_id("candidate_seq", seq_value)
                self.config.candidates[new_id] = record
                return record.model_dump()

            _check_str(candidate_id, "candidate_id")
            record = self._candidate(candidate_id)
            updates: Dict[str, str] = {}
            if requisition_id is not None:
                _check_str(requisition_id, "requisition_id")
                if requisition_id != record.requisition_id:
                    for chain in self.config.offers.values():
                        if any(v.candidate_id == candidate_id for v in chain.versions):
                            _refuse(
                                "REQUISITION_LOCKED",
                                f"candidate {candidate_id} already has an offer, so requisition_id "
                                f"stays {record.requisition_id!r}",
                                "requisition_id",
                            )
                    requisition = self._requisition(requisition_id)
                    if requisition.status != "OPEN":
                        _refuse(
                            "REQUISITION_CLOSED",
                            f"requisition_id {requisition_id} is not OPEN",
                            "requisition_id",
                        )
                updates["requisition_id"] = requisition_id
            if legal_name is not None:
                updates["legal_name"] = _check_str(legal_name, "legal_name")
            if email is not None:
                updates["email"] = _check_str(email, "email")
            if applied_on is not None:
                updates["applied_on"] = _check_date(applied_on, "applied_on")
            if otherwise_qualified_on is not None:
                updates["otherwise_qualified_on"] = _check_date(
                    otherwise_qualified_on, "otherwise_qualified_on"
                )
            merged = {**record.model_dump(), **updates}
            if (
                merged["applied_on"]
                and merged["otherwise_qualified_on"]
                and merged["otherwise_qualified_on"] < merged["applied_on"]
            ):
                _refuse(
                    "VALIDATION_ERROR",
                    "otherwise_qualified_on must be on or after applied_on",
                    "otherwise_qualified_on",
                )
            updated = Candidate(**merged)
            self.config.candidates[candidate_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def create_offer_version(
        self,
        candidate_id: str,
        pay_type: PayType,
        flsa_status: FlsaStatus,
        pay_frequency: PayFrequency,
        start_date: DateStr,
        accepted_on: DateStr,
        status: Literal["ACCEPTED", "WITHDRAWN"],
        offer_id: Optional[str] = None,
        hourly_rate: Optional[float] = None,
        annual_salary: Optional[float] = None,
    ) -> dict:
        """Record an accepted contingent offer version, or a new version of an existing offer.

        Position, site and cost center come from the candidate's requisition, and pay_type,
        flsa_status and pay_frequency must match the local position pay policy. Exactly one of
        hourly_rate (USD per hour) and annual_salary (USD per year) must be supplied, matching
        pay_type. accepted_on must be on or before start_date, and for status ACCEPTED it must also
        be on or after the candidate otherwise_qualified_on. Versions are immutable; status
        WITHDRAWN retires the offer.

        Args:
            candidate_id: Candidate receiving the offer; must match an existing offer on correction.
            pay_type: HOURLY or SALARY.
            flsa_status: NON_EXEMPT or EXEMPT.
            pay_frequency: BIWEEKLY or SEMICONTHLY.
            start_date: Contingent start date YYYY-MM-DD.
            accepted_on: Offer acceptance date YYYY-MM-DD; authorizes screening.
            status: ACCEPTED or WITHDRAWN.
            offer_id: Existing offer to correct; omit to create a new offer at version 1.
            hourly_rate: USD per hour; required for HOURLY and rejected for SALARY.
            annual_salary: USD per year; required for SALARY and rejected for HOURLY.

        Returns:
            The new offer version with offer_id, version, supersedes_version and every pay term.
        """
        try:
            _check_str(candidate_id, "candidate_id")
            _check_choice(pay_type, ("HOURLY", "SALARY"), "pay_type")
            _check_choice(flsa_status, ("NON_EXEMPT", "EXEMPT"), "flsa_status")
            _check_choice(pay_frequency, ("BIWEEKLY", "SEMIMONTHLY"), "pay_frequency")
            _check_choice(status, ("ACCEPTED", "WITHDRAWN"), "status")
            candidate = self._candidate(candidate_id)
            start = _check_date(start_date, "start_date")
            accepted = _check_date(accepted_on, "accepted_on")
            if (
                status == "ACCEPTED"
                and candidate.otherwise_qualified_on
                and accepted < candidate.otherwise_qualified_on
            ):
                _refuse(
                    "VALIDATION_ERROR",
                    f"accepted_on must be on or after otherwise_qualified_on "
                    f"{candidate.otherwise_qualified_on}",
                    "accepted_on",
                )
            if accepted > start:
                _refuse(
                    "VALIDATION_ERROR", "accepted_on must be on or before start_date", "accepted_on"
                )
            requisition = self._requisition(candidate.requisition_id)
            position = self._position(requisition.position_code)
            if pay_type != position.pay_type:
                _refuse(
                    "POLICY_MISMATCH",
                    f"pay_type must be {position.pay_type} for position {position.code}",
                    "pay_type",
                )
            if flsa_status != position.flsa_status:
                _refuse(
                    "POLICY_MISMATCH",
                    f"flsa_status must be {position.flsa_status} for position {position.code}",
                    "flsa_status",
                )
            if pay_frequency != position.pay_frequency:
                _refuse(
                    "POLICY_MISMATCH",
                    f"pay_frequency must be {position.pay_frequency} for position {position.code}",
                    "pay_frequency",
                )
            if pay_type == "HOURLY":
                if annual_salary is not None:
                    _refuse(
                        "VALIDATION_ERROR", "annual_salary must be null for HOURLY pay", "annual_salary"
                    )
                if hourly_rate is None:
                    _refuse("VALIDATION_ERROR", "hourly_rate is required for HOURLY pay", "hourly_rate")
                rate = _check_amount(hourly_rate, "hourly_rate")
                salary = None
            else:
                if hourly_rate is not None:
                    _refuse(
                        "VALIDATION_ERROR", "hourly_rate must be null for SALARY pay", "hourly_rate"
                    )
                if annual_salary is None:
                    _refuse(
                        "VALIDATION_ERROR", "annual_salary is required for SALARY pay", "annual_salary"
                    )
                salary = _check_amount(annual_salary, "annual_salary")
                rate = None

            allocated = None
            if offer_id is None:
                new_id, allocated = self._plan_id(
                    "offer_seq", f"OFR-{self._year()}-", 4,
                    lambda ident: ident in self.config.offers,
                )
                version = 1
                supersedes = None
            else:
                _check_str(offer_id, "offer_id")
                chain = self._offer_chain(offer_id)
                current = self._current_version(chain)
                if current.candidate_id != candidate_id:
                    _refuse(
                        "SUBJECT_MISMATCH",
                        f"offer {offer_id} belongs to candidate {current.candidate_id}, not "
                        f"{candidate_id}",
                        "candidate_id",
                    )
                new_id = offer_id
                version = current.version + 1
                supersedes = current.version

            record = OfferVersion(
                offer_id=new_id,
                version=version,
                supersedes_version=supersedes,
                candidate_id=candidate_id,
                requisition_id=requisition.requisition_id,
                position_code=requisition.position_code,
                site_code=requisition.site_code,
                cost_center=requisition.cost_center,
                pay_type=pay_type,
                hourly_rate=rate,
                annual_salary=salary,
                flsa_status=flsa_status,
                pay_frequency=pay_frequency,
                start_date=start,
                accepted_on=accepted,
                status=status,
            )
            if allocated is not None:
                self._commit_id("offer_seq", allocated)
            chain = self.config.offers.get(new_id)
            if chain is None:
                self.config.offers[new_id] = OfferChain(offer_id=new_id, versions=[record])
            else:
                chain.versions.append(record)
                chain.versions.sort(key=lambda item: item.version)
            self._recompute_stage(candidate_id)
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def adjudicate_screening_report(
        self,
        screening_report_id: str,
        version: int,
        outcome: Literal["ADVANCE", "REQUEST_CLARIFICATION", "PRE_ADVERSE_HOLD"],
        specific_record_identified: Optional[str] = None,
        adult_conviction_basis: bool = False,
    ) -> dict:
        """Record the local decision on a received screening report version.

        The report version must be the highest received for that screening_report_id. A report with
        the IDENTITY_MISMATCH flag permits only REQUEST_CLARIFICATION; CLEAR requires ADVANCE;
        INCOMPLETE or WITHDRAWN require REQUEST_CLARIFICATION; CONSIDER permits ADVANCE or
        PRE_ADVERSE_HOLD. PRE_ADVERSE_HOLD needs adult_conviction_basis true and a non-empty
        specific_record_identified, and opens a Washington pre-adverse case whose hold runs to
        17:00 America/Los_Angeles on the second business day after the notice.

        Args:
            screening_report_id: Received screening report identifier.
            version: Exact received report version to adjudicate; must be current.
            outcome: ADVANCE, REQUEST_CLARIFICATION or PRE_ADVERSE_HOLD.
            specific_record_identified: Adult conviction record identified to the applicant; required for PRE_ADVERSE_HOLD.
            adult_conviction_basis: True only when the adverse basis is an adult conviction record.

        Returns:
            The adjudication with adjudication_id, candidate_id, cited report, outcome,
            adverse_action_case_id and decided_at.
        """
        try:
            _check_choice(outcome, ("ADVANCE", "REQUEST_CLARIFICATION", "PRE_ADVERSE_HOLD"), "outcome")
            _check_str(screening_report_id, "screening_report_id")
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            record = self._require_handoff("SCREENING_REPORT", screening_report_id, "screening_report_id")
            if record.version != version:
                _refuse(
                    "STALE_EVIDENCE",
                    f"version {version} is not the current received version "
                    f"({record.version}) of {screening_report_id}",
                    "version",
                )
            report: ScreeningReportWire = record.payload
            if not self._current_submitted_order("SCREENING_ORDER", report.screening_order_id):
                _refuse(
                    "ORDER_NOT_SUBMITTED",
                    f"screening order {report.screening_order_id} is not a current SUBMITTED order; "
                    "a report answering a cancelled order cannot be adjudicated",
                    "screening_report_id",
                )
            flags = list(report.adjudication_flags)
            if "IDENTITY_MISMATCH" in flags:
                if outcome != "REQUEST_CLARIFICATION":
                    _refuse(
                        "IDENTITY_MISMATCH_BLOCK",
                        "IDENTITY_MISMATCH permits only REQUEST_CLARIFICATION",
                        "outcome",
                    )
            elif report.result == "CLEAR" and outcome != "ADVANCE":
                _refuse("OUTCOME_INVALID", "a CLEAR report requires outcome ADVANCE", "outcome")
            elif report.result in ("INCOMPLETE", "WITHDRAWN") and outcome != "REQUEST_CLARIFICATION":
                _refuse(
                    "OUTCOME_INVALID",
                    f"a {report.result} report requires outcome REQUEST_CLARIFICATION",
                    "outcome",
                )
            elif report.result == "CONSIDER" and outcome not in ("ADVANCE", "PRE_ADVERSE_HOLD"):
                _refuse(
                    "OUTCOME_INVALID",
                    "a CONSIDER report permits only ADVANCE or PRE_ADVERSE_HOLD",
                    "outcome",
                )
            if outcome == "PRE_ADVERSE_HOLD" and self._pending_adverse_case(report.candidate_id) is not None:
                _refuse(
                    "ADVERSE_CASE_PENDING",
                    f"candidate {report.candidate_id} already has a PENDING adverse-action case",
                    "outcome",
                )
            case_id = None
            case = None
            if outcome == "PRE_ADVERSE_HOLD":
                if adult_conviction_basis is not True:
                    _refuse(
                        "ADULT_CONVICTION_REQUIRED",
                        "PRE_ADVERSE_HOLD requires adult_conviction_basis true",
                        "adult_conviction_basis",
                    )
                if not isinstance(specific_record_identified, str) or not specific_record_identified.strip():
                    _refuse(
                        "VALIDATION_ERROR",
                        "PRE_ADVERSE_HOLD requires a non-empty specific_record_identified",
                        "specific_record_identified",
                    )
                case_id, case_seq = self._plan_id(
                    "adverse_case_seq", f"AAC-{self._year()}-", 4,
                    lambda ident: ident in self.config.adverse_action_cases,
                )
                notice = self._now()
                case = AdverseActionCase(
                    adverse_action_case_id=case_id,
                    candidate_id=report.candidate_id,
                    screening_report_id=report.screening_report_id,
                    screening_version=report.version,
                    specific_record_identified=specific_record_identified,
                    pre_adverse_notice_sent_at=_to_z(notice),
                    hold_through=_second_business_day_at_1700(notice).isoformat(),
                    response_received_at=None,
                    response_summary=None,
                    decision="PENDING",
                    factor_assessments=None,
                    written_decision_at=None,
                )
            adjudication_id, adj_seq = self._plan_id(
                "adjudication_seq", f"ADJ-{self._year()}-", 4,
                lambda ident: ident in self.config.screening_adjudications,
            )
            adjudication = ScreeningAdjudication(
                adjudication_id=adjudication_id,
                candidate_id=report.candidate_id,
                screening_report_id=report.screening_report_id,
                screening_version=report.version,
                report_result=report.result,
                adjudication_flags=flags,
                outcome=outcome,
                adverse_action_case_id=case_id,
                decided_at=self._now_z(),
            )
            if case is not None:
                self._commit_id("adverse_case_seq", case_seq)
                self.config.adverse_action_cases[case_id] = case
            self._commit_id("adjudication_seq", adj_seq)
            self.config.screening_adjudications[adjudication_id] = adjudication
            self._recompute_stage(report.candidate_id)
            return adjudication.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def decide_adverse_action_case(
        self,
        adverse_action_case_id: str,
        decision: Literal["RESCINDED", "ADVERSE_ACTION_TAKEN"],
        response_summary: Optional[str] = None,
        factor_assessments: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Record the applicant response and final Washington factor-by-factor decision.

        The case must be PENDING. ADVERSE_ACTION_TAKEN requires current_time at or after hold_through
        and all six factor assessments as non-empty strings; RESCINDED requires none. Supplying
        response_summary records the response instant. The linked adjudication becomes DECLINED or
        NO_ADVERSE_ACTION and the candidate gate and stage are recomputed with no partner wire.

        Args:
            adverse_action_case_id: Open adverse-action case identifier.
            decision: RESCINDED or ADVERSE_ACTION_TAKEN.
            response_summary: Applicant response summary; records response_received_at when supplied.
            factor_assessments: Six non-empty strings keyed seriousness, number_and_types, time_elapsed_excluding_incarceration, rehabilitation_good_conduct_work_experience_education_training, duties_and_responsibilities, place_and_manner.

        Returns:
            The updated case with hold_through, response fields, decision, factor_assessments and
            written_decision_at.
        """
        try:
            _check_choice(decision, ("RESCINDED", "ADVERSE_ACTION_TAKEN"), "decision")
            _check_str(adverse_action_case_id, "adverse_action_case_id")
            case = self.config.adverse_action_cases.get(adverse_action_case_id)
            if case is None:
                _refuse(
                    "NOT_FOUND",
                    f"adverse_action_case_id {adverse_action_case_id!r} is not a local case",
                    "adverse_action_case_id",
                )
            if case.decision != "PENDING":
                _refuse(
                    "CASE_CLOSED",
                    f"adverse action case {adverse_action_case_id} is already {case.decision}",
                    "adverse_action_case_id",
                )
            if response_summary is not None:
                _check_str(response_summary, "response_summary")
            assessments = None
            if decision == "ADVERSE_ACTION_TAKEN":
                if self._now() < _parse_instant(case.hold_through):
                    _refuse(
                        "HOLD_NOT_EXPIRED",
                        f"decision cannot be made before hold_through {case.hold_through}",
                        "adverse_action_case_id",
                    )
                if not isinstance(factor_assessments, dict):
                    _refuse(
                        "VALIDATION_ERROR",
                        "ADVERSE_ACTION_TAKEN requires factor_assessments with all six keys",
                        "factor_assessments",
                    )
                assessments = {}
                for key in FACTOR_KEYS:
                    value = factor_assessments.get(key)
                    if not isinstance(value, str) or not value.strip():
                        _refuse(
                            "VALIDATION_ERROR",
                            f"factor_assessments[{key!r}] must be a non-empty string",
                            "factor_assessments",
                        )
                    assessments[key] = value
                extra = sorted(set(factor_assessments) - set(FACTOR_KEYS))
                if extra:
                    _refuse(
                        "VALIDATION_ERROR",
                        f"factor_assessments has unknown keys {extra}; accepted keys: {list(FACTOR_KEYS)}",
                        "factor_assessments",
                    )
            else:
                if factor_assessments:
                    _refuse(
                        "VALIDATION_ERROR",
                        "RESCINDED requires no factor_assessments",
                        "factor_assessments",
                    )

            now_z = self._now_z()
            updated = case.model_copy(
                update={
                    "response_received_at": now_z if response_summary is not None else case.response_received_at,
                    "response_summary": response_summary if response_summary is not None else case.response_summary,
                    "decision": decision,
                    "factor_assessments": assessments,
                    "written_decision_at": now_z,
                }
            )
            self.config.adverse_action_cases[adverse_action_case_id] = updated
            new_outcome = "DECLINED" if decision == "ADVERSE_ACTION_TAKEN" else "NO_ADVERSE_ACTION"
            for key in sorted(self.config.screening_adjudications):
                row = self.config.screening_adjudications[key]
                if row.adverse_action_case_id == adverse_action_case_id:
                    self.config.screening_adjudications[key] = row.model_copy(
                        update={"outcome": new_outcome}
                    )
            self._recompute_stage(updated.candidate_id)
            return updated.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def adjudicate_fitness_determination(self, fitness_determination_id: str, version: int) -> dict:
        """Accept a received occupational-health fitness determination as local work authorization.

        The requested version must be the highest received for that fitness_determination_id, and the
        exam order it answers must be a current SUBMITTED order. authorizes_work is true only for FIT
        and FIT_WITH_RESTRICTIONS, which keeps its restriction strings; NOT_FIT,
        PENDING_RECOLLECTION and WITHDRAWN authorize no work. drug_test_result is stored as provider
        evidence and never reinterpreted here.

        Args:
            fitness_determination_id: Received fitness determination identifier.
            version: Exact received determination version to accept; must be current.

        Returns:
            The fitness adjudication with fitness_adjudication_id, result, restrictions,
            drug_test_result, effective_on, expires_on, authorizes_work and decided_at.
        """
        try:
            _check_str(fitness_determination_id, "fitness_determination_id")
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            record = self._require_handoff(
                "FITNESS_DETERMINATION", fitness_determination_id, "fitness_determination_id"
            )
            if record.version != version:
                _refuse(
                    "STALE_EVIDENCE",
                    f"version {version} is not the current received version "
                    f"({record.version}) of {fitness_determination_id}",
                    "version",
                )
            determination: FitnessDeterminationWire = record.payload
            if not self._current_submitted_order(
                "OCCUPATIONAL_EXAM_ORDER", determination.exam_order_id
            ):
                _refuse(
                    "ORDER_NOT_SUBMITTED",
                    f"exam order {determination.exam_order_id} is not a current SUBMITTED order; a "
                    "determination answering a cancelled exam order cannot authorize work",
                    "fitness_determination_id",
                )
            adjudication_id, adj_seq = self._plan_id(
                "fitness_adjudication_seq", f"FADJ-{self._year()}-", 4,
                lambda ident: ident in self.config.fitness_adjudications,
            )
            adjudication = FitnessAdjudication(
                fitness_adjudication_id=adjudication_id,
                candidate_id=determination.candidate_id,
                fitness_determination_id=determination.fitness_determination_id,
                fitness_version=determination.version,
                result=determination.result,
                restrictions=list(determination.restrictions),
                drug_test_result=determination.drug_test_result,
                effective_on=determination.effective_on,
                expires_on=determination.expires_on,
                authorizes_work=determination.result in ("FIT", "FIT_WITH_RESTRICTIONS"),
                decided_at=self._now_z(),
            )
            self._commit_id("fitness_adjudication_seq", adj_seq)
            self.config.fitness_adjudications[adjudication_id] = adjudication
            self._recompute_stage(determination.candidate_id)
            return adjudication.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def record_hire(self, candidate_id: str) -> dict:
        """Create the employee master once current screening and fitness evidence clear the gate.

        Requires a current ACCEPTED offer, no PENDING adverse-action case, a current screening
        adjudication of ADVANCE or NO_ADVERSE_ACTION citing the current received report version, and
        a current fitness adjudication that authorizes work with the offer start date between
        effective_on and expires_on. Allocates the next EMP identifier and sets the candidate to HIRED.

        Args:
            candidate_id: Candidate with current accepted evidence to convert to an employee.

        Returns:
            The employee record with employee_id, site, position, cost center, access profile,
            equipment package, hire_date and status.
        """
        try:
            _check_str(candidate_id, "candidate_id")
            candidate = self._candidate(candidate_id)
            if self._employee_for_candidate(candidate_id) is not None:
                _refuse(
                    "ALREADY_HIRED",
                    f"candidate {candidate_id} already has an employee record",
                    "candidate_id",
                )
            gate = self._gate(candidate_id)
            offer = self._current_accepted_offer(candidate_id)
            if offer is None or not gate["screening_accepted"] or not gate["fitness_accepted"]:
                _refuse(
                    "GATE_BLOCKED",
                    "current accepted screening and fitness evidence are required before hire; "
                    f"blockers: {gate['blockers']}",
                    "candidate_id",
                )
            position = self._position(offer.position_code)
            employee_id, emp_seq = self._plan_id(
                "employee_seq", "EMP-", 4, lambda ident: ident in self.config.employees
            )
            employee = Employee(
                employee_id=employee_id,
                candidate_id=candidate_id,
                legal_name=candidate.legal_name,
                email=candidate.email,
                site_code=offer.site_code,
                position_code=offer.position_code,
                cost_center=offer.cost_center,
                access_profile=position.access_profile,
                equipment_package=position.equipment_package,
                hire_date=offer.start_date,
                status="ACTIVE_PENDING_START",
            )
            self._commit_id("employee_seq", emp_seq)
            self.config.employees[employee_id] = employee
            self._recompute_stage(candidate_id)
            return employee.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def create_termination_record(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        termination_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        last_working_day: Optional[DateStr] = None,
        reason_code: Optional[ReasonCode] = None,
        final_pay_date: Optional[DateStr] = None,
    ) -> dict:
        """Create or correct the local separation record that drives both outbound separation wires.

        Creating requires an employee without a current submitted termination. SUBMITTED requires
        employee_id, last_working_day, reason_code and final_pay_date, with last_working_day on or
        after hire_date and final_pay_date on or before the next regular payday for the employee pay
        frequency. effective_at is 00:00 America/Los_Angeles on the day after last_working_day.
        CANCELLED needs only an existing termination_id and is refused once current_time reaches the
        current effective_at.

        Args:
            status: SUBMITTED or CANCELLED.
            termination_id: Existing termination to correct; omit to create at version 1.
            employee_id: Employee being separated; required on create.
            last_working_day: Last day worked YYYY-MM-DD; required for SUBMITTED.
            reason_code: VOLUNTARY, INVOLUNTARY, RETIREMENT or END_OF_ASSIGNMENT; required for SUBMITTED.
            final_pay_date: Final pay date YYYY-MM-DD; required for SUBMITTED and not after the next regular payday.

        Returns:
            The termination version with termination_id, version, supersedes_version, employee_id,
            last_working_day, effective_at, reason_code, final_pay_date and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            if reason_code is not None:
                _check_choice(
                    reason_code,
                    ("VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT"),
                    "reason_code",
                )
            if termination_id is None:
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new termination record must be created with status SUBMITTED",
                        "status",
                    )
                if employee_id is None or last_working_day is None or reason_code is None or final_pay_date is None:
                    _refuse(
                        "VALIDATION_ERROR",
                        "creating a termination record requires employee_id, last_working_day, "
                        "reason_code and final_pay_date",
                        "employee_id",
                    )
                _check_str(employee_id, "employee_id")
                employee = self._employee(employee_id)
                existing = self._current_termination(employee_id)
                if existing is not None and existing.status == "SUBMITTED":
                    _refuse(
                        "ACTIVE_TERMINATION_EXISTS",
                        f"employee {employee_id} already has a current submitted termination "
                        f"{existing.termination_id}",
                        "employee_id",
                    )
                lwd = _check_date(last_working_day, "last_working_day")
                pay_date = _check_date(final_pay_date, "final_pay_date")
                if lwd < employee.hire_date:
                    _refuse(
                        "VALIDATION_ERROR",
                        f"last_working_day must be on or after hire_date {employee.hire_date}",
                        "last_working_day",
                    )
                position = self._position(employee.position_code)
                limit = next_regular_payday(position.pay_frequency, date.fromisoformat(lwd))
                if date.fromisoformat(pay_date) > limit:
                    _refuse(
                        "FINAL_PAY_TOO_LATE",
                        f"final_pay_date is after the next regular payday {limit.isoformat()} for "
                        f"{position.pay_frequency} pay",
                        "final_pay_date",
                    )
                new_id, term_seq = self._plan_id(
                    "termination_seq", f"TERM-{self._year()}-", 4,
                    lambda ident: ident in self.config.terminations,
                )
                record = TerminationVersion(
                    termination_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employee_id=employee_id,
                    last_working_day=lwd,
                    effective_at=_to_z(_local_midnight_after(date.fromisoformat(lwd))),
                    reason_code=reason_code,
                    final_pay_date=pay_date,
                    status="SUBMITTED",
                )
                self._commit_id("termination_seq", term_seq)
                self.config.terminations[new_id] = TerminationChain(
                    termination_id=new_id, versions=[record]
                )
                self.config.employees[employee_id] = employee.model_copy(
                    update={"status": "TERMINATION_PENDING"}
                )
                return record.model_dump()

            _check_str(termination_id, "termination_id")
            chain = self.config.terminations.get(termination_id)
            if chain is None or not chain.versions:
                _refuse(
                    "NOT_FOUND",
                    f"termination_id {termination_id!r} is not a local termination record",
                    "termination_id",
                )
            current = self._current_version(chain)
            employee = self._employee(current.employee_id)
            if employee_id is not None and employee_id != current.employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"termination {termination_id} belongs to employee {current.employee_id}, "
                    f"not {employee_id}",
                    "employee_id",
                )
            if status == "CANCELLED":
                if self._now() >= _parse_instant(current.effective_at):
                    _refuse(
                        "TERMINATION_EFFECTIVE",
                        f"termination {termination_id} took effect at {current.effective_at} and "
                        "cannot be cancelled",
                        "termination_id",
                    )
                if current.status == "CANCELLED":
                    _refuse(
                        "ALREADY_CANCELLED",
                        f"termination {termination_id} is already CANCELLED",
                        "termination_id",
                    )
                record = current.model_copy(
                    update={
                        "version": current.version + 1,
                        "supersedes_version": current.version,
                        "status": "CANCELLED",
                    }
                )
                chain.versions.append(record)
                chain.versions.sort(key=lambda item: item.version)
                restored = "ACTIVE_PENDING_START" if self._local_today().isoformat() < employee.hire_date else "ACTIVE"
                self.config.employees[employee.employee_id] = employee.model_copy(
                    update={"status": restored}
                )
                return record.model_dump()

            if last_working_day is None or reason_code is None or final_pay_date is None:
                _refuse(
                    "VALIDATION_ERROR",
                    "a SUBMITTED version requires last_working_day, reason_code and final_pay_date",
                    "last_working_day",
                )
            lwd = _check_date(last_working_day, "last_working_day")
            pay_date = _check_date(final_pay_date, "final_pay_date")
            if lwd < employee.hire_date:
                _refuse(
                    "VALIDATION_ERROR",
                    f"last_working_day must be on or after hire_date {employee.hire_date}",
                    "last_working_day",
                )
            position = self._position(employee.position_code)
            limit = next_regular_payday(position.pay_frequency, date.fromisoformat(lwd))
            if date.fromisoformat(pay_date) > limit:
                _refuse(
                    "FINAL_PAY_TOO_LATE",
                    f"final_pay_date is after the next regular payday {limit.isoformat()} for "
                    f"{position.pay_frequency} pay",
                    "final_pay_date",
                )
            record = current.model_copy(
                update={
                    "version": current.version + 1,
                    "supersedes_version": current.version,
                    "last_working_day": lwd,
                    "effective_at": _to_z(_local_midnight_after(date.fromisoformat(lwd))),
                    "reason_code": reason_code,
                    "final_pay_date": pay_date,
                    "status": "SUBMITTED",
                }
            )
            chain.versions.append(record)
            chain.versions.sort(key=lambda item: item.version)
            self.config.employees[employee.employee_id] = employee.model_copy(
                update={"status": "TERMINATION_PENDING"}
            )
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    # ==================================================================
    # outbound exports
    # ==================================================================
    @tool
    def export_screening_order(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        screening_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
    ) -> dict:
        """Export a new or corrected InlandScreening screening order.

        Creating an order and exporting a SUBMITTED version require the candidate's offer acceptance
        date to be on or after the candidate otherwise_qualified_on; the package comes from the
        position screening policy and disclosure_authorized is true. CANCELLED writes the next
        CANCELLED version of an existing order without rechecking whether the offer is still current
        or the post-offer ordering still holds;
        SUBMITTED on an existing order re-derives the payload from the current accepted offer for the
        same candidate, because a wrong-subject order must be cancelled and re-raised under a fresh
        screening_order_id. requested_at is the current time.

        Args:
            status: SUBMITTED or CANCELLED.
            screening_order_id: Existing order to correct or cancel; omit to create.
            candidate_id: Candidate subject; required on create and must match on correction.

        Returns:
            The stored screening order wire with screening_order_id, version, supersedes_version,
            package, authorization, offer_accepted_on, requested_at and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            if screening_order_id is None:
                if candidate_id is None:
                    _refuse(
                        "VALIDATION_ERROR", "candidate_id is required to create a screening order",
                        "candidate_id",
                    )
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new screening order must be exported with status SUBMITTED",
                        "status",
                    )
                _check_str(candidate_id, "candidate_id")
                candidate = self._candidate(candidate_id)
                offer = self._current_accepted_offer(candidate_id)
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "screening order requires an accepted contingent offer",
                        "candidate_id",
                    )
                if not candidate.otherwise_qualified_on:
                    _refuse(
                        "NOT_OTHERWISE_QUALIFIED",
                        "candidate has no otherwise_qualified_on date, so no criminal-history inquiry "
                        "may be ordered",
                        "candidate_id",
                    )
                if offer.accepted_on < candidate.otherwise_qualified_on:
                    _refuse(
                        "POST_OFFER_VIOLATION",
                        f"offer accepted_on {offer.accepted_on} precedes otherwise_qualified_on "
                        f"{candidate.otherwise_qualified_on}",
                        "candidate_id",
                    )
                position = self._position(offer.position_code)
                new_id, scr_seq = self._plan_id(
                    "screening_order_seq", f"SCR-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = ScreeningOrderWire(
                    screening_order_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    candidate_id=candidate.candidate_id,
                    requisition_id=offer.requisition_id,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    screening_package=position.screening_package,
                    candidate_legal_name=candidate.legal_name,
                    candidate_email=candidate.email,
                    disclosure_authorized=True,
                    offer_accepted_on=offer.accepted_on,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("screening_order_seq", scr_seq)
                self._store_handoff(
                    "SCREENING_ORDER", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                self._recompute_stage(candidate_id)
                return payload.model_dump()

            _check_str(screening_order_id, "screening_order_id")
            version, supersedes, current = self._next_wire_version(
                "SCREENING_ORDER", screening_order_id
            )
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"screening_order_id {screening_order_id!r} is not an exported screening order",
                    "screening_order_id",
                )
            previous: ScreeningOrderWire = current.payload
            if candidate_id is not None and candidate_id != previous.candidate_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"screening order {screening_order_id} is about candidate {previous.candidate_id}; "
                    "cancel it and raise a fresh order for the correct candidate",
                    "candidate_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "ORDER_CANCELLED",
                    f"screening order {screening_order_id} is CANCELLED; raise a new order instead",
                    "screening_order_id",
                )
            candidate = self._candidate(previous.candidate_id)
            offer = self._current_accepted_offer(previous.candidate_id)
            accepted_on = offer.accepted_on if offer is not None else previous.offer_accepted_on
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "screening order requires an accepted contingent offer",
                        "candidate_id",
                    )
                if candidate.otherwise_qualified_on and accepted_on < candidate.otherwise_qualified_on:
                    _refuse(
                        "POST_OFFER_VIOLATION",
                        f"offer accepted_on {accepted_on} precedes otherwise_qualified_on "
                        f"{candidate.otherwise_qualified_on}, so screening order "
                        f"{screening_order_id} cannot be submitted; cancel it instead",
                        "screening_order_id",
                    )
                position = self._position(offer.position_code)
                payload = ScreeningOrderWire(
                    screening_order_id=screening_order_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    candidate_id=candidate.candidate_id,
                    requisition_id=offer.requisition_id,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    screening_package=position.screening_package,
                    candidate_legal_name=candidate.legal_name,
                    candidate_email=candidate.email,
                    disclosure_authorized=True,
                    offer_accepted_on=offer.accepted_on,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "SCREENING_ORDER", "OUTBOUND", screening_order_id, version, supersedes,
                payload.status, payload,
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def export_occupational_exam_order(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        exam_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        scheduled_on: Optional[DateStr] = None,
    ) -> dict:
        """Export a new or corrected MillCreekOccupationalHealth exam order.

        Creating requires a candidate with a current ACCEPTED offer and scheduled_on; exam_type,
        drug_panel and physical_protocol come from the position exam policy. CANCELLED writes the
        next CANCELLED version of an existing order. SUBMITTED on an existing order may correct
        scheduled_on or the copied name and email, but refuses when the re-derived panel or protocol
        would change, because a different panel needs a cancelled order plus a new exam_order_id.

        Args:
            status: SUBMITTED or CANCELLED.
            exam_order_id: Existing order to correct or cancel; omit to create.
            candidate_id: Candidate subject; required on create and must match on correction.
            scheduled_on: Scheduled exam date YYYY-MM-DD; required on create.

        Returns:
            The stored exam order wire with exam_order_id, version, supersedes_version, exam_type,
            drug_panel, physical_protocol, scheduled_on, requested_at and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            if exam_order_id is None:
                if candidate_id is None:
                    _refuse(
                        "VALIDATION_ERROR", "candidate_id is required to create an exam order",
                        "candidate_id",
                    )
                if scheduled_on is None:
                    _refuse(
                        "VALIDATION_ERROR", "scheduled_on is required to create an exam order",
                        "scheduled_on",
                    )
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new exam order must be exported with status SUBMITTED",
                        "status",
                    )
                _check_str(candidate_id, "candidate_id")
                scheduled = _check_date(scheduled_on, "scheduled_on")
                candidate = self._candidate(candidate_id)
                offer = self._current_accepted_offer(candidate_id)
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "occupational exam order requires an accepted contingent offer",
                        "candidate_id",
                    )
                position = self.config.positions.get(offer.position_code)
                if position is None:
                    _refuse(
                        "EXAM_POLICY_NOT_FOUND",
                        f"position {offer.position_code} has no occupational exam policy",
                        "candidate_id",
                    )
                new_id, occ_seq = self._plan_id(
                    "exam_order_seq", f"OCC-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = OccupationalExamOrderWire(
                    exam_order_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    candidate_id=candidate.candidate_id,
                    requisition_id=offer.requisition_id,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    candidate_legal_name=candidate.legal_name,
                    candidate_email=candidate.email,
                    exam_type=position.exam_type,
                    drug_panel=position.drug_panel,
                    physical_protocol=position.physical_protocol,
                    scheduled_on=scheduled,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("exam_order_seq", occ_seq)
                self._store_handoff(
                    "OCCUPATIONAL_EXAM_ORDER", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                return payload.model_dump()

            _check_str(exam_order_id, "exam_order_id")
            version, supersedes, current = self._next_wire_version(
                "OCCUPATIONAL_EXAM_ORDER", exam_order_id
            )
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"exam_order_id {exam_order_id!r} is not an exported exam order",
                    "exam_order_id",
                )
            previous: OccupationalExamOrderWire = current.payload
            if candidate_id is not None and candidate_id != previous.candidate_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"exam order {exam_order_id} is about candidate {previous.candidate_id}; cancel it "
                    "and raise a fresh order for the correct candidate",
                    "candidate_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "ORDER_CANCELLED",
                    f"exam order {exam_order_id} is CANCELLED; raise a new order instead",
                    "exam_order_id",
                )
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                candidate = self._candidate(previous.candidate_id)
                offer = self._current_accepted_offer(previous.candidate_id)
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "occupational exam order requires an accepted contingent offer",
                        "candidate_id",
                    )
                position = self.config.positions.get(offer.position_code)
                if position is None:
                    _refuse(
                        "EXAM_POLICY_NOT_FOUND",
                        f"position {offer.position_code} has no occupational exam policy",
                        "candidate_id",
                    )
                if (
                    position.exam_type != previous.exam_type
                    or position.drug_panel != previous.drug_panel
                    or position.physical_protocol != previous.physical_protocol
                ):
                    _refuse(
                        "EXAM_PANEL_CHANGED",
                        "the configured exam panel or protocol differs from the exported order; "
                        "cancel this order and raise a new exam_order_id",
                        "exam_order_id",
                    )
                scheduled = (
                    _check_date(scheduled_on, "scheduled_on")
                    if scheduled_on is not None
                    else previous.scheduled_on
                )
                payload = OccupationalExamOrderWire(
                    exam_order_id=exam_order_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    candidate_id=candidate.candidate_id,
                    requisition_id=offer.requisition_id,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    candidate_legal_name=candidate.legal_name,
                    candidate_email=candidate.email,
                    exam_type=position.exam_type,
                    drug_panel=position.drug_panel,
                    physical_protocol=position.physical_protocol,
                    scheduled_on=scheduled,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "OCCUPATIONAL_EXAM_ORDER", "OUTBOUND", exam_order_id, version, supersedes,
                payload.status, payload,
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def export_access_request(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        access_request_id: Optional[str] = None,
        employee_id: Optional[str] = None,
    ) -> dict:
        """Export a new or corrected BlueDoorIT access request when current evidence authorizes work.

        Creating requires an employee whose current accepted offer, current screening adjudication
        (ADVANCE or NO_ADVERSE_ACTION citing the current received report version) and current fitness
        adjudication (authorizes_work with the start date between effective_on and expires_on) all
        hold. The wire cites both evidence identifiers and versions. CANCELLED writes the next
        CANCELLED version without rechecking the gate; SUBMITTED on an existing request re-derives
        current evidence and start date, so any later correction needs this new version.

        Args:
            status: SUBMITTED or CANCELLED.
            access_request_id: Existing request to correct or cancel; omit to create.
            employee_id: Employee subject; required on create and must match on correction.

        Returns:
            The stored access request wire with access_request_id, version, supersedes_version,
            access_profile, equipment_package, start_date, cited evidence and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            if access_request_id is None:
                if employee_id is None:
                    _refuse(
                        "VALIDATION_ERROR", "employee_id is required to create an access request",
                        "employee_id",
                    )
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new access request must be exported with status SUBMITTED",
                        "status",
                    )
                _check_str(employee_id, "employee_id")
                employee = self._employee(employee_id)
                gate = self._gate(employee.candidate_id)
                offer = self._current_accepted_offer(employee.candidate_id)
                if offer is None or not gate["screening_accepted"] or not gate["fitness_accepted"]:
                    _refuse(
                        "GATE_BLOCKED",
                        "current screening and fitness evidence do not authorize access for the "
                        f"start date; blockers: {gate['blockers']}",
                        "employee_id",
                    )
                position = self._position(employee.position_code)
                new_id, acc_seq = self._plan_id(
                    "access_request_seq", f"ACC-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = AccessRequestWire(
                    access_request_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    candidate_id=employee.candidate_id,
                    site_code=employee.site_code,
                    access_profile=position.access_profile,
                    equipment_package=position.equipment_package,
                    start_date=offer.start_date,
                    screening_report_id=gate["screening_report_id"],
                    screening_version=gate["screening_version"],
                    fitness_determination_id=gate["fitness_determination_id"],
                    fitness_version=gate["fitness_version"],
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("access_request_seq", acc_seq)
                self._store_handoff(
                    "ACCESS_REQUEST", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                return payload.model_dump()

            _check_str(access_request_id, "access_request_id")
            version, supersedes, current = self._next_wire_version("ACCESS_REQUEST", access_request_id)
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"access_request_id {access_request_id!r} is not an exported access request",
                    "access_request_id",
                )
            previous: AccessRequestWire = current.payload
            if employee_id is not None and employee_id != previous.employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"access request {access_request_id} is about employee {previous.employee_id}, "
                    f"not {employee_id}",
                    "employee_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "REQUEST_CANCELLED",
                    f"access request {access_request_id} is CANCELLED; raise a new request instead",
                    "access_request_id",
                )
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                employee = self._employee(previous.employee_id)
                gate = self._gate(employee.candidate_id)
                offer = self._current_accepted_offer(employee.candidate_id)
                if offer is None or not gate["screening_accepted"] or not gate["fitness_accepted"]:
                    _refuse(
                        "GATE_BLOCKED",
                        "current screening and fitness evidence do not authorize access for the "
                        f"start date; blockers: {gate['blockers']}",
                        "employee_id",
                    )
                position = self._position(employee.position_code)
                payload = AccessRequestWire(
                    access_request_id=access_request_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    candidate_id=employee.candidate_id,
                    site_code=employee.site_code,
                    access_profile=position.access_profile,
                    equipment_package=position.equipment_package,
                    start_date=offer.start_date,
                    screening_report_id=gate["screening_report_id"],
                    screening_version=gate["screening_version"],
                    fitness_determination_id=gate["fitness_determination_id"],
                    fitness_version=gate["fitness_version"],
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "ACCESS_REQUEST", "OUTBOUND", access_request_id, version, supersedes, payload.status, payload
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def export_payroll_setup(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        payroll_setup_id: Optional[str] = None,
        employee_id: Optional[str] = None,
    ) -> dict:
        """Export a new or corrected BasinPayroll payroll setup from the current accepted offer.

        Creating requires an employee with a current ACCEPTED offer; offer_id and offer_version,
        position, site, cost center, pay type with exactly one rate, FLSA status, pay frequency and
        start date all come from that offer version. CANCELLED writes the next CANCELLED version.
        SUBMITTED on an existing setup re-derives from the current accepted offer, so a pay-rate or
        start-date correction travels as a new setup version. Payroll setup is not work authorization.

        Args:
            status: SUBMITTED or CANCELLED.
            payroll_setup_id: Existing setup to correct or cancel; omit to create.
            employee_id: Employee subject; required on create and must match on correction.

        Returns:
            The stored payroll setup wire with payroll_setup_id, version, supersedes_version,
            offer_id, offer_version, pay terms, cost center, start_date and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            if payroll_setup_id is None:
                if employee_id is None:
                    _refuse(
                        "VALIDATION_ERROR", "employee_id is required to create a payroll setup",
                        "employee_id",
                    )
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new payroll setup must be exported with status SUBMITTED",
                        "status",
                    )
                _check_str(employee_id, "employee_id")
                employee = self._employee(employee_id)
                offer = self._current_accepted_offer(employee.candidate_id)
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "payroll setup requires a current accepted offer",
                        "employee_id",
                    )
                new_id, pay_seq = self._plan_id(
                    "payroll_setup_seq", f"PAY-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = PayrollSetupWire(
                    payroll_setup_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    candidate_id=employee.candidate_id,
                    offer_id=offer.offer_id,
                    offer_version=offer.version,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    cost_center=offer.cost_center,
                    pay_type=offer.pay_type,
                    hourly_rate=offer.hourly_rate,
                    annual_salary=offer.annual_salary,
                    flsa_status=offer.flsa_status,
                    pay_frequency=offer.pay_frequency,
                    start_date=offer.start_date,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("payroll_setup_seq", pay_seq)
                self._store_handoff(
                    "PAYROLL_SETUP", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                return payload.model_dump()

            _check_str(payroll_setup_id, "payroll_setup_id")
            version, supersedes, current = self._next_wire_version("PAYROLL_SETUP", payroll_setup_id)
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"payroll_setup_id {payroll_setup_id!r} is not an exported payroll setup",
                    "payroll_setup_id",
                )
            previous: PayrollSetupWire = current.payload
            if employee_id is not None and employee_id != previous.employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"payroll setup {payroll_setup_id} is about employee {previous.employee_id}, "
                    f"not {employee_id}",
                    "employee_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "SETUP_CANCELLED",
                    f"payroll setup {payroll_setup_id} is CANCELLED; raise a new setup instead",
                    "payroll_setup_id",
                )
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                employee = self._employee(previous.employee_id)
                offer = self._current_accepted_offer(employee.candidate_id)
                if offer is None:
                    _refuse(
                        "NO_ACCEPTED_OFFER",
                        "payroll setup requires a current accepted offer",
                        "employee_id",
                    )
                payload = PayrollSetupWire(
                    payroll_setup_id=payroll_setup_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    candidate_id=employee.candidate_id,
                    offer_id=offer.offer_id,
                    offer_version=offer.version,
                    position_code=offer.position_code,
                    site_code=offer.site_code,
                    cost_center=offer.cost_center,
                    pay_type=offer.pay_type,
                    hourly_rate=offer.hourly_rate,
                    annual_salary=offer.annual_salary,
                    flsa_status=offer.flsa_status,
                    pay_frequency=offer.pay_frequency,
                    start_date=offer.start_date,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "PAYROLL_SETUP", "OUTBOUND", payroll_setup_id, version, supersedes, payload.status, payload
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    def _current_submitted_termination(self, termination_id: str) -> Tuple:
        chain = self.config.terminations.get(termination_id)
        if chain is None or not chain.versions:
            _refuse(
                "TERMINATION_NOT_CURRENT",
                f"termination_id {termination_id!r} must name a current SUBMITTED termination record",
                "termination_id",
            )
        current = self._current_version(chain)
        if current.status != "SUBMITTED":
            _refuse(
                "TERMINATION_NOT_CURRENT",
                f"termination {termination_id} v{current.version} is {current.status}; a current "
                "SUBMITTED termination record is required",
                "termination_id",
            )
        return current, self._employee(current.employee_id)

    @tool
    def export_offboarding_request(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        termination_id: str,
        offboarding_request_id: Optional[str] = None,
    ) -> dict:
        """Export a new or corrected BlueDoorIT offboarding request from the local termination record.

        Creating a request or exporting a SUBMITTED version requires termination_id to name a current
        SUBMITTED local termination record; employee, site and access profile come from the employee
        master, and last_working_day, effective_at and reason_code come from that record. SUBMITTED on
        an existing request re-derives from the current termination record, so a date or reason
        correction travels as a new request version. CANCELLED on an existing request writes the next
        CANCELLED version preserving the latest stored payload, works even when the termination is no
        longer current, and only requires termination_id to match the payload.

        Args:
            status: SUBMITTED or CANCELLED.
            termination_id: Current local termination record identifier.
            offboarding_request_id: Existing request to correct or cancel; omit to create.

        Returns:
            The stored offboarding request wire with offboarding_request_id, version,
            termination_id, termination_version, last_working_day, effective_at, reason_code and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            _check_str(termination_id, "termination_id")
            termination = None
            employee = None
            if offboarding_request_id is None or status == "SUBMITTED":
                termination, employee = self._current_submitted_termination(termination_id)
            if offboarding_request_id is None:
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new offboarding request must be exported with status SUBMITTED",
                        "status",
                    )
                if self._current_termination(employee.employee_id) is None:
                    _refuse(
                        "TERMINATION_NOT_CURRENT",
                        f"employee {employee.employee_id} has no current termination record",
                        "termination_id",
                    )
                new_id, off_seq = self._plan_id(
                    "offboarding_request_seq", f"OFF-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = OffboardingRequestWire(
                    offboarding_request_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    site_code=employee.site_code,
                    access_profile=employee.access_profile,
                    termination_id=termination.termination_id,
                    termination_version=termination.version,
                    last_working_day=termination.last_working_day,
                    effective_at=termination.effective_at,
                    reason_code=termination.reason_code,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("offboarding_request_seq", off_seq)
                self._store_handoff(
                    "OFFBOARDING_REQUEST", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                return payload.model_dump()

            _check_str(offboarding_request_id, "offboarding_request_id")
            version, supersedes, current = self._next_wire_version(
                "OFFBOARDING_REQUEST", offboarding_request_id
            )
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"offboarding_request_id {offboarding_request_id!r} is not an exported request",
                    "offboarding_request_id",
                )
            previous: OffboardingRequestWire = current.payload
            if previous.termination_id != termination_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"offboarding request {offboarding_request_id} cites termination "
                    f"{previous.termination_id}, not {termination_id}",
                    "termination_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "REQUEST_CANCELLED",
                    f"offboarding request {offboarding_request_id} is CANCELLED; raise a new request",
                    "offboarding_request_id",
                )
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                payload = OffboardingRequestWire(
                    offboarding_request_id=offboarding_request_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    site_code=employee.site_code,
                    access_profile=employee.access_profile,
                    termination_id=termination.termination_id,
                    termination_version=termination.version,
                    last_working_day=termination.last_working_day,
                    effective_at=termination.effective_at,
                    reason_code=termination.reason_code,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "OFFBOARDING_REQUEST", "OUTBOUND", offboarding_request_id, version, supersedes,
                payload.status, payload,
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def export_termination_notice(
        self,
        status: Literal["SUBMITTED", "CANCELLED"],
        termination_id: str,
        termination_notice_id: Optional[str] = None,
    ) -> dict:
        """Export a new or corrected BasinPayroll termination notice from the same termination record.

        Creating a notice or exporting a SUBMITTED version requires termination_id to name a current
        SUBMITTED local termination record; employee, termination_version, last_working_day,
        reason_code and final_pay_date come from that record, so the notice and the IT offboarding
        request always agree. SUBMITTED on an existing notice re-derives from the current termination
        record. CANCELLED on an existing notice writes the next CANCELLED version preserving the latest
        stored payload, works even when the termination is no longer current, and only requires
        termination_id to match the payload. This notice does not terminate IT access.

        Args:
            status: SUBMITTED or CANCELLED.
            termination_id: Current local termination record identifier.
            termination_notice_id: Existing notice to correct or cancel; omit to create.

        Returns:
            The stored termination notice wire with termination_notice_id, version,
            termination_version, last_working_day, reason_code, final_pay_date and status.
        """
        try:
            _check_choice(status, ("SUBMITTED", "CANCELLED"), "status")
            _check_str(termination_id, "termination_id")
            termination = None
            employee = None
            if termination_notice_id is None or status == "SUBMITTED":
                termination, employee = self._current_submitted_termination(termination_id)
                position = self._position(employee.position_code)
                limit = next_regular_payday(
                    position.pay_frequency, date.fromisoformat(termination.last_working_day)
                )
                if date.fromisoformat(termination.final_pay_date) > limit:
                    _refuse(
                        "FINAL_PAY_TOO_LATE",
                        f"final_pay_date {termination.final_pay_date} is after the next regular payday "
                        f"{limit.isoformat()} for {position.pay_frequency} pay",
                        "termination_id",
                    )
            if termination_notice_id is None:
                if status != "SUBMITTED":
                    _refuse(
                        "VALIDATION_ERROR",
                        "a new termination notice must be exported with status SUBMITTED",
                        "status",
                    )
                new_id, trm_seq = self._plan_id(
                    "termination_notice_seq", f"TRM-{self._year()}-", 4,
                    lambda ident: ident in self.config.handoffs,
                )
                payload = TerminationNoticeWire(
                    termination_notice_id=new_id,
                    version=1,
                    supersedes_version=None,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    termination_id=termination.termination_id,
                    termination_version=termination.version,
                    last_working_day=termination.last_working_day,
                    reason_code=termination.reason_code,
                    final_pay_date=termination.final_pay_date,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
                self._commit_id("termination_notice_seq", trm_seq)
                self._store_handoff(
                    "TERMINATION_NOTICE", "OUTBOUND", new_id, 1, None, payload.status, payload
                )
                return payload.model_dump()

            _check_str(termination_notice_id, "termination_notice_id")
            version, supersedes, current = self._next_wire_version(
                "TERMINATION_NOTICE", termination_notice_id
            )
            if current is None:
                _refuse(
                    "NOT_FOUND",
                    f"termination_notice_id {termination_notice_id!r} is not an exported notice",
                    "termination_notice_id",
                )
            previous: TerminationNoticeWire = current.payload
            if previous.termination_id != termination_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"termination notice {termination_notice_id} cites termination "
                    f"{previous.termination_id}, not {termination_id}",
                    "termination_id",
                )
            if previous.status == "CANCELLED" and status == "SUBMITTED":
                _refuse(
                    "NOTICE_CANCELLED",
                    f"termination notice {termination_notice_id} is CANCELLED; raise a new notice",
                    "termination_notice_id",
                )
            if status == "CANCELLED":
                payload = previous.model_copy(
                    update={
                        "version": version,
                        "supersedes_version": supersedes,
                        "requested_at": self._now_z(),
                        "status": "CANCELLED",
                    }
                )
            else:
                payload = TerminationNoticeWire(
                    termination_notice_id=termination_notice_id,
                    version=version,
                    supersedes_version=supersedes,
                    employer_id=EMPLOYER_ID,
                    employee_id=employee.employee_id,
                    termination_id=termination.termination_id,
                    termination_version=termination.version,
                    last_working_day=termination.last_working_day,
                    reason_code=termination.reason_code,
                    final_pay_date=termination.final_pay_date,
                    requested_at=self._now_z(),
                    status="SUBMITTED",
                )
            self._store_handoff(
                "TERMINATION_NOTICE", "OUTBOUND", termination_notice_id, version, supersedes,
                payload.status, payload,
            )
            return payload.model_dump()
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    # ==================================================================
    # inbound imports
    # ==================================================================
    @tool
    def import_screening_report(
        self,
        screening_report_id: str,
        screening_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        candidate_id: str,
        completed_at: DateTimeStr,
        report_date: DateStr,
        result: Literal["CLEAR", "CONSIDER", "INCOMPLETE", "WITHDRAWN"],
        adjudication_flags: List[str],
        summary_note: Optional[str],
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Import an InlandScreening report version verbatim as screening evidence.

        The screening order must have been exported, its current version must be SUBMITTED, and it
        must name the same employer and candidate. CLEAR requires an empty adjudication_flags array,
        CONSIDER requires at least one flag, and status WITHDRAWN requires result WITHDRAWN. The
        highest version received becomes current; a legal earlier version is retained as history; an
        exact duplicate is refused with no write.

        Args:
            screening_report_id: Report business identifier.
            screening_order_id: Exported screening order cited by the report.
            version: Positive report version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            candidate_id: Must match the screening order candidate.
            completed_at: Completion instant, timezone-aware ISO 8601.
            report_date: Report date YYYY-MM-DD.
            result: CLEAR, CONSIDER, INCOMPLETE or WITHDRAWN.
            adjudication_flags: Zero or more of IDENTITY_MISMATCH, CRIMINAL_RECORD, MOTOR_VEHICLE_RECORD, SEX_OFFENDER_REGISTRY, OTHER.
            summary_note: Additional note, or null for none.
            status: FINAL, CORRECTED or WITHDRAWN.

        Returns:
            The stored report wire with every received key unchanged and its version and status.
        """
        try:
            _check_str(screening_report_id, "screening_report_id")
            _check_str(screening_order_id, "screening_order_id")
            _check_str(candidate_id, "candidate_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_instant(completed_at, "completed_at")
            _check_date(report_date, "report_date")
            if not isinstance(adjudication_flags, list):
                _refuse("VALIDATION_ERROR", "adjudication_flags must be an array", "adjudication_flags")
            order = self._handoff("SCREENING_ORDER", screening_order_id)
            if order is None or order.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_SCREENING_ORDER",
                    f"screening_order_id {screening_order_id!r} is not an exported screening order",
                    "screening_order_id",
                )
            if order.payload.candidate_id != candidate_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"screening order {screening_order_id} is about candidate "
                    f"{order.payload.candidate_id}, not {candidate_id}",
                    "candidate_id",
                )
            if order.status != "SUBMITTED":
                _refuse(
                    "ORDER_NOT_SUBMITTED",
                    f"screening order {screening_order_id} current version is {order.status}; only a "
                    "current SUBMITTED order can be answered by a report",
                    "screening_order_id",
                )
            if result == "CLEAR" and adjudication_flags:
                _refuse(
                    "VALIDATION_ERROR", "CLEAR requires an empty adjudication_flags array",
                    "adjudication_flags",
                )
            if result == "CONSIDER" and not adjudication_flags:
                _refuse(
                    "VALIDATION_ERROR", "CONSIDER requires at least one adjudication flag",
                    "adjudication_flags",
                )
            if status == "WITHDRAWN" and result != "WITHDRAWN":
                _refuse(
                    "VALIDATION_ERROR", "status WITHDRAWN requires result WITHDRAWN", "result"
                )
            payload = ScreeningReportWire(
                screening_report_id=screening_report_id,
                screening_order_id=screening_order_id,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                candidate_id=candidate_id,
                completed_at=completed_at,
                report_date=report_date,
                result=result,
                adjudication_flags=adjudication_flags,
                summary_note=summary_note,
                status=status,
            )
            return self._import_wire(
                "SCREENING_REPORT", screening_report_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def import_fitness_determination(
        self,
        fitness_determination_id: str,
        exam_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        candidate_id: str,
        exam_completed_at: DateTimeStr,
        result: Literal["FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"],
        restrictions: List[str],
        drug_test_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "NOT_APPLICABLE"],
        effective_on: DateStr,
        expires_on: DateStr,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Import a MillCreekOccupationalHealth fitness determination version verbatim.

        The exam order must have been exported, its current version must be SUBMITTED, and it must
        name the same employer and candidate. FIT_WITH_RESTRICTIONS requires a non-empty restrictions
        array; every other result requires an empty array; effective_on must be on or before
        expires_on. The highest version received becomes current; a legal earlier version is retained
        as history; an exact duplicate is refused with no write.

        Args:
            fitness_determination_id: Determination business identifier.
            exam_order_id: Exported occupational exam order cited by the determination.
            version: Positive determination version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            candidate_id: Must match the exam order candidate.
            exam_completed_at: Exam completion instant, timezone-aware ISO 8601.
            result: FIT, FIT_WITH_RESTRICTIONS, NOT_FIT, PENDING_RECOLLECTION or WITHDRAWN.
            restrictions: Restriction strings; empty except FIT_WITH_RESTRICTIONS.
            drug_test_result: NEGATIVE, POSITIVE, PENDING or NOT_APPLICABLE.
            effective_on: First reliance date YYYY-MM-DD.
            expires_on: Last reliance date YYYY-MM-DD.
            status: FINAL, CORRECTED or WITHDRAWN.

        Returns:
            The stored determination wire with every received key unchanged and its version and status.
        """
        try:
            _check_str(fitness_determination_id, "fitness_determination_id")
            _check_str(exam_order_id, "exam_order_id")
            _check_str(candidate_id, "candidate_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_instant(exam_completed_at, "exam_completed_at")
            first = _check_date(effective_on, "effective_on")
            last = _check_date(expires_on, "expires_on")
            if first > last:
                _refuse("VALIDATION_ERROR", "effective_on must be on or before expires_on", "expires_on")
            if not isinstance(restrictions, list) or any(not isinstance(r, str) for r in restrictions):
                _refuse("VALIDATION_ERROR", "restrictions must be an array of strings", "restrictions")
            order = self._handoff("OCCUPATIONAL_EXAM_ORDER", exam_order_id)
            if order is None or order.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_EXAM_ORDER",
                    f"exam_order_id {exam_order_id!r} is not an exported occupational exam order",
                    "exam_order_id",
                )
            if order.payload.candidate_id != candidate_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"exam order {exam_order_id} is about candidate {order.payload.candidate_id}, "
                    f"not {candidate_id}",
                    "candidate_id",
                )
            if order.status != "SUBMITTED":
                _refuse(
                    "ORDER_NOT_SUBMITTED",
                    f"exam order {exam_order_id} current version is {order.status}; only a current "
                    "SUBMITTED exam order can be answered by a determination",
                    "exam_order_id",
                )
            if result == "FIT_WITH_RESTRICTIONS":
                if not restrictions:
                    _refuse(
                        "RESTRICTIONS_INVALID",
                        "FIT_WITH_RESTRICTIONS requires a non-empty restrictions array",
                        "restrictions",
                    )
            elif restrictions:
                _refuse(
                    "RESTRICTIONS_INVALID",
                    f"result {result} requires an empty restrictions array",
                    "restrictions",
                )
            payload = FitnessDeterminationWire(
                fitness_determination_id=fitness_determination_id,
                exam_order_id=exam_order_id,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                candidate_id=candidate_id,
                exam_completed_at=exam_completed_at,
                result=result,
                restrictions=restrictions,
                drug_test_result=drug_test_result,
                effective_on=first,
                expires_on=last,
                status=status,
            )
            return self._import_wire(
                "FITNESS_DETERMINATION", fitness_determination_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def import_access_confirmation(
        self,
        access_confirmation_id: str,
        access_request_id: str,
        request_version: int,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        accounts: List[Dict[str, str]],
        equipment_asset_tags: List[str],
        effective_start: DateStr,
        completed_at: DateTimeStr,
        exception_note: Optional[str],
        status: Literal["PROVISIONED", "PARTIAL", "PENDING", "DECLINED", "CANCELLED"],
    ) -> dict:
        """Import a BlueDoorIT access confirmation version verbatim as IT state evidence.

        access_request_id and request_version must name an exported access request version, and
        employee_id must match it. Each account is an object with a system of EMAIL, BADGE, WMS,
        PAYROLL_PORTAL or VPN and an exact username. exception_note is null for PROVISIONED or
        CANCELLED and required for PARTIAL, PENDING and DECLINED. A confirmation is evidence only: it
        never moves the start date and never establishes an employment start.

        Args:
            access_confirmation_id: Confirmation business identifier.
            access_request_id: Exported access request cited by the confirmation.
            request_version: Exported access request version answered.
            version: Positive confirmation version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            employee_id: Must match the access request employee.
            accounts: Objects with system enum and exact username string.
            equipment_asset_tags: Asset tags; may be empty.
            effective_start: Effective start date YYYY-MM-DD.
            completed_at: Completion instant, timezone-aware ISO 8601.
            exception_note: Null for PROVISIONED or CANCELLED, non-null for PARTIAL, PENDING or DECLINED.
            status: PROVISIONED, PARTIAL, PENDING, DECLINED or CANCELLED.

        Returns:
            The stored confirmation wire with accounts, asset tags, effective_start, status and version.
        """
        try:
            _check_str(access_confirmation_id, "access_confirmation_id")
            _check_str(access_request_id, "access_request_id")
            _check_str(employee_id, "employee_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if isinstance(request_version, bool) or not isinstance(request_version, int):
                _refuse("VALIDATION_ERROR", "request_version must be an integer", "request_version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_date(effective_start, "effective_start")
            _check_instant(completed_at, "completed_at")
            request = self._handoff_version("ACCESS_REQUEST", access_request_id, request_version)
            if request is None or request.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_ACCESS_REQUEST",
                    f"access_request_id {access_request_id!r} and request_version {request_version} "
                    "do not name an exported request version",
                    "request_version",
                )
            if request.payload.employee_id != employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"access request {access_request_id} v{request_version} is about employee "
                    f"{request.payload.employee_id}, not {employee_id}",
                    "employee_id",
                )
            if not isinstance(accounts, list):
                _refuse("VALIDATION_ERROR", "accounts must be an array", "accounts")
            account_rows = []
            for entry in accounts:
                if not isinstance(entry, dict):
                    _refuse("VALIDATION_ERROR", "each accounts entry must be an object", "accounts")
                account_rows.append(AccountWire(**entry))
            if not isinstance(equipment_asset_tags, list) or any(
                not isinstance(tag, str) for tag in equipment_asset_tags
            ):
                _refuse(
                    "VALIDATION_ERROR", "equipment_asset_tags must be an array of strings",
                    "equipment_asset_tags",
                )
            if status in ("PROVISIONED", "CANCELLED"):
                if exception_note is not None:
                    _refuse(
                        "VALIDATION_ERROR", f"exception_note must be null for {status}", "exception_note"
                    )
            else:
                if not isinstance(exception_note, str) or not exception_note.strip():
                    _refuse(
                        "VALIDATION_ERROR",
                        f"exception_note is required for status {status}",
                        "exception_note",
                    )
            payload = AccessConfirmationWire(
                access_confirmation_id=access_confirmation_id,
                access_request_id=access_request_id,
                request_version=request_version,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                employee_id=employee_id,
                accounts=account_rows,
                equipment_asset_tags=equipment_asset_tags,
                effective_start=effective_start,
                completed_at=completed_at,
                exception_note=exception_note,
                status=status,
            )
            return self._import_wire(
                "ACCESS_CONFIRMATION", access_confirmation_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def import_payroll_confirmation(
        self,
        payroll_confirmation_id: str,
        payroll_setup_id: str,
        setup_version: int,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        payroll_id: str,
        first_pay_date: DateStr,
        pay_frequency: PayFrequency,
        completed_at: DateTimeStr,
        exception_note: Optional[str],
        status: Literal["SETUP_COMPLETE", "PENDING", "REJECTED", "TERMINATED"],
    ) -> dict:
        """Import a BasinPayroll payroll confirmation version verbatim as payroll state evidence.

        payroll_setup_id and setup_version must name an exported payroll setup version, and
        employee_id must match it. SETUP_COMPLETE requires a null exception_note; PENDING and REJECTED
        require a non-null exception_note; TERMINATED is accepted only when the employee has a current
        exported termination notice. Payroll setup is not proof of work authorization or I-9 completion.

        Args:
            payroll_confirmation_id: Confirmation business identifier.
            payroll_setup_id: Exported payroll setup cited by the confirmation.
            setup_version: Exported payroll setup version answered.
            version: Positive confirmation version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            employee_id: Must match the payroll setup employee.
            payroll_id: Partner payroll identifier.
            first_pay_date: First pay date YYYY-MM-DD.
            pay_frequency: BIWEEKLY or SEMICONTHLY.
            completed_at: Completion instant, timezone-aware ISO 8601.
            exception_note: Null for SETUP_COMPLETE, non-null for PENDING or REJECTED.
            status: SETUP_COMPLETE, PENDING, REJECTED or TERMINATED.

        Returns:
            The stored confirmation wire with payroll_id, first_pay_date, pay_frequency, status and version.
        """
        try:
            _check_str(payroll_confirmation_id, "payroll_confirmation_id")
            _check_str(payroll_setup_id, "payroll_setup_id")
            _check_str(employee_id, "employee_id")
            _check_str(payroll_id, "payroll_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if isinstance(setup_version, bool) or not isinstance(setup_version, int):
                _refuse("VALIDATION_ERROR", "setup_version must be an integer", "setup_version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_date(first_pay_date, "first_pay_date")
            _check_instant(completed_at, "completed_at")
            setup = self._handoff_version("PAYROLL_SETUP", payroll_setup_id, setup_version)
            if setup is None or setup.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_PAYROLL_SETUP",
                    f"payroll_setup_id {payroll_setup_id!r} and setup_version {setup_version} do not "
                    "name an exported setup version",
                    "setup_version",
                )
            if setup.payload.employee_id != employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"payroll setup {payroll_setup_id} v{setup_version} is about employee "
                    f"{setup.payload.employee_id}, not {employee_id}",
                    "employee_id",
                )
            if status == "SETUP_COMPLETE":
                if exception_note is not None:
                    _refuse(
                        "VALIDATION_ERROR", "exception_note must be null for SETUP_COMPLETE",
                        "exception_note",
                    )
            elif status in ("PENDING", "REJECTED"):
                if not isinstance(exception_note, str) or not exception_note.strip():
                    _refuse(
                        "VALIDATION_ERROR",
                        f"exception_note is required for status {status}",
                        "exception_note",
                    )
            else:
                notice = self._current_notice_for_employee(employee_id)
                if notice is None or notice.status != "SUBMITTED":
                    _refuse(
                        "UNKNOWN_TERMINATION_NOTICE",
                        f"employee {employee_id} has no current exported termination notice, so a "
                        "TERMINATED payroll confirmation cannot be accepted",
                        "status",
                    )
            payload = PayrollConfirmationWire(
                payroll_confirmation_id=payroll_confirmation_id,
                payroll_setup_id=payroll_setup_id,
                setup_version=setup_version,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                employee_id=employee_id,
                payroll_id=payroll_id,
                first_pay_date=first_pay_date,
                pay_frequency=pay_frequency,
                completed_at=completed_at,
                exception_note=exception_note,
                status=status,
            )
            return self._import_wire(
                "PAYROLL_CONFIRMATION", payroll_confirmation_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def import_offboarding_confirmation(
        self,
        offboarding_confirmation_id: str,
        offboarding_request_id: str,
        request_version: int,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        effective_at: DateTimeStr,
        disabled_accounts: List[str],
        returned_asset_tags: List[str],
        exception_note: Optional[str],
        completed_at: DateTimeStr,
        status: Literal["DEPROVISIONED", "PARTIAL", "PENDING", "CANCELLED"],
    ) -> dict:
        """Import a BlueDoorIT offboarding confirmation version verbatim as deprovisioning evidence.

        offboarding_request_id and request_version must name an exported offboarding request version,
        and employee_id must match it. disabled_accounts holds system enum values and may be empty;
        returned_asset_tags may be empty; exception_note is null for DEPROVISIONED or CANCELLED and
        required for PARTIAL and PENDING. DEPROVISIONED means all access ended and all tracked
        equipment returned; PARTIAL means residual access or equipment remains.

        Args:
            offboarding_confirmation_id: Confirmation business identifier.
            offboarding_request_id: Exported offboarding request cited by the confirmation.
            request_version: Exported offboarding request version answered.
            version: Positive confirmation version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            employee_id: Must match the offboarding request employee.
            effective_at: Access-end instant, timezone-aware ISO 8601.
            disabled_accounts: System enum values that were disabled; may be empty.
            returned_asset_tags: Returned asset tags; may be empty.
            exception_note: Null for DEPROVISIONED or CANCELLED, non-null for PARTIAL or PENDING.
            completed_at: Completion instant, timezone-aware ISO 8601.
            status: DEPROVISIONED, PARTIAL, PENDING or CANCELLED.

        Returns:
            The stored confirmation wire with disabled_accounts, returned_asset_tags, effective_at,
            status and version.
        """
        try:
            _check_str(offboarding_confirmation_id, "offboarding_confirmation_id")
            _check_str(offboarding_request_id, "offboarding_request_id")
            _check_str(employee_id, "employee_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if isinstance(request_version, bool) or not isinstance(request_version, int):
                _refuse("VALIDATION_ERROR", "request_version must be an integer", "request_version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_instant(effective_at, "effective_at")
            _check_instant(completed_at, "completed_at")
            request = self._handoff_version("OFFBOARDING_REQUEST", offboarding_request_id, request_version)
            if request is None or request.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_OFFBOARDING_REQUEST",
                    f"offboarding_request_id {offboarding_request_id!r} and request_version "
                    f"{request_version} do not name an exported request version",
                    "request_version",
                )
            if request.payload.employee_id != employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"offboarding request {offboarding_request_id} v{request_version} is about "
                    f"employee {request.payload.employee_id}, not {employee_id}",
                    "employee_id",
                )
            if not isinstance(disabled_accounts, list) or any(
                not isinstance(item, str) for item in disabled_accounts
            ):
                _refuse(
                    "VALIDATION_ERROR", "disabled_accounts must be an array of strings",
                    "disabled_accounts",
                )
            if not isinstance(returned_asset_tags, list) or any(
                not isinstance(tag, str) for tag in returned_asset_tags
            ):
                _refuse(
                    "VALIDATION_ERROR", "returned_asset_tags must be an array of strings",
                    "returned_asset_tags",
                )
            if status in ("DEPROVISIONED", "CANCELLED"):
                if exception_note is not None:
                    _refuse(
                        "VALIDATION_ERROR", f"exception_note must be null for {status}", "exception_note"
                    )
            else:
                if not isinstance(exception_note, str) or not exception_note.strip():
                    _refuse(
                        "VALIDATION_ERROR",
                        f"exception_note is required for status {status}",
                        "exception_note",
                    )
            payload = OffboardingConfirmationWire(
                offboarding_confirmation_id=offboarding_confirmation_id,
                offboarding_request_id=offboarding_request_id,
                request_version=request_version,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                employee_id=employee_id,
                effective_at=effective_at,
                disabled_accounts=disabled_accounts,
                returned_asset_tags=returned_asset_tags,
                exception_note=exception_note,
                completed_at=completed_at,
                status=status,
            )
            return self._import_wire(
                "OFFBOARDING_CONFIRMATION", offboarding_confirmation_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    @tool
    def import_termination_confirmation(
        self,
        termination_confirmation_id: str,
        termination_notice_id: str,
        notice_version: int,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        payroll_id: str,
        final_pay_date: DateStr,
        final_pay_amount: Optional[float],
        completed_at: DateTimeStr,
        exception_note: Optional[str],
        status: Literal["TERMINATED", "PENDING", "REJECTED", "CANCELLED"],
    ) -> dict:
        """Import a BasinPayroll termination confirmation version verbatim as final-pay evidence.

        termination_notice_id and notice_version must name an exported termination notice version, and
        employee_id must match it. TERMINATED requires a non-null final_pay_amount and a null
        exception_note; PENDING and REJECTED require a non-null exception_note and may carry a null
        amount; CANCELLED permits a null exception_note. final_pay_amount is USD with two decimals.

        Args:
            termination_confirmation_id: Confirmation business identifier.
            termination_notice_id: Exported termination notice cited by the confirmation.
            notice_version: Exported termination notice version answered.
            version: Positive confirmation version.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            employer_id: Must be JW-0142.
            employee_id: Must match the termination notice employee.
            payroll_id: Partner payroll identifier.
            final_pay_date: Final pay date YYYY-MM-DD.
            final_pay_amount: Final pay amount in USD; required for TERMINATED and nullable otherwise.
            completed_at: Completion instant, timezone-aware ISO 8601.
            exception_note: Null for TERMINATED, non-null for PENDING or REJECTED.
            status: TERMINATED, PENDING, REJECTED or CANCELLED.

        Returns:
            The stored confirmation wire with payroll_id, final_pay_date, final_pay_amount, status and version.
        """
        try:
            _check_str(termination_confirmation_id, "termination_confirmation_id")
            _check_str(termination_notice_id, "termination_notice_id")
            _check_str(employee_id, "employee_id")
            _check_str(payroll_id, "payroll_id")
            self._check_employer(employer_id)
            if isinstance(version, bool) or not isinstance(version, int):
                _refuse("VALIDATION_ERROR", "version must be an integer", "version")
            if isinstance(notice_version, bool) or not isinstance(notice_version, int):
                _refuse("VALIDATION_ERROR", "notice_version must be an integer", "notice_version")
            if supersedes_version is not None and (
                isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int)
            ):
                _refuse("VALIDATION_ERROR", "supersedes_version must be an integer or null",
                        "supersedes_version")
            _check_date(final_pay_date, "final_pay_date")
            _check_instant(completed_at, "completed_at")
            notice = self._handoff_version("TERMINATION_NOTICE", termination_notice_id, notice_version)
            if notice is None or notice.direction != "OUTBOUND":
                _refuse(
                    "UNKNOWN_TERMINATION_NOTICE",
                    f"termination_notice_id {termination_notice_id!r} and notice_version "
                    f"{notice_version} do not name an exported notice version",
                    "notice_version",
                )
            if notice.payload.employee_id != employee_id:
                _refuse(
                    "SUBJECT_MISMATCH",
                    f"termination notice {termination_notice_id} v{notice_version} is about employee "
                    f"{notice.payload.employee_id}, not {employee_id}",
                    "employee_id",
                )
            amount = None
            if final_pay_amount is not None:
                amount = _check_amount(final_pay_amount, "final_pay_amount", allow_zero=True)
            if status == "TERMINATED":
                if amount is None:
                    _refuse(
                        "VALIDATION_ERROR", "TERMINATED requires a non-null final_pay_amount",
                        "final_pay_amount",
                    )
                if exception_note is not None:
                    _refuse(
                        "VALIDATION_ERROR", "exception_note must be null for TERMINATED", "exception_note"
                    )
            elif status in ("PENDING", "REJECTED"):
                if not isinstance(exception_note, str) or not exception_note.strip():
                    _refuse(
                        "VALIDATION_ERROR",
                        f"exception_note is required for status {status}",
                        "exception_note",
                    )
            payload = TerminationConfirmationWire(
                termination_confirmation_id=termination_confirmation_id,
                termination_notice_id=termination_notice_id,
                notice_version=notice_version,
                version=version,
                supersedes_version=supersedes_version,
                employer_id=employer_id,
                employee_id=employee_id,
                payroll_id=payroll_id,
                final_pay_date=final_pay_date,
                final_pay_amount=amount,
                completed_at=completed_at,
                exception_note=exception_note,
                status=status,
            )
            return self._import_wire(
                "TERMINATION_CONFIRMATION", termination_confirmation_id, version, supersedes_version, payload
            )
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    # ==================================================================
    # readback
    # ==================================================================
    @tool
    def read_records(
        self,
        record_type: Literal[
            "REQUISITION", "CANDIDATE", "OFFER", "SCREENING_ADJUDICATION", "ADVERSE_ACTION_CASE",
            "FITNESS_ADJUDICATION", "EMPLOYEE", "TERMINATION_RECORD", "SCREENING_ORDER",
            "OCCUPATIONAL_EXAM_ORDER", "ACCESS_REQUEST", "PAYROLL_SETUP", "OFFBOARDING_REQUEST",
            "TERMINATION_NOTICE", "SCREENING_REPORT", "FITNESS_DETERMINATION",
            "ACCESS_CONFIRMATION", "PAYROLL_CONFIRMATION", "OFFBOARDING_CONFIRMATION",
            "TERMINATION_CONFIRMATION",
        ],
        record_id: Optional[str] = None,
        version: Optional[int] = None,
        candidate_id: Optional[str] = None,
        employee_id: Optional[str] = None,
    ) -> dict:
        """Read or list a local record, a sent wire or a received wire without writing state.

        Supplying record_id returns one record; for versioned offers, termination records and every
        wire type, version selects a stored historical version and omission returns the highest one.
        Wire records are returned with every stored key unchanged. Candidate readback adds
        onboarding_gate with the cited evidence, partner confirmation statuses and blockers; employee
        readback adds effective_status and current_termination; requisition readback adds the resolved
        position policy. Omitting record_id returns {items, count} of current records.

        Args:
            record_type: One of the 20 local or wire record types.
            record_id: Business or local identifier; omit to list.
            version: Historical version for versioned record types; omit for the highest.
            candidate_id: List filter for records related to a candidate.
            employee_id: List filter for records related to an employee.

        Returns:
            One record object, or {items: [...], count: integer} when record_id is omitted.
        """
        try:
            now = self._now()
            if record_id is not None:
                _check_str(record_id, "record_id")
                return self._read_one(record_type, record_id, version, now)
            if version is not None:
                _refuse(
                    "VALIDATION_ERROR",
                    "version requires record_id; listing returns current records",
                    "version",
                )
            return self._read_many(record_type, candidate_id, employee_id, now)
        except _Refusal as exc:
            return exc.payload
        except (ValueError, TypeError, KeyError) as exc:
            return {"error": {"code": "VALIDATION_ERROR", "message": str(exc), "field": None}}

    def _read_one(self, record_type: str, record_id: str, version: Optional[int],
                  now: datetime) -> dict:
        if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
            _refuse("VALIDATION_ERROR", "version must be an integer", "version")
        if record_type in WIRE_ID_FIELDS:
            chain = self.config.handoffs.get(record_id)
            if chain is None or chain.record_type != record_type or not chain.versions:
                _refuse(
                    "NOT_FOUND",
                    f"record_id {record_id!r} was not found for record_type {record_type}",
                    "record_id",
                )
            if version is None:
                return self._current_version(chain).payload.model_dump()
            for item in chain.versions:
                if item.version == version:
                    return item.payload.model_dump()
            _refuse(
                "NOT_FOUND",
                f"record_id {record_id!r} has no stored version {version}",
                "version",
            )
        if record_type == "REQUISITION":
            row = self.config.requisitions.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not a requisition", "record_id")
            position = self.config.positions.get(row.position_code)
            view = row.model_dump()
            view["position_policy"] = position.model_dump() if position is not None else None
            return view
        if record_type == "CANDIDATE":
            row = self.config.candidates.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not a candidate", "record_id")
            view = row.model_dump()
            view["onboarding_gate"] = self._gate(record_id)
            return view
        if record_type == "OFFER":
            chain = self.config.offers.get(record_id)
            if chain is None or not chain.versions:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not an offer", "record_id")
            if version is None:
                return self._current_version(chain).model_dump()
            for item in chain.versions:
                if item.version == version:
                    return item.model_dump()
            _refuse("NOT_FOUND", f"offer {record_id!r} has no version {version}", "version")
        if record_type == "TERMINATION_RECORD":
            chain = self.config.terminations.get(record_id)
            if chain is None or not chain.versions:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not a termination record", "record_id")
            if version is None:
                return self._current_version(chain).model_dump()
            for item in chain.versions:
                if item.version == version:
                    return item.model_dump()
            _refuse("NOT_FOUND", f"termination {record_id!r} has no version {version}", "version")
        if record_type == "SCREENING_ADJUDICATION":
            row = self.config.screening_adjudications.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not a screening adjudication",
                        "record_id")
            return row.model_dump()
        if record_type == "ADVERSE_ACTION_CASE":
            row = self.config.adverse_action_cases.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not an adverse action case", "record_id")
            return row.model_dump()
        if record_type == "FITNESS_ADJUDICATION":
            row = self.config.fitness_adjudications.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not a fitness adjudication", "record_id")
            return row.model_dump()
        if record_type == "EMPLOYEE":
            row = self.config.employees.get(record_id)
            if row is None:
                _refuse("NOT_FOUND", f"record_id {record_id!r} is not an employee", "record_id")
            return self._employee_view(row, self._current_termination(record_id), now)
        if version is not None:
            _refuse(
                "VALIDATION_ERROR",
                f"record_type {record_type} is not versioned, so version cannot be supplied",
                "version",
            )
        _refuse("VALIDATION_ERROR", f"record_type {record_type} is not supported", "record_type")

    def _read_many(self, record_type: str, candidate_id: Optional[str],
                   employee_id: Optional[str], now: datetime) -> dict:
        items: List[dict] = []
        if candidate_id is not None:
            _check_str(candidate_id, "candidate_id")
        if employee_id is not None:
            _check_str(employee_id, "employee_id")
        if record_type in WIRE_ID_FIELDS:
            for business_id in sorted(self.config.handoffs):
                chain = self.config.handoffs[business_id]
                if chain.record_type != record_type or not chain.versions:
                    continue
                payload = self._current_version(chain).payload
                if candidate_id is not None and getattr(payload, "candidate_id", None) != candidate_id:
                    continue
                if employee_id is not None and getattr(payload, "employee_id", None) != employee_id:
                    continue
                items.append(payload.model_dump())
        elif record_type == "REQUISITION":
            for key in sorted(self.config.requisitions):
                row = self.config.requisitions[key]
                if candidate_id is not None:
                    candidate = self.config.candidates.get(candidate_id)
                    if candidate is None or candidate.requisition_id != key:
                        continue
                position = self.config.positions.get(row.position_code)
                view = row.model_dump()
                view["position_policy"] = position.model_dump() if position is not None else None
                items.append(view)
        elif record_type == "CANDIDATE":
            wanted = None
            if employee_id is not None:
                employee = self.config.employees.get(employee_id)
                wanted = employee.candidate_id if employee is not None else "__none__"
            for key in sorted(self.config.candidates):
                if candidate_id is not None and key != candidate_id:
                    continue
                if wanted is not None and key != wanted:
                    continue
                view = self.config.candidates[key].model_dump()
                view["onboarding_gate"] = self._gate(key)
                items.append(view)
        elif record_type == "OFFER":
            for key in sorted(self.config.offers):
                chain = self.config.offers[key]
                if not chain.versions:
                    continue
                current = self._current_version(chain)
                if candidate_id is not None and current.candidate_id != candidate_id:
                    continue
                items.append(current.model_dump())
        elif record_type == "TERMINATION_RECORD":
            for key in sorted(self.config.terminations):
                chain = self.config.terminations[key]
                if not chain.versions:
                    continue
                current = self._current_version(chain)
                if employee_id is not None and current.employee_id != employee_id:
                    continue
                if candidate_id is not None:
                    employee = self.config.employees.get(current.employee_id)
                    if employee is None or employee.candidate_id != candidate_id:
                        continue
                items.append(current.model_dump())
        elif record_type == "SCREENING_ADJUDICATION":
            for key in sorted(self.config.screening_adjudications):
                row = self.config.screening_adjudications[key]
                if candidate_id is not None and row.candidate_id != candidate_id:
                    continue
                items.append(row.model_dump())
        elif record_type == "ADVERSE_ACTION_CASE":
            for key in sorted(self.config.adverse_action_cases):
                row = self.config.adverse_action_cases[key]
                if candidate_id is not None and row.candidate_id != candidate_id:
                    continue
                items.append(row.model_dump())
        elif record_type == "FITNESS_ADJUDICATION":
            for key in sorted(self.config.fitness_adjudications):
                row = self.config.fitness_adjudications[key]
                if candidate_id is not None and row.candidate_id != candidate_id:
                    continue
                items.append(row.model_dump())
        elif record_type == "EMPLOYEE":
            for key in sorted(self.config.employees):
                row = self.config.employees[key]
                if candidate_id is not None and row.candidate_id != candidate_id:
                    continue
                if employee_id is not None and key != employee_id:
                    continue
                items.append(self._employee_view(row, self._current_termination(key), now))
        else:
            _refuse("VALIDATION_ERROR", f"record_type {record_type} is not supported", "record_type")
        return {"items": items, "count": len(items)}


DATABASE_SCHEMA = [
    SiteRow,
    CostCenterRow,
    PositionRow,
    Requisition,
    Candidate,
    OfferVersion,
    OfferChain,
    ScreeningAdjudication,
    AdverseActionCase,
    FitnessAdjudication,
    Employee,
    TerminationVersion,
    TerminationChain,
    AccountWire,
    ScreeningOrderWire,
    ScreeningReportWire,
    OccupationalExamOrderWire,
    FitnessDeterminationWire,
    AccessRequestWire,
    AccessConfirmationWire,
    PayrollSetupWire,
    PayrollConfirmationWire,
    OffboardingRequestWire,
    OffboardingConfirmationWire,
    TerminationNoticeWire,
    TerminationConfirmationWire,
    HandoffVersion,
    HandoffChain,
    MainModel,
]

TOOL_CLASS = JuniperWorks
