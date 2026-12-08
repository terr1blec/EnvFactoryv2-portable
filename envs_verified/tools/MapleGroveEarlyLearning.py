"""MapleGroveEarlyLearning — center director's console for provider site MGEL-0142.

Juniper County, Colorado early-childhood network, 2026-27 program year. The center imports
network enrollment referrals and licensing / subsidy / CACFP partner wires, records local
enrollment, daily attendance and meal-service evidence, and exports versioned enrollment
confirmations, license applications, attendance claims and meal-count claims.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SITE_ID = "MGEL-0142"
PROGRAM_CODE = "JCC-2026-27"
COUNTY_CODE = "JUNIPER-CO"
TIME_ZONE = "America/Denver"
RATE_SCHEDULE_ID = "CCDF-CO-2026"
FOOD_PROGRAM_ID = "CACFP-CO-2026"

CARE_LEVELS = ("INFANT", "TODDLER", "PRESCHOOL")
MEAL_TYPES = ("BREAKFAST", "LUNCH", "SNACK", "SUPPER")
REFERRAL_STATUSES = ("ACTIVE", "WITHDRAWN")
ENROLLMENT_STATUSES = ("ENROLLED", "WAITLISTED", "DECLINED")
LICENSE_DECISIONS = ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED")
CLAIM_TYPES = ("ORIGINAL", "ADJUSTMENT")
PAYMENT_DECISIONS = ("PAID", "DENIED", "VOID")
REASON_CODES = ("NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED")
PROGRAM_MONTHS = tuple(f"2026-{m:02d}" for m in range(7, 13)) + tuple(
    f"2027-{m:02d}" for m in range(1, 7)
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


# --------------------------------------------------------------------------------------
# Refusal type
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    def __init__(self, message: str, field: Optional[str] = None, code: str = "VALIDATION_ERROR"):
        super().__init__(message)
        self.message = message
        self.field = field
        self.code = code

    def envelope(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


# --------------------------------------------------------------------------------------
# Deterministic time helpers (America/Denver, no host clock)
# --------------------------------------------------------------------------------------
def _parse_utc(value: str) -> datetime:
    s = value.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError("timestamp is missing a UTC offset")
    return dt.astimezone(timezone.utc)


def _utc_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_local(utc_dt: datetime) -> datetime:
    """Convert a UTC instant to America/Denver wall time using the US Mountain DST rule."""
    d_start = _nth_sunday(utc_dt.year, 3, 2)
    d_end = _nth_sunday(utc_dt.year, 11, 1)
    dst_start = datetime(d_start.year, d_start.month, d_start.day, 9, 0, tzinfo=timezone.utc)
    dst_end = datetime(d_end.year, d_end.month, d_end.day, 8, 0, tzinfo=timezone.utc)
    offset_hours = -6 if dst_start <= utc_dt < dst_end else -7
    return utc_dt.astimezone(timezone(timedelta(hours=offset_hours)))


def _month_bounds(month: str) -> Tuple[date, date]:
    year = int(month[:4])
    mon = int(month[5:7])
    start = date(year, mon, 1)
    if mon == 12:
        end = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(year, mon + 1, 1) - timedelta(days=1)
    return start, end


_QUARTER = Decimal("0.25")


def _round2(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round_quarter(value: float) -> float:
    """Round a decimal-hour value onto the 0.25-hour grid with HALF_UP."""
    steps = (Decimal(str(value)) / _QUARTER).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(steps * _QUARTER)


def _is_quarter(value) -> bool:
    """True when the value is an exact multiple of 0.25 hours."""
    steps = Decimal(str(value)) / _QUARTER
    return steps == steps.to_integral_value()


# --------------------------------------------------------------------------------------
# Argument validation helpers (the runtime does not coerce, so check JSON types here)
# --------------------------------------------------------------------------------------
def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal(f"{field} must not be empty.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal(f"{field} must be at least {minimum}.", field)
    if maximum is not None and value > maximum:
        raise _Refusal(f"{field} must be at most {maximum}.", field)
    return value


def _req_number(value, field: str, minimum: Optional[float] = None, exclusive_min: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(f"{field} must be a number.", field)
    out = float(value)
    if not math.isfinite(out):
        raise _Refusal(f"{field} must be a finite number.", field)
    if minimum is not None and out < minimum:
        raise _Refusal(f"{field} must be at least {minimum}.", field)
    if exclusive_min is not None and out <= exclusive_min:
        raise _Refusal(f"{field} must be greater than {exclusive_min}.", field)
    return out


def _req_money(value, field: str) -> float:
    out = _req_number(value, field, minimum=0.0)
    if Decimal(str(out)).quantize(Decimal("0.01")) != Decimal(str(out)):
        raise _Refusal(f"{field} must be a USD amount with at most two decimals.", field)
    return out


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(f"{field} must be a boolean.", field)
    return value


def _req_enum(value, field: str, allowed: Tuple[str, ...]) -> str:
    text = _req_str(value, field)
    if text not in allowed:
        raise _Refusal(f"{field} must be one of {', '.join(allowed)}.", field)
    return text


def _req_date(value, field: str) -> date:
    text = _req_str(value, field)
    if not _DATE_RE.match(text):
        raise _Refusal(f"{field} must be a YYYY-MM-DD date.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal(f"{field} is not a valid calendar date.", field)


def _opt_date(value, field: str) -> Optional[date]:
    if value is None:
        return None
    return _req_date(value, field)


def _req_month(value, field: str) -> str:
    text = _req_str(value, field)
    if not _MONTH_RE.match(text):
        raise _Refusal(f"{field} must be a YYYY-MM month.", field)
    return text


def _req_timestamp(value, field: str) -> datetime:
    text = _req_str(value, field)
    try:
        return _parse_utc(text)
    except Exception:
        raise _Refusal(f"{field} must be an ISO 8601 timestamp with a UTC offset.", field)


def _req_clock_time(value, field: str) -> Tuple[int, int]:
    text = _req_str(value, field)
    match = _TIME_RE.match(text)
    if not match:
        raise _Refusal(f"{field} must be an HH:MM 24-hour time.", field)
    hour = int(match.group(1))
    minute = int(match.group(2))
    if minute % 15 != 0:
        raise _Refusal(f"{field} must be in 00/15/30/45 minute increments.", field)
    return hour, minute


def _check_quarter(value: float, field: str) -> None:
    if not _is_quarter(value):
        raise _Refusal(f"{field} must be in 0.25 hour increments.", field)


# --------------------------------------------------------------------------------------
# Schema models
# --------------------------------------------------------------------------------------
class ProviderSite(BaseModel):
    provider_site_id: str = Field(default=SITE_ID, description="MGEL-0142; the only actionable provider site.")
    provider_name: str = Field(default="Maple Grove Early Learning", description="Common provider site name.")
    provider_legal_name: str = Field(
        default="Maple Grove Early Learning LLC", description="Legal applicant name used on license applications."
    )
    county_code: str = Field(default=COUNTY_CODE, description="JUNIPER-CO = Juniper County, Colorado.")
    program_code: str = Field(default=PROGRAM_CODE, description="JCC-2026-27 program year code.")
    program_start_date: str = Field(default="2026-07-01", description="Program year start in America/Denver.")
    program_end_date: str = Field(default="2027-06-30", description="Program year end in America/Denver.")
    license_type: Literal["CENTER-LICENSED"] = Field(
        default="CENTER-LICENSED", description="CENTER-LICENSED = Child Care Center License."
    )
    time_zone: str = Field(default=TIME_ZONE, description="America/Denver; used for every calendar date.")
    rate_schedule_id: str = Field(default=RATE_SCHEDULE_ID, description="Colorado CCDF Rate Schedule 2026-27.")
    food_program_id: str = Field(default=FOOD_PROGRAM_ID, description="Colorado CACFP Program Year 2026-27.")
    care_level_rates: Dict[str, float] = Field(
        default_factory=lambda: {"INFANT": 14.0, "TODDLER": 13.25, "PRESCHOOL": 12.5},
        description="USD per hour by care level; INFANT and TODDLER rates are simulator-local values.",
    )
    meal_types: List[str] = Field(
        default_factory=lambda: ["BREAKFAST", "LUNCH", "SNACK", "SUPPER"],
        description="CACFP meal-type codes.",
    )


class EnrollmentReferral(BaseModel):
    record_key: str = Field(description="Storage key: '<referral_id>:<referral_version>'.")
    referral_id: str = Field(description="Network referral business ID.")
    referral_version: int = Field(ge=1, description="Referral business version; highest received version is current.")
    family_id: str = Field(description="Network family business ID carried by the wire.")
    child_id: str = Field(description="Network child business ID carried by the wire.")
    provider_site_id: str = Field(description="Provider site named by the referral.")
    authorized_start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Authorized care window start.")
    authorized_end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Authorized care window end.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(description="Authorized care level.")
    authorized_hours_per_week: float = Field(ge=0, description="Authorized decimal hours per week in 0.25 steps.")
    subsidy_eligible: bool = Field(description="Whether the network screened the family as subsidy eligible.")
    referral_status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="Referral status on this version.")
    issued_at: str = Field(description="ISO 8601 UTC issuance timestamp, preserved verbatim.")

    @property
    def business_id(self) -> str:
        return self.referral_id

    @property
    def version(self) -> int:
        return self.referral_version


class LicenseDecision(BaseModel):
    record_key: str = Field(description="Storage key: '<license_id>:<decision_version>'.")
    license_id: str = Field(description="Licensing office license business ID.")
    decision_version: int = Field(ge=1, description="Decision business version; highest received version is current.")
    application_id: str = Field(description="License application the decision names.")
    application_version: int = Field(ge=1, description="Exact application version the decision authorizes.")
    provider_site_id: str = Field(description="Provider site named by the decision.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(description="License decision.")
    effective_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Coverage start date.")
    expiration_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Coverage end date.")
    licensed_capacity: int = Field(ge=0, description="Licensed child capacity.")
    conditions: List[str] = Field(default_factory=list, description="Condition strings; may be empty.")
    decision_at: str = Field(description="ISO 8601 UTC decision timestamp, preserved verbatim.")

    @property
    def business_id(self) -> str:
        return self.license_id

    @property
    def version(self) -> int:
        return self.decision_version


class RemittanceAdvice(BaseModel):
    record_key: str = Field(description="Storage key: '<remittance_id>:<remittance_version>'.")
    remittance_id: str = Field(description="Subsidy office remittance business ID.")
    remittance_version: int = Field(ge=1, description="Remittance business version; highest is current.")
    claim_id: str = Field(description="Attendance claim the advice names.")
    claim_version: int = Field(ge=1, description="Exact attendance claim version the advice authorizes.")
    provider_site_id: str = Field(description="Provider site named by the advice.")
    decision: Literal["PAID", "DENIED", "VOID"] = Field(description="Remittance decision.")
    paid_amount: float = Field(ge=0, description="USD paid or considered amount, two decimals.")
    reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]] = Field(
        default=None, description="Null when PAID; otherwise the refusal reason."
    )
    paid_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver payment date.")
    remittance_at: str = Field(description="ISO 8601 UTC remittance timestamp, preserved verbatim.")

    @property
    def business_id(self) -> str:
        return self.remittance_id

    @property
    def version(self) -> int:
        return self.remittance_version


class ReimbursementConfirmation(BaseModel):
    record_key: str = Field(description="Storage key: '<reimbursement_id>:<reimbursement_version>'.")
    reimbursement_id: str = Field(description="Sponsor reimbursement business ID.")
    reimbursement_version: int = Field(ge=1, description="Reimbursement business version; highest is current.")
    nutrition_claim_id: str = Field(description="Meal-count claim the confirmation names.")
    claim_version: int = Field(ge=1, description="Exact meal-count claim version the confirmation authorizes.")
    provider_site_id: str = Field(description="Provider site named by the confirmation.")
    decision: Literal["PAID", "DENIED", "VOID"] = Field(description="Reimbursement decision.")
    reimbursed_amount: float = Field(ge=0, description="USD reimbursed or considered amount, two decimals.")
    reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]] = Field(
        default=None, description="Null when PAID; otherwise the refusal reason."
    )
    paid_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver payment date.")
    confirmation_at: str = Field(description="ISO 8601 UTC confirmation timestamp, preserved verbatim.")

    @property
    def business_id(self) -> str:
        return self.reimbursement_id

    @property
    def version(self) -> int:
        return self.reimbursement_version


class EnrollmentRecord(BaseModel):
    child_id: str = Field(description="Network child business ID consumed from the referral.")
    referral_id: str = Field(description="Referral business ID consumed by this enrollment.")
    referral_version: int = Field(ge=1, description="Exact referral version consumed.")
    provider_site_id: str = Field(description="MGEL-0142.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(description="Care level; equals the referral's.")
    enrollment_status: Literal["ENROLLED", "WAITLISTED", "DECLINED"] = Field(description="Local enrollment outcome.")
    enrollment_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver enrollment date.")
    enrollment_end_date: Optional[str] = Field(
        default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Date care ended, or null while ongoing."
    )


class EnrollmentConfirmation(BaseModel):
    record_key: str = Field(description="Storage key: '<referral_id>:<referral_version>'.")
    referral_id: str = Field(description="Referral business ID confirmed.")
    referral_version: int = Field(ge=1, description="Exact referral version confirmed.")
    provider_site_id: str = Field(description="MGEL-0142.")
    child_id: str = Field(description="Child business ID.")
    enrollment_status: Literal["ENROLLED", "WAITLISTED", "DECLINED"] = Field(description="Confirmed enrollment status.")
    enrollment_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver enrollment date.")
    confirmed_at: str = Field(description="ISO 8601 UTC confirmation timestamp.")


class LicenseApplication(BaseModel):
    record_key: str = Field(description="Storage key: '<application_id>:<application_version>'.")
    application_id: str = Field(description="License application business ID.")
    application_version: int = Field(ge=1, description="Integer version; highest version per ID is current.")
    provider_site_id: str = Field(description="MGEL-0142.")
    provider_legal_name: Optional[str] = Field(default=None, description="Legal applicant name.")
    license_type: Literal["CENTER-LICENSED"] = Field(default="CENTER-LICENSED", description="CENTER-LICENSED only.")
    requested_capacity: Optional[int] = Field(default=None, ge=0, description="Requested child capacity.")
    age_range: Optional[str] = Field(default=None, description="Age range served.")
    site_address: Optional[str] = Field(default=None, description="Site address.")
    submitted_date: Optional[str] = Field(
        default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver submitted date; null while incomplete."
    )
    draft: bool = Field(default=True, description="True while unsent.")
    application_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = Field(
        default=None, description="Null while draft; SUBMITTED or WITHDRAWN on the wire."
    )
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp set on export.")


class AttendanceDay(BaseModel):
    record_key: str = Field(description="Storage key: '<child_id>:<date>'.")
    child_id: str = Field(description="Child business ID.")
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver calendar date.")
    arrival_time: str = Field(description="HH:MM 24-hour America/Denver arrival time.")
    departure_time: str = Field(description="HH:MM 24-hour America/Denver departure time.")
    attended_hours: float = Field(ge=0, description="Decimal hours derived from departure minus arrival.")
    status: Literal["ACTIVE", "VOIDED"] = Field(description="ACTIVE days feed claims; VOIDED days do not.")


class AttendanceClaim(BaseModel):
    record_key: str = Field(description="Storage key: '<claim_id>:<claim_version>'.")
    claim_id: str = Field(description="Attendance claim business ID.")
    claim_version: int = Field(ge=1, description="Integer version; highest version per ID is current.")
    claim_type: Literal["ORIGINAL", "ADJUSTMENT"] = Field(description="ORIGINAL or ADJUSTMENT.")
    prior_claim_id: Optional[str] = Field(default=None, description="Null for ORIGINAL; paid claim ID for ADJUSTMENT.")
    provider_site_id: str = Field(description="MGEL-0142.")
    child_id: Optional[str] = Field(default=None, description="Child business ID.")
    billing_month: Optional[str] = Field(
        default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM America/Denver month."
    )
    authorized_hours: Optional[float] = Field(default=None, ge=0, description="Monthly cap derived at export.")
    attended_hours: Optional[float] = Field(default=None, ge=0, description="Claimed hours in 0.25 increments.")
    hourly_rate: Optional[float] = Field(default=None, ge=0, description="USD per hour from the rate schedule.")
    claimed_amount: Optional[float] = Field(default=None, ge=0, description="USD claimed, derived at export.")
    draft: bool = Field(default=True, description="True while unsent.")
    claim_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = Field(
        default=None, description="Null while draft; SUBMITTED or WITHDRAWN on the wire."
    )
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp set on export.")


class MealServiceDay(BaseModel):
    record_key: str = Field(description="Storage key: '<date>:<meal_type>'.")
    provider_site_id: str = Field(description="MGEL-0142.")
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="America/Denver calendar date.")
    meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"] = Field(description="CACFP meal type served.")
    children_present: int = Field(ge=0, description="Enrolled children present for that meal.")
    meals_served: int = Field(ge=0, description="Meals served; never greater than children_present.")
    status: Literal["ACTIVE", "VOIDED"] = Field(description="ACTIVE days feed claims; VOIDED days do not.")


class MealCountClaim(BaseModel):
    record_key: str = Field(description="Storage key: '<nutrition_claim_id>:<claim_version>'.")
    nutrition_claim_id: str = Field(description="Meal-count claim business ID.")
    claim_version: int = Field(ge=1, description="Integer version; highest version per ID is current.")
    claim_type: Literal["ORIGINAL", "ADJUSTMENT"] = Field(description="ORIGINAL or ADJUSTMENT.")
    prior_claim_id: Optional[str] = Field(default=None, description="Null for ORIGINAL; paid claim ID for ADJUSTMENT.")
    provider_site_id: str = Field(description="MGEL-0142.")
    program_month: Optional[str] = Field(
        default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM America/Denver program month."
    )
    meal_type: Optional[Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"]] = Field(
        default=None, description="CACFP meal type claimed."
    )
    enrolled_children: Optional[int] = Field(default=None, ge=0, description="Enrolled count derived at export.")
    meals_served: Optional[int] = Field(default=None, ge=0, description="Meals served derived at export.")
    draft: bool = Field(default=True, description="True while unsent.")
    claim_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = Field(
        default=None, description="Null while draft; SUBMITTED or WITHDRAWN on the wire."
    )
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp set on export.")


# --------------------------------------------------------------------------------------
# Opening fixtures (unsent drafts the center director holds at initial_time)
# --------------------------------------------------------------------------------------
def _opening_license_applications() -> Dict[str, LicenseApplication]:
    rec = LicenseApplication(
        record_key="LIC-APP-2026-014:1",
        application_id="LIC-APP-2026-014",
        application_version=1,
        provider_site_id=SITE_ID,
        provider_legal_name="Maple Grove Early Learning LLC",
        license_type="CENTER-LICENSED",
        requested_capacity=48,
        age_range="6 weeks to 5 years",
        site_address="1420 Cedar Ridge Way, Juniper County, CO 80401",
        submitted_date=None,
        draft=True,
        application_status=None,
        submitted_at=None,
    )
    return {rec.record_key: rec}


def _opening_attendance_claims() -> Dict[str, AttendanceClaim]:
    rec = AttendanceClaim(
        record_key="ATT-2026-07-014:1",
        claim_id="ATT-2026-07-014",
        claim_version=1,
        claim_type="ORIGINAL",
        prior_claim_id=None,
        provider_site_id=SITE_ID,
        child_id=None,
        billing_month="2026-07",
        authorized_hours=None,
        attended_hours=None,
        hourly_rate=None,
        claimed_amount=None,
        draft=True,
        claim_status=None,
        submitted_at=None,
    )
    return {rec.record_key: rec}


def _opening_meal_count_claims() -> Dict[str, MealCountClaim]:
    rec = MealCountClaim(
        record_key="NUT-2026-07-003:1",
        nutrition_claim_id="NUT-2026-07-003",
        claim_version=1,
        claim_type="ORIGINAL",
        prior_claim_id=None,
        provider_site_id=SITE_ID,
        program_month="2026-07",
        meal_type=None,
        enrolled_children=None,
        meals_served=None,
        draft=True,
        claim_status=None,
        submitted_at=None,
    )
    return {rec.record_key: rec}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="ISO 8601 UTC console clock, advanced only by the runtime.",
    )
    site: ProviderSite = Field(default_factory=ProviderSite, description="Fixed reference data for MGEL-0142.")
    inbound_enrollment_referrals: Dict[str, EnrollmentReferral] = Field(
        default_factory=dict, description="Imported network enrollment referral versions."
    )
    inbound_license_decisions: Dict[str, LicenseDecision] = Field(
        default_factory=dict, description="Imported licensing office decision versions."
    )
    inbound_remittance_advices: Dict[str, RemittanceAdvice] = Field(
        default_factory=dict, description="Imported subsidy office remittance advice versions."
    )
    inbound_reimbursement_confirmations: Dict[str, ReimbursementConfirmation] = Field(
        default_factory=dict, description="Imported CACFP sponsor reimbursement confirmation versions."
    )
    enrollments: Dict[str, EnrollmentRecord] = Field(
        default_factory=dict, description="Center-owned enrollment record, keyed by child_id."
    )
    enrollment_confirmations: Dict[str, EnrollmentConfirmation] = Field(
        default_factory=dict, description="Exported enrollment confirmations keyed by referral version."
    )
    license_applications: Dict[str, LicenseApplication] = Field(
        default_factory=_opening_license_applications, description="License application versions."
    )
    attendance_days: Dict[str, AttendanceDay] = Field(
        default_factory=dict, description="Daily sign-in/sign-out evidence keyed by child and date."
    )
    attendance_claims: Dict[str, AttendanceClaim] = Field(
        default_factory=_opening_attendance_claims, description="Attendance claim versions."
    )
    meal_service_days: Dict[str, MealServiceDay] = Field(
        default_factory=dict, description="Daily meal-service counts keyed by date and meal type."
    )
    meal_count_claims: Dict[str, MealCountClaim] = Field(
        default_factory=_opening_meal_count_claims, description="CACFP meal-count claim versions."
    )
    application_seq: int = Field(default=0, ge=0, description="Last generated license application sequence.")
    attendance_claim_seq: int = Field(default=0, ge=0, description="Last generated attendance claim sequence.")
    nutrition_claim_seq: int = Field(default=0, ge=0, description="Last generated meal-count claim sequence.")


DATABASE_SCHEMA = [
    ProviderSite,
    EnrollmentReferral,
    LicenseDecision,
    RemittanceAdvice,
    ReimbursementConfirmation,
    EnrollmentRecord,
    EnrollmentConfirmation,
    LicenseApplication,
    AttendanceDay,
    AttendanceClaim,
    MealServiceDay,
    MealCountClaim,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/enrollments",
        "/enrollment_confirmations",
        "/license_applications",
        "/attendance_days",
        "/attendance_claims",
        "/meal_service_days",
        "/meal_count_claims",
        "/inbound_enrollment_referrals",
        "/inbound_license_decisions",
        "/inbound_remittance_advices",
        "/inbound_reimbursement_confirmations",
    ],
    "advance": [],
    "protected": [
        "/site",
        "/current_time",
        "/application_seq",
        "/attendance_claim_seq",
        "/nutrition_claim_seq",
    ],
    "collections": {
        "/enrollments": {"key": "child_id"},
        "/enrollment_confirmations": {"key": "record_key"},
        "/license_applications": {
            "key": "record_key",
            "counter": "/application_seq",
            "counter_prefix": "LIC-APP-2026-",
            "counter_offset": 0,
        },
        "/attendance_days": {"key": "record_key"},
        "/attendance_claims": {
            "key": "record_key",
            "counter": "/attendance_claim_seq",
            "counter_prefix": "ATT-",
            "counter_offset": 0,
        },
        "/meal_service_days": {"key": "record_key"},
        "/meal_count_claims": {
            "key": "record_key",
            "counter": "/nutrition_claim_seq",
            "counter_prefix": "NUT-",
            "counter_offset": 0,
        },
        "/inbound_enrollment_referrals": {"key": "record_key"},
        "/inbound_license_decisions": {"key": "record_key"},
        "/inbound_remittance_advices": {"key": "record_key"},
        "/inbound_reimbursement_confirmations": {"key": "record_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate the domain links and derived totals Seed/Advance must preserve (no mutation)."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")

    referrals = after.get("inbound_enrollment_referrals") or {}
    enrollments = after.get("enrollments") or {}
    confirmations = after.get("enrollment_confirmations") or {}
    applications = after.get("license_applications") or {}
    attendance_days = after.get("attendance_days") or {}
    attendance_claims = after.get("attendance_claims") or {}
    meal_days = after.get("meal_service_days") or {}
    meal_claims = after.get("meal_count_claims") or {}

    for pointer, rows, keyfield in (
        ("/enrollments", enrollments, "child_id"),
        ("/enrollment_confirmations", confirmations, "record_key"),
        ("/license_applications", applications, "record_key"),
        ("/attendance_days", attendance_days, "record_key"),
        ("/attendance_claims", attendance_claims, "record_key"),
        ("/meal_service_days", meal_days, "record_key"),
        ("/meal_count_claims", meal_claims, "record_key"),
        ("/inbound_enrollment_referrals", referrals, "record_key"),
    ):
        for key, row in rows.items():
            if row.get(keyfield) != key:
                raise ValueError(
                    f"{pointer}/{key}: {keyfield} is {row.get(keyfield)!r}; a row must be stored under its {keyfield}."
                )

    for child_id, row in enrollments.items():
        ref_key = f"{row.get('referral_id')}:{row.get('referral_version')}"
        referral = referrals.get(ref_key)
        if referral is None:
            raise ValueError(
                f"/enrollments/{child_id}: referral_id/referral_version {ref_key} is not an imported referral; "
                f"seed the referral version the enrollment consumes first."
            )
        if referral.get("child_id") != child_id:
            raise ValueError(
                f"/enrollments/{child_id}: referral {ref_key} names child {referral.get('child_id')!r}, "
                f"not {child_id!r}."
            )

    for key, row in confirmations.items():
        ref_key = f"{row.get('referral_id')}:{row.get('referral_version')}"
        if ref_key not in referrals:
            raise ValueError(f"/enrollment_confirmations/{key}: referral {ref_key} is not held.")
        if row.get("child_id") not in enrollments:
            raise ValueError(
                f"/enrollment_confirmations/{key}: child_id {row.get('child_id')!r} has no enrollment record."
            )

    for key, row in attendance_days.items():
        if row.get("child_id") not in enrollments:
            raise ValueError(
                f"/attendance_days/{key}: child_id {row.get('child_id')!r} has no enrollment record; "
                f"attendance requires an enrolled child."
            )

    for key, row in meal_days.items():
        if int(row.get("meals_served") or 0) > int(row.get("children_present") or 0):
            raise ValueError(
                f"/meal_service_days/{key}: meals_served {row.get('meals_served')!r} exceeds children_present "
                f"{row.get('children_present')!r}."
            )

    for key, row in attendance_claims.items():
        if row.get("claim_type") == "ADJUSTMENT":
            prior = row.get("prior_claim_id")
            if not any(r.get("claim_id") == prior for r in attendance_claims.values()):
                raise ValueError(
                    f"/attendance_claims/{key}: prior_claim_id {prior!r} is not an attendance claim in state."
                )
        elif row.get("prior_claim_id") is not None:
            raise ValueError(f"/attendance_claims/{key}: an ORIGINAL claim must have prior_claim_id null.")

        if row.get("draft"):
            if row.get("claim_status") is not None:
                raise ValueError(f"/attendance_claims/{key}: an unsent draft must have claim_status null.")
            continue

        hours = row.get("attended_hours")
        rate = row.get("hourly_rate")
        amount = row.get("claimed_amount")
        if row.get("claim_status") is not None and (hours is None or rate is None or amount is None):
            raise ValueError(
                f"/attendance_claims/{key}: a sent claim must carry attended_hours, hourly_rate and claimed_amount."
            )
        if hours is not None and rate is not None and amount is not None:
            expected = _round2(float(Decimal(str(hours)) * Decimal(str(rate))))
            if Decimal(str(amount)) != Decimal(str(expected)):
                raise ValueError(
                    f"/attendance_claims/{key}: claimed_amount {amount!r} must equal attended_hours x hourly_rate "
                    f"= {expected!r}."
                )
        # A sent claim is a snapshot: later amendments to attendance evidence do not rewrite it, so
        # no comparison against the live ACTIVE-day total is enforced here.

    for key, row in meal_claims.items():
        if row.get("claim_type") == "ADJUSTMENT":
            prior = row.get("prior_claim_id")
            if not any(r.get("nutrition_claim_id") == prior for r in meal_claims.values()):
                raise ValueError(
                    f"/meal_count_claims/{key}: prior_claim_id {prior!r} is not a meal-count claim in state."
                )
        elif row.get("prior_claim_id") is not None:
            raise ValueError(f"/meal_count_claims/{key}: an ORIGINAL claim must have prior_claim_id null.")

        if row.get("draft"):
            if row.get("claim_status") is not None:
                raise ValueError(f"/meal_count_claims/{key}: an unsent draft must have claim_status null.")
            continue

        served = row.get("meals_served")
        if row.get("claim_status") is not None and served is None:
            raise ValueError(f"/meal_count_claims/{key}: a sent claim must carry meals_served and enrolled_children.")
        # A sent meal-count claim is a snapshot: later amendments to meal-service days do not rewrite
        # it, so no comparison against the live ACTIVE-day total is enforced here.

    for pointer, rows in (
        ("/license_applications", applications),
        ("/attendance_claims", attendance_claims),
        ("/meal_count_claims", meal_claims),
    ):
        old_rows = before.get(pointer.strip("/")) or {}
        for key, row in rows.items():
            old = old_rows.get(key)
            if old is None:
                continue
            if not old.get("draft") and row != old:
                raise ValueError(
                    f"{pointer}/{key}: a sent version is immutable evidence; add a new version instead of "
                    f"editing it."
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class MapleGroveEarlyLearning:
    """Maple Grove Early Learning — center director console for provider site MGEL-0142."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- time utilities
    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _local_now(self) -> datetime:
        return _denver_local(self._now())

    def _today(self) -> str:
        return self._local_now().date().isoformat()

    def _now_z(self) -> str:
        return _utc_z(self._now())

    # ---------------------------------------------------------------- lookups
    def _current_referral_version(self, referral_id: str) -> Optional[int]:
        versions = [
            rec.referral_version
            for rec in self.config.inbound_enrollment_referrals.values()
            if rec.referral_id == referral_id
        ]
        return max(versions) if versions else None

    def _current_license_decision(self, license_id: str) -> Optional[LicenseDecision]:
        current = None
        for rec in self.config.inbound_license_decisions.values():
            if rec.license_id != license_id:
                continue
            if current is None or rec.decision_version > current.decision_version:
                current = rec
        return current

    def _current_remittance(self, remittance_id: str) -> Optional[RemittanceAdvice]:
        current = None
        for rec in self.config.inbound_remittance_advices.values():
            if rec.remittance_id != remittance_id:
                continue
            if current is None or rec.remittance_version > current.remittance_version:
                current = rec
        return current

    def _current_reimbursement(self, reimbursement_id: str) -> Optional[ReimbursementConfirmation]:
        current = None
        for rec in self.config.inbound_reimbursement_confirmations.values():
            if rec.reimbursement_id != reimbursement_id:
                continue
            if current is None or rec.reimbursement_version > current.reimbursement_version:
                current = rec
        return current

    def _current_application(self, application_id: str) -> Optional[LicenseApplication]:
        current = None
        for rec in self.config.license_applications.values():
            if rec.application_id != application_id:
                continue
            if current is None or rec.application_version > current.application_version:
                current = rec
        return current

    def _current_attendance_claim(self, claim_id: str) -> Optional[AttendanceClaim]:
        current = None
        for rec in self.config.attendance_claims.values():
            if rec.claim_id != claim_id:
                continue
            if current is None or rec.claim_version > current.claim_version:
                current = rec
        return current

    def _current_meal_claim(self, nutrition_claim_id: str) -> Optional[MealCountClaim]:
        current = None
        for rec in self.config.meal_count_claims.values():
            if rec.nutrition_claim_id != nutrition_claim_id:
                continue
            if current is None or rec.claim_version > current.claim_version:
                current = rec
        return current

    def _license_coverage(self, as_of: str) -> Optional[LicenseDecision]:
        """Return the widest current actionable APPROVED/CONDITIONAL decision covering as_of."""
        best: Optional[LicenseDecision] = None
        best_rank = None
        for license_id in sorted({rec.license_id for rec in self.config.inbound_license_decisions.values()}):
            current = self._current_license_decision(license_id)
            if current is None:
                continue
            if current.provider_site_id != SITE_ID:
                continue
            if current.decision not in ("APPROVED", "CONDITIONAL"):
                continue
            if not (current.effective_date <= as_of <= current.expiration_date):
                continue
            if f"{current.application_id}:{current.application_version}" not in self.config.license_applications:
                continue
            rank = (current.licensed_capacity, current.effective_date, current.license_id)
            if best_rank is None or rank > best_rank:
                best = current
                best_rank = rank
        return best

    def _concurrent_enrolled(self, exclude_child: str, as_of: str) -> int:
        used = 0
        for child_id, rec in self.config.enrollments.items():
            if child_id == exclude_child:
                continue
            if rec.enrollment_status != "ENROLLED":
                continue
            if rec.enrollment_date > as_of:
                continue
            if rec.enrollment_end_date is not None and rec.enrollment_end_date < as_of:
                continue
            used += 1
        return used

    def _attendance_payment(self, claim_id: str, claim_version: int) -> dict:
        matches = []
        for rec in self.config.inbound_remittance_advices.values():
            if rec.claim_id != claim_id or rec.claim_version != claim_version:
                continue
            current = self._current_remittance(rec.remittance_id)
            if current is None or current.remittance_version != rec.remittance_version:
                continue
            matches.append(rec)
        if not matches:
            return {"status": "UNPAID", "remittance_id": None, "remittance_version": None}
        matches.sort(key=lambda r: (_parse_utc(r.remittance_at), r.remittance_id, r.remittance_version))
        latest = matches[-1]
        return {
            "status": latest.decision,
            "remittance_id": latest.remittance_id,
            "remittance_version": latest.remittance_version,
        }

    def _meal_reimbursement(self, nutrition_claim_id: str, claim_version: int) -> dict:
        matches = []
        for rec in self.config.inbound_reimbursement_confirmations.values():
            if rec.nutrition_claim_id != nutrition_claim_id or rec.claim_version != claim_version:
                continue
            current = self._current_reimbursement(rec.reimbursement_id)
            if current is None or current.reimbursement_version != rec.reimbursement_version:
                continue
            matches.append(rec)
        if not matches:
            return {"status": "UNPAID", "reimbursement_id": None, "reimbursement_version": None}
        matches.sort(key=lambda r: (_parse_utc(r.confirmation_at), r.reimbursement_id, r.reimbursement_version))
        latest = matches[-1]
        return {
            "status": latest.decision,
            "reimbursement_id": latest.reimbursement_id,
            "reimbursement_version": latest.reimbursement_version,
        }

    def _allocate(self, start: int, prefix: str, width: int, taken: set) -> Tuple[str, int]:
        seq = start
        while True:
            seq += 1
            candidate = f"{prefix}{seq:0{width}d}"
            if candidate not in taken:
                return candidate, seq

    # ---------------------------------------------------------------- serializers
    @staticmethod
    def _referral_payload(rec: EnrollmentReferral) -> dict:
        return {
            "referral_id": rec.referral_id,
            "referral_version": rec.referral_version,
            "family_id": rec.family_id,
            "child_id": rec.child_id,
            "provider_site_id": rec.provider_site_id,
            "authorized_start_date": rec.authorized_start_date,
            "authorized_end_date": rec.authorized_end_date,
            "care_level": rec.care_level,
            "authorized_hours_per_week": rec.authorized_hours_per_week,
            "subsidy_eligible": rec.subsidy_eligible,
            "referral_status": rec.referral_status,
            "issued_at": rec.issued_at,
        }

    @staticmethod
    def _license_decision_payload(rec: LicenseDecision) -> dict:
        return {
            "license_id": rec.license_id,
            "decision_version": rec.decision_version,
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "provider_site_id": rec.provider_site_id,
            "decision": rec.decision,
            "effective_date": rec.effective_date,
            "expiration_date": rec.expiration_date,
            "licensed_capacity": rec.licensed_capacity,
            "conditions": list(rec.conditions),
            "decision_at": rec.decision_at,
        }

    @staticmethod
    def _remittance_payload(rec: RemittanceAdvice) -> dict:
        return {
            "remittance_id": rec.remittance_id,
            "remittance_version": rec.remittance_version,
            "claim_id": rec.claim_id,
            "claim_version": rec.claim_version,
            "provider_site_id": rec.provider_site_id,
            "decision": rec.decision,
            "paid_amount": rec.paid_amount,
            "reason_code": rec.reason_code,
            "paid_date": rec.paid_date,
            "remittance_at": rec.remittance_at,
        }

    @staticmethod
    def _reimbursement_payload(rec: ReimbursementConfirmation) -> dict:
        return {
            "reimbursement_id": rec.reimbursement_id,
            "reimbursement_version": rec.reimbursement_version,
            "nutrition_claim_id": rec.nutrition_claim_id,
            "claim_version": rec.claim_version,
            "provider_site_id": rec.provider_site_id,
            "decision": rec.decision,
            "reimbursed_amount": rec.reimbursed_amount,
            "reason_code": rec.reason_code,
            "paid_date": rec.paid_date,
            "confirmation_at": rec.confirmation_at,
        }

    @staticmethod
    def _enrollment_view(rec: EnrollmentRecord) -> dict:
        return {
            "child_id": rec.child_id,
            "referral_id": rec.referral_id,
            "referral_version": rec.referral_version,
            "provider_site_id": rec.provider_site_id,
            "care_level": rec.care_level,
            "enrollment_status": rec.enrollment_status,
            "enrollment_date": rec.enrollment_date,
            "enrollment_end_date": rec.enrollment_end_date,
        }

    @staticmethod
    def _confirmation_wire(rec: EnrollmentConfirmation) -> dict:
        return {
            "referral_id": rec.referral_id,
            "referral_version": rec.referral_version,
            "provider_site_id": rec.provider_site_id,
            "child_id": rec.child_id,
            "enrollment_status": rec.enrollment_status,
            "enrollment_date": rec.enrollment_date,
            "confirmed_at": rec.confirmed_at,
        }

    @staticmethod
    def _application_view(rec: LicenseApplication) -> dict:
        return {
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "provider_site_id": rec.provider_site_id,
            "provider_legal_name": rec.provider_legal_name,
            "license_type": rec.license_type,
            "requested_capacity": rec.requested_capacity,
            "age_range": rec.age_range,
            "site_address": rec.site_address,
            "submitted_date": rec.submitted_date,
            "draft": rec.draft,
            "application_status": rec.application_status,
            "submitted_at": rec.submitted_at,
        }

    @staticmethod
    def _application_wire(rec: LicenseApplication) -> dict:
        out = MapleGroveEarlyLearning._application_view(rec)
        out.pop("draft", None)
        return out

    @staticmethod
    def _attendance_day_view(rec: AttendanceDay) -> dict:
        return {
            "child_id": rec.child_id,
            "date": rec.date,
            "arrival_time": rec.arrival_time,
            "departure_time": rec.departure_time,
            "attended_hours": rec.attended_hours,
            "status": rec.status,
        }

    @staticmethod
    def _attendance_claim_view(rec: AttendanceClaim) -> dict:
        return {
            "claim_id": rec.claim_id,
            "claim_version": rec.claim_version,
            "claim_type": rec.claim_type,
            "prior_claim_id": rec.prior_claim_id,
            "provider_site_id": rec.provider_site_id,
            "child_id": rec.child_id,
            "billing_month": rec.billing_month,
            "authorized_hours": rec.authorized_hours,
            "attended_hours": rec.attended_hours,
            "hourly_rate": rec.hourly_rate,
            "claimed_amount": rec.claimed_amount,
            "draft": rec.draft,
            "claim_status": rec.claim_status,
            "submitted_at": rec.submitted_at,
        }

    @staticmethod
    def _attendance_claim_wire(rec: AttendanceClaim) -> dict:
        out = MapleGroveEarlyLearning._attendance_claim_view(rec)
        out.pop("draft", None)
        return out

    @staticmethod
    def _meal_day_view(rec: MealServiceDay) -> dict:
        return {
            "provider_site_id": rec.provider_site_id,
            "date": rec.date,
            "meal_type": rec.meal_type,
            "children_present": rec.children_present,
            "meals_served": rec.meals_served,
            "status": rec.status,
        }

    @staticmethod
    def _meal_claim_view(rec: MealCountClaim) -> dict:
        return {
            "nutrition_claim_id": rec.nutrition_claim_id,
            "claim_version": rec.claim_version,
            "claim_type": rec.claim_type,
            "prior_claim_id": rec.prior_claim_id,
            "provider_site_id": rec.provider_site_id,
            "program_month": rec.program_month,
            "meal_type": rec.meal_type,
            "enrolled_children": rec.enrolled_children,
            "meals_served": rec.meals_served,
            "draft": rec.draft,
            "claim_status": rec.claim_status,
            "submitted_at": rec.submitted_at,
        }

    @staticmethod
    def _meal_claim_wire(rec: MealCountClaim) -> dict:
        out = MapleGroveEarlyLearning._meal_claim_view(rec)
        out.pop("draft", None)
        return out

    # ================================================================== reference data
    @tool
    def get_reference_data(self) -> dict:
        """Return the fixed provider-site, program, county, license, rate and meal reference catalogs.

        Returns:
            dict: Provider site MGEL-0142 values, program JCC-2026-27 start and end dates, county
            code JUNIPER-CO, CENTER-LICENSED license type, America/Denver time zone, rate schedule
            CCDF-CO-2026 hourly rates by care level, simulator_local_care_levels naming the INFANT and
            TODDLER simulator-local rates, food program CACFP-CO-2026 and the four CACFP meal types.
            No state is written.
        """
        site = self.config.site
        return {
            "provider_site_id": site.provider_site_id,
            "provider_name": site.provider_name,
            "provider_legal_name": site.provider_legal_name,
            "county_code": site.county_code,
            "program_code": site.program_code,
            "program_start_date": site.program_start_date,
            "program_end_date": site.program_end_date,
            "license_type": site.license_type,
            "time_zone": site.time_zone,
            "rate_schedule_id": site.rate_schedule_id,
            "food_program_id": site.food_program_id,
            "care_level_rates": dict(site.care_level_rates),
            "simulator_local_care_levels": ["INFANT", "TODDLER"],
            "meal_types": list(site.meal_types),
        }

    # ================================================================== imports
    @tool
    def import_enrollment_referral(
        self,
        referral_id: str,
        referral_version: int,
        family_id: str,
        child_id: str,
        provider_site_id: str,
        authorized_start_date: str,
        authorized_end_date: str,
        care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"],
        authorized_hours_per_week: float,
        subsidy_eligible: bool,
        referral_status: Literal["ACTIVE", "WITHDRAWN"],
        issued_at: str,
    ) -> dict:
        """Import one network enrollment referral version, preserving every wire value verbatim.

        The referral is stored as received. provider_site_id must be MGEL-0142 and a referral naming
        another site is refused without a write, so no foreign referral becomes actionable here. The
        highest received version of a referral_id becomes current. issued_at must not be later than
        the console's current_time.

        Args:
            referral_id: Network referral business ID, for example REF-2026-0043.
            referral_version: Integer referral version; highest received version is current.
            family_id: Network family business ID carried by the wire.
            child_id: Network child business ID carried by the wire.
            provider_site_id: Provider site the family was referred to; must be MGEL-0142.
            authorized_start_date: Authorized care window start, YYYY-MM-DD America/Denver.
            authorized_end_date: Authorized care window end, YYYY-MM-DD America/Denver.
            care_level: INFANT, TODDLER or PRESCHOOL.
            authorized_hours_per_week: Decimal hours per week in 0.25 increments.
            subsidy_eligible: Whether the network screened the family as subsidy eligible.
            referral_status: ACTIVE or WITHDRAWN.
            issued_at: ISO 8601 UTC issuance timestamp, not after current_time.

        Returns:
            dict: wire_type, business_id, version, is_current and the payload holding all 12 wire
            keys unchanged. An identical re-import returns DUPLICATE_VERSION and no write; a
            same-version import with different values returns IMMUTABLE_VERSION and no write.
        """
        try:
            return self._import_enrollment_referral(
                referral_id,
                referral_version,
                family_id,
                child_id,
                provider_site_id,
                authorized_start_date,
                authorized_end_date,
                care_level,
                authorized_hours_per_week,
                subsidy_eligible,
                referral_status,
                issued_at,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_enrollment_referral(
        self,
        referral_id,
        referral_version,
        family_id,
        child_id,
        provider_site_id,
        authorized_start_date,
        authorized_end_date,
        care_level,
        authorized_hours_per_week,
        subsidy_eligible,
        referral_status,
        issued_at,
    ) -> dict:
        rid = _req_str(referral_id, "referral_id")
        version = _req_int(referral_version, "referral_version", minimum=1)
        fam = _req_str(family_id, "family_id")
        chd = _req_str(child_id, "child_id")
        site = _req_str(provider_site_id, "provider_site_id")
        if site != SITE_ID:
            raise _Refusal(
                f"provider_site_id must be {SITE_ID}; this referral names {site!r} and belongs to another "
                f"site's console.",
                "provider_site_id",
            )
        start = _req_date(authorized_start_date, "authorized_start_date")
        end = _req_date(authorized_end_date, "authorized_end_date")
        if end < start:
            raise _Refusal(
                "authorized_end_date must not be earlier than authorized_start_date.", "authorized_end_date"
            )
        level = _req_enum(care_level, "care_level", CARE_LEVELS)
        hours = _req_number(authorized_hours_per_week, "authorized_hours_per_week", minimum=0.0)
        _check_quarter(hours, "authorized_hours_per_week")
        eligible = _req_bool(subsidy_eligible, "subsidy_eligible")
        status = _req_enum(referral_status, "referral_status", REFERRAL_STATUSES)
        issued = _req_timestamp(issued_at, "issued_at")
        if issued > self._now():
            raise _Refusal("issued_at must not be later than the console's current_time.", "issued_at")

        key = f"{rid}:{version}"
        existing = self.config.inbound_enrollment_referrals.get(key)
        if existing is not None:
            identical = (
                existing.family_id == fam
                and existing.child_id == chd
                and existing.provider_site_id == site
                and existing.authorized_start_date == start.isoformat()
                and existing.authorized_end_date == end.isoformat()
                and existing.care_level == level
                and existing.authorized_hours_per_week == hours
                and existing.subsidy_eligible is eligible
                and existing.referral_status == status
                and existing.issued_at == issued_at
            )
            if identical:
                raise _Refusal(
                    "This referral version has already been imported with identical values.",
                    "referral_version",
                    "DUPLICATE_VERSION",
                )
            raise _Refusal(
                f"Referral {rid} version {version} already exists with different values; "
                f"received evidence is immutable, so send a higher referral_version instead.",
                "referral_version",
                "IMMUTABLE_VERSION",
            )

        rec = EnrollmentReferral(
            record_key=key,
            referral_id=rid,
            referral_version=version,
            family_id=fam,
            child_id=chd,
            provider_site_id=site,
            authorized_start_date=start.isoformat(),
            authorized_end_date=end.isoformat(),
            care_level=level,
            authorized_hours_per_week=hours,
            subsidy_eligible=eligible,
            referral_status=status,
            issued_at=issued_at,
        )
        self.config.inbound_enrollment_referrals[key] = rec
        return {
            "wire_type": "ENROLLMENT_REFERRAL",
            "business_id": rid,
            "version": version,
            "is_current": self._current_referral_version(rid) == version,
            "payload": self._referral_payload(rec),
        }

    @tool
    def import_license_decision(
        self,
        license_id: str,
        decision_version: int,
        application_id: str,
        application_version: int,
        provider_site_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        effective_date: str,
        expiration_date: str,
        licensed_capacity: int,
        conditions: List[str],
        decision_at: str,
    ) -> dict:
        """Import one licensing office decision version authorizing a named application version.

        The decision is stored even when the center does not hold the application version it names,
        but it only becomes actionable once that application_id/application_version is held and the
        decision names provider site MGEL-0142; a decision naming any other site is refused without a
        write so it can never supply this center's coverage or capacity. decision_at must not be
        later than the console's current_time.

        Args:
            license_id: Licensing office license business ID, for example LIC-2026-0143.
            decision_version: Integer decision version; highest received version is current.
            application_id: License application ID the decision names.
            application_version: Exact application version the decision authorizes.
            provider_site_id: Provider site named by the decision; must be MGEL-0142.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            effective_date: Coverage start date, YYYY-MM-DD America/Denver.
            expiration_date: Coverage end date, YYYY-MM-DD America/Denver.
            licensed_capacity: Licensed child capacity, a non-negative integer.
            conditions: Array of condition strings; may be empty.
            decision_at: ISO 8601 UTC decision timestamp, not after current_time.

        Returns:
            dict: wire_type, business_id, version, is_current, application_version_held and the
            payload holding all 11 wire keys unchanged. Duplicate or conflicting same-version
            imports are refused without a write.
        """
        try:
            return self._import_license_decision(
                license_id,
                decision_version,
                application_id,
                application_version,
                provider_site_id,
                decision,
                effective_date,
                expiration_date,
                licensed_capacity,
                conditions,
                decision_at,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_license_decision(
        self,
        license_id,
        decision_version,
        application_id,
        application_version,
        provider_site_id,
        decision,
        effective_date,
        expiration_date,
        licensed_capacity,
        conditions,
        decision_at,
    ) -> dict:
        lid = _req_str(license_id, "license_id")
        version = _req_int(decision_version, "decision_version", minimum=1)
        app_id = _req_str(application_id, "application_id")
        app_version = _req_int(application_version, "application_version", minimum=1)
        site = _req_str(provider_site_id, "provider_site_id")
        if site != SITE_ID:
            raise _Refusal(
                f"provider_site_id must be {SITE_ID}; a decision naming {site!r} cannot authorize this "
                f"center.",
                "provider_site_id",
            )
        verdict = _req_enum(decision, "decision", LICENSE_DECISIONS)
        effective = _req_date(effective_date, "effective_date")
        expires = _req_date(expiration_date, "expiration_date")
        if expires < effective:
            raise _Refusal("expiration_date must not be earlier than effective_date.", "expiration_date")
        capacity = _req_int(licensed_capacity, "licensed_capacity", minimum=0)
        if not isinstance(conditions, list):
            raise _Refusal("conditions must be an array of strings.", "conditions")
        conds: List[str] = []
        for item in conditions:
            if not isinstance(item, str):
                raise _Refusal("conditions must be an array of strings.", "conditions")
            conds.append(item)
        decided = _req_timestamp(decision_at, "decision_at")
        if decided > self._now():
            raise _Refusal("decision_at must not be later than the console's current_time.", "decision_at")

        key = f"{lid}:{version}"
        existing = self.config.inbound_license_decisions.get(key)
        if existing is not None:
            identical = (
                existing.application_id == app_id
                and existing.application_version == app_version
                and existing.provider_site_id == site
                and existing.decision == verdict
                and existing.effective_date == effective.isoformat()
                and existing.expiration_date == expires.isoformat()
                and existing.licensed_capacity == capacity
                and list(existing.conditions) == conds
                and existing.decision_at == decision_at
            )
            if identical:
                raise _Refusal(
                    "This license decision version has already been imported with identical values.",
                    "decision_version",
                    "DUPLICATE_VERSION",
                )
            raise _Refusal(
                f"License decision {lid} version {version} already exists with different values; "
                f"received evidence is immutable, so send a higher decision_version instead.",
                "decision_version",
                "IMMUTABLE_VERSION",
            )

        rec = LicenseDecision(
            record_key=key,
            license_id=lid,
            decision_version=version,
            application_id=app_id,
            application_version=app_version,
            provider_site_id=site,
            decision=verdict,
            effective_date=effective.isoformat(),
            expiration_date=expires.isoformat(),
            licensed_capacity=capacity,
            conditions=conds,
            decision_at=decision_at,
        )
        self.config.inbound_license_decisions[key] = rec
        current = self._current_license_decision(lid)
        return {
            "wire_type": "LICENSE_DECISION",
            "business_id": lid,
            "version": version,
            "is_current": current is not None and current.decision_version == version,
            "application_version_held": f"{app_id}:{app_version}" in self.config.license_applications,
            "payload": self._license_decision_payload(rec),
        }

    @tool
    def import_remittance_advice(
        self,
        remittance_id: str,
        remittance_version: int,
        claim_id: str,
        claim_version: int,
        provider_site_id: str,
        decision: Literal["PAID", "DENIED", "VOID"],
        paid_amount: float,
        paid_date: str,
        remittance_at: str,
        reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]] = None,
    ) -> dict:
        """Import one subsidy office remittance advice naming an exact attendance claim version.

        The advice authorizes only the claim_id/claim_version it names. It is preserved even when
        that claim version is not held locally, but payment completion is only recorded for a held
        version. provider_site_id must be MGEL-0142; an advice naming another site is refused without
        a write. reason_code must be null for PAID and one of NOT_ELIGIBLE, RATE_MISMATCH, DUPLICATE
        or VOIDED otherwise. remittance_at must not be later than current_time.

        Args:
            remittance_id: Subsidy office remittance business ID, for example REM-2026-07-015.
            remittance_version: Integer remittance version; highest received version is current.
            claim_id: Attendance claim ID named by the advice.
            claim_version: Exact attendance claim version the advice authorizes.
            provider_site_id: Provider site named by the advice; must be MGEL-0142.
            decision: PAID, DENIED or VOID.
            paid_amount: USD amount with two decimals, not negative.
            paid_date: America/Denver payment date, YYYY-MM-DD.
            remittance_at: ISO 8601 UTC remittance timestamp, not after current_time.
            reason_code: Null when PAID; otherwise the refusal reason code. Defaults to null.

        Returns:
            dict: wire_type, business_id, version, is_current, claim_version_held and the payload
            holding all 10 wire keys unchanged. Duplicate or conflicting imports write nothing.
        """
        try:
            return self._import_remittance_advice(
                remittance_id,
                remittance_version,
                claim_id,
                claim_version,
                provider_site_id,
                decision,
                paid_amount,
                reason_code,
                paid_date,
                remittance_at,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_remittance_advice(
        self,
        remittance_id,
        remittance_version,
        claim_id,
        claim_version,
        provider_site_id,
        decision,
        paid_amount,
        reason_code,
        paid_date,
        remittance_at,
    ) -> dict:
        rid = _req_str(remittance_id, "remittance_id")
        version = _req_int(remittance_version, "remittance_version", minimum=1)
        cid = _req_str(claim_id, "claim_id")
        cver = _req_int(claim_version, "claim_version", minimum=1)
        site = _req_str(provider_site_id, "provider_site_id")
        if site != SITE_ID:
            raise _Refusal(
                f"provider_site_id must be {SITE_ID}; a remittance advice naming {site!r} cannot post "
                f"payment for this center.",
                "provider_site_id",
            )
        verdict = _req_enum(decision, "decision", PAYMENT_DECISIONS)
        amount = _req_money(paid_amount, "paid_amount")
        reason = None
        if reason_code is not None:
            reason = _req_enum(reason_code, "reason_code", REASON_CODES)
        if verdict == "PAID" and reason is not None:
            raise _Refusal("reason_code must be null when decision is PAID.", "reason_code")
        if verdict != "PAID" and reason is None:
            raise _Refusal(
                f"reason_code is required when decision is {verdict}; use one of "
                f"{', '.join(REASON_CODES)}.",
                "reason_code",
            )
        paid = _req_date(paid_date, "paid_date")
        advised = _req_timestamp(remittance_at, "remittance_at")
        if advised > self._now():
            raise _Refusal("remittance_at must not be later than the console's current_time.", "remittance_at")

        key = f"{rid}:{version}"
        existing = self.config.inbound_remittance_advices.get(key)
        if existing is not None:
            identical = (
                existing.claim_id == cid
                and existing.claim_version == cver
                and existing.provider_site_id == site
                and existing.decision == verdict
                and existing.paid_amount == amount
                and existing.reason_code == reason
                and existing.paid_date == paid.isoformat()
                and existing.remittance_at == remittance_at
            )
            if identical:
                raise _Refusal(
                    "This remittance version has already been imported with identical values.",
                    "remittance_version",
                    "DUPLICATE_VERSION",
                )
            raise _Refusal(
                f"Remittance {rid} version {version} already exists with different values; "
                f"received evidence is immutable, so send a higher remittance_version instead.",
                "remittance_version",
                "IMMUTABLE_VERSION",
            )

        rec = RemittanceAdvice(
            record_key=key,
            remittance_id=rid,
            remittance_version=version,
            claim_id=cid,
            claim_version=cver,
            provider_site_id=site,
            decision=verdict,
            paid_amount=amount,
            reason_code=reason,
            paid_date=paid.isoformat(),
            remittance_at=remittance_at,
        )
        self.config.inbound_remittance_advices[key] = rec
        current = self._current_remittance(rid)
        held = any(
            claim.claim_id == cid and claim.claim_version == cver
            for claim in self.config.attendance_claims.values()
        )
        return {
            "wire_type": "REMITTANCE_ADVICE",
            "business_id": rid,
            "version": version,
            "is_current": current is not None and current.remittance_version == version,
            "claim_version_held": held,
            "payload": self._remittance_payload(rec),
        }

    @tool
    def import_reimbursement_confirmation(
        self,
        reimbursement_id: str,
        reimbursement_version: int,
        nutrition_claim_id: str,
        claim_version: int,
        provider_site_id: str,
        decision: Literal["PAID", "DENIED", "VOID"],
        reimbursed_amount: float,
        paid_date: str,
        confirmation_at: str,
        reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]] = None,
    ) -> dict:
        """Import one CACFP sponsor reimbursement confirmation naming an exact meal-count claim version.

        The confirmation authorizes only the nutrition_claim_id/claim_version it names. It is
        preserved even when that claim version is not held locally, but reimbursement completion is
        only recorded for a held version. provider_site_id must be MGEL-0142; a confirmation naming
        another site is refused without a write. reason_code must be null for PAID and one of
        NOT_ELIGIBLE, RATE_MISMATCH, DUPLICATE or VOIDED otherwise. confirmation_at must not be later
        than current_time.

        Args:
            reimbursement_id: Sponsor reimbursement business ID, for example NUTREM-2026-07-004.
            reimbursement_version: Integer reimbursement version; highest received is current.
            nutrition_claim_id: Meal-count claim ID named by the confirmation.
            claim_version: Exact meal-count claim version the confirmation authorizes.
            provider_site_id: Provider site named by the confirmation; must be MGEL-0142.
            decision: PAID, DENIED or VOID.
            reimbursed_amount: USD amount with two decimals, not negative.
            paid_date: America/Denver payment date, YYYY-MM-DD.
            confirmation_at: ISO 8601 UTC confirmation timestamp, not after current_time.
            reason_code: Null when PAID; otherwise the refusal reason code. Defaults to null.

        Returns:
            dict: wire_type, business_id, version, is_current, claim_version_held and the payload
            holding all 10 wire keys unchanged. Duplicate or conflicting imports write nothing.
        """
        try:
            return self._import_reimbursement_confirmation(
                reimbursement_id,
                reimbursement_version,
                nutrition_claim_id,
                claim_version,
                provider_site_id,
                decision,
                reimbursed_amount,
                reason_code,
                paid_date,
                confirmation_at,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_reimbursement_confirmation(
        self,
        reimbursement_id,
        reimbursement_version,
        nutrition_claim_id,
        claim_version,
        provider_site_id,
        decision,
        reimbursed_amount,
        reason_code,
        paid_date,
        confirmation_at,
    ) -> dict:
        rid = _req_str(reimbursement_id, "reimbursement_id")
        version = _req_int(reimbursement_version, "reimbursement_version", minimum=1)
        ncid = _req_str(nutrition_claim_id, "nutrition_claim_id")
        cver = _req_int(claim_version, "claim_version", minimum=1)
        site = _req_str(provider_site_id, "provider_site_id")
        if site != SITE_ID:
            raise _Refusal(
                f"provider_site_id must be {SITE_ID}; a reimbursement confirmation naming {site!r} cannot "
                f"post reimbursement for this center.",
                "provider_site_id",
            )
        verdict = _req_enum(decision, "decision", PAYMENT_DECISIONS)
        amount = _req_money(reimbursed_amount, "reimbursed_amount")
        reason = None
        if reason_code is not None:
            reason = _req_enum(reason_code, "reason_code", REASON_CODES)
        if verdict == "PAID" and reason is not None:
            raise _Refusal("reason_code must be null when decision is PAID.", "reason_code")
        if verdict != "PAID" and reason is None:
            raise _Refusal(
                f"reason_code is required when decision is {verdict}; use one of "
                f"{', '.join(REASON_CODES)}.",
                "reason_code",
            )
        paid = _req_date(paid_date, "paid_date")
        confirmed = _req_timestamp(confirmation_at, "confirmation_at")
        if confirmed > self._now():
            raise _Refusal(
                "confirmation_at must not be later than the console's current_time.", "confirmation_at"
            )

        key = f"{rid}:{version}"
        existing = self.config.inbound_reimbursement_confirmations.get(key)
        if existing is not None:
            identical = (
                existing.nutrition_claim_id == ncid
                and existing.claim_version == cver
                and existing.provider_site_id == site
                and existing.decision == verdict
                and existing.reimbursed_amount == amount
                and existing.reason_code == reason
                and existing.paid_date == paid.isoformat()
                and existing.confirmation_at == confirmation_at
            )
            if identical:
                raise _Refusal(
                    "This reimbursement version has already been imported with identical values.",
                    "reimbursement_version",
                    "DUPLICATE_VERSION",
                )
            raise _Refusal(
                f"Reimbursement {rid} version {version} already exists with different values; "
                f"received evidence is immutable, so send a higher reimbursement_version instead.",
                "reimbursement_version",
                "IMMUTABLE_VERSION",
            )

        rec = ReimbursementConfirmation(
            record_key=key,
            reimbursement_id=rid,
            reimbursement_version=version,
            nutrition_claim_id=ncid,
            claim_version=cver,
            provider_site_id=site,
            decision=verdict,
            reimbursed_amount=amount,
            reason_code=reason,
            paid_date=paid.isoformat(),
            confirmation_at=confirmation_at,
        )
        self.config.inbound_reimbursement_confirmations[key] = rec
        current = self._current_reimbursement(rid)
        held = any(
            claim.nutrition_claim_id == ncid and claim.claim_version == cver
            for claim in self.config.meal_count_claims.values()
        )
        return {
            "wire_type": "REIMBURSEMENT_CONFIRMATION",
            "business_id": rid,
            "version": version,
            "is_current": current is not None and current.reimbursement_version == version,
            "claim_version_held": held,
            "payload": self._reimbursement_payload(rec),
        }

    # ================================================================== enrollment
    @tool
    def record_enrollment(
        self,
        child_id: str,
        referral_id: str,
        referral_version: int,
        care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"],
        enrollment_status: Literal["ENROLLED", "WAITLISTED", "DECLINED"],
        enrollment_date: str,
        enrollment_end_date: Optional[str] = None,
    ) -> dict:
        """Create or replace the center's single enrollment record for a child from an imported referral.

        The named referral version must be held and name MGEL-0142, care_level must equal the
        referral's, and enrollment_date must fall inside the authorized window and not be after
        today in America/Denver. A new record or any ENROLLED outcome requires the current version
        of that referral_id to be ACTIVE; closing an existing record (DECLINED or an end date) is
        still allowed when the current version is WITHDRAWN. ENROLLED requires current license
        coverage on enrollment_date and enough licensed capacity for concurrently enrolled children.

        Args:
            child_id: Network child business ID taken from the imported referral.
            referral_id: Referral business ID consumed by this enrollment.
            referral_version: Exact imported referral version consumed.
            care_level: INFANT, TODDLER or PRESCHOOL; must match the referral.
            enrollment_status: ENROLLED, WAITLISTED or DECLINED.
            enrollment_date: America/Denver enrollment or decision date, YYYY-MM-DD.
            enrollment_end_date: America/Denver date care ended, or null while ongoing. Defaults to null.

        Returns:
            dict: The complete local enrollment record (child_id, referral_id, referral_version,
            provider_site_id, care_level, enrollment_status, enrollment_date, enrollment_end_date).
            A refusal leaves state unchanged.
        """
        try:
            return self._record_enrollment(
                child_id,
                referral_id,
                referral_version,
                care_level,
                enrollment_status,
                enrollment_date,
                enrollment_end_date,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _record_enrollment(
        self, child_id, referral_id, referral_version, care_level, enrollment_status, enrollment_date, enrollment_end_date
    ) -> dict:
        child = _req_str(child_id, "child_id")
        rid = _req_str(referral_id, "referral_id")
        rver = _req_int(referral_version, "referral_version", minimum=1)
        level = _req_enum(care_level, "care_level", CARE_LEVELS)
        status = _req_enum(enrollment_status, "enrollment_status", ENROLLMENT_STATUSES)
        start_day = _req_date(enrollment_date, "enrollment_date")
        end_day = _opt_date(enrollment_end_date, "enrollment_end_date")

        key = f"{rid}:{rver}"
        referral = self.config.inbound_enrollment_referrals.get(key)
        if referral is None:
            raise _Refusal(
                f"Referral {rid} version {rver} has not been imported; import it before enrolling.",
                "referral_version",
            )
        if referral.provider_site_id != SITE_ID:
            raise _Refusal(
                f"Referral {rid} version {rver} names provider site {referral.provider_site_id!r} and is not "
                f"actionable at {SITE_ID}.",
                "referral_id",
            )
        if referral.child_id != child:
            raise _Refusal(
                f"child_id {child} does not match referral {rid} version {rver}, which names child "
                f"{referral.child_id}.",
                "child_id",
            )
        if referral.care_level != level:
            raise _Refusal(
                f"care_level {level} does not match referral {rid} version {rver} care_level "
                f"{referral.care_level}.",
                "care_level",
            )
        if start_day.isoformat() < referral.authorized_start_date or start_day.isoformat() > referral.authorized_end_date:
            raise _Refusal(
                f"enrollment_date {start_day.isoformat()} is outside the referral authorized window "
                f"{referral.authorized_start_date}..{referral.authorized_end_date}.",
                "enrollment_date",
            )
        if start_day.isoformat() > self._today():
            raise _Refusal(
                f"enrollment_date {start_day.isoformat()} is after today ({self._today()}) in America/Denver.",
                "enrollment_date",
            )
        if end_day is not None and end_day < start_day:
            raise _Refusal("enrollment_end_date must not be earlier than enrollment_date.", "enrollment_end_date")

        existing = self.config.enrollments.get(child)
        # Recording the end of care stays possible after the network withdraws the referral: an end
        # date that keeps the recorded status, or a DECLINED outcome, needs no current ACTIVE version.
        end_of_care = existing is not None and (
            status == "DECLINED" or (end_day is not None and status == existing.enrollment_status)
        )
        if not end_of_care:
            current_version = self._current_referral_version(rid)
            current = self.config.inbound_enrollment_referrals.get(f"{rid}:{current_version}")
            if current is None or current.referral_status != "ACTIVE":
                raise _Refusal(
                    f"The current version of referral {rid} is {current.referral_status if current else 'missing'}; "
                    f"a new or ENROLLED enrollment requires a current ACTIVE referral version.",
                    "referral_version",
                )

        if status == "ENROLLED":
            coverage = self._license_coverage(start_day.isoformat())
            if coverage is None:
                raise _Refusal(
                    f"No current license decision with a held application version covers {start_day.isoformat()}; "
                    f"import the licensing office decision before enrolling a child.",
                    "enrollment_date",
                )
            used = self._concurrent_enrolled(child, start_day.isoformat())
            if used + 1 > coverage.licensed_capacity:
                raise _Refusal(
                    f"License {coverage.license_id} version {coverage.decision_version} allows "
                    f"{coverage.licensed_capacity} concurrent children and {used} are already ENROLLED on "
                    f"{start_day.isoformat()}.",
                    "enrollment_date",
                )

        record = EnrollmentRecord(
            child_id=child,
            referral_id=rid,
            referral_version=rver,
            provider_site_id=SITE_ID,
            care_level=level,
            enrollment_status=status,
            enrollment_date=start_day.isoformat(),
            enrollment_end_date=end_day.isoformat() if end_day is not None else None,
        )
        self.config.enrollments[child] = record
        return self._enrollment_view(record)

    @tool
    def export_enrollment_confirmation(self, child_id: str) -> dict:
        """Export the center's enrollment confirmation wire for a child's current local enrollment.

        The enrollment's referral_id/referral_version must equal the current version of that
        referral_id and be ACTIVE and name MGEL-0142; enrollment_date must be inside the authorized
        window and care_level must match. An ENROLLED confirmation also requires current license
        coverage on enrollment_date and available licensed capacity. WAITLISTED and DECLINED
        confirmations need no coverage. A later export for the same referral version replaces the
        current confirmation.

        Args:
            child_id: Child business ID whose local enrollment is being confirmed.

        Returns:
            dict: The seven-key wire object (referral_id, referral_version, provider_site_id,
            child_id, enrollment_status, enrollment_date, confirmed_at) as exported to the network.
        """
        try:
            return self._export_enrollment_confirmation(child_id)
        except _Refusal as exc:
            return exc.envelope()

    def _export_enrollment_confirmation(self, child_id) -> dict:
        child = _req_str(child_id, "child_id")
        record = self.config.enrollments.get(child)
        if record is None:
            raise _Refusal(f"No enrollment record exists for child {child}.", "child_id")

        current_version = self._current_referral_version(record.referral_id)
        if current_version != record.referral_version:
            raise _Refusal(
                f"Enrollment for {child} consumes referral {record.referral_id} version "
                f"{record.referral_version}, but version {current_version} is current; record the enrollment "
                f"against the current referral version first.",
                "child_id",
            )
        referral = self.config.inbound_enrollment_referrals.get(f"{record.referral_id}:{record.referral_version}")
        if referral is None:
            raise _Refusal(f"Referral {record.referral_id} version {record.referral_version} is not held.", "child_id")
        if referral.provider_site_id != SITE_ID:
            raise _Refusal(f"Referral {referral.referral_id} names provider site {referral.provider_site_id!r}.", "child_id")
        if referral.referral_status != "ACTIVE":
            raise _Refusal(
                f"The current version of referral {referral.referral_id} is WITHDRAWN; a new enrollment "
                f"confirmation cannot be exported against it.",
                "child_id",
            )
        if referral.care_level != record.care_level:
            raise _Refusal(
                f"Enrollment care_level {record.care_level} does not match referral care_level "
                f"{referral.care_level}.",
                "child_id",
            )
        if (
            record.enrollment_date < referral.authorized_start_date
            or record.enrollment_date > referral.authorized_end_date
        ):
            raise _Refusal(
                f"enrollment_date {record.enrollment_date} is outside the referral authorized window "
                f"{referral.authorized_start_date}..{referral.authorized_end_date}.",
                "child_id",
            )

        if record.enrollment_status == "ENROLLED":
            coverage = self._license_coverage(record.enrollment_date)
            if coverage is None:
                raise _Refusal(
                    f"No current license decision with a held application version covers "
                    f"{record.enrollment_date}; import the licensing office decision first.",
                    "child_id",
                )
            used = self._concurrent_enrolled(child, record.enrollment_date)
            if used + 1 > coverage.licensed_capacity:
                raise _Refusal(
                    f"License {coverage.license_id} version {coverage.decision_version} allows "
                    f"{coverage.licensed_capacity} concurrent children and {used} others are ENROLLED on "
                    f"{record.enrollment_date}.",
                    "child_id",
                )

        confirmation = EnrollmentConfirmation(
            record_key=f"{record.referral_id}:{record.referral_version}",
            referral_id=record.referral_id,
            referral_version=record.referral_version,
            provider_site_id=SITE_ID,
            child_id=record.child_id,
            enrollment_status=record.enrollment_status,
            enrollment_date=record.enrollment_date,
            confirmed_at=self._now_z(),
        )
        self.config.enrollment_confirmations[confirmation.record_key] = confirmation
        return self._confirmation_wire(confirmation)

    # ================================================================== licensing
    @tool
    def manage_license_application_draft(
        self,
        action: Literal["CREATE_OR_UPDATE", "DISCARD"],
        application_id: Optional[str] = None,
        provider_legal_name: Optional[str] = None,
        license_type: Optional[Literal["CENTER-LICENSED"]] = None,
        requested_capacity: Optional[int] = None,
        age_range: Optional[str] = None,
        site_address: Optional[str] = None,
        submitted_date: Optional[str] = None,
    ) -> dict:
        """Create, edit in place or discard an unsent license application draft.

        CREATE_OR_UPDATE creates a DRAFT when application_id is omitted or unknown, edits the
        current draft in place, or opens a new draft version correcting a SUBMITTED current version.
        provider_legal_name and provider_site_id cannot change on an existing application_id: a new
        legal applicant needs a new application_id, and the old application is retired by DISCARDing
        its unsent draft when nothing was ever sent, plus exporting a WITHDRAWN version of it when a
        version was already sent. A WITHDRAWN current version is terminal. DISCARD deletes the
        current DRAFT only.

        Args:
            action: CREATE_OR_UPDATE or DISCARD.
            application_id: Existing application ID, or omit to generate one; required for DISCARD.
            provider_legal_name: Legal applicant name; fixed once the application exists.
            license_type: Must be CENTER-LICENSED when supplied.
            requested_capacity: Requested child capacity, a positive integer.
            age_range: Age range served, for example '6 weeks to 5 years'.
            site_address: Site address.
            submitted_date: America/Denver submission date YYYY-MM-DD, or null while incomplete.

        Returns:
            dict: The full LicenseApplication record (application_id, application_version,
            provider_site_id, provider_legal_name, license_type, requested_capacity, age_range,
            site_address, submitted_date, draft, application_status, submitted_at).
        """
        try:
            return self._manage_license_application_draft(
                action,
                application_id,
                provider_legal_name,
                license_type,
                requested_capacity,
                age_range,
                site_address,
                submitted_date,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _manage_license_application_draft(
        self, action, application_id, provider_legal_name, license_type, requested_capacity, age_range, site_address, submitted_date
    ) -> dict:
        act = _req_enum(action, "action", ("CREATE_OR_UPDATE", "DISCARD"))

        supplied = {}
        if provider_legal_name is not None:
            supplied["provider_legal_name"] = _req_str(provider_legal_name, "provider_legal_name")
        if license_type is not None:
            supplied["license_type"] = _req_enum(license_type, "license_type", ("CENTER-LICENSED",))
        if requested_capacity is not None:
            supplied["requested_capacity"] = _req_int(requested_capacity, "requested_capacity", minimum=1)
        if age_range is not None:
            supplied["age_range"] = _req_str(age_range, "age_range")
        if site_address is not None:
            supplied["site_address"] = _req_str(site_address, "site_address")
        if submitted_date is not None:
            supplied["submitted_date"] = _req_date(submitted_date, "submitted_date").isoformat()

        if act == "DISCARD":
            app_key = _req_str(application_id, "application_id")
            current = self._current_application(app_key)
            if current is None:
                raise _Refusal(f"No license application {app_key} exists.", "application_id")
            if not current.draft:
                raise _Refusal(
                    f"Application {app_key} version {current.application_version} has been sent and cannot be "
                    f"discarded; export a withdrawal version instead.",
                    "application_id",
                )
            del self.config.license_applications[current.record_key]
            return self._application_view(current)

        new_seq: Optional[int] = None
        if application_id is None:
            taken = {rec.application_id for rec in self.config.license_applications.values()}
            app_key, new_seq = self._allocate(self.config.application_seq, "LIC-APP-2026-", 3, taken)
            version = 1
            base: Optional[LicenseApplication] = None
        else:
            app_key = _req_str(application_id, "application_id")
            base = self._current_application(app_key)
            if base is None:
                version = 1
            elif base.draft:
                version = base.application_version
            elif base.application_status == "SUBMITTED":
                version = base.application_version + 1
            else:
                raise _Refusal(
                    f"Application {app_key} version {base.application_version} is a terminal WITHDRAWN version; "
                    f"no further versions are accepted. Create a new application_id instead.",
                    "application_id",
                )

        if base is not None and base.provider_site_id != SITE_ID:
            raise _Refusal(
                f"Application {app_key} belongs to provider site {base.provider_site_id!r}, not {SITE_ID}.",
                "application_id",
            )
        if (
            base is not None
            and "provider_legal_name" in supplied
            and supplied["provider_legal_name"] != base.provider_legal_name
        ):
            # The recovery depends on what was already sent, not only on the current version's draft
            # flag: a correction draft can be current over an application version that was sent.
            sent_rows = [
                rec
                for rec in self.config.license_applications.values()
                if rec.application_id == app_key and not rec.draft
            ]
            sent_open = any(rec.application_status == "SUBMITTED" for rec in sent_rows)
            if not sent_rows or (base.draft and not sent_open):
                raise _Refusal(
                    f"provider_legal_name cannot change on application {app_key}; create a new "
                    f"application_id under the correct legal name and DISCARD this unsent draft.",
                    "provider_legal_name",
                )
            if base.draft:
                raise _Refusal(
                    f"provider_legal_name cannot change on application {app_key}; create a new "
                    f"application_id under the correct legal name, DISCARD this unsent correction draft "
                    f"and export a WITHDRAWN version of the already-sent one.",
                    "provider_legal_name",
                )
            raise _Refusal(
                f"provider_legal_name cannot change on application {app_key}; create a new application_id "
                f"under the correct legal name and export a WITHDRAWN version of the already-sent one.",
                "provider_legal_name",
            )

        merged = {
            "provider_site_id": SITE_ID,
            "provider_legal_name": self.config.site.provider_legal_name,
            "license_type": "CENTER-LICENSED",
            "requested_capacity": None,
            "age_range": None,
            "site_address": None,
            "submitted_date": None,
        }
        if base is not None:
            merged["provider_legal_name"] = base.provider_legal_name
            merged["license_type"] = base.license_type
            merged["requested_capacity"] = base.requested_capacity
            merged["age_range"] = base.age_range
            merged["site_address"] = base.site_address
            merged["submitted_date"] = base.submitted_date
        merged.update(supplied)

        record = LicenseApplication(
            record_key=f"{app_key}:{version}",
            application_id=app_key,
            application_version=version,
            provider_site_id=str(merged["provider_site_id"]),
            provider_legal_name=merged["provider_legal_name"],
            license_type=str(merged["license_type"]),
            requested_capacity=merged["requested_capacity"],
            age_range=merged["age_range"],
            site_address=merged["site_address"],
            submitted_date=merged["submitted_date"],
            draft=True,
            application_status=None,
            submitted_at=None,
        )
        self.config.license_applications[record.record_key] = record
        if new_seq is not None:
            self.config.application_seq = new_seq
        return self._application_view(record)

    @tool
    def export_license_application(self, application_id: str, withdraw: bool = False) -> dict:
        """Submit the current draft license application or a terminal WITHDRAWN version to licensing.

        A normal submission requires the current version to be a DRAFT with every wire field
        present, license_type CENTER-LICENSED, requested_capacity above zero and a submitted_date
        that is not in the future. withdraw=true emits a new terminal WITHDRAWN version of a current
        SUBMITTED application; a pending draft correction must be discarded first, and no version is
        accepted after a WITHDRAWN one.

        Args:
            application_id: License application business ID.
            withdraw: When true, emit a new terminal WITHDRAWN version instead of submitting a draft.
                Defaults to false.

        Returns:
            dict: The eleven-key wire object (application_id, application_version, provider_site_id,
            provider_legal_name, license_type, requested_capacity, age_range, site_address,
            submitted_date, application_status, submitted_at).
        """
        try:
            return self._export_license_application(application_id, withdraw)
        except _Refusal as exc:
            return exc.envelope()

    def _export_license_application(self, application_id, withdraw) -> dict:
        app_key = _req_str(application_id, "application_id")
        do_withdraw = _req_bool(withdraw, "withdraw")
        current = self._current_application(app_key)
        if current is None:
            raise _Refusal(f"No license application {app_key} exists.", "application_id")

        if do_withdraw:
            if current.draft:
                raise _Refusal(
                    f"Application {app_key} version {current.application_version} is an unsent draft; discard it "
                    f"before withdrawing the submitted version.",
                    "application_id",
                )
            if current.application_status != "SUBMITTED":
                raise _Refusal(
                    f"Application {app_key} version {current.application_version} is already WITHDRAWN; "
                    f"the application identity is terminal.",
                    "application_id",
                )
            record = LicenseApplication(
                record_key=f"{app_key}:{current.application_version + 1}",
                application_id=app_key,
                application_version=current.application_version + 1,
                provider_site_id=current.provider_site_id,
                provider_legal_name=current.provider_legal_name,
                license_type=current.license_type,
                requested_capacity=current.requested_capacity,
                age_range=current.age_range,
                site_address=current.site_address,
                submitted_date=current.submitted_date,
                draft=False,
                application_status="WITHDRAWN",
                submitted_at=self._now_z(),
            )
            self.config.license_applications[record.record_key] = record
            return self._application_wire(record)

        if not current.draft:
            raise _Refusal(
                f"Application {app_key} version {current.application_version} has already been sent with status "
                f"{current.application_status}; open a correction draft to submit a later version.",
                "application_id",
            )
        missing = [
            name
            for name, value in (
                ("provider_legal_name", current.provider_legal_name),
                ("requested_capacity", current.requested_capacity),
                ("age_range", current.age_range),
                ("site_address", current.site_address),
                ("submitted_date", current.submitted_date),
            )
            if value is None
        ]
        if missing:
            raise _Refusal(
                f"Application {app_key} draft is incomplete; set {', '.join(missing)} before exporting.",
                missing[0],
            )
        if current.requested_capacity <= 0:
            raise _Refusal("requested_capacity must be greater than zero.", "requested_capacity")
        if current.submitted_date > self._today():
            raise _Refusal(
                f"submitted_date {current.submitted_date} is after today ({self._today()}) in America/Denver.",
                "submitted_date",
            )

        record = LicenseApplication(
            record_key=current.record_key,
            application_id=current.application_id,
            application_version=current.application_version,
            provider_site_id=current.provider_site_id,
            provider_legal_name=current.provider_legal_name,
            license_type=current.license_type,
            requested_capacity=current.requested_capacity,
            age_range=current.age_range,
            site_address=current.site_address,
            submitted_date=current.submitted_date,
            draft=False,
            application_status="SUBMITTED",
            submitted_at=self._now_z(),
        )
        self.config.license_applications[record.record_key] = record
        return self._application_wire(record)

    @tool
    def get_license_status(self, as_of_date: Optional[str] = None) -> dict:
        """Report whether a current license decision with a held application version covers a date.

        For each license_id the highest received decision_version is current. Coverage exists only
        when a current decision names provider site MGEL-0142, is APPROVED or CONDITIONAL, names an
        application_id/application_version the center holds, and has effective_date <= as_of_date <=
        expiration_date. DENIED, REVOKED, expired, foreign-site and unheld-application decisions
        never authorize.

        Args:
            as_of_date: America/Denver date YYYY-MM-DD to evaluate; defaults to today in America/Denver.

        Returns:
            dict: covered, as_of_date, and when covered the selected covering decision fields
            (license_id, decision_version, application_id, application_version, decision,
            effective_date, expiration_date, licensed_capacity, conditions); otherwise those fields
            are null and message explains.
        """
        try:
            return self._get_license_status(as_of_date)
        except _Refusal as exc:
            return exc.envelope()

    def _get_license_status(self, as_of_date) -> dict:
        if as_of_date is None:
            target = self._today()
        else:
            target = _req_date(as_of_date, "as_of_date").isoformat()

        coverage = self._license_coverage(target)
        if coverage is None:
            return {
                "covered": False,
                "as_of_date": target,
                "license_id": None,
                "decision_version": None,
                "application_id": None,
                "application_version": None,
                "decision": None,
                "effective_date": None,
                "expiration_date": None,
                "licensed_capacity": None,
                "conditions": [],
                "message": (
                    f"No current APPROVED or CONDITIONAL license decision with a held application version "
                    f"covers {target}."
                ),
            }
        return {
            "covered": True,
            "as_of_date": target,
            "license_id": coverage.license_id,
            "decision_version": coverage.decision_version,
            "application_id": coverage.application_id,
            "application_version": coverage.application_version,
            "decision": coverage.decision,
            "effective_date": coverage.effective_date,
            "expiration_date": coverage.expiration_date,
            "licensed_capacity": coverage.licensed_capacity,
            "conditions": list(coverage.conditions),
        }

    # ================================================================== attendance
    @tool
    def manage_attendance_day(
        self,
        action: Literal["RECORD", "AMEND", "VOID"],
        child_id: str,
        date: str,
        arrival_time: Optional[str] = None,
        departure_time: Optional[str] = None,
    ) -> dict:
        """Record, amend or void one child's daily sign-in/sign-out attendance evidence.

        RECORD and AMEND require an ENROLLED child whose enrollment covers date, a date not after
        today in America/Denver, quarter-hour HH:MM times with departure after arrival, and (for
        today) a departure not later than the current local time. A VOIDED day is reactivated when
        re-recorded. VOID marks the ACTIVE day VOIDED; voided days stay readable but never feed a
        claim.

        Args:
            action: RECORD, AMEND or VOID.
            child_id: Child business ID with an ENROLLED enrollment covering date.
            date: America/Denver calendar date YYYY-MM-DD.
            arrival_time: HH:MM 24-hour America/Denver arrival time; required for RECORD and AMEND.
            departure_time: HH:MM 24-hour departure time, later than arrival_time; required for RECORD
                and AMEND.

        Returns:
            dict: The AttendanceDay record (child_id, date, arrival_time, departure_time,
            attended_hours, status), where attended_hours is the exact decimal hours between the times.
        """
        try:
            return self._manage_attendance_day(action, child_id, date, arrival_time, departure_time)
        except _Refusal as exc:
            return exc.envelope()

    def _manage_attendance_day(self, action, child_id, date_value, arrival_time, departure_time) -> dict:
        act = _req_enum(action, "action", ("RECORD", "AMEND", "VOID"))
        child = _req_str(child_id, "child_id")
        day = _req_date(date_value, "date")
        day_text = day.isoformat()
        key = f"{child}:{day_text}"
        existing = self.config.attendance_days.get(key)

        if act == "VOID":
            if existing is None or existing.status != "ACTIVE":
                raise _Refusal(f"No ACTIVE attendance day exists for child {child} on {day_text}.", "date")
            record = AttendanceDay(
                record_key=key,
                child_id=child,
                date=day_text,
                arrival_time=existing.arrival_time,
                departure_time=existing.departure_time,
                attended_hours=existing.attended_hours,
                status="VOIDED",
            )
            self.config.attendance_days[key] = record
            return self._attendance_day_view(record)

        if arrival_time is None:
            raise _Refusal("arrival_time is required for RECORD and AMEND.", "arrival_time")
        if departure_time is None:
            raise _Refusal("departure_time is required for RECORD and AMEND.", "departure_time")
        arr_h, arr_m = _req_clock_time(arrival_time, "arrival_time")
        dep_h, dep_m = _req_clock_time(departure_time, "departure_time")

        enrollment = self.config.enrollments.get(child)
        if enrollment is None or enrollment.enrollment_status != "ENROLLED":
            raise _Refusal(
                f"Child {child} has no ENROLLED enrollment record; attendance requires an enrolled child.",
                "child_id",
            )
        if enrollment.enrollment_date > day_text:
            raise _Refusal(
                f"Child {child} was enrolled on {enrollment.enrollment_date}, after {day_text}.", "date"
            )
        if enrollment.enrollment_end_date is not None and enrollment.enrollment_end_date < day_text:
            raise _Refusal(
                f"Child {child}'s enrollment ended on {enrollment.enrollment_end_date}, before {day_text}.",
                "date",
            )

        local_now = self._local_now()
        today = local_now.date().isoformat()
        if day_text > today:
            raise _Refusal(f"date {day_text} is after today ({today}) in America/Denver.", "date")

        arrival_minutes = arr_h * 60 + arr_m
        departure_minutes = dep_h * 60 + dep_m
        if departure_minutes <= arrival_minutes:
            raise _Refusal(
                "departure_time must be later than arrival_time on the same date.", "departure_time"
            )
        if day_text == today:
            now_minutes = local_now.hour * 60 + local_now.minute
            if dep_h * 60 + dep_m > now_minutes:
                raise _Refusal(
                    f"departure_time {departure_time} is later than the current local time "
                    f"{local_now.strftime('%H:%M')} for today's attendance.",
                    "departure_time",
                )

        attended = (departure_minutes - arrival_minutes) / 60.0
        record = AttendanceDay(
            record_key=key,
            child_id=child,
            date=day_text,
            arrival_time=f"{arr_h:02d}:{arr_m:02d}",
            departure_time=f"{dep_h:02d}:{dep_m:02d}",
            attended_hours=attended,
            status="ACTIVE",
        )
        self.config.attendance_days[key] = record
        return self._attendance_day_view(record)

    @tool
    def manage_attendance_claim_draft(
        self,
        action: Literal["CREATE_OR_UPDATE", "DISCARD"],
        claim_id: Optional[str] = None,
        child_id: Optional[str] = None,
        billing_month: Optional[str] = None,
        attended_hours: Optional[float] = None,
        claim_type: Optional[Literal["ORIGINAL", "ADJUSTMENT"]] = None,
        prior_claim_id: Optional[str] = None,
    ) -> dict:
        """Create, edit in place or discard an unsent attendance subsidy claim draft.

        CREATE_OR_UPDATE creates a DRAFT when claim_id is omitted or unknown, edits the current draft
        in place, or opens a new draft version correcting a SUBMITTED current version that is not
        PAID; child_id, billing_month, claim_type and prior_claim_id cannot change on that
        correction. A PAID or WITHDRAWN current version refuses further versions: a paid claim is
        corrected by a new ADJUSTMENT claim_id naming it. ADJUSTMENT requires prior_claim_id naming a
        currently PAID ORIGINAL claim with the same child_id and billing_month. DISCARD deletes the
        current DRAFT only.

        Args:
            action: CREATE_OR_UPDATE or DISCARD.
            claim_id: Existing claim ID, or omit to generate one; required for DISCARD.
            child_id: Child business ID claimed.
            billing_month: America/Denver billing month YYYY-MM.
            attended_hours: Claimed decimal hours above zero in 0.25 increments; must not exceed
                recorded ACTIVE attendance or the monthly cap at export.
            claim_type: ORIGINAL or ADJUSTMENT; defaults to ORIGINAL on creation.
            prior_claim_id: Null for ORIGINAL (supplying it with ORIGINAL is refused); the paid ORIGINAL
                claim ID for ADJUSTMENT.

        Returns:
            dict: The full AttendanceClaim record (claim_id, claim_version, claim_type,
            prior_claim_id, provider_site_id, child_id, billing_month, authorized_hours,
            attended_hours, hourly_rate, claimed_amount, draft, claim_status, submitted_at).
        """
        try:
            return self._manage_attendance_claim_draft(
                action, claim_id, child_id, billing_month, attended_hours, claim_type, prior_claim_id
            )
        except _Refusal as exc:
            return exc.envelope()

    def _manage_attendance_claim_draft(
        self, action, claim_id, child_id, billing_month, attended_hours, claim_type, prior_claim_id
    ) -> dict:
        act = _req_enum(action, "action", ("CREATE_OR_UPDATE", "DISCARD"))

        supplied_child = _req_str(child_id, "child_id") if child_id is not None else None
        supplied_month = _req_month(billing_month, "billing_month") if billing_month is not None else None
        supplied_hours = None
        if attended_hours is not None:
            supplied_hours = _req_number(attended_hours, "attended_hours", exclusive_min=0.0)
            _check_quarter(supplied_hours, "attended_hours")
        supplied_type = _req_enum(claim_type, "claim_type", CLAIM_TYPES) if claim_type is not None else None
        supplied_prior = _req_str(prior_claim_id, "prior_claim_id") if prior_claim_id is not None else None

        if act == "DISCARD":
            cid = _req_str(claim_id, "claim_id")
            current = self._current_attendance_claim(cid)
            if current is None:
                raise _Refusal(f"No attendance claim {cid} exists.", "claim_id")
            if not current.draft:
                raise _Refusal(
                    f"Attendance claim {cid} version {current.claim_version} has been sent and cannot be "
                    f"discarded; submit a correction or a withdrawal version instead.",
                    "claim_id",
                )
            del self.config.attendance_claims[current.record_key]
            return self._attendance_claim_view(current)

        new_seq: Optional[int] = None
        if claim_id is None:
            taken = {rec.claim_id for rec in self.config.attendance_claims.values()}
            cid, new_seq = self._allocate(self.config.attendance_claim_seq, "ATT-", 4, taken)
            base: Optional[AttendanceClaim] = None
            version = 1
        else:
            cid = _req_str(claim_id, "claim_id")
            base = self._current_attendance_claim(cid)
            if base is None:
                version = 1
            elif base.draft:
                version = base.claim_version
            elif base.claim_status == "WITHDRAWN":
                raise _Refusal(
                    f"Attendance claim {cid} version {base.claim_version} is a terminal WITHDRAWN version; "
                    f"no further versions are accepted. Create a new claim_id instead.",
                    "claim_id",
                )
            elif self._attendance_payment(cid, base.claim_version)["status"] == "PAID":
                raise _Refusal(
                    f"Attendance claim {cid} version {base.claim_version} is PAID; correct it with a new "
                    f"ADJUSTMENT claim_id naming it as prior_claim_id.",
                    "claim_id",
                )
            else:
                version = base.claim_version + 1
                if supplied_child is not None and supplied_child != base.child_id:
                    raise _Refusal(
                        "Changing child_id changes the claim identity; create a new claim_id and withdraw this "
                        "claim instead.",
                        "child_id",
                    )
                if supplied_month is not None and supplied_month != base.billing_month:
                    raise _Refusal(
                        "Changing billing_month changes the claim identity; create a new claim_id and withdraw "
                        "this claim instead.",
                        "billing_month",
                    )
                if supplied_type is not None and supplied_type != base.claim_type:
                    raise _Refusal("claim_type cannot change on a correction of the same claim_id.", "claim_type")
                if supplied_prior is not None and supplied_prior != base.prior_claim_id:
                    raise _Refusal(
                        "prior_claim_id cannot change on a correction of the same claim_id.", "prior_claim_id"
                    )

        if base is None:
            merged_child = supplied_child
            merged_month = supplied_month
            merged_hours = supplied_hours
            merged_type = supplied_type or "ORIGINAL"
            merged_prior = supplied_prior
        else:
            merged_child = supplied_child if supplied_child is not None else base.child_id
            merged_month = supplied_month if supplied_month is not None else base.billing_month
            merged_hours = supplied_hours if supplied_hours is not None else base.attended_hours
            merged_type = supplied_type if supplied_type is not None else base.claim_type
            merged_prior = supplied_prior if supplied_prior is not None else base.prior_claim_id

        if merged_type == "ORIGINAL":
            if supplied_prior is not None:
                raise _Refusal(
                    f"Attendance claim {cid} is an ORIGINAL claim, which carries no prior_claim_id; omit it "
                    f"or send null.",
                    "prior_claim_id",
                )
            merged_prior = None
        else:
            if merged_prior is None:
                raise _Refusal(
                    "An ADJUSTMENT claim requires prior_claim_id naming a currently PAID ORIGINAL claim.",
                    "prior_claim_id",
                )
            prior = self._current_attendance_claim(merged_prior)
            if prior is None:
                raise _Refusal(f"Prior claim {merged_prior} does not exist.", "prior_claim_id")
            if prior.claim_type != "ORIGINAL":
                raise _Refusal(
                    f"Prior claim {merged_prior} is an ADJUSTMENT; prior_claim_id must name an ORIGINAL claim.",
                    "prior_claim_id",
                )
            if self._attendance_payment(prior.claim_id, prior.claim_version)["status"] != "PAID":
                raise _Refusal(
                    f"Prior claim {merged_prior} version {prior.claim_version} is not currently PAID; an "
                    f"ADJUSTMENT may only name a paid original claim.",
                    "prior_claim_id",
                )
            if merged_child is None or merged_month is None:
                raise _Refusal(
                    "An ADJUSTMENT claim requires child_id and billing_month matching the paid original.",
                    "child_id",
                )
            if prior.child_id != merged_child or prior.billing_month != merged_month:
                raise _Refusal(
                    f"ADJUSTMENT child_id/billing_month {merged_child}/{merged_month} must match prior claim "
                    f"{merged_prior} ({prior.child_id}/{prior.billing_month}).",
                    "prior_claim_id",
                )

        record = AttendanceClaim(
            record_key=f"{cid}:{version}",
            claim_id=cid,
            claim_version=version,
            claim_type=merged_type,
            prior_claim_id=merged_prior,
            provider_site_id=SITE_ID,
            child_id=merged_child,
            billing_month=merged_month,
            authorized_hours=None,
            attended_hours=merged_hours,
            hourly_rate=None,
            claimed_amount=None,
            draft=True,
            claim_status=None,
            submitted_at=None,
        )
        self.config.attendance_claims[record.record_key] = record
        if new_seq is not None:
            self.config.attendance_claim_seq = new_seq
        return self._attendance_claim_view(record)

    @tool
    def export_attendance_claim(self, claim_id: str, withdraw: bool = False) -> dict:
        """Submit an attendance claim or adjustment to the subsidy office, or withdraw an unpaid version.

        A normal submission requires the current version to be a DRAFT whose billing month is closed,
        inside program year 2026-07..2027-06, and backed by an ENROLLED child, a current ACTIVE
        referral covering that month, license coverage on every contributing attendance day and
        recorded ACTIVE attendance. attended_hours may not exceed recorded hours or the monthly cap
        derived from authorized_hours_per_week, and claimed_amount is derived as attended_hours x the
        care-level hourly rate. withdraw=true emits a terminal WITHDRAWN version of a current
        SUBMITTED claim that is not PAID; a paid claim is corrected by a new ADJUSTMENT claim.

        Args:
            claim_id: Attendance claim business ID.
            withdraw: When true, emit a terminal WITHDRAWN version instead of submitting a draft.
                Defaults to false.

        Returns:
            dict: The thirteen-key wire object (claim_id, claim_version, claim_type, prior_claim_id,
            provider_site_id, child_id, billing_month, authorized_hours, attended_hours, hourly_rate,
            claimed_amount, claim_status, submitted_at).
        """
        try:
            return self._export_attendance_claim(claim_id, withdraw)
        except _Refusal as exc:
            return exc.envelope()

    def _export_attendance_claim(self, claim_id, withdraw) -> dict:
        cid = _req_str(claim_id, "claim_id")
        do_withdraw = _req_bool(withdraw, "withdraw")
        current = self._current_attendance_claim(cid)
        if current is None:
            raise _Refusal(f"No attendance claim {cid} exists.", "claim_id")

        if do_withdraw:
            if current.draft:
                raise _Refusal(
                    f"Attendance claim {cid} version {current.claim_version} is an unsent draft; discard it "
                    f"before withdrawing the submitted version.",
                    "claim_id",
                )
            if current.claim_status != "SUBMITTED":
                raise _Refusal(
                    f"Attendance claim {cid} version {current.claim_version} is already WITHDRAWN; the claim "
                    f"identity is terminal.",
                    "claim_id",
                )
            if self._attendance_payment(cid, current.claim_version)["status"] == "PAID":
                raise _Refusal(
                    f"Attendance claim {cid} version {current.claim_version} is PAID; correct it with a new "
                    f"ADJUSTMENT claim instead of withdrawing it.",
                    "claim_id",
                )
            record = AttendanceClaim(
                record_key=f"{cid}:{current.claim_version + 1}",
                claim_id=cid,
                claim_version=current.claim_version + 1,
                claim_type=current.claim_type,
                prior_claim_id=current.prior_claim_id,
                provider_site_id=current.provider_site_id,
                child_id=current.child_id,
                billing_month=current.billing_month,
                authorized_hours=current.authorized_hours,
                attended_hours=current.attended_hours,
                hourly_rate=current.hourly_rate,
                claimed_amount=current.claimed_amount,
                draft=False,
                claim_status="WITHDRAWN",
                submitted_at=self._now_z(),
            )
            self.config.attendance_claims[record.record_key] = record
            return self._attendance_claim_wire(record)

        if not current.draft:
            raise _Refusal(
                f"Attendance claim {cid} version {current.claim_version} has already been sent with status "
                f"{current.claim_status}; open a correction draft to submit a later version.",
                "claim_id",
            )
        if current.child_id is None:
            raise _Refusal(f"Attendance claim {cid} draft has no child_id.", "child_id")
        if current.billing_month is None:
            raise _Refusal(f"Attendance claim {cid} draft has no billing_month.", "billing_month")
        if current.attended_hours is None:
            raise _Refusal(f"Attendance claim {cid} draft has no attended_hours.", "attended_hours")

        month = current.billing_month
        if month not in PROGRAM_MONTHS:
            raise _Refusal(
                f"billing_month {month} is outside program year 2026-07..2027-06.", "billing_month"
            )
        month_start, month_end = _month_bounds(month)
        today = self._today()
        if not (month_end.isoformat() < today):
            raise _Refusal(
                f"billing_month {month} is not closed yet; its last day {month_end.isoformat()} must be before "
                f"today ({today}) in America/Denver.",
                "billing_month",
            )

        child = current.child_id
        enrollment = self.config.enrollments.get(child)
        if enrollment is None or enrollment.enrollment_status != "ENROLLED":
            raise _Refusal(
                f"Child {child} has no ENROLLED enrollment record; attendance hours cannot be claimed.",
                "child_id",
            )
        if enrollment.enrollment_date > month_end.isoformat():
            raise _Refusal(
                f"Child {child} was enrolled on {enrollment.enrollment_date}, after billing_month {month}.",
                "billing_month",
            )
        if enrollment.enrollment_end_date is not None and enrollment.enrollment_end_date < month_start.isoformat():
            raise _Refusal(
                f"Child {child}'s enrollment ended on {enrollment.enrollment_end_date}, before billing_month "
                f"{month}.",
                "billing_month",
            )

        current_version = self._current_referral_version(enrollment.referral_id)
        referral = self.config.inbound_enrollment_referrals.get(f"{enrollment.referral_id}:{current_version}")
        if referral is None:
            raise _Refusal(f"Referral {enrollment.referral_id} is not held.", "child_id")
        if referral.referral_status != "ACTIVE":
            raise _Refusal(
                f"The current version of referral {enrollment.referral_id} is WITHDRAWN; no new attendance "
                f"claim can be submitted for {month}.",
                "billing_month",
            )
        if (
            referral.authorized_start_date > month_end.isoformat()
            or referral.authorized_end_date < month_start.isoformat()
        ):
            raise _Refusal(
                f"The current referral authorized window {referral.authorized_start_date}.."
                f"{referral.authorized_end_date} does not cover billing_month {month}.",
                "billing_month",
            )

        contributing = [
            rec
            for rec in self.config.attendance_days.values()
            if rec.child_id == child and rec.date.startswith(month) and rec.status == "ACTIVE"
        ]
        if not contributing:
            raise _Refusal(
                f"No ACTIVE attendance days are recorded for child {child} in {month}; record the daily "
                f"sign-in/sign-out evidence before claiming.",
                "billing_month",
            )
        for day in contributing:
            if self._license_coverage(day.date) is None:
                raise _Refusal(
                    f"Attendance day {day.date} for child {child} has no current license coverage; import the "
                    f"licensing decision covering that date.",
                    "billing_month",
                )
        recorded_total = sum(day.attended_hours for day in contributing)
        authorized = _round_quarter(referral.authorized_hours_per_week * 52.0 / 12.0)

        claimed_hours = current.attended_hours
        if Decimal(str(claimed_hours)) > Decimal(str(recorded_total)):
            raise _Refusal(
                f"attended_hours {claimed_hours} exceeds the {recorded_total} ACTIVE hours recorded for child "
                f"{child} in {month}.",
                "attended_hours",
            )
        if Decimal(str(claimed_hours)) > Decimal(str(authorized)):
            raise _Refusal(
                f"attended_hours {claimed_hours} exceeds the monthly authorization cap {authorized} derived from "
                f"authorized_hours_per_week {referral.authorized_hours_per_week}.",
                "attended_hours",
            )

        rate = self.config.site.care_level_rates.get(enrollment.care_level)
        if rate is None:
            raise _Refusal(
                f"No rate schedule entry exists for care_level {enrollment.care_level}.", "child_id"
            )
        amount = _round2(claimed_hours * rate)

        if current.claim_type == "ADJUSTMENT":
            prior_id = current.prior_claim_id
            prior = self._current_attendance_claim(prior_id) if prior_id else None
            if prior is None or prior.claim_type != "ORIGINAL":
                raise _Refusal(
                    f"ADJUSTMENT claim {cid} must name an existing ORIGINAL claim as prior_claim_id.",
                    "prior_claim_id",
                )
            if self._attendance_payment(prior.claim_id, prior.claim_version)["status"] != "PAID":
                raise _Refusal(
                    f"Prior claim {prior_id} version {prior.claim_version} is not currently PAID.",
                    "prior_claim_id",
                )
            if prior.child_id != child or prior.billing_month != month:
                raise _Refusal(
                    f"ADJUSTMENT child_id/billing_month {child}/{month} must match prior claim {prior_id} "
                    f"({prior.child_id}/{prior.billing_month}).",
                    "prior_claim_id",
                )
        elif current.prior_claim_id is not None:
            raise _Refusal("An ORIGINAL claim must have prior_claim_id null.", "prior_claim_id")

        record = AttendanceClaim(
            record_key=current.record_key,
            claim_id=current.claim_id,
            claim_version=current.claim_version,
            claim_type=current.claim_type,
            prior_claim_id=current.prior_claim_id,
            provider_site_id=SITE_ID,
            child_id=child,
            billing_month=month,
            authorized_hours=authorized,
            attended_hours=claimed_hours,
            hourly_rate=rate,
            claimed_amount=amount,
            draft=False,
            claim_status="SUBMITTED",
            submitted_at=self._now_z(),
        )
        self.config.attendance_claims[record.record_key] = record
        return self._attendance_claim_wire(record)

    # ================================================================== CACFP meals
    @tool
    def manage_meal_service_day(
        self,
        action: Literal["RECORD", "AMEND", "VOID"],
        date: str,
        meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"],
        children_present: Optional[int] = None,
        meals_served: Optional[int] = None,
    ) -> dict:
        """Record, amend or void one day's CACFP meal-service count for a meal type at MGEL-0142.

        RECORD and AMEND require a date not after today in America/Denver, a non-negative
        children_present and meals_served not greater than children_present. A VOIDED day is
        reactivated when re-recorded. VOID marks the ACTIVE day VOIDED; voided days stay readable but
        never feed a claim.

        Args:
            action: RECORD, AMEND or VOID.
            date: America/Denver calendar date YYYY-MM-DD.
            meal_type: BREAKFAST, LUNCH, SNACK or SUPPER.
            children_present: Enrolled children present for that meal; required for RECORD and AMEND.
            meals_served: Meals served, not greater than children_present; required for RECORD and AMEND.

        Returns:
            dict: The MealServiceDay record (provider_site_id, date, meal_type, children_present,
            meals_served, status).
        """
        try:
            return self._manage_meal_service_day(action, date, meal_type, children_present, meals_served)
        except _Refusal as exc:
            return exc.envelope()

    def _manage_meal_service_day(self, action, date_value, meal_type, children_present, meals_served) -> dict:
        act = _req_enum(action, "action", ("RECORD", "AMEND", "VOID"))
        day = _req_date(date_value, "date")
        day_text = day.isoformat()
        meal = _req_enum(meal_type, "meal_type", MEAL_TYPES)
        key = f"{day_text}:{meal}"
        existing = self.config.meal_service_days.get(key)

        if act == "VOID":
            if existing is None or existing.status != "ACTIVE":
                raise _Refusal(f"No ACTIVE meal-service day exists for {meal} on {day_text}.", "date")
            record = MealServiceDay(
                record_key=key,
                provider_site_id=SITE_ID,
                date=day_text,
                meal_type=meal,
                children_present=existing.children_present,
                meals_served=existing.meals_served,
                status="VOIDED",
            )
            self.config.meal_service_days[key] = record
            return self._meal_day_view(record)

        if children_present is None:
            raise _Refusal("children_present is required for RECORD and AMEND.", "children_present")
        if meals_served is None:
            raise _Refusal("meals_served is required for RECORD and AMEND.", "meals_served")
        present = _req_int(children_present, "children_present", minimum=0)
        served = _req_int(meals_served, "meals_served", minimum=0)
        if served > present:
            raise _Refusal(
                f"meals_served {served} cannot exceed children_present {present}.", "meals_served"
            )
        today = self._today()
        if day_text > today:
            raise _Refusal(f"date {day_text} is after today ({today}) in America/Denver.", "date")

        record = MealServiceDay(
            record_key=key,
            provider_site_id=SITE_ID,
            date=day_text,
            meal_type=meal,
            children_present=present,
            meals_served=served,
            status="ACTIVE",
        )
        self.config.meal_service_days[key] = record
        return self._meal_day_view(record)

    @tool
    def manage_meal_count_claim_draft(
        self,
        action: Literal["CREATE_OR_UPDATE", "DISCARD"],
        nutrition_claim_id: Optional[str] = None,
        program_month: Optional[str] = None,
        meal_type: Optional[Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"]] = None,
        claim_type: Optional[Literal["ORIGINAL", "ADJUSTMENT"]] = None,
        prior_claim_id: Optional[str] = None,
    ) -> dict:
        """Create, edit in place or discard an unsent CACFP meal-count claim draft.

        CREATE_OR_UPDATE creates a DRAFT when nutrition_claim_id is omitted or unknown, edits the
        current draft in place, or opens a new draft version correcting a SUBMITTED current version
        that is not PAID; program_month, meal_type, claim_type and prior_claim_id cannot change on
        that correction. A PAID or WITHDRAWN current version refuses further versions: a reimbursed
        claim is corrected by a new ADJUSTMENT claim_id naming it. ADJUSTMENT requires prior_claim_id
        naming a currently PAID ORIGINAL claim with the same program_month and meal_type.
        enrolled_children and meals_served are never set here; they are derived at export. DISCARD
        deletes the current DRAFT only.

        Args:
            action: CREATE_OR_UPDATE or DISCARD.
            nutrition_claim_id: Existing claim ID, or omit to generate one; required for DISCARD.
            program_month: America/Denver program month YYYY-MM.
            meal_type: BREAKFAST, LUNCH, SNACK or SUPPER.
            claim_type: ORIGINAL or ADJUSTMENT; defaults to ORIGINAL on creation.
            prior_claim_id: Null for ORIGINAL (supplying it with ORIGINAL is refused); the paid ORIGINAL
                claim ID for ADJUSTMENT.

        Returns:
            dict: The full MealCountClaim record (nutrition_claim_id, claim_version, claim_type,
            prior_claim_id, provider_site_id, program_month, meal_type, enrolled_children,
            meals_served, draft, claim_status, submitted_at).
        """
        try:
            return self._manage_meal_count_claim_draft(
                action, nutrition_claim_id, program_month, meal_type, claim_type, prior_claim_id
            )
        except _Refusal as exc:
            return exc.envelope()

    def _manage_meal_count_claim_draft(
        self, action, nutrition_claim_id, program_month, meal_type, claim_type, prior_claim_id
    ) -> dict:
        act = _req_enum(action, "action", ("CREATE_OR_UPDATE", "DISCARD"))

        supplied_month = _req_month(program_month, "program_month") if program_month is not None else None
        supplied_meal = _req_enum(meal_type, "meal_type", MEAL_TYPES) if meal_type is not None else None
        supplied_type = _req_enum(claim_type, "claim_type", CLAIM_TYPES) if claim_type is not None else None
        supplied_prior = _req_str(prior_claim_id, "prior_claim_id") if prior_claim_id is not None else None

        if act == "DISCARD":
            ncid = _req_str(nutrition_claim_id, "nutrition_claim_id")
            current = self._current_meal_claim(ncid)
            if current is None:
                raise _Refusal(f"No meal-count claim {ncid} exists.", "nutrition_claim_id")
            if not current.draft:
                raise _Refusal(
                    f"Meal-count claim {ncid} version {current.claim_version} has been sent and cannot be "
                    f"discarded; submit a correction or a withdrawal version instead.",
                    "nutrition_claim_id",
                )
            del self.config.meal_count_claims[current.record_key]
            return self._meal_claim_view(current)

        new_seq: Optional[int] = None
        if nutrition_claim_id is None:
            taken = {rec.nutrition_claim_id for rec in self.config.meal_count_claims.values()}
            ncid, new_seq = self._allocate(self.config.nutrition_claim_seq, "NUT-", 4, taken)
            base: Optional[MealCountClaim] = None
            version = 1
        else:
            ncid = _req_str(nutrition_claim_id, "nutrition_claim_id")
            base = self._current_meal_claim(ncid)
            if base is None:
                version = 1
            elif base.draft:
                version = base.claim_version
            elif base.claim_status == "WITHDRAWN":
                raise _Refusal(
                    f"Meal-count claim {ncid} version {base.claim_version} is a terminal WITHDRAWN version; "
                    f"no further versions are accepted. Create a new nutrition_claim_id instead.",
                    "nutrition_claim_id",
                )
            elif self._meal_reimbursement(ncid, base.claim_version)["status"] == "PAID":
                raise _Refusal(
                    f"Meal-count claim {ncid} version {base.claim_version} is PAID; correct it with a new "
                    f"ADJUSTMENT claim_id naming it as prior_claim_id.",
                    "nutrition_claim_id",
                )
            else:
                version = base.claim_version + 1
                if supplied_month is not None and supplied_month != base.program_month:
                    raise _Refusal(
                        "Changing program_month changes the claim identity; create a new nutrition_claim_id "
                        "and withdraw this claim instead.",
                        "program_month",
                    )
                if supplied_meal is not None and supplied_meal != base.meal_type:
                    raise _Refusal(
                        "Changing meal_type changes the claim identity; create a new nutrition_claim_id and "
                        "withdraw this claim instead.",
                        "meal_type",
                    )
                if supplied_type is not None and supplied_type != base.claim_type:
                    raise _Refusal("claim_type cannot change on a correction of the same claim_id.", "claim_type")
                if supplied_prior is not None and supplied_prior != base.prior_claim_id:
                    raise _Refusal(
                        "prior_claim_id cannot change on a correction of the same claim_id.", "prior_claim_id"
                    )

        if base is None:
            merged_month = supplied_month
            merged_meal = supplied_meal
            merged_type = supplied_type or "ORIGINAL"
            merged_prior = supplied_prior
        else:
            merged_month = supplied_month if supplied_month is not None else base.program_month
            merged_meal = supplied_meal if supplied_meal is not None else base.meal_type
            merged_type = supplied_type if supplied_type is not None else base.claim_type
            merged_prior = supplied_prior if supplied_prior is not None else base.prior_claim_id

        if merged_type == "ORIGINAL":
            if supplied_prior is not None:
                raise _Refusal(
                    f"Meal-count claim {ncid} is an ORIGINAL claim, which carries no prior_claim_id; omit it "
                    f"or send null.",
                    "prior_claim_id",
                )
            merged_prior = None
        else:
            if merged_prior is None:
                raise _Refusal(
                    "An ADJUSTMENT claim requires prior_claim_id naming a currently PAID ORIGINAL claim.",
                    "prior_claim_id",
                )
            prior = self._current_meal_claim(merged_prior)
            if prior is None:
                raise _Refusal(f"Prior meal-count claim {merged_prior} does not exist.", "prior_claim_id")
            if prior.claim_type != "ORIGINAL":
                raise _Refusal(
                    f"Prior claim {merged_prior} is an ADJUSTMENT; prior_claim_id must name an ORIGINAL claim.",
                    "prior_claim_id",
                )
            if self._meal_reimbursement(prior.nutrition_claim_id, prior.claim_version)["status"] != "PAID":
                raise _Refusal(
                    f"Prior claim {merged_prior} version {prior.claim_version} is not currently PAID; an "
                    f"ADJUSTMENT may only name a paid original claim.",
                    "prior_claim_id",
                )
            if merged_month is None or merged_meal is None:
                raise _Refusal(
                    "An ADJUSTMENT claim requires program_month and meal_type matching the paid original.",
                    "program_month",
                )
            if prior.program_month != merged_month or prior.meal_type != merged_meal:
                raise _Refusal(
                    f"ADJUSTMENT program_month/meal_type {merged_month}/{merged_meal} must match prior claim "
                    f"{merged_prior} ({prior.program_month}/{prior.meal_type}).",
                    "prior_claim_id",
                )

        record = MealCountClaim(
            record_key=f"{ncid}:{version}",
            nutrition_claim_id=ncid,
            claim_version=version,
            claim_type=merged_type,
            prior_claim_id=merged_prior,
            provider_site_id=SITE_ID,
            program_month=merged_month,
            meal_type=merged_meal,
            enrolled_children=None,
            meals_served=None,
            draft=True,
            claim_status=None,
            submitted_at=None,
        )
        self.config.meal_count_claims[record.record_key] = record
        if new_seq is not None:
            self.config.nutrition_claim_seq = new_seq
        return self._meal_claim_view(record)

    @tool
    def export_meal_count_claim(self, nutrition_claim_id: str, withdraw: bool = False) -> dict:
        """Submit a CACFP meal-count claim or adjustment to the sponsor, or withdraw an unpaid version.

        A normal submission requires the current version to be a DRAFT whose program month is closed
        and inside 2026-07..2027-06, ACTIVE meal-service days for that month and meal type with
        license coverage on each day, at least one enrolled child overlapping the month, and a claimed
        meal-type set per day that respects the CACFP cap of at most two meals and one snack, or two
        snacks and one meal. enrolled_children and meals_served are derived from state.
        withdraw=true emits a terminal WITHDRAWN version of a current SUBMITTED claim that is not
        PAID; a paid claim is corrected by a new ADJUSTMENT claim.

        Args:
            nutrition_claim_id: Meal-count claim business ID.
            withdraw: When true, emit a terminal WITHDRAWN version instead of submitting a draft.
                Defaults to false.

        Returns:
            dict: The eleven-key wire object (nutrition_claim_id, claim_version, claim_type,
            prior_claim_id, provider_site_id, program_month, meal_type, enrolled_children,
            meals_served, claim_status, submitted_at).
        """
        try:
            return self._export_meal_count_claim(nutrition_claim_id, withdraw)
        except _Refusal as exc:
            return exc.envelope()

    def _export_meal_count_claim(self, nutrition_claim_id, withdraw) -> dict:
        ncid = _req_str(nutrition_claim_id, "nutrition_claim_id")
        do_withdraw = _req_bool(withdraw, "withdraw")
        current = self._current_meal_claim(ncid)
        if current is None:
            raise _Refusal(f"No meal-count claim {ncid} exists.", "nutrition_claim_id")

        if do_withdraw:
            if current.draft:
                raise _Refusal(
                    f"Meal-count claim {ncid} version {current.claim_version} is an unsent draft; discard it "
                    f"before withdrawing the submitted version.",
                    "nutrition_claim_id",
                )
            if current.claim_status != "SUBMITTED":
                raise _Refusal(
                    f"Meal-count claim {ncid} version {current.claim_version} is already WITHDRAWN; the claim "
                    f"identity is terminal.",
                    "nutrition_claim_id",
                )
            if self._meal_reimbursement(ncid, current.claim_version)["status"] == "PAID":
                raise _Refusal(
                    f"Meal-count claim {ncid} version {current.claim_version} is PAID; correct it with a new "
                    f"ADJUSTMENT claim instead of withdrawing it.",
                    "nutrition_claim_id",
                )
            record = MealCountClaim(
                record_key=f"{ncid}:{current.claim_version + 1}",
                nutrition_claim_id=ncid,
                claim_version=current.claim_version + 1,
                claim_type=current.claim_type,
                prior_claim_id=current.prior_claim_id,
                provider_site_id=current.provider_site_id,
                program_month=current.program_month,
                meal_type=current.meal_type,
                enrolled_children=current.enrolled_children,
                meals_served=current.meals_served,
                draft=False,
                claim_status="WITHDRAWN",
                submitted_at=self._now_z(),
            )
            self.config.meal_count_claims[record.record_key] = record
            return self._meal_claim_wire(record)

        if not current.draft:
            raise _Refusal(
                f"Meal-count claim {ncid} version {current.claim_version} has already been sent with status "
                f"{current.claim_status}; open a correction draft to submit a later version.",
                "nutrition_claim_id",
            )
        if current.program_month is None:
            raise _Refusal(f"Meal-count claim {ncid} draft has no program_month.", "program_month")
        if current.meal_type is None:
            raise _Refusal(f"Meal-count claim {ncid} draft has no meal_type.", "meal_type")

        month = current.program_month
        meal = current.meal_type
        if month not in PROGRAM_MONTHS:
            raise _Refusal(
                f"program_month {month} is outside program year 2026-07..2027-06.", "program_month"
            )
        month_start, month_end = _month_bounds(month)
        today = self._today()
        if not (month_end.isoformat() < today):
            raise _Refusal(
                f"program_month {month} is not closed yet; its last day {month_end.isoformat()} must be before "
                f"today ({today}) in America/Denver.",
                "program_month",
            )

        contributing = [
            rec
            for rec in self.config.meal_service_days.values()
            if rec.date.startswith(month) and rec.meal_type == meal and rec.status == "ACTIVE"
        ]
        if not contributing:
            raise _Refusal(
                f"No ACTIVE {meal} meal-service days are recorded for {month}; record the daily counts before "
                f"claiming.",
                "program_month",
            )
        for day in contributing:
            if day.meals_served > day.children_present:
                raise _Refusal(
                    f"Meal-service day {day.date} records meals_served {day.meals_served} above "
                    f"children_present {day.children_present}.",
                    "program_month",
                )
            if self._license_coverage(day.date) is None:
                raise _Refusal(
                    f"Meal-service day {day.date} for {meal} has no current license coverage; import the "
                    f"licensing decision covering that date.",
                    "program_month",
                )
        served_total = sum(day.meals_served for day in contributing)
        if served_total <= 0:
            raise _Refusal(
                f"Meal-service days for {meal} in {month} record zero meals served.", "program_month"
            )

        enrolled_children = 0
        for record in self.config.enrollments.values():
            if record.enrollment_status != "ENROLLED":
                continue
            if record.enrollment_date > month_end.isoformat():
                continue
            if record.enrollment_end_date is not None and record.enrollment_end_date < month_start.isoformat():
                continue
            enrolled_children += 1
        if enrolled_children <= 0:
            raise _Refusal(
                f"No ENROLLED children overlap program month {month}; a CACFP claim needs enrolled participants.",
                "program_month",
            )

        claimed_types = {meal}
        for rec in self.config.meal_count_claims.values():
            if rec.nutrition_claim_id == ncid and rec.claim_version == current.claim_version:
                continue
            if rec.program_month != month:
                continue
            if rec.claim_status != "SUBMITTED":
                continue
            if rec.claim_type not in CLAIM_TYPES:
                continue
            latest = self._current_meal_claim(rec.nutrition_claim_id)
            if latest is None or latest.claim_version != rec.claim_version:
                continue
            if rec.meal_type is not None:
                claimed_types.add(rec.meal_type)

        active_dates = sorted(
            {
                day.date
                for day in self.config.meal_service_days.values()
                if day.date.startswith(month)
                and day.status == "ACTIVE"
                and day.meal_type in claimed_types
            }
        )
        for day_text in active_dates:
            present_types = {
                day.meal_type
                for day in self.config.meal_service_days.values()
                if day.date == day_text and day.status == "ACTIVE" and day.meal_type in claimed_types
            }
            meals = len([t for t in present_types if t in ("BREAKFAST", "LUNCH", "SUPPER")])
            snacks = len([t for t in present_types if t == "SNACK"])
            if not ((meals <= 2 and snacks <= 1) or (snacks <= 2 and meals <= 1)):
                raise _Refusal(
                    f"CACFP limits each participant to two meals and one snack, or two snacks and one meal, "
                    f"per day; {day_text} would claim {meals} meals and {snacks} snack(s).",
                    "meal_type",
                )

        if current.claim_type == "ADJUSTMENT":
            prior_id = current.prior_claim_id
            prior = self._current_meal_claim(prior_id) if prior_id else None
            if prior is None or prior.claim_type != "ORIGINAL":
                raise _Refusal(
                    f"ADJUSTMENT claim {ncid} must name an existing ORIGINAL claim as prior_claim_id.",
                    "prior_claim_id",
                )
            if self._meal_reimbursement(prior.nutrition_claim_id, prior.claim_version)["status"] != "PAID":
                raise _Refusal(
                    f"Prior claim {prior_id} version {prior.claim_version} is not currently PAID.",
                    "prior_claim_id",
                )
            if prior.program_month != month or prior.meal_type != meal:
                raise _Refusal(
                    f"ADJUSTMENT program_month/meal_type {month}/{meal} must match prior claim {prior_id} "
                    f"({prior.program_month}/{prior.meal_type}).",
                    "prior_claim_id",
                )
        elif current.prior_claim_id is not None:
            raise _Refusal("An ORIGINAL claim must have prior_claim_id null.", "prior_claim_id")

        record = MealCountClaim(
            record_key=current.record_key,
            nutrition_claim_id=current.nutrition_claim_id,
            claim_version=current.claim_version,
            claim_type=current.claim_type,
            prior_claim_id=current.prior_claim_id,
            provider_site_id=SITE_ID,
            program_month=month,
            meal_type=meal,
            enrolled_children=enrolled_children,
            meals_served=served_total,
            draft=False,
            claim_status="SUBMITTED",
            submitted_at=self._now_z(),
        )
        self.config.meal_count_claims[record.record_key] = record
        return self._meal_claim_wire(record)

    # ================================================================== readback
    @tool
    def list_inbound_records(
        self,
        record_type: Literal[
            "ENROLLMENT_REFERRAL",
            "LICENSE_DECISION",
            "REMITTANCE_ADVICE",
            "REIMBURSEMENT_CONFIRMATION",
        ],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List imported peer wire versions with every wire value intact.

        Results are ordered by business_id then version and mark which version is current for its
        business ID. LICENSE_DECISION items also report application_version_held; REMITTANCE_ADVICE
        and REIMBURSEMENT_CONFIRMATION items also report claim_version_held.

        Args:
            record_type: ENROLLMENT_REFERRAL, LICENSE_DECISION, REMITTANCE_ADVICE or
                REIMBURSEMENT_CONFIRMATION.
            business_id: Optional exact filter on referral_id, license_id, remittance_id or
                reimbursement_id.
            version: Optional exact version filter.
            limit: Page size, 1 to 100; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            dict: items (each with wire_type, business_id, version, is_current, payload and any
            held-version flag), total, limit and offset; an empty items list when nothing matches.
        """
        try:
            return self._list_inbound_records(record_type, business_id, version, limit, offset)
        except _Refusal as exc:
            return exc.envelope()

    def _list_inbound_records(self, record_type, business_id, version, limit, offset) -> dict:
        kind = _req_enum(
            record_type,
            "record_type",
            ("ENROLLMENT_REFERRAL", "LICENSE_DECISION", "REMITTANCE_ADVICE", "REIMBURSEMENT_CONFIRMATION"),
        )
        bid = _req_str(business_id, "business_id") if business_id is not None else None
        ver = _req_int(version, "version", minimum=1) if version is not None else None
        page_size = _req_int(limit, "limit", minimum=1, maximum=100)
        start = _req_int(offset, "offset", minimum=0)

        items: List[dict] = []
        if kind == "ENROLLMENT_REFERRAL":
            for rec in self.config.inbound_enrollment_referrals.values():
                if bid is not None and rec.referral_id != bid:
                    continue
                if ver is not None and rec.referral_version != ver:
                    continue
                items.append(
                    {
                        "wire_type": kind,
                        "business_id": rec.referral_id,
                        "version": rec.referral_version,
                        "is_current": self._current_referral_version(rec.referral_id) == rec.referral_version,
                        "payload": self._referral_payload(rec),
                    }
                )
            items.sort(key=lambda item: (item["business_id"], item["version"]))
        elif kind == "LICENSE_DECISION":
            for rec in self.config.inbound_license_decisions.values():
                if bid is not None and rec.license_id != bid:
                    continue
                if ver is not None and rec.decision_version != ver:
                    continue
                current = self._current_license_decision(rec.license_id)
                items.append(
                    {
                        "wire_type": kind,
                        "business_id": rec.license_id,
                        "version": rec.decision_version,
                        "is_current": current is not None and current.decision_version == rec.decision_version,
                        "application_version_held": (
                            f"{rec.application_id}:{rec.application_version}"
                            in self.config.license_applications
                        ),
                        "payload": self._license_decision_payload(rec),
                    }
                )
            items.sort(key=lambda item: (item["business_id"], item["version"]))
        elif kind == "REMITTANCE_ADVICE":
            for rec in self.config.inbound_remittance_advices.values():
                if bid is not None and rec.remittance_id != bid:
                    continue
                if ver is not None and rec.remittance_version != ver:
                    continue
                current = self._current_remittance(rec.remittance_id)
                held = any(
                    claim.claim_id == rec.claim_id and claim.claim_version == rec.claim_version
                    for claim in self.config.attendance_claims.values()
                )
                items.append(
                    {
                        "wire_type": kind,
                        "business_id": rec.remittance_id,
                        "version": rec.remittance_version,
                        "is_current": current is not None and current.remittance_version == rec.remittance_version,
                        "claim_version_held": held,
                        "payload": self._remittance_payload(rec),
                    }
                )
            items.sort(key=lambda item: (item["business_id"], item["version"]))
        else:
            for rec in self.config.inbound_reimbursement_confirmations.values():
                if bid is not None and rec.reimbursement_id != bid:
                    continue
                if ver is not None and rec.reimbursement_version != ver:
                    continue
                current = self._current_reimbursement(rec.reimbursement_id)
                held = any(
                    claim.nutrition_claim_id == rec.nutrition_claim_id
                    and claim.claim_version == rec.claim_version
                    for claim in self.config.meal_count_claims.values()
                )
                items.append(
                    {
                        "wire_type": kind,
                        "business_id": rec.reimbursement_id,
                        "version": rec.reimbursement_version,
                        "is_current": (
                            current is not None and current.reimbursement_version == rec.reimbursement_version
                        ),
                        "claim_version_held": held,
                        "payload": self._reimbursement_payload(rec),
                    }
                )
            items.sort(key=lambda item: (item["business_id"], item["version"]))

        total = len(items)
        window = items[start : start + page_size]
        return {"items": window, "total": total, "limit": page_size, "offset": start}

    @tool
    def list_center_records(
        self,
        record_type: Literal[
            "ENROLLMENT",
            "ENROLLMENT_CONFIRMATION",
            "LICENSE_APPLICATION",
            "ATTENDANCE_DAY",
            "ATTENDANCE_CLAIM",
            "MEAL_SERVICE_DAY",
            "MEAL_COUNT_CLAIM",
        ],
        child_id: Optional[str] = None,
        business_id: Optional[str] = None,
        month: Optional[str] = None,
        date: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the center's own enrollment, licensing, attendance and claim records.

        Records are ordered deterministically. ENROLLMENT items add current_referral_version and
        current_referral_status; LICENSE_APPLICATION items add is_current; ATTENDANCE_CLAIM items add
        payment_status, current_remittance_id and current_remittance_version; MEAL_COUNT_CLAIM items
        add reimbursement_status, current_reimbursement_id and current_reimbursement_version. Payment
        status reflects the current imported decision naming that exact claim version.

        Args:
            record_type: ENROLLMENT, ENROLLMENT_CONFIRMATION, LICENSE_APPLICATION, ATTENDANCE_DAY,
                ATTENDANCE_CLAIM, MEAL_SERVICE_DAY or MEAL_COUNT_CLAIM.
            child_id: Optional child filter.
            business_id: Optional filter on application_id, claim_id, nutrition_claim_id or referral_id.
            month: Optional YYYY-MM filter on enrollment date, attendance date, billing month or
                program month.
            date: Optional YYYY-MM-DD filter on daily or enrollment records.
            version: Optional exact version filter on application, claim or referral version.
            limit: Page size, 1 to 100; defaults to 50.
            offset: Number of matching items to skip; defaults to 0.

        Returns:
            dict: items with the full record shape plus the documented derived fields, total, limit
            and offset; an empty items list when nothing matches.
        """
        try:
            return self._list_center_records(
                record_type, child_id, business_id, month, date, version, limit, offset
            )
        except _Refusal as exc:
            return exc.envelope()

    def _list_center_records(self, record_type, child_id, business_id, month, date_value, version, limit, offset) -> dict:
        kind = _req_enum(
            record_type,
            "record_type",
            (
                "ENROLLMENT",
                "ENROLLMENT_CONFIRMATION",
                "LICENSE_APPLICATION",
                "ATTENDANCE_DAY",
                "ATTENDANCE_CLAIM",
                "MEAL_SERVICE_DAY",
                "MEAL_COUNT_CLAIM",
            ),
        )
        child = _req_str(child_id, "child_id") if child_id is not None else None
        bid = _req_str(business_id, "business_id") if business_id is not None else None
        month_filter = _req_month(month, "month") if month is not None else None
        day_filter = _req_date(date_value, "date").isoformat() if date_value is not None else None
        ver = _req_int(version, "version", minimum=1) if version is not None else None
        page_size = _req_int(limit, "limit", minimum=1, maximum=100)
        start = _req_int(offset, "offset", minimum=0)

        items: List[dict] = []
        if kind == "ENROLLMENT":
            for rec in self.config.enrollments.values():
                if child is not None and rec.child_id != child:
                    continue
                if day_filter is not None and rec.enrollment_date != day_filter:
                    continue
                if month_filter is not None and not rec.enrollment_date.startswith(month_filter):
                    continue
                view = self._enrollment_view(rec)
                current_version = self._current_referral_version(rec.referral_id)
                current = self.config.inbound_enrollment_referrals.get(f"{rec.referral_id}:{current_version}")
                view["current_referral_version"] = current_version
                view["current_referral_status"] = current.referral_status if current is not None else None
                items.append(view)
            items.sort(key=lambda item: item["child_id"])
        elif kind == "ENROLLMENT_CONFIRMATION":
            for rec in self.config.enrollment_confirmations.values():
                if child is not None and rec.child_id != child:
                    continue
                if bid is not None and rec.referral_id != bid:
                    continue
                if ver is not None and rec.referral_version != ver:
                    continue
                if day_filter is not None and rec.enrollment_date != day_filter:
                    continue
                if month_filter is not None and not rec.enrollment_date.startswith(month_filter):
                    continue
                items.append(self._confirmation_wire(rec))
            items.sort(key=lambda item: (item["referral_id"], item["referral_version"]))
        elif kind == "LICENSE_APPLICATION":
            for rec in self.config.license_applications.values():
                if bid is not None and rec.application_id != bid:
                    continue
                if ver is not None and rec.application_version != ver:
                    continue
                view = self._application_view(rec)
                current = self._current_application(rec.application_id)
                view["is_current"] = current is not None and current.application_version == rec.application_version
                items.append(view)
            items.sort(key=lambda item: (item["application_id"], item["application_version"]))
        elif kind == "ATTENDANCE_DAY":
            for rec in self.config.attendance_days.values():
                if child is not None and rec.child_id != child:
                    continue
                if day_filter is not None and rec.date != day_filter:
                    continue
                if month_filter is not None and not rec.date.startswith(month_filter):
                    continue
                items.append(self._attendance_day_view(rec))
            items.sort(key=lambda item: (item["date"], item["child_id"]))
        elif kind == "ATTENDANCE_CLAIM":
            for rec in self.config.attendance_claims.values():
                if child is not None and rec.child_id != child:
                    continue
                if bid is not None and rec.claim_id != bid:
                    continue
                if ver is not None and rec.claim_version != ver:
                    continue
                if month_filter is not None and rec.billing_month != month_filter:
                    continue
                view = self._attendance_claim_view(rec)
                payment = self._attendance_payment(rec.claim_id, rec.claim_version)
                view["payment_status"] = payment["status"]
                view["current_remittance_id"] = payment["remittance_id"]
                view["current_remittance_version"] = payment["remittance_version"]
                items.append(view)
            items.sort(key=lambda item: (item["claim_id"], item["claim_version"]))
        elif kind == "MEAL_SERVICE_DAY":
            for rec in self.config.meal_service_days.values():
                if day_filter is not None and rec.date != day_filter:
                    continue
                if month_filter is not None and not rec.date.startswith(month_filter):
                    continue
                items.append(self._meal_day_view(rec))
            items.sort(key=lambda item: (item["date"], item["meal_type"]))
        else:
            for rec in self.config.meal_count_claims.values():
                if bid is not None and rec.nutrition_claim_id != bid:
                    continue
                if ver is not None and rec.claim_version != ver:
                    continue
                if month_filter is not None and rec.program_month != month_filter:
                    continue
                view = self._meal_claim_view(rec)
                reimbursement = self._meal_reimbursement(rec.nutrition_claim_id, rec.claim_version)
                view["reimbursement_status"] = reimbursement["status"]
                view["current_reimbursement_id"] = reimbursement["reimbursement_id"]
                view["current_reimbursement_version"] = reimbursement["reimbursement_version"]
                items.append(view)
            items.sort(key=lambda item: (item["nutrition_claim_id"], item["claim_version"]))

        total = len(items)
        window = items[start : start + page_size]
        return {"items": window, "total": total, "limit": page_size, "offset": start}


TOOL_CLASS = MapleGroveEarlyLearning
