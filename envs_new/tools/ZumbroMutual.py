"""Zumbro Mutual auto-claims adjuster desk (Rochester, Minnesota, 2026 storm season).

The insurer-side member of the RochesterCollision network: it holds the policy and the
collision claim, exports versioned claim assignments, imports body-shop estimates and
supplements, issues versioned repair authorizations, imports repair completions and
exports payment advices.  It owns no repair work, parts, shipments or rentals.
"""

import math
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# constants and small pure helpers
# --------------------------------------------------------------------------------------

CENTS = Decimal("0.01")
ZERO = Decimal("0.00")
TIME_ZONE_NAME = "America/Chicago"

try:  # pragma: no cover - depends on tzdata availability
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo(TIME_ZONE_NAME)
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None


class _CentralFallback(tzinfo):
    """US Central time under the 2026 DST rules; used only when tzdata is absent."""

    @staticmethod
    def _is_dst(dt: Optional[datetime]) -> bool:
        if dt is None:
            return False
        year = dt.year
        march = date(year, 3, 8)
        while march.weekday() != 6:
            march += timedelta(days=1)
        november = date(year, 11, 1)
        while november.weekday() != 6:
            november += timedelta(days=1)
        return march <= dt.date() < november

    def utcoffset(self, dt: Optional[datetime]) -> timedelta:
        return timedelta(hours=-5) if self._is_dst(dt) else timedelta(hours=-6)

    def dst(self, dt: Optional[datetime]) -> timedelta:
        return timedelta(hours=1) if self._is_dst(dt) else timedelta(0)

    def tzname(self, dt: Optional[datetime]) -> str:
        return "CDT" if self._is_dst(dt) else "CST"


def _chicago() -> tzinfo:
    return _CHICAGO_TZ if _CHICAGO_TZ is not None else _CentralFallback()


def _chicago_date(moment: datetime) -> date:
    return moment.astimezone(_chicago()).date()


def _ts_dt(value: str) -> datetime:
    """Lenient parse used for ordering comparisons of already-stored values."""
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _dec(value: Union[int, float, str]) -> Decimal:
    return Decimal(str(value))


def _money(value: Union[int, float, str]) -> Decimal:
    return _dec(value).quantize(CENTS, rounding=ROUND_HALF_UP)


def _amount_eq(left: Union[int, float], right: Union[int, float]) -> bool:
    return _money(left) == _money(right)


def _r2(value: Union[int, float]) -> float:
    return float(_money(value))


class Refusal(Exception):
    """A controlled refusal: the request was not accepted and no state was written."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_payload(exc: Refusal) -> dict:
    error = {"code": exc.code, "message": exc.message}
    if exc.field is not None:
        error["field"] = exc.field
    return {"error": error, "success": False}


def _require_enum_filter(value: object, allowed: List[str], field: str) -> None:
    """Validate an optional closed-vocabulary filter argument at call time."""
    if value is None:
        return
    if not isinstance(value, str) or value not in allowed:
        raise Refusal(
            "INVALID_FILTER",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a non-empty string; received {value!r}.",
            field,
        )
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer (JSON number without a fraction); received {value!r}.",
            field,
        )
    return value


def _require_num(value: object, field: str) -> Union[int, float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a finite JSON number; received {value!r}.",
            field,
        )
    if not math.isfinite(float(value)):
        raise Refusal(
            "INVALID_ARGUMENT", f"{field} must be finite; received {value!r}.", field
        )
    return value


def _require_money(value: object, field: str) -> Decimal:
    _require_num(value, field)
    amount = _dec(value)
    if amount != amount.quantize(CENTS, rounding=ROUND_HALF_UP):
        raise Refusal(
            "INVALID_AMOUNT",
            f"{field} must be a USD amount with at most two decimals; received {value!r}.",
            field,
        )
    return amount.quantize(CENTS)


def _require_non_negative_money(value: object, field: str) -> Decimal:
    amount = _require_money(value, field)
    if amount < ZERO:
        raise Refusal(
            "INVALID_AMOUNT", f"{field} must not be negative; received {value!r}.", field
        )
    return amount


def _parse_ts(value: object, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp string such as 2026-04-16T14:05:00Z; received {value!r}.",
            field,
        )
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise Refusal(
            "INVALID_TIMESTAMP",
            f"{field} is not a valid ISO 8601 timestamp; accepted form is 2026-04-16T14:05:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be ISO 8601 UTC (a trailing Z or +00:00 offset); received {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _reason_or_none(value: object) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal(
            "INVALID_ARGUMENT",
            f"decision_reason/supplement_reason must be a string or null; received {value!r}.",
            "decision_reason",
        )
    return None if value.strip() == "" else value


def _add_business_days(cfg: "MainModel", start: date, count: int) -> date:
    calendar = cfg.business_calendar
    weekends = set(calendar.weekend_days)
    holidays = set(calendar.holiday_dates)
    cursor = start
    added = 0
    while added < count:
        cursor = cursor + timedelta(days=1)
        if cursor.weekday() in weekends or cursor.isoformat() in holidays:
            continue
        added += 1
    return cursor


def _subtotal_of(items: List["EstimateLineItem"]) -> Decimal:
    running = Decimal("0")
    for item in items:
        running += _dec(item.labor_hours) * _dec(item.labor_rate) + _dec(item.part_price)
    return running.quantize(CENTS, rounding=ROUND_HALF_UP)


def _validate_line_items(raw: object) -> List["EstimateLineItem"]:
    if not isinstance(raw, list) or not raw:
        raise Refusal(
            "INVALID_LINE_ITEMS",
            "line_items must be a non-empty array of objects with keys line_number (integer), "
            "description (string), part_number (string or null), labor_hours (decimal hours), "
            "labor_rate (USD per hour) and part_price (USD).",
            "line_items",
        )
    items: List[EstimateLineItem] = []
    seen = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise Refusal(
                "INVALID_LINE_ITEMS",
                f"line_items[{index}] must be an object; received {entry!r}.",
                "line_items",
            )
        number = _require_int(entry.get("line_number"), f"line_items[{index}].line_number")
        if number < 1:
            raise Refusal(
                "INVALID_LINE_ITEMS",
                f"line_items[{index}].line_number must be 1 or greater; received {number}.",
                "line_items",
            )
        if number in seen:
            raise Refusal(
                "INVALID_LINE_ITEMS",
                f"line_items[{index}].line_number {number} is duplicated; each line_number must appear once.",
                "line_items",
            )
        seen.add(number)
        description = _require_str(entry.get("description"), f"line_items[{index}].description")
        part_number = entry.get("part_number")
        if part_number is not None and not isinstance(part_number, str):
            raise Refusal(
                "INVALID_LINE_ITEMS",
                f"line_items[{index}].part_number must be a string or null; received {part_number!r}.",
                "line_items",
            )
        hours = _require_num(entry.get("labor_hours"), f"line_items[{index}].labor_hours")
        if float(hours) < 0:
            raise Refusal(
                "INVALID_LINE_ITEMS",
                f"line_items[{index}].labor_hours must not be negative; received {hours!r}.",
                "line_items",
            )
        rate = _require_non_negative_money(entry.get("labor_rate"), f"line_items[{index}].labor_rate")
        price = _require_non_negative_money(entry.get("part_price"), f"line_items[{index}].part_price")
        items.append(
            EstimateLineItem(
                line_number=number,
                description=description,
                part_number=part_number,
                labor_hours=float(hours),
                labor_rate=float(rate),
                part_price=float(price),
            )
        )
    return items


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------


class Policy(BaseModel):
    policy_id: str = Field(default="", description="Policy identifier; opening value POL-AUTO-7714.")
    named_insured: str = Field(default="", description="Named insured; opening value Dana Whitfield.")
    vehicle_vin: str = Field(default="", description="Insured vehicle VIN; opening value 1FTFW1E50MFA12345.")
    vehicle_make: str = Field(default="", description="Vehicle make; opening value Ford.")
    vehicle_model: str = Field(default="", description="Vehicle model; opening value F-150.")
    vehicle_year: int = Field(default=0, ge=0, description="Vehicle model year; opening value 2021.")
    coverage_type: Literal["COLLISION"] = Field(
        default="COLLISION", description="Coverage type; only COLLISION is handled by this desk."
    )
    deductible_amount: float = Field(
        default=0.0, ge=0, description="Collision deductible in USD with two decimals; opening value 500.00."
    )
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    term_start: str = Field(
        default="2026-01-01", description="Policy term start date on the America/Chicago calendar (YYYY-MM-DD)."
    )
    term_end: str = Field(
        default="2026-12-31", description="Policy term end date on the America/Chicago calendar (YYYY-MM-DD)."
    )
    loss_state: Literal["MN"] = Field(default="MN", description="Loss jurisdiction; always MN.")
    status: Literal["ACTIVE"] = Field(default="ACTIVE", description="Policy status; only ACTIVE is defined.")


class Claim(BaseModel):
    claim_id: str = Field(default="", description="Claim identifier; fixed on every downstream wire.")
    policy_id: str = Field(default="", description="Owning policy identifier.")
    insured_name: str = Field(default="", description="Insured name copied from the policy.")
    vehicle_vin: str = Field(default="", description="Claim vehicle VIN; must match the policy and assignment.")
    vehicle_make: str = Field(default="", description="Vehicle make.")
    vehicle_model: str = Field(default="", description="Vehicle model.")
    vehicle_year: int = Field(default=0, ge=0, description="Vehicle model year.")
    loss_date: str = Field(default="", description="America/Chicago calendar date of loss (YYYY-MM-DD).")
    notification_date: str = Field(
        default="", description="America/Chicago calendar date claim notification starts the statutory clocks."
    )
    assigned_shop_id: str = Field(default="", description="Chosen repair facility; authoritative assigned_shop_id.")


class ClaimAssignment(BaseModel):
    row_key: str = Field(default="", description="Local storage key of this versioned row.")
    assignment_id: str = Field(default="", description="Assignment identifier; opening value ASN-2026-0042.")
    assignment_version: int = Field(default=1, ge=1, description="Version counter for this assignment_id.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this assignment_id; null means version 1."
    )
    claim_id: str = Field(default="", description="Claim this assignment covers; fixed across versions.")
    policy_id: str = Field(default="", description="Policy supplying coverage and deductible.")
    insured_name: str = Field(default="", description="Insured name copied from the policy/claim.")
    vehicle_vin: str = Field(default="", description="Vehicle VIN copied from the claim/policy.")
    vehicle_make: str = Field(default="", description="Vehicle make copied from the claim/policy.")
    vehicle_model: str = Field(default="", description="Vehicle model copied from the claim/policy.")
    vehicle_year: int = Field(default=0, ge=0, description="Vehicle model year copied from the claim/policy.")
    loss_date: str = Field(default="", description="America/Chicago loss date copied from the claim.")
    deductible_amount: float = Field(default=0.0, ge=0, description="Deductible in USD copied from the policy.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    assigned_shop_id: str = Field(default="", description="Chosen shop; equals the claim's assigned_shop_id.")
    assigned_at: str = Field(default="", description="ISO 8601 UTC assignment event time; fixed across versions.")
    status: Literal["SENT"] = Field(default="SENT", description="Assignment wire status; only SENT is defined.")
    is_current: bool = Field(default=False, description="Local flag: the claim's current assignment row.")
    superseded_by_assignment_id: Optional[str] = Field(
        default=None,
        description="Local replacement pointer: the assignment_id that replaced this row, or null while current.",
    )


class EstimateLineItem(BaseModel):
    line_number: int = Field(default=1, ge=1, description="Line number within the estimate; unique per estimate.")
    description: str = Field(default="", description="Line description as sent by the shop.")
    part_number: Optional[str] = Field(default=None, description="Part number, or null for a labor-only line.")
    labor_hours: float = Field(default=0.0, ge=0, description="Labor hours on this line, decimal hours.")
    labor_rate: float = Field(default=0.0, ge=0, description="Labor rate in USD per hour.")
    part_price: float = Field(default=0.0, ge=0, description="Part price in USD on this line.")


class ReceivedEstimate(BaseModel):
    row_key: str = Field(default="", description="Local storage key of this versioned row.")
    estimate_id: str = Field(default="", description="Estimate/supplement chain identifier.")
    estimate_version: int = Field(default=1, ge=1, description="Version counter; the highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this estimate_id; null means version 1."
    )
    claim_id: str = Field(default="", description="Claim this estimate supports; fixed across versions.")
    assignment_id: str = Field(default="", description="Assignment answered by this estimate; fixed across versions.")
    shop_id: str = Field(default="", description="Estimating shop; equals the assignment's assigned_shop_id.")
    vehicle_vin: str = Field(default="", description="Vehicle VIN; matches claim and assignment.")
    estimate_type: Literal["INITIAL", "SUPPLEMENT"] = Field(
        default="INITIAL", description="INITIAL or SUPPLEMENT; version 1 is always INITIAL."
    )
    supplement_reason: Optional[str] = Field(
        default=None, description="Reason for a SUPPLEMENT; null for INITIAL."
    )
    line_items: List[EstimateLineItem] = Field(
        default_factory=list, description="Estimate line items as sent on the wire."
    )
    subtotal: float = Field(default=0.0, description="Line-item arithmetic total in two-decimal USD.")
    tax_amount: float = Field(default=0.0, description="Shop-supplied tax in two-decimal USD.")
    total_amount: float = Field(default=0.0, description="subtotal plus tax_amount in two-decimal USD.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC submission event time; fixed across versions.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal for the estimate_id."
    )
    received_at: str = Field(default="", description="Local ISO 8601 UTC import time; never on the wire.")
    is_current: bool = Field(default=False, description="Local flag: the claim's current estimate row.")


class RepairAuthorization(BaseModel):
    row_key: str = Field(default="", description="Local storage key of this versioned row.")
    authorization_id: str = Field(default="", description="Authorization chain identifier.")
    authorization_version: int = Field(
        default=1, ge=1, description="Version counter for this authorization_id; highest version is current."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this authorization_id; null means version 1."
    )
    claim_id: str = Field(default="", description="Claim being decided; fixed across versions.")
    estimate_id: str = Field(default="", description="Estimate chain being decided; fixed across versions.")
    estimate_version: int = Field(default=1, ge=1, description="Exact estimate version being decided.")
    decision: Literal["APPROVED", "PARTIAL", "DENIED", "REVOKED"] = Field(
        default="APPROVED", description="APPROVED, PARTIAL, DENIED or REVOKED."
    )
    decision_reason: Optional[str] = Field(
        default=None, description="Basis for PARTIAL, DENIED or REVOKED; null for APPROVED."
    )
    approved_amount: float = Field(default=0.0, ge=0, description="Authorized USD amount with two decimals.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    issued_at: str = Field(default="", description="ISO 8601 UTC issuance event time; fixed across versions.")
    status: Literal["ISSUED", "REVOKED"] = Field(
        default="ISSUED", description="ISSUED for APPROVED/PARTIAL/DENIED, REVOKED for a revocation."
    )
    is_current: bool = Field(default=False, description="Local flag: the claim's current authorization row.")
    is_stale: bool = Field(
        default=False,
        description="Local flag: chain-current but its estimate version is no longer current, or status is REVOKED.",
    )


class ReceivedRepairCompletion(BaseModel):
    row_key: str = Field(default="", description="Local storage key of this versioned row.")
    completion_id: str = Field(default="", description="Completion chain identifier.")
    completion_version: int = Field(
        default=1, ge=1, description="Version counter for this completion_id; highest version is current."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this completion_id; null means version 1."
    )
    claim_id: str = Field(default="", description="Claim completed; fixed across versions.")
    estimate_id: str = Field(default="", description="Estimate chain completed; fixed across versions.")
    estimate_version: int = Field(default=1, ge=1, description="Estimate version completed; must be current.")
    authorization_id: str = Field(default="", description="Authorization chain relied on; fixed across versions.")
    authorization_version: int = Field(
        default=1, ge=1, description="Authorization version relied on; must be the current ISSUED version."
    )
    final_amount: float = Field(default=0.0, ge=0, description="Completed repair amount in two-decimal USD.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    completed_at: str = Field(default="", description="ISO 8601 UTC repair completion time; fixed across versions.")
    vehicle_released_at: str = Field(default="", description="ISO 8601 UTC vehicle release time.")
    status: Literal["COMPLETED"] = Field(
        default="COMPLETED", description="Completion wire status; only COMPLETED is defined."
    )
    replacement_sequence: int = Field(
        default=0,
        ge=0,
        description="Local monotonic sequence assigned when a completion_id first arrives; a higher value is later.",
    )
    superseded_by_completion_id: Optional[str] = Field(
        default=None,
        description="Local replacement pointer naming the completion_id that replaced this chain, otherwise null.",
    )
    received_at: str = Field(
        default="", description="Local ISO 8601 UTC import time; starts the payment clock; never on the wire."
    )
    is_current: bool = Field(default=False, description="Local flag: the claim's current completion row.")
    is_stale: bool = Field(
        default=False,
        description="Local flag: its authorization/estimate reference no longer matches current records.",
    )


class PaymentAdvice(BaseModel):
    row_key: str = Field(default="", description="Local storage key of this versioned row.")
    payment_id: str = Field(default="", description="Payment advice chain identifier.")
    payment_version: int = Field(
        default=1, ge=1, description="Version counter for this payment_id; highest version is current."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this payment_id; null means version 1."
    )
    claim_id: str = Field(default="", description="Claim paid; fixed across versions.")
    completion_id: str = Field(default="", description="Completion paid; fixed across versions.")
    amount: float = Field(default=0.0, ge=0, description="Paid amount in two-decimal USD.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal; always USD.")
    paid_at: str = Field(default="", description="ISO 8601 UTC payment event time; fixed across versions.")
    status: Literal["PAID"] = Field(default="PAID", description="Payment wire status; only PAID is defined.")
    is_current: bool = Field(default=False, description="Local flag: highest version of this payment_id.")
    is_stale: bool = Field(
        default=False,
        description="Local flag: its completion is no longer current or its amount no longer matches the authorization.",
    )


class BusinessCalendar(BaseModel):
    time_zone: str = Field(
        default=TIME_ZONE_NAME, description="IANA time zone used for calendar dates and business-day counting."
    )
    weekend_days: List[int] = Field(
        default_factory=lambda: [5, 6],
        description="ISO weekday numbers excluded from business-day counts (5 = Saturday, 6 = Sunday).",
    )
    holiday_dates: List[str] = Field(
        default_factory=lambda: [
            "2026-01-01",
            "2026-01-19",
            "2026-02-16",
            "2026-05-25",
            "2026-06-19",
            "2026-07-03",
            "2026-09-07",
            "2026-10-12",
            "2026-11-11",
            "2026-11-26",
            "2026-11-27",
            "2026-12-25",
        ],
        description="2026 US federal and Minnesota state holiday dates excluded from business-day counts.",
    )


def _opening_policies() -> Dict[str, Policy]:
    policies = [
        Policy(
            policy_id="POL-AUTO-7714",
            named_insured="Dana Whitfield",
            vehicle_vin="1FTFW1E50MFA12345",
            vehicle_make="Ford",
            vehicle_model="F-150",
            vehicle_year=2021,
            coverage_type="COLLISION",
            deductible_amount=500.0,
            currency="USD",
            term_start="2026-01-01",
            term_end="2026-12-31",
            loss_state="MN",
            status="ACTIVE",
        ),
        Policy(
            policy_id="POL-AUTO-7719",
            named_insured="Marcus Bell",
            vehicle_vin="5J6RW2H85KL012345",
            vehicle_make="Honda",
            vehicle_model="CR-V",
            vehicle_year=2019,
            coverage_type="COLLISION",
            deductible_amount=750.0,
            currency="USD",
            term_start="2026-01-01",
            term_end="2026-12-31",
            loss_state="MN",
            status="ACTIVE",
        ),
    ]
    return {policy.policy_id: policy for policy in policies}


def _opening_claims() -> Dict[str, Claim]:
    claims = [
        Claim(
            claim_id="CLM-2026-0142",
            policy_id="POL-AUTO-7714",
            insured_name="Dana Whitfield",
            vehicle_vin="1FTFW1E50MFA12345",
            vehicle_make="Ford",
            vehicle_model="F-150",
            vehicle_year=2021,
            loss_date="2026-04-12",
            notification_date="2026-04-12",
            assigned_shop_id="SHOP-001",
        ),
        Claim(
            claim_id="CLM-2026-0143",
            policy_id="POL-AUTO-7719",
            insured_name="Marcus Bell",
            vehicle_vin="5J6RW2H85KL012345",
            vehicle_make="Honda",
            vehicle_model="CR-V",
            vehicle_year=2019,
            loss_date="2026-04-13",
            notification_date="2026-04-13",
            assigned_shop_id="SHOP-001",
        ),
    ]
    return {claim.claim_id: claim for claim in claims}


def _opening_assignments() -> Dict[str, ClaimAssignment]:
    row = ClaimAssignment(
        row_key="ASN-2026-0042#v1",
        assignment_id="ASN-2026-0042",
        assignment_version=1,
        predecessor_version=None,
        claim_id="CLM-2026-0142",
        policy_id="POL-AUTO-7714",
        insured_name="Dana Whitfield",
        vehicle_vin="1FTFW1E50MFA12345",
        vehicle_make="Ford",
        vehicle_model="F-150",
        vehicle_year=2021,
        loss_date="2026-04-12",
        deductible_amount=500.0,
        currency="USD",
        assigned_shop_id="SHOP-001",
        assigned_at="2026-04-14T15:30:00Z",
        status="SENT",
        is_current=True,
    )
    return {row.row_key: row}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-04-15T13:00:00+00:00",
        description="Environment clock, ISO 8601 UTC; tools read it and stamp new records with it.",
    )
    policies: Dict[str, Policy] = Field(
        default_factory=_opening_policies, description="Policies keyed by policy_id."
    )
    claims: Dict[str, Claim] = Field(
        default_factory=_opening_claims, description="Claims keyed by claim_id."
    )
    assignments: Dict[str, ClaimAssignment] = Field(
        default_factory=_opening_assignments,
        description="Claim-assignment versions keyed by row_key (assignment_id plus version).",
    )
    estimates: Dict[str, ReceivedEstimate] = Field(
        default_factory=dict, description="Imported estimate/supplement versions keyed by row_key."
    )
    authorizations: Dict[str, RepairAuthorization] = Field(
        default_factory=dict, description="Repair-authorization versions keyed by row_key."
    )
    completions: Dict[str, ReceivedRepairCompletion] = Field(
        default_factory=dict, description="Imported repair-completion versions keyed by row_key."
    )
    payments: Dict[str, PaymentAdvice] = Field(
        default_factory=dict, description="Payment-advice versions keyed by row_key."
    )
    business_calendar: BusinessCalendar = Field(
        default_factory=BusinessCalendar, description="Internal reference for statutory business-day clocks."
    )
    assignment_seq: int = Field(
        default=42, ge=0, description="Last issued ASN-2026-xxxx number; the allocator takes the next free one."
    )
    authorization_seq: int = Field(
        default=87, ge=0, description="Last issued AUTH-2026-xxxx number; the allocator takes the next free one."
    )
    payment_seq: int = Field(
        default=311, ge=0, description="Last issued PAY-2026-xxxx number; the allocator takes the next free one."
    )

    @model_validator(mode="after")
    def _recompute_derived_flags(self) -> "MainModel":
        _refresh_flags(self)
        return self


# --------------------------------------------------------------------------------------
# derived-state helpers (single source of truth for currentness and staleness)
# --------------------------------------------------------------------------------------


def _chain_rows(rows: Dict[str, object], id_attr: str, version_attr: str, target: str) -> List[object]:
    return [row for row in rows.values() if getattr(row, id_attr) == target]


def _chain_current(rows: Dict[str, object], id_attr: str, version_attr: str, target: str) -> Optional[object]:
    candidates = _chain_rows(rows, id_attr, version_attr, target)
    if not candidates:
        return None
    return max(candidates, key=lambda row: getattr(row, version_attr))


def _chain_current_assignment(cfg: MainModel, assignment_id: str) -> Optional[ClaimAssignment]:
    return _chain_current(cfg.assignments, "assignment_id", "assignment_version", assignment_id)  # type: ignore[return-value]


def _chain_current_estimate(cfg: MainModel, estimate_id: str) -> Optional[ReceivedEstimate]:
    return _chain_current(cfg.estimates, "estimate_id", "estimate_version", estimate_id)  # type: ignore[return-value]


def _chain_current_authorization(cfg: MainModel, authorization_id: str) -> Optional[RepairAuthorization]:
    return _chain_current(cfg.authorizations, "authorization_id", "authorization_version", authorization_id)  # type: ignore[return-value]


def _chain_current_completion(cfg: MainModel, completion_id: str) -> Optional[ReceivedRepairCompletion]:
    return _chain_current(cfg.completions, "completion_id", "completion_version", completion_id)  # type: ignore[return-value]


def _chain_current_payment(cfg: MainModel, payment_id: str) -> Optional[PaymentAdvice]:
    return _chain_current(cfg.payments, "payment_id", "payment_version", payment_id)  # type: ignore[return-value]


def _latest_inserted(
    rows: List[object], chain_current: Callable[[object], Optional[object]]
) -> Optional[object]:
    """Return the last-inserted row that is the highest version of its own record ID.

    Currentness across distinct record IDs (replacements) follows insertion order, which is
    deterministic here and preserved through model_dump round-trips; it never depends on
    lexicographic ID ordering or on a re-stamped event time.
    """
    latest: Optional[object] = None
    for row in rows:
        current = chain_current(row)
        if current is not None and getattr(current, "row_key") == getattr(row, "row_key"):
            latest = row
    return latest


def _current_assignment(cfg: MainModel, claim_id: str) -> Optional[ClaimAssignment]:
    rows = [row for row in cfg.assignments.values() if row.claim_id == claim_id]
    return _latest_inserted(  # type: ignore[return-value]
        rows, lambda row: _chain_current_assignment(cfg, row.assignment_id)
    )


def _current_estimate(cfg: MainModel, claim_id: str) -> Optional[ReceivedEstimate]:
    rows = [row for row in cfg.estimates.values() if row.claim_id == claim_id]
    return _latest_inserted(  # type: ignore[return-value]
        rows, lambda row: _chain_current_estimate(cfg, row.estimate_id)
    )


def _current_authorization(cfg: MainModel, claim_id: str) -> Optional[RepairAuthorization]:
    rows = [row for row in cfg.authorizations.values() if row.claim_id == claim_id]
    return _latest_inserted(  # type: ignore[return-value]
        rows, lambda row: _chain_current_authorization(cfg, row.authorization_id)
    )


def _current_completion(cfg: MainModel, claim_id: str) -> Optional[ReceivedRepairCompletion]:
    rows = [row for row in cfg.completions.values() if row.claim_id == claim_id]
    return _latest_inserted(  # type: ignore[return-value]
        rows, lambda row: _chain_current_completion(cfg, row.completion_id)
    )


def _authorization_is_stale(cfg: MainModel, row: RepairAuthorization) -> bool:
    chain_current = _chain_current_authorization(cfg, row.authorization_id)
    if chain_current is None or chain_current.row_key != row.row_key:
        return False
    if row.status == "REVOKED":
        return True
    current_estimate = _current_estimate(cfg, row.claim_id)
    if current_estimate is None:
        return True
    return not (
        current_estimate.estimate_id == row.estimate_id
        and current_estimate.estimate_version == row.estimate_version
    )


def _completion_is_stale(cfg: MainModel, row: ReceivedRepairCompletion) -> bool:
    chain_current = _chain_current_completion(cfg, row.completion_id)
    if chain_current is None or chain_current.row_key != row.row_key:
        return False
    current_estimate = _current_estimate(cfg, row.claim_id)
    current_authorization = _current_authorization(cfg, row.claim_id)
    if current_estimate is None or current_authorization is None:
        return True
    if current_authorization.status != "ISSUED":
        return True
    if current_authorization.decision not in ("APPROVED", "PARTIAL"):
        return True
    if (
        current_authorization.authorization_id != row.authorization_id
        or current_authorization.authorization_version != row.authorization_version
    ):
        return True
    if (
        current_estimate.estimate_id != row.estimate_id
        or current_estimate.estimate_version != row.estimate_version
    ):
        return True
    return not _amount_eq(current_authorization.approved_amount, row.final_amount)


def _payment_is_stale(cfg: MainModel, row: PaymentAdvice) -> bool:
    chain_current = _chain_current_payment(cfg, row.payment_id)
    if chain_current is None or chain_current.row_key != row.row_key:
        return False
    current_completion = _current_completion(cfg, row.claim_id)
    if current_completion is None or current_completion.completion_id != row.completion_id:
        return True
    current_authorization = _current_authorization(cfg, row.claim_id)
    if current_authorization is None or current_authorization.status != "ISSUED":
        return True
    if current_authorization.decision not in ("APPROVED", "PARTIAL"):
        return True
    return not _amount_eq(current_authorization.approved_amount, row.amount)


def _authorization_confers_authority(cfg: MainModel, row: Optional[RepairAuthorization]) -> bool:
    """True only for a current, non-stale ISSUED APPROVED or PARTIAL authorization."""
    if row is None:
        return False
    if row.status != "ISSUED" or row.decision not in ("APPROVED", "PARTIAL"):
        return False
    return not _authorization_is_stale(cfg, row)


def _refresh_flags(cfg: MainModel) -> None:
    current_assignments = {claim_id: _current_assignment(cfg, claim_id) for claim_id in cfg.claims}
    current_estimates = {claim_id: _current_estimate(cfg, claim_id) for claim_id in cfg.claims}
    current_authorizations = {claim_id: _current_authorization(cfg, claim_id) for claim_id in cfg.claims}
    current_completions = {claim_id: _current_completion(cfg, claim_id) for claim_id in cfg.claims}

    for row in cfg.assignments.values():
        current = current_assignments.get(row.claim_id)
        row.is_current = current is not None and current.row_key == row.row_key

    for claim_key in sorted({row.claim_id for row in cfg.assignments.values()}):
        ordered = [row for row in cfg.assignments.values() if row.claim_id == claim_key]
        chain_currents = [
            row
            for row in ordered
            if _chain_current_assignment(cfg, row.assignment_id).row_key == row.row_key
        ]
        assignment_successor: Dict[str, Optional[str]] = {}
        for index, row in enumerate(chain_currents):
            assignment_successor[row.row_key] = (
                chain_currents[index + 1].assignment_id if index + 1 < len(chain_currents) else None
            )
        for row in ordered:
            chain_current = _chain_current_assignment(cfg, row.assignment_id)
            row.superseded_by_assignment_id = assignment_successor.get(chain_current.row_key)

    for row in cfg.estimates.values():
        current = current_estimates.get(row.claim_id)
        row.is_current = current is not None and current.row_key == row.row_key
    for row in cfg.authorizations.values():
        current = current_authorizations.get(row.claim_id)
        row.is_current = current is not None and current.row_key == row.row_key
    for row in cfg.completions.values():
        current = current_completions.get(row.claim_id)
        row.is_current = current is not None and current.row_key == row.row_key
    for claim_key in sorted({row.claim_id for row in cfg.completions.values()}):
        ordered = [row for row in cfg.completions.values() if row.claim_id == claim_key]
        chain_currents = [
            row
            for row in ordered
            if _chain_current_completion(cfg, row.completion_id).row_key == row.row_key
        ]
        completion_successor: Dict[str, Optional[str]] = {}
        for index, row in enumerate(chain_currents):
            completion_successor[row.row_key] = (
                chain_currents[index + 1].completion_id if index + 1 < len(chain_currents) else None
            )
        for row in ordered:
            chain_current = _chain_current_completion(cfg, row.completion_id)
            row.superseded_by_completion_id = completion_successor.get(chain_current.row_key)
    for row in cfg.payments.values():
        current = _chain_current_payment(cfg, row.payment_id)
        row.is_current = current is not None and current.row_key == row.row_key

    for row in cfg.authorizations.values():
        row.is_stale = _authorization_is_stale(cfg, row)
    for row in cfg.completions.values():
        row.is_stale = _completion_is_stale(cfg, row)
    for row in cfg.payments.values():
        row.is_stale = _payment_is_stale(cfg, row)


def _first_decision_status(cfg: MainModel, claim: Claim) -> tuple:
    """Return (first_decision_due_date, status) judged on the first decision event itself."""
    due = _add_business_days(cfg, date.fromisoformat(claim.notification_date), 30)
    earliest: Optional[datetime] = None
    for row in cfg.authorizations.values():
        if row.claim_id != claim.claim_id:
            continue
        moment = _ts_dt(row.issued_at)
        if earliest is None or moment < earliest:
            earliest = moment
    if earliest is not None:
        return due, "ON_TIME" if _chicago_date(earliest) <= due else "OVERDUE"
    today = _chicago_date(_ts_dt(cfg.current_time))
    return due, "ON_TIME" if today <= due else "OVERDUE"


def _paid_total(cfg: MainModel, claim_id: str) -> Decimal:
    total = Decimal("0")
    seen = set()
    for row in cfg.payments.values():
        if row.claim_id != claim_id or row.payment_id in seen:
            continue
        current = _chain_current_payment(cfg, row.payment_id)
        if current is None:
            continue
        seen.add(row.payment_id)
        total += _money(current.amount)
    return total.quantize(CENTS)


def _payment_timeliness(cfg: MainModel, row: PaymentAdvice) -> str:
    completion = _chain_current_completion(cfg, row.completion_id)
    if completion is None:
        return "UNKNOWN"
    due = _add_business_days(cfg, _chicago_date(_ts_dt(completion.received_at)), 5)
    return "ON_TIME" if _chicago_date(_ts_dt(row.paid_at)) <= due else "LATE"


# --------------------------------------------------------------------------------------
# wire serializers
# --------------------------------------------------------------------------------------


def _assignment_wire(row: ClaimAssignment) -> dict:
    return {
        "assignment_id": row.assignment_id,
        "assignment_version": row.assignment_version,
        "predecessor_version": row.predecessor_version,
        "claim_id": row.claim_id,
        "policy_id": row.policy_id,
        "insured_name": row.insured_name,
        "vehicle_vin": row.vehicle_vin,
        "vehicle_make": row.vehicle_make,
        "vehicle_model": row.vehicle_model,
        "vehicle_year": row.vehicle_year,
        "loss_date": row.loss_date,
        "deductible_amount": _r2(row.deductible_amount),
        "currency": row.currency,
        "assigned_shop_id": row.assigned_shop_id,
        "assigned_at": row.assigned_at,
        "status": row.status,
    }


def _line_item_wire(item: EstimateLineItem) -> dict:
    return {
        "line_number": item.line_number,
        "description": item.description,
        "part_number": item.part_number,
        "labor_hours": item.labor_hours,
        "labor_rate": _r2(item.labor_rate),
        "part_price": _r2(item.part_price),
    }


def _estimate_wire(row: ReceivedEstimate) -> dict:
    return {
        "estimate_id": row.estimate_id,
        "estimate_version": row.estimate_version,
        "predecessor_version": row.predecessor_version,
        "claim_id": row.claim_id,
        "assignment_id": row.assignment_id,
        "shop_id": row.shop_id,
        "vehicle_vin": row.vehicle_vin,
        "estimate_type": row.estimate_type,
        "supplement_reason": row.supplement_reason,
        "line_items": [_line_item_wire(item) for item in row.line_items],
        "subtotal": _r2(row.subtotal),
        "tax_amount": _r2(row.tax_amount),
        "total_amount": _r2(row.total_amount),
        "currency": row.currency,
        "submitted_at": row.submitted_at,
        "status": row.status,
    }


def _authorization_wire(row: RepairAuthorization) -> dict:
    return {
        "authorization_id": row.authorization_id,
        "authorization_version": row.authorization_version,
        "predecessor_version": row.predecessor_version,
        "claim_id": row.claim_id,
        "estimate_id": row.estimate_id,
        "estimate_version": row.estimate_version,
        "decision": row.decision,
        "decision_reason": row.decision_reason,
        "approved_amount": _r2(row.approved_amount),
        "currency": row.currency,
        "issued_at": row.issued_at,
        "status": row.status,
    }


def _completion_wire(row: ReceivedRepairCompletion) -> dict:
    return {
        "completion_id": row.completion_id,
        "completion_version": row.completion_version,
        "predecessor_version": row.predecessor_version,
        "claim_id": row.claim_id,
        "estimate_id": row.estimate_id,
        "estimate_version": row.estimate_version,
        "authorization_id": row.authorization_id,
        "authorization_version": row.authorization_version,
        "final_amount": _r2(row.final_amount),
        "currency": row.currency,
        "completed_at": row.completed_at,
        "vehicle_released_at": row.vehicle_released_at,
        "status": row.status,
    }


def _payment_wire(row: PaymentAdvice) -> dict:
    return {
        "payment_id": row.payment_id,
        "payment_version": row.payment_version,
        "predecessor_version": row.predecessor_version,
        "claim_id": row.claim_id,
        "completion_id": row.completion_id,
        "amount": _r2(row.amount),
        "currency": row.currency,
        "paid_at": row.paid_at,
        "status": row.status,
    }


def _allocate_id(prefix: str, last_seq: int, taken: set) -> tuple:
    number = last_seq + 1
    while f"{prefix}{number:04d}" in taken:
        number += 1
    return f"{prefix}{number:04d}", number


_PROHIBITED_REASON_PHRASES = (
    "shop choice",
    "choice of shop",
    "chosen shop",
    "different shop",
    "preferred shop",
    "must use our shop",
    "must use a specific shop",
    "non-network shop",
    "oem only",
    "oem parts only",
    "non-oem",
    "aftermarket part",
    "aftermarket parts",
    "original equipment only",
)


def _check_decision_basis(reason: Optional[str]) -> None:
    if reason is None:
        return
    lowered = reason.lower()
    for phrase in _PROHIBITED_REASON_PHRASES:
        if phrase in lowered:
            raise Refusal(
                "PROHIBITED_DECISION_BASIS",
                "Minnesota Statutes 72A.201 subd. 6(7) bars conditioning payment on the insured's choice of shop "
                "or on non-OEM parts other than window glass; state a repair-scope basis instead (for example "
                "pre-existing or unrelated damage).",
                "decision_reason",
            )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------


class ZumbroMutual:
    """Zumbro Mutual's auto-claims adjuster desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- produce / receive

    @tool
    def export_claim_assignment(self, claim_id: str, assigned_shop_id: str, assigned_at: str) -> dict:
        """Issue a claim-assignment wire to the claim's chosen repair facility.

        Args:
            claim_id: Claim to assign, from list_claims; the opening claim is CLM-2026-0142
                (already assigned on ASN-2026-0042 v1) and CLM-2026-0143 is unassigned.
            assigned_shop_id: Chosen facility; must equal the claim's assigned_shop_id (SHOP-001).
            assigned_at: ISO 8601 UTC assignment event time on or after 00:00 America/Chicago
                on the loss date and not later than current_time (e.g. 2026-04-14T15:30:00Z); it
                is fixed for the life of the assignment_id, so a corrected time is issued as a
                replacement assignment_id version 1 that retires the prior row.

        Returns:
            The stored assignment wire (assignment_id, assignment_version, predecessor_version,
            claim/policy/subject fields, deductible_amount, currency, assigned_shop_id,
            assigned_at, status SENT), or an error envelope whose code is DUPLICATE_ASSIGNMENT
            when the claim's current assignment already carries the same subject and assigned_at.
            The caller-supplied assigned_at is the only correction input: when it differs from the
            current row a replacement assignment_id version 1 is issued and the prior row becomes
            non-current, readable through list_claim_assignments with its
            superseded_by_assignment_id pointer naming the replacement. A replacement stays
            permitted after estimates exist: estimates citing the retired assignment_id remain
            readable and authorizable against their own fixed assignment_id, and only a new
            estimate_id must cite the new current assignment.
        """
        try:
            return self._export_claim_assignment(claim_id, assigned_shop_id, assigned_at)
        except Refusal as exc:
            return _error_payload(exc)

    @tool
    def import_estimate(
        self,
        estimate_id: str,
        estimate_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        assignment_id: str,
        shop_id: str,
        vehicle_vin: str,
        estimate_type: Literal["INITIAL", "SUPPLEMENT"],
        supplement_reason: Optional[str],
        line_items: List[Dict[str, Optional[Union[str, int, float]]]],
        subtotal: float,
        tax_amount: float,
        total_amount: float,
        currency: str,
        submitted_at: str,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Import one flat estimate or supplement wire from the repair facility.

        Args:
            estimate_id: Estimate/supplement chain identifier; a new chain starts at version 1
                only when the claim has no current estimate or its current estimate is WITHDRAWN.
            estimate_version: 1 for a new chain, otherwise exactly the current version plus one.
            predecessor_version: null for version 1, otherwise the current version of this
                estimate_id (send JSON null, not a string).
            claim_id: Claim being estimated; must match the claim's current assignment.
            assignment_id: For a new estimate_id, the claim's current assignment identifier; for a
                higher version of an existing estimate_id, that chain's fixed assignment_id (which
                may already have been replaced by a newer assignment).
            shop_id: Estimating facility; must equal the assignment's assigned_shop_id.
            vehicle_vin: Vehicle VIN; must match the claim and assignment.
            estimate_type: INITIAL or SUPPLEMENT; version 1 must be INITIAL.
            supplement_reason: Non-empty reason for a SUPPLEMENT, null for an INITIAL estimate.
            line_items: Array of objects with keys line_number (integer), description (string),
                part_number (string or null), labor_hours (decimal hours), labor_rate (USD per
                hour) and part_price (USD).
            subtotal: USD total of labour plus parts, must equal the line-item arithmetic.
            tax_amount: Shop-supplied tax in USD with two decimals (no rate is validated here).
            total_amount: subtotal plus tax_amount, two decimals.
            currency: Literal USD; any other value is refused.
            submitted_at: ISO 8601 UTC submission time, on or after assigned_at and not later
                than current_time; fixed across versions of this estimate_id.
            status: SUBMITTED, or WITHDRAWN which is terminal for that estimate_id.

        Returns:
            The stored estimate wire (estimate_id, estimate_version, predecessor_version,
            claim/assignment/shop/VIN, estimate_type, supplement_reason, line_items, subtotal,
            tax_amount, total_amount, currency, submitted_at, status), or an error envelope
            with success false; DUPLICATE_IMPORT when that version is already stored unchanged.
        """
        try:
            return self._import_estimate(
                estimate_id,
                estimate_version,
                predecessor_version,
                claim_id,
                assignment_id,
                shop_id,
                vehicle_vin,
                estimate_type,
                supplement_reason,
                line_items,
                subtotal,
                tax_amount,
                total_amount,
                currency,
                submitted_at,
                status,
            )
        except Refusal as exc:
            return _error_payload(exc)

    @tool
    def preview_authorization(self, estimate_id: str, estimate_version: int) -> dict:
        """Preview a decision on one stored estimate version without writing anything.

        Args:
            estimate_id: Estimate chain to preview, from list_estimates.
            estimate_version: Exact estimate version to preview, from list_estimates.

        Returns:
            A read-only object with estimate_id, estimate_version, is_current, estimate_status,
            arithmetic_ok with subtotal_calculated and total_calculated, the policy coverage and
            deductible, existing_authorization (the current ISSUED authorization for that exact
            version or null), proposed_decision and proposed_amount (null when a blocker exists),
            blockers, and clocks with acknowledgment_due_date, first_decision_due_date,
            first_decision_status and payment_window_business_days.
        """
        try:
            return self._preview_authorization(estimate_id, estimate_version)
        except Refusal as exc:
            return _error_payload(exc)

    @tool
    def export_repair_authorization(
        self,
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        decision: Literal["APPROVED", "PARTIAL", "DENIED", "REVOKED"],
        decision_reason: Optional[str],
        approved_amount: float,
        issued_at: str,
        authorization_id: Optional[str] = None,
    ) -> dict:
        """Issue an APPROVED, PARTIAL, DENIED or REVOKED repair authorization version.

        Args:
            claim_id: Claim being decided, from list_claims or list_estimates.
            estimate_id: Estimate chain being decided; fixed across versions of an authorization_id.
            estimate_version: Exact estimate version decided; must be the claim's current estimate
                version with status SUBMITTED for a new chain and for any non-REVOKED revision.
            decision: APPROVED (amount equals the estimate total), PARTIAL (0 < amount < total),
                DENIED (amount 0.00) or REVOKED (higher version of an existing ISSUED chain).
            decision_reason: null only for APPROVED; a non-empty basis is required for PARTIAL,
                DENIED and REVOKED and is carried on the wire.
            approved_amount: Authorized USD amount with two decimals, as constrained by decision.
            issued_at: ISO 8601 UTC issuance time on or after the estimate's submitted_at and not
                later than current_time; on a revision it must equal the chain's fixed issued_at.
            authorization_id: Existing chain to revise or revoke; omit to allocate a new
                authorization_id version 1 for this estimate version, which is accepted only when the
                claim has no current authorization chain or its highest version is REVOKED.

        Returns:
            The stored authorization wire (authorization_id, authorization_version,
            predecessor_version, claim_id, estimate_id, estimate_version, decision,
            decision_reason, approved_amount, currency, issued_at, status), or an error envelope
            whose code names the blocking rule (for example ESTIMATE_NOT_CURRENT).
        """
        try:
            return self._export_repair_authorization(
                claim_id,
                estimate_id,
                estimate_version,
                decision,
                decision_reason,
                approved_amount,
                issued_at,
                authorization_id,
            )
        except Refusal as exc:
            return _error_payload(exc)

    @tool
    def import_repair_completion(
        self,
        completion_id: str,
        completion_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        authorization_id: str,
        authorization_version: int,
        final_amount: float,
        currency: str,
        completed_at: str,
        vehicle_released_at: str,
        status: Literal["COMPLETED"],
    ) -> dict:
        """Import the repair facility's flat repair-completion wire.

        Args:
            completion_id: Completion chain identifier; a new chain starts at version 1.
            completion_version: 1 for a new chain, otherwise the current version plus one.
            predecessor_version: null for version 1, otherwise the current version (JSON null).
            claim_id: Claim completed; fixed across versions.
            estimate_id: Estimate chain completed; must be the claim's current estimate chain.
            estimate_version: Estimate version completed; must be the current version, SUBMITTED.
            authorization_id: Authorization chain relied on; fixed across versions.
            authorization_version: Authorization version relied on; must be the current ISSUED one.
            final_amount: Completed amount in USD with two decimals; must equal the authorization's
                approved_amount.
            currency: Literal USD; any other value is refused.
            completed_at: ISO 8601 UTC completion time, on or after issued_at and not later than
                current_time; fixed across versions.
            vehicle_released_at: ISO 8601 UTC release time, on or after completed_at and not later
                than current_time.
            status: COMPLETED; only that value is defined.

        Returns:
            The stored completion wire (completion_id, completion_version, predecessor_version,
            claim_id, estimate_id, estimate_version, authorization_id, authorization_version,
            final_amount, currency, completed_at, vehicle_released_at, status), or an error
            envelope; DUPLICATE_IMPORT when that version is already stored unchanged.
        """
        try:
            return self._import_repair_completion(
                completion_id,
                completion_version,
                predecessor_version,
                claim_id,
                estimate_id,
                estimate_version,
                authorization_id,
                authorization_version,
                final_amount,
                currency,
                completed_at,
                vehicle_released_at,
                status,
            )
        except Refusal as exc:
            return _error_payload(exc)

    @tool
    def export_payment_advice(
        self,
        claim_id: str,
        completion_id: str,
        amount: float,
        paid_at: str,
        payment_id: Optional[str] = None,
    ) -> dict:
        """Issue a payment advice against the claim's current completed repair.

        Args:
            claim_id: Claim being paid, from list_claims or list_repair_completions.
            completion_id: The claim's current completion identifier, from
                list_repair_completions; its authorization and estimate versions must be current.
            amount: USD amount with two decimals; must equal the matching authorization's
                approved_amount.
            paid_at: ISO 8601 UTC payment time on or after completed_at and on or after the
                completion's receipt, and not later than current_time; fixed across versions.
            payment_id: Existing payment chain to revise (amount correction); omit to allocate a
                new payment_id version 1, which is refused when this completion already has one.

        Returns:
            The stored payment wire (payment_id, payment_version, predecessor_version, claim_id,
            completion_id, amount, currency, paid_at, status PAID), or an error envelope;
            DUPLICATE_PAYMENT when the completion is already paid or the revision changes nothing.
        """
        try:
            return self._export_payment_advice(claim_id, completion_id, amount, paid_at, payment_id)
        except Refusal as exc:
            return _error_payload(exc)

    # ------------------------------------------------------------------------- reads

    @tool
    def list_policies(self, policy_id: Optional[str] = None, status: Optional[Literal["ACTIVE"]] = None) -> dict:
        """List policy records that supply coverage, deductible and vehicle subject data.

        Args:
            policy_id: Optional policy identifier filter; the opening policy is POL-AUTO-7714.
            status: Optional status filter; only ACTIVE is defined.

        Returns:
            An object with a policies array (possibly empty) of policy rows: policy_id,
            named_insured, vehicle_vin, vehicle_make, vehicle_model, vehicle_year,
            coverage_type, deductible_amount, currency, term_start, term_end, loss_state,
            status; an unrecognized status filter yields an error envelope.
        """
        try:
            _require_enum_filter(status, ["ACTIVE"], "status")
        except Refusal as exc:
            return _error_payload(exc)
        rows = []
        for row in sorted(self.config.policies.values(), key=lambda item: item.policy_id):
            if policy_id is not None and row.policy_id != policy_id:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(
                {
                    "policy_id": row.policy_id,
                    "named_insured": row.named_insured,
                    "vehicle_vin": row.vehicle_vin,
                    "vehicle_make": row.vehicle_make,
                    "vehicle_model": row.vehicle_model,
                    "vehicle_year": row.vehicle_year,
                    "coverage_type": row.coverage_type,
                    "deductible_amount": _r2(row.deductible_amount),
                    "currency": row.currency,
                    "term_start": row.term_start,
                    "term_end": row.term_end,
                    "loss_state": row.loss_state,
                    "status": row.status,
                }
            )
        return {"policies": rows}

    @tool
    def list_claims(self, claim_id: Optional[str] = None, policy_id: Optional[str] = None) -> dict:
        """List claims with their current-record rollup and statutory clock status.

        Args:
            claim_id: Optional claim identifier filter; the opening claim is CLM-2026-0142.
            policy_id: Optional owning-policy filter; the opening policy is POL-AUTO-7714.

        Returns:
            An object with a claims array (possibly empty); each row carries the fixed claim
            subject plus current_assignment_id/version, current_estimate_id/version,
            current_authorization_id/version/status, approved_amount, current_completion_id/
            version, paid_total, remaining_authorized_amount, first_decision_due_date and
            first_decision_status, payment_due_date and payment_status.
        """
        cfg = self.config
        rows = []
        for claim in sorted(cfg.claims.values(), key=lambda item: item.claim_id):
            if claim_id is not None and claim.claim_id != claim_id:
                continue
            if policy_id is not None and claim.policy_id != policy_id:
                continue
            assignment = _current_assignment(cfg, claim.claim_id)
            estimate = _current_estimate(cfg, claim.claim_id)
            authorization = _current_authorization(cfg, claim.claim_id)
            completion = _current_completion(cfg, claim.claim_id)
            paid_total = _paid_total(cfg, claim.claim_id)
            approved = _money(authorization.approved_amount) if authorization is not None else ZERO
            remaining = ZERO
            if _authorization_confers_authority(cfg, authorization):
                remaining = approved - paid_total
                if remaining < ZERO:
                    remaining = ZERO
            decision_due, decision_status = _first_decision_status(cfg, claim)
            today = _chicago_date(_ts_dt(cfg.current_time))
            payment_due_date = None
            payment_status = None
            if completion is not None:
                payment_due = _add_business_days(
                    cfg, _chicago_date(_ts_dt(completion.received_at)), 5
                )
                payment_due_date = payment_due.isoformat()
                payment = None
                for row in cfg.payments.values():
                    if row.claim_id == claim.claim_id and row.completion_id == completion.completion_id:
                        current = _chain_current_payment(cfg, row.payment_id)
                        if current is not None:
                            payment = current
                if payment is not None:
                    payment_status = (
                        "PAID_ON_TIME" if _payment_timeliness(cfg, payment) == "ON_TIME" else "PAID_LATE"
                    )
                else:
                    payment_status = "OVERDUE" if today > payment_due else "DUE"
            rows.append(
                {
                    "claim_id": claim.claim_id,
                    "policy_id": claim.policy_id,
                    "insured_name": claim.insured_name,
                    "vehicle_vin": claim.vehicle_vin,
                    "vehicle_make": claim.vehicle_make,
                    "vehicle_model": claim.vehicle_model,
                    "vehicle_year": claim.vehicle_year,
                    "loss_date": claim.loss_date,
                    "notification_date": claim.notification_date,
                    "assigned_shop_id": claim.assigned_shop_id,
                    "current_assignment_id": assignment.assignment_id if assignment else None,
                    "current_assignment_version": assignment.assignment_version if assignment else None,
                    "current_estimate_id": estimate.estimate_id if estimate else None,
                    "current_estimate_version": estimate.estimate_version if estimate else None,
                    "current_authorization_id": authorization.authorization_id if authorization else None,
                    "current_authorization_version": (
                        authorization.authorization_version if authorization else None
                    ),
                    "current_authorization_status": authorization.status if authorization else None,
                    "approved_amount": _r2(approved),
                    "current_completion_id": completion.completion_id if completion else None,
                    "current_completion_version": completion.completion_version if completion else None,
                    "paid_total": _r2(paid_total),
                    "remaining_authorized_amount": _r2(remaining),
                    "first_decision_due_date": decision_due.isoformat(),
                    "first_decision_status": decision_status,
                    "payment_due_date": payment_due_date,
                    "payment_status": payment_status,
                }
            )
        return {"claims": rows}

    @tool
    def list_claim_assignments(
        self,
        assignment_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List every stored claim-assignment version with all wire fields and currentness.

        Args:
            assignment_id: Optional assignment identifier filter; the opening one is ASN-2026-0042.
            claim_id: Optional claim identifier filter.
            current_only: When true, return only each claim's current assignment; default false.

        Returns:
            An object with an assignments array of all assignment wire keys plus is_current and
            superseded_by_assignment_id (the replacement assignment_id once this row is retired),
            or an empty array when nothing matches.
        """
        cfg = self.config
        rows = []
        for row in sorted(
            cfg.assignments.values(), key=lambda item: (item.assignment_id, item.assignment_version)
        ):
            if assignment_id is not None and row.assignment_id != assignment_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if current_only and not row.is_current:
                continue
            payload = _assignment_wire(row)
            payload["is_current"] = row.is_current
            payload["superseded_by_assignment_id"] = row.superseded_by_assignment_id
            rows.append(payload)
        return {"assignments": rows}

    @tool
    def list_estimates(
        self,
        estimate_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List every imported estimate and supplement version with wire fields and currentness.

        Args:
            estimate_id: Optional estimate chain filter.
            claim_id: Optional claim identifier filter.
            status: Optional estimate status filter; SUBMITTED or WITHDRAWN.
            current_only: When true, return only each claim's current estimate row; default false.

        Returns:
            An object with an estimates array of all estimate wire keys plus received_at and
            is_current (empty when nothing matches), or an error envelope for an unrecognized
            status filter.
        """
        try:
            _require_enum_filter(status, ["SUBMITTED", "WITHDRAWN"], "status")
        except Refusal as exc:
            return _error_payload(exc)
        cfg = self.config
        rows = []
        for row in sorted(cfg.estimates.values(), key=lambda item: (item.estimate_id, item.estimate_version)):
            if estimate_id is not None and row.estimate_id != estimate_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if status is not None and row.status != status:
                continue
            if current_only and not row.is_current:
                continue
            payload = _estimate_wire(row)
            payload["received_at"] = row.received_at
            payload["is_current"] = row.is_current
            rows.append(payload)
        return {"estimates": rows}

    @tool
    def list_repair_authorizations(
        self,
        authorization_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "REVOKED"]] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List every repair-authorization version with wire fields, currentness and staleness.

        Args:
            authorization_id: Optional authorization chain filter.
            claim_id: Optional claim identifier filter.
            status: Optional status filter; ISSUED or REVOKED.
            current_only: When true, return only each claim's current authorization; default false.

        Returns:
            An object with an authorizations array of all authorization wire keys plus is_current
            and is_stale (empty when nothing matches), or an error envelope for an unrecognized
            status filter.
        """
        try:
            _require_enum_filter(status, ["ISSUED", "REVOKED"], "status")
        except Refusal as exc:
            return _error_payload(exc)
        cfg = self.config
        rows = []
        for row in sorted(
            cfg.authorizations.values(),
            key=lambda item: (item.authorization_id, item.authorization_version),
        ):
            if authorization_id is not None and row.authorization_id != authorization_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if status is not None and row.status != status:
                continue
            if current_only and not row.is_current:
                continue
            payload = _authorization_wire(row)
            payload["is_current"] = row.is_current
            payload["is_stale"] = row.is_stale
            rows.append(payload)
        return {"authorizations": rows}

    @tool
    def list_repair_completions(
        self,
        completion_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List every imported repair-completion version with wire fields and staleness.

        Args:
            completion_id: Optional completion chain filter.
            claim_id: Optional claim identifier filter.
            current_only: When true, return only each claim's current completion; default false.

        Returns:
            An object with a completions array of all completion wire keys plus received_at,
            is_current, is_stale, replacement_sequence and superseded_by_completion_id (naming the
            completion_id that replaced this chain, or null), or an empty array when nothing
            matches.
        """
        cfg = self.config
        rows = []
        for row in sorted(cfg.completions.values(), key=lambda item: (item.completion_id, item.completion_version)):
            if completion_id is not None and row.completion_id != completion_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if current_only and not row.is_current:
                continue
            payload = _completion_wire(row)
            payload["received_at"] = row.received_at
            payload["is_current"] = row.is_current
            payload["is_stale"] = row.is_stale
            payload["replacement_sequence"] = row.replacement_sequence
            payload["superseded_by_completion_id"] = row.superseded_by_completion_id
            rows.append(payload)
        return {"completions": rows}

    @tool
    def list_payment_advices(
        self,
        payment_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        completion_id: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List every payment-advice version with wire fields, staleness and timeliness.

        Args:
            payment_id: Optional payment chain filter.
            claim_id: Optional claim identifier filter.
            completion_id: Optional completion identifier filter.
            current_only: When true, return only the highest version of each payment_id;
                default false.

        Returns:
            An object with a payment_advices array of all payment wire keys plus is_current,
            is_stale and timeliness (ON_TIME or LATE against the five business-day window from
            the completion's receipt), or an empty array when nothing matches.
        """
        cfg = self.config
        rows = []
        for row in sorted(cfg.payments.values(), key=lambda item: (item.payment_id, item.payment_version)):
            if payment_id is not None and row.payment_id != payment_id:
                continue
            if claim_id is not None and row.claim_id != claim_id:
                continue
            if completion_id is not None and row.completion_id != completion_id:
                continue
            if current_only and not row.is_current:
                continue
            payload = _payment_wire(row)
            payload["is_current"] = row.is_current
            payload["is_stale"] = row.is_stale
            payload["timeliness"] = _payment_timeliness(cfg, row)
            rows.append(payload)
        return {"payment_advices": rows}

    # --------------------------------------------------------------- private workflow

    def _export_claim_assignment(self, claim_id: str, assigned_shop_id: str, assigned_at: str) -> dict:
        _require_str(claim_id, "claim_id")
        _require_str(assigned_shop_id, "assigned_shop_id")
        moment = _parse_ts(assigned_at, "assigned_at")
        cfg = self.config
        claim = cfg.claims.get(claim_id)
        if claim is None:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Claim {claim_id!r} is not held by this desk; claims on file: {sorted(cfg.claims)}.",
                "claim_id",
            )
        policy = cfg.policies.get(claim.policy_id)
        if policy is None:
            raise Refusal(
                "POLICY_NOT_FOUND",
                f"Claim {claim_id} names policy {claim.policy_id!r}, which is not on file.",
                "claim_id",
            )
        if policy.status != "ACTIVE":
            raise Refusal(
                "POLICY_NOT_ACTIVE",
                f"Policy {policy.policy_id} has status {policy.status}; only ACTIVE coverage can be assigned.",
                "claim_id",
            )
        if not (policy.term_start <= claim.loss_date <= policy.term_end):
            raise Refusal(
                "LOSS_NOT_COVERED",
                f"Loss date {claim.loss_date} falls outside policy {policy.policy_id} term "
                f"{policy.term_start} to {policy.term_end}.",
                "claim_id",
            )
        if policy.coverage_type != "COLLISION":
            raise Refusal(
                "LOSS_NOT_COVERED",
                f"Policy {policy.policy_id} coverage is {policy.coverage_type}; only COLLISION losses are assigned here.",
                "claim_id",
            )
        if assigned_shop_id != claim.assigned_shop_id:
            raise Refusal(
                "SHOP_MISMATCH",
                f"assigned_shop_id {assigned_shop_id!r} must equal the claim's chosen facility "
                f"{claim.assigned_shop_id!r}.",
                "assigned_shop_id",
            )
        try:
            loss_day = date.fromisoformat(claim.loss_date)
        except ValueError:
            raise Refusal("INVALID_RECORD", f"Claim {claim_id} has an unreadable loss_date {claim.loss_date!r}.", "claim_id")
        if _chicago_date(moment) < loss_day:
            raise Refusal(
                "ASSIGNED_BEFORE_LOSS",
                f"assigned_at {assigned_at} is before the loss date {claim.loss_date} in America/Chicago.",
                "assigned_at",
            )
        if moment > _ts_dt(cfg.current_time):
            raise Refusal(
                "ASSIGNED_IN_FUTURE",
                f"assigned_at {assigned_at} is later than current_time {cfg.current_time}.",
                "assigned_at",
            )

        subject = {
            "policy_id": claim.policy_id,
            "insured_name": claim.insured_name,
            "vehicle_vin": claim.vehicle_vin,
            "vehicle_make": claim.vehicle_make,
            "vehicle_model": claim.vehicle_model,
            "vehicle_year": claim.vehicle_year,
            "loss_date": claim.loss_date,
            "deductible_amount": _r2(policy.deductible_amount),
            "assigned_shop_id": claim.assigned_shop_id,
        }
        current = _current_assignment(cfg, claim_id)
        if current is not None:
            current_subject = {
                "policy_id": current.policy_id,
                "insured_name": current.insured_name,
                "vehicle_vin": current.vehicle_vin,
                "vehicle_make": current.vehicle_make,
                "vehicle_model": current.vehicle_model,
                "vehicle_year": current.vehicle_year,
                "loss_date": current.loss_date,
                "deductible_amount": _r2(current.deductible_amount),
                "assigned_shop_id": current.assigned_shop_id,
            }
            if current_subject == subject and moment == _ts_dt(current.assigned_at):
                raise Refusal(
                    "DUPLICATE_ASSIGNMENT",
                    f"Claim {claim_id} already has the current assignment {current.assignment_id} "
                    f"v{current.assignment_version} with identical subject fields and assigned_at "
                    f"{current.assigned_at}.",
                    "claim_id",
                )
        candidate = cfg.model_copy(deep=True)
        year = cfg.current_time[:4]
        taken = {row.assignment_id for row in candidate.assignments.values()}
        new_id, new_seq = _allocate_id(f"ASN-{year}-", candidate.assignment_seq, taken)
        row = ClaimAssignment(
            row_key=f"{new_id}#v1",
            assignment_id=new_id,
            assignment_version=1,
            predecessor_version=None,
            claim_id=claim.claim_id,
            policy_id=subject["policy_id"],
            insured_name=subject["insured_name"],
            vehicle_vin=subject["vehicle_vin"],
            vehicle_make=subject["vehicle_make"],
            vehicle_model=subject["vehicle_model"],
            vehicle_year=subject["vehicle_year"],
            loss_date=subject["loss_date"],
            deductible_amount=subject["deductible_amount"],
            currency=policy.currency,
            assigned_shop_id=subject["assigned_shop_id"],
            assigned_at=assigned_at,
            status="SENT",
            is_current=False,
        )
        candidate.assignments[row.row_key] = row
        candidate.assignment_seq = new_seq
        self.config = MainModel.model_validate(candidate.model_dump())
        return _assignment_wire(self.config.assignments[row.row_key])

    def _import_estimate(  # noqa: C901
        self,
        estimate_id: str,
        estimate_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        assignment_id: str,
        shop_id: str,
        vehicle_vin: str,
        estimate_type: str,
        supplement_reason: Optional[str],
        line_items: object,
        subtotal: object,
        tax_amount: object,
        total_amount: object,
        currency: str,
        submitted_at: str,
        status: str,
    ) -> dict:
        _require_str(estimate_id, "estimate_id")
        _require_int(estimate_version, "estimate_version")
        if estimate_version < 1:
            raise Refusal(
                "INVALID_VERSION",
                f"estimate_version must be 1 or greater; received {estimate_version}.",
                "estimate_version",
            )
        if predecessor_version is not None:
            _require_int(predecessor_version, "predecessor_version")
        _require_str(claim_id, "claim_id")
        _require_str(assignment_id, "assignment_id")
        _require_str(shop_id, "shop_id")
        _require_str(vehicle_vin, "vehicle_vin")
        if estimate_type not in ("INITIAL", "SUPPLEMENT"):
            raise Refusal(
                "INVALID_ESTIMATE_TYPE",
                f"estimate_type must be INITIAL or SUPPLEMENT; received {estimate_type!r}.",
                "estimate_type",
            )
        reason = _reason_or_none(supplement_reason)
        if status not in ("SUBMITTED", "WITHDRAWN"):
            raise Refusal(
                "INVALID_STATUS",
                f"status must be SUBMITTED or WITHDRAWN; received {status!r}.",
                "status",
            )
        if currency != "USD":
            raise Refusal(
                "INVALID_CURRENCY", f"currency must be the literal USD; received {currency!r}.", "currency"
            )
        items = _validate_line_items(line_items)
        sub = _require_non_negative_money(subtotal, "subtotal")
        tax = _require_non_negative_money(tax_amount, "tax_amount")
        total = _require_non_negative_money(total_amount, "total_amount")
        moment = _parse_ts(submitted_at, "submitted_at")

        cfg = self.config
        if claim_id not in cfg.claims:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Claim {claim_id!r} is not held by this desk; claims on file: {sorted(cfg.claims)}.",
                "claim_id",
            )
        current_assignment = _current_assignment(cfg, claim_id)
        referenced = None
        for row in cfg.assignments.values():
            if row.claim_id != claim_id or row.assignment_id != assignment_id:
                continue
            if referenced is None or row.assignment_version > referenced.assignment_version:
                referenced = row
        if referenced is None:
            raise Refusal(
                "ASSIGNMENT_NOT_FOUND",
                f"assignment_id {assignment_id!r} is not a stored assignment for claim {claim_id}; stored "
                "assignment ids for that claim are "
                f"{sorted({row.assignment_id for row in cfg.assignments.values() if row.claim_id == claim_id})}.",
                "assignment_id",
            )
        if shop_id != referenced.assigned_shop_id:
            raise Refusal(
                "SHOP_MISMATCH",
                f"shop_id {shop_id!r} must equal the assignment's assigned_shop_id "
                f"{referenced.assigned_shop_id!r}.",
                "shop_id",
            )
        if vehicle_vin != referenced.vehicle_vin:
            raise Refusal(
                "VIN_MISMATCH",
                f"vehicle_vin {vehicle_vin!r} must equal the assignment's vehicle_vin "
                f"{referenced.vehicle_vin!r}.",
                "vehicle_vin",
            )

        calculated_subtotal = _subtotal_of(items)
        if _money(sub) != calculated_subtotal:
            raise Refusal(
                "SUBTOTAL_MISMATCH",
                f"subtotal {_r2(sub)} does not equal the line-item arithmetic {calculated_subtotal} "
                "(sum of labor_hours x labor_rate + part_price, rounded half-up to the cent).",
                "subtotal",
            )
        calculated_total = (calculated_subtotal + _money(tax)).quantize(CENTS)
        if _money(total) != calculated_total:
            raise Refusal(
                "TOTAL_MISMATCH",
                f"total_amount {_r2(total)} must equal subtotal {calculated_subtotal} plus tax_amount "
                f"{_r2(tax)} = {calculated_total}.",
                "total_amount",
            )

        if moment < _ts_dt(referenced.assigned_at):
            raise Refusal(
                "SUBMITTED_BEFORE_ASSIGNMENT",
                f"submitted_at {submitted_at} is earlier than the assignment event {referenced.assigned_at}.",
                "submitted_at",
            )
        if moment > _ts_dt(cfg.current_time):
            raise Refusal(
                "SUBMITTED_IN_FUTURE",
                f"submitted_at {submitted_at} is later than current_time {cfg.current_time}.",
                "submitted_at",
            )

        if estimate_version == 1:
            if predecessor_version is not None:
                raise Refusal(
                    "VERSION_PRECEDENCE_INVALID",
                    f"predecessor_version must be null for estimate_version 1; received "
                    f"{predecessor_version!r}.",
                    "predecessor_version",
                )
            if estimate_type != "INITIAL":
                raise Refusal(
                    "INVALID_ESTIMATE_TYPE",
                    "estimate_type must be INITIAL for estimate_version 1; SUPPLEMENT applies only to later versions.",
                    "estimate_type",
                )
            if reason is not None:
                raise Refusal(
                    "INVALID_SUPPLEMENT_REASON",
                    "supplement_reason must be null for an INITIAL estimate.",
                    "supplement_reason",
                )
        else:
            if estimate_type == "INITIAL" and reason is not None:
                raise Refusal(
                    "INVALID_SUPPLEMENT_REASON",
                    "supplement_reason must be null for an INITIAL correction; send a reason only with SUPPLEMENT.",
                    "supplement_reason",
                )
            if estimate_type == "SUPPLEMENT" and reason is None:
                raise Refusal(
                    "SUPPLEMENT_REASON_REQUIRED",
                    "A SUPPLEMENT estimate requires a non-empty supplement_reason.",
                    "supplement_reason",
                )

        incoming = {
            "estimate_id": estimate_id,
            "estimate_version": estimate_version,
            "predecessor_version": predecessor_version,
            "claim_id": claim_id,
            "assignment_id": assignment_id,
            "shop_id": shop_id,
            "vehicle_vin": vehicle_vin,
            "estimate_type": estimate_type,
            "supplement_reason": reason,
            "line_items": [_line_item_wire(item) for item in items],
            "subtotal": _r2(sub),
            "tax_amount": _r2(tax),
            "total_amount": _r2(total),
            "currency": currency,
            "submitted_at": submitted_at,
            "status": status,
        }

        chain = [row for row in cfg.estimates.values() if row.estimate_id == estimate_id]
        if chain:
            chain_current = max(chain, key=lambda row: row.estimate_version)
            if chain_current.estimate_version == estimate_version and _estimate_wire(chain_current) == incoming:
                raise Refusal(
                    "DUPLICATE_IMPORT",
                    f"Estimate {estimate_id} v{estimate_version} is already stored with these exact values; "
                    "no write was made.",
                    "estimate_id",
                )
            if chain_current.status == "WITHDRAWN":
                raise Refusal(
                    "ESTIMATE_WITHDRAWN",
                    f"Estimate {estimate_id} v{chain_current.estimate_version} is WITHDRAWN, which is terminal "
                    f"for that estimate_id; issue a replacement as a new estimate_id version 1.",
                    "estimate_id",
                )
            if estimate_version != chain_current.estimate_version + 1:
                raise Refusal(
                    "VERSION_CONFLICT",
                    f"estimate_version must be {chain_current.estimate_version + 1} (current version "
                    f"{chain_current.estimate_version} plus one); received {estimate_version}.",
                    "estimate_version",
                )
            if predecessor_version != chain_current.estimate_version:
                raise Refusal(
                    "PREDECESSOR_MISMATCH",
                    f"predecessor_version must be {chain_current.estimate_version}; received "
                    f"{predecessor_version!r}.",
                    "predecessor_version",
                )
            for field_name, new_value, old_value in (
                ("claim_id", claim_id, chain_current.claim_id),
                ("assignment_id", assignment_id, chain_current.assignment_id),
                ("shop_id", shop_id, chain_current.shop_id),
                ("vehicle_vin", vehicle_vin, chain_current.vehicle_vin),
                ("submitted_at", submitted_at, chain_current.submitted_at),
            ):
                if new_value != old_value:
                    raise Refusal(
                        "FIXED_FIELD_CHANGED",
                        f"{field_name} is fixed across versions of {estimate_id} at {old_value!r}; received "
                        f"{new_value!r}. A changed subject, location or event time needs a withdrawn estimate "
                        "and a new estimate_id.",
                        field_name,
                    )
        else:
            if estimate_version != 1:
                raise Refusal(
                    "VERSION_CONFLICT",
                    f"A new estimate_id starts at estimate_version 1; received {estimate_version}.",
                    "estimate_version",
                )
            if current_assignment is None or current_assignment.assignment_id != assignment_id:
                current_label = (
                    "none" if current_assignment is None else current_assignment.assignment_id
                )
                raise Refusal(
                    "ASSIGNMENT_NOT_CURRENT",
                    f"A new estimate_id must cite the claim's current assignment ({current_label}); received "
                    f"{assignment_id!r}.",
                    "assignment_id",
                )
            current_estimate = _current_estimate(cfg, claim_id)
            if current_estimate is not None and current_estimate.status != "WITHDRAWN":
                raise Refusal(
                    "ESTIMATE_ALREADY_CURRENT",
                    f"Claim {claim_id} already has current estimate {current_estimate.estimate_id} "
                    f"v{current_estimate.estimate_version} with status {current_estimate.status}; a new "
                    "estimate_id is accepted only after the current chain is WITHDRAWN.",
                    "estimate_id",
                )

        candidate = cfg.model_copy(deep=True)
        row = ReceivedEstimate(
            row_key=f"{estimate_id}#v{estimate_version}",
            estimate_id=estimate_id,
            estimate_version=estimate_version,
            predecessor_version=predecessor_version,
            claim_id=claim_id,
            assignment_id=assignment_id,
            shop_id=shop_id,
            vehicle_vin=vehicle_vin,
            estimate_type=estimate_type,
            supplement_reason=reason,
            line_items=items,
            subtotal=_r2(sub),
            tax_amount=_r2(tax),
            total_amount=_r2(total),
            currency="USD",
            submitted_at=submitted_at,
            status=status,
            received_at=cfg.current_time,
            is_current=False,
        )
        candidate.estimates[row.row_key] = row
        self.config = MainModel.model_validate(candidate.model_dump())
        return _estimate_wire(self.config.estimates[row.row_key])

    def _preview_authorization(self, estimate_id: str, estimate_version: int) -> dict:
        _require_str(estimate_id, "estimate_id")
        _require_int(estimate_version, "estimate_version")
        cfg = self.config
        target = None
        for row in cfg.estimates.values():
            if row.estimate_id == estimate_id and row.estimate_version == estimate_version:
                target = row
                break
        if target is None:
            raise Refusal(
                "ESTIMATE_NOT_FOUND",
                f"Estimate {estimate_id} v{estimate_version} has not been imported; stored versions: "
                f"{sorted({(row.estimate_id, row.estimate_version) for row in cfg.estimates.values()})}.",
                "estimate_id",
            )
        claim = cfg.claims.get(target.claim_id)
        if claim is None:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Estimate {estimate_id} names claim {target.claim_id!r}, which is not on file.",
                "estimate_id",
            )
        policy = cfg.policies.get(claim.policy_id)
        calculated_subtotal = _subtotal_of(target.line_items)
        calculated_total = (calculated_subtotal + _money(target.tax_amount)).quantize(CENTS)
        arithmetic_ok = _money(target.subtotal) == calculated_subtotal and _money(target.total_amount) == calculated_total

        current_estimate = _current_estimate(cfg, claim.claim_id)
        is_current = current_estimate is not None and current_estimate.row_key == target.row_key
        assignment = _current_assignment(cfg, claim.claim_id)

        existing = None
        for row in cfg.authorizations.values():
            if row.claim_id != claim.claim_id or row.status != "ISSUED":
                continue
            if row.estimate_id != target.estimate_id or row.estimate_version != target.estimate_version:
                continue
            chain_current = _chain_current_authorization(cfg, row.authorization_id)
            if chain_current is not None and chain_current.row_key == row.row_key:
                existing = row
                break

        blockers: List[str] = []
        if assignment is None:
            blockers.append("MISSING_ASSIGNMENT")
        if target.status == "WITHDRAWN":
            blockers.append("ESTIMATE_WITHDRAWN")
        if not is_current:
            blockers.append("ESTIMATE_NOT_CURRENT")
        if not arithmetic_ok:
            blockers.append("ARITHMETIC_MISMATCH")
        if existing is not None:
            blockers.append("ALREADY_DECIDED")

        notification = date.fromisoformat(claim.notification_date)
        acknowledgment_due = _add_business_days(cfg, notification, 10)
        decision_due, decision_status = _first_decision_status(cfg, claim)

        policy_payload = None
        if policy is not None:
            policy_payload = {
                "policy_id": policy.policy_id,
                "coverage_type": policy.coverage_type,
                "deductible_amount": _r2(policy.deductible_amount),
                "currency": policy.currency,
            }

        return {
            "estimate_id": target.estimate_id,
            "estimate_version": target.estimate_version,
            "is_current": is_current,
            "estimate_status": target.status,
            "arithmetic_ok": arithmetic_ok,
            "subtotal_calculated": _r2(calculated_subtotal),
            "total_calculated": _r2(calculated_total),
            "policy": policy_payload,
            "existing_authorization": _authorization_wire(existing) if existing is not None else None,
            "proposed_decision": "APPROVED" if not blockers else None,
            "proposed_amount": _r2(calculated_total) if not blockers else None,
            "blockers": blockers,
            "clocks": {
                "acknowledgment_due_date": acknowledgment_due.isoformat(),
                "first_decision_due_date": decision_due.isoformat(),
                "first_decision_status": decision_status,
                "payment_window_business_days": 5,
            },
        }

    def _check_decision_amount(
        self, decision: str, amount: Decimal, total: Decimal, reason: Optional[str]
    ) -> None:
        if decision == "APPROVED":
            if reason is not None:
                raise Refusal(
                    "DECISION_REASON_NOT_ALLOWED",
                    "decision_reason must be null for an APPROVED authorization; give the basis only for "
                    "PARTIAL, DENIED or REVOKED.",
                    "decision_reason",
                )
            if amount != total:
                raise Refusal(
                    "AMOUNT_MISMATCH",
                    f"An APPROVED authorization must approve the estimate total {total}; received {amount}.",
                    "approved_amount",
                )
            return
        if decision == "PARTIAL":
            if reason is None:
                raise Refusal(
                    "DECISION_REASON_REQUIRED",
                    "A PARTIAL authorization requires a non-empty decision_reason explaining the reduction.",
                    "decision_reason",
                )
            if not (ZERO < amount < total):
                raise Refusal(
                    "AMOUNT_OUT_OF_RANGE",
                    f"A PARTIAL authorized amount must be greater than 0.00 and less than the estimate total "
                    f"{total}; received {amount}.",
                    "approved_amount",
                )
            return
        if decision == "DENIED":
            if reason is None:
                raise Refusal(
                    "DECISION_REASON_REQUIRED",
                    "A DENIED authorization requires a non-empty decision_reason stating the denial basis.",
                    "decision_reason",
                )
            if amount != ZERO:
                raise Refusal(
                    "AMOUNT_MUST_BE_ZERO",
                    f"A DENIED authorization must state approved_amount 0.00; received {amount}.",
                    "approved_amount",
                )

    def _export_repair_authorization(
        self,
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        decision: str,
        decision_reason: Optional[str],
        approved_amount: object,
        issued_at: str,
        authorization_id: Optional[str],
    ) -> dict:
        _require_str(claim_id, "claim_id")
        _require_str(estimate_id, "estimate_id")
        _require_int(estimate_version, "estimate_version")
        if decision not in ("APPROVED", "PARTIAL", "DENIED", "REVOKED"):
            raise Refusal(
                "INVALID_DECISION",
                f"decision must be APPROVED, PARTIAL, DENIED or REVOKED; received {decision!r}.",
                "decision",
            )
        amount = _require_non_negative_money(approved_amount, "approved_amount")
        reason = _reason_or_none(decision_reason)
        moment = _parse_ts(issued_at, "issued_at")
        if authorization_id is not None:
            _require_str(authorization_id, "authorization_id")

        cfg = self.config
        claim = cfg.claims.get(claim_id)
        if claim is None:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Claim {claim_id!r} is not held by this desk; claims on file: {sorted(cfg.claims)}.",
                "claim_id",
            )
        estimate = None
        for row in cfg.estimates.values():
            if row.estimate_id == estimate_id and row.estimate_version == estimate_version:
                estimate = row
                break
        if estimate is None:
            raise Refusal(
                "ESTIMATE_NOT_FOUND",
                f"Estimate {estimate_id} v{estimate_version} has not been imported; stored versions: "
                f"{sorted({(row.estimate_id, row.estimate_version) for row in cfg.estimates.values()})}.",
                "estimate_id",
            )
        if estimate.claim_id != claim_id:
            raise Refusal(
                "ESTIMATE_CLAIM_MISMATCH",
                f"Estimate {estimate_id} v{estimate_version} belongs to claim {estimate.claim_id}, not {claim_id}.",
                "claim_id",
            )
        if estimate.vehicle_vin != claim.vehicle_vin:
            raise Refusal(
                "VIN_MISMATCH",
                f"Estimate {estimate_id} v{estimate_version} cites vehicle {estimate.vehicle_vin!r}, which does "
                f"not match claim {claim_id} vehicle {claim.vehicle_vin!r}.",
                "estimate_id",
            )
        _check_decision_basis(reason)

        estimate_total = _money(estimate.total_amount)

        def _require_current_submitted_estimate() -> None:
            if estimate.status == "WITHDRAWN":
                raise Refusal(
                    "ESTIMATE_WITHDRAWN",
                    f"Estimate {estimate_id} v{estimate_version} is WITHDRAWN, which is terminal for that "
                    "estimate_id; a replacement needs a new estimate_id version 1.",
                    "estimate_version",
                )
            current_estimate = _current_estimate(cfg, claim_id)
            if (
                current_estimate is None
                or current_estimate.estimate_id != estimate_id
                or current_estimate.estimate_version != estimate_version
            ):
                current_label = (
                    "none"
                    if current_estimate is None
                    else f"{current_estimate.estimate_id} v{current_estimate.estimate_version}"
                )
                raise Refusal(
                    "ESTIMATE_NOT_CURRENT",
                    f"Estimate {estimate_id} v{estimate_version} is not the claim's current estimate "
                    f"(current: {current_label}); decision {decision} must cite the current SUBMITTED version.",
                    "estimate_version",
                )

        def _require_issued_at_bounds() -> None:
            if moment < _ts_dt(estimate.submitted_at):
                raise Refusal(
                    "ISSUED_BEFORE_SUBMISSION",
                    f"issued_at {issued_at} is earlier than the estimate submission {estimate.submitted_at}.",
                    "issued_at",
                )
            if moment > _ts_dt(cfg.current_time):
                raise Refusal(
                    "ISSUED_IN_FUTURE",
                    f"issued_at {issued_at} is later than current_time {cfg.current_time}.",
                    "issued_at",
                )

        candidate = cfg.model_copy(deep=True)

        if authorization_id is None:
            if decision == "REVOKED":
                raise Refusal(
                    "REVOKED_REQUIRES_EXISTING_AUTHORIZATION",
                    "REVOKED withdraws an existing authorization chain; omit authorization_id only for "
                    "APPROVED, PARTIAL or DENIED.",
                    "authorization_id",
                )
            current_chain = _current_authorization(cfg, claim_id)
            if current_chain is not None and current_chain.status != "REVOKED":
                raise Refusal(
                    "AUTHORIZATION_CHAIN_STILL_CURRENT",
                    f"Claim {claim_id} still has current authorization chain "
                    f"{current_chain.authorization_id} v{current_chain.authorization_version} with status "
                    f"{current_chain.status}; issue a new authorization_id only after that chain is revoked "
                    "(decision REVOKED as a higher version), or revise the current chain with a higher "
                    "version instead.",
                    "authorization_id",
                )
            _require_current_submitted_estimate()
            _require_issued_at_bounds()
            for row in cfg.authorizations.values():
                if row.claim_id != claim_id or row.status != "ISSUED":
                    continue
                if row.estimate_id != estimate_id or row.estimate_version != estimate_version:
                    continue
                chain_current = _chain_current_authorization(cfg, row.authorization_id)
                if chain_current is not None and chain_current.row_key == row.row_key:
                    raise Refusal(
                        "ALREADY_DECIDED",
                        f"Estimate {estimate_id} v{estimate_version} is already decided by current authorization "
                        f"{row.authorization_id} v{row.authorization_version}; revise that chain or cite a newer "
                        "estimate version.",
                        "estimate_version",
                    )
            self._check_decision_amount(decision, amount, estimate_total, reason)
            year = cfg.current_time[:4]
            taken = {row.authorization_id for row in candidate.authorizations.values()}
            new_id, new_seq = _allocate_id(f"AUTH-{year}-", candidate.authorization_seq, taken)
            row = RepairAuthorization(
                row_key=f"{new_id}#v1",
                authorization_id=new_id,
                authorization_version=1,
                predecessor_version=None,
                claim_id=claim_id,
                estimate_id=estimate_id,
                estimate_version=estimate_version,
                decision=decision,
                decision_reason=reason,
                approved_amount=float(amount),
                currency="USD",
                issued_at=issued_at,
                status="REVOKED" if decision == "REVOKED" else "ISSUED",
                is_current=False,
                is_stale=False,
            )
            candidate.authorizations[row.row_key] = row
            candidate.authorization_seq = new_seq
            self.config = MainModel.model_validate(candidate.model_dump())
            return _authorization_wire(self.config.authorizations[row.row_key])

        chain_current = _chain_current_authorization(cfg, authorization_id)
        if chain_current is None:
            raise Refusal(
                "AUTHORIZATION_NOT_FOUND",
                f"authorization_id {authorization_id!r} has no stored versions for claim {claim_id}; omit "
                "authorization_id to allocate a new chain.",
                "authorization_id",
            )
        if chain_current.claim_id != claim_id:
            raise Refusal(
                "AUTHORIZATION_CLAIM_MISMATCH",
                f"Authorization {authorization_id} decides claim {chain_current.claim_id}, not {claim_id}.",
                "claim_id",
            )
        if chain_current.estimate_id != estimate_id:
            raise Refusal(
                "ESTIMATE_ID_CHANGED",
                f"authorization_id {authorization_id} decides estimate {chain_current.estimate_id}, which is "
                "fixed across versions; a different estimate chain needs a new authorization_id.",
                "estimate_id",
            )
        if moment != _ts_dt(chain_current.issued_at):
            raise Refusal(
                "ISSUED_AT_CHANGED",
                f"issued_at is fixed across versions of {authorization_id} at {chain_current.issued_at}; "
                f"resend that value (received {issued_at}).",
                "issued_at",
            )
        current_authorization = _current_authorization(cfg, claim_id)
        if current_authorization is None or current_authorization.authorization_id != authorization_id:
            replacement = (
                "none"
                if current_authorization is None
                else f"{current_authorization.authorization_id} v{current_authorization.authorization_version}"
            )
            raise Refusal(
                "AUTHORIZATION_NOT_CURRENT",
                f"authorization_id {authorization_id} has been replaced as the claim's current chain "
                f"(current: {replacement}); revise the current chain instead.",
                "authorization_id",
            )

        new_version = chain_current.authorization_version + 1
        predecessor = chain_current.authorization_version

        if decision == "REVOKED":
            if chain_current.status != "ISSUED":
                raise Refusal(
                    "INVALID_TRANSITION",
                    f"Authorization {authorization_id} v{chain_current.authorization_version} already has status "
                    f"{chain_current.status}; only an ISSUED version can be revoked.",
                    "decision",
                )
            if reason is None:
                raise Refusal(
                    "DECISION_REASON_REQUIRED",
                    "A REVOKED authorization requires a non-empty decision_reason stating the revocation basis.",
                    "decision_reason",
                )
            if amount != ZERO:
                raise Refusal(
                    "AMOUNT_MUST_BE_ZERO",
                    f"A REVOKED authorization must state approved_amount 0.00; received {amount}.",
                    "approved_amount",
                )
            if estimate_version != chain_current.estimate_version:
                raise Refusal(
                    "REVOCATION_CITATION_MISMATCH",
                    f"A REVOKED version must cite the same estimate version "
                    f"{chain_current.estimate_version} as the authorization it withdraws; received "
                    f"{estimate_version}.",
                    "estimate_version",
                )
            status = "REVOKED"
        else:
            _require_current_submitted_estimate()
            self._check_decision_amount(decision, amount, estimate_total, reason)
            if (
                chain_current.estimate_version == estimate_version
                and chain_current.decision == decision
                and (chain_current.decision_reason or None) == reason
                and _amount_eq(chain_current.approved_amount, amount)
            ):
                raise Refusal(
                    "DUPLICATE_AUTHORIZATION",
                    f"Authorization {authorization_id} v{chain_current.authorization_version} already carries "
                    "these exact decision values; change the decision, amount or citation.",
                    "authorization_id",
                )
            status = "ISSUED"

        row = RepairAuthorization(
            row_key=f"{authorization_id}#v{new_version}",
            authorization_id=authorization_id,
            authorization_version=new_version,
            predecessor_version=predecessor,
            claim_id=claim_id,
            estimate_id=estimate_id,
            estimate_version=estimate_version,
            decision=decision,
            decision_reason=reason,
            approved_amount=float(amount),
            currency="USD",
            issued_at=chain_current.issued_at,
            status=status,
            is_current=False,
            is_stale=False,
        )
        candidate.authorizations[row.row_key] = row
        self.config = MainModel.model_validate(candidate.model_dump())
        return _authorization_wire(self.config.authorizations[row.row_key])

    def _import_repair_completion(
        self,
        completion_id: str,
        completion_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        authorization_id: str,
        authorization_version: int,
        final_amount: object,
        currency: str,
        completed_at: str,
        vehicle_released_at: str,
        status: str,
    ) -> dict:
        _require_str(completion_id, "completion_id")
        _require_int(completion_version, "completion_version")
        if completion_version < 1:
            raise Refusal(
                "INVALID_VERSION",
                f"completion_version must be 1 or greater; received {completion_version}.",
                "completion_version",
            )
        if predecessor_version is not None:
            _require_int(predecessor_version, "predecessor_version")
        if completion_version == 1 and predecessor_version is not None:
            raise Refusal(
                "VERSION_PRECEDENCE_INVALID",
                f"predecessor_version must be null when completion_version is 1; received "
                f"{predecessor_version!r}.",
                "predecessor_version",
            )
        _require_str(claim_id, "claim_id")
        _require_str(estimate_id, "estimate_id")
        _require_int(estimate_version, "estimate_version")
        _require_str(authorization_id, "authorization_id")
        _require_int(authorization_version, "authorization_version")
        amount = _require_non_negative_money(final_amount, "final_amount")
        if currency != "USD":
            raise Refusal(
                "INVALID_CURRENCY", f"currency must be the literal USD; received {currency!r}.", "currency"
            )
        completed_moment = _parse_ts(completed_at, "completed_at")
        released_moment = _parse_ts(vehicle_released_at, "vehicle_released_at")
        if status != "COMPLETED":
            raise Refusal(
                "INVALID_STATUS", f"status must be COMPLETED; received {status!r}.", "status"
            )

        cfg = self.config
        if claim_id not in cfg.claims:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Claim {claim_id!r} is not held by this desk; claims on file: {sorted(cfg.claims)}.",
                "claim_id",
            )
        current_estimate = _current_estimate(cfg, claim_id)
        if (
            current_estimate is None
            or current_estimate.estimate_id != estimate_id
            or current_estimate.estimate_version != estimate_version
        ):
            current_label = (
                "none"
                if current_estimate is None
                else f"{current_estimate.estimate_id} v{current_estimate.estimate_version}"
            )
            raise Refusal(
                "ESTIMATE_NOT_CURRENT",
                f"Completion cites estimate {estimate_id} v{estimate_version}; the claim's current estimate is "
                f"{current_label}.",
                "estimate_version",
            )
        if current_estimate.status != "SUBMITTED":
            raise Refusal(
                "ESTIMATE_WITHDRAWN",
                f"Estimate {estimate_id} v{estimate_version} has status {current_estimate.status}; a completion "
                "cannot rely on a withdrawn estimate version.",
                "estimate_version",
            )
        current_authorization = _current_authorization(cfg, claim_id)
        if current_authorization is None:
            raise Refusal(
                "AUTHORIZATION_NOT_CURRENT",
                f"Claim {claim_id} has no current repair authorization; issue one before a completion.",
                "authorization_id",
            )
        if (
            current_authorization.authorization_id != authorization_id
            or current_authorization.authorization_version != authorization_version
        ):
            raise Refusal(
                "AUTHORIZATION_NOT_CURRENT",
                f"Completion cites authorization {authorization_id} v{authorization_version}; the claim's current "
                f"authorization is {current_authorization.authorization_id} "
                f"v{current_authorization.authorization_version}.",
                "authorization_version",
            )
        if current_authorization.status != "ISSUED":
            raise Refusal(
                "AUTHORIZATION_REVOKED",
                f"Authorization {authorization_id} v{authorization_version} has status "
                f"{current_authorization.status}; a revoked authorization cannot support a completion.",
                "authorization_version",
            )
        if current_authorization.decision not in ("APPROVED", "PARTIAL"):
            raise Refusal(
                "AUTHORIZATION_NOT_AUTHORIZING",
                f"Authorization {authorization_id} v{authorization_version} carries decision "
                f"{current_authorization.decision}; only an APPROVED or PARTIAL decision authorizes repair, "
                "so no completion can rely on it.",
                "authorization_version",
            )
        if _authorization_is_stale(cfg, current_authorization):
            raise Refusal(
                "AUTHORIZATION_STALE",
                f"Authorization {authorization_id} v{authorization_version} cites estimate "
                f"{current_authorization.estimate_id} v{current_authorization.estimate_version}, which is no "
                f"longer the claim's current estimate; re-authorize {estimate_id} v{estimate_version} first.",
                "authorization_version",
            )
        if (
            current_authorization.estimate_id != estimate_id
            or current_authorization.estimate_version != estimate_version
        ):
            raise Refusal(
                "AUTHORIZATION_ESTIMATE_MISMATCH",
                f"Authorization {authorization_id} v{authorization_version} cites estimate "
                f"{current_authorization.estimate_id} v{current_authorization.estimate_version}, not "
                f"{estimate_id} v{estimate_version}.",
                "estimate_version",
            )
        if amount != _money(current_authorization.approved_amount):
            raise Refusal(
                "AMOUNT_MISMATCH",
                f"final_amount {amount} must equal the authorization's approved_amount "
                f"{_r2(current_authorization.approved_amount)}.",
                "final_amount",
            )
        if completed_moment < _ts_dt(current_authorization.issued_at):
            raise Refusal(
                "COMPLETED_BEFORE_AUTHORIZATION",
                f"completed_at {completed_at} is earlier than the authorization issued_at "
                f"{current_authorization.issued_at}.",
                "completed_at",
            )
        if released_moment < completed_moment:
            raise Refusal(
                "RELEASED_BEFORE_COMPLETION",
                f"vehicle_released_at {vehicle_released_at} is earlier than completed_at {completed_at}.",
                "vehicle_released_at",
            )
        now = _ts_dt(cfg.current_time)
        if completed_moment > now:
            raise Refusal(
                "COMPLETED_IN_FUTURE",
                f"completed_at {completed_at} is later than current_time {cfg.current_time}.",
                "completed_at",
            )
        if released_moment > now:
            raise Refusal(
                "RELEASED_IN_FUTURE",
                f"vehicle_released_at {vehicle_released_at} is later than current_time {cfg.current_time}.",
                "vehicle_released_at",
            )

        incoming = {
            "completion_id": completion_id,
            "completion_version": completion_version,
            "predecessor_version": predecessor_version,
            "claim_id": claim_id,
            "estimate_id": estimate_id,
            "estimate_version": estimate_version,
            "authorization_id": authorization_id,
            "authorization_version": authorization_version,
            "final_amount": _r2(amount),
            "currency": currency,
            "completed_at": completed_at,
            "vehicle_released_at": vehicle_released_at,
            "status": status,
        }

        existing_sequences = [row.replacement_sequence for row in cfg.completions.values()]
        replacement_sequence = (max(existing_sequences) if existing_sequences else 0) + 1
        first_received_at = cfg.current_time
        chain = [row for row in cfg.completions.values() if row.completion_id == completion_id]
        if chain:
            chain_current = max(chain, key=lambda row: row.completion_version)
            # A higher version keeps the chain's first receipt time, so the fixed paid_at of an
            # existing payment advice stays a valid lower-bound predecessor of this amendment.
            first_received_at = chain_current.received_at
            replacement_sequence = chain_current.replacement_sequence
            if chain_current.completion_version == completion_version and _completion_wire(chain_current) == incoming:
                raise Refusal(
                    "DUPLICATE_IMPORT",
                    f"Completion {completion_id} v{completion_version} is already stored with these exact values; "
                    "no write was made.",
                    "completion_id",
                )
            if completion_version != chain_current.completion_version + 1:
                raise Refusal(
                    "VERSION_CONFLICT",
                    f"completion_version must be {chain_current.completion_version + 1} (current version "
                    f"{chain_current.completion_version} plus one); received {completion_version}.",
                    "completion_version",
                )
            if predecessor_version != chain_current.completion_version:
                raise Refusal(
                    "PREDECESSOR_MISMATCH",
                    f"predecessor_version must be {chain_current.completion_version}; received "
                    f"{predecessor_version!r}.",
                    "predecessor_version",
                )
            for field_name, new_value, old_value in (
                ("claim_id", claim_id, chain_current.claim_id),
                ("estimate_id", estimate_id, chain_current.estimate_id),
                ("authorization_id", authorization_id, chain_current.authorization_id),
                ("completed_at", completed_at, chain_current.completed_at),
            ):
                if new_value != old_value:
                    raise Refusal(
                        "FIXED_FIELD_CHANGED",
                        f"{field_name} is fixed across versions of {completion_id} at {old_value!r}; received "
                        f"{new_value!r}. A changed subject reference or completion time needs a withdrawn "
                        "completion and a new completion_id.",
                        field_name,
                    )
        else:
            if completion_version != 1:
                raise Refusal(
                    "VERSION_CONFLICT",
                    f"A new completion_id starts at completion_version 1; received {completion_version}.",
                    "completion_version",
                )
            prior = _current_completion(cfg, claim_id)
            if prior is not None:
                if any(row.completion_id == prior.completion_id for row in cfg.payments.values()):
                    raise Refusal(
                        "COMPLETION_ALREADY_PAID",
                        f"Completion {prior.completion_id} already has a payment advice, so a replacement "
                        "completion_id is not accepted.",
                        "completion_id",
                    )
                identity_keys = ("completion_id", "completion_version", "predecessor_version")
                prior_payload = {
                    key: value
                    for key, value in _completion_wire(prior).items()
                    if key not in identity_keys
                }
                incoming_payload = {
                    key: value for key, value in incoming.items() if key not in identity_keys
                }
                if prior_payload == incoming_payload:
                    raise Refusal(
                        "DUPLICATE_IMPORT",
                        f"Completion {prior.completion_id} v{prior.completion_version} already carries "
                        "these exact values; a replacement completion_id must differ in at least one "
                        "wire value other than its identifier or version.",
                        "completion_id",
                    )

        candidate = cfg.model_copy(deep=True)
        row = ReceivedRepairCompletion(
            row_key=f"{completion_id}#v{completion_version}",
            completion_id=completion_id,
            completion_version=completion_version,
            predecessor_version=predecessor_version,
            claim_id=claim_id,
            estimate_id=estimate_id,
            estimate_version=estimate_version,
            authorization_id=authorization_id,
            authorization_version=authorization_version,
            final_amount=_r2(amount),
            currency="USD",
            completed_at=completed_at,
            vehicle_released_at=vehicle_released_at,
            status="COMPLETED",
            replacement_sequence=replacement_sequence,
            superseded_by_completion_id=None,
            received_at=first_received_at,
            is_current=False,
            is_stale=False,
        )
        candidate.completions[row.row_key] = row
        self.config = MainModel.model_validate(candidate.model_dump())
        return _completion_wire(self.config.completions[row.row_key])

    def _export_payment_advice(
        self,
        claim_id: str,
        completion_id: str,
        amount_raw: object,
        paid_at: str,
        payment_id: Optional[str],
    ) -> dict:
        _require_str(claim_id, "claim_id")
        _require_str(completion_id, "completion_id")
        amount = _require_non_negative_money(amount_raw, "amount")
        moment = _parse_ts(paid_at, "paid_at")
        if payment_id is not None:
            _require_str(payment_id, "payment_id")

        cfg = self.config
        if claim_id not in cfg.claims:
            raise Refusal(
                "CLAIM_NOT_FOUND",
                f"Claim {claim_id!r} is not held by this desk; claims on file: {sorted(cfg.claims)}.",
                "claim_id",
            )
        completion = _current_completion(cfg, claim_id)
        if completion is None or completion.completion_id != completion_id:
            current_label = (
                "none" if completion is None else f"{completion.completion_id} v{completion.completion_version}"
            )
            raise Refusal(
                "COMPLETION_NOT_CURRENT",
                f"completion_id {completion_id!r} is not the claim's current completion "
                f"(current: {current_label}).",
                "completion_id",
            )
        if _completion_is_stale(cfg, completion):
            raise Refusal(
                "COMPLETION_STALE",
                f"Completion {completion_id} v{completion.completion_version} cites authorization "
                f"{completion.authorization_id} v{completion.authorization_version} and estimate "
                f"{completion.estimate_id} v{completion.estimate_version}, which no longer match the claim's "
                "current ISSUED authorization and current estimate.",
                "completion_id",
            )
        current_authorization = _current_authorization(cfg, claim_id)
        if current_authorization is None or current_authorization.status != "ISSUED":
            raise Refusal(
                "AUTHORIZATION_NOT_CURRENT",
                f"Claim {claim_id} has no current ISSUED repair authorization to pay against.",
                "claim_id",
            )
        if current_authorization.decision not in ("APPROVED", "PARTIAL"):
            raise Refusal(
                "AUTHORIZATION_NOT_AUTHORIZING",
                f"Current authorization {current_authorization.authorization_id} "
                f"v{current_authorization.authorization_version} carries decision "
                f"{current_authorization.decision}; only an APPROVED or PARTIAL decision authorizes payment.",
                "claim_id",
            )
        if not _amount_eq(current_authorization.approved_amount, completion.final_amount):
            raise Refusal(
                "AMOUNT_MISMATCH",
                f"Completion final_amount {_r2(completion.final_amount)} no longer equals the current "
                f"authorization approved_amount {_r2(current_authorization.approved_amount)}.",
                "completion_id",
            )
        if amount != _money(current_authorization.approved_amount):
            raise Refusal(
                "AMOUNT_MISMATCH",
                f"amount {amount} must equal the authorization's approved_amount "
                f"{_r2(current_authorization.approved_amount)}.",
                "amount",
            )
        if moment < _ts_dt(completion.completed_at):
            raise Refusal(
                "PAID_BEFORE_COMPLETION",
                f"paid_at {paid_at} is earlier than completed_at {completion.completed_at}.",
                "paid_at",
            )
        if moment < _ts_dt(completion.received_at):
            raise Refusal(
                "PAID_BEFORE_RECEIPT",
                f"paid_at {paid_at} is earlier than the completion's receipt at {completion.received_at}.",
                "paid_at",
            )
        if moment > _ts_dt(cfg.current_time):
            raise Refusal(
                "PAID_IN_FUTURE",
                f"paid_at {paid_at} is later than current_time {cfg.current_time}.",
                "paid_at",
            )

        candidate = cfg.model_copy(deep=True)
        if payment_id is None:
            if any(
                row.claim_id == claim_id and row.completion_id == completion_id
                for row in cfg.payments.values()
            ):
                raise Refusal(
                    "DUPLICATE_PAYMENT",
                    f"Completion {completion_id} already has a payment advice; pass its payment_id to correct the "
                    "amount as a higher version.",
                    "completion_id",
                )
            year = cfg.current_time[:4]
            taken = {row.payment_id for row in candidate.payments.values()}
            new_id, new_seq = _allocate_id(f"PAY-{year}-", candidate.payment_seq, taken)
            row = PaymentAdvice(
                row_key=f"{new_id}#v1",
                payment_id=new_id,
                payment_version=1,
                predecessor_version=None,
                claim_id=claim_id,
                completion_id=completion_id,
                amount=float(amount),
                currency="USD",
                paid_at=paid_at,
                status="PAID",
                is_current=False,
                is_stale=False,
            )
            candidate.payments[row.row_key] = row
            candidate.payment_seq = new_seq
            self.config = MainModel.model_validate(candidate.model_dump())
            return _payment_wire(self.config.payments[row.row_key])

        chain_current = _chain_current_payment(cfg, payment_id)
        if chain_current is None:
            raise Refusal(
                "PAYMENT_NOT_FOUND",
                f"payment_id {payment_id!r} has no stored versions; omit payment_id to allocate a new advice.",
                "payment_id",
            )
        if chain_current.claim_id != claim_id:
            raise Refusal(
                "PAYMENT_CLAIM_MISMATCH",
                f"Payment {payment_id} pays claim {chain_current.claim_id}, not {claim_id}.",
                "claim_id",
            )
        if chain_current.completion_id != completion_id:
            raise Refusal(
                "COMPLETION_ID_CHANGED",
                f"completion_id is fixed across versions of {payment_id} at {chain_current.completion_id}; "
                f"received {completion_id!r}.",
                "completion_id",
            )
        if moment != _ts_dt(chain_current.paid_at):
            raise Refusal(
                "PAID_AT_CHANGED",
                f"paid_at is fixed across versions of {payment_id} at {chain_current.paid_at}; resend that value "
                f"(received {paid_at}).",
                "paid_at",
            )
        if _amount_eq(chain_current.amount, amount):
            raise Refusal(
                "DUPLICATE_PAYMENT",
                f"Payment {payment_id} v{chain_current.payment_version} already carries amount "
                f"{_r2(chain_current.amount)}; a correction must change the amount.",
                "amount",
            )
        new_version = chain_current.payment_version + 1
        row = PaymentAdvice(
            row_key=f"{payment_id}#v{new_version}",
            payment_id=payment_id,
            payment_version=new_version,
            predecessor_version=chain_current.payment_version,
            claim_id=claim_id,
            completion_id=completion_id,
            amount=float(amount),
            currency="USD",
            paid_at=chain_current.paid_at,
            status="PAID",
            is_current=False,
            is_stale=False,
        )
        candidate.payments[row.row_key] = row
        self.config = MainModel.model_validate(candidate.model_dump())
        return _payment_wire(self.config.payments[row.row_key])


# --------------------------------------------------------------------------------------
# authoring policy and validation
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/policies",
        "/claims",
        "/assignments",
        "/estimates",
        "/authorizations",
        "/completions",
        "/payments",
        "/business_calendar/holiday_dates",
    ],
    "advance": [],
    "protected": [
        "/policies/*/policy_id",
        "/claims/*/claim_id",
        "/assignments/*/assignment_id",
        "/assignments/*/assigned_at",
        "/estimates/*/estimate_id",
        "/estimates/*/submitted_at",
        "/authorizations/*/authorization_id",
        "/authorizations/*/issued_at",
        "/completions/*/completion_id",
        "/completions/*/completed_at",
        "/payments/*/payment_id",
        "/payments/*/paid_at",
    ],
    "collections": {
        "/policies": {"key": "policy_id"},
        "/claims": {"key": "claim_id"},
        "/assignments": {
            "key": "row_key",
            "counter": "/assignment_seq",
            "counter_prefix": "ASN-2026-",
            "counter_offset": 0,
        },
        "/estimates": {"key": "row_key"},
        "/authorizations": {
            "key": "row_key",
            "counter": "/authorization_seq",
            "counter_prefix": "AUTH-2026-",
            "counter_offset": 0,
        },
        "/completions": {"key": "row_key"},
        "/payments": {
            "key": "row_key",
            "counter": "/payment_seq",
            "counter_prefix": "PAY-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants of an authored/advanced state without mutating it."""
    policies = after.get("policies") or {}
    claims = after.get("claims") or {}
    assignments = after.get("assignments") or {}
    estimates = after.get("estimates") or {}
    authorizations = after.get("authorizations") or {}
    completions = after.get("completions") or {}
    payments = after.get("payments") or {}

    for claim_id, claim in claims.items():
        policy_id = claim.get("policy_id")
        if policy_id not in policies:
            raise ValueError(
                f"claim {claim_id} field policy_id={policy_id!r} references no policy; "
                f"accepted values are {sorted(policies)}"
            )

    for key, row in assignments.items():
        claim = claims.get(row.get("claim_id"))
        if claim is None:
            raise ValueError(
                f"assignment {key} field claim_id={row.get('claim_id')!r} references no claim; "
                f"accepted values are {sorted(claims)}"
            )
        if row.get("policy_id") != claim.get("policy_id"):
            raise ValueError(
                f"assignment {key} field policy_id={row.get('policy_id')!r} must copy the claim's "
                f"policy_id {claim.get('policy_id')!r}"
            )

    for key, row in estimates.items():
        claim = claims.get(row.get("claim_id"))
        if claim is None:
            raise ValueError(
                f"estimate {key} field claim_id={row.get('claim_id')!r} references no claim; "
                f"accepted values are {sorted(claims)}"
            )
        if row.get("assignment_id") not in {r.get("assignment_id") for r in assignments.values()}:
            raise ValueError(
                f"estimate {key} field assignment_id={row.get('assignment_id')!r} references no stored "
                "assignment"
            )

    for key, row in authorizations.items():
        if row.get("claim_id") not in claims:
            raise ValueError(
                f"authorization {key} field claim_id={row.get('claim_id')!r} references no claim; "
                f"accepted values are {sorted(claims)}"
            )
        if not any(
            r.get("estimate_id") == row.get("estimate_id")
            and r.get("estimate_version") == row.get("estimate_version")
            for r in estimates.values()
        ):
            raise ValueError(
                f"authorization {key} cites estimate {row.get('estimate_id')!r} "
                f"version {row.get('estimate_version')!r}, which is not stored; import that estimate "
                "version first"
            )

    for key, row in completions.items():
        if row.get("claim_id") not in claims:
            raise ValueError(
                f"completion {key} field claim_id={row.get('claim_id')!r} references no claim; "
                f"accepted values are {sorted(claims)}"
            )
        if not any(
            r.get("authorization_id") == row.get("authorization_id")
            and r.get("authorization_version") == row.get("authorization_version")
            for r in authorizations.values()
        ):
            raise ValueError(
                f"completion {key} cites authorization {row.get('authorization_id')!r} version "
                f"{row.get('authorization_version')!r}, which is not stored; store that authorization "
                "version first"
            )

    for key, row in payments.items():
        if row.get("claim_id") not in claims:
            raise ValueError(
                f"payment {key} field claim_id={row.get('claim_id')!r} references no claim; "
                f"accepted values are {sorted(claims)}"
            )
        if not any(r.get("completion_id") == row.get("completion_id") for r in completions.values()):
            raise ValueError(
                f"payment {key} field completion_id={row.get('completion_id')!r} references no stored "
                "completion"
            )

    for label, rows, id_field, version_field, predecessor_field, event_field in (
        ("assignment", assignments, "assignment_id", "assignment_version", "predecessor_version", "assigned_at"),
        ("estimate", estimates, "estimate_id", "estimate_version", "predecessor_version", "submitted_at"),
        (
            "authorization",
            authorizations,
            "authorization_id",
            "authorization_version",
            "predecessor_version",
            "issued_at",
        ),
        ("completion", completions, "completion_id", "completion_version", "predecessor_version", "completed_at"),
        ("payment", payments, "payment_id", "payment_version", "predecessor_version", "paid_at"),
    ):
        chains: Dict[object, List[dict]] = {}
        for row in rows.values():
            chains.setdefault(row.get(id_field), []).append(row)
        for record_id, chain_rows in chains.items():
            versions = sorted(row.get(version_field) for row in chain_rows)
            if versions != list(range(1, len(versions) + 1)):
                raise ValueError(
                    f"{label} {record_id} versions {versions} are not contiguous from 1; store each "
                    "version exactly once"
                )
            events = {row.get(event_field) for row in chain_rows}
            if len(events) > 1:
                raise ValueError(
                    f"{label} {record_id} field {event_field} must be identical across versions; "
                    f"accepted values are a single event time, found {sorted(events)}"
                )
            for row in chain_rows:
                expected = None if row.get(version_field) == 1 else row.get(version_field) - 1
                if row.get(predecessor_field) != expected:
                    raise ValueError(
                        f"{label} {record_id} version {row.get(version_field)} field "
                        f"{predecessor_field}={row.get(predecessor_field)!r} must be {expected!r}"
                    )


DATABASE_SCHEMA = [
    Policy,
    Claim,
    ClaimAssignment,
    EstimateLineItem,
    ReceivedEstimate,
    RepairAuthorization,
    ReceivedRepairCompletion,
    PaymentAdvice,
    BusinessCalendar,
    MainModel,
]

TOOL_CLASS = ZumbroMutual
