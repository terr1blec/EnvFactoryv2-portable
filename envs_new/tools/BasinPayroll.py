"""BasinPayroll — the payroll implementation console at Basin Payroll for Juniper Works LLC (JW-0142).

The console imports versioned payroll-setup and termination-notice wires from the employer,
keeps immutable received history, maintains a local payroll record, derives first and final
pay dates from configured pay schedules, computes final pay from a local worksheet and exports
versioned confirmations. It never reads employer candidate, screening, medical or IT records.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


CENT = Decimal("0.01")

EMPLOYER_ID = "JW-0142"
LOCAL_TZ = "America/Los_Angeles"
MAX_PAGE_SIZE = 100

SETUP_WIRE_KEYS = (
    "payroll_setup_id",
    "version",
    "supersedes_version",
    "employer_id",
    "employee_id",
    "candidate_id",
    "offer_id",
    "offer_version",
    "position_code",
    "site_code",
    "cost_center",
    "pay_type",
    "hourly_rate",
    "annual_salary",
    "flsa_status",
    "pay_frequency",
    "start_date",
    "requested_at",
    "status",
)

NOTICE_WIRE_KEYS = (
    "termination_notice_id",
    "version",
    "supersedes_version",
    "employer_id",
    "employee_id",
    "termination_id",
    "termination_version",
    "last_working_day",
    "reason_code",
    "final_pay_date",
    "requested_at",
    "status",
)

PAY_TYPES = ("HOURLY", "SALARY")
FLSA_STATUSES = ("NON_EXEMPT", "EXEMPT")
PAY_FREQUENCIES = ("BIWEEKLY", "SEMIMONTHLY")
SOURCE_STATUSES = ("SUBMITTED", "CANCELLED")
REASON_CODES = ("VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT")
CONFIRMATION_STATUSES = ("SETUP_COMPLETE", "PENDING", "REJECTED", "TERMINATED")
TERMINATION_CONFIRMATION_STATUSES = ("TERMINATED", "PENDING", "REJECTED", "CANCELLED")
LIFECYCLE_STATES = (
    "PENDING_SETUP",
    "ACTIVE",
    "CLOSING",
    "CLOSED",
    "CANCELLED",
    "OFF_CYCLE_REQUIRED",
)
WORKSHEET_STATUSES = ("CURRENT", "SUPERSEDED")


class _Refusal(Exception):
    """Controlled business refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_ARGUMENT", field + " must be a non-empty string.", field)
    return value


def _req_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", field + " must be an integer.", field)
    if value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be an integer greater than or equal to " + str(minimum) + ".",
            field,
        )
    return value


def _opt_int(value, field: str, minimum: int = 1) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_number(value, field: str, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a finite number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a finite number.", field)
    if number < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be greater than or equal to " + str(minimum) + ".",
            field,
        )
    return number


def _money_value(value, field: str, minimum: float = 0.0, positive: bool = False) -> float:
    number = _req_number(value, field, minimum if not positive else 0.0)
    if positive and number <= 0:
        raise _Refusal("INVALID_ARGUMENT", field + " must be greater than 0.", field)
    if _decimal(number).quantize(CENT) != _decimal(number):
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be a USD amount with at most two fractional digits.",
            field,
        )
    return number


def _req_rate(value, field: str) -> Optional[float]:
    if value is None:
        return None
    return _money_value(value, field, positive=True)


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _round_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _money_out(value: Decimal) -> float:
    return float(_round_money(value))


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise _Refusal(
            "INVALID_ARGUMENT", field + " must be a YYYY-MM-DD calendar date.", field
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be a valid YYYY-MM-DD calendar date; received " + repr(value) + ".",
            field,
        )


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be a timezone-aware ISO 8601 instant.",
            field,
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be a timezone-aware ISO 8601 instant; received " + repr(value) + ".",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must carry a timezone offset or Z designator.",
            field,
        )
    return parsed


def _optional_instant(value, field: str) -> Optional[datetime]:
    if value is None:
        return None
    return _parse_instant(value, field)


def _local_date(instant: str) -> date:
    parsed = _parse_instant(instant, "instant")
    try:
        return parsed.astimezone(ZoneInfo(LOCAL_TZ)).date()
    except Exception:
        return parsed.astimezone(timezone(timedelta(hours=-7))).date()


def _schedule_pay_date(schedule: "PaySchedule", day: date) -> date:
    """Scheduled payday for the pay period that contains ``day``."""
    if schedule.pay_frequency == "BIWEEKLY":
        anchor_end = date.fromisoformat(schedule.anchor_period_end)
        offset = (day - anchor_end).days
        periods = -((-offset) // 14)
        return anchor_end + timedelta(days=14 * periods) + timedelta(days=5)
    if day.day <= 15:
        return date(day.year, day.month, 25)
    if day.month == 12:
        return date(day.year + 1, 1, 10)
    return date(day.year, day.month + 1, 10)


# --------------------------------------------------------------------------------------
# Reference data
# --------------------------------------------------------------------------------------


class EmployerRow(BaseModel):
    employer_id: str = Field(default="JW-0142", description="Employer identifier owned by Juniper Works.")
    legal_name: str = Field(default="Juniper Works LLC", description="Employer legal name.")
    currency: str = Field(default="USD", description="Payroll currency for every monetary amount.")
    time_zone: str = Field(default="America/Los_Angeles", description="IANA time zone used for calendar dates.")


class SiteRow(BaseModel):
    site_code: str = Field(description="Exact site code used on received wires.")
    name: str = Field(description="Site display name.")


class PositionRow(BaseModel):
    position_code: str = Field(description="Exact position code used on received wires.")
    name: str = Field(description="Position display name.")


class CostCenterRow(BaseModel):
    cost_center: str = Field(description="Exact cost-center code used on received wires.")
    name: str = Field(description="Cost-center display name.")


class PayFrequencyRow(BaseModel):
    pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"] = Field(description="Frequency code.")
    pay_dates_per_year: int = Field(default=26, ge=1, description="Scheduled pay dates per year.")


class PaySchedule(BaseModel):
    pay_schedule_id: str = Field(description="Exact local pay-schedule code.")
    pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"] = Field(description="Frequency served by this schedule.")
    assigned_site_codes: List[str] = Field(description="Site codes this schedule serves.")
    anchor_pay_date: str = Field(description="Anchor payday in YYYY-MM-DD.")
    anchor_period_end: str = Field(description="Calendar date ending the anchor pay period.")
    period_rule: Literal[
        "BIWEEKLY_MON_SUN_PAID_FRIDAY",
        "SEMIMONTHLY_1_15_PAID_25_16_END_PAID_10_NEXT",
    ] = Field(description="Period and payday rule applied to derive pay dates.")
    active: bool = Field(default=True, description="False makes the schedule unavailable for date derivation.")


class PolicyRow(BaseModel):
    policy_code: str = Field(description="Exact local policy code.")
    description: str = Field(description="Operator-facing explanation of the policy.")


def _default_sites() -> List[SiteRow]:
    return [
        SiteRow(site_code="PLNT-01", name="Walla Walla Plant"),
        SiteRow(site_code="WHSE-02", name="Eastgate Warehouse"),
        SiteRow(site_code="OFC-03", name="Administrative Office"),
    ]


def _default_positions() -> List[PositionRow]:
    return [
        PositionRow(position_code="MAINT-TECH-2", name="Maintenance Technician II"),
        PositionRow(position_code="PROD-ASSOC-1", name="Production Associate I"),
        PositionRow(position_code="CDL-DRIVER-1", name="Delivery Driver"),
        PositionRow(position_code="OFFICE-ADMIN-2", name="Office Administrator"),
    ]


def _default_cost_centers() -> List[CostCenterRow]:
    return [
        CostCenterRow(cost_center="PLNT-MAINT", name="Plant Maintenance"),
        CostCenterRow(cost_center="PLNT-PROD", name="Plant Production"),
        CostCenterRow(cost_center="WHSE-OPS", name="Warehouse Operations"),
        CostCenterRow(cost_center="OFC-ADMIN", name="Office Administration"),
    ]


def _default_frequencies() -> List[PayFrequencyRow]:
    return [
        PayFrequencyRow(pay_frequency="BIWEEKLY", pay_dates_per_year=26),
        PayFrequencyRow(pay_frequency="SEMIMONTHLY", pay_dates_per_year=24),
    ]


def _default_pay_schedules() -> List[PaySchedule]:
    return [
        PaySchedule(
            pay_schedule_id="BWS-2026-A",
            pay_frequency="BIWEEKLY",
            assigned_site_codes=["PLNT-01", "WHSE-02"],
            anchor_pay_date="2026-09-04",
            anchor_period_end="2026-08-30",
            period_rule="BIWEEKLY_MON_SUN_PAID_FRIDAY",
            active=True,
        ),
        PaySchedule(
            pay_schedule_id="BWS-2026-B",
            pay_frequency="BIWEEKLY",
            assigned_site_codes=["OFC-03"],
            anchor_pay_date="2026-09-25",
            anchor_period_end="2026-09-20",
            period_rule="BIWEEKLY_MON_SUN_PAID_FRIDAY",
            active=True,
        ),
        PaySchedule(
            pay_schedule_id="SMS-2026-A",
            pay_frequency="SEMIMONTHLY",
            assigned_site_codes=["OFC-03"],
            anchor_pay_date="2026-09-25",
            anchor_period_end="2026-09-15",
            period_rule="SEMIMONTHLY_1_15_PAID_25_16_END_PAID_10_NEXT",
            active=True,
        ),
    ]


def _default_reason_codes() -> List[str]:
    return ["VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT"]


def _default_policy_rows() -> List[PolicyRow]:
    return [
        PolicyRow(
            policy_code="WA_FINAL_PAY",
            description=(
                "Final wages are due on or before the next regularly scheduled payday after the "
                "last working day; unreturned equipment, keys or uniforms never withhold final pay."
            ),
        ),
        PolicyRow(
            policy_code="WA_PAY_FREQ",
            description="Employees must be paid at least monthly on regularly scheduled paydays.",
        ),
        PolicyRow(
            policy_code="FLSA_OT",
            description="Non-exempt employees earn 1.5 times the regular rate for hours over 40 in a workweek.",
        ),
        PolicyRow(
            policy_code="FLSA_SALARY_BASIS",
            description="Exempt salaried employees receive the full salary for any workweek in which work is performed.",
        ),
    ]


# --------------------------------------------------------------------------------------
# Received producer wires
# --------------------------------------------------------------------------------------


class ReceivedPayrollSetupVersion(BaseModel):
    payroll_setup_id: str = Field(description="Juniper Works payroll_setup business ID.")
    version: int = Field(ge=1, description="Positive version inside the payroll_setup_id family.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately prior version."
    )
    employer_id: str = Field(description="Must be JW-0142.")
    employee_id: str = Field(description="Juniper Works employee ID; identity-bearing.")
    candidate_id: str = Field(description="Juniper Works candidate ID; identity-bearing.")
    offer_id: str = Field(description="Accepted-offer ID asserted by the employer; identity-bearing.")
    offer_version: int = Field(ge=1, description="Accepted-offer version asserted by the employer.")
    position_code: Literal[
        "MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"
    ] = Field(description="Position code validated against the local position reference rows.")
    site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"] = Field(
        description="Site code validated against the local site reference rows."
    )
    cost_center: Literal["PLNT-MAINT", "PLNT-PROD", "WHSE-OPS", "OFC-ADMIN"] = Field(
        description="Cost center validated against the local cost-center reference rows."
    )
    pay_type: Literal["HOURLY", "SALARY"] = Field(description="HOURLY or SALARY.")
    hourly_rate: Optional[float] = Field(
        default=None, description="USD per hour for HOURLY; null for SALARY."
    )
    annual_salary: Optional[float] = Field(
        default=None, description="USD per year for SALARY; null for HOURLY."
    )
    flsa_status: Literal["NON_EXEMPT", "EXEMPT"] = Field(
        description="Employer FLSA assertion, recorded without local classification."
    )
    pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"] = Field(description="Pay frequency code.")
    start_date: str = Field(description="Local calendar start date in YYYY-MM-DD.")
    requested_at: str = Field(description="Timezone-aware instant when the setup was requested.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(description="SUBMITTED or CANCELLED.")
    received_at: str = Field(description="Local receipt instant taken from current_time.")
    is_current: bool = Field(default=True, description="True only for the highest version received.")


class ReceivedTerminationNoticeVersion(BaseModel):
    termination_notice_id: str = Field(description="Juniper Works termination_notice business ID.")
    version: int = Field(ge=1, description="Positive version inside the termination_notice_id family.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the immediately prior version."
    )
    employer_id: str = Field(description="Must be JW-0142.")
    employee_id: str = Field(description="Employee ID that must match a local payroll record.")
    termination_id: str = Field(description="Juniper Works local termination record ID.")
    termination_version: int = Field(ge=1, description="Juniper Works termination record version cited.")
    last_working_day: str = Field(description="Local calendar last working day in YYYY-MM-DD.")
    reason_code: Literal["VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT"] = Field(
        description="Termination reason code; it never changes final-pay timing."
    )
    final_pay_date: str = Field(description="Employer-proposed final pay date in YYYY-MM-DD.")
    requested_at: str = Field(description="Timezone-aware instant when the notice was requested.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(description="SUBMITTED or CANCELLED.")
    received_at: str = Field(description="Local receipt instant taken from current_time.")
    is_current: bool = Field(default=True, description="True only for the highest version received.")


# --------------------------------------------------------------------------------------
# Local records
# --------------------------------------------------------------------------------------


class PayrollRecord(BaseModel):
    payroll_setup_id: str = Field(description="Setup family that created this payroll record.")
    payroll_id: Optional[str] = Field(
        default=None, description="Provider-allocated stable payroll ID; null until the first confirmation export."
    )
    current_setup_version: int = Field(ge=1, description="Highest received setup version relied on.")
    employee_id: str = Field(description="Employee ID copied from the relied-on setup version.")
    candidate_id: str = Field(description="Candidate ID copied from the relied-on setup version.")
    offer_id: str = Field(description="Accepted-offer ID copied from the relied-on setup version.")
    offer_version: int = Field(ge=1, description="Accepted-offer version copied from the relied-on setup version.")
    position_code: str = Field(description="Position code from the relied-on setup version.")
    site_code: str = Field(description="Site code from the relied-on setup version.")
    cost_center: str = Field(description="Cost center from the relied-on setup version.")
    pay_type: Literal["HOURLY", "SALARY"] = Field(description="Pay type from the relied-on setup version.")
    hourly_rate: Optional[float] = Field(default=None, description="USD per hour for HOURLY; null for SALARY.")
    annual_salary: Optional[float] = Field(default=None, description="USD per year for SALARY; null for HOURLY.")
    flsa_status: Literal["NON_EXEMPT", "EXEMPT"] = Field(description="FLSA status from the relied-on setup version.")
    pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"] = Field(description="Pay frequency code.")
    start_date: str = Field(description="Local calendar start date in YYYY-MM-DD.")
    pay_schedule_id: Optional[str] = Field(
        default=None, description="Assigned pay schedule for site and frequency, or null when none is active."
    )
    first_pay_date: Optional[str] = Field(
        default=None, description="Pay date for the first pay period containing start_date, or null."
    )
    lifecycle_state: Literal[
        "PENDING_SETUP", "ACTIVE", "CLOSING", "CLOSED", "CANCELLED", "OFF_CYCLE_REQUIRED"
    ] = Field(description="Local payroll lifecycle state.")
    current_payroll_confirmation_id: Optional[str] = Field(
        default=None, description="Latest payroll_confirmation_id exported for this record, or null."
    )
    current_payroll_confirmation_version: Optional[int] = Field(
        default=None, description="Latest payroll confirmation version exported, or null."
    )
    current_termination_notice_id: Optional[str] = Field(
        default=None, description="Latest termination_notice_id received for this record, or null."
    )
    current_termination_notice_version: Optional[int] = Field(
        default=None, description="Latest termination notice version received, or null."
    )
    current_termination_confirmation_id: Optional[str] = Field(
        default=None, description="Latest termination_confirmation_id exported for this record, or null."
    )
    current_termination_confirmation_version: Optional[int] = Field(
        default=None, description="Latest termination confirmation version exported, or null."
    )
    created_at: str = Field(description="Receipt instant that created the payroll record.")
    updated_at: str = Field(description="Instant of the latest effect on the payroll record.")


class PayrollConfirmationVersion(BaseModel):
    payroll_confirmation_id: str = Field(description="Provider-allocated confirmation family ID.")
    payroll_setup_id: str = Field(description="Setup family relied on.")
    setup_version: int = Field(ge=1, description="Exact payroll setup version relied on.")
    version: int = Field(ge=1, description="Positive version inside this confirmation family.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the prior confirmation version."
    )
    employer_id: str = Field(description="Must be JW-0142.")
    employee_id: str = Field(description="Employee ID from the payroll record.")
    payroll_id: str = Field(description="Provider-allocated stable payroll ID.")
    first_pay_date: Optional[str] = Field(
        default=None, description="First scheduled pay date for SETUP_COMPLETE; null for PENDING and REJECTED."
    )
    pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"] = Field(description="Frequency from the relied-on setup version.")
    completed_at: str = Field(description="Basin Payroll processing-completion instant; not proof of payment.")
    exception_note: Optional[str] = Field(
        default=None, description="Null for SETUP_COMPLETE; non-null for PENDING and REJECTED."
    )
    status: Literal["SETUP_COMPLETE", "PENDING", "REJECTED", "TERMINATED"] = Field(
        description="SETUP_COMPLETE, PENDING or REJECTED as exported by this console."
    )
    exported_at: str = Field(description="Local export instant taken from current_time.")
    is_current: bool = Field(default=True, description="True only for the highest version of this family.")
    is_source_current: bool = Field(
        default=False, description="True only when the cited setup version is still the relied-on one."
    )


class FinalPayWorksheet(BaseModel):
    worksheet_id: str = Field(description="Local worksheet ID.")
    payroll_id: str = Field(description="Stable payroll ID from the payroll record.")
    termination_notice_id: str = Field(description="Notice family ID used by this worksheet.")
    notice_version: int = Field(ge=1, description="Exact notice version used by this worksheet.")
    regular_hours: float = Field(ge=0.0, description="Regular hours through last_working_day; 0 for SALARY.")
    overtime_hours: float = Field(ge=0.0, description="Overtime hours over 40 per workweek; 0 for EXEMPT.")
    salary_weeks: float = Field(ge=0.0, description="Full worked weeks for SALARY; 0 for HOURLY.")
    additional_authorized_earnings: float = Field(
        ge=0.0, description="USD authorized leave payout, severance or other employer-authorized earnings."
    )
    authorized_deductions: float = Field(
        ge=0.0, description="USD deductions required by law or specifically agreed."
    )
    regular_amount: float = Field(description="Computed regular amount in USD, half-up to two decimals.")
    overtime_amount: float = Field(description="Computed overtime amount in USD, half-up to two decimals.")
    final_pay_amount: float = Field(description="Computed payable amount in USD, half-up to two decimals.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="CURRENT worksheets are usable; SUPERSEDED are history.")
    created_at: str = Field(description="Worksheet creation instant taken from current_time.")
    supersedes_worksheet_id: Optional[str] = Field(
        default=None, description="Prior worksheet ID for the same notice, or null."
    )


class TerminationConfirmationVersion(BaseModel):
    termination_confirmation_id: str = Field(description="Provider-allocated confirmation family ID.")
    termination_notice_id: str = Field(description="Notice family relied on.")
    notice_version: int = Field(ge=1, description="Exact termination notice version relied on.")
    version: int = Field(ge=1, description="Positive version inside this confirmation family.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only for version 1; otherwise the prior confirmation version."
    )
    employer_id: str = Field(description="Must be JW-0142.")
    employee_id: str = Field(description="Employee ID from the payroll record.")
    payroll_id: str = Field(description="Provider-allocated stable payroll ID.")
    final_pay_date: str = Field(description="Final pay date accepted or reported with the confirmation.")
    final_pay_amount: Optional[float] = Field(
        default=None, description="Computed final amount in USD for TERMINATED; null otherwise."
    )
    completed_at: str = Field(description="Basin Payroll processing-completion instant; not proof of payment.")
    exception_note: Optional[str] = Field(
        default=None, description="Null for TERMINATED and CANCELLED; non-null for PENDING and REJECTED."
    )
    status: Literal["TERMINATED", "PENDING", "REJECTED", "CANCELLED"] = Field(
        description="TERMINATED, PENDING, REJECTED or CANCELLED."
    )
    exported_at: str = Field(description="Local export instant taken from current_time.")
    is_current: bool = Field(default=True, description="True only for the highest version of this family.")
    is_source_current: bool = Field(
        default=False, description="True only when the cited notice version and worksheet are still current."
    )
    worksheet_id: Optional[str] = Field(
        default=None, description="Local worksheet used for the amount, or null; local audit field outside the wire."
    )


class BasinPayrollModel(BaseModel):
    current_time: str = Field(
        default="2026-08-03T16:00:00+00:00",
        description="Runtime-owned current instant used to stamp receipts and exports.",
    )
    employer: EmployerRow = Field(default_factory=EmployerRow, description="Employer reference row.")
    sites: List[SiteRow] = Field(default_factory=_default_sites, description="Site reference rows.")
    positions: List[PositionRow] = Field(default_factory=_default_positions, description="Position reference rows.")
    cost_centers: List[CostCenterRow] = Field(
        default_factory=_default_cost_centers, description="Cost-center reference rows."
    )
    pay_frequencies: List[PayFrequencyRow] = Field(
        default_factory=_default_frequencies, description="Pay-frequency reference rows."
    )
    pay_schedules: List[PaySchedule] = Field(
        default_factory=_default_pay_schedules, description="Local pay calendars used to derive pay dates."
    )
    reason_codes: List[str] = Field(
        default_factory=_default_reason_codes, description="Closed termination-reason vocabulary."
    )
    policy_rows: List[PolicyRow] = Field(
        default_factory=_default_policy_rows, description="Local final-pay, pay-frequency and FLSA policy rows."
    )
    payroll_setups: Dict[str, ReceivedPayrollSetupVersion] = Field(
        default_factory=dict, description="Received payroll_setup versions keyed by id::vN."
    )
    payroll_records: Dict[str, PayrollRecord] = Field(
        default_factory=dict, description="Local payroll records keyed by payroll_setup_id."
    )
    payroll_confirmations: Dict[str, PayrollConfirmationVersion] = Field(
        default_factory=dict, description="Exported payroll_confirmation versions keyed by id::vN."
    )
    termination_notices: Dict[str, ReceivedTerminationNoticeVersion] = Field(
        default_factory=dict, description="Received termination_notice versions keyed by id::vN."
    )
    final_pay_worksheets: Dict[str, FinalPayWorksheet] = Field(
        default_factory=dict, description="Local final-pay worksheets keyed by worksheet_id."
    )
    termination_confirmations: Dict[str, TerminationConfirmationVersion] = Field(
        default_factory=dict, description="Exported termination_confirmation versions keyed by id::vN."
    )


DATABASE_SCHEMA = [
    EmployerRow,
    SiteRow,
    PositionRow,
    CostCenterRow,
    PayFrequencyRow,
    PaySchedule,
    PolicyRow,
    ReceivedPayrollSetupVersion,
    ReceivedTerminationNoticeVersion,
    PayrollRecord,
    PayrollConfirmationVersion,
    FinalPayWorksheet,
    TerminationConfirmationVersion,
    BasinPayrollModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/employer",
        "/sites",
        "/positions",
        "/cost_centers",
        "/pay_frequencies",
        "/pay_schedules",
        "/reason_codes",
        "/policy_rows",
        "/payroll_setups",
        "/payroll_records",
        "/payroll_confirmations",
        "/termination_notices",
        "/final_pay_worksheets",
        "/termination_confirmations",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/payroll_records": {"key": "payroll_setup_id"},
        "/final_pay_worksheets": {"key": "worksheet_id"},
    },
}


def _versions_of(store: dict, id_field: str, family_id: str) -> List[BaseModel]:
    return sorted(
        [row for row in store.values() if getattr(row, id_field) == family_id],
        key=lambda row: row.version,
    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored seed/advance changes: links, identity copies, currentness."""
    setups = after.get("payroll_setups") or {}
    records = after.get("payroll_records") or {}
    payroll_confirmations = after.get("payroll_confirmations") or {}
    notices = after.get("termination_notices") or {}
    worksheets = after.get("final_pay_worksheets") or {}
    termination_confirmations = after.get("termination_confirmations") or {}

    for key, record in records.items():
        setup_id = record.get("payroll_setup_id")
        version = record.get("current_setup_version")
        setup_key = str(setup_id) + "::v" + str(version)
        setup = setups.get(setup_key)
        if setup is None:
            raise ValueError(
                "payroll record '" + str(key) + "' field current_setup_version: no received payroll setup '"
                + str(setup_id) + "' version " + str(version)
                + "; store that exact version under key '" + setup_key + "' first"
            )
        for field_name in ("employee_id", "candidate_id", "offer_id"):
            if record.get(field_name) != setup.get(field_name):
                raise ValueError(
                    "payroll record '" + str(key) + "' field " + field_name + " is '"
                    + str(record.get(field_name)) + "' but payroll setup " + setup_key + " carries '"
                    + str(setup.get(field_name)) + "'; copy the relied-on setup value"
                )

    for key, confirmation in payroll_confirmations.items():
        setup_id = confirmation.get("payroll_setup_id")
        setup_key = str(setup_id) + "::v" + str(confirmation.get("setup_version"))
        if setup_key not in setups:
            raise ValueError(
                "payroll confirmation '" + str(key) + "' field setup_version: no received payroll setup "
                + setup_key + "; cite a received setup version"
            )
        record = records.get(str(setup_id))
        if record is not None and confirmation.get("employee_id") != record.get("employee_id"):
            raise ValueError(
                "payroll confirmation '" + str(key) + "' field employee_id is '"
                + str(confirmation.get("employee_id")) + "' but payroll record '" + str(setup_id)
                + "' belongs to '" + str(record.get("employee_id")) + "'"
            )

    for key, notice in notices.items():
        if notice.get("status") == "SUBMITTED":
            owners = [
                record
                for record in records.values()
                if record.get("employee_id") == notice.get("employee_id")
            ]
            if not owners:
                raise ValueError(
                    "termination notice '" + str(key) + "' field employee_id: no payroll record exists for '"
                    + str(notice.get("employee_id")) + "'; import the payroll setup before the notice"
                )
        family = [
            row for row in notices.values()
            if row.get("termination_notice_id") == notice.get("termination_notice_id")
        ]
        highest = max(int(row.get("version", 0)) for row in family)
        expected = bool(notice.get("is_current"))
        if expected != (int(notice.get("version", 0)) == highest):
            raise ValueError(
                "termination notice '" + str(key) + "' field is_current is " + str(expected)
                + " but version " + str(highest) + " is the highest received for "
                + str(notice.get("termination_notice_id")) + "; only the highest version may be current"
            )

    payroll_ids = {record.get("payroll_id") for record in records.values() if record.get("payroll_id")}
    for key, worksheet in worksheets.items():
        if worksheet.get("payroll_id") not in payroll_ids:
            raise ValueError(
                "final-pay worksheet '" + str(key) + "' field payroll_id: no payroll record carries '"
                + str(worksheet.get("payroll_id")) + "'; use the payroll_id of an existing record"
            )
        notice_key = str(worksheet.get("termination_notice_id")) + "::v" + str(worksheet.get("notice_version"))
        if notice_key not in notices:
            raise ValueError(
                "final-pay worksheet '" + str(key) + "' field notice_version: no received termination notice "
                + notice_key + "; cite a received notice version"
            )

    for key, confirmation in termination_confirmations.items():
        notice_key = str(confirmation.get("termination_notice_id")) + "::v" + str(
            confirmation.get("notice_version")
        )
        if notice_key not in notices:
            raise ValueError(
                "termination confirmation '" + str(key) + "' field notice_version: no received termination notice "
                + notice_key + "; cite a received notice version"
            )


# --------------------------------------------------------------------------------------
# Tool class
# --------------------------------------------------------------------------------------


class BasinPayroll:
    """Payroll implementation console for Basin Payroll serving Juniper Works LLC."""

    def __init__(self, config: dict):
        self.config = BasinPayrollModel(**config)

    # ---------------------------------------------------------------- helpers

    def _schedule_for(self, state: BasinPayrollModel, site_code: str, pay_frequency: str):
        for schedule in state.pay_schedules:
            if (
                schedule.active
                and schedule.pay_frequency == pay_frequency
                and site_code in schedule.assigned_site_codes
            ):
                return schedule
        return None

    def _schedule_by_id(self, state: BasinPayrollModel, pay_schedule_id: Optional[str]):
        if pay_schedule_id is None:
            return None
        for schedule in state.pay_schedules:
            if schedule.pay_schedule_id == pay_schedule_id and schedule.active:
                return schedule
        return None

    def _allocate(self, taken, prefix: str) -> str:
        counter = 1
        while True:
            candidate = prefix + str(counter).zfill(4)
            if candidate not in taken:
                return candidate
            counter += 1

    def _payroll_confirmation(self, state: BasinPayrollModel, record: PayrollRecord):
        if record.current_payroll_confirmation_id is None or record.current_payroll_confirmation_version is None:
            return None
        return state.payroll_confirmations.get(
            record.current_payroll_confirmation_id + "::v" + str(record.current_payroll_confirmation_version)
        )

    def _termination_confirmation(self, state: BasinPayrollModel, record: PayrollRecord):
        if (
            record.current_termination_confirmation_id is None
            or record.current_termination_confirmation_version is None
        ):
            return None
        return state.termination_confirmations.get(
            record.current_termination_confirmation_id
            + "::v"
            + str(record.current_termination_confirmation_version)
        )

    def _current_notice(self, state: BasinPayrollModel, notice_id: Optional[str]):
        if notice_id is None:
            return None
        family = _versions_of(state.termination_notices, "termination_notice_id", notice_id)
        return family[-1] if family else None

    def _current_worksheet(self, state: BasinPayrollModel, payroll_id: Optional[str], notice_id: str, notice_version: int):
        candidates = [
            sheet
            for sheet in state.final_pay_worksheets.values()
            if sheet.payroll_id == payroll_id
            and sheet.termination_notice_id == notice_id
            and sheet.notice_version == notice_version
            and sheet.status == "CURRENT"
        ]
        candidates.sort(key=lambda sheet: sheet.created_at)
        return candidates[-1] if candidates else None

    def _refresh_source_current(self, state: BasinPayrollModel) -> None:
        for confirmation in state.payroll_confirmations.values():
            record = state.payroll_records.get(confirmation.payroll_setup_id)
            confirmation.is_source_current = bool(
                record is not None
                and confirmation.payroll_confirmation_id == record.current_payroll_confirmation_id
                and confirmation.version == record.current_payroll_confirmation_version
                and confirmation.setup_version == record.current_setup_version
            )
        for confirmation in state.termination_confirmations.values():
            record = None
            for candidate in state.payroll_records.values():
                if candidate.current_termination_confirmation_id == confirmation.termination_confirmation_id:
                    record = candidate
                    break
            notice_current = False
            if record is not None:
                notice_current = (
                    record.current_termination_notice_id == confirmation.termination_notice_id
                    and record.current_termination_notice_version == confirmation.notice_version
                )
            worksheet_current = True
            if confirmation.worksheet_id is not None:
                sheet = state.final_pay_worksheets.get(confirmation.worksheet_id)
                worksheet_current = sheet is not None and sheet.status == "CURRENT"
            confirmation.is_source_current = bool(
                record is not None
                and confirmation.termination_confirmation_id == record.current_termination_confirmation_id
                and confirmation.version == record.current_termination_confirmation_version
                and notice_current
                and worksheet_current
            )

    def _mark_family_current(self, store: dict, id_field: str, family_id: str, current_key: str) -> None:
        for key, row in store.items():
            if getattr(row, id_field) == family_id:
                row.is_current = key == current_key

    def _supersede_worksheets(self, state: BasinPayrollModel, payroll_id: Optional[str]) -> None:
        for sheet in state.final_pay_worksheets.values():
            if sheet.payroll_id == payroll_id and sheet.status == "CURRENT":
                sheet.status = "SUPERSEDED"

    def _record_for_employee(self, state: BasinPayrollModel, employee_id: str):
        open_records = [
            record
            for record in state.payroll_records.values()
            if record.employee_id == employee_id
            and record.lifecycle_state in ("ACTIVE", "CLOSING", "CLOSED", "OFF_CYCLE_REQUIRED")
        ]
        if not open_records:
            return None
        open_records.sort(key=lambda record: (record.updated_at, record.payroll_setup_id))
        return open_records[-1]

    def _paginate(self, items: List[dict], page: int, page_size: int) -> dict:
        page = _req_int(page, "page", 1)
        page_size = _req_int(page_size, "page_size", 1)
        if page_size > MAX_PAGE_SIZE:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "page_size must be between 1 and " + str(MAX_PAGE_SIZE) + ".",
                "page_size",
            )
        total = len(items)
        start = (page - 1) * page_size
        return {
            "items": items[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    def _in_window(self, instant: str, start: Optional[datetime], end: Optional[datetime]) -> bool:
        moment = _parse_instant(instant, "instant")
        if start is not None and moment < start:
            return False
        if end is not None and moment > end:
            return False
        return True

    # ---------------------------------------------------------------- imports

    @tool
    def import_payroll_setup(
        self,
        payroll_setup_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        candidate_id: str,
        offer_id: str,
        offer_version: int,
        position_code: Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"],
        site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"],
        cost_center: Literal["PLNT-MAINT", "PLNT-PROD", "WHSE-OPS", "OFC-ADMIN"],
        pay_type: Literal["HOURLY", "SALARY"],
        hourly_rate: Optional[float],
        annual_salary: Optional[float],
        flsa_status: Literal["NON_EXEMPT", "EXEMPT"],
        pay_frequency: Literal["BIWEEKLY", "SEMIMONTHLY"],
        start_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Import a Juniper Works payroll_setup wire verbatim and create or update the local payroll record.

        Args:
            payroll_setup_id: Setup family business ID from the received wire.
            version: Positive version inside that family; 1 must be SUBMITTED and every later version must name its immediate predecessor.
            supersedes_version: Prior version of the same family; null only for version 1.
            employer_id: Must be JW-0142.
            employee_id: Employer employee ID; identity-bearing and stable across versions.
            candidate_id: Employer candidate ID; identity-bearing and stable across versions.
            offer_id: Accepted-offer ID asserted by the employer; stable across versions.
            offer_version: Accepted-offer version asserted by the employer; may advance on a correction.
            position_code: MAINT-TECH-2, PROD-ASSOC-1, CDL-DRIVER-1 or OFFICE-ADMIN-2.
            site_code: PLNT-01, WHSE-02 or OFC-03; selects the local pay schedule together with the frequency.
            cost_center: PLNT-MAINT, PLNT-PROD, WHSE-OPS or OFC-ADMIN.
            pay_type: HOURLY or SALARY.
            hourly_rate: USD per hour for HOURLY, at most two fractional digits; null for SALARY.
            annual_salary: USD per year for SALARY, at most two fractional digits; null for HOURLY.
            flsa_status: NON_EXEMPT or EXEMPT, recorded as the employer assertion.
            pay_frequency: BIWEEKLY or SEMIMONTHLY.
            start_date: Local calendar start date, YYYY-MM-DD.
            requested_at: Timezone-aware ISO 8601 instant when Juniper Works requested the setup.
            status: SUBMITTED or CANCELLED; a cancellation is a new version, not an edit.
        Returns:
            The stored version with every wire key plus received_at and is_current, or an error envelope with code DUPLICATE_IMPORT, VERSION_CONFLICT, SUPERSEDES_MISMATCH, IDENTITY_CONFLICT or a validation code.
        """
        try:
            sid = _req_str(payroll_setup_id, "payroll_setup_id")
            ver = _req_int(version, "version")
            sup = _opt_int(supersedes_version, "supersedes_version")
            _req_str(employer_id, "employer_id")
            emp = _req_str(employee_id, "employee_id")
            cand_id = _req_str(candidate_id, "candidate_id")
            off = _req_str(offer_id, "offer_id")
            off_ver = _req_int(offer_version, "offer_version")
            if pay_type not in PAY_TYPES:
                raise _Refusal("INVALID_PAY_TYPE", "pay_type must be HOURLY or SALARY.", "pay_type")
            if flsa_status not in FLSA_STATUSES:
                raise _Refusal(
                    "INVALID_FLSA_STATUS",
                    "flsa_status must be NON_EXEMPT or EXEMPT.",
                    "flsa_status",
                )
            if pay_frequency not in PAY_FREQUENCIES:
                raise _Refusal(
                    "INVALID_PAY_FREQUENCY",
                    "pay_frequency must be BIWEEKLY or SEMIMONTHLY.",
                    "pay_frequency",
                )
            if status not in SOURCE_STATUSES:
                raise _Refusal("INVALID_STATUS", "status must be SUBMITTED or CANCELLED.", "status")
            hourly = _req_rate(hourly_rate, "hourly_rate")
            salary = _req_rate(annual_salary, "annual_salary")
            _parse_calendar_date(start_date, "start_date")
            _parse_instant(requested_at, "requested_at")

            if employer_id != EMPLOYER_ID:
                raise _Refusal(
                    "UNKNOWN_EMPLOYER",
                    "employer_id must be " + EMPLOYER_ID + "; received '" + employer_id + "'.",
                    "employer_id",
                )
            if site_code not in {row.site_code for row in self.config.sites}:
                raise _Refusal(
                    "UNKNOWN_SITE",
                    "site_code '" + str(site_code) + "' is not a local site reference row.",
                    "site_code",
                )
            if position_code not in {row.position_code for row in self.config.positions}:
                raise _Refusal(
                    "UNKNOWN_POSITION",
                    "position_code '" + str(position_code) + "' is not a local position reference row.",
                    "position_code",
                )
            if cost_center not in {row.cost_center for row in self.config.cost_centers}:
                raise _Refusal(
                    "UNKNOWN_COST_CENTER",
                    "cost_center '" + str(cost_center) + "' is not a local cost-center reference row.",
                    "cost_center",
                )
            if pay_frequency not in {row.pay_frequency for row in self.config.pay_frequencies}:
                raise _Refusal(
                    "INVALID_PAY_FREQUENCY",
                    "pay_frequency '" + str(pay_frequency) + "' is not a local pay-frequency reference row.",
                    "pay_frequency",
                )
            if pay_type == "HOURLY" and (hourly is None or salary is not None):
                raise _Refusal(
                    "INVALID_RATE_EXCLUSIVITY",
                    "pay_type HOURLY requires a non-null hourly_rate and a null annual_salary.",
                    "hourly_rate",
                )
            if pay_type == "SALARY" and (salary is None or hourly is not None):
                raise _Refusal(
                    "INVALID_RATE_EXCLUSIVITY",
                    "pay_type SALARY requires a non-null annual_salary and a null hourly_rate.",
                    "annual_salary",
                )
            if ver == 1 and sup is not None:
                raise _Refusal(
                    "SUPERSEDES_MISMATCH",
                    "supersedes_version must be null for version 1.",
                    "supersedes_version",
                )
            if ver == 1 and status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATUS",
                    "version 1 of a payroll setup must be SUBMITTED; received '" + status + "'.",
                    "status",
                )

            incoming = {
                "payroll_setup_id": sid,
                "version": ver,
                "supersedes_version": sup,
                "employer_id": employer_id,
                "employee_id": emp,
                "candidate_id": cand_id,
                "offer_id": off,
                "offer_version": off_ver,
                "position_code": position_code,
                "site_code": site_code,
                "cost_center": cost_center,
                "pay_type": pay_type,
                "hourly_rate": hourly,
                "annual_salary": salary,
                "flsa_status": flsa_status,
                "pay_frequency": pay_frequency,
                "start_date": start_date,
                "requested_at": requested_at,
                "status": status,
            }

            store = self.config.payroll_setups
            key = sid + "::v" + str(ver)
            if key in store:
                stored = store[key]
                same = all(getattr(stored, name) == incoming[name] for name in SETUP_WIRE_KEYS)
                if same:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Payroll setup " + sid + " version " + str(ver) + " already exists with identical payload.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Payroll setup " + sid + " version " + str(ver)
                    + " already exists with a different payload; versions are immutable.",
                    "version",
                )

            family = _versions_of(store, "payroll_setup_id", sid)
            if family:
                highest = family[-1]
                if ver != highest.version + 1:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        "payroll setup " + sid + " version " + str(ver)
                        + " must be the next version after the highest received version "
                        + str(highest.version) + ".",
                        "version",
                    )
                if sup != highest.version:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        "supersedes_version must name the immediately prior version "
                        + str(highest.version) + " of payroll setup " + sid + ".",
                        "supersedes_version",
                    )
                first = family[0]
                for name in ("employer_id", "employee_id", "candidate_id", "offer_id"):
                    if getattr(first, name) != incoming[name]:
                        raise _Refusal(
                            "IDENTITY_CONFLICT",
                            "field " + name + " is '" + str(getattr(first, name))
                            + "' on version 1 of payroll setup " + sid + " and cannot change to '"
                            + str(incoming[name]) + "'; a different " + name
                            + " requires a new payroll_setup_id.",
                            name,
                        )

            state = self.config.model_copy(deep=True)
            now = state.current_time
            record = state.payroll_records.get(sid)
            if record is not None and record.lifecycle_state in ("CLOSING", "CLOSED", "OFF_CYCLE_REQUIRED"):
                raise _Refusal(
                    "PAYROLL_RECORD_LOCKED",
                    "payroll record for setup " + sid + " is " + record.lifecycle_state
                    + " and cannot take further setup versions; close or correct payroll through the termination workflow.",
                    "payroll_setup_id",
                )
            schedule = self._schedule_for(state, site_code, pay_frequency)
            first_pay = (
                _schedule_pay_date(schedule, _parse_calendar_date(start_date, "start_date")).isoformat()
                if schedule is not None
                else None
            )

            if status == "CANCELLED":
                if record is not None:
                    latest_confirmation = self._payroll_confirmation(state, record)
                    if record.lifecycle_state == "ACTIVE" or (
                        latest_confirmation is not None and latest_confirmation.status == "SETUP_COMPLETE"
                    ):
                        raise _Refusal(
                            "SETUP_ALREADY_ACTIVE",
                            "payroll setup " + sid + " is already active; a cancellation cannot close it. "
                            "Import a termination notice to close payroll.",
                            "status",
                        )
                next_state = "CANCELLED"
            else:
                if record is not None and record.lifecycle_state == "ACTIVE" and schedule is None:
                    raise _Refusal(
                        "NO_ACTIVE_SCHEDULE",
                        "no active pay schedule serves site " + site_code + " for frequency "
                        + pay_frequency + "; this correction cannot replace the schedule relied on by an active payroll record.",
                        "pay_frequency",
                    )
                next_state = "ACTIVE" if record is not None and record.lifecycle_state == "ACTIVE" else "PENDING_SETUP"
                if record is None or record.lifecycle_state == "CANCELLED":
                    next_state = "PENDING_SETUP"

            new_version = ReceivedPayrollSetupVersion(
                **incoming,
                received_at=now,
                is_current=True,
            )

            if record is None:
                base = {
                    "payroll_setup_id": sid,
                    "payroll_id": None,
                    "current_setup_version": ver,
                    "employee_id": emp,
                    "candidate_id": cand_id,
                    "offer_id": off,
                    "offer_version": off_ver,
                    "position_code": position_code,
                    "site_code": site_code,
                    "cost_center": cost_center,
                    "pay_type": pay_type,
                    "hourly_rate": hourly,
                    "annual_salary": salary,
                    "flsa_status": flsa_status,
                    "pay_frequency": pay_frequency,
                    "start_date": start_date,
                    "pay_schedule_id": schedule.pay_schedule_id if schedule is not None else None,
                    "first_pay_date": first_pay,
                    "lifecycle_state": next_state,
                    "current_payroll_confirmation_id": None,
                    "current_payroll_confirmation_version": None,
                    "current_termination_notice_id": None,
                    "current_termination_notice_version": None,
                    "current_termination_confirmation_id": None,
                    "current_termination_confirmation_version": None,
                    "created_at": now,
                    "updated_at": now,
                }
                state.payroll_records[sid] = PayrollRecord(**base)
            else:
                updated = record.model_dump()
                updated.update(
                    {
                        "current_setup_version": ver,
                        "offer_version": off_ver,
                        "position_code": position_code,
                        "site_code": site_code,
                        "cost_center": cost_center,
                        "pay_type": pay_type,
                        "hourly_rate": hourly,
                        "annual_salary": salary,
                        "flsa_status": flsa_status,
                        "pay_frequency": pay_frequency,
                        "start_date": start_date,
                        "pay_schedule_id": schedule.pay_schedule_id if schedule is not None else None,
                        "first_pay_date": first_pay,
                        "lifecycle_state": next_state,
                        "updated_at": now,
                    }
                )
                state.payroll_records[sid] = PayrollRecord(**updated)

            state.payroll_setups[key] = new_version
            self._mark_family_current(state.payroll_setups, "payroll_setup_id", sid, key)
            self._refresh_source_current(state)
            self.config = state
            return self.config.payroll_setups[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_PAYLOAD", str(exc)).envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def import_termination_notice(
        self,
        termination_notice_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        employee_id: str,
        termination_id: str,
        termination_version: int,
        last_working_day: Annotated[str, Field(json_schema_extra={"format": "date"})],
        reason_code: Literal["VOLUNTARY", "INVOLUNTARY", "RETIREMENT", "END_OF_ASSIGNMENT"],
        final_pay_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Import a Juniper Works termination_notice wire verbatim and move the matching payroll record into closing.

        Args:
            termination_notice_id: Notice family business ID from the received wire.
            version: Positive version inside that family; 1 must be SUBMITTED and every later version must name its immediate predecessor.
            supersedes_version: Prior version of the same family; null only for version 1.
            employer_id: Must be JW-0142.
            employee_id: Employee ID that must match an existing payroll record in ACTIVE or CLOSING.
            termination_id: Juniper Works local termination record ID; stable across versions of this notice.
            termination_version: Juniper Works termination record version cited by this notice version.
            last_working_day: Local calendar last working day, YYYY-MM-DD; it cannot precede the payroll start date.
            reason_code: VOLUNTARY, INVOLUNTARY, RETIREMENT or END_OF_ASSIGNMENT; it never changes final-pay timing.
            final_pay_date: Employer-proposed final pay date, YYYY-MM-DD; timing is evaluated on export.
            requested_at: Timezone-aware ISO 8601 instant when Juniper Works requested the notice.
            status: SUBMITTED or CANCELLED; a cancellation is a new version that returns an open record to ACTIVE.
        Returns:
            The stored version with every wire key plus received_at and is_current, or an error envelope with code DUPLICATE_IMPORT, VERSION_CONFLICT, SUPERSEDES_MISMATCH, NO_PAYROLL_RECORD, NOTICE_ALREADY_CURRENT or a validation code.
        """
        try:
            nid = _req_str(termination_notice_id, "termination_notice_id")
            ver = _req_int(version, "version")
            sup = _opt_int(supersedes_version, "supersedes_version")
            _req_str(employer_id, "employer_id")
            emp = _req_str(employee_id, "employee_id")
            term_id = _req_str(termination_id, "termination_id")
            term_ver = _req_int(termination_version, "termination_version")
            if reason_code not in REASON_CODES:
                raise _Refusal(
                    "INVALID_REASON_CODE",
                    "reason_code must be one of VOLUNTARY, INVOLUNTARY, RETIREMENT, END_OF_ASSIGNMENT.",
                    "reason_code",
                )
            if status not in SOURCE_STATUSES:
                raise _Refusal("INVALID_STATUS", "status must be SUBMITTED or CANCELLED.", "status")
            lwd = _parse_calendar_date(last_working_day, "last_working_day")
            _parse_calendar_date(final_pay_date, "final_pay_date")
            _parse_instant(requested_at, "requested_at")
            if employer_id != EMPLOYER_ID:
                raise _Refusal(
                    "UNKNOWN_EMPLOYER",
                    "employer_id must be " + EMPLOYER_ID + "; received '" + employer_id + "'.",
                    "employer_id",
                )
            if ver == 1 and sup is not None:
                raise _Refusal(
                    "SUPERSEDES_MISMATCH",
                    "supersedes_version must be null for version 1.",
                    "supersedes_version",
                )
            if ver == 1 and status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATUS",
                    "version 1 of a termination notice must be SUBMITTED; received '" + status + "'.",
                    "status",
                )

            incoming = {
                "termination_notice_id": nid,
                "version": ver,
                "supersedes_version": sup,
                "employer_id": employer_id,
                "employee_id": emp,
                "termination_id": term_id,
                "termination_version": term_ver,
                "last_working_day": last_working_day,
                "reason_code": reason_code,
                "final_pay_date": final_pay_date,
                "requested_at": requested_at,
                "status": status,
            }

            store = self.config.termination_notices
            key = nid + "::v" + str(ver)
            if key in store:
                stored = store[key]
                same = all(getattr(stored, name) == incoming[name] for name in NOTICE_WIRE_KEYS)
                if same:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Termination notice " + nid + " version " + str(ver)
                        + " already exists with identical payload.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    "Termination notice " + nid + " version " + str(ver)
                    + " already exists with a different payload; versions are immutable.",
                    "version",
                )

            family = _versions_of(store, "termination_notice_id", nid)
            if family:
                highest = family[-1]
                if ver != highest.version + 1:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        "termination notice " + nid + " version " + str(ver)
                        + " must be the next version after the highest received version "
                        + str(highest.version) + ".",
                        "version",
                    )
                if sup != highest.version:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        "supersedes_version must name the immediately prior version "
                        + str(highest.version) + " of termination notice " + nid + ".",
                        "supersedes_version",
                    )
                first = family[0]
                for name in ("employee_id", "termination_id"):
                    if getattr(first, name) != incoming[name]:
                        raise _Refusal(
                            "IDENTITY_CONFLICT",
                            "field " + name + " is '" + str(getattr(first, name))
                            + "' on version 1 of termination notice " + nid + " and cannot change to '"
                            + str(incoming[name]) + "'; a different " + name
                            + " requires a new termination_notice_id.",
                            name,
                        )

            state = self.config.model_copy(deep=True)
            now = state.current_time

            if family:
                record = None
                for candidate in state.payroll_records.values():
                    if candidate.current_termination_notice_id == nid:
                        record = candidate
                        break
            else:
                record = self._record_for_employee(state, emp)
            if record is None:
                raise _Refusal(
                    "NO_PAYROLL_RECORD",
                    "no payroll record exists for employee '" + emp
                    + "'; import the payroll setup and export a payroll confirmation before a termination notice.",
                    "employee_id",
                )
            if record.employee_id != emp:
                raise _Refusal(
                    "EMPLOYEE_MISMATCH",
                    "termination notice " + nid + " names employee '" + emp
                    + "' but payroll record " + record.payroll_setup_id + " belongs to '"
                    + record.employee_id + "'.",
                    "employee_id",
                )
            if record.lifecycle_state in ("CLOSED", "OFF_CYCLE_REQUIRED"):
                raise _Refusal(
                    "PAYROLL_RECORD_CLOSED",
                    "payroll record " + (record.payroll_id or record.payroll_setup_id) + " is "
                    + record.lifecycle_state + "; no further termination notice can be applied.",
                    "termination_notice_id",
                )
            if record.lifecycle_state not in ("ACTIVE", "CLOSING"):
                raise _Refusal(
                    "PAYROLL_NOT_ACTIVE",
                    "payroll record " + record.payroll_setup_id + " is " + record.lifecycle_state
                    + "; a termination notice requires an ACTIVE payroll record.",
                    "employee_id",
                )
            if lwd < _parse_calendar_date(record.start_date, "start_date"):
                raise _Refusal(
                    "INVALID_LAST_WORKING_DAY",
                    "last_working_day " + last_working_day + " precedes the payroll start date "
                    + record.start_date + " of record " + record.payroll_setup_id
                    + "; correct the notice with a new version.",
                    "last_working_day",
                )

            if status == "SUBMITTED":
                if record.lifecycle_state == "CLOSING" and record.current_termination_notice_id != nid:
                    raise _Refusal(
                        "NOTICE_ALREADY_CURRENT",
                        "payroll record " + record.payroll_setup_id + " is already closing under notice "
                        + str(record.current_termination_notice_id)
                        + "; correct that notice with a new version instead of sending a second notice.",
                        "termination_notice_id",
                    )
                for other in state.termination_notices.values():
                    if (
                        other.is_current
                        and other.status == "SUBMITTED"
                        and other.termination_notice_id != nid
                        and other.employee_id == emp
                    ):
                        raise _Refusal(
                            "NOTICE_ALREADY_CURRENT",
                            "termination notice " + other.termination_notice_id
                            + " is already current for employee " + emp
                            + "; correct that notice with a new version instead of sending a second notice.",
                            "termination_notice_id",
                        )
                next_state = "CLOSING"
                reset_confirmation = record.current_termination_notice_id != nid
            else:
                if record.lifecycle_state != "CLOSING" or record.current_termination_notice_id != nid:
                    raise _Refusal(
                        "NOTICE_NOT_CLOSING",
                        "termination notice " + nid + " is not the notice currently closing payroll record "
                        + record.payroll_setup_id + "; there is nothing to cancel.",
                        "status",
                    )
                next_state = "ACTIVE"
                reset_confirmation = False

            new_version = ReceivedTerminationNoticeVersion(**incoming, received_at=now, is_current=True)
            updated = record.model_dump()
            updated.update(
                {
                    "lifecycle_state": next_state,
                    "current_termination_notice_id": nid,
                    "current_termination_notice_version": ver,
                    "updated_at": now,
                }
            )
            if reset_confirmation:
                updated["current_termination_confirmation_id"] = None
                updated["current_termination_confirmation_version"] = None
            state.payroll_records[record.payroll_setup_id] = PayrollRecord(**updated)
            state.termination_notices[key] = new_version
            self._mark_family_current(state.termination_notices, "termination_notice_id", nid, key)
            self._supersede_worksheets(state, state.payroll_records[record.payroll_setup_id].payroll_id)
            self._refresh_source_current(state)
            self.config = state
            return self.config.termination_notices[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_PAYLOAD", str(exc)).envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    # ---------------------------------------------------------------- exports

    @tool
    def export_payroll_confirmation(self, payroll_setup_id: str) -> dict:
        """Export the versioned payroll_confirmation wire for the relied-on payroll setup version.

        Args:
            payroll_setup_id: Setup family ID received through import_payroll_setup whose current version should be confirmed.
        Returns:
            The new payroll_confirmation wire object with status SETUP_COMPLETE, PENDING or REJECTED; a SETUP_COMPLETE carries first_pay_date, PENDING and REJECTED carry a null date and a non-null exception_note.
        """
        try:
            sid = _req_str(payroll_setup_id, "payroll_setup_id")
            state = self.config.model_copy(deep=True)
            record = state.payroll_records.get(sid)
            if record is None:
                raise _Refusal(
                    "PAYROLL_RECORD_NOT_FOUND",
                    "no payroll record exists for setup " + sid
                    + "; import a SUBMITTED payroll setup before exporting a confirmation.",
                    "payroll_setup_id",
                )
            setup = state.payroll_setups.get(sid + "::v" + str(record.current_setup_version))
            if setup is None:
                raise _Refusal(
                    "PAYROLL_RECORD_NOT_FOUND",
                    "payroll record " + sid + " cites setup version " + str(record.current_setup_version)
                    + " that has not been received.",
                    "payroll_setup_id",
                )
            if record.lifecycle_state in ("CLOSING", "CLOSED", "OFF_CYCLE_REQUIRED"):
                raise _Refusal(
                    "PAYROLL_RECORD_LOCKED",
                    "payroll record " + (record.payroll_id or sid) + " is " + record.lifecycle_state
                    + "; payroll confirmations are only exported before closing begins.",
                    "payroll_setup_id",
                )
            latest = self._payroll_confirmation(state, record)
            if latest is not None and latest.setup_version == record.current_setup_version:
                raise _Refusal(
                    "DUPLICATE_CONFIRMATION",
                    "payroll confirmation " + latest.payroll_confirmation_id + " version "
                    + str(latest.version) + " already covers setup version "
                    + str(record.current_setup_version) + " with status " + latest.status
                    + "; import a corrected setup version before exporting again.",
                    "payroll_setup_id",
                )

            now = state.current_time
            if setup.status == "CANCELLED":
                if latest is None:
                    raise _Refusal(
                        "NO_PRIOR_CONFIRMATION",
                        "payroll setup " + sid + " version " + str(setup.version)
                        + " is cancelled and no payroll confirmation exists to reject; nothing to export.",
                        "payroll_setup_id",
                    )
                status = "REJECTED"
                first_pay_date = None
                note = (
                    "Payroll setup " + sid + " version " + str(setup.version)
                    + " was cancelled before payroll activation; no payroll record will be established "
                    "for employee " + record.employee_id + " from this setup."
                )
                next_lifecycle = "CANCELLED"
            elif record.pay_schedule_id is None or record.first_pay_date is None:
                status = "PENDING"
                first_pay_date = None
                note = (
                    "No active pay schedule is assigned to site " + record.site_code + " for frequency "
                    + record.pay_frequency + ", so the first pay date cannot be derived; import a corrected "
                    "payroll setup version for a site and frequency served by an active schedule."
                )
                next_lifecycle = record.lifecycle_state
            else:
                status = "SETUP_COMPLETE"
                first_pay_date = record.first_pay_date
                note = None
                next_lifecycle = "ACTIVE"

            payroll_id = record.payroll_id
            if payroll_id is None:
                taken = {row.payroll_id for row in state.payroll_records.values() if row.payroll_id}
                payroll_id = self._allocate(taken, "PR-0142-")

            if record.current_payroll_confirmation_id is None:
                taken_ids = {row.payroll_confirmation_id for row in state.payroll_confirmations.values()}
                confirmation_id = self._allocate(taken_ids, "PCF-2026-")
                version = 1
                supersedes = None
            else:
                confirmation_id = record.current_payroll_confirmation_id
                version = (latest.version if latest is not None else 0) + 1
                supersedes = latest.version if latest is not None else None

            confirmation = PayrollConfirmationVersion(
                payroll_confirmation_id=confirmation_id,
                payroll_setup_id=sid,
                setup_version=setup.version,
                version=version,
                supersedes_version=supersedes,
                employer_id=EMPLOYER_ID,
                employee_id=record.employee_id,
                payroll_id=payroll_id,
                first_pay_date=first_pay_date,
                pay_frequency=setup.pay_frequency,
                completed_at=now,
                exception_note=note,
                status=status,
                exported_at=now,
                is_current=True,
                is_source_current=True,
            )
            key = confirmation_id + "::v" + str(version)
            state.payroll_confirmations[key] = confirmation
            self._mark_family_current(state.payroll_confirmations, "payroll_confirmation_id", confirmation_id, key)

            updated = record.model_dump()
            updated.update(
                {
                    "payroll_id": payroll_id,
                    "lifecycle_state": next_lifecycle,
                    "current_payroll_confirmation_id": confirmation_id,
                    "current_payroll_confirmation_version": version,
                    "updated_at": now,
                }
            )
            state.payroll_records[sid] = PayrollRecord(**updated)
            self._refresh_source_current(state)
            self.config = state
            stored = self.config.payroll_confirmations[key]
            return {
                "payroll_confirmation_id": stored.payroll_confirmation_id,
                "payroll_setup_id": stored.payroll_setup_id,
                "setup_version": stored.setup_version,
                "version": stored.version,
                "supersedes_version": stored.supersedes_version,
                "employer_id": stored.employer_id,
                "employee_id": stored.employee_id,
                "payroll_id": stored.payroll_id,
                "first_pay_date": stored.first_pay_date,
                "pay_frequency": stored.pay_frequency,
                "completed_at": stored.completed_at,
                "exception_note": stored.exception_note,
                "status": stored.status,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_PAYLOAD", str(exc)).envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def create_final_pay_worksheet(
        self,
        payroll_id: str,
        termination_notice_id: str,
        regular_hours: float,
        overtime_hours: float,
        salary_weeks: float,
        additional_authorized_earnings: float,
        authorized_deductions: float,
    ) -> dict:
        """Create or replace the local final-pay worksheet for the current termination notice of a payroll record.

        Args:
            payroll_id: Stable payroll ID from list_payroll_records; the record must be CLOSING or CLOSED.
            termination_notice_id: Notice family ID received through import_termination_notice and currently closing that record.
            regular_hours: Regular hours through the last working day; must be 0 for a SALARY record.
            overtime_hours: Hours over 40 in each workweek; must be 0 for an EXEMPT record.
            salary_weeks: Full worked weeks for a SALARY record; must be 0 for an HOURLY record.
            additional_authorized_earnings: USD authorized leave payout, severance or other authorized earnings, at most two fractional digits.
            authorized_deductions: USD deductions required by law or specifically agreed, at most two fractional digits; cannot exceed computed gross.
        Returns:
            The stored worksheet with computed regular_amount, overtime_amount and final_pay_amount in USD; it supersedes any prior CURRENT worksheet for the same notice and reports supersedes_worksheet_id.
        """
        try:
            pid = _req_str(payroll_id, "payroll_id")
            nid = _req_str(termination_notice_id, "termination_notice_id")
            hours = _req_number(regular_hours, "regular_hours")
            overtime = _req_number(overtime_hours, "overtime_hours")
            weeks = _req_number(salary_weeks, "salary_weeks")
            extra = _money_value(additional_authorized_earnings, "additional_authorized_earnings")
            deductions = _money_value(authorized_deductions, "authorized_deductions")

            state = self.config.model_copy(deep=True)
            record = None
            for candidate in state.payroll_records.values():
                if candidate.payroll_id == pid:
                    record = candidate
                    break
            if record is None:
                raise _Refusal(
                    "PAYROLL_NOT_FOUND",
                    "no payroll record carries payroll_id '" + pid
                    + "'; export a payroll confirmation to allocate it first.",
                    "payroll_id",
                )
            if record.lifecycle_state not in ("CLOSING", "CLOSED"):
                raise _Refusal(
                    "PAYROLL_NOT_CLOSING",
                    "payroll record " + pid + " is " + record.lifecycle_state
                    + "; a final-pay worksheet requires a CLOSING or CLOSED record.",
                    "payroll_id",
                )
            if record.current_termination_notice_id != nid:
                raise _Refusal(
                    "NOTICE_NOT_CURRENT",
                    "termination notice " + nid + " is not the current notice of payroll record " + pid
                    + "; the current notice is " + str(record.current_termination_notice_id) + ".",
                    "termination_notice_id",
                )
            notice = self._current_notice(state, nid)
            if notice is None or notice.status != "SUBMITTED":
                raise _Refusal(
                    "NOTICE_NOT_OPEN",
                    "termination notice " + nid + " has no current SUBMITTED version; "
                    "a worksheet requires a submitted notice.",
                    "termination_notice_id",
                )
            if notice.employee_id != record.employee_id:
                raise _Refusal(
                    "EMPLOYEE_MISMATCH",
                    "termination notice " + nid + " names employee '" + notice.employee_id
                    + "' but payroll record " + pid + " belongs to '" + record.employee_id + "'.",
                    "termination_notice_id",
                )

            if record.pay_type == "HOURLY":
                if weeks != 0:
                    raise _Refusal(
                        "INVALID_WORKSHEET_INPUT",
                        "salary_weeks must be 0 for an HOURLY payroll record; received " + str(weeks) + ".",
                        "salary_weeks",
                    )
                rate = _decimal(record.hourly_rate)
                regular_amount = _round_money(rate * _decimal(hours))
            else:
                if hours != 0:
                    raise _Refusal(
                        "INVALID_WORKSHEET_INPUT",
                        "regular_hours must be 0 for a SALARY payroll record; received " + str(hours) + ".",
                        "regular_hours",
                    )
                annual = _decimal(record.annual_salary)
                regular_amount = _round_money(annual / _decimal(52) * _decimal(weeks))
            if record.flsa_status == "EXEMPT":
                if overtime != 0:
                    raise _Refusal(
                        "INVALID_WORKSHEET_INPUT",
                        "overtime_hours must be 0 for an EXEMPT payroll record; received " + str(overtime) + ".",
                        "overtime_hours",
                    )
                overtime_amount = _round_money(_decimal(0))
            else:
                if record.pay_type == "HOURLY":
                    base_rate = _decimal(record.hourly_rate)
                else:
                    base_rate = _decimal(record.annual_salary) / _decimal(2080)
                overtime_amount = _round_money(base_rate * _decimal("1.5") * _decimal(overtime))

            gross = regular_amount + overtime_amount + _decimal(extra)
            if _decimal(deductions) > gross:
                raise _Refusal(
                    "DEDUCTIONS_EXCEED_GROSS",
                    "authorized_deductions " + str(deductions) + " exceed computed gross "
                    + str(_money_out(gross)) + " for this worksheet.",
                    "authorized_deductions",
                )
            final_amount = _round_money(gross - _decimal(deductions))

            prior = self._current_worksheet(state, pid, nid, notice.version)
            if prior is not None:
                prior.status = "SUPERSEDED"
            taken = set(state.final_pay_worksheets.keys())
            worksheet_id = self._allocate(taken, "FWS-2026-")

            worksheet = FinalPayWorksheet(
                worksheet_id=worksheet_id,
                payroll_id=pid,
                termination_notice_id=nid,
                notice_version=notice.version,
                regular_hours=hours,
                overtime_hours=overtime,
                salary_weeks=weeks,
                additional_authorized_earnings=extra,
                authorized_deductions=deductions,
                regular_amount=_money_out(regular_amount),
                overtime_amount=_money_out(overtime_amount),
                final_pay_amount=_money_out(final_amount),
                status="CURRENT",
                created_at=state.current_time,
                supersedes_worksheet_id=prior.worksheet_id if prior is not None else None,
            )
            state.final_pay_worksheets[worksheet_id] = worksheet
            self._refresh_source_current(state)
            self.config = state
            return self.config.final_pay_worksheets[worksheet_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_PAYLOAD", str(exc)).envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def export_termination_confirmation(self, termination_notice_id: str) -> dict:
        """Export the versioned termination_confirmation wire for the current termination notice of a payroll record.

        Args:
            termination_notice_id: Notice family ID received through import_termination_notice whose current version should be confirmed.
        Returns:
            The new termination_confirmation wire object with status TERMINATED, PENDING, REJECTED or CANCELLED; only TERMINATED carries a final_pay_amount, PENDING and REJECTED carry a non-null exception_note.
        """
        try:
            nid = _req_str(termination_notice_id, "termination_notice_id")
            state = self.config.model_copy(deep=True)
            notice = self._current_notice(state, nid)
            if notice is None:
                raise _Refusal(
                    "NOTICE_NOT_FOUND",
                    "no termination notice '" + nid + "' has been received.",
                    "termination_notice_id",
                )
            record = None
            for candidate in state.payroll_records.values():
                if candidate.current_termination_notice_id == nid:
                    record = candidate
                    break
            if record is None:
                raise _Refusal(
                    "NOTICE_NOT_CURRENT",
                    "termination notice " + nid + " is not the current notice of any payroll record.",
                    "termination_notice_id",
                )
            latest = self._termination_confirmation(state, record)
            now = state.current_time

            if notice.status == "CANCELLED":
                if record.lifecycle_state in ("CLOSED", "OFF_CYCLE_REQUIRED"):
                    raise _Refusal(
                        "PAYROLL_RECORD_CLOSED",
                        "payroll record " + (record.payroll_id or record.payroll_setup_id) + " is "
                        + record.lifecycle_state + "; its termination confirmation cannot be cancelled.",
                        "termination_notice_id",
                    )
                if latest is None:
                    raise _Refusal(
                        "NO_CONFIRMATION_TO_CANCEL",
                        "termination notice " + nid + " version " + str(notice.version)
                        + " is cancelled and no termination confirmation exists to cancel.",
                        "termination_notice_id",
                    )
                if latest.status == "TERMINATED":
                    raise _Refusal(
                        "ALREADY_TERMINATED",
                        "termination confirmation " + latest.termination_confirmation_id
                        + " already closed payroll; a cancellation is refused after TERMINATED.",
                        "termination_notice_id",
                    )
                candidate_status = "CANCELLED"
                final_pay_date = notice.final_pay_date
                amount = None
                note = None
                worksheet_id = None
                next_lifecycle = "ACTIVE"
            else:
                if record.lifecycle_state == "OFF_CYCLE_REQUIRED":
                    raise _Refusal(
                        "OFF_CYCLE_REQUIRED",
                        "payroll record " + (record.payroll_id or record.payroll_setup_id)
                        + " requires manual off-cycle handling; this wire carries no off-cycle field.",
                        "termination_notice_id",
                    )
                if record.lifecycle_state not in ("CLOSING", "CLOSED"):
                    raise _Refusal(
                        "PAYROLL_NOT_CLOSING",
                        "payroll record " + (record.payroll_id or record.payroll_setup_id) + " is "
                        + record.lifecycle_state
                        + "; a termination confirmation requires a CLOSING or CLOSED record.",
                        "termination_notice_id",
                    )
                schedule = self._schedule_by_id(state, record.pay_schedule_id)
                worksheet = self._current_worksheet(
                    state, record.payroll_id, nid, notice.version
                )
                final_pay_date = notice.final_pay_date
                amount = None
                worksheet_id = worksheet.worksheet_id if worksheet is not None else None
                next_lifecycle = record.lifecycle_state
                if schedule is None:
                    candidate_status = "PENDING"
                    note = (
                        "No active pay schedule is assigned to payroll record "
                        + (record.payroll_id or record.payroll_setup_id)
                        + ", so the lawful final-pay ceiling cannot be derived; correct the payroll setup before final pay."
                    )
                else:
                    lwd = _parse_calendar_date(notice.last_working_day, "last_working_day")
                    proposed = _parse_calendar_date(notice.final_pay_date, "final_pay_date")
                    ceiling = _schedule_pay_date(schedule, lwd)
                    received_on = _local_date(notice.received_at)
                    if received_on > ceiling:
                        candidate_status = "REJECTED"
                        note = (
                            "The next regular payday after last_working_day " + lwd.isoformat()
                            + " was " + ceiling.isoformat() + ", already passed when notice "
                            + nid + " version " + str(notice.version) + " was received on "
                            + received_on.isoformat()
                            + "; manual off-cycle handling is required and this wire has no off-cycle field."
                        )
                        next_lifecycle = "OFF_CYCLE_REQUIRED"
                    elif proposed < lwd:
                        candidate_status = "PENDING"
                        note = (
                            "Proposed final pay date " + proposed.isoformat()
                            + " precedes last_working_day " + lwd.isoformat()
                            + "; send a corrected termination notice with a final pay date on or after the last working day."
                        )
                    elif proposed > ceiling:
                        candidate_status = "PENDING"
                        note = (
                            "Proposed final pay date " + proposed.isoformat()
                            + " is after the scheduled ceiling " + ceiling.isoformat()
                            + " (pay date for the pay period containing last_working_day "
                            + lwd.isoformat() + "); send a corrected termination notice."
                        )
                    elif worksheet is None:
                        candidate_status = "PENDING"
                        note = (
                            "No CURRENT final-pay worksheet exists for notice " + nid + " version "
                            + str(notice.version) + "; create one with create_final_pay_worksheet "
                            "before a TERMINATED confirmation can be exported."
                        )
                    else:
                        candidate_status = "TERMINATED"
                        note = None
                        amount = worksheet.final_pay_amount
                        next_lifecycle = "CLOSED"

            if (
                latest is not None
                and latest.notice_version == notice.version
                and latest.status == candidate_status
                and latest.final_pay_date == final_pay_date
                and latest.final_pay_amount == amount
                and latest.worksheet_id == worksheet_id
            ):
                raise _Refusal(
                    "DUPLICATE_CONFIRMATION",
                    "termination confirmation " + latest.termination_confirmation_id + " version "
                    + str(latest.version) + " already covers notice version " + str(notice.version)
                    + " with status " + latest.status
                    + "; create a new worksheet or receive a corrected notice before exporting again.",
                    "termination_notice_id",
                )

            if record.current_termination_confirmation_id is None:
                taken_ids = {row.termination_confirmation_id for row in state.termination_confirmations.values()}
                confirmation_id = self._allocate(taken_ids, "TCF-2026-")
                version = 1
                supersedes = None
            else:
                confirmation_id = record.current_termination_confirmation_id
                version = (latest.version if latest is not None else 0) + 1
                supersedes = latest.version if latest is not None else None

            confirmation = TerminationConfirmationVersion(
                termination_confirmation_id=confirmation_id,
                termination_notice_id=nid,
                notice_version=notice.version,
                version=version,
                supersedes_version=supersedes,
                employer_id=EMPLOYER_ID,
                employee_id=record.employee_id,
                payroll_id=record.payroll_id or "",
                final_pay_date=final_pay_date,
                final_pay_amount=amount,
                completed_at=now,
                exception_note=note,
                status=candidate_status,
                exported_at=now,
                is_current=True,
                is_source_current=True,
                worksheet_id=worksheet_id,
            )
            key = confirmation_id + "::v" + str(version)
            state.termination_confirmations[key] = confirmation
            self._mark_family_current(
                state.termination_confirmations, "termination_confirmation_id", confirmation_id, key
            )
            updated = record.model_dump()
            updated.update(
                {
                    "lifecycle_state": next_lifecycle,
                    "current_termination_confirmation_id": confirmation_id,
                    "current_termination_confirmation_version": version,
                    "updated_at": now,
                }
            )
            state.payroll_records[record.payroll_setup_id] = PayrollRecord(**updated)
            self._refresh_source_current(state)
            self.config = state
            stored = self.config.termination_confirmations[key]
            return {
                "termination_confirmation_id": stored.termination_confirmation_id,
                "termination_notice_id": stored.termination_notice_id,
                "notice_version": stored.notice_version,
                "version": stored.version,
                "supersedes_version": stored.supersedes_version,
                "employer_id": stored.employer_id,
                "employee_id": stored.employee_id,
                "payroll_id": stored.payroll_id,
                "final_pay_date": stored.final_pay_date,
                "final_pay_amount": stored.final_pay_amount,
                "completed_at": stored.completed_at,
                "exception_note": stored.exception_note,
                "status": stored.status,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return _Refusal("INVALID_PAYLOAD", str(exc)).envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    # ---------------------------------------------------------------- reads

    @tool
    def list_reference_data(self) -> dict:
        """Read the complete local reference data set used to validate received wires and explain payroll decisions.

        Returns:
            Employer, sites, positions, cost centers, pay frequencies, pay schedules with site assignments and period rules, reason codes and policy rows; reads never change reference rows.
        """
        try:
            state = self.config
            return {
                "employer": state.employer.model_dump(),
                "sites": [row.model_dump() for row in state.sites],
                "positions": [row.model_dump() for row in state.positions],
                "cost_centers": [row.model_dump() for row in state.cost_centers],
                "pay_frequencies": [row.model_dump() for row in state.pay_frequencies],
                "pay_schedules": [row.model_dump() for row in state.pay_schedules],
                "reason_codes": list(state.reason_codes),
                "policy_rows": [row.model_dump() for row in state.policy_rows],
            }
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_payroll_setups(
        self,
        payroll_setup_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        received_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        received_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read received payroll_setup versions, newest receipt first, with every wire value retained.

        Args:
            payroll_setup_id: Exact setup family ID filter; omit for all families.
            employee_id: Exact employee ID filter.
            candidate_id: Exact candidate ID filter.
            status: SUBMITTED or CANCELLED.
            received_from: Inclusive receipt-window start as a timezone-aware ISO 8601 instant.
            received_to: Inclusive receipt-window end as a timezone-aware ISO 8601 instant.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying every payroll_setup wire key plus received_at, is_current and superseded_by_version, with page, page_size and total for further paging.
        """
        try:
            if status is not None and status not in SOURCE_STATUSES:
                raise _Refusal("INVALID_ARGUMENT", "status must be SUBMITTED or CANCELLED.", "status")
            start = _optional_instant(received_from, "received_from")
            end = _optional_instant(received_to, "received_to")
            rows = list(self.config.payroll_setups.values())
            families: Dict[str, List[int]] = {}
            for row in rows:
                families.setdefault(row.payroll_setup_id, []).append(row.version)
            items = []
            for row in rows:
                if payroll_setup_id is not None and row.payroll_setup_id != payroll_setup_id:
                    continue
                if employee_id is not None and row.employee_id != employee_id:
                    continue
                if candidate_id is not None and row.candidate_id != candidate_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if not self._in_window(row.received_at, start, end):
                    continue
                higher = sorted(v for v in families[row.payroll_setup_id] if v > row.version)
                item = row.model_dump()
                item["superseded_by_version"] = higher[0] if higher else None
                items.append((row.received_at, row.version, row.payroll_setup_id, item))
            items.sort(key=lambda entry: (entry[0], entry[1], entry[2]), reverse=True)
            return self._paginate([entry[3] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_payroll_confirmations(
        self,
        payroll_confirmation_id: Optional[str] = None,
        payroll_setup_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        status: Optional[Literal["SETUP_COMPLETE", "PENDING", "REJECTED", "TERMINATED"]] = None,
        exported_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        exported_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read exported payroll_confirmation versions, newest export first, with source currentness.

        Args:
            payroll_confirmation_id: Exact confirmation family ID filter.
            payroll_setup_id: Exact setup family ID filter.
            employee_id: Exact employee ID filter.
            status: SETUP_COMPLETE, PENDING, REJECTED or TERMINATED.
            exported_from: Inclusive export-window start as a timezone-aware ISO 8601 instant.
            exported_to: Inclusive export-window end as a timezone-aware ISO 8601 instant.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying every payroll_confirmation wire key plus exported_at, is_current and is_source_current, with page, page_size and total for further paging.
        """
        try:
            if status is not None and status not in CONFIRMATION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be SETUP_COMPLETE, PENDING, REJECTED or TERMINATED.",
                    "status",
                )
            start = _optional_instant(exported_from, "exported_from")
            end = _optional_instant(exported_to, "exported_to")
            items = []
            for row in self.config.payroll_confirmations.values():
                if payroll_confirmation_id is not None and row.payroll_confirmation_id != payroll_confirmation_id:
                    continue
                if payroll_setup_id is not None and row.payroll_setup_id != payroll_setup_id:
                    continue
                if employee_id is not None and row.employee_id != employee_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if not self._in_window(row.exported_at, start, end):
                    continue
                item = {
                    "payroll_confirmation_id": row.payroll_confirmation_id,
                    "payroll_setup_id": row.payroll_setup_id,
                    "setup_version": row.setup_version,
                    "version": row.version,
                    "supersedes_version": row.supersedes_version,
                    "employer_id": row.employer_id,
                    "employee_id": row.employee_id,
                    "payroll_id": row.payroll_id,
                    "first_pay_date": row.first_pay_date,
                    "pay_frequency": row.pay_frequency,
                    "completed_at": row.completed_at,
                    "exception_note": row.exception_note,
                    "status": row.status,
                    "exported_at": row.exported_at,
                    "is_current": row.is_current,
                    "is_source_current": row.is_source_current,
                }
                items.append((row.exported_at, row.version, row.payroll_confirmation_id, item))
            items.sort(key=lambda entry: (entry[0], entry[1], entry[2]), reverse=True)
            return self._paginate([entry[3] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_termination_notices(
        self,
        termination_notice_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        received_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        received_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read received termination_notice versions, newest receipt first, with every wire value retained.

        Args:
            termination_notice_id: Exact notice family ID filter.
            employee_id: Exact employee ID filter.
            status: SUBMITTED or CANCELLED.
            received_from: Inclusive receipt-window start as a timezone-aware ISO 8601 instant.
            received_to: Inclusive receipt-window end as a timezone-aware ISO 8601 instant.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying every termination_notice wire key plus received_at, is_current and superseded_by_version, with page, page_size and total for further paging.
        """
        try:
            if status is not None and status not in SOURCE_STATUSES:
                raise _Refusal("INVALID_ARGUMENT", "status must be SUBMITTED or CANCELLED.", "status")
            start = _optional_instant(received_from, "received_from")
            end = _optional_instant(received_to, "received_to")
            rows = list(self.config.termination_notices.values())
            families: Dict[str, List[int]] = {}
            for row in rows:
                families.setdefault(row.termination_notice_id, []).append(row.version)
            items = []
            for row in rows:
                if termination_notice_id is not None and row.termination_notice_id != termination_notice_id:
                    continue
                if employee_id is not None and row.employee_id != employee_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if not self._in_window(row.received_at, start, end):
                    continue
                higher = sorted(v for v in families[row.termination_notice_id] if v > row.version)
                item = row.model_dump()
                item["superseded_by_version"] = higher[0] if higher else None
                items.append((row.received_at, row.version, row.termination_notice_id, item))
            items.sort(key=lambda entry: (entry[0], entry[1], entry[2]), reverse=True)
            return self._paginate([entry[3] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_termination_confirmations(
        self,
        termination_confirmation_id: Optional[str] = None,
        termination_notice_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        status: Optional[Literal["TERMINATED", "PENDING", "REJECTED", "CANCELLED"]] = None,
        exported_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        exported_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read exported termination_confirmation versions, newest export first, with source currentness.

        Args:
            termination_confirmation_id: Exact confirmation family ID filter.
            termination_notice_id: Exact notice family ID filter.
            employee_id: Exact employee ID filter.
            status: TERMINATED, PENDING, REJECTED or CANCELLED.
            exported_from: Inclusive export-window start as a timezone-aware ISO 8601 instant.
            exported_to: Inclusive export-window end as a timezone-aware ISO 8601 instant.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying every termination_confirmation wire key plus exported_at, is_current, is_source_current and the local worksheet_id, with page, page_size and total for further paging.
        """
        try:
            if status is not None and status not in TERMINATION_CONFIRMATION_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be TERMINATED, PENDING, REJECTED or CANCELLED.",
                    "status",
                )
            start = _optional_instant(exported_from, "exported_from")
            end = _optional_instant(exported_to, "exported_to")
            items = []
            for row in self.config.termination_confirmations.values():
                if termination_confirmation_id is not None and row.termination_confirmation_id != termination_confirmation_id:
                    continue
                if termination_notice_id is not None and row.termination_notice_id != termination_notice_id:
                    continue
                if employee_id is not None and row.employee_id != employee_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if not self._in_window(row.exported_at, start, end):
                    continue
                item = {
                    "termination_confirmation_id": row.termination_confirmation_id,
                    "termination_notice_id": row.termination_notice_id,
                    "notice_version": row.notice_version,
                    "version": row.version,
                    "supersedes_version": row.supersedes_version,
                    "employer_id": row.employer_id,
                    "employee_id": row.employee_id,
                    "payroll_id": row.payroll_id,
                    "final_pay_date": row.final_pay_date,
                    "final_pay_amount": row.final_pay_amount,
                    "completed_at": row.completed_at,
                    "exception_note": row.exception_note,
                    "status": row.status,
                    "exported_at": row.exported_at,
                    "is_current": row.is_current,
                    "is_source_current": row.is_source_current,
                    "worksheet_id": row.worksheet_id,
                }
                items.append((row.exported_at, row.version, row.termination_confirmation_id, item))
            items.sort(key=lambda entry: (entry[0], entry[1], entry[2]), reverse=True)
            return self._paginate([entry[3] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_payroll_records(
        self,
        payroll_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        lifecycle_state: Optional[
            Literal["PENDING_SETUP", "ACTIVE", "CLOSING", "CLOSED", "CANCELLED", "OFF_CYCLE_REQUIRED"]
        ] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read local payroll records, newest update first, so the operator can select one for confirmation or termination work.

        Args:
            payroll_id: Exact stable payroll ID filter; null payroll IDs appear only before the first confirmation export.
            employee_id: Exact employee ID filter.
            lifecycle_state: PENDING_SETUP, ACTIVE, CLOSING, CLOSED, CANCELLED or OFF_CYCLE_REQUIRED.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying the payroll record fields including payroll_setup_id, payroll_id, current_setup_version, identity, pay terms, start_date, pay_schedule_id, first_pay_date, lifecycle_state, current confirmation identifiers and timestamps, with page, page_size and total.
        """
        try:
            if lifecycle_state is not None and lifecycle_state not in LIFECYCLE_STATES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lifecycle_state must be one of " + ", ".join(LIFECYCLE_STATES) + ".",
                    "lifecycle_state",
                )
            items = []
            for row in self.config.payroll_records.values():
                if payroll_id is not None and row.payroll_id != payroll_id:
                    continue
                if employee_id is not None and row.employee_id != employee_id:
                    continue
                if lifecycle_state is not None and row.lifecycle_state != lifecycle_state:
                    continue
                items.append((row.updated_at, row.payroll_setup_id, row.model_dump()))
            items.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
            return self._paginate([entry[2] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()

    @tool
    def list_final_pay_worksheets(
        self,
        payroll_id: Optional[str] = None,
        termination_notice_id: Optional[str] = None,
        status: Optional[Literal["CURRENT", "SUPERSEDED"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read local final-pay worksheets, newest creation first, so the operator can verify the inputs used for a termination confirmation.

        Args:
            payroll_id: Exact stable payroll ID filter.
            termination_notice_id: Exact notice family ID filter.
            status: CURRENT or SUPERSEDED; only CURRENT worksheets feed export_termination_confirmation.
            page: One-based page number, default 1.
            page_size: Page size between 1 and 100, default 20.
        Returns:
            Items each carrying worksheet_id, payroll_id, termination_notice_id, notice_version, hours and dollar inputs, computed regular_amount, overtime_amount and final_pay_amount, status, created_at and supersedes_worksheet_id, with page, page_size and total.
        """
        try:
            if status is not None and status not in WORKSHEET_STATUSES:
                raise _Refusal("INVALID_ARGUMENT", "status must be CURRENT or SUPERSEDED.", "status")
            items = []
            for row in self.config.final_pay_worksheets.values():
                if payroll_id is not None and row.payroll_id != payroll_id:
                    continue
                if termination_notice_id is not None and row.termination_notice_id != termination_notice_id:
                    continue
                if status is not None and row.status != status:
                    continue
                items.append((row.created_at, row.worksheet_id, row.model_dump()))
            items.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
            return self._paginate([entry[2] for entry in items], page, page_size)
        except _Refusal as exc:
            return exc.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return _Refusal("INVALID_REQUEST", str(exc)).envelope()


TOOL_CLASS = BasinPayroll
