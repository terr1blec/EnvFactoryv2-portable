"""NorthStarCollision — North Star Collision's estimator desk.

Imports insurer claim assignments and repair authorizations, prepares versioned
estimates and supplements, orders parts, books rentals, records repair completion
and reconciles payment advice for a Rochester, Minnesota body shop (SHOP-001).
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None

_TWO = Decimal("0.01")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|z|\+00:00)$"
)
_SHOP_ID = "SHOP-001"
_SHOP_NAME = "NorthStarCollision"
_SHIP_TO = "NorthStarCollision, 1200 7th St NW, Rochester, MN 55901"
_INITIAL_TIME = "2026-04-15T13:00:00+00:00"
_OPENING_CLAIM = "CLM-2026-0142"
_OPENING_VIN = "1FTFW1E50MFA12345"


# ---------------------------------------------------------------------------
# Refusals and small parsing helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that never mutates state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"success": False, "error": body}


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field)


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer; got {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_number(value, field: str, minimum: Optional[Decimal] = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a JSON number; got {type(value).__name__}.",
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    dec = Decimal(str(value))
    if not dec.is_finite():
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    if minimum is not None and dec < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}; got {value}.", field)
    return dec


def _req_currency(value, field: str = "currency") -> str:
    code = _req_str(value, field)
    if code != "USD":
        raise _Refusal(
            "invalid_currency",
            f"{field} must be USD in this Rochester network; got {code!r}.",
            field,
        )
    return code


def _req_enum(value, allowed, field: str) -> str:
    text = _req_str(value, field)
    if text not in allowed:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be one of {sorted(allowed)}; got {text!r}.",
            field,
        )
    return text


_TS_REQUIREMENT = (
    "must be an ISO 8601 UTC timestamp with a 'T' separator and an explicit UTC designator "
    "(Z or +00:00), e.g. 2026-04-15T13:00:00Z"
)


def _parse_ts(value, field: str = "timestamp") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_timestamp",
            f"{field} {_TS_REQUIREMENT}; got {value!r}.",
            field,
        )
    text = value.strip()
    if not _ISO_TS_RE.match(text):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} {_TS_REQUIREMENT}; got {value!r}.",
            field,
        )
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} {_TS_REQUIREMENT}; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} {_TS_REQUIREMENT}; got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_ts(dt: datetime) -> str:
    """Render an aware datetime as canonical ISO 8601 UTC text ending in Z."""
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _norm_ts(value, field: str = "timestamp") -> str:
    """Parse an ISO 8601 instant and return its canonical UTC Z form for storage."""
    return _fmt_ts(_parse_ts(value, field))


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        raise _Refusal(
            "invalid_date",
            f"{field} must be an America/Chicago calendar date in YYYY-MM-DD form; got {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("invalid_date", f"{field} is not a real calendar date: {value!r}.", field)


def _chicago_offset(utc_dt: datetime) -> timedelta:
    """US Central offset fallback when tzdata is unavailable."""
    year = utc_dt.year
    march_first = date(year, 3, 1)
    second_sunday = march_first + timedelta(days=(6 - march_first.weekday()) % 7) + timedelta(days=7)
    november_first = date(year, 11, 1)
    first_sunday = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    local_standard = utc_dt - timedelta(hours=6)
    dst_start = datetime.combine(second_sunday, dtime(2, 0))
    dst_end = datetime.combine(first_sunday, dtime(2, 0))
    if dst_start <= local_standard < dst_end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _local_date(utc_dt: datetime) -> date:
    if _CHICAGO_TZ is not None:
        return utc_dt.astimezone(_CHICAGO_TZ).date()
    return (utc_dt + _chicago_offset(utc_dt)).date()


def _compute_totals(items: List[dict], tax_rate: float) -> tuple:
    """Return (subtotal, tax_amount, total_amount) as 2dp USD floats from unrounded extensions."""
    subtotal = Decimal("0")
    for item in items:
        hours = Decimal(str(item["labor_hours"]))
        rate = Decimal(str(item["labor_rate"]))
        price = Decimal(str(item["part_price"]))
        subtotal += hours * rate + price
    subtotal_q = subtotal.quantize(_TWO, ROUND_HALF_UP)
    tax_q = (subtotal * Decimal(str(tax_rate))).quantize(_TWO, ROUND_HALF_UP)
    total_q = subtotal_q + tax_q
    return float(subtotal_q), float(tax_q), float(total_q)


def _q(value) -> Decimal:
    return Decimal(str(value)).quantize(_TWO, ROUND_HALF_UP)


_COMPLETION_WIRE_FIELDS = (
    "completion_id",
    "completion_version",
    "predecessor_version",
    "claim_id",
    "estimate_id",
    "estimate_version",
    "authorization_id",
    "authorization_version",
    "final_amount",
    "currency",
    "completed_at",
    "vehicle_released_at",
    "status",
)


def _completion_wire(record: RepairCompletion) -> dict:
    """Serialize only the shared completion wire fields; retirement stays shop-local."""
    data = record.model_dump()
    return {name: data[name] for name in _COMPLETION_WIRE_FIELDS}


# ---------------------------------------------------------------------------
# Pydantic state models
# ---------------------------------------------------------------------------
class ShopProfile(BaseModel):
    shop_id: str = Field(_SHOP_ID, description="Shop identifier carried on every wire this desk produces.")
    shop_name: str = Field(_SHOP_NAME, description="Trading name of the repair shop.")
    ship_to: str = Field(_SHIP_TO, description="Fixed delivery address used on part orders.")
    city: str = Field("Rochester", description="City of the shop.")
    state: str = Field("Minnesota", description="State of the shop.")
    country: str = Field("United States", description="Country of the shop.")
    time_zone: str = Field("America/Chicago", description="IANA time zone used for the shop's calendar dates.")
    tax_rate: float = Field(
        0.07,
        ge=0.0,
        description="Shop-local presented tax rate applied to the unrounded subtotal when an estimate is drafted or exported.",
    )


class EstimateLineItem(BaseModel):
    line_number: int = Field(..., ge=1, description="Line number inside the estimate; unique and strictly ascending.")
    description: str = Field(..., description="Priced operation or part description.")
    part_number: Optional[str] = Field(None, description="Part number when the line includes a part; null for labor-only lines.")
    labor_hours: float = Field(0.0, ge=0.0, description="Labor hours for the line, decimal hours.")
    labor_rate: float = Field(0.0, ge=0.0, description="Labor rate for the line, USD per hour.")
    part_price: float = Field(0.0, ge=0.0, description="Part and materials price for the line, USD.")


class OrderLineItem(BaseModel):
    line_number: int = Field(..., ge=1, description="Line number inside the part order.")
    part_number: str = Field(..., description="Ordered part number, taken from a current estimate line.")
    description: str = Field(..., description="Part description copied from the matching estimate line.")
    quantity: int = Field(..., ge=1, description="Ordered quantity, integer.")
    unit: Literal["each", "set"] = Field(..., description="Ordered unit: each or set.")
    unit_price: float = Field(..., ge=0.0, description="Unit price in USD taken from the matching estimate line.")


class ShipmentLineItem(BaseModel):
    line_number: int = Field(..., ge=1, description="Line number inside the shipment confirmation.")
    part_number: str = Field(..., description="Shipped part number.")
    quantity_shipped: int = Field(..., ge=0, description="Quantity shipped on this line, integer; may be less than ordered.")
    unit: Literal["each", "set"] = Field(..., description="Shipped unit: each or set.")


class ClaimAssignment(BaseModel):
    assignment_id: str = Field(..., description="Insurer-assigned assignment identifier, e.g. ASN-2026-0042.")
    assignment_version: int = Field(..., ge=1, description="Version counter for this assignment_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior assignment_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Insurer claim identifier, e.g. CLM-2026-0142.")
    policy_id: str = Field(..., description="Policy identifier, e.g. POL-AUTO-7714.")
    insured_name: str = Field(..., description="Named insured.")
    vehicle_vin: str = Field(..., description="Vehicle VIN, e.g. 1FTFW1E50MFA12345.")
    vehicle_make: str = Field(..., description="Vehicle make.")
    vehicle_model: str = Field(..., description="Vehicle model.")
    vehicle_year: int = Field(..., ge=1900, description="Vehicle model year.")
    loss_date: str = Field(..., description="America/Chicago calendar date of loss, YYYY-MM-DD.")
    deductible_amount: float = Field(..., ge=0.0, description="Deductible in USD with two decimals.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    assigned_shop_id: str = Field(..., description="Shop receiving the assignment; SHOP-001 for this desk.")
    assigned_at: str = Field(..., description="ISO 8601 UTC assignment event time, fixed across versions.")
    status: Literal["SENT"] = Field("SENT", description="SENT.")


class EstimateDraft(BaseModel):
    estimate_id: str = Field(..., description="Shop-local estimate chain identifier, e.g. EST-2026-0031.")
    target_version: int = Field(..., ge=1, description="Estimate version that export_estimate will create from this draft.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Version this target_version follows; null for version 1.")
    claim_id: str = Field(..., description="Claim copied from the current imported assignment.")
    assignment_id: str = Field(..., description="Current assignment supplying the claim and vehicle.")
    shop_id: str = Field(..., description="SHOP-001, copied from the assignment's assigned_shop_id.")
    vehicle_vin: str = Field(..., description="VIN copied from the assignment.")
    estimate_type: Literal["INITIAL", "SUPPLEMENT"] = Field(..., description="INITIAL for the first estimate or a correction; SUPPLEMENT for added damage.")
    supplement_reason: Optional[str] = Field(None, description="Null for INITIAL; the added-damage reason for SUPPLEMENT.")
    line_items: List[EstimateLineItem] = Field(..., description="Full current repair scope as line item objects, never a delta.")
    subtotal: float = Field(..., ge=0.0, description="USD sum of unrounded line extensions, rounded half-up to two decimals.")
    tax_amount: float = Field(..., ge=0.0, description="USD presented tax on the unrounded subtotal, rounded half-up to two decimals.")
    total_amount: float = Field(..., ge=0.0, description="USD subtotal plus tax_amount.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")


class EstimateVersion(BaseModel):
    estimate_id: str = Field(..., description="Estimate chain identifier, fixed across versions.")
    estimate_version: int = Field(..., ge=1, description="Version counter for this estimate_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior estimate_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    assignment_id: str = Field(..., description="Source claim assignment identifier, fixed across versions.")
    shop_id: str = Field(..., description="Shop that produced the estimate; SHOP-001.")
    vehicle_vin: str = Field(..., description="Vehicle VIN from the assignment, fixed across versions.")
    estimate_type: Literal["INITIAL", "SUPPLEMENT"] = Field(..., description="INITIAL for the first scope or a correction; SUPPLEMENT for added damage.")
    supplement_reason: Optional[str] = Field(None, description="Null for INITIAL; the added-damage reason for SUPPLEMENT.")
    line_items: List[EstimateLineItem] = Field(..., description="Full current repair scope for this version, never a delta.")
    subtotal: float = Field(..., ge=0.0, description="USD subtotal, two decimals.")
    tax_amount: float = Field(..., ge=0.0, description="USD presented tax, two decimals.")
    total_amount: float = Field(..., ge=0.0, description="USD total, two decimals.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    submitted_at: str = Field(..., description="ISO 8601 UTC export time, fixed across all versions of this estimate_id.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(..., description="SUBMITTED or WITHDRAWN.")


class RepairAuthorization(BaseModel):
    authorization_id: str = Field(..., description="Repair authorization chain identifier, e.g. AUTH-2026-0087.")
    authorization_version: int = Field(..., ge=1, description="Version counter for this authorization_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior authorization_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    estimate_id: str = Field(..., description="Estimate chain being decided, fixed across versions.")
    estimate_version: int = Field(..., ge=1, description="Exact estimate version being decided, fixed across versions.")
    decision: Literal["APPROVED", "PARTIAL", "DENIED", "REVOKED"] = Field(..., description="Insurer decision on the estimate version.")
    decision_reason: Optional[str] = Field(None, description="Null when APPROVED; otherwise the explanation.")
    approved_amount: float = Field(..., ge=0.0, description="USD amount approved; PARTIAL caps work and completion final_amount, DENIED/REVOKED permits no repair.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    issued_at: str = Field(..., description="ISO 8601 UTC issuance time, fixed across versions.")
    status: Literal["ISSUED", "REVOKED"] = Field(..., description="ISSUED or REVOKED.")


class PartOrder(BaseModel):
    order_id: str = Field(..., description="Part order chain identifier, e.g. PO-2026-0512.")
    order_version: int = Field(..., ge=1, description="Version counter for this order_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior order_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    estimate_id: str = Field(..., description="Estimate chain cited by the order, fixed across versions.")
    estimate_version: int = Field(..., ge=1, description="Estimate version cited by the order, fixed across versions.")
    shop_id: str = Field(..., description="Ship-from shop; SHOP-001.")
    ship_to: str = Field(..., description="Fixed delivery address of the shop.")
    line_items: List[OrderLineItem] = Field(..., description="Ordered parts with integer quantities; the wire carries no order total.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    ordered_at: str = Field(..., description="ISO 8601 UTC order event time, fixed across versions.")
    status: Literal["ORDERED", "CANCELLED"] = Field(..., description="ORDERED or CANCELLED.")


class ShipmentConfirmation(BaseModel):
    shipment_id: str = Field(..., description="Shipment confirmation chain identifier, e.g. SHP-2026-0781.")
    shipment_version: int = Field(..., ge=1, description="Version counter for this shipment_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior shipment_version of this ID; null for version 1.")
    order_id: str = Field(..., description="Part order being shipped, fixed across versions.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    carrier: str = Field(..., description="Carrier name, e.g. UPS.")
    tracking_number: str = Field(..., description="Carrier tracking number.")
    shipped_at: str = Field(..., description="ISO 8601 UTC shipment event time, fixed across versions.")
    estimated_delivery_date: str = Field(..., description="America/Chicago calendar date, YYYY-MM-DD.")
    line_items: List[ShipmentLineItem] = Field(..., description="Shipped quantities, which may be less than ordered.")
    status: Literal["SHIPPED"] = Field("SHIPPED", description="SHIPPED.")


class RentalRequest(BaseModel):
    rental_request_id: str = Field(..., description="Rental request chain identifier, e.g. RR-2026-0233.")
    request_version: int = Field(..., ge=1, description="Version counter for this rental_request_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior request_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    vehicle_vin: str = Field(..., description="VIN copied from the assignment, fixed across versions.")
    driver_name: str = Field(..., description="Driver name; defaults to the assignment insured_name.")
    requested_vehicle_class: str = Field(..., description="Requested Bridgeway vehicle class; MIDSIZE.")
    requested_pickup_date: str = Field(..., description="America/Chicago pickup date, YYYY-MM-DD.")
    requested_return_date: str = Field(..., description="America/Chicago return date, YYYY-MM-DD.")
    requested_at: str = Field(..., description="ISO 8601 UTC request event time, fixed across versions.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(..., description="REQUESTED or CANCELLED.")


class RentalConfirmation(BaseModel):
    rental_confirmation_id: str = Field(..., description="Confirmation chain identifier, e.g. RC-2026-0456.")
    confirmation_version: int = Field(..., ge=1, description="Version counter for this rental_confirmation_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior confirmation_version of this ID; null for version 1.")
    rental_request_id: str = Field(..., description="Rental request being confirmed, fixed across versions.")
    claim_id: str = Field(..., description="Claim identifier.")
    reservation_id: str = Field(..., description="Bridgeway reservation identifier, fixed across versions.")
    vehicle_class: str = Field(..., description="Peer vehicle class, stored as received.")
    pickup_location: str = Field(..., description="Free-text pickup location from Bridgeway.")
    pickup_date: str = Field(..., description="America/Chicago pickup date, YYYY-MM-DD.")
    return_date: str = Field(..., description="America/Chicago return date, YYYY-MM-DD.")
    daily_rate: float = Field(..., ge=0.0, description="Daily rate in USD per day; MIDSIZE reference is 52.00.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    confirmed_at: str = Field(..., description="ISO 8601 UTC confirmation event time, fixed across versions.")
    status: Literal["CONFIRMED", "CANCELLED"] = Field(..., description="CONFIRMED or CANCELLED; a confirmation is a reservation, not vehicle custody.")


class RepairCompletion(BaseModel):
    completion_id: str = Field(..., description="Completion chain identifier, e.g. CMP-2026-0099.")
    completion_version: int = Field(..., ge=1, description="Version counter for this completion_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior completion_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    estimate_id: str = Field(..., description="Estimate chain the completed work references, fixed across versions.")
    estimate_version: int = Field(..., ge=1, description="Exact estimate version the completed work references, fixed across versions.")
    authorization_id: str = Field(..., description="Repair authorization chain the completion references, fixed across versions.")
    authorization_version: int = Field(..., ge=1, description="Exact authorization version the completion references, fixed across versions.")
    final_amount: float = Field(..., ge=0.0, description="USD final repair amount, two decimals; must not exceed approved_amount.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    completed_at: str = Field(..., description="ISO 8601 UTC completion event time, fixed across versions.")
    vehicle_released_at: str = Field(..., description="ISO 8601 UTC vehicle release time, at or after completed_at, fixed across versions.")
    status: Literal["COMPLETED"] = Field("COMPLETED", description="COMPLETED.")
    retired: bool = Field(False, description="Simulator-local flag set by retire_repair_completion for the whole completion_id; not a wire status.")
    retired_at: Optional[str] = Field(None, description="ISO 8601 UTC local retirement time, or null when not retired.")


class PaymentAdvice(BaseModel):
    payment_id: str = Field(..., description="Payment advice chain identifier, e.g. PAY-2026-0311.")
    payment_version: int = Field(..., ge=1, description="Version counter for this payment_id; the highest version is current.")
    predecessor_version: Optional[int] = Field(None, ge=1, description="Immediately prior payment_version of this ID; null for version 1.")
    claim_id: str = Field(..., description="Claim identifier, fixed across versions.")
    completion_id: str = Field(..., description="Repair completion being paid, fixed across versions.")
    amount: float = Field(..., ge=0.0, description="USD payment amount stored verbatim; never netted against the deductible or final_amount.")
    currency: Literal["USD"] = Field("USD", description="Literal USD.")
    paid_at: str = Field(..., description="ISO 8601 UTC payment event time, fixed across versions.")
    status: Literal["PAID"] = Field("PAID", description="PAID.")


def _opening_draft() -> EstimateDraft:
    lines = [
        EstimateLineItem(
            line_number=1,
            description="Front bumper cover replacement",
            part_number="FO-1042",
            labor_hours=4.5,
            labor_rate=85.0,
            part_price=420.0,
        )
    ]
    subtotal, tax, total = _compute_totals([line.model_dump() for line in lines], 0.07)
    return EstimateDraft(
        estimate_id="EST-2026-0031",
        target_version=1,
        predecessor_version=None,
        claim_id=_OPENING_CLAIM,
        assignment_id="ASN-2026-0042",
        shop_id=_SHOP_ID,
        vehicle_vin=_OPENING_VIN,
        estimate_type="INITIAL",
        supplement_reason=None,
        line_items=lines,
        subtotal=subtotal,
        tax_amount=tax,
        total_amount=total,
        currency="USD",
    )


def _opening_assignments() -> Dict[str, List[ClaimAssignment]]:
    return {
        "ASN-2026-0042": [
            ClaimAssignment(
                assignment_id="ASN-2026-0042",
                assignment_version=1,
                predecessor_version=None,
                claim_id=_OPENING_CLAIM,
                policy_id="POL-AUTO-7714",
                insured_name="Dana Whitfield",
                vehicle_vin=_OPENING_VIN,
                vehicle_make="Ford",
                vehicle_model="F-150",
                vehicle_year=2021,
                loss_date="2026-04-12",
                deductible_amount=500.0,
                currency="USD",
                assigned_shop_id=_SHOP_ID,
                assigned_at="2026-04-14T15:30:00Z",
                status="SENT",
            )
        ]
    }


def _opening_drafts() -> Dict[str, EstimateDraft]:
    return {"EST-2026-0031": _opening_draft()}


class NorthStarCollisionState(BaseModel):
    current_time: str = Field(_INITIAL_TIME, description="Current instant of the shared clock, ISO 8601 UTC; only the runtime advances it.")
    shop: ShopProfile = Field(default_factory=ShopProfile, description="Shop profile supplying shop_id, ship-to address and presented tax rate.")
    assignments: Dict[str, List[ClaimAssignment]] = Field(default_factory=_opening_assignments, description="Imported claim assignment versions keyed by assignment_id.")
    estimate_drafts: Dict[str, EstimateDraft] = Field(default_factory=_opening_drafts, description="Unsent local estimate drafts keyed by estimate_id.")
    estimates: Dict[str, List[EstimateVersion]] = Field(default_factory=dict, description="Exported estimate versions keyed by estimate_id.")
    repair_authorizations: Dict[str, List[RepairAuthorization]] = Field(default_factory=dict, description="Imported repair authorization versions keyed by authorization_id.")
    part_orders: Dict[str, List[PartOrder]] = Field(default_factory=dict, description="Exported part order versions keyed by order_id.")
    shipments: Dict[str, List[ShipmentConfirmation]] = Field(default_factory=dict, description="Imported shipment confirmation versions keyed by shipment_id.")
    rental_requests: Dict[str, List[RentalRequest]] = Field(default_factory=dict, description="Exported rental request versions keyed by rental_request_id.")
    rental_confirmations: Dict[str, List[RentalConfirmation]] = Field(default_factory=dict, description="Imported rental confirmation versions keyed by rental_confirmation_id.")
    repair_completions: Dict[str, List[RepairCompletion]] = Field(default_factory=dict, description="Exported repair completion versions keyed by completion_id.")
    payment_advices: Dict[str, List[PaymentAdvice]] = Field(default_factory=dict, description="Imported payment advice versions keyed by payment_id.")


DATABASE_SCHEMA = [
    ShopProfile,
    EstimateLineItem,
    OrderLineItem,
    ShipmentLineItem,
    ClaimAssignment,
    EstimateDraft,
    EstimateVersion,
    RepairAuthorization,
    PartOrder,
    ShipmentConfirmation,
    RentalRequest,
    RentalConfirmation,
    RepairCompletion,
    PaymentAdvice,
    NorthStarCollisionState,
]


# ---------------------------------------------------------------------------
# Line-item parsing
# ---------------------------------------------------------------------------
_ESTIMATE_LINE_KEYS = {"line_number", "description", "part_number", "labor_hours", "labor_rate", "part_price"}
_ORDER_LINE_KEYS = {"line_number", "part_number", "quantity", "unit"}
_SHIPMENT_LINE_KEYS = {"line_number", "part_number", "quantity_shipped", "unit"}


def _parse_estimate_lines(raw) -> List[EstimateLineItem]:
    if not isinstance(raw, list):
        raise _Refusal("invalid_argument", "line_items must be a list of line item objects.", "line_items")
    if not raw:
        raise _Refusal("invalid_argument", "line_items must contain at least one line item.", "line_items")
    lines: List[EstimateLineItem] = []
    previous = 0
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _Refusal("invalid_argument", f"line_items[{index}] must be an object.", "line_items")
        unknown = set(item) - _ESTIMATE_LINE_KEYS
        if unknown:
            raise _Refusal(
                "invalid_argument",
                f"line_items[{index}] has unsupported keys {sorted(unknown)}; allowed keys are {sorted(_ESTIMATE_LINE_KEYS)}.",
                "line_items",
            )
        line_number = _req_int(item.get("line_number"), f"line_items[{index}].line_number", minimum=1)
        if line_number <= previous:
            raise _Refusal(
                "invalid_line_number",
                f"line_items[{index}].line_number {line_number} must be greater than the previous line number {previous}.",
                "line_items",
            )
        previous = line_number
        description = _req_str(item.get("description"), f"line_items[{index}].description")
        part_number = item.get("part_number")
        if part_number is not None:
            part_number = _req_str(part_number, f"line_items[{index}].part_number")
        hours = _req_number(item.get("labor_hours", 0.0), f"line_items[{index}].labor_hours", minimum=Decimal("0"))
        rate = _req_number(item.get("labor_rate", 0.0), f"line_items[{index}].labor_rate", minimum=Decimal("0"))
        price = _req_number(item.get("part_price", 0.0), f"line_items[{index}].part_price", minimum=Decimal("0"))
        lines.append(
            EstimateLineItem(
                line_number=line_number,
                description=description,
                part_number=part_number,
                labor_hours=float(hours),
                labor_rate=float(rate),
                part_price=float(price),
            )
        )
    return lines


def _parse_order_lines(raw) -> List[dict]:
    if not isinstance(raw, list):
        raise _Refusal("invalid_argument", "line_items must be a list of order line objects when status is ORDERED.", "line_items")
    if not raw:
        raise _Refusal("invalid_argument", "line_items must contain at least one order line when status is ORDERED.", "line_items")
    entries: List[dict] = []
    seen_numbers = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _Refusal("invalid_argument", f"line_items[{index}] must be an object.", "line_items")
        unknown = set(item) - _ORDER_LINE_KEYS
        if unknown:
            raise _Refusal(
                "invalid_argument",
                f"line_items[{index}] has unsupported keys {sorted(unknown)}; allowed keys are {sorted(_ORDER_LINE_KEYS)}.",
                "line_items",
            )
        line_number = _req_int(item.get("line_number"), f"line_items[{index}].line_number", minimum=1)
        if line_number in seen_numbers:
            raise _Refusal("invalid_line_number", f"line_items[{index}].line_number {line_number} is duplicated.", "line_items")
        seen_numbers.add(line_number)
        entries.append(
            {
                "line_number": line_number,
                "part_number": _req_str(item.get("part_number"), f"line_items[{index}].part_number"),
                "quantity": _req_int(item.get("quantity"), f"line_items[{index}].quantity", minimum=1),
                "unit": _req_enum(item.get("unit"), {"each", "set"}, f"line_items[{index}].unit"),
            }
        )
    return entries


def _parse_shipment_lines(raw) -> List[ShipmentLineItem]:
    if not isinstance(raw, list):
        raise _Refusal("invalid_argument", "line_items must be a list of shipment line objects.", "line_items")
    if not raw:
        raise _Refusal("invalid_argument", "line_items must contain at least one shipment line.", "line_items")
    lines: List[ShipmentLineItem] = []
    seen_numbers = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise _Refusal("invalid_argument", f"line_items[{index}] must be an object.", "line_items")
        unknown = set(item) - _SHIPMENT_LINE_KEYS
        if unknown:
            raise _Refusal(
                "invalid_argument",
                f"line_items[{index}] has unsupported keys {sorted(unknown)}; allowed keys are {sorted(_SHIPMENT_LINE_KEYS)}.",
                "line_items",
            )
        line_number = _req_int(item.get("line_number"), f"line_items[{index}].line_number", minimum=1)
        if line_number in seen_numbers:
            raise _Refusal("invalid_line_number", f"line_items[{index}].line_number {line_number} is duplicated.", "line_items")
        seen_numbers.add(line_number)
        lines.append(
            ShipmentLineItem(
                line_number=line_number,
                part_number=_req_str(item.get("part_number"), f"line_items[{index}].part_number"),
                quantity_shipped=_req_int(item.get("quantity_shipped"), f"line_items[{index}].quantity_shipped", minimum=0),
                unit=_req_enum(item.get("unit"), {"each", "set"}, f"line_items[{index}].unit"),
            )
        )
    return lines


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class NorthStarCollision:
    """North Star Collision's estimator desk."""

    def __init__(self, config: dict):
        self.config = NorthStarCollisionState(**config)

    # -- clock -------------------------------------------------------------
    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now(self) -> str:
        return self._now_dt().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _chicago_today(self) -> date:
        return _local_date(self._now_dt())

    # -- generic helpers ---------------------------------------------------
    @staticmethod
    def _current(versions, version_field: str):
        if not versions:
            return None
        return max(versions, key=lambda row: getattr(row, version_field))

    @staticmethod
    def _check_first_version(version: int, predecessor: Optional[int], label: str, ident: str, field: str) -> None:
        if version != 1:
            raise _Refusal(
                "version_out_of_sequence",
                f"{label} {ident}: the first received version must be 1; got {version}.",
                field,
            )
        if predecessor is not None:
            raise _Refusal(
                "invalid_predecessor",
                f"{label} {ident} version 1 must have predecessor_version null; got {predecessor}.",
                "predecessor_version",
            )

    @staticmethod
    def _check_next_version(versions, version_field: str, version: int, predecessor: Optional[int], label: str, ident: str) -> None:
        highest = max(getattr(row, version_field) for row in versions)
        if version != highest + 1:
            raise _Refusal(
                "version_out_of_sequence",
                f"{label} {ident}: version {version} cannot follow current highest version {highest}; send version {highest + 1}.",
                version_field,
            )
        if predecessor != highest:
            raise _Refusal(
                "invalid_predecessor",
                f"{label} {ident} version {version} must have predecessor_version {highest}; got {predecessor}.",
                "predecessor_version",
            )

    @staticmethod
    def _check_received_duplicate(versions, version_field: str, version: int, record, label: str, ident: str) -> None:
        for row in versions:
            if getattr(row, version_field) == version:
                if row.model_dump() == record.model_dump():
                    raise _Refusal(
                        "duplicate_import",
                        f"{label} {ident} version {version} is already imported.",
                        version_field,
                    )
                raise _Refusal(
                    "conflicting_import",
                    f"{label} {ident} version {version} is already held with different values; a retained version cannot be overwritten.",
                    version_field,
                )

    @staticmethod
    def _check_fixed(previous, record, fields, timestamps, label: str, ident: str, version: int) -> None:
        for name in fields:
            old, new = getattr(previous, name), getattr(record, name)
            if old != new:
                raise _Refusal(
                    "immutable_field",
                    f"{label} {ident} version {version}: {name} is fixed across versions; expected {old!r}, got {new!r}.",
                    name,
                )
        for name in timestamps:
            old, new = getattr(previous, name), getattr(record, name)
            if _parse_ts(old, name) != _parse_ts(new, name):
                raise _Refusal(
                    "immutable_event_time",
                    f"{label} {ident} version {version}: {name} is the fixed event time of the record; expected {old!r}, got {new!r}. "
                    f"A wrong event time requires voiding the record ID and issuing a new one.",
                    name,
                )

    def _alloc(self, prefix: str, taken) -> str:
        used = {rid for rid in taken if isinstance(rid, str)}
        highest = 0
        for rid in used:
            if rid.startswith(prefix):
                suffix = rid[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while f"{prefix}{candidate:04d}" in used:
            candidate += 1
        return f"{prefix}{candidate:04d}"

    def _alloc_estimate_id(self) -> str:
        return self._alloc("EST-2026-", list(self.config.estimates) + list(self.config.estimate_drafts))

    def _alloc_order_id(self) -> str:
        return self._alloc("PO-2026-", list(self.config.part_orders))

    def _alloc_rental_request_id(self) -> str:
        return self._alloc("RR-2026-", list(self.config.rental_requests))

    def _alloc_completion_id(self) -> str:
        return self._alloc("CMP-2026-", list(self.config.repair_completions))

    # -- lookups -----------------------------------------------------------
    def _assignment_current(self, assignment_id: str) -> Optional[ClaimAssignment]:
        return self._current(self.config.assignments.get(assignment_id) or [], "assignment_version")

    def _assignment_for_claim(self, claim_id: str) -> Optional[ClaimAssignment]:
        candidates = []
        for rows in self.config.assignments.values():
            current = self._current(rows, "assignment_version")
            if current is not None and current.claim_id == claim_id and current.assigned_shop_id == self.config.shop.shop_id:
                candidates.append(current)
        if not candidates:
            return None
        candidates.sort(key=lambda row: (_parse_ts(row.assigned_at, "assigned_at"), row.assignment_id))
        return candidates[-1]

    def _estimate_current(self, estimate_id: str) -> Optional[EstimateVersion]:
        return self._current(self.config.estimates.get(estimate_id) or [], "estimate_version")

    def _estimate_version(self, estimate_id: str, version: int) -> Optional[EstimateVersion]:
        for row in self.config.estimates.get(estimate_id) or []:
            if row.estimate_version == version:
                return row
        return None

    def _current_estimate_for_claim(self, claim_id: str) -> Optional[EstimateVersion]:
        candidates = []
        for rows in self.config.estimates.values():
            current = self._current(rows, "estimate_version")
            if current is not None and current.claim_id == claim_id and current.status == "SUBMITTED":
                candidates.append(current)
        if not candidates:
            return None
        candidates.sort(key=lambda row: (_parse_ts(row.submitted_at, "submitted_at"), row.estimate_id))
        return candidates[-1]

    def _current_authorizations_for_claim(self, claim_id: str) -> List[RepairAuthorization]:
        found = []
        for rows in self.config.repair_authorizations.values():
            current = self._current(rows, "authorization_version")
            if current is not None and current.claim_id == claim_id:
                found.append(current)
        found.sort(key=lambda row: (_parse_ts(row.issued_at, "issued_at"), row.authorization_id))
        return found

    def _controlling_authorization(self, claim_id: str, estimate_id: str, estimate_version: int):
        """Return (authorization or None, ambiguous flag) for one exact estimate version."""
        matching = [
            row
            for row in self._current_authorizations_for_claim(claim_id)
            if row.estimate_id == estimate_id
            and row.estimate_version == estimate_version
            and row.status == "ISSUED"
            and row.decision in ("APPROVED", "PARTIAL")
        ]
        if not matching:
            return None, False
        latest = max(_parse_ts(row.issued_at, "issued_at") for row in matching)
        top = [row for row in matching if _parse_ts(row.issued_at, "issued_at") == latest]
        if len(top) > 1:
            return None, True
        return top[0], False

    def _order_has_shipment(self, order_id: str) -> bool:
        for rows in self.config.shipments.values():
            for row in rows:
                if row.order_id == order_id:
                    return True
        return False

    def _rental_request_current(self, rental_request_id: str) -> Optional[RentalRequest]:
        return self._current(self.config.rental_requests.get(rental_request_id) or [], "request_version")

    # =====================================================================
    # Inbound wires
    # =====================================================================
    @tool
    def import_claim_assignment(
        self,
        assignment_id: str,
        assignment_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        policy_id: str,
        insured_name: str,
        vehicle_vin: str,
        vehicle_make: str,
        vehicle_model: str,
        vehicle_year: int,
        loss_date: str,
        deductible_amount: float,
        currency: Literal["USD"],
        assigned_shop_id: str,
        assigned_at: str,
        status: Literal["SENT"],
    ) -> dict:
        """Receive and retain one version of Zumbro Mutual's claim assignment wire.

        Args:
            assignment_id: Insurer assignment identifier, e.g. ASN-2026-0042.
            assignment_version: Version counter for this assignment_id; first version is 1.
            predecessor_version: Immediately prior version of this ID, null for version 1.
            claim_id: Insurer claim identifier, e.g. CLM-2026-0142.
            policy_id: Policy identifier, e.g. POL-AUTO-7714.
            insured_name: Named insured.
            vehicle_vin: Vehicle VIN.
            vehicle_make: Vehicle make.
            vehicle_model: Vehicle model.
            vehicle_year: Model year.
            loss_date: America/Chicago loss date, YYYY-MM-DD.
            deductible_amount: Deductible in USD, two decimals.
            currency: Literal USD.
            assigned_shop_id: Assigned shop; must be SHOP-001 for this desk.
            assigned_at: ISO 8601 UTC assignment event time.
            status: SENT.

        Returns:
            dict: The stored assignment wire as received, or a refusal object with success false and an error body.
        """
        try:
            return self._import_claim_assignment(
                assignment_id,
                assignment_version,
                predecessor_version,
                claim_id,
                policy_id,
                insured_name,
                vehicle_vin,
                vehicle_make,
                vehicle_model,
                vehicle_year,
                loss_date,
                deductible_amount,
                currency,
                assigned_shop_id,
                assigned_at,
                status,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_claim_assignment(self, assignment_id, assignment_version, predecessor_version, claim_id, policy_id, insured_name, vehicle_vin, vehicle_make, vehicle_model, vehicle_year, loss_date, deductible_amount, currency, assigned_shop_id, assigned_at, status) -> dict:
        aid = _req_str(assignment_id, "assignment_id")
        version = _req_int(assignment_version, "assignment_version", minimum=1)
        predecessor = _opt_int(predecessor_version, "predecessor_version", minimum=1)
        claim = _req_str(claim_id, "claim_id")
        policy = _req_str(policy_id, "policy_id")
        insured = _req_str(insured_name, "insured_name")
        vin = _req_str(vehicle_vin, "vehicle_vin")
        make = _req_str(vehicle_make, "vehicle_make")
        model = _req_str(vehicle_model, "vehicle_model")
        year = _req_int(vehicle_year, "vehicle_year", minimum=1900)
        _parse_date(loss_date, "loss_date")
        deductible = _req_number(deductible_amount, "deductible_amount", minimum=Decimal("0"))
        _req_currency(currency)
        shop_id = _req_str(assigned_shop_id, "assigned_shop_id")
        assigned_at_value = _norm_ts(assigned_at, "assigned_at")
        _req_enum(status, {"SENT"}, "status")
        if shop_id != self.config.shop.shop_id:
            raise _Refusal(
                "not_our_shop",
                f"assigned_shop_id {shop_id!r} is not this desk's shop {self.config.shop.shop_id!r}; this desk only accepts assignments to {self.config.shop.shop_id}.",
                "assigned_shop_id",
            )
        record = ClaimAssignment(
            assignment_id=aid,
            assignment_version=version,
            predecessor_version=predecessor,
            claim_id=claim,
            policy_id=policy,
            insured_name=insured,
            vehicle_vin=vin,
            vehicle_make=make,
            vehicle_model=model,
            vehicle_year=year,
            loss_date=loss_date,
            deductible_amount=float(deductible),
            currency="USD",
            assigned_shop_id=shop_id,
            assigned_at=assigned_at_value,
            status="SENT",
        )
        versions = list(self.config.assignments.get(aid) or [])
        self._check_received_duplicate(versions, "assignment_version", version, record, "Assignment", aid)
        if versions:
            self._check_next_version(versions, "assignment_version", version, predecessor, "Assignment", aid)
            previous = self._current(versions, "assignment_version")
            self._check_fixed(
                previous,
                record,
                ("claim_id", "policy_id", "vehicle_vin", "vehicle_make", "vehicle_model", "vehicle_year", "assigned_shop_id"),
                ("assigned_at",),
                "Assignment",
                aid,
                version,
            )
        else:
            self._check_first_version(version, predecessor, "Assignment", aid, "assignment_version")
        updated = versions + [record]
        self.config.assignments[aid] = updated
        return record.model_dump()

    @tool
    def import_repair_authorization(
        self,
        authorization_id: str,
        authorization_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        estimate_id: str,
        estimate_version: int,
        decision: Literal["APPROVED", "PARTIAL", "DENIED", "REVOKED"],
        decision_reason: Optional[str],
        approved_amount: float,
        currency: Literal["USD"],
        issued_at: str,
        status: Literal["ISSUED", "REVOKED"],
    ) -> dict:
        """Receive and retain one version of Zumbro Mutual's decision on a specific estimate version.

        Args:
            authorization_id: Authorization chain identifier, e.g. AUTH-2026-0087.
            authorization_version: Version counter for this authorization_id.
            predecessor_version: Immediately prior version of this ID, null for version 1.
            claim_id: Claim identifier; must have a local assignment for SHOP-001.
            estimate_id: Estimate chain being decided; must exist locally.
            estimate_version: Exact exported estimate version being decided.
            decision: APPROVED, PARTIAL, DENIED or REVOKED.
            decision_reason: Null when APPROVED, otherwise the explanation.
            approved_amount: USD amount approved, two decimals.
            currency: Literal USD.
            issued_at: ISO 8601 UTC issuance time.
            status: ISSUED, or REVOKED when decision is REVOKED.

        Returns:
            dict: The stored authorization wire as received, or a refusal object with success false and an error body.
        """
        try:
            return self._import_repair_authorization(
                authorization_id,
                authorization_version,
                predecessor_version,
                claim_id,
                estimate_id,
                estimate_version,
                decision,
                decision_reason,
                approved_amount,
                currency,
                issued_at,
                status,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_repair_authorization(self, authorization_id, authorization_version, predecessor_version, claim_id, estimate_id, estimate_version, decision, decision_reason, approved_amount, currency, issued_at, status) -> dict:
        aid = _req_str(authorization_id, "authorization_id")
        version = _req_int(authorization_version, "authorization_version", minimum=1)
        predecessor = _opt_int(predecessor_version, "predecessor_version", minimum=1)
        claim = _req_str(claim_id, "claim_id")
        estimate = _req_str(estimate_id, "estimate_id")
        estimate_ver = _req_int(estimate_version, "estimate_version", minimum=1)
        decision_value = _req_enum(decision, {"APPROVED", "PARTIAL", "DENIED", "REVOKED"}, "decision")
        reason = _opt_str(decision_reason, "decision_reason")
        amount = _req_number(approved_amount, "approved_amount", minimum=Decimal("0"))
        _req_currency(currency)
        issued_at_value = _norm_ts(issued_at, "issued_at")
        status_value = _req_enum(status, {"ISSUED", "REVOKED"}, "status")
        if decision_value == "REVOKED" and status_value != "REVOKED":
            raise _Refusal("invalid_status", "decision REVOKED requires status REVOKED.", "status")
        if decision_value != "REVOKED" and status_value != "ISSUED":
            raise _Refusal(
                "invalid_status",
                f"decision {decision_value} requires status ISSUED; only a REVOKED decision carries status REVOKED.",
                "status",
            )
        if self._assignment_for_claim(claim) is None:
            raise _Refusal(
                "unknown_claim",
                f"Claim {claim!r} has no imported assignment for shop {self.config.shop.shop_id}.",
                "claim_id",
            )
        local_estimate = self._estimate_version(estimate, estimate_ver)
        if local_estimate is None:
            raise _Refusal(
                "unknown_estimate",
                f"Estimate {estimate} version {estimate_ver} has not been exported by this shop; the authorization cannot be filed.",
                "estimate_version",
            )
        if local_estimate.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Estimate {estimate} version {estimate_ver} belongs to claim {local_estimate.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        record = RepairAuthorization(
            authorization_id=aid,
            authorization_version=version,
            predecessor_version=predecessor,
            claim_id=claim,
            estimate_id=estimate,
            estimate_version=estimate_ver,
            decision=decision_value,
            decision_reason=reason,
            approved_amount=float(amount),
            currency="USD",
            issued_at=issued_at_value,
            status=status_value,
        )
        versions = list(self.config.repair_authorizations.get(aid) or [])
        self._check_received_duplicate(versions, "authorization_version", version, record, "Authorization", aid)
        if versions:
            current = self._current(versions, "authorization_version")
            if current.status == "REVOKED" or current.decision == "REVOKED":
                raise _Refusal(
                    "authorization_revoked",
                    f"Authorization {aid} is REVOKED at version {current.authorization_version} and cannot be revised; "
                    f"Zumbro Mutual must issue a new authorization_id.",
                    "authorization_id",
                )
            self._check_next_version(versions, "authorization_version", version, predecessor, "Authorization", aid)
            self._check_fixed(
                current,
                record,
                ("claim_id", "estimate_id", "estimate_version"),
                ("issued_at",),
                "Authorization",
                aid,
                version,
            )
        else:
            self._check_first_version(version, predecessor, "Authorization", aid, "authorization_version")
        self.config.repair_authorizations[aid] = versions + [record]
        return record.model_dump()

    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        shipment_version: int,
        predecessor_version: Optional[int],
        order_id: str,
        claim_id: str,
        carrier: str,
        tracking_number: str,
        shipped_at: str,
        estimated_delivery_date: str,
        line_items: list,
        status: Literal["SHIPPED"],
    ) -> dict:
        """Receive and retain one version of Summit Auto Parts' shipment confirmation for a held part order.

        Args:
            shipment_id: Shipment chain identifier, e.g. SHP-2026-0781.
            shipment_version: Version counter for this shipment_id.
            predecessor_version: Immediately prior version of this ID, null for version 1.
            order_id: Part order being shipped; its current version must be ORDERED.
            claim_id: Claim identifier; must match the referenced order.
            carrier: Carrier name, e.g. UPS.
            tracking_number: Carrier tracking number.
            shipped_at: ISO 8601 UTC shipment event time with Z or +00:00; it cannot predate the cited order's ordered_at.
            estimated_delivery_date: America/Chicago delivery date, YYYY-MM-DD; not before the shipment's Chicago date.
            line_items: Objects with line_number, part_number, quantity_shipped and unit (each or set).
            status: SHIPPED.

        Returns:
            dict: The stored shipment wire as received, or a refusal object with success false and an error body.
        """
        try:
            return self._import_shipment_confirmation(
                shipment_id,
                shipment_version,
                predecessor_version,
                order_id,
                claim_id,
                carrier,
                tracking_number,
                shipped_at,
                estimated_delivery_date,
                line_items,
                status,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_shipment_confirmation(self, shipment_id, shipment_version, predecessor_version, order_id, claim_id, carrier, tracking_number, shipped_at, estimated_delivery_date, line_items, status) -> dict:
        sid = _req_str(shipment_id, "shipment_id")
        version = _req_int(shipment_version, "shipment_version", minimum=1)
        predecessor = _opt_int(predecessor_version, "predecessor_version", minimum=1)
        oid = _req_str(order_id, "order_id")
        claim = _req_str(claim_id, "claim_id")
        carrier_value = _req_str(carrier, "carrier")
        tracking = _req_str(tracking_number, "tracking_number")
        shipped_at_value = _norm_ts(shipped_at, "shipped_at")
        shipped_dt = _parse_ts(shipped_at_value, "shipped_at")
        delivery_date = _parse_date(estimated_delivery_date, "estimated_delivery_date")
        shipment_local_date = _local_date(shipped_dt)
        if delivery_date < shipment_local_date:
            raise _Refusal(
                "invalid_delivery_date",
                f"estimated_delivery_date {estimated_delivery_date} is before the shipment's America/Chicago date "
                f"{shipment_local_date.isoformat()}; a delivery estimate cannot precede the shipment.",
                "estimated_delivery_date",
            )
        lines = _parse_shipment_lines(line_items)
        _req_enum(status, {"SHIPPED"}, "status")
        versions = list(self.config.shipments.get(sid) or [])
        order_versions = self.config.part_orders.get(oid) or []
        if not order_versions:
            raise _Refusal("unknown_order", f"Part order {oid} is not held by this shop; the shipment cannot be filed.", "order_id")
        order = self._current(order_versions, "order_version")
        if order.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Part order {oid} belongs to claim {order.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        ordered_dt = _parse_ts(order.ordered_at, "ordered_at")
        if shipped_dt < ordered_dt:
            raise _Refusal(
                "causal_order_violation",
                f"shipped_at {shipped_at_value} is before part order {oid} was placed at {order.ordered_at}; "
                f"a shipment cannot predate the order it fulfils.",
                "shipped_at",
            )
        if not versions and order.status != "ORDERED":
            raise _Refusal(
                "order_not_open",
                f"Part order {oid} is CANCELLED at version {order.order_version}; a shipment cannot be recorded against it.",
                "order_id",
            )
        record = ShipmentConfirmation(
            shipment_id=sid,
            shipment_version=version,
            predecessor_version=predecessor,
            order_id=oid,
            claim_id=claim,
            carrier=carrier_value,
            tracking_number=tracking,
            shipped_at=shipped_at_value,
            estimated_delivery_date=estimated_delivery_date,
            line_items=lines,
            status="SHIPPED",
        )
        self._check_received_duplicate(versions, "shipment_version", version, record, "Shipment", sid)
        if versions:
            self._check_next_version(versions, "shipment_version", version, predecessor, "Shipment", sid)
            previous = self._current(versions, "shipment_version")
            self._check_fixed(previous, record, ("order_id", "claim_id"), ("shipped_at",), "Shipment", sid, version)
        else:
            self._check_first_version(version, predecessor, "Shipment", sid, "shipment_version")
        self.config.shipments[sid] = versions + [record]
        return record.model_dump()

    @tool
    def import_rental_confirmation(
        self,
        rental_confirmation_id: str,
        confirmation_version: int,
        predecessor_version: Optional[int],
        rental_request_id: str,
        claim_id: str,
        reservation_id: str,
        vehicle_class: str,
        pickup_location: str,
        pickup_date: str,
        return_date: str,
        daily_rate: float,
        currency: Literal["USD"],
        confirmed_at: str,
        status: Literal["CONFIRMED", "CANCELLED"],
    ) -> dict:
        """Receive and retain one version of Bridgeway Rental's reservation confirmation or cancellation.

        Args:
            rental_confirmation_id: Confirmation chain identifier, e.g. RC-2026-0456.
            confirmation_version: Version counter for this rental_confirmation_id.
            predecessor_version: Immediately prior version of this ID, null for version 1.
            rental_request_id: Rental request being confirmed; must be held locally.
            claim_id: Claim identifier; must match the referenced request.
            reservation_id: Bridgeway reservation identifier, e.g. BR-778812.
            vehicle_class: Peer vehicle class, stored as received.
            pickup_location: Free-text pickup location from Bridgeway.
            pickup_date: America/Chicago pickup date, YYYY-MM-DD.
            return_date: America/Chicago return date, YYYY-MM-DD.
            daily_rate: USD per day; MIDSIZE reference is 52.00.
            currency: Literal USD.
            confirmed_at: ISO 8601 UTC confirmation event time.
            status: CONFIRMED or CANCELLED; a confirmation is a reservation, not vehicle custody.

        Returns:
            dict: The stored confirmation wire as received, or a refusal object with success false and an error body.
        """
        try:
            return self._import_rental_confirmation(
                rental_confirmation_id,
                confirmation_version,
                predecessor_version,
                rental_request_id,
                claim_id,
                reservation_id,
                vehicle_class,
                pickup_location,
                pickup_date,
                return_date,
                daily_rate,
                currency,
                confirmed_at,
                status,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_rental_confirmation(self, rental_confirmation_id, confirmation_version, predecessor_version, rental_request_id, claim_id, reservation_id, vehicle_class, pickup_location, pickup_date, return_date, daily_rate, currency, confirmed_at, status) -> dict:
        rcid = _req_str(rental_confirmation_id, "rental_confirmation_id")
        version = _req_int(confirmation_version, "confirmation_version", minimum=1)
        predecessor = _opt_int(predecessor_version, "predecessor_version", minimum=1)
        rrid = _req_str(rental_request_id, "rental_request_id")
        claim = _req_str(claim_id, "claim_id")
        reservation = _req_str(reservation_id, "reservation_id")
        vclass = _req_str(vehicle_class, "vehicle_class")
        location = _req_str(pickup_location, "pickup_location")
        _parse_date(pickup_date, "pickup_date")
        _parse_date(return_date, "return_date")
        rate = _req_number(daily_rate, "daily_rate", minimum=Decimal("0"))
        _req_currency(currency)
        confirmed_at_value = _norm_ts(confirmed_at, "confirmed_at")
        status_value = _req_enum(status, {"CONFIRMED", "CANCELLED"}, "status")
        request = self._rental_request_current(rrid)
        if request is None:
            raise _Refusal("unknown_rental_request", f"Rental request {rrid} is not held by this shop; the confirmation cannot be filed.", "rental_request_id")
        if request.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Rental request {rrid} belongs to claim {request.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        versions = list(self.config.rental_confirmations.get(rcid) or [])
        if not versions and status_value == "CONFIRMED" and request.status != "REQUESTED":
            raise _Refusal(
                "request_not_open",
                f"Rental request {rrid} is {request.status} at version {request.request_version}; a new confirmation requires a REQUESTED request.",
                "rental_request_id",
            )
        record = RentalConfirmation(
            rental_confirmation_id=rcid,
            confirmation_version=version,
            predecessor_version=predecessor,
            rental_request_id=rrid,
            claim_id=claim,
            reservation_id=reservation,
            vehicle_class=vclass,
            pickup_location=location,
            pickup_date=pickup_date,
            return_date=return_date,
            daily_rate=float(rate),
            currency="USD",
            confirmed_at=confirmed_at_value,
            status=status_value,
        )
        self._check_received_duplicate(versions, "confirmation_version", version, record, "Rental confirmation", rcid)
        if versions:
            self._check_next_version(versions, "confirmation_version", version, predecessor, "Rental confirmation", rcid)
            previous = self._current(versions, "confirmation_version")
            self._check_fixed(
                previous,
                record,
                ("rental_request_id", "reservation_id"),
                ("confirmed_at",),
                "Rental confirmation",
                rcid,
                version,
            )
        else:
            self._check_first_version(version, predecessor, "Rental confirmation", rcid, "confirmation_version")
        self.config.rental_confirmations[rcid] = versions + [record]
        return record.model_dump()

    @tool
    def import_payment_advice(
        self,
        payment_id: str,
        payment_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        completion_id: str,
        amount: float,
        currency: Literal["USD"],
        paid_at: str,
        status: Literal["PAID"],
    ) -> dict:
        """Receive and retain one version of Zumbro Mutual's payment advice for a held repair completion.

        The amount is stored verbatim and is never netted against the assignment deductible
        or the completion final_amount.

        Args:
            payment_id: Payment advice chain identifier, e.g. PAY-2026-0311.
            payment_version: Version counter for this payment_id.
            predecessor_version: Immediately prior version of this ID, null for version 1.
            claim_id: Claim identifier; must match the referenced completion.
            completion_id: Repair completion being paid; must be held locally.
            amount: USD payment amount, stored verbatim.
            currency: Literal USD.
            paid_at: ISO 8601 UTC payment event time.
            status: PAID.

        Returns:
            dict: The stored payment advice wire as received, or a refusal object with success false and an error body.
        """
        try:
            return self._import_payment_advice(
                payment_id,
                payment_version,
                predecessor_version,
                claim_id,
                completion_id,
                amount,
                currency,
                paid_at,
                status,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_payment_advice(self, payment_id, payment_version, predecessor_version, claim_id, completion_id, amount, currency, paid_at, status) -> dict:
        pid = _req_str(payment_id, "payment_id")
        version = _req_int(payment_version, "payment_version", minimum=1)
        predecessor = _opt_int(predecessor_version, "predecessor_version", minimum=1)
        claim = _req_str(claim_id, "claim_id")
        cmp_id = _req_str(completion_id, "completion_id")
        paid = _req_number(amount, "amount", minimum=Decimal("0"))
        _req_currency(currency)
        paid_at_value = _norm_ts(paid_at, "paid_at")
        _req_enum(status, {"PAID"}, "status")
        completion_versions = self.config.repair_completions.get(cmp_id) or []
        if not completion_versions:
            raise _Refusal("unknown_completion", f"Repair completion {cmp_id} is not held by this shop; the payment advice cannot be filed.", "completion_id")
        completion = self._current(completion_versions, "completion_version")
        if completion.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Repair completion {cmp_id} belongs to claim {completion.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        record = PaymentAdvice(
            payment_id=pid,
            payment_version=version,
            predecessor_version=predecessor,
            claim_id=claim,
            completion_id=cmp_id,
            amount=float(paid),
            currency="USD",
            paid_at=paid_at_value,
            status="PAID",
        )
        versions = list(self.config.payment_advices.get(pid) or [])
        self._check_received_duplicate(versions, "payment_version", version, record, "Payment advice", pid)
        if versions:
            self._check_next_version(versions, "payment_version", version, predecessor, "Payment advice", pid)
            previous = self._current(versions, "payment_version")
            self._check_fixed(previous, record, ("claim_id", "completion_id"), ("paid_at",), "Payment advice", pid, version)
        else:
            self._check_first_version(version, predecessor, "Payment advice", pid, "payment_version")
        self.config.payment_advices[pid] = versions + [record]
        return record.model_dump()

    # =====================================================================
    # Local estimate draft
    # =====================================================================
    @tool
    def save_estimate_draft(
        self,
        assignment_id: str,
        estimate_type: Literal["INITIAL", "SUPPLEMENT"],
        supplement_reason: Optional[str],
        line_items: list,
        estimate_id: Optional[str] = None,
    ) -> dict:
        """Create or replace the unsent draft for an estimate chain without any peer effect.

        Claim, shop and VIN are derived from the current imported assignment. Totals are
        recomputed from the full line-item scope; the draft is not a delta.

        Args:
            assignment_id: Current imported assignment for SHOP-001 supplying claim, shop and vehicle.
            estimate_type: INITIAL for a first estimate or correction, SUPPLEMENT for added damage.
            supplement_reason: Null for INITIAL; non-empty added-damage reason for SUPPLEMENT.
            line_items: Full scope; objects with line_number, description, part_number, labor_hours, labor_rate, part_price.
            estimate_id: Existing draft or chain to update; omit to allocate a new EST-2026-NNNN.

        Returns:
            dict: The stored draft with target_version, predecessor_version, derived header fields and computed totals.
        """
        try:
            return self._save_estimate_draft(assignment_id, estimate_type, supplement_reason, line_items, estimate_id)
        except _Refusal as exc:
            return exc.payload()

    def _save_estimate_draft(self, assignment_id, estimate_type, supplement_reason, line_items, estimate_id) -> dict:
        asg_id = _req_str(assignment_id, "assignment_id")
        etype = _req_enum(estimate_type, {"INITIAL", "SUPPLEMENT"}, "estimate_type")
        reason = _opt_str(supplement_reason, "supplement_reason")
        if etype == "SUPPLEMENT" and (reason is None or not reason.strip()):
            raise _Refusal("invalid_supplement_reason", "supplement_reason is required and must be non-empty when estimate_type is SUPPLEMENT.", "supplement_reason")
        if etype == "INITIAL" and reason is not None:
            raise _Refusal("invalid_supplement_reason", "supplement_reason must be null when estimate_type is INITIAL.", "supplement_reason")
        assignment = self._assignment_current(asg_id)
        if assignment is None:
            raise _Refusal("unknown_assignment", f"Claim assignment {asg_id} is not held by this shop.", "assignment_id")
        if assignment.assigned_shop_id != self.config.shop.shop_id:
            raise _Refusal(
                "not_our_shop",
                f"Claim assignment {asg_id} is assigned to shop {assignment.assigned_shop_id!r}, not {self.config.shop.shop_id!r}.",
                "assignment_id",
            )
        eid = self._alloc_estimate_id() if estimate_id is None else _req_str(estimate_id, "estimate_id")
        versions = list(self.config.estimates.get(eid) or [])
        if versions:
            current = self._current(versions, "estimate_version")
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "estimate_withdrawn",
                    f"Estimate {eid} is WITHDRAWN at version {current.estimate_version}; issue a new estimate_id.",
                    "estimate_id",
                )
            if current.claim_id != assignment.claim_id:
                raise _Refusal(
                    "claim_mismatch",
                    f"Estimate {eid} belongs to claim {current.claim_id!r}, not {assignment.claim_id!r}.",
                    "assignment_id",
                )
            if current.assignment_id != asg_id:
                raise _Refusal(
                    "assignment_mismatch",
                    f"Estimate {eid} cites assignment {current.assignment_id!r}; continue the chain with that assignment_id.",
                    "assignment_id",
                )
            if current.estimate_type == "SUPPLEMENT" and etype == "INITIAL":
                raise _Refusal(
                    "estimate_type_regression",
                    f"Estimate {eid} is already a SUPPLEMENT chain and cannot return to INITIAL; price added damage as SUPPLEMENT.",
                    "estimate_type",
                )
            target_version = current.estimate_version + 1
            predecessor = current.estimate_version
        else:
            active = self._current_estimate_for_claim(assignment.claim_id)
            if active is not None:
                raise _Refusal(
                    "duplicate_active_estimate",
                    f"Claim {assignment.claim_id} already has current SUBMITTED estimate {active.estimate_id} version "
                    f"{active.estimate_version}; continue that chain instead of starting a new estimate_id.",
                    "assignment_id",
                )
            if etype != "INITIAL":
                raise _Refusal("invalid_estimate_type", "Version 1 of a new estimate_id must be INITIAL.", "estimate_type")
            target_version = 1
            predecessor = None
        lines = _parse_estimate_lines(line_items)
        subtotal, tax, total = _compute_totals([line.model_dump() for line in lines], self.config.shop.tax_rate)
        draft = EstimateDraft(
            estimate_id=eid,
            target_version=target_version,
            predecessor_version=predecessor,
            claim_id=assignment.claim_id,
            assignment_id=asg_id,
            shop_id=self.config.shop.shop_id,
            vehicle_vin=assignment.vehicle_vin,
            estimate_type=etype,
            supplement_reason=reason,
            line_items=lines,
            subtotal=subtotal,
            tax_amount=tax,
            total_amount=total,
            currency="USD",
        )
        self.config.estimate_drafts[eid] = draft
        return draft.model_dump()

    @tool
    def discard_estimate_draft(self, estimate_id: str) -> dict:
        """Delete an unsent estimate draft without exporting it; exported versions are untouched.

        Args:
            estimate_id: Draft estimate ID to delete, e.g. EST-2026-0031.

        Returns:
            dict: estimate_id and discarded true, or a refusal object when no unsent draft exists for that ID.
        """
        try:
            eid = _req_str(estimate_id, "estimate_id")
            if eid not in self.config.estimate_drafts:
                raise _Refusal("no_estimate_draft", f"No unsent estimate draft exists for {eid}.", "estimate_id")
            del self.config.estimate_drafts[eid]
            return {"estimate_id": eid, "discarded": True}
        except _Refusal as exc:
            return exc.payload()

    # =====================================================================
    # Outbound wires
    # =====================================================================
    @tool
    def export_estimate(self, estimate_id: str, withdraw: bool = False) -> dict:
        """Export the next immutable estimate version from the chain's unsent draft, or withdraw the chain.

        Requires a current assignment for SHOP-001 matching the draft's claim and VIN, and a
        draft prepared for the chain's next version. Totals are recomputed from the full scope.

        Args:
            estimate_id: Estimate chain to export, e.g. EST-2026-0031.
            withdraw: When true, adds a WITHDRAWN version from the current SUBMITTED version and discards any draft.

        Returns:
            dict: The exported estimate wire with estimate_version, predecessor_version, totals and status,
            or a refusal object with success false and an error body.
        """
        try:
            return self._export_estimate(estimate_id, withdraw)
        except _Refusal as exc:
            return exc.payload()

    def _export_estimate(self, estimate_id, withdraw) -> dict:
        eid = _req_str(estimate_id, "estimate_id")
        if not isinstance(withdraw, bool):
            raise _Refusal("invalid_argument", "withdraw must be a boolean.", "withdraw")
        versions = list(self.config.estimates.get(eid) or [])
        if withdraw:
            if not versions:
                raise _Refusal("unknown_estimate", f"Estimate {eid} has no exported version to withdraw.", "estimate_id")
            current = self._current(versions, "estimate_version")
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "invalid_state",
                    f"Estimate {eid} is already WITHDRAWN at version {current.estimate_version}; use a new estimate_id.",
                    "estimate_id",
                )
            record = current.model_copy(
                update={
                    "estimate_version": current.estimate_version + 1,
                    "predecessor_version": current.estimate_version,
                    "status": "WITHDRAWN",
                }
            )
            updated = versions + [record]
            self.config.estimates[eid] = updated
            if eid in self.config.estimate_drafts:
                del self.config.estimate_drafts[eid]
            return record.model_dump()
        draft = self.config.estimate_drafts.get(eid)
        if draft is None:
            raise _Refusal(
                "no_estimate_draft",
                f"No unsent estimate draft exists for {eid}; save the draft with save_estimate_draft before exporting.",
                "estimate_id",
            )
        if versions:
            current = self._current(versions, "estimate_version")
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "estimate_withdrawn",
                    f"Estimate {eid} is WITHDRAWN at version {current.estimate_version}; a new estimate_id is required.",
                    "estimate_id",
                )
            if draft.target_version != current.estimate_version + 1 or draft.predecessor_version != current.estimate_version:
                raise _Refusal(
                    "stale_draft",
                    f"Draft for {eid} targets version {draft.target_version} after version {draft.predecessor_version}, "
                    f"but the current version is {current.estimate_version}; re-save the draft before exporting.",
                    "estimate_id",
                )
            for name in ("claim_id", "assignment_id", "shop_id", "vehicle_vin"):
                if getattr(draft, name) != getattr(current, name):
                    raise _Refusal(
                        "identity_mismatch",
                        f"Draft for {eid} has {name} {getattr(draft, name)!r} but version {current.estimate_version} has "
                        f"{getattr(current, name)!r}; a chain cannot change that field across versions.",
                        name,
                    )
            if current.estimate_type == "SUPPLEMENT" and draft.estimate_type == "INITIAL":
                raise _Refusal(
                    "estimate_type_regression",
                    f"Estimate {eid} is already a SUPPLEMENT chain and cannot return to INITIAL.",
                    "estimate_type",
                )
            next_version = current.estimate_version + 1
            predecessor = current.estimate_version
            submitted_at = current.submitted_at
        else:
            if draft.target_version != 1 or draft.predecessor_version is not None:
                raise _Refusal(
                    "stale_draft",
                    f"Draft for {eid} targets version {draft.target_version}; the first exported version must be version 1.",
                    "estimate_id",
                )
            active = self._current_estimate_for_claim(draft.claim_id)
            if active is not None:
                raise _Refusal(
                    "duplicate_active_estimate",
                    f"Claim {draft.claim_id} already has current SUBMITTED estimate {active.estimate_id} version "
                    f"{active.estimate_version}; only one active estimate chain per claim is allowed.",
                    "estimate_id",
                )
            next_version = 1
            predecessor = None
            submitted_at = self._now()
        if draft.estimate_type == "SUPPLEMENT":
            if draft.supplement_reason is None or not draft.supplement_reason.strip():
                raise _Refusal(
                    "invalid_supplement_reason",
                    "supplement_reason is required and must be non-empty when estimate_type is SUPPLEMENT.",
                    "supplement_reason",
                )
        elif draft.supplement_reason is not None:
            raise _Refusal(
                "invalid_supplement_reason",
                "supplement_reason must be null when estimate_type is INITIAL.",
                "supplement_reason",
            )
        if next_version == 1 and draft.estimate_type != "INITIAL":
            raise _Refusal("invalid_estimate_type", "Version 1 of an estimate_id must be INITIAL.", "estimate_type")
        assignment = self._assignment_current(draft.assignment_id)
        if assignment is None:
            raise _Refusal(
                "unknown_assignment",
                f"Claim assignment {draft.assignment_id} is no longer held by this shop.",
                "assignment_id",
            )
        if assignment.assigned_shop_id != self.config.shop.shop_id:
            raise _Refusal(
                "not_our_shop",
                f"Claim assignment {draft.assignment_id} is assigned to shop {assignment.assigned_shop_id!r}, not "
                f"{self.config.shop.shop_id!r}.",
                "assignment_id",
            )
        if assignment.claim_id != draft.claim_id or assignment.vehicle_vin != draft.vehicle_vin:
            raise _Refusal(
                "identity_mismatch",
                f"Draft {eid} has claim {draft.claim_id!r} and VIN {draft.vehicle_vin!r}, but assignment "
                f"{draft.assignment_id} has claim {assignment.claim_id!r} and VIN {assignment.vehicle_vin!r}.",
                "assignment_id",
            )
        lines = list(draft.line_items)
        subtotal, tax, total = _compute_totals([line.model_dump() for line in lines], self.config.shop.tax_rate)
        record = EstimateVersion(
            estimate_id=eid,
            estimate_version=next_version,
            predecessor_version=predecessor,
            claim_id=draft.claim_id,
            assignment_id=draft.assignment_id,
            shop_id=draft.shop_id,
            vehicle_vin=draft.vehicle_vin,
            estimate_type=draft.estimate_type,
            supplement_reason=draft.supplement_reason,
            line_items=lines,
            subtotal=subtotal,
            tax_amount=tax,
            total_amount=total,
            currency="USD",
            submitted_at=submitted_at,
            status="SUBMITTED",
        )
        self.config.estimates[eid] = versions + [record]
        del self.config.estimate_drafts[eid]
        return record.model_dump()

    @tool
    def export_part_order(
        self,
        claim_id: str,
        status: Literal["ORDERED", "CANCELLED"],
        order_id: Optional[str] = None,
        line_items: Optional[list] = None,
    ) -> dict:
        """Create, revise or cancel a versioned part order to Summit Auto Parts.

        A new order needs the claim's current SUBMITTED estimate and only parts priced exactly
        once on it; descriptions and unit prices are copied from that estimate. A shipped order
        can no longer be revised or cancelled.

        Args:
            claim_id: Claim whose current estimate is being ordered; must match an existing order.
            status: ORDERED to create or revise, CANCELLED to cancel.
            order_id: Existing order chain to revise or cancel; omit to allocate a new PO-2026-NNNN.
            line_items: Required when ORDERED; objects with line_number, part_number, quantity and unit (each or set). Omit when CANCELLED.

        Returns:
            dict: The exported order wire with order_version, predecessor_version, copied lines and status,
            or a refusal object with success false and an error body.
        """
        try:
            return self._export_part_order(claim_id, order_id, status, line_items)
        except _Refusal as exc:
            return exc.payload()

    def _build_order_lines(self, estimate: EstimateVersion, raw) -> List[OrderLineItem]:
        entries = _parse_order_lines(raw)
        priced: Dict[str, List[EstimateLineItem]] = {}
        for line in estimate.line_items:
            if line.part_number:
                priced.setdefault(line.part_number, []).append(line)
        lines: List[OrderLineItem] = []
        seen = set()
        for entry in entries:
            part_number = entry["part_number"]
            if part_number in seen:
                raise _Refusal(
                    "duplicate_part_number",
                    f"part_number {part_number!r} appears more than once in line_items; consolidate it into one order line.",
                    "line_items",
                )
            seen.add(part_number)
            matches = priced.get(part_number) or []
            if len(matches) != 1:
                raise _Refusal(
                    "part_not_on_estimate",
                    f"part_number {part_number!r} does not appear exactly once on estimate {estimate.estimate_id} "
                    f"version {estimate.estimate_version}; order only parts the cited estimate prices.",
                    "line_items",
                )
            source = matches[0]
            lines.append(
                OrderLineItem(
                    line_number=entry["line_number"],
                    part_number=part_number,
                    description=source.description,
                    quantity=entry["quantity"],
                    unit=entry["unit"],
                    unit_price=source.part_price,
                )
            )
        return lines

    def _export_part_order(self, claim_id, order_id, status, line_items) -> dict:
        claim = _req_str(claim_id, "claim_id")
        status_value = _req_enum(status, {"ORDERED", "CANCELLED"}, "status")
        if order_id is None:
            if status_value != "ORDERED":
                raise _Refusal("invalid_argument", "order_id is required to cancel a part order; omit it only to place a new order.", "order_id")
            estimate = self._current_estimate_for_claim(claim)
            if estimate is None:
                raise _Refusal(
                    "no_current_estimate",
                    f"Claim {claim} has no current SUBMITTED estimate to order parts against; export an estimate first.",
                    "claim_id",
                )
            lines = self._build_order_lines(estimate, line_items)
            oid = self._alloc_order_id()
            record = PartOrder(
                order_id=oid,
                order_version=1,
                predecessor_version=None,
                claim_id=claim,
                estimate_id=estimate.estimate_id,
                estimate_version=estimate.estimate_version,
                shop_id=self.config.shop.shop_id,
                ship_to=self.config.shop.ship_to,
                line_items=lines,
                currency="USD",
                ordered_at=self._now(),
                status="ORDERED",
            )
            self.config.part_orders[oid] = [record]
            return record.model_dump()
        oid = _req_str(order_id, "order_id")
        versions = list(self.config.part_orders.get(oid) or [])
        if not versions:
            raise _Refusal("unknown_order", f"Part order {oid} is not held by this shop.", "order_id")
        current = self._current(versions, "order_version")
        if current.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Part order {oid} belongs to claim {current.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        if self._order_has_shipment(oid):
            raise _Refusal(
                "order_already_shipped",
                f"Part order {oid} already has a shipment confirmation; a shipped order cannot be revised or cancelled "
                f"(return or credit is outside this environment).",
                "order_id",
            )
        if status_value == "ORDERED":
            if current.status == "CANCELLED":
                raise _Refusal(
                    "order_cancelled",
                    f"Part order {oid} is CANCELLED at version {current.order_version} and cannot be reopened; place a new order.",
                    "order_id",
                )
            estimate = self._estimate_version(current.estimate_id, current.estimate_version)
            if estimate is None:
                raise _Refusal(
                    "unknown_estimate",
                    f"Part order {oid} cites estimate {current.estimate_id} version {current.estimate_version}, which is not held.",
                    "order_id",
                )
            lines = self._build_order_lines(estimate, line_items)
            record = current.model_copy(
                update={
                    "order_version": current.order_version + 1,
                    "predecessor_version": current.order_version,
                    "line_items": lines,
                    "status": "ORDERED",
                }
            )
        else:
            if line_items is not None:
                raise _Refusal(
                    "invalid_argument",
                    "line_items must be omitted when status is CANCELLED; the current order lines are carried forward unchanged.",
                    "line_items",
                )
            if current.status == "CANCELLED":
                raise _Refusal(
                    "already_cancelled",
                    f"Part order {oid} is already CANCELLED at version {current.order_version}.",
                    "status",
                )
            record = current.model_copy(
                update={
                    "order_version": current.order_version + 1,
                    "predecessor_version": current.order_version,
                    "status": "CANCELLED",
                }
            )
        self.config.part_orders[oid] = versions + [record]
        return record.model_dump()

    @tool
    def export_rental_request(
        self,
        claim_id: str,
        status: Literal["REQUESTED", "CANCELLED"],
        rental_request_id: Optional[str] = None,
        driver_name: Optional[str] = None,
        requested_vehicle_class: Optional[Literal["MIDSIZE"]] = None,
        requested_pickup_date: Optional[str] = None,
        requested_return_date: Optional[str] = None,
    ) -> dict:
        """Create or cancel a versioned rental request to Bridgeway Rental for the claim vehicle.

        A new request needs a current assignment for SHOP-001, class MIDSIZE, a pickup date not
        before today in America/Chicago and a pickup date not after the return date. Cancellation
        is a new version and is legal only while the request is REQUESTED and strictly before pickup.

        Args:
            claim_id: Claim with a current local assignment for SHOP-001; must match the existing request when cancelling.
            status: REQUESTED to create, CANCELLED to cancel.
            rental_request_id: Existing request chain to cancel; omit to allocate a new RR-2026-NNNN.
            driver_name: Driver for a new request; defaults to the assignment insured_name.
            requested_vehicle_class: MIDSIZE for a new request.
            requested_pickup_date: America/Chicago pickup date, YYYY-MM-DD, for a new request.
            requested_return_date: America/Chicago return date, YYYY-MM-DD, for a new request.

        Returns:
            dict: The exported rental request wire with request_version, predecessor_version, VIN and status,
            or a refusal object with success false and an error body.
        """
        try:
            return self._export_rental_request(
                claim_id,
                rental_request_id,
                status,
                driver_name,
                requested_vehicle_class,
                requested_pickup_date,
                requested_return_date,
            )
        except _Refusal as exc:
            return exc.payload()

    def _export_rental_request(self, claim_id, rental_request_id, status, driver_name, requested_vehicle_class, requested_pickup_date, requested_return_date) -> dict:
        claim = _req_str(claim_id, "claim_id")
        status_value = _req_enum(status, {"REQUESTED", "CANCELLED"}, "status")
        if rental_request_id is None:
            if status_value != "REQUESTED":
                raise _Refusal("invalid_argument", "rental_request_id is required to cancel a rental request; omit it only to request a new rental.", "rental_request_id")
            assignment = self._assignment_for_claim(claim)
            if assignment is None:
                raise _Refusal(
                    "no_assignment",
                    f"Claim {claim} has no current imported assignment for shop {self.config.shop.shop_id}; a rental cannot be requested.",
                    "claim_id",
                )
            if self._current_estimate_for_claim(claim) is None:
                withdrawn = sorted(
                    eid
                    for eid, rows in self.config.estimates.items()
                    if (self._current(rows, "estimate_version") is not None
                        and self._current(rows, "estimate_version").claim_id == claim
                        and self._current(rows, "estimate_version").status == "WITHDRAWN")
                )
                if withdrawn:
                    raise _Refusal(
                        "estimate_withdrawn",
                        f"Claim {claim} has WITHDRAWN estimate {withdrawn[0]} and no current SUBMITTED estimate; "
                        f"submit a new estimate_id before requesting a rental.",
                        "claim_id",
                    )
            vclass = _req_enum(requested_vehicle_class, {"MIDSIZE"}, "requested_vehicle_class")
            if requested_pickup_date is None:
                raise _Refusal("invalid_argument", "requested_pickup_date is required to create a rental request.", "requested_pickup_date")
            if requested_return_date is None:
                raise _Refusal("invalid_argument", "requested_return_date is required to create a rental request.", "requested_return_date")
            pickup = _parse_date(requested_pickup_date, "requested_pickup_date")
            back = _parse_date(requested_return_date, "requested_return_date")
            if pickup < self._chicago_today():
                raise _Refusal(
                    "pickup_in_past",
                    f"requested_pickup_date {requested_pickup_date} is before today in America/Chicago ({self._chicago_today().isoformat()}).",
                    "requested_pickup_date",
                )
            if back < pickup:
                raise _Refusal(
                    "invalid_date_range",
                    f"requested_return_date {requested_return_date} is before requested_pickup_date {requested_pickup_date}.",
                    "requested_return_date",
                )
            driver = assignment.insured_name if driver_name is None else _req_str(driver_name, "driver_name")
            rid = self._alloc_rental_request_id()
            record = RentalRequest(
                rental_request_id=rid,
                request_version=1,
                predecessor_version=None,
                claim_id=claim,
                vehicle_vin=assignment.vehicle_vin,
                driver_name=driver,
                requested_vehicle_class=vclass,
                requested_pickup_date=requested_pickup_date,
                requested_return_date=requested_return_date,
                requested_at=self._now(),
                status="REQUESTED",
            )
            self.config.rental_requests[rid] = [record]
            return record.model_dump()
        rid = _req_str(rental_request_id, "rental_request_id")
        versions = list(self.config.rental_requests.get(rid) or [])
        if not versions:
            raise _Refusal("unknown_rental_request", f"Rental request {rid} is not held by this shop.", "rental_request_id")
        current = self._current(versions, "request_version")
        if current.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Rental request {rid} belongs to claim {current.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        if status_value != "CANCELLED":
            raise _Refusal(
                "invalid_state",
                f"Rental request {rid} already exists at version {current.request_version}; a request chain can only be cancelled. "
                f"Create a new rental_request_id for a different window or driver.",
                "status",
            )
        for name, value in (
            ("driver_name", driver_name),
            ("requested_vehicle_class", requested_vehicle_class),
            ("requested_pickup_date", requested_pickup_date),
            ("requested_return_date", requested_return_date),
        ):
            if value is not None:
                raise _Refusal(
                    "invalid_argument",
                    f"{name} must be omitted when cancelling rental request {rid}; the current request values are carried forward.",
                    name,
                )
        if current.status == "CANCELLED":
            raise _Refusal("already_cancelled", f"Rental request {rid} is already CANCELLED at version {current.request_version}.", "status")
        pickup = _parse_date(current.requested_pickup_date, "requested_pickup_date")
        if self._chicago_today() >= pickup:
            raise _Refusal(
                "pickup_started",
                f"Rental request {rid} has reached its pickup date {current.requested_pickup_date}; the reservation has begun and "
                f"can only be ended by a CANCELLED rental confirmation from Bridgeway.",
                "rental_request_id",
            )
        record = current.model_copy(
            update={
                "request_version": current.request_version + 1,
                "predecessor_version": current.request_version,
                "status": "CANCELLED",
            }
        )
        self.config.rental_requests[rid] = versions + [record]
        return record.model_dump()

    @tool
    def export_repair_completion(
        self,
        claim_id: str,
        final_amount: float,
        completion_id: Optional[str] = None,
        completed_at: Optional[str] = None,
        vehicle_released_at: Optional[str] = None,
    ) -> dict:
        """Issue or correct the shop's repair-completion and vehicle-release wire for a claim.

        The claim must have a current SUBMITTED estimate and a controlling current ISSUED
        authorization for that exact estimate version with decision APPROVED or PARTIAL, and
        final_amount must not exceed its approved_amount. A correction changes final_amount only.

        Args:
            claim_id: Claim being completed; must match an existing completion when correcting.
            final_amount: USD final repair amount, at most two decimals, no greater than approved_amount.
            completion_id: Existing completion chain to correct; omit to allocate a new CMP-2026-NNNN.
            completed_at: ISO 8601 UTC completion time for a new completion; fixed thereafter.
            vehicle_released_at: ISO 8601 UTC release time at or after completion, not after now; fixed thereafter.

        Returns:
            dict: The exported completion wire with estimate and authorization references, or a refusal object.
        """
        try:
            return self._export_repair_completion(claim_id, completion_id, final_amount, completed_at, vehicle_released_at)
        except _Refusal as exc:
            return exc.payload()

    def _export_repair_completion(self, claim_id, completion_id, final_amount, completed_at, vehicle_released_at) -> dict:
        claim = _req_str(claim_id, "claim_id")
        amount = _req_number(final_amount, "final_amount", minimum=Decimal("0"))
        if amount != amount.quantize(_TWO, ROUND_HALF_UP):
            raise _Refusal("invalid_argument", "final_amount must be a USD amount with at most two decimals.", "final_amount")
        estimate = self._current_estimate_for_claim(claim)
        if estimate is None:
            raise _Refusal(
                "no_current_estimate",
                f"Claim {claim} has no current SUBMITTED estimate; a repair completion cannot be issued.",
                "claim_id",
            )
        authorization, ambiguous = self._controlling_authorization(claim, estimate.estimate_id, estimate.estimate_version)
        if ambiguous:
            raise _Refusal(
                "ambiguous_authorization",
                f"Claim {claim} has more than one current ISSUED authorization for {estimate.estimate_id} version "
                f"{estimate.estimate_version} issued at the same time; Zumbro Mutual must resolve them.",
                "claim_id",
            )
        if authorization is None:
            raise _Refusal(
                "no_matching_authorization",
                f"Claim {claim} has no current ISSUED APPROVED or PARTIAL authorization for {estimate.estimate_id} "
                f"version {estimate.estimate_version}; import the matching authorization before completing the repair.",
                "claim_id",
            )
        approved = Decimal(str(authorization.approved_amount))
        if amount > approved:
            raise _Refusal(
                "exceeds_approved_amount",
                f"final_amount {amount} exceeds approved_amount {approved} of authorization {authorization.authorization_id} "
                f"version {authorization.authorization_version}; a supplement and a new authorization are required first.",
                "final_amount",
            )
        now = self._now_dt()
        if completion_id is None:
            existing_claims = sorted(
                cid
                for cid, rows in self.config.repair_completions.items()
                if any(row.claim_id == claim and not row.retired for row in rows)
            )
            if existing_claims:
                raise _Refusal(
                    "completion_exists",
                    f"Claim {claim} already has non-retired repair completion {existing_claims[0]}; correct it or retire it "
                    f"before issuing a new completion_id.",
                    "claim_id",
                )
            if completed_at is None or vehicle_released_at is None:
                raise _Refusal(
                    "invalid_argument",
                    "completed_at and vehicle_released_at are required when issuing a new repair completion.",
                    "completed_at" if completed_at is None else "vehicle_released_at",
                )
            completed_dt = _parse_ts(completed_at, "completed_at")
            released_dt = _parse_ts(vehicle_released_at, "vehicle_released_at")
            issued_dt = _parse_ts(authorization.issued_at, "issued_at")
            if completed_dt < issued_dt:
                raise _Refusal(
                    "completed_before_authorization",
                    f"completed_at {completed_at} is before authorization {authorization.authorization_id} was issued at "
                    f"{authorization.issued_at}.",
                    "completed_at",
                )
            if completed_dt > now:
                raise _Refusal(
                    "completed_in_future",
                    f"completed_at {completed_at} is after the current time {self._now()}.",
                    "completed_at",
                )
            if released_dt < completed_dt:
                raise _Refusal(
                    "released_before_completion",
                    f"vehicle_released_at {vehicle_released_at} is before completed_at {completed_at}.",
                    "vehicle_released_at",
                )
            if released_dt > now:
                raise _Refusal(
                    "released_in_future",
                    f"vehicle_released_at {vehicle_released_at} is after the current time {self._now()}.",
                    "vehicle_released_at",
                )
            new_id = self._alloc_completion_id()
            record = RepairCompletion(
                completion_id=new_id,
                completion_version=1,
                predecessor_version=None,
                claim_id=claim,
                estimate_id=estimate.estimate_id,
                estimate_version=estimate.estimate_version,
                authorization_id=authorization.authorization_id,
                authorization_version=authorization.authorization_version,
                final_amount=float(amount),
                currency="USD",
                completed_at=_fmt_ts(completed_dt),
                vehicle_released_at=_fmt_ts(released_dt),
                status="COMPLETED",
                retired=False,
                retired_at=None,
            )
            self.config.repair_completions[new_id] = [record]
            return _completion_wire(record)
        cid = _req_str(completion_id, "completion_id")
        versions = list(self.config.repair_completions.get(cid) or [])
        if not versions:
            raise _Refusal("unknown_completion", f"Repair completion {cid} is not held by this shop.", "completion_id")
        current = self._current(versions, "completion_version")
        if current.claim_id != claim:
            raise _Refusal(
                "claim_mismatch",
                f"Repair completion {cid} belongs to claim {current.claim_id!r}, not {claim!r}.",
                "claim_id",
            )
        if current.retired:
            raise _Refusal(
                "completion_retired",
                f"Repair completion {cid} is retired and cannot be corrected; issue a new completion_id.",
                "completion_id",
            )
        if completed_at is not None and _parse_ts(completed_at, "completed_at") != _parse_ts(current.completed_at, "completed_at"):
            raise _Refusal(
                "immutable_event_time",
                f"Repair completion {cid} has fixed completed_at {current.completed_at}; a wrong event time requires "
                f"retire_repair_completion and a new completion_id.",
                "completed_at",
            )
        if vehicle_released_at is not None and _parse_ts(vehicle_released_at, "vehicle_released_at") != _parse_ts(current.vehicle_released_at, "vehicle_released_at"):
            raise _Refusal(
                "immutable_event_time",
                f"Repair completion {cid} has fixed vehicle_released_at {current.vehicle_released_at}; a wrong event time requires "
                f"retire_repair_completion and a new completion_id.",
                "vehicle_released_at",
            )
        if (
            authorization.authorization_id != current.authorization_id
            or authorization.authorization_version != current.authorization_version
            or estimate.estimate_id != current.estimate_id
            or estimate.estimate_version != current.estimate_version
        ):
            raise _Refusal(
                "authorization_no_longer_controlling",
                f"Repair completion {cid} references authorization {current.authorization_id} version "
                f"{current.authorization_version} for estimate {current.estimate_id} version {current.estimate_version}, "
                f"which is no longer the controlling current authorization; retire it and issue a new completion_id.",
                "completion_id",
            )
        record = current.model_copy(
            update={
                "completion_version": current.completion_version + 1,
                "predecessor_version": current.completion_version,
                "final_amount": float(amount),
            }
        )
        self.config.repair_completions[cid] = versions + [record]
        return _completion_wire(record)

    # =====================================================================
    # Local repair-completion retirement
    # =====================================================================
    @tool
    def retire_repair_completion(self, completion_id: str) -> dict:
        """Retire a repair-completion record ID locally so a wrong event time or subject can be replaced.

        All versions remain readable, but the ID becomes invalid as a payment basis and can no
        longer be corrected. This is a simulator-local retirement because the shared completion
        wire only carries status COMPLETED.

        Args:
            completion_id: Repair completion chain to retire, e.g. CMP-2026-0099.

        Returns:
            dict: completion_id, retired true and retired_at, or a refusal object with success false and an error body.
        """
        try:
            cid = _req_str(completion_id, "completion_id")
            versions = list(self.config.repair_completions.get(cid) or [])
            if not versions:
                raise _Refusal("unknown_completion", f"Repair completion {cid} is not held by this shop.", "completion_id")
            if any(row.retired for row in versions):
                raise _Refusal("already_retired", f"Repair completion {cid} is already retired.", "completion_id")
            retired_at = self._now()
            self.config.repair_completions[cid] = [
                row.model_copy(update={"retired": True, "retired_at": retired_at}) for row in versions
            ]
            return {"completion_id": cid, "retired": True, "retired_at": retired_at}
        except _Refusal as exc:
            return exc.payload()

    # =====================================================================
    # Reads
    # =====================================================================
    @tool
    def check_repair_eligibility(self, claim_id: str) -> dict:
        """Read the claim's current estimate and authorization gate without writing anything.

        Args:
            claim_id: Claim to evaluate, sourced from an imported assignment.

        Returns:
            dict: claim_id, current estimate_id and estimate_version, repair_allowed, the latest
            authorization_id and version with its decision and approved_amount, and blocking_reasons.
        """
        try:
            return self._check_repair_eligibility(claim_id)
        except _Refusal as exc:
            return exc.payload()

    def _check_repair_eligibility(self, claim_id) -> dict:
        claim = _req_str(claim_id, "claim_id")
        if self._assignment_for_claim(claim) is None:
            raise _Refusal(
                "unknown_claim",
                f"Claim {claim!r} has no imported assignment for shop {self.config.shop.shop_id}.",
                "claim_id",
            )
        estimate = self._current_estimate_for_claim(claim)
        authorizations = self._current_authorizations_for_claim(claim)
        latest = authorizations[-1] if authorizations else None
        result = {
            "claim_id": claim,
            "estimate_id": estimate.estimate_id if estimate is not None else None,
            "estimate_version": estimate.estimate_version if estimate is not None else None,
            "repair_allowed": False,
            "authorization_id": latest.authorization_id if latest is not None else None,
            "authorization_version": latest.authorization_version if latest is not None else None,
            "decision": latest.decision if latest is not None else None,
            "approved_amount": float(latest.approved_amount) if latest is not None else None,
            "currency": "USD",
            "blocking_reasons": [],
        }
        if estimate is None:
            result["blocking_reasons"] = ["no_submitted_estimate"]
            return result
        matching = [
            row
            for row in authorizations
            if row.estimate_id == estimate.estimate_id and row.estimate_version == estimate.estimate_version
        ]
        usable = [row for row in matching if row.status == "ISSUED" and row.decision in ("APPROVED", "PARTIAL")]
        reasons: List[str] = []
        if usable:
            latest_issued = max(_parse_ts(row.issued_at, "issued_at") for row in usable)
            top = [row for row in usable if _parse_ts(row.issued_at, "issued_at") == latest_issued]
            if len(top) > 1:
                reasons.append("ambiguous_authorization")
            else:
                chosen = top[0]
                result.update(
                    {
                        "repair_allowed": True,
                        "authorization_id": chosen.authorization_id,
                        "authorization_version": chosen.authorization_version,
                        "decision": chosen.decision,
                        "approved_amount": float(chosen.approved_amount),
                    }
                )
                result["blocking_reasons"] = []
                return result
        else:
            if not matching:
                reasons.append("no_matching_authorization")
            if any(
                row.estimate_id == estimate.estimate_id and row.estimate_version != estimate.estimate_version
                for row in authorizations
            ):
                reasons.append("estimate_version_mismatch")
            if any(row.status == "REVOKED" or row.decision == "REVOKED" for row in matching):
                reasons.append("authorization_revoked")
            elif any(row.decision == "DENIED" for row in matching):
                reasons.append("authorization_denied")
        result["blocking_reasons"] = reasons
        return result

    @tool
    def list_claim_records(
        self,
        record_type: Literal[
            "assignments",
            "estimate_drafts",
            "estimates",
            "repair_authorizations",
            "part_orders",
            "shipments",
            "rental_requests",
            "rental_confirmations",
            "repair_completions",
            "payment_advices",
        ],
        claim_id: Optional[str] = None,
        include_versions: bool = True,
    ) -> dict:
        """List imported or exported versioned records with every wire field and a current-version flag.

        Args:
            record_type: assignments, estimate_drafts, estimates, repair_authorizations, part_orders, shipments,
                rental_requests, rental_confirmations, repair_completions or payment_advices.
            claim_id: Claim filter; required for every record_type except assignments.
            include_versions: True returns every stored version, false returns only the current version per record ID.

        Returns:
            dict: record_type and records, each row carrying its wire fields plus is_current and any type-specific
            flags (matches_current_estimate, has_shipment, cancellation_allowed, retired).
        """
        try:
            return self._list_claim_records(record_type, claim_id, include_versions)
        except _Refusal as exc:
            return exc.payload()

    _RECORD_TYPES = (
        "assignments",
        "estimate_drafts",
        "estimates",
        "repair_authorizations",
        "part_orders",
        "shipments",
        "rental_requests",
        "rental_confirmations",
        "repair_completions",
        "payment_advices",
    )

    def _list_claim_records(self, record_type, claim_id, include_versions) -> dict:
        kind = _req_enum(record_type, set(self._RECORD_TYPES), "record_type")
        claim = None
        if claim_id is not None:
            claim = _req_str(claim_id, "claim_id")
        if kind != "assignments" and claim is None:
            raise _Refusal("missing_claim_id", f"claim_id is required for record_type {kind!r}.", "claim_id")
        if include_versions is None:
            include_versions = True
        if not isinstance(include_versions, bool):
            raise _Refusal("invalid_argument", "include_versions must be a boolean.", "include_versions")
        if kind == "estimate_drafts":
            rows = []
            for eid in sorted(self.config.estimate_drafts):
                draft = self.config.estimate_drafts[eid]
                if claim is not None and draft.claim_id != claim:
                    continue
                rows.append(draft.model_dump())
            return {"record_type": kind, "records": rows}
        collection_map = {
            "assignments": (self.config.assignments, "assignment_version"),
            "estimates": (self.config.estimates, "estimate_version"),
            "repair_authorizations": (self.config.repair_authorizations, "authorization_version"),
            "part_orders": (self.config.part_orders, "order_version"),
            "shipments": (self.config.shipments, "shipment_version"),
            "rental_requests": (self.config.rental_requests, "request_version"),
            "rental_confirmations": (self.config.rental_confirmations, "confirmation_version"),
            "repair_completions": (self.config.repair_completions, "completion_version"),
            "payment_advices": (self.config.payment_advices, "payment_version"),
        }
        collection, version_field = collection_map[kind]
        records = []
        for rid in sorted(collection):
            versions = sorted(collection[rid], key=lambda row: getattr(row, version_field))
            current = versions[-1]
            row_claim = getattr(current, "claim_id", None)
            if claim is not None and row_claim != claim:
                continue
            cancel_allowed = False
            if kind == "rental_requests":
                cancel_allowed = current.status == "REQUESTED" and self._chicago_today() < _parse_date(
                    current.requested_pickup_date, "requested_pickup_date"
                )
            for row in versions:
                is_current = getattr(row, version_field) == getattr(current, version_field)
                if not include_versions and not is_current:
                    continue
                payload = row.model_dump()
                payload["is_current"] = is_current
                if kind == "repair_authorizations":
                    estimate = self._current_estimate_for_claim(row_claim) if row_claim else None
                    payload["matches_current_estimate"] = bool(
                        estimate is not None
                        and row.estimate_id == estimate.estimate_id
                        and row.estimate_version == estimate.estimate_version
                    )
                elif kind == "part_orders":
                    payload["has_shipment"] = self._order_has_shipment(row.order_id)
                elif kind == "rental_requests":
                    payload["cancellation_allowed"] = cancel_allowed
                records.append(payload)
        return {"record_type": kind, "records": records}

    @tool
    def get_claim_reconciliation(self, claim_id: str) -> dict:
        """Pair each repair completion on a claim with its imported payment advices.

        Args:
            claim_id: Claim whose completions and payment advices are paired.

        Returns:
            dict: claim_id and reconciliations; each entry has the current completion fields, valid_payment_basis,
            the current payment advices with amounts, paid_total and variance (final_amount minus paid_total).
        """
        try:
            return self._get_claim_reconciliation(claim_id)
        except _Refusal as exc:
            return exc.payload()

    def _get_claim_reconciliation(self, claim_id) -> dict:
        claim = _req_str(claim_id, "claim_id")
        if self._assignment_for_claim(claim) is None:
            raise _Refusal(
                "unknown_claim",
                f"Claim {claim!r} has no imported assignment for shop {self.config.shop.shop_id}.",
                "claim_id",
            )
        estimate = self._current_estimate_for_claim(claim)
        authorization = None
        ambiguous = False
        if estimate is not None:
            authorization, ambiguous = self._controlling_authorization(claim, estimate.estimate_id, estimate.estimate_version)
        reconciliations = []
        for completion_id in sorted(self.config.repair_completions):
            versions = self.config.repair_completions[completion_id]
            current = self._current(versions, "completion_version")
            if current.claim_id != claim:
                continue
            payments = []
            paid_total = Decimal("0")
            for payment_id in sorted(self.config.payment_advices):
                payment = self._current(self.config.payment_advices[payment_id], "payment_version")
                if payment is None or payment.completion_id != completion_id or payment.claim_id != claim:
                    continue
                payments.append(
                    {
                        "payment_id": payment.payment_id,
                        "payment_version": payment.payment_version,
                        "amount": payment.amount,
                        "currency": payment.currency,
                        "paid_at": payment.paid_at,
                        "status": payment.status,
                    }
                )
                paid_total += Decimal(str(payment.amount))
            paid_total = paid_total.quantize(_TWO, ROUND_HALF_UP)
            variance = (_q(current.final_amount) - paid_total).quantize(_TWO, ROUND_HALF_UP)
            valid = (
                not current.retired
                and estimate is not None
                and authorization is not None
                and not ambiguous
                and estimate.estimate_id == current.estimate_id
                and estimate.estimate_version == current.estimate_version
                and authorization.authorization_id == current.authorization_id
                and authorization.authorization_version == current.authorization_version
                and _q(current.final_amount) <= _q(authorization.approved_amount)
            )
            reconciliations.append(
                {
                    "completion_id": completion_id,
                    "completion_version": current.completion_version,
                    "final_amount": current.final_amount,
                    "completion_retired": current.retired,
                    "valid_payment_basis": valid,
                    "payments": payments,
                    "paid_total": float(paid_total),
                    "variance": float(variance),
                }
            )
        return {"claim_id": claim, "reconciliations": reconciliations}


# ---------------------------------------------------------------------------
# Authoring policy and invariants
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/shop",
        "/assignments",
        "/estimate_drafts",
        "/estimates",
        "/repair_authorizations",
        "/part_orders",
        "/shipments",
        "/rental_requests",
        "/rental_confirmations",
        "/repair_completions",
        "/payment_advices",
    ],
    "advance": [
        "/assignments",
        "/repair_authorizations",
        "/shipments",
        "/rental_confirmations",
        "/payment_advices",
    ],
    "protected": ["/current_time"],
    "collections": {
        "/estimate_drafts": {"key": "estimate_id"},
    },
}


_VERSIONED_SECTIONS = (
    ("assignments", "assignment_id", "assignment_version", "predecessor_version",
     ("claim_id", "policy_id", "vehicle_vin", "vehicle_make", "vehicle_model", "vehicle_year", "assigned_shop_id"),
     "assignment"),
    ("estimates", "estimate_id", "estimate_version", "predecessor_version",
     ("claim_id", "assignment_id", "shop_id", "vehicle_vin", "submitted_at"), "estimate"),
    ("repair_authorizations", "authorization_id", "authorization_version", "predecessor_version",
     ("claim_id", "estimate_id", "estimate_version", "issued_at"), "authorization"),
    ("part_orders", "order_id", "order_version", "predecessor_version",
     ("claim_id", "estimate_id", "estimate_version", "shop_id", "ship_to", "ordered_at"), "part order"),
    ("shipments", "shipment_id", "shipment_version", "predecessor_version",
     ("order_id", "claim_id", "shipped_at"), "shipment"),
    ("rental_requests", "rental_request_id", "request_version", "predecessor_version",
     ("claim_id", "vehicle_vin", "requested_at"), "rental request"),
    ("rental_confirmations", "rental_confirmation_id", "confirmation_version", "predecessor_version",
     ("rental_request_id", "reservation_id", "confirmed_at"), "rental confirmation"),
    ("repair_completions", "completion_id", "completion_version", "predecessor_version",
     ("claim_id", "estimate_id", "estimate_version", "authorization_id", "authorization_version",
      "completed_at", "vehicle_released_at"), "repair completion"),
    ("payment_advices", "payment_id", "payment_version", "predecessor_version",
     ("claim_id", "completion_id", "paid_at"), "payment advice"),
)


def _va_chain(after: dict, section: str, id_field: str, version_field: str, prev_field: str, fixed, label: str) -> None:
    rows_by_id = (after or {}).get(section) or {}
    if not isinstance(rows_by_id, dict):
        raise ValueError(f"{section} must be an object keyed by {id_field}")
    for record_id, rows in rows_by_id.items():
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{label} {record_id} has no stored versions")
        ordered = sorted(rows, key=lambda row: row.get(version_field))
        for index, row in enumerate(ordered):
            expected_version = index + 1
            if row.get(id_field) != record_id:
                raise ValueError(
                    f"{label} {record_id} is stored under {id_field} {row.get(id_field)!r}; "
                    f"store it under its own {id_field} value {record_id}"
                )
            if row.get(version_field) != expected_version:
                raise ValueError(
                    f"{label} {record_id}: version {expected_version} is missing; stored versions must run 1..N "
                    f"(found {row.get(version_field)})"
                )
            expected_prev = None if index == 0 else index
            if row.get(prev_field) != expected_prev:
                raise ValueError(
                    f"{label} {record_id} version {expected_version}: {prev_field} must be {expected_prev}, "
                    f"got {row.get(prev_field)!r}"
                )
            if index > 0:
                for name in fixed:
                    if row.get(name) != ordered[0].get(name):
                        raise ValueError(
                            f"{label} {record_id} version {expected_version}: {name} is fixed across versions; "
                            f"expected {ordered[0].get(name)!r}, got {row.get(name)!r}"
                        )


def _va_history(before: dict, after: dict, section: str, version_field: str, allowed) -> None:
    old = (before or {}).get(section) or {}
    new = (after or {}).get(section) or {}
    for record_id, rows in old.items():
        new_rows = new.get(record_id)
        if not new_rows:
            raise ValueError(f"{section} {record_id} was removed; committed history must be retained")
        by_version = {row.get(version_field): row for row in new_rows}
        for row in rows:
            version = row.get(version_field)
            kept = by_version.get(version)
            if kept is None:
                raise ValueError(f"{section} {record_id} version {version} was removed; committed versions must be retained")
            for name, value in row.items():
                if name in allowed:
                    continue
                if kept.get(name) != value:
                    raise ValueError(
                        f"{section} {record_id} version {version}: {name} changed from {value!r} to {kept.get(name)!r}; "
                        f"committed versions are immutable (issue a new version)"
                    )


def _va_estimate_totals(row: dict, tax_rate: float, label: str) -> None:
    items = row.get("line_items") or []
    if not items:
        raise ValueError(f"{label} has no line items; an estimate needs at least one priced line")
    subtotal, tax, total = _compute_totals(items, tax_rate)
    if _q(row.get("subtotal")) != _q(subtotal):
        raise ValueError(f"{label}: subtotal must be {subtotal}, got {row.get('subtotal')!r}")
    if _q(row.get("tax_amount")) != _q(tax):
        raise ValueError(f"{label}: tax_amount must be {tax} at the shop tax rate, got {row.get('tax_amount')!r}")
    if _q(row.get("total_amount")) != _q(total):
        raise ValueError(f"{label}: total_amount must be {total}, got {row.get('total_amount')!r}")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state without mutating either argument."""
    if not isinstance(after, dict):
        raise ValueError("authored state must be an object")

    for section, id_field, version_field, prev_field, fixed, label in _VERSIONED_SECTIONS:
        _va_chain(after, section, id_field, version_field, prev_field, fixed, label)
        allowed = ("retired", "retired_at") if section == "repair_completions" else ()
        _va_history(before, after, section, version_field, allowed)

    assignments = after.get("assignments") or {}
    estimates = after.get("estimates") or {}
    drafts = after.get("estimate_drafts") or {}
    authorizations = after.get("repair_authorizations") or {}
    orders = after.get("part_orders") or {}
    shipments = after.get("shipments") or {}
    requests = after.get("rental_requests") or {}
    confirmations = after.get("rental_confirmations") or {}
    completions = after.get("repair_completions") or {}
    payments = after.get("payment_advices") or {}
    shop = after.get("shop") or {}
    tax_rate = float(shop.get("tax_rate", 0.07))

    def current(rows, version_field):
        return max(rows, key=lambda row: row.get(version_field)) if rows else None

    for aid, rows in assignments.items():
        for row in rows:
            if row.get("assigned_shop_id") != _SHOP_ID:
                raise ValueError(
                    f"assignment {aid} version {row.get('assignment_version')}: assigned_shop_id must be {_SHOP_ID}, "
                    f"got {row.get('assigned_shop_id')!r}"
                )

    for eid, rows in estimates.items():
        ordered = sorted(rows, key=lambda row: row.get("estimate_version"))
        first = ordered[0]
        if first.get("estimate_type") != "INITIAL":
            raise ValueError(f"estimate {eid} version 1 must be INITIAL, got {first.get('estimate_type')!r}")
        if first.get("supplement_reason") is not None:
            raise ValueError(f"estimate {eid} version 1 must carry supplement_reason null")
        for row in ordered:
            label = f"estimate {eid} version {row.get('estimate_version')}"
            if row.get("shop_id") != _SHOP_ID:
                raise ValueError(f"{label}: shop_id must be {_SHOP_ID}, got {row.get('shop_id')!r}")
            if row.get("estimate_type") == "SUPPLEMENT":
                if not (row.get("supplement_reason") or "").strip():
                    raise ValueError(f"{label}: a SUPPLEMENT version needs a non-empty supplement_reason")
            elif row.get("supplement_reason") is not None:
                raise ValueError(f"{label}: an INITIAL version must carry supplement_reason null")
            _va_estimate_totals(row, tax_rate, label)
            assignment_rows = assignments.get(row.get("assignment_id"))
            if not assignment_rows:
                raise ValueError(
                    f"{label}: cites assignment {row.get('assignment_id')!r} which is not held; import it or use the held assignment_id"
                )
            assignment = current(assignment_rows, "assignment_version")
            if assignment.get("claim_id") != row.get("claim_id"):
                raise ValueError(
                    f"{label}: claim_id {row.get('claim_id')!r} does not match assignment {row.get('assignment_id')} "
                    f"claim_id {assignment.get('claim_id')!r}"
                )
            if assignment.get("vehicle_vin") != row.get("vehicle_vin"):
                raise ValueError(
                    f"{label}: vehicle_vin {row.get('vehicle_vin')!r} does not match assignment {row.get('assignment_id')} "
                    f"vehicle_vin {assignment.get('vehicle_vin')!r}"
                )
    active = {}
    for eid, rows in estimates.items():
        latest = current(rows, "estimate_version")
        if latest is not None and latest.get("status") == "SUBMITTED":
            claim = latest.get("claim_id")
            if claim in active:
                raise ValueError(f"claim {claim} has two current SUBMITTED estimates: {active[claim]} and {eid}")
            active[claim] = eid

    for eid, draft in drafts.items():
        if draft.get("estimate_id") != eid:
            raise ValueError(f"estimate draft stored under {eid} carries estimate_id {draft.get('estimate_id')!r}")
        rows = estimates.get(eid) or []
        expected = (max(row.get("estimate_version") for row in rows) + 1) if rows else 1
        if draft.get("target_version") != expected:
            raise ValueError(f"estimate draft {eid}: target_version must be {expected}, got {draft.get('target_version')!r}")
        expected_prev = expected - 1 if rows else None
        if draft.get("predecessor_version") != expected_prev:
            raise ValueError(f"estimate draft {eid}: predecessor_version must be {expected_prev}, got {draft.get('predecessor_version')!r}")
        label = f"estimate draft {eid}"
        if draft.get("estimate_type") == "SUPPLEMENT":
            if not (draft.get("supplement_reason") or "").strip():
                raise ValueError(f"{label}: a SUPPLEMENT draft needs a non-empty supplement_reason")
        else:
            if draft.get("estimate_type") != "INITIAL":
                raise ValueError(f"{label}: estimate_type must be INITIAL or SUPPLEMENT")
            if draft.get("supplement_reason") is not None:
                raise ValueError(f"{label}: an INITIAL draft must carry supplement_reason null")
            if rows and current(rows, "estimate_version").get("estimate_type") == "SUPPLEMENT":
                raise ValueError(f"{label}: a SUPPLEMENT chain cannot return to INITIAL")
        if draft.get("shop_id") != _SHOP_ID:
            raise ValueError(f"{label}: shop_id must be {_SHOP_ID}, got {draft.get('shop_id')!r}")
        _va_estimate_totals(draft, tax_rate, label)
        assignment_rows = assignments.get(draft.get("assignment_id"))
        if not assignment_rows:
            raise ValueError(f"{label}: cites assignment {draft.get('assignment_id')!r} which is not held")
        assignment = current(assignment_rows, "assignment_version")
        if assignment.get("claim_id") != draft.get("claim_id"):
            raise ValueError(f"{label}: claim_id {draft.get('claim_id')!r} does not match its assignment claim_id {assignment.get('claim_id')!r}")
        if assignment.get("vehicle_vin") != draft.get("vehicle_vin"):
            raise ValueError(f"{label}: vehicle_vin {draft.get('vehicle_vin')!r} does not match its assignment vehicle_vin {assignment.get('vehicle_vin')!r}")

    for aid, rows in authorizations.items():
        for row in rows:
            label = f"authorization {aid} version {row.get('authorization_version')}"
            decision = row.get("decision")
            status = row.get("status")
            if decision == "REVOKED" and status != "REVOKED":
                raise ValueError(f"{label}: decision REVOKED requires status REVOKED")
            if decision != "REVOKED" and status != "ISSUED":
                raise ValueError(f"{label}: decision {decision!r} requires status ISSUED")
            eid = row.get("estimate_id")
            estimate_rows = estimates.get(eid) or []
            if not any(candidate.get("estimate_version") == row.get("estimate_version") for candidate in estimate_rows):
                raise ValueError(
                    f"{label}: cites estimate {eid} version {row.get('estimate_version')} which is not held; "
                    f"export that estimate version first"
                )
            claim = current(estimate_rows, "estimate_version").get("claim_id")
            if claim != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match estimate {eid} claim_id {claim!r}")

    for oid, rows in orders.items():
        for row in rows:
            label = f"part order {oid} version {row.get('order_version')}"
            estimate_rows = estimates.get(row.get("estimate_id")) or []
            if not any(candidate.get("estimate_version") == row.get("estimate_version") for candidate in estimate_rows):
                raise ValueError(f"{label}: cites estimate {row.get('estimate_id')} version {row.get('estimate_version')} which is not held")
            claim = current(estimate_rows, "estimate_version").get("claim_id")
            if claim != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match estimate claim_id {claim!r}")
            if row.get("shop_id") != _SHOP_ID:
                raise ValueError(f"{label}: shop_id must be {_SHOP_ID}, got {row.get('shop_id')!r}")

    for sid, rows in shipments.items():
        for row in rows:
            label = f"shipment {sid} version {row.get('shipment_version')}"
            order_rows = orders.get(row.get("order_id")) or []
            if not order_rows:
                raise ValueError(f"{label}: cites part order {row.get('order_id')!r} which is not held")
            order = current(order_rows, "order_version")
            if order.get("claim_id") != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match part order claim_id {order.get('claim_id')!r}")

    assigned_claims = set()
    for rows in assignments.values():
        latest = current(rows, "assignment_version")
        if latest is not None:
            assigned_claims.add(latest.get("claim_id"))
    for rid, rows in requests.items():
        for row in rows:
            if row.get("claim_id") not in assigned_claims:
                raise ValueError(
                    f"rental request {rid} version {row.get('request_version')}: claim_id {row.get('claim_id')!r} has no held assignment"
                )

    for rcid, rows in confirmations.items():
        for row in rows:
            label = f"rental confirmation {rcid} version {row.get('confirmation_version')}"
            request_rows = requests.get(row.get("rental_request_id")) or []
            if not request_rows:
                raise ValueError(f"{label}: cites rental request {row.get('rental_request_id')!r} which is not held")
            request = current(request_rows, "request_version")
            if request.get("claim_id") != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match rental request claim_id {request.get('claim_id')!r}")

    for cid, rows in completions.items():
        for row in rows:
            label = f"repair completion {cid} version {row.get('completion_version')}"
            estimate_rows = estimates.get(row.get("estimate_id")) or []
            if not any(candidate.get("estimate_version") == row.get("estimate_version") for candidate in estimate_rows):
                raise ValueError(f"{label}: cites estimate {row.get('estimate_id')} version {row.get('estimate_version')} which is not held")
            claim = current(estimate_rows, "estimate_version").get("claim_id")
            if claim != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match estimate claim_id {claim!r}")
            authorization_rows = authorizations.get(row.get("authorization_id")) or []
            if not any(candidate.get("authorization_version") == row.get("authorization_version") for candidate in authorization_rows):
                raise ValueError(
                    f"{label}: cites authorization {row.get('authorization_id')} version {row.get('authorization_version')} which is not held"
                )
    open_completions: Dict[str, str] = {}
    for cid, rows in completions.items():
        latest = current(rows, "completion_version")
        if latest is None or latest.get("retired"):
            continue
        claim = latest.get("claim_id")
        if claim in open_completions:
            raise ValueError(
                f"claim {claim} has two non-retired repair completions: {open_completions[claim]} and {cid}; "
                f"retire one before issuing another"
            )
        open_completions[claim] = cid

    for pid, rows in payments.items():
        for row in rows:
            label = f"payment advice {pid} version {row.get('payment_version')}"
            completion_rows = completions.get(row.get("completion_id")) or []
            if not completion_rows:
                raise ValueError(f"{label}: cites repair completion {row.get('completion_id')!r} which is not held")
            completion = current(completion_rows, "completion_version")
            if completion.get("claim_id") != row.get("claim_id"):
                raise ValueError(f"{label}: claim_id {row.get('claim_id')!r} does not match repair completion claim_id {completion.get('claim_id')!r}")


TOOL_CLASS = NorthStarCollision
